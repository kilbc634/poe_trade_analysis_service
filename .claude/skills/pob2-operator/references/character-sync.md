# 把遊戲內的角色同步進 PoB（PoE2）

> POE2｜最後實測：**2026-12-12**，PoB-PoE2 **v0.25.0**，遊戲資料版本 1.0.0；登入續期 **2026-12-16**，PoB-PoE2 **v0.26.0**（PoB 未開時續期、寫回 Settings.xml、續期後同步成功）
> 實測角色：一隻當季的 12 等 Duelist（完整匯入）、一隻 Early Access 的 95 等 Monk（舊天賦樹，掉點）。

## 用法

在入口資料夾（`pob2-headless`）裡跑：

```bash
S="<skill 目錄>/scripts/sync_character.py"

python "$S" --list                                        # 帳號下有哪些角色（名稱、等級、職業、聯盟）
python slot.py new --name <slot 名>                       # 還沒有 slot 的話
python "$S" --slot <slot> --character <角色名> --new --save "…\Builds\<英文檔名>.xml"      # 第一次：從空白 build 匯入並存檔
python "$S" --slot <slot> --character <角色名> --build "…\Builds\x.xml" --save "…\Builds\x.xml"   # 之後：匯入進既有的檔
```

| 參數 | 作用 |
|---|---|
| `--list` | 只列角色清單就結束 |
| `--new` | 先開一份空白 build 再匯入 |
| `--build FILE` | 先把這個檔載進 slot 再匯入（**保留它的設定頁**） |
| 兩個都沒給 | 匯入進 slot 目前載著的 build（腳本會印出它的名字） |
| `--save FILE` | 匯入後存檔並重新載入驗證；檔案已存在時先備份到 `.pob2-operator/sync/` |

存檔位置是 `%USERPROFILE%\Documents\Path of Building (PoE2)\Builds\`。
**檔名只能用英數**（腳本會擋）：PoB 的 build 清單顯示不了中文檔名。角色名是中文時自己取一個英文檔名，
照使用者既有的習慣是「版本＋描述」（例如 `1.0 duelist import.xml`）。角色名本身可以是中文，直接當參數傳就行。

---

## 原理

無頭模式沒有 PoB 自己的下載函式（那是圖形介面那一層提供的），所以「抓資料」在 Python 端做，
抓到的 JSON 再交給 PoB 匯入分頁的兩個函式。解析物品、對寶石、配天賦都還是 PoB 原本的邏輯，
跟使用者在匯入分頁按按鈕走的是同一段程式。

> 端點、標頭、欄位名稱對不上時，以安裝目錄裡的 `Classes/PoEAPI.lua`（請求怎麼發）和
> `Classes/ImportTab.lua`（回傳怎麼用）為準，核對後回來更新這裡與腳本。

**PoE2 只有登入匯入一種做法。** PoB (PoE2) 的匯入頁只有一個 realm（`poe2`），沒有「公開角色頁」那條路；
登入過期時由腳本續期，但只在 PoB 沒開的時候（見下）。

```
GET https://api.pathofexile.com/character/poe2              角色清單（{"characters":[…]}）
GET https://api.pathofexile.com/character/poe2/<角色名>     一隻角色（{"character":{…}}）
Authorization: Bearer <lastToken>
User-Agent: Path of Building/<PoB 版本號>
```

- User-Agent 照 PoB 自己的寫法（`Launch.lua`）。這支 API 跟交易站不同，**不要**套用 `.poe_cookies.json` 的瀏覽器 User-Agent。
- 頻率限制（實測回應標頭）：清單 10 秒 2 次、300 秒 5 次；單一角色 10 秒 5 次、300 秒 30 次。
  超過會被鎖 60～300 秒，**清單不要反覆抓**。

回傳的 `character` 物件直接就是匯入函式要的形狀：

| 欄位 | 內容 |
|---|---|
| `equipment` | 身上的裝備（藥劑與護符的 `inventoryId` 都是 `Flask`） |
| `skills` | 技能寶石，每個底下的 `socketedItems` 是輔助 |
| `jewels` | 天賦樹上的珠寶 |
| `passives.hashes` | 通用天賦點的節點編號 |
| `passives.specialisations` | 武器組天賦：`set1`、`set2` 各一串節點編號 |
| `passives.skill_overrides` | 屬性點選了哪一種屬性 |
| `passives.quest_stats` | 任務獎勵（見下面的坑） |
| `metadata.version` | 遊戲資料版本 |

匯入用的兩個函式**只收一個參數**，選項是讀匯入頁上的勾選框（跟 PoE1 的 PoB 寫法不同）：

```lua
local c = require("dkjson").decode(JSON_TEXT).character
local tab = build.importTab
tab.controls.charImportTreeClearJewels.state = true     -- Delete jewels
tab.controls.charImportItemsClearItems.state = true     -- Delete equipment
tab.controls.charImportItemsClearSkills.state = true    -- Delete skills
tab:ImportPassiveTreeAndJewels(c)      -- 天賦、珠寶、等級、任務獎勵設定、抗性懲罰
tab:ImportItemsAndSkills(c)            -- 裝備、技能
build.buildFlag = true; runCallback("OnFrame")
```

---

## 憑證在哪、怎麼碰

使用者在 PoB (PoE2) 的匯入頁登入授權後，PoB 把憑證寫在
`%USERPROFILE%\Documents\Path of Building (PoE2)\Settings.xml` 的 `<Accounts>` 標籤屬性裡：
`lastToken`（存取權杖）、`lastRefreshToken`（續期用）、`tokenExpiry`（到期時間，Unix 秒）。
**這跟 PoE1 的 PoB 是兩份各自的登入**，一邊登入過不代表另一邊有。

三條規矩：

1. **權杖的值不能進對話、不能印出來。** 檢查時只印「有沒有」和「還剩幾秒」。
   唯一可以寫入權杖的地方是 PoB 自己的 `Settings.xml`（續期後寫回），其他檔案一律不行，
   包括備份——所以續期前不備份 `Settings.xml`。
2. **過期時可以續期，但只在 PoB (PoE2) 沒有在執行的時候**（使用者決定 2026-12-16）。
   `sync_character.py` 會自己處理，不要另外手動續期：
   - 做法跟 PoB 一樣：`POST https://www.pathofexile.com/oauth/token`，
     `client_id=pob&grant_type=refresh_token&refresh_token=<lastRefreshToken>`（見 `Classes/PoEAPI.lua` 的 `ValidateAuth`）。
     回來的 `access_token`、`refresh_token`、`expires_in` 寫回 `<Accounts>` 的三個屬性，其他內容不動。
   - **為什麼 PoB 開著就不能續期**：PoB 把權杖放在記憶體裡，`main:Shutdown()` 關閉時會呼叫
     `SaveSettings()`，把記憶體裡的舊權杖寫回 `Settings.xml`，蓋掉剛續期的新權杖。
     續期換發的新續期權杖若讓舊的作廢（OAuth 常見做法，GGG 這邊沒實測過），使用者就等於被登出。
     「續期後請使用者重開 PoB」救不回來，因為重開的「關閉」那一步就會寫回舊的。
   - PoB 開著（或判斷不出來）時，腳本回 `LOGIN_EXPIRED_POB_OPEN` 且不續期：請使用者關掉 PoB (PoE2) 再重跑，
     或在 PoB 的匯入頁按一次匯入。判斷方式是找執行檔在 PoE2 安裝目錄裡的 `Path of Building*` 行程
     （PoE1 的 PoB 執行檔同名不同目錄，不算）。
   - **續期成功（`LOGIN_RENEWED`）一定要告訴使用者**：登入已續期、PoB 下次開啟會讀到新的；
     腳本執行途中若使用者打開過 PoB (PoE2)，建議關掉重開（腳本偵測到時會另印 `WARNING`，
     那種情況 PoB 有可能被登出，要在匯入頁重新授權一次）。
3. **只做唯讀請求**，而且只抓角色資料（續期那一次請求除外）。

實測剛授權完還剩約 10 小時；每次都現讀 `tokenExpiry`，不要假設。
抓下來的角色 JSON 只在腳本行程裡用，不落地；自己另外抓來研究的話，用完就刪。

---

## 匯入後要檢查的事

**同步完的數字不能直接信。** 腳本的輸出就是檢查清單的起點：

```
before: level 1 Ranger/None | … | points 0 …
after:  level 12 Duelist/None | tree 1_0 | points 15 (+0 ascendancy, weapon sets 0/0) | main skill: Fragmentation Rounds (group 2 of 5) | … | res -54/-23/-60/0 | items in list 12 | warnings: none
TREE passives from the game 17 | allocated 15 | dropped as unconnected 0 | ids unknown to PoB's tree 2
TREE unknown ids: 34570, 46213
QUEST the game reported 1 line(s): 12 [BrokenFace|Broken Boss Faces] | quest options switched on in Config: 0 | resistance penalty -60 (PoB's guess: Act 2)
```

1. **`TREE … dropped as unconnected` 必須是 0。** 不是 0 代表這隻角色的天賦還是**舊版天賦樹的配法**
   （改版後還沒重點過，常見於 Early Access 的舊角色）：舊的節點放到新樹上接不起來，PoB 把接不上的整段丟掉。
   實測一隻 95 等 Monk：遊戲給 152 點，PoB 只留 88 點，Mind Over Matter、3 個珠寶槽都沒了，
   結果精魂變負、DPS 是 0。**這種角色的數字完全不能用，直接告訴使用者**（要他進遊戲把天賦點好再同步）。
   腳本遇到這個情況會印一行 `WARNING`。
2. **`ids unknown to PoB's tree`**：遊戲回傳、但 PoB 的樹資料裡沒有的節點編號。當季角色實測也有 2 個
   （17 個裡配上 15 個，沒有東西被丟掉）。它們是什麼**還沒查清楚**；把 `points` 的數字報給使用者，
   請他對遊戲裡的已用點數。
3. **任務獎勵與抗性**：遊戲 1.0 回傳的 `quest_stats` 只有一行 `N Broken Boss Faces`，PoB 對不上任何任務選項，
   所以設定頁的任務獎勵（抗性、精魂、生命…）**一個都不會自動打開**；抗性懲罰則是 PoB 依等級猜的進度
   （12 等的角色被套了 -60%）。匯入進空白 build 時，抗性與精魂會因此偏低——
   用 `Dash.config()` 看任務那幾項，照使用者實際拿到的獎勵手動開（或請他在 GUI 設好後存檔，之後用 `--build` 匯入進那個檔）。
4. **主技能**：匯入後 `main skill` 可能不是使用者實際在打的那個（實測舊角色停在觸發寶石 Cast on Minion Death 上）。
   用 `api.md` 的方法列出技能群組，確認 `build.mainSocketGroup` 與 `mainActiveSkill`。
5. **側邊欄警告**（`warnings:`）逐條看。
6. 然後照 `dashboard.md` 讀一次 `Dash.calcs()` 與 `Dash.config()`。

### 匯入進既有的檔，不要每次都匯入進空白檔

設定頁（敵人類型、球數、任務獎勵、各種「近期有沒有…」）不在遊戲資料裡。匯入進空白 build 就是全部預設值；
匯入進既有的檔（`--build`）則會保留。實測：檔案裡設過的設定值，重新匯入並存檔後還在。
所以同一隻角色第一次用 `--new --save`，之後一律 `--build 同一個檔 --save 同一個檔`。

### 交付時要講的

- 用的是哪隻角色、遊戲資料版本、同步時間。
- 上面第 1～3 點的結果：有沒有掉點、已用點數、任務獎勵有沒有手動補。
- 存到哪個檔；覆蓋既有檔時，備份在 `<入口>/.pob2-operator/sync/`。

---

## 錯誤對照

| 輸出 | 意思與處理 |
|---|---|
| `LOGIN_UNAVAILABLE` | 沒有登入資料，或續期失敗（續期權杖也失效了）。請使用者在 PoB (PoE2) 的匯入頁授權一次，再重跑。 |
| `LOGIN_EXPIRED_POB_OPEN` | 登入過期，但 PoB (PoE2) 開著（或判斷不出來），所以沒有續期。請使用者關掉 PoB 再重跑，或在 PoB 的匯入頁按一次匯入。 |
| `LOGIN_RENEWED` | 不是錯誤：過期的登入已續期並寫回 `Settings.xml`。**要轉告使用者**（見「憑證在哪、怎麼碰」第 2 點）。 |
| `LOGIN_REFUSED (HTTP 401/403)` | 權杖沒過期但被拒絕。同上。 |
| `NO_CHARACTER (HTTP 404)` | 角色名不對（要完全相符）。先 `--list`。 |
| `RATE_LIMITED` | 請求太頻繁。等訊息裡的秒數，期間不要重試。 |
| `BAD_SAVE_NAME` | `--save` 的檔名有非英數字元。換英文檔名。 |
| `… is not a pob2-headless entry` | 在 PoE1 的入口（`pob-headless`）裡跑了這支腳本。換到 `pob2-headless`。 |
| `SLOT_ERROR` | slot 那邊出錯，訊息裡有原因；引擎 log 在 `.pob2-operator/logs/`。 |
