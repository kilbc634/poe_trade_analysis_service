"""One-screen briefing for the hourly decision: account state + candidate markets.

    python exchange_sim/brief.py            # after POST /tick
"""
import json, os, sys, urllib.request, urllib.parse

BASE = "http://127.0.0.1:8765"
HERE = os.path.dirname(os.path.abspath(__file__))
ITEMS = ["Devouring Fragment", "Reality Fragment", "Decaying Fragment", "Blazing Fragment",
         "Valdo's Puzzle Box", "Voidborn Reliquary Key", "Stacked Deck", "Ancient Orb", "Simulacrum",
         "Fracturing Orb", "Veiled Exalted Orb", "Prime Chaotic Resonator", "Dextral Catalyst",
         "Deafening Essence of Scorn", "Syndicate Medallion", "Maven's Chisel of Avarice"]


def get(path):
    with urllib.request.urlopen(BASE + path) as r:
        return json.loads(r.read())


s = get("/state")
v = s["valuation"]
print("hour %s | ticks %d done, %d left | gold %s (spent %s) | slots free %d" % (
    s["last_processed_hour"], s["ticks_done"], s["ticks_left"], "{:,}".format(s["gold"]),
    "{:,}".format(s["gold_spent"]), s["slots_free"]))
print("wallet C %.0f  D %.3f | inventory %s" % (s["wallet"]["C"], s["wallet"]["D"], s["inventory"]))
print("value %.0f c = %.2f div (1 div = %.1f c) | pnl %+.0f c (%+.2f%%) | %s" % (
    v["value_c"], v["value_div"], v["div_rate"], v["pnl_c"], v["pnl_pct"], v["detail"]))
for o in s["orders"]:
    print("  order #%d %-6s %-26s qty %s filled %s @ %s  checks %d/%d  gold %d" % (
        o["id"], o["type"], o["item"], o["qty"], o["filled"], o["price"], o["checks"], o["max_checks"], o["gold"]))

m = get("/market?items=" + urllib.parse.quote("|".join(["Divine Orb"] + ITEMS)))
div = m["div_rate"]
d = m["markets"]["Divine Orb"]["C"]
print("\nDivine: vwap %.1f low %s high %s | c2d fills above %.1f, d2c fills below %.1f" % (
    d["vwap"], d["low"], d["high"], d["buy_fills_above"], d["sell_fills_below"]))

# short history of C vwap from the hour files the server has already cached
hist_dir = os.path.join(HERE, "var", "hours")
files = sorted(f for f in os.listdir(hist_dir) if f.endswith(".json"))
files = [f for f in files if int(f[:-5]) > int(files[-1][:-5]) - 6 * 3600]   # replay leaves old hours around
hist = [json.load(open(os.path.join(hist_dir, f), encoding="utf-8")) for f in files]

print("\n%-27s %8s %8s %6s | %7s %7s %6s | %6s %5s | %s" % (
    "item", "C vwap", "buy >", "cap/h", "D vwap", "sell <", "cap/h", "gap%", "fee", "C vwap last hours (old -> new)"))
for it in ITEMS:
    r = m["markets"].get(it, {})
    if "C" not in r or "D" not in r:
        print("%-27s (missing a leg this hour)" % it)
        continue
    c, dd = r["C"], r["D"]
    trend = " ".join("%.4g" % h[it]["C"]["vwap"] if it in h and "C" in h[it] else "-" for h in hist)
    print("%-27s %8.2f %8.2f %6d | %7.4f %7.4f %6d | %6.1f %5s | %s" % (
        it[:27], c["vwap"], c["buy_fills_above"], c["hourly_fill_cap"], dd["vwap"], dd["sell_fills_below"],
        dd["hourly_fill_cap"], (dd["vwap"] * div / c["vwap"] - 1) * 100, r["gold_fee"], trend))
