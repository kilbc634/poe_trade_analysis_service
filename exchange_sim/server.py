"""Paper-trading simulator of the POE1 Currency Exchange (6 order slots).

Fills are judged once per closed hour against GGG's public hourly Currency Exchange
data (read through .claude/skills/poe-currency-price/cx.py). Stdlib only.

    python exchange_sim/server.py [--port 8765]

API (JSON):
    GET  /state                 wallet, gold, inventory, open orders, mark-to-market value
    GET  /market?items=A|B      last processed hour: vwap/low/high/volume + fill thresholds
    GET  /fees                  gold fee table
    GET  /log?n=50              last events
    POST /reset   {"mode":"live"|"replay", "capital_div":300, "gold":2000000,
                   "start":"2026-11-25 00:00" (replay, local time), "hours":24, "force":false}
    POST /order   {"type":"buy"|"sell"|"sell_c"|"c2d"|"d2c", "item":"...", "qty":N, "price":P}
    POST /cancel  {"id":N}
    POST /tick    process the next closed hour: fill, expire

Order types (price unit / what is paid / max hourly checks before forced cancel):
    buy     item with Chaos      price = c per item     5
    sell    item for Divine      price = div per item   3
    sell_c  item for Chaos       price = c per item     3
    c2d     buy Divine with C    qty = div, price = c per div   1
    d2c     sell Divine for C    qty = div, price = c per div   1

Rules of the experiment:
  * Gold is charged when the order is placed (fee x units of the WANTED item) and never refunded.
  * A buy fills only if price > max(hour low, vwap*0.95); a sell only if price < min(hour high, vwap*1.05).
  * Per hour, all my orders on one side of one market fill at most 10% of that market's traded volume.
  * Fills execute at my own limit price (no price improvement).
  * Live mode: an order is judged against hour H only if it was placed within GRACE seconds of H's start.
"""
import argparse, json, math, os, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".claude", "skills", "poe-currency-price"))
import cx  # noqa: E402

VAR = os.path.join(HERE, "var")
STATE = os.path.join(VAR, "state.json")
LOG = os.path.join(VAR, "events.jsonl")
HOURS = os.path.join(VAR, "hours")
REALM, LEAGUE = "poe1", "Covens"
C, D = "Chaos Orb", "Divine Orb"
HOUR = 3600
SLOTS = 6
GRACE = 600
BAND = 0.05          # fill threshold is clamped to vwap * (1 -/+ BAND)
VOL_SHARE = 0.10     # max share of a market's hourly volume my orders can fill
LIFE = {"buy": 5, "sell": 3, "sell_c": 3, "c2d": 1, "d2c": 1}


class Reject(Exception):
    pass


# ------------------------------------------------------------------ market data

def load_hour(epoch):
    """{item: {"C": {vwap, low, high, vol}, "D": {...}}} for one closed hour, or None if unpublished."""
    path = os.path.join(HOURS, "%d.json" % epoch)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    if cx.snapshot(REALM, epoch) is None:
        return None
    pairs = cx.aggregate(REALM, LEAGUE, [epoch])
    names = cx.load_names(REALM)
    en = lambda i: (names.get(i) or {}).get("en") or i
    ids = {en(i): i for k in pairs for i in k}
    c_id, d_id = ids.get(C), ids.get(D)
    out = {}
    for (a, b), p in pairs.items():
        if not p["hours"]:
            continue
        for item, quote in ((a, b), (b, a)):
            if quote not in (c_id, d_id) or item == c_id or (item == d_id and quote != c_id):
                continue
            lo, hi = p["lo"], p["hi"]          # stored as "b per a"
            if item == b:
                lo, hi = (1 / hi if hi else None), (1 / lo if lo else None)
            out.setdefault(en(item), {})["C" if quote == c_id else "D"] = dict(
                vwap=p["vol"][quote] / p["vol"][item], low=lo, high=hi, vol=p["vol"][item])
    os.makedirs(HOURS, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f)
    return out


def thresholds(m):
    lo = m["vwap"] * (1 - BAND) if m["low"] is None else max(m["low"], m["vwap"] * (1 - BAND))
    hi = m["vwap"] * (1 + BAND) if m["high"] is None else min(m["high"], m["vwap"] * (1 + BAND))
    return lo, hi


def load_fees():
    with open(os.path.join(HERE, "fees.json"), encoding="utf-8") as f:
        return json.load(f)


def fee_of(item):
    fees = load_fees()
    if item in fees:
        return fees[item]["gold"]
    for k, v in fees.items():
        if k.endswith("*") and item.startswith(k[:-1]):
            return v["gold"]
    raise Reject("no gold fee known for %r - add it to fees.json first" % item)


# ------------------------------------------------------------------ state

def load_state():
    if not os.path.exists(STATE):
        return None
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save_state(s):
    os.makedirs(VAR, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def log(s, kind, **kw):
    kw.update(kind=kind, wall=time.strftime("%Y-%m-%d %H:%M:%S"), tick=s["ticks"],
              hour=fmt(s["last_epoch"]))
    os.makedirs(VAR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(kw, ensure_ascii=False) + "\n")


def fmt(epoch):
    return time.strftime("%m-%d %H:%M", time.localtime(epoch))


def need_state():
    s = load_state()
    if not s:
        raise Reject("no run yet - POST /reset first")
    return s


# what an order locks up: (kind, amount) where kind is "C", "D" or an item name
def reserve_of(o, qty):
    if o["type"] in ("buy", "c2d"):
        return C, qty * o["price"]
    if o["type"] == "d2c":
        return D, qty
    return o["item"], qty


def market_of(o):
    """(item whose volume/price is used, quote leg, side)"""
    if o["type"] == "buy":
        return o["item"], "C", "buy"
    if o["type"] == "sell":
        return o["item"], "D", "sell"
    if o["type"] == "sell_c":
        return o["item"], "C", "sell"
    return D, "C", ("buy" if o["type"] == "c2d" else "sell")


def credit(s, kind, amount):
    if kind == C:
        s["wallet"]["C"] += amount
    elif kind == D:
        s["wallet"]["D"] += amount
    else:
        s["inventory"][kind] = s["inventory"].get(kind, 0) + amount
        if not s["inventory"][kind]:
            del s["inventory"][kind]


def have(s, kind):
    return s["wallet"]["C"] if kind == C else s["wallet"]["D"] if kind == D else s["inventory"].get(kind, 0)


def valuation(s):
    px = s["last_px"]
    div = px.get(D)
    total = s["wallet"]["C"] + s["wallet"]["D"] * div
    detail = {"C": s["wallet"]["C"], "D_in_c": s["wallet"]["D"] * div}
    held = dict(s["inventory"])
    for o in s["orders"]:
        kind, amt = reserve_of(o, o["qty"] - o["filled"])
        if kind == C:
            total += amt
            detail["C_in_orders"] = detail.get("C_in_orders", 0) + amt
        elif kind == D:
            total += amt * div
            detail["D_in_orders_in_c"] = detail.get("D_in_orders_in_c", 0) + amt * div
        else:
            held[kind] = held.get(kind, 0) + amt
    inv = sum(q * px.get(k, 0) for k, q in held.items())
    detail["items_in_c"] = inv
    total += inv
    return dict(value_c=round(total, 1), value_div=round(total / div, 2), div_rate=round(div, 2),
                pnl_c=round(total - s["start_value_c"], 1),
                pnl_pct=round((total / s["start_value_c"] - 1) * 100, 2),
                detail={k: round(v, 1) for k, v in detail.items()},
                unpriced=[k for k in held if k not in px])


# ------------------------------------------------------------------ actions

def do_reset(body):
    old = load_state()
    if old and old["mode"] == "live" and old["ticks"] and not body.get("force"):
        raise Reject("a live run with %d ticks exists - pass force:true to discard it" % old["ticks"])
    mode = body.get("mode", "live")
    if mode == "live":
        last = int(time.time()) // HOUR * HOUR - HOUR      # latest closed hour
        end = last + HOUR * int(body.get("hours", 24))
    elif mode == "replay":
        start = int(time.mktime(time.strptime(body["start"], "%Y-%m-%d %H:%M"))) // HOUR * HOUR
        last = start - HOUR
        end = last + HOUR * int(body.get("hours", 24))
    else:
        raise Reject("mode must be live or replay")
    h = load_hour(last)
    if not h or D not in h:
        raise Reject("no market data for the hour starting %s" % fmt(last))
    div = h[D]["C"]["vwap"]
    cap = float(body.get("capital_div", 300)) * div
    s = dict(mode=mode, last_epoch=last, end_epoch=end, ticks=0, gold=int(body.get("gold", 2000000)),
             wallet={"C": cap, "D": 0.0}, inventory={}, orders=[], next_id=1,
             start_value_c=cap, last_px={D: div}, gold_spent=0)
    for k, v in h.items():
        if "C" in v:
            s["last_px"][k] = v["C"]["vwap"]
    if os.path.exists(LOG):
        os.replace(LOG, LOG + ".%d.bak" % int(time.time()))
    save_state(s)
    log(s, "reset", mode=mode, capital_c=cap, div=div, gold=s["gold"], end=fmt(end))
    return view(s)


def do_order(body):
    s = need_state()
    t = body.get("type")
    if t not in LIFE:
        raise Reject("type must be one of %s" % sorted(LIFE))
    if len(s["orders"]) >= SLOTS:
        raise Reject("all %d slots are in use" % SLOTS)
    item = D if t in ("c2d", "d2c") else body.get("item")
    if not item or item in (C,) or (item == D and t not in ("c2d", "d2c")):
        raise Reject("bad item %r for order type %s" % (item, t))
    try:
        qty, price = float(body["qty"]), float(body["price"])
    except (KeyError, TypeError, ValueError):
        raise Reject("qty and price are required numbers")
    if qty <= 0 or price <= 0:
        raise Reject("qty and price must be positive")
    if item != D:
        if qty != int(qty):
            raise Reject("item quantity must be a whole number")
        qty = int(qty)
    h = load_hour(s["last_epoch"]) or {}
    leg = "D" if t == "sell" else "C"
    if item not in s["last_px"] and leg not in h.get(item, {}):
        raise Reject("%r has no %s market in the last processed hour - check the name" % (item, leg))
    # sanity guard against fat-finger prices: must be within 50% of the last hour's vwap
    ref = h.get(item, {}).get(leg, {}).get("vwap")
    if ref and not (ref * 0.5 <= price <= ref * 1.5) and not body.get("allow_far"):
        raise Reject("price %s is more than 50%% away from last hour's vwap %.4g (%s leg); "
                     "pass allow_far:true if intended" % (price, ref, leg))
    # gold: fee x units of the wanted item
    if t == "buy":
        gold = qty * fee_of(item)
    elif t == "sell":
        gold = qty * price * fee_of(D)
    elif t in ("sell_c", "d2c"):
        gold = qty * price * fee_of(C)
        if t == "sell_c":
            fee_of(item)   # still require a known item
    else:
        gold = qty * fee_of(D)
    gold = int(math.ceil(gold))
    if gold > s["gold"]:
        raise Reject("needs %d gold, only %d left" % (gold, s["gold"]))
    o = dict(id=s["next_id"], type=t, item=item, qty=qty, filled=0, price=price, gold=gold,
             checks=0, max_checks=LIFE[t], placed_wall=time.time(), placed_tick=s["ticks"])
    kind, amt = reserve_of(o, qty)
    if have(s, kind) + 1e-9 < amt:
        raise Reject("needs %.4g %s, only %.4g available" % (amt, kind, have(s, kind)))
    credit(s, kind, -amt)
    s["gold"] -= gold
    s["gold_spent"] += gold
    s["next_id"] += 1
    s["orders"].append(o)
    save_state(s)
    log(s, "place", order=o)
    return view(s)


def close(s, o, why):
    kind, amt = reserve_of(o, o["qty"] - o["filled"])
    if amt > 0:
        credit(s, kind, amt)
    s["orders"].remove(o)
    log(s, why, id=o["id"], type=o["type"], item=o["item"], filled=o["filled"], qty=o["qty"],
        price=o["price"], returned={kind: amt} if amt > 0 else {})


def do_cancel(body):
    s = need_state()
    for o in s["orders"]:
        if o["id"] == body.get("id"):
            close(s, o, "cancel")
            save_state(s)
            return view(s)
    raise Reject("no open order with id %r" % body.get("id"))


def do_tick(body):
    s = need_state()
    e = s["last_epoch"] + HOUR
    if e >= s["end_epoch"] + HOUR:
        raise Reject("run is over (planned end %s)" % fmt(s["end_epoch"] + HOUR))
    if e + HOUR > time.time():
        raise Reject("hour %s has not closed yet" % fmt(e))
    h = load_hour(e)
    if h is None:
        raise Reject("hour %s is closed but not published yet - retry in a few minutes" % fmt(e))
    s["last_epoch"] = e
    s["ticks"] += 1
    for k, v in h.items():
        if "C" in v:
            s["last_px"][k] = v["C"]["vwap"]
    report, used = [], {}
    order = sorted(s["orders"], key=lambda o: o["price"])
    buys = [o for o in reversed(order) if market_of(o)[2] == "buy"]      # best (highest) bid first
    sells = [o for o in order if market_of(o)[2] == "sell"]             # best (lowest) ask first
    for o in buys + sells:
        item, leg, side = market_of(o)
        if s["mode"] == "live" and o["placed_wall"] > e + GRACE:
            report.append(dict(id=o["id"], result="not eligible for this hour (placed after it began)"))
            continue
        o["checks"] += 1
        m = h.get(item, {}).get(leg)
        got, why = 0, "no trades in this market this hour"
        if m:
            lo, hi = thresholds(m)
            ok = o["price"] > lo if side == "buy" else o["price"] < hi
            why = "price %.6g vs threshold %.6g (vwap %.6g, low %s, high %s)" % (
                o["price"], lo if side == "buy" else hi, m["vwap"], m["low"], m["high"])
            if ok:
                key = (item, leg, side)
                cap = m["vol"] * VOL_SHARE - used.get(key, 0)
                got = min(o["qty"] - o["filled"], cap)
                if item != D:
                    got = int(got)
                got = max(got, 0)
                used[key] = used.get(key, 0) + got
                if got < o["qty"] - o["filled"]:
                    why += "; capped by 10%% of hourly volume %s" % m["vol"]
        if got:
            o["filled"] += got
            if o["type"] in ("buy",):
                credit(s, o["item"], got)
            elif o["type"] == "c2d":
                credit(s, D, got)
            elif o["type"] == "sell":
                credit(s, D, got * o["price"])
            else:                                   # sell_c, d2c
                credit(s, C, got * o["price"])
            log(s, "fill", id=o["id"], type=o["type"], item=o["item"], qty=got, price=o["price"])
        r = dict(id=o["id"], type=o["type"], item=o["item"], filled_now=got,
                 filled_total=o["filled"], qty=o["qty"], check="%d/%d" % (o["checks"], o["max_checks"]),
                 note=why)
        if o["filled"] >= o["qty"] - 1e-9:
            r["result"] = "complete"
            close(s, o, "complete")
        elif o["checks"] >= o["max_checks"]:
            r["result"] = "expired - remainder returned"
            close(s, o, "expire")
        else:
            r["result"] = "still listed"
        report.append(r)
    save_state(s)
    log(s, "tick", value=valuation(s))
    out = view(s)
    out["tick_report"] = report
    return out


def view(s):
    return dict(mode=s["mode"], last_processed_hour=fmt(s["last_epoch"]) + " - " + fmt(s["last_epoch"] + HOUR),
                next_tick_available_after=fmt(s["last_epoch"] + 2 * HOUR),
                ticks_done=s["ticks"], ticks_left=(s["end_epoch"] - s["last_epoch"]) // HOUR,
                gold=s["gold"], gold_spent=s["gold_spent"],
                wallet={k: round(v, 3) for k, v in s["wallet"].items()}, inventory=s["inventory"],
                slots_free=SLOTS - len(s["orders"]), orders=s["orders"], valuation=valuation(s))


def do_market(q):
    s = need_state()
    h = load_hour(s["last_epoch"]) or {}
    out = {}
    for name in [x for x in q.get("items", [""])[0].split("|") if x]:
        legs = h.get(name)
        if not legs:
            hits = [k for k in h if name.lower() in k.lower()][:8]
            out[name] = {"error": "no market this hour", "similar": hits}
            continue
        row = {}
        for leg, m in legs.items():
            lo, hi = thresholds(m)
            row[leg] = dict(m, buy_fills_above=lo, sell_fills_below=hi, hourly_fill_cap=m["vol"] * VOL_SHARE)
        try:
            row["gold_fee"] = fee_of(name)
        except Reject:
            row["gold_fee"] = None
        out[name] = row
    return dict(hour=fmt(s["last_epoch"]), div_rate=s["last_px"].get(D), markets=out)


def do_log(q):
    n = int(q.get("n", ["50"])[0])
    if not os.path.exists(LOG):
        return []
    with open(LOG, encoding="utf-8") as f:
        return [json.loads(x) for x in f.readlines()[-n:]]


class H(BaseHTTPRequestHandler):
    def reply(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def run(self, fn, *a):
        try:
            self.reply(200, fn(*a))
        except Reject as e:
            self.reply(409, {"error": str(e)})
        except SystemExit as e:          # cx.die()
            self.reply(502, {"error": "market data source failed: %s" % e})
        except Exception as e:           # keep the server alive, report the bug
            self.reply(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        route = {"/state": lambda: view(need_state()), "/market": lambda: do_market(q),
                 "/fees": load_fees, "/log": lambda: do_log(q)}.get(u.path)
        self.run(route) if route else self.reply(404, {"error": "unknown path"})

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.reply(400, {"error": "body is not JSON"})
        route = {"/reset": do_reset, "/order": do_order, "/cancel": do_cancel, "/tick": do_tick}.get(u.path)
        self.run(route, body) if route else self.reply(404, {"error": "unknown path"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    print("exchange sim on http://127.0.0.1:%d" % args.port, flush=True)
    HTTPServer(("127.0.0.1", args.port), H).serve_forever()
