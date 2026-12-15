"""Trade journal saved to disk (data/journal.json) so it survives restarts."""
from __future__ import annotations

import json
import os
from pathlib import Path

PATH = Path(os.getenv("ORB_DATA_DIR", Path(__file__).resolve().parent.parent / "data")) / "journal.json"


def _load() -> list[dict]:
    return json.loads(PATH.read_text()) if PATH.exists() else []


def _save(rows: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(rows, indent=1))


def list_entries() -> list[dict]:
    return _load()


def import_trades(trades: list[dict], source: str) -> int:
    rows = _load()
    seen = {(r["entry_ts"], r["exit_ts"], r["source"]) for r in rows}
    added = 0
    for t in trades:
        key = (t["entry_ts"], t["exit_ts"], source)
        if key in seen:
            continue
        rows.append({"id": len(rows) + 1, "source": source, "note": "", **t})
        added += 1
    _save(rows)
    return added


def set_note(entry_id: int, note: str) -> dict:
    rows = _load()
    for r in rows:
        if r["id"] == entry_id:
            r["note"] = note[:1000]
            _save(rows)
            return r
    raise KeyError("no such journal entry")
