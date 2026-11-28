"""
자동 조종기 — 매일 장 마감 뒤 실행. 사람이 없어도 국면·단계·비중·종목을 백테스트한 규칙대로 정한다.

  python tools/autopilot.py              # 시세 갱신 → 판단 → state/strategy_state.json
  python tools/autopilot.py --no-update  # 캐시된 시세로만

하는 일
  1. 시세 갱신 (tools/market_data.py)
  2. 2000년부터 전체 기간을 엔진으로 돌려 오늘까지의 단계(공격/균형/안정)·급락 상태를 재현
  3. 다음 거래일에 할 일을 결정: 리밸런싱 여부, 주식 비중, 종목, 20일선 이탈 매도
  4. 바뀐 것(국면·단계·비중)이 있으면 이유와 함께 journal/strategy_changes.jsonl 과 오늘 journal 에 기록
  5. 내일·모레 예정 이벤트 알림
  6. 비트코인 몫(sleeves.btc): 마지막 완성 일봉 > N일선(sleeves.btc.ma, 11/16부터 100)이면 총자산 weight 보유, 아니면 0 (tools/btc_sleeve.py)
  7. 역추세 몫(sleeves.rev): 매주 첫 거래일 최근 21거래일 가장 많이 빠진 5종목을 총자산 25% (rev_sleeve)

여기서 정한 내용을 tools/plan_orders.py 가 실제 주문 목록으로 바꾸고, /tick 이 주문한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import btc_sleeve  # noqa: E402
import dividend_guard  # noqa: E402
import endgame_approval  # noqa: E402
import market_data as md  # noqa: E402
from strategy_engine import Engine, isnan, load_config, weekday_mon0  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state" / "strategy_state.json"
CHANGES = ROOT / "journal" / "strategy_changes.jsonl"
KST = dt.timezone(dt.timedelta(hours=9))
SEL_KO = {"mom": "모멘텀", "lv": "저변동성", "lvtr": "60일선 위 저변동성", "rev": "역추세(21일 낙폭 상위)"}
REG_KO = {"BULL": "상승장", "BEAR": "하락장", "CRASH": "급락장"}


def next_weekday(day: int) -> int:
    d = day + 1
    while weekday_mon0(d) >= 5:
        d += 1
    return d


def metric(eng: Engine, p: dict, s: int, j: int) -> tuple[str, float]:
    sel = p["sel"]
    if sel == "mom":
        return "모멘텀 점수", eng.SC[s][j]
    if sel == "rev":
        return "21일 수익률", eng.R21[s][j]
    return "63일 변동성", eng.V[s][j]


def upcoming_events(day: int, horizon: int = 3) -> list[dict]:
    p = ROOT / "config" / "events.json"
    if not p.exists():
        return []
    out = []
    for e in json.loads(p.read_text(encoding="utf-8")).get("events", []):
        d = (dt.date.fromisoformat(e["date"]) - md.EPOCH).days
        if 0 <= d - day <= horizon:
            out.append({**e, "days_ahead": d - day})
    return out


def rev_sleeve(eng: Engine, D: dict, rv: dict, rw: float, j: int, nd: int, prev: dict) -> dict:
    """역추세 몫(sleeves.rev): 매주 첫 거래일에 최근 21거래일 가장 많이 빠진 N 종목을 총자산 rw 만큼 같은 비중으로.
    주중에는 지난 교체 때 고른 종목을 유지한다 (적응형 쪽이 주중에 리밸런싱해도 이 몫 종목은 그대로).
    백테스트: tools/backtest_options.py '2b' (역추세 25 + 적응형 60 + 비트코인 15)."""
    pr = prev.get("rev") or {}
    new_week = (nd - weekday_mon0(nd)) // 7 != eng.wk[j]
    reasons = []
    if new_week or not pr.get("codes"):
        idx = eng.select({"sel": "rev", "N": int(rv.get("N", 5))}, j)
        picked = md.day_to_date(eng.cal[j]) if hasattr(eng, "cal") else None
        if not pr.get("codes"):
            reasons.append(f"역추세 {len(idx)}종목 몫 시작 (총자산 {rw*100:.0f}%)")
        elif new_week:
            reasons.append("역추세 몫 주간 교체")
        codes = idx
    else:
        codes, picked = None, pr.get("picked")
    if pr.get("weight") is not None and abs(pr["weight"] - rw) > 1e-9:
        reasons.append(f"역추세 몫 비중 {pr['weight']*100:.0f}% → {rw*100:.0f}%")
    return {"new": codes, "picked": picked, "reasons": reasons}



def endgame_state(eg: dict, active: bool, approval: str | None, prev_eg: dict, closes: dict) -> dict:
    """막바지 선물 판단 (autopilot 16:10 과 선물 전용 실행 09:10 이 같이 쓴다).
    11/16 주인 결정: 급락 국면이면 롱, 아니면 ma일선 롱숏 (사전 등록 9·11). 시세를 못 받으면 어제 방향 유지 (모르면 바꾸지 않는다)."""
    cl, cr = eg.get("crash_long"), None
    try:
        es = btc_sleeve.signal(closes, eg["ma"])
        if cl:
            cr = btc_sleeve.crash_regime(closes, cl.get("ma", 50), cl.get("drop", 0.15), cl.get("lookback", 30))
    except Exception as e:  # noqa: BLE001
        es = {"ok": False, "reason": str(e)}
    if es.get("ok") and (not cl or (cr and cr.get("ok"))):
        side = "long" if (cl and cr["crash"]) or es["on"] else "short"
    else:
        side = prev_eg.get("side")
    if eg.get("force_side") in ("long", "short"):          # 11/28 주인 결정(사전 등록 16-13): 방향을 설정으로 고정
        side = eg["force_side"]
    return {"active": active, "start": eg["start"], "end": eg["end"],
            "weight": eg["weight"] if active else 0.0, "leverage": eg["leverage"],
            "symbol": eg["symbol"], "margin_mode": eg.get("margin_mode", "isolated"), "ma_n": eg["ma"],
            "side": side if active else None, "close": es.get("close"), "ma": es.get("ma"), "asof": es.get("asof"),
            "flipped": bool(es.get("flipped")), "ok": bool(es.get("ok")), "approval": approval,
            "rule": (f"주인 결정 {eg['force_side']} 고정 (사전 등록 16-13)" if eg.get("force_side") in ("long", "short")
                     else "급락→롱, 아니면 " + str(eg["ma"]) + "일선 롱숏" if cl else str(eg["ma"]) + "일선 롱숏"),
            "crash": (cr or {}).get("crash"), "crash_dist_ma": (cr or {}).get("dist_ma"), "crash_ret_lb": (cr or {}).get("ret_lb")}

def needs_run(now: dt.datetime | None = None) -> bool:
    """16:10 판단이 GitHub 예약 지연·누락으로 빠졌는지. 오늘 16시 이후에 만든 판단이 있으면 필요 없음."""
    now = now or dt.datetime.now(KST)
    try:
        g = dt.datetime.fromisoformat(json.loads((ROOT / "state" / "strategy_state.json").read_text(encoding="utf-8"))["generated"])
    except (OSError, ValueError, KeyError):
        return True
    if g.tzinfo is None:
        g = g.replace(tzinfo=KST)
    g = g.astimezone(KST)
    return not (g.date() == now.date() and g.hour >= 16)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-update", action="store_true")
    ap.add_argument("--check-needed", action="store_true",
                    help="예비 실행용: 오늘 16시 이후 판단이 이미 있으면 1, 없으면 0 으로 끝냄 (아무것도 바꾸지 않음)")
    a = ap.parse_args()
    if a.check_needed:
        sys.exit(0 if needs_run() else 1)
    if not a.no_update:
        try:
            md.update()
        except Exception as e:  # noqa: BLE001
            print(f"! 시세 갱신 실패 ({e}) — 캐시로 진행")
    cfg = load_config()
    names = json.loads(md.UNIVERSE.read_text(encoding="utf-8")) if md.UNIVERSE.exists() else {}
    cal, codes, PX, IDX = md.load()
    eng = Engine(cal, PX, IDX, cfg)
    R = eng.run()
    j = eng.T - 1
    asof = md.day_to_date(cal[j])
    nd = next_weekday(cal[j])
    D = eng.decide_next(R, nd)
    prev = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    lv_name = cfg["levels"][D["level"]]
    sleeves = cfg.get("sleeves", {})
    eg = sleeves.get("endgame")                      # 막바지 레버리지 (대회 마지막 며칠)
    eg_appr = endgame_approval.status(ROOT, eg["start"]) if eg else None
    eg_active = bool(eg) and eg["start"] <= md.day_to_date(nd) <= eg["end"] and eg_appr != "denied"   # 거절이면 막바지 없음
    scale = float(eg.get("others_scale", 1.0)) if eg_active else 1.0   # 선물 증거금만큼 나머지 몫을 줄인다
    kw = float(sleeves.get("kospi", 1.0)) * scale    # 적응형 코스피 몫 (총자산 대비)
    rv = sleeves.get("rev")
    rw = float(rv["weight"]) * scale if rv else 0.0
    R_ = rev_sleeve(eng, D, rv, rw, j, nd, prev) if rv else None
    if R_ and R_["reasons"]:
        if not D["rebalance"]:                      # 역추세 몫 때문에 맞추는 날: 적응형 쪽은 지금 들고 있어야 할 종목 그대로
            ph = D.get("paper_holdings") or {}
            D = {**D, "rebalance": True, "targets": sorted(ph) if D["equity_target"] > 0 else [], "exit20_sells": []}
        D = {**D, "reasons": D["reasons"] + R_["reasons"]}
    rev_idx = R_["new"] if (R_ and R_["new"] is not None) else \
        [codes.index(c) for c in (prev.get("rev") or {}).get("codes", []) if c in codes] if rv else []
    p = D["params"]
    mname, _ = metric(eng, p, 0, j)
    targets = []
    for rank, s in enumerate(D["targets"], 1):
        _, mv = metric(eng, p, s, j)
        targets.append({"code": codes[s], "name": names.get(codes[s], codes[s]), "rank": rank, "sleeve": "adaptive",
                        "label": SEL_KO[p["sel"]], "metric": mname, "value": None if isnan(mv) else round(mv, 4),
                        "weight": round(D["equity_target"] * kw / len(D["targets"]), 6)})
    for rank, s in enumerate(rev_idx, 1):
        w = round(rw / len(rev_idx), 6)
        mv = eng.R21[s][j]
        same = next((t for t in targets if t["code"] == codes[s]), None)
        if same:                                     # 두 몫이 같은 종목을 고르면 비중을 합친다
            same["weight"] = round(same["weight"] + w, 6)
            same["sleeve"] = "adaptive+rev"
            continue
        targets.append({"code": codes[s], "name": names.get(codes[s], codes[s]), "rank": rank, "sleeve": "rev",
                        "label": "역추세 몫", "metric": "21일 수익률", "value": None if isnan(mv) else round(mv, 4), "weight": w})
    rev_codes = [codes[s] for s in rev_idx]
    below20 = [codes[s] for s in range(eng.S) if eng.P[s][j] < eng.M20[s][j] and codes[s] not in rev_codes]
    st = {
        "asof": asof, "for_date": md.day_to_date(nd), "generated": dt.datetime.now(KST).isoformat(timespec="seconds"),
        "regime": D["regime"], "regime_ko": REG_KO[D["regime"]], "regime_raw_today": D["regime_raw_today"],
        "level": lv_name, "level_prev": cfg["levels"][D["level_prev"]], "level_reason": D["level_reason"],
        "params": p, "selection_ko": SEL_KO[p["sel"]], "equity_target": D["equity_target"],
        "kospi_sleeve": kw, "kospi_equity_total": round(D["equity_target"] * kw + rw, 4),
        "adaptive_equity_total": round(D["equity_target"] * kw, 4),
        "filter_note": D["filter_note"], "rebalance": D["rebalance"], "reasons": D["reasons"],
        "targets": targets, "exit20": bool(p.get("exit20")), "below_ma20": below20,
        "shock_days_left": D["shock_days_left"],
        "trailing_10d": {k: round(v, 4) for k, v in D["trailing"].items()},
        "kospi": {"close": IDX[j], "ma20": round(eng.im20[j], 2), "ma60": round(eng.im60[j], 2),
                  "day_ret": round(eng.iret[j], 4), "dd_1y": round(eng.dd[j], 4), "vol20": round(eng.v20[j], 4)},
        "events": upcoming_events(cal[j]),
        "backtest_paper_equity": round(R["eq"][-1], 4),
        "rev": {"weight": rw, "weight_cfg": rv["weight"], "N": rv.get("N", 5), "codes": rev_codes,
                "names": [names.get(c, c) for c in rev_codes], "picked": R_["picked"] if R_ else None} if rv else None,
    }
    bc = sleeves.get("btc")
    if bc:
        try:
            closes = btc_sleeve.load() if a.no_update else btc_sleeve.update()
            sig = btc_sleeve.signal(closes, bc["ma"])
        except Exception as e:  # noqa: BLE001
            sig = {"ok": False, "reason": f"BTC 시세 실패: {e}"}
        if sig.get("ok"):
            tw = bc["weight"] * scale if sig["on"] else 0.0
        else:   # 시세를 못 받으면 어제 판단을 유지 (모르면 바꾸지 않는다)
            tw = (prev.get("btc") or {}).get("target_weight")
        st["btc"] = {**sig, "symbol": bc["symbol"], "weight_cfg": bc["weight"], "band": bc["rebalance_band"],
                     "target_weight": tw}
    if eg:
        try:
            closes_eg = btc_sleeve.load()
        except Exception:  # noqa: BLE001
            closes_eg = {}
        import rival_check                      # 11/26: 교수님을 앞서면 선물만 정리 (다른 몫 비율은 그대로)
        lk = rival_check.locked(ROOT)   # 교수님 추월(설정 lockin) 또는 주인 지시(--force) 로 만든 표시
        st["endgame"] = endgame_state(eg, eg_active and not lk, eg_appr, prev.get("endgame") or {}, closes_eg)
        if lk:
            st["endgame"]["lockin"] = lk
    dg = cfg.get("dividend_guard") or {}
    if dg.get("enabled"):                       # 배당락 피하기: 목표·보유 종목의 다가오는 배당 (DART)
        held_codes = []
        try:
            from plan_orders import holdings
            held_codes = list(holdings(ROOT / "state" / "portfolio.json"))
        except Exception:  # noqa: BLE001
            pass
        chk = sorted({t["code"] for t in targets} | set((st.get("rev") or {}).get("codes", [])) | set(held_codes))
        try:
            res = dividend_guard.scan(chk, dt.date.fromisoformat(st["asof"]), None, int(dg.get("lookback_days", 120)))
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "events": [], "errors": [f"{type(e).__name__}"]}
        st["dividend"] = {**res, "checked": chk, "min_yield_pct": float(dg.get("min_yield_pct", 0.5))}
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    changed = []
    for key, label in (("regime", "국면"), ("level", "단계"), ("equity_target", "주식 비중")):
        if prev.get(key) != st[key]:
            changed.append(f"{label}: {prev.get(key)} → {st[key]}")
    if "btc" in st and (prev.get("btc") or {}).get("target_weight") != st["btc"]["target_weight"]:
        changed.append(f"비트코인 비중: {(prev.get('btc') or {}).get('target_weight')} → {st['btc']['target_weight']}")
    pe, ce = prev.get("endgame") or {}, st.get("endgame") or {}
    if (pe.get("active"), pe.get("side"), pe.get("approval")) != (ce.get("active"), ce.get("side"), ce.get("approval")) and ce:
        changed.append(f"막바지 선물: {pe.get('side') if pe.get('active') else '없음'} → "
                       f"{(ce['side'] + ' ' + str(ce['leverage']) + '배') if ce.get('active') else '없음'} ({endgame_approval.KO.get(ce.get('approval'), '-')})")
    if "rev" in st and st["rev"] and (prev.get("rev") or {}).get("codes") != st["rev"]["codes"]:
        changed.append(f"역추세 몫 종목: {', '.join(st['rev']['names'])}")
    if changed or st["rebalance"]:
        CHANGES.parent.mkdir(exist_ok=True)
        with CHANGES.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": st["generated"], "asof": asof, "for": st["for_date"], "changed": changed,
                                "reasons": st["reasons"], "level_reason": st["level_reason"],
                                "regime": st["regime"], "level": lv_name, "equity_target": st["equity_target"],
                                "btc": {k: st.get("btc", {}).get(k) for k in ("asof", "close", "ma", "on", "target_weight")},
                                "targets": [t["code"] for t in targets]}, ensure_ascii=False) + "\n")
    lines = [f"### {dt.datetime.now(KST):%H:%M} autopilot ({asof} 종가 기준 → {st['for_date']} 할 일)",
             f"- 국면 {st['regime_ko']}({st['regime']}) · 단계 {lv_name} · 선택 {st['selection_ko']} {p['N']}종목 · "
             f"주식 비중 {st['equity_target']*100:.0f}%" + (f" ({st['filter_note']} → 축소)" if st["filter_note"] else ""),
             f"- 코스피 {IDX[j]:,.2f} (일간 {eng.iret[j]*100:+.2f}%, 20일선 {eng.im20[j]:,.0f}, 60일선 {eng.im60[j]:,.0f}, "
             f"1년 고점 대비 {eng.dd[j]*100:.1f}%, 변동성 {eng.v20[j]*100:.0f}%)"]
    if changed:
        lines.append(f"- **변경**: {' / '.join(changed)}")
    b = st.get("btc")
    if b:
        if b.get("ok"):
            lines.append(f"- 비트코인 {b['asof']} 종가 {b['close']:,.0f} USDT · {b['ma_n']}일선 {b['ma']:,.0f} ({b['dist']*100:+.1f}%) → "
                         f"목표 {b['target_weight']*100:.0f}%" + (" · **신호 바뀜**" if b["flipped"] else ""))
        else:
            lines.append(f"- 비트코인 판단 실패 ({b.get('reason')}) — 어제 목표 {b['target_weight']} 유지")
    e = st.get("endgame")
    if e and e.get("active"):
        lines.append(f"- **막바지 선물** ({e['start']}~{e['end']}, {endgame_approval.KO[e['approval']]}): 총자산 {e['weight']*100:.0f}% 를 증거금으로 BTC {e['leverage']}배 "
                     f"{'롱' if e['side'] == 'long' else '숏'} (종가 {e['close']:,.0f} {'>' if e['side'] == 'long' else '≤'} {e['ma_n']}일선 {e['ma']:,.0f})"
                     + ("" if e["approval"] == "approved" else " — 주인 승인 전이라 주문하지 않음, 증거금 몫은 현금으로 둠"))
    elif e:
        lines.append(f"- 막바지 선물: {e['start']} 부터 ({endgame_approval.KO[e['approval']]})")
    lines.append(f"- 적응형 몫 {kw*100:.0f}% × 주식 비중 {st['equity_target']*100:.0f}% = 총자산의 {st['adaptive_equity_total']*100:.0f}%")
    if st.get("rev"):
        lines.append(f"- 역추세 몫 총자산 {rw*100:.0f}%: " + ", ".join(st["rev"]["names"]) + f" (고른 날 {st['rev']['picked']})")
    lines.append(f"- 내일 리밸런싱: {'예 — ' + '; '.join(st['reasons']) if st['rebalance'] else '아니오'}")
    dv = st.get("dividend")
    if dv:
        if dv.get("events"):
            for e in dv["events"]:
                act = "매도 대상" if (e.get("yield_pct") or 0) >= dv["min_yield_pct"] else "배당이 작아 그대로 둠"
                lines.append(f"- 배당: {names.get(e['code'], e['code'])} 기준일 {e['record']} · 배당락 {e['ex_date']} · 마지막 날 {e['last_cum']} · "
                             f"1주당 {e['dps']}원 · 시가배당률 {e['yield_pct']}% → {act}")
        else:
            lines.append(f"- 배당: {len(dv.get('checked', []))}종목 확인, 다가오는 배당 없음" if dv.get("ok") else f"- 배당 확인 못 함 ({'; '.join(dv.get('errors', [])[:2])}) — 배당락 매도 안 함")
    if st["shock_days_left"]:
        lines.append(f"- 급락 대기 {st['shock_days_left']}거래일 남음")
    for e in st["events"]:
        lines.append(f"- 예정 이벤트 D-{e['days_ahead']}: {e['date']} {e['name']} (규칙상 미리 줄이지 않음 — 급락 시 자동 반응)")
    jp = ROOT / "journal" / f"{dt.datetime.now(KST):%Y-%m-%d}.md"
    jp.parent.mkdir(exist_ok=True)
    with jp.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n")
    print("\n".join(lines))
    if targets:
        print("  목표 종목: " + ", ".join(f"{t['name']}({t['code']})" for t in targets))


if __name__ == "__main__":
    main()
