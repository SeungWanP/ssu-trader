"""
적응형 코스피 규칙 과적합 검정 — 사전 등록 8(report/preregistration_overfit.md, 커밋 6a237bd) 그대로 (2026-11-16).
  python tools/backtest_overfit.py → report/backtest_overfit.md
"""
from __future__ import annotations

import copy
import datetime as dt
import itertools
import os
import random
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import download  # noqa: E402

N_RAND = int(os.environ.get("N_RAND", "199"))
WIN, STEP, S_BLOCKS, BLOCK, NB = 21, 5, 16, 5, 5000
OPT = {"sel": ["mom", "lv", "rev"], "N": [5, 10, 15], "w": [0.5, 0.65, 0.8, 0.95], "exit20": [True, False],
       "filt": ["none", "ma20", "ma60", "ma60h"], "wDown": [0.0, 0.3]}


def main() -> int:
    from strategy_engine import Engine, load_config
    base = load_config()
    D, _ = download()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kc = sorted(k[:-3] for k in D if k.endswith(".KS"))
    EP = dt.date(1970, 1, 1)
    days = [(dt.date.fromisoformat(d) - EP).days for d in kcal]
    PX = [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kc]
    KS = bm.Market(kcal, {"KS11": ser("^KS11")}).P["KS11"]

    rng = random.Random(20261116)
    cfgs = [("지금 규칙", base)]
    for i in range(N_RAND):
        c = copy.deepcopy(base)
        for lv in c["levels"]:
            for rg in ("BULL", "BEAR", "CRASH"):
                c["profiles"][lv][rg] = {k: rng.choice(v) for k, v in OPT.items()}
        cfgs.append((f"무작위 {i+1}", c))
    t0 = time.time()
    EQ, used = [], []
    for name, c in cfgs:
        eng = Engine(days, PX, KS, c)
        rk = eng.run()
        e = np.full(len(kcal), np.nan)
        e[rk["s0"]:rk["s0"] + rk["len"]] = rk["eq"]
        EQ.append(e)
        used.append(name)
        if time.time() - t0 > 15 * 60:       # 시간 한도(작업 25분 제한) — 돌린 규칙 수를 결과에 적는다
            break
    EQ = np.array(EQ)
    K = len(used)
    first = int(np.where(~np.isnan(EQ).any(axis=0))[0][0])
    starts = np.arange(first, len(kcal) - WIN, STEP)
    starts = starts[np.array([kcal[s] >= "2001-01-01" for s in starts])]
    J = np.arange(WIN + 1)
    path = EQ[:, starts[:, None] + J[None, :]] / EQ[:, starts][:, :, None]       # K × W × 22
    pk = np.maximum.accumulate(path, axis=2)
    mdd = (1 - path / pk).max(axis=2)
    ret = path[:, :, -1] - 1
    SC = ret - mdd                                                               # K × W
    W = SC.shape[1]

    # (가)(나) CSCV
    bounds = np.linspace(0, W, S_BLOCKS + 1).astype(int)
    blocks = [np.arange(bounds[i], bounds[i + 1]) for i in range(S_BLOCKS)]
    bmean = np.array([SC[:, b].mean(axis=1) for b in blocks]).T                 # K × 16
    over, cur_rank, best_counts = 0, [], np.zeros(K)
    combos = list(itertools.combinations(range(S_BLOCKS), S_BLOCKS // 2))
    rel_all = np.zeros(K)
    for cmb in combos:
        tr = list(cmb)
        te = [i for i in range(S_BLOCKS) if i not in cmb]
        a = bmean[:, tr].mean(axis=1)
        b = bmean[:, te].mean(axis=1)
        k = int(np.argmax(a))
        rel = (np.argsort(np.argsort(b)) / (K - 1))                              # 0=꼴찌, 1=1등
        if rel[k] < 0.5:
            over += 1
        cur_rank.append(rel[0])
        rel_all += rel
        best_counts[k] += 1
    PBO = over / len(combos)
    cur_med = float(np.median(cur_rank))
    rel_med = rel_all / len(combos)
    robust = int(np.argmax(rel_med))

    # (다) 워크포워드
    wstart = [kcal[s] for s in starts]
    wend = [kcal[s + WIN] for s in starts]
    rows, diff = [], []
    for Y in range(2008, 2027):
        tr = np.array([e < f"{Y}-01-01" for e in wend])
        te = np.array([x[:4] == str(Y) for x in wstart])
        if not tr.any() or not te.any():
            continue
        k = int(np.argmax(SC[:, tr].mean(axis=1)))
        d = SC[k, te] - SC[0, te]
        rows.append((Y, used[k], int(te.sum()), float(d.mean())))
        diff += list(d)
    diff = np.array(diff)
    mu = float(diff.mean())
    nr = np.random.default_rng(20261116)
    n = len(diff)
    kb = -(-n // BLOCK)
    I = ((nr.integers(0, n, (NB, kb))[:, :, None] + np.arange(BLOCK)) % n).reshape(NB, -1)[:, :n]
    p = float(((diff - mu)[I].mean(axis=1) >= mu).mean())

    keep = cur_med >= 0.5 and not (mu > 0 and p < 0.10)
    if keep:
        verdict = "지금 규칙 유지 — 처음 보는 기간에서도 상위권이고, 다시 고르는 쪽이 낫다는 근거 없음 (과적합 우려 근거로 해소)"
    elif cur_med < 0.5:
        verdict = f"지금 규칙이 처음 보는 기간에서 하위권 → 가장 꾸준한 '{used[robust]}' 로 바꾸자고 제안"
    else:
        verdict = "해마다 다시 고르는 방식이 확실히 나음 → 그 방식 제안"

    def prof(c):
        out = []
        for lv in c["levels"]:
            ps = c["profiles"][lv]
            out.append(f"{lv}: " + " / ".join(f"{rg} {ps[rg]['sel']}{ps[rg]['N']} {ps[rg]['w']:.0%} {ps[rg]['filt']}{' 20일손절' if ps[rg]['exit20'] else ''}"
                                              for rg in ("BULL", "BEAR", "CRASH")))
        return "; ".join(out)
    full = SC.mean(axis=1)
    order = np.argsort(-full)
    L = ["# 적응형 코스피 규칙 과적합 검정 — 사전 등록 8 그대로 (report/preregistration_overfit.md, 커밋 6a237bd)", "",
         f"실행 {dt.date.today()} · 규칙 {K}개(지금 규칙 + 무작위 {K-1}) · 21거래일 구간 {W}개(5일 간격, {wstart[0]}~) · 점수 = 수익 − MDD · 계산 {time.time()-t0:.0f}초", "",
         f"## 판정: **{verdict}**", "",
         f"- (가) PBO = **{PBO:.2f}** ({'0.5 이상 — 이 공간에서 1등 고르기는 과적합되기 쉬움' if PBO >= 0.5 else '0.5 미만 — 1등 고르기가 처음 보는 기간에서도 대체로 통함'})",
         f"- (나) 지금 규칙의 시험 구간 상대 순위 중앙값 = **{cur_med:.2f}** (1=1등, 0.5=중간) · 1등 비율 {best_counts[0]/len(combos):.1%}",
         f"- (다) 워크포워드(해마다 그 전 데이터로 1등 고르기) − 지금 규칙: {mu*100:+.3f}%p, p = {p:.3f}", "",
         "## 전체 기간 순위 (같은 표본, 참고)", "", "| 순위 | 규칙 | 점수 | 평균 수익 | 평균 MDD | 시험 순위 중앙값 |", "|---:|---|---:|---:|---:|---:|"]
    for i, k in enumerate(order[:10], 1):
        L.append(f"| {i} | {used[k]} | {full[k]*100:+.2f}% | {ret[k].mean()*100:+.2f}% | {mdd[k].mean()*100:.2f}% | {rel_med[k]:.2f} |")
    r0 = int(np.where(order == 0)[0][0]) + 1
    if r0 > 10:
        L.append(f"| {r0} | **지금 규칙** | {full[0]*100:+.2f}% | {ret[0].mean()*100:+.2f}% | {mdd[0].mean()*100:.2f}% | {rel_med[0]:.2f} |")
    L += ["", f"가장 꾸준한 규칙(시험 순위 평균 1등): {used[robust]} — {prof(cfgs[robust][1]) if robust < len(cfgs) else ''}", "",
          "## 워크포워드", "", "| 연도 | 고른 규칙 | 구간 | 지금 규칙 대비 |", "|---:|---|---:|---:|"]
    L += [f"| {Y} | {nm} | {c} | {d*100:+.3f}%p |" for Y, nm, c, d in rows]
    L += ["", "## 한계", "- 무작위 규칙 공간은 원래 1,152개 격자와 같지 않다(국면·단계마다 따로 뽑아 더 넓다).",
          "- 생존 편향(지금 코스피 101종목), 배당 미포함. 지금 규칙은 이 데이터로 골랐으므로 (나)는 '꾸준함'의 근거이지 완전한 표본 밖은 아니다.",
          f"- 지금 규칙: {prof(base)}"]
    (ROOT / "report" / "backtest_overfit.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
