"""Tiny JSON file storage shared by watchlist and budget (data/ folder, or env ORB_DATA_DIR)."""
from __future__ import annotations

import json
import os
from pathlib import Path


def path(name: str) -> Path:
    return Path(os.getenv("ORB_DATA_DIR", Path(__file__).resolve().parent.parent / "data")) / name


def load(name: str, default):
    p = path(name)
    return json.loads(p.read_text()) if p.exists() else default


def save(name: str, obj) -> None:
    p = path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=1))
