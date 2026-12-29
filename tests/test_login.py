import pytest
from fastapi.testclient import TestClient

from engine import login as L, upstox

PW = "a-long-test-password"


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("ORB_DATA_DIR", str(tmp_path)); monkeypatch.setenv("ORB_NO_BG", "1")
    for k in ("ORB_PASSWORD", "ORB_REQUIRE_LOGIN", "RENDER", "UPSTOX_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    L._wrong.clear()
    import app as A
    return TestClient(A.app, base_url="https://testserver", follow_redirects=False)


def test_own_pc_has_no_login(c):
    assert c.get("/").status_code == 200 and c.get("/api/me").json() == {"login": False, "save_error": False}


def test_server_without_password_shows_nothing(c, monkeypatch):
    monkeypatch.setenv("ORB_REQUIRE_LOGIN", "1")
    for pw in ("", "short"):
        monkeypatch.setenv("ORB_PASSWORD", pw)
        assert c.get("/api/guard").status_code == 401 and c.get("/login").status_code == 503
        assert c.post("/login", data={"password": pw}).status_code == 401


def test_every_page_is_locked_then_opens(c, monkeypatch):
    monkeypatch.setenv("ORB_REQUIRE_LOGIN", "1"); monkeypatch.setenv("ORB_PASSWORD", PW)
    import app as A
    for r in A.app.routes:
        path = getattr(r, "path", "")
        if path in ("/login", "/healthz"):
            continue
        for m in getattr(r, "methods", None) or ["GET"]:
            assert c.request(m, path.replace("{", "").replace("}", "") + ("/app.js" if path == "/static" else "")).status_code in (303, 401), path
    assert c.get("//api/guard").status_code in (303, 401)
    assert c.post("/login", data={"password": "nope"}).status_code == 401
    r = c.post("/login", data={"password": PW}); k = r.headers["set-cookie"].lower()
    assert r.status_code == 303 and "httponly" in k and "secure" in k and "samesite=strict" in k
    assert c.get("/").status_code == 200 and c.get("/api/guard").status_code == 200
    monkeypatch.setenv("ORB_PASSWORD", PW + "2")                       # new password logs everyone out
    assert c.get("/api/guard").status_code == 401


def test_cookie_and_guessing(c, monkeypatch):
    monkeypatch.setenv("ORB_PASSWORD", PW)
    k = L.make_cookie(now=1000)
    assert L.valid(k, now=1001) and not L.valid(k, now=1000 + 31 * 86400)
    until, sig = k.split(".")
    for bad in (None, "", "x", f"{int(until) + 9}.{sig}", until + ".", until + ".é", "²." + sig):
        assert not L.valid(bad, now=1001)
    for _ in range(L.MAX_WRONG):
        assert L.attempt("bad", now=5000) == "wrong"
    assert L.attempt(PW, now=5001) == "wait" and L.attempt(PW, now=5000 + L.WINDOW + 1) == "ok"


def test_token_goes_to_private_disk(c, monkeypatch, tmp_path):
    f = tmp_path / "private" / "t.txt"
    monkeypatch.setenv("ORB_TOKEN_FILE", str(f))
    upstox.save_token("x" * 50)
    assert f.read_text() == "x" * 50 and upstox.token() == "x" * 50
