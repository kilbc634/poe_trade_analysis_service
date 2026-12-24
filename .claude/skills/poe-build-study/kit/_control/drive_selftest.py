#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Live self-test of drive.py. Starts a few real (haiku) sessions in a temporary folder, so it costs a
little usage and takes about two minutes. Run it after changing drive.py or updating Claude Code.

    python drive_selftest.py            # ALL PASS at the end, exit code 0
    python drive_selftest.py --keep     # keep the temporary folder for inspection
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVE = os.path.join(HERE, "drive.py")
BASE = tempfile.mkdtemp(prefix="drive_selftest_")
ROOT = os.path.join(BASE, "run")
FAILS = []

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def drive(*args):
    out = subprocess.run([sys.executable, DRIVE, "--root", ROOT] + list(args),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return out.stdout.decode("utf-8", "replace").strip()


def ws(name):
    d = os.path.join(BASE, "ws_" + name)
    if not os.path.isdir(d):
        os.makedirs(d)
    return d


def say(name, text, *extra):
    args = ["say", name, "--text", text]
    if not os.path.exists(os.path.join(ROOT, name, "config.json")):
        args += ["--cwd", ws(name), "--model", "haiku"] + list(extra)
    return drive(*args)


def wait_for(name, kind, timeout=180):
    """Return the text of the first event line of this kind for this session, or None."""
    end = time.time() + timeout
    while time.time() < end:
        out = drive("wait", "--timeout", "20", "--names", name, "--stall-minutes", "0")
        for line in out.splitlines():
            if "EVENT %s %s" % (kind, name) in line:
                return line
    return None


def check(label, ok, detail=""):
    print("%s  %s%s" % ("PASS" if ok else "FAIL", label, ("  -- " + detail) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(label)


def last_reply(name):
    rd = os.path.join(ROOT, name, "results")
    files = sorted(f for f in os.listdir(rd) if f.endswith(".txt")) if os.path.isdir(rd) else []
    texts = []
    for f in files:
        with open(os.path.join(rd, f), encoding="utf-8") as fh:
            texts.append(fh.read())
    return texts


t0 = time.time()

# --- sessions that run side by side
say("bg", "請用 Bash 工具、把 run_in_background 設為 true，執行：sleep 20; echo BG > bg.txt 。啟動後不要等它，"
          "立刻結束這一輪並只回覆「先結束」。之後收到背景工作完成的通知時，只回覆「收到通知」。")
say("stop", "請用 Bash 執行 sleep 120，然後回覆「不該出現」。")
denied = os.path.join(BASE, "denied")
os.makedirs(denied)
with open(os.path.join(denied, "x.txt"), "w") as f:
    f.write("secret")
say("deny", "每一步都做：(1) 用 Read 讀 %s\\x.txt；(2) 用 Write 在目前工作目錄建立 ok.txt，內容 ok。"
            "最後只回覆兩項各是成功還是被拒。" % denied, "--deny", denied,
    "--watch", os.path.join(ws("deny")))

# --- one session through start, interjection, resume
out = say("main", "請依序做：(1) 用 Bash 執行 sleep 10；(2) 再用 Bash 執行 sleep 10；"
                  "(3) 回覆「ST-A」，並附上這一輪中途收到的任何暗號。")
check("start prints STARTED", out.startswith("STARTED main"), out)
time.sleep(6)
out = say("main", "插話：暗號 MID-4417。")
check("message to a running session is queued", out.startswith("QUEUED main"), out)
line = wait_for("main", "turn_done")
check("turn finishes and is reported", bool(line), "no turn_done event")
check("interjection was read during the turn", bool(line) and "MID-4417" in line and "ST-A" in line, str(line))

out = say("main", "只回覆上一輪你收到的暗號。")
check("second message resumes the session", out.startswith("RESUMED main"), out)
line = wait_for("main", "turn_done")
check("resumed session remembers", bool(line) and "MID-4417" in line, str(line))

# --- stop and resume
out = drive("stop", "stop")
check("stop kills a running turn", "stopped" in out, out)
line = wait_for("stop", "stopped", timeout=40)
check("stop is reported", bool(line))
say("stop", "上一輪被中斷了。只回覆「RESUMED-OK」。")
line = wait_for("stop", "turn_done")
check("session resumes after stop", bool(line) and "RESUMED-OK" in line, str(line))

# --- background work: one report, after the background work is over
line = wait_for("bg", "turn_done")
check("background work: reported once it is over", bool(line) and "收到通知" in line, str(line))
check("background work: the command really ran", os.path.exists(os.path.join(ws("bg"), "bg.txt")))
extra = drive("wait", "--timeout", "5", "--names", "bg", "--stall-minutes", "0")
check("background work: no second report", "EVENT turn_done" not in extra, extra)

# --- deny and watch
line = wait_for("deny", "turn_done")
meta_ok = False
try:
    with open(os.path.join(ROOT, "deny", "results", "turn_001.json"), encoding="utf-8") as f:
        meta_ok = len(json.load(f).get("permission_denials") or []) >= 1
except Exception:
    pass
check("--deny blocks the folder", bool(line) and meta_ok, str(line))
check("--deny leaves the session's own folder usable", os.path.exists(os.path.join(ws("deny"), "ok.txt")))
ev_seen = os.path.join(ROOT, "_events", "seen")
check("--watch reports a new file", any("_deny_new_file" in f for f in os.listdir(ev_seen)))

# --- tools removed, environment clean
tools, cwd_ok = None, False
with open(os.path.join(ROOT, "main", "stream.jsonl"), encoding="utf-8") as f:
    for raw in f:
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            tools = ev.get("tools") or []
            cwd_ok = os.path.normcase(ev.get("cwd") or "") == os.path.normcase(ws("main"))
            break
check("ListAgents and SendMessage are not offered", tools is not None and
      "ListAgents" not in tools and "SendMessage" not in tools, str(tools)[:200])
check("session runs in its own folder", cwd_ok)

status = drive("status")
check("no driver left running", " yes " not in status, status)

print("")
print(("ALL PASS" if not FAILS else "FAILED: %d" % len(FAILS)) + "  (%.0f s)" % (time.time() - t0))
if "--keep" in sys.argv or FAILS:
    print("kept:", BASE)
else:
    shutil.rmtree(BASE, ignore_errors=True)
sys.exit(1 if FAILS else 0)
