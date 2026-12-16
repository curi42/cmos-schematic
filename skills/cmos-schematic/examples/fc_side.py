"""Folded cascode + a separate NMOS hung beside the cascode branch (power-down switch MPD).
Shows how to attach a side device to a branch node without bending wires:
- a node in the middle of a stack exists only on the wire BETWEEN two devices
  (here out: M6 bottom y=270 to M8 top y=310). MOS leads (40 px up/down from cy) are part of
  the symbol, so a wire ending on a lead is not connected (the checker says so);
- T off that span with a straight wire, then put the side device on the same row as its
  neighbour (MPD at cy = 350 like M8) and drop straight down to its drain: no bends;
- put the side device outside the branch (not between the pair and the branch) and far enough
  right that its text clears the branch's bias labels; the output port moves to the far right."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("폴디드 캐스코드 + branch 옆 NMOS (MPD)")
VDD, VSS = 40, 540
L, R = 200, 680            # branch lines (left gates face left, right gates face right)
rows = [("pmos", 110, "M3", "M4", "vb1", "20/0.5 µm"),
        ("pmos", 230, "M5", "M6", "vb2", "10/0.5 µm"),
        ("nmos", 350, "M7", "M8", "vb3", "5/0.5 µm"),
        ("nmos", 450, "M9", "M10", "a", "5/1 µm")]
left, right = [], []
for kind, y, nl, nr, bias, size in rows:
    ml = s.mos(nl, L - 20, y, kind, size=size, gate=bias)
    mr = s.mos(nr, R + 20, y, kind, flip=True, size=size, gate=bias)
    left.append(ml); right.append(mr)
for col in (left, right):
    s.wire(col[0]["top"], (col[0]["top"][0], VDD))
    for up, dn in zip(col, col[1:]):
        s.wire(up["bot"], dn["top"])
    s.wire(col[-1]["bot"], (col[-1]["bot"][0], VSS))

# fold nodes P, Q and the input pair
FOLD = 170
m1 = s.mos("M1", 310, 290, "nmos", size="10/0.5 µm", gate_port="inp")
m2 = s.mos("M2", 570, 290, "nmos", flip=True, size="10/0.5 µm", gate_port="inn")
s.wire(m1["top"], (330, FOLD), (L, FOLD)); s.dot(L, FOLD)
s.wire(m2["top"], (550, FOLD), (R, FOLD)); s.dot(R, FOLD)
s.label(265, FOLD, "P", "above"); s.label(615, FOLD, "Q", "above")

# tail
bus = 350
s.wire(m1["bot"], (330, bus), (550, bus), m2["bot"])
m11 = s.mos("M11", 420, 420, "nmos", size="20/1 µm", gate="vb4")
s.wire(m11["top"], (440, bus)); s.dot(440, bus)
s.wire(m11["bot"], (440, VSS))

# node a (mirror gate), output
s.label(L, 290, "a", "left")   # named node: label only, no dot (not a junction)
OUT = 290                                     # out node: on the M6-M8 wire (y 270..310)
s.wire((R, OUT), (1040, OUT)); s.dot(R, OUT)
# side NMOS on the same row as its neighbour M8 (cy = 350); its drain (top = cy - 40 = 310) is
# reached by one straight vertical drop from a T on the out wire. Gate faces outward (right).
mpd = s.mos("MPD", 900, 350, "nmos", flip=True, size="2/0.5 µm", gate="pd")
s.wire((880, OUT), mpd["top"]); s.dot(880, OUT)
s.wire(mpd["bot"], (880, VSS))
s.dot(1000, OUT)
s.cap((1000, OUT), (1000, VSS), "CL", "1 pF")
s.port(1040, OUT, "out", "right")

s.rail(VDD, 40, 1060, "VDD")
s.rail(VSS, 40, 1060, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fc_side")
