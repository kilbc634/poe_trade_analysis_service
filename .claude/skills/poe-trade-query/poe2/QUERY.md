> ⛔ **POE2 ONLY** ｜ 遊戲版本：**POE2 1.0 "Conquerors of Wraeclast"** ｜ 最後整理：**2026-12-18**（各條事實的日期見檔內逐條標註；標 2026-07 的是 0.5 實測，1.0 未重驗）
> 本檔（及整個 `poe2/` 目錄）的 stat id、category、欄位名、機制與行情**只適用 POE2**。
> 若 `setting.py` 的 `REALM=poe1`，立刻停止並改讀 `../poe1/`。不准跨 realm 類比或沿用任何 id。

# POE2 Trade — building search queries

Everything here was captured live from the POE2 trade site (`/trade2`, league from `setting.py`). It covers the three layers you need: **the query model**, **the API way** (preferred), and **the UI way** (when the user wants to see the page).

> Prereq: the site must be open & logged in — use the **`open-poe-trade`** skill first. Browser mechanics come from the **`playwright-cli`** skill. Realm-agnostic transport rules (Cloudflare/UA、撈池方法、交付格式) live in `../common/`. **限流與配速在 [`../common/rate-limits.md`](../common/rate-limits.md)，自己發請求之前必讀。**

## Recommended flow: build via API, show via UI

**Price-check tasks need no browser.** The search + fetch APIs work over plain HTTP (curl/httpx) with a full browser UA — anonymously too (response bodies are identical with/without the cookie). **But for any bulk job, send a logged-in `POESESSID` (default: read from `setting.py`)** — the reason, and how to pace the requests, are in [`../common/rate-limits.md`](../common/rate-limits.md). `gear_combo_optimizer.py` reads `setting.py`'s POESESSID by default and only runs anonymously with `--anon`. Open the browser (via open-poe-trade) only when the user wants to *see* the results page; a logged-in session also matters for actions: whisper/direct-buy (`POST /api/trade2/whisper`), the live-search websocket, and in-page purchase buttons.

The fastest reliable pattern — skip UI form-filling entirely:

1. Build the query JSON (schema below).
2. `POST /api/trade2/search/poe2/{league}` from **inside the page** (in-page `fetch` — already Cloudflare-cleared and carries cookies):
   ```bash
   playwright-cli --raw eval "(async()=>{const body=<QUERY_JSON>;const r=await fetch('/api/trade2/search/poe2/Conquerors%20of%20Wraeclast',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const j=await r.json();return JSON.stringify({status:r.status,id:j.id,total:j.total,error:j.error})})()"
   ```
   Returns `{id: <query_id>, result: [item hashes], total}`. On bad input you get `error.message` (e.g. unknown stat id) — fix and retry.

   No browser open? Plain HTTP works just as well — but the User-Agent must be a **full, realistic browser UA string**; a bare `Mozilla/5.0` gets a Cloudflare 403 (verified 2026-07). **Read the UA from `.poe_cookies.json` (`user_agent`) in the project root; do not type one in** — a UA that does not fit the session gets the POESESSID revoked (`../common/tricks.md` — "UA 紀律：絕對不要寫死 UA", which also covers a missing file). When the file exists, also send its cookies (same file — cookie cache):
   ```bash
   UA=$(python -c "import json;print(json.load(open('.poe_cookies.json',encoding='utf-8'))['user_agent'])")
   test -n "$UA" && curl -s -H "Content-Type: application/json" -A "$UA" \
     -X POST --data @query.json "https://www.pathofexile.com/api/trade2/search/poe2/Conquerors%20of%20Wraeclast"
   ```
3. To show the user: `playwright-cli goto "https://www.pathofexile.com/trade2/search/poe2/{league}/{query_id}"` — the UI loads with all filters filled in and results listed.
4. To read results programmatically: `GET /api/trade2/fetch/{hash1,hash2,...}?query={query_id}&realm=poe2` (≤10 hashes per call; see open-poe-trade for listing fields and whisper/hideout tokens; rate limits and pacing are in [`../common/rate-limits.md`](../common/rate-limits.md)).

To reverse-engineer an existing search: `GET /api/trade2/search/poe2/{league}/{query_id}?realm=poe2` returns its full `query` JSON (works even for other people's query_ids).

## Query JSON schema (verified working)

```jsonc
{
  "query": {
    "status": { "option": "securable" },      // securable = Instant Buyout (usual default)
    // Item identity — all optional:
    "term": "free text",                       // raw text search ("Custom Search")
    "name": "Temporalis",                      // unique item name (exact)
    "type": "Silk Robe",                       // base type (exact)
    // Stat filters — array of groups:
    "stats": [
      { "type": "and", "filters": [
        { "id": "explicit.stat_3299347043", "value": { "min": 100 }, "disabled": false },
        { "id": "pseudo.pseudo_total_resistance", "value": { "min": 80 } }
      ]}
    ],
    // Non-stat filters — six groups, each { "filters": { <field>: <value> } }:
    "filters": {
      "type_filters":      { "filters": { "category": { "option": "armour.chest" }, "rarity": { "option": "rare" },
                                          "ilvl": { "min": 75 }, "quality": { "min": 20 } } },
      "equipment_filters": { "filters": { "es": { "min": 300 }, "pdps": { "min": 400 } } },
      "req_filters":       { "filters": { "lvl": { "max": 60 } } },
      "map_filters":       { "filters": { "map_tier": { "min": 15 } } },      // "Endgame Filters" in UI
      "misc_filters":      { "filters": { "corrupted": { "option": "false" }, "gem_level": { "min": 19 } } },
      "trade_filters":     { "filters": { "price": { "option": "exalted", "min": 1, "max": 50 },
                                          "indexed": { "option": "1day" } } }
    }
  },
  "sort": { "price": "asc" }
}
```

Value shapes: min/max fields take `{"min": N}` / `{"max": N}` / both; dropdowns take `{"option": "<id>"}`; booleans are the strings `"true"` / `"false"`; omit a field (or pass option `null`-equivalent by omission) for "Any". `status.option`: `securable` (Instant Buyout) | `available` | `online` | `onlineleague` | `any`.

### Stat groups (`stats[].type`)

| type | UI name | meaning |
|---|---|---|
| `and` | And | every filter must match (the default group) |
| `not` | Not | none may match |
| `if` | If | doesn't filter; conditions other groups |
| `count` | Count | `value.min` of `{"type":"count","value":{"min":2},"filters":[...]}` = at least N of the listed stats match (classic "any 2 of these resists") |
| `weight` / `weight2` | Weighted Sum (v2) | each filter gets `value.weight`; sum of weight×statvalue is compared to the group min/max |

Each stat filter: `{"id": "<stat id>", "value": {"min", "max", "weight"?}, "disabled": false}`.

## Stat ids — how to find the right one

Format: `<group>.stat_<hash>` (e.g. `explicit.stat_3299347043`). **10 groups, 8234 entries total** (2026-07-28 重產後實數)：

| group | 條目數 | | group | 條目數 |
|---|--:|---|---|--:|
| `explicit` | 3097 | | `fractured` | 1223 |
| `crafted` | 1081 | | `enchant` | 1001 |
| `desecrated` | 755 | | `rune` | 564 |
| `implicit` | 182 | | `sanctum` | 164 |
| `skill` | 131 | | `pseudo` | 36 |

The same mod text exists once per group with a **different id** — searching `rune.…` only matches rune-socket mods, etc. For "this mod from any source", prefer **pseudo** when one exists.

「+# to Level of all X Skills」這類逐技能的詞綴走**共用 hash + `|技能編號` 後綴**：`explicit.stat_448592698|42`（Shockchain Arrow）等，共 244 條——grep 技能名找編號，別直接送不帶後綴的裸 id（那個不存在）。

**Lookup:** grep `references/stats.tsv` in this skill dir (columns: `group<TAB>id<TAB>text`, `#` = the number placeholder):

```bash
grep -i "maximum life" references/stats.tsv | grep -P "^(pseudo|explicit)"
```

⚠ **多行詞綴在 TSV 裡是字面 `\n`**（7159 筆）。POE2 有些詞綴原文含換行，例如 `explicit.stat_1013492127` = `Spells fire # additional Projectiles\nSpells fire Projectiles in a circle`。**比對整段文字時記得處理**；只比對其中一行的話直接用該行片段 grep 即可。

> 2026-07-28 重產過一次。舊版有 115 行斷行殘骸（一筆被拆成多行、尾巴變成無 id 的孤行），整段文字 grep 會漏抓——現在已修正，`awk -F'\t' 'NF!=3'` 回 0。重產規範見 [`references/README.md`](references/README.md)。

TSV 過期（新聯盟內容沒進來）時就重產——作法見 [`references/README.md`](references/README.md)。**建議走 localStorage**（`lscache-trade2stats`，不耗限流也不碰 Cloudflare）；備援才打 `/api/trade2/data/*`，那條走 Cloudflare，plain curl 只會拿到挑戰頁：

```bash
playwright-cli --raw eval "localStorage.getItem('lscache-trade2stats')" > stats_raw.json
# 注意：POE2 的 key 是 lscache-trade2*，不是 POE1 的 lscache-trade*；兩套同時存在同一個 origin
# 注意：in-page eval 的輸出是雙層編碼的 JSON 字串 → json.loads() 兩次
```

### Pseudo stats (use these for totals across mod sources)

POE2 的 pseudo 群組**總共只有 36 條**，全列在這裡（2026-07-28 對 `references/stats.tsv` 逐條核對過）：

- 抗性：`pseudo.pseudo_total_fire_resistance` / `_cold_` / `_lightning_` / `_chaos_resistance`、`pseudo_total_elemental_resistance`（三抗合計）、`pseudo_total_resistance`（含混抗合計）、`pseudo_total_all_elemental_resistances`（只算 "+#% to all"）、`pseudo_count_resistances`、`pseudo_count_elemental_resistances`（數「有幾種抗性」，不是加總）
- 屬性：`pseudo_total_strength` / `_dexterity` / `_intelligence` / `_all_attributes` / `_attributes`
- 資源與速度：`pseudo_total_life`、`pseudo_total_mana`、`pseudo_total_energy_shield`、`pseudo_increased_energy_shield`、`pseudo_increased_movement_speed`
- 詞綴計數 meta：`pseudo_number_of_prefix_mods` / `_suffix_mods` / `_affix_mods`、`_empty_prefix_mods` / `_empty_suffix_mods` / `_empty_affix_mods`、`_implicit_mods`、`_enchant_mods`、`_fractured_mods`、`_crafted_mods`、`_desecrated_mods` / `_desecrated_prefix_mods` / `_desecrated_suffix_mods`、`_unrevealed_mods` / `_unrevealed_prefix_mods` / `_unrevealed_suffix_mods`、`_uses_remaining`（Tablets）

⚠ 最後那條的完整 id 是 **`pseudo.pseudo_number_of_uses_remaining`**，不是 `pseudo.pseudo_uses_remaining`（本檔 2026-07-28 前記錯，會直接讓查詢報 unknown stat id）。所有計數類都帶 `number_of_` 中綴。

### Most-used explicit ids (POE2)

| stat text | id |
|---|---|
| # to maximum Life | `explicit.stat_3299347043` |
| # to maximum Mana | `explicit.stat_1050105434` |
| # to maximum Energy Shield | `explicit.stat_3489782002` |
| #% increased maximum Energy Shield | `explicit.stat_2482852589` |
| #% to Fire / Cold / Lightning / Chaos Res | `explicit.stat_3372524247` / `stat_4220027924` / `stat_1671376347` / `stat_2923486259` |
| #% to all Elemental Resistances | `explicit.stat_2901986750` |
| # to Strength / Dexterity / Intelligence | `explicit.stat_4080418644` / `stat_3261801346` / `stat_328541901` |
| # to all Attributes | `explicit.stat_1379411836` (also `stat_2897413282` — two ids exist; test or use pseudo) |
| #% increased Movement Speed | `explicit.stat_2250533757` |
| #% increased Rarity of Items found | `explicit.stat_3917489142` |
| # to Spirit | `explicit.stat_3981240776` (amulet/chest; `stat_2704225257` on sceptres) |
| # to Level of all Skills | `explicit.stat_4283407333` |
| # to Level of all Minion / Spell / Melee / Projectile Skills | `stat_2162097452` / `stat_124131830` / `stat_9187492` / `stat_1202301673` |
| #% increased Attack Speed / Cast Speed | `explicit.stat_681332047` / `stat_2891184298` |
| #% increased Critical Hit Chance / Crit Damage Bonus | `explicit.stat_587431675` / `stat_3556824919` |
| #% increased Physical / Spell Damage | `explicit.stat_1509134228` / `stat_2974417149` |
| #% increased Elemental Damage with Attacks | `explicit.stat_387439868` |
| Adds # to # Physical / Fire / Cold / Lightning Damage | `stat_1940865751` / `stat_709508406` / `stat_1037193709` / `stat_3336890334` |
| # to Accuracy Rating | `explicit.stat_803737631` |
| Leech #% of Physical Attack Damage as Life | `explicit.stat_2557965901` |
| # Life Regeneration per second | `explicit.stat_3325883026` |
| #% increased Armour / Evasion | `explicit.stat_2866361420` / `stat_2106365538` |

Per-skill "+# to Level of all X Skills" use a shared hash with a suffix: `explicit.stat_448592698|<skill_number>` (grep stats.tsv for the skill name).

## Non-stat filter fields (complete)

`type_filters`: `category` (option — see below), `rarity` (option: `normal|magic|rare|unique|uniquefoil|nonunique`), `ilvl`, `quality` (min/max).

`equipment_filters` (all min/max): `damage`, `aps`, `crit`, `dps`, `pdps`, `edps`, `reload_time`, `ar`, `ev`, `es`, `ward` (Runic Ward), `block`, `spirit`, `rune_sockets` (Augmentable Sockets), `total_augment_sockets` (Total Augment Sockets — 含 Socket-Bound Augments 佔的孔；1.0 新增). Defence values include base+local mods+max quality.

`req_filters` (min/max): `lvl`, `str`, `dex`, `int`.

`map_filters` = UI "Endgame Filters" (min/max): `map_tier`, `map_packsize`, `map_magic_monsters` (Monster Effectiveness), `map_iir`, `map_rare_monsters` (Monster Rarity), `map_revives`, `map_bonus` (Waystone Drop Chance); option: `ultimatum_hint` (`Victorious|Cowardly|Deadly`).

`map_gold`、`map_experience` 在 0.5 有，**1.0 的篩選定義已移除**（2026-12-18 比對 `/api/trade2/data/filters`）。API 仍然收這兩個欄位：送 `{"min":1}` 回 `200`、沒有錯誤，但 **total 是 0**；亂填的欄位名則回 `400 "Invalid filter: <name>"`（2026-12-18 實測）。所以**帶上它們不會報錯，只會安靜地把結果清空**。1.0 不要用，從舊查詢 JSON 搬過來時要記得拿掉。

`misc_filters`: min/max `gem_level`, `gem_sockets`, `area_level`, `stack_size`, `sanctum_gold` (Barya Sacred Water), `unidentified_tier`; true/false options: `identified`, `fractured_item`, `corrupted`, `sanctified`, `twice_corrupted`, `mutated` (Cultivated Vaal Unique), `veiled` (Unrevealed), `desecrated`, `crafted`, `foreseeing`, `mirrored`.

`trade_filters`: `account` (`{"input": "name"}`), `collapse` (option `"true"`), `indexed` (Listed within: `1hour|3hours|12hours|1day|3days|1week|2weeks|1month|2months`), `sale_type` (default omitted = Buyout/Fixed; `any|priced_with_info|unpriced`), `fee` (Gold Fee, min/max), `price` (min/max + option currency: omit = Exalted-equivalent, or `exalted_divine|exalted|divine|chaos|regal|vaal|alch|annul|aug|transmute|mirror`). Price semantics differ by mode: **option omitted** = the server converts every listing's price (any currency) to exalted-equivalent via internal exchange rates, then compares — use for "budget ≤ N ex" questions; **option set** = matches only listings literally priced in that currency, compared by that currency's amount (verified: `{"option":"divine","min":160,"max":170}` counts only divine-priced listings; an equivalent-mode `max` excludes items whose converted value exceeds it).

### Item categories (`type_filters.category.option`)

Weapons: `weapon` (any), `weapon.onemelee`, `.unarmed`, `.claw`, `.dagger`, `.onesword`, `.oneaxe`, `.onemace`, `.spear`, `.flail`, `.twomelee`, `.twosword`, `.twoaxe`, `.twomace`, `.warstaff` (Quarterstaff), `.talisman`, `.ranged`, `.bow`, `.crossbow`, `.caster`, `.wand`, `.sceptre`, `.staff`, `.rod`, `.trap`（1.0 新增）.
Armour: `armour` (any), `armour.helmet`, `.chest`, `.gloves`, `.boots`, `.quiver`, `.shield` (Any Shield), `.towershield`, `.targe`, `.crestshield`（三種盾子類 1.0 新增）, `.focus`, `.buckler`.
Accessories: `accessory`, `accessory.amulet`, `.belt`, `.ring`.
Gems: `gem`, `gem.activegem`, `.supportgem`, `.metagem`. Jewels: `jewel`. Flasks: `flask`, `flask.life`, `.mana`, `.charm`.
Endgame: `map` (any), `map.waystone`, `.fragment`, `.logbook`, `.breachstone`, `.barya`, `.bosskey` (Pinnacle Key), `.ultimatum`, `.tablet`.
Other: `card` (Divination Card), `sanctum.relic`, `currency`, `currency.omen`, `.socketable`, `.rune`, `.soulcore`, `.idol`.

**⚠ `wombgift` 是有效分類，但 UI 下拉裡沒有**（2026-07-28 實測）。`lscache-trade2filters` 的 category 下拉在 0.5 有 63 個可選值、1.0 有 67 個（上面全列了），不含 `wombgift`；**但 API 收**：送 `{"category":{"option":"wombgift"}}` 回 `200`，fetch 回來確認撈到的真的是 Wombgift（Signet / Ornate 等），亂填的 `zzznotacategory` 則回 `400 "Unknown category"`。item 資料那邊也確實有這個群組（`lscache-trade2items` 的 `wombgift`，label "Wombgift"，5 個基底）。1.0 重驗（2026-12-18）：items 資料裡仍有這個群組，下拉仍然沒有；API 仍然收，回 `200`，fetch 前 10 筆全是 `Signet Wombgift`，確實有過濾；`zzznotacategory` 照樣回 `400 "Unknown category"`。

教訓：**category option 的權威來源是 API 的接受度，不是下拉清單**——下拉會漏。要找可能的漏網分類，比對 `items.tsv` 的 category 欄與下拉清單的差集，再一個個送去 API 試。

### Item names / base types

Exact `name` (uniques) and `type` (bases) values: grep `references/items.tsv` (columns: `category<TAB>name<TAB>type<TAB>flags`; uniques have both name+type, bases only type). Bulk-exchange currency ids: `references/static.tsv`.

## Driving the UI instead (when asked to operate the page)

Layout: one **"Search Items..."** box on top; left column = six collapsible filter groups; right column = **Stat Filters**; bottom **Search** / **Clear** / **Hide Filters** buttons. Group headers toggle collapse — Type Filters starts open, the rest start collapsed (click the header text to expand before interacting).

- **Item name/base**: `fill` the "Search Items..." textbox → an autocomplete list appears grouped by category, first entry is always `"<text>" Custom Search` (raw term). Click a suggestion (e.g. **Temporalis** / Silk Robe sets name+type), or press Enter for term search.
- **Dropdown fields** (Item Category, Rarity, booleans, Listed, currency…): they are textboxes — click to open the option list, then click the option.
- **min/max fields**: two spinbuttons side by side (first=MIN, second=MAX); `fill` them directly.
- **Add a stat filter**: `fill` the **"+ Add Stat Filter"** textbox with mod text → autocomplete grouped by stat type (Pseudo, Explicit, …) → click the entry. A row appears with the mod name + min/max spinbuttons.
- **Stat group type**: the default group is **And**. Click **"+ Add Stat Group"** to add a group of another type: And / Not / If / Count / Weighted Sum / Weighted Sum v2. Count groups get an extra min box (the "at least N" count).
- **Run it**: click **Search**. The URL becomes `…/search/poe2/{league}/{query_id}` — grab the query_id from it. **Clear** resets the form.
- Snapshot after each step; refs churn as rows are added.

## Result rows (what you see / what it means)

Each listing shows price, seller, listed-age; "Instant Buyout"-eligible rows have a direct buy flow, others a whisper button. Sorting: click column headers, or set `sort` in the API body (`{"price":"asc"}` is the norm). In fetched API results `"gone": true` = already sold. Default page = first 10 hashes; UI lazy-loads more (API: fetch in batches of ≤10).

## Knowledge base (`knowledge/` — retrieve on demand, don't preload)

`poe2/knowledge/` accumulates POE2 experience-type facts that raw API data can't tell you — mod slot availability, market price wisdom, API/parsing quirks. It grows over many sessions, so **don't read it all**: grep `knowledge/INDEX.md` (and `../common/INDEX.md`) with keywords from the user's request — try both 中文 and English terms — and read only the file(s) that hit. **Never grep `../poe1/`.**

Consult it **before building a query** whenever the request involves a specific mod+slot combination or a "how much is X worth" judgement; if the KB says a combo is impossible (e.g. Spirit on gloves), tell the user instead of running a doomed search.

When the user teaches a new fact, decide the home first: **游戏知识 (mod/slot/機制/行情/欄位名/解析格式) → `poe2/knowledge/`；傳輸層或與遊戲無關的方法 (CF/限流/撈池法/交付格式) → `../common/`。** 拿不準就放 realm 目錄（放錯到 common 會污染 POE1，放錯到 poe2 只是重複一次）。Then verify any stat ids against `references/stats.tsv` and add a bilingual keyword line to the matching `INDEX.md`.

## Gotchas

- `/api/trade2/data/*` (stats/items/static/filters/leagues) sits behind Cloudflare. 2026-07 a plain curl got the HTML challenge; **2026-12-18 plain HTTP with the full UA from `.poe_cookies.json` (+ its cookies, then 5 months stale) got `200` on all five** — so try plain HTTP first, fall back to in-page fetch if you get the challenge. The search/fetch APIs (`/api/trade2/search`, `/fetch`) work fine with plain HTTP + POESESSID.
- In-page `eval` fetch output is a **double-encoded** JSON string — decode twice.
- Some mod texts map to **multiple ids** (e.g. "# to all Attributes", "# to Spirit" differ by item class). If a search errors or misses, try the sibling id or the pseudo stat.
- Filter group key is `map_filters` in JSON even though the UI calls it "Endgame Filters".
- Search totals cap at **100000** (2026-12-30; the cap was 10000 until 2026-12-27), and a capped response also carries `inexact: true`. **When `total` is at the cap or `inexact` is present, the price sort is not the true cheapest** — the server sorts only part of the matches. Narrow (price cap, halve until neither sign remains) before reading a price: `../common/tricks.md` → "結果筆數撞到上限時，價格排序不可信".
- League name in the URL path must be URL-encoded (`Conquerors%20of%20Wraeclast`); read the current league from `setting.py`（範例裡的聯盟名會過時，以 `setting.py` 為準）.
- `references/*.tsv` are a snapshot of **POE2 1.0 "Conquerors of Wraeclast"**, 由 `/api/trade2/data/*` 產出、**2026-12-18 重產**（stats 9463／items 4381 含 846 唯一裝／static 673）。上一版是 0.5 "Runes of Aldur"（2026-07-28）：1.0 有 121 個 stat id 消失、315 條原文改寫，**同一效果可能換了新 id**（例：ES→Stun Threshold、Culling Strike、Overkill），從舊筆記抄來的 id 先對 `stats.tsv` 驗過再用。重產作法與硬性格式規範見 [`references/README.md`](references/README.md)；產完記得 bump 本檔檔頭的版本與日期。
- More POE2-specific API/parsing quirks (defence-at-max-quality, fetch mod formats, exalted-equivalent price cap divergence): `knowledge/api-quirks.md`.
