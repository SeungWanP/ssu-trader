"""
막바지 선물 승인 — 주인이 승인해야만 막바지 레버리지(sleeves.endgame)를 시작한다 (주인 요청 2026-11-10).

  상태: pending(기본, 대기) / approved(승인) / denied(거절)
  저장: state/endgame_approval.json  {"start": "2026-11-23", "status": "approved", "ts": "...", "via": "telegram"}
        start 가 설정(config/strategy.json endgame.start)과 다르면 예전 승인으로 보고 무시한다 (pending).

  대기:  기간이 와도 선물 주문을 하지 않는다. 다른 몫은 ×0.8 로 줄여 증거금 몫(20%)을 현금으로 남겨 둔다.
  승인:  규칙대로 들어간다 (config endgame: 급락 국면이면 롱, 아니면 ma일선 위 롱·아래 숏, 바뀌면 뒤집음 — 방향 변경은 다시 묻지 않는다).
  거절:  들어가지 않는다. 이미 들어가 있으면 다음 실행에 청산한다. 다른 몫은 원래 비중(×1.0)으로 돌아간다.

  승인·거절은 주인만 한다: 텔레그램 /approve · /deny (주인 대화방만), 또는 PC 에서
    python tools/endgame_approval.py approve | deny | status
  Claude 와 자동 실행기는 이 파일을 승인으로 바꾸지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = dt.timezone(dt.timedelta(hours=9))
STATUSES = ("pending", "approved", "denied")


def _path(root: Path) -> Path:
    return root / "state" / "endgame_approval.json"


def _cfg_start(root: Path) -> str | None:
    try:
        return json.loads((root / "config" / "strategy.json").read_text(encoding="utf-8"))["sleeves"]["endgame"]["start"]
    except Exception:  # noqa: BLE001
        return None


def load(root: Path = ROOT, start: str | None = None) -> dict:
    start = start or _cfg_start(root)
    p = _path(root)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        d = {}
    if d.get("start") != start or d.get("status") not in STATUSES:
        return {"start": start, "status": "pending"}
    return d


def status(root: Path = ROOT, start: str | None = None) -> str:
    return load(root, start)["status"]


def set_status(new: str, via: str, root: Path = ROOT, start: str | None = None) -> dict:
    assert new in STATUSES
    d = {"start": start or _cfg_start(root), "status": new, "ts": dt.datetime.now(KST).isoformat(timespec="seconds"), "via": via}
    p = _path(root)
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


KO = {"pending": "승인 대기", "approved": "승인됨", "denied": "거절됨"}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "approve":
        print(set_status("approved", "pc"))
    elif cmd == "deny":
        print(set_status("denied", "pc"))
    elif cmd == "status":
        print(load())
    else:
        sys.exit(__doc__)
