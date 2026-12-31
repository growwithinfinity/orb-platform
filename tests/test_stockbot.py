import json

import numpy as np
import pandas as pd
import pytest

from engine import stockbot as B

DAYS = pd.bdate_range("2026-01-01", periods=6)
D = [str(d.date()) for d in DAYS]


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))


def panel(**stocks):
    """stock = list of (open, high, low, close) for each day."""
    get = lambda i: pd.DataFrame({k: [np.nan if x is None else float(x[i]) for x in v] for k, v in stocks.items()}, index=DAYS[:len(next(iter(stocks.values())))])
    p = {n: get(i) for i, n in enumerate(("open", "high", "low", "close"))}
    p["turnover"] = p["close"] * 1000
    return p


def quiet(p, buys=None):
    c = p["close"]
    sig = c.notna() & False
    for day, names in (buys or {}).items():
        sig.loc[DAYS[day], names] = True
    return {"sig": sig, "mom": c * 0 + np.arange(c.shape[1])[::-1], "market": pd.Series(1.0, c.index), "good": pd.Series(True, c.index)}


def test_buys_next_open_and_sells_at_target_after_costs():
    p = panel(A=[(100, 101, 99, 100), (102, 103, 101, 102), (110, 135, 109, 130)])
    st = B.new_state(D[0], ["A"])
    assert B.advance(st, p, quiet(p)) == 2
    t = st["trades"][0]
    assert (t["bought"], t["entry"], t["sold"], t["why"]) == (D[1], 102, D[2], "Target") and t["exit"] == round(102 * 1.28, 2)
    assert t["pct"] == round((1.28 * .9975 / 1.0025 - 1) * 100, 2) and st["cash"] > B.CAPITAL


def test_stop_first_and_gap_below_stop():
    p = panel(A=[(100,) * 4, (100, 100, 100, 100), (100, 140, 80, 100)], B=[(100,) * 4, (100, 100, 100, 100), (70, 75, 69, 72)])
    st = B.new_state(D[0], ["A", "B"]); B.advance(st, p, quiet(p))
    r = {t["stock"]: t for t in st["trades"]}
    assert r["A"]["exit"] == 86 and r["B"]["exit"] == 70


def test_a_day_is_never_counted_twice_and_ten_places_at_most():
    p = panel(**{f"S{i:02d}": [(100,) * 4] * 3 for i in range(14)})
    st = B.new_state(D[0], sorted(p["close"].columns)); s = quiet(p)
    B.advance(st, p, s); n = json.dumps(st)
    assert len(st["open"]) == 10 and st["cash"] >= 0 and B.advance(st, p, s) == 0 and json.dumps(st) == n


def test_split_moves_entry_price_and_money_stays():
    p = panel(A=[(100,) * 4, (100,) * 4, (100,) * 4]); st = B.new_state(D[0], ["A"]); B.advance(st, p, quiet(p))
    before = B.view(st)["money"]
    q = panel(A=[(50,) * 4] * 4); B.advance(st, q, quiet(q))
    assert not st["trades"] and st["open"]["A"]["entry"] == 50 and abs(B.view(st)["money"] - before) < 1


def test_dead_stock_is_a_loss():
    global DAYS
    old, DAYS = DAYS, pd.bdate_range("2026-01-01", periods=16)
    try:
        p = panel(A=[(100,) * 4] * 2 + [None] * 14); st = B.new_state(D[0], ["A"]); B.advance(st, p, quiet(p))
        assert st["trades"][0]["exit"] == 70 and not st["open"]
    finally:
        DAYS = old


def test_rules_never_look_ahead():
    g = np.random.default_rng(1); n = 330
    c = pd.DataFrame(100 * np.exp(np.cumsum(g.normal(.001, .015, (n, 60)), axis=0)), index=pd.bdate_range("2025-01-01", periods=n), columns=[f"S{i}" for i in range(60)])
    p = {"open": c, "high": c * 1.01, "low": c * .99, "close": c, "turnover": c * g.uniform(1e5, 4e5, c.shape)}
    full, cut = B.study(p), B.study({k: v.iloc[:300] for k, v in p.items()})
    assert full["sig"].iloc[:300].equals(cut["sig"]) and full["sig"].to_numpy().any()
    assert not (full["sig"] & ~full["uni"]).to_numpy().any()


def test_run_starts_once_then_moves(monkeypatch):
    p = panel(A=[(100,) * 4, (100,) * 4]); s = quiet(p, {0: ["A"]})
    monkeypatch.setattr(B, "study", lambda q: {k: v.iloc[:len(q["close"])] for k, v in quiet(p, {0: ["A"]}).items()})
    v, msg = B.run(lambda: {k: x.iloc[:1] for k, x in p.items()})
    assert v["queue"] == ["A"] and v["days"] == 0 and not msg
    v, msg = B.run(lambda: p)
    assert v["days"] == 1 and v["open"][0]["stock"] == "A" and "FAKE" in msg[0] and v["market_pct"] == 0


def test_page_and_names():
    assert B.view({}) == {"started": False}
    assert len(B.names()) == 900 and "RELIANCE" in B.names()
