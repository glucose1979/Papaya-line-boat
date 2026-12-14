const note = document.querySelector("#note");
const submit = document.querySelector("#submit");
const loading = document.querySelector("#loading");
const error = document.querySelector("#error");
const statusEl = document.querySelector("#status");
const summary = document.querySelector("#summary");
const prior = document.querySelector("#prior");
const rulesUsed = document.querySelector("#rules-used");
const reasons = document.querySelector("#reasons");
const missing = document.querySelector("#missing");
const version = document.querySelector("#version");
const disclaimer = document.querySelector("#disclaimer");
const samples = document.querySelector("#samples");

const STATUS_CLASS = {
  符合: "ok",
  不符合: "no",
  資料不足無法判斷: "mid",
  尚未檢核: "idle",
};

function setBusy(busy) {
  submit.disabled = busy;
  loading.hidden = !busy;
  submit.textContent = busy ? "對照中…" : "對照給付規定";
}

function showError(message) {
  error.hidden = !message;
  error.textContent = message || "";
}

function renderList(target, items, emptyText) {
  target.replaceChildren();
  if (!items.length) {
    const li = document.createElement(emptyText.tag);
    li.className = "empty";
    li.textContent = emptyText.text;
    target.append(li);
    return;
  }
  for (const item of items) emptyText.fill(target, item);
}

async function loadMeta() {
  const response = await fetch("/api/version");
  if (!response.ok) {
    version.textContent = "還沒有給付規定索引。";
    return;
  }
  const data = await response.json();
  const when = data.site_updated_roc ? `頁面更新日期 ${data.site_updated_roc}` : "更新日期未標示";
  version.textContent = `規定版本：健保署藥品給付規定（${when}），索引建置 ${data.indexed_at || ""}，共 ${data.clause_count} 條。模型 ${data.model}。`;
  if (data.disclaimer) disclaimer.textContent = data.disclaimer;
  const sampleResponse = await fetch("/api/samples");
  const sampleData = await sampleResponse.json();
  for (const sample of sampleData.samples) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = sample.label;
    button.addEventListener("click", () => {
      note.value = sample.note.trim();
      note.focus();
    });
    samples.append(button);
  }
}

function renderResult(data) {
  statusEl.textContent = data.status_label;
  statusEl.className = `status ${STATUS_CLASS[data.status_label] || "mid"}`;
  summary.textContent = data.summary || "";
  prior.hidden = !data.prior_review_required;
  const bits = [];
  if (data.rules?.site_updated_roc) bits.push(`列表頁更新 ${data.rules.site_updated_roc}`);
  if (data.rules?.indexed_at) bits.push(`索引 ${data.rules.indexed_at}`);
  const cited = (data.rules?.clauses || [])
    .map((clause) => `${clause.id}${clause.file_updated ? "（" + clause.file_updated + "）" : ""}`)
    .join("、");
  if (cited) bits.push(`檢索條文 ${cited}`);
  else bits.push("沒有檢索到對應條文");
  rulesUsed.textContent = bits.join(" · ");

  renderList(reasons, data.reasons || [], {
    tag: "p",
    text: data.not_in_rules
      ? "給付規定沒有涵蓋這次的藥品或用途，所以沒有可引用的專條。"
      : "這次沒有需要另外引用的不符理由。",
    fill(target, reason) {
      const block = document.createElement("article");
      block.className = "reason";
      const title = document.createElement("p");
      const id = document.createElement("span");
      id.className = "clause";
      id.textContent = reason.clause_id;
      title.append(id, document.createTextNode(reason.explanation || ""));
      const quote = document.createElement("blockquote");
      quote.textContent = reason.excerpt || "";
      block.append(title, quote);
      target.append(block);
    },
  });

  renderList(missing, data.missing_items || [], {
    tag: "li",
    text: "目前沒有列出缺件。若條文要求事前審查，仍請依該條備齊文件再送審。",
    fill(target, item) {
      const li = document.createElement("li");
      li.textContent = item;
      target.append(li);
    },
  });
  document.querySelector(".result-card").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function submitNote() {
  showError("");
  const text = note.value.trim();
  if (!text) {
    showError("請先貼上去識別後的病歷摘記。");
    return;
  }
  setBusy(true);
  try {
    const response = await fetch("/api/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note: text }),
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = data.detail;
      showError(typeof detail === "string" ? detail : "對照失敗，請稍後再試。");
      return;
    }
    renderResult(data);
  } catch (err) {
    showError("網路中斷，沒有完成對照。");
  } finally {
    setBusy(false);
  }
}

submit.addEventListener("click", submitNote);
note.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") submitNote();
});
loadMeta();
