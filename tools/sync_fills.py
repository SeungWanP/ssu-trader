"""
장부의 '추정' 체결가를 서버 공개 체결 피드(/api/recent-fills)의 실제 체결가로 바꾼다.
주문 응답에 체결가가 없을 때를 대비한 보정. /tick 마다 실행하면 피드에서 밀려나기 전에 잡는다.

  python tools/sync_fills.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".claude" / "hooks"))
from common import TRADES_LOG, fetch, load_risk, read_jsonl  # noqa: E402

WINDOW_S = 180


def main():
    nick = load_risk().get("nickname")
    rows = read_jsonl(TRADES_LOG)
    todo = [r for r in rows if r.get("kind") == "spot" and r.get("price_source") != "fill"
            and r.get("status") == "체결"]
    if not todo:
        print("보정할 거래 없음")
        return
    feed = fetch("/api/recent-fills?limit=500").get("fills", [])
    mine = [f for f in feed if f.get("nickname") == nick and f.get("kind", "spot") == "spot"]
    used, fixed = set(), 0
    for r in todo:
        t = dt.datetime.fromisoformat(r["ts"]).timestamp() * 1000
        for i, f in enumerate(mine):
            if i in used or f["symbol"] != r["symbol"] or f["side"] != r["side"]:
                continue
            if abs(float(f["qty"]) - r["qty"]) > 1e-9 or abs(f["ts"] - t) > WINDOW_S * 1000:
                continue
            used.add(i)
            rate = (r["amount_krw"] / r["amount"]) if r.get("amount") else 1.0
            r["price"] = float(f["price"])
            r["amount"] = r["qty"] * r["price"]
            r["amount_krw"] = round(r["amount"] * rate)
            r["price_source"] = "fill"
            fixed += 1
            break
    tmp = TRADES_LOG.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(TRADES_LOG)
    left = len(todo) - fixed
    print(f"체결가 보정 {fixed}건" + (f" · 아직 추정 {left}건 (피드에서 못 찾음)" if left else ""))


if __name__ == "__main__":
    main()
