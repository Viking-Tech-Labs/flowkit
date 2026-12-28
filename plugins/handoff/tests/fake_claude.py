"""Claude Code as the setup's tests need it (test_setup.py): who is signed in, and its plugins, kept in the files the real one
keeps them in. Run as the test's `claude`, it writes a line per call to claude.calls: the config folder it was named, then the
words. `fail.json` names what goes wrong: {"<plugin>", "marketplace" or "agents": <what it says>}, null for one that says it went
well and did nothing. The sessions that run are those of agents.json whose process does."""
import json
import os
import signal
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]  # the repository's plugins folder
SOURCES = {"handoff": ("bin", "scripts", "shims", "tmux"), "ladder": ("scripts",)}  # what a test runs of an installed plugin


def read(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def put(folder, name, version, scope="user"):
    """The plugin, installed in that config folder."""
    root = folder / "plugins" / "cache" / "flowkit" / name / version
    write(root / ".claude-plugin" / "plugin.json", {"name": name, "version": version})
    for part in SOURCES.get(name, ()):
        if not (root / part).exists():
            (root / part).symlink_to(REPO / name / part)
    listed = read(folder / "plugins" / "installed_plugins.json") or {"version": 2, "plugins": {}}
    rest = [each for each in listed["plugins"].get(f"{name}@flowkit", []) if each["scope"] != scope]
    listed["plugins"][f"{name}@flowkit"] = [*rest, {"scope": scope, "installPath": str(root), "version": version}]
    write(folder / "plugins" / "installed_plugins.json", listed)


def catalog(folder, versions, asked=None):
    """flowkit's marketplace as that config folder has it, last asked for `asked` seconds ago (None: just now)."""
    at = folder / "plugins" / "marketplaces" / "flowkit"
    write(at / ".claude-plugin" / "marketplace.json", {"name": "flowkit", "plugins": [
        {"name": name, "source": f"./plugins/{name}"} for name in versions]})
    for name, version in versions.items():
        write(at / "plugins" / name / ".claude-plugin" / "plugin.json", {"name": name, "version": version})
    known = read(folder / "plugins" / "known_marketplaces.json")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - (asked or 0)))
    write(folder / "plugins" / "known_marketplaces.json", {**known, "flowkit": {"installLocation": str(at), "lastUpdated": stamp}})


def runs(row):
    try:
        os.kill(row["pid"], 0)
    except (KeyError, OSError):
        return False
    return True


def main(tmp, args):
    folder = Path(os.environ.get("CLAUDE_CONFIG_DIR") or tmp / ".claude")
    with open(tmp / "claude.calls", "a") as calls:
        calls.write(json.dumps([os.environ.get("CLAUDE_CONFIG_DIR"), *args]) + "\n")
    fail = read(tmp / "fail.json")
    if args[:2] == ["auth", "status"]:
        who = read(tmp / "auth.json")
        print(json.dumps(who, indent=2))
        return 0 if who["loggedIn"] else 1
    if args[:2] == ["agents", "--json"] and args[2:] in ([], ["--all"]):
        if "agents" in fail:
            print(fail["agents"], file=sys.stderr)
            return 1
        print(json.dumps([row for row in read(tmp / "agents.json") or [] if runs(row) or args[2:]]))
        return 0
    if args[:1] == ["stop"]:
        os.kill(next(row["pid"] for row in read(tmp / "agents.json") if row.get("id") == args[1]), signal.SIGKILL)
        return 0
    if args[:3] == ["plugin", "marketplace", "update"]:
        if "marketplace" in fail:
            print("Updating marketplace: flowkit...\n✘ Failed to update marketplace(s): " + fail["marketplace"], file=sys.stderr)
            return 1
        catalog(folder, read(tmp / "published.json"))
        print("✔ Successfully updated marketplace: flowkit")
        return 0
    if args[:1] == ["plugin"] and args[1] in ("install", "update", "uninstall") and args[3:] == ["--scope", "user", "--json"]:
        name = args[2].partition("@")[0]
        if name in fail and fail[name] is None:
            print(json.dumps({"command": args[1], "outcome": "ok", "plugin": args[2]}))
            return 0
        if name in fail:
            print(json.dumps({"command": args[1], "outcome": "failed", "plugin": args[2], "message": fail[name]}))
            print(f"✘ Failed to {args[1]} plugin: {fail[name]}", file=sys.stderr)
            return 1
        if args[1] == "uninstall":
            listed, settings = read(folder / "plugins" / "installed_plugins.json"), read(folder / "settings.json")
            if not [e for e in listed["plugins"].pop(args[2], []) if e["scope"] == "user"]:
                print(json.dumps({"command": args[1], "outcome": "failed", "plugin": args[2], "message": "not found in installed plugins"}))
                return 1
            settings.get("enabledPlugins", {}).pop(args[2], None)
            write(folder / "plugins" / "installed_plugins.json", listed)
            write(folder / "settings.json", settings)
            print(json.dumps({"command": args[1], "outcome": "ok", "plugin": args[2]}))
            return 0
        there = folder / "plugins" / "marketplaces" / "flowkit" / "plugins" / name / ".claude-plugin" / "plugin.json"
        put(folder, name, read(there)["version"])
        if args[1] == "install":
            settings = read(folder / "settings.json")
            settings.setdefault("enabledPlugins", {})[args[2]] = True
            write(folder / "settings.json", settings)
        print(json.dumps({"command": args[1], "outcome": "ok", "plugin": args[2]}))
        return 0
    print(f"no such call here: {args}", file=sys.stderr)
    return 64
