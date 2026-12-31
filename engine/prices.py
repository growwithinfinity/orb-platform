"""One safe way to download many Yahoo prices.

Yahoo's library keeps a small database. When many downloads start together on a fresh computer they block each other
("database is locked") and some prices are silently missing. So: one download first, then the rest, then retry what is missing.
"""
from __future__ import annotations

import time

import pandas as pd


def _split(raw: pd.DataFrame, names: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for n in names:
        try:
            d = raw[n] if isinstance(raw.columns, pd.MultiIndex) else raw
            d = d.rename(columns=str.lower).dropna(subset=["close"])
        except KeyError:
            continue
        if len(d):
            out[n] = d
    return out


def grab(names: list[str], tries: int = 3, wait: float = 2, download=None, **kw) -> dict[str, pd.DataFrame]:
    if download is None:
        import yfinance as yf
        download = yf.download
    kw = {"interval": "1d", "progress": False, "group_by": "ticker", **kw}
    names = list(dict.fromkeys(names))
    out = _split(download(names[:1], threads=False, **kw), names[:1]) if names else {}
    if names[1:]:
        out.update(_split(download(names[1:], threads=True, **kw), names[1:]))
    for n in range(tries - 1):
        miss = [x for x in names if x not in out]
        if not miss or len(miss) > max(3, len(names) // 2):       # nearly all missing: Yahoo itself is down
            if not miss or n:
                break
        time.sleep(wait)
        for x in miss:
            out.update(_split(download([x], threads=False, **kw), [x]))
    return out
