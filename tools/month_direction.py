"""최근 한 달 코스피·나스닥100·비트코인 방향성 (읽기만, 2026-11-26 주인 질문).
  한국 날 t 의 코스피는 미국 날 t-1 밤 장 뒤에 열린다 → '나스닥(전날 밤) → 코스피(오늘)' 를 따로 본다.
  python tools/month_direction.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import yfinance as yf


def main() -> int:
    d = yf.download(["^KS11", "^NDX", "BTC-USD"], period="75d", auto_adjust=False, progress=False)["Close"]
    start = (pd.Timestamp.today() - pd.Timedelta(days=31)).normalize()
    out = {}
    for c, n in (("^KS11", "코스피"), ("^NDX", "나스닥100"), ("BTC-USD", "비트코인")):
        x = d[c].dropna()
        m = x[x.index >= start]
        r = m.pct_change().dropna()
        up = (r > 0).mean()
        ma20 = x.rolling(20).mean().iloc[-1]
        out[n] = r
        print(f"- {n}: {m.index[0].date()}→{m.index[-1].date()} {(m.iloc[-1]/m.iloc[0]-1)*100:+.1f}% · 오른 날 {up:.0%} ({len(r)}일) · 하루 변동 {r.std()*100:.2f}% · "
              f"최대 하락 {(m/m.cummax()-1).min()*100:.1f}% · 마지막 {x.iloc[-1]:,.0f} / 20일선 {ma20:,.0f} ({'위' if x.iloc[-1] > ma20 else '아래'}) · 최근 5일 {(x.iloc[-1]/x.iloc[-6]-1)*100:+.1f}%")
    k = d["^KS11"].dropna().pct_change()
    n = d["^NDX"].dropna().pct_change()
    b = d["BTC-USD"].dropna().pct_change()
    kd = k[k.index >= start].dropna()
    # 같은 날짜(달력) 기준 상관
    j = pd.concat([kd.rename("k"), n.rename("n"), b.rename("b")], axis=1).dropna()
    print(f"\n- 같은 날짜 상관 ({len(j)}일): 코스피–나스닥 {j.k.corr(j.n):.2f} · 코스피–비트코인 {j.k.corr(j.b):.2f} · 나스닥–비트코인 {j.n.corr(j.b):.2f}")
    # 전날 밤 나스닥 → 오늘 코스피
    nprev = n.shift(1)
    bprev = b.shift(1)
    j2 = pd.concat([kd.rename("k"), nprev.rename("np"), bprev.rename("bp")], axis=1).dropna()
    print(f"- 전날 나스닥 → 오늘 코스피 상관 {j2.k.corr(j2.np):.2f} · 전날 비트코인 → 오늘 코스피 {j2.k.corr(j2.bp):.2f} ({len(j2)}일)")
    same = np.mean(np.sign(j2.k) == np.sign(j2.np))
    print(f"- 전날 나스닥과 오늘 코스피 방향이 같았던 날 {same:.0%}")
    print("\n| 날짜 | 코스피 | 전날 나스닥 | 비트코인 |")
    print("|---|---:|---:|---:|")
    for t, row in j2.tail(12).iterrows():
        bb = b.get(t, np.nan)
        print(f"| {t.date()} | {row.k*100:+.2f}% | {row.np*100:+.2f}% | {bb*100:+.2f}% |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
