# pob2-headless

以無介面方式驅動**本機已安裝的 Path of Building Community (PoE2)**，
用 Python 讀取它算出來的任何數值。

**不是第二份 PoB。** 它載入的就是桌面版自己在跑的那些檔案，所以 PoB 自動更新後
這裡立刻同步，不需要維護第二份 checkout。

由 `pob2-operator` skill 建立與使用。**只管 PoE2**；PoE1 是另一個 skill（`pob-operator`）
與另一個資料夾（`pob-headless`），兩邊的程式、狀態、slot 清單完全分開。

```
pob.py              Python host：掛載 PoB 的 LuaJIT，載入 build，讀數值
slot.py             常駐引擎（slot）：開一次、之後每個指令 0.2 秒
make_boot.py        產生 headless_boot.lua
headless_boot.lua   開機入口（產生物，不要手改）
cache/              下載的官方 HeadlessWrapper.lua 與 _SimpleGraphic.def.lua，依版本存放
output/             分析產出的暫存區（可隨時清空）
.pob2-operator/     slot 的狀態、引擎 log、休眠時存下的分享碼快照
```

## 用法

```bash
python slot.py list                                  # 有哪些 slot、各佔多少記憶體
python slot.py new --name my --load "路徑\某個build.xml"
python slot.py -s my eval "return tostring(build.calcsTab.mainOutput.Spirit)"   # 讀數值
python slot.py -s my close                           # 用完關掉
```

每個 slot 是一個常駐的 PoB 行程（約 300~450 MB）。**閒置 10 分鐘會自動休眠**：
把當下的 build 存成 `.pob2-operator/<id>-<時間戳>.code` 後結束行程、歸還記憶體，
下次再對它下指令時自動開機還原。想立刻收回記憶體：`python slot.py -s <id> sleep`。
`.pob2-operator/` 整個刪掉也沒關係（先確認 `slot.py list` 沒有執行中的 slot），
失去的只是休眠快照。

腳本裡要用的話連到同一個 slot，不要另外開一個 PoB：

```python
from slot import Slot
p = Slot("my")
p.load_build(r"...\Builds\某個build.xml")
p.eval("return tostring(build.calcsTab.mainOutput.TotalDPS)")
p.recalc()                   # 改完任何東西都要重算
```

`pob.py` 是 slot 內部用的底層；`python pob.py ["某個build.xml"]` 只用來確認安裝正常。
完整的用法與坑：見 `pob2-operator` skill。

只收 PoE2 的 build（存檔根標籤是 `<PathOfBuilding2>`）；拿 PoE1 的檔案來載入會直接報錯。

## 它會不會動到我的 PoB？

**不會。** `headless_boot.lua` 住在這個資料夾，不放進安裝目錄；工作目錄才設在
安裝目錄，所以它的 `dofile("Launch.lua")` 抓到的是 PoB 自己的入口。

要自己驗證，用 PoB 的 `manifest.xml`（內含每個檔案的 SHA-1）比對，
「被改過」與「遺失」都應該是 0。

## 更新

**PoB 自己跳更新就好，這裡不用動。**

唯一例外：PoB 改了 `HeadlessWrapper.lua` 或 `_SimpleGraphic.def.lua`（通常表現為開機時
`attempt to call a nil value`）——重跑 `python make_boot.py`。PoB 大版本更新後
順手重跑一次也不吃虧。

## 安裝路徑

`pob.py` 自己找 PoB，依序是 `POB2_INSTALL` 環境變數 → 預設的
`%APPDATA%\Path of Building Community (PoE2)` → 解除安裝登錄檔（名稱完全相符才算，不會抓到 PoE1 版）。

## 壓縮

`Inflate()` / `Deflate()` 原本由 `SimpleGraphic.dll` 提供，headless 沒有那顆 DLL。
開機檔用 LuaJIT 的 FFI 直接綁安裝目錄的 `zlib1.dll` 補上，所以 Lua 端這兩個函式可以正常用。

## 這個資料夾可以刪嗎

可以。刪掉不影響 PoB 本體，重裝只要再跑一次 `pob2-operator` skill 的安裝流程。
唯一要留意的是 `output/` 裡如果有還想保留的分析結果。
