# 首次安裝 pob2-headless

> POE2｜最後實測：**2026-12-12**，PoB-PoE2 **v0.25.0**
> 只有第一次需要。裝好之後每個 session 只要找得到入口資料夾就能直接用。

目標：在使用者本機建立一個 `pob2-headless/` 入口資料夾，**依賴他已安裝的 PoB (PoE2) GUI**，
不複製第二份 PoB。這個入口**只給 PoE2 用**；PoE1 有自己的入口（`pob-headless`）與自己的安裝流程，互不相干。

---

## Step 1：確認 PoB (PoE2) GUI 已安裝

預設路徑：

```bash
ls "$APPDATA/Path of Building Community (PoE2)/Launch.lua"
```

找不到就從登錄檔找（名稱要**完全等於** `Path of Building Community (PoE2)`；少了 `(PoE2)` 的是 PoE1 版）：

```powershell
Get-ItemProperty 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
                 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
                 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
  Where-Object DisplayName -eq 'Path of Building Community (PoE2)' | Select-Object DisplayName, InstallLocation
```

**都找不到 → 停下來請使用者先安裝 PoB (PoE2)**（<https://pathofbuilding.community/>），不要嘗試自己下載安裝。

### 確認位元數相符

`pob.py` 用 ctypes 掛載 PoB 的 `lua51.dll`，**Python 與該 DLL 必須同為 64 位元**。
把下面存成檔案再用 python 執行（不要用 heredoc）：

```python
import struct, os
print('python bits:', struct.calcsize('P') * 8)
p = os.path.join(os.environ['APPDATA'], 'Path of Building Community (PoE2)', 'lua51.dll')
d = open(p, 'rb').read(0x400)
off = struct.unpack_from('<I', d, 0x3c)[0]
print('dll:', {0x14c: 'x86 (32-bit)', 0x8664: 'x64 (64-bit)'}.get(struct.unpack_from('<H', d, off + 4)[0]))
```

不相符就換一個相符的 Python（通常是裝 64 位元版）。

---

## Step 2：問使用者要裝在哪

用 AskUserQuestion，給三個選項：

| 選項 | 說明 |
|---|---|
| **跟當前工作專案並列在同一層（推薦）** | 例如專案在 `D:\work\myproj`，就建 `D:\work\pob2-headless`。跟專案分離，但好找 |
| 和 PoB 應用程式資料夾同一層 | 例如 `%APPDATA%\pob2-headless`。靠近它依賴的東西 |
| 其他位置 | 由使用者指定 |

資料夾名稱固定叫 `pob2-headless`（skill 的 Step 1 靠這個名字找）。**不要裝進既有的 `pob-headless` 裡**，那是 PoE1 的。

---

## Step 3：建立入口

把這個 skill 的 `template/` 複製過去（**不要手打重抄**）：

```bash
D="<選定路徑>/pob2-headless"
mkdir -p "$D/output"
cp "<skill 目錄>/template/pob.py"        "$D/"
cp "<skill 目錄>/template/slot.py"       "$D/"
cp "<skill 目錄>/template/make_boot.py"  "$D/"
cp "<skill 目錄>/template/README.md"     "$D/"
```

`README.md` 是給**人**看的——使用者之後打開這個資料夾，要知道它是什麼、會不會動到 PoB、能不能刪。
`output/` 是產出的落腳處（一次性的腳本與結果，可隨時清空）。

`pob.py` 會自己找 PoB 安裝位置，依序是：`POB2_INSTALL` 環境變數 →
預設的 `%APPDATA%\Path of Building Community (PoE2)` → 解除安裝登錄檔。**不需要手改路徑。**

如果使用者的安裝在很特別的地方而三種都找不到，讓他設環境變數：

```bash
setx POB2_INSTALL "D:\wherever\Path of Building Community (PoE2)"
```

---

## Step 4：產生開機入口

```bash
cd "<選定路徑>/pob2-headless" && python make_boot.py
```

它會：讀安裝目錄 `manifest.xml` 拿版本號 → 從 GitHub（`PathOfBuilding-PoE2` repo）抓對應 tag 的
`HeadlessWrapper.lua` 與 `_SimpleGraphic.def.lua`（快取到 `cache/`）→ 把後者內嵌進前者、
補上用 `zlib1.dll` 實作的 `Inflate()`／`Deflate()` → 產生單一檔案 `headless_boot.lua`。

預期輸出：

```
installed PoB (PoE2) version: 0.25.0
fetching https://raw.githubusercontent.com/.../PathOfBuilding-PoE2/v0.25.0/src/HeadlessWrapper.lua
fetching https://raw.githubusercontent.com/.../PathOfBuilding-PoE2/v0.25.0/src/_SimpleGraphic.def.lua
wrote .../headless_boot.lua (714 lines)
```

**抓不到檔案時**（沒網路、或該版本沒有對應 tag）：請使用者從
<https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2> 下載 `src/` 底下那兩個檔，然後
`python make_boot.py 路徑/HeadlessWrapper.lua 路徑/_SimpleGraphic.def.lua`。

**報 `its layout changed, read it and adapt`**：上游又改了 wrapper 的結構。打開 `cache/` 裡剛抓的檔看它現在怎麼載入
host 空殼，改 skill 裡的 `template/make_boot.py`（正本），再複製到入口重跑。

---

## Step 5：驗證

```bash
cd "<選定路徑>/pob2-headless" && python pob.py
```

預期看到：

```
PoB installation : C:\Users\...\AppData\Roaming\Path of Building Community (PoE2)
version          : 0.25.0
lua              : Lua 5.1 / LuaJIT 2.1.xxxxxxxxxx
```

有 build 檔的話再測一次完整計算：

```bash
python pob.py "$USERPROFILE/Documents/Path of Building (PoE2)/Builds/<某個>.xml"
```

應該印出 `RESULT skill=... TotalDPS=... Life=... Mana=... Spirit=... EHP=...`。
**請使用者用 GUI 開同一份 build 對一下數字**——對得上才算裝好。

### 確認沒有破壞使用者的安裝

存成檔案再用 python 執行：

```python
import hashlib, os, re
P = os.path.join(os.environ['APPDATA'], 'Path of Building Community (PoE2)')
man = open(os.path.join(P, 'manifest.xml'), encoding='utf-8').read()
bad = miss = n = 0
for m in re.finditer(r'<File\b[^>]*/>', man):          # 屬性順序不固定，分開抓
    tag = m.group(0); n += 1
    name = re.search(r'name="([^"]+)"', tag).group(1).replace('{space}', ' ')
    sha = re.search(r'sha1="([^"]+)"', tag).group(1)
    fp = os.path.join(P, name.replace('/', os.sep))
    if not os.path.exists(fp): miss += 1; continue
    d = open(fp, 'rb').read()
    if hashlib.sha1(d).hexdigest() != sha and hashlib.sha1(d.replace(b'\n', b'\r\n')).hexdigest() != sha:
        bad += 1
print('PoB 擁有的檔案 %d 個 | 被改過 %d | 遺失 %d' % (n, bad, miss))
```

**被改過與遺失都應該是 0**（實測：1,806 個檔案，0／0）。不是 0 就要停下來查原因，不要繼續。

---

## Step 6：問使用者要不要記住路徑

裝好之後問一句（不強求）：

> 要不要我記住這個位置？這樣之後新的對話就不用重新找入口資料夾。

答應的話寫一條 `reference` 型 memory。**只記位置，並明講要先載入 skill**——
不要列入口裡有哪些檔案、不要寫 PoB 版本號、不要寫任何操作方式：

```markdown
---
name: pob2-headless-entry
description: pob2-headless（PoE2）入口資料夾的位置；只是位置，用 PoB (PoE2) 前要先載入 pob2-operator skill
metadata:
  type: reference
---

pob2-headless 入口在 `<實際路徑>`（PoE2 專用；PoE1 的入口是另一個，見 [[pob-headless-entry]]）。

**這條記憶只記位置。** 要用 PoB (PoE2) 一律先載入 `pob2-operator` skill，操作方式以 skill 為準；
不要拿到路徑就直接進資料夾找腳本來跑。
```

別忘了在 `MEMORY.md` 加一行指標，那一行同樣要帶「用之前先載入 pob2-operator skill」。

---

## 之後的維護

**PoB 自己跳更新就好，headless 不用動。**

唯一例外：PoB 改了 `HeadlessWrapper.lua` 或 `_SimpleGraphic.def.lua`（通常表現為開機時
`attempt to call a nil value` 或找不到某個 host function）——重跑 `python make_boot.py` 即可。
PoB 大版本更新後順手重跑一次也不吃虧。
