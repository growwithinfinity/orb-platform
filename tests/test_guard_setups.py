from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine import data as D, guard as G, setup_lab as L, setups as S, tools as T
from engine.paper import Session
from engine.risk import RiskConfig
from engine.strategy import ORBConfig


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ORB_NO_BG", "1")


def at(hm, day=29):
    h, m = hm.split(":")
    return datetime(2026, 12, day, int(h), int(m), tzinfo=G.IST)      # 29 Dec 2026 is a Tuesday


# ---------------- Guard: the full-day example from the PDF ----------------
def test_pdf_day():
    G.change({}, at("09:10"))
    assert G.ask(500, at("10:20"), take=True)["allowed"]
    G.close_trade(-550, at("10:45"))
    assert G.view(at("10:46"))["left"] == 450
    assert "break after a loss" in G.ask(400, at("10:50"))["reasons"][0]
    assert "only Rs 450" in G.ask(500, at("11:30"))["reasons"][0]
    assert G.ask(400, at("11:40"), take=True)["allowed"]
    s = G.close_trade(-450, at("12:15"))
    assert s["state"] == "LOCKED" and s["left"] == 0 and s["message"]
    r = G.ask(10, at("12:20"), take=True)
    assert not r["allowed"] and r["trades"] == 2                       # a blocked trade is not counted
    assert G.view(at("09:20", 30))["state"] == "NORMAL"                # new day (loaded from disk = survives a restart)


def test_blocks():
    g = G.Guard()
    assert g.check(at("10:00"), None) == ["no stop loss"]
    assert g.check(at("10:00"), float("nan")) == ["no stop loss"]
    assert "more than your" in g.check(at("10:00"), 501)[0]
    assert "no new trade after" in g.check(at("14:30"), 100)[0]
    assert "old or missing" in g.check(at("10:00"), 100, data_ok=False)[0]
    g.entry(at("10:00")); g.exit(at("10:30"), 900); g.entry(at("11:00"))
    assert g.left() == 1000                                            # profit never raises the limit
    assert "trade limit" in g.check(at("11:30"), 100)[0]


def test_market_closed_and_open_trade():
    G.change({}, at("09:10"))
    assert "market is closed" in G.ask(100, at("08:00"))["reasons"][-1]
    assert G.ask(100, at("10:00"), take=True)["allowed"]
    assert "already have an open trade" in G.ask(100, at("10:05"))["reasons"][-1]
    with pytest.raises(ValueError):
        G.close_trade(float("nan"), at("10:10"))
    G.close_trade(50, at("15:29"))
    with pytest.raises(ValueError):
        G.close_trade(50, at("15:29"))


def test_looser_waits_stricter_now():
    G.change({}, at("09:10"))
    s = G.change({"daily_loss": 5000, "max_trades": 1, "last_entry": "14:45", "cooldown_min": 30}, at("11:00"))
    assert s["settings"]["daily_loss"] == 1000 and s["settings"]["max_trades"] == 1 and s["settings"]["cooldown_min"] == 30
    assert s["pending"]["daily_loss"] == {"value": 5000.0, "from": "2026-12-30"} and "last_entry" in s["pending"]
    G.ask(100, at("11:05"))                                            # saving in between must not apply it early
    assert G.view(at("15:00"))["settings"]["daily_loss"] == 1000
    s = G.view(at("09:00", 30))
    assert s["settings"]["daily_loss"] == 5000 and s["settings"]["last_entry"] == "14:45" and not s["pending"]
    for bad in ({"daily_loss": -1}, {"max_trades": 0}, {"max_trades": 1.5}, {"last_entry": "15:20"}, {"daily_loss": "nan"}):
        with pytest.raises(ValueError):
            G.change(bad, at("09:00", 30))


def test_friday_change_starts_monday():
    assert G.next_trading_day(datetime(2027, 1, 1).date()).isoformat() == "2027-01-04"


def test_weekly_lock_and_reset():
    g = G.Guard({"daily_loss": 1000, "weekly_loss": 1500})
    g.exit(at("10:00", 28), -900); g.exit(at("10:00", 29), -700)
    assert g.status()["state"] == "LOCKED" and "weekly" in g.st["why"]
    assert "weekly" in g.check(at("10:00", 30), 10)[0]
    assert g.check(datetime(2027, 1, 4, 10, tzinfo=G.IST), 100) == []


def test_used_bar_starts_at_zero():
    g = G.Guard({"daily_loss": 5000, "weekly_loss": 3000}); g.roll(at("10:00"))
    assert g.status()["used_pct"] == 0 and g.status()["left"] == 3000
    g.exit(at("10:30"), -1500)
    assert g.status()["used_pct"] == 50


# ---------------- Guard inside paper trading ----------------
def play(bars, guard, approval=False):
    s = Session(ORBConfig(slippage_pts=0, commission_pct=0, qty=65, min_range=40, rr=2), 15, risk=RiskConfig(max_loss_per_trade=1e6), guard=guard, require_approval=approval)
    for ts, b in zip(pd.date_range("2024-03-04 09:15", periods=len(bars), freq="15min", tz=D.TZ), bars):
        s.feed(ts.to_pydatetime(), *b)
    return s


BARS = [(110, 150, 100, 140), (140, 160, 120, 150), (150, 170, 150, 168), (168, 169, 128, 130), (130, 150, 128, 148)]  # long at 160, stop 100


def test_paper_guard_blocks_big_risk_and_leaves_no_trade():
    s = play(BARS, G.Guard())                                          # risk 60 x 65 = 3,900 > 500
    assert not s.broker.orders and not s.ex.trades and "Guard" in s.ex.blocked[0]["reasons"][0]


def test_paper_guard_closes_at_limit():
    s = play(BARS, G.Guard({"daily_loss": 4000, "risk_per_trade": 1e6, "weekly_loss": 1e6}))
    assert s.broker._open["side"] == "long"                            # down 1,950 at worst: still inside 4,000
    s = play(BARS, G.Guard({"daily_loss": 3950, "risk_per_trade": 1e6, "weekly_loss": 1e6}))
    s.guard.s["daily_loss"] = 700                                      # limit is now below the open loss (148 vs 160 = -780)
    s.feed(pd.Timestamp("2024-03-04 10:30", tz=D.TZ).to_pydatetime(), 148, 150, 147, 148)
    assert s.broker._open is None and s.broker.closed[-1]["reason"] == "GUARD" and s.guard.status()["state"] == "LOCKED"


def test_paper_approval_asks_guard_again():
    s = play(BARS[:3], G.Guard({"daily_loss": 1e6, "risk_per_trade": 1e6, "weekly_loss": 1e6}), approval=True)
    s.guard.st.update(locked=True, why="daily loss limit reached")
    with pytest.raises(ValueError, match="Guard says no"):
        s.approve(1)
    assert not s.broker.orders


# ---------------- setups ----------------
def walk(days, seed, bars=75, step=5):
    """Random prices with no edge at all."""
    g = np.random.default_rng(seed); n = days * bars
    x = g.normal(0, .001 / 20 ** .5, (n, 20)); x[::bars, 0] += g.normal(0, .003, days)
    p = np.log(24000) + np.cumsum(x.ravel()).reshape(n, 20)
    o = np.r_[np.log(24000), p[:-1, -1]]; o[::bars] = p[::bars, 0]
    a = np.exp(np.c_[o, p])
    ix = pd.DatetimeIndex([t + pd.Timedelta(minutes=555 + step * i) for t in pd.bdate_range("2023-01-02", periods=days, tz=D.TZ) for i in range(bars)])
    return pd.DataFrame({"open": a[:, 0], "high": a.max(1), "low": a.min(1), "close": a[:, -1]}, index=ix)


def test_no_setup_uses_the_future():
    d = walk(300, 3); day = L.to_daily(walk(900, 4, 5, 75))
    for key, v in S.SETUPS.items():
        data = day if v[2] == "1d" else d
        full = v[3](S.Bars.of(data, v[2] != "1d"))
        for frac in (.31, .57, .83):
            cut = int(len(data) * frac) + 7
            part = v[3](S.Bars.of(data.iloc[:cut], v[2] != "1d"))
            key_of = lambda s: (int(s[0]), round(float(s[1]), 4), str(s[2])[:12])
            assert {key_of(s) for s in full if s[0] < cut} == {key_of(s) for s in part}, key


def test_random_prices_do_not_pass():
    for seed in (1, 2):
        r = L.run(walk(615, seed), L.to_daily(walk(2500, seed + 50, 5, 75)))
        assert r["passed"] == 0 and r["ai"]["verdict"] != "PASS"
        big = [x for x in r["rows"] if x["trades"] > 150]
        assert len(big) >= 5 and all(abs(x["before_costs"]) < .35 for x in big)


def test_a_real_edge_can_pass():
    d = walk(615, 9)                                                   # after the first 15 minutes, push price in the breakout direction
    p = d.to_numpy().copy()
    for a in range(0, len(p), 75):
        k = next((j for j in range(3, 70) if p[a + j, 3] > p[a:a + 3, 1].max() or p[a + j, 3] < p[a:a + 3, 2].min()), None)
        if k:
            up = 1 if p[a + k, 3] > p[a:a + 3, 1].max() else -1
            p[a + k + 1:a + 75] += (up * np.arange(0, 74 - k) * 8)[:, None]
    row = next(x for x in L.run(pd.DataFrame(p, d.index, d.columns), None)["rows"] if x["key"] == "orb")
    assert row["verdict"] == "PASS", row["why"]


def bars(rows, start="2026-12-29 09:15"):
    return S.Bars.of(pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype=float, index=pd.date_range(start, periods=len(rows), freq="5min", tz=D.TZ)))


def test_simulator_is_careful():
    b = bars([(20000, 20001, 19999, 20000)] * 3 + [(20000, 20100, 19900, 20000)] + [(20000, 20001, 19999, 20000)] * 3)
    t = L.simulate(b, [(2, 19950, ("R", 1.0))])[0]
    assert t["why"] == "stop" and t["gross"] == -1 and t["r"] < -1     # both touched: counted as a loss, plus costs
    b = bars([(20000, 20001, 19999, 20000)] * 4 + [(19800, 19810, 19790, 19800)])
    assert L.simulate(b, [(1, 19900, ("R", 2.0))])[0]["gross"] == -2   # gap through the stop costs more than 1R
    assert not L.simulate(b, [(1, 19999, ("R", 2.0))])                 # stop too close: skipped
    late = bars([(20000, 20001, 19999, 20000)] * 4, "2026-12-29 14:25")
    assert not L.simulate(late, [(0, 19900, None)])                    # would enter at 14:30: too late
    end = bars([(20000, 20001, 19999, 20000)] * 80)
    assert end.mins[L.simulate(end, [(5, 19900, None)])[0]["x"]] == 910   # flat by 15:15


def test_first_hour_box_example():
    hour = [(24780, 24800, 24756, 24790), (24790, 24843, 24785, 24830)] + [(24830, 24832, 24815, 24826)] * 10
    b = bars(hour + [(24826, 24842, 24825, 24840), (24840, 24841, 24829, 24830), (24830, 24831, 24824, 24826), (24826, 24827, 24820, 24822)])
    s = S.first_hour_box(b.flip(), 101, .6, 2, True)
    assert [x[0] for x in s] == [14]
    assert -s[0][1] == pytest.approx(24843 + .2 * b.atr[14])            # stop a little above the roof


# ---------------- tools ----------------
def test_tools_match_the_pdfs():
    assert dict(map(tuple, T.fibonacci(3500, 3700)["levels"]))[0.786] == 3542.8
    assert dict(map(tuple, T.fibonacci(24800, 25000, "fall")["levels"]))[0.854] == 24970.8
    assert T.trade_size(5000, 108, 100, 500)["lots"] == 1 and T.trade_size(5000, 108, 100, 750)["lots"] == 0
    o = T.option_plan("slow_up", [[1000, 20], [1040, 8]], 500)
    assert (o["biggest_loss"], o["biggest_profit"], o["break_even"]) == (6000, 14000, [1012])
    o = T.option_plan("strong_down", [[1000, 20]], 100)
    assert (o["biggest_loss"], o["biggest_profit"], o["break_even"]) == (2000, 98000, [980])
    o = T.option_plan("sideways", [[900, 5], [950, 15], [1050, 15], [1120, 5]], 10)
    assert (o["biggest_loss"], o["biggest_profit"], o["break_even"]) == (500, 200, [930, 1070])     # wider side counts
    assert T.option_plan("big_move", [[1000, 20], [1000, 20]], 1)["biggest_profit"] is None
    for bad in (("slow_up", [[1040, 8], [1000, 20]]), ("sideways", [[900, 50], [950, 1], [1050, 1], [1100, 50]])):
        with pytest.raises(ValueError):
            T.option_plan(*bad, 1)
    assert T.mood([1, .5], .4, 1500, 900, 16)["total"] == 3 and T.mood([1, -.5], "", "", "", "")["total"] == 0


def test_api():
    import app as A
    c = TestClient(A.app)
    A.STATE.update(df=None, source=None, paper=None)
    assert c.get("/api/guard").json()["first_time"] and c.get("/api/tools/read").status_code == 400
    assert c.post("/api/guard/settings", json={"max_trades": 3}).json()["settings"]["max_trades"] == 3
    assert c.post("/api/guard/ask", json={"entry": 100, "qty": 5}).json()["reasons"][0] == "no stop loss"
    assert c.post("/api/guard/ask", json={}).status_code == 400 and c.post("/api/guard/close", json={}).status_code == 400
    c.post("/api/data/synthetic", json={"days": 60})
    assert c.get("/api/tools/read").json()["day_type"] in ("TRENDING", "SIDEWAYS", "UNCLEAR")
    assert c.post("/api/paper/reset", json={"use_guard": True}).json()["guard"]["state"] == "NORMAL"
    r = c.post("/api/paper/replay", json={"days": 20}).json()
    assert r["guard"] and all(t["reason"] for t in r["closed_trades"])
    c.post("/api/setups/run", json={"market": "loaded"})
    for _ in range(200):
        j = c.get("/api/setups/last").json()
        if not j["progress"]["running"]:
            break
        __import__("time").sleep(.1)
    assert not j["progress"]["error"] and j["result"]["synthetic"] and j["result"]["tested"] == len(S.SETUPS)
    x = c.post("/api/reasons", json={"kind": "pli", "name": "<b>X</b>", "checks": [1, 1, 1]}).json()["rows"][0]
    assert x["say"] == "FOCUS" and not c.post("/api/reasons/remove", json={"id": x["id"]}).json()["rows"]


def test_guide_pdf():
    r = T.day_range(25885, 16.84, 25839)                                # the PDF's own example: 272, 26,111 and 25,567
    assert (round(r["points"]), round(r["upper"]), round(r["lower"])) == (272, 26111, 25567)
    assert T.day_range(25885, 16.84)["upper"] is None
    with pytest.raises(ValueError):
        T.day_range(25885, "")
    flat = [(100, 101, 99, 100)] * 8
    b = bars(flat + [(100, 104, 100, 103), (103, 103.2, 101, 102.5), (102.5, 104, 102, 103.8)])
    assert S.value_band(b) == []                                        # a red candle on the line is not proof, and it never came back
    b = bars(flat + [(100, 104, 100, 103), (101.2, 103, 101.1, 102.5)])
    assert [s[0] for s in S.value_band(b)] == [9]                       # broke out, touched the top line, closed green above it
