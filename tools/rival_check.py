"""교수님보다 앞서면 막바지 선물을 정리한다 (11/26 주인 결정 근거 사전 등록 16-4 · report/backtest_lockin2.md: 앞서는 순간 선물 명목 0% — 교수님 위 확률 43.7% → 54.5%, 21등 아래 34.7% → 27.7%).

  python tools/rival_check.py        공개 순위표를 읽어 앞섰으면 state/lockin.json 을 만들고 0 으로 끝남 (이미 있으면 0).
                                      아직 뒤면 1 로 끝남. 그 뒤 workflow 가 execute_plan --futures-only 로 선물을 청산한다.
설정 (주인만): config/strategy.json → sleeves.endgame.lockin = {"rival_id": "testcrew", "buffer_pct": 0}
  rival_id = 순위표 id (교수님 팀 "나를 이겨보거라 by 김교수" = testcrew, 닉네임 김장군 — 11/26 site_scan 으로 찾음)
  buffer_pct = 몇 %p 앞서야 정리할지 (사전 등록 16-4 판정: 0).
한 번 정리하면 다시 들어가지 않는다 (줄인 뒤 다시 늘리지 않음 — 사전 등록 그대로). 되돌리려면 주인이 state/lockin.json 을 지운다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = dt.timezone(dt.timedelta(hours=9))
LOCK = "lockin.json"


def locked(root: Path = ROOT) -> dict | None:
    """정리 표시가 있으면 그 내용, 없으면 None."""
    p = root / "state" / LOCK
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def compare(rows: list, our_nick: str, rival_id: str, buffer_pct: float) -> dict:
    """순위표 줄에서 우리와 교수님을 찾아 비교. 순위 = 원화 총자산이라 equityKrw 로 본다.
    buffer_pct 는 시작 100억 대비 %p (수익률 차이와 같은 단위)."""
    us = next((r for r in rows if r.get("nickname") == our_nick), None)
    rv = next((r for r in rows if r.get("id") == rival_id), None)
    if not us or not rv:
        return {"ok": False, "reason": f"순위표에서 {'우리' if not us else '교수님'}를 못 찾음"}
    try:
        diff = float(us["returnPct"]) - float(rv["returnPct"])
        ahead_eq = float(us["equityKrw"]) > float(rv["equityKrw"])
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "reason": "수익률·총자산 값이 이상함"}
    ahead = ahead_eq and diff >= buffer_pct
    rank = {r.get("id"): i for i, r in enumerate(sorted(rows, key=lambda r: -float(r.get("equityKrw") or 0)), 1)}
    return {"ok": True, "ahead": ahead, "diff_pct": round(diff, 3), "buffer_pct": buffer_pct,
            "our_ret": round(float(us["returnPct"]), 3), "rival_ret": round(float(rv["returnPct"]), 3),
            "our_rank": rank.get(us.get("id")), "rival_rank": rank.get(rival_id), "rival_nick": rv.get("nickname")}


def floor_from_rank(rows: list, our_nick: str, rank: int, gap: float):
    """우리를 뺀 나머지로 줄 세워 '우리가 그보다 위일 때 rank 등'인 사람 + gap. (손절선, 닉네임, 그 사람 수익률) 또는 None."""
    try:
        oth = sorted((r for r in rows if r.get("nickname") != our_nick), key=lambda r: -float(r.get("equityKrw") or 0))
        r = oth[rank - 2]
        return float(r["returnPct"]) + gap, r.get("nickname"), float(r["returnPct"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def force(reason: str) -> int:
    """주인 지시로 막바지 선물을 정리하고 다시 들어가지 않게 표시 (11/26 '하락 방어'). 설정과 상관없이 적용된다."""
    now = dt.datetime.now(KST)
    rec = {"ok": True, "ahead": None, "forced": True, "reason": reason, "at": now.isoformat(timespec="seconds")}
    (ROOT / "state" / LOCK).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    with (ROOT / "journal" / "strategy_changes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": rec["at"], "type": "lockin", "by": "owner", "detail": rec}, ensure_ascii=False) + "\n")
    print(f"- 주인 지시: {reason} → 막바지 선물 정리 표시(state/lockin.json), 다시 들어가지 않음")
    return 0


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == "--force":
        return force(sys.argv[2])
    sys.path.insert(0, str(ROOT / "tools"))
    import ssu_api as api
    cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))
    eg = (cfg.get("sleeves") or {}).get("endgame") or {}
    lk = eg.get("lockin")
    if not lk:
        print("- 교수님 비교 축소 설정(sleeves.endgame.lockin)이 없음 — 할 일 없음")
        return 1
    if locked():
        print("- 이미 교수님을 앞서 선물을 정리하기로 함:", json.dumps(locked(), ensure_ascii=False))
        return 0
    now = dt.datetime.now(KST)
    today = now.date().isoformat()
    if not (eg.get("start", "") <= today <= eg.get("end", "")):
        print(f"- 막바지 기간({eg.get('start')}~{eg.get('end')}) 밖 — 할 일 없음")
        return 1
    risk = json.loads((ROOT / "risk.json").read_text(encoding="utf-8"))
    raw = api.get("/api/leaderboard", auth=False)
    rows = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("leaderboard") or [])
    c = compare(rows, risk["nickname"], lk.get("rival_id", "testcrew"), float(lk.get("buffer_pct", 0)))
    if not c["ok"]:
        print(f"- ⚠️ 교수님 비교 못 함: {c['reason']} — 아무것도 안 함 (모르면 바꾸지 않는다)")
        return 1
    ov = None
    try:
        ov = json.loads((ROOT / "state" / "endgame_override.json").read_text(encoding="utf-8"))
        if now.isoformat() >= ov.get("until", ""):
            ov = None
    except (OSError, ValueError):
        ov = None
    if ov:                                         # 11/30 14:52: 공식 기준 '10등 안' — 교수님 대신 10등 자리 + buf 에 닿으면 정리 (사전 등록 16-32)
        oth = sorted((r for r in rows if r.get("nickname") != risk["nickname"]), key=lambda r: -float(r.get("equityKrw") or 0))
        k, buf = int(ov.get("rank", 10)), float(ov.get("buf", 1.0))
        tr = next((r for r in oth if r.get("nickname") == ov.get("ref_nick")), None) or oth[k - 1]   # 15:02 주인 제안: 7등 P3u4r(현금) 고정 기준
        line = float(tr["returnPct"]) + buf
        print(f"- {now:%m/%d %H:%M} 우리 {c['our_rank']}등 {c['our_ret']:+.2f}% · 기준 {tr.get('nickname')} {float(tr['returnPct']):+.2f}% "
              f"→ 정리선 {line:+.2f}% (차이 {c['our_ret'] - line:+.2f}%p)")
        be_p = ROOT / "state" / "near_alert_be.json"         # 15:50 주인: 정리 비용을 내고도 기준 계좌보다 위인 선에서도 알림
        try:
            fpos = api.get("/api/futures")
            nn = sum(abs(float(p.get("qty") or 0)) * float(p.get("mark") or 0) for p in (fpos.get("positions") or []))
            krw = float(json.loads((ROOT / "state" / "rules.json").read_text(encoding="utf-8"))["fxNow"]["krwPerUsdt"])
            close_cost = nn * krw * 0.001 / 1e8                 # 수수료 5 + 슬리피지 2 + 충격 3bp → %p
        except Exception:  # noqa: BLE001
            close_cost = 0.3
        # 16:00 주인: '대충해' 팀(Stanley, 19등)보다 정리 뒤에도 위에 있을 수 있는 마지막 선 — 그 근처로 내려오면 알림
        dn = next((r for r in rows if r.get("nickname") == ov.get("floor_nick", "Stanley")), None)
        if dn:
            fl = float(dn["returnPct"]) + close_cost          # 이 아래로 가면 정리해도 대충해 아래
            warn = fl + 0.5
            print(f"- 대충해({dn.get('nickname')}) {float(dn['returnPct']):+.2f}% + 정리 비용 {close_cost:.2f}%p = 마지막 선 {fl:+.2f}% (알림 {warn:+.2f}%)")
            if c["our_ret"] <= warn and not be_p.exists():
                try:
                    import telegram_bot
                    telegram_bot.send(f"⚠️ 대충해(Stanley) 근접: 우리 {c['our_ret']:+.2f}% · Stanley {float(dn['returnPct']):+.2f}%. "
                                      f"{fl:+.2f}% 아래로 가면 정리해도 대충해 아래 — 지금 정리하려면 /close 또는 대화 '정리해'")
                    be_p.write_text(json.dumps({"at": now.isoformat(timespec="seconds"), "our_ret": c["our_ret"], "floor": fl}), encoding="utf-8")
                    print("- ⚠️ 대충해 근접 알림 보냄")
                except Exception as e:  # noqa: BLE001
                    print(f"  (텔레그램 알림 실패: {type(e).__name__})")
        sl = float(ov.get("stop_pct", -10.0))                # 19:20 주인 요청
        for lvl, name, msg in ((sl + 1.0, "stop_near", f"⚠️ 손절선 접근: 우리 {c['our_ret']:+.2f}% (손절선 {sl:+.1f}%, 남은 {c['our_ret'] - sl:.2f}%p). 손절선에 닿으면 다시 묻습니다."),
                               (sl, "stop_hit", f"🛑 손절선 도달: 우리 {c['our_ret']:+.2f}% ≤ {sl:+.1f}%. 정리하려면 /close 또는 대화 '정리해' — 승인 전까지 주문하지 않습니다.")):
            fp = ROOT / "state" / f"{name}.json"
            if c["our_ret"] <= lvl and not fp.exists():
                try:
                    import telegram_bot
                    telegram_bot.send(msg)
                    fp.write_text(json.dumps({"at": now.isoformat(timespec="seconds"), "our_ret": c["our_ret"]}), encoding="utf-8")
                    print(f"- {msg}")
                except Exception as e:  # noqa: BLE001
                    print(f"  (텔레그램 알림 실패: {type(e).__name__})")
        near_p = ROOT / "state" / "near_alert.json"            # 15:46 주인 요청
        if c["our_ret"] >= line - 0.5 and not near_p.exists():
            try:
                import telegram_bot
                telegram_bot.send(f"⏰ 10등 정리선 접근: 우리 {c['our_ret']:+.2f}% (정리선 {line:+.2f}%, 남은 {line - c['our_ret']:.2f}%p). "
                                  "정리선에 닿으면 다시 알리고 주인 승인(/close 또는 대화 '정리해')을 기다립니다.")
                near_p.write_text(json.dumps({"at": now.isoformat(timespec="seconds"), "our_ret": c["our_ret"], "line": line}), encoding="utf-8")
                print("- ⏰ 정리선 0.5%p 안 — 주인에게 텔레그램 알림")
            except Exception as e:  # noqa: BLE001
                print(f"  (텔레그램 알림 실패: {type(e).__name__})")
        if c["our_ret"] < line:
            print("- 아직 기준 +%.1f%%p 아래 — 선물 그대로" % buf)
            return 1
        if ov.get("ask_owner", True):                  # 15:48 주인 선택 '내 승인 후 정리' — 알림만, 정리는 주인 /close 또는 대화 '정리해'
            req_p = ROOT / "state" / "close_request.json"
            if not req_p.exists():
                try:
                    import telegram_bot
                    telegram_bot.send(f"🏁 10등 정리선 도달: 우리 {c['our_ret']:+.2f}% (정리선 {line:+.2f}%). 정리하려면 /close 또는 대화에서 '정리해' "
                                      "— 승인 전까지 주문하지 않습니다 (기다리는 동안 가격이 되돌아갈 수 있음).")
                    req_p.write_text(json.dumps({"at": now.isoformat(timespec="seconds"), "our_ret": c["our_ret"], "line": line}), encoding="utf-8")
                except Exception as e:  # noqa: BLE001
                    print(f"  (텔레그램 알림 실패: {type(e).__name__})")
            print(f"- 🏁 정리선 도달({c['our_ret']:+.2f}% ≥ {line:+.2f}%) — 주인 승인 기다림 (주문 안 함)")
            return 1
        rec = {**c, "at": now.isoformat(timespec="seconds"), "forced": True,
               "reason": f"10등 굳히기 — 우리 {c['our_ret']:+.2f}% ≥ 기준 {tr.get('nickname')} {float(tr['returnPct']):+.2f}% + {buf}%p (사전 등록 16-32)"}
        (ROOT / "state" / LOCK).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        with (ROOT / "journal" / "strategy_changes.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": rec["at"], "type": "lockin", "by": "rule", "detail": rec}, ensure_ascii=False) + "\n")
        print(f"- ✅ {rec['reason']} → 선물 전부 정리")
        try:
            import telegram_bot
            telegram_bot.send(f"🏁 10등 정리선 도달: 우리 {c['our_ret']:+.2f}% (정리선 {line:+.2f}%) → 지금 선물 전부 정리 시작 (약 300건, 10분 남짓, 사전 등록 16-32)")
        except Exception as e:  # noqa: BLE001
            print(f"  (텔레그램 알림 실패: {type(e).__name__})")
        return 0
    print(f"- {now:%m/%d %H:%M} 우리 {c['our_rank']}등 {c['our_ret']:+.2f}% · 교수님({c['rival_nick']}) {c['rival_rank']}등 "
          f"{c['rival_ret']:+.2f}% · 차이 {c['diff_pct']:+.2f}%p (기준 {c['buffer_pct']:+.1f}%p)")
    floor = lk.get("floor_pct")                    # 16-12: 20등 안전장치 — 우리 수익률이 이 선에 닿으면 전부 정리
    why_floor = "20등 안전장치"
    fr = os.environ.get("FLOOR_RANK")              # 11/30 04:02 주인 지시(대화): 손절선 = 22등 + 0.6%p (사전 등록 16-25)
    if fr:
        f2 = floor_from_rank(rows, risk["nickname"], int(fr), float(os.environ.get("FLOOR_GAP", "0.6")))
        if f2 is not None:
            floor, why_floor = f2[0], f"손절선(11/30 주인 지시) — {fr}등 {f2[1]} {f2[2]:+.2f}% + {os.environ.get('FLOOR_GAP', '0.6')}%p"
            print(f"- 손절선 {floor:+.2f}% ({why_floor})")
    if floor is not None and c["our_ret"] <= float(floor):
        rec = {**c, "at": now.isoformat(timespec="seconds"), "forced": True,
               "reason": f"{why_floor} — 수익률 {c['our_ret']:+.2f}% ≤ {float(floor):+.2f}% (사전 등록 16-12·16-25)"}
        (ROOT / "state" / LOCK).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        with (ROOT / "journal" / "strategy_changes.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": rec["at"], "type": "lockin", "by": "rule", "detail": rec}, ensure_ascii=False) + "\n")
        print(f"- 🛑 {rec['reason']} → 막바지 선물 전부 정리")
        try:
            import telegram_bot
            telegram_bot.send(f"🛑 {why_floor}: 수익률 {c['our_ret']:+.2f}% (기준 {float(floor):+.2f}%) → 선물 전부 정리합니다.")
        except Exception as e:  # noqa: BLE001
            print(f"  (텔레그램 알림 실패: {type(e).__name__})")
        return 0
    if not c["ahead"]:
        print("- 아직 교수님 뒤 — 선물 그대로")
        return 1
    rec = {**c, "at": now.isoformat(timespec="seconds"), "rule": "사전 등록 16-4: 교수님보다 앞서면 막바지 선물 명목 0%"}
    (ROOT / "state" / LOCK).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    with (ROOT / "journal" / "strategy_changes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": rec["at"], "type": "lockin", "by": "rule", "detail": rec}, ensure_ascii=False) + "\n")
    print("- ✅ 교수님을 앞섬 → 막바지 선물 정리 표시를 남김 (state/lockin.json), 바로 선물 청산 실행")
    try:
        import telegram_bot
        telegram_bot.send(f"🏁 교수님 추월: 우리 {c['our_rank']}등 {c['our_ret']:+.2f}% · 교수님 {c['rival_rank']}등 {c['rival_ret']:+.2f}% "
                          f"→ 규칙(사전 등록 16-4)대로 막바지 선물을 정리합니다. 되돌리려면 state/lockin.json 삭제.")
    except Exception as e:  # noqa: BLE001
        print(f"  (텔레그램 알림 실패: {type(e).__name__})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
