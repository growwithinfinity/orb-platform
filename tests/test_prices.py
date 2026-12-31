import json
from datetime import datetime

import pandas as pd
import pytest

from engine import prices, race
from test_race import prices as fake


def frame(names, ok):
    ix = pd.bdate_range("2026-01-01", periods=5)
    return pd.concat({n: pd.DataFrame({"Close": [1., 2, 3, 4, 5] if n in ok else [None] * 5}, index=ix, dtype=float) for n in names}, axis=1)


def test_a_blocked_download_is_tried_again():
    calls = []

    def dl(names, threads, **k):
        calls.append((tuple(names), threads))
        return frame(names, set(names) - ({"B"} if threads else set()))        # B is lost when many run together
    got = prices.grab(["A", "B", "C"], wait=0, download=dl)
    assert set(got) == {"A", "B", "C"} and calls == [(("A",), False), (("B", "C"), True), (("B",), False)]


def test_a_price_that_never_comes_stops_after_a_few_tries():
    calls = []
    got = prices.grab(["A", "B"], tries=3, wait=0, download=lambda n, threads, **k: calls.append(n) or frame(n, {"A"}))
    assert set(got) == {"A"} and len(calls) == 4


def test_race_says_which_price_is_missing_and_that_it_is_late(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(prices, "grab", lambda *a, **k: {})
    with pytest.raises(RuntimeError, match="NIFTY"):
        race.fetch()
    monkeypatch.setattr(race.price_check, "check", lambda p: {"bad": [], "seen": {}, "errors": {}, "text": ""})
    p = fake(100); d = p.index[-1]
    race.start(lambda: p, d.to_pydatetime().replace(hour=18, tzinfo=race.IST))
    v = race.run(lambda: p, (d + pd.offsets.BDay(6)).to_pydatetime().replace(hour=18, tzinfo=race.IST))
    assert "No new price" in v["note"]


def test_website_shows_the_github_race(tmp_path, monkeypatch):
    import httpx
    from fastapi.testclient import TestClient
    import app as A
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); monkeypatch.delenv("ORB_NO_CLOUD", raising=False)
    for k in ("ORB_PASSWORD", "ORB_REQUIRE_LOGIN", "RENDER"):
        monkeypatch.delenv(k, raising=False)
    p = fake(120); st = race.new_state(p.iloc[:100]); race.advance(st, p)
    A.CLOUD.update(at=0.0, race=None)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, content=json.dumps(st), request=httpx.Request("GET", "https://x")))
    r = TestClient(A.app).get("/api/race/state").json()
    assert r["cloud"] and r["days"] == 20 and len(r["racers"]) == 4
