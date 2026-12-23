"""Controller: bookkeeping for the review waves ("swarm") of one researcher's document. Python 3.8+.

    python swarm.py checklist <unit>   researcher reported done for the first time -> hand it the checklist
    python swarm.py open <unit>        start the next wave: writes one brief per live bee type, prints what to launch
    python swarm.py collect <unit>     all bees of the wave returned -> count their issues, write the relay message
    python swarm.py close <unit>       researcher answered -> read the verdicts, apply the end rules
    python swarm.py status             every unit: stage, wave, live bee types, why a type ended

Three bee types: 1 = check what the document says, 2 = find what it leaves out, 3 = challenge what is unclear.
Each bee is told to bring exactly 3 issues. A type stops being sent when it brought fewer than 3, or when 2 of
its 3 issues were rejected. The swarm of a unit is over when 2 of the 3 types have stopped, or after
max_waves waves. The script decides this, not the controller, and nobody else is told the rules.
"""
import os, re, subprocess, sys, time
from common import base_values, inbox, load, need_unit, read, render, save, send, stamp, state, unit_dir, utf8, write

ISSUE = re.compile(r"(?m)^#{1,4}\s*\[B([123])-(\d+)\]")
VERDICT = re.compile(r"(?m)^#{1,4}\s*\[B([123])-(\d+)\][\s:：\-—*]*(接受|駁回)")


def wave_dir(unit, n):
    return unit_dir(unit, "review", "wave%02d" % n)


def running_slots(st):
    """Count PoB slots that are running right now (hibernated ones cost nothing). None if it cannot be read."""
    try:
        out = subprocess.run([sys.executable, os.path.join(st["pob_entry"], "slot.py"), "list"], capture_output=True,
                             timeout=60, cwd=st["pob_entry"]).stdout.decode("utf-8", "replace")
    except Exception:
        return None
    return sum(1 for line in out.splitlines()[1:] if re.search(r"\srunning(\s|$)", line))


def main():
    utf8()
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    force = "--force" in sys.argv
    if not args or args[0] not in ("checklist", "open", "collect", "close", "status"):
        sys.exit(__doc__)
    st = state(); sw = load("swarm.json")
    cmd = args[0]

    if cmd == "status":
        print("%-14s %-12s %4s  %-8s %s" % ("unit", "stage", "wave", "live", "ended types / delivered"))
        for u in st["units"]:
            r = sw[u]
            tail = "; ".join("bee%s: %s" % (k, v) for k, v in sorted(r["ended"].items()))
            if r.get("delivered_at"):
                tail = (tail + " | " if tail else "") + "delivered %s (%s)" % (stamp(r["delivered_at"]), r.get("end_reason", ""))
            print("%-14s %-12s %4d  %-8s %s" % (u, r["stage"], r["wave"], ",".join(map(str, r["alive"])) or "-", tail))
        n = running_slots(st)
        print("PoB slots running now: %s / limit %d" % ("?" if n is None else n, st["slot_limit"]))
        return

    if len(args) < 2:
        sys.exit("usage: python swarm.py %s <unit>" % cmd)
    unit = args[1]; need_unit(st, unit); r = sw[unit]
    v = base_values(st, unit)

    if cmd == "checklist":
        if r["stage"] != "researching" and not force:
            sys.exit("%s is at stage %r; the checklist goes out once, after the first completion report" % (unit, r["stage"]))
        write(unit_dir(unit, "CHECKLIST.md"), render("CHECKLIST.md", v))
        send(unit, inbox(unit, "checklist", render("MSG_CHECKLIST.md", v)))
        r["stage"] = "checklist"

    elif cmd == "open":
        if r["stage"] == "delivered":
            sys.exit("%s: the swarm is over (%s). Nothing more to send." % (unit, r.get("end_reason")))
        if r["stage"] not in ("checklist", "answered") and not force:
            sys.exit("%s is at stage %r; open a wave after the checklist pass or after the previous wave was closed" % (unit, r["stage"]))
        need = len(r["alive"]); n = running_slots(st)
        if n is not None and n + need > st["slot_limit"] and not force:
            sys.exit("HOLD: %d PoB slots are running and this wave needs %d (limit %d). Researchers come first: "
                     "wait and retry, or pass --force." % (n, need, st["slot_limit"]))
        r["wave"] += 1; w = r["wave"]
        d = wave_dir(unit, w); os.makedirs(d, exist_ok=True)
        prior = ("這是第一次審閱，之前沒有人提過問題。" if w == 1 else
                 "在你之前已經有人審閱過這份文件。之前提出的問題和作者的回應都在 `%s` 底下較早的 `wave` 資料夾裡"
                 "（`bee*.md` 是問題，`response.md` 是作者的回應）。**先全部讀完再開始。已經提過的問題不可以再提**，"
                 "換個說法也算重複；作者已經改好的地方如果改得不對，那是新的問題，可以提。" % unit_dir(unit, "review"))
        print("wave %02d for %s (PoB slots running now: %s / limit %d)" % (w, unit, "?" if n is None else n, st["slot_limit"]))
        for k in r["alive"]:
            vals = dict(v, K=k, WAVE="%02d" % w, WAVE_DIR=d, BEE_SLOT="bee-%s-w%02d-b%d" % (unit, w, k), PRIOR=prior,
                        ROLE=render("BEE_ROLE_%d.md" % k, v).strip())
            p = os.path.join(d, "brief_b%d.md" % k)
            write(p, render("BEE.md", vals))
            print("LAUNCH bee%d :: 請先完整閱讀 %s 再開始。" % (k, p))
        r["stage"] = "wave_open"; r["sent"] = list(r["alive"])

    elif cmd == "collect":
        if r["stage"] != "wave_open" and not force:
            sys.exit("%s has no open wave (stage %r)" % (unit, r["stage"]))
        w = r["wave"]; d = wave_dir(unit, w); counts = {}
        for k in r["sent"]:
            p = os.path.join(d, "bee%d.md" % k)
            if not os.path.isfile(p) and not force:
                sys.exit("missing %s: that bee has not delivered. Wait for it, relaunch it, or pass --force to count it as 0 issues." % p)
            counts[str(k)] = len(set(ISSUE.findall(read(p))))
        r["history"].append({"wave": w, "counts": counts, "rejected": {}, "at": time.time()})
        print("wave %02d issues: %s" % (w, ", ".join("bee%s=%d" % kv for kv in sorted(counts.items()))))
        if sum(counts.values()) == 0:
            print("no issues at all in this wave: nothing to relay. Run: python swarm.py close %s" % unit)
        else:
            send(unit, inbox(unit, "review_w%02d" % w, render("MSG_ISSUES.md", dict(v, WAVE_DIR=d))))
        r["stage"] = "relayed"

    elif cmd == "close":
        if r["stage"] != "relayed" and not force:
            sys.exit("%s: nothing relayed to close (stage %r)" % (unit, r["stage"]))
        w = r["wave"]; d = wave_dir(unit, w); h = r["history"][-1]
        verdicts = {(k, n): word for k, n, word in VERDICT.findall(read(os.path.join(d, "response.md")))}
        missing = []
        for k, cnt in sorted(h["counts"].items()):
            ids = sorted(set(n for kk, n in ISSUE.findall(read(os.path.join(d, "bee%s.md" % k))) if kk == k))
            missing += ["B%s-%s" % (k, n) for n in ids if (k, n) not in verdicts]
            h["rejected"][k] = sum(1 for n in ids if verdicts.get((k, n)) == "駁回")
        if missing and not force:
            sys.exit("response.md has no verdict line for: %s\nAsk the researcher to add them in the form "
                     "'## [B1-1] 接受' or '## [B1-1] 駁回' (or pass --force to count them as accepted)." % ", ".join(missing))
        for k, cnt in sorted(h["counts"].items()):
            if cnt < 3:
                r["ended"][k] = "wave %d: brought %d issue(s), fewer than 3" % (w, cnt)
            elif h["rejected"][k] >= 2:
                r["ended"][k] = "wave %d: %d of 3 rejected" % (w, h["rejected"][k])
        r["alive"] = [k for k in (1, 2, 3) if str(k) not in r["ended"]]
        print("wave %02d closed: %s" % (w, ", ".join("bee%s %d issues / %d rejected" % (k, h["counts"][k], h["rejected"][k]) for k in sorted(h["counts"]))))
        reason = None
        if len(r["ended"]) >= 2:
            reason = "2 of 3 bee types ended"
        elif w >= st["max_waves"]:
            reason = "reached max waves (%d)" % st["max_waves"]
        if reason:
            r.update(stage="delivered", delivered_at=time.time(), end_reason=reason)
            print("SWARM OVER for %s: %s. Its document counts as delivered (%s)." % (unit, reason, stamp()))
        else:
            r["stage"] = "answered"
            print("next wave will send bee types: %s  ->  python swarm.py open %s" % (r["alive"], unit))

    save("swarm.json", sw)


if __name__ == "__main__":
    main()
