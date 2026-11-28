"""사전 등록 16-18: 숏 120%·25배 + 60,000(+1.35%) 에서 정리/뒤집기 (읽기만). python tools/flip60k.py"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf

GAP, CUSH, NOWC, N, L, MM, BUF, C, TRIG = 0.0199, 0.0558, 0.379, 1.2, 25, 0.010, 0.003, 0.001, 60000 / 59200 - 1
DIST = 1 / L - MM


def path_run(c, h, lo, chk, mode):
    """반환 (이김, 끝 손익). c·h·lo: 시작가 대비 수익률 배열(시점별)."""
    g0 = -(C * (NOWC + N) + 0.0003 * N)
    side, ent, base = -1, 0.0, g0                       # 숏, 진입 수익률 기준, 누적 손익
    for t in range(len(c)):
        pe = 1 + ent
        if side == -1 and (1 + h[t]) / pe - 1 >= DIST:
            return False, base - N / L                   # 숏 강제청산
        if side == 1 and (1 + lo[t]) / pe - 1 <= -DIST:
            return False, base - N / L                   # 롱 강제청산
        if side == 0:
            continue
        cur = base + side * N * ((1 + c[t]) / pe - 1)
        if chk[t]:
            if cur - C * N >= GAP + BUF:
                return True, cur - C * N
            if side == -1 and mode != "A" and c[t] >= TRIG:
                base = cur - C * N - (0.0003 * N if mode == "C" else 0)
                if mode == "B":
                    side = 0
                else:
                    base -= C * N
                    side, ent = 1, c[t]
    if side == 0:
        e = base
    else:
        e = base + side * N * ((1 + c[-1]) / (1 + ent) - 1)
    return e > GAP, e


def main() -> int:
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    print("# 사전 등록 16-18 — 숏 120%·25배 + 60,000 규칙\n")
    print("| 안 | 60일: 이김 · 21등 밖 · 평균 | 2년 급락: 이김 · 21등 밖 · 평균 |")
    print("|---|---|---|")
    res = {}
    rows = {}
    for lab, df, H, step, filt in (("60", m5, 600, 6, None), ("2y", h1, 50, 1, crash)):
        c = df["Close"].squeeze().dropna()
        hh = df["High"].squeeze().reindex(c.index).values
        ll = df["Low"].squeeze().reindex(c.index).values
        P = c.values
        st = [s for s in range(0, len(P) - H, step if filt is None else 1) if filt is None or (c.index[s].date() - dt.timedelta(days=1)) in filt]
        chk = np.zeros(H, bool)
        chk[step - 1::step] = True
        for mode in "ABC":
            w = o = 0
            ends = []
            for s in st:
                cc = P[s + 1:s + H + 1] / P[s] - 1
                win, e = path_run(cc, hh[s + 1:s + H + 1] / P[s] - 1, ll[s + 1:s + H + 1] / P[s] - 1, chk, mode)
                w += win
                o += (not win) and e < -CUSH
                ends.append(e)
            rows.setdefault(mode, []).append((w / len(st), o / len(st), float(np.mean(ends))))
    names = {"A": "(A) 지금 계획", "B": "(B) 60,000 에서 정리(손절)", "C": "(C) 60,000 에서 롱으로 뒤집기"}
    for m, v in rows.items():
        print(f"| {names[m]} | {v[0][0]:.1%} · {v[0][1]:.1%} · {v[0][2]*100:+.2f}%p | {v[1][0]:.1%} · {v[1][1]:.1%} · {v[1][2]*100:+.2f}%p |")
        if all(x[1] <= 0.03 for x in v):
            res[m] = np.mean([x[0] for x in v])
    top = max(res.values())
    pick = "A" if top - res.get("A", -1) <= 0.01 else max(res, key=res.get)
    print(f"\n- 판정: **{names[pick]}** · 평균 이김 " + " / ".join(f"{names[k]} {v:.1%}" for k, v in res.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
