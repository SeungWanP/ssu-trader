"""사전 등록 16-14: 분봉으로 지금 흐름 + 5분 봉 60일로 방향·크기 다시 (읽기만). python tools/dir_size_min.py"""
from __future__ import annotations

import numpy as np
import yfinance as yf


def main() -> int:
    m1 = yf.download("BTC-USD", period="1d", interval="1m", auto_adjust=False, progress=False)
    c1 = m1["Close"].squeeze().dropna().tail(360)
    last = float(c1.iloc[-1])
    print(f"## 1분 봉 최근 6시간 — 지금 {last:,.0f} ({c1.index[-1].tz_convert('Asia/Seoul'):%m/%d %H:%M} KST)\n")
    for mn in (15, 30, 60, 180, 359):
        print(f"- {mn}분 전 {float(c1.iloc[-1-mn]):,.0f} → {(last/float(c1.iloc[-1-mn])-1)*100:+.2f}%")
    print(f"- 6시간 고가 {float(m1['High'].squeeze().tail(360).max()):,.0f} · 저가 {float(m1['Low'].squeeze().tail(360).min()):,.0f} · 1분 변동 {c1.pct_change().std()*100:.3f}%")
    ma60 = float(c1.tail(60).mean())
    print(f"- 최근 60분 평균 {ma60:,.0f} ({'위' if last > ma60 else '아래'}) · 최근 30분 기울기 {np.polyfit(range(30), c1.tail(30).values, 1)[0]:+.1f} USDT/분\n")

    m5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    P = m5.values
    STEP, H = 6, 50 * 12
    GAP, CUSH, NOW, BUF, C = 0.0203, 0.0555, 0.379, 0.003, 0.001
    starts = range(0, len(P) - H, STEP)
    r = np.array([P[s + STEP:s + H + 1:STEP] / P[s] - 1 for s in starts])
    print(f"## 5분 봉 {m5.index[0]:%Y-%m-%d}~{m5.index[-1]:%Y-%m-%d} · 50시간 구간 {len(r)}개 (30분마다 확인) · 50시간 수익 평균 {r[:, -1].mean()*100:+.2f}% · 오른 비율 {(r[:, -1] > 0).mean():.0%}\n")
    print("| 방향 | 명목 | 안전장치 | 교수님 이김 | 21등 밖 |")
    print("|---|---:|---|---:|---:|")
    out = {}
    T = r.shape[1]
    for side in (1, -1):
        for n in (NOW, 0.80, 1.00, 1.20, 1.50):
            for X in (None, 0.035):
                cost0 = C * (abs(n - NOW) if side == 1 else NOW + n)
                path = side * n * r - cost0
                up = path - C * n >= GAP + BUF
                dn = path <= -X if X else np.zeros_like(path, bool)
                tu = np.where(up.any(1), up.argmax(1), T + 1)
                td = np.where(dn.any(1), dn.argmax(1), T + 1)
                win = (tu < td) | ((tu == td) & (path[:, -1] > GAP))
                cutv = np.array([path[i, td[i]] - C * n if td[i] < T else 0 for i in range(len(path))])
                outm = ((td < tu) & (cutv < -CUSH)) | ((tu == td) & (path[:, -1] < -CUSH))
                out[(side, n, X)] = (win.mean(), outm.mean())
                print(f"| {'롱' if side == 1 else '숏'} | {n:.0%} | {'없음' if X is None else f'{X*100:.1f}%p'} | {win.mean():.1%} | {outm.mean():.1%} |")
    ok = [k for k in out if out[k][1] <= 0.03]
    top = max(out[k][0] for k in ok)
    tie = [k for k in ok if top - out[k][0] <= 0.01]
    pick = sorted(tie, key=lambda k: (-k[0], k[1]))[0]
    print(f"\n- 판정: **{'롱' if pick[0] == 1 else '숏'} 명목 {pick[1]:.0%} · 안전장치 {'없음' if pick[2] is None else f'{pick[2]*100:.1f}%p'}** (이김 {out[pick][0]:.1%}, 21등 밖 {out[pick][1]:.1%})")
    print("- 한계: 60일(한 번의 급락장)이라 실질 표본이 작음, 강제청산·펀딩비 무시, 21등·교수님 고정.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
