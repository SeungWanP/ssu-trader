"""사전 등록 16-19: 숏 보유 중 21등 간격 — 숏 수량별 교수님 이김·21등 밖 (읽기만). python tools/guard21.py"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf

P0, ENT, LIQ, Q0 = 58449.0, 58996.0, 60832.0, 142.344
KRW, EQ = 1336.0, 95.0e8
GAP, BUF, C = 0.0108, 0.003, 0.001
QS = (142.344, 125, 103, 80, 60, 40, 0)


def run(c, h, step, q, cush):
    pct = lambda usdt: usdt * KRW / 1e10  # noqa: E731  (총자산 대비, 100억 기준 %p 단위의 비율)
    cost0 = pct((Q0 - q) * P0 * C)
    T = c.shape[1]
    chk = np.zeros(T, bool)
    chk[step - 1::step] = True
    if q == 0:
        e = -cost0
        return float(e > GAP), float(e < -cush)
    px = P0 * (1 + c)
    gain = pct(q * (P0 - px)) - cost0                    # 지금부터 늘어나는 손익
    liq = P0 * (1 + h) >= LIQ
    tl = np.where(liq.any(1), liq.argmax(1), 10**9)
    up = ((gain - pct(q * px * C)) >= GAP + BUF) & chk
    tu = np.where(up.any(1), up.argmax(1), 10**9)
    loss_liq = pct(q * (P0 - LIQ)) - cost0               # 청산 때 (지금 대비)
    win = (tu < tl) | ((tu >= 10**9) & (tl >= 10**9) & (gain[:, -1] > GAP))
    endv = np.where(tl < tu, loss_liq, np.where(tu < 10**9, 0, gain[:, -1]))
    out = (~win) & (endv < -cush)
    return win.mean(), out.mean()


def main() -> int:
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    S = {}
    for lab, df, H, step, filt in (("60일", m5, 29 * 12, 6, None), ("2년 급락", h1, 29, 1, crash)):
        c = df["Close"].squeeze().dropna()
        hh = df["High"].squeeze().reindex(c.index).values
        P = c.values
        st = [s for s in range(0, len(P) - H, step if filt is None else 1) if filt is None or (c.index[s].date() - dt.timedelta(days=1)) in filt]
        S[lab] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([np.maximum.accumulate(hh[s + 1:s + H + 1]) / P[s] - 1 for s in st]), step)
    print(f"# 사전 등록 16-19 — 숏 수량별 (지금 {P0:,.0f} · 청산 {LIQ:,.0f} · 교수님 {GAP*100:.2f}%p 뒤 · 29시간)\n")
    for cush, lab in ((0.0427, "21등 지금 −9.30% (4.27%p)"), (0.0327, "21등이 +1%p 더 올라올 때 (3.27%p)")):
        print(f"## {lab}\n")
        print("| 숏 수량 | 청산 때 우리 | 60일: 이김 · 21등 밖 | 2년 급락: 이김 · 21등 밖 |")
        print("|---:|---:|---|---|")
        res = {}
        for q in QS:
            rr = [run(*S[k][:2], S[k][2], q, cush) for k in S]
            res[q] = rr
            liq_ret = -5.03 + (q * (P0 - LIQ) - (Q0 - q) * P0 * C) * KRW / 1e8
            print(f"| {q:g} BTC | {liq_ret:+.2f}% | {rr[0][0]:.1%} · {rr[0][1]:.1%} | {rr[1][0]:.1%} · {rr[1][1]:.1%} |")
        ok = {q: np.mean([w for w, _ in v]) for q, v in res.items() if all(o <= 0.03 for _, o in v)}
        top = max(ok.values())
        pick = max(q for q in ok if top - ok[q] <= 0.01)
        print(f"\n- 판정: **숏 {pick:g} BTC** (이김 평균 {ok[pick]:.1%})\n")
    print("- 한계: 21등·교수님 고정(21등이 움직이면 다시 봐야 함), 펀딩비 무시, 겹치는 구간.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
