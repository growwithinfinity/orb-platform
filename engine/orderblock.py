"""Order Block terminal data. Each number is tagged REAL (straight from Upstox) or ESTIMATE (derived by us).

REAL:      price, change, VWAP (Upstox average price), day volume, total pending buy/sell order quantity,
           5-level order-book depth, 5-minute candles (volume at price is built from them).
ESTIMATE:  buy/sell split of traded volume (Upstox free feed has no aggressor flag, so each 5-min candle's volume
           is split by where it closed inside its range), and order-block zones (price-action pattern).
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from engine import scanner, upstox

BINS = 24
_CACHE: dict = {"t": 0.0, "key": None, "data": None}


def flow_split(c: pd.DataFrame) -> tuple[float, float]:
    """ESTIMATE of (buy_volume, sell_volume): close near the high = mostly buying, near the low = mostly selling."""
    rng = (c["high"] - c["low"]).replace(0, np.nan)
    share = ((c["close"] - c["low"]) / rng).fillna(0.5).clip(0, 1)
    return float((c["volume"] * share).sum()), float((c["volume"] * (1 - share)).sum())


def volume_profile(c: pd.DataFrame, bins: int = BINS) -> dict:
    lo, hi = float(c["low"].min()), float(c["high"].max())
    if hi <= lo:
        hi = lo + 1e-6
    edges = np.linspace(lo, hi, bins + 1)
    vol = np.zeros(bins)
    for h, l, v in zip(c["high"], c["low"], c["volume"]):       # spread each candle's volume over the bins it touched
        a = min(int((l - lo) / (hi - lo) * bins), bins - 1); b = min(int((h - lo) / (hi - lo) * bins), bins - 1)
        vol[a:b + 1] += v / (b - a + 1)
    poc = int(vol.argmax())
    return {"lo": lo, "hi": hi, "vol": [float(x) for x in vol], "poc": float((edges[poc] + edges[poc + 1]) / 2)}


def find_order_block(c: pd.DataFrame, impulse: float = 1.8) -> dict | None:
    """ESTIMATE: the last opposite-coloured candle before a strong impulse candle (the classic order block)."""
    if len(c) < 6:
        return None
    rng = (c["high"] - c["low"]); base = rng.rolling(8, min_periods=4).mean().shift(1)
    body = (c["close"] - c["open"]).abs()
    for i in range(len(c) - 1, 2, -1):
        if not (base.iloc[i] > 0 and rng.iloc[i] >= impulse * base.iloc[i] and body.iloc[i] >= 0.6 * rng.iloc[i]):
            continue
        up = c["close"].iloc[i] > c["open"].iloc[i]
        for j in range(i - 1, max(i - 6, -1), -1):
            opp = (c["close"].iloc[j] < c["open"].iloc[j]) if up else (c["close"].iloc[j] > c["open"].iloc[j])
            if opp:
                zl, zh = float(c["low"].iloc[j]), float(c["high"].iloc[j])
                after = c.iloc[i + 1:]
                touched = bool(len(after) and ((after["low"] <= zh) & (after["high"] >= zl)).any())
                return {"side": "BULL" if up else "BEAR", "low": zl, "high": zh, "time": str(c.index[j].time())[:5],
                        "status": "tested" if touched else "fresh"}
        return None
    return None


def analyse(sym: str, q: dict, c: pd.DataFrame) -> dict | None:
    if c is None or len(c) < 2:
        return None
    ltp = float(q["last_price"]); prev = ltp - float(q.get("net_change", 0))
    vwap = float(q.get("average_price") or 0) or float((c["close"] * c["volume"]).sum() / max(c["volume"].sum(), 1))
    bv, sv = flow_split(c)
    tb, ts = float(q.get("total_buy_quantity", 0)), float(q.get("total_sell_quantity", 0))
    book = (tb - ts) / (tb + ts) if tb + ts else 0.0                       # REAL pending-order imbalance
    flow = (bv - sv) / (bv + sv) if bv + sv else 0.0                       # ESTIMATE
    ob = find_order_block(c); prof = volume_profile(c)
    near = None
    if ob:
        dist = 0.0 if ob["low"] <= ltp <= ob["high"] else min(abs(ltp - ob["low"]), abs(ltp - ob["high"])) / ltp * 100
        near = round(dist, 2)
    side = "BUY" if flow > 0.12 and book > 0 else "SELL" if flow < -0.12 and book < 0 else "MIXED"
    depth = q.get("depth", {})
    return {"symbol": sym, "ltp": ltp, "change_pct": round((ltp / prev - 1) * 100, 2) if prev else 0.0,
            "vwap": round(vwap, 2), "vs_vwap_pct": round((ltp / vwap - 1) * 100, 2) if vwap else 0.0,
            "volume": int(q.get("volume", 0)), "high": float(c["high"].max()), "low": float(c["low"].min()),
            "book_imbalance": round(book, 3), "total_buy_qty": tb, "total_sell_qty": ts,
            "est_flow": round(flow, 3), "est_buy_vol": round(bv), "est_sell_vol": round(sv),
            "side": side, "agree": (flow > 0) == (book > 0) and abs(flow) > 0.05,
            "profile": prof, "block": ob, "block_dist_pct": near,
            "depth": {"buy": depth.get("buy", [])[:5], "sell": depth.get("sell", [])[:5]},
            "candles": [[str(t.time())[:5], round(o, 2), round(h, 2), round(l, 2), round(cl, 2)]
                        for t, o, h, l, cl in zip(c.index, c["open"], c["high"], c["low"], c["close"])][-40:]}


def snapshot(symbols: list[str] | None = None, ttl: int = 15) -> dict:
    symbols = symbols or scanner.UNIVERSE
    key = tuple(symbols)
    if _CACHE["key"] == key and time.time() - _CACHE["t"] < ttl:
        return _CACHE["data"]
    keys = {}
    for s in symbols:
        try:
            keys[upstox.instrument_key(s)] = s
        except KeyError:
            pass
    qs = upstox.quotes(list(keys))

    def one(item):
        k, s = item
        try:
            return analyse(s, qs[k], upstox.intraday_5m(k)) if k in qs else None
        except Exception:
            return None
    with ThreadPoolExecutor(8) as ex:
        items = [x for x in ex.map(one, keys.items()) if x]
    data = {"items": items, "count": len(items), "asked": len(symbols),
            "as_of": pd.Timestamp.now(tz="Asia/Kolkata").isoformat(timespec="seconds"),
            "note": ("REAL: price, VWAP, volume, pending buy/sell orders, order book, volume at price. "
                     "ESTIMATE (marked ~): buy/sell split of traded volume and order-block zones.")}
    _CACHE.update(t=time.time(), key=key, data=data)
    return data
