"""CMOS bandgap reference: substrate PNPs (×1, ×8), op amp forcing X = Y, PMOS current mirror.
Shows: bjt(), op amp symbol inside a transistor-level circuit, gate net label (vg) to avoid a wire
through M2 and current arrows (I)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("밴드갭 기준전압 (PTAT + CTAT)")
VDD, GND = 40, 520

# PMOS mirror: M1 and M2 gates face each other, M3 gets vg by net label
m1 = s.mos("M1", 220, 110, "pmos", flip=True, size="10/2 µm")
m2 = s.mos("M2", 380, 110, "pmos", size="10/2 µm")
m3 = s.mos("M3", 560, 110, "pmos", size="10/2 µm")
for m in (m1, m2, m3):
    s.wire(m["top"], (m["top"][0], VDD))
s.wire(m1["g"], m2["g"]); s.dot(350, 110)
s.wire(m3["g"], (510, 110)); s.label(510, 110, "vg", "left")

# op amp: X -> (−), Y -> (+), output drives the mirror gates
a = s.amp("A1", 250, 250, top="-")
s.wire(a["out"], (350, 250), (350, 110))
s.label(350, 180, "vg", "right")
X, Y = (200, 230), (400, 310)
s.wire(m1["bot"], (200, 400 - 20)); s.dot(*X)
s.wire(X, a["inn"])
s.wire(m2["bot"], (400, 310)); s.dot(*Y)
s.wire(Y, (220, 310), (220, 270), a["inp"])
s.label(200, 230, "X", "left"); s.label(400, 300, "Y", "right")
s.iarrow((200, 160), (200, 200), "I")
s.iarrow((400, 160), (400, 200), "I")

# BJTs (diode-connected substrate PNPs: base and collector to ground)
q1 = s.bjt("Q1", 180, 420, "pnp", size="×1")
q2 = s.bjt("Q2", 380, 420, "pnp", size="×8")
s.res((400, 310), (400, 380), "R1", "ΔVBE/I")

# output branch: VREF = VBE3 + I·R2
s.wire(m3["bot"], (580, 220)); s.dot(580, 220)
s.res((580, 220), (580, 380), "R2")
q3 = s.bjt("Q3", 560, 420, "pnp", size="×1")
s.wire((580, 220), (680, 220)); s.port(680, 220, "VREF", "right")
s.iarrow((580, 160), (580, 200), "I")

for q in (q1, q2, q3):
    s.wire(q["b"], (q["b"][0], GND))
    s.wire(q["bot"], (q["bot"][0], GND))

s.rail(VDD, 60, 720, "VDD")
s.rail(GND, 60, 720, "GND")
s.note(390, 555, "VREF ≈ VBE3 + (R2/R1)·VT·ln 8  →  온도 계수 0 근처 (약 1.2 V)")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/bandgap")
