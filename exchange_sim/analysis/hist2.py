import json, os, sys, time, statistics as st
SK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".claude", "skills", "poe-currency-price")
sys.path.insert(0, SK)
import cx
HERE = os.path.dirname(os.path.abspath(__file__))
COMPACT = os.path.join(HERE, "covens_168h.json")
C = "Metadata/Items/Currency/CurrencyRerollRare"
D = "Metadata/Items/Currency/CurrencyModValues"
H = 168

if os.path.exists(COMPACT):
    data = json.load(open(COMPACT, encoding="utf-8"))
else:
    last = cx.latest_epoch("poe1")
    data = {}
    for i in range(H):
        e = last - i * 3600
        try:
            s = cx.snapshot("poe1", e)
        except ValueError:   # half-written cache file left by the interrupted run
            os.remove(cx.snap_path("poe1", e))
            s = cx.snapshot("poe1", e)
        if not s:
            continue
        rows = []
        for m in s["markets"]:
            if m["league"] != "Covens":
                continue
            a, b = m["market_pair"]
            if b not in (C, D) and a not in (C, D):
                continue
            va, vb = m["volume_traded"][a], m["volume_traded"][b]
            if not va or not vb:
                continue
            rows.append([a, b, va, vb])
        data[str(e)] = rows
    json.dump(data, open(COMPACT, "w", encoding="utf-8"))

names = json.load(open(os.path.join(cx.CACHE, "names_poe1.json"), encoding="utf-8"))
if "items" in names: names = names["items"]
def nm(i):
    e = names.get(i) or {}
    return ((e.get("en") or i.split("/")[-1]) + " " + (e.get("zh") or ""))[:40]

# per hour: div rate, item -> {C: (vol, px), D: (vol, px in div)}
hours = sorted(int(k) for k in data)
div = {}; px = {}
for e in hours:
    for a, b, va, vb in data[str(e)]:
        if {a, b} == {C, D}:
            dv, cv = (va, vb) if a == D else (vb, va)
            div[e] = cv / dv
        else:
            if a in (C, D): a, b, va, vb = b, a, vb, va
            if a in (C, D): continue
            px.setdefault(a, {}).setdefault(e, {})[b] = (va, vb / va)
print("hours loaded:", len(hours), time.strftime("%m-%d %H:%M", time.localtime(hours[0])), "->", time.strftime("%m-%d %H:%M", time.localtime(hours[-1] + 3600)))

GOLD = {"Devouring Fragment": 500, "Reality Fragment": 500, "Decaying Fragment": 500, "Blazing Fragment": 500}
rows = []
for it, hs in px.items():
    both = [e for e in hs if C in hs[e] and D in hs[e] and e in div]
    if len(both) < 120:
        continue
    gaps = [(hs[e][D][1] * div[e] / hs[e][C][1] - 1) * 100 for e in both]
    cturn = st.mean(hs[e][C][0] * hs[e][C][1] / div[e] for e in both)   # div/h
    dturn = st.mean(hs[e][D][0] * hs[e][D][1] for e in both)
    cpx = st.mean(hs[e][C][1] for e in both[-24:])
    gs = sorted(gaps)
    # last 48h vs whole week
    g48 = st.mean(gaps[-48:])
    rows.append(dict(it=it, n=len(both), avg=st.mean(gaps), med=st.median(gaps), pos=100 * sum(g > 0 for g in gaps) / len(gaps),
                     p10=gs[len(gs) // 10], p90=gs[-len(gs) // 10], g48=g48, cturn=cturn, dturn=dturn, cpx=cpx,
                     cap=min(cturn, dturn) * st.median(gaps) / 100))
rows.sort(key=lambda r: -r["cap"])
print(f"\n{'item':40s} {'hrs':>4s} {'C px':>8s} {'gap med%':>8s} {'avg%':>6s} {'p10%':>6s} {'p90%':>6s} {'>0 hrs%':>7s} {'last48h%':>8s} {'C div/h':>8s} {'D div/h':>8s} {'pool div/h':>10s}")
for r in rows[:40]:
    print(f"{nm(r['it']):40s} {r['n']:4d} {r['cpx']:8.2f} {r['med']:8.1f} {r['avg']:6.1f} {r['p10']:6.1f} {r['p90']:6.1f} {r['pos']:7.0f} {r['g48']:8.1f} {r['cturn']:8.0f} {r['dturn']:8.0f} {r['cap']:10.1f}")

def find(s):
    for i in px:
        if (names.get(i) or {}).get("en") == s: return i
print()
dd = {}
for e in hours:
    if e in div: dd.setdefault(time.strftime("%m-%d", time.localtime(e)), []).append(div[e])
print("Divine daily avg (c): " + " | ".join(f"{k} {st.mean(v):.0f}" for k, v in dd.items()))
for s in ["Devouring Fragment", "Reality Fragment", "Decaying Fragment", "Blazing Fragment", "Valdo's Puzzle Box", "Stacked Deck", "Voidborn Reliquary Key", "The Black Barya", "Simulacrum"]:
    i = find(s)
    if not i: print(s, "not found"); continue
    hs = px[i]
    # price in div terms (C-market price / div rate) to remove divine drift; hour-of-day profile vs centered 24h mean
    es = [e for e in sorted(hs) if C in hs[e] and e in div]
    series = {e: hs[e][C][1] for e in es}
    prof = {}
    for k, e in enumerate(es):
        win = [series[x] for x in es[max(0, k - 12):k + 12]]
        if len(win) < 22: continue
        prof.setdefault(time.localtime(e).tm_hour, []).append((series[e] / st.mean(win) - 1) * 100)
    pm = {h: st.mean(v) for h, v in prof.items()}
    cons = {h: 100 * sum(x > 0 for x in v) / len(v) for h, v in prof.items()}
    days = {}
    for e in es:
        days.setdefault(time.strftime("%m-%d", time.localtime(e)), []).append(hs[e][C])
    print(f"\n{s}")
    print("  daily C px / C vol: " + " | ".join(f"{k} {sum(v*p for v,p in x)/sum(v for v,p in x):.1f}c/{sum(v for v,p in x)}" for k, x in days.items()))
    print("  hour-of-day dev% (UTC+8): " + " ".join(f"{h:02d}:{pm[h]:+.1f}" for h in sorted(pm)))
    print("  days above 24h mean (%):  " + " ".join(f"{h:02d}:{cons[h]:.0f}" for h in sorted(cons)))
    # daily min/max hour swing
    sw = [(max(p for v, p in x) / min(p for v, p in x) - 1) * 100 for x in days.values() if len(x) >= 20]
    print("  intraday (hourly-avg) max/min swing per full day %: " + " ".join(f"{x:.1f}" for x in sw))
