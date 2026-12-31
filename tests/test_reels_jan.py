import numpy as np
import pandas as pd
import pytest

from engine import setup_lab as L, setups as S, tools as T

NEW = ["swshift", "rsweep", "failbrk", "btrap", "dtop", "hamfloor", "gapsweep"]


def path(points, steps=6, wick=2.0):
    """Candles that walk in straight lines through the given prices."""
    c = np.concatenate([np.linspace(a, z, steps, endpoint=False) for a, z in zip(points, points[1:])] + [[points[-1]]])
    o = np.r_[c[0], c[:-1]]
    r = np.c_[o, np.maximum(o, c) + wick, np.minimum(o, c) - wick, c]
    r[::steps, 1] += 1; r[::steps, 2] -= 1                          # a real turning candle sticks out a little
    return r


def bars(rows, daily=True):
    return S.Bars.of(pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=pd.date_range("2020-01-01", periods=len(rows), tz="Asia/Kolkata")), not daily)


START = [20000 + 10 * np.sin(k) for k in range(12)] + [20300, 20200, 20300, 20201]          # a climb, then a range 20200 to 20300


def test_failed_break_and_bear_trap():
    b = bars(path(START + [20250, 20180, 20215, 20290]))
    s = S.failed_break(b)
    assert len(s) == 1
    i, stop, goal = s[0]
    assert b.c[i] > 20197 >= b.c[i - 1] and stop < 20177 and goal == pytest.approx(20303)
    b = bars(path(START + [20250, 20180, 20225, 20201, 20290]))
    s = S.bear_trap(b)
    assert len(s) == 1 and s[0][0] > S.failed_break(b)[0][0] and s[0][1] < 20180     # it waits for the come-back


def test_range_sweep_needs_a_close_back_inside():
    rows = path(START + [20250, 20215, 20290])
    k = 17 * 6                                                  # near the floor: in the middle (20250) the room is too small
    rows[k, 2] = 20185                                              # one long wick under the floor, close stays above
    b = bars(rows)
    s = S.range_sweep(b)
    assert [x[0] for x in s] == [k] and s[0][1] < 20185 and s[0][2] == pytest.approx(20303)
    rows[k, 3] = 20190
    assert not [x for x in S.range_sweep(bars(rows)) if x[0] == k]


def test_sweep_waits_for_high_and_higher_low():
    base = [20000 + 10 * np.sin(k) for k in range(12)] + [20100, 20000, 20060, 20015]
    rows = path(base + [20100, 20060, 20130])
    k = 15 * 6
    rows[k, 2] = 19980
    b = bars(rows)
    s = [x for x in S.sweep_shift(b) if x[0] > k]
    assert len(s) == 1 and s[0][1] < 19980 and b.c[k + 1:s[0][0]].max() > 20062      # first a close above the old top
    rows = path(base + [20050, 20020, 20050]); rows[k, 2] = 19980                     # stays in the range: no trade
    assert not [x for x in S.sweep_shift(bars(rows)) if x[0] > k]


def test_new_setups_are_registered_and_buy_sell_are_mirrors():
    rng = np.random.default_rng(5)
    c = 20000 + np.cumsum(rng.normal(0, 12, 6000)); o = np.r_[c[0], c[:-1]]
    b = bars(np.c_[o, np.maximum(o, c) + abs(rng.normal(0, 6, 6000)), np.minimum(o, c) - abs(rng.normal(0, 6, 6000)), c])
    for k in NEW:
        fn = S.SETUPS[k][3]
        for i, stop, goal in fn(b):
            assert stop < b.c[i] and (isinstance(goal, tuple) or goal > b.c[i]), k
        assert [x[0] for x in fn(b.flip().flip())] == [x[0] for x in fn(b)], k
    assert sum(len(S.SETUPS[k][3](b)) for k in NEW) > 30


def test_quantity():
    r = T.quantity(200000, 2, 425, 400)                             # the Van Tharp reel
    assert (r["qty"], r["loss"], r["used"]) == (160, 4000, 68000) and r["after10"] == 18.3 and not r["limited"]
    assert T.quantity(200000, 1, 425, 424)["qty"] == 470 and T.quantity(200000, 1, 425, 424)["limited"]
    assert T.quantity(200000, 1, 26000, 25900, 65)["qty"] == 0     # one Nifty lot is too big for this money
    assert T.quantity(5000000, 1, 26000, 25900, 65, 5)["qty"] == 455
    for bad in ((200000, 3, 425, 400), (200000, 1, 425, 425), (0, 1, 425, 400)):
        with pytest.raises(ValueError):
            T.quantity(*bad)
