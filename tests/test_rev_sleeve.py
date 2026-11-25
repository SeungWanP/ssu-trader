"""역추세 몫(sleeves.rev) + 적응형 + 비트코인 + 막바지 비중 시험 — autopilot 을 가상 시장으로 매일 돌린다.
  python tests/test_rev_sleeve.py"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "tests"))
import autopilot as ap  # noqa: E402
from plan_orders import plan  # noqa: E402
from strategy_engine import load_config, weekday_mon0  # noqa: E402
from test_engine_parity import synth  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    if not cond:
        print("✗", name)


cfg0 = load_config()
sl = cfg0["sleeves"]
NR = sl["rev"]["N"]
check("설정: 적응형 55 · 역추세 25(10종목) · 비트코인 20 · 막바지 50%×3배(11/24 주인 결정, 나머지 ×0.8)",
      sl["kospi"] == 0.55 and sl["rev"]["weight"] == 0.25 and sl["rev"]["N"] == 10 and sl["btc"]["weight"] == 0.2
      and sl["endgame"]["weight"] == 0.5 and sl["endgame"]["leverage"] == 3 and sl["endgame"]["others_scale"] == 0.8)
check("설정: 예전 kospi_override·kospi_during 없음", "kospi_override" not in sl and "kospi_during" not in sl["endgame"])

cal, PX, IDX = synth(7)
codes = [f"{100000 + s}" for s in range(len(PX))]
tmp = Path(tempfile.mkdtemp())
ap.ROOT, ap.STATE, ap.CHANGES = tmp, tmp / "state" / "strategy_state.json", tmp / "journal" / "strategy_changes.jsonl"
ap.md.UNIVERSE = tmp / "none.json"
ap.upcoming_events = lambda day, horizon=3: []
BTC = {(dt.date(2026, 1, 1) + dt.timedelta(days=i)).isoformat(): 70000 + 300 * i for i in range(120)}   # 상승 → 50일선 위
ap.btc_sleeve.load = ap.btc_sleeve.update = lambda: BTC
ap.load_config = lambda: {**cfg0, "start": 300}
sys.argv = ["autopilot.py", "--no-update"]

prev_codes = None
week_changes = mid_kept = 0
for t in range(420, 700):
    ap.md.load = lambda t=t: (cal[:t], codes, [a[:t] for a in PX], IDX[:t])
    ap.main()
    st = json.loads(ap.STATE.read_text(encoding="utf-8"))
    j = t - 1
    nd = ap.next_weekday(cal[j])
    new_week = (nd - weekday_mon0(nd)) // 7 != (cal[j] - weekday_mon0(cal[j])) // 7
    rv = st["rev"]
    eng = ap.Engine(cal[:t], [a[:t] for a in PX], IDX[:t], {**cfg0, "start": 300})
    r21 = sorted((PX[s][j] / PX[s][j - 21] - 1, codes[s]) for s in range(len(PX)) if eng.V[s][j] == eng.V[s][j])  # 최근 63일 데이터 빠진 종목 제외
    if new_week:
        week_changes += 1
        check(f"t{t}: 새 주 → 리밸런싱", st["rebalance"])
        check(f"t{t}: 21일 낙폭 상위 {NR}", rv["codes"] == [c for _, c in r21[:NR]])
    elif prev_codes is not None:
        mid_kept += 1
        check(f"t{t}: 주중엔 역추세 종목 유지", rv["codes"] == prev_codes)
    check(f"t{t}: 역추세 몫 25%", abs(rv["weight"] - 0.25) < 1e-9)
    tot = sum(x["weight"] for x in st["targets"])
    if st["rebalance"]:
        want = st["equity_target"] * 0.55 + 0.25
        check(f"t{t}: 목표 합계 = 적응형 × 55% + 25% ({tot:.4f} vs {want:.4f})", abs(tot - want) < 1e-4)
        check(f"t{t}: 역추세 종목이 모두 목표에 있음", set(rv["codes"]) <= {x["code"] for x in st["targets"]})
        check(f"t{t}: 같은 종목 중복 없음", len({x["code"] for x in st["targets"]}) == len(st["targets"]))
    check(f"t{t}: 역추세 종목은 20일선 매도 대상 아님", not set(rv["codes"]) & set(st["below_ma20"]))
    check(f"t{t}: 비트코인 목표 20%", abs(st["btc"]["target_weight"] - 0.2) < 1e-9)
    prev_codes = rv["codes"]
check("새 주·주중 모두 확인", week_changes > 20 and mid_kept > 50)

# 처음 켠 날(이전 상태에 rev 없음): 주중이어도 바로 맞춤
st = json.loads(ap.STATE.read_text(encoding="utf-8"))
st.pop("rev")
ap.STATE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
t = next(t for t in range(700, 760) if (ap.next_weekday(cal[t - 1]) - weekday_mon0(ap.next_weekday(cal[t - 1]))) // 7
         == (cal[t - 1] - weekday_mon0(cal[t - 1])) // 7)
ap.md.load = lambda: (cal[:t], codes, [a[:t] for a in PX], IDX[:t])
ap.main()
st = json.loads(ap.STATE.read_text(encoding="utf-8"))
check("처음 켠 날 주중이어도 리밸런싱", st["rebalance"] and any(f"역추세 {NR}종목 몫 시작" in r for r in st["reasons"]))
check("처음 켠 날 적응형 쪽은 지금 들고 있어야 할 종목 그대로", all(x["sleeve"] != "adaptive" or x["code"] in codes for x in st["targets"]))

# 막바지 첫날: 모든 몫 ×0.8
eg_day = dt.date.fromisoformat(ap.md.day_to_date(ap.next_weekday(cal[t - 1])))
ap.load_config = lambda: {**cfg0, "start": 300, "sleeves": {**cfg0["sleeves"], "endgame": {**cfg0["sleeves"]["endgame"],
                          "start": eg_day.isoformat(), "end": (eg_day + dt.timedelta(days=7)).isoformat()}}}
ap.main()
st = json.loads(ap.STATE.read_text(encoding="utf-8"))
check("막바지: 역추세 20%·비트코인 16%·선물 50%", abs(st["rev"]["weight"] - 0.2) < 1e-9
      and abs(st["btc"]["target_weight"] - 0.16) < 1e-9 and st["endgame"]["active"] and st["endgame"]["weight"] == 0.5)
check("막바지 첫날 리밸런싱 (역추세 비중 바뀜)", st["rebalance"] and any("비중 25% → 20%" in r for r in st["reasons"]))
check("막바지: 적응형 몫 44%", abs(st["kospi_sleeve"] - 0.44) < 1e-9)
check("막바지: 승인 전이면 '승인 대기'로 기록", st["endgame"]["approval"] == "pending")
ap.endgame_approval.set_status("denied", "test", tmp, eg_day.isoformat())
ap.main()
st = json.loads(ap.STATE.read_text(encoding="utf-8"))
check("막바지 거절: 선물 없음 · 다른 몫 원래 비중", not st["endgame"]["active"] and abs(st["rev"]["weight"] - 0.25) < 1e-9
      and abs(st["kospi_sleeve"] - 0.55) < 1e-9 and abs(st["btc"]["target_weight"] - 0.2) < 1e-9)
ap.endgame_approval.set_status("approved", "test", tmp, eg_day.isoformat())
ap.main()
st = json.loads(ap.STATE.read_text(encoding="utf-8"))
check("막바지 승인: 선물 20% · 다른 몫 ×0.8", st["endgame"]["active"] and st["endgame"]["approval"] == "approved"
      and abs(st["rev"]["weight"] - 0.2) < 1e-9)

# 주문 계획: 종목마다 자기 비중, 1회 한도 = 총자산 15%
st = {"level": "균형형", "regime_ko": "급락장", "asof": "x", "for_date": "y", "rebalance": True, "equity_target": 0.5,
      "reasons": ["r"], "selection_ko": "역추세", "params": {"N": 15}, "exit20": False, "below_ma20": [],
      "targets": [{"code": "A", "name": "A", "rank": 1, "metric": "21일 수익률", "value": -0.2, "weight": 0.05, "label": "역추세 몫"},
                  {"code": "B", "name": "B", "rank": 1, "metric": "21일 수익률", "value": -0.1, "weight": 0.17, "label": "역추세(21일 낙폭 상위)"}]}
E = 90_000_000
res = plan(st, {"C": 100}, E, {"A": 1000.0, "B": 1000.0, "C": 1000.0}, min(15_000_000, E * 0.15))
by = {}
for o in res["orders"]:
    by.setdefault((o["symbol"], o["side"]), []).append(o)
check("A 는 총자산 5%", abs(sum(o["est_krw"] for o in by[("A", "buy")]) - 0.05 * E) < 2000)
check("B 는 총자산 17% → 2번 분할", len(by[("B", "buy")]) == 2 and abs(sum(o["est_krw"] for o in by[("B", "buy")]) - 0.17 * E) < 2000)
check("목표 밖 C 매도", ("C", "sell") in by)
check("주문 한 번 ≤ 총자산 15%", all(o["est_krw"] <= 0.15 * E for o in res["orders"]))
check("역추세 몫 이유 표시", "역추세 몫 1위" in by[("A", "buy")][0]["note"])
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
