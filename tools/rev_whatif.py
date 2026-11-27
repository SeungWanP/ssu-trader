"""11/26 15:10 판 역추세 10종목을 들고 있었다면 (읽기만, 2026-11-27 주인 질문).
  판 가격(장부 체결) 과 지금 시세(서버 시세)를 비교. python tools/rev_whatif.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import plan_orders as po  # noqa: E402


def main() -> int:
    rows = [json.loads(x) for x in (ROOT / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    s = [r for r in rows if r.get("market") == "kospi" and r["side"] == "sell" and r.get("status") == "체결"
         and "2026-11-26T15:09" <= r["ts"] <= "2026-11-26T15:30"]
    q, amt, fee, name = defaultdict(float), defaultdict(float), defaultdict(float), {}
    for r in s:
        q[r["symbol"]] += r["qty"]
        amt[r["symbol"]] += r["amount_krw"]
        fee[r["symbol"]] += r.get("fee_krw_est") or 0
        name[r["symbol"]] = r.get("name", r["symbol"])
    px = po.live_prices() or {}
    tot_s = tot_n = tot_f = 0.0
    print("| 종목 | 판 가격 | 지금 | 변화 |")
    print("|---|---:|---:|---:|")
    for c in sorted(q, key=lambda c: -amt[c]):
        sp = amt[c] / q[c]
        now = px.get(c)
        if not now:
            print(f"| {name[c]} | {sp:,.0f} | 시세 없음 | |")
            continue
        tot_s += amt[c]
        tot_n += q[c] * now
        tot_f += fee[c]
        print(f"| {name[c]} | {sp:,.0f} | {now:,.0f} | {(now/sp-1)*100:+.2f}% |")
    print(f"\n- 판 금액 {tot_s/1e8:,.2f}억 → 지금 값 {tot_n/1e8:,.2f}억 : **{(tot_n/tot_s-1)*100:+.2f}%** ({(tot_n-tot_s)/1e4:+,.0f}만 원)")
    print(f"- 들고 있었다면 매도 비용 {tot_f/1e4:,.0f}만 원(수수료 추정, 슬리피지 제외)도 안 냈음 → 차이 약 {(tot_n-tot_s+tot_f)/1e4:+,.0f}만 원 = 총자산 {(tot_n-tot_s+tot_f)/1e10*100:+.2f}%p")
    return 0


if __name__ == "__main__":
    sys.exit(main())
