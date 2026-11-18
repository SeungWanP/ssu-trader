"""나스닥100 지수의 200일선 위치 확인 (읽기만, 2026-11-16 주인 질문)."""
import yfinance as yf

s = yf.download("^NDX", period="2y", auto_adjust=False, progress=False)["Close"].dropna().squeeze()
ma = s.rolling(200).mean()
for d in s.index[-5:]:
    print(d.date(), f"종가 {s[d]:,.2f}  200일선 {ma[d]:,.2f}  거리 {(s[d]/ma[d]-1)*100:+.2f}%")
last3 = [s[d] > ma[d] for d in s.index[-3:]]
print("3일 연속 위" if all(last3) else ("3일 연속 아래" if not any(last3) else "섞임"))
