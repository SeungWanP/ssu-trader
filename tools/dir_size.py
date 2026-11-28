"""사전 등록 16-13: 지금 시세에서 방향(롱·숏) × 크기 × 정리 규칙 (읽기만). python tools/dir_size.py"""
from __future__ import annotations

import numpy as np
import yfinance as yf


def main() -> int:
    h = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    d = yf.download("BTC-USD", start="2024-06-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    m50 = d.rolling(50).mean()
    crash_days = {i.date() for i, v in d.items() if m50[i] == m50[i] and v / m50[i] - 1 <= -0.15
                  and d.index.get_loc(i) >= 30 and v / d.iloc[d.index.get_loc(i) - 30] - 1 <= -0.15}
    P = h.values
    H, GAP, CUSH, NOW, BUF, C = 50, 0.0203, 0.0555, 0.379, 0.003, 0.001
    allst = list(range(len(P) - H))
    crst = [s for s in allst if (h.index[s].date() - __import__("datetime").timedelta(days=1)) in crash_days]
    print(f"# 사전 등록 16-13 (비트코인 1시간 봉 {h.index[0]:%Y-%m-%d}~{h.index[-1]:%Y-%m-%d}, {H}시간 구간: 모든 시간 {len(allst)} · 급락 국면 {len(crst)})\n")
    print(f"- 출발: {GAP*100:.2f}%p 뒤 · 21등까지 {CUSH*100:.2f}%p · 지금 롱 명목 {NOW:.0%}\n")
    out = {}
    for lab, ST in (("급락 국면 시작 (판정)", crst), ("모든 시간 (참고)", allst)):
        r = np.array([P[s + 1:s + H + 1] / P[s] - 1 for s in ST])
        print(f"## {lab} — {H}시간 수익 평균 {r[:, -1].mean()*100:+.2f}% · 오른 비율 {(r[:, -1] > 0).mean():.0%}\n")
        print("| 방향 | 명목 | 안전장치 | 교수님 이김 | 21등 밖 |")
        print("|---|---:|---|---:|---:|")
        for side in (1, -1):
            for n in (NOW, 0.80, 1.00, 1.20, 1.50):
                for X in (None, 0.035):
                    cost0 = C * (abs(n - NOW) if side == 1 else NOW + n)
                    path = side * n * r - cost0
                    up = path - C * n >= GAP + BUF
                    dn = path <= -X if X else np.zeros_like(path, bool)
                    tu = np.where(up.any(1), up.argmax(1), H + 1)
                    td = np.where(dn.any(1), dn.argmax(1), H + 1)
                    win = (tu < td) | ((tu == td) & (path[:, -1] > GAP))
                    cutv = np.array([path[i, td[i]] - C * n if td[i] <= H - 1 else 0 for i in range(len(path))])
                    outm = ((td < tu) & (cutv < -CUSH)) | ((tu == td) & (path[:, -1] < -CUSH))
                    pw, po = win.mean(), outm.mean()
                    if ST is crst:
                        out[(side, n, X)] = (pw, po)
                    print(f"| {'롱' if side == 1 else '숏'} | {n:.0%} | {'없음' if X is None else f'{X*100:.1f}%p'} | {pw:.1%} | {po:.1%} |")
        print("")
    ok = [k for k in out if out[k][1] <= 0.03]
    top = max(out[k][0] for k in ok)
    tie = [k for k in ok if top - out[k][0] <= 0.01]
    pick = sorted(tie, key=lambda k: (-k[0], k[1]))[0]
    print(f"- 판정: **{'롱' if pick[0] == 1 else '숏'} 명목 {pick[1]:.0%} · 안전장치 {'없음' if pick[2] is None else f'{pick[2]*100:.1f}%p'}** "
          f"(이김 {out[pick][0]:.1%}, 21등 밖 {out[pick][1]:.1%}) · 같은 크기 반대 방향: {out.get((-pick[0], pick[1], pick[2]))}")
    print("- 한계: 강제청산·펀딩비 무시, 교수님 월요일 나스닥 30분·환율 무시, 21등 고정, 겹치는 구간, 급락 국면 표본은 2년 안의 몇 번뿐.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
