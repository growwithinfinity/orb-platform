"""Small helpers for the Tools & Learn page: chart reading, Fibonacci levels, trade size, option plan, morning mood, big reasons."""
from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pandas as pd

from . import setups as S
from . import storage


def _pos(name, v):
    v = float(v)
    if not math.isfinite(v) or v <= 0:
        raise ValueError(f"{name} must be more than zero")
    return v


def read_chart(df: pd.DataFrame) -> dict:
    """Plain-language reading of the loaded candles. Information only, not a signal."""
    if len(df) < 60:
        raise ValueError("Load at least 60 candles first.")
    b = S.Bars.of(df); c, a = b.c[-1], b.atr[-1]
    e9, e21, r, adx = S.ema(b.c, 9)[-1], S.ema(b.c, 21)[-1], b.rsi[-1], b.adx[-1]
    n = len(b); hs, ls = b.swing_highs(), b.flip().swing_highs()
    hs, ls = hs[hs > n - 400], ls[ls > n - 400]
    def levels(vals):                                               # group turns that are within half a candle
        out = []
        for v in sorted(vals):
            if out and v - out[-1][-1] <= 0.5 * a:
                out[-1].append(v)
            else:
                out.append([v])
        return [(sum(g) / len(g), len(g)) for g in out if len(g) >= 2]
    lv = levels(list(b.h[hs]) + list(b.l[ls]))
    sup, res = max((x for x in lv if x[0] < c), default=None), min((x for x in lv if x[0] > c), default=None)
    def line(ix, vals):
        ix = ix[-3:]
        if len(ix) < 3:
            return None
        k, m = np.polyfit(ix, vals[ix], 1)
        return k, k * (n - 1) + m
    up, dn = line(ls, b.l), line(hs, b.h)
    if up and up[0] > 0 and dn and dn[0] > 0:
        tl = f"rising. The line under the lows is near {up[1]:,.0f}" + (", and price is below it" if c < up[1] else "")
    elif up and up[0] < 0 and dn and dn[0] < 0:
        tl = f"falling. The line over the highs is near {dn[1]:,.0f}" + (", and price is above it" if c > dn[1] else "")
    else:
        tl = "no clear trend line"
    days = b.days(); y = days[-2] if len(days) > 1 else None
    near = lambda x: None if x is None else {"price": round(x[0], 2), "turns": x[1]}
    return {"time": df.index[-1].isoformat(), "price": round(c, 2),
            "rsi": round(float(r), 1), "rsi_say": "overbought: up a lot, very fast" if r > 70 else "oversold: down a lot, very fast" if r < 30 else "normal",
            "ema_say": "up" if e9 > e21 else "down", "ema9": round(e9, 2), "ema21": round(e21, 2),
            "adx": round(float(adx), 1), "day_type": "TRENDING" if adx > 25 else "SIDEWAYS" if adx < 20 else "UNCLEAR",
            "use": "pullback setups" if adx > 25 else "roof and floor setups" if adx < 20 else "wait",
            "support": near(sup), "resistance": near(res), "trend_line": tl, "candle_size": round(a, 2), "hurst": hurst(b.c), "price_volume": price_volume(df),
            "yesterday": None if y is None else [round(b.h[y[0]:y[1]].max(), 2), round(b.l[y[0]:y[1]].min(), 2)]}


def hurst(close, seed: int = 1) -> dict | None:
    """Guide video 7, on returns. Above 0.5 = moves tend to continue, below = tend to turn back.
    The same returns in random order show how far from 0.5 pure luck can be."""
    r = np.diff(np.log(np.asarray(close, float)))
    r = r[np.isfinite(r)]
    if len(r) < 300 or r.std() == 0:
        return None
    lags = np.array([2, 4, 8, 16, 32])
    def h(x):
        c = np.cumsum(x - x.mean())
        return np.polyfit(np.log(lags), [np.log((c[k:] - c[:-k]).std()) for k in lags], 1)[0]
    g = np.random.default_rng(seed); luck = [h(g.permutation(r)) for _ in range(200)]
    lo, hi, v = *np.quantile(luck, [.025, .975]), h(r)
    say = "moves tended to continue" if v > hi else "moves tended to turn back" if v < lo else "close to random"
    return {"h": round(float(v), 2), "low": round(float(lo), 2), "high": round(float(hi), 2), "say": say}


def price_volume(df: pd.DataFrame, n: int = 10) -> str | None:
    """Guide video 8: price and volume of the last n candles against the n before."""
    if "volume" not in df or len(df) < 2 * n or not df["volume"].iloc[-2 * n:].sum() > 0:
        return None
    c, v = df["close"].to_numpy(float), df["volume"].to_numpy(float)
    up, more = c[-1] > c[-n - 1], v[-n:].mean() > v[-2 * n:-n].mean()
    return {(1, 1): "price up, volume up: many people are in the rise", (1, 0): "price up, volume down: the rise may be weak",
            (0, 1): "price down, volume up: selling is strong", (0, 0): "price down, volume down: selling may be getting weak"}[(int(up), int(more))]


def luck_line(reward, trades, won, versions=1) -> dict:
    """Guide video 11. Win rate needed so that luck alone reaches it only about 2 times in 100.
    KalmanFinance: every version you try makes luck easier, so the chance is divided by the number of versions."""
    reward, n, won = _pos("Reward", reward), int(_pos("Number of trades", trades)), int(float(won))
    if not 0 <= won <= n:
        raise ValueError("Won trades must be between 0 and the number of trades.")
    even = 1 / (reward + 1)
    k = int(_pos("Versions tried", versions or 1))
    far = 2.0 if k == 1 else NormalDist().inv_cdf(1 - .0228 / k)
    line = even + far * math.sqrt(even * (1 - even) / n)
    mine = won / n
    say = ("Too few trades. Use at least 100." if n < 100 else "Better than luck so far. Costs are not counted, so you need a little more." if mine > line else
           "This can still be only luck." if mine > even else "Below break-even. It loses money.")
    return {"break_even": round(even * 100, 1), "line": round(min(line, 1) * 100, 1), "mine": round(mine * 100, 1), "say": say}


def kelly(win_pct, reward, capital, trades=100) -> dict:
    """Reel 1, sizing formula (Kelly 1956): share of money = win rate - loss rate / reward. We show at most half of it."""
    w, b, cap, n = float(win_pct) / 100, _pos("Reward", reward), _pos("Capital", capital), int(_pos("Number of trades", trades))
    if not 0 <= w <= 1:
        raise ValueError("Win rate must be between 0 and 100.")
    full = w - (1 - w) / b
    low = w - 2 * math.sqrt(max(w * (1 - w), 1e-9) / n)               # your win rate if you were a bit lucky
    safe = low - (1 - low) / b
    half = min(max(full, 0) / 2, 0.02)
    say = ("Bet nothing. With these numbers you lose money over time." if full <= 0 else
           "Bet nothing with real money yet. With so few trades, this can still be luck." if safe <= 0 else
           "Risk at most this much on one trade. Smaller is safer.")
    return {"full": round(full * 100, 1), "risk_pct": round(half * 100, 2) if safe > 0 else 0.0,
            "risk_rs": round(cap * half, 0) if safe > 0 else 0.0, "say": say}


def risk_report(df: pd.DataFrame) -> dict:
    """Reel 1, the report part: yearly return, swings, worst fall and average of the worst 5% of days."""
    c = df["close"].groupby(df.index.normalize()).last()
    if len(c) < 60:
        raise ValueError("Load at least 60 days first.")
    r = c.pct_change().dropna(); k = max(1, int(len(r) * .05))
    return {"days": len(c), "per_year": round(((c.iloc[-1] / c.iloc[0]) ** (250 / len(r)) - 1) * 100, 1), "swings": round(float(r.std() * 250 ** .5 * 100), 1),
            "worst_fall": round(float((1 - c / c.cummax()).max() * 100), 1), "bad_day": round(float(r.nsmallest(k).mean() * 100), 2)}


def can_it_pay(df: pd.DataFrame, cost_pct=0.03, slip=2.0) -> dict:
    """Reel 6: is the average move bigger than the cost? Win rate needed when wins and losses are both one average move."""
    c, day = df["close"].to_numpy(float), pd.factorize(df.index.normalize())[0]
    step = df.index.to_series().diff().dropna().median().total_seconds() / 60
    cost, rows = 2 * (c.mean() * cost_pct / 100 + slip), []
    for m in (1, 5, 15, 30, 60, 120):
        k = round(m / step)
        if k < 1 or k * step != m or len(c) <= k:
            continue
        same = day[k:] == day[:-k]
        if same.sum() > 100:
            rows.append([f"{m} min", abs(c[k:] - c[:-k])[same].mean()])
    d = pd.Series(c, df.index).groupby(df.index.normalize()).last().diff().abs().dropna()
    if len(d) > 20:
        rows.append(["1 day", d.mean()])
    if not rows:
        raise ValueError("Load more candles first.")
    need = lambda mv: round(50 + 50 * cost / mv, 0)
    return {"cost": round(cost, 1), "rows": [[n, round(float(v), 1), need(v) if need(v) <= 100 else None] for n, v in rows]}


def fibonacci(low, high, after="rise") -> dict:
    low, high = _pos("Low", low), _pos("High", high)
    if high <= low:
        raise ValueError("High must be above low.")
    size, up = high - low, after != "fall"
    lv = (0.236, 0.382, 0.5, 0.618, 0.70, 0.786, 0.79, 0.854)
    return {"size": round(size, 2), "side": "buy zone" if up else "sell zone",
            "levels": [[x, round(high - x * size if up else low + x * size, 2)] for x in lv]}


def trade_size(risk_rs, entry, stop, lot, max_lots=5) -> dict:
    risk_rs, entry, stop, lot = _pos("Risk", risk_rs), _pos("Entry", entry), _pos("Stop", stop), int(_pos("Lot size", lot))
    gap = abs(entry - stop)
    if not gap:
        raise ValueError("Entry and stop cannot be the same.")
    lots = min(math.floor(risk_rs / (gap * lot) + 1e-9), int(_pos("Max lots", max_lots)))
    sign = 1 if entry > stop else -1
    return {"lots": lots, "qty": lots * lot, "one_lot_risk": round(gap * lot, 2), "loss_at_stop": round(lots * lot * gap, 2),
            "targets": {f"{k}R": round(entry + sign * k * gap, 2) for k in (1, 2, 3)},
            "say": f"Trade {lots} lot(s)." if lots else f"Skip this trade. One lot risks Rs {gap * lot:,.0f}, which is too big for you."}


COST_SIDE, MAX_COST_SHARE = 0.0004, 20.0      # 0.04% a side for index futures. 100,329 tested trades: over 20% of the risk lost 0.26R or more


def quantity(capital, risk_pct, entry, stop, lot=1, max_times=1.0) -> dict:
    """Van Tharp and Elder: the loss you allow decides the quantity. Never above 2% of your money, and a limit on borrowed size (1929 lesson)."""
    cap, pct, entry, stop, lot, times = _pos("Trading money", capital), _pos("Risk", risk_pct), _pos("Entry", entry), _pos("Stop", stop), int(_pos("Lot size", lot)), _pos("Biggest position", max_times)
    if pct > 2:
        raise ValueError("Risk at most 2% of your money on one trade.")
    if lot < 1:
        raise ValueError("Lot size must be 1 or more.")
    gap, allow = abs(entry - stop), cap * pct / 100
    if not gap:
        raise ValueError("Entry and stop cannot be the same.")
    by_risk, by_size = math.floor(allow / (gap * lot) + 1e-9) * lot, math.floor(cap * times / (entry * lot) + 1e-9) * lot
    qty = min(by_risk, by_size)
    out = {"qty": qty, "allow": round(allow, 2), "loss": round(qty * gap, 2), "used": round(qty * entry, 2), "times": round(qty * entry / cap, 2),
           "after10": round((1 - (1 - pct / 100) ** 10) * 100, 1), "jump10": round(qty * entry * .10, 2), "limited": by_size < by_risk,
           "cost_share": round(2 * COST_SIDE * entry / gap * 100, 1)}
    out["tight"] = out["cost_share"] > MAX_COST_SHARE
    if not by_risk:
        out["say"] = f"Skip this trade. The smallest size loses Rs {gap * lot:,.0f} at the stop, but you allow only Rs {allow:,.0f}."
    elif not by_size:
        out["say"] = f"Skip this trade. The smallest size is worth Rs {entry * lot:,.0f}, which is over your position limit."
    else:
        out["say"] = f"Trade {qty:,} at most."
    return out


def add_plan(capital, risk_pct, entry, stop, lot=1, parts=3) -> dict:
    """Book PDF (Soros story): start with one part, add only when the price has moved one stop distance your way, and move every stop up with it."""
    cap, pct, e, s0, lot, parts = _pos("Trading money", capital), _pos("Risk", risk_pct), _pos("Entry", entry), _pos("Stop", stop), int(_pos("Lot size", lot)), int(_pos("Parts", parts))
    if pct > 2:
        raise ValueError("Risk at most 2% of your money in total.")
    if s0 >= e:
        raise ValueError("The stop must be below the entry. This plan is for buying only.")
    if not 2 <= parts <= 4:
        raise ValueError("Use 2 to 4 parts.")
    gap = e - s0
    qty = math.floor(cap * pct / 100 / parts / (gap * lot) + 1e-9) * lot
    rows = []
    for i in range(1, parts + 1):
        st = s0 + gap * (i - 1)
        rows.append({"part": i, "buy": round(e + gap * (i - 1), 2), "stop": round(st, 2), "holding": qty * i, "if_hit": round(sum((st - e - gap * j) * qty for j in range(i)), 2)})
    used = sum(r["buy"] for r in rows) * qty
    return {"qty": qty, "rows": rows, "used": round(used, 2), "times": round(used / cap, 2), "fall10": round(used * .1, 2), "fall20": round(used * .2, 2),
            "say": f"Buy {qty:,} each time. Never add to a losing trade." if qty else "Skip this trade. Your money is too small to split it into parts."}


_N = NormalDist()


def _bs(call: bool, s, k, t, v, r=.065):
    d1 = (math.log(s / k) + (r + v * v / 2) * t) / (v * math.sqrt(t)); d2 = d1 - v * math.sqrt(t); z = k * math.exp(-r * t)
    return s * _N.cdf(d1) - z * _N.cdf(d2) if call else z * _N.cdf(-d2) - s * _N.cdf(-d1)


def option_time(kind, spot, strike, premium, days, qty=1) -> dict:
    """KalmanFinance: three lines to see before buying an option. Loss per day if nothing moves, loss if fear falls, and the move needed."""
    call, s, k, p, d, q = str(kind) != "put", _pos("Index or share price", spot), _pos("Strike", strike), _pos("Premium", premium), _pos("Days left", days), _pos("Quantity", qty)
    t = d / 365
    if not _bs(call, s, k, t, .01) < p < _bs(call, s, k, t, 3):
        raise ValueError("This premium does not fit the price, strike and days. Please check them.")
    lo, hi = .01, 3.0
    for _ in range(60):
        v = (lo + hi) / 2
        lo, hi = (v, hi) if _bs(call, s, k, t, v) < p else (lo, v)
    f = lambda left, vol: _bs(call, s, k, left / 365, vol) if left > 1e-6 else max(0.0, s - k if call else k - s)
    week = [round((f(d - i, v)) * q, 2) for i in range(1, min(int(d), 7) + 1)]
    be = k + p if call else k - p
    move = (be / s - 1) * 100
    day = v / math.sqrt(252) * 100
    return {"iv": round(v * 100, 1), "per_day": round((p - f(max(d - 1, 0), v)) * q, 2), "per_day_pct": round((1 - f(max(d - 1, 0), v) / p) * 100, 1), "fear_falls": round((p - f(d, v * .8)) * q, 2),
            "even": round(be, 2), "move": round(move, 2), "day_move": round(day, 2), "week": week, "paid": round(p * q, 2)}


def cheap_growth(pe, growth) -> dict:
    """Jim Slater: P/E divided by expected yearly profit growth."""
    x = _pos("P/E", pe) / _pos("Growth", growth)
    return {"peg": round(x, 2), "say": "Cheap for its growth, if the growth really comes." if x < .75 else "Not expensive, not cheap." if x <= 1.25 else "Expensive for its growth."}


def magic_rank(text: str) -> dict:
    """Joel Greenblatt: rank by ROCE and by EBIT / EV, add both ranks. One company a line: name, ROCE %, EBIT, EV. Banks are left out of this method."""
    rows = []
    for n, line in enumerate([x for x in str(text or "").splitlines() if x.strip()][:200], 1):
        a = [x.strip() for x in line.split(",")]
        try:
            name, roce, ebit, ev = a[0], *(float(x) for x in a[1:4])
            if not name or len(a) != 4 or not ev > 0 or not all(map(math.isfinite, (roce, ebit, ev))):
                raise ValueError
        except (ValueError, IndexError):
            raise ValueError(f"Line {n} must be: name, ROCE, EBIT, EV. Do not put commas inside numbers.")
        rows.append({"name": name[:40], "roce": roce, "yield": round(ebit / ev * 100, 2)})
    if len(rows) < 2:
        raise ValueError("Add at least two companies, one on each line.")
    for key in ("roce", "yield"):
        for r in rows:
            r["r_" + key] = 1 + sum(x[key] > r[key] for x in rows)
    for r in rows:
        r["total"] = r["r_roce"] + r["r_yield"]
    return {"rows": sorted(rows, key=lambda r: r["total"])}


def day_range(close, vix, open_=None) -> dict:
    """Guide PDF, video 1: last close x India VIX / 1600 = the points Nifty may close away from its open.
    Checked on 1,205 days (Aug 2021 to Jun 2026): closed inside on 85.0%, but touched a line on 27% of days."""
    close, vix = _pos("Last close", close), _pos("India VIX", vix)
    pts = close * vix / 1600
    o = _pos("Open", open_) if open_ not in (None, "") else None
    return {"points": round(pts, 1), "upper": round(o + pts, 1) if o else None, "lower": round(o - pts, 1) if o else None}


def last_close_and_vix() -> dict:
    """The newest FINISHED day of Nifty and India VIX."""
    import yfinance as yf
    from .autopilot import completed
    out = {}
    for k, s in (("close", "^NSEI"), ("vix", "^INDIAVIX")):
        d = yf.download(s, period="10d", interval="1d", auto_adjust=False, progress=False, multi_level_index=False).rename(columns=str.lower).dropna(subset=["close"])
        d = completed(d)
        if d.empty:
            raise RuntimeError("No price data came back (internet or Yahoo problem).")
        out[k], out["day"] = round(float(d["close"].iloc[-1]), 2), str(d.index[-1])[:10]
    return out


VIEWS = {
    "strong_up": ("Buy a call", ["call bought"], "price moves slowly"),
    "slow_up": ("Bull call spread", ["call bought (lower price)", "call sold (higher price)"], "price falls or stays flat"),
    "strong_down": ("Buy a put", ["put bought"], "price moves slowly"),
    "slow_down": ("Bear put spread", ["put bought (higher price)", "put sold (lower price)"], "price rises or stays flat"),
    "sideways": ("Iron condor", ["put bought (lowest)", "put sold", "call sold", "call bought (highest)"], "price makes a big move"),
    "big_move": ("Long straddle", ["call bought", "put bought"], "price stays quiet, or volatility drops"),
}
_SHAPE = {"strong_up": "C+", "strong_down": "P+", "slow_up": "C+C-", "slow_down": "P+P-", "sideways": "P+P-C-C+", "big_move": "C+P+"}


def option_plan(view: str, legs: list, qty) -> dict:
    """legs = [[strike, premium], ...] in the order VIEWS gives. Result at expiry, before charges."""
    if view not in VIEWS:
        raise ValueError("Choose a market view.")
    name, need, bad = VIEWS[view]; qty = _pos("Quantity", qty)
    legs = [(_pos("Strike", k), _pos("Premium", p)) for k, p in legs]
    if len(legs) != len(need):
        raise ValueError(f"{name} needs {len(need)} option(s).")
    ks = [k for k, _ in legs]
    if (view in ("slow_up", "sideways") and ks != sorted(set(ks))) or (view == "slow_down" and ks[0] <= ks[1]):
        raise ValueError("Strike prices are in the wrong order. Check the labels.")
    kind = [(_SHAPE[view][i], 1 if _SHAPE[view][i + 1] == "+" else -1) for i in range(0, len(_SHAPE[view]), 2)]
    cost = sum(s * p for (_, s), (_, p) in zip(kind, legs))
    width = max((abs(a - b) for a, b in zip(ks[::2], ks[1::2])), default=0)
    if (view.startswith("slow") and not 0 < cost < width) or (view == "sideways" and not 0 < -cost < width):
        raise ValueError("These premiums do not fit this trade. Please check them.")
    pay = lambda x: sum(s * max(0.0, x - k if t == "C" else k - x) for (t, s), (k, _) in zip(kind, legs)) - cost
    pts = sorted({0.0, *ks, max(ks) * 3})
    vals = [pay(x) for x in pts]
    zero = []
    for a, z, va, vz in zip(pts, pts[1:], vals, vals[1:]):
        if va * vz < 0:
            zero.append(round(a + (z - a) * -va / (vz - va), 2))
    open_up = sum(s for t, s in kind if t == "C") > 0
    return {"name": name, "biggest_loss": round(-min(vals) * qty, 2), "biggest_profit": None if open_up else round(max(vals) * qty, 2),
            "break_even": zero, "bad_when": bad, "pay_or_get": round(cost * qty, 2)}


def mood(us: list, gift_pct, up, down, vix) -> dict:
    """Morning check, video 2. +1 / 0 / -1 for each sign. It never starts a trade."""
    num = lambda v: None if v in (None, "") else float(v)
    us, gift, up, down, vix, rows = [num(x) for x in us], num(gift_pct), num(up), num(down), num(vix), []
    if len(us) == 2 and None not in us:
        rows.append(["US market", 1 if min(us) > 0 else -1 if max(us) < 0 else 0])
    if gift is not None:
        rows.append(["GIFT Nifty", 1 if gift > .3 else -1 if gift < -.3 else 0])
    if up is not None and down is not None and up + down > 0:
        rows.append(["Rising against falling stocks", 1 if up >= 1.5 * down else -1 if down >= 1.5 * up else 0])
    if not rows:
        raise ValueError("Fill at least one sign first.")
    t = sum(x[1] for x in rows)
    return {"rows": rows, "total": t, "say": "Mood is up: look at buy setups first." if t >= 2 else "Mood is down: look at sell setups first." if t <= -2
            else "Mood is mixed: trade less, or wait.", "vix_say": None if vix is None else
            f"India VIX is {vix:.1f}. " + ("Moves may be big, so trade smaller." if vix > 15 else "Moves are calmer. VIX never shows the direction.")}


def us_and_vix() -> dict:
    import yfinance as yf
    out = {}
    for k, s in (("nasdaq", "^IXIC"), ("dow", "^DJI"), ("vix", "^INDIAVIX")):
        try:
            c = yf.download(s, period="10d", interval="1d", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
            out[k] = {"last": round(float(c.iloc[-1]), 2), "pct": round(float(c.iloc[-1] / c.iloc[-2] - 1) * 100, 2), "day": str(c.index[-1])[:10]}
        except Exception:
            out[k] = None
    if not any(out.values()):
        raise RuntimeError("No price data came back (internet or Yahoo problem).")
    return out


# ---------------- company score (World, Company and Maths PDF) ----------------
SCORE = ("results", "management", "government", "trend", "safety")


def company_score(body: dict) -> dict:
    """Five checks, each -1, 0 or +1. Not tested by us: free data does not give the day a result was published."""
    v = {k: int(body.get(k) or 0) for k in SCORE}
    if any(x not in (-1, 0, 1) for x in v.values()):
        raise ValueError("Each answer must be good, bad or not sure.")
    t = sum(v.values())
    s = 2 if t >= 3 else 1 if t >= 1 else 0 if t == 0 else -1 if t >= -2 else -2
    say = ("Good support. Buying is allowed, but still wait for a price setup." if s > 0 else "Weak company points. Do not buy it now." if s < 0
           else "No clear side. The company facts do not help here.")
    return {"total": t, "score": s, "say": say}


# ---------------- big reasons (your own idea, as checklists) ----------------
REASONS = {
    "budget": ("Government budget", ["The amount is clearly higher than last year", "The money is really being spent", "The price has not already jumped a lot"]),
    "pli": ("PLI scheme", ["The company is approved", "It is meeting its targets", "It is really getting the payment"]),
    "mega": ("Mega trend or proxy", ["It already earns real sales from the trend", "Those sales are growing", "The price is above its 200-day average"]),
    "earnings": ("Surprise earnings", ["Two surprise quarters in a row", "Management expects good growth", "Profit is from normal business, not a one-time sale"]),
    "policy": ("Policy change", ["The rule is final, not only talk", "It clearly changes sales or profit", "The price has not already jumped a lot"]),
}
RFILE = "big_reasons.json"


def reasons() -> dict:
    rows = storage.load(RFILE, [])
    for x in rows:
        n = sum(x["checks"])
        x["say"] = "FOCUS" if n == 3 else "WATCH" if n == 2 else "NOT YET"
    return {"kinds": {k: {"name": v[0], "checks": v[1]} for k, v in REASONS.items()}, "rows": sorted(rows, key=lambda x: (-sum(x["checks"]), -x["id"]))}


def add_reason(body: dict) -> dict:
    kind, name = body.get("kind"), str(body.get("name", "")).strip()[:60]
    if kind not in REASONS or not name:
        raise ValueError("Choose a type and write the sector or company name.")
    checks = [bool(x) for x in (body.get("checks") or [])][:3]
    rows = storage.load(RFILE, [])
    rows.append({"id": max((x["id"] for x in rows), default=0) + 1, "kind": kind, "name": name, "bad": bool(body.get("bad")),
                 "checks": checks + [False] * (3 - len(checks)), "note": str(body.get("note", "")).strip()[:300],
                 "day": pd.Timestamp.now(tz="Asia/Kolkata").date().isoformat()})
    storage.save(RFILE, rows[-200:])
    return reasons()


def remove_reason(rid: int) -> dict:
    storage.save(RFILE, [x for x in storage.load(RFILE, []) if x["id"] != rid])
    return reasons()
