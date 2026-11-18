---
name: setup
description: 처음 한 번 실행하는 초기 설정. paper MCP 연결 확인, get_rules 요약, 닉네임·risk.json 확인, 토큰 노출 점검.
disable-model-invocation: true
---

대회 서버 연결을 점검하고 봇을 쓸 준비를 한다. 각 단계 결과를 짧게 보고한다.

1. **MCP 연결**: `paper` 서버의 도구가 보이는지 확인한다
   (get_rules, get_quotes, get_fx, get_portfolio, convert, place_order, get_futures, get_futures_marks,
   futures_transfer, futures_order, get_leaderboard, get_history).
   - 안 보이면 멈추고 알린다: 환경변수 `SSU_TOKEN` 설정 여부(값은 절대 출력 금지), `claude mcp list` 상태.
   - 같은 서버가 다른 이름(`trading` 등)으로도 등록돼 있으면 중복이니 하나만 남기라고 알린다
     (`claude mcp remove trading`). 훅은 이름과 상관없이 동작하지만 권한 설정은 `paper` 기준이다.
2. **규칙 읽기**: get_rules 를 불러 요약한다 — 시장별 통화·수수료·슬리피지·거래시간, 환전 스프레드와
   **정산 시각(settleMs/settlesAt)**, 시세 유효시간, 노출 한도, 선물 증거금·청산·펀딩 규칙, orderFields.
   CLAUDE.md 의 표와 다른 값이 있으면 차이를 보고한다 (CLAUDE.md 는 고치지 말고 주인이 판단).
3. **계좌 확인**: get_portfolio 로 닉네임·잔고·보유·환전 중인 돈을 확인한다.
   닉네임은 가입 때 정해졌다. risk.json 의 `nickname` 이 비어 있거나 다르면 주인에게 그 값을 넣어 달라고 요청한다
   (훅이 리더보드에서 총자산·잔고를 찾는 데 쓴다. risk.json 은 네가 직접 고칠 수 없다).
4. **도구 시험**: get_quotes 로 시세 나이(마지막 갱신 후 초)가 오는지, convert 를 `dryRun: true` 로 소액 견적을 받아
   받을 금액과 도착 시각이 오는지 확인한다. 실제 환전·주문은 하지 않는다.
5. **보안**: `python tools/check_secrets.py` 를 실행한다. 실패하면 어디에 토큰이 있는지 보고한다.
6. **비용표**: `python tools/cost_model.py` 결과를 보여 준다.
7. 정리: "준비 완료" 또는 남은 할 일 목록.
