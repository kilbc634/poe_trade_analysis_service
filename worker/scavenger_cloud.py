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
from datetime import datetime, timezone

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
# 連到 GGG 的 HTTP 連線要一直保持熱的。aiohttp 預設閒置 15 秒就關掉連線，而掛單往往隔好幾分鐘
# 才來一筆，等於每一單的 fetch 都要重新 DNS + TCP + TLS 握手才送得出去。
# 所以把閒置上限拉長，並定時打 Cloudflare 邊緣自己回應的 /cdn-cgi/trace：
# 它不會進到 GGG 的主機，不佔任何限流額度。
KEEPALIVE_TIMEOUT = 120
WARM_INTERVAL = 8
WARM_CONNS = 2            # 同時養兩條：一條剛好在 ping 時，另一條仍然空著可用
WARM_URL = "https://www.pathofexile.com/cdn-cgi/trace"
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


# 搶單途中（收到推播 → whisper 回應）不做任何輸出：print 是同步 I/O，會卡住整個 event loop。
# 這段期間 log 只存進記憶體（時間戳仍是當下的），等 whisper 回來才一次印出。
# 其他工作（別條 live search 重連、保溫）剛好在這時寫 log 也一樣被擋下來。
_held_logs = None  # None＝直接印；list＝暫存中的 (epoch 秒, 那一行)


def log(msg, at=None):
    """at＝這件事實際發生的時間（epoch 秒）；不給就是現在。暫存的 log 印出時會依它排序。"""
    at = time.time() if at is None else at
    line = f"[{datetime.fromtimestamp(at).strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    if _held_logs is None:
        print(line, flush=True)
    else:
        _held_logs.append((at, line))


def hold_logs():
    global _held_logs
    if _held_logs is None:
        _held_logs = []


def release_logs():
    global _held_logs
    lines, _held_logs = _held_logs, None
    if lines:
        lines.sort(key=lambda entry: entry[0])
        print("\n".join(line for _, line in lines), flush=True)


def clock_ms(epoch):
    """epoch 秒 → 本機時間 HH:MM:SS.mmm"""
    return datetime.fromtimestamp(epoch).strftime("%H:%M:%S.%f")[:-3]


def parse_indexed(value):
    """掛單的 listing.indexed（例 2026-12-23T04:15:40Z）→ epoch 秒；格式不對回 None。"""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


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
        self.fetch_base = f"{POE_HTTP_BASE}/api/{self.api_base}/fetch/"
        self.whisper_url = f"{POE_HTTP_BASE}/api/{self.api_base}/whisper"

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
            connector=aiohttp.TCPConnector(
                ssl=ssl_context,
                keepalive_timeout=KEEPALIVE_TIMEOUT,
                ttl_dns_cache=300,
            ),
            timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT),
        ) as self.http:
            await self.send(type="hello_ok", tags=self.tags)
            self.live_listeners = len(self.query_ids)
            tasks = [asyncio.create_task(self.keep_warm())] + [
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

    # === 讓連到 GGG 的 HTTP 連線保持熱的 ===
    async def _warm_once(self):
        t = time.perf_counter()
        async with self.http.get(WARM_URL, headers={"User-Agent": USER_AGENT}) as resp:
            body = await resp.text()
        colo = re.search(r"^colo=(\w+)", body, re.M)
        return round((time.perf_counter() - t) * 1000, 1), colo.group(1) if colo else "?"

    async def keep_warm(self):
        ok = None  # 上一輪的狀態，只在變化時寫 log
        while True:
            # 幾條要同時送出，連線池才會真的留住這麼多條；一條接一條送只會重複用同一條
            results = await asyncio.gather(
                *(self._warm_once() for _ in range(WARM_CONNS)), return_exceptions=True
            )
            good = [r for r in results if not isinstance(r, BaseException)]
            if good and ok is not True:
                ms, colo = good[0]
                log(f"[WARM] Cloudflare 邊緣 colo={colo}，第一次（含握手）{ms} ms，"
                    f"之後維持 {len(good)} 條熱連線")
            elif not good and ok is not False:
                log(f"[WARM] 保溫請求失敗：{type(results[0]).__name__}: {results[0]}")
            ok = bool(good)
            await asyncio.sleep(WARM_INTERVAL)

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
                        received = (time.perf_counter(), time.time())
                        if "result" not in raw:
                            # 交易站前端收到 {"debug":...} 後，會在 whisper 請求裡多帶一份
                            # 滑鼠點擊事件（event 欄位）；本服務不帶，所以至少留下紀錄。
                            if '"debug"' in raw:
                                log(f"[WS {tag}] 收到 debug 旗標：{str(raw)[:120]}")
                            continue
                        # 非待命期間的掛單直接丟掉，不排隊：等輪到時早就被買走了。
                        # 但每一則推播的到達時間都留下毫秒級紀錄（出手的那些由 attempt 補記），
                        # 用來觀察 GGG 推播的節拍：同一條連線的到達時間，
                        # 小數點後的部分是否總是落在相近的位置。
                        if not self.armed:
                            log(f"[PUSH {tag}] 到達 {clock_ms(received[1])} → 略過（未待命）", at=received[1])
                            continue
                        item_token = json.loads(raw).get("result")
                        if not item_token:
                            continue
                        self.armed = False
                        task = asyncio.create_task(self.attempt(query_id, item_token, received))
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
    async def attempt(self, query_id, item_token, received):
        """received＝live search 推播到手的 (perf_counter, epoch 秒)，用來算各段耗時。

        從這裡到 whisper 送出之間只做非做不可的事：fetch、取出 hideout_token、送 whisper。
        摘要、耗時統計、log 一律只把原始數值留在變數裡，等 whisper 回來才整理與輸出。
        """
        tag = self.tags[query_id]
        entry = None
        t_fetch = t_fetched = t_whisper = t_whispered = None
        won = False
        push_logged = False

        def log_push():
            """這則推播的到達時間（毫秒級）。只在熱路徑結束後呼叫。"""
            nonlocal push_logged
            if not push_logged:
                push_logged = True
                log(f"[PUSH {tag}] 到達 {clock_ms(received[1])} → 出手", at=received[1])

        def describe():
            """whisper 回來後才呼叫：回傳 (摘要, 耗時說明)。"""
            ms = lambda a, b: round((b - a) * 1000, 1)
            summary, timing = "", []
            if entry:
                listing, item = entry["listing"], entry["item"]
                price = listing.get("price") or {}
                summary = (
                    f"{item.get('name', '')} {item.get('baseType', '')} - "
                    f"{price.get('amount', '?')} {price.get('currency', '?')}"
                ).strip()
                # 推播比掛單被收錄的時間晚了多久。indexed 只到秒、本機時鐘也可能有偏差，
                # 所以誤差約 ±1 秒；看的是「HIT 與 MISS 之間有沒有明顯差距」。
                indexed = parse_indexed(listing.get("indexed"))
                if indexed is not None:
                    timing.append(f"推播晚 {received[1] - indexed:.1f} s")
            if t_fetched:
                timing.append(f"fetch {ms(t_fetch, t_fetched)} ms")
            if t_whisper:
                # 從收到推播到送出 whisper 的總耗時：真正決定先後的是這個數字，
                # whisper 本身要等多久才回應（GGG 那邊處理傳送）不影響誰先到。
                timing.append(f"推播→送出 {ms(received[0], t_whisper)} ms")
            if t_whispered:
                timing.append(f"whisper {ms(t_whisper, t_whispered)} ms")
            return summary, f" ({', '.join(timing)})" if timing else ""

        hold_logs()
        try:
            # ---------- 熱路徑開始：以下到 whisper 回應為止，不輸出、不做多餘運算 ----------
            t_fetch = time.perf_counter()
            async with self.http.get(
                f"{self.fetch_base}{item_token}?query={query_id}{self.fetch_realm_qs}",
                headers=self.headers,
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"fetch HTTP {resp.status}")
                data = await resp.json()
            t_fetched = time.perf_counter()

            # 一則推播可能涵蓋多筆掛單（訊息裡的 count），已下架的那幾格會是 null。
            # 只有 hideout_token 能發動傳送；只給 whisper_token 的掛單是傳統密語交易，
            # 發了只會密賣家、買不了，所以直接跳過。
            hideout_token = None
            for e in data.get("result") or ():
                if e:
                    entry = entry or e
                    hideout_token = e["listing"].get("hideout_token")
                    if hideout_token:
                        entry = e
                        break
            if not entry:
                raise RuntimeError("fetch 回空（掛單已下架）")
            if not hideout_token:
                raise RuntimeError("這筆掛單沒有 hideout_token（不是即刻購買）")

            t_whisper = time.perf_counter()
            async with self.http.post(
                self.whisper_url, headers=self.headers_whisper, json={"token": hideout_token}
            ) as resp:
                status = resp.status
                body = await resp.text()
            t_whispered = time.perf_counter()
            # ---------- 熱路徑結束 ----------
            log_push()

            # 404「Item no longer available」＝已經被買走或下架
            if status != 200:
                raise RuntimeError(f"whisper HTTP {status} {body[:200]}")
            result = json.loads(body)
            if result.get("success") is not True:
                # 200 + {"success":false,"continue":N}＝「Item is in demand」：已經有別人發動傳送、
                # 但還沒買下。交易站會把按鈕換成「In demand. Teleport anyway?」，再按一次才會
                # 帶著 continue 重送。這裡刻意不重送、直接當作沒搶到——
                # 對方已經在路上，跟著傳過去多半也是撲空，還白白佔掉一輪購買流程。
                if "continue" in result:
                    raise RuntimeError("已有人發動傳送（in demand）")
                raise RuntimeError(f"whisper 未成功 {body[:200]}")

            # 傳送已發動：先通知本地接手（它要趕在 loading 結束前準備好），再寫 log
            won = True
            summary, timing = describe()
            stash = entry["listing"]["stash"]
            await self.send(
                type="teleport",
                tag=tag,
                x=stash["x"],
                y=stash["y"],
                summary=summary,
                fetch_ms=round((t_fetched - t_fetch) * 1000, 1),
                whisper_ms=round((t_whispered - t_whisper) * 1000, 1),
            )
            log(f"[HIT {tag}] {summary}{timing}")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if won:
                # 傳送已發動但通知沒送出去（連線剛好斷了），這時不能重新待命
                log(f"[HIT {tag}] 通知本地失敗：{type(e).__name__}: {e}")
                return
            self.armed = True  # 沒搶到：先重新待命，再整理訊息
            log_push()
            try:
                summary, timing = describe()
            except Exception:
                summary, timing = "", ""
            reason = f"{type(e).__name__}: {e}{timing}"
            log(f"[MISS {tag}] {summary or item_token} → {reason}")
            try:
                await self.send(type="miss", tag=tag, reason=reason, summary=summary)
            except websockets.exceptions.ConnectionClosed:
                pass
        finally:
            release_logs()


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
