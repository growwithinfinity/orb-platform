import subprocess

import pandas as pd
import pytest

from engine import price_check as C, race
from tests.test_race import prices


def nse(p, upto=None):
    """Official rows that agree with p."""
    rows = {}
    for k in p:
        s = p[k].iloc[:upto]; rows[k] = [[str(d.date()), float(c), float(q)] for d, c, q in zip(s.index[1:], s.iloc[1:], s)]
    return {"rows": rows, "errors": {}}


def test_agreeing_prices_are_ok():
    p = prices(); r = C.check(p, lambda a, b: nse(p))
    assert not r["bad"] and "double-checked with NSE" in r["text"] and "Not checked" not in r["text"]


def test_disagreement_is_found_and_named():
    p = prices(); y = p.copy(); y.iloc[-1, 1] *= 1.05
    r = C.check(y, lambda a, b: nse(p))
    assert [b["what"] for b in r["bad"]] == ["gold fund"] and "disagree on the gold fund" in r["text"]


def test_split_day_is_not_a_false_alarm():
    p = prices(); o = nse(p); d, c, q = o["rows"]["US"][-1]
    o["rows"]["US"][-1] = [d, c / 10, q / 10]                       # NSE shows the new price and an adjusted previous close
    assert not C.check(p, lambda a, b: o)["bad"]


def test_a_day_missing_at_yahoo_is_joined_up():
    p = prices(); y = p.drop(p.index[-2])
    r = C.check(y, lambda a, b: nse(p))
    assert not r["bad"] and r["seen"]["NIFTY"] == str(p.index[-1].date())


def test_nse_late_partly_down_or_offline():
    p = prices(); assert "no data for that day yet" in C.check(p, lambda a, b: nse(p, -1))["text"]
    o = nse(p); o["rows"].pop("US"); assert "Not checked: US fund" in C.check(p, lambda a, b: o)["text"]
    def slow(a, b): raise subprocess.TimeoutExpired("x", 60)
    r = C.check(p, slow); assert not r["bad"] and "could not be reached" in r["text"]


def test_race_waits_on_disagreement_then_recovers(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); p = prices(); y = p.copy(); y.iloc[102, 0] *= 1.04
    monkeypatch.setattr(C, "official", lambda a, b: nse(p))
    race.start(lambda: p.iloc[:101])
    v = race.run(lambda: y.iloc[:103]); assert v["days"] == 1 and "Waiting" in v["note"] and "Nifty fund" in v["note"]
    v = race.run(lambda: p.iloc[:104]); assert v["days"] == 3 and v["note"] == ""
    clean = race.new_state(p.iloc[:101]); race.advance(clean, p.iloc[:104])
    assert {r["id"]: r["equity"] for r in v["racers"]} == pytest.approx({r["id"]: r["equity"] for r in clean["racers"]})


def test_race_carries_on_when_nse_is_down(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); p = prices()
    def off(a, b): raise OSError("blocked")
    monkeypatch.setattr(C, "official", off)
    race.start(lambda: p.iloc[:100]); v = race.run(lambda: p.iloc[:105])
    assert v["days"] == 5 and v["note"] == "" and "not double-checked" in v["price_check"]["text"]


def test_child_process_failure_is_reported(monkeypatch):
    monkeypatch.setattr(C.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "Traceback\nModuleNotFoundError: No module named 'jugaad_data'"))
    assert "jugaad_data" in C.check(prices())["errors"]["all"]
