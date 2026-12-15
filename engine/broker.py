"""Brokers. PaperBroker is simulated. KiteBroker is a GUARDED live adapter (see notes).

SAFETY: live order placement is OFF unless ORB_ALLOW_LIVE=1 is set in the environment.
KiteBroker has NOT been tested against a real account. Test with tiny size first and
read Zerodha's API docs for product/exchange/tradingsymbol rules (use the current
NIFTY futures contract symbol).
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from .common import trade_pnl


class Broker(ABC):
    @abstractmethod
    def buy(self, ts: datetime, price: float, qty: int, tag: str = "") -> None: ...
    @abstractmethod
    def sell(self, ts: datetime, price: float, qty: int, tag: str = "") -> None: ...


@dataclass
class PaperBroker(Broker):
    capital: float = 1_000_000.0
    commission_pct: float = 0.03
    orders: list = field(default_factory=list)
    closed: list = field(default_factory=list)
    _open: dict | None = None

    def buy(self, ts, price, qty, tag=""):
        self._order(ts, "BUY", price, qty, tag)

    def sell(self, ts, price, qty, tag=""):
        self._order(ts, "SELL", price, qty, tag)

    def _order(self, ts, action, price, qty, tag):
        self.orders.append({"ts": ts.isoformat(), "action": action, "price": round(price, 2), "qty": qty, "tag": tag})
        side = "long" if action == "BUY" else "short"
        if self._open is None:
            self._open = {"side": side, "price": price, "qty": qty, "ts": ts}
            return
        o = self._open
        g, c, n = trade_pnl(o["side"], o["price"], price, o["qty"], self.commission_pct)
        self.capital += n
        self.closed.append({"entry_ts": o["ts"].isoformat(), "exit_ts": ts.isoformat(), "side": o["side"],
                            "entry": round(o["price"], 2), "exit": round(price, 2), "qty": o["qty"],
                            "reason": tag, "pnl": round(n, 2)})
        self._open = None

    def state(self) -> dict:
        o = self._open
        return {"capital": round(self.capital, 2),
                "open_position": None if o is None else {"side": o["side"], "price": round(o["price"], 2),
                                                          "qty": o["qty"], "ts": o["ts"].isoformat()},
                "closed_trades": self.closed, "orders": self.orders[-50:]}


class KiteBroker(Broker):
    """Zerodha Kite Connect adapter (market orders, NFO futures). Untested - see module doc."""

    def __init__(self, symbol: str, exchange: str = "NFO", product: str = "MIS"):
        if os.getenv("ORB_ALLOW_LIVE") != "1":
            raise PermissionError("Live trading is disabled. Set ORB_ALLOW_LIVE=1 to enable it deliberately.")
        from kiteconnect import KiteConnect  # pip install kiteconnect
        self.kite = KiteConnect(api_key=os.environ["KITE_API_KEY"])
        self.kite.set_access_token(os.environ["KITE_ACCESS_TOKEN"])
        self.symbol, self.exchange, self.product = symbol, exchange, product

    def _place(self, txn, qty, tag):
        return self.kite.place_order(
            variety=self.kite.VARIETY_REGULAR, exchange=self.exchange, tradingsymbol=self.symbol,
            transaction_type=txn, quantity=qty, product=self.product,
            order_type=self.kite.ORDER_TYPE_MARKET, tag=(tag or "orb")[:20])

    def buy(self, ts, price, qty, tag=""):
        self._place(self.kite.TRANSACTION_TYPE_BUY, qty, tag)

    def sell(self, ts, price, qty, tag=""):
        self._place(self.kite.TRANSACTION_TYPE_SELL, qty, tag)
