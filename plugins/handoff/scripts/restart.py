"""flowkit-session restart: one running session ended once its turn is over and resumed in its own pane, on the model named.
handoff.py runs it (`handoff.py session restart`), and `flowkit-session restart --help` has the command as a caller sees it.

What a restart would cut is said before anything ends (costs(), said()): every command the session runs in the background,
a workflow, a command auto mode refused that waits for the user, a start flag that cannot be given again (kept_flags()) and
a variable that picked its account or provider (ACCOUNT). Those need the user's yes: what was named, and for whom, is in
<config>/flowkit/restarts/<session id>.asked.json, and `--yes` counts for that alone (agreed()). facts() reads all a restart
needs of the session, changes nothing, and raises Refused where it cannot be restarted.

The restart itself is a job, <config>/flowkit/restarts/<session id>.json, one per session and readable by its owner alone: all
of facts(), and how far it is (`phase`): `waiting` for the turn's end, `ending`, `back` (the process has ended, the session is
taken up again), `failed` (it did not come back), `again` (a later call brings it back). A process of its own does it, the
job's `worker` (`handoff.py restart-wait`, work()): it waits (rest()), ends the session (ended()) and brings it back (back()),
and the call that started it only follows it, so that call may be stopped. A `waiting` job whose worker is gone is none; past
that the session has ended, and the job is what brings it back.

A flag's or a variable's value is never printed: a command line can hold a key."""
import contextlib
import fcntl
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


def _beside(name):
    """A module beside this file, as handoff.py loads its own."""
    spec = importlib.util.spec_from_file_location(f"flowkit_{name}", Path(__file__).resolve().parent / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


handoff, capacity = _beside("handoff"), _beside("capacity")
backend = handoff.backend

EFFORTS = (*handoff.PLAIN, "max")
REST = ("idle", "shell")  # Claude Code's own word for a session whose turn is over; `shell`: a command of its own runs on
KEYS = ("session", "name", "status", "model", "effort", "cuts", "rearm", "text")  # the answer's keys, in the order printed
CLOCK = 2  # seconds two readings of one process's start may lie apart: ps gives its age in whole ones
# the variables that pick the account or the provider a session runs on, by Claude Code's own list of them
ACCOUNT = re.compile(r"ANTHROPIC_(?:API_KEY|AUTH_TOKEN|BASE_URL|PROFILE|FEDERATION_RULE_ID|ORGANIZATION_ID|WORKSPACE_ID"
                     r"|(?:AWS|BEDROCK|VERTEX|FOUNDRY|GOOGLE_CLOUD)_\w+)|CLAUDE_CODE_OAUTH_\w*TOKEN\w*"
                     r"|CLAUDE_CODE_USE_(?:BEDROCK|VERTEX|FOUNDRY|MANTLE|ANTHROPIC_\w+)|AWS_BEARER_TOKEN_BEDROCK")
NONE, ONE, MAYBE, MANY = range(4)  # the words a flag takes: none, one, one unless a flag follows, every one up to the next flag
# Claude Code's flags (2.1.358) by the words each takes, the ones its help leaves out too; -p's own, which no terminal's session has, are not all here
TAKES = {flag: takes for takes, flags in (
    (NONE, "--allow-dangerously-skip-permissions --ax-screen-reader --background --bare --bg --brief --chrome --continue "
           "--dangerously-skip-permissions --debug-to-stderr --desktop --disable-slash-commands --enable-auto-mode "
           "--exclude-dynamic-system-prompt-sections --fork-session --ide --init --init-only --maintenance --mcp-debug --no-chrome "
           "--plan-mode-required --print --restricted --safe-mode --strict-mcp-config --tmux --verbose"),
    (ONE, "--advisor --agent --agents --append-system-prompt --append-system-prompt-file --autocompact --debug-file --effort "
          "--environment --fallback-model --max-thinking-tokens --model --name --permission-mode --plugin-dir --plugin-dir-no-mcp "
          "--plugin-url --prefill --prefill-b64 --remote-control-session-name-prefix --session-id --setting-sources --settings "
          "--system-prompt --system-prompt-file --system-prompt-snapshot --teammate-mode --thinking --thinking-display"),
    (MAYBE, "--cloud --debug --from-pr --prompt-suggestions --remote --remote-control --resume --teleport --worktree"),
    (MANY, "--add-dir --allowed-tools --allowedTools --betas --channels --dangerously-load-development-channels --disallowed-tools "
           "--disallowedTools --file --mcp-config --tools"),
) for flag in flags.split()}
SHORT = {"-c": "--continue", "-d": "--debug", "-n": "--name", "-p": "--print", "-r": "--resume", "-w": "--worktree"}
# not given again: what the restart sets anew, and what belongs to a start
ANEW = set("--model --effort --name --remote-control --permission-mode --dangerously-skip-permissions --resume --continue "
           "--session-id --fork-session --from-pr --worktree --tmux --init --init-only --maintenance --prefill --prefill-b64 "
           "--teleport --cloud --remote --environment --bg --background --desktop".split())
FILES = ("--add-dir", "--agents", "--append-system-prompt-file", "--mcp-config", "--plugin-dir", "--plugin-dir-no-mcp", "--settings",
         "--system-prompt-file")  # whose words name files, but for a word that is JSON


LOOK = float(os.environ.get("FLOWKIT_RESTART_LOOK") or 1)  # seconds between two looks; what follows counts looks, so that a computer asleep in between is late for nothing
QUIET = 4  # looks in a row with nothing in the way before the session is ended: 3 seconds
LATE = 90  # looks after which a process that is still ending is said
CLAIM = 60  # looks after which the claim on the pane is made anew (backend.CLAIMED)
LISTED = 60  # looks the session has to run in its pane again
UNRUN = 5  # looks a typed line has to run before it is taken back and typed again
EXITED = 3  # looks of a bare shell behind a line that ran: claude exited at its start
ANSWERED = 120  # looks the session has for its first answer
WAYS = {"dialog": "a dialog was open in its pane", "draft": "a draft stood in its prompt box", "copy mode": "its pane was in copy mode",
        "no prompt box": "its pane showed no prompt box", "busy": "something else held its pane"}  # backend's words, as the end of `after 30 minutes `
SILENT = "tmux or ps did not answer"


class Refused(Exception):
    """A restart that is not done, the session as it was: the line that says why, the exit code, and what is known of it."""

    def __init__(self, text, code=5, seen=None):
        super().__init__(text)
        self.code, self.seen = code, seen


class Over(Refused):
    """A restart that was called off, or whose session ended or became another: there is nobody left to tell."""


def titled(program, argv):
    """Whether a process wrote a title of its own over its command line, whose words are then gone: a single word that names no
    program, or none but empty ones behind the first."""
    return os.path.basename(argv[0]) not in ("claude", os.path.basename(program)) if len(argv) == 1 else not any(argv[1:])


def process(pid):
    """(the program's path, its command line's words, its environment) of a running process, None where they cannot be read or
    are its own no more (titled()). From the kernel: KERN_PROCARGS2 on macOS, which hides the environment of its own programs, /proc elsewhere."""
    try:
        if sys.platform != "darwin":
            home = Path(f"/proc/{pid}")
            program, argv = os.readlink(home / "exe"), (home / "cmdline").read_bytes().split(b"\0")[:-1]
            env = (home / "environ").read_bytes().split(b"\0")
        else:
            import ctypes
            libc, name = ctypes.CDLL(None), (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
            size = ctypes.c_size_t(1 << 20)
            data = ctypes.create_string_buffer(size.value)
            if libc.sysctl(name, 3, data, ctypes.byref(size), None, 0):
                return None
            count = int.from_bytes(data.raw[:4], sys.byteorder)
            path, _, rest = data.raw[4:size.value].partition(b"\0")
            words = rest.lstrip(b"\0").split(b"\0")
            program, argv, env = os.fsdecode(path), words[:count], words[count:]
    except (OSError, ValueError, ImportError, AttributeError):
        return None
    argv = [os.fsdecode(word) for word in argv]
    env = {key: value for key, eq, value in (os.fsdecode(line).partition("=") for line in env) if eq}
    return None if not env or titled(program, argv) else (program, argv, env)


def parsed(words):
    """The flags among the words of Claude Code's command line, its program left out, as its own parser reads them: [(the
    flag's long name, its words as they stand, the values among them, whether it is lost)]. Lost is a flag TAKES does not
    know with a bare word behind it, which may be its value or the prompt. The prompt, and all behind `--`, is in none."""
    found, left = [], list(words)
    flag = lambda: bool(left) and len(left[0]) > 1 and left[0].startswith("-")
    while left:
        word = left.pop(0)
        if word == "--":
            break
        if len(word) < 2 or not word.startswith("-"):
            continue  # the prompt
        name, joined, value = word.partition("=")
        if not word.startswith("--") and word[:2] in SHORT:  # -nname is -n name, -cr is -c -r
            name, joined, value = SHORT[word[:2]], word[2:], word[2:]
            if joined and TAKES[name] == NONE:
                left.insert(0, f"-{value}")
                word, joined = word[:2], ""
        takes, own = TAKES.get(name), [word]
        lost = takes is None and not joined and bool(left) and not flag()
        if lost or not joined and left and (takes in (ONE, MANY) or takes == MAYBE and not flag()):
            own.append(left.pop(0))
        while not joined and takes == MANY and left and not flag():
            own.append(left.pop(0))
        found.append((name, own, [value] if joined else own[1:], lost))
    return found


def kept_flags(words, mode):
    """(the words a resume gives Claude Code again, the names of the flags that cannot be kept) of a session's command line.
    `mode` is the permission mode it is in now: Claude Code restores that one by itself, but for bypassPermissions, which
    needs its flag at every start."""
    kept, lost = [], []
    for name, own, values, gone in parsed(words):
        bypass = name == "--dangerously-skip-permissions" or name == "--permission-mode" and values == ["bypassPermissions"]
        if gone:
            lost += [name] if name not in lost else []
        elif name not in ANEW or bypass and mode == "bypassPermissions":
            kept += own
    return kept, lost


def files_gone(words, folder):
    """The first file or folder that the kept words of a command line name and that is there no more, "" for none."""
    for name, _, values, _ in parsed(words):
        for value in values if name in FILES else ():
            if not value.lstrip().startswith("{") and not os.path.exists(os.path.join(folder, os.path.expanduser(value))):
                return value
    return ""


def own_shell(line):
    """Whether a command line is a shell at its prompt, which stays when what was started in it ends: no script and no `-c`."""
    words = line.split()
    return bool(words) and os.path.basename(words[0]) in backend.SHELLS and \
        all(word.startswith("-") and not re.match(r"-[a-z]*c", word) for word in words[1:])


def in_front(pid, shell, table):
    """Why the shell a pane started (`shell`, its pid) would not be left alone with the pane once the session's process ends, ""
    where it is. `table` is backend.processes()."""
    above, at = [], pid
    while at != shell and at in table and len(above) < backend.ABOVE:
        at = table[at][0]
        above.append(at)
    if not above or at != shell or not own_shell(table.get(shell, (None, ""))[1]):
        return "its pane has no shell of its own above it: it would close with the session"
    for each in above[:-1]:
        words = table[each][1].split() or ["?"]
        if "claude" not in map(os.path.basename, words[:2]):  # the user's own `claude`, a script maybe, ends with it
            return f"{os.path.basename(words[0])} stands between it and its pane's shell, and may start it again or go on without it"
    return ""


def recorded(row):
    """What the status line recorded last of the session, {} where that is from before its process began: a resume may have
    named another model since (the board's modelOf)."""
    try:
        stats = json.loads((handoff.STATS / f"{row['sessionId']}.json").read_text())
        at = datetime.fromisoformat(stats["updated"].replace("Z", "+00:00")).timestamp()
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}
    return stats if at >= (row.get("startedAt") or 0) // 1000 else {}


def home_of(row, path, tail):
    """The folder a session is resumed in: the one its transcript is filed under, by Claude Code's own spelling of a path, ""
    where none it worked in is that one. `tail` is the transcript's end."""
    for folder in dict.fromkeys(each["cwd"] for each in [row, *tail] if isinstance(each.get("cwd"), str)):
        name = re.sub(r"[^A-Za-z0-9]", "-", folder)
        if path.parent.name == name or len(name) > 200 and path.parent.name.startswith(name[:200]):
            return folder
    return ""


def own_words(argv):
    """The words behind Claude Code's program on a command line."""
    words = argv[1:]
    if os.path.basename(argv[0]) in ("node", "bun"):  # an npm install: the script stands before the flags
        words = words[next((n for n, word in enumerate(words) if not word.startswith("-")), len(words)) + 1:]
    return words


def taken_up(row, words, hand=False):
    """(its transcript, its folder, the flags, the names of the lost ones) that the session `row`, started with `words`, is resumed
    with; `hand`: somebody started it by hand, and handoff.conf takes nothing from it. Raises Refused with the first thing in the way."""
    path = capacity.transcript_path(row["sessionId"])
    if path is None:
        raise Refused("it has no transcript yet: there is nothing to resume")
    tail = handoff.transcript_tail(path)
    folder = home_of(row, path, tail)
    if not folder:
        raise Refused("the folder its transcript is filed under is not known: a resume would not find it")
    if not os.path.isdir(folder):
        raise Refused(f"its folder is gone: {folder}")
    mode = next((r["permissionMode"] for r in reversed(tail) if isinstance(r.get("permissionMode"), str)), "")
    flags, lost = kept_flags(words, mode)
    gone = files_gone(flags, folder)
    if gone:
        raise Refused(f"a file its command line names is gone: {gone}")
    try:
        hand or backend.settled(flags, {})  # what handoff.conf takes from it is put in when it starts again: said now where it cannot be
    except ValueError as e:
        raise Refused(str(e))
    return path, folder, flags, lost


def facts(row, opts, by, t=None):
    """All a restart needs of the running session `row`, read and nothing changed, as its job keeps it (docs/extending.md has
    what is public of it). `opts` is the call's --model and --effort, `by` who calls (asker()). Raises Refused with the first thing in the way."""
    sid, pid, t = row["sessionId"], row.get("pid"), time.time() if t is None else t
    at, found = handoff.session_place(row)
    name = row.get("name") or sid
    if found is None or not isinstance(at, backend.Tmux):
        raise Refused(f"{name} runs in no tmux pane (a {'terminal outside tmux' if found is None else at.name + ' session'}): "
                      "it is restarted where it was started", 4)
    if capacity.restart_hold():
        raise Refused("this computer is getting ready for a restart, which ends every session: nothing was done")
    story = at.story(found) or ""
    if handoff.closed_at(row, story):
        raise Refused("its close is recorded, it ends by itself")
    table, ran, shell = backend.processes(), process(pid), at.shell(found)
    started = {each: {"pid": each, "born": capacity.born(each)} for each in (pid, shell)}
    why = in_front(pid, shell, table)
    if why:
        raise Refused(why)
    if not (started[pid]["born"] and started[shell]["born"]):
        raise OSError("ps did not answer")
    if ran is None:
        raise Refused("its command line or its environment cannot be read, so what it was started with would be lost")
    _, argv, env = ran
    words = own_words(argv)
    path, folder, flags, lost = taken_up(row, words)
    given = parsed(words)
    if any(name == "--print" for name, *_ in given):
        raise Refused("it was started with --print: it has no prompt of its own")
    program = shutil.which("claude", path=env.get("PATH", ""))
    if not program:
        raise Refused("there is no `claude` on its own PATH")
    stats, efforts = recorded(row), [values[0] for name, _, values, _ in given if name == "--effort" and values]
    model = opts.get("--model") or stats.get("model_id")
    if not model:
        raise Refused("its model is not recorded: name one with --model")
    effort = opts.get("--effort") or next((e for e in (stats.get("effort"), *efforts[-1:]) if e in EFFORTS), None)
    if effort == "max" and "--effort" not in opts and by["id"] != "":
        raise Refused("it runs at effort max, which a session names on the line: --effort max, or another")
    entry = backend.kept()["sessions"].get(sid) or {}
    login = env.get("CLAUDE_CONFIG_DIR") or None
    account = handoff.identity(login)
    login = login_again(login)
    seen = {"session": sid, "name": row.get("name") or None, "status": row.get("status"), "model": model, "effort": effort,
            "pane": found.id, "pid": pid, "process": started[pid], "shell": started[shell],
            "tmux": at.home(found), "folder": folder, "program": program, "flags": flags, "login": login, "account": account,
            "variables": sorted(name for name, value in env.items() if value and ACCOUNT.fullmatch(name)),
            "claim": {"story": story, "adhoc": bool(entry.get("adhoc")), "workspace": entry.get("workspace") or "", "role": entry.get("role") or ""},
            "was": stats.get("model_id"), "path": str(path),
            "named": row.get("nameSource") == "user" or any(name == "--name" for name, *_ in given),
            "remote": bool(row.get("bridgeSessionId")) or any(name == "--remote-control" for name, *_ in given)}
    return {**seen, **costs(row, seen, lost, t)}


def login_again(login):
    """The CLAUDE_CONFIG_DIR a session that ran on `login` is taken up again on: the same, but none for ~/.claude under
    `restart_login=folder`."""
    folder = login and handoff.setting("restart_login", "session") == "folder" and \
        os.path.realpath(os.path.expanduser(login)) == os.path.realpath(handoff.HOME / ".claude")
    return None if folder else login


def costs(row, seen, lost, t):
    """What a restart of the session cuts, {"cuts", "rearm"}: `cuts`, [{"id", "what", "title", "since"}] with the longest first,
    is lost for good and needs the user's yes; `rearm`, [{"what", "title"}], its Monitors and wakeups, stops and is armed
    again by the session. A turn, a question and an agent are waited for and stand in neither, nor does a command of theirs in
    the foreground; a cron comes back by itself."""
    table = capacity.processes()
    if table is None:
        raise OSError("ps did not answer")
    tx, sid, pid = capacity.transcript_reader(), row["sessionId"], row["pid"]
    lines = tx.since(seen["path"], (row.get("startedAt") or 0) / 1000)
    calls, work = tx.calls(lines), tx.open_work(tx.background(lines), t)
    title = lambda task, none: capacity.one_line((calls[0].get(task) or {}).get("title")) or none
    live = [{"name": seen["name"] or sid, "sessionId": sid, "pid": pid, "path": Path(seen["path"]), "calls": calls}]
    cuts = [{"id": id, "what": "command", "title": named, "since": round(since)}
            for _, named, since, _, id, front in capacity.commands(live, table, t) if not front or row.get("status") in REST]
    cuts += [{"id": task, "what": "workflow", "title": title(task, "a workflow"), "since": round(since or t)}
             for kind, task, since, _ in work if kind == "workflow"]
    waits = handoff.refused_read(handoff.refused_paths(sid)[0]) or {}
    if waits.get("pid") == pid:  # never its text: a refused command can carry anything
        cuts.append({"id": waits.get("call") or "refused", "what": "refused", "title": capacity.one_line(waits.get("purpose")) or "a command",
                     "since": round(waits.get("since") or waits.get("at") or t)})
    cuts.sort(key=lambda x: x["since"])
    cuts += [{"id": name, "what": "flag", "title": name, "since": None} for name in lost]
    cuts += [{"id": name, "what": "variable", "title": name, "since": None} for name in seen["variables"]]
    rearm = [{"what": kind, "title": title(task, "a Monitor") if kind == "monitor" else f"at {capacity.clock(until)}"}
             for kind, task, _, until in work if kind in ("monitor", "wakeup")]
    return {"cuts": cuts, "rearm": rearm}


def words_of(x, t):
    """One of the cuts, as the sentence names it."""
    if x["what"] == "flag":
        return f"the flag {x['title']} it was started with, which flowkit does not know"
    if x["what"] == "variable":
        return f"the variable {x['title']} it was started with"
    if x["what"] == "refused":
        return f"{capacity.quoted(x['title'])}, refused by auto mode, which waits for the user's yes"
    kind = "the workflow " if x["what"] == "workflow" and x["title"] != "a workflow" else ""
    return f"{kind}{capacity.quoted(x['title'])}, {capacity.lasted(t - x['since'])} in"


def said(cuts, rearm, t):
    """What a restart cuts, in the one sentence a coordinator relays as it stands."""
    each = [words_of(x, t) for x in cuts]
    parts = ["cuts " + (", ".join(each[:-1]) + ", and " + each[-1] if each[1:] else each[0]) if each else "nothing is cut"]
    for what, one, more in (("monitor", "Monitor stops and is armed again", "Monitors stop and are armed again"),
                            ("wakeup", "wakeup stops and is set again", "wakeups stop and are set again")):
        titles = [x["title"] if x["title"] == "a Monitor" or what == "wakeup" else capacity.quoted(x["title"]) for x in rearm if x["what"] == what]
        if titles:
            parts.append(f"{len(titles)} {more if titles[1:] else one} ({', '.join(titles)})")
    return "; ".join(parts + (["once the user says yes: the same command with --yes"] if cuts else []))


def asker():
    """Who calls: {"id", "name"}: the nearest session above this process, "" and "" for the user's own tools, None for a session
    that cannot be told which."""
    row = handoff.caller()
    if row:
        return {"id": row["sessionId"], "name": row.get("name") or row["sessionId"]}
    return {"id": None, "name": "a session"} if handoff.in_session() else {"id": "", "name": ""}


def asked_file(sid):
    return handoff.RESTARTS / f"{sid}.asked.json"


def ask(sid, by, cuts, t):
    """Notes what was named and for whom, for the yes that may follow."""
    handoff.RESTARTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    handoff.refused_put(asked_file(sid), {"at": t, "by": by["id"], "cuts": cuts})


def same(a, b):
    """Whether two cuts are one: by id, and for a command known by its process alone by that process's start, read twice."""
    pids = [re.fullmatch(r"(\d+)@(\d+)", str(x["id"])) for x in (a, b)]
    if all(pids):
        return pids[0][1] == pids[1][1] and abs(int(pids[0][2]) - int(pids[1][2])) <= CLOCK
    return (a["what"], a["id"]) == (b["what"], b["id"])


def agreed(sid, by, cuts):
    """Whether the user's yes stands for these cuts: None where the last note names them not all or named them for another
    caller, who is told anew; False where a session calls and the user has written it nothing since, and answered no
    question of its own (the `own` mark, which no line another session typed sets, and wrote())."""
    note = handoff.refused_read(asked_file(sid)) or {}
    named = note.get("cuts") if isinstance(note.get("cuts"), list) else []
    if not note or note.get("by") != by["id"] or not all(any(same(x, y) for y in named) for x in cuts):
        return None
    own = handoff.mark_read(by["id"]).get("own") if by["id"] else None
    return by["id"] == "" or isinstance(own, (int, float)) and own > note["at"] and wrote(by["id"], note["at"])


def wrote(sid, since):
    """Whether a session's transcript holds, from after `since`, a prompt the user typed or sent, or their answer to a question
    of its own. A scheduled prompt sets the `own` mark too, and is nobody's word."""
    path = capacity.transcript_path(sid)
    said = [each for row in (capacity.transcript_reader().since(path, since) if path else ()) for each in handoff.turn_said(row)]
    asked = {each[2] for each in said if each[0] == "step" and each[3].startswith("AskUserQuestion")}
    return any(each[0] in ("prompt", "queued") and each[3] == "you" or each[0] == "result" and each[2] in asked and not each[3] for each in said)


def answer(opts, code, text, seen=None):
    """The answer printed, as one object with --json, and its exit code."""
    known = {**dict.fromkeys(KEYS), "cuts": [], "rearm": [], **{key: seen[key] for key in KEYS if key in (seen or {})}, "text": text}
    print(json.dumps(known) if "--json" in opts else text)
    return code


def job_file(sid):
    return handoff.RESTARTS / f"{sid}.json"


def job_of(sid):
    """The job of a session's restart, None for none."""
    return handoff.refused_read(job_file(sid))


@contextlib.contextmanager
def job_lock():
    """One process at a time looks at a job and changes it by what it found."""
    handoff.RESTARTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(handoff.RESTARTS / ".lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield


def mine(job):
    """Whether a job still stands in its file: --off takes one that waits away, and a later call puts its own there."""
    return (job_of(job["session"]) or {}).get("id") == job["id"]


def put(job, **fields):
    """The job with these fields, in its file too."""
    job.update(fields)
    handoff.refused_put(job_file(job["session"]), job)


def keep(job, **fields):
    """put() for a job that may have been called off meanwhile: Over then."""
    with job_lock():
        if not mine(job):
            raise Over("not restarted: it was called off")
        put(job, **fields)


def drop(job):
    with job_lock():
        if mine(job):
            job_file(job["session"]).unlink(missing_ok=True)


def under_way(job):
    """What a process is doing for a session's restart now, as the line that refuses another, "" for nothing."""
    if not job or job.get("phase") == "failed" or not capacity.runs(job.get("worker")):
        return ""  # a worker that has given up still runs for a moment
    return "a restart of it waits already: --off calls it off" if job.get("phase") == "waiting" else "it is being restarted"


def call_off(sid):
    """`--off`: (exit code, the line). The worker of a restart that waits looks for its job, and ends without it."""
    with job_lock():
        job = job_of(sid)
        doing = under_way(job)
        if job and job.get("phase") == "waiting":
            job_file(sid).unlink(missing_ok=True)
            return (0, "called off") if doing else (5, "no restart of it waits")
        return 5, doing or "no restart of it waits"


def called(job):
    return job.get("name") or job["session"]


def bring_back(job, then="tries again"):
    """The words that say how a session that did not come back is brought back: by a restore's own command where it was one's."""
    return f"`{job.get('boot') or 'flowkit-session restart ' + job['session']}` {then}"


def command(row, opts):
    """`flowkit-session restart` of the running session `row`: the exit code, its answer printed."""
    t, sid = time.time(), row["sessionId"]
    known = {"session": sid, "name": row.get("name") or None, "status": row.get("status")}
    if "--off" in opts:
        return answer(opts, *call_off(sid), known)
    by, doing = asker(), under_way(job_of(sid))
    if doing:
        return answer(opts, 5, doing, known)
    try:
        seen = facts(row, opts, by, t)
    except Refused as e:
        if e.code == 4:
            print(f"flowkit-session: {e}", file=sys.stderr)
            return 4
        return answer(opts, e.code, str(e), known)
    cuts, text = seen["cuts"], said(seen["cuts"], seen["rearm"], t)
    yes = agreed(sid, by, cuts) if "--yes" in opts and "--dry-run" not in opts else None
    if "--dry-run" in opts or cuts and yes is None:
        ask(sid, by, cuts, t)
        return answer(opts, 8 if cuts else 0, text, seen)
    if cuts and not yes:
        return answer(opts, 5, "nobody said yes yet", seen)
    minutes = float(opts.get("--within", handoff.WITHIN))
    return follow({**seen, "phase": "waiting", "at": t, "within": minutes, "until": t + minutes * 60, "by": by["id"], "who": by["name"],
                   "own": by["id"] == sid, "opts": {key: opts[key] for key in ("--model", "--effort") if key in opts},
                   "allowed": (handoff.refused_read(asked_file(sid)) or {}).get("cuts") or [] if yes else []}, opts)


def again(word, opts):
    """`flowkit-session restart` of a session that runs no more, by its id or its name: the exit code where a restart ended it
    and did not bring it back, which this does. None for any other."""
    jobs = [job for path in handoff.RESTARTS.glob("*.json") if not path.name.endswith(".asked.json")
            for job in [handoff.refused_read(path) or {}] if word in (job.get("session"), job.get("name")) and job.get("phase")]
    job = max(jobs, key=lambda job: job.get("at") or 0, default=None)
    if job is None:
        return None
    known, doing = {**job, "status": None, "cuts": [], "rearm": []}, under_way(job)
    if "--off" in opts:
        return answer(opts, *call_off(job["session"]), known)
    if doing:
        return answer(opts, 5, doing, known)
    if job["phase"] == "waiting" or any(first_answer(job)):  # it ended by itself, or came back since and ended later
        drop(job)
        return None
    if "--dry-run" in opts:
        return answer(opts, 0, "it has ended, so nothing is cut: the same command without --dry-run brings it back", known)
    if capacity.restart_hold():
        return answer(opts, 5, "this computer is getting ready for a restart, which ends every session: nothing was done", known)
    if any(job["session"] in line.split() for _, line in backend.processes().values() if "--resume" in line):
        return answer(opts, 5, "a claude that takes it up again runs already: answer what it asks in its pane", known)
    gone = next((path for path in (job["folder"], job["path"], job["program"]) if not os.path.exists(path)), "") or files_gone(job["flags"], job["folder"])
    if gone:
        return answer(opts, 5, f"it cannot be brought back, this is gone: {gone}", known)
    by = asker()
    if job["effort"] == "max" and "--effort" not in opts and by["id"] != "":
        return answer(opts, 5, "it ran at effort max, which a session names on the line: --effort max, or another", known)
    return follow({**job, "phase": "again", "at": time.time(), "by": by["id"], "who": by["name"], "own": False,
                   "model": opts.get("--model", job["model"]), "effort": opts.get("--effort", job["effort"])}, opts)


def follow(job, opts):
    """Hands a job to a worker of its own and prints what comes of it, what it says meanwhile on stderr. A session that restarts
    itself is told to end its turn: a call that waited would keep that turn going."""
    me = {"pid": os.getpid(), "born": capacity.born(os.getpid())}
    job.update(id=os.urandom(4).hex(), worker=me)  # this process is the worker until the other one is
    with job_lock():
        doing = under_way(job_of(job["session"]))
        if not doing:
            put(job)
    if doing:
        return answer(opts, 5, doing, job)
    worker = subprocess.Popen([sys.executable, str(Path(handoff.__file__).resolve()), "restart-wait", job["session"], job["id"]],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL if job["own"] else subprocess.PIPE, stderr=subprocess.DEVNULL,
                              start_new_session=True, text=True)
    told = {}
    try:
        for line in () if job["own"] else worker.stdout:
            told = json.loads(line)
            if "said" in told:
                print(told["said"], file=sys.stderr, flush=True)
        worker.wait()
    except KeyboardInterrupt:
        print("the restart goes on without this call: --off calls it off while it waits", file=sys.stderr)
        return 130
    if "exit" in told:
        return answer(opts, told["exit"], told["text"], told["seen"])
    for _ in range(100 if job["own"] else 0):
        if (job_of(job["session"]) or {}).get("worker") != me:
            return answer(opts, 0, "restarts once this turn is over: end your turn", job)
        time.sleep(0.05)
    now = job_of(job["session"]) or {}
    if now.get("id") == job["id"] and now["phase"] != "waiting" and not (now["phase"] == "ending" and capacity.runs(job["process"])):
        return answer(opts, 9, f"{called(job)} ended and is not back, what restarted it is gone: {bring_back(job)}", job)
    drop(job)
    return answer(opts, 1, "not restarted: the process that does it ended without a word", job)


def worker(sid, ident):
    """`handoff.py restart-wait <session id> <job>`: the job's worker. It goes on when the call that started it is stopped with
    all it started: its parent is gone before it begins."""
    if os.fork():
        os._exit(0)
    serve(sid, ident)


def serve(sid, ident):
    """Does a job in this process and says how it goes as JSON lines: {"said"}, then {"exit", "text", "seen"}."""
    def tell(**what):
        with contextlib.suppress(OSError):  # nobody follows any more
            print(json.dumps(what), flush=True)

    with job_lock():
        job = job_of(sid)
        if not job or job.get("id") != ident:
            return tell(exit=5, text="not restarted: it was called off", seen={"session": sid})
        put(job, worker={"pid": os.getpid(), "born": capacity.born(os.getpid())})
    code, text = work(job, lambda line: tell(said=line))
    tell(exit=code, text=text, seen={key: job.get(key) for key in KEYS[:-1]})


def work(job, say):
    """A job from where it stands to its outcome: (exit code, the line). `say` takes a line for the call that follows it. The
    session's reach lock is held from its end to the outcome: no `stop` and no `tell` in between."""
    sid = job["session"]
    lock = handoff.CLAUDE / "flowkit" / "reach" / f"{sid}.lock"
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a") as held:
            if job["phase"] == "waiting":
                while True:
                    rest(job, held, say)
                    why = end(job, say)
                    if not why:
                        break
                    backend.released(backend.TMUX.name, job["pane"])
                    keep(job, phase="waiting", ended=None)
                    fcntl.flock(held, fcntl.LOCK_UN)
                    late(job, why)
                    time.sleep(LOOK)
            return back(job)
    except Refused as e:
        drop(job)
        job.update(e.seen or {})
        backend.released(backend.TMUX.name, job["pane"])
        if job["own"] and not isinstance(e, Over):
            unrestarted(job, f"not restarted: it {e}" if e.code == 8 else str(e))
        return e.code, str(e)
    except Exception as e:  # flowkit's own fault, or a full disk: a session that has ended is not left without a word
        if job["phase"] in ("waiting", "ending"):
            drop(job)
            text = f"not restarted: {type(e).__name__}: {e}"
            if job["own"]:
                with contextlib.suppress(Exception):
                    unrestarted(job, text)
            return 1, text
        return failed(job, f"{called(job)} ended and is not back ({type(e).__name__}: {e}): {bring_back(job)}")
    finally:
        backend.released(backend.TMUX.name, job["pane"])


def unrestarted(job, why):
    """The session that asked for its own restart is told that there is none, but for one whose close is recorded: a line would
    start it again. The user, where the line cannot be typed."""
    row = handoff.session_file(job["pid"], job["session"])
    if not row or handoff.closed_at(row, job["claim"]["story"]):
        return
    if handoff.type_noted({**row, "pid": job["pid"]}, f"flowkit: this session was {why}")[1]:
        capacity.notice(f"{called(job)} was {why}")


def way(job):
    """What is in the way of ending the session now, as the end of `after 30 minutes `, "" for nothing. Its status is read last.
    Raises Over where there is nothing to end any more."""
    sid, pid = job["session"], job["pid"]
    typing = (handoff.retry_record(sid) or {}).get("typing") or 0
    try:
        place = backend.TMUX.place(job["pane"])
        box = "copy mode" if place.copy else backend.TMUX.parked(place)
    except (OSError, subprocess.SubprocessError):
        return SILENT
    left = handoff.session_left(pid, sid)
    if left is None:
        return "its record could not be read"  # Claude Code writes it in place: met half-written
    if left or not capacity.pid_alive(pid):
        other = capacity.pid_alive(pid) and handoff.session_file(pid)
        raise Over("not restarted: " + ("it is another conversation now" if other else "it ended by itself"))
    status = handoff.session_file(pid, sid).get("status")
    if status not in REST:
        return "it still waited on a question or a permission" if status == "waiting" else "its turn still ran"
    return "flowkit was typing into it" if time.time() - typing < handoff.TYPING else WAYS.get(box, box)


def late(job, why):
    """Raises Refused with what is in the way once the time the restart waits is over."""
    if time.time() >= job["until"]:
        raise Refused(f"not restarted: after {job['within']:g} minute{'' if job['within'] == 1 else 's'} {why}", 1 if why == SILENT else 5)


def rest(job, held, say):
    """Waits until QUIET looks in a row found nothing in the way, and takes the session's reach lock with the last of them."""
    quiet = 0
    while True:
        if not mine(job):
            raise Over("not restarted: it was called off")
        why = way(job)
        if not why and quiet == QUIET - 1:
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                why = "a line or a stop of another's was under way"
        if why:
            late(job, why)
            if not job.get("told"):
                job["told"] = True
                say(f"waits until it sits at its prompt with nothing in the way, {job['within']:g} minutes at most")
        quiet = 0 if why else quiet + 1
        time.sleep(LOOK)


def claim(job):
    """The session's pane is this process's until the session registers there again (backend.launched): with its story, its
    workspace and its role, which the session takes over then."""
    own = job["claim"]
    return backend.launched(backend.TMUX.name, job["pane"], own["story"], own["adhoc"], job["name"] or job["session"][:8], own["workspace"],
                            own["role"], job["session"])


def end(job, say):
    """Ends the session's process, its reach lock held, and waits until it is gone: "" then, else what came in the way, with
    nothing ended. All a restart needs is read once more first. Raises Refused where it is not to be ended any more: 8 for a
    cut nobody was asked about."""
    sid, pid = job["session"], job["pid"]
    row = handoff.session_file(pid, sid)
    if not capacity.runs(job["process"]):
        raise Over("not restarted: it ended by itself")
    if not row:
        return way(job) or "its record could not be read"
    try:
        seen = facts({**row, "pid": pid}, job["opts"], {"id": job["by"], "name": job["who"]})
    except Refused as e:
        raise Refused(f"not restarted: {e}") from None
    except (OSError, subprocess.SubprocessError):
        return SILENT
    if not all(any(same(cut, each) for each in job["allowed"]) for cut in seen["cuts"]):
        t = time.time()
        ask(sid, {"id": job["by"]}, seen["cuts"], t)
        raise Refused(said(seen["cuts"], seen["rearm"], t), 8, seen)
    keep(job, **seen, phase="ending", ended=time.time())
    if not claim(job):
        return WAYS["busy"]
    if sid in backend.kept()["sessions"]:
        backend.note(sid)  # an entry is kept a day from its last write
    why = way(job)
    if why:
        return why
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        raise Over("not restarted: it ended by itself") from None
    put(job, phase="back")
    looks = 0
    while capacity.runs(job["process"]):
        time.sleep(LOOK)
        looks += 1
        if looks == LATE:
            say(f"{called(job)} is still ending after {LATE} seconds: it is waited for, and brought back once it is gone")
        if looks % CLAIM == 0:
            claim(job)
    return ""


def back(job):
    """Takes the ended session up again and waits for its first answer: (exit code, the line)."""
    if job["phase"] == "again":
        placed(job)
    text = first_message(job, unanswered(job))
    put(job, phase="back", message=text)
    note = handoff.told_note({"sessionId": job["session"], "name": job["name"]}, text)
    row, why = listed(job)
    if row is None:
        if not job.get("ran"):
            handoff.told_drop(note)
        return failed(job, f"{called(job)} ended and is not back: {why}")
    return answered(job, row)


def failed(job, text, back=False):
    """A session that did not come back, or not to work: 9, and the user is told wherever they are. The job stays for one that is
    not back."""
    if back:
        drop(job)
    else:
        put(job, phase="failed", why=text)
        own = job["claim"]  # no claim any more, and still whose pane it is: an answer to a start-up dialog brings it back later
        backend.launched(backend.TMUX.name, job["pane"], own["story"], own["adhoc"], workspace=own["workspace"], role=own["role"],
                         restart=job["session"])
    capacity.notice(text)
    return 9, text


def placed(job):
    """Where an ended session is taken up again: its own pane while the shell it was started from is there and in front, else a
    new tab."""
    tmux = backend.TMUX
    if capacity.runs(job["shell"]) and tmux.shell(job["pane"]) == job["shell"]["pid"] and tmux.front(job["pane"]):
        return
    pane = tmux.tab(job["tmux"], job["name"] or job["session"][:8], job["folder"])
    shell = tmux.shell(pane)
    put(job, pane=pane, shell={"pid": shell, "born": capacity.born(shell)})


def unanswered(job):
    """The start of a prompt that came in as the session ended and that nothing answers, "" for none: its status was read before."""
    said = [each for row in capacity.transcript_reader().since(job["path"], job["ended"] - CLOCK) for each in handoff.turn_said(row)]
    last = max((n for n, each in enumerate(said) if each[0] in ("prompt", "queued") and each[3] not in ("task", "schedule")), default=None)
    if last is None or any(each[0] in ("text", "step", "error") for each in said[last:]):
        return ""
    return capacity.one_line(said[last][4])


def first_message(job, missed=""):
    """What the session reads first: that it was restarted, by whom, and what of its own stopped. `flowkit: ` says that nobody
    typed it."""
    words = {"monitor": "a Monitor", "wakeup": "a wakeup "}
    stopped = [words["wakeup"] + x["title"] if x["what"] == "wakeup" else x["title"] if x["title"] == words["monitor"] else capacity.quoted(x["title"])
               for x in (*job["rearm"], *job["cuts"]) if x["what"] in ("monitor", "wakeup", "command", "workflow")]
    refused = [capacity.quoted(x["title"]) for x in job["cuts"] if x["what"] == "refused"]
    return " ".join([
        f"flowkit: this session was restarted at {capacity.clock(time.time())} on {job['model']}, asked for by "
        f"{'the session itself' if job['own'] else job['who'] or 'the user'}.",
        *([f"Its Monitors, wakeups and background commands stopped ({', '.join(stopped)}): look at how things stand first, since events "
           "meanwhile were missed, then start again what is still needed and carry on from where you were."] if stopped else
          ["Nothing of it ran in the background: carry on from where you were."]),
        *([f"What auto mode refused ({', '.join(refused)}) waits for the user no more: ask for it again where it is still needed."] if refused else []),
        *([f'A prompt came in as it ended and has no answer yet, so answer it first: "{missed}"'] if missed else []),
        "With nothing under way, say so in one line and end your turn."])


def listed(job, looks=LISTED):
    """Types the line that takes the session up again into its pane, once the pane's own shell is in front, and waits `looks` for the
    session: (its row, "") once it runs there, else (None, why not and what brings it back). `ran` in the job says that the line ran."""
    tmux, pane, sid, own = backend.TMUX, job["pane"], job["session"], job["claim"]
    launch = backend.Launch(story=own["story"], adhoc=own["adhoc"], name=job["name"] or sid[:8], workspace=own["workspace"], role=own["role"],
                            restart=sid, ours=bool(own.get("launched")), cwd=job["folder"].replace("'", "'\\''"),
                            program=f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(handoff.__file__).resolve()))}")
    token, at, bare, why = None, 0, 0, SILENT
    for look in range(looks):
        if look:
            time.sleep(LOOK)
        try:
            rows = {getattr(tmux.locate(pid=row["pid"]), "id", None): row for row in handoff.sessions()
                    if row["sessionId"] == sid and row["pid"] != job["pid"]}
            if rows:
                job["ran"] = token is not None and not untyped(token)
                return (rows[pane], "") if pane in rows else (None, "it was taken up again in another place meanwhile")
            front = tmux.front(pane)
            if front is None:
                return None, f"its pane is gone: {bring_back(job, 'brings it back in a new tab')}"
            why = "something else runs in its pane"
            if front and (token is None or look - at >= UNRUN and untyped(token)):
                token = None
                tmux.plain(pane)
                job["typed"] = time.time()
                token, at = tmux.typed(pane, launch.name, f"resumed {shlex.quote(str(job_file(sid)))}", launch), look
                put(job)
            elif front and not token.exists():
                bare += 1
                if bare >= EXITED:
                    job["ran"] = True
                    return None, f"claude exited at its start, and its pane says why: {bring_back(job)}"
            else:
                bare = 0
        except (OSError, subprocess.SubprocessError, backend.Refused):
            continue
    if token is None or untyped(token):
        return None, f"{why if token is None else 'the line typed into its pane never ran'}: {bring_back(job)}"
    job["ran"] = True
    asks = dialog(pane)
    return None, f'it waits at a start-up dialog in its pane, "{asks}": answer it there, and it goes on by itself' if asks else \
        f"its claude runs and is not listed after {looks} seconds: look at its pane"


def runs_again(job):
    """Whether a process has a job's conversation already: one that Claude Code files under it, but for the file its old process
    left behind, or a `claude` that starts with its id."""
    sid = job["session"]
    return any(row["sessionId"] == sid and row["pid"] != job["pid"] for row in handoff.sessions()) or \
        any(sid in words.split() and "claude" in map(os.path.basename, words.split()[:2]) for _, words in backend.processes().values())


def resumed(path):
    """`handoff.py resumed <job>`, the line listed() types: this process, started by the pane's own shell, becomes the session's
    `claude`, on the login of the job and with no account or provider that the session's process did not have. Returns 1, the
    reason said in the pane, where nothing could be started. A restore's job (`boot`, restore.py) is of a session nobody was asked
    about: it goes on with no other account than it had, and one started by hand (`hand`) as it was started."""
    job = handoff.refused_read(Path(path))
    if not job:
        print(f"flowkit: nothing was started, the restart's job is gone: {path}", file=sys.stderr)
        return 1
    for name in [name for name in os.environ if ACCOUNT.fullmatch(name) and name not in job["variables"]]:
        del os.environ[name]
    lacks = [name for name in job["variables"] if job.get("boot") and not os.environ.get(name)]
    if lacks:
        print(f"flowkit: nothing was started: the session ran with {', '.join(lacks)}, which this shell does not have. With it set, "
              f"`claude --resume {job['session']}` takes the session up again", file=sys.stderr)
        return 1
    os.environ.pop("CLAUDE_CODE_EFFORT_LEVEL", None)  # it would win over --effort
    os.environ.pop("CLAUDE_CONFIG_DIR", None)
    if job["login"]:
        os.environ["CLAUDE_CONFIG_DIR"] = job["login"]
    try:
        own, flags = ({}, job["flags"]) if job.get("hand") else backend.settled(job["flags"], {})
    except ValueError as e:
        print(f"flowkit: nothing was started: {e}", file=sys.stderr)
        return 1
    line = [job["program"], "--resume", job["session"], *([job["message"]] if job["message"] else []), *flags,
            *(["--settings", backend.compactly(own)] if own else [])]
    line += ["--model", job["model"]] if job["model"] else []
    line += ["--effort", job["effort"]] if job["effort"] else []
    line += ["--name", job["name"]] if job["name"] and job["named"] else []
    # last: a word behind it would be its name; one started by hand had it from its user, whom handoff.conf's line does not speak for
    line += ["--remote-control"] if job["remote"] and (job.get("hand") or not backend.off("remote_control")) else []
    if job.get("boot") and runs_again(job):  # a line of a run that broke off ran late, or the user was first
        print("flowkit: nothing was started: the session runs again already", file=sys.stderr)
        return 1
    try:
        backend.become(line, job["folder"])
    except OSError as e:
        print(f"flowkit: nothing was started: {e}", file=sys.stderr)
    return 1


def untyped(token):
    """Whether a typed line had not run yet and now never will: it starts nothing without its token (backend.Tmux.typed)."""
    try:
        token.unlink()
    except OSError:
        return False
    return True


def dialog(pane):
    """The first line of the start-up dialog a pane ends on, "" for none, as a launch reads it."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        screen = "\n".join(text for text, _ in backend.TMUX.screen(pane))
        return subprocess.run([sys.executable, str(Path(__file__).resolve().parent.parent / "bin" / "flowkit-tmux"), "dialog"], input=screen,
                              capture_output=True, text=True, timeout=10).stdout.strip()
    return ""


def first_answer(job):
    """(the model of the session's first answer since its line was typed, the text of an error in its place), each "" while
    there is none. Claude Code's own `<synthetic>` line is no answer and no error."""
    path = capacity.transcript_path(job["session"]) if job.get("typed") else None
    for row in capacity.transcript_reader().since(path, job["typed"]) if path else ():
        if row.get("type") != "assistant" or row.get("isSidechain"):
            continue
        message = row.get("message") if isinstance(row.get("message"), dict) else {}
        if row.get("isApiErrorMessage"):
            return "", capacity.one_line(" ".join(str(b.get("text") or "") for b in capacity.transcript_reader().blocks(row))) or "an API error"
        if message.get("model") not in (None, "<synthetic>"):
            return message["model"], ""
    return "", ""


def answered(job, row):
    """What came of the turn a session was taken up again with: (exit code, the line)."""
    name, pid, model, error, alive = called(job), row["pid"], "", "", True
    for look in range(ANSWERED):
        if look:
            time.sleep(LOOK)
        alive = capacity.pid_alive(pid)
        model, error = first_answer(job)
        if model or error or not alive:
            break
    if error:
        was = job.get("was")
        return failed(job, f'{name} is back, and its first answer is an error: "{error}"' + (
            f": `flowkit-session restart {job['session']} --model {was}` puts it back on the model it had" if was and was != job["model"] else ""), True)
    if not model and not alive:
        return failed(job, f"{name} came back and ended before its first answer: {bring_back(job)}")
    status = handoff.session_file(pid, job["session"]).get("status")
    if not model and status != "busy":
        asks = dialog(job["pane"])
        if asks:
            return failed(job, f'{name} is back and waits at a dialog in its pane, "{asks}": answer it there, and it goes on by itself', True)
        if status != "waiting":
            return failed(job, f"{name} is back and has not answered: look at its pane", True)
    job.update(status=status, model=model or job["model"])
    drop(job)
    asked_file(job["session"]).unlink(missing_ok=True)
    handoff.reach_note(job["claim"]["story"], "restarted", name if handoff.SAFE.fullmatch(name) else job["session"],
                       f"{job.get('was') or 'a model not recorded'} → {job['model']} · by {job['who'] or 'you'}")
    ran = process(pid)
    account = handoff.identity(ran[2].get("CLAUDE_CONFIG_DIR") or None) if ran else None
    return 0, f"restarted on {job['model']}" + ("" if model else ": its first answer is still to come") + (
        ", on another account than before" if account and job["account"] and account != job["account"] else "")
