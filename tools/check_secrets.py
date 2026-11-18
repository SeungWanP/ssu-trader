"""
저장소에 토큰이 남아 있는지 검사한다. (브리프: 토큰이 커밋에 남아 있으면 그 자체로 감점)

  python tools/check_secrets.py            # 작업 폴더 전체
  python tools/check_secrets.py --staged   # git 에 올리려는 파일만 (커밋 전 훅으로 쓰기 좋다)

git 커밋 전에 자동으로 돌리려면:
  echo 'python tools/check_secrets.py --staged' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", "state"}
SKIP_FILES = {".env"}  # .env 는 .gitignore 로 제외되어야 하는 곳 — 아래에서 따로 확인
PATTERNS = [
    (re.compile(r"Bearer\s+(?!\$\{|<|여기|YOUR|\.\.\.)[A-Za-z0-9_\-]{16,}"), "Authorization 헤더에 토큰이 그대로 있음"),
    (re.compile(r"SSU_TOKEN\s*=\s*(?!여기에|\$|\"?\s*$)[\"']?[A-Za-z0-9_\-]{16,}"), "SSU_TOKEN 에 실제 값이 들어 있음"),
]


def files(staged: bool) -> list[Path]:
    if staged:
        out = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
                             cwd=ROOT, capture_output=True, text=True).stdout.split()
        return [ROOT / f for f in out]
    res = []
    for d, dirs, fs in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        res += [Path(d) / f for f in fs if f not in SKIP_FILES]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    a = ap.parse_args()
    bad = []
    for f in files(a.staged):
        if f.name == ".env" and a.staged:
            bad.append((f, 0, ".env 파일 자체를 커밋하려 함"))
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for pat, why in PATTERNS:
                if pat.search(line):
                    bad.append((f, n, why))
    gi = (ROOT / ".gitignore").read_text() if (ROOT / ".gitignore").exists() else ""
    if ".env" not in gi.split():
        bad.append((ROOT / ".gitignore", 0, ".env 가 .gitignore 에 없음"))
    if bad:
        for f, n, why in bad:
            print(f"✗ {f.relative_to(ROOT)}:{n}  {why}")
        print("\n토큰을 지우고 환경변수(.env)로 옮기세요. 이미 커밋했다면 조교에게 재발급을 요청하세요.")
        sys.exit(1)
    print("✓ 토큰 흔적 없음")


if __name__ == "__main__":
    main()
