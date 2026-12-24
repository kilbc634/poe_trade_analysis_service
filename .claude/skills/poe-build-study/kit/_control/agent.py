#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""agent.py -- start or message this lab's researchers through drive.py, with the right flags.

    python agent.py say <unit> "<the LAUNCH / SEND line, as printed by the other scripts>"
    python agent.py bee <unit> <1|2|3> "<the LAUNCH beeN line printed by swarm.py open>"
    python agent.py flags <unit>          # show what a researcher of this unit is launched with
    python agent.py open-seminar          # let every researcher read seminar\\ from its next start on

Models: researchers run on RESEARCHER_MODEL, reviewers on BEE_MODEL (edit below, or set the
environment variable AGENT_MODEL to force one model for everything, e.g. for a rehearsal).
A reviewer's session is named bee-<unit>-w<wave>-b<k>; that is the name drive.py reports.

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
    deny += (c.load("private_paths.json", {}) or {}).get("deny", [])
    return {"cwd": ws, "model": RESEARCHER_MODEL, "add_dir": [proj], "watch": [os.path.join(ws, "outbox")],
            "deny": deny, "deny_write": [proj]}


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
    deny += (c.load("private_paths.json", {}) or {}).get("deny", [])
    return {"cwd": cwd, "model": BEE_MODEL, "add_dir": [proj], "watch": [], "deny": deny, "deny_write": [proj]}


def start_args(f):
    args = ["--cwd", f["cwd"], "--model", os.environ.get("AGENT_MODEL") or f["model"]]
    for key, flag in (("add_dir", "--add-dir"), ("watch", "--watch"), ("deny", "--deny"),
                      ("deny_write", "--deny-write")):
        for v in f[key]:
            args += [flag, v]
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
        unit, text = a[1], a[2]
        c.need_unit(st, unit)
        args = ["say", unit, "--text", text]
        if is_new(unit):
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
        for u in st["units"]:
            drive("config", u, "--allow-again", os.path.join(c.LAB, "seminar"))
    else:
        sys.exit("unknown command %r" % a[0])


if __name__ == "__main__":
    main()
