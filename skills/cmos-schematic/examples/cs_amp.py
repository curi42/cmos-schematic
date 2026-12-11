"""공통 소스 증폭기: 저항 부하, 입력 전압원, 부하 커패시터."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schem import Schematic  # noqa: E402

s = Schematic("공통 소스 증폭기")
VDD, VSS = 40, 340
m1 = s.mos("M1", 240, 240, "nmos", size="10/0.5 µm")
s.res((m1["top"][0], VDD), (m1["top"][0], 150), "RD", "10 kΩ")
s.wire((m1["top"][0], 150), m1["top"])
s.dot(m1["top"][0], 170)
s.wire((m1["top"][0], 170), (440, 170))
s.port(440, 170, "vout", side="right")
s.dot(390, 170)
s.cap((390, 170), (390, VSS), "CL", "1 pF")
s.wire(m1["bot"], (m1["bot"][0], VSS))
s.wire(m1["g"], (120, 240))
s.vsource((120, 240), (120, VSS), "Vin", "0.6 V + vin")
s.rail(VDD, 80, 460, "VDD")
s.rail(VSS, 80, 460, "VSS")

if __name__ == "__main__":
    s.save(sys.argv[1] if len(sys.argv) > 1 else "/tmp/cs_amp")
