"""Split official 藥品給付規定 text into clause-sized chunks."""

from __future__ import annotations

import re

# Clause ids look like 9.54 or 2.8.2.9. A bare "1." is a list item inside a clause.
CLAUSE_HEADER = re.compile(
    r"(?m)^(?P<id>(?:[1-9]|1[0-5])(?:\.\d+){1,6})\.?(?=\s|$|[A-Za-z\u4e00-\u9fff（(])"
)
TONGZE_HEADER = re.compile(r"(?m)^(?P<id>[一二三四五六七八九十百零]+)、")
PAGE_NOISE = re.compile(r"^\s*(?:第\s*\d+\s*節|通則)\s*[-－–]\s*\d+\s*$")
UNIT_AFTER = re.compile(r"^(?:mg|ml|mL|g|mcg|μg|ug|ng|IU|U)\b")

CN_SECTION = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
    "十一": 11,
    "十二": 12,
    "十三": 13,
    "十四": 14,
    "十五": 15,
}


def section_number_from_title(title: str) -> str | None:
    if title.startswith("通則"):
        return "通則"
    match = re.match(r"第([一二三四五六七八九十]+)節", title.strip())
    if not match:
        return None
    return str(CN_SECTION.get(match.group(1), "")) or None


def clean_extracted_text(text: str) -> str:
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for raw in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if not line or PAGE_NOISE.match(line):
            continue
        lines.append(line)
    return "\n".join(lines)


def _is_false_header(text: str, start: int, end: int) -> bool:
    rest = text[end : end + 12].lstrip()
    return bool(UNIT_AFTER.match(rest))


def _slices(text: str, pattern: re.Pattern[str]) -> list[tuple[str, str]]:
    matches = [m for m in pattern.finditer(text) if not _is_false_header(text, m.start(), m.end())]
    if not matches:
        return []
    chunks: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.start() : stop].strip()
        if body:
            chunks.append((match.group("id"), body))
    return chunks


def chunk_regulation(text: str, *, section: str | None) -> list[tuple[str, str]]:
    """Return (clause_id, text) pairs.

    Numeric clauses (9.54, 2.8.2.9) are preferred. 通則 falls back to 一、二、三.
    If nothing matches, the whole chapter is one chunk so the text is not dropped.
    """
    cleaned = clean_extracted_text(text)
    if not cleaned:
        return []
    chunks = _slices(cleaned, CLAUSE_HEADER)
    if not chunks and (section == "通則" or section is None):
        chunks = _slices(cleaned, TONGZE_HEADER)
        chunks = [(f"通則{clause_id}", body) for clause_id, body in chunks]
    if not chunks and section:
        clause_id = section if section == "通則" else section
        chunks = [(clause_id, cleaned)]
    return chunks


def clause_title(clause_id: str, body: str) -> str:
    first = body
    prefix = clause_id if clause_id.startswith("通則") else clause_id
    if first.startswith(prefix):
        first = first[len(prefix) :].lstrip(" .、．")
    first = first.split("\n", 1)[0].strip()
    return first[:160]
