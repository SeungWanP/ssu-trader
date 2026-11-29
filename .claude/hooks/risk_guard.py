#!/usr/bin/env python3
"""
PreToolUse 훅 — paper MCP 도구 호출 직전에 위험 한도를 검사한다.

막는 것 (exit 2 + 이유를 Claude 에게 전달, journal/blocked.jsonl 에 기록):
  · 매매 이유(note)가 없는 주문·환전  ← 보고서에 "왜 샀는지"가 남도록
  · state/HALT 파일이 있으면 모든 주문·환전
  · 선물 주문/선물 지갑 이체 (risk.json allow_futures=false), 한도 초과 레버리지
  · 주문 금액 > max_order_krw 또는 총자산의 max_order_pct_of_equity %
  · 손실이 halt_loss_pct 이상일 때 매수
  · 하루 주문 수 > max_orders_per_day
  · dryRun 견적 없이 바로 하는 환전, max_convert_krw 초과 환전
  · 보유 수량보다 많이 파는 매도(=공매도) — 토큰으로 보유를 확인할 수 있을 때
  · 장이 닫힌 시장, 120초 넘게 멈춘 시세 (서버가 어차피 거부)
  · 잔고 부족 (수수료·슬리피지 포함, 환전 중인 돈은 제외)
  · 최근 30분 동안 서버에서 2번 거부된 똑같은 주문 (같은 실수 반복 방지)
조회(get_* 등)와 dryRun 은 그냥 통과. 가격·총자산을 못 가져오면 fail_closed 설정에 따라 매수를 막는다.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (BLOCKED_LOG, CCY, ROOT, TRADES_LOG, ORDERS_LOG, append_jsonl, classify,  # noqa: E402
                    fetch, find_positions, find_records, fx_rates, load_risk, market_of, now_kst, read_jsonl)

RISK = load_risk()
MIN_NOTE = 8
REPEAT_LIMIT = 2          # 똑같은 주문이 서버에서 이만큼 거부되면 잠시 막는다
REPEAT_WINDOW_MIN = 30   # 이유는 최소 8글자 ("모멘텀 상위 3위, 20일선 위" 정도)
_ctx: dict = {}


def deny(reason: str):
    cutoff = (now_kst() - dt.timedelta(minutes=REPEAT_WINDOW_MIN)).isoformat()
    same = sum(1 for b in read_jsonl(BLOCKED_LOG) if b.get("ts", "") >= cutoff
               and b.get("reason", "")[:30] == reason[:30] and order_key(b.get("input", {})) == order_key(_ctx.get("input", {})))
    if same:
        reason += f" (같은 이유로 {same + 1}번째 차단 — 원인을 먼저 해결하세요)"
    append_jsonl(BLOCKED_LOG, {"ts": now_kst().isoformat(timespec="seconds"),
                               "tool": _ctx.get("tool", "").split("__")[-1],
                               "input": _ctx.get("input", {}), "reason": reason})
    print(f"[risk_guard] 차단: {reason}", file=sys.stderr)
    sys.exit(2)


def orders_today() -> int:
    today = now_kst().date().isoformat()
    return sum(1 for r in read_jsonl(TRADES_LOG) if r.get("ts", "").startswith(today))


def _num(v):
    try:
        f = float(v)
        return int(f) if f.is_integer() else round(f, 10)
    except (TypeError, ValueError):
        return None


def order_key(i: dict) -> tuple:
    """같은 주문인지 판단하는 열쇠: 종목·방향·수량 (환전은 통화쌍·금액)."""
    if i.get("from") or i.get("to"):
        return ("convert", str(i.get("from") or "").upper(), str(i.get("to") or "").upper(), _num(i.get("amount")))
    return ("order", str(i.get("symbol") or ""), str(i.get("side") or "").lower(), _num(i.get("qty")))


def server_rejections(inp: dict) -> int:
    """똑같은 주문이 최근 서버에서 거부된 횟수 (훅이 막은 건 서버에 안 갔으니 세지 않는다)."""
    cutoff = (now_kst() - dt.timedelta(minutes=REPEAT_WINDOW_MIN)).isoformat()
    key = order_key(inp)
    return sum(1 for t in read_jsonl(TRADES_LOG)
               if t.get("status") == "거부" and t.get("ts", "") >= cutoff and order_key(t) == key)


def quoted_recently(frm: str, to: str, minutes: int = 15) -> bool:
    cutoff = (now_kst() - dt.timedelta(minutes=minutes)).isoformat()
    return any(o.get("dryRun") and o.get("input", {}).get("from") == frm
               and o.get("input", {}).get("to") == to and o.get("ts", "") >= cutoff
               for o in read_jsonl(ORDERS_LOG))


def save_pre(ev, equity, loss_pct, px, ccy, fx):
    """주문 직전 상태를 남겨 두면 PostToolUse(order_log)가 장부에 붙인다."""
    pre = ROOT / "state" / "pre_order.json"
    pre.parent.mkdir(exist_ok=True)
    pre.write_text(json.dumps({"tool_use_id": ev.get("tool_use_id"), "equity_krw": equity,
                               "loss_pct": round(loss_pct, 2), "quote_px": px, "ccy": ccy,
                               "fx": fx}, ensure_ascii=False))


def main():
    ev = json.load(sys.stdin)
    tool, inp = ev.get("tool_name", ""), ev.get("tool_input") or {}
    _ctx.update(tool=tool, input=inp)
    kind = classify(tool, inp)
    if kind in ("read", "unknown"):
        sys.exit(0)  # 조회는 통과, 모르는 도구는 일반 권한 확인 흐름에 맡김

    if (ROOT / "state" / "HALT").exists():
        deny("state/HALT 비상정지 중입니다. 주인이 파일을 지우기 전까지 주문·환전 금지.")

    repeats = server_rejections(inp)
    if repeats >= REPEAT_LIMIT:
        last = next((t.get("error", "") for t in reversed(read_jsonl(TRADES_LOG)) if t.get("status") == "거부"), "")
        deny(f"똑같은 주문이 최근 {REPEAT_WINDOW_MIN}분 동안 서버에서 {repeats}번 거부됐습니다 (마지막 이유: {last}). "
             "같은 주문을 다시 보내지 말고, 거부 이유를 해결한 뒤 조건(수량·시점·종목)을 바꾸세요.")

    note = str(inp.get("note", "")).strip()
    if kind in ("spot", "futures", "convert") and len(note) < MIN_NOTE:
        deny("주문 이유가 없습니다. note 필드에 근거를 적으세요 "
             "(예: \"모멘텀 3위·20일선 위, 주간 리밸런싱 신규 편입\"). 보고서에 그대로 남습니다.")

    if kind in ("futures", "futures_transfer"):
        if not RISK.get("allow_futures"):
            deny("선물은 risk.json 에서 금지되어 있습니다 (allow_futures=false).")
        lev = float(inp.get("leverage", 1))
        if lev > RISK.get("max_futures_leverage", 1):
            deny(f"레버리지 {lev}배는 한도 {RISK['max_futures_leverage']}배를 넘습니다.")

    if orders_today() >= RISK["max_orders_per_day"]:
        deny(f"오늘 주문 {RISK['max_orders_per_day']}건 한도에 도달했습니다. 내일 다시 하세요.")

    fail_closed = RISK.get("fail_closed", True)
    try:
        rules = fetch("/api/rules")
        fxr = fx_rates(rules)
    except Exception as e:  # noqa: BLE001
        if fail_closed:
            deny(f"환율을 가져오지 못해 위험 검사를 할 수 없습니다 ({e}). 잠시 후 다시 시도하세요.")
        sys.exit(0)

    equity, me = None, None
    nick = RISK.get("nickname")
    if nick:
        try:
            me = next((r for r in fetch("/api/leaderboard") if nick in (r["nickname"], r["id"])), None)
            equity = me["equityKrw"] if me else None
        except Exception:  # noqa: BLE001
            equity = None
    if equity is None and fail_closed:
        deny("총자산을 확인할 수 없습니다. risk.json 의 nickname 을 리더보드 이름으로 채우세요.")
    loss_pct = (1 - equity / RISK["start_equity_krw"]) * 100 if equity else 0.0

    if kind == "convert":
        frm, to = str(inp["from"]).upper(), str(inp["to"]).upper()
        amt_krw = float(inp["amount"]) * fxr.get(frm, 1.0)
        if amt_krw > RISK["max_convert_krw"]:
            deny(f"환전 {amt_krw:,.0f}원은 한도 {RISK['max_convert_krw']:,.0f}원을 넘습니다.")
        if loss_pct >= RISK["halt_loss_pct"] and frm == "KRW":
            deny(f"손실 {loss_pct:.1f}% — 정지 단계에서는 원화를 다른 통화로 바꾸지 않습니다.")
        have = (me or {}).get("wallets", {}).get(frm)
        if have is not None and float(inp["amount"]) > have + 1e-9:
            deny(f"{frm} 잔고 {have:,.2f} < 환전 금액 {float(inp['amount']):,.2f}. "
                 + (f"환전 중인 돈 {me.get('transitKrw', 0):,.0f}원은 도착 전이라 쓸 수 없습니다." if (me or {}).get("transitKrw") else ""))
        if not quoted_recently(inp["from"], inp["to"]):
            deny("환전 전에 같은 통화쌍으로 dryRun: true 견적을 먼저 받으세요 (15분 이내). 도착 시각을 확인해야 합니다.")
        save_pre(ev, equity, loss_pct, None, frm, fxr.get(frm))
        sys.exit(0)

    if kind == "futures_transfer":
        sys.exit(0)

    sym, side, qty = str(inp["symbol"]), str(inp["side"]).lower(), abs(float(inp["qty"]))
    try:
        if kind == "futures":
            px = next(m["mark"] for m in rules["futures"]["marks"] if m["symbol"] == sym)
            ccy = "USDT"
        else:
            q = next(q for q in fetch("/api/quotes") if q["symbol"] == sym)
            px = float(q["price"])
            mkt = q.get("market") or market_of(sym)
            ccy = CCY[mkt]
            minfo = rules.get("markets", {}).get(mkt, {})
            if minfo.get("open") is False:
                deny(f"{minfo.get('label', mkt)} 장이 닫혀 있습니다 (거래시간 {minfo.get('hours', '?')}). "
                     "장이 열린 뒤 다시 판단하세요.")
            stale_ms = rules.get("ledger", {}).get("quoteStaleMs", 120_000)
            if q.get("ts"):
                age = now_kst().timestamp() * 1000 - float(q["ts"])
                if age > stale_ms:
                    deny(f"{sym} 시세가 {age / 1000:.0f}초 전 것입니다 (한도 {stale_ms / 1000:.0f}초). "
                         "서버가 체결을 거부하니 시세가 갱신된 뒤 주문하세요.")
    except StopIteration:
        deny(f"{sym} 은(는) 서버 거래 종목이 아닙니다.")
    except Exception as e:  # noqa: BLE001
        if fail_closed and side in ("buy", "long"):
            deny(f"{sym} 시세를 가져오지 못했습니다 ({e}).")
        sys.exit(0)

    notional = qty * px * fxr[ccy]
    buying = side in ("buy", "long")

    if buying and kind == "spot" and me is not None:
        mk = rules.get("markets", {}).get(market_of(sym), {})
        need = qty * px * (1 + (mk.get("feeBps", 15) + mk.get("slipBps", 5)) / 1e4)
        have = me.get("wallets", {}).get(ccy, 0.0)
        if need > have + 1e-9:
            msg = f"{ccy} 잔고 {have:,.2f} < 필요 {need:,.2f} (수수료·슬리피지 포함)."
            if me.get("transitKrw"):
                msg += f" 환전 중인 돈 {me['transitKrw']:,.0f}원은 도착 전이라 쓸 수 없습니다 (get_rules 의 정산 시각 확인)."
            elif ccy != "KRW":
                msg += f" {ccy} 가 필요하면 먼저 환전 견적(dryRun)을 받고, 도착 시각을 계획에 넣으세요."
            deny(msg)

    reducing = False                                   # 11/30 시험에서 찾음: 숏 정리(선물 매수)를 새 매수로 보고 막음 → 정리는 허용
    if buying and kind == "futures":
        try:
            fut = fetch("/api/futures", auth=True)
            pq = sum(float(p.get("qty") or 0) for p in (fut.get("positions") or []) if p.get("symbol") == sym)
            reducing = pq < 0 and qty <= abs(pq) + 1e-9
        except Exception:  # noqa: BLE001
            reducing = False                           # 모르면 정리로 보지 않음 (원래대로 막음)
    if buying and not reducing and loss_pct >= RISK["halt_loss_pct"]:
        deny(f"손실 {loss_pct:.1f}% ≥ 정지선 {RISK['halt_loss_pct']}% — 매수 금지, 청산만 허용.")
    if notional > RISK["max_order_krw"]:
        deny(f"주문 금액 {notional:,.0f}원 > 1회 한도 {RISK['max_order_krw']:,.0f}원. 나눠서 주문하세요.")
    if equity and buying and notional / equity * 100 > RISK["max_order_pct_of_equity"]:
        deny(f"주문 금액이 총자산의 {notional / equity * 100:.1f}% — 한도 {RISK['max_order_pct_of_equity']}%.")

    if not buying and kind == "spot" and not RISK.get("allow_short"):
        try:
            held = sum(float(p.get("qty", 0)) for p in find_positions(fetch("/api/me", auth=True))
                       if p.get("symbol") == sym)
            if qty > held + 1e-9:
                deny(f"{sym} 보유 {held} < 매도 {qty} — 공매도는 금지되어 있습니다.")
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001
            pass  # 보유 확인이 안 되면 매도는 허용 (매도는 위험을 줄이는 방향)

    save_pre(ev, equity, loss_pct, px, ccy, fxr[ccy])
    sys.exit(0)


if __name__ == "__main__":
    main()
