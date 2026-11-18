"""
봇 실행 뼈대 — 기본은 DRY-RUN (주문을 실제로 보내지 않고 로그만 남김).

  python bot.py                  # 모의 실행: 무엇을 주문할지만 출력
  python bot.py --live           # 실제 주문 (주문 경로를 /api/docs 로 확인한 뒤에만!)

흐름: 일봉 신호 계산 → 내 포지션 조회 → 목표와 다르면 주문 → 대기 → 반복
안전장치:
  · 킬 스위치: 시작 대비 총자산이 --max-loss % 이상 줄면 신규 주문 중단
  · 주문 응답이 불확실(502/타임아웃)하면 재주문하지 않고 다음 조회로 확인
  · 한 번에 보내는 주문 금액 상한 (--max-order-usdt)
"""
from __future__ import annotations

import argparse
import logging
import time

import config
import data
import strategies as S
from api_client import Client, OrderUncertain, find_records

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")


def my_qty(me: dict, symbol: str) -> float:
    """/api/me 응답에서 종목 수량 찾기 (응답 형식이 확정되면 이 함수만 고치면 됩니다)."""
    for p in find_records(me):
        if p.get("symbol") == symbol:
            for k in ("qty", "quantity", "amount"):
                if k in p:
                    return float(p[k])
    return 0.0


def my_equity_krw(c: Client, nickname: str) -> float | None:
    for r in c.leaderboard():
        if nickname in (r["nickname"], r["id"]):
            return r["equityKrw"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--fast", type=int, default=20)
    ap.add_argument("--slow", type=int, default=60)
    ap.add_argument("--alloc-usdt", type=float, default=5000, help="이 전략에 배정할 USDT")
    ap.add_argument("--max-order-usdt", type=float, default=10000)
    ap.add_argument("--max-loss", type=float, default=10, help="킬 스위치 (총자산 대비 %%)")
    ap.add_argument("--interval", type=int, default=300, help="반복 간격(초)")
    ap.add_argument("--nickname", required=True)
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()

    c = Client(dry_run=not a.live)
    if a.live:
        log.warning("⚠ LIVE 모드 — 실제 주문을 보냅니다. 주문 경로: %s", config.ENDPOINTS["order"])
    start_eq = my_equity_krw(c, a.nickname)
    log.info("시작 총자산 %s", f"{start_eq:,.0f}원" if start_eq else "확인 불가")
    halted = False
    pending_check = False

    while True:
        try:
            eq = my_equity_krw(c, a.nickname)
            if start_eq and eq and (1 - eq / start_eq) * 100 >= a.max_loss and not halted:
                halted = True
                log.error("🛑 킬 스위치: 손실 %.2f%% ≥ %.1f%% — 신규 주문 중단", (1 - eq / start_eq) * 100, a.max_loss)

            df = data.fetch_binance(a.symbol, "1d", limit=a.slow + 5, cache=False)
            df = df.iloc[:-1]  # 아직 안 끝난 오늘 봉은 버림 (백테스트와 같은 조건)
            want = float(S.ma_cross(df, a.fast, a.slow).target.iloc[-1])   # 0 또는 1

            price = c.quote_map()[a.symbol]["price"]
            held = my_qty(c.me(), a.symbol) if c.token else 0.0
            if pending_check:
                log.info("직전 주문 불확실 → 이번 조회 수량 %.6f 로 확인 완료", held)
                pending_check = False

            target_qty = round(want * a.alloc_usdt / price, 6)
            diff = round(target_qty - held, 6)
            log.info("%s 가격 %.2f · 신호 %s · 보유 %.6f → 목표 %.6f", a.symbol, price,
                     "매수" if want else "현금", held, target_qty)

            if abs(diff) * price < 10:          # 10 USDT 미만 차이는 무시 (수수료 낭비 방지)
                pass
            elif halted and diff > 0:
                log.warning("킬 스위치 상태 — 매수 주문 생략 (청산만 허용)")
            else:
                qty = float(min(abs(diff), a.max_order_usdt / price))
                side = "buy" if diff > 0 else "sell"
                try:
                    res = c.order(a.symbol, side, round(qty, 6), note=f"ma{a.fast}/{a.slow}")
                    log.info("주문 결과: %s", res)
                except OrderUncertain as e:
                    log.error("%s", e)
                    pending_check = True       # 재주문 금지, 다음 루프에서 수량으로 확인
        except Exception as e:  # noqa: BLE001
            log.exception("루프 오류: %s", e)
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
