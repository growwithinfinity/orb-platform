from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine import data as D
from engine.backtest import run_backtest
from engine.paper import Session
from engine.strategy import ORBConfig, ORBStrategy

TZ = D.TZ


def day_df(bars, day="2024-03-04"):
    """bars: list of (o,h,l,c) starting 09:15 with 15-min spacing."""
    idx = pd.date_range(f"{day} 09:15", periods=len(bars), freq="15min", tz=TZ)
    return pd.DataFrame(bars, index=idx, columns=["open", "high", "low", "close"])


CFG = dict(slippage_pts=0, commission_pct=0, qty=1, min_range=40, rr=2, sl_mode="range")
# opening range = 3 bars (09:15, 09:30): range 100..160 -> wait, 09:15,09:30 only (<09:45) = 2 bars
OR_BARS = [(110, 150, 100, 140), (140, 160, 120, 150), (150, 155, 140, 150)]  # 09:15, 09:30 = range; 09:45 first trade bar
# range H=160 L=100 (60 pts >= 40)


def test_long_hits_target():
    # 09:45 bar breaks 160 -> entry 160, SL=100, TP=160+120=280
    bars = OR_BARS[:2] + [(150, 170, 150, 168), (168, 290, 168, 285)]
    r = run_backtest(day_df(bars), ORBConfig(**CFG))
    t = r["trades"][0]
    assert (t["side"], t["entry"], t["exit"], t["reason"]) == ("long", 160.0, 280.0, "TARGET")
    assert t["pnl"] == 120.0


def test_short_hits_stop_first_when_both_touched():
    # short entry at 100; SL=160; next bar touches both 160 and TP(-20) -> SL must win
    bars = OR_BARS[:2] + [(110, 112, 95, 98), (98, 165, -30, 50)]
    r = run_backtest(day_df(bars), ORBConfig(**CFG))
    t = r["trades"][0]
    assert (t["side"], t["entry"], t["exit"], t["reason"]) == ("short", 100.0, 160.0, "SL")
    assert t["pnl"] == -60.0


def test_narrow_range_skips_day():
    bars = [(100, 120, 100, 110), (110, 130, 105, 120), (120, 400, 110, 300)]  # range 30 < 40
    assert run_backtest(day_df(bars), ORBConfig(**CFG))["trades"] == []


def test_time_exit_and_one_trade_per_day():
    # enter long, then drift sideways until 14:30 -> TIME exit, and no second entry afterwards
    n = 25                                     # 09:15 .. 15:15
    bars = OR_BARS[:2] + [(150, 162, 150, 161)] + [(161, 170, 150, 160)] * (n - 3)
    r = run_backtest(day_df(bars), ORBConfig(**CFG))
    assert len(r["trades"]) == 1
    t = r["trades"][0]
    assert t["reason"] == "TIME" and t["exit_ts"][11:16] == "14:30"


def test_gap_through_stop_fills_at_open():
    # long at 160, SL 100; next bar opens at 80 (gap down) -> exit at open 80 not 100
    bars = OR_BARS[:2] + [(150, 165, 150, 162), (80, 90, 70, 85)]
    t = run_backtest(day_df(bars), ORBConfig(**CFG))["trades"][0]
    assert t["reason"] == "SL" and t["exit"] == 80.0


def test_costs_reduce_pnl():
    bars = OR_BARS[:2] + [(150, 170, 150, 168), (168, 290, 168, 285)]
    r = run_backtest(day_df(bars), ORBConfig(**{**CFG, "slippage_pts": 2, "commission_pct": 0.03}))
    t = r["trades"][0]
    assert t["pnl"] < 120.0 and t["cost"] > 0


def test_config_validation():
    with pytest.raises(ValueError):
        ORBConfig(sl_mode="nope").validate()
    with pytest.raises(ValueError):
        ORBConfig(or_end="15:00", exit_time="14:30").validate()


def test_paper_session_matches_backtest():
    df = D.synthetic(days=60, seed=3)
    cfg = ORBConfig()
    bt = run_backtest(df, cfg)
    s = Session(cfg, D.bar_minutes(df))
    for ts, o, h, l, c in zip(df.index, df["open"], df["high"], df["low"], df["close"]):
        s.feed(ts.to_pydatetime(), o, h, l, c)
    paper_pnl = round(sum(t["pnl"] for t in s.broker.closed), 2)
    bt_pnl = round(sum(t["pnl"] for t in bt["trades"]), 2)
    assert abs(paper_pnl - bt_pnl) < 1.0       # same code path => same result


def test_csv_loader_roundtrip():
    df = D.synthetic(days=22, seed=1)
    csv = df.reset_index().to_csv(index=False)
    back = D.load_csv(csv)
    assert len(back) == len(df) and D.bar_minutes(back) == 15


def test_api_flow():
    import app as appmod
    from app import app
    appmod.STATE.update({"df": None, "source": None, "paper": None, "last_bt": None})
    c = TestClient(app)
    assert c.post("/api/backtest", json={}).status_code == 400          # no data yet
    assert c.post("/api/data/synthetic", json={"days": 60}).json()["loaded"]
    r = c.post("/api/backtest", json={"config": {"rr": 1.5}}).json()
    assert r["metrics"]["trades"] > 0
    assert c.post("/api/backtest", json={"config": {"rr": -1}}).status_code == 400
    assert c.post("/api/paper/reset", json={}).status_code == 200
    s = c.post("/api/paper/replay", json={"days": 5}).json()
    assert s["bars_seen"] > 0
    assert c.get("/api/live/status").json()["live_enabled"] is False
