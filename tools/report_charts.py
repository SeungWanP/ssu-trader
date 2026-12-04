"""최종 보고서 그림 (읽기만): report/final/*.png
 1) 수익률·순위 곡선 11/10~11/30 + 주요 사건  2) 11/30 하루 비트코인 5분 봉 + 우리 포지션 변화"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

plt.rcParams["font.family"] = "NanumGothic"
plt.rcParams["axes.unicode_minus"] = False
KST = dt.timezone(dt.timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "report" / "final"
OUT.mkdir(parents=True, exist_ok=True)
T = lambda s: pd.Timestamp(s, tz="Asia/Seoul")  # noqa: E731


def curve():
    e = pd.read_csv(ROOT / "journal" / "equity_history.csv", parse_dates=["ts"])
    e["ts"] = pd.to_datetime(e["ts"], utc=True).dt.tz_convert("Asia/Seoul")
    e = e[e.ts <= T("2026-11-30 21:20")]
    extra = pd.DataFrame({"ts": [T("2026-11-30 22:25"), T("2026-11-30 23:20"), T("2026-11-30 23:50"), T("2026-11-30 23:55")],
                          "return_pct": [-4.6, -13.05, -7.96, -12.55], "rank": [None, None, None, 19]})
    e = pd.concat([e[["ts", "return_pct", "rank"]], extra]).sort_values("ts").reset_index(drop=True)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 7.5), dpi=150, sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    a1.plot(e.ts, e.return_pct, color="#1f6feb", lw=1.6)
    a1.axhline(0, color="#888", lw=0.7)
    ev = [("2026-11-11 15:04", "사고 1: 산 종목 되팜"), ("2026-11-17 09:52", "막바지 선물 2배 롱"),
          ("2026-11-21 10:40", "-7.3% (비트코인 급락)"), ("2026-11-24 18:04", "목표 '20등 안', 3배로"),
          ("2026-11-26 09:24", "교수님 추월"), ("2026-11-28 22:46", "롱에서 숏 25배로"),
          ("2026-11-30 06:39", "교수님 +3.3%p, 자동 정리"), ("2026-11-30 15:04", "공식 기준 확인, 롱 3배"),
          ("2026-11-30 23:20", "다른 대화: 16.7배 롱")]
    for i, (t, s) in enumerate(ev):
        tt = T(t)
        y = float(e.loc[(e.ts - tt).abs().idxmin(), "return_pct"]) if len(e) else 0
        a1.annotate(s, (tt, y), xytext=(0, 26 if i % 2 == 0 else -30), textcoords="offset points", fontsize=8,
                    ha="center", arrowprops=dict(arrowstyle="-", lw=0.6, color="#555"))
        a1.plot([tt], [y], "o", color="#cf222e", ms=4)
    a1.set_ylabel("수익률 (%)")
    a1.set_title("배스킨로빈슨 수익률 11/10 ~ 11/30 (최종 19등 -12.55%)")
    a1.grid(alpha=0.3)
    r = e.dropna(subset=["rank"])
    a2.step(r.ts, r["rank"], where="post", color="#8250df")
    a2.axhline(20.5, color="#cf222e", ls="--", lw=0.8)
    a2.axhline(10.5, color="#2da44e", ls="--", lw=0.8)
    a2.text(r.ts.iloc[0], 20.7, "20등 선 (가산점 10점)", fontsize=8, color="#cf222e", va="bottom")
    a2.text(r.ts.iloc[0], 10.7, "10등 선 (20점)", fontsize=8, color="#2da44e", va="bottom")
    a2.invert_yaxis()
    a2.set_ylim(23.5, 8)
    a2.set_ylabel("순위")
    a2.grid(alpha=0.3)
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d", tz=KST))
    fig.tight_layout()
    fig.savefig(OUT / "1_수익률_순위.png")


def last_day():
    import yfinance as yf
    d = yf.download("BTC-USD", start="2026-11-29", end="2026-12-02", interval="5m", auto_adjust=False, progress=False)
    c = d["Close"].squeeze().dropna()
    c.index = c.index.tz_convert("Asia/Seoul")
    c = c[(c.index >= T("2026-11-30 00:00")) & (c.index <= T("2026-12-01 00:10"))]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 7), dpi=150, sharex=True, gridspec_kw={"height_ratios": [3, 1.4]})
    a1.plot(c.index, c.values, color="#1f6feb", lw=1.1)
    a1.set_title("11/30 마지막 날 — 비트코인 5분 봉과 우리 선물 포지션")
    a1.set_ylabel("비트코인 (USDT)")
    a1.grid(alpha=0.3)
    for t0, t1, col, lab in (("2026-11-30 06:39", "2026-11-30 07:07", "#2da44e", "숏 정리 528건"),
                             ("2026-11-30 15:04", "2026-11-30 15:16", "#cf222e", "사고 16"),
                             ("2026-11-30 23:50", "2026-11-30 23:58", "#555", "전량 정리")):
        a1.axvspan(T(t0), T(t1), color=col, alpha=0.18, label=lab)
    a1.legend(fontsize=8, loc="upper right")
    # 명목 (총자산 배수, + 롱 / - 숏)
    steps = [("2026-11-30 00:00", -2.1), ("2026-11-30 04:09", -3.0), ("2026-11-30 04:38", -5.7), ("2026-11-30 06:39", 0),
             ("2026-11-30 15:04", 3.0), ("2026-11-30 15:12", 1.86), ("2026-11-30 15:30", 3.0), ("2026-11-30 21:18", 4.0),
             ("2026-11-30 22:25", 7.8), ("2026-11-30 23:20", 16.7), ("2026-11-30 23:50", 7.9), ("2026-11-30 23:55", 0),
             ("2026-12-01 00:10", 0)]
    xs, ys = [T(t) for t, _ in steps], [v for _, v in steps]
    a2.step(xs, ys, where="post", color="#8250df", lw=1.4)
    a2.axhline(0, color="#888", lw=0.7)
    a2.set_ylabel("명목 (총자산 배)\n+롱 / -숏")
    a2.grid(alpha=0.3)
    for t, v, s in (("2026-11-30 04:38", -5.7, "숏 5.7배"), ("2026-11-30 15:30", 3.0, "롱 3배"),
                    ("2026-11-30 21:18", 4.0, "4배"), ("2026-11-30 23:20", 16.7, "16.7배")):
        a2.annotate(s, (T(t), v), xytext=(4, 4), textcoords="offset points", fontsize=8)
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=KST))
    fig.tight_layout()
    fig.savefig(OUT / "2_마지막날_비트코인_포지션.png")


if __name__ == "__main__":
    curve()
    last_day()
    print("- 그림:", ", ".join(p.name for p in sorted(OUT.glob("*.png"))))
