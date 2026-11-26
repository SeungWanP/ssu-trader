"""역추세 코스피 몫의 실제 성과·변동성 (읽기만, 2026-11-26 주인 질문).
  장부(journal/trades.jsonl) 의 코스피 체결(모두 역추세 몫)로 날마다 보유 수량을 되살리고, 코스피 일봉 종가로 평가한다.
  python tools/rev_check.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import plan_orders as po  # noqa: E402


def main() -> int:
    import yfinance as yf
    rows = [json.loads(x) for x in (ROOT / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    ks = [r for r in rows if r.get("market") == "kospi" and r.get("status") == "체결"]
    syms = sorted({r["symbol"] for r in ks})
    buy = sum(r["amount_krw"] for r in ks if r["side"] == "buy")
    sell = sum(r["amount_krw"] for r in ks if r["side"] == "sell")
    fee = sum(r.get("fee_krw_est") or 0 for r in ks)
    held = po.holdings(ROOT / "state" / "portfolio.json")
    px = po.live_prices() or {}
    mv = sum(q * px.get(s, 0) for s, q in held.items())
    pnl = sell - buy - fee + mv
    eq0 = 1e10
    print("## 역추세 코스피 몫 — 실제 장부 기준 (11/11~지금)")
    print(f"- 체결 {len(ks)}건 · 산 금액 {buy/1e8:,.2f}억 · 판 금액 {sell/1e8:,.2f}억 · 수수료(추정) {fee/1e4:,.0f}만 · 지금 평가 {mv/1e8:,.2f}억 ({len(held)}종목)")
    print(f"- **누적 손익 {pnl/1e8:+,.2f}억 = 시작 100억 대비 {pnl/eq0*100:+.2f}%p** (산 금액 대비 {pnl/buy*100:+.2f}%)")

    d0 = min(r["ts"][:10] for r in ks)
    tick = {s: s + ".KS" for s in syms}
    data = yf.download(list(tick.values()) + ["^KS11"], start=(dt.date.fromisoformat(d0) - dt.timedelta(days=120)).isoformat(),
                       auto_adjust=False, progress=False)["Close"]
    days = [d.date().isoformat() for d in data.index if d.date().isoformat() >= d0]
    qty = defaultdict(float)
    flows = defaultdict(float)
    by_day = defaultdict(list)
    for r in ks:
        by_day[r["ts"][:10]].append(r)
    path = []
    for d in days:
        for r in by_day.get(d, []):
            sgn = 1 if r["side"] == "buy" else -1
            qty[r["symbol"]] += sgn * r["qty"]
            flows[d] += sgn * r["amount_krw"] + (r.get("fee_krw_est") or 0)
        c = data.loc[data.index[[x.date().isoformat() == d for x in data.index]][0]]
        v = sum(q * float(c.get(tick[s], np.nan)) for s, q in qty.items() if q > 0 and c.get(tick[s]) == c.get(tick[s]))
        path.append((d, v, flows[d], float(c["^KS11"])))
    print("")
    print("| 날짜 | 평가(억) | 그날 사고판 순액(억) | 그날 몫 수익 | 총자산 기여(%p) | 코스피 지수 |")
    print("|---|---:|---:|---:|---:|---:|")
    rets, contrib, kr = [], [], []
    for i, (d, v, f, k) in enumerate(path):
        if i == 0:
            print(f"| {d} | {v/1e8:,.2f} | {f/1e8:+,.2f} | | | |")
            continue
        pv, pk = path[i - 1][1], path[i - 1][3]
        g = (v - f - pv)
        r_ = g / pv if pv else 0.0
        rets.append(r_)
        contrib.append(g / eq0)
        kr.append(k / pk - 1)
        print(f"| {d} | {v/1e8:,.2f} | {f/1e8:+,.2f} | {r_*100:+.2f}% | {g/eq0*100:+.2f} | {(k/pk-1)*100:+.2f}% |")
    rets, contrib, kr = map(np.array, (rets, contrib, kr))
    print("")
    print(f"- 하루 변동(몫 자체): **{rets.std(ddof=1)*100:.2f}%** (연 {rets.std(ddof=1)*np.sqrt(252)*100:.0f}%) · 같은 기간 코스피 지수 {kr.std(ddof=1)*100:.2f}% · 상관 {np.corrcoef(rets, kr)[0,1]:.2f}")
    print(f"- 총자산 기여로 본 하루 변동: **{contrib.std(ddof=1)*100:.2f}%p** · 가장 나빴던 날 {contrib.min()*100:+.2f}%p · 가장 좋았던 날 {contrib.max()*100:+.2f}%p")
    print(f"- 장 마감 기준 누적(몫 수익 곱): {(np.prod(1+rets)-1)*100:+.2f}% · 같은 기간 코스피 지수 {(np.prod(1+kr)-1)*100:+.2f}%")
    # 지금 바구니의 지난 63일 변동
    w = {s: q * px.get(s, 0) for s, q in held.items()}
    tot = sum(w.values()) or 1
    cl = data[[tick[s] for s in held]].dropna().tail(64)
    br = (cl.pct_change().dropna() * np.array([w[s] / tot for s in held])).sum(axis=1)
    print(f"- 지금 바구니(10종목)의 지난 63거래일 하루 변동: {br.std()*100:.2f}% → 지금 비중 {mv/eq0*100:.1f}% 에서 총자산 하루 약 {br.std()*mv/eq0*100:.2f}%p")
    return 0


if __name__ == "__main__":
    sys.exit(main())
