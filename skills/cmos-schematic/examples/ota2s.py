"""2-stage Miller OTA: NMOS input pair, PMOS mirror load, PMOS common-source 2nd stage, Rz + Cc compensation.
Shows: bias by net label (vb) instead of a long crossing wire, horizontal R and C, junction dots."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("2단 Miller OTA")
VDD, VSS = 50, 480

# mirror load (M3 diode, gates face each other)
m3 = s.mos("M3", 220, 130, "pmos", flip=True, size="5/0.5 µm")
m4 = s.mos("M4", 360, 130, "pmos", size="5/0.5 µm")
for m in (m3, m4):
    s.wire(m["top"], (m["top"][0], VDD))
s.wire(m3["g"], m4["g"])
gx = (m3["g"][0] + m4["g"][0]) / 2
s.wire((200, 190), (gx, 190), (gx, 130))
s.dot(200, 190); s.dot(gx, 130)

# input pair
m1 = s.mos("M1", 180, 260, "nmos", size="10/0.5 µm")
m2 = s.mos("M2", 400, 260, "nmos", flip=True, size="10/0.5 µm")
s.wire(m3["bot"], m1["top"])
s.wire(m4["bot"], m2["top"])
s.wire(m1["g"], (130, 260)); s.port(130, 260, "inp", "left")
s.wire(m2["g"], (450, 260)); s.port(450, 260, "inn", "right")

# tail and bias
bus = 330
s.wire(m1["bot"], (200, bus), (380, bus), m2["bot"])
m5 = s.mos("M5", 270, 390, "nmos", size="8/1 µm")
s.wire(m5["top"], (290, bus)); s.dot(290, bus)
s.label(290, bus, "tail", "right")
s.wire(m5["bot"], (290, VSS))
m8 = s.mos("M8", 80, 390, "nmos", flip=True, size="4/1 µm")
s.wire(m8["g"], m5["g"])
s.wire(m8["top"], (60, 320), (150, 320), (150, 390)); s.dot(60, 320); s.dot(150, 390)
s.label(195, 390, "vb", "above")
s.isource((60, VDD), (60, 320), "Ibias", "20 µA")
s.wire(m8["bot"], (60, VSS))

# 2nd stage
m6 = s.mos("M6", 620, 130, "pmos", size="40/0.5 µm")
m7 = s.mos("M7", 620, 390, "nmos", size="16/1 µm")
s.wire(m6["top"], (640, VDD))
s.wire(m6["bot"], m7["top"])
s.wire(m7["bot"], (640, VSS))
s.wire(m7["g"], (570, 390)); s.label(570, 390, "vb", "left")
# node X -> M6 gate, Miller Rz + Cc to out
s.dot(380, 200)
s.wire((380, 200), (500, 200)); s.dot(500, 200)
s.label(380, 200, "X", "left")
s.wire((500, 200), (500, 130), m6["g"])
s.res((500, 200), (580, 200), "Rz", "2 kΩ")
s.cap((580, 200), (640, 200), "Cc", "1 pF")
s.dot(640, 200)
s.wire((640, 290), (760, 290)); s.dot(640, 290); s.dot(720, 290)
s.port(760, 290, "out", "right")
s.cap((720, 290), (720, VSS), "CL", "2 pF")

s.rail(VDD, 30, 780, "VDD")
s.rail(VSS, 30, 780, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ota2s")
