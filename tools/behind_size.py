"""사전 등록 16-10: 주말에 교수님보다 뒤처졌을 때 비트코인 명목 크기 (읽기만). python tools/behind_size.py"""
from __future__ import annotations

import numpy as np
import yfinance as yf


def main() -> int:
    d = yf.download("BTC-USD", start="2014-09-17", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    P = d.values
    r3 = P[3:] / P[:-3] - 1
    ma50 = d.rolling(50).mean().values
    crash = np.array([t >= 50 and P[t] / ma50[t] - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15 for t in range(len(P) - 3)])
    NOW, CUT, CUSH = 0.385, 0.001, 0.065
    NS = (0.0, 0.385, 0.60, 0.80, 1.00, 1.50)
    print(f"# 사전 등록 16-10 — 주말에 교수님보다 뒤처졌을 때 (비트코인 3일 수익 {len(r3)}구간, 급락 국면 {crash.sum()}구간)\n")
    print(f"- 비트코인 3일 수익: 표준편차 모든 날 {r3.std()*100:.1f}% · 급락 국면 {r3[crash].std()*100:.1f}% · 평균 {r3.mean()*100:+.2f}% / {r3[crash].mean()*100:+.2f}%\n")
    best = {}
    for lab, R in (("모든 날", r3), ("급락 국면", r3[crash])):
        print(f"## {lab}\n")
        print("| 뒤처진 폭 | " + " | ".join(f"명목 {n:.0%}" for n in NS) + " |")
        print("|---|" + "---:|" * len(NS))
        for g in (0.0025, 0.005, 0.01):
            cells = []
            for n in NS:
                chg = n * R - CUT * abs(n - NOW) - (CUT * NOW if n == 0 else 0)
                pb = np.mean(chg > g)
                p21 = np.mean(chg < -CUSH)
                cells.append(f"{pb:.0%} · {p21:.1%}")
                best.setdefault((lab, g), []).append((n, pb, p21))
            print(f"| {g*100:.2f}%p | " + " | ".join(cells) + " |")
        print("\n(칸 = 교수님 다시 앞설 확률 · 21등 밑으로 떨어질 확률)\n")
    print("## 판정 (미리 정한 기준: 교수님 위 최대, 21등 밑 ≤ 2%, 1%p 안이면 작은 명목)\n")
    for (lab, g), v in best.items():
        ok = [x for x in v if x[2] <= 0.02]
        top = max(x[1] for x in ok)
        pick = min((x for x in ok if top - x[1] <= 0.01), key=lambda x: x[0])
        print(f"- {lab} · {g*100:.2f}%p 뒤: **명목 {pick[0]:.0%}** (교수님 위 {pick[1]:.0%}, 21등 밑 {pick[2]:.1%})")
    print("\n한계: 펀딩비·강제청산 무시, 교수님 월요일 나스닥 30분·환율 차이 무시, 21등 고정.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
