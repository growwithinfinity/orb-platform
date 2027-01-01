import math
from datetime import datetime

import pandas as pd
import pytest

from engine import tools as T, world as W


def test_option_time():
    p = T._bs(True, 25000, 25000, 7 / 365, .15)
    r = T.option_time("call", 25000, 25000, p, 7, 65)
    assert abs(r["iv"] - 15) < .2 and r["even"] == round(25000 + p, 2)
    w = r["week"]
    assert len(w) == 7 and all(a > b for a, b in zip(w, w[1:])) and abs(r["paid"] - r["per_day"] - w[0]) < .05
    put = T.option_time("put", 25000, 25000, T._bs(False, 25000, 25000, 30 / 365, .2), 30)
    assert abs(put["iv"] - 20) < .2 and put["move"] < 0 and put["fear_falls"] > 0
    for bad in (("call", 25000, 20000, 100, 7), ("call", 25000, 25000, 0, 7), ("call", 25000, 25000, 30000, 7)):
        with pytest.raises(ValueError):
            T.option_time(*bad)


def test_reel_numbers():
    assert 1 - T._bs(True, 100, 100, 1 / 52, .6, 0) / T._bs(True, 100, 100, 2 / 52, .6, 0) == pytest.approx(.29, abs=.01)


def test_add_plan_never_risks_more_than_the_limit():
    r = T.add_plan(200000, 2, 425, 400, 1, 3)                 # the PDF example
    assert r["qty"] == 53 and [x["if_hit"] for x in r["rows"]] == [-1325, -1325, 0]
    assert min(x["if_hit"] for x in r["rows"]) >= -4000
    assert T.add_plan(1000, 1, 425, 400)["qty"] == 0
    for bad in ((200000, 3, 425, 400), (200000, 1, 400, 425), (200000, 1, 425, 400, 1, 9)):
        with pytest.raises(ValueError):
            T.add_plan(*bad)


def test_versions_make_it_harder():
    a, b = (T.luck_line(1, 100, 62, v) for v in (1, 100))
    assert b["line"] > a["line"] == 60 and a["say"].startswith("Better") and b["say"].startswith("This can")


def test_peg_and_magic():
    assert T.cheap_growth(15, 20)["peg"] == .75
    r = T.magic_rank("A, 40, 10, 100\nB, 20, 30, 100\nC, 30, 20, 100\nD, 10, 1, 100")["rows"]
    assert [x["total"] for x in r] == [4, 4, 4, 8]
    for bad in ("A, 1, 2, 3", "A, x, 2, 3\nB, 1, 2, 3", "A, 1, 2, 0\nB, 1, 2, 3", "A, 1, nan, 3\nB, 1, 2, 3"):
        with pytest.raises(ValueError):
            T.magic_rank(bad)


def test_fear_gauge():
    now = datetime(2027, 1, 5, 8, 0, tzinfo=W.IST)
    f = lambda v, end="2027-01-04": pd.DataFrame({"close": [v] * 3}, index=pd.bdate_range(end=end, periods=3))
    assert W.fear({"^VIX": f(30), "^VIX3M": f(25)}, now)["panic"] and not W.fear({"^VIX": f(15), "^VIX3M": f(18)}, now)["panic"]
    assert W.fear({"^VIX": f(30)}, now) is None and W.fear({"^VIX": f(30, "2026-12-01"), "^VIX3M": f(25, "2026-12-01")}, now) is None
    rows = [{"name": "India VIX", "counts": True, "times": 1.0}]
    assert W.light(rows, [], now.date(), {"panic": True})["colour"] == "AMBER" and W.light(rows, [], now.date(), {"panic": False})["colour"] == "GREEN"
