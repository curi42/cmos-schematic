"""캐스코드 전류 거울: 기준 전류원 + 4개 NMOS."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("캐스코드 전류 거울")
VDD, VSS = 40, 460
# left: diode-connected reference stack, right: output stack (gates face the middle)
m3 = s.mos("M3", 180, 250, "nmos", flip=True, size="4/1 µm")
m1 = s.mos("M1", 180, 370, "nmos", flip=True, size="4/1 µm")
m4 = s.mos("M4", 360, 250, "nmos", size="4/1 µm")
m2 = s.mos("M2", 360, 370, "nmos", size="4/1 µm")
xl, xr = m3["top"][0], m4["top"][0]
s.isource((xl, VDD), (xl, 170), "Iref", "20 µA")
s.wire((xl, 170), m3["top"])
s.wire(m3["bot"], m1["top"])
s.wire(m1["bot"], (xl, VSS))
s.wire(m2["bot"], (xr, VSS))
s.wire(m4["bot"], m2["top"])
# gate ties: M3/M4 at y=250, M1/M2 at y=370; diode connections drop from the drains
gx = (m3["g"][0] + m4["g"][0]) / 2
s.wire(m3["g"], m4["g"])
s.wire(m1["g"], m2["g"])
s.wire((xl, 190), (gx, 190), (gx, 250))
s.dot(xl, 190); s.dot(gx, 250)
s.wire((xl, 310), (gx - 20, 310), (gx - 20, 370))
s.dot(xl, 310); s.dot(gx - 20, 370)
s.wire(m4["top"], (xr, 150))
s.port(xr, 150, "Iout", side="above")
s.rail(VDD, 100, 420, "VDD")
s.rail(VSS, 100, 420, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/cascode_mirror")
