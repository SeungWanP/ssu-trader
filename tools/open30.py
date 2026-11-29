"""사전 등록 16-23: 미국 개장 30분 비트코인·나스닥 동시 움직임으로 숏 크기별 결과 (읽기만). python tools/open30.py"""
from __future__ import annotations

import numpy as np
import pandas as pd
import yfinance as yf

OUR, HUN, PROF, HB, PB, CC = -10.34, -9.36, -3.95, 2.9, 0.73, 0.0013
N0 = 1.85
import os  # noqa: E402
PRE = int(os.environ.get("PRE_MIN", "0"))            # 16-23b: 개장 몇 분 전부터 들고 갈지


def main() -> int:
    b = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    n = yf.download("^NDX", period="60d", interval="5m", auto_adjust=False, progress=False)
    bc, bh = b["Close"].squeeze().dropna(), b["High"].squeeze()
    nc = n["Close"].squeeze().dropna()
    ny = nc.index.tz_convert("America/New_York")
    rows = []
    for day in sorted(set(ny.date)):
        ix = nc.index[(ny.date == day)]
        if len(ix) < 7:
            continue
        t0 = ix[0] - pd.Timedelta(minutes=5)                   # 9:30 직전(첫 봉 시작) 근사: 첫 봉 시가 대신 전 거래일 종가는 갭 포함이라 제외
        o = n["Open"].squeeze().reindex([ix[0]]).iloc[0]
        nd = float(nc.reindex([ix[5]]).iloc[0]) / float(o) - 1  # 9:30 시가 → 10:00
        bs = bc[(bc.index >= ix[0]) & (bc.index <= ix[5] + pd.Timedelta(minutes=5))]
        if len(bs) < 5:
            continue
        t_in = ix[0] - pd.Timedelta(minutes=PRE)
        b0 = float(bc[bc.index <= t_in].iloc[-1]) if (bc.index <= t_in).any() else float(bs.iloc[0])
        br = float(bs.iloc[-1]) / b0 - 1
        bmax = float(bh.reindex(bs.index).max()) / b0 - 1
        rows.append((day, nd, br, bmax))
        _ = t0
    df = pd.DataFrame(rows, columns=["d", "nd", "br", "bmax"])
    print(f"# 사전 등록 16-23{'b' if PRE else ''} — 개장 {PRE}분 전부터 · 미국 개장 30분 {len(df)}일 ({df.d.min()}~{df.d.max()})\n")
    print(f"- 30분 변동: 나스닥100 {df.nd.std()*100:.2f}% · 비트코인 {df.br.std()*100:.2f}% · 상관 {np.corrcoef(df.nd, df.br)[0,1]:.2f}\n")
    print("| 숏 명목 | 20등 되찾기 | 교수님 이기기 | 우리 30분 뒤 중앙값 | 최악 |")
    print("|---:|---:|---:|---:|---:|")
    res = {}
    for N in (N0, 3.0, 4.0, 5.0, 6.0):
        cost = (N - N0) * CC * 100
        our = OUR - cost - N * 100 * df.br.values
        hun = HUN + HB * 100 * df.br.values
        prof = PROF + PB * 46 * df.nd.values * 100 / 46     # 교수님 계좌 = 0.73 × 나스닥 (%p)
        top = our > hun
        beat = our > prof
        res[N] = top.mean()
        print(f"| {N:.0%} | {top.mean():.0%} | {beat.mean():.0%} | {np.median(our):+.2f}% | {our.min():+.2f}% |")
    best = max(res.values())
    pick = min(N for N in res if best - res[N] <= 0.01)
    print(f"\n- 판정: **숏 명목 {pick:.0%}** (20등 되찾기 {res[pick]:.0%})")
    print("- 한계: 60일 약 40일 표본, 개장 직전까지 20시간 동안 순위가 바뀔 수 있음(그때 숫자로 다시), 강제청산·펀딩 무시.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
