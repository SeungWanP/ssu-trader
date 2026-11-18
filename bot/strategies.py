"""
전략 모음.

규칙: 모든 전략은 "bar i 의 종가까지 알 수 있는 정보"만으로 신호를 만듭니다.
엔진이 그 신호를 bar i+1 의 시가에 체결하므로 미래 정보를 쓰는 실수(look-ahead)가 생기지 않습니다.

반환값
  target      : 목표 포지션 비중 (-1 = 전액 공매도, 0 = 현금, 1 = 전액 매수)
  entry_level : (선택) 돌파 전략용. 해당 bar 의 고가가 이 가격을 넘으면 그 가격에 진입,
                다음 bar 시가에 청산.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Signal:
    target: pd.Series
    entry_level: pd.Series | None = None
    params: dict = field(default_factory=dict)


# ── 지표 ──────────────────────────────────────────────────────────
def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    diff = close.diff()
    up = diff.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    down = (-diff.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / down.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


# ── 1. 이동평균 교차 (추세 추종) ──────────────────────────────────
def ma_cross(df: pd.DataFrame, fast: int = 20, slow: int = 60,
             allow_short: bool = False) -> Signal:
    f, s = sma(df.close, fast), sma(df.close, slow)
    t = pd.Series(np.where(f > s, 1.0, -1.0 if allow_short else 0.0), index=df.index)
    t[s.isna()] = 0.0
    return Signal(t, params={"fast": fast, "slow": slow, "short": allow_short})


# ── 2. RSI 역추세 (과매도 매수 / 회복 시 매도) ────────────────────
def rsi_reversion(df: pd.DataFrame, period: int = 14, buy_below: float = 30,
                  sell_above: float = 55) -> Signal:
    r = rsi(df.close, period)
    t = pd.Series(np.nan, index=df.index)
    t[r < buy_below] = 1.0
    t[r > sell_above] = 0.0
    t = t.ffill().fillna(0.0)  # 신호 사이 구간은 직전 상태 유지
    return Signal(t, params={"period": period, "buy<": buy_below, "sell>": sell_above})


# ── 3. 변동성 돌파 (래리 윌리엄스) ────────────────────────────────
def vol_breakout(df: pd.DataFrame, k: float = 0.5, trend_filter: int = 0) -> Signal:
    """오늘 시가 + k × 어제 변동폭(고가-저가)을 넘으면 매수, 다음 날 시가에 매도.
    trend_filter > 0 이면 어제 종가가 N일 이동평균 위일 때만 진입."""
    rng = (df.high - df.low).shift(1)
    level = df.open + k * rng
    if trend_filter:
        ok = (df.close > sma(df.close, trend_filter)).shift(1).fillna(False).astype(bool)
        level = level.where(ok)
    return Signal(pd.Series(0.0, index=df.index), entry_level=level,
                  params={"k": k, "trend_filter": trend_filter})


# ── 비교 기준: 그냥 사서 들고 있기 ───────────────────────────────
def buy_and_hold(df: pd.DataFrame) -> Signal:
    return Signal(pd.Series(1.0, index=df.index), params={})


REGISTRY = {
    "ma_cross": ma_cross,
    "rsi_reversion": rsi_reversion,
    "vol_breakout": vol_breakout,
    "buy_and_hold": buy_and_hold,
}
