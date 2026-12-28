"""Controller: run the discussion phase (report round, then the seminar) through files. Python 3.8+.

Report round, one researcher at a time. Order: whoever spent the most time working goes first (the sum of
the durations of the researcher's own turns so far; its reviewers' time is not counted). Researchers are
started minutes apart, so the order in which they finished says little.
    python seminar.py order              show the order `start` would use, with each researcher's work time
    python seminar.py start              fix the order (needs every unit delivered; --force to go without)
    python seminar.py next               write the report-round message for the next researcher
    python seminar.py publish <unit>     read what it wrote: publish its new findings, or (none new) ask for the
                                         item-by-item check, or (checked, still none) let it go
    python seminar.py drop <unit> --reason "..."   controller's own cut of a far-fetched repeat (be conservative)
    python seminar.py signal             new findings per reporter, in order: the complexity signal

Seminar, all remaining members at once, one step per call:
    python seminar.py picks              ask every member which findings of others it wants to discuss (max 5)
    python seminar.py advance            collect the step just finished, publish it, write the next step's messages
                                         (picks -> proposal -> position -> rebuttal -> final -> conclusion -> ledger)
    python seminar.py newround           ask for new proposals (max 2 each); then `advance` again through the steps
    python seminar.py revise             ask every member to revise its document
    python seminar.py finalcheck         ask every member to check the compiled document
    python seminar.py status

Members write in their own workspace (units\\<unit>\\seminar\\); this script copies each step to the public
area (<lab>\\seminar\\) only when everyone has handed in, so positions are written blind. The controller
never needs to read the content: it passes on the SEND lines and reads the counts printed here.
"""
import glob, json, os, re, shutil, sys, time
from common import HERE, LAB, base_values, inbox, load, need_unit, read, render, save, send, stamp, state, unit_dir, utf8, write

PUB = os.path.join(LAB, "seminar")
FIND = re.compile(r"(?m)^#{1,4}\s*\[(F-([a-z\-]+)-(\d+))\]\s*(.*)$")
NEWP = re.compile(r"(?m)^#{1,4}\s*\[(N-([a-z\-]+)-(\d+))\]\s*(.*)$")
REF = re.compile(r"\[(F-[a-z\-]+-\d+)\]")
STANCE = re.compile(r"(?m)^\W*立場\s*[:：]\s*(.+)$")
OUTCOME = re.compile(r"(?m)^\W*結論\s*[:：]\s*(.+)$")
MAX_PICKS, MAX_NEW = 5, 2


def blocks(text, pattern):
    """Split a file into {id: (title, body)} at the headings that match pattern."""
    out = {}; ms = list(pattern.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        nxt = re.search(r"(?m)^#{1,2}\s+(?!\[)", text[m.end():end])  # a plain heading ends the block
        body = text[m.end():m.end() + nxt.start()] if nxt else text[m.end():end]
        out[m.group(1)] = (m.group(4).strip(), body.strip())
    return out


def work_minutes(unit):
    """Time the researcher itself has worked so far: the durations of all its turns, in minutes."""
    total = 0
    for f in glob.glob(os.path.join(HERE, "run", unit, "results", "turn_*.json")):
        try:
            total += json.loads(read(f)).get("duration_ms") or 0
        except ValueError:
            pass
    return total / 60000.0


def report_order(st, sw):
    """Longest total work time first; equal (or unknown) times fall back to who delivered first."""
    done = [u for u in st["units"] if sw[u].get("delivered_at")]
    mins = {u: work_minutes(u) for u in done}
    return sorted(done, key=lambda u: (-round(mins[u], 2), sw[u]["delivered_at"])), mins


def members(sm):
    return [u for u in sm["order"] if u in sm["reported"] and u not in sm["exited"]]


def topic_dir(t):
    return os.path.join(PUB, "topics", t["id"])


def stance(path):
    m = STANCE.search(read(path))
    return m.group(1).strip() if m else ("(沒有寫立場)" if os.path.isfile(path) else None)


def conclusion(t):
    """(outcome, statement) the proposer wrote when a topic closed, or (None, "") when there is none yet."""
    text = read(os.path.join(topic_dir(t), "conclusion.md"))
    m = OUTCOME.search(text)
    if not m:
        return (None, "") if not text.strip() else ("（沒有寫結論類別）", text.strip())
    return m.group(1).strip(), (text[:m.start()] + text[m.end():]).strip()


def write_index(sm):
    lines = ["# 已報告的成果索引", "", "編號｜提出者｜標題｜同樣具備（相同理由）｜研討後的結論", "",
             "最後一欄有內容的成果，**以研討後的結論為準**，原本的說法可能已經被修正或收回；結論全文在 `ledger.md`。", ""]
    closed = {}
    for t in sm.get("topics", []):
        out, _ = conclusion(t)
        if t.get("finding") and out:
            closed[t["finding"]] = "%s（%s）" % (out, t["id"])
    for fid, f in sm["findings"].items():
        if f.get("dropped"):
            continue
        lines.append("- [%s]｜%s｜%s｜%s｜%s" % (fid, f["unit"], f["title"], "、".join(sm["holders"].get(fid, [])) or "—", closed.get(fid, "—")))
    lines += ["", "全文在同一個資料夾的各檔案裡，依報告順序編號。"]
    write(os.path.join(PUB, "findings", "INDEX.md"), "\n".join(lines) + "\n")


def write_ledger(sm):
    L = ["# 研討紀錄", "", "每個議題先列**結論**（提出者在議題結束時寫的定稿說法，取代原本的說法），再列參與者的立場。",
         "提案、表態、答辯的全文在 `topics\\<議題>\\`。", ""]
    discussed = set()
    for t in sm["topics"]:
        d = topic_dir(t); discussed.add(t.get("finding"))
        L += ["## %s　%s" % (t["id"], t["title"]), "", "- 來源：%s｜提出者：%s" % (t.get("finding") or "新提案 " + t["ref"], t["owner"])]
        out, statement = conclusion(t)
        if out:
            L += ["- **結論：%s**" % out, ""] + ["  " + x for x in statement.splitlines()] + [""]
        got = False
        for u in t["participants"]:
            first = stance(os.path.join(d, "positions", u + ".md"))
            if first is None:
                continue
            got = True
            last = stance(os.path.join(d, "final", u + ".md"))
            L.append("- %s：%s%s" % (u, first, "　→　定稿：" + last if last else "　（定稿未改）"))
        if not got:
            L.append("- **未經研討**：沒有人表態")
        elif not out:
            L.append("- 結論：（提出者還沒有寫）")
        L.append("")
    rest = [(fid, f) for fid, f in sm["findings"].items() if fid not in discussed and not f.get("dropped")]
    L += ["## 未經研討的成果", "", "以下成果沒有被選為議題，只有提出者單方面的說法：", ""]
    L += ["- [%s] %s（%s）" % (fid, f["title"], f["unit"]) for fid, f in rest] or ["- （無）"]
    write(os.path.join(PUB, "ledger.md"), "\n".join(L) + "\n")


def msg_all(st, units, kind, template, extra):
    for u in units:
        vals = dict(base_values(st, u), PUB=PUB, **(extra(u) if callable(extra) else extra))
        send(u, inbox(u, kind, render(template, vals)))


def topic_list(ts, with_dir=True):
    return "\n".join("- **%s**　%s%s" % (t["id"], t["title"], "　（`%s`）" % topic_dir(t) if with_dir else "") for t in ts)


def main():
    utf8()
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    force = "--force" in sys.argv
    cmds = ("order", "start", "next", "publish", "drop", "signal", "picks", "advance", "newround", "revise", "finalcheck", "status")
    if not args or args[0] not in cmds:
        sys.exit(__doc__)
    cmd = args[0]; st = state(); sw = load("swarm.json")
    sm = load("seminar.json")
    if cmd == "order":
        order, mins = report_order(st, sw)
        for i, u in enumerate(order, 1):
            print("  %2d. %-14s worked %6.1f min" % (i, u, mins[u]))
        late = [u for u in st["units"] if not sw[u].get("delivered_at")]
        if late:
            print("not delivered yet (not in the order): %s" % ", ".join(late))
        return
    if cmd != "start" and not sm:
        sys.exit("run `python seminar.py start` first")

    if cmd == "start":
        if sm and not force:
            sys.exit("the discussion phase already started (order: %s)" % ", ".join(sm["order"]))
        late = [u for u in st["units"] if not sw[u].get("delivered_at")]
        if late and not force:
            sys.exit("not delivered yet: %s. Wait for their swarms to end, or pass --force to go without them." % ", ".join(late))
        order, mins = report_order(st, sw)
        sm = {"order": order, "work_minutes": {u: round(mins[u], 1) for u in order}, "reported": [], "exited": {}, "findings": {}, "holders": {}, "new_counts": {},
              "awaiting_coverage": [], "stage": "report", "round": 1, "topics": []}
        os.makedirs(os.path.join(PUB, "findings"), exist_ok=True)
        write_index(sm)
        print("report order (longest work time first): %s" % " -> ".join(order))
        print("work time in minutes: %s" % ", ".join("%s %.1f" % (u, mins[u]) for u in order))

    elif cmd == "next":
        todo = [u for u in sm["order"] if u not in sm["reported"]]
        if not todo:
            sys.exit("everyone has reported. Next: python seminar.py signal ; python seminar.py picks")
        u = todo[0]
        send(u, inbox(u, "report_round", render("MSG_REPORT.md", dict(base_values(st, u), PUB=PUB))))

    elif cmd == "publish":
        if len(args) < 2:
            sys.exit("usage: python seminar.py publish <unit>")
        u = args[1]; need_unit(st, u)
        if u in sm["reported"] and not force:
            sys.exit("%s already reported" % u)
        f_path, c_path = unit_dir(u, "seminar", "findings.md"), unit_dir(u, "seminar", "coverage.md")
        text = read(f_path) + "\n\n" + read(c_path)
        if not read(f_path).strip():
            sys.exit("%s has not written %s yet" % (u, f_path))
        new = {fid: b for fid, b in blocks(text, FIND).items() if FIND.search("## [%s]" % fid).group(2) == u}
        clash = [fid for fid in new if fid in sm["findings"]]
        foreign = sorted(set(m.group(1) for m in FIND.finditer(text)) - set(new))
        if clash or foreign:
            sys.exit("bad finding ids from %s (must be [F-%s-NN], unused): %s" % (u, u, clash + foreign))
        # "also has it, for the same reason": the 同有 section of findings.md, and every row of the coverage table.
        # A reference elsewhere (對照：[F-x-03]) marks a DIFFERENT reason and must not count as sharing.
        also = re.search(r"(?ms)^#{1,4}[^\n]*同有[^\n]*\n(.*?)(?=^#{1,4}\s|\Z)", read(f_path))
        shared = sorted(set(REF.findall((also.group(1) if also else "") + read(c_path))) & set(sm["findings"]))
        if not new and u not in sm["awaiting_coverage"]:
            sm["awaiting_coverage"].append(u)
            send(u, inbox(u, "coverage", render("MSG_COVERAGE.md", dict(base_values(st, u), PUB=PUB))))
            print("%s listed no new finding. Sent the item-by-item check; publish again when it answers." % u)
        else:
            n = len(sm["reported"]) + 1
            for fid in shared:
                sm["holders"].setdefault(fid, [])
                if u not in sm["holders"][fid]:
                    sm["holders"][fid].append(u)
            sm["reported"].append(u); sm["new_counts"][u] = len(new)
            if new:
                dest = os.path.join(PUB, "findings", "%02d_%s.md" % (n, u))
                write(dest, text.strip() + "\n")
                for fid, (title, _) in new.items():
                    sm["findings"][fid] = {"unit": u, "title": title, "file": dest}
                print("%s: %d new finding(s) published, shares %d earlier one(s). It stays as a seminar member." % (u, len(new), len(shared)))
            else:
                sm["exited"][u] = "no new finding (item-by-item check done, %d items matched)" % len(shared)
                send(u, inbox(u, "dismiss", render("MSG_DISMISS.md", base_values(st, u))))
                print("%s: no new finding after the item-by-item check -> leaves here." % u)
            write_index(sm)

    elif cmd == "drop":
        if len(args) < 2 or "--reason" not in sys.argv:
            sys.exit('usage: python seminar.py drop <unit> --reason "..."')
        u = args[1]; need_unit(st, u)
        reason = sys.argv[sys.argv.index("--reason") + 1]
        for f in sm["findings"].values():
            if f["unit"] == u:
                f["dropped"] = True
        sm["exited"][u] = "dropped by the controller: " + reason
        if u not in sm["reported"]:
            sm["reported"].append(u)
        sm["new_counts"][u] = 0
        send(u, inbox(u, "dismiss", render("MSG_DISMISS.md", base_values(st, u))))
        write_index(sm)

    elif cmd in ("signal", "status"):
        print("report round (in order):")
        for i, u in enumerate(sm["order"], 1):
            if u in sm["reported"]:
                tag = "EXITED: " + sm["exited"][u] if u in sm["exited"] else "member"
                print("  %2d. %-14s new findings %3d   %s" % (i, u, sm["new_counts"].get(u, 0), tag))
            else:
                print("  %2d. %-14s (not reported yet)" % (i, u))
        print("findings so far: %d | members: %s" % (sum(1 for f in sm["findings"].values() if not f.get("dropped")), ", ".join(members(sm)) or "-"))
        if cmd == "status":
            print("seminar stage: %s (round %d), topics: %d" % (sm["stage"], sm["round"], len(sm["topics"])))
        return

    elif cmd == "picks":
        if len(sm["reported"]) < len(sm["order"]) and not force:
            sys.exit("the report round is not finished")
        if sm["stage"] != "report" and not force:
            sys.exit("picks were already asked for (stage %r)" % sm["stage"])
        msg_all(st, members(sm), "picks", "MSG_PICKS.md", {"MAX_PICKS": MAX_PICKS})
        sm["stage"] = "picks"

    elif cmd == "newround":
        if sm["stage"] != "round_done" and not force:
            sys.exit("finish the first round first (stage %r)" % sm["stage"])
        msg_all(st, members(sm), "new_proposals", "MSG_NEW.md", {"MAX_NEW": MAX_NEW})
        sm["stage"] = "new_proposals"; sm["round"] = 2

    elif cmd == "advance":
        mem = members(sm); stage = sm["stage"]; rnd = sm["round"]
        live = [t for t in sm["topics"] if t["round"] == rnd]
        owners = sorted(set(t["owner"] for t in live))

        def owned(u): return [t for t in live if t["owner"] == u]
        def joined(u): return [t for t in live if u in t["participants"]]
        def stop(missing):
            if missing and not force:
                sys.exit("still missing (wait, remind them, or pass --force to go on without):\n  " + "\n  ".join(missing))

        if stage == "picks":
            stop([unit_dir(u, "seminar", "picks.md") for u in mem if not os.path.isfile(unit_dir(u, "seminar", "picks.md"))])
            chosen = {}
            for u in mem:
                seen = []
                for line in read(unit_dir(u, "seminar", "picks.md")).splitlines():
                    m = REF.search(line)
                    f = m and sm["findings"].get(m.group(1))
                    if not f or f.get("dropped") or f["unit"] == u or f["unit"] not in mem or m.group(1) in seen:
                        continue
                    if len(seen) >= MAX_PICKS:
                        print("note: %s picked more than %d; the extra ones are ignored" % (u, MAX_PICKS)); break
                    seen.append(m.group(1))
                    chosen.setdefault(m.group(1), []).append((u, line[m.end():].strip(" 　:：-—")))
            for i, fid in enumerate(sorted(chosen), 1):
                f = sm["findings"][fid]
                t = {"id": "T%02d" % i, "round": 1, "finding": fid, "ref": fid, "title": f["title"], "owner": f["unit"],
                     "participants": [u for u, _ in chosen[fid]]}
                sm["topics"].append(t)
                body = blocks(read(f["file"]), FIND).get(fid, (f["title"], ""))[1]
                write(os.path.join(topic_dir(t), "topic.md"), "# %s　[%s] %s\n\n提出者：%s\n\n## 原本的成果\n\n%s\n\n## 想討論的人與他們的問題\n\n%s\n" % (
                    t["id"], fid, f["title"], f["unit"], body, "\n".join("- %s：%s" % (u, q or "（沒有寫）") for u, q in chosen[fid])))
            live = [t for t in sm["topics"] if t["round"] == 1]
            print("%d topic(s) from %d member(s)' picks" % (len(live), len(mem)))
            if not live:
                sm["stage"] = "round_done"; write_ledger(sm)
                print("nobody picked anything. Next: python seminar.py newround")
            else:
                for u in sorted(set(t["owner"] for t in live)):
                    send(u, inbox(u, "proposal", render("MSG_PROPOSAL.md", dict(base_values(st, u), PUB=PUB, TOPICS=topic_list([t for t in live if t["owner"] == u])))))
                sm["stage"] = "proposal"

        elif stage == "new_proposals":
            stop([unit_dir(u, "seminar", "new_proposals.md") for u in mem if not os.path.isfile(unit_dir(u, "seminar", "new_proposals.md"))])
            i = 0
            for u in mem:
                mine = [(nid, b) for nid, b in blocks(read(unit_dir(u, "seminar", "new_proposals.md")), NEWP).items() if NEWP.search("## [%s]" % nid).group(2) == u]
                for nid, (title, body) in mine[:MAX_NEW]:
                    i += 1
                    t = {"id": "N%02d" % i, "round": 2, "finding": None, "ref": nid, "title": title, "owner": u,
                         "participants": [m for m in mem if m != u]}
                    sm["topics"].append(t)
                    write(os.path.join(topic_dir(t), "proposal.md"), "# %s　[%s] %s\n\n提出者：%s\n\n%s\n" % (t["id"], nid, title, u, body))
            live = [t for t in sm["topics"] if t["round"] == 2]
            print("%d new proposal(s)" % len(live))
            if not live:
                sm["stage"] = "done"; write_ledger(sm)
                print("no new proposals. Next: python seminar.py revise")
            else:
                for u in mem:
                    ts = [t for t in live if u in t["participants"]]
                    if ts:
                        send(u, inbox(u, "position", render("MSG_POSITION.md", dict(base_values(st, u), PUB=PUB, TOPICS=topic_list(ts),
                             OPTIONAL="這一輪是新提案，**挑你有興趣的表態就好**，沒有興趣的可以不寫。"))))
                sm["stage"] = "position"

        elif stage == "proposal":
            stop([unit_dir(t["owner"], "seminar", t["id"] + "_proposal.md") for t in live
                  if not os.path.isfile(unit_dir(t["owner"], "seminar", t["id"] + "_proposal.md"))])
            for t in live:
                src = unit_dir(t["owner"], "seminar", t["id"] + "_proposal.md")
                if os.path.isfile(src):
                    os.makedirs(topic_dir(t), exist_ok=True); shutil.copyfile(src, os.path.join(topic_dir(t), "proposal.md"))
            for u in mem:
                if joined(u):
                    send(u, inbox(u, "position", render("MSG_POSITION.md", dict(base_values(st, u), PUB=PUB, TOPICS=topic_list(joined(u)),
                         OPTIONAL="以下每個議題都是你自己選的，**每個都要表態**。"))))
            sm["stage"] = "position"

        elif stage == "position":
            if rnd == 1:
                stop([unit_dir(u, "seminar", t["id"] + "_position.md") for t in live for u in t["participants"]
                      if not os.path.isfile(unit_dir(u, "seminar", t["id"] + "_position.md"))])
            n = 0
            for t in live:
                for u in t["participants"]:
                    src = unit_dir(u, "seminar", t["id"] + "_position.md")
                    if os.path.isfile(src):
                        os.makedirs(os.path.join(topic_dir(t), "positions"), exist_ok=True)
                        shutil.copyfile(src, os.path.join(topic_dir(t), "positions", u + ".md")); n += 1
            print("%d position(s) published" % n)
            for u in owners:
                ts = [t for t in owned(u) if os.path.isdir(os.path.join(topic_dir(t), "positions"))]
                if ts:
                    send(u, inbox(u, "rebuttal", render("MSG_REBUTTAL.md", dict(base_values(st, u), PUB=PUB, TOPICS=topic_list(ts)))))
            sm["stage"] = "rebuttal"

        elif stage == "rebuttal":
            need = [t for t in live if os.path.isdir(os.path.join(topic_dir(t), "positions"))]
            stop([unit_dir(t["owner"], "seminar", t["id"] + "_rebuttal.md") for t in need
                  if not os.path.isfile(unit_dir(t["owner"], "seminar", t["id"] + "_rebuttal.md"))])
            for t in need:
                src = unit_dir(t["owner"], "seminar", t["id"] + "_rebuttal.md")
                if os.path.isfile(src):
                    shutil.copyfile(src, os.path.join(topic_dir(t), "rebuttal.md"))
            for u in mem:
                ts = [t for t in joined(u) if os.path.isfile(os.path.join(topic_dir(t), "positions", u + ".md"))]
                if ts:
                    send(u, inbox(u, "final_position", render("MSG_FINAL.md", dict(base_values(st, u), PUB=PUB, TOPICS=topic_list(ts)))))
            sm["stage"] = "final"

        elif stage == "final":
            n = 0
            for t in live:
                for u in t["participants"]:
                    src = unit_dir(u, "seminar", t["id"] + "_final.md")
                    if os.path.isfile(src):
                        os.makedirs(os.path.join(topic_dir(t), "final"), exist_ok=True)
                        shutil.copyfile(src, os.path.join(topic_dir(t), "final", u + ".md")); n += 1
            print("%d final position(s) recorded" % n)
            # Last step of a topic: its proposer writes what the finding should now say. Without it the
            # outcome lives only in the rebuttal text and everybody downstream keeps reading the old claim.
            need = [t for t in live if os.path.isdir(os.path.join(topic_dir(t), "positions"))]
            for u in sorted(set(t["owner"] for t in need)):
                ts = [t for t in need if t["owner"] == u]
                send(u, inbox(u, "conclusion", render("MSG_CONCLUSION.md", dict(base_values(st, u), PUB=PUB, TOPICS=topic_list(ts)))))
            if need:
                sm["stage"] = "conclusion"
            else:
                write_ledger(sm); write_index(sm)
                sm["stage"] = "round_done" if rnd == 1 else "done"
                print("nothing was discussed in this round. next: python seminar.py %s" % ("newround" if rnd == 1 else "revise"))

        elif stage == "conclusion":
            need = [t for t in live if os.path.isdir(os.path.join(topic_dir(t), "positions"))]
            stop([unit_dir(t["owner"], "seminar", t["id"] + "_conclusion.md") for t in need
                  if not os.path.isfile(unit_dir(t["owner"], "seminar", t["id"] + "_conclusion.md"))])
            n = 0
            for t in need:
                src = unit_dir(t["owner"], "seminar", t["id"] + "_conclusion.md")
                if os.path.isfile(src):
                    shutil.copyfile(src, os.path.join(topic_dir(t), "conclusion.md")); n += 1
                    if not OUTCOME.search(read(src)):
                        print("note: %s has no '結論：' line; ask %s to add one, or leave it" % (src, t["owner"]))
            write_ledger(sm); write_index(sm)
            print("%d conclusion(s) recorded; ledger written to %s" % (n, os.path.join(PUB, "ledger.md")))
            if rnd == 1:
                sm["stage"] = "round_done"; print("next: python seminar.py newround")
            else:
                sm["stage"] = "done"; print("next: python seminar.py revise")
        else:
            sys.exit("nothing to advance at stage %r" % stage)

    elif cmd == "revise":
        if sm["stage"] != "done" and not force:
            sys.exit("the seminar is not finished (stage %r)" % sm["stage"])
        write_ledger(sm)
        msg_all(st, members(sm), "revise", "MSG_REVISE.md", {})
        sm["stage"] = "revise"

    elif cmd == "finalcheck":
        doc = os.path.join(LAB, "final", "build_anatomy.md")
        if not read(doc).strip():
            sys.exit("write the compiled document first: %s" % doc)
        msg_all(st, members(sm), "final_check", "MSG_FINAL_CHECK.md", {"FINAL_DOC": doc})
        sm["stage"] = "final_check"

    save("seminar.json", sm)


if __name__ == "__main__":
    main()
