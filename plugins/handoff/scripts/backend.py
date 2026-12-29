"""Where a session runs and how flowkit reaches it there.

A session runs in a tmux pane (driver=tmux), as one of Claude Code's own background sessions
(driver=background, `claude --bg`), or in a place of another program, reached through an
executable of the user's own (driver=<name>, `flowkit-driver-<name>`: the class Driver). Whatever
finds a session, reads what it shows or types into it asks a backend here, and each answers the
same requests:

  available()                 its program is installed
  locate(pid=, sid=, name=)   the place a session runs at, None when this backend has none for it:
                              TMUX by the session's process, BACKGROUND by its session id or its
                              name. A place is (id, copy, row): what the backend calls it (a pane
                              id, a session id), whether it sits in copy mode, where typed keys
                              reach no session, and the `claude agents` row it was found through
  here()                      the place of the session this process runs in
  place(id)                   the place of an id that comes from outside flowkit, with its copy
                              mode as it is now
  screen(place)               the rows it shows, each as (text, typed): the row as plain text, and
                              the same row with what is only suggested blanked
  bottom(place)               its last rows as plain text
  parked(place)               why its prompt box takes no line, "" when it does
  draft(place)                text sits in its prompt box
  type(place, text, how)      one line as the session's next prompt: "" once typed, else why not.
                              `how` names the variant, see LINE
  escape(place)               Escape alone: it closes a dialog a typed command left open
  key(place, keys)            keys by their names in KEYS, one after the other: "" once pressed, else
                              why not
  raw(place, data)            one key as the bytes a terminal sends for it, handed over whole: "" once
                              sent, else why not
  shot(place)                 one look at it for a live view, as a Shot: its size, its cursor and its
                              rows with their colours. None where it shows no screen, or is gone
  above(place, n)             the n rows above its screen, the oldest first, as plain text: what has
                              scrolled off it. None where the backend keeps none
  story(place)                the story the session was started for, "" when none is known
  last_input()                when the user last used a terminal of this backend, as a time
  places()                    every place it has, a session in it or not, each as a dict
  label(states, groups)       the word the user sees beside each place and each group of places
  close(place)                the place goes, with what runs in it
  pick(place, client)         the user's terminal turns to it
  target()                    where a launch from this process goes, as one word of the backend's
                              own: a process started apart from it (a queued launch, a watch's
                              poller) hands the word back in FLOWKIT_TARGET and reaches the same
                              place. "" for a backend that needs none
  absent(target)              what a launch does not find at a target, as (what, why): ("", "")
                              when it can go there as it is; ("session", "") when open() makes
                              what is missing first (TMUX: the session, on a server that has
                              settled); else one of WAITS and a line for the user: what the
                              launch waits for before anything is made
  beside(target)              the same target with no place named in it: where a launch goes when
                              the place a target names is gone for good
  plan(launch, listed)        what open() would do with a Launch, nothing started yet: `reporter`
                              says where the story's reporter would start ("" when the story has
                              one), `show(launch)` gives its own lines of a dry run. `listed` is
                              Claude Code's list as the caller last read it
  open(launch, plan, say, again, dialog)
                              starts the session, the story's reporter before it where the plan
                              says so, and gives each as an Opened once it is up or its wait is
                              over. `say` takes a warning's line; `again(name)` is asked before a
                              launch is typed a second time and raises when it must not be;
                              `dialog(text)` says which dialog a screen ends on. Whatever it makes
                              and types comes first, for the reporter too, then `launch.unlock()`,
                              then the waiting

plan() and open() raise Refused where nothing is started: `why` says which case it is, one of
WAITS where the launch only has to wait.

A request a backend has no answer to gets the empty one (no screen, no story, nothing parked), so
a caller asks without knowing which it holds. A program that is missing or hangs raises OSError
or subprocess.SubprocessError: the caller says what that means where it is. A place may also be a
bare pane id for TMUX, known some other way than through locate.

The same for all, read from Claude Code's own list: agents() and mode(row), which says busy,
waiting or idle, and watches(row): the watches that alone keep busy a session in a terminal whose
turn is over, by capacity's tick pass.

Which backend: driver(name) gives the one of that name, the one `driver=` in handoff.conf names
when no name is given (tmux without the line), None when nothing answers to the name; terminal()
gives the one a session with a terminal of its own runs in, tmux unless handoff.conf names an
outside driver.

A session of Claude Code's Remote Control bridge (a Projects thread) has no terminal of its own and
runs in none of these: REMOTE finds it by two signs (thread()) and gives it its own session id as
its place, and neither TMUX nor an outside driver finds it in the place its bridge runs in.

What flowkit knows of a session and no backend has to keep for it is in one file, STATE: kept()
reads it, keep(change) changes it under its lock, register() writes a session's own entry at its
start, note() adds to one, registered() finds the entry of a place. A launch writes there what a
place was opened for before a session runs in it (launched()), and the session takes that over as
it registers. Until then the record is the launch's claim on the place (claimed()): no other
launch types into it, and a session of that name counts as running (launching()). A session that is
restarted has its own pane claimed so from before its process is ended (`restart`): while the process
that restarts it runs, nothing else types there (Tmux.held()).

One launch into a story at a time makes and types (locked(), unlock()): a second one waits, then
sees what the first made.

A workspace groups the stories and sessions of one line of work. workspaces() reads the list
(workspaces.conf beside handoff.conf: a name, where its launches go, the folders it works in),
with `default` in it for everyone, and add_workspace() appends one to it, changing nothing that is
there; workspace() says which one a launch belongs to, and what named
it: the story's own (story_workspace(), from the story's file), the one asked for, the spawning
session's (spawner()), the one workspace that lists the launch's folder (folder_workspace()),
else `default`. A session's entry in STATE holds its `workspace` where one was named, and a
`role` where it has one.

A session its user starts by hand, in the terminal they type in, is no backend's: by_hand() gives
Claude Code's command line for it, resumes(args) says whether arguments take a session up again,
and become(line, cwd) turns this process into that command.

This file imports nothing of the plugin, so a command copied out of it loads it by path.
"""
import collections
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import types
from datetime import datetime
from pathlib import Path

Place = collections.namedtuple("Place", "id copy row")
# one look at a place for a live view: its size, the cursor's column and row from 0 and whether it is shown, and its rows
# top to bottom as tmux's `capture-pane -e -N` prints them
Shot = collections.namedtuple("Shot", "cols rows x y shown lines")

# how a line is typed
LINE = "line"        # the text, then Enter
OVER = "over"        # what is half typed is cleared first
FREE = "free"        # only where nothing is in its way: a prompt box on screen, empty, no dialog below it, not in
#                      copy mode; a background session that does not wait on a prompt
ESCAPE = "escape"    # Escape first, which ends the turn of a session that waits on a question, then as OVER; a
#                      background session is stopped for it even while it waits
COMMAND = "command"  # a slash command, as FREE: what it leaves open is closed with escape(); a background
#                      session has no prompt box to take one

PAUSE = 0.5  # seconds between the text and Enter: the TUI reads an Enter that comes with the text as part of a paste
BOTTOM = 8
STOPPING = 10  # seconds a stopped background session's process may take to go
GRACE = 3  # seconds from the process going to the resume after ESCAPE: measured on Claude Code 2.1.302, a resume
#            within a second of the stop starts a copy under a new id, one after 2 s continues

STARTING = 15  # seconds a launch waits for its session to be listed
LOCKING = 60  # seconds a launch waits for its story's lock
CLAIMED = 180  # seconds a launch's claim on a place holds from when it was made, its launcher gone or not
LINKING = 30  # seconds more for the Remote Control link alone
SLOTS = 9  # sessions tiled in one tab
ASKING = 10  # seconds an outside driver has for one request
ABOVE = 8  # processes looked through from a session up to the one an outside driver started in its place
RESUMES = ("--resume", "-r", "--continue", "-c")  # what takes a session up again on Claude Code's command line

SEP = "<|fk|>"  # between the fields of a tmux -F line: printable, since tmux 3.5a prints a control character escaped
STATE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "flowkit" / "sessions.json"
GONE = 86400  # seconds an entry outlives its session's process: a stopped session that starts again registers again
RUNNING = STATE.parent.parent / "capacity" / "running.json"  # capacity's tick pass: what the sessions in a terminal do
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "flowkit" / "handoff.conf"
NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*$")  # a driver's name: what its executable's name ends on
WORKSPACES = CONF.parent / "workspaces.conf"
DEFAULT = "default"  # the workspace everyone has, listed or not
PLANNED = "FLOWKIT_PLANNED_WORKSPACE"  # lines read after workspaces.conf's: the workspace `flowkit-start new` hands flowkit-spawn's dry run before it writes
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*$")  # a workspace's name
SETTLING = 120  # seconds from a tmux server's start in which whatever restores its sessions may still be at work
RESTORED = "@flowkit_restored"  # the tmux server option a restore sets, to anything, once it is over
FIRST = "@flowkit_first"  # the option of the session a tmux server that flowkit started itself began with (server_line)
WAITS = ("restore", "server")  # what a launch waits for, nothing made: a server that settles, a server at all
WAITING = STATE.parent / "waiting"  # <name>.json: a session a close left for the user to start (`handoff.py record` writes it)
TAKEN = ("remote_control", "git_push")  # the lines of handoff.conf that switch something off for the sessions flowkit starts
# What `git_push=off` gives a session: the rule, which refuses the call before it runs, reads a command's text and knows neither
# `git -C x push` nor a script nor an alias, so git itself is told too, by its settings in the environment. Every remote's push
# address becomes one of a scheme git has no program for, whose name is the reason git then prints; and where that is not
# taken (a remote with a pushurl, a longer pushInsteadOf of the user's own) a push has to be signed, which no code host takes.
PUSH_RULE = "Bash(git push *)"
PUSH_OFF = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "url.git-push-is-off-in-handoff.conf://.pushInsteadOf", "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "push.gpgSign", "GIT_CONFIG_VALUE_1": "true"}
TAGS = ("FLOWKIT_WORKSPACE", "FLOWKIT_ROLE")  # what flowkit-launch hands its own session, and no session it starts inherits

PROMPT_LINE = re.compile(r"^[│|\s]*[>❯]\s?(.*?)[\s│|]*$")
# what `capture-pane -e` adds to a row: a change of attributes (its codes are group 1), a link, any other sequence
SEQUENCE = re.compile(r"\x1b\[([\d;:]*)m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[^@-~]*[@-~]")
COLOUR = re.compile(r"\b[345]8;(?:5;\d*|2;\d*;\d*;\d*)")  # a colour's own numbers are no attributes
LINK = re.compile(r"https://claude.ai/code/session_[A-Za-z0-9]*")  # a session's Remote Control link
SHELLS = ("zsh", "bash", "fish", "sh", "-zsh", "-bash", "-fish", "-sh")  # what a pane with nothing started in it runs
BRIDGE = re.compile(r"(?:\S*/)?claude\s+remote-control(?:\s|$)")  # the command line of Claude Code's Remote Control bridge
# and what the bridge puts on the command line of a session it runs, after nothing but other options: such a session is
# handed its prompts some other way, and a prompt on a command line that only quotes the flag is no sign
SDK = re.compile(r"(?:\S*/)?claude(?:\s+[\w@%+=:,./-]+)*?\s+--sdk-url(?:=|\s+)\w+://")
# the keys key() presses, by name: what tmux calls each, and the characters an outside driver types for it
KEYS = {"enter": ("Enter", "\r"), "escape": ("Escape", "\x1b"), "tab": ("Tab", "\t"), "space": ("Space", " "),
        "backspace": ("BSpace", "\x7f"), "up": ("Up", "\x1b[A"), "down": ("Down", "\x1b[B"), "left": ("Left", "\x1b[D"),
        "right": ("Right", "\x1b[C"), **{str(n): (str(n), str(n)) for n in range(10)}}
PAINT = re.compile(r"\x1b\[([\d;:]*)m")  # a change of attributes, its codes
DIALOG = re.compile(r"enter to (?:confirm|select|continue)|esc to (?!interrupt)\w+|^\s*(?:[❯>]\s*)?\d+\.\s", re.I | re.M)
AT_WORK = re.compile(r"\besc to interrupt\b", re.I)  # Claude Code's footer while a turn runs


def aimed():
    """The tmux server and session a caller outside tmux names: FLOWKIT_TMUX_SOCKET and
    FLOWKIT_TMUX_SESSION, else the two halves of FLOWKIT_TARGET, the word Tmux.target() gave."""
    sock, _, sess = os.environ.get("FLOWKIT_TARGET", "").partition("/")
    return os.environ.get("FLOWKIT_TMUX_SOCKET") or sock, os.environ.get("FLOWKIT_TMUX_SESSION") or sess


def tmux(*args, env=None, input=None):
    sock = aimed()[0]
    return subprocess.run(
        ["tmux", *(["-L", sock] if sock else []), *args], capture_output=True, text=True, timeout=10, env=env, input=input
    )


def server(sock, sess):
    """A tmux server by the name `tmux -L` takes, with the session a target names in it: whether
    it runs and since when, whether it has settled (Tmux.absent's rule: SETTLING old, or its
    RESTORED option set), how many sessions it has and whether that one is there. Asking starts
    none."""
    def ask(*args):
        try:
            done = subprocess.run(["tmux", "-L", sock, *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return None if done.returncode else done.stdout

    born = ask("display-message", "-p", "#{start_time}")
    if born is None:
        return {"server": sock, "session": sess, "runs": False, "since": None, "settled": None, "sessions": None, "there": None}
    since = int(born.strip()) if born.strip().isdigit() else None
    names = (ask("list-sessions", "-F", "#{session_name}") or "").splitlines()
    return {"server": sock, "session": sess, "runs": True, "since": since,
            "settled": bool(since is not None and time.time() - since >= SETTLING
                            or (ask("show-options", "-gqv", RESTORED) or "").strip()),
            "sessions": len(names), "there": sess in names}


def server_line(sock, sess):
    """The command by which flowkit starts a tmux server itself, the one `tmux -L sock` reaches, with
    the session `sess` alone in it. The same call sets its RESTORED option, since nothing restores
    sessions into it and no launch need wait for that: but not where the user's tmux.conf, read by
    then, has tmux-continuum restore at a server's start, nor where another start was first, so that
    the server has another session too. There a launch into `sess` waits as one into a session still
    to be made does (Tmux.absent), which the session's FIRST option says."""
    empty = "#{&&:#{==:#{S:x},x},#{!=:#{@continuum-restore},on}}"  # `#{S:x}`: an x for each session
    return ["tmux", "-L", sock, "new-session", "-d", "-s", sess, ";", "set-option", "-t", only(sess), FIRST, "1",
            ";", "if-shell", "-F", empty, f"set-option -g {RESTORED} {int(time.time())}"]


def only(sess):
    """The tmux session of exactly this name, where tmux takes a session: a bare name also finds
    the one it is only the start of, and without the colon a `.` in the name is read as the end
    of a window's."""
    return f"={sess}:"


def within(sess, part=""):
    """A window or a pane in the session of exactly this name, where tmux takes one of those:
    `part` as tmux has it (`{end}`, `2.1`), "" for the session's current one."""
    return f"={sess}:{part}"


def claude(*args):
    """What `claude <args>` prints, "" where it is missing or hangs."""
    try:
        return subprocess.run(["claude", *args], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def agents(*args):
    """`claude agents --json`: the sessions Claude Code lists, with `--all` the stopped ones too."""
    return json.loads(
        subprocess.run(["claude", "agents", "--json", *args], capture_output=True, text=True, timeout=15).stdout
    )


def resumes(args):
    """These arguments of Claude Code's take a session up again, with the model it has."""
    return any(a in RESUMES or a.startswith("--resume=") for a in args)


def by_hand(model="", effort="", compact="", orders="", args=()):
    """Claude Code's command line for a session started by hand: its model and effort where given,
    `compact` (a percent of the window) as the point at which it compacts itself, `orders` (a file)
    added to the end of its system prompt, then the caller's own arguments as they are. The percent
    goes in through --settings: an `env` of the user's settings would win over a variable of the
    launch's own."""
    line = ["claude"]
    if model:
        line += ["--model", model]
    if effort:
        line += ["--effort", effort]
    own, args = settled(args, {"env": {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": str(compact)}} if compact else {})
    if own:
        line += ["--settings", compactly(own)]
    if orders:
        line += ["--append-system-prompt-file", str(orders)]
    return line + args


def off(key):
    """Whether handoff.conf switches off what the sessions flowkit starts have without the line: `remote_control` or
    `git_push`. Every word but `on` does, so that a slip of the pen, or a word only a later release knows, never leaves on
    what was to be off; and so does a file that is there and cannot be read."""
    return setting(key) not in ("", "on")


def unmarked(variables):
    """These variables without what `git_push=off` gave a session, for what that session starts: the next one gets its own,
    as the line then says."""
    ours = variables.get("GIT_CONFIG_KEY_0") == PUSH_OFF["GIT_CONFIG_KEY_0"]
    return {key: value for key, value in variables.items() if not (ours and key in PUSH_OFF)}


def compactly(settings):
    return json.dumps(settings, separators=(",", ":"))


def held(settings):
    """The settings a session is started with (Claude Code's `--settings`) as handoff.conf's two lines want them at this
    start: what a line switches off is put in, and pushing that was off at an earlier start of the session is given back once
    its line is on. Remote Control is only kept from connecting by itself, which Claude Code can do where nobody passed the
    flag: the user may still switch it on in one session."""
    given, rules = settings.get("env") or {}, {**(settings.get("permissions") or {})}
    variables = unmarked(given)  # where flowkit's own are among them, so is its rule: alone, that is one of the user's
    if variables == given and not any(map(off, TAKEN)):
        return settings
    rules["deny"] = [rule for rule in rules.get("deny") or [] if rule != PUSH_RULE or variables == given]
    if off("git_push"):
        variables.update(PUSH_OFF)
        rules["deny"] += [PUSH_RULE] if PUSH_RULE not in rules["deny"] else []
    if not rules["deny"]:
        del rules["deny"]
    new = {**settings, "env": variables, "permissions": rules}
    if off("remote_control"):
        new["remoteControlAtStartup"] = False
    return {key: value for key, value in new.items() if value or key not in ("env", "permissions")}


def settled(args, own):
    """(the settings flowkit gives a session it starts by its arguments, the arguments), handoff.conf's two lines in them.
    Claude Code reads the last `--settings` alone, so where the arguments bring one the lines go into that one, and `own` is
    given as it is, to be passed over. ValueError where theirs is a file, whose text would then stand on a command line for
    every program on the computer to read, or no JSON object."""
    args = list(args)
    flags = args[:args.index("--")] if "--" in args else args  # behind it stands the prompt
    at = max((n for n, word in enumerate(flags) if word.startswith("--settings=") or word == "--settings" and flags[n + 1:]), default=None)
    if at is None:
        return held(own), args
    flag, joined, text = args[at].partition("=")
    text = text if joined else args[at + 1]
    try:
        theirs = json.loads(text) if text.lstrip().startswith("{") else None
        mine = held(theirs or {})
    except (ValueError, AttributeError, TypeError):
        theirs, mine = None, held({})
    if theirs is None and mine:
        raise ValueError(f"{' and '.join(filter(off, TAKEN))} of {CONF} cannot be put into the --settings of its line ({text}), a file or no "
                         "JSON object: write its keys as JSON on the line, or into your own settings")
    if theirs is not None and mine != theirs:
        args[at:at + (1 if joined else 2)] = [f"{flag}={compactly(mine)}"] if joined else [flag, compactly(mine)]
    return own, args


def become(line, cwd):
    """This process turns into that command, in `cwd` and in the terminal it runs in, with what a
    shell's `cd` and `exec` hand over: PWD names the folder, and the signals Python ignores for
    itself are the default again, as subprocess restores them for what it starts (an ignored
    SIGPIPE is inherited, and a pipeline under the command would then say "Broken pipe"). Returns
    only by raising OSError: the folder or the program is not there."""
    os.chdir(cwd)
    os.environ["PWD"] = str(cwd)
    for name in ("SIGPIPE", "SIGXFSZ"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvp(line[0], line)


def mode(row):
    """busy, waiting or idle. A background entry's `status` is there while its process runs and
    wins over `state`, which can still say working after the turn ended."""
    status = row.get("status")
    if status is None:
        status = {"working": "busy", "blocked": "waiting"}.get(row.get("state"), "idle")
    return status


def watches(row, now=None):
    """How many watches (Monitors, crons, wakeups) alone keep busy a session in a terminal that
    mode() calls busy, its last turn over, by capacity's tick pass (RUNNING: its entry for the
    session's process, made while Claude Code's own record of that process, ~/.claude/sessions/
    <pid>.json, said `shell` at the statusUpdatedAt it still says: every turn and compaction moves
    it). 0 for any other session, and when either file says nothing: such a session is free for a
    line typed into it, though mode() still says busy."""
    if mode(row) != "busy" or row.get("kind") == "background" or not row.get("pid"):
        return 0
    now = time.time() if now is None else now
    try:
        data = json.loads(RUNNING.read_text())
        entry = data["background"][str(row["pid"])]
        info = json.loads((STATE.parent.parent / "sessions" / f"{row['pid']}.json").read_text())
        same = data["version"] == 1 and [entry["session"], info["sessionId"], info["status"], info["statusUpdatedAt"]] \
            == [row["sessionId"], row["sessionId"], "shell", entry["statusAt"]]
        return sum(1 for w in entry["watches"] if w[3] is None or w[3] > now) if same else 0
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return 0


def parents():
    """{pid: parent pid} of every process."""
    ps = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    return {int(a): int(b) for a, b in (row.split() for row in ps.splitlines() if len(row.split()) == 2)}


def processes():
    """{pid: (parent pid, command line)} of every process."""
    ps = subprocess.run(["ps", "-axwwo", "pid=,ppid=,command="], capture_output=True, text=True, errors="replace",
                        timeout=10).stdout
    found = {}
    for row in ps.splitlines():
        parts = row.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            found[int(parts[0])] = (int(parts[1]), parts[2] if len(parts) > 2 else "")
    return found


def thread(pid, table):
    """How many of two signs say that a process is a session Claude Code's Remote Control bridge
    runs (a Projects thread): its own command line carries the bridge's `--sdk-url`, and a bridge
    (`claude remote-control`) is among the processes above it. Such a session has no terminal of
    its own: the place above it is its bridge's, and a line typed there reaches the bridge. One
    sign keeps a session out of that place; with both it is REMOTE's. `table` is processes()."""
    signs, at = int(bool(SDK.match(table.get(pid, (None, ""))[1]))), pid
    for _ in range(ABOVE):
        at = table.get(at, (None, ""))[0]
        if at is None:
            break
        if BRIDGE.match(table.get(at, (None, ""))[1]):
            return signs + 1
    return signs


def link(info):
    """A session's Remote Control link, from the file Claude Code keeps of the session
    (`bridgeSessionId` is the link's last part): None while it has none."""
    found = LINK.fullmatch(f"https://claude.ai/code/{info.get('bridgeSessionId') or ''}")
    return found.group(0) if found else None


def rows(capture):
    """A captured screen as rows of (text, typed). Claude Code draws a prompt suggestion dim in an
    empty prompt box, which a plain capture shows as typed text, so `typed` has the dim characters
    blanked, and with them the one before them that stands in reverse: the suggestion's first letter,
    under the cursor Claude Code draws while its terminal has the focus. tmux writes a change of
    attributes where it happens and not again on the next row, so the capture is read as one stream."""
    found, dim, reverse = [], False, False
    for line in capture.splitlines():
        text = typed = ""
        under = False  # the last character alone stands in reverse: the cursor is on it
        parts = SEQUENCE.split(line)  # text, an attribute change's codes (None for another sequence), text, …
        for part, codes in zip(parts[::2], [*parts[1::2], None]):
            typed = typed[:-1] + " " if part and dim and under else typed
            under = len(part) == 1 and reverse and not dim if part else under
            text, typed = text + part, typed + (" " * len(part) if dim else part)
            for code in COLOUR.sub("c", codes).split(";") if codes is not None else ():
                dim = code == "2" if code in ("", "0", "2", "22") else dim
                reverse = code == "7" if code in ("", "0", "7", "27") else reverse
        found.append((text, typed))
    return found


def carry(paint, line):
    """What a row leaves set for the next one, kept in `paint`: tmux writes a change of attributes
    where it happens and not again on the next row (see rows). A colour stands under what it
    colours, any other code under itself, in the order they came, so that the codes joined set
    the same once more; a colour's default and a reset take away."""
    for codes in PAINT.findall(line):
        todo = codes.split(";")
        while todo:
            code = todo.pop(0)
            if code in ("38", "48", "58") and todo:  # a colour by its own numbers: 5;n or 2;r;g;b
                more = {"5": 2, "2": 4}.get(todo[0], 0)
                code, todo = ";".join([code, *todo[:more]]), todo[more:]
            lead = code.split(";")[0].split(":")[0]
            n = int(lead) if lead.isdigit() else 0
            if not n:
                paint.clear()
                continue
            key = "fg" if 30 <= n <= 39 or 90 <= n <= 97 else "bg" if 40 <= n <= 49 or 100 <= n <= 107 else \
                "us" if n in (58, 59) else code
            paint.pop(key, None)
            if n not in (39, 49, 59):
                paint[key] = code


def drawn(shot):
    """What a terminal of the Shot's size is fed to show it, whatever it showed before: the cursor
    hidden and sent home; each row erased, then drawn, with what the rows before left set put
    back first, since the erase needs the attributes off; then the cursor's place, and the cursor
    again when the place shows one. A row is erased before it is drawn and not after: behind a
    row as wide as the screen the cursor waits on the last column, which an erase to the end of
    the line would take. tmux prints a cell of the line-drawing set between a shift out and a
    shift in, and no shift in behind a run the capture ends in: the head names that set as the
    second one and shifts in. And it prints overline (53) as `5:3`, which a terminal reads as
    blink or as nothing."""
    paint, out = {}, ["\x1b[?25l\x1b)0\x0f\x1b[H"]
    for n, line in enumerate(shot.lines):
        line = PAINT.sub(lambda m: f"\x1b[{';'.join('53' if code == '5:3' else code for code in m[1].split(';'))}m", line)
        out.append(("\r\n" if n else "") + "\x1b[0m\x1b[2K" + (f"\x1b[{';'.join(paint.values())}m" if paint else "") + line)
        carry(paint, line)
    out.append(f"\x1b[0m\x1b[{shot.y + 1};{shot.x + 1}H" + ("\x1b[?25h" if shot.shown else ""))
    return "".join(out)


def drafted(row):
    """The text typed into the prompt box a row holds: what follows its prompt mark and is not dim."""
    m = PROMPT_LINE.match(row[0])
    return row[1][m.start(1):m.end(1)].strip()


def stuck(found):
    """Why the prompt box of a screen takes no line, "" when it does: no prompt box (none on
    screen), dialog (rows of one sit below it: a menu's numbered options, its Enter or Esc hint)
    or draft. Only rows below the last prompt-box line count, so a dialog quoted in the
    conversation above it never does."""
    last = max((i for i, row in enumerate(found) if PROMPT_LINE.match(row[0])), default=None)
    if last is None:
        return "no prompt box"
    if DIALOG.search("\n".join(row[0] for row in found[last + 1:])):
        return "dialog"
    return "draft" if drafted(found[last]) else ""


def at_work(found):
    """Whether a screen shows a turn that one Escape ends: below its last prompt-box line no dialog
    and Claude Code's `esc to interrupt`, the footer of a turn that runs (2.1.340)."""
    last = max((i for i, row in enumerate(found) if PROMPT_LINE.match(row[0])), default=None)
    if last is None:
        return False
    below = "\n".join(row[0] for row in found[last + 1:])
    return not DIALOG.search(below) and bool(AT_WORK.search(below))


def cleaned():
    """The environment a launch's place is made with. A place gets the PATH of the process that
    makes it: called from a session, that PATH holds the session's plugin bin/ directories,
    which the session started in the place would keep ahead of its own, so an older release's
    commands would answer there. A launch goes without them, without the workspace and the
    role the calling session was itself started with (TAGS), and without its unmarked()."""
    path = os.environ.get("PATH", "")
    clean = os.pathsep.join(p for p in path.split(os.pathsep) if not re.search(r"/plugins/cache/.*/bin/*$", p))
    return {**{k: v for k, v in unmarked(os.environ).items() if k not in TAGS}, "PATH": clean or path}


def elsewhere(folder):
    """Whether a CLAUDE_CONFIG_DIR names another config folder than ~/.claude, the one a session has without it."""
    return bool(folder) and os.path.realpath(os.path.expanduser(folder)) != os.path.realpath(Path.home() / ".claude")


def command(launch, args, there=""):
    """A launch's command line as a place gets it, Claude Code on the config folder this process runs on, so on its account.
    The shell of a place has the environment of the program the place belongs to (the tmux server), never this process's: a
    folder other than ~/.claude is named on the line, spelled as it is here, since Claude Code keeps a login under the
    spelling. Where this process runs on ~/.claude, one the place's shell starts with (`there`) is taken off. ~/.claude is
    never named, whether the variable is set to it or not: two logins may share it, and which of them a session gets is for a
    wrapper of the user's to say (the README's "Two logins on one config folder"). Another program than claude (a restart,
    which brings its session's own login; a driver's trial) gets its line as it is."""
    here = os.environ.get("CLAUDE_CONFIG_DIR") or ""
    on = f"CLAUDE_CONFIG_DIR={shlex.quote(here)} " if elsewhere(here) else "env -u CLAUDE_CONFIG_DIR " if elsewhere(there) else ""
    return f"{on if launch.program == Launch.program else ''}{launch.program} {args}"


class Typed(str):
    """type()'s answer: "" once typed, else why not. `said` is what the backend's program printed
    while it typed, for a caller that shows it."""
    said = ""


class Refused(Exception):
    """A launch that is not started; the text says it in the backend's own words. `why`: outside
    (this process runs outside the backend and names no target), nowhere (the target has nothing
    to launch in), busy (the place asked for runs something, or is another launch's), untrusted
    (Claude Code was never started in the folder), start (the session's program refused the
    start), exited (it exited at its start, twice), unstarted (the line typed for it never ran
    and was taken back: nothing of it can start any more), failed (the backend's program refused
    a step)."""

    def __init__(self, why, said=""):
        super().__init__(said)
        self.why = why


class Launch(types.SimpleNamespace):
    """What plan() and open() are asked for. `story`: the group the session joins, a story's slug
    or, with `adhoc`, the shared one of the one-offs; `name`, the session's; `cwd`; `args`: what
    follows `claude` on its command line, as shell text; `rc`: a Remote Control link is waited
    for; `reporter` and `reporter_args`: the name of the story's reporter, started first where the
    story has none, and its arguments; `place`: this place, an idle one, instead of the group's
    next; `fresh`: never a place that is there already; `target`: the word target() gave;
    `workspace`: the one the session and the story's reporter are filed under, "" when nothing
    named one; `role`: the session's own there (coordinator), never the reporter's; `program`:
    what is started in a terminal's place, `claude` unless a driver is being
    tried; `restart`: the id of the session taken up again there, `ours` where flowkit had started
    that one; `unlock`: called, when given,
    once every place is made and every line typed: the
    launcher's lock on the story goes before the wait for the sessions."""
    args = reporter = reporter_args = place = target = workspace = role = restart = ""
    program = "claude"
    unlock = None
    adhoc = fresh = ours = False
    rc = True


class Opened(types.SimpleNamespace):
    """A session open() started. `name`; `place`; `where`: the place in the backend's own words,
    for the launcher's line; `up`: Claude Code lists it, and then `sid` is its session id there;
    `rc`: its Remote Control link, pending or
    off. Where the launch was typed into a place: `created` (1 when the place was made for it),
    `tried` (1, or 2 when it was typed a second time) and `parked` (the first line of the start-up
    dialog it sits at)."""
    created = tried = 0
    parked = sid = ""


def running(backend, name, listed):
    """Where a session of that name runs: "claude agents" when Claude Code lists it, the place
    another launch is starting it in, the id of a place that shows the name as its title when it
    does not, "" when nothing does. The place this process runs in is never it."""
    if any(isinstance(a, dict) and a.get("name") == name for a in listed):
        return "claude agents"
    starting = launching(name)
    if starting:
        return f"being launched in {starting}"
    here = backend.here()
    for place in backend.places():
        title = re.sub(r"^[^0-9A-Za-z]+", "", (place.get("title") or "").strip())
        if place["id"] != (here.id if here else "") and place.get("cmd") not in SHELLS and title == name:
            return place["id"]
    return ""


def kept():
    """What the file holds: {"sessions": {session id: entry}, "places": {"<backend> <place id>":
    entry}}, both empty without a file. A session's entry: `backend` and `place` (where it runs),
    `story` (the one it was started for), `adhoc` (a one-off outside any story), `pid`, `at` (its
    last write), `config` (its CLAUDE_CONFIG_DIR, register()), `workspace` and `role` where it has them,
    `launched` where flowkit started it, and what was noted for it. A place's
    entry is what is known of a place that has no session yet: `story`, `adhoc`, `born` (when the
    launch was typed) and `workspace` (where one was named) from the launch into it, `parked`
    (when a start-up dialog was first seen there), and the launch's claim: `name` (the session it
    starts there), `by` (the launcher's pid) and `restart` (the id of the session restarted there), with `launched` where
    flowkit had started that one and its own entry may be gone (launched())."""
    try:
        doc = json.loads(STATE.read_text())
    except (OSError, ValueError):
        doc = {}
    found = {}
    for part in ("sessions", "places"):
        entries = doc.get(part) if isinstance(doc, dict) else None
        found[part] = {k: v for k, v in entries.items() if isinstance(v, dict)} if isinstance(entries, dict) else {}
    return found


def keep(change):
    """Changes the file: `change` gets what is kept and edits it in place. One writer at a time (a
    lock beside the file) and the file replaced whole, so a reader never sees half of it and two
    writers never lose each other's entry. Returns what is kept now."""
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        doc = kept()
        change(doc)
        fresh = STATE.with_suffix(".tmp")
        fresh.write_text(json.dumps(doc))
        os.replace(fresh, STATE)
    return doc


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False
    return True


def register(sid, backend, place, story="", adhoc=False, pid=None, inside=(), workspace="", role="", asked=False, config=False, launch=False):
    """A session's own entry, written at its start (a resume is one), or None: the place is the
    session's whose process is one of `inside`, the processes this one was started from (a
    `claude -p` a session runs), and it registers nothing. What was noted for the session stays.
    Another session's entry at the same place goes, since that session has left it, and so does
    any entry whose process went more than a day ago, but for one that waits for its session
    (awaits()). What a launch wrote for the place is the
    session's from here on: its story, its launch stamp, its workspace and the role the launch
    gave it, in place of the ones given. Without a launch the `workspace` and the `role` given are the session's, unless the
    session was filed before: the same process registering once more (a /clear gives it a new
    session id) keeps what it was filed under since its start, a tag set from outside too, and a
    role taken away, which the entry keeps as an empty one; the same session taken up again in
    another process (a resume) keeps it too, but for a role given and a workspace `asked` for
    (flowkit-launch's own words), which count as a tag does. A session that becomes a listed
    workspace's coordinator is its only one (sole()). `config` is the session's CLAUDE_CONFIG_DIR as
    it is spelled, None when it has none: which login it runs on, on a folder two logins share. Only
    the session's own start knows it: registered from outside it (a background session), the entry
    says nothing of its login, and keeps what it said itself. `launched` says that flowkit started
    the process the session runs in: a launch wrote its place, or it is the caller's own (`launch`,
    a background one). It stays for as long as the process does, over a /clear, and over a restart
    of flowkit's; once another process takes the session up it is its user's."""
    now = time.time()

    def change(doc):
        entries, was, ours = doc["sessions"], {}, launch
        for other, entry in list(entries.items()):
            if other == sid:
                continue
            if (entry.get("backend"), entry.get("place")) == (backend, place):
                if entry.get("pid") in inside:
                    return
                if pid and entry.get("pid") == pid:
                    was = {key: entry[key] for key in ("workspace", "role") if key in entry}
                    ours = ours or bool(entry.get("launched"))
                elif awaits(other, entry, left=True):
                    continue
                del entries[other]
            elif now - (entry.get("at") or 0) > GONE and not alive(entry.get("pid")) and not awaits(other, entry):
                del entries[other]
        before = entries.get(sid, {})
        entry = entries[sid] = {**was, **before, "backend": backend, "place": place, "story": story, "adhoc": adhoc,
                                "pid": pid, "at": int(now), **({} if config is False else {"config": config})}
        record = doc["places"].pop(f"{backend} {place}", None) or {}
        record = record if record.get("restart") in (None, sid) else {}  # of a session that did not come back: nobody else's
        tags = {"workspace": workspace, "role": role}
        if "story" in record:
            entry.update(story=record["story"] or "", adhoc=bool(record.get("adhoc")), born=record.get("born"))
            tags = {"workspace": record.get("workspace"), "role": record.get("role")}
        same = bool(pid) and before.get("pid") == pid
        stays = bool(was) or same
        told = {"workspace": asked or "story" in record, "role": True}
        for key, value in tags.items():
            if value and (key not in entry or not stays and told[key]):
                entry[key] = value
        ours = ours or (bool(before.get("launched") or record.get("launched")) if same or record.get("restart") else "story" in record)
        entry.pop("launched", None)
        entry.update({"launched": True} if ours else {})
        sole(entries, sid, {**was, **before})
    return keep(change)["sessions"].get(sid)


def awaits(sid, entry, left=False):
    """Whether the entry of a session whose process went is kept for it: it holds a role (a word, or
    the empty one a role taken away leaves), and Claude Code still has the session's transcript in
    the config folder STATE is in, which is what a resume needs. Such an entry is made to run
    nowhere: no backend, place or pid, since a pane's id and a pid come round again after a
    restart, until the session registers again. `left`: another session registers at its place,
    so it has left it whatever its pid says, which after a restart may be another process's."""
    if "role" not in entry or not left and alive(entry.get("pid")) or "/" in sid:
        return False
    try:
        found = any((folder / f"{sid}.jsonl").is_file() for folder in (STATE.parent.parent / "projects").iterdir())
    except FileNotFoundError:
        found = False
    except OSError:
        found = True  # a folder that cannot be read says nothing: the entry stays
    if found:
        for key in ("backend", "place", "pid"):
            entry.pop(key, None)
    return found


def sole(entries, sid, before):
    """A workspace has one coordinator: once the session `sid` becomes one, every other session that
    held the role in its workspace and whose process went loses it, as `flowkit-session tag --role -`
    takes it, so that none comes back as a second one when it is resumed. `before` is the session's
    entry as it was: one that was this workspace's coordinator already (a resume, a /clear) takes
    nothing, since after a restart every process went and the first coordinator resumed would leave
    none of those that ran beside it (flowkit-launch coord refuses no second one). Nor is anything
    taken in DEFAULT, where the coordinators started by hand run side by side."""
    entry = entries.get(sid) or {}
    filed = lambda e: (e.get("role"), e.get("workspace") or DEFAULT)
    if entry.get("role") != "coordinator" or filed(entry) in (filed(before), ("coordinator", DEFAULT)):
        return
    for other, held in entries.items():
        if (other != sid and held.get("role") == "coordinator" and not alive(held.get("pid"))
                and (held.get("workspace") or DEFAULT) == (entry.get("workspace") or DEFAULT)):
            held["role"] = ""


def note(sid, **fields):
    """Adds to a session's entry, registered or not."""
    def change(doc):
        doc["sessions"][sid] = {**doc["sessions"].get(sid, {}), **fields, "at": int(time.time())}
    keep(change)


def claimed(record, other=True):
    """Whether a place's record is a launch's claim that still holds: made less than CLAIMED
    seconds ago, or by a launcher that still runs (ten times as long at most: a pid comes round
    again). With `other`, a claim of this process is none."""
    by, age = record.get("by"), time.time() - (record.get("born") or 0)
    if not by or other and by == os.getpid():
        return False
    return age < CLAIMED or age < 10 * CLAIMED and alive(by)


def launching(name):
    """The place another launch has claimed for a session of that name, "" when none has."""
    return next((key.partition(" ")[2] for key, record in kept()["places"].items()
                 if record.get("name") == name and claimed(record)), "")


def launched(backend, place, story, adhoc=False, name="", workspace="", role="", restart="", ours=False):
    """A launch into a place, written before its session runs: what the place was opened for and
    when, under which workspace where one was named, with which role where the launch gives one,
    and for whom (`name`, the session, which
    makes the record this launcher's claim on the place). It replaces what was known of the
    place, a start-up dialog seen for its last session too. False, with nothing written, when
    another launch's claim holds the place: compared and set under the file's lock, so of two
    launches that found one pane idle one gets it. `restart`, the id of the session restarted there,
    goes into the claim, and takes over one left for the same session by a process that is gone; `ours`
    says that flowkit had started that session: after a restart of the computer the panes' ids come round
    again, and another session that registered at its old one has taken its entry away. A
    background launch's record is its claim alone and goes once that holds no more. A file that
    cannot be written stops no launch."""
    won = []

    def change(doc):
        key = f"{backend} {place}"
        held = doc["places"].get(key) or {}
        if claimed(held) and not (restart and held.get("restart") == restart and not alive(held["by"])):
            return
        for other, record in list(doc["places"].items()):
            if other.startswith(f"{BACKGROUND.name} ") and not claimed(record, False):
                del doc["places"][other]
        doc["places"][key] = {"story": "" if adhoc else story, "adhoc": bool(adhoc), "born": int(time.time()),
                              **({"workspace": workspace} if workspace else {}), **({"role": role} if role else {}),
                              **({"name": name, "by": os.getpid()} if name else {}), **({"restart": restart} if restart else {}),
                              **({"launched": True} if restart and ours else {})}
        won.append(key)
    try:
        keep(change)
    except OSError:
        return True
    return bool(won)


def waited(name):
    """The entry of a session that waited for the user's start (WAITING), taken away: a launch
    started or queued it, or a close says it waits no more. One that cannot be removed stays, and
    stops nothing."""
    if NAMED.match(name or ""):
        with contextlib.suppress(OSError):
            (WAITING / f"{name}.json").unlink()


def hold_info(hold):
    """(age in s, reason) of the launch hold's flag, None when there is none."""
    if not os.path.isfile(hold):
        return None
    try:
        with open(hold, errors="replace") as f:
            lines = f.read().splitlines()
        at = os.stat(hold).st_mtime
    except OSError:
        return None
    try:
        at = datetime.fromisoformat(lines[0].strip().replace("Z", "+00:00")).timestamp()
    except (IndexError, ValueError):
        pass  # no readable time: the file's own
    return max(0, int(time.time() - at)), " ".join(" ".join(lines[1:]).split())[:200] or "no reason given"


def released(backend, place):
    """A launch gives a place back: the record goes while it is still this launcher's claim."""
    def change(doc):
        key = f"{backend} {place}"
        if (doc["places"].get(key) or {}).get("by") == os.getpid():
            del doc["places"][key]
    try:
        keep(change)
    except OSError:
        pass


def locked(story):
    """The story's launch lock, for the launcher that makes and types now: the open file, which
    unlock() takes, or None when other launches held it for all of FLOWKIT_LAUNCH_LOCK_WAIT
    (60 s). The file, flowkit/launch/<story>.lock, holds the holder's pid and when it took the
    lock; a holder that dies lets go of it."""
    path = STATE.parent / "launch" / f"{story}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    held = open(path, "a+")
    deadline = time.time() + float(os.environ.get("FLOWKIT_LAUNCH_LOCK_WAIT") or LOCKING)
    while True:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() >= deadline:
                held.close()
                return None
            time.sleep(0.1)
    held.truncate(0)
    held.write(f"{os.getpid()} {int(time.time())}\n")
    held.flush()
    return held


def unlock(held):
    held.truncate(0)
    held.close()


def lives(sid, entry):
    """Whether a filed session's process lives. One in the background is often filed before it has a process, and is taken
    up again under another one: there Claude Code's own list says it."""
    if alive(entry.get("pid")):
        return True
    with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
        return entry.get("backend") == Background.name and any(
            isinstance(a, dict) and a.get("sessionId") == sid and alive(a.get("pid")) for a in agents())
    return False


def coordinator(workspace):
    """The coordinator a workspace has, None without one: (its session id, {backend, place, name})
    for a session filed there with that role whose process lives, ("", the same) for the place
    another launch is starting one in. A session filed under no workspace is DEFAULT's."""
    doc = kept()
    for sid, entry in doc["sessions"].items():
        if entry.get("role") == "coordinator" and (entry.get("workspace") or DEFAULT) == workspace and lives(sid, entry):
            return sid, {"backend": entry.get("backend"), "place": entry.get("place"), "name": None}
    for key, record in doc["places"].items():
        if record.get("role") == "coordinator" and (record.get("workspace") or DEFAULT) == workspace and claimed(record):
            return "", {"backend": key.partition(" ")[0], "place": key.partition(" ")[2], "name": record.get("name")}
    return None


def registered(backend, place):
    """The entry of the session registered at a place, None without one."""
    return next((e for e in kept()["sessions"].values() if (e.get("backend"), e.get("place")) == (backend, place)), None)


def workspaces(say=None):
    """The workspaces of workspaces.conf, {name: {"target": word, "folders": [paths]}}, DEFAULT
    among them whether the file lists it or not. A workspace is a `[<name>]` line and the lines
    under it: `target = <word>`, where its launches go, in the launch driver's own word, and a
    `folder = <path>` for each folder it works in, a whole path once `~` is read. A line that
    starts with `#` is a comment. One that does not parse is skipped, and `say` gets a line about
    it: a typo never stops a launch. Any line that starts with `[` ends the workspace above, so
    what stands under a header that is refused goes to no workspace. The lines of PLANNED, where
    it is set, are read after the file's, as the lines `flowkit-start new` would append."""
    found, at = {DEFAULT: {"target": "", "folders": []}}, None
    try:
        lines = WORKSPACES.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        lines = []
    lines += os.environ[PLANNED].split("\n") if os.environ.get(PLANNED) else []
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = (part.strip() for part in line.partition("="))
        why = ""
        if line.startswith("["):
            section = re.fullmatch(r"\[([^\]]*)\]", line)
            at = section.group(1).strip() if section and SLUG.match(section.group(1).strip()) else None
            if at:
                found.setdefault(at, {"target": "", "folders": []})
            elif section:
                why = "not a workspace's name (lowercase letters, digits and `-`)"
            else:
                why = "not a workspace's line (`[<name>]` and nothing after it)"
        elif at and sep and value and key == "target":
            found[at]["target"] = value
        elif at and sep and value and key == "folder":
            if os.path.isabs(os.path.expanduser(value)):
                found[at]["folders"].append(os.path.realpath(os.path.expanduser(value)))
            else:
                why = "not a folder's whole path (it starts with `/` or `~/`)"
        else:
            why = "not understood" if at or not sep else "it belongs under a [<workspace>] line"
        if why and say:
            say(f"{WORKSPACES.name}:{n}: {why}: {line}")
    return found


def add_workspace(name, block):
    """Appends a workspace's lines to workspaces.conf, the file made where it is missing, and
    changes nothing that is in it: a line end first where its last line has none, a blank line,
    then the block, in one write. One writer at a time, and the list is read again under the lock:
    "listed" when the name is listed by then (nothing written), "made" when the file was made,
    "added" when it was there."""
    STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE.parent / "workspaces.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if name in workspaces():
            return "listed"
        try:
            before = WORKSPACES.read_bytes()
        except FileNotFoundError:
            before = None
        WORKSPACES.parent.mkdir(parents=True, exist_ok=True)
        with open(WORKSPACES, "a", encoding="utf-8") as f:
            f.write(("\n" if before and not before.endswith(b"\n") else "") + ("\n" if before else "") + "\n".join(block) + "\n")
        return "made" if before is None else "added"


def story_workspace(story, known=None):
    """The workspace a story's file names: the last of its `> workspace <session> · <time> ·
    <name>` lines, "" without one, and when that workspace is listed no more. A line ends at a
    line feed and nowhere else: what another line quotes (a dialog's text) starts none."""
    known = workspaces() if known is None else known
    if not NAMED.match(story or ""):
        return ""
    try:
        lines = (STATE.parent.parent / "stories" / f"{story}.md").read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return ""
    last = next((line.rpartition(" · ")[2].strip() for line in reversed(lines) if line.startswith("> workspace ")), "")
    return last if last in known else ""


# A final report that ends a task, as the board's parseStory reads its heading (HEADING, not EARLY): JavaScript's
# `\d` and `\s` spelled out, since Python's own differ.
FINAL = re.compile("## Final report · [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}"
                   "[\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]*\\Z")


def priority_mark(text):
    """Your priority mark in a story file's text: "on" or "off", its last `> priority on|off · <time> · by
    <who>` line's, "" without one and once a final report (not one asked early) stands after it, which ends
    the mark with the task. The board's markedPriority reads the same (tests/fixtures/priority-marks.json).
    A line ends at a line feed and nowhere else."""
    mark = ""
    for line in text.split("\n"):
        if line.startswith(("> priority on · ", "> priority off · ")):
            mark = line.split()[2]
        elif FINAL.match(line):
            mark = ""
    return mark


def story_priority(story):
    """priority_mark of a story's file, "" without one."""
    if not NAMED.match(story or ""):
        return ""
    try:
        return priority_mark((STATE.parent.parent / "stories" / f"{story}.md").read_bytes().decode("utf-8", errors="replace"))
    except OSError:
        return ""


def folder_workspace(folder, known=None):
    """The one workspace that lists the folder, or one above it; "" when none does and when more
    than one does: a folder two workspaces work in decides nothing."""
    known = workspaces() if known is None else known
    at = os.path.realpath(folder)
    holds = [name for name, w in known.items() if any(at == f or at.startswith(f.rstrip("/") + "/") for f in w["folders"])]
    return holds[0] if len(holds) == 1 else ""


def spawner():
    """The workspace of the session this process runs in, "" outside a session and for a session
    that has none. CLAUDE_PID names the session's process."""
    pid = os.environ.get("CLAUDE_PID", "")
    return next((e["workspace"] for e in kept()["sessions"].values()
                 if pid.isdigit() and e.get("pid") == int(pid) and e.get("workspace")), "")


def workspace(story="", asked="", by="", folder="", known=None):
    """A launch's workspace and what named it, (name, source), the first of these that names a
    listed one: the story's own file (`story`), the launch's own word (`asked`), the session that
    spawns it (`by`), the launch's folder when exactly one workspace lists it (`folder`). With
    none, (DEFAULT, ""): nothing named one, and nothing is written down as if something had."""
    known = workspaces() if known is None else known
    for source, name in (("story", story and story_workspace(story, known)), ("asked", asked), ("spawner", by),
                         ("folder", folder and folder_workspace(folder, known))):
        if name and name in known:
            return name, source
    return DEFAULT, ""


class Backend:
    """The requests, each with the answer of a backend that has none."""
    name = program = ""

    def available(self):
        return bool(shutil.which(self.program))

    def locate(self, pid=None, sid=None, name=None):
        return None

    def here(self):
        return None

    def place(self, id):
        """The place of an id that comes from outside flowkit (`flowkit-session --place`)."""
        return Place(id, False, None)

    def screen(self, place):
        return []

    def bottom(self, place):
        return []

    def parked(self, place):
        return ""

    def draft(self, place):
        return False

    def type(self, place, text, how=LINE, settled=None):
        return "not typed"

    def escape(self, place):
        return False

    def key(self, place, keys):
        return "not typed"

    def raw(self, place, data):
        return "not typed"

    def shot(self, place):
        return None

    def above(self, place, n):
        return None

    def story(self, place):
        entry = registered(self.name, place.id if isinstance(place, Place) else place)
        return entry.get("story") or "" if entry else ""

    def last_input(self):
        return None

    def places(self):
        return []

    def label(self, states, groups):
        return None

    def close(self, place):
        return False

    def looked_at(self):
        """{place: when the user last used a view of it}, or None where the backend cannot tell."""
        return None

    def pick(self, place, client=""):
        return False

    def target(self):
        return ""

    def absent(self, target):
        return "", ""

    def beside(self, target):
        return ""

    def plan(self, launch, listed=None):
        raise Refused("nowhere", "nothing to launch in")

    def open(self, launch, plan, say=None, again=None, dialog=None):
        raise Refused("nowhere", "nothing to launch in")


class Tmux(Backend):
    """An interactive session in a tmux pane; FLOWKIT_TMUX_SOCKET names another server than the
    default one."""
    name = program = "tmux"

    @staticmethod
    def pane(place):
        return place.id if isinstance(place, Place) else place

    def finder(self):
        """One reading of the panes and of the processes, for any number of sessions: a function
        from a session's pid to its place. A pane's pid is the shell that started the session, so
        the session is found through its parent processes; one that shows a sign of being a
        Remote Control bridge's (thread()) has no pane."""
        panes = {}
        for line in tmux("list-panes", "-a", "-F", "#{pane_pid} #{pane_id} #{pane_in_mode}").stdout.splitlines():
            p, pane, in_mode = (line.split() + ["", "", ""])[:3]
            if p.isdigit():
                panes[int(p)] = (pane, in_mode)
        table = processes()
        above = {pid: parent for pid, (parent, _) in table.items()}

        def find(pid):
            if thread(pid, table):  # the pane above it is its bridge's
                return None
            for _ in range(4):
                if pid in panes:
                    pane, in_mode = panes[pid]
                    return Place(pane, in_mode != "0", None)
                pid = above.get(pid)
                if pid is None:
                    return None
            return None
        return find

    def locate(self, pid=None, sid=None, name=None):
        return self.finder()(pid)

    def here(self):
        """None too when another server is named than the one this process runs in: pane ids
        repeat across servers."""
        pane, sock = os.environ.get("TMUX_PANE"), aimed()[0]
        if sock and os.path.basename(os.environ.get("TMUX") or "x").split(",")[0] != sock:
            return None
        return Place(pane, False, None) if pane else None

    def place(self, id):
        """With the pane's copy mode as it is now, which only a place found through its session
        knew: a pane tmux does not list is in none."""
        for line in tmux("list-panes", "-a", "-F", "#{pane_pid} #{pane_id} #{pane_in_mode}").stdout.splitlines():
            _, pane, in_mode = (line.split() + ["", "", ""])[:3]
            if pane == id:
                return Place(id, in_mode != "0", None)
        return Place(id, False, None)

    def screen(self, place):
        return rows(tmux("capture-pane", "-p", "-e", "-t", self.pane(place)).stdout)

    def bottom(self, place):
        found = tmux("capture-pane", "-p", "-t", self.pane(place)).stdout.splitlines()
        while found and not found[-1].strip():
            found.pop()
        return found[-BOTTOM:]

    def held(self, place):
        """Whether another process restarts the session of this pane, and still runs: nothing else types
        there until it is back."""
        record = kept()["places"].get(f"{self.name} {self.pane(place)}") or {}
        return bool(record.get("restart")) and claimed(record) and alive(record["by"])

    def parked(self, place):
        return "busy" if self.held(place) else stuck(self.screen(place))

    def draft(self, place):
        """Text sits in the prompt box: the last row that starts with the prompt mark."""
        found = [row for row in self.screen(place) if PROMPT_LINE.match(row[0])]
        return bool(found) and bool(drafted(found[-1]))

    def type(self, place, text, how=LINE, settled=None):
        """The text and Enter go in one tmux call, so nothing else typing into panes lands in
        between. A `;` that ends the text goes as its key: tmux takes one that ends an argument for
        the end of a command and types the text without it. Why not: busy (held(), however it is typed
        but as LINE), copy mode and parked's (FREE, COMMAND), copy mode again for a text of several
        lines however it is typed, not settled (ESCAPE, when `settled` is given and, called after the
        Escape, does not answer True), not typed (tmux refused the keys)."""
        pane = self.pane(place)
        if how != LINE and self.held(pane):
            return "busy"
        if "\n" in text and (place if isinstance(place, Place) else self.place(pane)).copy:
            return "copy mode"  # there a paste reaches the program without its brackets, and the Enter after it does not
        if how in (FREE, COMMAND):
            why = "copy mode" if isinstance(place, Place) and place.copy else self.parked(place)
            if why:
                return why
        if how == ESCAPE:
            tmux("send-keys", "-t", pane, "Escape")
            if settled is not None and not settled():
                return "not settled"
            time.sleep(PAUSE)
        clear = ("send-keys", "-t", pane, "C-u", ";") if how in (OVER, ESCAPE) else ()
        if "\n" in text:
            return self.pasted(pane, text, clear)
        body = text.rstrip(";")
        literal = ("send-keys", "-t", pane, "-l", "--", body, ";") if body or not text else ()
        last = ("send-keys", "-t", pane, "-H", *["3b"] * (len(text) - len(body)), ";") if body != text else ()
        sent = tmux(*clear, *literal, *last, "run-shell", f"sleep {PAUSE}", ";", "send-keys", "-t", pane, "Enter")
        return "" if sent.returncode == 0 else "not typed"

    @staticmethod
    def pasted(pane, text, first=()):
        """A text of several lines as one paste, then Enter: typed as keys, each line's end would
        be an Enter of its own. tmux puts the paste in brackets where the program in the pane
        asked for them, as Claude Code does, and ends each line with a carriage return, as a
        terminal's paste does. The text goes in on tmux's standard input, so nothing in it is
        read as tmux's own; `first` is what tmux does before, in the same call."""
        buffer = f"flowkit-{os.getpid()}"
        sent = tmux(*first, "load-buffer", "-b", buffer, "-", ";", "paste-buffer", "-d", "-p", "-b", buffer, "-t", pane, ";",
                    "run-shell", f"sleep {PAUSE}", ";", "send-keys", "-t", pane, "Enter", input=text)
        if sent.returncode:
            tmux("delete-buffer", "-b", buffer)  # the paste, which takes the buffer away, did not run
        return "" if sent.returncode == 0 else "not typed"

    def escape(self, place):
        return tmux("send-keys", "-t", self.pane(place), "Escape").returncode == 0

    def key(self, place, keys):
        """Each key as its own send-keys, PAUSE apart, all in one tmux call: keys that arrive
        together are read by the TUI as a paste, and an Escape with a key right behind it as
        that key with Alt. Why not: copy mode (there the keys would move tmux's own cursor), not
        typed (tmux refused them)."""
        if isinstance(place, Place) and place.copy:
            return "copy mode"
        cmds = []
        for name in keys:
            cmds += [";", "run-shell", f"sleep {PAUSE}", ";", "send-keys", "-t", self.pane(place), KEYS[name][0]]
        return "" if tmux(*cmds[4:]).returncode == 0 else "not typed"

    def raw(self, place, data):
        """The bytes of one key in one send-keys, so that the program reads them together: an
        arrow is three, and apart they are an Escape and two letters. Why not: as key()."""
        if isinstance(place, Place) and place.copy:
            return "copy mode"
        return "" if tmux("send-keys", "-t", self.pane(place), "-H", *(f"{byte:02x}" for byte in data)).returncode == 0 else "not typed"

    def shot(self, place):
        """The pane's size, its cursor and its rows from one tmux call, so that the cursor is the
        one of those rows. The rows keep the blanks they end on (-N): a row coloured to the
        screen's edge ends on coloured ones. All of it is the program's own also while the pane
        is in copy mode, which tmux draws for its clients alone. None for a pane tmux does not
        have."""
        pane = self.pane(place)
        got = tmux("display-message", "-p", "-t", pane, "#{pane_width} #{pane_height} #{cursor_x} #{cursor_y} #{cursor_flag}",
                   ";", "capture-pane", "-p", "-e", "-N", "-t", pane)
        head, _, text = got.stdout.partition("\n")
        size = head.split()
        if got.returncode or len(size) != 5 or not all(n.isdigit() for n in size):
            return None
        cols, high, x, y, shown = map(int, size)
        lines = text.split("\n")[:high]
        return Shot(cols, high, min(x, cols - 1), y, bool(shown), tuple(lines + [""] * (high - len(lines))))

    def above(self, place, n):
        """What has scrolled off the pane, of which tmux keeps `history-limit` rows: the n nearest
        the screen. tmux is asked how many it keeps in the same call: where it keeps fewer than
        are asked for, the capture's first row is counted from the screen's top."""
        pane = self.pane(place)
        got = tmux("display-message", "-p", "-t", pane, "#{history_size}", ";", "capture-pane", "-p", "-t", pane, "-S", f"-{n}", "-E", "-1")
        head, _, text = got.stdout.partition("\n")
        if got.returncode or not head.strip().isdigit():
            return None
        kept = min(n, int(head))
        return text.split("\n")[:-1][-kept:] if kept else []

    def story(self, place):
        """What the last launch into the pane wrote while no session has registered there since,
        else the story of the session registered there, else what an older launch left."""
        record = kept()["places"].get(f"{self.name} {self.pane(place)}") or {}
        if "story" in record:
            return record["story"] or ""
        entry = registered(self.name, self.pane(place))
        return entry.get("story") or "" if entry else self.marked(place)[0]

    def last_input(self):
        seen = [int(x) for x in tmux("list-clients", "-F", "#{client_activity}").stdout.split() if x.isdigit()]
        return max(seen) if seen else None

    def shell(self, place):
        """The process a pane started, its shell's: None for a pane that is gone."""
        pid = tmux("display-message", "-p", "-t", self.pane(place), "#{pane_pid}").stdout.strip()
        return int(pid) if pid.isdigit() else None

    def front(self, place):
        """Whether the shell a pane started is what its terminal runs now, at its prompt: False while a
        program it started is, None where the pane or its shell is gone."""
        pid = self.shell(place)
        ids = subprocess.run(["ps", "-o", "pgid=,tpgid=", "-p", str(pid)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=10).stdout.split() if pid else []
        return ids[0] == ids[1] if len(ids) == 2 else None

    def home(self, place):
        """The tmux session a pane is in, "" for a pane that is gone."""
        return tmux("display-message", "-p", "-t", self.pane(place), "#{session_name}").stdout.strip()

    def plain(self, place):
        """The pane out of copy mode and of any other of tmux's modes, in which keys reach no program."""
        tmux("copy-mode", "-q", "-t", self.pane(place))

    def tab(self, sess, name, cwd):
        """The pane of a new tab after the last one of a tmux session, or of the server's first where that
        one is gone. The tab is no story's: it carries no mark."""
        if tmux("has-session", "-t", only(sess)).returncode:
            sess = (tmux("list-sessions", "-F", "#{session_name}").stdout.splitlines() or [""])[0]
        if not sess:
            raise Refused("nowhere", "no tmux session to open a tab in")
        return self.ask("new-window", "-d", "-a", "-t", within(sess, "{end}"), "-n", name, "-c", cwd, "-P", "-F", "#{pane_id}")

    def stand(self, sess, env):
        """The tmux session `sess`, made where it is not there, by a restore: the server starts with it, and with `env`, where none runs.
        Its FIRST option makes a launch into it wait (absent()) until the restore is over (restored()) or the server has settled."""
        if tmux("has-session", "-t", only(sess)).returncode:
            made = tmux("new-session", "-d", "-s", sess, ";", "set-option", "-t", only(sess), FIRST, "1", env=env)
            if made.returncode:
                raise Refused("failed", made.stderr.strip() or "tmux new-session failed")

    def restores(self):
        """Whether the user's tmux.conf has tmux-continuum bring its own save back at a server's start."""
        return tmux("show-options", "-gqv", "@continuum-restore").stdout.strip() == "on"

    def restored(self):
        """Says on the server that its restore is over: launches wait no more."""
        tmux("set-option", "-g", RESTORED, str(int(time.time())))

    def marked(self, place):
        """What the tab a pane sits in was opened for, as the launch marked it: (story, adhoc). The
        mark is the tab's place in the layout, which plan() reads to find a story's tabs. What a
        session is filed under is in STATE since 0.15.1: a tab an older launch opened, and a
        session that started before 0.15.0 and registered nothing, are read from here until the
        first minor after 2026-12-11."""
        story, _, adhoc = tmux("display-message", "-p", "-t", self.pane(place),
                               f"#{{@flowkit_story}}{SEP}#{{@flowkit_adhoc}}").stdout.strip("\n").partition(SEP)
        return story, bool(adhoc)

    def places(self):
        """Every pane as a dict. `id`; `pid`, its shell's; where it is: `sess`, its tab's `wid`,
        `widx` and `wname`, its `pidx` in the tab; `cmd`, what runs in it (a shell's name, Claude
        Code's version). And what tmux keeps for it: `story` and `slug`, what its tab was opened
        for (`slug` is empty in the tab of the one-offs); `hold`, the user's own switch that keeps
        the tab; `born`, when a launch was last typed into it or its tab was opened; `rung` and
        `parked`, which a tick before 0.15.0 kept here, read where STATE has none until the first
        minor after 2026-12-11;
        `title`, what the pane shows as its name. `story`, `slug` and `born` are the ones of the
        last launch into the pane where STATE has it, tmux's for a tab an older launch opened."""
        fmt = SEP.join(["#{pane_pid}", "#{pane_id}", "#{session_name}", "#{window_id}", "#{window_index}",
                        "#{window_name}", "#{pane_index}", "#{pane_current_command}",
                        "#{@flowkit_story}#{@flowkit_adhoc}", "#{@flowkit_story}", "#{@flowkit_hold}#{@cc_hold}",
                        "#{@flowkit_born}", "#{@flowkit_rung}", "#{@flowkit_parked}", "#{pane_title}"])
        keys = ("pid", "id", "sess", "wid", "widx", "wname", "pidx", "cmd", "story", "slug", "hold", "born", "rung",
                "parked", "title")
        found = [dict(zip(keys, line.split(SEP, len(keys) - 1)))  # the title is last and may hold anything
                 for line in tmux("list-panes", "-a", "-F", fmt).stdout.splitlines() if line]
        doc = kept()
        sessions = {e.get("place"): e for e in doc["sessions"].values() if e.get("backend") == self.name}
        for pane in found:
            record = doc["places"].get(f"{self.name} {pane['id']}") or {}
            if "story" in record:
                pane["slug"] = record["story"] or ""
                pane["story"] = pane["slug"] or ("adhoc" if record.get("adhoc") else "")
            born = [int(at) for at in (record.get("born"), (sessions.get(pane["id"]) or {}).get("born"), pane.get("born"))
                    if str(at or "").isdigit()]
            if born:
                pane["born"] = str(max(born))
        return found

    def label(self, states, groups):
        """`states`: {pane: its word} for each pane that shows one in its border; `groups`: {tab:
        (how many of its sessions wait on the user, the tab's word)}. What is not named loses its
        label. Only what differs from what is shown is written, in one call."""
        def write(scope, at, option, value):
            return [";", "set-option", scope, *(() if value else ("-u",)), "-t", at, option, *((value,) if value else ())]
        shown = tmux("list-panes", "-a", "-F", f"p{SEP}#{{pane_id}}{SEP}#{{@flowkit_state}}", ";", "list-windows", "-a",
                     "-F", f"w{SEP}#{{window_id}}{SEP}#{{@flowkit_wait}}{SEP}#{{@flowkit_tab}}").stdout
        cmds = []
        for line in shown.splitlines():
            kind, at, state, word = (line.split(SEP) + ["", "", ""])[:4]
            if kind == "p" and states.get(at, "") != state:
                cmds += write("-p", at, "@flowkit_state", states.get(at, ""))
            elif kind == "w":
                n, want = groups.get(at, (0, ""))
                if (str(n) if n else "") != state:
                    cmds += write("-w", at, "@flowkit_wait", str(n) if n else "")
                if want != word:
                    cmds += write("-w", at, "@flowkit_tab", want)
        if cmds:
            tmux(*cmds[1:])

    def close(self, place):
        return tmux("kill-pane", "-t", self.pane(place)).returncode == 0

    def looked_at(self):
        """{pane: when the user last pressed a key or clicked in a client that shows it, epoch
        seconds}: the active pane of each attached client's tab."""
        seen = {}
        for line in tmux("list-clients", "-F", f"#{{pane_id}}{SEP}#{{client_activity}}").stdout.splitlines():
            pane, _, at = line.partition(SEP)
            if at.isdigit():
                seen[pane] = max(seen.get(pane, 0), int(at))
        return seen

    def pick(self, place, client=""):
        return tmux("switch-client", *(["-c", client] if client else []), "-t", self.pane(place)).returncode == 0

    def session(self):
        """The tmux session the terminal this runs in is attached to."""
        return tmux("display-message", "-p", "#{session_name}").stdout.strip()

    @staticmethod
    def ask(*args):
        """tmux for a launch: what it printed, Refused when it refuses. tmux starts a pane a
        process creates with that process's PATH, not the server's, so a launch calls it with
        cleaned()'s."""
        done = tmux(*args, env=cleaned())
        if done.returncode:
            raise Refused("failed", done.stderr.strip() or f"tmux {args[0]} failed")
        return done.stdout.rstrip("\n")

    @staticmethod
    def folder(at):
        """The CLAUDE_CONFIG_DIR a shell starts with in a pane or a session of tmux's, "" for none: what a format gives for a
        name that is no format's own is the environment tmux hands a new pane."""
        return tmux("display-message", "-p", "-t", at, "#{CLAUDE_CONFIG_DIR}").stdout.strip()

    def target(self):
        """`<server>/<session>`: the server as `tmux -L` names it and the session in it whose tabs a
        launch joins. The ones a caller names (aimed()), else the session of the pane this runs
        in, else the server's first."""
        sock, sess = aimed()
        if not sock and not os.environ.get("TMUX"):
            raise Refused("outside", "not inside tmux")
        if not sess:
            here = self.here()
            sess = self.ask("display-message", "-p", "-t", here.id, "#{session_name}") if here else \
                (tmux("list-sessions", "-F", "#{session_name}").stdout.splitlines() or [""])[0]
        if not sess:
            raise Refused("nowhere", "no tmux session to launch in" + (f" on server '{sock}'" if sock else ""))
        return f"{sock or os.path.basename(os.environ.get('TMUX', '').split(',')[0])}/{sess}"

    def absent(self, target):
        """The session a target names, on the server tmux() reaches. One that is not there is made
        by open(), but only on a server that has settled: started SETTLING ago or longer, or with
        its RESTORED option set. Until then whatever restores the server's sessions may still be
        at work, and a session made under it can end that restore. So can a launch into the session
        a server that flowkit started itself began with (FIRST, server_line()): it waits the same
        way. With no server the launch waits too: a launch starts none."""
        sock, _, sess = target.partition("/")
        there = not tmux("has-session", "-t", only(sess)).returncode
        if there and not tmux("show-options", "-qv", "-t", only(sess), FIRST).stdout.strip():
            return "", ""
        born = tmux("display-message", "-p", "#{start_time}")
        if born.returncode:
            return "server", f"no tmux server '{sock}' runs: start tmux, and the launch goes to its session '{sess}'"
        born = born.stdout.strip()
        if born.isdigit() and time.time() - int(born) >= SETTLING or tmux("show-options", "-gqv", RESTORED).stdout.strip():
            return ("", "") if there else ("session", "")
        return "restore", (f"tmux server '{sock}' started under {SETTLING // 60} minutes ago and may still be restoring its "
                           f"sessions: " + (f"a launch goes into session '{sess}'" if there else f"session '{sess}' is made")
                           + " once it has settled")

    def beside(self, target):
        return target.partition("/")[0] + "/"

    def plan(self, launch, listed=None):
        """The pane: the one given; else an idle shell or a free slot in the story's tabs, in the
        order of their parts; else a new tab `<story>[-<part>]` after the last tab, in a session
        still to be made (`make`) when the target's is not there. The reporter:
        whenever the story has none running or being launched, in slot 1 of a new tab, else in a
        pane after the last. `pane` is "new" for one still to be made. A pane another launch has
        claimed is no idle shell, whatever it runs yet."""
        key = "@flowkit_adhoc" if launch.adhoc else "@flowkit_story"
        sess, here = launch.target.partition("/")[2], self.here()
        plan = types.SimpleNamespace(sess=sess, key=key, pane=launch.place, win="", tab="", part=1, claim="", reporter="",
                                     make=False)
        if launch.place:
            cmd = self.ask("display-message", "-p", "-t", launch.place, "#{pane_current_command}")
            if cmd not in SHELLS:
                raise Refused("busy", f"pane {launch.place} is running '{cmd}', not an idle shell")
            if claimed(kept()["places"].get(f"{self.name} {launch.place}") or {}):
                raise Refused("busy", f"pane {launch.place} is another launch's: its session is starting there")
            # A tab opened by hand for this one pane becomes the story's next tab: the closer may close it
            # once the story is finished, and the story's next launch finds it. A tab with other panes in
            # it stays the user's: the closer closes whole tabs.
            plan.win, panes, marked = (self.ask("display-message", "-p", "-t", launch.place,
                                                "#{window_id} #{window_panes} #{@flowkit_story}#{@flowkit_adhoc}").split(None, 2) + ["", ""])[:3]
            if not launch.adhoc and panes == "1" and not marked:
                parts = [f.split() for f in self.ask("list-windows", "-t", only(sess), "-F", f"#{{{key}_part}} #{{{key}}}").splitlines()]
                plan.part = max((int(f[0]) for f in parts if len(f) > 1 and f[1] == launch.story and f[0].isdigit()), default=0) + 1
                plan.claim = plan.win
        else:
            found = tmux("list-windows", "-t", only(sess), "-F", f"#{{{key}_part}} #{{window_id}} #{{window_panes}} #{{{key}}}")
            plan.make = bool(found.returncode)
            tabs = [f.split() for f in found.stdout.splitlines()]
            parts = 0
            for part, win, panes in sorted((int(f[0]), f[1], int(f[2])) for f in tabs if len(f) > 3 and f[3] == launch.story
                                           and f[0].isdigit() and f[2].isdigit()):
                parts = part
                if plan.pane:
                    continue
                idle = "" if launch.fresh else self.idle(win, here)
                if idle:
                    plan.pane, plan.win = idle, win
                elif panes < SLOTS:
                    plan.pane, plan.win = "new", win
            if not plan.pane:
                plan.part = parts + 1
                plan.tab = launch.story if plan.part == 1 else f"{launch.story}-{plan.part}"
                plan.pane = "new"
        if launch.reporter and not running(self, launch.reporter, listed or []):
            plan.reporter = "in slot 1" if plan.tab else "in a pane after the last"

        def show(launch):
            tab = f"new tab {plan.tab} " + (f"in a new tmux session {plan.sess}" if plan.make else "after the last one") \
                if plan.tab else self.ask("display-message", "-p", "-t", plan.win, "#{window_name}")
            return [("tab", tab + (f" (becomes tab {plan.part} of the story)" if plan.claim else "")),
                    ("pane", "<new, tiled after the last pane>" if plan.pane == "new" else plan.pane),
                    ("send", f"cd '{launch.cwd}' && clear; " + command(
                        launch, launch.args, self.folder(only(sess) if plan.pane == "new" else plan.pane)))]
        plan.show = show
        return plan

    def idle(self, win, here):
        """The first idle shell pane of a window that is not the pane this runs in, nor one another
        launch has claimed."""
        places = kept()["places"]
        for line in tmux("list-panes", "-t", win, "-F", "#{pane_id} #{pane_current_command} #{pane_dead} #{pane_in_mode}").stdout.splitlines():
            pane, cmd, dead, mode = (line.split() + ["", "", "", ""])[:4]
            if pane != (here.id if here else "") and dead == "0" and mode == "0" and cmd in SHELLS \
                    and not claimed(places.get(f"{self.name} {pane}") or {}):
                return pane
        return ""

    def split(self, win, cwd):
        """A new pane after the window's last one, so tiling keeps launch order."""
        last = self.ask("list-panes", "-t", win, "-F", "#{pane_id}").splitlines()[-1]
        pane = self.ask("split-window", "-d", "-t", last, "-c", cwd, "-P", "-F", "#{pane_id}")
        self.ask("select-layout", "-t", win, "tiled")
        return pane

    def mark(self, win, plan, launch):
        """Marks a window as the story's tab. The launch stamp comes first, in the same command: the
        story closer runs at a status-line redraw where no timer runs the tick, and opening a window
        is one, so it lists the panes within milliseconds and must never see a story tab of bare
        shells without a stamp. Each pane's top border names its slot, its session and the state
        the tick sets."""
        self.ask("set-option", "-w", "-t", win, "@flowkit_born", str(int(time.time())),
                 ";", "set-option", "-w", "-t", win, plan.key, launch.story,
                 ";", "set-option", "-w", "-t", win, f"{plan.key}_part", str(plan.part),
                 ";", "set-option", "-w", "-t", win, "pane-border-status", "top",
                 ";", "set-option", "-w", "-t", win, "pane-border-format",
                 " #{pane_index} #{s/^[^a-zA-Z0-9]+//:pane_title}#{?#{@flowkit_state}, · #{?#{==:#{@flowkit_state},waiting},"
                 "#[reverse] NEEDS YOU #[noreverse],#{@flowkit_state}},} ")

    def opened(self, plan, launch):
        """(the window, its one pane) of the new tab a plan names, marked as the story's."""
        # after the last tab, wherever tmux finds it then: an index counted here is one two stories can both take
        win = (plan.make and self.make(plan, launch)) or self.ask(
            "new-window", "-d", "-a", "-t", within(plan.sess, "{end}"), "-n", plan.tab, "-c", launch.cwd, "-P", "-F", "#{window_id}")
        self.mark(win, plan, launch)
        return win, self.ask("list-panes", "-t", win, "-F", "#{pane_id}").splitlines()[0]

    def reopened(self, launch):
        """A new pane, nothing typed into it, for a session that ran before a restart of the computer: where its launch would
        get one, in the story's tab or the one of the one-offs, or in a tab of its own (tab()) for one of no group."""
        if not launch.story:
            return self.tab(launch.target.partition("/")[2], launch.name, launch.cwd)
        plan = self.plan(launch)
        return self.opened(plan, launch)[1] if plan.tab else self.split(plan.win, launch.cwd)

    def open(self, launch, plan, say=None, again=None, dialog=None):
        """Makes the panes the plan names and types the reporter's line and the session's into
        them, then waits for each in turn. A pane is this launch's from the moment it is made or
        picked (launched()), before anything is typed into it; a pane another launch claimed
        first is Refused as busy. A reporter that did not start (its line never ran, it exited
        twice) is a warning: the session's line is typed by then, so the launch is the session's
        to answer for, and the story's next launch starts a reporter."""
        pane, win, reporter, created = plan.pane, plan.win, "", 0
        if plan.tab:
            win, pane = self.opened(plan, launch)
            if plan.reporter:
                reporter, pane = pane, self.split(win, launch.cwd)
            created = 1
        elif pane == "new":
            reporter = self.split(win, launch.cwd) if plan.reporter else ""
            pane, created = self.split(win, launch.cwd), 1
        else:
            if not launched(self.name, pane, launch.story, launch.adhoc, launch.name, launch.workspace, launch.role):
                raise Refused("busy", f"pane {pane} is another launch's: its session is starting there")
            if plan.claim:
                self.mark(plan.claim, plan, launch)
            reporter = self.split(win, launch.cwd) if plan.reporter else ""
        for made, name in ([(reporter, launch.reporter)] if reporter else []) + ([(pane, launch.name)] if created else []):
            launched(self.name, made, launch.story, launch.adhoc, name, launch.workspace, launch.role if made == pane else "")
        tab = self.ask("display-message", "-p", "-t", pane, "#{window_name}")
        tokens = [self.typed(reporter, launch.reporter, launch.reporter_args, launch)] if reporter else []
        tokens.append(self.typed(pane, launch.name, launch.args, launch))
        if launch.unlock:
            launch.unlock()
        # The reporter's answer comes before the session's: a session that exits twice still
        # leaves a caller knowing that a reporter runs.
        if reporter:
            try:
                yield self.start(reporter, launch.reporter, launch.reporter_args, tab, launch, 1, say, again, dialog, tokens[0])
            except Refused as e:
                if say:
                    say(f"warning: {e}; the story's next launch starts its reporter")
        yield self.start(pane, launch.name, launch.args, tab, launch, created, say, again, dialog, tokens[-1])

    def make(self, plan, launch):
        """The session a plan found missing, made with the story's tab as its one window: that
        window's id, "" when the session is there after all (another launch made it). Refused
        where absent() says the launch waits. tmux is told to start no server for it (-N),
        should the one asked be gone by now."""
        what, why = self.absent(launch.target)
        if what in WAITS:
            raise Refused(what, why)
        if not what:
            return ""
        made = tmux("-N", "new-session", "-d", "-s", plan.sess, "-n", plan.tab, "-c", launch.cwd, "-P", "-F", "#{window_id}",
                    env=cleaned())
        if made.returncode:
            what, why = self.absent(launch.target)
            if what:
                raise Refused(what if what in WAITS else "failed", why or made.stderr.strip() or "tmux new-session failed")
        return "" if made.returncode else made.stdout.strip()

    def typed(self, pane, name, args, launch):
        """The launch, typed into the pane's shell, and its token: a file the typed line removes
        before it starts the session, and starts nothing without. So a token that is gone says
        the line ran, and a launcher that removes it first has taken the line back for good. The
        stamp in the pane is for a tick of 0.15.0, which reads the launch from there; what an
        older tick kept of the pane's last session goes with it."""
        launched(self.name, pane, launch.story, launch.adhoc, name, launch.workspace, launch.role if name == launch.name else "", launch.restart,
                 launch.ours)
        tokens = STATE.parent / "typed"
        tokens.mkdir(parents=True, exist_ok=True)
        for old in tokens.iterdir():  # of a line that never ran: it starts nothing later either
            with contextlib.suppress(OSError):
                if time.time() - old.stat().st_mtime > GONE:
                    old.unlink()
        token = tokens / f"{os.getpid()}-{pane.lstrip('%')}-{os.urandom(4).hex()}"
        token.write_text("")
        line = command(launch, args, self.folder(pane))
        self.ask("set-option", "-p", "-t", pane, "@flowkit_born", str(int(time.time())),
                 ";", "set-option", "-p", "-u", "-t", pane, "@flowkit_parked")
        self.ask("send-keys", "-t", pane, "C-u")  # anything half-typed would prefix the command
        self.ask("send-keys", "-t", pane,
                 f"cd '{launch.cwd}' && clear; command rm -- '{token}' 2>/dev/null && {line}", "Enter")
        return token

    def start(self, pane, name, args, tab, launch, created, say, again, dialog, token):
        """Waits for the launch typed into a pane (`token`: its line's), up to 15 s, until Claude
        Code lists a session of that name under the pane's shell and Remote Control has printed
        its link, 30 s more for the link alone. A pane that is a bare shell again within the 15 s,
        its line run and no session of the name listed, means claude exited at start-up, so the
        launch is typed once more into that pane, once `again` let it; a second exit is Refused,
        the output left in the pane. A pane with nothing listed at 15 s is a launch all the same
        (`up` False) when its line ran or a process sits under its shell (a prompt, a slow start):
        it gets the warning, never a second launch; when its screen ends on a dialog the warning
        and `parked` carry the dialog's first line. Else the line is taken back: with its token
        removed here nothing can start any more, so a pane made for it is closed, the claim given
        back and the launch Refused as unstarted. A dialog is never answered here: what it asks is
        the user's to decide. Never types /remote-control: with the flag passed that opens the
        Remote Control panel, which holds back background-task results while open."""
        def shown(*more):
            return tmux("capture-pane", "-p", "-J", *more, "-t", pane).stdout

        shell = self.ask("display-message", "-p", "-t", pane, "#{pane_pid}")
        link, tried, up, seen, i, sid = None, 1, False, False, 0, ""
        while i < STARTING:
            i += 1
            time.sleep(1)
            screen = shown("-S", "-80")
            try:
                listed, above = agents(), parents()
            except (OSError, ValueError, subprocess.SubprocessError):
                listed, above = [], {}
            row = next((a for a in listed if isinstance(a, dict) and a.get("name") == name and a.get("pid")
                        and str(above.get(a["pid"])) == shell), None)
            up, sid = up or bool(row), (row or {}).get("sessionId") or sid
            link = LINK.search(screen)
            if up and (link or not launch.rc):
                break
            if up:
                continue
            # The shell again, once claude was seen running or from the third second on (right after
            # Enter the pane can still read as the shell), and the line run (a shell slow to start
            # has it typed ahead, unread).
            if self.ask("display-message", "-p", "-t", pane, "#{pane_current_command}") not in SHELLS:
                seen = True
                continue
            if not (seen or i >= 3) or token.exists():
                continue
            if tried == 2:
                raise Refused("exited", f"session '{name}' exited twice at start-up in pane {pane}; its output is in the pane")
            if again:
                again(name)
            if say:
                say(f"warning: session '{name}' exited at start-up in {pane}; typed again")
            tried, i, seen = 2, 0, False
            token = self.typed(pane, name, args, launch)
        if up and launch.rc and not link:
            for _ in range(LINKING):
                time.sleep(1)
                link = LINK.search(shown("-S", "-80"))
                if link:
                    break
        parked = ""
        if not up:
            try:
                under = shell in map(str, parents().values())
            except (OSError, ValueError, subprocess.SubprocessError):
                under = False
            if token.exists() and not under:
                try:
                    token.unlink()
                except OSError:  # gone just now: the line ran after all
                    pass
                else:
                    if created:
                        self.close(pane)
                    released(self.name, pane)
                    raise Refused("unstarted", f"the line typed for '{name}' into pane {pane} never ran and was taken back")
            parked = dialog(tmux("capture-pane", "-p", "-t", pane).stdout) if dialog else ""
            if say and parked:
                say(f"warning: session '{name}' is parked at a start-up prompt in {pane} ({parked}); answer it in the pane")
            elif say:
                say(f"warning: no session '{name}' came up in {pane} within 15s; check the pane (a folder trust prompt?)")
        index = self.ask("display-message", "-p", "-t", pane, "#{pane_index}")
        return Opened(name=name, place=pane, where=f"pane={index} id={pane} tab={tab}", up=up, created=created, tried=tried,
                      rc=(link.group(0) if link else "pending") if launch.rc else "off", parked=parked, sid=sid)


class Background(Backend):
    """A `claude --bg` session. It has no prompt box and no screen: a line reaches it as the
    prompt of a resume under its own id."""
    name, program = "background", "claude"

    def locate(self, pid=None, sid=None, name=None):
        """The newest background entry with that session id, or without one that name, among the
        stopped ones too: a stopped session keeps its entry, without a pid."""
        if not (sid or name):
            return None
        found = [a for a in agents("--all") if isinstance(a, dict) and a.get("kind") == "background"
                 and (a.get("sessionId") == sid if sid else a.get("name") == name)]
        row = max(found, key=lambda a: a.get("startedAt") or 0) if found else None
        return row and Place(row.get("sessionId"), False, row)

    def type(self, place, text, how=LINE, settled=None):
        """`claude --bg --resume` hands a stopped session the prompt under its own id; a live one
        would get a copy instead, so a live one is stopped first. Why not: waiting (FREE: a stop
        would throw its question away), no prompt box (COMMAND), not stopped (its process did not
        go), not typed (claude refused the resume)."""
        row = place.row
        if how == COMMAND:
            return "no prompt box"
        if how == FREE and mode(row) == "waiting":
            return "waiting"
        if row.get("pid"):
            subprocess.run(["claude", "stop", row["id"]], capture_output=True, text=True, timeout=30)
            for _ in range(int(STOPPING / PAUSE)):  # `stop` returns before the process is gone
                time.sleep(PAUSE)
                now = self.locate(sid=row.get("sessionId"), name=row.get("name"))
                if now is None or not now.row.get("pid"):
                    break
            else:
                return "not stopped"
            if how == ESCAPE:
                time.sleep(GRACE)
        sent = subprocess.run(["claude", "--bg", "--resume", row["sessionId"], text], cwd=row.get("cwd") or None,
                              capture_output=True, text=True, timeout=60, env=unmarked(os.environ))
        answer = Typed("" if sent.returncode == 0 else "not typed")
        answer.said = (sent.stdout or "") + (sent.stderr or "")
        return answer

    def plan(self, launch, listed=None):
        """The reporter: one per story, kept between closes. A stopped one is woken by the next
        ring, so only a story that never had one gets a new one."""
        try:
            known = agents("--all")
        except (OSError, ValueError, subprocess.SubprocessError):
            known = []
        first = bool(launch.reporter) and not launching(launch.reporter) and not any(
            isinstance(a, dict) and a.get("name") == launch.reporter for a in known)
        return types.SimpleNamespace(reporter="first" if first else "", show=lambda launch: [
            ("driver", self.name), ("run", f"cd '{launch.cwd}' && claude --bg {launch.args}")])

    def open(self, launch, plan, say=None, again=None, dialog=None):
        started = [(name, self.hand(name, args, launch)) for name, args in (
            [(launch.reporter, launch.reporter_args)] if plan.reporter else []) + [(launch.name, launch.args)]]
        if launch.unlock:
            launch.unlock()
        for name, short in started:
            yield self.start(name, short, launch, say)

    def hand(self, name, args, launch):
        """`claude --bg` hands the session to Claude's background service and prints its id, which
        is a launch: the id is this launch's claim until Claude Code lists the session. It refuses
        at once in a folder never trusted; it never waits at the prompt. The service hands every session the
        environment of the caller that started it, so this one's marks stay out of it."""
        done = subprocess.run(["bash", "-c", f"claude --bg {args}"], cwd=launch.cwd, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, env=unmarked(os.environ))
        said = done.stdout.rstrip("\n")
        if done.returncode:
            raise Refused(*(("untrusted", said) if "not trusted" in said else ("start", f"claude --bg failed:\n{said}")))
        found = re.search(r"^backgrounded · ([0-9a-f]+)", said, re.M)
        if not found:
            raise Refused("start", f"claude --bg printed no session id:\n{said}")
        launched(self.name, found.group(1), launch.story, launch.adhoc, name, launch.workspace,
                 launch.role if name == launch.name else "")
        return found.group(1)

    def start(self, name, short, launch, say):
        """Waits for a session `claude --bg` took, by its id: confirmed (`up`) when Claude Code
        lists it, which is also when its story is written under its session id; the Remote
        Control link shows in its log."""
        row = None
        for _ in range(STARTING):
            try:
                row = next((a for a in agents() if isinstance(a, dict) and a.get("id") == short), None)
            except (OSError, ValueError, subprocess.SubprocessError):
                row = None
            if row:
                break
            time.sleep(1)
        if row:
            released(self.name, short)
        if row and row.get("sessionId"):
            try:
                register(row["sessionId"], self.name, row["sessionId"], "" if launch.adhoc else launch.story, launch.adhoc,
                         row.get("pid"), workspace=launch.workspace, role=launch.role if name == launch.name else "", launch=True)
            except OSError:
                pass
        elif not row and say:
            say(f"warning: background session '{name}' ({short}) is not listed by claude agents after 15s; "
                f"check claude logs {short}")
        link = None
        for _ in range(LINKING if launch.rc else 0):
            link = LINK.search(claude("logs", short))
            if link:
                break
            time.sleep(1)
        return Opened(name=name, place=short, where=f"driver={self.name} id={short}", up=bool(row),
                      rc=(link.group(0) if link else "pending") if launch.rc else "off", sid=(row or {}).get("sessionId") or "")


class Driver(Backend):
    """A session in a place of a program flowkit does not know (a window, a tab, a pane of some
    multiplexer or terminal), reached through the executable `flowkit-driver-<name>`. It is run
    as `<executable> <request> [argument ...]` and answers on its standard output with exit 0;
    exit 2 says it has no answer to that request, any other exit that it failed, the reason on
    its standard error. Its requests (docs/drivers.md has them in full), the first three
    required:

      open <story> <name> <folder> <command>   a new place for that session of the story, the shell command started
                                               in it in that folder; prints the place's id
      list                                     every place it has, a line each: the id, a tab, the pid of the process
                                               it started there
      type <id> <text>                         the characters reach what runs there as if typed, control ones too
      screen <id>                              what the place shows, as text
      label <id> <word>                        the word the user sees beside it, none for an empty one
      close <id>                               the place goes, with what runs in it
      pick <id>                                the user's terminal turns to it

    The rest is flowkit's, here: a session is found through the processes above it, up to the
    one the driver started in its place; a line is its characters, then Enter after the same
    pause; what a prompt box holds is read from the screen; a launch is waited for by looking at
    Claude Code's list and at the driver's."""

    def __init__(self, name, path):
        self.name, self.program, self.path = name, f"flowkit-driver-{name}", path
        self.silent = set()  # the requests it has said it has no answer to: each is asked once

    @staticmethod
    def at(place):
        return place.id if isinstance(place, Place) else place

    def available(self):
        return os.access(self.path, os.X_OK)

    def ask(self, request, *args, env=None):
        """A request to the executable: (True, what it printed), (False, why it failed) or
        (None, "") where it has no answer to the request."""
        if request in self.silent:
            return None, ""
        done = subprocess.run([self.path, request, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=ASKING, env=env)
        if done.returncode == 2:
            self.silent.add(request)
            return None, ""
        return (True, done.stdout.rstrip("\n")) if done.returncode == 0 else (False, done.stderr.strip())

    def listed(self):
        """{a place's id: the pid of what the driver started there, None where it names none};
        None when it gave no list."""
        answered, said = self.ask("list")
        if not answered:
            return None
        found = {}
        for line in said.splitlines():
            at, _, pid = line.partition("\t")
            if at.strip():
                found[at.strip()] = int(pid) if pid.strip().isdigit() else None
        return found

    def finder(self):
        """As Tmux.finder: one reading of the places and of the processes, as a function from a
        session's pid to its place."""
        tops = {pid: at for at, pid in (self.listed() or {}).items() if pid}
        table = processes()
        above = {pid: parent for pid, (parent, _) in table.items()}

        def find(pid):
            if thread(pid, table):  # the place above it is its bridge's
                return None
            for _ in range(ABOVE):
                if pid in tops:
                    return Place(tops[pid], False, None)
                pid = above.get(pid)
                if pid is None:
                    return None
            return None
        return find

    def locate(self, pid=None, sid=None, name=None):
        return self.finder()(pid) if pid else None

    def here(self):
        return self.finder()(os.getpid())

    def shown(self, place):
        """What the driver prints for a place's screen, "" where it shows none."""
        answered, said = self.ask("screen", self.at(place))
        return said if answered else ""

    def screen(self, place):
        return rows(self.shown(place))

    def bottom(self, place):
        found = [text for text, _ in self.screen(place)]
        while found and not found[-1].strip():
            found.pop()
        return found[-BOTTOM:]

    def parked(self, place):
        """As in a tmux pane, read from the screen the driver shows; "" where it shows none, since
        nothing is known to be in the line's way."""
        found = self.screen(place)
        return stuck(found) if found else ""

    def draft(self, place):
        found = [row for row in self.screen(place) if PROMPT_LINE.match(row[0])]
        return bool(found) and bool(drafted(found[-1]))

    def type(self, place, text, how=LINE, settled=None):
        """The line's characters, then Enter (a carriage return) after the pause, each a request of
        its own; Ctrl-U before the line clears what is half typed, Escape goes first as its own
        character. A text of several lines goes as one paste (see Tmux.pasted). Why not: parked's (FREE, COMMAND, where the driver shows a screen), not
        settled (ESCAPE, as for tmux), not typed (the driver failed)."""
        at = self.at(place)
        if how in (FREE, COMMAND):
            why = self.parked(place)
            if why:
                return why
        if how == ESCAPE:
            self.ask("type", at, "\x1b")
            if settled is not None and not settled():
                return "not settled"
            time.sleep(PAUSE)
        if "\n" in text:  # several lines: one paste, in the brackets a terminal puts around one
            text = "\x1b[200~" + text.replace("\n", "\r") + "\x1b[201~"
        if not self.ask("type", at, ("\x15" if how in (OVER, ESCAPE) else "") + text)[0]:
            return "not typed"
        time.sleep(PAUSE)
        return "" if self.ask("type", at, "\r")[0] else "not typed"

    def escape(self, place):
        return bool(self.ask("type", self.at(place), "\x1b")[0])

    def key(self, place, keys):
        """Each key's characters as a `type` request of its own, PAUSE apart."""
        for n, name in enumerate(keys):
            if n:
                time.sleep(PAUSE)
            if not self.ask("type", self.at(place), KEYS[name][1])[0]:
                return "not typed"
        return ""

    def raw(self, place, data):
        """The key's bytes as the characters of one `type` request, decoded the way an argument
        is encoded, so that they arrive as given under every locale. Byte 0 is no part of an
        argument, so a key that sends it is not typed."""
        if 0 in data:
            return "not typed"
        return "" if self.ask("type", self.at(place), os.fsdecode(data))[0] else "not typed"

    def story(self, place):
        """What the last launch into the place wrote while no session has registered there
        since, else the story of the session registered there."""
        record = kept()["places"].get(f"{self.name} {self.at(place)}") or {}
        return record["story"] or "" if "story" in record else super().story(place)

    @staticmethod
    def marked(place):
        """A place carries no mark of its own: what it was opened for is in STATE alone."""
        return "", False

    def places(self):
        """Every place the driver lists, as a dict with the keys of a tmux pane. `id`; `pid`, of
        what the driver started there; `story`, `slug` and `born` from STATE (the last launch into
        it, else the session registered there). A place is its own group of one: `wid` is its
        id and `wname` its story. What only tmux knows is empty."""
        doc = kept()
        sessions = {e.get("place"): e for e in doc["sessions"].values() if e.get("backend") == self.name}
        found = []
        for at, pid in (self.listed() or {}).items():
            record, entry = doc["places"].get(f"{self.name} {at}") or {}, sessions.get(at) or {}
            known = record if "story" in record else entry
            slug = known.get("story") or ""
            born = [int(x) for x in (record.get("born"), entry.get("born")) if str(x or "").isdigit()]
            found.append({"id": at, "pid": str(pid or ""), "sess": "", "wid": at, "widx": "", "wname": slug or "-", "pidx": "",
                          "cmd": "", "story": slug or ("adhoc" if known.get("adhoc") else ""), "slug": slug, "hold": "",
                          "born": str(max(born)) if born else "", "rung": "", "parked": "", "title": ""})
        return found

    def label(self, states, groups):
        """Each place is told its word, an empty one where it shows none: what a driver shows
        cannot be read back, so all are told at every call. A group has no label of its own.
        False when the driver failed at one."""
        there = self.listed()
        told = [self.ask("label", at, states.get(at, ""))[0] for at in there or {}]
        return False if there is None or False in told else None

    def close(self, place):
        return bool(self.ask("close", self.at(place))[0])

    def pick(self, place, client=""):
        return bool(self.ask("pick", self.at(place))[0])

    def plan(self, launch, listed=None):
        """Nothing to pick: where a new place goes is the driver's. The reporter: whenever the
        story has none running or being launched."""
        first = bool(launch.reporter) and not running(self, launch.reporter, listed or [])
        return types.SimpleNamespace(reporter="first" if first else "", show=lambda launch: [
            ("driver", self.name),
            ("run", shlex.join([self.program, "open", launch.story, launch.name, launch.cwd, command(launch, launch.args)]))])

    def open(self, launch, plan, say=None, again=None, dialog=None):
        made = [(name, args, self.make(name, args, launch)) for name, args in (
            [(launch.reporter, launch.reporter_args)] if plan.reporter else []) + [(launch.name, launch.args)]]
        if launch.unlock:
            launch.unlock()
        for name, args, place in made:
            try:
                yield self.start(place, name, args, launch, say, again, dialog)
            except Refused as e:  # the reporter's: the session's place is open by then, the launch is its to answer for
                if name == launch.name:
                    raise
                if say:
                    say(f"warning: {e}; the story's next launch starts its reporter")

    def make(self, name, args, launch):
        """A new place with the session's command started in it, this launch's from that moment
        (launched()); Refused when the driver made none."""
        answered, said = self.ask("open", launch.story, name, launch.cwd, command(launch, args), env=cleaned())
        place = said.strip() if answered else ""
        if not place:
            raise Refused("failed", (said if answered is False else "") or f"{self.program} open gave no place")
        launched(self.name, place, launch.story, launch.adhoc, name, launch.workspace, launch.role if name == launch.name else "")
        return place

    def start(self, place, name, args, launch, say, again, dialog):
        """Waits for the session started in a place, up to 15 s, until Claude Code lists a session
        of that name that runs under what the driver started there and, where the driver shows a
        screen, Remote Control has printed its link, 30 s more for the link alone. A place the
        driver no longer lists within the 15 s, from the third second on and with no session of
        the name listed, means claude exited at start-up: a place is opened once more, once
        `again` let it; a second exit is Refused. A place that is still there at 15 s with nothing
        listed is a launch all the same (`up` False: the driver started the command, no line was
        typed that could be taken back) and gets the warning, with the first line of the dialog
        its screen ends on. A dialog is never answered here."""
        def under(pid, top, above):
            for _ in range(ABOVE):
                if pid == top:
                    return True
                pid = above.get(pid)
            return False

        link, tried, up, i, sid = None, 1, False, 0, ""
        while i < STARTING:
            i += 1
            time.sleep(1)
            try:
                listed, above = agents(), parents()
            except (OSError, ValueError, subprocess.SubprocessError):
                listed, above = [], {}
            there = self.listed()
            top = (there or {}).get(place)
            row = next((a for a in listed if isinstance(a, dict) and a.get("name") == name and a.get("pid")
                        and (top is None or under(a["pid"], top, above))), None)
            up, sid = up or bool(row), (row or {}).get("sessionId") or sid
            link = LINK.search(self.shown(place)) if launch.rc else None
            if up and (link or not launch.rc or "screen" in self.silent):
                break
            if up or there is None or place in there or i < 3:
                continue
            if tried == 2:
                raise Refused("exited", f"session '{name}' exited twice at start-up; {self.program} kept no place for it")
            if again:
                again(name)
            if say:
                say(f"warning: session '{name}' exited at start-up in {place}; opened again")
            tried, i = 2, 0
            place = self.make(name, args, launch)
        if up and launch.rc and not link and "screen" not in self.silent:
            for _ in range(LINKING):
                time.sleep(1)
                link = LINK.search(self.shown(place))
                if link:
                    break
        parked = ""
        if not up:
            parked = dialog(self.shown(place)) if dialog else ""
            if say and parked:
                say(f"warning: session '{name}' is parked at a start-up prompt in {place} ({parked}); answer it there")
            elif say:
                say(f"warning: no session '{name}' came up in {place} within 15s; look at it (a folder trust prompt?)")
        return Opened(name=name, place=place, where=f"driver={self.name} id={place}", up=up, created=1, tried=tried,
                      rc=(link.group(0) if link else "pending") if launch.rc else "off", parked=parked, sid=sid)


class Remote(Backend):
    """A session Claude Code's Remote Control bridge runs (`claude remote-control`): a Projects
    thread. Its prompts come from claude.ai and it has no terminal of its own, so no screen, no
    prompt box and nothing to turn to. Its place is its own session id, which keeps it out of
    the place its bridge runs in."""
    name, program = "remote", "claude"

    def locate(self, pid=None, sid=None, name=None):
        """The session's own id as its place, when both signs say it is the bridge's (thread())."""
        return Place(sid, False, None) if pid and sid and thread(pid, processes()) == 2 else None

    def parked(self, place):
        return "no prompt box"

    def type(self, place, text, how=LINE, settled=None):
        return "no prompt box"


TMUX, BACKGROUND, REMOTE = Tmux(), Background(), Remote()
BACKENDS = {TMUX.name: TMUX, BACKGROUND.name: BACKGROUND}  # the ones built in, by the name `driver=` takes in handoff.conf
OUTSIDE = {}  # the outside drivers asked for so far, by their executable


def setting(key):
    """What handoff.conf's last `key=` line says, "" without one; None where the file is there and cannot be read."""
    found = ""
    try:
        for line in CONF.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            m = re.match(rf"\s*{re.escape(key)}\s*=\s*(.*)", line)
            if m:
                found = m.group(1).rstrip()
    except FileNotFoundError:
        pass
    except OSError:
        return None
    return found


def configured():
    """The name on handoff.conf's last `driver=` line, tmux without one."""
    return setting("driver") or "tmux"


def driver(name=None):
    """The backend of that name, the one handoff.conf names when none is given: a built-in one,
    else an outside driver, whose executable `flowkit-driver-<name>` is looked for on the PATH,
    in ~/.local/bin (where flowkit's own copies sit) and beside flowkit's commands. None when
    there is no such executable, and for `remote`, the name a Projects thread registers under."""
    name = name or configured()
    if name in BACKENDS:
        return BACKENDS[name]
    if not NAMED.match(name) or name == REMOTE.name:
        return None
    program = f"flowkit-driver-{name}"
    own = Path(__file__).resolve().parent.parent / "bin"
    path = shutil.which(program, path=os.pathsep.join([os.environ.get("PATH", ""), str(Path.home() / ".local/bin"), str(own)]))
    if not path:
        return None
    return OUTSIDE.setdefault(path, Driver(name, path))


def terminal():
    """The backend of a session that has a terminal of its own (`interactive` in Claude Code's
    list): the outside driver handoff.conf names, tmux with any other line."""
    at = driver()
    return at if isinstance(at, Driver) else TMUX
