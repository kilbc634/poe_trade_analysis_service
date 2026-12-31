#!/usr/bin/env python3
"""Step 1：從交易站讀出「來源倉庫頁」目前有哪些物品、各在哪一格。

用使用者自己的帳號搜尋（status=any），只留 listing.stash.name 等於來源倉庫頁名稱的掛單，
輸出每件的格子座標（listing.stash 的 x、y）、名稱、基底、物品等級、詞綴文字。不進遊戲、不動滑鼠。

    python stash_listings.py --tab "~price 999 divine"
    python stash_listings.py --tab "~price 999 divine" --work D:/tmp/listing   # 中間檔放別處

一次搜尋只回 50 筆，所以這樣把整頁撈齊：
  1. 倉庫頁名稱是「~price N 通貨」或「~b/o N 通貨」時，用同樣的價格當篩選條件，只會搜到這一頁的東西。
  2. 依上架時間正排、倒排各搜一次，兩邊各 50 筆不重疊，合起來可涵蓋 100 筆。
  3. 還不夠就依物品等級對半切，每一半各自重複第 2 步。
最後會核對撈到的筆數等於交易站回報的總數；對不上就以非零狀態結束，不輸出不完整的結果。

輸出：<工作目錄>/listings.json。
"""
import argparse
import collections
import os
import re
import sys
import time

import tradelib as T

# 倉庫頁名稱裡的通貨字樣 → 交易站價格篩選的通貨代號（這幾個兩邊寫法相同；不在這裡的就不加價格篩選）
PRICE_OPTIONS = {"exalted", "divine", "chaos", "regal", "vaal", "alch", "annul", "aug", "transmute", "mirror"}


def base_query(account, tab):
    tf = {"account": {"input": account}}
    m = re.fullmatch(r"~(?:price|b/o)\s+(\d+(?:\.\d+)?)\s+([a-z-]+)", tab.strip())
    if m and m.group(2) in PRICE_OPTIONS:
        n = float(m.group(1))
        tf["price"] = {"option": m.group(2), "min": n, "max": n}
    else:
        print(f"[WARN] 倉庫頁名稱「{tab}」不是「~price N 通貨」的形式：改成搜整個帳號再用頁名過濾，筆數多時可能撈不齊")
    return {"status": {"option": "any"}, "filters": {"trade_filters": {"filters": tf}}}


def collect(query, lo, hi, found, problems):
    """把符合 query（可再限制物品等級 lo..hi）的掛單 id 全部收進 found；回傳交易站回報的總數。"""
    q = {**query, "filters": dict(query["filters"])}
    label = "全部" if lo is None else f"物品等級 {lo}-{hi}"
    if lo is not None:
        q["filters"]["type_filters"] = {"filters": {"ilvl": {"min": lo, "max": hi}}}
    r = T.search(q, {"indexed": "asc"})
    if "error" in r:
        sys.exit("搜尋被拒絕：" + r["error"])
    total, got = r["total"], {h: r["id"] for h in r["result"]}
    if total > len(got):
        r2 = T.search(q, {"indexed": "desc"})
        got.update({h: r2["id"] for h in r2["result"]})
    if total <= len(got):
        found.update(got)
        print(f"    {label}：{total} 筆，撈齊")
        return total
    if lo is None:
        lo, hi = 1, 100
    if lo >= hi:
        found.update(got)
        problems.append(f"{label} 有 {total} 筆，只撈得到 {len(got)} 筆（同一個物品等級超過 100 件，無法再切）")
        return total
    mid = (lo + hi) // 2
    print(f"    {label}：{total} 筆，超過兩次搜尋能涵蓋的 {len(got)} 筆 → 依物品等級對半切")
    sub = collect(query, lo, mid, found, problems) + collect(query, mid + 1, hi, found, problems)
    if sub != total:
        problems.append(f"{label} 共 {total} 筆，切開後只有 {sub} 筆（有些物品沒有物品等級，切不到）")
    return total


def main():
    ap = argparse.ArgumentParser(description="從交易站讀出來源倉庫頁的物品與格子座標")
    ap.add_argument("--tab", required=True, help="來源倉庫頁的名稱，要和 listing.stash.name 完全相同，例：\"~price 999 divine\"")
    ap.add_argument("--work", default=None, help="中間檔的目錄（預設：系統暫存目錄的 poe-merchant-listing/）")
    args = ap.parse_args()
    work = T.work_dir(args.work)

    print(f"[CFG] REALM={T.REALM} LEAGUE={T.LEAGUE} 來源倉庫頁={args.tab!r}")
    account = T.my_account()
    found, problems = {}, []
    total = collect(base_query(account, args.tab), None, None, found, problems)

    by_qid = collections.defaultdict(list)
    for h, qid in found.items():
        by_qid[qid].append(h)
    items, other_tab, gone = [], collections.Counter(), 0
    for qid, hashes in by_qid.items():
        for x in T.fetch(hashes, qid):
            if not x or not x.get("listing"):
                continue
            it, l = x["item"], x["listing"]
            if x.get("gone"):
                gone += 1
                continue
            if l["stash"]["name"] != args.tab:
                other_tab[l["stash"]["name"]] += 1
                continue
            items.append({"col": l["stash"]["x"], "row": l["stash"]["y"], "w": it.get("w", 1), "h": it.get("h", 1),
                          "name": it.get("name") or "", "typeLine": it.get("typeLine") or "",
                          "rarity": it.get("rarity"), "ilvl": it.get("ilvl"),
                          "implicit": [T.mod_text(m) for m in it.get("implicitMods") or []],
                          "explicit": [T.mod_text(m) for m in it.get("explicitMods") or []],
                          "corrupted": bool(it.get("corrupted")), "indexed": l.get("indexed"), "id": x["id"]})

    cells = collections.Counter((i["col"], i["row"]) for i in items)
    dup = [c for c, n in cells.items() if n > 1]
    if dup:
        problems.append(f"有 {len(dup)} 格對到不只一筆掛單：{dup[:5]}")
    if len(found) != total:
        problems.append(f"交易站回報 {total} 筆，實際撈到 {len(found)} 筆")
    big = [i for i in items if i["w"] * i["h"] > 1]

    print(f"[OK] 來源倉庫頁 {len(items)} 件（搜尋 {T.counts['search']} 次、fetch {T.counts['fetch']} 批）")
    if gone or other_tab:
        print(f"     另外略過：已售出 {gone} 筆、其他倉庫頁 {dict(other_tab)}")
    if big:
        print(f"[WARN] 有 {len(big)} 件不是 1×1：script/lister.py 只支援 1×1 的物品，這幾件不能進清單")
    groups = collections.Counter((i["name"] or i["typeLine"], i["rarity"]) for i in items)
    for (name, rarity), n in sorted(groups.items(), key=lambda kv: -kv[1]):
        print(f"     {n:4d} × {name}（{rarity}）")
    newest = max((i["indexed"] or "" for i in items), default="")
    print(f"     最晚上架時間（UTC）：{newest}")

    if problems:
        print("[ERR] 沒有撈齊，不輸出：")
        for p in problems:
            print("      ・" + p)
        raise SystemExit(1)
    out = os.path.join(work, "listings.json")
    T.save_json(out, {"tab": args.tab, "realm": T.REALM, "league": T.LEAGUE,
                      "queried_at": time.strftime("%Y-%m-%d %H:%M:%S"), "items": items})
    print(f"[OUT] {out}")


if __name__ == "__main__":
    main()
