"""실시간 비트코인 1분 봉 차트 (읽기만): report/charts/btc_1m_<날짜시각>.png. 최근 8시간 + 20·60분 평균 + 우리 정리 구간."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import yfinance as yf  # noqa: E402

plt.rcParams["font.family"] = "NanumGothic"
KST = dt.timezone(dt.timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    d = yf.download("BTC-USD", period="2d", interval="1m", auto_adjust=False, progress=False)
    c = d["Close"].squeeze().dropna()
    c.index = c.index.tz_convert(KST)
    c = c[c.index >= c.index[-1] - dt.timedelta(hours=8)]
    now = c.index[-1]
    fig, ax = plt.subplots(figsize=(12, 5.5), dpi=130)
    ax.plot(c.index, c.values, lw=1.0, color="#1f6feb", label="비트코인 1분 봉 종가")
    ax.plot(c.index, c.rolling(20).mean(), lw=1.0, color="#e3a008", label="20분 평균")
    ax.plot(c.index, c.rolling(60).mean(), lw=1.0, color="#8250df", label="60분 평균")
    t0, t1 = dt.datetime(2026, 11, 30, 6, 39, tzinfo=KST), dt.datetime(2026, 11, 30, 7, 8, tzinfo=KST)
    if c.index[0] <= t0:
        ax.axvspan(t0, t1, color="#2da44e", alpha=0.15, label="숏 정리 06:39~07:07 (평균 59,458)")
    ax.axhline(60166, color="#cf222e", lw=0.8, ls="--", label="숏 평균 진입 60,166")
    last = float(c.iloc[-1])
    ax.annotate(f"{now:%H:%M}  {last:,.0f}", (now, last), xytext=(-90, 18), textcoords="offset points",
                arrowprops=dict(arrowstyle="->", lw=0.8), fontsize=9)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=KST))
    ax.set_title(f"비트코인 1분 봉 — 최근 8시간 (한국 시각, {now:%m/%d %H:%M} 기준)")
    ax.grid(alpha=0.3)
    ax.legend(loc="best", fontsize=8)
    out = ROOT / "report" / "charts" / f"btc_1m_{now:%Y-%m-%d_%H%M}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out)
    chg = {k: (last / float(c.iloc[-1 - k]) - 1) * 100 for k in (15, 60, 240)}
    print(f"- 차트: {out.relative_to(ROOT)}")
    print(f"- {now:%H:%M} {last:,.0f} · 15분 {chg[15]:+.2f}% · 1시간 {chg[60]:+.2f}% · 4시간 {chg[240]:+.2f}% · "
          f"8시간 고 {float(c.max()):,.0f} / 저 {float(c.min()):,.0f} · 20분 평균 {float(c.tail(20).mean()):,.0f} · 60분 평균 {float(c.tail(60).mean()):,.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
