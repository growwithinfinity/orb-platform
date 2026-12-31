import numpy as np
import pandas as pd
import pytest

from engine import orderflow as O, tools as T


def test_kelly():
    r = T.kelly(60, 2, 100000, 400)
    assert r["full"] == 40 and r["risk_pct"] == 2 and r["risk_rs"] == 2000          # half of 40% is far too much: 2% at most
    assert T.kelly(30, 2, 1e5, 400)["risk_pct"] == 0 and "lose" in T.kelly(30, 2, 1e5, 400)["say"]
    assert T.kelly(40, 2, 1e5, 100)["risk_pct"] == 0 and "luck" in T.kelly(40, 2, 1e5, 100)["say"]
    with pytest.raises(ValueError):
        T.kelly(140, 2, 1e5, 100)


def test_can_it_pay_and_risk():
    ix = pd.DatetimeIndex([d + pd.Timedelta(minutes=555 + 5 * i) for d in pd.bdate_range("2026-01-01", periods=80) for i in range(75)])
    c = pd.Series(20000 + np.tile([0., 10.], 3000), ix)
    r = T.can_it_pay(pd.DataFrame({"close": c}))
    assert r["cost"] == 16 and r["rows"][0] == ["5 min", 10.0, None]                 # cost above the move: not possible
    d = pd.DataFrame({"close": [100.] * 30 + [50.] + [75.] * 60}, index=pd.bdate_range("2026-01-01", periods=91))
    assert T.risk_report(d)["worst_fall"] == 50


def test_footprint_hints():
    t = lambda p, q, s: {"price": p, "qty": q, "bid": p if s == "S" else p - 1, "ask": p + 1 if s == "S" else p}
    x = [t(105, 5, "S"), t(104, 5, "S"), t(103, 5, "S"), t(102, 90, "S"), t(103, 5, "B"), t(104, 6, "B"), t(105, 6, "B"), t(106, 6, "B")]
    h = O.hints(O.footprint(x), x)
    assert any("absorption at the bottom" in s for s in h) and any("Price went up, but sellers" in s for s in h)
    y = [t(p, 5, "B") for p in (100, 101, 102, 103, 104)]
    assert O.hints(O.footprint(y), y) == []


def test_browser_never_mixes_old_code_with_a_new_page(monkeypatch):
    import re
    from fastapi.testclient import TestClient
    import app as A
    for k in ("ORB_PASSWORD", "ORB_REQUIRE_LOGIN", "RENDER"):
        monkeypatch.delenv(k, raising=False)
    c = TestClient(A.app); links = re.findall(r'"(/static/[^"]+)"', c.get("/").text)
    assert len(links) >= 4 and all("?v=" in x for x in links)
    for x in links:
        r = c.get(x)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    pages = set(re.findall(r'data-go="(\w+)"', c.get("/").text))
    assert pages <= set(re.findall(r"(\w+):\s*\"", re.search(r"const TITLES = \{(.*?)\};", (A.STATIC / "fx.js").read_text()).group(1)))
