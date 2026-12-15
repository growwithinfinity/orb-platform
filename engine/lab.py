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
}
LABELS = {
    "trend_ma": "Own it while price is above its N-day average",
    "ma_cross": "Own it while fast average is above slow average",
    "donchian": "Breakout of N-day high, exit on M-day low",
    "momentum": "Own it while the N-day return is positive",
    "rsi_dip": "Buy sharp dips inside an uptrend",
    "gap_fade": "Buy after a big gap down, hold 1 day",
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
    raise ValueError(fam)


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


def index_lab(data: dict[str, pd.DataFrame], cost: float = COST_INDEX) -> dict:
    rows, curves, tests = [], {}, 0
    for name, d in data.items():
        d = d.copy(); d.index = d.index.normalize()
        r = d["close"].pct_change().fillna(0); n = len(d)
        cuts = [int(n * (0.4 + 0.15 * i)) for i in range(5)]
        oo = slice(cuts[0], cuts[-1])
        ones = pd.Series(1.0, index=d.index)
        bh = perf(r.iloc[oo], ones.iloc[oo], 0.0)
        curves[name] = {"buy_hold": _curve(r.iloc[oo], ones.iloc[oo], 0.0)}
        for fam, grid in GRIDS.items():
            tests += 1
            full = pd.Series(0.0, index=d.index); ok = 0; picks = []
            for a, b in zip(cuts[:-1], cuts[1:]):
                best = max(grid, key=lambda p: perf(r.iloc[:a], signal(fam, p, d).iloc[:a], cost)[2])
                picks.append(best)
                blk = signal(fam, best, d).iloc[a:b]; full.iloc[a:b] = blk.values
                ok += perf(r.iloc[a:b], blk, cost)[2] > 0
            res = perf(r.iloc[oo], full.iloc[oo], cost)
            passed = ok >= 3 and res[2] > bh[2] + 0.1
            why = ("passed" if passed else
                   f"profitable in only {ok} of 4 unseen blocks" if ok < 3 else "does not beat buy & hold on risk-adjusted return")
            rows.append({"market": name, "strategy": fam, "label": LABELS[fam], "cagr": round(res[0] * 100, 1),
                         "max_dd": round(res[1] * 100, 1), "sharpe": round(res[2], 2), "blocks_ok": int(ok),
                         "bh_cagr": round(bh[0] * 100, 1), "bh_dd": round(bh[1] * 100, 1), "bh_sharpe": round(bh[2], 2),
                         "passed": bool(passed), "why": why})
            if passed:
                curves[name][fam] = _curve(r.iloc[oo], full.iloc[oo], cost)
    npass = sum(x["passed"] for x in rows)
    return {"kind": "index", "tested": tests, "passed": npass, "rows": rows, "curves": curves,
            "period": [str(next(iter(data.values())).index[int(len(next(iter(data.values()))) * 0.4)].date()),
                       str(next(iter(data.values())).index[-1].date())],
            "warning": ("With %d strategies tested, about 1 pass by pure luck is normal. Treat a lone pass as a "
                        "candidate, not proof; the paper autopilot must confirm it live." % tests)}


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
