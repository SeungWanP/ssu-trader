"""
계좌 스냅샷을 journal/equity_history.csv 에 한 줄 추가한다. /tick·/review 때마다 실행.
서버의 자산 곡선은 최대 1주만 보여 주므로, 대회 전체 곡선은 이 파일로 만든다.

  python tools/snapshot.py
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".claude" / "hooks"))
from common import JOURNAL, fetch, load_risk, now_kst  # noqa: E402

FIELDS = ["ts", "equity_krw", "return_pct", "rank", "participants", "mdd_pct", "trades", "conversions",
          "trade_fee_krw", "fx_cost_krw", "cash_krw", "cash_usd", "cash_usdt", "transit_krw",
          "kospi_krw", "nasdaq_krw", "crypto_krw", "futures_krw", "leader_return_pct", "median_return_pct"]


def main():
    nick = load_risk().get("nickname")
    if not nick:
        sys.exit("risk.json 의 nickname 이 비어 있습니다.")
    lb = sorted(fetch("/api/leaderboard"), key=lambda r: r["equityKrw"], reverse=True)
    me = next((r for r in lb if nick in (r["nickname"], r["id"])), None)
    if not me:
        sys.exit(f"리더보드에서 {nick} 을(를) 찾지 못했습니다.")
    bm = me.get("byMarket") or {}
    rets = sorted(r["returnPct"] for r in lb)
    row = {
        "ts": now_kst().isoformat(timespec="seconds"),
        "equity_krw": round(me["equityKrw"]), "return_pct": round(me["returnPct"], 4),
        "rank": lb.index(me) + 1, "participants": len(lb), "mdd_pct": round(me["maxDrawdownPct"], 4),
        "trades": me["trades"], "conversions": me["conversions"],
        "trade_fee_krw": round(me["tradeFeeKrw"]), "fx_cost_krw": round(me["fxCostKrw"]),
        "cash_krw": round(me["wallets"].get("KRW", 0)), "cash_usd": round(me["wallets"].get("USD", 0), 2),
        "cash_usdt": round(me["wallets"].get("USDT", 0), 2), "transit_krw": round(me.get("transitKrw", 0)),
        **{f"{m}_krw": round(bm.get(m, {}).get("valueKrw", 0)) for m in ("kospi", "nasdaq", "crypto")},
        "futures_krw": round(me.get("futuresEquityKrw", 0)),
        "leader_return_pct": round(lb[0]["returnPct"], 4),
        "median_return_pct": round(rets[len(rets) // 2], 4),
    }
    p = JOURNAL / "equity_history.csv"
    p.parent.mkdir(exist_ok=True)
    new = not p.exists()
    with p.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    print(f"{row['ts']} 총자산 {row['equity_krw']:,}원 ({row['return_pct']:+.2f}%) · "
          f"{row['rank']}/{row['participants']}위 · MDD {row['mdd_pct']:.2f}%")


if __name__ == "__main__":
    main()
