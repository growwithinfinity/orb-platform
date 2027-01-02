"""Can we use real money yet? One honest answer for each fake-money test. The marks were fixed on 2 January 2027, before any result.

An idea is ready only when all of these are true: 120 market days done, enough finished trades, profit after costs,
at least as good as simply holding the market, and no fall deeper than its worst fall on old prices. It is stopped when that fall is broken.
"""
from __future__ import annotations

from datetime import date, timedelta

from engine import band, monthly, stockbot

DAYS = 120
# name, finished trades needed, worst fall on old prices (%)
IDEAS = {"band": ("Trend Band", 20, 14), "bot": ("Stock Bot", 20, 24), "top": ("Top 10", 20, 41), "small": ("Small 20", 20, 34), "turn": ("Turn of the month", 5, 26), "split": ("Nifty + gold + US funds", 0, 22)}


def after(d: date, n: int) -> str:
    """The n-th market day after d, using the NSE holiday list."""
    while n > 0:
        d += timedelta(days=1)
        n -= monthly.is_open(d)
    return str(d)


def one(key: str, days: int, pct: float, market: float | None, fall: float, finished: int, last: str) -> dict:
    name, trades, limit = IDEAS[key]
    checks = [[f"{DAYS} market days", days >= DAYS, f"{days} done"]]
    if trades:
        checks.append([f"{trades} finished trades", finished >= trades, f"{finished} done"])
    checks += [["Profit after costs", pct > 0, f"{pct:+.2f}%"]]
    if key != "split":
        checks.append(["Not worse than the market", market is not None and pct >= market, "no result yet" if market is None else f"market {market:+.2f}%"])
    checks.append([f"Worst fall under {limit}%", fall <= limit, f"{fall:.2f}%"])
    state = "stop" if fall > limit else "ready" if all(c[1] for c in checks) else "wait" if days < DAYS or finished < trades else "no"
    return {"id": key, "name": name, "state": state, "checks": checks, "days": days, "earliest": after(date.fromisoformat(last), DAYS - days) if days < DAYS else None}


def view(bot: dict, race: dict, month: dict, bands: dict | None = None) -> dict:
    out = []
    b = stockbot.view(bot or {})
    if b.get("started"):
        out.append(one("bot", b["days"], b["pct"], b["market_pct"], b["fall"], b["finished"], b["last"]))
    m = monthly.view(month or {})
    for k in ("top", "small", "turn"):
        if m[k]:
            out.append(one(k, m[k]["days"], m[k]["pct"], m[k]["market_pct"], m[k]["fall"], m[k]["finished"], m[k]["last"]))
    n = band.view(bands or {})
    if n["started"]:
        out.append(one("band", n["days"], n["pct"], n["market_pct"], n["fall"], n["finished"], n["last"]))
    s = next((r for r in (race or {}).get("racers", []) if r["id"] == "split"), None)
    if s and s["curve"]:
        out.append(one("split", len(s["curve"]), round((s["equity"] / race["capital"] - 1) * 100, 2), None, s["worst_fall_pct"], 0, s["curve"][-1][0]))
    good = [x["name"] for x in out if x["state"] == "ready"]
    dates = [x["earliest"] for x in out if x["earliest"]]
    return {"ideas": out, "ready": good, "need": DAYS, "earliest": min(dates) if dates else None}
