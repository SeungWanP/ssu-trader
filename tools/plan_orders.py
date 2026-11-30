"""
자동 조종기 판단(state/strategy_state.json) → 실제 주문 목록. 주문은 하지 않는다.

  python tools/plan_orders.py --equity 100000000 --portfolio state/portfolio.json

백테스트와 같은 규칙
  · 리밸런싱 날: 목표 종목에 (주식 비중 × 총자산 ÷ 종목 수) 씩. 목표에 없는 보유는 전량 매도.
    목표와 차이가 총자산의 0.2% 이하면 거래하지 않음.
  · 리밸런싱 아닌 날: 20일선 이탈 매도 규칙(exit20)이 켜진 단계면, 보유 중 전일 종가 < 20일선 종목만 매도.
  · 매도 먼저, 매수 나중. 1회 주문 한도(risk.json)를 넘으면 나눠서.
  · 코스피 몫은 총자산 × sleeves.kospi(지금 55%) 안에서 위 비중을 적용한다.
  · 비트코인 몫(sleeves.btc): 목표 20% ↔ 0%. 신호가 바뀌면 바로, 보유 중 비중이 ±5%p 넘게 벗어나면 주간 리밸런싱 날 맞춘다.
    USDT 가 모자라면 KRW→USDT 환전(dryRun 먼저) 단계를 앞에 넣는다. 판 돈은 USDT 로 둔다.
출력: state/order_plan.json — 각 주문에 그대로 쓸 note(이유) 포함.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
from common import fetch, find_positions, fx_rates  # noqa: E402

BASE = "https://ssu-vibecoding-pnl-rank.lazzy.chat"


def live_prices() -> dict[str, float]:
    try:
        return {q["symbol"]: float(q["price"]) for q in fetch("/api/quotes") if q.get("market") in ("kospi", "crypto")}
    except Exception:  # noqa: BLE001
        return {}


def holdings(path: Path | None) -> dict[str, float]:
    if not path or not path.exists():
        return {}
    out: dict[str, float] = {}
    for p in find_positions(json.loads(path.read_text(encoding="utf-8"))):
        sym = str(p["symbol"])
        if sym.isdigit() and len(sym) == 6:
            q = next((float(p[k]) for k in ("qty", "quantity", "amount") if k in p), 0.0)
            out[sym] = out.get(sym, 0.0) + q
    return {k: v for k, v in out.items() if v > 0}


def coin_qty(path: Path | None, sym: str) -> float:
    if not path or not path.exists():
        return 0.0
    return sum(next((float(p[k]) for k in ("qty", "quantity", "amount") if k in p), 0.0)
               for p in find_positions(json.loads(path.read_text(encoding="utf-8"))) if str(p["symbol"]) == sym)


def wallets(path: Path | None) -> dict:
    """get_portfolio 응답 어디에 있든 {'KRW':…, 'USDT':…} 지갑을 찾는다."""
    if not path or not path.exists():
        return {}

    def walk(o):
        if isinstance(o, dict):
            w = o.get("wallets")
            if isinstance(w, dict):
                return {k.upper(): float(v.get("available", v.get("amount", 0)) if isinstance(v, dict) else v) for k, v in w.items()}
            for v in o.values():
                r = walk(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r:
                    return r
        return {}
    return walk(json.loads(path.read_text(encoding="utf-8")))


def floor_step(x: float, step: float = 1e-5) -> float:
    return round(math.floor(x / step + 1e-9) * step, 8)


def plan_btc(b: dict, qty: float, usdt: float, equity: float, px: float | None, krw_per_usdt: float | None,
             rebalance_day: bool, max_order: float, max_convert: float) -> tuple[list, list]:
    """비트코인 몫 주문. 돌려주는 것: (단계 목록, 건너뛴 이유)."""
    steps, skipped = [], []
    tw = b.get("target_weight")
    if tw is None:
        return steps, ["BTC: 오늘 판단 없음 (시세 실패) — 거래 안 함"]
    if not px or not krw_per_usdt:
        return steps, ["BTC: 시세·환율 없음 — 거래 안 함"]
    sym = b.get("symbol", "BTCUSDT")
    tag = f"[BTC·{b.get('asof')}]"
    sig = (f"종가 {b['close']:,.0f} {'>' if b['on'] else '≤'} {b['ma_n']}일선 {b['ma']:,.0f} ({b['dist']*100:+.1f}%)"
           if b.get("ok") else "어제 판단 유지")
    cur = qty * px * krw_per_usdt
    tgt = tw * equity
    diff = tgt - cur
    band = b.get("band", 0.05) * equity
    minT = 0.002 * equity
    if abs(diff) <= minT:
        return steps, skipped
    entering_or_exiting = (tw == 0 and cur > minT) or (tw > 0 and cur < 0.5 * tgt)
    drift = abs(diff) > band
    if not (entering_or_exiting or (drift and rebalance_day)):
        if drift:
            skipped.append(f"BTC: 비중 {cur/equity*100:.1f}% (목표 {tw*100:.0f}%) — 다음 주간 리밸런싱 날 맞춤")
        return steps, skipped
    cap = max_order * 0.95
    if diff < 0:                                   # 팔기
        sell = qty if tw == 0 else floor_step(-diff / krw_per_usdt / px)
        why = (f"{sig} → 비트코인 몫 0% (판 돈은 USDT 로 보관)" if tw == 0
               else f"{sig} · 비중 {cur/equity*100:.1f}% > 목표 {tw*100:.0f}% — 비중 맞춤")
        n = max(1, math.ceil(sell * px * krw_per_usdt / cap))
        for i in range(n):
            q = floor_step(sell / n) if i < n - 1 else floor_step(sell - floor_step(sell / n) * (n - 1))
            if q > 0:
                steps.append({"type": "spot", "market": "crypto", "symbol": sym, "name": "비트코인", "side": "sell",
                              "qty": q, "est_krw": round(q * px * krw_per_usdt),
                              "note": f"{tag} {why}" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})
        return steps, skipped
    # 사기: USDT 가 모자라면 먼저 환전
    need_usdt = diff / krw_per_usdt * 1.0022           # 수수료 0.10% + 슬리피지 0.02% + 여유
    if usdt + 1e-9 < need_usdt:
        krw = math.ceil((need_usdt - usdt) * krw_per_usdt * 1.0105 / 10_000) * 10_000
        ccap = min(max_convert, max_order) * 0.95
        n = max(1, math.ceil(krw / ccap))
        for i in range(n):
            amt = math.ceil(krw / n / 10_000) * 10_000
            steps.append({"type": "convert", "from": "KRW", "to": "USDT", "amount": amt, "dryRun_first": True,
                          "note": f"{tag} 비트코인 매수용 USDT 마련 (KRW→USDT 1.05%) — {sig}" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})
    buy = floor_step(diff / krw_per_usdt / px)
    why = (f"{sig} → 비트코인 몫 {tw*100:.0f}% (현물, 레버리지 없음) · 본전 +1.3%" if cur < 0.5 * tgt
           else f"{sig} · 비중 {cur/equity*100:.1f}% < 목표 {tw*100:.0f}% — 비중 맞춤")
    n = max(1, math.ceil(buy * px * krw_per_usdt / cap))
    for i in range(n):
        q = floor_step(buy / n) if i < n - 1 else floor_step(buy - floor_step(buy / n) * (n - 1))
        if q > 0:
            steps.append({"type": "spot", "market": "crypto", "symbol": sym, "name": "비트코인", "side": "buy",
                          "qty": q, "est_krw": round(q * px * krw_per_usdt),
                          "note": f"{tag} {why}" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})
    return steps, skipped


def fut_leverage(obj, sym: str) -> int | None:
    """지금 포지션의 레버리지 (포지션을 줄일 때는 이 값으로 주문해야 함 — 11/28 서버 거부 '포지션을 줄이면서 레버리지를 바꿀 수는 없습니다')."""
    for r in find_positions(obj or {}):
        if str(r.get("symbol")) == sym and r.get("leverage") not in (None, ""):
            try:
                return int(float(r["leverage"]))
            except (TypeError, ValueError):
                return None
    return None


def fut_state(obj, sym: str) -> tuple[float, float]:
    """GET /api/futures 응답에서 (sym 포지션 수량(롱 +, 숏 −), 선물 지갑 USDT 가용액)."""
    q = 0.0
    for r in find_positions(obj or {}):
        if str(r.get("symbol")) != sym:
            continue
        v = next((float(r[k]) for k in ("positionAmt", "qty", "size", "quantity", "amount") if k in r and r[k] is not None), 0.0)
        if str(r.get("side", "")).lower() in ("short", "sell") and v > 0:
            v = -v
        q += v

    def walk(o):
        if isinstance(o, dict):
            for k in ("wallets", "wallet", "balances", "margin"):
                w = o.get(k)
                if isinstance(w, dict) and "USDT" in w:
                    x = w["USDT"]
                    return float(x.get("available", x.get("free", x.get("balance", 0))) if isinstance(x, dict) else x)
            for v in o.values():
                r = walk(v)
                if r is not None:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r is not None:
                    return r
        return None
    return q, walk(obj) or 0.0


def plan_endgame(e: dict, pos_qty: float, fut_usdt: float, spot_usdt: float, equity: float, mark: float | None,
                 krw_per_usdt: float | None, risk: dict, entered_open: bool, resize: float | None = None,
                 reduce_to: float | None = None, pos_leverage: int | None = None) -> tuple[list, list]:
    """막바지 선물. 단계: convert(KRW→USDT) → fut_transfer(현물→선물 증거금) → fut_order. 돌려주는 것 (단계, 건너뛴 이유).
    resize: 같은 방향 포지션을 설정(weight × leverage) 크기로 키우는 비율(0~1). 평소(None)에는 진입 수량을 그대로 둔다 —
    가격이 빠질 때 자동으로 채우면 물타기가 되기 때문(11/21). 11/24 주인 결정으로 크기를 키울 때만 명시적으로 켠다."""
    steps, skip = [], []
    if not e:
        return steps, skip
    sym, L = e["symbol"], int(e["leverage"])
    tag = f"[막바지·{e['start']}~{e['end']}]"
    if not mark or not krw_per_usdt:
        return steps, ["막바지 선물: 마크가격·환율 없음 — 거래 안 함"]
    cap_qty = 0.95 * min(risk["max_order_krw"], equity * risk["max_order_pct_of_equity"] / 100) / krw_per_usdt / mark

    def orders(side, qty, why, lev=None):
        n = max(1, math.ceil(qty / cap_qty))
        base = math.ceil(qty / n / 1e-3 - 1e-9) * 1e-3      # 11/30 시험에서 찾음: 내림으로 나누면 남은 몫이 마지막 조각에 몰려 1회 한도를 넘음 → 올림으로 나눠 마지막이 가장 작게
        if base > cap_qty:
            n += 1
            base = math.ceil(qty / n / 1e-3 - 1e-9) * 1e-3
        out = []
        for i in range(n):
            q = round(base, 3) if i < n - 1 else floor_step(qty - base * (n - 1) + 1e-9, 1e-3)
            if q > 0:
                out.append({"type": "fut_order", "symbol": sym, "side": side, "qty": q, "marginMode": e.get("margin_mode", "isolated"),
                            "leverage": lev or L, "est_krw": round(q * mark * krw_per_usdt),
                            "note": f"{tag} {why}" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})
        return out
    want = {"long": 1, "short": -1}.get(e.get("side")) if e.get("active") else 0
    have = 1 if pos_qty > 1e-9 else (-1 if pos_qty < -1e-9 else 0)
    if want and e.get("override_note"):                              # 11/30 14:52 주인 위임 (사전 등록 16-32)
        sig = e["override_note"]
    elif want and "16-13" in str(e.get("rule", "")):                 # 11/28 주인 결정: 방향 고정
        sig = (f"주인 결정(11/28): BTC {'롱' if want > 0 else '숏'} 고정 — 교수님 2.03%p 뒤, 사전 등록 16-13 "
               f"(급락 국면 50시간: 숏 120%+안전장치 이김 51.1%·21등 밖 2.8%)")
    elif e.get("ok") and want and e.get("crash") and want > 0:       # 급락 국면이면 롱 (11/16 규칙) — 100일선 아래여도 롱
        sig = (f"BTC 급락 국면(종가 {e['close']:,.0f} · 50일선 {e.get('crash_dist_ma', 0)*100:+.1f}% · 30일 {e.get('crash_ret_lb', 0)*100:+.1f}%, "
               f"{e['ma_n']}일선 {e['ma']:,.0f} 아래여도 롱)")
    else:
        sig = (f"BTC 종가 {e['close']:,.0f} {'>' if want > 0 else '≤'} {e['ma_n']}일선 {e['ma']:,.0f}" if e.get("ok") and want else "")
    if have and have != want:                          # 기간 끝 또는 방향 바뀜 → 먼저 청산
        lk = e.get("lockin")
        if lk and not want and lk.get("reason"):
            who = "규칙" if ("안전장치" in lk["reason"] or "16-32" in lk["reason"]) else "주인 지시"
            why = f"{who}({lk['at'][5:16].replace('T', ' ')}): {lk['reason']} → 막바지 선물 전량 정리"
        elif lk and not want:
            why = (f"교수님 추월(우리 {lk.get('our_ret')}% · 교수님 {lk.get('rival_ret')}%, 차이 {lk.get('diff_pct')}%p) "
                   "→ 선물 정리 (11/26 주인 결정, 사전 등록 16-4)")
        else:
            why = "막바지 기간 밖 → 선물 청산" if not want else f"{sig} → 방향 바뀜, 기존 포지션 청산"
        steps += orders("sell" if have > 0 else "buy", abs(pos_qty), why, pos_leverage)   # 줄이는 주문은 지금 포지션 배수로
        if not want:
            return steps, skip
    elif have == want and want and e.get("reopen"):   # 11/29 주인 지시: 지금 포지션을 정리하고 새 크기·배수로 다시 잡기
        steps += orders("sell" if have > 0 else "buy", abs(pos_qty),
                        f"{e.get('reopen_note', '주인 지시 다시 잡기')} — 기존 {abs(pos_qty):g} BTC 정리", pos_leverage)
    elif have == want:
        if want and reduce_to is not None and abs(pos_qty) > reduce_to + 5e-4:   # 11/26 팀 결정: 3배로 늘린 몫만 청산
            cut = floor_step(abs(pos_qty) - reduce_to, 1e-3)
            why_r = e.get("reduce_note") or (f"팀 결정(11/26 11:22): 선물 {abs(pos_qty):g} → {reduce_to:g} BTC — 3배로 늘린 몫 청산, 2배 몫 유지 "
                                             "(교수님 앞섬, 목표 '교수님 이기고 20등 안 안착', 사전 등록 16-8)")
            steps += orders("sell" if want > 0 else "buy", cut, why_r.format(frm=abs(pos_qty), to=reduce_to), pos_leverage)
            return steps, skip
        if want and resize:
            tgt = e["weight"] * L * equity / krw_per_usdt                    # 목표 명목 (USDT)
            cur = abs(pos_qty) * mark
            if tgt > cur * 1.03:
                add_n = resize * (tgt - cur)
                need = add_n / L * 1.003                                     # 늘리는 몫 증거금 (+수수료 여유)
                if e.get("no_convert") and need > fut_usdt + spot_usdt:       # 11/30: 손실 정지 단계라 원화 환전 불가 → 있는 USDT 만큼만
                    add_n = max(0.0, (fut_usdt + spot_usdt) * 0.995 / 1.003 * L)
                    need = add_n / L * 1.003
                if fut_usdt + 1e-9 < need:
                    move = math.ceil((need - fut_usdt) * 100) / 100
                    if move * 0.995 <= spot_usdt + 1e-9 < move:
                        move = math.floor(spot_usdt * 100) / 100
                    if spot_usdt + 1e-9 < move:
                        krw = math.ceil((move - spot_usdt) * krw_per_usdt * 1.0105 / 10_000) * 10_000
                        ccap = min(risk["max_convert_krw"], risk["max_order_krw"]) * 0.95
                        n = max(1, math.ceil(krw / ccap))
                        for i in range(n):
                            steps.append({"type": "convert", "from": "KRW", "to": "USDT", "amount": math.ceil(krw / n / 10_000) * 10_000,
                                          "dryRun_first": True, "note": f"{tag} 선물 크기 키우기용 USDT (KRW→USDT 1.05%)" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})
                    steps.append({"type": "fut_transfer", "asset": "USDT", "amount": move,
                                  "note": f"{tag} 크기 키우기 증거금 {move:,.2f} USDT 추가 (격리)"})
                why_g = (f"{e.get('resize_note') or e['override_note'] + ' · 사고 16 로 줄어든 몫 채우기'}: 명목 {cur:,.0f} → {tgt:,.0f} USDT"
                         if (e.get("resize_note") or e.get("override_note")) else
                         f"{sig} → 크기 키우기 {resize:.0%}: 명목 {cur:,.0f} → 목표 {tgt:,.0f} USDT (증거금 {e['weight']*100:.0f}% × {L}배, "
                         f"11/24 주인 결정 '20등 안 · 수익만', 사전 등록 16)")
                steps += orders("buy" if want > 0 else "sell", add_n / mark * 0.995, why_g)
                return steps, skip
        if want:
            skip.append(f"막바지 선물: {'롱' if want > 0 else '숏'} {abs(pos_qty):g} BTC 유지")
        return steps, skip
    if not want:
        return steps, skip
    if not have and entered_open and not e.get("override_note"):   # 11/30: 주인 위임 다시 들어가기는 강제청산 추정과 다름
        return steps, ["막바지 선물: 포지션이 사라짐(강제청산 추정) — 증거금을 다 잃은 몫이라 다시 들어가지 않음"]
    margin = e["weight"] * equity / krw_per_usdt                    # 필요한 증거금 (USDT)
    if fut_usdt < margin * 0.98 and not have:          # 방향을 뒤집을 땐 청산으로 풀린 증거금을 다시 쓴다
        move = math.ceil((margin - fut_usdt) * 100) / 100
        if move * 0.995 <= spot_usdt + 1e-9 < move:          # 환전 견적·반올림 차이로 0.5% 안쪽만 모자라면 있는 만큼 옮긴다 (11/17 사고: 112 USDT 모자라 진입 못 함)
            move = math.floor(spot_usdt * 100) / 100
        if spot_usdt + 1e-9 < move:
            krw = math.ceil((move - spot_usdt) * krw_per_usdt * 1.0105 / 10_000) * 10_000
            ccap = min(risk["max_convert_krw"], risk["max_order_krw"]) * 0.95
            n = max(1, math.ceil(krw / ccap))
            for i in range(n):
                steps.append({"type": "convert", "from": "KRW", "to": "USDT", "amount": math.ceil(krw / n / 10_000) * 10_000,
                              "dryRun_first": True, "note": f"{tag} 선물 증거금용 USDT 마련 (KRW→USDT 1.05%)" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})
        steps.append({"type": "fut_transfer", "asset": "USDT", "amount": move,
                      "note": f"{tag} 현물 USDT → 선물 증거금 {move:,.2f} (총자산 {e['weight']*100:.0f}%, 격리)"})
    qty = margin * L / mark * 0.995
    steps += orders("buy" if want > 0 else "sell", qty,
                    f"{sig} → BTC {L}배 {'롱' if want > 0 else '숏'} (격리 증거금 총자산 {e['weight']*100:.0f}% — 최대 손실은 이 증거금)")
    return steps, skip


def plan(st: dict, held: dict[str, float], equity: float, px: dict[str, float], max_order: float,
         div_sold: dict | None = None) -> dict:
    tag = f"[{st['level']}·{st['regime_ko']}·{st['asof']}]"
    names = {t["code"]: t["name"] for t in st["targets"]}
    orders, skipped = [], []
    cap = max_order * 0.95

    def add(code, side, qty, why):
        p = px.get(code)
        if not p:
            skipped.append(f"{code}: 시세 없음")
            return
        n = max(1, math.ceil(qty * p / cap))
        base = qty // n
        for i in range(n):
            q = base + (1 if i < qty - base * n else 0)
            if q > 0:
                orders.append({"type": "spot", "market": "kospi", "symbol": code, "name": names.get(code, code), "side": side, "qty": int(q),
                               "est_krw": round(q * p), "note": f"{tag} {why}" + (f" ({i+1}/{n} 분할)" if n > 1 else "")})

    minT = 0.002 * equity
    if st["rebalance"]:
        w = st["equity_target"]
        tset = {t["code"]: t for t in st["targets"]}      # 종목마다 총자산 대비 목표 비중 (적응형 몫 + 역추세 몫)
        why_reb = "; ".join(st["reasons"])
        for code, q in held.items():
            if code not in tset:
                p = px.get(code)
                if p and q * p > 0:
                    reason = f"목표 종목 아님 ({st['selection_ko']} 상위 {st['params']['N']}·역추세 몫 밖)" if w > 0 else "목표 종목 아님 (적응형 주식 비중 0·역추세 몫 밖)"
                    add(code, "sell", int(q), f"{reason} — {why_reb}")
        for code, t in tset.items():
            p = px.get(code)
            if not p:
                skipped.append(f"{code}: 시세 없음")
                continue
            per = t["weight"] * equity
            cur = held.get(code, 0) * p
            diff = per - cur
            if abs(diff) <= minT:
                continue
            dq = int(per // p) - int(held.get(code, 0))
            if dq == 0:
                continue
            mv = t["value"]
            mtxt = f"{t['metric']} {mv*100:.1f}%" if t["metric"] != "모멘텀 점수" and mv is not None else f"점수 {mv:.2f}"
            why = f"{t.get('label', st['selection_ko'])} {t['rank']}위({mtxt}) — 목표 비중 {t['weight']*100:.1f}%"
            add(code, "buy" if dq > 0 else "sell", abs(dq), ("신규·추가 " if dq > 0 else "비중 초과 ") + why + " · 본전 +0.40%")
    elif st["exit20"]:
        for code, q in held.items():
            if code in st["below_ma20"]:
                add(code, "sell", int(q), "전일 종가 20일선 이탈 — 규칙상 매도")
    # 역추세 몫 보충: 주중엔 고른 종목을 '그대로 둔다'. 실행 오류·체결 누락·잘못된 매도로 목표의 70% 아래로 빠진 종목은
    # 리밸런싱 날을 기다리지 않고 목표 비중까지 다시 산다 (파는 쪽은 안 함). 11/11 잘못된 매도 뒤 복구를 위해 추가.
    rv0 = st.get("rev") or {}
    if not st["rebalance"] and rv0.get("codes"):
        per = rv0["weight"] / max(1, len(rv0["codes"])) * equity
        pend = {c for c, i in (div_sold or {}).items() if not (st.get("for_date") and i.get("ex_date") and st["for_date"] >= i["ex_date"])}
        for code in rv0["codes"]:
            p = px.get(code)
            if not p or code in pend:
                continue
            cur = held.get(code, 0) * p
            if cur >= 0.7 * per or per - cur <= minT:
                continue
            dq = int(per // p) - int(held.get(code, 0))
            if dq > 0:
                before = len(orders)
                add(code, "buy", dq, f"역추세 몫 보충: 목표 비중 {rv0['weight'] / max(1, len(rv0['codes'])) * 100:.1f}% 인데 "
                                     f"보유 {cur / equity * 100:.2f}% (실행 오류·누락 복구, 주중 종목은 그대로)")
                if code in (div_sold or {}):            # 배당락 지나 다시 사는 것 → 실행기가 기억을 지우도록 표시
                    for o in orders[before:]:
                        o["dividend_rebuy"] = code
    # 배당락 피하기 (config dividend_guard): 배당을 받을 수 있는 마지막 날 → 팔고 그날은 안 삼. 배당락일부터 역추세 몫은 다시 삼.
    dv = st.get("dividend") or {}
    today = st.get("for_date")
    miny = float(dv.get("min_yield_pct", 0.5))
    exits = {e["code"]: e for e in dv.get("events", []) if e.get("last_cum") == today and (e.get("yield_pct") or 0) >= miny}
    if exits:
        orders = [o for o in orders if o["symbol"] not in exits]
        for code, e in exits.items():
            q = int(held.get(code, 0))
            if q > 0:
                before = len(orders)
                add(code, "sell", q, f"배당락 피하기: 기준일 {e['record']}·배당락 {e['ex_date']}, 1주당 {e['dps']}원(시가배당률 {e['yield_pct']}%) — "
                                     f"이 대회는 배당을 안 줘서 배당락 하락만 맞으므로 마지막 날 매도, 배당락일부터 다시 삼")
                for o in orders[before:]:
                    o["dividend_exit"] = {"code": code, "ex_date": e["ex_date"]}
            else:
                skipped.append(f"{code}: 배당 마지막 날({e['record']} 기준) — 오늘은 사지 않음")
    rv = st.get("rev") or {}
    for code, info in (div_sold or {}).items():
        if today and info.get("ex_date") and today >= info["ex_date"] and code in rv.get("codes", []) \
                and held.get(code, 0) <= 0 and not st.get("rebalance") and px.get(code) \
                and not any(o["symbol"] == code and o["side"] == "buy" for o in orders):
            per = rv["weight"] / max(1, len(rv["codes"])) * equity
            q = int(per // px[code])
            if q > 0:
                before = len(orders)
                add(code, "buy", q, f"배당락 뒤 다시 삼: {info['ex_date']} 배당락 지나 역추세 몫 원래 비중 {rv['weight'] / max(1, len(rv['codes'])) * 100:.1f}%")
                for o in orders[before:]:
                    o["dividend_rebuy"] = code
    orders.sort(key=lambda o: o["side"] != "sell")
    turnover = sum(o.get("est_krw", 0) for o in orders)
    return {"asof": st["asof"], "for_date": st["for_date"], "rebalance": st["rebalance"],
            "equity_target": st["equity_target"], "orders": orders, "skipped": skipped,
            "turnover_krw": turnover, "est_cost_krw": round(turnover * 0.002)}


def endgame_gate(e: dict, fut_pos: float, approval: str) -> tuple[dict | None, str | None]:
    """막바지 선물은 주인 승인(approved)일 때만 연다. 승인이 아니면 새로 들어가지 않고, 들고 있으면 청산만 한다."""
    if approval == "approved" or not e.get("active"):
        return e, None
    if abs(fut_pos) > 1e-9:
        return {**e, "active": False, "side": None, "weight": 0.0}, f"막바지 선물: {'거절' if approval == 'denied' else '승인 없음'} → 들고 있는 선물 청산만"
    return None, ("막바지 선물: 주인 승인 대기 — 텔레그램 /approve 로 승인하면 다음 실행부터 들어감 (증거금 몫은 현금으로 둠)"
                  if approval == "pending" else "막바지 선물: 주인이 거절함 — 들어가지 않음")


def build(st: dict, portfolio: Path, equity: float, futures: dict | None = None, resize: float | None = None,
          reduce_to: float | None = None, sell_all: bool = False) -> dict:
    """주문 계획을 만들어 state/order_plan.json 에 쓰고 돌려준다 (execute_plan.py 도 이걸 부른다)."""
    risk = json.loads((ROOT / "risk.json").read_text(encoding="utf-8"))
    sl = (json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8")).get("execution") or {}).get("slice_krw")
    if sl:                                    # 금액 충격 슬리피지: 큰 주문일수록 불리 → 한 번에 slice_krw 이하로 나눔 (주인 공지 11/10)
        risk = {**risk, "max_order_krw": min(risk["max_order_krw"], float(sl))}
    fut_pos, fut_usdt = fut_state(futures, (st.get("endgame") or {}).get("symbol", "BTCUSDT.P"))
    px = live_prices()
    if not px:
        print("! 서버 시세를 못 받아 계획만 만듭니다")
    cap_krw = min(risk["max_order_krw"], equity * risk["max_order_pct_of_equity"] / 100) if equity else risk["max_order_krw"]
    dsp = ROOT / "state" / "dividend_sold.json"
    div_sold = json.loads(dsp.read_text(encoding="utf-8")) if dsp.exists() else {}
    if sell_all:                              # 11/26 팀 결정: 코스피 전량 종가 매도 — 목표를 비운 리밸런싱과 같다
        st = {**st, "targets": [], "rebalance": True, "exit20_sells": [], "btc": None, "endgame": None}
    res = plan(st, holdings(portfolio), equity, px, cap_krw, div_sold)    # 1회 한도: 금액·총자산 % 중 작은 쪽
    if sell_all:
        res["orders"] = [o for o in res["orders"] if o["side"] == "sell"]
        for o in res["orders"]:
            o["note"] = "팀 결정(11/26 11:22): 코스피 전량 종가 매도 — 교수님 앞섬, 목표 '교수님 이기고 20등 안 안착' (사전 등록 16-8)"
    if st.get("btc"):
        b = st["btc"]
        try:
            kpu = fx_rates(fetch("/api/rules"))["USDT"]
        except Exception:  # noqa: BLE001
            kpu = None
        w = wallets(portfolio)
        steps, skip = plan_btc(b, coin_qty(portfolio, b["symbol"]), w.get("USDT", 0.0), equity,
                               px.get(b["symbol"]), kpu, st["rebalance"], risk["max_order_krw"], risk["max_convert_krw"])
        res["btc_steps"] = steps
        res["skipped"] += skip
        res["btc_target_weight"] = b.get("target_weight")
        res["est_cost_krw"] += round(sum(x.get("est_krw", 0) for x in steps if x["type"] == "spot") * 0.0012
                                     + sum(x["amount"] for x in steps if x["type"] == "convert") * 0.0105)
    e = st.get("endgame")
    if e:
        import endgame_approval
        e, why = endgame_gate(e, fut_pos, endgame_approval.status(ROOT, e.get("start")))   # 주문 직전에 승인 다시 확인
        if why:
            res["skipped"].append(why)
    if e and (e.get("active") or abs(fut_pos) > 1e-9):
        try:
            rules = fetch("/api/rules")
            mark = next((float(m["mark"]) for m in rules["futures"]["marks"] if m["symbol"] == e["symbol"]), None)
            kpu = fx_rates(rules)["USDT"]
        except Exception:  # noqa: BLE001
            mark = kpu = None
        spot_left = wallets(portfolio).get("USDT", 0.0) - sum(x.get("est_krw", 0) for x in res.get("btc_steps", [])
                                                           if x["type"] == "spot" and x["side"] == "buy") / (kpu or 1)
        eg_state = json.loads((ROOT / "state" / "endgame.json").read_text(encoding="utf-8")) if (ROOT / "state" / "endgame.json").exists() else {}
        steps, skip = plan_endgame(e, fut_pos, fut_usdt, max(0.0, spot_left), equity, mark, kpu, risk, bool(eg_state.get("open")), resize, reduce_to,
                                   fut_leverage(futures, e.get("symbol", "BTCUSDT.P")))
        res["fut_steps"] = steps
        res["skipped"] += skip
    out = ROOT / "state" / "order_plan.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--equity", type=float, required=True, help="원화 총자산")
    ap.add_argument("--portfolio", type=Path, default=ROOT / "state" / "portfolio.json")
    a = ap.parse_args()
    st = json.loads((ROOT / "state" / "strategy_state.json").read_text(encoding="utf-8"))
    res = build(st, a.portfolio, a.equity)
    out = ROOT / "state" / "order_plan.json"
    print(f"{st['asof']} 종가 판단 → {st['for_date']} · 리밸런싱 {'예' if st['rebalance'] else '아니오'} · "
          f"주식 비중 {st['equity_target']*100:.0f}% · 주문 {len(res['orders'])}건 · 예상 비용 {res['est_cost_krw']:,}원")
    for o in res["orders"]:
        print(f"  {o['side']:<4} {o['symbol']} {o['name'][:10]:<10} {o['qty']:>6}주  약 {o['est_krw']:>12,}원  {o['note']}")
    for o in res.get("btc_steps", []):
        if o["type"] == "convert":
            print(f"  환전 KRW→USDT {o['amount']:>12,}원 (dryRun 먼저)  {o['note']}")
        else:
            print(f"  {o['side']:<4} {o['symbol']} 비트코인 {o['qty']:.5f}  약 {o['est_krw']:>12,}원  {o['note']}")
    for o in res.get("fut_steps", []):
        if o["type"] == "fut_order":
            print(f"  선물 {o['side']:<4} {o['symbol']} {o['qty']:.3f} ×{o['leverage']}  명목 약 {o['est_krw']:>12,}원  {o['note']}")
        elif o["type"] == "fut_transfer":
            print(f"  선물 증거금 이체 {o['amount']:,.2f} USDT  {o['note']}")
        else:
            print(f"  환전 KRW→USDT {o['amount']:>12,}원 (dryRun 먼저)  {o['note']}")
    for s in res["skipped"]:
        print(f"  ! {s}")
    print(f"→ {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
