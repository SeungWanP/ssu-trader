"""
배당락 피하기 — 이 대회는 배당을 주지 않는다. 그런데 실제 시세는 배당락일에 배당금만큼 빠지므로, 들고 있으면 그 하락만 맞는다.
그래서 보유(또는 살 예정) 종목의 배당 공시를 DART 에서 찾아, 배당을 받을 수 있는 마지막 날(배당락 전날)에 팔고
배당락일부터 다시 산다. 왕복 비용(0.40%)보다 배당이 커야 이득이라 시가배당률 min_yield_pct(기본 0.5%) 이상일 때만.
(주인 결정 2026-11-10, config/strategy.json → dividend_guard)

  DART_API_KEY  OpenDART 인증키 (GitHub 저장소 비밀값). 없으면 아무것도 하지 않는다.

  python tools/dividend_guard.py 005930 000660     # PC 에서 확인: 최근 배당 공시와 배당락일을 보여 준다 (키는 화면에 안 나옴)

데이터: OpenDART  corpCode.xml(종목코드 → 고유번호, data/dart_corpcode_v2.json 캐시) → list.json(거래소공시 중 '배당결정')
        → document.xml(공시 원문)에서 배당기준일·1주당 배당금(보통주)·시가배당률(보통주)을 읽는다.
날짜: 한국 주식은 T+2 결제라 배당기준일 2거래일 전까지 사야 배당을 받는다 → 배당락일 = 기준일 1거래일 전,
      '마지막 날'(이날 팔면 배당 권리 값이 아직 주가에 있음) = 배당락일 1거래일 전.
안전: 조회·해석이 하나라도 실패하면 그 종목은 아무것도 하지 않는다 (모르면 팔지 않음).
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://opendart.fss.or.kr/api"
CACHE = ROOT / "data" / "dart_corpcode_v2.json"   # v1 은 비상장사 다음 종목을 잘못 짝지어 버림

# KRX 휴장일 (주말 제외). 배당락일 계산에만 쓴다. 틀리면 하루 어긋날 수 있어 주변 날짜를 기록에 같이 남긴다.
KRX_HOLIDAYS = {
    "2026-01-01", "2026-02-16", "2026-02-17", "2026-02-18", "2026-03-02", "2026-05-01", "2026-05-05", "2026-05-25",
    "2026-06-03", "2026-08-17", "2026-09-24", "2026-09-25", "2026-10-05", "2026-10-09", "2026-12-25", "2026-12-31",
    "2027-01-01", "2027-02-08", "2027-02-09", "2027-03-01",
}


def key() -> str | None:
    return os.environ.get("DART_API_KEY") or None


def _get(path: str, params: dict, raw: bool = False):
    q = urllib.parse.urlencode({"crtfc_key": key(), **params})
    with urllib.request.urlopen(f"{BASE}/{path}?{q}", timeout=30) as r:
        data = r.read()
    return data if raw else json.loads(data)


def trading_day(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in KRX_HOLIDAYS


def prev_trading_day(d: dt.date) -> dt.date:
    d -= dt.timedelta(days=1)
    while not trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def ex_dates(record: dt.date) -> tuple[dt.date, dt.date]:
    """(배당락일, 마지막 날) — 마지막 날 = 배당을 받을 수 있는 마지막 매수일 = 배당락일 전 거래일.
    T+2 결제라 기준일까지 결제가 끝나야 한다. 기준일이 휴장일(예: 12/31)이면 결제 마감은 그 전 마지막 거래일이므로
    배당락 = (기준일 이전 마지막 거래일)의 전 거래일. 예전엔 기준일 전 거래일로 잡아 휴장일 기준일에서 하루 늦었다(11/15 수정)."""
    settle = record if trading_day(record) else prev_trading_day(record)
    ex = prev_trading_day(settle)
    return ex, prev_trading_day(ex)


def corp_codes() -> dict[str, str]:
    """종목코드(6자리) → DART 고유번호(8자리). 7일 캐시."""
    try:
        if CACHE.exists() and (dt.datetime.now().timestamp() - CACHE.stat().st_mtime) < 7 * 86400:
            return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    z = zipfile.ZipFile(io.BytesIO(_get("corpCode.xml", {}, raw=True)))
    xml = z.read(z.namelist()[0]).decode("utf-8", "replace")
    out = {}
    for blk in re.findall(r"<list>(.*?)</list>", xml, re.S):     # 회사 하나씩 (비상장사는 종목코드가 비어 있음)
        cc = re.search(r"<corp_code>\s*(\d{8})\s*</corp_code>", blk)
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", blk)
        if cc and sc:
            out[sc.group(1)] = cc.group(1)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(out), encoding="utf-8")
    return out


def _text(blob: bytes) -> str:
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            t = blob.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        t = blob.decode("utf-8", "replace")
    t = re.sub(r"<[^>]+>", " ", t)
    t = t.replace("&nbsp;", " ").replace("&cr;", " ")
    return re.sub(r"\s+", " ", t)


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def parse_decision(text: str) -> dict:
    """'현금ㆍ현물배당결정' 원문 텍스트 → {record, dps, yield_pct, kind}. 못 읽은 값은 None."""
    out = {"record": None, "dps": None, "yield_pct": None, "kind": None, "pay": None}
    m = re.search(r"배당기준일\s*[^0-9]{0,20}?(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", text)
    if m:
        try:
            out["record"] = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    m = re.search(r"1\s*주\s*당\s*배당금[^0-9]{0,40}?보통\s*주(?:식)?\s*([\d,]+(?:\.\d+)?)", text)
    if m:
        out["dps"] = _num(m.group(1))
    m = re.search(r"시가\s*배당\s*[율률][^0-9]{0,40}?보통\s*주(?:식)?\s*([\d.]+)", text)
    if m:
        out["yield_pct"] = _num(m.group(1))
    m = re.search(r"배당금\s*지급\s*예정\s*일자?\s*[^0-9]{0,20}?(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", text)
    if m:
        try:
            out["pay"] = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    m = re.search(r"배당\s*구분\s*(분기배당|중간배당|결산배당|특별배당)", text)
    if m:
        out["kind"] = m.group(1)
    return out


MAX_PAGES = 10


def latest_decision(corp: str, today: dt.date, lookback_days: int = 120) -> dict | None:
    """최근 lookback_days 안의 '배당결정' 공시 중 가장 최근 것을 읽는다 (정정 공시면 정정본)."""
    rows: list = []
    for page in range(1, MAX_PAGES + 1):     # 금융지주처럼 거래소 공시가 많으면 1쪽(100건)에 배당결정이 안 들어옴 → 찾을 때까지 넘김
        r = _get("list.json", {"corp_code": corp, "bgn_de": (today - dt.timedelta(days=lookback_days)).strftime("%Y%m%d"),
                               "end_de": today.strftime("%Y%m%d"), "pblntf_ty": "I", "page_no": page, "page_count": 100})
        if r.get("status") not in ("000", "013"):        # 013 = 조회된 데이터 없음
            raise RuntimeError(f"DART list.json {r.get('status')} {r.get('message')}")
        rows = [x for x in r.get("list", []) if "배당결정" in x.get("report_nm", "")
                and "자회사" not in x.get("report_nm", "")]      # 지주사가 대신 낸 자회사 배당 공시는 제외
        if rows or page >= int(r.get("total_page") or 1):
            break
    if not rows:
        return None
    rows.sort(key=lambda x: x["rcept_no"], reverse=True)
    rc = rows[0]["rcept_no"]
    z = zipfile.ZipFile(io.BytesIO(_get("document.xml", {"rcept_no": rc}, raw=True)))
    text = " ".join(_text(z.read(n)) for n in z.namelist())
    return {**parse_decision(text), "rcept_no": rc, "report_nm": rows[0]["report_nm"], "rcept_dt": rows[0].get("rcept_dt")}


def scan(codes: list[str], today: dt.date, prices: dict[str, float] | None = None, lookback_days: int = 120) -> dict:
    """codes 의 다가오는 배당 이벤트. 돌려줌: {"ok": bool, "events": [...], "errors": [...]}"""
    if not key():
        return {"ok": False, "events": [], "errors": ["DART_API_KEY 없음 — 배당락 확인 안 함"]}
    try:
        cm = corp_codes()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "events": [], "errors": [f"고유번호 목록 실패: {type(e).__name__}"]}
    events, errors = [], []
    for c in codes:
        corp = cm.get(c)
        if not corp:
            errors.append(f"{c}: DART 고유번호 없음")
            continue
        try:
            d = latest_decision(corp, today, lookback_days)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{c}: {type(e).__name__} {str(e)[:80]}")
            continue
        if not d or not d["record"]:
            continue
        rec = dt.date.fromisoformat(d["record"])
        if rec < today:
            continue                                       # 이미 지난 배당
        ex, last = ex_dates(rec)
        y = d["yield_pct"]
        if y is None and d["dps"] and prices and prices.get(c):
            y = round(d["dps"] / prices[c] * 100, 3)       # 시가배당률이 없으면 지금 주가로 계산
        events.append({"code": c, "record": d["record"], "ex_date": ex.isoformat(), "last_cum": last.isoformat(),
                       "dps": d["dps"], "yield_pct": y, "kind": d["kind"], "rcept_no": d["rcept_no"]})
    return {"ok": True, "events": events, "errors": errors}


def month_report(month: str, today: dt.date) -> None:
    """대회 코스피 종목 전체에서 배당기준일·배당락일·지급일 중 하나가 month(YYYY-MM)에 있는 것."""
    import time
    names = json.loads((ROOT / "state" / "universe_kospi.json").read_text(encoding="utf-8"))
    try:                                   # 국채 ETF 는 배당결정 공시 대상이 아님
        for c in json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8")).get("universe_exclude", []):
            names.pop(c, None)
    except (OSError, ValueError):
        pass
    try:
        st = json.loads((ROOT / "state" / "strategy_state.json").read_text(encoding="utf-8"))
        mine = {t["code"] for t in st.get("targets", [])} | set((st.get("rev") or {}).get("codes", []))
    except (OSError, ValueError):
        mine = set()
    cm = corp_codes()
    rows, errs = [], []
    for n, c in enumerate(sorted(names), 1):
        print(f"\r{n}/{len(names)} 확인 중…", end="", file=sys.stderr, flush=True)
        if not cm.get(c):
            errs.append(f"{c} 고유번호 없음")
            continue
        try:
            d = latest_decision(cm[c], today, 200)
        except Exception as e:  # noqa: BLE001
            errs.append(f"{c} {type(e).__name__}")
            continue
        time.sleep(0.15)
        if not d or not d["record"]:
            continue
        ex, last = ex_dates(dt.date.fromisoformat(d["record"]))
        dates = [d["record"], ex.isoformat(), d.get("pay") or ""]
        if any(x.startswith(month) for x in dates):
            rows.append((ex.isoformat(), c, d, last.isoformat()))
    print(file=sys.stderr)
    print(f"{month} 에 배당기준일·배당락일·지급일이 있는 대회 코스피 종목: {len(rows)}개 (전체 {len(names)}개 확인)")
    print("배당락일    | 종목 | 구분 | 기준일 | 배당락 전 마지막 날 | 지급일 | 1주당 | 시가배당률 | 우리 목표")
    for ex, c, d, last in sorted(rows):
        y = d["yield_pct"]
        print(f"{ex} | {names[c]}({c}) | {d['kind'] or '-'} | {d['record']} | {last} | {d.get('pay') or '-'} | "
              f"{d['dps']}원 | {y if y is not None else '-'}% | {'보유/목표' if c in mine else ''}")
    if errs:
        print("확인 못 함: " + ", ".join(errs))


if __name__ == "__main__":
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    if "--month" in sys.argv:
        if not key():
            sys.exit("DART_API_KEY 환경변수가 없습니다.")
        i = sys.argv.index("--month")
        month_report(sys.argv[i + 1] if len(sys.argv) > i + 1 else today.strftime("%Y-%m"), today)
        sys.exit(0)
    codes = [c for c in sys.argv[1:] if c.isdigit() and len(c) == 6]
    if not codes:
        sys.exit(__doc__)
    if not key():
        sys.exit("DART_API_KEY 환경변수가 없습니다. PowerShell: $env:DART_API_KEY = Read-Host '키'  (화면·파일에 남지 않음)")
    cm = corp_codes()
    print(f"고유번호 {len(cm)}개 로드")
    for c in codes:
        corp = cm.get(c)
        if not corp:
            print(f"{c}: 고유번호 없음")
            continue
        d = latest_decision(corp, today, 400)
        if not d:
            print(f"{c}: 최근 400일 배당결정 공시 없음")
            continue
        rec = d["record"]
        ex = ex_dates(dt.date.fromisoformat(rec)) if rec else None
        print(f"{c}: {d['rcept_dt']} {d['report_nm']} · 구분 {d['kind']} · 기준일 {rec} · 배당락 {ex and ex[0]} · 마지막 날 {ex and ex[1]} "
              f"· 지급일 {d.get('pay')} · 1주당 {d['dps']}원 · 시가배당률 {d['yield_pct']}%")
