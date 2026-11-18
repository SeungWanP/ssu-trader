---
name: tick
description: 정기 실행 루틴. 자동 조종기(autopilot)가 정한 오늘 할 일을 주문으로 옮기고 기록한다. 작업 스케줄러가 평일 14:50 에 부른다.
---

**매매 판단은 autopilot 이 이미 했다. 너는 그 판단을 그대로 실행하고, 막히면 이유를 읽고 대응하고, 기록한다.**
규칙에 없는 매매·비중 변경은 하지 않는다. 할 일이 없으면 아무것도 하지 않는 것이 정답이다.

## 1. 멈춤 조건
- `state/HALT` 또는 `state/server_down` 이 있으면 기록만 하고 끝낸다.
- 직전 주문 중 결과가 불확실한 것(502·타임아웃)이 `journal/orders.jsonl` 에 있으면 get_history 로 체결 여부부터 확인한다. **재주문 금지.**

## 2. 판단 확인
- `state/strategy_state.json` 을 읽는다. `for_date` 가 오늘(KST)이 아니면 `python tools/autopilot.py` 를 먼저 실행한다.
- 요약: 국면, 단계, 주식 비중, 리밸런싱 여부와 이유(reasons), 급락 대기 일수, 예정 이벤트.

## 3. 주문 목록 만들기
- get_portfolio → `state/portfolio.json` 저장. 리더보드(get_leaderboard)에서 내 원화 총자산 확인.
- `python tools/plan_orders.py --equity <총자산>` → `state/order_plan.json`.
- 주문이 0건이면 4단계를 건너뛴다.

## 4. 주문
- 코스피 장중(09:00~15:20)인지, get_quotes 의 시세 나이가 120초 이내인지 확인한다.
- `order_plan.json` 의 순서대로(매도 먼저) place_order 를 보낸다. **note 는 계획에 있는 문장을 그대로** 쓴다.
- 거부되면 메시지를 읽고 원인을 고친 뒤 조건을 바꿔 다시 시도한다(예: 잔고 부족 → 수량 줄이기). 같은 주문을 그대로 반복하지 않는다.
- risk_guard 훅이 막으면 이유를 기록하고 넘어간다 (우회 금지).
- 끝나면 get_portfolio 로 결과를 확인한다.

## 5. 기록 — `journal/YYYY-MM-DD.md` 에 덧붙인다
```
### HH:MM tick
- 판단: 국면 … · 단계 … · 주식 비중 …% · 리밸런싱 예/아니오 (이유: …)
- 실행: 주문 n건 (체결 n / 거부 n / 차단 n), 주요 내용
- 안 한 일과 이유: …
- 보유: 종목별 평균 매수가 대비 %, 20일선 대비 % ← 회고에서 '규칙이 왜 움직였나/안 움직였나'를 확인하는 근거
- 다음 확인: …
```
마지막에 한 줄로 요약해 답한다.
