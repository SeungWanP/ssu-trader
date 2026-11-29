"""막바지 선물 시험 — 주문 계획 규칙과 자동 실행기 흐름(가짜 서버).  python tests/test_endgame.py"""
from __future__ import annotations

import datetime as dt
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
sys.path.insert(0, str(SRC / "tools"))
from plan_orders import fut_state, plan_endgame  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    if not cond:
        print("✗", name)


RISK = {"max_order_krw": 15_000_000, "max_order_pct_of_equity": 15, "max_convert_krw": 20_000_000}
E, MARK, KPU = 100_000_000, 80_000.0, 1350.0
EG = {"active": True, "start": "2026-11-23", "end": "2026-11-30", "weight": 0.2, "leverage": 3, "symbol": "BTCUSDT.P",
      "margin_mode": "isolated", "ma_n": 50, "side": "long", "close": 82000, "ma": 80000, "flipped": False, "ok": True}

# 1. 처음 들어갈 때: 환전 → 이체 → 분할 주문
st, _ = plan_endgame(EG, 0.0, 0.0, 0.0, E, MARK, KPU, RISK, False)
kinds = [x["type"] for x in st]
check("순서: 환전 → 이체 → 주문", kinds.index("fut_transfer") > kinds.index("convert") and kinds[-1] == "fut_order")
orders = [x for x in st if x["type"] == "fut_order"]
qty = sum(x["qty"] for x in orders)
check("명목 = 증거금 2,000만원 × 3배 ≈ 6,000만원", abs(qty * MARK * KPU - 60_000_000) < 600_000)
check("주문 한 번 명목 ≤ 1,500만원", all(x["est_krw"] <= 15_000_000 for x in orders))
check("격리·3배·롱", all(x["marginMode"] == "isolated" and x["leverage"] == 3 and x["side"] == "buy" for x in orders))
tr = next(x for x in st if x["type"] == "fut_transfer")
check("이체 금액 ≈ 2,000만원어치 USDT", abs(tr["amount"] * KPU - 20_000_000) < 20_000)

# 2. 이미 같은 방향이면 아무것도 안 함
st, sk = plan_endgame(EG, 0.7, 0.0, 0.0, E, MARK, KPU, RISK, True)
check("같은 방향 유지", st == [] and sk)

# 3. 방향이 바뀌면 청산 후 반대로 (증거금 재사용, 환전·이체 없음)
st, _ = plan_endgame({**EG, "side": "short", "close": 78000}, 0.7, 0.0, 0.0, E, MARK, KPU, RISK, True)
check("뒤집기: 먼저 청산(매도 0.7)", st and st[0]["side"] == "sell" and abs(sum(x["qty"] for x in st if "청산" in x["note"]) - 0.7) < 1e-3)
check("뒤집기: 환전·이체 없음", not [x for x in st if x["type"] != "fut_order"])
check("뒤집기: 숏 새로 진입", [x for x in st if "청산" not in x["note"] and x["side"] == "sell"])

# 4. 기간 끝 → 청산만
st, _ = plan_endgame({**EG, "active": False, "side": None, "weight": 0}, -0.5, 0.0, 0.0, E, MARK, KPU, RISK, True)
check("기간 끝: 숏 0.5 되사기만", len(st) >= 1 and all(x["side"] == "buy" for x in st) and abs(sum(x["qty"] for x in st) - 0.5) < 1e-3)

# 5. 강제청산된 뒤에는 다시 안 들어감
st, sk = plan_endgame(EG, 0.0, 0.0, 0.0, E, MARK, KPU, RISK, True)
check("청산 뒤 재진입 안 함", st == [] and "강제청산" in sk[0])

# 6. 응답 파싱
check("포지션·지갑 읽기", fut_state({"wallet": {"USDT": {"available": 123.4}}, "positions": [{"symbol": "BTCUSDT.P", "qty": 0.5, "side": "short"}]}, "BTCUSDT.P") == (-0.5, 123.4))

# 7. 자동 실행기 전체 흐름 (가짜 서버)
NOW = int(time.time() * 1000)
TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
d = Path(tempfile.mkdtemp())
proj = d / "p"
shutil.copytree(SRC, proj, ignore=shutil.ignore_patterns("journal", "state", "report", "__pycache__", "bot", "data"))
for x in ("journal", "state"):
    (proj / x).mkdir()
r = json.loads((proj / "risk.json").read_text())
r.update(TEST_RISK, nickname="me", allow_futures=True, max_futures_leverage=3)
(proj / "risk.json").write_text(json.dumps(r))
state = {"asof": "x", "for_date": TODAY, "regime": "CRASH", "regime_ko": "급락장", "level": "안정형", "params": {}, "selection_ko": "",
         "equity_target": 0, "kospi_sleeve": 0.6, "kospi_equity_total": 0, "filter_note": None, "rebalance": False, "reasons": [],
         "targets": [], "exit20": False, "below_ma20": [], "shock_days_left": 0,
         "btc": {"ok": True, "asof": "x", "close": 78000, "ma": 80000, "ma_n": 50, "dist": -0.025, "on": False, "flipped": False,
                 "symbol": "BTCUSDT", "band": 0.05, "target_weight": 0.0},
         "endgame": {**EG, "side": "short", "close": 78000}}
(proj / "state" / "strategy_state.json").write_text(json.dumps(state, ensure_ascii=False))
fx = d / "fx"
fx.mkdir()
RULES = {"fxNow": {"usdkrw": {"rate": 1350.0}, "krwPerUsdt": 1350.0}, "ledger": {"quoteStaleMs": 120000},
         "markets": {"kospi": {"open": True}, "crypto": {"open": True, "feeBps": 10, "slipBps": 2}},
         "futures": {"marks": [{"symbol": "BTCUSDT.P", "mark": 78000.0}]}}
LB = [{"id": "s1", "nickname": "me", "equityKrw": 100_000_000, "returnPct": 0, "maxDrawdownPct": 0,
       "wallets": {"KRW": 100_000_000, "USD": 0, "USDT": 0}, "transitKrw": 0}]
for n, o in (("api_rules", RULES), ("api_quotes", [{"symbol": "BTCUSDT", "market": "crypto", "price": 78000, "ts": NOW}]),
             ("api_leaderboard", LB), ("api_me", {"nickname": "me", "equityKrw": 100_000_000, "wallets": {"KRW": 1e8, "USDT": 0}}),
             ("api_health", {"ok": True}), ("api_futures", {"wallet": {"USDT": 0}, "positions": []})):
    (fx / f"{n}.json").write_text(json.dumps(o, ensure_ascii=False))
env = {**os.environ, "SSU_FIXTURES": str(fx), "SSU_SIMULATE": "1", "TELEGRAM_SIMULATE": "1", "SSU_TOKEN": "t", "EXEC_CLOCK": "14:00"}
# 7a. 주인 승인 전: 선물·이체·환전 하나도 안 나감
p = subprocess.run([sys.executable, str(proj / "tools" / "execute_plan.py")], env=env, capture_output=True, text=True, timeout=120)
check("승인 전 실행 성공", p.returncode == 0)
O0 = [json.loads(x) for x in (proj / "journal" / "orders.jsonl").read_text(encoding="utf-8").splitlines()] if (proj / "journal" / "orders.jsonl").exists() else []
check("승인 전: 선물 주문·이체 0건", not [o for o in O0 if o["tool"] in ("futures_order", "futures_transfer", "convert")])
check("승인 전: 기록에 '승인 대기'", "승인 대기" in p.stdout + "".join(x.read_text(encoding="utf-8") for x in (proj / "journal").glob("*.md")))
# 7b. 주인이 승인한 뒤
(proj / "state" / "endgame_approval.json").write_text(json.dumps({"start": EG["start"], "status": "approved", "ts": "x", "via": "test"}))
p = subprocess.run([sys.executable, str(proj / "tools" / "execute_plan.py")], env=env, capture_output=True, text=True, timeout=120)
check("실행 성공", p.returncode == 0)
T = [json.loads(x) for x in (proj / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines()] if (proj / "journal" / "trades.jsonl").exists() else []
O = [json.loads(x) for x in (proj / "journal" / "orders.jsonl").read_text(encoding="utf-8").splitlines()] if (proj / "journal" / "orders.jsonl").exists() else []
check("선물 숏 체결 기록", [t for t in T if t.get("symbol") == "BTCUSDT.P" and t.get("side") == "sell" and t.get("leverage") == 3])
check("증거금 이체 기록", [o for o in O if o["tool"] == "futures_transfer"])
check("환전 견적 먼저", [o for o in O if o["tool"] == "convert"][0]["dryRun"] is True)
egs = json.loads((proj / "state" / "endgame.json").read_text())
check("진입 기록 (다음날 강제청산 판단용)", egs.get("open") is True and egs.get("direction") == "in")
if bad:
    print(p.stdout[-2000:], p.stderr[-2000:])

# 8. risk.json 이 선물을 막으면 아무것도 안 나감
r.update(allow_futures=False)
(proj / "risk.json").write_text(json.dumps(r))
(proj / "state" / "endgame.json").unlink()
for f in ("trades.jsonl", "orders.jsonl"):
    if (proj / "journal" / f).exists():
        (proj / "journal" / f).unlink()
p = subprocess.run([sys.executable, str(proj / "tools" / "execute_plan.py")], env=env, capture_output=True, text=True, timeout=120)
T = [json.loads(x) for x in (proj / "journal" / "trades.jsonl").read_text(encoding="utf-8").splitlines()] if (proj / "journal" / "trades.jsonl").exists() else []
check("선물 금지면 선물 체결 0건", not [t for t in T if t.get("symbol") == "BTCUSDT.P"])

# 9. 급락 국면 판정(11/16 추가: 막바지 '급락이면 롱, 아니면 100일선 롱숏')
import btc_sleeve  # noqa: E402


def mk(vals):
    d0 = dt.date(2026, 1, 1)
    return {(d0 + dt.timedelta(days=i)).isoformat(): v for i, v in enumerate(vals)}


up = mk([100.0] * 80 + [100.0 + i for i in range(40)])                       # 오르는 장
cr = btc_sleeve.crash_regime(up)
check("오르는 장은 급락 아님", cr["ok"] and not cr["crash"])
dn = mk([100.0] * 80 + [100.0 * (1 - 0.008 * i) for i in range(40)])        # 40일 동안 약 −31%
cr = btc_sleeve.crash_regime(dn)
check("50일선 −15%·30일 −15% 넘게 빠지면 급락", cr["ok"] and cr["crash"] and cr["dist_ma"] <= -0.15 and cr["ret_lb"] <= -0.15)
mild = mk([100.0] * 80 + [100.0 - 0.3 * i for i in range(40)])             # 천천히 −12%: 급락 아님
check("천천히 빠지면 급락 아님", not btc_sleeve.crash_regime(mild)["crash"])
check("데이터 모자라면 판단 안 함", not btc_sleeve.crash_regime(mk([100.0] * 20))["ok"])
# 실제 11/15 값 재현: 종가 64,493 · 50일선 79,739(−19.1%) · 30일 −20.9% → 급락
real = mk([81500.0] * 50 + [81500.0 - (81500 - 64493) * i / 30 for i in range(1, 31)])
cr = btc_sleeve.crash_regime(real)
check("11/15 와 비슷한 모양은 급락(롱)", cr["crash"])

# 10. 선물 전용 실행(11/16 추가: 매일 09:10, 주말 포함) — autopilot 과 같은 판단 함수
import autopilot  # noqa: E402

EG = {"start": "2026-11-17", "end": "2026-11-30", "weight": 0.2, "leverage": 2, "ma": 100, "symbol": "BTCUSDT.P",
      "margin_mode": "isolated", "crash_long": {"ma": 50, "drop": 0.15, "lookback": 30}, "others_scale": 0.8}
lng = mk([100.0] * 120 + [100.0 + i for i in range(40)])
e = autopilot.endgame_state(EG, True, "approved", {}, lng)
check("선물 판단: 100일선 위면 롱", e["side"] == "long" and e["active"] and e["weight"] == 0.2 and not e["crash"])
sh = mk([100.0] * 150 + [99.0 - 0.1 * i for i in range(30)])            # 100일선 아래, 급락 아님
e = autopilot.endgame_state(EG, True, "approved", {}, sh)
check("선물 판단: 100일선 아래·급락 아님이면 숏", e["side"] == "short" and e["crash"] is False)
crs = mk([100.0] * 120 + [100.0 * (1 - 0.008 * i) for i in range(40)])
e = autopilot.endgame_state(EG, True, "approved", {}, crs)
check("선물 판단: 100일선 아래라도 급락 국면이면 롱", e["side"] == "long" and e["crash"])
e = autopilot.endgame_state(EG, True, "approved", {"side": "short"}, {})
check("선물 판단: 일봉을 못 받으면 어제 방향 유지", e["side"] == "short" and not e["ok"])
e = autopilot.endgame_state(EG, False, "denied", {"side": "long"}, crs)
check("선물 판단: 기간 밖·거절이면 방향 없음, 비중 0", e["side"] is None and e["weight"] == 0.0)

import execute_plan as xp  # noqa: E402

tmp = Path(tempfile.mkdtemp())
try:
    (tmp / "config").mkdir()
    (tmp / "state").mkdir()
    cfg = json.loads((SRC / "config" / "strategy.json").read_text(encoding="utf-8"))
    cfg["sleeves"]["endgame"] = EG
    (tmp / "config" / "strategy.json").write_text(json.dumps(cfg), encoding="utf-8")
    (tmp / "state" / "strategy_state.json").write_text(json.dumps({"for_date": "2026-11-23", "endgame": {"side": None}}), encoding="utf-8")
    o_root, o_state, o_upd, o_say = xp.ROOT, xp.STATE, btc_sleeve.update, xp.say
    xp.ROOT, xp.STATE, btc_sleeve.update, xp.say = tmp, tmp / "state", (lambda: crs), (lambda s: None)
    import endgame_approval  # noqa: E402
    o_status = endgame_approval.status
    endgame_approval.status = lambda root, start: "approved"
    st = xp.futures_only_state("2026-11-21")                                # 토요일
    check("선물 전용: 주말에도 기간 안이면 판단 (토요일 롱)", st and st["endgame"]["active"] and st["endgame"]["side"] == "long")
    saved = json.loads((tmp / "state" / "strategy_state.json").read_text(encoding="utf-8"))
    check("선물 전용: 판단을 strategy_state.json 에 저장", saved["endgame"]["side"] == "long" and saved["for_date"] == "2026-11-23")
    check("선물 전용: 기간 전(11/16)·포지션 없음이면 할 일 없음", xp.futures_only_state("2026-11-16") is None)
    (tmp / "state" / "endgame.json").write_text(json.dumps({"open": True}), encoding="utf-8")
    st = xp.futures_only_state("2026-12-01")
    check("선물 전용: 기간 끝난 뒤 포지션이 있으면 청산 판단(active 아님)", st and not st["endgame"]["active"] and st["endgame"]["side"] is None)
finally:
    xp.ROOT, xp.STATE, btc_sleeve.update, xp.say = o_root, o_state, o_upd, o_say
    endgame_approval.status = o_status
    shutil.rmtree(tmp, ignore_errors=True)

# 11. 11/17 사고: 환전 견적 차이로 USDT 가 0.008% 모자라 진입 못 함 → 0.5% 안쪽이면 있는 만큼 옮김
from plan_orders import plan_endgame  # noqa: E402
_e = {"symbol": "BTCUSDT.P", "leverage": 2, "start": "2026-11-17", "end": "2026-11-30", "active": True, "side": "long", "ok": True,
      "close": 65305.06, "ma_n": 100, "ma": 77734.27, "crash": True, "crash_dist_ma": -0.18, "crash_ret_lb": -0.199, "weight": 0.2,
      "margin_mode": "isolated"}
_r = {"max_order_krw": 1e8, "max_order_pct_of_equity": 15, "max_convert_krw": 5e8}
_k = 0.2 * 9799600562 / 1468313.20
_s, _ = plan_endgame(_e, 0, 0, 1468201.13, 9799600562, 64500, _k, _r, False)
check("USDT 0.008% 모자람: 환전 없이 있는 만큼 이체", _s[0]["type"] == "fut_transfer" and _s[0]["amount"] == 1468201.13)
_s, _ = plan_endgame(_e, 0, 0, 1400000.0, 9799600562, 64500, _k, _r, False)
check("USDT 5% 모자람: 모자란 만큼 환전부터", _s[0]["type"] == "convert")

# 12. 11/24 주인 결정: 크기 키우기는 --resize 로만 (평소엔 수량 유지 = 물타기 안 함)
_e2 = {**_e, "weight": 0.5, "leverage": 3}
_k2 = 1341.4
_s, _sk = plan_endgame(_e2, 45.035, 4329.46, 5547.86, 9505816747, 60593.8, _k2, _r, True)
check("resize 없으면 같은 방향 수량 유지", not _s and any("유지" in x for x in _sk))
_s, _ = plan_endgame(_e2, 45.035, 4329.46, 5547.86, 9505816747, 60593.8, _k2, _r, True, 0.5)
_add = sum(x["qty"] for x in _s if x["type"] == "fut_order")
_tgt = 0.5 * 3 * 9505816747 / _k2 / 60593.8
check("resize 0.5: 목표와의 차이의 절반만 추가", abs(_add - 0.5 * (_tgt - 45.035) * 0.995) < 0.05 and _s[0]["type"] == "convert")
check("resize 주문은 전부 같은 방향(buy)·3배", all(x["side"] == "buy" and x["leverage"] == 3 for x in _s if x["type"] == "fut_order"))
_s, _ = plan_endgame(_e2, _tgt, 4329.46, 5547.86, 9505816747, 60593.8, _k2, _r, True, 1.0)
check("이미 목표 크기면 resize 해도 주문 없음", not _s)

# 13. 11/26 주인 결정: 교수님을 앞서면 선물 정리 (사전 등록 16-4, tools/rival_check.py)
import tempfile  # noqa: E402

import rival_check  # noqa: E402
_rows = [{"id": "me", "nickname": "배스킨로빈슨", "returnPct": -8.47, "equityKrw": 9.153e9},
         {"id": "testcrew", "nickname": "김장군", "returnPct": -6.65, "equityKrw": 9.335e9},
         {"id": "x", "nickname": "해뇨띠", "returnPct": -10.63, "equityKrw": 8.937e9}]
_c = rival_check.compare(_rows, "배스킨로빈슨", "testcrew", 0)
check("교수님 뒤면 정리 안 함", _c["ok"] and not _c["ahead"] and _c["our_rank"] == 2 and _c["rival_rank"] == 1)
_rows[0].update(returnPct=-6.60, equityKrw=9.340e9)
check("교수님보다 총자산이 조금이라도 많으면 정리", rival_check.compare(_rows, "배스킨로빈슨", "testcrew", 0)["ahead"])
check("앞선 폭이 기준(0.5%p)보다 작으면 정리 안 함", not rival_check.compare(_rows, "배스킨로빈슨", "testcrew", 0.5)["ahead"])
check("교수님을 순위표에서 못 찾으면 아무것도 안 함", not rival_check.compare(_rows, "배스킨로빈슨", "nobody", 0)["ok"])
with tempfile.TemporaryDirectory() as _d:
    check("정리 표시 없으면 None", rival_check.locked(Path(_d)) is None)
    (Path(_d) / "state").mkdir()
    (Path(_d) / "state" / "lockin.json").write_text('{"at": "2026-11-27T10:00:00+09:00", "diff_pct": 0.05}', encoding="utf-8")
    check("정리 표시 읽기", rival_check.locked(Path(_d))["diff_pct"] == 0.05)
_lk = {"our_ret": -6.6, "rival_ret": -6.65, "diff_pct": 0.05}
_e3 = autopilot.endgame_state(EG, False, "approved", {"side": "long"}, crs)
_e3["lockin"] = _lk
_s, _ = plan_endgame({**_e2, **{k: _e3[k] for k in ("active", "side", "weight")}, "lockin": _lk}, 175.664, 0.0, 0.0, 9.34e9, 61000, _k2, _r, True)
check("교수님 추월 → 롱 175.664 전부 청산(매도), 새 진입 없음",
      _s and all(x["side"] == "sell" for x in _s) and abs(sum(x["qty"] for x in _s) - 175.664) < 1e-3)
check("청산 주문 이유에 교수님 추월·사전 등록 16-4", all("교수님 추월" in x["note"] and "16-4" in x["note"] for x in _s))
_s, _ = plan_endgame({**_e2, "active": False, "side": None, "weight": 0, "lockin": _lk}, 0.0, 0.0, 0.0, 9.34e9, 61000, _k2, _r, True)
check("정리 뒤에는 다시 안 들어감", not _s)

# 14. 11/26 팀 결정: 3배로 늘린 몫만 청산하고 2배 몫(45.035 BTC) 유지 (--reduce-to)
_s, _ = plan_endgame(_e2, 175.664, 0.0, 0.0, 9.55e9, 61000, _k2, _r, True, None, 45.035)
check("reduce_to: 175.664 → 45.035, 매도 130.629 BTC", _s and all(x["side"] == "sell" for x in _s)
      and abs(sum(x["qty"] for x in _s) - 130.629) < 2e-3)
check("reduce_to: 한 건 명목 ≤ 1억", all(x["est_krw"] <= 1e8 for x in _s))
check("reduce_to: 이유에 팀 결정·16-8", all("팀 결정" in x["note"] and "16-8" in x["note"] for x in _s))
_s, _sk = plan_endgame(_e2, 45.035, 0.0, 0.0, 9.55e9, 61000, _k2, _r, True, None, 45.035)
check("reduce_to: 이미 그 수량이면 주문 없음", not _s)
_s, _sk = plan_endgame(_e2, 45.035, 0.0, 0.0, 9.55e9, 61000, _k2, _r, True)
check("줄인 뒤 평소 실행은 45.035 유지 (다시 키우지 않음)", not _s and any("45.035" in x for x in _sk))

# 15. 11/26 주인 지시: rival_check --force 표시 → 설정 없이도 선물 정리·재진입 없음
_lkf = {"forced": True, "reason": "하락 방어 우선 (팀 결정)", "at": "2026-11-26T14:10:00+09:00"}
_s, _ = plan_endgame({**_e2, "active": False, "side": None, "weight": 0, "lockin": _lkf}, 45.035, 0.0, 0.0, 9.56e9, 61000, _k2, _r, False)
check("강제 정리: 롱 45.035 전부 매도", _s and all(x["side"] == "sell" for x in _s) and abs(sum(x["qty"] for x in _s) - 45.035) < 2e-3)
check("강제 정리: 이유에 주인 지시·하락 방어", all("주인 지시" in x["note"] and "하락 방어" in x["note"] for x in _s))
with tempfile.TemporaryDirectory() as _d:
    (Path(_d) / "state").mkdir()
    (Path(_d) / "state" / "lockin.json").write_text(json.dumps(_lkf, ensure_ascii=False), encoding="utf-8")
    check("강제 정리 표시는 설정과 상관없이 읽힘", rival_check.locked(Path(_d))["forced"])

# 16. 11/28 force_side (사전 등록 16-13): 설정으로 방향 고정 → 롱 보유면 뒤집기
_e5 = autopilot.endgame_state({**EG, "force_side": "short", "weight": 0.4}, True, "approved", {"side": "long"}, crs)
check("force_side short: 급락 국면이어도 숏", _e5["side"] == "short" and "16-13" in _e5["rule"])
_s, _ = plan_endgame({**_e2, **{k: _e5[k] for k in ("active", "side", "weight", "leverage")}}, 45.035, 0.0, 3.0e6, 9.4e9, 59000, _k2, _r, True)
_cl = [x for x in _s if x.get("side") == "sell" and "청산" in x.get("note", "")]
check("force_side short: 롱 45.035 청산 후 숏 진입", abs(sum(x["qty"] for x in _cl) - 45.035) < 2e-3 and any(x.get("side") == "sell" and "청산" not in x.get("note", "") for x in _s))

# 17. 11/28 서버 거부 '포지션을 줄이면서 레버리지를 바꿀 수는 없습니다' → 청산·줄이기 주문은 지금 포지션 배수(3)로, 새 진입만 설정 배수(25)
_e6 = autopilot.endgame_state({**EG, "force_side": "short", "weight": 0.048, "leverage": 25}, True, "approved", {"side": "long"}, crs)
_s, _ = plan_endgame({**_e2, **{k: _e6[k] for k in ("active", "side", "weight", "leverage", "rule")}}, 45.035, 3.0e6, 0.0, 9.4e9, 59000, _k2,
                     {**_r, "max_futures_leverage": 25}, True, None, None, 3)
_cl = [x for x in _s if x.get("type") == "fut_order" and "청산" in x.get("note", "")]
_op = [x for x in _s if x.get("type") == "fut_order" and "청산" not in x.get("note", "")]
check("롱→숏 뒤집기: 청산 주문은 3배, 새 숏은 25배", _cl and _op and all(x["leverage"] == 3 for x in _cl) and all(x["leverage"] == 25 for x in _op))
check("롱→숏 뒤집기: 청산 45.035 BTC", abs(sum(x["qty"] for x in _cl) - 45.035) < 2e-3)
_s, _ = plan_endgame(_e2, 175.664, 0.0, 0.0, 9.55e9, 61000, _k2, _r, True, None, 45.035, 3)
check("줄이기(reduce_to)도 지금 포지션 배수", _s and all(x["leverage"] == 3 for x in _s))
_pf = {"positions": [{"symbol": "BTCUSDT.P", "qty": 45.035, "leverage": 3}]}
import plan_orders as _po  # noqa: E402
check("fut_leverage: 포지션 배수 읽기", _po.fut_leverage(_pf, "BTCUSDT.P") == 3 and _po.fut_leverage({}, "BTCUSDT.P") is None)

# 18. 11/29 --reopen: 지금 숏(25배)을 정리하고 새 크기·배수(10배)로 다시
_e7 = autopilot.endgame_state({**EG, "force_side": "short", "weight": 0.15, "leverage": 10}, True, "approved", {"side": "short"}, crs)
_s, _ = plan_endgame({**_e2, **{k: _e7[k] for k in ("active", "side", "weight", "leverage", "rule")}, "reopen": True, "reopen_note": "시험"},
                     -142.344, 3.6e6, 0.0, 9.26e9, 59600, _k2, {**_r, "max_futures_leverage": 25}, False, None, None, 25)
_cl = [x for x in _s if x.get("type") == "fut_order" and x["side"] == "buy"]
_op = [x for x in _s if x.get("type") == "fut_order" and x["side"] == "sell"]
check("reopen: 숏 142.344 되사기(25배) 후 새 숏(10배)", abs(sum(x["qty"] for x in _cl) - 142.344) < 2e-3 and all(x["leverage"] == 25 for x in _cl)
      and _op and all(x["leverage"] == 10 for x in _op))
check("reopen: 새 숏 명목 ≈ 150%", abs(sum(x["qty"] for x in _op) * 59600 * _k2 / 9.26e9 - 1.5) < 0.03)

# 19. 11/30 시험 실행에서 찾음: 나눈 마지막 조각이 1회 한도(1억)를 넘어 막힘 → 모든 조각이 한도 안, 합계는 그대로
_e8 = autopilot.endgame_state({**EG, "force_side": "short", "weight": 0.30, "leverage": 10}, True, "approved", {"side": "short"}, crs)
_s, _ = plan_endgame({**_e2, **{k: _e8[k] for k in ("active", "side", "weight", "leverage", "rule")}, "resize_note": "시험"},
                     -230.084, 3.0e6, 0.0, 8.946e9, 60600, _k2, {**_r, "max_futures_leverage": 25}, True, 1.0, None, 10)
_op = [x for x in _s if x.get("type") == "fut_order"]
check("키우기: 조각마다 1회 한도 1억 안", _op and all(x["est_krw"] <= 1e8 for x in _op))
check("키우기: 숏 명목 ≈ 총자산 3배", abs((sum(x["qty"] for x in _op) / 0.995 + 230.084) * 60600 * _k2 / 8.946e9 - 3.0) < 0.05)
check("키우기: 주문 이유에 주인 지시 문구", all("시험" in x["note"] for x in _op))

print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
