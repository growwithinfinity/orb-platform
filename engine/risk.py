"""Risk gate + position sizing. Every entry must PASS this before an order exists."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict


@dataclass
class RiskConfig:
    enabled: bool = True
    sizing: str = "fixed"              # fixed = use cfg.qty | risk = size from max_loss_per_trade
    lot_size: int = 65                 # verify the CURRENT Nifty lot size on NSE
    max_lots: int = 5
    max_loss_per_trade: float = 15000  # Rs, worst-case loss if SL is hit
    max_daily_loss: float = 20000      # Rs, no new entries after this realised loss today
    max_drawdown_pct: float = 15.0     # kill switch: stop everything when equity falls this % from peak

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "RiskConfig":
        d = d or {}
        r = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__ and v is not None})
        r.validate()
        return r

    def validate(self) -> None:
        if self.sizing not in ("fixed", "risk"):
            raise ValueError("sizing must be fixed or risk")
        if self.lot_size <= 0 or self.max_lots <= 0:
            raise ValueError("lot_size and max_lots must be positive")
        if min(self.max_loss_per_trade, self.max_daily_loss, self.max_drawdown_pct) <= 0:
            raise ValueError("risk limits must be positive")

    def decide(self, sl_distance: float, fixed_qty: int, slippage_pts: float,
               day_pnl: float, halted: bool, halt_reason: str = "") -> tuple[int, list[str]]:
        """Returns (qty, reasons). Empty reasons => PASS. Non-empty => BLOCK."""
        if not self.enabled:
            return fixed_qty, []
        reasons: list[str] = []
        if halted:
            reasons.append(halt_reason or "KILL SWITCH active")
        if day_pnl <= -self.max_daily_loss:
            reasons.append(f"daily loss limit hit (today {day_pnl:,.0f} <= -{self.max_daily_loss:,.0f})")
        risk_per_unit = sl_distance + slippage_pts          # worst case per unit incl. exit slippage
        if self.sizing == "risk":
            lots = min(math.floor(self.max_loss_per_trade / (risk_per_unit * self.lot_size)), self.max_lots)
            qty = lots * self.lot_size
            if lots < 1:
                reasons.append(f"SL too wide: 1 lot risks Rs {risk_per_unit * self.lot_size:,.0f} "
                               f"> max loss per trade Rs {self.max_loss_per_trade:,.0f}")
        else:
            qty = fixed_qty
            worst = risk_per_unit * qty
            if worst > self.max_loss_per_trade:
                reasons.append(f"worst-case loss Rs {worst:,.0f} > max loss per trade Rs {self.max_loss_per_trade:,.0f}")
            if qty > self.max_lots * self.lot_size:
                reasons.append(f"qty {qty} > max {self.max_lots} lots")
        return (qty if not reasons else 0), reasons
