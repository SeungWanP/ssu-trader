"""
포지션 대시보드 (Streamlit)

  실행:  streamlit run dashboard.py
  · 닉네임만 넣으면 공개 리더보드로 총자산·지갑·시장별 노출·수수료·MDD를 보여줍니다.
  · 환경변수 SSU_TOKEN 이 있으면 /api/me 로 종목별 포지션과 평가손익까지 보여줍니다.
  · 백테스트 탭은 report.py 가 만든 results_*.json 을 읽습니다.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import streamlit as st

import config
from api_client import Client, find_records

st.set_page_config(page_title="트레이딩 대시보드", layout="wide")
HERE = Path(__file__).parent


@st.cache_resource
def client() -> Client:
    return Client(dry_run=True)


@st.cache_data(ttl=config.POLL_SECONDS)
def public_snapshot():
    c = client()
    return c.leaderboard(), c.quote_map(), c.recent_fills(200), c.rules()


@st.cache_data(ttl=60)
def curves(hours: int):
    return client().curves(hours)


@st.cache_data(ttl=config.POLL_SECONDS)
def private_snapshot():
    c = client()
    me = c.me()
    try:
        fut = c.futures()
    except Exception as e:  # noqa: BLE001
        fut = {"error": str(e)}
    return me, fut


def krw(x: float) -> str:
    return f"{x:,.0f}원"


def first(d: dict, *keys, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


# ── 사이드바 ──────────────────────────────────────────────────────
st.sidebar.title("설정")
nick = st.sidebar.text_input("내 닉네임 또는 ID", value=st.session_state.get("nick", ""))
st.session_state["nick"] = nick
has_token = bool(client().token)
st.sidebar.caption(("🔑 토큰 감지됨 — 내 포지션 상세 표시" if has_token
                    else f"토큰 없음 — 공개 데이터만 표시 ({config.TOKEN_ENV})"))
dd_alert = st.sidebar.slider("낙폭 경고선 (%)", 1, 30, 10)
conc_alert = st.sidebar.slider("한 종목 비중 경고선 (%)", 5, 100, 25)
auto = st.sidebar.checkbox(f"{config.POLL_SECONDS}초마다 새로고침", value=False)

tab_live, tab_bt = st.tabs(["📊 실시간 포지션", "🧪 백테스트 결과"])

# ── 실시간 탭 ─────────────────────────────────────────────────────
with tab_live:
    try:
        lb, qmap, fills, rules = public_snapshot()
    except Exception as e:  # noqa: BLE001
        st.error(f"서버 연결 실패: {e}")
        st.stop()

    ranked = sorted(lb, key=lambda r: r["equityKrw"], reverse=True)
    me_row = next((r for r in ranked if nick and nick in (r["nickname"], r["id"])), None)
    mk = rules["markets"]
    st.caption(" · ".join(f"{v['label']} {'🟢 개장' if v['open'] else '⚪ 휴장'}" for v in mk.values())
               + f" · USD/KRW {rules['fxNow']['usdkrw']['rate']:,.1f}")

    if not me_row:
        st.info("왼쪽에 닉네임을 넣으면 내 계좌가 표시됩니다. 아래는 상위 10명입니다.")
        st.dataframe(pd.DataFrame([{
            "순위": i + 1, "이름": r["nickname"], "총자산": r["equityKrw"],
            "수익률%": r["returnPct"], "MDD%": r["maxDrawdownPct"], "거래": r["trades"]}
            for i, r in enumerate(ranked[:10])]), hide_index=True, width="stretch")
    else:
        rank = ranked.index(me_row) + 1
        eq = me_row["equityKrw"]
        ret = me_row["returnPct"]
        mdd = me_row["maxDrawdownPct"]
        costs = me_row["tradeFeeKrw"] + me_row["fxCostKrw"]

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("총자산", krw(eq), f"{ret:+.2f}%")
        c2.metric("순위", f"{rank} / {len(ranked)}")
        c3.metric("최대 낙폭(MDD)", f"{mdd:.2f}%")
        c4.metric("누적 비용", krw(costs), f"수수료 {krw(me_row['tradeFeeKrw'])}", delta_color="off")
        c5.metric("거래 / 환전", f"{me_row['trades']} / {me_row['conversions']}")

        if mdd >= dd_alert:
            st.error(f"⚠ 최대 낙폭 {mdd:.2f}% — 경고선 {dd_alert}% 초과. 봇을 멈추고 점검하세요.")
        if me_row.get("transitKrw"):
            st.warning(f"환전 중인 돈 {krw(me_row['transitKrw'])} — 도착 전에는 쓸 수 없습니다.")

        left, right = st.columns([1, 1])
        with left:
            st.subheader("지갑")
            w = me_row["wallets"]
            fw = me_row["futuresWallets"]
            st.dataframe(pd.DataFrame([
                {"구분": "현물", **w}, {"구분": "선물", "KRW": None, "USD": None, **fw}]),
                hide_index=True, width="stretch")
        with right:
            st.subheader("시장별 노출")
            bm = me_row.get("byMarket") or {}
            if bm:
                df_bm = pd.DataFrame([{
                    "시장": mk.get(k, {}).get("label", k), "평가액": v["valueKrw"],
                    "노출(절대값)": v["exposureKrw"], "평가손익": v["unrealizedKrw"],
                    "종목 수": v["positions"], "비중%": round(v["exposureKrw"] / eq * 100, 1)}
                    for k, v in bm.items()])
                st.dataframe(df_bm, hide_index=True, width="stretch")
            else:
                st.write("보유 포지션 없음 (현금 100%)")

        # 자산 곡선
        st.subheader("자산 곡선")
        hours = st.radio("기간", [1, 24, 72, 168], index=1, horizontal=True,
                         format_func=lambda h: {1: "1시간", 24: "24시간", 72: "3일", 168: "1주"}[h])
        cv = curves(hours)["curves"].get(me_row["id"])
        if cv:
            s = pd.DataFrame(cv, columns=["ts", "equity"])
            s["ts"] = pd.to_datetime(s["ts"], unit="ms").dt.tz_localize("UTC").dt.tz_convert("Asia/Seoul")
            st.line_chart(s.set_index("ts")["equity"], height=240)
        else:
            st.write("아직 기록이 없습니다.")

        # 종목별 포지션 (토큰 있을 때)
        st.subheader("종목별 포지션")
        if has_token:
            try:
                me, fut = private_snapshot()
                recs = find_records(me)
                rows = []
                for p in recs:
                    sym = p["symbol"]
                    q = qmap.get(sym, {})
                    qty = first(p, "qty", "quantity", "amount", default=0)
                    avg = first(p, "avgPrice", "avg", "avgCost", "entryPrice", "price")
                    px = q.get("price")
                    val = qty * px if px is not None else None
                    pnl_pct = (px / avg - 1) * 100 * (1 if qty >= 0 else -1) if (px and avg) else None
                    rows.append({"종목": sym, "이름": q.get("name", ""), "시장": q.get("market", ""),
                                 "수량": qty, "평균단가": avg, "현재가": px,
                                 "평가액(현지통화)": val, "수익률%": round(pnl_pct, 2) if pnl_pct is not None else None,
                                 "시세 지연(초)": round((time.time() * 1000 - q["ts"]) / 1000) if q.get("ts") else None})
                if rows:
                    pdf = pd.DataFrame(rows)
                    st.dataframe(pdf, hide_index=True, width="stretch")
                    stale = pdf[pdf["시세 지연(초)"].fillna(0) > config.QUOTE_STALE_MS / 1000]
                    if len(stale):
                        st.warning(f"시세가 120초 넘게 멈춘 종목 {len(stale)}개 — 서버가 이 종목 주문을 거부합니다(장 마감 등).")
                else:
                    st.write("포지션 없음")
                with st.expander("원본 응답 /api/me"):
                    st.json(me)
                with st.expander("선물 /api/futures"):
                    st.json(fut)
            except Exception as e:  # noqa: BLE001
                st.error(f"/api/me 조회 실패: {e} — 토큰 헤더 형식은 config.AUTH_HEADER 에서 바꿀 수 있습니다.")
        else:
            st.caption("토큰을 설정하면 종목별 수량·평균단가·평가손익을 보여줍니다. "
                       "지금은 아래 체결 내역으로 대신 확인하세요.")

        mine = [f for f in fills.get("fills", []) if f.get("nickname") == me_row["nickname"]]
        st.subheader(f"최근 내 체결 ({len(mine)}건)")
        if mine:
            fdf = pd.DataFrame(mine)
            fdf["시각"] = pd.to_datetime(fdf["ts"], unit="ms").dt.tz_localize("UTC").dt.tz_convert("Asia/Seoul")
            fdf["이름"] = fdf["symbol"].map(lambda s: qmap.get(s, {}).get("name", s))
            fdf["금액"] = fdf["qty"] * fdf["price"]
            st.dataframe(fdf[["시각", "symbol", "이름", "market", "side", "qty", "price", "금액", "currency"]],
                         hide_index=True, width="stretch")
            # 종목 집중도 (체결 기반 추정 순매수 금액)
            net = fdf.assign(signed=fdf["금액"] * fdf["side"].map({"buy": 1, "sell": -1}))
            conc = net.groupby("이름")["signed"].sum().abs().sort_values(ascending=False)
            top = conc.head(1)
            if len(top) and me_row["byMarket"]:
                fx = {"KRW": 1, "USD": rules["fxNow"]["usdkrw"]["rate"], "USDT": rules["fxNow"]["krwPerUsdt"]}
                cur = fdf.groupby("이름")["currency"].first()
                share = top.iloc[0] * fx.get(cur[top.index[0]], 1) / eq * 100
                if share >= conc_alert:
                    st.warning(f"한 종목({top.index[0]}) 비중 약 {share:.0f}% — 경고선 {conc_alert}% 초과")

    if auto:
        time.sleep(config.POLL_SECONDS)
        st.rerun()

# ── 백테스트 탭 ───────────────────────────────────────────────────
with tab_bt:
    files = sorted(HERE.glob("results_*.json"))
    if not files:
        st.info("먼저 `python report.py BTCUSDT` 처럼 실행해서 결과 파일을 만드세요.")
    else:
        f = st.selectbox("결과 파일", files, format_func=lambda p: p.stem.replace("results_", ""))
        res = json.loads(f.read_text())
        st.caption(f"{res['symbol']} · {res['start']} ~ {res['end']} · 일봉 {res['bars']}개 · 시작자금 10,000 기준")
        dates = [d for d, _ in res["price"]]
        st.dataframe(pd.DataFrame([{"전략": s["label"], **s["metrics"]} for s in res["strategies"]]),
                     hide_index=True, width="stretch")
        pick = st.multiselect("자산 곡선 비교", [s["label"] for s in res["strategies"]],
                              default=[s["label"] for s in res["strategies"]][:3])
        eqdf = pd.DataFrame({s["label"]: s["equity"] for s in res["strategies"] if s["label"] in pick},
                            index=pd.to_datetime(dates))
        st.line_chart(eqdf, height=320)
        st.subheader("과최적화 점검 (앞 70%로 고른 최적값 → 뒤 30%에서 성적)")
        st.dataframe(pd.DataFrame([{
            "전략": k, "최적 파라미터": json.dumps(v["best_params"]), "검증 시작": v["split_date"],
            "학습구간 샤프": v["in_sample"]["sharpe"], "검증구간 샤프": v["out_of_sample"]["sharpe"],
            "검증구간 수익%": v["out_of_sample"]["total_return_pct"],
            "같은 기간 보유 수익%": v.get("oos_buy_and_hold", {}).get("total_return_pct")}
            for k, v in res["walk_forward"].items()]), hide_index=True, width="stretch")
