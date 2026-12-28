# -*- coding: utf-8 -*-
"""Controller: self-test of tools\\gate.py (the take-a-number queue) with real concurrent processes.

    python gate_selftest.py

Works on a copy of gate.py in a temp folder, so the lab's own queues are not touched. About 40 seconds.
Checks: no two users at once, first come first served, a number is kept when the wait is cut off, release,
automatic release after the hold time, the controller's block, and that status shows no names.
"""
import io, os, shutil, subprocess, sys, tempfile, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "gate.py")
tmp = tempfile.mkdtemp(prefix="gatetest_"); g = os.path.join(tmp, "gate.py"); shutil.copy(src, g)
log = os.path.join(tmp, "log.txt"); fails = []
def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  <- " + str(detail)[:300]))
    if not ok: fails.append(name)
def gate(*a, **kw):
    p = subprocess.run([sys.executable, g] + list(a), capture_output=True, timeout=kw.get("timeout", 120))
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")
work = "import time,sys; f=open(r'%s','a'); f.write('S %%s %%f\\n' %% (sys.argv[1], time.time())); f.flush(); time.sleep(0.7); f.write('E %%s %%f\\n' %% (sys.argv[1], time.time())); f.close()" % log
# 1. six at once (staggered so the numbers are handed out in launch order)
ps = []
for i in range(6):
    ps.append(subprocess.Popen([sys.executable, g, "run", "wiki", "--as", "a%d" % i, "--", sys.executable, "-c", work, "a%d" % i], stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
    time.sleep(0.25)
outs = [p.communicate(timeout=120)[0].decode("utf-8", "replace") for p in ps]
ev = [l.split() for l in open(log).read().splitlines()]
order = [e[1] for e in ev if e[0] == "S"]
spans = {}
for k, who, t in ev: spans.setdefault(who, {})[k] = float(t)
overlap = any(spans[a]["S"] < spans[b]["E"] and spans[b]["S"] < spans[a]["E"] for a in spans for b in spans if a < b)
check("six concurrent users never overlap", not overlap and len(spans) == 6, ev)
check("served in the order they arrived", order == ["a%d" % i for i in range(6)], order)
check("waiters were told their number and how many are ahead", "前面還有" in outs[3], outs[3])
check("all commands ran and returned 0", all(p.returncode == 0 for p in ps))
# 2. explicit acquire / release, and a second user waits for the release
rc, o = gate("acquire", "poe2wiki", "--as", "x"); check("acquire returns at once when free; alias folds into wiki", rc == 0 and "wiki" in o and "輪到你了" in o, o)
rc, o = gate("acquire", "wiki", "--as", "y", "--wait", "2"); check("second user times out with its number kept", rc == 3 and "號碼保留" in o, o)
p = subprocess.Popen([sys.executable, g, "acquire", "wiki", "--as", "z"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
time.sleep(1.5)
rc, o = gate("release", "wiki", "--as", "x"); check("release", rc == 0 and "已釋放" in o, o)
# y took a number before z but is not waiting right now: z (present) gets the turn
zo = p.communicate(timeout=30)[0].decode("utf-8", "replace"); check("the turn passes to whoever is actually waiting", "輪到你了" in zo, zo)
p2 = subprocess.Popen([sys.executable, g, "acquire", "wiki", "--as", "w"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
time.sleep(1.2)
p3 = subprocess.Popen([sys.executable, g, "acquire", "wiki", "--as", "y"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)   # y comes back
time.sleep(1.2); gate("release", "wiki", "--as", "z")
yo = p3.communicate(timeout=30)[0].decode("utf-8", "replace")
check("someone who comes back keeps the earlier number and goes before later arrivals", "輪到你了" in yo and p2.poll() is None, yo)
gate("release", "wiki", "--as", "y"); wo = p2.communicate(timeout=30)[0].decode("utf-8", "replace"); gate("release", "wiki", "--as", "w")
# 3. a turn that is never released gives itself back
rc, o = gate("acquire", "trade", "--as", "h", "--hold", "2"); t0 = time.time()
rc, o = gate("acquire", "trade", "--as", "i", "--wait", "20"); dt = time.time() - t0
check("an unreleased turn expires after its hold time", rc == 0 and 1.5 < dt < 8, (rc, dt, o))
rc, o = gate("release", "trade", "--as", "h"); check("late release by the old holder is harmless", rc == 0 and "不在你手上" in o, o)
gate("release", "trade", "--as", "i")
# 4. controller block
gate("block", "ninja", "--minutes", "0.05"); t0 = time.time()
rc, o = gate("acquire", "ninja", "--as", "n", "--wait", "20"); dt = time.time() - t0
check("block holds everyone until it lifts", rc == 0 and 2.0 < dt < 10, (dt, o)); gate("release", "ninja", "--as", "n")
rc, o = gate("status"); check("status shows numbers only, no names", rc == 0 and "wiki" in o and not any(n in o for n in ("a0", " x", " y", " z")), o)
print(o.strip())
rc, o = gate("run", "wiki", "--as", "q", "--", sys.executable, "-c", "import sys; sys.exit(7)"); rc2, o2 = gate("acquire", "wiki", "--as", "r", "--wait", "5")
check("run passes the command's exit code and releases even when it fails", rc == 7 and rc2 == 0, (rc, rc2, o2))
shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if not fails else "FAILED: %s" % fails)
sys.exit(1 if fails else 0)
