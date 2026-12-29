"""Fake-money test of one idea: the 20-day breakout, BUY only, on Nifty and Bank Nifty. It cannot place real orders.

The idea and its numbers were frozen on START. Only signals from START onward count, so every trade is new to us.
Nothing is stored except which messages were sent: any copy of the software gets the same trades from the same prices.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from engine import daily, setup_lab, setups, storage
from engine.autopilot import IST, completed

START = "2026-12-29"
MARKETS = {"NIFTY": ("Nifty", "^NSEI"), "BANKNIFTY": ("Bank Nifty", "^NSEBANK")}
CAPITAL, RISK_PCT = 1_000_000.0, 1.0       # each trade risks 1% of the starting fake money
MIN_TRADES = 30
FILE = "follow.json"


def trades(d: pd.DataFrame, start: str = START) -> list[dict]:
    """Signal on a close, buy at the next open. Leave at the stop, or at the open after a close below the last 10 days' low."""
    b = setups.Bars.of(d, False)
    sig = [s for s in setups.d_breakout(b) if str(b.ts[s[0]].date()) >= start]
    done, out, n = setup_lab.simulate(b, sig, setups.x_low10(b)), [], len(b)
    for t in done:
        # a trade that only ended because the prices ended is still open
        live = t["why"] == "time" and t["x"] == n - 1 and t["x"] - t["e"] < setup_lab.MAX_HOLD
        entry = float(b.o[t["e"]])
        out.append({"signal": str(b.ts[t["i"]].date()), "bought": str(b.ts[t["e"]].date()), "entry": round(entry, 2),
                    "stop": round(entry - float(t["risk"]), 2), "sold": None if live else str(b.ts[t["x"]].date()),
                    "exit": round(entry + float(t["gross"] * t["risk"]), 2), "r": round(float(t["r"]), 3), "open": bool(live)})
    return out


def waiting(d: pd.DataFrame, start: str = START) -> bool:
    """True when the newest candle gave a signal, so the fake buy is at the next open."""
    b = setups.Bars.of(d, False)
    return bool(any(s[0] == len(b) - 1 for s in setups.d_breakout(b)) and str(b.ts[-1].date()) >= start and not any(t["open"] for t in trades(d, start)))


def view(get=daily.index_daily, now: datetime | None = None, start: str = START) -> dict:
    rows, markets = [], []
    for key, (name, sym) in MARKETS.items():
        d = completed(get(sym), now)
        mine = [{"market": name, **t} for t in trades(d, start)]
        rows += mine
        level = float(d["high"].iloc[-20:].max())
        last = float(d["close"].iloc[-1])
        state = "Fake trade is open" if any(t["open"] for t in mine) else "Buy signal: fake buy at the next open" if waiting(d, start) else "No trade. Waiting"
        markets.append({"name": name, "day": str(d.index[-1].date()), "price": round(last, 2), "level": round(level, 2), "state": state})
    rows.sort(key=lambda t: t["bought"])
    closed = [t for t in rows if not t["open"]]
    rs = sum(t["r"] for t in rows) * CAPITAL * RISK_PCT / 100
    n = len(closed)
    avg = sum(t["r"] for t in closed) / n if n else None
    say = (f"Too early to judge: {n} of at least {MIN_TRADES} finished trades. The old prices had about 9 trades a year, so this takes about 3 years." if n < MIN_TRADES
           else f"{n} trades done. Average {avg:+.2f}R. " + ("It is making money on new prices so far." if avg > 0 else "It is not making money on new prices."))
    return {"start": start, "markets": markets, "trades": rows[::-1], "finished": n, "avg_r": None if avg is None else round(avg, 3),
            "won": sum(t["r"] > 0 for t in closed), "money": round(CAPITAL + rs, 2), "capital": CAPITAL, "need": MIN_TRADES, "say": say}


def news(v: dict) -> list[str]:
    """Messages not sent before: a fake buy or a fake sell."""
    sent, out = storage.load(FILE, {"sent": []}), []
    for t in reversed(v["trades"]):
        for key, msg in ((f"{t['market']} {t['bought']} buy", f"FAKE-MONEY test: bought {t['market']} at {t['entry']}, stop {t['stop']} (20-day breakout). Not advice. Do not copy it with real money."),
                         (f"{t['market']} {t['bought']} sell", None if t["open"] else f"FAKE-MONEY test: sold {t['market']} at {t['exit']}. Result {t['r']:+.2f}R.")):
            if msg and key not in sent["sent"]:
                sent["sent"].append(key); out.append(msg)
    if out:
        storage.save(FILE, sent)
    return out
