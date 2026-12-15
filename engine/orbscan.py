"""Intraday opening-range scan across many stocks (free Yahoo intraday bars, delayed ~15 min).
For each stock: today's opening range, whether price has broken out, when, and a stop/target plan."""
from __future__ import annotations

import pandas as pd

from .data import bar_minutes
from .scanner import to_yahoo


def fetch_intraday(symbols: list[str], interval: str = "5m", days: int = 5) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    raw = yf.download([to_yahoo(s) for s in symbols], period=f"{days}d", interval=interval,
                      auto_adjust=False, progress=False, group_by="ticker", threads=True)
    out = {}
    for s in symbols:
        try:
            d = raw[to_yahoo(s)] if isinstance(raw.columns, pd.MultiIndex) else raw
            d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
            idx = d.index
            d.index = idx.tz_localize("Asia/Kolkata") if idx.tz is None else idx.tz_convert("Asia/Kolkata")
            if len(d):
                out[s] = d
        except (KeyError, ValueError):
            continue
    return out


def analyse(sym: str, d: pd.DataFrame, or_minutes: int = 30, rr: float = 2.0, min_range_pct: float = 0.2) -> dict | None:
    d = d[(d.index.time >= pd.Timestamp("2000-01-01 09:15").time()) & (d.index.time <= pd.Timestamp("2000-01-01 15:29").time())]
    if d.empty:
        return None
    day = d.index.normalize().max()
    t = d[d.index.normalize() == day]
    bm = bar_minutes(d) if len(d) > 2 else 5
    or_end = t.index[0].normalize() + pd.Timedelta(hours=9, minutes=15 + or_minutes)
    rng_bars = t[t.index < or_end]
    after = t[t.index >= or_end]
    if len(rng_bars) * bm < or_minutes * 0.8:
        return {"symbol": sym, "state": "FORMING", "day": str(day.date())}
    hi, lo = float(rng_bars["high"].max()), float(rng_bars["low"].min())
    mid, width = (hi + lo) / 2, hi - lo
    px = float(t["close"].iloc[-1])
    res = {"symbol": sym, "day": str(day.date()), "or_high": round(hi, 2), "or_low": round(lo, 2),
           "range_pct": round(width / mid * 100, 2), "last": round(px, 2), "state": "INSIDE", "since": None, "plan": None}
    if width / mid * 100 < min_range_pct:
        res["state"] = "RANGE_TOO_SMALL"
        return res
    for ts, row in after.iterrows():
        if row["close"] > hi:
            res["state"], res["since"], side = "BREAKOUT_UP", ts.strftime("%H:%M"), 1
            break
        if row["close"] < lo:
            res["state"], res["since"], side = "BREAKOUT_DOWN", ts.strftime("%H:%M"), -1
            break
    if res["state"].startswith("BREAKOUT"):
        entry = hi if side > 0 else lo
        if (px - entry) * side <= 0:                      # price is back inside / beyond the other side
            res["state"] = "FAILED_BREAKOUT"
        stop = lo if side > 0 else hi
        r = abs(entry - stop)
        res["plan"] = {"side": "long" if side > 0 else "short", "entry": round(entry, 2), "stop": round(stop, 2),
                       "target": round(entry + side * rr * r, 2), "rr": rr}
        res["extended_pct"] = round((px - entry) * side / entry * 100, 2)
        if res["state"] == "FAILED_BREAKOUT":
            res["plan"] = None
    return res


def scan(data: dict[str, pd.DataFrame], or_minutes: int = 30) -> dict:
    rows = [r for r in (analyse(s, d, or_minutes) for s, d in data.items()) if r]
    order = {"BREAKOUT_UP": 0, "BREAKOUT_DOWN": 1, "INSIDE": 2, "FAILED_BREAKOUT": 2, "FORMING": 3, "RANGE_TOO_SMALL": 4}
    rows.sort(key=lambda r: (order.get(r["state"], 9), r["symbol"]))
    c = lambda st: sum(1 for r in rows if r["state"] == st)
    return {"scanned": len(rows), "up": c("BREAKOUT_UP"), "down": c("BREAKOUT_DOWN"), "inside": c("INSIDE"), "failed": c("FAILED_BREAKOUT"),
            "rows": rows, "or_minutes": or_minutes,
            "note": "Free Yahoo intraday data is delayed, so a breakout may already be old. Plan = our ORB rules: "
                    "stop at the opposite side of the range, 2R target. Not advice."}
