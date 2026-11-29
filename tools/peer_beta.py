"""다른 계좌가 비트코인에 얼마나 같이 움직이나 (읽기만, 11/29 주인 요청). python tools/peer_beta.py s28"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402


def main() -> int:
    import pandas as pd
    import yfinance as yf
    ids = sys.argv[1:] or ["s28", "s32"]
    raw = api.get("/api/curves?hours=48", auth=False)
    series = raw.get("curves", raw) if isinstance(raw, dict) else raw
    bt = yf.download("BTC-USD", period="5d", interval="1h", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    for pid in ids:
        cur = series.get(pid) if isinstance(series, dict) else next((s.get("points") or s.get("curve") or s.get("data") for s in series if s.get("id") == pid), None)
        if not cur:
            print(f"- {pid}: 곡선 없음")
            continue
        pts = [(p["t"], p["v"]) if isinstance(p, dict) else (p[0], p[1]) for p in cur]
        s = pd.Series([v for _, v in pts], index=pd.to_datetime([t for t, _ in pts], unit="ms", utc=True)).sort_index()
        s = s[~s.index.duplicated()]
        j = pd.concat([s.rename("e"), bt.rename("b")], axis=1).sort_index().ffill().dropna()
        j = j[j.index >= s.index[-1] - pd.Timedelta(hours=36)]
        h = j.resample("1h").last().dropna()
        r = pd.DataFrame({"e": h.e.diff() / 1e8, "b": h.b.pct_change() * 100}).dropna()   # e: 총자산 변화 %p(100억 기준) · b: 비트코인 %
        print(f"\n## {pid} — 최근 36시간 1시간 단위 ({len(r)}개)")
        for t, x in h.tail(14).iterrows():
            print(f"  {t.tz_convert('Asia/Seoul'):%m/%d %H:%M}  총자산 {x.e/1e8:,.2f}억  비트코인 {x.b:,.0f}")
        if len(r) >= 4:
            act = r[r.e.abs() > 0.005]
            b = np.polyfit(r.b, r.e, 1)[0]
            print(f"- 비트코인 1% 당 총자산 {b:+.2f}%p (전체 {len(r)}시간) · 움직인 시간만 {np.polyfit(act.b, act.e, 1)[0] if len(act) >= 3 else float('nan'):+.2f}%p ({len(act)}시간) · 상관 {np.corrcoef(r.b, r.e)[0,1]:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
