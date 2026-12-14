# 健保藥品給付規定檢核

泌尿科門診用的單頁工具。貼上去識別後的病歷摘記（診斷、檢驗、先前治療、這次的藥名與劑量），系統會對照**衛生福利部中央健康保險署最新公布的藥品給付規定**，回答這次用藥是符合、不符合，還是資料不足無法判斷，並列出條號、原文與事前審查要補的文件。

這是輔助對照，不是正式審查。給付與否以健保署公告與審查結果為準。

## 規定從哪裡來

目錄頁：<https://www.nhi.gov.tw/ch/cp-7593-ad2a9-3397-1.html>

腳本下載該頁的**通則**與**第 1–15 節**（優先 docx，其次 odt、pdf、舊版 doc），依條號（例如 `9.54`、`2.8.2.9`、通則的「一、」「二、」）切成條文索引，存成 `data/index.json`。查詢時只把藥名、成分、類別或適應症對得上的條文交給模型。模型只能根據這些條文回答；索引裡沒有該藥的專條時，會直接說規定未涵蓋，不臆測。

本索引對應健保署列表頁更新日期 **115-12-01**（各節檔案自己的版本註記會顯示在畫面上，例如第九節 115.11.23）。

## 環境變數

| 變數 | 必填 | 說明 |
| --- | --- | --- |
| `OPENAI_API_KEY` | 是 | OpenAI API 金鑰。不要寫進程式、不要提交到 git。 |
| `OPENAI_MODEL` | 否 | 預設 `gpt-6.2-sol`。 |
| `PORT` | 部署時 | Render 會設定。本機預設 8000。 |
| `RULES_REFRESH_HOURS` | 否 | 預設 `0`（不自動更新）。設成 `168` 時，程序會約每週重新下載官方檔並重載索引。程序重啟後，若沒有把新索引提交回去，磁碟上的更新會消失（Render 檔案系統是暫時的）。 |

## 本機執行

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# 第十一節目前以舊版 .doc 發布，讀取它需要 antiword
sudo apt-get install -y antiword
cp .env.example .env
# 編輯 .env，填入 OPENAI_API_KEY

python scripts/ingest_rules.py
set -a && source .env && set +a
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
```

開啟 <http://127.0.0.1:8000>。頁面上有三則合成、已去識別的泌尿科範例。

畫面（桌面與手機，三個區塊都在同一頁）：

![桌面](docs/screenshots/desktop-ready.png)

![已填入他達拉非範例](docs/screenshots/desktop-sample-filled.png)

![手機](docs/screenshots/mobile-ready.png)

更新規定：

```bash
python scripts/ingest_rules.py
```

每週更新的 crontab 範例（在會保存檔案的機器上執行，完成後提交 `data/index.json` 再部署）：

```cron
0 3 * * 1 cd /path/to/this/repo && /path/to/venv/bin/python scripts/ingest_rules.py
```

列表頁若被 Cloudflare 擋下，腳本會改讀同一個官方頁面的文字鏡像，取得 `nhi.gov.tw` 上的檔案網址，**條文檔案仍從健保署下載**。

## 測試

```bash
python -m unittest tests.test_rules -v
```

## 部署到 Render

這個資料夾是獨立的 Python web service（新加坡區、`free` 方案）。建立服務時把 **Root Directory** 設成 `nhi-drug-check`。Blueprint 在本資料夾的 `render.yaml`（`rootDir: nhi-drug-check`），不要併進倉庫根目錄的 Blueprint。

- 建置：`pip install -r requirements.txt`
- 啟動：`uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- 健康檢查：`/health`
- 在 Blueprint 建立時填入 `OPENAI_API_KEY`（`sync: false`，不會寫進檔案）

`free` 方案閒置約 15 分鐘會休眠。若門診要避免冷啟動，把 `render.yaml` 的 `plan` 改成 `0.5c-512mb` 後再同步 Blueprint。

部署用的條文是已提交的 `data/index.json`。要換成新版規定：在本機跑 `python scripts/ingest_rules.py`，提交索引，重新部署。不要把 `OPENAI_API_KEY` 寫進 `render.yaml`。

## 隱私

服務不會把病歷摘記寫進日誌，只記錄條號、結果與字數。畫面上會提醒先刪除姓名、身分證字號與病歷號；偵測到像身分證字號的字串會拒絕送出。
