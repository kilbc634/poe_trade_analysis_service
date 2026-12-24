"""Shared helpers for the controller scripts in _control\\. Python 3.8+, standard library only."""
import io, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.dirname(HERE)
UNITS = os.path.join(LAB, "units")
# Claude Code's own folders: conversation records and scratch space. Agents are kept out of both.
CLAUDE_HOME = os.path.join(os.path.expanduser("~"), ".claude")
CLAUDE_TEMP = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Temp", "claude") \
    if os.name == "nt" else "/tmp/claude"
REALMS = {
    "poe1": {"GAME": "Path of Exile 1", "POB_SKILL": "pob-operator", "POB_STATE": ".pob-operator"},
    "poe2": {"GAME": "Path of Exile 2", "POB_SKILL": "pob2-operator", "POB_STATE": ".pob2-operator"},
}


def utf8():
    for name in ("stdout", "stderr"):
        s = getattr(sys, name)
        if hasattr(s, "buffer"):
            setattr(sys, name, io.TextIOWrapper(s.buffer, encoding="utf-8", errors="replace"))


def read(path, default=""):
    return io.open(path, encoding="utf-8", errors="replace").read() if os.path.isfile(path) else default


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def load(name, default=None):
    p = os.path.join(HERE, name)
    return json.loads(read(p)) if os.path.isfile(p) else default


def save(name, obj):
    write(os.path.join(HERE, name), json.dumps(obj, ensure_ascii=False, indent=1))


def state():
    s = load("state.json")
    if not s:
        sys.exit("no state.json: run setup.py first")
    return s


def unit_dir(unit, *more):
    return os.path.join(UNITS, unit, *more)


def need_unit(st, unit):
    if unit not in st["units"]:
        sys.exit("unknown unit %r (units: %s)" % (unit, ", ".join(st["units"])))


def base_values(st, unit=None):
    v = dict(REALMS[st["realm"]], LAB=LAB, SKILLS=st["skills"], POB_ENTRY=st["pob_entry"],
             CLAUDE_HOME=CLAUDE_HOME, CLAUDE_TEMP=CLAUDE_TEMP)
    if unit:
        v.update(UNIT=unit, WS=unit_dir(unit), SLOT="study-%s" % unit)
    return v


def render(template, values):
    """Fill {KEY} placeholders of templates\\<template>. Every placeholder in the template must have a value."""
    t = read(os.path.join(HERE, "templates", template))
    if not t:
        sys.exit("template missing or empty: %s" % template)
    t = re.sub(r"(?s)<!--.*?-->\n?", "", t)  # notes for whoever maintains the template are not sent
    missing = sorted(set(re.findall(r"\{([A-Z][A-Z0-9_]*)\}", t)) - set(values))
    if missing:
        sys.exit("template %s uses placeholders with no value: %s" % (template, missing))
    return re.sub(r"\{([A-Z][A-Z0-9_]*)\}", lambda m: str(values[m.group(1)]), t)


def inbox(unit, kind, text):
    """Write a message for a researcher into its own inbox and return the path."""
    d = unit_dir(unit, "inbox")
    os.makedirs(d, exist_ok=True)
    n = len([f for f in os.listdir(d) if f.endswith(".md")]) + 1
    path = os.path.join(d, "%02d_%s.md" % (n, kind))
    write(path, text)
    return path


def send(unit, path):
    """The one line the controller passes on (python agent.py say <unit> "<line>"). The text itself stays
    out of the controller's context."""
    print("SEND %s :: 請完整閱讀 %s 並照裡面的指示做。" % (unit, path))


def stamp(t=None):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t or time.time()))
