import json, os, subprocess, sys
CX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".claude", "skills", "poe-currency-price", "cx.py")

def load(hours):
    out = subprocess.run([sys.executable, CX, "list", "--limit", "0", "--hours", str(hours), "--json"],
                         capture_output=True, text=True, encoding="utf-8")
    return json.loads(out.stdout)

for hours in (24, 3):
    d = load(hours)
    div = d["rates"]["Divine Orb"]
    rows = []
    for it in d["items"]:
        legs = {l["other"]: l for l in it["legs"]}
        if "Chaos Orb" not in legs or "Divine Orb" not in legs:
            continue
        c, dv = legs["Chaos Orb"], legs["Divine Orb"]
        if c["volume"] == 0 or dv["volume"] == 0:
            continue
        spread = dv["price"] / c["price"] - 1
        # turnover in chaos per hour on each side
        c_turn = c["volume"] * c["price"] / hours
        d_turn = dv["volume"] * dv["price"] / hours
        # capturable = min side turnover * spread
        cap = min(c_turn, d_turn) * spread
        rows.append((cap, it["name"], it.get("name_zh") or "", c["price"], dv["price"], spread * 100,
                     c["volume"] / hours, dv["volume"] / hours, c_turn / div, d_turn / div, it["item_class"]))
    rows.sort(reverse=True)
    print(f"=== last {hours}h | 1 div = {div:.1f} c | items with both C and D markets: {len(rows)} ===")
    print(f"{'item':42s} {'C px':>9s} {'D px(c)':>9s} {'D-C %':>7s} {'C vol/h':>9s} {'D vol/h':>9s} {'C div/h':>8s} {'D div/h':>8s} {'cap c/h':>9s}")
    for r in rows[:45]:
        print(f"{(r[1]+' '+r[2])[:42]:42s} {r[3]:9.2f} {r[4]:9.2f} {r[5]:7.1f} {r[6]:9.0f} {r[7]:9.0f} {r[8]:8.1f} {r[9]:8.1f} {r[0]:9.0f}")
    print("--- most negative (D cheaper than C) by |cap| ---")
    for r in rows[-12:]:
        print(f"{(r[1]+' '+r[2])[:42]:42s} {r[3]:9.2f} {r[4]:9.2f} {r[5]:7.1f} {r[6]:9.0f} {r[7]:9.0f} {r[8]:8.1f} {r[9]:8.1f} {r[0]:9.0f}")
    print()
