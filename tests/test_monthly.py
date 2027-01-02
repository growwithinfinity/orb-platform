from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from engine import monthly as M
from engine import nse_fo, stockbot


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))


def test_dates_know_nse_holidays():
    d = lambda *x: M.dates(date(*x))
    assert d(2027, 1, 4)["sell"] == "2027-01-05" and d(2027, 1, 5)["action"] == "sell"
    assert d(2027, 1, 6)["buy"] == "2027-01-22" and not d(2027, 1, 6)["in"]        # 26 January is a holiday
    assert d(2027, 1, 22)["action"] == "buy" and d(2027, 1, 25)["in"]
    assert d(2027, 3, 1)["next_buy"] == "2027-03-24"                                 # Good Friday, 26 March
    assert d(2027, 12, 29)["sure"] is False
    for x in pd.date_range("2027-01-01", "2027-12-31"):
        if M.is_open(x.date()):
            r = M.dates(x.date())
            assert M.hold_after_close(x.date()) == (r["action"] == "buy" or (r["in"] and r["action"] != "sell"))


def test_turn_buys_and_sells_after_costs():
    days = [pd.Timestamp(x) for x in M.month_days(2027, 1) + M.month_days(2027, 2)]
    px = pd.Series(100.0, days); px[px.index >= "2027-01-25"] = 110.0
    st = M.new_turn(str(days[5].date())); M.turn_step(st, px)
    t = st["trades"][0]
    assert (t["bought"], t["sold"]) == ("2027-01-22", "2027-02-03") and t["pct"] == round((1.1 * .999 ** 2 - 1) * 100, 2)
    n = len(st["curve"]); M.turn_step(st, px)
    assert len(st["curve"]) == n and st["units"] > 0                                # bought again on 22 February, no day counted twice


def test_turn_never_joins_late():
    st = M.new_turn("2027-01-01"); M.turn_step(st, pd.Series(100.0, [pd.Timestamp(x) for x in M.month_days(2027, 1)[:10]]))
    assert st["open"] is None and not st["trades"] and len(st["curve"]) == 9


def test_turn_survives_a_fund_split():
    days = [pd.Timestamp(x) for x in M.month_days(2027, 1)[-7:]]
    st = M.new_turn(str(days[0].date())); M.turn_step(st, pd.Series(200.0, days[:-1]))
    before = st["curve"][-1][1]; M.turn_step(st, pd.Series(20.0, days))
    assert abs(st["curve"][-1][1] - before) < 1


def panels(n=420, k=40, seed=2):
    g = np.random.default_rng(seed); i = pd.bdate_range("2025-06-02", periods=n)
    c = pd.DataFrame(100 * np.exp(np.cumsum(g.normal(.001, .015, (n, k)), axis=0)), i, [f"S{j}" for j in range(k)])
    return {"open": c, "high": c * 1.01, "low": c * .99, "close": c, "turnover": c * 1e6}


def test_top_trades_only_at_month_end_and_never_peeks():
    p = panels(); s = stockbot.study(p); w = M.choose(p["close"], s); i = p["close"].index
    st = M.new_top(str(i[300].date()), M.target(w, i[300])); M.top_step(st, p, s, w)
    assert len(st["open"]) <= 10 and st["cash"] >= -1e-6 and st["trades"]
    after_end = {str(i[a + 1].date()) for a in range(300, len(i) - 1) if M.is_month_end(i[a].date())} | {str(i[301].date())}
    assert {t["sold"] for t in st["trades"]} <= after_end
    cut = {a: b.iloc[:380] for a, b in p.items()}; s2 = stockbot.study(cut); w2 = M.choose(cut["close"], s2)
    assert all(M.target(w, d) == M.target(w2, d) for d in i[300:380])


def test_cash_when_market_is_weak():
    p = panels(); p = {k: v * np.linspace(1, .2, len(v))[:, None] for k, v in p.items()}
    s = stockbot.study(p); assert M.target(M.choose(p["close"], s), p["close"].index[-1]) == []


def test_run_and_view(monkeypatch):
    p = panels(); s = stockbot.study(p); i = p["close"].index
    fund = pd.DataFrame({"close": 250.0}, index=i); now = datetime(2027, 1, 21, 20, 0, tzinfo=M.IST)
    v, msg = M.run({k: x[:"2027-01-20"] for k, x in p.items()}, {k: x[:"2027-01-20"] for k, x in s.items()}, fund[:"2027-01-20"], now)
    assert v["turn"]["days"] == 0 and any("buy day" in m for m in msg)
    v, msg = M.run({k: x[:"2027-01-20"] for k, x in p.items()}, {k: x[:"2027-01-20"] for k, x in s.items()}, fund[:"2027-01-20"], now)
    assert not msg                                                                   # told only once
    assert M.view({})["turn"] is None


def test_mix3():
    r = {"racers": [{"id": "split", "curve": [["d0", 100.0], ["d1", 110.0]]}]}
    m = {"turn": {"start": "d0", "curve": [["d1", M.CAPITAL * 1.2, 1]]}}
    assert M.mix3({"start": "d0", "capital": 10, "curve": [["d1", 10.0]]}, r, m) == {"day": "d1", "days": 1, "pct": 10.0}
    assert M.mix3({}, r, m) is None and M.mix3({}, {}, {}) is None


def test_old_expiry_format():
    assert list(nse_fo._expiry(pd.Series(["31-May-12", "28-Jun-2012"]))) == [pd.Timestamp("2012-05-31"), pd.Timestamp("2012-06-28")]


def test_small_uses_only_its_own_places(monkeypatch):
    p = panels(k=40); s = stockbot.study(p)
    monkeypatch.setitem(M.RULES, "small", (5, 10, 25, .005, "Small 20"))
    w = M.choose(p["close"], s, "small"); i = p["close"].index
    seen = [(d, k) for d in i[300:] for k in M.target(w, d)]
    assert seen and all(10 < s["rank"].loc[d, k] <= 25 for d, k in seen) and max(len(M.target(w, d)) for d in i) <= 5
    st = M.new_top(str(i[300].date()), M.target(w, i[300])); M.top_step(st, p, s, w)
    assert st["trades"] and len(st["open"]) <= 5 and st["cash"] >= -1e-6 and "Small 20" in st["trades"][0]["why"]


def test_old_file_without_small_still_opens():
    assert M.view({"top": {**M.new_top("2027-01-01", []), "base": 1.0}})["small"] is None
