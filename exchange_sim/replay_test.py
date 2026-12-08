"""Rule checks for the exchange simulator, run against a live server in REPLAY mode.

    python exchange_sim/server.py            (in another terminal)
    python exchange_sim/replay_test.py

It resets the simulator, so never run it while a live experiment is in progress
(the server refuses the reset unless the live run has zero ticks).
"""
import json, sys, urllib.request, urllib.error, urllib.parse

BASE = "http://127.0.0.1:8765"
FAILS = []


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def check(name, cond, detail=""):
    print("%s  %s %s" % ("ok  " if cond else "FAIL", name, detail if not cond else ""))
    if not cond:
        FAILS.append(name)


def market(item):
    return call("GET", "/market?items=" + urllib.parse.quote(item))[1]["markets"][item]


def order(**kw):
    return call("POST", "/order", kw)


def tick():
    code, s = call("POST", "/tick", {})
    assert code == 200, s
    return s


ITEM = "Devouring Fragment"

code, s = call("POST", "/reset", {"mode": "replay", "start": "2026-11-25 00:00", "hours": 12})
check("reset", code == 200, s)
div = s["valuation"]["div_rate"]
cap = s["wallet"]["C"]
check("capital = 300 div in chaos", abs(cap - 300 * div) < 1 and s["wallet"]["D"] == 0)
check("gold 2,000,000", s["gold"] == 2000000)
check("6 free slots", s["slots_free"] == 6)

m = market(ITEM)
vw, vwd = m["C"]["vwap"], m["D"]["vwap"]
print("   %s: C vwap %.1f low %s high %s vol %s | D vwap %.3f low %s high %s" % (
    ITEM, vw, m["C"]["low"], m["C"]["high"], m["C"]["vol"], vwd, m["D"]["low"], m["D"]["high"]))

# ---- rejections
check("unknown item rejected", order(type="buy", item="Devouring Fragmnt", qty=1, price=vw)[0] == 409)
check("item without fee rejected", order(type="buy", item="The Black Barya", qty=1, price=1100)[0] == 409)
check("fat-finger price rejected", order(type="buy", item=ITEM, qty=1, price=vw * 3)[0] == 409)
check("fractional item qty rejected", order(type="buy", item=ITEM, qty=1.5, price=vw)[0] == 409)
check("not enough chaos rejected", order(type="buy", item=ITEM, qty=10 ** 6, price=vw)[0] == 409)
check("selling items I do not own rejected", order(type="sell", item=ITEM, qty=1, price=vwd)[0] == 409)
check("not enough gold rejected", order(type="d2c", qty=1000, price=div)[0] == 409)   # 1000*div*15 > 2M
check("rejections changed nothing", call("GET", "/state")[1]["gold"] == 2000000
      and abs(call("GET", "/state")[1]["wallet"]["C"] - cap) < 1e-6)

# ---- gold charged at placement, not refunded on cancel; funds reserved and returned
code, s = order(type="buy", item=ITEM, qty=10, price=round(vw * 0.6, 1))
check("place low buy", code == 200, s)
oid = s["orders"][0]["id"]
check("gold charged on placement (10 x 500)", s["gold"] == 2000000 - 5000)
check("chaos reserved", abs(s["wallet"]["C"] - (cap - 10 * round(vw * 0.6, 1))) < 1e-6)
check("valuation unchanged by reserving", abs(s["valuation"]["value_c"] - cap) < 1)
code, s = call("POST", "/cancel", {"id": oid})
check("cancel returns chaos, keeps gold spent", abs(s["wallet"]["C"] - cap) < 1e-6 and s["gold"] == 1995000)

# ---- slot limit
for i in range(6):
    order(type="buy", item=ITEM, qty=1, price=round(vw * 0.6, 1))
check("7th order rejected", order(type="buy", item=ITEM, qty=1, price=vw)[0] == 409)
s = call("GET", "/state")[1]
for o in list(s["orders"])[1:]:
    call("POST", "/cancel", {"id": o["id"]})
low_buy = s["orders"][0]["id"]          # keep one: it must expire after exactly 5 checks

# ---- a generous buy fills, at my price, capped at 10% of hourly volume; conversions last 1 hour
big = 100000
code, s = order(type="buy", item=ITEM, qty=200, price=round(vw * 1.04, 1))
check("place generous buy", code == 200, s)
gen_buy = s["orders"][-1]["id"]
code, s = order(type="c2d", qty=5, price=round(div * 0.7, 1))     # far below market: must not fill
check("place hopeless c2d", code == 200, s)
c_before = s["wallet"]["C"]
s = tick()
rep = {r["id"]: r for r in s["tick_report"]}
m1 = market(ITEM)
exp_fill = min(200, int(m1["C"]["vol"] * 0.10)) if round(vw * 1.04, 1) > m1["C"]["buy_fills_above"] else 0
check("generous buy filled as the rule says (%d)" % exp_fill, rep[gen_buy]["filled_now"] == exp_fill, rep[gen_buy])
check("items arrived in inventory", s["inventory"].get(ITEM, 0) == exp_fill)
check("c2d expired after 1 check, chaos returned", "expired" in rep[max(rep)]["result"]
      and abs(s["wallet"]["C"] - (c_before + 5 * round(div * 0.7, 1))) < 1e-6, rep[max(rep)])
check("low buy still listed 1/5", rep[low_buy]["check"] == "1/5" and rep[low_buy]["filled_now"] == 0)

# ---- the flaw the rule was changed for: asking near the hourly HIGH on the divine leg must not fill
inv = s["inventory"].get(ITEM, 0)
half = inv // 2
code, s = order(type="sell", item=ITEM, qty=half, price=1.99, allow_far=True)
check("place greedy sell at 1.99 div", code == 200, s)
greedy = s["orders"][-1]["id"]
code, s = order(type="sell", item=ITEM, qty=inv - half, price=round(m1["D"]["vwap"] * 0.97, 3))
check("place fair sell", code == 200, s)
fair = s["orders"][-1]["id"]
gold_before = s["gold"]
d_seen = 0.0
for i in range(3):
    s = tick()
    rep = {r["id"]: r for r in s["tick_report"]}
    if greedy in rep:
        check("greedy sell did not fill (check %s)" % rep[greedy]["check"], rep[greedy]["filled_now"] == 0, rep[greedy])
check("greedy sell expired after 3 checks, items returned", greedy not in [o["id"] for o in s["orders"]]
      and s["inventory"].get(ITEM, 0) >= half)
check("fair sell produced divines", s["wallet"]["D"] > 0, s["wallet"])
check("no gold refunded by expiry", s["gold"] == gold_before)

# ---- low buy: after 5 checks total it is gone and chaos is back
s = tick()
rep = {r["id"]: r for r in s["tick_report"]}
check("low buy expired on check 5/5", rep.get(low_buy, {}).get("check") == "5/5" and "expired" in rep[low_buy]["result"], rep.get(low_buy))

# ---- d2c at a fair price converts and pays 15 gold per chaos wanted
dv = s["wallet"]["D"]
if dv > 0:
    g0 = s["gold"]
    rate = round(s["valuation"]["div_rate"] * 0.97, 1)
    code, s = order(type="d2c", qty=dv, price=rate)
    check("d2c gold = ceil(qty*price*15)", code == 200 and g0 - s["gold"] == -(-dv * rate * 15 // 1), s)
    s = tick()
    check("d2c filled or expired within 1 check", not s["orders"], s["orders"])

# ---- accounting: value = start - nothing (gold is separate); pnl must be explainable by trades only
s = call("GET", "/state")[1]
print("   end: value %.0f c (%.2f div), pnl %+.0f c, gold spent %d, inventory %s, wallet %s" % (
    s["valuation"]["value_c"], s["valuation"]["value_div"], s["valuation"]["pnl_c"], s["gold_spent"],
    s["inventory"], s["wallet"]))
check("gold spent + gold left = 2,000,000", s["gold"] + s["gold_spent"] == 2000000)

# ---- run end
while call("POST", "/tick", {})[0] == 200:
    pass
code, r = call("POST", "/tick", {})
check("tick after the planned end is refused", code == 409 and "over" in r["error"], r)

# ---- live mode: the current hour cannot be ticked
code, s = call("POST", "/reset", {"mode": "live", "hours": 24})
check("live reset", code == 200, s)
code, r = call("POST", "/tick", {})
check("live tick of an unclosed hour is refused", code == 409, r)

print("\n%d failure(s)" % len(FAILS) if FAILS else "\nall checks passed")
sys.exit(1 if FAILS else 0)
