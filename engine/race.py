"""Fake-money race: several ideas start on the same day with the same money and the same rules.

Nothing here can place a real order.
  * decided on a day's CLOSE, traded at the NEXT day's CLOSE (no look-ahead), same cost for everybody
  * starts today and is never back-filled, so every result is genuinely forward
  * Yahoo sometimes shows prices 10x or 100x too small for a day or two: those are repaired when they are in the past,
    and the race WAITS when the newest price looks impossible or disagrees with official NSE data (engine/price_check.py)
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from engine import daily, price_check, prices, storage
from engine.autopilot import IST, completed

FILE = "race.json"
CAPITAL = 1_000_000.0
COST = 0.0015            # 0.15% of everything bought or sold
MAX_MOVE = 0.25          # a bigger one-day move in a fund is treated as a wrong price
MIN_DAYS = 120           # about 6 months; before this the race says "too early"
LOOKBACKS = (63, 126, 189, 252)   # the safer split averages four trend lengths instead of picking a "best" one
CASH_RATE = 0.055        # a fund counts as rising only if it beat this yearly rate; idle cash itself earns 0 here
FUNDS = {"NIFTY": "NIFTYBEES.NS", "GOLD": "GOLDBEES.NS", "US": "MON100.NS"}
RACERS = {
    "split": ("Nifty + gold + US split", "Money in three funds. Calmer funds get more. Changes once a month."),
    "safer": ("Safer split", "Same three funds, but moves a fund's money to cash while that fund is falling. Changes once a month. Cash earns nothing here. An experiment: smaller falls, usually less profit."),
    "momentum": ("Autopilot rule", "Owns Nifty only while Nifty is higher than 63 trading days ago."),
    "hold": ("Just hold Nifty", "Buys Nifty once and does nothing. The one to beat."),
}


def clean(p: pd.DataFrame) -> pd.DataFrame:
    """Drop prices under half or over double the local median, and days on which any price is missing."""
    med = p.rolling(11, center=True, min_periods=6).median()
    return p.mask((p < med * .5) | (p > med * 2)).dropna()


def fetch() -> pd.DataFrame:
    """Daily closes: the three funds (dividends and splits adjusted) and the Nifty index (IDX, only for the autopilot rule)."""
    got = prices.grab(list(FUNDS.values()), period="3y", auto_adjust=True)
    lost = [k for k, v in FUNDS.items() if v not in got]
    if lost:
        raise RuntimeError(f"No price came for: {', '.join(lost)}")
    p = pd.DataFrame({k: got[v]["close"] for k, v in FUNDS.items()})
    p.index = pd.DatetimeIndex(p.index).tz_localize(None).normalize()
    p["IDX"] = daily.index_daily("^NSEI")["close"].reindex(p.index)
    return clean(p)


def want(name: str, past: pd.DataFrame, w: dict, new_month: bool) -> dict | None:
    """Target weights decided from prices up to yesterday. None = leave the holdings alone."""
    if name == "hold":
        return None if w else {"NIFTY": 1.0}
    if name == "momentum":
        on = bool(past["IDX"].iloc[-1] > past["IDX"].iloc[-64])
        return None if on == bool(w) else ({"NIFTY": 1.0} if on else {})
    if w and not new_month:
        return None
    x = 1 / past[list(FUNDS)].pct_change().iloc[-60:].std()
    out = {k: float(v) for k, v in (x / x.sum()).items()}
    if name == "safer":
        looks = [n for n in LOOKBACKS if len(past) > n]
        for k in FUNDS:
            up = [past[k].iloc[-1] / past[k].iloc[-1 - n] > (1 + CASH_RATE / 248) ** n for n in looks]
            out[k] *= float(sum(up)) / len(up)
        out["CASH"] = max(0.0, 1 - sum(out.values()))
    return out


def _racer(k: str) -> dict:
    n, t = RACERS[k]
    return {"id": k, "name": n, "what": t, "equity": CAPITAL, "peak": CAPITAL, "worst_fall_pct": 0.0, "weights": {}, "curve": [], "trades": []}


def load() -> dict:
    st = storage.load(FILE, {"racers": []})
    if st["racers"] and not any(r["curve"] for r in st["racers"]):      # a new idea may join only before the first day is counted
        old = {r["id"]: r for r in st["racers"]}
        st["racers"] = [old.get(k) or _racer(k) for k in RACERS]
    return st


def new_state(p: pd.DataFrame) -> dict:
    if len(p) < 70:
        raise ValueError("Not enough price history to start the race.")
    d = str(p.index[-1].date())
    return {"capital": CAPITAL, "start": d, "last": d, "note": "", "racers": [_racer(k) for k in RACERS]}


def advance(st: dict, p: pd.DataFrame) -> int:
    """Move every racer through each new day. Safe to call again: a day is never counted twice."""
    done, st["note"] = 0, ""
    for t in [t for t in p.index if str(t.date()) > st["last"]]:
        past = p.loc[:pd.Timestamp(st["last"])]
        prev, now = past.iloc[-1], p.loc[t]
        move = {k: float(now[k] / prev[k] - 1) for k in FUNDS}
        odd = [k for k, m in move.items() if abs(m) > MAX_MOVE]
        if odd:
            st["note"] = f"Waiting: the {', '.join(odd)} price on {t.date()} looks wrong. Nothing was counted for that day."
            break
        move["CASH"] = 0.0
        new_month = (t.year, t.month) != (past.index[-1].year, past.index[-1].month)
        for r in st["racers"]:
            w = r["weights"]
            tgt = want(r["id"], past, w, new_month)
            day = sum(w[k] * move[k] for k in w)
            w = {k: v * (1 + move[k]) / (1 + day) for k, v in w.items()}
            if tgt is not None:
                traded = sum(abs(tgt.get(k, 0) - w.get(k, 0)) for k in FUNDS)
                day = (1 + day) * (1 - traded * COST) - 1
                r["trades"] = (r["trades"] + [{"date": str(t.date()), "to": {k: round(v * 100, 1) for k, v in tgt.items()},
                                               "traded_pct": round(traded * 100, 1)}])[-60:]
                w = tgt
            r["weights"] = w
            r["equity"] *= 1 + day
            r["peak"] = max(r["peak"], r["equity"])
            r["worst_fall_pct"] = round(max(r["worst_fall_pct"], (1 - r["equity"] / r["peak"]) * 100), 2)
            r["curve"].append([str(t.date()), round(r["equity"], 2)])
        st["last"] = str(t.date()); done += 1
    return done


def view(st: dict) -> dict:
    """What the page and the messages show."""
    if not st["racers"]:
        return st
    n = len(st["racers"][0]["curve"])
    rows = sorted(({**r, "return_pct": round((r["equity"] / st["capital"] - 1) * 100, 2)} for r in st["racers"]), key=lambda r: -r["equity"])
    verdict = ("Started. The first result appears after the next market day." if n == 0 else
               f"Too early to judge: {n} of at least {MIN_DAYS} market days." if n < MIN_DAYS else
               f"{n} market days done. Leader so far: {rows[0]['name']}. The past does not promise the future.")
    return {**st, "racers": rows, "days": n, "min_days": MIN_DAYS, "verdict": verdict}


def start(get=fetch, now: datetime | None = None) -> dict:
    """Start the race once. Pressing it again never wipes a running race."""
    st = load()
    if not st["racers"]:
        st = new_state(completed(get(), now)); storage.save(FILE, st)
    return view(st)


def run(get=fetch, now: datetime | None = None) -> dict:
    st = load()
    if st["racers"]:
        p = completed(get(), now)
        chk = price_check.check(p)
        wrong = [b["day"] for b in chk["bad"] if b["day"] > st["last"]]        # days already counted stay counted
        moved = advance(st, p[p.index < pd.Timestamp(wrong[0])] if wrong else p)
        late = int(np.busday_count(st["last"], (now or datetime.now(IST)).date()))
        if not moved and late > 3 and not st["note"]:
            st["note"] = f"No new price for {late} weekdays. The last day counted is {st['last']}."
        if wrong and not st["note"]:
            st["note"] = f"Waiting: {chk['text']} Nothing was counted from that day on."
        st["price_check"] = chk
        st["last_run"] = (now or datetime.now(IST)).isoformat(timespec="seconds")
        storage.save(FILE, st)
    return view(st)


def summary(v: dict) -> str:
    return "Fake-money race: " + ", ".join(f"{r['name']} {r['return_pct']:+.2f}%" for r in v["racers"]) + ". " + v["verdict"]
