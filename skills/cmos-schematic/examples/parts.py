"""Parts sheet: every symbol in schem.py once, for checking the look after a change."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("소자 모음", rules=False)   # 기호 모음: 연결 규칙은 검사하지 않음
# row 1: MOSFET variants
s.mos("M1", 60, 80, "nmos", size="3단자")
s.mos("M2", 240, 80, "nmos", size="바디=소스", bulk="s")
b = s.mos("M3", 420, 80, "nmos", size="4단자", bulk="out")
s.label(*b["b"], "VSUB", "right")
b = s.mos("M4", 680, 80, "pmos", size="4단자", bulk="out")
s.label(*b["b"], "VDD", "right")
# row 2: passives and sources (vertical)
y1, y2 = 190, 270
s.res((40, y1), (40, y2), "R1", "10 kΩ")
s.cap((160, y1), (160, y2), "C1", "1 pF")
s.isource((280, y1), (280, y2), "I1", "10 µA")
s.vsource((400, y1), (400, y2), "V1", "0.9 V")
s.ccs((520, y1), (520, y2), "G1", "gm·vgs")
s.ccs((660, y1), (660, y2), "E1", "A·vin", kind="v")
# row 3: switch, transmission gate, ground, supply
y = 360
s.switch((20, y), (100, y), "φ1")
s.switch((160, y), (240, y), "φ2", closed=True)
t = s.tgate((300, y), (400, y), "TG1")
s.label(*t["pg"], "φ1b", "above"); s.label(*t["ng"], "φ1", "below")
s.gnd(480, y)
s.supply(560, y, "VDD")
# row 4: amplifiers and a sub-circuit block
y = 520
a = s.amp("A1", 60, y, value="OTA")
a = s.amp("A2", 280, y, kind="fd", value="완전차동", vcm=True)
s.label(*a["vcm"], "Vcm", "below")
k = s.block("OTA", 540, y - 50, 120, 100, {"inp": ("left", 30), "inn": ("left", 70), "out": ("right", 50), "ib": ("bottom", 60)}, sub="5T, ×4")
# row 5: diode, BJTs, inductor, logic, annotations
y = 700
s.diode((40, y - 40), (40, y + 40), "D1")
s.bjt("Q1", 140, y, "npn", size="×1")
s.bjt("Q2", 290, y, "pnp", size="×8")
s.ind((420, y - 40), (420, y + 40), "L1", "2 nH")
inv = s.inverter(540, y, "INV")
g1 = s.gate("nand", 680, y - 40, "NAND")
g2 = s.gate("nor", 680, y + 40, "NOR")
s.wire((860, y - 50), (860, y + 50))
s.iarrow((860, y - 50), (860, y - 10), "ID")
s.vmark((860, y + 5), (860, y + 50), "VDS")
# row 6: sequential and selection blocks
y = 850
s.ff("FF1", 40, y, "dff")
s.ff("L1", 200, y, "latch", qb=False)
s.ff("SR1", 360, y, "sr")
s.ff("FF2", 520, y, "dff", reset=True)
s.mux("MUX1", 680, y, 2)
s.mux("MUX2", 820, y - 10, 4)

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/parts")
