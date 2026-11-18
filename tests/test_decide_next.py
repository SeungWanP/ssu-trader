"""
실전 판단(decide_next) 이 백테스트(simulate)와 같은 행동을 하는지 확인한다.
가상 시장을 여러 날짜에서 잘라, '그날까지의 데이터로 내린 내일 판단' 과 '전체 백테스트에서 그 다음 날 실제로 한 일' 을 비교.

  python tests/test_decide_next.py
"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "tests"))
from strategy_engine import Engine, load_config  # noqa: E402
from test_engine_parity import synth  # noqa: E402


def main():
    cfg = {**load_config(), "start": 300}
    ok = fail = 0
    for seed in (42, 7, 2026):
        cal, PX, IDX = synth(seed)
        full = Engine(cal, PX, IDX, cfg).run(trace=True)
        for t in range(330, 899, 7):
            eng = Engine(cal[:t], [a[:t] for a in PX], IDX[:t], cfg)
            R = eng.run()
            dn = eng.decide_next(R, cal[t])
            k = t - full["s0"]
            want_lv = full["lv"][k]
            tr = {i: (kind, w, sel) for i, kind, w, sel in full["traces"][want_lv]}
            act = tr.get(t)
            if dn["rebalance"] or (act and act[0] == "reb"):
                good = dn["level"] == want_lv and act is not None and act[0] == "reb" and dn["rebalance"] \
                    and abs(dn["equity_target"] - act[1]) < 1e-12 and dn["targets"] == act[2]
            else:
                exp_exit = act[2] if act else []
                good = dn["level"] == want_lv and sorted(dn["exit20_sells"]) == sorted(exp_exit)
            ok += good
            fail += not good
            if not good:
                print(f"✗ seed {seed} day {t}: 판단 {dn['level']},{dn['rebalance']},{dn['equity_target']},{dn['targets']} / 실제 lv {want_lv} {act}")
    print(f"{ok} 일치 · {fail} 불일치")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
