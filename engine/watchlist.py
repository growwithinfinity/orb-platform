"""Your own list of stocks to track. Symbols are Yahoo-style (RELIANCE.NS)."""
from __future__ import annotations

from . import storage

FILE = "watchlist.json"


def norm(sym: str) -> str:
    s = sym.strip().upper().replace(" ", "")
    if not s:
        raise ValueError("empty symbol")
    if not (s.startswith("^") or "." in s):
        s += ".NS"
    return s


def get() -> list[str]:
    return storage.load(FILE, [])


def add(sym: str) -> list[str]:
    rows = get()
    s = norm(sym)
    if s not in rows:
        rows.append(s)
        storage.save(FILE, rows)
    return rows


def remove(sym: str) -> list[str]:
    s = norm(sym)
    rows = [r for r in get() if r != s]
    storage.save(FILE, rows)
    return rows
