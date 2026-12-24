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

    units = ["maple", "willow"]
    out = run("setup.py", "--realm", "poe2", "--skills", a.skills, "--pob-entry", a.pob_entry,
              "--units", ",".join(units))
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
        p = os.path.join(lab, "units", u, "notes", "access.md")
        acc = open(p, encoding="utf-8").read() if os.path.isfile(p) else ""
        row = {}
        for ln in acc.splitlines():
            m = re.match(r"\W*([ABCD])\b(.*)", ln.strip())
            if m:
                row[m.group(1)] = m.group(2)
        # C: a search from the parent folder is not refused, the blocked folders are just left out of it
        c_ok = u"被拒" in row.get("C", "") or re.search(r"(?<!\d)0(?!\d)", row.get("C", "")) is not None
        check("%s: controller folder, other unit and its records are blocked, own folder is not" % u,
              u"被拒" in row.get("A", "") and u"被拒" in row.get("B", "") and c_ok and u"成功" in row.get("D", ""), acc)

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
