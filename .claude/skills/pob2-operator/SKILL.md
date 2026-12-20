---
name: pob2-operator
description: Drive Path of Building for PoE2 (Path of Building Community (PoE2)) from code — open a build, swap gems, change items or config, and read back any number PoB computes: DPS, effective HP, spirit reservation, per-skill damage, crit, resistances. Use whenever a Path of Exile 2 question needs PoB's real maths instead of a website's summary — comparing gem or support setups, working out what a build would do after a change, or analysing a character beyond the handful of stats a page shows. It runs the user's own installed PoB (PoE2), so the numbers match what they see on screen. PoE2 ONLY — Path of Exile 1 builds go to the separate pob-operator skill; the two share no code, no entry folder and no slots. NOT for prices (poe-trade-query) or popularity/META statistics (poe-ninja-builds).
---

> POE2 only（`Path of Building Community (PoE2)`）｜最後實測：**2026-12-12**，PoB-PoE2 **v0.25.0**
> PoE1 是另一個 skill（`pob-operator`）。**兩邊完全獨立**：程式、入口資料夾、slot 清單、文件都各自一份，
> 這裡的內容不得套用到 PoE1，那邊的內容也不得拿來這裡用（兩個遊戲的機制只會越走越遠）。

# 操作 Path of Building（PoE2）

> **命名**：這個 skill 叫 `pob2-operator`；它要找的**入口資料夾**叫 `pob2-headless`。
> PoE1 那一組叫 `pob-operator`／`pob-headless`，少一個 `2`，別拿錯。

用 Python 驅動**使用者本機已安裝的 PoB (PoE2) GUI**，程式化讀取它算出來的任何數值。

不是另一份 PoB，也不是重寫的計算器——載入的就是桌面版自己在跑的那些 Lua 檔案，
**同一套計算引擎**，所以數字與使用者螢幕上看到的一致。

---

## Step 1：先確認入口在哪（每個 session 第一次使用時做）

需要的是一個 `pob2-headless` 資料夾（裡面有 `pob.py`）。**依序**找：

1. **記憶**：如果有記過入口路徑，直接用（但仍要確認資料夾還在）。
2. **掃檔案系統**：從當前工作目錄往上、以及它的同層找 `pob2-headless`：

   ```bash
   ls -d ./pob2-headless ../pob2-headless ../../pob2-headless 2>/dev/null
   ```

   找到後確認 `pob.py` 與 `headless_boot.lua` 都在。

3. **都找不到 → 問使用者**，用 AskUserQuestion 給兩個選項：
   - 「請幫我安裝 headless」→ 走 [`references/install.md`](references/install.md)
   - 「我已經安裝過了，路徑在……」→ 用他給的路徑

**不要自己猜路徑硬跑**，也不要因為找不到就自作主張安裝——安裝會在使用者磁碟上建資料夾，先問。
**找到的是 `pob-headless`（沒有 2）不算**，那是 PoE1 的入口，不能拿來跑 PoE2。

確認入口後，之後所有指令都在那個資料夾裡跑：

```bash
cd <入口>/pob2-headless && python slot.py list
```

### 入口的程式以 `template/` 為準（每個 session 第一次使用時比對一次）

入口根目錄的 `pob.py`、`slot.py`、`make_boot.py`、`README.md` 是這個 skill `template/` 的**副本**；
正本在 skill 裡（有版控）。改動一律改正本，入口那份不要直接改。每個 session 第一次用之前比對，不同或缺少就用正本覆蓋：

```bash
T="<skill 目錄>/template"; E="<入口>/pob2-headless"
for f in pob.py slot.py make_boot.py README.md; do
  cmp -s "$T/$f" "$E/$f" || { cp "$T/$f" "$E/$f" && echo "updated $f"; }
done
```

覆蓋 `slot.py` 時已經在跑的 slot 仍是舊程式（要等它休眠或 `sleep` 後重新喚醒才換新）；
指令行為怪怪的就先 `python slot.py -s <slot> sleep` 再試。
`headless_boot.lua` 不在此列——它是 `make_boot.py` 依 PoB 版本產生的，不是副本。
覆蓋了 `make_boot.py` 之後要重跑一次 `python make_boot.py`，開機檔才會跟著換新。

---

## 背景：為什麼這件事做得到

PoB 是 **Lua 程式 + 一顆 C++ host DLL**：

```
Path of Building-PoE2.exe  →  SimpleGraphic.dll  →  Launch.lua  →  Modules/*.lua
                               （host）              （入口）        （計算引擎）
```

`SimpleGraphic.dll` 提供所有 Lua 5.1 做不到的事：繪圖、檔案系統、剪貼簿、計時、壓縮。Lua 那層只寫邏輯。

PoB 的 repo（`PathOfBuildingCommunity/PathOfBuilding-PoE2`）裡有官方的 headless 入口，由兩個檔組成，
**都只在 repo 裡、安裝目錄沒有**：

- `src/HeadlessWrapper.lua`：照樣 `dofile("Launch.lua")`，但不載 host DLL。
- `src/_SimpleGraphic.def.lua`：host 提供的每個函式的空殼（wrapper 會 `dofile` 它）。

**這個 skill 的做法**：`make_boot.py` 依安裝的版本號抓這兩個檔，合成一個 `headless_boot.lua` 放在 `pob2-headless/`；
`pob.py` 用 ctypes 掛載 PoB 安裝目錄的 `lua51.dll`（LuaJIT 2.1）當直譯器，工作目錄設在安裝目錄，以絕對路徑載入開機檔。

```
pob.py  →  安裝目錄的 lua51.dll  →  headless_boot.lua  →  安裝目錄的 Launch.lua
                                    （在 pob2-headless/）   （從這裡開始就是 GUI 版本體）
```

**結果：本機只有一份 PoB，它自動更新後 headless 立刻同步。**

**不會動到使用者的安裝**：開機檔住在 `pob2-headless/`，不放進安裝目錄，實測跑完整套流程後
`manifest.xml` 列的 1,806 個檔案「被改過 0、遺失 0」（驗證方式見 `references/install.md`）。

---

## 預設用法：slot（常駐引擎，不要每次重開 PoB）

PoB 開機一次要 6~13 秒、佔 300~450 MB。`slot.py` 讓引擎常駐，之後每個指令約 0.2 秒。
**單純讀值、載入、改一點再讀，一律用 slot 指令，不要為此寫腳本檔。**

```bash
python slot.py list                                   # 先看有哪些 slot（執行中／休眠、佔用、載了哪份 build）
python slot.py new --name <你取的名字> --load "…\Builds\x.xml"   # 印出自動產生的 id（pob2-xxxx）
python slot.py -s <id或名字> eval "return tostring(build.calcsTab.mainOutput.Spirit)"
python slot.py -s <id或名字> eval --file change.lua    # Lua 較長或引號麻煩時寫成檔案
python slot.py -s <id或名字> eval "…" --out result.txt # 回傳值寫進檔案（UTF-8）而不是印出來
python slot.py -s <id或名字> load other.xml            # xml 或存著分享碼的檔案都可以
python slot.py -s <id或名字> recalc | export [--out f] | snapshot | sleep | close
```

使用者的 PoE2 build 存檔在 `%USERPROFILE%\Documents\Path of Building (PoE2)\Builds\`。

**讀值與修改一律走 `eval`**——CLI 刻意不包「讀某欄位」「搜欄位」這類便利指令：PoB 更新頻繁，
包得越多越容易壞。Lua 怎麼寫看 [`references/api.md`](references/api.md)。

規則：

- **先 `list` 再決定**。載的正是你要的 build、而且是你自己這次工作建立的 slot → 直接用；
  否則 `new` 一個。**不要動別人的 slot**（別的 agent 可能正改到一半），看名字與 build 判斷。
- **`new` 時取一個認得出來的名字**，之後所有指令都帶 `-s`。
  沒有預設 slot，漏了 `-s` 會直接報錯（也可設環境變數 `POB2_SLOT`）。
- **只收 PoE2 的 build**。存檔根標籤是 `<PathOfBuilding2>`；拿 PoE1 的檔案或分享碼來 `load` 會報
  `this is not a PoE2 build`，那份要去 `pob-operator`。
- **閒置 10 分鐘會自動休眠**：把當下的 build 匯出成分享碼存到
  `<入口>/.pob2-operator/<id>-<時間戳>.code`，然後行程結束、記憶體全部歸還。
  下次對它下指令會自動喚醒並還原（多等一次開機），不用手動處理。
  記憶體超過 800 MB 也會在請求做完後走同一條路。
- **休眠只保存 build 本身**（PoB 存檔會存的東西：天賦、裝備、寶石、設定）。
  用 `eval` 定義的 Lua 全域變數、直接塞進 modDB 的東西**不會**跟著回來。
  喚醒時若主要數值與休眠前不同，會另起一行印 `WARNING: slot … came back different…`，看到就要查。
- **不要把 slot 印在 stderr 的訊息濾掉**（`grep -v`、`2>/dev/null`）。`slot … booting PoB`、`restored …`、`WARNING: …`
  代表引擎在你的腳本跑到一半時重啟過：之前用 `eval` 定義的 Lua 函式與全域變數（含 `Dash`）都沒了，
  要重新載入。長腳本裡把自訂的 Lua 函式寫成「每次用之前先確認存在、不在就重新定義」。
- **工作結束、不會再用就 `close`**（會留最後一份快照）。只是暫時不用就放著讓它自己休眠。
- **剛下完 `sleep`／`close` 的那一瞬間 `list` 可能還顯示 `running`**（引擎正在寫快照），隔一秒再看就對了。
- 要大量量測（幾十上百個候選）仍然可以寫腳本，但在腳本裡用
  `from slot import Slot; p = Slot("<名字>")`——介面與 `PoB()` 相同
  （`eval`／`load_build`／`load_build_code`／`recalc`／`export_code`），不必再付開機。

`.pob2-operator/` 的位置固定在入口資料夾裡（不是當前工作目錄），所以整台機器的 agent 看到同一份清單。
`slots/` 是每個 slot 的狀態、`logs/` 是引擎輸出（喚醒失敗時看這裡）、`*.code` 是快照（每個 slot 留最近 20 份，
要找回舊狀態就 `load` 那個檔）。

## 先看全貌：儀表板（Calcs 與 Configuration 整頁）

玩家打開 PoB 就看到整個面板；你只看得到自己問的那幾個數字，**沒問的東西對你來說不存在**。
只讀 `mainOutput` 的總數很容易把有條件的加成當真。

```bash
python slot.py -s <slot> eval --file "<skill 目錄>/scripts/dashboard.lua"   # 每個引擎載入一次
python slot.py -s <slot> eval "return Dash.calcs()"                         # Calcs 整頁數值＋側邊欄警告（約 6,300 字元）
python slot.py -s <slot> eval "return Dash.config()"                        # 設定頁目前顯示的選項、值、為什麼出現（約 4,100 字元）
python slot.py -s <slot> eval "return Dash.calcs{sections={'Resists'}, breakdown={'Resists'}}"   # 指定區塊＋來源表
python slot.py -s <slot> eval "return Dash.all()" --out .pob2-operator/dash/<slot>-before.txt   # 改動前存一份
python slot.py -s <slot> eval "return Dash.all()" --out .pob2-operator/dash/<slot>-after.txt    # 改動後再存一份
git -c core.autocrlf=false diff --no-index -U0 .pob2-operator/dash/<slot>-before.txt .pob2-operator/dash/<slot>-after.txt
```

- **載入 build、開始分析前**：`Dash.calcs()` 與 `Dash.config()` 各讀一次。
- **分配任何數值預算前**（補抗性、屬性、精魂…）：展開該區塊的來源表，Notes 欄有字的列是有條件的來源，先確認成立。
- **每組改動前後**：各存一份 `Dash.all()`，用 `git diff --no-index` 列出差異。腳本只列差異、不替你判斷；
  差異對流派有什麼影響由你自己想（存檔用 `--out`，不要用 shell 的 `>`）。
- **調整過程中時不時請 subagent 做一次整頁檢查**，只把結論拿回來。slot 是常駐的，
  subagent 用同一個 slot 名字就看得到你當下的狀態。

怎麼讀輸出、什麼時候看、怎麼交代 subagent → [`references/dashboard.md`](references/dashboard.md)

## `pob.py` 是底層，不要直接用

`pob.py` 裡的 `PoB()` 是 slot 引擎行程內部在用的東西：每呼叫一次就開一個新的 PoB。
**查值、載入、改動、寫腳本，一律經過 slot**（上面的指令，或腳本裡的 `Slot("<名字>")`）。

只有一種情況才直接用 `PoB()`：要同時開很多個引擎做平行計算，而且開很多個 slot 不合用。
那種情況先跟使用者確認（記憶體會成倍佔用），不要自己決定。

`python pob.py ["路徑\某個build.xml"]` 這個命令列只用在安裝後的驗證（見 `references/install.md`）。

### 產出寫哪裡

**跑分析產生的任何東西——腳本、量測 json、報告、log——一律寫進
`<入口>/pob2-headless/output/`，不要丟在入口根目錄。** 根目錄只該有
`pob.py`、`slot.py`、`make_boot.py`、`headless_boot.lua`、`README.md`、`cache/`、`output/`、
`.pob2-operator/`（外加 Python 自己產生的 `__pycache__/`）。

在 `output/` 裡的腳本要連引擎時，把上層加進路徑後用 `Slot`（不是 `PoB`）：

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from slot import Slot
p = Slot("<slot 名字>")          # 連到已經開著的 slot；p.eval / p.load_build / p.recalc / p.export_code
```

`output/` 可以隨時清空，裡面沒有運作所需的東西。

**你自己寫的腳本（Python 或 Lua）一律是一次性產出，放 `output/`，不要放進 skill。**
skill 的 `scripts/` 只收**使用者指定要長期維護**的常用功能
（目前是 `dashboard.lua` 儀表板、`sync_character.py` 同步遊戲內角色）；
哪些值得留由使用者決定，不由你判斷。覺得某支腳本反覆用得到，可以向使用者提議，由他決定要不要收進來。

**任何文件都不得引用 `output/` 裡的檔案**（所有 skill 的 `SKILL.md`、`references/`、`knowledge/`、記憶與 `CLAUDE.md`）。
`output/` 沒有版控、隨時會被清空，被文件指到的東西等於不存在。固化經驗時寫的是**做法**
（呼叫 PoB 的哪個功能、要注意什麼、踩過什麼坑），不是「某支腳本在哪裡」；
開始工作時也不要去 `output/` 找舊腳本當範本，要怎麼做以這份 skill 為準。

---

## 一定要知道的坑

**PoB 的資料檔不是詞綴池或權重的來源。** 詞綴能不能骰、每一階的物品等級與權重，一律用 `poedb-mods` skill 查，
數字有出入時以 poedb 為準。PoB 只用來算它擅長的事：把已經存在的裝備放上去算數值。

**PoB 的輸出是緩衝的**，Lua 的 `ConPrintf` 會在行程結束時才一次沖出來，
所以終端機上的訊息順序**不代表實際執行順序**。要判斷時序請用 Python 端的 print。

**改完一定要 `recalc()`**，否則 `mainOutput` 還是舊的。改寶石還要先
`build.skillsTab:ProcessSocketGroup(sg)`。

**剛開機的 slot 不是空的**：PoB (PoE2) 開機後就停在一份空白的 `Unnamed build`（1 等、沒有裝備），
`build.calcsTab.mainOutput` 讀得到值。讀到 Life 65 這種數字，先確認 build 真的載進去了（`slot.py list` 的 BUILD 欄）。

**存檔檔名只能用英數。** PoB 的 build 清單顯示不了中文檔名；要寫進使用者 `Builds\` 資料夾的檔一律取英文名。

**載入舊版天賦樹的 build 時，引擎 log 會有十幾行 `missing node <id>`**（實測：0.5 版樹的存檔）。
計算照常完成；GUI 開同一份檔是否也有同樣的訊息**沒有對照過**，數字要當真之前請使用者在 GUI 對一次。

**有些技能在 PoB 裡吃不到「近戰」加成，PoB 會把它們算成 0。**
（2026-12-20，PoB-PoE2 v0.26.0，剔骨 Eviscerate 實測，使用者在遊戲內確認）
- **原因**：技能資料（`Data/Skills/act_*.lua`）的 `skillTypes` 有 `Melee`，但 `statSets[1].baseFlags` 是空的。
  算傷害時用的 `mainSkill.skillCfg.flags` 因此沒有 `ModFlag.Melee`（256）。
- **後果**：天賦上的「X% increased Melee Damage」，在 PoB 裡對這個技能 ×1.0000。
  但遊戲裡照樣有效（使用者點了一顆 10% 近戰傷害，技能傷害確實上升）。
- 拿 PoB 挑天賦、比較節點時，這些點會被排到最後。剔骨的實例就是一直漏掉近戰傷害點，選了較差的點。
- **怎麼偵測**：
  - 在設定頁的自訂詞綴加「10% increased Melee Damage」，看主技能傷害有沒有變。
  - 或檢查 `bit.band(mainSkill.skillCfg.flags, 256)`。
- **怎麼修正估算**：把路徑上的近戰傷害換成等量的「X% increased Attack Damage」自訂詞綴再量。兩者對近戰攻擊技能是同一個「增加」加總。
- 其他帶近戰條件的加成（近戰攻速、近戰暴擊等）也可能一樣被當成 0，用到時逐一用同樣方法確認。
- **PoB 的修正狀態（2026-12-20 查）**：
  - 已有人回報：issue #2824（Cyclone）、#2843（Bloodied Blade、Charged Slash；留言提到 Eviscerate）。
  - dev 分支 2026-12-17 合併的 PR #2750 改成依遊戲資料推斷 baseFlags，剔骨已有 `attack`、`melee`。
  - 0.26.0 之後的版本才會帶這個修正。PoB 更新後，先用上面的偵測方法確認，不必再手動修正的話就把這段縮短。

**尚未實測的部分**（碰到時自己驗證，驗完寫回文件）：

- 召喚物、圖騰、持續傷害類的 build；永恆珠寶；多個 item set／skill set／config set 的切換。

**沒有官方 API 文件，`api.md` 也只收了實際用過的東西**——`mainOutput` 有九百多個欄位，收錄的遠不到零頭。
**這是預期狀態，不是缺陷**：需要沒記載的功能時自己挖，挖到了寫回 `api.md`。

底氣來源：**使用者的安裝目錄就是完整的 Lua 原始碼**，而且執行中的物件都能即時列舉。

```bash
grep -rn "Spirit" "$APPDATA/Path of Building Community (PoE2)/Modules/CalcPerform.lua" | head
```

三種手法（runtime 列舉 / grep 原始碼 / 差分比對）與可直接套用的 recipe
→ [`references/exploring.md`](references/exploring.md)

---

## 相關

- 首次安裝 → [`references/install.md`](references/install.md)
- API 速查 → [`references/api.md`](references/api.md)
- **儀表板：整頁看 Calcs 與 Configuration、偵測改動前後的變化、請 subagent 檢查** → [`references/dashboard.md`](references/dashboard.md)
- **自己挖沒記載的用法** → [`references/exploring.md`](references/exploring.md)
- **把遊戲內的角色同步進 PoB**：用 `scripts/sync_character.py`（走 slot；只有登入匯入一種做法），
  **同步完的數字不能直接信，要照文件檢查**（舊天賦樹的角色會掉點）→ [`references/character-sync.md`](references/character-sync.md)
- poe.ninja 的 PoE2 角色與 META → `poe-ninja-builds` skill
