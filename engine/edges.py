"""Small patterns, the way the Medallion fund is reported to have looked for them (Zuckerman, "The Man Who Solved the Market"):
find a pattern in old prices, keep it only if it is very unlikely to be luck and steady over time, then take costs away.

Three tables for the Setup Tester page: patterns(), gaps() and costs_and_conditions(). Nothing here places a trade.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

COST = 0.0008            # buy + sell of an index future: tax, fees and a small slip, as a part of the price
P_MAX = 0.01             # the bar the book gives. We divide it by the number of patterns tested
MIN_DAYS, MIN_N = 400, 60
BINS = (0, .05, .1, .2, .4, .8, 1e9)
CONDITIONS = {0: "Trend strength (ADX)", 4: "Time of day (hours)", 5: "Stop size (in ATR)"}


def _p(t: float) -> float:
    return math.erfc(abs(t) / math.sqrt(2))


def _days(d: pd.DataFrame):
    day = d.index.normalize()
    D = d.groupby(day).agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    mins = d.index.hour * 60 + d.index.minute

    def at(m):                                  # the price at that minute of the day
        x = d.open[mins == m]
        return x.set_axis(x.index.normalize()).reindex(D.index)
    return D, at


def table(intra: pd.DataFrame) -> dict[str, tuple[pd.Series, bool]]:
    """Name -> (result of each trade before costs, held over a night?). Every rule uses only prices from before its entry."""
    D, at = _days(intra)
    o, c = D.open, D.close
    night, move, nxt = o.shift(-1) / c - 1, c / c.shift(1) - 1, c.shift(-1) / c - 1
    wd = pd.Series(D.index.weekday, D.index)
    up = (c > c.rolling(50).mean()) & (c > c.rolling(10).mean())
    late, morning, afternoon = c / at(900) - 1, at(660) / o - 1, c / at(780) - 1
    s = np.sign
    return {
        "Weekend: buy Friday's close in an up-trend, sell Monday's open": (night.where((wd == 4) & up), True),
        "Buy every close, sell the next open": (night, True),
        "Late move goes on to the next open": (s(late) * night, True),
        "Monday follows Friday": ((s(move) * nxt).where(wd == 4), True),
        "Tuesday turns against Monday": ((-s(move) * nxt).where(wd == 0), True),
        "Tomorrow repeats today (24-hour effect)": (s(move) * nxt, True),
        "Buy the close after a 1% fall, hold one day": (nxt.where(move < -.01), True),
        "Friday morning tells Friday afternoon": ((s(morning) * afternoon).where(wd == 4), False),
        "Morning tells the afternoon, every day": (s(morning) * afternoon, False),
        "First 30 minutes tell the last 30": (s(at(585) / c.shift(1) - 1) * late, False),
    }


def patterns(intra: pd.DataFrame, cost: float = COST) -> list[dict]:
    t = table(intra)
    bar, out = P_MAX / len(t), []
    for name, (x, night) in t.items():
        x = x.replace([np.inf, -np.inf], np.nan).dropna(); x = x[x != 0]
        n = len(x)
        row = {"name": name, "n": n, "night": night, "verdict": "FEW"}
        if n >= MIN_N and x.std() > 0:
            z = x.mean() / x.std() * math.sqrt(n)
            net = x - cost
            half = [float(net.iloc[:n // 2].mean()), float(net.iloc[n // 2:].mean())]
            real = z > 0 and _p(z) < bar
            row.update(before=round(float(x.mean()) * 100, 3), after=round(float(net.mean()) * 100, 3), win=round(float((net > 0).mean()) * 100, 1),
                       p=round(_p(z), 5), old=round(half[0] * 100, 3), new=round(half[1] * 100, 3),
                       verdict="KEEP" if real and min(half) > 0 else "COSTS" if real else "LUCK")
        out.append(row)
    order = {"KEEP": 0, "COSTS": 1, "LUCK": 2, "FEW": 3}
    return sorted(out, key=lambda r: (order[r["verdict"]], -r.get("after", -9)))


def gaps(intra: pd.DataFrame) -> list[dict]:
    """How often a gap fills on the same day, next to a line just as far away on the other side."""
    D, _ = _days(intra)
    pc = D.close.shift(1); d = D[pc.notna()]; pc = pc[pc.notna()]
    g = (d.open / pc - 1) * 100; up = g > 0; far = (d.open - pc).abs()
    fill = np.where(up, d.low <= pc, d.high >= pc); other = np.where(up, d.high >= d.open + far, d.low <= d.open - far)
    out = []
    for lo, hi, say in ((.05, .25, "0.05 to 0.25%"), (.25, .5, "0.25 to 0.5%"), (.5, 1, "0.5 to 1%"), (1, 99, "over 1%")):
        k = ((g.abs() >= lo) & (g.abs() < hi)).to_numpy()
        if k.sum() >= 20:
            out.append({"gap": say, "n": int(k.sum()), "fill": round(float(fill[k].mean()) * 100, 1), "other": round(float(other[k].mean()) * 100, 1)})
    return out


def by_cost(rows: list[tuple[float, float]]) -> list[dict]:
    """rows: (cost, result after costs), both in R. Shows how the size of the cost decides the result."""
    if not rows:
        return []
    a = np.array(rows, float); out = []
    for lo, hi in zip(BINS, BINS[1:]):
        k = (a[:, 0] > lo) & (a[:, 0] <= hi)
        if k.sum() >= 30:
            out.append({"cost": f"{lo * 100:.0f} to {hi * 100:.0f}%" if hi < 9 else f"over {lo * 100:.0f}%", "n": int(k.sum()),
                        "before": round(float((a[k, 1] + a[k, 0]).mean()), 3), "after": round(float(a[k, 1].mean()), 3)})
    return out


def by_condition(pool: list[tuple]) -> list[dict]:
    """pool: (time, facts, R). Cut each condition into thirds. The first 60% of the time chooses the best third, the last 40% checks it."""
    if len(pool) < 300:
        return []
    pool = sorted(pool, key=lambda x: x[0]); cut = int(len(pool) * .6)
    X, r = np.array([p[1] for p in pool], float), np.array([p[2] for p in pool], float)
    out = []
    for k, name in CONDITIONS.items():
        a, b = np.quantile(X[:cut, k], [1 / 3, 2 / 3])
        part = np.where(X[:, k] <= a, 0, np.where(X[:, k] <= b, 1, 2))
        old = [float(r[:cut][part[:cut] == j].mean()) if (part[:cut] == j).any() else -9.0 for j in range(3)]
        j = int(np.argmax(old)); later = r[cut:][part[cut:] == j]
        if len(later) < 30:
            continue
        rest = r[cut:][part[cut:] != j]
        out.append({"name": name, "best": (f"up to {a:.1f}", f"{a:.1f} to {b:.1f}", f"over {b:.1f}")[j], "old": round(old[j], 3),
                    "later": round(float(later.mean()), 3), "rest": round(float(rest.mean()), 3) if len(rest) else None, "n": len(later),
                    "helps": bool(len(rest) and later.mean() > rest.mean()), "pays": bool(later.mean() > 0)})
    return out


def report(intra: pd.DataFrame, pool: list[tuple], costs: list[tuple[float, float]]) -> dict | None:
    if intra is None or not len(intra) or intra.index.normalize().nunique() < MIN_DAYS:
        return None
    return {"patterns": patterns(intra), "gaps": gaps(intra), "costs": by_cost(costs), "conditions": by_condition(pool), "cost_pct": COST * 100}
