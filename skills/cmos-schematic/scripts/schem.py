"""Hand-placed CMOS schematics as clean SVG (and PNG), in the analog-tuner style.

    import sys; sys.path.insert(0, "<skill folder>/scripts")
    from schem import Schematic

    s = Schematic("공통 소스 증폭기")
    s.rail(40, 60, 360, "VDD")
    m1 = s.mos("M1", 200, 220, "nmos", size="10/0.5 µm")
    ...
    s.save("/tmp/cs_amp")            # writes cs_amp.svg and cs_amp.png, prints overlap warnings

Coordinates are SVG pixels, y grows downward. Place parts on a 10 px grid.
Every part returns its terminal points so wires can snap to them.
The canvas is sized to the drawing automatically (plus a margin).
"""
from __future__ import annotations

import html
import math
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

CSS = """
.schem { font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Apple SD Gothic Neo", "Segoe UI", Roboto, sans-serif; }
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


class Schematic:
    def __init__(self, title: str = "회로도", margin: int = 24):
        self.title, self.margin = title, margin
        self.parts: list[str] = []
        self.texts: list[tuple[tuple, str, str]] = []   # (box, string, owner)
        self.segs: list[tuple[tuple, tuple, str]] = []  # (p, q, owner)
        self.bodies: list[tuple[tuple, str]] = []       # (box, owner) symbol bodies
        self.pts: list[tuple[float, float]] = []
        self._owner = ""
        self.rails: list[tuple] = []                    # (y, x1, x2, name)

    # ---------- primitives ----------
    def _track(self, *pts):
        self.pts.extend(pts)

    def wire(self, *pts, cls="w"):
        """Polyline through the points. Use only horizontal and vertical runs."""
        d = " ".join(f"{x:g},{y:g}" for x, y in pts)
        self.parts.append(f'<polyline class="{cls}" points="{d}"/>')
        for p, q in zip(pts, pts[1:]):
            self.segs.append((p, q, self._owner))
        self._track(*pts)

    def dot(self, x, y):
        """Junction dot. Put one wherever three or more wires meet (T-junction)."""
        self.parts.append(f'<circle class="dot" cx="{x:g}" cy="{y:g}" r="3"/>')
        self._track((x - 3, y - 3), (x + 3, y + 3))

    def text(self, x, y, s, cls="net", anchor="start", owner=None):
        self.parts.append(f'<text class="{cls}" x="{x:g}" y="{y:g}" text-anchor="{anchor}">{html.escape(s)}</text>')
        b = _text_box(x, y, s, cls, anchor)
        self.texts.append((b, s, owner if owner is not None else self._owner))
        self._track((b[0], b[1]), (b[2], b[3]))

    def label(self, x, y, s, side="right"):
        """Net name next to a wire point. side: right | left | above | below."""
        if side == "right":
            self.text(x + 6, y - 5, s, "net", "start")
        elif side == "left":
            self.text(x - 6, y - 5, s, "net", "end")
        elif side == "above":
            self.text(x, y - 8, s, "net", "middle")
        else:
            self.text(x, y + 18, s, "net", "middle")

    def note(self, x, y, s, anchor="middle"):
        self.text(x, y, s, "note", anchor)

    # ---------- supplies and ports ----------
    def rail(self, y, x1, x2, name):
        """Horizontal supply line with its name on the left (VDD on top, VSS/GND at the bottom)."""
        self.wire((x1, y), (x2, y), cls="w rail")
        self.text(x1 - 8, y + 5, name, "net", "end")
        self.rails.append((y, min(x1, x2), max(x1, x2), name))

    def port(self, x, y, name, side="left"):
        """Open circle terminal (input/output) with its name outside."""
        self.parts.append(f'<circle class="port" cx="{x:g}" cy="{y:g}" r="4"/>')
        self._track((x - 4, y - 4), (x + 4, y + 4))
        if side == "left":
            self.text(x - 10, y + 5, name, "net", "end")
        elif side == "right":
            self.text(x + 10, y + 5, name, "net", "start")
        elif side == "above":
            self.text(x, y - 10, name, "net", "middle")
        else:
            self.text(x, y + 22, name, "net", "middle")

    def gnd(self, x, y):
        """Ground symbol hanging below (x, y)."""
        self.wire((x, y), (x, y + 10))
        for i, half in enumerate((12, 8, 4)):
            yy = y + 10 + i * 5
            self.parts.append(f'<line class="w" x1="{x - half:g}" y1="{yy:g}" x2="{x + half:g}" y2="{yy:g}"/>')
        self.bodies.append(((x - 12, y + 8, x + 12, y + 22), "gnd"))
        self._track((x - 12, y), (x + 12, y + 22))

    def supply(self, x, y, name="VDD"):
        """Short T bar with a name above, for a local supply instead of a full rail."""
        self.parts.append(f'<line class="w rail" x1="{x - 12:g}" y1="{y:g}" x2="{x + 12:g}" y2="{y:g}"/>')
        self.text(x, y - 8, name, "net", "middle")
        self._track((x - 12, y), (x + 12, y))

    # ---------- devices ----------
    def mos(self, name, cx, cy, kind="nmos", flip=False, size="", label_side=None, bulk=None):
        """MOSFET. Gate faces left (right if flip=True).
        Returns terminals: g, top, bot (and d, s). nmos: top = drain, bot = source.
        pmos: top = source, bot = drain. Leads end 40 px above/below cy, 20 px beside the channel.
        Name and size go on the side away from the gate unless label_side is 'gate'.
        bulk: None (3-terminal, body implied), "s" (body tied to source, drawn),
        "out" (4-terminal: separate body lead, returned as "b", 30 px from the channel)."""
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
        self.parts.append(f'<g class="dev" data-dev="{html.escape(name)}">' + "".join(g) + "</g>")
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

    def res(self, a, b, name, value=""):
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

    def cap(self, a, b, name, value=""):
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

    def isource(self, a, b, name, value="", arrow="down"):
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

    def vsource(self, a, b, name, value=""):
        """Voltage source between two vertical points, + on the upper terminal."""
        vertical, m, _ = self._two_terminal(a, b, 32)
        x, cy = m
        self.parts.append(f'<circle class="w" cx="{x:g}" cy="{cy:g}" r="16"/>')
        self.parts.append(f'<text class="net" x="{x:g}" y="{cy - 3:g}" text-anchor="middle">+</text>')
        self.parts.append(f'<text class="net" x="{x:g}" y="{cy + 12:g}" text-anchor="middle">−</text>')
        self.bodies.append(((x - 16, cy - 16, x + 16, cy + 16), name))
        self._value_label(True, m, name, value, 24)

    def ccs(self, a, b, name, value="", kind="i", arrow="down"):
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

    def switch(self, a, b, name, closed=False):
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

    def tgate(self, a, b, name=""):
        """Transmission gate on a horizontal wire. Returns {"pg": top control (bubble, PMOS gate),
        "ng": bottom control (NMOS gate)}; each lead ends 26 px from the wire."""
        (x1, y), (x2, _) = a, b
        vertical, m, _ = self._two_terminal(a, b, 30)
        x = m[0]
        l, r = x - 15, x + 15
        self.parts.append(f'<polygon class="w" points="{l},{y - 11} {r},{y} {l},{y + 11}"/>')
        self.parts.append(f'<polygon class="w" points="{r},{y - 11} {l},{y} {r},{y + 11}"/>')
        self.parts.append(f'<circle class="bubble" cx="{x:g}" cy="{y - 10:g}" r="4"/>')
        self.wire((x, y - 14), (x, y - 26))
        self.wire((x, y + 6), (x, y + 26))
        self.bodies.append(((l, y - 14, r, y + 11), name or "TG"))
        self._track((l, y - 26), (r, y + 26))
        if name:
            self.text(l - 4, y - 16, name, "dname", "end", owner=name)
        return {"pg": (x, y - 26), "ng": (x, y + 26)}

    def amp(self, name, x, y, kind="se", top="-", value="", vcm=False, size=80):
        """Op amp / OTA triangle pointing right. (x, y) = middle of the flat input side.
        kind "se": one output; "fd": fully differential (two outputs, optional vcm pin at the bottom).
        top: sign of the upper input ("-" or "+"). Name sits inside, value (gain, cell name) above.
        Returns inputs "inn", "inp" (20 px leads), "in_top", "in_bot", and "out" or "outp", "outn"
        (plus "vcm"). Output leads end 20 px right of the tip."""
        W = size
        H = size if kind == "se" else size * 1.25
        h = H / 2
        tri = [(x, y - h), (x + W, y), (x, y + h)]
        self.parts.append('<polygon class="w" points="' + " ".join(f"{px:g},{py:g}" for px, py in tri) + '"/>')
        self.bodies.append(((x, y - h, x + W, y + h), name))
        self._track((x, y - h), (x + W, y + h))
        di = round(H * 0.25)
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
            do = round(H * 0.16)
            ex = x + W * (1 - do / h)
            for sign, yy in (("+" if top == "-" else "-", y - do), ("-" if top == "-" else "+", y + do)):
                self.wire((ex, yy), (x + W + 20, yy))
                self.parts.append(f'<text class="note" x="{ex - 16:g}" y="{yy + 5:g}" text-anchor="middle">{"−" if sign == "-" else "+"}</text>')
                t["outp" if sign == "+" else "outn"] = (x + W + 20, yy)
            if vcm:
                vx = x + W * 0.45
                vy = y + h * (1 - 0.45)
                self.wire((vx, vy), (vx, y + h + 20))
                t["vcm"] = (vx, y + h + 20)
        self.text(x + W * 0.38, y + 6, name, "dname", "middle", owner=name)
        if value:
            self.text(x, y - h - 10, value, "dsize", "start", owner=name)
        return t

    def block(self, name, x, y, w, h, pins=None, sub=""):
        """Sub-circuit box (top-left x, y). pins: {"pin": (side, offset)} with side left|right|top|bottom
        and offset along that side from the top/left corner. Each pin gets a 20 px lead and a small name
        inside the box. Returns the lead end points. Use it for a repeated cell drawn once elsewhere."""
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

    def diode(self, a, b, name, value=""):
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

    def ind(self, a, b, name, value=""):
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

    def bjt(self, name, cx, cy, kind="npn", flip=False, size=""):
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
        self.parts.append(f'<g class="dev" data-dev="{html.escape(name)}">' + "".join(g) + "</g>")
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

    def inverter(self, x, y, name=""):
        """Inverter pointing right; (x, y) = middle of its input side. Returns in, out (20 px leads)."""
        self.parts.append(f'<polygon class="w" points="{x},{y - 15} {x + 26},{y} {x},{y + 15}"/>')
        self.parts.append(f'<circle class="bubble" cx="{x + 30:g}" cy="{y:g}" r="4"/>')
        self.wire((x - 20, y), (x, y)); self.wire((x + 34, y), (x + 54, y))
        self.bodies.append(((x, y - 15, x + 34, y + 15), name or "INV"))
        self._track((x, y - 15), (x + 34, y + 15))
        if name:
            self.text(x + 12, y - 22, name, "dname", "middle", owner=name)
        return {"in": (x - 20, y), "out": (x + 54, y)}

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
        self.wire((out, y), (out + 20, y))
        t = {"out": (out + 20, y)}
        for key, yy in (("in1", y - 9), ("in2", y + 9)):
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

    def mux(self, name, x, y, n=2, labels=None):
        """Multiplexer (trapezoid), top-left (x, y), inputs on the left 30 px apart, select at the bottom,
        output on the right. labels: input names drawn inside (default 0, 1, …).
        Returns in0..in{n-1}, sel, out (20 px leads)."""
        w, h = 40, 30 * n + 20
        pts = [(x, y), (x + w, y + 12), (x + w, y + h - 12), (x, y + h)]
        self.parts.append('<polygon class="w" points="' + " ".join(f"{a:g},{b:g}" for a, b in pts) + '"/>')
        self.bodies.append(((x, y, x + w, y + h), name))
        self._track((x, y), (x + w, y + h))
        t = {}
        for i in range(n):
            yy = y + 25 + 30 * i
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

    # ---------- checks and output ----------
    def check(self) -> list[str]:
        """Find labels that overlap each other, cross wires, or sit on a symbol."""
        out = []
        T = self.texts
        for i in range(len(T)):
            for j in range(i + 1, len(T)):
                if _boxes_overlap(T[i][0], T[j][0]):
                    out.append(f'글자 겹침: "{T[i][1]}" ↔ "{T[j][1]}"')
                elif T[i][2] != T[j][2]:
                    # different parts' labels on the same line closer than 12 px read as one label
                    bi, bj = T[i][0], T[j][0]
                    wide = (bi[0] - 12, bi[1] + 3, bi[2] + 12, bi[3] - 3)
                    if _boxes_overlap(wide, bj):
                        out.append(f'글자가 너무 가까움(한 덩어리로 읽힘): "{T[i][1]}" ↔ "{T[j][1]}"')
        for b, s, owner in T:
            for p, q, o in self.segs:
                if _seg_hits_box(p, q, b, pad=1.5):
                    out.append(f'글자가 선에 닿음: "{s}" (선 {p}→{q})')
                    break
            for bb, o in self.bodies:
                if o == owner and o:
                    continue
                if _boxes_overlap(b, bb, pad=1.5):
                    out.append(f'글자가 기호 위에 있음: "{s}" ↔ {o}')
                    break
        # supply rails: every lead that reaches a rail's height must land on the rail itself
        for ry, rx1, rx2, rname in self.rails:
            for p, q, o in self.segs:
                for e in (p, q):
                    if e[1] == ry and p[0] == q[0] and not (rx1 <= e[0] <= rx2):
                        out.append(f'{rname} 레일 밖에서 끝난 선: x={e[0]:g} (레일 {rx1:g}~{rx2:g}) → 레일을 늘리세요')
        if self.rails and any(o == "gnd" for _, o in self.bodies):
            out.append("레일이 있는데 접지 기호(gnd)도 씀 → 낮은 전위는 VSS/GND 레일 하나로 잇는 것이 원칙")
        return out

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
                + "".join(self.parts) + "</svg>")

    def save(self, stem, png=True, theme="light", scale=2, strict=False) -> list[str]:
        """Write <stem>.svg (and <stem>.png). Prints and returns overlap warnings."""
        stem = Path(stem).expanduser()
        stem.parent.mkdir(parents=True, exist_ok=True)
        problems = self.check()
        svg = self.svg(theme)
        stem.with_suffix(".svg").write_text(svg, encoding="utf-8")
        if png:
            _png(svg, stem.with_suffix(".png"), scale)
        for p in problems:
            print("⚠ " + p)
        print(f"저장: {stem.with_suffix('.svg')}" + (f", {stem.with_suffix('.png')}" if png else "")
              + (f"  (문제 {len(problems)}건)" if problems else "  (겹침 없음)"))
        if strict and problems:
            raise SystemExit(1)
        return problems


CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def _png(svg: str, out: Path, scale: int):
    import re
    w, h = (int(v) for v in re.search(r'width="(\d+)" height="(\d+)"', svg).groups())
    chrome = CHROME if Path(CHROME).exists() else shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        print("PNG 생략: Chrome이 없습니다 (SVG만 저장)")
        return
    with tempfile.TemporaryDirectory() as d:
        page = Path(d) / "s.html"
        page.write_text(f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0}}svg{{display:block}}</style>{svg}',
                        encoding="utf-8")
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        f"--force-device-scale-factor={scale}", f"--window-size={w},{h}",
                        f"--screenshot={out}", page.as_uri()],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
