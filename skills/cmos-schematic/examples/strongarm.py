"""StrongARM latch comparator (clocked): input pair M1/M2, NMOS + PMOS cross-coupled pairs,
clocked tail M0 and four reset PMOS (M7–M10).
Shows: cross-coupled gates joined by a short vertical wire and a net label (outp/outn) instead
of an X of crossing wires — labels only join gates here, every drain/source node is a wire.
Reset devices sit OUTSIDE the main stacks, outputs leave sideways. Checked against netlists/strongarm.cdl."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("StrongARM 래치 비교기")
VDD, VSS = 40, 640
AX = 520                                   # symmetry axis
SZ = dict(l=0.13)
ON, NODE, TAIL = 180, 330, 490             # output node, p/q node, tail bus heights


def X(x, right):                            # mirror a left-half x coordinate to the right half
    return 2 * AX - x if right else x


for right in (False, True):
    f = right                               # left half: gates of the stack face inward (flip=True)
    tag = {False: ("M5", "M3", "M1", "M7", "M9", "outn", "outp", "p", "inp"),
           True: ("M6", "M4", "M2", "M8", "M10", "outp", "outn", "q", "inn")}[right]
    mp, mn, mi, mr_out, mr_node, out, cross, node, vin = tag
    SL = X(420, right)                      # stack line
    a = s.mos(mp, X(440, right), 110, "pmos", flip=not f, w=2, body="VDD", **SZ)
    b = s.mos(mn, X(440, right), 250, "nmos", flip=not f, w=2, body="VSS", **SZ)
    c = s.mos(mi, X(400, right), 410, "nmos", flip=f, w=4, body="VSS", **SZ)
    s.wire(a["top"], (SL, VDD))
    s.wire(a["bot"], b["top"])
    s.wire(b["bot"], c["top"])
    # cross-coupled gates: one short vertical wire per side, named by the other side's output
    s.wire(a["g"], b["g"])
    s.label(a["g"][0], ON, cross, "left" if right else "right")
    # input from the outside
    s.wire(c["g"], (X(330, right), 410)); s.port(X(330, right), 410, vin, "right" if right else "left")
    # reset PMOS on the output node and on the p/q node, outside the stack
    r1 = s.mos(mr_out, X(200, right), 110, "pmos", flip=f, w=1, body="VDD", **SZ)
    r2 = s.mos(mr_node, X(20, right), 110, "pmos", flip=f, w=1, body="VDD", **SZ)
    for r in (r1, r2):
        s.wire(r["top"], (r["top"][0], VDD))
        s.wire(r["g"], (r["g"][0] + (20 if right else -20), 110))
        s.label(r["g"][0] + (20 if right else -20), 110, "clk", "right" if right else "left")
    s.wire(r1["bot"], (X(220, right), ON), (SL, ON)); s.dot(SL, ON); s.dot(X(220, right), ON)
    s.wire((X(220, right), ON), (X(160, right), ON)); s.port(X(160, right), ON, out, "right" if right else "left")
    s.wire(r2["bot"], (X(40, right), NODE), (SL, NODE)); s.dot(SL, NODE)
    s.label(X(300, right), NODE, node, "above")
    s.wire(c["bot"], (X(420, right), TAIL))

s.wire((420, TAIL), (620, TAIL))
m0 = s.mos("M0", 500, 550, "nmos", w=8, body="VSS", **SZ)
s.wire(m0["top"], (AX, TAIL)); s.dot(AX, TAIL); s.label(AX, TAIL, "tail", "above")
s.wire(m0["bot"], (AX, VSS))
s.wire(m0["g"], (450, 550)); s.label(450, 550, "clk", "left")

s.rail(VDD, 0, 1040, "VDD")
s.rail(VSS, 0, 1040, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/strongarm", netlist=HERE / "netlists" / "strongarm.cdl")
