import numpy as np
import pandas as pd
import pytest

from engine import edges as E, setup_lab as L, setups as S, tools as T


def market(days=500, seed=1, weekend=0.0):
    """5-minute candles that move at random. `weekend` adds a jump at every Monday's open."""
    rng = np.random.default_rng(seed); rows, ix, p = [], [], 20000.0
    for d in pd.bdate_range("2020-01-01", periods=days):
        p *= 1 + rng.normal(0, .003) + (weekend if d.weekday() == 0 else 0)
        for k in range(75):
            o = p; p *= 1 + rng.normal(0, .0006); rows.append((o, max(o, p) * 1.0002, min(o, p) * .9998, p))
            ix.append(d + pd.Timedelta(minutes=555 + 5 * k))
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=pd.DatetimeIndex(ix).tz_localize("Asia/Kolkata"))


def test_random_prices_give_no_pattern():
    assert not [r for k in range(4) for r in E.patterns(market(seed=k)) if r["verdict"] in ("KEEP", "COSTS")]


def test_a_planted_pattern_is_found_and_costs_can_kill_it():
    d = market(700, weekend=.008)
    name = "Weekend: buy Friday's close in an up-trend, sell Monday's open"
    get = lambda c: next(r for r in E.patterns(d, c) if r["name"] == name)["verdict"]
    assert get(E.COST) == "KEEP" and get(.02) == "COSTS"


def test_patterns_do_not_use_the_future():
    d = market(300); cut = d.index.normalize().unique()[250]
    full, part = E.table(d), E.table(d[d.index < cut])
    for k in full:
        a, b = full[k][0], part[k][0]
        known = b.index[:-1]                                    # the last day still waits for the next open
        pd.testing.assert_series_equal(a.loc[known], b.loc[known], check_names=False)


def test_gap_and_cost_tables():
    g = E.gaps(market(700, weekend=.004))
    assert g and all(0 <= r["fill"] <= 100 and 0 <= r["other"] <= 100 for r in g)
    c = E.by_cost([(.04, .1)] * 40 + [(.5, -.4)] * 40)
    assert [x["cost"] for x in c] == ["0 to 5%", "40 to 80%"] and c[1]["before"] == pytest.approx(.1)
    assert E.report(market(60), [], []) is None


def test_condition_is_chosen_on_old_trades_only():
    rng = np.random.default_rng(0)
    pool = [(k, [rng.uniform(0, 60), 0, 0, 0, 10, 1, 0, 1], 0.0) for k in range(600)]
    pool = [(t, f, (1.0 if f[0] > 40 else -1.0) if t < 360 else (-1.0 if f[0] > 40 else 1.0)) for t, f, _ in pool]     # it turns around later
    r = E.by_condition(pool)[0]
    assert r["best"].startswith("over") and r["old"] == 1.0 and r["later"] < 0 and not r["helps"]


def test_new_setups():
    for k in ("ema5", "orbre", "ydpull"):
        assert k in S.SETUPS
    d = market(120); b = S.Bars.of(L.resample(d, 15)); f = b.flip()
    assert all(len(S.SETUPS[k][3](x)) for k in ("ema5", "ydpull") for x in (b, f))
    for i, stop, _ in S.ema5_alert(b):
        assert b.h[i - 1] < S.ema(b.c, 5)[i - 1] and b.c[i] > b.h[i - 1] > stop
    for i, stop, t in S.orb_retest(b):
        a = np.flatnonzero(b.day == b.day[i])[0]
        assert b.c[i] > b.h[a] >= stop and t == ("R", 1.2)


def test_quantity_warns_when_the_stop_is_too_close():
    near, far = T.quantity(1_000_000, 1, 25000, 24990, max_times=5), T.quantity(1_000_000, 1, 25000, 24800, max_times=5)
    assert near["tight"] and near["cost_share"] == 200.0 and not far["tight"] and far["cost_share"] == 10.0
