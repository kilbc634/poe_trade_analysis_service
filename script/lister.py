import time
import sys, os
import csv
import argparse
from datetime import datetime
import cv2
import numpy as np

# 取得根目錄路徑（讓 from setting import 可用）
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(root_dir)
from setting import REALM
from util_config import load_rect_from_ini
from util_image import grab_region, sct
from stash_click import ahk, smooth_move_to   # 沿用同一個 AHK 實例與平滑移動

# =====================================================================================
# 上架腳本：把倉庫頁裡指定格子的物品，分批搬到背包 → 找安潔開商人頁 → 定價上架 → 回倉庫頁。
#
# 起始狀態：角色站在藏身處倉庫旁，倉庫 UI 開著、停在來源那一頁（倉庫右側分頁清單裡 lister_stash_tab.png 那一列），
#           背包 UI 也開著，背包前 40 格是空的。
# 用法：    python lister.py <清單檔.csv> [--delay 秒] [--max-batches N]
# 清單檔：  一行一件，`col,row,price,currency,match`，# 開頭是註解。
#           col,row   倉庫頁的格子座標（0~11，左上角是 0,0；等於交易站 listing.stash 的 x,y）
#           price     標價（正整數）
#           currency  E = 崇高石、D = 神聖石、C = 混沌石（只支援這三種）
#           match     選填。取物前對該格按 Ctrl+C，物品文字要包含這段字才會取；多段用 & 連接（全部都要有）。
#                     用來防止格子裡已經換成別的東西（倉庫被動過、清單過期）。
# 一批最多 BATCH_MAX 件、同一批一定同價位同通貨：第一件走定價彈窗，其餘用 Ctrl+右鍵沿用上一件的價格。
# 任何一步的檢查沒過就立刻停下來（ListerAbort），不會猜著繼續做。
# =====================================================================================

# === 依 REALM 切資源資料夾（poe1 / poe2），路徑錨定本檔位置不受 cwd 影響 ===
RESOURCE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resource", REALM)
GAME_TITLE = "Path of Exile 2" if REALM == "poe2" else "Path of Exile"


def _rect(name):
    return load_rect_from_ini(os.path.join(RESOURCE_DIR, name + ".ini"))


def _tmpl(name):
    path = os.path.join(RESOURCE_DIR, name + ".png")
    img = cv2.imread(path)
    if img is None:
        raise RuntimeError(f"讀不到特徵圖：{path}")
    return img


# === 區域設定 ===
# 來源倉庫頁用倉庫「右側的分頁清單」判斷，不用上方那一排頁籤：上方那排可以左右滑動，頁籤位置每次不一定相同
stash_tablist_rect  = _rect("lister_stash_tablist")    # 倉庫右側的分頁清單（整個清單的範圍）
stash_marker_rect   = _rect("lister_stash_tab_marker") # 清單左邊那一條裡，「目前所在分頁」箭頭的位置（只用它的 x 範圍）
inventory_ui_rect   = _rect("inventory_ui")            # 背包 UI 檢查區（與 depositor 共用）
stash_grid_rect     = _rect("lister_stash_grid")       # 自己倉庫頁的 12×12 格
inventory_rect      = _rect("inventory_grid")          # 背包前 40 格（與 depositor 共用）
ange_label_rect     = _rect("lister_ange_label")       # 站在倉庫旁時，安潔名牌的位置
stash_label_rect    = _rect("lister_stash_label")      # 站在安潔旁時，倉庫名牌的位置
world_view_rect     = _rect("lister_world_view")       # 左右兩個面板之間看得到場景的範圍（名牌不在預期位置時的搜尋範圍）
merchant_ui_rect    = _rect("lister_merchant_ui")      # 商人頁的「商店」頁籤
merchant_grid_rect  = _rect("lister_merchant_grid")    # 商人頁的 12×12 格
# 商人頁的分頁（只取位置，用來點擊）。目前那一頁放不下這一批時，依序換到這幾頁找空位
merchant_tab_rects  = [_rect("lister_merchant_tab_1"), _rect("lister_merchant_tab_2")]
price_popup_rect    = _rect("lister_price_popup")      # 定價彈窗的標題「設定物品價格」
amount_field_rect   = _rect("lister_amount_field")     # 彈窗的數量輸入欄（只取位置：點它的中心取得焦點）
currency_field_rect = _rect("lister_currency_field")   # 彈窗的通貨下拉欄（收合時）
currency_list_rect  = _rect("lister_currency_list")    # 下拉選單展開後的清單範圍

# === 特徵圖 ===
stash_tab_tmpl    = _tmpl("lister_stash_tab")          # 分頁清單裡「來源那一頁」的那一列（圖示 + 名稱）
stash_marker_tmpl = _tmpl("lister_stash_tab_marker")   # 「目前所在分頁」的箭頭
inventory_ui_tmpl = _tmpl("inventory_ui")
ange_label_tmpl   = _tmpl("lister_ange_label")
stash_label_tmpl  = _tmpl("lister_stash_label")
merchant_ui_tmpl  = _tmpl("lister_merchant_ui")
price_popup_tmpl  = _tmpl("lister_price_popup")
CURRENCY_NAMES = {"E": "崇高石", "D": "神聖石", "C": "混沌石"}
currency_tmpl = {c: _tmpl(f"lister_currency_{c}") for c in CURRENCY_NAMES}   # 圖示 + 名稱，清單列與收合欄位共用

# === 閾值（2026-12-31 取樣時的實測分數寫在各行後面）===
THRESH_UI       = 0.95   # 分頁清單裡來源那一列、背包、商人頁、彈窗標題：對的 1.00，其他畫面 0.56 以下
THRESH_MARKER   = 0.90   # 目前所在分頁的箭頭：對的 0.997~1.00，沒有箭頭的列 0.40 以下
THRESH_LABEL    = 0.93   # 場景裡的名牌：對的 0.99~1.00；「公會倉庫」對「倉庫」是 0.90，所以另外限制搜尋範圍
THRESH_CURRENCY = 0.90   # 通貨：對的 0.95~1.00（含滑鼠停在上面的反白），別的通貨 0.73 以下
LABEL_PAD       = 60     # 名牌的搜尋範圍往外擴幾個像素（角色站位差幾步，名牌會跟著偏）
THRESH_LABEL_WIDE = 0.95 # 在整個場景範圍找名牌時用的門檻：要高過「公會倉庫」的 0.90

# === 格子 ===
STASH_ROWS = 12
STASH_COLS = 12
INV_ROWS = 5
INV_COLS = 8
BATCH_MAX = INV_ROWS * INV_COLS   # 一批最多 40 件（背包前 40 格）
# 判斷格子裡有沒有東西：取格子中心 32×32，空格最亮只有 24（游標停在上面也一樣），有物品時是 255
CELL_PROBE = 16
CELL_OCCUPIED_MAX = 60

# === 等待秒數 ===
UI_TIMEOUT     = 15    # 走過去開倉庫／商人頁
LABEL_TIMEOUT  = 5     # 名牌暫時被擋住（對話、提示）時，等它出現的秒數
POPUP_TIMEOUT  = 5     # 定價彈窗出現／消失
CELL_TIMEOUT   = 3     # 點了之後等那一格變空
FIELD_TIMEOUT  = 3     # 下拉選單、數量欄的反應
HOVER_SETTLE   = 0.3   # 游標停到格子上後，等 tooltip 出現的秒數
COPY_TIMEOUT   = 1.5   # 按下 Ctrl+C 後等剪貼簿有內容的秒數（物品資訊、數量欄共用；實測都是 0.12 秒左右）
AMOUNT_RETRIES = 3     # 數量打完複製出來不對時，重打幾次
SAFE_MOUSE_POS = (960, 950)   # 不擋任何檢查區、也不會停在物品上的位置

# === 上架紀錄 ===
# 每次啟動一個新檔，檔名帶啟動時間；第一次寫入時才建立。*.log 已在 .gitignore。
LIST_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lister_logs")
LIST_LOG = os.path.join(LIST_LOG_DIR, f"listed_{datetime.now().strftime('%Y%m%d-%H%M%S')}.log")


class ListerAbort(RuntimeError):
    """某一步的檢查沒過：停止整個流程，畫面留在出事的那一步。"""


def _save_abort_screenshot():
    """中止的當下把整個螢幕存成圖，放在紀錄檔旁邊，事後才看得出是哪一步、畫面長什麼樣。"""
    try:
        img = np.array(sct.grab(sct.monitors[1]))[:, :, :3]
        path = LIST_LOG[:-4] + "_abort.png"
        os.makedirs(LIST_LOG_DIR, exist_ok=True)
        cv2.imwrite(path, img)
        print(f"[ABORT] 中止當下的畫面存在：{path}")
    except Exception as e:   # 存不了圖不能蓋掉原本的中止原因
        print(f"[ABORT] 中止當下的畫面沒有存成功：{e}")


def _log(text):
    os.makedirs(LIST_LOG_DIR, exist_ok=True)
    with open(LIST_LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {text}\n")


# -------------------------------------------------------------------------------------
# 影像
# -------------------------------------------------------------------------------------
def _find(rect, tmpl, pad=5):
    """在 rect（往外擴 pad）裡找 tmpl，回傳 (分數, 命中處中心的螢幕座標)。"""
    region = grab_region(rect, pad)
    res = cv2.matchTemplate(region, tmpl, cv2.TM_CCOEFF_NORMED)
    res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)   # 全黑之類沒有變化的區域會算出 NaN／inf
    _, score, _, loc = cv2.minMaxLoc(res)
    ox, oy = max(rect["x"] - pad, 0), max(rect["y"] - pad, 0)
    h, w = tmpl.shape[:2]
    return score, (ox + loc[0] + w // 2, oy + loc[1] + h // 2)


def _present(rect, tmpl, threshold=THRESH_UI, pad=5):
    return _find(rect, tmpl, pad)[0] >= threshold


def _wait(cond, timeout, interval=0.1):
    """輪詢 cond() 直到為真；逾時回傳 False。"""
    t_start = time.time()
    while time.time() - t_start < timeout:
        if cond():
            return True
        time.sleep(interval)
    return False


def _rect_center(rect):
    return int(rect["x"] + rect["width"] / 2), int(rect["y"] + rect["height"] / 2)


def _cell_center(rect, cols, rows, col, row):
    return (int(rect["x"] + (col + 0.5) * rect["width"] / cols),
            int(rect["y"] + (row + 0.5) * rect["height"] / rows))


def stash_cell(col, row):
    return _cell_center(stash_grid_rect, STASH_COLS, STASH_ROWS, col, row)


def inv_cell(index):
    """背包第 index 格的中心。順序與 Ctrl+點擊放進背包的順序相同：最左一行由上到下，再往右一行。"""
    return _cell_center(inventory_rect, INV_COLS, INV_ROWS, index // INV_ROWS, index % INV_ROWS)


def _occupied(center):
    cx, cy = center
    probe = grab_region({"x": cx - CELL_PROBE, "y": cy - CELL_PROBE,
                         "width": CELL_PROBE * 2, "height": CELL_PROBE * 2}, pad=0)
    return int(probe.max()) > CELL_OCCUPIED_MAX


# -------------------------------------------------------------------------------------
# 輸入
# -------------------------------------------------------------------------------------
def _click(button="LButton", mods=()):
    """按住 mods → 按一下 button → 放開 mods。"""
    for m in mods:
        ahk.key_down(m)
    time.sleep(0.15)
    try:
        ahk.send_input("{%s down}" % button)
        time.sleep(0.08)
        ahk.send_input("{%s up}" % button)
        time.sleep(0.1)
    finally:
        for m in reversed(mods):
            ahk.key_up(m)
    time.sleep(0.1)


def _move(pos, duration=0.25):
    smooth_move_to(pos[0], pos[1], duration=duration)


def _park_mouse():
    _move(SAFE_MOUSE_POS)
    time.sleep(0.2)


def _copy_hovered_item():
    """游標已停在物品上：清空剪貼簿 → Ctrl+C → 回傳複製到的物品資訊（格子是空的則回傳空字串）。"""
    time.sleep(HOVER_SETTLE)
    ahk.set_clipboard("")
    ahk.send_input("^c")
    t_start = time.time()
    while time.time() - t_start < COPY_TIMEOUT:
        text = (ahk.get_clipboard() or "").replace("\r\n", "\n").strip()
        if text:
            return text
        time.sleep(0.05)
    return ""


def copy_amount():
    """數量欄已取得焦點：清空剪貼簿 → Ctrl+A → Ctrl+C → 回傳欄位裡的文字（空欄、或沒複製到，回傳空字串）。
    讀的是欄位實際的內容，不是從畫面辨識。複製完欄位會停在全選狀態，這時按 Enter 一樣會送出（2026-12-31 實測）。"""
    ahk.set_clipboard("")
    time.sleep(0.05)
    ahk.send_input("^a")
    time.sleep(0.15)
    ahk.send_input("^c")
    t_start = time.time()
    while time.time() - t_start < COPY_TIMEOUT:
        text = (ahk.get_clipboard() or "").strip()
        if text:
            return text
        time.sleep(0.05)
    return ""


# -------------------------------------------------------------------------------------
# 清單
# -------------------------------------------------------------------------------------
def load_list(path):
    """讀清單檔，回傳 [{col,row,price,currency,match,line}]；格式不對直接丟 ValueError。"""
    entries, seen = [], set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        for n, row in enumerate(csv.reader(f), 1):
            if not row or not row[0].strip() or row[0].lstrip().startswith("#"):
                continue
            cells = [c.strip() for c in row]
            if len(cells) < 4:
                raise ValueError(f"第 {n} 行欄位不足（要 col,row,price,currency[,match]）：{row}")
            col, r, price, cur = cells[:4]
            if not (col.isdigit() and r.isdigit() and price.isdigit()):
                raise ValueError(f"第 {n} 行的 col／row／price 必須是非負整數：{row}")
            col, r, price, cur = int(col), int(r), int(price), cur.upper()
            if not (col < STASH_COLS and r < STASH_ROWS):
                raise ValueError(f"第 {n} 行的格子超出 0~{STASH_COLS - 1}：{row}")
            if price <= 0:
                raise ValueError(f"第 {n} 行的價格必須大於 0：{row}")
            if cur not in CURRENCY_NAMES:
                raise ValueError(f"第 {n} 行的通貨只能是 {'／'.join(CURRENCY_NAMES)}：{row}")
            if (col, r) in seen:
                raise ValueError(f"第 {n} 行的格子 ({col},{r}) 在清單裡重複了")
            seen.add((col, r))
            entries.append({"col": col, "row": r, "price": price, "currency": cur,
                            "match": [m.strip() for m in ",".join(cells[4:]).split("&") if m.strip()],
                            "line": n})
    return entries


def make_batches(entries):
    """同價位同通貨的排在一起（依清單裡第一次出現的順序），每 BATCH_MAX 件切一批。"""
    groups = {}
    for e in entries:
        groups.setdefault((e["price"], e["currency"]), []).append(e)
    return [g[i:i + BATCH_MAX] for g in groups.values() for i in range(0, len(g), BATCH_MAX)]


# -------------------------------------------------------------------------------------
# 流程
# -------------------------------------------------------------------------------------
def check_game_focused():
    win = ahk.active_window
    title = win.title if win else ""
    if title != GAME_TITLE:
        raise ListerAbort(f"目前在最上層的視窗是「{title}」，不是「{GAME_TITLE}」")


def _source_tab_selected():
    """倉庫右側的分頁清單裡找得到來源那一頁的那一列，而且「目前所在分頁」的箭頭就在它左邊。
    只找到那一列不夠：那一列不論有沒有被選到都在清單裡，差別只在左邊有沒有箭頭。"""
    score, (_, cy) = _find(stash_tablist_rect, stash_tab_tmpl, pad=0)
    if score < THRESH_UI:
        return False
    mh = stash_marker_tmpl.shape[0]
    beside = {"x": stash_marker_rect["x"], "y": cy - mh // 2,
              "width": stash_marker_rect["width"], "height": mh}
    return _find(beside, stash_marker_tmpl, pad=4)[0] >= THRESH_MARKER


def _stash_page_open():
    return _source_tab_selected() and _present(inventory_ui_rect, inventory_ui_tmpl)


def ensure_stash_page(timeout=UI_TIMEOUT):
    """確認倉庫 UI 開著、停在來源那一頁，背包 UI 也開著。每一批開始前都檢查一次。
    先把游標移開：游標停在倉庫物品上時，物品說明框會蓋住右側的分頁清單。"""
    _park_mouse()
    if not _wait(_stash_page_open, timeout):
        raise ListerAbort("倉庫沒有停在來源那一頁（右側分頁清單裡找不到 lister_stash_tab.png 那一列，"
                          "或它左邊沒有目前所在分頁的箭頭），或背包 UI 沒開")
    print("[STASH] 倉庫頁 + 背包 UI 已開啟")


def ensure_inventory(expect):
    """背包前 40 格必須剛好是「前 expect 格有東西、其餘是空的」。
    背包裡有不在預期內的東西時不能繼續：Ctrl+右鍵會把它們也照上一件的價格上架。"""
    _park_mouse()
    occupied = [i for i in range(BATCH_MAX) if _occupied(inv_cell(i))]
    if occupied != list(range(expect)):
        raise ListerAbort(f"背包前 {BATCH_MAX} 格應該只有前 {expect} 格有東西，"
                          f"實際有東西的格子（由左行往右、每行由上到下編號）：{occupied}")


def take_from_stash(batch):
    """把這一批的物品逐個 Ctrl+左鍵搬到背包，回傳實際搬了的那幾筆。
    格子是空的、或 match 對不上的會跳過（寫進紀錄），不會中止。"""
    taken = []
    for e in batch:
        pos = stash_cell(e["col"], e["row"])
        tag = f"({e['col']},{e['row']})"
        _move(pos)
        time.sleep(0.15)   # 等上一格的 tooltip 消失，它會蓋到旁邊的格子
        if not _occupied(pos):
            print(f"[SKIP] {tag} 是空格")
            _log(f"{tag} | 跳過：空格")
            continue
        if e["match"]:
            text = _copy_hovered_item()
            missing = [m for m in e["match"] if m not in text]
            if missing:
                head = " | ".join(text.split("\n")[2:4]) if text else "（複製不到物品資訊）"
                print(f"[SKIP] {tag} 不是清單上的東西：缺「{'」「'.join(missing)}」，實際是 {head}")
                _log(f"{tag} | 跳過：物品不符（缺 {missing}），實際 {head}")
                continue
        _click("LButton", ("Ctrl",))
        if not _wait(lambda: not _occupied(pos), CELL_TIMEOUT):
            raise ListerAbort(f"{tag} Ctrl+左鍵之後物品還在倉庫裡（背包滿了？）")
        taken.append(e)
    return taken


def _locate_label(rect, tmpl, name):
    """找場景裡的名牌，回傳它中心的螢幕座標。
    先在預期位置附近（rect 外擴 LABEL_PAD）找，最多等 LABEL_TIMEOUT 秒；
    都沒有的話，改在整個場景範圍內找一次，門檻用比較高的 THRESH_LABEL_WIDE。兩邊都沒有就中止。"""
    seen = {}

    def nearby():
        seen["score"], seen["pos"] = _find(rect, tmpl, LABEL_PAD)
        return seen["score"] >= THRESH_LABEL

    if _wait(nearby, LABEL_TIMEOUT):
        return seen["pos"]
    score, pos = _find(world_view_rect, tmpl, pad=0)
    if score >= THRESH_LABEL_WIDE:
        print(f"[WARN] {name}的名牌不在預期位置附近（那裡最高 {seen['score']:.2f}），改用在 {pos} 找到的（{score:.2f}）")
        return pos
    raise ListerAbort(f"找不到{name}的名牌（預期位置附近最高 {seen['score']:.2f}，整個場景最高 {score:.2f}）："
                      "角色站的位置和取樣時差太多，或名牌被擋住")


def open_merchant():
    """Ctrl+Alt+左鍵點安潔 → 等商人頁打開。"""
    _park_mouse()
    pos = _locate_label(ange_label_rect, ange_label_tmpl, "安潔")
    _move(pos)
    _click("LButton", ("Ctrl", "Alt"))
    print(f"[MERCHANT] Ctrl+Alt+點擊安潔 {pos}，等待商人頁...")
    _park_mouse()
    if not _wait(lambda: _present(merchant_ui_rect, merchant_ui_tmpl), UI_TIMEOUT):
        raise ListerAbort("商人頁沒有打開")


def _merchant_free():
    """商人頁目前這個分頁還有幾個空格。"""
    return sum(not _occupied(_cell_center(merchant_grid_rect, STASH_COLS, STASH_ROWS, c, r))
               for c in range(STASH_COLS) for r in range(STASH_ROWS))


def ensure_merchant_space(need):
    """確認商人頁目前的分頁放得下 need 件（每件佔一格）；放不下就依序換到 merchant_tab_rects 的分頁找。
    上架會放進目前顯示的那個分頁，中途放滿的話剩下的物品會卡在背包，所以要在開始上架前先確認。"""
    free = _merchant_free()
    if free >= need:
        return
    for n, tab in enumerate(merchant_tab_rects, 1):
        print(f"[MERCHANT] 目前的分頁只剩 {free} 格，放不下 {need} 件 → 換到第 {n} 個分頁")
        _move(_rect_center(tab))
        _click()
        _park_mouse()
        time.sleep(0.8)
        free = _merchant_free()
        if free >= need:
            return
    raise ListerAbort(f"商人頁的分頁都放不下 {need} 件（最後一頁剩 {free} 格）")


def _select_currency(cur):
    """展開下拉選單 → 點選 cur → 確認收合後的欄位顯示的就是它。"""
    tmpl = currency_tmpl[cur]
    _move(_rect_center(currency_field_rect))
    _click()
    found = {}

    def option_visible():
        score, pos = _find(currency_list_rect, tmpl)
        found["score"], found["pos"] = score, pos
        return score >= THRESH_CURRENCY

    if not _wait(option_visible, FIELD_TIMEOUT):
        raise ListerAbort(f"下拉選單裡找不到{CURRENCY_NAMES[cur]}（最高分 {found.get('score', 0):.2f}）")
    _move(found["pos"])
    _click()
    _move(_rect_center(amount_field_rect))   # 游標離開下拉欄，避免反白影響比對
    if not _wait(lambda: _find(currency_field_rect, tmpl)[0] >= THRESH_CURRENCY, FIELD_TIMEOUT):
        raise ListerAbort(f"選完之後，通貨欄顯示的不是{CURRENCY_NAMES[cur]}")


def _enter_amount(price):
    """點數量欄 → Ctrl+A → 逐字輸入（會取代全選的舊內容）→ 把欄位內容複製出來，要和標價完全相同。
    不同就整個重打。輸入法不在英數模式時數字打不進去，會在這裡中止。"""
    want = str(price)
    got = None
    for _ in range(AMOUNT_RETRIES):
        _move(_rect_center(amount_field_rect))
        _click()
        ahk.send_input("^a")
        time.sleep(0.15)
        for ch in want:
            ahk.send_input(ch)
            time.sleep(0.1)
        got = copy_amount()
        if got == want:
            return
    raise ListerAbort(f"數量欄打了 {AMOUNT_RETRIES} 次，複製出來的都不是 {want}（最後是「{got}」）。"
                      "輸入法不是英數模式時會這樣")


def list_first(price, cur):
    """背包第一格：Ctrl+左鍵開定價彈窗 → 選通貨 → 填數量 → Enter。"""
    pos = inv_cell(0)
    _move(pos)
    _click("LButton", ("Ctrl",))
    if not _wait(lambda: _present(price_popup_rect, price_popup_tmpl), POPUP_TIMEOUT):
        raise ListerAbort("Ctrl+左鍵點背包第一格之後，定價彈窗沒有出現")
    _select_currency(cur)
    _enter_amount(price)
    ahk.send_input("{Enter}")
    if not _wait(lambda: not _present(price_popup_rect, price_popup_tmpl), POPUP_TIMEOUT):
        raise ListerAbort("按 Enter 之後定價彈窗沒有關閉")
    if not _wait(lambda: not _occupied(pos), CELL_TIMEOUT):
        raise ListerAbort("定價彈窗關了，但背包第一格的物品還在（沒有上架成功）")


def list_same_price(index):
    """背包第 index 格：Ctrl+右鍵，沿用上一件的價格直接上架。"""
    pos = inv_cell(index)
    _move(pos)
    _click("RButton", ("Ctrl",))
    if not _wait(lambda: not _occupied(pos), CELL_TIMEOUT):
        raise ListerAbort(f"背包第 {index + 1} 格 Ctrl+右鍵之後物品還在（商人頁滿了？）")


def back_to_stash():
    """左鍵點場景裡的「倉庫」名牌 → 等倉庫頁回到來源那一頁。"""
    _park_mouse()
    pos = _locate_label(stash_label_rect, stash_label_tmpl, "倉庫")
    _move(pos)
    _click()
    print(f"[STASH] 點擊倉庫 {pos}，等待倉庫頁...")
    _park_mouse()
    ensure_stash_page()


def run_batch(batch, no, total):
    price, cur = batch[0]["price"], batch[0]["currency"]
    label = f"{price} {CURRENCY_NAMES[cur]}"
    print(f"[BATCH {no}/{total}] {len(batch)} 件，標價 {label}")

    # 1. 每一批開始前都確認倉庫停在來源那一頁、背包是空的
    ensure_stash_page()
    ensure_inventory(0)

    # 2. 逐個 Ctrl+左鍵搬到背包
    taken = take_from_stash(batch)
    if not taken:
        print(f"[BATCH {no}/{total}] 這一批沒有可以搬的物品，略過")
        return 0
    ensure_inventory(len(taken))

    # 3. 找安潔開商人頁，確認目前的分頁放得下這一批
    open_merchant()
    ensure_merchant_space(len(taken))

    # 4. 第一件走定價彈窗，其餘 Ctrl+右鍵沿用價格
    for i, e in enumerate(taken):
        if i == 0:
            list_first(price, cur)
        else:
            list_same_price(i)
        _log(f"({e['col']},{e['row']}) | 上架 {label}" + (f" | {'&'.join(e['match'])}" if e["match"] else ""))
    ensure_inventory(0)
    print(f"[BATCH {no}/{total}] 已上架 {len(taken)} 件（{label}）")

    # 5. 回倉庫頁復位
    back_to_stash()
    return len(taken)


def main(list_path, max_batches=None):
    """回傳上架成功的件數。中途檢查沒過會丟 ListerAbort。"""
    entries = load_list(list_path)
    batches = make_batches(entries)
    if max_batches is not None:
        batches = batches[:max_batches]
    print(f"[CFG] REALM={REALM} 清單={list_path}")
    print(f"[CFG] {len(entries)} 件，分成 {len(batches)} 批；上架紀錄寫在：{LIST_LOG}")

    check_game_focused()
    listed = 0
    try:
        for no, batch in enumerate(batches, 1):
            listed += run_batch(batch, no, len(batches))
    except ListerAbort:
        _save_abort_screenshot()
        raise
    finally:
        # 不論成功或中止，都確定放開修飾鍵
        ahk.key_up("Ctrl")
        ahk.key_up("Alt")
        print(f"[DONE] 這次共上架 {listed} 件")
    return listed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="把倉庫頁裡指定格子的物品分批上架到商人頁")
    parser.add_argument("list", help="清單檔（col,row,price,currency[,match]）")
    parser.add_argument("--delay", type=float, default=10,
                        help="開始前等幾秒，讓你切回遊戲視窗（預設 10）")
    parser.add_argument("--max-batches", type=int, default=None, help="只做前 N 批（測試用）")
    args = parser.parse_args()
    if args.delay > 0:
        print(f"{args.delay:g} 秒後開始，請切到遊戲視窗、停在來源倉庫頁...")
        time.sleep(args.delay)
    try:
        main(args.list, args.max_batches)
    except ListerAbort as e:
        print(f"[ABORT] {e}")
        _log(f"中止：{e}")
        raise SystemExit(1)
