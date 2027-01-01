"""US 1-month fear (VIX) above 3-month fear (VIX3M): how big is the next Nifty day?"""
import json
from pathlib import Path
import pandas as pd, yfinance as yf

def g(s):
    d = yf.download(s, start="2007-12-01", interval="1d", auto_adjust=False, progress=False, multi_level_index=False)
    d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize(); return d.dropna(subset=["Close"])
v, m, n = g("^VIX")["Close"], g("^VIX3M")["Close"], g("^NSEI")
ratio = (v / m).dropna()
rng = ((n["High"] - n["Low"]) / n["Close"].shift()).dropna(); ok = rng > 0.0005; rng = rng[ok]
usual = rng.rolling(60).median().shift(); x = pd.DataFrame({"times": rng / usual, "ret": n["Close"].pct_change(), "next20": n["Close"].shift(-20) / n["Close"] - 1}).dropna(subset=["times"])
# the US night before the Indian day
x["ratio"] = [ratio[:d - pd.Timedelta(days=1)].iloc[-1] if len(ratio[:d - pd.Timedelta(days=1)]) else None for d in x.index]
x = x.dropna(subset=["ratio"]); x["iv"] = g("^INDIAVIX")["Close"].reindex(x.index).ffill().shift()
out = []
half = x.index[len(x) // 2]
for name, q in (("all", x), ("first", x[x.index < half]), ("second", x[x.index >= half])):
    for lab, k in (("fear", q["ratio"] > 1), ("near", (q["ratio"] > .95) & (q["ratio"] <= 1)), ("calm", q["ratio"] <= .95)):
        z = q[k]; out.append([name, lab, len(z), round(float(z.times.mean()), 2), round(float(z.ret.mean() * 100), 3), round(float(z.next20.mean() * 100), 2)])
print(x.index[0], x.index[-1]); [print(o) for o in out]
Path("cloud_state/fear_gauge.json").write_text(json.dumps(out))
