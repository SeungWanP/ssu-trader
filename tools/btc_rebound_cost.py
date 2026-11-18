"""급락 국면 진입 → N일 보유, 선물 20% 2배 롱을 비용·장중 청산까지 넣어 다시 계산 (읽기만, 2026-11-16 주인 요청).
  비용: KRW→USDT 환전 1.05%(진입 때 한 번), 수수료+슬리피지 0.07%×레버리지(진입·청산), 바이낸스 실제 펀딩비(하루 합),
  청산: 진입 수량 고정, 어제 종가 기준 증거금으로 청산가 계산 → 그날 장중 저가가 닿으면 0 (backtest_overlay 와 같은 모델).
  python tools/btc_rebound_cost.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from backtest_endgame_grid import FD, FEE, FXC, MM, funding  # noqa: E402

L, W = 2.0, 0.2


def main() -> int:
    import yfinance as yf
    df = yf.download("BTC-USD", start="2014-09-17", auto_adjust=False, progress=False)
    C = df["Close"].squeeze().dropna()

    Lo = df["Low"].squeeze().reindex(C.index).values
    P = C.values
    ds = [d.strftime("%Y-%m-%d") for d in C.index]
    FU = funding()
    fd = FU["d"]
    Fd = lambda t: fd.get(ds[t], FD)  # noqa: E731 — 펀딩 자료 없는 날(2019-09 전)은 하루 0.03%

    ma50 = C.rolling(50).mean().values
    crash = np.array([t >= 50 and P[t] / ma50[t] - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15 for t in range(len(P))])

    def run(i, n):
        """i 종가에 진입, n일 뒤 종가에 청산. 반환 (선물 몫 수익, 장중 최대 하락, 청산 여부, 펀딩 합)."""
        V = 1 - FXC
        qty = V * L / P[i]
        V -= FEE * qty * P[i]
        Vm, worst, fsum = V, 0.0, 0.0
        for t in range(i + 1, i + n + 1):
            liq = (qty * P[t - 1] - Vm) / (qty * (1 - MM))
            worst = min(worst, (Vm + qty * (Lo[t] - P[t - 1])) / 1 - 1)
            if Lo[t] <= liq:
                return -1.0, -1.0, True, fsum
            f = qty * P[t - 1] * Fd(t)
            fsum += f
            Vm += qty * (P[t] - P[t - 1]) - f
        Vm -= FEE * qty * P[i + n]
        return Vm - 1, worst, False, fsum

    idx = np.where(crash)[0]
    lines = ["# 비트코인 급락 국면 반등 — 선물 20% 2배 롱, 비용·장중 청산 포함 (tools/btc_rebound_cost.py)", "",
             f"BTC-USD 일봉 {ds[0]}~{ds[-1]} · 급락 국면 날 {len(idx)}일 · 마지막 {ds[-1]} 종가 {P[-1]:,.0f} 급락={bool(crash[-1])} · 펀딩 {FU.get('src')}", "",
             f"비용: 환전 {FXC:.2%}(한 번) · 수수료+슬리피지 {FEE:.2%}×{L:.0f}배 진입·청산 · 실제 펀딩비 · 유지증거금 {MM:.1%} · 청산은 장중 저가", "",
             "| 보유 | 사례 | 겹치지 않는 사례 | 선물 몫 평균 | 선물 몫 중앙값 | 총자산 기여 평균 | 총자산 기여 중앙값 | 오른 비율 | 총자산 −1% 넘게 | 장중 최대 하락 중앙값(선물 몫) | 강제청산 | 펀딩비 평균(선물 몫) | 비교: 아무 날 총자산 기여 중앙값 |",
             "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for n in (3, 5, 7, 10, 14):
        ii = [i for i in idx if i + n < len(P)]
        R = [run(i, n) for i in ii]
        r = np.array([x[0] for x in R])
        wd = np.array([x[1] for x in R])
        lq = np.mean([x[2] for x in R])
        fs = np.mean([x[3] for x in R])
        ep, last = 0, -999
        for i in ii:
            if i - last > n:
                ep += 1
            last = i
        allr = np.array([run(i, n)[0] for i in range(60, len(P) - n)])
        lines.append(f"| {n}일 | {len(ii)} | {ep} | {r.mean():+.2%} | {np.median(r):+.2%} | {W*r.mean():+.2%} | {W*np.median(r):+.2%} | "
                     f"{np.mean(r > 0):.0%} | {np.mean(W*r < -0.01):.0%} | {np.median(wd):.1%} | {lq:.1%} | {fs:.2%} | {W*np.median(allr):+.2%} |")
    lines += ["", "- 총자산 기여 = 선물 몫 수익 × 20% (다른 몫 ×0.8 효과는 따로).",
              "- '겹치지 않는 사례' = 보유 기간이 서로 안 겹치게 센 급락 묶음 수 — 실질 표본 크기.",
              "- 한계: 일봉 고가·저가라 장중 순서 모름, 금액 충격 슬리피지 제외."]
    out = "\n".join(lines)
    print(out)
    p = ROOT / "report" / "market_checks_2026-11-16.md"
    p.write_text(p.read_text(encoding="utf-8") + "\n\n" + out + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
