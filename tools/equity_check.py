"""총자산에 선물 미실현 손익이 들어가는지 확인 (읽기만, 2026-11-17).
  /api/me · /api/futures · /api/leaderboard 를 한 번씩 읽어 나란히 보여 준다. 토큰·개인정보는 출력하지 않는다.
  python tools/equity_check.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ssu_api as api  # noqa: E402


def keys(d, depth=0, pre=""):
    out = []
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append(f"{pre}{k} = {v:,.4f}")
            elif isinstance(v, (dict, list)) and depth < 3:
                out += keys(v, depth + 1, pre + k + ".")
    elif isinstance(d, list):
        for i, v in enumerate(d[:3]):
            out += keys(v, depth + 1, pre + f"[{i}].")
    return out


def main() -> int:
    me = api.get("/api/me")
    time.sleep(3)
    fu = api.get("/api/futures")
    time.sleep(3)
    nick = json.loads((ROOT / "risk.json").read_text(encoding="utf-8")).get("nickname")
    row = next((r for r in api.get("/api/leaderboard", auth=False) if nick and nick in (r.get("nickname"), r.get("id"))), {})
    print("## /api/me (숫자 필드)")
    print("\n".join(x for x in keys(me) if "holdings" not in x)[:4000])
    print("\n## /api/futures (숫자 필드)")
    print("\n".join(keys(fu))[:4000])
    print("\n## 리더보드 내 줄 (숫자 필드)")
    print("\n".join(keys(row)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
