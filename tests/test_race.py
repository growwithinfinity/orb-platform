import copy
from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine import price_check, race


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    def off(a, b): raise OSError("no internet in tests")
    monkeypatch.setattr(price_check, "official", off)


def prices(n=200, seed=1):
    r = np.random.default_rng(seed); idx = pd.bdate_range("2025-01-01", periods=n)
    p = pd.DataFrame({k: 100 * np.cumprod(1 + r.normal(.0004, s, n)) for k, s in (("NIFTY", .008), ("GOLD", .01), ("US", .016))}, index=idx)
    p["IDX"] = p["NIFTY"] * 200
    return p


def racer(st, k): return next(r for r in st["racers"] if r["id"] == k)


def test_starts_flat_and_equal_and_never_backfills():
    p = prices(); st = race.new_state(p.iloc[:100])
    assert st["start"] == str(p.index[99].date())
    assert all(r["equity"] == race.CAPITAL and not r["weights"] and not r["curve"] for r in st["racers"])
    assert race.advance(st, p.iloc[:100]) == 0


def test_hold_matches_the_fund_minus_one_cost():
    p = prices(); st = race.new_state(p.iloc[:100]); race.advance(st, p)
    want = race.CAPITAL * (1 - race.COST) * p["NIFTY"].iloc[-1] / p["NIFTY"].iloc[100]      # bought at the first new close
    assert racer(st, "hold")["equity"] == pytest.approx(want, rel=1e-9)
    assert len(racer(st, "hold")["trades"]) == 1


def test_day_by_day_equals_all_at_once_and_repeat_is_safe():
    p = prices(); a = race.new_state(p.iloc[:100]); b = copy.deepcopy(a)
    race.advance(a, p)
    for i in range(101, len(p) + 1):
        race.advance(b, p.iloc[:i]); race.advance(b, p.iloc[:i])
    for x, y in zip(a["racers"], b["racers"]):
        assert x["equity"] == pytest.approx(y["equity"]) and x["curve"] == y["curve"]


def test_future_prices_cannot_change_a_decision():
    p = prices(); q = p.copy(); q.iloc[150:] *= 1.1
    a, b = race.new_state(p.iloc[:100]), race.new_state(p.iloc[:100])
    race.advance(a, p.iloc[:150]); race.advance(b, q.iloc[:150])
    assert a == b


def test_split_gives_calm_funds_more_and_trades_monthly():
    p = prices(); st = race.new_state(p.iloc[:100]); race.advance(st, p); s = racer(st, "split")
    t = s["trades"][-1]["to"]
    assert t["NIFTY"] > t["US"] and sum(t.values()) == pytest.approx(100, abs=.2)
    months = {(d.year, d.month) for d in p.index[100:]}
    assert len(s["trades"]) <= len(months) + 1


def wobble(a, b, n=400): return np.linspace(a, b, n) * (1 + .001 * (-1.) ** np.arange(n))


def test_safer_split_moves_a_falling_fund_to_cash():
    p = prices(400); p["GOLD"] = wobble(200, 100); p["US"] = wobble(100, 300)
    past = p.iloc[:300]; w = race.want("safer", past, {}, False); s = race.want("split", past, {}, False)
    assert w["GOLD"] == 0 and w["US"] == pytest.approx(s["US"]) and w["CASH"] >= s["GOLD"] - 1e-9 and sum(w.values()) == pytest.approx(1)
    assert race.want("safer", past, w, False) is None                                       # changes once a month only


def test_safer_split_all_cash_keeps_its_money():
    p = prices(400)
    for k in race.FUNDS: p[k] = wobble(300, 100)
    st = race.new_state(p.iloc[:300]); race.advance(st, p); s = racer(st, "safer")
    assert s["equity"] == race.CAPITAL and s["weights"]["CASH"] == pytest.approx(1) and racer(st, "split")["equity"] < race.CAPITAL * .7


def test_new_idea_joins_only_before_the_first_day(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); p = prices(); late = datetime(2030, 1, 1, tzinfo=race.IST)
    st = race.new_state(p.iloc[:100]); st["racers"] = [r for r in st["racers"] if r["id"] != "safer"]
    race.storage.save(race.FILE, st); v = race.run(lambda: p.iloc[:101], late)
    assert len(v["racers"]) == 4 and all(len(r["curve"]) == 1 for r in v["racers"]) and v["start"] == st["start"]
    race.advance(st, p.iloc[:101]); race.storage.save(race.FILE, st)
    assert len(race.run(lambda: p.iloc[:105], late)["racers"]) == 3


def test_momentum_sells_when_index_is_lower_than_63_days_ago():
    p = prices(); p["IDX"] = np.r_[np.linspace(100, 200, 120), np.linspace(199, 90, 80)]
    st = race.new_state(p.iloc[:100]); race.advance(st, p); m = racer(st, "momentum")
    assert m["weights"] == {} and [bool(t["to"]) for t in m["trades"]] == [True, False]


def test_wrong_price_waits_then_recovers():
    p = prices(); st = race.new_state(p.iloc[:100]); race.advance(st, p.iloc[:120])
    bad = p.iloc[:121].copy(); bad.iloc[-1, 1] /= 100
    assert race.advance(st, bad) == 0 and "looks wrong" in st["note"]
    good = race.new_state(p.iloc[:100]); race.advance(good, p)
    assert race.advance(st, p) == 80 and st["note"] == ""
    assert racer(st, "split")["equity"] == pytest.approx(racer(good, "split")["equity"])


def test_clean_repairs_old_bad_prices():
    p = prices(); q = p.copy(); q.iloc[50:52, 1] /= 100; q.iloc[70, 2] = np.nan
    c = race.clean(q)
    assert len(c) == len(p) - 3 and c["GOLD"].min() > 20


def test_missing_day_keeps_the_full_return():
    p = prices(); st = race.new_state(p.iloc[:100]); race.advance(st, p.iloc[:110])
    race.advance(st, p.drop(p.index[110]).iloc[:111]); race.advance(st, p)                  # day 110 arrives late
    want = race.CAPITAL * (1 - race.COST) * p["NIFTY"].iloc[-1] / p["NIFTY"].iloc[100]
    assert racer(st, "hold")["equity"] == pytest.approx(want, rel=1e-9)


def test_api_start_run_and_no_wipe(tmp_path, monkeypatch):
    import app as appmod
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); p = prices(); box = {"n": 100}
    monkeypatch.setattr(appmod.race, "fetch", lambda: p.iloc[:box["n"]])
    c = TestClient(appmod.app)
    assert c.get("/api/race/state").json()["racers"] == []
    assert c.post("/api/race/start").json()["days"] == 0
    box["n"] = 110
    r = c.post("/api/race/run").json()
    assert r["days"] == 10 and "Too early" in r["verdict"] and len(r["racers"]) == 4
    assert r["racers"][0]["equity"] >= r["racers"][-1]["equity"]
    assert c.post("/api/race/start").json()["days"] == 10                                   # a second press must not reset it


def test_unfinished_day_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); p = prices(); d = p.index[100]
    race.start(lambda: p.iloc[:100], datetime(2030, 1, 1, tzinfo=race.IST))
    noon = datetime(d.year, d.month, d.day, 12, 0, tzinfo=race.IST)
    assert race.run(lambda: p.iloc[:101], noon)["days"] == 0
    assert race.run(lambda: p.iloc[:101], noon.replace(hour=16))["days"] == 1
