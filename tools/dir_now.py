"""사전 등록 16-20: 지금 숏 유지 vs 정리 후 롱·숏 새로 (읽기만). python tools/dir_now.py"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf

import os
P0, LIQK, Q0 = float(os.environ.get("P0", "58450")), 60832.0, 142.344
KRW, EQ = 1336.0, 95.0e8
GAP, CUSH = float(os.environ.get("GAP", "0.0109")), float(os.environ.get("CUSH", "0.0422"))
BUF, C, IMP = 0.003, 0.001, 0.0003
TIERS = ((3e5, 0.004, 125), (8e5, 0.005, 100), (3e6, 0.0065, 75), (1.2e7, 0.010, 50), (7e7, 0.020, 25))
N0 = Q0 * P0 * KRW / EQ


def tier(notional):
    for cap, mm, mx in TIERS:
        if notional <= cap:
            return mm, mx
    return 0.025, 20


def sim(c, h, lo, step, side, n, dist, cost0, margin):
    T = c.shape[1]
    chk = np.zeros(T, bool)
    chk[step - 1::step] = True
    g = side * n * c - cost0
    liq = (h >= dist) if side < 0 else (lo <= -dist)
    tl = np.where(liq.any(1), liq.argmax(1), 10**9)
    up = ((g - C * n) >= GAP + BUF) & chk
    tu = np.where(up.any(1), up.argmax(1), 10**9)
    win = (tu < tl) | ((tu >= 10**9) & (tl >= 10**9) & (g[:, -1] > GAP))
    endv = np.where(tl < tu, -margin - cost0, np.where(tu < 10**9, 0, g[:, -1]))
    out = (~win) & (endv < -CUSH)
    return win.mean(), out.mean()


def main() -> int:
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    m1 = yf.download("BTC-USD", period="1d", interval="1m", auto_adjust=False, progress=False)["Close"].squeeze().dropna().tail(360)
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    last = float(m1.iloc[-1])
    print("## 1분 봉 최근 6시간 (참고)\n")
    for mn in (15, 60, 180, 359):
        print(f"- {mn}분 전 대비 {(last/float(m1.iloc[-1-mn])-1)*100:+.2f}%")
    print(f"- 지금 {last:,.0f} · 6시간 고저 {float(m1.max()):,.0f}/{float(m1.min()):,.0f} · 60분 평균 {float(m1.tail(60).mean()):,.0f} · 30분 기울기 {np.polyfit(range(30), m1.tail(30).values, 1)[0]:+.1f}/분\n")
    S = {}
    HH = int(os.environ.get("HH", "28"))
    for lab, df, H, step, filt in (("60일", m5, HH * 12, 6, None), ("2년 급락", h1, HH, 1, crash)):
        c = df["Close"].squeeze().dropna()
        hh = df["High"].squeeze().reindex(c.index).values
        ll = df["Low"].squeeze().reindex(c.index).values
        P = c.values
        st = [s for s in range(0, len(P) - H, step if filt is None else 1) if filt is None or (c.index[s].date() - dt.timedelta(days=1)) in filt]
        S[lab] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([np.maximum.accumulate(hh[s + 1:s + H + 1]) / P[s] - 1 for s in st]),
                  np.array([np.minimum.accumulate(ll[s + 1:s + H + 1]) / P[s] - 1 for s in st]), step)
    res = {}
    kdist = LIQK / P0 - 1
    kmargin = Q0 * (LIQK - P0) * KRW / EQ
    res[("K", "숏", N0, 0)] = [sim(*S[k][:3], S[k][3], -1, N0, kdist, 0.0, kmargin) for k in S]
    for side, nm in ((-1, "숏"), (1, "롱")):
        for n in (0.8, 1.2, 1.5, 2.0):
            for L in (10, 15, 20, 25, 35, 50):
                mm, mx = tier(n * EQ / KRW)
                if L > mx:
                    continue
                cost0 = C * N0 + IMP * N0 + C * n + IMP * n
                res[("N", nm, n, L)] = [sim(*S[k][:3], S[k][3], side, n, 1 / L - mm, cost0, n / L) for k in S]
    print("| 안 | 방향 | 명목 | 배수 | 60일: 이김 · 21등 밖 | 2년 급락: 이김 · 21등 밖 | 평균 이김 |")
    print("|---|---|---:|---:|---|---|---:|")
    for k, v in sorted(res.items(), key=lambda kv: -np.mean([w for w, _ in kv[1]])):
        tag = "지금 숏 그대로" if k[0] == "K" else "새로"
        print(f"| {tag} | {k[1]} | {k[2]:.0%} | {k[3] or 25} | {v[0][0]:.1%} · {v[0][1]:.1%} | {v[1][0]:.1%} · {v[1][1]:.1%} | {np.mean([w for w, _ in v]):.1%} |")
    for lim in (0.10, 0.03):
        ok = {k: np.mean([w for w, _ in v]) for k, v in res.items() if all(o <= lim for _, o in v)}
        top = max(ok.values())
        kk = ("K", "숏", N0, 0)
        pick = kk if kk in ok and top - ok[kk] <= 0.01 else max(ok, key=ok.get)
        print(f"\n- 판정(21등 밖 ≤ {lim:.0%}): **{'지금 숏 그대로' if pick[0] == 'K' else '정리 후 새로 ' + pick[1]} 명목 {pick[2]:.0%} · {pick[3] or 25}배** (평균 이김 {ok[pick]:.1%}) · 지금 숏 그대로 {ok.get(kk, float('nan')):.1%}")
    print("- 한계: 21등·교수님 고정(21등도 숏이라 실제로는 같이 움직임), 등급 가정, 펀딩비 무시.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
