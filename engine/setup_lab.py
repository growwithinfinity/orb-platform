"""Setup Tester: pass / fail for every video and book setup, plus a small AI filter.

Honest rules: next-candle fills, stop first when stop and target are hit in one candle, costs on every trade, newest 20%
of the data shown separately, and a luck check that gets stricter with every extra setup tested.
Results are in R. 1R = the money risked on the trade.
"""
from __future__ import annotations

import math
import threading

import numpy as np
import pandas as pd

from . import edges
from . import setups as S
from . import storage

FILE = "setup_lab.json"
COST_PCT, SLIP = 0.03, 2.0          # % of price per side, and points per side. Same as the ORB page
MIN_RISK = 0.0005                   # stops closer than 0.05% of price are skipped: costs would eat them
LAST_ENTRY, FLAT, PER_DAY = 870, 915, 2     # minutes: 14:30 and 15:15
MAX_HOLD = 60                       # days, for daily setups
MIN_TRADES = 100
PROGRESS = {"running": False, "done": 0, "total": 0, "msg": "", "error": ""}


def resample(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    g = df.groupby([df.index.normalize(), ((df.index.hour * 60 + df.index.minute) - 555) // minutes])
    out = g.agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    out.index = pd.DatetimeIndex(g.apply(lambda x: x.index[0]), name="ts")
    return out


def to_daily(df: pd.DataFrame) -> pd.DataFrame:
    return df.groupby(df.index.normalize()).agg({"open": "first", "high": "max", "low": "min", "close": "last"})


def simulate(b: S.Bars, sigs: list, exit_now: np.ndarray | None = None, cost_x: float = 1.0) -> list[dict]:
    """Buy-side simulation on b (already flipped for the sell side). One open trade at a time."""
    out, busy, n = [], -1, len(b)
    for i, stop, target in sorted(sigs, key=lambda s: s[0]):
        e = i + 1
        if e <= busy or e >= n or not np.isfinite(stop):
            continue
        if b.intraday and (b.day[e] != b.day[i] or b.mins[e] >= LAST_ENTRY):
            continue
        px = b.o[e]; risk = px - stop
        if risk < MIN_RISK * abs(px):
            continue
        tp = px + target[1] * risk if isinstance(target, tuple) else (target if target is not None else math.inf)
        if tp <= px:
            continue
        j = e
        while True:
            if b.l[j] <= stop:
                out_px, why = (min(b.o[j], stop) if j > e else stop), "stop"; break
            if b.h[j] >= tp:
                out_px, why = (max(b.o[j], tp) if j > e else tp), "target"; break
            last = j + 1 >= n or (b.intraday and (b.day[j + 1] != b.day[e] or b.mins[j + 1] >= FLAT)) or (not b.intraday and j - e >= MAX_HOLD)
            if last:
                out_px, why = b.c[j], "time"; break
            if exit_now is not None and exit_now[j]:
                j += 1; out_px, why = b.o[j], "rule"; break
            j += 1
        gross = (out_px - px) / risk
        cost = ((abs(px) + abs(out_px)) * COST_PCT / 100 + 2 * SLIP) / risk
        out.append({"i": i, "e": e, "x": j, "side": b.sign, "risk": risk, "gross": gross, "cost": cost,
                    "r": gross - cost * cost_x, "why": why, "plan": (tp - px) / risk if tp < math.inf else None})
        busy = j
    return out


def both_sides(b: S.Bars, f: S.Bars, key: str, **kw) -> list[dict]:
    """Buys and sells together: one position at a time, at most 2 trades a day for intraday setups."""
    fn, ex = S.SETUPS[key][3], S.SETUPS[key][4]
    rows = []
    for x in (b, f):
        rows += simulate(x, fn(x, **kw), ex(x) if ex else None)
    rows.sort(key=lambda t: t["e"])
    out, busy, per = [], -1, {}
    for t in rows:
        d = b.day[t["e"]]
        if t["e"] <= busy or (b.intraday and per.get(d, 0) >= PER_DAY):
            continue
        per[d] = per.get(d, 0) + 1; busy = t["x"]; out.append(t)
    return out


def random_trades(b: S.Bars, f: S.Bars, trades: list[dict], ex, n: int = 1500, seed: int = 7) -> np.ndarray:
    """Same side, stop size and target size, but at a random moment: what luck alone would earn."""
    rng = np.random.default_rng(seed)
    exits = {1: ex(b), -1: ex(f)} if ex else {1: None, -1: None}
    ok = np.arange(60, len(b) - 2)
    if b.intraday:
        ok = ok[(b.mins[ok] >= 570) & (b.mins[ok + 1] < LAST_ENTRY)]
    if not len(ok):
        return np.array([])
    out = []
    for t in rng.choice(len(trades), n):
        t = trades[t]; x = b if t["side"] == 1 else f; i = int(rng.choice(ok))
        dist = t["risk"] / max(x.atr[t["i"]], 1e-9) * x.atr[i]
        got = simulate(x, [(i, x.o[i + 1] - dist, ("R", t["plan"]) if t["plan"] else None)], exits[t["side"]])
        out += [g["r"] for g in got]
    return np.array(out)


def _p_above(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2))


def _worst_fall(r: np.ndarray, risk_pct: float = 1.0) -> float:
    eq = np.cumprod(1 + r * risk_pct / 100)
    return float((1 - eq / np.maximum.accumulate(np.r_[1.0, eq])[1:]).max() * 100) if len(r) else 0.0


def judge(b: S.Bars, f: S.Bars, key: str, tests: int) -> tuple[dict, list[dict]]:
    name, src, tf, _, ex, small = S.SETUPS[key]
    t = both_sides(b, f, key)
    r = np.array([x["r"] for x in t]); n = len(r)
    row = {"key": key, "name": name, "source": src, "tf": tf, "trades": n, "verdict": "FEW", "curve": [],
           "why": f"only {n} trades. It needs at least {MIN_TRADES}"}
    if n:
        w = r > 0
        new = np.array([x["r"] for x in t if x["e"] >= 0.8 * len(b)])
        row.update(win_pct=round(float(w.mean() * 100), 1), avg_r=round(float(r.mean()), 3),
                   avg_win=round(float(r[w].mean()), 2) if w.any() else 0.0, avg_loss=round(float(r[~w].mean()), 2) if (~w).any() else 0.0,
                   before_costs=round(float(np.mean([x["gross"] for x in t])), 3), cost_r=round(float(np.mean([x["cost"] for x in t])), 3),
                   worst_fall=round(_worst_fall(r), 1), new_trades=len(new), new_avg=round(float(new.mean()), 3) if len(new) else None,
                   buy_avg=round(float(np.mean([x["r"] for x in t if x["side"] == 1] or [0])), 3),
                   sell_avg=round(float(np.mean([x["r"] for x in t if x["side"] == -1] or [0])), 3),
                   exits={k: sum(x["why"] == k for x in t) for k in ("target", "stop", "time", "rule")},
                   curve=[round(float(x), 2) for x in np.cumsum(r)[:: max(1, n // 120)]])
    if n < MIN_TRADES:
        return row, t
    rnd = random_trades(b, f, t, ex)
    se = r.std(ddof=1) / math.sqrt(n)
    p_zero = _p_above(r.mean() / se) if se > 0 else 1.0
    p_rand = _p_above((r.mean() - rnd.mean()) / math.sqrt(se ** 2 + rnd.var(ddof=1) / len(rnd))) if len(rnd) > 30 and se > 0 else 1.0
    luck, mark = max(p_zero, p_rand), 0.05 / tests
    twice = float(np.mean([x["gross"] - 2 * x["cost"] for x in t]))
    near = [float(np.mean([x["r"] for x in both_sides(b, f, key, **kw)] or [0.0])) for kw in small]
    row.update(random_avg=round(float(rnd.mean()), 3) if len(rnd) else None, luck_pct=round(luck * 100, 2),
               double_cost=round(twice, 3), small_change=[round(x, 3) for x in near])
    checks = [
        (r.mean() > 0, "loses money after costs" + (" (it was positive before costs)" if row["before_costs"] > 0 else "")),
        (row["new_avg"] is not None and row["new_trades"] >= 10 and row["new_avg"] > 0, "did not make money on the newest 20% of the data"),
        (row["worst_fall"] <= 15, f"worst fall {row['worst_fall']}% is over the 15% limit"),
        (twice > 0, "stops making money if costs double"),
        (min(near) > 0, "stops making money after a small change in its numbers"),
        (luck <= mark, "good result, but it could still be luck"),
    ]
    bad = [m for ok, m in checks if not ok]
    row.update(verdict="FAIL" if bad else "PASS", why=bad[0] if bad else "passed every check. Next: fake money for 2 to 3 months", fails=len(bad))
    return row, t


# ---------------- AI filter ----------------
FACTS = ["trend strength (ADX)", "RSI in trade direction", "8/27 EMA gap", "candle body", "time of day",
         "stop size", "distance from yesterday's close", "buy or sell"]


def facts(b: S.Bars, f: S.Bars, t: dict) -> list[float]:
    """Only things known when the signal candle closed."""
    x, i = (b if t["side"] == 1 else f), t["i"]
    a = max(x.atr[i], 1e-9)
    if not hasattr(x, "gap"):
        x.gap = S.ema(x.c, 8) - S.ema(x.c, 27)
        x.ends = np.r_[np.flatnonzero(np.diff(x.day)), len(x) - 1]
    d = x.day[i]
    yc = x.c[x.ends[d - 1]] if d > 0 else x.c[i]
    return [x.adx[i], x.rsi[i], x.gap[i] / a, (x.c[i] - x.o[i]) / max(x.h[i] - x.l[i], 1e-9), x.mins[i] / 60,
            t["risk"] / a, (x.c[i] - yc) / a, t["side"]]


def _fit(X, y, l2=1.0, steps=60):
    """Logistic regression (Newton steps). Small on purpose: a big model would only learn noise."""
    X = np.c_[np.ones(len(X)), X]; w = np.zeros(X.shape[1]); reg = np.eye(len(w)) * l2; reg[0, 0] = 0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-np.clip(X @ w, -30, 30)))
        step = np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X + reg + 1e-9 * np.eye(len(w)), X.T @ (y - p) - reg @ w)
        w += step
        if abs(step).max() < 1e-7:
            break
    return w


def train_filter(items: list[tuple]) -> dict:
    """items = (time, facts, result in R). Learn on the oldest 60%, choose on the next 20%, one exam on the newest 20%."""
    items = sorted(items, key=lambda x: x[0]); n = len(items)
    out = {"setups": n, "facts": FACTS, "verdict": "FEW", "why": f"only {n} trades to learn from. It needs at least 500"}
    if n < 500:
        return out
    X, r = np.array([x[1] for x in items], float), np.array([x[2] for x in items], float)
    a, z = int(n * .6), int(n * .8)
    mu, sd = X[:a].mean(0), X[:a].std(0) + 1e-9
    Z = np.clip((X - mu) / sd, -4, 4)
    w = _fit(Z[:a], (r[:a] > 0).astype(float))
    score = w[0] + Z @ w[1:]
    cuts = [np.quantile(score[a:z], q) for q in (0, .1, .2, .3, .4, .5, .6, .7)]
    cut = max(cuts, key=lambda c: r[a:z][score[a:z] >= c].mean())
    keep, exam = score[z:] >= cut, r[z:]
    took, left = exam[keep], exam[~keep]
    out.update(learned_on=a, exam=len(exam), took=int(keep.sum()), all_avg=round(float(exam.mean()), 3),
               ai_avg=round(float(took.mean()), 3) if len(took) else None, skipped_avg=round(float(left.mean()), 3) if len(left) else None,
               weights=sorted(([f, round(float(v), 2)] for f, v in zip(FACTS, w[1:])), key=lambda x: -abs(x[1])),
               period=[str(items[z][0])[:10], str(items[-1][0])[:10]])
    if len(took) < 50 or len(left) < 20:
        out.update(verdict="FAIL", why="it found nothing useful to skip, so it adds nothing")
        return out
    p = _p_above((took.mean() - left.mean()) / math.sqrt(took.var(ddof=1) / len(took) + left.var(ddof=1) / len(left)))
    out["luck_pct"] = round(p * 100, 2)
    if took.mean() <= exam.mean():
        out.update(verdict="FAIL", why="the plain rules did better without the AI")
    elif took.mean() <= 0:
        out.update(verdict="FAIL", why="it helped a little, but the trades it chose still lost money")
    elif p > 0.05:
        out.update(verdict="FAIL", why="it helped, but that could be luck")
    else:
        out.update(verdict="PASS", why="it beat the plain rules on data it had never seen. Next: fake money")
    return out


# ---------------- run everything ----------------
def run(intra: pd.DataFrame | None, daily: pd.DataFrame | None, label: str = "", tick=lambda k, m: None) -> dict:
    frames, note = {}, []
    if intra is not None and len(intra):
        step = int(intra.index.to_series().diff().dropna().median().total_seconds() // 60)
        if step > 15:
            raise ValueError("Use 5-minute (or at most 15-minute) candles.")
        frames["5m"], frames["15m"] = (intra if step >= 5 else resample(intra, 5)), (intra if step == 15 else resample(intra, 15))
        if step == 15:
            note.append("Your data has 15-minute candles, so the 5-minute setups ran on 15-minute candles.")
        if intra.index.normalize().nunique() < 400:
            note.append(f"Only {intra.index.normalize().nunique()} days of small candles. Most results need 2 years or more.")
    if daily is not None and len(daily):
        frames["1d"] = daily
    bars = {k: S.Bars.of(d, k != "1d") for k, d in frames.items()}
    flips = {k: b.flip() for k, b in bars.items()}
    todo = [k for k, v in S.SETUPS.items() if v[2] in bars]
    rows, pool, costs = [], [], []
    for n, key in enumerate(todo):
        tick(n, S.SETUPS[key][0])
        tf = S.SETUPS[key][2]; b, f = bars[tf], flips[tf]
        row, trades = judge(b, f, key, len(todo))
        rows.append(row)
        if tf != "1d":
            pool += [(b.ts[t["e"]], facts(b, f, t), t["r"]) for t in trades]
            costs += [(t["cost"], t["r"]) for t in trades]
    tick(len(todo), "AI filter")
    span = {k: [str(d.index[0])[:10], str(d.index[-1])[:10], int(d.index.normalize().nunique())] for k, d in frames.items()}
    order = {"PASS": 0, "FAIL": 1, "FEW": 2}
    rows.sort(key=lambda x: (order[x["verdict"]], -(x.get("avg_r") or -9)))
    return {"market": label, "rows": rows, "ai": train_filter(pool), "edges": edges.report(frames.get("5m"), pool, costs), "span": span, "notes": note, "tested": len(rows),
            "passed": sum(x["verdict"] == "PASS" for x in rows), "not_tested": [list(x) for x in S.NOT_TESTED]}


def run_in_background(load, done) -> dict:
    """load() -> (intra, daily, label, note)."""
    if PROGRESS["running"]:
        return dict(PROGRESS)
    PROGRESS.update(running=True, done=0, total=len(S.SETUPS) + 1, msg="downloading prices", error="")

    def work():
        try:
            intra, daily, label, note = load()
            res = run(intra, daily, label, lambda k, m: PROGRESS.update(done=k, msg=m))
            res["notes"] = ([note] if note else []) + res["notes"]
            done(res)
        except Exception as e:
            PROGRESS["error"] = str(e) or type(e).__name__
        finally:
            PROGRESS["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return dict(PROGRESS)


def last() -> dict:
    return storage.load(FILE, {})
