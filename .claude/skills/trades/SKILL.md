---
name: trades
description: 거래 장부 조회. 기간·종목별 매수·매도 기록과 이유, 비용, 막힌 주문을 보여 준다. 읽기만 한다.
argument-hint: "[today | week | all | 종목코드]"
allowed-tools: Read Bash(python tools/*)
---

인자: `$ARGUMENTS` (비어 있으면 today)

1. `journal/trades.jsonl` 을 읽어 인자에 맞게 거른다
   (today = 오늘, week = 이번 주 월요일부터, all = 전체, 종목코드 = 그 종목만).
2. 표로 보여 준다: 시각 · 구분 · 종목 · 수량 · 체결가(추정이면 *) · 금액(원) · 비용 · 이유 · 상태.
3. 아래를 요약한다:
   - 매수·매도·환전 건수와 금액, 추정 비용 합계
   - 서버가 거부한 주문과 이유 (status = 거부)
   - 같은 기간 `journal/blocked.jsonl` 에서 훅이 막은 시도
   - 체결가가 아직 추정(*)인 건이 있으면 `python tools/sync_fills.py` 실행을 권한다
4. 종목코드가 주어졌으면 그 종목의 보유 수량과 평균 매수가(선입선출)도 계산해 준다.
