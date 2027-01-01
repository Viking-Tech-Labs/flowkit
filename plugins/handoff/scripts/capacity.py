#!/usr/bin/env python3
"""flowkit capacity: how many chains this machine runs at once, and who holds each named resource.

Slots are counted when asked, from `claude agents` and the story files, so nothing has to be given
back. Resources (a simulator, a dev-server port) are leased to a session id and go free with the
holder's recorded close, its death or half an hour idle. The numbers live in
`${XDG_CONFIG_HOME:-~/.config}/flowkit/capacity.conf`; with no file a machine runs 3 chains and
declares no resources. State lives under `${CLAUDE_CONFIG_DIR:-~/.claude}/capacity/`."""
import argparse
import contextlib
import difflib
import fcntl
import functools
import importlib.util
import json
import math
import os
import pwd
import re
import shlex
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULTS = {"slots": 3, "slice_minutes": 50, "coordinator_growth": 300_000, "stop_minutes": 20, "wait_minutes": 120}
STALL = 2 * 3600  # a story session idle this long with no close is shown as stalled and stops counting
IDLE = 30 * 60  # a holder not busy with its transcript untouched this long gives its resources back
ME = "me"  # the holder of the user's test hold
LAUNCH = "launch:"  # holder prefix of what an in-flight flowkit-spawn holds: launch:<its pid>
STOPPING = "stop"  # why the minute pass holds a resource (as launch:<its pid>) while its stop command runs
STOP_TIMEOUT = 60  # seconds a stop command gets before its process group is killed
STOP_TRIES = 5  # failed stops in one free spell, a pass apart, before the user is told
NO_RIG = 3  # prepare's exit code when no hold, no queued launch and no saved start serves the test
QUEUED = 11  # the gate's exit code when a launch is queued, which flowkit-spawn exits with
LOST = 12  # launched's exit code when a drained launch's entry is gone from the queue and nothing queued it again
ALREADY = 19  # the gate's exit code for a launch that waits in the queue already, which flowkit-spawn exits with
RESTART_AFTER = 20  # restart-check's exit code when something should end, or be done, before a restart (safe now is 0)
RESTART_UNKNOWN = 21  # restart-check's exit code when `claude agents` did not answer
RESTART_VERSION = 1  # restart-check --json's schema
LOST_AFTER = 10 * 60  # seconds a command, an agent or a workflow has run from which on its end is real work lost (restart-check's cost)
FORKS_BACK = 3600  # seconds before a shell's start that a subagent's call for it is looked for: a permission prompt may have waited
NAMED = 5  # the most sessions the cost's sentence names of one kind
LOGIN_SOON = 12 * 3600  # seconds before a login ends from which on restart-check says so
LOGIN_KEEP = 10 * 60  # seconds an answer about a login is kept
LOGIN_AGAIN = 60  # seconds one is that says it is out or soon out, or says nothing: a /login shows a minute later
LOGIN_WAIT = 5  # seconds `claude auth status` has to answer
HOLD_FIELDS = ("bootId", "os", "limit", "until", "readyAt", "why", "waits", "steps", "cost", "saved")  # what a restart hold with a
# limit (restart-hold on --minutes) has beside `at` and `by`
HOLD_KEEP = 60  # minutes launches stay held after its limit, without --keep
HOLD_WAITS = 60 * 60  # seconds a command, an agent, a workflow or a launch has run from which on it does not wait for it: nine of ten end within 50 minutes
HOLD_AGAIN = 60  # seconds between two of its looks while nobody's status changes, and between two saves for a session that no save has
NEXT_SLICE = "a slice's close starts the next one: hold launches first (flowkit-capacity restart-hold on)"
OLD_TIMER = "run /handoff:setup once and install its timer anew: with the one that runs now the sessions do not come back by themselves"
WORK = {"monitor": ("Monitor", "Monitors"), "bash": ("background command", "background commands"),
        "agent": ("background agent", "background agents"), "workflow": ("workflow", "workflows"), "cron": ("cron", "crons"),
        "wakeup": ("wakeup", "wakeups")}
RETRY = 5 * 60  # a drained launch that ended with no session is tried again this long after
RETRY_TRIES = 6  # failed tries of one queued launch before it leaves the queue and the user is told
HOLD_STALE = 2 * 3600  # a load hold this old is ignored, as flowkit-spawn ignores it
STATUS_VERSION = 3  # status.json's schema; the board reads it, plugins/board/tests/fixtures/capacity-status.ts shows it
SPAN_MAX = 12 * 3600  # a slice span longer than this is a parked chain, not a slice: left out of the medians
MIN_SPANS = 3  # a repo with fewer slice spans in the log than this is planned at slice_minutes
OVERDUE = 10 * 60  # a running slice already past its median is given this long yet
RESTORE_IDS = "FLOWKIT_RESTORE_IDS"  # `restore --beside`: the ids of the sessions restore_cmd is to bring back, a blank between two
OWN_MARK = "FLOWKIT_OWN_COMMAND"  # set for a command of the user's that flowkit runs: restart-check under it runs no restore_check
RESTORE_WAIT = 10  # seconds the restore check has before its process group goes
RESTORE_KEEP = 60  # seconds its answer is kept: a page that asks restart-check again and again runs it once a minute
RESTORE_LINES = 10  # the most lines of its output restart-check takes, each cut to RESTORE_WIDTH
RESTORE_WIDTH = 200
UPDATES = "/Library/Preferences/com.apple.SoftwareUpdate.plist"  # macOS's record of the updates that wait, which every user may read
REBOOT_REQUIRED = "/var/run/reboot-required"  # what Debian's and Ubuntu's package tools leave when an update waits for a restart
REASONS_VERSION = 1  # restart-reasons.json's schema; the board reads it, its tests/fixtures/restart-reasons.ts shows it
REASONS_EVERY = 10 * 60  # seconds between two looks of the tick's pass at whether a restart is needed
RUNNING_VERSION = 1  # running.json's schema; the board and backend.watches() read it, the board's tests/fixtures/running.ts shows it
WATCHES = ("monitor", "cron", "wakeup")  # background work that only waits for something: no work of the session's
GONE = 10 * 60  # seconds a session that left `running` stays in `gone`: a shutdown that ends it before the last pass loses none
RESTORE_HOURS = 24  # hours after a boot in which `restore` looks for the sessions that ran before it
RESTORE_RUN = 120  # seconds restore_cmd has before its process group goes
RESTORE_QUIET = 30  # seconds the wait for the sessions goes on with none new once the command is over
RESTORE_MOST = 120  # seconds that wait takes at most
RESTORE_LOOK = 3  # seconds between two looks; a session counts as back when listed at two in a row
PREPARED_RUN, PREPARED_QUIET, PREPARED_MOST = 300, 60, 300  # the three times of a run nobody pressed (restore_prepared()): at the login all is slower
LINES_VERSION = 1  # lines.json's schema: flowkit's own, no program of yours reads it
RESTORE_VERSION = 1  # restore.json's schema, and restore --json's; the board reads it, its tests/fixtures/restore.ts shows it
RESTORE_PARTLY = 22  # `restore`'s exit code when a session did not come back
RESTORE_REFUSED = 23  # `restore`'s exit code when it ran nothing: no command, one at work already, `claude agents` unknown
RESTORE_UNKNOWN = 24  # `restore`'s exit code when `claude agents` did not answer at the end
RESTORE_DECLINED = 25  # `restore`'s exit code when restore_cmd declined: it exited NOTHING_RESTORED
NOTHING_RESTORED = 75  # restore_cmd's exit code, on purpose only, for "nothing restored here" (EX_TEMPFAIL; 25 is
# ENOTTY, which a Perl `die` exits with when no terminal is attached)
BOOT_HOLD = 15 * 60  # seconds after a boot's first pass that launches wait at most for the sessions from before it (boot_hold)
# restore_cmd's environment, with every XDG_ and LC_ name and a PATH of its own: nothing else of the process that asks
RESTORE_ENV = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "TMUX_TMPDIR", "SSH_AUTH_SOCK", "TZ", "CLAUDE_CONFIG_DIR", "LANG")
PLUGIN_BIN = re.compile(r"/plugins/cache/.*/bin/*$")  # a plugin's own bin folder on a session's PATH (backend.cleaned's)
SHELL_CHILD = re.compile(r"/shell-snapshots/snapshot-")  # a shell Claude Code runs a Bash command or a Monitor in
TASK_OUTPUT = re.compile(r"/tasks/([^/]+)\.output\b")  # where a Bash command's shell writes, by its task id; a Monitor's writes to a pipe
UNPLAIN = re.compile(r"\\[0-7]{3}|\\M[-^].|[^A-Za-z0-9]")  # what a command's text and ps's line for its shell differ in: quotes,
# spaces, and the bytes ps writes as `\012` or `\M-b`
ITEM = re.compile(r"^(?P<name>[^=\s]+)=(?P<tree>.+?)(?::(?P<slices>\d+)(?::(?P<needs>[A-Za-z0-9._+,-]*)"
                  r"(?::(?P<kind>[A-Za-z0-9][A-Za-z0-9._-]*))?)?)?$")
TO_TEST = re.compile(r"\bto test\b", re.I)  # how a test-queue state said it waited on the user up to 0.34.0 (the report's old log)
STAGES = ("building", "running", "queued", "ready", "testing", "fixing", "passed", "merged", "dropped")  # a state's first word
FIRST_WORD = re.compile(r"^\s*([A-Za-z]+)")
YOURS = ("ready", "testing")  # the stages of a line that waits on the user, unless its gate merges on green
SINCE_FIELD = re.compile(r"^Since: ([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2})$")  # when a line's stage last changed (testq set writes it)
GATE = re.compile(r"^gate:\s*", re.I)  # how a test-queue line's gate field starts: what the item waits for before it merges
ON_GREEN = re.compile(r"merges on green", re.I)  # how a gate starts that waits on nobody; any other, or none, waits on the user
AFTER_MERGE = re.compile(r"\bafter (?:the )?(?:next )?(?:release|merge|deploy(?:ment)?)\b|\bQA on (?:develop|staging)\b",
                         re.I)  # a gate that waits past the merge
DEVICE = re.compile(r"device", re.I)  # anywhere in a gate: a device test
NEEDS = re.compile(r"(?:^|\s{2,})Needs:\s*(.*?)\s*(?=\s{2,}\S+:|$)", re.M)  # a prompt header's resources
LEFT = re.compile(r"(?:^|\s{2,})Left:\s*(\d+)", re.M)  # a prompt header's slices left after this one
KIND = re.compile(r"(?:^|\s{2,})Kind:\s*([A-Za-z0-9][A-Za-z0-9._-]*)", re.M)  # a prompt header's kind of work
FOR_TEST = re.compile(r"(?:^|[ \t]{2,})For-test:[ \t]*(.*?)[ \t]*$", re.M)  # the tests of the user's it serves, one a line, to its end
TEST_ARG = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]*)#[ \t]*([^#\s·][^·\r\n]*?)[ \t]*(?:·.*)?")  # <queue>#<item>; `·` parts a line's fields
READY_IN = re.compile(r"(?:^|[ \t]{2,})Ready-in:[ \t]*(\S*)", re.M)  # the minutes from a prompt's launch until what it holds is ready
STAGING = ("purpose", "serves", "phase", "readyAt", "readyUntil", "steps", "part", "askedAt", "keptAt", "unheard", "overAt")  # what a
# lease says of the tests its holder serves: the same on every lease of one session, as is its `estimate` (roughly), which stands without them too
READY_MINUTES = 60  # how long staged devices wait for the user's Start
ASK_BEFORE = 15 * 60  # how long before that ends they are asked, once; never before the wait's last quarter
UNHEARD = ("flowkit: no word from the user since {since}. What you staged for their test waits for their Start no longer: go on as your "
           "brief says; where it says nothing, stop what you started for it and give the devices back (`flowkit-capacity release`).")
RESULT_MAX = 200  # characters of the user's words a test line's state keeps, and of a part's
UNLISTED = "this session is not listed by `claude agents`; pass --session <id>"
SESSION_LINE = re.compile(r"^Session: ([0-9a-f-]{36})\b", re.M)  # a recorded close names its session
HEADING = re.compile(r"^## (.+?) · \d{4}-\d\d-\d\d", re.M)  # a close section, or the reporter's final report
PROMISED = re.compile(r"^Next: (?:spawned|started|watching) (.*)$", re.M)  # the sessions a close launched, the watches it registered
LAUNCHED = re.compile(r"^> launched (\S+)", re.M)  # flowkit-spawn's line for every story launch
HELD = "held back"  # how the why of a launch that held_back kept from starting begins: a reason that ends before the launch starts
LAUNCHED_BY = "FLOWKIT_LAUNCHED_BY"  # who launched a queued launch, for that line: what the drain hands its flowkit-spawn
LAUNCH_ABOUT = "FLOWKIT_LAUNCH_ABOUT"  # what a queued launch's task is for, for its `> about` line: the same
LAUNCH_ASKED = "FLOWKIT_LAUNCH_ASKED"  # who asked for a queued launch, for its `> asked` line: the same
COORDINATOR = re.compile(r"^Coordinator: (\S+)", re.M)  # a coordination board names its coordinator
COORD_NAME = re.compile(r"(?:^|-)coord(?:inator)?(?:-\d+)?$")  # coord-1, story-coord, story-coordinator
CONSOLE = re.compile(r"^(\S+) +console +(\w+ \w+ +\d+ \d+ \d+:\d+) +(?:- (\S+))?", re.M)  # a login at the screen, as `last -y` lists it on
# macOS: who, when it began, and its end: a time, `shutdown`, `crash` or none yet
SPAWN_TYPE = re.compile(r"^\s*spawn type = (\w+)", re.M)  # the class of a loaded job, as `launchctl print` tells it: `daemon` for Standard
SECTION = re.compile(r"^\[(.+)\]$")
RESOURCE = re.compile(r"^resource\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*(.*)$")
SETTING = re.compile(r"^([a-z_]+)\s*=\s*(\S+)$")
CHECK = re.compile(r"^check\s*=\s*(.+)$")  # a repo's own answer for the watches on its MRs (watch.py)
FORGE_CLI = re.compile(r"^(glab|gh)\s*=\s*(.+)$")  # the CLI the watch poller asks a forge through about a request no watch looks at
FORGE_HOSTS = re.compile(r"^forge_hosts\s*=\s*(.+)$")  # the hosts it asks so beside gitlab.com and github.com (watch.py, forge_tools)
RESTORE = re.compile(r"^\s*(restore_check|restore_cmd|save_cmd|reason_cmd)\s*=\s*(\S.*?)\s*$")  # the user's commands for tmux's save
# (restart-check's), for the sessions a restart stopped (`restore`'s), to save tmux now (save_tmux()) and for why a restart is
# needed (own_reasons()), each read raw: its `#` stays
ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[ -/]*[0-~])")  # a terminal's sequences:
# CSI (a colour, a cursor move), OSC to BEL or ST (a title, a link) and the other ESC ones (a charset)
AUDIT = re.compile(r"^audit\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*(.+)$")  # a resource's commands, for the audit hook
STOP = re.compile(r"^stop\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*(.+)$")  # the command that stops a resource left free
WEIGHT = re.compile(r"^weight\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*(\S+)$")  # the slots a chain of a kind counts
CAP = re.compile(r"^cap\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*(\S+)$")  # the most chains of a kind at once
GROUPS = ("watch", "first", "priority", "queue")  # the parts of the queue's line, in the order the drain takes them
PRIORITY = re.compile(r"^priority\s*=\s*(.+)$")  # a folder whose launches wait among the priority ones
UNMARKED = re.compile(r"^unmarked\s*=\s*([A-Za-z0-9][A-Za-z0-9._-]*)$")  # the kind a session with no `Kind:` counts as
IMPLIES = re.compile(r"^kind\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*([A-Za-z0-9][A-Za-z0-9._-]*)$")  # the kind a resource's holder counts as
LABEL = re.compile(r"^label\s+([A-Za-z0-9][A-Za-z0-9._-]*)\s*=\s*(.+)$")  # what status and the board call a resource
BRACKET = re.compile(r"\(([^()]*)\)")  # a resource line's first bracket: its first comma-separated part is its label without a label line
SINCE = re.compile(r"^(\d+(?:\.\d+)?)([dhm])$")  # report --since 7d, 36h, 90m
DAY = 24 * 3600
NIGHT_FROM, NIGHT_TO = 22, 8  # the report's night, local hours
IDLE_WITH_QUEUE = 10 * 60  # a startable launch left waiting longer than this is idle machine time
STATUS_ASK = re.compile(r"\b(status|what'?s going on|where are we|is (it|everything|anything) (stuck|done)|"
                        r"all done|what'?s left|anything (left|planned)|how far|progress)\b", re.I)


def config_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "flowkit" / "capacity.conf"


def number(text):
    """`3`, `300k`, `1.5m`; a ValueError for what no whole number holds (`inf`, `1e999`)."""
    scale = {"k": 1_000, "m": 1_000_000}.get(text[-1:].lower(), 1)
    try:
        return int(float(text[:-1] if scale > 1 else text) * scale)
    except OverflowError:
        raise ValueError(f"not a number: {text}") from None


def load_config(path=None):
    """Machine keys, a `weight` per kind of work, a `cap` on how many chains of a kind run at once,
    the kind an `unmarked` session counts as and the folders whose launches are `priority`, and a
    `[<repo path>]` section per repo with its own `slots`, its resources, the kind each one's
    holder counts as, the command that stops one left free (`stops`) and what to call one
    (`labels`), by name: names are machine-wide. A line that does not parse is skipped with one stderr line, so a typo never
    stops a launch."""
    cfg = {**DEFAULTS, "weights": {}, "caps": {}, "unmarked": "", "repos": {}, "stops": {}, "priority": [], "labels": {}}
    try:
        lines = (path or config_path()).read_text().splitlines()
    except OSError:
        return cfg
    section, unmarked, caps = None, None, {}
    for n, raw in enumerate(lines, 1):
        if m := RESTORE.match(raw):  # a command, whose `#` is no comment
            if section is not None:
                print(f"capacity.conf:{n}: {m.group(1)} belongs above the first [<repo path>] section", file=sys.stderr)
            else:
                cfg[m.group(1)] = m.group(2)
            continue
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if m := SECTION.match(line):
            key = os.path.realpath(os.path.expanduser(m.group(1).strip()))
            section = cfg["repos"].setdefault(key, {"resources": {}})
        elif m := RESOURCE.match(line):
            if section is None:
                print(f"capacity.conf:{n}: a resource belongs under a [<repo path>] section", file=sys.stderr)
            else:
                section["resources"][m.group(1)] = m.group(2).strip()
        elif m := AUDIT.match(line):
            try:
                pattern = re.compile(m.group(2).strip())
            except re.error as e:
                print(f"capacity.conf:{n}: not a pattern: {e}", file=sys.stderr)
                continue
            if section is None:
                print(f"capacity.conf:{n}: an audit line belongs under a [<repo path>] section", file=sys.stderr)
            else:
                section.setdefault("audit", {})[m.group(1)] = pattern
        elif m := STOP.match(line):
            if section is None:
                print(f"capacity.conf:{n}: a stop line belongs under a [<repo path>] section", file=sys.stderr)
            elif cfg["stops"].setdefault(m.group(1), m.group(2).strip()) != m.group(2).strip():
                print(f"capacity.conf:{n}: {m.group(1)} already has another stop line", file=sys.stderr)
        elif m := LABEL.match(line):
            if section is None:
                print(f"capacity.conf:{n}: a label line belongs under a [<repo path>] section", file=sys.stderr)
            else:
                cfg["labels"][m.group(1)] = m.group(2).strip()
        elif m := CHECK.match(line):
            if section is None:
                print(f"capacity.conf:{n}: a check belongs under a [<repo path>] section", file=sys.stderr)
            else:
                section["check"] = m.group(1).strip()
        elif m := FORGE_CLI.match(line):
            if section is not None:
                print(f"capacity.conf:{n}: {m.group(1)} belongs above the first [<repo path>] section", file=sys.stderr)
            else:
                cfg[m.group(1)] = os.path.expanduser(m.group(2).strip())
        elif m := FORGE_HOSTS.match(line):
            if section is not None:
                print(f"capacity.conf:{n}: forge_hosts belongs above the first [<repo path>] section", file=sys.stderr)
            else:
                cfg["forge_hosts"] = [host.lower() for host in re.split(r"[\s,]+", m.group(1)) if host]
        elif m := PRIORITY.match(line):
            if section is not None:
                print(f"capacity.conf:{n}: a priority line belongs above the first [<repo path>] section", file=sys.stderr)
            else:
                cfg["priority"].append(os.path.realpath(os.path.expanduser(m.group(1).strip())))
        elif m := WEIGHT.match(line):
            if section is not None:
                print(f"capacity.conf:{n}: a weight belongs above the first [<repo path>] section", file=sys.stderr)
                continue
            try:
                weight = number(m.group(2))
            except ValueError:
                weight = -1
            if weight < 0:
                print(f"capacity.conf:{n}: not a weight: {m.group(2)}", file=sys.stderr)
            else:
                cfg["weights"][m.group(1).lower()] = weight
        elif m := CAP.match(line):
            if section is not None:
                print(f"capacity.conf:{n}: a cap belongs above the first [<repo path>] section", file=sys.stderr)
                continue
            try:
                cap = number(m.group(2))
            except ValueError:
                cap = -1
            if cap < 1:  # a whole number, 1 or more: 0 would hold a launch of the kind for ever
                print(f"capacity.conf:{n}: not a cap: {m.group(2)}", file=sys.stderr)
            else:
                caps[m.group(1).lower()] = n, cap
        elif m := UNMARKED.match(line):
            if section is not None:
                print(f"capacity.conf:{n}: unmarked belongs above the first [<repo path>] section", file=sys.stderr)
            else:
                unmarked = n, m.group(1).lower()
        elif m := IMPLIES.match(line):
            if section is None:
                print(f"capacity.conf:{n}: a kind line belongs under a [<repo path>] section", file=sys.stderr)
            elif m.group(2).lower() not in cfg["weights"]:
                print(f"capacity.conf:{n}: no weight line for kind {m.group(2)}", file=sys.stderr)
            else:
                section.setdefault("kinds", {})[m.group(1)] = m.group(2).lower()
        elif (m := SETTING.match(line)) and (m.group(1) in DEFAULTS if section is None else m.group(1) in ("slots", "checkouts")):
            try:
                (cfg if section is None else section)[m.group(1)] = number(m.group(2))
            except ValueError:
                print(f"capacity.conf:{n}: not a number: {m.group(2)}", file=sys.stderr)
        else:
            print(f"capacity.conf:{n}: not understood: {line}", file=sys.stderr)
    if unmarked and unmarked[1] in cfg["weights"]:
        cfg["unmarked"] = unmarked[1]
    elif unmarked:
        print(f"capacity.conf:{unmarked[0]}: no weight line for kind {unmarked[1]}", file=sys.stderr)
    for kind, (n, cap) in caps.items():
        if kind in cfg["weights"]:
            cfg["caps"][kind] = cap
        else:
            print(f"capacity.conf:{n}: no weight line for kind {kind}", file=sys.stderr)
    for repo, section in cfg["repos"].items():
        if section.get("checkouts") == 1:
            section["checkout"] = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(repo)).lstrip("-._") + "-checkout"
            section["resources"].setdefault(section["checkout"], "the repository's one checkout")
    for repo, lim in limits(now()).items():
        section = cfg["repos"].setdefault(repo, {"resources": {}})
        section["slots"] = max(1, section.get("slots", cfg["slots"]) + lim["delta"])
    return cfg


_SEEN = None  # see(): what this process read before it asked for the lock, by reader and arguments


def kept(read):
    """Marks a reader of what no lock guards and what is slow to get: a scan of every story file, a
    git call, a walk over the transcripts. Once see() ran in this process, such a reader answers
    what it read the first time it was asked with those arguments: the same object every time, so
    a caller changes none of it."""
    @functools.wraps(read)
    def reader(*args):
        if _SEEN is None:
            return read(*args)
        key = (read.__name__, *(a.get("sessionId") if isinstance(a, dict) else str(a) for a in args))
        if key not in _SEEN:
            _SEEN[key] = read(*args)
        return _SEEN[key]
    return reader


@kept
def main_checkout(tree):
    """The main checkout of tree's repository (a worktree's too), realpath; tree itself outside git."""
    out = subprocess.run(["git", "-C", str(tree), "rev-parse", "--git-common-dir"],
                         capture_output=True, text=True)
    if out.returncode:
        return os.path.realpath(tree)
    return os.path.dirname(os.path.realpath(os.path.join(tree, out.stdout.strip())))


def starter(slots, repo, resources):
    """`init`: the capacity.conf `/handoff:setup` writes from the user's answers, as (exit code,
    lines to print). A file that exists is left as it is, and an answer that would not read back
    writes nothing."""
    path = config_path()
    if path.exists():
        return 0, [f"capacity.conf: {path} exists, left as it is"]
    if slots < 1:
        return 2, ["capacity init: --slots is a whole number, 1 or more"]
    lines = ["# flowkit capacity: how many chains this machine runs at once, and what a repo has only one of.",
             "# Every key: the handoff plugin's README, \"Capacity\".",
             f"slots = {slots}"]
    if resources:
        if not repo:
            return 2, ["capacity init: --resource needs --repo, the repository that has it"]
        lines += ["", f"[{main_checkout(repo)}]"]
        for item in resources:
            name, _, what = (x.strip() for x in item.partition("="))
            if not RESOURCE.match(f"resource {name} = x") or not what or "#" in what or "\n" in what:
                return 2, [f"capacity init: not `<name>=<what a session does with it>`: {item}"]
            lines.append(f"resource {name} = {what}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return 0, [f"capacity.conf: wrote {path}", *lines]


def repo_section(cfg, tree):
    """The `[<repo path>]` section tree's main checkout falls under, or None."""
    return cfg["repos"].get(main_checkout(tree))


def checkout(cfg, tree):
    """The resource every launch into tree takes without naming it: `<repo dir>-checkout`, when tree
    is the main checkout of a repository whose section says `checkouts = 1` (its sessions switch
    branches in the one checkout it has, so one works there at a time). Else None."""
    repo = main_checkout(tree)
    return (cfg["repos"].get(repo) or {}).get("checkout") if toplevel(tree) == repo else None


def declared(cfg):
    """Every resource name any repo declares: names are machine-wide."""
    return {name for section in cfg["repos"].values() for name in section["resources"]}


def implied(cfg, names):
    """The kinds the resources in names make their holder count as (`kind <resource> = <kind>`;
    names are machine-wide)."""
    return sorted({k for section in cfg["repos"].values() for n, k in section.get("kinds", {}).items() if n in names})


def kinds_of(cfg, kind="", names=()):
    """The kinds a chain of kind holding names is: its own (one with no `weight` line, or none, is
    the `unmarked` line's, "" without that line) and the kinds the resources in names imply."""
    return [kind if kind in (cfg.get("weights") or {}) else cfg.get("unmarked") or "", *implied(cfg, names)]


def label_of(cfg, name):
    """What to call a resource: its `label` line's words, else the first comma-separated part of
    the first bracket in its `resource` line's words (`(Pixel 8, USB)` is `Pixel 8`); None without."""
    if cfg["labels"].get(name):
        return cfg["labels"][name]
    words = next((s["resources"][name] for s in cfg["repos"].values() if name in s["resources"]), "")
    m = BRACKET.search(words)
    return m and m.group(1).split(",")[0].strip() or None


def weigh(cfg, kind="", names=()):
    """What a chain counts toward the slots, as (kind, weight): the heaviest of its kinds (kinds_of;
    the "" of an unmarked one counts 1). With no `weight` line every chain counts 1."""
    weights = cfg.get("weights") or {}
    return max(((k, weights.get(k, 1)) for k in kinds_of(cfg, kind, names)), key=lambda kw: kw[1])


def capped(cfg, found, kinds, tree, story, session=None):
    """Why one more chain of kinds, in tree for story, has no room under a kind's `cap`, or None: as
    many counted chains as the cap are of that kind already. Left out of that count is what it joins
    or follows: story's chain in tree, the chain of session (a continuation's closer, a session that
    takes a resource) and your test hold counted with one of those. When one of them is of the kind
    already, it adds no chain of that kind."""
    caps = cfg.get("caps") or {}
    counted = [c for c in found if c.get("state") != "stalled"]
    own = [c for c in counted if (c.get("tree"), c.get("story")) == (tree, story)
           or session and any(s.get("session") == session for s in c.get("sessions", ()))]
    own += [c for c in counted if c.get("state") == "hold" and any(o.get("with") == "yours" for o in own)]
    for kind in sorted(set(kinds) & set(caps)):
        if any(kind in c.get("kinds", ()) for c in own):
            continue
        used = [c for c in counted if kind in c.get("kinds", ()) and all(c is not o for o in own)]
        if len(used) >= caps[kind]:
            return (f"cap {kind} {len(used)}/{caps[kind]} "
                    f"({', '.join('yours' if c.get('state') == 'hold' else c.get('story') or '-' for c in used)})")
    return None


def cap_counts(cfg, found):
    """Per `cap` line, by kind: its cap, the counted chains of that kind (None while liveness is
    unknown) and their stories, your test hold as `yours`."""
    out = []
    for kind, cap in sorted((cfg.get("caps") or {}).items()):
        of = [c for c in found or [] if c["state"] != "stalled" and kind in c.get("kinds", ())]
        out.append({"kind": kind, "cap": cap, "used": None if found is None else len(of),
                    "chains": ["yours" if c["state"] == "hold" else c["story"] or "-" for c in of]})
    return out


def within(used, weight, allowed):
    """Whether weight more fits into allowed with used counted: within it, or alone, so a launch
    heavier than the whole budget still starts once nothing else counts."""
    return used + weight <= allowed or not used and allowed > 0


def claude_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def now():
    """The clock; FLOWKIT_CAPACITY_NOW (epoch seconds) stands in for it in tests."""
    return float(os.environ.get("FLOWKIT_CAPACITY_NOW") or time.time())


def snapshot():
    """`claude agents --json --all`, or None when the answer is unknown: the call failed, hung past
    FLOWKIT_CAPACITY_AGENTS_TIMEOUT (15 s) or came back in a shape this script does not know. Unknown
    is never read as "everyone is dead". Take it before the lock, never under it. A session that is being
    restarted (restarting()) and is not listed is there as a busy one, under the pid of the process that
    restarts it: it keeps its slot and what it holds."""
    away = restarting()  # and once more behind the list: a session may end while Claude Code lists them
    rows = listed_agents()
    if rows is None:
        return None
    live = {r["sessionId"] for r in rows if r.get("pid")}
    return rows + [{"pid": job["worker"]["pid"], "sessionId": sid, "name": job.get("name") or "", "cwd": job.get("folder") or "",
                    "kind": "interactive", "status": "busy", "startedAt": round((job.get("ended") or now()) * 1000)}
                   for sid, job in {job["session"]: job for job in [*away, *restarting()]}.items() if sid not in live]


def listed_agents():
    """The rows of `claude agents --json --all`, None where the answer is unknown (snapshot())."""
    timeout = float(os.environ.get("FLOWKIT_CAPACITY_AGENTS_TIMEOUT") or 15)
    try:
        proc = subprocess.Popen(["claude", "agents", "--json", "--all"], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    except OSError:
        return None
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return None
    try:
        rows = json.loads(out) if proc.returncode == 0 else None
    except ValueError:
        return None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("sessionId"), str)
                                             for r in rows):
        return None
    return rows


def see(rows):
    """Reads, before the lock is asked for and never under it, what its holder needs and no lock
    guards: the story files, every live session's last touch and, by working a status snapshot out
    once, the boards and the tree and repository of each counted session and queued launch. The
    readers marked `kept` answer from that for the rest of this process, so all of it is as old as
    the snapshot; a large story file, a slow disk or a process the system throttles then spends
    its time here, where nobody waits for it."""
    global _SEEN
    _SEEN = {}
    stories()
    for row in rows or []:
        if row.get("pid"):
            last_touch(row)
    status_data(rows, now())


def liveness(rows, sid):
    """live, dead or unknown."""
    if rows is None:
        return "unknown"
    return "live" if any(r.get("sessionId") == sid and r.get("pid") for r in rows) else "dead"


@kept
def stories():
    """Every story session's name with its story's slug (a close heading, a `Next:` name or a
    `> launched` line; a watch's name is there too, and stands for no session), and the session ids
    with a recorded close."""
    members, closed = {}, set()
    for path in sorted((claude_dir() / "stories").glob("*.md")):
        if "." in path.stem:
            continue  # x.tests, x.reply: a file beside a story, never one
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        closed.update(SESSION_LINE.findall(text))
        names = set(HEADING.findall(text)) | set(LAUNCHED.findall(text))
        for rest in PROMISED.findall(text):
            names.update(n.strip() for n in re.split(r",\s*", re.sub(r"\s*\(.*$", "", rest)))
        for name in sorted(names - {"", "none", "Final report"}):
            members.setdefault(name, path.stem)
    return members, closed


@kept
def coordinators():
    """The names on the coordination boards (`Coordinator: <name> · …`)."""
    names = set()
    for path in (claude_dir() / "coordination").glob("*.md"):
        try:
            names.update(m.strip("`") for m in COORDINATOR.findall(path.read_text(errors="replace")))
        except OSError:
            pass
    return names


def role_of(name, members, coords):
    """A session's role by its name: reporter (it ends -report), coordinator (COORD_NAME, or a
    coordination board names it, `coords`), slice (a story file names it, `members`, stories()'s),
    else one-off, as an empty name is."""
    if not name:
        return "one-off"
    return ("reporter" if name.endswith("-report") else "coordinator" if COORD_NAME.search(name) or name in coords
            else "slice" if name in members else "one-off")


_TOPLEVEL = {}


def toplevel(cwd):
    """The working tree a session runs in, realpath; the directory itself outside git."""
    if cwd not in _TOPLEVEL:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        _TOPLEVEL[cwd] = os.path.realpath(out.stdout.strip() if out.returncode == 0 else cwd)
    return _TOPLEVEL[cwd]


@kept
def last_touch(row):
    """When the session last wrote its transcript or a fork's, else when it started; None if unknown."""
    sid = row.get("sessionId")
    times = []
    for transcript in (claude_dir() / "projects").glob(f"*/{sid}.jsonl"):
        forks = transcript.with_suffix("") / "subagents"
        for path in [transcript, *(forks.glob("*") if forks.is_dir() else [])]:
            try:
                times.append(path.stat().st_mtime)
            except OSError:
                pass
    if not times and isinstance(row.get("startedAt"), (int, float)):
        times.append(row["startedAt"] / 1000)
    return max(times) if times else None


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError):
        return True
    except (TypeError, ValueError):
        return False
    return True


def born(pid):
    """When a process started, in ps's words, in UTC and English (`Thu Dec 25 01:50:00 2026`), "" for one
    that is gone: with it a pid names one process, since pids come round again."""
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=10, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return ""
    return " ".join(out.split())


def runs(process):
    """Whether the process a {"pid", "born"} names still runs; a live one ps says nothing of does."""
    return isinstance(process, dict) and pid_alive(process.get("pid")) and born(process["pid"]) in ("", process.get("born"))


def restarting():
    """The jobs of the sessions that `flowkit-session restart` is ending now or has ended and not brought
    back yet (flowkit/restarts/<session id>.json, restart.py's, in phase `ending` or `back`), each while the
    process that does it runs."""
    found = []
    for path in sorted((claude_dir() / "flowkit" / "restarts").glob("*.json")):
        try:
            job = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(job, dict) and job.get("phase") in ("ending", "back") and isinstance(job.get("session"), str) \
                and runs(job.get("worker")):
            found.append(job)
    return found


def markers():
    """The in-flight flowkit-spawn launches: launching/<pid>.json, with whether that pid lives."""
    out = []
    for path in sorted((claude_dir() / "capacity" / "launching").glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        out.append({**(data if isinstance(data, dict) else {}), "pid": path.stem, "path": path,
                    "alive": pid_alive(path.stem)})
    return out


def held_by(chain, held):
    """The resources a chain holds: a lease of one of its sessions, or one taken in its tree for
    its story (or for none)."""
    sids = {s["session"] for s in chain.get("sessions", [])}
    return {n for n, lease in held.items() if lease["session"] != ME and (
        lease["session"] in sids or os.path.realpath(lease.get("tree") or "/") == chain["tree"]
        and (lease.get("story") or chain.get("story")) == chain.get("story"))}


def holders(found, held):
    """The chains a gate call counted, for its log line (None while liveness is unknown): each
    one's sessions by name (its story while it launches, `yours` for the user's test hold), `busy`
    when one of them is and `idle` when none, what it holds, and the kind and weight it counts with;
    the hold counted with a chain, and that chain, say so (`with`)."""
    if found is None:
        return None
    out = []
    for c in found:
        if c["state"] == "stalled":
            continue
        mine = c["state"] == "hold"
        out.append({"name": ", ".join(s["name"] for s in c["sessions"]) or ("yours" if mine else c["story"]),
                    "state": c["state"] if c["state"] != "running" else
                    "busy" if any(s["status"] == "busy" for s in c["sessions"]) else "idle",
                    "holds": sorted(n for n, lease in held.items() if lease["session"] == ME) if mine
                    else sorted(held_by(c, held)),
                    "kind": c["kind"], "weight": c["weight"], **({"with": c["with"]} if c.get("with") else {})})
    return out


def chains(rows, t=None, ending=(), cfg=None):
    """The stories with a live session in a working tree, one chain per tree and story, or None
    when liveness is unknown. A
    reporter or coordinator does not count, nor a session whose close is recorded unless it is busy
    again (a hand resume), nor one in ending (a close being recorded right now: still busy); a tree whose sessions all sat 2 h with no close is `stalled` and does not
    count, but for one whose devices are with the user (with_user). A live launching/ marker holds its tree and story as `launching`; in a tree and story
    counted already it adds its kind to that chain's kinds, not to its weight. Sessions of one story
    sharing a tree (a review beside the next slice) share its slot; sessions of other stories in the
    same tree (a main checkout several stories read in) are chains of their own. Each chain
    carries the `kind` and `weight` it counts with (weigh): the heaviest of its sessions' kinds (a session's latest start in the log, a
    marker's own; unmarked in neither) and of what the resources it holds imply; and all of those
    kinds, as `kinds`, which a kind's `cap` counts (capped). The user's test
    hold on a resource that implies a kind is one more entry, `hold`, with no tree: it counts
    that weight once, until the hold runs out. A hold that records a story on such a resource
    (placed from a session of it) is one test with that story's heaviest counted chain: the hold
    carries the heavier weight and both one's kinds, in the chain's repo, `with` the story, and the
    chain counts 0 and no kind, `with` `yours`; while that story has no counted chain, a hold whose
    every resource records a story counts 0 and no kind, `with` the story (the user's test of a task
    is no test chain of its own)."""
    if rows is None:
        return None
    t = now() if t is None else t
    cfg = load_config() if cfg is None else cfg
    members, closed = stories()
    coords = coordinators()
    held = leases()
    theirs = {lease["session"] for lease in held.values() if with_user(lease, t)}
    trees = {}
    for row in rows:
        name, sid = row.get("name") or "", row.get("sessionId")
        if not row.get("pid") or not row.get("cwd") or name not in members:
            continue
        if name.endswith("-report") or COORD_NAME.search(name) or name in coords:
            continue
        busy = row.get("status") == "busy"
        if (sid in closed and not busy) or sid in ending:
            continue
        touched = last_touch(row)
        tree = toplevel(row["cwd"])
        chain = trees.setdefault((tree, members[name]), {"tree": tree, "repo": main_checkout(tree),
                                                         "story": members[name], "sessions": [], "pid": None})
        chain["sessions"].append({"name": name, "session": sid, "status": row.get("status") or "",
                                  "stalled": not busy and touched is not None and t - touched > STALL and sid not in theirs})
    for chain in trees.values():
        chain["state"] = "stalled" if all(s["stalled"] for s in chain["sessions"]) else "running"
    launching, joins = {}, {}
    for mark in markers():
        tree = mark.get("tree")
        key = (os.path.realpath(tree or "/"), mark.get("story") or "")
        if mark["alive"] and tree and key in trees:
            joins.setdefault(key, []).append(mark.get("work") or "")  # its kinds count, not its weight
        elif mark["alive"] and tree:
            tree = key[0]
            trees[key] = {"tree": tree, "repo": main_checkout(tree), "story": key[1],
                          "sessions": [], "state": "launching", "pid": mark["pid"]}
            launching[key] = mark.get("work") or ""
    works = {s["name"]: s["work"] for s in starts(events())} if cfg["weights"] else {}
    for chain in trees.values():
        own = [works.get(s["name"], "") for s in chain["sessions"]] or [launching[(chain["tree"], chain["story"])]]
        chain["kind"], chain["weight"] = max((weigh(cfg, work, held_by(chain, held)) for work in own),
                                             key=lambda kw: kw[1])
        own += joins.get((chain["tree"], chain["story"]), [])
        chain["kinds"] = sorted({k for work in own for k in kinds_of(cfg, work, held_by(chain, held)) if k})
    found = sorted(trees.values(), key=lambda c: (c["tree"], c["story"]))
    mine = {n: lease.get("until") or 0 for n, lease in held.items()
            if lease["session"] == ME and (lease.get("until") or 0) > t and implied(cfg, [n])}
    if mine:
        kind = max(implied(cfg, mine), key=cfg["weights"].get)
        hold = {"tree": "", "repo": "", "story": "", "sessions": [], "pid": None, "state": "hold",
                "kind": kind, "weight": cfg["weights"][kind], "kinds": implied(cfg, mine), "until": max(mine.values())}
        story = max(((until, held[n]["story"]) for n, until in mine.items() if held[n].get("story")),
                    default=(0, ""))[1]
        joined = max((c for c in found if story and c["story"] == story and c["state"] != "stalled"),
                     key=lambda c: c["weight"], default=None)
        if joined:
            if joined["weight"] > hold["weight"]:
                hold["kind"], hold["weight"] = joined["kind"], joined["weight"]
            hold.update({"repo": joined["repo"], "with": story, "kinds": sorted({*hold["kinds"], *joined["kinds"]})})
            joined.update({"weight": 0, "kinds": [], "with": "yours"})
        elif story and all(held[n].get("story") for n in mine):
            hold.update({"weight": 0, "kinds": [], "with": story})
        found.append(hold)
    return found


def slots(cfg, found):
    """Slots used (the chains' weights, summed) and allowed, for the machine and per configured
    repo; None when unknown."""
    if found is None:
        return None
    counted = [c for c in found if c["state"] != "stalled"]
    repos = {path: {"slots": section["slots"], "used": sum(c["weight"] for c in counted if c["repo"] == path)}
             for path, section in cfg["repos"].items() if "slots" in section}
    return {"slots": cfg["slots"], "used": sum(c["weight"] for c in counted), "repos": repos}


def state_dir():
    return claude_dir() / "capacity"


_TELL = []  # what a holder of the lock has for the user: said (tell) once the lock is given back
_GIVEN_UP = []  # the launches a holder of the lock gave up (requeue): told in their stories (give_up) once it is given back
_LOST = []  # the tests on the devices whose rig went (refresh): said to the user, wherever they are (notice), then too


@contextlib.contextmanager
def lock(wait=None):
    """capacity/.lock, tried without blocking for FLOWKIT_CAPACITY_LOCK_WAIT (10 s), then gone on
    without, with one stderr line: a stuck holder must never stall every launch. Yields whether it
    was got; with wait (seconds) it says nothing and leaves going on to the caller. What is slow
    and needs no lock stays outside it: a command reads the story files, the transcripts' times and
    what git says before (see), and what a holder has for the user is said after (_TELL), the section of a
    launch it gave up written then too (_GIVEN_UP): recording one drains the queue, under this lock."""
    state_dir().mkdir(parents=True, exist_ok=True)
    fd = os.open(state_dir() / ".lock", os.O_RDWR | os.O_CREAT, 0o644)
    deadline = time.monotonic() + float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10 if wait is None else wait)
    got = True
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    got = False
                    if wait is None:
                        print("capacity: the lock stayed busy, going on without it", file=sys.stderr)
                    break
                time.sleep(0.1)
        yield got
    finally:
        os.close(fd)
        while _GIVEN_UP:
            give_up(*_GIVEN_UP.pop(0))
        while _TELL:
            tell(_TELL.pop(0))
        while _LOST:
            notice(_LOST.pop(0))


def write_json(path, data, mode=0o666):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    with open(tmp, "w", opener=lambda name, flags: os.open(name, flags, mode)) as f:
        f.write(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, path)


def log(event, t=None, **fields):
    """One line in capacity/log.jsonl: take, release, free, reclaim, hold, stop, ready, ready-about, keep, ask, no-start, told, testing, result,
    over, prepare, defer."""
    state_dir().mkdir(parents=True, exist_ok=True)
    with open(state_dir() / "log.jsonl", "a") as f:
        f.write(json.dumps({"t": round(now() if t is None else t, 3), "event": event, **fields}) + "\n")


def leases():
    """Resource name -> its lease: session, name, story, tree, taken, why (and until for a test hold, STAGING for one
    that says whose tests it serves, `estimate` for one whose holder said when they will be on it, or when it gives it back)."""
    out = {}
    for path in sorted((state_dir() / "resources").glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("session"):
            out[path.stem] = data
    return out


def why_free(lease, rows, closed, t):
    """Why a lease is over, or None: a test hold past its minutes; else, only while liveness is known,
    the holder's close recorded, no pid (reclaimed) or not busy with its transcript untouched 30 min, which
    count from the end of a wait for the user's Start and from their last result, and never while they test."""
    if lease["session"] == ME:
        return "expired" if t >= lease.get("until", 0) else None
    if lease["session"].startswith(LAUNCH):
        return None if pid_alive(lease["session"][len(LAUNCH):]) else "dead"
    if rows is None:
        return None
    if lease["session"] in closed:
        return "closed"
    row = next((r for r in rows if r.get("sessionId") == lease["session"] and r.get("pid")), None)
    if row is None:
        return "dead"
    touched = last_touch(row)
    if row.get("status") != "busy" and touched is not None and lease.get("phase") != "testing" and \
            t - max(touched, lease.get("readyUntil") or 0, (lease.get("unheard") or {}).get("at") or 0, lease.get("overAt") or 0) > IDLE:
        return "idle"
    return None


def with_user(lease, t):
    """Whether what a session holds is the user's for now: staged for their test with its clock running, or tested by them."""
    return lease.get("phase") == "testing" or (lease.get("readyUntil") or 0) > t


def refresh(rows, t):
    """Under the lock: drop the leases that are over and the markers whose flowkit-spawn is gone. A
    dead holder's lease and a dead marker are logged as `reclaim`, the rest as `free`. A queued
    launch in flight whose flowkit-spawn is gone is queued again (requeue). A queued
    launch that status.json lists and the queue no longer holds, with no `dequeue` in the log, left
    the queue by hand: logged as `gone`, once (the log is read only when one is missing). A session
    that closed or died with a test of the user's on its devices is said to them (went)."""
    _, closed = stories()
    lost = {}
    for name, lease in leases().items():
        reason = why_free(lease, rows, closed, t)
        if reason:
            (state_dir() / "resources" / f"{name}.json").unlink(missing_ok=True)
            log("reclaim" if reason == "dead" else "free", t, resource=name, reason=reason,
                session=lease["session"], holder=lease.get("name", ""), since=lease.get("taken"), **sitting(lease))
            if lease.get("phase") and reason != "idle":
                lost[lease["session"]] = lease, "closed" if reason == "closed" else "ended"
    for mark in markers():
        if not mark["alive"]:
            mark["path"].unlink(missing_ok=True)
            log("reclaim", t, launching=mark["pid"], tree=mark.get("tree", ""), story=mark.get("story", ""))
            requeue(mark.get("entry"), t)  # the copy a drain of 0.18.0 or older left there
    flown = entries(True)
    for e in flown:
        if not pid_alive(e["flight"].get("pid")):
            requeue(e, t)
    try:
        listed = json.loads((state_dir() / "status.json").read_text())["queue"]
    except (OSError, ValueError, KeyError, TypeError):
        listed = []
    here = {e["id"] for e in entries() + flown}
    missing = [q for q in listed if isinstance(q, dict) and q.get("id") not in here]
    over = {e.get("id") for e in events() if e["event"] in ("dequeue", "gone", "drop")} if missing else set()
    for q in missing:
        if q.get("id") not in over:
            log("gone", t, id=q.get("id"), name=q.get("name", ""), story=q.get("story", ""), queued=q.get("queued"))
    went(lost)


def holder(rows, sid):
    """The name, story and tree a session id has, as far as the snapshot tells."""
    row = next((r for r in rows or [] if r.get("sessionId") == sid), {})
    name = row.get("name") or ""
    return {"name": name, "story": stories()[0].get(name, ""),
            "tree": toplevel(row["cwd"]) if row.get("cwd") else ""}


def busy_line(held):
    """Who holds each of held, or that the minute pass is stopping it (its lease says since when it sat free)."""
    return "; ".join((f"{n} is being stopped, free for {round((l.get('taken', 0) - l['free']) / 60)} min since "
                      f"{clock(l['free'])}: ask again in a minute" if isinstance(l.get("free"), (int, float)) else
                      f"{n} is being stopped: ask again in a minute") if l.get("why") == STOPPING else
                     f"{n} is held by {l.get('name') or l['session']} since "
                     f"{time.strftime('%H:%M', time.localtime(l.get('taken', 0)))}" for n, l in sorted(held.items()))


def builds():
    """capacity/left/<name>.json, by name: the build a session left on a resource (`release --left`),
    {text, at, by}, until a session's next lease of it or a command a session runs on it without one."""
    out = {}
    for path in sorted((state_dir() / "left").glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            out[path.stem] = {"text": data["text"], "at": data.get("at"), "by": data.get("by") or ""}
    return out


def unleave(names):
    """The build notes of names removed: those that were there."""
    gone = []
    for name in sorted(names):
        with contextlib.suppress(FileNotFoundError):
            (state_dir() / "left" / f"{name}.json").unlink()
            gone.append(name)
    return gone


def take(rows, sid, names, why="take", t=None, for_test=()):
    """All of names for sid, or none of them: (exit code, message). Refused while sid holds anything
    outside names, so a session never waits for more while holding some (no hold-and-wait), and
    when what names imply would make sid's chain one chain too many of a kind with a `cap` (capped).
    for_test: the words of `--for-test` (said_tests), whose tests what sid holds serves: a test is added to
    those it serves, `none` clears them first; on names sid holds already that is all it does. What it takes
    says what its other leases say (STAGING, `estimate`); an estimate said for the user's test is none of its own check's end, nor the
    other way round."""
    t = now() if t is None else t
    purpose, tests, stray = said_tests(for_test)
    if stray:
        return 2, f"take --for-test takes <queue>#<item>, or none: {', '.join(stray)}"
    who = holder(rows, sid)
    cfg = load_config()
    with lock():
        refresh(rows, t)
        held = leases()
        mine = {n for n, lease in held.items() if lease["session"] == sid}
        own = before = staged(held, sid)
        if any(word.strip().lower() == "none" for word in for_test):
            own = {"purpose": "none"}
        if tests:
            serves = own.get("serves", [])
            own = {**own, "purpose": "you", "serves": serves + [test for test in tests if not any(same(test, s) for s in serves)]}
        drop = ("estimate",) if before and own["purpose"] != before["purpose"] else ()
        if purpose and names <= mine:
            restage(held, sid, own, drop)
            write_status(rows, t)
            return 0, f"{', '.join(sorted(names))}{serves_words(own)}"
        mine -= {section.get("checkout") for section in cfg["repos"].values()}  # its launch took it for it
        if mine - names:
            return 3, (f"holding {', '.join(sorted(mine - names))} outside the set: release it first, "
                       f"then take {','.join(sorted(mine | names))} holding nothing")
        others = {n: lease for n, lease in held.items() if n in names and lease["session"] != sid}
        if others:
            return 1, f"busy: {busy_line(others)}"
        if set(implied(cfg, names - mine)) & set(cfg["caps"]):
            found = chains(rows, t, cfg=cfg)
            chain = next((c for c in found or [] if any(s["session"] == sid for s in c["sessions"])), None)
            room = chain and capped(cfg, found, implied(cfg, names), chain["tree"], chain["story"], sid)
            if room:
                return 1, f"{room}: take it again once one of them is done"
        said = next(({"estimate": lease["estimate"]} for lease in held.values() if lease["session"] == sid and lease.get("estimate")), {})
        for name in sorted(names - mine):
            write_json(state_dir() / "resources" / f"{name}.json",
                       {"session": sid, **who, "taken": t, "why": why, **said})
            log("take", t, resource=name, session=sid, holder=who["name"], why=why,
                **({"purpose": own["purpose"]} if own else {}))
        if own:
            restage(leases(), sid, own, drop)
        unleave(names - mine)
        write_status(rows, t)
        down = "".join(f"; {n} was stopped at {clock(m['at'])}, left free: start it first"
                       for n, m in sorted(stamps().items()) if n in names - mine and m.get("state") == "stopped")
    return 0, f"took {', '.join(sorted(names))}{serves_words(own)}{down}"


# ---- the tests of the user's that what a session holds serves: staged, started, their results ----

def staged(held, sid):
    """What sid's leases say of the tests they serve (STAGING): {} where they say nothing."""
    return next(({k: lease[k] for k in STAGING if k in lease} for _, lease in sorted(held.items())
                 if lease["session"] == sid and lease.get("purpose")), {})


def restage(held, sid, own, drop=()):
    """Under the lock: own as what every lease of sid says of the tests it serves, and none of the keys in drop any more."""
    for name, lease in held.items():
        if lease["session"] == sid:
            write_json(state_dir() / "resources" / f"{name}.json",
                       {**{k: v for k, v in lease.items() if k not in STAGING and k not in drop}, **own})


def sat(own):
    """own once a sitting is over: no test of it is on the devices any more; its results and its steps stay."""
    return {**{k: v for k, v in own.items() if k in ("purpose", "steps")},
            "serves": [{k: v for k, v in s.items() if k != "readyAt"} for s in own["serves"]]}


def sitting(lease):
    """What the log's line of a lease that ends says of the sitting that ends with it (sittings); nothing where there is none."""
    return {k: lease.get(k) for k in ("phase", "readyAt")} if lease.get("phase") else {}


def in_test(own):
    """own once the user has started: no clock runs any more, and nothing asks them."""
    return {**{k: v for k, v in own.items() if k not in ("readyUntil", "askedAt", "keptAt")}, "phase": "testing"}


def to_test(s):
    """Whether a served test is still to be tested by its line: it has one, not passed, merged or dropped."""
    return line_stage(s["queue"], s["item"]) not in (None, "passed", "merged", "dropped")


def on_devices(own):
    """The tests that are on the devices with no result yet."""
    return [s for s in own["serves"] if s.get("readyAt") and not s.get("result") and to_test(s)]


def has_on(own, test):
    """Whether test is on the devices in own's sitting, with a result or without."""
    return any(same(test, s) and s.get("readyAt") for s in own.get("serves") or [])


def asks(own):
    """When the user was asked whether staged devices should wait on, while nothing has answered it: a `keep` since does."""
    return own.get("askedAt") if (own.get("askedAt") or 0) > (own.get("keptAt") or 0) else None


def phase_of(lease):
    """How far a hold that serves tests is: `ready` and `testing` as it says, else `preparing` until each test has
    passed on it; None for that, and for a hold that serves none."""
    if lease.get("purpose") != "you":
        return None
    return lease.get("phase") or ("preparing" if any(s.get("result") != "passed" for s in lease["serves"]) else None)


def first_of(tests, most=None):
    """Tests in a few words: the first one, cut to most characters, and how many more."""
    first = tests[0]["item"]
    return (one_line(first, most) if most else first) + (f" (+{len(tests) - 1} more)" if len(tests) > 1 else "")


def went(lost):
    """Under the lock: the sessions that went with a test of the user's on their devices, by id (what a lease of theirs said, how
    they went), each said to the user once (_LOST), whatever it held. Nothing of a test that another hold or a queued launch
    serves: its next slice does."""
    if not lost:
        return
    others = [s for x in leases().values() for s in x.get("serves") or []] + [s for e in entries() + entries(True) for s in serving(e)[1]]
    for lease, how in lost.values():
        tests = [s for s in on_devices(lease) if not any(same(s, x) for x in others)]
        if tests:
            _LOST.append(f"{first_of(tests, 80)} is not on the phones any more: {lease.get('name') or lease['session']} {how}")


def for_words(r, said="for you", tests=None):
    """What a line says of whom a queued launch serves: the first test and how many more; "" where that is not said."""
    if r.get("purpose") != "you":
        return " · for its own check" if r.get("purpose") == "none" else ""
    return f" · {said}: {first_of(tests or r['serves'])}"


def serves_words(r):
    """for_words of a hold (a lease, or its row in status.json), with how far its tests are."""
    phase = phase_of(r)
    said = {"ready": f"ready for you until {clock(r.get('readyUntil') or 0)}", "testing": "you are testing",
            "preparing": "being prepared for you", None: "you passed"}[phase]
    left = [s for s in r.get("serves") or [] if s.get("result") != "passed" and (s.get("readyAt") or phase == "preparing")]
    return for_words(r, said, left) + (f" · part: {r['part']}" if r.get("part") else "")


def one_line(text, most=RESULT_MAX):
    """text as one field of a test line: white space and control characters one space, `·` a comma, cut to most characters."""
    line = " ".join("".join(" " if unicodedata.category(c) == "Cc" else "," if c == "·" else c for c in text or "").split())
    return line if len(line) <= most else line[:most - 1].rstrip() + "…"


def ready(rows, sid, tests=(), minutes=None, steps="", part="", t=None, starts=False):
    """`ready`, the holder's word that its devices are staged for the user: (exit code, message). With nothing
    staged a new staging: `readyAt` now, `readyUntil` minutes on, what was said of when it would be over (`estimate`), and on the devices every test it serves but
    one with a pass on the hold and one its line has no test left for (to_test); refused when that is none. While one is `ready` or
    `testing` it is that sitting still: its times stay, and of the tests only one never staged goes on the devices. A test
    named in tests goes on them again, its result gone; steps and part replace theirs where given. The line of a test
    that goes on them turns `ready to test` unless it waits on the user already; none is ever added. starts: the
    user has started already (`testing` by the holder)."""
    t = now() if t is None else t
    with lock():
        refresh(rows, t)
        held = leases()
        mine = sorted(n for n, lease in held.items() if lease["session"] == sid)
        own = staged(held, sid)
        if not mine:
            return 1, 'this session holds nothing: `flowkit-capacity take <names> --for-test "<queue>#<item>"` first'
        take_it = f'`flowkit-capacity take {",".join(mine)} --for-test "<queue>#<item>"`'
        if not own.get("serves"):
            return 1, f"what this session holds serves no test of the user's: {take_it} says which, then ready again"
        strange = [f"{x['queue']}#{x['item']}" for x in tests if not any(same(x, s) for s in own["serves"])]
        if strange:
            return 1, f"this session does not serve {', '.join(strange)}: {take_it} adds a test"
        gone = [x for x in tests if line_stage(x["queue"], x["item"]) is None]
        if gone:
            return 1, "; ".join(unlined(gone))
        sitting = own.get("phase")
        if not sitting:
            own = sat(own)

        def goes(s):
            if tests:
                return any(same(x, s) for x in tests) and bool(s.get("result") or not s.get("readyAt"))
            return not s.get("readyAt") and not (s.get("result") if sitting else s.get("result") == "passed") and to_test(s)
        new = [s for s in own["serves"] if goes(s)]
        if not sitting and not new:
            why = [f"{s['item']} ({s.get('result') or line_stage(s['queue'], s['item']) or 'no such line'})" for s in own["serves"]]
            return 1, f"no test it serves is left to test: {', '.join(why)}; name one to stage it all the same"
        own["serves"] = [{"queue": s["queue"], "item": s["item"], "readyAt": t} if s in new else s for s in own["serves"]]
        own.update({k: v for k, v in (("steps", steps), ("part", one_line(part))) if v})
        if not sitting:
            own.update({"phase": "ready", "readyAt": t, "readyUntil": t + (minutes or READY_MINUTES) * 60})
        if starts:
            own = in_test(own)
        for s in new:
            if line_stage(s["queue"], s["item"]) not in YOURS:
                testq_set(s["queue"], s["item"], t, state="ready to test", eta="")
        restage(held, sid, own, () if sitting else ("estimate",))
        said = None if sitting else held[mine[0]].get("estimate")
        log("testing" if starts else "ready", t, session=sid, holder=held[mine[0]].get("name", ""), resources=mine,
            serves=own["serves"], readyAt=own["readyAt"], readyUntil=own.get("readyUntil"), part=own.get("part"),
            taken=min(held[n].get("taken", t) for n in mine), **({"estimate": said} if said else {}))
        write_status(rows, t)
    return 0, f"{', '.join(mine)}{serves_words(own)}"


def roughly(at, t):
    """An hour somebody said at t for something to come at at, as the range it is good for: its end lies half as long again after at as at
    lay ahead (said at 14:00 for 14:40: 14:40 to 15:00). `at` is when it was said."""
    return {"from": at, "to": at + (at - t) / 2, "at": t}


def expected(minutes, t):
    """What a lease says of the `Ready-in:` minutes of a brief launched at t: nothing of a brief without."""
    return {"estimate": roughly(t + minutes * 60, t)} if minutes else {}


def ready_about(rows, sid, at, t=None):
    """`ready-about <time>`, the holder's own and newer word for what its brief's `Ready-in:` says: the tests it serves will be on its
    devices then, or, held for its own check, it gives them back then. Kept on all it holds until its next `ready`. (exit code,
    message), refused where it holds nothing and where none of its tests is still to come."""
    t = now() if t is None else t
    with lock():
        refresh(rows, t)
        held = leases()
        mine = sorted(n for n, lease in held.items() if lease["session"] == sid)
        own = staged(held, sid)
        if not mine:
            return 1, "this session holds nothing"
        if own.get("purpose") == "you" and phase_of(own) != "preparing":
            return 1, f"{', '.join(mine)}{serves_words(own)}: " + (
                "no hour is kept while that sitting runs" if own.get("phase") else "no test of it is still to be put there")
        said = roughly(at, t)
        restage(held, sid, {**own, "estimate": said})
        log("ready-about", t, session=sid, holder=held[mine[0]].get("name", ""), resources=mine, estimate=said)
        write_status(rows, t)
    names = ",".join(mine)
    return 0, f"{', '.join(mine)}{serves_words(own)}" + (
        f" · ready {span_words(said)}" if own.get("purpose") == "you" else f" · free {span_words(said)}" if own else
        f" · {span_words(said)}, shown once it is said whom it is for: `flowkit-capacity take {names} --for-test \"<queue>#<item>\"`, or none")


def ready_for(held, test, phases=("ready",)):
    """The holds that have test on their devices (has_on) and are in one of phases, one resource of each session by its id, and
    what says why where there is none: who has the test and how far it is, so that a press that comes late never lands on
    another rig's, nor on a later sitting of the same one that the test is not part of."""
    serve = {lease["session"]: n for n, lease in held.items() if any(same(test, s) for s in lease.get("serves") or [])}
    return {sid: n for sid, n in serve.items() if held[n].get("phase") in phases and has_on(held[n], test)}, f"{test['item']} is not ready for you: " + (
        "; ".join(f"{n} is held by {held[n].get('name') or sid}{serves_words(held[n])}" for sid, n in serve.items())
        or "no session holds a device for it")


def testing(rows, me, test=None, t=None):
    """`testing <queue>#<item>`, the user's Start: every hold that serves the test and is `ready` turns `testing`, with no
    clock; (exit code, message), refused with who has the test where none is ready (ready_for). Without a test the
    holder's own word (me), from `preparing` too."""
    t = now() if t is None else t
    if test is None:
        return ready(rows, me.get("sessionId"), t=t, starts=True)
    with lock():
        refresh(rows, t)
        held = leases()
        on, why = ready_for(held, test, ("ready", "testing"))
        if not on:
            return 1, why
        for sid, n in on.items():
            own = staged(held, sid)
            if own["phase"] == "ready":
                own = in_test(own)
                restage(held, sid, own)
                log("testing", t, session=sid, holder=held[n].get("name", ""), by=runner(me),
                    resources=sorted(x for x, lease in held.items() if lease["session"] == sid), serves=own["serves"], readyAt=own["readyAt"])
        write_status(rows, t)
        held = leases()
    return 0, "; ".join(f"{n}{serves_words(held[n])}" for n in on.values())


def keep(rows, me, test, minutes=None, t=None):
    """`keep <queue>#<item>`, the user's alone: the devices staged for the test wait for their Start for minutes from now on,
    which answers what they were asked (asks). (exit code, message), refused as `testing` is where none waits."""
    t, minutes = now() if t is None else t, minutes or READY_MINUTES
    with lock():
        refresh(rows, t)
        held = leases()
        on, why = ready_for(held, test)
        if not on:
            return 1, why
        for sid, n in on.items():
            own = {**staged(held, sid), "readyUntil": t + minutes * 60, "keptAt": t}
            restage(held, sid, own)
            log("keep", t, session=sid, holder=held[n].get("name", ""), by=runner(me), minutes=minutes, readyAt=own["readyAt"],
                readyUntil=own["readyUntil"])
        write_status(rows, t)
        held = leases()
    return 0, "; ".join(f"{n}{serves_words(held[n])}" for n in on.values())


def result(rows, test, passed, words, me, t=None):
    """`result <queue>#<item> passed|failed`, the user's: the test's line says `passed`, or `fixing` with their words, and
    the holds that serve the test keep the result, which outlives the line's words (a watch rewrites them at every push).
    Their first result of a test that is on the devices is a Start; once every test on them has one, or a line with none
    left, the sitting is over (sat), and says when (`overAt`). Types nothing. (exit code, message), refused for a queue with
    no such line."""
    t = now() if t is None else t
    with lock():
        refresh(rows, t)
        if line_stage(test["queue"], test["item"]) is None:
            return 1, unlined([test])[0]
        said, words = "passed" if passed else "fixing", one_line(words)
        testq_set(test["queue"], test["item"], t, state=said + (f": {words}" if words else ""), eta="")
        held, over = leases(), []
        for sid in sorted({lease["session"] for lease in held.values() if any(same(test, s) for s in lease.get("serves") or [])}):
            own = staged(held, sid)
            own["serves"] = [{**s, "result": "passed" if passed else "failed"} if same(test, s) else s for s in own["serves"]]
            if own.get("phase") and has_on(own, test):
                if on_devices(own):
                    own = in_test(own)
                else:
                    over.append(next(lease.get("name") or sid for lease in held.values() if lease["session"] == sid))
                    log("over", t, session=sid, holder=over[-1], serves=own["serves"], readyAt=own["readyAt"])
                    own = {**sat(own), "overAt": t}  # its session has not heard of it yet: idleness counts from now (why_free)
            restage(held, sid, own)
        log("result", t, story=test["queue"], item=test["item"], result="passed" if passed else "failed", by=runner(me))
        write_status(rows, t)
    return 0, f"{test['item']} · {said}{f': {words}' if words else ''}" + (
        f" · every test on {', '.join(over)}'s devices has its result" if over else "")


def served(rows, t):
    """Every test a hold that still stands serves, for the reminders: (queue, item) -> how far it is (`ready` while it is on
    the devices and waits for the user's Start, else the hold's phase), since when it is on them, until when it waits, and
    whether they are asked now if it should wait on (asks).
    Of two holds that serve one test the one that is further."""
    serve = [lease for _, lease in sorted(leases().items()) if lease.get("purpose") == "you"]
    closed, out, order = stories()[1] if serve else (), {}, ("ready", "testing", "preparing", None)
    for lease in serve:
        if why_free(lease, rows, closed, t):
            continue
        for s in lease["serves"]:
            phase = phase_of(lease)
            if phase == "ready" and not (s.get("readyAt") and to_test(s)):
                phase = "preparing"
            key = s["queue"], s["item"]
            if key not in out or order.index(phase) < order.index(out[key][0]):
                out[key] = phase, s.get("readyAt"), lease.get("readyUntil"), bool(asks(lease))
    return out


def release(rows, sid, names=None, t=None, left=""):
    """Give back what sid holds (all of it without names): (exit code, message). left: the build
    sid leaves on names (`--left "<item> <request>"`), noted on each that no other session holds."""
    t = now() if t is None else t
    me = left and (holder(rows, sid)["name"] or sid)  # read before the lock, as take's
    with lock():
        refresh(rows, t)
        held = leases()
        gone = sorted(n for n, lease in held.items() if lease["session"] == sid and (not names or n in names))
        # a sitting ends with the last of what its session holds, its repository's checkout apart: every lease says the sitting
        rest = {n for n, lease in held.items() if lease["session"] == sid and n not in gone} - {
            section.get("checkout") for section in load_config()["repos"].values()}
        for name in gone:
            lease = held[name]
            (state_dir() / "resources" / f"{name}.json").unlink(missing_ok=True)
            log("release", t, resource=name, session=sid, holder=lease.get("name", ""), since=lease.get("taken"),
                **({} if rest else sitting(lease)))
        noted = sorted(n for n in names or () if left and held.get(n, {}).get("session") in (None, sid, ME))
        by = next((held[n].get("name") for n in gone if held[n].get("name")), "") or me
        for name in noted:
            write_json(state_dir() / "left" / f"{name}.json", {"text": left, "at": t, "by": by})
            log("left", t, resource=name, session=sid, holder=by, text=left[:200])
        write_status(rows, t)
    return 0, (f"released {', '.join(gone)}" if gone else "held nothing") + (
        f"; noted the build on {', '.join(noted)}" if noted else "")


def hold(rows, names, minutes, t=None, story=""):
    """The user's test hold: names for `me` for minutes from now, all or none; a hold already the
    user's is renewed. Each lease records story (`--story`, else the story of the session placing
    it); with none (a shell, a coordinator) a renewed lease keeps the story it has. It says which of
    names the minute pass stopped while free, for the session the user tells to start."""
    t = now() if t is None else t
    with lock():
        refresh(rows, t)
        held = leases()
        others = {n: lease for n, lease in held.items() if n in names and lease["session"] != ME}
        if others:
            return 1, f"busy: {busy_line(others)}"
        for name in sorted(names):
            recorded = story or held.get(name, {}).get("story") or ""
            write_json(state_dir() / "resources" / f"{name}.json",
                       {"session": ME, "name": ME, "story": recorded, "tree": "",
                        "taken": held.get(name, {}).get("taken", t), "why": "test hold", "until": t + minutes * 60})
            log("hold", t, resource=name, minutes=minutes, **({"story": recorded} if recorded else {}))
        write_status(rows, t)
        down = "".join(f"; {n} was stopped at {clock(m['at'])}: the session you tell starts it"
                       for n, m in sorted(stamps().items()) if n in names and m.get("state") == "stopped" and not used_since(n, m))
    return 0, f"held {', '.join(sorted(names))} for you until {time.strftime('%H:%M', time.localtime(t + minutes * 60))}{down}"


def watches():
    """The open watches, by name: one per arm file of scripts/watch.py (flowkit/watches/<name>.json,
    gone once the watch's own section is recorded), with what a status line and the board say.
    In status.json `polled` and `answer` are as old as the snapshot: an ask does not rewrite it."""
    out = []
    for path in sorted((claude_dir() / "flowkit" / "watches").glob("[!.]*.json")):
        try:
            arm = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(arm, dict) or arm.get("name") != path.stem:
            continue
        fix, waits, on = arm.get("fix") or {}, arm.get("waits") or {}, arm.get("on_green") or {}
        out.append({"name": arm["name"], "story": arm.get("story") or "", "state": arm.get("state") or "",
                    "phase": arm.get("phase") or "", "url": arm.get("url") or "", "sha": arm.get("sha") or "",
                    "armed": arm.get("armed"), "polled": arm.get("polled"), "answer": arm.get("answer") or "",
                    "fix": {"name": fix.get("name") or "", "state": fix.get("state") or ""} if fix else None,
                    "waits": waits.get("base") or None, "starts": on.get("prompt") and on.get("name") or None,
                    "at": arm.get("at"), "says": arm.get("says") or None, "deadline": arm.get("deadline")})
    return out


def status_data(rows, t):
    """The snapshot status.json holds: slots, each kind's cap, chains, resources, the queue, oldest
    first, each launch with its group (GROUPS), and the open watches. A free resource the minute pass stopped, or could not stop, carries that stamp
    as `stop` until its next lease, or until a session runs a command on it without one; one it
    stopped carries it under the user's test hold too. A resource has its label, the kind its
    holder counts as, the build a session left on it and whose tests its holder serves: `purpose`, the
    tests, and how far they are (phase_of, `readyAt`, `readyUntil`, `askedAt` while that ask stands, `steps`, `part`, and `unheard`,
    since when its session was to be told that nobody started); a
    queued launch has the first two, as its brief says them now, and why it is held back, if it is, and until when (held_back):
    its `eta` is None while nobody knows that. The hours of both are `hours`'."""
    cfg = load_config()
    found = chains(rows, t, cfg=cfg)
    used = slots(cfg, found)
    held, marks, notes = leases(), stamps(), builds()
    waiting = entries()
    log_events = events() if waiting or any(lease.get("purpose") == "you" for lease in held.values()) else []
    past = measured(log_events)
    holds, launches = hours(cfg, found, held, waiting, t, past)
    resources = []
    for name in sorted(declared(cfg) | set(held)):
        lease, mark = held.get(name), marks.get(name) or {}
        stop = not used_since(name, mark) and (mark.get("state") in ("stopped", "failed") if not lease else
                                               lease["session"] == ME and mark.get("state") == "stopped")
        resources.append({"name": name, "session": lease and lease["session"], "holder": lease and lease.get("name"),
                          "story": lease and lease.get("story"), "since": lease and lease.get("taken"),
                          "why": lease and lease.get("why"), "until": lease and lease.get("until"),
                          "stop": {"state": mark["state"], "at": mark.get("at"),
                                   "code": code_text(mark.get("code")) if mark["state"] == "failed" else None}
                          if stop else None,
                          "label": label_of(cfg, name), "kind": (implied(cfg, [name]) or [None])[0], "left": notes.get(name),
                          "purpose": lease and lease.get("purpose"), "phase": lease and phase_of(lease),
                          "serves": [{"queue": s["queue"], "item": s["item"], "readyAt": s.get("readyAt"), "result": s.get("result")}
                                     for s in lease and lease.get("serves") or []],
                          **{k: lease and lease.get(k) for k in ("readyAt", "readyUntil", "steps", "part")},
                          "askedAt": lease and asks(lease), "unheard": lease and (lease.get("unheard") or {}).get("at"),
                          **(holds.get(name) or {"readyAbout": None, "endsAbout": None})})
    plan = forecast(cfg, found, waiting, [], t, past=past) if waiting else {}
    said = {e["id"]: serving(e) for e in waiting}
    back = {**{e["id"]: (None, None) for e in waiting}, **held_back(waiting, t)}
    places = {e["id"]: n for n, e in enumerate(in_line(waiting, cfg, t), 1)}

    def why(e):  # that it was held back at the gate is no reason any more once it is not
        return held_words(back[e["id"]]) if back[e["id"]][0] else "waits for its turn" if e.get("why", "").startswith(HELD) else e.get("why", "")
    return {"version": STATUS_VERSION, "at": t, "agents": "unknown" if rows is None else "known",
            "slots": cfg["slots"], "used": used and used["used"], "caps": cap_counts(cfg, found),
            "repos": [{"path": path, **counts} for path, counts in sorted(used["repos"].items())] if used else [],
            "chains": found or [], "resources": resources,
            "queue": [{"id": e["id"], "name": e.get("name", ""), "story": e.get("story", ""), "tree": e.get("tree", ""),
                       "needs": sorted(e.get("needs", [])), "left": e.get("left"), "queued": e.get("queued"),
                       "by": e.get("by", ""), "continuation": bool(e.get("continuation")), "why": why(e),
                       "first": bool(e.get("first")), "over_cap": bool(e.get("over_cap")), "group": group(cfg, e, t),
                       "asked": e.get("asked") or None, "purpose": said[e["id"]][0],
                       "serves": [{"queue": s["queue"], "item": s["item"]} for s in said[e["id"]][1]],
                       "held": back[e["id"]][0], "held_until": back[e["id"]][1], "pressed": (e.get("pressed") or {}).get("at"),
                       "place": places[e["id"]],
                       "eta": plan[("queue", e["id"])]["start"] or (None if back[e["id"]][0] else e.get("eta")), **launches[e["id"]],
                       **({"waits": e["waits"]} if e.get("waits") else {})} for e in waiting],
            "watches": watches()}


def write_status(rows, t):
    write_json(state_dir() / "status.json", status_data(rows, t))


def write_watches(t=None):
    """status.json with its `watches` as they are now: watch.py calls it when an arm opens, changes
    or goes, which no take, launch or drain marks. The rest of the snapshot stays as it was, so
    `claude agents` is not asked; with no snapshot of this version yet, a whole one is written."""
    path = state_dir() / "status.json"
    with lock():
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("version") == STATUS_VERSION:
            write_json(path, {**data, "watches": watches()})
            return
    rows = snapshot()
    with lock():
        write_status(rows, now() if t is None else t)


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def when(t):
    """A time to come: HH:MM, with its date when that is not today's."""
    day = time.strftime("%Y-%m-%d", time.localtime(t))
    return clock(t) if day == time.strftime("%Y-%m-%d", time.localtime(now())) else f"{day} {clock(t)}"


def span_words(hour):
    """An hour that was said or measured, in a line: `~14:40 to 15:00`, with the date where it is not today's (when), and `overdue` past it."""
    low, high = hour["from"], hour["to"]
    until = clock(high) if high - low < DAY else when(high)
    return f"~{when(low)}" + (f" to {until}" if until != clock(low) else "") + (", overdue" if hour.get("overdue") else "")


def status_lines(data, rows=None):
    """One line for the slots, then one per kind's cap, repo limit, the restart hold while it is in effect
    (the one set before a restart, else the one after a boot, boot_hold, with the sessions `rows` lists),
    chain, resource, queued launch (numbered in the drain's order, with its id, the group of one that is
    not of the rest, and when one of the rest joins priority) and watch. A hold and a queued launch say their hours (hours) where
    somebody knows them. A free
    resource the minute pass stopped, or could not stop, says so, and the hold's line is read from
    its file, as the stop stamps are: status.json carries neither."""
    left = {n: f" · stopped {clock(m['at'])}" if m.get("state") == "stopped" else
            f" · stop failed ({code_text(m.get('code'))}) {clock(m['at'])}"
            for n, m in stamps().items() if m.get("state") in ("stopped", "failed")}
    if data["agents"] == "unknown":
        lines = [f"slots ?/{data['slots']} · claude agents did not answer: nothing is reclaimed, no new chain starts"]
    else:
        lines = [f"slots {data['used']}/{data['slots']}"]
    lines += [f"cap {c['kind']} {'?' if c['used'] is None else c['used']}/{c['cap']}"
              + (f" · {', '.join(c['chains'])}" if c["chains"] else "") for c in data["caps"]]
    lines += [f"repo {r['path']} · {r['used']}/{r['slots']}" for r in data["repos"]]
    hold = restart_hold(data["at"])
    after = None if hold else boot_hold(rows, data["at"])
    if hold:
        ready = ""
        if hold.get("limit"):
            on = ", ".join(dict.fromkeys(w["name"] for w in hold["waits"] or []))
            ready = f"ready since {when(hold['readyAt'])} · " if hold["readyAt"] else \
                f"getting ready until {when(hold['limit'])} at most{', waits for ' + on if on else ''} · "
        lines.append(f"restart hold · set {time.strftime('%Y-%m-%d %H:%M', time.localtime(hold['at']))}"
                     f"{' by ' + hold['by'] if hold['by'] else ''} · {ready}every launch waits in the queue until the restart"
                     f"{hold_ends(hold)} · flowkit-capacity restart-hold off lifts it")
    elif after:
        lines.append(f"restart hold · after the restart · every launch waits in the queue until {', '.join(after['names'])} "
                     f"{'is' if len(after['names']) == 1 else 'are'} back, a restore has run, or {clock(after['until'])} · "
                     f"flowkit-capacity restart-hold off lifts it")
    for c in data["chains"]:
        counts = f" · {c['kind']} {c['weight']}" if c["kind"] else ""
        if c["state"] == "hold" and c.get("with") and not c["weight"]:
            lines.append(f"chain yours · test hold until {clock(c['until'])} · with {c['with']}, counts 0")
            continue
        if c["state"] == "hold":
            lines.append(f"chain yours · test hold until {clock(c['until'])}{counts}"
                         + (f" · with {c['with']}" if c.get("with") else ""))
            continue
        if c.get("with"):
            counts = " · counted with your test hold"
        who = ", ".join(f"{s['name']} ({'stalled' if s['stalled'] else s['status']})" for s in c["sessions"])
        lines.append(f"chain {c['story'] or '-'} · {c['state']} · {c['tree']}" +
                     (f" · {who}" if who else f" · flowkit-spawn pid {c['pid']}") + counts)
    for r in data["resources"]:
        called = ", ".join(filter(None, [r.get("label"), r.get("kind")]))
        name = f"{r['name']} ({called})" if called else r["name"]
        build = f" · left by {r['left']['by']} at {clock(r['left']['at'])}: {r['left']['text']}" if r.get("left") else ""
        if not r["session"]:
            lines.append(f"resource {name} · free{left.get(r['name'], '')}{build}")
        elif r["session"] == ME:
            stop = f" · stopped {clock(r['stop']['at'])}" if r.get("stop") else ""
            lines.append(f"resource {name} · held for you until {clock(r['until'])} (test hold){stop}{build}")
        else:
            about = "".join(f" · {what} {span_words(r[k])}" for what, k in (("ready", "readyAbout"), ("free", "endsAbout")) if r[k])
            lines.append(f"resource {name} · held by {r['holder'] or r['session']}"
                         f"{' (' + r['story'] + ')' if r['story'] else ''} since {clock(r['since'])} ({r['why']}){serves_words(r)}{about}{build}")
    wait =load_config()["wait_minutes"] * 60 if data["queue"] else 0
    for q in sorted(data["queue"], key=lambda q: q["place"]):
        starts = q["startsAbout"]
        if starts and after:  # none starts before that hold is over
            starts = {"from": max(starts["from"], after["until"]), "to": max(starts["to"], after["until"])}
        lines.append(f"queue {'' if q['group'] == 'queue' else q['group'] + ' '}#{q['place']} {q['name']}"
                     f"{' (' + q['story'] + ')' if q['story'] else ''} · id={q['id']} · {q['why']}"
                     f"{' · needs ' + ', '.join(q['needs']) if q['needs'] else ''}{for_words(q)}"
                     f" · queued {clock(q['queued'])} by {q['by']}"
                     f"{' · ' + span_words(starts) if starts else ''}"
                     f"{' · priority from ' + clock(q['queued'] + wait) if q['group'] == 'queue' else ''}")
    for w in data["watches"]:
        more = f"{w['fix']['name']} {w['fix']['state']}" if w["state"] == "fixing" and w["fix"] else \
            w["waits"] or "" if w["state"] == "waiting-base" else \
            f"from {time.strftime('%Y-%m-%d %H:%M', time.localtime(w['at']))}" if w["state"] == "waiting-at" and w.get("at") else \
            "" if w["phase"] in ("", "pipeline") else w["phase"]
        lines.append(" · ".join(filter(None, [
            f"watch {w['name']}{' (' + w['story'] + ')' if w['story'] else ''}", w["state"] + (f" ({more})" if more else ""),
            w["sha"] and f"sha {w['sha'][:7]}", w["armed"] and f"armed {clock(w['armed'])}",
            w["polled"] and f"asked {clock(w['polled'])}: {w['answer']}", w["url"]])))
    return lines


def status(rows, t=None):
    """Drop what is over, write status.json and return it."""
    t = now() if t is None else t
    with lock():
        refresh(rows, t)
        write_status(rows, t)
    return status_data(rows, t)


def prompt_head(path):
    """A prompt's header: the lines before its first blank one; "" when it cannot be read."""
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return ""
    head = []
    for line in text.splitlines():
        if not line.strip():
            break
        head.append(line)
    return "\n".join(head)


def prompt_header(path):
    """The resources a prompt's `Needs:` line names (`none` is none) and the slices its `Left:`
    line says are left after this one (None without one), read from the header only."""
    head = prompt_head(path)
    needs = NEEDS.search(head)
    left = LEFT.search(head)
    return (names_arg([needs.group(1)]) - {"none", "-"} if needs else set()), (int(left.group(1)) if left else None)


def prompt_kind(path):
    """The kind of work a prompt's `Kind:` line names, in lower case ("" without one), read from
    the header only."""
    kind = KIND.search(prompt_head(path))
    return kind.group(1).lower() if kind else ""


def test_arg(text):
    """A test as a brief and the verbs name it, `<queue>#<item>`, as {queue, item}: the queue ends at the first `#`,
    the item at a `·`, which no item holds. None for what is not one."""
    m = TEST_ARG.fullmatch(text.strip())
    return {"queue": m.group(1), "item": m.group(2)} if m else None


def said_tests(words):
    """Whom words say a hold serves (a brief's `For-test:` lines, `take --for-test`), as (purpose, tests, the words that are
    neither a test nor `none`): `you` with each test once, `none` for that word alone, None where nothing is said."""
    tests, stray = [], []
    for word in words:
        test = test_arg(word)
        if test and test not in tests:
            tests.append(test)
        elif not test and word.strip().lower() != "none":
            stray.append(word.strip())
    return "you" if tests else "none" if len(stray) < len(words) else None, tests, stray


def prompt_tests(path):
    """said_tests of a prompt's `For-test:` lines, read from the header only."""
    return said_tests(FOR_TEST.findall(prompt_head(path)))


def prompt_ready_in(path):
    """The minutes a prompt's `Ready-in:` line says, from the header only, as (minutes, None); (None, its word) for one that is no whole
    number of them; (None, None) without the line."""
    said = READY_IN.search(prompt_head(path))
    word = said and said.group(1)
    return (int(word), None) if word and re.fullmatch(r"[1-9][0-9]{0,3}", word) else (None, word)


def same(a, b):
    return (a["queue"], a["item"]) == (b["queue"], b["item"])


def carried(tests, before):
    """tests, each with the result that before, the tests a chain's closer served, has for it."""
    return [{**test, **{"result": b["result"] for b in before if same(b, test) and b.get("result")}} for test in tests]


def whom(purpose, tests):
    """What a lease and a queue entry say of whom they serve: nothing for a brief that says nothing."""
    return {"purpose": purpose, "serves": tests} if purpose else {}


def serving(e):
    """Whom queued launch e serves, as (purpose, tests): its brief's `For-test:` lines as they read now, a line added or
    changed since the gate included; for a silent brief what its chain's closer handed it, and with the
    prompt gone what the gate read."""
    path = e.get("prompt") or ""
    purpose, tests, _ = prompt_tests(path)
    if purpose or os.path.isfile(path) and not e.get("handed"):
        return purpose, carried(tests, e.get("serves") or [])
    return e.get("purpose"), e.get("serves") or []


def ready_in(e):
    """The minutes queued launch e's brief says its devices take until they are ready (prompt_ready_in), as it reads now; with the prompt
    gone what the gate read."""
    path = e.get("prompt") or ""
    return prompt_ready_in(path)[0] if os.path.isfile(path) else e.get("ready_in")


def entries(flying=False):
    """The queued launches, oldest first: queue/<id>.json with its id. One the drain has started
    stays there in flight, its `flight` naming its launcher's pid, until `launched` deletes it or
    queues it again; such a one waits for nothing and is left out, and with flying those are the
    ones returned."""
    out = []
    for path in (state_dir() / "queue").glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if path.stem.isdigit() and isinstance(data, dict) and isinstance(data.get("flight"), dict) == flying:
            out.append({**data, "id": int(path.stem)})
    return sorted(out, key=lambda e: e["id"])


def prioritized(cfg, tree):
    """Whether a launch into tree is priority by its folder: tree, or its repository's main checkout,
    is a folder a `priority` line names, or lies below one."""
    folders = cfg.get("priority") or ()
    places = {os.path.realpath(tree), repo_of(tree)} if folders and tree else set()
    return any(p == f or p.startswith(f.rstrip(os.sep) + os.sep) for f in folders for p in places)


def group(cfg, e, t):
    """The part of the line queued launch e waits in at t (GROUPS): `watch` (a watch's launch),
    `first` (`start` put it first), `priority` (its own mark says so, else its folder: prioritized;
    or it has waited the wait limit: waited) or `queue`, the rest."""
    if e.get("watch"):
        return "watch"
    if e.get("first"):
        return "first"
    mark = e.get("priority")
    if (prioritized(cfg, e.get("tree") or "") if mark is None else mark) or waited(cfg, e, t):
        return "priority"
    return "queue"


def in_line(waiting, cfg, t):
    """Queued launches in the order the drain takes them at t: by their group (a watch's launches,
    those put first, priority, the rest), each in the order given (entries() gives the
    oldest first); but of those put first the ones the user pressed Prepare for lead (`pressed`), in the order of the presses."""
    def place(e):
        part = group(cfg, e, t)
        press = e.get("pressed") if part == "first" else None
        return GROUPS.index(part), not press, press["at"] if press else 0
    return sorted(waiting, key=place)


def deferred(t):
    """The tests the user put off (`defer`) whose time is still to come: a row each of queue, item, until, at and by."""
    try:
        data = json.loads((state_dir() / "deferred.json").read_text())
    except (OSError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict) and (d.get("until") or 0) > t] if isinstance(data, list) else []


def put_off(t, tests, row=None):
    """Under the lock: deferred.json without the rows of tests, and with row. Returns the rows it took out."""
    rows = deferred(t)
    out = [d for d in rows if any(same(d, test) for test in tests)]
    if out or row:
        write_json(state_dir() / "deferred.json", [d for d in rows if d not in out] + ([row] if row else []))
    return out


def held_back(waiting, t):
    """Those of the queued launches waiting whose brief says that they serve a test of the user's and that may not start now,
    whatever is free: id -> (`held`, until when). `away` (no time) while the user is away, or out and reachable from a phone (the
    awake flag, which their own Prepare since then passes: it is pressed at the computer), `snoozed`
    while one of its tests that is still to be tested is put off (deferred), to the latest of those times. A next slice that only
    goes on with its closer's tests (`handed`) is none. Every place that
    replays the queue's order asks here: such a launch is passed over, nobody waits behind it, and it wants none of its needs."""
    tests = {e["id"]: (e.get("pressed") or {}, serves) for e in waiting for purpose, serves in [serving(e)]
             if purpose == "you" and (not e.get("handed") or prompt_tests(e.get("prompt") or "")[0])}
    if not tests:
        return {}
    module, off, out = handoff(), deferred(t), {}
    away, awake = module.away_flag(), module.awake_at()
    for n, (press, serves) in tests.items():
        until = max((d["until"] for d in off for s in serves if same(d, s) and to_test(s)), default=None)
        if away or awake is not None and not (press.get("by") == "you" and press["last"] > awake):
            out[n] = "away", None
        elif until:
            out[n] = "snoozed", until
    return out


def resting(e, t):
    """Whether waiting entry e is not tried now: a try of it failed less than RETRY ago. An entry the drain holds back has `held` and a
    `retry` a day on as well, for a drain of before 0.53.0, which knows that alone and leaves it alone by it; to a newer one it says nothing."""
    return not e.get("held") and (e.get("retry") or 0) > t


def mark_held(e, held, t):
    """Under the lock: waiting entry e with that mark while it is held back (held: held_back's word), and without it once it is not.
    Returns e as it is then."""
    if held and (e.get("held") != held or (e.get("retry") or 0) < t + DAY / 2):
        e = {**e, "held": held, "retry": t + DAY}
    elif not held and e.get("held"):
        e = {k: v for k, v in e.items() if k not in ("held", "retry")}
    else:
        return e
    write_json(state_dir() / "queue" / f"{e['id']}.json", {k: v for k, v in e.items() if k != "id"})
    return e


def held_words(held):
    """What a launch held_back names waits for."""
    return f"{HELD} until " + ("you are back" if held[0] == "away" else f"{when(held[1])}: its test is put off")


def queued():
    """Whether anything is queued: one directory read, so an empty queue costs nothing."""
    try:
        return any(e.name.endswith(".json") for e in os.scandir(state_dir() / "queue"))
    except OSError:
        return False


def load_held():
    """Whether ~/.claude/load-hold is set and younger than 2 hours (its first line's ISO time, else
    the file's own), as flowkit-spawn reads it; FLOWKIT_IGNORE_HOLD skips it there and here."""
    path = claude_dir() / "load-hold"
    if os.environ.get("FLOWKIT_IGNORE_HOLD"):
        return False
    try:
        at = path.stat().st_mtime
        first = path.read_text(errors="replace").splitlines()[:1]
    except OSError:
        return False
    try:
        at = datetime.fromisoformat(first[0].strip().replace("Z", "+00:00")).timestamp()
    except (IndexError, ValueError):
        pass
    return time.time() - at < HOLD_STALE


def full(cfg, found, tree, story, kind="", weight=1):
    """Why a new chain of story in tree, counting weight as kind (weigh), has no room, or None: the
    weights counted on the machine, or in its repo, leave less of the slots than it needs, unless
    nothing else is counted there (within). A tree that already holds a counted chain of that story
    (a review beside a slice) needs no slot."""
    counted = [c for c in found if c["state"] != "stalled"]
    if any(c["tree"] == tree and c["story"] == story for c in counted):
        return None
    needs = f", {kind} needs {weight}" if kind else ""
    used = sum(c["weight"] for c in counted)
    if not within(used, weight, cfg["slots"]):
        return f"slots {used}/{cfg['slots']}{needs}"
    repo = main_checkout(tree)
    section = cfg["repos"].get(repo) or {}
    used = sum(c["weight"] for c in counted if c["repo"] == repo)
    if "slots" in section and not within(used, weight, section["slots"]):
        return f"repo slots {used}/{section['slots']}{needs}"
    return None


def waited(cfg, e, t):
    """Whether queued launch e has waited the wait limit (`wait_minutes`) at t, counted from when it
    was queued: one that waits for a slot then is passed by nobody."""
    return t - (e.get("queued") or t) >= cfg["wait_minutes"] * 60


def events():
    """capacity/log.jsonl, oldest first; a line that does not parse is skipped."""
    try:
        lines = (state_dir() / "log.jsonl").read_text(errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and isinstance(ev.get("t"), (int, float)):
            out.append(ev)
    return out


_REPO = {}


def repo_of(tree):
    """main_checkout, remembered: the log names trees long gone."""
    if tree not in _REPO:
        _REPO[tree] = main_checkout(tree) if os.path.isdir(tree) else os.path.realpath(tree)
    return _REPO[tree]


def starts(log_events):
    """Every slice start in the log, oldest first: a launch through the gate or a drained one, with
    its name, story, tree, repo, `Left:`, `Kind:` (logged as `work`) and the launcher that called the gate.
    A queued launch is drained again at every look while it waits or after a try that failed: the
    last `dequeue` of its id is its start."""
    queues = {ev.get("id"): ev for ev in log_events if ev["event"] == "queue"}
    last = {ev.get("id"): ev for ev in log_events if ev["event"] == "dequeue"}
    out = []
    for ev in log_events:
        if ev["event"] not in ("launch", "dequeue") or ev["event"] == "dequeue" and last[ev.get("id")] is not ev:
            continue
        q = queues.get(ev.get("id"), {}) if ev["event"] == "dequeue" else {}
        tree = ev.get("tree") or q.get("tree") or ""
        out.append({"t": ev["t"], "name": ev.get("name") or "", "story": ev.get("story") or "", "tree": tree,
                    "repo": ev.get("repo") or q.get("repo") or (repo_of(tree) if tree else ""),
                    "left": ev["left"] if "left" in ev else q.get("left"),
                    "work": ev.get("work") or q.get("work") or ""})
    return out


def slice_spans(log_events):
    """Seconds per slice, per repo: each span from a slice's start to its own gate call for
    the next slice (a launch or a queued successor, matched by launcher name, else by story), the
    minutes that call sat in a load hold taken off. A repo with fewer than MIN_SPANS spans is left
    out; a span over SPAN_MAX is a parked chain, not a slice."""
    ends = [ev for ev in log_events if ev["event"] in ("launch", "queue") and ev.get("by") == "chain"]
    spans = {}
    for s in starts(log_events):
        end = next((e for e in ends if e["t"] > s["t"] and (
            e["launcher"] == s["name"] if e.get("launcher") else s["story"] and e.get("story") == s["story"])), None)
        if end is None:
            continue
        span = end["t"] - (end.get("held") or 0) - s["t"]
        if 0 < span <= SPAN_MAX:
            spans.setdefault(s["repo"], []).append(span)
    return {repo: v for repo, v in spans.items() if len(v) >= MIN_SPANS}


def medians(log_events):
    """The median of each repo's slice_spans; slice_minutes stands in for a repo without."""
    return {repo: statistics.median(v) for repo, v in slice_spans(log_events).items()}


def sittings(log_events):
    """Seconds from `ready` to its end of each time something was staged for the user's test: their last result (`over`), the end of the
    wait for their Start (`no-start`), or its session's giving the devices back or closing. One whose session died, or whose devices the
    chain's next slice took over, says nothing."""
    took = {}
    for ev in log_events:
        if ev["event"] in ("over", "no-start", "release", "free") and ev.get("readyAt"):
            took.setdefault((ev.get("session"), ev["readyAt"]), ev["t"] - ev["readyAt"])
    return list(took.values())


def spread(took):
    """How long something takes, by how long it took before: the quartiles of took, so that half of them lie between the two ends. None
    with fewer than MIN_SPANS."""
    if len(took) < MIN_SPANS:
        return None
    low, _, high = statistics.quantiles(took, n=4, method="inclusive")
    return low, high


def measured(log_events):
    """What a forecast reads of the log: each repo's slice_spans, the latest start in each tree for each story, and the spread of the
    user's part of a hold (sittings)."""
    latest = {(os.path.realpath(s["tree"]), s["story"]): s for s in starts(log_events) if s["tree"]}
    return slice_spans(log_events), latest, spread(sittings(log_events))


def ready_hour(lease):
    """When the tests a hold serves will be on its devices, as its brief or its holder said (`estimate`), while they are not; None where
    nobody did."""
    return lease.get("estimate") if phase_of(lease) == "preparing" else None


def end_hour(lease, part):
    """When a session gives back what it holds, as far as somebody said it or the log measured it: held for its own check, as its brief or
    it itself said; held for the user's test, once that is ready plus the user's part (measured), which counts from `readyAt`. None for a
    hold that says nothing, and where one of the two is not known."""
    if lease.get("purpose") == "none":
        return lease.get("estimate")
    on = {"from": lease["readyAt"], "to": lease["readyAt"]} if lease.get("phase") else ready_hour(lease)
    return {"from": on["from"] + part[0], "to": on["to"] + part[1]} if on and part else None


def hours(cfg, found, held, waiting, t, past):
    """The hours of what is held and of what waits, each {from, to, overdue} or None where nobody knows it: of each lease of held when
    it is ready for the user (`readyAbout`: ready_hour) and when it is given back (`endsAbout`: end_hour; a repository's one checkout goes
    with its chain, so it has none), by name; of each queued launch when it starts (`startsAbout`) and, for one that serves the user, when
    it is ready then by its brief's `Ready-in:` (`readyAbout`), by id. A start is one forecast replayed with every span at its low and at its
    high end, the smaller and the larger of the two, which may cross: a longer wait lets another launch pass first. `overdue`: its end
    is past and it has not happened. None of it is ever the `until` of a hold."""
    def row(hour):
        return hour and {"from": hour["from"], "to": hour["to"], "overdue": hour["to"] < t}
    checkouts = {section.get("checkout") for section in cfg["repos"].values()}
    holds = {n: {"readyAbout": row(ready_hour(lease)), "endsAbout": None if n in checkouts else row(end_hour(lease, past[2]))}
             for n, lease in held.items()}
    stands = found is None or restart_hold(t) or load_held()  # nothing starts, until nobody knows when
    plans = [forecast(cfg, found, waiting, [], t, past=past, side=side) for side in (0, 1)] if waiting and not stands else []
    launches = {}
    for e in waiting:
        ends = [plan[("queue", e["id"])]["start"] for plan in plans]
        about = row({"from": min(ends), "to": max(ends)}) if ends and None not in ends else None
        minutes = ready_in(e) if about and not about["overdue"] and serving(e)[0] == "you" else None
        launches[e["id"]] = {"startsAbout": about, "readyAbout": row({"from": expected(minutes, about["from"])["estimate"]["from"],
                                                                      "to": expected(minutes, about["to"])["estimate"]["to"]}) if minutes else None}
    return holds, launches


def forecast(cfg, found, waiting, items, t, log_events=None, past=None, side=None):
    """When each queued launch, then each planned item, would start and be ready to test: drain's
    rules replayed (a watch's launches, then those put first, then priority, then the rest; a new chain
    needs room for its weight on the machine and in its repo, a tree already running needs none,
    nor does a continuation; every need free at once; a launch of a kind with a `cap` waits while
    the cap is reached, unless it went over the cap, and holds back nobody else, for a slot or a
    resource (capped); one that fits passes an earlier one that waits for a slot until that one has
    waited the wait limit (waited); nobody passes an earlier one that wants the same resource, and
    one that waits for a slot wants none until it fits; one that is held back starts no sooner than that ends, and
    never while nobody knows when (held_back); the order is the drain's at each moment, in_line) over the running
    chains' remaining slices (`Left:` of their latest start) at per-repo medians, each at the
    weight it counts now; the user's hold counted with a chain counts until the later of the two
    ends. Items are {name, tree, slices, needs} and, optionally, kind. Returns
    {("queue", id) or ("item", n): {start, ready, wave}}; wave 1 starts at t, and
    a start of None could not be placed. past: what the log says (measured), where the caller has it.
    side: one of the two replays of `hours`, with every span at its low (0) or its high (1) end, and of what somebody said or the log
    measured alone. A device goes free when its hold ends (end_hour), not with its chain, a repository's one checkout with its chain. What nobody
    knows the end of never ends: a hold that says nothing, a chain of a repo with no spans, or with no start in the log, and one that runs
    longer than its high end; nor does a launch start whose target is not there yet (`waits`). The first launch behind a hold that should
    be over by now starts when that was to end, in the past, and what comes behind it at no known hour."""
    spans, latest, part = past or measured(events() if log_events is None else log_events)
    med = {repo: statistics.median(v) if side is None else spread(v)[side] for repo, v in spans.items()}
    checkouts = {section.get("checkout") for section in cfg["repos"].values()}

    def per(repo):
        return med.get(repo, cfg["slice_minutes"] * 60 if side is None else math.inf)

    def over(s, m):  # when a running chain ends, whose latest start is s, at m a slice
        left = (s or {}).get("left") or 0
        if side is None:
            return max((s["t"] if s else t) + m, t + min(OVERDUE, m)) + left * m
        return math.inf if s is None or m == math.inf or side and s["t"] + m < t else max(s["t"] + m, t) + left * m

    def free(name, lease):  # when what a lease holds is free: the user's own hold and a stop under way say it
        if side is None or lease.get("until"):
            return lease.get("until") or t + cfg["slice_minutes"] * 60
        hour = None if name in checkouts else end_hour(lease, part)
        return hour["to" if side else "from"] if hour else math.inf
    held = leases()
    late = {n: free(n, lease) for n, lease in held.items() if side is not None and not lease.get("until") and n not in checkouts
            and (end_hour(lease, part) or {"to": t})["to"] < t}  # overdue: free since, and nobody knows when it is
    running, claimed, joined = [], set(), []
    for c in sorted(found or [], key=lambda c: c["state"] == "hold"):  # the hold last, after the chain it is counted with
        if c["state"] == "stalled":
            continue
        s, m = latest.get((c["tree"], c.get("story", ""))), per(c["repo"])
        end = max([c["until"], *joined]) if c["state"] == "hold" else over(s, m)
        if c.get("with") and c["state"] != "hold":
            joined.append(end)
        needs = held_by(c, held) if side is None else held_by(c, held) & checkouts
        claimed |= needs
        running.append({"end": end, "tree": c["tree"], "story": c.get("story", ""), "repo": c["repo"], "needs": needs,
                        "weight": c.get("weight", 1), "kinds": c.get("kinds", []), "state": c["state"],
                        "with": c.get("with")})
    others = [(n, math.inf if n in late else free(n, lease)) for n, lease in held.items() if n not in claimed]
    back = held_back(waiting, t)

    def rests(e):  # until when it is passed over
        until = (back[e["id"]][1] or math.inf) if e["id"] in back else 0
        return until if side is None else math.inf if e.get("waits") else max(until, e["retry"] if resting(e, t) else 0)
    pending = [{"key": ("queue", e["id"]), "tree": e.get("tree") or "", "story": e.get("story") or "",
                "held": rests(e), **({} if side is None else {"serves": whom(*serving(e)), "ready_in": ready_in(e)}),
                "needs": set(e.get("needs", [])),
                "slices": (e.get("left") or 0) + 1, "free": bool(e.get("continuation") or e.get("over_cap")),
                "over": bool(e.get("over_cap")), "work": e.get("work") or "", "queued": e.get("queued") or t,
                **{k: e[k] for k in ("watch", "first", "priority", "pressed") if k in e}} for e in waiting]
    pending += [{"key": ("item", n), "tree": i["tree"], "story": i.get("story") or "", "needs": set(i["needs"]),
                 "slices": max(i["slices"], 1),
                 "held": 0, "free": False, "over": False, "work": i.get("kind") or "", "queued": t} for n, i in enumerate(items)]
    for p in pending:
        p["repo"] = repo_of(p["tree"])
        p["weight"] = weigh(cfg, p["work"], p["needs"])[1]
        p["kinds"] = kinds_of(cfg, p["work"], p["needs"])

    def room(p):
        if p["free"] or any((r["tree"], r["story"]) == (p["tree"], p["story"]) for r in running):
            return True
        limit = (cfg["repos"].get(p["repo"]) or {}).get("slots")
        return within(sum(r["weight"] for r in running), p["weight"], cfg["slots"]) and (
            limit is None or within(sum(r["weight"] for r in running if r["repo"] == p["repo"]), p["weight"], limit))
    out, at, waves = {}, t, [t]
    while pending:
        running = [r for r in running if r["end"] > at]
        busy = {n for r in running for n in r["needs"]} | {n for n, until in others if until > at and not (at == t and n in late)}
        slot_wait, wanted = False, set()
        for p in in_line(pending, cfg, at):
            if p["held"] > at:
                continue
            cap = not p["over"] and capped(cfg, running, p["kinds"], p["tree"], p["story"])
            fits = p["free"] or not slot_wait and room(p)
            if not cap and fits and not p["needs"] & (busy | wanted):
                behind = p["needs"] & late.keys()
                ready = at + p["slices"] * (math.inf if behind else per(p["repo"]))
                running.append({"end": ready, "tree": p["tree"], "story": p["story"], "repo": p["repo"],
                                "needs": p["needs"] if side is None else p["needs"] & checkouts, "weight": p["weight"], "kinds": p["kinds"]})
                if side is not None:
                    hold = {**p["serves"], **expected(p["ready_in"], at)}
                    others += [(n, math.inf if behind else free(n, hold)) for n in p["needs"] - checkouts]
                busy |= p["needs"]
                if at not in waves:
                    waves.append(at)
                out[p["key"]] = {"start": max((late[n] for n in behind), default=at), "ready": ready, "wave": waves.index(at) + 1}
                pending.remove(p)
            else:
                slot_wait = slot_wait or not (fits or cap) and waited(cfg, p, at)
                wanted |= p["needs"] if fits and not cap else set()
        # where in_line's order may change, and where a launch that is held back is no more
        limits = [p["queued"] + cfg["wait_minutes"] * 60 for p in pending] + [p["held"] for p in pending if p["held"] < math.inf]
        later = [u for u in (*(r["end"] for r in running), *(u for _, u in others), *limits) if at < u < math.inf]
        if not pending or not later:
            break
        at = min(later)
    out.update({p["key"]: {"start": None, "ready": None, "wave": None} for p in pending})
    return out


def eta(cfg, found, waiting, entry, t):
    """When a launch about to be queued behind waiting would start: the forecast's, else one slice on; None while it is
    held back until nobody knows when."""
    entry = {**entry, "id": -1}
    start = forecast(cfg, found, [*waiting, entry], [], t)[("queue", -1)]["start"]
    if start is None and held_back([entry], t):
        return None
    return start if start is not None else t + cfg["slice_minutes"] * 60


def continues(me, story, tree):
    """Whether a launch by session me continues its own chain: me is a session of that story, or,
    named in no story file (a first slice started by hand), runs in the tree the launch goes to. A
    coordinator or a reporter never continues: what it launches is a chain of its own, as is what a
    session of another story launches."""
    name = me.get("name") or ""
    if not name or name.endswith("-report") or COORD_NAME.search(name) or name in coordinators():
        return False
    members = stories()[0]
    if name in members:
        return members[name] == story
    return bool(me.get("cwd")) and toplevel(me["cwd"]) == tree


def gate(rows, pid, tree, story, name, prompt, argv, me, over_cap=False, dry=False, t=None, held=0, watch="", forced="",
         waits="", creator="", about="", priority=None, asked=""):
    """flowkit-spawn's gate, before it types anything: (exit code, message). A launch that opens a
    new chain on a machine with no room for its weight (or while liveness is unknown) is queued,
    as is one whose needs are not all free, or one that would pass an earlier waiter, in the drain's
    order (in_line; but one that waits for a slot short of the wait limit, which a launch that fits
    passes: waited); a chain's own
    next slice never waits for a slot, and --over-cap skips the slot count. A launch of a kind with
    a `cap`, a chain's next slice too, is queued while that many chains of the kind run, unless it
    joins or follows one (capped); --over-cap skips that count as well, and a launch that waits for
    its kind's cap holds back no later one that does not. One that waits for a slot, by its own room
    or behind one that has waited the wait limit for one (outside its retry wait, which the drain
    skips), wants none of its needs until it has room (turn), so a later launch takes them meanwhile. The launch counts as
    its prompt's `Kind:` and what its needs imply (weigh); the kind goes on the log line, the
    marker and the queue entry as `work`. A `queue` and an `over-cap` log line name the chains
    counted then (holders). Resources are taken all or none, for
    `launch:<pid>`, before anything waits: a continuation's closer hands over what it holds only
    when every need is free at once; otherwise it gives back all it holds and the launch is queued
    holding nothing, so two closers never wait on each other. A launch that passes leaves the
    launching/<pid>.json marker for its slot until `launched` re-points or gives back. held: the
    seconds flowkit-spawn sat in a load hold first, logged so slice medians leave them out. watch:
    the arm a watch launches this for (a red's fix slice, an on-green prompt): its story's slot is
    back at once, logged `over-cap`, and a continuation whose closer holds a resource it waits for
    is queued behind it, so the fix runs in a one-checkout repository before the chain's next slice.
    forced: why flowkit-spawn could not start a launch the gate had let through (its story's lock
    stayed busy, its typed line never ran): it is queued whatever the room, as an entry that was
    tried once, for RETRY on. waits: what a forced launch waits for that was never tried (where it
    goes is not there and may not be made yet): queued the same, the word in its entry, no try
    counted. creator: who launched it, as flowkit-spawn writes it on the story's `> launched` line,
    kept in a queue entry for the launch the drain starts (spawn()), and so is about: what its task is
    for, for the story's `> about` line (flowkit-spawn --about). A launch whose story and name,
    or whose prompt file, a waiting entry has is refused, exit ALREADY, naming the entry and how
    `start` launches it now; a watch's launch and a forced one are not. priority: True or False, the
    launch's own mark for the queue's order (in_line), over its folder's, kept in its entry; a launch
    refused as queued already changes nothing, and is told what does. While the restart hold is in
    effect (restart_hold, and after a boot boot_hold) every launch is queued, a continuation and a
    watch's launch too, with why `restart hold` (a forced one keeps its own), and so is one that is held back
    (held_back) with that as its why; a launch waits for none ahead of it that is."""
    t = now() if t is None else t
    cfg = load_config()
    tree = toplevel(tree)
    needs, left = prompt_header(prompt) if prompt else (set(), None)
    stray = needs - declared(cfg)
    if stray:
        print(f"capacity: Needs names {', '.join(sorted(stray))}, not declared in {config_path()}: ignored",
              file=sys.stderr)
        needs -= stray
    one = checkout(cfg, tree)
    if one:
        needs.add(one)
    work = prompt_kind(prompt) if prompt else ""
    purpose, tests, stray = prompt_tests(prompt) if prompt else (None, [], [])
    minutes, odd = prompt_ready_in(prompt) if prompt else (None, None)
    for line in [f"For-test: {word} is not <queue>#<item>: ignored" for word in stray] + unlined(tests) + (
            [] if odd is None else [f"Ready-in: {odd} is no whole number of minutes: ignored"]):
        print(f"capacity: {line}", file=sys.stderr)
    if work and cfg["weights"] and work not in cfg["weights"]:
        print(f"capacity: Kind: {work} has no weight line in {config_path()}: counted as unmarked", file=sys.stderr)
    elif prompt and not work and cfg["weights"]:
        print(f"capacity: {prompt} has no Kind: line in its header: counted as unmarked", file=sys.stderr)
    sid = me.get("sessionId")
    cont = continues(me, story, tree)
    by = "watch" if watch else "chain" if cont else "coordinator" if me.get("name") and (
        COORD_NAME.search(me["name"]) or me["name"] in coordinators()) else "user"
    over_cap = over_cap or bool(watch)
    after = boot_hold(rows, t)  # read only, so before the lock
    with lock():
        if not dry:
            refresh(rows, t)
        found = chains(rows, t, cfg=cfg)
        waiting = entries()
        leased = leases()
        mine = {n for n, lease in leased.items() if sid and lease["session"] == sid}
        # a next slice that takes over a device its closer held for a test of the user's goes on with that test; its
        # repository's checkout, which every slice takes, is no device
        before = next((leased[n]["serves"] for n in sorted(needs & mine - {one}) if leased[n].get("purpose") == "you"), []) if cont else []
        before = [{k: v for k, v in test.items() if k != "readyAt"} for test in before]
        handed = bool(before) and not purpose
        serves = whom("you", before) if handed else whom(purpose, carried(tests, before))
        back = held_back([*waiting, {"id": 0, "handed": handed, **serves}], t)  # 0: this launch
        if any(leased[n].get("phase") for n in needs & mine) and any(same(a, b) for a in serves.get("serves", []) for b in before):
            back.pop(0, None)  # its closer has the test on the devices now: giving them back would take it from the user
        twin = None if watch or forced else next((
            e for e in in_line(waiting, cfg, t) if (e.get("story"), e.get("name")) == (story, name)
            or prompt and e.get("prompt") and os.path.realpath(e["prompt"]) == os.path.realpath(prompt)), None)
        if twin:
            start = forecast(cfg, found, waiting, [], t)[("queue", twin["id"])]["start"] or twin.get("eta") or t
            start = max(start, after["until"]) if after else start
            said = held_words(back[twin["id"]]) if twin["id"] in back else f"~{clock(start)}"
            return ALREADY, (f"already queued as id={twin['id']} (#{in_line(waiting, cfg, t).index(twin) + 1}, {said}): "
                             f"flowkit-capacity start {twin['id']} launches it {'first then' if twin['id'] in back else 'now'}"
                             + ("" if priority is None else
                                f"; flowkit-capacity priority {twin['id']} {'on' if priority else 'off'} sets its group"))
        if work == "test" and not serves and "test" in implied(cfg, needs):
            print(f"capacity: {prompt} has no For-test: line in its header: whose test its devices are for is not said", file=sys.stderr)
        mark = {} if priority is None else {"priority": priority}
        new = {"tree": tree, "story": story, "queued": t, **({"watch": watch} if watch else {}), **mark}
        line = in_line([*waiting, new], cfg, t)
        ahead = line[:next(n for n, e in enumerate(line) if e is new)]  # the launches before this one in line
        earlier = [e for e in ahead if e["id"] not in back]  # and those of them it may have to wait for
        def on_cap(e):  # a queued launch that waits for its kind's cap now, which holds back nobody (turn)
            return not e.get("over_cap") and found is not None and bool(capped(
                cfg, found, kinds_of(cfg, e.get("work") or "", e.get("needs", [])), e.get("tree") or "", e.get("story") or ""))
        def on_slots(e):  # one that waits for a slot now, by its own room, which wants none of its needs (turn)
            return not (e.get("continuation") or e.get("over_cap")) and (found is None or bool(full(
                cfg, found, e.get("tree") or "", e.get("story") or "", *weigh(cfg, e.get("work") or "", e.get("needs", [])))))
        def passable(e):  # one that waits for a slot now, short of the wait limit: a launch that fits passes it
            return found is not None and not waited(cfg, e, t) and on_slots(e)
        why = forced or ("restart hold" if restart_hold(t) or after else held_words(back[0]) if 0 in back else None)
        if not why:
            room = None
            if not cont:
                room = "claude agents did not answer" if found is None else full(cfg, found, tree, story, *weigh(cfg, work, needs))
            if room is None and found is not None:
                room = capped(cfg, found, kinds_of(cfg, work, needs), tree, story, sid if cont else None)
            if room is None and not cont and any(not e.get("continuation") and not on_cap(e) and not passable(e)
                                                 for e in earlier):
                room = "behind the queue"  # nobody passes an earlier launch, but one that waits for its kind's cap or a slot
            if room and over_cap:
                if not dry:
                    log("over-cap", t, name=name, story=story, tree=tree, why=room, chains=holders(found, leased),
                        **({"watch": watch} if watch else {}))
            else:
                why = room
        slot_wait, wanted = False, set()
        for e in earlier:  # in line, as the drain: behind one that has waited the limit for a slot, none has room
            if on_cap(e):
                continue
            if on_slots(e) or slot_wait and not (e.get("continuation") or e.get("over_cap")):
                slot_wait = slot_wait or not resting(e, t) and waited(cfg, e, t)
            else:
                wanted.update(e.get("needs", []))
        busy = {n: leased[n] for n in needs if n in leased and not (cont and n in mine)}
        later = sorted(n for n in needs - set(leased) if n in wanted)
        left_on = {sid: (leased[n], "closed") for n in mine if leased[n].get("phase")} if cont else {}  # went() says what is left on them
        fixes, put = ({n for e in waiting if e.get(mark) and e["id"] not in back for n in e.get("needs", [])} for mark in ("watch", "first"))
        first = sorted(needs & mine & (fixes | put)) if cont else []  # no hand-over past a watch's launch, nor one `start` put first
        one_ahead = "a watch's launch" if set(first) & fixes else "a launch put first"
        if not why and (busy or later or first):
            why = "; ".join(filter(None, [busy and f"busy: {busy_line(busy)}",
                                          later and f"{', '.join(later)} wanted by an earlier launch",
                                          first and f"{', '.join(first)} goes to {one_ahead} first"]))
        if why:
            position = len(ahead) + 1
            start = eta(cfg, found, waiting, {"tree": tree, "story": story, "needs": needs, "left": left, "continuation": cont,
                                              "over_cap": over_cap, "work": work, "watch": watch, **mark, **serves,
                                              "handed": handed}, t)
            start = max(start, t + RETRY) if forced and start else start
            shown = max(start, after["until"]) if after and start else start  # the hold after a boot floors the time shown alone
            place = f"QUEUED #{position}" + (f", ~{clock(shown)}" if shown else "")
            if dry:
                return 0, f"{place} · {why} (dry run: nothing queued)"
            if cont and mine:
                for n in sorted(mine):
                    (state_dir() / "resources" / f"{n}.json").unlink(missing_ok=True)
                    log("release", t, resource=n, session=sid, holder=leased[n].get("name", ""),
                        since=leased[n].get("taken"), why="queued successor")
            seq_path = state_dir() / "queue" / ".seq"
            try:
                seq = int(seq_path.read_text()) + 1
            except (OSError, ValueError):
                seq = max([e["id"] for e in waiting + entries(True)], default=0) + 1
            write_json(seq_path, seq)
            write_json(state_dir() / "queue" / f"{seq}.json",
                       {"name": name, "story": story, "tree": tree, "prompt": prompt, "argv": argv,
                        "needs": sorted(needs), "left": left, "continuation": cont, "queued": t, "by": by,
                        "over_cap": over_cap, "launcher": me.get("name") or "", "why": why, "eta": start,
                        "work": work, **({"watch": watch} if watch else {}), **({"creator": creator} if creator else {}), **mark,
                        **({"about": about} if about else {}), **({"asked": asked} if asked else {}),
                        **serves, **({"handed": True} if handed else {}), **({"ready_in": minutes} if minutes else {}),
                        **({"retry": t + RETRY, **({"waits": waits} if waits else {"tries": 1})} if forced else {}),
                        **({"held": back[0][0], "retry": t + DAY} if 0 in back else {})})
            log("queue", t, id=seq, name=name, story=story, tree=tree, needs=sorted(needs), why=why, by=by,
                repo=repo_of(tree), left=left, launcher=me.get("name") or "", held=held, eta=start, work=work,
                chains=holders(found, leased), **({"watch": watch} if watch else {}), **({"waits": waits} if waits else {}))
            went(left_on)
            write_status(rows, t)
            return QUEUED, f"{place} · id={seq} · {why}"
        kind = "continuation" if cont else "watch launch" if watch else "new chain"
        if dry:
            return 0, f"{kind}{', takes ' + ', '.join(sorted(needs)) if needs else ''}"
        reserve(pid, tree, story, name, needs, t, sid if cont else None, work, {**serves, **expected(minutes, t)})
        went(left_on)
        log("launch", t, name=name, story=story, tree=tree, needs=sorted(needs), kind=kind, by=by,
            repo=repo_of(tree), left=left, launcher=me.get("name") or "", held=held, work=work,
            **({"watch": watch} if watch else {}))
        write_status(rows, t)
    return 0, kind


def reserve(pid, tree, story, name, needs, t, closer=None, work="", serves=None):
    """Under the lock: the launching/<pid>.json marker (with the launch's kind of work), and needs
    leased to launch:<pid> (the closer's own leases among them handed over), their build notes gone.
    serves: whose tests the launch serves (whom) and when they will be ready (expected), on each lease; what a closer had staged is not,
    nor its estimate: its successor says so."""
    write_json(state_dir() / "launching" / f"{pid}.json", {"tree": tree, "story": story, "name": name, "work": work})
    for n in sorted(needs):
        write_json(state_dir() / "resources" / f"{n}.json",
                   {"session": f"{LAUNCH}{pid}", "name": name, "story": story, "tree": tree, "taken": t, "why": "launch",
                    **(serves or {})})
        log("take", t, resource=n, session=f"{LAUNCH}{pid}", holder=name, why="launch",
            **({"from": closer} if closer else {}), **({"purpose": serves["purpose"]} if (serves or {}).get("purpose") else {}))
    unleave(needs)


def launched(rows, pid, name=None, t=None, queued=None, waits=None):
    """After flowkit-spawn: with the new session's name (it printed SPAWNED), what launch:<pid>
    holds goes to that session's id; without, or when `claude agents` does not list it, it goes
    back. The launching/ marker goes either way: the session, once listed, holds its own slot. A
    drained launch's queue entry, in flight under that pid, goes with the name and is queued again
    without (requeue). A lease that says nothing of whom it serves (a drain of 0.51.0 or older wrote
    it) gets it from that entry. queued: the id of the entry a drained launch gives back; when that entry is
    in the queue no longer and nothing queued it again, the launch is lost: exit code LOST, the
    reason the message's last line. waits: (what, why) of a drained launch that was not tried,
    since where it goes is not there yet: queued again with no try counted."""
    t = now() if t is None else t
    holder_id = f"{LAUNCH}{pid}"
    row = next((r for r in sorted(rows or [], key=lambda r: r.get("startedAt") or 0, reverse=True)
                if name and r.get("name") == name and r.get("pid")), None)
    lost = ""
    with lock():
        e = next((e for e in entries(True) if str(e["flight"].get("pid")) == str(pid)), None)
        if name and e:
            (state_dir() / "queue" / f"{e['id']}.json").unlink(missing_ok=True)
        elif not name:
            if e is None:  # a drain of 0.18.0 or older deleted the entry and left a copy in the marker
                with contextlib.suppress(OSError, ValueError):
                    e = json.loads((state_dir() / "launching" / f"{pid}.json").read_text()).get("entry")
            back = False
            try:
                back = requeue(e, t, waits)
            except OSError as err:  # still in flight: refresh() tries again once this launcher is gone
                print(f"capacity: queue entry {e['id']} not queued again: {err}", file=sys.stderr)
            if queued is not None and not back and not (state_dir() / "queue" / f"{queued}.json").exists():
                lost = f"\nqueue entry {queued} is gone: not queued again"
        held = {n: lease for n, lease in leases().items() if lease["session"] == holder_id}
        serves = whom(*serving(e)) if e else {}
        for n, lease in sorted(held.items()):
            if row:
                write_json(state_dir() / "resources" / f"{n}.json", {**serves, **lease, "session": row["sessionId"]})
                log("repoint", t, resource=n, session=row["sessionId"], holder=name)
            else:
                (state_dir() / "resources" / f"{n}.json").unlink(missing_ok=True)
                log("release", t, resource=n, session=holder_id, holder=lease.get("name", ""),
                    since=lease.get("taken"), why="launch failed" if not name else "session not listed")
        (state_dir() / "launching" / f"{pid}.json").unlink(missing_ok=True)
        write_status(rows, t)
    msg = (f"{'handed ' + ', '.join(sorted(held)) + ' to ' + name if row else 'released ' + ', '.join(sorted(held))}"
           if held else "held nothing")
    return LOST if lost else 0, msg + lost


def requeue(e, t, waits=None):
    """Under the lock: a drained launch whose flowkit-spawn ended with no session (e: its entry, in
    flight) waits in the queue again under its id, keeping its place, tried again RETRY on;
    the first line that try printed is the reason, in the log and, at the first failure, the story
    file. After RETRY_TRIES failed tries it leaves the queue, and its start is the user's, behind a
    step of the story file (give_up, once the lock is given back), and they are told. waits: (what, why) of a launch that was not tried, since where it goes is not there
    yet: no try is counted, however long that lasts; the entry keeps the word as `waits`, and the
    story file says why once per word. Returns whether there was an entry to do that with."""
    if not isinstance(e, dict) or not isinstance(e.get("id"), int):
        return False
    if waits:
        what, why = waits
        write_json(state_dir() / "queue" / f"{e['id']}.json",
                   {**{k: v for k, v in e.items() if k not in ("id", "log_at", "flight")}, "retry": t + RETRY, "why": why,
                    "waits": what})
        log("wait", t, id=e["id"], name=e.get("name", ""), story=e.get("story", ""), why=why, waits=what, retry=t + RETRY)
        if e.get("waits") != what:
            story_note(e.get("story", ""), f"> queued {e.get('name', '')} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))} · {why}")
        return True
    flight = e.get("flight") if isinstance(e.get("flight"), dict) else e
    why = ""
    with contextlib.suppress(OSError):
        with open(state_dir() / "launched" / f"{e['id']}.log", errors="replace") as f:
            f.seek(flight.get("log_at") or 0)
            why = next((line.strip() for line in f if line.strip()), "")
    why = why or "no session came up"
    tries = (e.get("tries") or 0) + 1
    name, story, when = e.get("name", ""), e.get("story", ""), time.strftime("%Y-%m-%d %H:%M", time.localtime(t))
    if tries >= RETRY_TRIES:
        (state_dir() / "queue" / f"{e['id']}.json").unlink(missing_ok=True)
        log("give-up", t, id=e["id"], name=name, story=story, why=why, tries=tries)
        story_note(story, f"> launch failed {name} · {when} · {why} · {tries} tries, not queued again")
        _GIVEN_UP.append((e, why, tries, t))
        _TELL.append(f"{name}: its launch failed {tries} times ({why}); not queued again")
        return True
    entry = {k: v for k, v in e.items() if k not in ("id", "log_at", "flight", "waits")}
    write_json(state_dir() / "queue" / f"{e['id']}.json",
               {**entry, "tries": tries, "retry": t + RETRY, "why": f"launch failed: {why}"})
    log("requeue", t, id=e["id"], name=name, story=story, why=why, tries=tries, retry=t + RETRY)
    if tries == 1:
        story_note(story, f"> launch failed {name} · {when} · {why} · queued again, tried every {RETRY // 60} min")
    return True


def story_note(story, line):
    """A line appended to the story's file, as flowkit-spawn's own `> queued` and `> launched`."""
    if story:
        with contextlib.suppress(OSError):
            with open(claude_dir() / "stories" / f"{story}.md", "a") as f:
                f.write(line + "\n")


# ---- a section a script writes into a story's file: a watch's end (watch.py), a launch given up ----

def handoff():
    """handoff.py, for its reader of the story files' FOR ME steps, which the board's tests hold it to."""
    spec = importlib.util.spec_from_file_location("flowkit_handoff", Path(__file__).resolve().parent / "handoff.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parts(happened, why, todo, expect):
    """A FOR ME step's four parts from the writer's own facts, each on an indented line under the step's
    one line (the handoff README's "A step in four parts"), with a full stop unless it ends in one, in
    a link or in a command, which a full stop would break."""
    return "".join(f"\n   {label}: {text}" + ("" if re.search(r"(?:[.!?`]|https?://\S+)$", text) else ".")
                   for label, text in (("What happened", happened), ("Why you", why), ("What to do", todo), ("What to expect", expect)))


def plain(what):
    """What happened, for a step's one line: no aside in brackets, no path, and after a `; ` no reason
    behind a `: ` (What happened: keeps it whole)."""
    what = re.sub(r"(?: in)? (?:/|~/)\S*?(?=[.,:;]?(?:\s|$))", "", re.sub(r" *[(][^()]*[)]", "", what))
    first, said, rest = what.partition("; ")
    return (first + said + rest.split(": ", 1)[0]).rstrip(" :;.")


def start_step(head, happened, why, todo, name, prompt, expect):
    """The FOR ME step that holds the start of a session the user decides on: its one line, its four parts and
    `Starts: <name>`, by which marking it done starts the session (handoff.py's STEP_STARTS). Nothing could start
    one whose saved prompt is gone: its step says so and holds no start."""
    if not os.path.isfile(prompt):
        return f"{head}." + parts(happened, why, f"{name}'s saved prompt, `{prompt}`, is gone, so nothing can start it: decide "
                                  "whether it needs a new one, then mark this done", f"nothing starts once this is marked done; {expect}")
    return f"{head}." + parts(happened, why, f"{todo}; once {name} may start, mark this done; if it is not wanted any more, run "
                              f"`flowkit-start discard {name}` first", f"{name} starts once this is marked done; {expect}") \
        + f"\n   Starts: {name}"


def start_lines(name, prompt, repo, model, effort, why):
    """How a section leaves a session's start to the user, as a close writes it: `Next: pending`, `Prompt:` and `Waits:`,
    by which handoff.py (waits) keeps it. `Next: none` where the saved prompt is gone (start_step)."""
    if not os.path.isfile(prompt):
        return ["Next: none"]
    launch = " ".join(filter(None, [f"cd {shlex.quote(repo)} && claude -n {name}", model and f"--model {model}",
                                    effort and f"--effort {effort}", f"\"$(cat {shlex.quote(prompt)})\""]))
    return [f"Next: pending {name}", f"Prompt: {prompt} — launch: {launch}", f"Waits: {' '.join(why.split())}"]


def give_up(e, why, tries, t):
    """The section of a queued launch that left the queue after its last failed try (e: its entry), in its story's
    file: one step, `Look at why <session> does not start: …`, holds the start, which waits for the user again.
    It stands under the queue's own name for the launch, `queue-<id>`, and has a `Watch:` line as a watch's has:
    under the session's name, or as a close, it would read as that session's end."""
    name, story, prompt, argv = e.get("name") or "", e.get("story") or "", e.get("prompt") or "", e.get("argv") or []
    given = lambda flag: argv[argv.index(flag) + 1] if flag in argv[:-1] else ""
    if not name or not story:
        return
    repo, why = given("--repo") or e.get("tree") or "", why.rstrip(" :")
    step = start_step(f"Look at why {name} does not start: {plain(why.split('; ')[0])}",
                      f"the launch queue tried {name} {tries} times, {RETRY // 60} minutes apart, and no session came up; the last "
                      f"try said: {why}", "the queue gives a launch up after that, and what stops this one it cannot clear",
                      f"clear that in `{repo}`", name, prompt, "where it still cannot start, you are told why")
    record(story, "\n".join([f"## queue-{e['id']} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))}",
                             f"Watch: {name} not started after {tries} tries {clock(t)}",
                             *start_lines(name, prompt, repo, given("--model"), given("--effort"),
                                          f"the launch queue gave it up after {tries} tries: {why}"),
                             "DONE - nothing new", f"FOR ME - {step}", f"OPEN - {name} has not started: {why}",
                             f"LEFT - see the close that launched {name}"]))


def record(story, text, env=None, quiet=False):
    """A section into a story's file through `handoff.py record`: the reporter's doorbell, the start it leaves to
    the user and the drain are record's. One that fails still leaves the section, appended, and keeps that start.
    `quiet`: the section alone, appended."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if not quiet and subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "handoff.py"), "record", story], input=text + "\n",
                          capture_output=True, text=True, timeout=300, env=env).returncode == 0:
            return
    path = claude_dir() / "stories" / f"{story}.md"
    with contextlib.suppress(OSError):
        if not path.exists() or "\n".join(text.split("\n", 2)[:2]) not in path.read_text(errors="replace"):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                f.write(f"\n{text}\n")
    if quiet:
        return
    with contextlib.suppress(Exception):  # whatever record fell over: what can be kept of the start is kept
        handoff().waits(story, re.sub(r"\s*\(.*\)\s*$", "", HEADING.match(text).group(1)), text)


def spawn(entry):
    """Launches a queued entry as a detached flowkit-spawn with its argv; its output goes to
    capacity/launched/<id>.log. Who launched it (the entry's `creator`) goes in LAUNCHED_BY and what
    its task is for (`about`) in LAUNCH_ABOUT, and who asked for it (`asked`) in LAUNCH_ASKED, which
    a flowkit-spawn of a release before reads past, as it would not an option. Returns the pid."""
    out = state_dir() / "launched" / f"{entry['id']}.log"
    out.parent.mkdir(parents=True, exist_ok=True)
    tool = Path(__file__).resolve().parent.parent / "bin" / "flowkit-spawn"
    env = {k: v for k, v in os.environ.items() if k not in (LAUNCHED_BY, LAUNCH_ABOUT, LAUNCH_ASKED)}
    if entry.get("creator"):
        env[LAUNCHED_BY] = entry["creator"]
    if entry.get("about"):
        env[LAUNCH_ABOUT] = entry["about"]
    if entry.get("asked"):
        env[LAUNCH_ASKED] = entry["asked"]
    with open(out, "a") as f:
        proc = subprocess.Popen([str(tool), "--from-queue", str(entry["id"]), *entry["argv"]],
                                stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                cwd=entry["tree"] if os.path.isdir(entry.get("tree") or "") else None,
                                start_new_session=True, env=env)
    return proc.pid


def turn(e, t, cfg, found, held, wanted, slot_wait, gap=None):
    """The drain's step for one queued entry, under the lock, which `start` takes too: the entry
    starts when it has room (a continuation and an entry over the cap need none; another needs a
    slot, and no earlier entry that has waited the wait limit for one), its kind's `cap` is not reached (capped; an entry
    over the cap skips it) and none of its needs is held or wanted by an
    earlier entry. It then runs as a detached flowkit-spawn, its entry kept in flight under that pid
    (`at` saying since when), its marker and leases written for the pid, a tied test-queue line set
    running, and found counting it. Returns (the pid, None while it waits; its room, true while it
    waits for its kind's cap, which holds back nobody for a slot; its needs, none while it waits for
    its cap or for room, so it holds back nobody for a resource either). A test-queue line is tied by `testq set
    --launch`, and by the brief's `For-test:` while it says `queued`: a served line that says anything else keeps it."""
    needs = set(e.get("needs", []))
    # the kind as the prompt says it now, a line added or changed since the gate included
    work = prompt_kind(e["prompt"]) if os.path.isfile(e.get("prompt") or "") else e.get("work") or ""
    kind, weight = weigh(cfg, work, needs)
    kinds = kinds_of(cfg, work, needs)
    if not e.get("over_cap") and found is not None and capped(cfg, found, kinds, e["tree"], e.get("story", "")):
        return None, True, set()
    room = e.get("continuation") or e.get("over_cap") or (
        found is not None and not slot_wait and full(cfg, found, e["tree"], e.get("story", ""), kind, weight) is None)
    if not room or needs & (held | wanted):
        return None, room, needs if room else set()
    out = state_dir() / "launched" / f"{e['id']}.log"
    at = out.stat().st_size if out.exists() else 0
    pid = spawn(e)
    # retry: a drain of 0.18.0 or older, which knows no flight, leaves it alone as well
    write_json(state_dir() / "queue" / f"{e['id']}.json",
               {**{k: v for k, v in e.items() if k != "id"}, "flight": {"pid": pid, "log_at": at, "at": t}, "retry": t + DAY})
    serves = whom(*serving(e))
    reserve(pid, e["tree"], e.get("story", ""), e.get("name", ""), needs, t, work=work, serves={**serves, **expected(ready_in(e), t)})
    log("dequeue", t, id=e["id"], name=e.get("name", ""), story=e.get("story", ""), pid=pid,
        waited=round(t - (e.get("queued") or t)), tree=e["tree"], repo=repo_of(e["tree"]),
        left=e.get("left"), gap=None if gap is None else round(min(gap, t - (e.get("queued") or t))),
        work=work, **({"watch": e["watch"]} if e.get("watch") else {}))
    tie, served = ties().get(e.get("name")), [(test["queue"], test["item"]) for test in serves.get("serves", [])]
    lines = [(tie["story"], tie["item"])] if tie and (tie["story"], tie["item"]) not in served else []
    lines += [line for line in served if line_stage(*line) == "queued"]
    if lines:
        m = medians(events()).get(repo_of(e["tree"]), cfg["slice_minutes"] * 60)
        for queue, item in lines:
            testq_set(queue, item, t, state="running", eta=t + ((e.get("left") or 0) + 1) * m)
    if tie:
        tie_launch(e["name"], None)
    if found is not None:
        found.append({"tree": e["tree"], "repo": main_checkout(e["tree"]), "story": e.get("story", ""),
                      "state": "launching", "weight": weight, "kinds": kinds})
    return pid, room, needs


def drain(rows, t=None, ending=()):
    """Under the lock, in line (a watch's launches, then those `start` put first, then priority, then
    the rest, each oldest first): launches every queued entry whose slot (a continuation needs none) and needs are free
    (turn), unless a load hold or the restart hold (after a boot too: boot_hold) is set. An entry that fits passes an earlier one
    that waits for a slot, until that one has waited the wait limit (waited); it never passes one
    that waits for a resource it needs too; one that waits for a slot wants none of its needs until
    it has room (turn); one that is held back waits for nothing here, and nobody behind it (held_back). Its marker and leases are written for the
    new flowkit-spawn's pid before the lock goes, so the next gate counts them, and its entry stays
    in the queue in flight under that pid (entries) until `launched` has the session's name: a
    launcher that ends any other way leaves it to be queued again. ending: session
    ids whose close is being recorded right now (still busy). Returns the launched entries."""
    t = now() if t is None else t
    if not queued():
        return []
    gap = drain_gap(t)
    if load_held() or restart_hold(t) or boot_hold(rows, t):
        return []
    cfg = load_config()
    started = []
    with lock():
        refresh(rows, t)
        found = chains(rows, t, ending, cfg)
        held = set(leases())
        slot_wait, wanted, waiting = False, set(), entries()
        back = held_back(waiting, t)
        for e in in_line(waiting, cfg, t):
            e = mark_held(e, back.get(e["id"], (None,))[0], t)
            if e["id"] in back or resting(e, t):
                continue
            pid, room, needs = turn(e, t, cfg, found, held, wanted, slot_wait, gap)
            if pid is not None:
                held |= needs
                started.append({**e, "pid": pid})
            else:
                slot_wait = slot_wait or not room and waited(cfg, e, t)
                wanted |= needs
        write_status(rows, t)
    return started


def pick(which):
    """The queued launch `start` and `drop` name, waiting or in flight: by its id, or by the name of
    exactly one. (entry, None), else (None, why not, with the ids queued now)."""
    every = sorted(entries() + entries(True), key=lambda e: e["id"])
    hits = [e for e in every if (str(e["id"]) == which if which.isdigit() else e.get("name") == which)]
    if len(hits) == 1:
        return hits[0], None
    why = (f"{len(hits)} queued launches are named {which}" if hits else
           f"no queued launch has id {which}" if which.isdigit() else f"no queued launch is named {which}")
    listed = ", ".join(f"id={e['id']} {e.get('name', '')}" for e in every) or "none"
    return None, f"{why}; queued now: {listed}"


def runner(me):
    """Who runs a command, as a story's `> launched` line names its launcher: `<name> (<session
    id>)`, `a session (<session id>)` when its name is not one word, `you` outside a session."""
    sid, name = me.get("sessionId"), me.get("name") or ""
    return f"{name} ({sid})" if sid and re.fullmatch(r"\S+", name) else f"a session ({sid})" if sid else "you"


def rig_of(test, cfg, t):
    """The queued launch that serves test: one on its way, else the first in line; None without one."""
    return next((e for e in entries(True) + in_line(entries(), cfg, t) if any(same(test, s) for s in serving(e)[1])), None)


def holds_for(test, held):
    """The hold that serves test and is nearest to it, where it has not passed: (how near, its line). 2: the test is on its
    devices or will be; 1: it failed there, so its session may bring it back, and a queued launch may be the one that does;
    0: its session was told that nobody started (`unheard`) and gives them back, or there is none (its line "")."""
    near = [(0 if lease.get("unheard") else 1 if s.get("result") else 2, f"{n} is held by {lease.get('name') or lease['session']}{serves_words(lease)}")
            for n, lease in held.items() for s in lease.get("serves") or [] if same(test, s) and s.get("result") != "passed"]
    return max(near, key=lambda x: x[0], default=(0, ""))


def start(rows, which, me, t=None, test=None, saved=None):
    """`start <id|name>`: a queued launch goes now, over the cap and first in line. Under the lock,
    refused without it, the entry gets `over_cap` and `first` and loses its retry wait, and it
    launches at once when the drain's own step would (turn): none of its needs held, or wanted by
    an entry ahead of it in line (a watch's launch). When a held need, the restart hold (after a boot too), a load hold
    or a `waits` stands in the way, or the launch is held back (held_back), it launches nothing and says what it waits for and when, exit
    QUEUED: it starts first once that is gone. An entry already in flight gets the two marks in its
    file, so a requeue keeps them, and says since when it launches. Logged as `start`, and as
    `over-cap` with the chains counted when it had no slot or its kind's cap was reached. (exit code, message).
    test, in which's place, is `prepare`'s: the launch that serves it (rig_of) goes so, logged as `prepare`, and its entry keeps the
    user's press (`pressed`: when, which is its place, by whom last and when, what it takes to undo it, and saved, the saved start it was); no test it serves is put off any more. A
    hold that has the test or will have it (holds_for) is the answer, exit 0, and with none and no such launch it is NO_RIG."""
    t = now() if t is None else t
    cfg = load_config()
    after = boot_hold(rows, t)  # read only, so before the lock
    with lock(float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10)) as got:
        if not got:
            return 1, "capacity: the lock stayed busy: nothing was started; run it again"
        refresh(rows, t)
        if test:
            e, (near, on) = rig_of(test, cfg, t), holds_for(test, leases())
            if near == 2 and not (e and e.get("flight")):
                if put_off(t, [test]):  # the press ends what put the test off here too, or its holder's next slice would be held back for it
                    write_status(rows, t)
                return 0, on
            if e is None:
                return NO_RIG, f"no rig is queued or saved for {test['item']}" + (f": {on}" if on else "")
        else:
            e, refusal = pick(which)
            if e is None:
                return 2, refusal
        name, story, flight = e.get("name", ""), e.get("story", ""), e.get("flight")
        found, leased = chains(rows, t, cfg=cfg), leases()
        room = None  # why it has no slot, or no room under its kind's cap, when it had to have them
        if not (flight or e.get("over_cap")):
            work = prompt_kind(e["prompt"]) if os.path.isfile(e.get("prompt") or "") else e.get("work") or ""
            if not e.get("continuation"):
                room = "claude agents did not answer" if found is None else \
                    full(cfg, found, e["tree"], story, *weigh(cfg, work, set(e.get("needs", []))))
            if not room and found is not None:
                room = capped(cfg, found, kinds_of(cfg, work, e.get("needs", [])), e["tree"], story)
        marks = {"first": True, "over_cap": True}
        if test:
            press = e.get("pressed") or {"at": t, "first": bool(e.get("first")), "over_cap": bool(e.get("over_cap")), **({"saved": saved} if saved else {})}
            marks["pressed"] = {**press, "by": runner(me), "last": t, "deferred": put_off(t, serving(e)[1]) or press.get("deferred", [])}
        e = {**{k: v for k, v in e.items() if k not in ("retry", "held") or flight}, **marks}
        back = held_back([e if x["id"] == e["id"] else x for x in entries()], t)  # by the press it has now
        if e["id"] in back:
            e.update(held=back[e["id"]][0], retry=t + DAY)
        write_json(state_dir() / "queue" / f"{e['id']}.json", {k: v for k, v in e.items() if k != "id"})
        log("prepare" if test else "start", t, id=e["id"], name=name, story=story, by=runner(me), **({"test": test} if test else {}))
        if room:
            log("over-cap", t, id=e["id"], name=name, story=story, tree=e["tree"], why=room, chains=holders(found, leased))
        said = f"id={e['id']} {name}"
        if flight:
            pid, alive = flight.get("pid"), pid_alive(flight.get("pid"))
            since = flight.get("at") or next((ev["t"] for ev in reversed(events())
                                              if ev["event"] == "dequeue" and ev.get("id") == e["id"]), None)
            code, msg = 0 if alive else QUEUED, (f"{said} launching{' since ' + clock(since) if since else ''}, "
                                                 f"flowkit-spawn pid {pid} ({'alive' if alive else 'gone'})")
        elif hold := restart_hold(t):
            code, msg = QUEUED, (f"{said} waits for the restart hold: starts first after the restart, "
                                 f"{'at ' + when(hold['until']) + ' without one, ' if hold.get('until') else ''}or once "
                                 f"`flowkit-capacity restart-hold off` lifts it")
        elif after:
            code, msg = QUEUED, (f"{said} waits for the restart hold after the restart: starts first once it ends, "
                                 f"{clock(after['until'])} at the latest, or once `flowkit-capacity restart-hold off` lifts it")
        elif load_held():
            code, msg = QUEUED, f"{said} waits for the launch hold ({claude_dir() / 'load-hold'}): starts first when it lifts"
        elif e.get("waits"):
            code, msg = QUEUED, f"{said} waits for its target ({e.get('why', '')}): starts first once it exists"
        elif e["id"] in back:
            code, msg = QUEUED, f"{said} is {held_words(back[e['id']])}; it starts first then" + (
                " (`flowkit-away back` says you are)" if back[e["id"]][0] == "away" else "")
        else:
            line = in_line(entries(), cfg, t)
            mine = next(x for x in line if x["id"] == e["id"])
            ahead = [x for x in line[:line.index(mine)] if not resting(x, t) and x["id"] not in back]
            pid, _, needs = turn(mine, t, cfg, found, set(leased), {n for x in ahead for n in x.get("needs", [])}, False)
            if pid is not None:
                used = slots(cfg, found)
                code, msg = 0, (f"started {said}{' over the cap' if room else ''} · slots {'?' if used is None else used['used']}"
                                f"/{cfg['slots']} · flowkit-spawn pid {pid}")
            else:
                parts = []
                for n in sorted(needs):
                    lease, x = leased.get(n), next((x for x in ahead if n in x.get("needs", [])), None)
                    if lease:
                        parts.append(f"{n}, held by {lease.get('name') or lease['session']} since {clock(lease.get('taken', 0))}")
                    elif x:
                        parts.append(f"{n}, wanted first by {x.get('name', '')} (id={x['id']})")
                about = hours(cfg, found, leases(), entries(), t, measured(events()))[1][e["id"]]["startsAbout"]
                code, msg = QUEUED, (f"{said} waits for {'; '.join(parts)}: starts first when "
                                     f"{'it frees' if len(parts) == 1 else 'they free'}" + (f", {span_words(about)}" if about else ""))
        write_status(rows, t)
    return code, msg


def priority_note(story, on, me, t):
    """Your mark on a task: `> priority on|off · <time> · by <who>` appended to its story's file (backend.priority_mark
    reads it)."""
    story_note(story, f"> priority {'on' if on else 'off'} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))} · by {runner(me)}")


def prioritize(rows, which, on, me, t=None):
    """`priority <id|name> on|off`: a waiting launch's own mark, over its folder's (prioritized): on,
    it waits among the priority ones; off, among the rest, which it leaves again once it has waited
    the wait limit (waited). Under the lock, refused without it, and for an entry in flight, as
    `drop` is. Logged as `priority`, status.json written, and its task marked too (priority_note); the
    message gives its place as `status` does. (exit code, message)"""
    t = now() if t is None else t
    cfg = load_config()
    with lock(float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10)) as got:
        if not got:
            return 1, "capacity: the lock stayed busy: nothing was changed; run it again"
        refresh(rows, t)
        e, refusal = pick(which)
        if e is None:
            return 2, refusal
        name, story = e.get("name", ""), e.get("story", "")
        if e.get("flight"):
            return 1, f"id={e['id']} {name} is launching (flowkit-spawn pid {e['flight'].get('pid')}): not changed"
        write_json(state_dir() / "queue" / f"{e['id']}.json", {**{k: v for k, v in e.items() if k != "id"}, "priority": on})
        log("priority", t, id=e["id"], name=name, story=story, on=on, by=runner(me))
        priority_note(story, on, me, t)
        write_status(rows, t)
        line = in_line(entries(), cfg, t)
        n = next(n for n, x in enumerate(line, 1) if x["id"] == e["id"])
        part = group(cfg, line[n - 1], t)
    said = (f"id={e['id']} {name}{' (' + story + ')' if story else ''} · priority {'on' if on else 'off'}"
            f" · queue {'' if part == 'queue' else part + ' '}#{n}")
    if part == "queue":
        return 0, said + f" · priority from {clock((e.get('queued') or t) + cfg['wait_minutes'] * 60)}"
    if part in ("watch", "first"):
        return 0, said + " · it goes first anyway"
    return 0, said + ("" if on else f" · it has waited {cfg['wait_minutes']} minutes: priority all the same")


def prioritize_story(rows, story, on, me, t=None):
    """`priority --story <slug> on|off`: your mark on a task, whether it runs or waits: its line (priority_note),
    then each of its waiting launches not in flight gets the mark `priority <id|name>` gives one. Refused for a
    story with no file (exit 2), and without the lock. Logged as `priority` with the story, status.json written.
    (exit code, message)"""
    t = now() if t is None else t
    if not (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", story) and (claude_dir() / "stories" / f"{story}.md").is_file()):
        return 2, f"no story file for {story!r} in {claude_dir() / 'stories'}: nothing was changed"
    with lock(float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10)) as got:
        if not got:
            return 1, "capacity: the lock stayed busy: nothing was changed; run it again"
        refresh(rows, t)
        priority_note(story, on, me, t)
        marked = [e for e in entries() if e.get("story") == story]
        for e in marked:
            write_json(state_dir() / "queue" / f"{e['id']}.json", {**{k: v for k, v in e.items() if k != "id"}, "priority": on})
        log("priority", t, story=story, on=on, by=runner(me))
        write_status(rows, t)
    return 0, f"story {story} · priority {'on' if on else 'off'} · {len(marked)} waiting launch{'' if len(marked) == 1 else 'es'} marked"


def leave(e, me, t):
    """Under the lock: waiting entry e leaves the queue by hand, its test-queue tie with it, logged as `drop` and in its story."""
    name, story = e.get("name", ""), e.get("story", "")
    (state_dir() / "queue" / f"{e['id']}.json").unlink(missing_ok=True)
    if name in ties():
        tie_launch(name, None)
    log("drop", t, id=e["id"], name=name, story=story, by=runner(me))
    story_note(story, f"> dropped {name} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))} · by {runner(me)}")


def drop(rows, which, me, t=None):
    """`drop <id|name>`: a waiting entry leaves the queue, under the lock and refused without it, or
    for an entry in flight. Its test-queue tie goes, status.json is written, `drop` is logged, and
    the story file gets `> dropped <name> · <time> · by <who>`. (exit code, message)."""
    t = now() if t is None else t
    with lock(float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10)) as got:
        if not got:
            return 1, "capacity: the lock stayed busy: nothing was dropped; run it again"
        refresh(rows, t)
        e, refusal = pick(which)
        if e is None:
            return 2, refusal
        name, story = e.get("name", ""), e.get("story", "")
        if e.get("flight"):
            return 1, f"id={e['id']} {name} is launching (flowkit-spawn pid {e['flight'].get('pid')}): not dropped"
        leave(e, me, t)
        write_status(rows, t)
    return 0, f"dropped id={e['id']} {name}{' (' + story + ')' if story else ''}"


def saved_rig(test):
    """The saved start that serves test, as its saved prompt says now: (its entry as handoff.py's waiting gives it, the keys of
    the open steps that hold it, the newest first), the newest such start; (None, [])."""
    module = handoff()
    entry = next((e for e in reversed(module.waiting()) if any(same(test, s) for s in prompt_tests(e["prompt"])[1])), None)
    story = (entry or {}).get("story") or ""
    held = module.held_starts(story, module.story_at(story)).get(entry["name"], []) if entry else []
    return entry, [step["key"] for step in held]


def prepare(rows, test, me, confirm="", t=None):
    """`prepare <queue>#<item>`, the user's button: the rig that serves the test is next, by `start` (its test). With no hold and no
    queued launch that does, the saved start that does is started as `flowkit-start done` starts it on the step that holds it, which
    ticks that step (`next` where no open step does), and is next in the queue where the gate queued it; one press at a time, so
    that two on one saved start start it once. (exit code, message): 0 it
    is on its way or on the devices, QUEUED with what it waits for, NO_RIG; flowkit-start's 12 (away), 13 (confirm) and 15 (a launch
    hold: nothing is kept of the press) as they are, any other refusal of its 1, as where the queue has no such line and where the
    launch queue gave that start up: what stopped it is the user's to clear, behind the step it left."""
    code, msg = start(rows, None, me, t, test)
    if code != NO_RIG:
        return code, msg
    with open(state_dir() / ".prepare", "w") as turnstile:
        fcntl.flock(turnstile, fcntl.LOCK_EX)
        return prepare_saved(test, me, confirm)


def prepare_saved(test, me, confirm):
    """prepare's saved start, one call at a time: what a press before this one did is looked at again first, and with the sessions
    as they are now, since a rig that press started is dead to a list from before it, which would free its devices (refresh)."""
    see(rows := snapshot())
    code, msg = start(rows, None, me, test=test)
    if code != NO_RIG:
        return code, msg
    entry, keys = saved_rig(test)
    if entry is None:
        near, on = holds_for(test, leases())
        if unlined([test]) or not near:
            return (1, unlined([test])[0]) if unlined([test]) else (code, msg)
        with lock():
            if put_off(now(), [test]):  # as where start answers with a hold
                write_status(rows, now())
        return 0, on
    if (entry["by"] or "").startswith("queue-"):
        return 1, f"{entry['name']} did not start: {entry['why']}; the to-do it left says what to clear"
    kept, name = handoff().waiting_entry(entry["name"]), entry["name"]
    done = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "handoff.py"), "start", *(["done", *keys] if keys else ["next", name]),
                           *(["--confirm", confirm] if confirm else [])], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    try:
        answer = json.loads(done.stdout.strip().splitlines()[-1])
        how, text = answer["result"], answer.get("text") or ""
    except (IndexError, ValueError, KeyError, TypeError):
        return 1, f"flowkit-start gave no answer (exit {done.returncode}): {(done.stderr.strip().splitlines() or ['nothing said'])[-1]}"
    note = f"; the to-do was not marked done: {answer['tickError']}" if answer.get("tickError") else ""
    if how == "started":
        log("prepare", name=name, story=entry["story"] or "", by=runner(me), test=test)
        return 0, f"started {name} for {test['item']}{note}"
    if how not in ("queued", "ticked"):  # ticked: its session runs already, or its launch waits
        return done.returncode if done.returncode in (12, 13, 15) else 1, text or f"flowkit-start: {how}"
    see(rows := snapshot())
    code, msg = start(rows, None, me, test=test, saved={"entry": kept, "steps": keys} if how == "queued" else None)
    return (0, f"{name} runs already{note}") if code == NO_RIG else (code, msg + note)


def unprepare(rows, test, me, t=None):
    """`prepare <queue>#<item> --undo`: the press on a rig that still waits in the queue is taken back: the launch stands where it stood
    before, what was put off is so again, and one that was a saved start leaves the queue and is that again, its to-do open
    (handoff.py's wait_again). (exit code, message), 1 where there is nothing to take back: never pressed, or its rig has started."""
    t = now() if t is None else t
    with lock(float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10)) as got:
        if not got:
            return 1, "capacity: the lock stayed busy: nothing was changed; run it again"
        refresh(rows, t)
        e = next((e for e in entries() if e.get("pressed") and any(same(test, s) for s in serving(e)[1])), None)
        if e is None:
            on = next((x for x in entries(True) if any(same(test, s) for s in serving(x)[1])), None)
            said = holds_for(test, leases())[1] or on and f"{on.get('name', '')} is launching"
            return 1, f"{test['item']}: its rig has started: {said}" if said else f"nothing to take back: Prepare was not pressed for {test['item']}"
        press, saved = e["pressed"], e["pressed"].get("saved")
        for row in press.get("deferred") or []:
            put_off(t, [row], row)
        if saved:
            tie = ties().get(e.get("name"))
            leave(e, me, t)
            if tie:
                tie_launch(e["name"], tie)  # a saved start again: the line still waits for its launch
        else:
            write_json(state_dir() / "queue" / f"{e['id']}.json",
                       {**{k: v for k, v in e.items() if k not in ("id", "pressed")}, "first": press["first"], "over_cap": press["over_cap"]})
        log("prepare", t, id=e["id"], name=e.get("name", ""), story=e.get("story", ""), by=runner(me), test=test, undo=True)
        write_status(rows, t)
    said = f"id={e['id']} {e.get('name', '')}"
    if not saved:
        return 0, f"{said} waits as it did before"
    why = handoff().wait_again(saved["entry"], saved["steps"])
    return 0, f"{said} left the queue and waits for its start" + (f"; {why}" if why else "")


def defer(rows, test, until, me, t=None):
    """`defer <queue>#<item> --until <time>`: the user put the test off, so the queued launch that serves it is held back until then
    (held_back); until None (`--undo`) ends that. Moves no hold. (exit code, message), 1 for a queue with no such line or a test that is not put off."""
    t = now() if t is None else t
    with lock(float(os.environ.get("FLOWKIT_CAPACITY_LOCK_WAIT") or 10)) as got:
        if not got:
            return 1, "capacity: the lock stayed busy: nothing was changed; run it again"
        refresh(rows, t)
        if until and line_stage(test["queue"], test["item"]) is None:
            return 1, unlined([test])[0]
        kept = False  # what a press ended and keeps for its undo is older than this word: that undo brings it back no more
        for e in entries():
            rows_kept = (e.get("pressed") or {}).get("deferred") or []
            left = [d for d in rows_kept if not same(d, test)]
            if len(left) < len(rows_kept):
                kept = True
                write_json(state_dir() / "queue" / f"{e['id']}.json",
                           {**{k: v for k, v in e.items() if k != "id"}, "pressed": {**e["pressed"], "deferred": left}})
        if not put_off(t, [test], until and {**test, "until": until, "at": t, "by": runner(me)}) and not kept and not until:
            return 1, f"{test['item']} is not put off"
        log("defer", t, test=test, until=until, by=runner(me))
        write_status(rows, t)
        e = rig_of(test, load_config(), t)
    said = f"{test['item']} is put off until {when(until)}" if until else f"{test['item']} is put off no longer"
    return 0, said + (f" · id={e['id']} {e.get('name', '')}" + (f" is {held_words(back)}" if (back := held_back([e], t).get(e["id"])) else " waits for its turn")
                      if e and not e.get("flight") else "")


def booted():
    """When this machine last booted, in epoch seconds: `sysctl -n kern.boottime` (macOS), else
    /proc/stat's `btime` (Linux); None when neither answers. FLOWKIT_CAPACITY_BOOT stands in for it
    in tests."""
    if os.environ.get("FLOWKIT_CAPACITY_BOOT"):
        return float(os.environ["FLOWKIT_CAPACITY_BOOT"])
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
        if m := re.search(r"\bsec = (\d+)", out):
            return float(m.group(1))
    with contextlib.suppress(OSError, ValueError, IndexError):
        for line in Path("/proc/stat").read_text().splitlines():
            if line.startswith("btime "):
                return float(line.split()[1])
    return None


def boot_id():
    """This boot's id: `sysctl -n kern.bootsessionuuid` (macOS), else /proc/sys/kernel/random/boot_id
    (Linux); None when neither answers. Unlike the boot's time, no clock moves it.
    FLOWKIT_CAPACITY_BOOT_ID stands in for it in tests."""
    if os.environ.get("FLOWKIT_CAPACITY_BOOT_ID"):
        return os.environ["FLOWKIT_CAPACITY_BOOT_ID"]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        out = subprocess.run(["sysctl", "-n", "kern.bootsessionuuid"], capture_output=True, text=True, timeout=5).stdout.strip()
        if out:
            return out
    with contextlib.suppress(OSError):
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip() or None
    return None


def system_build():
    """The system's build, which an update changes: `sysctl -n kern.osversion` (macOS; None when it does not
    answer), else the kernel's release (Linux). FLOWKIT_CAPACITY_OS stands in for it in tests."""
    if os.environ.get("FLOWKIT_CAPACITY_OS"):
        return os.environ["FLOWKIT_CAPACITY_OS"]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        out = subprocess.run(["sysctl", "-n", "kern.osversion"], capture_output=True, text=True, timeout=5).stdout.strip()
        if out:
            return out
    return None if sys.platform == "darwin" else os.uname().release


def system_version():
    """macOS's version, `27.2.1`: `sysctl -n kern.osproductversion`; "" when it does not answer.
    FLOWKIT_CAPACITY_VERSION stands in for it in tests."""
    if os.environ.get("FLOWKIT_CAPACITY_VERSION"):
        return os.environ["FLOWKIT_CAPACITY_VERSION"]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        return subprocess.run(["sysctl", "-n", "kern.osproductversion"], capture_output=True, text=True, timeout=5).stdout.strip()
    return ""


def read_hold():
    """capacity/restart-hold as it is written, whether it still counts or not; None without one. A file
    that does not parse counts from its own time."""
    path = state_dir() / "restart-hold"
    try:
        at, text = path.stat().st_mtime, path.read_text(errors="replace")
    except OSError:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    data = data if isinstance(data, dict) else {}
    return {**data, "at": data["at"] if isinstance(data.get("at"), (int, float)) else at}


def restart_hold(t=None):
    """The restart hold at `t`, {at, by}, while capacity/restart-hold is set and younger than the last boot
    (with the boot unknown it holds); one that gets this machine ready for a restart (`restart-hold on
    --minutes`) has a `limit`, and HOLD_FIELDS with it, and ends by itself: past its `until` it holds
    nothing. None without one, for one that has ended, and for one set before the last boot, which is
    void: the next drain removes either (void_hold)."""
    data = read_hold()
    if data is None or isinstance(data.get("until"), (int, float)) and (now() if t is None else t) >= data["until"]:
        return None
    boot = booted()
    if boot is not None and data["at"] < boot:
        return None
    hold = {"at": data["at"], "by": str(data.get("by") or "")}
    return {**hold, **{k: data.get(k) for k in HOLD_FIELDS}} if isinstance(data.get("limit"), (int, float)) else hold


def hold_ends(hold):
    """When a restart hold ends with no restart, for a sentence: "" for one that waits for the boot alone."""
    return f", until {when(hold['until'])} at most" if hold.get("until") else ""


def void_hold(t):
    """The drain's first step, which the tick runs: a restart hold set before the last boot, or past its
    `until`, is removed, under the lock (left for the next tick without it), and logged as
    `restart-hold` void or expired. One from before the boot stays until running.json is of this boot: the pass
    that turns it reads there whether the restart was prepared (prepared())."""
    path = state_dir() / "restart-hold"
    if not path.exists() or restart_hold(t):
        return
    with lock(1) as got:
        if got and path.exists() and not restart_hold(t):
            boot = booted()
            void = boot is not None and read_hold()["at"] < boot
            if void and read_running().get("bootId") not in (None, boot_id()):
                return
            path.unlink(missing_ok=True)
            log("restart-hold", t, state="void" if void else "expired", boot=boot)


def hold_restart(rows, on, me, t=None, minutes=None, keep=HOLD_KEEP):
    """`restart-hold on|off`: (exit code, message). on writes capacity/restart-hold with the time and
    who set it, unless one is in effect, which stays as it is; off removes it, writes
    capacity/restart-hold-off ({at, by, bootId}), which lifts the restart hold after a boot
    (boot_hold) for the rest of this boot, and drains the queue. Each change is logged as
    `restart-hold`. While it is in effect the gate queues every launch, and the drain and `start`
    launch none, until it is removed or a reboot voids it. on with `minutes` gets this machine ready for a
    restart, in place of a hold in effect: it waits that long for what runs (`limit`) and holds launches
    `keep` minutes more (`until`), both fixed here; pass_hold() moves it on."""
    t = now() if t is None else t
    path = state_dir() / "restart-hold"
    after = None if on else boot_hold(rows, t)  # read only, so before the lock
    new = {"at": t, "by": runner(me)}
    if minutes is not None:
        new.update({**dict.fromkeys(HOLD_FIELDS), "bootId": boot_id(), "os": system_build(), "limit": t + minutes * 60,
                    "until": t + (minutes + keep) * 60})
    with lock():
        held = restart_hold(t)
        if on and held and minutes is None:
            return 0, (f"restart hold already set at {clock(held['at'])}{' by ' + held['by'] if held['by'] else ''}: "
                       f"every launch waits in the queue until the restart{hold_ends(held)}")
        if on:
            write_json(path, new)
            log("restart-hold", t, state="on", by=runner(me), **{k: new[k] for k in ("limit", "until") if k in new})
            return 0, (f"getting ready for a restart: what runs has until {when(new['limit'])}, and every launch waits in the "
                       f"queue until the restart{hold_ends(new)}; `flowkit-capacity restart-hold off` lifts it" if minutes is not None else
                       "restart hold set: every launch waits in the queue until the restart; "
                       "`flowkit-capacity restart-hold off` lifts it")
        write_json(state_dir() / "restart-hold-off", {"at": t, "by": runner(me), "bootId": boot_id()})
        if not path.exists() and not after:
            return 0, "no restart hold was set"
        ended = (read_hold() or {}).get("until") or 0
        path.unlink(missing_ok=True)
        log("restart-hold", t, state="off", by=runner(me))
    drain(rows, t)
    return 0, "restart hold lifted: the queue drains again" if held or after else (
        "restart hold removed: it " + (f"ended at {when(ended)}" if 0 < ended <= t else "was set before the last boot"))


def spawning():
    """The flowkit-spawn processes running now, {pid: their arguments}, from `ps -axo pid=,command=`:
    a program, or the script a Python runs, named flowkit-spawn (a session whose prompt names it is
    none). FLOWKIT_CAPACITY_PS names a file whose text stands in for ps's in tests."""
    try:
        if os.environ.get("FLOWKIT_CAPACITY_PS"):
            text = Path(os.environ["FLOWKIT_CAPACITY_PS"]).read_text()
        else:
            text = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in text.splitlines():
        pid, _, command = line.strip().partition(" ")
        words = command.split()
        if words and os.path.basename(words[0]).lower().startswith("python"):
            words = words[1:]
            while words and words[0].startswith("-"):
                words.pop(0)
        if pid.isdigit() and words and os.path.basename(words[0]) == "flowkit-spawn":
            out[int(pid)] = words[1:]
    return out


def session_file(pid):
    """~/.claude/sessions/<pid>.json, Claude Code's own record of a running session ({} without one);
    its `tmux` names the pane the session runs in, where it runs in one."""
    try:
        data = json.loads((claude_dir() / "sessions" / f"{pid}.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@functools.lru_cache(None)
def beside(name):
    """A module of flowkit's beside this file, loaded once."""
    spec = importlib.util.spec_from_file_location(f"flowkit_{name}", Path(__file__).resolve().parent / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(None)
def transcript_reader():
    """scripts/transcripts.py beside this file: the background work a session started and has not
    ended, read from its transcript."""
    spec = importlib.util.spec_from_file_location("flowkit_transcripts", Path(__file__).resolve().parent / "transcripts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def work_words(work):
    """`2 Monitors, 1 cron`: what transcripts.py's background() found, counted by kind, in the order
    it started."""
    counts = {}
    for w in work:
        counts[w[0]] = counts.get(w[0], 0) + 1
    return ", ".join(f"{n} {WORK.get(k, (k, k + 's'))[n != 1]}" for k, n in counts.items())


def restart_check(rows, me, t=None):
    """`restart-check`: whether this machine can restart now, read and never written (no refresh, no
    status.json, no log line; but the kept answers of restore_reasons() and login_answers()): a dead launching marker, an in-flight queue entry whose flowkit-spawn
    is gone and a lease that is over are left out as they are read, and the session asking (me) is
    left out. Every other live session `claude agents` lists, and every launch on its way, is a row
    with its reasons, each a wait (it ends first; `until` says when), a step (yours to do first) or a
    note (what a restart costs it); a reason of nobody's is in `notes`. A busy story slice waits
    until its latest start plus its repo's median slice (now + 10 min once that is past), a busy
    one-off for its turn (now + 10 min), and, without the restart hold, asks for the hold, since its
    close starts the next slice; with the hold its own end is all it waits for. A busy session whose
    last turn ended and that has background work open waits for nothing: the work is its note.
    What a restart costs now, whatever the verdict, is `cost` (restart_cost()), and its sentence a
    note from: "cost"; there the asking session's commands and agents count too, its turn does not.
    Why a restart is needed is `reasons`, as the tick's pass last wrote them (pass_reasons()): never in the verdict.
    Returns {version, at, verdict (safe, after, or unknown when `claude agents` did not answer),
    until (after's latest wait), hold, cost, sessions, notes, reasons}."""
    return restart_look(rows, me, now() if t is None else t)[0]


def restart_look(rows, me, t):
    """restart_check()'s answer, and what a restart hold with a limit waits for (move_hold()), each {name,
    sessionId, what, since}: every session in the middle of a turn, whether or not it comes back by itself, since
    its status last changed, then what would start over, the longest first: the commands that work, the agents,
    workflows and launches in no queue, but one that has run HOLD_WAITS. Never a session at an open question."""
    cfg = load_config()
    hold = restart_hold(t)
    members, closed = stories()
    coords = coordinators()
    log_events = events()
    med, began = medians(log_events), {s["name"]: s["t"] for s in starts(log_events)}
    tx = transcript_reader()
    checked = []  # the user's own check may take its time: the rest is read meanwhile
    beside = threading.Thread(target=lambda: checked.extend(restore_reasons(cfg.get("restore_check"), t)))
    beside.start()
    found, holders_of, notes, live, launches = [], {}, [], [], []
    queue = entries() + [e for e in entries(True) if not pid_alive(e["flight"].get("pid"))]
    flying = {str(e["flight"].get("pid")) for e in entries(True)}

    def ends(start, tree):
        span = med.get(main_checkout(tree), cfg["slice_minutes"] * 60) if tree else cfg["slice_minutes"] * 60
        return start + span if start + span > t else t + OVERDUE

    def add(row, kind, why, until=None, **more):
        (row["reasons"] if row is not None else notes).append({"kind": kind, "why": why, "until": until, **more})

    for r in rows or []:
        sid = r.get("sessionId")
        if not r.get("pid"):
            continue
        name = r.get("name") or sid[:8]
        kind = role_of(name, members, coords)
        started = (r.get("startedAt") or 0) / 1000
        path = next((claude_dir() / "projects").glob(f"*/{sid}.jsonl"), None)
        lines = tx.since(path, started) if path else []
        work = tx.open_work(tx.background(lines), t)
        info = session_file(r["pid"])
        turn = r.get("status") == "busy" and not (work and tx.reply(lines))
        over = (info.get("sessionId"), info.get("status")) == (sid, "shell")  # its turn ended (turn_over()): a subagent's command runs on
        live.append({"name": name, "sessionId": sid, "kind": kind, "pid": r["pid"], "status": r.get("status"),
                     "what": "turn" if turn and not over else "question" if r.get("status") == "waiting" else None, "path": path, "work": work,
                     "calls": tx.calls(lines), "background": r.get("kind") == "background", "nowhere": bool(info) and not info.get("tmux"),
                     "since": (info.get("statusUpdatedAt") or 0) / 1000 or None})
        if sid == me.get("sessionId"):
            continue
        row = holders_of[sid] = {"name": name, "sessionId": sid, "pane": info.get("tmux") or None, "kind": kind, "reasons": []}
        found.append(row)
        if turn:
            if kind == "slice":
                end = ends(began.get(name) or started or t, toplevel(r["cwd"]) if r.get("cwd") else "")
                add(row, "wait", f"{name} closes about {clock(end)}", end)
                if not hold:
                    add(row, "step", NEXT_SLICE)
            elif kind == "one-off":
                add(row, "wait", f"{name} finishes its turn, about {clock(t + OVERDUE)}", t + OVERDUE)
            else:
                add(row, "note", f"{name} is cut off mid-turn; the restore tells it to carry on")
        elif r.get("status") == "waiting":
            add(row, "note", f"{name} waits on you: its open prompt is lost; answer it first if it matters")
        if any(w[0] in WATCHES for w in work):
            add(row, "note", f"{name}: {work_words([w for w in work if w[0] in WATCHES])} stop; the restore tells it to re-arm them")
        if kind == "reporter":
            continue
        if r.get("kind") == "background":
            add(row, "note", f"{name} runs in the background, in no pane: after the restart, "
                             f"cd {shlex.quote(r.get('cwd') or '.')} && claude --bg --resume {sid}")
        elif info and not info.get("tmux"):
            add(row, "note", f"{name} is in no tmux pane: not in the tmux restore")
    alive, spawns = [m for m in markers() if m["alive"]], spawning()
    for m in alive:
        name = m.get("name") or f"flowkit-spawn pid {m['pid']}"
        try:
            began_at = m["path"].stat().st_mtime
            end = ends(began_at, m.get("tree") or "")
        except OSError:
            began_at, end = None, t + OVERDUE
        if m["pid"] not in flying and "--from-queue" not in spawns.get(int(m["pid"]), []):
            launches.append((name, began_at))
        row = holders_of[f"{LAUNCH}{m['pid']}"] = {"name": name, "sessionId": None, "pane": None, "kind": "launch",
                                                    "reasons": []}
        found.append(row)
        add(row, "wait", f"{name}'s launch: its slice closes about {clock(end)}", end)
        if m.get("story") and not hold:
            add(row, "step", NEXT_SLICE)
    marked = {m["pid"] for m in alive}
    table = processes()
    for pid, words in spawns.items():
        if str(pid) in marked or "--dry-run" in words:
            continue
        name = words[words.index("--name") + 1] if "--name" in words[:-1] else f"flowkit-spawn pid {pid}"
        if str(pid) not in flying and "--from-queue" not in words:
            launches.append((name, t - table[pid][1] if pid in (table or {}) else None))
        row = {"name": name, "sessionId": None, "pane": None, "kind": "launch", "reasons": []}
        found.append(row)
        add(row, "wait", f"{name}'s launch, about {clock(t + OVERDUE)}: "
                         f"{'asleep in the load hold' if load_held() else 'not started yet'}, and a reboot loses it", t + OVERDUE)
    if hold:
        add(None, "note", f"restart hold set at {clock(hold['at'])}{' by ' + hold['by'] if hold['by'] else ''}: every "
                          f"launch waits in the queue until the restart{hold_ends(hold)}; flowkit-capacity restart-hold off lifts it")
    leased = {n: lease for n, lease in leases().items()
              if lease.get("why") != STOPPING and why_free(lease, rows, closed, t) is None}
    yours = sorted(n for n, lease in leased.items() if lease["session"] == ME)
    if yours:
        add(None, "step", f"release your test hold ({', '.join(yours)}): flowkit-capacity release --for me")
    for n, lease in sorted(leased.items()):
        if lease["session"] not in (ME, me.get("sessionId")):
            add(holders_of.get(lease["session"]), "note",
                f"{n} (held by {lease.get('name') or lease['session']}) stops: what runs on it does not come back")
    open_watches = watches()
    if queue or open_watches:
        said = [f"{len(open_watches)} {'watch' if len(open_watches) == 1 else 'watches'} open" if open_watches else "",
                f"{len(queue)} {'launch' if len(queue) == 1 else 'launches'} queued" if queue else ""]
        add(None, "note", f"{', '.join(filter(None, said))}: they go on after login once the tick runs and, with "
                          f"driver=tmux, a tmux server is up")
    beside.join()
    notes += checked
    asked = "claude agents" if rows is None else "ps" if table is None else ""  # what did not answer
    way = restore_way(cfg)
    lines = read_lines() if way == "flowkit" else {}
    stays = {s["sessionId"]: "" if way == "command" else "capacity.conf names no restore_cmd" if not way else
             stays_why(lines.get(s["sessionId"]) or {}) for s in live}
    cost, said = restart_cost(live, launches, leased, table or {}, stays, me.get("sessionId"), asked, t)
    for sid, why, more in said:
        add(holders_of.get(sid), "note", why, **more)
    if live and sys.platform == "darwin":
        add(None, "note", "files under /private/tmp go with a restart, every session's scratchpad among them")
    notes.insert(0, {"kind": "note", "why": cost["text"], "until": None, "from": "cost"})
    due = [x for row in found for x in row["reasons"] if x["kind"] != "note"] + [x for x in notes if x["kind"] != "note"]
    verdict = "unknown" if rows is None else "after" if due else "safe"
    waits = [s for s in sorted(live, key=lambda s: s["name"]) if s["what"] == "turn"]
    waits += [x for x in cost["lost"] if x["what"] != "staged" and (x["since"] is None or t - x["since"] < HOLD_WAITS)]
    return {"version": RESTART_VERSION, "at": t, "verdict": verdict,
            "until": max([x["until"] for x in due if x["until"]] or [t]) if verdict == "after" else None,
            "hold": hold, "cost": cost, "sessions": sorted(found, key=lambda row: row["name"]), "notes": notes,
            "reasons": read_reasons(boot_id()).get("reasons", [])}, \
        [{k: x[k] for k in ("name", "sessionId", "what", "since")} for x in waits]


def stays_why(kept):
    """Why flowkit's own way would not bring back a session with this entry of lines.json, as far as that can be told
    while it runs (restore.py's job() has the rest: a file or a folder that is gone by then); "" where nothing says so."""
    if kept.get("flags") is None:
        return "how it was started is not known"
    return f"it was started with {', '.join(kept['lost'])}, which flowkit cannot give it again" if kept.get("lost") else ""


def restart_cost(live, launches, held, table, stays, asker, unknown, t):
    """What a restart now would cost, read from what restart_check() found: `live`, the sessions with
    their open work and calls; `launches`, the flowkit-spawns in no queue ((name, since)); `held`, the
    leases that count; `table`, processes(); why no restore brings each session back, "" where one does (`stays`);
    `asker`, the session asking, whose own turn is not counted; and what did not answer (`unknown`).
    Returns (cost, notes): cost is {level, text, cut, lost, byHand}. `cut`: the sessions in the middle
    of a turn or at an open question that come back by themselves. `lost`: what would have to start
    over, the longest first: a command that works (commands()), an agent, a workflow, a launch, what
    is staged for the user's test. `byHand`: the sessions, idle ones too, that need the user after it;
    a reporter for its login alone, since its story's next launch starts one. `level`: `work` with
    something lost that has run LOST_AFTER, a launch or staged devices; else `cut` with anything in
    the lists, else `none`; `unknown` when something did not answer. notes are (session id or None, why,
    more) for each lost thing, each command that only waits or serves, and each login (logins())."""
    lost, notes = [], []

    def lose(s, what, title, since):
        lost.append({**{k: s[k] for k in ("name", "sessionId", "kind")}, "what": what, "title": title, "since": since})

    for s, title, since, works, *_ in commands(live, table, t):
        if works:
            lose(s, "command", title, since)
        else:
            notes.append((s["sessionId"], f"{s['name']}: {quoted(title)}, {lasted(t - since)} old, stops (it uses next to no CPU: "
                                          f"a wait, a server, or work done elsewhere)", {}))
    for s in live:
        tasks, running = s["calls"]
        for what, task, since, _ in s["work"]:
            if what in ("agent", "workflow"):
                lose(s, what, one_line(tasks.get(task, {}).get("title")) or f"{'an' if what == 'agent' else 'a'} {what}", since or t)
        for call in running if s["what"] else ():  # at a prompt too: its agent may be the one that asks
            if call["tool"] in ("Agent", "Task", "Skill"):  # a skill with no result yet is a forked one: an agent's work
                lose(s, "agent", one_line(call["title"]) or "an agent", call["at"] or t)
    for name, since in launches:
        if any(s["name"] == name for s in live):
            continue  # its session is up already; its flowkit-spawn only sees it start
        lose({"name": name, "sessionId": None, "kind": "launch"}, "launch", "the launch", since)
    staged_by = {}
    for n, lease in sorted(held.items()):
        if lease["session"] != ME and with_user(lease, t):
            staged_by.setdefault(lease["session"], []).append((n, lease))
    for sid, own in staged_by.items():
        lease, tests = own[0][1], on_devices(own[0][1])
        name = lease.get("name") or sid
        s = next((s for s in live if s["sessionId"] == sid), {"name": name, "sessionId": sid, "kind": role_of(name, stories()[0], coordinators())})
        lose(s, "staged", first_of(tests) if tests else ", ".join(n for n, _ in own), lease.get("readyAt") or lease.get("taken"))
    lost.sort(key=lambda x: x["since"] or t)
    for x in lost:
        x["why"] = lost_words(x, t)
        if x["what"] != "launch":  # its own wait says so
            notes.append((x["sessionId"], f"{x['name']}: {x['why']}", {}))
    out, said = logins(live, t)
    cut, by_hand = [], []
    for s in sorted(live, key=lambda s: s["name"]):
        where = "it runs in the background" if s["background"] else "it runs in no tmux pane" if s["nowhere"] else stays[s["sessionId"]]
        why = "; ".join(filter(None, ["" if s["kind"] == "reporter" else where, out.get(s["sessionId"])]))
        who = {k: s[k] for k in ("name", "sessionId", "kind")}
        if why:
            by_hand.append({**who, "why": why})
        elif s["what"] and s["sessionId"] != asker and not where:
            cut.append({**who, "what": s["what"]})
    heavy = [x for x in lost if x["what"] in ("launch", "staged") or t - x["since"] >= LOST_AFTER]
    level = "unknown" if unknown else "work" if heavy else "cut" if cut or lost or by_hand else "none"
    text = f"not known ({unknown} did not answer)" if unknown else cost_text(heavy, cut, lost, by_hand, t)
    return {"level": level, "text": text, "cut": cut, "lost": lost, "byHand": by_hand}, notes + said


def lost_words(x, t):
    """What becomes of an entry of the cost's `lost`, without its session's name."""
    if x["what"] == "launch":
        return "the launch, which is in no queue, would have to be started again"
    if x["what"] == "staged":
        return f"what is staged for your test ({x['title']}) would have to be set up again"
    title = quoted(x["title"])
    named = f"the {x['what']} " if x["what"] != "command" and title != x["title"] else ""
    return f"{named}{title}, {lasted(t - x['since'])} in, would have to start over"


def cost_text(heavy, cut, lost, by_hand, t):
    """The cost in one sentence, restart-check's first line after `Restart: `: what has run long enough
    to be real work (`heavy`, of `lost`) with the longest named, then who is cut off, who loses a
    question, who needs the user, and what else starts over; `nothing is lost` with none of them."""
    parts, counted = [], []

    def sessions(group):
        """`3 sessions`; the noun once in the sentence."""
        counted.append(group)
        return f"{len(group)}" + ("" if len(counted) > 1 else " session" if len(group) == 1 else " sessions")

    def named(group):
        names = [s["name"] for s in group]
        return f"({', '.join(names[:NAMED])}{f' and {len(names) - NAMED} more' if len(names) > NAMED else ''})"

    if heavy:
        parts.append(f"real work is lost: {heavy[0]['why']} ({heavy[0]['name']})" + (f", and {len(heavy) - 1} more" if heavy[1:] else ""))
    turns, asks = ([s for s in cut if s["what"] == what] for what in ("turn", "question"))
    if turns:
        parts.append(f"{sessions(turns)} {'are cut off and carry on by themselves' if turns[1:] else 'is cut off and carries on by itself'} {named(turns)}")
    if asks:
        parts.append(f"{sessions(asks)} {'lose their open questions' if asks[1:] else 'loses its open question'} {named(asks)}")
    if by_hand:
        parts.append(f"{sessions(by_hand)} {'need' if by_hand[1:] else 'needs'} you after it {named(by_hand)}")
    young = [x["what"] for x in lost if all(x is not h for h in heavy)]
    if young:
        kinds = [f"{young.count(what)} {what}{'s' if young.count(what) > 1 else ''}" for what in ("command", "agent", "workflow") if what in young]
        parts.append(f"{' and '.join([', '.join(kinds[:-1]), kinds[-1]] if kinds[1:] else kinds)} under {LOST_AFTER // 60} minutes old "
                     f"start{'' if young[1:] else 's'} over")
    return "; ".join(parts) or "nothing is lost"


def quoted(title):
    """A title in quotes, but for the words that stand where there is none (`a command`, `an agent`)."""
    return title if title in ("a command", "an agent", "a workflow") else f'"{title}"'


def lasted(seconds):
    """How long something has run: `under a minute`, `40 minutes`, from two hours on `11 hours`."""
    minutes = int(seconds // 60)
    if minutes >= 120:
        return f"{minutes // 60} hours"
    return "under a minute" if minutes < 1 else f"{minutes} minute{'' if minutes == 1 else 's'}"


def commands(live, table, t):
    """The shell commands of the live sessions and their subagents, in the foreground or not, from
    `table` (processes()): [(the session's entry of `live`, its title, when it started, whether it works, its id,
    whether its call has no result yet: one in the foreground)]. A command is a child of the session's process whose
    stdout is a task's file (outputs()), a shell or the program it became: a shell whose last command takes its place shows
    no snapshot any more. Where no stdout is known it is a shell Claude Code started (SHELL_CHILD). Not a Monitor's, whose
    stdout is a pipe: the restore has it armed again; nor the one this process runs in. A
    command works when its process tree, the children that ended too, used a CPU second for each
    minute of its age, its first minute a whole one: a test run or a build does, a wait or a dev server
    does not. Its title is the call's description, else its command's first characters: the call
    whose task id its stdout names, else the one with no result yet whose text the shell runs. Its id is that task's,
    else `<pid>@<its start>`."""
    children, above, pid = {}, set(), os.getpid()
    for each, (parent, *_) in table.items():
        children.setdefault(parent, []).append(each)
    while pid in table and pid not in above:
        above.add(pid)
        pid = table[pid][0]
    found = [(s, pid) for s in live for pid in children.get(s["pid"], []) if pid not in above]
    where, forks, out = outputs([pid for _, pid in found]), {}, []
    if where is None:
        found = [(s, pid, None) for s, pid in found if SHELL_CHILD.search(table[pid][3])]
    else:  # one with no task's file is a Monitor, a server of the session's own, or it ended meanwhile
        found = [(s, pid, task.group(1)) for s, pid in found if (task := TASK_OUTPUT.search(where.get(pid, "")))]

    def tree(pid):
        return [pid] + [p for child in children.get(pid, []) if child != pid for p in tree(child)]

    for s, pid, task in found:
        _, age, _, line = table[pid]
        calls = s["calls"]
        call = call_of(calls, task, line)
        if call is None and s["path"]:
            if s["sessionId"] not in forks:
                forks[s["sessionId"]] = fork_calls(s["path"], t - max(table[p][1] for x, p, _ in found if x is s) - FORKS_BACK)
            calls = forks[s["sessionId"]]
            call = call_of(calls, task, line)
        if call and call["tool"] == "Monitor":
            continue  # told by its text, where no stdout is known
        title = one_line(call["title"]) or one_line(call["command"], 60) if call else ""
        out.append((s, title or "a command", t - age, sum(table[p][2] + ended_cpu(p) for p in tree(pid)) >= max(age, 60) / 60,
                    task or f"{pid}@{round(t - age)}", any(call is c for c in calls[1])))
    return out


def call_of(calls, task, line):
    """Of transcripts.py's calls(), the one a shell runs: its task's, else the one still running (with no
    `task` known any, a Monitor too) whose text is in the shell's own command line, the longest such; None for none."""
    tasks, running = calls
    if task in tasks:
        return tasks[task]
    text, fits = UNPLAIN.sub("", line), []
    for call in running if task else [*running, *tasks.values()]:
        own = UNPLAIN.sub("", call["command"])
        if call["tool"] in ("Bash", "Monitor") and own and own in text:
            fits.append((len(own), call))
    return max(fits, key=lambda fit: fit[0])[1] if fits else None


def fork_calls(path, start):
    """calls() of the subagents of the session whose transcript is `path`, of what they wrote since `start`."""
    tx, tasks, running = transcript_reader(), {}, []
    for file in (path.with_suffix("") / "subagents").rglob("*.jsonl"):
        with contextlib.suppress(OSError):
            if file.stat().st_mtime >= start:
                own = tx.calls(tx.since(file, start))
                tasks.update(own[0])
                running += own[1]
    return tasks, running


def outputs(pids):
    """{pid: what its stdout is}, a file's path or a pipe's name, for those of `pids` that still run: from lsof
    on macOS, /proc elsewhere. None when lsof does not answer. FLOWKIT_CAPACITY_STDOUT names a file
    (`pid path` lines) that stands in for both in tests."""
    if os.environ.get("FLOWKIT_CAPACITY_STDOUT"):
        lines = Path(os.environ["FLOWKIT_CAPACITY_STDOUT"]).read_text().splitlines()
        return {int(pid): path for pid, path in (line.split(None, 1) for line in lines)}
    out = {}
    if sys.platform != "darwin":
        for pid in pids:
            with contextlib.suppress(OSError):
                out[pid] = os.readlink(f"/proc/{pid}/fd/1")
    elif pids:
        try:
            text = subprocess.run(["lsof", "-a", "-p", ",".join(map(str, pids)), "-d", "1", "-Fn"], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, errors="replace", timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        pid = None
        for line in text.splitlines():
            if line[:1] == "p":
                pid = int(line[1:])
            elif line[:1] == "n":
                out[pid] = line[1:]
    return out


def ended_cpu(pid):
    """The CPU seconds the ended children of a running process used, which ps does not count: a suite that
    runs a process per module shows next to none of its own. From the kernel: proc_pid_rusage on macOS,
    /proc/<pid>/stat elsewhere; 0 when it does not say, and for the made-up processes of a test."""
    if os.environ.get("FLOWKIT_CAPACITY_SHELLS"):
        return 0.0
    try:
        if sys.platform != "darwin":
            fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()  # from the third on: cutime, cstime
            return (int(fields[13]) + int(fields[14])) / os.sysconf("SC_CLK_TCK")
        import ctypes
        ask, unit = usage_call()
        info = (ctypes.c_uint64 * 18)()  # rusage_info_v1: a uuid of two, then 16 counters, the children's time the 11th and 12th
        return 0.0 if ask(pid, 1, info) else (info[12] + info[13]) * unit
    except (ImportError, OSError, AttributeError, ValueError, IndexError):
        return 0.0


@functools.lru_cache(None)
def usage_call():
    """macOS's proc_pid_rusage, and the seconds in one of the units its times are in."""
    import ctypes
    lib, base = ctypes.CDLL(None), (ctypes.c_uint32 * 2)()
    lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    lib.mach_timebase_info(base)
    return lib.proc_pid_rusage, base[0] / base[1] / 1e9


def logins_of(sids):
    """{session id: its login}, of the sessions given: the CLAUDE_CONFIG_DIR its start kept in flowkit/sessions.json
    (backend.register()'s `config`), None for unset. A session with none there (started before 0.57.0, or
    outside tmux) is left out: nothing is claimed of its login."""
    try:
        entries = json.loads((claude_dir() / "flowkit" / "sessions.json").read_text())["sessions"]
        found = {sid: entries[sid] for sid in sids if sid in entries}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {sid: e["config"] for sid, e in found.items() if isinstance(e, dict) and isinstance(e.get("config", 0), (str, type(None)))}


def login_states(sids, t):
    """{session id: `ok` or `out`}, of the sessions given whose login is known and answers (login_answers())."""
    on = logins_of(sids)
    answers = login_answers(list(dict.fromkeys(on.values())), t)
    return {sid: "out" if answers[config][0] else "ok" for sid, config in on.items() if config in answers}


def logins(live, t):
    """What the logins of the live sessions (logins_of()) mean for a restart now: ({session id: why it needs the
    user after it}, for each whose login is out, and the notes). One note for each login that is out or
    ends within LOGIN_SOON, since one /login serves every session on it."""
    on, out, notes = {}, {}, []
    known = logins_of([s["sessionId"] for s in live])
    for s in live:
        if s["sessionId"] in known:
            on.setdefault(known[s["sessionId"]], []).append(s)
    for config, (gone, ends) in login_answers(list(on), t).items():
        if not gone and (ends is None or ends - t > LOGIN_SOON):
            continue
        state = "is out" if ends is None or gone and ends > t else f"{'expired' if gone else 'expires'} at {when(ends)}"
        if gone:
            out.update({s["sessionId"]: f"its login {state}" for s in on[config]})
        first = min(on[config], key=lambda s: (s["background"] or s["nowhere"], s["status"] != "idle", s["name"]))["name"]
        whose, where = (f"{len(on[config])} sessions", f"one of them ({first})") if on[config][1:] else (first, "it")
        notes.append((None, f"the login of {whose} {state}: type /login in {where} before the restart", {"from": "login"}))
    return out, notes


def login_answers(configs, t):
    """{CLAUDE_CONFIG_DIR as spelled, None for unset: (whether that login is out, when it ends or None)}, from
    `claude auth status --json` asked for each side by side, LOGIN_WAIT seconds at most; one that gives no
    answer is left out. Out is a login that has ended, or `loggedIn` false where its account file names an
    account: it is false too for a session on an API key that this process does not have. Of an
    answer `loggedIn` and `loginExpiresAt` alone are read and kept, in capacity/login-check.json, for
    LOGIN_KEEP; one that says out, soon out or nothing for LOGIN_AGAIN."""
    def ends(a):
        with contextlib.suppress(ValueError):
            return datetime.fromisoformat(str(a["loginExpiresAt"]).replace("Z", "+00:00")).timestamp()

    def fresh(a):
        good = a["loggedIn"] is True and (ends(a) is None or ends(a) - t > LOGIN_SOON)
        return 0 <= t - a["at"] < (LOGIN_KEEP if good else LOGIN_AGAIN)

    path = state_dir() / "login-check.json"
    try:
        answers = {a["config"]: a for a in json.loads(path.read_text())["answers"] if fresh(a)}
    except (OSError, ValueError, KeyError, TypeError):
        answers = {}
    asked, deadline = {}, time.monotonic() + LOGIN_WAIT
    for config in configs:
        if config not in answers:
            env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
            with contextlib.suppress(OSError):
                asked[config] = subprocess.Popen(["claude", "auth", "status", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                 stderr=subprocess.DEVNULL, text=True, start_new_session=True, cwd=str(Path.home()),
                                                 env=env if config is None else {**env, "CLAUDE_CONFIG_DIR": config})
    for config, proc in asked.items():
        said = {}
        try:
            said = json.loads(proc.communicate(timeout=max(deadline - time.monotonic(), 0.1))[0])
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
                proc.communicate(timeout=1)
        except ValueError:
            pass
        said = said if isinstance(said, dict) else {}
        answers[config] = {"config": config, "at": t, "loggedIn": said.get("loggedIn"), "loginExpiresAt": said.get("loginExpiresAt")}
    if asked:
        with contextlib.suppress(OSError):
            write_json(path, {"answers": list(answers.values())})
    found = {}
    for config in configs:
        a = answers.get(config) or {"loggedIn": None}
        if isinstance(a["loggedIn"], bool):
            over = ends(a) is not None and ends(a) <= t
            found[config] = over or a["loggedIn"] is False and has_account(config), ends(a)
    return found


def has_account(config):
    """Whether the account file of a login names an account: .claude.json in its CLAUDE_CONFIG_DIR, in the
    home folder for None (handoff.py's account_file())."""
    try:
        return bool(json.loads((Path(config or Path.home()) / ".claude.json").read_text()).get("oauthAccount"))
    except (OSError, ValueError, AttributeError):
        return False


def restore_reasons(command, t):
    """What capacity.conf's restore_check says of tmux's save, as restart-check's reasons of nobody's,
    each `from: "restore"`: exit 0, the save holds, and its lines are notes; exit 1, it does not, and its
    lines (or one) are steps; anything else one step, that it failed. It runs with FLOWKIT_OWN_COMMAND
    set, under which restart-check runs none (a check that asks restart-check itself), in a process group
    of its own that goes after RESTORE_WAIT; its answer is kept in capacity/restore-check.json for
    RESTORE_KEEP. Without the key one note says the save is not checked."""
    said = lambda kind, why: {"kind": kind, "why": why, "until": None, "from": "restore"}
    if not command:
        return [said("note", "tmux's save is not checked: capacity.conf names no restore_check")]
    if os.environ.get(OWN_MARK):
        return [said("note", f"restore_check: not run (called from {os.environ[OWN_MARK]})")]
    kept = state_dir() / "restore-check.json"
    try:
        answer = json.loads(kept.read_text())
        if answer["command"] != command or not 0 <= t - answer["at"] < RESTORE_KEEP:
            answer = None
    except (OSError, ValueError, KeyError, TypeError):
        answer = None
    if answer is None:
        answer = {"command": command, "at": t, **run_check(command, "restore_check")}
        with contextlib.suppress(OSError):
            kept.parent.mkdir(parents=True, exist_ok=True)
            fresh = kept.with_name(f".restore-check.{os.getpid()}")
            fresh.write_text(json.dumps(answer))
            os.replace(fresh, kept)
    if answer["code"] == 0:
        return [said("note", line) for line in answer["lines"]]
    if answer["code"] == 1:
        return [said("step", line) for line in answer["lines"]] or [said("step", "tmux's save does not hold (restore_check): save it first")]
    why = answer["why"] if answer["code"] is None else f"exit {answer['code']}" + (f": {answer['why']}" if answer["why"] else "")
    return [said("step", f"the restore check failed: {why}")]


def run_check(command, own):
    """restore_check or reason_cmd (`own`, named so in OWN_MARK) through the shell from the home folder: {code, lines,
    why}. After RESTORE_WAIT its process group goes and code is None. lines are its output's first, why its last
    error line."""
    ran = {"code": None, "lines": [], "why": ""}
    try:
        proc = subprocess.Popen(command, shell=True, start_new_session=True, cwd=str(Path.home()),
                                env={**os.environ, OWN_MARK: own}, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        try:
            out, err = proc.communicate(timeout=RESTORE_WAIT)
            ran.update(code=proc.returncode, lines=out.splitlines(), why=(err.strip().splitlines() or [""])[-1])
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
                proc.communicate(timeout=2)  # a child that left the group and holds the pipes is not waited for
            ran["why"] = f"it did not answer in {RESTORE_WAIT} s"
    except OSError as e:
        ran["why"] = str(e)
    ran["lines"] = [" ".join(line.split())[:RESTORE_WIDTH] for line in ran["lines"] if line.strip()][:RESTORE_LINES]
    ran["why"] = " ".join(ran["why"].split())[:RESTORE_WIDTH]
    return ran


def waiting_updates():
    """flowkit's own reasons for a restart, `kind` `update`: on macOS each update in its record (UPDATES) that is the
    system's own (`MobileSoftwareUpdate`: no other program's) and newer than this system, `since` its first offer,
    None where the record has none; elsewhere REBOOT_REQUIRED, `since` its time. What cannot be read is no reason.
    FLOWKIT_CAPACITY_UPDATES names a file that stands in for either in tests."""
    record = Path(os.environ.get("FLOWKIT_CAPACITY_UPDATES") or (UPDATES if sys.platform == "darwin" else REBOOT_REQUIRED))
    found = {}
    try:
        if sys.platform != "darwin":
            return [{"kind": "update", "why": f"an update waits for a restart ({REBOOT_REQUIRED})", "since": record.stat().st_mtime}]
        import plistlib
        data = plistlib.loads(record.read_bytes())
        here, offers = version_of(system_version()), data.get("FirstOfferDateDictionary") or {}
        for update in data["RecommendedUpdates"]:
            version = version_of(update.get("Display Version"))
            if update.get("MobileSoftwareUpdate") and version and here and version > here:
                first = offers.get(update.get("Product Key"))  # in UTC, with no zone
                found.setdefault(f"macOS {update['Display Version']} waits in Software Update",
                                 first.replace(tzinfo=timezone.utc).timestamp() if isinstance(first, datetime) else None)
    except Exception:  # a record of another shape raises what it will
        return []
    return [{"kind": "update", "why": why, "since": since} for why, since in found.items()]


def version_of(text):
    """`27.3.1` as the numbers it is compared by, `27.3` as those of 27.3.0; None for what is no version."""
    m = re.match(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(text))
    return m and tuple(int(n or 0) for n in m.groups())


def own_reasons(command, old, t):
    """The user's own reasons for a restart, `kind` `own`: each line that capacity.conf's reason_cmd (`command`,
    run_check()) prints at exit 0, `since` the look that first had these words, by the `old` ones of the last look. One
    that fails claims nothing and leaves a line in the log."""
    ran = run_check(command, "reason_cmd")
    if ran["code"] != 0:
        log("restart-reasons", t, code=ran["code"], why=ran["why"])
        return []
    since = {x["why"]: x["since"] for x in old}
    return [{"kind": "own", "why": line, "since": since.get(line, t)} for line in dict.fromkeys(ran["lines"])]


def read_reasons(ident):
    """capacity/restart-reasons.json as the last look in the boot `ident` wrote it, {} without one of this version:
    one of another boot counts for nothing."""
    try:
        data = json.loads((state_dir() / "restart-reasons.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and data.get("version") == REASONS_VERSION and data.get("bootId") == ident else {}


def pass_reasons():
    """What the tick's pass does for why a restart is needed: capacity/restart-reasons.json, {version, at, bootId,
    reasons}, each {kind, why, since}, written at the first pass of a boot and every REASONS_EVERY after; none with the
    boot's id unknown. It is written twice: under the lock, which makes this look the only one, with waiting_updates()
    and the user's own as the last look had them, then, the lock given back, with what reason_cmd says now."""
    t, ident = now(), boot_id()
    fresh = lambda data: 0 <= t - data.get("at", 0) < REASONS_EVERY
    if ident is None or fresh(read_reasons(ident)):
        return
    command, updates = load_config().get("reason_cmd"), waiting_updates()
    write = lambda own: write_json(state_dir() / "restart-reasons.json",
                                   {"version": REASONS_VERSION, "at": t, "bootId": ident, "reasons": updates + own})
    with lock(1) as got:
        last = read_reasons(ident)
        if not got or fresh(last):
            return
        own = [x for x in last.get("reasons", []) if command and x["kind"] == "own"]
        write(own)
    if command:
        write(own_reasons(command, own, t))


def restart_lines(data):
    """restart-check's text: the cost's sentence, then each wait (the soonest first), step and note,
    once each, and why a restart is needed."""
    reasons = [x for row in data["sessions"] for x in row["reasons"]] + [x for x in data["notes"] if x.get("from") != "cost"]
    order = sorted((x for x in reasons if x["kind"] == "wait"), key=lambda x: x["until"] or 0)
    order += [x for x in reasons if x["kind"] == "step"] + [x for x in reasons if x["kind"] == "note"]
    said = []
    for x in order:
        if (x["kind"], x["why"]) not in said:
            said.append((x["kind"], x["why"]))
    return [f"Restart: {data['cost']['text']}", *(f"{kind} · {why}" for kind, why in said),
            *(f"reason · {x['why']}" for x in data["reasons"])]


def running_path():
    return state_dir() / "running.json"


def read_running():
    """capacity/running.json as the last pass wrote it, {} without one of this version."""
    try:
        data = json.loads(running_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and data.get("version") == RUNNING_VERSION else {}


def restore_path():
    return state_dir() / "restore.json"


def read_restore():
    """capacity/restore.json, the last restore's run, {} without one of this version."""
    try:
        data = json.loads(restore_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and data.get("version") == RESTORE_VERSION else {}


def restore_way(config):
    """By what `restore` brings sessions back: `command`, capacity.conf's restore_cmd; without one `flowkit`, its own way
    (restore.py); None where handoff.conf has a tmux_cmd: what starts tmux then is a restore of the user's too, and two
    at once could run one session twice."""
    return "command" if config.get("restore_cmd") else "flowkit" if beside("backend").setting("tmux_cmd") == "" else None


def lines_path():
    return claude_dir() / "flowkit" / "lines.json"


def read_lines():
    """flowkit/lines.json, {session id: how it was started}, which keep_lines() writes; {} without one of this version."""
    try:
        data = json.loads(lines_path().read_text())
    except (OSError, ValueError):
        return {}
    return data["sessions"] if isinstance(data, dict) and data.get("version") == LINES_VERSION and isinstance(data.get("sessions"), dict) else {}


def keep_lines(data, live):
    """What flowkit's own way back needs of each session in a tmux pane and nobody can say once its process is gone: how it was
    started (restore.py's line(), asked once for a process), whose it is by flowkit/sessions.json (`claim`), whether its name
    was given to it (`named`) and Remote Control was on (`remote`). Kept while running.json (`data`, as a pass is about to
    write it) has the session running, just gone, or missing after a boot. No file where nothing needs it: a command
    line can hold a key, so its owner alone can read it."""
    if data["way"] != "flowkit":
        lines_path().unlink(missing_ok=True)
        return
    old, entries, lines = read_lines(), beside("backend").kept()["sessions"], {}
    for r in live:
        sid, info, entry = r["sessionId"], session_file(r["pid"]), entries.get(r["sessionId"]) or {}
        if not info.get("tmux"):
            continue
        entry = entry if entry.get("pid") == r["pid"] else {}  # not filed yet, or of the process before this one: the next pass knows
        process, kept = [r["pid"], r.get("startedAt") or 0], old.get(sid) or {}
        kept = kept if kept.get("process") == process else {"process": process, **beside("restore").line(r)}
        lines[sid] = {**kept, "claim": {"story": entry.get("story") or "", "adhoc": bool(entry.get("adhoc")),
                                        "workspace": entry.get("workspace") or "", "role": entry.get("role") or "",
                                        "launched": bool(entry.get("launched"))},
                      "named": bool(kept.get("called")) or info.get("nameSource") == "user",
                      "remote": bool(kept.get("connected")) or bool(info.get("bridgeSessionId"))}
    before, t = data["before"] or {"sessions": []}, data["at"]
    for s in [*data["gone"], *(s for s in before["sessions"] if s["id"] not in data["back"] and (s.get("until") or 0) > t)]:
        if s["id"] in old:
            lines.setdefault(s["id"], old[s["id"]])
    if lines != old:
        write_json(lines_path(), {"version": LINES_VERSION, "sessions": lines}, 0o600)


def in_terminal(row):
    """A live session in a terminal: a process, and not one of Claude Code's background sessions."""
    return bool(row.get("pid")) and row.get("kind") != "background"


def transcript_path(sid):
    """A session's transcript, the newest where Claude Code keeps it in more than one folder; None for none."""
    found = []
    for path in (claude_dir() / "projects").glob(f"*/{sid}.jsonl"):
        with contextlib.suppress(OSError):
            found.append((path.stat().st_mtime, str(path)))
    return Path(max(found)[1]) if found else None


def processes():
    """{pid: (its parent, seconds since its start, CPU seconds it used, its command line)} for every
    process now; None when ps does not answer. FLOWKIT_CAPACITY_SHELLS names a file whose text (`pid
    ppid etime time command` lines) stands in for ps's in tests."""
    try:
        if os.environ.get("FLOWKIT_CAPACITY_SHELLS"):
            text = Path(os.environ["FLOWKIT_CAPACITY_SHELLS"]).read_text()
        else:  # `ww` and no terminal on stdin: a line is never cut to a window's width
            text = subprocess.run(["ps", "-axwwo", "pid=,ppid=,etime=,time=,command="], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    out = {}
    for line in text.splitlines():
        parts = line.split(None, 4)
        with contextlib.suppress(ValueError):
            if len(parts) == 5:
                out[int(parts[0])] = (int(parts[1]), ps_seconds(parts[2]), ps_seconds(parts[3]), parts[4])
    return out


def ps_seconds(text):
    """A time as ps prints it, `[[dd-]hh:]mm:ss`, or `mmm:ss.cc` (macOS's CPU time, a comma in some languages), in seconds."""
    days, _, rest = text.rpartition("-")
    total = 0.0
    for part in rest.split(":"):
        total = total * 60 + float(part.replace(",", "."))
    return int(days or 0) * DAY + total


def shells():
    """{a process's pid: how many shells it runs now}: Claude Code runs a Bash command and a Monitor's
    script as a shell that sources its snapshot (SHELL_CHILD), a child of the session's process,
    whether the session or one of its subagents started it. None when ps does not answer (processes())."""
    table = processes()
    if table is None:
        return None
    out = {}
    for parent, _, _, command in table.values():
        if SHELL_CHILD.search(command):
            out[parent] = out.get(parent, 0) + 1
    return out


def turn_over(row, kept, running_shells, t):
    """For a session `claude agents` calls busy whose own record (Claude Code's, of its process)
    says `shell`: its last turn ended and a background shell still runs. Its entry in running.json:
    `session`; `statusAt`, the record's statusUpdatedAt, which every turn and compaction moves;
    `work`, the background work its transcript shows open (transcripts.py's background()), read
    again only when `kept`, the last pass's entry, is of another session or statusAt; `shells`, the
    shells its process runs (`running_shells`, shells()); and `watches`, its open work at `t` when
    that is watches alone (WATCHES) and no more shells run than its Monitors: a subagent's
    background command is in no transcript of the session's own. A record that moved while the
    transcript was read gives none, as does any other session."""
    sid, pid = row.get("sessionId"), row.get("pid")
    info = session_file(pid)
    if row.get("status") != "busy" or info.get("sessionId") != sid or info.get("status") != "shell":
        return None
    entry = {"session": sid, "statusAt": info.get("statusUpdatedAt")}
    if isinstance(kept, dict) and [kept.get("session"), kept.get("statusAt")] == [sid, entry["statusAt"]] \
            and isinstance(kept.get("work"), list):
        work = kept["work"]
    else:
        path = transcript_path(sid)
        if path is None:
            return None
        tx = transcript_reader()
        work = tx.background(tx.since(path, (row.get("startedAt") or 0) / 1000))
        again = session_file(pid)
        if [again.get("sessionId"), again.get("status"), again.get("statusUpdatedAt")] != [sid, "shell", entry["statusAt"]]:
            return None
    open_ = transcript_reader().open_work(work, t)
    count = None if running_shells is None else running_shells.get(pid, 0)
    free = bool(open_) and all(w[0] in WATCHES for w in open_) and count is not None \
        and count <= sum(w[0] == "monitor" for w in open_)
    return {**entry, "work": work, "shells": count, "watches": open_ if free else []}


def pass_running(rows, t):
    """`running`, the tick's pass, apart from anything that polls the board: capacity/running.json
    with this boot's id (`bootId`) and time (`boot`), the live sessions in a terminal (`running`),
    the entry of each that `claude agents` calls busy while its turn is over (`background`, by its
    process's pid, turn_over()), and turned()'s `gone`, `before` and `back`; and how each was started, for flowkit's
    own way back (keep_lines()). One pass at a time
    (running.lock): one that finds another at work writes nothing, as does one that cannot read the
    boot id; with `claude agents` unknown (rows None) only a new boot's turn is written, with nobody
    known live, so that the boot's first pass is the tick's first. Returns what it wrote, None when it
    wrote nothing."""
    state_dir().mkdir(parents=True, exist_ok=True)
    with open(state_dir() / "running.lock", "w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None
        ident = boot_id()
        if ident is None:
            return None
        old = read_running()
        if rows is None and old.get("bootId") in (None, ident):
            return None
        boot, counted = booted(), shells() if rows is not None else None
        live = [r for r in rows or [] if in_terminal(r)]
        kept = old.get("background") if isinstance(old.get("background"), dict) else {}
        background = {}
        for r in live:
            entry = turn_over(r, kept.get(str(r["pid"])), counted, t)
            if entry:
                background[str(r["pid"])] = entry
        sessions = [{"id": r["sessionId"], "name": r.get("name") or "", "cwd": r.get("cwd") or "", "pid": r["pid"],
                     "pane": session_file(r["pid"]).get("tmux") or None} for r in live]
        config = load_config()
        data = {"version": RUNNING_VERSION, "at": t, "bootId": ident, "boot": boot,
                "command": bool(config.get("restore_cmd")), "way": restore_way(config), "running": sessions, "background": background,
                **turned(old, ident, boot, live, t)}
        try:
            keep_lines(data, live)
        except Exception as e:  # nobody reads this process's output, and the rest of the pass counts for more
            log("lines", t, why=f"{type(e).__name__}: {e}"[:RESTORE_WIDTH])
        write_json(running_path(), data)
    return data


def prepared(old, boot):
    """Whether the user had got ready for the restart between the last pass of running.json `old` and the boot at
    `boot`: a restart hold with a limit was set in that pass's boot and not over at it, and the login before the
    boot ended in order (login_ended()) or the system has another build now, since an update starts the record
    of logins anew. What cannot be read is a no: the user presses then, as after a crash."""
    hold = read_hold() or {}
    try:
        stood = hold["limit"] and hold["bootId"] and hold["bootId"] == old.get("bootId") and hold["until"] > old["at"]
    except (KeyError, TypeError):
        return False
    if not stood:
        return False
    build = system_build()
    return bool(build and hold.get("os")) and build != hold["os"] or login_ended(boot)


def login_ended(boot):
    """Whether the user's last login at the screen before the boot at `boot` ended in order: the newest of `LC_ALL=C last
    -y` (macOS) that began before the boot's own minute, since it tells whole minutes, has a time or `shutdown`
    as its end, not `crash`. False when nothing says so. FLOWKIT_CAPACITY_LAST names a file whose text stands
    in for its answer in tests."""
    try:
        if os.environ.get("FLOWKIT_CAPACITY_LAST"):
            text = Path(os.environ["FLOWKIT_CAPACITY_LAST"]).read_text()
        else:
            text = subprocess.run(["last", "-y"], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                  timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout
        me = pwd.getpwuid(os.getuid()).pw_name
        for who, began, end in CONSOLE.findall(text):
            if who == me and time.mktime(time.strptime(began, "%a %b %d %Y %H:%M")) + 60 <= boot:
                return end not in ("", "crash")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        pass
    return False


def turned(old, ident, boot, live, t):
    """running.json's `gone`, `before` and `back` as a pass at `t` writes them after the file `old`,
    with `live` the rows of the sessions in a terminal now. In the same boot, a session that left
    `running` since, with its process, joins `gone`, which keeps each, with when it was last seen (`seen`), GONE seconds
    after that; `before` stays, its sessions `aside` where a tmux server started empty (put_aside()).
    A new boot id (`ident`) turns the last pass's `running` and `gone`,
    with the old `before` sessions not back yet and still looked for, into `before` ({at: the last
    pass's time, sessions}), each new one looked for until RESTORE_HOURS after this boot (`until`),
    each old one `carried` (it did not run just before this boot); each with its `role` (role_of(), by
    the story files and boards as they are now; a carried one keeps the role its own turn gave it) and
    `story` (a slice's, else None); `gone` and `back` start empty; `before.turned` is `t`, the first
    pass of the boot, which the restart hold after a boot counts from (boot_hold), and `before.prepared` whether the
    user had got ready for it (prepared()). Either way `back`
    ({id: the id it runs as}) takes the `before` sessions that run now (returned()). A reader that
    finds the file of an older boot applies the same turn (running_read())."""
    prior = old.get("before") if isinstance(old.get("before"), dict) else None
    back = dict(old["back"]) if isinstance(old.get("back"), dict) else {}
    last = [{**s, "seen": old.get("at")} for s in old.get("running") or [] if isinstance(s, dict) and s.get("id")] + \
        [s for s in old.get("gone") or [] if isinstance(s, dict) and s.get("id")]
    if old.get("bootId") not in (None, ident):
        until = (t if boot is None else boot) + RESTORE_HOURS * 3600
        carried = [{**s, "carried": True} for s in (prior or {}).get("sessions") or []
                   if isinstance(s, dict) and s.get("id") and s["id"] not in back and (s.get("until") or 0) > t]
        sessions = {}
        for s in [{**s, "until": until, "carried": False} for s in last] + carried:
            sessions.setdefault(s["id"], s)
        members, coords = stories()[0], coordinators()
        for s in sessions.values():
            if s.get("role") is None:
                s["role"] = role_of(s.get("name"), members, coords)
                s["story"] = members.get(s.get("name")) if s["role"] == "slice" else None
        prior, back, gone = {"at": old.get("at"), "turned": t, "prepared": prepared(old, boot), "sessions": list(sessions.values())}, {}, []
    else:
        ids, pids = {r["sessionId"] for r in live}, {r["pid"] for r in live}  # after a /clear its process runs on as another
        gone = [s for s in last if s["id"] not in ids and s.get("pid") not in pids and t - (s.get("seen") or 0) <= GONE]
    if prior:
        back.update({k: r["sessionId"] for k, r in returned([s for s in prior["sessions"] if s["id"] not in back], live).items()})
    return {"gone": gone, "before": prior, "back": back}


def returned(sessions, live):
    """{id: the live row}, for each of the `sessions` (running.json's) that a live session in a
    terminal stands for: its own id, else the same name, not empty, and folder (one started afresh
    in its place)."""
    by_id = {r.get("sessionId"): r for r in live}
    by_name = {(r.get("name"), r.get("cwd")): r for r in live if r.get("name")}
    found = {}
    for s in sessions:
        row = by_id.get(s.get("id")) or (by_name.get((s.get("name"), s.get("cwd"))) if s.get("name") else None)
        if row:
            found[s["id"]] = row
    return found


def running_now(rows, t):
    """running.json as at `t`: a pass's, run here; when it wrote nothing (another at work, the boot
    id unknown), running_read()'s."""
    data = pass_running(rows, t)
    return running_read(rows, t) if data is None else data


def running_read(rows, t):
    """running.json as at `t` with no pass and nothing written: the file, turned as a pass would turn
    it when it is of an older boot than this one; `rows` None is nobody live. Such a turn's
    `before.turned` is the boot's time once the tick has started a pass in this boot (capacity/.running,
    the tick's stamp, at or after the boot), which writes it soon, so a pass that never writes holds
    no longer than BOOT_HOLD after the boot; else null: no tick, no first pass, or the boot's time unknown."""
    data, ident = read_running(), boot_id()
    if ident is not None and data.get("bootId") not in (None, ident):
        boot = booted()
        data = {**data, "bootId": ident, **turned(data, ident, boot, [r for r in rows or [] if in_terminal(r)], t)}
        try:
            ticked = boot is not None and (state_dir() / ".running").stat().st_mtime >= boot
        except OSError:
            ticked = False
        data["before"]["turned"] = boot if ticked else None
    return data


def hold_lifted(ident):
    """Whether `restart-hold off` ran in the boot whose id is `ident`: capacity/restart-hold-off
    ({at, by, bootId}) names it; with either id unknown, its `at` is at or after the last boot."""
    try:
        mark = json.loads((state_dir() / "restart-hold-off").read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(mark, dict):
        return False
    if ident and mark.get("bootId"):
        return mark["bootId"] == ident
    boot = booted()
    return boot is not None and isinstance(mark.get("at"), (int, float)) and mark["at"] >= boot


def boot_hold(rows, t):
    """The restart hold after a boot: while capacity.conf names a restore_cmd and sessions that ran in
    a tmux pane just before this boot are missing (missing(), restorable and not carried), launches
    wait until they are back, a restore run of this boot has ended (restore.json of this boot's id
    that says done, but declined, or running with its pid gone), BOOT_HOLD seconds after the boot's
    first pass (running.json's before.turned, the boot's time in a reader's own turn before that pass;
    a turn of 0.37.0 has none and holds nothing), or
    `restart-hold off` lifted it in this boot (hold_lifted). Where flowkit brings them back itself (restore_way()), whom
    nobody may ever ask for, they wait only while such a run is at work. Read only (running_read); with `claude
    agents` unknown (rows None) the pass's `back` alone says who is back. {until, names} while it
    holds, else None."""
    way, run = restore_way(load_config()), read_restore()
    if way != "command" and not own_run(run):
        return None
    data = running_read(rows, t)
    prior = data.get("before") if isinstance(data.get("before"), dict) else {}
    first = prior.get("turned") if way == "command" else run["started"]
    if not isinstance(first, (int, float)) or t >= first + BOOT_HOLD or hold_lifted(data.get("bootId")):
        return None
    if run.get("bootId") and run["bootId"] == data.get("bootId") and (
            run.get("state") == "done" and run.get("result") != "declined"
            or run.get("state") == "running" and not pid_alive(run.get("pid"))):
        return None
    names = [restore_view(s)["name"] for s in missing(data, rows or [], t) if s["restorable"] and not s.get("carried")]
    return {"until": first + BOOT_HOLD, "names": names} if names else None


def own_run(run):
    """Whether `run`, restore.json's, is flowkit's own way at work now."""
    return run.get("way") == "flowkit" and run.get("state") == "running" and run.get("bootId") == boot_id() and pid_alive(run.get("pid"))


def end_run():
    """Ends flowkit's own run where one is at work, for a removal, which then finds whom it took up as it finds any launch's."""
    run = read_restore()
    if own_run(run):
        with contextlib.suppress(OSError):
            os.kill(run["pid"], signal.SIGTERM)
        for _ in range(50):
            if not pid_alive(run["pid"]):
                break
            time.sleep(0.1)


def missing(data, rows, t):
    """The sessions running.json `data` says ran before the boot and are not back: not in its
    `back`, not live in `rows` (returned()), of no recorded close (stories()) and still looked for at
    `t` (their `until`). Each with `restorable` (a tmux pane was recorded) and `tried` (the last
    restore in this boot did not bring it back, restore.json)."""
    prior = data.get("before")
    if not isinstance(prior, dict):
        return []
    back = data.get("back") if isinstance(data.get("back"), dict) else {}
    closed = stories()[1]
    looked = [s for s in prior.get("sessions") or [] if isinstance(s, dict) and s.get("id") and s["id"] not in back
              and s["id"] not in closed and (s.get("until") or 0) > t]
    live = returned(looked, [r for r in rows if in_terminal(r)])
    run = read_restore()
    tried = {s.get("id") for s in run.get("sessions") or [] if isinstance(s, dict) and s.get("tried")} \
        if run.get("bootId") == data.get("bootId") else set()
    return [{**s, "restorable": bool(s.get("pane")), "tried": s["id"] in tried} for s in looked if s["id"] not in live]


def region_locale():
    """The UTF-8 locale of the user's region, as Terminal sets LANG: `defaults read -g AppleLocale`
    (en_US, de_AT, en_GB@rg=bgzzzz) with .UTF-8 when `locale -a` lists it, else en_US.UTF-8."""
    try:
        region = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True,
                                timeout=5).stdout.strip().split("@")[0]
        listed = subprocess.run(["locale", "-a"], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return "en_US.UTF-8"
    return f"{region}.UTF-8" if region and f"{region}.UTF-8" in listed else "en_US.UTF-8"


def timer_lags():
    """Whether launchd runs the tick's timer in a class below an app's. What the tick starts keeps that class: a tmux
    server that a restore starts from it, and every session and build in it, would run below the rest of this computer
    until the next restart. The class is the one launchd loaded (`spawn type` in `launchctl print`), which
    `/handoff:setup` writes as `Interactive` since 0.56.0. False where no timer is loaded, there is no launchd or
    the answer does not say. FLOWKIT_LAUNCHCTL names another program in tests."""
    try:
        said = subprocess.run([os.environ.get("FLOWKIT_LAUNCHCTL") or "launchctl", "print", f"gui/{os.getuid()}/flowkit.tick"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    kind = SPAWN_TYPE.search(said)
    return kind is not None and kind[1] != "interactive"


def restore_env():
    """restore_cmd's environment, from an allowlist (RESTORE_ENV, every XDG_ and LC_ name): a tmux
    server the command starts hands its environment to every pane, so to every session it brings
    back and every later launch there, for the server's whole life. PATH has ~/.local/bin,
    /opt/homebrew/bin and /usr/local/bin first and the plugins' own bin folders taken out; on macOS
    with none of LANG, LC_ALL and LC_CTYPE, LANG is the region's (region_locale())."""
    env = {k: v for k, v in os.environ.items() if k in RESTORE_ENV or k.startswith(("XDG_", "LC_"))}
    head = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    rest = [p for p in (os.environ.get("PATH") or os.defpath).split(os.pathsep)
            if p and p not in head and not PLUGIN_BIN.search(p)]
    env["PATH"] = os.pathsep.join(head + rest)
    if sys.platform == "darwin" and not any(env.get(k) for k in ("LANG", "LC_ALL", "LC_CTYPE")):
        env["LANG"] = region_locale()
    return env


@contextlib.contextmanager
def empty_start():
    """While flowkit-start starts an empty tmux server itself: restore_env(), the environment for it, which every pane
    of it keeps, with restore.lock held so that no restore begins meanwhile; None while one is at work."""
    state_dir().mkdir(parents=True, exist_ok=True)
    with open(state_dir() / "restore.lock", "w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield None
            return
        yield restore_env()


def put_aside(t):
    """Once a tmux server started empty at `t`: the sessions from before the boot that are still looked for are `aside`
    in running.json's `before`, and looked for until RESTORE_HOURS after `t`. tmux's save is soon that of the new
    sessions, so a plain restore leaves them alone, and `restore --beside` brings them back."""
    pass_running(None, t)  # the turn of a boot whose first pass has not come yet
    with open(state_dir() / "running.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)  # a pass at work is over in seconds
        data = read_running()
        before, back = data.get("before"), data.get("back") or {}
        if not isinstance(before, dict) or data.get("bootId") != boot_id():
            return
        write_json(running_path(), {**data, "before": {**before, "sessions": [
            {**s, "aside": True, "until": t + RESTORE_HOURS * 3600} if s["id"] not in back and (s.get("until") or 0) > t else s
            for s in before["sessions"]]}})


def run_restore(command, own=None, limit=None, ids=()):
    """restore_cmd through the shell from the home folder, with no terminal and restore_env(), the `ids` of the
    sessions it is to bring back beside the ones that run in RESTORE_IDS (and save_cmd the same way, named by
    `own` in OWN_MARK):
    {code, why, lines, said}. Its output goes to files and its process is waited for, not its output: a
    process it leaves behind (a tmux server) holds nothing of ours open. After `limit` seconds, else RESTORE_RUN,
    its process group goes and code is None; a tmux server it started has a group of its own and
    stays, its restore maybe still at work. lines are its output's first, why its last error line, said
    the last line it printed (last_line()): its errors' first when it exited other than 0, else its output's."""
    limit = limit or RESTORE_RUN
    ran = {"code": None, "why": "", "lines": [], "said": None}
    with tempfile.TemporaryFile("w+", errors="replace") as out, tempfile.TemporaryFile("w+", errors="replace") as err:
        try:
            proc = subprocess.Popen(command, shell=True, start_new_session=True, cwd=str(Path.home()),
                                    env={**restore_env(), **({OWN_MARK: own} if own else {}),
                                         **({RESTORE_IDS: " ".join(ids)} if ids else {})},
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            try:
                ran["code"] = proc.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                ran["why"] = f"it did not end in {limit} s"
        except OSError as e:
            ran["why"] = str(e)
        out.seek(0)
        err.seek(0)
        output, errors = out.read(), err.read()
        ran["lines"] = [" ".join(line.split())[:RESTORE_WIDTH] for line in output.splitlines() if line.strip()][:RESTORE_LINES]
        ran["why"] = " ".join((ran["why"] or (errors.strip().splitlines() or [""])[-1]).split())[:RESTORE_WIDTH]
        ran["said"] = last_line(errors) or last_line(output) if ran["code"] != 0 else last_line(output) or last_line(errors)
    return ran


def save_tmux(command, rows):
    """Saves tmux for a restart hold with a limit by capacity.conf's save_cmd (`command`), run as restore_cmd is
    (run_restore()): its exit 0 is a save, NOTHING_RESTORED that there is nothing to save here and nothing was
    touched, anything else no save. Never while a restore runs (restore.lock, held meanwhile, so that none
    starts either) or launches wait for the sessions from before the boot (boot_hold()): it would write over
    the save that has them. The kept answer of restore_check is from before it and goes. Returns ({at, code,
    said}, None), `at` when it was over and `said` its last line, or why there is no save; or (None, why it cannot be now)."""
    if not command:
        return {"at": now(), "code": None, "said": "capacity.conf names no save_cmd"}, None
    after = boot_hold(rows, now())
    if after:
        return None, f"the sessions from before the last restart are not back yet ({', '.join(after['names'])})"
    started = time.monotonic()
    with open(state_dir() / "restore.lock", "w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return None, "a restore is at work"
        ran = run_restore(command, "save_cmd")
    (state_dir() / "restore-check.json").unlink(missing_ok=True)
    code, t = ran["code"], now()
    said = ran["said"] if code in (0, NOTHING_RESTORED) else ran["why"] if code is None else ran["said"] or f"exit {code}"
    log("restart-hold", t, state="save", code=code, took=round(time.monotonic() - started, 1))
    return {"at": t, "code": code, "said": said}, None


def pass_hold(rows):
    """What the tick's pass does for a restart hold with a limit: move_hold(), one pass at a time
    (restart-hold.lock), since a save may outlast the next tick. A pass that finds another such hold set
    meanwhile goes on with that one: its own first pass found this one at work and ended."""
    if not (state_dir() / "restart-hold").exists():
        return
    with open(state_dir() / "restart-hold.lock", "w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        done = None
        while (hold := restart_hold()) and hold.get("limit") and hold["at"] != done:
            move_hold(hold["at"], rows if done is None else snapshot())
            done = hold["at"]


def move_hold(at, rows):
    """One pass over the restart hold with a limit that was set at `at`, toward its `readyAt`. It saves tmux
    (save_tmux()) at the first pass, when it gets ready, and for a session in a pane that no save of its has,
    HOLD_AGAIN apart: a shutdown only takes sessions away, so it starts no save. It looks (look_hold()) after a save,
    when a status changed or HOLD_AGAIN passed, and at every pass while it could be ready. It is ready once a look is
    quiet (`why` `quiet`) or at the `limit`, after a save of that same pass, and a turn that begins later takes nothing
    back: `cost` and `steps` go on, `waits` stays. While tmux cannot be saved yet it is ready at the limit alone. What
    it writes counts only while this hold stands (keep_hold())."""
    hold = read_hold() or {}
    if hold.get("at") != at:
        return
    config = load_config()
    command, saved, ready = config.get("save_cmd"), hold.get("saved"), hold.get("readyAt")
    t, here, looked = now(), in_panes(rows), hold.get("looked") or {"at": 0}
    late = ready is None and t >= hold["limit"]
    had = set(hold.get("panes") or []) if saved and saved["code"] in (0, NOTHING_RESTORED) else set()  # a save that failed has nobody
    saves = saved is None or late or bool(command and here - had) and not 0 <= t - saved["at"] < HOLD_AGAIN
    if not saves and (ready or hold.get("waits")) and looked.get("of") == statuses(rows) and 0 <= t - looked["at"] < HOLD_AGAIN:
        return
    for again in (False, True):
        why = None
        if saves:
            done, why = save_tmux(command, rows)
            if done or late and saved is None:
                saved = done or {"at": now(), "code": None, "said": why}
                if not keep_hold(at, saved=saved, **({"panes": sorted(here)} if saved["code"] in (0, NOTHING_RESTORED) else {})):
                    return
            rows = snapshot() if done and command else rows
        owed = [f"tmux waits to be saved: {why}"] if why else \
            [f"tmux was not saved: {saved['said']}"] if command and saved["code"] not in (0, NOTHING_RESTORED) else []
        if timer_lags() and restore_way(config):
            owed.append(OLD_TIMER)
        new, quiet = look_hold(rows, hold.get("waits") or [], owed)
        quiet = quiet and not why
        if again or saves or ready or not quiet or not command:
            break
        saves = True  # nothing is left: saved once more, and looked at once more
    if ready:
        new.pop("waits", None)
    elif quiet or late:
        new.update(readyAt=now(), why="quiet" if quiet else "limit")
    if keep_hold(at, **new) and "readyAt" in new:
        log("restart-hold", new["readyAt"], state="ready", why=new["why"])


def look_hold(rows, waited, owed):
    """A look for a restart hold with a limit (restart_look()): (what it keeps of it, whether it is quiet). It keeps
    the `cost`, the `steps` that are the user's, those of `owed` first, and what is left to wait for (`waits`), but of
    a look `claude agents` or `ps` did not answer, which says of nobody that they are done. Quiet is nothing left to wait for and everybody
    of `waited`, the last look's, still listed: one that is gone may be going with a shutdown, which the next look settles."""
    t = now()
    try:
        data, waits = restart_look(rows, {}, t)
    except Exception as e:  # nobody reads this process's output: the hold says it, and its clock goes on
        data, waits = {"cost": {"level": "unknown", "text": f"not known ({e})"}, "sessions": [], "notes": []}, []
    reasons = [x for row in data["sessions"] for x in row["reasons"]] + data["notes"]
    new = {"cost": {k: data["cost"][k] for k in ("level", "text")}, "steps": owed + [x["why"] for x in reasons if x["kind"] == "step"],
           "looked": {"at": t, "of": statuses(rows)}}
    if data["cost"]["level"] == "unknown":
        return new, False
    listed = {r.get(k) for r in rows if r.get("pid") for k in ("sessionId", "name")}
    return {**new, "waits": waits}, not waits and all((w["sessionId"] or w["name"]) in listed for w in waited)


def keep_hold(at, **fields):
    """Writes `fields` into the restart hold that was set at `at`, under the lock, and says whether it did: not once
    that one was lifted, set anew or over meanwhile, and not without the lock."""
    with lock(5) as got:
        hold = restart_hold()
        if not got or not hold or hold["at"] != at:
            return False
        write_json(state_dir() / "restart-hold", {**read_hold(), **fields})
        return True


def in_panes(rows):
    """The ids of the live sessions in a tmux pane, by Claude Code's own record of each."""
    return {r["sessionId"] for r in rows or [] if in_terminal(r) and session_file(r["pid"]).get("tmux")}


def statuses(rows):
    """One number for who lives with which status now; None with `claude agents` unknown."""
    return None if rows is None else zlib.crc32(json.dumps(sorted([r["sessionId"], str(r.get("status"))] for r in rows if r.get("pid"))).encode())


def start_pass():
    """Starts the tick's pass now, detached: a restart hold with a limit does not wait for the next tick."""
    with contextlib.suppress(OSError):
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "running"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def last_line(text):
    """The last line of `text` with anything in it, terminal sequences and control and format characters
    (Unicode Cc, Cf) taken out, its spaces made single, cut to RESTORE_WIDTH; None for none."""
    for line in reversed(text.splitlines()):
        line = " ".join("".join(" " if c.isspace() else "" if unicodedata.category(c) in ("Cc", "Cf") else c
                                for c in ESCAPES.sub("", line)).split())
        if line:
            return line[:RESTORE_WIDTH]
    return None


def restore_view(s, row=None, states=None, why=None):
    """A session as `restore` tells of it: id, name (else its folder, else its id's first 8), cwd,
    pane, restorable, aside (put_aside()), tried, role and story (as its turn gave them; None in a turn of 0.37.0), and
    once back (`row`, the live one) `as`, the id it runs as when that is another, `status`, its
    row's (busy, idle, waiting), and `login`, `ok` or `out` where `states` (login_states()) has it; null while it is not.
    `why`: flowkit's own way's sentence for one it did not bring back, else null."""
    return {"id": s["id"], "name": s.get("name") or os.path.basename((s.get("cwd") or "").rstrip("/")) or s["id"][:8],
            "cwd": s.get("cwd") or "", "pane": s.get("pane"), "restorable": bool(s.get("restorable")),
            "aside": bool(s.get("aside")), "tried": bool(s.get("tried")), "why": why, "role": s.get("role"),
            "story": s.get("story"), "as": row["sessionId"] if row and row["sessionId"] != s["id"] else None,
            "status": row.get("status") if row else None,
            "login": (states or {}).get(row["sessionId"]) if row else None}


NO_RUN = {"version": RESTORE_VERSION, "result": "refused", "why": None, "by": None, "way": None, "state": None, "pid": None, "bootId": None,
          "started": None, "ended": None, "sessions": [], "ran": None}  # restore.json's fields, as `restore` tells of no run


def restore_prepared(data, rows):
    """The tick's pass after a restart the user had got ready for (`before.prepared` of `data`, pass_running()'s, None
    when another pass is at work): starts the restore by itself, detached, once `claude agents` answers, while the boot's
    first pass is younger than BOOT_HOLD and restore.json has no run of this boot, whoever began it. So one
    preparation is one run: what went wrong with it, or goes wrong here, is in restore.json, and the user presses then.
    None while the timer's class would stay with what it starts (timer_lags())."""
    t, before = now(), (data or {}).get("before") or {}
    if rows is None or not before.get("prepared") or t >= before["turned"] + BOOT_HOLD or \
            read_restore().get("bootId") == data["bootId"] or not data["way"] or timer_lags():
        return
    try:
        restore(rows, detach=True, t=t, by="prepared")
    except Exception as e:  # nobody reads this process's output
        with contextlib.suppress(OSError):
            write_json(restore_path(), failed_run({**NO_RUN, "by": "prepared", "bootId": data["bootId"], "started": t}, e))


def failed_run(run, e):
    """The `run` of restore.json that ended on the exception `e`, of flowkit's own: nobody knows who is back."""
    return {**run, "state": "done", "ended": now(), "result": "unknown",
            "ran": {"code": None, "why": f"the restore failed: {e}"[:RESTORE_WIDTH], "lines": [], "said": None}}


def restore(rows, detach=False, t=None, by="press", beside=False):
    """`restore`: brings back the sessions that ran before the boot and are missing (missing()), but those
    put aside (put_aside()), whom only `beside` brings back, with the rest, each named to the command; by
    capacity.conf's restore_cmd, else flowkit's own way (`way`, restore_way()), which a detached worker runs (restore --worker, restore_run()) so
    that its caller may go at any time: the worker holds capacity/restore.lock, handed over, for its
    whole life, and a run is refused while it lives. It runs only for a restorable one. With
    `detach` it returns as soon as the worker has its job (`started`), else once the worker ends.
    `by` is who asked for the run: `press`, or `prepared` for restore_prepared(), whose second look under the lock at
    whether this boot had a run is here: two of its passes at once make one.
    Returns (exit code, one object: restore.json's fields with `result` and `why`)."""
    t = now() if t is None else t
    said = {**NO_RUN}
    state_dir().mkdir(parents=True, exist_ok=True)
    with open(state_dir() / "restore.lock", "w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return RESTORE_REFUSED, {**said, **read_restore(), "result": "refused", "why": "running"}
        if rows is None:
            return RESTORE_REFUSED, {**said, "why": "unknown"}
        data = running_now(rows, t)
        gone = missing(data, rows, t)
        said.update(bootId=data.get("bootId"), sessions=[restore_view(s) for s in gone])
        gone = [s for s in gone if beside or not s.get("aside")]
        if not any(s["restorable"] for s in gone) or by == "prepared" and read_restore().get("bootId") == said["bootId"]:
            return 0, {**said, "result": "nothing"}  # `sessions` still has everybody: those aside among them
        said.update(sessions=[restore_view(s) for s in gone])
        config = load_config()
        command, way = config.get("restore_cmd"), restore_way(config)
        if not way:
            return RESTORE_REFUSED, {**said, "why": "no-command"}
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "restore", "--worker"],
                                pass_fds=(held.fileno(),), start_new_session=True, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
        run = {**said, "result": None, "by": by, "way": way, "state": "running", "pid": proc.pid, "started": t}
        write_json(restore_path(), run)  # before the worker has its job, so before anything it writes
        with contextlib.suppress(OSError):
            proc.stdin.write(json.dumps({"command": command, "sessions": gone, "run": run, "beside": beside}))
        with contextlib.suppress(OSError):
            proc.stdin.close()
    if detach:
        return 0, {**run, "result": "started"}
    proc.wait()
    done = read_restore()
    if done.get("pid") != proc.pid or done.get("state") != "done":
        return RESTORE_UNKNOWN, {**run, "result": "unknown"}
    return {"done": 0, "partly": RESTORE_PARTLY, "declined": RESTORE_DECLINED}.get(done.get("result"), RESTORE_UNKNOWN), \
        {**done, "why": None}


def own_restore(gone):
    """flowkit's own way back (restore.py), as run_restore() answers for a restore_cmd, with `stayed`: why each that did not
    come back did not, by id, whole, since it can name the command to type."""
    ran = beside("restore").bring_back(gone, read_lines(), restore_env(), now())
    lines = [" ".join(line.split())[:RESTORE_WIDTH] for line in ran["lines"]]  # the last says how many came: it stays whatever is cut
    return {**ran, "lines": lines[:-1][:RESTORE_LINES] + lines[-1:], "said": last_line(ran["said"]),
            "stayed": {sid: " ".join(why.split()) for sid, why in ran["stayed"].items()}}


def restore_worker():
    """`restore --worker`, the run restore() starts: its job on stdin (the command, the missing
    sessions, the run as restore.json has it, whether it is `--beside`), restore.lock held for its whole life. Writes
    restore.json done, with restore_run()'s result, or unknown when the run failed."""
    try:
        job = json.loads(sys.stdin.read())
        command, gone, run, beside = job["command"], job["sessions"], job["run"], job.get("beside", False)
    except (ValueError, KeyError, TypeError):
        return 1  # its caller went before it handed the job over: restore.json names a pid that is gone
    try:
        done = restore_run(command, gone, run, beside)
    except Exception as e:  # nobody reads this process's output: restore.json says it
        done = failed_run(run, e)
    write_json(restore_path(), done)
    return 0


def restore_run(command, gone, run, beside=False):
    """The worker's run: restore_cmd (run_restore()), handed the ids of the restorable of `gone` where it is to bring them
    back `beside` the sessions that run, or without a command flowkit's own way (restore.py's bring_back()), then a look every RESTORE_LOOK seconds until
    every restorable session of `gone` (missing()'s) is back, listed at two looks in a row (its own
    id, else its name and folder: returned()), or RESTORE_QUIET seconds pass with none new, or
    RESTORE_MOST seconds. Returns `run` done: its result (done; partly, the rest now `tried`; unknown
    when `claude agents` did not answer the last look; declined, at once, when the command exited
    NOTHING_RESTORED: nobody looked for, nobody tried anew) and each session's view. A run nobody pressed (`by`
    `prepared`) has longer times (PREPARED_RUN) and looks for them after a declined command too: the terminal's own
    restore was first then, and brings them back. It is declined all the same while one is not back, with nobody
    tried, so that launches wait on (boot_hold())."""
    alone = run.get("by") == "prepared"
    limit, quiet, most = (PREPARED_RUN, PREPARED_QUIET, PREPARED_MOST) if alone else (RESTORE_RUN, RESTORE_QUIET, RESTORE_MOST)
    ran = run_restore(command, limit=limit, ids=[s["id"] for s in gone if s["restorable"]] if beside else ()) if command else \
        own_restore([s for s in gone if s["restorable"]])
    stayed = ran.pop("stayed", {})  # a session's own, not the run's: `ran` is a restore_cmd's shape
    declined = ran["code"] == NOTHING_RESTORED
    if declined and not alone:
        log("restore", now(), result="declined", code=ran["code"], by=run.get("by"))
        return {**run, "state": "done", "ended": now(), "result": "declined", "sessions": [restore_view(s) for s in gone], "ran": ran}
    want = {s["id"] for s in gone if s["restorable"]}
    back, first, rows = {}, {}, None
    start = last = time.monotonic()
    while True:
        rows = snapshot()
        if rows is not None:
            listed = returned(gone, [r for r in rows if in_terminal(r)])
            first = {k: r for k, r in first.items() if k in listed}  # one that was not listed again starts over
            for k, r in listed.items():
                if k not in back:
                    last = time.monotonic()
                (back if k in back or k in first else first)[k] = r
        if want <= back.keys() or time.monotonic() - last >= quiet or time.monotonic() - start >= most:
            break
        time.sleep(RESTORE_LOOK)
    result = "done" if want <= back.keys() else "declined" if declined else "partly" if rows is not None else "unknown"
    states = login_states([r["sessionId"] for r in back.values()], now())
    sessions = [restore_view({**s, "tried": s["id"] in want - back.keys() and (result == "partly" or s["tried"])},
                             back.get(s["id"]), states, None if s["id"] in back else stayed.get(s["id"])) for s in gone]
    log("restore", now(), result=result, code=ran["code"], back=len(want & back.keys()), missing=len(want - back.keys()), by=run.get("by"))
    return {**run, "state": "done", "ended": now(), "result": result, "sessions": sessions, "ran": ran}


def look_logins(rows):
    """The tick's pass over the sessions the last restore of this boot brought back on a login that was `out`: asks
    each such login again, once a minute (login_answers() keeps the answer so long), and writes into restore.json
    once it is `ok`. A session no longer listed in `rows` loses its `out`: nobody can type /login in it. The
    question takes seconds, so restore.lock is held for the write alone, and a file that changed meanwhile stays."""
    run = read_restore()
    out = [{**s, "id": s.get("as") or s["id"]} for s in run.get("sessions") or [] if isinstance(s, dict) and s.get("login") == "out"]
    if not out or run.get("state") != "done" or run.get("bootId") != boot_id():
        return
    live = {s["id"]: s["id"] for s in out} if rows is None else {
        k: r["sessionId"] for k, r in returned(out, [r for r in rows if in_terminal(r)]).items()}
    states = login_states(list(live.values()), now())
    told = {s["id"]: states.get(live[s["id"]], "out") if s["id"] in live else None for s in out}
    if set(told.values()) == {"out"}:
        return
    with open(state_dir() / "restore.lock", "w") as held:
        with contextlib.suppress(OSError):
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if read_restore() == run:
                write_json(restore_path(), {**run, "sessions": [
                    {**s, "login": told[s.get("as") or s["id"]]} if s.get("login") == "out" else s for s in run["sessions"]]})


def restore_lines(data):
    """`restore`'s text: a first line that says how it went (after a declined run, the command's last
    line), then who came back, who of them needs a /login, who did not, who ran in no tmux pane, and what
    the command said."""
    result, why, sessions = data["result"], data.get("why"), data["sessions"]
    want = [s for s in sessions if s["restorable"]]
    if result == "refused":
        head = "not run: " + {"no-command": "capacity.conf names no restore_cmd", "unknown": "claude agents did not answer",
                              "running": f"a restore runs already (pid {data['pid']})"}[why]
    elif result == "nothing":
        head = "nothing to bring back"
    elif result == "started":
        head = f"started (pid {data['pid']}); {restore_path()} says how it went once it is over"
    elif result == "unknown" and not data.get("ended"):
        head = "unknown: it ended with no result"
    elif result == "declined":
        head = "declined" + (f": {data['ran']['said']}" if (data.get("ran") or {}).get("said") else "")
    else:
        head = f"{sum(bool(s['status']) for s in want)} of {len(want)} came back" + \
            ("; claude agents did not answer at the end" if result == "unknown" else "")
    lines = [f"Restore: {head}"]
    names = lambda group: ", ".join(s["name"] + (f" (as {s['as'][:8]})" if s["as"] else "") for s in group)
    waits = {"partly": "did not come back", "unknown": "not seen back", "started": "waits for", "declined": "not restored",
             "refused": "waits for" if why == "running" else "not running"}.get(result, "")
    for words, group in (("came back", [s for s in sessions if s["status"]]),
                         ("on a login that is out, type /login there", [s for s in sessions if s.get("login") == "out"]),
                         (waits, [s for s in want if not s["status"]]) if result != "nothing" else
                         ("put aside when tmux started empty, " + ("`restore --beside` brings them back" if restore_way(load_config())
                                                                   else "and capacity.conf names no restore_cmd to bring them back"), want),
                         ("in no tmux pane", [s for s in sessions if not s["restorable"] and not s["status"]])):
        if group:
            lines.append(f"{words}: {names(group)}")
    ran = data.get("ran")
    if ran and data.get("way") == "flowkit":  # its last line says how many came, as the first line here does; `why`: a run that failed
        lines += [f"note · {line}" for line in (*ran["lines"][:-1], *filter(None, [ran.get("why")]))]
    elif ran:
        lines.append("restore_cmd: " + ("exit 0" if ran["code"] == 0 else
                                        f"failed ({ran['why'] or ('exit ' + str(ran['code']))})" if ran["code"] is None
                                        else f"exit {ran['code']}" + (f": {ran['why']}" if ran["why"] and result != "declined" else "")))
        lines += [f"note · {line}" for line in ran["lines"]]
    return lines


def tests_path(story):
    return claude_dir() / "stories" / f"{story}.tests.md"


def read_tests(story):
    """A story's test queue: its leading `#` lines, and one [item, MR, device, state, ETA, notes…]
    per line: a sixth field and on are notes, kept as written. The gate is the first whole field
    after the item that starts `Gate:`; one written in the place of a field up to the ETA becomes
    the first note, and a `Since:` field written there the next. The board's parseTests reads the
    same line the same way."""
    head, lines = [], []
    try:
        text = tests_path(story).read_text(errors="replace")
    except OSError:
        return head, lines
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            if not lines:
                head.append(line)
        elif line:
            fields = re.split(r"\s*·\s*", re.sub(r"^[-*]\s+", "", line))
            at = next((n for n in range(1, min(5, len(fields))) if GATE.match(fields[n])), None)
            gate = [] if at is None else [fields.pop(at)]
            at = next((n for n in range(1, min(5, len(fields))) if SINCE_FIELD.match(fields[n])), None)
            since = [] if at is None else [fields.pop(at)]
            lines.append(fields[:5] + [""] * (5 - len(fields)) + gate + since + fields[5:])
    return head, lines


def gate_at(line):
    """Where the gate of a line read_tests gave sits among its notes, or None."""
    return next((n for n in range(5, len(line)) if GATE.match(line[n])), None)


def gate_of(line):
    at = gate_at(line)
    return "" if at is None else GATE.sub("", line[at])


def stage_of(state):
    """A test-queue state's stage: its first word in lower case where that is one of STAGES, else ""."""
    m = FIRST_WORD.match(state)
    word = m.group(1).lower() if m else ""
    return word if word in STAGES else ""


def since_at(line):
    """Where a line read_tests gave holds its `Since:` field among its notes, or None."""
    return next((n for n in range(5, len(line)) if SINCE_FIELD.match(line[n])), None)


def since_of(line):
    """When a line's stage last changed, epoch seconds (its `Since:` field, local time), or None."""
    at = since_at(line)
    try:
        return None if at is None else time.mktime(time.strptime(SINCE_FIELD.match(line[at]).group(1), "%Y-%m-%d %H:%M"))
    except ValueError:
        return None


def after_merge(line):
    """Whether a line's gate waits for something after the merge (`a look after the release`): a merge
    does not end such a line."""
    return bool(AFTER_MERGE.search(gate_of(line)))


def is_yours(line):
    """Whether a line read_tests gave waits on the user's testing: its stage is ready or testing and its
    gate does not start `merges on green`, whatever its task's state. The reminders and the plan line
    apply it, and the board's export (isYours) is held to the same cases: tests/fixtures/test-lines.json."""
    return stage_of(line[3]) in YOURS and not ON_GREEN.match(gate_of(line))


def line_stage(queue, item):
    """The stage of a queue's line for item (stage_of: "" for one with none), None where the queue has no such line."""
    line = next((x for x in read_tests(queue)[1] if x[0] == item), None)
    return None if line is None else stage_of(line[3])


def unlined(tests):
    """A line for each of tests whose queue has no such item, with up to three it has that read alike."""
    out = []
    for test in tests:
        items = [line[0] for line in read_tests(test["queue"])[1]]
        if test["item"] not in items:
            near = difflib.get_close_matches(test["item"], items, 3)
            out.append(f"{test['queue']}.tests.md has no line `{test['item']}`"
                       + (f"; it has {', '.join(f'`{item}`' for item in near)}" if near else ""))
    return out


class Refused(Exception):
    """A test-queue change refused, the line unchanged: its message says why."""


def testq_set(story, item, t, **fields):
    """Under the lock: the item's line in <story>.tests.md set (added at the end when new) with the
    fields given (mr, device, state, eta as epoch seconds or "" to clear, gate as free text or ""
    to remove), logged as `test` with the state it had, so planned and actual ready times can be
    read back from the log. A state must start with one of STAGES (Refused otherwise); a change of
    stage, but between ready and testing, writes the line's `Since:` field."""
    state = fields.get("state")
    if state is not None and not stage_of(state):
        raise Refused(f"a test line's state starts with one of {', '.join(STAGES)}, then any words: {state!r}")
    head, lines = read_tests(story)
    line = next((x for x in lines if x[0] == item), None)
    before = line[3] if line else None
    if line is None:
        line = [item, "", "", "", ""]
        lines.append(line)
    was = stage_of(line[3])
    for n, key in enumerate(("mr", "device", "state", "eta"), 1):
        value = fields.get(key)
        if value is not None:
            line[n] = clock(value) if isinstance(value, (int, float)) else value
    if fields.get("gate") is not None:
        at = gate_at(line)
        if at is not None:
            del line[at]
        if fields["gate"]:
            line.insert(len(line) if at is None else at, f"Gate: {GATE.sub('', fields['gate'])}")
    stage = stage_of(line[3])
    if stage != was and {was, stage} != set(YOURS):
        since = f"Since: {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))}"
        at = since_at(line)
        if at is None:
            line.append(since)
        else:
            line[at] = since
    write_tests(story, head, lines)
    log("test", t, story=story, item=item, op="set", before=before,
        **{k: v for k, v in fields.items() if v is not None})
    return " · ".join(line)


def testq_drop(story, item, t):
    head, lines = read_tests(story)
    kept = [x for x in lines if x[0] != item]
    if len(kept) == len(lines):
        return False
    write_tests(story, head, kept)
    log("test", t, story=story, item=item, op="drop", before=next(x[3] for x in lines if x[0] == item))
    return True


def write_tests(story, head, lines):
    """The whole file rewritten, or deleted once no line is left."""
    if not lines:
        tests_path(story).unlink(missing_ok=True)
        return
    rows = []
    for line in lines:
        fields = list(line)
        while fields and not fields[-1]:
            fields.pop()
        rows.append(" · ".join(fields))
    path = tests_path(story)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text("\n".join(head + rows) + "\n")
    os.replace(tmp, path)


def ties():
    """Launch name -> {story, item}: the test-queue line a queued launch moves on drain."""
    try:
        data = json.loads((state_dir() / "testq.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def tie_launch(name, tie):
    data = ties()
    if tie:
        data[name] = tie
    else:
        data.pop(name, None)
    write_json(state_dir() / "testq.json", data)


def clock_arg(text, t):
    """`HH:MM` as the epoch of its next showing (one up to 6 h ago is today's); "" stays ""."""
    if not text:
        return ""
    hour, minute = (int(x) for x in text.split(":"))
    at = datetime.fromtimestamp(t).replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
    return at + 86400 if at < t - 6 * 3600 else at


def until_arg(text, t):
    """A time to come as epoch seconds, in local time: `HH:MM` its next showing, `YYYY-MM-DD HH:MM` that one; None for another word
    and for a time that is past."""
    with contextlib.suppress(ValueError):
        at = datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()
        return at if at > t else None
    with contextlib.suppress(ValueError):
        said, today = datetime.strptime(text, "%H:%M"), datetime.fromtimestamp(t)
        at = today.replace(hour=said.hour, minute=said.minute, second=0, microsecond=0)
        return (at if at > today else at + timedelta(days=1)).timestamp()
    return None


def about_arg(text, t):
    """until_arg for an hour a session expects: an HH:MM that shows next more than half a day on has just passed, and is none."""
    at = until_arg(text, t)
    return None if at and len(text) <= 5 and at - t > DAY / 2 else at


def limits(t):
    """Repo -> {delta, until, set}: the slot limits `limit` set that have not run out."""
    try:
        data = json.loads((state_dir() / "limits.json").read_text())
    except (OSError, ValueError):
        return {}
    return {repo: lim for repo, lim in data.items() if isinstance(lim, dict) and (lim.get("until") or 0) > t}


def limit(repo, delta, hours, t):
    """Under the lock: repo runs delta slots more (or fewer) than configured, never under one, for
    hours; a delta of 0 ends it. Logged as `limit`."""
    repo = main_checkout(os.path.expanduser(repo))
    with lock():
        data = limits(t)
        if delta:
            data[repo] = {"delta": delta, "until": t + hours * 3600, "set": t}
        else:
            data.pop(repo, None)
        write_json(state_dir() / "limits.json", data)
        log("limit", t, repo=repo, delta=delta, until=data.get(repo, {}).get("until"))
    if not delta:
        return f"repo {repo}: limit ended"
    return f"repo {repo}: {load_config()['repos'][repo]['slots']} slots until {clock(t + hours * 3600)}"


def waves(rows, specs, story="", write=False, t=None):
    """A batch's plan: one line per item (wave, start, ready, slices, needs; an item that needs no
    resource is shed to a chain of its own; every item counts as a chain of its own, also beside
    another in its tree) and the coordinator's plan line, which counts the slots and each kind's
    `cap` once what starts now has started. specs are
    `NAME=TREE[:SLICES[:NEEDS[:KIND]]]`, NEEDS joined by `+` or `,`, in launch order; KIND is the
    kind of work the item counts as (unmarked without one). With story, the
    plan line counts that story's test-queue lines waiting on the user's testing; with write,
    every item that does not start now gets its line there (`queued, wave N`), moved on drain."""
    t = now() if t is None else t
    cfg = load_config()
    items = []
    for spec in specs:
        m = ITEM.match(spec)
        if not m:
            raise ValueError(f"not NAME=TREE[:SLICES[:NEEDS[:KIND]]]: {spec}")
        needs = names_arg([m["needs"].replace("+", ",")]) if m["needs"] else set()
        stray = needs - declared(cfg)
        if stray:
            print(f"capacity: {m['name']} needs {', '.join(sorted(stray))}, not declared in {config_path()}: ignored",
                  file=sys.stderr)
        kind = (m["kind"] or "").lower()
        if kind and cfg["weights"] and kind not in cfg["weights"]:
            print(f"capacity: {m['name']} is of kind {kind}, with no weight line in {config_path()}: counted as unmarked",
                  file=sys.stderr)
        items.append({"name": m["name"], "tree": toplevel(os.path.expanduser(m["tree"])),
                      "slices": int(m["slices"] or 1), "needs": needs - stray, "kind": kind, "story": m["name"]})
    found = chains(rows, t, cfg=cfg)
    waiting = entries()
    plan = forecast(cfg, found, waiting, items, t)
    if write and story:
        log("waves", t, story=story, items=len(items))  # a batch, for the report
    lines, now_, later, shed, lost = [], [], [], [], []
    for n, item in enumerate(items):
        p = plan[("item", n)]
        size = f"{item['slices']} slice{'s' if item['slices'] != 1 else ''}"
        needs = f" · needs {', '.join(sorted(item['needs']))}" if item["needs"] else " · shed"
        if p["start"] is None:
            lines.append(f"{item['name']} · not placed: this machine cannot run it · {size}{needs}")
            lost.append(item["name"])
            continue
        when = "now" if p["start"] == t else f"start ~{clock(p['start'])}"
        lines.append(f"{item['name']} · wave {p['wave']} · {when} · ready ~{clock(p['ready'])} · {size}{needs}")
        tag = item["name"] if p["start"] == t else f"{item['name']} ~{clock(p['start'])}"
        (shed if not item["needs"] else now_ if p["start"] == t else later).append(tag)
        if write and story and p["start"] != t:
            with lock():
                testq_set(story, item["name"], t, eta=p["ready"], state=f"queued, wave {p['wave']}" + (
                    f", needs {', '.join(sorted(item['needs']))}" if item["needs"] else ""))
                tie_launch(item["name"], {"story": story, "item": item["name"]})
    used = {(c["tree"], c["story"]): c["weight"] for c in found or [] if c["state"] != "stalled"}
    of = {(c["tree"], c["story"]): set(c["kinds"]) for c in found or [] if c["state"] != "stalled"}
    for key, work, names in [((e["tree"], e.get("story") or ""), e.get("work") or "", e.get("needs", [])) for e in waiting
                             if plan[("queue", e["id"])]["start"] == t] + [
            ((i["tree"], i["story"]), i["kind"], i["needs"]) for n, i in enumerate(items) if plan[("item", n)]["start"] == t]:
        used[key] = max(used.get(key, 0), weigh(cfg, work, names)[1])
        of.setdefault(key, set()).update(kinds_of(cfg, work, names))
    parts = [f"Plan: {len(now_)} of {len(items)} now ({', '.join(now_) or '-'})"]
    if later:
        parts.append(f"{len(later)} queued ({', '.join(later)})")
    if shed:
        parts.append(f"{len(shed)} shed ({', '.join(shed)})")
    if lost:
        parts.append(f"{len(lost)} not placed ({', '.join(lost)})")
    parts.append(f"slots {'?' if found is None else sum(used.values())}/{cfg['slots']}")
    parts += [f"cap {kind} {'?' if found is None else sum(kind in kinds for kinds in of.values())}/{cap}"
              for kind, cap in sorted(cfg["caps"].items())]
    if story:
        parts.append(f"{sum(is_yours(x) for x in read_tests(story)[1])} wait on your testing")
    if found is None:
        parts.append("claude agents did not answer: no new chain starts until it does")
    return lines + [" · ".join(parts)]


def note(kind, text, t=None):
    """`note collision "…"`: a line any session (or the user) adds to the log for the report."""
    log("note", t, kind=kind, text=text)
    return f"noted {kind}: {text}"


def audit(payload, t=None):
    """The PreToolUse audit (decision 7): a Bash command matching a resource's `audit` pattern, from
    a session that does not hold that resource, is logged as `audit`, and ends the build note a
    session left there. Patterns are machine-wide, as resource names are. Never denies and prints
    nothing; returns the resources logged."""
    patterns, cfg = {}, load_config()
    for section in cfg["repos"].values():
        patterns.update(section.get("audit", {}))
    command = (payload.get("tool_input") or {}).get("command") or ""
    hits = [n for n, p in sorted(patterns.items()) if p.search(command)]
    if not hits:
        return []
    sid = payload.get("session_id") or ""
    held = leases()
    out = []
    for name in hits:
        lease = held.get(name)
        if lease and lease["session"] == sid:
            continue
        log("audit", t, resource=name, session=sid, holder=lease and (lease.get("name") or lease["session"]),
            command=command[:200], cwd=payload.get("cwd") or "")
        if (not lease or lease["session"] == ME) and name in cfg["stops"]:
            write_json(state_dir() / "idle" / f"{name}.used", now() if t is None else t)
        out.append(name)
    unsaid(unleave(out))
    return out


def unsaid(names):
    """status.json, which the board reads, without the build notes of names, at once: the audit
    that removed them writes no status. A lock not got within a second leaves it to the next write."""
    if not names:
        return
    path = state_dir() / "status.json"
    with lock(1) as got:
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            data = json.loads(path.read_text()) if got else {}
            if any(r.get("left") and r.get("name") in names for r in data.get("resources") or []):
                write_json(path, {**data, "resources": [{**r, "left": None} if r.get("name") in names else r
                                                        for r in data["resources"]]})


def stamps():
    """capacity/idle/<name>.json, by name: what the minute pass knows of a resource with a `stop`
    line. `held` while it is leased; `free` with `since` and the `tries` made once its lease ended;
    `stopped` or `failed` with `at` (and `code`) once the spell is over, until its next lease."""
    out = {}
    for path in sorted((state_dir() / "idle").glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out[path.stem] = data
    return out


def code_text(code):
    return code if isinstance(code, str) else f"exit {code}"


def used_since(name, mark):
    """Whether a session ran a command on name without its lease (the audit's stamp) after mark's time."""
    try:
        return float((state_dir() / "idle" / f"{name}.used").read_text()) > mark.get("at", 0)
    except (OSError, ValueError, TypeError):
        return False


def run_stop(command):
    """A stop command through `sh -c`, from the home directory, in a process group of its own and
    with nothing in its environment that would pass for a Claude session; the whole group is
    killed past FLOWKIT_CAPACITY_STOP_TIMEOUT (60 s). Returns its exit code (`timeout` then), its
    seconds and its last line of output."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_PID", "TMUX_PANE") and not k.startswith("CLAUDE_CODE_")}
    start = time.monotonic()
    try:
        proc = subprocess.Popen(["sh", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, cwd=Path.home(), env=env, start_new_session=True)
    except OSError as e:
        return 127, 0.0, str(e)
    try:
        out, _ = proc.communicate(timeout=float(os.environ.get("FLOWKIT_CAPACITY_STOP_TIMEOUT") or STOP_TIMEOUT))
        code = proc.returncode
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        code = "timeout"
    return code, time.monotonic() - start, (out.strip().splitlines() or [""])[-1][:200]


def tell(text):
    """One macOS notification; where there is no `osascript`, nothing."""
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(["osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "flowkit"',
                        "-e", "end run", text], capture_output=True, timeout=30)


def notice(text):
    """What the user has to hear wherever they are, by `handoff.py notice`: on its own, since a push can take minutes."""
    with contextlib.suppress(OSError):
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "handoff.py"), "notice", text], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def stop_said(marks):
    """Whether status.json still gives the `stop` of a resource a session has run a command on since:
    the audit stamps that command and writes no status, so the minute pass writes it again."""
    used = set()
    for name, mark in marks.items():
        with contextlib.suppress(OSError, ValueError, TypeError):
            if mark.get("state") in ("stopped", "failed") and float((state_dir() / "idle" / f"{name}.used").read_text()) > mark.get("at", 0):
                used.add(name)
    try:
        return bool(used) and any(r.get("stop") and r.get("name") in used
                                  for r in json.loads((state_dir() / "status.json").read_text())["resources"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def idle_pending(cfg):
    """Whether the minute pass has anything to look at: a resource with a `stop` line that is
    leased, was when the pass last looked, or has its clock running; a stamp for a name that has
    no such line any more; a `stop` in status.json that stands no more (stop_said); or a hold for
    a test of the user's that is not over (phase_of), whose clock and whose holder nothing else looks at."""
    marks = stamps()
    return bool(set(marks) - set(cfg["stops"])) or any(
        (state_dir() / "resources" / f"{n}.json").exists() or marks.get(n, {}).get("state") in ("held", "free")
        for n in cfg["stops"]) or stop_said(marks) or any(phase_of(lease) for lease in leases().values())


def waiting_tests(t):
    """Under the lock, for the minute pass: each wait for the user's Start. Near its end they are asked, once a staging
    (`askedAt`): ASK_BEFORE it, or in the last quarter of a shorter one. At its end the sitting is over (sat), and its session
    is owed a line that says since when they were not heard (`unheard`: since, at, and `told` once typed). Returns a lease of
    each session that is owed one still."""
    held = leases()
    for sid in sorted({lease["session"] for lease in held.values() if lease.get("phase") == "ready"}):
        own, mine = staged(held, sid), sorted(n for n, lease in held.items() if lease["session"] == sid)
        since, until = own.get("keptAt") or own["readyAt"], own["readyUntil"]
        says = {"session": sid, "holder": held[mine[0]].get("name", ""), "resources": mine, "serves": own["serves"],
                "readyAt": own["readyAt"], "readyUntil": until}
        if t >= until:
            log("no-start", t, **says, since=since)
            restage(held, sid, {**sat(own), "unheard": {"since": since, "at": t}})
        elif not own.get("askedAt") and t >= until - min(ASK_BEFORE, (until - since) / 4):
            log("ask", t, **says)
            restage(held, sid, {**own, "askedAt": t})
    return list({lease["session"]: lease for lease in leases().values() if lease.get("unheard") and not lease["unheard"].get("told")}.values())


def say_unheard(rows, owed, t):
    """UNHEARD typed into the prompt box of each session waiting_tests returned, as flowkit types any line (handoff.py's
    send: a session at work reads it once it can), outside the lock. One refused (no pane, a dialog, a draft in its box)
    is owed still, and the next pass tries again while it holds the devices; each reason is logged once. A line per try."""
    said = []
    for lease in owed:
        sid, unheard = lease["session"], lease["unheard"]
        row = next((r for r in rows or [] if r.get("sessionId") == sid and r.get("pid")), None)
        if row is None:
            continue
        why = handoff().send(row, UNHEARD.format(since=clock(unheard["since"])))[1]
        said.append(f"{lease.get('name') or sid}: " + (f"not told that nobody started ({why})" if why else "told that nobody started"))
        if not why or why != unheard.get("why"):
            log("told", t, session=sid, holder=lease.get("name", ""), since=unheard["since"], **({"why": why} if why else {}))
        with lock():
            held = leases()
            own = staged(held, sid)
            if (own.get("unheard") or {}).get("at") == unheard["at"]:  # not given back, nor staged again, meanwhile
                restage(held, sid, {**own, "unheard": {**unheard, **({"why": why} if why else {"told": t})}})
    return said


def idle(rows, t=None):
    """The minute pass (`flowkit-capacity idle`, the tmux tick's): the clocks of what is staged for the user's tests
    (waiting_tests, say_unheard), then a resource with a `stop` line
    whose lease ended and that sat free for `stop_minutes` is stopped, once per free spell. The
    pass alone keeps the clock: under a lock it really got (else it leaves this minute out) it
    drops the leases that are over, marks a leased resource `held` (one it stopped stays `stopped`
    under the user's test hold until a session runs a command on it, the mark noting the hold), starts
    the clock of a held one that is free now, and counts it from the last command a session ran on it without a lease
    since (the audit hook's stamp). A resource nobody ever leased has no clock; one a queued
    launch waits for is left up, unless that launch is held back (held_back). For a clock that ran out it takes the resource as
    launch:<its own pid>, which every reader keeps while that pid lives, so nothing takes it
    mid-stop; the command then runs outside the lock. Exit 0 ends the spell as `stopped`; anything
    else is tried again by the next pass, STOP_TRIES times, then ends it as `failed` with one
    notification. Every try is logged as `stop`. Returns a line per try."""
    t = now() if t is None else t
    cfg = load_config()
    folder, me, due, said = state_dir() / "idle", f"{LAUNCH}{os.getpid()}", [], []
    with lock(1) as got:
        if not got:
            return []
        refresh(rows, t)
        owed = waiting_tests(t)
        held, marks = leases(), stamps()
        waiting = entries()
        back = held_back(waiting, t)
        wanted = {n for e in waiting if e["id"] not in back for n in e.get("needs", [])}
        for name in set(marks) - set(cfg["stops"]):
            (folder / f"{name}.json").unlink(missing_ok=True)
            (folder / f"{name}.used").unlink(missing_ok=True)
        for name, command in sorted(cfg["stops"].items()):
            mark, lease = marks.get(name) or {}, held.get(name)
            if lease:
                kept = lease["session"] == ME and mark.get("state") == "stopped" and not used_since(name, mark)
                if kept and not mark.get("hold"):
                    write_json(folder / f"{name}.json", {**mark, "hold": True})
                elif lease.get("why") != STOPPING and mark.get("state") != "held" and not kept:
                    write_json(folder / f"{name}.json", {"state": "held"})
                continue
            if mark.get("state") == "held" or mark.get("hold"):  # a hold of the user's that kept the mark is a lease too
                mark = {"state": "free", "since": t, "tries": 0}
                write_json(folder / f"{name}.json", mark)
            if mark.get("state") != "free":
                continue
            try:
                since = max(mark["since"], float((folder / f"{name}.used").read_text()))
            except (OSError, ValueError):
                since = mark["since"]
            if name not in wanted and t - since >= cfg["stop_minutes"] * 60:
                write_json(state_dir() / "resources" / f"{name}.json",
                           {"session": me, "name": "idle stop", "story": "", "tree": "", "taken": t,
                            "why": STOPPING, "until": t + STOP_TIMEOUT, "free": since})
                due.append((name, command, mark, since))
        if rows is not None:
            write_status(rows, t)
    said += say_unheard(rows, owed, t)
    for name, command, mark, since in due:
        code, seconds, last = run_stop(command)
        tries = mark.get("tries", 0) + 1
        with lock():
            if leases().get(name, {}).get("session") == me:
                (state_dir() / "resources" / f"{name}.json").unlink(missing_ok=True)
            if code == 0:
                mark = {"state": "stopped", "at": t, "since": since}
            elif tries >= STOP_TRIES:
                mark = {"state": "failed", "at": t, "since": since, "code": code}
            else:
                mark = {**mark, "tries": tries}
            write_json(folder / f"{name}.json", mark)
            log("stop", t, resource=name, since=since, minutes=round((t - since) / 60), code=code,
                seconds=round(seconds, 1), tries=tries, **({"output": last} if code != 0 and last else {}))
            if rows is not None:
                write_status(rows, t)
        if mark["state"] == "failed":
            tell(f"{name}: stop failed ({code_text(code)}) after {tries} tries; it is still up")
        said.append(f"{name}: " + ("stopped" if code == 0 else
                                   f"stop failed ({code_text(code)}), try {tries} of {STOP_TRIES}")
                    + f", free since {clock(since)}")
    return said


def drain_gap(t):
    """Seconds since the previous drain of a non-empty queue (capacity/drained), and this one
    stamped: an entry startable now was not at the previous drain, so the gap bounds how long it
    sat startable. None the first time."""
    path = state_dir() / "drained"
    try:
        prev = float(path.read_text())
    except (OSError, ValueError):
        prev = None
    write_json(path, t)
    return None if prev is None else max(t - prev, 0)


def since_arg(text, t):
    """`7d`, `36h`, `90m` before t, or a local date `2026-11-06`."""
    m = SINCE.match(text)
    if m:
        return t - float(m.group(1)) * {"d": DAY, "h": 3600, "m": 60}[m.group(2)]
    return datetime.strptime(text, "%Y-%m-%d").timestamp()


def midnight(ts):
    return datetime.fromtimestamp(ts).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def day_of(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def night_minutes(a, b):
    """Minutes of [a, b] in each night (NIGHT_FROM to NIGHT_TO local), keyed by the evening's date."""
    out = {}
    d = midnight(a) - DAY
    while d < b:
        lo = datetime.fromtimestamp(d).replace(hour=NIGHT_FROM).timestamp()
        hi = (datetime.fromtimestamp(d + DAY + 3600).replace(hour=NIGHT_TO, minute=0, second=0)).timestamp()
        overlap = min(b, hi) - max(a, lo)
        if overlap > 0:
            out[day_of(d + 3600)] = out.get(day_of(d + 3600), 0) + overlap / 60
        d = midnight(d + DAY + 3600)
    return out


def coordinate_growth():
    """coordinate.py's growth(), when the coordinate plugin sits beside this one (the repository's
    plugins/, or the plugin cache's <marketplace>/coordinate/<version>/); None without it."""
    here = Path(__file__).resolve()
    found = list(here.parents[2].glob("coordinate/scripts/coordinate.py")) or sorted(
        here.parents[3].glob("coordinate/*/scripts/coordinate.py"),
        key=lambda p: [int(x) if x.isdigit() else 0 for x in p.parts[-3].split(".")])[-1:]
    if not found:
        return None
    spec = importlib.util.spec_from_file_location("flowkit_coordinate", found[0])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.growth


TIMESTAMP = re.compile(r'"timestamp":\s*"([^"]+)"')


def typed_text(e):
    """A prompt the user typed (Remote Control included), or None: not a tool result, a hook's or
    the harness's meta text, a peer session's message or a task notification."""
    if e.get("type") != "user" or e.get("isSidechain") or e.get("isMeta"):
        return None
    origin = e.get("origin")
    if origin is not None and (not isinstance(origin, dict) or origin.get("kind") != "human"):
        return None
    content = (e.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        content = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    text = (content or "").strip() if isinstance(content, str) else ""
    return text if text and not text.startswith("<") else None


def transcript(path, start, end):
    """One pass over a session transcript: its name, its active spans in [start, end) (split where
    it sat still over IDLE), the prompts typed to it and its compactions, each with its time."""
    name, times, typed, compactions = "", [], [], []
    with open(path, errors="replace") as f:
        for line in f:
            m = TIMESTAMP.search(line)
            at = None
            if m:
                try:
                    at = datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
                except ValueError:
                    pass
            wanted = '"agent-name"' in line or '"custom-title"' in line or (
                at is not None and start <= at < end and ('"compact_boundary"' in line or '"type":"user"' in line
                                                          or '"type": "user"' in line))
            if at is not None and start <= at < end and '"isSidechain":true' not in line:
                times.append(at)
            if not wanted:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") == "agent-name" and e.get("agentName"):
                name = e["agentName"]
            elif e.get("type") == "custom-title" and e.get("customTitle") and not name:
                name = e["customTitle"]
            elif e.get("subtype") == "compact_boundary":
                compactions.append(at)
            elif (text := typed_text(e)) is not None:
                typed.append((at, text))
    spans = []
    for at in sorted(times):
        if spans and at - spans[-1][1] <= IDLE:
            spans[-1][1] = at
        else:
            spans.append([at, at])
    return {"name": name, "spans": spans, "typed": typed, "compactions": compactions}


def sessions_report(start, end, cfg):
    """From the transcripts and story files: sessions at once, and per coordinator per day its
    growth, compactions, typed prompts and those asking for status."""
    names = coordinators()
    growth = coordinate_growth()
    spans, coords = [], {}
    for path in sorted((claude_dir() / "projects").glob("*/*.jsonl")):
        try:
            if path.stat().st_mtime < start:
                continue
            facts = transcript(path, start, end)
        except OSError:
            continue
        spans += facts["spans"]
        if not facts["name"] or not (COORD_NAME.search(facts["name"]) or facts["name"] in names):
            continue
        days = coords.setdefault(facts["name"], {})
        for at, text in facts["typed"]:
            d = days.setdefault(day_of(at), {"typed": 0, "status": 0, "compactions": 0})
            d["typed"] += 1
            d["status"] += bool(STATUS_ASK.search(text))
        for at in facts["compactions"]:
            days.setdefault(day_of(at), {"typed": 0, "status": 0, "compactions": 0})["compactions"] += 1
        for a, b in facts["spans"]:
            day = midnight(a)
            while day <= b:
                d = days.setdefault(day_of(day + 3600), {"typed": 0, "status": 0, "compactions": 0})
                if growth is not None and "growth" not in d:
                    d["growth"] = growth(path, min(midnight(day + DAY + 3600), end))[0]
                day = midnight(day + DAY + 3600)
    edges = sorted([(a, 1) for a, _ in spans] + [(b, -1) for _, b in spans], key=lambda x: (x[0], -x[1]))
    peak = live = 0
    over, since = 0.0, None
    for at, step in edges:
        live += step
        peak = max(peak, live)
        if live > cfg["slots"] and since is None:
            since = at
        elif live <= cfg["slots"] and since is not None:
            over, since = over + at - since, None
    return {"sessions": len(spans) and peak, "over_slots_minutes": round(over / 60),
            "growth_known": growth is not None, "coordinators": coords}


def report(start, end, baseline=False):
    """`capacity report` (§6 of the plan): what the log says about the window, and what the
    transcripts say. baseline: the transcripts only, for the week before the log existed. A watch's
    own lines (`watch`, and the gate's for a launch a watch made) stay out of every count but
    `watched`: the minutes its ended watches were open. A queued launch's wait counts when it ended
    (its `dequeue`) or while its entry is still in the queue (to the window's end); one that left
    the queue by hand counts nothing and is told apart as `gone`."""
    cfg = load_config()
    out = {"start": start, "end": end, "slots": cfg["slots"], "coordinator_growth": cfg["coordinator_growth"],
           **sessions_report(start, end, cfg)}
    if baseline:
        return out
    every = events()
    window = [e for e in every if start <= e["t"] < end]
    evs = [e for e in window if e["event"] != "watch" and not e.get("watch")]
    ended = [e for e in window if e["event"] == "watch" and e.get("op") == "done"]
    queued_at = {e.get("id"): e for e in every if e["event"] == "queue"}
    dequeued = {e.get("id"): e for e in every if e["event"] == "dequeue"}
    held = [e["held"] for e in evs if e["event"] in ("launch", "queue") and isinstance(e.get("held"), (int, float))
            and e["held"] > 0]
    queues = [e for e in evs if e["event"] == "queue"]
    still = {e["id"] for e in entries()}
    waited = {q.get("id"): (dequeued[q["id"]]["t"] if q.get("id") in dequeued else end) - q["t"] for q in queues
              if q.get("id") in dequeued or q.get("id") in still}
    launch_err = [(d["t"] - queued_at[d["id"]]["eta"]) / 60 for d in evs if d["event"] == "dequeue"
                  and isinstance(queued_at.get(d.get("id"), {}).get("eta"), (int, float))]
    planned, ready = {}, {}
    for e in evs:
        if e["event"] != "test" or e.get("op") != "set":
            continue
        key = (e.get("story"), e.get("item"))
        if isinstance(e.get("eta"), (int, float)) and key not in planned:
            planned[key] = e["eta"]
        turned = [stage_of(e.get(k) or "") in YOURS or bool(TO_TEST.search(e.get(k) or "")) for k in ("state", "before")]
        if turned == [True, False] and key not in ready:
            ready[key] = e["t"]
    ready_err = [(ready[k] - planned[k]) / 60 for k in ready if k in planned]
    waits = {}
    for q in queues:
        for name in q.get("needs") or []:
            if name in (q.get("why") or "") and q.get("id") in waited:
                w = waits.setdefault(name, {"count": 0, "minutes": 0})
                w["count"] += 1
                w["minutes"] += round(waited[q.get("id")] / 60)
    idle_day, nights = 0.0, {}
    for d in evs:
        gap = d.get("gap") if d["event"] == "dequeue" else None
        if isinstance(gap, (int, float)) and gap > IDLE_WITH_QUEUE:
            night = night_minutes(d["t"] - gap, d["t"])
            for k, v in night.items():
                nights[k] = nights.get(k, 0) + v
            idle_day += gap / 60 - sum(night.values())
    collisions = [{"t": e["t"], "what": e.get("text") if e["event"] == "note" else
                   f"{e.get('resource')} by {e.get('session') or '?'} while {e.get('holder') or 'free'}: {e.get('command')}"}
                  for e in evs if e["event"] == "audit" or (e["event"] == "note" and e.get("kind") == "collision")]
    out.update({
        "launch_holds": {"count": len(held), "minutes": round(sum(held) / 60)},
        "queued": {"count": sum(q.get("id") in waited for q in queues), "minutes": round(sum(waited.values()) / 60),
                   "gone": sum(q.get("id") not in waited for q in queues),
                   "launch_eta_error": launch_err and round(statistics.median(abs(x) for x in launch_err)),
                   "ready_eta_error": ready_err and round(statistics.median(abs(x) for x in ready_err)),
                   "ready_items": len(ready_err)},
        "resource_waits": waits,
        "reclaims": sum(e["event"] == "reclaim" for e in evs),
        "over_cap": sum(e["event"] == "over-cap" for e in evs),
        "idle_with_queue": {"day": round(idle_day), "nights": {k: round(v) for k, v in sorted(nights.items())}},
        "collisions": collisions,
        "batches": sum(e["event"] == "waves" and (e.get("items") or 0) >= 4 for e in evs),
        "watched": {"count": len(ended), "minutes": round(sum(e.get("minutes") or 0 for e in ended)),
                    "fixes": sum(e["event"] == "watch" and e.get("op") == "fix" for e in window)},
    })
    return out


def per_day(coords, key):
    """The coordinators' sum of key per day, over the days any of them ran."""
    days = {}
    for d in coords.values():
        for day, v in d.items():
            days[day] = days.get(day, 0) + v.get(key, 0)
    return days


def report_lines(data, against=None):
    """The report as text, with the battle test's pass lines when it is not a baseline."""
    span = f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(data['start']))} → " \
           f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(data['end']))}"
    coords = data["coordinators"]
    typed, asks = per_day(coords, "typed"), per_day(coords, "status")
    days = max(1.0, (data["end"] - data["start"]) / DAY)
    tokens = lambda n: f"{n / 1_000_000:.1f}m" if n >= 1_000_000 else f"{round(n / 1000)}k"  # noqa: E731
    growth = {(name, day): v["growth"] for name, d in coords.items() for day, v in d.items() if "growth" in v}
    worst = max(growth.items(), key=lambda kv: kv[1], default=None)
    lines = [f"capacity report · {span}{' · baseline (transcripts only)' if 'queued' not in data else ''}",
             f"sessions        peak {data['sessions']} at once · {data['over_slots_minutes']} min over {data['slots']} slots"]
    for name, d in sorted(coords.items()):
        lines.append(f"coordinator     {name}: " + " · ".join(
            f"{day[5:]} {tokens(v['growth']) if 'growth' in v else '?'}, {v['compactions']} compacted, "
            f"{v['typed']} typed ({v['status']} status)" for day, v in sorted(d.items())))
    if not coords:
        lines.append("coordinator     none ran")
    elif not data["growth_known"]:
        lines.append("coordinator     growth needs the coordinate plugin beside this one")
    lines.append(f"typed prompts   {sum(typed.values()) / days:.1f}/day to coordinators, {sum(asks.values()) / days:.1f}/day "
                 f"asking for status")
    if "queued" not in data:
        return lines
    q, idle, w = data["queued"], data["idle_with_queue"], data["watched"]
    worst_night = max(idle["nights"].items(), key=lambda kv: kv[1], default=None)
    lines += [
        f"launch holds    {data['launch_holds']['count']}, {data['launch_holds']['minutes']} min",
        f"queued          {q['count']} launches, {q['minutes']} min queued"
        f"{', ' + str(q['gone']) + ' more left the queue by hand' if q['gone'] else ''} · launch ETA error median "
        f"{'-' if q['launch_eta_error'] == [] else str(q['launch_eta_error']) + ' min'} · ready ETA error median "
        f"{'-' if q['ready_eta_error'] == [] else str(q['ready_eta_error']) + ' min'} over {q['ready_items']} items",
        "resource waits  " + (" · ".join(f"{n} {w['count']} ({w['minutes']} min)" for n, w in sorted(data["resource_waits"].items()))
                              or "none"),
        f"reclaims        {data['reclaims']} · over-cap launches {data['over_cap']}",
        f"idle w/ queue   {idle['day']} min by day · " + (" · ".join(f"night {k[5:]} {v} min" for k, v in idle["nights"].items())
                                                         or "no night"),
        f"collisions      {len(data['collisions'])}" + "".join(
            f"\n                {time.strftime('%m-%d %H:%M', time.localtime(c['t']))} {c['what']}" for c in data["collisions"][-5:]),
        f"batches         {data['batches']} of 4+ items",
        f"watched         {w['minutes']} min over {w['count']} watch{'' if w['count'] == 1 else 'es'} · "
        f"{w['fixes']} fix slice{'' if w['fixes'] == 1 else 's'}",
    ]
    base = against and sum(per_day(against["coordinators"], "status").values()) / max(
        1.0, (against["end"] - against["start"]) / DAY)
    mark = lambda ok: "pass" if ok else "FAIL"  # noqa: E731
    lines += [
        "pass            " + " · ".join([
            f"batches {'enough' if data['batches'] >= 3 else 'extend the test'}",
            f"idle nights {mark(not worst_night or worst_night[1] <= 60)}",
            f"ETA error {'-' if q['ready_eta_error'] == [] else mark(q['ready_eta_error'] <= 30)}",
            f"growth {mark(not worst or worst[1] < data['coordinator_growth'])}"
            + (f" ({tokens(worst[1])} {worst[0][0]} {worst[0][1][5:]})" if worst else ""),
            "status asks " + ("no baseline given" if against is None else
                              f"{mark(sum(asks.values()) / days <= base / 2)} ({sum(asks.values()) / days:.1f} vs {base:.1f}/day)"),
            f"collisions {mark(not data['collisions'])}",
        ])]
    return lines


def resolve_session(rows):
    """This session's id: ~/.claude/sessions/$CLAUDE_PID.json, else the `claude agents` row of the
    nearest parent pid (the Bash tool's shell is a child of the claude process, maybe nested)."""
    return self_session(rows)["sessionId"]


def self_session(rows):
    """This session's id, name and cwd, as resolve_session finds it; the sessions file needs no
    snapshot, so a launch tells a continuation even while `claude agents` is unknown."""
    try:
        data = json.loads((claude_dir() / "sessions" / f"{os.environ.get('CLAUDE_PID', '')}.json").read_text())
        if isinstance(data, dict) and data.get("sessionId"):
            return {"sessionId": data["sessionId"], "name": data.get("name") or "", "cwd": data.get("cwd") or ""}
    except (OSError, ValueError):
        pass
    by_pid = {r["pid"]: r for r in rows or [] if r.get("pid")}
    ps = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
    parents = {int(a): int(b) for a, b in (line.split() for line in ps.splitlines() if len(line.split()) == 2)}
    pid = os.getppid()
    for _ in range(8):
        if pid in by_pid:
            row = by_pid[pid]
            return {"sessionId": row["sessionId"], "name": row.get("name") or "", "cwd": row.get("cwd") or ""}
        pid = parents.get(pid, 0)
        if pid <= 1:
            break
    return {"sessionId": None, "name": "", "cwd": ""}


def chain_story(rows, sid):
    """The story of the chain session sid counts in: "" for none (a shell, a reporter, a coordinator)."""
    return next((c["story"] for c in chains(rows) or [] if any(s["session"] == sid for s in c["sessions"])), "")


def names_arg(values):
    return {n for v in values for n in re.split(r"[,\s]+", v) if n}


def test_verb(rows, args):
    """`ready`, `ready-about`, `testing`, `keep`, `result`, `prepare` and `defer` as they were called: (exit code, message); 2 for a wrong
    call, 4 for a holder that `claude agents` does not list."""
    if args.cmd == "ready-about":
        at, sid = about_arg(args.time, now()), args.session or resolve_session(rows)
        if at is None:
            return 2, f"ready-about takes a time to come, HH:MM (within half a day) or YYYY-MM-DD HH:MM: {args.time!r}"
        return ready_about(rows, sid, at) if sid else (4, UNLISTED)
    tests = args.tests if args.cmd == "ready" else [args.test] if args.test else []
    stray = [word for word in tests if not test_arg(word)]
    if stray:
        return 2, f"{args.cmd} takes <queue>#<item>: {', '.join(stray)}"
    tests = [test_arg(word) for word in tests]
    if args.cmd == "result":
        return result(rows, tests[0], args.result == "passed", args.words, self_session(rows))
    if args.cmd == "prepare":
        return unprepare(rows, tests[0], self_session(rows)) if args.undo else prepare(rows, tests[0], self_session(rows), args.confirm)
    if args.cmd == "defer":
        until = None if args.undo else until_arg(args.until, now())
        if until is None and not args.undo:
            return 2, f"defer --until takes a time to come, HH:MM or YYYY-MM-DD HH:MM: {args.until!r}"
        return defer(rows, tests[0], until, self_session(rows))
    if args.cmd in ("ready", "keep") and args.minutes is not None and args.minutes < 1:
        return 2, f"{args.cmd} --minutes takes a whole number, 1 or more"
    if args.cmd == "keep":
        return keep(rows, self_session(rows), tests[0], args.minutes)
    if args.cmd == "testing" and tests:
        return testing(rows, self_session(rows), tests[0])
    steps = args.cmd == "ready" and args.steps and os.path.abspath(os.path.expanduser(args.steps))
    if steps and not os.path.isfile(steps):
        return 2, f"ready --steps: no file {steps}"
    sid = args.session or resolve_session(rows)
    if not sid:
        return 4, UNLISTED
    return ready(rows, sid, tests, args.minutes, steps, args.part) if args.cmd == "ready" else testing(rows, {"sessionId": sid})


def main(argv=None):
    parser = argparse.ArgumentParser(prog="flowkit-capacity", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status", help="slots, chains and resources, one line each")
    p.add_argument("--json", action="store_true", help="print status.json instead")
    p = sub.add_parser("take", help="lease resources to this session, all or none")
    p.add_argument("names", nargs="+")
    p.add_argument("--session", help="the holder's session id (default: this session)")
    p.add_argument("--why", default="take")
    p.add_argument("--for-test", action="append", default=[], metavar="QUEUE#ITEM", help="a test of the user's that what this session "
                   "holds is for, by its test queue and item (again for each more); `none`: for its own check")
    p = sub.add_parser("ready", help="the devices this session holds are staged for the user's test: they are told so")
    p.add_argument("tests", nargs="*", metavar="QUEUE#ITEM", help="stage these again (default: each one still to be tested)")
    p.add_argument("--minutes", type=int, help=f"how long the devices wait for the user's Start (default {READY_MINUTES})")
    p.add_argument("--steps", default="", metavar="FILE", help="the hand-over the user tests from")
    p.add_argument("--part", default="", metavar="WORDS", help="which part of the test is ready")
    p.add_argument("--session", help="the holder's session id (default: this session)")
    p = sub.add_parser("ready-about", help="when the devices this session holds will be staged for the user's test, or, held for its own "
                       "check, given back: newer than its brief's Ready-in:")
    p.add_argument("time", metavar="HH:MM", help="its next showing, or YYYY-MM-DD HH:MM")
    p.add_argument("--session", help="the holder's session id (default: this session)")
    p = sub.add_parser("testing", help="the user's Start of a test that is ready: the devices stay with them, no clock runs")
    p.add_argument("test", nargs="?", metavar="QUEUE#ITEM", help="the test they started (default: what this session holds)")
    p.add_argument("--session", help="without a test: the holder's session id (default: this session)")
    p = sub.add_parser("keep", help="the user's word that devices staged for their test wait on for their Start")
    p.add_argument("test", metavar="QUEUE#ITEM")
    p.add_argument("--minutes", type=int, help=f"how long from now (default {READY_MINUTES})")
    p = sub.add_parser("result", help="the user's result of a test: its line and the hold that serves it keep it")
    p.add_argument("test", metavar="QUEUE#ITEM")
    p.add_argument("result", choices=["passed", "failed"])
    p.add_argument("--words", default="", help="what the user said of it")
    p = sub.add_parser("prepare", help="the user's Prepare of a test that is not on the devices: its rig is next (exit 11 while it "
                       "waits, 3 with none queued or saved)")
    p.add_argument("test", metavar="QUEUE#ITEM")
    p.add_argument("--undo", action="store_true", help="take the press back, while its rig still waits in the queue")
    p.add_argument("--confirm", default="", metavar="MODEL/EFFORT", help="the user's yes to a saved rig above xhigh, as flowkit-start takes it")
    p = sub.add_parser("defer", help="the user put a test off: no rig starts for it before that time")
    p.add_argument("test", metavar="QUEUE#ITEM")
    until = p.add_mutually_exclusive_group(required=True)
    until.add_argument("--until", metavar="TIME", help="HH:MM, its next showing, or YYYY-MM-DD HH:MM")
    until.add_argument("--undo", action="store_true", help="it is put off no longer")
    p = sub.add_parser("release", help="give back resources this session holds (all without names)")
    p.add_argument("names", nargs="*")
    p.add_argument("--left", metavar="BUILD", help='with names: the build it leaves on them, "<item> <request>"')
    who = p.add_mutually_exclusive_group()
    who.add_argument("--session")
    who.add_argument("--for", dest="for_", choices=[ME], help="give back the user's test hold")
    p = sub.add_parser("hold", help="the user's test hold")
    p.add_argument("names", nargs="+")
    p.add_argument("--for", dest="for_", choices=[ME], required=True)
    p.add_argument("--minutes", type=int, default=60)
    p.add_argument("--story", default="", help="the story whose test it is (default: the story of this session's chain)")
    p = sub.add_parser("gate", help="flowkit-spawn's gate: launch, queue (exit 11), or refuse a launch queued already (exit 19)")
    p.add_argument("--pid", required=True, help="the flowkit-spawn pid the launch holds for")
    p.add_argument("--tree", required=True)
    p.add_argument("--story", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--prompt", default="")
    p.add_argument("--over-cap", action="store_true")
    p.add_argument("--from-watch", default="", help="the watch arm this launch is for: never this session's own")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--held", type=float, default=0, help="seconds the launch sat in a load hold first")
    p.add_argument("--queue", default="", metavar="WHY", help="queue it whatever the room: flowkit-spawn could not start it")
    p.add_argument("--waits", default="", metavar="WHAT", help="with --queue: what the launch waits for, never tried: no try counted")
    p.add_argument("--creator", default="", help="who launched it, kept for its `> launched` line once the queue starts it")
    p.add_argument("--about", default="", help="what its task is for, kept for its `> about` line once the queue starts it")
    p.add_argument("--priority", choices=["on", "off"], help="the launch's group should it wait: over its folder's")
    p.add_argument("--asked-by", default="", help="who asked for it, kept for its `> asked` line once the queue starts it")
    p.add_argument("argv", nargs="*", help="after --: flowkit-spawn's arguments for a queued launch")
    p = sub.add_parser("launched", help="after flowkit-spawn: hand its holds to the new session, or give them back")
    p.add_argument("--pid", required=True)
    p.add_argument("--name", help="the session it started (it printed SPAWNED); without: give back")
    p.add_argument("--from-queue", type=int, help="the queue entry a drained launch gives back: exit 12 when it is lost")
    p.add_argument("--waits", default="", metavar="WHAT", help="what a launch given back waits for, never tried: no try counted")
    p.add_argument("--why", default="", help="with --waits: the line that says so")
    p = sub.add_parser("drain", help="launch every queued launch that can start now")
    p.add_argument("--closed", action="append", default=[], help="a session whose close is being recorded")
    p = sub.add_parser("start", help="launch a queued launch now, over the cap and first in line (exit 11 while it still waits)")
    p.add_argument("which", metavar="ID|NAME", help="its queue id, or the name of the one queued launch so named")
    p = sub.add_parser("drop", help="take a waiting launch out of the queue")
    p.add_argument("which", metavar="ID|NAME", help="its queue id, or the name of the one queued launch so named")
    p = sub.add_parser("priority", help="put a waiting launch among the priority ones (on) or the rest (off), "
                       "or with --story mark a task, its waiting launches too")
    p.add_argument("which", nargs="?", metavar="ID|NAME", help="its queue id, or the name of the one queued launch so named")
    p.add_argument("state", metavar="on|off")
    p.add_argument("--story", default="", help="the task to mark, whether it runs or waits, in place of ID|NAME")
    p = sub.add_parser("restart-check", help="what a restart costs now, and what to wait for or do first: nothing (exit 0), "
                       "something (exit 20), unknown (exit 21); writes nothing")
    p.add_argument("--json", action="store_true", help="print it as JSON (new, not yet stable)")
    p = sub.add_parser("restart-hold", help="on: queue every launch until the next restart, and with --minutes get this machine ready "
                       "for it; off: launch again")
    p.add_argument("state", choices=["on", "off"])
    p.add_argument("--minutes", type=int, help="with on: save tmux and wait that long at most for what runs; the hold then ends by itself")
    p.add_argument("--keep", type=int, help=f"with --minutes: how long launches stay held after that (default {HOLD_KEEP})")
    p.add_argument("--json", action="store_true", help="print the hold as JSON (new, not yet stable)")
    p = sub.add_parser("waves", help="plan a batch: each item's wave, start and ready times, and the plan line")
    p.add_argument("items", nargs="+", metavar="NAME=TREE[:SLICES[:NEEDS[:KIND]]]")
    p.add_argument("--story", default="", help="the story whose test queue the plan line counts (and --write fills)")
    p.add_argument("--write", action="store_true", help="put every item that waits into the story's test queue")
    p = sub.add_parser("testq", help="a story's test queue, <story>.tests.md: list, set or drop a line")
    p.add_argument("story")
    p.add_argument("op", nargs="?", choices=["list", "set", "drop"], default="list")
    p.add_argument("item", nargs="?")
    p.add_argument("--mr")
    p.add_argument("--device")
    p.add_argument("--state")
    p.add_argument("--eta", help="HH:MM, or empty to clear")
    p.add_argument("--gate", help="what the item waits for before it merges, free text (`merges on green` "
                   "waits on nobody, `device` in it is a device test), or empty to remove")
    p.add_argument("--launch", help="the launch name whose drain moves this line to running")
    p = sub.add_parser("limit", help="a repo runs DELTA slots more or fewer for a while (0 ends it)")
    p.add_argument("repo")
    p.add_argument("delta", type=int)
    p.add_argument("--hours", type=float, default=12)
    p = sub.add_parser("report", help="the battle test's numbers over a window (plan §6)")
    p.add_argument("--since", default="7d", help="7d, 36h, 90m or a date (default 7d)")
    p.add_argument("--until", help="the window's end, the same forms (default now)")
    p.add_argument("--baseline", action="store_true", help="the transcripts and story files only")
    p.add_argument("--against", help="a baseline's --json output: compare the status asks with it")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("note", help="a line for the report, e.g. note collision \"two installs on the simulator\"")
    p.add_argument("kind", choices=["collision"])
    p.add_argument("text")
    sub.add_parser("audit", help="the PreToolUse hook: log a resource command from a session without the lease")
    sub.add_parser("idle", help="the minute pass: keep the clock of what is staged for the user's test, and stop a resource "
                   "with a `stop` line that sat free for its minutes")
    sub.add_parser("running", help="the tick's pass: which sessions in a terminal only keep a watch, and which ran "
                   "before the last restart; it moves a restart hold with --minutes on, starts the restore after that restart, and "
                   "looks every ten minutes whether a restart is needed")
    p = sub.add_parser("restore", help="bring back the sessions that ran before the last restart, by flowkit's own way, or by "
                       "capacity.conf's restore_cmd where it names one: exit 0 all back, nothing to bring back or started, 22 not all, 23 not run, 24 unknown, "
                       "25 declined")
    p.add_argument("--beside", action="store_true", help=f"those put aside when tmux started empty too, beside the sessions that run "
                   f"(a restore_cmd gets the ids in {RESTORE_IDS})")
    p.add_argument("--json", action="store_true", help="print it as one JSON object (new, not yet stable)")
    p.add_argument("--detach", action="store_true", help="return once it runs; capacity/restore.json has how it went")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)  # the detached run itself
    p = sub.add_parser("init", help="write a starter capacity.conf, as /handoff:setup does; an existing file is left as it is")
    p.add_argument("--slots", type=int, default=DEFAULTS["slots"], help="chains at once on this machine")
    p.add_argument("--repo", help="the repository the resources belong to")
    p.add_argument("--resource", action="append", default=[], metavar="NAME=WHAT",
                   help="something the repo has only one of, and what a session does with it")
    args = parser.parse_args(argv)

    if args.cmd == "init":
        code, lines = starter(args.slots, args.repo, args.resource)
        print("\n".join(lines), file=sys.stderr if code else sys.stdout)
        return code
    if args.cmd == "audit":
        try:
            if config_path().exists():
                audit(json.load(sys.stdin))
        except Exception as e:  # never in the way of a tool call
            print(f"capacity audit: {e}", file=sys.stderr)
        return 0
    if args.cmd == "note":
        print(note(args.kind, args.text))
        return 0
    if args.cmd == "report":
        t = now()
        try:
            end = since_arg(args.until, t) if args.until else t
            data = report(since_arg(args.since, end if args.until else t), end, args.baseline)
            against = json.loads(Path(args.against).read_text()) if args.against else None
        except (ValueError, OSError) as e:
            print(e, file=sys.stderr)
            return 2
        print(json.dumps(data, indent=2) if args.json else "\n".join(report_lines(data, against)))
        return 0

    if args.cmd == "testq":
        t = now()
        if args.op != "list" and not args.item:
            parser.error(f"testq {args.op} needs an item")
        with lock():
            if args.op == "set":
                try:
                    print(testq_set(args.story, args.item, t, mr=args.mr, device=args.device, state=args.state,
                                    eta=None if args.eta is None else clock_arg(args.eta, t), gate=args.gate))
                except Refused as e:
                    print(e, file=sys.stderr)
                    return 2
                if args.launch:
                    tie_launch(args.launch, {"story": args.story, "item": args.item})
            elif args.op == "drop":
                if not testq_drop(args.story, args.item, t):
                    print(f"no line {args.item} in {tests_path(args.story)}", file=sys.stderr)
                    return 1
            else:
                for line in read_tests(args.story)[1]:
                    print(" · ".join(line).rstrip(" ·"))
        return 0
    if args.cmd == "limit":
        print(limit(args.repo, args.delta, args.hours, now()))
        return 0

    if args.cmd == "restart-hold":
        given = [n for n in (args.minutes, args.keep) if n is not None]
        if given and (args.state == "off" or args.minutes is None or min(given) < 1):
            print("restart-hold: --minutes goes with on, --keep with --minutes, each a whole number, 1 or more", file=sys.stderr)
            return 2
    if args.cmd == "drain":
        void_hold(now())  # the tick's drain after a reboot removes a restart hold set before it, and one that has ended
        if not queued():
            return 0  # an empty queue costs one directory read: no snapshot, no lock
    if args.cmd == "idle" and not idle_pending(load_config()):
        return 0  # no test of the user's, and no `stop` line, or nothing leased and no clock running: no snapshot, no lock
    if args.cmd == "restore" and args.worker:
        return restore_worker()
    rows = snapshot()  # before the lock, never under it
    if args.cmd == "running":
        restore_prepared(pass_running(rows, now()), rows)
        pass_hold(rows)
        look_logins(rows)
        pass_reasons()
        return 0
    if args.cmd == "restore":
        code, data = restore(rows, args.detach, beside=args.beside)
        print(json.dumps(data, indent=2) if args.json else "\n".join(restore_lines(data)))
        return code
    if args.cmd == "restart-check":
        data = restart_check(rows, self_session(rows))
        print(json.dumps(data, indent=2) if args.json else "\n".join(restart_lines(data)))
        return {"safe": 0, "after": RESTART_AFTER}.get(data["verdict"], RESTART_UNKNOWN)
    see(rows)
    if args.cmd == "restart-hold":
        code, msg = hold_restart(rows, args.state == "on", self_session(rows), minutes=args.minutes, keep=args.keep or HOLD_KEEP)
        if args.minutes is not None:
            start_pass()
        print(json.dumps({"version": RESTART_VERSION, "hold": restart_hold(), "said": msg}, indent=2) if args.json else msg)
        return code
    if args.cmd == "idle":
        for line in idle(rows):
            print(line)
        return 0
    if args.cmd == "drain":
        for e in drain(rows, ending=set(args.closed)):
            print(f"launched #{e['id']} {e.get('name', '')} (flowkit-spawn pid {e['pid']})")
        return 0
    if args.cmd in ("start", "drop"):
        code, msg = (start if args.cmd == "start" else drop)(rows, args.which, self_session(rows))
        print(msg, file=sys.stdout if code in (0, QUEUED) else sys.stderr)
        return code
    if args.cmd == "priority":
        if args.state not in ("on", "off"):  # `priority a-s1`: the one word given is read as the state
            print(f"capacity: priority takes on or off after a waiting launch's id or name, or after --story <slug>: {args.state!r}",
                  file=sys.stderr)
            return 2
        if bool(args.which) == bool(args.story):
            print("capacity: priority takes a waiting launch's id or name, or --story <slug>: one of them", file=sys.stderr)
            return 2
        code, msg = (prioritize(rows, args.which, args.state == "on", self_session(rows)) if args.which else
                     prioritize_story(rows, args.story, args.state == "on", self_session(rows)))
        print(msg, file=sys.stderr if code else sys.stdout)
        if not code:
            for e in drain(rows):  # one it moved up may start now
                print(f"launched #{e['id']} {e.get('name', '')} (flowkit-spawn pid {e['pid']})")
        return code
    if args.cmd == "gate":
        code, msg = gate(rows, args.pid, args.tree, args.story, args.name, args.prompt, args.argv,
                         {} if args.from_watch else self_session(rows), args.over_cap, args.dry_run, held=args.held,
                         watch=args.from_watch, forced=args.queue, waits=args.waits, creator=args.creator,
                         about=args.about, priority=None if args.priority is None else args.priority == "on",
                         asked=args.asked_by)
        print(msg)
        return code
    if args.cmd == "launched":
        code, msg = launched(rows, args.pid, args.name, queued=args.from_queue,
                             waits=(args.waits, args.why) if args.waits else None)
        print(msg, file=sys.stderr)
        drain(rows)
        return code
    if args.cmd == "waves":
        try:
            print("\n".join(waves(rows, args.items, args.story, args.write)))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        return 0
    if args.cmd == "status":
        data = status(rows)
        print(json.dumps(data, indent=2) if args.json else "\n".join(status_lines(data, rows)))
        return 0
    if args.cmd in ("ready", "ready-about", "testing", "keep", "result", "prepare", "defer"):
        code, msg = test_verb(rows, args)
        print(msg, file=sys.stdout if code in (0, QUEUED) else sys.stderr)
        for e in drain(rows) if args.cmd in ("prepare", "defer") and args.undo and not code else ():  # what it held back may start now
            print(f"launched #{e['id']} {e.get('name', '')} (flowkit-spawn pid {e['pid']})")
        return code
    names = names_arg(getattr(args, "names", []))
    if args.cmd == "release" and args.left is not None and (not names or not args.left.strip()):
        print("release --left takes the names of what it gives back and the build it leaves there", file=sys.stderr)
        return 2
    undeclared = names - declared(load_config())
    if undeclared:
        print(f"not declared in {config_path()}: {', '.join(sorted(undeclared))}", file=sys.stderr)
        return 2
    if args.cmd == "hold":
        code, msg = hold(rows, names, args.minutes, story=args.story or chain_story(rows, self_session(rows)["sessionId"]))
    else:
        sid = ME if getattr(args, "for_", None) else args.session or resolve_session(rows)
        if not sid:
            print(UNLISTED, file=sys.stderr)
            return 4
        code, msg = take(rows, sid, names, args.why, for_test=args.for_test) if args.cmd == "take" else \
            release(rows, sid, names, left=args.left or "")
        for line in unlined(said_tests(args.for_test)[1]) if args.cmd == "take" and not code else ():
            print(f"capacity: {line}", file=sys.stderr)
    print(msg, file=sys.stderr if code else sys.stdout)
    if args.cmd == "release":
        drain(rows)
    return code


if __name__ == "__main__":
    sys.exit(main())
