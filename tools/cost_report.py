"""대회 전체 거래 비용 정리 (읽기만) — 장부(journal/trades.jsonl) × 서버 규칙(state/rules.json).
비용 = 수수료 + 고정 슬리피지 + 금액충격(1억당 3bp) · 환전 = 다리별 스프레드. 장부에 빠진 사고 16 매도(139.698 BTC)는 서버 포지션 차이로 추가.
  python tools/cost_report.py > report/cost_ledger_2026-11-30.md"""
from __future__ import annotations

import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = json.loads((ROOT / "state" / "rules.json").read_text(encoding="utf-8"))
MK = R["markets"]
FUT = R["futures"]
CONV_BPS = {("KRW", "USDT"): 105, ("USDT", "KRW"): 105, ("KRW", "USD"): 90, ("USD", "KRW"): 90, ("USD", "USDT"): 15, ("USDT", "USD"): 15}


def cost(r: dict) -> tuple[float, float]:
    """(수수료, 슬리피지+충격) 원화."""
    a = abs(float(r.get("amount_krw") or 0))
    if r.get("kind") == "convert":
        bps = CONV_BPS.get((r.get("from"), r.get("to")), 105)
        return 0.0, a * bps / 1e4
    imp = min(3 * a / r.get("_n", 1) / 1e8, 300)            # 충격은 주문 한 건 크기로
    if r.get("kind") == "futures":
        return a * FUT["takerBps"] / 1e4, a * (FUT["slipBps"] + imp) / 1e4
    m = MK.get(r.get("market") or "kospi", MK["kospi"])
    return a * m["feeBps"] / 1e4, a * (m["slipBps"] + imp) / 1e4


def phase(r: dict) -> str:
    n, t = r.get("note") or "", r["ts"]
    if "사고 16" in n:
        return "11/30 15:10 사고 16 (동시 실행 매도)"
    if r.get("kind") == "convert":
        return "환전 (원화↔USDT)"
    if r.get("kind") == "spot":
        return "코스피 (규칙·팀 매도)"
    d = t[5:10]
    if t < "2026-11-24T18":
        return "선물 11/17~11/24 (규칙 2배 롱)"
    if t < "2026-11-26":
        return "선물 11/24~25 키우기 (주인 결정 3배)"
    if t < "2026-11-28T22":
        return "선물 11/26 3배 몫 정리 (팀 결정)"
    if t < "2026-11-29T23":
        return "선물 11/28 롱→숏 25배 (주인 결정)"
    if t < "2026-11-30T03":
        return "선물 11/29 23:30 200% 다시 잡기 (주인)"
    if t < "2026-11-30T04:30":
        return "선물 11/30 04:09 숏 3배 (주인 지시)"
    if t < "2026-11-30T06":
        return "선물 11/30 04:38 숏 5.7배 (위임)"
    if t < "2026-11-30T08":
        return "선물 11/30 06:39 교수님 추월 정리 (자동)"
    if t < "2026-11-30T15:30":
        return "선물 11/30 15:04 롱 3배 다시 들어가기 (위임)"
    return f"선물 {d}"


def main() -> int:
    rows = [json.loads(ln) for ln in (ROOT / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if r.get("status") == "체결"]
    # 사고 16: 장부에 없는 매도 139.698 BTC (서버 포지션 366.328 → 226.63), 값은 15:10~15:15 평균가 추정 60,000·USDT 1,328원
    miss_q = 366.328 - 226.63
    rows.append({"ts": "2026-11-30T15:12:00+09:00", "kind": "futures", "side": "sell", "qty": miss_q,
                 "amount_krw": miss_q * 60000 * 1328, "note": "사고 16 (장부 밖, 추정)", "_n": 106})
    g = collections.defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    for r in rows:
        f, s = cost(r)
        k = phase(r)
        g[k][0] += r.get("_n", 1)
        g[k][1] += abs(float(r.get("amount_krw") or 0))
        g[k][2] += f
        g[k][3] += s
    print("# 거래 비용 정리 — 11/10~11/30 (tools/cost_report.py, 15:30 기준)\n")
    print("비용 = 수수료 + 고정 슬리피지 + 금액충격(주문 1억당 3bp) — 서버 규칙(state/rules.json) 그대로 장부 금액에 곱한 값. 환전은 다리별 스프레드(원화↔USDT 1.05%).")
    print("펀딩비는 따로(서버 기록 일부만 남아 아래 별도). 총자산 100억 대비 %p.\n")
    print("| 구간 | 건수 | 거래 금액 | 수수료 | 슬리피지·충격 | 합계 | %p |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    tot = [0, 0.0, 0.0, 0.0]
    for k in sorted(g, key=lambda k: min(r["ts"] for r in rows if phase(r) == k)):
        n, a, f, s = g[k]
        tot = [tot[0] + n, tot[1] + a, tot[2] + f, tot[3] + s]
        print(f"| {k} | {n} | {a/1e8:,.1f}억 | {f/1e4:,.0f}만 | {s/1e4:,.0f}만 | **{(f+s)/1e4:,.0f}만** | {(f+s)/1e8:.2f} |")
    print(f"| **합계** | {tot[0]} | {tot[1]/1e8:,.1f}억 | {tot[2]/1e4:,.0f}만 | {tot[3]/1e4:,.0f}만 | **{(tot[2]+tot[3])/1e4:,.0f}만** | **{(tot[2]+tot[3])/1e8:.2f}** |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
