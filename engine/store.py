"""Local data store: every free Yahoo download is MERGED into data/nifty_15m_store.csv,
so your history grows over time even though Yahoo only gives ~55 days per download."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from . import data as D


def path() -> Path:
    return Path(os.getenv("ORB_DATA_DIR", Path(__file__).resolve().parent.parent / "data")) / "nifty_15m_store.csv"


def load() -> pd.DataFrame | None:
    p = path()
    return D.load_csv(p.read_text()) if p.exists() else None


def merge(new: pd.DataFrame) -> pd.DataFrame:
    old = load()
    both = new if old is None else pd.concat([old, new])
    both = both[~both.index.duplicated(keep="last")].sort_index()     # newer download wins on overlap
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    both.reset_index().to_csv(p, index=False)
    return both
