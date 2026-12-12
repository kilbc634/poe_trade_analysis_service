"""Sync an in-game PoE2 character into the build loaded in a PoB (PoE2) slot.

Run it from the pob2-headless entry folder (it imports slot.py from there):

    python "<skill>/scripts/sync_character.py" --list
    python "<skill>/scripts/sync_character.py" --slot NAME --character CHARNAME
           [--build "…\\Builds\\x.xml"]   load this file into the slot first (import INTO it: keeps the Config tab)
           [--new]                        start from a blank build instead
                                          (neither: import into whatever the slot holds now)
           [--save  "…\\Builds\\x.xml"]   write the result (an existing file is backed up to .pob2-operator/sync/)

What it does and why is documented in references/character-sync.md. In short: PoB's own
download code does not exist headless, so the character JSON is fetched here and handed to
PoB's ImportTab functions -- the same code the Import tab's buttons run.

It only syncs. It does not touch the main-skill choice or Config values; the report prints
what changed so you can decide (see "匯入後要檢查的事" in the doc).

The stored access token is used for read-only requests. It is never printed, never
written anywhere, and never refreshed (a refresh would log the user's PoB out).
"""
import argparse
import datetime
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SETTINGS = os.path.join(os.path.expanduser("~"), "Documents", "Path of Building (PoE2)", "Settings.xml")
API = "https://api.pathofexile.com/character/poe2"      # PoB-PoE2's Import tab has this one realm


def say(*parts):
    print(*parts)
    sys.stdout.flush()


def find_entry(explicit):
    for cand in (explicit, os.environ.get("POB2_HEADLESS"), os.getcwd()):
        slot_py = os.path.join(cand, "slot.py") if cand else None
        if not (slot_py and os.path.isfile(slot_py)):
            continue
        # the PoE1 entry (pob-headless) has a slot.py too; it must not be driven from here
        if ".pob2-operator" not in open(slot_py, encoding="utf-8").read():
            sys.exit("%s is not a pob2-headless entry (it looks like the PoE1 one). Run this from pob2-headless." % cand)
        return os.path.abspath(cand)
    sys.exit("cannot find the pob2-headless entry: run this from that folder, or pass --entry / set POB2_HEADLESS")


def stored_login():
    """(token or None, seconds left). The token never leaves this process."""
    try:
        text = open(SETTINGS, encoding="utf-8").read()
    except OSError:
        return None, -1
    tag = re.search(r"<Accounts[^>]*>", text)
    if not tag:
        return None, -1
    tok = re.search(r'lastToken="([^"]*)"', tag.group(0))
    exp = re.search(r'tokenExpiry="([^"]*)"', tag.group(0))
    left = int(float(exp.group(1))) - int(time.time()) if exp and exp.group(1) else -1
    return (tok.group(1) if tok and tok.group(1) else None), left


def http_get(url, token, version):
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token, "User-Agent": "Path of Building/" + version,
        "Accept": "application/json"})
    return urllib.request.urlopen(req, timeout=40).read().decode("utf-8")


STATE_LUA = r'''
local o = build.calcsTab.mainOutput or {}
local env = build.calcsTab.mainEnv
local sk = env and env.player and env.player.mainSkill
local ge = sk and sk.activeEffect and sk.activeEffect.grantedEffect
local w = build.controls.warnings
local warn = {}
for _, l in ipairs((w and w.lines) or {}) do warn[#warn + 1] = (tostring(l):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", "")) end
local n = 0
for _ in pairs(build.itemsTab.items) do n = n + 1 end
local used, asc, _, _, w1, w2 = build.spec:CountAllocNodes()
return string.format("level %s %s/%s | tree %s | points %d (+%d ascendancy, weapon sets %d/%d) | main skill: %s (group %s of %d) | TotalDPS %.0f | Life %.0f | Mana %.0f | Spirit %.0f | res %s/%s/%s/%s | items in list %d | warnings: %s",
  tostring(build.characterLevel), tostring(build.spec.curClassName), tostring(build.spec.curAscendClassName), tostring(build.spec.treeVersion),
  used, asc, w1, w2, tostring(ge and ge.name), tostring(build.mainSocketGroup), #build.skillsTab.socketGroupList,
  o.TotalDPS or 0, o.Life or 0, o.Mana or 0, o.Spirit or 0,
  tostring(o.FireResist), tostring(o.ColdResist), tostring(o.LightningResist), tostring(o.ChaosResist),
  n, #warn == 0 and "none" or table.concat(warn, " / "))
'''

# The checkboxes are the Import tab's own ("Delete jewels / skills / equipment"); the two
# functions read them instead of taking arguments.
IMPORT_LUA = r'''
local dkjson = require "dkjson"
local c = dkjson.decode(@JSON@).character
local tab = build.importTab
tab.controls.charImportTreeClearJewels.state = true
tab.controls.charImportItemsClearItems.state = true
tab.controls.charImportItemsClearSkills.state = true
tab:ImportPassiveTreeAndJewels(c)
tab:ImportItemsAndSkills(c)
build.buildFlag = true; runCallback("OnFrame")

-- how much of the game's passive list actually ended up allocated
local spec, p = build.spec, c.passives
local total, ok, unknown, dropped = 0, 0, {}, {}
local function check(list)
  for _, id in ipairs(list or {}) do
    total = total + 1
    local node = spec.nodes[id]
    if not node then unknown[#unknown + 1] = tostring(id)
    elseif not node.alloc then dropped[#dropped + 1] = tostring(node.dn)
    else ok = ok + 1 end
  end
end
check(p.hashes)
for _, list in pairs(p.specialisations or {}) do check(list) end
local lines = { string.format("TREE passives from the game %d | allocated %d | dropped as unconnected %d | ids unknown to PoB's tree %d",
  total, ok, #dropped, #unknown) }
if #unknown > 0 then lines[#lines + 1] = "TREE unknown ids: " .. table.concat(unknown, ", ") end
if #dropped > 0 then lines[#lines + 1] = "TREE dropped: " .. table.concat(dropped, "; ", 1, math.min(#dropped, 12)) .. (#dropped > 12 and " ..." or "") end
local q = {}
for _, s in ipairs(p.quest_stats or {}) do q[#q + 1] = tostring(s) end
local on = 0
for k, v in pairs(build.configTab.input) do if k:find("^quest") and v and v ~= "None" then on = on + 1 end end
lines[#lines + 1] = string.format("QUEST the game reported %d line(s): %s | quest options switched on in Config: %d | resistance penalty %s (PoB's guess: %s)",
  #q, #q > 0 and table.concat(q, " / ") or "-", on, tostring(build.configTab.input.resistancePenalty), tostring(build.Act))
return table.concat(lines, "\n")
'''


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description="Sync an in-game PoE2 character into the build loaded in a PoB (PoE2) slot.")
    ap.add_argument("--list", action="store_true", help="list the account's characters and stop")
    ap.add_argument("--slot", default=os.environ.get("POB2_SLOT"))
    ap.add_argument("--character", help="exact character name")
    ap.add_argument("--build", help="build xml to load into the slot first")
    ap.add_argument("--new", action="store_true", help="start from a blank build")
    ap.add_argument("--save", help="write the synced build to this xml (ASCII file name)")
    ap.add_argument("--entry", help="pob2-headless folder (default: current directory or POB2_HEADLESS)")
    args = ap.parse_args()
    if not args.list and not (args.slot and args.character):
        ap.error("give --list, or --slot and --character")
    if args.build and args.new:
        ap.error("--build and --new exclude each other")

    entry = find_entry(args.entry)
    build_path = os.path.abspath(args.build) if args.build else None      # before anything changes the cwd
    save_path = os.path.abspath(args.save) if args.save else None
    if save_path:
        try:
            os.path.basename(save_path).encode("ascii")
        except UnicodeEncodeError:
            say("BAD_SAVE_NAME: PoB's build list cannot display non-ASCII file names; pick an English file name.")
            return 2
    sys.path.insert(0, entry)
    from pob import install_version
    from slot import Slot, SlotError, lua_quote

    token, left = stored_login()
    if not (token and left >= 120):
        say("LOGIN_UNAVAILABLE: %s. Ask the user to open PoB (PoE2) > Import/Export Build and authorise / press Import once "
            "(PoB renews its login and stores it), then run this again." % ("no stored login in PoB (PoE2)" if not token else "stored login expired"))
        return 3
    say("stored PoB (PoE2) login: present, %d s left" % left)
    version = install_version() or "?"

    try:
        if args.list:
            chars = json.loads(http_get(API, token, version)).get("characters", [])
            for c in sorted(chars, key=lambda c: -(c.get("level") or 0)):
                say("%-26s lv%-3s %-14s %s%s" % (c.get("name"), c.get("level"), c.get("class"), c.get("league"),
                                               "  (last played)" if c.get("current") else ""))
            return 0

        try:
            slot = Slot(args.slot)
            if build_path:
                slot.load_build(build_path)
            elif args.new:
                slot.eval("newBuild()")
            else:
                # a freshly booted PoB (PoE2) already holds a blank "Unnamed build", so there is always something to import into
                say("importing into the slot's current build:", slot.eval("return tostring(build.buildName)"))
            before = slot.eval("return (function() %s end)()" % STATE_LUA)
        except SlotError as exc:
            say("SLOT_ERROR:", exc)
            return 1

        body = http_get(API + "/" + urllib.parse.quote(args.character), token, version)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            say("RATE_LIMITED: wait %s s before the next request (Retry-After)." % exc.headers.get("Retry-After", "?"))
        elif exc.code in (401, 403):
            say("LOGIN_REFUSED (HTTP %d): the stored login was not accepted. Ask the user to press Import once in PoB (PoE2), then retry." % exc.code)
        elif exc.code == 404:
            say("NO_CHARACTER (HTTP 404): no character named %r on this account. Run --list for the exact names." % args.character)
        else:
            say("HTTP_ERROR %d %s" % (exc.code, exc.read().decode("utf-8", "replace")[:200]))
        return 4
    except urllib.error.URLError as exc:
        say("NETWORK_ERROR", exc.reason)
        return 4

    char = json.loads(body).get("character")
    if not char:
        say("NO_CHARACTER in the response")
        return 5
    say("fetched %s lv%s %s %s (game data version %s) | %s" % (
        char.get("name"), char.get("level"), char.get("class"), char.get("league"),
        (char.get("metadata") or {}).get("version"),
        ", ".join("%s %d" % (k, len(char[k])) for k in ("equipment", "jewels", "skills") if isinstance(char.get(k), list))))

    try:
        report = slot.eval(IMPORT_LUA.replace("@JSON@", lua_quote(body)))
        after = slot.eval("return (function() %s end)()" % STATE_LUA)
        say("before:", before)
        say("after: ", after)
        say(report)
        if re.search(r"dropped as unconnected [1-9]", report):
            say("WARNING: part of the passive tree did not connect and was dropped. This is what a character saved on an OLDER "
                "tree looks like (it has not been re-specced since the tree changed). The numbers above are NOT this character's; tell the user.")
        if save_path:
            if os.path.exists(save_path):
                bdir = os.path.join(entry, ".pob2-operator", "sync")
                os.makedirs(bdir, exist_ok=True)
                stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
                backup = os.path.join(bdir, "%s-%s.xml" % (os.path.splitext(os.path.basename(save_path))[0], stamp))
                shutil.copy2(save_path, backup)
                say("backup:", backup)
            slot.eval("build.buildName = %s" % lua_quote(os.path.splitext(os.path.basename(save_path))[0]).replace("[\n", "[", 1))
            xml = slot.eval('return build:SaveDB("code")')
            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            with open(save_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(xml)
            slot.load_build(save_path)
            say("saved:", save_path)
            say("reloaded:", slot.eval("return (function() %s end)()" % STATE_LUA))
        else:
            say("not saved: the synced build is in slot %s only (pass --save to write a file)" % args.slot)
    except SlotError as exc:
        say("SLOT_ERROR:", exc)
        return 1
    say("next: check the items in references/character-sync.md > 匯入後要檢查的事 before trusting the numbers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
