---
name: poe-merchant-listing
description: Put a stash tab's worth of items up for sale in the Path of Exile 2 merchant tabs (the Ange shop) in bulk — the whole job from "what is in the tab and where" to a priced listing file and the command that runs it. Use when the user says they have items to sell and asks to 整理清單 / 產生上架清單 / 重新產生清單 / 幫我上架 / 把倉庫裡的東西掛賣, or mentions lister.py or script/lister_lists. Reads the source stash tab's contents and cell coordinates from the trade site with the user's own account (no in-game scanning), surveys each item kind's price wall, decides prices, and writes the CSV that script/lister.py consumes. DEFAULT — stop after handing the user the list, the price table and the launch command; the user runs script/lister.py themselves. Only launch the script yourself when the user explicitly says the whole run is yours. NOT for pricing a single item (poe-trade-query / poe-currency-price), NOT for bulk currency sold on the Currency Exchange, and NOT for deciding whether a strategy is profitable (poe-how-to-make-currency).
---

> ⛔ **POE2 ONLY**｜建立：**2026-12-31**（1.0 Conquerors of Wraeclast）｜最後實測：**2026-12-31**
> 上架腳本 `script/lister.py` 的特徵圖只有 POE2 的；POE1 沒有做過，不要拿這份流程去套。

# 把倉庫頁的物品批次上架到商人頁

使用者把要賣的東西放進一個倉庫頁，這個 skill 負責把它們變成一份有標價的上架清單，
再由 `script/lister.py` 照清單在遊戲裡逐件上架。

```
scripts/stash_listings.py   Step 1  從交易站讀出來源倉庫頁有什麼、各在哪一格
scripts/price_walls.py      Step 2  每一種物品查目前最便宜的那一段掛單（價格牆）
scripts/make_list.py        Step 3  配上標價，寫出 script/lister_lists/<名稱>.csv
scripts/tradelib.py                 三支共用的傳輸層（登入檢查、動態節流、429 就停）
kinds/*.json                        物品種類檔：怎麼分辨、怎麼查價、遊戲裡的名稱
```

## 分工與預設行為

| 工作 | 誰做 |
|---|---|
| 把要賣的東西放進來源倉庫頁，放好後**至少隔 10 分鐘**才通知 | 使用者 |
| 讀倉庫頁、查價、決定標價、產生清單 | 我（這個 skill 的 Step 1–3） |
| 執行 `script/lister.py` | **使用者**（預設） |

**預設做到「交付」為止**：給使用者標價表和啟動指令，然後停下來，不要自己啟動腳本。
只有使用者明確說整個流程由我執行時，才照文末「全程由我執行」接手。這是使用者 2026-12-31 指定的。

**不要進遊戲逐格掃描倉庫。** 格子座標交易站都有（`listing.stash` 的 `x`、`y`），讀交易站不用碰使用者的畫面。
使用者會等 10 分鐘才通知，所以也不用考慮「剛放進去、交易站還沒更新」的延遲（使用者 2026-12-31 指定）。

## 前提

- 來源倉庫頁是公開的、整頁標一個沒人會買的價格，頁名就是那個標價（例：`~price 999 divine`）。
  交易站查得到的只有公開且有標價的物品。這個做法的來由在 `poe-trade-query` 的 `common/purchase-verification.md`。
- 物品都是 1×1。`script/lister.py` 的格子探測和商人頁容量都是一件算一格。
- `setting.py` 的 `REALM`、`LEAGUE` 是要賣的那個聯盟，`.poesessid` 是有效的。
- 會對交易站發請求，**先讀 `poe-trade-query` 的 `common/rate-limits.md` 的必守規則**。腳本已經照做
  （動態節流、最低間隔、確認已登入、429 就結束），但請求預算要自己先算：

  | 步驟 | 請求數（2026-12-31 實測，124 件、12 種） |
  |---|---|
  | Step 1 | 搜尋 8 次、fetch 13 批 |
  | Step 2 | 每一種搜尋 1 次、fetch 3 批；共 12 次、36 批 |

  同一時間只跑一支會打交易站的程式。

## Step 1：讀出來源倉庫頁

```bash
cd .claude/skills/poe-merchant-listing/scripts
python stash_listings.py --tab "~price 999 divine"
```

- 帳號名稱由腳本從已登入的 my-account 頁面讀，只在記憶體裡用。**不要把帳號名稱寫進任何檔案或回覆。**
- 一次搜尋只回 50 筆（2026-12-30 起的實測；`poe-trade-query` 的 KB 寫 100，那是舊值）。腳本這樣撈齊：
  1. 用頁名裡的標價當篩選條件（`price` 的通貨設成同一種、`min` = `max`），只會搜到這一頁的東西。
  2. 依上架時間正排、倒排各搜一次（`sort: {"indexed": "asc"}`／`"desc"`），兩邊不重疊，合起來 100 筆。
  3. 還不夠就依物品等級對半切，每一半重複第 2 步。
- 腳本會核對撈到的筆數等於交易站回報的總數，對不上就不輸出。同一個物品等級超過 100 件時切不開，會報錯。
- 輸出在系統暫存目錄的 `poe-merchant-listing/listings.json`（`--work` 可改）。這是暫存檔，不進版控。

**座標一律用產生清單當下查到的。** 物品在倉庫裡被移動後，交易站那筆掛單的座標和 `indexed` 時間都會跟著更新；
拿稍早查的結果來用，就可能對到別的東西。`make_list.py` 會拒絕超過 30 分鐘的 `listings.json`。

## Step 2：查價格牆

```bash
python price_walls.py --kinds ../kinds/poe2_unique_tablets.json
```

- 只查倉庫頁裡有的種類；每一種印出前 30 筆標價，照交易站的排序，連續相同的合併（例：`3 chaos×16  4 chaos×5`）。
- 自己帳號掛在別頁的同種物品會標「自己 N」，判斷牆的時候要扣掉。
- 物品種類檔裡沒有的物品會列在 `[WARN]`，它們不會被查價、也進不了清單。要賣就先補種類（見下面）。
- 另外用 `poe-currency-price` 查當下的匯率（神聖石、混沌石對崇高石），定價和回報總額都要用。

## Step 3：定價，產生清單

把每一種的標價寫成 `prices.json`（放在工作目錄），再產生清單：

```json
{ "Freedom of Faith": "65 E", "The Grand Project": "1990 E", "Clear Skies": "skip" }
```

```bash
python make_list.py --kinds ../kinds/poe2_unique_tablets.json --prices <工作目錄>/prices.json --name tablets_20261231
```

- 通貨只有三種：`E` 崇高石、`D` 神聖石、`C` 混沌石。數量是正整數。不上架的種類寫 `"skip"`。
- 倉庫頁裡有的種類每一種都要寫到，漏掉會報錯。
- 輸出 `script/lister_lists/<名稱>.csv`（已在 `.gitignore`），由便宜到貴排。同名會覆蓋。
- 最後印出批次、總額和啟動指令。

### 定價規則

標價是我看牆之後決定的，使用者可以改。原則：

1. **貼著牆標。** 牆是同一個價位連續很多筆的那一段。標在牆的價位，或略低一點排到牆前面。
2. **零星的超低價不追。** 牆前面只有一兩筆的便宜貨很快會被買走，不要為了排第一而跟著降。
3. **手上件數多就別標在薄的價位。** 要賣幾十件時，以後面那道厚牆為準。
4. **注意排序用的不是實際匯率。** 交易站把不同通貨的標價換算後才排序，換算率和通貨交易所的實際匯率不同。
   2026-12-31 的實測：
   - 排序把 1 混沌石當成約 22.2–23.1 崇高石，實際匯率約 20.4。
   - 排序把 1 機會石當成約 7–8 崇高石，實際約 13–17。

   所以牆是用混沌石標的時候，用崇高石標「實際等值」的數量，會排在那道牆前面。
   **這兩個數字會變，每次都要重新看**：從 Step 2 的輸出找不同通貨交錯的位置（例如某筆崇高石標價夾在哪兩個混沌石價位之間），
   對照 `poe-currency-price` 的匯率，不要沿用上面的數字。
5. **牆的排序不可信時不要定價。** Step 2 標了「筆數撞到上限」的種類，要先縮小查詢再看。
6. 這些都是掛單價，不是成交價。回報時要講。

## 清單檔格式

規格以 `script/lister.py` 的檔頭註解和 `load_list()` 為準，這裡是摘要：

```
# 開頭是註解
col,row,price,currency,match
2,0,2,E,主宰領地&沙漠地圖
```

| 欄位 | 內容 |
|---|---|
| `col`、`row` | 倉庫頁的格子，0–11，左上角是 `0,0`；等於 `listing.stash` 的 `x`、`y` |
| `price` | 正整數 |
| `currency` | `E`／`D`／`C` |
| `match` | 選填。取物前腳本對那一格按 Ctrl+C，物品文字要包含這段字才會取；多段用 `&` 連接，全部都要有 |

- `match` 要用**客戶端語言**（使用者是繁中客戶端），交易站給的是英文，所以由物品種類檔對照過去。
- 腳本把同價位同通貨的排成一批，一批最多 40 件。
- `match` 是清單過期時的最後一道防線：格子裡換成別的東西，那一件會被跳過並寫進紀錄，不會上錯。

## 交付

給使用者這三樣，然後停下來：

1. **標價表**：每一種物品的件數、標價、當下牆的樣子（讓他判斷要不要改），以及全部賣掉的總額（崇高石與神聖石都寫）。
   物品名稱中文與英文並列。寫明查價時間。
2. **啟動指令**（`make_list.py` 最後印的那一行）：

   ```
   python script/lister.py script/lister_lists/<名稱>.csv
   ```

3. **執行前要確認的事**（每次都提，一行一件）：
   - 遊戲在最上層，倉庫開在來源那一頁，背包前 40 格是空的。
   - **輸入法在英數模式。** 中文輸入法開著時數字打不進數量欄，腳本會在第一件就中止。
   - 啟動後有 10 秒可以切回遊戲；執行中不要動滑鼠鍵盤。
   - 要改價直接改 CSV 的第三、四欄；想先試一批可以加 `--max-batches 1`。

倉庫頁裡沒進清單的東西（種類檔沒有的、不是 1×1 的、標成 skip 的）要在回覆裡講，不要默默略過。

## 物品種類檔（`kinds/*.json`）

一個檔案是一類物品，裡面每一筆 `kind` 定義「怎麼從交易站的資料認出它」「怎麼查它的價格」「遊戲裡叫什麼」：

| 欄位 | 用途 |
|---|---|
| `key` | 這一種的代號，`prices.json` 用它當鍵 |
| `name`／`type` | 交易站的物品名稱（傳奇）或基底名稱，至少要有一個 |
| `mod` | 選填。同名物品要再細分時，詞綴文字裡要出現的一段（例：`counts as a Forest Map`） |
| `rarity`、`uses`、`stat` | 選填。查價時加的條件：稀有度、碑牌剩餘使用次數的下限、一定要有的詞綴 id |
| `match` | 遊戲裡 Ctrl+C 文字會出現的字（客戶端語言），多段用 `&` |

- 有 `mod` 的種類要排在同名、沒有 `mod` 的種類前面。
- `stat` 的 id 一律從 `poe-trade-query/poe2/references/stats.tsv` 查，不要憑印象寫。
- `match` 的字要在遊戲裡確認過：對一件實物按 Ctrl+C，看文字裡實際的寫法。poe2db 的繁中名稱通常相同，但沒確認過的要標明。
- 價格會隨詞綴數值變的物品（稀有裝、數值差很多的傳奇）不適合這套「一種一個價」的做法，那種要一件一件定價。

現有：`poe2_unique_tablets.json`（9 種傳奇碑牌，主宰領地依地形拆成 6 種；2026-12-31 全部在遊戲內確認過名稱）。

## 全程由我執行

只在使用者明確這樣要求時才做。做的時候：

1. 照 Step 1–3 產生清單，並把標價表先給使用者看過（除非他說不用）。
2. 確認遊戲在最上層（腳本自己會檢查視窗標題，不是遊戲就中止）。我執行時滑鼠鍵盤會被接手，使用者那段時間不能操作電腦，也看不到我的回覆。
3. 用 `--delay 0` 啟動：`python script/lister.py <清單> --delay 0`。量大時先 `--max-batches 1` 跑一批看結果。
4. 腳本中止時不要重跑：先看它印的原因、`script/lister_logs/` 的紀錄，以及同名的 `_abort.png`（中止當下的整個螢幕）。
   留在背包裡的物品已經不在清單寫的座標上，處理方式在
   `script/lister_report/index.html` 的「中止與跳過的條件」。
5. 遇到問題或結束時，用使用者指定的通知管道告訴他（管道不寫在版控裡，在我的記憶 `discord-notify-endpoint`；沒有就問他）。
6. 跑完後可以重跑 Step 1 確認來源倉庫頁剩下什麼。商人頁上的掛單要過一陣子才會出現在交易站，沒有量過要多久。

## 相關檔案

- `script/lister.py`：上架腳本本身。清單格式、每一步的檢查都在裡面。
- `script/lister_report/index.html`：每一步怎麼判斷、用到哪些特徵圖、哪些情況會中止的圖文說明。
- `script/lister_logs/`：每次執行的上架紀錄（不進版控）。
- `poe-trade-query` 的 `common/rate-limits.md`、`common/tricks.md`：限流、POESESSID 失效時的處置。

## 紀錄

- **2026-12-31，座標過期。** 我拿 45 分鐘前查的座標去對遊戲畫面，其中兩格在那之後被使用者對調過。
  我誤以為是交易站的座標有錯，改成接手滑鼠逐格 Ctrl+C 掃描倉庫。使用者指出交易站本來就有座標；重查之後確認交易站是對的。
  之後一律在產生清單的當下查，並且不做遊戲內掃描。
- **2026-12-31，輸入法。** 測試時使用者的輸入法在中文模式，數量欄打不進數字。腳本的讀回檢查有擋下來。交付時要提醒。
- **2026-12-31，執行到一半中止。** 使用者第一次正式執行：124 件裡上架了 114 件（6 批，約 6.5 分鐘），
  第 6 批上架完、走回倉庫時找不到「倉庫」名牌而中止。沒有物品卡在背包。當時腳本只找一次、也沒存畫面，原因查不出來。
  之後腳本改成等 5 秒再找整個場景，並在中止時存截圖。使用者回報中止時，照這個順序處理：
  看紀錄檔最後一行的原因和 `_abort.png` → 重跑 Step 1 確認倉庫頁剩下什麼 → 只對剩下的重新查價、產生清單。不要拿舊清單重跑。
- **2026-12-31，賣得很快。** 測試時標在牆的價位或略低的便宜碑牌（2–4 崇高石），幾分鐘到一小時內就不在掛單上了。
  這是一次觀察，不代表貴的也一樣。
