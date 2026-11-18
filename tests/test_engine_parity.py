"""
엔진 일치 테스트 — 파이썬 엔진이 브라우저(JS)에서 백테스트에 쓴 엔진과 같은 결정을 내리는지 확인한다.

두 엔진에 같은 가상 시장(덧셈·곱셈만으로 만들어 두 언어에서 비트 단위로 같음)을 넣고,
JS 가 낸 값(아래 EXPECTED, 2026-10-27 브라우저에서 기록)과 비교한다.

  python tests/test_engine_parity.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from strategy_engine import Engine, load_config  # noqa: E402

EXPECTED = {
    "idx_check": [983.7594718853011, 2577.180631664533],
    "px_check": [13382.72, 17577.97],
    "len": 600,
    "eq": [1, 0.9571118908344283, 1.0298567388694353, 0.8835643730268744, 0.9641697991510787,
           1.0262004052878444, 0.9550473663576563, 0.875363830275835],
    "C0": [0.9983999999999998, 0.9377953757388653, 1.0844707786053844, 0.8066929620127465, 0.9159055749656155,
           1.2015049195517182, 1.114050251646085, 1.0395267708818343],
    "C1": [0.9994000000000005, 0.9565376236999279, 1.0433241910678637, 0.8738585833821186, 0.9806229664076638,
           1.2025047683516337, 1.1191274200721215, 1.0349839226967492],
    "C2": [1, 0.9906637770528862, 1.0522131632685932, 0.9541200538734336, 0.973444740008977,
           0.9860635733482693, 0.9255690408272779, 0.8633705751948895],
    "W1": [0.3001801080648391, 0, 0, 0, 0.6539039270254206, 0.6492675571996986, 0, 0.6473398394273657],
    "lvCount": [0, 420, 180],
    "switches": 9,
    "regCount": {"BULL": 699, "BEAR": 156, "CRASH": 45},
    "hold": [[7, 10, 3, 8, 13], [7, 10, 3, 8, 13, 4, 11, 1], [7, 10, 3, 11]],
    "lastLv": 2,
}


def js_round2(x: float) -> float:
    return math.floor(x * 100 + 0.5) / 100     # JS Math.round 와 같게


def synth(seed: int):
    st = seed & 0xFFFFFFFF

    def rnd():
        nonlocal st
        st = (st * 1664525 + 1013904223) & 0xFFFFFFFF
        return st / 4294967296

    T, S = 900, 14
    cal, day = [], 11000
    while len(cal) < T:
        dow = (day + 4) % 7
        if dow not in (0, 6):
            cal.append(day)
        day += 1
    IDX, lvl = [0.0] * T, 1000.0
    for i in range(T):
        mu, sd = 0.0006, 0.02
        if 480 <= i < 560:
            mu, sd = -0.006, 0.045
        if 560 <= i < 620:
            mu, sd = 0.004, 0.03
        lvl *= 1 + mu + (rnd() - 0.5) * 2 * sd * 1.7
        IDX[i] = lvl
    PX = []
    for s in range(S):
        a = [math.nan] * T
        beta, idio = 0.4 + s * 0.1, 0.01 + s * 0.002
        listed = 250 if s == 13 else (120 if s == 12 else 0)
        p = 10000.0 + s * 1000
        for i in range(T):
            if i < listed:
                continue
            ir = IDX[i] / IDX[i - 1] - 1 if i else 0
            p *= 1 + beta * ir + (rnd() - 0.5) * 2 * idio * 1.7 + (s % 3 - 1) * 0.0003
            a[i] = js_round2(p)
        if s == 5:
            for i in range(700, 704):
                a[i] = math.nan
        if s == 6:
            for i in range(650, 660):
                a[i] = math.nan
        PX.append(a)
    return cal, PX, IDX


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(b))


def main():
    cfg = load_config()
    cfg = {**cfg, "start": 300}
    cal, PX, IDX = synth(42)
    eng = Engine(cal, PX, IDX, cfg)
    R = eng.run()
    pick = lambda a: [a[k] for k in (0, 50, 100, 200, 300, 400, 500, 598)]  # noqa: E731
    got = {
        "idx_check": [IDX[0], IDX[899]], "px_check": [PX[0][899], PX[13][899]], "len": R["len"],
        "eq": pick(R["eq"]), "C0": pick(R["C"][0]), "C1": pick(R["C"][1]), "C2": pick(R["C"][2]),
        "W1": pick(R["W"][1]), "lvCount": [R["lv"].count(l) for l in (0, 1, 2)],
        "switches": sum(1 for k in range(1, len(R["lv"])) if R["lv"][k] != R["lv"][k - 1]),
        "regCount": {r: eng.REG.count(r) for r in ("BULL", "BEAR", "CRASH")},
        "hold": [r["hold"] for r in R["runs"]], "lastLv": R["lv"][-1],
    }
    ok = fail = 0
    for k, want in EXPECTED.items():
        g = got[k]
        if isinstance(want, list) and want and isinstance(want[0], float | int) and not isinstance(want[0], bool):
            good = len(g) == len(want) and all(close(float(x), float(y)) for x, y in zip(g, want))
        elif isinstance(want, list) and want and isinstance(want[0], list):
            good = [sorted(x) for x in g] == [sorted(x) for x in want]
        else:
            good = g == want
        ok += good
        fail += not good
        print(f"{'✓' if good else '✗'} {k:<10} {'' if good else f'got {g} want {want}'}")
    # 다른 시드 두 개 (브라우저 값)
    extra = {7: (0.8838731328695316, [0.6720450336714453, 0.8311426174262168, 0.883398507293712], 4, [0, 400, 200], [410, 224, 266]),
             2026: (0.8570002011032429, [0.7890001500819357, 0.8606796329390224, 0.8110287064786398], 4, [0, 515, 85], [447, 84, 369])}
    for seed, (eqL, Cl, sw, lvc, reg) in extra.items():
        e = Engine(*synth(seed), cfg)
        R2 = e.run()
        good = (close(R2["eq"][-1], eqL) and all(close(c[-1], w) for c, w in zip(R2["C"], Cl))
                and sum(1 for k in range(1, len(R2["lv"])) if R2["lv"][k] != R2["lv"][k - 1]) == sw
                and [R2["lv"].count(l) for l in (0, 1, 2)] == lvc and [e.REG.count(r) for r in ("BULL", "BEAR", "CRASH")] == reg)
        ok += good
        fail += not good
        print(f"{'✓' if good else '✗'} seed {seed}")
    print(f"\n{ok} 일치 · {fail} 불일치")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
