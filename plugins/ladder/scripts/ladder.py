#!/usr/bin/env python3
"""The fixed ladder: a kind -> model/effort table in ~/.config/flowkit/ladder.md, the file a
handoff close reads to pick the next session's model and effort. The skills call this with
plain arguments; nothing here asks. A ladder.md this script did not write is never changed.

  ladder.py show                              the file, whether this plugin wrote it, the table
  ladder.py plan                              the user's plan (claude auth status) and its defaults
  ladder.py diff|write [--reset] [kind=model/effort ...] [max=on|off|except-opus]
                                              the change as a diff, or write it; the base is the
                                              table there, or the plan's defaults (--reset, or
                                              no table yet)
  ladder.py gate                              PreToolUse hook on Bash: a max launch asks, while
                                              max is on; with `except opus`, one whose every
                                              launch names an Opus model passes (stdin: the
                                              hook input)
"""
import difflib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
AWAY = CLAUDE / "away"
AWAY_HOURS = 12
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "flowkit"
LADDER = CONFIG / "ladder.md"
MARKER = "<!-- flowkit-ladder -->"

KINDS = ["planning", "investigation", "implementation", "review", "docs", "config", "coordinator"]  # the last: a coordinator's own row
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
DEFAULTS = {
    "full": {
        "planning": "opus/xhigh",
        "investigation": "opus/high",
        "implementation": "opus/medium",
        "review": "opus/high",
        "docs": "sonnet/high",
        "config": "sonnet/high",
    },
    "light": {
        "planning": "opus/high",
        "investigation": "sonnet/xhigh",
        "implementation": "sonnet/high",
        "review": "sonnet/xhigh",
        "docs": "sonnet/high",
        "config": "sonnet/high",
        "coordinator": "sonnet/high",  # without the row a coordinator runs on planning's, as with the full table
    },
}
FULL_PLANS = {"max", "team", "enterprise"}

# A launch: flowkit-spawn, flowkit-start, flowkit-session restart, or `claude` as a command word (not ~/.claude/ paths,
# claude-* tools, or a backtick code span in prose); at effort max by flag or environment, or by
# the rung flowkit-start is told the person said yes to (--confirm <model>/max).
LAUNCH = re.compile(r"flowkit-spawn|flowkit-start|flowkit-session[\"']?\s+restart|(^|[^\w.`-])claude(\s|$)")
MAX = re.compile(r"(--effort[= ]+|CLAUDE_CODE_EFFORT_LEVEL=|--confirm[= ]+[\"']?[\w.:\[\]-]*/)([\"']?)max([^\w-]|$)")
LAUNCHERS = {"claude", "flowkit-spawn", "flowkit-start", "flowkit-session"}
OPUS = re.compile(r"(^|[^a-z])opus([^a-z]|$)")  # claude-opus-5-5, opus[1m]; not opusplan
MODES = {"on": "on", "off": "off", "except-opus": "on except opus"}


def fail(msg, code=2):
    print(msg, file=sys.stderr)
    sys.exit(code)


def plan():
    """The subscriptionType `claude auth status` reports, or "unknown"."""
    try:
        out = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=20)
        return json.loads(out.stdout).get("subscriptionType") or "unknown"
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "unknown"


def defaults(name):
    return dict(DEFAULTS["full" if name in FULL_PLANS else "light"])


def read():
    """(text, managed, rows, mode) of the ladder file; rows and mode only from a managed one."""
    text = LADDER.read_text() if LADDER.is_file() else ""
    managed = text.startswith(MARKER)
    rows, mode = {}, "off"
    if managed:
        for kind, model, effort in re.findall(r"^\|\s*([a-z]+)\s*\|\s*(\S+)\s*\|\s*([a-z]+)\s*\|$", text, re.M):
            if kind in KINDS:
                rows[kind] = f"{model}/{effort}"
        mode = max_mode(text, managed)
    return text, managed, rows, mode


def render(rows, mode):
    table = "\n".join(f"| {k} | {rows[k].split('/')[0]} | {rows[k].split('/')[1]} |" for k in KINDS if k in rows)
    return f"""{MARKER}
# Ladder

A fixed table, written by the `ladder` plugin: the next session's model and effort by its kind. Nothing here moves on its own. Change it with
`/ladder:edit`; a hand edit that breaks the table is read as no row.

## Rung

Take the row of the next session's kind. Its Model and Effort go into the prompt as they are,
and the Why line reads `<kind> on the fixed ladder`. A kind with no row runs at the user's
defaults: leave Model, Effort and Why out.

| Kind | Model | Effort |
|---|---|---|
{table}

max: {mode}

## Close step

Nothing: this ladder logs nothing and moves nothing.
"""


def change(args):
    """The new file text for `diff`/`write`, from the current table or the plan's defaults."""
    text, managed, rows, mode = read()
    if text and not managed:
        fail(f"{LADDER} was not written by the ladder plugin: it stays as it is. "
             "Move it away first to use the fixed table.", 3)
    if "--reset" in args or not rows:
        rows = defaults(plan())
    for arg in (a for a in args if a != "--reset"):
        key, _, value = arg.partition("=")
        if key == "max" and value in MODES:
            mode = MODES[value]
        elif key in KINDS and re.fullmatch(r"[a-z0-9][a-z0-9.\-\[\]]*/[a-z]+", value) and value.split("/")[1] in EFFORTS:
            rows[key] = value
        else:
            fail(f"not a ladder setting: {arg} (kinds: {', '.join(KINDS)}; efforts: {', '.join(EFFORTS)}; max=on|off|except-opus)")
    if mode == "off" and any(v.endswith("/max") for v in rows.values()):
        fail("a row at effort max needs max=on or max=except-opus first")
    return text, render(rows, mode)


def away():
    """The away flag is set: from the moment it is written, the minutes before it takes effect
    included (handoff's `away` stamps its first line five minutes ahead, and an unattended close
    launches within them), until AWAY_HOURS after that stamp or the file's last re-stamp, whichever
    is later; a stamp that does not parse counts from the file's write."""
    try:
        stamp, mtime = AWAY.read_text().partition("\n")[0].strip(), AWAY.stat().st_mtime
    except OSError:
        return False
    try:
        at = datetime.strptime(stamp, "%Y-%m-%d %H:%M").timestamp()
    except ValueError:
        at = mtime
    return time.time() < max(at, mtime) + AWAY_HOURS * 3600


def max_mode(text=None, managed=None):
    """How the gate is armed: "on", "on except opus" or "off". The ladder file's `max: ...` line
    says so, in the plugin's table and in a ladder of the user's own alike; a `max:` line with any
    other value reads as on, so a misspelling never disarms it. Without the line the plugin's table
    means off (as every table written before the line existed), and a ladder of the user's own
    means on: a file that never heard of the line must not switch the gate off. No file: off."""
    if text is None:
        text, managed, _, _ = read()
    line = re.search(r"^max:[ \t]*(.*?)[ \t]*$", text, re.M)
    if line:
        return line[1] if line[1] in ("off", "on except opus") else "on"
    return "on" if text and not managed else "off"


def opus_launches(cmd):
    """Every launch at max in the command names an Opus model and nothing else. The command is
    read as shell words, split at ; & | ( ) and newlines, so a model named in a quoted prompt or
    another command never counts: per launch, `--model` (claude, flowkit-spawn, flowkit-session restart), the model of
    `--confirm <model>/` (flowkit-start), and an `ANTHROPIC_MODEL=` assignment in front of a
    direct `claude`. A command that cannot be read as words, or holds no launch at max, is not."""
    try:
        lex = shlex.shlex(cmd.replace("\n", ";"), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:
        return False
    segments, cur = [], []
    for w in words + [";"]:
        if w and set(w) <= set(lex.punctuation_chars) and set(w) & set(";&|()"):
            segments.append(cur)
            cur = []
        else:
            cur.append(w)
    found = False
    for seg in segments:
        at = next((i for i, w in enumerate(seg) if w.rsplit("/", 1)[-1] in LAUNCHERS
                   and (not w.endswith("flowkit-session") or seg[i + 1:i + 2] == ["restart"])), None)
        if at is None or not MAX.search(" ".join(seg)):
            continue
        found, launcher, models = True, seg[at].rsplit("/", 1)[-1], []
        for i, w in enumerate(seg):
            flag, eq, value = w.partition("=")
            value = value if eq else seg[i + 1] if i + 1 < len(seg) else ""
            if i < at and flag == "ANTHROPIC_MODEL" and eq and launcher == "claude":
                models.append(value)
            elif i > at and flag == "--model" and launcher != "flowkit-start":
                models.append(value)
            elif i > at and flag == "--confirm" and launcher == "flowkit-start":
                models.append(value.rpartition("/")[0])
        if not models or not all(OPUS.search(m.lower()) for m in models):
            return False
    return found


def gate():
    """Ask before a launch at effort max while max is on (max_mode); while the away flag is set, run
    it at xhigh instead. With `max: on except opus`, a command whose every max launch is an Opus one
    (opus_launches) passes as it is, away or not; any other asks or runs at xhigh as a whole.
    Everything else passes silently."""
    mode = max_mode()
    if mode == "off":
        return
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    cmd = (data.get("tool_input") or {}).get("command") or ""
    if not (LAUNCH.search(cmd) and MAX.search(cmd)) or mode == "on except opus" and opus_launches(cmd):
        return
    out = {"hookEventName": "PreToolUse"}
    if away():
        out.update(permissionDecision="allow",
                   permissionDecisionReason="You are away: the max launch runs at xhigh, (auto).",
                   updatedInput={**data["tool_input"], "command": MAX.sub(r"\1\2xhigh\3", cmd)})
    else:
        out.update(permissionDecision="ask",
                   permissionDecisionReason="Launches a Claude session at effort max, which needs your yes.")
    print(json.dumps({"hookSpecificOutput": out}))


def main(argv):
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "show" and not args:
        text, managed, rows, _ = read()
        print(f"ladder: {LADDER if text else 'none'}")
        print(f"managed: {'yes' if managed else 'no' if text else '-'}")
        for k in KINDS:
            if k in rows:
                print(f"{k}: {rows[k]}")
        if text:
            print(f"max: {max_mode()}")
    elif cmd == "plan" and not args:
        name = plan()
        print(f"plan: {name}")
        for k, v in defaults(name).items():
            print(f"{k}: {v}")
    elif cmd in ("diff", "write"):
        before, after = change(args)
        if cmd == "diff":
            diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                                str(LADDER), str(LADDER)))
            print(diff or "unchanged")
        elif before == after:
            print(f"{LADDER}: unchanged")
        else:
            CONFIG.mkdir(parents=True, exist_ok=True)
            LADDER.write_text(after)
            print(f"{LADDER}: written")
    elif cmd == "gate" and not args:
        gate()
    else:
        fail(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
