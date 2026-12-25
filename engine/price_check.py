"""Second opinion on prices: compares Yahoo's daily moves with official NSE data (free library: jugaad-data).

The download runs in its own process with a time limit, so a slow or blocked NSE website can never freeze the app
or the daily cloud job. If NSE cannot be reached the race carries on and simply says "not double-checked".
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

SYMBOLS = {"NIFTY": "NIFTYBEES", "GOLD": "GOLDBEES", "US": "MON100"}
NAMES = {"NIFTY": "Nifty fund", "GOLD": "gold fund", "US": "US fund", "IDX": "Nifty index"}
TOLERANCE = 0.01          # the two sources may differ by at most 1 percentage point in a day's move
SECONDS = 60


def download(a: date, b: date) -> dict:
    """Official rows as [day, close, previous close]. Runs only inside the separate process."""
    from jugaad_data import nse
    out, errors = {}, {}
    for k, sym in SYMBOLS.items():
        try:
            d = nse.stock_df(sym, a, b, series="EQ")
            days = (pd.to_datetime(d["DATE"]) + pd.Timedelta(hours=5, minutes=30)).dt.date      # the library gives UTC
            out[k] = sorted([str(x), float(c), float(q)] for x, c, q in zip(days, d["CLOSE"], d["PREV. CLOSE"]))
        except Exception as e:
            errors[k] = f"{type(e).__name__}: {e}"[:150]
    try:
        rows = sorted((str(pd.to_datetime(x["HistoricalDate"], format="%d %b %Y").date()), float(x["CLOSE"]))
                      for x in nse.index_raw("NIFTY 50", a, b))
        out["IDX"] = [[d, c, q] for (_, q), (d, c) in zip(rows, rows[1:])]
    except Exception as e:
        errors["IDX"] = f"{type(e).__name__}: {e}"[:150]
    return {"rows": out, "errors": errors}


def official(a: date, b: date) -> dict:
    """download() in a separate process with a time limit and a fresh cache. Raises if it takes too long or breaks."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([sys.executable, "-W", "ignore", "-m", "engine.price_check", str(a), str(b)], timeout=SECONDS,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, cwd=Path(__file__).resolve().parent.parent,
                           env={**os.environ, "J_CACHE_DIR": tmp})
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["the NSE download failed"])[-1][:200])
    return json.loads(r.stdout.strip().splitlines()[-1])


def compare(p: pd.DataFrame, off: dict) -> dict:
    """Compare each Yahoo move with the official one. Only days that NSE has published are compared."""
    bad, seen = [], {}
    for k, rows in off["rows"].items():
        for prev, now in zip(p.index, p.index[1:]):
            part = [r for r in rows if str(prev.date()) < r[0] <= str(now.date())]
            if not part or part[-1][0] != str(now.date()) or rows[0][0] > str(prev.date()):      # NSE rows do not cover it
                continue
            real = 1.0
            for _, c, q in part:
                real *= c / q
            yahoo = float(p[k].loc[now] / p[k].loc[prev])
            seen[k] = str(now.date())
            if abs(yahoo - real) > TOLERANCE:
                bad.append({"day": str(now.date()), "what": NAMES[k], "yahoo_pct": round((yahoo - 1) * 100, 2), "nse_pct": round((real - 1) * 100, 2)})
    return {"bad": sorted(bad, key=lambda x: x["day"]), "seen": seen, "errors": off.get("errors", {})}


def check(p: pd.DataFrame, get=None) -> dict:
    """Check the last few days of prices. Never raises."""
    p = p.iloc[-6:]
    try:
        res = compare(p, (get or official)(p.index[0].date() - timedelta(days=8), p.index[-1].date()))
    except Exception as e:
        return {"bad": [], "seen": {}, "errors": {"all": f"{type(e).__name__}: {e}"[:200]}, "text": "Prices not double-checked: NSE data could not be reached."}
    last = str(p.index[-1].date()); good = [NAMES[k] for k, d in res["seen"].items() if d == last]; miss = [n for k, n in NAMES.items() if n not in good]
    if res["bad"]:
        b = res["bad"][0]; text = f"Yahoo and NSE disagree on the {b['what']} for {b['day']}: {b['yahoo_pct']}% against {b['nse_pct']}%."
    elif not good:
        text = f"Prices for {last} not double-checked: NSE has no data for that day yet, or could not be reached."
    else:
        text = f"Prices for {last} double-checked with NSE: {', '.join(good)} OK." + (f" Not checked: {', '.join(miss)}." if miss else "")
    return {**res, "text": text}


if __name__ == "__main__":
    print(json.dumps(download(date.fromisoformat(sys.argv[1]), date.fromisoformat(sys.argv[2]))))
