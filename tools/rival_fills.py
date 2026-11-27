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
    raw = api.get("/api/recent-fills?limit=500", auth=False)
    feed = raw.get("fills", []) if isinstance(raw, dict) else raw
    print(f"- 피드 {len(feed)}건 · 키: {sorted(feed[0].keys()) if feed else '-'}")
    if feed:
        print(f"- 피드 기간: {min(str(f.get('ts') or f.get('time') or f.get('at')) for f in feed)} ~ {max(str(f.get('ts') or f.get('time') or f.get('at')) for f in feed)}")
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
