"""사전 등록 16-31: 교수님이 마감까지 따라올 확률 — 주말 갭 + 개장 30분 + 환율 (읽기만). python tools/prof_gap.py"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402

PB, PUSD, OURUSD = 0.73, 0.46, None


def main() -> int:
    lb = api.get("/api/leaderboard", auth=False)
    rows = lb if isinstance(lb, list) else (lb.get("rows") or lb.get("leaderboard") or [])
    nick = json.loads((Path(__file__).resolve().parents[1] / "risk.json").read_text(encoding="utf-8"))["nickname"]
    us = next(r for r in rows if r.get("nickname") == nick)
    pr = next(r for r in rows if r.get("id") == "testcrew")
    our, prof = float(us["returnPct"]), float(pr["returnPct"])
    f = api.get("/api/futures")
    usdt = float(((f.get("wallets") or {}).get("USDT")) or 0)
    krw = json.loads((Path(__file__).resolve().parents[1] / "state" / "rules.json").read_text(encoding="utf-8")).get("fxNow", {}).get("krwPerUsdt", 1340)
    our_usd = usdt * float(krw) / 1e8                     # %p (100억 = 100)
    gap = our - prof
    print(f"# 사전 등록 16-31 — 우리 {our:+.2f}% · 교수님 {prof:+.2f}% · 차이 {gap:+.2f}%p · 우리 달러성 자산(USDT) {our_usd:.1f}%p · 교수님 달러 비중 약 {PUSD*100:.0f}%")

    d = yf.download("^NDX", start="2016-01-01", interval="1d", auto_adjust=False, progress=False)
    o, c = d["Open"].squeeze(), d["Close"].squeeze()
    g = (o / c.shift(1) - 1).dropna()
    wk = g[g.index.dayofweek == 0]                       # 월요일 갭(주말)
    m5 = yf.download("^NDX", period="60d", interval="5m", auto_adjust=False, progress=False)
    mc, mo = m5["Close"].squeeze().dropna(), m5["Open"].squeeze()
    ny = mc.index.tz_convert("America/New_York")
    o30 = []
    for day in sorted(set(ny.date)):
        ix = mc.index[ny.date == day]
        if len(ix) >= 7:
            o30.append(float(mc.reindex([ix[5]]).iloc[0]) / float(mo.reindex([ix[0]]).iloc[0]) - 1)
    o30 = np.array(o30)
    fx = yf.download("KRW=X", period="3y", interval="1d", auto_adjust=False, progress=False)["Close"].squeeze().dropna().pct_change().dropna()
    print(f"- 표본: 월요일 갭 {len(wk)}번(2016~, 표준편차 {wk.std()*100:.2f}%, 최대 {wk.max()*100:+.2f}%) · 모든 날 갭 {len(g)}번 · 개장 30분 {len(o30)}일(표준편차 {o30.std()*100:.2f}%, 최대 {o30.max()*100:+.2f}%) · 원달러 하루 표준편차 {fx.std()*100:.2f}%")

    # 지금 나스닥 선물: 금요일 현물 종가 시각(11/27 13:00 ET) 대비
    nq = yf.download("NQ=F", period="5d", interval="5m", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    t_fri = pd.Timestamp("2026-11-27 13:00", tz="America/New_York")
    ref = nq[nq.index <= t_fri]
    nq_move = float(nq.iloc[-1]) / float(ref.iloc[-1]) - 1 if len(ref) else float("nan")
    print(f"- 지금 나스닥 선물 {float(nq.iloc[-1]):,.0f} ({nq.index[-1].tz_convert('Asia/Seoul'):%m/%d %H:%M}) · 금요일 현물 마감 때 {float(ref.iloc[-1]):,.0f} → **{nq_move*100:+.2f}%** (지금 기준 갭 예상)")

    rng = np.random.default_rng(1631)
    S = 200_000
    need = gap / PB
    for name, gp in (("월요일 갭 전체 역사", wk.values), ("모든 날 갭", g.values)):
        G = rng.choice(gp, S)
        O = rng.choice(o30, S)
        F = rng.choice(fx.values, S)
        prof_f = prof + PB * 100 * ((1 + G) * (1 + O) - 1) + PUSD * 100 * F * (1 + prof / 100)
        our_f = our + our_usd * F
        p = (prof_f >= our_f).mean()
        print(f"- [{name}] 교수님이 따라올 확률 **{p*100:.2f}%** (나스닥이 금 종가→월 10:00 ET 약 {need:+.2f}% 넘게 올라야)")
    # 지금 선물 시세를 갭으로 놓고(그 뒤 개장까지 남은 움직임 + 개장 30분)
    rest = wk.std() * 0.6
    G = nq_move + rng.normal(0, rest, S)
    O = rng.choice(o30, S)
    F = rng.choice(fx.values, S)
    prof_f = prof + PB * 100 * ((1 + G) * (1 + O) - 1) + PUSD * 100 * F * (1 + prof / 100)
    our_f = our + our_usd * F
    print(f"- [지금 선물 시세 반영, 개장까지 남은 변동 표준편차 {rest*100:.2f}%] 교수님이 따라올 확률 **{(prof_f >= our_f).mean()*100:.2f}%**")
    print(f"- 역사적으로 나스닥100 (전 종가 → 개장 30분 뒤) {need:+.2f}% 넘게 오른 날: 갭만 {int((g >= need/100).sum())}번 / {len(g)}번")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
