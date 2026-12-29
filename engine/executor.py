"""Executor: strategy + risk gate + accounting. Used identically by backtest and paper trading."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .common import trade_pnl
from .risk import RiskConfig
from .strategy import ORBConfig, ORBStrategy


@dataclass
class Fill:
    kind: str            # entry | exit
    ts: datetime
    side: str
    price: float
    qty: int
    reason: str = ""
    sl: Optional[float] = None
    tp: Optional[float] = None


class Executor:
    def __init__(self, cfg: ORBConfig, risk: RiskConfig, bar_minutes: int, capital: float = 1_000_000.0,
                 gate=None):
        self.cfg, self.risk = cfg, risk
        self.gate = gate                    # optional second check (the Guard): gate(event, qty) -> reasons to block
        self.strategy = ORBStrategy(cfg, bar_minutes)
        self.capital = self.equity = self.peak = float(capital)
        self.halted, self.halt_reason = False, ""
        self._day = None
        self.day_pnl = 0.0
        self.open: Optional[dict] = None
        self.trades: list[dict] = []
        self.blocked: list[dict] = []

    # ---- bar loop ----------------------------------------------------
    def on_bar(self, ts: datetime, o: float, h: float, l: float, c: float) -> list[Fill]:
        if ts.date() != self._day:
            self._day, self.day_pnl = ts.date(), 0.0
        return self._process(self.strategy.on_bar(ts, o, h, l, c))

    def finish(self, last_ts: datetime, last_close: float) -> list[Fill]:
        return self._process(self.strategy.force_close(last_ts + self.strategy.bar, last_close))

    def _process(self, events) -> list[Fill]:
        out: list[Fill] = []
        for ev in events:
            if ev.kind == "entry":
                sl_dist = abs(ev.price - ev.sl)
                qty, reasons = self.risk.decide(sl_dist, self.cfg.qty, self.cfg.slippage_pts,
                                                self.day_pnl, self.halted, self.halt_reason)
                if not reasons and self.gate is not None:
                    reasons = self.gate(ev, qty)
                if reasons:
                    self.blocked.append({"ts": ev.ts.isoformat(), "side": ev.side, "price": round(ev.price, 2),
                                         "reasons": reasons})
                    self.strategy.abort_entry()
                    break                       # drop any same-bar exit that followed this entry
                self.open = {"ev": ev, "qty": qty, "risk": sl_dist * qty}
                tp = None if ev.tp in (float("inf"), float("-inf")) else ev.tp
                out.append(Fill("entry", ev.ts, ev.side, ev.price, qty, "ENTRY", ev.sl, tp))
            else:
                if self.open is None:
                    continue
                e, qty = self.open["ev"], self.open["qty"]
                g, c, n = trade_pnl(ev.side, e.price, ev.price, qty, self.cfg.commission_pct)
                self.trades.append({
                    "entry_ts": e.ts.isoformat(), "exit_ts": ev.ts.isoformat(), "side": ev.side,
                    "entry": round(e.price, 2), "exit": round(ev.price, 2), "qty": qty, "reason": ev.reason,
                    "gross": round(g, 2), "cost": round(c, 2), "pnl": round(n, 2),
                    "risk": round(self.open["risk"], 2),
                    "r": round(n / self.open["risk"], 3) if self.open["risk"] else 0.0})
                self.equity += n
                self.day_pnl += n
                self.peak = max(self.peak, self.equity)
                dd = (self.peak - self.equity) / self.peak * 100
                if self.risk.enabled and not self.halted and dd >= self.risk.max_drawdown_pct:
                    self.halted = True
                    self.halt_reason = f"KILL SWITCH: drawdown {dd:.1f}% >= limit {self.risk.max_drawdown_pct}%"
                self.open = None
                out.append(Fill("exit", ev.ts, ev.side, ev.price, qty, ev.reason))
        return out
