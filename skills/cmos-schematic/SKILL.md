---
name: cmos-schematic
description: Draw clean, publication-quality CMOS / analog IC schematics as SVG + PNG (analog-tuner style) with a small Python library that places symbols by hand on a grid and checks for overlapping labels. Use whenever a transistor-level circuit (OTA, current mirror, cascode, folded cascode, bias network, comparator), a small-signal model, a switched-capacitor circuit, or a system built from amplifier symbols must be drawn as an image — for notes, docs, reports, the analog-tuner viewer, or chat. Not for block diagrams of software.
---

# CMOS 회로도 그리기 (cmos-schematic)

`scripts/schem.py` 하나로 그립니다. 좌표를 직접 정해 기호를 놓고, 단자 좌표를 받아 선으로 잇고, `save()`가 SVG·PNG를 쓰면서 겹침을 검사합니다.

```python
import sys; sys.path.insert(0, "<이 스킬 폴더>/scripts")
from schem import Schematic
s = Schematic("제목")
m1 = s.mos("M1", 200, 240, "nmos", size="10/0.5 µm")   # 단자: g, top, bot, d, s (+ b)
s.wire(m1["g"], (140, 240)); s.port(140, 240, "vin", "left")
s.rail(40, 60, 400, "VDD"); s.rail(340, 60, 400, "VSS")
s.save("/tmp/cs_amp")        # → cs_amp.svg, cs_amp.png + "겹침 없음" 또는 ⚠ 목록
```

**시작할 때는 `examples/`에서 가장 비슷한 회로를 복사해 고칩니다.** 처음부터 좌표를 잡는 것보다 훨씬 빠르고 규칙도 지켜집니다.

| 예제 | 보여 주는 것 |
|---|---|
| `cs_amp.py` | 가장 단순한 틀: 전원 레일, 저항 부하, 입력 전원, 부하 C |
| `ota5t.py` | 5T OTA, 대칭 배치, 다이오드 연결, 바이어스 미러 |
| `cascode_mirror.py` | 캐스코드 전류 미러 |
| `ota2s.py` | 2단 Miller OTA, 가로 R·C, 바이어스를 이름표(vb)로 연결 |
| `folded_cascode.py` | 폴디드 캐스코드: 바깥쪽 게이트 + 바이어스 이름표, 이름 붙인 노드 |
| `bandgap.py` | 밴드갭: PNP(`bjt`), 회로 안의 증폭기 기호, 전류 화살표, 게이트 이름표 |
| `enable_reg.py` | 디지털 블록: MUX + D-FF, 피드백을 블록 위로 돌리기 |
| `inamp.py` | **기호 수준**: 같은 OTA 3개를 삼각형으로, 셀 그림은 따로 |
| `parts.py` | 모든 기호 모음 (라이브러리 고친 뒤 모양 확인용) |

실행: `python3 examples/<이름>.py /원하는/경로/파일이름` (확장자 없이).

## 기호 목록

| 메서드 | 용도 | 돌려주는 단자 |
|---|---|---|
| `mos(name, cx, cy, kind, flip, size, label_side, bulk)` | MOSFET. 게이트는 왼쪽(flip=True면 오른쪽). `bulk=None` 3단자, `"s"` 바디=소스 표시, `"out"` 4단자 | `g, top, bot, d, s` (+`b`) |
| `res / cap (a, b, name, value)` | 저항·커패시터, 세로·가로 모두 | — |
| `isource / vsource (a, b, name, value)` | 독립 전류원·전압원 (세로) | — |
| `ccs(a, b, name, value, kind="i"|"v")` | 종속 전원(마름모). 소신호 모델의 `gm·vgs` 등 | — |
| `switch(a, b, name, closed)` | 스위치. name에는 위상(φ1) | — |
| `tgate(a, b, name)` | 전송 게이트(가로) | `pg`(위, 버블), `ng`(아래) |
| `amp(name, x, y, kind="se"|"fd", top="-", value, vcm)` | OTA·연산증폭기 삼각형. `fd`=완전차동 | `inn, inp, in_top, in_bot, out` 또는 `outp, outn` (+`vcm`) |
| `diode(a, b, name)` | 다이오드, a→b 방향 | — |
| `ind(a, b, name, value)` | 인덕터 | — |
| `bjt(name, cx, cy, kind="npn"|"pnp", flip, size)` | BJT. 베이스는 왼쪽. npn: 위=C, pnp: 위=E | `b, top, bot, c, e` |
| `inverter(x, y, name)`, `gate(kind, x, y, name)` | 인버터, 2입력 and·nand·or·nor | `in, out` / `in1, in2, out` |
| `iarrow(p, q, name)`, `vmark(a, b, name, side)` | 기존 선 위 전류 화살표, 세로 두 점 사이 전압(+/−) 표시 | — |
| `ff(name, x, y, kind="dff"|"latch"|"sr", qb, reset)` | D 플립플롭(클록 삼각형), D 래치(EN), SR 래치 | `d/s, clk/en/r, q, qb, rst` |
| `mux(name, x, y, n, labels)` | 멀티플렉서(사다리꼴), 입력 n개 | `in0…, sel, out` |
| `block(name, x, y, w, h, pins, sub)` | 하위 셀 상자 | 핀 이름별 끝점 |
| `rail, supply, gnd, port, label, dot, note, wire` | 전원선, 국소 전원, 접지, 입출력 단자, 노드 이름, 접점, 설명, 선 | — |

치수 감각: MOSFET 리드는 중심에서 위아래 40 px, 채널 옆 20 px. 게이트 리드 끝은 중심에서 30 px. 증폭기 입력·출력 리드는 20 px. **좌표는 10 px 격자**에 맞춥니다.

## 배치 규칙

1. **전원은 레일 하나로 쭉 잇습니다.** VDD는 맨 위, VSS(GND)는 맨 아래에 `rail()`로 그림 전체 폭의 굵은 가로선을 하나씩 긋고, 모든 소자의 전원 리드를 그 레일까지 세로로 올리고 내립니다.
   - 소자마다 따로 VDD 기호나 접지 기호를 붙이지 않습니다. 레일 하나를 보면 "전원이 어디에 붙는지"가 한눈에 보이기 때문입니다.
   - 레일은 가장 바깥 리드보다 왼쪽·오른쪽으로 20 px 이상 길게 긋습니다.
   - `gnd()`·`supply()`는 레일이 없는 작은 그림(기호 수준 회로, 소신호 모델)에서만 씁니다.
   - 검사기가 확인합니다: 레일 높이에서 끝났는데 레일 범위 밖에 있는 선, 레일과 접지 기호를 함께 쓴 그림.
   - 높은 전위는 위, 낮은 전위는 아래: PMOS는 위쪽, NMOS는 아래쪽에 둡니다.
2. **신호는 왼쪽 → 오른쪽.** 입력 단자는 왼쪽, 출력 단자는 오른쪽 끝.
3. **대칭 회로는 대칭으로.** 차동쌍·미러는 가운데 축을 기준으로 좌우 거울 배치(오른쪽 소자는 `flip=True`). 같은 역할 소자는 같은 높이(같은 cy)에 둡니다.
4. **선은 가로·세로만.** 사선 금지.
5. **네 갈래 접점 금지.** 세 갈래(T)로만 만나고, 만나는 곳마다 `dot()`. 선이 교차만 하는 곳에는 점이 없어야 합니다. 이름만 붙이는 노드에는 점을 찍지 않습니다.
6. **교차를 피할 수 없으면 이름표(net label)로 연결.** 같은 이름의 `label`은 같은 노드입니다. 바이어스(vb1, vb2…), 먼 곳의 미러 게이트, 클록 위상이 대표적입니다. 긴 선이 기호를 가로지르거나 선 두 개가 교차하게 되면 이름표로 바꿉니다.
7. **바이어스 게이트는 바깥쪽으로.** 캐스코드 줄(폴디드 캐스코드 등)은 게이트를 회로 바깥으로 향하게 하고 짧은 선 + 이름표를 붙여, 가운데를 입력쌍·신호 경로용으로 비워 둡니다.
8. **글자는 게이트 반대쪽.** 소자 이름(굵게)과 크기(회색)는 기본적으로 게이트 반대쪽에 붙습니다. 그쪽이 막혀 있으면 `label_side="gate"`로 게이트 선 위·아래에 놓습니다. 4단자(`bulk="out"`)는 자동으로 게이트 쪽입니다.
9. **글자끼리는 12 px 이상 띄웁니다.** 이웃한 두 소자의 크기 글자가 한 줄처럼 붙어 보이면 소자 간격을 넓힙니다.
10. **부하 C·출력 단자는 오른쪽 끝**, 출력 노드에서 T로 내려 VSS로.

## 계층 규칙 (여러 인스턴스, 기호로 그리기)

- **같은 셀이 2번 이상 쓰이거나, 그림 하나에 트랜지스터가 약 12개를 넘으면 기호 수준으로 나눕니다.**
  - 위 단계(top) 그림: 셀은 `amp()` 삼각형이나 `block()` 상자로, 저항·커패시터·스위치 같은 주변 소자만 직접 그립니다.
  - 셀 그림: 트랜지스터 수준을 따로 한 장 그립니다.
  - 위 단계 그림 아래에 `note()`로 "A1–A3은 같은 셀(○○) → 셀 그림은 ○○ 참고"를 적습니다.
- **증폭기는 삼각형.** 단일 출력 OTA·연산증폭기는 `amp(kind="se")`, 완전차동은 `amp(kind="fd", vcm=True)`. 피드백이 위로 돌아오는 회로(반전 증폭기, 적분기)는 `top="-"`가 기본이고, 비반전 입력이 위에 와야 선이 짧아지면 `top="+"`.
- **증폭기가 아닌 셀**(비교기 앞단, 바이어스 생성기, 클록 발생기 등)은 `block()` 상자에 핀 이름을 적습니다. `sub`에 셀 종류·개수(예: "5T, ×4")를 적을 수 있습니다.
- 인스턴스 이름은 A1, A2…(증폭기) / X1, X2…(일반 셀)로 매깁니다.
- 피드백 소자(R·C)는 증폭기 위쪽에 가로로 두어, 입력 → 증폭기 → 출력 흐름이 한눈에 보이게 합니다.

## 마무리 확인 (전달 전에 반드시)

1. `save()` 출력이 **"겹침 없음"**이어야 합니다. ⚠가 나오면 좌표를 옮겨 다시 그립니다. (`strict=True`면 문제 있을 때 종료 코드 1.)
   검사 항목: 글자끼리 겹침, 서로 다른 소자 글자가 12 px 안으로 붙음, 글자가 선에 닿음, 글자가 다른 기호 위에 있음, 레일 밖에서 끝난 전원선, 레일과 접지 기호를 함께 씀.
2. **PNG를 직접 열어 봅니다.** 검사기는 글자 크기를 추정만 하므로, 점이 빠진 T 접점, 잘못 이어진 선, 어색한 대칭은 눈으로 확인합니다.
3. 다크 모드 문서에는 `save(..., theme="auto")`(보는 쪽 설정을 따름) 또는 `"dark"`.

## 하지 않는 것

- 자동 배치·자동 배선은 하지 않습니다. 좌표를 사람이 정해야 예쁘게 나옵니다.
- 비교기는 `amp()`에 이름 CMP를 붙여 씁니다. 일반 전기 기호(변압기, 계측기, 램프, 퓨즈)는 넣지 않았습니다. 필요하면 `schem.py`에 같은 방식(`parts` 추가 + `bodies`·`segs` 등록 + 라벨)으로 추가하고 `parts.py`에도 한 줄 넣습니다.
