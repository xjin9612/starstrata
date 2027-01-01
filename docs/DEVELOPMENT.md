# 開發說明

本文件說明開發環境、模組分工、資料格式與每日執行流程。使用方式見 [README](../README.zh-TW.md)，需求規格見 [REQUIREMENTS](REQUIREMENTS.md)。

## 開發環境

需要 [uv](https://docs.astral.sh/uv/)、Python 3.14（版本寫在 `.python-version`），以及 Node.js 26（版本寫在 `.node-version`）。`tests/test_calc.py` 用 `node` 執行前端的計算函式，不需要 npm 套件。

```sh
uv sync
```

`uv sync` 依 `uv.lock` 建立 `.venv`，安裝執行與開發用的相依套件，以及 starstrata 本身。

每個 commit 前四項檢查都要通過，與 CI 相同：

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

改了 `web/` 或 `site.py` 時另外跑瀏覽器測試。開發期間只跑和改動相關的測試函式（`-k` 篩選），push 前再跑一次整套。整套約 1.5 分鐘，佔用大量 CPU 與記憶體。第一次執行前先下載 Chromium：

```sh
uv run playwright install chromium
uv run pytest -m e2e -k <測試名稱的關鍵字>
uv run pytest -m e2e
```

README 的截圖 `docs/screenshots/trending.png` 由 `scripts/screenshot.py` 產生：用 `data/` 建置網站，瀏覽器時鐘固定在收集完成後 2 小時再截圖。需要先下載 Chromium。

```sh
uv run python scripts/screenshot.py
```

預覽 dashboard：先執行 `uv run starstrata site`，再執行下列指令，開啟 `http://127.0.0.1:8000`。`web/` 裡除了 `index.html` 以外的檔案直接讀原始檔，存檔後重新整理就看得到；改了 `web/index.html` 或 Python 端要重跑 `starstrata site`。

```sh
uv run python scripts/serve.py --site _site
```

## 相依套件

- 直接相依寫在 `pyproject.toml`：執行需要的在 `[project] dependencies`，開發用的在 `[dependency-groups] dev`。
- 解析結果與每個檔案的 hash 記在 `uv.lock`，由 uv 產生，不手動編輯。
- 新增套件：`uv add <套件>`，開發用的加上 `--dev`。升級單一套件：`uv lock --upgrade-package <套件>`，再執行 `uv sync`。
- CI 與 daily 用 `uv sync --locked` 安裝：`uv.lock` 與 `pyproject.toml` 不一致時直接失敗，不會改寫 `uv.lock`。安裝時依 `uv.lock` 驗證 hash，竄改過的 wheel 會被拒絕（實測）。
- Dependabot 每月檢查 uv 套件與 GitHub Actions 的更新，見「GitHub Actions」。

## 資料規則

- JSONL 快照是唯一的資料來源。SQLite 必須能從快照完整重建。
- 修改 DB schema 或匯入邏輯時，遞增 `db.SCHEMA_VERSION`，讓既有 DB 自動重建。
- 增量匯入與完整重建的結果必須相同，`tests/test_ingest.py` 有對照測試。
- 快照格式只能新增選用欄位。舊快照必須永遠能匯入。
- 各版快照格式的測試資料在 `tests/fixtures/snapshots/<版本>/`，提交後不再修改；格式改變時新增版本目錄，並加進 `tests/test_snapshot_formats.py`。譯文檔的測試資料在 `tests/fixtures/translations/<版本>/`，規則相同。
- 日期一律依 `config.toml` 的 `schedule.timezone` 判定，不直接用系統時區。

## 測試規則

- 測試不連網路。HTTP 用 `httpx.MockTransport` 模擬。
- 測試的設定用 `tests/fixtures/config.toml`，不依賴 repo 的 `config.toml` 的值：fork 改了設定，測試照樣通過。`tests/test_config.py` 檢查 repo 的設定讀得進來，兩份的鍵相同。
- Trending 解析的測試用存下來的真實 HTML，放在 `tests/fixtures/`。
- 每個門檻判斷都要有邊界值測試。
- 瀏覽器測試放在 `tests/e2e/`，標記為 `e2e`，預設的 `pytest` 不執行。
  - 流程：用 `tests/snapshot_builder.py` 寫 fixture 快照，執行 `starstrata site`，在本機起 HTTP server，再用 Playwright 開啟。
  - 每個測試結束時檢查：沒有 JS 錯誤、沒有失敗的請求、沒有連到本機以外的網址。預期會 404 的測試要自己檢查並清空 `failed_requests`。
  - 用 Playwright 的等待條件，不用固定秒數的等待。
- token 只從環境變數讀取：`GH_PAT`、`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`、`GEMINI_API_KEY`、`ANTHROPIC_API_KEY`。錯誤訊息與 log 不得輸出 token。
- `TELEGRAM_THREAD_ID` 也從環境變數讀取，在 workflow 裡取自 repository variable。它不是祕密，可以寫進 log；存成 secret 時，GitHub 會把 log 裡相同的數字都遮掉。

## 模組

| 模組 | 責任 |
|---|---|
| `config` | 讀取並驗證 `config.toml` |
| `github.http` | 共用 HTTP client、API 額度與重試處理 |
| `github.trending` | 抓取並解析 Trending HTML |
| `github.search` | 呼叫 Search API |
| `github.repos` | 用 GraphQL 批次查詢 repo 快照 |
| `github.star_history` | 呼叫 star history API |
| `collect` | 串起各資料來源，寫入當天快照 |
| `snapshots` | 快照的資料結構、路徑與 JSONL 讀寫 |
| `db` | SQLite schema 與連線 |
| `ingest` | 匯入快照與回補檔、判斷是否重建 |
| `tracking` | 追蹤狀態轉換與每日需要快照的 repo |
| `alerts` | 爆紅判定 |
| `backfill` | 在每日預算內回補歷史 star 曲線 |
| `queries` | dashboard 與通知共用的查詢 |
| `telegram` | 發送 Telegram 訊息 |
| `notify` | 每日摘要、爆紅警示與連霸通知 |
| `reports` | 週報、月報與 AI 解讀 |
| `gemini` | 呼叫 Gemini API 取得 JSON 回應 |
| `translate` | 把 repo 說明翻成 `translation.target` 的語言 |
| `site` | 從 SQLite 產生 dashboard |
| `report_html` | 把報告 Markdown 轉成 dashboard 用的 HTML |
| `notes` | 讀取並驗證作者短評 `notes.toml` |
| `messages` | 報告、通知與提示詞的繁中與英文文字 |
| `starcore` | 讀取 starcore 已發布的文章清單，讓 repo 詳細頁連回評測 |
| `site_dir` | 檢查輸出目錄，建好網站後整個換掉 |
| `site_page` | 產生網站時填入 `index.html` 的語言、說明、分享標籤、家族連結、GitHub 連結與 css、js 的版本參數 |
| `cli` | 命令列入口 |

dashboard 前端放在 `web/`，是純 HTML/JS/CSS，不經過建置。

## 每日執行流程

```mermaid
flowchart TD
  DL[下載 Release 的 SQLite] --> COL[collect：先 ingest，再寫當天 JSONL]
  COL --> ING[ingest：匯入當天快照]
  ING --> TR[translate：翻譯 repo 說明]
  TR --> BF[backfill：回補歷史 star 曲線]
  BF --> ING2[ingest：匯入回補檔]
  ING2 --> RPT{有該產生的報告?}
  RPT -- 是 --> GEN[產生報告]
  RPT -- 否 --> NTF
  GEN --> NTF[Telegram 摘要與警示]
  NTF --> PUSH[commit 並 push data 與 reports]
  PUSH --> UP[上傳 SQLite 到 Release]
  UP --> SITE[產生 dashboard]
  SITE --> PAGES[部署 GitHub Pages]
```

- DB 不存在或與快照不一致時，`ingest` 會從全部快照重建，詳見「SQLite」。
- 快照先 push，再上傳 SQLite。DB 裡的資料一定能在 git 找到對應快照。
- `ingest` 匯入所有「有快照但 DB 沒有」的日期，所以上次上傳失敗的日期會自動補上。
- 通知在 push 之前發送，讓發送紀錄 `notified.json` 跟快照一起 commit。
- 執行日期依 `schedule.timezone` 判定。
- 各步驟的失敗處理見「GitHub Actions」。

## 命令列

| 指令 | 作用 |
|---|---|
| `starstrata collect` | 抓取所有資料來源，寫入當天快照 |
| `starstrata ingest` | 把尚未匯入的快照寫進 SQLite，並更新追蹤狀態 |
| `starstrata rebuild` | 刪除 SQLite，從全部快照重建 |
| `starstrata notify` | 發送當天的 Telegram 摘要、警示與連霸通知 |
| `starstrata backfill` | 在每日預算內回補歷史 star 曲線，再匯入 SQLite |
| `starstrata report due\|weekly\|monthly` | 產生週報或月報 |
| `starstrata site` | 產生 dashboard JSON 到 `_site/` |
| `starstrata translate` | 翻譯還沒有譯文的 repo 說明 |

共用參數：`--config`（預設 `config.toml`）、`--data`（預設 `data`）、`--db`（預設 `starstrata.sqlite`）。

- `collect` 開始前先執行一次 `ingest`，讓追蹤池與 repo 狀態是最新的。匯入失敗時沿用既有 DB；DB 也無法讀取時只收集 Trending 與 Search，結束碼為 `1`。
- `collect` 與 `backfill` 需要環境變數 `GH_PAT`。

| 結束碼 | 意義 |
|---|---|
| `0` | 成功 |
| `1` | `collect` 有資料來源失敗或匯入失敗、`backfill` 遇到 API 額度用盡、`report` 的解讀失敗，或 `notify` 發送失敗；已取得的資料照常寫入 |
| `2` | 參數、設定或資料檔格式有誤，或缺少必要的環境變數 |

`translate` 讀到格式錯誤的 `data/translations.jsonl` 或 `data/translation_failures.json` 時，會回傳 `2`。模型翻譯失敗只記警告，回傳 `0`。

## 快照格式

路徑：`data/YYYY/MM/DD/<source>.jsonl`，每行一個 JSON 物件，鍵依字母排序。

| 檔案 | 每行內容 |
|---|---|
| `trending.jsonl` | `period`、`language`（總榜為 `null`）、`rank`、`full_name`、`stars_in_period` |
| `search.jsonl` | `rank`、`node_id`、`full_name` |
| `repos.jsonl` | `node_id`、`full_name`、`stars`、`forks`、`watchers`、`open_issues`、選用的 `meta`；依 `node_id` 排序 |
| `run.json` | 執行時間、各資料來源的狀態與錯誤、查不到的 Trending repo、停止查詢與暫時查不到的 repo、API 剩餘額度、追蹤池是否由最新的 DB 算出（`tracking_fresh`）、當天合併後的狀態（`merged`）。`ingest` 只讀兩天的 `started_at`，換算日增 star，見「爆紅判定」 |
| `notified.json` | 已發送的每日摘要、警示與連霸通知（`streak`），由 `notify` 寫入 |
| `alerts.jsonl` | 凍結後的當天警示：`node_id`、`daily_stars`、`baseline`；依 `node_id` 排序，沒有警示時是空檔案。見「爆紅判定」 |

`repos.jsonl` 的規則：

- `meta`：`description`、`topics`、`language`、`archived`、`created_at`。首次記錄或內容變動時才寫。
- GitHub 對 repo 的 node 回報 NOT_FOUND 或 FORBIDDEN 時，該行只有 `node_id` 與 `status: "gone"`。FORBIDDEN 記在 `run.json` 的 `unavailable_repos`。
- 暫時查不到的 repo（FORBIDDEN 以外的 node 錯誤、子欄位錯誤、沒有錯誤說明的 null、無法解析）不寫入 `repos.jsonl`，記在 `run.json` 的 `node_errors`，`repos` 來源狀態為 `partial`，下次照常查詢。
- `open_issues` 只計 issue，不含 pull request。

Trending 頁面只有 `full_name`。`collect` 在同一次執行中用 GraphQL 以名稱查出 `node_id`。
`trending.jsonl` 的 `full_name` 改寫成 GraphQL 回傳的正式名稱，與 `repos.jsonl` 完全一致。
`ingest` 用當天的 `repos.jsonl` 把 `full_name` 對應到 `node_id`，當天沒有時改查 DB（不分大小寫）。同名的 repo 有多個時，優先選不是 `gone`、最近有快照的。都查不到的 repo 列在 `run.json`，`ingest` 略過。

資料來源的狀態：

| 狀態 | 意義 | 檔案 |
|---|---|---|
| `ok` | 全部成功 | 寫入 |
| `partial` | 部分頁面或批次失敗，或 Search 結果不完整 | 寫入取得的部分 |
| `failed` | 沒有取得任何資料 | 不寫，當天既有的檔案保持不變 |

Trending 頁面解析結果為 0 筆時，該頁視為失敗。Search 結果為 0 筆是正常結果。
Search 任一頁的 `incomplete_results` 為 `true` 時，結果不完整（[官方說明](https://docs.github.com/en/rest/search/search#timeouts-and-incomplete-results)）：有資料時狀態為 `partial`，0 筆時為 `failed`。
後續分頁讀取失敗時，保留已取得的結果。狀態為 `partial`，錯誤記錄包含頁碼。

改寫當天快照前，先在 `run.json` 寫入 `started_at` 和合併狀態。
同日已有 repo 快照時，先保留原本的 `started_at`。
寫入新星數後，才換成本次收集的開始時間。
中斷或沒取得新星數時，警示仍依原快照時間換算。
Search 首次成功時更新 `merged.search_ok`。
收集結束才寫入 `finished_at`、`sources` 與 `tracking_fresh`。
同日重跑中斷時，備援排程仍可辨識未完成的收集。

同一天重跑時，新結果與當天既有的檔案合併：

- `trending.jsonl`：成功抓取的頁面取代該頁的舊資料，失敗的頁面保留舊資料。
- `repos.jsonl`：以 `node_id` 合併，這次沒查到的 repo 保留舊資料。既有的列帶有 `meta` 時，新列也帶 `meta`。
- `search.jsonl`：成功時整個取代，失敗時保留。結果不完整時，當天已有完整結果就保留，否則整個取代。
- `run.json`：`sources` 只記這次執行。`merged` 記當天所有執行合併後的狀態：
  - `trending_missing`：設定的期間 × 語言中，合併後仍沒有資料的組合，`{period, language}`，總榜的 `language` 為 `null`。
  - `search_ok`：當天至少有一次 Search 狀態為 `ok`。回傳 0 筆也算。
  - `repos_missing`：當天查詢過、合併後仍沒有資料的 `node_id`。
  - 先前的 `run.json` 沒有 `merged` 時，`search_ok` 改看它的 `sources.search.status`，`repos_missing` 視為空。
  - 先前的 `run.json` 不是合法的 JSON 物件時記錄警告，視為沒有先前的執行。

快照格式只能新增選用欄位。既有快照必須永遠能被 `ingest` 匯入。

### 回補資料

- 路徑：`data/backfill/<hex>.jsonl`，`<hex>` 是 `node_id` 的 UTF-8 十六進位編碼。`node_id` 區分大小寫，Windows 與 macOS 的檔案系統預設不區分，直接當檔名會互相覆蓋。
- 每行是一週：`week`（週日的 UTC 日期）與 `days`（週日起 7 天的新增 star 數）。
- 只寫新增 star 數大於 0 的週，由舊到新排列。沒有任何 star 的 repo 寫入空檔案，表示已回補。
- 以週為單位儲存，是為了控制 git 的增長；`ingest` 匯入時展開成每日資料。
- 一個 repo 全部頁面抓完才寫檔，不保存中途進度。
- 待回補清單是「不是 `gone`、尚未匯入回補檔、也沒有回補檔」的 repo，依首次出現日期排序。
- 所需請求數估計為 repo 建立至今的週數加 2，除以 30 再進位。估計值超過剩餘預算時，本次回補結束；超過整個預算時記警告並略過這個 repo，其他 repo 照常回補。
- 實際請求數（含重試）超過剩餘預算時，捨棄該 repo 已抓的部分，本次回補結束。
- 單一 repo 回補失敗時記錄警告並跳過，下次執行再試。有新增 star 的週不是 7 個非負整數，或日期重疊時也算失敗，不寫回補檔。
- 翻頁期間跨入新的一週時，頁面內容往後位移一週，同一週會出現在兩頁；保留先抓到的那筆。
- API 只計入目前仍給 star 的使用者。各週加總等於當下的 star 數。
- `ingest` 依檔案雜湊同步回補資料：新增或改變的檔案重新匯入，刪除的檔案移除。回補資料不影響追蹤狀態，會用在警示的基準，見「爆紅判定」。
- 回補檔格式不符（不是 JSON 物件、缺 `week` 或 `days`、`days` 不是 7 個非負整數、同一週重複、日期與其他週重疊）時同步失敗，結束碼 `2`，訊息指出檔名與行號。

### 說明譯文

- 路徑：`data/translations.jsonl`。每行是 `key`、`lang`、`text`，依 `key` 再依 `lang` 排序。
- `lang` 是譯文的 BCP 47 語言代碼。沒有 `lang` 的列是 `zh-TW` 的譯文；寫入時每列都寫出 `lang`。各處只讀 `lang` 等於 `translation.target` 的列。
- `key` 是說明文字正規化空白後 SHA-256 的前 16 個十六進位字元。說明改變時 `key` 跟著改變，需要重新翻譯；舊譯文保留。
- `text` 是譯文。原文已是目標語言時，譯文與原文相同。
- 某行不是 JSON 物件，或 `key`、`text`、`lang` 不是字串時，`translate`、`site`、`notify` 停止，結束碼 `2`。錯誤訊息含檔名與行號。`key`、`text` 必填。
- `data/translation_failures.json` 是 UTF-8 編碼的 JSON 物件。每個 `key` 的值是累計失敗次數，須為非負整數。格式錯誤時保留原檔，停止翻譯。寫入時依鍵排序。沒有失敗紀錄時刪除這個檔。
- 譯文由模型產生，每次結果不同，所以存檔並 commit，不在重建 DB 時重新產生。SQLite 不存譯文，`notify` 與 `site` 直接讀這個檔。
- 換了 `translation.target` 時，新語言從頭翻譯，其他語言的列保留；翻完前沒有譯文的說明顯示原文。

`translate` 的流程：

- 待翻譯清單只收錄缺少目標語言譯文的說明。同一段說明只翻一次。
- 依最新資料日的榜單排序。總榜今日 Trending 優先，其次是其他 Trending 榜，最後是未上 Trending 的 repo。
- 各組優先翻譯當天首次出現的 repo。再依快照日期由新到舊、star 數由多到少排序。沒有快照的排在同條件的最後。
- 每次最多翻 `translation.max_per_run` 則，每批 `translation.batch_size` 則，兩批之間等 `translation.request_interval_seconds` 秒。模型的供應商與名稱沿用 `[reports]`。
- 預設每批 1 則。實測 Gemini 免費方案一次送 5 則以上時回應 503，送 1 則成功。
- 每批結束就寫檔。一批失敗時記下失敗次數並繼續下一批；連續 3 批失敗時停止，通常代表服務暫時無法使用。
- 失敗累計 3 次以上的說明排到待翻譯清單最後，不擋住其他說明。翻譯成功後移除失敗紀錄。
- 每處理 10 則記錄一次進度。
- 每次請求等待回應 30 秒，一批每多一則多等 5 秒；報告解讀的提示含 README，等待 120 秒。兩個供應商相同。
- 模型漏回或格式不符的項目不採用，計為失敗，下次再翻。譯文超過 600 字元視為異常，不採用。
- 說明是 repo 作者寫的內容，提示中標明為資料，不照其中的要求做。
- 提示詞帶入 `translation.target`。`zh-TW` 另外要求把簡體中文改寫成繁體中文與台灣用語。
- `translation.target` 為空字串、沒有對應的 API key，或 `max_per_run` 為 `0` 時略過。
- 失敗次數不分語言記錄。換語言後，舊語言的失敗紀錄只讓那些說明排到後面。

## SQLite

- Release tag：`db`，asset 名稱：`starstrata.sqlite.gz`。
- 下載與上傳用 workflow 內的 `gh release` 指令。
- DB 內容全部可由快照重建，不存任何快照以外的資料。

| 資料表 | 主鍵 | 內容 |
|---|---|---|
| `repos` | `node_id` | 最新 `full_name`、`meta`、追蹤狀態、首次出現日期 |
| `repo_daily` | `node_id`, `date` | 快照的數值欄位 |
| `trending_entries` | `date`, `period`, `language`, `rank` | Trending 上榜紀錄 |
| `search_hits` | `date`, `rank` | Search 結果 |
| `star_backfill` | `node_id`, `date` | 回補的每日新增 star 數 |
| `backfilled` | `node_id` | 已匯入的回補檔與其雜湊 |
| `alerts` | `node_id`, `date` | 爆紅警示與當時的基準值 |
| `ingested_dates` | `date` | 已匯入的快照日期與快照檔雜湊 |
| `meta` | `key` | `schema_version` 與推導設定的雜湊 |

`ingest` 遇到以下情況時捨棄 DB，從全部快照重建：

- DB 不存在或無法讀取
- DB 的 `schema_version` 與程式的 `SCHEMA_VERSION` 不符
- `[tracking]` 或 `[alerts]` 設定改變
- 已匯入日期的快照檔內容改變或被刪除
- 出現比已匯入日期更早的新快照日期

重建先寫到 `<db>.rebuild`，完成後才取代原檔。
修改 schema 或匯入邏輯時，必須遞增 `db.SCHEMA_VERSION`。

## 追蹤狀態

`ingest` 依日期順序處理快照。同一天內依序套用 `gone`、出現、降頻與恢復。同一天被標為 `gone` 的 repo，即使出現在 Trending 或 Search 也維持 `gone`：Search 與 GraphQL 的結果不一致時，以 GraphQL 為準。

| 轉換 | 條件 |
|---|---|
| 新增為 `active` | 當天出現在 Trending 或 Search |
| `dormant` → `active` | 當天出現在 Trending 或 Search |
| `dormant` → `active` | 與前一次快照相比，star 增加 ≥ `reactivate_weekly_stars` |
| `active` → `dormant` | 最近 `dormant_after_days` 筆快照都與前一天相鄰，且日增 star 都低於 `dormant_daily_stars_below` |
| 任何狀態 → `gone` | 快照的 `status` 為 `gone` |
| `gone` → `active` | 之後的日期再次出現在 Trending 或 Search |

`collect` 依狀態決定當天要查哪些 repo：

- `active`：每天查。
- `dormant`：距離上次快照達 `dormant_snapshot_interval_days` 天才查。
- `gone`：不查。

狀態完全由快照與設定推導。調整門檻後執行 `rebuild`，狀態會依新門檻重算。
已經沒有每日快照的歷史期間，重算後也不會補出資料。

## 爆紅判定

- 日增 star：當天快照與前一天快照的 star 差。前一天沒有快照時不判定。
- 兩次收集相隔超過 24 小時時，日增 star 按比例換算成 24 小時，四捨五入成整數；`alerts` 與 `alerts.jsonl` 記的是換算後的值。
  - 相隔時間取自兩天 `run.json` 的 `started_at`。任一天沒有 `run.json` 時不換算。
  - 排程常延遲幾小時，相隔可能是 13 到 39 小時。不換算時，延遲的日子每個 repo 都多算，容易誤報。
  - 相隔不足 24 小時時不放大。短時間的增量隨時段的流量起伏，放大會造成假警示。
  - 基準橫跨多天，相隔差幾小時影響不大，不換算。
- 基準：前 `baseline_days` 天的平均日增 star，依序取第一個可用的算法：
  1. 期間開頭有快照：期間頭尾快照的 star 差除以天數。期間內缺快照的日子等於平分前後快照的差。
  2. 期間開頭沒有快照、但往前 `baseline_days` 天內有：從最近的那筆快照算到期間結尾，除以實際天數。
  3. 首筆快照在期間內、且已回補：首筆快照以後用快照的差，不足的天數用回補資料補上。
  4. 以上都不成立時沒有基準，只檢查 `min_daily_stars`。
- 回補資料只用首筆快照前 2 天（含）以前的日子（`BACKFILL_LAG`）。回補以 UTC 日計算，首筆快照前 1 天在任何時區都可能還沒結束。回補檔沒有列出的日子是 0。
- 門檻判斷都含等號：日增 star ≥ `min_daily_stars`，且 ≥ `multiplier` × 基準。
- 同一 repo 的兩次警示至少相隔 `cooldown_days` 天；`0` 表示不設冷卻。
- 警示在匯入回補檔之後判定並寫入 `alerts`。
- 判定後的警示會凍結成當天快照目錄的 `alerts.jsonl`。之後匯入與重建都讀這個檔，不再重新判定。已發出的通知、dashboard 與報告因此一致，改 `[alerts]` 設定也只影響還沒凍結的日子。
- 凍結的時機：
  - `notify` 在收集結束後檢查當天的 `run.json`。只有 `tracking_fresh` 為 `true` 且 `merged.repos_missing` 為空時，才在發送前凍結。重跑補齊資料後重新判定，新的警示照常發送。
  - 有更新的日期匯入後，凍結之前的日子。
  - 最新資料日在凍結前，每次同步都重新判定，讓當天稍後完成的回補也用在基準。
- DB 的 `meta.alerts_through` 記錄警示處理到哪一天。同步中斷時，下次從這一天重新處理。
- `alerts.jsonl` 計入當天快照的雜湊，修改它會觸發重建。
- `alerts.jsonl` 格式不符（不是 JSON 物件、缺欄位、型別不對、`node_id` 重複）時同步失敗，結束碼 `2`，訊息指出檔名與行號。不在 repos 表的 repo 記警告後略過。

## 連霸判定

- 第一名是總榜今日 Trending 今日新增 star 最多的 repo，與每日摘要的 🥇 相同，不是 GitHub 頁面上的第 1 名。
- 同一個 repo 連續幾個資料日都是第一就是連霸。依 `node_id` 比對，任一天查不到 `node_id` 時改用不分大小寫的 `full_name`。
- 沒有收集到總榜的日子不計入天數，也不中斷連霸；當天不發連霸通知。
- 達到 `notify.streak_min_days` 天起，每天發一則通知。
- `queries.streaks` 每次從 `trending_entries` 算出，不另存資料表。

## API 使用

| 用途 | 端點 | token |
|---|---|---|
| Trending | `https://github.com/trending` HTML | 不需要 |
| Search | REST `GET /search/repositories` | `GH_PAT` |
| repo 快照 | GraphQL，一次 100 個 node | `GH_PAT` |
| 回補 | REST `GET /repos/{owner}/{repo}/stargazers/history`，每頁最多 30 週 | `GH_PAT` |

- REST 請求固定帶 `X-GitHub-Api-Version: 2026-03-10`。
- API 請求固定帶 `X-Github-Next-Global-ID: 1`。沒有這個 header 時，舊 repo 會回傳舊格式的 node ID。GraphQL 的行為見[官方說明](https://docs.github.com/en/graphql/guides/migrating-graphql-global-node-ids)；Search API 的 `node_id` 同樣受這個 header 影響，官方文件沒有寫，是實測結果。
- 連續抓 Trending 頁面之間間隔 1 秒。
- token 只送到 `api.github.com`，抓 Trending 頁面不帶 token。
- 收到額度用盡的回應時，停止該資料來源，已取得的資料照常寫入。
- 5xx 與連線錯誤重試 3 次，間隔指數增加。
- Trending 連續 3 頁失敗時停止抓取，解析為 0 筆的頁面也算失敗。GraphQL 每一批獨立處理：一批失敗時記錄錯誤，繼續查下一批；連續 3 批失敗時停止查詢。只影響單一 repo 的錯誤不影響同批其他 repo。
- Trending 與 Search 抓完就先寫檔，查完 repo 後再以正式名稱改寫 `trending.jsonl`；查 repo 時被中斷，當天的 Trending 與 Search 仍會保留。
- 任何例外都只讓所屬的 Trending 頁面或資料來源失敗，其他來源照常寫入。
- Search API 只提供前 1000 筆，翻頁不超過第 1000 筆。
- 測試不連網路，HTTP 一律用 `httpx.MockTransport` 模擬。

## Dashboard

`starstrata site` 在輸出目錄旁的暫存目錄建好網站，再整個換掉輸出目錄：複製 `web/`，填入 `index.html`，從 SQLite 產生 JSON，複製 `assets/icon.svg` 與 `assets/social-preview.png`，最後放一個空的標記檔 `.starstrata-site`。

- 建置失敗時，輸出目錄維持原樣，暫存目錄刪除。
- 舊網站先改名成備份目錄，新網站換上後才刪除；刪不掉時留下 `.<輸出目錄名稱>-*-old`。

輸出目錄由 `--out` 指定，預設 `_site`。比對前先解析成絕對路徑並展開符號連結。下列情況結束碼 `2`，不刪除也不產生任何檔案：

- 輸出目錄等於或包含工作目錄。
- 輸出目錄等於或包含 `--data`、`--web`、`--reports`、`--notes`、`--db`、`--icon`、`--social-preview`、`--starcore-articles`、`--starcore-tags` 任一路徑。
- 輸出目錄位於上述任一路徑底下，例如 `--out data/x`。
- 輸出目錄有檔案，但沒有 `.starstrata-site`。
- 輸出位置是檔案或 symlink。

`index.html` 用 HTML 註解標出填入位置，未經處理時仍是合法的頁面：

- `<html lang>`：`i18n.locale` 為 `zh-TW` 時填 `zh-Hant`，`en` 時填 `en`。
- `<!-- site:meta -->`：依 `i18n.locale` 的說明、Open Graph 與 Twitter card 標籤。`og:url`、`og:image` 用 `notify.site_url` 組成絕對網址；`site_url` 是空字串時不輸出這兩個。
- `<!-- site:repo-link -->` 到 `<!-- /site:repo-link -->`：頁尾的 GitHub 連結，`__REPO_URL__`、`__REPO_NAME__` 換成實際值。repo 依序取 `GITHUB_REPOSITORY` 環境變數與 git 的 `origin` remote；都取不到時移除整段。
- `<!-- site:starcore-link -->` 到 `<!-- /site:starcore-link -->`、`<!-- site:starfault-link -->` 到 `<!-- /site:starfault-link -->`：頁尾家族導覽裡的 starcore、starfault 連結，`__STARCORE_URL__`、`__STARFAULT_URL__` 換成 `starcore.url`、`starfault.url`；空字串時移除整段。
- `index.html` 引用的本地 `.css`、`.js`（含 `shared/` 子目錄）網址加上 `?v=` 與檔案內容 SHA-256 的前 10 碼。檔案一改網址就變，瀏覽器不會沿用 GitHub Pages 快取的舊檔。

JSON 檔：

| 檔案 | 內容 |
|---|---|
| `data/meta.json` | 見下方「meta」 |
| `data/trending.json` | 最新資料日期的 Trending，依期間與語言分頁：`{period: {all \| <語言>: [Item]}}` |
| `data/new.json` | 今日新上榜，依今日 Trending 新增 star 排序；只出現在 Search 的 repo 沒有今日新增，排在後面。`Item` 另有 `from_search`，表示不在今日的 daily Trending、只由今日的 Search 找到。首日為空 |
| `data/daily.json` | 與前一天快照相比的日增前 50 名 |
| `data/tracked.json` | 所有 `active` 的 repo，筆數等於 `meta.tracked_count`。依今日新增 star 排序，沒有今日新增的排最後。`period_stars` 是最新資料日的日增 star；`Item` 另有 `first_seen`（首次出現日期） |
| `data/alerts.json` | 最近 30 天的警示：`{ items: [{ date, full_name, added, baseline }], other_rule }`。`other_rule` 是 `true` 時，清單裡有不符合目前 `[alerts]` 門檻的警示：判定之後改過設定，凍結的警示不重新判定。頁面在規則後面說明。`baseline` 是近 `alerts.baseline_days` 日平均，資料不足時為 `null`。前端以原值計算倍數。平均值顯示到小數一位，整數省略小數點 |
| `data/streaks.json` | 所有達到 `notify.streak_min_days` 天的連霸，新的在前：`{ items: [{ full_name, start, end, days, peak, ongoing }] }`。`peak` 是期間內最高的今日新增 star，沒有資料時為 `null`；`ongoing` 表示到最近一個有總榜資料的日子仍是第一。定義見「連霸判定」 |
| `data/search-index.json` | 有詳細檔的 repo 的 `[full_name, language, stars]`，依 star 數排序，供搜尋使用 |
| `data/search-full.json` | 有詳細檔的 repo 的 `[full_name, 說明原文, 譯文, topics]`，順序與 `search-index.json` 相同。沒有譯文或原文已是目標語言時譯文為 `null` |
| `data/reports/index.json` | 所有報告，新的在前：`{ items: [{ kind, period, start, end, title, lang, url, top }] }`。`top` 是「Star 成長最多」表格的前 3 個 repo；`lang` 是報告內文的 HTML 語言代碼，認不出時為 `null`；`url` 是 GitHub 上的原始檔，取不到 repo 時為 `null` |
| `data/reports/<kind>/<period>.json` | 單份報告：`{ kind, period, start, end, title, lang, url, html }` |
| `data/repos/<owner>/<name>.json` | 單一 repo 的 meta、譯文、目前 star 數、star 累計點、每日新增 star、Trending 上榜紀錄、作者短評（`note`：`{ text, article_url, updated }`，沒有時為 `null`）、starcore 評測（`starcore`：`{ url, rating }`，沒有時為 `null`） |

`meta` 的欄位：

| 欄位 | 內容 |
|---|---|
| `data_date` | 最新資料日期 |
| `tracked_count` | `active` 的 repo 數 |
| `is_first_day` | 是否首日 |
| `new_count`、`hot_count` | 今日新上榜數與爆紅數；首日為 `null` |
| `timezone` | `schedule.timezone`，前端用它換算時間 |
| `locale` | `i18n.locale`，介面文字的語言 |
| `translation_lang` | `translation.target`；沒有設定翻譯時為 `null` |
| `topics` | `topics.featured`，篩選列依序列出的主題；空陣列時不顯示主題篩選 |
| `alert_rule` | `{ baseline_days, multiplier, min_daily_stars, cooldown_days }`，取自 `[alerts]` |
| `streak_min_days` | 取自 `[notify]` |
| `trending_prev_date` | 最新資料日期之前，最近一個有 Trending 資料的日期；沒有時為 `null` |
| `collected_at` | 最新資料日期 `run.json` 的 `finished_at`，代表資料收集完成的時間；找不到 `run.json` 時為 `null` |
| `run` | 最新資料日期 `run.json` 的 `merged`：`{ trending_missing, search_ok, repos_missing }`，`repos_missing` 是個數。收集中斷或追蹤池未更新時加上 `incomplete: true`。舊資料同時缺少執行紀錄與 repo 快照時也標為未完成。沒有合併狀態或未完成標記可顯示時為 `null` |
| `reports_new` | 期間結束日距最新資料日期 7 天內的報告份數 |
| `top_gainer` | 今日日增最多的 repo：`{ full_name, delta }`；首日或無日增資料時為 `null` |
| `generated_at` | 建置網站的時間。收集失敗時匯入與建置仍會成功，所以不用它判斷資料新鮮度 |

`Item` 的欄位：`rank`、`full_name`、`language`、`period_stars`（期間新增，沒有資料時為 `null`）、`stargazers`、`description`、`description_tr`、`tr_native`、`created_at`、`is_new`、`is_hot`、`spark`、`has_note`、`topics`（只含 `topics.featured` 裡的 topic）。

- `spark` 是最近 7 個資料日（含最新一天）的日增 star，由舊到新。某天沒有快照、或前一天沒有快照可比時為 `null`；不在 `repos` 表的 repo 整個欄位為 `null`。
- `trending.json` 的 `Item` 另有 `prev_rank`：`trending_prev_date` 當天同期間、同語言的名次，那天沒上榜為 `null`。依 `node_id` 比對，查不到 `node_id` 的列改用不分大小寫的 `full_name`。`trending_prev_date` 為 `null`，或那天沒有這個榜的資料時，不輸出這個欄位，頁面不顯示名次變化。
- `description_tr` 是 `translation.target` 的譯文，沒有設定翻譯或還沒翻到時為 `null`。`tr_native` 為 `true` 表示原文就是目標語言，前端不標示「AI 翻譯」。
- 前端只在 `translation_lang` 不是 `null`、`tr_native` 為 `false` 且有譯文時顯示譯文，譯文加上 `lang` 屬性；其他情況顯示原文。原文不標語言。
  - 卡片的「AI 翻譯・原文」按鈕打開原文浮層，按鈕的 `title` 寫出「由 AI 翻譯成」目標語言。浮層只能點按鈕開關，點浮層內文不關閉，點其他地方或按 Esc 關閉。展開的浮層蓋過相鄰卡片，不蓋過吸頂列。
  - repo 詳細頁顯示譯文，原文放在下方預設收合的「AI 翻譯・顯示原文」裡（內嵌底），摘要的 `title` 寫出「由 AI 翻譯成」目標語言。
- `is_new` 表示 `first_seen` 為最新資料日期，首日一律為 `false`；`is_hot` 表示最新資料日期有警示。
- Trending 頁面查不到的 repo 仍列出，`language` 與 `stargazers` 為 `null`。
- repo 詳細檔以 `full_name` 為路徑，對應 dashboard 網址 `#/repo/<owner>/<name>`。名稱只接受英數、`_`、`.`、`-`，其他名稱不產生詳細檔。
- repo 名稱可以用 `.` 開頭。`actions/upload-pages-artifact` 預設排除 `.` 開頭的檔案（見它的 [action.yml](https://github.com/actions/upload-pages-artifact/blob/main/action.yml)），所以 `daily.yml` 設定 `include-hidden-files: true`。
- 同一路徑（不分大小寫）有多個 repo 時，例如改名後別人建立同名 repo，只產生不是 `gone`、最近有快照的那一個。`search-index.json` 與 `search-full.json` 也只列出這一個。
- 產生 repo 檔時依 `node_id` 排序逐一讀取歷史資料，記憶體用量不隨歷史長度增長。
- star 累計點：第一筆快照之前用回補資料累加，之後用快照。每個點標記來源，`b` 為回補、`s` 為快照。
- 每日新增 star：回補期間用回補資料；快照期間只在前一天也有快照時計算。

### 前端

`web/` 是純 HTML/JS/CSS，不經過建置，也不載入外部字型或 CDN。視覺來自 Claude Design 的設計系統「地層儀表」，`web/` 是唯一的實作；下一輪設計從目前的 `web/` 匯入 Claude Design 開始，設計稿改完逐檔比對後移植，不整檔覆蓋。

| 檔案 | 內容 |
|---|---|
| `index.html` | 頁面骨架；`site_page` 填入的位置見上方 |
| `shared/base.css` | 三站共用的設計 token 基底、頁首、搜尋、導覽、數字組卡、卡片、頁尾與響應式規則 |
| `shared/shell.js` | 三站共用的外殼工具（`StrataUI`：快取、主題、搜尋、高亮、捲動、剪貼簿與語言色票） |
| `style.css` | 本站主色覆寫與專屬樣式 |
| `i18n.js` | 介面文字，`{ "zh-TW": {...}, en: {...} }` |
| `calc.js` | 不碰 DOM 的計算：每日序列、近 N 日合計、爆紅倍數 |
| `app.js` | 路由、頁面、圖表與搜尋 |

`shared/` 是三站共用的外殼，三站的內容相同，不在本站修改。

路由：

| 網址 | 頁面 |
|---|---|
| `#/trending?lang=<key>&period=<period>&sort=stars&topic=<topic>` | Trending，篩選與排序寫在網址，預設值不寫 |
| `#/new?lang=<key>&topic=<topic>`、`#/daily?lang=<key>&topic=<topic>`、`#/alerts`、`#/streaks` | 新上榜、日增排行、爆紅警示、連霸紀錄。Trending 總覽的數字組卡連到 `#/alerts`、`#/new`、`#/daily`、`#/tracked` |
| `#/tracked?lang=<key>&sort=total\|recent&topic=<topic>` | 追蹤中的 repo，排序預設依今日新增，預設值不寫 |
| `#/reports?kind=weekly\|monthly` | 報告列表 |
| `#/reports/<kind>/<period>` | 報告閱讀 |
| `#/repo/<owner>/<name>` | repo 詳細頁 |

規則：

- 數字列（僅顯示於 Trending 總覽）與 repo 詳細頁的 4 格數字是數字組卡：一張卡用 1 px 的分隔線分格，整格可點擊，720 px 以下排成 2 × 2。
- 分頁放在一張卡裡，目前頁用 `accent-soft` 底。720 px 以下排成 2 欄且不吸頂，不橫向捲動：先顯示前 3 個分頁與「更多」按鈕，按下後展開其餘 4 個，換頁後收合。目前頁在收合的分頁裡時，按鈕改顯示那一頁的名稱並標成選中。徽章放不下時換到標籤下一行。
- 列表頁的篩選列：桌面上語言與期間、排序同一列，主題列用完整寬度。720 px 以下只顯示「篩選」按鈕與期間；語言、主題、排序與清除按鈕按下「篩選」後展開，按鈕上標出作用中的條件數。
- 分頁列依序是 Trending、爆紅警示、連霸紀錄、新上榜、日增排行、追蹤中、報告：先放今天的變化，再放全部 repo，最後是報告。數字列依序是今日爆紅、今日新上榜、今日最高日增、追蹤中 repo，順序與分頁一致，連霸紀錄沒有對應的格子；四格皆連到對應的分頁，首日只有「追蹤中 repo」是連結。「今日最高日增」寫出 `meta.top_gainer` 的日增與 repo 名稱。
- 介面文字只寫在 `i18n.js`，程式用 `t(key, vars)` 取用。兩種語言的 key 與變數必須相同，新增文字時兩種語言一起補。英文數量為 1 時用單數，另設 `One` 結尾的 key（例如 `card.sparkOne`），繁中也要有同名的 key。`tests/test_i18n.py` 檢查 key 一致、`app.js` 用到的 key 都存在；以「字面前綴 + 變數」組成的 key，要在測試的 `_dynamic_keys` 列出變數的所有值。e2e 測試檢查英文介面沒有中文。
- 介面語言取自 `site_page` 寫入的 `<html lang>`。千分位一律用 `en-US`；圖表刻度縮寫用 k、M；日期寫 `YYYY-MM-DD`，時間依 `meta.timezone` 換算。
- 插入 HTML 的資料一律先經過 `esc()` 跳脫，作者短評也一樣。報告的 `html` 已由 `report_html` 跳脫，直接插入。
- 語言與期間的選項取自 `trending.json` 的 key。
- 主題篩選：Trending、新上榜、日增排行、追蹤中列出 `meta.topics` 的主題，可和語言一起篩選。只比對 repo 自己設定的 GitHub topics，沒設定的 repo 篩不到。網址的 topic 不在名單裡時改回全部主題。換主題時新上榜與追蹤中回到第一批。repo 詳細頁上屬於名單的 topic 連到追蹤中的同一主題。
- 篩選選了語言或主題時，篩選列右側出現「清除全部條件」按鈕，回到全部語言與全部主題。篩選後沒有項目時，空狀態寫出該頁沒有符合的 repo，附回到全部語言或全部主題的按鈕。
- 列表頁、爆紅警示頁、連霸紀錄頁、報告列表的開頭是頁首卡：標題、一句說明、規則（內嵌底）、篩選列、筆數。篩選列與筆數是頁首卡的下半，在獨立的 `#filters` 區塊，桌面寬度時吸頂。
- 筆數那一行只寫筆數與排序方式；語言、期間、主題看篩選列上被選取的按鈕。
- 每日序列由 `calc.js` 的 `buildSeries()` 組成，`n` 為 `null` 表示新增未知：
  - 回補期間沒有資料的日子，以及回補結束到第一筆快照之間：新增為 0，累計沿用前一點，來源 `b`。
  - 第一筆快照沒有前一天可比，新增未知，前面有回補資料時也一樣：回補是 UTC 的日資料，快照是收集當下的 star 數，兩者相減不是當天的新增。
  - 第一筆快照之後的快照缺日（例如 `dormant` 每 7 天才有一次快照）：線性補齊累計，新增取累計差，來源 `i`（推算）。star 減少時新增為負。
  - 缺日後第一筆快照的累計值為實測。當日新增量取決於前一天的推算值，標為推算。
- 「近 7 日新增」「近 30 日新增」算最新資料日期往前 7、30 天內已知的日子；序列較早結束的 repo（例如 `gone`）在這段期間沒有資料。全部未知時寫「尚無資料」；含回補或推算的日子時註明。
- 名次變化、提示條等組合文字的格式也寫在語言檔，例如榜名「本週・Rust」用 `board`。
- 長條圖點數太多時合成 7 日或 30 日一組，只在回補與快照時期的分界斷開；組內有推算的日子時整組標為推算。全部未知的組視為沒有資料。新增為負時長條從 0 軸往下畫。
- 爆紅警示頁的規則說明與欄名取自 `meta.alert_rule`。倍數是當日新增除以基準，基準 ≤ 0 或為 `null` 時顯示 `—`。
- 爆紅警示的倍數長條用對數刻度，最大倍數是 120 px，最短 4 px。
- 720 px 以下，表格每列改成一張卡：日期與 repo 各佔一整行，數字排成 3 欄；同一天的後續列不重複日期。
- 圖表提示：滑鼠移出圖表時收起；觸控點按後保留，圖表失去焦點時收起。鍵盤用方向鍵、Home、End 移動，Esc 收起。
- 圖表 x 軸：期間 14 天以內每天一個刻度，100 天以內每 7 天，更長時每月或每年；繪圖區窄於 420 px 時只留頭、中、尾三個刻度。
- 爆紅警示依日期由新到舊排列，同一天只在第一列寫日期（其他列的日期只給螢幕閱讀器），同一天的列之間不畫分隔線。最新資料日的日期旁標「今日」。
- 連霸紀錄頁列出 `data/streaks.json` 的所有連霸，仍在進行的標「進行中」。
- 名次旁顯示和 `trending_prev_date` 相比的變化；依新增 star 排序時不顯示。
- 名次是 GitHub Trending 頁面上的原始順序，GitHub 沒有公開排序方式。列表上方註明目前依名次還是依新增 star 排序。
- 提示條：`collected_at` 距今超過 36 小時（`STALE_HOURS`），或 `meta.run` 有缺漏時顯示，每個原因一行。GitHub 排程常延後數小時，實測最多約 9.5 小時；24 小時加上延後約 34 小時，所以門檻設 36 小時，提示條只表示流程停擺。
- 目前的榜在 `run.trending_missing` 裡時，空狀態寫「沒有收集到資料」，與「沒有上榜的 repo」分開。
- repo 詳細頁的「Trending 上榜天數」是 `trending` 紀錄裡不重複的日期數。
- repo 詳細頁由上而下：返回連結、標頭卡（名稱、狀態與 GitHub 按鈕、說明、作者短評與 starcore 評測放在內嵌底，卡片底部是語言、日期與 topics）、4 格數字、star 走勢區塊卡（卡頭有說明與期間切換，累計與每日新增並排，720 px 以下上下排列）、Trending 上榜紀錄區塊卡。上榜紀錄先顯示 10 列，其餘按「顯示全部」展開，焦點移到第一列新顯示的紀錄。
- 返回放在背景上，和精簡列裡的返回一樣是 `.btn` 外框按鈕。
- repo 詳細頁的 topics：屬於 `meta.topics` 的畫成外框膠囊、連到追蹤中，hover 時邊框主色、底色 `accent-soft`；其他是不能點的淡底膠囊。
- 新上榜頁的 `from_search` 為 `true` 時，卡片寫「來自 Search，沒有今日 Trending 數字」；其他沒有今日新增數的 repo 顯示 `—`。
- 報告的「新」標記與 `meta.reports_new` 用同一個條件：期間結束日距最新資料日期 7 天內。報告內文標上報告本身的語言，因為報告可能是以先前的 `i18n.locale` 產生的。
- 「上次造訪後新出現」記在 `localStorage['starstrata-seen']`，最多 5,000 筆，超過時刪最舊的；第一次造訪不標記，存的值不是 JSON 物件時當成第一次造訪；`localStorage` 無法使用時停用。圓點依開頁時的紀錄判定。寫入前重讀其他分頁的紀錄，每個 repo 保留較新的日期。清單裡有上次造訪後新出現的 repo 時，筆數那一行附圖例。
- 主題預設跟隨系統，可用頁首按鈕固定為淺色或深色，選擇存在 `localStorage`。
- 桌面寬度（721px 以上）時，列表頁的篩選列接在分頁列下方固定。repo 詳細頁與報告閱讀頁的分頁列不吸頂、跟著捲走；名稱或報告標題捲出畫面之後，視窗頂端只出現一行精簡列（返回按鈕＋名稱或報告標題，太長時截斷）。精簡列用 `position: fixed`，不佔版面，出現與消失時捲動位置不會跳動；`scroll-padding-top` 讓出它的高度。頁頂的名稱完整顯示、可以換行。手機不顯示精簡列。
- 新上榜與追蹤中的清單先顯示 24 筆，其餘每批 24 筆接在清單後面，不重繪已顯示的卡片：
  - 清單下方有「顯示更多」按鈕。按下後載入一批，焦點移到第一張新卡片。
  - 清單下方的區塊進到畫面下方 400 px 內時自動載入，自動載入到 96 筆為止，之後只用按鈕，頁尾才捲得到。焦點在按鈕上時不自動載入，由使用者按。螢幕閱讀器的瀏覽模式不一定會捲動頁面，所以按鈕一直保留。
  - 清單下方寫出已顯示的筆數，載入後由 `aria-live` 念出。
  - 換篩選或排序時回到 24 筆。瀏覽器沒有 `IntersectionObserver` 時只用按鈕。
- 返回上一頁或重新整理時還原下列狀態：
  - 篩選與排序寫在網址。
  - 捲動位置、已載入筆數、圖表期間、報告表格展開狀態與先前按下的連結存在 `sessionStorage`。按下連結後已捲到別處，且連結不在畫面內時，不還原焦點。
- `data/*.json` 的網址沒有版本參數，讀取時帶 `cache: 'no-cache'`，記憶體快取有效期為 15 分鐘。快取失效後再向伺服器確認。
- 分頁跨過 UTC 日期後回到前景時，清除資料快取。目前清單後續載入的卡片沿用原來的翻譯語言。
- 搜尋：
  - 搜尋框在頁首，按 `/` 移入焦點。有輸入時顯示清除按鈕，按下後清空並留在搜尋框。頁面載入期間使用者已移到搜尋框時，載入完成後焦點留在搜尋框，返回與重新整理也不還原捲動位置。
  - 輸入以空白分成多個詞，每個詞都要符合（交集）。`#` 開頭的詞去掉 `#`。
  - 搜尋索引快取 15 分鐘。跨日清除快取或偵測到建置時間、資料日期改變時，兩份索引一起失效。搜尋選單仍開啟且輸入框有焦點時，自動重查目前的關鍵字。忽略舊請求的回應。
  - 名稱比對用 `search-index.json`。有 2 個字元以上或含中文字的詞時，才載入 `search-full.json` 比對說明（原文與譯文）與 topics，單一中文字也會比對全文。
  - 每個詞取最高的一級：名稱開頭、全名包含、topic 完全相同、說明包含。整筆依各詞中最低的一級排序，同級依總 star。
  - 下拉選單最多列 8 筆。命中的字用 `<mark>` 標出，跨過 `owner/name` 斜線的詞也標出整段。說明命中時附命中的片段。
  - 選單展開時可用方向鍵移動，按 Enter 開啟。已移到其他結果時，延遲載入的全文索引等下次輸入再套用。按住 Ctrl、Cmd、Shift 或用中鍵點擊結果時交給瀏覽器處理，可以開新分頁。
  - `search-index.json` 讀取失敗時顯示重試按鈕；焦點離開後再回到搜尋框時自動重新讀取。`search-full.json` 讀取失敗時只用名稱搜尋，下次輸入再試。

視覺：

- 風格名稱是「地層儀表」：深藍夜空的頁首，下方接四條青綠地層線，內容用卡片分塊，靠顏色標出重點。
- 寬度支援 320 到 2560 px。720 px 以下是手機版面，頁首的更新時間在資料日期下方另起一行。721 到 1100 px 的桌面版縮小搜尋框，頁首不顯示「資料日期」標籤。e2e 測試檢查各頁沒有橫向捲軸。
- 720 px 以下，數字組卡與頁首卡的留白較小，說明用 14 px，第一張卡片才會早一點出現。
- 觸控裝置上，按鈕、分頁與表格裡的 repo 連結可按的範圍至少 44 px，外觀不變；分段按鈕維持原高度。
- 窄螢幕上標籤可能很長的按鈕（返回、GitHub 原始檔、篩選列的切換）放不下時換行。
- 內容最寬 1680 px（`--content-max`），寬螢幕時置中、左右留白；頁首與頁尾的底色仍然滿版。卡片格線最多 4 欄，每張至少 300 px，寬度不夠時欄數自動減少，手機排 1 欄。
- 所有頁面都用滿內容寬度。報告閱讀頁在寬螢幕時左側是目錄卡，閱讀欄填滿其餘寬度。
- repo 說明、作者短評與報告解讀：中文填滿欄寬；非中文的文字（英文介面、英文報告、repo 說明原文）最寬 80ch。80ch 只放得下約 40 個中文字。
- 詳細頁的原文、作者短評、starcore 評測三個內嵌框都填滿卡片寬度，右緣對齊。
- 報告列表每年一張區塊卡，卡頭是年份，卡身是整列可點的報告列。
- 報告閱讀頁由上而下：返回按鈕、標題卡（期間、產生週期、GitHub 原始檔按鈕）、每個段落一張段落卡、上下期連結。重點專案解讀卡放在解讀段落卡後面，照名次單欄排列。1100 px 以上每張卡分左右兩欄：左欄是名次、repo 與「本期 +N ★」，右欄是解讀；各卡共用左欄寬度，跟著最長的名稱走（220 px 到 24rem），右欄因此對齊。窄於 1100 px 時上下排列。
- 報告閱讀頁的目錄：1100 px 以上是閱讀欄左側固定的目錄卡，和「返回報告列表」按鈕一起貼齊內容區左緣，列出段落與重點專案（只列 repo 名稱），捲動時標出目前段落，捲到底時標最後一項；窄於 1100 px 時改成標題卡裡收合的「本頁目錄」，只列段落。點了捲到該處並移動焦點，窄螢幕的收合目錄跟著收合。目錄項目取自報告內文，標上內文的 `lang`。
- 內容不足一個畫面高時，頁尾貼齊畫面底部。報告只從「報告」分頁進入，不放在頁尾。
- 頁尾是三站共用的家族導覽：左邊是「地層觀測站」與三站的按鈕，依序是 starstrata、starcore、starfault；右邊是 GitHub 原始碼按鈕。starstrata 是目前這站，用主色框標出、不做連結；其他站另開分頁。720 px 以下改成上下排列。
- `web/family/` 的 icon 是複本，來源換 icon 時要重新複製：`starcore.svg`、`starfault.svg` 來自各 repo 的 `assets/icon.svg`；`observatory.svg` 是地層觀測站的群組頭像。
- 字型只用系統字型（`--font-sans`、`--font-mono`）。內文 16 px 是最小字級；標籤、徽章、表頭、圖表刻度用 14 px。
- 版面分三層，卡片裡不再放有邊框的卡片：
  - 背景（`bg`）只當卡與卡之間的縫與返回按鈕的底，不放說明文字。
  - 卡片（`surface`、1 px `border`、10 px 圓角）放所有內容。
  - 內嵌底（`bg`、6 px 圓角、無邊框）是卡片裡要和正文分開的一塊：規則、原文、AI 聲明、作者短評、報告摘要的數字、空狀態。
- 頁面由四種卡片組成：頁首卡（標題、說明、規則、篩選列、筆數）、區塊卡（卡頭、卡身、可收合的卡尾）、數字組卡（1 px 分格）、項目卡（可點，排成格線）。
- 浮層用 `surface-raised` 加 `shadow-pop`。文字用 `ink`，次要文字用 `muted`。可操作元件的外框用 `control-border`。
- `accent` 用在主要數字與單位、選取狀態與目前分頁、項目卡的 hover 外框、名次上升、搜尋命中的字、走勢線、上次造訪與追蹤中狀態的圓點，以及實測資料。新增為負的數字與它的單位用 `muted`，不用 `accent`。
- hover 只換顏色，不動位置、不加陰影。能點的項目卡（repo 卡、重點專案解讀卡）底色用 `hover`、邊框用 `accent`、名稱加底線；報告列表的報告列底色用 `hover`、名稱加底線；有連結的表格列底色用 `hover`、repo 名稱加底線，沒有連結的列不變；分頁、chip、切換、按鈕等控制元件底色用 `accent-soft`；不能點的容器卡不變。`hover` 比 `accent-soft` 淡一階，滑過的列和選取中的元件看得出差別。
- 重點專案解讀卡整張是連到 repo 詳細頁的連結。
- `hot` 用在爆紅的數字與標記、提示條的警告圖示，以及「已消失」狀態；提示條與「已消失」狀態的底色用 `hot-soft`。
- 圖表的三種來源靠線型與填法區分，不只靠顏色：回補用 `chart-backfill`（虛線、實心長條）；實測用 `accent`（實線、實心長條）；推算用 `accent` 外框加 `accent-soft` 填色（點線、空心長條）。提示框寫出來源文字。
- 地層線由上到下是 `brand-teal-300`、`brand-teal-400`、`brand-teal-500`、`brand-teal-700`，與 `assets/icon.svg` 一致。整站只有 icon 用漸層，也不用裝飾性陰影。
- 介面圖示是 24 格線的 inline SVG，以 `currentColor` 上色。GitHub 圖示例外，用 Octicons 的 `mark-github`（16 格線，MIT 授權）。
- 焦點外框是 2 px 實線，offset 2 px。顏色用 `focus`；頁首的控制項用 `brand-teal-300`，頁首的搜尋下拉選單也用 `focus`。
- 鍵盤操作後或重新整理後由程式移入焦點的元素也畫外框，例如展開後的表格列、目錄跳到的段落。換頁時移入焦點的頁面 `h1` 不畫。
- 每個頁面只有一個 `h1`，標題層級不跳級：卡片與區塊標題用 `h2`，區塊裡的小標題用 `h3`。讀取失敗、找不到 repo 或報告時，空狀態的標題就是頁面的 `h1`；其他空狀態接在頁首卡後面，用 `h2`。
- 載入超過 150 ms 才顯示骨架；脈動動畫只在 `prefers-reduced-motion: no-preference` 時播放。
- repo 一律寫成 `owner/name`：owner 用 `muted`，name 加粗。720 px 以下的表格與 repo 詳細頁的標題裡，owner 自成一行。
- 分頁徽章：數量用 `bg` 底、`ink` 字，爆紅數量用 `hot-soft` 底、`hot` 字，「新」用 `accent` 底、`on-accent` 字，都不隨分頁選中狀態改變。報告列表的「新」用同一組顏色。
- 繁中介面的 Trending、repo、star、agent、topics、archived 保留英文；英文介面寫自然的英文，不逐字翻譯。
- 符號：▲ 表示爆紅，★ 表示 star，↑↓ 表示名次變化。emoji 只出現在 repo 自己的說明裡。
- 空狀態與錯誤訊息寫出原因，以及什麼時候會有資料。
- 語言色點旁一定寫出語言名稱。名次變化、走勢線、短評圖示、上次造訪標記都附 `.sr` 文字或 `title`，不只靠顏色或圖形。
- 對比符合 WCAG AA：文字至少 4.5:1，控制項邊框、焦點外框、圖表標記至少 3:1。
- 分頁計數徽章裡的 `.sr` 文字使用絕對定位，所在容器必須設 `position: relative`，否則手機上會撐出橫向捲軸。

部署由 `daily.yml` 的 `deploy` job 執行。`daily` job 因收集失敗而標為失敗時，dashboard 仍照常部署。

### 作者短評

repo 根目錄的 `notes.toml` 是作者手寫的短評。卡片以圖示標示有短評的 repo。詳細頁顯示短評全文。檔案不存在時照常建置。

```toml
["nginx/nginx"]
note = "適合當 reverse proxy 的入門參考，但設定檔學習曲線陡。"
article = "https://example.com/posts/nginx"  # 選填
updated = 2026-11-24
```

- key 是 `owner/name`，不分大小寫比對 `full_name`；只差在大小寫的兩個 key 視為錯誤。
- `note` 必填，去掉頭尾空白後 1 到 200 字。`article` 選填，必須是 `https://` 開頭。`updated` 必須是 TOML 日期。
- 不認得的鍵、格式錯誤、不是 UTF-8 編碼都讓 `starstrata site` 失敗，結束碼 `2`。`tests/test_notes.py` 驗證 repo 裡的 `notes.toml`，錯誤在 CI 就會擋下。
- 對不到任何 repo 的 key 只記警告。
- 短評是作者的個人內容，fork 後要清空或刪除。
- `article` 用在 starcore 以外的文章。starcore 的評測由下一節自動連回，兩者並存時都顯示。

### starcore 連動

建置時讀 starcore 已發布的 `<starcore.url>data/articles.json` 與 `data/tags.json`，repo 詳細頁附上評測的推薦程度與文章連結。

- 以 `articles.json` 的 `repo` 不分大小寫比對 `full_name`。文章網址是 `<starcore.url>#/a/<owner>/<name>`。
- 推薦程度的文字取自 `tags.json` 的 `ratings`：介面語言是 `en` 時用 `label_en`，其他用 `label`。
- 讀不到（連線失敗、HTTP 錯誤、不是 JSON、格式不符）時記警告，詳細頁不附評測，建置照常完成。5xx 與連線錯誤最多嘗試 3 次。
- 只在 repo 詳細頁顯示，卡片不標示。
- `starcore.url` 是空字串時不讀取。
- `starstrata site --starcore-articles <檔案> --starcore-tags <檔案>` 改讀本機檔案，兩個要一起給。測試與 e2e 都用 `tests/fixtures/starcore/`，不連網路；`tests/conftest.py` 讓沒有給本機檔案的 `site` 當成讀不到。

## 定期報告

`starstrata report due` 每天檢查最近一個完整的週（週一到週日）與月：

- 報告不存在時產生。
- 標示缺漏的報告只在期間結束後 3 天內重新產生，之後保留缺漏，避免持續失敗時每天重試。重新產生的解讀數比既有報告少時，保留既有報告。
- 期間內沒有任何已匯入的快照時不產生。
- 所以排程漏跑的週一或 1 日，之後的執行會自動補上。

報告：

- 路徑：`reports/weekly/YYYY-Www.md`（ISO 週）、`reports/monthly/YYYY-MM.md`。
- 文字與給模型的提示詞依 `i18n.locale` 取自 `messages.py`。改 `i18n.locale` 不會改寫既有的報告。
- 期間內 star 增加量：期間內最後一筆快照，減去期間開始前 `tracking.dormant_snapshot_interval_days` 天內最後一筆快照。這段時間沒有快照時，改用期間內第一筆，避免把期間外的增加量算進來。
- 內容：本期有快照的 repo 數、star 增加最多的 20 個 repo、重點專案解讀、新上榜、爆紅警示。
- 重點專案的標題附上本期新增 star。
- 表格先列 10 列，其餘放在下方 `<details>` 收合的同欄位表格，GitHub 與 dashboard 都會收合：Star 成長最多從第 11 名起收合；新上榜收合 star 第 11 名以後；爆紅警示依日期排序，同一天只在第一列寫日期，從第 10 列之後的第一個換日處收合。
- 第一個匯入日只建立基準，當天首次出現的 repo 不算新上榜。期間包含這一天時，摘要註明不含這些 repo。
- 數字只用期間內的資料（新上榜的 star 數取期間結束前最後一筆快照），期間結束後重新產生時數字不變；repo 名稱、語言與解讀取自產生當下。
- `report weekly|monthly --date <日期>` 重新產生指定日期之前最近一期的報告，覆寫既有檔案。
- 所有報告的結束日都須早於 `schedule.timezone` 下的今天。`--date` 不改變這項限制。`due` 會同時檢查週報和月報。任一期尚未結束就回傳 `2`，不同步 DB，也不寫入報告。
- `report weekly|monthly --period <期間>` 重新產生已結束的一期（`2026-W48`、`2026-11`），覆寫既有檔案。格式與報告檔名相同；格式不符或與 `due` 一起用時結束碼 `2`。不可與 `--date` 同用。

重點專案解讀：

- 增加量前 `reports.llm_top_n` 名，一次請求送給 `reports.provider` 指定的模型，以 JSON schema 限定輸出，取回每個 repo 的「在做什麼」與「為何受關注」。
- 提供給模型的資料：名稱、語言、topics、star 數、描述、README 前 4000 字元。README 用 `GH_PAT` 抓取，抓取失敗時略過該 repo 的 README。
- repo 描述與 README 放在 `<repo>` 標籤內，內容中的 `<repo>`、`</repo>` 先替換掉。system prompt 指示模型把標籤內容當資料，不當指示。
- 只採用輸入名單內的 `full_name`，其他回傳內容丟棄。
- 語言要求寫在 system prompt，並在 prompt 結尾以 `prompt_language` 再寫一次。只寫在 system prompt 時，模型會跟著英文 README 用英文回答。
- what 與 why 都要找得到 `answer_pattern` 的字元才採用：繁中要有中文字，英文要有拉丁字母。只檢查有沒有這類字元，不判斷整段的語言。
- 解讀與解讀失敗的錯誤訊息寫進報告前當純文字處理：壓成單行，移除網址與 email，跳脫 Markdown 符號（含 `<`、`>`，HTML 只會顯示成文字）。

供應商：

| `reports.provider` | API key | 呼叫方式 |
|---|---|---|
| `gemini`（預設） | `GEMINI_API_KEY` | REST `generateContent`，`generationConfig.responseMimeType` 為 `application/json`，`responseJsonSchema` 限定格式。API key 放在 `x-goog-api-key` header。429 與 5xx 重試 2 次，間隔 5、10 秒 |
| `anthropic` | `ANTHROPIC_API_KEY` | Anthropic SDK，`output_config.format` 限定格式；帶 `fallbacks: "default"`（beta `server-side-fallback-2026-07-01`），模型拒答時由伺服器改用 Anthropic 建議的備援模型 |

- Gemini 回應的 `thought` part 是思考摘要，不採用。`finishReason` 不是 `STOP`、或 prompt 被擋下時視為失敗。
- Gemini 免費方案送出的內容會被 Google 用來改進產品，也可能經人工審閱（[條款](https://aistudio.google.com/docs/terms)）。送出的只有公開 repo 的資料。
- `reports.model` 與 `reports.fallback_models` 只能包含小寫英數字、點與連字號，因為 Gemini 的模型名稱會放進網址路徑。
- `reports.fallback_models` 只用於 Gemini：`reports.model` 重試後仍回應 429 或 5xx、回應 404 或連線失敗時，依序改用清單中的模型。其他錯誤（例如 400、403、被擋下、輸出截斷）不換模型。報告的模型說明列出備用模型。

未設定所選供應商的 API key 時，解讀段落寫 `skipped_marker`（繁中為 `> 未產生解讀：`）開頭的說明，報告視為完整，結束碼 `0`。

解讀缺漏時，解讀段落以 `missing_marker`（繁中為 `> 解讀缺漏：`）開頭的行說明原因，每種原因一行。`report due` 只比對這個行首，各語言的行首都認得：

| 情況 | 結束碼 |
|---|---|
| API 錯誤、拒答、輸出截斷或格式不符 | `1` |
| 模型只回傳部分 repo 的解讀 | `1` |
| 解讀不符合 `answer_pattern`，該 repo 不寫入解讀 | `1` |

### 報告轉 HTML

`starstrata site` 讀取 `reports/weekly/*.md` 與 `reports/monthly/*.md`，由 `report_html` 轉成 HTML。檔名無法還原成期間的報告記警告後略過。

- 只轉換 `reports.render()` 會用到的語法：標題、段落、清單、引言、表格、反斜線跳脫、`**粗體**`、行內 code、repo 連結。不引入 Markdown 套件。
- 每個 `##` 段落包成段落卡 `section.rp-sec`，id 為 `rp-s1`、`rp-s2`…。認得的標題加上 `data-sec` 與 `messages` 的段落說明（`sec_*`）；段落說明只在 dashboard 顯示，不寫進 Markdown。
- `###` 連同緊接的清單包成 `section.rp-pick`，id 為 `rp-p1`、`rp-p2`…，連續的解讀卡放在段落卡後面的 `div.rp-picks`。「**標籤**：內文」清單轉成標籤一欄、內文一欄的 `dl.rp-qa`。
- 解讀卡標題結尾的「· +N ★」轉成 `span.rp-gain`，依報告語言寫成「本期 +N ★」或「+N ★ this period」；認不出語言時只留數字。
- 摘要段落的「標籤：數字 單位（註記）」清單轉成數字格（內嵌底）；有一行不符就照一般清單。
- 引言顯示成內嵌底的小字註記；含 `missing_marker` 的引言加上 class `rp-warn`，改用 `hot-soft` 底色。
- 表格後緊接「`<details>` 同表頭的表格 `</details>`」時併成同一張表：收合的列放在隱藏的第二個 `tbody`，表格下方是展開按鈕，欄位自然對齊。展開後焦點移到第一列新顯示的資料。其他整行的 `<details><summary>文字</summary>` 與 `</details>` 轉成收合區塊（class `rp-more`），摘要文字照樣跳脫。
- 表格中第一欄空白的列加上 class `cont`，與上一列之間不畫分隔線，例如同一天的爆紅警示。
- 所有文字一律跳脫。只有網址與文字是同一個 `https://github.com/<owner>/<name>` 的連結會轉成站內的 `#/repo/<owner>/<name>`，其他連結只留文字。解讀內容源自 README，不能在頁面產生外部連結。
- 歷史報告保留原名。舊名只對應一個 `node_id` 且仍有詳細頁時，連結指向目前名稱。
- `##` 轉成 `h2`，`###` 轉成 `h3`。報告的 `#` 標題不輸出，由頁面的 `h1` 顯示。
- `top` 由「Star 成長最多」段落的表格取得，標題取自 `messages`，各語言的標題都認得，改名前的「Star 增加最多」也認得（`LEGACY_GAINERS_HEADINGS`）。`lang` 也依這個標題判斷。
- `tests/test_report_html.py` 用 `reports.generate()` 實際產生的報告測試轉換結果。

## Telegram

- 用 Bot API `sendMessage`，`parse_mode` 為 `HTML`，關閉連結預覽。
- 訊息中的 repo 名稱與描述都要做 HTML 跳脫。
- 單則訊息超過 4096 字元時依行分段發送。
- 每則訊息最多嘗試 3 次：連線錯誤與 5xx 間隔 1、2 秒重試；429 且 `retry_after` 不超過 60 秒時等待後重試。
- `sendMessage` 不是冪等操作：Telegram 已收下但回應失敗時，重試會重複發送。
- bot token 在請求網址裡。httpx 的 log 等級設為 WARNING，例外訊息也不帶網址。
- `TELEGRAM_THREAD_ID` 決定發到群組的哪個主題，由 `cli.thread_id` 解析：
  - 沒有設定或只有空白：不帶 `message_thread_id`，請求與沒有這個功能時相同。群組開啟 Topics 時發到 General。
  - 去掉前後空白後只有 ASCII 數字、且大於 0：每則訊息與每個分段都帶 `message_thread_id`。
  - 其他值：`notify` 結束碼 `2`，不同步 DB、不發送。不退回 General，避免訊息發錯主題卻沒人發現。
- workflow 的失敗通知用同樣的規則決定要不要帶 `message_thread_id`。不合法的值照帶，由 Telegram 拒絕。

每日摘要的內容：

- 標頭：日期與 `active` 狀態的 repo 數。
- Trending 今日新增最多：總榜今日 Trending 依今日新增 star 排序，取前 `notify.trending_top` 名。前 3 名以獎牌標示並附說明，說明截斷到 50 字元。
- 說明有譯文時用譯文，警示也是。
- 日增排行：追蹤中的 repo 與前一天快照相比，取前 `notify.top_gainers` 名。沒有資料時不顯示這個區塊。
- repo 名稱後標記 🆕（`first_seen` 為當天）與 🔥（當天有爆紅警示）。
- 結尾一行統計新上榜與爆紅數量；每則警示另發一則訊息。
- 警示寫出日增 star 與基準。基準大於 0 時加上倍數（日增 ÷ 基準，取一位小數）；基準為 0 或負數時只寫基準；沒有基準時寫基準資料不足。
- 第一次匯入的日期之前沒有比較基準：摘要註明首日建立基準，不標 🆕，不列新上榜數量。
- 當天沒有匯入任何快照時，摘要改為提醒檢查 workflow。
- 達到連霸門檻時，摘要第一名的名稱後標記 👑 與天數，並在警示之後另發一則連霸通知。
- 摘要以 `disable_notification` 靜音發送；警示與連霸通知照常發出通知音。
- 摘要附「打開 dashboard 看完整榜單」按鈕；警示與連霸通知附「GitHub」與「看走勢」（repo 詳細頁）按鈕。按鈕是 inline keyboard 的網址按鈕，訊息分段時只附在最後一段。
- 詳細頁網址為 `<site_url>#/repo/<owner>/<name>`，各段 URL 編碼，與 `web/app.js` 的 `repoHref` 一致；改路由時兩邊一起改。
- `notify.site_url` 為空字串時不附 dashboard 相關按鈕。非空時須為含主機名稱的 HTTPS 網址。不得含查詢參數、片段或內部空白。讀取時移除前後空白，補上結尾的 `/`。

已發送的項目記在當天快照目錄的 `notified.json`。同一天重跑時，已發送的摘要、警示與連霸通知不再發送。
收集中斷或 `tracking_fresh` 為 `false` 時，暫緩正式摘要、警示與連霸通知。
若當天尚未發送摘要，先靜音提醒。
這類提醒與尚未匯入快照的提醒都不寫入 `notified.json`。
當天補收成功後重跑會發送正式摘要。
未設定 `TELEGRAM_BOT_TOKEN` 或 `TELEGRAM_CHAT_ID` 時，`notify` 略過發送並回傳 `0`。

## GitHub Actions

| workflow | 觸發 | 內容 |
|---|---|---|
| `ci.yml` | push 到 `main`、pull request | ruff、mypy、pytest；另一個 job 跑瀏覽器測試 |
| `daily.yml` | `cron`、`workflow_dispatch` | 每日執行流程 |

`daily.yml`：

- 只在 `main` 執行；從其他分支手動執行時整個 job 略過，資料與 DB release 只屬於 `main`。
- checkout 取分支最新的 commit，重跑或排隊的執行也看得到先前已 push 的當天資料。
- 上傳的網站檔案名稱帶有第幾次執行，例如 `github-pages-2`，`deploy` 依名稱取用。同一次執行裡有兩個同名的檔案時，[deploy-pages 會失敗](https://github.com/actions/deploy-pages/blob/368f82528645a54fb793d4d04e342629a3f51346/src/internal/api-client.js)；「Re-run failed jobs」重跑上傳的 job 時就會多一個。
- 以 `uv sync --locked --no-dev --no-install-project` 只安裝執行需要的相依套件，不裝 `dev` 群組，也不建置 starstrata 本身；再以 `PYTHONPATH=src` 執行 `uv run --no-sync python -m starstrata`。
- 設定 `concurrency`：同時只執行一個，其餘依序排隊（`queue: max`，上限 100 個），不取代排隊中的執行（[官方文件](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency)）。只部署的手動執行因此不會取代排隊中的排程收集。
- workflow 的 `TZ` 要與 `config.toml` 的 `schedule.timezone` 一致：`collect` 沒有寫出收集日時，快照 commit 訊息的日期（`date +%F`）用系統時區。
- 排程有兩個時段：UTC 21:17（主）與 UTC 03:47（備援）。GitHub 負載高時排程會延後，負載夠高時可能被丟棄（[官方文件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)），備援補上被丟棄的那次。
- 要準時執行時，由外部 cron 呼叫 [`workflow_dispatch`](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) 並傳入 `scheduled=true`，GitHub 的排程留作備援。沒有外部 cron 時，只靠 GitHub 的排程也完整運作。
- 排程觸發或傳入 `scheduled=true` 時，`check` job 都先執行 `scripts/collected_today.py`，當天收集完整就跳過 `daily` 與 `deploy`。完整的條件：
  - `run.json` 的 `merged` 沒有缺少的 Trending 榜、Search 成功過、沒有缺快照的 repo。
  - 最後一次執行的 `sources` 三個來源都是 `ok`。以名稱查詢的 Trending repo 失敗時不會記進 `merged`。
  - `tracking_fresh` 為 `true`。DB 無法讀取時要查詢的 repo 本身就缺，`merged` 看不出來。
- 因為有 `concurrency`，後到的執行在前一次 push 完資料後才檢查。當天收集完整後，外部 cron 與延遲的排程都不再收集與通知。
- 手動執行沒有勾選 `scheduled` 時不檢查，一律執行。`check` 失敗時 `daily` 照常執行，`check` 顯示失敗。
- 手動執行勾選 `site_only` 時跳過 `daily`，改由 `site` job 建置 dashboard 再交給 `deploy`：
  - 下載 release 上的 DB，以 repo 裡的快照與譯文建置。DB 不存在或解壓失敗時，`site` 從快照重建。
  - 不收集、不翻譯、不通知、不 push、不上傳 DB。
  - `site` job 失敗時不發 Telegram 通知；`deploy` 失敗照常通知。
- 手動執行填了 `report_period`（例如 `weekly/2026-W48`）時只產生報告：略過收集、翻譯、回補與通知，匯入既有快照後，先以 `--period` 重新產生該期，再照常執行 `report due`，最後 push 報告並部署 dashboard。兩者各是一個步驟，任一失敗時另一個照常執行，job 最後標為失敗。輸入經環境變數傳給 shell，不直接展開在指令裡。
- 只產生報告時不重新收集：重新收集會覆寫當天的快照與收集時間，隔天的日增 star 跟著失真。
- 當天收集完整後，其餘步驟（`ingest`、`backfill`、`report`、`notify`、上傳 DB、部署）失敗或 job 逾時，排程與 `scheduled=true` 也會跳過，不會重試；要手動執行 `daily`。
- 下載的 DB 解壓失敗時刪除，由 `ingest` 從快照重建。

各步驟失敗時的處理：

| 步驟 | 失敗時 |
|---|---|
| `collect`、`backfill`、`report`、`notify` | 後續步驟照常執行，job 最後標為失敗 |
| `ingest` | 略過 `translate`、`backfill`、`report`、`notify`、上傳 DB 與 dashboard；照常 push 快照 |
| `translate` | 步驟失敗且執行未取消時，Actions 顯示警告。後續步驟照常執行，不影響 job 結果，也不單獨發送 Telegram 通知。沒有譯文的說明顯示原文 |
| push | 最多嘗試 3 次；仍失敗時不上傳 DB |

- push 步驟以 `always()` 執行，任何步驟失敗或 job 被取消後都會嘗試保住當天已收集的快照。
- `collect`、`translate`、`backfill`、`report` 設有步驟逾時。官方文件沒有說明步驟逾時是否套用 `continue-on-error`，尚未查證。
- 執行程式的步驟都用 `exec`：逾時時 runner [只對步驟的 shell 送 SIGINT 與 SIGTERM](https://github.com/actions/runner/blob/main/src/Runner.Sdk/ProcessInvoker.cs)，沒有 `exec` 的程式會留在背景，和後面的步驟同時改資料與 DB。所以一個步驟只執行一次程式。
- `collect` 以 `--day-file` 寫出快照的日期。執行跨過午夜時，`notify --date` 與 commit 訊息仍用這一天。
- 逾時的程式來不及結束時，會在 commit 之後才寫完檔案。commit 步驟用 `git pull --rebase --autostash`，這些變動不進這次的 commit，也不擋住 push。
- job 失敗、逾時或被取消時，發送 Telegram 失敗通知。通知依 `i18n.locale` 選用繁中或英文；讀不到設定時用繁中。
- `deploy` job 在 `daily` 或 `site` 產生並上傳 dashboard 後執行，`daily` job 標為失敗也照常部署。

其他：

- 第三方 action 一律固定到 commit SHA。
- repo 設定只允許 GitHub 官方的 action 與 `astral-sh/setup-uv`，並要求固定到完整的 commit SHA。新增其他 action 前要先調整 Settings → Actions 的允許清單。
- Python 由 `actions/setup-python` 依 `.python-version` 安裝；相依套件由 `astral-sh/setup-uv` 安裝的 uv 管理。
- uv 版本固定在 workflow 的 `version`（四處）。setup-uv 用自己內建的 checksum 驗證下載的 uv，並設 `require-checksums: true`：版本不在固定 SHA 的 setup-uv 內建清單（`src/download/checksum/known-checksums.json`）時，步驟直接失敗。Dependabot 只更新 `uses:`，不會更新 `version`，升級 uv 時手動修改。
- setup-uv 的快取：CI 用預設值（GitHub 代管的 runner 上啟用）；daily 關閉，因為快取 key 與 CI 相同但不含 `dev` 群組。
- CI 的 `uv sync --locked` 會安裝 starstrata 本身，建置用的 setuptools 由 uv 另外下載，不在 `uv.lock` 的 hash 驗證範圍內。daily 不建置 starstrata，沒有這個步驟。
- runner 固定為 `ubuntu-26.04`，不用 `ubuntu-latest`。
- 改 workflow 後在本機用 actionlint 檢查。actionlint 還不認得 `ubuntu-26.04` 與 `concurrency.queue`，這兩項要忽略：

```sh
uvx --from actionlint-py actionlint -ignore 'label "ubuntu-26.04" is unknown' -ignore 'unexpected key "queue" for "concurrency" section'
```
- Dependabot 每月檢查 uv 套件（[`package-ecosystem: uv`](https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference)）與 GitHub Actions 的更新（`.github/dependabot.yml`），各自合成一個 PR，新版發布滿 7 天才提議。相依套件與 `[dependency-groups]` 都只更新 `uv.lock`，不改 `pyproject.toml` 的版本下限。
- `GITHUB_TOKEN` 權限：`daily` job 為 `contents: write`，`site` job 為 `contents: read`，`deploy` job 為 `pages: write`、`id-token: write`。
