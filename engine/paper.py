"""Paper-trading session: bars -> Executor (strategy + risk gate) -> optional human approval -> Broker."""
from __future__ import annotations

from datetime import datetime
from itertools import count

from .alerts import Notifier
from .broker import Broker, PaperBroker
from .executor import Executor, Fill
from .guard import Guard
from .risk import RiskConfig
from .strategy import ORBConfig


class Session:
    def __init__(self, cfg: ORBConfig, bar_minutes: int, broker: Broker | None = None, capital: float = 1_000_000.0,
                 risk: RiskConfig | None = None, require_approval: bool = False, notifier: Notifier | None = None,
                 guard: Guard | None = None):
        self.cfg, self.risk = cfg, risk or RiskConfig()
        self.broker = broker or PaperBroker(capital=capital, commission_pct=cfg.commission_pct)
        self.guard = guard
        self.ex = Executor(cfg, self.risk, bar_minutes, capital, gate=self._ask_guard if guard else None)
        self.require_approval = require_approval
        self.notifier = notifier or Notifier()
        self.bars_seen = 0
        self.last_ts: datetime | None = None
        self.last_price: float | None = None
        self.pending: dict[int, dict] = {}
        self._ids = count(1)
        self._entered_side: str | None = None
        self._entered_qty = 0
        self._pending_id: int | None = None
        self._blocked_seen = 0

    @property
    def strategy(self):
        return self.ex.strategy

    # ---- feed --------------------------------------------------------
    def feed(self, ts: datetime, o: float, h: float, l: float, c: float) -> list[Fill]:
        self.bars_seen += 1
        self.last_ts, self.last_price = ts, c
        fills = self.ex.on_bar(ts, o, h, l, c)
        for b in self.ex.blocked[self._blocked_seen:]:
            self.notifier.send(f"BLOCKED {b['side']} @ {b['price']}: " + "; ".join(b["reasons"]))
        self._blocked_seen = len(self.ex.blocked)
        for f in fills:
            self._route(f)
        if self.guard and self._entered_side is not None:
            fills += self._guard_open_trade(ts, c)
        return fills

    # ---- the Guard ---------------------------------------------------
    def _cost(self, price: float, qty: int) -> float:
        return 2 * price * qty * self.cfg.commission_pct / 100 + self.cfg.slippage_pts * qty

    def _ask_guard(self, ev, qty: int) -> list[str]:
        return ["Guard: " + r for r in self.guard.check(ev.ts, abs(ev.price - ev.sl) * qty, self._cost(ev.price, qty))]

    def _guard_open_trade(self, ts: datetime, close: float) -> list[Fill]:
        """Checked once per finished candle: closes the trade if the day limit or the close-by time is reached."""
        o, end = self.broker._open, ts + self.ex.strategy.bar
        sign = 1 if o["side"] == "long" else -1
        why = self.guard.mark(end, (close - o["price"]) * sign * o["qty"] - self._cost(close, o["qty"]))
        if not why:
            return []
        self.notifier.send(f"GUARD closes the trade: {why}")
        out = self.ex._process(self.ex.strategy.force_close(end, close, "GUARD"))
        for f in out:
            self._route(f)
        return out

    def _route(self, f: Fill) -> None:
        if f.kind == "entry":
            if self.require_approval:
                pid = next(self._ids)
                self.pending[pid] = {"id": pid, "status": "pending", "side": f.side, "qty": f.qty,
                                     "signal_price": round(f.price, 2), "sl": round(f.sl, 2),
                                     "tp": None if f.tp is None else round(f.tp, 2), "ts": f.ts.isoformat()}
                self._pending_id = pid
                self.notifier.send(f"APPROVAL NEEDED #{pid}: {f.side} {f.qty} @ ~{f.price:.2f}, SL {f.sl:.2f}")
            else:
                self._send_entry(f.ts, f.price, f.side, f.qty)
        else:
            if self._entered_side is not None:
                self._send_exit(f)
            elif self._pending_id is not None and self.pending[self._pending_id]["status"] == "pending":
                self.pending[self._pending_id]["status"] = "expired"   # trade ended before you approved
                self.notifier.send(f"Order #{self._pending_id} expired (trade already closed)")
            self._pending_id = None

    def _send_entry(self, ts, price, side, qty) -> None:
        (self.broker.buy if side == "long" else self.broker.sell)(ts, price, qty, "ENTRY")
        self._entered_side, self._entered_qty = side, qty
        if self.guard:
            self.guard.entry(ts)
        self.notifier.send(f"ENTRY {side} {qty} @ {price:.2f}")

    def _send_exit(self, f: Fill) -> None:
        (self.broker.sell if self._entered_side == "long" else self.broker.buy)(f.ts, f.price, self._entered_qty, f.reason)
        self.notifier.send(f"EXIT {self._entered_side} @ {f.price:.2f} ({f.reason})")
        self._entered_side, self._entered_qty = None, 0
        if self.guard:
            self.guard.exit(f.ts, self.broker.closed[-1]["pnl"])

    # ---- human approval ---------------------------------------------
    def approve(self, pid: int) -> dict:
        p = self.pending.get(pid)
        if p is None:
            raise KeyError("no such order")
        if p["status"] != "pending":
            raise ValueError(f"order is {p['status']}, cannot approve")
        if self.last_price is None or not self.ex.strategy.in_position:
            p["status"] = "expired"
            raise ValueError("trade is no longer open; order expired")
        if self.guard:                       # ask again: time and price have moved since the signal
            why = self.guard.check(self.last_ts, abs(self.last_price - p["sl"]) * p["qty"], self._cost(self.last_price, p["qty"]))
            if why:
                raise ValueError("The Guard says no: " + "; ".join(why))
        self._send_entry(self.last_ts, self.last_price, p["side"], p["qty"])   # filled at CURRENT price
        p["status"], p["fill_price"] = "approved", round(self.last_price, 2)
        return p

    def reject(self, pid: int) -> dict:
        p = self.pending.get(pid)
        if p is None:
            raise KeyError("no such order")
        if p["status"] != "pending":
            raise ValueError(f"order is {p['status']}")
        p["status"] = "rejected"
        return p

    def state(self) -> dict:
        s = self.ex.strategy
        return {"bars_seen": self.bars_seen, "last_bar": self.last_ts.isoformat() if self.last_ts else None,
                "opening_range": {"high": s.or_high, "low": s.or_low, "ok": s.range_ok},
                "in_position": self._entered_side is not None, "require_approval": self.require_approval,
                "pending_orders": list(self.pending.values()), "risk_halted": self.ex.halt_reason or None,
                "blocked": self.ex.blocked[-20:], "alerts": self.notifier.history[-15:],
                "guard": self.guard.status() if self.guard else None, **self.broker.state()}
