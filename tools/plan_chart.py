"""막바지 숏 계획 분봉 그래프 (읽기만, 2026-11-28 주인 요청).
  5분 봉 3일 + 1분 봉 6시간, 진입가·교수님 추월 정리선·20등 안전장치선·최근 고저·청산가.
  python tools/plan_chart.py → report/charts/plan_2026-11-28.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def main() -> int:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for f in ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf",):
        if Path(f).exists():
            font_manager.fontManager.addfont(f)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=f).get_name()
    plt.rcParams["axes.unicode_minus"] = False
    import yfinance as yf
    import ssu_api as api
    nick = json.loads((ROOT / "risk.json").read_text(encoding="utf-8"))["nickname"]
    raw = api.get("/api/leaderboard", auth=False)
    rows = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("leaderboard") or [])
    srt = sorted(rows, key=lambda r: -float(r.get("equityKrw") or 0))
    us = next(r for r in srt if r.get("nickname") == nick)
    pf = next(r for r in srt if r.get("id") == "testcrew")
    r21 = srt[20]
    our, prof, ret21 = float(us["returnPct"]), float(pf["returnPct"]), float(r21["returnPct"])
    gap = prof - our
    m5 = yf.download("BTC-USD", period="1d", interval="5m", auto_adjust=False, progress=False)
    m1 = yf.download("BTC-USD", period="1d", interval="1m", auto_adjust=False, progress=False)
    c5, c1 = m5["Close"].squeeze().dropna(), m1["Close"].squeeze().dropna().tail(360)
    hi3, lo3 = float(m5["High"].squeeze().max()), float(m5["Low"].squeeze().min())
    P0 = float(c1.iloc[-1])
    N, C = 1.20, 0.001
    pos = next((x for x in (api.get("/api/futures").get("positions") or []) if x.get("symbol") == "BTCUSDT.P"), None)
    cost = C * (0.379 + N) * 100                          # 롱 정리 + 숏 진입 비용 (%p)
    need_up = gap + 0.3 + cost + C * N * 100             # 교수님 0.3%p 앞서 정리(정리 비용 포함)까지 벌어야 할 %p
    lock_px = P0 * (1 - need_up / (N * 100))
    cost2 = C * (0.379 + 1.5) * 100
    lock2 = P0 * (1 - (gap + 0.3 + cost2 + C * 150) / 150)
    liq2 = P0 * (1 + 1 / 20 - 0.010)
    L = 25
    liq_px = P0 * (1 + 1 / L - 0.010)                    # 25배 격리, 유지증거금 1% (등급 가정) → 서버가 즉시 강제청산 = 손절
    floor = round(our - N * 100 / L - cost, 2)
    held = bool(pos and float(pos.get("qty") or 0) < 0)
    if held:                                             # 실제 숏 보유 중: 서버 청산가, 추월선은 지금 가격 기준(이미 진입 비용 냄)
        liq_px = float(pos["liquidationPrice"])
        nq = abs(float(pos["qty"])) * P0 * 1336 / 1e10 * 100        # 지금 명목(총자산 대비 %, 대략)
        lock_px = P0 * (1 - (gap + 0.3 + C * N * 100) / nq)
        floor = round(our - (liq_px / P0 - 1) * nq - float(pos["unrealized"] or 0) * 1336 / 1e8 * 0, 2)
    guard_px = liq_px
    k = lambda ix: ix.tz_convert("Asia/Seoul")  # noqa: E731
    fig, ax = plt.subplots(2, 1, figsize=(11, 8.2), gridspec_kw={"height_ratios": [3, 2]})
    a = ax[0]
    a.plot(k(c5.index), c5.values, lw=1.1, color="#3b6ea8", label="비트코인 5분 봉 종가")
    for y, col, lab in ((P0, "#222", f"지금 {P0:,.0f}" + (f" · 숏 진입 평균 {float(pos['entry']):,.0f}" if held else "")), (lock_px, "#1a9850", f"교수님 0.3%p 추월 → 전부 정리 약 {lock_px:,.0f} ({(lock_px/P0-1)*100:+.1f}%)"),
                        (guard_px, "#d73027", (f"강제청산(서버) {guard_px:,.0f} ({(guard_px/P0-1)*100:+.1f}%) → 약 {floor:+.1f}%" if held else f"[120%·25배] 강제청산 = 손절 {guard_px:,.0f} ({(guard_px/P0-1)*100:+.1f}%) · 잃는 것 증거금 {N*100/L:.1f}%p → 약 {floor:+.1f}%")),
                        (lo3, "#999", f"3일 저가 {lo3:,.0f}"), (hi3, "#999", f"3일 고가 {hi3:,.0f}")):
        a.axhline(y, color=col, lw=1.3 if col != "#999" else 0.8, ls="-" if col in ("#222",) else "--")
        a.text(k(c5.index)[0], y, " " + lab, va="bottom", fontsize=9, color=col)
    a.set_title(f"숏 142 BTC·25배 보유 중 — 우리 {our:+.2f}% · 교수님 {prof:+.2f}% (차이 {gap:.2f}%p) · 21등 {ret21:+.2f}%  ({k(c1.index)[-1]:%m/%d %H:%M} KST)", fontsize=11)
    a.set_ylabel("USDT")
    a.grid(alpha=0.25)
    b = ax[1]
    b.plot(k(c1.index), c1.values, lw=1.0, color="#3b6ea8")
    b.plot(k(c1.index), c1.rolling(60).mean().values, lw=1.0, color="#f28e2b", label="60분 평균")
    b.axhline(P0, color="#222", lw=1)
    b.set_title("1분 봉 최근 6시간", fontsize=10)
    b.legend(loc="upper right", fontsize=8)
    b.grid(alpha=0.25)
    fig.text(0.01, 0.005, f"증거금 총자산의 {N*100/L:.1f}% · 21등 {ret21:+.2f}% 보다 위에서 멈춤 · 교수님 추월 확인 매시 23·53분 · 근거 사전 등록 16-13·16-14·16-15", fontsize=8.5, color="#555")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    out = ROOT / "report" / "charts"
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / "plan_2026-11-28.png", dpi=130)
    print(f"- 지금 {P0:,.0f} · 우리 {our:+.2f}% · 교수님 {prof:+.2f}% · 차이 {gap:.2f}%p · 21등 {ret21:+.2f}%")
    print(f"- 교수님 추월 정리선 {lock_px:,.0f} ({(lock_px/P0-1)*100:+.2f}%) · 25배 강제청산 {liq_px:,.0f} ({(liq_px/P0-1)*100:+.2f}%) → 그때 수익률 약 {floor:+.2f}%")
    print(f"- [150%·20배] 추월 정리 {lock2:,.0f} ({(lock2/P0-1)*100:+.2f}%) · 강제청산 {liq2:,.0f} ({(liq2/P0-1)*100:+.2f}%)")
    print(f"- 1분 봉: 15분 {(P0/float(c1.iloc[-16])-1)*100:+.2f}% · 60분 {(P0/float(c1.iloc[-61])-1)*100:+.2f}% · 6시간 고저 {float(c1.max()):,.0f}/{float(c1.min()):,.0f}")
    print(f"- 3일 고저 {hi3:,.0f} / {lo3:,.0f} · 비용 {cost:.2f}%p")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
