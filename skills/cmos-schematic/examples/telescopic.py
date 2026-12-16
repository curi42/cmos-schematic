"""Telescopic cascode OTA: NMOS input pair, NMOS cascodes, PMOS cascode mirror load, tail M9.
Placement: two mirror-image stacks between the rails with every gate facing OUTWARD, the tail
on the axis under the pair. Every node on a current path is a straight wire; only bias gates
(vb1..vb3) and the PMOS mirror gate (a) use net labels. Checked against netlists/telescopic.cdl."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("텔레스코픽 캐스코드 OTA")
VDD, VSS = 40, 660
XL, XR = 300, 500                    # left / right stack lines, axis at x = 400
TAIL = 530
# top to bottom: PMOS mirror (gate a), PMOS cascode (vb3), NMOS cascode (vb2), input pair
rows = [("pmos", 110, "M7", "M8", "a"),
        ("pmos", 230, "M5", "M6", "vb3"),
        ("nmos", 350, "M3", "M4", "vb2"),
        ("nmos", 470, "M1", "M2", None)]
L, R = [], []
for kind, cy, nl, nr, gate in rows:
    body = "VDD" if kind == "pmos" else "VSS"
    ml = s.mos(nl, XL - 20, cy, kind, w=20, l=0.5, body=body)              # gate faces left
    mr = s.mos(nr, XR + 20, cy, kind, flip=True, w=20, l=0.5, body=body)   # gate faces right
    if gate:
        s.wire(ml["g"], (ml["g"][0] - 20, cy)); s.label(ml["g"][0] - 20, cy, gate, "left")
        s.wire(mr["g"], (mr["g"][0] + 20, cy)); s.label(mr["g"][0] + 20, cy, gate, "right")
    L.append(ml); R.append(mr)
for col, x in ((L, XL), (R, XR)):
    s.wire(col[0]["top"], (x, VDD))
    for up, dn in zip(col, col[1:]):
        s.wire(up["bot"], dn["top"])
s.label(XL, 290, "a", "right")                    # diode side of the PMOS mirror

# inputs from the outside, tail on the axis
s.wire(L[3]["g"], (210, 470)); s.port(210, 470, "inp", "left")
s.wire(R[3]["g"], (590, 470)); s.port(590, 470, "inn", "right")
s.wire(L[3]["bot"], (XL, TAIL), (XR, TAIL), R[3]["bot"])
m9 = s.mos("M9", 380, 590, "nmos", w=40, l=0.5, body="VSS")
s.wire(m9["top"], (400, TAIL)); s.dot(400, TAIL); s.label(400, TAIL, "tail", "above")
s.wire(m9["bot"], (400, VSS))
s.wire(m9["g"], (330, 590)); s.label(330, 590, "vb1", "left")

# output from the right stack (between the PMOS and NMOS cascodes)
s.wire((XR, 290), (680, 290)); s.dot(XR, 290); s.dot(640, 290)
s.port(680, 290, "out", "right")
s.cap((640, 290), (640, VSS), "CL", "1 pF", ext=True)

s.rail(VDD, 160, 700, "VDD")
s.rail(VSS, 160, 700, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/telescopic", netlist=HERE / "netlists" / "telescopic.cdl")
