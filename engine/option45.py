"""The 45-day Nifty strangle, on FAKE MONEY ONLY. Real option selling can lose far more than it earns in one bad week.

Rules (Zerodha "The Long & The Short" ep. 48): 45 days before the monthly expiry sell one call and one put, each about half a normal move away.
Buy them back at half the premium, at double the premium, or 21 days before expiry. Everything uses NSE's daily closing prices.
Test on real NSE prices 2011 to 2026: it passed on day 45 but FAILED when the selling day moved (research/option45_days.py). Kept only to learn.
"""
from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd

from engine import storage
from engine.autopilot import IST

FILE, LOT, MARGIN, AWAY, ENTER, LEAVE, NEED = "strangle45.json", 65, .15, .52, 45, 21, 12


def price(chain: pd.DataFrame, typ: str, strike: float, tol: float):
    c = chain[chain["type"] == typ]
    if c.empty:
        return None
    r = c.loc[(c["strike"] - strike).abs().idxmin()]
    return (float(r["strike"]), float(r["close"])) if abs(r["strike"] - strike) <= tol else None


def legs(chain: pd.DataFrame, spot: float, vix: float, days: int, away: float = AWAY):
    """(call strike, call price), (put strike, put price) or None. chain holds one expiry only."""
    move = np.exp(away * vix / 100 * (days / 365) ** .5)
    c, p = price(chain, "CE", round(spot * move / 100) * 100, 200), price(chain, "PE", round(spot / move / 100) * 100, 200)
    return (c, p) if c and p else None


def reason(now: float, sold: float, days_left: int) -> str:
    return "Half the premium earned" if now <= .5 * sold else "Stop: premium doubled" if now >= 2 * sold else "21 days left" if days_left <= LEAVE else ""


def cost(start: list[float], end: list[float]) -> float:
    """Points lost to spread and charges, both ways."""
    return sum(max(1, .01 * x) for x in start) + sum(max(1, .01 * x) for x in end) + .0015 * sum(start)


def monthly_expiries(chain: pd.DataFrame) -> list[date]:
    e = pd.Series(sorted(pd.DatetimeIndex(chain["expiry"]).unique()))
    last = e.groupby(e.dt.to_period("M")).max()
    return [x.date() for x in last]


def step(st: dict, day: date, chain: pd.DataFrame, spot: float, vix: float) -> list[str]:
    """One finished market day. st = {"start", "last", "open", "trades", "done"}"""
    out, q = [], st["open"]
    if str(day) <= st["last"]:
        return out
    if q:
        e = date.fromisoformat(q["expiry"])
        c = chain[pd.DatetimeIndex(chain["expiry"]).date == e]
        for k, typ in (("call", "CE"), ("put", "PE")):
            x = price(c, typ, q[k]["strike"], 0)
            if x:
                q[k]["now"] = x[1]
        now, left = q["call"]["now"] + q["put"]["now"], (e - day).days
        q["value"] = round(now, 2)
        why = reason(now, q["sold"], left)
        if why:
            slip = cost([q["call"]["price"], q["put"]["price"]], [q["call"]["now"], q["put"]["now"]])
            pts = q["sold"] - now - slip
            st["trades"].append({"sold_on": q["day"], "left_on": str(day), "expiry": q["expiry"], "call": q["call"]["strike"], "put": q["put"]["strike"], "sold": q["sold"],
                                 "bought": round(now, 2), "points": round(pts, 1), "rs": round(pts * LOT), "pct": round(pts / q["spot"] / MARGIN * 100, 1), "why": why})
            out.append(f"FAKE-MONEY 45-day strangle closed: {pts * LOT:+,.0f} rupees for one lot ({why}).")
            st["open"] = None
    else:
        for e in monthly_expiries(chain):
            left = (e - day).days
            if LEAVE + 10 < left <= ENTER and str(e) not in st["done"]:
                x = legs(chain[pd.DatetimeIndex(chain["expiry"]).date == e], spot, vix, left)
                if x:
                    (ks, cp), (ps, pp) = x
                    st["open"] = {"day": str(day), "expiry": str(e), "spot": round(spot, 2), "sold": round(cp + pp, 2), "value": round(cp + pp, 2),
                                  "call": {"strike": ks, "price": cp, "now": cp}, "put": {"strike": ps, "price": pp, "now": pp}}
                    st["done"] = (st["done"] + [str(e)])[-12:]
                    out.append(f"FAKE-MONEY 45-day strangle: sold NIFTY {e} {ks:.0f} call and {ps:.0f} put for {cp + pp:.0f} points. Never do this with real money without advice.")
                break
    st["last"] = str(day)
    return out


def view(st: dict, now: datetime | None = None) -> dict:
    if not st.get("start"):
        return {"started": False}
    t, q = st["trades"], st["open"]
    o = None
    if q:
        o = {**q, "rs": round((q["sold"] - q["value"]) * LOT), "stop": round(2 * q["sold"], 1), "goal": round(.5 * q["sold"], 1), "margin": round(q["spot"] * LOT * MARGIN)}
    return {"started": True, "start": st["start"], "last": st["last"], "open": o, "trades": t[::-1][:30], "finished": len(t), "need": NEED, "won": sum(x["rs"] > 0 for x in t), "rs": sum(x["rs"] for x in t), "lot": LOT}


def run(index: pd.Series, vix: pd.Series, get=None) -> tuple[dict, list[str]]:
    """index and vix: finished daily closes. Reads NSE's option file for each new day."""
    if get is None:
        from engine import nse_fo
        get = nse_fo.day
    st, out = storage.load(FILE, {}), []
    if "start" not in st:
        st = {"start": str(index.index[-1].date()), "last": str(index.index[-2].date()), "open": None, "trades": [], "done": []}
    for t in index.index[index.index > pd.Timestamp(st["last"])]:
        v = vix[:t]
        c = get(t.date())
        if c is None or not len(c) or not len(v):       # NSE's file is not there yet: try again tomorrow
            break
        out += step(st, t.date(), c, float(index[t]), float(v.iloc[-1]))
    storage.save(FILE, st)
    return view(st), out
