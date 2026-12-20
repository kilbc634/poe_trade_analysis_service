# PoB (PoE2) 內部 API 速查

> POE2｜最後實測：**2026-12-12**，PoB-PoE2 **v0.25.0**
> 實測用的 build：Monk／Acolyte of Chayula，主技能 Comet（Cast on Minion Death 觸發），等級 93。
> **這裡每一段都是在這個版本實跑過的**；沒寫到的東西不代表不能做，照 [`exploring.md`](exploring.md) 自己挖，挖到寫回來。
> PoE1 的 PoB 有自己的 api.md（在 `pob-operator` skill），**欄位與寫法不保證相同，不要互相套用。**

下面的範例都是**純 Lua**，送進已經載好 build 的 slot：

```bash
python slot.py -s <slot> eval "return tostring(build.calcsTab.mainOutput.Life)"
python slot.py -s <slot> eval --file x.lua          # 長的寫成檔
```

`eval` 只回傳**一個字串**：數字要 `tostring()`，多個值自己串成一行一項。
改完任何東西都要重算，下面統一寫成：

```lua
local function recalc() build.buildFlag = true; runCallback('OnFrame') end
```

---

## 物件樹

```
build                                  目前載入的 build（全域變數）
├─ .characterLevel
├─ .mainSocketGroup                    主技能在第幾個技能群組
├─ .spec                               天賦樹（.curClassName / .curAscendClassName / .treeVersion）
│   ├─ .nodes[id]                      整棵樹的節點（約 4,900 個）
│   └─ .allocNodes[id]                 已配置的節點
├─ .skillsTab.socketGroupList[i]       技能群組
│   └─ .gemList[j]                     寶石（.nameSpec / .level / .quality / .enabled / .skillId / .gemData）
├─ .itemsTab
│   ├─ .items[id]                      這份 build 裡的所有物品
│   └─ .slots["Helmet"]                裝備欄（.selItemId 指到 items）
├─ .configTab.input                    設定頁的值（var 名 → 值）
├─ .calcsTab
│   ├─ .mainOutput                     側邊欄用的計算結果（約 900 個欄位）
│   ├─ .mainEnv                        計算環境（.player.mainSkill / .player.modDB / .enemyLevel）
│   └─ .calcsEnv                       Calcs 分頁用的計算環境（.player.breakdown 有逐行算式）
└─ 其他分頁：treeTab、importTab、notesTab、partyTab、compareTab
```

存檔根標籤是 `<PathOfBuilding2>`（`build:SaveDB("code")` 回傳整份 XML）。

---

## 讀輸出

```lua
local o = build.calcsTab.mainOutput
return string.format("Life=%s Mana=%s ES=%s Spirit=%s DPS=%s",
  tostring(o.Life), tostring(o.Mana), tostring(o.EnergyShield), tostring(o.Spirit), tostring(o.TotalDPS))
```

實測存在的欄位（名稱照抄，值是實測 build 的）：

| 類別 | 欄位 |
|---|---|
| 生命／法力 | `Life`、`LifeUnreserved`、`Mana`、`ManaUnreserved` |
| 精魂 | `Spirit`（總量 220）、`SpiritReserved`（156）、`SpiritUnreserved`（64） |
| 防禦 | `EnergyShield`、`Ward`（Calcs 頁上叫 Runic Ward）、`Armour`、`Evasion`、`BlockChance`、`DeflectChance` |
| 抗性 | `FireResist`／`ColdResist`／`LightningResist`／`ChaosResist`、`FireResistOverCap`、`MissingFireResist`（還差多少到上限；其他元素同樣的命名） |
| 屬性 | `Str`／`Dex`／`Int`、需求是 `ReqStr`／`ReqDex`／`ReqInt` |
| 傷害 | `TotalDPS`、`CombinedDPS`、`FullDPS`、`TotalDotDPS`、`AverageHit`、`Speed`（每秒次數）、`CritChance`、`CritMultiplier` |
| 各元素擊中 | `FireHitAverage`、`ColdHitAverage`… |
| 存活 | `TotalEHP`、`PhysicalMaximumHitTaken`／`FireMaximumHitTaken`／`ChaosMaximumHitTaken`… |

主技能是誰：

```lua
local sk = build.calcsTab.mainEnv.player.mainSkill
return sk.activeEffect.grantedEffect.name        -- "Comet"
```

找沒列出的欄位用關鍵字篩（見 `exploring.md` Recipe 2）。

---

## 技能群組與寶石

列出全部：

```lua
local t = {}
for i, sg in ipairs(build.skillsTab.socketGroupList) do
  local names = {}
  for _, g in ipairs(sg.gemList) do names[#names+1] = g.nameSpec end
  t[#t+1] = string.format("%d %s %s %s", i, sg.enabled and "on" or "off", sg.slot or "-", table.concat(names, " + "))
end
return table.concat(t, "\n")
```

- `sg.slot` 有值、`sg.source` 有值＝裝備賦予的技能（例如武器上的技能），不是自己插的寶石。
- `sg.set1`／`sg.set2`：這個群組在第一／第二武器組是否啟用。
- `sg.includeInFullDPS`：是否計入 Full DPS。
- 寶石的 `g.gemData.grantedEffect.support` 為 `true` 是輔助寶石。

### 換寶石

把名字換掉、清掉舊的識別欄位，再讓 PoB 重新解析：

```lua
local sg = build.skillsTab.socketGroupList[build.mainSocketGroup]
local g = sg.gemList[6]
g.nameSpec = "Controlled Destruction"; g.gemId = nil; g.skillId = nil; g.gemData = nil
build.skillsTab:ProcessSocketGroup(sg)
recalc()
return tostring(g.skillId) .. " " .. tostring(g.errMsg) .. " " .. tostring(build.calcsTab.mainOutput.TotalDPS)
```

`g.skillId` 變成新寶石的 id（上例 `SupportControlledDestructionPlayer`）、`g.errMsg` 是 `nil` 才算成功；
名字打錯時 `errMsg` 會有字。輔助寶石的階級寫在名字裡（`Zenith II`、`Rapid Attacks III`）。

### 停用／啟用寶石

```lua
sg.gemList[6].enabled = false
build.skillsTab:ProcessSocketGroup(sg); recalc()
```

### 切換主技能

```lua
build.mainSocketGroup = 1; recalc()
```

群組裡有多個主動技能時（例如觸發寶石＋被觸發的技能），`sg.mainActiveSkill` 選第幾個，
清單在 `sg.displaySkillList`（每項的名字是 `.activeEffect.grantedEffect.name`）。

### 技能的 stat set（PoE2 用它取代 PoE1 的 skill part）

一個技能可以有多組數值（實測 Comet：`1:Comet`、`2:Fire-Infused`）。列出來：

```lua
local ge = build.calcsTab.mainEnv.player.mainSkill.activeEffect.grantedEffect
local t = {}
for i, ss in ipairs(ge.statSets) do t[#t+1] = i .. ":" .. tostring(ss.label) end
return table.concat(t, ", ")
```

切換：選擇存在**寶石上**，以技能 id 為 key（不是 `statSet.index`——實測改那個欄位數值不會動）：

```lua
local sg = build.skillsTab.socketGroupList[build.mainSocketGroup]
local gem = sg.gemList[2]                              -- Comet
local id = gem.gemData.grantedEffect.id                -- "CometPlayer"
gem.statSet = gem.statSet or {}
gem.statSet[id] = 2                                    -- Fire-Infused
recalc()
```

實測：DPS 79,528 → 159,024，`mainSkill.activeEffect.statSet.index` 變成 2。改回 1 數值完全還原。
（`gem.statSetCalcs[id]` 是 Calcs 分頁自己那一份選擇。）

---

## 改設定（Configuration 分頁）

```lua
local input = build.configTab.input
input.usePowerCharges = false
build.configTab:BuildModList()
recalc()
```

- **改完 `input` 一定要 `BuildModList()`**，不然設定不會進到計算裡。
- 勾選類的值是 `true`／`false`（或 `nil`）；清單類是選項的 `val`（實測 `input.enemyIsBoss == "Pinnacle"`）。
- `var` 名與選項在 `Modules/ConfigOptions.lua`；目前這份 build 用得到哪些，直接看 `Dash.config()`。
- 沒填的欄位會用預設：`build.configTab.placeholder.enemyLevel`（實測 82）。

---

## 裝備

### 裝備欄的名字

`Weapon 1`、`Weapon 2`、`Weapon 1 Swap`、`Weapon 2 Swap`（第二武器組）、`Helmet`、`Body Armour`、`Gloves`、`Boots`、
`Amulet`、`Ring 1`、`Ring 2`、`Ring 3`、`Belt`、`Charm 1`～`Charm 3`、`Flask 1`、`Flask 2`、
天賦樹上的珠寶槽 `Jewel <節點 id>`。

```lua
local slot = build.itemsTab.slots["Body Armour"]
local it = build.itemsTab.items[slot.selItemId]        -- selItemId 是 0 表示空的
return it.name .. " | " .. it.baseName .. " | " .. it.rarity .. "\n" .. it:BuildRaw()
```

`it:BuildRaw()` 是物品原文。PoE2 的格式長這樣（實測）：

```
Rarity: RARE
Honour Keep
Flowing Raiment
Energy Shield: 509
Item Level: 81
Quality: 20
Sockets: S S
Rune: Greater Iron Rune
Rune: Greater Iron Rune
LevelReq: 70
Implicits: 4
{enchant}{rune}36% increased Armour, Evasion and Energy Shield
{enchant}{rune}Bonded: +40 to maximum Life
{enchant}{rune}Bonded: +40 to maximum Mana
49% increased Mana Regeneration Rate
+60 to maximum Energy Shield
...
```

符文是 `Sockets:` ＋ `Rune:` 行，效果以 `{enchant}{rune}` 開頭列在 implicit 區；
物件上對應 `it.itemSocketCount`、`it.runes`（名字的陣列）、`it.quality`。

### 用物品原文建物件、換上去

```lua
local raw = "Rarity: RARE\nTest Loop\nSapphire Ring\n+100 to maximum Life\n+30% to Fire Resistance"
local item = new("Item"):Item(raw)                     -- 注意寫法：不是 new("Item", raw)
build.itemsTab:AddItem(item, true)
local slot = build.itemsTab.slots["Ring 1"]
local oldId = slot.selItemId
slot:SetSelItemId(item.id)
build.itemsTab:PopulateSlots(); build.itemsTab:AddUndoState()
recalc()
```

- **`new("Item", raw)` 會直接報錯**（`Extra argument passed to new()`）；建構子要另外呼叫：`new("Item"):Item(raw)`。
- 建完先看 `item.baseName` 與 `#item.explicitModLines`，確認基底與詞綴行都被認得。
- 換回去：`slot:SetSelItemId(oldId); build.itemsTab:PopulateSlots(); recalc()`（實測生命 1,477 → 1,582 → 1,477）。

---

## 天賦樹

```lua
local spec = build.spec
local used, ascUsed, secondaryAscUsed, sockets, ws1, ws2, ws3 = spec:CountAllocNodes()
```

`CountAllocNodes()` 回傳七個值：一般點數、昇華點數、第二昇華、珠寶槽數、三個武器組各用了幾點。

### 武器組天賦（PoE2 特有）

每個已配置的節點有 `node.allocMode`：`0` 是通用，`1`／`2`（／`3`）是只在該武器組生效的點
（實測 build：通用 103、武器組一 24、武器組二 24）。

```lua
local t = {}
for id, node in pairs(build.spec.allocNodes) do
  if (node.allocMode or 0) ~= 0 then t[#t+1] = node.allocMode .. ":" .. node.dn end
end
table.sort(t); return table.concat(t, "\n")
```

`spec.allocMode` 決定**接下來新配的點**歸到哪一組（預設 0）。Keystone、珠寶槽、昇華點一律是通用。

**連接規則（PoE2 遊戲規則；使用者 2026-12-20 確認是基本常識，PoB 也照這個實作）**：
- 通用點只能經由通用點連接。
- 武器組點可以經由通用點，以及**同一組**的武器組點連接。
- 要點的通用點，路徑必須經過某組的武器組點時，路上那些武器組點會被**改成通用點**。這會多花點數，效果也從「只在那組生效」變成「每組都生效」。

在 PoB 裡的樣子（`Classes/PassiveSpec.lua`）：
- `CanPathThroughAllocMode` 決定能不能穿過；`GetEffectiveAllocationPath` 把分支改回通用；`AllocNode` 把當下的 `allocMode` 寫到整條路徑。
- **`node.pathDist` 只算未配置的點，算不到被轉換的那些點**，所以會低估真正的成本。
  - 實例：重裝武器 Heavy Weaponry 經 58109 那條路，`pathDist` 是 4。但這條路接在武器組二的點上，當通用點時會把 4 個武器組二的點改成通用，實際要 8 個通用點。
- **評估或推薦通用點時**：
  - 檢查路徑最後一個點接在哪個已配置的點上，看它的 `allocMode`；
  - 或配下去之後比較 `CountAllocNodes()` 的前後差，並確認沒有既有的點從武器組被改成通用。

### 配點與退點

```lua
local node = spec.nodes[7777]                          -- Breaking Point
spec:AllocNode(node)                                   -- 會連路徑上的點一起配（node.path）
spec:AddUndoState(); recalc()
```

- 配之前看 `node.pathDist`（要花幾點）與 `node.path`（會經過哪些點）。
- **`spec:DeallocNode(node)` 只退那一個點（和靠它才連得上的點），不會把剛才順路配的路徑點退掉**
  （實測：配上去 140 → 143 點，退掉後是 142）。要完整還原，用下面的假設計算器、或事先 `export` 一份再 `load` 回來。
- 節點欄位：`node.dn`（名稱）、`node.type`（`Normal`／`Notable`／`Keystone`／`Socket`…）、`node.alloc`、`node.ascendancyName`。

### 多選一節點、屬性點、換昇華（2026-12-16 實測，Duelist：Master at Arms ↔ Knight）

- **多選一節點**（`node.isMultipleChoiceVariant`，例如 Knight 的 Bannerlord、Lead the Crusade；Master at Arms 的 Formative Years）：
  選項在 `spec.tree.nodes[id].options`（每項有 `effectId`、`dn`、`sd`），選定用 `spec:SwitchVariantNode(id, effectId)`；
  存檔裡是 `<VariantOverride effectId=… nodeId=…/>`。
  **匯入碼沒有這一行時，PoB 會把所有選項的效果全部算進去**（實測 poe.ninja 的匯入碼：五面旗全給、兩種 Crusade 都生效），
  載入別人的 build 後先看 `spec.nodes[id].sd` 是不是只有一個選項。
- **屬性點**（`node.isAttribute`，選項 1 力量／2 敏捷／3 智慧）：`spec:SwitchAttributeNode(id, idx)` 之後
  **還要 `spec:ReplaceNode(spec.nodes[id], spec.hashOverrides[id])`**，否則數值不變（ImportTab 也是這樣做）。
- **換昇華**：`spec:SelectAscendClass(ascendClassId)`（id 看存檔 `<Spec ascendClassId=…>`），再 `AllocNode` 新昇華的點。
  **舊昇華的「武器專精」節點（Weapon Mastery，掛在武器組上）不會被退掉**，要自己 `DeallocNode`；
  武器組 3 的點也要自己退。武器組點數上限是 `24 + PassivePointsToWeaponSetPoints`，超過時側邊欄會警告。

---

## 內建的假設計算器：不改 build 就算出「如果…會怎樣」

```lua
local calcFunc, base = build.calcsTab:GetMiscCalculator()
local node = build.spec.nodes[7777]
local res = calcFunc({ addNodes = { [node] = true } })
return string.format("DPS %s -> %s | Life %s -> %s", tostring(base.TotalDPS), tostring(res.TotalDPS), tostring(base.Life), tostring(res.Life))
```

`base` 是目前的輸出、`res` 是加上那些節點後的輸出，build 本身不變。要比較一批天賦點時用這個，不要真的配了再退。
（路徑上的點會不會一起算進去**沒有驗證過**；要算「連路徑一起點」的效果，把 `node.path` 裡的點都放進 `addNodes`。）

拿掉已配置的點也行：`calcFunc({ removeNodes = { [node] = true } })`（實測逐一拿掉昇華點量各自的貢獻）。
注意它**不會**重算能力值需求的折扣：拿掉「武器能力需求降低」的點後 `ReqStr` 不變，要真的退點才看得到。

---

## breakdown（逐行算式）

```lua
local bd = build.calcsTab.calcsEnv.player.breakdown
return table.concat(bd.Life, "\n")
```

```
1407 ^8(base)
x 1.05 ^8(increased/reduced)
= 1477
```

`^8` 這類是 PoB 的顏色碼。要連「每一筆來源」一起看（哪件裝備、哪個天賦給的），用儀表板：
`Dash.calcs{sections={'Life'}, breakdown={'Life'}}`。

直接問 modDB 也可以：

```lua
local db = build.calcsTab.mainEnv.player.modDB
return db:Sum("BASE", nil, "Life") .. " base, " .. db:Sum("INC", nil, "Life") .. "% inc"     -- 1407 base, 5% inc
```

---

## 分享碼、存檔、壓縮

- 匯出／載入分享碼用 slot 指令：`python slot.py -s <slot> export [--out f]`、`load <存著分享碼的檔>`。
- `build:SaveDB("code")` 回傳 build 的 XML 字串（實測約 47,000 字元）。
- Lua 端的 `Inflate(data)`／`Deflate(data, isGzip)` 可以用（開機檔綁了 PoB 自己的 `zlib1.dll`）：
  失敗時回傳 `nil, 錯誤訊息`，不會丟例外。PoB 式的分享碼就是
  `common.base64.encode(Deflate(xml)):gsub("+","-"):gsub("/","_")`，實測用這樣產生的碼再 `load` 回來數值一致。

---

## 除錯

- `eval` 報 `attempt to index global 'build' (a nil value)`：還沒載入 build。
- `mainOutput` 的數字沒變：忘了 `recalc()`；改設定忘了 `BuildModList()`；改寶石忘了 `ProcessSocketGroup(sg)`。
- 自己定義的 Lua 全域函式不見了：slot 休眠後被喚醒過，重新定義。
- 引擎起不來：看 `<入口>/.pob2-operator/logs/<slot id>.log`。
