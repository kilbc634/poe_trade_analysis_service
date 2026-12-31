#!/usr/bin/env python3
"""Step 3：把倉庫頁的物品（listings.json）配上標價（prices.json），寫成 script/lister.py 吃的清單檔。

    python make_list.py --kinds ../kinds/poe2_unique_tablets.json --prices <工作目錄>/prices.json --name tablets_20261231

prices.json 是「物品種類的 key → 標價」，標價寫成 "85 E" 這種字串（E = 崇高石、D = 神聖石、C = 混沌石），
值是 null 或 "skip" 的種類不上架。倉庫頁裡有、prices.json 卻沒寫到的種類會報錯，不會默默略過。

輸出：script/lister_lists/<name>.csv（已在 .gitignore）。清單由便宜到貴排，測試階段先上便宜的。
最後印出每一批的件數、全部賣掉的總額，以及要交給使用者的執行指令。
"""
import argparse
import collections
import io
import os
import re
import sys
import time

import tradelib as T

BATCH_MAX = 40                       # 與 script/lister.py 的 BATCH_MAX 相同：一批最多 40 件
CURRENCIES = {"E": "崇高石", "D": "神聖石", "C": "混沌石"}
MAX_AGE_MIN = 30                     # 倉庫頁資料超過這麼久就拒絕產生清單（座標可能已經被動過）


def parse_price(text, key):
    m = re.fullmatch(r"\s*(\d+)\s*([EDCedc])\s*", str(text))
    if not m or int(m.group(1)) <= 0:
        sys.exit(f"prices.json 裡「{key}」的標價看不懂：{text!r}（要寫成 \"85 E\" 這種形式，數量是正整數）")
    return int(m.group(1)), m.group(2).upper()


def main():
    ap = argparse.ArgumentParser(description="產生 script/lister.py 的上架清單")
    ap.add_argument("--kinds", required=True, help="物品種類檔（kinds/*.json）")
    ap.add_argument("--prices", required=True, help="標價檔（物品種類 key → \"數量 通貨\"）")
    ap.add_argument("--name", required=True, help="清單檔名（不含 .csv），例：tablets_20261231")
    ap.add_argument("--work", default=None, help="中間檔的目錄（預設同 stash_listings.py）")
    ap.add_argument("--allow-stale", action="store_true", help=f"倉庫頁資料超過 {MAX_AGE_MIN} 分鐘也照樣產生")
    args = ap.parse_args()
    work = T.work_dir(args.work)
    kinds = T.load_kinds(args.kinds)
    data = T.load_json(os.path.join(work, "listings.json"))
    prices = T.load_json(args.prices)

    age = (time.time() - time.mktime(time.strptime(data["queried_at"], "%Y-%m-%d %H:%M:%S"))) / 60
    if age > MAX_AGE_MIN and not args.allow_stale:
        sys.exit(f"倉庫頁資料是 {age:.0f} 分鐘前查的（{data['queried_at']}）：重跑 stash_listings.py 再產生清單。"
                 "座標一律用產生清單當下查到的")

    rows, skipped, unknown, missing, big = [], collections.Counter(), collections.Counter(), set(), 0
    for it in data["items"]:
        k = T.classify(it, kinds)
        if not k:
            unknown[it["name"] or it["typeLine"]] += 1
            continue
        if it["w"] * it["h"] > 1:
            big += 1
            continue
        if k["key"] not in prices:
            missing.add(k["key"])
            continue
        if prices[k["key"]] in (None, "skip", ""):
            skipped[k["key"]] += 1
            continue
        amount, cur = parse_price(prices[k["key"]], k["key"])
        rows.append((amount, cur, k["key"], it["row"], it["col"], k["match"]))
    if missing:
        sys.exit("倉庫頁裡有、prices.json 沒寫到的種類：" + "、".join(sorted(missing)) +
                 "。每一種都要寫標價，不上架的寫 \"skip\"")
    if not rows:
        sys.exit("沒有任何可以上架的物品")
    rows.sort()

    out = os.path.join(T.ROOT, "script", "lister_lists", args.name + ".csv")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    groups = collections.Counter((a, c, key) for a, c, key, *_ in rows)
    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# 上架清單：倉庫頁「{data['tab']}」（{data['league']}）\n")
        f.write(f"# 座標與物品來自交易站，查詢時間 {data['queried_at']}；清單產生時間 {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("# col,row,price,currency(E=崇高石 D=神聖石 C=混沌石),match\n")
        last = None
        for amount, cur, key, row, col, match in rows:
            if (amount, cur, key) != last:
                f.write(f"# --- {key} × {groups[(amount, cur, key)]}，標價 {amount} {cur}\n")
                last = (amount, cur, key)
            f.write(f"{col},{row},{amount},{cur},{match}\n")

    print(f"[OK] {len(rows)} 件 → {out}")
    print(f"     倉庫頁資料 {data['queried_at']}（{age:.0f} 分鐘前）")
    if skipped:
        print(f"     標成不上架：{dict(skipped)}")
    if unknown:
        print(f"[WARN] 物品種類檔裡沒有、沒進清單：{dict(unknown)}")
    if big:
        print(f"[WARN] {big} 件不是 1×1，沒進清單（lister.py 不支援）")

    per_price = collections.OrderedDict()
    for amount, cur, *_ in rows:
        per_price[(amount, cur)] = per_price.get((amount, cur), 0) + 1
    total, n_batches = collections.Counter(), 0
    print("     批次（同價位同通貨一批，一批最多 %d 件）：" % BATCH_MAX)
    for (amount, cur), n in per_price.items():
        b = -(-n // BATCH_MAX)
        n_batches += b
        total[cur] += amount * n
        print(f"       {amount:>6} {CURRENCIES[cur]} × {n:3d} 件" + (f"（分 {b} 批）" if b > 1 else ""))
    print(f"     共 {n_batches} 批；全部賣掉：" + "、".join(f"{v} {CURRENCIES[c]}" for c, v in total.items()))
    rel = os.path.relpath(out, T.ROOT).replace("\\", "/")
    print("[RUN] 交給使用者的指令（在專案根目錄執行）：")
    print(f"      python script/lister.py {rel}")


if __name__ == "__main__":
    main()
