"""교수님 계좌가 나스닥100 을 얼마나 따라가나 (읽기만, 2026-11-27 주인 질문). 서버 자산 곡선(/api/curves) × 나스닥100·원달러.
  python tools/rival_beta.py
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ssu_api as api  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))


def main() -> int:
    import pandas as pd
    import yfinance as yf
    raw = None
    for h in (720, 336, 168):
        try:
            raw = api.get(f"/api/curves?hours={h}", auth=False)
            print(f"- curves hours={h}: {type(raw).__name__} {len(raw) if hasattr(raw, '__len__') else ''}")
            break
        except Exception as e:  # noqa: BLE001
            print(f"- curves hours={h}: {type(e).__name__}")
    txt = json.dumps(raw, ensure_ascii=False)
    print("- 모양:", txt[:500])
    series = raw.get("curves", raw) if isinstance(raw, dict) else raw
    cur = None
    if isinstance(series, dict):
        cur = series.get("testcrew") or next((v for k, v in series.items() if "testcrew" in k), None)
    elif isinstance(series, list):
        cur = next((s for s in series if s.get("id") == "testcrew" or s.get("nickname") == "김장군"), None)
        cur = cur and (cur.get("points") or cur.get("curve") or cur.get("data"))
    if not cur:
        print("- 교수님 곡선을 못 찾음")
        return 0
    pts = [(p["t"] if isinstance(p, dict) else p[0], p["v"] if isinstance(p, dict) else p[1]) for p in cur] if isinstance(cur[0], (dict, list)) else []
    if not pts and isinstance(cur, list) and isinstance(cur[0], dict):
        k = list(cur[0].keys())
        print("- 점 키:", k)
        return 0
    s = pd.Series([v for _, v in pts], index=pd.to_datetime([t for t, _ in pts], unit="ms", utc=True)).sort_index()
    print(f"- 교수님 곡선 {len(s)}점 · {s.index[0].tz_convert(KST):%m/%d %H:%M} ~ {s.index[-1].tz_convert(KST):%m/%d %H:%M} · 처음 {s.iloc[0]:,.0f} → 지금 {s.iloc[-1]:,.0f}")
    nd = yf.download("^NDX", period="1mo", interval="1h", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    fx = yf.download("KRW=X", period="1mo", interval="1h", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    # 미국 장 마감 시각(대략)마다 교수님 값·나스닥 종가로 일간 비교
    ndd = yf.download("^NDX", period="2mo", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    rows = []
    for d, c in ndd.items():
        t_close = pd.Timestamp(d.date()).tz_localize("America/New_York") + pd.Timedelta(hours=16, minutes=5)
        v = s[s.index <= t_close.tz_convert("UTC")]
        if len(v) and t_close.tz_convert("UTC") >= s.index[0]:
            rows.append((d.date(), float(c), float(v.iloc[-1])))
    df = pd.DataFrame(rows, columns=["d", "ndx", "prof"]).drop_duplicates("d").set_index("d")
    r = df.pct_change().dropna()
    print("\n| 미국 날짜 | 나스닥100 | 교수님 계좌 | 교수님 ÷ (나스닥 × 0.46) |")
    print("|---|---:|---:|---:|")
    for d, x in r.iterrows():
        rat = x.prof / (x.ndx * 0.46) if abs(x.ndx) > 0.002 else float("nan")
        print(f"| {d} | {x.ndx*100:+.2f}% | {x.prof*100:+.2f}% | {rat:.2f} |")
    if len(r) >= 3:
        b = np.polyfit(r.ndx, r.prof, 1)[0]
        print(f"\n- 교수님 계좌 하루 수익 = 나스닥100 × **{b:.3f}** (회귀, {len(r)}일) → 나스닥 비중 46% 로 나누면 보유 종목 베타 **{b/0.46:.2f}** · 상관 {np.corrcoef(r.ndx, r.prof)[0,1]:.2f}")
        tot_n = df.ndx.iloc[-1] / df.ndx.iloc[0] - 1
        tot_p = df.prof.iloc[-1] / df.prof.iloc[0] - 1
        print(f"- 같은 기간 누적: 나스닥100 {tot_n*100:+.2f}% · 교수님 계좌 {tot_p*100:+.2f}%")
    _ = (nd, fx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
