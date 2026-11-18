"""비트코인이 N일 안에 50일선 위로 마감할 확률 — 과거에 지금과 비슷한 거리에서 시작한 경우의 빈도 (읽기만, 2026-11-16)."""
import yfinance as yf

s = yf.download("BTC-USD", start="2014-09-17", auto_adjust=False, progress=False)["Close"].dropna().squeeze()
ma = s.rolling(50).mean()
d = s / ma - 1
r30 = s / s.shift(30) - 1
for t in s.index[-4:]:
    print(t.date(), f"종가 {s[t]:,.0f} 50일선 {ma[t]:,.0f} 거리 {d[t]*100:+.1f}% 30일 {r30[t]*100:+.1f}%")
now = d.iloc[-1]
H = 14
print(f"\n지금 거리 {now*100:+.1f}% · {H}일 안에 50일선 위로 마감한 비율")
for lo, hi, crash in ((now - 0.03, now + 0.03, False), (now - 0.03, now + 0.03, True), (now - 0.05, now + 0.05, False)):
    n = k = 0
    prev = None
    for i in range(60, len(s) - H):
        if not (lo <= d.iloc[i] <= hi):
            continue
        if crash and not (d.iloc[i] <= -0.15 or r30.iloc[i] <= -0.15):
            continue
        n += 1
        if (d.iloc[i + 1:i + H + 1] > 0).any():
            k += 1
    # 겹치지 않는 사례 수
    idx = [i for i in range(60, len(s) - H) if lo <= d.iloc[i] <= hi]
    ep, last = 0, -99
    for i in idx:
        if i - last > H:
            ep, last = ep + 1, i
    print(f"거리 {lo*100:+.0f}~{hi*100:+.0f}%{' · 급락(30일 −15%)' if crash else ''}: {k}/{n} = {k/max(n,1)*100:.0f}% (겹치지 않는 사례 약 {ep}개)")
