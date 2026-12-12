---
name: pob-operator
description: Drive Path of Building (POE1) from code — open a build, swap gems, change items or config, and read back any number PoB computes: DPS, effective HP, life/mana reservation, per-skill damage, trigger rates, crit, resistances. Use whenever a question needs PoB's real maths instead of a website's summary — comparing gem or support setups, sweeping combinations, working out what a build would do after a change, or analysing a poe.ninja character beyond the handful of stats its page shows. It runs the user's own installed PoB, so the numbers match what they see on screen. NOT for prices (poe-trade-query) or popularity/META statistics (poe-ninja-builds).
allowed-tools: Bash(python:*) Bash(py:*) Read Grep Glob Write Edit AskUserQuestion
---

> POE1 only（PoB Community）｜最後實測：**2026-09-05**，PoB **v2.67.2**
> PoE2 版的 PoB（`Path of Building Community (PoE2)`）由另一個 skill `pob2-operator` 負責，入口資料夾是 `pob2-headless`。
> **兩邊完全獨立**（程式、入口、slot 清單、文件各自一份），本檔的內容不得套用到 PoE2。

# 操作 Path of Building

> **命名**：這個 skill 叫 `pob-operator`；它要找的**入口資料夾**叫 `pob-headless`。
> 兩者不同，別搞混。（headless 只是實作方式——不開視窗，直接跑 PoB 的計算引擎。）

用 Python 驅動**使用者本機已安裝的 PoB GUI**，程式化讀取它算出來的任何數值。

不是另一份 PoB，也不是重寫的計算器——載入的就是桌面版自己在跑的那些 Lua 檔案，
**同一套計算引擎**，所以數字與使用者螢幕上看到的一致。

---

## Step 1：先確認入口在哪（每個 session 第一次使用時做）

需要的是一個 `pob-headless` 資料夾（裡面有 `pob.py`）。**依序**找：

1. **記憶**：如果有記過入口路徑，直接用（但仍要確認資料夾還在）。
2. **掃檔案系統**：從當前工作目錄往上、以及它的同層找 `pob-headless`：

   ```bash
   ls -d ./pob-headless ../pob-headless ../../pob-headless 2>/dev/null
   ```

   找到後確認 `pob.py` 與 `headless_boot.lua` 都在。

3. **都找不到 → 問使用者**，用 AskUserQuestion 給兩個選項：
   - 「請幫我安裝 headless」→ 走 [`references/install.md`](references/install.md)
   - 「我已經安裝過了，路徑在……」→ 用他給的路徑

**不要自己猜路徑硬跑**，也不要因為找不到就自作主張安裝——安裝會在使用者磁碟上建資料夾，先問。

確認入口後，之後所有指令都在那個資料夾裡跑：

```bash
cd <入口>/pob-headless && python slot.py list
```

### 入口的程式以 `template/` 為準（每個 session 第一次使用時比對一次）

入口根目錄的 `pob.py`、`slot.py`、`make_boot.py`、`README.md` 是這個 skill `template/` 的**副本**；
正本在 skill 裡（有版控）。改動一律改正本，入口那份不要直接改。每個 session 第一次用之前比對，不同或缺少就用正本覆蓋：

```bash
T="<skill 目錄>/template"; E="<入口>/pob-headless"
for f in pob.py slot.py make_boot.py README.md; do
  cmp -s "$T/$f" "$E/$f" || { cp "$T/$f" "$E/$f" && echo "updated $f"; }
done
```

覆蓋 `slot.py` 時已經在跑的 slot 仍是舊程式（要等它休眠或 `sleep` 後重新喚醒才換新）；
指令行為怪怪的就先 `python slot.py -s <slot> sleep` 再試。
`headless_boot.lua` 不在此列——它是 `make_boot.py` 依 PoB 版本產生的，不是副本。

---

## 背景：為什麼這件事做得到

### PoB 的結構

PoB 是 **Lua 程式 + 一顆 C++ host DLL**：

```
Path of Building.exe  →  SimpleGraphic.dll  →  Launch.lua  →  Modules/*.lua
                          （host）              （入口）        （計算引擎）
```

`SimpleGraphic.dll` 名字叫「圖形」，實際上提供了所有 Lua 5.1 做不到的事：繪圖、
檔案系統、剪貼簿、計時、**壓縮**（內嵌 zlib）。Lua 那層只寫邏輯。

### headless 是官方提供的另一個入口

PoB repo 裡有 `src/HeadlessWrapper.lua`，把 `SimpleGraphic.dll` 換成 Lua 空殼，
然後照樣 `dofile("Launch.lua")`。官方自己的 CI 就用它跑整套 `spec/` 測試。
（2.67.2 之後空殼搬到另一個檔 `src/_SimpleGraphic.def.lua`，由 wrapper 載入；兩個檔都只在 repo 裡，
`make_boot.py` 會一起抓並合成一個開機檔。）

**這個 skill 的做法**：把（修補過的）wrapper 放在 `pob-headless/`，用 Python ctypes
掛載 PoB 安裝目錄的 `lua51.dll`（LuaJIT 2.1）當直譯器，工作目錄設在安裝目錄，
以絕對路徑載入 wrapper。它的 `dofile("Launch.lua")` 因此抓到 GUI 版自己的入口。

```
pob.py  →  安裝目錄的 lua51.dll  →  headless_boot.lua  →  安裝目錄的 Launch.lua
                                    （在 pob-headless/）    （從這裡開始就是 GUI 版本體）
```

**結果：本機只有一份 PoB，它自動更新後 headless 立刻同步。**

### 不會動到使用者的安裝

`headless_boot.lua` 住在 `pob-headless/`，不放進安裝目錄。唯一的寫入是
`Data/TimelessJewelData/*.bin`（永恆珠寶快取），而那是 GUI 版自己也會產生的檔案。

要驗證安裝沒被破壞，用 PoB 自己的 `manifest.xml`（內含每個檔案的 SHA-1）比對。

---

## 預設用法：slot（常駐引擎，不要每次重開 PoB）

PoB 開機一次要 5~13 秒、佔 300~400 MB。`slot.py` 讓引擎常駐，之後每個指令約 0.2 秒。
**單純讀值、載入、改一點再讀，一律用 slot 指令，不要為此寫腳本檔。**

```bash
python slot.py list                                   # 先看有哪些 slot（執行中／休眠、佔用、載了哪份 build）
python slot.py new --name <你取的名字> --load "…\Builds\x.xml"   # 印出自動產生的 id（pob-xxxx）
python slot.py -s <id或名字> eval "return tostring(build.calcsTab.mainOutput.Dex)"
python slot.py -s <id或名字> eval --file change.lua    # Lua 較長或引號麻煩時寫成檔案
python slot.py -s <id或名字> eval "…" --out result.txt # 回傳值寫進檔案（UTF-8）而不是印出來
python slot.py -s <id或名字> load other.xml            # xml 或存著分享碼的檔案都可以
python slot.py -s <id或名字> recalc | export [--out f] | snapshot | sleep | close
```

**讀值與修改一律走 `eval`**——CLI 刻意不包「讀某欄位」「搜欄位」這類便利指令：PoB 更新頻繁，
包得越多越容易壞。Lua 怎麼寫看 [`references/api.md`](references/api.md)。

規則：

- **先 `list` 再決定**。載的正是你要的 build、而且是你自己這次工作建立的 slot → 直接用；
  否則 `new` 一個。**不要動別人的 slot**（別的 agent 可能正改到一半），看名字與 build 判斷。
- **`new` 時取一個認得出來的名字**（例如 `flicker-upgrade`），之後所有指令都帶 `-s`。
  沒有預設 slot，漏了 `-s` 會直接報錯（也可設環境變數 `POB_SLOT`）。
- **閒置 10 分鐘會自動休眠**：把當下的 build 匯出成分享碼存到
  `<入口>/.pob-operator/<id>-<時間戳>.code`，然後行程結束、記憶體全部歸還。
  下次對它下指令會自動喚醒並還原（多等一次開機），不用手動處理。
  記憶體超過 800 MB 也會在請求做完後走同一條路。
- **休眠只保存 build 本身**（PoB 存檔會存的東西：天賦、裝備、寶石、設定）。
  用 `eval` 定義的 Lua 全域變數、直接塞進 modDB 的東西**不會**跟著回來。
  喚醒時若主要數值與休眠前不同，會另起一行印 `WARNING: slot … came back different…`，看到就要查。
- **不要把 slot 印在 stderr 的訊息濾掉**（`grep -v`、`2>/dev/null`）。`slot … booting PoB`、`restored …`、`WARNING: …`
  代表引擎在你的腳本跑到一半時重啟過：之前用 `eval` 定義的 Lua 函式與全域變數（含 `Dash`）都沒了，
  要重新載入。長腳本裡把自訂的 Lua 函式寫成「每次用之前先確認存在、不在就重新定義」。
- **工作結束、不會再用就 `close`**（會留最後一份快照）。只是暫時不用就放著讓它自己休眠。
- 要大量量測（幾十上百個候選）仍然可以寫腳本，但在腳本裡用
  `from slot import Slot; p = Slot("<名字>")`——介面與 `PoB()` 相同
  （`eval`／`load_build`／`load_build_code`／`recalc`／`export_code`），不必再付開機。

`.pob-operator/` 的位置固定在入口資料夾裡（不是當前工作目錄），所以整台機器的 agent 看到同一份清單。
`slots/` 是每個 slot 的狀態、`logs/` 是引擎輸出（喚醒失敗時看這裡）、`*.code` 是快照（每個 slot 留最近 20 份，
要找回舊狀態就 `load` 那個檔）。

## 先看全貌：儀表板（Calcs 與 Configuration 整頁）

玩家打開 PoB 就看到整個面板；你只看得到自己問的那幾個數字，**沒問的東西對你來說不存在**。
只讀 `mainOutput` 的總數很容易把有條件的加成當真（實例：設定只覆寫了空綠洞，裝備上的白洞仍被算成 +36% 全抗）。

```bash
python slot.py -s <slot> eval --file "<skill 目錄>/scripts/dashboard.lua"   # 每個引擎載入一次
python slot.py -s <slot> eval "return Dash.calcs()"                         # Calcs 整頁數值＋側邊欄警告（約 8,000 字元）
python slot.py -s <slot> eval "return Dash.config()"                        # 設定頁目前顯示的選項、值、為什麼出現（約 5,000 字元）
python slot.py -s <slot> eval "return Dash.calcs{sections={'Resists'}, breakdown={'Resists'}}"   # 指定區塊＋來源表
python slot.py -s <slot> eval "return Dash.all()" --out .pob-operator/dash/<slot>-before.txt   # 改動前存一份
python slot.py -s <slot> eval "return Dash.all()" --out .pob-operator/dash/<slot>-after.txt    # 改動後再存一份
git -c core.autocrlf=false diff --no-index -U0 .pob-operator/dash/<slot>-before.txt .pob-operator/dash/<slot>-after.txt
```

- **載入 build、開始分析前**：`Dash.calcs()` 與 `Dash.config()` 各讀一次。
- **分配任何數值預算前**（補抗性、屬性、命中…）：展開該區塊的來源表，Notes 欄有字的列是有條件的來源，先確認成立。
- **每組改動前後**：各存一份 `Dash.all()`，用 `git diff --no-index` 列出差異。腳本只列差異、不替你判斷；
  差異對流派有什麼影響由你自己想（存檔用 `--out`，不要用 shell 的 `>`）。
- **調整過程中時不時請 subagent 做一次整頁檢查**，只把結論拿回來。違和感要反覆看才看得出來，
  但整頁內容在主對話裡讀幾輪就會塞滿上下文；slot 是常駐的，subagent 用同一個 slot 名字就看得到你當下的狀態。

怎麼讀輸出、什麼時候看、怎麼交代 subagent → [`references/dashboard.md`](references/dashboard.md)

## `pob.py` 是底層，不要直接用

`pob.py` 裡的 `PoB()` 是 slot 引擎行程內部在用的東西：每呼叫一次就開一個新的 PoB（5~13 秒、300~400 MB）。
**查值、載入、改動、寫腳本，一律經過 slot**（上面的指令，或腳本裡的 `Slot("<名字>")`）。

只有一種情況才直接用 `PoB()`：要同時開很多個引擎做平行計算，而且開很多個 slot 不合用。
那種情況先跟使用者確認（記憶體會成倍佔用），不要自己決定。

`python pob.py ["路徑\某個build.xml"]` 這個命令列只用在安裝後的驗證（見 `references/install.md`）。

**欄位名、怎麼換寶石、怎麼改設定、怎麼選技能 part** → [`references/api.md`](references/api.md)
（裡面的範例都是純 Lua，直接送進 `slot.py eval`。）

### 產出寫哪裡

**跑分析產生的任何東西——腳本、量測 json、報告、log——一律寫進
`<入口>/pob-headless/output/`，不要丟在入口根目錄。** 根目錄只該有
`pob.py`、`slot.py`、`make_boot.py`、`headless_boot.lua`、`README.md`、`cache/`、`output/`、
`.pob-operator/`（外加 Python 自己產生的 `__pycache__/`）。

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

**任何文件都不得引用 `output/` 裡的檔案。** 這包含所有 skill 的 `SKILL.md`、`references/`、`knowledge/`、
記憶與 `CLAUDE.md`：不寫檔名、不寫路徑、不寫「現成的腳本在 `output/…`」。文件只能介紹 `output/` 這個資料夾的用途。
`output/` 沒有版控、隨時會被清空，被文件指到的東西等於不存在。

- 固化經驗時，寫的是**做法**（呼叫 PoB 的哪個功能、要注意什麼、踩過什麼坑），不是「某支腳本在哪裡」。
- 做法短的直接把程式片段寫進文件；長到寫不進去、又確實會反覆用，就向使用者提議收進 skill 的 `scripts/`，
  **他同意並收進去之後**，文件才可以引用（指向 skill 裡的路徑）。
- 開始工作時也不要去 `output/` 找舊腳本當範本——那裡的東西多半是用舊寫法（各自 `PoB()` 開機）寫的。
  要怎麼做以這份 skill 為準。

---

## 一定要知道的坑

**PoB 的資料檔不是詞綴池或權重的來源。** `Data/Mod*.lua` 裡有 `weightKey`／`weightVal`，看起來能拿來算
「這個基底骰到某詞綴的機率」，但它收錄了絕版與實際骰不出來的條目，加總出來的分母是錯的
（實例：Searching Eye Jewel 的後綴總權重，PoB 資料是 47,775，poedb 是 38,875）。
詞綴能不能骰、每一階的物品等級與權重，一律用 `poedb-mods` skill 查，數字有出入時以 poedb 為準。
PoB 只用來算它擅長的事：把已經存在的裝備放上去算數值。

**PoB 的輸出是緩衝的**，Lua 的 `ConPrintf` 會在行程結束時才一次沖出來，
所以終端機上的訊息順序**不代表實際執行順序**。要判斷時序請用 Python 端的 print。

**改完一定要 `recalc()`**，否則 `mainOutput` 還是舊的。改寶石還要先
`build.skillsTab:ProcessSocketGroup(sg)`。

**`mainOutput` 在 build 載入前是 `nil`**，`load_build*()` 已經內建 recalc，
但 `newBuild()` 之後要自己叫一次。

**Lua 端沒有 `Inflate()` / `Deflate()`。** 壓縮原本由 `SimpleGraphic.dll` 提供，
headless 丟掉那顆 DLL 就一起沒了；而且**無法用 ctypes 回呼補上**——LuaJIT 在
ctypes 回呼回傳值時必定存取違規（回傳 0 個值正常，回傳 ≥1 個就當掉）。
實務上不影響：`load_build_code()` / `export_code()` 都在 Python 端做編解碼，
失去的只有 PoB 自己的 UI 匯入路徑（`ImportTab` / `CompareTab` / `PartyTab`），headless 用不到。

**沒有官方 API 文件，`api.md` 也只收了實際用過的東西**——光 `mainOutput`
就有 740 個欄位，收錄的遠不到零頭。**這是預期狀態，不是缺陷**：需要沒記載的
功能時自己挖，挖到了寫回 `api.md`。

底氣來源：**使用者的安裝目錄就是完整的 Lua 原始碼**，而且執行中的物件都能即時列舉。

```bash
grep -rn "Manaforged" "$APPDATA/Path of Building Community/Modules/CalcTriggers.lua"
```

三種手法（runtime 列舉 / grep 原始碼 / 差分比對）與可直接套用的 recipe
→ [`references/exploring.md`](references/exploring.md)

**本機沒有 PoB 的原始碼 repo**（這個設計刻意不 clone）。`spec/` 那些官方 API
用例要上 GitHub 查；但 `Modules/`、`Classes/`、`Data/` 安裝目錄裡都有，
本機的更快也更準——版本一定對得上。

---

## 相關

- 首次安裝 → [`references/install.md`](references/install.md)
- API 速查 → [`references/api.md`](references/api.md)
- **儀表板：整頁看 Calcs 與 Configuration、偵測改動前後的變化、請 subagent 檢查** → [`references/dashboard.md`](references/dashboard.md)
- **自己挖沒記載的用法** → [`references/exploring.md`](references/exploring.md)
- 星團珠寶（天賦排位機制、程式化建立與配點） → [`references/cluster-jewels.md`](references/cluster-jewels.md)
- **把遊戲內的角色同步進 PoB**：用 `scripts/sync_character.py`（走 slot；登入匯入優先、公開角色匯入當退路），
  **同步完的數字不能直接信，要照文件檢查** → [`references/character-sync.md`](references/character-sync.md)
- 抓 poe.ninja 角色的 import code → `poe-ninja-builds` skill（角色頁上有個
  `<input>`，值以 `eN` 開頭就是），配 `playwright-cli` 取值
