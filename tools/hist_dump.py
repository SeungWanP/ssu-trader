"""서버 거래 기록(/api/history)에서 11/30 15:00~15:20 선물 체결을 읽어 장부(journal/trades.jsonl)에 빠진 것을 채운다 (사고 16).
  python tools/hist_dump.py           보기만
  python tools/hist_dump.py --write   빠진 매도를 장부에 '서버 기록 보충'으로 추가"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KST = dt.timezone(dt.timedelta(hours=9))


def main() -> int:
    raw = None
    for path in ("/api/history", "/api/me/history", "/api/history?limit=2000"):
        try:
            raw = api.get(path)
            print(f"- {path} 읽음, 최상위: {list(raw.keys()) if isinstance(raw, dict) else type(raw).__name__}")
            break
        except Exception as e:  # noqa: BLE001
            print(f"- {path} 실패: {type(e).__name__} {getattr(e, 'status', '')}")
    if raw is None:
        return 1
    items = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, list):
                print(f"  {k}: {len(v)}건, 첫 줄 키 {list(v[0].keys()) if v else []}")
                for x in v:
                    if isinstance(x, dict):
                        items.append({**x, "_list": k})
    else:
        items = raw
    def ts(x):
        t = x.get("ts") or x.get("time") or x.get("createdAt") or x.get("at")
        if isinstance(t, (int, float)):
            return dt.datetime.fromtimestamp(t / 1000, KST)
        try:
            return dt.datetime.fromisoformat(str(t).replace("Z", "+00:00")).astimezone(KST)
        except ValueError:
            return None
    win = [x for x in items if "BTCUSDT.P" in json.dumps(x) and ts(x) and
           dt.datetime(2026, 11, 30, 14, 59, tzinfo=KST) <= ts(x) <= dt.datetime(2026, 11, 30, 15, 25, tzinfo=KST)]
    print(f"- 15:00~15:25 선물 기록 {len(win)}건")
    if win:
        print("  예:", json.dumps(win[0], ensure_ascii=False)[:500])
    sells = [x for x in win if str(x.get("side", "")).lower() == "sell"]
    buys = [x for x in win if str(x.get("side", "")).lower() == "buy"]
    def num(x, *ks):
        for k in ks:
            if x.get(k) is not None:
                try:
                    return float(x[k])
                except (TypeError, ValueError):
                    pass
        return 0.0
    for name, g in (("매수", buys), ("매도", sells)):
        q = sum(num(x, "qty") for x in g)
        px = sum(num(x, "price", "fillPrice") * num(x, "qty") for x in g) / q if q else 0
        fee = sum(num(x, "fee", "feeUsdt", "commission") for x in g)
        print(f"- {name} {len(g)}건 · {q:.3f} BTC · 평균 {px:,.1f} · 수수료 합 {fee:,.2f}")
    # 오늘 선물 전체 수수료·펀딩 (서버 기준)
    today = [x for x in items if ts(x) and ts(x).date() == dt.date(2026, 11, 30)]
    print(f"- 11/30 기록 {len(today)}건 · 종류 {sorted({x.get('_list', '') + ':' + str(x.get('type', x.get('kind', ''))) for x in today})}")
    if "--write" in sys.argv and sells:
        led = ROOT / "journal" / "trades.jsonl"
        have = {json.loads(ln).get("order_id") for ln in led.read_text(encoding="utf-8").splitlines() if ln.strip()}
        n = 0
        with led.open("a", encoding="utf-8") as f:
            for x in sells:
                oid = x.get("id") or x.get("orderId")
                if oid in have:
                    continue
                rec = {"ts": ts(x).isoformat(timespec="seconds"), "kind": "futures", "tool": "futures_order", "status": "체결",
                       "order_id": oid, "symbol": "BTCUSDT.P", "market": "futures", "side": "sell", "qty": num(x, "qty"),
                       "price": num(x, "price", "fillPrice"), "price_source": "server_history", "ccy": "USDT",
                       "note": "[사고 16 · 서버 기록 보충] 롱 진입 중 동시에 돈 rival-check 가 옛 정리 표시를 보고 판 주문 (실행 취소로 장부 저장 안 됨)",
                       "fee_usdt": num(x, "fee", "feeUsdt", "commission"), "leverage": 10}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                n += 1
        print(f"- 장부에 {n}건 보충")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
