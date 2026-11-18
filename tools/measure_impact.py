"""
금액 충격 슬리피지 재기 — 장부(journal/trades.jsonl)만으로.
같은 종목·같은 방향·같은 분(minute)에 나눠 낸 주문은 시세가 같고 수량만 1주쯤 다르다.
그 체결가 차이 ÷ 금액 차이 = 금액 1백만원당 추가 슬리피지(bp). 서버 규칙(get_rules)엔 고정 slipBps 만 있고 충격 공식이 없어서 직접 잰다.
  python tools/measure_impact.py [날짜 YYYY-MM-DD]
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pairs(rows: list[dict]) -> list[tuple]:
    g = defaultdict(list)
    for r in rows:
        if r.get("status") == "체결" and r.get("price_source") == "fill" and r.get("kind") == "spot":
            g[(r["symbol"], r["side"], r["ts"][:16])].append(r)
    out = []
    for (sym, side, _), v in g.items():
        for a in v:
            for b in v:
                if a["qty"] > b["qty"] and abs(a["price"] - b["price"]) / b["price"] < 5e-5:   # 같은 시세에서 낸 것만
                    sgn = 1 if side == "buy" else -1
                    dbps = sgn * (a["price"] - b["price"]) / b["price"] * 1e4
                    dm = (a["qty"] * a["price"] - b["qty"] * b["price"]) / 1e6
                    out.append((sym, side, dbps / dm, a["qty"] * a["price"]))
    return out


if __name__ == "__main__":
    day = sys.argv[1] if len(sys.argv) > 1 else ""
    rows = [json.loads(x) for x in (ROOT / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    rows = [r for r in rows if r.get("ts", "").startswith(day)]
    ps = pairs(rows)
    if not ps:
        sys.exit("비교할 분할 주문 쌍이 없습니다.")
    k = statistics.median(p[2] for p in ps)
    print(f"분할 주문 쌍 {len(ps)}개 · 금액 1백만원당 추가 슬리피지 중앙값 {k:.4f}bp (범위 {min(p[2] for p in ps):.4f}~{max(p[2] for p in ps):.4f})")
    for size in (5e7, 1e8, 2.5e8, 1e9):
        print(f"  주문 {size/1e8:>4.1f}억 → 충격 약 {k * size / 1e6:.1f}bp ({k * size / 1e6 / 100:.3f}%)  + 고정 수수료·슬리피지")
