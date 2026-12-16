"""LDO regulator: error amplifier (the ota5t cell, drawn as a symbol) + PMOS pass device +
resistor divider. Shows a transistor-level part (MP) next to a cell symbol (A1, cell="ota5t",
pins not drawn — bias and supplies — given with conn=), and a feedback path that returns
BELOW the amplifier so nothing crosses. The PMOS pass device inverts, so feedback goes to (+).
Checked against netlists/ldo.cdl + netlists/ota5t.cdl (the cell's own pins), and — without any
netlist — against the cell's own drawing: cells={"ota5t": <the Schematic built in ota5t.py>}."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402
sys.path.insert(0, str(HERE))
import ota5t  # noqa: E402  (the cell's drawing; importing builds it without saving)

s = Schematic("LDO 레귤레이터")
VDD, VSS = 40, 480
a = s.amp("A1", 160, 200, top="-", value="ota5t",
          cell="ota5t", conn={"ibias": "ibias", "vdd": "VDD", "vss": "VSS"})
s.wire(a["inn"], (80, 180)); s.port(80, 180, "vref", "left")

# pass device: gate driven by the amplifier, source on VDD, drain = vout
mp = s.mos("MP", 380, 200, "pmos", w=1000, l=0.5, body="VDD")
s.wire(a["out"], mp["g"]); s.label(300, 200, "gate", "above")
s.wire(mp["top"], (400, VDD))
s.wire(mp["bot"], (400, 270))

# divider in the drain column, feedback back to (+) under the amplifier
s.res((400, 270), (400, 350), "R1", "300 kΩ")
s.res((400, 350), (400, 440), "R2", "100 kΩ")
s.wire((400, 440), (400, VSS))
s.wire((400, 350), (140, 350), a["inp"]); s.dot(400, 350); s.label(260, 350, "fb", "above")

# output, load capacitor and load current (test bench)
s.wire((400, 270), (640, 270)); s.dot(400, 270); s.dot(500, 270); s.dot(580, 270)
s.port(640, 270, "vout", "right")
s.cap((500, 270), (500, VSS), "CL", "1 µF", ext=True)
s.isource((580, 270), (580, VSS), "IL", "부하", ext=True)

s.rail(VDD, 60, 660, "VDD")
s.rail(VSS, 60, 660, "VSS")
s.note(360, 510, "A1 = ota5t 셀 (바이어스 ibias, 전원은 conn=) → 셀 그림은 ota5t.py")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ldo",
           netlist=[HERE / "netlists" / "ldo.cdl", HERE / "netlists" / "ota5t.cdl"],
           cells={"ota5t": ota5t.s})
