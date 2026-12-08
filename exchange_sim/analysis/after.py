import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, ".claude", "skills", "poe-currency-price"))
import cx
OUT = os.path.join(HERE, "..", "runs", "2026-12-03_real_sale", "after_listing.json")
start = int(time.mktime(time.strptime("2026-12-03 02:00", "%Y-%m-%d %H:%M")))
N = 56
names = cx.load_names("poe1")
want = {"Orb of Dominance": 999, "Awakener's Orb": 464}
if os.path.exists(OUT):
    rows = json.load(open(OUT, encoding="utf-8"))
else:
    rows = []
    for i in range(N):
        e = start + i * 3600
        if cx.snapshot("poe1", e) is None:
            rows.append([e, None]); continue
        pairs = cx.aggregate("poe1", "Covens", [e])
        en = lambda x: (names.get(x) or {}).get("en") or x
        rec = {}
        for (a, b), p in pairs.items():
            if not p["hours"]:
                continue
            for item, quote in ((a, b), (b, a)):
                if en(item) in want and en(quote) in ("Chaos Orb", "Divine Orb"):
                    lo, hi = p["lo"], p["hi"]
                    if item == b:
                        lo, hi = (1 / hi if hi else None), (1 / lo if lo else None)
                    rec.setdefault(en(item), {})[en(quote)[0]] = [p["vol"][quote] / p["vol"][item], lo, hi, p["vol"][item]]
        rows.append([e, rec])
    json.dump(rows, open(OUT, "w", encoding="utf-8"))
for it, px in want.items():
    print("%s  (listed at %dc)" % (it, px))
    print("  h+   hour         C vwap   C low  C high  C vol | D vwap  D high")
    hit = []
    for i, (e, rec) in enumerate(rows):
        r = (rec or {}).get(it, {})
        c, d = r.get("C"), r.get("D")
        if not c:
            print("  %2d   %s  (no C trades)" % (i, time.strftime("%m-%d %H:00", time.localtime(e)))); continue
        flag = " <== high >= my price" if c[2] and c[2] >= px else ""
        if flag: hit.append(i)
        print("  %2d   %s  %7.1f %7.0f %7.0f %6d | %s%s" % (i, time.strftime("%m-%d %H:00", time.localtime(e)), c[0], c[1] or 0, c[2] or 0, c[3],
              ("%.3f  %.2f" % (d[0], d[2] or 0)) if d else "-", flag))
    print("  hours (offset from listing) whose C high reached my price: %s" % hit)
    print("  touched within first 16h: %s | first touch at h+%s" % ([h for h in hit if h < 16], hit[0] if hit else None))
