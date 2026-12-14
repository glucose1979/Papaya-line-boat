"""Extract plain text from the official docx / odt / pdf / doc files."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

ODT_NS = {
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
}


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return _docx(path)
    if suffix == ".odt":
        return _odt(path)
    if suffix == ".pdf":
        return _pdf(path)
    if suffix == ".doc":
        return _doc(path)
    raise ValueError(f"unsupported file type: {path.name}")


def _docx(path: Path) -> str:
    document = Document(str(path))
    lines: list[str] = []
    body = document.element.body
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            text = Paragraph(child, document).text.strip()
            if text:
                lines.append(text)
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            for row in table.rows:
                cells = []
                seen: set[str] = set()
                for cell in row.cells:
                    value = " ".join(p.text.strip() for p in cell.paragraphs if p.text.strip())
                    if value and value not in seen:
                        seen.add(value)
                        cells.append(value)
                if cells:
                    lines.append(" | ".join(cells))
    return "\n".join(lines)


def _odt(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("content.xml")
    root = ET.fromstring(xml)
    lines: list[str] = []
    for node in root.iter():
        tag = node.tag
        if tag == f"{{{ODT_NS['text']}}}p":
            text = "".join(node.itertext()).strip()
            if text:
                lines.append(text)
        elif tag == f"{{{ODT_NS['table']}}}table-row":
            cells = []
            for cell in node.findall(f"{{{ODT_NS['table']}}}table-cell"):
                value = "".join(cell.itertext()).strip()
                if value:
                    cells.append(value)
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def _pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    pages: list[str] = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


def _doc(path: Path) -> str:
    """Legacy .doc. Prefer pdf/docx; this path is only used when those fail."""
    import shutil
    import subprocess

    antiword = shutil.which("antiword")
    if not antiword:
        raise RuntimeError("legacy .doc needs antiword, and it is not installed")
    result = subprocess.run(
        [antiword, "-m", "UTF-8", str(path)],
        check=True,
        capture_output=True,
    )
    return result.stdout.decode("utf-8", errors="replace")
