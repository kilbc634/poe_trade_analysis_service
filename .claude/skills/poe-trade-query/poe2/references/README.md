> ⛔ **POE2 ONLY** — 這個目錄放 POE2 的資料快照。**不得放入任何 POE1 資料。**

# POE2 reference TSVs

**已產出（2026-12-18 重產，POE2 1.0 聯盟 Conquerors of Wraeclast，來源為 `/api/trade2/data/*` 的 plain HTTP 回應）：**

| 檔名 | 欄位 | 筆數 |
|---|---|--:|
| `stats.tsv` | `group<TAB>id<TAB>text`（`#` = 數值佔位符） | 9463 |
| `items.tsv` | `category<TAB>name<TAB>type<TAB>flags`（唯一裝有 name 且 flags 為 `FLAG:unique`，基底只有 type） | 4381（含 846 唯一裝） |
| `static.tsv` | `群組<TAB>id<TAB>名稱` | 673 |

`static.tsv` 的群組欄放的是**群組 label**（`Abyssal Bones`、`Uncut Gems`，含空格），與 POE1 那份一致；2026-07-28 之前放的是群組 id（`Abyss`、`UncutGems`），舊 grep pattern 要跟著改。另外裡面有 26 筆 `id == "sep"` 的分隔列（0.5 時 27 筆；POE1 有 23 筆），是站台資料自帶的 UI 分隔符，查通貨時記得濾掉。

1.0 的 static 資料裡 `LineageSupportGems`（Lineage Support Gems）與 `Misc` 兩個群組**仍存在但是空的**，所以 `static.tsv` 不再有這兩個群組的列；要找傳承輔助寶石改查 `items.tsv` 的 `gem` 類。

**1.0 重產時（2026-12-18）的版本差異**，給還留著 0.5 筆記的人對照：stats 新增 1350／消失 121／原文改寫 315 個 id（同一效果換新 id 的例子：`Gain additional Stun Threshold equal to #% of maximum Energy Shield` → `Add #% of maximum Energy Shield to your Stun Threshold`；Culling Strike、Overkill 亦同）；items +614／−113；static +42／−148（消失的主要是 0.5 聯盟的 `legacy-of-*`）。

## ⚠ 一列一筆是硬性前提

這些表是逐行 grep 的，所以**一筆資料永遠只能佔一行**。POE2 有不少詞綴原文含換行（1.0 重產時 129 筆）（例如 `explicit.stat_1013492127` = `Spells fire # additional Projectiles\nSpells fire Projectiles in a circle`），產檔時一律把換行轉義成字面 `\n`、tab 轉成 `\t`。

**這條規範是補寫的：** 初版 POE2 表沒做轉義，留下 **115 行斷行殘骸**（一筆被拆成多行，尾巴變成只有 1 欄、沒有 id 的孤行），用整段文字 grep 會漏抓。2026-07-28 重產修正。重產完務必跑這兩個 assert：

```bash
awk -F'\t' 'NF!=3' stats.tsv | wc -l   # 必須是 0（items.tsv 用 NF!=4）
# 以及在產檔腳本裡 assert：檔案行數 == 記錄筆數
```

## 取得資料：讀 localStorage（建議）

交易頁載入後會把全部參考資料快取在 localStorage，**不必打任何 API、不耗限流配額、也繞過 Cloudflare**。

> **⚠ POE2 的 key 前綴是 `lscache-trade2*`，POE1 是 `lscache-trade*`。** 同一個 origin 底下**兩套並存**（開過 POE1 交易頁就會有 `lscache-tradestats`），拿錯前綴會安靜地產出另一款遊戲的表。

| localStorage key | 內容 |
|---|---|
| `lscache-trade2stats` | 完整 stat 清單（`[{id, label, entries:[{id, text, type}]}]`） |
| `lscache-trade2items` | 唯一裝／基底（`entries` 有 `name`／`type`／`flags.unique`） |
| `lscache-trade2data` | 通貨等靜態資料 |
| `lscache-trade2filters` | 篩選定義（各下拉的 option 清單） |

每個 key 都有對應的 `<key>-cacheexpiration`（Unix 秒）。用 `open-poe-trade` 開好 POE2 交易頁後：

```bash
playwright-cli --raw eval "localStorage.getItem('lscache-trade2stats')" > stats_raw.json
# 注意：in-page eval 的輸出是雙層編碼的 JSON 字串 → json.loads() 兩次
```

**備援：打 `/api/trade2/data/*` 端點。** 這條走 Cloudflare，plain curl 會拿到挑戰頁，必須在已開啟的頁面內 fetch：

```bash
playwright-cli --raw eval "(async()=>{const r=await fetch('/api/trade2/data/stats');return JSON.stringify(await r.json())})()" > stats_raw.json
```

## 下拉清單不等於 API 接受度

`lscache-trade2filters` 的 category 下拉只有 63 個可選值，但 API 還吃至少一個不在清單上的分類（`wombgift`，2026-07-28 實測 200 且確實有過濾）。**要補完 option 清單，拿 `items.tsv` 的 category 欄去跟下拉取差集，再逐一送 API 試**（無效值回 `400 "Unknown category"`，分得出來）。細節見 [`../QUERY.md`](../QUERY.md)。

產生後，在 [`../QUERY.md`](../QUERY.md) 的檔頭橫幅填上擷取當下的**遊戲版本 / 聯盟 / 日期**。
