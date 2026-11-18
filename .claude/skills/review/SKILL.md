---
name: review
description: 하루 마감 복기. 오늘 성과·거래·규칙 준수 여부를 정리하고 내일 할 일을 남긴다.
allowed-tools: mcp__paper__get_* Bash(python tools/*) Read Write(journal/**) Edit(journal/**)
---

1. `python tools/snapshot.py`, `python tools/sync_fills.py` 를 실행하고 `/status` 로 현재 상태를 확인한다.
2. `journal/trades.jsonl` 에서 오늘 거래를 모아 정리한다 (`/trades today` 와 같은 내용): 건수, 매수·매도 금액, 추정 비용.
   날짜별 자동 표는 `journal/trades/YYYY-MM-DD.md` 에 이미 있다.
3. 오늘 journal 을 읽고 점검한다:
   - 규칙 밖 매매가 있었나
   - 훅에 막힌 주문이 있었나, 왜
   - 비용 대비 의미 있는 거래였나 (작은 조정이 많았다면 지적)
4. 리더보드에서 순위 변화와 상위권 참가자의 시장 비중(byMarket)을 본다 — 따라 하라는 뜻이 아니라 시장 분위기 파악용.
5. `journal/YYYY-MM-DD.md` 끝에 `## 마감 복기` 섹션을 쓴다: 총자산 변화, 잘한 점, 고칠 점, 내일 확인할 것.
6. 규칙 자체를 바꿀 근거가 생겼으면 **제안만** 한다 (risk.json·CLAUDE.md 수정은 주인이 결정).
