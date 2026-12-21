"""Options Lab: honest end-of-day tests of simple NIFTY weekly option strategies on REAL NSE prices.

How a trade works
  * Enter at the CLOSE, k trading days before a weekly expiry, at real NSE closing prices (bhavcopy).
  * Hold to expiry. Settle at intrinsic value using the NIFTY close on expiry day (NSE's settlement rule).
  * Costs: slippage per leg, brokerage, exchange fee, STT on sold premium, STT on exercised ITM long legs, GST, stamp.

Return per trade = profit / capital the trade ties up (results assume the same size every trade, no reinvesting):
  * defined-risk trades (iron condor, iron fly): capital = maximum possible loss (exact).
  * naked short trades (straddle, strangle): capital = approx. broker margin (MARGIN_PCT of NIFTY). APPROXIMATE.
  * long straddle: capital = premium paid (you can lose all of it).

Validation is the same idea as the index Lab: walk-forward (settings picked only on the past), profitable in >= 3 of 4
unseen blocks, beats just holding NIFTY on risk-adjusted return, and a t-stat >= T_MIN so luck is unlikely.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MARGIN_PCT = 0.12          # rough SPAN+exposure margin for a naked NIFTY short straddle/strangle, as share of NIFTY value
SLIP = 1.0                 # points lost per leg to the bid-ask spread (conservative for liquid NIFTY strikes)
BROKERAGE = 20.0           # rupees per order (one order per leg; expiring legs need no exit order)
LOT = 65                   # NIFTY lot size used to turn rupee charges into points
STT_SELL = 0.001           # 0.1% of premium on the sell side
STT_EXERCISE = 0.00125     # 0.125% of intrinsic value on long legs that expire in the money
EXCH = 0.0003503           # NSE transaction charge on premium
GST = 0.18                 # on brokerage + exchange charge
STAMP = 0.00003            # on the buy side
T_MIN = 2.5                # t-stat needed (stricter than 2 because several families are tried)

FAMILIES = {
    # name: (label, grid of (k_days_before_expiry, width_pct, wing_pct))
    "short_straddle": ("Sell ATM call + ATM put, hold to expiry (unlimited risk)",
                       [(k, 0, 0) for k in (1, 2, 4)]),
    "short_strangle": ("Sell OTM call + OTM put, hold to expiry (unlimited risk)",
                       [(k, w, 0) for k in (1, 2, 4) for w in (1.0, 2.0)]),
    "iron_condor":    ("Sell OTM call + put, buy further-OTM wings (risk is capped)",
                       [(k, w, g) for k in (1, 2, 4) for w in (1.0, 2.0) for g in (1.0, 2.0)]),
    "iron_fly":       ("Sell ATM call + put, buy OTM wings (risk is capped)",
                       [(k, 0, g) for k in (1, 2, 4) for g in (1.0, 2.0)]),
    "long_straddle":  ("Buy ATM call + ATM put, hold to expiry (bet on a big move)",
                       [(k, 0, 0) for k in (1, 2, 4)]),
}


def needed_dates(trading_days: pd.DatetimeIndex, expiries, ks=(1, 2, 4)) -> list[pd.Timestamp]:
    """Entry days the Lab needs NSE files for."""
    td = pd.DatetimeIndex(trading_days)
    out = set()
    for e in expiries:
        i = td.searchsorted(pd.Timestamp(e))
        if i >= len(td) or td[i] != pd.Timestamp(e):
            continue
        for k in ks:
            if i - k >= 0:
                out.add(td[i - k])
    return sorted(out)


def _pick(chain: pd.DataFrame, typ: str, target: float, tol: float = 100.0):
    c = chain[chain["type"] == typ]
    if c.empty:
        return None
    j = (c["strike"] - target).abs().idxmin()
    row = c.loc[j]
    return None if abs(row["strike"] - target) > tol else (float(row["strike"]), float(row["close"]))


def _legs(fam: str, chain: pd.DataFrame, spot: float, w: float, g: float):
    """List of (sign, type, strike, price). sign -1 = sold, +1 = bought."""
    atm = round(spot / 50) * 50
    if fam in ("short_straddle", "long_straddle", "iron_fly"):
        c, p = _pick(chain, "CE", atm, 25), _pick(chain, "PE", atm, 25)
        if not c or not p or c[0] != p[0]:
            return None
        s = 1 if fam == "long_straddle" else -1
        legs = [(s, "CE", *c), (s, "PE", *p)]
        if fam == "iron_fly":
            cw, pw = _pick(chain, "CE", c[0] + spot * g / 100), _pick(chain, "PE", p[0] - spot * g / 100)
            if not cw or not pw or cw[0] <= c[0] or pw[0] >= p[0]:
                return None
            legs += [(1, "CE", *cw), (1, "PE", *pw)]
        return legs
    c, p = _pick(chain, "CE", spot * (1 + w / 100)), _pick(chain, "PE", spot * (1 - w / 100))
    if not c or not p or c[0] <= atm - 1 or p[0] >= atm + 1:
        return None
    legs = [(-1, "CE", *c), (-1, "PE", *p)]
    if fam == "iron_condor":
        cw, pw = _pick(chain, "CE", c[0] + spot * g / 100), _pick(chain, "PE", p[0] - spot * g / 100)
        if not cw or not pw or cw[0] <= c[0] or pw[0] >= p[0]:
            return None
        legs += [(1, "CE", *cw), (1, "PE", *pw)]
    return legs


def _intrinsic(typ: str, strike: float, settle: float) -> float:
    return max(settle - strike, 0.0) if typ == "CE" else max(strike - settle, 0.0)


def trade(fam: str, chain: pd.DataFrame, spot: float, settle: float, w: float, g: float) -> dict | None:
    legs = _legs(fam, chain, spot, w, g)
    if not legs:
        return None
    gross, cost = 0.0, 0.0
    for sign, typ, k, px in legs:
        fill = px + SLIP if sign > 0 else max(px - SLIP, 0.05)
        iv = _intrinsic(typ, k, settle)
        gross += sign * (iv - fill)
        fees = BROKERAGE / LOT + fill * EXCH
        cost += fees * (1 + GST) + (fill * STT_SELL if sign < 0 else fill * STAMP)
        if sign > 0 and iv > 0:
            cost += iv * STT_EXERCISE
    credit = -sum(s * (px + SLIP if s > 0 else max(px - SLIP, 0.05)) for s, _, _, px in legs)
    if fam in ("iron_condor", "iron_fly"):
        ce = sorted(k for _, t, k, _ in legs if t == "CE"); pe = sorted(k for _, t, k, _ in legs if t == "PE")
        width = max(ce[-1] - ce[0], pe[-1] - pe[0])
        capital = max(width - credit, 1.0)
    elif fam == "long_straddle":
        capital = max(-credit, 1.0)
    else:
        capital = spot * MARGIN_PCT
    pnl = gross - cost
    return {"pnl_pts": round(pnl, 2), "ret": pnl / capital, "capital_pts": round(capital, 1), "credit": round(credit, 2),
            "strikes": [k for _, _, k, _ in legs], "cost_pts": round(cost, 2)}


def all_trades(fam: str, p: tuple, idx: pd.DataFrame, chains: dict, expiries) -> pd.DataFrame:
    k, w, g = p
    td = idx.index; out = []
    exps = sorted(pd.Timestamp(e) for e in expiries)
    for prev, e in zip([None] + exps[:-1], exps):
        i = td.searchsorted(e)
        if i >= len(td) or td[i] != e or i - k < 0:
            continue
        d0 = td[i - k]
        if prev is not None and d0 <= prev:            # would overlap the previous week's trade
            continue
        ch = chains.get(d0)
        if ch is None:
            continue
        ch = ch[ch["expiry"] == e]
        t = trade(fam, ch, float(idx["close"].iloc[i - k]), float(idx["close"].iloc[i]), w, g)
        if t:
            out.append({"entry": d0, "expiry": e, **t})
    return pd.DataFrame(out)


def _stats(r: pd.Series, per_year: float) -> tuple[float, float, float, float]:
    """(average yearly return, max drawdown, sharpe, t-stat) of per-trade returns, trading a FIXED size every time
    (same capital each trade, profits not reinvested). Drawdown below -100% means you would lose more than that capital."""
    if len(r) < 2 or r.std() == 0:
        return 0.0, 0.0, 0.0, 0.0
    eq = 1 + r.cumsum()
    return (float(r.mean() * per_year), float((eq - eq.cummax()).min() / 1.0),
            float(r.mean() / r.std() * np.sqrt(per_year)), float(r.mean() / r.std() * np.sqrt(len(r))))


def options_lab(idx: pd.DataFrame, chains: dict, expiries) -> dict:
    idx = idx.copy(); idx.index = pd.DatetimeIndex(idx.index).normalize()
    rows, curves = [], {}
    for fam, (label, grid) in FAMILIES.items():
        trades = {p: all_trades(fam, p, idx, chains, expiries) for p in grid}
        allx = sorted({e for t in trades.values() if len(t) for e in t["expiry"]})
        if len(allx) < 60:
            continue
        n = len(allx); cuts = [int(n * (0.4 + 0.15 * i)) for i in range(5)]; cuts[-1] = n
        per_year = n / ((allx[-1] - allx[0]).days / 365.25)
        series = {p: (t.set_index("expiry")["ret"] if len(t) else pd.Series(dtype=float)) for p, t in trades.items()}
        picked, ok, picks = [], 0, []
        for a, b in zip(cuts[:-1], cuts[1:]):
            past, blk = allx[:a], allx[a:b]
            best = max(grid, key=lambda p: _stats(series[p].reindex(past).dropna(), per_year)[2])
            picks.append(list(best))
            seg = series[best].reindex(blk).dropna(); picked.append(seg)
            ok += seg.sum() > 0
        oos = pd.concat(picked).sort_index()
        res = _stats(oos, per_year)
        d0, d1 = allx[cuts[0]], allx[-1]
        nifty = idx["close"].loc[d0:d1].pct_change().dropna()
        bh_sharpe = float(nifty.mean() / nifty.std() * np.sqrt(248))
        bh_ret = float((idx["close"].loc[d1] / idx["close"].loc[d0]) ** (365.25 / max((d1 - d0).days, 1)) - 1)
        worst = float(oos.min())
        passed = ok >= 3 and res[2] > bh_sharpe + 0.1 and res[3] >= T_MIN
        why = ("passed" if passed else
               f"profitable in only {ok} of 4 unseen blocks" if ok < 3 else
               "does not beat just holding NIFTY on risk-adjusted return" if res[2] <= bh_sharpe + 0.1 else
               f"could be luck (t-stat {res[3]:.1f}, needs {T_MIN})")
        chosen = pd.concat([trades[tuple(p)].set_index("expiry").reindex(allx[a:b]).dropna(subset=["pnl_pts"])
                            for p, a, b in zip(picks, cuts[:-1], cuts[1:])])
        pts = chosen["pnl_pts"]; eqp = pts.cumsum()
        yearly_lot = float(pts.mean()) * per_year * LOT
        dd_lot = float((eqp - eqp.cummax()).min()) * LOT
        cap_lot = float(chosen["capital_pts"].median()) * LOT
        rows.append({"strategy": fam, "label": label, "trades": int(len(oos)), "win_rate": round(float((oos > 0).mean()) * 100, 1),
                     "yearly_pnl_per_lot": round(yearly_lot), "max_dd_per_lot": round(dd_lot), "capital_per_lot": round(cap_lot),
                     "return_on_capital": round(yearly_lot / cap_lot * 100, 1), "sharpe": round(res[2], 2),
                     "t_stat": round(res[3], 2), "blocks_ok": int(ok), "worst_trade": round(worst * 100, 1),
                     "avg_pnl_per_lot": round(float(pts.mean()) * LOT), "worst_pnl_per_lot": round(float(pts.min()) * LOT),
                     "bh_return": round(bh_ret * 100, 1), "bh_sharpe": round(bh_sharpe, 2),
                     "settings_used": picks, "passed": bool(passed), "why": why,
                     "from": str(d0.date()), "to": str(d1.date())})
        curves[fam] = [round(float(x), 4) for x in 1 + oos.cumsum()]
    return {"kind": "options", "tested": len(rows), "passed": sum(r["passed"] for r in rows), "rows": rows,
            "curves": curves,
            "warning": ("End-of-day test: real NSE closing prices, held to expiry. It cannot see intraday stop-losses, "
                        "margin calls or gap risk inside the day. Naked-short capital uses an APPROXIMATE margin of "
                        f"{int(MARGIN_PCT * 100)}% of NIFTY. Per-lot rupees use today's lot size ({LOT}).")}


# ---------------- data preparation (download once, then cached in data/nse_fo) ----------------
PROGRESS = {"running": False, "done": 0, "need": 0, "stage": "", "error": ""}


def _expiries(idx: pd.DataFrame, start: str = "2019-03-01") -> list[pd.Timestamp]:
    from engine import nse_fo
    td = [d for d in idx.index if d >= pd.Timestamp(start)]
    sample = td[::7]
    PROGRESS.update(stage="finding expiry dates", need=len(sample), done=0)
    got = nse_fo.days(sample, log=None, on_step=lambda i: PROGRESS.update(done=i))
    seen = {pd.Timestamp(e) for x in got.values() for e in x["expiry"].unique()}
    return sorted(e for e in seen if e <= idx.index[-1])


def prepare(idx: pd.DataFrame) -> tuple[dict, list]:
    """Downloads (first time ~20-30 min, later only new days) and returns (chains, expiries)."""
    from engine import nse_fo
    idx = idx.copy(); idx.index = pd.DatetimeIndex(idx.index).normalize()
    exps = _expiries(idx)
    need = needed_dates(idx.index, exps)
    PROGRESS.update(stage="downloading option prices", need=len(need), done=0)
    chains = nse_fo.days(need, log=None, on_step=lambda i: PROGRESS.update(done=i))
    return chains, exps


def run_in_background(idx_loader, on_done) -> dict:
    """Starts prepare + options_lab in a thread (one at a time). Returns the progress dict."""
    import threading
    if PROGRESS["running"]:
        return dict(PROGRESS)

    def work():
        try:
            idx = idx_loader()
            chains, exps = prepare(idx)
            PROGRESS["stage"] = "testing strategies"
            on_done(options_lab(idx, chains, exps))
            PROGRESS["stage"] = "finished"
        except Exception as e:                                    # shown in the dashboard
            PROGRESS["error"] = str(e)
        finally:
            PROGRESS["running"] = False

    PROGRESS.update(running=True, error="", stage="starting", done=0, need=0)
    threading.Thread(target=work, daemon=True).start()
    return dict(PROGRESS)
