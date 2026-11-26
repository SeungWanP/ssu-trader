"""미국 추수감사절(11월 넷째 목요일) 휴장 때 코스피 — 그날(목)과 다음 날(금) 수익 (읽기만, 2026-11-26 주인 질문).
  python tools/thanksgiving_kospi.py
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import yfinance as yf


def thanksgiving(y: int) -> dt.date:
    d = dt.date(y, 11, 1)
    first_thu = d + dt.timedelta(days=(3 - d.weekday()) % 7)
    return first_thu + dt.timedelta(days=21)


def main() -> int:
    k = yf.download("^KS11", start="1997-01-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    r = k.pct_change().dropna()
    idx = {d.date(): v for d, v in r.items()}
    days = sorted(idx)
    allr = np.array(list(idx.values()))
    fri = [d.weekday() == 4 for d in days]
    rows = []
    for y in range(1997, 2026):
        t = thanksgiving(y)
        f = t + dt.timedelta(days=1)
        rows.append((y, idx.get(t), idx.get(f)))
    print("| 연도 | 추수감사절(목) 코스피 | 다음 날(금) 코스피 |")
    print("|---|---:|---:|")
    for y, a, b in rows:
        print(f"| {y} | {'' if a is None else f'{a*100:+.2f}%'} | {'' if b is None else f'{b*100:+.2f}%'} |")
    for name, j in (("추수감사절(목)", 1), ("다음 날(금)", 2)):
        v = np.array([x[j] for x in rows if x[j] is not None])
        rec = np.array([x[j] for x in rows if x[j] is not None and x[0] >= 2014])
        print(f"- {name}: {len(v)}번 · 평균 {v.mean()*100:+.2f}% · 중앙값 {np.median(v)*100:+.2f}% · 오른 비율 {np.mean(v>0):.0%} · "
              f"하루 변동 {v.std()*100:.2f}% · 최저 {v.min()*100:+.2f}% · 최고 {v.max()*100:+.2f}% · 2014~ 평균 {rec.mean()*100:+.2f}% ({len(rec)}번)")
    fr = np.array([v for d, v in idx.items() if d.weekday() == 4])
    print(f"- 비교: 모든 날 평균 {allr.mean()*100:+.3f}% · 오른 비율 {np.mean(allr>0):.0%} · 변동 {allr.std()*100:.2f}% / 모든 금요일 평균 {fr.mean()*100:+.3f}% · 오른 비율 {np.mean(fr>0):.0%}")
    v = np.array([x[2] for x in rows if x[2] is not None])
    t = v.mean() / (allr.std() / np.sqrt(len(v)))
    print(f"- 다음 날(금) 평균이 0 과 다른가: t ≈ {t:.2f} (|t|<2 면 우연과 구분 안 됨)")
    _ = fri
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
