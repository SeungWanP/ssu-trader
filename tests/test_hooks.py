"""
훅 테스트 — 가짜 서버 응답으로 risk_guard / order_log 를 실제 실행해 본다. 네트워크 불필요.

  python tests/test_hooks.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# 시험은 실제 risk.json(주인이 정한 실전 값) 대신 고정된 1억 계좌 값으로 돈다
TEST_RISK = {"start_equity_krw": 100_000_000, "defensive_loss_pct": 5, "halt_loss_pct": 8, "max_order_krw": 15_000_000,
             "max_order_pct_of_equity": 15, "max_orders_per_day": 40, "max_convert_krw": 20_000_000, "allow_futures": False,
             "max_futures_leverage": 1, "allow_short": False, "fail_closed": True}

SRC = Path(__file__).resolve().parents[1]
NOW = int(time.time() * 1000)
NOTE = "모멘텀 2위·20일선 위, 신규 편입"

RULES = {"fxNow": {"usdkrw": {"rate": 1327.8}, "krwPerUsdt": 1326.17},
         "ledger": {"quoteStaleMs": 120000},
         "markets": {"kospi": {"label": "코스피", "open": True, "hours": "09:00–15:30", "feeBps": 15, "slipBps": 5},
                     "nasdaq": {"label": "나스닥", "open": False, "hours": "09:30–16:00 NY", "feeBps": 5, "slipBps": 3},
                     "crypto": {"label": "코인", "open": True, "hours": "24/7", "feeBps": 10, "slipBps": 2}},
         "futures": {"marks": [{"symbol": "BTCUSDT.P", "mark": 81814.36}]}}
QUOTES = [{"symbol": "005930", "market": "kospi", "price": 61000, "name": "삼성전자", "ts": NOW - 5000},
          {"symbol": "000660", "market": "kospi", "price": 1223000, "name": "SK하이닉스", "ts": NOW - 300000},
          {"symbol": "BTCUSDT", "market": "crypto", "price": 81800, "name": "BTCUSDT", "ts": NOW - 2000},
          {"symbol": "ETHUSDT", "market": "crypto", "price": 2400, "name": "ETHUSDT", "ts": NOW - 2000},
          {"symbol": "NVDA", "market": "nasdaq", "price": 180, "name": "NVIDIA", "ts": NOW - 2000}]


def me_row(equity=95_000_000, krw=60_000_000, usdt=3_000.0, transit=0):
    return [{"id": "s15", "nickname": "me", "equityKrw": equity, "returnPct": (equity / 1e8 - 1) * 100,
             "maxDrawdownPct": 1, "trades": 0, "conversions": 0, "tradeFeeKrw": 0, "fxCostKrw": 0,
             "wallets": {"KRW": krw, "USD": 0, "USDT": usdt}, "transitKrw": transit, "byMarket": {},
             "futuresEquityKrw": 0}]


class Env:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp())
        self.proj = self.dir / "proj"
        shutil.copytree(SRC, self.proj, ignore=shutil.ignore_patterns("journal", "state", "report", "__pycache__", "bot"))
        (self.proj / "journal").mkdir()
        r = json.loads((self.proj / "risk.json").read_text())
        r.update(TEST_RISK, nickname="me")
        (self.proj / "risk.json").write_text(json.dumps(r))
        self.fx = self.dir / "fx"
        self.fx.mkdir()
        self.put("api_rules", RULES)
        self.put("api_quotes", QUOTES)
        self.put("api_leaderboard", me_row())
        self.put("api_me", {"positions": [{"symbol": "005930", "qty": 100}]})
        self.n = 0

    def put(self, name, obj):
        (self.fx / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False))

    def run(self, hook, tool, inp, resp=None, token=False):
        self.n += 1
        ev = {"tool_name": f"mcp__paper__{tool}", "tool_use_id": f"t{self.n}", "tool_input": inp}
        if resp is not None:
            ev["tool_response"] = resp
        env = {**os.environ, "SSU_FIXTURES": str(self.fx), "CLAUDE_PROJECT_DIR": str(self.proj)}
        if token:
            env["SSU_TOKEN"] = "x"
        p = subprocess.run([sys.executable, str(self.proj / ".claude/hooks" / hook)], input=json.dumps(ev),
                           capture_output=True, text=True, env=env)
        return p.returncode, p.stderr.strip()

    def guard(self, tool, inp, **kw):
        return self.run("risk_guard.py", tool, inp, **kw)

    def log(self, tool, inp, resp):
        return self.run("order_log.py", tool, inp, resp=resp)

    def trades(self):
        p = self.proj / "journal" / "trades.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


PASS = FAIL = 0


def check(label, got, want_exit, want_text=""):
    global PASS, FAIL
    code, msg = got
    ok = code == want_exit and (want_text in msg)
    PASS += ok
    FAIL += not ok
    print(f"{'✓' if ok else '✗'} {label:<42} exit={code} {msg[:70] if not ok or code else ''}")


def main():
    e = Env()
    o = lambda **k: {"symbol": "005930", "side": "buy", "qty": 10, "note": NOTE, **k}  # noqa: E731

    print("── 기본 규칙")
    check("조회 도구는 통과", e.guard("get_portfolio", {}), 0)
    check("이유 없는 주문 차단", e.guard("place_order", {"symbol": "005930", "side": "buy", "qty": 1}), 2, "이유")
    check("짧은 이유 차단", e.guard("place_order", o(note="매수")), 2, "이유")
    check("정상 코스피 매수 통과", e.guard("place_order", o()), 0)
    check("1회 한도 초과 차단", e.guard("place_order", o(symbol="005930", qty=300)), 2, "1회 한도")
    check("서버에 없는 종목 차단", e.guard("place_order", o(symbol="FAKE")), 2, "거래 종목이 아닙니다")
    check("선물 차단", e.guard("futures_order", {"symbol": "BTCUSDT.P", "side": "long", "qty": 0.01,
                                                "leverage": 20, "note": NOTE}), 2, "선물")

    print("── 주문 전 확인 (브리프 최소 요구사항)")
    check("장 닫힌 나스닥 차단", e.guard("place_order", o(symbol="NVDA", qty=1)), 2, "장이 닫혀")
    check("120초 넘은 시세 차단", e.guard("place_order", o(symbol="000660", qty=1)), 2, "초 전 것")
    check("USDT 잔고 부족 차단", e.guard("place_order", o(symbol="BTCUSDT", qty=0.1)), 2, "잔고")
    check("USDT 잔고 안이면 통과", e.guard("place_order", o(symbol="BTCUSDT", qty=0.03)), 0)
    e.put("api_leaderboard", me_row(usdt=0, transit=5_000_000))
    check("환전 도착 전이면 안내와 함께 차단", e.guard("place_order", o(symbol="ETHUSDT", qty=1)), 2, "도착 전")
    e.put("api_leaderboard", me_row())
    check("공매도(보유 초과 매도) 차단", e.guard("place_order", o(side="sell", qty=150), token=True), 2, "공매도")
    check("보유 안 매도 통과", e.guard("place_order", o(side="sell", qty=50), token=True), 0)

    print("── 같은 거부 반복 방지")
    check("이유를 고쳐 다시 낸 주문은 통과", e.guard("place_order", o(qty=3)), 0)
    r1 = e.guard("place_order", o(symbol="ETHUSDT", qty=5))
    r2 = e.guard("place_order", o(symbol="ETHUSDT", qty=5))
    check("훅 차단 반복 시 횟수 안내", (r2[0], r2[1][-40:]), 2, "2번째 차단")
    rej = o(symbol="BTCUSDT", qty=0.02)
    e.log("place_order", rej, {"error": "최소 주문 수량 미달"})
    e.log("place_order", rej, {"error": "최소 주문 수량 미달"})
    check("서버 거부 2번 된 똑같은 주문 차단", e.guard("place_order", rej), 2, "서버에서 2번 거부")
    check("수량을 바꾸면 통과", e.guard("place_order", o(symbol="BTCUSDT", qty=0.025)), 0)
    check("다른 종목은 영향 없음", e.guard("place_order", o(symbol="005930", qty=1)), 0)

    print("── 환전")
    c = {"from": "KRW", "to": "USDT", "amount": 5_000_000, "note": "코인 바구니 자금 마련"}
    check("견적 없이 환전 차단", e.guard("convert", c), 2, "dryRun")
    check("dryRun 견적 통과", e.guard("convert", {**c, "dryRun": True}), 0)
    e.log("convert", {**c, "dryRun": True}, {"received": 3732.1})
    check("견적 뒤 환전 통과", e.guard("convert", c), 0)
    check("잔고보다 큰 환전 차단", e.guard("convert", {**c, "amount": 70_000_000}), 2, "")

    print("── 손실 단계 / 비상정지")
    e.put("api_leaderboard", me_row(equity=91_000_000))
    check("손실 9%: 매수 차단", e.guard("place_order", o(qty=1)), 2, "정지선")
    check("손실 9%: 매도 통과", e.guard("place_order", o(side="sell", qty=10), token=True), 0)
    e.put("api_leaderboard", me_row())
    (e.proj / "state").mkdir(exist_ok=True)
    (e.proj / "state" / "HALT").touch()
    check("HALT: 매도도 차단", e.guard("place_order", o(side="sell", qty=1)), 2, "HALT")
    (e.proj / "state" / "HALT").unlink()

    print("── 장부 기록")
    e.guard("place_order", o())
    e.log("place_order", o(), [{"type": "text", "text": json.dumps({"ok": True, "fillPrice": 61030.5, "fee": 915})}])
    e.log("place_order", o(symbol="NVDA"), {"error": "장 마감"})
    t = e.trades()
    spot = [x for x in t if x.get("kind") == "spot"]
    filled = [x for x in spot if x.get("status") == "체결" and x.get("symbol") == "005930"]
    ok1 = filled and filled[0]["price"] == 61030.5 and filled[0]["price_source"] == "fill" and filled[0]["note"] == NOTE
    ok2 = any(x.get("status") == "거부" for x in spot)
    ok3 = any(x.get("kind") == "convert" for x in t) is False  # 환전은 위에서 log 하지 않았음
    ok4 = (e.proj / "journal" / "trades").exists()
    for label, ok in (("체결가·이유가 장부에 남음", ok1), ("거부도 장부에 남음", ok2),
                      ("dryRun 견적은 장부에 안 남음", ok3), ("날짜별 거래 표 생성", ok4)):
        global PASS, FAIL
        PASS += bool(ok)
        FAIL += not ok
        print(f"{'✓' if ok else '✗'} {label}")
    blocked = (e.proj / "journal" / "blocked.jsonl").read_text().splitlines()
    print(f"  (막힌 시도 {len(blocked)}건이 blocked.jsonl 에 기록됨)")

    print("── 정지선 아래에서 숏 정리 (11/30)")
    r = json.loads((e.proj / "risk.json").read_text())
    r.update(allow_futures=True, max_futures_leverage=25)
    (e.proj / "risk.json").write_text(json.dumps(r))
    e.put("api_leaderboard", me_row(equity=89_000_000))
    fo = {"symbol": "BTCUSDT.P", "side": "buy", "qty": 0.1, "marginMode": "isolated", "leverage": 10, "note": NOTE}
    e.put("api_futures", {"positions": [{"symbol": "BTCUSDT.P", "qty": -1.0, "leverage": 10}]})
    check("손실 11% 숏 정리(선물 매수) 통과", e.guard("futures_order", fo, token=True), 0)
    check("숏보다 많이 사면(뒤집기) 차단", e.guard("futures_order", {**fo, "qty": 1.5}, token=True), 2, "정지선")
    e.put("api_futures", {"positions": []})
    check("포지션 없이 선물 매수 차단", e.guard("futures_order", {**fo, "qty": 0.11}, token=True), 2, "정지선")

    shutil.rmtree(e.dir)
    print(f"\n{PASS} 통과 · {FAIL} 실패")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
