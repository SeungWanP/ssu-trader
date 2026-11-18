---
name: rebalance
description: 자동 조종기 판단대로 지금 바로 주문한다. 주인이 대화 중일 때 주문 목록을 먼저 보여 주고 승인받는다.
---

1. `python tools/autopilot.py` 로 판단을 최신으로 만든다 (시세 갱신 포함, 1~2분).
2. get_portfolio → `state/portfolio.json`, 리더보드에서 원화 총자산 확인.
3. `python tools/plan_orders.py --equity <총자산>`.
4. 주인에게 보여 준다: 국면·단계·주식 비중, 리밸런싱 이유, 주문 목록(종목·수량·금액·이유), 예상 비용.
   autopilot 이 "리밸런싱 아님"으로 판단했으면 그 사실과 이유를 먼저 말한다 (규칙상 지금은 바꿀 게 없음).
5. 승인받으면 `/tick` 의 4~5단계대로 주문하고 기록한다.
