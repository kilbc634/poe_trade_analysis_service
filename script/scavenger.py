"""Live Search 搶快版（本地端）。

監聽與搶單在雲端（worker/scavenger_cloud.py）：雲端收 live search 比本地早約 1 秒。
本腳本主動連到雲端、交出 POESESSID 與查詢目標，之後就等雲端通知「已發動傳送」，
趁角色還在 loading 的時間接手購買（影像辨識等商店 UI → 點格子 → 回藏身處），
買完回報 ready，雲端才會搶下一單。

設定沿用 setting.py：POESESSID / REALM / LEAGUE / QUERY_IDS（全部都會監聽），
另外需要 SCAVENGER_URL、SCAVENGER_SECRET。
"""
import asyncio
import json
import os
import queue
import ssl
import sys
import threading
import time
import traceback

import certifi
import websockets
from websockets.asyncio.client import connect

# 取得根目錄路徑
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(root_dir)
from setting import (
    POESESSID, REALM, LEAGUE, QUERY_IDS,
    SCAVENGER_URL, SCAVENGER_SECRET, SCAVENGER_MAX_BUYS,
)

RECONNECT_DELAY = 5
# 心跳要開著：家用 NAT 默默丟掉連線時，靠它才能發現並重連
PING_INTERVAL = 5
PING_TIMEOUT = 5

# 這些關閉碼代表重連也沒用（設定有問題 / 被另一個實例取代 / POESESSID 多半失效）
FATAL_CLOSE_CODES = {4400, 4401, 4409, 4500}


class CloudLink(threading.Thread):
    """與雲端的長連結，跑在自己的執行緒裡。

    影像辨識與滑鼠操作留在主執行緒，所以這裡只負責收發訊息：
    雲端的 teleport 通知丟進 events 給主執行緒，主執行緒買完呼叫 mark_ready()。
    """

    def __init__(self, url, hello, events):
        super().__init__(daemon=True)
        self.url = url
        self.hello = hello
        self.events = events
        self.loop = asyncio.new_event_loop()
        self.ws = None
        # idle＝角色在自己藏身處、可以接單。只在 loop 執行緒上讀寫。
        self.idle = True

    def run(self):
        try:
            self.loop.run_until_complete(self._main())
        except Exception:
            traceback.print_exc()
            self.events.put({"type": "fatal", "reason": "連線執行緒異常結束"})

    def mark_ready(self):
        """主執行緒：購買流程結束、角色已回藏身處。"""
        self.loop.call_soon_threadsafe(self._mark_ready)

    def _mark_ready(self):
        self.idle = True
        if self.ws is not None:
            self.loop.create_task(self._send_ready(self.ws))

    async def _send_ready(self, ws):
        try:
            await ws.send(json.dumps({"type": "ready"}))
        except websockets.exceptions.ConnectionClosed:
            pass  # 重連後會依 idle 再送一次

    async def _main(self):
        ssl_context = None
        if self.url.startswith("wss"):
            ssl_context = ssl.create_default_context(cafile=certifi.where())

        while True:
            reason = ""
            try:
                print(f"[LINK] Connecting {self.url} ...")
                async with connect(
                    self.url,
                    ssl=ssl_context,
                    ping_interval=PING_INTERVAL,
                    ping_timeout=PING_TIMEOUT,
                ) as ws:
                    await ws.send(json.dumps(self.hello))
                    async for raw in ws:
                        self._on_message(ws, json.loads(raw))
                reason = f"code={ws.close_code} {ws.close_reason}"
                code = ws.close_code
            except websockets.exceptions.ConnectionClosed as e:
                code = e.rcvd.code if e.rcvd else None
                reason = f"code={code} {e.rcvd.reason if e.rcvd else '連線中斷'}"
            except Exception as e:
                code = None
                reason = f"{type(e).__name__}: {e}"
            finally:
                self.ws = None

            if code in FATAL_CLOSE_CODES:
                self.events.put({"type": "fatal", "reason": reason})
                return
            print(f"[LINK] 連線中斷（{reason}），{RECONNECT_DELAY}s 後重連；這段期間雲端不會搶單")
            await asyncio.sleep(RECONNECT_DELAY)

    def _on_message(self, ws, msg):
        kind = msg.get("type")
        if kind == "hello_ok":
            self.ws = ws
            for qid, tag in msg["tags"].items():
                print(f"[LINK] {tag} = {qid[:24]}...")
            # 購買中斷線又重連時 idle 是 False，等主執行緒買完才會送 ready
            if self.idle:
                self.loop.create_task(self._send_ready(ws))
        elif kind == "listening":
            print(f"[CLOUD {msg['tag']}] live search 已連上")
        elif kind == "listener_down":
            tail = "，已放棄" if msg.get("final") else "，重連中"
            print(f"[CLOUD {msg['tag']}] live search 中斷：{msg.get('reason')}{tail}")
        elif kind == "miss":
            print(f"[CLOUD {msg['tag']}] 沒搶到 {msg.get('summary', '')} → {msg.get('reason')}")
        elif kind == "teleport":
            self.idle = False
            self.events.put(msg)


def purchase(x, y):
    """角色正在傳送途中：等商店 UI 出現 → 點格子 → 回藏身處。"""
    from loading_wait import wait_until_stash_visible
    from stash_click import click_slot, go_hideout

    # 影像辨識等商店 UI；逾時(非 loading 階段 >30s)則強制返回藏身處
    if not wait_until_stash_visible():
        print("等待商店 UI 逾時 → 強制 go_hideout")
        go_hideout()
        return False
    click_slot(x, y)
    go_hideout()
    return True


def deposit(price=None):
    """角色已回到自己藏身處：把剛買到的那一件（背包左上角第一格）存進倉庫。
    price＝雲端回報的掛單標價，會寫進購買紀錄。"""
    import depositor
    from stash_click import ahk, SAFE_MOUSE_POS

    depositor.main(mode=depositor.MODE_FIRST, price=price)
    # 游標移回安全位置，避免下一單停在物品上彈出 tooltip 擋住 normal_UI
    ahk.mouse_move(SAFE_MOUSE_POS[0], SAFE_MOUSE_POS[1], speed=0)


def main(purchase_fn=purchase, deposit_fn=None):
    if not POESESSID:
        raise SystemExit("POESESSID 為空（環境變數或專案根目錄的 .poesessid）")
    if not QUERY_IDS:
        raise SystemExit("QUERY_IDS 為空，請於環境變數設定")
    if not SCAVENGER_SECRET:
        raise SystemExit("SCAVENGER_SECRET 為空，請設定成與雲端相同的共用密鑰")
    if not SCAVENGER_URL.startswith("wss://") and not os.getenv("SCAVENGER_ALLOW_INSECURE"):
        raise SystemExit("SCAVENGER_URL 必須是 wss://（連線會夾帶 POESESSID）")

    if purchase_fn is purchase:
        # 先載入影像辨識 / AHK 模組，資源或校準有問題就在連線前報錯，而不是等到第一單
        import loading_wait, stash_click  # noqa: F401
        if deposit_fn is None:
            # 存倉用的區域 / 模板目前只有 poe2 有；載不起來就只買不存
            try:
                import depositor  # noqa: F401
                deposit_fn = deposit
            except Exception as e:
                print(f"[MAIN] 存倉資源載入失敗（{type(e).__name__}: {e}），本次只購買、不存倉")

    events = queue.Queue()
    hello = {
        "type": "hello",
        "secret": SCAVENGER_SECRET,
        "poesessid": POESESSID,
        "realm": REALM,
        "league": LEAGUE,
        "query_ids": QUERY_IDS,
    }
    link = CloudLink(SCAVENGER_URL, hello, events)
    link.start()

    limit = f"上限 {SCAVENGER_MAX_BUYS} 單" if SCAVENGER_MAX_BUYS else "不限單數"
    print(f"[MAIN] REALM={REALM} LEAGUE={LEAGUE} 共 {len(QUERY_IDS)} 個查詢，{limit}（Ctrl+C 結束）")

    bought = 0
    while True:
        try:
            # 帶 timeout 輪詢，主執行緒才收得到 Ctrl+C
            ev = events.get(timeout=1)
        except queue.Empty:
            continue

        if ev["type"] == "fatal":
            print(f"[MAIN] 雲端連線無法繼續：{ev['reason']}")
            return

        print(f"[HIT {ev['tag']}] {ev['summary']} "
              f"(fetch {ev['fetch_ms']} ms, whisper {ev['whisper_ms']} ms) → 接手購買 "
              f"@ {time.strftime('%H:%M:%S')}")
        # 雲端回報的摘要是「名稱 - 價格」，標價取最後一段（例 "3 exalted"）
        price = ev["summary"].rpartition(" - ")[2]
        try:
            ok = purchase_fn(ev["x"], ev["y"])
            if ok and deposit_fn:
                # 買到一單就存一次；存完才回報 ready，這段期間雲端不會搶單
                deposit_fn(price)
        except Exception:
            # 流程中途出錯時角色位置不明，不回報 ready，免得雲端又把角色傳走
            traceback.print_exc()
            print("[MAIN] 購買 / 存倉流程出錯，停止接單。請確認角色狀態後重新執行")
            return

        if ok:
            bought += 1
            print(f"[MAIN] 完成第 {bought} 單")
            if SCAVENGER_MAX_BUYS and bought >= SCAVENGER_MAX_BUYS:
                print("[MAIN] 已達單數上限，結束")
                return
        link.mark_ready()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[MAIN] 已手動結束")
