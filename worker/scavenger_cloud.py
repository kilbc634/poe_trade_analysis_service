"""Live Search 搶單服務（雲端端）。

本地的 script/scavenger.py 主動連進來（wss + 共用密鑰），第一則訊息帶上 POESESSID 與查詢目標；
這裡依目標監聽 GGG 的 live search，收到掛單就 fetch → 用 hideout_token 發動傳送，
成功後透過同一條連線通知本地接手購買。本地連線一斷，監聽就跟著結束。

本服務不存任何東西：POESESSID 只活在該次連線的記憶體裡，不落地、不進 log。

環境變數：
  SCAVENGER_SECRET   必填。共用密鑰，本地要帶一樣的值
  TLS_CERT / TLS_KEY 必填。憑證鏈與私鑰的路徑（連線會夾帶 POESESSID，所以只提供 wss）
  SCAVENGER_PORT     監聽 port，預設 19998

--- 通訊協定（JSON 文字訊息）---
本地 → 雲端
  {"type":"hello","secret","poesessid","realm","league","query_ids":[...]}   連上後第一則
  {"type":"ready"}       角色在自己藏身處、可以接下一單
雲端 → 本地
  {"type":"hello_ok","tags":{query_id: 短代號}}
  {"type":"listening","tag"}                  該查詢的 live search 已連上
  {"type":"listener_down","tag","reason","final"}   final=true 表示不再重連
  {"type":"teleport","tag","x","y","summary","fetch_ms","whisper_ms"}   已發動傳送，請接手購買
  {"type":"miss","tag","reason","summary"}    這單沒搶到（純資訊，雲端會自己繼續等下一單）
"""
import asyncio
import hashlib
import hmac
import json
import os
import re
import ssl
import time
import urllib.parse
from datetime import datetime

import aiohttp
import certifi
import websockets
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

POE_HTTP_BASE = "https://www.pathofexile.com"
POE_WS_BASE = "wss://www.pathofexile.com"

HELLO_TIMEOUT = 10        # 連上後幾秒內要送出 hello
MAX_QUERY_IDS = 20
LISTENER_STAGGER = 5      # 每條 live search 連線之間的間隔秒數（避免同時連被限流）
LISTENER_RETRY_DELAY = 5
LISTENER_MAX_FAILS = 5    # 連續失敗幾次就放棄該查詢
LISTENER_STABLE_SECS = 60 # 連線撐過這麼久就把連續失敗次數歸零
HTTP_TIMEOUT = 10
# 與本地這條連線的心跳：家用 NAT 默默丟掉連線時這裡收不到關閉事件，
# 只能靠心跳逾時發現，否則會對著沒人接手的本地繼續發動傳送。
PING_INTERVAL = 5
PING_TIMEOUT = 5

# 自訂關閉碼
CLOSE_BAD_HELLO = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_REPLACED = 4409
CLOSE_NO_LISTENERS = 4500

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)

QUERY_ID_RE = re.compile(r"[A-Za-z0-9_-]+")


def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def build_tags(query_ids):
    """短代號：「流水號-id 的 sha1 前 8 碼」，與 websocket_live_search.py 同一套規則。"""
    width = max(2, len(str(len(query_ids))))
    return {
        qid: f"{i:0{width}d}-{hashlib.sha1(qid.encode()).hexdigest()[:8]}"
        for i, qid in enumerate(query_ids, 1)
    }


def parse_hello(raw, secret):
    """驗證第一則訊息。回傳 (設定 dict, None) 或 (None, (關閉碼, 原因))。"""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return None, (CLOSE_BAD_HELLO, "hello 不是合法 JSON")
    if not isinstance(msg, dict) or msg.get("type") != "hello":
        return None, (CLOSE_BAD_HELLO, "第一則訊息必須是 hello")

    given = msg.get("secret")
    if not isinstance(given, str) or not hmac.compare_digest(given.encode(), secret.encode()):
        return None, (CLOSE_UNAUTHORIZED, "密鑰不符")

    poesessid = msg.get("poesessid")
    realm = msg.get("realm")
    league = msg.get("league")
    query_ids = msg.get("query_ids")

    # 這些值會被組進打給 GGG 的網址與 header，所以逐項檢查格式
    if not isinstance(poesessid, str) or not re.fullmatch(r"[A-Za-z0-9]+", poesessid):
        return None, (CLOSE_BAD_HELLO, "poesessid 格式不對")
    if realm not in ("poe1", "poe2"):
        return None, (CLOSE_BAD_HELLO, "realm 必須是 poe1 或 poe2")
    if not isinstance(league, str) or not league.strip():
        return None, (CLOSE_BAD_HELLO, "league 不可為空")
    if (
        not isinstance(query_ids, list)
        or not query_ids
        or len(query_ids) > MAX_QUERY_IDS
        or not all(isinstance(q, str) and QUERY_ID_RE.fullmatch(q) for q in query_ids)
    ):
        return None, (CLOSE_BAD_HELLO, f"query_ids 必須是 1~{MAX_QUERY_IDS} 個查詢 id")

    return {
        "poesessid": poesessid,
        "realm": realm,
        "league": league,
        "query_ids": list(dict.fromkeys(query_ids)),
    }, None


class Session:
    """一條本地連線，以及它名下所有的 live search 監聽。"""

    def __init__(self, ws, cfg):
        self.ws = ws
        self.query_ids = cfg["query_ids"]
        self.tags = build_tags(self.query_ids)

        # POE1: /api/trade/...            live URL 不含 realm 段、fetch 不帶 realm 參數
        # POE2: /api/trade2/... + poe2    live URL 多一段 poe2、fetch 需 &realm=poe2
        league = urllib.parse.quote(cfg["league"])
        if cfg["realm"] == "poe2":
            self.api_base = "trade2"
            self.ws_league_path = f"poe2/{league}"
            self.fetch_realm_qs = "&realm=poe2"
        else:
            self.api_base = "trade"
            self.ws_league_path = league
            self.fetch_realm_qs = ""

        self.headers = {
            "Origin": "https://www.pathofexile.com",
            "User-Agent": USER_AGENT,
            "Cookie": f"POESESSID={cfg['poesessid']}",
        }
        self.headers_whisper = {**self.headers, "X-Requested-With": "XMLHttpRequest"}

        # armed＝可以出手。本地送 ready 才會打開；一出手就關上，
        # 搶到的話要等本地買完再送 ready，沒搶到則自己重新打開。
        # 所以同一時間最多只有一單在處理，多個查詢也不會互相打斷。
        self.armed = False
        self.http = None
        self.live_listeners = 0
        self.attempts = set()

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg, ensure_ascii=False))

    async def run(self):
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=ssl_context),
            timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT),
        ) as self.http:
            await self.send(type="hello_ok", tags=self.tags)
            self.live_listeners = len(self.query_ids)
            tasks = [
                asyncio.create_task(self.listener(qid, i * LISTENER_STAGGER, ssl_context))
                for i, qid in enumerate(self.query_ids)
            ]
            try:
                async for raw in self.ws:
                    try:
                        msg = json.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(msg, dict) and msg.get("type") == "ready":
                        self.armed = True
                        log("[LOCAL] ready → 待命中")
            finally:
                self.armed = False
                for t in tasks + list(self.attempts):
                    t.cancel()
                await asyncio.gather(*tasks, *self.attempts, return_exceptions=True)

    # === 一個查詢一條 live search ===
    async def listener(self, query_id, delay, ssl_context):
        tag = self.tags[query_id]
        url = f"{POE_WS_BASE}/api/{self.api_base}/live/{self.ws_league_path}/{query_id}"
        await asyncio.sleep(delay)

        fails = 0
        while fails < LISTENER_MAX_FAILS:
            connected_at = None
            try:
                async with connect(
                    url,
                    ssl=ssl_context if url.startswith("wss") else None,
                    additional_headers=self.headers,
                    ping_interval=None,  # GGG 這條必須關掉 heartbeat
                ) as poe_ws:
                    connected_at = time.monotonic()
                    log(f"[WS {tag}] Connected")
                    await self.send(type="listening", tag=tag)

                    async for raw in poe_ws:
                        # 非待命期間的掛單直接丟掉，不排隊：等輪到時早就被買走了
                        if not self.armed or "result" not in raw:
                            continue
                        item_token = json.loads(raw).get("result")
                        if not item_token:
                            continue
                        self.armed = False
                        task = asyncio.create_task(self.attempt(query_id, item_token))
                        self.attempts.add(task)
                        task.add_done_callback(self.attempts.discard)
                reason = "連線被關閉"
            except websockets.exceptions.ConnectionClosed as e:
                reason = f"closed code={e.code} reason={e.reason}"
            except Exception as e:
                reason = f"{type(e).__name__}: {e}"

            if connected_at and time.monotonic() - connected_at > LISTENER_STABLE_SECS:
                fails = 0
            fails += 1
            final = fails >= LISTENER_MAX_FAILS
            log(f"[WS {tag}] DOWN {reason} ({fails}/{LISTENER_MAX_FAILS})")
            await self.send(type="listener_down", tag=tag, reason=reason, final=final)
            if not final:
                await asyncio.sleep(LISTENER_RETRY_DELAY)

        # 全部查詢都放棄了就結束這條連線，讓本地知道（多半是 POESESSID 失效）
        self.live_listeners -= 1
        if self.live_listeners == 0:
            await self.ws.close(CLOSE_NO_LISTENERS, "所有 live search 都連不上")

    # === 搶一單：fetch → whisper ===
    async def attempt(self, query_id, item_token):
        tag = self.tags[query_id]
        summary = ""
        won = False
        try:
            fetch_url = (
                f"{POE_HTTP_BASE}/api/{self.api_base}/fetch/{item_token}"
                f"?query={query_id}{self.fetch_realm_qs}"
            )
            t = time.perf_counter()
            async with self.http.get(fetch_url, headers=self.headers) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"fetch HTTP {resp.status}")
                data = await resp.json()
            fetch_ms = round((time.perf_counter() - t) * 1000, 1)

            entry = data["result"][0]
            if not entry:
                raise RuntimeError("fetch 回空（掛單已下架）")
            listing, item = entry["listing"], entry["item"]
            price = listing.get("price") or {}
            summary = (
                f"{item.get('name', '')} {item.get('baseType', '')} - "
                f"{price.get('amount', '?')} {price.get('currency', '?')}"
            ).strip()

            # 只有 hideout_token 能發動傳送。只給 whisper_token 的掛單是傳統密語交易，
            # 發了只會密賣家、買不了，所以直接跳過。
            hideout_token = listing.get("hideout_token")
            if not hideout_token:
                raise RuntimeError("這筆掛單沒有 hideout_token（不是即刻購買）")

            t = time.perf_counter()
            async with self.http.post(
                f"{POE_HTTP_BASE}/api/{self.api_base}/whisper",
                headers=self.headers_whisper,
                json={"token": hideout_token},
            ) as resp:
                body = await resp.text()
                if resp.status != 200:
                    raise RuntimeError(f"whisper HTTP {resp.status} {body[:200]}")
            whisper_ms = round((time.perf_counter() - t) * 1000, 1)

            # 被別人搶先時可能回 404，也可能回 200 + {"success": false}
            if json.loads(body).get("success") is not True:
                raise RuntimeError(f"whisper 未成功 {body[:200]}")

            won = True
            log(f"[HIT {tag}] {summary} (fetch {fetch_ms} ms, whisper {whisper_ms} ms)")
            await self.send(
                type="teleport",
                tag=tag,
                x=listing["stash"]["x"],
                y=listing["stash"]["y"],
                summary=summary,
                fetch_ms=fetch_ms,
                whisper_ms=whisper_ms,
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if won:
                # 傳送已發動但通知沒送出去（連線剛好斷了），這時不能重新待命
                log(f"[HIT {tag}] 通知本地失敗：{type(e).__name__}: {e}")
                return
            reason = f"{type(e).__name__}: {e}"
            log(f"[MISS {tag}] {summary or item_token} → {reason}")
            self.armed = True
            try:
                await self.send(type="miss", tag=tag, reason=reason, summary=summary)
            except websockets.exceptions.ConnectionClosed:
                pass


class Server:
    def __init__(self, secret):
        self.secret = secret
        self.current = None  # 目前那條本地連線的 (ws, task)

    async def handler(self, ws):
        peer = ws.remote_address[0] if ws.remote_address else "?"
        try:
            raw = await asyncio.wait_for(ws.recv(), HELLO_TIMEOUT)
        except (asyncio.TimeoutError, websockets.exceptions.ConnectionClosed):
            await ws.close(CLOSE_BAD_HELLO, "沒有收到 hello")
            return

        cfg, err = parse_hello(raw, self.secret)
        if err:
            log(f"[LOCAL {peer}] 拒絕連線：{err[1]}")
            await ws.close(*err)
            return

        # 同時只服務一條本地連線：新的進來就踢掉舊的，避免兩組監聽搶同一單
        if self.current:
            old_ws, old_task = self.current
            log("[LOCAL] 新連線進來，結束舊連線")
            await old_ws.close(CLOSE_REPLACED, "被新的連線取代")
            await asyncio.gather(old_task, return_exceptions=True)

        session = Session(ws, cfg)
        task = asyncio.current_task()
        self.current = (ws, task)
        log(f"[LOCAL {peer}] 已連線 realm={cfg['realm']} league={cfg['league']} "
            f"共 {len(session.query_ids)} 個查詢")
        try:
            await session.run()
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            if self.current and self.current[1] is task:
                self.current = None
            log(f"[LOCAL {peer}] 連線結束，監聽已停止")


async def serve_forever(host, port, secret, ssl_context):
    server = Server(secret)
    async with serve(
        server.handler,
        host,
        port,
        ssl=ssl_context,
        ping_interval=PING_INTERVAL,
        ping_timeout=PING_TIMEOUT,
        max_size=64 * 1024,
    ):
        log(f"[MAIN] 等待本地連線 port={port} tls={'on' if ssl_context else 'OFF'}")
        await asyncio.Future()


def main():
    secret = os.getenv("SCAVENGER_SECRET", "")
    cert, key = os.getenv("TLS_CERT", ""), os.getenv("TLS_KEY", "")
    if not secret:
        raise SystemExit("請設定環境變數 SCAVENGER_SECRET（共用密鑰）")
    if not cert or not key:
        raise SystemExit("請設定 TLS_CERT / TLS_KEY（憑證鏈與私鑰路徑）；連線會夾帶 POESESSID，不提供明文模式")

    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.load_cert_chain(cert, key)
    port = int(os.getenv("SCAVENGER_PORT", "19998"))
    asyncio.run(serve_forever("0.0.0.0", port, secret, ssl_context))


if __name__ == "__main__":
    main()
