"""사전 등록 16-15: 숏 명목 × 배수 (강제청산 = 즉시 손절) (읽기만). python tools/lev_size.py"""
from __future__ import annotations

import datetime as dt
import os

import numpy as np
import yfinance as yf

EQ_USDT = 94.0e8 / 1336          # 총자산(USDT 환산)
TIERS = ((3e5, 0.004, 125), (8e5, 0.005, 100), (3e6, 0.0065, 75), (1.2e7, 0.010, 50), (7e7, 0.020, 25))


def tier(notional):
    for cap, mm, mx in TIERS:
        if notional <= cap:
            return mm, mx
    return 0.025, 20


def sim(C, Hh, step, H, GAP, CUSH, NOWC, n, L, side=-1, Lo=None):
    """C·Hh: (구간, 시점) 종가·고가 수익률. 반환 (이김, 21등 밖, 강제청산)."""
    mm, mx = tier(n * EQ_USDT)
    if L > mx:
        return None
    dist = 1 / L - mm                                  # 숏이 버티는 상승 폭
    cost0 = (0.001 * (NOWC + n) if side < 0 else 0.001 * abs(n - NOWC)) + 0.0003 * n
    margin = n / L
    gain = side * n * C - cost0
    liq = Hh >= dist if side < 0 else Lo <= -dist
    tl = np.where(liq.any(1), liq.argmax(1), 10**9)
    chk = np.zeros(C.shape[1], bool)
    chk[step - 1::step] = True
    up = (gain - 0.001 * n >= GAP + 0.003) & chk
    tu = np.where(up.any(1), up.argmax(1), 10**9)
    win = tu < tl
    endv = np.where(tl < 10**9, -margin - cost0, gain[:, -1])
    win |= (tu >= 10**9) & (tl >= 10**9) & (gain[:, -1] > GAP)
    out = (~win) & (endv < -CUSH)
    return win.mean(), out.mean(), (tl < tu).mean(), margin, dist


def main() -> int:
    GAP, NOWC = 0.0199, 0.379
    CUSH = float(os.environ.get("CUSH", "0.0558"))
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    c5, h5, l5 = m5["Close"].squeeze().dropna(), m5["High"].squeeze(), m5["Low"].squeeze()
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    c1, hh1, ll1 = h1["Close"].squeeze().dropna(), h1["High"].squeeze(), h1["Low"].squeeze()
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    samples = {}
    P, Hi, Lw = c5.values, h5.reindex(c5.index).values, l5.reindex(c5.index).values
    H = 600
    PRE = float(os.environ.get("PRE24", "0"))        # 16-17: 시작 직전 24시간 수익 ≤ PRE 인 시점만
    st = [s for s in range(288, len(P) - H, 6) if not PRE or P[s] / P[s - 288] - 1 <= PRE]
    samples["5분 봉 60일"] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([np.maximum.accumulate(Hi[s + 1:s + H + 1]) / P[s] - 1 for s in st]), 6,
                           np.array([np.minimum.accumulate(Lw[s + 1:s + H + 1]) / P[s] - 1 for s in st]))
    P, Hi, Lw = c1.values, hh1.reindex(c1.index).values, ll1.reindex(c1.index).values
    H = 50
    st = [s for s in range(24, len(P) - H) if (c1.index[s].date() - dt.timedelta(days=1)) in crash and (not PRE or P[s] / P[s - 24] - 1 <= PRE)]
    samples["1시간 봉 2년 급락 국면"] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([np.maximum.accumulate(Hi[s + 1:s + H + 1]) / P[s] - 1 for s in st]), 1,
                                   np.array([np.minimum.accumulate(Lw[s + 1:s + H + 1]) / P[s] - 1 for s in st]))
    print("# 사전 등록 16-15 — 숏 명목 × 배수 (강제청산이 즉시 손절)\n")
    print(f"- 출발 1.99%p 뒤 · 지키는 선까지 {CUSH*100:.2f}%p · 총자산 약 {EQ_USDT/1e6:.1f}M USDT · 등급 가정 {TIERS}\n")
    res = {}
    for lab, (C, Hm, step, Lm) in samples.items():
        print(f"## {lab} ({len(C)}구간) — 50시간 수익 평균 {C[:, -1].mean()*100:+.2f}% · 오른 비율 {(C[:, -1] > 0).mean():.0%}\n")
        print("| 방향 | 명목 | 배수 | 증거금 | 버티는 폭 | 이김 | 지키는 선 밖 | 강제청산 먼저 |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|")
        for side in (-1, 1):
            for n in (0.8, 1.2, 1.5, 2.0):
                for L in (3, 10, 15, 20, 25, 35, 50):
                    r = sim(C, Hm, step, None, GAP, CUSH, NOWC, n, L, side, Lm)
                    if r is None:
                        continue
                    res.setdefault((side, n, L), []).append(r[:2])
                    print(f"| {'숏' if side < 0 else '롱'} | {n:.0%} | {L} | {r[3]*100:.1f}%p | {r[4]*100:.1f}% | {r[0]:.1%} | {r[1]:.1%} | {r[2]:.1%} |")
        print("")
    ok = {k: v for k, v in res.items() if len(v) == 2 and all(o <= 0.03 for _, o in v)}
    avg = {k: np.mean([w for w, _ in v]) for k, v in ok.items()}
    top = max(avg.values())
    for sd in (-1, 1):
        a2 = {k: v for k, v in avg.items() if k[0] == sd}
        b = max(a2, key=lambda k: a2[k])
        print(f"- {'숏' if sd < 0 else '롱'} 최선: 명목 {b[1]:.0%} · {b[2]}배 · 두 표본 이김 {[f'{w:.1%}' for w, _ in res[b]]} · 선 밖 {[f'{o:.1%}' for _, o in res[b]]}")
    pick = sorted([k for k in avg if top - avg[k] <= 0.01], key=lambda k: (-k[0], k[2], k[1]))[0]
    print(f"- 판정: **{'숏' if pick[0] < 0 else '롱'} 명목 {pick[1]:.0%} · {pick[2]}배** (증거금 {pick[1]/pick[2]*100:.1f}%p) · 두 표본 이김 {[f'{w:.1%}' for w, _ in res[pick]]}")
    print("- 한계: 바이낸스 등급은 가정값(누적 유지증거금 공제 무시 → 보수적), 마크가격 대신 시장가 고가, 펀딩비 무시(지금 숏이 받는 쪽), 교수님·21등 고정.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
