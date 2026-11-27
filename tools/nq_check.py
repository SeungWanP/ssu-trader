"""나스닥 선물이 오르면 교수님에게 역전되나 (읽기만, 2026-11-27 주인 질문). python tools/nq_check.py"""
from __future__ import annotations

import yfinance as yf


def main() -> int:
    for t, n in (("NQ=F", "나스닥100 선물"), ("^NDX", "나스닥100 지수"), ("BTC-USD", "비트코인"), ("KRW=X", "원달러")):
        try:
            h = yf.Ticker(t).history(period="5d", interval="1h")
            d = yf.Ticker(t).history(period="10d")
            last = float(h["Close"].dropna().iloc[-1])
            when = h.index[-1].tz_convert("Asia/Seoul").strftime("%m/%d %H:%M")
            prev = float(d["Close"].dropna().iloc[-2]) if t != "^NDX" else float(d["Close"].dropna().iloc[-1])
            ref = "전 거래일 종가" if t != "^NDX" else "마지막 종가"
            print(f"- {n}: {last:,.2f} ({when} KST) · {ref} {prev:,.2f} 대비 {(last/prev-1)*100:+.2f}% · 최근 일봉 " +
                  ", ".join(f"{i.strftime('%m/%d')} {v:,.0f}" for i, v in d["Close"].dropna().tail(4).items()))
        except Exception as e:  # noqa: BLE001
            print(f"- {n}: {type(e).__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
