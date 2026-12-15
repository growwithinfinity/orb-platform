"""Market data: CSV loader, Yahoo Finance fetcher, and a SYNTHETIC generator for demos."""
from __future__ import annotations

import io
import numpy as np
import pandas as pd

TZ = "Asia/Kolkata"
COLS = ["open", "high", "low", "close"]


def _parse_ts(df: pd.DataFrame) -> pd.Series:
    """Understands: datetime/timestamp column (ISO or unix s/ms), or separate date + time columns."""
    cols = set(df.columns)
    if "date" in cols and "time" in cols and not pd.api.types.is_numeric_dtype(df["time"]):
        return pd.to_datetime(df["date"].astype(str) + " " + df["time"].astype(str), errors="coerce")
    ts_col = next((c for c in ("datetime", "timestamp", "date", "time", "ts") if c in cols), None)
    if ts_col is None:
        raise ValueError("CSV needs a datetime/timestamp/date column")
    col = df[ts_col]
    if pd.api.types.is_numeric_dtype(col):
        unit = "ms" if col.dropna().abs().max() > 1e11 else "s"
        return pd.to_datetime(col, unit=unit, utc=True)
    return pd.to_datetime(col, errors="coerce", utc=False, format="mixed")


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in COLS if c not in df.columns]
    if missing:
        raise ValueError(f"CSV is missing columns: {missing}")
    idx = pd.Series(_parse_ts(df)).reset_index(drop=True)
    if idx.isna().all():
        raise ValueError("could not parse the datetime column")
    if idx.dt.tz is None:
        idx = idx.dt.tz_localize(TZ)
    else:
        idx = idx.dt.tz_convert(TZ)
    out = df[COLS].astype(float).reset_index(drop=True)
    out.index = pd.DatetimeIndex(idx, name="ts")
    out = out[~out.index.isna()].sort_index()
    out = out[~out.index.duplicated(keep="last")].dropna()
    out = out.between_time("09:15", "15:29")      # keep only NSE cash hours
    if out.empty:
        raise ValueError("no bars inside 09:15-15:30 IST (check the time zone of your file)")
    return out


def load_csv(content: bytes | str) -> pd.DataFrame:
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig")
    return _normalise(pd.read_csv(io.StringIO(content)))


def fetch_yahoo(symbol: str = "^NSEI", interval: str = "15m", days: int = 55) -> pd.DataFrame:
    """Needs `pip install yfinance` and internet. Yahoo limits 15m data to ~60 days."""
    import yfinance as yf  # imported lazily so the rest works without it
    raw = yf.download(symbol, period=f"{min(days, 59)}d", interval=interval,
                      auto_adjust=False, progress=False)
    if raw is None or raw.empty:
        raise RuntimeError("Yahoo returned no data")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    raw = raw.reset_index().rename(columns={"Datetime": "datetime", "Date": "datetime"})
    return _normalise(raw)


def synthetic(days: int = 250, bar_minutes: int = 15, seed: int = 7, start_price: float = 22000.0) -> pd.DataFrame:
    """Random-walk intraday data. NOT real market data: only for testing the software."""
    rng = np.random.default_rng(seed)
    bars_per_day = 375 // bar_minutes
    rows, price = [], start_price
    day = pd.Timestamp("2024-01-01", tz=TZ)
    made = 0
    while made < days:
        day += pd.Timedelta(days=1)
        if day.weekday() >= 5:
            continue
        made += 1
        price *= 1 + rng.normal(0, 0.003)                      # overnight gap
        vol = rng.uniform(0.0006, 0.0018)                      # per-bar vol varies by day
        drift = rng.normal(0, 0.0002)
        for i in range(bars_per_day):
            ts = day + pd.Timedelta(hours=9, minutes=15 + i * bar_minutes)
            o = price
            c = o * (1 + drift + rng.normal(0, vol))
            wick = abs(rng.normal(0, vol / 2)) * o
            rows.append((ts, o, max(o, c) + wick, min(o, c) - wick, c))
            price = c
    df = pd.DataFrame(rows, columns=["ts", *COLS]).set_index("ts")
    return df.round(2)


def bar_minutes(df: pd.DataFrame) -> int:
    d = df.index.to_series().diff().dropna()
    d = d[d < pd.Timedelta(hours=2)]
    if d.empty:
        raise ValueError("cannot infer bar size")
    return max(1, int(d.median().total_seconds() // 60))
