"""11/30 밤 비트코인 1분 봉 (읽기만) — 21:00~12/1 00:30 KST, 5분마다 종가."""
import datetime as dt

import yfinance as yf

KST = dt.timezone(dt.timedelta(hours=9))
d = yf.download("BTC-USD", start="2026-11-30", end="2026-12-02", interval="1m", auto_adjust=False, progress=False)
c = d["Close"].squeeze().dropna()
c.index = c.index.tz_convert(KST)
w = c[(c.index >= dt.datetime(2026, 11, 30, 21, 0, tzinfo=KST)) & (c.index <= dt.datetime(2026, 12, 1, 0, 30, tzinfo=KST))]
for t, v in w.resample("5min").last().items():
    print(f"{t:%m/%d %H:%M} {v:,.0f}")
print(f"구간 최저 {w.min():,.0f} ({w.idxmin():%H:%M}) · 최고 {w.max():,.0f} ({w.idxmax():%H:%M})")
for hh, mm in ((23, 55), (23, 59)):
    x = w[w.index <= dt.datetime(2026, 11, 30, hh, mm, tzinfo=KST)]
    print(f"{hh}:{mm} 종가 {float(x.iloc[-1]):,.0f}")
