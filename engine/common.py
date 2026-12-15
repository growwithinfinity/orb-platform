def trade_pnl(side: str, entry: float, exit_: float, qty: int, commission_pct: float):
    sign = 1 if side == "long" else -1
    gross = (exit_ - entry) * sign * qty
    cost = (entry + exit_) * qty * commission_pct / 100.0
    return gross, cost, gross - cost
