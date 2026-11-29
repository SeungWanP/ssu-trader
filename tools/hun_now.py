"""사전 등록 16-22: HUN(롱) 반영해 숏 유지·현금·롱 비교 (읽기만). python tools/hun_now.py"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf

import os
P0, KRW = float(os.environ.get("P0", "59900")), 1336.0
OUR, PROF, HUN, HB, SAM = float(os.environ.get("OUR", "-8.17")), -3.95, float(os.environ.get("HUN", "-13.14")), 2.9, -15.54
QS, LIQS = 230.084, 64952.0
BUF, CC = 0.6, 0.0013


def run(c, h, lo, step, side, n, L):
    """side: -1 숏 그대로(n 무시) · 0 현금 · +1 롱 n·L배. 반환 (둘 다, 20등만, 20등 밖)."""
    T = c.shape[1]
    chk = np.zeros(T, bool)
    chk[step - 1::step] = True
    nq = QS * P0 * KRW / 1e8                         # 숏 명목 %p
    if side == -1:
        pnl = -nq * c
        cost0 = 0.0
        liq = P0 * (1 + h) >= LIQS
        liq_loss = -nq * (LIQS / P0 - 1)
        ncl = nq
    elif side == 0:
        pnl = np.zeros_like(c)
        cost0 = nq * CC
        liq = np.zeros_like(c, bool)
        liq_loss = 0
        ncl = 0
    else:
        nn = n * 100 * (1 + OUR / 100)
        pnl = nn * c
        cost0 = (nq + nn) * CC
        dist = 1 / L - 0.02
        liq = lo <= -dist
        liq_loss = -nn / L
        ncl = nn
    ret = OUR - cost0 + pnl
    tl = np.where(liq.any(1), liq.argmax(1), 10**9)
    up = ((ret - ncl * CC) >= PROF + BUF) & chk
    tu = np.where(up.any(1), up.argmax(1), 10**9)
    first = np.minimum(tu, tl)
    fin = np.where(tu == first, np.take_along_axis(ret, np.minimum(tu, T - 1)[:, None], 1)[:, 0] - ncl * CC,
                   np.where(tl == first, OUR - cost0 + liq_loss, ret[:, -1]))
    fin = np.where(first >= 10**9, ret[:, -1], fin)
    hun_end = HUN + HB * c[:, -1] * 100
    beat = fin > PROF
    top20 = fin > np.maximum(hun_end, SAM)
    return (beat & top20).mean(), ((~beat) & top20).mean(), (~top20).mean()


def main() -> int:
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    S = {}
    HH = int(os.environ.get("HH", "23"))
    for lab, df, H, step, filt in (("60일", m5, HH * 12, 6, None), ("2년 급락", h1, HH, 1, crash)):
        c = df["Close"].squeeze().dropna()
        hh = df["High"].squeeze().reindex(c.index).values
        ll = df["Low"].squeeze().reindex(c.index).values
        P = c.values
        st = [s for s in range(0, len(P) - H, step if filt is None else 1) if filt is None or (c.index[s].date() - dt.timedelta(days=1)) in filt]
        S[lab] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([np.maximum.accumulate(hh[s + 1:s + H + 1]) / P[s] - 1 for s in st]),
                  np.array([np.minimum.accumulate(ll[s + 1:s + H + 1]) / P[s] - 1 for s in st]), step)
    print(f"# 사전 등록 16-22 — 우리 {OUR}% · 교수님 {PROF}% · HUN {HUN}%(비트코인 1%당 +{HB}%p) · samgyeopsal {SAM}%\n")
    print("| 안 | 60일: 둘 다 · 20등만 · 20등 밖 | 2년 급락: 둘 다 · 20등만 · 20등 밖 | 평균 둘 다 | 평균 20등 밖 |")
    print("|---|---|---|---:|---:|")
    cands = [("숏 그대로", -1, 0, 0), ("숏 정리 → 현금", 0, 0, 0)] + [(f"숏 정리 → 롱 {int(n*100)}%·10배", 1, n, 10) for n in (1.0, 1.5, 2.0)]
    res = {}
    for nm, sd, n, L in cands:
        rr = [run(*S[k][:3], S[k][3], sd, n, L) for k in S]
        res[nm] = rr
        print(f"| {nm} | {rr[0][0]:.1%} · {rr[0][1]:.1%} · {rr[0][2]:.1%} | {rr[1][0]:.1%} · {rr[1][1]:.1%} · {rr[1][2]:.1%} | "
              f"{np.mean([r[0] for r in rr]):.1%} | {np.mean([r[2] for r in rr]):.1%} |")
    avg = {k: (np.mean([r[0] for r in v]), np.mean([r[2] for r in v])) for k, v in res.items()}
    top = max(a for a, _ in avg.values())
    pick = min((k for k in avg if top - avg[k][0] <= 0.01), key=lambda k: avg[k][1])
    print(f"\n- 판정: **{pick}** (둘 다 {avg[pick][0]:.1%}, 20등 밖 {avg[pick][1]:.1%})")
    print("- 한계: HUN 은 선형(청산·매매 변경 무시), 교수님·22·23등 고정, 2년 급락 표본 몇 번뿐.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
