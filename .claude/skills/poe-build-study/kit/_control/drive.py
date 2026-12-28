#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""drive.py -- run Claude Code sessions as independent processes and talk to them through files.

Why: an agent started with the Agent tool gets the coordinator's conversation with the user copied
into its context. A session started as its own `claude` process gets none of that.

Each session ("name") has a folder under the run root:

    <root>/<name>/config.json      how to launch it (cwd, model, session id, flags)
    <root>/<name>/queue/           messages waiting to be delivered (one file each)
    <root>/<name>/sent/            delivered messages
    <root>/<name>/stream.jsonl     every event the session printed
    <root>/<name>/results/         one file per finished turn
    <root>/<name>/state.json       live status
    <root>/_events/                things the coordinator should hear about

A background "driver" process holds the session's stdin open (stream-json input), so a message can be
delivered while the session is in the middle of a turn: it is read at the next tool result.

Commands (run `python drive.py <command> -h`):

    say NAME      deliver a message; starts or resumes the session when no driver is running
    wait          block until something happens (turn finished, error, new file in a watched folder)
    status        one line per session
    peek NAME     the last few things a session did (tool names only)
    stop NAME     kill a running turn (the session can be resumed with `say`)
    config NAME   show or change the folders a session is blocked from (applies at its next start)
    usage         tokens and cost per session

What a session is told is exactly what `say` delivers. It is started with a clean environment, in its
own folder, with ListAgents and SendMessage removed, so it neither sees the coordinator's conversation
nor other sessions. "Done" (`turn_done`) is reported once, when the process has exited: a session may
end a turn while its own background work is still running and be woken again later.
"""
from __future__ import print_function

import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid

try:
    import queue as queue_mod
except ImportError:  # pragma: no cover
    import Queue as queue_mod

HEARTBEAT_FRESH = 20.0      # seconds: a driver whose heartbeat is older than this is considered gone
POLL = 0.25
CLOSE_WAIT = 90.0           # seconds to wait for the process to exit after stdin is closed
HOLD_MAX = 900.0            # seconds of total silence after which a held-back result is announced anyway
DEFAULT_DISALLOWED = ["ListAgents", "SendMessage"]

WIN = os.name == "nt"
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


# ----------------------------------------------------------------------------- small helpers

def utf8_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def read_json(path, default=None):
    for _ in range(5):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except IOError:
            return default
        except ValueError:
            time.sleep(0.05)
    return default


def write_json(path, data):
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for i in range(20):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            time.sleep(0.05)
    os.replace(tmp, path)


def write_text(path, text):
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def mkdirs(*paths):
    for p in paths:
        if not os.path.isdir(p):
            os.makedirs(p)


class Paths(object):
    def __init__(self, root, name):
        self.root = root
        self.name = name
        self.dir = os.path.join(root, name)
        self.config = os.path.join(self.dir, "config.json")
        self.state = os.path.join(self.dir, "state.json")
        self.queue = os.path.join(self.dir, "queue")
        self.sent = os.path.join(self.dir, "sent")
        self.results = os.path.join(self.dir, "results")
        self.stream = os.path.join(self.dir, "stream.jsonl")
        self.stderr = os.path.join(self.dir, "stderr.log")
        self.log = os.path.join(self.dir, "driver.log")
        self.heartbeat = os.path.join(self.dir, "heartbeat")
        self.lock = os.path.join(self.dir, "driver.lock")
        self.stop = os.path.join(self.dir, "stop")
        self.watch_seen = os.path.join(self.dir, "watch_seen.json")
        self.events = os.path.join(root, "_events")
        self.events_seen = os.path.join(root, "_events", "seen")

    def make(self):
        mkdirs(self.dir, self.queue, self.sent, self.results, self.events, self.events_seen)


def names(root):
    out = []
    if not os.path.isdir(root):
        return out
    for n in sorted(os.listdir(root)):
        if n.startswith("_"):
            continue
        if os.path.isfile(os.path.join(root, n, "config.json")):
            out.append(n)
    return out


def heartbeat_age(p):
    try:
        return time.time() - os.path.getmtime(p.heartbeat)
    except OSError:
        return None


def driver_alive(p):
    age = heartbeat_age(p)
    return age is not None and age < HEARTBEAT_FRESH


def queue_files(p):
    return sorted(f for f in glob.glob(os.path.join(p.queue, "*.json")))


def emit(p, kind, **data):
    mkdirs(p.events, p.events_seen)
    data.update({"kind": kind, "name": p.name, "at": now_iso()})
    write_json(os.path.join(p.events, "%s_%s_%s.json" % (stamp(), p.name, kind)), data)


def clean_env():
    """The coordinator's own session variables must not reach the child session."""
    return {k: v for k, v in os.environ.items() if not (k.startswith("CLAUDE") or k == "AI_AGENT")}


def kill_tree(pid):
    if WIN:
        subprocess.call(["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:  # pragma: no cover
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def pid_image(pid):
    """Image name of a running process, or None when it is gone."""
    if not pid:
        return None
    if WIN:
        try:
            out = subprocess.check_output(["tasklist", "/FI", "PID eq %d" % int(pid), "/NH", "/FO", "CSV"],
                                          stderr=subprocess.DEVNULL)
        except Exception:
            return None
        line = out.decode("mbcs", "replace").strip()
        if line.startswith('"'):
            return line.split('"')[1]
        return None
    try:  # pragma: no cover
        os.kill(int(pid), 0)
        return "?"
    except OSError:
        return None


# ----------------------------------------------------------------------------- driver (daemon)

class Driver(object):
    def __init__(self, root, name):
        self.p = Paths(root, name)
        self.p.make()
        self.cfg = read_json(self.p.config) or {}
        self.state = read_json(self.p.state) or {}
        self.state.setdefault("turns", 0)
        self.state.setdefault("usage", {"input_tokens": 0, "output_tokens": 0,
                                         "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0})
        self.state.setdefault("cost_usd", 0.0)
        self.state.setdefault("denials", 0)
        self.logf = None
        self._last_state_write = 0.0

    # -- bookkeeping
    def log(self, *a):
        line = "%s %s\n" % (now_iso(), " ".join(str(x) for x in a))
        try:
            self.logf.write(line)
            self.logf.flush()
        except Exception:
            pass

    def beat(self):
        try:
            with open(self.p.heartbeat, "w") as f:
                f.write(str(os.getpid()))
        except OSError:
            pass

    def save_state(self, force=False):
        if not force and time.time() - self._last_state_write < 2.0:
            return
        self._last_state_write = time.time()
        self.state["updated"] = now_iso()
        self.state["driver_pid"] = os.getpid()
        try:
            write_json(self.p.state, self.state)
        except OSError:
            pass

    def acquire_lock(self):
        for _ in range(240):                       # up to ~60 s for a finishing driver to let go
            try:
                fd = os.open(self.p.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode("ascii"))
                os.close(fd)
                return True
            except OSError:
                if not driver_alive(self.p):
                    age = heartbeat_age(self.p)
                    try:
                        lock_age = time.time() - os.path.getmtime(self.p.lock)
                    except OSError:
                        lock_age = 0
                    # stale: no heartbeat (or an old one) and the lock itself is not brand new
                    if (age is None or age >= HEARTBEAT_FRESH) and lock_age > 5:
                        try:
                            os.remove(self.p.lock)
                        except OSError:
                            pass
                        continue
                time.sleep(POLL)
        return False

    def release_lock(self):
        for path in (self.p.heartbeat, self.p.lock):
            try:
                os.remove(path)
            except OSError:
                pass

    # -- main loop
    def run(self):
        if not self.acquire_lock():
            return 0
        self.logf = open(self.p.log, "a", encoding="utf-8")
        self.log("driver start pid", os.getpid())
        outcome = "ok"
        try:
            while True:
                self.beat()
                if os.path.exists(self.p.stop):
                    os.remove(self.p.stop)
                    self.log("stop requested while idle")
                    break
                if not queue_files(self.p):
                    # Let go of the heartbeat first: a `say` that arrives from now on starts its own
                    # driver, one that arrived just before is still seen by the check below.
                    try:
                        os.remove(self.p.heartbeat)
                    except OSError:
                        pass
                    if queue_files(self.p):
                        self.beat()
                        continue
                    break
                outcome = self.run_session()
                if outcome != "ok":
                    break
        except Exception as e:  # pragma: no cover
            import traceback
            self.log("driver exception", traceback.format_exc())
            emit(self.p, "driver_error", error=str(e))
            outcome = "error"
        finally:
            self.state["status"] = "idle" if outcome == "ok" else outcome
            self.state["current_tool"] = None
            self.save_state(force=True)
            self.log("driver exit", outcome)
            self.release_lock()
        return 0

    def build_cmd(self):
        c = self.cfg
        exe = c.get("claude") or shutil.which("claude")
        cmd = [exe, "-p", "--model", c["model"],
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--replay-user-messages"]
        if c.get("permission_mode"):
            cmd += ["--permission-mode", c["permission_mode"]]
        if c.get("disallowed"):
            cmd += ["--disallowedTools", ",".join(c["disallowed"])]
        if c.get("allowed"):
            cmd += ["--allowedTools", ",".join(c["allowed"])]
        for d in c.get("add_dirs") or []:
            cmd += ["--add-dir", d]
        if c.get("deny") or c.get("deny_write"):
            # Paths the session must not read or write: enforced by Claude Code, not just asked for.
            rules = []
            for key, kinds in (("deny", ("Read", "Edit")), ("deny_write", ("Edit",))):
                for path in c.get(key) or []:
                    pat = path.replace("\\", "/").rstrip("/")
                    if "*" not in pat:
                        pat += "/**"
                    rules += ["%s(%s)" % (k, pat) for k in kinds]
            spath = os.path.join(self.p.dir, "settings.json")
            write_json(spath, {"permissions": {"deny": rules}})
            cmd += ["--settings", spath]
        if c.get("effort"):
            cmd += ["--effort", c["effort"]]
        cmd += list(c.get("extra_args") or [])
        if c.get("created"):
            cmd += ["--resume", c["session_id"]]
        else:
            cmd += ["--session-id", c["session_id"]]
        return cmd

    def run_session(self):
        """One lifetime of the claude process: deliver queued messages until all are done, then let it exit."""
        p, c = self.p, self.cfg
        # A previous driver may have died and left its claude process behind, still working on the
        # same session. Two processes on one session would corrupt it, so the old one goes first.
        old = self.state.get("claude_pid")
        img = pid_image(old)
        if img and img.lower().startswith("claude"):
            self.log("leftover claude process %s (%s) from a dead driver; killing it" % (old, img))
            kill_tree(old)
            time.sleep(1.0)
        cmd = self.build_cmd()
        self.log("launch", " ".join(cmd[1:]))
        errf = open(p.stderr, "a", encoding="utf-8")
        flags = (CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW) if WIN else 0
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf,
                                    cwd=c["cwd"], env=dict(clean_env(), **(c.get("env") or {})),
                                    creationflags=flags)
        except Exception as e:
            self.log("launch failed", e)
            emit(p, "crashed", reason="launch failed: %s" % e)
            return "crashed"

        evq = queue_mod.Queue()

        def reader():
            with open(p.stream, "ab") as raw:
                for line in iter(proc.stdout.readline, b""):
                    raw.write(line)
                    raw.flush()
                    try:
                        evq.put(json.loads(line.decode("utf-8", "replace")))
                    except ValueError:
                        evq.put({"type": "_raw", "text": line.decode("utf-8", "replace")[:500]})
            evq.put({"type": "_eof"})

        threading.Thread(target=reader, daemon=True).start()

        self.state.update({"status": "running", "claude_pid": proc.pid, "session_started": now_iso(),
                           "current_tool": None, "last_event": now_iso()})
        self.save_state(force=True)

        lifecycle = {}            # uuid -> queued | started | completed (as reported by the session)
        written = []              # uuids written to stdin in this process lifetime
        stdin_open = True
        closed_at = None
        eof = False
        last_result_at = None
        last_event_at = time.time()
        got_result = False
        in_turn = False           # between a turn's start and its result
        open_tasks = set()        # the session's own background work (subagents, background commands)
        run_results = []          # results recorded during this process lifetime

        def deliver():
            for f in queue_files(p):
                m = read_json(f)
                if not m:
                    continue
                line = json.dumps({"type": "user", "uuid": m["uuid"],
                                   "message": {"role": "user", "content": m["text"]}}, ensure_ascii=False)
                try:
                    proc.stdin.write(line.encode("utf-8") + b"\n")
                    proc.stdin.flush()
                except (OSError, ValueError) as e:
                    self.log("stdin write failed", e)
                    return False
                written.append(m["uuid"])
                lifecycle.setdefault(m["uuid"], "written")
                m["delivered_at"] = now_iso()
                write_json(os.path.join(p.sent, os.path.basename(f)), m)
                os.remove(f)
                self.log("delivered", m["uuid"][:8])
            return True

        while True:
            self.beat()

            if os.path.exists(p.stop):
                os.remove(p.stop)
                self.log("stop requested; killing", proc.pid)
                kill_tree(proc.pid)
                undone = [u for u in written if lifecycle.get(u) != "completed"]
                emit(p, "stopped", undelivered=len(queue_files(p)), unfinished_messages=len(undone))
                return "stopped"

            if stdin_open and not eof:
                if not deliver():
                    stdin_open = False

            try:
                ev = evq.get(timeout=POLL)
            except queue_mod.Empty:
                ev = None

            while ev is not None:
                t = ev.get("type")
                sub = ev.get("subtype")
                self.state["last_event"] = now_iso()
                last_event_at = time.time()
                if t == "_eof":
                    eof = True
                elif t == "system" and sub == "init":
                    in_turn = True
                    if not c.get("created"):
                        c["created"] = True
                        write_json(p.config, c)
                    self.state["permission_mode"] = ev.get("permissionMode")
                    self.state["model"] = ev.get("model")
                elif t == "system" and sub == "task_started":
                    open_tasks.add(ev.get("task_id"))
                elif t == "system" and sub == "task_notification":
                    open_tasks.discard(ev.get("task_id"))
                elif t == "system" and sub == "task_updated":
                    if (ev.get("patch") or {}).get("status") in ("completed", "failed", "killed", "stopped",
                                                                 "cancelled", "canceled", "error"):
                        open_tasks.discard(ev.get("task_id"))
                elif t == "command_lifecycle":
                    lifecycle[ev.get("command_uuid")] = ev.get("state")
                    if ev.get("state") == "started":
                        in_turn = True
                elif t == "assistant":
                    for b in (ev.get("message") or {}).get("content") or []:
                        if b.get("type") == "tool_use" and not ev.get("parent_tool_use_id"):
                            self.state["current_tool"] = b.get("name")
                            self.state["tool_calls"] = self.state.get("tool_calls", 0) + 1
                elif t == "rate_limit_event":
                    info = ev.get("rate_limit_info") or {}
                    before = (self.state.get("rate_limit") or {}).get("status")
                    self.state["rate_limit"] = info
                    if info.get("status") != before and (before or info.get("status") != "allowed"):
                        emit(p, "rate_limit", status=info.get("status"), type=info.get("rateLimitType"),
                             resets_at=info.get("resetsAt"), overage=info.get("overageStatus"))
                elif t == "result":
                    got_result = True
                    in_turn = False
                    last_result_at = time.time()
                    # The session may end a turn while its own background work is still running; it is
                    # woken again when that work finishes, sometimes more than once. So a result is
                    # only recorded here. The coordinator hears "done" once, when the process exits.
                    run_results.append(self.on_result(ev))
                self.state["background_tasks"] = len(open_tasks)
                try:
                    ev = evq.get_nowait()
                except queue_mod.Empty:
                    ev = None
            self.save_state()

            if eof:
                break

            # Close stdin once everything written has been finished, nothing is waiting, and the
            # session has no background work left (keeping it open until then keeps it reachable).
            if stdin_open and written and not queue_files(p) and not in_turn and not open_tasks:
                all_done = all(lifecycle.get(u) == "completed" for u in written)
                # fallback: a result arrived but the lifecycle never said "completed" (error paths)
                stale = got_result and last_result_at and time.time() - last_result_at > 20 and \
                    not any(lifecycle.get(u) == "started" for u in written)
                if all_done or stale:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                    stdin_open = False
                    closed_at = time.time()
                    self.log("stdin closed (all_done=%s stale=%s)" % (all_done, stale))

            # Background work is still listed but nothing at all has happened for a long time: our
            # bookkeeping may have missed its end. Closing stdin loses nothing, because the process
            # itself only exits once its background work is really finished.
            if stdin_open and written and not in_turn and open_tasks and not queue_files(p) and \
                    time.time() - last_event_at > HOLD_MAX:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                stdin_open = False
                closed_at = time.time()
                self.log("stdin closed after %ds of silence with %d background task(s) still listed"
                         % (HOLD_MAX, len(open_tasks)))
                open_tasks.clear()

            # After stdin is closed the process finishes what it has and exits. Only a process that is
            # doing nothing at all for a while is considered stuck.
            if closed_at and not in_turn and not open_tasks and \
                    time.time() - max(closed_at, last_event_at) > CLOSE_WAIT:
                self.log("process did not exit after stdin close; killing")
                kill_tree(proc.pid)
                break

        try:
            rc = proc.wait(timeout=30)
        except Exception:
            kill_tree(proc.pid)
            rc = None
        errf.close()
        self.state["claude_pid"] = None
        self.state["current_tool"] = None
        self.state["background_tasks"] = 0
        undone = [u for u in written if lifecycle.get(u) != "completed"]
        self.log("process exit rc=%s undone=%d" % (rc, len(undone)))
        if run_results:
            # One "done" per activation: the last reply that says something is the session's word.
            good = [r for r in run_results if not r["is_error"]]
            if good:
                final = ([r for r in good if r["text"].strip()] or good)[-1]
                emit(p, "turn_done", turn=final["turn"], preview=final["text"][:300],
                     result_file=final["file"], replies_in_this_run=len(run_results),
                     denials=sum(r["denials"] for r in run_results))
        if undone or (rc not in (0, None) and not got_result):
            tail = ""
            try:
                with open(p.stderr, "r", encoding="utf-8", errors="replace") as f:
                    tail = f.read()[-600:]
            except IOError:
                pass
            emit(p, "crashed", returncode=rc, unfinished_messages=len(undone), stderr_tail=tail)
            return "crashed"
        return "ok"

    def on_result(self, ev):
        """Record one reply of the session. Errors are reported at once; "done" is reported at exit."""
        p = self.p
        self.state["turns"] += 1
        n = self.state["turns"]
        u = ev.get("usage") or {}
        for k in self.state["usage"]:
            self.state["usage"][k] += int(u.get(k) or 0)
        # total_cost_usd is the session's running total, carried across resumes (first real run: every
        # one of 106 sessions only ever went up, and the last value matched modelUsage). Adding each
        # reply's value counted the same money again and again (reported 3,692 for a real 530).
        # So add only the increase; if the counter ever starts over, the new value is all new.
        cost = float(ev.get("total_cost_usd") or 0.0)
        last = float(self.state.get("cost_reported") or 0.0)
        self.state["cost_usd"] += (cost - last) if cost >= last else cost
        self.state["cost_reported"] = cost
        denials = ev.get("permission_denials") or []
        self.state["denials"] += len(denials)
        text = ev.get("result")
        if not isinstance(text, str):
            text = json.dumps(text, ensure_ascii=False)
        txt_path = os.path.join(p.results, "turn_%03d.txt" % n)
        write_text(txt_path, text)
        meta = {k: ev.get(k) for k in ("subtype", "is_error", "num_turns", "duration_ms", "stop_reason",
                                       "terminal_reason", "api_error_status", "total_cost_usd", "usage",
                                       "modelUsage", "permission_denials", "session_id")}
        meta["finished_at"] = now_iso()
        write_json(os.path.join(p.results, "turn_%03d.json" % n), meta)
        if ev.get("is_error"):
            emit(p, "turn_error", turn=n, preview=text[:300], result_file=txt_path,
                 subtype=ev.get("subtype"), api_error_status=ev.get("api_error_status"))
        self.state["current_tool"] = None
        self.save_state(force=True)
        self.log("reply", n, "error" if ev.get("is_error") else "ok")
        return {"turn": n, "text": text, "file": txt_path, "is_error": bool(ev.get("is_error")),
                "denials": len(denials)}


# ----------------------------------------------------------------------------- commands

def spawn_driver(root, name):
    args = [sys.executable, os.path.abspath(__file__), "--root", root, "_daemon", name]
    p = Paths(root, name)
    out = open(p.log, "a")
    kw = dict(stdin=subprocess.DEVNULL, stdout=out, stderr=out, close_fds=True)
    if WIN:
        base = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        try:
            return subprocess.Popen(args, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, **kw)
        except OSError:
            return subprocess.Popen(args, creationflags=base, **kw)
    return subprocess.Popen(args, start_new_session=True, **kw)  # pragma: no cover


def cmd_say(a):
    p = Paths(a.root, a.name)
    p.make()
    cfg = read_json(p.config)
    if cfg is None:
        if not a.cwd or not a.model:
            sys.exit("first message to %r: --cwd and --model are required" % a.name)
        if not os.path.isdir(a.cwd):
            sys.exit("cwd does not exist: %s" % a.cwd)
        cfg = {"name": a.name, "cwd": os.path.abspath(a.cwd), "model": a.model,
               "session_id": str(uuid.uuid4()), "created": False,
               "permission_mode": a.permission_mode or "auto",
               "disallowed": DEFAULT_DISALLOWED if a.disallow is None else [x for x in a.disallow.split(",") if x],
               "allowed": [x for x in (a.allow or "").split(",") if x],
               "add_dirs": a.add_dir or [], "watch": [os.path.abspath(w) for w in (a.watch or [])],
               "deny": a.deny or [], "deny_write": a.deny_write or [],
               "env": dict(kv.split("=", 1) for kv in (a.env or []) if "=" in kv),
               "effort": a.effort, "extra_args": a.extra or [], "configured_at": now_iso()}
        write_json(p.config, cfg)
        # files already in a watched folder are not news
        seen = []
        for w in cfg["watch"]:
            if os.path.isdir(w):
                seen += [os.path.join(w, f) for f in os.listdir(w)]
        write_json(p.watch_seen, seen)
    else:
        changed = False
        for key, val in (("model", a.model), ("permission_mode", a.permission_mode), ("effort", a.effort)):
            if val and cfg.get(key) != val:
                cfg[key] = val
                changed = True
        if changed:
            write_json(p.config, cfg)

    if a.file:
        with open(a.file, "r", encoding="utf-8") as f:
            text = f.read()
    else:
        text = a.text
    if not text or not text.strip():
        sys.exit("empty message")
    mid = str(uuid.uuid4())
    fname = "%s_%s.json" % (stamp(), mid[:8])
    write_json(os.path.join(p.queue, fname), {"uuid": mid, "text": text, "queued_at": now_iso()})

    if driver_alive(p):
        print("QUEUED %s :: a driver is running; the message is read at the next tool result" % a.name)
        return
    spawn_driver(a.root, a.name)
    for _ in range(60):
        if driver_alive(p) or not queue_files(p):
            break
        time.sleep(0.25)
    print("%s %s :: session %s (%s, cwd %s)" % ("RESUMED" if cfg.get("created") else "STARTED", a.name,
                                                cfg["session_id"], cfg["model"], cfg["cwd"]))


def cmd_daemon(a):
    sys.exit(Driver(a.root, a.name).run())


def cmd_config(a):
    """Show or change what a session is blocked from. A change applies the next time its process starts."""
    p = Paths(a.root, a.name)
    cfg = read_json(p.config)
    if cfg is None:
        sys.exit("no such session: %s" % a.name)
    changed = False
    for key, add in (("deny", a.deny), ("deny_write", a.deny_write), ("watch", a.watch)):
        for path in add or []:
            cur = cfg.setdefault(key, [])
            if path not in cur:
                cur.append(path)
                changed = True
    for path in a.allow_again or []:
        norm = os.path.normcase(os.path.normpath(path))
        for key in ("deny", "deny_write"):
            keep = [x for x in cfg.get(key) or [] if os.path.normcase(os.path.normpath(x)) != norm]
            if len(keep) != len(cfg.get(key) or []):
                cfg[key] = keep
                changed = True
    if changed:
        write_json(p.config, cfg)
    for key in ("deny", "deny_write", "watch"):
        print("%s:" % key)
        for x in cfg.get(key) or []:
            print("   ", x)
    if changed:
        print("saved." + (" A driver is running now: the change applies when this session's process next starts."
                          if driver_alive(p) else ""))


def scan_watch(root):
    """New files in watched folders become events."""
    for n in names(root):
        p = Paths(root, n)
        cfg = read_json(p.config) or {}
        if not cfg.get("watch"):
            continue
        seen = set(read_json(p.watch_seen) or [])
        new = []
        for w in cfg["watch"]:
            if not os.path.isdir(w):
                continue
            for f in sorted(os.listdir(w)):
                full = os.path.join(w, f)
                if full in seen or f.endswith(".tmp"):
                    continue
                # wait until the file has been quiet for a moment (still being written otherwise)
                try:
                    if time.time() - os.path.getmtime(full) < 2.0:
                        continue
                except OSError:
                    continue
                new.append(full)
        if new:
            write_json(p.watch_seen, sorted(seen | set(new)))
            emit(p, "new_file", files=new)


def scan_dead(root):
    """A driver that vanished in the middle of a turn."""
    for n in names(root):
        p = Paths(root, n)
        st = read_json(p.state) or {}
        if st.get("status") == "running" and not driver_alive(p):
            age = heartbeat_age(p)
            if age is None or age > HEARTBEAT_FRESH * 2:
                st["status"] = "driver_dead"
                write_json(p.state, st)
                img = pid_image(st.get("claude_pid"))
                emit(p, "driver_dead", claude_pid=st.get("claude_pid"),
                     claude_still_running=bool(img and img.lower().startswith("claude")),
                     note="its last result, if any, was not recorded; `say` resumes the session "
                          "(a claude process still running is killed first)")


def scan_stalled(root, minutes):
    """A running session that has printed nothing for a long time. Reported once per silence."""
    if not minutes:
        return
    for n in names(root):
        p = Paths(root, n)
        st = read_json(p.state) or {}
        if st.get("status") != "running" or not driver_alive(p):
            continue
        last = st.get("last_event")
        try:
            quiet = (datetime.datetime.now() - datetime.datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds()
        except (TypeError, ValueError):
            continue
        marker = os.path.join(p.dir, "stalled_reported")
        if quiet < minutes * 60:
            continue
        try:
            with open(marker, "r") as f:
                if f.read() == last:
                    continue
        except IOError:
            pass
        with open(marker, "w") as f:
            f.write(last)
        emit(p, "stalled", quiet_minutes=int(quiet // 60), current_tool=st.get("current_tool"),
             background_tasks=st.get("background_tasks"))


def format_event(e):
    k, n = e.get("kind"), e.get("name")
    if k in ("turn_done", "turn_error"):
        prev = (e.get("preview") or "").replace("\r", "").replace("\n", " / ")
        extra = ""
        if (e.get("replies_in_this_run") or 1) > 1:
            extra += " replies=%d" % e["replies_in_this_run"]
        if e.get("denials"):
            extra += " denials=%d" % e["denials"]
        if e.get("api_error_status"):
            extra += " api_error=%s" % e["api_error_status"]
        return "EVENT %s %s turn=%s%s :: %s\n      full text: %s" % (k, n, e.get("turn"), extra, prev,
                                                                    e.get("result_file"))
    if k == "new_file":
        return "EVENT new_file %s :: %s" % (n, " | ".join(e.get("files") or []))
    rest = {kk: v for kk, v in e.items() if kk not in ("kind", "name", "at")}
    return "EVENT %s %s :: %s" % (k, n, json.dumps(rest, ensure_ascii=False)[:600])


def cmd_wait(a):
    root = a.root
    ev_dir = os.path.join(root, "_events")
    seen_dir = os.path.join(ev_dir, "seen")
    mkdirs(ev_dir, seen_dir)
    only = set(a.names.split(",")) if a.names else None
    end = time.time() + a.timeout
    while True:
        scan_watch(root)
        scan_dead(root)
        scan_stalled(root, a.stall_minutes)
        files = sorted(f for f in glob.glob(os.path.join(ev_dir, "*.json")))
        hits = []
        for f in files:
            e = read_json(f)
            if e is None:
                continue
            if only and e.get("name") not in only:
                continue
            hits.append((f, e))
        if hits:
            time.sleep(0.5)   # let events that come together arrive together
            for f, e in hits:
                print("%s  %s" % (e.get("at"), format_event(e)))
                os.replace(f, os.path.join(seen_dir, os.path.basename(f)))
            return
        if time.time() >= end:
            print("TIMEOUT after %ds, nothing happened" % a.timeout)
            cmd_status(a)
            return
        time.sleep(1.0)


def cmd_status(a):
    root = a.root
    rows = []
    for n in names(root):
        if getattr(a, "name", None) and n != a.name:
            continue
        p = Paths(root, n)
        cfg = read_json(p.config) or {}
        st = read_json(p.state) or {}
        alive = driver_alive(p)
        status = st.get("status") or ("new" if not cfg.get("created") else "idle")
        if status == "running" and not alive:
            status = "running?(no driver)"
        u = st.get("usage") or {}
        rl = (st.get("rate_limit") or {}).get("status") or "-"
        rows.append((n, status, "yes" if alive else "no", str(st.get("turns", 0)),
                     str(st.get("tool_calls", 0)), st.get("current_tool") or "-",
                     str(st.get("background_tasks") or 0),
                     str(len(queue_files(p))), (st.get("last_event") or "-")[11:],
                     "%d/%d" % (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) +
                                u.get("cache_creation_input_tokens", 0), u.get("output_tokens", 0)),
                     "$%.2f" % st.get("cost_usd", 0.0), str(st.get("denials", 0)), rl,
                     cfg.get("model", "?")))
    head = ("name", "status", "driver", "turns", "tools", "now", "bg", "queued", "last", "tok in/out",
            "cost", "denied", "limit", "model")
    widths = [max(len(str(r[i])) for r in rows + [head]) for i in range(len(head))]
    for r in [head] + rows:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)))
    if not rows:
        print("(no sessions under %s)" % root)


def cmd_peek(a):
    p = Paths(a.root, a.name)
    lines = []
    try:
        with open(p.stream, "rb") as f:
            for raw in f:
                try:
                    ev = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                t = ev.get("type")
                if t == "assistant":
                    for b in (ev.get("message") or {}).get("content") or []:
                        if b.get("type") == "tool_use":
                            detail = ""
                            if a.detail:
                                detail = " " + json.dumps(b.get("input"), ensure_ascii=False)[:a.detail]
                            lines.append("tool  %s%s" % (b.get("name"), detail))
                        elif b.get("type") == "text" and a.detail:
                            lines.append("text  %s" % b["text"][:a.detail].replace("\n", " / "))
                elif t == "user" and ev.get("isReplay"):
                    lines.append("MESSAGE delivered")
                elif t == "result":
                    lines.append("RESULT %s" % ("error" if ev.get("is_error") else "ok"))
    except IOError:
        sys.exit("no stream for %r yet" % a.name)
    for line in lines[-a.n:]:
        print(line)


def cmd_stop(a):
    targets = names(a.root) if a.all else [a.name]
    if not targets or targets == [None]:
        sys.exit("give a NAME or --all")
    for n in targets:
        p = Paths(a.root, n)
        if not driver_alive(p):
            print("%s: no driver running" % n)
            continue
        with open(p.stop, "w") as f:
            f.write(now_iso())
        for _ in range(120):
            if not driver_alive(p) and not os.path.exists(p.lock):
                break
            time.sleep(0.25)
        print("%s: %s" % (n, "stopped" if not os.path.exists(p.lock) else "stop requested (driver still closing)"))


def cmd_usage(a):
    tot = {"in": 0, "out": 0, "cost": 0.0}
    print("%-16s %6s %14s %12s %10s" % ("name", "turns", "input(+cache)", "output", "cost"))
    for n in names(a.root):
        st = read_json(Paths(a.root, n).state) or {}
        u = st.get("usage") or {}
        i = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        o = u.get("output_tokens", 0)
        c = st.get("cost_usd", 0.0)
        tot["in"] += i
        tot["out"] += o
        tot["cost"] += c
        print("%-16s %6d %14d %12d %10s" % (n, st.get("turns", 0), i, o, "$%.2f" % c))
    print("%-16s %6s %14d %12d %10s" % ("TOTAL", "", tot["in"], tot["out"], "$%.2f" % tot["cost"]))


def main():
    utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.environ.get("DRIVE_ROOT") or
                    os.path.join(os.path.dirname(os.path.abspath(__file__)), "run"),
                    help="run folder (default: run/ next to this script)")
    sub = ap.add_subparsers(dest="cmd")

    s = sub.add_parser("say", help="deliver a message (starts or resumes the session if needed)")
    s.add_argument("name")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--text")
    g.add_argument("--file", help="read the message from a UTF-8 file")
    s.add_argument("--cwd", help="working folder of the session (first message only)")
    s.add_argument("--model", help="opus / sonnet / haiku / full id (required on the first message)")
    s.add_argument("--permission-mode", help="default: auto")
    s.add_argument("--disallow", help="comma list of tools to remove (default: %s)" % ",".join(DEFAULT_DISALLOWED))
    s.add_argument("--allow", help="comma list of extra allowed tool rules")
    s.add_argument("--add-dir", action="append", help="extra folder the session may access (repeatable)")
    s.add_argument("--watch", action="append", help="folder whose new files are reported by `wait` (repeatable)")
    s.add_argument("--deny", action="append",
                   help="folder (or glob) the session may not read or write; enforced (repeatable)")
    s.add_argument("--deny-write", action="append",
                   help="folder (or glob) the session may read but not write; enforced (repeatable)")
    s.add_argument("--env", action="append", metavar="KEY=VALUE",
                   help="environment variable for the session's process (repeatable)")
    s.add_argument("--effort")
    s.add_argument("--extra", nargs=argparse.REMAINDER, help="everything after this is passed to claude as is")
    s.set_defaults(fn=cmd_say)

    s = sub.add_parser("config", help="show or change what a session is blocked from")
    s.add_argument("name")
    s.add_argument("--deny", action="append")
    s.add_argument("--deny-write", action="append")
    s.add_argument("--allow-again", action="append", help="remove a path from both block lists")
    s.add_argument("--watch", action="append")
    s.set_defaults(fn=cmd_config)

    s = sub.add_parser("wait", help="block until something happens, print it, exit")
    s.add_argument("--timeout", type=int, default=1800)
    s.add_argument("--names", help="comma list: only events of these sessions")
    s.add_argument("--stall-minutes", type=int, default=45,
                   help="report a running session that has been silent this long (0 = never)")
    s.set_defaults(fn=cmd_wait)

    s = sub.add_parser("status", help="one line per session")
    s.add_argument("name", nargs="?")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("peek", help="what a session did recently (tool names; --detail N adds N chars)")
    s.add_argument("name")
    s.add_argument("-n", type=int, default=15)
    s.add_argument("--detail", type=int, default=0)
    s.set_defaults(fn=cmd_peek)

    s = sub.add_parser("stop", help="kill a running turn; the session can be resumed with `say`")
    s.add_argument("name", nargs="?")
    s.add_argument("--all", action="store_true")
    s.set_defaults(fn=cmd_stop)

    s = sub.add_parser("usage", help="tokens and cost per session")
    s.set_defaults(fn=cmd_usage)

    s = sub.add_parser("_daemon")
    s.add_argument("name")
    s.set_defaults(fn=cmd_daemon)

    a = ap.parse_args()
    if not getattr(a, "fn", None):
        ap.print_help()
        return
    a.fn(a)


if __name__ == "__main__":
    main()
