"""비트코인 vs 나스닥100 상관 (읽기만, 2026-11-24). 같은 날(미국 거래일 기준) 일간 수익률 상관, 연도별, 조건부 평균, 다음 날 선행.
  python tools/btc_ndx_corr.py
"""
from __future__ import annotations

import sys

import numpy as np


def main() -> int:
    import yfinance as yf
    df = yf.download(["BTC-USD", "^NDX"], start="2015-01-01", auto_adjust=True, progress=False)["Close"].dropna()
    r = np.log(df).diff().dropna()                      # 나스닥 거래일만 (주말 BTC 변화는 월요일에 합쳐짐)
    b, n = r["BTC-USD"].values, r["^NDX"].values
    print(f"기간 {r.index[0].date()}~{r.index[-1].date()} · {len(r)}일\n")
    print("최근 3거래일 나스닥100 / BTC 일간: " + " · ".join(f"{d.date()} {n_*100:+.2f}% / {b_*100:+.2f}%" for d, n_, b_ in zip(r.index[-3:], r["^NDX"].values[-3:], r["BTC-USD"].values[-3:])))
    print("| 연도 | 같은 날 상관 | 나스닥 1% 오를 때 BTC 평균 반응(베타) |")
    print("|---:|---:|---:|")
    for y in sorted(set(r.index.year)):
        m = r.index.year == y
        c = np.corrcoef(b[m], n[m])[0, 1]
        beta = np.cov(b[m], n[m])[0, 1] / np.var(n[m])
        print(f"| {y} | {c:+.2f} | {beta:+.2f} |")
    m = r.index >= "2025-11-24"
    print(f"\n최근 1년 상관 {np.corrcoef(b[m], n[m])[0,1]:+.2f} · 최근 3개월 {np.corrcoef(b[r.index >= '2026-08-24'], n[r.index >= '2026-08-24'])[0,1]:+.2f}")
    print("\n## 나스닥 하루 움직임별 같은 날 BTC (2020~)")
    m20 = r.index >= "2020-01-01"
    for lo, hi, lab in ((-9, -0.02, "나스닥 −2% 이하"), (-0.02, -0.005, "−2~−0.5%"), (-0.005, 0.005, "±0.5%"), (0.005, 0.02, "+0.5~+2%"), (0.02, 9, "+2% 이상")):
        k = m20 & (n > lo) & (n <= hi)
        print(f"- {lab}: {k.sum()}일 · BTC 평균 {np.mean(b[k])*100:+.2f}% · 같이 오른 비율 {np.mean(b[k] > 0):.0%}")
    lead = np.corrcoef(n[:-1][m20[1:]], b[1:][m20[1:]])[0, 1]
    print(f"\n## 선행: 오늘 나스닥 → 다음 거래일 BTC 상관 (2020~) {lead:+.3f}")

    print("\n## 나스닥 급등 다음 날 (2020~, 되돌림 확인)")
    for th in (0.015, 0.02, 0.03):
        k = np.where(m20[:-1] & (n[:-1] >= th))[0]
        print(f"- 나스닥 +{th*100:.1f}% 이상 다음 거래일: {len(k)}번 · 나스닥 평균 {np.mean(n[k+1])*100:+.2f}%(내린 비율 {np.mean(n[k+1] < 0):.0%}) · BTC 평균 {np.mean(b[k+1])*100:+.2f}%(내린 비율 {np.mean(b[k+1] < 0):.0%})")
    print(f"- 비교: 아무 날 다음 거래일 나스닥 평균 {np.mean(n[1:][m20[1:]])*100:+.2f}% · BTC {np.mean(b[1:][m20[1:]])*100:+.2f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
