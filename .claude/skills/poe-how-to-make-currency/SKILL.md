---
name: poe-how-to-make-currency
description: A growing collection of Path of Exile currency-making strategies (farming methods, crafting/chancing gambles) for POE1 and POE2 — kept in separate per-game folders — and the procedure for turning one into a profit estimate. Use when the user asks how to make currency, which farm or method is the most profitable right now, what a given strategy earns per hour or per attempt, whether a strategy suits their character, or asks to record / update a strategy. Each strategy file holds METHODOLOGY ONLY — what you do, which items it costs, which items it returns (steady income vs. lucky income), outcome ratios with sample sizes, and how demanding it is — and deliberately contains NO market prices. Prices are surveyed fresh every time with poe-currency-price (bulk items) and poe-trade-query (everything else), and the time one run takes is asked from the user when it is not known. NOT for pricing a single item (poe-currency-price / poe-trade-query) and NOT for build advice (poe-build-upgrade).
---

> **POE1 與 POE2 分開收錄**｜建立：**2026-11-30**（POE1 3.30 Covens）｜POE2 區加入：**2026-12-22**（1.0 Conquerors of Wraeclast）

# 賺取通貨的策略集

這個 skill 收錄「怎麼賺通貨」的策略，並規定怎麼把一個策略換算成每小時收益。

**策略檔只寫方法論，不寫市場價格。** 物品值多少、匯率多少，每一季、每一天都在變；
寫進檔案的價格下次讀到時一定是錯的。所以每次回答收益問題，都要當場重新查價再算。

一個策略一個檔案，依遊戲分開放：

```
strategies/poe1/   POE1 only — INDEX.md + 策略檔
strategies/poe2/   POE2 only — INDEX.md + 策略檔
scripts/poe2/      POE2 only — 策略檔會用到的查價腳本與資料檔（用法寫在引用它的策略檔裡）
```

## Step 0 — 先決定是哪一款遊戲

1. 讀 `setting.py` 的 `REALM`（`poe1` 或 `poe2`），這是預設答案。
2. 使用者明講是哪一款時，以使用者為準。和 `REALM` 不同時要先講出來，因為查價用的 `LEAGUE` 也跟著 `setting.py` 走。
3. 不要從用詞推測是哪一款遊戲。

**隔離規則**：只讀當前遊戲的資料夾。另一款遊戲的策略檔不讀、不引用，也不拿來類比。
同名的物品或機制，在證實之前一律當成不同的東西。兩款遊戲各自的檔案開頭都標明了是哪一款；讀到另一款的檔案就是走錯了，要退出來。

---

## 回答「這個策略賺多少」的流程

1. **找策略。** 讀 `strategies/<realm>/INDEX.md`，挑出符合的策略檔再讀全文。使用者問「現在刷什麼最好」時，
   把難度符合他角色的策略都算一遍再比較。
2. **查成本物品與收益物品的現價。**
   - 能在通貨交易所買賣的（通貨、碎片、命運卡…）用 `poe-currency-price`（POE2 要加 `--realm poe2`）。
   - 不能的（地圖本體、傳奇、寶石、裝備）用 `poe-trade-query`。
   - 聯盟沒有指定時用當季軟核，並在回覆裡寫明查價的聯盟與時間。
   - 成交稀薄、各市場價格對不起來的物品要標出來，不要當成可靠數字。
3. **確認一次要多久。** 策略檔沒有寫、使用者這次也沒講的話，**先問使用者一場（一輪）實際花多少時間**，
   不要自己假設。時間要含進出圖、撿東西；同一策略裡不同變體（例如不同地圖）耗時不同就分開問。
   使用者過去報過的時間只能當參考，換了角色或配裝就要重問。
4. **計算，穩定收益與幸運收益分開報。**

   ```
   每場穩定收益 = Σ（每場期望掉落數 × 該物品現價）
   每場淨利     = 每場穩定收益 − 每場成本
   每小時淨利   = 每場淨利 × 60 ÷ 每場分鐘數
   ```

   幸運收益另外算期望值（機率 × 現價）並單獨列一行，**不要加進主要的每小時數字**；
   它的變異很大，短時間內多半一個都不會掉。
5. **回報。** 給每小時淨利（混沌石與神聖石都寫）、用了哪些價格、哪些數字是假設或樣本偏小。
   策略有多個變體時列成表比較，並算出損益兩平點（例如「這張圖只要在 X 分鐘內打完就比另一張好」）。

買賣本身花的時間（買圖、賣貨）預設不計入；使用者的量大到交易時間不可忽略時要提醒。

**不是「刷圖」的策略**（例如拿通貨點機會石、做裝賭結果）沒有「一場幾分鐘」可言。這種策略改用
「每次嘗試的成本與期望收入」來算，並列出損益兩平需要的機率；策略檔的「計算注意事項」會寫明公式。

---

## 策略檔的固定格式

每個策略檔依序寫這幾節，缺資料的地方寫「未查證」，不要用猜的填滿：

| 章節 | 內容 |
|---|---|
| 方式 | 實際在做什麼、一場的流程、有哪些變體、影響產量的機制 |
| 成本物品 | 每場消耗什麼、各幾個、去哪裡查價 |
| 收益物品：基本穩定收益 | 幾乎每場都會有的產出、期望數量與比例、資料來源與樣本數 |
| 收益物品：幸運收益 | 低機率的高價掉落、機率、資料來源 |
| 執行難度 | 低／中／高，加上對角色機體的具體要求、哪種流派效率好（不需要角色的策略就寫資金與變異的門檻） |
| 計算注意事項 | 這個策略特有的算法、容易算錯的地方 |
| 資料來源 | 掉落數據與機制的出處、收錄日期與版本 |

規則：

- **不寫任何價格**，也不寫「哪個變體最賺」這種依賴價格的結論。可以寫不隨價格變的事實，
  例如掉落比例、某張圖打得比較久。
- 掉落機率、比例要附來源與樣本數；是推測就寫明是推測。
- 物品名稱中文與英文並列（使用者用英文客戶端，要拿英文去搜尋）。中文以 poedb 為準。
- 使用者定義的難度評級照他說的寫，並註明是誰、哪一天定的。
- 寫明收錄時的遊戲版本。改版後掉落規則可能整個換掉，讀到舊版本的策略檔要先用 `poe-wiki` 確認還成立。
- 還沒證實能賺的策略也可以收錄，但要在檔頭寫明「未經證實」，INDEX 的關鍵字欄也要標出來。

## 新增或更新策略

1. 在 `strategies/<realm>/` 新增一個檔案，照上面的格式寫，開頭標明遊戲（`⛔ POE1 ONLY`／`⛔ POE2 ONLY`）。
2. 在同一資料夾的 `INDEX.md` 加一行（中英關鍵字、難度、收錄日期）。
3. 更新既有策略時改掉檔頭的「最後驗證」日期。
