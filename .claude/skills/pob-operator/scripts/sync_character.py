"""Sync an in-game character into the build loaded in a PoB slot.

Run it from the pob-headless entry folder (it imports slot.py from there):

    python "<skill>/scripts/sync_character.py" --slot NAME --character CHARNAME
           [--build "…\\Builds\\x.xml"]   load this file into the slot first (import INTO it: keeps the Config tab)
           [--save  "…\\Builds\\x.xml"]   write the result (an existing file is backed up to .pob-operator/sync/)
           [--method auto|login|public]   default auto: logged-in import if PoB's stored login is still valid
           [--account "Name#1234"]        needed for the public method (default: the account PoB last used)

What it does and why is documented in references/character-sync.md. In short: PoB's own
download code does not exist headless, so the character JSON is fetched here and handed to
PoB's ImportTab functions -- the same code the Import tab's buttons run.

It only syncs. It does not touch the main-skill choice, Config values or any item text;
the report prints what changed so you can decide (see "匯入後要檢查的事" in the doc).

The stored access token is used for one read-only request. It is never printed, never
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

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.expanduser("~"), "Documents", "Path of Building", "Settings.xml")
# <project>/.claude/skills/pob-operator/scripts -> <project>/.poe_cookies.json
DEFAULT_COOKIES = os.path.normpath(os.path.join(HERE, "..", "..", "..", "..", ".poe_cookies.json"))


def say(*parts):
    print(*parts)
    sys.stdout.flush()


def find_entry(explicit):
    for cand in (explicit, os.environ.get("POB_HEADLESS"), os.getcwd()):
        if cand and os.path.isfile(os.path.join(cand, "slot.py")):
            return os.path.abspath(cand)
    sys.exit("cannot find slot.py: run this from the pob-headless folder, or pass --entry / set POB_HEADLESS")


def stored_login():
    """(token or None, seconds left, last account name or None). The token never leaves this process."""
    try:
        text = open(SETTINGS, encoding="utf-8").read()
    except OSError:
        return None, -1, None
    tag = re.search(r"<Accounts[^>]*>", text)
    if not tag:
        return None, -1, None
    tok = re.search(r'lastToken="([^"]*)"', tag.group(0))
    exp = re.search(r'tokenExpiry="([^"]*)"', tag.group(0))
    acc = re.search(r'lastAccountName="([^"]*)"', tag.group(0))
    left = int(float(exp.group(1))) - int(time.time()) if exp and exp.group(1) else -1
    return (tok.group(1) if tok and tok.group(1) else None), left, (acc.group(1) if acc and acc.group(1) else None)


def browser_user_agent(cookie_file):
    """The project rule: never hard-code a browser User-Agent, read the one saved with the cookies."""
    def find(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if re.search(r"user.?agent|^ua$", k, re.I) and isinstance(v, str):
                    return v
                r = find(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = find(v)
                if r:
                    return r
        return None
    try:
        return find(json.load(open(cookie_file, encoding="utf-8")))
    except (OSError, ValueError):
        return None


def http_get(url, headers):
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=40).read().decode("utf-8")


STATE_LUA = r'''
local o = build.calcsTab.mainOutput or {}
local env = build.calcsTab.mainEnv
local sk = env and env.player and env.player.mainSkill
local ge = sk and sk.activeEffect and sk.activeEffect.grantedEffect
local part = sk and sk.activeEffect and sk.activeEffect.srcInstance and sk.activeEffect.srcInstance.skillPart
local w = build.controls.warnings
local warn = {}
for _, l in ipairs((w and w.lines) or {}) do warn[#warn + 1] = (tostring(l):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", "")) end
local n = 0
for _ in pairs(build.itemsTab.items) do n = n + 1 end
return string.format("level %s | main skill: %s (group %s, part %s) | TotalDPS %.0f | CombinedDPS %.0f | Life %.0f | items in list %d | warnings: %s",
  tostring(build.characterLevel), tostring(ge and ge.name), tostring(build.mainSocketGroup), tostring(part),
  o.TotalDPS or 0, o.CombinedDPS or 0, o.Life or 0, n, #warn == 0 and "none" or table.concat(warn, " / "))
'''

IMPORT_LOGIN_LUA = r'''
local dkjson = require "dkjson"
local c = dkjson.decode(%s).character
local tab = build.importTab
c.passives = c.passives or {}
c.passives.bandit_choice  = c.passives.bandit_choice  or build.configTab.input.bandit or "None"
c.passives.pantheon_major = c.passives.pantheon_major or build.configTab.input.pantheonMajorGod
c.passives.pantheon_minor = c.passives.pantheon_minor or build.configTab.input.pantheonMinorGod
tab:ImportPassiveTreeAndJewels(c, true)
tab:ImportItemsAndSkills(c, true, true, true)
return "imported"
'''

IMPORT_PUBLIC_LUA = r'''
local dkjson = require "dkjson"
local char, pas, itm = dkjson.decode(%s), dkjson.decode(%s), dkjson.decode(%s)
local tab = build.importTab
pas.bandit_choice  = pas.bandit_choice  or build.configTab.input.bandit or "None"
pas.pantheon_major = pas.pantheon_major or build.configTab.input.pantheonMajorGod
pas.pantheon_minor = pas.pantheon_minor or build.configTab.input.pantheonMinorGod
local cd = copyTable(char); cd.passives = pas; cd.jewels = pas.items
tab:ImportPassiveTreeAndJewels(cd, true)
local cd2 = copyTable(char); cd2.equipment = itm.items; cd2.guardian = itm.guardian
tab:ImportItemsAndSkills(cd2, true, true, true)
return "imported"
'''


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description="Sync an in-game character into the build loaded in a PoB slot.")
    ap.add_argument("--slot", default=os.environ.get("POB_SLOT"), required=not os.environ.get("POB_SLOT"))
    ap.add_argument("--character", required=True, help="exact character name")
    ap.add_argument("--account", help='account with its #number, for the public method')
    ap.add_argument("--build", help="build xml to load into the slot first")
    ap.add_argument("--save", help="write the synced build to this xml")
    ap.add_argument("--method", choices=("auto", "login", "public"), default="auto")
    ap.add_argument("--realm", default="pc", choices=("pc", "xbox", "sony"))
    ap.add_argument("--cookies", default=DEFAULT_COOKIES, help="file holding the browser User-Agent (public method)")
    ap.add_argument("--entry", help="pob-headless folder (default: current directory or POB_HEADLESS)")
    args = ap.parse_args()

    entry = find_entry(args.entry)
    build_path = os.path.abspath(args.build) if args.build else None      # before anything changes the cwd
    save_path = os.path.abspath(args.save) if args.save else None
    sys.path.insert(0, entry)
    from slot import Slot, SlotError, lua_quote

    token, left, last_account = stored_login()
    method = args.method
    if method == "auto":
        method = "login" if token and left >= 120 else "public"
    if method == "login" and not (token and left >= 120):
        say("LOGIN_UNAVAILABLE: %s. Ask the user to press Import once in PoB (it renews its login), or use --method public."
            % ("no stored login in PoB" if not token else "stored login expired"))
        return 3
    say("stored PoB login: %s, %s | method: %s" % (
        "present" if token else "none", "%d s left" % left if token else "-", method))

    try:
        slot = Slot(args.slot)
        if build_path:
            slot.load_build(build_path)
        before = slot.eval("return (function() %s end)()" % STATE_LUA)
        version = slot.eval("return tostring(launch.versionNumber)")
    except SlotError as exc:
        say("SLOT_ERROR:", exc)
        return 1

    name_q = urllib.parse.quote(args.character)
    try:
        if method == "login":
            prefix = "" if args.realm == "pc" else args.realm + "/"
            try:
                body = http_get("https://api.pathofexile.com/character/" + prefix + name_q, {
                    "Authorization": "Bearer " + token, "User-Agent": "Path of Building/" + version,
                    "Accept": "application/json"})
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403) and args.method == "auto":
                    say("login import refused (HTTP %d): falling back to the public method" % exc.code)
                    method = "public"
                else:
                    raise
            else:
                char = json.loads(body).get("character")
                if not char:
                    say("NO_CHARACTER in the response")
                    return 5
                say("fetched %s lv%s %s | %s" % (char.get("name"), char.get("level"), char.get("league"), ", ".join(
                    "%s %d" % (k, len(char[k])) for k in ("equipment", "jewels", "wickerman", "guardian")
                    if isinstance(char.get(k), list))))
                lua = IMPORT_LOGIN_LUA % lua_quote(body)
        if method == "public":
            account = args.account or last_account
            if not account:
                say("NO_ACCOUNT: the public method needs --account Name#1234")
                return 2
            ua = browser_user_agent(args.cookies)
            if not ua:
                say("note: no browser User-Agent found in %s; using a generic one (no cookie is sent)" % args.cookies)
                ua = "Mozilla/5.0"
            base = "https://www.pathofexile.com/character-window/"
            hdr = {"User-Agent": ua, "Accept": "application/json"}
            q = {"accountName": account, "realm": args.realm}
            chars = json.loads(http_get(base + "get-characters?" + urllib.parse.urlencode(q), hdr))
            char = next((c for c in chars if c.get("name") == args.character), None)
            if not char:
                say("NO_CHARACTER: %r not on account; found: %s" % (args.character, ", ".join(c.get("name", "?") for c in chars)))
                return 5
            q["character"] = args.character
            time.sleep(1.5)
            passives = http_get(base + "get-passive-skills?" + urllib.parse.urlencode(q), hdr)
            time.sleep(1.5)
            items = http_get(base + "get-items?" + urllib.parse.urlencode(q), hdr)
            say("fetched %s lv%s %s (public profile)" % (char.get("name"), char.get("level"), char.get("league")))
            say("WARNING: the public method has no league-only slots (3.30: the four Viscera/Wickerman slots); "
                "numbers will read low. Tell the user.")
            lua = IMPORT_PUBLIC_LUA % (lua_quote(json.dumps(char)), lua_quote(passives), lua_quote(items))
    except urllib.error.HTTPError as exc:
        say("HTTP_ERROR %d %s" % (exc.code, exc.read().decode("utf-8", "replace")[:200]))
        return 4
    except urllib.error.URLError as exc:
        say("NETWORK_ERROR", exc.reason)
        return 4

    try:
        say(slot.eval(lua))
        slot.recalc()
        after = slot.eval("return (function() %s end)()" % STATE_LUA)
        say("before:", before)
        say("after: ", after)
        if save_path:
            if os.path.exists(save_path):
                bdir = os.path.join(entry, ".pob-operator", "sync")
                os.makedirs(bdir, exist_ok=True)
                stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
                backup = os.path.join(bdir, "%s-%s.xml" % (os.path.splitext(os.path.basename(save_path))[0], stamp))
                shutil.copy2(save_path, backup)
                say("backup:", backup)
            slot.eval("build.buildName = %s" % lua_quote(os.path.splitext(os.path.basename(save_path))[0]).replace("[\n", "[", 1))
            xml = slot.eval('return build:SaveDB("code")')
            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            with open(save_path, "w", encoding="utf-8") as fh:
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
