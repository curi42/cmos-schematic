# cmos-schematic

CMOS·아날로그 IC 회로도를 깔끔한 SVG/PNG로 그리는 Claude Code 플러그인입니다 (analog-tuner 뷰어 스타일).
좌표를 직접 정해 기호를 놓고, 저장할 때 글자 겹침·배치 규칙·연결(SPICE/CDL 넷리스트와 비교)을 자동으로 검사합니다.
글로 된 규칙을 코드가 확인하므로, 어떤 LLM이 그려도 검사를 통과하면 품질이 비슷하게 나옵니다.
넷리스트가 틀리면 끊긴 곳·단락 원인(선·이름표)을 좌표로 짚어 주고, 크기(W/L)·계층 셀(X 인스턴스)도 비교합니다.

- 라이브러리: `skills/cmos-schematic/scripts/schem.py` (Python 3.6 이상 표준 라이브러리만 사용. PNG는 Chrome·Edge·Chromium, 없으면 Firefox로 찍음. 못 찾으면 환경변수 `SCHEM_BROWSER`에 실행 파일 경로를 지정)
  - RHEL8 등 Linux: 글꼴이 없으면 한글이 네모로 나오고 글자 폭이 달라집니다. `liberation-sans-fonts`, `google-noto-sans-cjk-ttc-fonts`가 깔려 있는지 확인하세요 (`fc-list : family`).
- 규칙: `skills/cmos-schematic/SKILL.md` (배치 규칙, 회로별 교과서식 배치, 계층·큰 회로 규칙, 마무리 확인)
- 예제: `skills/cmos-schematic/examples/` → 결과 그림은 `gallery/`, 비교용 넷리스트는 `examples/netlists/`
- 테스트: `python3 -m unittest discover -s skills/cmos-schematic/tests` (틀린 그림을 실제로 잡아내는지 + 모든 예제 통과)

| | |
|---|---|
| ![](gallery/ota2s.png) | ![](gallery/folded_cascode.png) |
| ![](gallery/inamp.png) | ![](gallery/bandgap.png) |
| ![](gallery/fd_fc_cmfb.png) | ![](gallery/strongarm.png) |
| ![](gallery/pll.png) | ![](gallery/beta_mult.png) |

![](gallery/parts.png)

## 설치

```bash
claude plugin marketplace add ~/00_CLAUDE/03_SKILL/cmos-schematic
claude plugin install cmos-schematic@cmos-schematic-local
```

예제 다시 그리기: `for f in skills/cmos-schematic/examples/*.py; do python3 $f gallery/$(basename $f .py); done; rm -f gallery/*.svg`

## 라이선스

MIT (`LICENSE`)
