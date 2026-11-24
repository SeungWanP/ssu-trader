"""공개 순위표를 수익률 순으로 보여 준다 (읽기만, 2026-11-24). python tools/leaderboard_dump.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402


def main() -> int:
    rows = api.get("/api/leaderboard", auth=False)
    rows = rows if isinstance(rows, list) else rows.get("rows", [])
    print("| 순위 | 닉네임 | 수익률 | MDD |")
    for i, r in enumerate(rows, 1):
        print(f"| {r.get('rank', i)} | {r.get('nickname')} | {r.get('returnPct')} | {r.get('maxDrawdownPct')} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
