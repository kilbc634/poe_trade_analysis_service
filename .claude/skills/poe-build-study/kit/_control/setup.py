"""Controller: create the unit workspaces and stamp each researcher's brief. Python 3.8+.

    python setup.py --realm poe2 --skills "<project>\\.claude\\skills" --pob-entry "<...>\\pob2-headless"
                    --units alpha,bravo,charlie [--premise PREMISE.md] [--slot-limit 12] [--max-waves 3]
                    [--launch-gap 300]
    python setup.py --rebrief            # rewrite only the BRIEF.md files, after editing the template or premise

One unit = one sample character = one researcher. Unit names are lower-case ASCII (they become folder and
PoB slot names); do not number them, a number tells the researcher that there are others.
After this, put each character's build file at units\\<unit>\\pob\\original.xml (see SKILL.md) before launching.
"""
import argparse, os, re, sys, time
from common import HERE, LAB, REALMS, base_values, load, read, render, save, unit_dir, utf8, write


def main():
    utf8()
    ap = argparse.ArgumentParser()
    ap.add_argument("--realm", choices=sorted(REALMS))
    ap.add_argument("--skills", help="absolute path of the project's skills directory")
    ap.add_argument("--pob-entry", help="absolute path of the headless PoB entry folder for this realm")
    ap.add_argument("--units", help="comma-separated unit names")
    ap.add_argument("--premise", default=os.path.join(HERE, "PREMISE.md"))
    ap.add_argument("--slot-limit", type=int, default=12, help="PoB slots allowed to run at the same time")
    ap.add_argument("--max-waves", type=int, default=3)
    ap.add_argument("--launch-gap", type=int, default=300,
                    help="seconds that must pass between starting one researcher and the next")
    ap.add_argument("--rebrief", action="store_true")
    a = ap.parse_args()

    st = load("state.json")
    if a.rebrief:
        if not st:
            sys.exit("nothing to rebrief: run setup.py with --realm/--skills/--pob-entry/--units first")
    else:
        if st:
            sys.exit("state.json already exists (units: %s). Use --rebrief, or start a new lab folder." % ", ".join(st["units"]))
        for k in ("realm", "skills", "pob_entry", "units"):
            if not getattr(a, k):
                sys.exit("--%s is required" % k.replace("_", "-"))
        units = [u.strip() for u in a.units.split(",") if u.strip()]
        bad = [u for u in units if not re.match(r"^[a-z][a-z0-9\-]{1,19}$", u) or re.search(r"\d", u)]
        if bad or len(set(units)) != len(units):
            sys.exit("unit names must be unique, lower-case letters and hyphens only, no digits: %s" % (bad or units))
        if not os.path.isdir(a.skills):
            sys.exit("skills directory not found: %s" % a.skills)
        if not os.path.isfile(os.path.join(a.pob_entry, "slot.py")):
            sys.exit("no slot.py in the PoB entry folder: %s" % a.pob_entry)
        st = {"realm": a.realm, "skills": os.path.abspath(a.skills), "pob_entry": os.path.abspath(a.pob_entry),
              "units": units, "slot_limit": a.slot_limit, "max_waves": a.max_waves, "launch_gap": a.launch_gap,
              "created": time.time()}

    premise = re.sub(r"(?s)<!--.*?-->", "", read(a.premise)).strip()
    left = re.findall(r"<<[^>]*>>", premise)
    if left:
        sys.exit("the premise still has unfilled placeholders: %s" % ", ".join(sorted(set(left))[:6]))
    if not premise:
        premise = "（使用者沒有另外提供背景說明。）"

    for u in st["units"]:
        for d in ("notes", os.path.join("notes", "raw"), "pob", "docs", "scratch", "review", "seminar", "inbox", "outbox"):
            os.makedirs(unit_dir(u, d), exist_ok=True)
        doc = unit_dir(u, "docs", "build_info.md")
        if not os.path.exists(doc):
            write(doc, "")
        write(unit_dir(u, "BRIEF.md"), render("BRIEF.md", dict(base_values(st, u), PREMISE=premise)))
    os.makedirs(os.path.join(LAB, "tools", ".state"), exist_ok=True)
    if not a.rebrief:
        save("state.json", st)
        save("swarm.json", {u: {"stage": "researching", "wave": 0, "alive": [1, 2, 3], "ended": {}, "history": []} for u in st["units"]})
    print("units ready: %s" % ", ".join(st["units"]))
    print("next: put each character at units\\<unit>\\pob\\original.xml, then launch the researchers ONE AT A TIME,")
    print("      %d s apart (agent.py refuses to start the next one earlier), each with" % st.get("launch_gap", 300))
    print("      python agent.py say <unit> \"<the text after ::>\"")
    for u in st["units"]:
        print("LAUNCH %s :: 你是一位研究員。請先完整閱讀 %s 再開始。" % (u, unit_dir(u, "BRIEF.md")))


if __name__ == "__main__":
    main()
