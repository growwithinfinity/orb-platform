"""Detailed statistics from a trade list."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _grp(df: pd.DataFrame, key) -> list[dict]:
    out = []
    for k, g in df.groupby(key):
        w = g[g.pnl > 0].pnl.sum()
        l = -g[g.pnl <= 0].pnl.sum()
        out.append({"key": str(k), "trades": int(len(g)), "pnl": round(float(g.pnl.sum()), 2),
                    "win_rate_pct": round(float((g.pnl > 0).mean() * 100), 1),
                    "profit_factor": round(float(w / l), 2) if l > 0 else None})
    return out


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"note": "no trades"}
    df = pd.DataFrame(trades)
    df["day"] = pd.to_datetime(df.entry_ts.str[:10])
    df["month"] = df.day.dt.strftime("%Y-%m")
    df["weekday"] = df.day.dt.day_name()
    daily = df.groupby("day").pnl.sum()
    sharpe = float(daily.mean() / daily.std() * np.sqrt(252)) if len(daily) > 2 and daily.std() > 0 else None
    pnl = df.pnl.values
    n = len(pnl)
    se = float(pnl.std(ddof=1) / np.sqrt(n)) if n > 2 else None
    t_stat = float(pnl.mean() / se) if se else None
    return {
        "sharpe_daily_annualised": None if sharpe is None else round(sharpe, 2),
        "avg_r": round(float(df.r.mean()), 3), "best_trade": round(float(pnl.max()), 2),
        "worst_trade": round(float(pnl.min()), 2),
        "t_stat_expectancy": None if t_stat is None else round(t_stat, 2),
        "significance_note": ("Not statistically distinguishable from luck (|t| < 2)."
                              if t_stat is None or abs(t_stat) < 2 else "Edge looks statistically real (|t| >= 2) - still verify out-of-sample."),
        "by_month": _grp(df, "month"), "by_weekday": _grp(df, "weekday"),
        "by_side": _grp(df, "side"), "by_exit": _grp(df, "reason"),
    }
