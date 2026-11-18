---
name: screen
description: (예전 전략용) 코스피 모멘텀 스크리너. 지금 전략의 종목 선택은 autopilot 이 한다 — 참고용으로만 쓴다.
argument-hint: "[top N, 기본 10]"
allowed-tools: Bash(python tools/*) Read
---

N = `$ARGUMENTS` (비어 있으면 10).

1. `python tools/screen_kospi.py --top N` 를 실행한다 (pykrx 로 시세를 받으므로 첫 실행은 1~2분).
2. 결과를 요약한다:
   - 상위 종목 표 (이름, 점수, 63일·126일 수익률, 변동성)
   - 지금 보유 중인데 상위 2N 밖이거나 20일선 아래인 종목 (`state/portfolio.json` 이 있으면 비교)
   - 한 업종에 몰려 있으면 지적 (예: 조선 4종목) — 분산이 약해진다
3. 주문은 하지 않는다. 실행은 `/rebalance` 에서 한다.
