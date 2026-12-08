> **POE2**（`/poe2/builds`）｜聯盟基準：**Forbidden Rites**（0.5.5，已結束）｜最後實測：**2026-12-08**
> 這份只記 POE2 與 POE1 不同、或在 POE2 重新驗證過的事。操作上的坑（Loading 空殼、ref 失效、React 不吃 DOM click、一律 `--headed`）兩邊相同，見 [`gotchas.md`](gotchas.md)。

# POE2 的 poe.ninja builds

## 1. 路徑與聯盟 slug

- `/poe2/builds` 聯盟選單、`/poe2/builds/{league}` 主頁、`/poe2/builds/{league}/character/{account}-{disc}/{charname}` 角色頁，結構和 POE1 一樣。
- slug 是聯盟名去空格小寫再加後綴：`forbiddenrites`／`forbiddenriteshc`／`forbiddenritesssf`／`forbiddenriteshcssf`，`runesofaldur` 同理；另有 `standard`、`streamers`、私人聯盟 `pl{數字}`。沒有 Ruthless 版本。
- 2026-12-08 選單上的挑戰聯盟：Forbidden Rites（124,083 人，最近一季）與 Runes of Aldur（124,118 人），都標示已結束。**1.0 的 Conquerors of Wraeclast 還沒出現在選單裡**，開季後 slug 依規則推測是 `conquerorsofwraeclast`，用之前先從選單確認。

## 2. 篩選只有 8 組，參數名見 `references/poe2/filters.tsv`

`items`、`skills`、`spiritgems`、`traits`、`keypassives`、`allskills`、`anointed`、`weaponmode`，加上左欄的 `class`。

- **`allskills` 不是 `allgems`。** 從 POE1 帶過來最容易錯的一個。
- **`keypassives` 在 POE2 同時涵蓋關鍵天賦與昇華天賦。** 面板預設前 12 名幾乎全是昇華天賦（Essence of Virtue 31%、Advanced Thaumaturgy 31%…），要看關鍵天賦得把面板內的下拉切到 `Keystone`（Chaos Inoculation 22%、Mind Over Matter 16%、Pain Attunement 13%、Dance with Death 12%…）。
- **`traits` 是「主技能的性質」，一個角色可以同時算進互斥的兩邊。** 全體是 Crit 71%、No Crit 68%，加起來超過 100%，因為一個角色有多個主技能，各自算。所以「71% 的角色主技能走暴擊」的正確讀法是「71% 的角色至少有一個主技能走暴擊」。
- **`class` 填基礎職業只會篩到沒昇華的角色**：`?class=Ranger` 只有 4 人。要看整個遊俠系得把昇華全列出來（`class` 是 OR）。

## 3. 語法規則與 POE1 完全相同（2026-12-08 以 Forbidden Rites 複驗）

| 規則 | 實測 |
|---|---|
| `class` 多值是 OR | Deadeye 7,681 ＋ Gemling Legionnaire 38,727 = `?class=Deadeye,Gemling+Legionnaire` **46,408**（加總精確吻合） |
| 其他多值是 AND | `?skills=Herald+of+Ice,Frost+Bomb` → **102**（Herald of Ice 單獨是 22,246；Frost Bomb 在面板上佔 17%） |
| `!` 排除 | `?skills=!Herald+of+Ice` → **101,837**（= 124,083 − 22,246，剛好） |
| 數值範圍 | `min-level`／`max-level`、`min-life`、`max-energyshield`、`min-ehp`、`min-dps` 都有效 |
| `columns`、`sort` | `?min-level=95&columns=character,level,dps,ehp&sort=dps` 表頭變成 Name／Level／DPS／EHP 並依 DPS 排序 |
| `heatmap=true` | 可深連結 |

## 4. 面板內有三個下拉，都不寫入 URL、切換也不發請求

| 面板 | 選項 |
|---|---|
| Items 的部位 | All／Amulet／Belt／Body Armour／Boots／Buckler／Charm／Flask／Focus／Gloves／Helmet／Jewel／Quiver／Ring／Shield／Vaal Body Part／Weapon |
| Main Skill Traits | All／Crit／Damage Type／Delivery |
| Passives | All／Ascendancy／Keystone |

和 POE1 的部位下拉一樣是原生 `<select>`，在 `run-code` 裡用 `selectOption({label: 'Weapon'})`。切六次、讀六次面板，`search` 請求數沒有增加——一個群體把各部位、各分類掃完仍只算一次查詢。

## 5. 時光機

`timemachine` 的值：空＝最新；`week-1`…`week-13`；`day-1`…`day-6`；`hour-3`／`hour-6`／`hour-12`／`hour-18`。週數隨聯盟長度而定（Forbidden Rites 有 13 週）。`week-1` 是 90,585 人、`hour-3` 是 22,506 人。

**頁面上沒有 `type`（經驗榜／深度榜）的切換**，POE1 的 `type=depthsolo` 在這裡沒有對應。

## 6. 背後的請求路徑和 POE1 不同

```
GET /api/protected/poe2/builds/{snapshotId}/search?class=…&overview=forbidden-rites
GET /api/lookup/poe2/builds/dictionary/{sha1}
```

- 路徑裡直接寫著 `protected`。SKILL.md「負載與分寸」那一節的規範原樣適用：以人的節奏用網站，不要把這支端點當自己的後端。
- `overview` 參數是**帶連字號**的聯盟名（`forbidden-rites`），和網址上的 slug（`forbiddenrites`）不一樣——這是站方前端自己轉的，組 URL 時用不到，只是看網路請求時別誤會。
- 2026-12-08 用 `--headed` 開啟直接載入，沒有出現 Cloudflare 驗證畫面。不經瀏覽器直接抓同一個頁面是 HTTP 403。

## 7. 還沒在 POE2 驗證的部分

- **角色頁**：只確認了連結格式。PoB 匯入碼、裝備文字讀不讀得到（`gotchas.md` §12 是 POE1 的結論）都沒測。
- **面板 12 名以外的尾巴**：POE1 是用面板內的搜尋框找，POE2 沒測。
- **`name` 角色名搜尋**、**`sort-asc`**：沒測，推測與 POE1 相同。

## 8. 拿來做什麼最划算

評估改版影響時，這裡是「上一季實際有多少人在用」的唯一數據來源。一條網址一個數字：

```
https://poe.ninja/poe2/builds/forbiddenrites?items=Headhunter      → 24,457 / 124,083 = 19.7%
https://poe.ninja/poe2/builds/forbiddenrites?class=Gemling+Legionnaire → 38,727 / 124,083 = 31.2%
```

要知道「用這東西的人是誰」，鎖住它之後讀左欄職業與 Main Skills 面板，做法見 [`analysis.md`](analysis.md)。
