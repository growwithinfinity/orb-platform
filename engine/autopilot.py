"""Paper autopilot: follows ONLY strategies that passed the Strategy Lab, with fake money, real prices.

Rules (nothing here can place a real order):
  * the signal is computed on a day's CLOSE and traded at the NEXT day's OPEN (no look-ahead)
  * it starts flat on the enrol date, so every result is genuinely forward (never back-filled)
  * costs are charged on every change of position
  * a kill switch pauses it if paper drawdown reaches the limit
"""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

from engine import lab, storage

IST = ZoneInfo("Asia/Kolkata")
FILE = "autopilot.json"
COST = lab.COST_INDEX
SYMS = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK"}


def load() -> dict:
    return storage.load(FILE, {"capital": 1_000_000, "kill_dd_pct": 15.0, "strategies": [], "paused": False,
                               "log": []})


def _best_params(fam: str, d: pd.DataFrame) -> tuple:
    r = d["close"].pct_change().fillna(0)
    return max(lab.GRIDS[fam], key=lambda p: lab.perf(r, lab.signal(fam, p, d), COST)[2])


def completed(d: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Drop today's still-forming candle (before 15:45 IST)."""
    now = now or datetime.now(IST)
    d = d.copy(); d.index = pd.DatetimeIndex(d.index).tz_localize(None).normalize()   # keep the local (IST) date
    if now.date() in set(d.index.date) and (now.time() < time(15, 45) or now.weekday() >= 5):
        d = d[d.index.date < now.date()]
    return d


def enroll(passed_rows: list[dict], fetch, capital: float | None = None) -> dict:
    """Start following every strategy that passed the lab. fetch(symbol)->daily DataFrame."""
    st = load()
    if capital:
        st["capital"] = float(capital)
    have = {(s["market"], s["strategy"]) for s in st["strategies"]}
    for row in passed_rows:
        key = (row["market"], row["strategy"])
        if key in have or not row.get("passed"):
            continue
        d = completed(fetch(SYMS[row["market"]]))
        params = _best_params(row["strategy"], d)
        st["strategies"].append({
            "market": row["market"], "strategy": row["strategy"], "label": row["label"], "params": list(params),
            "start": str(d.index[-1].date()), "last": str(d.index[-1].date()), "pos": 0, "entry": None,
            "equity": st["capital"], "bh_equity": st["capital"], "curve": [], "trades": [], "peak": st["capital"],
            "paused": False})
    storage.save(FILE, st)
    return st


def advance(s: dict, d: pd.DataFrame, cost: float = COST) -> int:
    """Replay every completed day after s['last']. Returns number of days processed. Idempotent."""
    sig = lab.signal(s["strategy"], tuple(s["params"]), d)
    days = [t for t in d.index if str(t.date()) > s["last"]]
    for t in days:
        i = d.index.get_loc(t)
        if i == 0:
            continue
        o, c, pc = float(d["open"].iloc[i]), float(d["close"].iloc[i]), float(d["close"].iloc[i - 1])
        want = 0 if s["paused"] else int(sig.iloc[i - 1])          # decided at yesterday's close
        had = s["pos"]
        if had and want:
            ret = c / pc - 1
        elif had and not want:
            ret = o / pc - 1 - cost
            s["trades"].append({"date": str(t.date()), "side": "SELL", "price": round(o, 2),
                                "pnl_pct": round((o / s["entry"] - 1 - cost) * 100, 2)})
            s["entry"] = None
        elif want and not had:
            ret = c / o - 1 - cost
            s["trades"].append({"date": str(t.date()), "side": "BUY", "price": round(o, 2)})
            s["entry"] = o
        else:
            ret = 0.0
        s["pos"] = want
        s["equity"] *= 1 + ret
        s["bh_equity"] *= c / pc
        s["peak"] = max(s["peak"], s["equity"])
        s["last"] = str(t.date())
        s["curve"].append([s["last"], round(s["equity"], 2), round(s["bh_equity"], 2)])
    dd = (1 - s["equity"] / s["peak"]) * 100
    return len(days)


def today_view(s: dict, d: pd.DataFrame) -> dict:
    sig = lab.signal(s["strategy"], tuple(s["params"]), d)
    want = int(sig.iloc[-1])
    if s["paused"]:
        act, why = "PAUSED", "Kill switch hit. Autopilot is paused until you reset it."
    elif want and s["pos"]:
        act, why = "HOLD", "Signal still says own it."
    elif want:
        act, why = "BUY at next open", "Signal turned on at the last close."
    elif s["pos"]:
        act, why = "SELL at next open", "Signal turned off at the last close."
    else:
        act, why = "STAY FLAT", "Signal is off. No position."
    return {"action": act, "why": why, "signal_date": str(d.index[-1].date()), "close": round(float(d["close"].iloc[-1]), 2)}


def run(fetch, now: datetime | None = None) -> dict:
    st = load(); msgs = []; st["alerts_to_send"] = []
    for s in st["strategies"]:
        d = completed(fetch(SYMS[s["market"]]), now)
        n = advance(s, d)
        dd = (1 - s["equity"] / s["peak"]) * 100
        if dd >= st["kill_dd_pct"] and not s["paused"]:
            s["paused"] = True; msgs.append(f"{s['market']} {s['strategy']}: kill switch at {dd:.1f}% drawdown")
            st["alerts_to_send"].append(f"Autopilot PAUSED: {s['market']} {s['strategy']} lost {dd:.1f}% on paper (kill switch).")
        s["view"] = today_view(s, d)
        key = f"{s['view']['signal_date']}:{s['view']['action']}"
        if s.get("last_alert_key") != key and (s.get("last_alert_key") or s["view"]["action"] != "STAY FLAT"):
            st["alerts_to_send"].append(
                f"Autopilot (PAPER money): {s['market']} {s['strategy']} says {s['view']['action'].upper()}. "
                f"{s['market']} closed {s['view']['close']} on {s['view']['signal_date']}. No real order is placed.")
        s["last_alert_key"] = key
        s["days_followed"] = len(s["curve"])
        s["drawdown_pct"] = round(dd, 2)
        s["return_pct"] = round((s["equity"] / st["capital"] - 1) * 100, 2)
        s["bh_return_pct"] = round((s["bh_equity"] / st["capital"] - 1) * 100, 2)
        if n:
            msgs.append(f"{s['market']}: processed {n} new day(s)")
    st["last_run"] = (now or datetime.now(IST)).isoformat(timespec="seconds")
    st["log"] = (st.get("log", []) + msgs)[-50:]
    to_send = st.pop("alerts_to_send", [])
    storage.save(FILE, st)
    st["alerts_to_send"] = to_send
    return st


def reset() -> dict:
    storage.save(FILE, {"capital": 1_000_000, "kill_dd_pct": 15.0, "strategies": [], "paused": False, "log": []})
    return load()
