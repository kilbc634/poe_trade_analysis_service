> **POE2**（`/poe2/builds`）— 這個子目錄只放 POE2 的 URL 參數對照。POE1 的表在上一層，兩邊的參數名不通用。

# poe.ninja builds 參考表（POE2）

**實測日期 2026-12-08，聯盟 Forbidden Rites（0.5.5，已結束），最新快照，全體 124,083 人。**
1.0 的新聯盟 Conquerors of Wraeclast 當時還沒開，開了之後篩選類別可能增減，對不上時照下面的方法重測。

| 檔名 | 欄位 | 筆數 |
|---|---|--:|
| `filters.tsv` | `category<TAB>param<TAB>multi_semantics<TAB>sample_value<TAB>notes` | 9（8 組面板 ＋ class） |
| `columns.tsv` | `group<TAB>label<TAB>slug<TAB>default` | 63（62 可切換 ＋ 固定的 Name） |

一列一筆（逐行 grep 用）。

## 和 POE1 的對照

| | POE1 | POE2 |
|---|---|---|
| 篩選面板 | 16 組 | **8 組** |
| 只有這邊有的參數 | `skillmodes`、`vestigialmods`、`secondascendancy`、`atlasskills`、`bandit`、`pantheon`、`masteries`、`runegrafts`、`tattoos`、`guardianitems` | `spiritgems`、`traits` |
| 全部寶石 | `allgems` | **`allskills`**（名稱不同） |
| 兩邊同名 | `items`、`skills`、`keypassives`、`anointed`、`weaponmode`、`class` | 同左 |
| 欄位 | 52 個 | 62 個 |
| 只有這邊有的欄位 | `sblock`、`sdodge`、`suppress`、`lifeonsuppress`、`cjewels`、`lcjewels`、`mcjewels`、`scjewels` | 共 18 個：`spirit`、`deflect`，以及 Skills 群組的 `rate`、`critchance`、`critmulti`、`hitchance`、`projectiles`、`forks`、`chains`、`splits`、`pierces`、`aoeradius`、`duration`、`physical`、`lightning`、`cold`、`fire`、`chaos` |
| `ward` 欄位 | 顯示為 Ward | 顯示為 Runic Ward |

其餘 44 個可切換欄位（加上固定的 `character`）代號兩邊相同。POE1 的 Simulated 群組在 POE2 被拆掉：`ehp` 與各種 Max Hit 併入 Defensive，`dps` 移到新的 Skills 群組。

## 怎麼測的

- **篩選參數**：和 POE1 同一套方法（見上一層 `README.md` 的腳本，把 `BASE` 換成 `https://poe.ninja/poe2/builds/forbiddenrites`）。逐組用真實滑鼠點第一格、讀網址差異，8 組各一次。
- **欄位代號，省請求的做法**：欄位勾選會進到 `search` 請求的參數裡，所以每點一格就是一次請求。先用**一條網址**帶入 POE1 的全部 53 個代號（`?columns=character,level,…`），讀表頭看哪些被接受（45 個，被接受的會依序顯示、不接受的直接消失）；再打開 Columns 下拉讀出全部標籤（開下拉不發請求）；最後只對剩下 18 個 POE2 新欄位逐格點擊。總共 20 次請求，而不是 62 次。
- 欄位下拉裡的勾選框沒有 `id`／`name`／`data-*`，代號無法從元素屬性讀出，只能靠網址。
