"""Password login for a hosted copy. Off on your own PC unless ORB_PASSWORD is set.

ORB_PASSWORD        the shared password (12 characters or more). Set it only in the hosting site's settings, never in the code.
ORB_REQUIRE_LOGIN   "1" on a server: without a good password the site shows nothing at all.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time

from . import storage

COOKIE, DAYS, MIN_LEN = "orb_login", 30, 12
MAX_WRONG, WINDOW = 20, 900                 # after 20 wrong tries in 15 minutes, nobody new can try for a while
_wrong: list[float] = []


def password() -> str:
    return os.getenv("ORB_PASSWORD", "")


def hosted() -> bool:
    return os.getenv("ORB_REQUIRE_LOGIN") == "1" or bool(os.getenv("RENDER"))


def needed() -> bool:
    return hosted() or bool(password())


def ready() -> bool:
    return len(password()) >= MIN_LEN


def _key() -> bytes:
    """Random key kept on this server only, mixed with the password: a new password logs everyone out."""
    p = storage.path("login_key.txt")
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    return hashlib.sha256((p.read_text() + password()).encode()).digest()


def _sign(until: str) -> str:
    return hmac.new(_key(), until.encode(), hashlib.sha256).hexdigest()


def make_cookie(now: float | None = None) -> str:
    until = str(int((now or time.time()) + DAYS * 86400))
    return f"{until}.{_sign(until)}"


def valid(cookie: str | None, now: float | None = None) -> bool:
    until, _, sig = (cookie or "").partition(".")
    if not ready() or not (until.isascii() and until.isdigit()) or not sig.isascii():
        return False
    return hmac.compare_digest(sig, _sign(until)) and int(until) > (now or time.time())


def attempt(given: str, now: float | None = None) -> str:
    """"ok", "wrong" or "wait"."""
    now = now or time.time()
    _wrong[:] = [t for t in _wrong if now - t < WINDOW]
    if len(_wrong) >= MAX_WRONG:
        return "wait"
    if ready() and hmac.compare_digest(given.encode(), password().encode()):
        return "ok"
    _wrong.append(now)
    return "wrong"
