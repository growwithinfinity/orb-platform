"""Paper-trading session: bars -> Executor (strategy + risk gate) -> optional human approval -> Broker."""
from __future__ import annotations

from datetime import datetime
from itertools import count

from .alerts import Notifier
from .broker import Broker, PaperBroker
from .executor import Executor, Fill
from .risk import RiskConfig
from .strategy import ORBConfig


class Session:
    def __init__(self, cfg: ORBConfig, bar_minutes: int, broker: Broker | None = None, capital: float = 1_000_000.0,
                 risk: RiskConfig | None = None, require_approval: bool = False, notifier: Notifier | None = None):
        self.cfg, self.risk = cfg, risk or RiskConfig()
        self.broker = broker or PaperBroker(capital=capital, commission_pct=cfg.commission_pct)
        self.ex = Executor(cfg, self.risk, bar_minutes, capital)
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
        return fills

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
        self.notifier.send(f"ENTRY {side} {qty} @ {price:.2f}")

    def _send_exit(self, f: Fill) -> None:
        (self.broker.sell if self._entered_side == "long" else self.broker.buy)(f.ts, f.price, self._entered_qty, f.reason)
        self.notifier.send(f"EXIT {self._entered_side} @ {f.price:.2f} ({f.reason})")
        self._entered_side, self._entered_qty = None, 0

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
                "blocked": self.ex.blocked[-20:], "alerts": self.notifier.history[-15:], **self.broker.state()}
