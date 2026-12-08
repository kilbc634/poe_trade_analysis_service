import json, os, subprocess, sys
CX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".claude", "skills", "poe-currency-price", "cx.py")
W = 16
for a, look in (("Orb of Dominance", 60), ("Awakener's Orb", 40)):
    out = subprocess.run([sys.executable, CX, "pair", a, "Chaos Orb", "--hours", "72", "--json"], capture_output=True, text=True, encoding="utf-8")
    h = [x for x in json.loads(out.stdout)["history"] if x.get("price")][-look:]
    highs = [x["high"] for x in h]
    wins = [sorted(highs[i:i + W], reverse=True) for i in range(len(highs) - W + 1)]
    print("%s | last %d hours, %d rolling 16h windows | last 6 hourly highs %s | last vwap %.0f" % (
        a, look, len(wins), [round(x) for x in highs[-6:]], h[-1]["price"]))
    for k, label in ((0, "highest hour in window (one touch)"), (1, "2nd highest hour (touched in 2 hours)"), (2, "3rd highest hour")):
        v = sorted(w[k] for w in wins)
        q = lambda p: v[int(round((1 - p) * (len(v) - 1)))]
        print("   %-40s price reached in 70%% of windows: %.0f | 50%%: %.0f | 30%%: %.0f" % (label, q(0.7), q(0.5), q(0.3)))
