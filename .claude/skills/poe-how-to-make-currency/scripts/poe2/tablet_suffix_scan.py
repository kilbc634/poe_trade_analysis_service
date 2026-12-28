#!/usr/bin/env python3
"""POE2 ONLY - price floor of every Precursor Tablet suffix, one suffix at a time.

For each of the 117 tablet suffixes in tablet_suffixes.json (7 bases; Overseer
Tablet is deliberately not in the data file), search the
trade site for tablets of that base that carry the suffix (any value, any other
mods, 10 uses left, Instant Buyout) and record the 5 cheapest listings. Also
records each base's white (Normal rarity, no mods, uncorrupted, 10 uses) price. Combinations
of suffixes are NOT scanned.

Output: a JSON cache (resumable) and a Markdown table ranking suffixes by
floor / white. Prices are asking prices, not sales.

Run from the project root (it reads .poesessid and setting.py there):

    python .claude/skills/poe-how-to-make-currency/scripts/poe2/tablet_suffix_scan.py
    python ... --bases Ritual,Irradiated          # only some bases
    python ... --out scratch/tablet_scan.json     # where the cache goes (default: system temp dir)
    python ... --fresh                            # ignore the cache and query everything again

Pacing follows poe-trade-query/common/tricks.md (authed pool):
  * minimum spacing: search 2 s, fetch 1.5 s;
  * after every response, read X-Rate-Limit-<rule> / -State for every rule; if a
    window is at >= 90% of its cap, wait half its period (10% for windows longer
    than 1 h); if the server reports an active lockout, wait it out;
  * on 429, sleep Retry-After and retry. Never hammer during a penalty.
A full run is ~124 searches + ~124 fetches; with the current limits
(search 5/10s, 15/60s, 30/300s seen 2026-12-22) expect 10-20 minutes.
"""
import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "tablet_suffixes.json")
CX = os.path.normpath(os.path.join(HERE, "..", "..", "..", "poe-currency-price", "cx.py"))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36")
API = "https://www.pathofexile.com/api/trade2"
PAGE = "https://www.pathofexile.com/trade2/search/poe2/{league}/{qid}"
USES = "pseudo.pseudo_number_of_uses_remaining"
# trade listing currency code -> Currency Exchange item name (for cx.py)
CUR = {"divine": "Divine Orb", "chaos": "Chaos Orb", "regal": "Regal Orb", "alch": "Orb of Alchemy",
       "vaal": "Vaal Orb", "aug": "Orb of Augmentation", "transmute": "Orb of Transmutation",
       "chance": "Orb of Chance", "annul": "Orb of Annulment", "mirror": "Mirror of Kalandra"}
MIN_GAP = {"search": 2.0, "fetch": 1.5}


def load_setting():
    sys.path.insert(0, os.getcwd())
    try:
        import setting  # noqa: E402
    except ImportError:
        sys.exit("run this from the project root (setting.py not found)")
    if getattr(setting, "REALM", "") != "poe2":
        sys.exit(f"setting.REALM is {setting.REALM!r}; this script is POE2 only")
    if not getattr(setting, "POESESSID", ""):
        sys.exit("no POESESSID (.poesessid missing or empty) - refusing to run anonymously")
    return setting.LEAGUE, setting.POESESSID


class Trade:
    def __init__(self, league, sessid):
        self.league = urllib.parse.quote(league)
        self.h = {"User-Agent": UA, "Content-Type": "application/json", "Cookie": "POESESSID=" + sessid}
        self.last = {}

    def _throttle(self, headers, tag):
        wait, why = 0.0, ""
        for rule in [r.strip() for r in (headers.get("X-Rate-Limit-Rules") or "").split(",") if r.strip()]:
            lim, st = headers.get(f"X-Rate-Limit-{rule}"), headers.get(f"X-Rate-Limit-{rule}-State")
            if not lim or not st:
                continue
            for a, b in zip(lim.split(","), st.split(",")):
                cap, period, _ = map(int, a.split(":"))
                cur, _, locked = map(int, b.split(":"))
                if locked > wait:
                    wait, why = locked, f"{rule} {cap}:{period} locked"
                pause = period * 0.1 if period > 3600 else period / 2
                if cur >= cap - max(1, math.ceil(cap * 0.1)) and pause > wait:
                    wait, why = pause, f"{rule} {cur}/{cap} in {period}s"
        if wait:
            print(f"    [{tag}] near limit ({why}) -> wait {wait:.0f}s", flush=True)
            time.sleep(wait)

    def call(self, path, body=None, tag="search"):
        for _ in range(6):
            gap = MIN_GAP[tag] - (time.time() - self.last.get(tag, 0))
            if gap > 0:
                time.sleep(gap)
            self.last[tag] = time.time()
            data = json.dumps(body).encode() if body is not None else None
            try:
                resp = urllib.request.urlopen(urllib.request.Request(API + path, data, self.h), timeout=30)
                out = json.load(resp)
                self._throttle(resp.headers, tag)
                return out
            except urllib.error.HTTPError as e:
                if e.code == 400:
                    return {"error": e.read().decode()[:300]}
                w = int(e.headers.get("Retry-After") or 60)
                print(f"    [{tag}] HTTP {e.code}, Retry-After {w}s", flush=True)
                time.sleep(w + 2)
            except Exception as e:  # timeouts, resets
                print(f"    [{tag}] {type(e).__name__}, retry in 15s", flush=True)
                time.sleep(15)
        sys.exit("giving up after repeated failures")

    def cheapest(self, base_type, stat_ids, rarity, uncorrupted=False):
        filters = [{"id": i} for i in stat_ids] + [{"id": USES, "value": {"min": 10}}]
        f = {"type_filters": {"filters": {"rarity": {"option": rarity}}}}
        if uncorrupted:  # a corrupted tablet can no longer be crafted, so it is not a white base
            f["misc_filters"] = {"filters": {"corrupted": {"option": "false"}}}
        q = {"query": {"status": {"option": "securable"}, "type": base_type, "filters": f,
                       "stats": [{"type": "and", "filters": filters}]},
             "sort": {"price": "asc"}}
        r = self.call(f"/search/poe2/{self.league}", q, "search")
        if "error" in r:
            return {"error": r["error"]}
        items = []
        if r["result"]:
            ids = ",".join(r["result"][:10])
            items = self.call(f"/fetch/{ids}?query={r['id']}&realm=poe2", tag="fetch")["result"]
        return {"total": r["total"], "qid": r["id"],
                "listings": [[x["listing"]["price"]["amount"], x["listing"]["price"]["currency"]] for x in items]}


def rates(league):
    """Exalted-equivalent value of each trade currency code, from the official Currency Exchange."""
    names = sorted(set(CUR.values()))
    out = subprocess.run([sys.executable, CX, "price", "--realm", "poe2", "--league", league, "--json", *names],
                         capture_output=True, text=True)
    try:
        items = json.loads(out.stdout)["items"]
    except Exception:
        sys.exit("could not read rates from poe-currency-price/cx.py:\n" + out.stderr[-500:])
    by = {i["name"]: i["price"] for i in items}
    rate = {"exalted": 1.0}
    for code, name in CUR.items():
        if name in by:
            rate[code] = by[name]
    return rate


def to_ex(listings, rate):
    return [a * rate[c] for a, c in listings if c in rate]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bases", help="comma-separated base names (e.g. Ritual,Irradiated); default all 7")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "poe2_tablet_suffix_scan.json"))
    ap.add_argument("--fresh", action="store_true", help="ignore the cache")
    args = ap.parse_args()

    league, sessid = load_setting()
    data = json.load(open(DATA, encoding="utf-8"))
    bases = [b for b in data["bases"] if not args.bases or b in args.bases.split(",")]
    cache = {} if args.fresh or not os.path.exists(args.out) else json.load(open(args.out, encoding="utf-8"))
    cache.setdefault("started", datetime.now().strftime("%Y-%m-%d %H:%M"))
    cache.setdefault("white", {})
    cache.setdefault("suffix", {})
    t = Trade(league, sessid)

    jobs = [("white", b, data["bases"][b]["type"], [], "normal") for b in bases]
    jobs += [("suffix", s["base"], data["bases"][s["base"]]["type"], s["stat_ids"], "nonunique", s["text"])
             for s in data["suffixes"] if s["base"] in bases]
    t0 = time.time()
    for n, job in enumerate(jobs, 1):
        kind, base, typ, ids, rarity = job[:5]
        key = base if kind == "white" else f"{base}|{job[5]}"
        if key in cache[kind]:
            continue
        res = t.cheapest(typ, ids, rarity, uncorrupted=(kind == "white"))
        res["base"] = base
        if kind == "suffix":
            res["text"] = job[5]
        cache[kind][key] = res
        json.dump(cache, open(args.out, "w", encoding="utf-8"), ensure_ascii=False)
        shown = res.get("error") or f"n={res['total']}"
        print(f"[{n}/{len(jobs)} {time.time() - t0:.0f}s] {kind:6s} {base:10s} {shown}  {job[5][:60] if kind == 'suffix' else ''}",
              flush=True)

    rate = rates(urllib.parse.unquote(t.league))
    white = {}
    for b, r in cache["white"].items():
        ps = to_ex(r.get("listings", []), rate)
        white[b] = statistics.median(ps) if ps else None
    rows = []
    for k, r in cache["suffix"].items():
        ps = to_ex(r.get("listings", []), rate)
        floor = ps[4] if len(ps) >= 5 else (ps[-1] if ps else None)
        w = white.get(r["base"])
        rows.append({"base": r["base"], "text": r["text"], "floor": floor, "white": w,
                     "x": floor / w if floor and w else None, "cheapest5": ps[:5], "total": r.get("total"),
                     "url": PAGE.format(league=t.league, qid=r["qid"]) if r.get("qid") else None,
                     "error": r.get("error")})
    rows.sort(key=lambda r: -(r["x"] or 0))

    md = [f"# POE2 tablet suffix price floors ({league})", "",
          f"Scanned from {cache['started']}; rates from the Currency Exchange, 1 div = {rate.get('divine', 0):.1f} ex.",
          "floor = 5th cheapest listing carrying the suffix (any rarity but unique, 10 uses, Instant Buyout); "
          "white = median of the 10 cheapest uncorrupted Normal-rarity tablets of that base; x = floor / white. "
          "Asking prices, not sales.", "",
          "| Base | White (ex) | Listings |", "|---|---|---|"]
    md += [f"| {b} | {white[b]:.1f} | {cache['white'][b].get('total')} |" if white.get(b) else f"| {b} | - | 0 |"
           for b in bases]
    md += ["", "| Base | Suffix | Floor (ex) | x white | Cheapest 5 (ex) | Listings | Search |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["error"]:
            md.append(f"| {r['base']} | {r['text']} | ERROR | | | | |")
            continue
        # x is None when the base has no white listings at all (seen: Overseer, 2026-12-23)
        x = f"{r['x']:.1f}" if r["x"] is not None else "-"
        md.append(f"| {r['base']} | {r['text']} | {r['floor']:.0f} | {x} | "
                  f"{', '.join(str(round(p)) for p in r['cheapest5'])} | {r['total']} | [open]({r['url']}) |"
                  if r["floor"] is not None else f"| {r['base']} | {r['text']} | - | - | - | 0 | [open]({r['url']}) |")
    md_path = os.path.splitext(args.out)[0] + ".md"
    open(md_path, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print(f"\ncache: {args.out}\ntable: {md_path}")
    print("\ntop 15 by floor / white:")
    for r in [r for r in rows if r["x"]][:15]:
        print(f"  x{r['x']:5.1f}  {r['floor']:7.0f} ex  {r['base']:10s} {r['text'][:80]}")


if __name__ == "__main__":
    main()
