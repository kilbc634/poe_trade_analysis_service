---
name: poe-wiki
description: Read the Path of Exile wikis (poewiki.net for POE1, poe2wiki.net for POE2) — the community's authoritative reference for game mechanics, item and gem details, and above all whether something still exists in the current league (drop-disabled / legacy / removed in which patch). Use whenever a task needs a mechanic confirmed ("does X stack with Y", "what exactly does this keyword do"), an item's or gem's source or availability checked, a list page read (tattoos, uniques, runegrafts…), or structured item data queried. The wiki's article pages refuse automated clients (bot protection), so do NOT WebFetch or open them in a browser — this skill reads the same content through the wiki's own API, which is open. NOT for prices (poe-trade-query), popularity/META (poe-ninja-builds) or damage maths (pob-operator); mod pools, tier ranges and spawn weights are read with the poedb-mods skill (poedb.tw is the authority for modifiers; for everything else poedb remains a normal second source to cross-check against).
allowed-tools: Bash(python:*) Bash(py:*) Read Grep
---

> **POE1**（`www.poewiki.net`）｜最後實測：**2026-11-13**（遊戲版本 3.30 準備期）
> **POE2**（`www.poe2wiki.net`）｜最後實測：**2026-12-08**（1.0.0 patch notes 發布當天）｜所有指令加 `--game poe2`，與 POE1 的差異見文末「POE2」一節

# 讀 Path of Exile Wiki（poewiki.net／poe2wiki.net）

poewiki 和 poedb 是玩家公認的兩個權威來源。機制怎麼運作、兩個效果會不會疊加、一件物品從哪裡來、**這一季還拿不拿得到**，wiki 通常寫得最清楚。

這個 skill 只有一支腳本 `wiki.py`（Python 3.8+，只用標準函式庫），全部走 wiki 的 MediaWiki API。

---

## 先知道這件事：文章頁讀不到，API 讀得到

| 存取方式 | 結果 |
|---|---|
| WebFetch，或帶瀏覽器 User-Agent 的 curl，抓 `/wiki/<頁面>` | 被防機器人保護（Anubis）攔下。**回的是 HTTP 200**，但內容是一頁約 7–8 KB 的驗證畫面，標題「Making sure you're not a bot!」，不是文章（2026-12-08 兩個 wiki 都實測如此） |
| playwright-cli 開同一個網址 | 一樣被攔（無頭瀏覽器的 User-Agent 帶 `HeadlessChrome`；2026-11 於 POE1 實測） |
| `/w/api.php?...` | **正常**，一般請求即可，不需要任何偽裝 |

Anubis 只驗證「自稱是瀏覽器」的請求，所以會中招的正是 WebFetch 和習慣性加上 Chrome User-Agent 的 curl。

所以：

- **不要**去抓 `/wiki/...` 的網址，也不要重試。看到「Making sure you're not a bot!」「Access Denied」「Anubis」「403」就是這回事；狀態碼是 200 不代表拿到了文章，要看內容。
- **不要**為了過關去改 User-Agent、換有視窗的瀏覽器或用隱身外掛。站方擋的是自動化瀏覽，API 才是它留給程式的入口。
- 用量保持在「一個人查資料」的程度：一次任務查幾頁到十幾頁。腳本內建每次請求間隔 2 秒（跨行程），不要自己另外開迴圈大量抓。

給使用者或報告引用來源時，仍然寫人看的網址 `https://www.poewiki.net/wiki/<頁面_名稱>`（POE2 是 `www.poe2wiki.net`；`page` 指令的輸出開頭會印出來）。

---

## 用法

腳本在這個 skill 的目錄裡：`.claude/skills/poe-wiki/wiki.py`。

```bash
python wiki.py search "Pearl of Tsoatha"            # 找頁面標題
python wiki.py sections "List of tattoos"           # 列出一頁的章節與編號
python wiki.py page "Battlemage"                    # 整頁轉成純文字（表格攤平成一列一行）
python wiki.py page "List of tattoos" --section 2   # 只讀某一節（編號來自 sections）
python wiki.py page "Battlemage" --wikitext         # 要原始 wikitext 時
python wiki.py item "Pearl of Tsoatha" "Unholy Accomplice"   # 這東西這一季還拿得到嗎
python wiki.py fields items                         # 某張資料表有哪些欄位
python wiki.py cargo --tables items --fields "items.name,items.removal_version" \
       --where 'items.class_id="Support Skill Gem" AND items.name LIKE "Awakened%" AND items.drop_enabled=1'
```

查 POE2 的 wiki 時加 `--game poe2`，其餘用法完全相同：

```bash
python wiki.py --game poe2 item "Headhunter" "Infernoclasp"
python wiki.py --game poe2 page "Twister" --section 4
```

`--game` 與 `--json`（印出 API 的原始回應）都放在子指令**之前**。不加 `--game` 就是 POE1。

`page` 預設把輸出截在 12,000 字元以免灌爆上下文；長頁面先 `sections` 再用 `--section` 讀需要的那一節，或 `--max 0` 取消截斷後導到檔案再搜尋。

---

## 最常用的三件事

### 1. 確認一件東西這一季拿不拿得到

```bash
python wiki.py item "Pearl of Tsoatha" "Awakened Elemental Focus Support" "Unholy Accomplice"
```

```
Pearl of Tsoatha  [Ring, unique]
    DROP DISABLED — legacy, only exists in permanent leagues (removed 3.30.0)
    released 3.29.0, removed 3.30.0
Awakened Elemental Focus Support  [Support Skill Gem, normal]
    DROP DISABLED — legacy, only exists in permanent leagues (removed 3.28.0)
Unholy Accomplice  [Belt, unique]
    obtainable (drop enabled)
    source: Can drop from Lycia, Herald of the Scourge in the Forbidden Sanctum, …
```

判讀：

- `obtainable (drop enabled)` → 現行版本會掉。`source` 那行是取得方式。
- `DROP DISABLED` → 絕版。只存在於永久聯盟（標準）的舊貨，**新賽季拿不到**。配裝、估價、推薦時都要當成不存在。
- `NOT IN GAME` → 資料裡有但遊戲內沒有（未實裝或活動限定）。
- 名稱要完全相符。輔助寶石的正式名稱以 ` Support` 結尾；打不對時腳本會列出相近的名稱。

**任何要建議別人使用的傳奇、寶石、刺青、特殊通貨，都先過這一步。** 「詞綴合法」不等於「東西拿得到」：poedb 的物品頁通常不標絕版，PoB 的資料庫也照樣收錄絕版物品。

### 2. 讀清單頁（哪些現存、哪些絕版）

清單頁（`List of tattoos`、`List of unique belts`…）通常分成三段：可掉落、`Drop-disabled`、活動限定。先看章節再讀：

```bash
python wiki.py sections "List of tattoos"     # 1. Tattoos / 2. Drop-disabled / 3. Event-only
python wiki.py page "List of tattoos" --section 2
```

要整批篩選時，直接查資料表比讀頁面省：

```bash
python wiki.py cargo --tables items --fields "items.name,items.drop_enabled,items.removal_version" \
       --where 'items.name LIKE "%Tattoo%" AND items.drop_enabled=0' --limit 100
```

### 3. 確認機制

```bash
python wiki.py search "Battlemage Spellblade"
python wiki.py page "Battlemage" --section 1
# → - Battlemage stacks with Spellblade Support.
```

機制頁的 `Mechanics`、`Interactions`、`Version history` 幾節最有料。答案在 wiki 上寫明時，就當成已查證，不必再標「未驗證」。

---

## 資料表（Cargo）速查

`cargo` 指令是對 wiki 背後的結構化資料下查詢，語法接近 SQL。常用的是 `items` 表：

| 欄位 | 內容 |
|---|---|
| `name`、`class_id`、`rarity_id` | 名稱、物品類別（`Ring`、`Belt`、`Support Skill Gem`、`StackableCurrency`…）、稀有度（`normal`／`unique`…） |
| `drop_enabled` | 1 = 現行會掉；0 = 絕版 |
| `is_in_game` | 0 = 遊戲內不存在 |
| `release_version`、`removal_version` | 哪一版加入、哪一版移除 |
| `drop_text`、`drop_areas`、`drop_monsters` | 取得方式 |
| `explicit_stat_text`、`implicit_stat_text`、`stat_text` | 詞綴文字，可以用 `LIKE "%關鍵字%"` 找「有某種效果的物品」 |

- 不確定欄位名時先 `python wiki.py fields <表名>`。查詢用了不存在的欄位，API 只會回一個沒有說明的內部錯誤（`MWException`），不會告訴你是哪一欄。
- 欄位在 `--fields`／`--where` 裡用底線（`items.drop_enabled`），回傳的鍵名卻是空格（`drop enabled`）。
- 同一件物品可能回傳重複的列（例如有多個版本的傳奇）；`item` 指令已經去重，自己下 `cargo` 時可加 `--group "items.name"`。
- 其他表：`tattoos`、`skill_gems`、`skill`、`passive_skills`、`mods`、`areas`…。跨表用 `--tables "items,tattoos" --join "items._pageID=tattoos._pageID"`。

---

## POE2（`--game poe2`）

六個指令在 `www.poe2wiki.net` 上都實測可用，`items` 表上面列的欄位在 POE2 也都同名存在，`item` 指令不用改就能判斷絕版。以下是和 POE1 不一樣、或 POE2 特別好用的地方。

### 查「改版前是什麼樣子」

每個技能、輔助寶石、傳奇物品的頁面都有 `Version history` 一節，逐版列出數值怎麼改。要評估一次改版的影響時，這是最直接的依據：

```bash
python wiki.py --game poe2 sections "Twister"            # 找到 Version history 的編號
python wiki.py --game poe2 page "Twister" --section 4
# 0.3.0 | Twister: Now deals 80-232% Attack Damage at Gem levels 1-20 (previously 72–190%).
```

每一版的完整 patch notes 也有自己的頁面，標題是 `Version <版本號>`（如 `Version 1.0.0`、`Version 0.5.0`），章節和官方原文一致，可以用 `--section` 只讀一段。

### 資料表

- 版本號是 `0.1.0` … `0.5.5`、`1.0.0`；`versions` 表有每一版的 `release_date`。
- POE2 只有 50 張表（POE1 有 109 張）。POE2 才有的：`liquid_emotions`、`augments`、`inherent_skills`、`atlas_maps`、`atlas_connections`。POE1 有而 POE2 沒有的包括 `tattoos`、`divination_cards`、`mastery_effects`、`crafting_bench_options`、`gem_levels`、`skill_quality`、`spawn_weights`，以及各聯盟機制專用的表。
- `skill_gems.gem_tier` 是寶石階級；`passive_skills.is_keystone=1` 可列出關鍵天賦。
- 表名與欄位名不要從 POE1 的經驗推，一律先 `fields <表名>`。

### 改版當天的資料會落後

2026-12-08（1.0.0 patch notes 發布當天）的實測：

- **新增的東西已經建檔**：`item "Hand of Weeping Black"` 回 `released 1.0.0`。
- **被移除的東西還沒更新**：1.0.0 寫明無法再取得的 `Brutus' Brain`、`Volatility`，當天仍顯示 `obtainable`。改版剛出的那幾天，「拿不拿得到」以官方 patch notes 為準。

這是兩個來源性質不同造成的：wiki 靠人編輯，本來就更新得慢；編年史（poe2db.tw）大多是官方情報與遊戲解包資料的原始呈現，資訊一出來幾乎馬上就有。所以**新版本的內容查 poe2db，改版前的狀態與逐版變化查 wiki**，兩邊正好互補。
- **頁面上的數值可能還是上一版**：對「查改版前」是好事，但引用前先看 `Version history` 最上面一列，確認頁面更新到哪一版。

### 其他

- wiki 是英文的。繁中的官方譯名查 poe2db.tw 的 `/tw/` 頁面。

---

## 注意事項

- **清單類頁面的內容是範本即時產生的。** `--wikitext` 只會看到 `{{Drop enabled base item table …}}` 這種範本呼叫，看不到物品；要用預設的渲染輸出。反過來，想知道一張清單是「依什麼條件」產生的，`--wikitext` 裡的 `where=` 就是答案，可以直接搬去 `cargo` 用。
- **wiki 更新比遊戲慢。** 剛開季或剛出 patch notes 時，當季的新內容可能還沒寫進去；新東西以官方 patch notes 和 poedb 為準。`removal_version` 等於即將上線的版本號時，代表「這一版起絕版」。
- **詞綴池、階級數值、製作權重**以 poedb.tw 為最高權威，wiki 不是最好的來源。查法見 `poedb-mods` skill（只有詞綴表要用瀏覽器讀；poedb 的其他頁面照常直接讀，並與 wiki 互相對照）。
- 輸出已去掉 wiki 在每個連結後面夾帶的物品提示框；如果看到一段文字後面黏著一大串重複的物品說明，是那個提示框沒被濾掉，改用 `--json` 看原始內容。
- 輸出也已去掉頁尾的導覽框（列出同類所有條目連結的那一大塊）。
- 腳本對外只會連 `www.poewiki.net/w/api.php` 與 `www.poe2wiki.net/w/api.php`，User-Agent 是固定的工具名稱，不帶任何使用者資訊。
