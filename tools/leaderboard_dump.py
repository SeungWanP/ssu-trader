"""공개 순위표를 수익률 순으로 보여 준다 (읽기만, 2026-11-24). python tools/leaderboard_dump.py [닉네임 찾기]"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402


def main() -> int:
    raw = api.get("/api/leaderboard", auth=False)
    rows = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("leaderboard") or [])
    if isinstance(raw, dict):
        print("최상위 키:", list(raw.keys()))
    print("| 순위 | 닉네임 | 수익률 | MDD |")
    for i, r in enumerate(rows, 1):
        print(f"| {r.get('rank', i)} | {r.get('nickname')} | {r.get('returnPct')} | {r.get('maxDrawdownPct')} |")
    if rows:
        print("한 줄 키:", list(rows[0].keys()))
    want = sys.argv[1] if len(sys.argv) > 1 else "나를이겨보아라"
    hit = [r for r in rows if want in json.dumps(r, ensure_ascii=False)]
    print(f"'{want}' 찾기:", json.dumps(hit, ensure_ascii=False)[:600] if hit else "순위표에 없음")
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k not in ("rows", "leaderboard") and want in json.dumps(v, ensure_ascii=False):
                print(f"다른 칸 '{k}' 에 있음:", json.dumps(v, ensure_ascii=False)[:600])
    return 0


if __name__ == "__main__":
    sys.exit(main())
