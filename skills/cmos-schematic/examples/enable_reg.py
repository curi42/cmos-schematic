"""Register with enable: a 2:1 mux feeds Q back when EN = 0, takes D when EN = 1.
Shows: mux(), ff() (D flip-flop with reset), feedback routed above the blocks, clock and enable as ports."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("인에이블 레지스터 (MUX + D-FF)")
m = s.mux("MUX1", 160, 80, 2)
f = s.ff("FF1", 300, 70, "dff", qb=False, reset=True)

s.wire(m["in1"], (60, m["in1"][1])); s.port(60, m["in1"][1], "D", "left")
s.wire(m["out"], (240, m["out"][1]), (240, f["d"][1]), f["d"])
s.wire(f["q"], (460, f["q"][1])); s.port(460, f["q"][1], "Q", "right")
s.dot(400, f["q"][1])
s.wire((400, f["q"][1]), (400, 30), (110, 30), (110, m["in0"][1]), m["in0"])
s.wire(m["sel"], (m["sel"][0], 210), (60, 210)); s.port(60, 210, "EN", "left")
s.wire(f["clk"], (260, f["clk"][1]), (260, 250), (60, 250)); s.port(60, 250, "CLK", "left")
s.port(*f["rst"], "RST", "below")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/enable_reg")
