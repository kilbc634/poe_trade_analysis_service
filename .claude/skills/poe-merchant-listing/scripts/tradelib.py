"""poe-merchant-listing 三支腳本共用的交易站傳輸層。

- POESESSID、REALM、LEAGUE 讀專案根目錄的 setting.py；User-Agent 讀 .poe_cookies.json（不寫死）。
- 配速照 poe-trade-query/common/rate-limits.md 的「必守規則」：每個回應都重讀所有規則的上限與計數，
  任何一條用到九成就等；search 最少間隔 2 秒、fetch 0.6 秒；第一個回應確認有 Account 規則（已登入）；
  收到 429 立刻結束，不重試。每個回應的限流標頭都寫進工作目錄的 ratelimit.log。
- 帳號名稱只在記憶體裡用，不寫進任何輸出檔。
"""
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SKILL_DIR)))   # 專案根目錄
sys.path.insert(0, ROOT)
try:
    import setting  # noqa: E402
except ImportError:
    sys.exit(f"找不到 setting.py（預期在 {ROOT}）")

if not getattr(setting, "POESESSID", ""):
    sys.exit("沒有 POESESSID（.poesessid 不存在或是空的）：不以匿名身分執行")
try:
    with open(os.path.join(ROOT, ".poe_cookies.json"), encoding="utf-8") as _f:
        UA = json.load(_f)["user_agent"]
except (OSError, KeyError, ValueError):
    sys.exit("讀不到 .poe_cookies.json 的 user_agent：照 poe-trade-query/common/tricks.md 的「UA 紀律」處理，不要自己填一個")

REALM, LEAGUE = setting.REALM, setting.LEAGUE
if REALM == "poe2":
    API, LEAGUE_PATH, FETCH_QS = "https://www.pathofexile.com/api/trade2", "poe2/" + urllib.parse.quote(LEAGUE), "&realm=poe2"
else:
    API, LEAGUE_PATH, FETCH_QS = "https://www.pathofexile.com/api/trade", urllib.parse.quote(LEAGUE), ""
HEADERS = {"User-Agent": UA, "Content-Type": "application/json", "Cookie": "POESESSID=" + setting.POESESSID}
MIN_GAP = {"search": 2.0, "fetch": 0.6}
WINDOW = 50      # 一次搜尋回傳的 hash 數（2026-12-30 實測是 50；以實際回傳的長度為準，這個數字只用來估算）

_last, _login_checked = {}, set()
counts = {"search": 0, "fetch": 0}


def work_dir(path=None):
    """中間檔放的地方：預設是系統暫存目錄底下的 poe-merchant-listing/。"""
    d = path or os.path.join(tempfile.gettempdir(), "poe-merchant-listing")
    os.makedirs(d, exist_ok=True)
    return d


_log_path = os.path.join(work_dir(), "ratelimit.log")


def _after(headers, kind):
    rules = [r.strip() for r in (headers.get("X-Rate-Limit-Rules") or "").split(",") if r.strip()]
    line = "%s %s %s " % (time.strftime("%Y-%m-%d %H:%M:%S"), kind, headers.get("X-Rate-Limit-Policy")) + " ".join(
        "%s=%s|%s" % (r, headers.get("X-Rate-Limit-" + r), headers.get("X-Rate-Limit-" + r + "-State")) for r in rules)
    with open(_log_path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    if kind not in _login_checked:
        _login_checked.add(kind)
        if "Account" not in rules:
            sys.exit("回應的限流規則裡沒有 Account：POESESSID 沒有生效（多半是過期）。"
                     "照 poe-trade-query/common/tricks.md 的「POESESSID 過期時的處置順序」先問使用者")
    wait, why = 0.0, ""
    for rule in rules:
        lim, st = headers.get("X-Rate-Limit-" + rule), headers.get("X-Rate-Limit-" + rule + "-State")
        if not lim or not st:
            continue
        for a, b in zip(lim.split(","), st.split(",")):
            cap, period, _ = map(int, a.split(":"))
            cur, _, locked = map(int, b.split(":"))
            if locked > wait:
                wait, why = locked, f"{rule} {cap}:{period} 已被鎖"
            pause = period * 0.1 if period > 3600 else period / 2
            if cur >= cap - max(1, math.ceil(cap * 0.1)) and pause > wait:
                wait, why = pause, f"{rule} {cur}/{cap}（{period} 秒窗口）"
    if wait:
        if wait >= 20:
            print(f"    [{kind}] 接近上限：{why} → 等 {wait:.0f} 秒", flush=True)
        time.sleep(wait)


def _call(path, body, kind):
    gap = MIN_GAP[kind] - (time.time() - _last.get(kind, 0))
    if gap > 0:
        time.sleep(gap)
    _last[kind] = time.time()
    counts[kind] += 1
    data = json.dumps(body).encode() if body is not None else None
    try:
        resp = urllib.request.urlopen(urllib.request.Request(API + path, data, HEADERS), timeout=30)
    except urllib.error.HTTPError as e:
        if e.code == 400:
            return {"error": e.read().decode("utf-8", "replace")[:400]}
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write("%s %s HTTP %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), kind, e.code, dict(e.headers)))
        sys.exit(f"[{kind}] HTTP {e.code}，Retry-After={e.headers.get('Retry-After')}：已停止所有請求。"
                 "等滿時間、查清楚是哪條規則之前不要重跑（rate-limits.md 必守規則第 6 條）")
    out = json.load(resp)
    _after(resp.headers, kind)
    return out


def search(query, sort):
    """回傳搜尋回應（id、result、total、inexact）；查詢被拒絕時回傳 {"error": ...}。"""
    return _call("/search/" + LEAGUE_PATH, {"query": query, "sort": sort}, "search")


def fetch(hashes, qid):
    out = []
    for i in range(0, len(hashes), 10):
        out += _call("/fetch/%s?query=%s%s" % (",".join(hashes[i:i + 10]), qid, FETCH_QS), None, "fetch")["result"]
    return out


def my_account():
    """使用者的帳號名稱（含 #數字）。從已登入的 my-account 頁面讀，只回傳、不存檔。"""
    req = urllib.request.Request("https://www.pathofexile.com/my-account",
                                 headers={"User-Agent": UA, "Cookie": HEADERS["Cookie"]})
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    found = set(re.findall(r"/account/view-profile/([^\"'/?<>\s]+)-(\d{4})", html))
    if len(found) != 1:
        sys.exit(f"my-account 頁面裡找到 {len(found)} 個帳號名稱候選（預期 1 個）：POESESSID 可能已失效，或頁面改版了")
    name, disc = found.pop()
    return urllib.parse.unquote(name) + "#" + disc


def mod_text(mod):
    """fetch 回來的詞綴可能是字串或物件；去掉 [標記|顯示文字] 的標記，只留顯示文字。"""
    text = (mod.get("description") or "") if isinstance(mod, dict) else str(mod)
    return re.sub(r"\[([^\[\]|]*\|)?([^\[\]]*)\]", r"\2", text)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_kinds(path):
    """讀物品種類檔，回傳 kinds 清單；每個 kind 至少要有 key、name 或 type、match。"""
    kinds = load_json(path)["kinds"]
    for k in kinds:
        if not k.get("key") or not (k.get("name") or k.get("type")) or not k.get("match"):
            sys.exit(f"物品種類檔 {path} 有一筆缺 key／name(type)／match：{k}")
    return kinds


def classify(item, kinds):
    """把一件物品對到物品種類；對不到回傳 None。同名的種類靠 mod（詞綴文字的一段）區分。"""
    mods = item.get("explicit") or []
    for k in kinds:
        if k.get("name") and item.get("name") != k["name"]:
            continue
        if k.get("type") and item.get("typeLine") != k["type"]:
            continue
        if k.get("mod") and not any(k["mod"] in m for m in mods):
            continue
        return k
    return None
