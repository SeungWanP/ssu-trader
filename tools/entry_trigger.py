"""사전 등록 16-16: 숏 120%·25배 진입 시점 조건 비교 (읽기만). python tools/entry_trigger.py"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf

GAP, CUSH, NOWC, N, L, MM, BUF, C = 0.0199, 0.0558, 0.379, 1.2, 25, 0.010, 0.003, 0.001


def run(C_, Hh, Ll, step, trig):
    """C_: (구간, 시점) 시작 대비 종가 수익률. trig: 0=지금, 음수=그만큼 하락 시, 양수=상승 시."""
    win = out = hit = 0
    dist = 1 / L - MM
    for i in range(len(C_)):
        c, h, lo = C_[i], Hh[i], Ll[i]
        if trig == 0:
            t0 = -1
        elif trig < 0:
            k = np.nonzero(lo <= trig)[0]
            t0 = k[0] if len(k) else None
        else:
            k = np.nonzero(h >= trig)[0]
            t0 = k[0] if len(k) else None
        if t0 is None:                                   # 끝까지 안 닿음: 롱 38% 그대로
            e = NOWC * c[-1]
            win += e > GAP
            out += e < -CUSH
            continue
        hit += 1
        p0 = 1 + (c[t0] if t0 >= 0 else 0.0)
        pre = NOWC * (p0 - 1)                            # 진입 전 롱 손익
        cost0 = C * (NOWC + N) + 0.0003 * N
        rel = (1 + c[t0 + 1:]) / p0 - 1
        relh = (1 + h[t0 + 1:]) / p0 - 1
        if len(rel) == 0:
            e = pre - cost0
            win += e > GAP
            out += e < -CUSH
            continue
        g = pre - N * rel - cost0
        liq = np.maximum.accumulate(relh) >= dist
        tl = liq.argmax() if liq.any() else 10**9
        chk = np.zeros(len(g), bool)
        chk[(step - 1 - (t0 + 1)) % step::step] = True
        up = (g - C * N >= GAP + BUF) & chk
        tu = up.argmax() if up.any() else 10**9
        if tu < tl:
            win += 1
        elif tl < 10**9:
            out += (pre - N / L - cost0) < -CUSH
        else:
            win += g[-1] > GAP
            out += g[-1] < -CUSH
    n = len(C_)
    return win / n, out / n, hit / n


def main() -> int:
    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    h1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash = {i.date() for k, (i, v) in enumerate(d.items()) if k >= 50 and v / m50.iloc[k] - 1 <= -0.15 and v / d.iloc[k - 30] - 1 <= -0.15}
    S = {}
    for lab, df, H, step, filt in (("5분 봉 60일", m5, 600, 6, None), ("1시간 봉 2년 급락 국면", h1, 50, 1, crash)):
        c = df["Close"].squeeze().dropna()
        hh = df["High"].squeeze().reindex(c.index).values
        ll = df["Low"].squeeze().reindex(c.index).values
        P = c.values
        st = [s for s in range(0, len(P) - H, step if filt is None else 1) if filt is None or (c.index[s].date() - dt.timedelta(days=1)) in filt]
        S[lab] = (np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in st]), np.array([hh[s + 1:s + H + 1] / P[s] - 1 for s in st]),
                  np.array([ll[s + 1:s + H + 1] / P[s] - 1 for s in st]), step)
    print("# 사전 등록 16-16 — 숏 120%·25배 진입 시점 조건\n")
    print("| 진입 조건 | 60일: 이김 · 21등 밖 · 조건 닿음 | 2년 급락: 이김 · 21등 밖 · 조건 닿음 |")
    print("|---|---|---|")
    res = {}
    for t, lab in ((0, "(a) 지금"), (-0.005, "(b) 0.5% 내리면"), (-0.010, "(c) 1.0% 내리면"), (0.005, "(d) 0.5% 오르면"), (0.010, "(e) 1.0% 오르면")):
        rr = [run(*S[k][:3], S[k][3], t) for k in S]
        res[lab] = rr
        print(f"| {lab} | {rr[0][0]:.1%} · {rr[0][1]:.1%} · {rr[0][2]:.0%} | {rr[1][0]:.1%} · {rr[1][1]:.1%} · {rr[1][2]:.0%} |")
    ok = {k: np.mean([r[0] for r in v]) for k, v in res.items() if all(r[1] <= 0.03 for r in v)}
    top = max(ok.values())
    pick = "(a) 지금" if top - ok.get("(a) 지금", -1) <= 0.01 else max(ok, key=ok.get)
    print(f"\n- 판정: **{pick}** (두 표본 평균 이김 {ok[pick]:.1%}) · 평균: " + " / ".join(f"{k} {v:.1%}" for k, v in ok.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
