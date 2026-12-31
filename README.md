# poe_trade_analysis_service

Path of Exile（流亡黯道）官方交易站的**自動監聽 + 自動購買**服務，支援 **POE1 / POE2**（以 `REALM` 切換）。

整體分成兩半：

- **服務端（雲端）**：跑在雲端主機的 Docker 容器，提供 Live Search 搶單服務（`scavenger_cloud`）與（選用的）純監聽。原本的「交易網址 → 查詢 payload」API（`app.py`）**已棄用**，見下方說明。
- **Local 端（遊戲端）**：跑在開著遊戲的 Windows 機器，監聽到符合條件的掛單後，發出 hideout_token 讓角色傳送到賣家藏身處，再用影像辨識 + AutoHotkey 自動完成購買；並可在購買後自動把背包物品存入倉庫（`depositor`），整套由入口腳本 `auto_run` 串成「購買 → 存倉」循環。

---

## 功能元件

| 檔案 | 角色 | 說明 |
|------|------|------|
| `content/common.py` | 共用 | `decode_query_id()`：把長碼查詢 ID 本地解成查詢 payload；另有交易網址解析 |
| `app.py` | 服務端（**已棄用**） | Flask payload 服務（port 5000）。不再需要部署 |
| `content/trade_api.py` / `content/redis_lib.py` | 服務端（**已棄用**） | `app.py` 專用：官方 GET API 取 payload、Redis 存取 |
| `worker/websocket_live_search.py` | 服務端 | Live Search 監聽：依 `QUERY_IDS` 連 WebSocket，收到掛單即 fetch 並寫 log |
| `worker/selenium_runner.py` + `worker/interceptor.js` | 服務端（**已棄用**） | `app.py` 專用：舊版 selenium 截包 |
| `script/auto_run.py` | Local | **入口腳本**：互動詢問次數（1~100），循環執行 `wholesalers → depositor`（開始前倒數 10 秒、每次循環間隔 10 秒） |
| `worker/scavenger_cloud.py` | 服務端 | **Live Search 搶單服務**：等本地連進來（wss，port 19998），依本地給的查詢目標監聽 live search，收到掛單即 fetch + whisper（發動傳送），成功後通知本地接手購買。本地連線一斷就停止監聽 |
| `script/scavenger.py` | Local | **Live Search 搶快版**：連到雲端的 `scavenger_cloud`，交出 POESESSID 與 `QUERY_IDS`（全部都監聽），收到傳送通知後做影像辨識購買，每買到一單就用 `depositor` 的 `first` 模式存倉一次 |
| `script/wholesalers.py` | Local | **一般搜尋輪詢版**（不搶快）：本地解碼 `QUERY_IDS[0]` 得到 payload → 輪詢搜尋 → whisper → 影像辨識購買。查詢目標取 `QUERY_IDS[0]` |
| `script/depositor.py` | Local | **背包存倉**：走到藏身處倉庫物件 → 檢查倉庫/背包 UI → ctrl 全程按住，逐格把背包前 40 格（5×8）存入倉庫。模式 `first` 只點左上角第一格（`python depositor.py first`，或 `main(mode=MODE_FIRST)`）：點之前先 Ctrl+C 複製物品資訊寫進 `script/scavenger_logs/purchases_<啟動時間>.log`，`scavenger` 呼叫時會把雲端回報的掛單標價一併寫在該筆紀錄的標題列，內容與上一次一模一樣就視為上一單沒存進去，丟 `DepositFailed` 終止 |
| `script/loading_wait.py` / `stash_click.py` / `util_image.py` / `util_config.py` | Local | 影像辨識（OpenCV）、滑鼠操作（AHK）、區域設定 |
| `script/selector.py` | Local | 校準工具：按 F3 框選螢幕區域，產生 `resource/<realm>/*.ini/.png` |
| `script/resource/poe1/`、`poe2/` | Local | 各 realm 的影像辨識區域座標與模板：`loading_mask`、`normal_UI`、`stash_table`（購買用）；`stash_object`、`stash_ui`、`inventory_ui`、`inventory_grid`（存倉用，目前僅 poe2） |

### 查詢 payload 的來源（長碼 ID）

官方交易網站的查詢 ID 已從伺服器存的短碼（如 `12bdck`）改成**長碼**：查詢 JSON 本身經 gzip + urlsafe base64 後的字串，固定以 `H4sI` 開頭，也就是交易網址的最後一段。payload 直接由 `content/common.py` 的 `decode_query_id()` 在本地解出，補上 `sort` 即可 POST 給搜尋 API，不需要任何服務代為換取。

### 已棄用：雲端 payload 服務（`app.py`）

`app.py` 原本提供 `getPayloadByUrlV2` / `getPayloadByUrl` / `setPayloadMapping` 三支 API，用短碼向官方換取查詢 payload（Redis 快取、官方 GET API、selenium 截包）。官方的 GET API 對長碼回 404，而長碼本身就能解出 payload，所以這台服務已無用途，repo 內也沒有程式再呼叫它。程式碼保留只為了查舊帳，不再維護、不必部署。

### 環境變數（`setting.py`）

| 變數 | 預設 | 說明 |
|------|------|------|
| `REALM` | `poe2` | `poe1` 或 `poe2` |
| `LEAGUE` | `Runes of Aldur` | 聯盟名稱（POE1 例：`Keepers`） |
| `POESESSID` | （空） | 登入 session cookie。搜尋 / Live Search / 購買都需要 |
| `QUERY_IDS` | （空） | 查詢 id（長碼，交易網址最後一段），逗號分隔。Live Search 監聽與 `scavenger.py` 用全部；`wholesalers.py` 為單線程，**只取第一個**（`QUERY_IDS[0]`） |
| `QUERY_ID_1` … `QUERY_ID_<n>` | （空） | 一格一個 id，依編號接在 `QUERY_IDS` 之後並去重。id 很長時用這組較好貼（Jenkins job 開了 1~10）；多行值過不了 Jenkins 的 docker 外掛，所以不用多行 |
| `SCAVENGER_URL` | `wss://linebotfortsukumo.ddns.net:19998` | （`scavenger.py`）雲端搶單服務的位址，必須是 `wss://` |
| `SCAVENGER_SECRET` | （空） | （`scavenger.py` 與 `scavenger_cloud.py`）共用密鑰，兩邊設成同一個值 |
| `SCAVENGER_MAX_BUYS` | `20` | （`scavenger.py`）買滿幾單就結束；`0` = 不限 |
| `SCAVENGER_PORT` | `19998` | （`scavenger_cloud.py`）監聽 port |
| `TLS_CERT` / `TLS_KEY` | （空） | （`scavenger_cloud.py`）憑證鏈與私鑰路徑，必填 |
| `REDIS_HOST` | `172.17.0.1` | （僅已棄用的 `app.py` 使用）Redis 位址 |
| `REDIS_AUTH` | `cv*****` | （僅已棄用的 `app.py` 使用）Redis 密碼 |

---

## 快速開始 — 服務端（雲端主機）

前置：已安裝 Docker、已 build/pull `tuyn76801/poe_trade_analysis_service:latest`。

```bash
cd ~/poe_trade_analysis_service
git pull

# （選用）Live Search 監聽
docker run -d --name poe_live --restart unless-stopped   -v "$(pwd)":/app -w /app   -e POESESSID=<你的POESESSID>   -e QUERY_IDS="<id1,id2,...>"   -e REALM=poe2 -e LEAGUE="Runes of Aldur"   tuyn76801/poe_trade_analysis_service:latest python3 worker/websocket_live_search.py
```

### Live Search 搶單服務（`scavenger_cloud.py`）

搭配本地的 `script/scavenger.py` 使用。雲端收 live search 比本地早約 1 秒，所以監聽、fetch、whisper 都在這裡做，本地只負責傳送後的購買。

```bash
docker run -d --name poe_scavenger --restart unless-stopped \
  -v "$(pwd)":/app -w /app \
  -v /etc/letsencrypt:/etc/letsencrypt:ro \
  -p 19998:19998 \
  -e SCAVENGER_SECRET=<共用密鑰> \
  -e TLS_CERT=/etc/letsencrypt/live/linebotfortsukumo.ddns.net/fullchain.pem \
  -e TLS_KEY=/etc/letsencrypt/live/linebotfortsukumo.ddns.net/privkey.pem \
  tuyn76801/poe_trade_analysis_service:latest python3 worker/scavenger_cloud.py
```

- 這個容器**不需要** `POESESSID` / `QUERY_IDS` / `REALM` / `LEAGUE`：全部由本地連線時帶過來，只放在記憶體，連線結束就丟掉。
- 連線會夾帶 POESESSID，所以只提供 `wss://`，沒有憑證就不啟動。憑證沿用主機上 `linebotfortsukumo.ddns.net` 那組（原本給 discord_bot 的 LINE webhook 用），所以本地連的網域也要是它，換別的網域會憑證驗證失敗。`live/` 底下是指向 `archive/` 的 symlink，所以要掛整個 `/etc/letsencrypt`。
- 憑證只在啟動時讀一次，續期後要 `docker restart poe_scavenger`。續期（`certbot renew`）的驗證需要主機的 80 port，被其他容器佔著就會失敗；`sudo certbot certificates` 可以看到期日。
- 主機防火牆 / 安全群組要放行 TCP 19998。
- 同時只服務一條本地連線，新的連進來會踢掉舊的。

> 以前這裡還要起一個 `poe_payload` 容器跑 `app.py`，已棄用，不需要再部署；舊容器可以停掉。

---

## 快速開始 — Local 端腳本（遊戲端 Windows）

前置：

```bash
# Python 套件
pip install "websockets>=13" "httpx[http2]" certifi requests opencv-python mss numpy pillow ahk
```

- 另需安裝 **AutoHotkey 本體**（`script/selector.py` 預設路徑 `C:\Program Files\AutoHotkey\AutoHotkey.exe`）。
- **影像辨識區域需先校準**（每台機器 / 每種解析度做一次）：
  ```bash
  cd script
  python selector.py        # 按 F3 框選 → 產生 sampling-* 資料夾
  # 將框到的 loading_mask / normal_UI / stash_table 對應檔放入 resource/<realm>/
  ```

設定環境變數（PowerShell 例）：

```powershell
$env:REALM   = "poe2"
$env:LEAGUE  = "Runes of Aldur"
$env:POESESSID = "<你的POESESSID>"
$env:QUERY_IDS = "<query_id>"                    # 查詢目標（長碼），逗號分隔；wholesalers 只取第一個
$env:SCAVENGER_SECRET = "<共用密鑰>"             # 只有 scavenger.py 需要，與雲端相同
```

> 查詢目標統一由 `QUERY_IDS` 提供，**不再需要編輯腳本內的 query_id / TRADE_URL**。`wholesalers.py` 固定取 `QUERY_IDS[0]`，`scavenger.py` 則全部都監聽，並由 `REALM` / `LEAGUE` 自動組出對應的查詢網址。

### 入口腳本（推薦）— `auto_run.py`

把「購買 → 存倉」串成一條龍並重複執行：

```bash
cd script
python auto_run.py
```

執行後會互動詢問次數（1~100，含防呆）；開始前倒數 10 秒，接著循環 N 次，每次 = `wholesalers`（購買）→ `depositor`（把背包前 40 格存入倉庫），每次循環之間間隔 10 秒。

### 個別腳本

- **A. 一般搜尋輪詢版（不搶快）— `wholesalers.py`**
  ```bash
  cd script && python wholesalers.py
  ```
  本地解碼 `QUERY_IDS[0]` 得到 payload → 輪詢一般搜尋 → 找到掛單 → whisper 傳送 → 影像辨識購買 → 回藏身處。
  - **輪數**：`ROUNDS` 是目標購買件數，買到一件才算完成一輪。沒買到就留在同一輪重新搜尋 → 傳送 → 購買（不沿用上一次的掛單），同一輪最多嘗試 `MAX_ATTEMPTS`（5）次；連續 5 次都沒買到就結束這次執行，買到則重新計次。`auto_run.py` 之下會照常接著存倉、進下一次循環。
  - **in demand**：傳送回 `{"success":false,"continue":N}` 代表已有別人對這筆發動傳送、但還沒買下。第一次遇到先不跟、算一次沒買到；重新搜尋後最便宜的還是這一筆且仍然 in demand（連續 `IN_DEMAND_PATIENCE` 次，預設 2），就帶 `continue` 硬傳過去買。同一筆只硬傳一次。
  - **防呆**：啟動後第一次搜尋的結果若被截斷（符合筆數達到交易站的上限 100000，或回應帶有 `inexact` 旗標，兩者出現一個就算），會印出原因並直接結束（結束碼 1），`auto_run.py` 的循環也會跟著停。結果被截斷時排在最前面的不一定是全站最便宜的；請把查詢的價格上限調低再執行。

- **B. Live Search 搶快版 — `scavenger.py`**
  ```bash
  cd script && python scavenger.py
  ```
  連到雲端的 `scavenger_cloud`（需先部署，見上方）→ 雲端監聽 `QUERY_IDS` 的全部查詢，收到掛單即 fetch + whisper → 通知本地 → 影像辨識購買 → 回藏身處 → 把背包左上角第一格存入倉庫 → 回報雲端，才會搶下一單。
  - 執行前角色要在**自己的藏身處**。
  - 只搶有 `hideout_token`（即刻購買）的掛單；一次只處理一單，購買期間進來的掛單直接放棄。
  - 與雲端斷線時會自動重連，斷線期間雲端不監聽、不搶單。
  - 買滿 `SCAVENGER_MAX_BUYS` 單（預設 20）或按 Ctrl+C 結束。

- **C. 背包存倉 — `depositor.py`**（通常在 `wholesalers` 跑完後觸發）
  ```bash
  cd script && python depositor.py
  ```
  假設角色在自己藏身處 → 點擊倉庫物件走過去 → 檢查倉庫/背包 UI → ctrl 逐格把背包前 40 格存入倉庫。

> ⚠️ 這些 local 腳本都會**實際操作你的遊戲角色**（傳送、移動滑鼠、Ctrl+點擊購買/存倉），請在可控環境下測試。
