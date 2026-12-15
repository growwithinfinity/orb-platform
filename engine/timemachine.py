"""'Time Machine': probability tools. These are SIMULATIONS built from your own history, not predictions."""
from __future__ import annotations

from datetime import time

import numpy as np
import pandas as pd

from .data import bar_minutes


def trades_monte_carlo(trades: list[dict], capital: float, n_sims: int = 10000, horizon: int | None = None,
                       ruin_pct: float = 10.0, seed: int = 1) -> dict:
    """Resample your historical trades (with replacement) to see the RANGE of futures the same
    edge could produce. Wide range = result depends on luck, not skill."""
    if len(trades) < 20:
        raise ValueError("need at least 20 trades for a meaningful simulation")
    pnl = np.array([t["pnl"] for t in trades], dtype=float)
    k = int(horizon or len(pnl))
    rng = np.random.default_rng(seed)
    paths = rng.choice(pnl, size=(n_sims, k), replace=True).cumsum(axis=1)
    eq = capital + paths
    peak = np.maximum.accumulate(np.concatenate([np.full((n_sims, 1), capital), eq], axis=1), axis=1)[:, 1:]
    dd_pct = ((peak - eq) / peak * 100).max(axis=1)
    final = paths[:, -1]
    q = lambda a, p: round(float(np.percentile(a, p)), 2)
    sample = [[round(float(x), 2) for x in np.concatenate([[0], paths[i]])] for i in range(25)]
    return {
        "n_sims": n_sims, "horizon_trades": k, "based_on_trades": len(pnl),
        "final_pnl": {"p5": q(final, 5), "p25": q(final, 25), "median": q(final, 50), "p75": q(final, 75), "p95": q(final, 95)},
        "max_drawdown_pct": {"median": q(dd_pct, 50), "p95": q(dd_pct, 95)},
        "prob_loss_pct": round(float((final < 0).mean() * 100), 1),
        "prob_drawdown_over_pct": {"limit": ruin_pct, "prob": round(float((dd_pct >= ruin_pct).mean() * 100), 1)},
        "sample_paths": sample,
    }


def day_replay(df: pd.DataFrame, side: str, entry: float, sl: float, tp: float | None,
               entry_time: str = "10:00", exit_time: str = "14:30", n_boot: int = 10000, seed: int = 1) -> dict:
    """For a trade planned at `entry_time`: replay the rest of the day using EVERY historical day's price
    path from the same time slot (scaled to your entry). Reports how often target / stop / time-exit came first."""
    if side not in ("long", "short"):
        raise ValueError("side must be long or short")
    sign = 1 if side == "long" else -1
    if (entry - sl) * sign <= 0:
        raise ValueError("stop must be below entry for long / above entry for short")
    if tp is not None and (tp - entry) * sign <= 0:
        raise ValueError("target must be above entry for long / below entry for short")
    bm = bar_minutes(df)
    et = pd.Timestamp(f"2000-01-01 {entry_time}").time()
    xt = pd.Timestamp(f"2000-01-01 {exit_time}").time()
    days = []
    for _, g in df.groupby(df.index.normalize()):
        t = g.index.time
        after = g[(t >= et) & ((g.index + pd.Timedelta(minutes=bm)).time <= xt)]
        before = g[t < et]
        if len(after) == 0 or len(before) == 0 or after.index[0].time() != et:
            continue
        ref = before["close"].iloc[-1]
        days.append((after["high"].values / ref, after["low"].values / ref, after["close"].values / ref))
    n_days = len(days)
    if n_days < 20:
        raise ValueError(f"only {n_days} usable historical days; need at least 20")
    width = min(len(d[0]) for d in days)
    outcomes = np.zeros(n_days, dtype=int)          # 0 time/open, 1 target, 2 stop
    ret = np.zeros(n_days)
    fan = []                                        # price paths (points from entry), cut at the exit
    worst_r = 0.0
    risk0 = abs(entry - sl)
    for i, (hr, lr, cr) in enumerate(days):
        H, L, C = entry * hr[:width], entry * lr[:width], entry * cr[:width]
        res, exit_px, end = 0, C[-1], width
        for j in range(width):
            hit_sl = (L[j] <= sl) if side == "long" else (H[j] >= sl)
            hit_tp = tp is not None and ((H[j] >= tp) if side == "long" else (L[j] <= tp))
            if hit_sl:
                res, exit_px, end = 2, sl, j + 1
                break
            if hit_tp:
                res, exit_px, end = 1, tp, j + 1
                break
        outcomes[i], ret[i] = res, (exit_px - entry) * sign
        path = [0.0] + [round(float((c - entry) * sign), 2) for c in C[:end]]
        path[-1] = round(float((exit_px - entry) * sign), 2)
        fan.append({"o": int(res), "p": path})
    rng = np.random.default_rng(seed)
    boot = rng.choice(outcomes, size=(n_boot, n_days), replace=True)
    def stat(code):
        p = (boot == code).mean(axis=1) * 100
        return {"pct": round(float((outcomes == code).mean() * 100), 1),
                "ci95": [round(float(np.percentile(p, 2.5)), 1), round(float(np.percentile(p, 97.5)), 1)]}
    risk = abs(entry - sl)
    worst_r = round(float(ret.min() / risk), 2)
    avg_r = float(ret.mean() / risk)
    if avg_r > 0.1:
        verdict, why = "TRADE", "Past days gave a positive average result after counting stops. Still check costs and size small."
    elif avg_r > 0:
        verdict, why = "WEAK", "Edge is barely positive; costs/slippage can erase it. Treat as SKIP unless you have another reason."
    else:
        verdict, why = "SKIP", "Stop came first about as often as (or more than) the target paid for. No edge in this setup."
    step = max(1, n_days // 150)
    try:
        simulated = bar_monte_carlo(df, side, entry, sl, tp, entry_time, exit_time)
    except ValueError:
        simulated = None
    return {"simulated": simulated, "fan": fan[::step][:150], "worst_r": worst_r, "verdict": verdict, "verdict_why": why,
            "risk_points": round(risk, 2), "target_points": None if tp is None else round(abs(tp - entry), 2),
            "historical_days_used": n_days, "bars_simulated": int(width),
            "target_first": stat(1), "stop_first": stat(2), "open_at_close": stat(0),
            "avg_points": round(float(ret.mean()), 2), "avg_r": round(float(ret.mean() / risk), 3),
            "note": "Replays real past days from the same time slot. Same-bar SL/target ties count as stop. "
                    "Past days are not the future; ci95 shows how unsure the estimate is."}


def bar_monte_carlo(df: pd.DataFrame, side: str, entry: float, sl: float, tp: float | None,
                    entry_time: str = "10:00", exit_time: str = "14:30", n_sims: int = 10000,
                    window: int = 2, seed: int = 19) -> dict:
    """Simulate the rest of the session `n_sims` times. Each future bar is drawn from a real past bar at about the
    same time of day (open/high/low/close as ratios to the previous close), chained from your entry price.
    Same-bar stop+target counts as a stop. Gaps through the stop are not modelled (stop assumed filled)."""
    sign = 1 if side == "long" else -1
    if (entry - sl) * sign <= 0 or (tp is not None and (tp - entry) * sign <= 0):
        raise ValueError("stop/target on the wrong side of entry")
    bm = bar_minutes(df)
    et = pd.Timestamp(f"2000-01-01 {entry_time}").time()
    xt = pd.Timestamp(f"2000-01-01 {exit_time}").time()
    groups = [g for _, g in df.groupby(df.index.normalize())]
    nb = max(len(g) for g in groups)
    full = [g for g in groups if len(g) == nb]
    if len(full) < 20:
        raise ValueError(f"only {len(full)} complete sessions; need at least 20")
    times = [t for t in full[0].index.time]
    ends = [(i + pd.Timedelta(minutes=bm)).time() for i in full[0].index]
    if et not in times:
        raise ValueError("entry time does not match a bar start")
    start = times.index(et)
    end = max(i for i, e in enumerate(ends) if e <= xt) + 1
    if start < 1 or end <= start:
        raise ValueError("entry time must be after the first bar and before the exit time")
    H, L, C = (np.ones((len(full), nb)) for _ in range(3))
    for d, g in enumerate(full):
        pc = g["close"].shift().values
        H[d, 1:], L[d, 1:], C[d, 1:] = (g["high"].values / pc)[1:], (g["low"].values / pc)[1:], (g["close"].values / pc)[1:]
    rng = np.random.default_rng(seed)
    steps = np.arange(start, end)
    S = len(steps)
    slots = np.clip(steps[None, :] + rng.integers(-window, window + 1, (n_sims, S)), 1, nb - 1)
    day = rng.integers(0, len(full), (n_sims, S))
    P = entry * np.cumprod(C[day, slots], axis=1)
    prev = np.concatenate([np.full((n_sims, 1), entry), P[:, :-1]], axis=1)
    hi, lo = prev * H[day, slots], prev * L[day, slots]
    stop_hit = (lo <= sl) if sign > 0 else (hi >= sl)
    tgt_hit = np.zeros_like(stop_hit) if tp is None else ((hi >= tp) if sign > 0 else (lo <= tp))
    fs = np.where(stop_hit.any(1), stop_hit.argmax(1), S)
    ft = np.where(tgt_hit.any(1), tgt_hit.argmax(1), S)
    is_stop, is_tgt = (fs < S) & (fs <= ft), (ft < fs)
    risk = abs(entry - sl)
    rr = 0.0 if tp is None else abs(tp - entry) / risk
    final = P[:, -1]
    R = np.where(is_tgt, rr, np.where(is_stop, -1.0, (final - entry) * sign / risk))
    green = is_tgt | (~is_stop & ~is_tgt & ((final - entry) * sign > 0))
    return {"sims": n_sims, "bars_left": int(S), "pool_days": len(full),
            "p_target": round(float(is_tgt.mean()), 4), "p_stop": round(float(is_stop.mean()), 4),
            "p_neither": round(float((~is_stop & ~is_tgt).mean()), 4), "p_green": round(float(green.mean()), 4),
            "avg_r": round(float(R.mean()), 3), "r_at_target": round(rr, 2),
            "close_p5": round(float(np.percentile(final, 5)), 2), "close_median": round(float(np.percentile(final, 50)), 2),
            "close_p95": round(float(np.percentile(final, 95)), 2), "seed": seed,
            "note": "Simulation: bars are resampled from real past bars at similar times of day. It is not a prediction."}
