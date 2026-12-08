> ⛔ **POE1 ONLY**（`/poe1/builds`）｜聯盟基準：**Allflame**（3.29）｜最後整理：**2026-08-30**
> POE2 在 `/poe2/builds`，2026-12-08 實測，另記在 [`poe2.md`](poe2.md)；本目錄其他檔案的事實不得直接套過去。

# poe.ninja builds 知識庫索引

目前有三份：**怎麼用條件百分比做取向分析**、**瀏覽器操作的坑**，以及 **POE2 與 POE1 的差異**。
站點的參數對照表不在這裡，在 [`../references/`](../references/)。

新增一條事實時：附到對應的檔案（或建 `<category>.md`），檔頭掛 POE1 橫幅與驗證日期，
然後在下面加一行 `- [檔名](檔名) — 中英雙語關鍵字`。
**量到的數字一律標日期與聯盟**——流派分佈每個聯盟從零開始。

- [analysis.md](analysis.md) — 取向分析 archetype meta analysis 條件機率 conditional percentage 樞紐 pivot 分母 denominator Found N characters 樣本數 sample size 前12名 top 12 尾巴看不到 Search filters 搜尋框 ｜ 標準流程 鎖群體 lock the cohort 對照組 contrast 沒有訊號也是訊號 no signal is signal 97% 定義性選擇 defining choice ｜ 問句對應 class 職業在玩什麼 skills 技能怎麼配 items 裝備值不值得 timemachine 漂移 drift day-1 week-5 硬派 hardcore ssf depthsolo 深度榜 口徑不同 different cohort 不可並排比較 ｜ 頂端 vs 中段 min-dps min-ehp 切層 ｜ 角色頁 character page Path of Building 匯入 import code PoB Search on Trade 不要批次抓 don't batch fetch ｜ 榜單下界 level 80 隱含條件
- [gotchas.md](gotchas.md) — 角色頁 character page 裝備讀不到 tooltip PoB 匯入碼 import code input value 拆抗性來源 軍團珠寶種子 timeless seed ｜ 等待迴圈 grep 誤判 READY ｜ 操作坑 pitfalls ｜ Loading 空白快照 empty snapshot 69 行 waitForFunction 別 sleep ｜ **ref 失效點擊安靜失敗** stale ref silent failure 不報錯 URL 不變 改組 URL goto ｜ React 不吃 DOM click evaluate el.click 無效 elementHandle.click 真實滑鼠 real mouse ｜ **多值語意 class 是 OR 其他 AND** multi-value semantics 交集 intersection 聯集 union 5 人 198 24151 33966 ｜ 排除 `!` 前綴 exclude Exclude Clear filter 三態 tri-state ｜ 不寫進 URL：Only show items of type 下拉 ｜ columns heatmap 可深連結 deep link reload 保留 ｜ timemachine type 換快照 snapshot id 1453 1457 空字串等於最新 ｜ 聯盟 slug 寫錯不報錯 allflamehc allflamessf standard streamers ｜ run-code sandbox 沒有 URL document 全域 ReferenceError 正則解析 ｜ **Cloudflare 驗證擋無頭瀏覽器** headless blocked Performing security verification 請稍候 Just a moment 403 HeadlessChrome User-Agent 一律 --headed 用完 close 不繞過驗證
- [poe2.md](poe2.md) — **POE2** /poe2/builds forbiddenrites runesofaldur 聯盟 slug ｜ 8 組篩選 eight filter groups spiritgems 精魂技能 Spirit Skills traits 主技能性質 Main Skill Traits Crit No Crit 加總超過 100% allskills 不是 allgems keypassives 含昇華天賦 Ascendancy Keystone 下拉 ｜ class 基礎職業只有未昇華 Ranger 4 人 ｜ 語法複驗 OR AND 排除 46408 102 101837 ｜ 面板下拉不寫入 URL 不發請求 部位 Vaal Body Part Charm Buckler Focus ｜ timemachine week-13 沒有 type 深度榜 ｜ 請求路徑 /api/protected/poe2/builds overview 連字號 forbidden-rites ｜ 尚未驗證 角色頁 PoB 匯入碼 ｜ 改版影響 使用率 Headhunter 24457 19.7% Gemling Legionnaire 31.2%
