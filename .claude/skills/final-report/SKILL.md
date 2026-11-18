---
name: final-report
description: 학기 말 제출물 작성. 과제 브리프의 전략 노트(1~2쪽)와 회고(1~2쪽)를 journal 기록만으로 쓰고, 성과·거래 부록이 붙은 보고서를 만든다.
argument-hint: "[보고서 제목]"
allowed-tools: mcp__paper__get_* Bash(python tools/*) Read Write(report/**) Edit(report/**)
---

제목: `$ARGUMENTS` (비어 있으면 "트레이딩 에이전트 최종 보고서")

과제 브리프의 제출물은 **저장소 + 전략 노트(1~2쪽) + 회고(1~2쪽)** 다.
채점 기준: 전략 노트는 "비용과 리스크를 숫자로 다뤘는가", 회고는 "기록으로 자기 실패를 설명할 수 있는가" (가장 많이 갈림).

## 1. 기록 마감
- `python tools/snapshot.py`, `python tools/sync_fills.py`
- get_history 를 불러 결과를 `report/server_history.json` 에 저장한다 (서버 기준 체결·거부·청산 기록 — 장부와 대조용).
- `python tools/make_report.py --title "<제목>"` → summary 확인
- `python tools/cost_model.py` → 비용표 확인

## 2. 읽을 자료 (빠짐없이 — 아래 파일에 없는 숫자는 쓰지 않는다)
- 성과·거래: `report/summary.json`, `report/key_trades.json`(최대 손실·이익 거래의 앞뒤 기록), `journal/trades.jsonl`,
  `journal/trades/*.md`, `journal/equity_history.csv`, `report/server_history.json`
- 시스템: `journal/incidents.md`(**사고·버그 표와 교훈 — 회고의 '실패 설명' 핵심**), `journal/audit.md`(날마다 자동 점검 — 문제 없던 날 수도 센다), `journal/blocked.jsonl`(훅이 막은 시도), 날짜별 `journal/YYYY-MM-DD.md`(실행 요약·오류·하지 않은 일)
- 전략 결정: `journal/strategy_decisions.md`(주인 결정의 시각·이유·근거 — 회고의 뼈대),
  `journal/strategy_changes.jsonl`(자동 국면·단계 변경 + 텔레그램 승인·거절·비상정지)
- 근거 보고서: `report/backtest_options.md`, `report/backtest_rev_params.md`, `report/backtest_robustness.md`,
  `report/backtest_endgame.md`, `report/backtest_dividend.md`, `report/multi_market_backtest.md`, `report/strategy_research.md`
- 규칙: `CLAUDE.md`, `config/strategy.json`, `risk.json`, `state/rules.json`(서버 규칙 사본)
성적 구간(마지막 한 달)의 시작일을 CLAUDE.md 에서 확인하고, 수치는 **전체 기간과 성적 구간을 나눠** 본다.

### 반드시 들어가야 하는 것 (체크리스트 — 완성 전에 하나씩 확인)
- 자동 매매라는 사실 (GitHub Actions 16:10 판단 → 14:00 주문 + 예비 실행, 텔레그램 보고, 사람은 승인·비상정지만)과 예약 실행이 실제로 몇 번 늦거나 빠졌는지(journal 실행 시각)
- 역추세 몫 주중 보충 규칙(11/11 사고 뒤 추가)이 실제로 몇 번 작동했는지
- 4몫 배분과 근거 논문 (적응형 55 · 역추세 25 · 비트코인 20 · 막바지 선물), 국면 섞기 표
- 비용: 수수료·고정 슬리피지·환전·펀딩비, **금액 충격 슬리피지와 1억 분할 주문 + 실제로 잰 크기별 슬리피지**, 정산 지연
- 배당락 피하기 (의도: 예측 아닌 비용 줄이기 · 1% 기준 근거 · 전체 백테스트 연 +0.4%p · 실제로 작동한 횟수)
- 리스크 한도와 실제 작동 횟수, 막바지 선물 승인 여부와 결과
- 전략을 바꾼 횟수와 각 변경의 근거 (strategy_decisions.md), 검토했지만 채택하지 않은 것과 이유
- incidents.md 에 '확인 필요'가 남아 있으면 보고서 쓰기 전에 원인부터 채운다
- journal/incidents.md 의 모든 사고·버그 (특히 11/11 보유 두 배 계산 → 산 종목 되팜, 비용 약 900만원), 원인·피해 숫자·재발 방지 시험, 같은 실수를 반복했는지

## 3. `report/전략노트.md` (A4 2쪽 이내)
**이미 써 둔 노트가 있다 — 새로 쓰지 말고 고친다.** 구조(자동 매매 설명 → 1 신호·매매 → 2 비용 → 3 리스크 → 4 검증 → 참고문헌)는 그대로 두고:
- `___` 로 비워 둔 칸(실제로 낸 비용, 막힌 횟수 등)을 장부 숫자로 채운다.
- 대회 중 바뀐 규칙이 있으면 반영한다 (strategy_decisions.md 기준).
- 실제 슬리피지(주문 직전 시세 vs 체결가, 주문 크기별)를 비용 절에 넣는다.
- 고친 뒤 PDF 로 쪽수를 확인한다 (A4·여백 15mm·10pt 에서 2쪽 넘으면 줄인다).
각 답에 숫자가 있어야 한다 — "비용과 리스크를 숫자로 다뤘는가"가 채점 기준.

## 4. `report/회고.md` (1~2쪽)
```
## 가장 크게 잃은 거래: <종목> <손익>원 (<수익률>%)
### 기록으로 본 경과   ← key_trades.json 의 시각·가격·이유를 시간순으로
### 왜 그렇게 됐나     ← 매수 이유(note)가 맞았나 틀렸나, 규칙이 늦었나, 비용 때문인가 — 숫자로
### 다시 짠다면        ← 구체적인 코드·규칙 변경 1~3개 (예: "20일선 이탈 판단을 종가 → 장중 -3%로")
## 전략을 어떻게 바꿨나
- strategy_decisions.md 를 시간순으로: 바꾼 횟수, 각 변경이 새 근거 때문이었는지 결과를 보고 쫓아간 것인지, 결과적으로 맞았는지
- 검토했지만 채택하지 않은 것 (예: 배당락 전 매수)과 그 판단이 맞았는지
## 시스템 회고
- 거부율 X%, 같은 거부 반복 여부, 멈췄던 적과 복구
- 개발 중 찾은 버그와 어떻게 찾았나 (실데이터 조회로 발견한 DART 버그 등)
```
손실 거래가 없으면 가장 크게 딴 거래를 같은 형식으로 쓰고 "운이었나 설계였나"를 따진다.

## 5. 쓰기 규칙
- **모든 숫자는 파일에서 확인한 값만.** 확인 못 한 숫자는 쓰지 않는다.
- 결과를 꾸미지 않는다. 손실은 손실로 쓴다.
- 장부의 note(당시 이유)를 인용해 "그때 왜 그렇게 판단했는지"를 보여 준다.
- 문장은 짧게. 표는 꼭 필요할 때만.

## 6. 완성
- `python tools/make_report.py --title "<제목>"` 다시 실행 → 두 문서가 `report/final_report.html` 에 들어간다.
- `python tools/check_secrets.py` → 저장소에 토큰이 남아 있지 않은지 확인 (남아 있으면 감점).
- 주인에게 보고: 전체·성적 구간 수익률과 MDD, 순위, 두 문서 분량, 파일 위치.
  (`report/전략노트.md`, `report/회고.md` — 제출용 / `report/final_report.html` — 부록 포함 전체, 브라우저에서 인쇄 → PDF)
