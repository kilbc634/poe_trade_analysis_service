> ⛔ **POE1 ONLY**｜聯盟：**Covens**（3.30）｜實測：**2026-11-20～28**
> 若 `REALM=poe2`，停止並改讀 `../../poe2/`。stat id 一律以 `../references/stats.tsv` 為準，這裡只記「怎麼組」。

# 查詢寫法與回傳欄位的實測筆記

組一整套流派的採買清單時用到、之前沒記過的寫法。每一條都實際送出過。

## 傳奇

- **多基底的傳奇只給 `name`、不給 `type` 也能查**（Precursor's Emblem 有五種戒指基底）。要鎖基底再加 `type`。
- **變異（Foulborn）詞綴就是 `explicit.` 群組的 stat**，直接放進 `and` 群組即可篩出帶特定變異詞的版本；
  另有 `misc_filters.mutated`。回傳的名稱會帶 `Foulborn` 前綴，查詢的 `name` 仍用原名。
- **瓦詞用 `implicit.` 群組**（例：手套的 `+# to Maximum Frenzy Charges`、胸甲的 `+# to Level of Socketed Duration Gems`）。
- **神殿腰帶 Screams of the Desiccated 的各種神殿是各自一個 `explicit.` stat**。
  3.30 把詞綴文字改成「Players have … Shrine Buff」，`stats.tsv` 裡舊文字「You have …」對應的 id 仍然有效。
- **六連**：`socket_filters.links.min = 6`；只要插槽數用 `sockets.min`。
- **寶石**：`type` 用寶石全名（輔助寶石要含 ` Support`），等級與品質在 `misc_filters.gem_level`／`quality`。
  變體寶石（例：Frenzy of Onslaught）用 `term` 查得到。

## 星團珠寶

```jsonc
{ "filters": { "type_filters": { "filters": { "category": { "option": "jewel.cluster" } } } },
  "stats": [ { "type": "and", "filters": [
      { "id": "enchant.stat_3948993189", "value": { "option": 1 } },   // 小天賦種類：option 是 stats.tsv 裡「id|N」的 N
      { "id": "enchant.stat_3086156145", "value": { "max": 8 } },      // 天賦數
      { "id": "explicit.stat_…（1 Added Passive Skill is X）" } ] } ] }
```

- 小天賦種類的 id 在 `stats.tsv` 寫成 `enchant.stat_3948993189|1` 這種形式，查詢時拆成 `id` 與 `value.option`。
- 要「三顆大點裡至少兩顆」用 `count` 群組。
- **大點的排位由資料裡的排序值決定**（見 `pob-operator` 的 cluster-jewels.md）。要卡位就得指定第三顆是哪一個，
  不能只搜前兩顆：同樣帶兩顆目標大點的星團，第三顆不同，價格可以差二十倍，能不能卡位也不同。

## 稀有珠寶的抗性

- **`pseudo.pseudo_total_fire_resistance` 這類分項 pseudo 對 `jewel.base` 回 0 筆**（三項各 ≥15 也是 0）。原因沒有查，可能是寫法問題。
- 可行的寫法是 **`weight` 群組直接用 explicit 的抗性 stat**：全抗權重 3、雙抗權重 2、單抗權重 1，門檻設總點數。
- 稀有珠寶最多兩條抗性後綴，另外兩條可以是傷害詞綴；這種珠寶 1–15c 就有，是補抗性最便宜的部位。
- 珠寶的 `raw` 交給 PoB 前要確認基底名解析得出來（有少數回傳的基底 PoB 不認得）。

## 回傳欄位

- **催化劑品質在 `item.properties`**，名稱是 `Quality (Attack Modifiers)`、`Quality (Life and Mana Modifiers)` 等。
  詞綴的數值**已經含這個品質**。要模擬「買回來上催化劑」時，先排除已有品質的掛單。
  實測一池 495 顆命中戒指裡 34 顆已帶品質，而且因為數值看起來高，排序會排在前面。
- **3.30 的詞綴文字帶標記**，例如 `+17% to [PlayerItemRarity|Item Rarity]`、`[affliction_notable_x|Name]`。
  交給 PoB 或顯示前用 `\[[^\]|]+\|([^\]]+)\]` 取右半邊。
- **Doedre's Elixir 這類範圍詞綴，每件的數值是固定的**（例：`Gain 3 Frenzy Charges on use`），可以直接用 stat 的 `min` 篩。

## 取樣

- 價格遞增只抓前 N 筆會全部落在最便宜的一端（實測一池 30 筆全是 1c）。
  要看得到整條價格階梯，從回傳的 100 個 hash 裡**取前半便宜的＋後段等距取樣**。
- 能不能同時跑兩支會打交易站的程式：見 [`../../common/rate-limits.md`](../../common/rate-limits.md) 必守規則第 5 條。

## 補充（2026-11-27～28）

### 珠寶

- **軍團珠寶的種子**：`explicit.pseudo_timeless_jewel_caspiro`（各征服者一個 id），`value.min = max = 種子`。
  要一次問很多顆種子在不在架，把它們放進同一個 `count` 群組（`min: 1`），每個 filter 一顆種子；
  一個查詢放 35 顆實測可行。回傳的詞綴文字裡有種子數字，本地再對回去。
  **好種子要自己算出來再拿去問市場**，不是從掛單裡挑（見 `poe-build-upgrade` 的 pitfalls 第 22 條）。
- **Impossible Escape 指定核心**：`explicit.stat_2422708892`，`value.option` 是核心的節點編號（`stats.tsv` 裡寫成 `id|編號`）。
- **Forbidden Flesh／Flame 指定昇華**：同樣是 `id|節點編號`。注意兩顆的 stat 是交叉的：
  Flesh 上的詞綴文字寫「…matching modifier on Forbidden Flame」。兩顆價格可以差十幾倍，要分開查。
- **`stats.tsv` 沒有的變體用排除法**：Sublime Vision 的 Grace 版在表裡找不到 id，
  改用 `not` 群組把其他 16 種「Aura Skills other than X are Disabled」全部排除。
- 珠寶買來之後能不能生效還要看插在哪種槽（原生／星團），那是遊戲規則，見 `pob-operator` 的 api.md。

### 3.30 臟器（Viscera）

- 臟器的基底名不在 `items.tsv`，`type` 會回 `Unknown item base type`；**用 `term` 搜名稱**。
- 詞綴在 `implicit.` 群組。要某個 id 時，抓一筆該臟器回來讀 `item.extended.hashes.implicit`。
- Coven Queen's Crown 帶 2–3 條別的臟器的詞綴：`term` 搜名稱，加一個 `count` 群組放想要的 implicit id。
  全站一萬多筆，不加條件看不出東西。

### Tincture

- 掛單上的數值是**顯示值**，已乘過 `(1 + 效果%) × (1 + 品質%)`。比較不同掛單要先除回基底值，
  品質在 `item.properties` 的 `Quality`；用 stat 的 `min` 篩選時也要用放大後的數字。
- 頂階後綴要物品等級 85（`misc_filters.ilvl`）。相關 id：`explicit.stat_605218169`（近戰武器暴擊加成）、
  `explicit.stat_2038105340`（近戰武器攻速）、效果前綴是 `explicit.stat_2448920197` 或 `explicit.stat_3529940209`（兩個都放進 `count`）。

### 其他

- **法術壓制**有兩個 explicit id（`stat_3680664274`、`stat_492027537`），放進 `count` 群組兩個都收。
- **鎖定賣家的連結**：在原查詢加 `filters.trade_filters.filters.account.input = "帳號#1234"` 再搜一次，用回傳的查詢 id 組網址。
  每件多一次搜尋，次數要算進這次工作的請求預算（[`../../common/rate-limits.md`](../../common/rate-limits.md)）。
- 用標頭判斷有沒有登入時，`/api/trade/data/stats` 這類資料端點是例外：見 [`../../common/rate-limits.md`](../../common/rate-limits.md) 必守規則第 1 條。
- **價格會在幾小時內變**：規劃時 99 div 的戒指到給連結時已經賣掉，剩 115 div。交付連結前一律重查。
