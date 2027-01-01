from datetime import date

import pandas as pd
import pytest

from engine import option45 as O

E1, E2 = pd.Timestamp("2027-02-23"), pd.Timestamp("2027-02-16")


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))


def chain(px, spot=23000):
    return pd.DataFrame([{"expiry": e, "strike": float(k), "type": t, "close": px} for e in (E1, E2) for k in range(20000, 26001, 100) for t in ("CE", "PE")])


def test_sells_once_45_days_before_and_takes_half():
    st = {"start": "2027-01-04", "last": "2027-01-04", "open": None, "trades": [], "done": []}
    assert not O.step(st, date(2027, 1, 8), chain(150.), 23000, 15)               # 46 days left: too early
    assert "sold" in O.step(st, date(2027, 1, 11), chain(150.), 23000, 15)[0]
    q = st["open"]; assert q["expiry"] == "2027-02-23" and q["call"]["strike"] > 23000 > q["put"]["strike"] and q["sold"] == 300
    assert not O.step(st, date(2027, 1, 11), chain(10.), 23000, 15)                # same day never counted twice
    O.step(st, date(2027, 1, 12), chain(75.), 23000, 15)
    t = st["trades"][0]; cost = 1.5 * 2 + 1 * 2 + .0015 * 300
    assert t["why"].startswith("Half") and t["points"] == round(150 - cost, 1) and t["rs"] == round((150 - cost) * 65)
    O.step(st, date(2027, 1, 13), chain(150.), 23000, 15)
    assert st["open"] is None                                                      # not twice for the same expiry


def test_stop_and_time_exit():
    for px, day, why in ((301., date(2027, 1, 12), "Stop"), (160., date(2027, 2, 2), "21 days")):
        st = {"start": "x", "last": "2027-01-04", "open": None, "trades": [], "done": []}
        O.step(st, date(2027, 1, 11), chain(150.), 23000, 15); O.step(st, day, chain(px), 23000, 15)
        assert st["trades"][0]["why"].startswith(why) and st["trades"][0]["rs"] < 0


def test_run_waits_for_nse_file():
    i = pd.to_datetime(["2027-01-08", "2027-01-11", "2027-01-12"]); n, v = pd.Series(23000., i), pd.Series(15., i)
    files = {date(2027, 1, 11): chain(150.)}
    s, msg = O.run(n[:2], v[:2], lambda d: files.get(d)); assert s["open"] and msg and s["last"] == "2027-01-11"
    s, msg = O.run(n, v, lambda d: files.get(d)); assert s["last"] == "2027-01-11" and not msg
    files[date(2027, 1, 12)] = chain(100.)
    s, msg = O.run(n, v, lambda d: files.get(d)); assert s["open"]["rs"] == 100 * 65 and O.view({}) == {"started": False}
