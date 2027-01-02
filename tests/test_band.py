from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from engine import band as B, ready


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))


def candles(days=40, seed=4):
    t = [d + pd.Timedelta(minutes=555 + 15 * i) for d in pd.bdate_range("2026-10-01", periods=days) for i in range(25)]
    c = 25000 * np.exp(np.cumsum(np.random.default_rng(seed).normal(.00005, .0015, len(t))))
    return pd.DataFrame({"close": c}, index=pd.DatetimeIndex(t).tz_localize("Asia/Kolkata"))


NOW = datetime(2027, 1, 30, 20, 0, tzinfo=B.IST)


def test_rule_never_looks_ahead():
    c = B.finished(candles(), NOW); a, b = B.signal(c), B.signal(c.iloc[:600])
    pd.testing.assert_frame_equal(a.iloc[:600], b)
    assert set(a["want"]) == {0, 1}


def test_unfinished_candle_is_dropped():
    d = candles(3); last = d.index[-10]
    now = (last + pd.Timedelta(minutes=14)).to_pydatetime().astimezone(B.IST)
    assert B.finished(d, now).index[-1] == (last - pd.Timedelta(minutes=15)).tz_localize(None)


def test_daily_runs_equal_one_long_run_and_money_adds_up(tmp_path, monkeypatch):
    d = {"nifty": candles(), "bank": candles(seed=9)}
    days = sorted({x.date() for x in d["nifty"].index})
    cut = lambda k: {m: x[x.index.date <= days[k]] for m, x in d.items()}
    B.run(cut(12), NOW)
    for k in range(13, len(days)):
        v, _ = B.run(cut(k), NOW)
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path / "two")); (tmp_path / "two").mkdir()
    B.run(cut(12), NOW); w, msgs = B.run(d, NOW)
    assert v == w and v["finished"] > 3 and len(msgs) >= v["finished"] * 2
    st = B.storage.load(B.FILE, {})
    for q in (st["nifty"], st["bank"]):
        m = 500_000
        for t in q["trades"]:
            m *= 1 + t["pct"] / 100
        if not q["open"]:
            assert abs(m / q["curve"][-1][1] - 1) < .002
        c = B.finished(d[q["id"]], NOW); s = B.signal(c)
        for t in q["trades"]:                               # bought one candle after the signal, at that candle's close
            i = c.index.get_loc(pd.Timestamp(t["bought"]))
            assert s["want"].iloc[i - 1] == 1 and s["want"].iloc[i - 2] == 0 and round(c.iloc[i], 2) == t["entry"]


def test_starts_flat_and_ready_page():
    d = {"nifty": candles(), "bank": candles(seed=9)}
    v, _ = B.run({k: x.iloc[:400] for k, x in d.items()}, NOW)
    assert v["started"] and v["days"] == 0 and not v["open"] and v["money"] == 1_000_000
    assert B.view({})["started"] is False
    B.run(d, NOW)
    r = ready.view({}, {}, {}, B.storage.load(B.FILE, {}))
    assert r["ideas"][0]["id"] == "band"
    assert len(B.now_state(d, NOW)) == 2
