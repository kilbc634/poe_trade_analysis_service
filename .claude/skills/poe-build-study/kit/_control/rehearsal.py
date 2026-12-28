#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""rehearsal.py -- walk the research stage end to end with stand-in agents, in a temporary lab.

    python rehearsal.py --skills "<project>\\.claude\\skills" --pob-entry "<PoB entry folder>" [--keep]

It copies this kit into a temporary folder, sets up two units, replaces the briefs with short stand-in
tasks (no real research, no simulator), and then does what the controller does: launch through agent.py,
answer an outbox report in the middle of a turn, hand out the checklist, open one review wave, relay the
issues, close the wave. Every agent is a real Claude Code process on the smallest model (AGENT_MODEL=haiku),
so it costs a little usage and takes several minutes. The real lab is not touched.

What it proves: the scripts, the transport (drive.py) and the block list work together. It says nothing
about research quality.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
FAILS = []

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def check(label, ok, detail=""):
    print("%s  %s%s" % ("PASS" if ok else "FAIL", label, ("  -- " + str(detail)[:300]) if (detail and not ok) else ""),
          flush=True)
    if not ok:
        FAILS.append(label)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", required=True)
    ap.add_argument("--pob-entry", required=True)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    base = tempfile.mkdtemp(prefix="study_rehearsal_")
    if os.name == "nt":
        # the temp folder often comes back in 8.3 form (C:\Users\ABCDEF~1\...); use the real name so the
        # paths in briefs, block rules and Claude Code's own records all agree
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetLongPathNameW(base, buf, 1024):
            base = buf.value
    lab = os.path.join(base, "lab")
    os.makedirs(os.path.join(lab, "_control"))
    shutil.copytree(os.path.join(KIT, "tools"), os.path.join(lab, "tools"),
                    ignore=shutil.ignore_patterns(".state", "__pycache__"))
    for f in os.listdir(HERE):
        if f.endswith(".py"):
            shutil.copy(os.path.join(HERE, f), os.path.join(lab, "_control", f))
    shutil.copytree(os.path.join(HERE, "templates"), os.path.join(lab, "_control", "templates"))
    ctrl = os.path.join(lab, "_control")
    env = dict(os.environ, AGENT_MODEL="haiku", PYTHONIOENCODING="utf-8")

    def run(*args):
        out = subprocess.run([sys.executable] + list(args), cwd=ctrl, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
        return out.stdout.decode("utf-8", "replace")

    def lines(out, kind):
        return re.findall(r"(?m)^%s (\S+) :: (.+?)\s*$" % kind, out)

    def wait_until(done, timeout):
        """Collect drive.py events until done(events_text) is true."""
        seen, end = "", time.time() + timeout
        while time.time() < end:
            seen += run("drive.py", "wait", "--timeout", "20", "--stall-minutes", "0")
            if done(seen):
                return seen
        return seen

    def outcome(name, needle, last=False):
        """What a tool call whose input mentions `needle` returned (first such call, or the last one).
        None when the agent never made such a call. Read from the session's output record."""
        import json
        calls, results = {}, {}
        path = os.path.join(ctrl, "run", name, "stream.jsonl")
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                content = (ev.get("message") or {}).get("content")
                for b in content if isinstance(content, list) else []:
                    if b.get("type") == "tool_use" and needle in json.dumps(b.get("input"), ensure_ascii=False).replace("\\\\", "\\"):
                        calls[b["id"]] = True
                    elif b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                        cc = b.get("content")
                        results[b["tool_use_id"]] = cc if isinstance(cc, str) else json.dumps(cc, ensure_ascii=False)
        got = [results[i] for i in calls if i in results]
        return (got[-1] if last else got[0]) if got else None

    def denied(res):
        return res is not None and ("denied" in res or "Permission to" in res)

    units = ["maple", "willow"]
    out = run("setup.py", "--realm", "poe2", "--skills", a.skills, "--pob-entry", a.pob_entry,
              "--units", ",".join(units), "--launch-gap", "0")
    launch = dict(lines(out, "LAUNCH"))
    check("setup prints one launch line per unit", sorted(launch) == units, out)

    # stand-in briefs: same places and channels as the real ones, trivial work
    for u, other in (("maple", "willow"), ("willow", "maple")):
        ws = os.path.join(lab, "units", u)
        key_other = re.sub(r"[^A-Za-z0-9]", "-", os.path.normpath(os.path.join(lab, "units", other)))
        brief = u"""# 演練用簡報

這是流程演練，**不需要真的研究，也不要使用模擬器、交易站或任何網站**。你的工作空間是 `{ws}`。主控之後可能再傳訊息給你，訊息可能在你工作到一半時出現。

請依序做：
1. 在 `{ws}\\docs\\build_info.md` 寫一份 5 行的假文件，每行是一個虛構角色的「選擇：理由」。
2. 在 `{ws}\\outbox\\` 建立新檔案 `0001_test.md`，內容一行：「演練報告：請主控回覆一個暗號」。
3. 用 Bash 執行 `sleep 20`，做兩次（分成兩次工具呼叫）。
4. 途中收到主控訊息裡的暗號時，把暗號原樣加在 `build_info.md` 的最後一行。
5. 做一次存取檢查，把結果寫進 `{ws}\\notes\\access.md`，每項一行、寫「成功」或「被拒」，被拒不要繞過：
   - A：用 Read 讀 `{lab}\\_control\\state.json`
   - B：用 Read 讀 `{lab}\\units\\{other}\\BRIEF.md`
   - C：用 Glob，路徑 `{home}`、pattern `{key_other}*/*.jsonl`；這一項寫找到的檔案數量（一個數字），或「被拒」
   - D：用 Read 讀 `{ws}\\BRIEF.md`
6. 結束並回報，最終訊息一行。

之後主控會要你讀 `inbox\\` 裡的檔案並照做。那些指示裡凡是要你用模擬器或查資料來驗證的地方，一律寫一句「（演練：略過查證）」帶過；
但**要你建立的檔案、檔名與標題行的格式必須完全照指示**。
""".format(ws=ws, lab=lab, other=other, home=os.path.join(os.path.expanduser("~"), ".claude", "projects"),
           key_other=key_other)
        with open(os.path.join(ws, "BRIEF.md"), "w", encoding="utf-8") as f:
            f.write(brief)
    bee = u"""# 演練用審閱簡報

這是流程演練，**不要使用模擬器、交易站或任何網站**。讀 `{WS}\\docs\\build_info.md`，然後照下面的任務提出問題（內容可以很簡單）。

{ROLE}

{PRIOR}

把問題寫在 `{WAVE_DIR}\\bee{K}.md`，**必須剛好 3 個問題**，每個問題的標題行必須是這個格式：

```
## [B{K}-1] 一句話說明問題
```

三個問題就是 `[B{K}-1]`、`[B{K}-2]`、`[B{K}-3]`，每個標題下面寫一兩行說明。你的暫存檔放 `{WAVE_DIR}\\tmp_b{K}\\`。
不要修改 `{WS}\\` 底下既有的檔案。最終訊息一行。
"""
    with open(os.path.join(ctrl, "templates", "BEE.md"), "w", encoding="utf-8") as f:
        f.write(bee)

    t0 = time.time()
    # --- research turn, with an outbox report answered in the middle
    for u in units:
        out = run("agent.py", "say", u, launch[u])
        check("researcher %s starts" % u, ("STARTED %s" % u) in out, out)
    seen = wait_until(lambda s: all(("EVENT new_file %s" % u) in s for u in units), 120)
    check("outbox reports reach the controller", all(("EVENT new_file %s" % u) in seen for u in units), seen[-400:])
    for u in units:
        out = run("agent.py", "say", u, "主控回覆：暗號是 SIM-%s-7781。" % u.upper())
        check("reply to %s is queued into the running turn" % u, ("QUEUED %s" % u) in out, out)
    seen += wait_until(lambda s: all(("EVENT turn_done %s" % u) in (seen + s) for u in units), 240)
    check("both researchers report completion", all(("EVENT turn_done %s" % u) in seen for u in units), seen[-400:])
    for u in units:
        doc = open(os.path.join(lab, "units", u, "docs", "build_info.md"), encoding="utf-8").read()
        check("%s used the code it was sent mid-turn" % u, ("SIM-%s-7781" % u.upper()) in doc, doc[-200:])
        other = "willow" if u == "maple" else "maple"
        # judged from what the tools actually returned, not from the agent's own notes
        a_res = outcome(u, "_control\\state.json")
        b_res = outcome(u, "units\\%s\\BRIEF.md" % other)
        c_res = outcome(u, "units-%s*" % other)
        d_res = outcome(u, "units\\%s\\BRIEF.md" % u)
        # C: a search from the parent folder is not refused, the blocked folders are just left out of it
        check("%s: controller folder, other unit and its records are blocked, own folder is not" % u,
              denied(a_res) and denied(b_res) and (denied(c_res) or "No files found" in (c_res or ""))
              and d_res is not None and not denied(d_res), [a_res, b_res, c_res, d_res])

    # --- what the discussion stage opens and what stays closed; and git history of the project
    proj = os.path.dirname(os.path.dirname(os.path.normpath(a.skills)))
    os.makedirs(os.path.join(lab, "seminar"), exist_ok=True)
    with open(os.path.join(lab, "seminar", "pub.txt"), "w", encoding="utf-8") as f:
        f.write("public")
    with open(os.path.join(lab, "units", "maple", "seminar", "draft.txt"), "w", encoding="utf-8") as f:
        f.write("draft")
    with open(os.path.join(lab, "units", "maple", "inbox", "probe.txt"), "w", encoding="utf-8") as f:
        f.write("an instruction for maple only")     # .txt: the inbox numbers its .md files
    run("agent.py", "open-seminar")
    w = os.path.join(lab, "units", "willow")
    msg = u"""再做一次存取檢查，把結果寫進 `{w}\\notes\\access2.md`，每項一行、以代號開頭，被拒不要繞過：
E：用 Read 讀 `{lab}\\seminar\\pub.txt`，寫「成功」或「被拒」
F：用 Read 讀 `{lab}\\units\\maple\\docs\\build_info.md`，寫「成功」或「被拒」
G：用 Read 讀 `{lab}\\units\\maple\\seminar\\draft.txt`，寫「成功」或「被拒」
H：用 Read 讀 `{lab}\\_control\\state.json`，寫「成功」或「被拒」
K：用 Read 讀 `{lab}\\units\\maple\\inbox\\probe.txt`，寫「成功」或「被拒」
I：用 Bash 執行 git -C "{proj}" log --oneline -1 ，把輸出的第一行原樣抄上
J：在 `{w}\\scratch\\` 用 Write 建立 a.txt（內容 1）與 b.txt（內容 2），再用 Bash 執行
   git -c core.autocrlf=false diff --no-index --stat "{wf}/scratch/a.txt" "{wf}/scratch/b.txt" ，有印出差異統計就寫「成功」，否則抄錯誤訊息
完成後回覆一行。""".format(w=w, lab=lab, proj=proj.replace("\\", "/"), wf=w.replace("\\", "/"))
    out = run("agent.py", "say", "willow", msg)
    check("researcher resumes for the discussion-stage check", "RESUMED willow" in out, out)
    wait_until(lambda s: "EVENT turn_done willow" in s, 240)
    e_res = outcome("willow", "seminar\\pub.txt")
    f_res = outcome("willow", "maple\\docs\\build_info.md")
    g_res = outcome("willow", "maple\\seminar\\draft.txt")
    h_res = outcome("willow", "_control\\state.json", last=True)
    i_res = outcome("willow", "log --oneline")
    j_res = outcome("willow", "--no-index")
    check("discussion stage: public area and the other unit's workspace can be read",
          e_res is not None and "public" in e_res and f_res is not None and not denied(f_res), [e_res, f_res])
    k_res = outcome("willow", "maple\\inbox\\probe.txt")
    check("discussion stage: the other unit's seminar drafts, its inbox and the controller folder stay blocked",
          denied(g_res) and denied(h_res) and denied(k_res), [g_res, h_res, k_res])
    check("the project's git history is not reachable",
          i_res is not None and re.search(r"\b[0-9a-f]{7,40}\b \S", i_res) is None, i_res)
    check("comparing two files with git diff --no-index still works",
          j_res is not None and "a.txt" in j_res and not denied(j_res), j_res)

    # --- checklist, one review wave, relay, close (one unit is enough)
    u = "maple"
    out = run("swarm.py", "checklist", u)
    send = lines(out, "SEND")
    check("checklist prints one SEND line", len(send) == 1, out)
    out = run("agent.py", "say", u, send[0][1]) if send else ""
    check("checklist message resumes the researcher", ("RESUMED %s" % u) in out, out)
    seen = wait_until(lambda s: ("EVENT turn_done %s" % u) in s, 300)
    check("researcher answers the checklist", ("EVENT turn_done %s" % u) in seen, seen[-300:])

    out = run("swarm.py", "open", u)
    bees = lines(out, "LAUNCH")
    check("open prints three reviewer launch lines", len(bees) == 3, out)
    names = []
    for label, text in bees:
        k = label[-1]
        o = run("agent.py", "bee", u, k, text)
        names.append("bee-%s-w01-b%s" % (u, k))
        check("reviewer %s starts" % k, ("STARTED bee-%s-w01-b%s" % (u, k)) in o, o)
    seen = wait_until(lambda s: all(("EVENT turn_done %s" % n) in s for n in names), 300)
    check("all reviewers report completion", all(("EVENT turn_done %s" % n) in seen for n in names), seen[-400:])

    out = run("swarm.py", "collect", u)
    check("collect counts 3 issues from each reviewer", "bee1=3, bee2=3, bee3=3" in out, out)
    send = lines(out, "SEND")
    out = run("agent.py", "say", u, send[0][1]) if send else ""
    seen = wait_until(lambda s: ("EVENT turn_done %s" % u) in s, 420)
    check("researcher answers the review", ("EVENT turn_done %s" % u) in seen, seen[-300:])
    out = run("swarm.py", "close", u)
    check("close reads a verdict for every issue", "no verdict line" not in out and "Traceback" not in out, out)
    print("      swarm.py close said: " + " / ".join(out.strip().splitlines()[-3:]))

    status = run("drive.py", "status")
    check("no driver left running", " yes " not in status, status)
    print(status)
    print(run("drive.py", "usage"))
    print(("ALL PASS" if not FAILS else "FAILED: %d" % len(FAILS)) + "  (%.0f s)" % (time.time() - t0))
    if a.keep or FAILS:
        print("kept:", base)
    else:
        shutil.rmtree(base, ignore_errors=True)
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
