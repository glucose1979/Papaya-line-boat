#!/usr/bin/env python3
"""Download the current 健保署藥品給付規定 and rebuild data/index.json.

The listing page is https://www.nhi.gov.tw/ch/cp-7593-ad2a9-3397-1.html
(通則 and 第1–15節, PDF / Word / ODT). Cloudflare often challenges the HTML
page. This script tries that page directly, then a reader mirror that still
points at the official file URLs. The regulation bytes are always downloaded
from nhi.gov.tw.

Usage:
    python scripts/ingest_rules.py
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bs4 import BeautifulSoup  # noqa: E402
from curl_cffi import requests  # noqa: E402

from app.chunking import chunk_regulation, clause_title, section_number_from_title  # noqa: E402
from app.extract import extract_text  # noqa: E402
from app.store import add_supplemental  # noqa: E402

SOURCE_PAGE = "https://www.nhi.gov.tw/ch/cp-7593-ad2a9-3397-1.html"
READER_PAGE = "https://r.jina.ai/" + SOURCE_PAGE
RAW_DIR = ROOT / "data" / "raw"
INDEX_PATH = ROOT / "data" / "index.json"
REGULATION = re.compile(r"^(通則|第[一二三四五六七八九十]+節)")
FILE_DATE = re.compile(r"[（(](\d{2,3}\.\d{1,2}\.\d{1,2})\s*更新[）)]")
SITE_DATE = re.compile(r"更新日期\s*(\d{3}-\d{1,2}-\d{1,2})")
FORMAT_ORDER = ("docx", "odt", "pdf", "doc")
LATIN = re.compile(r"[A-Za-z][A-Za-z0-9\-]{3,}")
ALIAS_STOP = {
    "tablet", "tablets", "capsule", "capsules", "injection", "oral", "film",
    "coated", "adult", "adults", "patient", "patients", "treatment", "limited",
    "with", "from", "that", "this", "after", "before", "daily", "dose",
    "using", "used", "only", "must", "have", "been", "such", "than", "then",
    "into", "onto", "over", "under", "between", "within", "without",
}


def _session():
    return requests.Session(impersonate="firefox147")


def fetch_listing(session) -> tuple[str, str]:
    response = session.get(SOURCE_PAGE, timeout=60)
    text = response.text if response.status_code == 200 else ""
    if response.status_code == 200 and "藥品給付規定" in text and "downloadFiles" in text:
        return "html", text
    reader = session.get(
        READER_PAGE,
        timeout=90,
        headers={"Accept": "text/plain", "X-Return-Format": "markdown"},
    )
    reader.raise_for_status()
    if "nhi.gov.tw/ch/dl-" not in reader.text:
        raise RuntimeError(
            "無法取得健保署藥品給付規定目錄。直接開啟列表頁被拒絕，讀者鏡像也沒有官方下載連結。"
        )
    return "markdown", reader.text


def _abs(url: str) -> str:
    if url.startswith("http"):
        return url
    return urljoin("https://www.nhi.gov.tw/", url)


def parse_html(html: str) -> tuple[list[dict], str | None]:
    soup = BeautifulSoup(html, "lxml")
    site = None
    time_el = soup.select_one("section.pubInfo time")
    if time_el and time_el.get_text(strip=True):
        site = time_el.get_text(strip=True)
    else:
        match = SITE_DATE.search(soup.get_text(" ", strip=True))
        site = match.group(1) if match else None
    documents = []
    for name in soup.select("span.fileName"):
        title = name.get_text(strip=True)
        if not REGULATION.match(title):
            continue
        links = {}
        for anchor in name.parent.select("a[href]"):
            href = anchor.get("href") or ""
            ext = href.rsplit(".", 1)[-1].lower()
            if ext in FORMAT_ORDER and ext not in links:
                links[ext] = _abs(href)
        if links:
            documents.append({"title": title, "links": links})
    return documents, site


def parse_markdown(text: str) -> tuple[list[dict], str | None]:
    site_match = SITE_DATE.search(text)
    site = site_match.group(1) if site_match else None
    documents = []
    blocks = re.split(r"\n(?=\*   )", text)
    link_re = re.compile(r"\[[^\]]+\]\((https://www\.nhi\.gov\.tw/ch/dl-[^)\s]+)")
    for block in blocks:
        first = block.strip().split("\n", 1)[0]
        first = re.sub(r"^\*\s+", "", first).strip()
        if not REGULATION.match(first):
            continue
        links = {}
        for url in link_re.findall(block):
            ext = url.split("?", 1)[0].rsplit(".", 1)[-1].lower()
            if ext in FORMAT_ORDER and ext not in links:
                links[ext] = url
        if links:
            documents.append({"title": first, "links": links})
    return documents, site


def _magic_ok(ext: str, content: bytes) -> bool:
    if content[:15].lstrip().lower().startswith(b"<!doctype") or content[:6].lower().startswith(b"<html"):
        return False
    if ext == "pdf":
        return content.startswith(b"%PDF")
    if ext in {"docx", "odt"}:
        return content.startswith(b"PK")
    if ext == "doc":
        return content.startswith(b"\xd0\xcf\x11\xe0")
    return False


def download_one(session, document: dict) -> tuple[Path, str, str]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    errors = []
    for ext in FORMAT_ORDER:
        url = document["links"].get(ext)
        if not url:
            continue
        try:
            response = session.get(url, timeout=120)
        except Exception as exc:  # network
            errors.append(f"{ext}: {exc}")
            continue
        if response.status_code != 200 or not _magic_ok(ext, response.content):
            errors.append(f"{ext}: HTTP {response.status_code}")
            continue
        safe = re.sub(r"[^\w\u4e00-\u9fff.\-]+", "_", document["title"])[:80]
        path = RAW_DIR / f"{safe}.{ext}"
        path.write_bytes(response.content)
        return path, url, ext
    raise RuntimeError(f"{document['title']} 下載失敗：{'; '.join(errors)}")


def collect_aliases(title: str, body: str) -> list[str]:
    head = title + "\n" + "\n".join(body.split("\n")[:6])
    found: set[str] = set()
    for match in LATIN.finditer(head):
        word = match.group(0).lower()
        if word not in ALIAS_STOP:
            found.add(word)
    return sorted(found)


def build() -> dict:
    session = _session()
    kind, listing = fetch_listing(session)
    documents, site_updated = (parse_html(listing) if kind == "html" else parse_markdown(listing))
    if len(documents) < 10:
        raise RuntimeError(f"目錄只解析到 {len(documents)} 份規定，預期至少含通則與各節。")
    clauses = []
    chapters = []
    for document in documents:
        path, url, ext = download_one(session, document)
        text = extract_text(path)
        section = section_number_from_title(document["title"])
        parts = chunk_regulation(text, section=section)
        file_updated = None
        dated = FILE_DATE.search(document["title"])
        if dated:
            file_updated = dated.group(1)
        chapters.append(
            {
                "title": document["title"],
                "section": section,
                "file_updated": file_updated,
                "source_url": url,
                "format": ext,
                "clause_count": len(parts),
            }
        )
        print(f"{document['title']}  {ext}  clauses={len(parts)}  bytes={path.stat().st_size}", flush=True)
        for clause_id, body in parts:
            clauses.append(
                {
                    "id": clause_id,
                    "section": section,
                    "title": clause_title(clause_id, body),
                    "text": body,
                    "aliases": collect_aliases(clause_title(clause_id, body), body),
                    "chapter_title": document["title"],
                    "file_updated": file_updated,
                    "source_url": url,
                }
            )
    by_id = {clause["id"]: clause for clause in clauses}
    for clause in clauses:
        if "." not in clause["id"]:
            clause["parent_id"] = None
            continue
        parent = clause["id"].rsplit(".", 1)[0]
        clause["parent_id"] = parent if parent in by_id else None
    return {
        "source_page": SOURCE_PAGE,
        "listing_via": kind,
        "site_updated_roc": site_updated,
        "indexed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "chapters": chapters,
        "clause_count": len(clauses),
        "clauses": clauses,
    }


def main() -> None:
    index = build()
    add_supplemental(index)
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {INDEX_PATH} clauses={index['clause_count']} site_updated={index['site_updated_roc']}")


if __name__ == "__main__":
    main()
