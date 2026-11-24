"""막바지 선물 승인 시험 — 승인 전엔 선물 주문이 안 나가고, 승인·거절·청산이 규칙대로인지.  python tests/test_endgame_approval.py"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / "tools"))
os.environ["TELEGRAM_SIMULATE"] = "1"
os.environ.pop("TELEGRAM_CHAT_ID", None)
import endgame_approval as ea  # noqa: E402
import telegram_bot as tb  # noqa: E402
from plan_orders import endgame_gate  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    if not cond:
        print("✗", name)


root = Path(tempfile.mkdtemp())
(root / "config").mkdir()
shutil.copy(SRC / "config" / "strategy.json", root / "config" / "strategy.json")
start = json.loads((root / "config" / "strategy.json").read_text(encoding="utf-8"))["sleeves"]["endgame"]["start"]

# 1. 저장 파일
check("처음엔 대기", ea.status(root) == "pending")
ea.set_status("approved", "test", root)
check("승인 저장", ea.status(root) == "approved")
check("다른 시작일이면 예전 승인 무시", ea.status(root, "2027-01-01") == "pending")
(root / "state" / "endgame_approval.json").write_text("{깨진 파일", encoding="utf-8")
check("파일이 깨지면 대기(= 주문 안 함)", ea.status(root) == "pending")

# 2. 주문 직전 관문
EG = {"active": True, "start": start, "end": "2026-11-30", "weight": 0.2, "leverage": 3, "side": "short", "symbol": "BTCUSDT.P"}
e, why = endgame_gate(EG, 0.0, "pending")
check("대기: 선물 계획 없음", e is None and "승인 대기" in why)
e, why = endgame_gate(EG, 0.0, "denied")
check("거절: 선물 계획 없음", e is None and "거절" in why)
e, why = endgame_gate(EG, 0.0, "approved")
check("승인: 그대로 진행", e is EG and why is None)
e, why = endgame_gate(EG, -0.5, "denied")
check("거절 + 포지션 있음: 청산만", e and e["active"] is False and e["weight"] == 0 and "청산" in why)
e, why = endgame_gate({**EG, "active": False}, -0.5, "pending")
check("기간 밖은 승인과 상관없이 청산 규칙 그대로", e and e["active"] is False and why is None)

# 3. 텔레그램 명령 (주인 대화방)
tb.ROOT, tb.STATE = root, root / "state"
tb.REQ, tb.HALT, tb.SIM = root / "state" / "endgame_request.json", root / "state" / "HALT", root / "state" / "outbox.txt"
r = tb.handle("/approve")
check("/approve → 승인", ea.status(root) == "approved" and "승인" in r)
r = tb.handle("거절")
check("'거절' → 거절", ea.status(root) == "denied" and "청산" in r)
check("도움말에 승인 명령", "/approve" in tb.handle("/help"))
rows = [json.loads(x) for x in (root / "journal" / "strategy_changes.jsonl").read_text(encoding="utf-8").splitlines()]
check("승인·거절이 장부에 남음", [r["changed"][0][:9] for r in rows] == ["막바지 선물 승인", "막바지 선물 거절"] and all(r["by"] == "owner" for r in rows))
check("날짜별 판단 기록에도 남음", "주인 결정" in "".join(x.read_text(encoding="utf-8") for x in (root / "journal").glob("*.md")))

# 4. 승인 요청 알림: 시작 5일 전부터, 대기일 때만, 하루 한 번
ea.set_status("pending", "test", root)
(root / "state" / "strategy_state.json").write_text(json.dumps({"endgame": {"close": 74657, "ma": 81382}}), encoding="utf-8")
d0 = dt.date.fromisoformat(start)
check("6일 전엔 안 보냄", not tb.maybe_request_endgame(d0 - dt.timedelta(days=6)))
check("5일 전 보냄", tb.maybe_request_endgame(d0 - dt.timedelta(days=5)))
txt = tb.SIM.read_text(encoding="utf-8")
check("요청 문구: 방향·비중·위험·명령 (11/16 규칙: 급락→롱, 100일선)", "롱" in txt and "숏" in txt and "20%" in txt and "−10%" in txt and "강제청산" in txt and "/approve" in txt and "/deny" in txt)
check("같은 날 두 번 안 보냄", not tb.maybe_request_endgame(d0 - dt.timedelta(days=5)))
check("다음 날 다시 보냄", tb.maybe_request_endgame(d0 - dt.timedelta(days=4)))
ea.set_status("approved", "test", root)
check("승인 뒤엔 안 보냄", not tb.maybe_request_endgame(d0 - dt.timedelta(days=3)))
ea.set_status("denied", "test", root)
check("거절 뒤엔 안 보냄", not tb.maybe_request_endgame(d0))
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
