#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""A take-a-number queue for outside services that several agents share. One user at a time, first come
first served. While you hold a service, pace your requests the way that service's own skill says.

    python gate.py run SERVICE -- COMMAND ...     wait for your turn, run the command, release (recommended)
    python gate.py acquire SERVICE [--hold S]     wait for your turn and keep it until you release
    python gate.py release SERVICE                give it back when you are done
    python gate.py status [SERVICE]               how many are waiting (numbers only)

    python gate.py block SERVICE --minutes M      (controller) nobody gets a turn until then
    python gate.py unblock SERVICE                (controller)

Services: trade, ninja, wiki (other spellings such as poe2wiki or poe.ninja are folded into these; any other
name gets a queue of its own).

How the waiting works: `acquire` and `run` do not return until it is your turn. Run them in the background
and you are told when they finish, i.e. when your number comes up; meanwhile you can do other work. If the
command is cut off while waiting, run the same command again: you keep your number and your place.

A turn ends when you release it, when the command given to `run` ends, or after the hold time, whichever
comes first. For `acquire` the hold time is fixed when you get the turn: 300 s unless you ask for another
length with --hold (at most 600). It cannot be extended afterwards, and nothing tells you when it runs out:
the next user is simply let in. `run` holds for as long as its command runs, at most 600 s. So a turn that
is never released gives itself back, but everybody behind waits for it until then.

Who you are comes from the environment variable GATE_ID (set for you), or --as NAME.
"""
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, ".state")
ALIASES = {"poe2wiki": "wiki", "poewiki": "wiki", "poe-wiki": "wiki", "wiki": "wiki",
           "poe.ninja": "ninja", "poe-ninja": "ninja", "poeninja": "ninja", "ninja": "ninja",
           "trade": "trade", "trade2": "trade", "poe-trade": "trade"}
ALIVE = 20.0        # a waiter that has not checked in for this long is skipped (it keeps its number)
FORGET = 900.0      # ...and after this long its number is thrown away
HOLD_DEFAULT, HOLD_MAX = 300.0, 600.0
POLL = 1.0


def out(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def clock(t):
    return time.strftime("%H:%M:%S", time.localtime(t))


class Service(object):
    def __init__(self, name):
        self.name = name
        self.dir = os.path.join(STATE, name)
        self.file = os.path.join(self.dir, "state.json")
        self.lock = os.path.join(self.dir, "lock")
        if not os.path.isdir(self.dir):
            try:
                os.makedirs(self.dir)
            except OSError:
                pass

    # -- a short cross-process lock around every read-modify-write of the state file
    def __enter__(self):
        end = time.time() + 30
        while True:
            try:
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except OSError:      # exists, or (Windows) another process is creating or deleting it right now
                try:
                    if time.time() - os.path.getmtime(self.lock) > 10:
                        os.remove(self.lock)
                except OSError:
                    pass
                if time.time() > end:
                    raise RuntimeError("gate: could not lock %s" % self.dir)
                time.sleep(0.05)

    def __exit__(self, *a):
        for _ in range(40):
            try:
                os.remove(self.lock)
                return
            except OSError:
                if not os.path.exists(self.lock):
                    return
                time.sleep(0.05)

    def load(self):
        for _ in range(20):
            try:
                with open(self.file, "r") as f:
                    return json.load(f)
            except IOError:
                return {"next": 1, "queue": [], "holder": None, "blocked_until": 0}
            except ValueError:
                time.sleep(0.05)
        return {"next": 1, "queue": [], "holder": None, "blocked_until": 0}

    def save(self, st):
        tmp = self.file + ".%d.tmp" % os.getpid()
        with open(tmp, "w") as f:
            json.dump(st, f)
        for _ in range(40):
            try:
                os.replace(tmp, self.file)
                return
            except OSError:
                time.sleep(0.05)
        os.replace(tmp, self.file)


def tidy(st, now):
    """Drop a holder whose time is up and numbers nobody came back for."""
    h = st.get("holder")
    if h and now >= h["until"]:
        st["holder"] = None
    st["queue"] = [e for e in st["queue"] if now - e["seen"] <= FORGET]


def try_take(svc, me, hold, now=None):
    """One look at the queue. Returns ("go", ticket, until) or ("wait", ticket, people_ahead)."""
    with svc:
        now = now or time.time()
        st = svc.load()
        tidy(st, now)
        h = st.get("holder")
        if h and h["who"] == me:                       # asking again while already holding it
            svc.save(st)
            return "go", h["ticket"], h["until"]
        mine = next((e for e in st["queue"] if e["who"] == me), None)
        if mine is None:
            mine = {"ticket": st["next"], "who": me, "seen": now, "since": now}
            st["next"] += 1
            st["queue"].append(mine)
        mine["seen"] = now
        present = sorted((e for e in st["queue"] if now - e["seen"] <= ALIVE), key=lambda e: e["ticket"])
        if not h and now >= st.get("blocked_until", 0) and present and present[0] is mine:
            st["queue"].remove(mine)
            st["holder"] = {"ticket": mine["ticket"], "who": me, "since": now, "until": now + hold}
            svc.save(st)
            return "go", mine["ticket"], now + hold
        ahead = sum(1 for e in present if e["ticket"] < mine["ticket"]) + (1 if h else 0)
        svc.save(st)
        return "wait", mine["ticket"], ahead


def wait_turn(svc, me, hold, wait):
    end = time.time() + wait
    told = None
    while True:
        what, ticket, x = try_take(svc, me, hold)
        if what == "go":
            return ticket, x
        if told != x:
            out("號碼 %d，前面還有 %d 位，等候中…" % (ticket, x))
            told = x
        if time.time() >= end:
            out("還沒輪到（號碼 %d）。號碼保留著：再執行一次同樣的指令會接著排，放到背景執行可以邊等邊做別的事。" % ticket)
            sys.exit(3)
        time.sleep(POLL)


def release(svc, me):
    with svc:
        st = svc.load()
        tidy(st, time.time())
        h = st.get("holder")
        mine = bool(h and h["who"] == me)
        if mine:
            st["holder"] = None
        st["queue"] = [e for e in st["queue"] if e["who"] != me]     # also gives up a number still waiting
        svc.save(st)
        return mine


def extend(svc, me, until):
    with svc:
        st = svc.load()
        h = st.get("holder")
        if h and h["who"] == me:
            h["until"] = until
            svc.save(st)
            return True
        return False


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help", "help"):
        out(__doc__)
        return 0
    cmd = a[0]
    rest = a[1:]
    child = []
    if "--" in rest:
        i = rest.index("--")
        rest, child = rest[:i], rest[i + 1:]

    def opt(flag, default=None):
        if flag in rest:
            i = rest.index(flag)
            v = rest[i + 1]
            del rest[i:i + 2]
            return v
        return default

    me = opt("--as") or os.environ.get("GATE_ID") or "pid-%d" % os.getppid()
    hold = min(float(opt("--hold", HOLD_DEFAULT)), HOLD_MAX)
    wait = float(opt("--wait", 1800))
    minutes = float(opt("--minutes", 0))
    names = [x for x in rest if not x.startswith("-")]

    if cmd == "status":
        todo = [ALIASES.get(names[0].lower(), names[0].lower())] if names else sorted(
            d for d in (os.listdir(STATE) if os.path.isdir(STATE) else []) if os.path.isdir(os.path.join(STATE, d)))
        now = time.time()
        for n in todo:
            svc = Service(n)
            with svc:
                st = svc.load()
                tidy(st, now)
                svc.save(st)
            h = st.get("holder")
            waiting = sum(1 for e in st["queue"] if now - e["seen"] <= ALIVE)
            line = "%s：%s，等候 %d 位" % (n, ("使用中（號碼 %d，最晚 %s 釋放）" % (h["ticket"], clock(h["until"]))) if h else "空著", waiting)
            if st.get("blocked_until", 0) > now:
                line += "，暫停到 %s" % clock(st["blocked_until"])
            out(line)
        return 0

    if not names:
        out("gate: 要指定服務名稱（trade、ninja、wiki）。python gate.py --help 看用法。")
        return 2
    name = names[0].lower()
    if name.startswith("-") or not name.replace("-", "").replace("_", "").replace(".", "").isalnum():
        out("gate: 服務名稱不對：%r" % names[0])
        return 2
    svc = Service(ALIASES.get(name, name))

    if cmd == "acquire":
        ticket, until = wait_turn(svc, me, hold, wait)
        out("輪到你了（%s，號碼 %d）。用完請執行 python \"%s\" release %s ；最晚 %s 會自動釋放。" % (
            svc.name, ticket, os.path.abspath(__file__), svc.name, clock(until)))
        return 0

    if cmd == "release":
        out("已釋放 %s。" % svc.name if release(svc, me) else "%s 目前不在你手上（可能已經逾時自動釋放）。" % svc.name)
        return 0

    if cmd == "run":
        if not child:
            out("gate: run 後面要接 -- 與要執行的指令，例如：python gate.py run wiki -- python wiki.py ...")
            return 2
        ticket, until = wait_turn(svc, me, 60.0, wait)
        deadline = time.time() + HOLD_MAX
        done = threading.Event()

        def keep():                                    # keep the turn while the command runs, up to the cap
            while not done.wait(15):
                if not extend(svc, me, min(time.time() + 60, deadline)):
                    return

        threading.Thread(target=keep, daemon=True).start()
        try:
            rc = subprocess.call(child, shell=(len(child) == 1))
        finally:
            done.set()
            release(svc, me)
        return rc

    if cmd in ("block", "unblock"):
        with svc:
            st = svc.load()
            st["blocked_until"] = time.time() + minutes * 60 if cmd == "block" else 0
            svc.save(st)
        out("%s：%s" % (svc.name, ("暫停到 %s，期間沒有人會輪到（正在使用的那一位不受影響）" % clock(st["blocked_until"])) if cmd == "block" else "已恢復"))
        return 0

    out("gate: 不認得的指令 %r。python gate.py --help 看用法。" % cmd)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
