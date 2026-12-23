"""Controller: one-screen status of the lab. Python 3.8+.

    python status.py [tail_chars=500] [--watch <dir> ...]

Per unit: whether the character file is in place, size and age of the document, review stage, last inbox
message, and the tail of its journal. Then the PoB slot list (running ones count against the limit), and
for every --watch directory the files created there since the lab was set up (use it for places nobody
should write to: the PoB install folder, the user's Builds folder, the PoB entry's output folder).
"""
import glob, os, subprocess, sys, time
from common import load, read, state, unit_dir, utf8


def age(p):
    return "%d min ago" % ((time.time() - os.path.getmtime(p)) / 60) if os.path.exists(p) else "-"


def main():
    utf8()
    args = sys.argv[1:]
    watch = [args[i + 1] for i, x in enumerate(args) if x == "--watch" and i + 1 < len(args)]
    nums = [x for x in args if x.isdigit()]
    tail = int(nums[0]) if nums else 500
    st = state(); sw = load("swarm.json") or {}
    print("now %s | lab set up %d min ago | realm %s" % (time.strftime("%H:%M"), (time.time() - st["created"]) / 60, st["realm"]))
    for u in st["units"]:
        r = sw.get(u, {})
        doc = unit_dir(u, "docs", "build_info.md")
        orig = glob.glob(unit_dir(u, "pob", "original.*"))
        box = sorted(glob.glob(unit_dir(u, "inbox", "*.md")))
        print("\n== %s | stage %s, wave %s, live bees %s" % (u, r.get("stage", "?"), r.get("wave", "?"), r.get("alive", "?")))
        print("   character file: %s | document: %d chars, changed %s | last inbox: %s" % (
            os.path.basename(orig[0]) if orig else "MISSING", len(read(doc)), age(doc), os.path.basename(box[-1]) if box else "-"))
        j = unit_dir(u, "notes", "journal.md")
        if tail and os.path.exists(j):
            print("   journal (changed %s) tail:\n%s" % (age(j), "\n".join("      " + x for x in read(j)[-tail:].splitlines())))
    print("\n== PoB slots")
    try:
        out = subprocess.run([sys.executable, os.path.join(st["pob_entry"], "slot.py"), "list"], capture_output=True, timeout=60,
                             cwd=st["pob_entry"]).stdout.decode("utf-8", "replace")
        print(out.rstrip())
        print("running: %d / limit %d" % (sum(1 for x in out.splitlines()[1:] if " running" in x), st["slot_limit"]))
    except Exception as e:
        print("could not read the slot list: %s" % e)
    for w in watch:
        new = [os.path.basename(x) for x in glob.glob(os.path.join(w, "*")) if os.path.getmtime(x) > st["created"]]
        print("\n== new in %s since setup: %s" % (w, new or "none"))


if __name__ == "__main__":
    main()
