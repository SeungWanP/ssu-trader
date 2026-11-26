"""교수님 나스닥 변동을 비트코인으로 상쇄할 수 있나 (읽기만, 2026-11-26 주인 질문).
  최근 일봉으로 교수님(나스닥100×원달러 46%)과 우리(USDT 보유 + 비트코인 명목 n)의 '차이'의 하루 변동을 비교.
  python tools/hedge_check.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ssu_api as api  # noqa: E402


def main() -> int:
    import pandas as pd
    import yfinance as yf
    raw = api.get("/api/leaderboard", auth=False)
    rows = raw if isinstance(raw, list) else (raw.get("rows") or raw.get("leaderboard") or [])
    nick = json.loads((ROOT / "risk.json").read_text(encoding="utf-8"))["nickname"]
    for r in rows:
        if r.get("nickname") == nick or r.get("id") == "testcrew":
            print(json.dumps({k: v for k, v in r.items() if k not in ("teammates",)}, ensure_ascii=False)[:700])
    d = yf.download(["^NDX", "KRW=X", "BTC-USD"], period="400d", auto_adjust=False, progress=False)["Close"]
    nd = d["^NDX"].dropna()
    fx = d["KRW=X"].dropna()
    bt = d["BTC-USD"].dropna()
    idx = nd.index.intersection(fx.index).intersection(bt.index)
    r = pd.DataFrame({"n": nd.reindex(idx).pct_change(), "f": fx.reindex(idx).pct_change(), "b": bt.reindex(idx).pct_change()}).dropna()
    for lab, w in (("최근 60거래일", r.tail(60)), ("최근 250거래일", r.tail(250))):
        prof = 0.46 * ((1 + w["n"]) * (1 + w["f"]) - 1)          # 교수님: 나스닥 46% (원화 평가)
        btk = (1 + w["b"]) * (1 + w["f"]) - 1                     # 비트코인 원화 평가 (USDT≈USD)
        print(f"\n## {lab} (미국 거래일만)")
        print(f"- 하루 변동: 나스닥100 {w['n'].std()*100:.2f}% · 비트코인 {w['b'].std()*100:.2f}% · 원달러 {w['f'].std()*100:.2f}% · 교수님 계좌 {prof.std()*100:.2f}%")
        print(f"- 상관: 비트코인–나스닥 {np.corrcoef(w['b'], w['n'])[0,1]:.2f} · 비트코인(원화)–교수님 {np.corrcoef(btk, prof)[0,1]:.2f}")
        h = np.cov(btk, prof)[0, 1] / btk.var()
        print(f"- 차이(우리−교수님)를 가장 작게 하는 비트코인 명목 = 총자산의 **{h*100:.0f}%** (상쇄되는 몫 {np.corrcoef(btk, prof)[0,1]**2*100:.0f}%)")
        print("| 우리 비트코인 명목 | USDT 보유 | 차이의 하루 변동 |")
        print("|---:|---:|---:|")
        for n in (0.0, h, 0.40):
            for u in (0.0, 0.46):
                ours = n * btk + u * w["f"]
                print(f"| {n*100:.0f}% | {u*100:.0f}% | {(ours - prof).std()*100:.2f}%p |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
