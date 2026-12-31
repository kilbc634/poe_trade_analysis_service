import time
import sys, os
import re
import traceback
import urllib.parse
from datetime import datetime
import httpx

# 取得根目錄路徑
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(root_dir)
from setting import POESESSID, REALM, LEAGUE, QUERY_IDS
from content.common import decode_query_id
from loading_wait import wait_until_stash_visible
from stash_click import click_slot, go_hideout

# === 設定 ===
# 查詢目標固定取 QUERY_IDS 的第一個（本腳本為單線程，只支援單一查詢）
if not QUERY_IDS:
    raise RuntimeError("QUERY_IDS 為空，請於環境變數設定（本腳本只取第一個）")
QUERY_ID = QUERY_IDS[0]
ROUNDS = 40           # 目標購買件數：買到一件才算完成一輪，沒買到的嘗試不計入
MAX_ATTEMPTS = 5      # 同一輪最多嘗試幾次（含第 1 次）；連續這麼多次都沒買到就中斷整輪
IN_DEMAND_PATIENCE = 2   # 同一筆連續第幾次遇到「已有人發動傳送」時才硬傳過去（見 whisper）；調大＝等久一點再跟
POLL_INTERVAL = 2.0   # 每輪一般搜尋的間隔秒數（不求快；注意 trade API 有速率限制）
MAX_FETCH = 10        # 一次 fetch 最多批次幾筆 listing（官方上限就是 10）
RESULT_CAP = 100000   # 交易站一次搜尋最多回報、排序的筆數；啟動後第一次搜尋撞到它就不信任排序（見 check_first_search）

# 整個程序只檢查一次：auto_run.py 會重複呼叫 main()，第二次循環起不再檢查
_first_search_checked = False

# === 購買紀錄 ===
# 每買到一件就寫一筆：標題列是時間、標價、賣家，下面是那一件的物品資訊（做法比照 depositor.py 的 scavenger_logs）。
# 物品資訊取自 fetch 回來的掛單資料，不是從遊戲裡複製的，所以文字是交易站 API 的語言（英文），
# 內容也只有掛單資料裡有的欄位（名稱、屬性、需求、物品等級、各類詞綴、汙染等狀態）。
# 每次啟動一個新檔，檔名帶啟動時間；auto_run.py 重複呼叫 main() 時都寫進同一個檔。
# 第一次寫入時才建立（沒買到東西就不會有檔案）。*.log 已在 .gitignore。
PURCHASE_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wholesalers_logs")
PURCHASE_LOG = os.path.join(
    PURCHASE_LOG_DIR, f"purchases_{datetime.now().strftime('%Y%m%d-%H%M%S')}.log")

# === Realm 設定（poe1 / poe2），沿用 setting.py ===
# POE1: /api/trade/...            search/live URL 不含 realm 段、fetch 不帶 realm 參數
# POE2: /api/trade2/... + poe2    search/live URL 多一段 poe2、fetch 需 &realm=poe2
LEAGUE_ENCODED = urllib.parse.quote(LEAGUE)
if REALM == "poe2":
    API_BASE = "trade2"
    LEAGUE_PATH = f"poe2/{LEAGUE_ENCODED}"
    FETCH_REALM_QS = "&realm=poe2"
else:
    API_BASE = "trade"
    LEAGUE_PATH = LEAGUE_ENCODED
    FETCH_REALM_QS = ""

SEARCH_URL  = f"https://www.pathofexile.com/api/{API_BASE}/search/{LEAGUE_PATH}"
WHISPER_URL = f"https://www.pathofexile.com/api/{API_BASE}/whisper"

HEADERS = {
    "Origin": "https://www.pathofexile.com",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36",
    "Cookie": f"POESESSID={POESESSID}",
}
HEADERS_XHR = {
    **HEADERS,
    "X-Requested-With": "XMLHttpRequest",
}

# === 取得查詢 payload：直接把 QUERY_ID 解碼 ===
def get_payload():
    """把長碼 QUERY_ID 在本地解成查詢 payload；解不出來就印出原因並回 None。

    官方交易網站的查詢 ID 現在是查詢 JSON 本身的 gzip + base64（H4sI 開頭），
    不需要再向任何服務換取。舊的短碼（如 12bdck）已不支援。
    """
    query = decode_query_id(QUERY_ID)
    if not query:
        print("=" * 78)
        print("[ERR] QUERY_ID 解不出查詢內容")
        print(f"      QUERY_ID：{QUERY_ID}")
        print("      ── 這裡只支援官方新版的長碼（H4sI 開頭，交易網址最後那一段）。")
        print("         請確認整段都有貼到、沒有被截斷；舊的短碼已不能用。")
        print("=" * 78)
        return None
    return {"query": query, "sort": {"price": "asc"}}


# === 一般搜尋：POST 完整 payload，回傳 (query_id, [result hashes], 符合的總筆數, inexact 旗標) ===
def search(client, payload):
    resp = client.post(SEARCH_URL, headers=HEADERS_XHR, json=payload, timeout=30.0)
    resp.raise_for_status()
    data = resp.json()
    return data.get("id"), (data.get("result") or []), data.get("total"), data.get("inexact")


# === 防呆：啟動後第一次搜尋的結果被截斷，就不買、直接結束 ===
def check_first_search(total, inexact):
    """只在程序啟動後第一次成功的搜尋檢查一次；結果被截斷就印出原因並結束程式。

    符合條件的掛單超過交易站的上限時，伺服器只拿其中一部分來排序，`price: asc` 排在最前面的
    不一定是全站最便宜的。本腳本只買排在最前面、還在架上的那一筆，排序不可信就等於買貴，所以寧可不跑。
    細節見 `.claude/skills/poe-trade-query/common/tricks.md` 的「結果筆數撞到上限時，價格排序不可信」。

    下面兩個特徵只要出現一個就當作不可信（使用者 2026-12-30 指定兩個都判斷）：
    - `total` 達到 RESULT_CAP。上限在 2026-12-27 之前是 10000，2026-12-30 實測已是 100000（POE1、POE2 皆同）。
    - 回應帶有 `inexact` 旗標。這是上限改成 100000 之後才出現的欄位，只在結果被截斷時為 true。
    兩個都看，是為了站方之後再調整上限或拿掉其中一個時，另一個還擋得住。

    用 SystemExit 結束：主迴圈的 `except Exception` 攔不到它，auto_run.py 的循環也會跟著停下來。
    """
    global _first_search_checked
    if _first_search_checked:
        return
    _first_search_checked = True

    reasons = []
    if total is not None and total >= RESULT_CAP:
        reasons.append(f"符合筆數達到上限（total = {total}，上限 {RESULT_CAP}）")
    if inexact:
        reasons.append("回應帶有 inexact 旗標（交易站自己標示這個結果不精確）")

    if not reasons:
        if total is None:
            print("[WARN] 搜尋回應沒有 total 欄位，只能靠 inexact 旗標判斷結果有沒有被截斷（這次沒有旗標）")
        else:
            print(f"[OK] 第一次搜尋符合 {total} 筆，沒有撞到上限（{RESULT_CAP}），也沒有 inexact 旗標，價格排序可信")
        return

    print("=" * 78)
    print("[ERR] 查詢結果不可信，已停止執行：")
    for r in reasons:
        print(f"      ・{r}")
    print("      ── 符合的掛單太多時，交易站只拿其中一部分來排序，排在最前面的不一定是")
    print("         全站最便宜的，照這個結果買會買貴。")
    print("      ── 請收緊查詢的價格上限（把最高價調低），讓符合筆數降到上限以下，")
    print("         再用新的 QUERY_ID 重新執行。")
    print("=" * 78)
    raise SystemExit(1)


# === Fetch：批次取得 listing 詳情，回傳 result 陣列 ===
def fetch(client, query_id, hashes):
    ids = ",".join(hashes[:MAX_FETCH])
    url = f"https://www.pathofexile.com/api/{API_BASE}/fetch/{ids}?query={query_id}{FETCH_REALM_QS}"
    resp = client.get(url, headers=HEADERS, timeout=30.0)
    resp.raise_for_status()
    return resp.json().get("result") or []


# === Whisper：發送 hideout_token 觸發傳送到賣家藏身處 ===
def whisper(client, hideout_token, cont=None):
    """一般情況只送 token。回應是 `{"success":false,"continue":N}` 代表這筆「in demand」：
    已經有別人發動傳送、但還沒把商品買下，這時並不會傳送。要硬傳過去，就用同一個 token
    加上回應給的 continue 值再送一次（`{"token":..., "continue":N}`），會回 `{"success":true}`
    （使用者 2026-12-31 在交易站實測）。交易站 UI 上就是「In demand. Teleport anyway?」那顆按鈕。
    """
    body = {"token": hideout_token}
    if cont is not None:
        body["continue"] = cont
    return client.post(WHISPER_URL, headers=HEADERS_XHR, json=body, timeout=30.0)


def whisper_result(wresp):
    """把 whisper 回應解成 (是否已發動傳送, continue 值)；continue 只在 in demand 時有值。"""
    if wresp.status_code != 200:
        return False, None
    try:
        data = wresp.json()
    except Exception:
        return False, None
    return data.get("success") is True, data.get("continue")


# === 只鎖定還在架上的最便宜那一筆 ===
def pick_cheapest(rows, seen):
    """回傳 (row, hideout_token)；沒有可以出手的就回 (None, None)，讓上層重新搜尋。

    **只買還在架上的最便宜那一筆，不往下找第二便宜的。** payload 的 sort 是 `price: asc`，
    所以由前往後第一筆還在架上的，就是這一秒買得到的最低價（前提是結果沒有被截斷，
    由 check_first_search 在啟動時把關）。

    - **已被買走／已消失的掛單直接略過，往下看。** 搜尋索引更新得比較慢，剛被買走的掛單
      還會留在結果最前面一陣子（2026-12-31 實跑：一筆 whisper 回 404 之後，連續 4 次重新搜尋
      它都還排在第一筆、fetch 標成 gone，整輪因此中斷）。fetch 回來的狀態是即時的，
      它標成 gone 就是買不到，略過它不算買貴。
    - **還在架上、但這次執行已經出手過的掛單（seen）不略過**，直接結束這次嘗試、重新搜尋。
      它可能還買得到，往下找就真的是買貴了。
    - 這批全部都被買走就回 (None, None)；只看 fetch 回來的這一批（最多 MAX_FETCH 筆），不再往後抓。

    本腳本的前提是查詢條件設為 **Instant Buyout（`status.option = "securable"`）**，
    這種掛單一定帶 `hideout_token`（可直接傳送過去自助購買，賣家離線也能買），
    所以這裡直接取值不做退路。若查詢沒設成 securable，可能撈到只有 `whisper_token`
    的掛單（例如通貨頁那類，那支 API 只是發密語給賣家、不會傳送），會在這裡 KeyError。
    """
    skipped = 0   # 排在前面、已經被買走或消失的筆數
    for row in rows:
        # 已消失（fetch 回 null／沒有 listing）或已被買走（gone，trade 網頁呈 disable 狀態）
        if not row or not row.get("listing") or row.get("gone"):
            skipped += 1
            continue
        if row.get("id") in seen:   # 還在架上，但這次執行已經出手過
            print("[SKIP] 最便宜的那筆已經試過 → 重新搜尋")
            return None, None
        if skipped:
            print(f"[PICK] 前面 {skipped} 筆已被買走（索引還沒更新）→ 取還在架上的最便宜那筆")
        return row, row["listing"]["hideout_token"]

    print(f"[SKIP] 這批 {skipped} 筆都已被買走 → 重新搜尋")
    return None, None


# === 傳送成功後的影像辨識 + 自動購買（與 scavenger.py 相同）===
def buy_flow(stash_x, stash_y):
    # 影像辨識等商店 UI；逾時(非 loading 階段 >30s)則強制返回藏身處，進下一輪
    if not wait_until_stash_visible():
        print("[BUY] 等待商店 UI 逾時 → 強制 go_hideout，這一輪重試")
        go_hideout()
        return False
    click_slot(stash_x, stash_y)
    go_hideout()
    return True


# === 購買紀錄：把 fetch 回來的掛單整理成文字，寫進 PURCHASE_LOG ===
def format_price(listing):
    """掛單標價，例 "3 chaos"；掛單沒有標價就回空字串。"""
    price = listing.get("price") or {}
    if price.get("amount") is None:
        return ""
    return f"{price['amount']} {price.get('currency')}"


def _format_property(prop):
    """把 properties / requirements 的一項轉成一行文字。

    一般是「名稱: 值」；displayMode 3 的名稱本身是帶 {0}、{1} 的句型，值要填進去；沒有值的只有名稱。
    """
    name = prop.get("name") or ""
    values = [str(v[0]) for v in (prop.get("values") or [])]
    if prop.get("displayMode") == 3:
        for i, v in enumerate(values):
            name = name.replace("{%d}" % i, v)
        return name
    if not values:
        return name
    return f"{name}: {', '.join(values)}"


def _mod_text(mod):
    """把一條詞綴轉成文字。

    詞綴有兩種長相：純字串，或是物件（文字在 description 裡；2026-12-30 POE2 實測是這種）。
    文字裡的 `[ContainsIncursion|Vaal Beacons]`、`[Critical]` 是交易站的標記，只留要顯示的那一段。
    """
    text = (mod.get("description") or "") if isinstance(mod, dict) else str(mod)
    return re.sub(r"\[([^\[\]|]*\|)?([^\[\]]*)\]", r"\2", text)


def format_item(item):
    """把 fetch 回來的 item 整理成多行文字，各區塊之間用 -------- 分隔。

    詞綴不寫死欄位名：item 裡所有以 Mods 結尾的清單都列出來（implicitMods、explicitMods、
    craftedMods、enchantMods、POE2 的 runeMods…），這樣 POE1 與 POE2 共用，之後多出新的類別也不會漏。
    """
    blocks = []

    head = [s for s in (item.get("name"), item.get("typeLine")) if s]
    if item.get("rarity"):
        head.append(f"Rarity: {item['rarity']}")
    blocks.append(head)

    blocks.append([_format_property(p) for p in item.get("properties") or []])

    reqs = [_format_property(p) for p in item.get("requirements") or []]
    if reqs:
        blocks.append(["Requirements: " + ", ".join(reqs)])

    if item.get("ilvl"):
        blocks.append([f"Item Level: {item['ilvl']}"])

    for key, mods in item.items():
        if key.endswith("Mods") and isinstance(mods, list) and mods:
            blocks.append([f"{{ {key} }}"] + [_mod_text(m) for m in mods])

    flags = [label for field, label in (("corrupted", "Corrupted"), ("duplicated", "Mirrored"),
                                        ("split", "Split"), ("synthesised", "Synthesised"),
                                        ("fractured", "Fractured")) if item.get(field)]
    if item.get("identified") is False:
        flags.append("Unidentified")
    blocks.append(flags)

    return "\n--------\n".join("\n".join(b) for b in blocks if b)


def log_purchase(row):
    """把買到的這一筆掛單寫進 PURCHASE_LOG。

    「買到」指的是傳送成功、也點完賣家倉庫那一格（buy_flow 回傳 True）；
    本腳本不會檢查物品有沒有真的進背包，所以紀錄的是「出手買了這一件」。
    """
    listing = row["listing"]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    title = [stamp, f"標價 {format_price(listing) or '（無標價）'}",
             f"賣家 {listing['account']['name']}"]
    if listing.get("fee") is not None:
        title.append(f"手續費 {listing['fee']}")

    os.makedirs(PURCHASE_LOG_DIR, exist_ok=True)
    with open(PURCHASE_LOG, "a", encoding="utf-8") as f:
        f.write(f"===== {' | '.join(title)} =====\n{format_item(row.get('item') or {})}\n\n")


def main():
    print(f"[CFG] REALM={REALM} LEAGUE={LEAGUE} QUERY_ID={QUERY_ID}")
    print(f"[CFG] SEARCH_URL={SEARCH_URL}")
    print(f"[CFG] 購買紀錄寫在：{PURCHASE_LOG}")

    seen = set()  # 已處理過的 listing id，避免每輪重複密語／重複判斷同一筆

    # 1) 把 QUERY_ID 解成查詢 payload；失敗原因已由 get_payload() 印出
    payload = get_payload()
    if not payload:
        return
    print("[OK] 已解出查詢 payload，開始輪詢一般搜尋...")

    with httpx.Client(timeout=30.0) as client:

        bought = 0     # 已買到幾件，也就是已完成幾輪
        attempts = 0   # 目前這一輪已經嘗試幾次；買到就歸零
        in_demand_id = None   # 上一次遇到「已有人發動傳送」的那筆 listing id
        in_demand_hits = 0    # 同一筆已經連續遇到幾次
        # 2) 持續輪詢一般搜尋。只有買到才算完成一輪；沒買到（查無結果、跳過、傳送失敗、
        #    購買流程逾時、出錯）就留在同一輪，重新搜尋 → 傳送 → 購買，不沿用上一次的掛單。
        while bought < ROUNDS and attempts < MAX_ATTEMPTS:
            attempts += 1
            if attempts > 1:
                print(f"[RETRY] 第 {bought + 1}/{ROUNDS} 輪還沒買到 → "
                      f"第 {attempts}/{MAX_ATTEMPTS} 次嘗試")
            try:
                query_id, hashes, total, inexact = search(client, payload)
                check_first_search(total, inexact)   # 只有啟動後第一次搜尋會真的檢查；不通過就結束程式
                if not hashes:
                    continue
                rows = fetch(client, query_id, hashes)
                if not rows:
                    continue

                target, token = pick_cheapest(rows, seen)
                if target is None:
                    continue

                listing = target["listing"]
                seen.add(target["id"])
                stash_x = listing["stash"]["x"]
                stash_y = listing["stash"]["y"]
                price = listing.get("price") or {}

                wresp = whisper(client, token)
                print(f"[WHISPER] <{wresp.status_code}> {(wresp.text or '')[:120]} | "
                      f"seller={listing['account']['name']} stash=({stash_x},{stash_y}) "
                      f"price={price.get('amount')} {price.get('currency')} fee={listing.get('fee')}")

                # 角色不在線上就不用再跑了，每一筆都會是同樣的 400
                if wresp.status_code == 400 and "in-game" in (wresp.text or "").lower():
                    print("[ERR] 帳號目前不在遊戲中，無法傳送。請先登入角色再執行。")
                    return

                # 判定傳送是否成功
                success, cont = whisper_result(wresp)

                # in demand：已經有別人發動傳送、但商品還沒被買下。通常對方幾秒內就會買走，
                # 所以先不跟、當作這次沒買到，並把這筆從 seen 拿掉，讓下一次搜尋還能再看它。
                # 重新搜尋後最便宜的還是這一筆、而且仍然 in demand，連續達到 IN_DEMAND_PATIENCE 次
                # 就當作對方佔著不買，帶 continue 硬傳過去。硬傳只做一次：這筆會留在 seen 裡。
                if not success and cont is not None:
                    if target["id"] != in_demand_id:
                        in_demand_id, in_demand_hits = target["id"], 0
                    in_demand_hits += 1
                    if in_demand_hits < IN_DEMAND_PATIENCE:
                        seen.discard(target["id"])
                        print(f"[IN-DEMAND] 已有人發動傳送，先不跟（第 {in_demand_hits}/{IN_DEMAND_PATIENCE} 次）"
                              " → 重新搜尋，還是這一筆才硬傳")
                    else:
                        print(f"[IN-DEMAND] 連續 {in_demand_hits} 次都是這一筆、仍然有人佔著 → 帶 continue 硬傳")
                        wresp = whisper(client, token, cont)
                        print(f"[WHISPER] <{wresp.status_code}> {(wresp.text or '')[:120]} | continue={cont}")
                        success, _ = whisper_result(wresp)
                        in_demand_id, in_demand_hits = None, 0
                else:
                    in_demand_id, in_demand_hits = None, 0

                if success:
                    print("[BUY] 傳送成功 → 執行影像辨識購買流程...")
                    if buy_flow(stash_x, stash_y):
                        bought += 1
                        attempts = 0   # 這一輪完成，下一輪的嘗試次數重新算
                        print(f"[BUY] 完成一次購買（第 {bought}/{ROUNDS} 輪）")
                        log_purchase(target)

            except Exception:
                traceback.print_exc()
            finally:
                # 不論這次是買到、跳過還是出錯，都固定間隔再進下一次
                time.sleep(POLL_INTERVAL)

        if bought < ROUNDS:
            print(f"[ABORT] 第 {bought + 1}/{ROUNDS} 輪連續 {MAX_ATTEMPTS} 次都沒買到 → 中斷整輪")
        print(f"[DONE] 目標 {ROUNDS} 輪，成功購買 {bought} 件")


if __name__ == "__main__":
    main()
