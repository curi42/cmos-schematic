"""5T OTA (PMOS input pair, NMOS mirror load) — same layout as analog-tuner's viewer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("5T OTA 회로도")
VDD, VSS = 50, 470

# bias mirror: M6 diode-connected, M5 tail source
m6 = s.mos("M6", 110, 110, "pmos", flip=True, size="24/0.53 µm\n12핑거")
m5 = s.mos("M5", 300, 110, "pmos", size="96/0.53 µm\n48핑거")
s.wire(m6["top"], (m6["top"][0], VDD))
s.wire(m5["top"], (m5["top"][0], VDD))
s.wire(m6["g"], m5["g"])
jx = (m6["g"][0] + m5["g"][0]) / 2
s.wire(m6["bot"], (m6["bot"][0], 172), (jx, 172), (jx, 110))
s.dot(jx, 110)
s.dot(m6["bot"][0], 172)
s.label(m6["bot"][0], 200, "ibias", side="left")
s.isource((m6["bot"][0], 172), (m6["bot"][0], VSS), "Ibias", "외부")

# input pair
m1 = s.mos("M1", 200, 240, "pmos", size="160/0.47 µm\n80핑거")
m2 = s.mos("M2", 480, 240, "pmos", flip=True, size="160/0.47 µm\n80핑거")
bus = 185
s.wire(m5["bot"], (m5["bot"][0], bus))
s.wire(m1["top"], (m1["top"][0], bus), (m2["top"][0], bus), m2["top"])
s.dot(m5["bot"][0], bus)
s.label(m5["bot"][0], bus - 4, "tail")
s.wire(m1["g"], (m1["g"][0] - 40, 240))
s.port(m1["g"][0] - 40, 240, "inp", side="left")
s.wire(m2["g"], (m2["g"][0] + 40, 240))
s.port(m2["g"][0] + 40, 240, "inn", side="right")

# mirror load
m3 = s.mos("M3", 240, 370, "nmos", flip=True, size="8/1.45 µm\n4핑거")
m4 = s.mos("M4", 440, 370, "nmos", size="8/1.45 µm\n4핑거")
gx = (m3["g"][0] + m4["g"][0]) / 2
s.wire(m1["bot"], m3["top"])
s.wire(m3["g"], m4["g"])
s.wire((m1["bot"][0], 305), (gx, 305), (gx, 370))
s.dot(m1["bot"][0], 305)
s.dot(gx, 370)
s.label(m1["bot"][0], 305, "x", side="left")
s.wire(m3["bot"], (m3["bot"][0], VSS))
s.wire(m4["bot"], (m4["bot"][0], VSS))

# output and load
s.wire(m2["bot"], m4["top"])
s.dot(m2["bot"][0], 305)
s.wire((m2["bot"][0], 305), (620, 305))
s.port(620, 305, "out", side="right")
s.dot(570, 305)
s.cap((570, 305), (570, VSS), "CL", "1 pF (부하)")

s.rail(VSS, 40, 640, "VSS")
s.rail(VDD, 40, 640, "VDD")
s.note(350, 500, "더미 트랜지스터와 보디(벌크) 연결은 생략. 입력쌍의 보디는 tail에 연결.")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ota5t")
