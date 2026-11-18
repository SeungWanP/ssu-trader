"""
백테스트 엔진 — 대회 서버와 같은 비용 규칙을 적용합니다.

  · 체결: 신호는 bar i 종가에 결정 → bar i+1 시가에 체결 (미래 정보 차단)
  · 비용: 시장별 거래수수료 + 슬리피지(항상 불리한 쪽). 코인 0.10%+0.02%, 나스닥 0.05%+0.03%, 코스피 0.15%+0.05%
  · 단위: 코스피·나스닥은 1주 단위(내림), 코인은 소수 가능
  · 공매도: 코스피는 불가 (신호가 -1 이어도 0 으로 처리)
  · 레버리지 없음 (현물 최대 1배)

사용 예:
  python backtest.py BTCUSDT ma_cross --fast 20 --slow 60
  python backtest.py 005930 vol_breakout --k 0.5
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

import config
import data
import strategies as S


@dataclass
class Trade:
    side: str          # "long" / "short"
    entry_date: str
    entry_px: float
    exit_date: str
    exit_px: float
    qty: float
    pnl: float         # 비용 반영 손익 (해당 통화)
    ret_pct: float     # 진입 금액 대비 %
    bars: int


@dataclass
class Result:
    symbol: str
    strategy: str
    params: dict
    equity: pd.Series
    position: pd.Series
    trades: list
    fees: float
    slippage: float
    start_cash: float

    # ── 지표 ──
    def metrics(self) -> dict:
        eq = self.equity
        ppy = config.MARKETS[config.market_of(self.symbol)]["periods_per_year"]
        rets = eq.pct_change().dropna()
        years = max(len(eq) / ppy, 1e-9)
        total = eq.iloc[-1] / self.start_cash - 1
        cagr = (eq.iloc[-1] / self.start_cash) ** (1 / years) - 1 if eq.iloc[-1] > 0 else -1
        dd = eq / eq.cummax() - 1
        sharpe = rets.mean() / rets.std() * math.sqrt(ppy) if rets.std() > 0 else 0.0
        down = rets[rets < 0]
        sortino = rets.mean() / down.std() * math.sqrt(ppy) if len(down) > 1 and down.std() > 0 else 0.0
        pnls = [t.pnl for t in self.trades]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        return {
            "total_return_pct": round(total * 100, 2),
            "cagr_pct": round(cagr * 100, 2),
            "max_drawdown_pct": round(dd.min() * 100, 2),
            "sharpe": round(sharpe, 2),
            "sortino": round(sortino, 2),
            "calmar": round(cagr / abs(dd.min()), 2) if dd.min() < 0 else None,
            "trades": len(pnls),
            "win_rate_pct": round(len(wins) / len(pnls) * 100, 1) if pnls else None,
            "profit_factor": round(sum(wins) / abs(sum(losses)), 2) if losses and sum(losses) != 0 else None,
            "avg_trade_pct": round(float(np.mean([t.ret_pct for t in self.trades])), 2) if pnls else None,
            "exposure_pct": round(float((self.position != 0).mean() * 100), 1),
            "costs_pct_of_start": round((self.fees + self.slippage) / self.start_cash * 100, 2),
        }


def run(df: pd.DataFrame, signal: S.Signal, symbol: str, strategy: str = "",
        cash: float = 10_000.0, size: float = 1.0) -> Result:
    """size: 진입 시 자산 대비 투자 비중 (0~1). 리스크 관리의 첫 단추."""
    start = cash
    rules = config.MARKETS[config.market_of(symbol)]
    fee = rules["fee_bps"] / 1e4
    slip = rules["slip_bps"] / 1e4
    lot = rules["lot_step"]
    allow_short = rules["allow_short"]

    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    idx = df.index
    n = len(df)
    target = signal.target.reindex(idx).fillna(0).to_numpy()
    if not allow_short:
        target = np.clip(target, 0, None)
    level = signal.entry_level.reindex(idx).to_numpy() if signal.entry_level is not None else None

    qty = 0.0
    fees_paid = slip_paid = 0.0
    cur_target = 0.0
    open_trade = None
    trades: list[Trade] = []
    eq_arr = np.empty(n)
    pos_arr = np.empty(n)

    def round_qty(q: float) -> float:
        if lot:
            return math.floor(abs(q) / lot) * lot * (1 if q >= 0 else -1)
        return q

    def fill(dq: float, ref_px: float, i: int):
        """dq 만큼 체결 (+매수 / -매도). 슬리피지와 수수료 반영."""
        nonlocal cash, qty, fees_paid, slip_paid, open_trade
        if dq == 0:
            return
        px = ref_px * (1 + slip) if dq > 0 else ref_px * (1 - slip)
        notional = abs(dq) * px
        f = notional * fee
        cash -= dq * px + f
        fees_paid += f
        slip_paid += abs(dq) * ref_px * slip
        prev = qty
        qty = qty + dq
        # 왕복 거래 기록
        if prev == 0 and qty != 0:
            open_trade = {"side": "long" if qty > 0 else "short", "date": idx[i], "px": px,
                          "qty": abs(qty), "i": i, "cost": notional + f}
        elif prev != 0 and (qty == 0 or np.sign(qty) != np.sign(prev)):
            t = open_trade
            sign = 1 if t["side"] == "long" else -1
            gross = sign * (px - t["px"]) * t["qty"]
            pnl = gross - (t["cost"] - t["qty"] * t["px"]) - f * (t["qty"] / abs(dq))
            trades.append(Trade(t["side"], str(t["date"].date()), round(t["px"], 6),
                                str(idx[i].date()), round(px, 6), t["qty"], round(pnl, 4),
                                round(pnl / (t["qty"] * t["px"]) * 100, 3), i - t["i"]))
            open_trade = None
            if qty != 0:  # 방향 전환: 남은 수량으로 새 거래 시작
                open_trade = {"side": "long" if qty > 0 else "short", "date": idx[i], "px": px,
                              "qty": abs(qty), "i": i, "cost": abs(qty) * px * (1 + fee)}

    for i in range(n):
        # ① 시가: 전날 종가에 정한 목표대로 맞추기
        if i > 0:
            if level is not None:
                if qty != 0:                        # 돌파 전략: 다음 날 시가 청산
                    fill(-qty, o[i], i)
            else:
                want = target[i - 1]
                if want != cur_target:
                    equity_open = cash + qty * o[i]
                    tgt_qty = round_qty(want * size * equity_open / (o[i] * (1 + slip) * (1 + fee)))
                    fill(tgt_qty - qty, o[i], i)
                    cur_target = want
        # ② 장중: 돌파 전략 진입
        if level is not None and qty == 0 and not np.isnan(level[i]) and h[i] >= level[i]:
            ref = max(o[i], level[i])
            equity_now = cash
            q = round_qty(size * equity_now / (ref * (1 + slip) * (1 + fee)))
            fill(q, ref, i)
        # ③ 종가 평가
        eq_arr[i] = cash + qty * c[i]
        pos_arr[i] = qty

    # 마지막 bar 에 열린 포지션은 종가로 평가 청산(기록용)
    if qty != 0 and open_trade:
        fill(-qty, c[-1], n - 1)
        eq_arr[-1] = cash

    return Result(symbol, strategy, signal.params, pd.Series(eq_arr, idx),
                  pd.Series(pos_arr, idx), trades, fees_paid, slip_paid, start_cash=start)


backtest = run


# ── 과최적화 점검: 앞 70%에서 고른 파라미터를 뒤 30%에서 확인 ─────────
def walk_forward(df: pd.DataFrame, symbol: str, name: str, grid: list[dict],
                 split: float = 0.7, score: str = "sharpe") -> dict:
    cut = int(len(df) * split)
    ins, oos = df.iloc[:cut], df.iloc[cut:]
    fn = S.REGISTRY[name]
    rows = []
    for p in grid:
        m = backtest(ins, fn(ins, **p), symbol, name).metrics()
        rows.append({**p, **{f"is_{k}": v for k, v in m.items()}})
    best = max(rows, key=lambda r: r[f"is_{score}"] or -1e9)
    best_p = {k: best[k] for k in grid[0]}
    # OOS는 지표 계산 워밍업을 위해 IS 끝부분을 붙여서 신호를 만든 뒤 잘라냅니다
    warm = df.iloc[max(0, cut - 250):]
    sig = fn(warm, **best_p)
    sig.target = sig.target.loc[oos.index]
    if sig.entry_level is not None:
        sig.entry_level = sig.entry_level.loc[oos.index]
    oos_m = backtest(oos, sig, symbol, name).metrics()
    oos_bh = backtest(oos, S.buy_and_hold(oos), symbol, "buy_and_hold").metrics()
    return {"best_params": best_p, "in_sample": {k[3:]: best[k] for k in best if k.startswith("is_")},
            "out_of_sample": oos_m, "oos_buy_and_hold": oos_bh, "grid": rows,
            "split_date": str(df.index[cut].date())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("strategy", choices=list(S.REGISTRY))
    ap.add_argument("--fast", type=int); ap.add_argument("--slow", type=int)
    ap.add_argument("--short", action="store_true")
    ap.add_argument("--k", type=float); ap.add_argument("--trend", type=int)
    ap.add_argument("--period", type=int); ap.add_argument("--buy", type=float); ap.add_argument("--sell", type=float)
    ap.add_argument("--size", type=float, default=1.0)
    a = ap.parse_args()

    df = data.get(a.symbol)
    kw = {"ma_cross": dict(fast=a.fast, slow=a.slow, allow_short=a.short),
          "vol_breakout": dict(k=a.k, trend_filter=a.trend),
          "rsi_reversion": dict(period=a.period, buy_below=a.buy, sell_above=a.sell),
          "buy_and_hold": {}}[a.strategy]
    kw = {k: v for k, v in kw.items() if v is not None and v is not False}
    res = backtest(df, S.REGISTRY[a.strategy](df, **kw), a.symbol, a.strategy, size=a.size)
    bh = backtest(df, S.buy_and_hold(df), a.symbol, "buy_and_hold").metrics()
    print(f"{a.symbol} {a.strategy} {res.params}  {df.index[0].date()} ~ {df.index[-1].date()}")
    print(json.dumps({"strategy": res.metrics(), "buy_and_hold": bh}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
