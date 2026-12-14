"""Load the local clause index built by scripts/ingest_rules.py."""

from __future__ import annotations

import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = ROOT / "data" / "index.json"
# Hand-added official clauses outside the 藥品給付規定 (e.g. 特殊材料給付規定).
SUPPLEMENTAL_PATH = ROOT / "data" / "supplemental_rules.json"

_lock = threading.Lock()
_index: dict | None = None


def add_supplemental(data: dict, path: Path | None = None) -> dict:
    """Append supplemental clauses unless an ingest already included them."""
    target = path or SUPPLEMENTAL_PATH
    if not target.exists():
        return data
    extra = json.loads(target.read_text(encoding="utf-8")).get("clauses", [])
    clauses = data.setdefault("clauses", [])
    have = {clause["id"] for clause in clauses}
    added = 0
    for clause in extra:
        if clause["id"] in have:
            continue
        clauses.append(dict(clause))
        have.add(clause["id"])
        added += 1
    if added:
        data["clause_count"] = len(clauses)
        data["supplemental_count"] = added
    return data


def prepare_index(data: dict) -> dict:
    add_supplemental(data)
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
