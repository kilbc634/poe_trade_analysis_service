---
name: reddit-reader
description: Get a logged-in Reddit browser session to read discussions (r/PathOfExile2, r/pathofexile and any other subreddit). Use whenever a task needs what players are actually saying — community reaction to a patch, where a build idea or a complaint started, whether a claim is widely shared or one person's guess. Reddit refuses WebFetch, curl, its own .json endpoints, RSS and every headless browser, and new API apps are no longer self-service, so do NOT try those. This skill's script only clears the gate — it opens a headed browser and injects the user's saved login state (the user logs in by hand when it has expired); after that you drive the session yourself with playwright-cli, with ready-made snippets for listing posts, searching, reading a thread's comments and looking at an image posted in a thread. Never solve Reddit's verification yourself. Read-only, human pace, a handful of threads per task. NOT a source of facts — Reddit is opinion and rumour; numbers and mechanics are confirmed with poe-wiki, poedb and poe-ninja-builds.
allowed-tools: Bash(python:*) Bash(py:*) Bash(playwright-cli:*) Read Grep
---

> 最後實測：**2026-12-08**（r/PathOfExile2，POE2 1.0.0 patch notes 發布當天；在使用者的 Windows 桌機、PowerShell 下跑過完整流程）
> 這個 skill 的存取方式是使用者在 2026-12-08 知情後決定的，背景見文末「為什麼是這個做法」。

# 讀 Reddit 的討論

Reddit 是 POE 社群討論與發想的起點，也是玩家反應最快出現的地方。

**它給的是觀點，不是事實。** 留言裡的數值、機制、「GGG 說過」之類的說法，引用前一律用 `poe-wiki`、poedb 或 `poe-ninja-builds` 查證；查不到就照實寫成「社群有人這樣認為」。

這個 skill 分兩段：

1. **過門檻**——`reddit.py` 開一個有畫面、已登入的瀏覽器。腳本只做這件事。
2. **接管**——之後那個瀏覽器工作階段交給你，用 `playwright-cli -s=reddit` 自由操作。瀏覽器機制走 `playwright-cli` skill。

---

## 先知道這件事：只有「有畫面、已登入」的瀏覽器讀得到

2026-12-08 逐項實測：

| 存取方式 | 結果 |
|---|---|
| curl／WebFetch 抓頁面 | 回一頁要執行 JavaScript 的驗證，不是內容 |
| `.json` 端點、官方 API 主機（未帶權杖） | 403「You've been blocked by network security」，換 User-Agent 無效 |
| RSS | 404 Not Found |
| 官方 API | 新應用程式不再開放自助建立（建立時回「Max clients have been reached」），官方說明只接受版務用途的申請 |
| 有畫面的瀏覽器、未登入 | 先跳「Prove your humanity」；使用者手動通過後讀得到，但討論串一次只給 25 則留言，舊版介面導去登入頁 |
| **有畫面的瀏覽器、已登入** | **正常。舊版介面一頁給到 500 則留言** |
| 無頭瀏覽器、帶同一份登入狀態 | 被擋，「blocked by network security」。登入狀態救不了無頭 |

所以不要再去試 curl、WebFetch、`.json`、RSS，也不要重試。

---

## 第一段：過門檻（`reddit.py`）

```powershell
python reddit.py open      # 開視窗、注入已存的登入狀態、回報狀態
python reddit.py save      # 使用者手動登入（或處理完驗證）之後：把登入狀態存起來
python reddit.py status    # 回報視窗目前這一頁的狀態，不換頁
python reddit.py close     # 存下更新過的登入狀態並關視窗
```

這個 skill 以使用者的 Windows 桌機、PowerShell 為準，範例都是 PowerShell 的寫法。在專案根目錄執行時，腳本路徑是 `.claude/skills/reddit-reader/reddit.py`。

**`playwright-cli -s=reddit` 要在專案資料夾裡下。** playwright-cli 的工作階段依「工作區」分開：工作區是從目前位置往上找到的第一個含有 `.playwright` 資料夾的目錄，一路都找不到就落在同一個全域工作區。腳本固定從專案根目錄開視窗，所以你也要在專案根目錄（或它底下）下指令。換到別處（例如暫存資料夾）會得到「The browser 'reddit' is not open」——那是找錯工作區，不是視窗關了。

`open` 會回三種結果之一：

| 回報 | 意思 | 你要做的 |
|---|---|---|
| `READY` | 已登入，可以接管 | 開始第二段 |
| `NEED_LOGIN` | 視窗開了但沒登入（狀態檔不存在或已失效） | 請使用者在那個視窗裡登入 Reddit；他說好了就跑 `save` |
| `BLOCKED` | 視窗裡是驗證畫面 | **停手。** 請使用者在視窗裡處理；他處理完跑 `save` |

- **`save` 先看視窗目前這一頁**：已登入就直接存，不換頁；不是才回舊版首頁，並等最多 20 秒才下結論。剛手動登入完，舊版首頁看起來會先轉一次址才出現已登入的頁面，只看一眼會誤判成沒登入（2026-12-08 在 Windows 遇過兩次；要重新登入才能重現，所以原因是推測）。
- **會在使用者的桌面上跳出一個瀏覽器視窗。** 開之前先跟他說一聲。
- **一律用這支腳本開。** 不要自己 `playwright-cli open` 去連 Reddit——預設是無頭模式，必定被擋，而且會把使用者的登入憑證送進那個被擋的請求。
- **驗證畫面是給人過的。** 不要點、不要解、不要想辦法繞。
- 這次要讀的讀完就 `close`，不要把視窗留著。`close` 會順便把更新過的登入狀態存回去。

---

## 第二段：接管（`playwright-cli -s=reddit`）

`READY` 之後，那個視窗就是一個名叫 `reddit` 的 `playwright-cli` 工作階段。所有指令加 `-s=reddit`：

```powershell
playwright-cli -s=reddit goto "https://old.reddit.com/r/PathOfExile2/top/?t=week"
playwright-cli -s=reddit --raw eval "() => document.title"
playwright-cli -s=reddit snapshot
python reddit.py run listing.js          # 對目前這一頁執行一個擷取片段，印出純文字
```

網址幾乎都帶 `&`，一律加引號。

要怎麼導覽、讀什麼、怎麼擷取，由你依任務決定。下面是地圖和現成的工具，不是唯一的走法。

### 優先用舊版介面（old.reddit.com）

同一則討論串，舊版一頁載入最多 500 則留言、內容直接在 HTML 裡；新版（www.reddit.com）初始只有 100 則，其餘要反覆捲動和展開。舊版讀不到你要的東西時再切到新版。

| 要看什麼 | 網址 |
|---|---|
| 子版貼文 | `https://old.reddit.com/r/{子版}/{hot\|new\|top\|rising}/?limit=25`；`top` 可加 `&t=hour\|day\|week\|month\|year\|all` |
| 子版內搜尋 | `https://old.reddit.com/r/{子版}/search?q={關鍵字}&restrict_sr=on&sort={relevance\|new\|top\|comments}&t={時間範圍}` |
| 討論串 | `https://old.reddit.com/comments/{id}/?limit=500&sort={top\|confidence\|new\|controversial\|old\|qa}` |

討論串的 id 是網址裡 `/comments/` 後面那一段（如 `1yfk8h5`）。

### 現成的擷取片段（`snippets/`）

片段都是讀「**目前這一頁**」，回傳整理好的純文字。先 `goto`，再用 `reddit.py run` 執行：

```powershell
playwright-cli -s=reddit goto "https://old.reddit.com/comments/1yf2aen/?limit=200&sort=top"
python reddit.py run thread.js
python reddit.py run thread.js minScore=150 depth=1     # 帶篩選條件
```

`run` 做的事很單純：對視窗目前這一頁執行一個片段檔，把它回傳的東西印成純文字。它不換頁、不替你決定讀什麼。

- 只寫檔名時會到 `snippets/` 找；也可以給任何路徑，所以**你自己寫的片段一樣用它執行**（片段格式是 `async page => …`，回傳字串或物件）。
- 後面的 `key=value` 會在執行前設成頁面上的 `window.__rr`，片段從那裡讀參數。每次執行都會重設，不寫就是預設值，上一次的參數不會留下來。
- **片段的輸出一律用 `run` 取，不要把 `playwright-cli` 的輸出用 `|` 接給 python 或其他程式。** `playwright-cli --raw` 印出來的是 JSON 字串（包在引號裡、換行是 `\n`），大段文字要解碼才能讀，`run` 會自己解。PowerShell 把一個程式的輸出轉給另一個程式時會動到內容：2026-12-08 實測，這台機器上開頭會多出 BOM 讓 JSON 解不開，沒設定 UTF-8 的 PowerShell 則是中文和表情符號全變成 `?`。接給 PowerShell 自己的指令（`Select-Object`、`Out-Null`…）不受影響。

| 片段 | 用在哪種頁面 | 輸出 |
|---|---|---|
| `listing.js` | 子版貼文頁 | 一則一行：id、分數、留言數、時間（UTC）、`[pinned]`、`[標籤]`、標題 |
| `search.js` | 子版內搜尋頁 | 同上 |
| `thread.js` | 討論串頁 | 貼文本文＋留言樹：`[分數]` 在前，縮排是回覆層級，`(OP)` 是發文者，`{…}` 是留言者的身分標籤；圖片標成 `<image N>` |
| `image.js` | 討論串頁（先跑過 `thread.js`） | 把一張圖存成 PNG，回報檔案位置。見下面「看圖片」 |

`thread.js` 的篩選條件（接在 `run thread.js` 後面，如 `minScore=150 depth=1`）：

| 參數 | 預設 | 作用 |
|---|--:|---|
| `minScore` | 1 | 低於這個分數的留言連同它底下的回覆都不顯示 |
| `depth` | 2 | 顯示到第幾層回覆；0 = 只看頂層 |
| `top` | 0 | 只顯示前 N 則頂層留言；0 = 全部 |
| `max` | 15000 | 輸出截在幾個字元；0 = 不截 |
| `hidden` | 看 `minScore` | 分數還被隱藏的留言（印成 `[?]`）要不要列：1 = 列，0 = 不列。不給時，沒設門檻就列、`minScore` 大於 1 就不列 |

**分數隱藏的留言**：剛留的言有一段時間不顯示分數，發文不到一天的熱門串裡很常見。分數不明就無法判斷過不過門檻，所以設了 `minScore` 時預設把它們連同底下的回覆略過，結尾會寫出略過幾則。想看就加 `hidden=1`。

### 看圖片（`image.js`）

留言和貼文裡的圖在文字輸出只是一個標記，而熱門串裡常有「一張截圖＋一句感想」的高分留言——不看圖就不知道它在講哪一條改動。

```powershell
python reddit.py run thread.js minScore=150 depth=1     # 輸出裡的圖片標成 <image 1>、<image 2>…
python reddit.py run image.js n=3                       # 把 <image 3> 存成 PNG
python reddit.py run image.js                           # 不給 n：貼文本身的圖（標頭 # link: 是 redd.it 的圖片時）
```

- 存在專案根目錄的 `.playwright-cli/reddit-image-<N 或 post>.png`，用 Read 開來看。同號碼會覆蓋；那個資料夾已 gitignore、隨時可清。
- **編號來自最近一次 `thread.js` 的輸出。** 換了篩選條件重跑，編號就會變，要看圖先對一下號碼。
- 它另開一個空白分頁載圖、截下來就關掉，討論串那一頁不動，可以接著繼續 `run`。
- **開一張圖算一次換頁。** 只開「不看就讀不懂」的那幾張，不要整串的圖都開；連開好幾張寫在同一個指令裡時，中間一樣隔 6 秒。
- 只接受 redd.it 的圖片網址。GIF 貼圖在文字裡標成 `<gif>`，沒有編號——那是表情反應，不用看。影片、圖集、站外連結它不處理。
- 貼文清單（`listing.js`）上的圖片貼文只看得到標題；要看圖得進那則討論串再跑 `image.js`。

- 片段在頁面被擋或沒登入時會直接回 `BLOCKED: …` 或 `NEED_LOGIN`，看到就停。
- **輸出不含帳號名稱。** 分析觀點用不到，也不該把個別使用者的名字帶進報告。自己寫擷取時比照辦理。
- 「載入更多留言」不會被展開，標頭會寫出還有幾個沒展開。依分數排序時，被折起來的幾乎都是低分留言。

### 自己寫擷取時，舊版介面的頁面結構

（2026-12-08 實測，片段就是照這些寫的。）

| 東西 | 選擇器／屬性 |
|---|---|
| 貼文清單的每一則 | `#siteTable > .thing.link`（排除 `.promoted`）；屬性 `data-fullname`（`t3_`＋id）、`data-score`、`data-comments-count`、`data-timestamp`（毫秒）、`data-permalink`、`data-url`、`data-domain`；置頂有 `.stickied`；標題 `a.title`；標籤 `.linkflairlabel` |
| 搜尋結果的每一則 | `.search-result-link`；標題 `a.search-title`、`.search-score`、`.search-comments`、`.search-time time[datetime]` |
| 討論串的貼文本文 | `#siteTable .thing.link .expando .usertext-body .md` |
| 每一則留言 | `.commentarea .thing.comment`；本體在 `:scope > .entry`；內文 `.usertext-body .md`；分數 `.score.unvoted`（`title` 屬性是純數字，分數隱藏時沒有）；發文者本人 `a.author.submitter`；身分標籤 `.flair` |
| 回覆層級 | 往上數祖先裡有幾個 `.comment` |
| 沒展開的留言 | `.commentarea .morecomments` |
| 內文裡的圖片 | 一個文字是 `<image>` 的連結，`href` 在 `preview.redd.it` 或 `i.redd.it`。**直接 `goto` 這個網址拿到的是 Reddit 的看圖頁面，不是圖**；要在頁面裡用 `<img>` 去載（`image.js` 的做法） |
| 內文裡的 GIF 貼圖 | 一個沒有文字、裡面包著 `<img>` 的連結（`giphy.com`） |
| 是否已登入 | `form.logout` 存在 |

### 怎麼讀才有效率

1. **先搜尋或看清單找到對的串，再讀串。** 清單一頁就有分數與留言數，足以判斷哪幾則值得讀。
2. **大串用篩選讀重點。** 1,800 則留言的 patch notes 串，`limit=500` 載入後設 `minScore: 150, depth: 1` 只剩 27 則、約 4,000 字元，已經是社群最有共鳴的反應。
3. **小串直接全讀。** 有人整理資料的串（例如「我把 42 個熱門開季流派逐一對照 patch notes」）價值在貼文本文。
4. **分數是共鳴程度，不是正確程度。** 高分的可能是梗、是情緒，也可能是錯的；要查證的說法，看它底下有沒有人反駁。

---

## 分寸

接管之後腳本不再替你把關，以下每一條都要自己守。這是借使用者的帳號做自動化瀏覽；帳號被停權、這台電腦的 IP 被限制，代價都是他的。

- **只讀不寫。** 不投票、不留言、不發文、不加入或訂閱、不傳訊息、不檢舉、不改任何設定。不要點任何會送出表單的按鈕。
- **以人的節奏：兩次換頁之間至少隔 6 秒。** 一個指令只換一次頁時不用另外等——載入、擷取，加上你讀結果再下下一個指令的時間，自然就超過了（2026-12-08 的紀錄推算是 9～18 秒）。**把好幾次換頁串在同一個指令或腳本裡時才要自己加**：每次換頁之間放 `Start-Sleep 6`。一次任務讀幾則到十幾則討論串是正常瀏覽；不要寫迴圈掃整個子版、掃搜尋結果的每一頁、或逐一展開「載入更多」。
- **不要無頭、不要偽裝。** 不另開無頭瀏覽器、不改 User-Agent、不用隱身外掛。
- **遇到驗證或登入頁就停。** 不確定時跑 `python reddit.py status`。回 `BLOCKED` 或 `NEED_LOGIN` 就交給使用者，不要自己處理。
- **不碰 `.json` 與任何內部端點**，即使登入後它們可能會回應。那是把網站當 API 用，和在瀏覽器裡讀頁面不是同一回事。
- **不讀使用者的帳號資訊**：收件匣、通知、個人檔案、設定頁都不要進去。
- **讀完就地整理成結論。** 不要把留言原文存成檔案或建資料庫。`image.js` 存的圖是看完就不要的暫存檔，不要搬到別處留著。報告裡引用觀點時附討論串的連結，不要大段照貼。
- **用完就 `python reddit.py close`。**

---

## 登入狀態

- 存在專案根目錄的 **`.reddit_state.json`**（`playwright-cli state-save` 的輸出，已 gitignore；在 Windows 上沒有另外限制權限，能讀專案資料夾的人就讀得到）。
- **裡面是能直接登入帳號的 cookie。不要 `cat`、不要 Read、不要把內容印出來或貼進指令。** 也不要用 `playwright-cli -s=reddit cookie-list`／`cookie-get` 把 cookie 的值讀進對話。要確認狀態只看 `open` 或 `status` 的回報。
- 2026-12-08 存檔時，主要憑證 `reddit_session` 的到期日在 181 天後；短期權杖每天更換，瀏覽器會自動更新，所以 `open` 成功時與 `close` 時腳本都會重新存檔。
- Reddit 可能提早讓它失效。徵兆是 `open` 回 `NEED_LOGIN` 或 `BLOCKED`——照第一段的流程請使用者處理即可，不是故障。

---

## 為什麼是這個做法

2026-12-08 整理 POE2 1.0.0 patch notes 時，所有 agent 都讀不到 Reddit。逐一排除之後：

- **官方 API 走不通。** 使用者實際去建立應用程式，得到「Max clients have been reached」；Reddit 的說明頁寫明新的 Data API 應用程式要先送申請，且只點名版務管理用途。
- **未登入的瀏覽器要先過真人驗證**，過了之後留言也只給一小部分。
- **使用者的決定**：Reddit 對 POE 是重要的資訊來源，他了解這違反 Reddit 的使用條款、帳號可能被停權，仍決定用一個專門註冊的帳號，以「他登入、之後注入登入狀態、AI 接管瀏覽器」的方式讀取。腳本只負責門檻、其餘交給 AI 自由操作，也是他的要求——為了實際用起來靈活。

所以這個 skill 的邊界是：用真實的瀏覽器與真實的登入，不偽裝、不解驗證、只讀、低量。腳本不再逐頁把關之後，這些邊界全靠你自己守；它們不是客氣，是這個做法還站得住腳的前提。
