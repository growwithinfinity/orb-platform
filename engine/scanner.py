"""Stock scanner on DAILY data (free Yahoo, delayed). It ranks stocks by price move, volume surge and breakouts.
This is NOT order-flow / order-block data: that needs a live depth feed (e.g. a broker API)."""
from __future__ import annotations

import numpy as np
import pandas as pd

# Liquid NSE F&O stocks (Yahoo symbols). Edit freely.
UNIVERSE = ["RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "SBIN", "BHARTIARTL", "ITC", "LT", "KOTAKBANK",
            "AXISBANK", "HINDUNILVR", "BAJFINANCE", "MARUTI", "SUNPHARMA", "TITAN", "ASIANPAINT", "ULTRACEMCO",
            "NTPC", "POWERGRID", "ONGC", "TATAMOTORS", "TATASTEEL", "JSWSTEEL", "ADANIENT", "ADANIPORTS", "COALINDIA",
            "WIPRO", "HCLTECH", "TECHM", "M&M", "BAJAJFINSV", "NESTLEIND", "DRREDDY", "CIPLA", "GRASIM", "HINDALCO",
            "EICHERMOT", "HEROMOTOCO", "BPCL", "IOC", "DLF", "PNB", "BANKBARODA", "CANBK", "HAL", "BEL", "TRENT",
            "INDUSINDBK", "VEDL", "SAIL", "NMDC", "GAIL", "IRCTC", "ZOMATO", "DIVISLAB", "APOLLOHOSP", "SBILIFE"]


def to_yahoo(sym: str) -> str:
    return sym if (sym.startswith("^") or "." in sym) else sym + ".NS"


def fetch_daily(symbols: list[str], days: int = 90) -> dict[str, pd.DataFrame]:
    """One batched Yahoo download. Returns {symbol: DataFrame[open,high,low,close,volume]} (needs internet + yfinance)."""
    import yfinance as yf
    raw = yf.download([to_yahoo(s) for s in symbols], period=f"{days}d", interval="1d",
                      auto_adjust=False, progress=False, group_by="ticker", threads=True)
    out = {}
    for s in symbols:
        y = to_yahoo(s)
        try:
            d = raw[y] if isinstance(raw.columns, pd.MultiIndex) else raw
            d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
            if len(d) >= 25:
                out[s] = d
        except (KeyError, ValueError):
            continue
    return out


def analyse(sym: str, d: pd.DataFrame, lookback: int = 20) -> dict | None:
    if len(d) < lookback + 2:
        return None
    last, prev = d.iloc[-1], d.iloc[-2]
    hist = d.iloc[-(lookback + 1):-1]
    chg = (last["close"] / prev["close"] - 1) * 100
    vol_ratio = float(last["volume"] / hist["volume"].mean()) if hist["volume"].mean() > 0 else 0.0
    tr = pd.concat([d["high"] - d["low"], (d["high"] - d["close"].shift()).abs(), (d["low"] - d["close"].shift()).abs()], axis=1).max(axis=1)
    atr = float(tr.iloc[-14:].mean())
    breakout = "UP" if last["close"] > hist["high"].max() else "DOWN" if last["close"] < hist["low"].min() else None
    strength = float(np.sign(chg) * abs(chg) * min(max(vol_ratio, 0.5), 3.0) * (1.5 if breakout else 1.0))
    if strength >= 2.0:
        bias = "BULLISH"
    elif strength <= -2.0:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"
    px = float(last["close"])
    side = 1 if bias == "BULLISH" else -1 if bias == "BEARISH" else 0
    levels = None if side == 0 else {"side": "long" if side > 0 else "short", "entry": round(px, 2),
                                     "stop": round(px - side * atr, 2), "target": round(px + side * 2 * atr, 2), "rr": 2.0}
    return {"symbol": sym, "close": round(px, 2), "change_pct": round(float(chg), 2), "volume_ratio": round(vol_ratio, 2),
            "breakout_20d": breakout, "atr": round(atr, 2), "strength": round(strength, 2), "bias": bias, "levels": levels,
            "series": [round(float(x), 2) for x in d["close"].iloc[-30:]]}


def scan(data: dict[str, pd.DataFrame], top: int = 20) -> dict:
    rows = [r for r in (analyse(s, d) for s, d in data.items()) if r]
    rows.sort(key=lambda r: r["strength"], reverse=True)
    up = [r for r in rows if r["bias"] == "BULLISH"]
    dn = [r for r in rows if r["bias"] == "BEARISH"][::-1]
    return {"scanned": len(rows), "bullish_count": len(up), "bearish_count": len(dn),
            "neutral_count": len(rows) - len(up) - len(dn), "top_bullish": up[:top], "top_bearish": dn[:top],
            "all": [{k: r[k] for k in ("symbol", "close", "change_pct", "volume_ratio", "strength", "bias", "breakout_20d")} | {"series": r["series"][-12:]} for r in rows],
            "note": "Daily delayed data from Yahoo (free). Ranks by price move x volume surge, +50% if it breaks the 20-day range. "
                    "This is a price/volume screen, not real order flow. Levels use 1 ATR stop and 2R target; not advice."}
