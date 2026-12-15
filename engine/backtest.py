"""Backtester: replays bars through the Executor (strategy + risk gate) and computes statistics."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .common import trade_pnl  # noqa: F401  (re-exported for older imports)
from .data import bar_minutes
from .executor import Executor
from .risk import RiskConfig
from .strategy import ORBConfig


def run_backtest(df: pd.DataFrame, cfg: ORBConfig, capital: float = 1_000_000.0,
                 risk: RiskConfig | None = None) -> dict:
    risk = risk or RiskConfig()
    ex = Executor(cfg, risk, bar_minutes(df), capital)
    last = None
    for ts, o, h, l, c in zip(df.index, df["open"], df["high"], df["low"], df["close"]):
        ex.on_bar(ts.to_pydatetime(), o, h, l, c)
        last = (ts, c)
    if last is not None:
        ex.finish(last[0].to_pydatetime(), last[1])
    return {
        "config": cfg.to_dict(), "risk": risk.to_dict(),
        "bars": int(len(df)), "days": int(df.index.normalize().nunique()),
        "period": [df.index[0].isoformat(), df.index[-1].isoformat()],
        "metrics": compute_metrics(ex.trades, capital, len(ex.blocked)),
        "blocked": ex.blocked, "halted": ex.halt_reason or None,
        "equity": equity_curve(ex.trades, capital), "trades": ex.trades,
    }


def equity_curve(trades: list[dict], capital: float) -> list[dict]:
    eq, pts = capital, [{"t": None, "equity": capital}]
    for t in trades:
        eq += t["pnl"]
        pts.append({"t": t["exit_ts"], "equity": round(eq, 2)})
    return pts


def compute_metrics(trades: list[dict], capital: float, blocked: int = 0) -> dict:
    if not trades:
        return {"trades": 0, "blocked": blocked, "note": "no trades taken"}
    pnl = np.array([t["pnl"] for t in trades])
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    eq = capital + np.cumsum(pnl)
    peak = np.maximum.accumulate(np.concatenate([[capital], eq]))[1:]
    dd = peak - eq
    gross_win, gross_loss = wins.sum(), -losses.sum()
    r = np.array([t.get("r", 0.0) for t in trades])
    return {
        "trades": int(len(pnl)), "blocked": blocked,
        "total_pnl": round(float(pnl.sum()), 2),
        "return_pct": round(float(pnl.sum() / capital * 100), 2),
        "win_rate_pct": round(float(len(wins) / len(pnl) * 100), 2),
        "profit_factor": round(float(gross_win / gross_loss), 3) if gross_loss > 0 else None,
        "max_drawdown": round(float(dd.max()), 2),
        "max_drawdown_pct": round(float((dd / peak).max() * 100), 2),
        "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "expectancy": round(float(pnl.mean()), 2),
        "avg_r": round(float(r.mean()), 3),
        "total_costs": round(float(sum(t["cost"] for t in trades)), 2),
        "gross_before_costs": round(float(sum(t["gross"] for t in trades)), 2),
        "longest_losing_streak": _longest_streak(pnl <= 0),
        "exits": {k: int(sum(1 for t in trades if t["reason"] == k)) for k in sorted({t["reason"] for t in trades})},
    }


def _longest_streak(mask) -> int:
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best
