import importlib.util
import pathlib
from datetime import datetime

import engine.data as D

spec = importlib.util.spec_from_file_location("fg", pathlib.Path(__file__).parent.parent / "tools" / "fetch_groww.py")
fg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fg)


class FakeGroww:
    EXCHANGE_NSE, SEGMENT_CASH, SEGMENT_FNO, CANDLE_INTERVAL_MIN_15 = "NSE", "CASH", "FNO", "15minute"

    def __init__(self):
        self.calls = []

    def get_historical_candles(self, **kw):
        self.calls.append(kw)
        d0 = datetime.fromisoformat(kw["start_time"]); d1 = datetime.fromisoformat(kw["end_time"])
        out, d = [], d0.replace(hour=9, minute=15)
        while d <= d1:
            if d.weekday() < 5:
                for i in range(25):
                    t = d.replace(hour=9, minute=15) + __import__("datetime").timedelta(minutes=15 * i)
                    out.append([t.strftime("%Y-%m-%dT%H:%M:%S"), 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i, 1000, None])
            d += __import__("datetime").timedelta(days=1)
        return {"candles": out}


def test_chunking_csv_and_loader_roundtrip(tmp_path):
    g = FakeGroww()
    rows = fg.fetch(g, datetime(2024, 1, 1), datetime(2024, 8, 1), sleep=0)
    assert len(g.calls) >= 3                                      # 7 months -> several <=90-day requests
    for c in g.calls:
        span = (datetime.fromisoformat(c["end_time"]) - datetime.fromisoformat(c["start_time"])).days
        assert span <= 90 and c["groww_symbol"] == "NSE-NIFTY" and c["candle_interval"] == "15minute"
    out = tmp_path / "n.csv"
    fg.write_csv(rows, str(out))
    df = D.load_csv(out.read_text())
    assert len(df) == len(rows) and D.bar_minutes(df) == 15
