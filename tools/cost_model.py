"""
비용 모델 — "얼마 오르면 본전인가"를 시장·진입 경로·보유 기간별로 계산한다.

  python tools/cost_model.py                                  # 전 시장 요약표
  python tools/cost_model.py --market crypto --from KRW       # 원화에서 코인 진입
  python tools/cost_model.py --market futures --leverage 3 --hold-days 5 --symbol BTCUSDT.P

계산 원칙
  · 현물 왕복 = (매수 수수료+슬리피지) + (매도 수수료+슬리피지)
  · 환전은 편도만: 대회 평가는 중간 환율이라 끝에 원화로 되돌릴 필요가 없다.
    단, 환전하는 순간 총자산이 스프레드만큼 줄어드므로 그만큼 더 벌어야 본전이다.
  · 선물: 명목가 기준 왕복 비용 + 보유 중 펀딩비(8시간마다, 명목가 기준). 증거금 대비로는 레버리지 배.
  · 수수료·환전·펀딩 비율은 get_rules(/api/rules)의 실시간 값을 우선 쓰고, 못 받으면 아래 기본값.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".claude" / "hooks"))
from common import fetch  # noqa: E402

DEFAULT = {
    "markets": {"kospi": (15, 5, "KRW"), "nasdaq": (5, 3, "USD"), "crypto": (10, 2, "USDT")},
    "fx": {("KRW", "USD"): 90, ("USD", "USDT"): 15, ("KRW", "USDT"): 105},
    "futures": (5, 2),
    "funding_bps_8h": 1.0,
}


def load() -> dict:
    cfg = {"markets": dict(DEFAULT["markets"]), "fx": dict(DEFAULT["fx"]), "futures": DEFAULT["futures"],
           "funding": {}, "source": "기본값"}
    try:
        r = fetch("/api/rules")
        for k, m in r.get("markets", {}).items():
            cfg["markets"][k] = (m["feeBps"], m["slipBps"], m["currency"])
        for k, v in r.get("fx", {}).get("legSpreadBps", {}).items():
            a, b = k.split("/")
            cfg["fx"][(a, b)] = v
        for p in r.get("fx", {}).get("pairs", []):
            cfg["fx"][(p["from"], p["to"])] = p["spreadBps"]
        f = r.get("futures", {})
        cfg["futures"] = (f.get("takerBps", 5), f.get("slipBps", 2))
        cfg["funding"] = {m["symbol"]: m["funding_rate"] * 1e4 for m in f.get("marks", [])}
        cfg["source"] = "get_rules 실시간"
    except Exception:  # noqa: BLE001
        pass
    return cfg


def fx_bps(cfg, frm: str, to: str) -> float:
    if frm == to:
        return 0.0
    return cfg["fx"].get((frm, to)) or cfg["fx"].get((to, frm)) or 0.0


def spot_breakeven(cfg, market: str, frm: str = "KRW") -> dict:
    fee, slip, ccy = cfg["markets"][market]
    leg = (fee + slip) / 1e4
    fx = fx_bps(cfg, frm, ccy) / 1e4
    # (1-fx)(1-leg) * (1+x) * (1-leg) = 1  →  x
    x = 1 / ((1 - fx) * (1 - leg) ** 2) - 1
    return {"market": market, "from": frm, "ccy": ccy, "trade_rt_pct": 2 * leg * 100, "fx_pct": fx * 100,
            "breakeven_pct": x * 100}


def futures_breakeven(cfg, leverage: float, hold_days: float, symbol: str = "BTCUSDT.P",
                      side: str = "long") -> dict:
    taker, slip = cfg["futures"]
    rt = 2 * (taker + slip) / 1e4
    rate = cfg["funding"].get(symbol, DEFAULT["funding_bps_8h"]) / 1e4   # +면 롱이 낸다
    periods = hold_days * 3
    funding = rate * periods * (1 if side == "long" else -1)
    be = rt + funding
    return {"symbol": symbol, "leverage": leverage, "hold_days": hold_days, "side": side,
            "rt_pct": rt * 100, "funding_pct": funding * 100, "breakeven_price_pct": be * 100,
            "cost_on_margin_pct": be * leverage * 100,
            "rough_liq_move_pct": (1 / leverage) * 100 * 0.9}   # 유지증거금 감안 대략치


def summary(cfg) -> list[str]:
    lines = [f"비용 기준: {cfg['source']}", "",
             f"{'진입 경로':<22} {'매매 왕복':>8} {'환전(편도)':>9} {'본전 상승률':>10}"]
    for market, frm in (("kospi", "KRW"), ("nasdaq", "KRW"), ("nasdaq", "USD"),
                        ("crypto", "KRW"), ("crypto", "USD"), ("crypto", "USDT")):
        b = spot_breakeven(cfg, market, frm)
        label = f"{frm}→{market}" if frm != b["ccy"] else f"{market} (이미 {frm} 보유)"
        lines.append(f"{label:<22} {b['trade_rt_pct']:>7.2f}% {b['fx_pct']:>8.2f}% {b['breakeven_pct']:>9.2f}%")
    lines += ["", "선물 (BTCUSDT.P, 롱, 현재 펀딩비 기준)",
              f"{'레버리지':>6} {'보유일':>5} {'가격 본전':>9} {'증거금 대비 비용':>14} {'청산까지 대략':>12}"]
    for lev, d in ((1, 1), (3, 3), (5, 5), (10, 5)):
        f = futures_breakeven(cfg, lev, d)
        lines.append(f"{lev:>5}x {d:>5} {f['breakeven_price_pct']:>8.3f}% {f['cost_on_margin_pct']:>13.2f}% "
                     f"{-f['rough_liq_move_pct']:>11.1f}%")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["kospi", "nasdaq", "crypto", "futures"])
    ap.add_argument("--from", dest="frm", default="KRW")
    ap.add_argument("--leverage", type=float, default=1)
    ap.add_argument("--hold-days", type=float, default=1)
    ap.add_argument("--symbol", default="BTCUSDT.P")
    ap.add_argument("--side", default="long", choices=["long", "short"])
    a = ap.parse_args()
    cfg = load()
    if not a.market:
        print("\n".join(summary(cfg)))
    elif a.market == "futures":
        f = futures_breakeven(cfg, a.leverage, a.hold_days, a.symbol, a.side)
        print(f"{a.symbol} {a.side} {a.leverage:g}x {a.hold_days:g}일: 가격이 {f['breakeven_price_pct']:.3f}% "
              f"움직여야 본전 (왕복 {f['rt_pct']:.3f}% + 펀딩 {f['funding_pct']:+.3f}%) · "
              f"증거금 대비 비용 {f['cost_on_margin_pct']:.2f}% · 반대로 약 {f['rough_liq_move_pct']:.1f}% 가면 청산 근처")
    else:
        b = spot_breakeven(cfg, a.market, a.frm.upper())
        print(f"{a.frm.upper()}→{a.market}: 매매 왕복 {b['trade_rt_pct']:.2f}% + 환전 {b['fx_pct']:.2f}% "
              f"→ {b['breakeven_pct']:.2f}% 올라야 본전")


if __name__ == "__main__":
    main()
