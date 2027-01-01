"""Stock Bot: buys strong NSE stocks at a new one-year high. FAKE MONEY ONLY. It cannot place real orders.

The rules came from a public video (Karan Rohra, "Claude AI Trading Bot on Zerodha") and were frozen before we tested them on
every NSE company since 2005, including companies that later died. Results: static/stockbot.json.
Signal on a day's close, buy at the next open. Leave at -14% or +28%. At most 10 stocks, one tenth of the money in each.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from engine import prices, storage
from engine.autopilot import IST, completed

FILE = "stockbot.json"
CAPITAL, SLOTS, STOP, TARGET, COST = 1_000_000.0, 10, .14, .28, .0025
UNIVERSE, TOP, VOL_X, FAR, RSI_LO, RSI_HI = 500, 50, 1.5, 1.15, 60, 80
MIN_DAYS, DEAD_DAYS, DEAD_CUT = 120, 10, .30
MIN_STOCKS = 400          # fewer stocks than this means the download failed: wait
SHARED: dict = {}          # today's prices and study, so they are downloaded only once


def names() -> list[str]:
    return json.loads((Path(__file__).parent / "stock_names.json").read_text())


def fetch(now: datetime | None = None) -> dict[str, pd.DataFrame]:
    """open, high, low, close, turnover: one column for each stock, finished days only."""
    got, all_ = {}, [n + ".NS" for n in names()]
    for turn in range(2):                                   # groups of 100, then one more try for the missing ones
        miss = [n for n in all_ if n not in got]
        for i in range(0, len(miss), 100):
            got.update(prices.grab(miss[i:i + 100], tries=1, period="2y", auto_adjust=False))
            if not got:
                raise RuntimeError("No stock prices came back. Yahoo may be down. Try later.")
    if len(got) < MIN_STOCKS:
        raise RuntimeError(f"Only {len(got)} stocks came back. Yahoo may be busy. Try later.")
    out = {}
    for k in ("open", "high", "low", "close", "volume"):
        d = pd.DataFrame({n[:-3]: g[k] for n, g in got.items()}).sort_index()
        d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize()
        out[k] = completed(d, now)
    c = out["close"]
    ok = c.notna().sum(axis=1) >= .6 * c.notna().sum(axis=1).median()       # drop holidays and half-loaded days
    out = {k: d[ok] for k, d in out.items()}
    out["turnover"] = out["close"] * out.pop("volume")
    return out


def study(p: dict[str, pd.DataFrame]) -> dict:
    """The rules, for every day and stock at once. Uses only prices up to each day's close."""
    c, t = p["close"], p["turnover"]
    f = c.ffill()
    r = f.pct_change(fill_method=None)
    ready = c.notna() & (c.notna().cumsum() >= 253) & (c >= 20)
    rank = t.fillna(0).rolling(126).median().where(ready).rank(axis=1, ascending=False)
    uni = rank <= UNIVERSE
    m50, m200 = f.rolling(50).mean(), f.rolling(200).mean()
    vol = r.rolling(252, min_periods=200).std()
    z = lambda x: x.where(uni).pipe(lambda y: y.sub(y.mean(axis=1), axis=0).div(y.std(axis=1), axis=0))
    mom = z((f.shift(21) / f.shift(126) - 1) / vol) + z((f.shift(21) / f.shift(252) - 1) / vol)
    d = f.diff()
    up, dn = (x.ewm(alpha=1 / 14, adjust=False).mean() for x in (d.clip(lower=0), -d.clip(upper=0)))
    rsi = 100 - 100 / (1 + up / dn)
    market = (1 + r.where(rank.shift(1) <= UNIVERSE).clip(-.5, .5).mean(axis=1).fillna(0)).cumprod()
    good = market > market.rolling(200).mean()
    sig = (uni & (mom.rank(axis=1, ascending=False) <= TOP) & (c > m50) & (m50 > m200) & (c <= FAR * m50)
           & (c >= f.rolling(252, min_periods=200).max() * .99999) & (t >= VOL_X * t.rolling(50).mean()) & (rsi >= RSI_LO) & (rsi <= RSI_HI))
    return {"sig": sig.mul(good, axis=0).astype(bool), "mom": mom, "good": good, "market": market, "watch": sig, "uni": uni, "rank": rank}


def new_state(day: str, queue: list[str]) -> dict:
    return {"capital": CAPITAL, "start": day, "last": day, "cash": CAPITAL, "queue": queue, "open": {}, "trades": [], "curve": [], "peak": CAPITAL,
            "worst_fall_pct": 0.0, "note": ""}


def picks(s: dict, day, held=()) -> list[str]:
    row = s["sig"].loc[day]
    return [str(k) for k in s["mom"].loc[day][row[row].index].sort_values(ascending=False).index if k not in held]


def _sell(st: dict, k: str, price: float, day: str, why: str) -> None:
    q = st["open"].pop(k)
    st["cash"] += q["qty"] * price * (1 - COST)
    st["trades"].append({"stock": k, "bought": q["day"], "entry": round(q["entry"], 2), "sold": day, "exit": round(price, 2), "why": why,
                         "pct": round((price / q["entry"] * (1 - COST) / (1 + COST) - 1) * 100, 2)})


def _resplit(st: dict, p: dict) -> None:
    """After a split or bonus the old prices change. Move the stored entry price with them."""
    for k, q in st["open"].items():
        day = pd.Timestamp(q["day"])
        now = p["open"][k].get(day) if k in p["open"] else None
        if now and now == now and abs(now / q["entry"] - 1) > .02:
            x = q["entry"] / float(now)
            q["entry"], q["last"], q["qty"] = float(now), q["last"] / x, q["qty"] * x


def advance(st: dict, p: dict, s: dict | None = None) -> int:
    """Walk through each new finished day once: sell first, then buy yesterday's list at the open, then make tomorrow's list."""
    s = s or study(p)
    _resplit(st, p)
    o, h, l, c = (p[k] for k in ("open", "high", "low", "close"))
    done = 0
    for t in [t for t in c.index if str(t.date()) > st["last"]]:
        day = str(t.date())
        O, H, L, C = o.loc[t], h.loc[t], l.loc[t], c.loc[t]
        for k in list(st["open"]):
            q = st["open"][k]
            if k not in C or C[k] != C[k]:
                q["missing"] = q.get("missing", 0) + 1
                if q["missing"] > DEAD_DAYS:
                    _sell(st, k, q["last"] * (1 - DEAD_CUT), day, "Stopped trading: counted as 30% lower")
                continue
            q["missing"] = 0
            stop, goal = q["entry"] * (1 - STOP), q["entry"] * (1 + TARGET)
            if O[k] <= stop:
                _sell(st, k, float(O[k]), day, "Stop loss (opened below it)")
            elif L[k] <= stop:
                _sell(st, k, stop, day, "Stop loss")
            elif H[k] >= goal:
                _sell(st, k, float(max(O[k], goal)), day, "Target")
            else:
                q["last"] = float(C[k])
        before = st["curve"][-1][1] if st["curve"] else st["capital"]
        buy = [k for k in st["queue"] if k not in st["open"] and k in O and O[k] > 0]
        for k in buy[:SLOTS - len(st["open"])]:
            put = min(before / SLOTS, st["cash"] / (1 + COST))
            if put <= before * .02:
                break
            px = float(O[k])
            st["cash"] -= put * (1 + COST)
            st["open"][k] = {"day": day, "entry": px, "qty": put / px, "last": float(C[k]) if C[k] == C[k] else px}
            if L[k] <= px * (1 - STOP):
                _sell(st, k, px * (1 - STOP), day, "Stop loss")
        worth = st["cash"] + sum(q["qty"] * q["last"] for q in st["open"].values())
        st["peak"] = max(st["peak"], worth)
        st["worst_fall_pct"] = round(max(st["worst_fall_pct"], (1 - worth / st["peak"]) * 100), 2)
        st["curve"].append([day, round(worth, 2), round(float(s["market"].loc[t]), 6)])
        st["queue"], st["last"] = picks(s, t, st["open"]), day
        done += 1
    return done


def view(st: dict) -> dict:
    if not st.get("start"):
        return {"started": False}
    worth, n = (st["curve"][-1][1] if st["curve"] else st["capital"]), len(st["curve"])
    base = st.get("base")
    rows = [{"stock": k, "bought": q["day"], "entry": round(q["entry"], 2), "now": round(q["last"], 2), "stop": round(q["entry"] * (1 - STOP), 2),
             "target": round(q["entry"] * (1 + TARGET), 2), "pct": round((q["last"] / q["entry"] - 1) * 100, 2)} for k, q in st["open"].items()]
    room = SLOTS - len(st["open"])
    return {"started": True, "start": st["start"], "last": st["last"], "days": n, "need": MIN_DAYS, "money": round(worth, 2), "capital": st["capital"],
            "pct": round((worth / st["capital"] - 1) * 100, 2), "market_pct": round((st["curve"][-1][2] / base - 1) * 100, 2) if n and base else None,
            "fall": st["worst_fall_pct"], "open": rows, "trades": st["trades"][::-1][:60], "finished": len(st["trades"]), "won": sum(t["pct"] > 0 for t in st["trades"]),
            "queue": st["queue"][:max(room, 0)], "skipped": len(st["queue"][max(room, 0):]), "room": room, "good": st.get("good"), "note": st.get("note", ""), "stocks": st.get("stocks"),
            "curve": [x[1] for x in st["curve"]][-250:], "market": [round(st["capital"] * x[2] / base, 2) for x in st["curve"]][-250:] if base else []}


def run(get=fetch) -> tuple[dict, list[str]]:
    """Once a day. Returns the page data and the messages to send. Keeps the prices in SHARED for the monthly ideas."""
    p = get()
    s = study(p)
    SHARED.update(p=p, s=dict(s))
    day = p["close"].index[-1]
    st = storage.load(FILE, {})
    old_buys, old_sells = set(), 0
    if not st.get("start"):
        st = new_state(str(day.date()), picks(s, day))
        st["base"] = float(s["market"].iloc[-1])
    else:
        old_buys, old_sells = {(k, q["day"]) for k, q in st["open"].items()}, len(st["trades"])
        first = pd.Timestamp(st["last"])
        if first in s["market"].index and st["curve"]:                  # the market line is rebuilt from new downloads: join it where we left
            s["market"] = s["market"] * (st["curve"][-1][2] / s["market"].loc[first])
        elif first in s["market"].index:
            s["market"] = s["market"] * (st["base"] / s["market"].loc[first])
        advance(st, p, s)
    st["good"], st["stocks"] = bool(s["good"].iloc[-1]), int(p["close"].iloc[-1].notna().sum())
    late = np.busday_count(day.date(), datetime.now(IST).date())
    st["note"] = f"No new price for {late} weekdays. It is waiting." if late > 4 else ""
    storage.save(FILE, st)
    out = [f"FAKE-MONEY Stock Bot bought {k} at {q['entry']:.2f}. Stop {q['entry'] * (1 - STOP):.2f}, target {q['entry'] * (1 + TARGET):.2f}. Not advice."
           for k, q in st["open"].items() if (k, q["day"]) not in old_buys]
    out += [f"FAKE-MONEY Stock Bot sold {t['stock']} at {t['exit']}: {t['pct']:+.1f}% ({t['why']})." for t in st["trades"][old_sells:]]
    return view(st), out


def mix(bot: dict, race: dict) -> dict | None:
    """Half Stock Bot, half Nifty + gold + US (the race's first idea), both fake money, from the day the bot started. No yearly reset yet."""
    split = next((r for r in race.get("racers", []) if r["id"] == "split"), None)
    if not split or not bot.get("curve"):
        return None
    b, s = {x[0]: x[1] for x in bot["curve"]}, {x[0]: x[1] for x in split["curve"]}
    first = s.get(bot["start"])
    both = [d for d in b if d in s]
    if not first or not both:
        return None
    d = both[-1]
    return {"day": d, "days": len(both), "pct": round((.5 * b[d] / bot["capital"] + .5 * s[d] / first - 1) * 100, 2), "funds_pct": round((s[d] / first - 1) * 100, 2)}
