"""Opening Range Breakout (ORB) strategy as a bar-by-bar state machine.

The SAME class is used by the backtester and by the paper/live runner, so
what you backtest is exactly what you trade.

Conservative fill assumptions (so backtests are not flattered):
  * stop-entry fills at the trigger level, or at the open if price gapped through it
  * if SL and target are both touched inside one bar, the SL is assumed first
  * SL / time exits are market-like and pay slippage; target is a limit and does not
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, time, timedelta
from typing import Optional


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


@dataclass
class ORBConfig:
    or_start: str = "09:15"
    or_end: str = "09:45"
    exit_time: str = "14:30"
    min_range: float = 40.0          # skip the day if opening range is smaller (points)
    sl_mode: str = "range"           # range | points | percent
    sl_points: float = 30.0
    sl_percent: float = 0.5
    rr: float = 2.0                  # reward : risk = rr : 1
    qty: int = 65                    # 1 Nifty lot (verify current lot size)
    slippage_pts: float = 2.0        # per side, on market-like fills
    commission_pct: float = 0.03     # % of turnover, per side
    allow_long: bool = True
    allow_short: bool = True
    use_target: bool = True          # False = no target, exit by SL or time only
    ema_period: int = 0              # 0 = off. Else: longs only above EMA, shorts only below
    max_range: float = 0.0           # 0 = off. Skip the day if opening range is wider (pts)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ORBConfig":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__ and v is not None}
        cfg = cls(**known)
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if self.sl_mode not in ("range", "points", "percent"):
            raise ValueError("sl_mode must be range, points or percent")
        if self.rr <= 0 or self.qty <= 0:
            raise ValueError("rr and qty must be positive")
        if not (_t(self.or_start) < _t(self.or_end) < _t(self.exit_time)):
            raise ValueError("need or_start < or_end < exit_time")
        if self.ema_period < 0 or self.max_range < 0:
            raise ValueError("ema_period and max_range cannot be negative")
        if self.sl_mode == "points" and self.sl_points <= 0:
            raise ValueError("sl_points must be positive")
        if self.sl_mode == "percent" and self.sl_percent <= 0:
            raise ValueError("sl_percent must be positive")


@dataclass
class Event:
    kind: str                        # "entry" | "exit"
    ts: datetime
    side: str                        # "long" | "short"
    price: float
    reason: str = ""                 # for exits: SL | TARGET | TIME | EOD
    sl: float = 0.0
    tp: float = 0.0


@dataclass
class _Pos:
    side: str
    entry: float
    sl: float
    tp: float


class ORBStrategy:
    def __init__(self, cfg: ORBConfig, bar_minutes: int):
        cfg.validate()
        self.cfg = cfg
        self.bar = timedelta(minutes=bar_minutes)
        self.or_start, self.or_end, self.exit_t = _t(cfg.or_start), _t(cfg.or_end), _t(cfg.exit_time)
        self._day = None
        self._ema: Optional[float] = None
        self._prev_close: Optional[float] = None
        self._reset_day(None)

    # ---- state -------------------------------------------------------
    def _reset_day(self, day):
        self._day = day
        self.or_high: Optional[float] = None
        self.or_low: Optional[float] = None
        self.range_ok = False
        self.done_today = False
        self.pos: Optional[_Pos] = None

    @property
    def in_position(self) -> bool:
        return self.pos is not None

    # ---- main entry point -------------------------------------------
    def on_bar(self, ts: datetime, o: float, h: float, l: float, c: float) -> list[Event]:
        """Feed one COMPLETED bar (ts = bar open time). Returns events it caused."""
        events = self._on_bar(ts, o, h, l, c)
        n = self.cfg.ema_period
        if n > 0:                     # EMA is updated AFTER the bar so entries only use past info
            k = 2.0 / (n + 1)
            self._ema = c if self._ema is None else self._ema + k * (c - self._ema)
        self._prev_close = c
        return events

    def abort_entry(self) -> None:
        """Risk gate refused the entry: forget the position (the day stays 'done')."""
        self.pos = None

    def _on_bar(self, ts: datetime, o: float, h: float, l: float, c: float) -> list[Event]:
        events: list[Event] = []
        if ts.date() != self._day:
            self._reset_day(ts.date())

        t = ts.time()
        t_close = (ts + self.bar).time() if (ts + self.bar).date() == ts.date() else time(23, 59)

        # 1) build the opening range
        if self.or_start <= t < self.or_end:
            self.or_high = h if self.or_high is None else max(self.or_high, h)
            self.or_low = l if self.or_low is None else min(self.or_low, l)
            return events

        if self.or_high is None or t < self.or_end:
            return events
        width = self.or_high - self.or_low
        self.range_ok = width >= self.cfg.min_range and (self.cfg.max_range == 0 or width <= self.cfg.max_range)

        # 2) manage open position (opened on an earlier bar)
        if self.pos is not None:
            events += self._manage(ts, o, h, l, c, t_close)
            return events

        # 3) look for an entry
        if self.done_today or not self.range_ok or t_close >= self.exit_t:
            return events

        trend_long = trend_short = True
        if self.cfg.ema_period > 0:
            if self._ema is None or self._prev_close is None:
                return events
            trend_long, trend_short = self._prev_close > self._ema, self._prev_close < self._ema
        long_hit = self.cfg.allow_long and trend_long and h >= self.or_high
        short_hit = self.cfg.allow_short and trend_short and l <= self.or_low
        if not (long_hit or short_hit):
            return events
        if long_hit and short_hit:   # both triggered in one bar: take the one nearer the open
            side = "long" if abs(o - self.or_high) <= abs(o - self.or_low) else "short"
        else:
            side = "long" if long_hit else "short"

        slip = self.cfg.slippage_pts
        if side == "long":
            fill = max(self.or_high, o) + slip
        else:
            fill = min(self.or_low, o) - slip
        dist = self._sl_distance(fill)
        sign = 1 if side == "long" else -1
        sl = fill - sign * dist
        tp = fill + sign * dist * self.cfg.rr if self.cfg.use_target else sign * float("inf")
        self.pos = _Pos(side, fill, sl, tp)
        self.done_today = True
        events.append(Event("entry", ts, side, fill, sl=sl, tp=tp))

        # same-bar check (conservative: SL before target)
        if (side == "long" and l <= sl) or (side == "short" and h >= sl):
            events.append(self._close(ts, "SL", sl - sign * slip))
        elif (side == "long" and h >= tp) or (side == "short" and l <= tp):
            events.append(self._close(ts, "TARGET", tp))
        elif t_close >= self.exit_t:
            events.append(self._close(ts, "TIME", c - sign * slip))
        return events

    def _sl_distance(self, fill: float) -> float:
        m = self.cfg.sl_mode
        if m == "range":
            return self.or_high - self.or_low
        if m == "points":
            return self.cfg.sl_points
        return fill * self.cfg.sl_percent / 100.0

    def _manage(self, ts, o, h, l, c, t_close) -> list[Event]:
        p, slip = self.pos, self.cfg.slippage_pts
        sign = 1 if p.side == "long" else -1
        # stop first (conservative)
        if (p.side == "long" and l <= p.sl) or (p.side == "short" and h >= p.sl):
            px = min(o, p.sl) if p.side == "long" else max(o, p.sl)   # gap through the stop
            return [self._close(ts, "SL", px - sign * slip)]
        if (p.side == "long" and h >= p.tp) or (p.side == "short" and l <= p.tp):
            px = max(o, p.tp) if p.side == "long" else min(o, p.tp)
            return [self._close(ts, "TARGET", px)]
        if t_close >= self.exit_t:
            return [self._close(ts, "TIME", c - sign * slip)]
        return []

    def _close(self, ts, reason, price) -> Event:
        side = self.pos.side
        self.pos = None
        return Event("exit", ts + self.bar, side, price, reason=reason)

    def force_close(self, ts: datetime, price: float, reason: str = "EOD") -> list[Event]:
        """Call when data ends / session ends with a position still open."""
        if self.pos is None:
            return []
        sign = 1 if self.pos.side == "long" else -1
        return [self._close(ts - self.bar, reason, price - sign * self.cfg.slippage_pts)]
