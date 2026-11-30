"""
텔레그램 알림·명령 — 휴대폰에서 봇 상태를 보고 멈출 수 있다.

  python tools/telegram_bot.py send "메시지"     # 알림 하나 보내기
  python tools/telegram_bot.py poll              # 쌓인 명령 처리 (GitHub Actions 가 30분마다)
  python tools/telegram_bot.py summary           # 하루 요약 보내기
  python tools/telegram_bot.py notify_state      # autopilot 뒤: 전략이 바뀌었으면 알림

환경변수 (GitHub 저장소 비밀값)
  TELEGRAM_BOT_TOKEN  @BotFather 가 준 봇 토큰. 코드·로그에 쓰지 않는다.
  TELEGRAM_CHAT_ID    (선택) 주인 대화방 번호. 없으면 처음 /start 를 보낸 사람을 주인으로 등록(state/telegram_owner.json).
                      주인 말고는 아무 명령도 듣지 않는다.

명령: /status 상태 · /strategy 전략 · /today 오늘 거래 · /halt 멈춤 · /resume 재개 · /help
      /approve 막바지 선물 승인 · /deny 막바지 선물 거절(들어가 있으면 청산)
      (한글로 '상태', '전략', '오늘', '멈춤', '재개', '승인', '거절' 이라고 보내도 된다)
막바지 선물 시작 5일 전부터 승인 전까지 매일(autopilot 뒤) 승인 요청을 보낸다.
토큰이 없으면 조용히 아무것도 하지 않는다 (텔레그램 없이도 봇은 돈다).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import endgame_approval  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state"
OWNER = STATE / "telegram_owner.json"
OFFSET = STATE / "telegram_offset"
HALT = STATE / "HALT"
KST = dt.timezone(dt.timedelta(hours=9))
SIM = ROOT / "state" / "telegram_outbox.txt"     # TELEGRAM_SIMULATE=1 이면 여기에 쓴다 (시험용)


def _token():
    return os.environ.get("TELEGRAM_BOT_TOKEN")


def _api(method: str, params: dict):
    url = f"https://api.telegram.org/bot{_token()}/{method}"
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=20) as r:
        return json.loads(r.read())


def owner_id():
    if os.environ.get("TELEGRAM_CHAT_ID"):
        return str(os.environ["TELEGRAM_CHAT_ID"])
    if OWNER.exists():
        return str(json.loads(OWNER.read_text(encoding="utf-8"))["chat_id"])
    return None


def send(text: str, chat_id: str | None = None) -> bool:
    chat_id = chat_id or owner_id()
    if os.environ.get("TELEGRAM_SIMULATE"):
        STATE.mkdir(exist_ok=True)
        with SIM.open("a", encoding="utf-8") as f:
            f.write(f"[{chat_id}] {text}\n---\n")
        return True
    if not _token() or not chat_id:
        return False
    try:
        for i in range(0, len(text), 3800):                 # 텔레그램 한 번에 4096자
            _api("sendMessage", {"chat_id": chat_id, "text": text[i:i + 3800], "disable_web_page_preview": "true"})
        return True
    except Exception as e:  # noqa: BLE001
        print(f"! 텔레그램 전송 실패: {type(e).__name__}")
        return False


# ── 명령에 답할 내용 ─────────────────────────────────────────
def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def text_strategy() -> str:
    st = _load(STATE / "strategy_state.json")
    if not st:
        return "아직 판단이 없습니다 (autopilot 이 한 번도 안 돌았음)."
    L = [f"📊 전략 ({st['asof']} 종가 기준 → {st['for_date']})",
         f"국면 {st['regime_ko']} · 단계 {st['level']} · 코스피 주식 {st['equity_target']*100:.0f}% (총자산의 {st.get('kospi_equity_total', st['equity_target'])*100:.0f}%)"]
    if st.get("filter_note"):
        L.append(f"  ↳ {st['filter_note']} → 비중 축소")
    if st.get("shock_days_left"):
        L.append(f"  ↳ 급락 대기 {st['shock_days_left']}거래일 남음")
    k = st.get("kospi", {})
    if k:
        L.append(f"코스피 {k.get('close', 0):,.0f} (20일선 {k.get('ma20', 0):,.0f} · 60일선 {k.get('ma60', 0):,.0f})")
    r = st.get("rev")
    if r:
        L.append(f"역추세 몫 총자산 {r['weight']*100:.0f}%: " + ", ".join(r.get("names") or []))
    b = st.get("btc")
    if b and b.get("ok"):
        L.append(f"비트코인 {b['close']:,.0f} / {b.get('ma_n', 50)}일선 {b['ma']:,.0f} ({b['dist']*100:+.1f}%) → 목표 {b['target_weight']*100:.0f}%")
    e = st.get("endgame")
    if e:
        appr = endgame_approval.KO[endgame_approval.status(ROOT, e.get("start"))]
        if e.get("active"):
            L.append(f"🎯 막바지 선물 ({e['start']}~{e['end']}, {appr}): {'롱' if e['side'] == 'long' else '숏'} · 지금 수량 그대로 유지 "
                     f"(설정 {e['weight']*100:.0f}%×{e['leverage']}배는 처음 진입·주인 지시 키우기 때만 씀)")
        else:
            L.append(f"🎯 막바지 선물: {e['start']} 시작 예정 ({appr})")
    dv = st.get("dividend")
    if dv and dv.get("events"):
        for ev in dv["events"]:
            L.append(f"💰 배당 {ev['code']}: 배당락 {ev['ex_date']} · 시가배당률 {ev['yield_pct']}% → "
                     + ("마지막 날 매도" if (ev.get("yield_pct") or 0) >= dv.get("min_yield_pct", 0.5) else "작아서 그대로"))
    elif dv and dv.get("ok"):
        L.append(f"💰 배당락 확인(DART): {len(dv.get('checked', []))}종목, 다가오는 배당 없음")
    elif dv:
        L.append(f"⚠️ 배당락 확인 못 함: {'; '.join(dv.get('errors', [])[:2])} — 배당락 매도 안 함")
    L.append(f"다음 리밸런싱: {'예 — ' + '; '.join(st['reasons']) if st['rebalance'] else '아니오'}")
    if st.get("targets"):
        buy = [t for t in st["targets"] if (t.get("weight") or 0) > 0]
        if buy:
            L.append("목표 종목: " + ", ".join(t["name"] for t in buy[:15]))
        else:
            L.append("목표 종목: 없음 — 비중 0% 라 사는 주문 없음 (위 종목은 규칙이 고른 후보 표시일 뿐)")
    return "\n".join(L)


def text_status() -> str:
    snap = ROOT / "journal" / "equity_history.csv"
    L = ["💰 계좌"]
    if snap.exists():
        rows = snap.read_text(encoding="utf-8").strip().splitlines()
        if len(rows) > 1:
            head, last = rows[0].split(","), rows[-1].split(",")
            r = dict(zip(head, last))
            L.append(f"{r['ts'][:16]} 총자산 {int(float(r['equity_krw'])):,}원 ({float(r['return_pct']):+.2f}%) · "
                     f"{r['rank']}/{r['participants']}위 · MDD {float(r['mdd_pct']):.2f}%")
            L.append(f"현금 {int(float(r['cash_krw'])):,}원 · USDT {float(r['cash_usdt']):,.2f} · "
                     f"코스피 {int(float(r['kospi_krw'])):,}원 · 코인 {int(float(r['crypto_krw'])):,}원")
    else:
        L.append("아직 스냅샷이 없습니다.")
    L.append("⛔ 비상정지 중 (/resume 으로 해제)" if HALT.exists() else "▶️ 정상 운행 중")
    if (STATE / "server_down").exists():
        L.append("⚠️ 서버 응답 없음 표시가 있습니다")
    return "\n".join(L)


def text_today() -> str:
    today = dt.datetime.now(KST).date().isoformat()
    p = ROOT / "journal" / "trades.jsonl"
    rows = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                t = json.loads(line)
            except ValueError:
                continue
            if t.get("ts", "").startswith(today):
                rows.append(t)
    if not rows:
        return f"🧾 {today} 거래 없음"
    L = [f"🧾 {today} 거래 {len(rows)}건"]
    for t in rows[-20:]:
        if t["kind"] == "convert":
            L.append(f"{t['ts'][11:16]} 환전 {t['from']}→{t['to']} {t['amount']:,.0f} [{t['status']}]")
        else:
            L.append(f"{t['ts'][11:16]} {'매수' if t['side'] == 'buy' else '매도'} {t.get('name', t['symbol'])} {t['qty']:g} "
                     f"약 {t.get('amount_krw') or 0:,.0f}원 [{t['status']}]")
    return "\n".join(L)


def log_decision(what: str, detail: dict):
    """주인 결정(막바지 승인·거절 등)을 장부에 남긴다 — 회고용. journal/strategy_changes.jsonl + journal/날짜.md"""
    now = dt.datetime.now(KST)
    j = ROOT / "journal"
    j.mkdir(exist_ok=True)
    with (j / "strategy_changes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": now.isoformat(timespec="seconds"), "changed": [what], "by": "owner", **detail}, ensure_ascii=False) + "\n")
    with (j / f"{now:%Y-%m-%d}.md").open("a", encoding="utf-8") as f:
        f.write(f"### {now:%H:%M} 주인 결정 (텔레그램)\n- {what}\n\n")


HELP = ("명령\n/status 계좌·순위\n/strategy 지금 전략\n/today 오늘 거래\n/halt 모든 주문 멈춤\n/resume 다시 시작\n"
        "/approve 막바지 선물 승인\n/deny 막바지 선물 거절\n/close 막바지 선물 지금 전부 정리\n"
        "(명령은 GitHub 가 30분마다 확인하므로 답이 늦을 수 있습니다)")


def handle(cmd: str) -> str:
    c = cmd.strip().lower().split("@")[0]
    if c in ("/status", "상태"):
        return text_status()
    if c in ("/strategy", "전략"):
        return text_strategy()
    if c in ("/today", "오늘"):
        return text_today()
    if c in ("/halt", "멈춤", "정지"):
        STATE.mkdir(exist_ok=True)
        HALT.write_text(f"텔레그램 명령 {dt.datetime.now(KST).isoformat(timespec='seconds')}\n", encoding="utf-8")
        log_decision("비상정지 (/halt)", {})
        return "⛔ 비상정지했습니다. 다음 실행부터 주문·환전을 하지 않습니다. 다시 시작: /resume"
    if c in ("/close", "정리", "정리해"):              # 11/30 15:48 주인 요청 — 막바지 선물 전부 정리
        rec = {"ok": True, "forced": True, "at": dt.datetime.now(KST).isoformat(timespec="seconds"),
               "reason": "주인 승인(텔레그램 /close) — 10등 정리선 뒤 선물 전부 정리 (사전 등록 16-32)"}
        STATE.mkdir(exist_ok=True)
        (STATE / "lockin.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        log_decision("막바지 선물 정리 승인 (/close)", {"lockin": rec})
        return "✅ 정리 승인 — 이 실행에서 바로 선물 전부 정리를 시작합니다 (약 300건, 10분 남짓)."
    if c in ("/approve", "승인"):
        d = endgame_approval.set_status("approved", "telegram", ROOT)
        log_decision(f"막바지 선물 승인 ({d['start']} 시작)", {"endgame_approval": d})
        eg = ((json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8")).get("sleeves") or {}).get("endgame") or {})
        n, cl = eg.get("ma", 100), eg.get("crash_long")
        rule = (f"BTC 급락 국면({cl.get('ma', 50)}일선 −{cl.get('drop', 0.15)*100:.0f}% & {cl.get('lookback', 30)}일 −{cl.get('drop', 0.15)*100:.0f}%)이면 롱, "
                f"아니면 {n}일선 위 롱·아래 숏" if cl else f"BTC {n}일선 위 롱·아래 숏")
        return (f"✅ 막바지 선물 승인 ({d['start']} 시작). 기간 중 매일 09:10(주말 포함)부터 규칙대로 들어갑니다 — "
                f"{rule}, 바뀌면 뒤집음. 멈추려면 /deny (들어가 있으면 청산).")
    if c in ("/deny", "거절"):
        d = endgame_approval.set_status("denied", "telegram", ROOT)
        log_decision(f"막바지 선물 거절 ({d['start']})", {"endgame_approval": d})
        return (f"🚫 막바지 선물 거절 ({d['start']}). 들어가지 않고, 이미 들어가 있으면 다음 주문 시각에 청산합니다. "
                "다른 몫은 원래 비중으로 돌아갑니다. 다시 하려면 /approve.")
    if c in ("/resume", "재개", "시작"):
        if HALT.exists():
            HALT.unlink()
            log_decision("비상정지 해제 (/resume)", {})
            return "▶️ 비상정지를 풀었습니다. 다음 주문 시각(평일 14:00)부터 다시 매매합니다."
        return "이미 정상 운행 중입니다."
    return HELP


def poll():
    if not _token():
        print("텔레그램 토큰 없음 — 건너뜀")
        return
    off = int(OFFSET.read_text()) if OFFSET.exists() else 0
    res = _api("getUpdates", {"offset": off, "timeout": 0})
    me = owner_id()
    n = 0
    for u in res.get("result", []):
        off = max(off, u["update_id"] + 1)
        m = u.get("message") or {}
        chat = str((m.get("chat") or {}).get("id", ""))
        text = (m.get("text") or "").strip()
        if not chat or not text:
            continue
        if me is None and text.startswith("/start"):
            STATE.mkdir(exist_ok=True)
            OWNER.write_text(json.dumps({"chat_id": chat, "since": dt.datetime.now(KST).isoformat(timespec="seconds")}),
                             encoding="utf-8")
            me = chat
            send("✅ 주인으로 등록했습니다. 이제 이 대화방만 명령을 쓸 수 있습니다.\n\n" + HELP, chat)
            continue
        if chat != me:
            continue                                         # 주인이 아니면 무시 (답도 안 함)
        send(handle(text), chat)
        n += 1
    STATE.mkdir(exist_ok=True)
    OFFSET.write_text(str(off))
    print(f"텔레그램 명령 {n}건 처리")


REQ = STATE / "endgame_request.json"


def endgame_request_text(st: dict) -> str | None:
    """승인 요청 문구. 설정에 crash_long 이 있으면 11/16 규칙(급락→롱, 아니면 N일선 롱숏, report/backtest_overlay_full.md),
    없으면 예전 규칙(N일선 롱숏, report/backtest_endgame.md)."""
    cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))["sleeves"].get("endgame")
    if not cfg:
        return None
    e = st.get("endgame") or {}
    eq = None
    snap = ROOT / "journal" / "equity_history.csv"
    if snap.exists():
        rows = snap.read_text(encoding="utf-8").strip().splitlines()
        if len(rows) > 1:
            eq = float(dict(zip(rows[0].split(","), rows[-1].split(",")))["equity_krw"])
    amt = f" (약 {eq * cfg['weight']:,.0f}원)" if eq else ""
    n = cfg.get("ma", 50)
    if cfg.get("crash_long"):
        if e.get("close") and e.get("ma") and e.get("crash") is not None:
            side = "롱" if (e["crash"] or e["close"] > e["ma"]) else "숏"
            why = (f"급락 국면(50일선 {e.get('crash_dist_ma', 0)*100:+.1f}%, 30일 {e.get('crash_ret_lb', 0)*100:+.1f}%)" if e["crash"]
                   else f"급락 아님, BTC {e['close']:,.0f} {'>' if side == '롱' else '≤'} {n}일선 {e['ma']:,.0f}")
            sig = f"지금 신호: {why} → {side}"
        else:
            sig = "지금 신호: 확인 실패"
        rule = f"급락 국면이면 롱, 아니면 {n}일선 위 롱/아래 숏"
        bt = ("백테스트(사전 등록 9·11, 10거래일, 2014~): 4조건 평균 +1.33% (현행 +0.65%), 비트코인 급락 국면 시작 +2.18%, "
              "−10% 넘게 잃을 확률 2.4%, 최악 −20%, 평균 MDD 4.6%, 강제청산 0%. 미리 정한 규칙이 매년 고른 안이고 이웃도 안정적.")
    else:
        side = ("롱" if e["close"] > e["ma"] else "숏") if (e.get("close") and e.get("ma")) else None
        sig = f"지금 신호: BTC {e['close']:,.0f} {'>' if side == '롱' else '≤'} {n}일선 {e['ma']:,.0f} → {side}" if side else "지금 신호: 확인 실패"
        rule = f"{n}일선 롱숏"
        bt = ("백테스트(증거금 기준, BTC 50일선 아래에서 시작): 평균 −0.5%, +20% 넘을 확률 13%, 하위 10% −27%, 최악 −69% (= 총자산 −14%). "
              "강제청산 0% (2019~). 최대 손실은 넣은 증거금.")
    return ("🎯 막바지 선물 승인 요청\n"
            f"{cfg['start']}~{cfg['end']}, 총자산 {cfg['weight']*100:.0f}%{amt} 를 격리 증거금으로 BTC 무기한 선물 {cfg['leverage']}배, {rule}.\n"
            f"{sig} (매 거래일 다시 보고 바뀌면 뒤집음). 기간 중 다른 몫은 ×{cfg.get('others_scale', 1)}.\n"
            f"{bt}\n"
            "승인: /approve · 거절: /deny (승인 뒤에도 /deny 로 언제든 청산)\n"
            "승인 전에는 선물 주문을 하지 않고 증거금 몫은 현금으로 둡니다.")


def maybe_request_endgame(today: dt.date | None = None) -> bool:
    """시작 5일 전 ~ 끝날 때까지, 승인 대기면 하루 한 번 승인 요청."""
    today = today or dt.datetime.now(KST).date()
    try:
        cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))["sleeves"]["endgame"]
    except Exception:  # noqa: BLE001
        return False
    start, end = dt.date.fromisoformat(cfg["start"]), dt.date.fromisoformat(cfg["end"])
    if not (start - dt.timedelta(days=5) <= today <= end) or endgame_approval.status(ROOT, cfg["start"]) != "pending":
        return False
    last = _load(REQ, {}) or {}
    if last.get("date") == today.isoformat():
        return False
    txt = endgame_request_text(_load(STATE / "strategy_state.json") or {})
    if txt and send(txt):
        STATE.mkdir(exist_ok=True)
        REQ.write_text(json.dumps({"date": today.isoformat(), "start": cfg["start"]}), encoding="utf-8")
        return True
    return False


def notify_state():
    """autopilot 직후: 오늘 전략이 바뀌었거나 내일 할 일이 있으면 알린다. 막바지 선물 승인 요청도 여기서."""
    maybe_request_endgame()
    p = ROOT / "journal" / "strategy_changes.jsonl"
    today = dt.datetime.now(KST).date().isoformat()
    last = None
    if p.exists():
        rows = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        last = json.loads(rows[-1]) if rows else None
    st = _load(STATE / "strategy_state.json") or {}
    b = st.get("btc") or {}
    changed = last and last.get("ts", "").startswith(today) and last.get("changed")
    if changed or st.get("rebalance") or b.get("flipped"):
        head = "🔔 전략 변경: " + " / ".join(last["changed"]) if changed else "🔔 내일 할 일 있음"
        send(head + "\n\n" + text_strategy())


def summary():
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "tools" / "snapshot.py")], check=False)
    send("🌙 하루 요약\n\n" + text_status() + "\n\n" + text_today() + "\n\n" + text_strategy())


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "send":
        send(" ".join(sys.argv[2:]) or sys.stdin.read())
    elif cmd == "poll":
        poll()
    elif cmd == "summary":
        summary()
    elif cmd == "notify_state":
        notify_state()
    else:
        sys.exit(__doc__)
