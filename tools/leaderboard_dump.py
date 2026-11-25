"""공개 순위표를 수익률 순으로 보여 준다 (읽기만, 2026-11-24). python tools/leaderboard_dump.py [닉네임 찾기]"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402  # isort: skip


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
    # 교수님 팀 '나를 이겨보거라 by 김교수' = 첫 화면 TEAMS 의 testcrew (팀원 김장군·test-crew) — 11/26 site_scan 으로 찾음
    wants = sys.argv[1:] or ["이겨보", "testcrew", "test-crew", "김장군"]
    for want in wants:
        hit = [r for r in rows if want in json.dumps(r, ensure_ascii=False)]
        print(f"'{want}' 찾기:", json.dumps(hit, ensure_ascii=False)[:600] if hit else "순위표에 없음")
    want = wants[0]
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k not in ("rows", "leaderboard") and want in json.dumps(v, ensure_ascii=False):
                print(f"다른 칸 '{k}' 에 있음:", json.dumps(v, ensure_ascii=False)[:600])
    return 0


if __name__ == "__main__":
    sys.exit(main())
