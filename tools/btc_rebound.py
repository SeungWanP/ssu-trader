"""비트코인 급락 국면(50일선 −15% & 30일 −15%) 다음 N일 수익 분포 (읽기만, 2026-11-16 주인 질문)."""
import numpy as np
import yfinance as yf

s = yf.download("BTC-USD", start="2014-09-17", auto_adjust=False, progress=False)["Close"].dropna().squeeze()
ma50 = s.rolling(50).mean()
crash = (s / ma50 - 1 <= -0.15) & (s / s.shift(30) - 1 <= -0.15)
idx = np.where(crash.values)[0]
P = s.values
print(f"급락 국면 날 {len(idx)}일 (2014~), 마지막 {s.index[-1].date()} 종가 {P[-1]:,.0f} 급락={bool(crash.iloc[-1])}")
for H in (1, 3, 5, 7, 10, 14, 21):
    ii = [i for i in idx if i + H < len(P)]
    r = np.array([P[i + H] / P[i] - 1 for i in ii])
    dd = np.array([P[i:i + H + 1].min() / P[i] - 1 for i in ii])
    ep, last = 0, -999
    for i in ii:
        if i - last > H:
            ep, last = ep + 1, i
    print(f"{H:>2}일 뒤: 평균 {r.mean()*100:+.1f}% · 중앙값 {np.median(r)*100:+.1f}% · 오른 비율 {np.mean(r>0)*100:.0f}% · +10% 넘게 {np.mean(r>0.10)*100:.0f}% · "
          f"−10% 넘게 {np.mean(r<-0.10)*100:.0f}% · 그 사이 최대 하락 중앙값 {np.median(dd)*100:.1f}% · 겹치지 않는 사례 {ep}")
allr = {H: np.array([P[i + H] / P[i] - 1 for i in range(60, len(P) - H)]) for H in (7, 14)}
print("비교(아무 날): 7일 평균 {:+.1f}% 중앙값 {:+.1f}% · 14일 평균 {:+.1f}% 중앙값 {:+.1f}%".format(
    allr[7].mean()*100, np.median(allr[7])*100, allr[14].mean()*100, np.median(allr[14])*100))
