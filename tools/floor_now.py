"""사전 등록 16-21: 숏 230 BTC 보유 중 20등 안전장치 선 (읽기만). python tools/floor_now.py"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf

P0, LIQ, Q = 59936.0, 64952.0, 230.084
KRW, OUR, GAP, R21, BUF, C, IMP = 1336.0, -8.32, 4.37, -14.39, 0.6, 0.001, 0.0003


def run(c, h, step, X):
    T = c.shape[1]
    chk = np.zeros(T, bool)
    chk[step - 1::step] = True
    px = P0 * (1 + c)
    pnl = Q * (P0 - px) * KRW / 1e8                       # %p (100억 기준)
    close_cost = Q * px * (C + IMP) * KRW / 1e8
    ret = OUR + pnl
    liq = P0 * (1 + h) >= LIQ
    tl = np.where(liq.any(1), liq.argmax(1), 10**9)
    up = ((pnl - close_cost) >= GAP + BUF) & chk
    tu = np.where(up.any(1), up.argmax(1), 10**9)
    if X is None:
        td = np.full(len(c), 10**9)
    else:
        dn = (ret <= X) & chk
        td = np.where(dn.any(1), dn.argmax(1), 10**9)
    first = np.minimum(np.minimum(tu, tl), td)
    win = (tu == first) & (tu < 10**9)
    end_ret = np.where(first >= 10**9, ret[:, -1],
                       np.where(tl == first, OUR + Q * (P0 - LIQ) * KRW / 1e8,
                                np.where(td == first, np.take_along_axis(ret - close_cost, np.minimum(td, T - 1)[:, None], 1)[:, 0], 0)))
    win |= (first >= 10**9) & (ret[:, -1] > OUR + GAP)
    out = (~win) & (end_ret < R21)
    cut = (td == first) & (td < 10**9) & (td < tl)
    return win.mean(), out.mean(), cut.mean()


def main() -> int:
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    S = {}
    for lab, df, H, step, filt in (("60일", m5, 23 * 12, 6, None), ("2년 급락", h1, 23, 1, crash)):
        c = df["Close"].squeeze().dropna()
        hh = df["High"].squeeze().reindex(c.index).values
        P = c.values
        st = [s for s in range(0, len(P) - H, step if filt is None else 1) if filt is None or (c.index[s].date() - dt.timedelta(days=1)) in filt]
        S[lab] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([np.maximum.accumulate(hh[s + 1:s + H + 1]) / P[s] - 1 for s in st]), step)
    print(f"# 사전 등록 16-21 — 지금 숏 230 BTC · 비트코인 {P0:,.0f} · 우리 {OUR}% · 교수님 {GAP}%p 뒤 · 21등 {R21}%\n")
    print("| 안전장치 (우리 수익률) | 비트코인 대략 | 60일: 이김 · 21등 밖 · 안전장치로 정리 | 2년 급락: 이김 · 21등 밖 · 정리 |")
    print("|---|---:|---|---|")
    res = {}
    for X in (None, -11.0, -11.5, -12.0, -12.5, -13.0):
        rr = [run(*S[k][:2], S[k][2], X) for k in S]
        res[X] = rr
        bpx = "-" if X is None else f"{P0 * (1 + (OUR - X) / (Q * P0 * KRW / 1e8)):,.0f}"
        print(f"| {'없음' if X is None else f'{X:+.1f}%'} | {bpx} | {rr[0][0]:.1%} · {rr[0][1]:.1%} · {rr[0][2]:.0%} | {rr[1][0]:.1%} · {rr[1][1]:.1%} · {rr[1][2]:.0%} |")
    ok = {X: np.mean([w for w, _, _ in v]) for X, v in res.items() if all(o <= 0.03 for _, o, _ in v)}
    top = max(ok.values())
    pick = min((X for X in ok if top - ok[X] <= 0.01), key=lambda x: (x is not None, x if x is not None else 0))
    print(f"\n- 판정: **안전장치 {'없음' if pick is None else f'{pick:+.1f}%'}** (평균 이김 {ok[pick]:.1%})")
    print("- 한계: 21등·교수님 고정, 15분 확인을 봉 종가로 근사(그 사이 더 밀릴 수 있음), 펀딩비 무시.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
