"""Upstox read-only market data (free Analytics Token). Never places orders.

Token is read from env UPSTOX_TOKEN or from a file named  upstox_token.txt  in the project folder.
"""
from __future__ import annotations

import gzip
import json
import os
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import pandas as pd

BASE = "https://api.upstox.com"
ROOT = Path(__file__).resolve().parent.parent
KEYS = {"^NSEI": "NSE_INDEX|Nifty 50", "NIFTY": "NSE_INDEX|Nifty 50",
        "^NSEBANK": "NSE_INDEX|Nifty Bank", "BANKNIFTY": "NSE_INDEX|Nifty Bank"}
RENAMED = {"ZOMATO": "ETERNAL", "TATAMOTORS": "TMPV"}     # companies that changed their NSE symbol
UNITS = {"1m": ("minutes", 1), "5m": ("minutes", 5), "15m": ("minutes", 15), "30m": ("minutes", 30),
         "1d": ("days", 1)}
CHUNK_DAYS = {"minutes": 28, "days": 3000}   # Upstox limits one request to ~1 month of minute bars


def token_file() -> Path:
    """On a server the token lives on the private disk (ORB_TOKEN_FILE). On your PC it stays in the project folder."""
    return Path(os.getenv("ORB_TOKEN_FILE") or ROOT / "upstox_token.txt")


def save_token(t: str) -> None:
    f = token_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(t)
    try:
        f.chmod(0o600)
    except OSError:
        pass


def token() -> str | None:
    t = os.getenv("UPSTOX_TOKEN", "").strip()
    if t and t != "proxy-injected":
        return t
    f = token_file()
    return f.read_text().strip() if f.exists() and f.read_text().strip() else (t or None)


def _get(path: str, **params):
    import httpx
    t = token()
    headers = {"Accept": "application/json"}
    if t and t != "proxy-injected":
        headers["Authorization"] = f"Bearer {t}"
    r = httpx.get(BASE + path, params=params or None, headers=headers, timeout=30)
    if r.status_code in (401, 403):
        raise RuntimeError("Upstox rejected the token (missing, wrong or expired).")
    r.raise_for_status()
    d = r.json()
    if d.get("status") != "success":
        raise RuntimeError(str(d.get("errors") or d)[:200])
    return d["data"]


def status() -> dict:
    t = token()
    if not t:
        return {"connected": False, "why": "No token. Put it in upstox_token.txt (see README)."}
    try:
        p = ltp(["NSE_INDEX|Nifty 50"])
        return {"connected": True, "nifty": next(iter(p.values()))}
    except Exception as e:
        return {"connected": False, "why": str(e)}


def ltp(keys: list[str]) -> dict[str, float]:
    d = _get("/v2/market-quote/ltp", instrument_key=",".join(keys))
    return {v.get("instrument_token", k): v["last_price"] for k, v in d.items()}


def quote_depth(key: str) -> dict:
    """Real quote incl. 5-level order-book depth for one instrument."""
    d = _get("/v2/market-quote/quotes", instrument_key=key)
    return next(iter(d.values()))


_INSTR: dict | None = None


def instrument_key(symbol: str) -> str:
    """NSE symbol -> Upstox key. Indices are built in; stocks use Upstox's free instrument file."""
    s = symbol.upper().replace(".NS", "")
    s = RENAMED.get(s, s)
    if s in KEYS:
        return KEYS[s]
    global _INSTR
    if _INSTR is None:
        cache = ROOT / "data" / "upstox_nse.json"
        if cache.exists():
            _INSTR = json.loads(cache.read_text())
        else:
            import httpx
            raw = httpx.get("https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz",
                            timeout=60).content
            rows = json.loads(gzip.decompress(raw))
            _INSTR = {r["trading_symbol"]: r["instrument_key"] for r in rows
                      if r.get("segment") == "NSE_EQ" and r.get("instrument_type") == "EQ"}
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(json.dumps(_INSTR))
    if s not in _INSTR:
        raise KeyError(f"{symbol} not found in Upstox NSE list")
    return _INSTR[s]


def fetch_candles(symbol: str = "^NSEI", interval: str = "15m", days: int = 180) -> pd.DataFrame:
    unit, n = UNITS[interval]
    key = quote(instrument_key(symbol), safe="")
    end = date.today()
    start = end - timedelta(days=days)
    step = CHUNK_DAYS[unit]
    rows, hi = [], end
    while hi >= start:
        lo = max(start, hi - timedelta(days=step - 1))
        try:
            d = _get(f"/v3/historical-candle/{key}/{unit}/{n}/{hi.isoformat()}/{lo.isoformat()}")
            rows += d["candles"]
        except RuntimeError as e:
            if "UDAPI1148" not in str(e):
                raise
        hi = lo - timedelta(days=1)
    if not rows:
        raise RuntimeError("Upstox returned no candles.")
    df = pd.DataFrame(rows).iloc[:, :6]
    df.columns = ["ts", "open", "high", "low", "close", "volume"]
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
    df = df.drop_duplicates("ts").set_index("ts").sort_index().astype(float)
    return df


def quotes(keys: list[str]) -> dict[str, dict]:
    """Batch real quotes (price, VWAP, volume, pending buy/sell qty, 5-level depth). Returns {instrument_token: quote}."""
    out = {}
    for i in range(0, len(keys), 100):
        d = _get("/v2/market-quote/quotes", instrument_key=",".join(keys[i:i + 100]))
        for q in d.values():
            out[q["instrument_token"]] = q
    return out


def intraday_5m(key: str) -> pd.DataFrame:
    """Today's 5-minute candles (incl. the forming one). If today has none (weekend/holiday/before open),
    falls back to the most recent trading day."""
    k = quote(key, safe="")
    rows = _get(f"/v3/historical-candle/intraday/{k}/minutes/5").get("candles", [])
    if not rows:
        end = date.today(); start = end - timedelta(days=7)
        rows = _get(f"/v3/historical-candle/{k}/minutes/5/{end.isoformat()}/{start.isoformat()}").get("candles", [])
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows).iloc[:, :6]
    df.columns = ["ts", "open", "high", "low", "close", "volume"]
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
    df = df.drop_duplicates("ts").set_index("ts").sort_index().astype(float)
    last_day = df.index[-1].date()
    return df[df.index.date == last_day]
