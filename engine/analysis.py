"""Parameter comparison and out-of-sample (walk-forward style) checks."""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from .backtest import run_backtest
from .risk import RiskConfig
from .strategy import ORBConfig


def _row(label: str, r: dict) -> dict:
    m = r["metrics"]
    return {"label": label, "trades": m.get("trades", 0), "pnl": m.get("total_pnl", 0), "win_rate_pct": m.get("win_rate_pct"),
            "profit_factor": m.get("profit_factor"), "max_drawdown": m.get("max_drawdown"),
            "costs": m.get("total_costs"), "avg_r": m.get("avg_r")}


def compare(df: pd.DataFrame, cfg: ORBConfig, risk: RiskConfig, capital: float) -> list[dict]:
    rows = []
    for mode in ("range", "points", "percent"):
        for rr in (1.0, 1.5, 2.0, 3.0):
            c = replace(cfg, sl_mode=mode, rr=rr, use_target=True)
            rows.append(_row(f"SL={mode}  target={rr}R", run_backtest(df, c, capital, risk)))
        c = replace(cfg, sl_mode=mode, use_target=False)
        rows.append(_row(f"SL={mode}  no target (time exit)", run_backtest(df, c, capital, risk)))
    return rows


def out_of_sample(df: pd.DataFrame, cfg: ORBConfig, risk: RiskConfig, capital: float, train_frac: float = 0.7) -> dict:
    days = sorted(df.index.normalize().unique())
    if len(days) < 30:
        raise ValueError("need at least 30 days for a train/test split")
    cut = days[int(len(days) * train_frac)]
    a, b = df[df.index.normalize() < cut], df[df.index.normalize() >= cut]
    ra, rb = run_backtest(a, cfg, capital, risk), run_backtest(b, cfg, capital, risk)
    return {"split_date": str(cut.date()), "train": {"days": ra["days"], **ra["metrics"]},
            "test": {"days": rb["days"], **rb["metrics"]},
            "note": "Pick settings on TRAIN only, then look at TEST once. If TEST is much worse, the settings were curve-fitted."}
