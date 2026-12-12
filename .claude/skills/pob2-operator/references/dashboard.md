# 儀表板：用玩家的視角看 PoB（PoE2）

> POE2｜最後實測：**2026-12-12**，PoB-PoE2 **v0.25.0**，build：Monk／Acolyte of Chayula，主技能 Comet（觸發）
> 召喚物、圖騰、持續傷害類的 build **尚未實測**，顯示的區塊會不同。

玩家打開 PoB，整個面板、警告、設定頁有哪些選項，全都攤在眼前；AI 只看得到自己問的那幾個數字。
**API 回傳的資訊並不比 UI 少，落差在「沒問就不存在」。** 這份腳本把 Calcs 分頁與 Configuration 分頁
照 UI 的樣子整頁輸出成文字，用來補上那一眼。

它不重算任何東西：區塊清單、每格的格式、滑鼠停留時的來源表、每個設定選項「要不要顯示」，
全部是呼叫 PoB 自己的程式得到的，所以內容與 UI 一致。

腳本：[`../scripts/dashboard.lua`](../scripts/dashboard.lua)

---

## 用法

每個引擎載入一次，之後直接呼叫：

```bash
python slot.py -s <slot> eval --file "<skill 目錄>/scripts/dashboard.lua"
python slot.py -s <slot> eval "return Dash.calcs()"
python slot.py -s <slot> eval "return Dash.config()"
```

看到 `attempt to index global 'Dash' (a nil value)` 代表 slot 休眠後被喚醒過（Lua 全域變數不會跟著回來），
重新 `eval --file` 一次即可。

| 呼叫 | 內容 | 大小（實測） |
|---|---|---|
| `Dash.calcs()` | Calcs 分頁每一格的數值，開頭附主技能與側邊欄警告 | 約 6,300 字元、275 行 |
| `Dash.calcs{breakdown={'Resists','Attributes'}}` | 同上，並展開標題含這些字的區塊的來源表 | 視區塊而定 |
| `Dash.calcs{sections={'Resists'}, breakdown={'Resists'}}` | 只印指定區塊 | 幾千字元 |
| `Dash.calcs{breakdown=true}` | 全部展開 | 很大，**不要讀進主對話** |
| `Dash.config()` | 設定頁**目前顯示**的選項、值、是否改過、為什麼出現 | 約 4,100 字元、100 行 |
| `Dash.all()` | 設定頁＋Calcs 接在一起，給存檔比對用（參數同 `Dash.calcs`） | 約 373 行 |

腳本只負責**照實列出**，不判斷哪個差異重要、也不替差異分類——那是讀的人要想的事。

區塊標題用**片段比對、不分大小寫**，想知道有哪些標題就看 `Dash.calcs()` 輸出裡 `== ` 開頭的行。
實測 build 出現的區塊（PoE2 特有的用粗體）：Skill Hit Damage、Attack/Cast Rate、Crits、Ignite、Non-Damaging Ailments、
Attributes、Life、Mana、**Spirit**、Energy Shield、**Runic Ward**、Resists、Armour、Evasion、Block、Dodge、**Deflection**、
Flasks、**Charms**、Rage、Charges、Stun Duration、Damage Taken、Effective "Health" Pool、Maximum Hit Taken…

---

## 怎麼讀

### Calcs

```
Build: 0.5 test2 | level 93 | main skill: Comet (socket group 6)
Sidebar warnings: none
== Spirit  64/220
== Resists  77+1/78+14/76+9
Fire Resist: 77% (+1%)
    > sources of Fire Resist
      Min: -200%
      Max: 77%
      Total: 78%
      Value | Stat | Source | Source Name
      +75 base | Fire Resist Max | Base |
      +2 base | Fire Resist Max | Item | Sunsplinter, Array Buckler
      +40 base | Fire Resist | Item | Honour Keep, Flowing Raiment
      +10 base | Fire Resist | Quest | Act 3: Jiquani's Machinarium
      -60 base | Fire Resist | Base |
      +9 base | Elemental Resist | Item | Vortex Coil, Prismatic Ring
```

- **沒出現的區塊＝這份 build 不適用**（PoB 自己決定不畫）。所以區塊的出現與消失本身就是訊號。
- 來源表有時會多一欄 **Notes**；那一欄有字的列是**有條件的來源**（每顆球、近期做過某事…）。
  分配任何預算之前，先確認這些列在實戰中成立——上限已滿不代表來源是真的。
- 區塊標題後面的數字是摘要：`77+1` 是「抗性 77%、超出上限 1%」，`64/220` 是「未保留／總量」。
- 最上面的 `Sidebar warnings` 是 PoB 側邊欄底部的紅字警告。

### Configuration

```
Configuration: 91 of 572 options shown, 13 changed from default (* = changed, <- = what makes it relevant)
== General
* Are you always on Full Mana? = ON  (default off)   <- Skill:SupportZenithPlayerTwo
== Skill Options
  Purple Flames collected: = 10   <- ifSkill=Into the Breach
== When In Combat
* Do you use Power Charges? = ON  (default off)
  Have you Crit Recently? = -   <- Tree: Evocational Practitioner
* Has a Minion Died Recently? = ON  (default off)   <- Tree: Empowering Remains
```

- PoB 只在 build 裡有東西引用某個條件時才顯示對應選項。**清單本身就是「這份 build 在乎哪些狀態」。**
- `*` 是被改過的；沒有 `*` 但帶 `<-` 的，是**build 用得到卻沒設定**的選項——逐項想一遍該不該開，
  陌生流派尤其要做。
- `<-` 後面是讓這個選項出現的來源（裝備、天賦、技能）。UI 上這個資訊只有開發者模式看得到。
- 結尾若有 `SET BUT NOT SHOWN`：值被改過，但 build 裡已經沒有東西用到它，多半是換裝後留下的殘值。

---

## 比對前後差異：存檔，再用 `git diff`

儀表板是一列一行、順序固定的文字，所以直接存成檔案用 git 比：

```bash
# 在入口資料夾（pob2-headless）裡跑；--out 會自己建資料夾，寫成 UTF-8
python slot.py -s <slot> eval "return Dash.all()" --out .pob2-operator/dash/<slot>-before.txt
# ……改動，recalc……
python slot.py -s <slot> eval "return Dash.all()" --out .pob2-operator/dash/<slot>-after.txt

git -c core.autocrlf=false diff --no-index --stat .pob2-operator/dash/<slot>-before.txt .pob2-operator/dash/<slot>-after.txt
git -c core.autocrlf=false diff --no-index -U0    .pob2-operator/dash/<slot>-before.txt .pob2-operator/dash/<slot>-after.txt
```

- **用 `--out` 存檔，不要用 shell 的 `>`**：PowerShell 的 `>` 會把檔案轉成 UTF-16，git 會把它當成二進位檔。
- `--no-index` ＝比兩個任意檔案，不必在 git 倉庫裡。**有差異時 exit code 是 1，不是錯誤。**
- `-c core.autocrlf=false` 只是為了不印換行符號的警告。`-U0` 不帶前後文、最省字；要看差異落在哪個區塊就改 `-U1` 或拿掉。
- 檔名自己取，建議 `<slot 名>-<階段>.txt`。檔案在磁碟上，slot 休眠不影響；可以留很多份，
  也可以拿兩個不同 slot、兩份不同 build 的存檔來比（例如自己的 build 對作者的 build）。
- 想連來源表的變化一起比，存檔時就展開：`Dash.all{breakdown={'Resists','Attributes'}}`（兩份要用相同參數）。
- `.pob2-operator/dash/` 裡的檔案用完可以刪，沒有東西依賴它們。

差異代表什麼、對流派有沒有影響，**由你自己判斷**；這裡刻意不定義規則。
換一件裝備就會讓輸出面幾十行一起動，那是正常的；多出或少掉的行、以及你沒預期會動的行，值得多想一下。

---

## 什麼時候看

| 時機 | 做什麼 |
|---|---|
| 載入一份 build、開始分析之前 | `Dash.calcs()` ＋ `Dash.config()` 各讀一次 |
| 要分配某個數值的預算之前（補抗性、補屬性、補精魂…） | 展開那個區塊的來源表，檢查有條件的列 |
| 做一組改動之前與之後 | 各存一份 `Dash.all()`，`git diff --no-index` 看差異 |
| 數字跟預期差很多 | 先懷疑設定頁，再看來源表 |

---

## 調整過程中，請 subagent 幫你做檢查

違和感通常不是看一次就看得出來的，要在調整過程中**反覆看**才會察覺；
但整頁儀表板每讀一次就是一萬字元上下，在主對話裡讀幾輪上下文就滿了。

所以：**主對話只讀 `git diff` 的結果與指定區塊；整頁的檢查交給 subagent，只把結論拿回來。**
slot 是常駐的，subagent 用同一個 slot 名字就能看到你當下的狀態，不必重新載入 build。

建議在這些時間點請 subagent 檢查一次：每完成一組改動（換完一輪裝備、改完一段天賦）、
要下結論或交付購買清單之前、以及你自己覺得數字「太好了」的時候。

給 subagent 的交代要包含：

- **slot 名字**與入口資料夾路徑（`pob2-headless`），以及「讀 `pob2-operator` skill 的這份 `dashboard.md`」。
- **這份 build 的意圖**：主技能、傷害與防禦各靠什麼、哪些設定是刻意的。不講意圖，它看不出哪裡違和。
- **從上次檢查到現在改了什麼**，以及你存過的儀表板檔名（讓它可以自己 `git diff` 任兩個階段）。
- **只准讀、不准改 slot**（不要 `load`、不要改裝備與設定）。它要存檔就用自己的檔名，不要覆蓋你的。
- **回報格式**：只列出有疑慮的項目，每項附上儀表板上的原文那一行；沒有就明講沒有。不要把儀表板貼回來。

請它特別看這幾類：

- 來源表裡有條件的列，條件在這份 build 的意圖下是否成立。
- 設定頁「用得到卻沒設定」與「改過但已不顯示」的選項。
- 上限已滿的數值（抗性、格擋…）實際超出多少、靠的是什麼；精魂是否保留到超出總量。
- 側邊欄警告。
- 跟 build 意圖對不上的來源（不該存在的加成、該有卻沒出現的加成）。

subagent 的結論是線索不是定論：它指出的每一項，回到主對話用指定區塊的來源表自己確認一次再動手。

---

## 限制

- 只涵蓋 Calcs 與 Configuration 兩個分頁。裝備、天賦、技能分頁沒有對應的輸出。
- Calcs 最上面「View Skill Details」的下拉（技能群組、主動技能、stat set、計算模式）是控制項不是數值，
  不會印出來；主技能改看輸出第一行。
- 沒有內建的差異分類（出現／消失／值改變）。現階段刻意不做，等累積夠多實例再考慮。
- 設定選項滑鼠停留時的說明文字沒有帶出來。
- 輸出是英文原文（PoB 介面語言），不翻譯。
