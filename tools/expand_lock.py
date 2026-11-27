"""사전 등록 16-11: 뒤처진 지금 비트코인 명목 n 으로 키우고, 1시간마다 확인해 0.3%p 앞서면 정리 (읽기만). python tools/expand_lock.py"""
from __future__ import annotations

import numpy as np
import yfinance as yf


def main() -> int:
    h = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    P = h.values
    import os
    H = int(os.environ.get("H", "72"))
    GAP = float(os.environ.get("GAP", "0.0095"))
    CUSH = float(os.environ.get("CUSH", "0.0552"))
    NOW = float(os.environ.get("NOWN", "0.377"))
    BUF, C = 0.003, 0.001
    NS = (NOW, 0.60, 0.80, 1.00, 1.20, 1.50)
    starts = range(0, len(P) - H, 1)
    print(f"# 사전 등록 16-11·16-12 (비트코인 1시간 봉 {h.index[0]:%Y-%m-%d}~{h.index[-1]:%Y-%m-%d}, 72시간 구간 {len(starts)}개)\n")
    print(f"- 출발: {GAP*100:.2f}%p 뒤 · 21등까지 {CUSH*100:.2f}%p · 남은 {H}시간 · 지금 명목 {NOW:.0%} · 앞서면 정리 기준 +{BUF*100:.1f}%p\n")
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
    # 16-12: 20등 안전장치
    print("\n## 16-12: 손실 X%p 에 닿으면 전부 정리 (20등 지키기)\n")
    print("| 명목 | 안전장치 X | 교수님 이김 | 21등 밖 | 안전장치로 정리 |")
    print("|---:|---:|---:|---:|---:|")
    res2 = {}
    for n in (0.80, 1.00, 1.20, 1.50):
        for X in (None, 0.025, 0.035, 0.045):
            cost0 = C * abs(n - NOW)
            win = out = cut = 0
            for s in starts:
                path = n * (P[s + 1:s + H + 1] / P[s] - 1) - cost0
                up = np.nonzero(path - C * n >= GAP + BUF)[0]
                dn = np.nonzero(path <= -X)[0] if X else np.array([], int)
                tu = up[0] if len(up) else H + 1
                td = dn[0] if len(dn) else H + 1
                if tu < td:
                    win += 1
                elif td < tu:
                    cut += 1
                    # 1시간 봉 끝에서 정리 — 그 봉의 실제 값으로(갭 반영), 정리 비용 포함
                    if path[td] - C * n < -CUSH:
                        out += 1
                else:
                    e = path[-1]
                    win += e > GAP
                    out += e < -CUSH
            N = len(starts)
            res2[(n, X)] = (win / N, out / N)
            print(f"| {n:.0%} | {'없음' if X is None else f'{X*100:.1f}%p'} | {win/N:.1%} | {out/N:.1%} | {cut/N:.1%} |")
    ok = [k for k in res2 if res2[k][1] <= 0.03]
    top = max(res2[k][0] for k in ok)
    tie = [k for k in ok if top - res2[k][0] <= 0.01]
    pick = sorted(tie, key=lambda k: (k[0], -(k[1] or 1)))[0]
    print(f"\n- 16-12 판정(21등 밖 ≤ 3% 중 이김 최대, 1%p 안이면 작은 명목·큰 X): **명목 {pick[0]:.0%} · 안전장치 {'없음' if pick[1] is None else f'{pick[1]*100:.1f}%p'}** "
          f"(이김 {res2[pick][0]:.1%}, 21등 밖 {res2[pick][1]:.1%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
