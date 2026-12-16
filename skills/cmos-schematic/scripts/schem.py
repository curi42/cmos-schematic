"""Hand-placed CMOS schematics as clean SVG (and PNG), in the analog-tuner style.

    import sys; sys.path.insert(0, "<skill folder>/scripts")
    from schem import Schematic

    s = Schematic("공통 소스 증폭기")
    s.rail(40, 60, 360, "VDD")
    m1 = s.mos("M1", 200, 220, "nmos", size="10/0.5 µm")
    ...
    s.save("/tmp/cs_amp")            # writes cs_amp.svg / .png and prints every problem found
    s.save("/tmp/ota5t", netlist="ota5t.cdl")   # also compares connectivity with a SPICE/CDL netlist

Coordinates are SVG pixels, y grows downward. Place parts on a 10 px grid.
Every part returns its terminal points so wires can snap to them.
The canvas is sized to the drawing automatically (plus a margin).

Connectivity is extracted from the geometry: wires (and rails) that touch end-to-end or in a T
are one net, two wires that merely cross are not (unless a dot sits on the crossing), device
terminals join the wire they touch, and labels/ports/rails with the same name are one net.
save() checks overlaps, drawing rules (diagonal, off-grid, 4-way, missing/stray dots, dangling
wires, unconnected pins, wires through symbols) and, with netlist=..., the connectivity (LVS).
"""
import functools
import html
import inspect
import math
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import List, Optional, Tuple

CSS = """
.schem { font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Apple SD Gothic Neo", "Segoe UI", "Malgun Gothic", Roboto, "Liberation Sans", Arial, "Noto Sans CJK KR", "Noto Sans KR", "NanumGothic", "UnDotum", "DejaVu Sans", sans-serif; }
.schem { --fg: #000; --fg2: rgba(60,60,67,.73); --bg: #fff; }
@media (prefers-color-scheme: dark) { .schem.auto { --fg: #fff; --fg2: rgba(235,235,245,.6); --bg: #1c1c1e; } }
.schem.dark { --fg: #fff; --fg2: rgba(235,235,245,.6); --bg: #1c1c1e; }
.schem .bgfill { fill: var(--bg); }
.schem .w { fill: none; stroke: var(--fg); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
.schem .rail { stroke-width: 2.4; }
.schem .plate { stroke-width: 2.4; }
.schem .dot, .schem .arrow { fill: var(--fg); }
.schem .port, .schem .bubble { fill: var(--bg); stroke: var(--fg); stroke-width: 1.6; }
.schem text { font-size: 16px; }
.schem .net { fill: var(--fg2); font-size: 15px; }
.schem .dname { fill: var(--fg); font-weight: 600; font-size: 18px; }
.schem .dsize { fill: var(--fg2); font-size: 15px; }
.schem .note { fill: var(--fg2); font-size: 14px; }
.schem .title { fill: var(--fg); font-weight: 600; font-size: 18px; }
""".strip()

FONT = {"net": 15, "dname": 18, "dsize": 15, "note": 14, "title": 18, "lbl": 16}


def _char_w(ch: str, fs: float) -> float:
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return fs * 1.0
    if ch in "il.,:;'|!" or ch == " ":
        return fs * 0.3
    if ch.isupper() or ch in "mwMW":
        return fs * 0.68
    return fs * 0.56


def _text_box(x, y, s, cls, anchor):
    fs = FONT.get(cls, 16) * (1.06 if cls in ("dname", "title") else 1.0)
    w = sum(_char_w(c, fs) for c in s)
    x0 = x if anchor == "start" else x - w / 2 if anchor == "middle" else x - w
    return (x0, y - fs * 0.78, x0 + w, y + fs * 0.22)


def _seg_hits_box(p, q, b, pad=1.0):
    """True if segment pq passes through box b (shrunk by pad)."""
    x0, y0, x1, y1 = b[0] + pad, b[1] + pad, b[2] - pad, b[3] - pad
    (ax, ay), (bx, by) = p, q
    # Liang–Barsky clip
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if pp == 0:
            if qq < 0:
                return False
        else:
            t = qq / pp
            if pp < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def _boxes_overlap(a, b, pad=1.0):
    return a[0] + pad < b[2] and b[0] + pad < a[2] and a[1] + pad < b[3] and b[1] + pad < a[3]


GRID = 10
TEXT_GAP = 3                                     # min clearance between a label and a wire
GATE_STUB = 20                                   # gate tie: straight wire from the gate pin to its label / port
DEV_TEXT_GAP = 4                                 # min clearance around a device's name / size text
PAIR_GAP = 160                                   # min lead-to-lead distance of a facing MOS pair
TOL = 0.05


def _same(p, q):
    return abs(p[0] - q[0]) <= TOL and abs(p[1] - q[1]) <= TOL


def _on_seg(pt, p, q):
    """True if pt lies on segment pq (end points included)."""
    (x, y), (ax, ay), (bx, by) = pt, p, q
    if not (min(ax, bx) - TOL <= x <= max(ax, bx) + TOL and min(ay, by) - TOL <= y <= max(ay, by) + TOL):
        return False
    L = math.hypot(bx - ax, by - ay)
    if L == 0:
        return _same(pt, p)
    return abs((bx - ax) * (y - ay) - (by - ay) * (x - ax)) / L <= TOL


def _seg_cross(p, q, r, t):
    """Intersection point of two segments if they cross at interior points of both, else None."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = p, q, r, t
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    a = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    b = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    pt = (x1 + a * (x2 - x1), y1 + a * (y2 - y1))
    if 0 < a < 1 and 0 < b < 1 and not any(_same(pt, e) for e in (p, q, r, t)):
        return pt
    return None


def _overlap_len(p, q, a, b):
    """Length over which segment pq runs along segment ab (both axis-aligned or collinear)."""
    if not (_on_seg(a, p, q) or _on_seg(b, p, q) or _on_seg(p, a, b) or _on_seg(q, a, b)):
        return 0.0
    if not (_on_seg(p, a, b) or abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) < 1e-6):
        return 0.0
    if not (abs((b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])) < 1e-6):
        return 0.0
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    t = sorted(((p[0] - a[0]) * ux + (p[1] - a[1]) * uy, (q[0] - a[0]) * ux + (q[1] - a[1]) * uy))
    return max(0.0, min(t[1], L) - max(t[0], 0.0))


def _in_poly(pt, poly):
    x, y = pt
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if _on_seg(pt, (x1, y1), (x2, y2)):
            return False                      # on the outline is not inside
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _seg_in_poly(p, q, poly):
    """True if segment pq passes through the inside of polygon poly."""
    edges = list(zip(poly, poly[1:] + poly[:1]))
    if any(_seg_cross(p, q, a, b) for a, b in edges):
        return True
    return any(_in_poly(((1 - f) * p[0] + f * q[0], (1 - f) * p[1] + f * q[1]), poly) for f in (0.02, 0.5, 0.98))


def _xy(p):
    return f"({p[0]:g}, {p[1]:g})"


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def _device(typ):
    """Decorator for symbol methods: registers the device's terminals for connectivity and
    the netlist, wraps its SVG in <g class="dev" data-dev="name">, and marks the wires drawn
    inside it as internal leads (not part of the user's wiring)."""
    def deco(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(self, *args, **kw):
            A = sig.bind(self, *args, **kw)
            A.apply_defaults()
            start, rstart = len(self.parts), len(self._refs)
            self._dev_depth += 1
            try:
                res = fn(self, *args, **kw)
            finally:
                self._dev_depth -= 1
            if self._dev_depth == 0:
                self._register(typ, dict(A.arguments), res, start, rstart)
            return res
        return wrapper
    return deco


class Schematic:
    def __init__(self, title: str = "회로도", margin: int = 24, rules: bool = True):
        self.title, self.margin = title, margin
        self.parts: List[str] = []
        self.texts: List[Tuple[tuple, str, str]] = []   # (box, string, owner)
        self.segs: List[Tuple[tuple, tuple, str]] = []  # (p, q, owner)
        self.bodies: List[Tuple[tuple, str]] = []       # (box, owner) symbol bodies
        self.pts: List[Tuple[float, float]] = []
        self._owner = ""
        self.rails: List[Tuple] = []                    # (y, x1, x2, name)
        self.rules = rules                              # False: symbol sheet, skip connection rules
        self.wires: List[dict] = []                     # user wiring: {"pts", "rail", "net"}
        self.devs: List[dict] = []                      # {"name", "typ", "kind", "pins", ...}
        self.ports: List[Tuple] = []                    # (xy, name)
        self.labels: List[Tuple] = []                   # (xy, name)
        self._lside: List[str] = []                     # side of each label / port text
        self._pside: List[str] = []
        self.dots: List[Tuple] = []                     # xy
        self.tags: List[Tuple] = []                     # (xy, name) gnd / supply symbols
        self._refs: List[dict] = []                     # placeholders for data-net attributes
        self._dev_depth = 0
        self._auto = 0
        self._netmap = {}                               # schematic net -> netlist net (after LVS)
        self.shapes = {}                                # owner -> outline polygon (non-rectangular symbols)

    # ---------- primitives ----------
    def _track(self, *pts):
        self.pts.extend(pts)

    def _ref(self, **r):
        """Placeholder for a data-net attribute, filled in by svg() once nets are known."""
        self._refs.append(r)
        return f"\x00{len(self._refs) - 1}\x00"

    def wire(self, *pts, cls="w", net=None):
        """Polyline through the points. Use only horizontal and vertical runs.
        net: optional net name (like an invisible label); save() reports it if the wire is
        actually connected to a differently named net."""
        pts = [tuple(p) for p in pts]
        d = " ".join(f"{x:g},{y:g}" for x, y in pts)
        if self._dev_depth:
            tok = self._ref(kind="lead", pts=pts, dev=None)
        else:
            self.wires.append({"pts": pts, "rail": None, "net": net})
            tok = self._ref(kind="wire", wid=len(self.wires) - 1)
        self.parts.append(f'<polyline class="{cls}"{tok} points="{d}"/>')
        for p, q in zip(pts, pts[1:]):
            self.segs.append((p, q, self._owner))
        self._track(*pts)

    def dot(self, x, y):
        """Junction dot. Put one wherever three wires meet (T-junction), nowhere else."""
        self.dots.append((x, y))
        self.parts.append(f'<circle class="dot"{self._ref(kind="pt", xy=(x, y))} cx="{x:g}" cy="{y:g}" r="3"/>')
        self._track((x - 3, y - 3), (x + 3, y + 3))

    def text(self, x, y, s, cls="net", anchor="start", owner=None, tok=""):
        self.parts.append(f'<text class="{cls}"{tok} x="{x:g}" y="{y:g}" text-anchor="{anchor}">{html.escape(s)}</text>')
        b = _text_box(x, y, s, cls, anchor)
        self.texts.append((b, s, owner if owner is not None else self._owner))
        self._track((b[0], b[1]), (b[2], b[3]))

    def label(self, x, y, s, side="right"):
        """Net name for the wire (or terminal) at point (x, y). side: right | left | above | below.
        Labels with the same name are the same net, even without a wire between them."""
        self.labels.append(((x, y), s))
        self._lside.append(side)
        tok = self._ref(kind="pt", xy=(x, y))
        if side == "right":
            self.text(x + 6, y - 5, s, "net", "start", tok=tok)
        elif side == "left":
            self.text(x - 6, y - 5, s, "net", "end", tok=tok)
        elif side == "above":
            self.text(x, y - 8, s, "net", "middle", tok=tok)
        else:
            self.text(x, y + 18, s, "net", "middle", tok=tok)

    def note(self, x, y, s, anchor="middle"):
        self.text(x, y, s, "note", anchor)

    # ---------- supplies and ports ----------
    def rail(self, y, x1, x2, name):
        """Horizontal supply line with its name on the left (VDD on top, VSS/GND at the bottom)."""
        self.wire((x1, y), (x2, y), cls="w rail")
        self.wires[-1]["rail"] = name
        self.text(x1 - 8, y + 5, name.upper(), "net", "end", tok=self._ref(kind="wire", wid=len(self.wires) - 1))
        self.rails.append((y, min(x1, x2), max(x1, x2), name))

    def port(self, x, y, name, side="left"):
        """Open circle terminal (input/output) with its name outside. Names the net it sits on."""
        self.ports.append(((x, y), name))
        self._pside.append(side)
        tok = self._ref(kind="pt", xy=(x, y))
        self.parts.append(f'<circle class="port"{tok} cx="{x:g}" cy="{y:g}" r="4"/>')
        self._track((x - 4, y - 4), (x + 4, y + 4))
        if side == "left":
            self.text(x - 10, y + 5, name, "net", "end", tok=tok)
        elif side == "right":
            self.text(x + 10, y + 5, name, "net", "start", tok=tok)
        elif side == "above":
            self.text(x, y - 10, name, "net", "middle", tok=tok)
        else:
            self.text(x, y + 22, name, "net", "middle", tok=tok)

    def gnd(self, x, y):
        """Ground symbol hanging below (x, y). Its net is named GND."""
        self.tags.append(((x, y), "GND"))
        self.parts.append(f'<line class="w"{self._ref(kind="pt", xy=(x, y))} x1="{x:g}" y1="{y:g}" x2="{x:g}" y2="{y + 10:g}"/>')
        self.segs.append(((x, y), (x, y + 10), "gnd"))
        for i, half in enumerate((12, 8, 4)):
            yy = y + 10 + i * 5
            self.parts.append(f'<line class="w" x1="{x - half:g}" y1="{yy:g}" x2="{x + half:g}" y2="{yy:g}"/>')
        self.bodies.append(((x - 12, y + 8, x + 12, y + 22), "gnd"))
        self._track((x - 12, y), (x + 12, y + 22))

    def supply(self, x, y, name="VDD"):
        """Short T bar with a name above, for a local supply instead of a full rail. Names the net."""
        self.tags.append(((x, y), name))
        tok = self._ref(kind="pt", xy=(x, y))
        self.parts.append(f'<line class="w rail"{tok} x1="{x - 12:g}" y1="{y:g}" x2="{x + 12:g}" y2="{y:g}"/>')
        self.text(x, y - 8, name.upper(), "net", "middle", tok=tok)
        self._track((x - 12, y), (x + 12, y))

    # ---------- devices ----------
    def mos(self, *args, gate=None, gate_port=None, **kw):
        """MOSFET. mos(name, cx, cy, kind="nmos", flip=False, size="", label_side=None, bulk=None,
        body=None, ext=False, w=None, l=None, nf=None, m=None, gate=None, gate_port=None).
        gate="vb1": gate tied to a net label, gate_port="inp": gate tied to a port — both drawn the
        standard way: a straight wire GATE_STUB (20 px) out from the gate pin, name outside its end.
        Use these whenever the gate goes only to a label or a port (the rule check requires that shape).
        """
        t = self._mos(*args, **kw)
        if gate is not None or gate_port is not None:
            g = t["g"]
            sgn = 1 if g[0] > t["d"][0] else -1             # +1: gate faces right
            end = (g[0] + GATE_STUB * sgn, g[1])
            self.wire(g, end)
            side = "right" if sgn > 0 else "left"
            if gate_port is not None:
                self.port(*end, gate_port, side)
            else:
                self.label(*end, gate, side)
        return t

    @_device("M")
    def _mos(self, name, cx, cy, kind="nmos", flip=False, size="", label_side=None, bulk=None,
             body=None, ext=False, w=None, l=None, nf=None, m=None):
        """MOSFET. Gate faces left (right if flip=True).
        Returns terminals: g, top, bot (and d, s). nmos: top = drain, bot = source.
        pmos: top = source, bot = drain. Leads end 40 px above/below cy, 20 px beside the channel.
        Name and size go on the side away from the gate unless label_side is 'gate'.
        bulk: None (3-terminal, body implied), "s" (body tied to source, drawn),
        "out" (4-terminal: separate body lead, returned as "b", 30 px from the channel).
        body: net name of the body when it is not drawn (bulk=None), e.g. "VDD" or "tail";
        used only by the netlist comparison. ext=True: test-bench part, not in the netlist.
        w, l (µm), nf, m: sizes as numbers. The size text is made from them (unless size is
        given) and the netlist comparison checks them against the netlist's w/l/nf(ng)/m."""
        if not size and w is not None and l is not None:
            size = f"{w:g}/{l:g} µm" + (f"\n{nf:g}핑거" if nf else "") + (f", m={m:g}" if m else "")
        s = -1 if flip else 1
        g = []
        ch = cx
        g.append(f'<line class="w" x1="{ch}" y1="{cy - 22}" x2="{ch}" y2="{cy + 22}"/>')
        gp = ch - 8 * s
        g.append(f'<line class="w" x1="{gp}" y1="{cy - 16}" x2="{gp}" y2="{cy + 16}"/>')
        lead_end = ch - 30 * s
        if kind == "pmos":
            bx = gp - 5 * s
            g.append(f'<circle class="bubble" cx="{bx}" cy="{cy}" r="4.5"/>')
            g.append(f'<line class="w" x1="{bx - 4.5 * s}" y1="{cy}" x2="{lead_end}" y2="{cy}"/>')
        else:
            g.append(f'<line class="w" x1="{gp}" y1="{cy}" x2="{lead_end}" y2="{cy}"/>')
        tx = ch + 20 * s
        for yy, yt in ((cy - 14, cy - 40), (cy + 14, cy + 40)):
            g.append(f'<polyline class="w" points="{ch},{yy} {tx},{yy} {tx},{yt}"/>')
        if kind == "nmos":
            ay, ax = cy + 14, ch + 12 * s
            g.append(f'<polygon class="arrow" points="{ax},{ay - 4} {ax + 6 * s},{ay} {ax},{ay + 4}"/>')
        else:
            ay, ax = cy - 14, ch + 6 * s
            g.append(f'<polygon class="arrow" points="{ax + 6 * s},{ay - 4} {ax},{ay} {ax + 6 * s},{ay + 4}"/>')
        sy = cy + 14 if kind == "nmos" else cy - 14
        if bulk == "s":
            g.append(f'<polyline class="w" points="{ch},{cy} {tx},{cy} {tx},{sy}"/>')
            self.segs.append(((ch, cy), (tx, cy), name))
        elif bulk == "out":
            g.append(f'<line class="w" x1="{ch}" y1="{cy}" x2="{ch + 30 * s}" y2="{cy}"/>')
            self.segs.append(((ch, cy), (ch + 30 * s, cy), name))
        self.parts.extend(g)
        body = (min(lead_end, tx), cy - 22, max(lead_end, tx), cy + 22)
        self.bodies.append((body, name))
        for p, q in (((ch, cy - 14), (tx, cy - 14)), ((tx, cy - 14), (tx, cy - 40)),
                     ((ch, cy + 14), (tx, cy + 14)), ((tx, cy + 14), (tx, cy + 40)), ((gp, cy), (lead_end, cy))):
            self.segs.append((p, q, name))
        self._track((body[0], cy - 40), (body[2], cy + 40))
        # labels
        if label_side is None and bulk == "out":
            label_side = "gate"            # body lead takes the far side
        ls = s if label_side != "gate" else -s
        lx, ny, sy0 = ch + 28 * s, cy - 2, cy + 16
        if ls != s:                        # gate side: name above, size below the gate wire
            lx, ny, sy0 = lead_end - 4 * s, cy - 10, cy + 22
        anchor = "start" if ls > 0 else "end"
        self.text(lx, ny, name, "dname", anchor, owner=name)
        for i, line in enumerate(size.split("\n") if size else []):
            self.text(lx, sy0 + 17 * i, line, "dsize", anchor, owner=name)
        t = {"g": (lead_end, cy), "top": (tx, cy - 40), "bot": (tx, cy + 40)}
        if bulk == "out":
            t["b"] = (ch + 30 * s, cy)
        t["d"], t["s"] = (t["top"], t["bot"]) if kind == "nmos" else (t["bot"], t["top"])
        return t

    def _two_terminal(self, a, b, body_len):
        (x1, y1), (x2, y2) = a, b
        vertical = x1 == x2
        L = abs(y2 - y1) if vertical else abs(x2 - x1)
        m = ((x1 + x2) / 2, (y1 + y2) / 2)
        h = body_len / 2
        if vertical:
            sgn = 1 if y2 > y1 else -1
            self.wire(a, (x1, m[1] - h * sgn))
            self.wire((x1, m[1] + h * sgn), b)
        else:
            sgn = 1 if x2 > x1 else -1
            self.wire(a, (m[0] - h * sgn, y1))
            self.wire((m[0] + h * sgn, y1), b)
        return vertical, m, L

    def _value_label(self, vertical, m, name, value, off):
        if vertical:
            self.text(m[0] + off, m[1] - 2, name, "dname", "start", owner=name)
            if value:
                self.text(m[0] + off, m[1] + 16, value, "dsize", "start", owner=name)
        else:
            self.text(m[0], m[1] - off + 4, name, "dname", "middle", owner=name)
            if value:
                self.text(m[0], m[1] + off + 12, value, "dsize", "middle", owner=name)

    @_device("R")
    def res(self, a, b, name, value="", ext=False):
        """Resistor between two points on one vertical or horizontal line."""
        vertical, m, _ = self._two_terminal(a, b, 44)
        # 6 peaks; the end runs are half a step so every zigzag segment has the same slope
        n, amp = 6, 7
        d = 44 / n
        steps = [(-22, 0)] + [(-22 + d / 2 + i * d, amp if i % 2 == 0 else -amp) for i in range(n)] + [(22, 0)]
        pts = [(m[0] + o, m[1] + t) if vertical else (m[0] + t, m[1] + o) for t, o in steps]
        self.parts.append('<polyline class="w" points="' + " ".join(f"{x:g},{y:g}" for x, y in pts) + '"/>')
        box = (m[0] - 9, m[1] - 22, m[0] + 9, m[1] + 22) if vertical else (m[0] - 22, m[1] - 9, m[0] + 22, m[1] + 9)
        self.bodies.append((box, name))
        self._value_label(vertical, m, name, value, 18)

    @_device("C")
    def cap(self, a, b, name, value="", ext=False):
        """Capacitor between two points on one vertical or horizontal line."""
        vertical, m, _ = self._two_terminal(a, b, 10)
        if vertical:
            for dy in (-5, 5):
                self.parts.append(f'<line class="w plate" x1="{m[0] - 12:g}" y1="{m[1] + dy:g}" x2="{m[0] + 12:g}" y2="{m[1] + dy:g}"/>')
            box = (m[0] - 12, m[1] - 6, m[0] + 12, m[1] + 6)
        else:
            for dx in (-5, 5):
                self.parts.append(f'<line class="w plate" x1="{m[0] + dx:g}" y1="{m[1] - 12:g}" x2="{m[0] + dx:g}" y2="{m[1] + 12:g}"/>')
            box = (m[0] - 6, m[1] - 12, m[0] + 6, m[1] + 12)
        self.bodies.append((box, name))
        self._value_label(vertical, m, name, value, 18 if vertical else 20)

    @_device("I")
    def isource(self, a, b, name, value="", arrow="down", ext=False):
        """Current source between two vertical points; arrow 'down' or 'up' shows current direction."""
        vertical, m, _ = self._two_terminal(a, b, 32)
        x, cy = m
        self.parts.append(f'<circle class="w" cx="{x:g}" cy="{cy:g}" r="16"/>')
        if arrow == "down":
            self.parts.append(f'<polyline class="w" points="{x:g},{cy - 9:g} {x:g},{cy + 4:g}"/>')
            self.parts.append(f'<polygon class="arrow" points="{x - 5:g},{cy + 3:g} {x:g},{cy + 10:g} {x + 5:g},{cy + 3:g}"/>')
        else:
            self.parts.append(f'<polyline class="w" points="{x:g},{cy + 9:g} {x:g},{cy - 4:g}"/>')
            self.parts.append(f'<polygon class="arrow" points="{x - 5:g},{cy - 3:g} {x:g},{cy - 10:g} {x + 5:g},{cy - 3:g}"/>')
        self.bodies.append(((x - 16, cy - 16, x + 16, cy + 16), name))
        self._value_label(True, m, name, value, 24)

    @_device("V")
    def vsource(self, a, b, name, value="", ext=False):
        """Voltage source between two vertical points, + on the upper terminal."""
        vertical, m, _ = self._two_terminal(a, b, 32)
        x, cy = m
        self.parts.append(f'<circle class="w" cx="{x:g}" cy="{cy:g}" r="16"/>')
        self.parts.append(f'<text class="net" x="{x:g}" y="{cy - 3:g}" text-anchor="middle">+</text>')
        self.parts.append(f'<text class="net" x="{x:g}" y="{cy + 12:g}" text-anchor="middle">−</text>')
        self.bodies.append(((x - 16, cy - 16, x + 16, cy + 16), name))
        self._value_label(True, m, name, value, 24)

    @_device("G")
    def ccs(self, a, b, name, value="", kind="i", arrow="down", ext=False):
        """Dependent (controlled) source, diamond, between two vertical points.
        kind "i": current source (arrow; value like "gm·vgs"), "v": voltage source (+ on top)."""
        vertical, m, _ = self._two_terminal(a, b, 36)
        x, cy = m
        r = 18
        self.parts.append(f'<polygon class="w" points="{x:g},{cy - r:g} {x + r:g},{cy:g} {x:g},{cy + r:g} {x - r:g},{cy:g}"/>')
        if kind == "i":
            d = 1 if arrow == "down" else -1
            self.parts.append(f'<polyline class="w" points="{x:g},{cy - 9 * d:g} {x:g},{cy + 4 * d:g}"/>')
            self.parts.append(f'<polygon class="arrow" points="{x - 5:g},{cy + 3 * d:g} {x:g},{cy + 10 * d:g} {x + 5:g},{cy + 3 * d:g}"/>')
        else:
            self.parts.append(f'<text class="net" x="{x:g}" y="{cy - 2:g}" text-anchor="middle">+</text>')
            self.parts.append(f'<text class="net" x="{x:g}" y="{cy + 13:g}" text-anchor="middle">−</text>')
        self.bodies.append(((x - r, cy - r, x + r, cy + r), name))
        self._value_label(True, m, name, value, 26)

    @_device("S")
    def switch(self, a, b, name, closed=False, ext=False):
        """Switch between two points on one horizontal or vertical line. name is usually the phase (φ1)."""
        vertical, m, _ = self._two_terminal(a, b, 30)
        x, y = m
        if vertical:
            p0, p1 = (x, y - 15), (x, y + 15)
            tip = (x, y + 15) if closed else (x + 11, y + 12)
        else:
            p0, p1 = (x - 15, y), (x + 15, y)
            tip = (x + 15, y) if closed else (x + 12, y - 11)
        self.parts.append(f'<line class="w" x1="{p0[0]:g}" y1="{p0[1]:g}" x2="{tip[0]:g}" y2="{tip[1]:g}"/>')
        for c in (p0, p1):
            self.parts.append(f'<circle class="port" cx="{c[0]:g}" cy="{c[1]:g}" r="2.6"/>')
        box = (x - 4, y - 17, x + 14, y + 17) if vertical else (x - 17, y - 14, x + 17, y + 4)
        self.bodies.append((box, name))
        self._track((box[0], box[1]), (box[2], box[3]))
        if vertical:
            self.text(x + 20, y + 5, name, "dname", "start", owner=name)
        else:
            self.text(x, y - 20, name, "dname", "middle", owner=name)

    @_device("T")
    def tgate(self, a, b, name=""):
        """Transmission gate on a horizontal wire. Returns {"pg": top control (bubble, PMOS gate),
        "ng": bottom control (NMOS gate)}; each lead ends 30 px from the wire."""
        (x1, y), (x2, _) = a, b
        vertical, m, _ = self._two_terminal(a, b, 30)
        x = m[0]
        l, r = x - 15, x + 15
        self.parts.append(f'<polygon class="w" points="{l},{y - 11} {r},{y} {l},{y + 11}"/>')
        self.parts.append(f'<polygon class="w" points="{r},{y - 11} {l},{y} {r},{y + 11}"/>')
        self.parts.append(f'<circle class="bubble" cx="{x:g}" cy="{y - 10:g}" r="4"/>')
        self.wire((x, y - 14), (x, y - 30))
        self.wire((x, y + 6), (x, y + 30))
        self.bodies.append(((l, y - 14, r, y + 11), name or "TG"))
        self._track((l, y - 30), (r, y + 30))
        if name:
            self.text(l - 4, y - 16, name, "dname", "end", owner=name)
        return {"pg": (x, y - 30), "ng": (x, y + 30)}

    @_device("X")
    def amp(self, name, x, y, kind="se", top="-", value="", vcm=False, size=80, cell=None, conn=None):
        """Op amp / OTA triangle pointing right. (x, y) = middle of the flat input side.
        kind "se": one output; "fd": fully differential (two outputs, optional vcm pin at the bottom).
        top: sign of the upper input ("-" or "+"). Name sits inside, value (gain, cell name) above.
        Returns inputs "inn", "inp" (20 px leads), "in_top", "in_bot", and "out" or "outp", "outn"
        (plus "vcm"). Output leads end 20 px right of the tip.
        cell: subcircuit name for the netlist check (pins compared by name: inp, inn, out / outp,
        outn, vcm); conn: {"cell pin": "net name"} for pins not drawn (e.g. {"vdd": "VDD"})."""
        W = size
        H = size if kind == "se" else size * 1.25
        h = H / 2
        tri = [(x, y - h), (x + W, y), (x, y + h)]
        self.shapes[name] = tri
        self.parts.append('<polygon class="w" points="' + " ".join(f"{px:g},{py:g}" for px, py in tri) + '"/>')
        self.bodies.append(((x, y - h, x + W, y + h), name))
        self._track((x, y - h), (x + W, y + h))
        di = round(H * 0.03) * 10           # se: ±20, fd: ±30 (on the 10 px grid)
        t = {}
        bot = "+" if top == "-" else "-"
        for sign, yy, key in ((top, y - di, "in_top"), (bot, y + di, "in_bot")):
            self.wire((x, yy), (x - 20, yy))
            self.parts.append(f'<text class="net" x="{x + 10:g}" y="{yy + 5:g}" text-anchor="middle">{"−" if sign == "-" else "+"}</text>')
            t[key] = (x - 20, yy)
            t["inn" if sign == "-" else "inp"] = (x - 20, yy)
        if kind == "se":
            self.wire((x + W, y), (x + W + 20, y))
            t["out"] = (x + W + 20, y)
        else:
            do = round(H * 0.01) * 10       # outputs ±10, clear of the inputs
            ex = x + W * (1 - do / h)
            for sign, yy in (("+" if top == "-" else "-", y - do), ("-" if top == "-" else "+", y + do)):
                self.wire((ex, yy), (x + W + 20, yy))
                self.parts.append(f'<text class="note" x="{ex - 16:g}" y="{yy + 5:g}" text-anchor="middle">{"−" if sign == "-" else "+"}</text>')
                t["outp" if sign == "+" else "outn"] = (x + W + 20, yy)
            if vcm:
                vx = x + round(W * 0.05) * 10
                vy = y + h * (1 - (vx - x) / W)
                self.wire((vx, vy), (vx, y + h + 20))
                t["vcm"] = (vx, y + h + 20)
        self.text(x + W * 0.38, y + 6, name, "dname", "middle", owner=name)
        if value:
            self.text(x, y - h - 10, value, "dsize", "start", owner=name)
        return t

    @_device("X")
    def block(self, name, x, y, w, h, pins=None, sub="", cell=None, conn=None):
        """Sub-circuit box (top-left x, y). pins: {"pin": (side, offset)} with side left|right|top|bottom
        and offset along that side from the top/left corner. Each pin gets a 20 px lead and a small name
        inside the box. Returns the lead end points. Use it for a repeated cell drawn once elsewhere.
        cell / conn: as in amp() — pin names must match the subcircuit's pin names."""
        self.parts.append(f'<rect class="w" x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="6"/>')
        self.bodies.append(((x, y, x + w, y + h), name))
        self._track((x, y), (x + w, y + h))
        self.text(x + w / 2, y + h / 2 + (0 if sub else 6), name, "dname", "middle", owner=name)
        if sub:
            self.text(x + w / 2, y + h / 2 + 20, sub, "dsize", "middle", owner=name)
        t = {}
        for pin, (side, off) in (pins or {}).items():
            if side == "left":
                p, q, lp, a = (x, y + off), (x - 20, y + off), (x + 6, y + off + 5), "start"
            elif side == "right":
                p, q, lp, a = (x + w, y + off), (x + w + 20, y + off), (x + w - 6, y + off + 5), "end"
            elif side == "top":
                p, q, lp, a = (x + off, y), (x + off, y - 20), (x + off, y + 16), "middle"
            else:
                p, q, lp, a = (x + off, y + h), (x + off, y + h + 20), (x + off, y + h - 6), "middle"
            self.wire(p, q)
            self.text(*lp, pin, "note", a, owner=name)
            t[pin] = q
        return t

    @_device("D")
    def diode(self, a, b, name, value="", ext=False):
        """Diode between two points on one line; current flows a → b (anode at a, bar at b)."""
        vertical, m, _ = self._two_terminal(a, b, 16)
        x, y = m
        if vertical:
            d = 1 if b[1] > a[1] else -1
            self.parts.append(f'<polygon class="w" points="{x - 10:g},{y - 8 * d:g} {x + 10:g},{y - 8 * d:g} {x:g},{y + 8 * d:g}"/>')
            self.parts.append(f'<line class="w plate" x1="{x - 10:g}" y1="{y + 8 * d:g}" x2="{x + 10:g}" y2="{y + 8 * d:g}"/>')
            box = (x - 10, y - 8, x + 10, y + 8)
        else:
            d = 1 if b[0] > a[0] else -1
            self.parts.append(f'<polygon class="w" points="{x - 8 * d:g},{y - 10:g} {x - 8 * d:g},{y + 10:g} {x + 8 * d:g},{y:g}"/>')
            self.parts.append(f'<line class="w plate" x1="{x + 8 * d:g}" y1="{y - 10:g}" x2="{x + 8 * d:g}" y2="{y + 10:g}"/>')
            box = (x - 8, y - 10, x + 8, y + 10)
        self.bodies.append((box, name))
        self._value_label(vertical, m, name, value, 18)

    @_device("L")
    def ind(self, a, b, name, value="", ext=False):
        """Inductor (four bumps) between two points on one vertical or horizontal line."""
        if (a[0] == b[0] and a[1] > b[1]) or (a[1] == b[1] and a[0] > b[0]):
            a, b = b, a
        vertical, m, _ = self._two_terminal(a, b, 40)
        x, y = m
        if vertical:
            d = f"M{x:g},{y - 20:g} " + " ".join("a5,5 0 0 1 0,10" for _ in range(4))
            box = (x, y - 20, x + 6, y + 20)
        else:
            d = f"M{x - 20:g},{y:g} " + " ".join("a5,5 0 0 1 10,0" for _ in range(4))
            box = (x - 20, y - 6, x + 20, y)
        self.parts.append(f'<path class="w" d="{d}"/>')
        self.bodies.append((box, name))
        self._value_label(vertical, m, name, value, 18)

    @_device("Q")
    def bjt(self, name, cx, cy, kind="npn", flip=False, size="", ext=False):
        """Bipolar transistor. Base faces left (right if flip=True). Leads end 40 px above/below cy.
        npn: top = collector, bot = emitter. pnp: top = emitter, bot = collector (substrate PNP in a bandgap).
        Returns b, top, bot, c, e."""
        s = -1 if flip else 1
        g = [f'<line class="w plate" x1="{cx}" y1="{cy - 15}" x2="{cx}" y2="{cy + 15}"/>',
             f'<line class="w" x1="{cx}" y1="{cy}" x2="{cx - 30 * s}" y2="{cy}"/>']
        tx = cx + 20 * s
        for sy in (-1, 1):
            g.append(f'<polyline class="w" points="{cx},{cy + 7 * sy} {tx},{cy + 20 * sy} {tx},{cy + 40 * sy}"/>')
            self.segs.append(((tx, cy + 20 * sy), (tx, cy + 40 * sy), name))
        # arrow on the emitter diagonal: npn points out (down), pnp points in (toward the bar, top)
        ey = 1 if kind == "npn" else -1
        p0, p1 = (cx, cy + 7 * ey), (tx, cy + 20 * ey)
        ux, uy = (p1[0] - p0[0]), (p1[1] - p0[1])
        L = math.hypot(ux, uy); ux, uy = ux / L, uy / L
        if kind == "npn":
            tip = (p0[0] + ux * L * 0.85, p0[1] + uy * L * 0.85); dx, dy = ux, uy
        else:
            tip = (p0[0] + ux * L * 0.3, p0[1] + uy * L * 0.3); dx, dy = -ux, -uy
        bx, by = tip[0] - dx * 8, tip[1] - dy * 8
        g.append(f'<polygon class="arrow" points="{tip[0]:.1f},{tip[1]:.1f} {bx - dy * 4:.1f},{by + dx * 4:.1f} {bx + dy * 4:.1f},{by - dx * 4:.1f}"/>')
        self.parts.extend(g)
        body = (min(cx - 30 * s, tx), cy - 22, max(cx - 30 * s, tx), cy + 22)
        self.bodies.append((body, name))
        self._track((body[0], cy - 40), (body[2], cy + 40))
        lx, anchor = cx + 28 * s, "start" if s > 0 else "end"
        self.text(lx, cy - 2, name, "dname", anchor, owner=name)
        for i, line in enumerate(size.split("\n") if size else []):
            self.text(lx, cy + 16 + 17 * i, line, "dsize", anchor, owner=name)
        t = {"b": (cx - 30 * s, cy), "top": (tx, cy - 40), "bot": (tx, cy + 40)}
        t["c"], t["e"] = (t["top"], t["bot"]) if kind == "npn" else (t["bot"], t["top"])
        return t

    @_device("X")
    def inverter(self, x, y, name=""):
        """Inverter pointing right; (x, y) = middle of its input side. Returns in (x - 20), out (x + 60)."""
        self.parts.append(f'<polygon class="w" points="{x},{y - 15} {x + 26},{y} {x},{y + 15}"/>')
        self.shapes[name or "INV"] = [(x, y - 15), (x + 26, y), (x, y + 15)]
        self.parts.append(f'<circle class="bubble" cx="{x + 30:g}" cy="{y:g}" r="4"/>')
        self.wire((x - 20, y), (x, y)); self.wire((x + 34, y), (x + 60, y))
        self.bodies.append(((x, y - 15, x + 34, y + 15), name or "INV"))
        self._track((x, y - 15), (x + 34, y + 15))
        if name:
            self.text(x + 12, y - 22, name, "dname", "middle", owner=name)
        return {"in": (x - 20, y), "out": (x + 60, y)}

    @_device("X")
    def gate(self, kind, x, y, name=""):
        """2-input logic gate pointing right: and | nand | or | nor. (x, y) = middle of the input side.
        Returns in1 (upper), in2 (lower), out."""
        if kind in ("and", "nand"):
            d = f"M{x},{y - 18} H{x + 20} A18,18 0 0 1 {x + 20},{y + 18} H{x} Z"
            tipx, inx = x + 38, x
        else:
            d = (f"M{x},{y - 18} Q{x + 26},{y - 18} {x + 40},{y} Q{x + 26},{y + 18} {x},{y + 18} "
                 f"Q{x + 9},{y} {x},{y - 18} Z")
            tipx, inx = x + 40, x + 5
        self.parts.append(f'<path class="w" d="{d}"/>')
        out = tipx
        if kind in ("nand", "nor"):
            self.parts.append(f'<circle class="bubble" cx="{tipx + 4:g}" cy="{y:g}" r="4"/>')
            out = tipx + 8
        oe = x + math.ceil((out - x + 20) / 10) * 10
        self.wire((out, y), (oe, y))
        t = {"out": (oe, y)}
        for key, yy in (("in1", y - 10), ("in2", y + 10)):
            self.wire((x - 20, yy), (inx, yy))
            t[key] = (x - 20, yy)
        self.bodies.append(((x, y - 18, out, y + 18), name or kind))
        self._track((x, y - 18), (out, y + 18))
        if name:
            self.text(x + 18, y - 26, name, "dname", "middle", owner=name)
        return t

    def iarrow(self, p, q, name=""):
        """Current arrow drawn on an existing straight wire from p toward q, with its name beside it."""
        mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
        if p[0] == q[0]:
            d = 1 if q[1] > p[1] else -1
            self.parts.append(f'<polygon class="arrow" points="{mx - 5:g},{my - 4 * d:g} {mx + 5:g},{my - 4 * d:g} {mx:g},{my + 5 * d:g}"/>')
            if name:
                self.text(mx + 9, my + 5, name, "net", "start")
        else:
            d = 1 if q[0] > p[0] else -1
            self.parts.append(f'<polygon class="arrow" points="{mx - 4 * d:g},{my - 5:g} {mx - 4 * d:g},{my + 5:g} {mx + 5 * d:g},{my:g}"/>')
            if name:
                self.text(mx, my - 9, name, "net", "middle")

    def vmark(self, a, b, name, side="right"):
        """Voltage annotation between two points on one vertical line: + by a, − by b, name in between."""
        x = a[0] + (14 if side == "right" else -14)
        anc = "start" if side == "right" else "end"
        self.text(x, a[1] + 6, "+", "note", anc)
        self.text(x, b[1] + 4, "−", "note", anc)
        self.text(x, (a[1] + b[1]) / 2 + 5, name, "net", anc)

    @_device("X")
    def ff(self, name, x, y, kind="dff", qb=True, reset=False):
        """Flip-flop / latch box, top-left (x, y), 60 × 80 (60 × 100 with reset).
        kind "dff": D flip-flop (clock triangle on the CLK pin), "latch": D latch (EN pin),
        "sr": SR latch (S, R). qb adds the inverted output Q̄; reset adds an RST pin at the bottom.
        Returns pins (20 px leads): d|s, clk|en|r, q, qb, rst."""
        w, h = 60, (100 if reset else 80)   # taller with RST so its name clears Q̄
        self.parts.append(f'<rect class="w" x="{x:g}" y="{y:g}" width="{w}" height="{h}" rx="3"/>')
        self.bodies.append(((x, y, x + w, y + h), name))
        self._track((x, y), (x + w, y + h))
        left = {"dff": (("d", "D"), ("clk", "")), "latch": (("d", "D"), ("en", "EN")), "sr": (("s", "S"), ("r", "R"))}[kind]
        t = {}
        for (key, txt), yy in zip(left, (y + 20, y + 60)):
            self.wire((x, yy), (x - 20, yy))
            t[key] = (x - 20, yy)
            if txt:
                self.text(x + 6, yy + 5, txt, "note", "start", owner=name)
        if kind == "dff":
            yy = y + 60
            self.parts.append(f'<polyline class="w" points="{x:g},{yy - 7:g} {x + 10:g},{yy:g} {x:g},{yy + 7:g}"/>')
        outs = [("q", y + 20)] + ([("qb", y + 60)] if qb else [])
        for key, yy in outs:
            self.wire((x + w, yy), (x + w + 20, yy))
            self.text(x + w - 6, yy + 5, "Q", "note", "end", owner=name)
            if key == "qb":   # overline drawn as a line: combining marks render off-centre in many fonts
                self.parts.append(f'<line class="w" style="stroke-width:1.2" x1="{x + w - 17:g}" y1="{yy - 8:g}" x2="{x + w - 7:g}" y2="{yy - 8:g}"/>')
            t[key] = (x + w + 20, yy)
        if reset:
            self.wire((x + w / 2, y + h), (x + w / 2, y + h + 20))
            self.text(x + w / 2, y + h - 6, "RST", "note", "middle", owner=name)
            t["rst"] = (x + w / 2, y + h + 20)
        self.text(x + w / 2, y - 8, name, "dname", "middle", owner=name)
        return t

    @_device("X")
    def mux(self, name, x, y, n=2, labels=None):
        """Multiplexer (trapezoid), top-left (x, y), inputs on the left 20 px apart, select at the bottom,
        output on the right. labels: input names drawn inside (default 0, 1, …).
        Returns in0..in{n-1}, sel, out (20 px leads)."""
        w, h = 40, 20 * n + 20
        pts = [(x, y), (x + w, y + 12), (x + w, y + h - 12), (x, y + h)]
        self.shapes[name] = pts
        self.parts.append('<polygon class="w" points="' + " ".join(f"{a:g},{b:g}" for a, b in pts) + '"/>')
        self.bodies.append(((x, y, x + w, y + h), name))
        self._track((x, y), (x + w, y + h))
        t = {}
        for i in range(n):
            yy = y + 20 + 20 * i
            self.wire((x, yy), (x - 20, yy))
            self.text(x + 6, yy + 5, (labels or [str(k) for k in range(n)])[i], "note", "start", owner=name)
            t[f"in{i}"] = (x - 20, yy)
        sx = x + w / 2
        sy = y + h - 6                      # bottom edge at the middle
        self.wire((sx, sy), (sx, y + h + 20))
        t["sel"] = (sx, y + h + 20)
        self.wire((x + w, y + h / 2), (x + w + 20, y + h / 2))
        t["out"] = (x + w + 20, y + h / 2)
        self.text(sx, y - 8, name, "dname", "middle", owner=name)
        return t

    # ---------- connectivity ----------
    def _register(self, typ, A, res, start, rstart):
        name = A.get("name") or ""
        auto = not name
        if auto:
            self._auto += 1
            name = f"U{self._auto}"
        if typ == "M":
            pins = {k: res[k] for k in ("d", "g", "s", "b") if k in res}
        elif typ == "Q":
            pins = {k: res[k] for k in ("c", "b", "e")}
        elif typ == "D":
            pins = {"a": tuple(A["a"]), "c": tuple(A["b"])}
        elif typ in ("R", "C", "L", "I", "V", "G", "S"):
            pins = {"1": tuple(A["a"]), "2": tuple(A["b"])}
        elif typ == "T":
            pins = {"1": tuple(A["a"]), "2": tuple(A["b"]), "pg": res["pg"], "ng": res["ng"]}
        else:
            pins = {k: v for k, v in (res or {}).items() if k not in ("in_top", "in_bot")}
        dev = {"name": name, "typ": typ, "kind": A.get("kind"), "pins": pins, "ext": A.get("ext", False),
               "body": A.get("body"), "bulk": A.get("bulk"), "arrow": A.get("arrow"),
               "cell": A.get("cell"), "conn": A.get("conn") or {},
               "w": A.get("w"), "l": A.get("l"), "nf": A.get("nf"), "m": A.get("m"), "leads": []}
        if typ == "X" and dev["cell"] is None:
            dev["kind"] = None
        self.devs.append(dev)
        for r in self._refs[rstart:]:
            if r["kind"] == "lead":
                r["dev"] = dev
                term = next((t for t, xy in pins.items() if any(_same(xy, p) for p in r["pts"])), None)
                if term is not None:
                    dev["leads"] += [(p, q, term) for p, q in zip(r["pts"], r["pts"][1:])]
        # leads drawn as raw SVG (MOS, BJT): pin -> inside of the symbol
        if typ in ("M", "Q"):
            g = pins["g"] if typ == "M" else pins["b"]
            cy = g[1]
            sgn = 1 if pins[("d" if typ == "M" else "c")][0] > g[0] else -1
            for t in (("d", "s") if typ == "M" else ("c", "e")):
                x, y = pins[t]
                stop = 14 if typ == "M" else 20
                dev["leads"].append(((x, y), (x, cy + (stop if y > cy else -stop)), t))
            if typ == "M":
                glen = 12 if dev["kind"] == "pmos" else 22
                dev["leads"].append((g, (g[0] + glen * sgn, cy), "g"))
                if "b" in pins:
                    b = pins["b"]
                    dev["leads"].append((b, (b[0] - 10 * sgn, cy), "b"))
            else:
                dev["leads"].append((g, (g[0] + 30 * sgn, cy), "b"))
        if not auto:
            inner = "".join(self.parts[start:])
            self.parts[start:] = [f'<g class="dev" data-dev="{html.escape(name)}">{inner}</g>']

    def _connect(self):
        """Extract nets from the geometry. Nodes are wire segments then points (pins, ports,
        labels, gnd/supply tags, dots); edges say which nodes touch. Returns a dict."""
        segs, first_seg = [], {}
        for wi, w in enumerate(self.wires):
            for p, q in zip(w["pts"], w["pts"][1:]):
                if not _same(p, q):
                    first_seg.setdefault(wi, len(segs))
                    segs.append((p, q, wi))
        pts = []
        for di, d in enumerate(self.devs):
            for t, xy in d["pins"].items():
                pts.append((xy, "pin", (di, t)))
        pts += [(xy, "port", n) for xy, n in self.ports]
        pts += [(xy, "label", n) for xy, n in self.labels]
        pts += [(xy, "tag", n) for xy, n in self.tags]
        pts += [(xy, "dot", None) for xy in self.dots]
        nS = len(segs)
        edges = []
        for i in range(nS):
            p, q, _ = segs[i]
            for j in range(i + 1, nS):
                r, t, _ = segs[j]
                if _on_seg(p, r, t) or _on_seg(q, r, t) or _on_seg(r, p, q) or _on_seg(t, p, q):
                    edges.append((i, j))
        on = [[i for i, (p, q, _) in enumerate(segs) if _on_seg(xy, p, q)] for xy, _, _ in pts]
        pin_node = {info: nS + k for k, (xy, kind, info) in enumerate(pts) if kind == "pin"}
        on_lead = [[] for _ in pts]
        for k, (xy, kind, _) in enumerate(pts):
            if kind in ("label", "port", "tag") and not on[k]:
                on_lead[k] = [pin_node[(di, t)] for di, d in enumerate(self.devs)
                              for p, q, t in d["leads"] if _on_seg(xy, p, q)]
            edges += [(nS + k, n) for n in on_lead[k]]
            edges += [(nS + k, i) for i in on[k]]
            for k2 in range(k + 1, len(pts)):
                if _same(xy, pts[k2][0]) and "dot" not in (kind, pts[k2][1]):
                    edges.append((nS + k, nS + k2))
        # names: ports, rails, gnd/supply, labels, wire net= ; same name (case-insensitive) = same net
        named = []
        for k, (xy, kind, info) in enumerate(pts):
            if kind in ("port", "label", "tag"):
                named.append(({"port": 0, "tag": 2, "label": 3}[kind], info, nS + k))
        for wi, w in enumerate(self.wires):
            if wi in first_seg:
                if w["rail"]:
                    named.append((1, w["rail"], first_seg[wi]))
                if w["net"]:
                    named.append((4, w["net"], first_seg[wi]))
        hub = {}                                     # one virtual node per name
        for _, n, node in named:
            h = hub.setdefault(n.lower(), nS + len(pts) + len(hub))
            edges.append((h, node))
        uf = _UF(nS + len(pts) + len(hub))
        for a, b in edges:
            uf.union(a, b)
        names = {}
        for pri, n, node in sorted(named, key=lambda t: t[0]):
            lst = names.setdefault(uf.find(node), [])
            if n.lower() not in [m.lower() for m in lst]:
                lst.append(n)
        netname, k = {}, 0
        roots = sorted({uf.find(i) for i in range(nS + len(pts) + len(hub))})
        for r in roots:
            if r in names:
                netname[r] = names[r][0]
        used = {n.lower() for n in netname.values()}
        for r in roots:
            if r not in netname:
                k += 1
                while f"n{k}" in used:
                    k += 1
                netname[r] = f"n{k}"
        return {"segs": segs, "pts": pts, "on": on, "on_lead": on_lead, "uf": uf, "nS": nS,
                "first_seg": first_seg, "edges": edges, "names": names, "netname": netname,
                "pin_node": pin_node}

    def _net_of(self, C, node):
        return C["netname"][C["uf"].find(node)]

    def _named_nets(self, C):
        return {C["netname"][r] for r in C["names"]}

    def _dev_terms(self, C):
        """{device index: {role: (net, node)}}. Roles: MOS d g s b, BJT c b e, diode a c,
        I/V sources p n (current p → n inside / + at p), other 2-terminals 1 2, cells: pin names.
        node is the pin's graph node (None for body=/conn= names that have no drawing)."""
        lower = {}
        for r, lst in C["names"].items():
            for n in lst:
                lower[n.lower()] = C["netname"][r]
        res = {}
        for di, d in enumerate(self.devs):
            t = {}
            for pin in d["pins"]:
                node = C["pin_node"][(di, pin)]
                t[pin] = (self._net_of(C, node), node)
            if d["typ"] == "M" and "b" not in t:
                if d["bulk"] == "s":
                    t["b"] = t["s"]
                elif d["body"]:
                    t["b"] = (lower.get(d["body"].lower(), "?" + d["body"]), None)
            elif d["typ"] == "I":
                a, b = d["pins"]["1"], d["pins"]["2"]
                down_ab = b[1] > a[1] if a[0] == b[0] else b[0] > a[0]
                fwd = (d["arrow"] != "up") == down_ab
                t = {"p": t["1"] if fwd else t["2"], "n": t["2"] if fwd else t["1"]}
            elif d["typ"] == "V":
                a, b = d["pins"]["1"], d["pins"]["2"]
                up_a = a[1] < b[1] if a[0] == b[0] else a[0] < b[0]
                t = {"p": t["1"] if up_a else t["2"], "n": t["2"] if up_a else t["1"]}
            elif d["typ"] == "X":
                t = {k.lower(): v for k, v in t.items()}
                for k, v in d["conn"].items():
                    t[k.lower()] = (lower.get(v.lower(), v), None)
            res[di] = t
        return res

    def nets(self) -> dict:
        """{net name: ["M1.d", "M3.d", ...]} from the drawing (handy for debugging)."""
        C = self._connect()
        out = {}
        for di, t in self._dev_terms(C).items():
            for role, (net, _) in t.items():
                out.setdefault(net, []).append(f'{self.devs[di]["name"]}.{role}')
        return out

    def to_spice(self, subckt="top") -> str:
        """The drawing as a SPICE-like netlist (to read the extracted connectivity)."""
        C = self._connect()
        T = self._dev_terms(C)
        order = {"M": "dgsb", "Q": "cbe", "D": "ac", "I": ["p", "n"], "V": ["p", "n"]}
        lines = [f".subckt {subckt} " + " ".join(self.cell_pins())]
        for di, d in enumerate(self.devs):
            t = T.get(di, {})
            keys = list(order.get(d["typ"], "")) or list(t)
            nets = " ".join(t[k][0] if k in t else "?" for k in keys)
            model = d.get("cell") or d["kind"] or d["typ"]
            prm = "".join(f" {k}={d[k]:g}" for k in ("w", "l", "nf", "m") if d.get(k) is not None)
            lines.append(f'{d["name"]} {nets} {model}{prm}' + ("  * ext" if d["ext"] else ""))
        return "\n".join(lines + [".ends"])

    def cell_pins(self) -> List[str]:
        """Pins of this drawing used as a cell: port names + rail / supply / ground names (lower case)."""
        names = {n for _, n in self.ports} | {r[3] for r in self.rails} | {n for _, n in self.tags}
        return sorted({n.lower() for n in names})

    def check_cells(self, cells) -> List[str]:
        """Compare each cell instance (amp/block with cell=) with the cell's own drawing, no netlist
        needed. cells: {"cell name": Schematic of that cell}. Every pin drawn or named with conn=
        must be a port / rail of the cell drawing, and every cell pin must be used here."""
        out = []
        C = self._connect()
        T = self._dev_terms(C)
        cells = {k.lower(): v for k, v in cells.items()}
        for di, d in enumerate(self.devs):
            if d["typ"] != "X" or not d.get("cell") or d["cell"].lower() not in cells:
                continue
            sheet = cells[d["cell"].lower()]
            want = set(sheet.cell_pins())
            have = {k.lower() for k in T.get(di, {})}
            internal = {n.lower() for _, n in sheet.labels}
            for p in sorted(have - want):
                hint = " (셀 그림에서는 이름표뿐 → port()로 바꾸세요)" if p in internal else ""
                out.append(f'[셀] {d["name"]}: 핀 {p}이(가) 셀 {d["cell"]} 그림의 포트·레일에 없음{hint}')
            for p in sorted(want - have):
                out.append(f'[셀] {d["name"]}: 셀 {d["cell"]}의 핀 {p}이(가) 여기서 안 쓰임 '
                           f'(선으로 잇거나 conn={{"{p}": "넷 이름"}})')
        return out

    # ---------- localisation helpers (for messages) ----------
    def _net_geom(self, C, net):
        """Points and segments of a drawing net (for 'nearest point' hints)."""
        P, S = [], []
        for i, (p, q, _) in enumerate(C["segs"]):
            if self._net_of(C, i) == net:
                S.append((p, q))
                P += [p, q]
        for k, (xy, kind, _) in enumerate(C["pts"]):
            if kind != "dot" and self._net_of(C, C["nS"] + k) == net:
                P.append(xy)
        return P, S

    def _nearest(self, C, net_a, net_b):
        """Closest pair of points between two drawing nets: (pa, pb, distance) or None."""
        Pa, Sa = self._net_geom(C, net_a)
        Pb, Sb = self._net_geom(C, net_b)
        best = None
        for P, S, flip in ((Pa, Sb, False), (Pb, Sa, True)):
            for p in P:
                for q in [x for s in S for x in s] + (Pb if not flip else Pa):
                    dd = math.hypot(p[0] - q[0], p[1] - q[1])
                    if best is None or dd < best[2]:
                        best = (q, p, dd) if flip else (p, q, dd)
                for a, b in S:
                    L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
                    if not L2:
                        continue
                    u = max(0.0, min(1.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L2))
                    q = (round(a[0] + u * (b[0] - a[0]), 1), round(a[1] + u * (b[1] - a[1]), 1))
                    dd = math.hypot(p[0] - q[0], p[1] - q[1])
                    if best is None or dd < best[2]:
                        best = (q, p, dd) if flip else (p, q, dd)
        return best

    def _cuts(self, C, bad_nodes, good_nodes):
        """Elements (wire segments, labels, ports, tags, dots) whose removal separates the
        bad terminals from the good ones inside one drawing net. Returns descriptions."""
        bad = [n for n in bad_nodes if n is not None]
        good = set(n for n in good_nodes if n is not None)
        if not bad or not good:
            return []
        root = C["uf"].find(bad[0])
        members = [i for i in range(len(C["uf"].p)) if C["uf"].find(i) == root]
        adj = {i: [] for i in members}
        for a, b in C["edges"]:
            if a in adj and b in adj:
                adj[a].append(b)
                adj[b].append(a)
        nS = C["nS"]

        def separated(removed):
            seen, stack = {removed}, [n for n in bad if n != removed]
            seen.update(stack)
            while stack:
                n = stack.pop()
                if n in good:
                    return False
                for m in adj[n]:
                    if m not in seen:
                        seen.add(m)
                        stack.append(m)
            return True

        found = []
        for n in members:
            if n in good or n in bad or n >= nS + len(C["pts"]):
                continue
            if n < nS or C["pts"][n - nS][1] in ("label", "port", "tag", "dot"):
                if separated(n):
                    found.append(n)
        bxy = [C["pts"][n - nS][0] for n in bad if n >= nS]

        def dist(n):
            if n < nS:
                p, q, _ = C["segs"][n]
                c = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            else:
                c = C["pts"][n - nS][0]
            return min((math.hypot(c[0] - b[0], c[1] - b[1]) for b in bxy), default=0)
        # names first (a wrong label is the usual short), then the wire nearest the wrong pins
        found.sort(key=lambda n: (0 if n >= nS and C["pts"][n - nS][1] != "dot" else 1, dist(n)))
        out = []
        if found and found[0] >= nS and C["pts"][found[0] - nS][1] != "dot":
            found = found[:1]        # a name link: the one nearest the wrong pins is the suspect
        for n in found[:2]:
            if n < nS:
                p, q, _ = C["segs"][n]
                out.append(f"선 {_xy(p)}→{_xy(q)}")
            else:
                xy, kind, info = C["pts"][n - nS]
                out.append({"label": f'이름표 "{info}" {_xy(xy)}', "port": f'port "{info}" {_xy(xy)}',
                            "tag": f'"{info}" 기호 {_xy(xy)}', "dot": f"점 {_xy(xy)}"}[kind])
        return out

    def check_rules(self) -> List[str]:
        """Drawing rules that decide whether a schematic reads correctly."""
        if not self.rules:
            return []
        out = []
        C = self._connect()
        segs, pts, on, nS = C["segs"], C["pts"], C["on"], C["nS"]
        rail_w = {wi for wi, w in enumerate(self.wires) if w["rail"]}
        # 1. diagonal wires
        for p, q, wi in segs:
            if abs(p[0] - q[0]) > TOL and abs(p[1] - q[1]) > TOL:
                out.append(f"[규칙] 사선: {_xy(p)}→{_xy(q)} → 가로·세로로만 꺾어 그리세요")
        # 2. off-grid coordinates
        off = []
        for w in self.wires:
            off += [p for p in w["pts"]]
        off += [xy for xy, n in self.ports] + list(self.dots)
        seen = set()
        for d in self.devs:
            for t, xy in d["pins"].items():
                if (xy[0] % GRID or xy[1] % GRID) and xy not in seen:
                    seen.add(xy)
                    out.append(f'[규칙] 격자({GRID} px) 밖 단자: {d["name"]}.{t} {_xy(xy)} → 소자 좌표를 {GRID}의 배수로')
        for xy in off:
            if (abs(xy[0] / GRID - round(xy[0] / GRID)) > 1e-6 or abs(xy[1] / GRID - round(xy[1] / GRID)) > 1e-6) \
                    and xy not in seen:
                seen.add(xy)
                out.append(f"[규칙] 격자({GRID} px) 밖 좌표: {_xy(xy)}")
        # 3. junctions: count wire arms at every candidate point
        cands = []
        for p, q, _ in segs:
            cands += [p, q]
        cands += [xy for xy, kind, _ in pts if kind in ("pin", "dot", "tag")]
        uniq = []
        for c in cands:
            if not any(_same(c, u) for u in uniq):
                uniq.append(c)
        for c in uniq:
            arms, on_rail_inside, interior = 0, False, 0
            for p, q, wi in segs:
                if _on_seg(c, p, q):
                    if _same(c, p) or _same(c, q):
                        arms += 1
                    else:
                        arms += 2
                        interior += 1
                        if wi in rail_w:
                            on_rail_inside = True
            arms += sum(1 for xy, kind, _ in pts if kind in ("pin", "tag") and _same(xy, c))
            has_dot = any(_same(c, d) for d in self.dots)
            if arms >= 4:
                if has_dot and interior >= 2:
                    out.append(f"[규칙] 교차만 하는 곳에 점: {_xy(c)} → 연결이 아니면 점을 지우고, 연결이면 T 두 개로 나누세요")
                else:
                    out.append(f"[규칙] 네 갈래 접점: {_xy(c)} → T 접점 두 개로 엇갈리게 나누세요")
            elif arms == 3 and not has_dot and not on_rail_inside:
                out.append(f"[규칙] 점 없는 T 접점: {_xy(c)} → s.dot{_xy(c)}")
            elif has_dot and arms < 3:
                out.append(f"[규칙] 접점이 아닌 곳에 점: {_xy(c)} (선 {arms}갈래) → 점을 지우세요")
        # 4. crossings without a dot (allowed but discouraged), dots on nothing
        for i in range(nS):
            for j in range(i + 1, nS):
                x = _seg_cross(segs[i][0], segs[i][1], segs[j][0], segs[j][1])
                if x and not any(_same(x, d) for d in self.dots):
                    out.append(f"[규칙] 선 교차: {_xy(x)} → 피할 수 없으면 한쪽을 이름표(label)로 바꾸세요")
        # 5. dangling wire ends and unconnected terminals / labels
        for wi, w in enumerate(self.wires):
            if w["rail"]:
                continue
            for e in (w["pts"][0], w["pts"][-1]):
                ok = any(_on_seg(e, p, q) for p, q, wj in segs if wj != wi)
                ok = ok or any(_same(e, xy) for xy, kind, _ in pts if kind != "dot")
                ok = ok or any(_same(e, p) for p in w["pts"][1:-1])   # end on its own corner
                lead = [(d["name"], t_) for d in self.devs for a, b, t_ in d["leads"]
                        if _on_seg(e, a, b) and not _same(e, d["pins"].get(t_, (None, None)))]
                if not ok and lead:
                    nm, t_ = lead[0]
                    pin = self.devs[[d['name'] for d in self.devs].index(nm)]['pins'][t_]
                    vert = abs(e[0] - pin[0]) < TOL
                    span = None
                    for p, q, wj in segs:                       # user wire continuing the lead from its pin
                        if wj == wi or wj in rail_w:
                            continue
                        for a, b in ((p, q), (q, p)):
                            if _same(a, pin) and (abs(b[0] - pin[0]) < TOL if vert else abs(b[1] - pin[1]) < TOL):
                                span = (a, b)
                    if span:
                        k = 1 if vert else 0
                        lo, hi = sorted((span[0][k], span[1][k]))
                        ax = "y" if vert else "x"
                        out.append(f"[규칙] 선 끝이 {nm}의 리드 중간에 닿음: {_xy(e)} → 리드는 기호의 일부라 연결로 치지 않습니다. "
                                   f"그 노드는 {ax}={lo:g}~{hi:g} 사이의 선 위에서 T로 붙이세요. 선을 꺾지 말고, 붙일 소자를 이웃 소자와 "
                                   f"같은 줄에 두고 T에서 곧게 내려 단자에 닿게 하거나, 단자가 그 높이에 오도록 소자 좌표를 옮기세요 "
                                   f"(MOS: 위 단자 cy−40, 아래 단자 cy+40, 게이트 cy)")
                    else:
                        out.append(f"[규칙] 선 끝이 {nm}의 리드 중간에 닿음: {_xy(e)} → 리드는 기호의 일부라 연결로 치지 않습니다. "
                                   f"단자 {_xy(pin)}에서 잇되, 선을 꺾지 말고 붙일 소자의 단자가 그 높이에 오도록 소자 좌표를 옮기세요. "
                                   f"위아래 소자 단자가 맞닿아 있으면 사이를 20 px 이상 벌려 선을 넣고 그 선 위에 T로 붙입니다")
                elif not ok:
                    out.append(f"[규칙] 끝이 떠 있는 선: {_xy(e)} → 단자·다른 선·port·label에 닿게 하세요")
        for k, (xy, kind, info) in enumerate(pts):
            if on[k] or C["on_lead"][k]:
                continue
            others = [k2 for k2, (xy2, kind2, _) in enumerate(pts) if k2 != k and kind2 != "dot" and _same(xy, xy2)]
            if kind == "pin" and not others:
                d = self.devs[info[0]]
                out.append(f'[규칙] 연결 안 된 단자: {d["name"]}.{info[1]} {_xy(xy)}')
            elif kind in ("label", "port", "tag") and not others:
                out.append(f'[규칙] 선에 안 붙은 {kind}: "{info}" {_xy(xy)} → 선 위의 점을 가리키게 하세요')
            elif kind == "dot":
                out.append(f"[규칙] 선 위에 있지 않은 점: {_xy(xy)}")
        # 6. wires through a symbol (its real outline when known) or along a device lead
        pins_of = {d["name"]: list(d["pins"].values()) for d in self.devs}
        for p, q, wi in segs:
            hit = set()
            for box, owner in self.bodies:
                pp, qq = p, q
                L = math.hypot(q[0] - p[0], q[1] - p[1]) or 1
                ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
                own = pins_of.get(owner, [])
                if any(_same(p, x) for x in own):
                    pp = (p[0] + ux * 2, p[1] + uy * 2)
                if any(_same(q, x) for x in own):
                    qq = (q[0] - ux * 2, q[1] - uy * 2)
                poly = self.shapes.get(owner)
                crosses = _seg_in_poly(pp, qq, poly) if poly else _seg_hits_box(pp, qq, box, pad=1.5)
                if crosses and owner not in hit:
                    hit.add(owner)
                    out.append(f"[규칙] 선이 기호를 가로지름: {_xy(p)}→{_xy(q)} ↔ {owner}")
            for d in self.devs:
                for a, b, t in d["leads"]:
                    if d["name"] not in hit and _overlap_len(p, q, a, b) > 1:
                        hit.add(d["name"])
                        out.append(f'[규칙] 선이 {d["name"]}.{t} 리드 위에 겹쳐 지나감: {_xy(p)}→{_xy(q)} '
                                   f"→ 단자 끝({_xy(a)})에서 시작하세요")
        # 7. signal nodes joined only by a name: names are for bias, mirror gates and clocks
        #    (pieces that touch only gates/bodies). Two pieces that both carry a drain/source/
        #    collector/emitter mean the placement forced a jump on a current path (e.g. tail).
        geo = _UF(nS + len(pts))
        for x, y in C["edges"]:
            if x < nS + len(pts) and y < nS + len(pts):
                geo.union(x, y)
        supply = {w["rail"].lower() for w in self.wires if w["rail"]} | {n.lower() for _, n in self.tags}
        pieces = {}
        for k, (xy, kind, info) in enumerate(pts):
            if kind == "pin":
                d, t = self.devs[info[0]], info[1]
                if d["typ"] in ("M", "Q") and t not in ("g", "b"):
                    net = self._net_of(C, nS + k)
                    if net.lower() not in supply:
                        pieces.setdefault(net, {}).setdefault(geo.find(nS + k), []).append(f'{d["name"]}.{t}')
        # 7a. facing pair (same row, channels toward each other, gates outward) squeezed together
        M = [d for d in self.devs if d["typ"] == "M"]
        for a in M:
            pa = a["pins"]
            if pa["g"][0] > pa["d"][0]:
                continue                                   # left device must have its gate on the left
            right = [b for b in M if b is not a and b["kind"] == a["kind"] and b["pins"]["g"][1] == pa["g"][1]
                     and b["pins"]["g"][0] > b["pins"]["d"][0] and b["pins"]["d"][0] > pa["d"][0]]
            if not right:
                continue
            b = min(right, key=lambda b: b["pins"]["d"][0])
            between = [c for c in M if c is not a and c is not b and c["pins"]["g"][1] == pa["g"][1]
                       and pa["d"][0] < c["pins"]["d"][0] < b["pins"]["d"][0]]
            gap = b["pins"]["d"][0] - pa["d"][0]
            if not between and gap < PAIR_GAP:
                out.append(f'[규칙] 마주 보는 짝 {a["name"]}·{b["name"]} 사이가 좁음: 리드 간격 {gap:g} px '
                           f'→ {PAIR_GAP} px 이상 벌리세요 (가운데에 두 소자 이름·크기와 tail 자리가 필요)')
        # 7c. a gate going only to a label / port: straight GATE_STUB wire outward, name outside its end
        idx = {"label": 0, "port": 0}
        side_of = {}
        for k, (xy, kind, info) in enumerate(pts):
            if kind == "label":
                side_of[k] = self._lside[idx["label"]]; idx["label"] += 1
            elif kind == "port":
                side_of[k] = self._pside[idx["port"]]; idx["port"] += 1
        members = {}
        for i in range(nS + len(pts)):
            members.setdefault(geo.find(i), []).append(i)
        for k, (xy, kind, info) in enumerate(pts):
            if kind != "pin" or info[1] != "g" or self.devs[info[0]]["typ"] != "M":
                continue
            d = self.devs[info[0]]
            grp = members[geo.find(nS + k)]
            others = [pts[i - nS] for i in grp if i >= nS and i != nS + k]
            if any(o[1] in ("pin", "tag") for o in others) or any(segs[i][2] in rail_w for i in grp if i < nS):
                continue
            names = [(i - nS) for i in grp if i >= nS and pts[i - nS][1] in ("label", "port")]
            if not names:
                continue
            sgn = 1 if xy[0] > d["pins"]["d"][0] else -1
            end = (xy[0] + GATE_STUB * sgn, xy[1])
            want_side = "right" if sgn > 0 else "left"
            sg = [segs[i] for i in grp if i < nS]
            ok = (len(sg) == 1 and {_xy(sg[0][0]), _xy(sg[0][1])} == {_xy(xy), _xy(end)}
                  and len(names) == 1 and _same(pts[names[0]][0], end) and side_of[names[0]] == want_side)
            if not ok:
                nm = pts[names[0]][2]
                arg = "gate_port" if pts[names[0]][1] == "port" else "gate"
                out.append(f'[규칙] {d["name"]}.g → "{nm}" 연결이 표준 모양이 아님 (게이트에서 바깥쪽으로 곧게 '
                           f'{GATE_STUB} px, 이름은 선 끝 바깥쪽 "{want_side}") → mos(..., {arg}="{nm}")로 그리세요')
        # 7d. differential pairs: gates mirrored, tail centred, loads mirrored about the pair's axis
        T = self._dev_terms(C)
        def tnet(di, r):
            return T.get(di, {}).get(r, (None, None))[0]
        lead = lambda d: d["pins"]["d"][0]                  # x of the drain / source lead line
        Mi = [di for di, d in enumerate(self.devs) if d["typ"] == "M"]
        paired = set()                                      # diff-pair members and their tails
        for ia, a_ in enumerate(Mi):
            for b_ in Mi[ia + 1:]:
                A_, B_ = self.devs[a_], self.devs[b_]
                sa, sb = tnet(a_, "s"), tnet(b_, "s")
                if (A_["kind"] != B_["kind"] or A_["pins"]["g"][1] != B_["pins"]["g"][1] or sa is None
                        or sa != sb or sa.lower() in supply or tnet(a_, "g") == tnet(b_, "g")
                        or tnet(a_, "d") == tnet(b_, "d")):
                    continue
                if lead(A_) > lead(B_):
                    a_, b_, A_, B_ = b_, a_, B_, A_
                paired |= {a_, b_}
                ax2 = lead(A_) + lead(B_)                   # twice the axis x
                face = lambda d: "left" if d["pins"]["g"][0] < lead(d) else "right"
                if face(A_) == face(B_):
                    out.append(f'[규칙] 차동쌍 {A_["name"]}·{B_["name"]}의 게이트가 같은 쪽({face(A_)})을 봄 → '
                               f'오른쪽 소자에 flip=True를 줘 좌우 거울로 (둘 다 바깥 또는 둘 다 안쪽)')
                tails = [di for di in Mi if di not in (a_, b_) and sa in (tnet(di, "d"), tnet(di, "s"))]
                paired |= set(tails)
                for di in tails:
                    x = lead(self.devs[di])
                    if abs(2 * x - ax2) > 10:
                        out.append(f'[규칙] tail {self.devs[di]["name"]}이(가) 차동쌍 {A_["name"]}·{B_["name"]} 가운데에 있지 않음: '
                                   f'리드 x={x:g}, 축 x={ax2 / 2:g} → 소자를 옮겨 리드가 축 위에 오게')
                na, nb = tnet(a_, "d"), tnet(b_, "d")
                ld_a = [di for di in Mi if di not in (a_, b_) and na in (tnet(di, "d"), tnet(di, "s"))]
                ld_b = [di for di in Mi if di not in (a_, b_) and nb in (tnet(di, "d"), tnet(di, "s"))]
                for ca in ld_a:
                    C_ = self.devs[ca]
                    mates = [self.devs[cb] for cb in ld_b if self.devs[cb]["kind"] == C_["kind"]
                             and self.devs[cb]["pins"]["g"][1] == C_["pins"]["g"][1]]
                    if mates and not any(abs(lead(C_) + lead(m_) - ax2) <= 10 for m_ in mates):
                        m_ = mates[0]
                        out.append(f'[규칙] 좌우 대칭이 아님: {C_["name"]}(x={lead(C_):g})·{m_["name"]}(x={lead(m_):g})이(가) '
                                   f'차동쌍 {A_["name"]}·{B_["name"]}의 축 x={ax2 / 2:g}에서 같은 거리가 아님 '
                                   f'→ 양쪽 간격을 같게 (사이에 다른 소자를 끼우지 말 것)')
        # 7g. a device hung beside a stack node sits on an existing row (same cy as another MOS)
        def ends(di):
            d = self.devs[di]
            hi, lo = sorted(("d", "s"), key=lambda r: d["pins"][r][1])
            return tnet(di, hi), tnet(di, lo)
        stack = set()
        for u in Mi:
            for l_ in Mi:
                U, Lw = self.devs[u], self.devs[l_]
                if u != l_ and abs(lead(U) - lead(Lw)) < TOL and U["pins"]["g"][1] < Lw["pins"]["g"][1]:
                    n_ = ends(u)[1]
                    if n_ is not None and n_ == ends(l_)[0] and n_.lower() not in supply:
                        stack.add((n_, u)); stack.add((n_, l_))
        rows = {}
        for di in Mi:
            rows.setdefault(self.devs[di]["pins"]["g"][1], []).append(di)
        for n_ in {n for n, _ in stack}:
            members = {di for nn, di in stack if nn == n_}
            for di in Mi:
                if di in members or di in paired or n_ not in (tnet(di, "d"), tnet(di, "s")):
                    continue
                cy = self.devs[di]["pins"]["g"][1]
                if len(rows[cy]) < 2:
                    near = sorted({self.devs[m]["pins"]["g"][1] for m in members}, key=lambda y: abs(y - cy))
                    out.append(f'[규칙] {self.devs[di]["name"]}이(가) 줄에서 벗어남 (cy={cy:g}): 노드 {n_}에 붙은 옆 소자는 '
                               f'다른 소자와 같은 줄에 두세요 (예: cy={" 또는 ".join(f"{y:g}" for y in near)}). '
                               f'노드에서 T로 곧게 내려(올려) 단자에 닿게 합니다')
        # 7e. ports sit at the free end of their own wire (or right on a pin), never in a line's middle
        for k, (xy, kind, info) in enumerate(pts):
            if kind != "port":
                continue
            arms = 0
            for p_, q_, wi in segs:
                if wi in rail_w or not _on_seg(xy, p_, q_):
                    continue
                arms += 1 if (_same(xy, p_) or _same(xy, q_)) else 2
            arms += sum(1 for xy2, k2, _ in pts if k2 == "pin" and _same(xy2, xy))
            if arms > 1:
                out.append(f'[규칙] port "{info}"이(가) 선 중간·접점 위에 있음 {_xy(xy)} → 노드에 점을 찍고 '
                           f'가로선을 따로 빼서 그 끝에 port (출력은 오른쪽 끝으로)')
        # 7f. wiggly routes: a run between two real nodes with 3+ bends, or a short zig-zag
        node_pts = [xy for xy, kind, _ in pts]
        ends = {}
        for i, (p_, q_, wi) in enumerate(segs):
            if wi in rail_w:
                continue
            for e in (p_, q_):
                ends.setdefault(_xy(e), []).append(i)
        corner = {}
        for key, lst in ends.items():
            xy = lst and (segs[lst[0]][0] if _xy(segs[lst[0]][0]) == key else segs[lst[0]][1])
            if len(lst) != 2 or any(_same(xy, n) for n in node_pts):
                continue
            if any(_on_seg(xy, p_, q_) and not (_same(xy, p_) or _same(xy, q_)) for p_, q_, _ in segs):
                continue
            (p1, q1, _), (p2, q2, _) = segs[lst[0]], segs[lst[1]]
            v1, v2 = abs(p1[0] - q1[0]) < TOL, abs(p2[0] - q2[0]) < TOL
            corner[key] = (lst, v1 != v2)
        chain = _UF(nS)
        for lst, _ in corner.values():
            chain.union(lst[0], lst[1])
        runs = {}
        for key, (lst, bend) in corner.items():
            if bend:
                runs.setdefault(chain.find(lst[0]), []).append(key)
        for r, keys in runs.items():
            short = any(math.hypot(segs[i][0][0] - segs[i][1][0], segs[i][0][1] - segs[i][1][1]) < 3 * GRID
                        and all(_xy(e) in corner and corner[_xy(e)][1] for e in segs[i][:2])
                        for i in range(nS) if chain.find(i) == r)
            if len(keys) >= 4 or short:
                why = f"꺾임 {len(keys)}번" if len(keys) >= 4 else "30 px보다 짧은 계단"
                out.append(f'[규칙] 꾸불꾸불한 선({why}): 꺾이는 곳 {", ".join(keys)} → 한두 번만 꺾이게. '
                           f'드레인에서 세로로 나와 가로 한 번으로 옆 branch에 닿도록 소자 위치를 맞추세요')
        # 7b. a label repeating the port name on the same drawn piece of wire
        port_at = {}
        for k, (xy, kind, info) in enumerate(pts):
            if kind == "port":
                port_at.setdefault((info.lower(), geo.find(nS + k)), xy)
        for k, (xy, kind, info) in enumerate(pts):
            if kind == "label" and (info.lower(), geo.find(nS + k)) in port_at:
                out.append(f'[규칙] 같은 선에 port "{info}"이(가) 있는데 이름표 "{info}"을(를) 또 붙임: {_xy(xy)} '
                           f'→ 이름표를 지우세요 (port가 이미 이름)')
        for net, pc in pieces.items():
            if len(pc) >= 2:
                parts_ = " / ".join(", ".join(v) for v in pc.values())
                out.append(f"[규칙] 전류 경로 노드 {net}을(를) 이름표로만 이음 ({parts_}) → 이름표는 바이어스·미러 게이트·클록용. "
                           f"소자 배치 순서를 바꿔 선으로 잇으세요 (SKILL.md \"회로별 가로 배치\")")
        # 8. one net, several names; duplicate device names; explicit wire net names
        for r, lst in C["names"].items():
            if len(lst) > 1:
                out.append(f"[규칙] 한 넷에 이름이 여러 개: {', '.join(lst)} → 선이 잘못 이어졌거나 이름표가 틀렸습니다")
        cnt = {}
        for d in self.devs:
            cnt[d["name"]] = cnt.get(d["name"], 0) + 1
        out += [f"[규칙] 같은 이름의 소자가 {c}개: {n}" for n, c in cnt.items() if c > 1]
        T = self._dev_terms(C)
        for di, d in enumerate(self.devs):
            b = T.get(di, {}).get("b", ("", None))[0]
            if b and b.startswith("?"):
                out.append(f'[규칙] {d["name"]}의 body="{b[1:]}" 넷이 그림에 없습니다 (port·rail·label 이름과 맞추세요)')
        return out

    def check_netlist(self, netlist, subckt=None, verbose=True) -> List[str]:
        """Compare the drawing's connectivity with a SPICE/CDL netlist (schematic-level LVS).
        netlist: a path or a list of paths (cell definitions may live in other files).
        Devices pair up by name (CDL "MM6"/"XM6" = drawn "M6"); the rest by connection structure.
        Terminals compare by role (MOS d/g/s/b, BJT c/b/e, diode a/c, sources +/−, cells by pin
        name); d↔s and the two ends of R/C/L may swap. Net names may differ: nets pair up by the
        terminals they share (majority), and every terminal on the wrong net is reported once per
        net with where to look. Netlist dummies (all terminals on one net) and ext=True parts
        are ignored. MOS w/l/nf/m given as numbers are compared with the netlist (1 %)."""
        top_pins, cdevs, defs = _read_netlist(netlist, subckt)
        C = self._connect()
        T = self._dev_terms(C)
        named = self._named_nets(C) | {n for t in T.values() for n, node in t.values()
                                       if node is None and not n.startswith("?")}   # conn= names
        out, info = [], []
        cdevs = [d for d in cdevs if not (len(d["nets"]) > 1 and len(set(d["nets"])) == 1)]
        for d in cdevs:
            d["roles"] = _cdl_roles(d, defs)
            if d["typ"] == "X" and d["roles"] is None:
                out.append(f'[넷리스트] {d["name"]}: 셀 {d["kind"]}의 .subckt 정의가 없어 핀을 알 수 없음 '
                           f'(정의가 든 파일도 netlist=[...]로 주세요)')
                d["roles"] = {str(i + 1): n for i, n in enumerate(d["nets"])}
        sdevs = []
        for di, d in enumerate(self.devs):
            if d["ext"]:
                continue
            if d["typ"] in ("T", "S") or (d["typ"] == "X" and not d["cell"]):
                info.append(f'{d["name"]}: 기호 수준 소자라 넷리스트 비교에서 뺌 (셀이면 cell="이름")')
                continue
            sdevs.append(di)
        # 1. pair devices by name, then by structure
        ckey = {}
        for d in cdevs:
            for k in _name_keys(d["name"]):
                ckey.setdefault(k, d)
        pair, used = {}, set()
        for di in sdevs:
            c = ckey.get(self.devs[di]["name"].upper())
            if c is not None and id(c) not in used:
                pair[di] = c
                used.add(id(c))
        rest_s = [di for di in sdevs if di not in pair]
        rest_c = [c for c in cdevs if id(c) not in used]
        if rest_s and rest_c:
            extra = _match_structure(self, T, sdevs, pair, cdevs, rest_s, rest_c)
            if extra:
                info.append("이름이 달라 연결 구조로 짝지음: " + ", ".join(
                    f'{self.devs[di]["name"]}↔{c["name"]}' for di, c in extra))
            for di, c in extra:
                pair[di] = c
                used.add(id(c))
        for di in sdevs:
            if di not in pair:
                out.append(f'[넷리스트] 그림의 {self.devs[di]["name"]}이(가) 넷리스트에 없음 '
                           f'(이름·연결이 맞는 짝 없음. 테스트용 소자면 ext=True)')
        for c in cdevs:
            if id(c) not in used:
                out.append(f'[넷리스트] 넷리스트의 {c["name"]}({c["typ"]} {c["kind"] or ""})이(가) 그림에 없음')
        base_out, base_info = list(out), list(info)

        def compare(pair):
            out, info = [], []
            # 2. device kind, parameters
            items = []
            skipped_body = []
            for di, c in sorted(pair.items()):
                d, t = self.devs[di], T[di]
                name = d["name"]
                if c["typ"] != d["typ"]:
                    out.append(f'[넷리스트] {name}: 소자 종류가 다름 (그림 {d["typ"]}, 넷리스트 {c["typ"]} {c["name"]})')
                    continue
                ck, sk = (c["kind"] or "").lower(), (d["cell"] if d["typ"] == "X" else d["kind"]) or ""
                if ck and sk and ck != sk.lower():
                    out.append(f'[넷리스트] {name}: 그림은 {sk}, 넷리스트는 {c["kind"]}')
                if d["typ"] == "M":
                    out += _param_diff(name, d, c["params"])
                croles = c["roles"]
                if d["typ"] == "M" and "b" not in t:
                    skipped_body.append(name)
                if d["typ"] == "X":
                    for r in croles:
                        if r not in t:
                            out.append(f"[넷리스트] {name}: 셀 핀 {r}이(가) 그림에 없음 "
                                       f'(그리지 않은 핀은 conn={{"{r}": "넷 이름"}})')
                    for r in t:
                        if r not in croles:
                            out.append(f'[넷리스트] {name}: 그림의 핀 {r}이(가) 셀 {c["kind"]}에 없음')
                roles = [r for r in croles if r in t]
                sym = {"M": [("d", "s")], "R": [("1", "2")], "C": [("1", "2")], "L": [("1", "2")],
                       "G": [("1", "2")], "I": [("p", "n")], "V": [("p", "n")]}.get(d["typ"], [])
                sym = [g for g in sym if g[0] in roles and g[1] in roles]
                fixed = [r for r in roles if not any(r in g for g in sym)]
                items.append((name, d["typ"], t, croles, fixed, sym))
            # 3. orientation of swappable pairs, then one-to-one net pairing by majority
            votes = {}

            def vote(sn, cn, k=1):
                if sn is not None:
                    votes[(sn, cn)] = votes.get((sn, cn), 0) + k
            for name, typ, t, cr, fixed, sym in items:
                for r in fixed:
                    vote(t[r][0], cr[r])
            orient = {}
            groups = [(i, g) for i, it in enumerate(items) for g in it[5]]
            for _ in range(3):
                for i, (ra, rb) in groups:
                    name, typ, t, cr, fixed, sym = items[i]
                    sa, sb, ca, cb = t[ra][0], t[rb][0], cr[ra], cr[rb]
                    prev = orient.get((i, ra))
                    if prev is not None:     # take this pair's own vote out before re-deciding
                        vote(sa, cb if prev else ca, -1); vote(sb, ca if prev else cb, -1)
                    st = votes.get((sa, ca), 0) + votes.get((sb, cb), 0)
                    cr_ = votes.get((sa, cb), 0) + votes.get((sb, ca), 0)
                    if st == cr_:
                        st += (sa.lower() == ca.lower()) + (sb.lower() == cb.lower())
                        cr_ += (sa.lower() == cb.lower()) + (sb.lower() == ca.lower())
                    cross = cr_ > st
                    orient[(i, ra)] = cross
                    vote(sa, cb if cross else ca); vote(sb, ca if cross else cb)
            terms = []                                   # (dev, role, sn, node, cn)
            for i, (name, typ, t, cr, fixed, sym) in enumerate(items):
                for r in fixed:
                    terms.append((name, r, t[r][0], t[r][1], cr[r]))
                for ra, rb in sym:
                    cross = orient[(i, ra)]
                    terms.append((name, ra, t[ra][0], t[ra][1], cr[rb] if cross else cr[ra]))
                    terms.append((name, rb, t[rb][0], t[rb][1], cr[ra] if cross else cr[rb]))
                    if typ in ("I", "V") and cross and t[ra][0] != t[rb][0]:
                        out.append(f"[넷리스트] {name}: 방향(+/−, 전류 방향)이 넷리스트와 반대 "
                                   f"(넷리스트: {cr[ra]} → {cr[rb]})")
            cnt = {}
            for name, r, sn, node, cn in terms:
                if sn is not None and not sn.startswith("?"):
                    cnt[(sn, cn)] = cnt.get((sn, cn), 0) + 1
            s2c, c2s = {}, {}
            for (sn, cn), k in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0][0].lower() != kv[0][1].lower(), kv[0])):
                if sn not in s2c and cn not in c2s:
                    s2c[sn], c2s[cn] = cn, sn
            # 4. report wrong terminals grouped per (drawn net, expected net)
            on_net = {}
            for name, r, sn, node, cn in terms:
                on_net.setdefault(sn, []).append((name, r, node, cn))

            def disp(sn):
                if sn in named:
                    return sn
                first = on_net.get(sn, [("?", "?")])[0]
                return f"이름 없는 넷({first[0]}.{first[1]} 쪽)"
            groups_err = {}
            for name, r, sn, node, cn in terms:
                exp = c2s.get(cn)
                if sn == exp:
                    continue
                if sn is not None and sn.startswith("?"):
                    out.append(f'[넷리스트] {name}.{r}: body="{sn[1:]}" 넷이 그림에 없음 (넷리스트에서는 {cn})')
                    continue
                if exp is None:
                    key = ("nonet", sn, cn)
                elif sn not in s2c:
                    key = ("open", sn, exp)
                else:
                    key = ("wrong", sn, exp)
                groups_err.setdefault(key, []).append((name, r, node, cn))
            for (kind, sn, x), lst in groups_err.items():
                who = ", ".join(f"{n}.{r}" for n, r, _, _ in lst)
                cn = lst[0][3]
                virtual = all(node is None for _, _, node, _ in lst)
                if kind == "open":
                    msg = (f"[넷리스트] 끊김: 넷리스트의 {cn}이(가) 그림에서 나뉘어, {who}만 따로 떨어져 있음 "
                           f"→ {disp(x)}에 이어야 함")
                    near = None if virtual else self._nearest(C, sn, x)
                    if near:
                        msg += f". 가장 가까운 곳: {_xy(near[0])} ↔ {_xy(near[1])} ({near[2]:.0f} px)"
                else:
                    good = [nd for n2, r2, nd, c2 in on_net.get(sn, []) if c2s.get(c2) == sn]
                    cuts = [] if virtual else self._cuts(C, [nd for _, _, nd, _ in lst], good)
                    if kind == "wrong":
                        msg = (f"[넷리스트] 잘못 이어짐: {who}이(가) 그림에서 {disp(sn)}(넷리스트 {s2c[sn]})에 "
                               f"붙어 있지만, 넷리스트에서는 {cn}(그림 {disp(x)}) 쪽")
                    else:
                        msg = (f"[넷리스트] 단락: 넷리스트에서 따로인 {s2c.get(sn, '?')}와(과) {cn}이(가) 그림에서 "
                               f"한 넷({disp(sn)})으로 이어짐 — {cn} 쪽 단자: {who}")
                    if cuts:
                        msg += " → 원인 후보: " + " 또는 ".join(cuts)
                    elif virtual:
                        msg += " → body=/conn= 값을 확인하세요"
                    elif sn in s2c:
                        msg += " → 이 단자를 그 넷에서 떼어 내세요"
                out.append(msg)
            # 5. subcircuit pins must be named nets in the drawing
            for pn in top_pins:
                sn = c2s.get(pn)
                if sn is not None and sn not in named and not sn.startswith("?"):
                    out.append(f"[넷리스트] 넷리스트 핀 {pn}: 그림에서 해당 넷({disp(sn)})에 port·rail·label 이름이 없음")
            diff = sorted(f"{sn}→{cn}" for sn, cn in s2c.items() if sn.lower() != cn.lower() and sn in named)
            if diff:
                info.append("넷 이름이 다름(구조가 같으면 괜찮음): " + ", ".join(diff))
            if skipped_body:
                info.append("보디 연결을 비교하지 않음(그림에 없음, body= 로 지정 가능): " + ", ".join(skipped_body))
            return out, info, s2c

        out2, info2, s2c = compare(pair)
        if any("잘못 이어짐" in m or "끊김" in m or "따로인 넷" in m for m in out2):
            alt = dict(_match_structure(self, T, sdevs, {}, cdevs, sdevs, cdevs))
            if len(alt) == len(pair) and any(alt[di] is not pair.get(di) for di in alt):
                o3, _, _ = compare(alt)
                if not any(m for m in o3 if "잘못 이어짐" in m or "끊김" in m or "따로인 넷" in m):
                    sw = [f'그림 {self.devs[di]["name"]} = 넷리스트 {c["name"]}' for di, c in sorted(alt.items())
                          if c is not pair.get(di)]
                    out2.append("[넷리스트] 힌트: 연결만 보면 소자 이름이 뒤바뀐 것 같음 → " + ", ".join(sw)
                                + " (이 짝으로 보면 연결은 일치)")
        out, info = base_out + out2, base_info + info2
        if out:
            info = [m for m in info if not m.startswith("넷 이름이 다름")]
        self._netmap = dict(s2c) if not out else {}
        if verbose:
            for line in info:
                print("ℹ " + line)
        return out

    # ---------- checks and output ----------
    def check(self) -> List[str]:
        """Overlap checks (labels vs labels, wires, symbols; supply rails) + drawing rules."""
        out = []
        T = self.texts
        for i in range(len(T)):
            for j in range(i + 1, len(T)):
                if _boxes_overlap(T[i][0], T[j][0]):
                    out.append(f'[겹침] 글자 겹침: "{T[i][1]}" ↔ "{T[j][1]}"')
                elif T[i][2] != T[j][2]:
                    # different parts' labels on the same line closer than 12 px read as one label
                    bi, bj = T[i][0], T[j][0]
                    wide = (bi[0] - 12, bi[1] + 3, bi[2] + 12, bi[3] - 3)
                    if _boxes_overlap(wide, bj):
                        out.append(f'[겹침] 글자가 너무 가까움(한 덩어리로 읽힘): "{T[i][1]}" ↔ "{T[j][1]}"')
        for b, s, owner in T:
            for p, q, o in self.segs:
                wide = (b[0] - TEXT_GAP, b[1] + 1.5, b[2] + TEXT_GAP, b[3] - 1.5)   # side clearance
                if _seg_hits_box(p, q, wide, pad=0):
                    out.append(f'[겹침] 글자가 선에 닿음(또는 {TEXT_GAP} px 안으로 붙음): "{s}" (선 {_xy(p)}→{_xy(q)})')
                    break
            if owner and owner in self._dev_names():
                box4 = (b[0] - DEV_TEXT_GAP, b[1] - DEV_TEXT_GAP, b[2] + DEV_TEXT_GAP, b[3] + DEV_TEXT_GAP)
                for p, q, o in self.segs:
                    if o != owner and _seg_hits_box(p, q, box4, pad=0) and not _seg_hits_box(p, q, b, pad=0):
                        out.append(f'[겹침] 소자 글자가 선에 너무 붙음({DEV_TEXT_GAP} px 안): "{s}" (선 {_xy(p)}→{_xy(q)}) '
                                   f'→ 소자나 선을 옮기세요')
                        break
            for bb, o in self.bodies:
                if o == owner and o:
                    continue
                if _boxes_overlap(b, bb, pad=1.5):
                    out.append(f'[겹침] 글자가 기호 위에 있음: "{s}" ↔ {o}')
                    break
                if _boxes_overlap((b[0] - TEXT_GAP, b[1] + 1.5, b[2] + TEXT_GAP, b[3] - 1.5), bb, pad=0):
                    out.append(f'[겹침] 글자가 기호에 붙음({TEXT_GAP} px 안): "{s}" ↔ {o}')
                    break
        # supply rails: every lead that reaches a rail's height must land on the rail itself
        for ry, rx1, rx2, rname in self.rails:
            for p, q, o in self.segs:
                for e in (p, q):
                    if e[1] == ry and p[0] == q[0] and not (rx1 <= e[0] <= rx2):
                        out.append(f'[겹침] {rname} 레일 밖에서 끝난 선: x={e[0]:g} (레일 {rx1:g}~{rx2:g}) → 레일을 늘리세요')
        if self.rails and any(o == "gnd" for _, o in self.bodies):
            out.append("[겹침] 레일이 있는데 접지 기호(gnd)도 씀 → 낮은 전위는 VSS/GND 레일 하나로 잇는 것이 원칙")
        return out + self.check_rules()

    def _dev_names(self):
        return {d["name"] for d in self.devs if d["typ"] in "MQRCLDIVG"}

    def _bounds(self):
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        m = self.margin
        return math.floor(min(xs) - m), math.floor(min(ys) - m), math.ceil(max(xs) - min(xs) + 2 * m), math.ceil(max(ys) - min(ys) + 2 * m)

    def svg(self, theme="light") -> str:
        """theme: light | dark | auto (follows the viewer's system setting)."""
        x, y, w, h = self._bounds()
        cls = {"light": "schem", "dark": "schem dark", "auto": "schem auto"}[theme]
        return (f'<svg xmlns="http://www.w3.org/2000/svg" class="{cls}" viewBox="{x} {y} {w} {h}" '
                f'width="{w}" height="{h}" role="img" aria-label="{html.escape(self.title)}">'
                f'<style>{CSS}</style><rect class="bgfill" x="{x}" y="{y}" width="{w}" height="{h}"/>'
                + self._fill_nets("".join(self.parts)) + "</svg>")

    def _fill_nets(self, body):
        """Replace data-net placeholders: wires, dots, ports and labels get data-net="<net>"
        (the netlist's name for it after a passing check_netlist)."""
        C = self._connect()
        pin_net = {key: self._net_of(C, node) for key, node in C["pin_node"].items()}
        dev_index = {id(d): i for i, d in enumerate(self.devs)}

        def at(xy):
            for i, (p, q, wi) in enumerate(C["segs"]):
                if _on_seg(xy, p, q):
                    return self._net_of(C, i)
            for k, (xy2, kind, _) in enumerate(C["pts"]):
                if kind != "dot" and (_same(xy, xy2)):
                    return self._net_of(C, C["nS"] + k)
            for k, (xy2, kind, _) in enumerate(C["pts"]):
                if kind in ("label", "port", "tag") and _same(xy, xy2) and C["on_lead"][k]:
                    return self._net_of(C, C["nS"] + k)
            return None

        def net_for(r):
            if r["kind"] == "wire":
                node = C["first_seg"].get(r["wid"])
                return None if node is None else self._net_of(C, node)
            if r["kind"] == "pt":
                return at(r["xy"])
            d = r.get("dev")
            if d is not None:
                di = dev_index[id(d)]
                for t, xy in d["pins"].items():
                    if any(_same(xy, p) for p in r["pts"]):
                        return pin_net.get((di, t))
            return None

        named = self._named_nets(C)

        def sub(m):
            n = net_for(self._refs[int(m.group(1))])
            if n is None or (n not in self._netmap and n not in named):
                return ""            # unnamed nets get no data-net (their n1, n2 … are not stable)
            return f' data-net="{html.escape(self._netmap.get(n, n))}"'
        return re.sub(r"\x00(\d+)\x00", sub, body)

    def save(self, stem, png=True, theme="light", scale=2, strict=False, netlist=None, subckt=None,
             cells=None) -> List[str]:
        """Write <stem>.svg (and <stem>.png). Prints and returns every problem found:
        [겹침] label overlaps, [규칙] drawing rules, [넷리스트] connectivity vs netlist (if given),
        [셀] block pins vs the cells' own drawings (cells={"cell": Schematic}, if given).
        strict=True exits with code 1 when anything is wrong."""
        stem = Path(stem).expanduser()
        stem.parent.mkdir(parents=True, exist_ok=True)
        problems = self.check()
        if netlist:
            problems += self.check_netlist(netlist, subckt)
        if cells:
            problems += self.check_cells(cells)
        svg = self.svg(theme)
        stem.with_suffix(".svg").write_text(svg, encoding="utf-8")
        png_ok = png and _png(svg, stem.with_suffix(".png"), scale)
        for p in problems:
            print("⚠ " + p)
        print(f"저장: {stem.with_suffix('.svg')}" + (f", {stem.with_suffix('.png')}" if png_ok else "")
              + ("  " + _summary(problems, bool(netlist), self.rules, bool(cells))))
        if strict and problems:
            raise SystemExit(1)
        return problems



def _summary(problems, netlist, rules, cells=False):
    cats = [("겹침", "[겹침]")] + ([("규칙", "[규칙]")] if rules else []) + ([("넷리스트", "[넷리스트]")] if netlist else []) \
        + ([("셀", "[셀]")] if cells else [])
    if not problems:
        return "(" + "·".join(c for c, _ in cats) + " 검사 통과)"
    n = {c: sum(p.startswith(t) for p in problems) for c, t in cats}
    return f"(문제 {len(problems)}건: " + ", ".join(f"{c} {k}" for c, k in n.items() if k) + ")"

_MODEL_KIND = (("pmos", "pmos"), ("pfet", "pmos"), ("pch", "pmos"), ("nmos", "nmos"), ("nfet", "nmos"),
               ("nch", "nmos"), ("pnp", "pnp"), ("npn", "npn"))
_SI = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6,
       "g": 1e9, "t": 1e12}


def _kind_of(model):
    m = (model or "").lower()
    for k, v in _MODEL_KIND:
        if k in m:
            return v
    return None


def _si(v):
    """'24u' -> 2.4e-05, '1.2' -> 1.2, '35.3e-6' -> 3.53e-05; None if not a number."""
    mt = re.match(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)([a-zµ]*)", str(v).strip().lower())
    if not mt:
        return None
    x, suf = float(mt.group(1)), mt.group(2)
    for k in ("meg", "f", "p", "n", "u", "µ", "m", "k", "g", "t"):
        if suf.startswith(k):
            return x * _SI[k]
    return x


def _param_diff(name, d, params):
    """MOS sizes given as numbers (w, l in µm, nf, m) vs netlist parameters, 1 % tolerance."""
    out = []
    checks = [("w", "W", 1e-6, ("w",), "µm"), ("l", "L", 1e-6, ("l",), "µm"),
              ("nf", "핑거 수", 1, ("nf", "ng"), ""), ("m", "병렬 수(m)", 1, ("m", "mult"), "")]
    for key, label, scale, cdl_keys, unit in checks:
        mine = d.get(key)
        if mine is None:
            continue
        theirs = next((params[k] for k in cdl_keys if k in params), None)
        v = _si(theirs) if theirs is not None else None
        if v is None:
            if key in ("w", "l"):
                out.append(f"[넷리스트] {name}: 넷리스트에 {label} 값이 없음 (그림 {mine:g}{unit})")
            continue
        v = v / scale
        if abs(v - mine) > 0.01 * max(abs(v), abs(mine), 1e-12):
            out.append(f"[넷리스트] {name}: {label}가 다름 (그림 {mine:g}{unit}, 넷리스트 {v:g}{unit})")
    return out


def _role_class(typ, r):
    if typ == "M":
        return "ds" if r in ("d", "s") else r
    if typ in ("R", "C", "L", "G", "I", "V"):
        return "t"
    return r


def _match_structure(sch, T, sdevs, pair, cdevs, rest_s, rest_c):
    """Pair the devices left over after name matching by their connection structure
    (colour refinement over both device–net graphs, anchored by name-matched devices and
    by nets with the same name). Returns [(device index, netlist device)]."""
    ids = {}

    def intern(x):
        return ids.setdefault(x, len(ids))
    s_roles = {di: {r: n for r, (n, _) in T[di].items() if r != "b"} for di in sdevs}
    c_roles = {id(c): {r: n for r, n in c["roles"].items() if r != "b"} for c in cdevs}
    # anchors: nets reached through fixed roles of name-matched pairs, then equal names
    anchor_s, anchor_c = {}, {}
    for di, c in pair.items():
        typ = sch.devs[di]["typ"]
        for r, sn in s_roles[di].items():
            if r in c_roles[id(c)] and _role_class(typ, r) == r:
                cn = c_roles[id(c)][r]
                if sn not in anchor_s and cn not in anchor_c:
                    a = intern(("anchor", cn))
                    anchor_s[sn], anchor_c[cn] = a, a
    s_nets = {n for d in s_roles.values() for n in d.values()}
    c_nets = {n for d in c_roles.values() for n in d.values()}
    c_low = {n.lower(): n for n in c_nets}
    for sn in s_nets:
        cn = c_low.get(sn.lower())
        if sn not in anchor_s and cn is not None and cn not in anchor_c:
            a = intern(("anchor", cn))
            anchor_s[sn], anchor_c[cn] = a, a
    ns = {n: anchor_s.get(n, intern("net")) for n in s_nets}
    nc = {n: anchor_c.get(n, intern("net")) for n in c_nets}
    matched = {id(c): di for di, c in pair.items()}
    ds = {di: intern(("dev", pair[di]["name"])) if di in pair else
          intern((sch.devs[di]["typ"], ((sch.devs[di]["cell"] or sch.devs[di]["kind"]) or "").lower()))
          for di in sdevs}
    dc = {id(c): intern(("dev", c["name"])) if id(c) in matched else intern((c["typ"], (c["kind"] or "").lower()))
          for c in cdevs}
    typ_s = {di: sch.devs[di]["typ"] for di in sdevs}
    typ_c = {id(c): c["typ"] for c in cdevs}
    for _ in range(6):
        ds = {d: intern((ds[d], tuple(sorted((_role_class(typ_s[d], r), ns[n]) for r, n in s_roles[d].items()))))
              for d in ds}
        dc = {d: intern((dc[d], tuple(sorted((_role_class(typ_c[d], r), nc[n]) for r, n in c_roles[d].items()))))
              for d in dc}
        ns2 = {n: [] for n in ns}
        for d, rr in s_roles.items():
            for r, n in rr.items():
                ns2[n].append((ds[d], _role_class(typ_s[d], r)))
        nc2 = {n: [] for n in nc}
        for d, rr in c_roles.items():
            for r, n in rr.items():
                nc2[n].append((dc[d], _role_class(typ_c[d], r)))
        ns = {n: intern((ns[n], tuple(sorted(v)))) for n, v in ns2.items()}
        nc = {n: intern((nc[n], tuple(sorted(v)))) for n, v in nc2.items()}
    by_c = {}
    for c in sorted(rest_c, key=lambda c: c["name"]):
        by_c.setdefault(dc[id(c)], []).append(c)
    out = []
    for di in sorted(rest_s, key=lambda d: sch.devs[d]["name"]):
        lst = by_c.get(ds[di])
        if lst:
            out.append((di, lst.pop(0)))
    return out


def _name_keys(n):
    """Netlist instance name -> names it may have in the drawing (MM6 -> M6, XM1 -> M1, RR1 -> R1)."""
    u = n.upper()
    keys = [u]
    if u.startswith("X"):
        keys.append(u[1:])
    if len(u) > 2 and u[0] == u[1]:
        keys.append(u[1:])
    return keys


def _cdl_roles(d, defs):
    n = d["nets"]
    t = d["typ"]
    if t == "M":
        return dict(zip("dgsb", n))
    if t == "Q":
        return dict(zip("cbe", n))
    if t == "D":
        return dict(zip(("a", "c"), n))
    if t in ("I", "V"):
        return dict(zip(("p", "n"), n))
    if t == "X":
        pins = defs.get((d["kind"] or "").lower())
        if pins is None:
            return None
        return {p.lower(): x for p, x in zip(pins, n)}
    return dict(zip(("1", "2"), n))


def _read_netlist(path, subckt=None):
    """Parse SPICE/CDL file(s). Returns (pins, devices, cell definitions {cell: pins}) of one
    subcircuit: `subckt`, the only one, or the one no other subcircuit instantiates."""
    paths = path if isinstance(path, (list, tuple)) else [path]
    lines = []
    for one in paths:
        for ln in Path(one).expanduser().read_text(encoding="utf-8", errors="replace").splitlines():
            ln = ln.split(";")[0].rstrip()
            if not ln.strip() or ln.lstrip().startswith("*"):
                continue
            if ln.lstrip().startswith("+") and lines:
                lines[-1] += " " + ln.lstrip()[1:]
            else:
                lines.append(ln.strip())
    blocks, cur, top = {}, None, []
    for ln in lines:
        tok = ln.split()
        head = tok[0].lower()
        if head == ".subckt":
            cur = tok[1]
            blocks[cur] = ([t for t in tok[2:] if "=" not in t], [])
        elif head == ".ends":
            cur = None
        elif not head.startswith("."):
            (blocks[cur][1] if cur else top).append(tok)
    defs = {k.lower(): v[0] for k, v in blocks.items()}
    if subckt is None and blocks:
        if len(blocks) == 1:
            subckt = next(iter(blocks))
        else:
            inst = {[a for a in tok[1:] if "=" not in a][-1].lower()
                    for _, body in blocks.values() for tok in body if tok[0][0].upper() == "X"}
            roots = [k for k in blocks if k.lower() not in inst]
            if len(roots) != 1:
                raise ValueError(f"subckt를 지정하세요: {', '.join(blocks)}")
            subckt = roots[0]
    if subckt is not None:
        hit = {k.lower(): k for k in blocks}.get(subckt.lower())
        if hit is None:
            raise ValueError(f"넷리스트에 .subckt {subckt}가 없습니다 (있는 것: {', '.join(blocks)})")
        pins, body = blocks[hit]
    else:
        pins, body = [], top
    devs = []
    for tok in body:
        name = tok[0]
        t = name[0].upper()
        params = {}
        for a in tok[1:]:
            if "=" in a and not a.startswith("$"):
                k, v = a.split("=", 1)
                params[k.lower()] = v
        args = [a for a in tok[1:] if not a.startswith("$") and "=" not in a]
        if t == "M":
            devs.append({"name": name, "typ": "M", "nets": args[:4], "kind": _kind_of(args[4] if len(args) > 4 else ""),
                         "params": params})
        elif t == "X":
            model = args[-1] if args else ""
            k = _kind_of(model)
            if k in ("nmos", "pmos") and len(args) >= 5 and model.lower() not in defs:
                devs.append({"name": name, "typ": "M", "nets": args[:4], "kind": k, "params": params})
            else:
                devs.append({"name": name, "typ": "X", "nets": args[:-1], "kind": model, "params": params})
        elif t == "Q":
            devs.append({"name": name, "typ": "Q", "nets": args[:3], "kind": _kind_of(args[-1]), "params": params})
        elif t == "D":
            devs.append({"name": name, "typ": "D", "nets": args[:2], "kind": None, "params": params})
        elif t in "RCLIVEGFH":
            devs.append({"name": name, "typ": {"E": "G", "F": "G", "H": "G"}.get(t, t), "nets": args[:2],
                         "kind": None, "params": params})
    return pins, devs, defs


def _find_browser() -> Optional[str]:
    """Browser executable for headless PNG capture (Chrome/Edge/Chromium, else Firefox).

    Order: $SCHEM_BROWSER, Chrome-family (macOS apps, Windows dirs, PATH), then Firefox.
    Firefox matters on RHEL/intranet machines where it is the only preinstalled browser.
    """
    import os
    env = os.environ.get("SCHEM_BROWSER")
    if env and Path(env).exists():
        return env
    cands = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"),
                 os.environ.get("LOCALAPPDATA")):
        if root:
            cands += [Path(root) / "Google/Chrome/Application/chrome.exe",
                      Path(root) / "Microsoft/Edge/Application/msedge.exe"]
    for c in cands:
        if Path(c).exists():
            return str(c)
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "chrome", "msedge", "microsoft-edge"):
        p = shutil.which(name)
        if p:
            return p
    for c in ["/Applications/Firefox.app/Contents/MacOS/firefox"] + [
            str(Path(r) / "Mozilla Firefox/firefox.exe")
            for r in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")) if r]:
        if Path(c).exists():
            return c
    return shutil.which("firefox")


def _is_firefox(browser: str) -> bool:
    return "firefox" in Path(browser).name.lower()


def _png(svg: str, out: Path, scale: int) -> bool:
    """Render svg to out with a headless browser. Returns True if the PNG was written."""
    import re
    w, h = (int(v) for v in re.search(r'width="(\d+)" height="(\d+)"', svg).groups())
    browser = _find_browser()
    if not browser:
        print("PNG 생략: Chrome/Edge/Firefox를 찾지 못했습니다 (SVG만 저장). "
              "경로는 환경변수 SCHEM_BROWSER로 지정할 수 있습니다.")
        return False
    out = out.resolve()
    if out.exists():
        out.unlink()
    with tempfile.TemporaryDirectory() as d:
        page = Path(d) / "s.html"
        if _is_firefox(browser):
            # Firefox has no device-scale flag: enlarge the SVG itself and the window.
            W, H = w * scale, h * scale
            style = f"html,body{{margin:0;overflow:hidden}}svg{{display:block;width:{W}px;height:{H}px}}"
            prof = Path(d) / "profile"
            prof.mkdir()
            cmd = [browser, "--headless", "--no-remote", "--profile", str(prof),
                   "--screenshot", str(out), f"--window-size={W},{H}"]
        else:
            style = "html,body{margin:0}svg{display:block}"
            cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                   f"--force-device-scale-factor={scale}", f"--window-size={w},{h}",
                   f"--screenshot={out}"]
        page.write_text(f'<!doctype html><meta charset="utf-8"><style>{style}</style>{svg}',
                        encoding="utf-8")
        try:
            subprocess.run(cmd + [page.as_uri()], check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=90)
        except (subprocess.SubprocessError, OSError) as e:
            print(f"PNG 실패 ({browser}): {e} — SVG만 저장")
            return False
    if not out.exists():
        print(f"PNG 실패 ({browser}): 파일이 만들어지지 않았습니다 — SVG만 저장")
    return out.exists()
