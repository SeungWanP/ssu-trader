"""
적응형 전략 엔진 — 백테스트와 실전 판단이 **같은 코드**를 쓴다.

브라우저에서 2000~2026년 실제 데이터로 1,152개 조합을 백테스트해 고른 규칙을 그대로 옮겼다.
(검증: tests/test_engine_parity.py — 같은 가상 데이터에서 브라우저 엔진과 결과가 소수점까지 일치)

구성
  1. 국면 판단 (매일, 전일 종가 기준, 3일 연속 확인 후 전환)
       CRASH : 코스피가 1년 고점 대비 −20% 이하 + 20일 변동성 연 30% 이상
       BULL  : 코스피 > 60일선
       BEAR  : 그 외
  2. 단계(공격형/균형형/안정형) × 국면 → 파라미터 (config/strategy.json 의 profiles)
       sel  : mom(모멘텀) / lv(저변동성) / lvtr(60일선 위 저변동성) / rev(21일 낙폭 상위 = 역추세)
       N    : 종목 수,  w : 주식 비중,  exit20 : 20일선 이탈 시 매도
       filt : 지수 필터 (ma60 / ma60h(3일 확인) / ma20) 가 꺼지면 비중을 wDown 으로
  3. 급락 반응: 코스피 하루 −2.5% 이하 → 3거래일 주식 비중 0 → 이후 원래대로
  4. 자동 단계 조정 (매주 첫 거래일): 현재 단계의 최근 10거래일 성과 < −5% → 한 단계 방어적으로,
     한 단계 위의 최근 10일 성과 > +2% → 한 단계 공격적으로 (시작 단계보다 위로는 안 감)
  5. 매매: 전일 종가로 판단 → 당일 종가에 체결 (미래 정보 없음). 비용 편도 0.20%.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

NAN = float("nan")
ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "strategy.json"


def isnan(x) -> bool:
    return x != x


def jsdiv(a: float, b: float) -> float:
    """0 으로 나누면 JS 처럼 ±inf / NaN (브라우저 엔진과 결과를 맞추기 위함)."""
    if b == 0:
        if a == 0 or isnan(a):
            return NAN
        return math.copysign(math.inf, a) * (math.copysign(1, b))
    return a / b


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def weekday_mon0(day: int) -> int:
    """day = 1970-01-01 기준 일수. 월요일 0 … 일요일 6 (JS getUTCDay 와 같은 기준)."""
    return ((day + 4) % 7 + 6) % 7


class Engine:
    """cal: 거래일(일수) 목록, PX: 종목별 종가 목록(상장 전 NaN), IDX: 지수 종가."""

    def __init__(self, cal, PX, IDX, cfg):
        self.cal, self.cfg = list(cal), cfg
        T = self.T = len(cal)
        self.S = len(PX)
        self.cost = cfg["cost"]
        # 상장 후 결측은 5일까지 직전 값으로 채움
        P = []
        for a in PX:
            x = [float(v) if v is not None else NAN for v in a]
            last, gap = NAN, 0
            for i in range(T):
                if isnan(x[i]):
                    if not isnan(last) and gap < 5:
                        x[i] = last
                        gap += 1
                else:
                    last, gap = x[i], 0
            P.append(x)
        self.P = P
        self._stock_features()
        self.IDX = [float(v) for v in IDX]
        self._index_features()

    # ── 종목 지표 ──────────────────────────────────────────────
    def _stock_features(self):
        T, P = self.T, self.P
        self.V, self.SC, self.M20, self.M60, self.R21 = [], [], [], [], []
        log, sqrt = math.log, math.sqrt
        for a in P:
            v = [NAN] * T; sc = [NAN] * T; m20 = [NAN] * T; m60 = [NAN] * T; r21 = [NAN] * T
            first = next((i for i in range(T) if not isnan(a[i])), -1)
            if first >= 0:
                s20 = s60 = 0.0
                for i in range(first, T):
                    s20 += a[i]; s60 += a[i]
                    if i - first >= 20:
                        s20 -= a[i - 20]
                    if i - first >= 60:
                        s60 -= a[i - 60]
                    if i - first >= 19:
                        m20[i] = s20 / 20
                    if i - first >= 59:
                        m60[i] = s60 / 60
                    if i - first >= 130:
                        sm = sq = 0.0
                        for k in range(i - 62, i + 1):
                            r = log(a[k] / a[k - 1]) if not (isnan(a[k]) or isnan(a[k - 1])) else NAN
                            sm += r; sq += r * r
                        mean = sm / 63
                        var = (sq - 63 * mean * mean) / 62
                        vv = sqrt(max(0.0, var) * 252) if not isnan(var) else NAN
                        v[i] = vv
                        num = ((a[i] / a[i - 63] - 1) + (a[i] / a[i - 126] - 1)) / 2
                        sc[i] = jsdiv(num, vv)
                        r21[i] = a[i] / a[i - 21] - 1
            self.V.append(v); self.SC.append(sc); self.M20.append(m20); self.M60.append(m60); self.R21.append(r21)

    # ── 지수 지표·국면 ─────────────────────────────────────────
    def _index_features(self):
        T, X, cfg = self.T, self.IDX, self.cfg
        im20 = [NAN] * T; im60 = [NAN] * T; iret = [0.0] * T; ivol = [NAN] * T
        s20 = s60 = 0.0
        for i in range(T):
            s20 += X[i]; s60 += X[i]
            if i >= 20:
                s20 -= X[i - 20]
            if i >= 60:
                s60 -= X[i - 60]
            if i >= 19:
                im20[i] = s20 / 20
            if i >= 59:
                im60[i] = s60 / 60
            if i > 0:
                iret[i] = X[i] / X[i - 1] - 1
            if i >= 20:
                q = 0.0
                for k in range(i - 19, i + 1):
                    q += iret[k] ** 2
                ivol[i] = math.sqrt(q / 20)
        dd = [NAN] * T; v20 = [NAN] * T
        for i in range(252, T):
            mx = 0.0
            for k in range(i - 251, i + 1):
                mx = max(mx, X[k])
            dd[i] = X[i] / mx - 1
            v20[i] = ivol[i] * math.sqrt(252)
        upRaw = [0] * T; upH = [0] * T; up20 = [0] * T
        st = cnt = 0
        for i in range(T):
            upRaw[i] = 1 if X[i] > im60[i] else 0          # NaN 비교는 False
            up20[i] = 1 if X[i] > im20[i] else 0
            if i == 0:
                st = upRaw[i]
            else:
                if upRaw[i] != st:
                    cnt += 1
                    if cnt >= 3:
                        st, cnt = upRaw[i], 0
                else:
                    cnt = 0
            upH[i] = st
        REG = [None] * T
        cur = cand = None
        cnt = 0
        for i in range(T):
            if isnan(dd[i]):
                r = "BULL"
            elif dd[i] <= cfg["crashDD"] and v20[i] >= cfg["crashVol"]:
                r = "CRASH"
            else:
                r = "BULL" if upRaw[i] else "BEAR"
            if cur is None:
                cur = r
            elif r != cur:
                if r == cand:
                    cnt += 1
                else:
                    cand, cnt = r, 1
                if cnt >= cfg["regConfirm"]:
                    cur, cnt, cand = r, 0, None
            else:
                cnt, cand = 0, None
            REG[i] = cur
        wk = []
        for d in self.cal:
            dow = weekday_mon0(d)
            wk.append((d - dow) // 7)
        self.im20, self.im60, self.iret, self.ivol = im20, im60, iret, ivol
        self.dd, self.v20, self.upRaw, self.upH, self.up20, self.REG, self.wk = dd, v20, upRaw, upH, up20, REG, wk

    # ── 종목 선택·비중 ─────────────────────────────────────────
    def select(self, p, i) -> list[int]:
        c = []
        P, V, M20, M60 = self.P, self.V, self.M20, self.M60
        for s in range(self.S):
            v = V[s][i]
            if isnan(v) or isnan(P[s][i]):
                continue
            sel = p["sel"]
            if sel == "mom":
                if not (P[s][i] > M60[s][i] and M20[s][i] > M60[s][i]):
                    continue
                c.append((s, -self.SC[s][i]))
            elif sel == "lv":
                c.append((s, v))
            elif sel == "lvtr":
                if not P[s][i] > M60[s][i]:
                    continue
                c.append((s, v))
            elif sel == "rev":
                c.append((s, self.R21[s][i]))
        c.sort(key=lambda x: x[1])
        return [s for s, _ in c[: p["N"]]]

    def equity_target(self, p, i) -> float:
        w = p["w"]
        f = p.get("filt", "none")
        if f == "ma60" and not self.upRaw[i]:
            w = p["wDown"]
        if f == "ma60h" and not self.upH[i]:
            w = p["wDown"]
        if f == "ma20" and not self.up20[i]:
            w = p["wDown"]
        return w

    # ── 시뮬레이션 (단계 하나) ─────────────────────────────────
    def simulate(self, prof: dict, s0: int, length: int, trace: list | None = None) -> dict:
        P, M20, COST = self.P, self.M20, self.cost
        cash = 1.0
        q: dict[int, float] = {}
        shockLeft = 0
        wasShock = False
        lastReg = None
        rec, wrec, events = [], [], []

        def val(i):
            x = cash
            for s, n in q.items():
                px = P[s][i]
                if not isnan(px):
                    x += n * px
            return x

        v = 1.0
        for i in range(s0, s0 + length):
            j = i - 1
            rg = self.REG[j]
            p = prof[rg]
            forced = False
            if p.get("shockX") and self.iret[j] <= -p["shockX"]:
                if shockLeft == 0:
                    forced = True
                shockLeft = p["shockH"]
            regChange = lastReg is not None and rg != lastReg
            lastReg = rg
            reb = (i == s0 or self.wk[i] != self.wk[i - 1] or forced
                   or (wasShock and shockLeft == 0) or regChange)
            wasShock = shockLeft > 0
            if reb:
                V0 = val(i)
                w = self.equity_target(p, j)
                if shockLeft > 0:
                    w = min(0.95, w * p["shockMult"])
                sel = self.select(p, j) if w > 0 else []
                if trace is not None:
                    trace.append((i, "reb", w, list(sel)))
                tgt = {s: w * V0 / len(sel) for s in sel}
                minT = 0.002 * V0
                for s, n in list(q.items()):
                    px = P[s][i]
                    if isnan(px):
                        continue
                    want = tgt.get(s, 0)
                    cur = n * px
                    if cur - want > minT or (not want and cur > 0):
                        sell = (cur - want) / px
                        cash += sell * px * (1 - COST)
                        left = n - sell
                        if left <= 1e-12:
                            del q[s]
                        else:
                            q[s] = left
                for s, want in tgt.items():
                    px = P[s][i]
                    if isnan(px):
                        continue
                    cur = q.get(s, 0) * px
                    if want - cur > minT:
                        amt = min(want - cur, cash / (1 + COST))
                        if amt <= 0:
                            continue
                        cash -= amt * (1 + COST)
                        q[s] = q.get(s, 0) + amt / px
            elif p.get("exit20"):
                if trace is not None:
                    trace.append((i, "exit", None, [s for s in q if P[s][j] < M20[s][j]]))
                for s, n in list(q.items()):
                    if P[s][j] < M20[s][j]:
                        px = P[s][i]
                        if isnan(px):
                            continue
                        cash += n * px * (1 - COST)
                        del q[s]
            if shockLeft > 0:
                shockLeft -= 1
            v = val(i)
            rec.append(v)
            wrec.append(1 - cash / v)
        last = s0 + length - 1
        weights = {s: n * self.P[s][last] / v for s, n in q.items() if not isnan(self.P[s][last])}
        return {"rec": rec, "wrec": wrec, "hold": list(q.keys()), "weights": weights,
                "shockLeft": shockLeft, "wasShock": wasShock, "lastReg": lastReg}

    # ── 실전: 내일(다음 거래일) 할 일 ───────────────────────────
    def decide_next(self, R: dict, next_day: int) -> dict:
        """run() 결과 R 다음 거래일(next_day)에 대해 백테스트와 똑같은 규칙으로 판단한다."""
        cfg, m = self.cfg, self.cfg["meta"]
        T, L = self.T, m["L"]
        j = T - 1                                   # 판단 기준 = 마지막 종가
        k = R["len"]                                # 가상의 다음 날 위치
        C, W = R["C"], R["W"]
        lvl = R["lv"][-1]
        dow = weekday_mon0(next_day)
        new_week = (next_day - dow) // 7 != self.wk[j]
        level_reason = None
        tr = lambda l: C[l][k - 1] / C[l][k - 1 - L] - 1  # noqa: E731
        nl = lvl
        if new_week and k > L + 1:
            if lvl < len(cfg["levels"]) - 1 and tr(lvl) < m["down"]:
                nl = lvl + 1
                level_reason = f"{cfg['levels'][lvl]} 최근 {L}일 성과 {tr(lvl)*100:.1f}% < {m['down']*100:.0f}% → 한 단계 방어"
            elif lvl > m["base"] and tr(lvl - 1) > m["up"]:
                nl = lvl - 1
                level_reason = f"{cfg['levels'][lvl-1]} 최근 {L}일 성과 {tr(lvl-1)*100:.1f}% > {m['up']*100:.0f}% → 한 단계 공격"
        run = R["runs"][nl]
        prof = R["levels"][nl]
        rg = self.REG[j]
        p = prof[rg]
        shockLeft, wasShock = run["shockLeft"], run["wasShock"]
        forced = False
        if p.get("shockX") and self.iret[j] <= -p["shockX"]:
            if shockLeft == 0:
                forced = True
            shockLeft = p["shockH"]
        reg_change = rg != R["runs"][nl]["lastReg"]
        reasons = []
        if new_week:
            reasons.append("주간 리밸런싱(새 주 첫 거래일)")
        if forced:
            reasons.append(f"급락 반응: 코스피 {self.iret[j]*100:.2f}% ≤ −{p['shockX']*100:.1f}% → {p['shockH']}거래일 주식 비중 ×{p['shockMult']}")
        if wasShock and shockLeft == 0:
            reasons.append("급락 대기 종료 → 원래 비중 복귀")
        if reg_change:
            reasons.append(f"국면 전환: {R['runs'][nl]['lastReg']} → {rg}")
        if nl != lvl:
            reasons.append(f"단계 변경: {level_reason}")
        rebalance = bool(reasons)
        w = self.equity_target(p, j)
        filt_note = None
        if w != p["w"]:
            filt_note = {"ma60": "코스피 < 60일선", "ma60h": "코스피 < 60일선(3일 확인)", "ma20": "코스피 < 20일선"}[p["filt"]]
        if shockLeft > 0:
            w = min(0.95, w * p["shockMult"])
        sel = self.select(p, j) if (rebalance and w > 0) else []
        exits = []
        if not rebalance and p.get("exit20"):
            exits = [s for s in run["hold"] if self.P[s][j] < self.M20[s][j]]
        return {"level": nl, "level_prev": lvl, "level_reason": level_reason, "regime": rg,
                "regime_raw_today": self._raw_regime(j), "params": p, "equity_target": w, "filter_note": filt_note,
                "rebalance": rebalance, "reasons": reasons, "targets": sel,
                "exit20_sells": exits, "shock_days_left": shockLeft,
                "paper_holdings": run["weights"],
                "trailing": {cfg["levels"][l]: tr(l) for l in range(len(cfg["levels"]))} if k > L + 1 else {}}

    def _raw_regime(self, i):
        if isnan(self.dd[i]):
            return "BULL"
        if self.dd[i] <= self.cfg["crashDD"] and self.v20[i] >= self.cfg["crashVol"]:
            return "CRASH"
        return "BULL" if self.upRaw[i] else "BEAR"

    # ── 전체: 단계 3개 + 자동 단계 조정 ─────────────────────────
    def run(self, start: int | None = None, trace: bool = False) -> dict:
        cfg = self.cfg
        s0 = cfg["start"] if start is None else start
        length = self.T - s0
        levels = []
        for lv in cfg["levels"]:
            levels.append({r: {**p, **cfg["shock"]} for r, p in cfg["profiles"][lv].items()})
        traces = [[] for _ in levels] if trace else [None] * len(levels)
        runs = [self.simulate(pr, s0, length, traces[n]) for n, pr in enumerate(levels)]
        C = [r["rec"] for r in runs]
        W = [r["wrec"] for r in runs]
        dret = [[(c[k] / c[k - 1] - 1) if k else 0.0 for k in range(len(c))] for c in C]
        m = cfg["meta"]
        lvl = m["base"]
        eq, lv = [1.0], [lvl]
        switches = []
        for k in range(1, length):
            i = s0 + k
            if self.wk[i] != self.wk[i - 1] and k > m["L"] + 1:
                def tr(l):
                    return C[l][k - 1] / C[l][k - 1 - m["L"]] - 1
                nl = lvl
                if lvl < len(levels) - 1 and tr(lvl) < m["down"]:
                    nl = lvl + 1
                elif lvl > m["base"] and tr(lvl - 1) > m["up"]:
                    nl = lvl - 1
                if nl != lvl:
                    dw = abs(W[lvl][k - 1] - W[nl][k - 1])
                    eq[-1] *= 1 - self.cost * (dw + 0.5 * min(W[lvl][k - 1], W[nl][k - 1]))
                    switches.append((i, lvl, nl, tr(lvl), tr(nl) if nl < lvl else None))
                    lvl = nl
            eq.append(eq[-1] * (1 + dret[lvl][k]))
            lv.append(lvl)
        return {"C": C, "W": W, "eq": eq, "lv": lv, "runs": runs, "s0": s0, "len": length,
                "switches": switches, "levels": levels, "traces": traces}


# ── 구간 통계 (한 달 = 21거래일 구간을 5일 간격으로) ─────────────
def window_stats(eq: list[float], s0: int, T: int, keep=lambda s: True, step: int = 5, length: int = 21):
    rs = []
    for s in range(s0 + 60, T - length + 1, step):
        if not keep(s):
            continue
        k = s - s0
        a, b = eq[k - 1], eq[k + length - 1]
        pk, m = a, 0.0
        for j in range(k, k + length):
            pk = max(pk, eq[j])
            m = max(m, 1 - eq[j] / pk)
        rs.append((b / a - 1, m))
    if not rs:
        return None
    r = sorted(x[0] for x in rs)
    n = len(r)
    return {"n": n, "mean": sum(r) / n, "median": r[n >> 1], "pos": sum(1 for x in r if x > 0) / n,
            "p5": r[int(n * 0.05)], "worst": r[0], "avgMDD": sum(x[1] for x in rs) / n,
            "maxMDD": max(x[1] for x in rs)}
