# 怎麼自己找出沒記載的用法（PoE2）

> POE2｜最後實測：**2026-12-12**，PoB-PoE2 **v0.25.0**

`api.md` 只收了實際用過的東西，**遠遠不是全部**——光 `mainOutput` 就有九百多個欄位。
需要沒記載的功能時，用下面的手法自己挖，挖到了**寫回 `api.md`**。

底氣來源：**使用者的安裝目錄就是完整的 Lua 原始碼**，沒有編譯、沒有混淆，
而且執行中的所有物件都能即時列舉。

```bash
P="$APPDATA/Path of Building Community (PoE2)"
```

---

## 三種手法，按順序試

| 手法 | 什麼時候用 | 成本 |
|---|---|---|
| **1. runtime 列舉** | 「有沒有某個欄位／方法？」 | 最低，slot 開著就隨便查 |
| **2. grep 原始碼** | 「這個數字怎麼算出來的？」「設定變數叫什麼？」 | 低 |
| **3. 差分比對** | 「改了 X 會影響什麼？」「這個效果反映在哪個欄位？」 | 中，要跑兩次計算 |

---

## 安裝目錄地圖

| 路徑 | 內容 |
|---|---|
| `Modules/Calc*.lua` | 計算引擎。`CalcOffence`（傷害）、`CalcDefence`（防禦）、`CalcTriggers`（觸發）、`CalcPerform`（保留、buff）、`CalcSetup`（環境組裝）、`CalcActiveSkill`（技能與 stat set） |
| `Modules/BuildDisplayStats.lua` | **GUI 側邊欄的標籤 → output 欄位名** |
| `Modules/CalcSections.lua` | **Calcs 分頁的標籤 → output 欄位名 + breakdown 名** |
| `Modules/ConfigOptions.lua` | 所有設定項的 `var` 名與作用 |
| `Modules/ModParser.lua` | 詞綴文字怎麼被解析成 mod |
| `Modules/BuildExportPoE2.lua` | 匯出成遊戲內 build planner 用的 `.build` 檔 |
| `Classes/*.lua` | 各分頁的行為（`SkillsTab`、`ItemsTab`、`TreeTab`、`PassiveSpec`、`ImportTab`、`PoEAPI`…） |
| `Data/Skills/*.lua` | 每個技能的完整定義。`act_str`／`act_dex`／`act_int`（主動）、`sup_*`（輔助）、`minion`、`spectre`、`other` |
| `Data/Uniques/*.lua`、`Data/ModCache.lua` | 物品與詞綴資料（**不是詞綴池與權重的來源**，那個用 `poedb-mods` skill） |
| `TreeData/<版本>/` | 各版天賦樹（實測有 `0_1`～`0_5`、`1_0`） |

---

## Recipe 1：從 GUI 上看到的東西反查欄位名

**最常見的需求**——使用者說「我要那個 Total Spirit」，你要知道它叫什麼。

```bash
grep -n "Total Spirit" "$P/Modules/BuildDisplayStats.lua" "$P/Modules/CalcSections.lua"
```

```
BuildDisplayStats.lua:152: { stat = "Spirit", label = "Total Spirit", fmt = "d", ... }
```

→ 欄位是 `output.Spirit`。`CalcSections.lua` 的命中結果還會順便告訴你 breakdown 的名字。
反過來也行：知道欄位名想確認它在 GUI 上叫什麼，grep 欄位名即可。

---

## Recipe 2：runtime 列舉

下面都是**純 Lua**，送進已經載好 build 的 slot 執行：短的直接 `python slot.py -s <slot> eval "…"`，
長的存成檔用 `eval --file x.lua`。不需要另外寫 Python、也不需要自己開一個 PoB。

**找欄位**（用關鍵字篩）：

```lua
local hits = {}
for k, v in pairs(build.calcsTab.mainOutput) do
  if k:lower():find("spirit") and type(v) ~= "table" then
    hits[#hits+1] = string.format("%-30s %s", k, tostring(v))
  end
end
table.sort(hits)
return table.concat(hits, "\n")
```

**找方法**（PoB 的類別把方法放在 metatable 的 `__index`）：

```lua
local m = {}
for k, v in pairs(getmetatable(build.skillsTab).__index or {}) do
  if type(v) == "function" then m[#m+1] = k end
end
table.sort(m)
return table.concat(m, ", ")
```

**看某個物件有哪些欄位**（含型別，用來摸索陌生結構）：

```lua
local ks = {}
for k, v in pairs(build.calcsTab) do ks[#ks+1] = k .. ":" .. type(v) end
table.sort(ks)
return table.concat(ks, "  ")
```

`eval` 只會傳回一個字串，所以結果要在 Lua 裡自己排成文字（像上面這樣一行一項）；
真的需要結構化資料才 `return require("dkjson").encode(...)`。

**試一個不確定的寫法時包在 `pcall` 裡**，錯誤訊息常常直接告訴你正確用法
（實例：`new("Item", raw)` 的錯誤訊息寫明「不能把建構參數傳給 new()」）：

```lua
local ok, err = pcall(function() return new("Item", "…") end)
return tostring(ok) .. " " .. tostring(err)
```

---

## Recipe 3：差分比對

**問「改了 X 會影響什麼」時最有效**，因為它不需要你事先知道欄位名。

做法跟儀表板的比對一樣：**把所有輸出欄位一行一個存成檔，改動後再存一份，用 `git diff` 比**。
差別在範圍——儀表板（[`dashboard.md`](dashboard.md)）只有 Calcs 分頁上看得到的列；這裡是 `mainOutput` 的全部欄位，
用來找「這個效果到底反映在哪個欄位」。

把下面存成一個 Lua 檔：

```lua
local t = {}
local function add(prefix, tbl, depth)
  for k, v in pairs(tbl) do
    if type(k) == "string" then
      if type(v) == "number" or type(v) == "boolean" then
        t[#t + 1] = prefix .. k .. " = " .. tostring(v)
      elseif type(v) == "table" and depth == 0 then
        add(k .. ".", v, 1)          -- 往下一層：MainHand.*、OffHand.*、Minion.* …
      end
    end
  end
end
add("", build.calcsTab.mainOutput, 0)
table.sort(t)
return table.concat(t, "\n")
```

```bash
python slot.py -s <slot> eval --file <你存的檔>.lua --out .pob2-operator/dash/<slot>-out-a.txt
python slot.py -s <slot> eval "…改動…; build.buildFlag = true; runCallback('OnFrame'); return 'ok'"
python slot.py -s <slot> eval --file <你存的檔>.lua --out .pob2-operator/dash/<slot>-out-b.txt
git -c core.autocrlf=false diff --no-index -U0 .pob2-operator/dash/<slot>-out-a.txt .pob2-operator/dash/<slot>-out-b.txt
```

變動的行很多時，用 `grep` 篩關鍵字，或先看 `--stat` 知道總量。

**這也是找「是誰造成某個效果」的最快辦法**：把嫌疑寶石／裝備逐一停用重算，看哪一次讓目標欄位歸零
（例如找出是哪個技能保留了精魂）。

---

## Recipe 4：找設定變數

```bash
grep -n 'var = "' "$P/Modules/ConfigOptions.lua" | grep -i "charge"
```

```
817:  { var = "usePowerCharges", type = "check", label = "Do you use Power Charges?", apply = function(val, modList, enemyModList)
```

每一項的結構是 `{ var = "...", type = "count"/"check"/"list", label = "...", ifSkill = "...", apply = function ... }`，
`label` 就是 GUI 上顯示的文字，`apply` 說明它實際加了什麼 mod；`list` 類的可選值在 `list = {{val=…,label=…}}`。

**做技能比較前一定要掃一次有沒有相關設定**——很多「打到幾次」「疊了幾層」是設定值不是算出來的，
而且預設偏保守，不檢查等於在比不同的假設。這份 build 目前用得到哪些，`Dash.config()` 直接列給你。

---

## Recipe 5：查某個技能的實際算法

不確定在哪個檔就全部搜：

```bash
grep -n 'name = "Comet"' "$P/Data/Skills/"*.lua
```

找到行號後往下讀幾十行。要看的重點：

- `skillTypes` —— 決定能不能被觸發、能不能被某類輔助支援
- `statSets` —— 這個技能有幾組數值、各叫什麼（`label`），每組自己的 `baseFlags`、`statMap`、`constantStats`、逐級數值
- `preDamageFunc` 之類的函式 —— 特殊倍率寫在這裡

---

## Recipe 6：查某個機制怎麼實作

直接搜關鍵字，PoB 的命名相當直白：

```bash
grep -rn -i "deflect" "$P/Modules/" | head -20
```

找到後往上下看幾十行通常就懂了。

---

## 上游資源（本機沒有）

這個設計不 clone PoB 的原始碼 repo，所以以下要上網查
（<https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2>，**注意是 `-PoE2` 這個 repo**）：

| 路徑 | 為什麼有用 |
|---|---|
| `spec/System/*_spec.lua` | 官方自己寫的 API 用例，是最接近文件的東西 |
| `src/HeadlessWrapper.lua`、`src/_SimpleGraphic.def.lua` | headless 入口與 host 空殼；`make_boot.py` 抓的就是這兩個 |
| `.github/workflows/` | 官方怎麼在 CI 啟動 headless |

安裝目錄裡有的（`Modules/`、`Classes/`、`Data/`）就別上網了，本機的更快也更準——**版本一定對得上**。

---

## 挖到之後

**寫回 `api.md`。** 這個 skill 的價值就是累積這些，下次不用重挖。

寫的時候標清楚：驗證日期、PoB 版本，以及**是實測還是讀碼推論**——兩者可信度不同。
讀碼看起來對的寫法，實跑可能沒有作用（實例：`statSet.index` 看起來像是 stat set 的選擇，實測改了數值不動；
真正的選擇存在 `gem.statSet[技能 id]`）。
