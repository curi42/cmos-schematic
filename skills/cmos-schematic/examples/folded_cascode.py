"""Folded-cascode OTA: NMOS input pair folded into PMOS cascodes, low-voltage NMOS cascode mirror.
Textbook placement: the two cascode branches stand at the outside, the input pair and its tail
sit in the middle between them, so each drain folds straight into the branch next to it (P, Q)
and the tail is one short wire. Do not spread the input pair to the edges.
Shows: outer gates with bias net labels (vb1..vb4) so the middle stays free for the input pair,
and a net label ("a") instead of a long wire that would cross three bias stubs."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("폴디드 캐스코드 OTA")
VDD, VSS = 40, 540
L, R = 200, 680            # branch lines (left gates face left, right gates face right)
rows = [("pmos", 110, "M3", "M4", "vb1", "20/0.5 µm"),
        ("pmos", 230, "M5", "M6", "vb2", "10/0.5 µm"),
        ("nmos", 350, "M7", "M8", "vb3", "5/0.5 µm"),
        ("nmos", 450, "M9", "M10", "a", "5/1 µm")]
left, right = [], []
for kind, y, nl, nr, bias, size in rows:
    ml = s.mos(nl, L - 20, y, kind, size=size)
    mr = s.mos(nr, R + 20, y, kind, flip=True, size=size)
    s.wire(ml["g"], (ml["g"][0] - 20, y)); s.label(ml["g"][0] - 20, y, bias, "left")
    s.wire(mr["g"], (mr["g"][0] + 20, y)); s.label(mr["g"][0] + 20, y, bias, "right")
    left.append(ml); right.append(mr)
for col in (left, right):
    s.wire(col[0]["top"], (col[0]["top"][0], VDD))
    for up, dn in zip(col, col[1:]):
        s.wire(up["bot"], dn["top"])
    s.wire(col[-1]["bot"], (col[-1]["bot"][0], VSS))

# fold nodes P, Q and the input pair
FOLD = 170
m1 = s.mos("M1", 310, 290, "nmos", size="10/0.5 µm")
m2 = s.mos("M2", 570, 290, "nmos", flip=True, size="10/0.5 µm")
s.wire(m1["top"], (330, FOLD), (L, FOLD)); s.dot(L, FOLD)
s.wire(m2["top"], (550, FOLD), (R, FOLD)); s.dot(R, FOLD)
s.label(265, FOLD, "P", "above"); s.label(615, FOLD, "Q", "above")
s.wire(m1["g"], (260, 290)); s.port(260, 290, "inp", "left")
s.wire(m2["g"], (620, 290)); s.port(620, 290, "inn", "right")

# tail
bus = 350
s.wire(m1["bot"], (330, bus), (550, bus), m2["bot"])
m11 = s.mos("M11", 420, 420, "nmos", size="20/1 µm")
s.wire(m11["top"], (440, bus)); s.dot(440, bus)
s.wire(m11["bot"], (440, VSS))
s.wire(m11["g"], (370, 420)); s.label(370, 420, "vb4", "left")

# node a (mirror gate), output
s.label(L, 290, "a", "left")   # named node: label only, no dot (not a junction)
s.wire((R, 290), (860, 290)); s.dot(R, 290); s.dot(820, 290)
s.port(860, 290, "out", "right")
s.cap((820, 290), (820, VSS), "CL", "1 pF")

s.rail(VDD, 40, 880, "VDD")
s.rail(VSS, 40, 880, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/folded_cascode")
