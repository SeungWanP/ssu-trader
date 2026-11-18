"""
코스피 모멘텀 스크리너.

  python tools/screen_kospi.py            # 상위 10종목
  python tools/screen_kospi.py --top 12

결과: 표 출력 + state/screen_latest.json (rebalance 계획이 읽음)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

from momentum import ROOT, kospi_universe, load_closes, rank_on, scores


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=10)
    a = ap.parse_args()

    uni = kospi_universe()
    print(f"대상 {len(uni)}종목 시세 불러오는 중…")
    closes = load_closes(list(uni))
    sc = scores(closes)
    last = closes.index[-1]
    t = rank_on(sc, last)
    t["name"] = [uni.get(c, c) for c in t.index]
    t["below_ma20"] = t["close"] < t["ma20"]
    passed = t[t["ok"]]
    picks = passed.head(a.top)

    print(f"\n기준일 {last.date()} · 필터 통과 {len(passed)}/{len(t)}종목 · 상위 {len(picks)}")
    print(f"{'순위':>3} {'코드':<7} {'이름':<14} {'점수':>6} {'63일':>7} {'126일':>7} {'변동성':>6} {'종가':>11}")
    for i, (c, r) in enumerate(picks.iterrows(), 1):
        print(f"{i:>3} {c:<7} {r['name'][:12]:<14} {r['score']:>6.2f} {r['r63']*100:>6.1f}% "
              f"{r['r126']*100:>6.1f}% {r['vol']*100:>5.0f}% {r['close']:>11,.0f}")

    out = {
        "asof": str(last.date()),
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "picks": [{"symbol": c, "name": r["name"], "score": round(float(r["score"]), 3),
                   "close": float(r["close"]), "rank": i} for i, (c, r) in enumerate(picks.iterrows(), 1)],
        # 리밸런싱 때 '버퍼'로 쓰는 순위표: 기존 보유가 상위 2N 안이면 유지
        "ranked_ok": [c for c in passed.index],
        "below_ma20": [c for c in t.index[t["below_ma20"]]],
        "last_close": {c: float(v) for c, v in closes.iloc[-1].dropna().items()},
        "names": uni,
    }
    p = ROOT / "state" / "screen_latest.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"\n→ {p.relative_to(ROOT)} 저장")


if __name__ == "__main__":
    main()
