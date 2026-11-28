"""지금 비트코인 흐름 (읽기만, 2026-11-28 주인 요청). python tools/btc_now.py"""
from __future__ import annotations

import numpy as np
import yfinance as yf


def main() -> int:
    h = yf.download("BTC-USD", period="5d", interval="1h", auto_adjust=False, progress=False)
    c = h["Close"].squeeze().dropna()
    hi, lo = h["High"].squeeze().dropna(), h["Low"].squeeze().dropna()
    d = yf.download("BTC-USD", period="200d", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    last = float(c.iloc[-1])
    k = c.index.tz_convert("Asia/Seoul")
    print(f"- 지금 {last:,.0f} ({k[-1]:%m/%d %H:%M} KST)")
    for hrs in (1, 4, 12, 24, 48, 96):
        if len(c) > hrs:
            print(f"  · {hrs}시간 전 {float(c.iloc[-1-hrs]):,.0f} → {(last/float(c.iloc[-1-hrs])-1)*100:+.2f}%")
    print(f"- 최근 24시간 고가 {float(hi.tail(24).max()):,.0f} · 저가 {float(lo.tail(24).min()):,.0f} · 최근 96시간 저가 {float(lo.tail(96).min()):,.0f}")
    r = c.pct_change().dropna()
    print(f"- 1시간 변동 최근 24시간 {r.tail(24).std()*100:.2f}% · 최근 96시간 {r.tail(96).std()*100:.2f}%")
    ma20, ma50, ma100 = (float(d.rolling(n).mean().iloc[-1]) for n in (20, 50, 100))
    print(f"- 일봉: 20일선 {ma20:,.0f}({(last/ma20-1)*100:+.1f}%) · 50일선 {ma50:,.0f}({(last/ma50-1)*100:+.1f}%) · 100일선 {ma100:,.0f}({(last/ma100-1)*100:+.1f}%) · 30일 {(last/float(d.iloc[-31])-1)*100:+.1f}%")
    crash = last / ma50 - 1 <= -0.15 and last / float(d.iloc[-31]) - 1 <= -0.15
    print(f"- 급락 국면(50일선 −15% & 30일 −15%): {'예' if crash else '아니오'}")
    print("- 최근 일봉: " + ", ".join(f"{i:%m/%d} {v:,.0f}" for i, v in d.tail(7).items()))
    _ = np
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
