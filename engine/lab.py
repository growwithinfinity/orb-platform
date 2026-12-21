"""Strategy Lab: automatic research with honest validation.

Every strategy is judged ONLY on data it never saw (walk-forward): at each step the best
settings are chosen using the past, then traded on the next unseen block.
A strategy PASSES only if it is profitable in >= 3 of 4 unseen blocks AND beats buy & hold
on risk-adjusted return (Sharpe) by a clear margin. Everything else is rejected.
Signals are computed on the close and traded the NEXT day (no look-ahead).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

COST_INDEX = 0.0005      # 0.05% per change of position (futures/ETF style)
COST_STOCK = 0.0015      # 0.15% per unit of turnover (delivery: STT + charges + slippage)
GRIDS = {
    "trend_ma":  [(n,) for n in (50, 100, 150, 200)],
    "ma_cross":  [(a, b) for a in (10, 20, 50) for b in (100, 200)],
    "donchian":  [(a, b) for a in (20, 55, 100) for b in (10, 20, 50)],
    "momentum":  [(n,) for n in (63, 126, 252)],
    "rsi_dip":   [(a, b, c) for a in (2, 3) for b in (10, 20) for c in (65, 80)],
    "gap_fade":  [(x,) for x in (0.3, 0.5, 1.0)],
    "bollinger": [(n, k) for n in (20, 50) for k in (1.5, 2.0)],
    "calm_trend": [(n, v) for n in (100, 200) for v in (0.8, 1.0)],
    "turn_month": [(a, b) for a in (1, 2, 3) for b in (1, 3)],
}
LAB_VERSION = 2          # bump when the tests get stricter so the cloud runner re-checks
LABELS = {
    "trend_ma": "Own it while price is above its N-day average",
    "ma_cross": "Own it while fast average is above slow average",
    "donchian": "Breakout of N-day high, exit on M-day low",
    "momentum": "Own it while the N-day return is positive",
    "rsi_dip": "Buy sharp dips inside an uptrend",
    "gap_fade": "Buy after a big gap down, hold 1 day",
    "bollinger": "Buy when price drops far below its average, sell at the average",
    "calm_trend": "Own the trend only while the market is calm (low volatility)",
    "turn_month": "Own only around the turn of the month",
}


def signal(fam: str, p: tuple, d: pd.DataFrame) -> pd.Series:
    c, h, l = d["close"], d["high"], d["low"]
    if fam == "trend_ma":
        return (c > c.rolling(p[0]).mean()).astype(float)
    if fam == "ma_cross":
        return (c.rolling(p[0]).mean() > c.rolling(p[1]).mean()).astype(float)
    if fam == "donchian":
        up, dn = h.rolling(p[0]).max().shift(1), l.rolling(p[1]).min().shift(1)
        s = pd.Series(np.nan, index=c.index); s[c > up] = 1; s[c < dn] = 0
        return s.ffill().fillna(0)
    if fam == "momentum":
        return (c.pct_change(p[0]) > 0).astype(float)
    if fam == "rsi_dip":
        x = c.diff(); rs = x.clip(lower=0).rolling(p[0]).mean() / (-x.clip(upper=0)).rolling(p[0]).mean()
        r = 100 - 100 / (1 + rs)
        s = pd.Series(np.nan, index=c.index); s[(r < p[1]) & (c > c.rolling(200).mean())] = 1; s[r > p[2]] = 0
        return s.ffill().fillna(0)
    if fam == "gap_fade":
        return ((d["open"] / c.shift(1) - 1) < -p[0] / 100).astype(float)
    if fam == "bollinger":
        m, sd = c.rolling(p[0]).mean(), c.rolling(p[0]).std()
        s = pd.Series(np.nan, index=c.index); s[c < m - p[1] * sd] = 1; s[c >= m] = 0
        return s.ffill().fillna(0)
    if fam == "calm_trend":
        vol = c.pct_change().rolling(20).std() * np.sqrt(248)
        return ((c > c.rolling(p[0]).mean()) & (vol < vol.rolling(250, min_periods=60).median() * p[1])).astype(float)
    if fam == "turn_month":
        ym = c.index.to_period("M"); pos = pd.Series(range(len(c)), index=c.index)
        first = pos.groupby(ym).transform("min"); last = pos.groupby(ym).transform("max")
        return (((pos - first) < p[0]) | ((last - pos) < p[1])).astype(float)
    raise ValueError(fam)


def luck_check(r: pd.Series, pos: pd.Series, cost: float, n: int = 400, seed: int = 7) -> float:
    """Share of RANDOM timings (the same position pattern, circularly shifted) that do as well as the strategy.
    Small = the strategy's timing is hard to explain by luck. 1.0 = no better than random."""
    pos = pos.shift(1).fillna(0).to_numpy(); rr = r.to_numpy(); m = len(rr)
    if m < 100:
        return 1.0
    def sharpe(p):
        s = p * rr - np.abs(np.diff(p, prepend=0.0)) * cost
        sd = s.std()
        return s.mean() / sd if sd > 0 else 0.0
    base = sharpe(pos); rng = np.random.default_rng(seed)
    hits = sum(sharpe(np.roll(pos, int(rng.integers(20, m - 20)))) >= base for _ in range(n))
    return round((hits + 1) / (n + 1), 3)


def perf(r: pd.Series, pos: pd.Series, cost: float) -> tuple[float, float, float]:
    """(cagr, max drawdown, sharpe) of a daily position series traded next day."""
    pos = pos.shift(1).fillna(0)
    s = pos * r - pos.diff().abs().fillna(0) * cost
    n = max(len(s), 1)
    eq = (1 + s).cumprod()
    sd = s.std()
    return (float(eq.iloc[-1] ** (248 / n) - 1), float((eq / eq.cummax() - 1).min()),
            float(s.mean() / sd * np.sqrt(248)) if sd > 0 else 0.0)


def _curve(r: pd.Series, pos: pd.Series, cost: float, step: int = 5) -> list[float]:
    pos = pos.shift(1).fillna(0)
    eq = (1 + pos * r - pos.diff().abs().fillna(0) * cost).cumprod()
    return [round(float(x), 4) for x in (eq / eq.iloc[0]).iloc[::step]]


def _walk_forward(d: pd.DataFrame, fam: str, grid: list, cost: float) -> dict:
    """Walk-forward test of one strategy family on one market. Returns the result row (without the market name)."""
    r = d["close"].pct_change().fillna(0); n = len(d)
    cuts = [int(n * (0.4 + 0.15 * i)) for i in range(5)]
    oo = slice(cuts[0], cuts[-1])
    ones = pd.Series(1.0, index=d.index)
    bh = perf(r.iloc[oo], ones.iloc[oo], 0.0)
    full = pd.Series(0.0, index=d.index); ok = 0
    for a, b in zip(cuts[:-1], cuts[1:]):
        best = max(grid, key=lambda p: perf(r.iloc[:a], signal(fam, p, d).iloc[:a], cost)[2])
        blk = signal(fam, best, d).iloc[a:b]; full.iloc[a:b] = blk.values
        ok += perf(r.iloc[a:b], blk, cost)[2] > 0
    res = perf(r.iloc[oo], full.iloc[oo], cost)
    luck = luck_check(r.iloc[oo], full.iloc[oo], cost)
    passed = ok >= 3 and res[2] > bh[2] + 0.1 and luck <= 0.05
    why = ("passed" if passed else
           f"profitable in only {ok} of 4 unseen blocks" if ok < 3 else
           "does not beat buy & hold on risk-adjusted return" if res[2] <= bh[2] + 0.1 else
           f"could be luck: random timing does as well {luck * 100:.0f}% of the time")
    return {"strategy": fam, "label": LABELS[fam], "cagr": round(res[0] * 100, 1),
            "max_dd": round(res[1] * 100, 1), "sharpe": round(res[2], 2), "blocks_ok": int(ok),
            "bh_cagr": round(bh[0] * 100, 1), "bh_dd": round(bh[1] * 100, 1), "bh_sharpe": round(bh[2], 2),
            "luck": luck, "passed": bool(passed), "why": why,
            "_r": r.iloc[oo], "_pos": full.iloc[oo], "_ones": ones.iloc[oo]}


def index_lab(data: dict[str, pd.DataFrame], cost: float = COST_INDEX) -> dict:
    rows, curves, tests = [], {}, 0
    for name, d in data.items():
        d = d.copy(); d.index = d.index.normalize()
        for fam, grid in GRIDS.items():
            tests += 1
            row = _walk_forward(d, fam, grid, cost)
            r, pos, ones = row.pop("_r"), row.pop("_pos"), row.pop("_ones")
            if name not in curves:
                curves[name] = {"buy_hold": _curve(r, ones, 0.0)}
            if row["passed"]:
                curves[name][fam] = _curve(r, pos, cost)
            rows.append({"market": name, **row})
    npass = sum(x["passed"] for x in rows)
    return {"kind": "index", "version": LAB_VERSION, "tested": tests, "passed": npass, "rows": rows, "curves": curves,
            "period": [str(next(iter(data.values())).index[int(len(next(iter(data.values()))) * 0.4)].date()),
                       str(next(iter(data.values())).index[-1].date())],
            "warning": ("With %d strategies tested, a lone pass can still be luck. 'Luck' is the share of random timings that "
                        "do as well (lower is better, a pass needs 5%% or less). The paper autopilot must confirm it live." % tests)}


def stock_families_lab(data: dict[str, pd.DataFrame], cost: float = COST_STOCK, min_days: int = 1000) -> dict:
    """Every strategy family on every stock, walk-forward, delivery costs.

    With ~500 tests, about 5% pass by pure luck. So a family only counts if it passes on clearly MORE stocks
    than luck alone would give (binomial test, p <= 0.01). Single-stock passes are listed but not trusted."""
    from math import comb
    rows = []
    for sym, d in data.items():
        d = d[["open", "high", "low", "close"]].dropna().copy(); d.index = pd.DatetimeIndex(d.index).normalize()
        if len(d) < min_days:
            continue
        for fam, grid in GRIDS.items():
            row = _walk_forward(d, fam, grid, cost)
            for k in ("_r", "_pos", "_ones"):
                row.pop(k)
            rows.append({"market": sym, **row})
    fams = []
    for fam in GRIDS:
        fr = [x for x in rows if x["strategy"] == fam]
        n, k = len(fr), sum(x["passed"] for x in fr)
        if not n:
            continue
        p0 = 0.05                                                   # chance of a lucky pass per stock (upper bound)
        pval = sum(comb(n, i) * p0 ** i * (1 - p0) ** (n - i) for i in range(k, n + 1))
        beat = sum(x["sharpe"] > x["bh_sharpe"] for x in fr)
        fams.append({"strategy": fam, "label": LABELS[fam], "stocks": n, "passed_on": k,
                     "expected_by_luck": round(n * p0, 1), "p_value": round(pval, 4),
                     "beats_hold_on": beat, "median_sharpe": round(float(np.median([x["sharpe"] for x in fr])), 2),
                     "median_hold_sharpe": round(float(np.median([x["bh_sharpe"] for x in fr])), 2),
                     "passed": bool(k >= 2 and pval <= 0.01)})
    return {"kind": "stock_families", "version": LAB_VERSION, "stocks": len({x["market"] for x in rows}),
            "tested": len(rows), "single_passes": sum(x["passed"] for x in rows),
            "families": fams, "passed": sum(f["passed"] for f in fams), "rows": rows,
            "warning": ("SURVIVORSHIP BIAS: today's big stocks only, so buy & hold and every strategy look better than reality. "
                        "A family passes only if it works on more stocks than luck explains (p <= 1%).")}


def stock_momentum(closes: pd.DataFrame, top_n: int = 10, cost: float = COST_STOCK) -> dict:
    """Monthly rotation into the strongest stocks (12-1 month style). closes: columns = symbols, index = dates."""
    closes = closes.dropna(how="all").ffill()
    me = closes.groupby([closes.index.year, closes.index.month]).tail(1).index   # month-end dates
    rets = closes.pct_change().fillna(0)
    ew_all = rets.mean(axis=1)
    out = []
    for look in (3, 6, 9, 12):
        w_prev = pd.Series(0.0, index=closes.columns); daily = pd.Series(0.0, index=closes.index)
        for i, d0 in enumerate(me):
            if i < look + 1 or i + 1 >= len(me):
                continue
            mom = closes.loc[d0] / closes.loc[me[i - look]] - 1
            skip = closes.loc[d0] / closes.loc[me[i - 1]] - 1          # skip the latest month
            score = (mom - skip).dropna()
            if len(score) < top_n:
                continue
            w = pd.Series(0.0, index=closes.columns); w[score.nlargest(top_n).index] = 1.0 / top_n
            seg = rets.loc[(rets.index > d0) & (rets.index <= me[i + 1])]
            if seg.empty:
                continue
            turnover = (w - w_prev).abs().sum()
            daily.loc[seg.index] = seg.mul(w, axis=1).sum(axis=1)
            daily.loc[seg.index[0]] -= turnover * cost / 2 * 2
            w_prev = w
        active = daily[daily != 0]
        if len(active) < 250:
            continue
        a0 = active.index[0]; ew = ew_all.loc[a0:]
        half = len(active) // 2
        def st(s):
            eq = (1 + s).cumprod(); n = len(s)
            return (float(eq.iloc[-1] ** (248 / n) - 1), float((eq / eq.cummax() - 1).min()), float(s.mean() / s.std() * np.sqrt(248)))
        a, e = st(active), st(ew)
        a1, a2 = st(active.iloc[:half]), st(active.iloc[half:])
        out.append({"lookback_months": look, "cagr": round(a[0] * 100, 1), "max_dd": round(a[1] * 100, 1),
                    "sharpe": round(a[2], 2), "first_half_sharpe": round(a1[2], 2), "second_half_sharpe": round(a2[2], 2),
                    "ew_cagr": round(e[0] * 100, 1), "ew_dd": round(e[1] * 100, 1), "ew_sharpe": round(e[2], 2),
                    "passed": bool(a[2] > e[2] + 0.1 and a1[2] > 0 and a2[2] > 0),
                    "from": str(a0.date()), "to": str(active.index[-1].date()),
                    "curve": [round(float(x), 4) for x in (1 + active).cumprod().iloc[::10]],
                    "ew_curve": [round(float(x), 4) for x in (1 + ew.loc[a0:]).cumprod().iloc[::10]]})
    return {"kind": "stocks", "stocks": int(closes.shape[1]), "top_n": top_n, "rows": out,
            "passed": sum(x["passed"] for x in out), "tested": len(out),
            "warning": ("SURVIVORSHIP BIAS: this uses today's large stocks, so past results look better than they "
                        "really were (weak stocks that dropped out are missing). Real results would be lower.")}
