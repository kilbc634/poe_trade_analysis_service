#!/usr/bin/env python3
"""POE2 ONLY - turn a tablet_suffix_scan.py cache into one small summary JSON.

The scan cache holds raw listings. This script reduces it to the numbers people
actually compare between scans: per tablet base the white price, per suffix the
price floor, plus the exchange rates used. Everything is in exalted orbs.

Run from the project root, right after a finished scan (rates are read at run time):

    python .claude/skills/poe-how-to-make-currency/scripts/poe2/tablet_scan_summary.py \
        --cache <scan cache .json> --out <summary .json>

    --rates rates.json   use these rates instead ({"divine": ex, "chaos": ex, ...}, in
                         exalted orbs), e.g. when the scan is hours old
    --out                where to write the summary; without it only the table is printed

Summary format:

    {"time": "2026-12-26T18:14",          scan start, local time
     "div": 348.13, "chaos": 14.64,       exalted orbs per divine / per chaos
     "white": {"Ritual": 82.48, ...},     median of the 10 cheapest white listings
     "floor": {"Ritual": {"<suffix text>": 2122.8, ...}, ...}}   5th cheapest listing

Floor = 5th cheapest of the 10 cheapest listings after converting to exalted orbs
(the last one when fewer than 5 are listed; omitted when none). Only the bases and
suffixes in tablet_suffixes.json are written.
"""
import argparse
import importlib.util
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "tablet_suffixes.json")


def load_rates(path):
    if path:
        rate = json.load(open(path, encoding="utf-8"))
    else:
        spec = importlib.util.spec_from_file_location("scan", os.path.join(HERE, "tablet_suffix_scan.py"))
        scan = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scan)
        sys.path.insert(0, os.getcwd())
        try:
            import setting
        except ImportError:
            sys.exit("run this from the project root (setting.py not found), or pass --rates")
        rate = scan.rates(setting.LEAGUE)
    rate["exalted"] = 1.0
    if "divine" not in rate or "chaos" not in rate:
        sys.exit("rates need at least 'divine' and 'chaos' (in exalted orbs)")
    return rate


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", required=True, help="JSON cache written by tablet_suffix_scan.py")
    ap.add_argument("--out", help="write the summary JSON here")
    ap.add_argument("--rates", help="JSON file of rates in exalted orbs; default: ask poe-currency-price now")
    args = ap.parse_args()

    data = json.load(open(DATA, encoding="utf-8"))
    cache = json.load(open(args.cache, encoding="utf-8"))
    rate = load_rates(args.rates)

    def ex(listings):
        unknown = sorted({c for _, c in listings if c not in rate})
        if unknown:
            sys.exit(f"no rate for listing currency {unknown}; add it to --rates")
        return sorted(a * rate[c] for a, c in listings)

    out = {"time": cache["started"].replace(" ", "T"), "div": round(rate["divine"], 2), "chaos": round(rate["chaos"], 2),
           "white": {}, "floor": {}}
    missing = []
    for b in data["bases"]:
        w = cache["white"].get(b)
        if w is None or "error" in w:
            missing.append(f"white {b}")
        elif w.get("listings"):
            out["white"][b] = round(statistics.median(ex(w["listings"])), 2)
        out["floor"][b] = {}
    for s in data["suffixes"]:
        r = cache["suffix"].get(f"{s['base']}|{s['text']}")
        if r is None or "error" in r:
            missing.append(f"{s['base']} | {s['text']}")
            continue
        ps = ex(r.get("listings", []))
        if ps:
            out["floor"][s["base"]][s["text"]] = round(ps[4] if len(ps) >= 5 else ps[-1], 2)
    if missing:
        sys.exit("the scan is incomplete, finish it first (rerun tablet_suffix_scan.py without --fresh):\n  "
                 + "\n  ".join(missing[:10]) + (f"\n  ... {len(missing)} in total" if len(missing) > 10 else ""))

    print(f"scan {out['time']}: 1 div = {out['div']} ex, 1 chaos = {out['chaos']} ex")
    for b in data["bases"]:
        w = out["white"].get(b)
        print(f"\n{b}: white " + (f"{w:.1f} ex" if w else "no listings"))
        for t, f in sorted(out["floor"][b].items(), key=lambda kv: -kv[1]):
            print(f"  {f:8.1f} ex  " + (f"x{f / w:5.1f}" if w else "      ") + f"  {t}")
    if args.out:
        json.dump(out, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\nwritten", args.out)


if __name__ == "__main__":
    main()
