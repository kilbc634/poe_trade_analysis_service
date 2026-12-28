"""Controller: self-test of the lab scripts on a throwaway copy, with made-up files. Python 3.8+.

    python smoke_test.py

Copies this lab's _control\\ and tools\\ to a temp folder, fakes a PoB entry, and walks three units through
every phase: checklist, review waves with every end rule, report round (member / exit / coverage rescue),
both seminar rounds, revise and final check. Prints PASS/FAIL per check; exit code 1 if anything failed.
It touches nothing outside the temp folder.
"""
import io, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); SRC = os.path.dirname(HERE)
fails = []


def check(name, ok, detail=""):
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  <- " + detail) if (detail and not ok) else ""))
    if not ok:
        fails.append(name)


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    tmp = tempfile.mkdtemp(prefix="study_smoke_")
    lab = os.path.join(tmp, "lab"); ctl = os.path.join(lab, "_control")
    shutil.copytree(os.path.join(SRC, "_control"), ctl, ignore=shutil.ignore_patterns("*.json", "__pycache__", "PREMISE.md"))
    shutil.copytree(os.path.join(SRC, "tools"), os.path.join(lab, "tools"), ignore=shutil.ignore_patterns(".state", "__pycache__"))
    entry = os.path.join(tmp, "entry"); skills = os.path.join(tmp, "skills")
    os.makedirs(entry); os.makedirs(skills)
    with open(os.path.join(entry, "slot.py"), "w") as f:  # a fake slot list: two running, one hibernated
        f.write('print("ID  NAME  STATE  IDLE")\nprint("p1  a  running  1m")\nprint("p2  b  running  2m")\nprint("p3  c  hibernated  -")\n')

    def run(script, *args, ok=True):
        p = subprocess.run([sys.executable, os.path.join(ctl, script)] + list(args), capture_output=True, cwd=ctl)
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        if ok and p.returncode != 0:
            check("%s %s runs" % (script, " ".join(args)), False, out.strip()[-400:])
        return p.returncode, out

    def put(unit, rel, text):
        p = os.path.join(lab, "units", unit, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        io.open(p, "w", encoding="utf-8").write(text)

    def js(name):
        return json.load(io.open(os.path.join(ctl, name), encoding="utf-8"))

    U = ["alder", "birch", "cedar"]
    rc, out = run("setup.py", "--realm", "poe2", "--skills", skills, "--pob-entry", entry, "--units", ",".join(U), "--max-waves", "3")
    brief = io.open(os.path.join(lab, "units", "alder", "BRIEF.md"), encoding="utf-8").read()
    check("setup writes briefs with no stray placeholders", rc == 0 and "study-alder" in brief and "{" not in brief.replace("{}", ""))
    check("brief never mentions other researchers or bees", not any(w in brief for w in ("其他研究員", "審閱者", "研討", "退場")))
    rc, _ = run("setup.py", "--realm", "poe2", "--skills", skills, "--pob-entry", entry, "--units", "x1", ok=False)
    check("setup refuses a second run and numbered names", rc != 0)

    # --- review waves ---------------------------------------------------------------------------------------
    def wave(unit, counts, rejected, expect_over=None):
        rc, out = run("swarm.py", "open", unit)
        w = js("swarm.json")[unit]["wave"]; d = os.path.join("review", "wave%02d" % w)
        for k, n in counts.items():
            put(unit, os.path.join(d, "bee%d.md" % k), "".join("## [B%d-%d] issue\n- x\n\n" % (k, i) for i in range(1, n + 1)))
        rc, out = run("swarm.py", "collect", unit)
        resp = ""
        for k, n in counts.items():
            for i in range(1, n + 1):
                resp += "## [B%d-%d] %s\n- 為什麼：x\n\n" % (k, i, "駁回" if i <= rejected.get(k, 0) else "接受")
        put(unit, os.path.join(d, "response.md"), resp)
        rc, out = run("swarm.py", "close", unit)
        if expect_over is not None:
            check("%s wave %d: swarm over=%s" % (unit, w, expect_over), ("SWARM OVER" in out) == expect_over, out.strip()[-300:])
        return out

    rc, out = run("swarm.py", "open", "alder", ok=False)
    check("open is refused before the checklist pass", rc != 0)
    for u in U:
        run("swarm.py", "checklist", u)
    check("checklist copied into the workspace", os.path.isfile(os.path.join(lab, "units", "alder", "CHECKLIST.md")))
    rc, out = run("swarm.py", "open", "alder")
    b2 = io.open(os.path.join(lab, "units", "alder", "review", "wave01", "brief_b2.md"), encoding="utf-8").read()
    check("bee brief filled (slot name, role, issue format)", "bee-alder-w01-b2" in b2 and "[B2-1]" in b2 and "{" not in b2, b2[:200])
    check("three bees launched in wave 1", out.count("LAUNCH bee") == 3, out)
    rc, out = run("swarm.py", "collect", "alder", ok=False)
    check("collect waits for missing bee files", rc != 0)
    for k in (1, 2, 3):
        put("alder", "review/wave01/bee%d.md" % k, "".join("## [B%d-%d] t\n\n" % (k, i) for i in (1, 2, 3)))
    run("swarm.py", "collect", "alder")
    put("alder", "review/wave01/response.md", "## [B1-1] 接受\n## [B1-2] 駁回\n## [B1-3] 駁回\n## [B2-1] 接受\n## [B2-2] 接受\n")
    rc, out = run("swarm.py", "close", "alder", ok=False)
    check("close reports verdicts that are missing", rc != 0 and "B2-3" in out and "B3-1" in out, out[-300:])
    put("alder", "review/wave01/response.md", "## [B1-1] 接受\n## [B1-2] 駁回\n## [B1-3] 駁回\n" + "".join("## [B%d-%d]：**接受**\n" % (k, i) for k in (2, 3) for i in (1, 2, 3)))
    rc, out = run("swarm.py", "close", "alder")
    s = js("swarm.json")["alder"]
    check("2 of 3 rejected ends that bee type only", s["alive"] == [2, 3] and s["stage"] == "answered", json.dumps(s["ended"]))
    out = wave("alder", {2: 2, 3: 3}, {}, expect_over=True)
    check("fewer than 3 issues ends the type; 2 types ended ends the swarm", js("swarm.json")["alder"]["stage"] == "delivered")
    rc, out = run("swarm.py", "open", "alder", ok=False)
    check("no wave after the swarm is over", rc != 0)
    for _ in range(2):
        wave("birch", {1: 3, 2: 3, 3: 3}, {}, expect_over=False)
    wave("birch", {1: 3, 2: 3, 3: 3}, {}, expect_over=True)
    check("max waves ends the swarm", "max waves" in js("swarm.json")["birch"]["end_reason"])
    rc, out = run("seminar.py", "start", ok=False)
    check("seminar start waits for undelivered units", rc != 0 and "cedar" in out)
    wave("cedar", {1: 0, 2: 0, 3: 0}, {}, expect_over=True)
    io.open(os.path.join(ctl, "launches.json"), "w", encoding="utf-8").write(json.dumps({"birch": __import__("time").time() - 20}))
    p = subprocess.run([sys.executable, os.path.join(ctl, "agent.py"), "say", "alder", "x"], capture_output=True, cwd=ctl)
    o = (p.stdout + p.stderr).decode("utf-8", "replace")
    check("a second researcher cannot be started inside the launch gap", p.returncode == 3 and "WAIT 2" in o and not os.path.isdir(os.path.join(ctl, "run", "alder")), o[-300:])
    os.remove(os.path.join(ctl, "launches.json"))
    rc, out = run("swarm.py", "status")
    check("status counts running PoB slots", "running now: 2 / limit 12" in out, out[-200:])

    # --- report round ---------------------------------------------------------------------------------------
    # report order: longest total work time first; with no recorded times it falls back to delivery order
    for u, ms in (("alder", [60000]), ("birch", [200000, 100000]), ("cedar", [120000])):
        for i, m in enumerate(ms, 1):
            p = os.path.join(ctl, "run", u, "results", "turn_%03d.json" % i)
            os.makedirs(os.path.dirname(p), exist_ok=True); io.open(p, "w", encoding="utf-8").write(json.dumps({"duration_ms": m}))
    rc, out = run("seminar.py", "order")
    check("report order = longest work time first", [l.split()[1] for l in out.splitlines() if l.strip()[:1].isdigit()] == ["birch", "cedar", "alder"], out)
    shutil.rmtree(os.path.join(ctl, "run"))
    rc, out = run("seminar.py", "start")
    check("without recorded times the order falls back to delivery order", "alder -> birch -> cedar" in out, out)
    rc, out = run("seminar.py", "next")
    check("report message goes to the first one", "SEND alder" in out)
    put("alder", "seminar/findings.md", "## [F-alder-01] ring suffix\n- 做法：a\n- 理由：b\n\n## [F-alder-02] flask\n- 做法：c\n\n## 同有\n")
    rc, out = run("seminar.py", "publish", "alder")
    check("first reporter publishes 2 findings", "2 new" in out, out)
    run("seminar.py", "next")
    put("birch", "seminar/findings.md", "## [F-birch-01] jewel\n- 做法：x\n- 對照：[F-alder-02]，差別在\n\n## 同有\n\n- [F-alder-01]\n")
    rc, out = run("seminar.py", "publish", "birch")
    sm = js("seminar.json")
    check("同有 counts as sharing, 對照 does not", sm["holders"].get("F-alder-01") == ["birch"] and "F-alder-02" not in sm["holders"], json.dumps(sm["holders"]))
    run("seminar.py", "next")
    put("cedar", "seminar/findings.md", "沒有新的。\n\n## 同有\n- [F-alder-01]\n- [F-birch-01]\n")
    rc, out = run("seminar.py", "publish", "cedar")
    check("no new finding triggers the item-by-item check, not an exit", "SEND cedar" in out and "cedar" not in js("seminar.json")["reported"], out)
    put("cedar", "seminar/coverage.md", "| a | [F-alder-02] | 一樣 |\n")
    rc, out = run("seminar.py", "publish", "cedar")
    sm = js("seminar.json")
    check("still nothing new after the check -> exits", "cedar" in sm["exited"] and sm["holders"]["F-alder-02"] == ["cedar"], out)
    rc, out = run("seminar.py", "signal")
    check("signal lists new findings per reporter", "alder" in out and "EXITED" in out, out)
    idx = io.open(os.path.join(lab, "seminar", "findings", "INDEX.md"), encoding="utf-8").read()
    check("index lists findings and holders", "[F-birch-01]" in idx and "birch、cedar" in idx, idx)

    # --- seminar round 1 ------------------------------------------------------------------------------------
    rc, out = run("seminar.py", "picks")
    check("picks asked of members only", "SEND alder" in out and "SEND birch" in out and "cedar" not in out, out)
    put("alder", "seminar/picks.md", "- [F-birch-01] 想知道條件\n- [F-alder-01] 自己的不算\n")
    put("birch", "seminar/picks.md", "無\n")
    rc, out = run("seminar.py", "advance")
    check("one topic, proposal asked of its owner", "1 topic" in out and "SEND birch" in out and "SEND alder" not in out, out)
    rc, out = run("seminar.py", "advance", ok=False)
    check("advance waits for the proposal", rc != 0 and "T01_proposal.md" in out)
    put("birch", "seminar/T01_proposal.md", "提案內容")
    rc, out = run("seminar.py", "advance")
    check("position asked of the picker", "SEND alder" in out and "SEND birch" not in out, out)
    put("alder", "seminar/T01_position.md", "立場：對我不適用\n缺條件")
    rc, out = run("seminar.py", "advance")
    check("positions published together, rebuttal asked", os.path.isfile(os.path.join(lab, "seminar", "topics", "T01", "positions", "alder.md")) and "SEND birch" in out)
    put("birch", "seminar/T01_rebuttal.md", "答辯")
    rc, out = run("seminar.py", "advance")
    put("alder", "seminar/T01_final.md", "立場：我也適用\n被說服")
    rc, out = run("seminar.py", "advance")
    check("after the final positions the proposer is asked for a conclusion", "SEND birch" in out and "SEND alder" not in out, out)
    rc, out = run("seminar.py", "advance", ok=False)
    check("advance waits for the conclusion", rc != 0 and "T01_conclusion.md" in out, out)
    put("birch", "seminar/T01_conclusion.md", "結論：有條件成立\n\n- 做法：珠寶\n- 適用條件：要有插槽\n")
    rc, out = run("seminar.py", "advance")
    check("round 1 closes after the conclusion", "1 conclusion" in out and "newround" in out, out)
    led = io.open(os.path.join(lab, "seminar", "ledger.md"), encoding="utf-8").read()
    check("ledger shows stance change and undiscussed findings", "對我不適用" in led and "定稿：我也適用" in led and "[F-alder-01]" in led.split("未經研討的成果")[1], led)
    check("ledger leads each topic with the proposer's conclusion", "結論：有條件成立" in led and "要有插槽" in led and led.index("結論：有條件成立") < led.index("對我不適用"), led)
    idx = io.open(os.path.join(lab, "seminar", "findings", "INDEX.md"), encoding="utf-8").read()
    check("index marks the finding as settled by the seminar", "有條件成立（T01）" in [l for l in idx.splitlines() if "[F-birch-01]" in l][0], idx)

    # --- seminar round 2 ------------------------------------------------------------------------------------
    rc, out = run("seminar.py", "newround")
    put("alder", "seminar/new_proposals.md", "## [N-alder-1] 融合\n- 做法：x\n\n## [N-alder-2] b\n\n## [N-alder-3] too many\n")
    put("birch", "seminar/new_proposals.md", "無\n")
    rc, out = run("seminar.py", "advance")
    check("new proposals capped at 2, others asked for optional positions", "2 new proposal" in out and "SEND birch" in out and "SEND alder" not in out, out)
    put("birch", "seminar/N01_position.md", "立場：這是錯的\n依據")
    rc, out = run("seminar.py", "advance")
    check("round 2 goes on with only some positions", "1 position" in out and "SEND alder" in out, out)
    put("alder", "seminar/N01_rebuttal.md", "承認")
    run("seminar.py", "advance"); rc, out = run("seminar.py", "advance")
    check("round 2: conclusion asked only for the proposal that was answered", "SEND alder" in out and "N01" in io.open(
        sorted(os.path.join(lab, "units", "alder", "inbox", f) for f in os.listdir(os.path.join(lab, "units", "alder", "inbox")))[-1], encoding="utf-8").read()
        and "N02" not in io.open(sorted(os.path.join(lab, "units", "alder", "inbox", f) for f in os.listdir(os.path.join(lab, "units", "alder", "inbox")))[-1], encoding="utf-8").read(), out)
    put("alder", "seminar/N01_conclusion.md", "結論：不成立\n\n原本的做法不對。\n")
    rc, out = run("seminar.py", "advance")
    check("round 2 closes after the conclusion", "revise" in out, out)
    led = io.open(os.path.join(lab, "seminar", "ledger.md"), encoding="utf-8").read()
    check("ledger marks a proposal nobody answered", "## N02" in led and "未經研討" in led.split("## N02")[1].split("##")[0], led[-400:])
    check("ledger carries the round 2 conclusion", "結論：不成立" in led.split("## N01")[1].split("## N02")[0], led[-600:])
    rc, out = run("seminar.py", "revise")
    check("revise asked of members", out.count("SEND") == 2)
    rc, out = run("seminar.py", "finalcheck", ok=False)
    check("final check needs the compiled document", rc != 0)
    os.makedirs(os.path.join(lab, "final")); io.open(os.path.join(lab, "final", "build_anatomy.md"), "w", encoding="utf-8").write("x")
    rc, out = run("seminar.py", "finalcheck")
    check("final check asked of members", out.count("SEND") == 2)
    rc, out = run("status.py")
    check("status.py runs", rc == 0 and "== alder" in out, out[-300:])
    stray = [f for u in U for f in os.listdir(os.path.join(lab, "units", u, "inbox")) if "{" in io.open(os.path.join(lab, "units", u, "inbox", f), encoding="utf-8").read()]
    check("no message was sent with an unfilled placeholder", not stray, str(stray))

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("ALL PASS" if not fails else "%d FAILED: %s" % (len(fails), fails)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
