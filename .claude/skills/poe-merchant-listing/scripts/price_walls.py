#!/usr/bin/env python3
"""Step 2：對來源倉庫頁裡有的每一種物品，查交易站目前最便宜的那一段掛單（價格牆）。

    python price_walls.py --kinds ../kinds/poe2_unique_tablets.json
    python price_walls.py --kinds ../kinds/poe2_unique_tablets.json --depth 50

讀 Step 1 的 listings.json，把每件物品對到物品種類檔裡的一種，只查手上有的種類。
每一種搜一次（Instant Buyout、價格由低到高），抓前 --depth 筆的標價，照交易站的排序印出來。

印出來的是「標價」，不是成交價；順序是交易站自己換算後的排序，不同通貨會交錯。
這支腳本只負責把牆印出來，要標多少由看牆的人決定（規則寫在 SKILL.md 的「定價」）。

輸出：<工作目錄>/walls.json，並印出一份 prices.json 的空白範本。
"""
import argparse
import collections
import json
import os
import time

import tradelib as T

USES = "pseudo.pseudo_number_of_uses_remaining"   # 碑牌的剩餘使用次數（POE2）
RESULT_CAP = 100000


def wall_query(kind):
    q = {"status": {"option": "securable"}}
    if kind.get("name"):
        q["name"] = kind["name"]
    if kind.get("type"):
        q["type"] = kind["type"]
    if kind.get("rarity"):
        q["filters"] = {"type_filters": {"filters": {"rarity": {"option": kind["rarity"]}}}}
    stats = []
    if kind.get("uses"):
        stats.append({"id": USES, "value": {"min": kind["uses"]}})
    if kind.get("stat"):
        stats.append({"id": kind["stat"]})
    if stats:
        q["stats"] = [{"type": "and", "filters": stats}]
    return q


def runs(listings):
    """把連續相同的標價合併：[(數量, 通貨, 筆數, 其中自己的筆數)]，順序維持交易站的排序。"""
    out = []
    for amount, cur, own in listings:
        if out and out[-1][0] == amount and out[-1][1] == cur:
            out[-1][2] += 1
            out[-1][3] += own
        else:
            out.append([amount, cur, 1, int(own)])
    return out


def main():
    ap = argparse.ArgumentParser(description="查來源倉庫頁裡各種物品的價格牆")
    ap.add_argument("--kinds", required=True, help="物品種類檔（kinds/*.json）")
    ap.add_argument("--depth", type=int, default=30, help="每一種抓前幾筆標價（預設 30，最多 50）")
    ap.add_argument("--work", default=None, help="中間檔的目錄（預設同 stash_listings.py）")
    args = ap.parse_args()
    work = T.work_dir(args.work)
    kinds = T.load_kinds(args.kinds)
    data = T.load_json(os.path.join(work, "listings.json"))

    held, unknown = collections.Counter(), collections.Counter()
    for it in data["items"]:
        k = T.classify(it, kinds)
        if k:
            held[k["key"]] += 1
        else:
            unknown[it["name"] or it["typeLine"]] += 1
    print(f"[CFG] 倉庫頁資料：{data['queried_at']}，{len(data['items'])} 件，{len(held)} 種要查價")
    if unknown:
        print(f"[WARN] 物品種類檔裡沒有的物品（不會查價，也進不了清單）：{dict(unknown)}")

    account = T.my_account()
    walls = {}
    for k in kinds:
        if k["key"] not in held:
            continue
        r = T.search(wall_query(k), {"price": "asc"})
        if "error" in r:
            print(f"[ERR] {k['key']}：{r['error']}")
            continue
        rows = T.fetch(r["result"][:min(args.depth, 50)], r["id"]) if r["result"] else []
        listings = []
        for x in rows:
            if not x or not x.get("listing") or x.get("gone"):
                continue
            p = x["listing"].get("price") or {}
            listings.append((p.get("amount"), p.get("currency"), x["listing"]["account"]["name"] == account))
        untrusted = bool(r.get("inexact")) or r["total"] >= RESULT_CAP
        walls[k["key"]] = {"held": held[k["key"]], "total": r["total"], "untrusted_sort": untrusted,
                           "at": time.strftime("%H:%M:%S"), "wall": [list(x) for x in runs(listings)]}
        text = "  ".join(f"{a:g} {c}×{n}" + (f"（自己 {own}）" if own else "") for a, c, n, own in runs(listings))
        flag = "  ※ 筆數撞到上限，排序不可信" if untrusted else ""
        print(f"  {k['key']}（手上 {held[k['key']]} 件，全站 {r['total']} 筆）{flag}\n      {text}")

    T.save_json(os.path.join(work, "walls.json"), {"queried_at": time.strftime("%Y-%m-%d %H:%M:%S"), "walls": walls})
    print(f"[OK] 搜尋 {T.counts['search']} 次、fetch {T.counts['fetch']} 批；輸出 {os.path.join(work, 'walls.json')}")
    print("[NEXT] 決定標價後寫成 prices.json（數量 + E／D／C），範本：")
    print(json.dumps({key: "? E" for key in walls}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
