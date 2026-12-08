"""Final result + profit attribution of one simulator run.

    python exchange_sim/analysis/final.py [run_dir]

run_dir holds events.jsonl, state.json and hours/ (default: the saved 2026-12-02 live run;
pass exchange_sim/var for the run the server is currently on).
"""
import json, os, sys, time, collections
VAR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "runs", "2026-12-02_live24h")
ev = [json.loads(x) for x in open(os.path.join(VAR, "events.jsonl"), encoding="utf-8")]
D = "Divine Orb"

def hour(ev_hour):
    t = time.strptime("2026-" + ev_hour, "%Y-%m-%d %H:%M")
    e = int(time.mktime(t))
    return json.load(open(os.path.join(VAR, "hours", "%d.json" % e), encoding="utf-8"))

start = [e for e in ev if e["kind"] == "reset"][-1]
cap = start["capital_c"]
print("start capital %.0f c, div %.1f" % (cap, start["div"]))

buy_edge = sell_edge = fx_edge = gap_at_buy = 0.0
buy_cost = sell_div = fx_c = fx_div = 0.0
per = collections.defaultdict(lambda: dict(bq=0, bc=0.0, sq=0, sd=0.0, be=0.0, se=0.0, gap=0.0))
for e in ev:
    if e["kind"] != "fill":
        continue
    h = hour(e["hour"])
    div = h[D]["C"]["vwap"]
    q, p, it = e["qty"], e["price"], e["item"]
    if e["type"] == "buy":
        cv = h[it]["C"]["vwap"]
        dv = h[it]["D"]["vwap"] if "D" in h[it] else cv / div
        buy_edge += q * (cv - p); buy_cost += q * p
        gap_at_buy += q * (dv * div - cv)
        r = per[it]; r["bq"] += q; r["bc"] += q * p; r["be"] += q * (cv - p); r["gap"] += q * (dv * div - cv)
    elif e["type"] == "sell":
        dv = h[it]["D"]["vwap"]
        sell_edge += q * (p - dv) * div; sell_div += q * p
        r = per[it]; r["sq"] += q; r["sd"] += q * p; r["se"] += q * (p - dv) * div
    elif e["type"] == "d2c":
        fx_edge += q * (p - div); fx_c += q * p; fx_div += q
    else:
        print("other fill", e)

st = json.load(open(os.path.join(VAR, "state.json"), encoding="utf-8"))
final_c = st["wallet"]["C"] + st["wallet"]["D"] * st["last_px"][D]
pnl = final_c - cap
band = buy_edge + sell_edge + fx_edge
print("final %.0f c | pnl %.0f c (%.2f%%) | in div at end rate %.1f: %.2f div (start 300)" % (
    final_c, pnl, pnl / cap * 100, st["last_px"][D], final_c / st["last_px"][D]))
print("turnover: bought %.0f c of items, sold for %.1f div, converted %.1f div -> %.0f c (avg %.2f)" % (
    buy_cost, sell_div, fx_div, fx_c, fx_c / fx_div))
print("\nattribution (c):")
print("  band edge on buys  (bought below hour vwap) %8.0f" % buy_edge)
print("  band edge on sells (sold above hour vwap)   %8.0f" % sell_edge)
print("  band edge on d2c   (vs hour vwap)           %8.0f" % fx_edge)
print("  => total from fill band                      %8.0f  (%.0f%% of pnl)" % (band, band / pnl * 100))
print("  C/D gap at the hour of purchase              %8.0f  (%.0f%% of pnl)" % (gap_at_buy, gap_at_buy / pnl * 100))
print("  remainder: price/rate drift while holding    %8.0f  (%.0f%% of pnl)" % (pnl - band - gap_at_buy, (pnl - band - gap_at_buy) / pnl * 100))
print("  avg buy discount vs vwap %.2f%% | avg sell premium vs vwap %.2f%% | avg gap at buy %.2f%%" % (
    buy_edge / (buy_cost + buy_edge) * 100, sell_edge / (sell_div * 170 - sell_edge) * 100, gap_at_buy / (buy_cost + buy_edge) * 100))

print("\nper item: bought qty / cost c | sold div | buy edge | sell edge | gap at buy")
for it, r in sorted(per.items(), key=lambda kv: -kv[1]["bc"]):
    print("  %-28s %6d %8.0f | %8.2f | %6.0f | %6.0f | %6.0f" % (it, r["bq"], r["bc"], r["sd"], r["be"], r["se"], r["gap"]))

# gold
placed = {e["order"]["id"]: e["order"] for e in ev if e["kind"] == "place"}
spent = sum(o["gold"] for o in placed.values())
wasted = 0; by_type = collections.Counter(); wasted_type = collections.Counter(); n_dead = 0
for e in ev:
    if e["kind"] in ("cancel", "expire", "complete"):
        o = placed[e["id"]]
        w = o["gold"] * (1 - e["filled"] / e["qty"])
        wasted += w; wasted_type[o["type"]] += w
        if e["filled"] == 0: n_dead += 1
for o in placed.values():
    by_type[o["type"]] += o["gold"]
print("\ngold: spent %d over %d orders | by type %s" % (spent, len(placed), dict(by_type)))
print("gold wasted on unfilled quantity: %d (%.0f%%) | orders with zero fill: %d | wasted by type %s" % (
    wasted, wasted / spent * 100, n_dead, {k: int(v) for k, v in wasted_type.items()}))
pd = pnl / st["last_px"][D]
print("pnl %.1f div at end rate -> gold per 1 div profit: %.0f" % (pd, spent / pd))
print("if only the C/D gap had been captured (no band, same drift): pnl %.0f c -> gold per div %.0f" % (
    pnl - band, spent / ((pnl - band) / st["last_px"][D])))
vals = [(e["hour"], e["value"]["value_c"]) for e in ev if e["kind"] == "tick"]
print("\nvalue by hour: " + " | ".join("%s %.0f" % (h[6:], v) for h, v in vals))
