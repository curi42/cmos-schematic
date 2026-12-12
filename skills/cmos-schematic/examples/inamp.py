"""3-op-amp instrumentation amplifier, drawn at the symbol level.
Shows the hierarchy rule: the same OTA cell used three times is drawn as a triangle each time;
the transistor-level cell lives in its own drawing (ota2s.py) and a note points to it."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("계측 증폭기 (3-OTA)")
# each OTA is the ota2s cell; pins not drawn (bias, supplies) are named with conn=
CELL = dict(cell="ota2s", conn={"ibias": "ibias", "vdd": "VDD", "vss": "GND"})
a1 = s.amp("A1", 200, 120, top="+", **CELL)
a2 = s.amp("A2", 200, 380, top="-", **CELL)
a3 = s.amp("A3", 600, 250, top="-", **CELL)

# inputs
s.wire(a1["inp"], (60, 100)); s.port(60, 100, "vin1", "left")
s.wire(a2["inp"], (60, 400)); s.port(60, 400, "vin2", "left")

# gain network: R1 - Rg - R2 between the two inverting inputs and outputs
s.wire(a1["inn"], (160, 140), (160, 200)); s.dot(160, 200)
s.wire(a2["inn"], (160, 360), (160, 300)); s.dot(160, 300)
s.res((160, 200), (160, 300), "Rg", "2 kΩ")
s.res((160, 200), (320, 200), "R1", "10 kΩ")
s.res((160, 300), (320, 300), "R2", "10 kΩ")
s.wire(a1["out"], (380, 120), (380, 230)); s.dot(320, 120)
s.wire((320, 200), (320, 120))
s.wire(a2["out"], (380, 380), (380, 330)); s.dot(320, 380)
s.wire((320, 300), (320, 380))

# difference stage
s.res((380, 230), (480, 230), "R3", "10 kΩ")
s.res((380, 330), (480, 330), "R5", "10 kΩ")
s.wire((480, 230), a3["inn"]); s.dot(520, 230)
s.wire((480, 330), (540, 330), (540, 270), a3["inp"]); s.dot(540, 330)
s.wire((520, 230), (520, 150))
s.res((520, 150), (720, 150), "R4", "10 kΩ")
s.wire((720, 150), (720, 250))
s.wire(a3["out"], (780, 250)); s.dot(720, 250)
s.port(780, 250, "vout", "right")
s.res((540, 330), (540, 410), "R6", "10 kΩ")
s.gnd(540, 410)

s.note(420, 475, "A1–A3은 같은 셀(2단 Miller OTA) → 트랜지스터 그림은 ota2s 참고")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/inamp",
           netlist=[HERE / "netlists" / "inamp.cdl", HERE / "netlists" / "ota2s.cdl"])
