"""World light: is today a day to trade smaller? It never says up or down.

Tested on Nifty 2009 to 2026 with India VIX and the dollar only. After a jump of 2 times normal the next day's Nifty range was
1.26 times normal (220 days); after 3 times normal it was 1.45 times normal (73 days). Both halves agreed.
US fear gauge (tested 2 January 2027, 2008 to 2026): on nights when US 1-month fear (VIX) closed above 3-month fear (VIX3M), the next Nifty day
moved 1.63 times its usual range (437 days), against 1.07 on calm days. Both halves agreed (1.41 and 1.94). It gives AMBER.
Oil and gold are shown for information. They do not change the colour, because we could not test them.
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from engine import prices
from engine.autopilot import IST, completed

WATCH = {"vix": ("India VIX", "^INDIAVIX", True), "usd": ("Dollar in rupees", "INR=X", True), "oil": ("Oil (Brent)", "BZ=F", False), "gold": ("Gold", "GC=F", False)}
AMBER, RED, DAYS = 2.0, 3.0, 60


def shock(close: pd.Series) -> dict | None:
    """Last daily move compared with the normal size of the 60 daily moves before it."""
    r = close.dropna().pct_change().dropna()
    if len(r) < DAYS + 1:
        return None
    usual = float(r.iloc[-DAYS - 1:-1].std())
    return {"last": round(float(close.dropna().iloc[-1]), 2), "pct": round(float(r.iloc[-1]) * 100, 2), "times": round(float(r.iloc[-1]) / usual, 1) if usual > 0 else 0.0,
            "day": str(r.index[-1])[:10]}


def fear(got: dict, now: datetime) -> dict | None:
    """Is US 1-month fear above 3-month fear at the last close?"""
    if "^VIX" not in got or "^VIX3M" not in got:
        return None
    a, b = (completed(got[k], now)["close"].dropna() for k in ("^VIX", "^VIX3M"))
    both = a.index.intersection(b.index)
    if not len(both) or (now.date() - both[-1].date()).days > 6:
        return None
    x, y = float(a[both[-1]]), float(b[both[-1]])
    return {"one": round(x, 2), "three": round(y, 2), "panic": x > y, "day": str(both[-1])[:10]}


def light(rows: list[dict], events: list[dict], today: date, us: dict | None = None) -> dict:
    seen = [r for r in rows if r["counts"] and r.get("times") is not None]
    top = max(seen, key=lambda r: r["times"], default=None)
    now = [e for e in events if e["at"][:10] == today.isoformat()]
    if top is None:
        return {"colour": "GREY", "say": "No India VIX or dollar price came. Do not trust the light today."}
    if top["times"] >= RED:
        return {"colour": "RED", "say": f"{top['name']} jumped {top['times']} times its normal move. After days like this, Nifty moved about 45% more than normal. Best: no new trade. If you trade, use half size or less."}
    panic = bool(us and us["panic"])
    if top["times"] >= AMBER or now or panic:
        why = (f"{top['name']} jumped {top['times']} times its normal move." if top["times"] >= AMBER else f"Big news today: {now[0]['name']}." if now
               else "US traders fear the next month more than the next three months. After such nights Nifty moved about 50% more than on calm days.")
        return {"colour": "AMBER", "say": why + " Use half size. Moves can be bigger than normal."}
    miss = [r["name"] for r in rows if r["counts"] and r.get("times") is None]
    if miss:
        return {"colour": "GREY", "say": f"No price came for {', '.join(miss)}. Do not trust the light today."}
    return {"colour": "GREEN", "say": "No shock seen. This does not mean a trade will win."}


def view(events: list[dict], get=None, now: datetime | None = None) -> dict:
    now = now or datetime.now(IST)
    got = (get or (lambda n: prices.grab(n, period="6mo", auto_adjust=False)))([v[1] for v in WATCH.values()] + ["^VIX", "^VIX3M"])
    rows = []
    for k, (name, sym, counts) in WATCH.items():
        s = shock(completed(got[sym], now)["close"]) if sym in got else None
        rows.append({"id": k, "name": name, "counts": counts, **(s or {"times": None})})
    us = fear(got, now)
    return {**light(rows, events, now.date(), us), "rows": rows, "fear": us}
