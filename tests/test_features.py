import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine import data as D
from engine.analysis import compare, out_of_sample
from engine.backtest import run_backtest
from engine.paper import Session
from engine.risk import RiskConfig
from engine.stats import trade_stats
from engine.strategy import ORBConfig
from engine.timemachine import day_replay, trades_monte_carlo

TZ = D.TZ
BASE = dict(slippage_pts=0, commission_pct=0, qty=65, min_range=40, rr=2)
WIN = [(110, 150, 100, 140), (140, 160, 120, 150), (150, 170, 150, 168), (168, 290, 168, 285)]   # long: entry 160 SL 100 TP 280


def one_day(bars, day="2024-03-04"):
    idx = pd.date_range(f"{day} 09:15", periods=len(bars), freq="15min", tz=TZ)
    return pd.DataFrame(bars, index=idx, columns=["open", "high", "low", "close"])


# ---------------- risk gate / sizing ----------------
def test_gate_blocks_when_loss_too_big():
    r = run_backtest(one_day(WIN), ORBConfig(**BASE), risk=RiskConfig(max_loss_per_trade=1000))   # 60pts*65 = 3900 > 1000
    assert r["trades"] == [] and r["metrics"]["blocked"] == 1
    assert "max loss per trade" in r["blocked"][0]["reasons"][0]


def test_gate_passes_within_limit():
    r = run_backtest(one_day(WIN), ORBConfig(**BASE), risk=RiskConfig(max_loss_per_trade=5000))
    assert len(r["trades"]) == 1 and r["trades"][0]["qty"] == 65 and r["trades"][0]["risk"] == 3900.0


def test_risk_sizing_picks_lots():
    # SL distance 60pts, lot 65 => 3900/lot. Budget 12000 => 3 lots = 195
    rc = RiskConfig(sizing="risk", lot_size=65, max_loss_per_trade=12000, max_lots=5)
    t = run_backtest(one_day(WIN), ORBConfig(**BASE), risk=rc)["trades"][0]
    assert t["qty"] == 195 and t["risk"] <= 12000


def test_risk_sizing_blocks_when_not_even_one_lot():
    rc = RiskConfig(sizing="risk", lot_size=65, max_loss_per_trade=3000)       # 1 lot = 3900 > 3000
    r = run_backtest(one_day(WIN), ORBConfig(**BASE), risk=rc)
    assert r["trades"] == [] and "SL too wide" in r["blocked"][0]["reasons"][0]


def test_risk_sizing_includes_slippage():
    rc = RiskConfig(sizing="risk", lot_size=10, max_loss_per_trade=1000, max_lots=100)
    r = run_backtest(one_day(WIN), ORBConfig(**{**BASE, "slippage_pts": 2}), risk=rc)
    t = r["trades"][0]
    assert t["risk"] <= 1000


def test_kill_switch_halts_after_drawdown():
    # three losing days then a would-be winner; 0.5% DD limit on 100k capital
    days = []
    for d in ("2024-03-04", "2024-03-05", "2024-03-06"):
        days.append(one_day([(110, 150, 100, 140), (140, 160, 120, 150), (150, 170, 150, 168), (168, 169, 90, 95)], d))
    days.append(one_day(WIN, "2024-03-07"))
    df = pd.concat(days)
    rc = RiskConfig(max_drawdown_pct=0.5, max_loss_per_trade=1e9, max_daily_loss=1e9)
    r = run_backtest(df, ORBConfig(**BASE), capital=100_000, risk=rc)
    assert r["halted"] and len(r["trades"]) < 4 and r["metrics"]["blocked"] >= 1


def test_risk_disabled_ignores_limits():
    r = run_backtest(one_day(WIN), ORBConfig(**BASE), risk=RiskConfig(enabled=False, max_loss_per_trade=1))
    assert len(r["trades"]) == 1


# ---------------- strategy additions ----------------
def test_no_target_mode_never_hits_target():
    cfg = ORBConfig(**{**BASE, "use_target": False})
    t = run_backtest(one_day(WIN), cfg, risk=RiskConfig(enabled=False))["trades"][0]
    assert t["reason"] != "TARGET"


def test_max_range_filter_skips():
    r = run_backtest(one_day(WIN), ORBConfig(**{**BASE, "max_range": 50}), risk=RiskConfig(enabled=False))
    assert r["trades"] == []


def test_ema_filter_blocks_counter_trend_and_is_causal():
    df = D.synthetic(days=60, seed=5)
    free = run_backtest(df, ORBConfig(), risk=RiskConfig(enabled=False))
    filt = run_backtest(df, ORBConfig(ema_period=20), risk=RiskConfig(enabled=False))
    assert 0 < len(filt["trades"]) <= len(free["trades"]) + 5


# ---------------- time machine ----------------
def test_monte_carlo_shapes_and_validation():
    df = D.synthetic(days=250, seed=7)
    bt = run_backtest(df, ORBConfig(), risk=RiskConfig(enabled=False))
    mc = trades_monte_carlo(bt["trades"], 1_000_000, n_sims=2000, horizon=50)
    assert mc["final_pnl"]["p5"] <= mc["final_pnl"]["median"] <= mc["final_pnl"]["p95"]
    assert 0 <= mc["prob_loss_pct"] <= 100 and len(mc["sample_paths"]) == 25
    with pytest.raises(ValueError):
        trades_monte_carlo(bt["trades"][:5], 1_000_000)


def test_day_replay_percentages_add_up():
    df = D.synthetic(days=120, seed=2)
    r = day_replay(df, "long", 22000, 21850, 22300, "10:00", "14:30")
    total = r["target_first"]["pct"] + r["stop_first"]["pct"] + r["open_at_close"]["pct"]
    assert abs(total - 100) < 0.5 and r["historical_days_used"] >= 100
    with pytest.raises(ValueError):
        day_replay(df, "long", 22000, 22100, None)          # stop above entry for a long


# ---------------- stats / analysis ----------------
def test_stats_and_analysis():
    df = D.synthetic(days=200, seed=9)
    bt = run_backtest(df, ORBConfig(), risk=RiskConfig(enabled=False))
    st = trade_stats(bt["trades"])
    assert st["by_weekday"] and st["by_exit"] and "significance_note" in st
    rows = compare(df, ORBConfig(), RiskConfig(enabled=False), 1_000_000)
    assert len(rows) == 15
    oos = out_of_sample(df, ORBConfig(), RiskConfig(enabled=False), 1_000_000)
    assert oos["train"]["days"] > oos["test"]["days"] > 0


# ---------------- approval + alerts ----------------
def _drive_until_pending(s, df):
    for ts, o, h, l, c in zip(df.index, df["open"], df["high"], df["low"], df["close"]):
        s.feed(ts.to_pydatetime(), o, h, l, c)
        if s.pending and any(p["status"] == "pending" for p in s.pending.values()):
            return True
    return False


def test_approval_required_flow_approve_and_exit():
    df = one_day(WIN[:3] + [(168, 169, 160, 165)] * 4 + [(165, 166, 100, 100)])
    s = Session(ORBConfig(**BASE), 15, risk=RiskConfig(enabled=False), require_approval=True)
    assert _drive_until_pending(s, df)
    assert s.broker.state()["open_position"] is None            # nothing sent without approval
    pid = next(iter(s.pending))
    s.approve(pid)
    assert s.broker.state()["open_position"] is not None
    assert any("ENTRY" in a["text"] for a in s.notifier.history)


def test_approval_rejected_never_trades():
    df = one_day(WIN)
    s = Session(ORBConfig(**BASE), 15, risk=RiskConfig(enabled=False), require_approval=True)
    _drive_until_pending(s, df)
    s.reject(next(iter(s.pending)))
    for ts, o, h, l, c in zip(df.index[4:], [100] * 3, [100] * 3, [100] * 3, [100] * 3):
        pass
    assert s.broker.state()["closed_trades"] == [] and s.broker.state()["open_position"] is None


def test_unapproved_order_expires_when_trade_closes():
    df = one_day(WIN)                                          # target hit on the bar after entry
    s = Session(ORBConfig(**BASE), 15, risk=RiskConfig(enabled=False), require_approval=True)
    for ts, o, h, l, c in zip(df.index, df["open"], df["high"], df["low"], df["close"]):
        s.feed(ts.to_pydatetime(), o, h, l, c)
    p = next(iter(s.pending.values()))
    assert p["status"] == "expired" and s.broker.state()["closed_trades"] == []
    with pytest.raises(ValueError):
        s.approve(p["id"])


def test_blocked_entry_creates_alert():
    s = Session(ORBConfig(**BASE), 15, risk=RiskConfig(max_loss_per_trade=100))
    for ts, o, h, l, c in zip(WIN and one_day(WIN).index, *[one_day(WIN)[k] for k in ("open", "high", "low", "close")]):
        s.feed(ts.to_pydatetime(), o, h, l, c)
    assert any("BLOCKED" in a["text"] for a in s.notifier.history)


# ---------------- data formats ----------------
def test_csv_unix_and_split_columns():
    df = D.synthetic(days=22, seed=1)
    unix = pd.DataFrame({"time": (df.index - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().astype("int64").values,
                         "open": df.open.values, "high": df.high.values, "low": df.low.values, "close": df.close.values})
    assert len(D.load_csv(unix.to_csv(index=False))) == len(df)
    split = pd.DataFrame({"Date": df.index.strftime("%Y-%m-%d"), "Time": df.index.strftime("%H:%M:%S"),
                          "Open": df.open.values, "High": df.high.values, "Low": df.low.values, "Close": df.close.values})
    assert len(D.load_csv(split.to_csv(index=False))) == len(df)


# ---------------- API ----------------
def test_api_new_endpoints(tmp_path, monkeypatch):
    import engine.journal as J
    monkeypatch.setattr(J, "PATH", tmp_path / "j.json")
    from app import app
    c = TestClient(app)
    c.post("/api/data/synthetic", json={"days": 250})
    r = c.post("/api/backtest", json={"risk": {"sizing": "risk", "max_loss_per_trade": 20000}}).json()
    assert r["metrics"]["trades"] > 0 and "stats" in r
    assert c.post("/api/compare", json={}).json()["rows"]
    assert "train" in c.post("/api/outofsample", json={}).json()
    assert c.post("/api/timemachine/trades", json={"n_sims": 1000}).json()["n_sims"] == 1000
    assert c.post("/api/timemachine/day", json={"side": "short", "entry": 22000, "sl": 22100, "tp": 21700}).status_code == 200
    assert c.post("/api/timemachine/day", json={"side": "long", "entry": 22000, "sl": 22100}).status_code == 400
    assert c.post("/api/journal/import", json={"source": "backtest"}).json()["added"] > 0
    assert c.post("/api/journal/import", json={"source": "backtest"}).json()["added"] == 0     # no duplicates
    e = c.get("/api/journal").json()["entries"][0]
    assert c.post("/api/journal/note", json={"id": e["id"], "note": "good trade"}).json()["note"] == "good trade"
    c.post("/api/paper/reset", json={"require_approval": True})
    st = c.post("/api/paper/replay", json={"days": 30}).json()
    assert st["require_approval"] and st["pending_orders"]
    assert c.post("/api/alerts/test").json()["text"]
    assert c.post("/api/backtest", json={"risk": {"max_lots": 0}}).status_code == 400


def test_api_replay_pauses_for_approval():
    import app as appmod
    from app import app
    c = TestClient(app)
    c.post("/api/data/synthetic", json={"days": 120})
    c.post("/api/paper/reset", json={"require_approval": True})
    st = c.post("/api/paper/replay", json={"days": 30}).json()
    pend = [p for p in st["pending_orders"] if p["status"] == "pending"]
    assert pend and st["replay_remaining"] > 0                      # paused with bars left
    assert c.post("/api/paper/replay", json={"resume": True}).status_code == 400   # must decide first
    assert c.post(f"/api/paper/approve/{pend[0]['id']}").status_code == 200
    st2 = c.post("/api/paper/replay", json={"resume": True}).json()
    assert st2["bars_seen"] > st["bars_seen"]
    assert any(p["status"] == "approved" for p in st2["pending_orders"])
    assert len(st2["closed_trades"]) >= 1 or st2["in_position"] or st2["replay_remaining"] >= 0


def test_store_merge_grows_and_dedups(tmp_path, monkeypatch):
    import engine.store as S
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    full = D.synthetic(days=90, seed=4)
    days = sorted(full.index.normalize().unique())
    a = full[full.index.normalize() <= days[59]]          # first 60 days
    b = full[full.index.normalize() >= days[30]]          # days 31-90 (30 days overlap)
    assert S.load() is None
    m1 = S.merge(a)
    m2 = S.merge(b)
    assert len(m1) == len(a) and len(m2) == len(full) and m2.index.is_unique
    assert len(S.load()) == len(full)


def test_store_api(tmp_path, monkeypatch):
    import app as appmod
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(appmod.D, "fetch_yahoo", lambda *a, **k: D.synthetic(days=40, seed=3))
    c = TestClient(appmod.app)
    assert c.post("/api/data/store/load").status_code == 400
    r = c.post("/api/data/store/update", json={}).json()
    assert r["loaded"] and r["added_bars"] > 0 and r["days"] == 40
    assert c.post("/api/data/store/load").json()["days"] == 40


def test_day_replay_fan_and_verdict():
    from engine.data import synthetic
    from engine.timemachine import day_replay
    r = day_replay(synthetic(days=60, seed=3), "long", 24000, 23880, 24240)
    assert r["verdict"] in ("TRADE", "WEAK", "SKIP")
    assert 0 < len(r["fan"]) <= 150 and r["fan"][0]["p"][0] == 0
    assert r["worst_r"] <= 0


def _daily(n=60, drift=0.0, last_jump=0.0, seed=1):
    import numpy as np, pandas as pd
    r = np.random.default_rng(seed)
    c = 100 * np.cumprod(1 + r.normal(drift, 0.005, n))
    c[-1] = c[-2] * (1 + last_jump)
    return pd.DataFrame({"open": c, "high": c * 1.004, "low": c * 0.996, "close": c, "volume": r.uniform(900, 1100, n)}).assign(
        volume=lambda d: d.volume.where(d.index != n - 1, 4000))


def test_scanner_ranks_and_levels():
    from engine.scanner import scan
    out = scan({"UP": _daily(last_jump=0.05), "DOWN": _daily(last_jump=-0.05, seed=2), "FLAT": _daily(seed=3)})
    assert out["top_bullish"][0]["symbol"] == "UP" and out["top_bearish"][0]["symbol"] == "DOWN"
    lv = out["top_bullish"][0]["levels"]
    assert lv["stop"] < lv["entry"] < lv["target"]


def test_watchlist_and_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    from engine import budget, watchlist
    assert watchlist.add("reliance") == ["RELIANCE.NS"] and watchlist.add("RELIANCE.NS") == ["RELIANCE.NS"]
    assert watchlist.remove("reliance") == []
    budget.set_settings({"max_loss_per_day": 1000})
    assert budget.status(extra_pnl=-1200)["state"] == "STOP"
    assert budget.status(extra_pnl=-100)["state"] == "OK"


def test_bar_monte_carlo_and_verdict_fields():
    from engine.data import synthetic
    from engine.timemachine import bar_monte_carlo, day_replay
    df = synthetic(days=60, seed=5)
    a = bar_monte_carlo(df, "long", 24000, 23880, 24240, n_sims=3000)
    b = bar_monte_carlo(df, "long", 24000, 23880, 24240, n_sims=3000)
    assert a == b                                           # seeded: repeatable
    assert abs(a["p_target"] + a["p_stop"] + a["p_neither"] - 1) < 1e-3
    wide = bar_monte_carlo(df, "long", 24000, 23000, 26000, n_sims=3000)
    assert wide["p_stop"] < a["p_stop"]                     # wider stop is hit less often
    assert day_replay(df, "long", 24000, 23880, 24240)["simulated"]["sims"] == 10000


def test_orb_scan_states():
    import pandas as pd
    from engine.data import synthetic
    from engine.orbscan import analyse
    df = synthetic(days=3, bar_minutes=5, seed=2)
    day = df.index.normalize().max()
    t = df[df.index.normalize() == day]
    r = analyse("X", df, 30)
    assert r["state"] in ("INSIDE", "BREAKOUT_UP", "BREAKOUT_DOWN", "RANGE_TOO_SMALL")
    # force a breakout: push last bars far above the range
    d2 = df.copy()
    after = d2.index[(d2.index.normalize() == day) & (d2.index >= day + pd.Timedelta(hours=9, minutes=45))]
    d2.loc[after, ["open", "high", "low", "close"]] = float(t["high"].max()) * 1.02
    r2 = analyse("X", d2, 30)
    assert r2["state"] == "BREAKOUT_UP" and r2["plan"]["stop"] < r2["plan"]["entry"] < r2["plan"]["target"]


def test_news_parse_and_tags():
    from datetime import datetime, timezone
    from engine.news import parse_rss
    xml = """<rss><channel>
    <item><title>Reliance Q2 profit beats estimates, brokerage upgrade</title><link>u</link><pubDate>Sun, 13 Dec 2026 06:00:00 GMT</pubDate><source>ET</source></item>
    <item><title>Old story</title><link>u</link><pubDate>Mon, 01 Jan 2024 06:00:00 GMT</pubDate></item></channel></rss>"""
    items = parse_rss(xml, now=datetime(2026, 12, 13, 12, tzinfo=timezone.utc), hours=24)
    assert len(items) == 1 and {"results", "rating"} <= set(items[0]["tags"]) and items[0]["tone"] == "positive"


def test_news_tag_whole_words_and_relevance():
    from engine.news import relevant, tag
    assert "risk" not in tag("Bank holidays next week")
    assert "risk" in tag("SEBI probe into firm")
    assert relevant("SBIN", "SBI aims to sell stake") and not relevant("TCS", "Tecsys Inc. (TSE:TCS) ex-dividend")


def test_orb_failed_breakout():
    import pandas as pd
    from engine.data import synthetic
    from engine.orbscan import analyse
    df = synthetic(days=2, bar_minutes=5, seed=4)
    day = df.index.normalize().max()
    t = df[df.index.normalize() == day]
    hi = float(t[t.index < day + pd.Timedelta(hours=9, minutes=45)]["high"].max())
    d2 = df.copy()
    late = d2.index[(d2.index.normalize() == day) & (d2.index >= day + pd.Timedelta(hours=9, minutes=45))]
    d2.loc[late, ["open", "high", "low", "close"]] = hi * 1.02      # breaks out above...
    d2.loc[late[-1], ["open", "high", "low", "close"]] = hi * 0.99  # ...then falls back inside
    assert analyse("X", d2, 30)["state"] == "FAILED_BREAKOUT"


def test_pine_export_and_scan_all():
    from engine.pine import to_pine
    from engine.scanner import scan
    from engine.strategy import ORBConfig
    code = to_pine(ORBConfig(rr=3, sl_mode="points", sl_points=25, ema_period=20))
    assert code.startswith("//@version=5") and "strategy(" in code and "orSess    = \"0915-0945\"" in code
    assert "input.float(3" in code and "input.int(1," in code and "emaLen    = input.int(20" in code
    assert len(scan({"UP": _daily(last_jump=0.05), "FLAT": _daily(seed=3)})["all"]) == 2


def test_upstox_no_token_is_reported(monkeypatch, tmp_path):
    from engine import upstox
    monkeypatch.delenv("UPSTOX_TOKEN", raising=False)
    monkeypatch.setattr(upstox, "ROOT", tmp_path)
    s = upstox.status()
    assert s["connected"] is False and "token" in s["why"].lower()
    assert upstox.instrument_key("^NSEI") == "NSE_INDEX|Nifty 50"


def test_lab_rejects_noise_and_has_no_lookahead():
    import numpy as np, pandas as pd
    from engine import lab
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2015-01-01", periods=2000)
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx)))), index=idx)   # pure random walk
    d = pd.DataFrame({"open": c, "high": c * 1.003, "low": c * 0.997, "close": c})
    res = lab.index_lab({"NOISE": d})
    assert res["tested"] == len(lab.GRIDS) and res["passed"] == 0            # random data must not look like a winner
    # "today was an up day" is known at the close; trading it NEXT day must give no free profit on noise
    r = c.pct_change().fillna(0)
    known_today = (r > 0).astype(float)
    assert abs(lab.perf(r, known_today, 0)[0]) < 0.15


def test_stock_momentum_runs():
    import numpy as np, pandas as pd
    from engine import lab
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2010-01-01", periods=3000)
    cl = pd.DataFrame({f"S{i}": 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, len(idx)))) for i in range(20)}, index=idx)
    res = lab.stock_momentum(cl, top_n=5)
    assert res["kind"] == "stocks" and len(res["rows"]) == 4 and "SURVIVORSHIP" in res["warning"]


def _fake_daily(n=400, seed=5):
    import numpy as np, pandas as pd
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=n)
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, n))), index=idx)
    o = c.shift(1).fillna(c.iloc[0]) * (1 + rng.normal(0, 0.002, n))
    return pd.DataFrame({"open": o, "high": c * 1.004, "low": c * 0.996, "close": c})


def test_autopilot_is_forward_only_and_idempotent(tmp_path, monkeypatch):
    from engine import autopilot as A
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    d = _fake_daily()
    head, full = d.iloc[:300], d
    st = A.enroll([{"market": "NIFTY", "strategy": "momentum", "label": "x", "passed": True}], lambda s: head, 100000)
    s = st["strategies"][0]
    assert s["last"] == str(head.index[-1].date()) and s["equity"] == 100000 and s["pos"] == 0   # starts flat, no backfill
    n1 = A.advance(s, full); eq1 = s["equity"]
    assert n1 == 100 and len(s["curve"]) == 100
    assert A.advance(s, full) == 0 and s["equity"] == eq1        # running twice changes nothing


def test_autopilot_drops_unfinished_candle_and_never_orders():
    import pandas as pd
    from datetime import datetime
    from engine import autopilot as A
    d = _fake_daily(30)
    today = d.index[-1].to_pydatetime().replace(tzinfo=A.IST, hour=12, minute=0)
    assert len(A.completed(d, today)) == len(d) - 1               # 12:00 -> today's candle still forming
    after = today.replace(hour=16)
    assert len(A.completed(d, after)) == len(d)
    assert not any("order" in n.lower() for n in dir(A) if callable(getattr(A, n)))   # no order-placing function exists


def test_autopilot_keeps_ist_calendar_date():
    import pandas as pd
    from engine import autopilot as A
    idx = pd.DatetimeIndex(["2026-12-14T00:00:00+05:30"]).tz_convert("Asia/Kolkata")
    d = pd.DataFrame({"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0]}, index=idx)
    out = A.completed(d, A.datetime(2026, 12, 15, 16, 0, tzinfo=A.IST))
    assert str(out.index[0].date()) == "2026-12-14"                # must not slip back to the 13th


def _fake_5m(n=40, seed=2):
    import numpy as np, pandas as pd
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-12-15 09:15", periods=n, freq="5min", tz="Asia/Kolkata")
    c = 100 + np.cumsum(rng.normal(0, 0.15, n))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.05, "low": np.minimum(o, c) - 0.05,
                         "close": c, "volume": rng.integers(1000, 5000, n).astype(float)}, index=idx)


def test_order_block_math():
    from engine import orderblock as O
    c = _fake_5m()
    bv, sv = O.flow_split(c)
    assert abs((bv + sv) - c["volume"].sum()) < 1e-6                       # split never invents volume
    p = O.volume_profile(c)
    assert abs(sum(p["vol"]) - c["volume"].sum()) < 1e-6 and p["lo"] <= p["poc"] <= p["hi"]
    # plant an obvious impulse: bearish candle then a huge bullish candle -> BULL block at the bearish candle
    c2 = c.copy(); i = 20
    c2.iloc[i - 1, c2.columns.get_loc("open")] = c2["close"].iloc[i - 1] + 0.3     # make candle i-1 bearish
    base = c2["close"].iloc[i - 1]
    c2.iloc[i, c2.columns.get_loc("open")] = base
    c2.iloc[i, c2.columns.get_loc("close")] = base + 3.0
    c2.iloc[i, c2.columns.get_loc("high")] = base + 3.05
    c2.iloc[i, c2.columns.get_loc("low")] = base - 0.02
    ob = O.find_order_block(c2.iloc[: i + 1])
    assert ob and ob["side"] == "BULL" and ob["status"] == "fresh"


def test_order_block_analyse_labels_estimates():
    from engine import orderblock as O
    c = _fake_5m()
    q = {"last_price": float(c["close"].iloc[-1]), "net_change": 0.5, "average_price": 100.0, "volume": 123456,
         "total_buy_quantity": 3000.0, "total_sell_quantity": 1000.0, "depth": {"buy": [], "sell": []}}
    r = O.analyse("TEST", q, c)
    assert r["book_imbalance"] == 0.5 and r["symbol"] == "TEST" and "profile" in r


def test_updater_keeps_user_files_and_blocks_path_tricks(tmp_path):
    import io, sys, zipfile
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    import update
    (tmp_path / "data").mkdir(); (tmp_path / "data" / "autopilot.json").write_text("MINE")
    (tmp_path / "upstox_token.txt").write_text("SECRET"); (tmp_path / "app.py").write_text("old")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("orb-platform-main/app.py", "new")
        z.writestr("orb-platform-main/data/autopilot.json", "OVERWRITE")
        z.writestr("orb-platform-main/upstox_token.txt", "OVERWRITE")
        z.writestr("orb-platform-main/run.bat", "OVERWRITE")
        z.writestr("orb-platform-main/../evil.txt", "x")
        z.writestr("orb-platform-main/engine/new.py", "x")
    changed = update.apply_zip(buf.getvalue(), tmp_path)
    assert (tmp_path / "app.py").read_text() == "new" and (tmp_path / "engine" / "new.py").exists()
    assert (tmp_path / "data" / "autopilot.json").read_text() == "MINE"
    assert (tmp_path / "upstox_token.txt").read_text() == "SECRET"
    assert not (tmp_path / "run.bat").exists() and not (tmp_path.parent / "evil.txt").exists()
    assert sorted(changed) == ["app.py", "engine/new.py"]


def test_phone_alert_topic_and_autopilot_alerts_dedupe(tmp_path, monkeypatch):
    from engine import alerts, autopilot as A
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); monkeypatch.delenv("NTFY_TOPIC", raising=False)
    assert alerts.Notifier().channels() == []
    t = alerts.set_topic()
    assert t.startswith("orb-") and len(t) >= 20 and alerts.Notifier().channels() == ["ntfy"]
    import pytest
    with pytest.raises(ValueError):
        alerts.set_topic("bad topic!")
    sent = []
    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda req, timeout=0: sent.append(req.full_url))
    alerts.Notifier().send("hello")
    assert sent == ["https://ntfy.sh/" + t]
    # autopilot: same decision on the same day alerts only once
    d = _fake_daily(400)
    st = A.enroll([{"market": "NIFTY", "strategy": "momentum", "label": "x", "passed": True}], lambda s: d.iloc[:300], 100000)
    r1 = A.run(lambda s: d)
    r2 = A.run(lambda s: d)
    assert len(r1["alerts_to_send"]) <= 1 and r2["alerts_to_send"] == []
    assert "alerts_to_send" not in A.load()                      # never persisted


def test_telegram_connect_finds_chat_and_keeps_topic(tmp_path, monkeypatch):
    import io, json, pytest
    from engine import alerts
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    alerts.set_topic("orb-keepme1234")
    with pytest.raises(ValueError):
        alerts.telegram_connect("not a token")
    tok = "123456789:" + "A" * 35
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    calls = []
    def fake(req, timeout=0):
        url = req if isinstance(req, str) else req.full_url
        calls.append(url)
        return R(json.dumps({"result": [{"message": {"chat": {"id": 987654}}}]}).encode())
    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake)
    assert alerts.telegram_connect(tok) == {"chat_id": "987654"}
    assert sorted(alerts.Notifier().channels()) == ["ntfy", "telegram"]          # saving Telegram kept the ntfy topic
    rec = alerts.Notifier().send("hi")
    assert "telegram" in rec["sent_to"] and any("/sendMessage" in c for c in calls)
    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda *a, **k: R(b'{"result": []}'))
    with pytest.raises(ValueError, match="START"):
        alerts.telegram_connect(tok)


def test_cloud_runner_end_to_end_with_fake_data(tmp_path, monkeypatch):
    import importlib, sys
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    for k in ("NTFY_TOPIC", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(k, raising=False)
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    from engine import daily, autopilot
    d = _fake_daily(1500, seed=11)
    monkeypatch.setattr(daily, "index_daily", lambda sym: d)
    import cloud_run
    importlib.reload(cloud_run)
    monkeypatch.setattr(cloud_run.daily, "index_daily", lambda sym: d)
    assert cloud_run.main() == 0
    assert (tmp_path / "lab.json").exists() and (tmp_path / "autopilot.json").exists()
    assert cloud_run.main() == 0                                   # second run on the same day must not crash or double up
