"""5T OTA (PMOS input pair, NMOS mirror load) — same layout as analog-tuner's viewer.
Shows: connectivity check against the CDL netlist (netlists/ota5t.cdl), body nets with body=,
test-bench parts (bias source, load C) marked ext=True."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("5T OTA 회로도")
VDD, VSS = 50, 470

# bias mirror: M6 diode-connected, M5 tail source
m6 = s.mos("M6", 110, 110, "pmos", flip=True, w=24, l=0.53, nf=12, body="VDD")
m5 = s.mos("M5", 300, 110, "pmos", w=96, l=0.53, nf=48, body="VDD")
s.wire(m6["top"], (m6["top"][0], VDD))
s.wire(m5["top"], (m5["top"][0], VDD))
s.wire(m6["g"], m5["g"])
jx = 200
s.wire(m6["bot"], (m6["bot"][0], 170), (jx, 170), (jx, 110))
s.dot(jx, 110)
s.dot(m6["bot"][0], 170)
s.wire((m6["bot"][0], 170), (m6["bot"][0], 210)); s.dot(m6["bot"][0], 210)
s.wire((m6["bot"][0], 210), (40, 210)); s.port(40, 210, "ibias", side="left")
s.isource((m6["bot"][0], 210), (m6["bot"][0], VSS), "Ibias", "외부", ext=True)

# input pair (body tied to tail)
m1 = s.mos("M1", 200, 240, "pmos", w=160, l=0.47, nf=80, body="tail")
m2 = s.mos("M2", 480, 240, "pmos", flip=True, w=160, l=0.47, nf=80, body="tail")
bus = 190
s.wire(m5["bot"], (m5["bot"][0], bus))
s.wire(m1["top"], (m1["top"][0], bus), (m2["top"][0], bus), m2["top"])
s.dot(m5["bot"][0], bus)
s.label(m5["bot"][0], bus - 6, "tail")
s.wire(m1["g"], (m1["g"][0] - 40, 240))
s.port(m1["g"][0] - 40, 240, "inp", side="left")
s.wire(m2["g"], (m2["g"][0] + 40, 240))
s.port(m2["g"][0] + 40, 240, "inn", side="right")

# mirror load
m3 = s.mos("M3", 240, 370, "nmos", flip=True, w=8, l=1.45, nf=4, body="VSS")
m4 = s.mos("M4", 440, 370, "nmos", w=8, l=1.45, nf=4, body="VSS")
gx = (m3["g"][0] + m4["g"][0]) / 2
s.wire(m1["bot"], m3["top"])
s.wire(m3["g"], m4["g"])
s.wire((m1["bot"][0], 300), (gx, 300), (gx, 370))
s.dot(m1["bot"][0], 300)
s.dot(gx, 370)
s.label(m1["bot"][0], 300, "x", side="left")
s.wire(m3["bot"], (m3["bot"][0], VSS))
s.wire(m4["bot"], (m4["bot"][0], VSS))

# output and load
s.wire(m2["bot"], m4["top"])
s.dot(m2["bot"][0], 300)
s.wire((m2["bot"][0], 300), (620, 300))
s.port(620, 300, "out", side="right")
s.dot(570, 300)
s.cap((570, 300), (570, VSS), "CL", "1 pF (부하)", ext=True)

s.rail(VSS, 20, 640, "VSS")
s.rail(VDD, 20, 640, "VDD")
s.note(350, 500, "더미 트랜지스터는 생략. 입력쌍의 보디는 tail에 연결.")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ota5t", netlist=HERE / "netlists" / "ota5t.cdl")
