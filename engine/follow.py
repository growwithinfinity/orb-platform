"""Fake-money test of one idea: the 20-day breakout, BUY only, on Nifty and Bank Nifty. It cannot place real orders.

The idea and its numbers were frozen on START. Only signals from START onward count, so every trade is new to us.
Nothing is stored except which messages were sent: any copy of the software gets the same trades from the same prices.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from engine import daily, scanner, setup_lab, setups, storage, upstox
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


# ---------------- volume breakout on big stocks (fake money, buy only) ----------------
V_START, V_FROM = "2026-12-30", "2025-01-01"        # signals count from V_START; prices always start on V_FROM, so old trades never change
V_COST, V_SIZE, V_NEED, V_HOLD = 0.0015, 50_000.0, 100, 60      # cost per side, fake rupees in each trade, trades before judging, days


def fetch_stocks() -> dict[str, pd.DataFrame]:
    import yfinance as yf
    names = {s: scanner.to_yahoo(upstox.RENAMED.get(s, s)) for s in scanner.UNIVERSE}
    raw = yf.download(list(names.values()), start=V_FROM, interval="1d", auto_adjust=False, progress=False, group_by="ticker", threads=True)
    out = {}
    for s, y in names.items():
        try:
            d = clean_stock(raw[y].rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna())
        except KeyError:
            continue
        if len(d) > 80:
            out[s] = d
    return out


def clean_stock(d: pd.DataFrame) -> pd.DataFrame:
    """Drop days whose price is impossible next to its neighbours (Yahoo has a few 10x mistakes)."""
    m = d["close"].rolling(11, center=True, min_periods=6).median()
    return d[(d["close"] / m).between(.6, 1.7) & (d["high"] / m).between(.5, 2) & (d["low"] / m).between(.5, 2)]


def volume_trades(d: pd.DataFrame, start: str = V_START) -> list[dict]:
    """ADX over 25, close above the last 20 days' high, volume 1.5x normal. Buy next open. Stop 2 ATR, or leave after a close under the old high."""
    b, vol, n = setups.Bars.of(d, False), d["volume"].to_numpy(float), len(d)
    hi = pd.Series(b.h).rolling(20).max().shift().to_numpy()
    usual = pd.Series(vol).rolling(20).mean().shift().to_numpy()
    out, busy = [], -1
    for i in np.flatnonzero((b.adx > 25) & (b.c > hi) & (vol >= 1.5 * usual) & (usual > 0)):
        e = i + 1
        if i <= 60 or e <= busy or e >= n or str(b.ts[i].date()) < start:
            continue
        px, stop = b.o[e], b.c[i] - 2 * b.atr[i]
        if px - stop < px * .003:
            continue
        x, end, j = b.c[-1], None, e
        while j < n:
            if b.l[j] <= stop:
                x, end = (min(b.o[j], stop) if j > e else stop), j; break
            if j - e >= V_HOLD - 1:
                x, end = b.c[j], j; break
            if b.c[j] < hi[i]:
                if j + 1 < n:
                    x, end = b.o[j + 1], j + 1
                break
            j += 1
        busy = n if end is None else end
        out.append({"signal": str(b.ts[i].date()), "bought": str(b.ts[e].date()), "entry": round(float(px), 2), "stop": round(float(stop), 2),
                    "sold": None if end is None else str(b.ts[end].date()), "exit": round(float(x), 2),
                    "pct": round(float(x / px - 1 - 2 * V_COST) * 100, 2), "open": end is None})
    return out


def volume_view(get=fetch_stocks, now: datetime | None = None, start: str = V_START) -> dict:
    data = {s: completed(d, now) for s, d in get().items()}
    if not data:
        raise ValueError("No stock prices came back. Try again later.")
    rows = sorted(({"market": s, **t} for s, d in data.items() for t in volume_trades(d, start)), key=lambda t: t["bought"], reverse=True)
    done = [t for t in rows if not t["open"]]
    n, avg = len(done), None
    if done:
        avg = sum(t["pct"] for t in done) / n
    say = (f"Too early to judge: {n} of at least {V_NEED} finished trades." if n < V_NEED else
           f"{n} trades done. Average {avg:+.2f}% a trade after costs. " + ("Making money on new prices so far." if avg > 0 else "Not making money on new prices."))
    return {"start": start, "stocks": len(data), "day": max(str(d.index[-1].date()) for d in data.values()), "finished": n, "need": V_NEED,
            "won": sum(t["pct"] > 0 for t in done), "avg_pct": None if avg is None else round(avg, 2), "running": len(rows) - n,
            "profit": round(sum(t["pct"] for t in rows) * V_SIZE / 100, 2), "size": V_SIZE, "trades": rows[:60], "say": say}
