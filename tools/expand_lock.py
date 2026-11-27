"""사전 등록 16-11: 뒤처진 지금 비트코인 명목 n 으로 키우고, 1시간마다 확인해 0.3%p 앞서면 정리 (읽기만). python tools/expand_lock.py"""
from __future__ import annotations

import numpy as np
import yfinance as yf


def main() -> int:
    h = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    P = h.values
    H = 72
    GAP, CUSH, BUF, NOW, C = 0.0095, 0.0552, 0.003, 0.377, 0.001
    NS = (0.377, 0.60, 0.80, 1.00, 1.20, 1.50)
    starts = range(0, len(P) - H, 1)
    print(f"# 사전 등록 16-11 (비트코인 1시간 봉 {h.index[0]:%Y-%m-%d}~{h.index[-1]:%Y-%m-%d}, 72시간 구간 {len(starts)}개)\n")
    print(f"- 출발: 0.95%p 뒤 · 21등까지 5.52%p · 앞서면 정리 기준 +{BUF*100:.1f}%p\n")
    print("| 비트코인 명목 | 교수님 이김 | 그중 도중 정리 | 21등 밖 | 둘 다 놓침 | 72시간 끝 평균 |")
    print("|---:|---:|---:|---:|---:|---:|")
    res = {}
    for n in NS:
        cost0 = C * abs(n - NOW)
        win = lock = out = 0
        ends = []
        for s in starts:
            path = n * (P[s + 1:s + H + 1] / P[s] - 1) - cost0
            hit = np.nonzero(path - C * n >= GAP + BUF)[0]
            if len(hit):
                win += 1
                lock += 1
                ends.append(path[hit[0]] - C * n)
                continue
            e = path[-1]
            ends.append(e)
            if e > GAP:
                win += 1
            elif e < -CUSH:
                out += 1
        N = len(starts)
        res[n] = (win / N, out / N)
        print(f"| {n:.0%} | {win/N:.1%} | {lock/N:.1%} | {out/N:.1%} | {(N-win)/N:.1%} | {np.mean(ends)*100:+.2f}%p |")
    ok = [n for n in NS if res[n][1] <= 0.10]
    top = max(res[n][0] for n in ok)
    pick = min(n for n in ok if top - res[n][0] <= 0.01)
    print(f"\n- 판정(교수님 이길 확률 최대, 21등 밖 ≤ 10%, 1%p 안이면 작은 명목): **명목 {pick:.0%}** (이김 {res[pick][0]:.1%}, 21등 밖 {res[pick][1]:.1%})")
    print("- 한계: 강제청산·펀딩비 무시, 교수님 03:00 까지 나스닥·월요일 30분·환율 무시, 21등 고정, 겹치는 구간이라 실질 표본은 더 작음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
