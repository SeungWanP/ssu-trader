"""교수님(순위표 id testcrew, 김장군) 체결 기록 — 서버 공개 체결 피드(/api/recent-fills)에서 (읽기만, 2026-11-27 주인 질문).
  python tools/rival_fills.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ssu_api as api  # noqa: E402


def main() -> int:
    feed = []
    for lim in (5000, 2000, 1000, 500):              # 피드가 허용하는 가장 긴 기록
        try:
            raw = api.get(f"/api/recent-fills?limit={lim}", auth=False)
            feed = raw.get("fills", []) if isinstance(raw, dict) else raw
            print(f"- limit={lim}: {len(feed)}건")
            break
        except Exception as e:  # noqa: BLE001
            print(f"- limit={lim}: {type(e).__name__}")
    try:
        ss = api.get("/api/symbol-stats", auth=False)
        txt = json.dumps(ss, ensure_ascii=False)
        print(f"- symbol-stats: {txt[:600]}")
    except Exception as e:  # noqa: BLE001
        print(f"- symbol-stats: {type(e).__name__}")
    print(f"- 피드 {len(feed)}건 · 키: {sorted(feed[0].keys()) if feed else '-'}")
    if feed:
        import datetime as dt
        k = lambda v: dt.datetime.fromtimestamp(v / 1000, dt.timezone(dt.timedelta(hours=9))).strftime("%m/%d %H:%M")  # noqa: E731
        print(f"- 피드 기간: {k(min(f['ts'] for f in feed))} ~ {k(max(f['ts'] for f in feed))} (KST)")
        print(f"- 예시: {json.dumps(feed[0], ensure_ascii=False)[:300]}")
    want = ("testcrew", "김장군", "test-crew")
    hit = [f for f in feed if any(w in json.dumps(f, ensure_ascii=False) for w in want)]
    print(f"- 교수님 체결 {len(hit)}건")
    agg = defaultdict(lambda: [0.0, 0.0, 0])
    for f in hit:
        print("  " + json.dumps(f, ensure_ascii=False)[:300])
        k = (f.get("symbol"), f.get("side"))
        agg[k][0] += float(f.get("qty") or 0)
        agg[k][2] += 1
    if agg:
        print("\n| 종목 | 방향 | 건수 | 수량 |")
        print("|---|---|---:|---:|")
        for (s, sd), (q, _, n) in sorted(agg.items()):
            print(f"| {s} | {sd} | {n} | {q:g} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
