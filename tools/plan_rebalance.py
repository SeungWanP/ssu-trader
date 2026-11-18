"""
코스피 바구니 리밸런싱 계획 (주문은 하지 않음 — 계획만 만든다).

  python tools/plan_rebalance.py --equity 100000000 --portfolio state/portfolio.json

입력
  state/screen_latest.json : screen_kospi.py 결과
  --portfolio              : get_portfolio 응답을 저장한 JSON (보유 종목·수량)
  --equity                 : 원화 총자산
규칙 (CLAUDE.md 스탠스)
  · 손실 단계: 정상 65% / 방어 32.5% / 정지 0% 를 코스피에 배정
  · 기존 보유가 필터 통과 상위 2N 안이고 20일선 위면 계속 보유 (불필요한 교체 줄이기)
  · 목표와 차이가 max(50만원, 총자산 1%) 미만이면 거래 생략
  · 1회 주문 한도(risk.json)를 넘으면 나눠서 주문
출력: 표 + state/rebalance_plan.json (매도 먼저, 매수 나중)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from api_client import find_records  # noqa: E402
from cost_model import load as load_costs, spot_breakeven  # noqa: E402

COST = 0.0015 + 0.0005  # 코스피 수수료 + 슬리피지 (편도)


def live_prices() -> dict[str, float]:
    try:
        with urllib.request.urlopen("https://ssu-vibecoding-pnl-rank.lazzy.chat/api/quotes", timeout=10) as r:
            return {q["symbol"]: float(q["price"]) for q in json.loads(r.read())}
    except Exception:  # noqa: BLE001
        return {}


def holdings(path: Path | None) -> dict[str, float]:
    if not path or not path.exists():
        return {}
    out: dict[str, float] = {}
    for p in find_records(json.loads(path.read_text())):
        sym = str(p["symbol"])
        if sym.isdigit() and len(sym) == 6:
            q = next((float(p[k]) for k in ("qty", "quantity", "amount") if k in p), 0.0)
            out[sym] = out.get(sym, 0.0) + q
    return {k: v for k, v in out.items() if v > 0}


def plan(screen: dict, held: dict[str, float], equity: float, prices: dict[str, float],
         risk: dict, top: int, normal_weight: float = 0.65) -> dict:
    loss = (1 - equity / risk["start_equity_krw"]) * 100
    if loss >= risk["halt_loss_pct"]:
        stage, w = "정지", 0.0
    elif loss >= risk["defensive_loss_pct"]:
        stage, w = "방어", normal_weight / 2
    else:
        stage, w = "정상", normal_weight

    names = {**screen.get("names", {}), **{p["symbol"]: p["name"] for p in screen["picks"]}}
    px = dict(screen.get("last_close", {}))
    px.update({p["symbol"]: p["close"] for p in screen["picks"]})
    px.update(prices)  # 실시간 시세가 있으면 우선
    buffer = set(screen["ranked_ok"][: 2 * top])
    weak = set(screen["below_ma20"])

    keep = [s for s in held if s in buffer and s not in weak] if w > 0 else []
    targets = list(keep)
    for p in screen["picks"]:
        if len(targets) >= top or w == 0:
            break
        if p["symbol"] not in targets:
            targets.append(p["symbol"])

    per_name = equity * w / max(len(targets), 1) if targets else 0
    min_trade = max(500_000, equity * 0.01)
    cap = risk["max_order_krw"] * 0.95
    orders, rows = [], []

    be = spot_breakeven(load_costs(), "kospi", "KRW")["breakeven_pct"]
    rank = {s: i for i, s in enumerate(screen["ranked_ok"], 1)}
    score = {p["symbol"]: p["score"] for p in screen["picks"]}

    def reason(sym, why):
        """주문 note 에 그대로 넣을 이유 문장 (보고서에 실린다)."""
        r = rank.get(sym)
        tag = (f"모멘텀 {r}위" + (f"(점수 {score[sym]:.2f})" if sym in score else "")) if r else "필터 탈락"
        return f"[{stage}·{screen['asof']} 스크린] {tag} — {why}"

    def add(sym, side, qty, why):
        p = px[sym]
        n = max(1, math.ceil(qty * p / cap))
        base = qty // n
        for i in range(n):
            q = base + (1 if i < qty - base * n else 0)
            if q > 0:
                orders.append({"symbol": sym, "side": side, "qty": int(q),
                               "est_krw": round(q * p), "why": why,
                               "note": reason(sym, why) + (f" · 본전 +{be:.2f}%" if side == "buy" else "")
                               + (f" ({i+1}/{n}회 분할)" if n > 1 else "")})

    for sym, q in held.items():
        if sym not in targets:
            if sym not in px:
                rows.append((sym, "?", q, 0, "시세 없음 — 직접 확인"))
                continue
            why = ("정지 단계 전량 현금화" if w == 0 else
                   "20일선 이탈로 교체" if sym in weak else f"상위 {2 * top}위 밖으로 밀려 교체")
            add(sym, "sell", int(q), why)
            rows.append((sym, names.get(sym, ""), q, 0, f"전량 매도 ({why})"))
    for sym in targets:
        p = px[sym]
        cur = held.get(sym, 0) * p
        delta = per_name - cur
        tgt_q = int(per_name // p)
        if abs(delta) < min_trade:
            rows.append((sym, names.get(sym, ""), held.get(sym, 0), tgt_q, "유지 (차이 작음)"))
            continue
        dq = tgt_q - int(held.get(sym, 0))
        if dq == 0:
            continue
        why = ("20일선 위·상승 추세, 신규 편입" if sym not in held else
               "목표 비중까지 추가 매수" if dq > 0 else
               "방어 단계 비중 축소" if stage == "방어" else "목표 비중 초과분 매도")
        add(sym, "buy" if dq > 0 else "sell", abs(dq), why)
        rows.append((sym, names.get(sym, ""), held.get(sym, 0), tgt_q, "매수" if dq > 0 else "일부 매도"))

    orders.sort(key=lambda o: o["side"] != "sell")  # 매도 먼저 → 현금 확보 후 매수
    turnover = sum(o["est_krw"] for o in orders)
    return {"stage": stage, "loss_pct": round(loss, 2), "kospi_weight": w, "targets": targets,
            "per_name_krw": round(per_name), "orders": orders, "rows": rows,
            "turnover_krw": turnover, "est_cost_krw": round(turnover * COST),
            "screen_asof": screen["asof"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--equity", type=float, required=True)
    ap.add_argument("--portfolio", type=Path)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--weight", type=float, default=0.65, help="정상 단계 코스피 비중")
    a = ap.parse_args()

    screen = json.loads((ROOT / "state" / "screen_latest.json").read_text())
    risk = json.loads((ROOT / "risk.json").read_text())
    res = plan(screen, holdings(a.portfolio), a.equity, live_prices(), risk, a.top, a.weight)

    print(f"손실 단계: {res['stage']} (손실 {res['loss_pct']}%) · 코스피 비중 {res['kospi_weight']*100:.1f}% "
          f"· 종목당 {res['per_name_krw']:,}원 · 스크린 기준일 {res['screen_asof']}")
    for sym, nm, h, t, note in res["rows"]:
        print(f"  {sym} {nm[:12]:<12} 보유 {h:>6g} → 목표 {t:>6}  {note}")
    print(f"\n주문 {len(res['orders'])}건 (매도 먼저)")
    for o in res["orders"]:
        print(f"  {o['side']:<4} {o['symbol']} {o['qty']:>6}주  약 {o['est_krw']:>12,}원  note: {o['note']}")
    print(f"총 거래 {res['turnover_krw']:,}원 · 예상 비용 {res['est_cost_krw']:,}원")
    out = ROOT / "state" / "rebalance_plan.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2))
    print(f"→ {out.relative_to(ROOT)} 저장")


if __name__ == "__main__":
    main()
