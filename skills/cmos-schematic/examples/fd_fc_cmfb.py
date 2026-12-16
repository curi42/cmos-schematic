"""Fully differential folded-cascode OTA + common-mode feedback (CMFB).
Main amplifier = transistor level, textbook folded-cascode placement (branches outside, input pair
+ tail in the middle). Both branches are outputs (outn left, outp right); the PMOS current sources
take the CMFB voltage. The CMFB loop (resistive CM sensing RC1/RC2 + error amplifier ACM, a cell
symbol) is a separate group on the right, joined by net labels outp/outn/cmfb: those labels touch
only resistor ends and gates, never a drain/source node.
Checked against netlists/fd_fc_cmfb.cdl (which also defines the cmfb_amp cell's pins)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("완전차동 폴디드 캐스코드 OTA + CMFB")
VDD, VSS = 40, 540
L, R = 200, 680                          # branch lines, axis at x = 440
FOLD, OUT = 170, 290
rows = [("pmos", 110, "M3", "M4", "cmfb", 20, 0.5),
        ("pmos", 230, "M5", "M6", "vb1", 10, 0.5),
        ("nmos", 350, "M7", "M8", "vb2", 5, 0.5),
        ("nmos", 450, "M9", "M10", "vb3", 5, 1)]
left, right = [], []
for kind, y, nl, nr, bias, w, l in rows:
    body = "VDD" if kind == "pmos" else "VSS"
    ml = s.mos(nl, L - 20, y, kind, w=w, l=l, body=body)
    mr = s.mos(nr, R + 20, y, kind, flip=True, w=w, l=l, body=body)
    s.wire(ml["g"], (ml["g"][0] - 20, y)); s.label(ml["g"][0] - 20, y, bias, "left")
    s.wire(mr["g"], (mr["g"][0] + 20, y)); s.label(mr["g"][0] + 20, y, bias, "right")
    left.append(ml); right.append(mr)
for col, x in ((left, L), (right, R)):
    s.wire(col[0]["top"], (x, VDD))
    for up, dn in zip(col, col[1:]):
        s.wire(up["bot"], dn["top"])
    s.wire(col[-1]["bot"], (x, VSS))

# input pair + tail in the middle, drains fold into P / Q
m1 = s.mos("M1", 310, 290, "nmos", w=10, l=0.5, body="VSS")
m2 = s.mos("M2", 570, 290, "nmos", flip=True, w=10, l=0.5, body="VSS")
s.wire(m1["top"], (330, FOLD), (L, FOLD)); s.dot(L, FOLD); s.label(265, FOLD, "P", "above")
s.wire(m2["top"], (550, FOLD), (R, FOLD)); s.dot(R, FOLD); s.label(615, FOLD, "Q", "above")
s.wire(m1["g"], (260, 290)); s.port(260, 290, "inp", "left")
s.wire(m2["g"], (620, 290)); s.port(620, 290, "inn", "right")
s.wire(m1["bot"], (330, 350), (550, 350), m2["bot"])
m11 = s.mos("M11", 420, 420, "nmos", w=20, l=1, body="VSS")
s.wire(m11["top"], (440, 350)); s.dot(440, 350); s.label(490, 350, "tail", "above")
s.wire(m11["bot"], (440, VSS))
s.wire(m11["g"], (370, 420)); s.label(370, 420, "vb4", "left")

# outputs: outn to the left edge, outp to the right edge
s.wire((L, OUT), (100, OUT)); s.dot(L, OUT); s.port(100, OUT, "outn", "left")
s.wire((R, OUT), (800, OUT)); s.dot(R, OUT); s.port(800, OUT, "outp", "right")

s.rail(VDD, 60, 820, "VDD")
s.rail(VSS, 60, 820, "VSS")

# CMFB loop (separate group): cm = average of the outputs, ACM drives the PMOS sources' gates
CX = 1000
s.wire((CX - 40, 200), (CX - 20, 200)); s.label(CX - 40, 200, "outp", "left")
s.res((CX - 20, 200), (CX + 80, 200), "RC1", "100 kΩ")
s.wire((CX - 40, 320), (CX - 20, 320)); s.label(CX - 40, 320, "outn", "left")
s.res((CX - 20, 320), (CX + 80, 320), "RC2", "100 kΩ")
s.wire((CX + 80, 200), (CX + 80, 320))
acm = s.amp("ACM", CX + 140, 250, top="+", value="cmfb_amp",
            cell="cmfb_amp", conn={"ibias": "ibias", "vdd": "VDD", "vss": "VSS"})
s.wire((CX + 80, 230), acm["inp"]); s.dot(CX + 80, 230); s.label(CX + 100, 230, "cm", "above")
s.wire(acm["inn"], (CX + 110, 270), (CX + 110, 380)); s.port(CX + 110, 380, "vcm", "below")
s.wire(acm["out"], (CX + 260, 250)); s.label(CX + 260, 250, "cmfb", "right")
s.note(440, 580, "M1·M2 드레인 → P·Q (fold). 출력 공통 모드는 RC1·RC2로 감지해 ACM(cmfb_amp 셀)이 M3·M4 게이트(cmfb)를 조절.")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fd_fc_cmfb", netlist=HERE / "netlists" / "fd_fc_cmfb.cdl")
