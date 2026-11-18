#!/usr/bin/env python3
"""
PostToolUse 훅 — 주문·환전이 끝날 때마다 자동으로 장부를 쓴다. (Claude 가 기록을 잊어도 남는다)

  journal/orders.jsonl          도구 호출 원본 (dryRun 견적 포함, 응답 포함)
  journal/trades.jsonl          매수·매도·환전 장부 — 최종 보고서의 원천
  journal/trades/YYYY-MM-DD.md  사람이 읽는 날짜별 거래 표 (이유 포함)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (CCY, FEE_BPS, JOURNAL, ORDERS_LOG, ROOT, TRADES_LOG, append_jsonl,  # noqa: E402
                    classify, dig, fetch, fx_rates, market_of, now_kst, parse_response)

SIDE_KO = {"buy": "매수", "sell": "매도", "long": "롱", "short": "숏"}
FX_SPREAD = {("KRW", "USD"): 0.009, ("USD", "KRW"): 0.009, ("USD", "USDT"): 0.0015, ("USDT", "USD"): 0.0015,
             ("KRW", "USDT"): 0.0105, ("USDT", "KRW"): 0.0105}


def name_and_market(sym: str):
    try:
        q = next(q for q in fetch("/api/quotes") if q["symbol"] == sym)
        return q.get("name", sym), q.get("market") or market_of(sym), float(q["price"])
    except Exception:  # noqa: BLE001
        return sym, market_of(sym), None


def fmt_px(v, ccy: str) -> str:
    if v is None:
        return "?"
    if ccy == "KRW":
        return f"{v:,.0f}"
    return f"{v:,.2f}" if v >= 1 else f"{v:.6g}"


def day_table(rec: dict):
    d = rec["ts"][:10]
    p = JOURNAL / "trades" / f"{d}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(f"# {d} 거래 기록 (자동)\n\n| 시각 | 구분 | 종목 | 수량 | 체결가 | 금액(원) | 이유 | 상태 |\n"
                     "|---|---|---|---:|---:|---:|---|---|\n", encoding="utf-8")
    t = rec["ts"][11:16]
    note = rec.get("note", "").replace("|", "/")
    if rec["kind"] == "convert":
        row = (f"| {t} | 환전 | {rec['from']}→{rec['to']} | {rec['amount']:,.2f} {rec['from']} | – | "
               f"{rec['amount_krw']:,.0f} | {note} | {rec['status']} |")
    else:
        px = fmt_px(rec.get("price"), rec["ccy"])
        est = "" if rec.get("price_source") == "fill" else " (추정)"
        row = (f"| {t} | {SIDE_KO.get(rec['side'], rec['side'])} | {rec['name']}({rec['symbol']}) | "
               f"{rec['qty']:g} | {px} {rec['ccy']}{est} | {rec.get('amount_krw') or 0:,.0f} | {note} | {rec['status']} |")
    with p.open("a", encoding="utf-8") as f:
        f.write(row + "\n")


def main():
    ev = json.load(sys.stdin)
    tool = ev.get("tool_name", "")
    inp = ev.get("tool_input") or {}
    kind = classify(tool, inp)
    short = tool.split("__")[-1]
    ts = now_kst().isoformat(timespec="seconds")
    resp = parse_response(ev.get("tool_response"))
    text = json.dumps(resp, ensure_ascii=False)[:2000]

    if kind == "unknown" or (kind == "read" and not inp.get("dryRun") and "nickname" not in short):
        sys.exit(0)
    append_jsonl(ORDERS_LOG, {"ts": ts, "tool": short, "input": inp, "dryRun": bool(inp.get("dryRun")),
                              "response": text})
    if kind not in ("spot", "futures", "convert"):
        sys.exit(0)

    err = dig(resp, "error", "message") if isinstance(resp, dict) and ("error" in resp or resp.get("ok") is False) else None
    status = "거부" if err else "체결"

    pre = {}
    pre_p = ROOT / "state" / "pre_order.json"
    if pre_p.exists():
        try:
            pre = json.loads(pre_p.read_text())
        except ValueError:
            pre = {}
        if pre.get("tool_use_id") and pre.get("tool_use_id") != ev.get("tool_use_id"):
            pre = {}  # 다른 주문의 기록 — 쓰지 않는다

    try:
        fxr = fx_rates(fetch("/api/rules"))
    except Exception:  # noqa: BLE001
        fxr = {"KRW": 1.0, "USD": pre.get("fx"), "USDT": pre.get("fx")}

    rec = {"ts": ts, "kind": kind, "tool": short, "note": str(inp.get("note", "")).strip(), "status": status,
           "order_id": dig(resp, "orderId", "fillId", "id"), "equity_before_krw": pre.get("equity_krw"),
           "loss_pct_before": pre.get("loss_pct")}
    if err:
        rec["error"] = str(err)[:300]

    if kind == "convert":
        frm, to = str(inp["from"]).upper(), str(inp["to"]).upper()
        amt = float(inp["amount"])
        amt_krw = amt * (fxr.get(frm) or 1.0)
        rec.update({"from": frm, "to": to, "amount": amt, "amount_krw": round(amt_krw),
                    "fee_krw_est": round(amt_krw * FX_SPREAD.get((frm, to), 0.0)),
                    "received": dig(resp, "received", "toAmount", "amountOut"),
                    "settles_at": dig(resp, "settlesAtKst", "settlesAt")})
    else:
        sym, side, qty = str(inp["symbol"]), str(inp["side"]).lower(), abs(float(inp["qty"]))
        name, market, live_px = name_and_market(sym)
        fill = dig(resp, "fillPrice", "avgPrice", "executedPrice", "price")
        price = float(fill) if fill is not None else (pre.get("quote_px") or live_px)
        ccy = CCY.get(market, "KRW")
        rate = fxr.get(ccy) or 1.0
        amount = qty * price if price else None
        fee = dig(resp, "fee", "commission")
        rec.update({"symbol": sym, "name": name, "market": market, "side": side, "qty": qty,
                    "price": price, "price_source": "fill" if fill is not None else "quote",
                    "ccy": ccy, "amount": amount, "amount_krw": round(amount * rate) if amount else None,
                    "fee_krw_est": round(float(fee) * rate) if fee is not None else
                    (round(amount * rate * FEE_BPS[market] / 1e4) if amount else None)})
        if "leverage" in inp:
            rec["leverage"] = inp["leverage"]

    append_jsonl(TRADES_LOG, rec)
    day_table(rec)
    if pre_p.exists():
        pre_p.unlink()
    sys.exit(0)


if __name__ == "__main__":
    main()
