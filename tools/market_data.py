"""
시세 데이터 — Yahoo Finance(yfinance) 일봉, 배당 미반영 종가(서버도 배당을 주지 않음).

  python tools/market_data.py           # 캐시 갱신 (처음엔 2000년부터 받아 수 분 걸림)
  python tools/market_data.py --full    # 처음부터 다시 받기

캐시: data/kospi_close.csv (행=날짜, 열=종목코드 + KS11)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = DATA / "kospi_close.csv"
UNIVERSE = ROOT / "state" / "universe_kospi.json"
BASE = "https://ssu-vibecoding-pnl-rank.lazzy.chat"
EPOCH = dt.date(1970, 1, 1)


def universe(exclude: set[str] | None = None) -> dict[str, str]:
    """서버에서 거래 가능한 코스피 종목 {코드: 이름}. 서버 실패 시 마지막 캐시."""
    exclude = exclude or set()
    try:
        with urllib.request.urlopen(BASE + "/api/quotes", timeout=10) as r:
            q = json.loads(r.read())
        uni = {x["symbol"]: x["name"] for x in q if x.get("market") == "kospi"}
        UNIVERSE.parent.mkdir(exist_ok=True)
        UNIVERSE.write_text(json.dumps(uni, ensure_ascii=False, indent=0), encoding="utf-8")
    except Exception:  # noqa: BLE001
        uni = json.loads(UNIVERSE.read_text(encoding="utf-8"))
    return {k: v for k, v in uni.items() if k not in exclude}


def _download(tickers: list[str], start: str):
    import yfinance as yf
    df = yf.download(tickers, start=start, interval="1d", auto_adjust=False, actions=False,
                     group_by="ticker", threads=True, progress=False)
    out = {}
    for t in tickers:
        try:
            s = df[t]["Close"] if len(tickers) > 1 else df["Close"]
        except KeyError:
            continue
        s = s.dropna()
        out[t] = {(d.date() if hasattr(d, "date") else d): float(v) for d, v in s.items() if v > 0}
    cut = complete_until()
    return {t: {d: v for d, v in o.items() if d <= cut} for t, o in out.items()}


def complete_until(now: dt.datetime | None = None) -> dt.date:
    """완성된 일봉의 마지막 날. 코스피는 15:30 마감 → 16:00(KST) 전이면 오늘 봉은 장중 가격이라 쓰지 않는다.
    (16:10 판단이 GitHub 지연으로 빠져 다음 날 14:00 주문 때 다시 돌 때, 장중 가격을 '종가'로 착각하지 않게)"""
    now = now or dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    today = now.date()
    return today if now.hour >= 16 else today - dt.timedelta(days=1)


def update(full: bool = False) -> Path:
    import csv
    cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))
    uni = universe(set(cfg.get("universe_exclude", [])))
    codes = sorted(uni)
    old: dict[str, dict] = {}
    start = "2000-01-01"
    if CACHE.exists() and not full:
        with CACHE.open(encoding="utf-8") as f:
            rd = csv.reader(f)
            head = next(rd)
            for row in rd:
                d = dt.date.fromisoformat(row[0])
                for k, v in zip(head[1:], row[1:]):
                    if v:
                        old.setdefault(k, {})[d] = float(v)
        last = max(old["KS11"]) if old.get("KS11") else dt.date(2000, 1, 1)
        start = (last - dt.timedelta(days=14)).isoformat()
        missing = [c for c in codes if c not in old]
        if missing:                                     # 새로 들어온 종목은 처음부터
            print(f"새 종목 {len(missing)}개 전체 기간 다운로드")
            got = _download([c + ".KS" for c in missing], "2000-01-01")
            for c in missing:
                old[c] = got.get(c + ".KS", {})
    print(f"다운로드: {start} 부터 {len(codes)}종목 + KS11")
    got = _download(["^KS11"] + [c + ".KS" for c in codes], start)
    old.setdefault("KS11", {}).update(got.get("^KS11", {}))
    for c in codes:
        old.setdefault(c, {}).update(got.get(c + ".KS", {}))
    dates = sorted(old["KS11"])
    DATA.mkdir(exist_ok=True)
    with CACHE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "KS11"] + codes)
        for d in dates:
            w.writerow([d.isoformat(), old["KS11"].get(d, "")] + [old.get(c, {}).get(d, "") for c in codes])
    print(f"→ {CACHE.relative_to(ROOT)}  {dates[0]} ~ {dates[-1]}  ({len(dates)}일)")
    return CACHE


def load(start: str = "2000-01-01"):
    """엔진 입력으로 변환: cal(일수), codes, PX(종목별 리스트), IDX."""
    import csv
    with CACHE.open(encoding="utf-8") as f:
        rd = csv.reader(f)
        head = next(rd)
        rows = [r for r in rd if r[0] >= start]
    codes = head[2:]
    cal = [(dt.date.fromisoformat(r[0]) - EPOCH).days for r in rows]
    nan = float("nan")
    IDX, last = [], nan
    for r in rows:
        v = float(r[1]) if r[1] else nan
        if v != v:
            v = last
        IDX.append(v)
        last = v
    PX = [[(float(r[2 + j]) if r[2 + j] else nan) for r in rows] for j in range(len(codes))]
    return cal, codes, PX, IDX


def day_to_date(d: int) -> str:
    return (EPOCH + dt.timedelta(days=d)).isoformat()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    try:
        update(a.full)
    except ImportError:
        sys.exit("yfinance 가 없습니다: python -m pip install yfinance")
