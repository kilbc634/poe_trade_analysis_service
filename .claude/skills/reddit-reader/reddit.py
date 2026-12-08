"""Open a real, logged-in browser window on Reddit and hand it over. Python 3.8+, stdlib only; drives `playwright-cli`.

This script is only the gate. It opens a headed browser (session name: reddit), injects the saved login
state and tells you whether the window is usable. After READY you drive that session yourself:

  playwright-cli -s=reddit goto "https://old.reddit.com/comments/1yfk8h5/?limit=500&sort=top"
  python reddit.py run thread.js minScore=150 depth=1

  python reddit.py open      open the window, inject the saved login, report READY / NEED_LOGIN / BLOCKED
  python reddit.py save      after the user logged in (or cleared a verification) by hand: store the login state
  python reddit.py status    report the state of the page the window is on right now, without navigating
  python reddit.py close     store the refreshed login state and close the window
  python reddit.py run FILE [key=value …]
                             run a snippet (a `async page => …` file; bare names are looked up in snippets/) on the
                             page the window is on and print what it returns as plain text. key=value pairs are
                             handed to the page as window.__rr first (numbers stay numbers). No shell pipe involved,
                             so it behaves the same in bash and PowerShell.
  python reddit.py text      (filter, bash only) turn the JSON printed by `playwright-cli --raw …` on stdin into text

Always headed: Reddit refuses headless browsers even when they carry a valid login.
"""
import io, json, os, shutil, subprocess, sys, tempfile, time

SESSION = "reddit"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))            # project root (holds .gitignore)
STATE = os.path.join(ROOT, ".reddit_state.json")                         # gitignored; never print its contents
STATUS = os.path.join(HERE, "snippets", "status.js")
WORK = os.path.join(tempfile.gettempdir(), "reddit_reader_pw")           # scratch files only (opts.js for `run`)
HOME = "https://old.reddit.com/"
# On Windows playwright-cli is a .cmd shim: it must be resolved to its full path to be launched without a
# shell, and its arguments pass through cmd.exe - so never hand it JavaScript on the command line, only file paths.
PW = shutil.which("playwright-cli") or "playwright-cli"


def pw(*args):
    # cwd decides which playwright-cli workspace the session belongs to: the nearest parent folder holding a
    # `.playwright` directory, or one shared global workspace when there is none. A session opened in one workspace is
    # invisible from another ("The browser 'reddit' is not open"), so run from the project root - the same place the
    # agent types `playwright-cli -s=reddit …` - and never from a temp folder.
    r = subprocess.run([PW, "-s=" + SESSION, *args], cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace")
    return (r.stdout or "") + (r.stderr or "")


def is_open():
    return SESSION in pw("list")


def page_state():
    out = pw("--raw", "run-code", "--filename=" + STATUS)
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


def settle(wait):
    """Verdict for the page the window is on, giving it up to `wait` seconds to become READY.

    One look right after `goto` is not enough. Seen on Windows 2026-12-08, right after a manual login: `save` said
    NEED_LOGIN twice, yet seconds later the window sat logged in on old.reddit.com/?screen_view_count=1&… - so the
    home page apparently redirects once before the logged-in page appears (not reproduced since; it needs a fresh
    login). The page also cannot be read at all while it is mid-navigation."""
    deadline = time.time() + wait
    while True:
        try:
            result = verdict(page_state())
        except SystemExit:
            result = None                                # mid-navigation; look again
        if (result and result[0] == "READY") or time.time() >= deadline:
            break
        time.sleep(1.5)
    return result or verdict(page_state())               # still unreadable: let page_state() report why


def save_state():
    pw("state-save", STATE)
    try:
        os.chmod(STATE, 0o600)          # owner-only; has no real effect on Windows
    except OSError:
        pass


def cmd_open():
    had_state = os.path.exists(STATE)
    if not is_open():
        pw("open", "--headed", "about:blank")          # headed, always
        if had_state:
            pw("state-load", STATE)
    pw("goto", HOME)
    code, msg = settle(15 if had_state else 5)
    if code == "READY":
        save_state()
    elif code == "NEED_LOGIN" and not had_state:
        msg = "no saved login state yet; " + msg
    print("%s: %s" % (code, msg))


def cmd_save():
    if not is_open():
        raise SystemExit("NOT_OPEN: nothing to save, the window is closed.")
    try:
        code, msg = settle(0)                           # already on a logged-in page: save without navigating
    except SystemExit:
        code = None                                     # unreadable right now; go to the home page and look there
    if code != "READY":
        pw("goto", HOME)
        code, msg = settle(20)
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


def show(raw):
    """Print what `playwright-cli --raw eval/run-code` returned (a JSON value, maybe after a notice) as plain text."""
    for i, ch in enumerate(raw):                        # skip any banner printed before the JSON value
        if ch in '"{[' and (i == 0 or raw[i - 1] == "\n"):
            try:
                v = json.loads(raw[i:])
            except ValueError:
                continue
            print(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1))
            return
    sys.stdout.write(raw)                               # not JSON: pass it through unchanged


def cmd_run(args):
    if not args:
        raise SystemExit("usage: python reddit.py run FILE [key=value …]")
    path = args[0] if os.path.exists(args[0]) else os.path.join(HERE, "snippets", args[0])
    if not os.path.exists(path):
        raise SystemExit("no such snippet: %s (looked in the current directory and in snippets/)" % args[0])
    if not is_open():
        raise SystemExit("NOT_OPEN: the window is closed. Run `python reddit.py open`.")
    opts = {}
    for kv in args[1:]:
        k, sep, v = kv.partition("=")
        if not sep:
            raise SystemExit("options are key=value, got: " + kv)
        try:
            opts[k] = json.loads(v)
        except ValueError:
            opts[k] = v
    # Set on every run, also when there are no options: otherwise the previous run's options would still be on
    # the page and apply again. Via a file, never the command line (see PW above).
    os.makedirs(WORK, exist_ok=True)
    tmp = os.path.join(WORK, "opts.js")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("async page => page.evaluate(o => { window.__rr = o; }, %s)\n" % json.dumps(opts))
    pw("run-code", "--filename=" + tmp)
    show(pw("--raw", "run-code", "--filename=" + os.path.abspath(path)))


def cmd_text():
    """stdin: what `playwright-cli --raw eval/run-code` printed (a JSON value, maybe after a notice). stdout: plain text."""
    show(sys.stdin.buffer.read().decode("utf-8", "replace"))


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    cmds = {"open": cmd_open, "save": cmd_save, "status": cmd_status, "close": cmd_close, "text": cmd_text}
    if len(sys.argv) >= 2 and sys.argv[1] == "run":
        cmd_run(sys.argv[2:]); return
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        print(__doc__); return
    cmds[sys.argv[1]]()


if __name__ == "__main__":
    main()
