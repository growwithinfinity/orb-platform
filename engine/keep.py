"""Keeps the data folder safe on a free server, whose own disk is wiped whenever it sleeps.

Works only when DATABASE_URL is set (a free Postgres, for example Neon). On start every saved file comes back from the
database. While running, each file that changes is copied to it within a few seconds. On your own PC this does nothing.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path

from . import storage

EVERY, MAX_BYTES = 3, 5_000_000
STATUS = {"on": False, "saved_at": None, "error": ""}
_seen: dict[str, str] = {}              # file -> hash of the copy that is in the database
_size: dict[str, tuple] = {}            # file -> (time, size) at the last look
_lock = threading.Lock()


def url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def _connect():
    import psycopg
    c = psycopg.connect(url(), connect_timeout=20)
    c.execute("CREATE TABLE IF NOT EXISTS orb_files (name text PRIMARY KEY, body bytea NOT NULL, saved timestamptz NOT NULL DEFAULT now())")
    return c


def _hash(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _files() -> list[Path]:
    d = storage.path("")
    return [p for p in d.iterdir() if p.is_file() and p.suffix in (".json", ".csv", ".txt")] if d.exists() else []


def restore(tries: int = 5, wait: float = 3) -> int:
    """Bring every file back. If the database cannot be reached the app must not start: an empty start could overwrite good data."""
    for n in range(tries):
        try:
            with _connect() as c:
                rows = c.execute("SELECT name, body FROM orb_files").fetchall()
            break
        except Exception as e:
            if n == tries - 1:
                raise RuntimeError(f"The database did not answer ({type(e).__name__}). Check DATABASE_URL.") from None
            time.sleep(wait)
    d = storage.path("")
    d.mkdir(parents=True, exist_ok=True)
    for name, body in rows:
        if Path(name).name != name:
            continue
        (d / name).write_bytes(bytes(body))
        _seen[name] = _hash(bytes(body))
    return len(rows)


def save(force: bool = False) -> int:
    """Copy changed files. A file still being written is left for the next look, unless force is on."""
    with _lock:
        todo = []
        for p in _files():
            try:
                st = p.stat()
                now = (st.st_mtime_ns, st.st_size)
                still = _size.get(p.name) == now
                _size[p.name] = now
                if st.st_size > MAX_BYTES or not (still or force):
                    continue
                b = p.read_bytes()
            except OSError:
                continue
            if _seen.get(p.name) != _hash(b):
                todo.append((p.name, b))
        if todo:
            with _connect() as c:
                for name, b in todo:
                    c.execute("INSERT INTO orb_files (name, body) VALUES (%s, %s) ON CONFLICT (name) DO UPDATE SET body = excluded.body, saved = now()", (name, b))
            _seen.update({n: _hash(b) for n, b in todo})
            STATUS["saved_at"] = time.time()
        STATUS["error"] = ""
        return len(todo)


def start() -> None:
    if not url():
        return
    restore()
    STATUS["on"] = True

    def loop():
        while True:
            pause = EVERY
            try:
                save()
            except Exception as e:                      # keep trying; the page shows a warning
                STATUS["error"], pause = type(e).__name__, 30
            time.sleep(pause)
    threading.Thread(target=loop, daemon=True).start()


def stop() -> None:
    if STATUS["on"]:
        try:
            save(force=True)
        except Exception:
            pass
