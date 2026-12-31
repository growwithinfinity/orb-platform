from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from engine import guard as G, orderflow as O, tools as T


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); monkeypatch.setenv("ORB_NO_BG", "1")


def T_(p, q, bid, ask): return {"price": p, "qty": q, "bid": bid, "ask": ask}


def test_pdf_footprint_example():
    f = O.footprint([T_(251, 2, 249, 251), T_(251, 2, 249, 251), T_(252, 3, 249, 251), T_(249, 3, 249, 253), T_(248, 5, 249, 253)])
    assert {r["price"]: (r["buy"], r["sell"]) for r in f["rows"]} == {252: (3, 0), 251: (4, 0), 249: (0, 3), 248: (0, 5)}
    assert (f["buy"], f["sell"], f["delta"]) == (7, 8, -1)
    assert O.fill([(251, 2), (252, 9)], 5)["average"] == 251.6
    f = O.footprint([T_(21450.25, 300, 21450, 21450.25), T_(21450.25, 1500, 21450.25, 21450.5)])
    assert f["delta"] == -1200 and O.delta_levels(f)["seller_level"] == 21450.25


def test_no_bid_ask_is_not_invented():
    f = O.footprint([{"price": 100, "qty": 5}, {"price": 101, "qty": 2}, {"price": 101, "qty": 1}, {"price": 100, "qty": 4}])
    assert f["unknown"] == 5 and (f["buy"], f["sell"]) == (3, 4)
    assert O.load_trades(b"Price,Quantity\n100,5\n,3\n101,-1\n102,2\n") == [{"price": 100.0, "qty": 5}, {"price": 102.0, "qty": 2}]
    with pytest.raises(ValueError):
        O.load_trades(b"a,b\n1,2\n")


def test_iceberg_empty_book_and_levels():
    assert O.iceberg(20, 3000, 149, False) == {"ratio": 150.0, "mark": "POSSIBLE ICEBERG"}
    assert O.iceberg(10, 1000, 99, False)["mark"] == "POSSIBLE ICEBERG" and O.iceberg(20, 100, 9, False)["mark"] == ""
    assert O.iceberg(20, 5000, 249, True)["mark"] == "WALL BROKEN"
    assert O.empty_book(5831, 5862, 10, 1, 100) and not O.empty_book(5839.5, 5840.5, 90, 1, 100) and O.empty_book(0, 5, 1, 1, 1)
    assert O.level_result(100, 5, [103, 106, 107, 108]).startswith("FAILED") and O.level_result(100, 5, [103, 94]).startswith("DEFENDED")


def row(k, coi, poi, iv=12.0):
    o = lambda n, oi: {"instrument_key": f"{n}{k}", "market_data": {"oi": oi}, "option_greeks": {"iv": iv}}
    return {"expiry": "2027-01-05", "strike_price": k, "underlying_spot_price": 26000.0, "call_options": o("C", coi), "put_options": o("P", poi)}


def test_gex_and_live(monkeypatch):
    now = datetime(2026, 12, 31, 11, 0, tzinfo=O.IST)
    a, b, eps = O.gamma(26000, 26100, .12, .02), None, 1.0
    from math import erf, log, sqrt
    d = lambda s: .5 * (1 + erf(((log(s / 26100) + .0072 * .02) / (.12 * sqrt(.02))) / sqrt(2)))        # delta with zero interest
    assert a == pytest.approx((d(26001) - d(25999)) / 2, rel=1e-3)
    c = [row(25900, 0, 9e6), row(26000, 1e6, 1e6), row(26100, 2e7, 1e6)]
    g = O.gex(c, now)
    assert g["plus"] == 26100 and g["minus"] == 25900 and g["net_cr"] > 0 and g["say"].startswith("Plus")
    near = O.gex([row(25990, 0, 9e6), row(26300, 1e6, 0)], now)
    assert near["net_cr"] < 0 and "minus level" in near["warn"][0]
    with pytest.raises(ValueError):
        O.gex([row(26000, 0, 0)], now)
    depth = {"last_price": 150, "depth": {"buy": [{"price": 149, "quantity": 65}], "sell": [{"price": 151, "quantity": 65}, {"price": 152, "quantity": 130}]}}
    monkeypatch.setattr(O.upstox, "_get", lambda path, **k: [{"expiry": "2099-01-05"}] if "contract" in path else c)
    monkeypatch.setattr(O.upstox, "quote_depth", lambda k: depth if k == "C26000" else None)
    v = O.live("NIFTY", 130, now)
    assert v["book"]["buy_now"]["average"] == 151.5 and v["book"]["buy_now"]["extra"] == 65 and v["saved"] == 1
    assert O.live("NIFTY", 0, now)["saved"] == 1                         # not twice in the same minutes
    assert O.live("NIFTY", 0, now.replace(hour=16))["saved"] == 1        # not after the market


def test_news_block():
    at = lambda h, m, d=5, mo=2: datetime(2027, mo, d, h, m, tzinfo=G.IST)
    g = G.Guard()
    assert g.check(at(9, 40), 100) == [] and "RBI" in g.check(at(9, 50), 100)[0] and "RBI" in g.check(at(10, 15), 100)[0] and g.check(at(10, 16), 100) == []
    G.change({}, at(9, 0, 4))
    v = G.add_news("CPI", "2027-02-04T12:00", at(9, 0, 4)); key = next(e["id"] for e in v["news"] if e["name"] == "CPI")
    assert "CPI" in G.ask(100, at(11, 50, 4))["reasons"][0]
    with pytest.raises(ValueError):
        G.remove_news(key, at(11, 51, 4))                               # not on the day itself
    with pytest.raises(ValueError):
        G.remove_news("rbi0227", at(9, 0, 3))
    assert G.change({"news_before": 5}, at(9, 0, 4))["settings"]["news_before"] == 15      # looser: waits for the next day
    assert G.change({"news_before": 30}, at(9, 1, 4))["settings"]["news_before"] == 30


def test_luck_line_hurst_and_volume():
    assert T.luck_line(2, 100, 40)["line"] == pytest.approx(43, abs=.5) and "luck" in T.luck_line(2, 100, 40)["say"]
    assert T.luck_line(2, 400, 160)["line"] == pytest.approx(38, abs=.1) and "Better" in T.luck_line(2, 400, 160)["say"]
    g = np.random.default_rng(3); r = g.normal(0, .01, 3000)
    trend = np.convolve(r, np.ones(20) / 5, "same"); back = np.diff(g.normal(0, .01, 3001))
    P = lambda x: 100 * np.exp(np.cumsum(x))
    assert T.hurst(P(r))["say"] == "close to random" and "continue" in T.hurst(P(trend))["say"] and "turn back" in T.hurst(P(back))["say"]
    d = pd.DataFrame({"close": np.arange(1., 31), "volume": np.r_[np.ones(20), np.ones(10) * 3]})
    assert "price up, volume up" in T.price_volume(d) and T.price_volume(d.assign(volume=0)) is None


def test_api(monkeypatch):
    from fastapi.testclient import TestClient
    import app as A
    for k in ("ORB_PASSWORD", "ORB_REQUIRE_LOGIN", "RENDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(A.upstox, "token", lambda: None)
    c = TestClient(A.app)
    assert c.get("/api/flow/live").status_code == 400
    r = c.post("/api/flow/footprint", files={"file": ("t.csv", b"price,qty,bid,ask\n251,2,249,251\n248,5,249,253\n")}).json()
    assert r["delta"] == -3 and r["bid_ask"] and r["seller_level"] == 248
    assert c.post("/api/flow/footprint", files={"file": ("t.csv", b"x\n1\n")}).status_code == 400
    assert c.post("/api/tools/luck", json={"reward": 2, "trades": 100, "won": 50}).json()["mine"] == 50
    assert c.post("/api/guard/news", json={"name": "Test", "at": "2099-01-01T10:00"}).json()["news"][-1]["name"] == "Test"
