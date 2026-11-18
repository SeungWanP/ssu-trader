---
name: strategy
description: 지금 전략 상태 보기 — 국면, 단계(공격/균형/안정), 주식 비중, 목표 종목, 급락 대기, 최근 자동 변경 이력과 이유, 백테스트 근거. 읽기만 한다.
allowed-tools: Read Bash(python tools/*)
---

1. `state/strategy_state.json` 이 없거나 오늘·어제 것이 아니면 `python tools/autopilot.py --no-update` (시세가 오래됐으면 옵션 없이).
2. 보여 줄 것
   - 한 줄 요약: "국면 ○○ · 단계 ○○ · 주식 비중 ○○% · 다음 거래일 리밸런싱 예/아니오"
   - 왜 그런지: 코스피 종가·20일선·60일선·1년 고점 대비·변동성, 지수 필터가 비중을 줄였는지(filter_note), 급락 대기 일수
   - 단계별 최근 10거래일 가상 성과(trailing_10d) → 다음 주에 단계가 바뀔 가능성
   - 목표 종목 표 (순위, 이름, 지표 값, 비중)
   - 예정 이벤트와 대응 방침 (미리 줄이지 않음, 급락 시 자동 반응)
3. `journal/strategy_changes.jsonl` 최근 10건: 언제, 무엇이(국면/단계/비중) 왜 바뀌었는지.
4. 근거가 궁금하면 `report/strategy_research.md`(어떻게 골랐나)와 `report/strategy_backtest.md`(최근 백테스트)를 요약한다.
5. 규칙을 바꾸고 싶다는 요청이면: config/strategy.json 은 주인만 고칠 수 있다고 알리고,
   바꿀 값으로 임시 설정 파일(report/ 아래)을 만들어 `python tools/backtest_strategy.py --config <파일> --no-update` 결과를 지금 설정과 나란히 비교해 준다.
