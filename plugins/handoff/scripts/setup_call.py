"""`flowkit-start setup`: what setting flowkit up would change on this computer, having it done, and having it taken back, one call
each. handoff.py's start() runs it; docs/extending.md, "`flowkit-start setup`", has the answer as a program reads it.

survey() looks and changes nothing: an item for each plugin, setting and part, with what is there and what the setup would do
about it. apply() does that, each thing through the writer flowkit has for it, and looks again: what an item says afterwards is
what stands there, not what was meant to.

No value of a person's is changed. For a new person each setting is written once: the record (RECORD) keeps what was written and
what was there before, so that one they changed or took out since is not written again, and so that all of it can be taken back
key by key. What is still as it was written follows a change of plan. Somebody who set flowkit up by hand, or has worked with it,
gets no setting written at all. The plugins, the commands and the timer are flowkit's own: what is missing is added, what is old
is brought up to date.

removal() lists what taking flowkit out comes to, and remove() does it, by the same record: what the setup wrote goes where it
still stands, and so does what would start a session later and each session flowkit started. What a person changed or added
stays, and the list says so."""
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from xml.parsers.expat import ExpatError


def _beside(name):
    """A module beside this file, as handoff.py loads its own."""
    spec = importlib.util.spec_from_file_location(f"flowkit_{name}", Path(__file__).resolve().parent / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


handoff = _beside("handoff")
backend = handoff.backend

VERSION = 1  # of the answer: up when a key changes its meaning or goes away
KEYS = ("result", "exit", "refused", "text", "version", "state", "folder", "chainEnd", "plan", "lines", "items", "record")
ITEM = ("name", "kind", "path", "today", "wanted", "change", "why", "text", "before", "done", "error", "session")
NEEDED = ("handoff", "board", "ladder", "coordinate")  # what everybody gets, in the order it is installed
FULL = ("max", "team", "enterprise")  # the plans whose table of models is the ladder plugin's full one
ANSWER = ("git_push", "chain_end")  # the lines that say what a finished task leaves behind: the person's answer is one of them
MADE = ("models", "slots", "timer")  # a file of its own each: the record tells one that is as it was written by its digest
RECORD = handoff.CONFIG / "setup.json"
LOCK = handoff.CONFIG / "setup.lock"  # beside what is written: one for the computer, whichever config folder a call works for
WAIT = 90  # seconds each `claude` command has
LOOKED = 600  # seconds in which a marketplace that was asked for its versions is not asked again
NOTE = "# written by flowkit's setup; what each line does: the README of flowkit's handoff plugin"
USAGE = ("called wrongly: flowkit-start setup report|apply [--chain-end branch|draft-mr|mr-ready|merge], or remove [--dry-run] "
         "(flowkit-start --help)")
TEXT = {  # what an item is, or what its recommended value means, for a person who never heard of it
    "handoff": "Starts your tasks in Claude Code and hands them on from one session to the next.",
    "board": "Shows your tasks: which ones run, which are finished, and what waits for you.",
    "ladder": "Picks the Claude model and the effort for each kind of work.",
    "coordinate": "Lets one session plan a larger task and give its parts to others.",
    "git_push": "A finished task stays on this computer, committed on a branch: flowkit's sessions do not push.",
    "draft-mr": "A finished task is pushed on a branch, with a draft pull request.",
    "mr-ready": "A finished task is pushed on a branch, with a pull request that is ready for review once its checks are green.",
    "merge": "A finished task is pushed on a branch, with a pull request that is merged once its checks are green.",
    "remote_control": "The Claude app on your phone is not connected to the sessions flowkit starts.",
    "autoclose": "The sessions of a finished task close by themselves after five minutes.",
    "autoretry": "A session that an error at Claude stopped goes on by itself while you are marked away.",
    "idle_release": "If you are still marked away when you are back, your next message at this computer ends that.",
    "report_to": "A session started to help another one sends it the result.",
    "full": "Which Claude model does which kind of work: the full table, for a Max, Team or Enterprise plan.",
    "light": "Which Claude model does which kind of work: the light table, which uses less of your plan.",
    "models": "Which Claude model does which kind of work.",
    "1": "One task runs at a time, which suits a Pro plan. The next one waits for its turn.",
    "3": "Three tasks run at a time. The next one waits for its turn.",
    "statusline": "Claude Code's status line shows the model, how full the conversation is and what it cost. flowkit reads the numbers there.",
    "commands": "flowkit's commands, copied to where programs outside Claude Code find them.",
    "timer": "Lets waiting tasks start and stopped ones go on while no window is open: a check every 15 seconds. "
             "macOS may say that a background item was added.",
}


LAST = (*ANSWER, "remote_control")  # what may leave this computer: without its line each of them is on, so these go last of all
PACE = float(os.environ.get("FLOWKIT_REMOVE_PACE") or 1)  # what a second of the two waits below lasts: the tests' own
ENDING = 10  # seconds the sessions have to end, all of them together
COMING = 20  # seconds a session that is being launched has to come up
LOOKS = 10  # how often what starts a session is looked for, at most: one that has ended queues nothing, so two or three do
RESUME = "`claude --resume` in its folder opens it again."
OUT = {  # what goes when flowkit is taken out and why the rest stays, for the person it is taken out for
    "timer": "The check every 15 seconds that lets waiting tasks start. macOS drops its background item with it.",
    "away": "You are marked away. That ends: the sessions that stay open ask you again.",
    "awake": "You are marked as out but reachable. That ends.",
    "git_push": "The line that keeps flowkit's sessions from pushing. It goes last, once nothing of flowkit's can start any more.",
    "chain_end": "The line that says what a finished task leaves behind. It goes last, once nothing of flowkit's can start any more.",
    "remote_control": "The line that keeps the Claude app on your phone off flowkit's sessions. It goes last, once nothing of flowkit's "
                      "can start any more.",
    "autoclose": "The line that lets the sessions of a finished task close by themselves.",
    "autoretry": "The line that lets a session go on by itself after an error at Claude, while you are marked away.",
    "idle_release": "The line that ends being marked away once you write at this computer again.",
    "report_to": "The line that has a session report to the one that started it.",
    "models": "The table that says which Claude model does which kind of work.",
    "slots": "The file that says how many tasks run at a time.",
    "statusline": "The status line with the model, how full the conversation is and what it cost. Claude Code shows none again, as before.",
    "commands": "flowkit's commands, for programs outside Claude Code.",
    "tmux-kit": "The tmux setup of /handoff:setup-tmux, which runs those commands, and its line in your tmux.conf.",
    "board": "The plugin that shows your tasks.",
    "ladder": "The plugin that picks the Claude model for each kind of work.",
    "coordinate": "The plugin that lets one session give parts of a task to others.",
    "last": "This command is part of it, so it goes last, once everything else is out.",
    "market": "Where flowkit's plugins come from. It goes after `handoff`.",
    "shared": "Where flowkit's plugins come from. Claude Code would take out the ones that stay together with it, so it stays too.",
    "changed": "You changed this after the setup, so it stays.",
    "own": "The setup did not put this here, so it stays.",
    "line": "You changed the status line after the setup, so it stays, with flowkit's script that it runs.",
    "runs": "The timer that stays runs these, so they stay.",
    "busy": f"It is at work, and stops where it is. What it changed stays, and so does its conversation: {RESUME}",
    "idle": f"It is not at work. Its conversation stays: {RESUME}",
    "waiting": f"It waits for an answer of yours. Its conversation stays: {RESUME}",
    "starting": "It is being launched right now. It is waited for, and closed once it is up.",
    "sessions": "Claude Code does not say which sessions run, so flowkit cannot close the ones it started.",
    "hand": "You started it yourself, so it stays open. Start it again when it suits you: until then flowkit's plugins stay loaded in it.",
    "theirs": "Your own flowkit stays, and so does this.",
    "stories": "Your tasks, with the notes their sessions wrote. They are yours: delete the folder yourself if you do not want it.",
    "prompts": "What your sessions were started with. It is yours as well.",
    "workspaces": "The list of your projects. It is yours as well.",
    "notes": "What flowkit noted for itself, here and in the folder `capacity` beside it. Nothing reads it any more: delete both if you like.",
}


def read(path):
    """A JSON file's object, {} where there is none or it holds something else."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def claude(folder, *words):
    """(exit code, output, errors) of a `claude` command for that config folder, None for the code where it did not end by
    itself. ~/.claude is never named: Claude Code keeps another account file once the variable is set."""
    env = dict(os.environ)
    if folder != handoff.CLAUDE:
        env.pop("CLAUDE_CONFIG_DIR", None)
        if folder != handoff.HOME / ".claude":
            env["CLAUDE_CONFIG_DIR"] = str(folder)
    try:
        done = subprocess.run(["claude", *words], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=WAIT, env=env,
                              cwd=handoff.HOME)
    except subprocess.TimeoutExpired:
        return None, "", f"`claude {' '.join(words[:3])}` took more than {WAIT} seconds"
    except OSError:
        return None, "", "no `claude` answers on this computer"
    return done.returncode, done.stdout, done.stderr


def said(code, out, err):
    """Why a `claude` command failed, in one line."""
    for line in out.splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            message = json.loads(line).get("message")
            if message:
                return message
    lines = (err.strip() or out.strip()).splitlines()
    return lines[-1].partition("✘")[2].strip() or lines[-1].strip() if lines else f"exit {code}"


def installed(folder):
    """flowkit's plugins of that config folder: {name: {"version", "root", "on"}}. One that a project installed for itself is
    not among them: it is there in that project alone."""
    on, found = read(folder / "settings.json").get("enabledPlugins"), {}
    for each, entries in (read(folder / "plugins" / "installed_plugins.json").get("plugins") or {}).items():
        name, _, market = each.partition("@")
        mine = next((e for e in entries if e.get("scope") == "user"), None) if market == "flowkit" else None
        if mine:
            found[name] = {"version": mine.get("version"), "root": mine.get("installPath"),
                           "on": not isinstance(on, dict) or on.get(each) is not False}
    return found


def catalog(folder):
    """(where flowkit's marketplace is from, {plugin: the version it names}, seconds since Claude Code fetched it into that config
    folder). A plugin that lies in the marketplace has the version that stands there, one it takes from a release that release's."""
    known, names = read(folder / "plugins" / "known_marketplaces.json").get("flowkit") or {}, {}
    at = Path(known.get("installLocation") or folder / "plugins" / "marketplaces" / "flowkit")
    for entry in read(at / ".claude-plugin" / "marketplace.json").get("plugins") or []:
        source = entry.get("source")
        ref = re.search(r"-v(\d+(?:\.\d+)+)$", str(source.get("ref"))) if isinstance(source, dict) else None
        names[entry.get("name")] = handoff.plugin_version(at / source) if isinstance(source, str) else ref[1] if ref else entry.get("version")
    try:
        looked = time.time() - datetime.fromisoformat(known["lastUpdated"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        looked = LOOKED
    return known.get("source"), names, looked


def newest(places):
    """{config folder: {plugin: the newest version any of them knows of}}, since each has its own copy of the marketplace, which
    may be weeks old. One that takes its marketplace from elsewhere, another branch of it say, has its own versions."""
    known = {folder: catalog(folder) for folder in places}
    return {folder: {name: max((names[name] for other, names, _ in known.values() if other == source and handoff.kit_version(names.get(name))),
                               key=handoff.kit_version, default=None) for name in own}
            for folder, (source, own, _) in known.items()}


def folders():
    """The config folders this call works on: its own, whether flowkit is there or not, then ~/.claude and each ~/.claude-<name>
    that has it and that Claude Code has run in (its account file is there, which a copy made by hand lacks). One that shares its
    plugins with another is passed over."""
    found, seen = [handoff.CLAUDE], {os.path.realpath(handoff.CLAUDE / "plugins")}
    for folder in (handoff.HOME / ".claude", *sorted(p for p in handoff.HOME.glob(".claude-*") if (p / ".claude.json").is_file())):
        real = os.path.realpath(folder / "plugins")
        if real not in seen and "handoff" in installed(folder):
            seen.add(real)
            found.append(folder)
    return found


def plan():
    """The plan of the login this call's config folder has, by `claude auth status`; no name for an API key or another provider."""
    known = {}
    with contextlib.suppress(ValueError):
        known = json.loads(claude(handoff.CLAUDE, "auth", "status", "--json")[1])
    known = known if isinstance(known, dict) else {}
    return {"name": known.get("subscriptionType") or None, "signedIn": bool(known["loggedIn"]) if "loggedIn" in known else None}


def recorded():
    """What the calls before this one wrote: `person`, what they were at the first one that changed something (`new`, or `yours`
    for somebody who had a flowkit of their own), and each change with the value before. `done` says that it was written: one that is
    not may never have been. `removing` stands there while remove() takes it all back, and for as long as something is left of it."""
    record = read(RECORD)
    if record.get("person") not in ("new", "yours") or not isinstance(record.get("changes"), list):
        return {"version": 1, "person": None, "changes": []}
    return record


def noted(record, name, path):
    return next((c for c in record["changes"] if (c.get("name"), c.get("path")) == (name, str(path))), None)


def as_written(record, name, path):
    """The change that made this file, where nobody touched the file since."""
    change = noted(record, name, path)
    return change if change and change.get("sha256") and change["sha256"] == digest(path) else None


def standing(name, path):
    """What stands there now of a thing the record names, None for nothing."""
    if path == str(handoff.SETTINGS_FILE):
        return handoff.setting(name, "") or None
    if name in ("models", "slots"):
        return "there" if Path(path).is_file() else None
    known = {"statusline": lambda: status_line(path), "commands": lambda: commands(None), "timer": running_timer, "tmux-kit": tmux_kit,
             "away": marked_away}.get(name)
    return known() if known else installed(Path(path)).get(name) and "there"


def taken_up(record):
    """The record as a setup reads it. Where a removal broke off, what is gone counts as never written: it is written anew, and
    is nothing the person took out."""
    if not record.get("removing"):
        return record
    return {"version": 1, "person": record["person"], "changes": [c for c in record["changes"] if standing(c["name"], c["path"]) is not None]}


def note(record, item, before, **fields):
    """An item's line in the record, the file written anew. The value before is the one the first call found, None for none."""
    change = noted(record, item["name"], item["path"])
    if change is None:
        change = {"name": item["name"], "path": item["path"], "before": before, "after": item["wanted"], "done": False}
        record["changes"].append(change)
    change.update(fields)
    keep(record)


def keep(record):
    handoff.in_one_step(RECORD, (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode())


def written(record, item):
    """An item's line in the record, once what stands there is what was to be written."""
    note(record, item, None, done=True, after=item["today"], at=int(time.time()),
         **({"sha256": digest(item["path"])} if item["name"] in MADE else {}))


def whose(record, places):
    """Whose settings they are: `new`, nobody's yet; `flowkit`, this command's; `yours`, somebody's who has a line of their own in
    handoff.conf (the one that names an app's answer channel is the app's) or has worked with flowkit (a story file)."""
    if record["person"]:
        return "yours" if record["person"] == "yours" else "flowkit" if any(c.get("done") for c in record["changes"]) else "new"
    with contextlib.suppress(OSError):
        for line in handoff.SETTINGS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, _ = line.partition("=")
            if sep and not key.lstrip().startswith("#") and key.strip() != handoff.ask.LISTENER:
                return "yours"
    return "yours" if any(True for folder in places for _ in (folder / "stories").glob("*.md")) else "new"


def chain_end():
    """What a finished task leaves behind as things are, the value alone."""
    return handoff.chain_end_conf().partition(" (")[0]


def digest(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def ladder(root, *words):
    """The ladder plugin's own command: its lines `<key>: <value>` as an object, None where it fails."""
    done = subprocess.run([sys.executable, str(Path(root) / "scripts" / "ladder.py"), *words], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    return None if done.returncode else dict(line.split(": ", 1) for line in done.stdout.splitlines() if ": " in line)


def rows(told):
    """The table of models among those lines: {kind: model/effort}."""
    return {key: value for key, value in (told or {}).items() if re.fullmatch(r"[a-z0-9][^\s/]*/[a-z]+", value)}


def models(record, root, wanted):
    """The table of models there is: None, the name of the one this command wrote and nobody changed, the recommended one's where
    it is that, else `yours`."""
    if not handoff.LADDER.is_file():
        return None
    change = as_written(record, "models", handoff.LADDER)
    if change:
        return change["after"]
    there = rows(ladder(root, "show")) if root and wanted else {}
    return wanted if there and there == rows(ladder(root, "plan")) else "yours"


def status_line(path=handoff.SETTINGS):
    try:
        line = json.loads((Path(path).read_text() if Path(path).is_file() else "") or "{}").get("statusLine")
    except (OSError, ValueError, AttributeError):
        return "yours"  # no JSON object: nothing of ours goes into it
    return None if not line else "flowkit" if isinstance(line, dict) and str(handoff.STATUSLINE) in str(line.get("command")) else "yours"


def commands(wanted):
    """The version the commands outside Claude Code are copied from, None where one is missing."""
    there = sum(dest.is_file() for dest in handoff.SHIMS.values())
    try:
        stamp = handoff.KIT_STAMP.read_text().strip()
    except OSError:
        stamp = "unknown"
    return None if not there or there < len(handoff.SHIMS) and stamp == wanted else stamp


def timer_job():
    """(the timer as this flowkit writes it, as the file has it now): the first with the PATH and the folders of the second, which
    are those of the shell or the app that set it up."""
    job = plistlib.loads(handoff.timer_plist())
    try:
        old = plistlib.loads(handoff.TIMER_PLIST.read_bytes())
    except (OSError, ValueError, ExpatError):  # the last: a file that was cut off
        return job, None
    return {**job, "EnvironmentVariables": old.get("EnvironmentVariables") or job["EnvironmentVariables"]}, old


def timer():
    """`on`; `old`, one that an earlier flowkit wrote and that still runs as it did; `stopped`, not loaded; `elsewhere`, one that
    works for another config folder, which it alone does; None."""
    job, old = timer_job()
    if old is None:
        return None
    place = (old.get("EnvironmentVariables") or {}).get("CLAUDE_CONFIG_DIR") or handoff.HOME / ".claude"
    if os.path.realpath(place) != os.path.realpath(handoff.CLAUDE):
        return "elsewhere"
    loaded = handoff.timer_loaded()
    return "stopped" if not loaded else "old" if loaded == "older" or old != job else "on"


def survey(asked, who=None):
    """Everything the setup looks at, as it is now: {"state", "chainEnd", "plan", "record", "settled", "items", "raw"}. `asked` is
    the answer handed in, what a finished task leaves behind; `who` the plan where it is known already. `raw` has what stands in
    the file for each item, None for nothing: what holds without a line is the item's `today`."""
    record, places = taken_up(recorded()), folders()
    state, items, raw, conf = whose(record, places), [], {}, handoff.SETTINGS_FILE
    wrote = next((c for c in (noted(record, name, conf) for name in ANSWER) if c and c.get("done")), None)
    settled = state == "yours" or wrote is not None
    end, who, versions = asked or "branch", who or plan(), newest(places)

    def add(name, kind, path, there, today, wanted, change=None, why=None, text=None):
        text = TEXT.get(text or name)
        why = None if change else why or "same"
        items.append(dict(zip(ITEM, (name, kind, str(path), today, wanted, change, why,
                                     f"Recommended: {text}" if text and why == "yours" else text, None, None, None, None))))
        raw[name, str(path)] = there

    def setting(name, path, there, today, wanted, text=None):
        """Written where nothing is there and nobody took it out, and anew where the file is as it was written and the plan is
        another one now. `wanted` None: it cannot be told yet, which is no reason to be content. The person's answer is written
        also where it is what holds already, since a later call has to find it, and while nothing else is written over a line of
        theirs: a removal left it, and they were asked anew."""
        done = (noted(record, name, path) or {}).get("done")
        open_ = not done and (there is None or name in ANSWER and state == "new")
        same = today == wanted is not None and not (name in ANSWER and open_)
        ours = state != "yours" and (open_ or as_written(record, name, path))
        add(name, "setting", path, there, today, wanted, "write" if ours and not same else None, None if same else "yours", text)

    for folder in places:
        has = installed(folder)
        for name in (*(n for n in NEEDED if folder == handoff.CLAUDE or n in has), *sorted(set(has) - set(NEEDED))):
            mine, wanted = has.get(name), versions[folder].get(name)
            now, then = (handoff.kit_version(v) for v in (mine and mine["version"], wanted))
            change = "install" if not mine else "update" if mine["on"] and now and then and then > now else None
            add(name, "plugin", folder, mine and mine["version"], mine and mine["version"], wanted, change,
                "off" if mine and not mine["on"] else "newer" if now and then and now > then else None)
    lines = {key: handoff.setting(key, "") or None for key in ("git_push", "chain_end", "remote_control", "autoclose", "autoretry", "idle_release",
                                                              "report_to")}
    if wrote and wrote["name"] == "chain_end" or not settled and end != "branch":
        value = wrote["after"] if wrote else end
        setting("chain_end", conf, lines["chain_end"], chain_end(), value, value)
    else:
        setting("git_push", conf, lines["git_push"], "off" if backend.off("git_push") else "on", "off")
    setting("remote_control", conf, lines["remote_control"], "off" if backend.off("remote_control") else "on", "off")
    for key in ("autoclose", "autoretry", *(["idle_release"] if shutil.which("ioreg") else [])):
        setting(key, conf, lines[key], "on" if lines[key] == "on" else "off", "on")
    setting("report_to", conf, lines["report_to"], lines["report_to"] or "off", "on")
    own = installed(handoff.CLAUDE)
    table = ("full" if who["name"] in FULL else "light") if who["signedIn"] else None
    there = models(record, own.get("ladder", {}).get("root"), table)
    setting("models", handoff.LADDER, there, there, table, table)
    import capacity  # its reader of the file, and the number without one
    file, number = capacity.config_path(), str(capacity.DEFAULTS["slots"])
    there = str(capacity.load_config()["slots"]) if file.is_file() else None
    # a plan nobody can tell at this moment moves no number that is there: the one task of a Pro plan would become three
    wanted = "1" if who["name"] == "pro" else number if who["signedIn"] or there is None else there
    setting("slots", file, there, there or number, wanted, wanted)
    there = status_line()
    setting("statusline", handoff.SETTINGS, there, there, "flowkit")
    # copied from the handoff this call leaves there, which may be newer than the one that is there now
    wanted = max((v for v in (own.get("handoff", {}).get("version"), versions[handoff.CLAUDE].get("handoff")) if handoff.kit_version(v)),
                 key=handoff.kit_version, default=None)
    there = commands(wanted)
    now, then = handoff.kit_version(there), handoff.kit_version(wanted)
    add("commands", "part", handoff.SHIMS["bin/flowkit-tick"].parent, there, there, wanted,
        "install" if there is None else "update" if then and (now is None or now < then) else None, "newer" if now and then and now > then else None)
    if shutil.which(os.environ.get("FLOWKIT_LAUNCHCTL") or "launchctl"):
        there = timer()
        add("timer", "part", handoff.TIMER_PLIST, there, there, "on", {"on": None, "elsewhere": None, "old": "update"}.get(there, "install"),
            "yours" if there == "elsewhere" else None)
    return {"state": state, "chainEnd": chain_end() if settled else end, "plan": who, "record": record, "settled": settled,
            "items": items, "raw": raw}


def write_lines(items, state):
    """The lines of handoff.conf, all in one step: a launch at that moment reads none of them or all. For somebody `new` the
    answer takes the place of both lines a removal may have left: an old `chain_end` would hold again once pushing is on."""
    file = handoff.SETTINGS_FILE
    lines = file.read_text(encoding="utf-8", errors="surrogateescape").splitlines() if file.is_file() else []
    lines = [line for line in lines if state != "new" or line.partition("=")[0].strip() not in ANSWER]
    lines += [*([] if NOTE in lines else [NOTE]), *(f"{item['name']}={item['wanted']}" for item in items)]
    handoff.in_one_step(file, ("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))


def write_models(item):
    """The table of the plan this call read, given row by row: the ladder plugin asks for the plan itself, and takes a login that
    does not answer in that moment for one of the light table."""
    root = installed(handoff.CLAUDE).get("ladder", {}).get("root")
    if not item["wanted"]:
        return "flowkit cannot tell your plan: sign in to Claude Code first"
    if not root:
        return "the ladder plugin writes this table, and it is not installed"
    told = ladder(root, "plan") or {}
    table = rows(told)
    if ("full" if told.get("plan") in FULL else "light") != item["wanted"] or not table:
        return "the ladder plugin could not tell your plan"
    return "" if ladder(root, "write", "--reset", *(f"{kind}={rung}" for kind, rung in table.items())) is not None else "the ladder plugin did not write it"


def do(item):
    """One thing done, why not, "" once it was."""
    name, change = item["name"], item["change"]
    if item["kind"] == "plugin":
        code, out, err = claude(Path(item["path"]), "plugin", change, f"{name}@flowkit", "--scope", "user", "--json")
        return "" if code == 0 else said(code, out, err)
    if name == "models":
        return write_models(item)
    if name == "slots":
        import capacity  # its starter file, which it writes where there is none: one that is there is as this command wrote it
        Path(item["path"]).unlink(missing_ok=True)
        code, lines = capacity.starter(int(item["wanted"]), "", [])
        return "" if code == 0 else lines[-1]
    root = installed(handoff.CLAUDE).get("handoff", {}).get("root") or Path(__file__).resolve().parent.parent
    if name == "statusline":
        with contextlib.redirect_stdout(sys.stderr):
            handoff.statusline("install", root)
    elif name == "commands":
        handoff.copy_kit(root, handoff.KIT if handoff.KIT_CONF.is_file() else handoff.SHIMS)
        handoff.copy_statusline(root)
    elif name == "timer":
        job, old = timer_job()
        failed = handoff.timer_load(handoff.TIMER_PLIST.read_bytes() if old == job else plistlib.dumps(job))
        return f"launchctl could not load it: {failed}" if failed else ""
    return ""


def tried(work, *args):
    """What a writer said, or the error it ended on: one thing that fails stops none of the others."""
    try:
        return work(*args) or ""
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"


def apply(asked, who, say):
    """Does what survey() says, and answers with the same list as it is afterwards: (result, exit code, text, the survey)."""
    silent = {}
    # what a version is measured by comes first: the folders asked a while ago, then those behind what another one knows by now,
    # since a folder's plugins come from its own copy of the marketplace
    for late in (lambda folder: catalog(folder)[2] >= LOOKED, lambda folder: catalog(folder)[1] != newest(folders())[folder]):
        for folder in folders():
            if installed(folder) and str(folder) not in silent and late(folder):
                code, out, err = claude(folder, "plugin", "marketplace", "update", "flowkit")
                if code != 0:
                    silent[str(folder)] = f"flowkit's marketplace could not be asked for newer versions: {said(code, out, err)}"
    look = survey(asked, who)
    for item in look["items"]:
        if item["name"] == "handoff" and item["path"] in silent:
            item.update(change="update", why=None)
    todo, record = [item for item in look["items"] if item["change"]], look["record"]
    for item in look["items"]:
        change = noted(record, item["name"], item["path"])
        if change and not change.get("done") and item["why"] == "same":  # a call that was cut off wrote it, and could not say so
            written(record, item)
    if not todo:
        return "unchanged", 0, None, look
    record.update(person=record["person"] or ("yours" if look["state"] == "yours" else "new"))
    keys = [(item["name"], item["path"]) for item in todo]
    for item, key in zip(todo, keys):
        note(record, item, look["raw"][key])
    lines = [item for item in todo if item["path"] == str(handoff.SETTINGS_FILE)]
    errors = dict.fromkeys(((item["name"], item["path"]) for item in lines), tried(write_lines, lines, look["state"]) if lines else "")
    for item, key in zip(todo, keys):
        if key[0] == "handoff" and key[1] in silent:
            errors[key] = silent[key[1]]
        elif item not in lines:
            errors[key] = tried(do, item)
        say(f"{key[0]}: " + (errors[key] or f"{item['change']}, {item['wanted']}"))
    after, failed = {(item["name"], item["path"]): item["today"] for item in survey(asked, who)["items"]}, []
    for item, key in zip(todo, keys):
        item.update(before=item["today"], today=after.get(key))
        item["done"] = not errors[key] and item["today"] is not None and item["today"] == (item["wanted"] or item["today"])
        if item["done"]:
            written(record, item)
        else:
            item["error"] = errors[key] or f"it reads {item['today'] or 'nothing'} afterwards"
            failed.append(item["name"])
    if not failed:
        return "applied", 0, None, look
    return "partly", 1, f"not done: {', '.join(failed)} ({len(failed)} of {len(todo)}); each says why, and the same call tries them again", look


# ---- taking it back ----

def running_timer():
    """The timer that is there: timer()'s word for it, `on` too for one that launchd runs on without its file."""
    return timer() or ("on" if handoff.timer_loaded() else None)


def tmux_kit():
    """`on` where the kit of /handoff:setup-tmux is installed, or its line alone is left in the person's tmux.conf."""
    conf = handoff.user_tmux_conf()
    text = conf.read_text(errors="surrogateescape") if conf.is_file() else ""
    return "on" if handoff.KIT_CONF.is_file() or handoff.without_kit(text) != text else None


def marked_away():
    return "on" if handoff.away_flag() or handoff.awake_at() else None


def leaving(name, kind, path, today, why=None, text=None, change="remove", session=None):
    """An item of the removal's list. With a `why` it stays."""
    return dict(zip(ITEM, (name, kind, path and str(path), today, None, None if why else change, why, OUT.get(text or name, text), None, None, None,
                           session)))


def belongings(record, state):
    """(the timer's items, the others' from the away mark on), in the order a removal takes them. A setting goes where the value the
    setup wrote still stands. For somebody `yours` a plugin, the commands and the timer go only where there were none before."""
    new, conf = state != "yours", handoff.SETTINGS_FILE

    def wrote(name, path):
        """What the setup added of the parts, with the change that says so."""
        change = noted(record, name, path)
        return change if change and (new or change["before"] is None) else None

    def stays(change):
        return {"why": "yours", "text": "changed" if change else "own"}

    first, items = [], []
    if shutil.which(os.environ.get("FLOWKIT_LAUNCHCTL") or "launchctl") and running_timer():
        there, change = running_timer(), wrote("timer", handoff.TIMER_PLIST)
        goes = change and (there != "elsewhere" or as_written(record, "timer", handoff.TIMER_PLIST))
        first.append(leaving("timer", "part", handoff.TIMER_PLIST, there, **({} if goes else stays(change))))
    if marked_away():
        flag = "away" if handoff.away_flag() else "awake"
        items.append(leaving("away", "part", handoff.CLAUDE / flag, "on", text=flag if new else "theirs", why=None if new else "yours"))

    lines = {}
    for line in conf.read_text(encoding="utf-8", errors="replace").splitlines() if conf.is_file() else []:
        key = line.partition("=")[0].strip()
        if "=" in line and not key.startswith("#") and key != handoff.ask.LISTENER and handoff.setting(key, ""):
            change, today = noted(record, key, conf), handoff.setting(key, "")
            lines[key] = leaving(key, "setting", conf, today, **({} if change and change["after"] == today else stays(change)))
    items += [item for key, item in lines.items() if key not in LAST]

    def as_it_was(name, path, today):
        """Whether the file is the one the setup wrote: by its digest, or for a setup that was cut off before it took that by its value."""
        change = noted(record, name, path)
        return change and (as_written(record, name, path) or not change.get("done") and change["after"] == today)

    if handoff.LADDER.is_file():
        change = noted(record, "models", handoff.LADDER)
        today = models(record, installed(handoff.CLAUDE).get("ladder", {}).get("root"), change["after"]) if change else "yours"
        goes = as_it_was("models", handoff.LADDER, today)
        items.append(leaving("models", "setting", handoff.LADDER, today if goes else "yours", **({} if goes else stays(change))))
    import capacity  # its reader of the file
    file = capacity.config_path()
    if file.is_file():
        today = str(capacity.load_config()["slots"])
        items.append(leaving("slots", "setting", file, today, **({} if as_it_was("slots", file, today) else stays(noted(record, "slots", file)))))
    for path in dict.fromkeys([str(handoff.SETTINGS), *(c["path"] for c in record["changes"] if c["name"] == "statusline")]):
        line, change = status_command(path), noted(record, "statusline", path)
        runs = "flowkit/statusline.py" in (line or "")
        if line and change and line == script_line():
            items.append(leaving("statusline", "setting", path, "flowkit"))
        elif line and (change or runs):
            items.append(leaving("statusline", "setting", path, "flowkit" if line == script_line() else "yours", why="yours",
                                 text="line" if change and runs else "changed" if change else "own"))

    there, change = commands(None), wrote("commands", handoff.SHIMS["bin/flowkit-tick"].parent)
    timed = any(item["why"] for item in first)
    held = {"why": "yours", "text": "runs" if timed and new and (change or not there) else "own"}
    goes = not timed and (change or new and not there)
    if there:
        items.append(leaving("commands", "part", handoff.SHIMS["bin/flowkit-tick"].parent, there, **({} if goes else held)))
    if tmux_kit():
        items.append(leaving("tmux-kit", "part", handoff.user_tmux_conf(), "on", **({} if goes else held)))

    tail = []
    for folder in dict.fromkeys([*folders(), *(Path(c["path"]) for c in record["changes"] if c["name"] in NEEDED)]):
        has, whole = installed(folder), read(folder / "plugins" / "installed_plugins.json").get("plugins") or {}
        mine = {name for name in has if name != "handoff" and wrote(name, folder) and wrote(name, folder)["before"] is None}
        for name in (*(n for n in NEEDED if n in has and n != "handoff"), *sorted(set(has) - set(NEEDED))):
            items.append(leaving(name, "plugin", folder, has[name]["version"] or "installed", **({} if name in mine else stays(None))))
        # the program's, where nobody had set flowkit up before: it installed `handoff` in the folder it called this for
        program = new and (folder == handoff.CLAUDE or bool(mine))
        if "handoff" in has:
            tail.append(leaving("handoff", "plugin", folder, has["handoff"]["version"] or "installed",
                               **({"why": "last", "text": "last"} if program else stays(None))))
        if "flowkit" in read(folder / "plugins" / "known_marketplaces.json"):
            rest = [entry for each, entries in whole.items() if each.endswith("@flowkit") for entry in entries
                    if not (entry.get("scope") == "user" and each.partition("@")[0] in {*mine, "handoff"})]
            tail.append(leaving("marketplace", "part", folder, "flowkit", **(
                {"why": "yours", "text": "shared" if program else "own"} if rest or not program else {"why": "last", "text": "market"})))
    items += [item for key, item in lines.items() if key in LAST] + tail

    def data(name, path, today, there):
        if there:
            items.append(leaving(name, "data", path, today, why="yours"))

    stories = [p for p in (handoff.CLAUDE / "stories").glob("*.md") if "." not in p.stem]
    prompts = [p for p in handoff.SPAWNED.glob("*") if p.is_file() and not p.name.startswith(".")]
    listed = [line for line in backend.WORKSPACES.read_text(errors="replace").splitlines() if line.startswith("[")] \
        if backend.WORKSPACES.is_file() else None
    data("stories", handoff.CLAUDE / "stories", str(len(stories)), stories)
    data("prompts", handoff.SPAWNED, str(len(prompts)), prompts)
    data("workspaces", backend.WORKSPACES, str(len(listed or [])), listed is not None)
    data("notes", handoff.CLAUDE / "flowkit", None, any((handoff.CLAUDE / name).is_dir() for name in ("flowkit", "capacity")))
    return first, items


def added():
    """Whether taking flowkit out would take a setting or a plugin with it: what the removal by hand leaves to that call."""
    record = taken_up(recorded())
    if not record["person"]:
        return False
    items = belongings(record, whose(record, folders()))[1]
    return any(item["change"] and item["kind"] in ("setting", "plugin") for item in items)


def script_line():
    """The status line's command as the setup writes it."""
    return json.loads(handoff.proposed("{}"))["statusLine"]["command"]


def status_command(path):
    """The command of that settings file's status line, None without one, "" for what is no command's."""
    line = read(Path(path)).get("statusLine")
    return None if not line else str(line.get("command") or "") if isinstance(line, dict) else ""


def servers():
    """The tmux servers flowkit's sessions may be on, as `tmux -L` names them: the one this call reaches, None, then those the
    workspaces' launches go to."""
    found = [None]
    for each in backend.workspaces().values():
        sock, sep, _ = each["target"].partition("/")
        if sep and sock not in found:
            found.append(sock)
    return found if shutil.which("tmux") else []


@contextlib.contextmanager
def on_server(sock):
    """backend.TMUX asks that server meanwhile."""
    key, before = "FLOWKIT_TMUX_SOCKET", os.environ.get("FLOWKIT_TMUX_SOCKET")
    if sock:
        os.environ[key] = sock
    try:
        yield backend.TMUX
    finally:
        if before is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = before


def coming(record):
    """Whether a place's entry in the sessions file is a launch at work there: its launcher runs, or has just typed it."""
    return bool(record.get("name")) and (backend.claimed(record, False) and backend.alive(record.get("by"))
                                         or time.time() - (record.get("born") or 0) < backend.STARTING)


def starts(state):
    """What would start a session later and what is starting one now: {key: (its item, what drops it, None where that can only be
    waited for)}. A launch is found by its marker, by its claim on a place and by the watch that makes it: once by its name."""
    import capacity
    import watch
    found = {}

    def add(key, name, path, today, text, drop=None):
        there = found.get(key)
        if there and there[0]["path"]:
            return
        found[key] = leaving(name or None, "start", path or None, today, text=text if state != "yours" else "theirs",
                             why="yours" if state == "yours" else None), drop

    def dropped(entry):
        code, said = capacity.drop(None, str(entry["id"]), {"sessionId": None, "name": ""})
        return "" if code in (0, 2) else said  # 2: it left the queue first

    for mark in capacity.markers():
        if mark["alive"]:
            add(mark.get("name") or mark["pid"], mark.get("name"), mark.get("tree"), "starting", "starting")
    entries = backend.kept()
    for place in entries["places"].values():
        again = place.get("restart")  # its session is ended and comes back: closed then, where flowkit had started it
        if coming(place) and (not again or place.get("launched") or (entries["sessions"].get(again) or {}).get("launched")):
            add(place["name"], place["name"], None, "starting", "starting")
    for entry in [*capacity.entries(), *(e for e in capacity.entries(True) if not backend.alive(e["flight"].get("pid")))]:
        prompt = f" Its prompt stays: {entry['prompt']}" if entry.get("prompt") else ""
        add(entry.get("name") or entry["id"], entry.get("name"), entry.get("tree"), "queued",
            f"It waits for its turn, and does not start any more.{prompt}", lambda entry=entry: dropped(entry))
    for arm in watch.arms():
        launches = watch.launching(arm) or arm["state"] == "closing" and watch.wrapped(arm)
        at_work = (arm["state"] == "closing" or watch.launching(arm)) and watch.held(arm)
        if launches and at_work:
            name = arm["fix"]["name"] if watch.launching(arm) else arm["on_green"]["name"]
            add(name, name, arm["tree"], "starting", "starting")
            continue
        start = watch.discarded(arm)
        request = {"gitlab-mr": "merge", "github-pr": "pull"}.get(arm["kind"])
        add(("watch", arm["name"]), arm["name"], arm["tree"], "watching",
            f"flowkit stops looking at {arm.get('url') or arm.get('says') or arm['name']}" + (f", and {start} does not start." if start else ".")
            + (f" The {request} request stays as it is, an auto-merge too." if request else ""),
            None if at_work else lambda arm=arm: "" if watch.let_go(arm, watch.now()) else "it kept changing")
    return found


def sessions(state):
    """The sessions that run: {key: (their item, what ends it, None for one that stays)}, the ones flowkit started in the process
    they run in still. One at the question Claude Code asks at its start (whether the folder is trusted) is in no list: it is found
    in its pane, in a tab flowkit opened. Where Claude Code does not say what runs, one item stands for all of them."""
    try:
        rows = [row for row in backend.agents() if row.get("sessionId") and row.get("pid")]
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        if not (shutil.which("claude") or handoff.sessions()):
            return {}
        return {"sessions": (leaving("sessions", "session", None, "unknown", why="yours" if state == "yours" else None, change="close"), None)}
    entries, found = backend.kept(), {}
    claims = [place for place in entries["places"].values() if coming(place)]
    launching, restarting = {place.get("name") for place in claims}, {place.get("restart") for place in claims}
    for row in rows:
        entry, today = entries["sessions"].get(row["sessionId"]) or {}, backend.mode(row)
        # listed before its start hook filed it, or filed it anew after flowkit's restart: the launch's, among the starts
        if not entry and row.get("name") in launching or (
                row["sessionId"] in restarting and entry.get("launched") and entry.get("pid") != row["pid"]):
            continue
        # a background session is taken up again under another process by flowkit itself, one in a terminal by its user
        ours = state != "yours" and entry.get("launched") and (row.get("kind") == "background" or entry.get("pid") == row["pid"])
        text = "theirs" if state == "yours" else today if ours else "hand"
        found[row["sessionId"]] = leaving(row.get("name") or None, "session", row.get("cwd") or None, today, text=text, change="close",
                                          why=None if ours else "yours", session=row["sessionId"]), row if ours else None
    for sock in servers() if state != "yours" else []:
        with on_server(sock) as tmux, contextlib.suppress(OSError, subprocess.SubprocessError):
            find = tmux.finder()
            held = {place.id for place in map(find, (row["pid"] for row in rows)) if place}
            for pane in tmux.places():
                record = entries["places"].get(f"{tmux.name} {pane['id']}") or {}
                # no record: no launch of this config folder's is in the pane, and another folder's session may be, which is in no list here
                if pane["id"] in held or not record or coming(record) or not re.match(r"\d+\.\d+\.\d+", pane["cmd"]) \
                        or not any(tmux.marked(pane["id"])):
                    continue
                at = backend.tmux("display-message", "-p", "-t", pane["id"], "#{pane_current_path}").stdout.strip()
                found[sock, pane["id"]] = leaving(record.get("name"), "session", at or None, "waiting", change="close"), {"pane": (sock, pane["id"])}
    return found


def closers(row):
    """What closes the place flowkit opened for a session, [] for one in a place of the person's own."""
    def closing(sock, pane):
        with on_server(sock) as tmux:
            tmux.close(pane)

    if "pane" in row:
        return [lambda: closing(*row["pane"])]
    if row.get("kind") == "background":
        return []
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        at = backend.terminal()
        place = at.locate(pid=row["pid"]) if isinstance(at, backend.Driver) else None
        if place:
            return [lambda: at.close(place)]
    for sock in servers():
        with on_server(sock) as tmux, contextlib.suppress(OSError, subprocess.SubprocessError):
            place = tmux.locate(pid=row["pid"])
            if place and any(tmux.marked(place)):
                return [lambda: closing(sock, place.id)]
    return []


def end(rows):
    """Ends those sessions, ten seconds for all of them together, then closes their places, which ends one that is still there."""
    def left(seconds):
        until = time.monotonic() + seconds * PACE
        while any(backend.alive(row["pid"]) for row in rows if "pid" in row) and time.monotonic() < until:
            time.sleep(0.1 * PACE)

    close = [each for row in rows for each in closers(row)]
    for row in rows:
        with contextlib.suppress(OSError):
            if row.get("kind") == "background":
                claude(handoff.CLAUDE, "stop", str(row.get("id") or row["sessionId"]))
            elif "pid" in row:
                os.kill(row["pid"], signal.SIGTERM)
    left(ENDING)
    for each in close:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            each()
    if close:
        left(2)


def call_off():
    """flowkit's waiters go, which take a session up again after a usage limit, an error or the restart somebody asked for: each
    looks for its record, and ends without it. The locks make their folders, so only where one is there."""
    if handoff.RETRY.is_dir():
        with handoff.retry_lock():
            for path in handoff.RETRY.glob("*.json"):
                path.unlink(missing_ok=True)
    jobs = [path.stem for path in handoff.RESTARTS.glob("*.json") if not path.name.endswith(".asked.json")]
    if jobs:
        restart = _beside("restart")
        for sid in jobs:
            restart.call_off(sid)


def wind_down(look, say):
    """Nothing is left that starts a session, and the sessions flowkit started end. Both are looked for until a look finds nothing
    new, since a session at work can queue another one and one that is being launched comes up meanwhile; what is found so joins
    the list. Then each item says what became of it."""
    import watch
    tries, patience, why = {}, {}, {}
    for _ in range(LOOKS):
        poller = watch.arms() and watch.poller()
        if poller:
            watch.end_poller(poller)
        call_off()
        begun, running, acted = starts(look["state"]), sessions(look["state"]), False
        for listed, found in ((look["starts"], begun), (look["sessions"], running)):
            for key, (item, _) in found.items():
                listed.setdefault(key, item)
        for key, (item, drop) in begun.items():
            if drop and tries.get(key, 0) < 3:
                tries[key], acted, why[key] = tries.get(key, 0) + 1, True, tried(drop)
        ends = {(key, row.get("pid")): row for key, (_, row) in running.items() if row and (key, row.get("pid")) not in tries}
        if ends:
            acted = True
            tries.update(dict.fromkeys(ends, 1))
            end(list(ends.values()))
        if acted:
            continue
        for key, (_, drop) in begun.items():
            if not drop:
                patience.setdefault(key, time.monotonic() + COMING * PACE)
        waits = {key for key, until in patience.items() if key in begun and time.monotonic() < until}
        if not waits:
            break
        while waits and time.monotonic() < max(patience[key] for key in waits):
            time.sleep(0.5 * PACE)
            now = starts(look["state"])
            waits = {key for key in waits if key in now and not now[key][1]}
    for listed, left, still in ((look["starts"], starts(look["state"]), "it is still being launched"),
                                (look["sessions"], sessions(look["state"]), f"it did not end within {ENDING} seconds")):
        for key, item in listed.items():
            if item["change"]:
                there = left.get(key, (None,))[0]
                item.update(before=item["today"], today=there and there["today"], done=not there, error=there and (
                    "`claude agents` did not answer" if key == "sessions" else why.get(key) or still))
                say(f"{item['name']}: " + (item["error"] or ("closed" if item["kind"] == "session" else "dropped")))


def drop_lines(names, whole):
    """handoff.conf without these lines, all in one step; without NOTE too, once none of flowkit's is left (`whole`). A file with
    nothing left in it goes, and a link to one stays."""
    file = handoff.SETTINGS_FILE
    there = file.read_text(encoding="utf-8", errors="surrogateescape").splitlines() if file.is_file() else []
    lines = [line for line in there if line.partition("=")[0].strip() not in names and not (whole and line == NOTE)]
    if lines == there:
        return
    if any(line.strip() for line in lines) or file.is_symlink():
        handoff.in_one_step(file, "".join(f"{line}\n" for line in lines).encode("utf-8", "surrogateescape"))
    else:
        file.unlink()


def drop_status_line(path):
    settings = json.loads(Path(path).read_text())
    del settings["statusLine"]
    handoff.in_one_step(path, (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode())


def drop_script():
    """The status line's script goes with the line, unless a settings file still names it."""
    homes = {handoff.CLAUDE, handoff.HOME / ".claude", *handoff.HOME.glob(".claude-*")}
    for path in (home / name for home in homes for name in ("settings.json", "settings.local.json")):
        with contextlib.suppress(OSError):
            if "flowkit/statusline.py" in path.read_text(errors="replace"):
                return
    handoff.STATUSLINE.unlink(missing_ok=True)


def drop_commands():
    with contextlib.redirect_stdout(sys.stderr):
        handoff.setup_remove(False)


def uninstall(item):
    code, out, err = claude(Path(item["path"]), "plugin", "uninstall", f"{item['name']}@flowkit", "--scope", "user", "--json")
    return said(code, out, err) if code != 0 else ""


def removal():
    """What taking flowkit out comes to, as things are now: each part of the list, and `items`, the whole of it."""
    record = taken_up(recorded())
    state = whose(record, folders())
    first, rest = belongings(record, state)
    look = {"state": state, "record": record, "timer": first, "rest": rest,
            **{name: {key: item for key, (item, _) in find(state).items()} for name, find in (("starts", starts), ("sessions", sessions))}}
    look["items"] = everything(look)
    return look


def everything(look):
    return [*look["timer"], *look["starts"].values(), *look["sessions"].values(), *look["rest"]]


def remove(say):
    """Takes out what removal() lists, in its order, and answers with the same list as it is afterwards: (result, exit code, text, the
    list). The record says from the first step on that it is under way, and each change leaves it once its thing is gone: what a
    call that broke off left is known by it, to this command and to a setup."""
    look = removal()
    record, rest = look["record"], look["rest"]
    goes = [item for item in look["items"] if item["change"]]
    if goes and record["person"]:
        keep({**record, "removing": True})

    def out(items, work, *args):
        """Things that go in one step, each then told by what stands there."""
        why = tried(work, *args) if items else ""
        for item in items:
            left = standing(item["name"], item["path"])
            item.update(before=item["today"], today=left and item["today"], done=not left, error=(why or "it is still there afterwards") if left else None)
            say(f"{item['name']}: {item['error'] or 'removed'}")
            if not left:
                record["changes"] = [c for c in record["changes"] if (c["name"], c["path"]) != (item["name"], item["path"])]
        if items and record["person"]:
            keep({**record, "removing": True})

    def of(*names):
        return [item for item in rest if item["change"] and item["name"] in names]

    if goes:
        out([item for item in look["timer"] if item["change"]], handoff.timer_out)
        if look["state"] != "yours":
            import capacity
            capacity.end_run()  # flowkit's own way back after a restart of the computer: nobody more is taken up
            wind_down(look, say)
            backend.RUNNING.unlink(missing_ok=True)  # else the sessions this has closed are the ones a setup offers to bring back
            capacity.lines_path().unlink(missing_ok=True)
        out(of("away"), lambda: (handoff.clear_away("flowkit-start setup remove"), handoff.AWAKE.unlink(missing_ok=True)) and "")
        lines = [item for item in rest if item["change"] and item["path"] == str(handoff.SETTINGS_FILE)]
        last = [item for item in lines if item["name"] in LAST]
        out([item for item in lines if item not in last], drop_lines, {item["name"] for item in lines if item not in last}, not last)
        for item in of("models", "slots"):
            out([item], Path(item["path"]).unlink, True)
        for item in of("statusline"):
            out([item], drop_status_line, item["path"])
        if any(item["done"] is False for item in look["timer"]):
            out(of("commands", "tmux-kit"), lambda: "the timer runs them, and it is still there")
        else:
            out(of("commands", "tmux-kit"), drop_commands)
        for item in rest:
            if item["change"] and item["kind"] == "plugin":
                out([item], uninstall, item)
        look["items"] = everything(look)
        if any(item["done"] is False for item in look["items"]):
            out(last, lambda: "it stays as long as something else of flowkit's does")
        else:
            out(last, drop_lines, {item["name"] for item in last}, True)
            if look["state"] != "yours":  # flowkit's orders for a coordinator: its own file, which a coordinator of a flowkit that stays runs on
                tried(handoff.OWN_ORDERS.unlink, True)
            if record["person"] == "new":  # what no line of the list names: its script, and its note over lines that are the person's by now
                tried(drop_script)
                tried(drop_lines, (), True)
    failed = [item for item in look["items"] if item["done"] is False]
    kept = {(item["name"], item["path"]) for item in failed}
    if record["person"] and (goes or record["changes"] or recorded().get("removing")):
        keep({"version": 1, "person": record["person"], "changes": [c for c in record["changes"] if (c["name"], c["path"]) in kept]})
    if not goes:
        return "unchanged", 0, None, look
    if not failed:
        return "removed", 0, None, look
    names = ", ".join(item["name"] or "a session" for item in failed)
    every = sum(bool(item["change"]) for item in look["items"])
    return "partly", 1, f"not done: {names} ({len(failed)} of {every}); each says why, and the same call tries them again", look


def answer(result, code, refused=None, text=None, look=None):
    """The answer printed as one JSON object, and its exit code."""
    known = {} if look is None else {
        "state": look["state"], "folder": str(handoff.CLAUDE), "items": look["items"], "record": str(RECORD)}
    if look and "plan" in look:  # a setup's: of what is taken out they say nothing
        known.update(chainEnd=look["chainEnd"], plan=look["plan"],
                     lines={key: "off" if backend.off(key) else "on" for key in ("git_push", "remote_control")})
    print(json.dumps({**dict.fromkeys(KEYS), **known, "result": result, "exit": code, "refused": refused, "text": text, "version": VERSION}),
          flush=True)
    return code


def command(args, say):
    """`flowkit-start setup <args>`: the answer, whatever happens, and the exit code."""
    def refuse(code, word, text):
        say(text)
        return answer("refused", code, word, text)

    asked = args[2] if len(args) == 3 and args[1] == "--chain-end" else None
    out = args[:1] == ["remove"]
    if args not in (["remove"], ["remove", "--dry-run"]) and (
            args[:1] not in (["report"], ["apply"]) or len(args) != 1 and asked not in handoff.CHAIN_ENDS):
        return refuse(2, "usage", USAGE)
    if args == ["remove"] and handoff.in_session():
        return refuse(17, "inside", "flowkit is not taken out from inside a Claude Code session: this ends the sessions flowkit started, "
                      "so the press is the person's; /handoff:setup remove takes the timer and the commands away there")
    if args[0] == "apply" and handoff.in_session():
        return refuse(17, "inside", "flowkit is not set up from inside a Claude Code session: these are the person's settings, "
                      "so the press is theirs; /handoff:setup asks for each of them there")
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # capacity.py and watch.py
    try:
        if args == ["remove", "--dry-run"]:
            return answer("dry-run", 0, look=removal())
        look = None if out else survey(asked)
        if not out and asked and look["settled"] and asked != look["chainEnd"]:
            return refuse(2, "settled", f"what a finished task leaves behind is settled here, as {look['chainEnd']}: "
                          + (f"`handoff.py conf git_push on` and `handoff.py conf chain_end {asked}` change it" if asked != "branch"
                             else "`handoff.py conf git_push off` changes it"))
        if args[0] == "report":
            return answer("report", 0, look=look)
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        with LOCK.open("a") as held:
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return refuse(1, "lock", "another setup is under way: nothing is done twice")
            result, code, text, look = remove(say) if out else apply(asked, look["plan"], say)
        return answer(result, code, None, text, look)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
        return refuse(1, "failed", f"the {'removal' if out else 'setup'} broke off: {type(e).__name__}: {e}")
