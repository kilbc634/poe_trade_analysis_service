#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""agent.py -- start or message this lab's researchers through drive.py, with the right flags.

    python agent.py say <unit> "<the LAUNCH / SEND line, as printed by the other scripts>" [--force]
    python agent.py bee <unit> <1|2|3> "<the LAUNCH beeN line printed by swarm.py open>"
    python agent.py flags <unit>          # show what a researcher of this unit is launched with
    python agent.py open-seminar          # discussion stage: open seminar\\ and the other units' workspaces
                                          # (not their seminar\\ drafts) to every researcher, from its next start on

Models: researchers run on RESEARCHER_MODEL, reviewers on BEE_MODEL (edit below, or set the
environment variable AGENT_MODEL to force one model for everything, e.g. for a rehearsal).
A reviewer's session is named bee-<unit>-w<wave>-b<k>; that is the name drive.py reports.

Researchers are started one at a time: the first `say` to a unit is refused (exit 3, "WAIT <seconds>")
when the previous researcher was started less than the lab's launch gap ago (setup.py --launch-gap,
300 s by default). The first minutes of a researcher are its busiest on the wiki and poe.ninja, so
starting them together makes them queue on each other. --force skips the check. Reviewers are not held.

The first `say` to a unit starts its researcher as an independent Claude Code process:
  - working folder = the unit's workspace (outside the project: no git status, project CLAUDE.md or
    memory index is loaded);
  - the project folder is attached with --add-dir, so its skills are listed and loadable;
  - new files in the unit's outbox\\ are reported by `drive.py wait`;
  - a block list (enforced by Claude Code, not just requested in the brief).
Everything else (status, wait, stop, usage) is plain drive.py.
"""
import json
import os
import re
import subprocess
import sys
import time

import common as c

DRIVE = os.path.join(c.HERE, "drive.py")
HOME_PROJECTS = os.path.join(os.path.expanduser("~"), ".claude", "projects")
RESEARCHER_MODEL = "opus"
BEE_MODEL = "sonnet"


def project_dir(st):
    # .../<project>/.claude/skills -> .../<project>
    return os.path.dirname(os.path.dirname(os.path.normpath(st["skills"])))


def transcript_key(path):
    """The folder name Claude Code stores a working folder's sessions under."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.normpath(path))


def researcher_flags(st, unit):
    others = [u for u in st["units"] if u != unit]
    ws = c.unit_dir(unit)
    proj = project_dir(st)
    deny = [c.HERE, os.path.join(c.LAB, "seminar")]
    deny += [c.unit_dir(o) for o in others]
    deny += [os.path.join(st["skills"], "poe-build-study"), os.path.join(st["skills"], "poe-build-lab")]
    # conversation records: the coordinator's (it runs in the project folder), every other unit's
    # (and their reviewers'), and this unit's own reviewers'
    deny.append(os.path.join(HOME_PROJECTS, transcript_key(proj)))
    deny += [os.path.join(HOME_PROJECTS, transcript_key(c.unit_dir(o)) + "*", "**") for o in others]
    deny.append(os.path.join(HOME_PROJECTS, transcript_key(os.path.join(ws, "review")) + "*", "**"))
    deny += shared_deny(proj)
    return {"cwd": ws, "model": RESEARCHER_MODEL, "add_dir": [proj], "watch": [os.path.join(ws, "outbox")],
            "deny": deny, "deny_write": [proj], "env": {"GIT_DIR": empty_git_dir(), "GATE_ID": unit}}


def shared_deny(proj):
    """Blocked for everyone: the project's git data and the coordinator's own scratch locations."""
    return [os.path.join(proj, ".git")] + (c.load("private_paths.json", {}) or {}).get("deny", [])


def empty_git_dir():
    """An empty git repository that every agent's git is pointed at (GIT_DIR).

    The project folder is attached to each agent, and its git history (commit messages, old versions of
    files, including ones the block list hides) is not something path rules can cover: `git log` names no
    path. With GIT_DIR set, any git command lands in this empty repository instead, wherever it is run.
    Comparing two files with `git diff --no-index`, which the PoB skills rely on, needs no repository and
    keeps working.
    """
    d = os.path.join(c.HERE, "run", "_nogit")
    if not os.path.isfile(os.path.join(d, "HEAD")):
        os.makedirs(d, exist_ok=True)
        subprocess.call(["git", "init", "-q", "--bare", d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return d


def bee_name(unit, wave, k):
    return "bee-%s-w%02d-b%d" % (unit, wave, k)


def bee_dir(unit, wave, k):
    return c.unit_dir(unit, "review", "wave%02d" % wave, "tmp_b%d" % k)


def bee_flags(st, unit, wave, k):
    """A reviewer works on one unit: it may read that unit's workspace, nothing of anyone else."""
    others = [u for u in st["units"] if u != unit]
    proj = project_dir(st)
    cwd = bee_dir(unit, wave, k)       # its own folder, so its conversation record is separate too
    deny = [c.HERE, os.path.join(c.LAB, "seminar")]
    deny += [c.unit_dir(o) for o in others]
    deny += [os.path.join(st["skills"], "poe-build-study"), os.path.join(st["skills"], "poe-build-lab")]
    deny.append(os.path.join(HOME_PROJECTS, transcript_key(proj)))
    deny += [os.path.join(HOME_PROJECTS, transcript_key(c.unit_dir(o)) + "*", "**") for o in others]
    deny.append(os.path.join(HOME_PROJECTS, transcript_key(c.unit_dir(unit))))          # the researcher's
    deny += [os.path.join(HOME_PROJECTS, transcript_key(bee_dir(unit, wave, j)))        # the other reviewers'
             for j in (1, 2, 3) if j != k]
    deny += shared_deny(proj)
    return {"cwd": cwd, "model": BEE_MODEL, "add_dir": [proj], "watch": [], "deny": deny, "deny_write": [proj],
            "env": {"GIT_DIR": empty_git_dir(), "GATE_ID": bee_name(unit, wave, k)}}


def start_args(f):
    args = ["--cwd", f["cwd"], "--model", os.environ.get("AGENT_MODEL") or f["model"]]
    for key, flag in (("add_dir", "--add-dir"), ("watch", "--watch"), ("deny", "--deny"),
                      ("deny_write", "--deny-write")):
        for v in f[key]:
            args += [flag, v]
    for k, v in sorted((f.get("env") or {}).items()):
        args += ["--env", "%s=%s" % (k, v)]
    return args


def is_new(name):
    return not os.path.isfile(os.path.join(c.HERE, "run", name, "config.json"))


def drive(*args):
    return subprocess.call([sys.executable, DRIVE] + list(args))


def main():
    c.utf8()
    st = c.state()
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    if a[0] == "flags":
        c.need_unit(st, a[1])
        print(json.dumps(researcher_flags(st, a[1]), ensure_ascii=False, indent=1))
    elif a[0] == "say":
        force = "--force" in a
        a = [x for x in a if x != "--force"]
        unit, text = a[1], a[2]
        c.need_unit(st, unit)
        args = ["say", unit, "--text", text]
        if is_new(unit):
            gap = st.get("launch_gap", 300)
            log = c.load("launches.json", {}) or {}
            last = max(log.values()) if log else 0
            left = last + gap - time.time()
            if left > 0 and not force:
                print("WAIT %d :: the previous researcher was started %d s ago; researchers start %d s apart. "
                      "Try again then (or --force)." % (left + 1, time.time() - last, gap))
                sys.exit(3)
            log[unit] = time.time()
            c.save("launches.json", log)
            f = researcher_flags(st, unit)
            if not os.path.isdir(f["watch"][0]):
                os.makedirs(f["watch"][0])
            args += start_args(f)
        sys.exit(drive(*args))
    elif a[0] == "bee":
        unit, k, text = a[1], int(a[2]), a[3]
        c.need_unit(st, unit)
        wave = (c.load("swarm.json") or {}).get(unit, {}).get("wave", 0)
        if wave < 1:
            sys.exit("%s has no open wave: run swarm.py open %s first" % (unit, unit))
        name = bee_name(unit, wave, k)
        args = ["say", name, "--text", text]
        if is_new(name):
            f = bee_flags(st, unit, wave, k)
            if not os.path.isdir(f["cwd"]):
                os.makedirs(f["cwd"])
            args += start_args(f)
        sys.exit(drive(*args))
    elif a[0] == "open-seminar":
        # Discussion stage: researchers may read the public area and each other's workspaces
        # ("可以讀，不可以改" in MSG_REPORT.md). What stays closed:
        #   - each other's seminar\ subfolder, where positions and rebuttals are drafted before
        #     seminar.py publishes them together;
        #   - each other's inbox\, the controller's instructions to that one person. Nobody else needs
        #     them, and the ones sent to a researcher who is leaving would give the rules away;
        #   - everybody's conversation records.
        for u in st["units"]:
            if is_new(u):
                print("%s: never started, nothing to change" % u)
                continue
            args = ["config", u, "--allow-again", os.path.join(c.LAB, "seminar")]
            for o in st["units"]:
                if o != u:
                    args += ["--allow-again", c.unit_dir(o), "--deny", c.unit_dir(o, "seminar"),
                             "--deny", c.unit_dir(o, "inbox")]
            drive(*args)
    else:
        sys.exit("unknown command %r" % a[0])


if __name__ == "__main__":
    main()
