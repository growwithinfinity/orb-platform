from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from engine import setup_lab as L
from engine import setups as S
from engine import stockbot, tools, world as W

NEW = ["boxdip", "ema3", "pbshape", "pocbias", "fibday", "ydtrap", "turn2", "bigc", "gapplan", "wktrap"]


def closes(last):
    r = np.r_[np.tile([.01, -.01], 40), last]
    return pd.Series(100 * np.cumprod(1 + r), index=pd.bdate_range("2026-09-01", periods=len(r)))


def frame(last): return pd.DataFrame({"close": closes(last)})


def test_shock_counts_only_days_before():
    s = W.shock(closes(.05))
    assert 4.9 <= s["times"] <= 5.1 and s["pct"] == 5.0
    assert W.shock(closes(-.05))["times"] < 0 and W.shock(closes(.05).iloc[-30:]) is None


def test_colours():
    now = datetime(2027, 1, 4, 8, 0, tzinfo=W.IST)
    def go(vix, usd, ev=(), skip=()):
        got = {"^INDIAVIX": frame(vix), "INR=X": frame(usd), "BZ=F": frame(.09), "GC=F": frame(.01)}
        return W.view(list(ev), lambda n: {k: v for k, v in got.items() if k not in skip}, now)
    assert go(.035, .01)["colour"] == "RED" and go(.025, .01)["colour"] == "AMBER"
    assert go(.01, .01)["colour"] == "GREEN"                                   # oil jumped, but it is only shown
    assert go(-.09, .01)["colour"] == "GREEN"                                  # VIX falling is not a danger
    assert go(.01, .01, [{"name": "Budget", "at": "2027-01-04T11:00"}])["colour"] == "AMBER"
    assert go(.01, .01, skip=["^INDIAVIX", "INR=X"])["colour"] == "GREY" and go(.01, .01, skip=["^INDIAVIX"])["colour"] == "GREY"
    assert go(.035, .01, skip=["INR=X"])["colour"] == "RED"


def test_company_score():
    f = lambda **k: tools.company_score(k)["score"]
    assert [f(results=1, management=1, trend=1), f(results=1), f(), f(safety=-1), f(results=-1, management=-1, trend=-1)] == [2, 1, 0, -1, -2]
    with pytest.raises(ValueError):
        f(results=3)


def test_mix():
    race = {"racers": [{"id": "split", "curve": [["d0", 200.0], ["d1", 220.0]]}]}
    assert stockbot.mix({"start": "d0", "capital": 100, "curve": [["d1", 130.0]]}, race) == {"day": "d1", "days": 1, "pct": 20.0, "funds_pct": 10.0}
    assert stockbot.mix({}, race) is None and stockbot.mix({"start": "x", "capital": 1, "curve": [["d1", 1]]}, race) is None


def walk(days=70, seed=3):
    g = np.random.default_rng(seed); ts = [d + pd.Timedelta(minutes=555 + 5 * i) for d in pd.bdate_range("2026-01-01", periods=days) for i in range(75)]
    c = 20000 * np.exp(np.cumsum(g.normal(0, .0009, len(ts)))); o = np.r_[c[0], c[:-1]] * (1 + g.normal(0, .0001, len(ts)))
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.0004, "low": np.minimum(o, c) * .9996, "close": c}, index=pd.DatetimeIndex(ts))


@pytest.mark.parametrize("key", NEW)
def test_new_setups_never_look_ahead(key):
    d = walk(); d = L.resample(d, 15) if S.SETUPS[key][2] == "15m" else d
    fn, day = S.SETUPS[key][3], d.index.normalize().unique()
    cut = d[d.index < day[50]]
    n = len(cut) - 80
    for flip in (False, True):
        a, b = (S.Bars.of(x) for x in (d, cut))
        if flip: a, b = a.flip(), b.flip()
        A, B = ([(s[0], round(float(s[1]), 6)) for s in fn(x) if s[0] < n] for x in (a, b))
        assert A == B
    assert all(np.isfinite(s[1]) and s[1] < a.c[s[0]] for s in fn(a))
