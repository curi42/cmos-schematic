"""Charge-pump PLL, top level: a large system drawn as blocks, not transistors.
Shows the hierarchy rules for many connected instances:
- signal flows left → right in one row (PFD → CP → loop filter → VCO), output port on the right edge;
- the feedback path (VCO out → divider → PFD fb) returns in its own lane BELOW the row, never through it;
- the loop filter is drawn (R, C are part of this level), blocks are cells (cell=) whose insides
  live in their own drawings; supplies and bias pins not drawn are named with conn=;
- block pin names = the cell's subcircuit pin names, so the netlist check matches by name.
Checked against netlists/pll.cdl (cell pin definitions + top level)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

SUP = {"vdd": "VDD", "vss": "GND"}
s = Schematic("차지 펌프 PLL (최상위: 블록 연결)")
pfd = s.block("PFD", 100, 80, 100, 120, {"ref": ("left", 40), "fb": ("left", 80),
              "up": ("right", 40), "dn": ("right", 80)}, cell="pfd", conn=SUP)
cp = s.block("CP", 300, 80, 100, 120, {"up": ("left", 40), "dn": ("left", 80), "out": ("right", 60)},
             cell="cp", conn=dict(SUP, ibias="ibias"))
vco = s.block("VCO", 680, 80, 140, 120, {"vctrl": ("left", 60), "out": ("right", 60)}, cell="vco", conn=SUP)
div = s.block("DIV", 400, 400, 120, 80, {"in": ("right", 40), "out": ("left", 40)}, sub="÷N",
              cell="div", conn=SUP)

s.port(40, 120, "ref", "left"); s.wire((40, 120), pfd["ref"])
s.wire(pfd["up"], cp["up"]); s.wire(pfd["dn"], cp["dn"])
s.wire(cp["out"], vco["vctrl"]); s.label(520, 140, "vctrl", "above")

# loop filter hangs below vctrl: C2 alone, R1 + C1 in series
s.dot(460, 140); s.cap((460, 140), (460, 300), "C2", "1 pF"); s.gnd(460, 300)
s.dot(580, 140); s.res((580, 140), (580, 220), "R1", "20 kΩ")
s.cap((580, 220), (580, 300), "C1", "20 pF"); s.gnd(580, 300)

# output and feedback lane (below the filter)
s.wire(vco["out"], (920, 140)); s.port(920, 140, "fout", "right")
s.dot(880, 140); s.wire((880, 140), (880, 440), div["in"])
s.wire(div["out"], (60, 440), (60, 160), pfd["fb"]); s.label(240, 440, "fb", "above")
s.note(440, 520, "블록 안은 각 셀 회로도(pfd·cp·vco·div)에. 전원은 conn=로 이름만 연결.")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/pll", netlist=HERE / "netlists" / "pll.cdl")
