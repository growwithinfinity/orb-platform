"""Download NIFTY 50 index 15-minute candles from Groww's official Trading API into nifty_15m.csv

Usage (Windows):
    py -m pip install growwapi
    py tools\\fetch_groww.py YOUR_API_KEY YOUR_API_SECRET 2024-01-01 2026-12-01

Facts taken from Groww's docs (groww.in/trade-api/docs/python-sdk):
  * get_historical_candles, Groww symbol for the index is "NSE-NIFTY", candle_interval "15minute"
  * 15-minute data: max 90 days per request, history available from 2020
  * needs an active Trading API subscription; API key + secret need DAILY approval on the
    Groww Cloud API Keys page before the script can get an access token
Then upload nifty_15m.csv in the dashboard (Data -> Upload CSV).
"""
import csv
import sys
import time
from datetime import datetime, timedelta

SYMBOL = "NSE-NIFTY"
CHUNK_DAYS = 90


def fetch(groww, start: datetime, end: datetime, segment=None, sleep: float = 0.4) -> dict:
    """Returns {timestamp_str: (o, h, l, c)} for the whole range, downloading in 90-day chunks."""
    segment = segment or groww.SEGMENT_CASH
    rows: dict = {}
    d0 = start
    while d0 < end:
        d1 = min(d0 + timedelta(days=CHUNK_DAYS - 1), end)
        resp = groww.get_historical_candles(
            exchange=groww.EXCHANGE_NSE, segment=segment, groww_symbol=SYMBOL,
            start_time=d0.strftime("%Y-%m-%d 09:15:00"), end_time=d1.strftime("%Y-%m-%d 15:30:00"),
            candle_interval=groww.CANDLE_INTERVAL_MIN_15)
        for c in resp.get("candles", []):
            rows[str(c[0]).replace("T", " ")] = (c[1], c[2], c[3], c[4])     # ts, o, h, l, c, volume, oi
        print(f"{d0.date()} -> {d1.date()}: total {len(rows)} bars", flush=True)
        d0 = d1 + timedelta(days=1)
        time.sleep(sleep)                                                    # stay far below rate limits
    return rows


def write_csv(rows: dict, out: str) -> None:
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["datetime", "open", "high", "low", "close"])
        for ts in sorted(rows):
            w.writerow([ts, *rows[ts]])


def main(api_key, secret, start, end, out="nifty_15m.csv"):
    from growwapi import GrowwAPI
    groww = GrowwAPI(GrowwAPI.get_access_token(api_key=api_key, secret=secret))
    s, e = datetime.fromisoformat(start), datetime.fromisoformat(end)
    try:
        rows = fetch(groww, s, e)
    except Exception as ex:
        print("First attempt failed:", ex)
        print("Retrying the index with the FNO segment constant...")
        rows = fetch(groww, s, e, segment=groww.SEGMENT_FNO)
    if not rows:
        sys.exit("No candles returned. Check dates, subscription and approval of your API key.")
    write_csv(rows, out)
    print("saved", out, "with", len(rows), "bars")


if __name__ == "__main__":
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    main(*sys.argv[1:5])
