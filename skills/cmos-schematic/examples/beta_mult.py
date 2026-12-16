"""Constant-gm (beta-multiplier) bias with a start-up circuit and a mirrored output.
Placement, left to right: start-up (MS1/MS2) · core (M3/M1 | M4/M2 + RS, gates facing the middle,
diode ties drawn in the middle) · start-up pull-down MS3 · output mirror M5.
The start-up node st and the mirror gate n2 reach far devices by net labels — they only touch
gates there. Checked against netlists/beta_mult.cdl."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("정 gm 바이어스 (β-multiplier) + 시동 회로")
VDD, VSS = 40, 520
L, R = 300, 500                                     # core columns, gates meet at x = 350 .. 450

# core: PMOS mirror on top (M4 diode), NMOS below (M1 diode), RS under M2
m3 = s.mos("M3", 320, 110, "pmos", flip=True, w=8, l=1, body="VDD")
m4 = s.mos("M4", 480, 110, "pmos", w=8, l=1, body="VDD")
m1 = s.mos("M1", 320, 260, "nmos", flip=True, w=4, l=1, body="VSS")
m2 = s.mos("M2", 480, 260, "nmos", w=16, l=1, body="VSS")
s.wire(m3["top"], (L, VDD)); s.wire(m4["top"], (R, VDD))
s.wire(m3["g"], m4["g"]); s.wire(m1["g"], m2["g"])
s.wire(m3["bot"], m1["top"]); s.wire(m4["bot"], m2["top"])
s.wire((R, 170), (400, 170), (400, 110)); s.dot(R, 170); s.dot(400, 110)      # M4 diode: n2
s.wire((L, 190), (370, 190), (370, 260)); s.dot(L, 190); s.dot(370, 260)      # M1 diode: n1
s.label(L, 190, "n1", "left"); s.label(R, 170, "n2", "right")
s.wire(m1["bot"], (L, VSS))
s.res(m2["bot"], (R, 420), "RS", "10 kΩ")
s.wire((R, 420), (R, VSS))

# start-up: MS1 (weak pull-up, gate on VSS) and MS2 make st; st turns MS3 on until n1 rises
ms1 = s.mos("MS1", 120, 110, "pmos", w=1, l=10, body="VDD")
ms2 = s.mos("MS2", 160, 380, "nmos", flip=True, w=2, l=1, body="VSS")
s.wire(ms1["top"], (140, VDD))
s.wire(ms1["g"], (60, 110), (60, VSS))
s.wire(ms1["bot"], ms2["top"]); s.label(140, 250, "st", "right")
s.wire(ms2["bot"], (140, VSS))
s.wire(ms2["g"], (210, 380)); s.label(210, 380, "n1", "right")
ms3 = s.mos("MS3", 680, 260, "nmos", flip=True, w=2, l=1, body="VSS")
s.wire(ms3["top"], (660, 190), (R, 190)); s.dot(R, 190)
s.wire(ms3["bot"], (660, VSS))
s.wire(ms3["g"], (730, 260)); s.label(730, 260, "st", "right")

# output mirror
m5 = s.mos("M5", 840, 110, "pmos", w=8, l=1, body="VDD")
s.wire(m5["top"], (860, VDD))
s.wire(m5["g"], (790, 110)); s.label(790, 110, "n2", "left")
s.wire(m5["bot"], (860, 230)); s.port(860, 230, "iout", "below")

s.rail(VDD, 20, 900, "VDD")
s.rail(VSS, 20, 900, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/beta_mult", netlist=HERE / "netlists" / "beta_mult.cdl")
