"""순위표에서 특정 계좌 줄 전체 보기 (읽기만). python tools/rows_dump.py 해뇨띠 김장군 배스킨로빈슨"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402

raw = api.get("/api/leaderboard", auth=False)
rows = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("leaderboard") or [])
for n in sys.argv[1:] or ["해뇨띠"]:
    for r in rows:
        if r.get("nickname") == n:
            print(f"## {n}")
            print(json.dumps({k: v for k, v in r.items() if k != "teammates"}, ensure_ascii=False)[:1500])
