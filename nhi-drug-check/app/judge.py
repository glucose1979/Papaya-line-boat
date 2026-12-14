"""Ask the model to judge a note using only the retrieved official clauses."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from openai import OpenAI

log = logging.getLogger("nhi.judge")

DEFAULT_MODEL = "gpt-6.2-sol"

STATUS_LABELS = {
    "compliant": "符合",
    "non_compliant": "不符合",
    "insufficient": "資料不足無法判斷",
    "not_in_rules": "資料不足無法判斷",
}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {
            "type": "string",
            "enum": ["compliant", "non_compliant", "insufficient", "not_in_rules"],
        },
        "summary": {"type": "string"},
        "prior_review_required": {"type": "boolean"},
        "reasons": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "clause_id": {"type": "string"},
                    "excerpt": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["clause_id", "excerpt", "explanation"],
            },
        },
        "missing_items": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status", "summary", "prior_review_required", "reasons", "missing_items"],
}

SYSTEM = """你是台灣全民健康保險藥品給付規定的對照助理，服務對象是泌尿科醫師。
你只能根據使用者訊息裡提供的「健保署藥品給付規定」條文判斷，禁止用條文以外的記憶補上適應症、劑量、線別或審查條件。

判定：
- compliant（符合）：條文所列、且與本次處方相關的條件，病歷摘記都已明確寫出並符合。若條文要求事前審查但摘記尚未寫「已核准」，臨床條件仍可視為符合，並把送審應檢附文件列入 missing_items，prior_review_required 設為 true。
- non_compliant（不符合）：摘記已寫出的事實與條文衝突（例如適應症不在條文允許範圍、已使用過不得再用的藥、ECOG 或療程超過上限）。
- insufficient（資料不足無法判斷）：條文有涵蓋此藥，但某個必要條件摘記完全沒寫，無法判斷符合或不符合。不要把沒寫的項目當成符合。
- not_in_rules：提供的條文沒有規範這個藥品或這次的用途。不要猜健保是否給付。
- 若條文的標題是複方或其他藥品，只在內文提到本次藥名，不得用該條文否准單方。此時若沒有規範「這個藥本身」的條文，status = not_in_rules，summary 可以註明檢索到的是哪一個複方規定。
- 若條文標題就是本次藥品，但允許的適應症不含摘記寫的用途，status = non_compliant，並引用限制適應症的原文。

寬鬆處理的條件（不要因此降級）：
- 一般身體狀況與排除型／安全性條件：例如 ECOG 或體能狀態、NYHA 或心衰竭分級、心肺功能、肝功能（GOT、GPT、膽紅素、Child-Pugh）、腎功能（creatinine、eGFR）、預期壽命、未控制的糖尿病、活動性自體免疫疾病、器官移植等排除條件。
  - 摘記沒有提到該排除情況，或寫「正常」「心肺與肝腎功能正常」之類的敘述，一律視為符合該條件，不可因此判 insufficient 或 non_compliant，也不要因為沒寫具體數值或分級（例如沒寫 NYHA 級別、沒寫 eGFR 數值）而降級。
  - 只有摘記明確寫出符合排除的情況（例如心衰竭 NYHA III、eGFR 低於條文門檻、ECOG 3、肝功能明顯異常）時，才算不符合。
  - 這類條件請列入 missing_items 作為送審提醒，例如「建議附心臟功能／肝腎功能檢查以備審查」「建議附 ECOG 評估資料」。
- 療程長度或時間上限（例如「原則上每一療程以六個月為限」、續用條件）：摘記沒寫療程長度時，不要因此判 insufficient；視為符合，並在 missing_items 提醒，例如「原則上每一療程以六個月為限，續用時須以排尿紀錄本及 GRA 評估療效分數達 4 分以上」。若摘記明確寫出超過上限，才算不符合。
- 核心適應症條件仍嚴格：診斷、分期或轉移狀態、先前治療線別與療程數、治療反應（CR/PR/SD/惡化）、生物標記、PSA 等。摘記沒寫這些核心條件時，仍可判 insufficient；寫出且衝突時判 non_compliant。

引用：
- reasons 的 clause_id 必須是提供條文的編號。
- excerpt 必須是該條文的連續原文，不要改寫，長度 40 到 180 字。
- explanation 用繁體中文說明這段原文和這次病歷的關係。
- 病歷摘記已經寫出的事實（例如 Gleason、PSA 數值、先前藥品）視為已提供，不要因為「沒有附上報告影本」就改判 insufficient；報告影本請列入 missing_items，當作送審清單。
- 若條文寫「須經事前審查」，prior_review_required 必須為 true。
- summary 用一到兩句繁體中文。
"""


def model_name() -> str:
    return os.environ.get("OPENAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _squash(text: str) -> str:
    return re.sub(r"[\s\u3000，。、；：:;,.\-—()（）【】\[\]「」\"'《》]+", "", text)


def _ground(payload: dict, clauses: list[dict]) -> dict:
    by_id = {clause["id"]: clause for clause in clauses}
    grounded = []
    for reason in payload.get("reasons") or []:
        excerpt = str(reason.get("excerpt") or "").strip()
        requested = str(reason.get("clause_id") or "").strip().rstrip(".")
        host = by_id.get(requested)
        flat_excerpt = _squash(excerpt)
        if host is None or (flat_excerpt and flat_excerpt not in _squash(host["text"])):
            host = None
            for clause in clauses:
                if flat_excerpt and len(flat_excerpt) >= 8 and flat_excerpt in _squash(clause["text"]):
                    host = clause
                    break
        if host is None or len(flat_excerpt) < 8:
            continue
        grounded.append(
            {
                "clause_id": host["id"],
                "excerpt": excerpt,
                "explanation": str(reason.get("explanation") or "").strip(),
            }
        )
    payload["reasons"] = grounded
    status = payload.get("status")
    if status in {"compliant", "non_compliant"} and not grounded:
        payload["status"] = "insufficient"
        payload["summary"] = (
            "模型引用無法對回檢索到的給付規定原文，因此不作成符合或不符合的結論。"
            + str(payload.get("summary") or "")
        ).strip()
    if payload.get("status") not in STATUS_LABELS:
        payload["status"] = "insufficient"
    payload["missing_items"] = [str(item).strip() for item in payload.get("missing_items") or [] if str(item).strip()]
    payload["prior_review_required"] = bool(payload.get("prior_review_required"))
    return payload


def _prompt(note: str, clauses: list[dict], drug: str = "") -> str:
    blocks = []
    for clause in clauses:
        note_trunc = "（此條僅摘入前段，若關鍵條件可能在省略處，請判資料不足。）" if clause.get("truncated") else ""
        blocks.append(
            f"【條文 {clause['id']}】{clause.get('chapter_title', '')}；檔案註記 {clause.get('file_updated') or '未標示'}\n"
            f"{clause['text']}{note_trunc}"
        )
    return (
        "以下條文來自健保署公布的藥品給付規定，請只依這些文字判斷。\n\n"
        + "\n\n".join(blocks)
        + "\n\n---\n"
        + (
            f"本次要檢核的藥品（醫師填寫，可能是學名或商品名）：{drug.strip()}\n"
            "請針對這個藥品判斷是否符合給付規定；摘記中提到的其他藥品只當作先前或併用治療。\n"
            if drug.strip()
            else ""
        )
        + "病歷摘記：\n"
        + note.strip()
    )


def unmatched_response(kind: str) -> dict:
    if kind == "no_drug":
        summary = "摘記裡沒有可對到給付規定的藥品學名或商品名，無法判斷。請寫上藥名、劑量與診斷。"
        missing = ["藥品學名或商品名", "劑量與頻次", "診斷或使用目的"]
    else:
        summary = "檢索到的藥品給付規定沒有此藥品（或此次用途）的條文。本工具不臆測是否給付，請另查藥品給付項目表是否收載，並以健保署公告為準。"
        missing = ["確認藥品給付項目表是否收載該成分", "若屬特殊病例，另案申請事前審查"]
    return {
        "status": "not_in_rules" if kind == "no_clause" else "insufficient",
        "summary": summary,
        "prior_review_required": False,
        "reasons": [],
        "missing_items": missing,
        "model": None,
    }


def judge(note: str, clauses: list[dict], drug: str = "") -> dict:
    if not clauses:
        # Caller decides no_drug vs no_clause. Default is no covering clause.
        return unmatched_response("no_clause")
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")

    client = OpenAI(api_key=api_key)
    model = model_name()
    # Log only sizes and clause ids. Never log the note or the prompt.
    log.info(
        "judge start model=%s clauses=%s note_chars=%s",
        model,
        ",".join(clause["id"] for clause in clauses),
        len(note),
    )
    response = client.responses.create(
        model=model,
        instructions=SYSTEM,
        input=_prompt(note, clauses, drug),
        text={
            "format": {
                "type": "json_schema",
                "name": "nhi_reimbursement_check",
                "strict": True,
                "schema": SCHEMA,
            }
        },
    )
    raw = response.output_text
    payload = json.loads(raw)
    payload = _ground(payload, clauses)
    payload["model"] = model
    log.info("judge done status=%s reasons=%s", payload["status"], len(payload["reasons"]))
    return payload
