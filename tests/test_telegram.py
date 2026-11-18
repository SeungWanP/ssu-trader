"""텔레그램 봇 시험 — 가짜 텔레그램 서버로 주인 등록·명령·남의 명령 무시를 확인한다.  python tests/test_telegram.py"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
d = Path(tempfile.mkdtemp())
shutil.copytree(SRC, d / "p", ignore=shutil.ignore_patterns("journal", "state", "report", "__pycache__", "bot", "data"))
sys.path.insert(0, str(d / "p" / "tools"))
os.environ.pop("TELEGRAM_CHAT_ID", None)
os.environ["TELEGRAM_BOT_TOKEN"] = "test"
os.environ["TELEGRAM_SIMULATE"] = "1"
import telegram_bot as tg  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    if not cond:
        print("✗", name)


updates = []
tg._api = lambda method, params: {"result": [u for u in updates if u["update_id"] >= int(params.get("offset", 0))]}


def msg(uid, chat, text):
    updates.append({"update_id": uid, "message": {"chat": {"id": chat}, "text": text}})


msg(1, 111, "/status")            # 주인 등록 전 명령 → 무시
msg(2, 111, "/start")             # 주인 등록
msg(3, 999, "/halt")              # 남이 멈춤 → 무시
tg.poll()
check("처음 /start 보낸 사람이 주인", tg.owner_id() == "111")
check("남의 /halt 는 무시", not tg.HALT.exists())
msg(4, 111, "멈춤")
tg.poll()
check("주인 '멈춤' → HALT", tg.HALT.exists())
msg(5, 111, "/resume")
tg.poll()
check("주인 /resume → HALT 해제", not tg.HALT.exists())
out = tg.SIM.read_text(encoding="utf-8")
check("남에게는 답장 안 함", "[999]" not in out)
check("같은 메시지를 두 번 처리하지 않음", out.count("비상정지했습니다") == 1)
msg(6, 111, "/strategy")
tg.poll()
check("전략 요청에 답함", "판단이 없습니다" in tg.SIM.read_text(encoding="utf-8"))
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
