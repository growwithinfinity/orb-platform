"""The Guard: hard daily limits that say yes or no to every new trade.

* Never blocks an EXIT, only new entries.
* A limit can be made stricter at once. A looser limit starts on the next trading day.
* It is separate from every strategy and from the AI filter, so neither can change it.
A sudden price jump can still make a real loss bigger than the limit: the limit is a goal, not a promise.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import storage

FILE = "guard.json"
IST = ZoneInfo("Asia/Kolkata")
OPEN, CLOSE = time(9, 15), time(15, 30)
DEFAULTS = {"max_trades": 2, "daily_loss": 1000.0, "risk_per_trade": 500.0, "cooldown_min": 15,
            "last_entry": "14:30", "close_by": "15:15", "weekly_loss": 3000.0, "cost_per_trade": 50.0,
            "news_before": 15, "news_after": 15}
LOWER_IS_STRICTER = {"max_trades", "daily_loss", "risk_per_trade", "weekly_loss", "last_entry", "close_by"}
# Known big days. A date marked "expected" is not announced yet: check it. More can be added on the Guard page.
NEWS = [{"id": "budget27", "at": "2027-02-01T11:00", "name": "Union Budget (expected date)", "fixed": True},
        {"id": "rbi0227", "at": "2027-02-05T10:00", "name": "RBI policy", "fixed": True}]
CALM = ("Take a breath. You made this rule when you were calm. "
        "The market will be here tomorrow.")


def _hm(s: str) -> time:
    h, m = str(s).split(":")
    return time(int(h), int(m))


def _clean(key: str, v):
    if key in ("last_entry", "close_by"):
        t = _hm(v)
        if not OPEN < t <= CLOSE:
            raise ValueError(f"{key} must be between 09:15 and 15:30")
        return t.strftime("%H:%M")
    v = float(v)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{key} must be a normal number")
    if v < 0 or (v == 0 and key not in ("cooldown_min", "cost_per_trade", "news_before", "news_after")):
        raise ValueError(f"{key} must be more than zero")
    if key in ("max_trades", "cooldown_min", "news_before", "news_after"):
        if v != int(v):
            raise ValueError(f"{key} must be a whole number")
        return int(v)
    return v


def next_trading_day(d: date) -> date:
    """Next weekday (exchange holidays are not known here)."""
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def is_stricter(key: str, old, new) -> bool:
    return new < old if key in LOWER_IS_STRICTER else new > old


class Guard:
    """Pure logic. The clock is always passed in, so paper replay and live use share the same code."""

    def __init__(self, settings: dict | None = None, state: dict | None = None, news: list | None = None):
        self.news = NEWS + (news or [])
        self.s = {**DEFAULTS, **(settings or {})}
        self.st = {"day": None, "week": None, "trades": 0, "pnl": 0.0, "week_pnl": 0.0, "open_pnl": 0.0,
                   "last_loss": None, "locked": False, "why": "", "open": 0, **(state or {})}

    def roll(self, ts: datetime) -> None:
        d, w = ts.date().isoformat(), "%d-W%02d" % ts.isocalendar()[:2]
        if self.st["week"] != w:
            self.st.update(week=w, week_pnl=0.0)
        if self.st["day"] != d:
            self.st.update(day=d, trades=0, pnl=0.0, open_pnl=0.0, last_loss=None, locked=False, why="")
        self._lock_if_needed()

    def _lock_if_needed(self) -> None:
        if self.st["locked"]:
            return
        day, week = self.st["pnl"] + self.st["open_pnl"], self.st["week_pnl"] + self.st["open_pnl"]
        if day <= -self.s["daily_loss"]:
            self.st.update(locked=True, why="daily loss limit reached")
        elif week <= -self.s["weekly_loss"]:
            self.st.update(locked=True, why="weekly loss limit reached")

    def left(self) -> float:
        """Money still allowed to be lost today. Profit made today never raises the limit."""
        day = min(self.s["daily_loss"], self.s["daily_loss"] + self.st["pnl"] + self.st["open_pnl"])
        week = self.s["weekly_loss"] + self.st["week_pnl"] + self.st["open_pnl"]
        return max(0.0, min(day, week))

    def news_now(self, ts: datetime) -> dict | None:
        """The news event whose quiet time covers this moment."""
        for e in self.news:
            gap = (datetime.fromisoformat(e["at"]).replace(tzinfo=ts.tzinfo) - ts).total_seconds() / 60
            if -self.s["news_after"] <= gap <= self.s["news_before"] and (self.s["news_after"] or self.s["news_before"]):
                return e
        return None

    def check(self, ts: datetime, risk: float | None, cost: float | None = None, data_ok: bool = True) -> list[str]:
        """Reasons to block a NEW trade. An empty list means yes."""
        self.roll(ts)
        why, s, st = [], self.s, self.st
        cost = s["cost_per_trade"] if cost is None else cost
        if st["locked"]:
            why.append(f"the day is locked: {st['why']}")
        if st["trades"] >= s["max_trades"]:
            why.append(f"trade limit reached ({st['trades']} of {s['max_trades']})")
        if risk is None or not risk > 0:
            why.append("no stop loss")
        else:
            if risk > s["risk_per_trade"] + 1e-9:
                why.append(f"risk Rs {risk:,.0f} is more than your Rs {s['risk_per_trade']:,.0f} per trade")
            if risk + cost > self.left() + 1e-9:
                why.append(f"risk plus costs is Rs {risk + cost:,.0f}, but only Rs {self.left():,.0f} is left today")
        if st["last_loss"]:
            gone = (ts - datetime.fromisoformat(st["last_loss"])).total_seconds() / 60
            if gone < s["cooldown_min"]:
                why.append(f"break after a loss: wait {max(1, round(s['cooldown_min'] - gone))} more minutes")
        if ts.time() >= _hm(s["last_entry"]):
            why.append(f"no new trade after {s['last_entry']}")
        e = self.news_now(ts)
        if e:
            why.append(f"news time: {e['name']} at {e['at'][11:16]}. Orders are thin and prices can jump")
        if not data_ok:
            why.append("price data is old or missing")
        return why

    def entry(self, ts: datetime) -> None:
        self.roll(ts)
        self.st["trades"] += 1
        self.st["open"] += 1

    def exit(self, ts: datetime, pnl: float) -> None:
        self.roll(ts)
        self.st["pnl"] += pnl
        self.st["week_pnl"] += pnl
        self.st["open_pnl"] = 0.0
        self.st["open"] = max(0, self.st["open"] - 1)
        if pnl < 0:
            self.st["last_loss"] = ts.isoformat()
        self._lock_if_needed()

    def mark(self, ts: datetime, open_pnl: float) -> str:
        """Tell the Guard about the open trade. Returns why it must be closed now, or an empty string."""
        self.roll(ts)
        self.st["open_pnl"] = open_pnl
        self._lock_if_needed()
        if self.st["locked"]:
            return self.st["why"]
        return f"close-by time {self.s['close_by']}" if ts.time() >= _hm(self.s["close_by"]) else ""

    def status(self) -> dict:
        start = min(self.s["daily_loss"], self.s["weekly_loss"] + self.st["week_pnl"] - self.st["pnl"])    # what today began with
        used = 100 * (1 - self.left() / start) if start > 0 else 100.0
        name = ("LOCKED" if self.st["locked"] else "DONE" if self.st["trades"] >= self.s["max_trades"] else
                "WARNING" if used >= 70 else "NORMAL")
        return {"state": name, "why": self.st["why"], "used_pct": round(max(0.0, min(100.0, used)), 1),
                "left": round(self.left(), 2), "trades": self.st["trades"], "open": self.st["open"],
                "pnl": round(self.st["pnl"], 2), "week_pnl": round(self.st["week_pnl"], 2),
                "message": CALM if name in ("LOCKED", "DONE") else ""}


# ---------------- saved Guard (for trades you take yourself) ----------------
def now() -> datetime:
    return datetime.now(IST)


def _read(ts: datetime) -> dict:
    d = {"settings": None, "pending": {}, "state": None, "log": [], "news": [], **storage.load(FILE, {})}
    due = {k: p for k, p in d["pending"].items() if ts.date().isoformat() >= p["from"]}
    for k, p in due.items():
        d["settings"][k] = p["value"]
        del d["pending"][k]
    return d


def load(ts: datetime | None = None) -> tuple[Guard, dict]:
    ts = ts or now()
    d = _read(ts)
    g = Guard(d["settings"], d["state"], d["news"])
    g.roll(ts)
    return g, d


def _save(g: Guard, d: dict) -> None:
    d["state"], d["log"] = g.st, d["log"][-200:]
    if d["settings"] is not None:
        d["settings"] = g.s
    storage.save(FILE, d)


def view(ts: datetime | None = None) -> dict:
    ts = ts or now()
    g, d = load(ts)
    soon = sorted((e for e in g.news if e["at"][:10] >= ts.date().isoformat()), key=lambda e: e["at"])
    return {**g.status(), "news": soon[:20], "news_now": g.news_now(ts), "settings": g.s, "pending": d["pending"], "log": d["log"][-15:][::-1],
            "first_time": d["settings"] is None}


def change(body: dict, ts: datetime | None = None) -> dict:
    ts = ts or now()
    g, d = load(ts)
    first = d["settings"] is None
    new = {k: _clean(k, body[k]) for k in DEFAULTS if body.get(k) not in (None, "")}
    if _hm(new.get("last_entry", g.s["last_entry"])) >= _hm(new.get("close_by", g.s["close_by"])):
        raise ValueError("last entry time must be before the close-by time")
    start = next_trading_day(ts.date()).isoformat()
    for k, v in new.items():
        if first or v == g.s[k] or is_stricter(k, g.s[k], v):
            g.s[k] = v
            d["pending"].pop(k, None)
        else:
            d["pending"][k] = {"value": v, "from": start}
    d["settings"] = g.s
    g._lock_if_needed()
    _save(g, d)
    return view(ts)


def ask(risk: float | None, ts: datetime | None = None, take: bool = False) -> dict:
    """Ask before a trade you place yourself. take=True also counts it."""
    ts = ts or now()
    g, d = load(ts)
    why = g.check(ts, risk)
    if ts.weekday() >= 5 or not OPEN <= ts.time() < CLOSE:
        why.append("the market is closed now")
    if g.st["open"]:
        why.append("you already have an open trade. Close it here first")
    if take and not why:
        g.entry(ts)
        d["log"].append({"ts": ts.isoformat(timespec="seconds"), "what": "trade started", "rs": -abs(risk)})
    elif take:
        d["log"].append({"ts": ts.isoformat(timespec="seconds"), "what": "blocked: " + "; ".join(why), "rs": None})
    _save(g, d)
    return {**view(ts), "allowed": not why, "reasons": why}


def close_trade(pnl: float, ts: datetime | None = None) -> dict:
    """Never blocked. pnl is after costs."""
    ts = ts or now()
    if pnl != pnl or abs(pnl) == float("inf"):
        raise ValueError("enter a normal number")
    g, d = load(ts)
    if not g.st["open"]:
        raise ValueError("there is no open trade to close")
    g.exit(ts, pnl)
    d["log"].append({"ts": ts.isoformat(timespec="seconds"), "what": "trade closed", "rs": round(pnl, 2)})
    _save(g, d)
    return view(ts)


def add_news(name: str, at: str, ts: datetime | None = None) -> dict:
    ts = ts or now()
    name = str(name).strip()[:60]
    when = datetime.fromisoformat(str(at)).replace(tzinfo=None)
    if not name:
        raise ValueError("write the name of the news")
    if when.date() < ts.date():
        raise ValueError("this date is already over")
    g, d = load(ts)
    d["news"] = [e for e in d["news"] if e["at"][:10] >= ts.date().isoformat()]
    if len(d["news"]) >= 100:
        raise ValueError("the list is full")
    d["news"].append({"id": f"n{int(ts.timestamp() * 1000)}", "at": when.isoformat(timespec="minutes"), "name": name})
    _save(g, d)
    return view(ts)


def remove_news(key: str, ts: datetime | None = None) -> dict:
    """Not on the day itself: that would be a looser limit in the middle of the day."""
    ts = ts or now()
    g, d = load(ts)
    e = next((x for x in d["news"] if x["id"] == key), None)
    if e is None:
        raise ValueError("this one cannot be removed")
    if e["at"][:10] == ts.date().isoformat():
        raise ValueError("today's news cannot be removed today")
    d["news"].remove(e); _save(g, d)
    return view(ts)
