"""Resolve the drug name a clinician typed (generic or brand, English or Chinese).

Brand names often appear in clause titles as 「（如Xtandi）」. This module builds a
brand -> generic map from those titles, adds the hand-written aliases, and falls
back to a small model call for brands the rules never spell out.
"""

from __future__ import annotations

import json
import logging
import os
import re

from app.aliases import EXPANSIONS
from app.retrieve import STOP, _contains

log = logging.getLogger("nhi.drugs")

CJK = re.compile(r"[\u4e00-\u9fff]")
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}")
# 「generic（如Brand、Brand2）」 inside a clause title.
BRAND_IN_TITLE = re.compile(r"([^（）()、；;：:，,]{2,60}?)\s*[（(]\s*如\s*([^）)]{1,120})[）)]")
DOSE = re.compile(r"\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|ml|iu|單位|毫克)?", re.I)
FORM_WORDS = {
    "tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "capsules",
    "inj", "injection", "sr", "er", "xr", "cr", "odt", "fc", "film", "coated",
    "solution", "suspension", "extended", "release", "lyophilized", "hcl",
    "錠", "膠囊", "注射", "注射液", "膜衣錠", "持續性", "緩釋",
}


def _clean(name: str) -> str:
    name = DOSE.sub(" ", name)
    words = [w for w in re.split(r"[\s　]+", name.strip()) if w and w.lower() not in FORM_WORDS]
    return " ".join(words).strip(" 、,.")


def _generic_before(raw: str) -> str:
    """Take the drug name right before 「(如...)」, dropping class labels."""
    raw = raw.strip()
    raw = re.split(r"[：:]|用於|之", raw)[-1].strip()
    return _clean(raw)


def build_brand_map(index: dict) -> dict[str, list[str]]:
    """brand (lower) -> generic names, from clause titles and the alias table."""
    mapping: dict[str, list[str]] = {}

    def link(brand: str, generic: str) -> None:
        brand = _clean(brand).lower()
        generic = generic.strip()
        if len(brand) < 2 or not generic or brand == generic.lower():
            return
        bucket = mapping.setdefault(brand, [])
        if generic.lower() not in [g.lower() for g in bucket]:
            bucket.append(generic)

    for clause in index.get("clauses", []):
        title = clause.get("title", "")
        for match in BRAND_IN_TITLE.finditer(title):
            generic = _generic_before(match.group(1))
            if not generic or len(generic) > 40:
                continue
            for brand in re.split(r"[、,，;；]|\s或\s", match.group(2)):
                link(brand, generic)
    for triggers, extras in EXPANSIONS:
        latin = [t for t in extras if not CJK.search(t)]
        generic = latin[0] if latin else extras[0]
        for trigger in triggers:
            link(trigger, generic)
            for extra in extras:
                link(trigger, extra)
    return mapping


def _lookup_brand(brand_map: dict[str, list[str]], drug: str) -> list[str]:
    key = _clean(drug).lower()
    if not key:
        return []
    if key in brand_map:
        return list(brand_map[key])
    found: list[str] = []
    # 「Xtandi 40mg 軟膠囊」 or 「安可坦軟膠囊」: brand contained in the typed text.
    for brand, generics in brand_map.items():
        if len(brand) >= 3 and (brand in key or (len(key) >= 3 and key in brand)):
            for g in generics:
                if g not in found:
                    found.append(g)
    return found


def model_normalize(drug: str) -> list[str]:
    """Ask the model for the generic (English) ingredient name(s). Returns [] on failure."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key or os.environ.get("DRUG_NORMALIZE_MODEL_CALL", "1") == "0":
        return []
    from openai import OpenAI

    from app.judge import model_name

    try:
        client = OpenAI(api_key=api_key, timeout=30)
        response = client.responses.create(
            model=model_name(),
            instructions=(
                "你是藥品名稱對照工具。使用者給一個藥名（可能是商品名、中文商品名或學名）。"
                "只回傳 JSON：{\"generic\": [英文學名小寫, ...]}。複方列出所有成分。"
                "不確定就回 {\"generic\": []}。不要回其他文字。"
            ),
            input=drug,
            text={
                "format": {
                    "type": "json_schema",
                    "name": "drug_generic",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"generic": {"type": "array", "items": {"type": "string"}}},
                        "required": ["generic"],
                    },
                }
            },
        )
        names = json.loads(response.output_text).get("generic") or []
    except Exception:
        log.exception("drug normalize failed")
        return []
    out = []
    for name in names:
        name = str(name).strip().lower()
        if 2 < len(name) <= 60 and name not in STOP:
            out.append(name)
    log.info("drug normalize returned %s names", len(out))
    return out


def _terms_from(names: list[str]) -> list[str]:
    terms: list[str] = []
    for name in names:
        name = name.strip().lower()
        if not name:
            continue
        candidates = [name] if CJK.search(name) else [m.group(0).lower() for m in LATIN_WORD.finditer(name)]
        for c in candidates:
            if len(c) >= 3 and c not in STOP and c not in terms:
                terms.append(c)
    return terms


def mentions(clause: dict, terms: list[str]) -> bool:
    title = clause.get("title", "").lower()
    blob = clause.get("search") or (title + "\n" + clause.get("text", "").lower())
    return any(_contains(title, t) or _contains(blob, t) for t in terms)


def resolve_drug(index: dict, drug: str, retrieved: list[dict]) -> tuple[list[str], list[str], str]:
    """Return (drug_terms, extra_names_for_retrieval, how).

    drug_terms: names that identify the drug itself (typed name + known generics/brands).
    extra_names_for_retrieval: names to add to the query when retrieval missed the drug.
    """
    drug = drug.strip()
    brand_map = index.get("_brand_map")
    if brand_map is None:
        brand_map = build_brand_map(index)
        index["_brand_map"] = brand_map
    typed = _terms_from([_clean(drug) or drug])
    known = _lookup_brand(brand_map, drug)
    # Reverse: typed generic -> brands in titles, so 「(如Xtandi)」 titles score too.
    key = _clean(drug).lower()
    for brand, generics in brand_map.items():
        if key and any(key == g.lower() for g in generics) and brand not in known:
            known.append(brand)
    terms = _terms_from([drug] + typed + known)
    if any(mentions(clause, terms) for clause in retrieved):
        return terms, [], "found"
    if known:
        return terms, known, "alias"
    guessed = model_normalize(drug)
    if guessed:
        more: list[str] = list(guessed)
        for g in guessed:
            more += _lookup_brand(brand_map, g)
        return _terms_from(terms + more), more, "model"
    return terms, [], "none"
