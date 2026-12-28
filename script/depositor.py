import time
import sys, os
from datetime import datetime
import cv2

# 取得根目錄路徑（讓 from setting import 可用）
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(root_dir)
from setting import REALM
from util_config import load_rect_from_ini
from util_image import grab_region, detect_template
from stash_click import ahk, smooth_move_to   # 沿用同一個 AHK 實例與平滑移動

# === 依 REALM 切資源資料夾（poe1 / poe2），路徑錨定本檔位置不受 cwd 影響 ===
RESOURCE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resource", REALM)

# === 區域設定 ===
stash_object_rect = load_rect_from_ini(os.path.join(RESOURCE_DIR, "stash_object.ini"))   # 藏身處倉庫物件（點擊）
inventory_rect    = load_rect_from_ini(os.path.join(RESOURCE_DIR, "inventory_grid.ini")) # 背包前 40 格
stash_ui_rect     = load_rect_from_ini(os.path.join(RESOURCE_DIR, "stash_ui.ini"))       # 倉庫 UI 檢查區
inventory_ui_rect = load_rect_from_ini(os.path.join(RESOURCE_DIR, "inventory_ui.ini"))   # 背包 UI 檢查區

# === UI 檢查模板 ===
stash_ui_tmpl     = cv2.imread(os.path.join(RESOURCE_DIR, "stash_ui.png"))
inventory_ui_tmpl = cv2.imread(os.path.join(RESOURCE_DIR, "inventory_ui.png"))

THRESH_UI = 0.95
UI_CHECK_TIMEOUT = 30   # 等倉庫 + 背包 UI 同時出現的逾時秒數

# 背包前 40 格：5 列（高）× 8 行（寬），每格等大
INV_ROWS = 5
INV_COLS = 8
CELL_W = inventory_rect["width"] / INV_COLS
CELL_H = inventory_rect["height"] / INV_ROWS

# === 存入模式 ===
MODE_ALL = "all"      # 預設：前 40 格全部點一遍
MODE_FIRST = "first"  # 只點左上角第一格（scavenger 每買一單就存一次時用）
MODES = (MODE_ALL, MODE_FIRST)

# === MODE_FIRST 的物品紀錄 ===
# 存入前先對第一格按 Ctrl+C 複製物品資訊，寫進 log 當作「確實買到」的紀錄。
# 物品資訊本身不含價格，所以呼叫端可以另外給 price（scavenger 給的是雲端回報的掛單標價），
# 會寫在該筆紀錄的標題列。
# 每次啟動一個新檔，檔名帶啟動時間；第一次寫入時才建立（沒買到東西就不會有檔案）
PURCHASE_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scavenger_logs")
PURCHASE_LOG = os.path.join(
    PURCHASE_LOG_DIR, f"purchases_{datetime.now().strftime('%Y%m%d-%H%M%S')}.log")
HOVER_SETTLE = 0.3    # 游標停到格子上後，等 tooltip 出現的秒數
COPY_TIMEOUT = 1.5    # 按下 Ctrl+C 後等剪貼簿有內容的秒數
# 上一次複製到的物品資訊（同一次執行內）。這次複製到一模一樣的內容，
# 代表上次沒存進倉庫、東西還留在第一格
_last_copied = None


class DepositFailed(RuntimeError):
    """上一單的物品還留在背包第一格：存倉沒有成功。"""


def _rect_center(rect):
    return int(rect["x"] + rect["width"] / 2), int(rect["y"] + rect["height"] / 2)


def _left_click():
    ahk.send_input("{LButton down}")
    time.sleep(0.05)
    ahk.send_input("{LButton up}")


def open_stash():
    """平滑移動到藏身處倉庫物件中心 → 左鍵點擊 → 等 5 秒讓角色走過去互動。"""
    cx, cy = _rect_center(stash_object_rect)
    smooth_move_to(cx, cy, duration=1.5, steps=30)
    _left_click()
    print(f"[STASH] 點擊倉庫物件 ({cx},{cy})，等待 5 秒走過去互動...")
    time.sleep(5)


def _both_ui_open():
    s = detect_template(grab_region(stash_ui_rect), stash_ui_tmpl, THRESH_UI)
    i = detect_template(grab_region(inventory_ui_rect), inventory_ui_tmpl, THRESH_UI)
    return s and i


def wait_until_both_ui_open(timeout=UI_CHECK_TIMEOUT):
    """輪詢直到「倉庫 UI」與「背包 UI」兩張圖都出現在畫面上；逾時回傳 False。"""
    t_start = time.time()
    while time.time() - t_start < timeout:
        if _both_ui_open():
            print("[STASH] 倉庫 + 背包 UI 已開啟")
            return True
    print(f"[STASH] {timeout}s 內未同時偵測到倉庫/背包 UI")
    return False


def _cell_center(col, row):
    return (int(inventory_rect["x"] + col * CELL_W + CELL_W / 2),
            int(inventory_rect["y"] + row * CELL_H + CELL_H / 2))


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


def _append_log(entry):
    os.makedirs(os.path.dirname(PURCHASE_LOG), exist_ok=True)
    with open(PURCHASE_LOG, "a", encoding="utf-8") as f:
        f.write(entry)


def _record_item(text, price=None):
    """把複製到的物品資訊寫進 PURCHASE_LOG；與上一次一模一樣就丟 DepositFailed。
    price：這一單的標價（例 "3 exalted"），有給就寫在標題列。"""
    global _last_copied
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    priced = f" | 標價 {price}" if price else ""

    if not text:
        print("[STASH] 第一格複製不到物品資訊（格子是空的？），照常點擊")
        _append_log(f"===== {stamp}{priced} | 第一格複製不到物品資訊 =====\n\n")
        return

    if text == _last_copied:
        _append_log(f"===== {stamp}{priced} | 存倉失敗：第一格的物品與上一次相同 =====\n\n")
        raise DepositFailed("第一格的物品資訊與上一次一模一樣：上一單沒有存進倉庫，東西還留在背包")

    _append_log(f"===== {stamp}{priced} =====\n{text}\n\n")
    _last_copied = text
    print(f"[STASH] 買到{'（' + price + '）' if price else ''}：" + " | ".join(text.split("\n")[:4]))


def deposit(mode=MODE_ALL, price=None):
    """ctrl 全程按住，逐格 ctrl+左鍵把背包的格子丟進倉庫。
    MODE_ALL：前 40 格，由最左 col 起、每 col 由上至下點 5 格，再往右換下一 col。
    MODE_FIRST：只點左上角第一格；點之前先複製物品資訊寫 log，
                並與上一次比對，一模一樣就丟 DepositFailed（上一單沒存進去）。
                price 有給就一併寫進那筆紀錄。
    每格點該格中心，格間平滑移動約 0.5 秒，每點完一格停頓 0.5 秒；最後放開 ctrl。"""
    if mode == MODE_FIRST:
        cells = [(0, 0)]
        # 先把游標停到第一格、複製並檢查，通過了才按 ctrl 點下去
        smooth_move_to(*_cell_center(0, 0), duration=0.5)
        _record_item(_copy_hovered_item(), price)
    else:
        cells = [(col, row) for col in range(INV_COLS) for row in range(INV_ROWS)]

    ahk.key_down("Ctrl")
    time.sleep(0.1)
    try:
        for col, row in cells:
            tx, ty = _cell_center(col, row)
            smooth_move_to(tx, ty, duration=0.5)
            _left_click()
            time.sleep(0.5)
    finally:
        ahk.key_up("Ctrl")
    print("[STASH] 已存入背包" + ("左上角第一格" if mode == MODE_FIRST else "前 40 格"))


def main(mode=MODE_ALL, price=None):
    """mode：MODE_ALL（預設，前 40 格全部點一遍）或 MODE_FIRST（只點左上角第一格）。
    price：MODE_FIRST 時寫進購買紀錄的標價（例 "3 exalted"）。
    回傳是否有做存入（倉庫/背包 UI 沒開起來時為 False）。"""
    if mode not in MODES:
        raise ValueError(f"mode 必須是 {MODES} 其中之一，收到 {mode!r}")
    print(f"[CFG] REALM={REALM} mode={mode}")
    # 1. 假設角色目前閒置在自己的藏身處
    # 2~3. 點擊藏身處倉庫物件並等待走過去互動
    open_stash()
    # 4. 檢查倉庫 + 背包 UI 是否都已開啟
    if not wait_until_both_ui_open():
        print("[ABORT] 倉庫/背包 UI 未開啟，中止存倉")
        return False
    # 5. 依模式把背包的格子 ctrl+左鍵存入倉庫
    deposit(mode, price)
    print("[DONE] 存倉完成")
    return True


if __name__ == "__main__":
    # 用法：python depositor.py [all|first]，不帶參數 = all
    cli_mode = sys.argv[1] if len(sys.argv) > 1 else MODE_ALL
    if cli_mode not in MODES:
        raise SystemExit(f"用法：python depositor.py [{'|'.join(MODES)}]")
    time.sleep(10)
    main(cli_mode)
