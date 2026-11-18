"""
코스피 모멘텀 점수 계산 (스크리너·백테스트 공용).

점수 = (63일 수익률 + 126일 수익률) / 2 ÷ 63일 변동성  — 위험 대비 추세 강도
필터 = 종가 > 60일선, 20일선 > 60일선  (상승 추세인 종목만)
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))

BOND_ETFS = {"114260", "365780", "385560"}
BASE = "https://ssu-vibecoding-pnl-rank.lazzy.chat"


def kospi_universe() -> dict[str, str]:
    """서버에서 거래 가능한 코스피 종목 {코드: 이름} (국채 ETF 제외)."""
    cache = ROOT / "state" / "universe_kospi.json"
    try:
        with urllib.request.urlopen(BASE + "/api/quotes", timeout=10) as r:
            q = json.loads(r.read())
        uni = {x["symbol"]: x["name"] for x in q if x["market"] == "kospi" and x["symbol"] not in BOND_ETFS}
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps(uni, ensure_ascii=False))
        return uni
    except Exception:  # noqa: BLE001
        return json.loads(cache.read_text())


def load_closes(codes: list[str], years: int = 3) -> pd.DataFrame:
    """종목별 종가 표. bot/data.py 캐시를 쓰고 없으면 pykrx 로 받는다."""
    import data as D

    cols = {}
    for c in codes:
        try:
            df = D.get(c) if (D.DATA_DIR / f"{c}_1d.csv").exists() else D.fetch_krx(c, years=years)
            cols[c] = df["close"]
        except Exception as e:  # noqa: BLE001
            print(f"  ! {c} 시세 실패: {e}", file=sys.stderr)
    return pd.DataFrame(cols).sort_index()


def scores(closes: pd.DataFrame) -> pd.DataFrame:
    """각 날짜·종목의 점수와 필터 통과 여부. 그날 종가까지만 사용 (미래 정보 없음)."""
    r63 = closes / closes.shift(63) - 1
    r126 = closes / closes.shift(126) - 1
    vol = closes.pct_change().rolling(63).std() * np.sqrt(252)
    ma20, ma60 = closes.rolling(20).mean(), closes.rolling(60).mean()
    score = ((r63 + r126) / 2) / vol.replace(0, np.nan)
    ok = (closes > ma60) & (ma20 > ma60)
    return pd.concat({"score": score, "ok": ok, "r63": r63, "r126": r126, "vol": vol,
                      "ma20": ma20, "ma60": ma60, "close": closes}, axis=1)


def rank_on(sc: pd.DataFrame, date) -> pd.DataFrame:
    row = sc.loc[date]
    t = row.unstack(0)
    t = t[t["score"].notna()].copy()
    t["ok"] = t["ok"].astype(bool)
    return t.sort_values("score", ascending=False)
