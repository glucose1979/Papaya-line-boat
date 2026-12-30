"""Single-page checker for Taiwan NHI drug reimbursement rules."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.drugs import mentions, resolve_drug
from app.judge import STATUS_LABELS, judge, model_name, unmatched_response
from app.retrieve import has_query_terms, retrieve
from app.samples import SAMPLES
from app.store import INDEX_PATH, get_index, index_loaded, load_index

log = logging.getLogger("nhi")
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
DISCLAIMER = (
    "本工具只依已下載的健保署藥品給付規定條文協助對照，不能取代正式審查。"
    "最終是否給付，以衛生福利部中央健康保險署最新公告與審查結果為準。"
)
ROC_ID = re.compile(r"[A-Za-z][12]\d{8}")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if INDEX_PATH.exists():
        load_index()
        log.info(
            "index loaded clauses=%s updated=%s",
            get_index().get("clause_count"),
            get_index().get("site_updated_roc"),
        )
    else:
        log.warning("rule index missing at %s", INDEX_PATH)
    _start_refresh_thread()
    yield


app = FastAPI(title="健保藥品給付規定檢核", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# 不讓搜尋引擎收錄：所有回應都加上 noindex 標頭。
ROBOTS_TAG = "noindex, nofollow, noarchive"


@app.middleware("http")
async def add_robots_header(request, call_next):
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = ROBOTS_TAG
    return response


class CheckRequest(BaseModel):
    note: str = Field(min_length=1, max_length=8000)
    # Optional drug name typed by the doctor: generic or brand, English or Chinese.
    drug: str | None = Field(default=None, max_length=200)


def _version_payload() -> dict:
    index = get_index()
    chapters = [
        {
            "title": chapter["title"],
            "file_updated": chapter.get("file_updated"),
            "clause_count": chapter.get("clause_count"),
            "source_url": chapter.get("source_url"),
        }
        for chapter in index.get("chapters", [])
    ]
    return {
        "source_page": index.get("source_page"),
        "site_updated_roc": index.get("site_updated_roc"),
        "indexed_at": index.get("indexed_at"),
        "clause_count": index.get("clause_count"),
        "listing_via": index.get("listing_via"),
        "model": model_name(),
        "chapters": chapters,
        "disclaimer": DISCLAIMER,
    }


@app.get("/")
def home() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/robots.txt", include_in_schema=False)
def robots_txt() -> PlainTextResponse:
    return PlainTextResponse("User-agent: *\nDisallow: /\n", media_type="text/plain")


@app.get("/health")
def health():
    if not index_loaded():
        return JSONResponse({"ok": False, "reason": "index-missing"}, status_code=503)
    index = get_index()
    return {
        "ok": True,
        "site_updated_roc": index.get("site_updated_roc"),
        "clause_count": index.get("clause_count"),
    }


@app.get("/api/version")
def version():
    if not index_loaded():
        raise HTTPException(status_code=503, detail="尚未建立給付規定索引")
    return _version_payload()


@app.get("/api/samples")
def samples():
    return {"samples": SAMPLES}


@app.post("/api/check")
def check(body: CheckRequest):
    if not index_loaded():
        raise HTTPException(status_code=503, detail="尚未建立給付規定索引，請先執行 python scripts/ingest_rules.py")
    note = body.note.strip()
    drug = (body.drug or "").strip()
    if ROC_ID.search(note) or (drug and ROC_ID.search(drug)):
        raise HTTPException(status_code=400, detail="摘記裡像是有身分證字號，請刪除後再送出")
    index = get_index()
    drug_found = True
    try:
        if not drug:
            clauses = retrieve(index, note)
        else:
            clauses = retrieve(index, note, extra_terms=[drug], boost_terms=[drug])
            terms, extra, how = resolve_drug(index, drug, clauses)
            if how != "found" or not any(mentions(c, terms) for c in clauses):
                clauses = retrieve(
                    index,
                    note,
                    extra_terms=[drug, *extra, *terms],
                    boost_terms=[drug, *extra, *terms],
                )
            drug_found = any(mentions(c, terms) for c in clauses)
            log.info("drug field how=%s found=%s clauses=%s", how, drug_found, len(clauses))
        if not clauses:
            kind = "no_drug" if not drug and not has_query_terms(index, note) else "no_clause"
            judged = unmatched_response(kind)
        elif drug and not drug_found:
            judged = unmatched_response("no_clause")
            judged["summary"] = f"在藥品給付規定裡找不到藥名「{drug}」的條文。" + judged["summary"]
        else:
            judged = judge(note, clauses, drug)
    except RuntimeError as exc:
        log.info("judge unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="尚未設定 OPENAI_API_KEY，無法呼叫模型") from exc
    except Exception:
        log.exception("judge failed")
        raise HTTPException(status_code=502, detail="模型沒有完成對照，請稍後再試") from None

    status = judged["status"]
    return {
        "status": status,
        "status_label": STATUS_LABELS.get(status, "資料不足無法判斷"),
        "summary": judged["summary"],
        "prior_review_required": judged["prior_review_required"],
        "reasons": judged["reasons"],
        "missing_items": judged["missing_items"],
        "not_in_rules": status == "not_in_rules",
        "drug": drug,
        "rules": {
            "source_page": index.get("source_page"),
            "site_updated_roc": index.get("site_updated_roc"),
            "indexed_at": index.get("indexed_at"),
            "model": judged.get("model"),
            "clauses": [
                {
                    "id": clause["id"],
                    "title": clause.get("title"),
                    "chapter_title": clause.get("chapter_title"),
                    "file_updated": clause.get("file_updated"),
                    "source_url": clause.get("source_url"),
                }
                for clause in clauses
            ],
        },
        "disclaimer": DISCLAIMER,
    }


def _refresh_once() -> None:
    log.info("scheduled rule refresh started")
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ingest_rules.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout or "").strip().splitlines()[-3:]
        log.error("scheduled rule refresh failed: %s", " | ".join(tail))
        return
    load_index()
    log.info("scheduled rule refresh loaded clauses=%s", get_index().get("clause_count"))


def _start_refresh_thread() -> None:
    raw = os.environ.get("RULES_REFRESH_HOURS", "0").strip() or "0"
    try:
        hours = float(raw)
    except ValueError:
        hours = 0
    if hours <= 0:
        return

    def loop() -> None:
        import time

        while True:
            time.sleep(hours * 3600)
            try:
                _refresh_once()
            except Exception:
                log.exception("scheduled rule refresh crashed")

    threading.Thread(target=loop, name="rules-refresh", daemon=True).start()
    log.info("rule refresh scheduled every %s hours", hours)
