"""`flowkit-start setup`: what setting flowkit up would change on this computer, and having it done, one call each. handoff.py's
start() runs it; docs/extending.md, "`flowkit-start setup`", has the answer as a program reads it.

survey() looks and changes nothing: an item for each plugin, setting and part, with what is there and what the setup would do
about it. apply() does that, each thing through the writer flowkit has for it, and looks again: what an item says afterwards is
what stands there, not what was meant to.

No value of a person's is changed. For a new person each setting is written once: the record (RECORD) keeps what was written and
what was there before, so that one they changed or took out since is not written again, and so that all of it can be taken back
key by key. What is still as it was written follows a change of plan. Somebody who set flowkit up by hand, or has worked with it,
gets no setting written at all. The plugins, the commands and the timer are flowkit's own: what is missing is added, what is old
is brought up to date."""
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import shutil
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
USAGE = "called wrongly: flowkit-start setup report|apply [--chain-end branch|draft-mr|mr-ready|merge] (flowkit-start --help)"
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
    known = {"statusline": status_line, "commands": lambda: commands(None), "timer": timer}.get(name)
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


def status_line():
    try:
        line = json.loads(handoff.settings_text() or "{}").get("statusLine")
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
    except (OSError, ValueError):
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
    there, wanted = str(capacity.load_config()["slots"]) if file.is_file() else None, "1" if who["name"] == "pro" else number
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
    for folder in folders():  # what a version is measured by comes first
        if installed(folder) and catalog(folder)[2] >= LOOKED:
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


def answer(result, code, refused=None, text=None, look=None):
    """The answer printed as one JSON object, and its exit code."""
    known = {} if look is None else {
        "state": look["state"], "folder": str(handoff.CLAUDE), "chainEnd": look["chainEnd"], "plan": look["plan"],
        "lines": {key: "off" if backend.off(key) else "on" for key in ("git_push", "remote_control")}, "items": look["items"],
        "record": str(RECORD)}
    print(json.dumps({**dict.fromkeys(KEYS), **known, "result": result, "exit": code, "refused": refused, "text": text, "version": VERSION}),
          flush=True)
    return code


def command(args, say):
    """`flowkit-start setup <args>`: the answer, whatever happens, and the exit code."""
    def refuse(code, word, text):
        say(text)
        return answer("refused", code, word, text)

    asked = args[2] if len(args) == 3 and args[1] == "--chain-end" else None
    if args[:1] not in (["report"], ["apply"]) or len(args) != 1 and asked not in handoff.CHAIN_ENDS:
        return refuse(2, "usage", USAGE)
    if args[0] == "apply" and handoff.in_session():
        return refuse(17, "inside", "flowkit is not set up from inside a Claude Code session: these are the person's settings, "
                      "so the press is theirs; /handoff:setup asks for each of them there")
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # capacity.py
    try:
        look = survey(asked)
        if asked and look["settled"] and asked != look["chainEnd"]:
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
            result, code, text, look = apply(asked, look["plan"], say)
        return answer(result, code, None, text, look)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
        return refuse(1, "failed", f"the setup broke off: {type(e).__name__}: {e}")
