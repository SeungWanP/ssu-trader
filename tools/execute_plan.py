"""
자동 실행기 — Claude 없이 autopilot 판단을 주문으로 옮긴다 (GitHub Actions 가 평일 14:00 / 14:40 에 부른다).

  python tools/execute_plan.py              # 실제 주문
  python tools/execute_plan.py --simulate   # 서버에 보내지 않고 흐름만 시험 (가짜 체결)

PC 에서 Claude 가 /tick 할 때와 같은 안전장치·기록을 쓴다:
  · 주문마다 .claude/hooks/risk_guard.py 로 먼저 검사 (HALT, 이유 없는 주문, 손실 한도, 1회 한도, 장 시간,
    시세 나이, 잔고, 공매도, 견적 없는 환전, 같은 거부 반복) → 막히면 보내지 않는다
  · 보낸 뒤 .claude/hooks/order_log.py 로 장부(journal/trades.jsonl, journal/trades/날짜.md) 기록
  · 502·타임아웃 = 체결됐을 수도 있음 → 그 자리에서 멈추고 재주문하지 않는다. 다음 실행이 계좌를 다시 읽고 계획을 새로 짠다.
  · 계획은 매번 '지금 계좌'로 새로 만들므로 같은 날 두 번 돌아도 이미 한 주문을 또 하지 않는다.
결과는 journal/YYYY-MM-DD.md 와 텔레그램으로 알린다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
import plan_orders as po  # noqa: E402
import ssu_api as api  # noqa: E402
import telegram_bot as tg  # noqa: E402
from common import dig, fetch, fx_rates  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
HOOKS = ROOT / ".claude" / "hooks"
STATE = ROOT / "state"
TOOL = {"spot": "mcp__paper__place_order", "convert": "mcp__paper__convert",
        "fut_transfer": "mcp__paper__futures_transfer", "fut_order": "mcp__paper__futures_order"}
PATH = {"spot": "/api/signal", "convert": "/api/convert", "fut_transfer": "/api/futures/transfer", "fut_order": "/api/futures/order"}
lines: list[str] = []


def now():
    return dt.datetime.now(KST)


def say(s: str):
    print(s)
    lines.append(s)


def hook(name: str, ev: dict) -> tuple[int, str]:
    if name == "order_log.py" and os.environ.get("SSU_SIMULATE") and not os.environ.get("SSU_FIXTURES"):
        # 실제 저장소에서 돌린 시험(가짜 체결)은 장부에 쓰지 않는다 (11/24 사고: 시험 75건이 장부에 들어감). 시험용 가짜 저장소(SSU_FIXTURES)에서는 써서 검사한다
        return 0, ""
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(ev, ensure_ascii=False),
                       capture_output=True, text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)})
    return p.returncode, (p.stderr or p.stdout).strip()


def send(kind: str, inp: dict) -> tuple[str, dict | None]:
    """한 건: 검사 → 보내기 → 기록. 돌려주는 것: ('ok'|'rejected'|'blocked'|'uncertain', 응답)."""
    ev = {"tool_name": TOOL[kind], "tool_input": inp, "tool_use_id": "gh-" + uuid.uuid4().hex[:12]}
    rc, msg = hook("risk_guard.py", ev)
    if rc == 2:
        return "blocked", {"reason": msg.replace("[risk_guard] 차단: ", "")}
    try:
        resp = api.post(PATH[kind], inp)
        status = "rejected" if isinstance(resp, dict) and (resp.get("ok") is False or "error" in resp) else "ok"
    except api.ApiError as e:
        resp = {"ok": False, "error": e.body[:500], "status": e.status}
        status = "uncertain" if e.uncertain else "rejected"
    hook("order_log.py", {**ev, "tool_response": resp})
    return status, resp


def account() -> tuple[dict, float | None]:
    me = api.get("/api/me")
    STATE.mkdir(exist_ok=True)
    (STATE / "portfolio.json").write_text(json.dumps(me, ensure_ascii=False, indent=1), encoding="utf-8")
    eq = dig(me, "equityKrw", "totalEquityKrw", "totalKrw", "equity")
    if eq is None:
        nick = json.loads((ROOT / "risk.json").read_text(encoding="utf-8")).get("nickname")
        row = next((r for r in api.get("/api/leaderboard", auth=False) if nick and nick in (r.get("nickname"), r.get("id"))), None)
        eq = row and row.get("equityKrw")
    return me, float(eq) if eq else None


def ensure_state(today: str) -> dict | None:
    p = STATE / "strategy_state.json"
    st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    if not st or st.get("for_date") != today:
        say("판단이 오늘 것이 아니어서 autopilot 을 먼저 돌립니다")
        subprocess.run([sys.executable, str(ROOT / "tools" / "autopilot.py")], check=False)
        st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    return st


def traded_today(today: str) -> set:
    """오늘 이미 체결된 (종목, 방향). 서버의 최근 체결(/api/me fills, 진짜 기록)과 장부를 둘 다 본다."""
    out = set()
    try:
        me = json.loads((STATE / "portfolio.json").read_text(encoding="utf-8"))
        for f in me.get("fills") or []:
            ts = f.get("ts")
            if isinstance(ts, (int, float)) and dt.datetime.fromtimestamp(ts / 1000, KST).date().isoformat() == today:
                out.add((str(f.get("symbol")), str(f.get("side"))))
    except (OSError, ValueError, AttributeError):
        pass
    p = ROOT / "journal" / "trades.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if today in line and '"체결"' in line:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("ts", "").startswith(today) and r.get("kind") == "spot":
                    out.add((str(r.get("symbol")), str(r.get("side"))))
    return out


HALT_GAP = 15.0                                               # 주문 도중에도 15초마다 텔레그램 /halt 를 확인
_halt_t = [0.0]


def halted() -> bool:
    """주문 사이사이 텔레그램 명령을 읽어(/halt 면 state/HALT 생김) 비상정지인지 본다.
    예약 실행이 늦어 /halt 가 다음 실행까지 안 먹히던 문제(11/11) — 돌고 있는 실행도 15초 안에 멈춘다."""
    if (STATE / "HALT").exists():
        return True
    if os.environ.get("SSU_SIMULATE") or time.time() - _halt_t[0] < HALT_GAP:
        return False
    _halt_t[0] = time.time()
    try:
        tg.poll()
    except Exception:  # noqa: BLE001
        pass
    return (STATE / "HALT").exists()


BAL_GAP = 3.0                                                 # 잔고·시세 조회 간격 (수업 안내: 3~5초 이상)


def wait_usdt(need: float, tries: int = 8) -> float:
    have = 0.0
    for _ in range(tries):
        po_path = STATE / "portfolio.json"
        account()
        have = po.wallets(po_path).get("USDT", 0.0)
        if os.environ.get("SSU_SIMULATE"):          # 시험: 환전이 바로 도착했다고 본다
            return max(have, need)
        if have + 1e-9 >= need:
            return have
        time.sleep(30)
    return have


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulate", action="store_true", help="서버에 보내지 않고 가짜 체결로 흐름만 시험")
    ap.add_argument("--futures-only", action="store_true",
                    help="막바지 선물만 (매일 09:10, 주말 포함): 방금 확정된 비트코인 일봉으로 방향을 다시 정하고 선물 단계만 실행")
    ap.add_argument("--resize", type=float, default=None,
                    help="막바지 선물을 설정 크기(weight×leverage)로 키우는 비율 0~1 (11/24 주인 결정, --futures-only 와 함께). 평소에는 수량 유지")
    ap.add_argument("--reduce-to", type=float, default=None,
                    help="막바지 선물을 이 수량(BTC)까지 줄임 (11/26 팀 결정, --futures-only 와 함께). 그 뒤 평소 실행은 수량 유지")
    ap.add_argument("--reduce-note", default=None, help="--reduce-to 주문 이유 ({frm}·{to} 사용 가능)")
    ap.add_argument("--reopen", nargs=2, type=float, metavar=("WEIGHT", "LEVERAGE"), default=None,
                    help="11/29 주인 지시(노트북 없음): 지금 선물을 정리하고 이 증거금 비중·배수로 다시 잡기 (설정 파일은 그대로, 이번 한 번)")
    ap.add_argument("--enter", nargs=3, metavar=("SIDE", "WEIGHT", "LEVERAGE"), default=None,
                    help="11/30 14:52 주인 지시: 정리 표시를 보관하고 SIDE 로 다시 들어감 (사전 등록 16-32, 10등 자리 +1%%p 정리) — state/endgame_override.json")
    ap.add_argument("--grow-to", nargs=2, type=float, metavar=("WEIGHT", "LEVERAGE"), default=None,
                    help="11/30 주인 지시(대화): 같은 방향 선물을 명목 WEIGHT×LEVERAGE×총자산까지 키움 (지금 배수 그대로, 설정 파일은 그대로, 이번 한 번)")
    ap.add_argument("--sell-kospi-all", action="store_true",
                    help="코스피 보유 전량 매도 (11/26 팀 결정 '코스피는 종가에 매도'). 다른 코스피 주문은 내지 않음")
    a = ap.parse_args()
    if a.simulate:
        os.environ["SSU_SIMULATE"] = "1"
    t0 = now()
    today = t0.date().isoformat()
    say(f"### {t0:%H:%M} 자동 실행 (GitHub Actions{' · 선물만' if a.futures_only else ''}{' · 시험' if a.simulate else ''})")

    if (STATE / "HALT").exists():
        say("- ⛔ state/HALT 비상정지 중 — 주문하지 않음")
        return finish()
    try:
        fetch("/api/health")
    except Exception:  # noqa: BLE001
        say("- ⚠️ 서버 /api/health 응답 없음 — 주문하지 않고 다음 실행에 다시 시도")
        return finish()
    try:
        me, equity = account()
    except api.ApiError as e:
        say(f"- ⚠️ 계좌 조회 실패 ({e.status}) — 주문하지 않음. 토큰(SSU_TOKEN 비밀값)을 확인하세요")
        return finish()
    if dig(me, "nickname") is None and isinstance(me, dict) and "nickname" in me:
        say("- ⚠️ 서버에 닉네임이 아직 없습니다 — 주문이 거부되므로 하지 않음 (PC 에서 /setup 으로 정하세요)")
        return finish()
    if not equity:
        say("- ⚠️ 총자산을 알 수 없음 (risk.json 의 nickname 확인) — 주문하지 않음")
        return finish()

    if a.enter and a.futures_only:
        sd, w_, l_ = a.enter[0], float(a.enter[1]), int(float(a.enter[2]))
        ov = {"side": sd, "weight": w_, "leverage": l_, "rank": 10, "ref_nick": "P3u4r", "buf": 1.0, "until": "2026-12-01T00:00:00+09:00",
              "set_at": dt.datetime.now(KST).isoformat(timespec="seconds"),
              "note": (f"주인 결정(11/30 21:09 '4배로 들어가자', 20:56 계산 10등 안 8%·20등 안 96%): BTC 롱 명목 총자산 {w_*l_:.1f}배·{l_}배수, "
                       "정리선 7등 P3u4r +1%p·손절선 −10% 모두 주인 승인 뒤 정리" if abs(w_ * l_ - 4.0) < 0.01 else
                       f"주인 위임(11/30 14:52, 공식 기준 10등 안 20점): BTC {'롱' if sd == 'long' else '숏'} 명목 총자산 {w_*l_:.1f}배·{l_}배수, "
                       "7등 P3u4r(현금, 0%) +1%p 에 닿으면 전부 정리(주인 제안 15:02 — 6~15등이 나스닥을 들고 촘촘해 움직이지 않는 기준) — 사전 등록 16-32 (10등 안 30%·20등 안 99%)")}
        global OVERRIDE
        OVERRIDE = ov
        if not a.simulate:
            lk_p = STATE / "lockin.json"
            if lk_p.exists():
                lk_p.rename(STATE / f"lockin_archived_{dt.datetime.now(KST):%Y%m%d_%H%M}.json")
                say("- 아침 교수님 추월 정리 표시(lockin.json)를 보관 — 공식 기준이 '10등 안'이라 다시 들어감")
            eg_save(open=False)
            (STATE / "endgame_override.json").write_text(json.dumps(ov, ensure_ascii=False, indent=2), encoding="utf-8")
            with (ROOT / "journal" / "strategy_changes.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": ov["set_at"], "type": "endgame_override", "by": "owner_delegated", "detail": ov}, ensure_ascii=False) + "\n")
        say(f"- 다시 들어가기: {ov['note']}")
    if a.futures_only:
        st = futures_only_state(today)
        if not st:
            return finish()
    else:
        st = ensure_state(today)
    if not st or (st.get("for_date") != today and not a.futures_only):
        say(f"- 오늘({today}) 할 일이 없습니다 (거래일 아님 또는 판단 실패)")
        return finish()
    futures = None
    if st.get("endgame") and (st["endgame"].get("active") or (STATE / "endgame.json").exists()):
        try:
            futures = api.get("/api/futures")
            (STATE / "futures.json").write_text(json.dumps(futures, ensure_ascii=False, indent=1), encoding="utf-8")
        except api.ApiError as e:
            say(f"- ⚠️ 선물 계좌 조회 실패 ({e.status}) — 오늘 선물은 건너뜀")
            st = {**st, "endgame": None}
    try:                                                      # 규칙 스냅샷 (공개 정보 — 비용·슬리피지 공식 확인·기록용)
        (STATE / "rules.json").write_text(json.dumps(fetch("/api/rules"), ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if a.reopen and st.get("endgame") and a.futures_only:
        w_, l_ = a.reopen
        st["endgame"].update(weight=w_, leverage=int(l_), reopen=True,
                             reopen_note=f"주인 지시(11/29, 대화): 숏을 명목 {w_*l_*100:.0f}% · {int(l_)}배로 다시 잡기 — 교수님 3.46%p 뒤, 사전 등록 16-20(23:00 입력)")
        say(f"- 다시 잡기: 증거금 {w_*100:.1f}% × {int(l_)}배 (설정 파일은 그대로, 이번 한 번)")
    if a.grow_to and st.get("endgame") and a.futures_only:
        w_, l_ = a.grow_to
        st["endgame"].update(weight=w_, leverage=int(l_), no_convert=True,
                             resize_note=(f"주인 지시(11/30 04:02, 대화): 숏 명목 {w_*l_:.1f}배(총자산) · {int(l_)}배수 — "
                                          "사전 등록 16-25 판정(교수님 12%·20등 39%·손절선 22등+0.6%p)") if w_ * l_ < 4 else
                             (f"주인 위임(11/30 04:30): 숏 명목 {w_*l_:.1f}배(총자산) · {int(l_)}배수, 손절선 끔 — "
                              "사전 등록 16-27 판정(교수님 23→29%, 20등 61→55%)"))
        a.resize = 1.0
        say(f"- 크기 키우기: 명목 총자산 {w_*l_:.1f}배 · {int(l_)}배수 (설정 파일은 그대로, 이번 한 번)")
    if a.reduce_note and st.get("endgame"):
        st["endgame"]["reduce_note"] = a.reduce_note
    res = po.build(st, STATE / "portfolio.json", equity, futures, resize=a.resize if a.futures_only else None,
                   reduce_to=a.reduce_to if a.futures_only else None, sell_all=a.sell_kospi_all)
    k_orders, b_steps = res["orders"], res.get("btc_steps", [])
    if a.sell_kospi_all:                                      # 11/26 팀 결정: 코스피 전량 종가 매도 — 비트코인·선물 단계는 건너뜀
        b_steps = []
        res = {**res, "fut_steps": [], "skipped": ["코스피 전량 매도 실행 — 비트코인·선물 단계 건너뜀"]}
    if a.futures_only:                                        # 코스피·비트코인 현물은 14:40 실행이 한다
        k_orders, b_steps = [], []
        res = {**res, "skipped": [x for x in res["skipped"] if "선물" in x]}
    say(f"- 판단: 국면 {st['regime_ko']} · 단계 {st['level']} · 코스피 주식 {st['equity_target']*100:.0f}% "
        f"(총자산의 {st.get('kospi_equity_total', 0)*100:.0f}%) · 비트코인 목표 {((st.get('btc') or {}).get('target_weight') or 0)*100:.0f}% · "
        f"리밸런싱 {'예' if st['rebalance'] else '아니오'}")
    say(f"- 총자산 {equity:,.0f}원 · 계획: 코스피 {len(k_orders)}건, 비트코인 {len(b_steps)}단계 · 예상 비용 {res['est_cost_krw']:,}원")
    for s in res["skipped"]:
        say(f"  · 건너뜀: {s}")
    stats = {"ok": 0, "rejected": 0, "blocked": 0, "uncertain": 0}

    def run(kind, inp, label):
        status, resp = send(kind, inp)
        stats[status] += 1
        mark = {"ok": "✅", "rejected": "❌ 거부", "blocked": "🚫 차단", "uncertain": "❓ 불확실"}[status]
        why = "" if status == "ok" else f" — {(resp or {}).get('reason') or (resp or {}).get('error')}"
        say(f"  {mark} {label}{why}")
        return status

    bal = {"t": 0.0, "spent": {}}                             # 잔고 조회는 3초 이상 간격 (수업 안내) — 사이에 쓴 돈은 직접 뺀다

    def fresh_qty(o, ccy):
        """주문 직전 잔고를 확인하고(주인 공지 11/10), 모자라면 살 수 있는 만큼으로 줄인다. 0 이면 None.
        잔고는 마지막 조회가 3초보다 오래됐으면 새로 읽고, 아니면 그 뒤 이번 실행에서 산 금액을 빼서 쓴다."""
        if o["side"] != "buy":
            return o["qty"]
        if time.time() - bal["t"] >= BAL_GAP:
            try:
                account()
            except api.ApiError as e:
                say(f"  · 잔고 조회 실패({e.status}) — 이 주문은 건너뜀")
                return None
            bal["t"], bal["spent"] = time.time(), {}
        if os.environ.get("SSU_SIMULATE") and ccy == "USDT":  # 시험: 가짜 환전은 USDT 가 실제로 안 들어옴 → 줄이지 않음
            return o["qty"]
        cash = po.wallets(STATE / "portfolio.json").get(ccy, 0.0) - bal["spent"].get(ccy, 0.0)
        px = o["est_krw"] / o["qty"] if o["qty"] else 0
        if ccy == "USDT":
            try:
                px = px / fx_rates(fetch("/api/rules"))["USDT"]
            except Exception:  # noqa: BLE001
                return o["qty"]
        if px <= 0 or cash >= px * o["qty"] * 1.004:            # 수수료·슬리피지 여유 0.4%
            return o["qty"]
        q = cash * 0.995 / px
        q = int(q) if ccy == "KRW" else float(f"{q:.5f}")
        say(f"  · 잔고 {cash:,.2f} {ccy} — {o['qty']} → {q} 로 줄임")
        return q if q > 0 else None

    def spent(o, q, ccy, status):
        if o["side"] == "buy" and status == "ok" and o["qty"]:
            amt = o["est_krw"] * q / o["qty"] * 1.004
            if ccy == "USDT":
                try:
                    amt /= fx_rates(fetch("/api/rules"))["USDT"]
                except Exception:  # noqa: BLE001
                    bal["t"] = 0.0                            # 모르면 다음에 새로 조회
                    return
            bal["spent"][ccy] = bal["spent"].get(ccy, 0.0) + amt

    # 1. 코스피 — 장중(15:20 전)일 때만
    if k_orders:
        try:
            k_open = fetch("/api/rules")["markets"]["kospi"].get("open", True)
        except Exception:  # noqa: BLE001
            k_open = True
        clock = os.environ.get("EXEC_CLOCK") or now().strftime("%H:%M")      # EXEC_CLOCK: 시험용 시각
        if not k_open or not ("09:00" <= clock < "15:20"):
            say("- 코스피 장이 닫혀 있어(또는 15:20 이후) 코스피 주문은 다음 거래일로 미룸")
        else:
            done = traded_today(today)
            for o in k_orders:
                if halted():
                    say("- ⛔ 텔레그램 /halt — 남은 주문을 내지 않고 멈춤")
                    return finish(stats)
                opp = "sell" if o["side"] == "buy" else "buy"
                if (o["symbol"], opp) in done:      # 11/11 사고 재발 방지: 오늘 산 종목을 오늘 팔거나 그 반대는 이 전략에 없다
                    stats["blocked"] += 1
                    why = (f"같은 날 되돌리기 차단: 오늘 이미 {'매수' if opp == 'buy' else '매도'}한 {o['name']}({o['symbol']})을 "
                           f"{'매수' if o['side'] == 'buy' else '매도'}하려 함 — 계획 오류 의심")
                    with (ROOT / "journal" / "blocked.jsonl").open("a", encoding="utf-8") as bf:   # 하루 점검·보고서가 읽는 차단 기록
                        bf.write(json.dumps({"ts": now().isoformat(timespec="seconds"), "tool": "place_order", "source": "execute_plan",
                                             "input": {"symbol": o["symbol"], "side": o["side"], "qty": o["qty"], "note": o["note"]},
                                             "reason": why}, ensure_ascii=False) + "\n")
                    say(f"  🚫 차단 {'매수' if o['side'] == 'buy' else '매도'} {o['name']} {o['qty']}주 — 오늘 이미 "
                        f"{'매수' if opp == 'buy' else '매도'}한 종목을 반대로 거래하려 함 (같은 날 되돌리기 금지 · 계획 오류 의심, 확인 필요) ⚠️")
                    continue
                q = fresh_qty(o, "KRW")
                if not q:
                    continue
                st_ = run("spot", {"symbol": o["symbol"], "side": o["side"], "qty": q, "note": o["note"]},
                          f"{'매수' if o['side'] == 'buy' else '매도'} {o['name']} {q}주 약 {round(o['est_krw'] * q / o['qty']):,}원")
                spent(o, q, "KRW", st_)
                if st_ == "ok":
                    done.add((o["symbol"], o["side"]))
                if st_ == "ok" and (o.get("dividend_exit") or o.get("dividend_rebuy")):
                    div_mark(o)
                if st_ == "uncertain":
                    say("- 응답이 불확실해 여기서 멈춥니다 (재주문 안 함). 다음 실행이 계좌를 다시 읽고 이어갑니다.")
                    return finish(stats)

    # 2. 비트코인 — 24시간 (매도 → 환전 → 도착 확인 → 매수 순서는 계획이 정함)
    converted = False
    for s in b_steps:
        if halted():
            say("- ⛔ 텔레그램 /halt — 남은 비트코인 단계를 하지 않고 멈춤")
            return finish(stats)
        if s["type"] == "convert":
            dry = {"from": s["from"], "to": s["to"], "amount": s["amount"], "dryRun": True, "note": s["note"]}
            try:
                q = api.post("/api/convert", dry)
            except api.ApiError as e:
                say(f"  ❌ 환전 견적 실패 ({e.status}) — 비트코인 단계 중단, 다음 실행에서 다시")
                return finish(stats)
            hook("order_log.py", {"tool_name": TOOL["convert"], "tool_input": dry, "tool_response": q,
                                  "tool_use_id": "gh-" + uuid.uuid4().hex[:12]})
            say(f"  · 환전 견적: {s['amount']:,}원 → {dig(q, 'received', 'toAmount', 'amountOut')} USDT · "
                f"도착 {dig(q, 'settlesAtKst', 'settlesAt')}")
            if run("convert", {"from": s["from"], "to": s["to"], "amount": s["amount"], "dryRun": False, "note": s["note"]},
                   f"환전 KRW→USDT {s['amount']:,}원") != "ok":
                say("- 환전이 안 돼 비트코인 매수는 다음 실행으로 미룸")
                return finish(stats)
            converted = True
            continue
        if s["side"] == "buy" and converted:
            converted = False                     # 첫 매수 전에 한 번만 도착 확인
            kpu = fx_rates(fetch("/api/rules"))["USDT"]
            need = sum(x["est_krw"] for x in b_steps if x["type"] == "spot" and x["side"] == "buy") / kpu * 1.0012
            have = wait_usdt(need)
            if have + 1e-9 < need:
                say(f"- USDT 아직 도착 전 ({have:,.2f} < {need:,.2f}) — 비트코인 매수는 다음 실행에서 (환전은 끝났으니 그때는 바로 삼)")
                return finish(stats)
        q = fresh_qty(s, "USDT")
        if not q:
            continue
        st_ = run("spot", {"symbol": s["symbol"], "side": s["side"], "qty": q, "note": s["note"]},
                  f"{'매수' if s['side'] == 'buy' else '매도'} 비트코인 {q:.5f} 약 {round(s['est_krw'] * q / s['qty']):,}원")
        spent(s, q, "USDT", st_)
        if st_ == "uncertain":
            say("- 응답이 불확실해 여기서 멈춥니다 (재주문 안 함).")
            return finish(stats)
    # 3. 막바지 선물 — 24시간
    f_steps = res.get("fut_steps", [])
    if f_steps and halted():
        say("- ⛔ 텔레그램 /halt — 선물 단계를 하지 않고 멈춤")
        return finish(stats)
    if f_steps:
        f_steps = fit_daily_limit(f_steps, today)
    if f_steps:
        r = run_futures(f_steps, run, stats)
        if r is not None:
            return r
    if not k_orders and not b_steps and not f_steps:
        say("- 오늘은 규칙상 할 일이 없습니다 (아무것도 안 하는 것이 정답)")
    return finish(stats)



OVERRIDE: dict | None = None


def load_override() -> dict | None:
    """state/endgame_override.json (마감 전까지만)."""
    p = STATE / "endgame_override.json"
    try:
        ov = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ov if dt.datetime.now(KST).isoformat() < ov.get("until", "") else None


def futures_only_state(today: str) -> dict | None:
    """선물 전용 실행: 오늘(KST) 날짜로 막바지 기간을 보고, 방금 확정된 비트코인 일봉(UTC 마감 = 09:00 KST)으로 방향을 다시 정한다.
    판단 규칙은 autopilot.endgame_state 그대로 (백테스트 '그날 종가로 판단 → 바로 매매'에 맞춤). 결과는 strategy_state.json 의 endgame 에 쓴다."""
    import autopilot
    import btc_sleeve
    import endgame_approval
    cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))
    eg = (cfg.get("sleeves") or {}).get("endgame")
    p = STATE / "strategy_state.json"
    st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    if not eg or not st:
        say("- 막바지 선물 설정 또는 판단 파일이 없음 — 할 일 없음")
        return None
    prev = st.get("endgame") or {}
    if not (eg["start"] <= today <= eg["end"]) and not (STATE / "endgame.json").exists():
        say(f"- 막바지 기간({eg['start']}~{eg['end']}) 밖 — 할 일 없음")
        return None
    appr = endgame_approval.status(ROOT, eg["start"])
    active = eg["start"] <= today <= eg["end"] and appr != "denied"
    try:
        closes = btc_sleeve.update()
    except Exception as e:  # noqa: BLE001
        say(f"- ⚠️ 비트코인 일봉 갱신 실패 ({type(e).__name__}) — 저장된 일봉으로 판단")
        closes = btc_sleeve.load()
    import rival_check                      # 11/26 주인 결정: 교수님을 앞서면 선물 정리, 다시 안 들어감 (사전 등록 16-4)
    lk = rival_check.locked(ROOT)   # 교수님 추월(설정 lockin) 또는 주인 지시(--force) 로 만든 표시
    if OVERRIDE:                    # --enter 실행: 아침 정리 표시는 보관(실전) 또는 무시(시험)
        lk = None
    e = autopilot.endgame_state(eg, active and not lk, appr, prev, closes)
    ov = OVERRIDE or load_override()
    if ov and not lk:                       # 11/30 14:52 주인 위임: 공식 기준(10등 안)으로 다시 들어간 방향·크기 (사전 등록 16-32)
        e.update(active=True, side=ov["side"], weight=ov["weight"], leverage=ov["leverage"], override_note=ov["note"])
    if lk:
        e["lockin"] = lk
        why_lk = lk.get("reason") or f"교수님 추월, 차이 {lk.get('diff_pct')}%p"
        say(f"- 막바지 선물 정리 상태({lk.get('at')}: {why_lk})")
    if prev.get("side") != e.get("side"):
        say(f"- 막바지 선물 방향: {prev.get('side')} → {e.get('side')} ({e.get('asof')} 종가 {e.get('close')}, 급락 국면 {e.get('crash')})")
    st["endgame"] = e
    p.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return st

def div_mark(o: dict):
    """배당락 피하기로 판 종목을 기억했다가(state/dividend_sold.json) 다시 사면 지운다."""
    p = STATE / "dividend_sold.json"
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    if o.get("dividend_exit"):
        e = o["dividend_exit"]
        cur[e["code"]] = {"ex_date": e["ex_date"], "sold": now().isoformat(timespec="seconds")}
    elif o.get("dividend_rebuy"):
        cur.pop(o["dividend_rebuy"], None)
    p.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")


def eg_save(**kw):
    p = STATE / "endgame.json"
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    cur.update(kw)
    p.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    return cur


def fit_daily_limit(steps: list, today: str) -> list:
    """11/30: 하루 주문 한도(risk.json max_orders_per_day) 안에 들도록 선물 단계를 자른다 — 넘는 몫을 보내 훅에 막히고
    다음 실행마다 같은 차단을 되풀이하지 않게(같은 실수 반복 금지). 환전·이체도 장부에 한 줄씩이라 같이 센다."""
    try:
        risk = json.loads((ROOT / "risk.json").read_text(encoding="utf-8"))
        used = sum(1 for ln in (ROOT / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines()
                   if f'"ts": "{today}' in ln)
    except (OSError, ValueError, KeyError):
        return steps
    left = int(risk.get("max_orders_per_day", 10**9)) - used - 1
    if len(steps) <= left:
        return steps
    if left <= 0:
        say(f"- 오늘 주문 한도({risk['max_orders_per_day']}건)를 다 써서 선물 단계는 내일(자정 뒤) 실행 — 지금은 보내지 않음")
        return []
    say(f"- 오늘 주문 한도 때문에 선물 {len(steps)}단계 중 {left}단계만 실행 (나머지는 다음 실행·자정 뒤)")
    return steps[:left]


def run_futures(steps, run, stats):
    """막바지 선물 단계 실행. 멈춰야 하면 finish() 결과를 돌려준다."""
    converted, opened, closed_only = False, False, True
    for s in steps:
        if s["type"] == "convert":
            dry = {"from": s["from"], "to": s["to"], "amount": s["amount"], "dryRun": True, "note": s["note"]}
            try:
                q = api.post("/api/convert", dry)
            except api.ApiError as e:
                say(f"  ❌ 환전 견적 실패 ({e.status}) — 선물 단계 중단")
                return finish(stats)
            hook("order_log.py", {"tool_name": TOOL["convert"], "tool_input": dry, "tool_response": q,
                                  "tool_use_id": "gh-" + uuid.uuid4().hex[:12]})
            if run("convert", {k: dry[k] for k in ("from", "to", "amount", "note")} | {"dryRun": False},
                   f"환전 KRW→USDT {s['amount']:,}원 (선물 증거금용)") != "ok":
                return finish(stats)
            converted = True
        elif s["type"] == "fut_transfer":
            if converted:
                have = wait_usdt(s["amount"] * 0.995)       # 환전 견적·반올림 차이(0.5% 안쪽)는 기다리지 않는다
                if have + 1e-9 < s["amount"] * 0.995:
                    say(f"- USDT 도착 전 ({have:,.2f} < {s['amount']:,.2f}) — 선물은 다음 실행에서")
                    return finish(stats)
                if have + 1e-9 < s["amount"]:
                    say(f"- 도착한 USDT {have:,.2f} 가 계획 {s['amount']:,.2f} 보다 조금 적음(환전 견적 차이) — 있는 만큼 옮김")
                    s = {**s, "amount": math.floor(have * 100) / 100}
            # 서버 MCP 도구 설명으로 확인(11/11, state/futures_schema.json): direction 은 in(선물로)/out(현물로) 뿐.
            # 예전엔 몰라서 여러 값을 차례로 시도했는데, 그러면 잔고 부족 같은 다른 이유의 거부에도 쓸데없는 거부가 4번 더 쌓인다.
            dirs = ["in"]
            ok = False
            for d in dirs:
                stt = run("fut_transfer", {"asset": s["asset"], "direction": d, "amount": s["amount"], "note": s["note"]},
                          f"선물 증거금 이체 {s['amount']:,.2f} USDT (direction={d})")
                if stt == "ok":
                    eg_save(direction=d)
                    ok = True
                    break
                if stt in ("blocked", "uncertain"):
                    break
            if not ok:
                say("- 증거금 이체가 안 돼 선물 주문은 하지 않음 (거부 메시지를 확인하세요)")
                return finish(stats)
        else:
            side = s["side"]                                    # 서버 확인: buy=롱 방향, sell=숏 방향 (반대 주문은 포지션을 줄임)
            inp = {"symbol": s["symbol"], "side": side, "qty": s["qty"], "marginMode": s["marginMode"],
                   "leverage": s["leverage"], "note": s["note"]}
            label = f"선물 {'매수(롱)' if s['side'] == 'buy' else '매도(숏)'} {s['symbol']} {s['qty']:.3f} ×{s['leverage']} 명목 약 {s['est_krw']:,}원"
            stt = run("fut_order", inp, label)
            if stt == "rejected":
                say("- 선물 주문 거부 — 같은 주문을 되풀이하지 않고 멈춤 (거부 이유를 확인하세요)")
                return finish(stats)
            if stt == "uncertain":
                say("- 응답이 불확실해 여기서 멈춥니다 (재주문 안 함).")
                return finish(stats)
            if stt != "ok":
                say("- 선물 주문이 안 돼 나머지 선물 단계는 다음 실행에서")
                return finish(stats)
            if "청산" not in s["note"] and "정리" not in s["note"]:   # 11/30: 굳히기 정리 메모가 '정리'라 열림으로 잘못 남던 것 고침
                opened, closed_only = True, False
    if opened:
        eg_save(open=True, entered=now().date().isoformat())
    elif closed_only:
        eg_save(open=False)
    return None


def finish(stats: dict | None = None):
    try:
        subprocess.run([sys.executable, str(ROOT / "tools" / "snapshot.py")], check=False, capture_output=True)
    except Exception:  # noqa: BLE001
        pass
    jp = ROOT / "journal" / f"{now():%Y-%m-%d}.md"
    jp.parent.mkdir(exist_ok=True)
    with jp.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n")
    if stats is None or any(stats.values()) or any("⚠️" in x or "⛔" in x for x in lines):
        head = "🤖 자동 매매" + (f" — 체결 {stats['ok']} · 거부 {stats['rejected']} · 차단 {stats['blocked']} · 불확실 {stats['uncertain']}"
                               if stats and any(stats.values()) else "")
        tg.send(head + "\n" + "\n".join(lines[1:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
