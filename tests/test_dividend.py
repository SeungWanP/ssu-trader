"""배당락 피하기 시험 — DART 응답 해석, 배당락일 계산, 주문 계획(마지막 날 매도·배당락 뒤 재매수).  python tests/test_dividend.py"""
import datetime as dt
import io
import json
import os
import sys
import zipfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / "tools"))
import dividend_guard as dg  # noqa: E402
from plan_orders import plan  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    if not cond:
        print("✗", name)


# 1. 공시 원문 해석 (DART '현금ㆍ현물배당결정' 표를 태그 지운 모양)
DOC = ("<TABLE><TR><TD>1. 배당구분</TD><TD>분기배당</TD></TR><TR><TD>2. 배당종류</TD><TD>현금배당</TD></TR>"
       "<TR><TD>3. 1주당 배당금(원)</TD><TD>보통주식</TD><TD>1,250</TD></TR><TR><TD>종류주식</TD><TD>-</TD></TR>"
       "<TR><TD>4. 시가배당율(%)</TD><TD>보통주식</TD><TD>1.4</TD></TR><TR><TD>5. 배당금총액(원)</TD><TD>12,345,678,000</TD></TR>"
       "<TR><TD>6. 배당기준일</TD><TD>2026-11-20</TD></TR><TR><TD>7. 배당금지급 예정일자</TD><TD>2026-12-10</TD></TR></TABLE>")
d = dg.parse_decision(dg._text(DOC.encode("utf-8")))
check("기준일", d["record"] == "2026-11-20")
check("1주당 배당금 (보통주)", d["dps"] == 1250)
check("지급 예정일", d["pay"] == "2026-12-10")
check("시가배당률 (보통주)", d["yield_pct"] == 1.4)
check("배당 구분", d["kind"] == "분기배당")
d2 = dg.parse_decision(dg._text("배당기준일 2026년 12월 31일 1주당 배당금(원) 보통주 361 시가배당률(%) 보통주 0.5".encode("euc-kr")))
check("한글 날짜·EUC-KR·'률' 표기", d2["record"] == "2026-12-31" and d2["dps"] == 361 and d2["yield_pct"] == 0.5)
check("못 읽으면 None (팔지 않게)", dg.parse_decision("관련 없는 문서")["record"] is None)

# 2. 배당락일 (T+2 결제: 배당락 = 기준일 전 거래일, 마지막 날 = 그 전 거래일)
ex, last = dg.ex_dates(dt.date(2026, 11, 20))
check("금요일 기준일 → 목 배당락·수 마지막 날", (ex.isoformat(), last.isoformat()) == ("2026-11-19", "2026-11-18"))
ex, last = dg.ex_dates(dt.date(2026, 12, 31))
check("연말 (12/31 휴장) → 12/29 배당락·12/28 마지막 날 (2024년 실제: 12/31 휴장 → 12/27 배당락과 같은 규칙)", (ex.isoformat(), last.isoformat()) == ("2026-12-29", "2026-12-28"))
ex, last = dg.ex_dates(dt.date(2026, 11, 24))
check("화요일 기준일 → 월 배당락·금 마지막 날 (주말 건너뜀)", (ex.isoformat(), last.isoformat()) == ("2026-11-23", "2026-11-20"))

# 3. 키 없으면 아무것도 안 함
os.environ.pop("DART_API_KEY", None)
r = dg.scan(["005930"], dt.date(2026, 11, 10))
check("키 없으면 이벤트 0·실패 표시", r["ok"] is False and r["events"] == [])

# 4. 가짜 DART 로 전체 흐름
os.environ["DART_API_KEY"] = "test"
dg.CACHE = Path(os.environ.get("TMPDIR", "/tmp")) / "test_dart_corpcode.json"
if dg.CACHE.exists():
    dg.CACHE.unlink()


def zipped(name, text, enc="utf-8"):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name, text.encode(enc))
    return b.getvalue()


CORP = "<result><list><corp_code>00555555</corp_code><corp_name>U</corp_name><stock_code> </stock_code></list>" \
       "<list><corp_code>00126380</corp_code><corp_name>A</corp_name><stock_code>005930</stock_code></list>" \
       "<list><corp_code>00164779</corp_code><corp_name>B</corp_name><stock_code>000660</stock_code></list>" \
       "<list><corp_code>00999999</corp_code><corp_name>C</corp_name><stock_code> </stock_code></list></result>"
calls = []


def fake_get(path, params, raw=False):
    calls.append(path)
    if path == "corpCode.xml":
        return zipped("CORPCODE.xml", CORP)
    if path == "list.json":
        if params["corp_code"] == "00126380":
            return {"status": "000", "list": [
                {"rcept_no": "20261020800100", "report_nm": "현금ㆍ현물배당결정", "rcept_dt": "20261020"},
                {"rcept_no": "20261021800200", "report_nm": "[기재정정]현금ㆍ현물배당결정", "rcept_dt": "20261021"},
                {"rcept_no": "20261022800300", "report_nm": "기업설명회(IR)개최", "rcept_dt": "20261022"},
                {"rcept_no": "20261023800400", "report_nm": "현금ㆍ현물배당결정(자회사의 주요경영사항)", "rcept_dt": "20261023"}]}
        return {"status": "013", "message": "조회된 데이타가 없습니다."}
    if path == "document.xml":
        if params["rcept_no"] == "20261021800200":
            return zipped("20261021800200.xml", DOC.replace("1,250", "1,300"))
        return zipped("x.xml", DOC)
    raise AssertionError(path)


dg._get = fake_get
r = dg.scan(["005930", "000660", "123456"], dt.date(2026, 11, 10))
e = r["events"]
check("고유번호 찾기·공시 읽기", r["ok"] and len(e) == 1 and e[0]["code"] == "005930")
check("자회사 공시는 건너뛰고 정정 공시(가장 최근)를 씀", e and e[0]["dps"] == 1300 and e[0]["rcept_no"] == "20261021800200")
check("배당락·마지막 날 계산", e and (e[0]["ex_date"], e[0]["last_cum"]) == ("2026-11-19", "2026-11-18"))
check("모르는 종목은 기록만", any("123456" in x for x in r["errors"]))
r2 = dg.scan(["005930"], dt.date(2026, 11, 21))
check("지난 배당은 무시", r2["events"] == [])
check("비상장사 다음 종목도 제 고유번호", dg.corp_codes().get("005930") == "00126380" and "00555555" not in dg.corp_codes().values())
check("고유번호 목록은 캐시", calls.count("corpCode.xml") == 1)


def paged_get(path, params, raw=False):          # 금융지주처럼 공시가 많아 배당결정이 2쪽에 있는 경우
    if path == "list.json":
        if params.get("page_no", 1) == 1:
            return {"status": "000", "total_page": 3, "list": [{"rcept_no": "2026110180000%d" % i, "report_nm": "자기주식취득결과보고서"} for i in range(5)]}
        if params["page_no"] == 2:
            return {"status": "000", "total_page": 3, "list": [{"rcept_no": "20261020800100", "report_nm": "현금ㆍ현물배당결정", "rcept_dt": "20261020"}]}
        raise AssertionError("찾은 뒤에도 다음 쪽을 읽음")
    return fake_get(path, params, raw)


dg._get = paged_get
r3 = dg.latest_decision("00126380", dt.date(2026, 11, 10))
check("2쪽에 있는 배당결정도 찾음", r3 is not None and r3["rcept_no"] == "20261020800100")
dg._get = fake_get
dg.CACHE.unlink()

# 5. 주문 계획
EV = {"code": "005930", "record": "2026-11-20", "ex_date": "2026-11-19", "last_cum": "2026-11-18", "dps": 1300, "yield_pct": 1.4,
      "kind": "분기배당", "rcept_no": "x"}
BASE = {"level": "안정형", "regime_ko": "급락장", "asof": "2026-11-17", "for_date": "2026-11-18", "rebalance": False, "equity_target": 0,
        "reasons": [], "selection_ko": "", "params": {"N": 10}, "exit20": False, "below_ma20": [], "targets": [],
        "rev": {"weight": 0.25, "codes": ["005930", "000660"]}, "dividend": {"ok": True, "events": [EV], "min_yield_pct": 0.5}}
PX = {"005930": 50_000.0, "000660": 100_000.0}
E = 10_000_000_000
res = plan(BASE, {"005930": 25_000, "000660": 12_500}, E, PX, 95_000_000)
sells = [o for o in res["orders"] if o["symbol"] == "005930" and o["side"] == "sell"]
check("마지막 날: 보유 전부 매도", sum(o["qty"] for o in sells) == 25_000)
check("마지막 날: 1억 이하로 분할", len(sells) >= 13 and all(o["est_krw"] <= 100_000_000 for o in sells))
check("매도 이유에 기준일·배당률", "배당락 피하기" in sells[0]["note"] and "1.4%" in sells[0]["note"])
check("매도 표시 (실행기가 기억)", all(o.get("dividend_exit", {}).get("ex_date") == "2026-11-19" for o in sells))
check("다른 종목은 그대로", not [o for o in res["orders"] if o["symbol"] == "000660"])

res = plan({**BASE, "dividend": {"ok": True, "events": [{**EV, "yield_pct": 0.3}], "min_yield_pct": 0.5}},
           {"005930": 25_000, "000660": 12_500}, E, PX, 95_000_000)
check("배당 0.3% (< 0.5%) 면 안 팖", res["orders"] == [])

res = plan({**BASE, "rebalance": True, "targets": [{"code": "005930", "name": "A", "rank": 1, "metric": "21일 수익률", "value": -0.2,
                                                     "weight": 0.025, "label": "역추세 몫"}]}, {}, E, PX, 95_000_000)
check("마지막 날엔 리밸런싱이어도 그 종목 안 삼", not [o for o in res["orders"] if o["symbol"] == "005930"]
      and any("사지 않음" in s for s in res["skipped"]))

res = plan({**BASE, "for_date": "2026-11-19", "dividend": {"ok": True, "events": [], "min_yield_pct": 0.5}}, {"000660": 12_500}, E, PX,
           95_000_000, {"005930": {"ex_date": "2026-11-19"}})
buys = [o for o in res["orders"] if o["symbol"] == "005930" and o["side"] == "buy"]
check("배당락일: 역추세 몫 원래 비중으로 다시 삼", abs(sum(o["est_krw"] for o in buys) - E * 0.25 / 2) < 100_000)
check("재매수 표시", all(o.get("dividend_rebuy") == "005930" for o in buys))
res = plan({**BASE, "for_date": "2026-11-18", "dividend": {"ok": True, "events": [], "min_yield_pct": 0.5}}, {}, E, PX,
           95_000_000, {"005930": {"ex_date": "2026-11-19"}})
check("배당락 전에는 다시 안 삼", not [o for o in res["orders"] if o["side"] == "buy" and o["symbol"] == "005930"])

# 6. 실행기: 배당으로 판 종목 기억 → 다시 사면 지움
import tempfile  # noqa: E402
import execute_plan as ex  # noqa: E402
ex.STATE = Path(tempfile.mkdtemp())
ex.div_mark({"dividend_exit": {"code": "005930", "ex_date": "2026-11-19"}})
m = json.loads((ex.STATE / "dividend_sold.json").read_text(encoding="utf-8"))
check("판 종목 기억", m.get("005930", {}).get("ex_date") == "2026-11-19")
ex.div_mark({"dividend_rebuy": "005930"})
check("다시 사면 지움", json.loads((ex.STATE / "dividend_sold.json").read_text(encoding="utf-8")) == {})
check("기준일이 휴장일(12/31)이면 배당락 = 그 전 마지막 거래일의 전날 (12/29)",
      dg.ex_dates(dt.date(2026, 12, 31)) == (dt.date(2026, 12, 29), dt.date(2026, 12, 28)))
check("기준일이 평일이면 배당락 = 전 거래일", dg.ex_dates(dt.date(2026, 11, 3))[0] == dt.date(2026, 11, 2))
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
