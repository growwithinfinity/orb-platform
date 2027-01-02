"""Two slow ideas from the YouTube study, on FAKE MONEY ONLY. Nothing here can place a real order.

1. Turn of the month: hold Nifty (NIFTYBEES) from the close of the 5th last trading day to the close of the 3rd trading day.
   Source: published studies since 1987 and Zerodha's "The Long & The Short" ep. 15. Our test: Nifty 1996 to 2026.
2. Top 10: on the last trading day of each month pick the 10 strongest of the 250 most traded stocks in an up-trend, buy at the next open.
   All cash when the average stock is under its 100-day average. Source: Quantinuous. Our test: all NSE companies 2006 to 2026.
3. Small 20: the same rule on smaller companies, places 251 to 500 by traded value, the 20 strongest, with double the cost (0.5% a side).
   Source: large, mid and small cap momentum videos (Quantinuous) and Alpha Architect. Added 2 January 2027.
Results: static/monthly.json
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from engine import prices, storage
from engine.autopilot import IST, completed

FILE, CAPITAL = "monthly.json", 1_000_000.0
# NSE circular NSE/CMTR/78111 (22 December 2026): weekdays with no normal trading
HOLIDAYS = {date.fromisoformat(x) for x in ("2026-12-25", "2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14", "2027-04-15", "2027-04-19",
                                            "2027-05-17", "2027-06-16", "2027-10-29")}
LAST_KNOWN = date(2027, 12, 31)
BEFORE, AFTER, FUND_COST = 5, 3, .001          # 0.1% on each side of the Nifty fund
PLACES, TOP_TRADED, COST, NEED = 10, 250, .0025, 120
DEAD_DAYS, DEAD_CUT = 10, .30
# places, from rank, to rank, cost a side, name
RULES = {"top": (PLACES, 0, TOP_TRADED, COST, "Top 10"), "small": (20, 250, 500, .005, "Small 20")}


def is_open(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def month_days(y: int, m: int) -> list[date]:
    d = date(y, m, 1)
    out = []
    while d.month == m:
        if is_open(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def is_month_end(d: date) -> bool:
    return d >= month_days(d.year, d.month)[-1]


def dates(today: date) -> dict:
    """The next buy day and sell day, known in advance from the NSE holiday list."""
    y, m = today.year, today.month
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    here, nxt = month_days(y, m), month_days(ny, nm)
    buy, sell = here[-BEFORE], here[AFTER - 1]
    if today < sell:
        py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
        r = {"in": True, "buy": month_days(py, pm)[-BEFORE], "sell": sell, "next_buy": buy}
    elif today < buy:
        r = {"in": False, "buy": buy, "sell": nxt[AFTER - 1], "next_buy": buy}
    else:
        ay, am = (ny + 1, 1) if nm == 12 else (ny, nm + 1)
        r = {"in": True, "buy": buy, "sell": nxt[AFTER - 1], "next_buy": nxt[-BEFORE]}
    sure = max(r["sell"], r["next_buy"]) <= LAST_KNOWN
    return {**{k: (str(v) if isinstance(v, date) else v) for k, v in r.items()}, "action": "buy" if today == buy else "sell" if today == sell else "", "sure": sure}


def hold_after_close(d: date) -> bool:
    """Should the fund be held after this day's close?"""
    days = month_days(d.year, d.month)
    return d >= days[-BEFORE] or d < days[AFTER - 1]


# ---------------- turn of the month ----------------
def new_turn(day: str) -> dict:
    return {"start": day, "last": day, "cash": CAPITAL, "units": 0.0, "curve": [], "trades": [], "open": None}


def turn_step(st: dict, close: pd.Series) -> None:
    close = close.dropna()
    first = close.get(pd.Timestamp(st["start"]))
    if st["open"]:                                              # a fund split changes old prices: move our entry with them
        old = close.get(pd.Timestamp(st["open"]["day"]))
        if old and abs(old / st["open"]["price"] - 1) > .02:
            x = st["open"]["price"] / float(old)
            st["units"], st["open"]["price"] = st["units"] * x, float(old)
    for t, px in close[close.index > pd.Timestamp(st["last"])].items():
        d, px = t.date(), float(px)
        want = hold_after_close(d)
        if want and not st["open"] and d >= month_days(d.year, d.month)[-BEFORE]:      # never jump in late, in the new month
            st["units"], st["cash"] = st["cash"] * (1 - FUND_COST) / px, 0.0
            st["open"] = {"day": str(d), "price": px}
        elif not want and st["open"]:
            st["cash"], st["units"] = st["units"] * px * (1 - FUND_COST), 0.0
            e = st["open"]
            st["trades"].append({"bought": e["day"], "entry": round(e["price"], 2), "sold": str(d), "exit": round(px, 2),
                                 "pct": round((px / e["price"] * (1 - FUND_COST) ** 2 - 1) * 100, 2)})
            st["open"] = None
        worth = st["cash"] + st["units"] * px
        st["curve"].append([str(d), round(worth, 2), round(px / float(first) * CAPITAL, 2) if first else None])
        st["last"] = str(d)


# ---------------- top 10 ----------------
def choose(c: pd.DataFrame, s: dict, rule: str = "top") -> dict:
    """What the rules want to hold on each day. Uses prices up to that day's close only."""
    _, lo, hi, _, _ = RULES[rule]
    f = c.ffill()
    a, b, d = (f.ewm(span=n, adjust=False).mean() for n in (50, 100, 200))
    m = s["mom"].where((s["rank"] > lo) & (s["rank"] <= hi) & (a > b) & (b > d) & c.notna())
    k = s["market"]
    return {"rule": rule, "score": m, "good": k > k.ewm(span=100, adjust=False).mean()}


def target(w: dict, day) -> list[str]:
    return [str(x) for x in w["score"].loc[day].dropna().nlargest(RULES[w["rule"]][0]).index] if bool(w["good"].loc[day]) else []


def new_top(day: str, want: list[str]) -> dict:
    return {"start": day, "last": day, "cash": CAPITAL, "open": {}, "want": want, "curve": [], "trades": []}


def top_step(st: dict, p: dict, s: dict, w: dict) -> None:
    places, _, _, cost, name = RULES[w["rule"]]
    o, c = p["open"], p["close"]
    for k, q in st["open"].items():                             # splits and bonus shares
        old = o[k].get(pd.Timestamp(q["day"])) if k in o else None
        if old and old == old and abs(old / q["entry"] - 1) > .02:
            x = q["entry"] / float(old)
            q["entry"], q["last"], q["qty"] = float(old), q["last"] / x, q["qty"] * x

    def sell(k, px, day, why):
        q = st["open"].pop(k)
        st["cash"] += q["qty"] * px * (1 - cost)
        st["trades"].append({"stock": k, "bought": q["day"], "entry": round(q["entry"], 2), "sold": day, "exit": round(px, 2), "why": why,
                             "pct": round((px / q["entry"] * (1 - cost) / (1 + cost) - 1) * 100, 2)})

    for t in [t for t in c.index if str(t.date()) > st["last"]]:
        day, O, C = str(t.date()), o.loc[t], c.loc[t]
        if st["want"] is not None:
            for k in [k for k in st["open"] if k not in st["want"]]:
                if k in O and O[k] > 0:
                    sell(k, float(O[k]), day, f"Not in the {name} now")
            worth = st["cash"] + sum(q["qty"] * q["last"] for q in st["open"].values())
            for k in st["want"]:
                if k in st["open"] or len(st["open"]) >= places or k not in O or not O[k] > 0:
                    continue
                put = min(worth / places, st["cash"] / (1 + cost))
                if put <= worth * .02:
                    break
                px = float(O[k])
                st["cash"] -= put * (1 + cost)
                st["open"][k] = {"day": day, "entry": px, "qty": put / px, "last": px}
            st["want"] = None
        for k in list(st["open"]):
            q = st["open"][k]
            if k in C and C[k] == C[k]:
                q["last"], q["missing"] = float(C[k]), 0
            else:
                q["missing"] = q.get("missing", 0) + 1
                if q["missing"] > DEAD_DAYS:
                    sell(k, q["last"] * (1 - DEAD_CUT), day, "Stopped trading: counted as 30% lower")
        worth = st["cash"] + sum(q["qty"] * q["last"] for q in st["open"].values())
        st["curve"].append([day, round(worth, 2), float(s["market"].loc[t])])
        if is_month_end(t.date()):
            st["want"] = target(w, t)
        st["last"] = day


# ---------------- once a day, and the page ----------------
def _sum(st: dict, market: float | None) -> dict:
    money = [x[1] for x in st["curve"]] or [CAPITAL]
    peak = np.maximum.accumulate([CAPITAL] + money)
    return {"start": st["start"], "last": st["last"], "days": len(st["curve"]), "money": round(money[-1], 2), "pct": round((money[-1] / CAPITAL - 1) * 100, 2),
            "market_pct": market, "fall": round(float(max(1 - np.array([CAPITAL] + money) / peak)) * 100, 2), "finished": len(st["trades"]),
            "won": sum(t["pct"] > 0 for t in st["trades"]), "trades": st["trades"][::-1][:40]}


def view(st: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(IST)
    out = {"dates": dates(now.date()), "need": NEED, "turn": None, "top": None, "small": None}
    t = st.get("turn")
    if t:
        last = t["curve"][-1][2] if t["curve"] else None
        out["turn"] = {**_sum(t, round((last / CAPITAL - 1) * 100, 2) if last else None), "holding": bool(t["open"])}
    for key in RULES:
        k = st.get(key)
        if not k:
            continue
        mk = round((k["curve"][-1][2] / k["base"] - 1) * 100, 2) if k["curve"] and k.get("base") else None
        out[key] = {**_sum(k, mk), "good": k.get("good"), "want": k["want"], "list": k.get("list", []),
                      "open": [{"stock": n, "bought": q["day"], "entry": round(q["entry"], 2), "now": round(q["last"], 2), "pct": round((q["last"] / q["entry"] - 1) * 100, 2)}
                               for n, q in k["open"].items()]}
    return out


def _month(st: dict, key: str, p: dict, s: dict) -> list[str]:
    places, *_, name = RULES[key]
    w, day, out = choose(p["close"], s, key), p["close"].index[-1], []
    if key not in st:
        st[key] = {**new_top(str(day.date()), target(w, day)), "base": float(s["market"].iloc[-1])}
    else:
        k = st[key]; first = pd.Timestamp(k["last"]); known = k["curve"][-1][2] if k["curve"] else k["base"]
        if first in s["market"].index:                          # join the market line where we left it
            s = {**s, "market": s["market"] * (known / s["market"].loc[first])}
        done = len(k["trades"]); held = set(k["open"])
        top_step(k, p, s, w)
        new = [n for n in k["open"] if n not in held]
        if new or len(k["trades"]) > done:
            out.append(f"FAKE-MONEY {name}: bought {', '.join(new) or 'nothing'}; sold {', '.join(t['stock'] for t in k['trades'][done:]) or 'nothing'}. Not advice.")
    st[key]["good"], st[key]["list"] = bool(w["good"].loc[day]), [str(x) for x in w["score"].loc[day].dropna().nlargest(places).index]
    return out


def run(p: dict, s: dict, fund=None, now: datetime | None = None) -> tuple[dict, list[str]]:
    """p and s are the prices and study the Stock Bot already made today, so nothing is downloaded twice."""
    now = now or datetime.now(IST)
    st = storage.load(FILE, {})
    out = []
    if fund is None:
        fund = prices.grab(["NIFTYBEES.NS"], period="1y", auto_adjust=False)["NIFTYBEES.NS"]
    fund = fund.copy(); fund.index = pd.DatetimeIndex(fund.index).tz_localize(None).normalize()
    close = completed(fund, now)["close"]
    if "turn" not in st:
        st["turn"] = new_turn(str(close.index[-1].date()))
    done = len(st["turn"]["trades"]); held = bool(st["turn"]["open"])
    turn_step(st["turn"], close)
    if st["turn"]["open"] and not held:
        out.append(f"FAKE-MONEY turn of the month: bought Nifty at {st['turn']['open']['price']:.2f}. Sells on {dates(now.date())['sell']}. Not advice.")
    out += [f"FAKE-MONEY turn of the month: sold Nifty, {t['pct']:+.2f}%." for t in st["turn"]["trades"][done:]]
    for key in RULES:
        out += _month(st, key, p, s)
    tomorrow = now.date() + timedelta(days=1)
    while not is_open(tomorrow):
        tomorrow += timedelta(days=1)
    act = dates(tomorrow)["action"]
    if act and st.get("told") != f"{tomorrow}{act}":
        out.append(f"Turn of the month: the next market day ({tomorrow}) is the {act} day, near 3:20 pm. Fake money only for now.")
        st["told"] = f"{tomorrow}{act}"
    storage.save(FILE, st)
    return view(st, now), out


def mix3(bot: dict, race: dict, month: dict) -> dict | None:
    """One third each: Stock Bot, Nifty + gold + US, turn of the month. All fake money, from the day all three were running."""
    split = next((r for r in race.get("racers", []) if r["id"] == "split"), None)
    turn = month.get("turn")
    if not split or not turn or not turn["curve"] or not bot.get("curve"):
        return None
    first = turn["start"]
    lines = [{bot["start"]: bot["capital"], **{x[0]: x[1] for x in bot["curve"]}}, {x[0]: x[1] for x in split["curve"]}, {first: CAPITAL, **{x[0]: x[1] for x in turn["curve"]}}]
    days = sorted(d for d in lines[2] if d > first and all(d in x for x in lines))
    if not days or any(first not in x for x in lines):
        return None
    return {"day": days[-1], "days": len(days), "pct": round((sum(x[days[-1]] / x[first] for x in lines) / 3 - 1) * 100, 2)}
