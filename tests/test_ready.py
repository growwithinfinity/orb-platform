from engine import ready


def test_waits_then_ready_then_stops():
    a = ready.one("bot", 4, 1.0, 0.5, 2.0, 0, "2026-12-31")
    assert a["state"] == "wait" and a["earliest"] > "2027-06-01"
    assert ready.one("bot", 120, 5.0, 3.0, 10.0, 25, "2027-06-30")["state"] == "ready"
    assert ready.one("bot", 130, 5.0, 8.0, 10.0, 25, "2027-06-30")["state"] == "no"      # worse than the market
    assert ready.one("bot", 130, 5.0, 3.0, 10.0, 5, "2027-06-30")["state"] == "wait"     # too few trades
    assert ready.one("bot", 50, 5.0, 3.0, 30.0, 25, "2027-06-30")["state"] == "stop"


def test_market_days_skip_holidays():
    assert ready.after(__import__("datetime").date(2027, 1, 25), 1) == "2027-01-27"


def test_empty_is_safe():
    assert ready.view({}, {}, {})["ideas"] == []


def test_real_files():
    import json, pathlib
    f = lambda n: json.loads((pathlib.Path("cloud_state") / n).read_text())
    r = ready.view(f("stockbot.json"), f("race.json"), f("monthly.json"))
    assert {x["id"] for x in r["ideas"]} == {"bot", "top", "turn", "split"}
