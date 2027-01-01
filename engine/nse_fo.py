"""NSE end-of-day option prices from NSE's own public archives (the daily F&O "bhavcopy").

Free, official, no login. One zip per trading day. We keep only one index's option rows
(default NIFTY) and cache them as small CSV files in data/nse_fo/<SYMBOL>/<YYYYMMDD>.csv.

Two formats exist:
  * up to 5 Jul 2024:  content/historical/DERIVATIVES/YYYY/MON/foDDMONYYYYbhav.csv.zip
  * from 8 Jul 2024:   content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip  (UDiFF)
Prices are the day's CLOSE (last trade). Rows with no trades that day are dropped, because their
"close" is stale and would give fake results.
"""
from __future__ import annotations

import io
import time
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from engine import storage

BASE = "https://nsearchives.nseindia.com/content"
NEW_FORMAT_FROM = date(2024, 7, 8)
COLS = ["date", "expiry", "strike", "type", "close", "volume", "oi", "spot"]
_S = requests.Session()
_S.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*"})


def _url(d: date) -> str:
    if d >= NEW_FORMAT_FROM:
        return f"{BASE}/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    mon = d.strftime("%b").upper()
    return f"{BASE}/historical/DERIVATIVES/{d:%Y}/{mon}/fo{d:%d}{mon}{d:%Y}bhav.csv.zip"


def _expiry(s: pd.Series) -> pd.Series:
    """Most old files write 31-May-2012, a few write 31-May-12."""
    s = s.astype(str).str.strip()
    short = s.str.fullmatch(r"\d{1,2}-[A-Za-z]{3}-\d{2}")
    return pd.to_datetime(s.where(~short, s.str[:-2] + "20" + s.str[-2:]), format="%d-%b-%Y")


def _parse(raw: bytes, d: date, symbol: str) -> pd.DataFrame:
    z = zipfile.ZipFile(io.BytesIO(raw))
    t = pd.read_csv(z.open(z.namelist()[0]))
    if "TckrSymb" in t.columns:                                   # new UDiFF format
        t = t[(t["TckrSymb"] == symbol) & (t["FinInstrmTp"] == "IDO")]
        out = pd.DataFrame({"expiry": pd.to_datetime(t["XpryDt"]), "strike": t["StrkPric"], "type": t["OptnTp"],
                            "close": t["ClsPric"], "volume": t["TtlTradgVol"], "oi": t["OpnIntrst"],
                            "spot": t["UndrlygPric"]})
    else:                                                         # old format (no spot column)
        t = t[(t["SYMBOL"] == symbol) & (t["INSTRUMENT"] == "OPTIDX")]
        out = pd.DataFrame({"expiry": _expiry(t["EXPIRY_DT"]), "strike": t["STRIKE_PR"],
                            "type": t["OPTION_TYP"], "close": t["CLOSE"], "volume": t["CONTRACTS"],
                            "oi": t["OPEN_INT"], "spot": float("nan")})
    out.insert(0, "date", pd.Timestamp(d))
    return out[out["volume"] > 0][COLS].reset_index(drop=True)


def cache_dir(symbol: str = "NIFTY") -> Path:
    p = storage.path("nse_fo") / symbol
    p.mkdir(parents=True, exist_ok=True)
    return p


def day(d: date, symbol: str = "NIFTY", retries: int = 3) -> pd.DataFrame | None:
    """Option rows for one trading day (cached). None if NSE has no file for that day (holiday)."""
    f = cache_dir(symbol) / f"{d:%Y%m%d}.csv"
    if f.exists():
        if f.stat().st_size < 5:                                  # NSE had no file that day
            return None
        return pd.read_csv(f, parse_dates=["date", "expiry"])
    for i in range(retries):
        try:
            r = _S.get(_url(d), timeout=30)
            if r.status_code == 404:
                f.write_text("")                                   # remember: no file that day
                return None
            r.raise_for_status()
            out = _parse(r.content, d, symbol)
            out.to_csv(f, index=False)
            return out
        except (requests.RequestException, zipfile.BadZipFile):
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"NSE bhavcopy download failed for {d}")


def days(dates, symbol: str = "NIFTY", workers: int = 4, log=print, on_step=None) -> dict:
    """Many days at once (a few parallel downloads, cached ones are instant)."""
    from concurrent.futures import ThreadPoolExecutor
    dates = [pd.Timestamp(d) for d in dates]
    out = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (d, x) in enumerate(zip(dates, ex.map(lambda d: day(d.date(), symbol), dates))):
            if x is not None:
                out[d] = x
            if on_step:
                on_step(i + 1)
            if log and (i + 1) % 100 == 0:
                log(f"  {i + 1}/{len(dates)} days")
    return out
