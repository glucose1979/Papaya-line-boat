"""Load the local clause index built by scripts/ingest_rules.py."""

from __future__ import annotations

import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = ROOT / "data" / "index.json"

_lock = threading.Lock()
_index: dict | None = None


def prepare_index(data: dict) -> dict:
    alias_index: list[tuple[str, str]] = []
    for clause in data.get("clauses", []):
        clause["search"] = (clause.get("title", "") + "\n" + clause.get("text", "")).lower()
        for alias in clause.get("aliases") or []:
            alias_index.append((str(alias).lower(), clause["id"]))
    data["alias_index"] = alias_index
    return data


def load_index(path: Path | None = None) -> dict:
    global _index
    target = path or INDEX_PATH
    with target.open(encoding="utf-8") as handle:
        data = json.load(handle)
    prepare_index(data)
    with _lock:
        _index = data
    return data


def get_index() -> dict:
    with _lock:
        if _index is None:
            raise FileNotFoundError(INDEX_PATH)
        return _index


def index_loaded() -> bool:
    with _lock:
        return _index is not None
