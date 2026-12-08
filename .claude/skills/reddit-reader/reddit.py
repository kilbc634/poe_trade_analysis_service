"""Open a real, logged-in browser window on Reddit and hand it over. Python 3.8+, stdlib only; drives `playwright-cli`.

This script is only the gate. It opens a headed browser (session name: reddit), injects the saved login
state and tells you whether the window is usable. After READY you drive that session yourself:

  playwright-cli -s=reddit goto "https://old.reddit.com/r/PathOfExile2/"
  playwright-cli -s=reddit --raw run-code --filename=<this dir>/snippets/thread.js

  python reddit.py open      open the window, inject the saved login, report READY / NEED_LOGIN / BLOCKED
  python reddit.py save      after the user logged in (or cleared a verification) by hand: store the login state
  python reddit.py status    report the state of the page the window is on right now, without navigating
  python reddit.py close     store the refreshed login state and close the window

Always headed: Reddit refuses headless browsers even when they carry a valid login.
"""
import io, json, os, subprocess, sys, tempfile, time

SESSION = "reddit"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))            # project root (holds .gitignore)
STATE = os.path.join(ROOT, ".reddit_state.json")                         # gitignored; never print its contents
WORK = os.path.join(tempfile.gettempdir(), "reddit_reader_pw")           # playwright-cli drops snapshots in cwd
HOME = "https://old.reddit.com/"

STATUS_JS = """() => ({
  url: location.href,
  wall: (document.body.innerText.slice(0, 600).match(/Prove your humanity|blocked by network security|Just a moment|whoa there, pardner/i) || [null])[0],
  login: /^\\/login/.test(location.pathname),
  loggedIn: !!document.querySelector('form.logout, #expand-user-drawer-button')
})"""


def pw(*args):
    os.makedirs(WORK, exist_ok=True)
    r = subprocess.run(["playwright-cli", "-s=" + SESSION, *args], cwd=WORK, capture_output=True, text=True)
    return (r.stdout or "") + (r.stderr or "")


def is_open():
    return SESSION in pw("list")


def page_state():
    out = pw("--raw", "eval", STATUS_JS)
    try:
        return json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        raise SystemExit("could not read the page (is the window still open?):\n" + out[-400:])


def verdict(st):
    """READY / NEED_LOGIN / BLOCKED for the page the window is on."""
    if st["wall"]:
        return "BLOCKED", ("Reddit is showing \"%s\". Do not try to get past it. Ask the user to deal with it in the "
                           "window; when it is cleared and they are logged in, run `python reddit.py save`." % st["wall"])
    if st["login"] or not st["loggedIn"]:
        return "NEED_LOGIN", ("the window is not logged in. Ask the user to log in to Reddit in that window, "
                              "then run `python reddit.py save`.")
    return "READY", "logged in. Drive the session with `playwright-cli -s=reddit …`; finish with `python reddit.py close`."


def save_state():
    pw("state-save", STATE)
    os.chmod(STATE, 0o600)


def cmd_open():
    had_state = os.path.exists(STATE)
    if not is_open():
        pw("open", "--headed", "about:blank")          # headed, always
        if had_state:
            pw("state-load", STATE)
    pw("goto", HOME)
    time.sleep(2.5)
    code, msg = verdict(page_state())
    if code == "READY":
        save_state()
    elif code == "NEED_LOGIN" and not had_state:
        msg = "no saved login state yet; " + msg
    print("%s: %s" % (code, msg))


def cmd_save():
    if not is_open():
        raise SystemExit("NOT_OPEN: nothing to save, the window is closed.")
    pw("goto", HOME)
    time.sleep(2.5)
    code, msg = verdict(page_state())
    if code != "READY":
        raise SystemExit("%s: nothing was saved. %s" % (code, msg))
    save_state()
    print("SAVED: login state stored in .reddit_state.json (gitignored, owner-only). The window is READY.")


def cmd_status():
    if not is_open():
        print("NOT_OPEN: the window is closed. Run `python reddit.py open`."); return
    st = page_state()
    print("%s: %s\n  page: %s" % (*verdict(st), st["url"][:120]))


def cmd_close():
    if not is_open():
        print("already closed"); return
    try:
        if verdict(page_state())[0] == "READY":
            save_state()
    except SystemExit:
        pass
    pw("close")
    print("closed")


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    cmds = {"open": cmd_open, "save": cmd_save, "status": cmd_status, "close": cmd_close}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        print(__doc__); return
    cmds[sys.argv[1]]()


if __name__ == "__main__":
    main()
