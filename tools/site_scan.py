"""대회 사이트에서 교수님 계정·API 경로 찾기 (읽기만, 2026-11-26). python tools/site_scan.py"""
from __future__ import annotations

import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402


def get(path: str) -> str:
    req = urllib.request.Request(api.BASE.rstrip("/") + path, headers={"User-Agent": "ssu-trader/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def main() -> int:
    seen = set()
    for path in ("/", "/leaderboard", "/rank", "/guide.html", "/brief"):
        try:
            t = get(path)
        except Exception as e:  # noqa: BLE001
            print(f"{path}: {e}")
            continue
        print(f"## {path} ({len(t)} 글자)")
        for m in re.finditer(r".{0,80}(교수|이겨보|baseline|instructor|professor).{0,80}", t, re.I):
            print("  ·", m.group(0).replace("\n", " ")[:200])
        for m in re.findall(r"""["'](/api/[A-Za-z0-9_/\-?=&.]+)""", t):
            if m not in seen:
                seen.add(m)
                print("  api:", m)
        for m in re.findall(r"""src=["']([^"']+\.js)""", t):
            if m not in seen:
                seen.add(m)
                try:
                    js = get(m if m.startswith("/") else "/" + m)
                    for a in set(re.findall(r"""["'`](/api/[A-Za-z0-9_/\-]+)""", js)):
                        print("  js api:", a)
                    for mm in re.finditer(r".{0,60}(교수|이겨보|baseline|instructor|professor).{0,60}", js, re.I):
                        print("  js ·", mm.group(0)[:160])
                except Exception as e:  # noqa: BLE001
                    print("  js", m, e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
