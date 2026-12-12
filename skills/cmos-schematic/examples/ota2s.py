"""2-stage Miller OTA (PMOS input pair, NMOS mirror load, NMOS common-source 2nd stage with a
PMOS current source, Rz + Cc compensation) — same circuit as netlists/ota2s.cdl.
Shows: bias by net label (ibias) instead of a long crossing wire, horizontal R and C in series,
a named internal node (cz), connectivity check against the CDL."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("2단 Miller OTA")
VDD, VSS = 50, 470

# 1st stage: bias mirror, PMOS input pair, NMOS mirror load (same as ota5t)
m6 = s.mos("M6", 110, 110, "pmos", flip=True, w=80, l=1.86, nf=40, body="VDD")
m5 = s.mos("M5", 300, 110, "pmos", w=320, l=1.86, nf=160, body="VDD")
for m in (m6, m5):
    s.wire(m["top"], (m["top"][0], VDD))
s.wire(m6["g"], m5["g"])
s.wire(m6["bot"], (90, 170), (200, 170), (200, 110))
s.dot(200, 110); s.dot(90, 170)
s.label(90, 200, "ibias", "left")
s.isource((90, 170), (90, VSS), "Ibias", "외부", ext=True)

m1 = s.mos("M1", 200, 240, "pmos", w=128, l=0.72, nf=64, body="tail")
m2 = s.mos("M2", 480, 240, "pmos", flip=True, w=128, l=0.72, nf=64, body="tail")
bus = 190
s.wire(m5["bot"], (320, bus)); s.dot(320, bus)
s.wire(m1["top"], (220, bus), (460, bus), m2["top"])
s.label(320, bus - 6, "tail")
s.wire(m1["g"], (130, 240)); s.port(130, 240, "inn", "left")
s.wire(m2["g"], (550, 240)); s.port(550, 240, "inp", "right")

m3 = s.mos("M3", 240, 370, "nmos", flip=True, w=8, l=2.05, nf=4, body="VSS")
m4 = s.mos("M4", 440, 370, "nmos", w=8, l=2.05, nf=4, body="VSS")
s.wire(m1["bot"], m3["top"])
s.wire(m3["g"], m4["g"])
s.wire((220, 300), (340, 300), (340, 370)); s.dot(220, 300); s.dot(340, 370)
s.label(220, 300, "x", "left")
s.wire(m3["bot"], (220, VSS)); s.wire(m4["bot"], (460, VSS))
s.wire(m2["bot"], m4["top"])

# out1 -> 2nd-stage gate (down) and Miller network (up)
s.dot(460, 300); s.label(460, 300, "out1", "right")
s.wire((460, 300), (590, 300)); s.dot(590, 300)
m8 = s.mos("M8", 760, 110, "pmos", w=800, l=1.86, nf=400, body="VDD")
m7 = s.mos("M7", 760, 410, "nmos", w=20, l=0.4, nf=10, body="VSS")
s.wire((590, 300), (590, 410), m7["g"])
s.wire((590, 300), (590, 200))
s.wire(m8["top"], (780, VDD))
s.wire(m8["g"], (700, 110)); s.label(700, 110, "ibias", "left")
s.wire(m8["bot"], m7["top"])
s.wire(m7["bot"], (780, VSS))

# Miller compensation: out1 -> R1 (Rz) -> cz -> C1 (Cc) -> out
s.res((590, 200), (650, 200), "R1", "2.3 kΩ")
s.wire((650, 200), (690, 200)); s.label(670, 200, "cz", "below")
s.cap((690, 200), (780, 200), "C1", "1.2 pF")
s.dot(780, 200)
s.wire((780, 280), (920, 280)); s.dot(780, 280); s.dot(880, 280)
s.port(920, 280, "out", "right")
s.cap((880, 280), (880, VSS), "CL", "1 pF (부하)", ext=True)

s.rail(VDD, 40, 940, "VDD")
s.rail(VSS, 40, 940, "VSS")
s.note(470, 500, "R1 = Rz, C1 = Cc (Miller 보상). 더미 트랜지스터는 생략. 1단 입력쌍의 보디는 tail에 연결.")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ota2s", netlist=HERE / "netlists" / "ota2s.cdl")
