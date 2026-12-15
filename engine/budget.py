"""Daily budget guard: tells you when to stop for the day. Advice only; the risk gate enforces limits in trading."""
from __future__ import annotations

from datetime import date

from . import journal, storage

FILE = "budget.json"
DEFAULTS = {"capital": 100000.0, "max_loss_per_day": 2000.0, "max_loss_per_trade": 1000.0, "max_trades_per_day": 3}


def get_settings() -> dict:
    return {**DEFAULTS, **storage.load(FILE, {})}


def set_settings(body: dict) -> dict:
    cur = get_settings()
    for k in DEFAULTS:
        if k in body and body[k] not in (None, ""):
            v = float(body[k])
            if v < 0:
                raise ValueError(f"{k} cannot be negative")
            cur[k] = int(v) if k == "max_trades_per_day" else v
    storage.save(FILE, cur)
    return cur


def status(day: str | None = None, extra_pnl: float = 0.0) -> dict:
    s = get_settings()
    day = day or date.today().isoformat()
    rows = [r for r in journal.list_entries() if str(r.get("entry_ts", ""))[:10] == day]
    pnl = sum(float(r.get("pnl", 0)) for r in rows) + extra_pnl
    n = len(rows)
    used = max(0.0, -pnl) / s["max_loss_per_day"] * 100 if s["max_loss_per_day"] else 0.0
    if used >= 100 or n >= s["max_trades_per_day"]:
        state, msg = "STOP", "Daily limit reached. Stop trading for today."
    elif used >= 70:
        state, msg = "WARN", "More than 70% of today's loss budget is used. Trade smaller or stop."
    else:
        state, msg = "OK", "Within today's budget."
    return {"day": day, "settings": s, "today_pnl": round(pnl, 2), "trades_today": n,
            "loss_budget_used_pct": round(used, 1), "state": state, "message": msg,
            "risk_per_trade_pct_of_capital": round(s["max_loss_per_trade"] / s["capital"] * 100, 2) if s["capital"] else None}
