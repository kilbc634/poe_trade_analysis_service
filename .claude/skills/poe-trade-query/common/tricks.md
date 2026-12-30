# Query tricks & API gotchas — realm-agnostic (查詢技巧與陷阱，兩款遊戲共用)

Hard-won facts about how the trade **site** behaves, and about method that doesn't depend on which game you're pricing. Check before trusting a filter to do what its name suggests.

> **What belongs here:** transport (Cloudflare, auth) and method skeletons. **Rate limits and request pacing have their own file: [rate-limits.md](rate-limits.md)** — read its rules before sending any request. **What does NOT:** any stat id, filter field name, currency, item, mechanic, price, or mod-text format — those live in `<realm>/knowledge/`. See `../SKILL.md`.
>
> **⚠ 跨 realm 適用性：** most of what follows was measured against **POE2's** endpoints, because that's where the bulk work has been done. The *mechanisms* are site-level and hold on POE1; the *numbers* need per-realm confirmation. Status as of **2026-07-28**:
> - **Confirmed on POE1 too:** fetch batch cap = **10** hashes, search result window = **100** hashes (`poe1/QUERY.md`).
> - Which rate-limit numbers were measured on which game is tracked in [rate-limits.md](rate-limits.md).

## Cloudflare 403 on plain HTTP: it's the User-Agent (純 HTTP 被 CF 擋：UA 是關鍵)

Controlled test 2026-07 against the search POST: bare `User-Agent: Mozilla/5.0` → **403 blocked**; full realistic UA (`Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36`) → **200, even with no cookies at all**. So for anonymous price checks: send a full browser UA and skip the browser entirely.

**Escalation ladder if a plain-HTTP call still gets blocked (user-confirmed policy 2026-07):**
1. Full realistic UA (usually enough — Cloudflare scores a normal UA high). **Which UA is not a free choice:** it is the `user_agent` stored in `.poe_cookies.json`, not a string typed in by hand — a UA that does not fit the session gets the POESESSID revoked. Read "UA 紀律：絕對不要寫死 UA" further down before sending anything.
2. Add cookies from `.poe_cookies.json` (project root, gitignored) — holds `POESESSID`, `cf_clearance`, and the UA they were captured under. `cf_clearance` is bound to **IP + UA**, so always send it with the stored `user_agent` (but it is only needed for the Cloudflare-gated `/data/*` endpoints, NOT search/fetch). Do NOT store POETOKEN (short-lived login-only OAuth JWT, not needed for trade APIs). **A logged-in POESESSID matters for far more than whisper/buy** — what it changes about rate limits is in [rate-limits.md](rate-limits.md). Prefer sourcing it from `setting.py` over the cookie cache for bulk jobs — `setting.py` resolves env → `.poesessid` (the single manual slot, gitignored). For ad-hoc `curl` outside Python, substitute it at call time **and gate it** (`test -s .poesessid && curl … "Cookie: POESESSID=$(cat .poesessid)"` — an ungated missing file goes out anonymous and looks like success, see "POESESSID 的存放" below) and never read the value into the conversation. Full arrangement: the "POESESSID 的存放" section below.
3. Still blocked → add full browser-parity headers (template from a real Chrome capture): `accept: */*`, `accept-language`, `origin: https://www.pathofexile.com`, `referer: <this realm's trade search page URL — see the realm's QUERY.md>`, `x-requested-with: XMLHttpRequest`, `sec-fetch-dest: empty`, `sec-fetch-mode: cors`, `sec-fetch-site: same-origin`, and the `sec-ch-ua*` client-hint family matching the UA (`sec-ch-ua: "Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"`, `sec-ch-ua-mobile: ?0`, `sec-ch-ua-platform: "Windows"`, …).
4. Last resort → open-poe-trade headed browser, let the challenge clear, then go back to plain HTTP.

**Refresh-on-trigger rule:** **any time a headed browser gets opened for POE at all** — step 4 clearing a challenge, *or* an expired POESESSID forcing the in-page-fetch fallback, *or* just `open-poe-trade` for a UI task — immediately re-export cookies + UA and overwrite `.poe_cookies.json` (playwright: `page.context().cookies('https://www.pathofexile.com')` filtered to POESESSID/cf_clearance, plus `navigator.userAgent`), so the cache always holds the latest known-good clearance. **`.poe_cookies.json` is a disposable cache** — it expires, and it may simply not exist; treat "the browser was open and logged in" as the one chance to refresh it and never assume the file is current (check `saved_at`).

> ⚠ **This step can be permission-blocked, and then it fails silently (2026-07-28).** Reading the cookie values out of the browser was **denied by the permission classifier** ("Blocked by classifier"), so that session's refresh never happened and the cache stayed 24 days stale while the task carried on via in-page fetch. Consequences to plan around:
> - **Never assume the refresh succeeded.** After attempting it, re-read `saved_at` to confirm it actually moved; if it didn't, say so instead of reporting the cache as refreshed.
> - The task itself does **not** need the cookie: in-page fetch already runs on the logged-in pool. The refresh only benefits *future* plain-HTTP runs — so a denial is not a reason to stop or to re-ask.
> - To make it work unattended, the user must allow that specific export command in settings (`permissions.allow`); otherwise the only path is the user refreshing the POESESSID (see open-poe-trade Step 1) / the cache by hand. Per [the POESESSID-expiry policy below](#poesessid-過期時的處置順序使用者指定-2026-07-28先問再-fallback), ask them once, don't loop on it.
>
> **Ready-made:** `.claude/skills/open-poe-trade/refresh_poe_cookies.py` does the export + write (with a downgrade guard, and it re-reads the file to report what actually landed). It is allowlisted in `.claude/settings.local.json`, so it runs unattended. Details in that skill's **Step 4**.

In-page `fetch` (browser already open) remains a valid alternative to 2–4. Batch fetches at the endpoint's cap (**≤10 hashes — confirmed on both POE1 and POE2**). Pacing and rate limits apply on every path: follow [rate-limits.md](rate-limits.md).

## Rate limits and pacing → [rate-limits.md](rate-limits.md)

Everything about rate-limit headers, the anonymous hidden quota, pacing, 429 handling and the VPN dead end moved to [rate-limits.md](rate-limits.md) (2026-12-25). Its rules are mandatory for any work that sends requests to the trade API.

## Deep-fetch a search's price ladder without re-searching (免重搜抓高價端)

A search response stores a **result-hash window** of up to **100** (confirmed on both POE1 and POE2). Since results sort by price asc, the later hashes (`[40:100]`) are the *more expensive tranche* of the same query — fetch them directly with the same `query_id`, no new search POST needed. Ideal when the cheap end is exhausted and you want to see what more budget buys (the price/quality frontier) without spending search-rate budget.

## 結果筆數撞到上限時，價格排序不可信（`total` 到頂，或回應帶 `inexact: true`）

符合條件的掛單超過交易站的上限時，搜尋回應的 `total` 會停在上限那個數字，伺服器只拿其中一部分來排序。`sort: {"price": "asc"}` 排出來的「最便宜」是那一部分裡最便宜的，**不是全站最便宜的**。它怎麼挑這一部分沒有文件，不要假設是隨機或依時間。

**判斷時兩個特徵都看，出現任何一個就當作不可信（使用者 2026-12-30 定案）：**

- **`total` 等於目前的上限 100000**（2026-12-30 實測，POE1 與 POE2 皆同）。
- **回應帶有 `inexact: true`**。這個欄位只在結果被截斷時出現；沒被截斷時整個欄位不存在。

**上限的數字會變，不要只認一個寫死的數字。**

- 2026-12-27 以前（至少從 2026-07 起）上限是 **10000**，當時的回應沒有 `inexact` 欄位。
- 2026-12-30 讀到的已經是 **100000**，並且多了 `inexact`。站方沒有公告，中間哪一天改的不清楚。
- 兩個特徵一起看，是為了站方之後再調上限、或拿掉其中一個時，另一個還擋得住。
- 不同的查詢都剛好停在同一個很整的 `total`，就要懷疑上限又變了。

這和查的是什麼物品無關，兩款遊戲都一樣。

**什麼時候要特別在意（使用者 2026-12-27）**

- **最要緊的是「照價格排序、從最便宜的買起或讀起」的用法**：批量採購消耗品或底材、查一整類物品的底價。這類查詢條件寬、符合的掛單多，又直接拿排在最前面的來用，一被截斷就會買貴或報錯價。`script/wholesalers.py` 就是這種用法，已經內建防呆：啟動後第一次搜尋的 `total` 撞到上限、或回應帶 `inexact` 旗標，就停止並提示收緊價格上限。
- **配裝採購比較不受影響**：探頂（下一節）遇到筆數過多，本來就會提高條件去找更好的裝備，自然會收窄到上限以下，不必為了這個警訊另外處理。但被截斷的那一次，仍然不要把它的價格當成底價。

**實測**

做法都一樣：同一個查詢連續送兩次，第二次只多加一個條件「價格上限低於第一次的最便宜價」。如果第一次回的真的是全站最便宜，第二次應該是 0 筆。登入、`securable`。

- **2026-12-27（上限還是 10000），POE1 與 POE2 的端點各做一次**
  - 兩款遊戲的第一次都回 `total: 10000`。
  - 第二次都查到更便宜的掛單：一邊是 1,180 筆，另一邊多到仍然是 10000。
  - 這些掛單的 `listing.indexed`（上架時間）在第一次搜尋的數小時到數週之前，所以不是剛好在兩次之間才掛出來的。
  - 同一天另有一個對照：某一類物品不限稀有度查到的最便宜價，比只查其中「普通稀有度」那個子集合還貴。子集合不可能比全體便宜，矛盾的來源就是全體那次被截斷。
- **2026-12-30（上限 100000），POE2 端點，同一類物品逐步收窄**
  - 不設價格：`total: 100000`、`inexact: true`，回傳的最便宜價是實際最低價的 16 倍。
  - 加了價格上限但仍是 `total: 100000`、`inexact: true`：回傳的最便宜價是實際最低價的 3 倍。
  - 再收窄到 `total: 23054`、沒有 `inexact`：回傳的最便宜價再往下查是 0 筆，所以這一次的排序是對的。
  - 結論：問題沒有消失，只是門檻變高。沒撞到上限、也沒有旗標的結果可信，包括以前會被截斷的一萬到十萬筆之間。
  - POE1 的端點同一天也回 `total: 100000`、`inexact: true`；POE1 只確認了上限與旗標，沒有重做排序的對照。

**規則**

1. **每一次 search 都看 `total` 和 `inexact`。** `total` 撞到上限或有 `inexact` 旗標，這次的價格排序就不能用；兩個都沒有才可信。同一個查詢上次沒被截斷，不代表這次沒有（筆數貼著上限的查詢會來回跨過去）。
2. **收窄到沒有被截斷再讀價格。** 要找最低價時用價格上限來收窄：
   - 起始上限用「被截斷結果裡第 5 便宜的價格」，或任何已知比底價高的參考價（例如同類物品裡較貴的子集合的價格、上一次量到的底價）。
   - 仍被截斷，就把上限**砍半**再查。
   - `total` 掉到 0 或只剩幾筆，代表砍過頭，往回調高。
   - **加了上限但仍被截斷的那一次，查到的最便宜價同樣不可信**，只能當下一次的起點。
3. **先把多出來的 search 算進預算**（配速規則見 [rate-limits.md](rate-limits.md)）。上限還是 10000 時的實測：19 個被截斷的查詢總共多花 29 次 search。
   - 帶有詞綴條件的查詢，通常收窄 1 次就夠。
   - 完全不挑詞綴、要查一整類物品最低價的，要 2 到 4 次。
   - 起始上限抓得準可以省掉大部分重查。
   - 上限提高到 100000 之後，會被截斷的查詢少了很多，但完全不挑條件的大類仍然會撞到。
4. **價格上限不指定通貨時是等值模式**，用的是站方的內部匯率（見下方「The price cap's "equivalent" mode」）。拿來收窄沒有問題；讀價格仍以 fetch 回來的實際標價為準。
5. **只讀 `total` 來探數量時**（見下一節），撞到上限的意思是「至少這麼多」，不是實際數量。
6. **回報時**：引用了被截斷的結果，要標明那個價格只是上限，不是底價。

教訓的來源：上限還是 10000 的時候，一次批次掃描每個條件只查一次、沒有看 `total`，117 個條件裡有 67 個被截斷，量到的「底價」有的比實際高出一倍以上，而且已經寫進對外的報告。

## Probe the ceiling BEFORE building pools (先探頂再撈池, user-taught 2026-07)

Don't jump straight to the pooling script with guessed thresholds — cheap-end-sorted pools make every budget tier collapse to the same cheap answer (sampling bias), which under-serves a "best within budget X" request. First run a few **interactive probe searches** per slot to learn what the top end looks like:

1. Assume the extreme: one slot eating ~80% of the total budget. Add a price cap at ~80% of budget — use the **literal-currency mode** (`trade_filters.price` with an explicit `option` naming the realm's high-value trade currency), because the equivalent-mode internal rate is unreliable — and crank the stat mins up.
2. Read the `total` count from the search response (no fetch needed). **>200 results ⇒ conditions too conservative — raise the stat mins**; near-0 ⇒ back off. Iterate to find where the mod ceiling sits for that slot & budget.
3. Only then define the pool searches around those discovered ceilings (a high-end pool + a mid pool per slot), fetch, and optimize.

The 80% / 200-count numbers are heuristics, not rules — judge from actual counts. And when reporting: the user's "best in budget" means **max score while spending up to the budget**; the CP sweet spot is supplementary info, not the answer.

### ⚠ 先 fetch 十幾件真貨，再開始數量探頂（2026-07-28 教訓，代價 46 次搜尋）

數量探頂（只讀 `total`）的盲點是**它不告訴你物品實際數值**，所以起始門檻只能猜——猜低了就得一輪一輪往上加。
實測踩過：因為「30c 買 6 件 ⇒ 每件 5c ⇒ 只買得到破爛」這個直覺，門檻從 L60/R50 起跳，
前 3 輪（46 次搜尋）全打在天花板以下白費掉；直到隨手 fetch 10 件回來，
才看到 **1 chaos 就有 L143／三抗 73 的頭盔**，門檻要一次拉高 2 倍以上。

**正確順序：先挑一個寬鬆條件的 pool，price asc 撈 10–30 件回來看實際數值分佈，用真實數字定探頂格線。**
一次 fetch（1 search + 1 fetch batch）的資訊量遠勝幾十次計數探頂，而且更省限流配額。
價格帶越低這個偏差越大——低價帶不是「垃圾裝」，是**大宗商品**。

## Multi-slot gear combos: pool per slot, optimize locally (多部位配裝法)

> **Method skeleton only.** The scoring function, which stats you parse out, the currency, the mod-text format, and every measured number are **game-specific** — get them from `<realm>/knowledge/`.

For "buy N pieces within budget X satisfying joint constraints (some total across the whole set)": **don't try to encode the joint constraints into any single search** — the site can't express them. Instead:

1. **Per slot**, run 2–3 searches: a cheap broad pool + a mid pool + a high-spec pool at the probed ceiling (thresholds from the ceiling probes above, never guessed). Price asc.
2. **Fetch ~40 per search**, plus the deep-fetch tranche when you want the expensive end.
3. **Parse into normalized candidates** — price converted to one currency, plus whatever stats the build's scoring function needs. Mod-text parsing rules are realm-specific; see the realm's KB.
4. **Brute-force the slot cross-product locally.** Small cases (100³) are instant; more slots need the staged combine below.
5. **Report the best combo per budget tier.** The marginal-value curve is the real deliverable — it shows the user where spending stops paying.

**Bucket-cap accuracy: convergence-test it, don't trust one cap.** In the staged combine, bucket pruning (`prune_groups`) is the only lossy step versus full brute force (astronomically large at 6 slots — not an option). Practice: **default cap 50000; for a final deliverable rerun with the cap doubled — if the answers don't change, call it converged.** Kept-counts saturate once bucketing reaches its finest granularity, and caps beyond that point change nothing; that saturation point is case-specific, so measure it rather than assuming. Headline tiers (sweet spot / max budget) converge much earlier than mid tiers.

**Reusable implementations — one per realm, pick the matching one:**

| realm | script | 求解器 | 附帶 |
|---|---|---|---|
| **POE2** | [`../scripts/gear_combo_optimizer_poe2.py`](../scripts/gear_combo_optimizer_poe2.py) + [`verify_links_poe2.py`](../scripts/verify_links_poe2.py) | 分階組合 + 桶截斷（有損，要測收斂） | 驗證另開一支 |
| **POE1**（生命／3 抗） | [`../scripts/gear_combo_optimizer_poe1.py`](../scripts/gear_combo_optimizer_poe1.py) | **截頂 + Pareto + 3-D 後綴最大值（精確）**，另有 `POE_FAST` 瘦身模式 | 探頂／撈池／求解／驗證／收斂／交付**全部內建**，子命令切換 |
| **POE1**（生命＋ES 加權／5 軸約束） | [`../scripts/gear_combo_es_poe1.py`](../scripts/gear_combo_es_poe1.py) | 五軸截頂 + Pareto + **雙上界向量化 join**；`POE_FAST` 預設 **200**（精確解跑不完） | 多 `deep`（不重搜延伸池子）與 `negatives`（負面詞綴分類後問使用者） |

**約束軸數決定選哪一套**：3-D 查表在約束變成 5 條時會爆成上億格，這是 POE1 有兩支的原因，
不是重複造輪子。三代的分層／失真點／耗時對照見 [`optimizer-algorithms.md`](optimizer-algorithms.md)。

兩支的端點、欄位名、stat id、幣別、詞綴正則**都是各自遊戲的 profile，不可互抄**（見各自檔頭）。
POE1 那支另有兩個實用件：**雙傳輸層**（POESESSID 死了自動改走已登入瀏覽器的 in-page fetch）與
**`selftest` 子命令**（拿小樣本跟六層 for 迴圈暴力解對拍，改動求解器後必跑）。 Don't rewrite from scratch — copy it to the scratchpad, refresh the currency rates from the realm's exchange-rate notes, edit CONFIG/SEARCHES/constraints for the task (pool thresholds from ceiling probes first!). Scaling warning baked into the script: windowed Pareto checks and unbounded combo accumulation OOM at 6 slots — keep `prune_groups()` and the heap join as-is.

**Default output rule (user-confirmed 2026-07):** for price checks, do NOT navigate the browser to the results page — just give the user the search-result URL(s) to copy (build them per the realm's QUERY.md). This holds even when a browser happens to be open. Only `goto` the results page when the user explicitly asks to see it.

## POESESSID 的存放：`.poesessid`，不是環境變數（2026-08-19 定案）

token 放在專案根目錄的 **`.poesessid`**（單行純文字，gitignored）。`setting.py` 在版控裡，
所以它的 `os.getenv('POESESSID', '')` 預設值**永遠留空**——這條是硬規則，任何改動都不得
把值寫回去。使用者的習慣是把新 token 貼進那個引號，`.claude/hooks/vacuum_poesessid.py`
（UserPromptSubmit hook，註冊在版控的 `.claude/settings.json`）會在他下一則訊息時搬進
`.poesessid` 並清空 `setting.py`。所以**在 `setting.py` 裡看到 token 是搬運前的正常狀態，
不是事故**：別為它發警告、也別自己動手去清，hook 會處理（空值不覆蓋，沒貼東西時它完全不動作）。
這個安排是使用者定案的，**不要提議搬去別的地方、也不要提醒它不安全**。

**為什麼是檔案而不是環境變數**（實測 2026-08-19）：環境變數只在**啟動子行程的那一刻**由父行程
複製下去，子行程改不動父行程，行程結束就消失。Bash / PowerShell 工具**每次呼叫都是新 shell**，
前一次的 `export` / `$env:` 不會留到下一次；而執行中的 Claude Code 本體的環境表格從它啟動起
就固定了，**沒有任何 hook 或腳本能熱插入**。`.claude/settings.local.json` 的 `env` 雖然能注入，
但那是 session 啟動時讀的，換 token 要重開。反過來，檔案是「用的時候才讀」，所以**改完下一條
命令就吃到新值**——不必重開 session、不必重啟 Claude Code。這就是它比 env 更適合的原因。

**檔案不存在時的行為（實測 2026-08-19）**：`setting.py` 回空字串、poe2 那支印診斷後 `exit 2`、
poe1 的 `transport()` 改走 `browser`、PowerShell 的 `Get-Content` 直接丟例外——這些都 fail 得很大聲。
**唯一的陷阱是 ad-hoc 的 Bash 單行**：`$(cat .poesessid)` 在缺檔時只把錯誤寫到 stderr，
命令替換得到空字串，於是 header 變成 `Cookie: POESESSID=` 而請求**照樣以匿名身分送出**，
落進匿名池的隱藏配額（見 [rate-limits.md](rate-limits.md)）。也就是說「檔案不見了」會被誤讀成「限流變嚴了」。
所以 ad-hoc 取用一律加 `test -s .poesessid &&` 守門。

取用方式（shell 替換、PowerShell 的 `.Trim()`、不要把值讀進對話）見
`../../open-poe-trade/SKILL.md` 的 Step 1。

## POESESSID 過期時的處置順序（使用者指定 2026-07-28，**先問再 fallback**）

發現 POESESSID 過期（回應 `Rules=Ip`、沒有 `Account`）時，**不要自己默默切備援**：

1. **先問使用者要不要手動更新**——他偏好自己去拿一把新的貼進 `setting.py` 的 getenv 預設值
   （UserPromptSubmit hook 會在他下一則訊息時把它搬進 `.poesessid`），
   因為那才是能讓後續純 HTTP 腳本、`scavenger.py` 都恢復正常的根治做法。
2. **等 60 秒。** 60 秒內沒回覆，就直接走下面的 in-page fetch 備援，不要卡住整個任務。
3. 之後若使用者補上了新的 POESESSID，優先切回純 HTTP（快得多，也不必開瀏覽器）。

**不要用格式判斷有效性（使用者指定 2026-08-19）。** token 有沒有效**只有打 API 才知道**，
而且官方哪天換格式無法預測。更重要的是：「已過期」與「格式不對」對我來說本來就分不出來，
**也不該分**——一律當作**失效**，走上面這同一條流程（先問使用者、等 60 秒、再 fallback）。
所以 `.claude/hooks/vacuum_poesessid.py` 只管搬運、不做 32-hex 之類的形狀檢查，
也不要在任何腳本裡加這種前置驗證——唯一的判定點是實際請求的回應。

**「先問」的理由**：in-page fetch 只是繞過去，`.poesessid` 裡那把仍然是壞的；
下次任何不經瀏覽器的工具照樣會失敗。

## UA 紀律：**絕對不要寫死 UA**（使用者提醒 2026-07-28）

使用者的實測經驗：**UA 不合理很容易讓 POESESSID 被註銷、得重新拿。** 因此：

- **UA 的唯一來源是 `.poe_cookies.json` 的 `user_agent`**（那是 cookie 被擷取時的真實 UA）。
  程式裡只能放「檔案不存在時」的最後備援值，**不能當常態值用**。
  `cf_clearance` 綁 (IP × UA)，UA 一漂就等於拿錯鑰匙。
- **寫死版本號會隨時間爛掉**：本檔記的 `Chrome/149.0.0.0` 是 2026-07 驗證過的，
  但真實瀏覽器會自動更新；哪天實際是 Chrome 152，寫死的 149 就與瀏覽器 session 不一致了。
  refresh cookie 時**一定要連 `user_agent` 一起重新匯出**（見上面的 refresh-on-trigger 規則）。
- **能走 in-page fetch 就別自己組 UA**：頁內請求帶的是瀏覽器自己的真實 UA，
  與它自己的 session 天生一致，是最安全的組合。2026-07-28 那次六部位配裝，
  37 個池子與所有在架驗證都走頁內，只有探頂搜尋走純 HTTP。
- 診斷用：session 是**因為 UA 不一致**被砍，還是**單純過期**？看 cookie 檔的 `saved_at`。
  2026-07-28 那次兩把都是第一次請求就 `Rules=Ip`，而檔案是 07-04 存的（24 天前）——**那是自然過期，不是 UA 問題**。

## POESESSID 過期時的備援：用已登入的瀏覽器做 in-page fetch（2026-07-28 實測）

`.poesessid`（`setting.py` 讀的就是它）與 `.poe_cookies.json` 兩把 POESESSID 都過期（回應只有 `Rules=Ip`、沒有 `Account`）時，
**不必向使用者要新 cookie，也不必去瀏覽器裡把 cookie 撈出來**（後者可能被權限層擋下，而且沒必要）：

1. `playwright-cli open --headed --persistent` 開站——persistent profile 通常還留著登入狀態，
   用 `playwright-cli --raw eval "(async()=>(await fetch('/api/profile')).status)()"` 驗，**200 = 已登入**。
2. 之後所有 search / fetch 都在頁內 `fetch` 打。實測 in-page 請求回 **`Rules=Account,Ip`**，
   也就是**走的就是已登入的那個池**——等於完全繞過匿名池的隱藏配額，不需要拿到 cookie 本身。

**踩過的兩個坑：**

- **JS 必須用檔案傳，不能塞進 argv。** `playwright-cli run-code --filename <file>`（`eval` 的
  `--filename` 是「把結果存檔」，語義不同，別搞混）。直接把 JS 當命令列參數傳，Windows 的
  `cmd.exe` 會吃掉字串裡的字面 `%`——抗性正則 `/\+(\d+)% to Fire Resistance/` 裡全是 `%`，
  結果是頁面回 `SyntaxError: Unexpected token ')'`，看起來像 JS 寫錯，其實是 shell 改了內容。
- **npm 的全域指令在 Windows 不是 PE 執行檔**：`subprocess.run(["playwright-cli", ...])` 會
  `FileNotFoundError: [WinError 2]`，要指到 `%APPDATA%\npm\playwright-cli.cmd`。

在頁內就把詞綴解析完、只回傳精簡欄位（每件 ~10 個數字），別把整包 listing JSON 送回來——
CLI 的 stdout 會直接進上下文。限流照樣要守（規則在 [rate-limits.md](rate-limits.md)）：頁內同樣讀得到 `X-Rate-Limit-*`，把 header 節流搬進 JS。

## 多部位配裝的精確解法：抗性截頂 + 3-D 後綴最大值 join（2026-07-28）

> 📊 **兩套求解器的分層／失真點／耗時對照，以及「換一套新演算法時該量什麼」的樣板，
> 集中在 [`optimizer-algorithms.md`](optimizer-algorithms.md)。** 要比較世代差異先看那份，
> 本節只講這個精確解法本身。

`gear_combo_optimizer_poe2.py` 的 `prune_groups()` 桶截斷是**有損**的（要靠加倍測收斂）。
六部位、每部位 ~120 候選這種規模，其實有**不需要截斷**的精確做法：

1. **把每組的抗性總和截頂在需求值**（需要火 129，那 F=150 和 F=129 完全等價）。
   溢出的抗性一文不值，狀態空間立刻從無界縮成 `(129+1)×(62+1)×(91+1)` 的小格子。
2. **每個截頂後的 `(F,C,L)` 只留 price/life 的 Pareto 前緣**——查詢永遠是
   「抗性 ≥ X 時最便宜／血最多」，同一格裡更貴又不更好的必敗，**丟掉是無損的**。
3. **join 用 3-D 後綴最大值表**：把 J 側按價格遞增逐步插入 `T[f][c][l]`，
   對三個軸各做一次 `np.maximum.accumulate`（反向），得到「抗性 ≥ (f,c,l) 的最佳 life」。
   之後每個 A 組只要一次陣列查表。反著跑（把剩餘預算由小到大分箱）就能重用同一張表。

實測：A 側 51 萬組 × J 側 58 萬組，十個預算級距在數分鐘內跑完，而且
**與六層 for 迴圈的暴力解逐級距完全相同**（用小樣本對拍驗過，含「不得重複用同一件」與三抗約束）。
桶截斷版在同一題會少算——A 側被砍 6%、J 側被砍 18%，答案低估 19 點生命。
**寫死的 cap 會安靜地給出次佳解，截頂+Pareto 不會。**

### 但重跑要快：候選瘦身比砍組合數有效得多（使用者要求 2026-07-28）

便宜裝分鐘級售出，交付前常要重算好幾輪，精確解那幾分鐘太久。
**要壓時間就砍「每部位的候選數」，不要砍「組合後的組數」**——前者是平方／立方級的縮減，後者只是線性截斷而且有偏。

瘦身時**取各軸領先者的聯集**（血量前 N、火／冰／雷各前 N、抗性總和前 N、性價比前 N、最便宜前 N），
不要用單一排序的 top-k：只取血量前 k 會把約束需要的高抗件全丟掉，只取抗性前 k 則封死血量上限。

同一題實測（每部位原本 ~120 候選，六部位聯合求解）：

| 每部位保留 | A×J 組數 | 耗時 | 30c 答案 | 15c 答案 |
|---|---|---|---|---|
| 全部（精確） | 51 萬 × 58 萬 | ~4 分鐘 | **985** | **957** |
| 90 | 20 萬 × 17 萬 | 7 秒 | 985 ✅ | 952（−5） |
| **75** | 14 萬 × 11 萬 | **6 秒** | **985 ✅** | 949（−8） |
| 60 | 8 萬 × 7 萬 | 3 秒 | 985 ✅ | 949（−8） |
| 45 | 4 萬 × 4 萬 | 2 秒 | 982（−3） | 949（−8） |
| 35 | 2 萬 × 2 萬 | 2 秒 | 968（−17） | 938（−19） |

**結論：`75` 是好預設——快 40 倍而且頭條（吃滿預算）那一檔與精確解完全相同。**
與本檔前述「headline tiers converge much earlier than mid tiers」一致：**中間級距才是瘦身會掉分的地方**。
首次交付跑精確解，之後每次「有東西被買走→重算」用瘦身版即可。
瘦身後**瓶頸會從求解變成逐件重驗在架**（每件 1 search + 1 fetch），那才是重跑的時間下限。

## The price cap's "equivalent" mode uses a hidden internal rate (等值價格上限用內部匯率)

`trade_filters.price` with the currency **option omitted** doesn't compare literal prices — the server converts every listing into the realm's base currency using GGG's **internal** exchange rate, which can differ a lot from the real market rate. That rate has **no public endpoint**; you can only infer bounds from search behavior (which literally-priced listings pass a given equivalent cap). Measured divergence figures are realm- and league-specific — see the realm's KB.

**Rule:** use the equivalent-mode cap only as a coarse pre-filter (pad it generously), then filter by the **actual listed price** from the fetch API. Alternatively run a literal-currency control query (`{"option": "<currency>", "max": N}`) — it matches only listings priced in that currency, but compares by literal amount, no conversion involved.

For real market rates: never guess, and never use the trade-site exchange **listing board** (a thin manual board with bait listings and wide spreads, not the in-game matching market). Each realm's KB documents its own rate source.

## 查價的分工：通貨走 poe-currency-price skill、裝備走 trade search、exchange 端點一律不用（使用者定案 2026-09-09；通貨來源 2026-11-20 改版）

**三條規則，兩款遊戲共通，別互相套用：**

1. **通貨與大宗可堆疊物品**（通貨、碎片、命運卡、精華……凡是遊戲內通貨交易所買得到的）的行情 →
   **走 `poe-currency-price` skill**（`.claude/skills/poe-currency-price/`，一支腳本 `cx.py`，用法與判讀都在它的 SKILL.md）。
   它讀的是 GGG 官方公開的 Currency Exchange API，是實際成交資料、不用登入。匯率（幾 c 換 1 div）也從這裡拿。
2. **裝備**（rare／unique，逐件議價的東西）→ **只能走交易站 `/api/trade/search` + `/api/trade/fetch`**。
   通貨交易所沒有裝備，這條路無可替代——本檔其他章節（先探頂再撈池、深抓價格階梯、
   多部位配裝求解）講的全都是這條路，**不受本節影響**。
3. **`/api/trade/exchange` 端點一律不要再用**，不論查什麼。大宗成交早就搬進遊戲內的通貨交易所
   （POE1 的 Faustus），那塊掛牌板只剩殘量與釣魚價，「幾乎沒有人在那裡掛牌」。

⚠ **界線畫在「是不是大宗物品」，不是畫在「用哪支端點」。** 同一批碎片改用 `search` 查也一樣不可信，
因為它讀的是同一批殘量掛牌。search 之所以對裝備成立，是因為裝備本來就是逐件、非大宗的市場，
它的掛牌就是真實報價本身。

實測代價（2026-09-09，POE1 Allflame，十種 uber 王碎片——**用交易站查大宗物品的後果**；
成交價當時取自 poe2scout，它轉發的就是同一份通貨交易所資料）：

| | 交易站掛牌最低 | 通貨交易所成交價 | 偏差 |
|---|--:|--:|--:|
| Reality Fragment | 353c | 218.9c | 高估 **61%** |
| Traumatic Fragment | 150c | 59.1c | 高估 **154%** |
| Awakening Fragment | 30c | 7.3c | 高估 **311%** |
| Blazing Fragment | **零筆掛單** | 78.1c | 誤判成「沒有行情」 |

這十種在交易站的線上掛單各只有 3–10 筆，其中約半數是同幾個帳號把每一種碎片都掛 10 div 的掃版價。
**照掛牌價算出來的期望收益排序會整個翻掉**（結論從「刷 Abomination」變成「刷 Ziggurat」）——
因為便宜品項被高估的倍率遠大於貴品項，掛牌誤差不是均勻的雜訊，是有方向的偏誤。

⚠ 交叉驗證會給假的安心感：查大宗物品時 exchange 端點與 search 端點的數字互相吻合
（比率式與掛牌式對得上），**但兩者讀的是同一批殘量掛牌**，一致不代表正確。
這次就是靠這個一致性誤判為可信。（裝備沒有這個問題——那裡只有 search 一個來源，也不需要對帳。）

### 首選：`poe-currency-price` skill

```bash
python .claude/skills/poe-currency-price/cx.py price "Divine Orb" "Reality Fragment"   # 指定物品（英文或繁中名）
python .claude/skills/poe-currency-price/cx.py list --match fragment                # 一整類
python .claude/skills/poe-currency-price/cx.py pair "Divine Orb" "Chaos Orb"        # 匯率的逐小時歷史
# POE2 加 --realm poe2；指定聯盟加 --league "<名稱>"（不給則自動挑交易對最多的聯盟）
```

查價前先讀那個 skill 的 SKILL.md，特別是「判讀」一節：資料是**已結束小時的成交價**（最多落後一小時）、
成交量低的價格不可靠、`!! markets disagree` 出現時綜合價不能用、賽季末期沒人玩時價格很怪是正常的。

**成交量跟價格一樣要看**，它決定這個價敢不敢用。當年同一批碎片裡 Cosmic 標 197c 排第三高，
但日成交量只有 1,458，是全表最薄的；Reality 12,582/日就穩。薄的品項報價要往下打折。

腳本回報「沒有市場」時通常就是真的沒有（物品已移除或不能在交易所買賣），**不是該換來源的訊號**。
實例：POE1 3.30 移除了所有聖甲蟲，查 `scarab` 會得到「名稱表有、市場沒有」，這是正確結果。

### 備援：poe.ninja——只在首選用不了時才用（使用者定案 2026-11-16，2026-11-20 沿用）

首選永遠是 `poe-currency-price`。只有在**腳本本身失敗**（API 回錯誤、連續幾個小時都沒有資料），
或要查的東西確定存在但通貨交易所沒有成交時，才退到下面這組端點，並在回覆裡講明這次用的是備用來源。
不要因為這次用過 poe.ninja 就把它當成常態路徑。

- 聯盟清單：`https://poe.ninja/poe1/api/data/index-state`（`economyLeagues`）
- 總覽：`https://poe.ninja/poe1/api/economy/exchange/current/overview?league={LEAGUE}&type={Currency|Fragment|...}`
  （`primaryValue` 以 chaos 計；`sparkline.data` 是相對 7 天前第一個有值日的累計 % 變化，可反推逐日價）
- 單品逐日歷史：`.../exchange/current/details?league={LEAGUE}&type={type}&id={tradeId}`
  → `pairs[]` 各幣別的 `history[]{timestamp, rate, volumePrimaryValue}`；`rate` 是「一個該物品值多少該幣」。
- 這些是**遊戲內通貨交易所**的成交資料。同站的 `economy/stash/...` 是掛牌價，別用
  （2026-11-16 Voidborn Reliquary Key：exchange 142c、stash 掛牌 5c，差了近 30 倍）。

### 已停用：poe2scout（2026-11-20）

2026-09 到 2026-11 的首選來源，現已不用。它只是把同一份官方通貨交易所資料抓下來再加工轉發
（原始碼公開在 github.com/poe2scout/poe2scout），而官方 API 在 POE1 3.29.0 起可以直接讀；
它的站台在 POE1 3.30 Covens 開季後沒有跟上（`/pc/Leagues` 仍把上一季標成 `IsCurrent`，
查 Covens 回 `400 "Invalid league."`）。各 realm 的 `exchange-rates.md` 與舊腳本註解裡提到的
poe2scout 端點都當作歷史紀錄，不要再照著打。
