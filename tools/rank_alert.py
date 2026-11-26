"""순위·수익률 알림 (읽기만, 11/26 주인 요청).
  GitHub 실행이 돌 때마다(모드와 상관없이) 공개 순위표를 읽고, 상태가 바뀔 때만 텔레그램을 보낸다 (같은 알림 반복 없음).
  알림: ① 우리 수익률이 기준(RANK_ALERT_PCT, 기본 −5.0%) 아래로 떨어짐 / 다시 위로 올라옴
        ② 교수님(순위표 id testcrew, 닉네임 김장군)보다 아래로 내려감 / 다시 앞섬
        ③ 20등 밖으로 밀림 / 다시 20등 안
  상태는 state/rank_alert.json. 주문은 하지 않는다.
  python tools/rank_alert.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = dt.timezone(dt.timedelta(hours=9))
STATE = ROOT / "state" / "rank_alert.json"
RIVAL = "testcrew"
END = "2026-12-01"          # 대회 마감(11/30 24:00) 뒤에는 보내지 않음


def status(rows: list, nick: str, thr: float, rival: str = RIVAL, top: int = 20) -> dict | None:
    srt = sorted(rows, key=lambda r: -float(r.get("equityKrw") or 0))
    us = next((r for r in srt if r.get("nickname") == nick), None)
    if not us:
        return None
    rank = srt.index(us) + 1
    rv = next((r for r in srt if r.get("id") == rival), None)
    ret = float(us["returnPct"])
    out = {"ret": round(ret, 2), "rank": rank, "n": len(srt), "below": ret <= thr, "out20": rank > top, "thr": thr}
    if rv:
        out.update(rival_ret=round(float(rv["returnPct"]), 2), rival_rank=srt.index(rv) + 1,
                   behind=float(us["equityKrw"]) < float(rv["equityKrw"]), gap=round(ret - float(rv["returnPct"]), 2))
    if len(srt) > top:
        out["ret21"] = round(float(srt[top]["returnPct"]), 2)
    return out


def changes(prev: dict, cur: dict) -> list[str]:
    msg = []
    if cur["below"] != prev.get("below", False):
        msg.append(f"🔻 수익률 {cur['ret']:+.2f}% — 기준 {cur['thr']:+.1f}% 아래로 떨어짐" if cur["below"]
                   else f"🔼 수익률 {cur['ret']:+.2f}% — 기준 {cur['thr']:+.1f}% 위로 회복")
    if "behind" in cur and cur["behind"] != prev.get("behind", False):
        msg.append(f"⚠️ 교수님보다 아래로 내려감 (차이 {cur['gap']:+.2f}%p)" if cur["behind"]
                   else f"✅ 교수님 다시 앞섬 (차이 {cur['gap']:+.2f}%p)")
    if cur["out20"] != prev.get("out20", False):
        msg.append(f"🚨 20등 밖으로 밀림 ({cur['rank']}등)" if cur["out20"] else f"✅ 다시 20등 안 ({cur['rank']}등)")
    return msg


def text(cur: dict, msg: list[str], now: dt.datetime) -> str:
    line = f"{now:%m/%d %H:%M} 우리 {cur['rank']}/{cur['n']}등 {cur['ret']:+.2f}%"
    if "rival_ret" in cur:
        line += f" · 교수님 {cur['rival_rank']}등 {cur['rival_ret']:+.2f}% (차이 {cur['gap']:+.2f}%p)"
    if "ret21" in cur:
        line += f" · 21등 {cur['ret21']:+.2f}%"
    return "📊 순위 알림\n" + "\n".join(msg) + "\n" + line + "\n(비트코인 정리는 대화에서 '비트코인 팔아')"


def main() -> int:
    now = dt.datetime.now(KST)
    if now.date().isoformat() >= END:
        return 0
    sys.path.insert(0, str(ROOT / "tools"))
    import ssu_api as api
    thr = float(os.environ.get("RANK_ALERT_PCT", "-5.0"))
    nick = json.loads((ROOT / "risk.json").read_text(encoding="utf-8"))["nickname"]
    try:
        raw = api.get("/api/leaderboard", auth=False)
    except Exception as e:  # noqa: BLE001
        print(f"- 순위 알림: 순위표 조회 실패 ({type(e).__name__}) — 다음 실행에 다시")
        return 0
    rows = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("leaderboard") or [])
    cur = status(rows, nick, thr)
    if not cur:
        print("- 순위 알림: 순위표에서 우리를 못 찾음")
        return 0
    try:
        prev = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    msg = changes(prev, cur)
    if "--test" in sys.argv:                       # 시험: 상태와 상관없이 지금 상황을 한 번 보냄 (상태는 안 바꿈)
        import telegram_bot
        sent = telegram_bot.send(text(cur, ["🧪 시험 메시지 — 순위 알림이 켜졌습니다 (−5%·교수님·20등이 바뀔 때만 다시 옵니다)"], now))
        print(f"- 순위 알림 시험 메시지 {'보냄' if sent else '실패'}")
        return 0
    print(f"- 순위 알림: {cur['rank']}등 {cur['ret']:+.2f}% · 교수님 차이 {cur.get('gap')}%p · 바뀐 것 {len(msg)}개")
    if msg:
        try:
            import telegram_bot
            telegram_bot.send(text(cur, msg, now))
        except Exception as e:  # noqa: BLE001
            print(f"  (텔레그램 실패: {type(e).__name__}) — 상태를 저장하지 않고 다음에 다시")
            return 0
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps({**cur, "at": now.isoformat(timespec="seconds")}, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
