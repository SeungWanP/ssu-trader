---
name: backtest
description: 전략 백테스트. 기본은 지금 쓰는 적응형 전략(config/strategy.json)을 실제 데이터로 다시 검증한다. 다른 설정 파일이나 단일 종목도 가능.
argument-hint: "[설정 파일 경로 | 종목코드]"
allowed-tools: Bash(python tools/*) Bash(python bot/backtest.py *) Bash(python bot/report.py *) Read Write(report/**)
---

인자: `$ARGUMENTS`

- 비어 있으면: `python tools/backtest_strategy.py` → `report/strategy_backtest.md`
  (처음 실행은 2000년부터 시세를 받아 수 분 걸린다). 브라우저 기준값과 비교한다:
  연평균 11.9% · 최대 낙폭 30.3% · 한 달 평균 +1.0% · 최악 −13.1% · 2026 급락장 평균 −0.6%.
  차이가 크면 데이터(종목 목록 변경, Yahoo 수정) 때문인지 확인한다.
- `.json` 파일이면: `python tools/backtest_strategy.py --config <파일> --no-update` 로 그 설정을 시험하고 지금 설정과 나란히 비교한다.
  한 번에 2~3개 설정만 비교한다. 많이 돌려 최고값을 고르면 과최적화다.
- 종목코드(예: `BTCUSDT`, `005930`)면: `python bot/report.py <코드>` (단일 종목 전략 5종 + walk-forward).

해석 원칙
- 전체 평균만 보지 말고 급락장·2026 급락 구간·최악의 한 달·평균 MDD 를 같이 본다.
- 2020년 전/후 성과가 크게 다르면 과적합을 의심한다.
- 결론은 "설정을 바꿀지 말지" 제안으로 끝낸다. config/strategy.json 을 바꾸는 것은 주인이 한다.
