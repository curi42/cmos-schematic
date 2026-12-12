"""CMOS inverter — the smallest complete example, checked against netlists/inv.cdl.
Shows: one gate wire feeding both transistors (T-junctions with dots), 4-terminal body by body=."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("인버터")
VDD, VSS = 40, 290
mp = s.mos("M2", 230, 110, "pmos", size="2/0.13 µm", body="VDD")
mn = s.mos("M1", 230, 230, "nmos", size="1/0.13 µm", body="VSS")
s.wire(mp["top"], (250, VDD))
s.wire(mn["bot"], (250, VSS))
# input: one vertical wire joins both gates, the input comes in at a T
s.wire(mp["g"], mn["g"])
s.wire((200, 170), (130, 170)); s.dot(200, 170)
s.port(130, 170, "in", "left")
# output: drains joined, output taken at a T
s.wire(mp["bot"], mn["top"])
s.wire((250, 170), (340, 170)); s.dot(250, 170)
s.port(340, 170, "out", "right")
s.rail(VDD, 110, 360, "VDD")
s.rail(VSS, 110, 360, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/inv", netlist=HERE / "netlists" / "inv.cdl")
