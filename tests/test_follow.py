import numpy as np
import pandas as pd
import pytest

from engine import follow as F


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); monkeypatch.setenv("ORB_NO_BG", "1")


def market(path, first="2026-09-01"):
    c = np.r_[np.full(80, 20000.0) + np.tile([0, 40], 40), path]
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 30, "low": np.minimum(o, c) - 30, "close": c}, index=pd.bdate_range(first, periods=len(c)))


UP = 20000 + np.arange(1, 31) * 100.0


def test_buy_hold_sell():
    d = market(np.r_[UP, UP[-1] - np.arange(1, 25) * 100])
    s = str(d.index[80].date())
    t = F.trades(d, s)
    assert len(t) == 1 and t[0]["signal"] == s and t[0]["bought"] == str(d.index[81].date())
    assert t[0]["entry"] == d.open.iloc[81] and not t[0]["open"] and t[0]["r"] > 1
    cut = F.trades(d.iloc[:100], s)[0]                                # same trade seen earlier: still open, same entry
    assert cut["open"] and cut["sold"] is None and cut["entry"] == t[0]["entry"] and cut["stop"] == t[0]["stop"]


def test_signal_waits_for_next_open_and_old_signals_do_not_count():
    d = market(UP)
    s = str(d.index[80].date())
    assert F.waiting(d.iloc[:81], s) and F.trades(d.iloc[:81], s) == []
    assert F.trades(d, str(d.index[81].date())) == [] and not F.waiting(d, s)


def test_falling_market_never_sells_short():
    d = market(20000 - np.arange(1, 40) * 100.0)
    assert F.trades(d, "2026-01-01") == [t for t in F.trades(d, "2026-01-01") if t["entry"] > t["stop"]]
    assert not [t for t in F.trades(d, str(d.index[80].date()))]


def test_view_and_messages_once():
    d = market(np.r_[UP, UP[-1] - np.arange(1, 25) * 100])
    now = d.index[-1].to_pydatetime().replace(hour=18, tzinfo=F.IST)
    v = F.view(lambda s: d, now, str(d.index[80].date()))
    assert v["finished"] == 2 and "Too early" in v["say"] and v["money"] > v["capital"]
    assert len(F.news(v)) == 4 and F.news(v) == []


def test_api(monkeypatch):
    from fastapi.testclient import TestClient
    import app as A
    for k in ("ORB_PASSWORD", "ORB_REQUIRE_LOGIN", "RENDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(F.daily, "index_daily", lambda s: market(UP))
    monkeypatch.setattr(A.follow.view, "__defaults__", (lambda s: market(UP), None, F.START))
    assert TestClient(A.app).get("/api/follow").json()["start"] == "2026-12-29"
