"""Download Nifty 50 15-minute candles from Zerodha Kite Connect into nifty_15m.csv

Usage (Windows):   py tools\\fetch_zerodha.py YOUR_API_KEY YOUR_ACCESS_TOKEN 2024-01-01 2026-12-01
Needs:  pip install kiteconnect
Then upload nifty_15m.csv in the dashboard (Data -> Upload CSV).
Zerodha limits each historical request, so this script downloads in 90-day chunks.
"""
import csv
import sys
from datetime import datetime, timedelta

from kiteconnect import KiteConnect

NIFTY_50_TOKEN = 256265          # NSE index "NIFTY 50"


def main(api_key, access_token, start, end, out="nifty_15m.csv"):
    kite = KiteConnect(api_key=api_key)
    kite.set_access_token(access_token)
    d0, d1 = datetime.fromisoformat(start), datetime.fromisoformat(end)
    rows = {}
    while d0 < d1:
        d_end = min(d0 + timedelta(days=90), d1)
        for c in kite.historical_data(NIFTY_50_TOKEN, d0, d_end, "15minute"):
            rows[c["date"]] = c
        print("downloaded up to", d_end.date(), "total bars:", len(rows))
        d0 = d_end + timedelta(minutes=1)
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["datetime", "open", "high", "low", "close"])
        for k in sorted(rows):
            c = rows[k]
            w.writerow([c["date"].isoformat(), c["open"], c["high"], c["low"], c["close"]])
    print("saved", out)


if __name__ == "__main__":
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    main(*sys.argv[1:5])
