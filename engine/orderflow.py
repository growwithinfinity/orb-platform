"""Order flow: footprint, delta levels, possible icebergs, empty book, slippage and GEX. Information only, no orders.

Old candles have no order data, so none of this can be back-tested today. Missing data is never filled with guesses:
a footprint needs a file with every trade, and GEX is saved every 5 minutes from now on so it can be tested later.
"""
from __future__ import annotations

import io
import math
from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import storage, upstox

IST = ZoneInfo("Asia/Kolkata")
INDEX = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank"}


# ---------------- footprint and delta ----------------
def who(trades: list[dict]) -> list[str]:
    """BUY or SELL for each trade: at the ask = buyer was in a hurry, at the bid = seller was. Else compare with the last trade."""
    out, last, side = [], None, None
    for t in trades:
        p, bid, ask = t["price"], t.get("bid"), t.get("ask")
        if ask and p >= ask: side = "BUY"
        elif bid and p <= bid: side = "SELL"
        elif last is not None and p > last: side = "BUY"
        elif last is not None and p < last: side = "SELL"
        out.append(side); last = p                      # None until the first trade that shows a side
    return out


def footprint(trades: list[dict], zone: float = 0) -> dict:
    """Bought, sold and delta at each price (or price zone of the given size)."""
    lv, skipped = {}, 0
    for t, s in zip(trades, who(trades)):
        if s is None:
            skipped += t["qty"]; continue
        p = math.floor(t["price"] / zone) * zone if zone else t["price"]
        r = lv.setdefault(round(p, 4), [0, 0]); r[s == "SELL"] += t["qty"]
    rows = [{"price": p, "buy": b, "sell": s, "delta": b - s} for p, (b, s) in sorted(lv.items(), reverse=True)]
    return {"rows": rows, "buy": sum(r["buy"] for r in rows), "sell": sum(r["sell"] for r in rows),
            "delta": sum(r["delta"] for r in rows), "unknown": skipped}


def delta_levels(fp: dict) -> dict:
    """The price where sellers pushed hardest, and where buyers did."""
    r = fp["rows"]
    s, b = min(r, key=lambda x: x["delta"], default=None), max(r, key=lambda x: x["delta"], default=None)
    return {"seller_level": s["price"] if s and s["delta"] < 0 else None, "buyer_level": b["price"] if b and b["delta"] > 0 else None}


def hints(fp: dict, trades: list[dict]) -> list[str]:
    """Reels 2 and 5: who was in a hurry, and did price follow? Never a signal."""
    r, out = fp["rows"], []
    if len(r) < 4 or not fp["buy"] + fp["sell"]:
        return out
    first, last = trades[0]["price"], trades[-1]["price"]
    k = max(1, len(r) // 4)
    if last > first and fp["delta"] < 0:
        out.append("Price went up, but sellers were in more of a hurry inside. Be careful with this rise.")
    if last < first and fp["delta"] > 0:
        out.append("Price went down, but buyers were in more of a hurry inside. Be careful with this fall.")
    if sum(x["sell"] for x in r[-k:]) >= .5 * fp["sell"] > 0 and last > r[-k]["price"]:
        out.append("Possible absorption at the bottom: many sellers hit there, but price came back up. A big buyer may be waiting. Do not sell in a hurry.")
    if sum(x["buy"] for x in r[:k]) >= .5 * fp["buy"] > 0 and last < r[k - 1]["price"]:
        out.append("Possible absorption at the top: many buyers hit there, but price came back down. A big seller may be waiting. Do not buy in a hurry.")
    return out


def level_result(level: float, zone: float, closes: list[float], n: int = 3) -> str:
    """What price did after coming back to a SELLER level."""
    top, run = level + zone, 0
    for c in closes:
        run = run + 1 if c > top else 0
        if run >= n:
            return "FAILED: price stays above, sellers are weak"
        if c < level - zone:
            return "DEFENDED: sellers pushed price down again"
    return "WAIT"


def iceberg(visible: float, traded: float, refills: int, moved_past: bool, ratio: float = 20, min_refills: int = 5) -> dict:
    r = traded / visible if visible > 0 else 0.0
    return {"ratio": round(r, 1), "mark": "WALL BROKEN" if moved_past else "POSSIBLE ICEBERG" if r >= ratio and refills >= min_refills else ""}


def load_trades(raw: bytes) -> list[dict]:
    if len(raw) > 30_000_000:
        raise ValueError("The file is too big. Use one day or less.")
    d = pd.read_csv(io.BytesIO(raw)); d.columns = [str(c).strip().lower() for c in d.columns]
    d = d.rename(columns={"quantity": "qty", "volume": "qty", "ltp": "price", "ltq": "qty"})
    if not {"price", "qty"} <= set(d.columns):
        raise ValueError("The file needs the columns price and qty. time, bid and ask are helpful too.")
    for c in ("price", "qty", "bid", "ask"):
        if c in d:
            d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["price", "qty"]); d = d[(d["price"] > 0) & (d["qty"] > 0)]
    if d.empty:
        raise ValueError("No trades were found in the file.")
    keep = [c for c in ("price", "qty", "bid", "ask") if c in d]
    return [{k: (None if v != v else v) for k, v in r.items()} for r in d[keep].to_dict("records")]


# ---------------- order book ----------------
def fill(levels: list, qty: float) -> dict:
    """Fill a market order level by level. levels = [(price, waiting qty), ...], best price first."""
    left, cost, last = qty, 0.0, None
    for p, q in levels:
        if left <= 0 or not (p > 0 and q > 0):
            continue
        take = min(left, q); cost += take * p; left -= take; last = p
    done = qty - left
    return {"filled": done, "missing": left, "average": round(cost / done, 4) if done else None, "worst": last}


def empty_book(bid: float, ask: float, depth: float, normal_spread: float | None, normal_depth: float | None, wide=3.0, thin=0.5) -> list[str]:
    why = []
    if not (bid > 0 and ask > 0):
        return ["there is no buyer or no seller waiting"]
    if normal_spread and ask - bid > wide * normal_spread:
        why.append(f"the gap between buyer and seller is {(ask - bid) / normal_spread:.0f} times normal")
    if normal_depth and depth < thin * normal_depth:
        why.append(f"only {100 * depth / normal_depth:.0f}% of the normal orders are waiting")
    return why


def book(q: dict, qty: float = 0, normal: dict | None = None) -> dict:
    d = q.get("depth") or {}
    side = lambda k: [(float(x.get("price") or 0), float(x.get("quantity") or 0)) for x in d.get(k) or []]
    buy, sell = side("buy"), side("sell")
    bid, ask = (buy[0][0] if buy else 0), (sell[0][0] if sell else 0)
    depth = sum(x[1] for x in buy + sell); n = normal or {}
    out = {"price": q.get("last_price"), "bid": bid, "ask": ask, "spread": round(ask - bid, 2) if bid and ask else None, "depth": depth,
           "buyers": buy, "sellers": sell, "warn": empty_book(bid, ask, depth, n.get("spread"), n.get("depth")), "compared": bool(n.get("spread"))}
    if qty > 0 and bid and ask:
        f = fill(sell, qty)
        out["buy_now"] = {**f, "extra": round((f["average"] - ask) * f["filled"], 2) if f["average"] else None}
    return out


# ---------------- GEX ----------------
def gamma(spot, strike, iv, years) -> float:
    if min(spot, strike, iv, years) <= 0:
        return 0.0
    s = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + iv * iv / 2 * years) / s
    return math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi) / (spot * s)


def years_left(expiry: str, now: datetime) -> float:
    end = datetime.combine(datetime.fromisoformat(expiry).date(), time(15, 30), IST)
    return max((end - now).total_seconds(), 3600) / (365 * 86400)


def gex(chain: list[dict], now: datetime, near_pct: float = 0.2) -> dict:
    """chain rows as Upstox sends them. OI is already in units. Calls count plus, puts count minus (the usual guess)."""
    rows, spot = [], 0.0
    for r in chain:
        spot = float(r.get("underlying_spot_price") or spot); net = 0.0
        for k, sign in (("call_options", 1), ("put_options", -1)):
            o = r.get(k) or {}
            iv, oi = float((o.get("option_greeks") or {}).get("iv") or 0), float((o.get("market_data") or {}).get("oi") or 0)
            iv = iv / 100 if iv > 3 else iv                # Upstox sends 12.5 for 12.5%
            net += sign * gamma(spot, float(r["strike_price"]), iv, years_left(r["expiry"], now)) * oi * spot * spot * 0.01
        rows.append((float(r["strike_price"]), net))
    if not spot or not any(x[1] for x in rows):
        raise ValueError("The option chain has no usable data right now.")
    rows = sorted(x for x in rows if abs(x[0] / spot - 1) < .05)
    total = sum(x[1] for x in rows)
    plus, minus = max(rows, key=lambda x: x[1]), min(rows, key=lambda x: x[1])
    plus, minus = plus if plus[1] > 0 else None, minus if minus[1] < 0 else None
    close = lambda x: bool(x) and abs(x[0] / spot - 1) * 100 <= near_pct
    warn = []
    if close(plus): warn.append(f"Price is near the big plus level {plus[0]:,.0f}. It may slow down here, so do not chase a breakout.")
    if close(minus): warn.append(f"Price is near the big minus level {minus[0]:,.0f}. It may break fast here, so do not bet on a turn.")
    return {"spot": round(spot, 2), "net_cr": round(total / 1e7, 1), "plus": plus and plus[0], "minus": minus and minus[0], "warn": warn,
            "say": "Plus: big players may slow the moves, so a range is more likely." if total > 0 else "Minus: big players may push moves further, so fast moves are more likely.",
            "rows": [[k, round(v / 1e7, 2)] for k, v in rows]}


# ---------------- live ----------------
def chain(market: str) -> tuple[str, list[dict]]:
    key = INDEX.get(market)
    if not key:
        raise ValueError("Choose Nifty or Bank Nifty.")
    today = datetime.now(IST).date().isoformat()
    exp = sorted({c["expiry"][:10] for c in upstox._get("/v2/option/contract", instrument_key=key) if c["expiry"][:10] >= today})
    if not exp:
        raise ValueError("Upstox sent no expiry dates.")
    return exp[0], upstox._get("/v2/option/chain", instrument_key=key, expiry_date=exp[0])


def atm(rows: list[dict], side: str = "call_options") -> str:
    r = min(rows, key=lambda x: abs(x["strike_price"] - x["underlying_spot_price"]))
    return r[side]["instrument_key"]


def day_file(now: datetime) -> str:
    return f"flow_{now.date().isoformat()}.json"           # one small file a day


def normal_book(market: str, now: datetime) -> dict:
    """Middle value of the last 30 minutes of saved rows. Needs at least 4 rows."""
    rows = [r for r in storage.load(day_file(now), []) if r["m"] == market and 0 <= (now - datetime.fromisoformat(r["ts"])).total_seconds() <= 2100 and r.get("spread")]
    return {} if len(rows) < 4 else {k: float(np.median([r[k] for r in rows])) for k in ("spread", "depth")}


def live(market: str = "NIFTY", qty: float = 0, now: datetime | None = None, save: bool = True) -> dict:
    now = now or datetime.now(IST)
    expiry, rows = chain(market)
    g = gex(rows, now); b = book(upstox.quote_depth(atm(rows)), qty, normal_book(market, now))
    if save and now.weekday() < 5 and time(9, 15) <= now.time() < time(15, 30):
        log = storage.load(day_file(now), [])
        mine = [r for r in log if r["m"] == market]
        if not mine or (now - datetime.fromisoformat(mine[-1]["ts"])).total_seconds() >= 240:
            log.append({"ts": now.isoformat(timespec="seconds"), "m": market, "spot": g["spot"], "net": g["net_cr"], "plus": g["plus"], "minus": g["minus"],
                        "spread": b["spread"], "depth": b["depth"]})
            storage.save(day_file(now), log)
    return {"market": market, "expiry": expiry, "at": now.isoformat(timespec="seconds"), "gex": g, "book": b,
            "saved": sum(r["m"] == market for r in storage.load(day_file(now), [])),
            "days": len(list(storage.path("").glob("flow_*.json")))}
