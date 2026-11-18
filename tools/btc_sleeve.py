"""
비트코인 몫(현물) — N일선 추세 신호 (config sleeves.btc.ma, 11/16 주인 결정으로 50 → 100).

  python tools/btc_sleeve.py          # 일봉 갱신 → 신호 출력
  python tools/btc_sleeve.py --no-update

규칙 (config/strategy.json → sleeves.btc, 근거 report/multi_market_backtest.md)
  · 어제까지 '완성된' 일봉 종가(UTC 00:00 마감 = 한국 09:00) > 최근 50개 종가 평균 → 총자산의 20% 를 BTC 현물로
  · 아니면 0% — 판 돈은 USDT 로 둔다 (원화로 되돌리면 왕복 환전비용 2% 이상)
  · 레버리지·공매도 없음

시세: 바이낸스 BTCUSDT 일봉(서버 체결 기준과 같은 거래소). 실패하면 Yahoo BTC-USD.
캐시: data/btc_close.csv (date,close)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "btc_close.csv"
UTC = dt.timezone.utc


def _binance(start_ms: int) -> dict[str, float]:
    out, st = {}, start_ms
    now_ms = int(time.time() * 1000)
    for _ in range(10):
        url = f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&startTime={st}&limit=1000"
        with urllib.request.urlopen(url, timeout=15) as r:
            rows = json.loads(r.read())
        if not rows:
            break
        for k in rows:
            if k[6] < now_ms:                      # 마감된 봉만 (k[6] = 마감 시각)
                out[dt.datetime.fromtimestamp(k[0] / 1000, UTC).date().isoformat()] = float(k[4])
        st = rows[-1][0] + 86_400_000
        if len(rows) < 1000:
            break
    return out


def _yahoo() -> dict[str, float]:
    import yfinance as yf
    s = yf.download("BTC-USD", start="2017-01-01", interval="1d", auto_adjust=False, progress=False)["Close"]
    s = s.squeeze("columns") if hasattr(s, "squeeze") else s
    today = dt.datetime.now(UTC).date().isoformat()
    return {d.strftime("%Y-%m-%d"): float(v) for d, v in s.dropna().items() if d.strftime("%Y-%m-%d") < today}


def _coinbase(days: int = 6) -> dict[str, float]:
    """코인베이스 BTC-USD 일봉(UTC) — 마감된 봉만. 11/17 추가: GitHub 은 바이낸스가 막혀(451) Yahoo 로 받는데,
    09:10(UTC 00:10) 에는 Yahoo 에 전날 봉이 아직 없어서 하루 전 종가로 판단했다. 그 빈 날만 여기서 채운다."""
    now = dt.datetime.now(UTC)
    st = (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")
    url = f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400&start={st}&end={now.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    req = urllib.request.Request(url, headers={"User-Agent": "ssu-trader/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rows = json.loads(r.read())
    out = {}
    for t, _lo, _hi, _op, close, _v in rows:
        if t + 86_400 <= now.timestamp():                  # 마감된 봉만
            out[dt.datetime.fromtimestamp(t, UTC).date().isoformat()] = float(close)
    return out


def load() -> dict[str, float]:
    if not CACHE.exists():
        return {}
    with CACHE.open(encoding="utf-8") as f:
        return {r["date"]: float(r["close"]) for r in csv.DictReader(f)}


def update() -> dict[str, float]:
    old = load()
    start = (dt.date.fromisoformat(max(old)) - dt.timedelta(days=5)) if old else dt.date(2017, 8, 17)
    try:
        new = _binance(int(dt.datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp() * 1000))
        src = "binance"
    except Exception as e:  # noqa: BLE001
        print(f"! 바이낸스 실패 ({e}) — Yahoo 로 대신")
        new, src = _yahoo(), "yahoo"
    old.update(new)
    yday = (dt.datetime.now(UTC).date() - dt.timedelta(days=1)).isoformat()
    if yday not in old:                                    # 마감된 어제 봉이 아직 없으면(Yahoo 지연) 빈 날만 코인베이스로
        try:
            cb = _coinbase()
            add = {d: v for d, v in cb.items() if d not in old}
            old.update(add)
            if add:
                src += f"+coinbase({','.join(sorted(add))})"
        except Exception as e:  # noqa: BLE001
            print(f"! 코인베이스도 실패 ({e}) — 어제 봉 없이 판단 (하루 전 종가)")
    CACHE.parent.mkdir(exist_ok=True)
    with CACHE.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "close"])
        for d in sorted(old):
            w.writerow([d, old[d]])
    print(f"BTC 일봉 {len(old)}개 ({src}) · 마지막 {max(old)}")
    return old


def signal(closes: dict[str, float], ma: int = 50) -> dict:
    """마지막 완성 일봉 기준 신호. 백테스트(backtest_multi.trend, confirm=1)와 같은 정의."""
    ds = sorted(closes)
    if len(ds) < ma + 1:
        return {"ok": False, "reason": f"일봉 {len(ds)}개 — {ma + 1}개 이상 필요"}
    v = [closes[d] for d in ds]
    m = sum(v[-ma:]) / ma
    prev_m = sum(v[-ma - 1:-1]) / ma
    on, prev_on = v[-1] > m, v[-2] > prev_m
    return {"ok": True, "asof": ds[-1], "close": v[-1], "ma": round(m, 2), "ma_n": ma,
            "dist": round(v[-1] / m - 1, 4), "on": on, "prev_on": prev_on, "flipped": on != prev_on}


def crash_regime(closes: dict[str, float], ma: int = 50, drop: float = 0.15, lookback: int = 30) -> dict:
    """비트코인 급락 국면: 마지막 완성 일봉이 ma일선보다 drop 이상 아래 **그리고** lookback일 전 종가보다 drop 이상 아래.
    백테스트(backtest_overlay.crash, 사전 등록 9·11)와 같은 정의. 막바지 선물 '급락이면 롱' 규칙에 쓴다 (11/16 주인 결정)."""
    ds = sorted(closes)
    if len(ds) < max(ma, lookback) + 1:
        return {"ok": False, "reason": f"일봉 {len(ds)}개 — {max(ma, lookback) + 1}개 이상 필요"}
    v = [closes[d] for d in ds]
    m = sum(v[-ma:]) / ma
    d_ma, d_lb = v[-1] / m - 1, v[-1] / v[-1 - lookback] - 1
    return {"ok": True, "asof": ds[-1], "crash": d_ma <= -drop and d_lb <= -drop, "dist_ma": round(d_ma, 4),
            "ret_lb": round(d_lb, 4), "ma_n": ma, "lookback": lookback, "drop": drop}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-update", action="store_true")
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))["sleeves"]["btc"]
    closes = load() if a.no_update else update()
    s = signal(closes, cfg["ma"])
    if not s["ok"]:
        print("!", s["reason"])
        return
    print(f"{s['asof']} 종가 {s['close']:,.0f} USDT · {s['ma_n']}일선 {s['ma']:,.0f} ({s['dist']*100:+.1f}%) → "
          f"{'보유 ' + str(int(cfg['weight']*100)) + '%' if s['on'] else '현금(USDT)'}" + (" · 오늘 신호 바뀜" if s["flipped"] else ""))


if __name__ == "__main__":
    main()
