"""Folded-cascode OTA with a PMOS input pair — the vertical mirror image of folded_cascode.py.
Textbook placement: cascode branches at the outside, input pair + tail on the symmetry axis.
With PMOS inputs the tail source sits ABOVE the pair (near VDD) and the drains fold DOWN into the
NMOS current sources (P, Q). The left branch is the diode side of the PMOS mirror (node a),
the right branch gives the output. Checked against netlists/fc_pmos.cdl."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("폴디드 캐스코드 OTA (PMOS 입력)")
VDD, VSS = 40, 530
L, R = 200, 800            # branch lines (axis at x = 500)
TAIL, FOLD = 180, 400      # tail bus above the pair, fold nodes P/Q
OUT = 290                  # output node height on the right branch

# branches, top to bottom: PMOS mirror, PMOS cascode, NMOS cascode, NMOS current source
rows = [("pmos", 110, "M5", "M6", "a", 10, "VDD"),
        ("pmos", 230, "M7", "M8", "vb1", 10, "VDD"),
        ("nmos", 350, "M9", "M10", "vb2", 10, "VSS"),
        ("nmos", 460, "M3", "M4", "vb3", 20, "VSS")]
left, right = [], []
for kind, cy, nl, nr, bias, w, body in rows:
    ml = s.mos(nl, L - 20, cy, kind, w=w, l=0.5, body=body)
    mr = s.mos(nr, R + 20, cy, kind, flip=True, w=w, l=0.5, body=body)
    s.wire(ml["g"], (ml["g"][0] - 20, cy)); s.label(ml["g"][0] - 20, cy, bias, "left")
    s.wire(mr["g"], (mr["g"][0] + 20, cy)); s.label(mr["g"][0] + 20, cy, bias, "right")
    left.append(ml); right.append(mr)
for col, x in ((left, L), (right, R)):
    s.wire(col[0]["top"], (x, VDD))
    for up, dn in zip(col, col[1:]):
        s.wire(up["bot"], dn["top"])
    s.wire(col[-1]["bot"], (x, VSS))
s.label(L, OUT, "a", "left")               # mirror node: named here, used at the M5/M6 gates

# input pair + tail on the axis
m0 = s.mos("M0", 480, 110, "pmos", w=40, l=0.5, body="VDD")
s.wire(m0["top"], (500, VDD))
s.wire(m0["g"], (430, 110)); s.label(430, 110, "vb0", "left")
m1 = s.mos("M1", 380, 240, "pmos", w=20, l=0.5, body="tail")
m2 = s.mos("M2", 620, 240, "pmos", flip=True, w=20, l=0.5, body="tail")
s.wire(m0["bot"], (500, TAIL)); s.dot(500, TAIL); s.label(500, TAIL - 6, "tail")
s.wire(m1["top"], (400, TAIL), (600, TAIL), m2["top"])
s.wire(m1["g"], (320, 240)); s.port(320, 240, "inp", "left")
s.wire(m2["g"], (680, 240)); s.port(680, 240, "inn", "right")
s.wire(m1["bot"], (400, FOLD), (L, FOLD)); s.dot(L, FOLD); s.label(300, FOLD, "P", "above")
s.wire(m2["bot"], (600, FOLD), (R, FOLD)); s.dot(R, FOLD); s.label(700, FOLD, "Q", "above")

# output
s.wire((R, OUT), (980, OUT)); s.dot(R, OUT); s.dot(940, OUT)
s.port(980, OUT, "out", "right")
s.cap((940, OUT), (940, VSS), "CL", "1 pF", ext=True)

s.rail(VDD, 40, 1000, "VDD")
s.rail(VSS, 40, 1000, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fc_pmos", netlist=HERE / "netlists" / "fc_pmos.cdl")
