"""Find the 給付規定 clauses that mention the drug, class, or indication."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.aliases import expand_query

LATIN = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}")
# Only explicit citations. Bare decimals such as "PSA 2.1" are lab values, not clause ids.
CLAUSE_ID = re.compile(r"(?:條文|條款|規定|給付)\s*((?:[1-9]|1[0-5])(?:\.\d+){1,6})")
STOP = {
    "with", "and", "the", "for", "tablet", "tablets", "capsule", "injection",
    "oral", "daily", "film", "coated", "adult", "male", "dose", "using",
    "patient", "patients", "treatment", "plus", "from", "this", "that",
    "tab", "cap", "inj", "use", "used",
    "qmax", "psa", "ecog", "ipss", "gfr", "egfr", "bnp", "hba1c", "mmse", "cdr",
    "alt", "ast", "wbc", "anc", "sec",
}
DRUG_SCORE = 20
MAX_CLAUSES = 8
MAX_CHARS = 42000
MAX_CLAUSE_CHARS = 14000


@dataclass(frozen=True)
class Hit:
    clause: dict
    score: int


def _contains(haystack: str, term: str) -> bool:
    if any("\u4e00" <= ch <= "\u9fff" for ch in term):
        return term.lower() in haystack
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", haystack) is not None


def _terms(note: str, alias_index: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """Return (drug_terms, mentioned_clause_ids)."""
    folded = note.lower()
    terms: list[str] = []
    seen: set[str] = set()

    def add(term: str) -> None:
        key = term.strip().lower()
        if len(key) < 3 or key in STOP or key in seen:
            return
        seen.add(key)
        terms.append(key)

    for match in LATIN.finditer(note):
        add(match.group(0))
    for extra in expand_query(note):
        add(extra)
    for alias, _clause_id in alias_index:
        if len(alias) >= 4 and _contains(folded, alias):
            add(alias)
    ids = []
    for match in CLAUSE_ID.finditer(note):
        clause_id = match.group(1)
        if clause_id not in ids:
            ids.append(clause_id)
    return terms, ids


def has_query_terms(index: dict, note: str) -> bool:
    terms, mentioned_ids = _terms(note, index.get("alias_index", []))
    return bool(terms or mentioned_ids)


def _extra_terms(extra: list[str] | None) -> list[str]:
    out: list[str] = []
    for term in extra or []:
        key = term.strip().lower()
        if len(key) >= 2 and key not in STOP and key not in out:
            out.append(key)
    return out


def _score_clause(clause: dict, terms: list[str], mentioned_ids: list[str]) -> int:
    clause_id = clause["id"]
    title = clause.get("title", "").lower()
    blob = clause.get("search") or (title + "\n" + clause.get("text", "").lower())
    score = 0
    if clause_id in mentioned_ids or any(
        clause_id == item or clause_id.startswith(item + ".") for item in mentioned_ids
    ):
        score += 200
    for term in terms:
        in_title = _contains(title, term)
        in_body = _contains(blob, term)
        if in_title:
            score += 36 if len(term) >= 6 else 24
        elif in_body:
            score += 16 if len(term) >= 6 else 10
    return score


def retrieve(
    index: dict,
    note: str,
    extra_terms: list[str] | None = None,
    boost_terms: list[str] | None = None,
) -> list[dict]:
    """extra_terms: names added to the search (e.g. the typed drug / its generic).
    boost_terms: names of the drug under review; clauses naming them in the title rank first."""
    clauses: list[dict] = index.get("clauses", [])
    by_id = {clause["id"]: clause for clause in clauses}
    alias_index: list[tuple[str, str]] = index.get("alias_index", [])
    terms, mentioned_ids = _terms(note, alias_index)
    for term in _extra_terms(extra_terms):
        if term not in terms:
            terms.append(term)
    boost = _extra_terms(boost_terms)
    if not terms and not mentioned_ids:
        return []

    ranked: list[Hit] = []
    titled: set[str] = set()
    for clause in clauses:
        score = _score_clause(clause, terms, mentioned_ids)
        if score >= DRUG_SCORE:
            title = clause.get("title", "").lower()
            if boost and any(_contains(title, term) for term in boost):
                titled.add(clause["id"])
                score += 100
            ranked.append(Hit(clause, score))
    ranked.sort(key=lambda hit: (-hit.score, hit.clause["id"]))

    chosen: dict[str, int] = {}
    for hit in ranked[:MAX_CLAUSES]:
        chosen[hit.clause["id"]] = max(chosen.get(hit.clause["id"], 0), hit.score)
        parent = hit.clause.get("parent_id")
        if parent and parent in by_id:
            chosen.setdefault(parent, hit.score - 1)
        prefix = hit.clause["id"] + "."
        children = [clause for clause in clauses if clause["id"].startswith(prefix)]
        # Pull sub-clauses when the parent is the hit and there are only a few.
        if len(children) <= 6 or hit.clause["id"] in titled:
            for child in children:
                chosen.setdefault(child["id"], hit.score - 2)

    ordered = sorted(chosen, key=lambda clause_id: (-chosen[clause_id], _id_key(clause_id)))
    selected: list[dict] = []
    total = 0
    for clause_id in ordered:
        clause = by_id[clause_id]
        text = clause["text"]
        truncated = False
        if len(text) > MAX_CLAUSE_CHARS:
            text = text[:MAX_CLAUSE_CHARS]
            truncated = True
        if total + len(text) > MAX_CHARS and selected:
            break
        total += len(text)
        selected.append({**clause, "text": text, "truncated": truncated})
    return selected


def _id_key(clause_id: str) -> tuple:
    parts: list[int] = []
    for part in clause_id.replace("通則", "0").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)
