"""Daily candles for the indexes (Upstox if the token works, Yahoo otherwise). Used by the app and the cloud runner."""
from __future__ import annotations

import pandas as pd

from engine import upstox


def index_daily(sym: str) -> pd.DataFrame:
    try:
        d = upstox.fetch_candles(sym, "1d", 3000)
    except Exception:
        import yfinance as yf
        raw = yf.download(sym, period="max", interval="1d", auto_adjust=False, progress=False)
        raw.columns = [c[0].lower() if isinstance(c, tuple) else str(c).lower() for c in raw.columns]
        d = raw[["open", "high", "low", "close"]].dropna()
    d = d.copy(); d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize()   # keep the local (IST) date
    return d[d.index >= "2012-01-01"]
