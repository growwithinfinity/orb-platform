"""Trend Band on FAKE MONEY ONLY. Nothing here can place a real order.

15-minute candles of Nifty and Bank Nifty, half the money in each, buying only.
Buy when a candle closes above the upper line: average of the last 200 candles + 1 standard deviation.
Sell when a candle closes under that average. The fake trade uses the close of the NEXT candle, never the price that gave the signal.
Source: a PhonePe / Trading Edge video (rule read from the screen), with the earlier of two exits. Our test: 2012 to 2026, static/monthly.json -> band.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from engine import prices, storage
from engine.autopilot import IST

FILE, CAPITAL, LENGTH, DEV, COST, NEED = "band.json", 1_000_000.0, 200, 1.0, .0005, 120
MARKETS = {"nifty": ("Nifty", "^NSEI"), "bank": ("Bank Nifty", "^NSEBANK")}


def finished(d: pd.DataFrame, now: datetime) -> pd.Series:
    """Closes of finished 15-minute candles, in Indian time."""
    c = d["close"].dropna()
    i = pd.DatetimeIndex(c.index)
    c.index = (i.tz_convert(IST) if i.tz is not None else i).tz_localize(None)
    c = c[~c.index.duplicated()].sort_index()
    m = c.index.hour * 60 + c.index.minute
    return c[(m >= 555) & (m < 930) & (c.index + timedelta(minutes=15) <= now.replace(tzinfo=None))]


def signal(c: pd.Series) -> pd.DataFrame:
    """Rule on every candle: hold (1) or stay out (0). Uses candles up to that one only."""
    a, s = c.rolling(LENGTH).mean(), c.rolling(LENGTH).std(ddof=0)
    up, want, p = a + DEV * s, [], 0
    for x, u, m in zip(c.values, up.values, a.values):
        if u == u:
            p = 1 if x > u else 0 if x < m else p
        want.append(p)
    return pd.DataFrame({"close": c, "upper": up, "middle": a, "want": want})


def fetch() -> dict[str, pd.DataFrame]:
    got = prices.grab([v[1] for v in MARKETS.values()], interval="15m", period="60d", auto_adjust=False)
    return {k: got[v[1]] for k, v in MARKETS.items() if v[1] in got}


def step(q: dict, t: pd.DataFrame) -> list[str]:
    """Move one market forward over all new candles. q keeps its own half of the money."""
    out, name = [], MARKETS[q["id"]][0]
    for when, r in t[t.index > pd.Timestamp(q["last"])].iterrows():
        px = float(r["close"])
        if q["next"] is not None and q["next"] != bool(q["open"]):                     # ordered by the candle before this one
            if q["next"]:
                q["units"], q["cash"], q["open"] = q["cash"] * (1 - COST) / px, 0.0, {"at": str(when), "price": round(px, 2)}
                out.append(f"FAKE-MONEY Trend Band: bought {name} at {px:,.0f} ({when:%d %b %H:%M}). Not advice.")
            else:
                q["cash"], q["units"] = q["units"] * px * (1 - COST), 0.0
                e = q["open"]; pct = round((px / e["price"] * (1 - COST) ** 2 - 1) * 100, 2); q["open"] = None
                q["trades"].append({"bought": e["at"], "entry": e["price"], "sold": str(when), "exit": round(px, 2), "pct": pct})
                out.append(f"FAKE-MONEY Trend Band: sold {name} at {px:,.0f}, {pct:+.2f}%.")
        q["next"] = bool(r["want"]) if r["want"] != q["rule"] else q["next"] if q["next"] != bool(q["open"]) else None
        q["rule"], q["last"] = int(r["want"]), str(when)
        day, worth = str(when.date()), round(q["cash"] + q["units"] * px, 2)
        if q["curve"] and q["curve"][-1][0] == day:
            q["curve"][-1] = [day, worth, px]
        else:
            q["curve"].append([day, worth, px])
    return out


def run(got: dict | None = None, now: datetime | None = None) -> tuple[dict, list[str]]:
    now = now or datetime.now(IST)
    got, st, out = got or fetch(), storage.load(FILE, {}), []
    for k in MARKETS:
        if k not in got:
            continue
        t = signal(finished(got[k], now)).dropna(subset=["middle"])
        if t.empty:
            continue
        if k not in st:                                    # start flat and wait for a fresh signal: never join a trade late
            st[k] = {"id": k, "start": str(t.index[-1].date()), "base": float(t["close"].iloc[-1]), "last": str(t.index[-1]), "rule": int(t["want"].iloc[-1]),
                     "next": None, "cash": CAPITAL / 2, "units": 0.0, "open": None, "curve": [], "trades": []}
        else:
            if pd.Timestamp(st[k]["last"]) < t.index[0]:   # away longer than Yahoo's 60 days: a gap would be false
                st[k].update(last=str(t.index[0]), rule=int(t["want"].iloc[0]))
            out += step(st[k], t)
    storage.save(FILE, st)
    return view(st), out


def now_state(got: dict | None = None, now: datetime | None = None) -> list[dict]:
    """What the rule says at the last finished candle. For the page."""
    now, out = now or datetime.now(IST), []
    for k, d in (got or fetch()).items():
        t = signal(finished(d, now)).dropna(subset=["middle"])
        if len(t):
            r = t.iloc[-1]
            out.append({"id": k, "name": MARKETS[k][0], "at": str(t.index[-1] + timedelta(minutes=15))[:16], "price": round(float(r["close"]), 2), "upper": round(float(r["upper"]), 2),
                        "middle": round(float(r["middle"]), 2), "hold": bool(r["want"])})
    return out


def view(st: dict) -> dict:
    qs = [st[k] for k in MARKETS if st.get(k)]
    if len(qs) < 2:
        return {"started": False, "need": NEED}
    lines = [dict((x[0], x[1]) for x in q["curve"]) for q in qs]
    days = sorted(set(lines[0]) | set(lines[1]))
    last, money = [CAPITAL / 2] * 2, [CAPITAL]
    for d in days:
        last = [x.get(d, y) for x, y in zip(lines, last)]
        money.append(sum(last))
    fall = float(max(1 - np.array(money) / np.maximum.accumulate(money)))
    n = qs[0]
    trades = sorted(({"market": MARKETS[q["id"]][0], **t} for q in qs for t in q["trades"]), key=lambda t: t["sold"], reverse=True)
    return {"started": True, "need": NEED, "start": n["start"], "last": max(q["last"] for q in qs)[:10], "days": len(days), "money": round(money[-1], 2), "pct": round((money[-1] / CAPITAL - 1) * 100, 2),
            "market_pct": round((n["curve"][-1][2] / n["base"] - 1) * 100, 2) if n["curve"] else 0.0, "fall": round(fall * 100, 2), "finished": len(trades), "won": sum(t["pct"] > 0 for t in trades),
            "open": [{"market": MARKETS[q["id"]][0], **q["open"], "now": q["curve"][-1][2]} for q in qs if q["open"]], "trades": trades[:40]}
