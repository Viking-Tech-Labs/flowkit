"""flowkit-session restart: one running session ended once its turn is over and resumed in its own pane, on the model named.
handoff.py runs it (`handoff.py session restart`), and `flowkit-session restart --help` has the command as a caller sees it.

What a restart would cut is said before anything ends (costs(), said()): every command the session runs in the background,
a workflow, a command auto mode refused that waits for the user, a start flag that cannot be given again (kept_flags()) and
a variable that picked its account or provider (ACCOUNT). Those need the user's yes: what was named, and for whom, is in
<config>/flowkit/restarts/<session id>.asked.json, and `--yes` counts for that alone (agreed()). facts() reads all a restart
needs of the session, changes nothing, and raises Refused where it cannot be restarted.

A flag's or a variable's value is never printed: a command line can hold a key."""
import importlib.util
import json
import os
import re
import shutil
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


class Refused(Exception):
    """A restart that is not done, the session as it was: the line that says why, and the exit code."""

    def __init__(self, text, code=5):
        super().__init__(text)
        self.code = code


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
    """The folder a session is resumed in: the one its transcript is filed under, by Claude Code's own spelling of a path.
    `tail` is the transcript's end."""
    for folder in dict.fromkeys(each["cwd"] for each in [row, *tail] if isinstance(each.get("cwd"), str)):
        name = re.sub(r"[^A-Za-z0-9]", "-", folder)
        if path.parent.name == name or len(name) > 200 and path.parent.name.startswith(name[:200]):
            return folder
    return row.get("cwd") or ""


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
    table, ran = backend.processes(), process(pid)
    why = in_front(pid, at.shell(found), table)
    if why:
        raise Refused(why)
    if ran is None:
        raise Refused("its command line or its environment cannot be read, so what it was started with would be lost")
    _, argv, env = ran
    words = argv[1:]
    if os.path.basename(argv[0]) in ("node", "bun"):  # an npm install: the script stands before the flags
        words = words[next((n for n, word in enumerate(words) if not word.startswith("-")), len(words)) + 1:]
    path = capacity.transcript_path(sid)
    if path is None:
        raise Refused("it has no transcript yet: there is nothing to resume")
    tail = handoff.transcript_tail(path)
    folder = home_of(row, path, tail)
    if not os.path.isdir(folder):
        raise Refused(f"its folder is gone: {folder}")
    given = parsed(words)
    if any(name == "--print" for name, *_ in given):
        raise Refused("it was started with --print: it has no prompt of its own")
    mode = next((r["permissionMode"] for r in reversed(tail) if isinstance(r.get("permissionMode"), str)), "")
    flags, lost = kept_flags(words, mode)
    gone = files_gone(flags, folder)
    if gone:
        raise Refused(f"a file its command line names is gone: {gone}")
    program = shutil.which("claude", path=env.get("PATH", ""))
    if not program:
        raise Refused("there is no `claude` on its own PATH")
    stats, started = recorded(row), [values[0] for name, _, values, _ in given if name == "--effort" and values]
    model = opts.get("--model") or stats.get("model_id")
    if not model:
        raise Refused("its model is not recorded: name one with --model")
    effort = opts.get("--effort") or next((e for e in (stats.get("effort"), *started[-1:]) if e in EFFORTS), None)
    if effort == "max" and "--effort" not in opts and by["id"] != "":
        raise Refused("it runs at effort max, which a session names on the line: --effort max, or another")
    entry = backend.kept()["sessions"].get(sid) or {}
    login = env.get("CLAUDE_CONFIG_DIR") or None
    account = handoff.identity(login)
    if login and handoff.setting("restart_login", "session") == "folder" and \
            os.path.realpath(os.path.expanduser(login)) == os.path.realpath(handoff.HOME / ".claude"):
        login = None
    seen = {"session": sid, "name": row.get("name") or None, "status": row.get("status"), "model": model, "effort": effort,
            "pane": found.id, "pid": pid, "folder": folder, "program": program, "flags": flags, "login": login, "account": account,
            "variables": sorted(name for name, value in env.items() if value and ACCOUNT.fullmatch(name)),
            "claim": {"story": story, "adhoc": bool(entry.get("adhoc")), "workspace": entry.get("workspace") or "", "role": entry.get("role") or ""},
            "was": stats.get("model_id"), "path": str(path),
            "named": row.get("nameSource") == "user" or any(name == "--name" for name, *_ in given),
            "remote": bool(row.get("bridgeSessionId")) or any(name == "--remote-control" for name, *_ in given)}
    return {**seen, **costs(row, seen, lost, t)}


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
    question of its own (the `own` mark, which no line another session typed sets)."""
    note = handoff.refused_read(asked_file(sid)) or {}
    named = note.get("cuts") if isinstance(note.get("cuts"), list) else []
    if not note or note.get("by") != by["id"] or not all(any(same(x, y) for y in named) for x in cuts):
        return None
    own = handoff.mark_read(by["id"]).get("own") if by["id"] else None
    return by["id"] == "" or isinstance(own, (int, float)) and own > note["at"]


def answer(opts, code, text, seen=None):
    """The answer printed, as one object with --json, and its exit code."""
    known = {**dict.fromkeys(KEYS), "cuts": [], "rearm": [], **{key: seen[key] for key in KEYS if key in (seen or {})}, "text": text}
    print(json.dumps(known) if "--json" in opts else text)
    return code


def command(row, opts):
    """`flowkit-session restart` of the running session `row`: the exit code, its answer printed."""
    t = time.time()
    if "--off" in opts:
        return answer(opts, 5, "no restart of it waits")
    by = asker()
    try:
        seen = facts(row, opts, by, t)
    except Refused as e:
        if e.code == 4:
            print(f"flowkit-session: {e}", file=sys.stderr)
            return 4
        return answer(opts, e.code, str(e), {"session": row["sessionId"], "name": row.get("name") or None, "status": row.get("status")})
    cuts, text = seen["cuts"], said(seen["cuts"], seen["rearm"], t)
    yes = agreed(row["sessionId"], by, cuts) if "--yes" in opts and "--dry-run" not in opts else None
    if "--dry-run" in opts or cuts and yes is None:
        ask(row["sessionId"], by, cuts, t)
        return answer(opts, 8 if cuts else 0, text, seen)
    if cuts and not yes:
        return answer(opts, 5, "nobody said yes yet", seen)
    return answer(opts, 5, "not built yet", seen)
