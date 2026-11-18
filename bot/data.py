"""
과거 시세(OHLC) 불러오기.

- 코인:   바이낸스 공개 API (키 불필요)  → fetch_binance("BTCUSDT", "1d")
- 나스닥: yfinance                        → fetch_yahoo("NVDA")
- 코스피: pykrx                           → fetch_krx("005930")

받은 데이터는 data/ 폴더에 CSV로 캐시해서 같은 데이터로 반복 실험할 수 있게 합니다.
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

COLS = ["open", "high", "low", "close"]


def _cache_path(name: str) -> Path:
    return DATA_DIR / f"{name}.csv"


def load_csv(name: str) -> pd.DataFrame:
    df = pd.read_csv(_cache_path(name), index_col=0, parse_dates=True)
    return df[COLS + [c for c in df.columns if c == "volume"]]


def load_raw(path: str | Path) -> pd.DataFrame:
    """'일수,open,high,low,close;...' 형식(브라우저에서 받은 압축 형식)을 읽습니다."""
    rows = [r.split(",") for r in Path(path).read_text().strip().split(";")]
    df = pd.DataFrame(rows, columns=["day"] + COLS).astype(float)
    df.index = pd.to_datetime(df.pop("day").astype(int), unit="D")
    df.index.name = "date"
    return df


def fetch_binance(symbol: str, interval: str = "1d", limit: int = 1000,
                  pages: int = 1, cache: bool = True) -> pd.DataFrame:
    """바이낸스 캔들. pages>1 이면 과거로 이어 붙여 limit*pages 개까지 받습니다."""
    import requests

    url = "https://data-api.binance.vision/api/v3/klines"
    out, end = [], None
    for _ in range(pages):
        params = {"symbol": symbol, "interval": interval, "limit": limit}
        if end:
            params["endTime"] = end
        rows = requests.get(url, params=params, timeout=15).json()
        if not rows:
            break
        out = rows + out
        end = rows[0][0] - 1
        time.sleep(0.3)
    df = pd.DataFrame(out).iloc[:, :6]
    df.columns = ["ts"] + COLS + ["volume"]
    df.index = pd.to_datetime(df.pop("ts"), unit="ms")
    df.index.name = "date"
    df = df.astype(float)
    df = df[~df.index.duplicated()].sort_index()
    if cache:
        df.to_csv(_cache_path(f"{symbol}_{interval}"))
    return df


def fetch_yahoo(ticker: str, period: str = "5y", interval: str = "1d",
                cache: bool = True) -> pd.DataFrame:
    import yfinance as yf

    df = yf.download(ticker, period=period, interval=interval,
                     auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[COLS + ["volume"]].dropna()
    df.index.name = "date"
    if cache:
        df.to_csv(_cache_path(f"{ticker}_{interval}"))
    return df


def fetch_krx(code: str, years: int = 5, cache: bool = True) -> pd.DataFrame:
    from pykrx import stock

    end = dt.date.today()
    start = end - dt.timedelta(days=365 * years)
    df = stock.get_market_ohlcv(start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), code)
    df = df.rename(columns={"시가": "open", "고가": "high", "저가": "low",
                            "종가": "close", "거래량": "volume"})[COLS + ["volume"]]
    df = df[df["volume"] > 0].astype(float)  # 거래정지일 제거
    df.index.name = "date"
    if cache:
        df.to_csv(_cache_path(f"{code}_1d"))
    return df


def get(symbol: str, **kw) -> pd.DataFrame:
    """캐시가 있으면 캐시, 없으면 시장에 맞는 소스에서 받습니다."""
    from config import market_of

    name = f"{symbol}_1d"
    if _cache_path(name).exists():
        return load_csv(name)
    raw = DATA_DIR / f"{name}.raw"
    if raw.exists():
        return load_raw(raw)
    m = market_of(symbol)
    if m == "crypto":
        return fetch_binance(symbol, "1d", **kw)
    if m == "kospi":
        return fetch_krx(symbol, **kw)
    return fetch_yahoo(symbol, **kw)
