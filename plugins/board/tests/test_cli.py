"""Run with `python3 -m unittest discover plugins/board/tests`: drives bin/flowkit-board against a
config folder of the test's own and a stub `claude`. Skipped where neither bun nor a Node that runs
TypeScript is on PATH, but for `version`, which answers without one; what the JSON holds is tested in
board.test.ts, and one whole export is the fixture tests/fixtures/snapshot.json. The ticks' file is
written here by the command itself."""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

BOARD = Path(__file__).resolve().parent.parent / "bin" / "flowkit-board"
STORY = "## a-s1 · 2026-10-16 10:00\nNext: started a-s2\n\nFOR ME\n1. Push main.\n"
KEY = "a|a-s1|push main."  # that step's key
STEP_AT = 1792144800000  # and its close's time, read in UTC
MARKS = {"id": "dfebea8765", "requests": [], "asksOnly": None, "watch": None, "later": [], "askedBy": None, "message": None,
         "parts": None, "origin": {"name": "a-s1", "at": STEP_AT, "kind": "session"},
         "checked": None, "starts": None, "neededBy": None, "after": [], "placed": None, "before": [], "unlocks": None,
         "replaces": [], "order": 1}  # what the board reads in it: nothing, but the close it came from
AGENTS = [{"kind": "interactive", "status": "busy", "name": "a-s2", "sessionId": "x1", "cwd": "/w/app"}]

# One whole export, every key of it: what the command prints for the small world below, with `at`
# set to AT. A reader's own tests can be built from the file. After a change of the export that
# is meant, run this suite once with FLOWKIT_RENEW_FIXTURES=1 and read the file's diff.
FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN = FIXTURES / "snapshot.json"
AT = 1786700400000
MR = "https://gitlab.com/g/p/-/merge_requests"
WORKSPACES = "[billing]\ntarget = default/billing\nfolder = /Users/me/app\n\n[notes]\nfolder = /Users/me/notes\n"
# name: (its file, its change time). demo is filed and running, side has a red watch and needs you,
# next names a workspace that is listed no more, fresh has no close yet, late sits at a start-up
# prompt, held left its next launch to the user, importer too, behind a to-do that holds it (its entry is SAVED),
# and plan's newest close is billing's coordinator's.
# rerun's next session waits for a time (its watch sleeps until then), smoke's for an event its
# watch asks about since that time came. shipped and reworked have a final report a later section
# follows: its list cuts the closes before it; shipped's one step before was ticked, so the report's
# newly shown step is carried (no carry has run on the ticks' file yet), reworked's had one open.
# Who made each, by its first launch: billing's coordinator demo and rerun, you side and smoke, a watch
# next, a session whose name is not one word fresh; held's line is from before, plan's comes after a
# close, late has none. What each is for: demo's from its launch (its link no request of demo's), side's
# from the To Do Check, written below a section; the rest have none. signs' session ended a turn with a question in words
# and sits at its prompt, which only its last words say.
WORLD = {
    "demo": ("> workspace demo-s1 · 2026-08-13 09:00 · billing\n> launched demo-s1 · 2026-08-13 09:00 · by billing-coord "
             "(66666666-5555-5555-5555-555555555555)\n"
             f"> about demo-s1 · 2026-08-13 09:00 · Bill by usage: the invoice runs from the meter, as {MR}/77 began it\n"
             "> priority on · 2026-08-13 09:30 · by you\n"
             "## demo-s1 · 2026-08-13 10:00\nNext: started demo-s2, demo-review\n\n"
             f"FOR ME\n1. Merge {MR}/12 once it is green.\n2. Say which of the two names stays.\n\n"
             "> handover 0a0b0c0d · demo-s2 · 2026-08-13 10:01\n> launched demo-s2 · 2026-08-13 10:01\n", 1786699000),
    "side": (f"> launched side-s1 · 2026-08-12 14:59 · by you\n## side-s1 · 2026-08-12 15:00\nNext: watching lib!9 ({MR}/9)\n\n"
             "## lib!9 · 2026-08-12 16:00\nWatch: pipeline red\nNext: started side-fix-1\n\n"
             "> about to-do-check · 2026-08-12 17:00 · Move the side job onto the new library\n", 1786698000),
    "next": ("> workspace next-s0 · 2026-08-11 11:00 · archive\n> launched next-s0 · 2026-08-11 11:00 · launched-by: watch lib!7\n"
             "## next-s0 · 2026-08-11 12:00\nNext: queued next-s1\n\n", 1786697000),
    "fresh": ("> workspace fresh-s1 · 2026-08-13 08:00 · notes\n"
              "> launched fresh-report · 2026-08-13 08:00 · by a session (12121212-5555-5555-5555-555555555555)\n"
              "> launched fresh-s1 · 2026-08-13 08:00 · by a session (12121212-5555-5555-5555-555555555555)\n", 1786696000),
    "late": ("> workspace late-s1 · 2026-08-10 09:00 · notes\n"
             "## late-s1 · 2026-08-10 10:00\nNext: started late-s2\n\n", 1786695000),
    "held": ("> launched held-s1 · 2026-08-09 09:00\n## held-s1 · 2026-08-09 10:00\nNext: pending held-s2 (saved prompt)\n\n"
             "FOR ME\n1. Start held-s2 when you choose.\n", 1786694000),
    "importer": ("## importer-s1 · 2026-08-08 10:00\nNext: pending importer-s2\n\nFOR ME\n1. Approve the importer's plan.\n"
                 "   What happened: the plan is written and reviewed; the first slice's prompt is saved.\n"
                 "   Why you: the plan sets the file format, which is yours to decide.\n"
                 "   What to do: read `/Users/me/shop/docs/importer.md`, then mark this done.\n"
                 "   What to expect: ten minutes of reading; importer-s2 starts once this is marked done.\n"
                 "   Starts: importer-s2\n", 1786190000),
    "plan": ("> workspace billing-coord · 2026-08-13 06:00 · notes\n## billing-coord · 2026-08-13 06:30\nNext: none\n\n"
             "> launched plan-s2 · 2026-08-13 06:31 · by billing-coord (66666666-5555-5555-5555-555555555555)\n", 1786693500),
    "rerun": ("> workspace rerun-s1 · 2026-08-14 08:20 · billing\n> launched rerun-s1 · 2026-08-14 08:20 · by billing-coord "
              "(66666666-5555-5555-5555-555555555555)\n## rerun-s1 · 2026-08-14 09:00\nNext: watching rerun-cut\n", 1786698000),
    "smoke": ("> launched smoke-s1 · 2026-08-12 08:30 · by you\n## smoke-s1 · 2026-08-12 09:00\nNext: watching smoke-up\n", 1786525200),
    "signs": ("> launched signs-s1 · 2026-08-14 08:30 · by you\n", 1786692500),
    "shipped": ("## sh-s1 · 2026-08-13 08:00\nNext: watching lib!11\n\nFOR ME\n1. Merge it.\n\n"
                "## Final report · 2026-08-13 09:00\nDONE\n- all of it\n\n**FOR ME**\n- Tell the team.\n\n"
                "## lib!11 · 2026-08-13 10:00\nWatch: pipeline green\nNext: none\n", 1786692000),
    "reworked": ("## rw-s1 · 2026-08-12 08:00\nNext: none\n\nFOR ME\n1. Merge it.\n2. Say yes.\n\n"
                 "## Final report · 2026-08-12 09:00\nDONE\n- all of it\n\n**FOR ME**\n- Tell the team.\n\n"
                 "## rw-fix-1 · 2026-08-12 10:00\nNext: none\n\nFOR ME\n1. Merge the fix.\n", 1786691000),
}
# demo's queue: a line that waits on nobody, one that waits on you, one whose item names side's session;
# billing's has no story of its name and is filed under the workspace its name is.
TEST_QUEUES = {
    "demo": ("# demo test queue\nthe export screen · !12 · simulator · waiting · 14:30 · Gate: pipeline green\n"
             "the receipt · !13 · simulator · ready to test ·  · Gate: device test\n"
             "side-fix-1 retest · !9 · emulator · building · 15:00\n"),
    "billing": "plan-s2 screens · !15 · browser · ready to test ·  · Gate: your look\n",
}
# The ticks: demo's second step ticked at a time, and dropped then; its first unticked by board 0.4.0,
# which kept the time it had, and titled; held's ticked by board 0.4.0, which wrote none; the steps
# before shipped's and reworked's final reports, but reworked's second.
TICKS = {"version": 1,
         "ticks": {"demo|demo-s1|say which of the two names stays.": True, "held|held-s1|start held-s2 when you choose.": True,
                   "shipped|sh-s1|merge it.": True, "reworked|rw-s1|merge it.": True},
         "at": {"demo|demo-s1|say which of the two names stays.": 1786699500000,
                f"demo|demo-s1|merge {MR}/12 once it is green.": 1786699400000},
         "drops": {"demo|demo-s1|say which of the two names stays.": 1786699500000},
         "titles": {f"demo|demo-s1|merge {MR}/12 once it is green.": {"title": "Merge !12 when green", "at": 1786699600000}}}
S2, REVIEW = "aaaaaaaa-5555-5555-5555-555555555555", "bbbbbbbb-5555-5555-5555-555555555555"  # as capacity-status.ts names them
SCRATCH, ADHOC = "cccccccc-5555-5555-5555-555555555555", "dddddddd-5555-5555-5555-555555555555"
ASKER = "77777777-5555-5555-5555-555555555555"
COORD = "66666666-5555-5555-5555-555555555555"
FRESH = "88888888-5555-5555-5555-555555555555"
SIGNS = "55555555-5555-5555-5555-555555555555"


def session(name, ident, status, cwd, started, **more):
    return {"kind": "interactive", "status": status, "name": name, "sessionId": ident, "cwd": cwd, "startedAt": started, **more}


WORLD_AGENTS = [
    session("demo-report", "eeeeeeee-5555-5555-5555-555555555555", "idle", "/Users/me/app", 1786690000000),
    session("demo-s2", S2, "busy", "/Users/me/app-wt", 1786698000000),
    session("demo-review", REVIEW, "idle", "/Users/me/app-wt", 1786699000000, pid=4301),
    {"kind": "background", "state": "done", "name": "side-s1", "sessionId": "ffffffff-5555-5555-5555-555555555555"},
    session("side-fix-1", "99999999-5555-5555-5555-555555555555", "waiting", "/Users/me/lib", 1786698300000,
            waitingFor="permission prompt"),
    session("fresh-s1", FRESH, "idle", "/Users/me/notes", 1786693000000, pid=4305),
    session("signs-s1", SIGNS, "idle", "/Users/me/app", 1786692600000, pid=4306),
    session("scratch", SCRATCH, "idle", "/Users/me/notes", 1786695000000),
    session("adhoc-1", ADHOC, "busy", "/Users/me/elsewhere", 1786699500000),
    session("asker", ASKER, "waiting", "/Users/me/app", 1786699600000, waitingFor="input needed"),
    session("billing-coord", COORD, "waiting", "/Users/me/app", 1786690500000, waitingFor="permission prompt"),
]
# demo-s2's own entry says notes: a story's session is where its story is. adhoc-1 names none.
# billing-coord has a role: a session of no story, in its own entry's billing, though plan (in notes) names it.
ENTRIES = {"sessions": {
    S2: {"backend": "tmux", "place": "%12", "story": "demo", "adhoc": False, "pid": 4242, "at": 1786698001,
         "born": 1786698000, "workspace": "notes"},
    SCRATCH: {"backend": "tmux", "place": "%14", "story": "", "adhoc": True, "pid": 4301, "at": 1786695001,
              "born": 1786695000, "workspace": "notes"},
    ADHOC: {"backend": "tmux", "place": "%15", "story": "", "adhoc": True, "pid": 4302, "at": 1786699501, "born": 1786699500},
    ASKER: {"backend": "tmux", "place": "%16", "story": "", "adhoc": True, "pid": 4303, "at": 1786699601,
            "born": 1786699600, "workspace": "billing"},
    COORD: {"backend": "tmux", "place": "%17", "story": "", "adhoc": True, "pid": 4304, "at": 1786690501,
            "born": 1786690500, "workspace": "billing", "role": "coordinator"}},
    "places": {}}
# A launch that waits for a tmux server, beside the queue row of capacity-status.ts.
WAITING = {"id": 8, "name": "fresh-s2", "story": "fresh", "tree": "/Users/me/notes", "needs": [], "left": 1,
           "queued": 1786700200.0, "by": "fresh-s1", "continuation": True, "eta": None, "waits": "server",
           "why": "no tmux server 'default' runs: start tmux, and the launch goes to its session 'notes'"}
# importer's saved session, as handoff keeps it in flowkit/waiting: its effort is one that needs the user's yes.
SAVED = {"name": "importer-s2", "story": "importer", "workspace": "default", "repo": "/Users/me/shop", "kind": "implementation",
         "model": "opus", "effort": "max", "why": "the plan is the user's to approve", "by": "importer-s1", "at": 1786183200}
# The pane late's next session was launched into, as flowkit-tmux writes it into parked.json.
PARKED = {"pane": "%21", "tab": "late", "index": "1", "story": "late", "line": "Do you trust the files in this folder?",
          "since": 1786700300}
# The answer channel's pending record: the board's copy, and handoff's own where the plugins are side by side.
ASK_PENDING = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "ask" / "pending.json"
# Story files and the starts their last close leaves: the board's copy, and handoff's own.
LAST_CLOSE = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "last-close.json"
# Story files and when a session's close is recorded in one: the board's copy, and handoff's own.
CLOSED = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "closed.json"
# Story files and the story a session of a name works for: the board's copy, and handoff's own.
OWNER = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "owner.json"
# Story files and who launched each: the board's copy, and handoff's own.
LAUNCHED_BY = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "launched-by.json"
# Story files, the sessions that run and what a task reads while one it launched runs: the board's copy, and handoff's own.
LAUNCHED_RUNS = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "launched-runs.json"
# Test-queue texts, their lines and whether each waits on the user: the board's copy, and handoff's own.
TEST_LINES = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "test-lines.json"
# Every line a watch writes and whether it is an alarm: the board's copy, and handoff's own.
WATCH_LINES = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "watch-lines.json"
# Story files and your priority mark on the task: the board's copy, and handoff's own.
PRIORITY_MARKS = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "priority-marks.json"
# Story texts and their FOR ME steps with the keys the board ticks: the board's copy, and handoff's own.
FOR_ME = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "for-me.json"
# handoff's record, which a reporter writes its final report with
HANDOFF_PY = Path(__file__).resolve().parents[2] / "handoff" / "scripts" / "handoff.py"
# Briefs and whom their headers say they are for: the board's copy, and handoff's own.
BRIEF_TESTS = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "brief-tests.json"
# Step texts and the request URLs the watch poller asks the forge about: the board's copy, and handoff's own.
REQUEST_URLS = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "request-urls.json"
# What a To Do page reads: an excerpt of one export and the lines that make it, which the test builds through
# handoff's capacity.py (README "What a To Do page reads"); its export is taken at 13:20 of its day, in UTC.
TODO = FIXTURES / "todo.json"
TODO_AT = 1786713600
# Whose tests the devices serve, one hold of each state, and what the verbs an app calls answer: built the same way.
HELD = FIXTURES / "held.json"
HELD_AT = 1786717260  # its export is taken at 14:21 of its day, in UTC
SAID = ("purpose", "serves", "phase", "readyAt", "readyUntil", "askedAt", "steps", "part")  # what a status.json says of it since handoff 0.52.0
HOURS = ("readyAbout", "endsAbout")  # and of the hours, on a resource and on a queued launch, and of its place there, since 0.53.0
LINE = ("held", "heldUntil", "pressedAt", "place", "startsAbout")
WRITTEN = (*HOURS, "unheard", "held", "held_until", "pressed", "place", "startsAbout")  # by their names in status.json
# What a To Do page reads of a task and of the To Do Check by itself: the same, built by this board alone.
CHECKED = FIXTURES / "checked.json"
STEPS = FIXTURES / "steps.json"
# Steps that say what they replace, what they wait for and what follows, and what `flowkit-board after` set: the same.
WAITS = FIXTURES / "waits.json"
# A made-up task and what `flowkit-board thread` says of it, in JSON and in words; its times are in UTC.
THREAD = FIXTURES / "thread"
CAPACITY = Path(__file__).resolve().parents[2] / "handoff" / "scripts" / "capacity.py"
# Retry records and the limit the export gives each: the board's copy, and handoff's own.
LIMIT_RECORDS = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "limit-records.json"
# Refusal records and the refused the export gives each: the board's copy, and handoff's own.
REFUSED_RECORDS = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "refused-records.json"
# fresh-s1 ended its turn on a command auto mode refused: its story stays stalled, as it was.
FRESH_REFUSAL = {"session": FRESH, "pid": 4305, "at": 1786693500.25, "call": "toolu_01", "prompt": "p-1", "tool": "Bash",
                 "purpose": "Make the marker the tests read", "command": "touch probe-flag && sh run-tests.sh", "cut": False,
                 "reason": "Destructive or Unwanted Actions", "key": "0f3c", "since": 1786693512.5}
# demo-review stopped on a usage limit, on the default login; its waiter is the test's own process, so alive.
REVIEW_STOP = {"session": "", "kind": "rate_limit", "at": 1786700100.5, "pid": 4301, "name": "demo-review", "config": None,
               "account": {"account": "acct-1", "organization": None}, "state": "waiting", "reset": 1786703400,
               "due": 1786703580, "continues": 1, "continued_at": 1786696000.25}


def module(name):
    """A fixture that is a module for the TypeScript tests: the JSON after its `export default`."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8").split("\nexport default ", 1)[1])


def moved(value, by):
    """`value`, a restart hold, running.json, restore.json or restart-reasons.json as its file or the export has it, with
    every time in it moved by `by`."""
    if isinstance(value, list):
        return [moved(v, by) for v in value]
    times = ("at", "limit", "until", "readyAt", "since", "boot", "turned", "seen", "started", "ended")
    return {k: v + by if k in times and v is not None else moved(v, by) for k, v in value.items()} if isinstance(value, dict) else value


def gone():
    """The id of a process that has ended."""
    child = subprocess.Popen(["true"])
    child.wait()
    return child.pid


def runtime():
    """The folder of a runtime flowkit-board can use, or None."""
    node = shutil.which("node")
    if shutil.which("bun"):
        return str(Path(shutil.which("bun")).parent)
    if node and subprocess.run([node, "-e", "process.exit(process.features.typescript ? 0 : 1)"]).returncode == 0:
        return str(Path(node).parent)
    return None


@unittest.skipUnless(runtime(), "needs bun, or Node 22.18 or newer")
class BoardCommand(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.claude = self.tmp / "claude"
        (self.tmp / "bin").mkdir()
        # A close's stamp is local time: the one the export carries (a `next` item's `at`) is read in UTC here.
        self.env = {"HOME": str(self.tmp), "CLAUDE_CONFIG_DIR": str(self.claude), "TZ": "UTC",
                    "PATH": f"{self.tmp / 'bin'}:{runtime()}:/usr/bin:/bin"}

    def stub(self, body):
        path = self.tmp / "bin" / "claude"
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def board(self, *args, agents=None, stdin=None):
        return subprocess.run([str(BOARD), *args], input=json.dumps(agents) if stdin is None and agents is not None else stdin,
                              capture_output=True, text=True, env=self.env)

    def save(self, entry):
        """A saved session that waits for its start: its prompt, and the entry handoff keeps of it."""
        prompt = self.tmp / "spawned" / f"{entry['name']}.md"
        for path, text in ((prompt, "Today: the next slice.\n"),
                           (self.claude / "flowkit" / "waiting" / f"{entry['name']}.json", json.dumps({**entry, "prompt": str(prompt)}))):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return prompt

    def snapshot(self, *args, agents=None):
        out = self.board("snapshot", *args, agents=agents)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return json.loads(out.stdout)

    def test_it_reads_what_the_board_reads(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text(STORY)
        (self.claude / "stories" / "a.tests.md").write_text("# a test queue\n")
        (self.claude / "stories" / "b.md").write_text("a draft, no close section\n")
        # a text the close wrote for the user beside the story, which may quote a close: no story
        (self.claude / "stories" / "a.reply.md").write_text("For the thread:\n\n" + STORY + "> launched a-s9 · 2026-10-16 09:00\n")
        (self.claude / "session-stats").mkdir()
        (self.claude / "session-stats" / "x1.json").write_text('{"ctx_pct": 33.6, "cost_usd": 2.5}')
        out = self.snapshot("--agents", "-", agents=AGENTS)
        self.assertEqual((out["version"], out["isAgentsKnown"], out["isStoriesKnown"], out["loose"]),
                         (1, True, True, []))
        (story,) = out["stories"]
        self.assertEqual((story["story"], story["state"], story["why"], story["forMeFrom"], story["members"]),
                         ("a", "running", "a-s2 working", "a-s1", ["a-report", "a-s1", "a-s2"]))
        self.assertEqual(story["sessions"], [{"id": "x1", "name": "a-s2", "state": "working", "ctx": 34,
                                              "cost": 2.5, "model": None, "repo": "app", "cwd": "/w/app", "isReporter": False,
                                              "workspace": "default", "limit": None, "refused": None, "closedAt": None,
                                              "stoppedAt": None, "lastWords": None, "watches": None}])
        self.assertEqual(story["steps"], [{"key": KEY, "text": "Push main.", "from": "a-s1", "at": STEP_AT, **MARKS, "ticked": False,
                                           "tickedAt": None, "dropped": False, "drop": None, "title": None, "titledAt": None, "sentAt": None}])
        (self.claude / "flowkit").mkdir()
        (self.claude / "flowkit" / "parked.json").write_text(json.dumps(
            {"at": time.time(), "panes": [{"story": "a", "line": "Trust this folder?"}]}))
        (story,) = self.snapshot("--agents", "-", agents=AGENTS)["stories"]
        self.assertEqual((story["state"], story["why"]), ("needs-you", "parked at a start-up prompt: Trust this folder?"))

    def test_a_workspace_is_the_story_s_line_s_and_for_a_session_of_no_story_its_entry_s(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text("> workspace a-s1 · 2026-10-16 09:00 · billing\n" + STORY)
        agents = AGENTS + [{"kind": "interactive", "status": "idle", "name": "scratch", "sessionId": "x2", "cwd": "/w/notes"}]

        def named():
            out = self.snapshot("--agents", "-", agents=agents)
            (story,), (loose,) = out["stories"], out["loose"]
            return story["workspace"], [s["workspace"] for s in story["sessions"]], (loose["name"], loose["workspace"], loose["cwd"])

        self.assertEqual(named(), ("default", ["default"], ("scratch", "default", "/w/notes")), "no list and no entry")
        (self.claude / "flowkit").mkdir()
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps(
            {"sessions": {"x1": {"workspace": "notes"}, "x2": {"workspace": "notes"}}, "places": {}}))
        conf = self.tmp / ".config" / "flowkit" / "workspaces.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("[billing]\nfolder = /w/app\n\n[notes]\n")
        self.assertEqual(named(), ("billing", ["billing"], ("scratch", "notes", "/w/notes")))
        self.env["XDG_CONFIG_HOME"] = str(self.tmp / "elsewhere")
        self.assertEqual(named(), ("default", ["default"], ("scratch", "default", "/w/notes")), "the list is where handoff's is")

    def test_a_story_that_a_launch_started_has_a_card_before_its_first_close(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "n.md").write_text("> launched n-report · 2026-10-16 09:00\n> launched a-s2 · 2026-10-16 09:00\n")
        (self.claude / "stories" / "b.md").write_text("a draft, no launch and no close\n")
        (story,) = self.snapshot("--agents", "-", agents=AGENTS)["stories"]
        self.assertEqual((story["story"], story["state"], story["why"], story["closes"], story["members"]),
                         ("n", "running", "a-s2 working, no close yet", 0, ["n-report", "a-s2"]))
        self.assertEqual([s["name"] for s in story["sessions"]], ["a-s2"])

    def test_the_whole_export_of_a_small_world_is_the_fixture(self):
        (self.claude / "stories").mkdir(parents=True)
        for name, (body, changed) in WORLD.items():
            (self.claude / "stories" / f"{name}.md").write_text(body, encoding="utf-8")
            os.utime(self.claude / "stories" / f"{name}.md", (changed, changed))
        for name, text in TEST_QUEUES.items():
            (self.claude / "stories" / f"{name}.tests.md").write_text(text, encoding="utf-8")
        for folder in ("session-stats", "flowkit", "capacity"):
            (self.claude / folder).mkdir()
        (self.claude / "session-stats" / f"{S2}.json").write_text(
            '{"ctx_pct": 33.6, "cost_usd": 2.5, "model_id": "claude-opus-5-5", "updated": "2026-08-14T10:30:00Z"}')
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps(ENTRIES))
        (self.claude / "flowkit" / "handovers.jsonl").write_text("".join(json.dumps(  # an hour ago: a hand-over shows for 7 days
            {"id": hid, "at": int(time.time() * 1000) - 3600000 + n * 60000, "session": "66666666-5555-5555-5555-555555555555",
             "name": "billing-coord", "workspace": "billing", "text": said}) + "\n" for n, (hid, said) in enumerate(
                (("0a0b0c0d", "Bill by usage, from the meter"), ("1a2b3c4d", "Which tenant goes first?")))).replace(
                    '"text": "Which', '"about": [{"story": "demo", "step": null}], "text": "Which'))
        # the second, a question about demo, is kept beside its story file too
        (self.claude / "stories" / "demo.thread.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
            {"kind": "question", "id": "1a2b3c4d", "at": AT - 3540000, "text": "Which tenant goes first?", "steps": [], "filed": AT - 3539000},
            {"kind": "reply", "id": "1a2b3c4d", "at": AT - 3400000, "text": "Acme first: its contract renews on the 1st.", "filed": AT - 3399000})))
        # what billing-coord answered each: the second with no launch, so it reads answered (entry 34)
        (self.claude / "flowkit" / "handover-replies.jsonl").write_text("".join(json.dumps(
            {"id": hid, "at": AT - at, "session": "66666666-5555-5555-5555-555555555555", "text": said}) + "\n" for hid, at, said in (
                ("0a0b0c0d", 3500000, "Started **demo-s2** on it: it bills from the meter's readings."),
                ("1a2b3c4d", 3400000, "Acme first: its contract renews on the 1st."))))
        status = module("capacity-status.ts")
        status["queue"].append(WAITING)
        (self.claude / "capacity" / "status.json").write_text(json.dumps(status))
        (self.claude / "flowkit" / "parked.json").write_text(json.dumps({"at": int(time.time()), "panes": [PARKED]}))
        (self.claude / "flowkit" / "board-ticks.json").write_text(json.dumps(TICKS))
        asked = module("ask-pending.ts")
        (self.claude / "flowkit" / "ask" / "pending").mkdir(parents=True)
        (self.claude / "flowkit" / "ask" / "pending" / f"{asked['nonce']}.json").write_text(
            json.dumps({**asked, "session_id": ASKER, "hook_pid": os.getpid(), "started": 1786700350.25}))
        conf = self.tmp / ".config" / "flowkit" / "workspaces.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(WORKSPACES)
        (self.claude / "flowkit" / "retry").mkdir()
        (self.claude / "flowkit" / "retry" / f"{REVIEW}.json").write_text(json.dumps(
            {**REVIEW_STOP, "session": REVIEW, "continues_at": {"at": 1786703580, "pid": os.getpid(), "stop": 1786700100.5}}))
        (self.claude / "flowkit" / "refused").mkdir()
        (self.claude / "flowkit" / "refused" / f"{FRESH}.json").write_text(json.dumps(FRESH_REFUSAL))
        # handoff notes it of every session at a turn's end: of these, signs-s1 alone sits there with nobody told
        (self.claude / "flowkit" / "stopped").mkdir()
        for agent in WORLD_AGENTS:
            (self.claude / "flowkit" / "stopped" / f"{agent['sessionId']}.json").write_text(json.dumps(
                {"session": agent["sessionId"], "since": 1786699000.5, "at": 1786699900.0,
                 "words": "The three signs are drawn.\n\nWhich one goes on the door?"}))
        self.save(SAVED)
        (self.tmp / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": "acct-1", "emailAddress": "me@example.com"}}))
        # sessions came back by themselves after the last restart, the next one is needed and prepared: all of it goes by the
        # clock, so its times are moved to it, and the export's back
        late = int(time.time()) - AT // 1000
        self.env["FLOWKIT_CAPACITY_BOOT"] = str(AT // 1000 - 86400 + late)
        restore, running = module("restore.ts"), module("running.ts")
        ran = [s["id"] for s in restore["sessions"]]  # they were all that ran before the boot
        running["before"]["sessions"] = [s for s in running["before"]["sessions"] if s["id"] in ran]
        for name, file in (("restart-hold", module("restart-hold.ts")), ("running.json", running), ("restore.json", restore),
                           ("restart-reasons.json", module("restart-reasons.ts"))):
            (self.claude / "capacity" / name).write_text(json.dumps(moved(file, late)))
        out = self.snapshot("--agents", "-", agents=WORLD_AGENTS)
        self.assertEqual(json.loads((self.claude / "flowkit" / "board-ticks.json").read_text()), TICKS, "the export writes nothing")
        self.assertLess(abs(out["at"] / 1000 - time.time()), 60)
        out["at"] = AT
        out["handovers"][0]["at"], out["handovers"][1]["at"] = AT - 3600000, AT - 3540000
        out["capacity"]["restartHold"], out["restore"], out["restartReasons"] = (
            moved(x, -late * 1000) for x in (out["capacity"]["restartHold"], out["restore"], out["restartReasons"]))
        if os.environ.get("FLOWKIT_RENEW_FIXTURES"):
            GOLDEN.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(out, json.loads(GOLDEN.read_text(encoding="utf-8")))

    @unittest.skipUnless(CAPACITY.is_file(), "the handoff plugin is not beside this one")
    def test_the_to_do_fixture_is_what_an_export_of_its_lines_gives(self):
        """tests/fixtures/todo.json's world, built from its `lines` alone through handoff's capacity.py and this
        board, gives an export that, cut to the keys the fixture shows, is the fixture."""
        todo = json.loads(TODO.read_text(encoding="utf-8"))
        lines = todo["lines"]
        # what the board reads against the clock is moved by the clock's distance from the export's 13:20, and back
        moved = round(time.time()) - TODO_AT
        files = {name: "\n".join(text) + "\n" for name, text in lines.items() if name not in ("commands", "capacity.conf")}
        forge = json.loads(files["flowkit/requests.json"])
        for entry in forge["requests"].values():
            entry["answered"], entry["asked"] = entry["answered"] + moved, entry["asked"] + moved
        files["flowkit/requests.json"] = json.dumps(forge)
        files["flowkit/handovers.jsonl"] = "".join(json.dumps({**json.loads(line), "at": json.loads(line)["at"] + moved * 1000}) + "\n"
                                                   for line in lines["flowkit/handovers.jsonl"])
        back = {(t + moved) * 1000: t * 1000 for e in json.loads(lines["flowkit/requests.json"][0])["requests"].values()
                for t in (e["answered"], e["asked"])}
        conf = self.tmp / ".config" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("\n".join(lines["capacity.conf"]) + "\n")
        queued = {}
        for name, text in files.items():
            if name.startswith("capacity/queue/"):
                queued[name] = (json.loads(text)["queued"], text)
            elif not name.startswith("claude "):
                (self.claude / name).parent.mkdir(parents=True, exist_ok=True)
                (self.claude / name).write_text(text, encoding="utf-8")
        self.stub(f"cat <<'EOF'\n{files['claude agents --json --all']}EOF")
        for command in lines["commands"]:
            words = shlex.split(command)
            env = dict(self.env)
            while "=" in words[0]:
                var, value = words.pop(0).split("=", 1)
                env[var] = value
            stdin = words[words.index("<<<") + 1] if "<<<" in words else None
            words = words[:words.index("<<<")] if stdin is not None else words
            when = float(env.get("FLOWKIT_CAPACITY_NOW") or "inf")
            for name, (at, text) in sorted(queued.items()):
                if at <= when:  # a queued launch's file is laid down at its time, between the commands
                    (self.claude / name).parent.mkdir(parents=True, exist_ok=True)
                    (self.claude / name).write_text(text, encoding="utf-8")
                    del queued[name]
            run = {"flowkit-capacity": [sys.executable, str(CAPACITY)], "flowkit-board": [str(BOARD)]}[words[0]] + words[1:]
            out = subprocess.run(run, input=stdin, capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, f"{command}\n{out.stderr}")
        export = json.loads(out.stdout)

        def cut(value, shape):
            if isinstance(shape, dict) and isinstance(value, dict):
                return {k: cut(value.get(k, "<missing>"), shape[k]) for k in shape}
            if isinstance(shape, list) and isinstance(value, list) and len(shape) == len(value) and shape:
                return [cut(v, s) for v, s in zip(value, shape)]
            return back.get(value, value) if isinstance(value, int) and not isinstance(value, bool) else value

        shown = {k: v for k, v in todo.items() if k not in ("about", "lines")}
        got = cut(export, shown)
        if os.environ.get("FLOWKIT_RENEW_FIXTURES"):
            TODO.write_text(json.dumps({"about": todo["about"], "lines": lines, **got}, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
        self.assertEqual(got, shown)

    @unittest.skipUnless(CAPACITY.is_file(), "the handoff plugin is not beside this one")
    def test_the_held_fixture_is_what_its_lines_give_whichever_flowkit_capacity_wrote_status_json(self):
        """tests/fixtures/held.json's world, built through handoff's capacity.py: the verbs answer as it says, and the export has
        its holds, its queued launches and the rig of each test; and of the holds and launches what their files have after a session that runs
        since before 0.53.0, or before 0.52.0, has written status.json again."""
        held = json.loads(HELD.read_text(encoding="utf-8"))
        lines, here = held["lines"], lambda text: text.replace("/Users/me/.claude", str(self.claude))
        conf = self.tmp / ".config" / "flowkit" / "capacity.conf"
        for path, text in [(conf, lines["capacity.conf"])] + [(self.claude / name, text) for name, text in lines.items()
                                                             if "/" in name]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(here("\n".join(text) + "\n"), encoding="utf-8")
        self.stub(f"cat <<'EOF'\n{chr(10).join(lines['claude agents --json --all'])}\nEOF")
        answers = []
        for command in lines["commands"][:-1]:
            now, words = command.split(" ")[1].split("=")[1], shlex.split(here(command))[2:]
            out = subprocess.run([sys.executable, str(CAPACITY), *words[1:]], capture_output=True, text=True,
                                 env={**self.env, "FLOWKIT_CAPACITY_NOW": now})
            if words[1] in ("testing", "keep", "result", "ready-about", "prepare", "defer"):
                answers.append({"command": " ".join(command.split(" ")[2:]), "exit": out.returncode, "stdout": out.stdout, "stderr": out.stderr})
            else:
                self.assertEqual((out.returncode, out.stderr), (0, ""), command)
        # the world starts no session: a drain that finds a queued launch's device free would, and a slow launcher then holds it
        self.assertNotIn('"event": "dequeue"', (self.claude / "capacity" / "log.jsonl").read_text(encoding="utf-8"))

        # the board reads the hours against the clock: every file is moved to the clock's distance from the export's 14:21, and back
        path, moved = self.claude / "capacity" / "status.json", round(time.time()) - HELD_AT
        for file in (path, *(self.claude / "capacity" / "resources").iterdir(), *(self.claude / "capacity" / "queue").glob("*.json")):
            file.write_text(re.sub(r"(?<![\w.-])178[67]\d{6}(?![\w-])", lambda m: str(int(m[0]) + moved), file.read_text(encoding="utf-8")), encoding="utf-8")

        def shown():
            text = json.dumps(self.snapshot(agents=[]), ensure_ascii=False).replace(str(self.claude), "/Users/me/.claude")
            said = json.loads(text, parse_int=lambda n: int(n) - moved * 1000 if len(n) == 13 else int(n))
            return {"capacity": {"queue": [{k: q[k] for k in ("id", "name", "needs", "purpose", "serves", *LINE)} for q in said["capacity"]["queue"]],
                                 "resources": [{k: r[k] for k in ("name", "label", "session", "holder", "until", *SAID, *HOURS)} for r in said["capacity"]["resources"]]},
                    "tests": [{k: t[k] for k in ("item", "stage", "rig")} for q in said["testQueues"] if q["name"] == "demo" for t in q["tests"]]}
        got = shown()
        if os.environ.get("FLOWKIT_RENEW_FIXTURES"):
            held = {"about": held["about"], "lines": lines, "answers": answers, **got}
            HELD.write_text(json.dumps(held, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual((answers, got), (held["answers"], {k: held[k] for k in got}))
        status = json.loads(path.read_text(encoding="utf-8"))
        # what the files do not have: how long the user's part takes, when a launch starts, and until when one is held back
        for r in got["capacity"]["resources"]:
            r["endsAbout"] = r["endsAbout"] if r["purpose"] == "none" else None
        for q in got["capacity"]["queue"]:
            q.update(startsAbout=None, held=None, heldUntil=None)  # the next drain marks the entry
        for t in got["tests"]:
            if (t["rig"] or {}).get("state") == "queued":
                t["rig"]["about"] = None
        for left_out in (WRITTEN, (*WRITTEN, *SAID)):
            older = {**status, **{rows: [{k: v for k, v in row.items() if k not in left_out} for row in status[rows]] for rows in ("resources", "queue")}}
            path.write_text(json.dumps(older), encoding="utf-8")
            self.assertEqual(shown(), got, "from the leases and the queue's entries")
        # a lease its holder has given to the next session since says nothing of that status.json's row
        lease = self.claude / "capacity" / "resources" / "iphone.json"
        lease.write_text(json.dumps({**json.loads(lease.read_text(encoding="utf-8")), "session": "another"}), encoding="utf-8")
        (self.claude / "capacity" / "resources" / "pixel.json").write_text("{", encoding="utf-8")
        (self.claude / "capacity" / "queue" / "8.json").unlink()
        said = shown()["capacity"]
        self.assertEqual([(r["name"], r["purpose"], r["serves"], r["phase"]) for r in said["resources"] if r["name"] in ("iphone", "pixel")],
                         [("iphone", None, [], None), ("pixel", None, [], None)])
        self.assertEqual([(q["purpose"], q["serves"]) for q in said["queue"] if q["id"] == 8], [(None, [])])

    def test_the_checked_fixture_is_what_an_export_of_its_lines_gives(self):
        """tests/fixtures/checked.json's world, its files laid down in their order and its commands run on them, gives
        an export that, cut to the keys the fixture shows, is the fixture."""
        self.assert_world(CHECKED)

    def thread_world(self):
        """tests/fixtures/thread/, a made-up task: its story file, its thread file, the ticks, the sessions file, the answer
        channel's log and the transcripts of the two sessions that asked something, laid down as they stand."""
        for name, folder in (("returns.md", "stories"), ("returns.thread.jsonl", "stories"), ("board-ticks.json", "flowkit"),
                             ("sessions.json", "flowkit"), ("answers.jsonl", "flowkit/ask")):
            (self.claude / folder).mkdir(parents=True, exist_ok=True)
            shutil.copy(THREAD / name, self.claude / folder / name)
        folder = self.claude / "projects" / "-Users-me-shop"
        folder.mkdir(parents=True)
        shutil.copy(THREAD / "returns-plan.jsonl", folder / "22222222-3333-4444-5555-666666666666.jsonl")
        shutil.copy(THREAD / "returns-s2.jsonl", folder / "55555555-6666-7777-8888-999999999999.jsonl")

    def test_the_thread_of_a_task_is_the_fixtures(self):
        """`flowkit-board thread`: the golden answers of a made-up task, the ones an app is built against: its events, one
        close whole, and what a session needs before it answers. Nothing is started and nothing written."""
        self.thread_world()
        self.stub(f'touch "{self.tmp}/started"')
        before = {p: p.read_bytes() for p in self.claude.rglob("*") if p.is_file()}
        plan = next(e["ref"] for e in json.loads(self.board("thread", "returns", "--json").stdout)["events"] if e["kind"] == "close")
        for name, args in (("thread.json", ["--json"]), ("close.json", ["--json", "--close", plan]), ("brief.json", ["--brief", "--json"]),
                           ("thread.txt", []), ("close.txt", ["--close", plan]), ("brief.txt", ["--brief"])):
            out = self.board("thread", "returns", *args)
            self.assertEqual((out.returncode, out.stderr), (0, ""), name)
            said = json.dumps(json.loads(out.stdout), indent=2, ensure_ascii=False) + "\n" if name.endswith(".json") else out.stdout
            if os.environ.get("FLOWKIT_RENEW_FIXTURES"):
                (THREAD / name).write_text(said, encoding="utf-8")
            self.assertEqual(said, (THREAD / name).read_text(encoding="utf-8"), name)
        self.assertEqual({p: p.read_bytes() for p in self.claude.rglob("*") if p.is_file()}, before, "it writes nothing")
        self.assertFalse((self.tmp / "started").exists(), "and starts nothing")

    def test_the_thread_s_token_changes_with_each_of_its_files_and_a_wrong_call_says_so(self):
        self.thread_world()
        token = lambda: json.loads(self.board("thread", "returns", "--json").stdout)["token"]
        seen = [token()]
        self.assertEqual(token(), seen[0], "the same files, the same token")
        ticks = self.claude / "flowkit" / "board-ticks.json"
        file = json.loads(ticks.read_text())
        ticks.write_text(json.dumps({**file, "ticks": {**file["ticks"], "other|o-s1|a step.": True}}))
        self.assertEqual(token(), seen[0], "another task's tick is none of its own")
        log = self.claude / "flowkit" / "ask" / "answers.jsonl"
        lines = log.read_text().splitlines()
        log.write_text("\n".join([line for line in lines if "toolu_01ReturnsLate" not in line] + [""]))
        self.assertNotEqual(token(), seen[0], "a card less")
        log.write_text("\n".join([line for line in lines if "TranscriptIsGone" not in line] + ["no json", "7", ""]))
        self.assertEqual(token(), seen[0], "a line of the log that gives no card, and one of another shape, say nothing")
        for name, line in (("returns.md", "> told returns-s2 · 2026-12-02 10:00 · go on\n"), ("returns.thread.jsonl", '{"kind": "unfiled", "id": "a1a1a1a1", "filed": 1}\n')):
            with (self.claude / "stories" / name).open("a", encoding="utf-8") as f:
                f.write(line)
            seen.append(token())
        self.board("tick", "returns|Final report|try a return on your phone (optional)")
        seen.append(token())
        self.assertEqual(len(set(seen)), 4, seen)
        # a task with a story file and nothing else, one that a launch started alone, and none
        (self.claude / "stories" / "new.md").write_text("# new\n> launched new-s1 · 2026-12-01 09:00\n> launched new-s2\n")
        self.assertEqual([(e["name"], e["at"], e["by"]) for e in json.loads(self.board("thread", "new", "--json").stdout)["events"]],
                         [("new-s1", 1796115600000, None), ("new-s2", None, None)])
        (self.claude / "stories" / "note.md").write_text("a draft\n")
        self.assertEqual(json.loads(self.board("thread", "note", "--json").stdout)["events"], [])
        for args, why in ((["none"], "no story file named none"), (["returns", "--close", "0123456789"], "no close 0123456789 in returns")):
            out = self.board("thread", *args, "--json")
            self.assertEqual((out.returncode, out.stdout, out.stderr), (1, "", f"flowkit-board: {why}\n"))
        for wrong in ([], ["../a"], ["a.b"], ["returns", "more"], ["returns", "--jsn"], ["returns", "--close"], ["returns", "--brief", "--close", "x"]):
            out = self.board("thread", *wrong)
            self.assertEqual((out.returncode, out.stdout, out.stderr.split("\n")[0]), (2, "", "flowkit-board thread <story> [--json] [--brief | --close <ref>]"), wrong)

    def test_the_line_of_a_question_filed_late_moves_no_other_event(self):
        """Three questions filed at 17:00, their `> question` lines at the file's end, and a tick of 15:00: such a line says
        where its own question may stand and nothing of another event, so the tick and the question of 15:30 stand above the
        close of 16:00."""
        at = lambda hour, minute=0: 1796083200000 + (hour * 60 + minute) * 60000  # 2026-12-01, UTC
        stories, key = self.claude / "stories", "late|late-s1|merge it."
        stories.mkdir(parents=True, exist_ok=True)
        (stories / "late.md").write_text(
            "# late\n> launched late-s1 · 2026-12-01 09:00\n## late-s1 · 2026-12-01 11:00\nNext: none\nFOR ME\n1. Merge it.\n"
            "## late-s2 · 2026-12-01 16:00\nNext: none\n" + "".join(f"> question aaaaaaa{n} · 2026-12-01 17:00\n" for n in (1, 2, 3)))
        (stories / "late.thread.jsonl").write_text("".join(
            json.dumps({"kind": "question", "id": f"aaaaaaa{n}", "at": asked, "text": "When?", "steps": [], "filed": at(17)}) + "\n"
            for n, asked in ((1, at(10)), (2, at(10, 5)), (3, at(15, 30)))))
        (self.claude / "flowkit").mkdir(parents=True, exist_ok=True)
        (self.claude / "flowkit" / "board-ticks.json").write_text(json.dumps(
            {"version": 1, "ticks": {key: True}, "at": {key: at(15)}, "carry": {"at": 0, "keys": []}}))
        events = json.loads(self.board("thread", "late", "--json").stdout)["events"]
        self.assertEqual([(e["kind"], e.get("what") or e.get("id") or e["name"]) for e in events], [
            ("launched", "late-s1"), ("question", "aaaaaaa1"), ("question", "aaaaaaa2"), ("close", "late-s1"), ("step", "written"),
            ("step", "ticked"), ("question", "aaaaaaa3"), ("close", "late-s2")])

    def test_a_close_s_one_line_is_read_under_each_way_a_block_is_headed(self):
        """`**DONE:**`, `DONE (app repo)` and `### DONE` head a block as `DONE` does: the close's one line is its first item,
        and the words on a heading's own line are its block's."""
        stories = self.claude / "stories"
        stories.mkdir(parents=True, exist_ok=True)
        heads = ("DONE", "**DONE**", "**DONE:**", "DONE (app repo)", "### DONE", "DONE:")
        (stories / "heads.md").write_text("# heads\n" + "".join(
            f"## heads-s{n} · 2026-12-01 1{n}:00\nNext: none\n{head}\n- The export takes a date range.\n**OPEN:** nothing\n"
            for n, head in enumerate(heads)))
        events = json.loads(self.board("thread", "heads", "--json").stdout)["events"]
        self.assertEqual([e["did"] for e in events], ["The export takes a date range."] * len(heads))
        close = json.loads(self.board("thread", "heads", "--json", "--close", events[2]["ref"]).stdout)["close"]
        self.assertEqual((close["done"], close["open"]), ("- The export takes a date range.", "nothing"))

    def test_the_steps_fixture_is_what_an_export_of_its_lines_gives(self):
        """tests/fixtures/steps.json's world (four parts, a final report asked early that copies steps whole, a step
        ticked under the key of the close that wrote it, a walkthrough) gives the export the fixture shows."""
        self.assert_world(STEPS)

    def test_the_waits_fixture_is_what_an_export_of_its_lines_gives(self):
        """tests/fixtures/waits.json's world: a step replaced, steps that wait for a step, another task's, a request and words,
        and two that `flowkit-board after` set; what an app draws a task's order from."""
        self.assert_world(WAITS)

    @unittest.skipUnless(HANDOFF_PY.is_file(), "the handoff plugin is not beside this one")
    def test_the_steps_fixture_s_final_report_passes_handoff_s_record_and_reads_the_same(self):
        """The reporter writes its final report with handoff's `record`, which refuses a step that is not whole: the
        report of steps.json's world passes it, and the world it leaves gives the same export."""
        self.assert_world(STEPS, recorded="stories/shop.md")

    def assert_world(self, path, recorded=None):
        """`recorded`, a story file of the world whose final report goes through handoff's `record` in place of being
        written with the rest."""
        fixture = json.loads(path.read_text(encoding="utf-8"))
        lines = fixture["lines"]
        for name, text in lines.items():
            if name != "commands" and not name.startswith("claude "):
                n = next((i for i, line in enumerate(text) if line.startswith("## Final report")), None) if name == recorded else None
                (self.claude / name).parent.mkdir(parents=True, exist_ok=True)
                (self.claude / name).write_text("\n".join(text[:n]) + "\n", encoding="utf-8")
                if n is not None:
                    out = subprocess.run([sys.executable, str(HANDOFF_PY), "record", Path(name).stem], input="\n".join(text[n:]) + "\n",
                                         capture_output=True, text=True, env=self.env)
                    self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.stub(f"cat <<'EOF'\n{chr(10).join(lines['claude agents --json --all'])}\nEOF")
        for command in lines["commands"]:
            words = shlex.split(command)
            env = dict(self.env)
            while "=" in words[0]:
                var, value = words.pop(0).split("=", 1)
                env[var] = value
            stdin = words[words.index("<<<") + 1] if "<<<" in words else None
            out = subprocess.run([str(BOARD), *words[1:words.index("<<<") if stdin is not None else None]], input=stdin,
                                 capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, f"{command}\n{out.stderr}")

        def cut(value, shape):
            if isinstance(shape, dict) and isinstance(value, dict):
                return {k: cut(value.get(k, "<missing>"), shape[k]) for k in shape}
            if isinstance(shape, list) and isinstance(value, list) and len(shape) == len(value) and shape:
                return [cut(v, s) for v, s in zip(value, shape)]
            return value

        shown = {k: v for k, v in fixture.items() if k not in ("about", "lines")}
        self.assertEqual(cut(json.loads(out.stdout), shown), shown)

    @unittest.skipUnless(ASK_PENDING.is_file(), "the handoff plugin is not beside this one")
    def test_the_pending_record_is_the_answer_channel_s_own_fixture(self):
        self.assertEqual(module("ask-pending.ts"), json.loads(ASK_PENDING.read_text(encoding="utf-8")))

    def test_the_last_close_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("last-close.ts"), json.loads(LAST_CLOSE.read_text(encoding="utf-8")))

    def test_the_closed_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("closed.ts"), json.loads(CLOSED.read_text(encoding="utf-8")))

    def test_the_owner_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("owner.ts"), json.loads(OWNER.read_text(encoding="utf-8")))

    def test_the_launched_by_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("launched-by.ts"), json.loads(LAUNCHED_BY.read_text(encoding="utf-8")))

    def test_the_launched_runs_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("launched-runs.ts"), json.loads(LAUNCHED_RUNS.read_text(encoding="utf-8")))

    def test_the_test_line_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("test-lines.ts"), json.loads(TEST_LINES.read_text(encoding="utf-8")))

    def test_the_watch_line_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("watch-lines.ts"), json.loads(WATCH_LINES.read_text(encoding="utf-8")))

    def test_the_priority_mark_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("priority-marks.ts"), json.loads(PRIORITY_MARKS.read_text(encoding="utf-8")))

    def test_the_brief_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("brief-tests.ts"), json.loads(BRIEF_TESTS.read_text(encoding="utf-8")))

    def test_the_for_me_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("for-me.ts"), json.loads(FOR_ME.read_text(encoding="utf-8")))

    def test_the_request_url_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("request-urls.ts"), json.loads(REQUEST_URLS.read_text(encoding="utf-8")))

    def test_the_restart_hold_is_its_file_until_the_machine_boots(self):
        (self.claude / "capacity").mkdir(parents=True)
        (self.claude / "capacity" / "status.json").write_text(json.dumps(module("capacity-status.ts")))
        hold = self.claude / "capacity" / "restart-hold"

        def held(boot):
            self.env["FLOWKIT_CAPACITY_BOOT"] = str(boot)
            return self.snapshot("--agents", "-", agents=[])["capacity"]["restartHold"]

        self.assertIsNone(held(1786690000), "no hold")
        hold.write_text(json.dumps({"at": 1786700000.5, "by": "you"}))
        plain = dict.fromkeys(("bootId", "os", "limit", "until", "readyAt", "why", "waits", "steps", "cost", "saved"))
        self.assertEqual(held(1786690000), {"at": 1786700000500, "by": "you", **plain})
        self.assertIsNone(held(1786700100), "set before the last boot: void")
        hold.write_text("not json")
        os.utime(hold, (1786700200, 1786700200))
        self.assertEqual(held(1786690000), {"at": 1786700200000, "by": "", **plain}, "a file that does not parse counts from its own time")
        ready = {**module("restart-hold.ts"), "at": time.time() - 60, "until": time.time() + 60}
        hold.write_text(json.dumps(ready))
        self.assertEqual(held(1786690000)["cost"], ready["cost"])
        hold.write_text(json.dumps({**ready, "until": time.time() - 1}))
        self.assertIsNone(held(1786690000), "one that got this machine ready ends by itself")

    def test_the_reasons_for_a_restart_are_those_of_the_last_look_in_this_boot(self):
        file = self.claude / "capacity" / "restart-reasons.json"

        def reasons(boot):
            self.env["FLOWKIT_CAPACITY_BOOT"] = str(boot)
            return self.snapshot("--agents", "-", agents=[])["restartReasons"]

        self.assertEqual(reasons(1786690000), [], "no file, no status.json: a list all the same")
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(module("restart-reasons.ts")))
        self.assertEqual(reasons(1786690000), [
            {"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": 1786406886000},
            {"kind": "own", "why": "the network buffers are nearly full", "since": 1786698900500}])
        self.assertEqual(reasons(1786700200), [], "of another boot")

    def test_running_json_and_restore_json_give_the_free_sessions_and_the_restore(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "capacity").mkdir(parents=True)
        (self.claude / "sessions").mkdir(parents=True)
        boot, now = 1786690000, time.time()
        old = [f"00000000-0000-4000-8000-00000000000{n}" for n in range(1, 5)]
        # the third ran a slice whose close is recorded: it ended on purpose
        (self.claude / "stories" / "a.md").write_text(STORY.replace("Next:", f"Session: {old[2]} · Repo: /w/app\nNext:"))
        busy = [{**AGENTS[0], "pid": 703}]
        running = {"version": 1, "at": now - 30, "bootId": "boot-2", "boot": boot, "command": True,
                   "running": [{"id": "x1", "name": "a-s2", "cwd": "/w/app", "pid": 703, "pane": "%3"}],
                   "background": {"703": {"session": "x1", "statusAt": 111, "work": [], "shells": 1,
                                          "watches": [["monitor", "b1", "tail the log", None]]}},
                   "gone": [], "before": None, "back": {}}
        (self.claude / "capacity" / "running.json").write_text(json.dumps(running))
        record = self.claude / "sessions" / "703.json"
        record.write_text(json.dumps({"pid": 703, "sessionId": "x1", "status": "shell", "statusUpdatedAt": 111}))
        self.env["FLOWKIT_CAPACITY_BOOT"] = str(boot)

        def said():
            out = self.snapshot("--agents", "-", agents=busy)
            (story,) = out["stories"]
            return story["state"], [(s["state"], s["watches"]) for s in story["sessions"]], out["restore"]

        self.assertEqual(said(), ("running", [("idle", 1)], None), "free with its watch; nothing missing, no run")
        record.write_text(json.dumps({"pid": 703, "sessionId": "x1", "status": "busy", "statusUpdatedAt": 112}))
        self.assertEqual(said()[1], [("working", None)], "a new turn: no longer free")

        # a restart since the last pass: the board turns the file by the boot time
        before = [{"id": i, "name": f"s{n}", "cwd": "/w/app", "pid": 10 + n, "pane": None if n == 2 else f"%{n}"}
                  for n, i in enumerate(old, 1)]
        (self.claude / "capacity" / "running.json").write_text(json.dumps(
            {**running, "at": now - 3600, "background": {}, "running": before[:3], "gone": [{**before[3], "seen": now - 3700}]}))
        self.env["FLOWKIT_CAPACITY_BOOT"] = str(int(now - 600))
        restore = {"version": 1, "result": None, "why": None, "state": "running", "pid": gone(), "bootId": "boot-3",
                   "started": now - 60, "ended": None, "ran": None,
                   "sessions": [{"id": old[0], "tried": True, "why": "its folder is gone: /w/app"}, {"id": old[1], "status": "idle", "why": None},
                                {"id": old[3], "status": "busy"}]}
        (self.claude / "capacity" / "restore.json").write_text(json.dumps(restore))
        _, _, out = said()
        self.assertEqual(out["before"], {"at": round((now - 3600) * 1000), "prepared": None}, "no pass has turned the file: nobody says yet")
        self.assertEqual(out["command"], True)
        self.assertEqual([(s["name"], s["restorable"], s["tried"]) for s in out["missing"]],
                         [("s1", True, True), ("s2", False, False), ("s4", True, False)], "s3's close is recorded")
        of_run = lambda i, back, why: {"id": old[i], "name": "", "role": None, "story": None, "back": back, "why": why, "as": None, "login": None}
        self.assertEqual(out["run"], {"state": "done", "started": round((now - 60) * 1000), "ended": None, "result": None, "said": None,
                                      "by": None, "sessions": [of_run(0, False, "its folder is gone: /w/app"), of_run(1, True, None),
                                                               of_run(3, True, None)]},
                         "its worker is gone: ended with no result; one of three stayed, and says why")
        self.assertIsNone(out["hold"], "the board turned the file itself: nothing holds")
        restore["pid"] = os.getpid()
        (self.claude / "capacity" / "restore.json").write_text(json.dumps(restore))
        self.assertEqual(said()[2]["run"]["state"], "running", "its worker lives")

        # the boot's first pass wrote the file two minutes ago: launches wait for s1 and s4 a quarter hour from it,
        # a restore at work ends nothing, and `restart-hold off` since the boot lifts the hold
        (self.claude / "capacity" / "running.json").write_text(json.dumps(
            {**running, "at": now - 15, "before": {"at": now - 3600, "turned": now - 120, "prepared": False,
                                                   "sessions": [{**s, "until": now + 86400, **({"aside": True} if s["id"] == old[3] else {})}
                                                                for s in before]}}))
        restore["bootId"] = "boot-2"
        (self.claude / "capacity" / "restore.json").write_text(json.dumps(restore))
        out = said()[2]
        self.assertEqual(out["hold"], {"until": round((now - 120) * 1000) + 15 * 60000})
        self.assertEqual((out["before"]["prepared"], [(s["name"], s["aside"]) for s in out["missing"]]),
                         (False, [("s1", False), ("s2", False), ("s4", True)]), "s4 was put aside when tmux started empty")
        off = self.claude / "capacity" / "restart-hold-off"
        off.write_text(json.dumps({"at": now - 700, "by": "you", "bootId": "boot-1"}))
        self.assertIsNotNone(said()[2]["hold"], "lifted before this boot: it holds")
        off.write_text(json.dumps({"at": now - 60, "by": "you", "bootId": "boot-2"}))
        self.assertIsNone(said()[2]["hold"], "lifted since the boot")

    def test_the_hand_over_window_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("handover-windows.ts"), json.loads(LIMIT_RECORDS.with_name("handover-windows.json").read_text(encoding="utf-8")))

    def test_the_limit_record_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("limit-records.ts"), json.loads(LIMIT_RECORDS.read_text(encoding="utf-8")))

    def test_the_refusal_record_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("refused-records.ts"), json.loads(REFUSED_RECORDS.read_text(encoding="utf-8")))

    def test_a_session_that_sits_at_its_prompt_says_since_when_by_handoff_s_record_and_changes_no_state(self):
        stopped = self.claude / "flowkit" / "stopped"
        agents = [{**AGENTS[0], "pid": 501, "status": "idle"}, session("scratch", "x2", "idle", "/w/notes", 1786699000000, pid=502)]
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text(STORY)
        export = lambda: self.snapshot("--agents", "-", agents=agents)
        before = export()
        stopped.mkdir(parents=True)
        for sid, held in (("x1", "x1"), ("x2", "x2"), ("x1.old", "x1")):
            (stopped / f"{sid}.json").write_text(json.dumps({"session": held, "since": 1786699000.25, "at": 1786699600.0,
                                                             "words": "The build runs.\n\nIt takes ten minutes."}))
        after = export()
        mine = after["stories"][0]["sessions"][0]
        self.assertEqual((mine.pop("stoppedAt"), mine.pop("lastWords")), (1786699000250, "The build runs.\n\nIt takes ten minutes."))
        was = before["stories"][0]["sessions"][0]
        self.assertEqual((was.pop("stoppedAt"), was.pop("lastWords")), (None, None))
        self.assertNotIn("stoppedAt", after["loose"][0], "a session of no task")
        for out in (before, after):
            out.pop("at")
        self.assertEqual(after, before, "nothing else changes: the card's state, needsYou, the rest")
        (stopped / "x1.json").write_text('{"session": "x1", "sin')
        self.assertIsNone(export()["stories"][0]["sessions"][0]["stoppedAt"], "a file no reader can parse is none")

    def test_a_session_s_refused_is_the_refusal_record_of_its_live_process_and_changes_no_state(self):
        refused = self.claude / "flowkit" / "refused"
        agents = [{**AGENTS[0], "pid": 501, "status": "idle"}, session("scratch", "x2", "idle", "/w/notes", 1786699000000, pid=502),
                  session("other", "x3", "idle", "/w/notes", 1786699000000, pid=503)]
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text(STORY)

        def export():
            return self.snapshot("--agents", "-", agents=agents)

        before = export()
        refused.mkdir(parents=True)
        (refused / "x1.json").write_text(json.dumps({**FRESH_REFUSAL, "session": "x1", "pid": 501}))
        (refused / "x2.json").write_text(json.dumps({**FRESH_REFUSAL, "session": "x2", "pid": 502, "tool": "Write",
                                                     "purpose": None, "command": '{"file_path": "/w/notes/CLAUDE.md"}'}))
        (refused / "x3.json").write_text(json.dumps({**FRESH_REFUSAL, "session": "x3", "pid": 1}))  # the process it ran in before
        (refused / "x2.pending.json").write_text(json.dumps({**FRESH_REFUSAL, "pid": 502, "since": None}))  # a turn under way: handoff's
        after = export()
        mine, scratch, other = [s.pop("refused") for s in after["stories"][0]["sessions"] + after["loose"]]
        self.assertEqual(mine, {"since": 1786693512500, "tool": "Bash", "purpose": "Make the marker the tests read",
                                "command": "touch probe-flag && sh run-tests.sh", "cut": False,
                                "reason": "Destructive or Unwanted Actions"})
        self.assertEqual(scratch, {"since": 1786693512500, "tool": "Write", "purpose": None,
                                   "command": '{"file_path": "/w/notes/CLAUDE.md"}', "cut": False,
                                   "reason": "Destructive or Unwanted Actions"})
        self.assertIsNone(other, "a record of another process than the session's live one")
        for s in before["stories"][0]["sessions"] + before["loose"]:
            self.assertIsNone(s.pop("refused"))
        for out in (before, after):
            out.pop("at")
        self.assertEqual(after, before, "nothing else changes: the card's state, needsYou, the rest")

    def test_a_session_s_limit_is_the_retry_record_of_its_live_process(self):
        (self.claude / "flowkit" / "retry").mkdir(parents=True)
        retry = self.claude / "flowkit" / "retry"
        work = self.tmp / "work"
        work.mkdir()
        (work / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": "acct-1", "organizationUuid": "org-1",
                                                                       "emailAddress": "me@example.com"}}))
        plan = {"at": 1786703580, "pid": os.getpid(), "stop": 1786700100.5}
        (retry / "x1.json").write_text(json.dumps({**REVIEW_STOP, "session": "x1", "pid": 501, "config": str(work),
                                                   "account": {"account": "acct-1", "organization": "org-1"}, "continues_at": plan}))
        (retry / "x2.json").write_text(json.dumps({"session": "x2", "kind": "server_error", "at": 1786700200, "pid": 502, "attempts": 2}))
        (retry / "x3.json").write_text(json.dumps({**REVIEW_STOP, "session": "x3", "pid": 1}))  # the process it ran in before
        agents = [{**AGENTS[0], "pid": 501}, session("scratch", "x2", "idle", "/w/notes", 1786699000000, pid=502),
                  session("other", "x3", "idle", "/w/notes", 1786699000000, pid=503)]

        def limits():
            out = self.snapshot("--agents", "-", agents=agents)
            return [s["limit"] for s in out["stories"][0]["sessions"] + out["loose"]]

        (self.claude / "stories").mkdir()
        (self.claude / "stories" / "a.md").write_text(STORY)
        mine, error, other = limits()
        self.assertEqual(mine, {"cause": "usage", "error": "rate_limit", "at": 1786700100500, "state": "waiting",
                                "reset": 1786703400000, "continuesAt": 1786703580000, "continuedAt": 1786696000250, "tries": 1,
                                "login": {"config": str(work), "email": "me@example.com"}, "claim": None, "waits": False})
        self.assertEqual(error, {"cause": "error", "error": "server_error", "at": 1786700200000, "state": None, "reset": None,
                                 "continuesAt": None, "continuedAt": None, "tries": 2, "login": None, "claim": None, "waits": True})
        for pid, waits in ((os.getpid(), False), (gone(), True), ("", True)):
            (retry / "x2-502.lock").write_text(str(pid))
            self.assertIs(limits()[1]["waits"], waits, f"an API error's waiter is the one its lock names: {pid}")
        self.assertIsNone(other, "a record of another process than the session's live one")
        (retry / "x1.json").write_text(json.dumps({**json.loads((retry / "x1.json").read_text()), "continues_at": {**plan, "pid": gone()}}))
        self.assertIsNone(limits()[0]["continuesAt"], "the plan of a waiter that died")

    def test_a_question_waits_while_its_hook_runs(self):
        asked = module("ask-pending.ts")
        folder = self.claude / "flowkit" / "ask" / "pending"

        def waiting():
            return [(n["kind"], n["nonce"], n["session"]) for n in self.snapshot("--agents", "-", agents=[])["needsYou"]]

        self.assertEqual(waiting(), [], "no folder yet")
        folder.mkdir(parents=True)
        mine = {**asked, "hook_pid": os.getpid()}
        (folder / f"{asked['nonce']}.json").write_text(json.dumps(mine))
        (folder / "stale.json").write_text(json.dumps({**asked, "nonce": "stale", "hook_pid": gone()}))
        (folder / ".half.json").write_text(json.dumps({**mine, "nonce": "half"}))
        (folder / "notes.txt").write_text(json.dumps({**mine, "nonce": "notes"}))
        (folder / "torn.json").write_text('{"contract": 1, "nonce"')
        for pid in ("4250", 0, -1, None, 1.5):
            (folder / f"pid-{pid}.json").write_text(json.dumps({**asked, "nonce": f"pid-{pid}", "hook_pid": pid}))
        self.assertEqual(waiting(), [("question", asked["nonce"], asked["session_id"])])

    def test_a_tick_is_set_and_taken_off_through_the_command_and_the_snapshot_says_so(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text(STORY)
        ticks = self.claude / "flowkit" / "board-ticks.json"

        def ticked():
            return self.snapshot("--agents", "-", agents=[])["stories"][0]["steps"][0].get("ticked")

        def told(*args, **more):
            out = self.board(*args, **more)
            self.assertEqual((out.returncode, out.stderr), (0, ""))
            self.assertEqual(json.loads(out.stdout), json.loads(ticks.read_text()), "it prints the file as it is after")
            return json.loads(out.stdout)

        self.assertEqual((ticked(), ticks.exists()), (False, False), "no file is no tick")
        out = told("tick", KEY, "b|b-s1|a step: with | in it")
        self.assertEqual((out["version"], out["ticks"], sorted(out["at"])),
                         (1, {KEY: True, "b|b-s1|a step: with | in it": True}, sorted([KEY, "b|b-s1|a step: with | in it"])))
        self.assertIs(ticked(), True)
        self.assertEqual(told("tick", KEY)["ticks"], {KEY: True, "b|b-s1|a step: with | in it": True})
        out = told("untick", "-", stdin=json.dumps([KEY, "c|c-s1|never ticked"]))
        self.assertEqual((out["version"], out["ticks"], list(out["at"])),
                         (1, {"b|b-s1|a step: with | in it": True}, ["b|b-s1|a step: with | in it"]))
        self.assertIs(ticked(), False)
        self.assertEqual(told("tick", "-", stdin=json.dumps([KEY]))["ticks"], {"b|b-s1|a step: with | in it": True, KEY: True})
        self.assertEqual([f.name for f in ticks.parent.iterdir()], ["board-ticks.json"], "no lock and no half-written file stay")
        # an untick with no file writes none
        ticks.unlink()
        out = self.board("untick", KEY)
        self.assertEqual((out.returncode, json.loads(out.stdout), ticks.exists()), (0, {"version": 1, "ticks": {}}, False))

    def test_a_session_s_own_tick_of_a_step_that_holds_a_start_is_refused_while_that_session_waits(self):
        """Inside a session (CLAUDECODE) `tick` writes nothing and names `flowkit-start done`, and `apply` refuses that change
        alone; outside one a tick is the user's and starts nothing."""
        parts = "\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d."
        story = self.claude / "stories" / "plan.md"
        story.parent.mkdir(parents=True)
        story.write_text(f"## plan-s1 · 2026-10-16 10:00\nNext: pending plan-s2\n\nFOR ME\n1. Approve Kim's plan.{parts}\n   Starts: plan-s2\n"
                         "2. Read the notes.\n3. Push main.\n")
        held, notes, push = (f"plan|plan-s1|{words}" for words in ("approve kim's plan.", "read the notes.", "push main."))
        ticks = self.claude / "flowkit" / "board-ticks.json"
        saved = {"name": "plan-s2", "story": "plan", "at": 1792144800}
        prompt = self.save(saved)

        def step(key=held):
            return next(s for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["key"] == key)

        self.assertEqual(step()["starts"], {"name": "plan-s2", "kind": None, "model": None, "effort": None, "confirm": None,
                                            "savedAt": 1792144800000})
        self.env["CLAUDECODE"] = "1"
        out = self.board("tick", notes, held)
        self.assertEqual((out.returncode, out.stdout, ticks.exists()), (1, "", False), "a step beside it is not ticked either")
        self.assertRegex(out.stderr, r"\"plan\|plan-s1\|approve kim's plan\.\" holds the start of plan-s2, .* `flowkit-start done <key>` "
                                     r"starts plan-s2 and ticks the step .*`flowkit-start discard plan-s2 --why <text>` first\)\. Nothing is ticked\n\Z")
        out = self.board("apply", "-", stdin=json.dumps([{"key": held, "do": what} for what in ("tick", "drop", "sent")] + [
            {"key": held, "do": "title", "title": "Kim's plan"}, {"key": notes, "do": "tick"}]))
        self.assertEqual((out.returncode, [(r["do"], r["result"], r["why"]) for r in json.loads(out.stdout)["results"]]),
                         (0, [("tick", "refused", "starts"), ("drop", "refused", "starts"), ("sent", "refused", "starts"),
                              ("title", "applied", None), ("tick", "applied", None)]))
        self.assertEqual((step()["ticked"], step()["starts"]["name"], step(notes)["ticked"]), (False, "plan-s2", True))
        # what waits no more holds nothing back: its prompt gone, a live session of its name, its start discarded
        prompt.unlink()
        self.assertEqual((step()["starts"], self.board("tick", held).returncode, self.board("untick", held).returncode), (None, 0, 0))
        self.save(saved)
        live = self.claude / "sessions" / f"{os.getpid()}.json"
        live.parent.mkdir()
        live.write_text(json.dumps({"sessionId": "x", "name": "plan-s2", "pid": os.getpid()}))
        self.assertEqual((self.board("tick", held).returncode, self.board("untick", held).returncode), (0, 0))
        live.rename(live.with_name(f"{gone()}.json"))
        self.assertEqual(self.board("tick", held).returncode, 1, "a record whose process has ended is no live session")
        # a final report's copy without the line, and the key of the section it copies, are the same to-do
        story.write_text(story.read_text() + f"\n## Final report · 2026-10-16 11:00\nDONE\n- it\n\nFOR ME\n1. Approve Kim's plan.{parts}\n")
        copy = "plan|Final report|approve kim's plan."
        self.assertEqual([self.board("tick", key).returncode for key in (copy, held)], [1, 1])
        self.assertEqual(step(copy)["starts"]["name"], "plan-s2")
        # the user's own tick passes and starts nothing: the session waits on, no step holds it any more, and a tick
        # of what is ticked is refused to no one
        del self.env["CLAUDECODE"]
        self.assertEqual(self.board("tick", copy).returncode, 0)
        self.assertEqual((step(copy)["ticked"], step(copy)["starts"], (self.claude / "flowkit" / "waiting" / "plan-s2.json").exists()),
                         (True, None, True))
        self.env["CLAUDECODE"] = "1"
        out = self.board("apply", "-", stdin=json.dumps([{"key": copy, "do": "tick"}, {"key": copy, "do": "sent"}]))
        self.assertEqual((self.board("tick", copy).returncode, [r["result"] for r in json.loads(out.stdout)["results"]]), (0, ["already", "applied"]))
        (self.claude / "flowkit" / "waiting" / "plan-s2.json").unlink()
        self.assertEqual([self.board(verb, copy).returncode for verb in ("untick", "tick")], [0, 0])

    def test_a_tick_keeps_the_time_it_was_set_and_an_untick_drops_it(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text(STORY)
        ticks = self.claude / "flowkit" / "board-ticks.json"
        other = "b|b-s1|another step"

        def step():
            (found,) = self.snapshot("--agents", "-", agents=[])["stories"][0]["steps"]
            return found["ticked"], found["tickedAt"]

        def times():
            return json.loads(ticks.read_text()).get("at")

        started = time.time() * 1000
        self.assertEqual(self.board("tick", KEY).returncode, 0)
        (when,) = times().values()
        self.assertTrue(started <= when <= time.time() * 1000, (started, when))
        self.assertEqual(step(), (True, when))
        # a tick that is set keeps its first time; one set later has its own
        time.sleep(0.01)
        self.board("tick", KEY, other)
        self.assertEqual(times()[KEY], when)
        self.assertGreater(times()[other], when)
        # an untick drops its time
        self.board("untick", KEY)
        self.assertEqual((step(), list(times())), ((False, None), [other]))
        # a file board 0.4.0 wrote: its own tick has no time, and the time it kept of a key it unticked is none
        ticks.write_text(json.dumps({"version": 1, "ticks": {KEY: True}}))
        self.assertEqual(step(), (True, None))
        self.board("untick", other)
        self.assertEqual(json.loads(ticks.read_text()), {"version": 1, "ticks": {KEY: True}}, "nothing changed: not written")
        ticks.write_text(json.dumps({"version": 1, "ticks": {}, "at": {KEY: 1786690000000, other: 1786690000000}}))
        self.assertEqual(step(), (False, None))
        ticks.write_text(json.dumps({"version": 1, "ticks": {KEY: True}, "at": {other: 1786690000000}, "later": [1]}))
        self.assertEqual(step(), (True, None))
        out = self.board("tick", KEY)
        self.assertEqual(json.loads(out.stdout), json.loads(ticks.read_text()))
        self.assertEqual(json.loads(ticks.read_text()), {"version": 1, "ticks": {KEY: True}, "at": {}, "later": [1]},
                         "the time of a key no longer ticked goes whenever it writes")
        for kept in (None, [5], "x", {KEY: "5"}):
            ticks.write_text(json.dumps({"version": 1, "ticks": {KEY: True}, "at": kept}))
            self.assertEqual(step(), (True, None), kept)
            self.board("tick", KEY)
            self.assertEqual(json.loads(ticks.read_text())["at"], {}, f"{kept!r} is no time")

    def test_an_untick_of_a_report_s_step_ticked_as_the_close_it_copies_is_noted_and_takes_it_off(self):
        """A final report's step is ticked as the section it copies is (README "Ticked under an earlier key"), with no
        tick of its own key in the file: an untick of the report's key, by `untick` or by apply, is noted under
        `unticked` and the step shows open."""
        stories = self.claude / "stories"
        stories.mkdir(parents=True)
        parts = "   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d.\n"
        steps = f"FOR ME\n1. Push the tags.\n{parts}2. Run the migration.\n{parts}"
        (stories / "st.md").write_text(f"## st-s1 · 2026-08-14 10:00\nNext: none\n\n{steps}\n## Final report · 2026-08-14 12:00\n{steps}")
        ticks = self.claude / "flowkit" / "board-ticks.json"
        ticks.parent.mkdir()
        push, run = "st|Final report|push the tags.", "st|Final report|run the migration."
        ticks.write_text(json.dumps({"version": 1, "ticks": {"st|st-s1|push the tags.": True, "st|st-s1|run the migration.": True},
                                     "at": {"st|st-s1|push the tags.": 1786702500000, "st|st-s1|run the migration.": 1786702500000},
                                     "carry": {"at": 1786698000000, "keys": []}}))

        def ticked():
            return {s["key"]: s["ticked"] for s in self.snapshot("--agents", "-", agents=[])["stories"][0]["steps"]}

        self.assertEqual(ticked(), {push: True, run: True})
        started = time.time() * 1000
        out = self.board("untick", push)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        file = json.loads(ticks.read_text())
        self.assertEqual((list(file["ticks"]), list(file["unticked"])), (["st|st-s1|push the tags.", "st|st-s1|run the migration."], [push]))
        self.assertTrue(started <= file["unticked"][push] <= time.time() * 1000)
        self.assertEqual(ticked(), {push: False, run: True})
        self.assertEqual(self.board("untick", push).stdout, ticks.read_text(), "noted once: an untick of an open step changes nothing")
        self.assertEqual(json.loads(ticks.read_text())["unticked"][push], file["unticked"][push])
        out = self.board("apply", "-", stdin=json.dumps([{"key": run, "do": "untick"}, {"key": run, "do": "untick"}]))
        self.assertEqual([r["result"] for r in json.loads(out.stdout)["results"]], ["applied", "already"])
        self.assertEqual(ticked(), {push: False, run: False})
        self.assertEqual(list(json.loads(ticks.read_text())["unticked"]), [push, run])

    def test_a_report_s_own_tick_counts_while_no_later_close_lists_its_words(self):
        """Every final report's step of the same words has the key `<story>|Final report|<words>`: a tick of that key
        counts only while no section that is no final report lists the words from the tick's minute on, so a close
        that asks again shows in the next report. A tick of such a step is a tick anew."""
        story = self.claude / "stories" / "st.md"
        story.parent.mkdir(parents=True)
        parts = "   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d.\n"
        steps = f"FOR ME\n1. Push the tags.\n{parts}2. Run the migration.\n{parts}"
        first = f"## st-s1 · 2026-08-14 10:00\nNext: none\n\n{steps}\n## Final report · 2026-08-14 11:00\n{steps}"
        story.write_text(first)
        ticks = self.claude / "flowkit" / "board-ticks.json"
        ticks.parent.mkdir()
        push, run = "st|Final report|push the tags.", "st|Final report|run the migration."
        at = 1786710600000  # 12:30
        file = {"version": 1, "ticks": {push: True, run: True}, "at": {push: at, run: at}, "drops": {push: at},
                "carry": {"at": 1786698000000, "keys": []}}
        ticks.write_text(json.dumps(file))

        def shown():
            return {s["key"]: (s["ticked"], s["tickedAt"], s["dropped"]) for s in self.snapshot("--agents", "-", agents=[])["stories"][0]["steps"]}

        self.assertEqual(shown(), {push: (True, at, True), run: (True, at, False)})
        again = f"FOR ME\n1. Push the tags.\n{parts}"
        story.write_text(f"{first}\n## st-s2 · 2026-08-14 12:30\nNext: none\n\n{again}\n## Final report · 2026-08-14 14:00\n{steps}")
        self.assertEqual(shown(), {push: (False, None, False), run: (True, at, False)}, "st-s2 asked again in the tick's minute")
        # a tick of it is a tick anew: its time is the call's, and the drop of the old tick goes
        started = time.time() * 1000
        out = self.board("apply", "-", stdin=json.dumps([{"key": push, "do": "tick"}, {"key": run, "do": "tick"}]))
        self.assertEqual([r["result"] for r in json.loads(out.stdout)["results"]], ["applied", "already"])
        now = json.loads(ticks.read_text())
        self.assertTrue(started <= now["at"][push] <= time.time() * 1000)
        self.assertEqual((now["at"][run], now["drops"]), (at, {}))
        self.assertEqual(shown(), {push: (True, now["at"][push], False), run: (True, at, False)})
        ticks.write_text(json.dumps(file))
        self.board("tick", push)
        self.assertGreater(json.loads(ticks.read_text())["at"][push], at, "so is one by tick")
        # ticked as st-s2's, the step is that tick's, not the outdated one's
        ticks.write_text(json.dumps({**file, "ticks": {**file["ticks"], "st|st-s2|push the tags.": True},
                                     "at": {**file["at"], "st|st-s2|push the tags.": 1786714200000}}))
        self.assertEqual(shown()[push], (True, 1786714200000, False))

    def test_a_ticks_file_of_another_version_is_left_as_it_is(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "a.md").write_text(STORY)
        ticks = self.claude / "flowkit" / "board-ticks.json"
        ticks.parent.mkdir()
        for later in ('{"version": 2, "ticks": [{"key": "a|a-s1|push main."}]}', '{"version": 1, "ticks": ["a|a-s1|push main."]}', "{"):
            ticks.write_text(later)
            for verb in (["tick", KEY], ["untick", KEY], ["carry"]):
                out = self.board(*verb)
                self.assertEqual((out.returncode, out.stdout), (1, ""))
                self.assertIn("is no ticks file of version 1: it is left as it is", out.stderr)
            self.assertEqual(ticks.read_text(), later)
            (step,) = self.snapshot("--agents", "-", agents=[])["stories"][0]["steps"]
            self.assertEqual(step, {"key": KEY, "text": "Push main.", "from": "a-s1", "at": STEP_AT, **MARKS}, "whether it is ticked is not known")
        self.assertEqual([f.name for f in ticks.parent.iterdir()], ["board-ticks.json"])
        # what a later release keeps beside the ticks stays
        ticks.write_text('{"version": 1, "ticks": {}, "later": [1]}')
        self.board("tick", KEY)
        file = json.loads(ticks.read_text())
        self.assertEqual((file["version"], file["ticks"], file["later"], list(file["at"])), (1, {KEY: True}, [1], [KEY]))

    def test_the_cut_s_new_steps_on_a_cleared_story_are_carried_once_by_the_writer_and_shown_so_before(self):
        stories = self.claude / "stories"
        stories.mkdir(parents=True)
        report = ("## Final report · 2026-10-16 11:00\nDONE\n- all of it\n\n**FOR ME**\n- Tell the team.\n\n**OPEN**\n- nothing\n\n"
                  "## lib!9 · 2026-10-16 12:00\nWatch: pipeline green\nNext: none\n")
        (stories / "cleared.md").write_text("## cl-s1 · 2026-10-16 10:00\nNext: none\n\nFOR ME\n1. Merge it.\n\n" + report)
        (stories / "busy.md").write_text("## bu-s1 · 2026-10-16 10:00\nNext: none\n\nFOR ME\n1. Merge it.\n2. Say yes.\n\n" + report)
        ticks = self.claude / "flowkit" / "board-ticks.json"
        ticks.parent.mkdir()
        old = {"version": 1, "ticks": {"cleared|cl-s1|merge it.": True, "busy|bu-s1|merge it.": True},
               "at": {"busy|bu-s1|merge it.": 1786690000000}}
        ticks.write_text(json.dumps(old))
        carried, kept = "cleared|Final report|tell the team.", "busy|Final report|tell the team."

        def steps():
            return {s["story"]: [(x["key"], x["ticked"], x["tickedAt"]) for x in s["steps"]]
                    for s in self.snapshot("--agents", "-", agents=[])["stories"]}

        self.assertEqual(steps(), {"cleared": [(carried, True, None)], "busy": [(kept, False, None)]},
                         "the export shows the carry before it ran")
        self.assertEqual(json.loads(ticks.read_text()), old, "and writes nothing")
        started = time.time() * 1000
        out = self.board("carry")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        file = json.loads(ticks.read_text())
        self.assertEqual(json.loads(out.stdout), file)
        self.assertEqual((file["ticks"], file["at"], file["carry"]["keys"]), ({**old["ticks"], carried: True}, old["at"], [carried]),
                         "a carried tick has no time")
        self.assertTrue(started <= file["carry"]["at"] <= time.time() * 1000)
        self.assertEqual(steps(), {"cleared": [(carried, True, None)], "busy": [(kept, False, None)]})
        # never again: a carried step taken off stays off
        self.board("untick", carried)
        after = ticks.read_text()
        self.assertEqual((self.board("carry").returncode, ticks.read_text()), (0, after))
        self.assertEqual(steps()["cleared"], [(carried, False, None)])
        # a file a tick creates is born carried; a carry with no file writes none
        ticks.unlink()
        self.assertEqual((json.loads(self.board("carry").stdout), ticks.exists()), ({"version": 1, "ticks": {}}, False))
        self.assertEqual(steps()["cleared"], [(carried, False, None)], "no file: nothing to carry")
        self.board("tick", KEY)
        self.assertEqual(json.loads(ticks.read_text())["carry"]["keys"], [])
        # a stories folder that cannot be read carries nothing and marks nothing
        ticks.write_text(json.dumps(old))
        stories.chmod(0)
        self.addCleanup(stories.chmod, 0o755)
        out = self.board("carry")
        self.assertEqual((out.returncode, out.stdout, json.loads(ticks.read_text())), (1, "", old))
        self.assertIn("stories cannot be read: nothing is carried", out.stderr)

    def test_tick_and_untick_take_keys_and_nothing_else(self):
        for args, stdin in ((["tick"], None), (["untick"], None), (["tick", "no bars"], None), (["tick", KEY, "one|bar"], None),
                            (["tick", KEY, ""], None), (["tick", "-"], "{}"), (["tick", "-"], "[]"),
                            (["untick", "-"], json.dumps([KEY, 3])), (["tick", "-"], "not json"), (["tick", "-"], ""),
                            (["carry", KEY], None), (["carry", "-"], "[]")):
            out = self.board(*args, stdin=stdin)
            self.assertEqual((out.returncode, out.stdout), (2, ""), (args, stdin))
            self.assertIn("flowkit-board tick <key>... | untick <key>...", out.stderr)
        self.assertFalse((self.claude / "flowkit").exists())

    def test_writers_at_once_lose_no_tick_and_a_lock_left_behind_is_taken_away(self):
        ticks = self.claude / "flowkit" / "board-ticks.json"
        lock = ticks.with_name("board-ticks.json.lock")
        keys = [f"a|a-s1|step {n}" for n in range(12)]
        writers = [subprocess.Popen([str(BOARD), "tick", key], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    text=True) for key in keys]
        self.assertEqual([(w.communicate()[1], w.returncode) for w in writers], [("", 0)] * len(keys))
        self.assertEqual(sorted(json.loads(ticks.read_text())["ticks"]), sorted(keys))
        self.assertEqual(sorted(json.loads(ticks.read_text())["at"]), sorted(keys), "nor a tick's time")
        # a writer that was killed left its lock: after ten seconds it holds nobody up
        lock.write_text("")
        os.utime(lock, (time.time() - 60, time.time() - 60))
        self.assertEqual(self.board("untick", keys[0]).returncode, 0)
        self.assertFalse(lock.exists())
        # a lock that is held is waited for
        lock.write_text("")
        threading.Timer(0.5, lock.unlink).start()
        started = time.time()
        out = self.board("untick", keys[1])
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertGreater(time.time() - started, 0.4)
        self.assertEqual(sorted(json.loads(ticks.read_text())["ticks"]), sorted(keys[2:]))
        self.assertEqual([f.name for f in ticks.parent.iterdir()], ["board-ticks.json"])

    def test_version_names_the_versions_the_other_verbs_print(self):
        out = self.board("version", "--json")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        said = json.loads(out.stdout)
        plugin = json.loads((BOARD.parent.parent / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual((said["board"], said["snapshot"]["version"]), (plugin["version"], self.snapshot("--agents", "-", agents=[])["version"]))
        self.assertEqual(said["ticks"]["version"], json.loads(self.board("tick", KEY).stdout)["version"])
        self.stub("exit 1")
        self.assertEqual(said["check"]["version"], json.loads(self.board("digest").stdout)["version"])

    def test_the_sessions_come_from_claude_unless_handed_in(self):
        self.stub(f"[ \"$*\" = 'agents --json --all' ] && echo '{json.dumps(AGENTS)}'")
        out = self.snapshot()
        self.assertEqual((out["isAgentsKnown"], out["stories"], [c["name"] for c in out["loose"]]),
                         (True, [], ["a-s2"]), "no stories folder yet is no story")
        self.stub("exit 1")
        self.assertEqual(self.snapshot()["isAgentsKnown"], False)
        self.assertEqual(self.snapshot("--agents", "-", agents=[])["isAgentsKnown"], True)

    def test_anything_else_prints_the_usage(self):
        for args in ([], ["cards"], ["snapshot", "--agents"], ["snapshot", "--json"]):
            out = self.board(*args)
            self.assertEqual((out.returncode, out.stdout), (2, ""))
            self.assertIn("flowkit-board snapshot [--agents -]", out.stderr)


# The To Do Check's world: shop (newest, so numbered first) has a watch whose red was a notice and whose
# red after the merge is an alarm, a look to make, and a merge and a start shop-s3 has done since; notes
# leaves notes-s2's start to you, and one of its steps is ticked.
CHECK_WORLD = {
    "shop": ("## shop-s1 · 2026-12-07 10:00\nNext: started shop-s2\n\n"
             f"FOR ME\n1. Merge {MR}/12 once it is green.\n2. Start shop-s3 with its saved prompt.\n\n"
             "## shop-s2 · 2026-12-07 12:00\nNext: watching app!12\n\n"
             "FOR ME\n1. Look at the export screen on the simulator and say which of the two names stays, the long or the short.\n\n"
             f"## app!12 · 2026-12-07 13:00\nWatch: pipeline red 13:00 · sha abc1234 · 10 min · {MR}/12\nNext: started shop-fix-1\n\n"
             "FOR ME\n1. pipeline red on abc1234: shop-fix-1 looks at it.\n\n"
             f"## app!12#2 · 2026-12-07 14:00\nWatch: merged; main red 14:00 · sha def5678 · 30 min · {MR}/12\nNext: none\n\n"
             "FOR ME\n1. red after the merge: main's pipeline failed.\n\n"
             "## shop-s3 · 2026-12-07 16:00\nNext: none\n", 1796700000),
    "notes": ("## notes-s1 · 2026-12-06 09:00\nNext: pending notes-s2 (saved prompt)\n\n"
              "FOR ME\n1. Tick this one.\n2. Start notes-s2 once shop-fix-1 has closed.\n3. Done by hand.\n", 1796600000),
}
ALARM, NOTICE = "shop|app!12#2|red after the merge: main's pipeline failed.", "shop|app!12|pipeline red on abc1234: shop-fix-1 looks at it."
LOOK = "shop|shop-s2|look at the export screen on the simulator and say which of the two names stays, the long or the short."
MERGE, START = f"shop|shop-s1|merge {MR}/12 once it is green.", "shop|shop-s1|start shop-s3 with its saved prompt."
TICK, LATER, BY_HAND = "notes|notes-s1|tick this one.", "notes|notes-s1|start notes-s2 once shop-fix-1 has closed.", "notes|notes-s1|done by hand."
CHECK_AGENTS = [session("shop-s3", "s3", "idle", "/Users/me/shop", 1796650000000),
                session("shop-fix-1", "f1", "busy", "/Users/me/shop", 1796648000000)]


@unittest.skipUnless(runtime(), "needs bun, or Node 22.18 or newer")
class ToDoCheck(unittest.TestCase):
    """`flowkit-board digest`, `check` and `apply` (README "The To Do Check"), with a claude of the test's
    own that lists the sessions, answers the check as told, and keeps what it was given."""
    setUp, stub, board, snapshot = BoardCommand.setUp, BoardCommand.stub, BoardCommand.board, BoardCommand.snapshot

    def world(self, ticks=None):
        (self.claude / "stories").mkdir(parents=True, exist_ok=True)
        for name, (body, changed) in CHECK_WORLD.items():
            (self.claude / "stories" / f"{name}.md").write_text(body, encoding="utf-8")
            os.utime(self.claude / "stories" / f"{name}.md", (changed, changed))
        (self.claude / "flowkit").mkdir(exist_ok=True)
        (self.claude / "flowkit" / "board-ticks.json").write_text(json.dumps(ticks or {"version": 1, "ticks": {BY_HAND: True}}))

    def fake(self, answer, code=0, stderr=""):
        """claude: `agents` lists CHECK_AGENTS; anything else keeps its arguments and stdin, prints `answer`
        (a result object as JSON, or the text given) and `stderr`, and exits `code`."""
        (self.tmp / "answer").write_text(answer if isinstance(answer, str) else json.dumps(answer))
        (self.tmp / "agents.json").write_text(json.dumps(CHECK_AGENTS))
        self.stub(f'if [ "$1" = agents ]; then cat "{self.tmp}/agents.json"; exit 0; fi\n'
                  f'printf "%s\\0" "$@" > "{self.tmp}/args"; cat > "{self.tmp}/read"; cat "{self.tmp}/answer"\n'
                  f'printf "%s" "{stderr}" >&2; exit {code}')

    def said(self, text, **more):
        return {"type": "result", "subtype": "success", "is_error": False, "session_id": "c0ffee", "total_cost_usd": 0.03,
                "duration_ms": 4200, "result": text, **more}

    def run_json(self, *args, stdin=None, code=0):
        out = self.board(*args, stdin=stdin)
        self.assertEqual(out.returncode, code, out.stderr)
        return json.loads(out.stdout)

    def test_apply_replaces_a_goal_takes_it_off_and_keeps_a_step_open(self):
        """apply's about with replace writes your words over any goal, unabout takes the goal off while there is one, and
        keep notes a step as an untick does, ticking nothing; an untick notes the key it took a tick off."""
        (self.claude / "stories").mkdir(parents=True)
        path = self.claude / "stories" / "t.md"
        path.write_text("> launched t-s1 · 2026-12-01 09:00 · by you\n> about t-s1 · 2026-12-01 09:00 · The first launch's\n"
                        "## t-s1 · 2026-12-01 10:00\nNext: none\n\nFOR ME\n1. Merge it.\n", encoding="utf-8")
        goal = lambda: next(s["about"] for s in self.run_json("snapshot", "--agents", "-", stdin="[]")["stories"] if s["story"] == "t")
        out = self.run_json("apply", "-", stdin=json.dumps([
            {"do": "about", "story": "t", "text": "Kept"}, {"do": "about", "story": "t", "text": "Yours", "replace": True},
            {"do": "about", "story": "t", "text": "Yours", "replace": True}]))
        self.assertEqual([r["result"] for r in out["results"]], ["already", "applied", "already"])
        self.assertEqual((goal()["text"], goal()["by"]), ("Yours", "to-do-check"))
        out = self.run_json("apply", "-", stdin=json.dumps([{"do": "unabout", "story": "t"}, {"do": "unabout", "story": "t"},
                                                            {"do": "unabout", "story": "nosuch"}]))
        self.assertEqual([(r["story"], r["result"]) for r in out["results"]], [("t", "applied"), ("t", "already"), ("nosuch", "gone")])
        self.assertRegex(path.read_text(), r"\n> unabout to-do-check · \d{4}-\d\d-\d\d \d\d:\d\d\n$")
        self.assertIsNone(goal())
        self.assertEqual(self.run_json("apply", "-", stdin=json.dumps([{"do": "about", "story": "t", "text": "Again"}]))["results"][0]["result"],
                         "applied")
        # keep ticks nothing and notes the key; an untick notes the key it took a tick off, and one with no tick none
        out = self.run_json("apply", "-", stdin=json.dumps([{"key": "t|t-s1|merge it.", "do": "keep"}, {"key": "t|t-s1|nosuch.", "do": "keep"}]))
        self.assertEqual([r["result"] for r in out["results"]], ["applied", "gone"])
        self.assertEqual((out["file"]["ticks"], list(out["file"]["unticked"])), ({}, ["t|t-s1|merge it."]))
        self.run_json("tick", "t|t-s1|other.")
        file = self.run_json("untick", "t|t-s1|other.", "t|t-s1|never ticked.")
        self.assertEqual(sorted(file["unticked"]), ["t|t-s1|merge it.", "t|t-s1|other."])

    def test_a_request_no_watch_looks_at_takes_what_the_forge_answered_the_watch_poller(self):
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "f.md").write_text(
            f"# f\n\n## f-s1 · 2026-12-07 09:00\nNext: none\n\nFOR ME\n1. Merge {MR}/40.\n2. Merge {MR}/41.\n\n")
        (self.claude / "flowkit").mkdir()
        (self.claude / "flowkit" / "requests.json").write_text(json.dumps({"version": 1, "requests": {
            f"{MR}/40": {"state": "merged", "answered": 1796600000.0, "asked": 1796600000.0, "error": None},
            f"{MR}/41": {"state": None, "answered": None, "asked": 1796600060.0, "error": "glab: 401 Unauthorized"}}}))
        self.fake(self.said(""))
        steps = self.run_json("snapshot")["stories"][0]["steps"]
        self.assertEqual(sorted((r["number"], r["state"], r["source"], r["seenBy"], r["askedAt"], r["askError"])
                                for s in steps for r in s["requests"]),
                         [(40, "merged", "forge", "forge", 1796600000000, None),
                          (41, "unknown", None, None, 1796600060000, "glab: 401 Unauthorized")])
        text = self.run_json("digest")["text"]
        self.assertIn(f"\n   Requests: {MR}/40 merged (as the forge answered flowkit 2026-12-06 23:33; no watch looks at it)\n", text)
        self.assertIn(f"\n   Requests: {MR}/41 unknown (could not ask: glab: 401 Unauthorized)\n", text)

    def test_the_digest_numbers_the_open_steps_with_what_happened_since(self):
        self.world()
        self.fake(self.said(""))
        digest = self.run_json("digest")
        self.assertEqual((digest["version"], digest["isAgentsKnown"], digest["skipped"]), (1, True, []))
        self.assertEqual([(s["n"], s["key"]) for s in digest["steps"]],
                         [(1, TICK), (2, LATER), (3, ALARM), (4, NOTICE), (5, LOOK), (6, MERGE), (7, START)],
                         "needs you first, as the board orders them; the ticked one is not open")
        steps = {s["key"]: s for s in digest["steps"]}
        self.assertEqual((steps[ALARM]["watch"]["name"], steps[ALARM]["watch"]["alarm"], steps[NOTICE]["watch"]["alarm"]),
                         ("app!12#2", True, False))
        self.assertEqual([(r["ref"], r["state"], r["seenBy"], r["watched"]) for r in steps[MERGE]["requests"]],
                         [(f"{MR}/12", "merged", "app!12#2", False)])
        self.assertEqual(steps[START]["sessions"], [{"name": "shop-s3", "state": "closed", "at": 1796659200000}],
                         "a close outranks a session idle at its prompt")
        self.assertEqual(steps[LATER]["sessions"], [{"name": "notes-s2", "state": "pending", "at": 1796547600000},
                                                    {"name": "shop-fix-1", "state": "working", "at": 1796648000000}])
        self.assertEqual(steps[NOTICE]["sessions"], [{"name": "shop-fix-1", "state": "working", "at": 1796648000000}])
        self.assertEqual((steps[LATER]["later"], steps[MERGE]["later"]), (["waits"], ["waits"]))
        notes, shop = digest["stories"]
        self.assertEqual((shop["story"], shop["state"], shop["closes"], shop["earlier"]), ("shop", "running", 5, 0), "shop-fix-1 is its session, at work")
        self.assertEqual(shop["since"], [
            {"name": "shop-s2", "at": 1796644800000, "final": False, "next": "watching app!12", "watch": None},
            {"name": "app!12", "at": 1796648400000, "final": False, "next": "started shop-fix-1", "watch": "pipeline red"},
            {"name": "app!12#2", "at": 1796652000000, "final": False, "next": "none", "watch": "merged; main red"},
            {"name": "shop-s3", "at": 1796659200000, "final": False, "next": "none", "watch": None}])
        self.assertEqual((notes["story"], notes["state"], notes["since"]), ("notes", "needs-you", []))
        for line in ("Task shop · workspace default · running: shop-fix-1 working · 5 closes",
                     "3. (from app!12#2, 2026-12-07 14:00, a line of the watch app!12#2 about "
                     f"{MR}/12 (merged), an alarm) red after the merge: main's pipeline failed.",
                     f"   Requests: {MR}/12 merged (as app!12#2 saw it 2026-12-07 14:00; that watch has ended)",
                     "   Sessions: shop-s3 closed 2026-12-07 16:00", "   Can wait: waits"):
            self.assertIn(f"\n{line}\n", digest["text"])
        # narrowed to keys: in the export's order, the rest skipped with why
        narrowed = self.run_json("digest", "-", stdin=json.dumps([TICK, "shop|shop-s9|gone.", MERGE, BY_HAND, TICK]))
        self.assertEqual([(s["n"], s["key"]) for s in narrowed["steps"]], [(1, TICK), (2, MERGE)])
        self.assertEqual(narrowed["skipped"], [{"key": "shop|shop-s9|gone.", "why": "gone"}, {"key": BY_HAND, "why": "ticked"}])
        self.assertEqual([s["story"] for s in narrowed["stories"]], ["notes", "shop"])
        # the limit: 150 steps a check
        long = "## many-s1 · 2026-12-08 09:00\nNext: none\n\nFOR ME\n" + "".join(f"{n}. Step {n}.\n" for n in range(1, 161))
        (self.claude / "stories" / "many.md").write_text(long)
        limited = self.run_json("digest")
        self.assertEqual((len(limited["steps"]), limited["steps"][-1]["n"]), (150, 150))
        self.assertEqual([s["why"] for s in limited["skipped"]], ["limit"] * 17)
        # a name inside a path or a link is a folder's, not the session's
        (self.claude / "stories" / "paths.md").write_text("## paths-s1 · 2026-12-05 09:00\nNext: none\n\nFOR ME\n"
                                                          "1. Run it in /Users/me/shop-s3, see https://gitlab.com/g/shop-fix-1/-/issues.\n", encoding="utf-8")
        (inside,) = self.run_json("digest", "paths|paths-s1|run it in /users/me/shop-s3, see https://gitlab.com/g/shop-fix-1/-/issues.")["steps"]
        self.assertEqual(inside["sessions"], [])
        # claude agents gives no list: the digest says that a state may be older than it reads
        self.stub("exit 1")
        blind = self.run_json("digest", NOTICE)
        self.assertEqual((blind["isAgentsKnown"], blind["steps"][0]["sessions"]), (False, [{"name": "shop-fix-1", "state": "named", "at": None}]))
        self.assertIn("\nWhich sessions run now is not known", blind["text"])
        self.assertEqual(json.loads((self.claude / "flowkit" / "board-ticks.json").read_text()),
                         {"version": 1, "ticks": {BY_HAND: True}}, "the digest writes nothing")
        self.assertFalse((self.tmp / "args").exists(), "and starts no session")

    def test_the_digest_tells_what_a_step_waits_for_apart_and_what_the_user_wrote_about_it(self):
        """A request that a step waits for and that merged makes the step ready, and never reads as done; the user's own words about
        a step are given as theirs, no session's are, nor any from before it was written."""
        self.world()
        self.fake(self.said(""))
        story = self.claude / "stories" / "sign.md"
        parts = "\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d."
        steps = f"1. Tag the release.{parts}\n   After: {MR}/12\n2. Order the signs.{parts}\n3. Hang the signs.{parts}\n"
        story.write_text(f"## sign-s1 · 2026-12-07 10:00\nNext: none\n\nFOR ME\n{steps}", encoding="utf-8")
        tag, order, hang = (f"sign|sign-s1|{line} the {what}." for line, what in (("tag", "release"), ("order", "signs"), ("hang", "signs")))
        ids = {s["key"]: s["id"] for st in self.run_json("snapshot")["stories"] for s in st["steps"]}
        story.write_text(story.read_text(encoding="utf-8") + f"   After: {MR}/12\n   After: #{ids[order]} Order the signs.\n   After: the landlord's yes\n", encoding="utf-8")
        at = 1796641200000  # 2026-12-07 11:00
        say = lambda n, text, **more: {"kind": "question", "id": f"0000000{n}", "at": at + n, "filed": at + n, "text": text, "steps": [ids[order]], "via": "hand",
                                       "by": None, "name": "coord", "session": "x", **more}
        (self.claude / "stories" / "sign.thread.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
            say(1, "Say it before it was written.", at=at - 86400000), say(2, "It is ordered.", by="shop-s2"), say(3, "I ordered two\non Monday."),
            say(4, "Is it raining?", steps=[]), say(5, "What is this step about, and what should I do about it?", via="ask"),
            {"kind": "reply", "id": "00000003", "at": at + 9, "filed": at + 9, "text": "Done then.", "name": "coord", "session": "x"})))
        digest = self.run_json("digest", tag, order, hang)
        told = {s["key"]: s for s in digest["steps"]}
        self.assertEqual([(told[key]["requests"], [a["open"] for a in told[key]["after"]]) for key in (tag, order, hang)],
                         [([], [False]), ([], []), ([], [False, True, True])], "a request waited for is none the step asks about")
        self.assertEqual([told[key]["said"] for key in (tag, order, hang)], [[], [{"at": at + 3, "text": "I ordered two on Monday."}], []])
        merged = f"{MR}/12 merged (as app!12#2 saw it 2026-12-07 14:00; that watch has ended)"
        for line in (f"   Waits for: {merged}: it can be done now", '   The user wrote 2026-12-07 11:00: "I ordered two on Monday."',
                     f"   Waits for: {merged}; the step \"Order the signs.\", still open; \"the landlord's yes\", which nothing here can tell: it still waits"):
            self.assertIn(f"\n{line}\n", digest["text"])
        self.assertNotIn("Requests: ", digest["text"])
        for never in ("It is ordered.", "Done then.", "before it was written", "raining", "What is this step about"):
            self.assertNotIn(never, digest["text"])
        self.fake(self.said("Tag it."))
        self.run_json("ask", tag)
        self.assertIn(f"\nWaits for: {merged}: it can be done now\n", (self.tmp / "read").read_text(), "a question about the step is told so too")

    def test_the_digest_tells_of_each_file_a_step_names_and_a_change_of_one_is_news_to_the_automatic_run(self):
        """Decision 189: for each path a step's What to do names, the digest says whether the file is there, whether it
        changed since the step and which of the step's lines in backticks it holds; a change of that is news to `check
        --auto` (FB9-b), so the check runs after a line is pasted by hand. Nothing ticks itself."""
        conf = self.tmp / ".config" / "quiet.conf"
        conf.parent.mkdir()
        conf.write_text("a=1\n")
        os.utime(conf, (1796634000 - 3600, 1796634000 - 3600))  # an hour before the step's section, 2026-12-07 09:00 UTC
        (self.claude / "stories").mkdir(parents=True)
        (self.claude / "stories" / "f.md").write_text(
            "# f\n\n## f-s1 · 2026-12-07 09:00\nNext: none\n\nFOR ME\n1. Add the quiet hours to your config.\n"
            "   What happened: the night gate reads them.\n   Why you: the config is yours.\n"
            "   What to do: paste `quiet=22-07` into `~/.config/quiet.conf`; see /nowhere/x.conf.\n"
            "   What to expect: a minute; the gate keeps the night quiet.\n\n", encoding="utf-8")
        (self.claude / "flowkit").mkdir()
        ticks = self.claude / "flowkit" / "board-ticks.json"
        ticks.write_text(json.dumps({"version": 1, "ticks": {}}))
        self.fake(self.said("1 keep"))
        digest = self.run_json("digest")
        self.assertEqual(digest["steps"][0]["files"], [
            {"path": "~/.config/quiet.conf", "isThere": True, "isChanged": False, "holds": [], "lacks": ["quiet=22-07"]},
            {"path": "/nowhere/x.conf", "isThere": False, "isChanged": None, "holds": None, "lacks": None}])
        self.assertIn("\n   Files: ~/.config/quiet.conf there, unchanged since the step, lacks `quiet=22-07`; /nowhere/x.conf "
                      "not there\n", digest["text"])
        self.assertTrue(self.run_json("check", "--auto")["news"])
        self.assertFalse(self.run_json("check", "--auto")["news"], "nothing changed")
        conf.write_text("a=1\nquiet=22-07\n")  # pasted by hand, now
        self.assertTrue(self.run_json("check", "--auto")["news"], "a named file that changed is news")
        self.assertIn("\n   Files: ~/.config/quiet.conf there, changed since the step, holds `quiet=22-07`; ", (self.tmp / "read").read_text())
        self.assertEqual(json.loads(ticks.read_text()), {"version": 1, "ticks": {}}, "nothing ticks itself")

    def test_the_check_hands_the_digest_to_one_session_and_reads_its_answer_by_number(self):
        self.world()
        self.fake(self.said("Here is my answer.\n"
                            "3 done: main is green since\n"          # an alarm: never proposed for removal
                            "4. outdated - the merge came after it\n"  # a watch's notice: ticked, never dropped
                            "**5** shorter: \"Pick the export screen's name\"\n"
                            "- 6 done already: !12 merged\n"
                            "7 keep\n"
                            "7 done: shop-s3 closed\n"                # a second answer in other words
                            "1 shorter: Tick this one, please, as soon as you can.\n"  # no shorter than the step
                            "1 Not sure: maybe\n"
                            "99 done: no such step\n"
                            "2 tick it\n"
                            "2 keep and 5 more, as the facts show\n"  # a sentence that begins with a number: no answer
                            "Close: safe"))
        out = self.run_json("check")
        args = (self.tmp / "args").read_text().split("\0")[:-1]
        self.assertEqual(args[:13], ["-p", "--safe-mode", "--model", "sonnet", "--effort", "high", "--tools", "", "--strict-mcp-config",
                                     "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"])
        self.assertEqual(args[13], "--system-prompt")
        self.assertIn("<n> shorter: <a title of at most 60 characters>", args[14])
        self.assertEqual((self.tmp / "read").read_text().split("\n", 1)[1], self.run_json("digest")["text"].split("\n", 1)[1],
                         "it reads the digest's text (below its first line, which holds the minute)")
        self.assertEqual({k: out[k] for k in ("version", "isAgentsKnown", "count", "kept", "unanswered", "skipped", "error", "text")},
                         {"version": 1, "isAgentsKnown": True, "count": 7, "kept": [], "unanswered": [2], "skipped": [], "error": None,
                          "text": None})
        self.assertEqual(out["session"], {"model": "sonnet", "effort": "high", "id": "c0ffee", "costUsd": 0.03, "ms": 4200})
        self.assertEqual([(p["n"], p["key"], p["answer"], p["do"], p["title"], p["why"]) for p in out["proposals"]], [
            (1, TICK, "unsure", None, None, "maybe"),
            (3, ALARM, "unsure", None, None, "an alarm, answered done: main is green since"),
            (4, NOTICE, "outdated", "tick", None, "the merge came after it"),
            (5, LOOK, "shorter", "title", "Pick the export screen's name", None),
            (6, MERGE, "done", "tick", None, "!12 merged"),
            (7, START, "unsure", None, None, "answered keep, then done")])
        self.assertEqual([p["at"] for p in out["proposals"]][1:3], [1796652000000, 1796648400000])
        self.assertEqual(out["unread"], [{"line": "7 done: shop-s3 closed", "why": "again"},
                                         {"line": "1 shorter: Tick this one, please, as soon as you can.", "why": "title"},
                                         {"line": "99 done: no such step", "why": "number"},
                                         {"line": "2 tick it", "why": "word"},
                                         {"line": "2 keep and 5 more, as the facts show", "why": "word"}])
        self.assertEqual(json.loads((self.claude / "flowkit" / "board-ticks.json").read_text()),
                         {"version": 1, "ticks": {BY_HAND: True}}, "the check writes nothing")
        self.fake(self.said("**6 done.**\n**5 shorter:** Pick\x1bthe name\n"))
        self.assertEqual([(p["n"], p["do"], p["title"], p["why"]) for p in self.run_json("check")["proposals"]],
                         [(5, "title", "Pick the name", None), (6, "tick", None, None)], "bold wherever it closes is no part of a title or a why, and a control character reads as a space")

    def test_the_check_proposes_three_parts_for_a_step_that_has_none_which_apply_keeps(self):
        """A step whose text has no labels and that no check gave parts is `Parts: none yet.` in the digest; the session's
        `<n> parts: … | … | …` line is a proposal after its answer's, for apply as it is. A step with parts gets none, nor
        does a line of a watch, and the parts of a step answered done or outdated are passed over. A person line is who
        waits on a step."""
        self.world()
        notes = self.claude / "stories" / "notes.md"
        notes.write_text(notes.read_text() + "\n## notes-s3 · 2026-12-07 12:00\nNext: none\n\nFOR ME\n"
                         "1. Send Sam the question (message to Sam)\n   What happened: the copy stopped.\n   Why you: she answers you.\n"
                         "   What to do: paste it.\n")
        labelled = "notes|notes-s3|send sam the question (message to sam)"
        self.assertEqual(self.run_json("apply", "-", stdin=json.dumps([{"key": TICK, "do": "parts", "happened": "asked"}]))["results"][0]["result"],
                         "applied")
        self.fake(self.said(""))
        digest = self.run_json("digest")
        n = {s["key"]: s["n"] for s in digest["steps"]}
        parts = {s["key"]: s["parts"] and s["parts"]["by"] for s in digest["steps"]}
        self.assertEqual((parts[labelled], parts[TICK], parts[LATER], parts[MERGE]), ("notes-s3", "to-do-check", None, None))
        text = digest["text"]
        self.assertIn(f"\n{n[LATER]}. (from notes-s1, 2026-12-06 09:00) Start notes-s2 once shop-fix-1 has closed.\n   Parts: none yet.\n", text)
        self.assertIn(f"\n{n[TICK]}. (from notes-s1, 2026-12-06 09:00) Tick this one.\n\n", text, "a step with parts is asked for none")
        self.assertEqual(text.count("   Parts: none yet.\n"), len(n) - 4, "nor a line of a watch")
        self.fake(self.said(f"{n[LATER]} keep\n"
                            f"{n[LATER]} parts: notes-s1 left it for later | only you start a session | \"start notes-s2\"\n"
                            f"- **{n[MERGE]} parts:** !12 waits for green | a merge is yours\n"
                            f"{n[MERGE]} done: !12 merged\n"
                            f"{n[MERGE]} parts: again\n"                  # a second for a number
                            f"{n[TICK]} parts: x | y | z\n"               # the check gave it parts already
                            f"{n[labelled]} parts: x\n"                   # its labels stand
                            f"{n[LOOK]} parts:  |  | \n"                  # no word in any part
                            f"{n[START]} parts: a | b | c | d\n"          # more than three
                            f"{n[NOTICE]} parts: a | b | c\n"             # a line of a watch
                            f"{n[LOOK]} person: **Sam**\n"
                            f"{n[LOOK]} person: Alex\n"                   # a second
                            "99 parts: x\n"))
        out = self.run_json("check")
        self.assertIn("<n> parts: <what happened> | <why it needs the user> | <what to do>",
                      (self.tmp / "args").read_text().split("\0")[14])
        self.assertEqual([(p["n"], p["key"], p["answer"], p["do"], p["parts"]) for p in out["proposals"]], [
            (n[MERGE], MERGE, "done", "tick", None),  # its parts passed over: it is done
            (n[LATER], LATER, "parts", "parts", {"happened": "notes-s1 left it for later", "why": "only you start a session", "todo": "start notes-s2"})])
        self.assertEqual(out["people"], [{"n": n[LOOK], "key": LOOK, "story": "shop", "at": 1796644800000, "person": "Sam"}])
        self.assertEqual(out["kept"], [n[LATER]])
        self.assertEqual(sorted(out["unanswered"]), sorted(k for key, k in n.items() if key not in (LATER, MERGE)), "a parts line is no answer")
        self.assertEqual([(u["line"], u["why"]) for u in out["unread"]],
                         [(f"{n[MERGE]} parts: again", "again"), (f"{n[TICK]} parts: x | y | z", "parts"), (f"{n[labelled]} parts: x", "parts"),
                          (f"{n[LOOK]} parts:  |  |", "parts"), (f"{n[START]} parts: a | b | c | d", "parts"), (f"{n[NOTICE]} parts: a | b | c", "parts"),
                          (f"{n[LOOK]} person: Alex", "again"), ("99 parts: x", "number")])
        # apply takes a proposal's parts as they are, with its step's time
        (lp,) = [p for p in out["proposals"] if p["key"] == LATER]
        applied = self.run_json("apply", "-", stdin=json.dumps([{"key": lp["key"], "do": "parts", "at": lp["at"], **lp["parts"]}]))
        self.assertEqual(applied["results"][0]["result"], "applied")
        (step,) = [s for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["key"] == LATER]
        self.assertEqual(step["parts"], {"head": "Start notes-s2 once shop-fix-1 has closed.", **lp["parts"], "expect": None, "by": "to-do-check"})

    def test_a_check_that_fails_says_why_in_a_word_and_one_with_nothing_open_starts_no_session(self):
        self.world({"version": 1, "ticks": {k: True for k in (ALARM, NOTICE, LOOK, MERGE, START, TICK, LATER, BY_HAND)}})
        self.fake(self.said("1 keep"))
        out = self.run_json("check")
        self.assertEqual((out["count"], out["session"], out["error"], out["proposals"]), (0, None, None, []))
        self.assertFalse((self.tmp / "args").exists(), "nothing open: no session")
        self.world()
        for answer, code, stderr, word in ((self.said("I cannot help with that."), 0, "", "answer"),
                                           (self.said("Invalid API key", is_error=True), 1, "", "failed"),
                                           ("not json", 0, "", "answer"),
                                           ("", 1, "error: unknown option '--safe-mode'", "old")):
            self.fake(answer, code, stderr)
            out = self.run_json("check", code=1)
            self.assertEqual((out["error"], out["proposals"], out["kept"]), (word, [], []), answer)
            self.assertTrue(out["text"], answer)
        self.assertEqual((out["count"], out["session"]["model"]), (7, "sonnet"))
        (self.tmp / "bin" / "claude").unlink()
        # npm installs a claude beside node (CI does): the runtime alone, in a folder of its own
        alone = self.tmp / "runtime"
        alone.mkdir()
        for name in ("bun", "node"):
            if (Path(runtime()) / name).exists():
                (alone / name).symlink_to(Path(runtime()) / name)
        self.env["PATH"] = f"{self.tmp / 'bin'}:{alone}:/usr/bin:/bin"
        # the command looks in two folders beside PATH too: with a claude there, this case would start it
        if not shutil.which("claude", path=f"{self.env['PATH']}:/opt/homebrew/bin:/usr/local/bin"):
            out = self.run_json("check", code=1)
            self.assertEqual((out["error"], out["session"]), ("claude", None))
        (self.claude / "flowkit" / "board-ticks.json").write_text('{"version": 2, "ticks": []}')
        self.assertEqual(self.run_json("check", code=1)["error"], "ticks")
        out = self.board("digest")
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        for args, stdin in ((["check", "no bars"], None), (["digest", "-"], "[]"), (["digest", "-"], "{}"), (["check", KEY, "-"], None)):
            out = self.board(*args, stdin=stdin)
            self.assertEqual((out.returncode, out.stdout), (2, ""), args)

    def test_the_automatic_run_checks_when_something_changed_and_keeps_what_it_said_in_its_file(self):
        """`check --auto`: a look, and a check of every open step when the digest holds a fact its last run that
        answered was not given; its file is the README's table, written whole; the snapshot reads it."""
        shop_s1 = 1796637600000  # shop-s1's close, 10:00 UTC
        self.world({"version": 1, "ticks": {BY_HAND: True}, "unticked": {START: shop_s1 + 60_000}})
        n = {s["key"]: s["n"] for s in self.run_json("digest")["steps"]}
        self.fake(self.said(f"{n[MERGE]} done: !12 merged\n{n[ALARM]} keep\n{n[NOTICE]} keep\n"
                            f"{n[LOOK]} shorter: Pick a name\n{n[LOOK]} person: Sam\n"     # no titles: a shorter is keep
                            f"{n[START]} outdated: shop-s3 closed\n"                       # unticked after its at: keep
                            f"{n[LATER]} keep\n{n[LATER]} parts: notes-s1 left it | you start it | start notes-s2\n"
                            f"{n[TICK]} unsure: no word of it\nabout notes: Keep the notes in one place\n"))
        out = self.run_json("check", "--auto")
        args = (self.tmp / "args").read_text().split("\0")[:-1]
        self.assertEqual((args[13], "<n> shorter:" in args[14], "<n> person: <their name>" in args[14]), ("--system-prompt", False, True))
        self.assertEqual({k: out[k] for k in ("news", "count", "kept", "unanswered", "error")},
                         {"news": True, "count": 7, "kept": sorted([n[ALARM], n[NOTICE], n[LOOK], n[START], n[LATER]]), "unanswered": [], "error": None})
        self.assertEqual([(p["key"], p["answer"]) for p in out["proposals"]], sorted(
            [(MERGE, "done"), (LATER, "parts"), (TICK, "unsure")], key=lambda p: n[p[0]]))
        self.assertEqual(out["people"], [{"n": n[LOOK], "key": LOOK, "story": "shop", "at": shop_s1 + 7_200_000, "person": "Sam"}])
        path = self.claude / "flowkit" / "board-check.json"
        store = json.loads(path.read_text())
        self.assertEqual(list(store), ["version", "at", "state", "error", "text", "next", "session", "checking", "facts", "steps", "stories"])
        self.assertEqual({k: store[k] for k in ("version", "at", "state", "error", "text", "next", "checking")},
                         {"version": 1, "at": out["at"], "state": "done", "error": None, "text": None, "next": out["at"] + 15 * 60_000, "checking": None})
        self.assertEqual(store["session"], {"model": "sonnet", "effort": "high", "id": "c0ffee", "costUsd": 0.03, "ms": 4200})
        entry = lambda key, answer, why=None, parts=None, person=None: {
            "answer": answer, "why": why, "at": next(s["at"] for s in out_steps if s["key"] == key), "parts": parts, "person": person, "checkedAt": out["at"]}
        out_steps = self.run_json("digest")["steps"]
        self.assertEqual(store["steps"], {
            MERGE: entry(MERGE, "done", "!12 merged"), ALARM: entry(ALARM, "keep"), NOTICE: entry(NOTICE, "keep"),
            LOOK: entry(LOOK, "keep", person="Sam"), START: entry(START, "keep"),
            LATER: entry(LATER, "keep", parts={"happened": "notes-s1 left it", "why": "you start it", "todo": "start notes-s2"}),
            TICK: entry(TICK, "unsure", "no word of it")})
        self.assertEqual(store["stories"], {"notes": {"text": "Keep the notes in one place", "at": out["at"]}})
        sha = lambda fact: hashlib.sha1(fact.encode()).hexdigest()[:12]
        self.assertTrue({sha(f"step|{MERGE}|{shop_s1}"), sha(f"req|{MERGE}|{MR}/12|merged"), sha(f"ses|{START}|shop-s3|closed"),
                         sha(f"ses|{LATER}|shop-fix-1|live"), sha(f"ses|{LATER}|notes-s2|pending"), sha("sec|shop|shop-s3|1796659200000"),
                         sha("sec|notes|notes-s1|1796547600000")} <= set(store["facts"]), store["facts"])
        self.assertFalse((self.claude / "flowkit" / "board-check.lock").exists(), "the lock goes with the run")
        snap = self.snapshot("--agents", "-", agents=[])
        self.assertEqual(snap["todoCheck"], {k: store[k] for k in ("at", "state", "error", "text", "next")})
        checked = {s["key"]: s["checked"] for st in snap["stories"] for s in st["steps"]}
        self.assertEqual((checked[MERGE]["answer"], checked[LOOK]["person"]), ("done", "Sam"))
        self.assertEqual([st["aboutProposed"] for st in snap["stories"] if st["story"] == "notes"], [store["stories"]["notes"]])

        # nothing changed: a look, no session; only `at` and `next` move
        (self.tmp / "args").unlink()
        again = self.run_json("check", "--auto")
        self.assertEqual({k: again[k] for k in ("news", "count", "session", "proposals", "kept", "people", "skipped")},
                         {"news": False, "count": 0, "session": None, "proposals": [], "kept": [], "people": [], "skipped": []})
        self.assertFalse((self.tmp / "args").exists(), "no session")
        looked = json.loads(path.read_text())
        self.assertEqual({**looked, "at": store["at"], "next": store["next"]}, store)
        self.assertEqual(looked["next"], looked["at"] + 15 * 60_000)

        # a newer section: a run, whose session answers two steps; the rest keep their entries and of their facts those
        # the run before had, so a fact of theirs that changed is news to the next look (notes-s2 is no longer the start
        # notes' last close leaves to you), and one that did not is none
        notes = self.claude / "stories" / "notes.md"
        notes.write_text(notes.read_text() + "\n## notes-s3 · 2026-12-08 09:00\nNext: none\n")
        n = {s["key"]: s["n"] for s in self.run_json("digest")["steps"]}  # notes changed last: numbered first now
        self.fake(self.said(f"{n[MERGE]} done: merged at 14:00\n{n[TICK]} done: ticked by hand\n"))
        self.run_json("check", "--auto")
        third = json.loads(path.read_text())
        self.assertEqual((third["steps"][MERGE]["why"], third["steps"][TICK]["answer"], third["steps"][LATER], third["stories"]),
                         ("merged at 14:00", "done", store["steps"][LATER], {}))
        self.assertTrue({sha("sec|notes|notes-s3|1796720400000"), sha(f"step|{LATER}|1796547600000")} <= set(third["facts"]))
        self.assertNotIn(sha(f"ses|{LATER}|notes-s2|named"), third["facts"])
        self.fake(self.said(f"{n[LATER]} keep\n"))
        self.assertTrue(self.run_json("check", "--auto")["news"], "a changed fact of a step left unanswered")
        (self.tmp / "args").unlink()
        self.assertFalse(self.run_json("check", "--auto")["news"], "a step left unanswered is no news while its facts stand")

        # a failure: `failed`, why, and an hour; what the last run that answered kept stays
        notes.write_text(notes.read_text() + "\nFOR ME\n1. Say which goes first.\n")
        self.fake(self.said("Invalid API key", is_error=True), 1)
        before = json.loads(path.read_text())
        failed = self.run_json("check", "--auto", code=1)
        self.assertEqual((failed["news"], failed["error"]), (True, "failed"))
        after = json.loads(path.read_text())
        self.assertEqual({k: after[k] for k in ("state", "error", "text")}, {"state": "failed", "error": "failed", "text": failed["text"]})
        self.assertAlmostEqual(after["next"], time.time() * 1000 + 3_600_000, delta=60_000)
        self.assertEqual({k: after[k] for k in ("at", "facts", "steps", "stories", "session", "checking")},
                         {k: before[k] for k in ("at", "facts", "steps", "stories", "session", "checking")})
        for word in ("--auto x", "--auto -"):
            self.assertEqual(self.board("check", *word.split()).returncode, 2, word)

    def test_one_automatic_run_at_a_time_and_its_file_says_checking_for_ten_minutes(self):
        self.world()
        self.fake(self.said("1 keep"))
        lock = self.claude / "flowkit" / "board-check.lock"
        now = int(time.time() * 1000)
        lock.write_text(json.dumps({"pid": os.getpid(), "at": now}))
        out = self.board("check", "--auto")
        self.assertEqual((out.returncode, out.stdout), (3, ""), "held by a run that lives")
        self.assertFalse((self.tmp / "args").exists())
        self.assertFalse((self.claude / "flowkit" / "board-check.json").exists(), "it wrote nothing")
        for held in ({"pid": gone(), "at": now}, {"pid": os.getpid(), "at": now - 11 * 60_000}, {"pid": os.getpid(), "at": now},):
            if held["at"] == now and held["pid"] == os.getpid():  # from before the boot
                self.env["FLOWKIT_CAPACITY_BOOT"] = str(now // 1000 + 1)
            lock.write_text(json.dumps(held))
            self.run_json("check", "--auto")
            self.assertFalse(lock.exists(), held)
        self.env.pop("FLOWKIT_CAPACITY_BOOT")
        path = self.claude / "flowkit" / "board-check.json"
        store = json.loads(path.read_text())
        for began, state in ((now, "checking"), (now - 11 * 60_000, "done")):
            path.write_text(json.dumps({**store, "checking": {"pid": os.getpid(), "at": began}}))
            self.assertEqual(self.snapshot("--agents", "-", agents=[])["todoCheck"]["state"], state, began)

    def test_ask_hands_one_step_with_its_file_and_the_files_it_names_to_one_session(self):
        """`flowkit-board ask <key>`: the step with what is known of it, its story's file from the section that listed it,
        the files in the stories folder its text names, what was said before, and the question; it prints the answer."""
        self.world()
        stories = self.claude / "stories"
        (stories / "shop.reply.md").write_text("Dear Sam, the export is ready.\n")
        (stories / "notes.reply.md").write_text("n" * 25_000)
        (self.tmp / "outside.md").write_text("not for the session\n")
        shop = stories / "shop.md"
        shop.write_text(shop.read_text() + "\n## shop-s4 (re-pointed) · 2026-12-07 17:00\nNext: none\n\nFOR ME\n"
                        f"1. Send {stories}/shop.reply.md and $CLAUDE_CONFIG_DIR/stories/notes.reply.md, not {self.tmp}/outside.md "
                        f"nor {stories}/../outside.md, once shop-fix-1 is done.\n")
        (key,) = [s["key"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["text"].startswith("Send ")]
        (self.tmp / "said.md").write_text("Q: Who is Sam?\nA: The designer.\n" + "x" * 30_000 + "\nQ: Is it ready?\nA: Yes.\n")
        self.fake(self.said("**Send it.** shop-fix-1 is still at work.\n"))
        out = self.run_json("ask", key, "--question", "Is it sent?", "--before", str(self.tmp / "said.md"))
        self.assertRegex(out["id"], r"^[0-9a-f]{8}$")
        self.assertEqual(out, {"version": 1, "at": out["at"], "key": key, "id": out["id"], "answer": "**Send it.** shop-fix-1 is still at work.",
                               "session": {"model": "sonnet", "effort": "high", "id": "c0ffee", "costUsd": 0.03, "ms": 4200},
                               "error": None, "text": None})
        args = (self.tmp / "args").read_text().split("\0")[:-1]
        self.assertEqual(args[:13], ["-p", "--safe-mode", "--model", "sonnet", "--effort", "high", "--tools", "", "--strict-mcp-config",
                                     "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"])
        self.assertEqual((args[13], "one step of a To do list" in args[14]), ("--system-prompt", True))
        read = (self.tmp / "read").read_text()
        self.assertIn(f"\nStep: Send {stories}/shop.reply.md and", read)
        self.assertIn("\nIts task: shop. Its goal: none yet.\nFrom: shop-s4, a close, 2026-12-07 17:00. It is open on the To do list.\n"
                      "Sessions: shop-fix-1 working 2026-12-07 12:53\n", read)
        story = read.split("Its task's file, from the section that listed it to the end:\n<<<\n", 1)[1].split("\n>>>", 1)[0]
        self.assertTrue(story.startswith("## shop-s4 (re-pointed) · 2026-12-07 17:00\n") and story.endswith("once shop-fix-1 is done."), story)
        self.assertIn(f"The file {stories}/shop.reply.md:\n<<<\nDear Sam, the export is ready.\n>>>", read)
        self.assertIn(f"The file $CLAUDE_CONFIG_DIR/stories/notes.reply.md:\n<<<\n{'n' * 20_000}\n\n[its last 5000 characters left out]\n>>>", read)
        self.assertNotIn("not for the session", read)
        before = read.split("Asked and answered about it before:\n<<<\n", 1)[1].split("\n>>>", 1)[0]
        self.assertTrue(before.startswith("[its first") and before.endswith("Q: Is it ready?\nA: Yes.") and "Who is Sam" not in before, before[:80])
        self.assertTrue(read.endswith("\nQuestion: Is it sent?\n"))
        # what was asked and answered is a question of its task, about that step, from then on
        rows = [json.loads(line) for line in (stories / "shop.thread.jsonl").read_text().splitlines()]
        step = next(s["id"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["key"] == key)
        who = {"id": out["id"], "name": "sonnet", "session": "c0ffee"}
        self.assertEqual([{k: v for k, v in r.items() if k != "filed"} for r in rows], [
            {"kind": "question", **who, "at": out["at"], "text": "Is it sent?", "steps": [step], "via": "ask", "by": None},
            {"kind": "reply", **who, "at": rows[0]["filed"], "text": "**Send it.** shop-fix-1 is still at work."}])
        self.assertRegex(shop.read_text(), rf"is done\.\n> question {out['id']} · \d{{4}}-\d\d-\d\d \d\d:\d\d\n$")
        (question,) = [e for e in self.run_json("thread", "shop", "--json")["events"] if e["kind"] == "question"]
        self.assertEqual((question["steps"], question["replies"][0]["text"]), ([step], "**Send it.** shop-fix-1 is still at work."))
        # a ticked step too, and the question by default
        self.run_json("ask", BY_HAND)
        read = (self.tmp / "read").read_text()
        self.assertIn("It is ticked on the To do list.", read)
        self.assertTrue(read.endswith("\nQuestion: What is this step about, and what should I do about it?\n"))
        self.assertNotIn("Asked and answered about it before", read)
        # no such step: no session, and nothing is kept
        kept = {p.name: p.read_bytes() for p in stories.iterdir()}
        self.addCleanup(lambda: self.assertEqual({p.name: p.read_bytes() for p in stories.iterdir()}, kept, "an ask that failed is kept nowhere"))
        (self.tmp / "args").unlink()
        out = self.run_json("ask", "shop|shop-s9|no such step.", code=1)
        self.assertEqual((out["error"], out["session"], out["answer"], bool(out["text"])), ("gone", None, None, True))
        self.assertFalse((self.tmp / "args").exists())
        # nothing said, and a session that takes too long
        self.fake(self.said("  \n"))
        self.assertEqual(self.run_json("ask", key, code=1)["error"], "answer")
        self.stub(f'if [ "$1" = agents ]; then cat "{self.tmp}/agents.json"; exit 0; fi\nexec sleep 30')
        self.env["FLOWKIT_SESSION_MS"] = "500"
        out = self.run_json("ask", key, code=1)
        self.assertEqual((out["error"], out["answer"], out["session"]["model"]), ("timeout", None, "sonnet"))
        for wrong in (["ask"], ["ask", "no key"], ["ask", key, "--question"], ["ask", key, "--before", str(self.tmp / "none.md")],
                      ["ask", key, "--question", "a", "--question", "b"], ["ask", key, "more"]):
            out = self.board(*wrong)
            self.assertEqual((out.returncode, out.stdout), (2, ""), wrong)

    def test_apply_makes_each_change_and_reports_each_step_it_no_longer_finds(self):
        self.world()
        self.fake(self.said(""))
        ticks = self.claude / "flowkit" / "board-ticks.json"
        at = {s["key"]: s["at"] for s in self.run_json("digest")["steps"]}

        def results(changes):
            out = self.run_json("apply", "-", stdin=json.dumps(changes))
            self.assertEqual(out["file"], json.loads(ticks.read_text()), "it prints the file as it is after")
            return [(r["result"], r["why"]) for r in out["results"]]

        def steps():
            return {s["key"]: (s["ticked"], s["dropped"], s["title"]) for st in self.snapshot("--agents", "-", agents=[])["stories"]
                    for s in st["steps"]}

        # the step as the check saw it changes meanwhile: reworded, or listed again under the same name
        story = self.claude / "stories" / "notes.md"
        story.write_text(story.read_text().replace("2. Start notes-s2", "2. Now start notes-s2") +
                         "\n## notes-s1 · 2026-12-06 11:00\nNext: none\n\nFOR ME\n1. Tick this one.\n")
        self.assertEqual(results([{"key": TICK, "do": "tick", "at": at[TICK]},
                                  {"key": LATER, "do": "drop", "at": at[LATER]},
                                  {"key": MERGE, "do": "tick", "at": at[MERGE]},
                                  {"key": LOOK, "do": "drop"},
                                  {"key": START, "do": "title", "title": "  Start shop-s3  "},
                                  {"key": NOTICE, "do": "drop"},
                                  {"key": ALARM, "do": "title", "title": "red after the merge: main's pipeline failed, twice."},
                                  {"key": ALARM, "do": "title", "title": "main is red\x1b[2J"},
                                  {"key": BY_HAND, "do": "tick"},
                                  {"key": BY_HAND, "do": "untitle"}]),
                         [("gone", "again"), ("gone", None), ("applied", None), ("applied", None), ("applied", None),
                          ("refused", "watch"), ("refused", "title"), ("refused", "title"), ("already", None), ("already", None)])
        file = json.loads(ticks.read_text())
        self.assertEqual(file["drops"], {LOOK: file["at"][LOOK]})
        self.assertEqual(file["titles"][START]["title"], "Start shop-s3")
        self.assertEqual({k: steps()[k] for k in (MERGE, LOOK, START, TICK)},
                         {MERGE: (True, False, None), LOOK: (True, True, None), START: (False, False, "Start shop-s3"),
                          TICK: (False, False, None)})
        # the way back, and a list of it alone reads no story file
        (self.claude / "stories").chmod(0)
        self.addCleanup((self.claude / "stories").chmod, 0o755)
        self.assertEqual(results([{"key": LOOK, "do": "untick"}, {"key": START, "do": "untitle"}, {"key": START, "do": "untitle"}]),
                         [("applied", None), ("applied", None), ("already", None)])
        self.assertEqual(json.loads(ticks.read_text())["drops"], {})
        out = self.board("apply", "-", stdin=json.dumps([{"key": MERGE, "do": "untick"}, {"key": LOOK, "do": "tick"}]))
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        self.assertIn("stories cannot be read: nothing is applied", out.stderr)
        (self.claude / "stories").chmod(0o755)
        self.assertEqual({k: steps()[k] for k in (MERGE, LOOK, START)},
                         {MERGE: (True, False, None), LOOK: (False, False, None), START: (False, False, None)})
        # several changes to one key: a tick after an untick is a new tick, and a drop marks that one
        self.assertEqual(results([{"key": BY_HAND, "do": "untick"}, {"key": BY_HAND, "do": "drop"},
                                  {"key": LOOK, "do": "drop"}, {"key": LOOK, "do": "untick"}, {"key": LOOK, "do": "tick"}]),
                         [("applied", None)] * 5)
        file = json.loads(ticks.read_text())
        self.assertEqual((file["drops"], sorted(file["ticks"])), ({BY_HAND: file["at"][BY_HAND]}, sorted([BY_HAND, LOOK, MERGE])))
        before = ticks.read_text()
        for stdin in ("", "[]", "{}", json.dumps([{"key": MERGE, "do": "stay"}]), json.dumps([{"key": MERGE}]),
                      json.dumps([{"key": "no bars", "do": "tick"}]), json.dumps([{"key": MERGE, "do": "title"}]),
                      json.dumps([{"key": MERGE, "do": "tick", "at": "today"}])):
            out = self.board("apply", "-", stdin=stdin)
            self.assertEqual((out.returncode, out.stdout), (2, ""), stdin)
        self.assertEqual(self.board("apply").returncode, 2)
        self.assertEqual(ticks.read_text(), before, "a wrong call writes nothing")

    def dropping(self):
        """A task of two chains, and the calls of a session of the first, shop-s2: it has no close yet, and shop-s1's names it.
        shop-s1's other start is a watch, whose red began shop-fix-12; other-s1 begins the second chain."""
        parts = "\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d."
        story = self.claude / "stories" / "shop.md"
        story.parent.mkdir(parents=True)
        story.write_text(
            "> launched shop-s1 · 2026-12-01 09:00 · by shop-coord (0c0c0c0c-0000-4000-8000-000000000001)\n"
            "## shop-s1 · 2026-12-01 10:00\nNext: started shop-s2\n"
            "Next: watching shop!12 (https://gitlab.com/g/p/-/merge_requests/12)\n\nFOR ME\n1. Pick the label.\n2. Read the notes.\n"
            "3. Say which page is first.\n\n## shop!12 · 2026-12-01 10:30\nWatch: pipeline red 10:30 · sha abc1234 · 9 min · "
            "https://gitlab.com/g/p/-/merge_requests/12\nNext: started shop-fix-12\n\n## shop-fix-12 · 2026-12-01 11:00\nNext: none\n\nFOR ME\n"
            f"1. Push main.\n2. Approve the plan.{parts}\n   Starts: shop-s3\n\n"
            "> launched other-s1 · 2026-12-01 11:30 · by shop-coord (0c0c0c0c-0000-4000-8000-000000000001)\n"
            "## other-s1 · 2026-12-01 12:00\nNext: none\n\nFOR ME\n1. Send Sam the text.\n2. Try the page on a phone.\n")
        live = self.claude / "sessions" / f"{os.getpid()}.json"
        live.parent.mkdir(parents=True)
        me = "0c0c0c0c-0000-4000-8000-000000000002"
        live.write_text(json.dumps({"sessionId": me, "name": "shop-s2", "pid": os.getpid()}))
        self.env["CLAUDECODE"] = "1"

        def drop(key, **more):
            out = self.board("apply", "-", stdin=json.dumps([{"key": key, "do": "drop", **more}]))
            self.assertEqual((out.returncode, out.stderr), (0, ""), more)
            (result,) = json.loads(out.stdout)["results"]
            return result["result"], result["why"]

        def step(key):
            return next(s for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["key"] == key)

        return story, live, me, drop, step

    def test_a_session_drops_its_own_chain_s_steps_with_a_reason_and_another_s_on_the_user_s_word_alone(self):
        """Its own chain: what its story's `Next:` lines join to it, a watch and its fix slice too, not who launched it.
        The user's word: a line of theirs to it in the last five minutes, or a hand-over of theirs to it that it names."""
        _, live, me, drop, step = self.dropping()
        BoardCommand.save(self, {"name": "shop-s3", "story": "shop", "at": 1796119200})
        label, notes, page, push, plan = ("shop|shop-s1|pick the label.", "shop|shop-s1|read the notes.", "shop|shop-s1|say which page is first.",
                                          "shop|shop-fix-12|push main.", "shop|shop-fix-12|approve the plan.")
        send, phone = "shop|other-s1|send sam the text.", "shop|other-s1|try the page on a phone."
        self.assertEqual(drop(label), ("refused", "why"), "a session says why")
        self.assertEqual(drop(label, why=" \n "), ("refused", "why"))
        self.assertEqual(drop(label, why="The letter\nsays it.", by="shop-s9"), ("applied", None))
        self.assertEqual((step(label)["dropped"], step(label)["drop"]),
                         (True, {"at": step(label)["tickedAt"], "by": "shop-s2", "why": "The letter says it.", "with": None}), "by is flowkit's own, not the change's")
        self.assertEqual(drop(label), ("already", None))
        self.assertEqual(drop(push, why="shop!12 merged with it."), ("applied", None), "through the watch and its fix slice")
        self.assertEqual(drop(send, why="Sam knows."), ("refused", "chain"))
        # a step that holds a saved session: neither its own chain nor the user's word takes it off
        marks, lines = self.claude / "flowkit" / "context" / f"{me}.json", self.claude / "flowkit" / "handovers.jsonl"
        marks.parent.mkdir()
        typed = lambda ago: marks.write_text(json.dumps({"prompted": True, "typed": time.time() - ago}))
        typed(1)
        self.assertEqual(drop(plan, why="No plan is needed."), ("refused", "starts"))
        typed(301)
        self.assertEqual(drop(send, why="Sam knows."), ("refused", "chain"), "five minutes are over")
        # `own` where the mark has it: a line another session typed there stamps `typed` alone
        for own in (0, time.time() - 301):
            marks.write_text(json.dumps({"prompted": True, "typed": time.time() - 1, "own": own}))
            self.assertEqual(drop(send, why="Sam knows."), ("refused", "chain"), own)
        typed(290)
        self.assertEqual(drop(send, why="You said that Sam knows."), ("applied", None), "a session from before `own`")
        marks.unlink()
        handed = lambda hid, to, **more: json.dumps({"id": hid, "at": 1796120000000, "session": to, "name": None, "workspace": "default", "text": "a", **more}) + "\n"
        lines.write_text("no json\n" + handed("a1a1a1a1", me) + handed("b2b2b2b2", me, by="shop-night") + handed("c3c3c3c3", "0c0c0c0c-0000-4000-8000-000000000009"))
        for hid, why in (("b2b2b2b2", "one that another session handed on"), ("c3c3c3c3", "one to another session"), ("d4d4d4d4", "none")):
            self.assertEqual(drop(phone, why="Tried.", handover=hid), ("refused", "chain"), why)
        self.assertEqual(drop(phone, why="Tried.", handover="a1a1a1a1"), ("applied", None))
        # a session that no process above names, and one with no name, have no chain; the user's word still counts for the latter
        self.assertEqual(json.loads(live.read_text())["name"], "shop-s2")
        live.write_text(json.dumps({"sessionId": me, "pid": os.getpid()}))
        self.assertEqual(drop(notes, why="Read."), ("refused", "chain"))
        self.assertEqual((drop(notes, why="Read.", handover="a1a1a1a1"), step(notes)["drop"]["by"]), (("applied", None), "a session"))
        live.unlink()
        self.assertEqual(drop(page, why="The first.", handover="a1a1a1a1"), ("refused", "chain"))
        # the user's own is refused for none of it
        del self.env["CLAUDECODE"]
        self.assertEqual([drop(page), drop(plan)], [("applied", None)] * 2)
        self.assertEqual([step(key)["drop"] for key in (page, plan)], [{"at": step(key)["tickedAt"], "by": None, "why": None, "with": None} for key in (page, plan)])
        file = json.loads((self.claude / "flowkit" / "board-ticks.json").read_text())
        self.assertEqual({key: (note["by"], note.get("handover")) for key, note in file["dropNotes"].items()},
                         {label: ("shop-s2", None), push: ("shop-s2", None), send: ("shop-s2", None), phone: ("shop-s2", "a1a1a1a1"),
                          notes: ("a session", "a1a1a1a1")}, "one of the user's own with nothing said has no note")
        for wrong in ({"why": 7}, {"by": ["x"]}, {"handover": "a1"}, {"handover": 7}):
            self.assertEqual(self.board("apply", "-", stdin=json.dumps([{"key": label, "do": "drop", **wrong}])).returncode, 2, wrong)

    def test_a_step_that_takes_a_dropped_one_s_place_is_kept_with_the_drop_and_may_hold_its_start(self):
        """`with`: the id of the step in the dropped one's place, in the ticks' file, the export and the thread; a step that holds a
        saved session passes where the one in its place, open, holds the same one."""
        story, _, _, drop, step = self.dropping()
        BoardCommand.save(self, {"name": "shop-s3", "story": "shop", "at": 1796119200})
        label, plan, ticks = "shop|shop-s1|pick the label.", "shop|shop-fix-12|approve the plan.", self.claude / "flowkit" / "board-ticks.json"
        parts = "\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d."
        new = f"\n## shop-s2 · 2026-12-01 14:00\nNext: none\n\nFOR ME\n1. Pick the new label.{parts}\n2. Approve the new plan.{parts}\n   Starts: shop-s3\n"
        dry = lambda **more: json.loads(self.board("apply", "--dry-run", "-", stdin=json.dumps([{"key": plan, "do": "drop", "why": "It changed.", **more}])).stdout)
        took = "0123456789"
        self.assertEqual([dry(**{"with": took, **more})["results"][0]["why"] for more in ({}, {"starts": "shop-s4"}, {"starts": "shop-s3"})], ["starts", "starts", None],
                         "a dry run is told what the step will hold: it is not written yet")
        listed = next(s["id"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["key"] == label)
        self.assertIsNone(dry(**{"with": listed, "starts": "shop-s3"})["results"][0]["why"], "nor is an older listing of its words the step")
        self.assertEqual(drop(plan, why="It changed.", **{"with": took, "starts": "shop-s3"}), ("refused", "starts"), "a drop that counts reads the file")
        self.assertFalse(ticks.exists() or (self.claude / "flowkit" / "board-ticks.json.lock").exists(), "a dry run writes nothing")
        story.write_text(story.read_text() + new)
        ids = {s["text"].split(".")[0]: s["id"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"]}
        self.assertEqual(drop(plan, why="It changed.", **{"with": ids["Pick the new label"]}), ("refused", "starts"), "that one holds no start")
        self.assertEqual((drop(plan, why="It changed.", **{"with": ids["Approve the new plan"]}), drop(label, why="So did this.", **{"with": ids["Pick the new label"]})),
                         (("applied", None), ("applied", None)))
        self.assertEqual(step(label)["drop"]["with"], {"id": ids["Pick the new label"], "text": "Pick the new label."})
        self.assertEqual([(r["id"], r["text"], r["parts"]) for r in step("shop|shop-s2|pick the new label.")["replaces"]], [(ids["Pick the label"], "Pick the label.", None)])
        events = json.loads(self.board("thread", "shop", "--json").stdout)["events"]
        self.assertEqual([(e["text"], e["with"]) for e in events if e.get("what") == "dropped"],
                         [("Approve the plan.", {"id": ids["Approve the new plan"], "text": "Approve the new plan."}),
                          ("Pick the label.", {"id": ids["Pick the new label"], "text": "Pick the new label."})])
        self.assertEqual(self.board("untick", label).returncode, 0)
        self.assertEqual(step("shop|shop-s2|pick the new label.")["replaces"], [], "put back: nothing took its place")
        del self.env["CLAUDECODE"]
        self.assertEqual((drop(label, **{"with": took}), step(label)["drop"]["with"]), (("applied", None), {"id": took, "text": None}), "the user's own, with nothing said; no list has that step")
        for wrong in ({"with": 7}, {"with": "#0123456789"}, {"with": "012345678g"}, {"starts": 7}):
            self.assertEqual(self.board("apply", "-", stdin=json.dumps([{"key": label, "do": "drop", **wrong}])).returncode, 2, wrong)

    def test_a_step_the_user_put_back_or_kept_is_no_session_s_to_drop_but_on_their_word(self):
        """`kept`: the user's own Put Back, or Keep, until the to-do's tick, by the step's id, so that a final report's copy has it
        too; an untick by a session, or by flowkit itself after a Done that came to nothing, is none."""
        story, live, me, drop, _ = self.dropping()
        label, notes, page = "shop|shop-s1|pick the label.", "shop|shop-s1|read the notes.", "shop|shop-s1|say which page is first."
        kept = lambda: json.loads((self.claude / "flowkit" / "board-ticks.json").read_text()).get("putBack")

        def as_user(*args, by=None, stdin=None):
            env = {k: v for k, v in self.env.items() if k != "CLAUDECODE"} | ({"FLOWKIT_BOARD_BY": by} if by else {})
            out = subprocess.run([str(BOARD), *args], input=stdin, capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(drop(label, why="a"), ("applied", None))
        self.board("untick", label)
        self.assertIsNone(kept(), "a session's own untick")
        self.assertEqual(drop(label, why="a"), ("applied", None))
        as_user("untick", label, by="flowkit")
        self.assertIsNone(kept(), "flowkit's own")
        self.assertEqual(drop(label, why="a"), ("applied", None))
        as_user("untick", label)
        self.assertEqual(len(kept()), 1)
        self.assertEqual((drop(label, why="a"), drop(notes, why="Read.")), (("refused", "kept"), ("applied", None)))
        as_user("apply", "-", stdin=json.dumps([{"key": page, "do": "keep"}, {"key": notes, "do": "untick"}]))
        self.assertEqual((drop(page, why="a"), drop(notes, why="a"), len(kept())), (("refused", "kept"), ("refused", "kept"), 3))
        marked = {s["text"] for s in json.loads(self.board("thread", "shop", "--brief", "--json").stdout)["steps"] if s["kept"]}
        self.assertEqual(marked, {"Pick the label.", "Read the notes.", "Say which page is first."}, "and the brief says which")
        story.write_text(story.read_text() + "\n## Final report · 2026-12-01 13:00\nDONE\n- it\n\nFOR ME\n1. Pick the label.\n")
        copy = "shop|Final report|pick the label."
        self.assertEqual(drop(copy, why="a"), ("refused", "kept"), "the report's copy is the same to-do")
        marks = self.claude / "flowkit" / "context" / f"{me}.json"
        marks.parent.mkdir()
        marks.write_text(json.dumps({"prompted": True, "typed": time.time() - 1, "own": time.time() - 1}))
        self.assertEqual(drop(copy, why="You said so."), ("applied", None), "on the user's word")
        marks.unlink()
        # its tick ends it, and the next write takes it out; the same words asked again are another to-do
        as_user("tick", "shop|shop-s1|say which page is first.")
        self.assertEqual(len(kept()), 2, "the two ticked since are out")
        story.write_text(story.read_text() + "\n## shop-s2 · 2026-12-01 14:00\nNext: none\n\nFOR ME\n1. Pick the label.\n")
        self.assertEqual(drop("shop|shop-s2|pick the label.", why="a"), ("applied", None))
        self.assertEqual(len(kept()), 1)
        # what a session closed under another name is its own chain's too, by the section's `Session:` line; a coordinator's is not
        story.write_text(story.read_text() + f"\n## shop-older · 2026-12-01 15:00\nSession: {me} · Repo: /w\nNext: started shop-later\n\nFOR ME\n1. Sweep.\n"
                         "\n## shop-later · 2026-12-01 16:00\nNext: none\n\nFOR ME\n1. Mop.\n2. Dust.\n")
        self.assertEqual((drop("shop|shop-older|sweep.", why="a"), drop("shop|shop-later|mop.", why="a")), (("applied", None),) * 2)
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps({"sessions": {me: {"role": "coordinator", "story": "", "pid": 1}}, "places": {}}))
        self.assertEqual(drop("shop|shop-later|dust.", why="a"), ("refused", "chain"))

    def test_after_sets_what_an_open_step_waits_for_and_says_why_not(self):
        story, live, me, _, step = self.dropping()
        (story.parent / "docs.md").write_text("## docs-s1 · 2026-12-01 09:00\nNext: none\nFOR ME\n1. Check the page.\n")
        ids = {s["text"].split(".")[0].split(" What ")[0]: s["id"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"]}
        ticks, label, notes, push, send, docs = (self.claude / "flowkit" / "board-ticks.json", *(ids[n] for n in (
            "Pick the label", "Read the notes", "Push main", "Send Sam the text", "Check the page")))
        mr = "https://gitlab.com/g/p/-/merge_requests/12"

        def after(*args, code=0):
            out = self.board("after", *args)
            self.assertEqual(out.returncode, code, out.stderr)
            return json.loads(out.stdout) if code == 0 else out.stderr.removeprefix("flowkit-board: ").strip()
        said = after(label, f"#{notes}", f"docs#{docs}", docs, "shop!12 merges", "the  new\nyear")
        self.assertEqual(said, {"id": label, "story": "shop", "key": "shop|shop-s1|pick the label.", "text": "Pick the label.",
                                "what": [f"shop#{notes}", f"docs#{docs}", f"docs#{docs}", mr, "the new year"]})
        kept = json.loads(ticks.read_text())["after"][label]
        self.assertEqual((kept["story"], kept["what"], kept["by"]), ("shop", said["what"], "shop-s2"), "its own chain's: words too")
        self.assertEqual((step(said["key"])["placed"], step(said["key"])["later"]), ({"at": kept["at"], "by": "shop-s2"}, ["waits"]))
        self.assertEqual([b["id"] for b in step("docs|docs-s1|check the page.")["before"]], [label])
        before = ticks.read_text()
        for args, why in (((send, "the new year"), f"#{send} is another chain's step, and words never end"),
                          (("0123456789",), "no open step has the id 0123456789"), ((label, "#0123456789"), "no list has a step of the id 0123456789"),
                          ((label, f"docs#{notes}"), f"no list has a step of the id {notes}"), ((label, "!99"), "shop names no request !99 by its URL"),
                          ((label, label), f"#{label} is the step itself"), ((notes, f"#{label}"), f"#{notes} would wait for itself"),
                          ((label, "Push main"), f'"Push main" is the one line of a step, or begins it: name it by its id, #{push} (Push main.)'),
                          ((label, "send sam"), f"name it by its id, #{send}")):
            self.assertIn(why, after(*args, code=1))
        for args in ((), ("x",), (label, " "), (f"#{label}",), ("shop|shop-s1|pick the label.",)):
            self.assertEqual(self.board("after", *args).returncode, 2, args)
        self.assertEqual(ticks.read_text(), before, "nothing refused is written")
        self.assertEqual(after(send, f"#{push}")["what"], [f"shop#{push}"], "a step or a request ends by itself: on any chain's")
        self.assertEqual((after(send)["what"], step("shop|other-s1|send sam the text.")["later"]), ([], []))
        # it goes with the to-do's tick, at the next write; an untick that is that write (a press by mistake) keeps it
        del self.env["CLAUDECODE"]
        self.assertEqual(after(send, "the new year")["what"], ["the new year"])
        self.assertIsNone(json.loads(ticks.read_text())["after"][send]["by"])
        for keys, left in ((("tick", "shop|shop-s1|pick the label."), {label, send}), (("untick", "shop|shop-s1|pick the label."), {label, send}),
                           (("tick", "shop|shop-s1|pick the label."), {label, send}), (("tick", "shop|other-s1|send sam the text."), {send})):
            self.assertEqual(self.board(*keys).returncode, 0)
            self.assertEqual(set(json.loads(ticks.read_text())["after"]), left, keys)
        self.assertIn("no open step has the id", after(label, code=1), "a ticked one waits for nothing")

    def test_the_brief_says_which_steps_are_the_calling_session_s_chain_s_and_what_each_waits_for(self):
        story, _, _, _, _ = self.dropping()
        brief = lambda: {s["text"]: (s["own"], s["later"], [(a["words"], a["open"]) for a in s["after"]]) for s in json.loads(self.board("thread", "shop", "--brief", "--json").stdout)["steps"]}
        self.assertEqual({text: own for text, (own, _, _) in brief().items()}, {
            "Pick the label.": True, "Read the notes.": True, "Say which page is first.": True, "Push main.": True, "Approve the plan.": True,
            "Send Sam the text.": False, "Try the page on a phone.": False})
        (story.parent / "docs.md").write_text("## docs-s1 · 2026-12-01 09:00\nNext: none\nFOR ME\n1. Check the page.\n")
        ids = {s["text"].split(".")[0]: s["id"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"]}
        self.assertEqual(self.board("after", ids["Push main"], f"docs#{ids['Check the page']}", "!12").returncode, 0)
        (self.claude / "flowkit" / "requests.json").write_text(json.dumps({"version": 1, "requests": {
            "https://gitlab.com/g/p/-/merge_requests/12": {"state": "merged", "answered": time.time(), "asked": time.time(), "error": None}}}))
        self.assertEqual(brief()["Push main."], (True, ["waits"], [("Check the page.", True), ("https://gitlab.com/g/p/-/merge_requests/12", False)]))
        self.assertIn(f"\n  waits for: docs#{ids['Check the page']} Check the page.\n", self.board("thread", "shop", "--brief").stdout)
        self.board("tick", "docs|docs-s1|check the page.")
        self.assertEqual(brief()["Push main."][1], [])
        del self.env["CLAUDECODE"]
        self.assertEqual({own for own, _, _ in brief().values()}, {False}, "no session calls")

    def test_a_coordinator_is_of_no_chain_and_what_it_notes_under_its_own_name_joins_none(self):
        """A session that flowkit's sessions file gives a role notes in a task's file what it started and what it watches:
        those `Next:` lines join no chains, and its own drop takes the user's word, whatever it noted."""
        story, live, _, drop, _ = self.dropping()
        coord, send, label = "0c0c0c0c-0000-4000-8000-000000000001", "shop|other-s1|send sam the text.", "shop|shop-s1|pick the label."
        story.write_text(story.read_text() + "\n## shop-coord · 2026-12-01 12:30\nNext: started shop-s1\nNext: started other-s1\n")
        marks = self.claude / "flowkit" / "context" / f"{coord}.json"
        marks.parent.mkdir(parents=True)
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps({"sessions": {coord: {"role": "coordinator", "story": "", "pid": 1}}, "places": {}}))
        (self.claude / "sessions" / "1.json").write_text(json.dumps({"sessionId": coord, "name": "shop-coord", "pid": 1}))
        self.assertEqual(drop(send, why="Sam knows."), ("refused", "chain"), "the coordinator started both chains: they stay two")
        live.write_text(json.dumps({"sessionId": coord, "name": "shop-coord", "pid": os.getpid()}))
        self.assertEqual(drop(label, why="The letter says it."), ("refused", "chain"), "a coordinator is of no chain")
        marks.write_text(json.dumps({"prompted": True, "typed": time.time() - 1, "own": time.time() - 1}))
        self.assertEqual(drop(label, why="You said that the letter says it."), ("applied", None))

    def test_who_dropped_a_step_and_why_goes_with_the_drop_and_stands_in_a_report_s_copy_and_the_thread(self):
        story, _, _, drop, step = self.dropping()
        label, ticks = "shop|shop-s1|pick the label.", self.claude / "flowkit" / "board-ticks.json"
        notes = lambda: json.loads(ticks.read_text()).get("dropNotes")
        self.assertEqual(drop(label, why="The letter says it."), ("applied", None))
        said = step(label)["drop"]
        # a final report that copies the step whole: dropped as the step it copies is, and the reporter's words are its chain's
        story.write_text(story.read_text() + "\n## Final report · 2026-12-01 13:00\nDONE\n- it\n\nFOR ME\n1. Pick the label.\n2. Read the notes.\n3. Send Sam the text.\n")
        copy = "shop|Final report|pick the label."
        self.assertEqual((step(copy)["dropped"], step(copy)["drop"]), (True, said))
        events = json.loads(self.board("thread", "shop", "--json").stdout)["events"]
        self.assertEqual([{k: e[k] for k in ("at", "text", "by", "why", "with")} for e in events if e.get("what") == "dropped"], [{**said, "text": "Pick the label."}])
        self.assertIn(" dropped #" + step(copy)["id"] + ": Pick the label. · by shop-s2 · The letter says it.\n", self.board("thread", "shop").stdout)
        self.assertEqual((drop("shop|Final report|read the notes.", why="Read."), drop("shop|Final report|send sam the text.", why="Sent.")),
                         (("applied", None), ("refused", "chain")), "a copy is of the chain that wrote its words")
        # put back: no drop, no note; a tick, or a drop of the user's own, is nobody else's
        self.assertEqual(self.board("untick", label).returncode, 0)
        self.assertEqual((step(copy)["ticked"], step(copy)["drop"], list(notes())), (False, None, ["shop|Final report|read the notes."]))
        self.assertEqual(drop(copy, why="It does."), ("applied", None))
        del self.env["CLAUDECODE"]
        self.board("untick", copy)
        self.assertEqual((drop(copy), step(copy)["drop"]["by"], list(notes())), (("applied", None), None, ["shop|Final report|read the notes."]))
        self.board("untick", copy)
        self.assertEqual((drop(copy, why="Not needed.", by="a script"), {k: step(copy)["drop"][k] for k in ("by", "why")}),
                         (("applied", None), {"by": "a script", "why": "Not needed."}), "from outside a session `by` is what the change says")
        # a release before this one ticks the key anew and keeps the note: it is the old drop's
        file = json.loads(ticks.read_text())
        later = file["at"][copy] + 1
        ticks.write_text(json.dumps({**file, "at": {**file["at"], copy: later}, "drops": {**file["drops"], copy: later}}))
        self.assertEqual((step(copy)["dropped"], step(copy)["drop"]), (True, {"at": later, "by": None, "why": None, "with": None}))

    def test_apply_gives_an_older_step_its_parts_and_notes_a_send_which_the_export_gives(self):
        """A step whose text has no labels gets the To Do Check's three parts (`parts`, `unparts`), one with labels keeps
        its own; `sent` ticks a step and notes the send, which an untick takes with it."""
        self.world()
        notes = self.claude / "stories" / "notes.md"
        notes.write_text(notes.read_text() + "\n## notes-s3 · 2026-12-07 12:00\nNext: none\n\nFOR ME\n"
                         "1. Send Sam the question (message to Sam): /Users/me/.claude/stories/notes.sam.md\n"
                         "   What happened: the copy stopped.\n   Why you: she answers you.\n   What to do: paste it.\n")
        ticks = self.claude / "flowkit" / "board-ticks.json"
        labelled = "notes|notes-s3|send sam the question (message to sam): /users/me/.claude/stories/notes.sam.md"

        def results(changes):
            out = self.run_json("apply", "-", stdin=json.dumps(changes))
            self.assertEqual(out["file"], json.loads(ticks.read_text()), "it prints the file as it is after")
            return [(r["result"], r["why"]) for r in out["results"]]

        def step(key):
            (found,) = [s for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"] if s["key"] == key]
            return found

        self.assertEqual(step(labelled)["parts"], {"head": "Send Sam the question (message to Sam): /Users/me/.claude/stories/notes.sam.md",
                                                   "happened": "the copy stopped.", "why": "she answers you.", "todo": "paste it.",
                                                   "expect": None, "by": "notes-s3"})
        self.assertEqual((step(labelled)["message"], step(TICK)["message"], step(TICK)["parts"]), ({"to": "Sam"}, None, None))
        long = "x " * 150
        self.assertEqual(results([{"key": TICK, "do": "parts", "happened": "notes-s1 asked\nfor a tick.", "why": None, "todo": long},
                                  {"key": TICK, "do": "parts", "happened": "notes-s1 asked for a tick.", "todo": long},
                                  {"key": LATER, "do": "parts", "happened": " ", "why": ""},
                                  {"key": labelled, "do": "parts", "happened": "x"},
                                  {"key": "notes|nosuch|x", "do": "parts", "happened": "x"},
                                  {"key": labelled, "do": "sent"}, {"key": labelled, "do": "sent"}, {"key": BY_HAND, "do": "sent"}]),
                         [("applied", None), ("already", None), ("refused", "parts"), ("refused", "labelled"), ("gone", None),
                          ("applied", None), ("already", None), ("applied", None)])
        file = json.loads(ticks.read_text())
        cut = ("x " * 100)[:199].rstrip() + "…"
        self.assertEqual(file["parts"], {TICK: {"happened": "notes-s1 asked for a tick.", "why": None, "todo": cut, "at": file["parts"][TICK]["at"]}})
        self.assertEqual((sorted(file["sent"]), file["sent"][labelled] == file["at"][labelled], BY_HAND in file["at"]),
                         (sorted([BY_HAND, labelled]), True, False), "a send is a tick that notes it; one ticked before is noted now")
        self.assertEqual(step(TICK)["parts"], {"head": "Tick this one.", "happened": "notes-s1 asked for a tick.", "why": None,
                                               "todo": cut, "expect": None, "by": "to-do-check"})
        self.assertEqual((step(labelled)["sentAt"], step(TICK)["sentAt"]), (file["sent"][labelled], None))
        # the way back: an untick takes the send with the tick, a plain untick too; unparts needs no step
        self.assertEqual(results([{"key": labelled, "do": "untick"}, {"key": TICK, "do": "unparts"}, {"key": TICK, "do": "unparts"}]),
                         [("applied", None), ("applied", None), ("already", None)])
        self.assertEqual(self.board("untick", BY_HAND).returncode, 0)
        file = json.loads(ticks.read_text())
        self.assertEqual((file["sent"], file["parts"], step(TICK)["parts"], step(labelled)["sentAt"]), ({}, {}, None, None))
        # a send and an untick of it in one call leave no send for a later tick to show
        self.assertEqual(results([{"key": TICK, "do": "sent"}, {"key": TICK, "do": "untick"}]), [("applied", None), ("applied", None)])
        self.assertEqual(self.board("tick", TICK).returncode, 0)
        self.assertEqual((json.loads(ticks.read_text())["sent"], step(TICK)["sentAt"]), ({}, None))
        for stdin in (json.dumps([{"key": TICK, "do": "parts", "why": 3}]), json.dumps([{"key": TICK, "do": "sends"}])):
            out = self.board("apply", "-", stdin=stdin)
            self.assertEqual((out.returncode, out.stdout), (2, ""), stdin)

    def test_a_task_without_an_about_line_gets_the_check_s_and_a_launch_s_line_comes_before_it(self):
        """What a task is for: its launch's `> about` line, else the To Do Check's, which the check's session writes for a
        task with none and apply appends; a launch's line written after it comes first, and no link of one is a request."""
        self.world()
        shop, notes = self.claude / "stories" / "shop.md", self.claude / "stories" / "notes.md"
        shop.write_text(f"> launched shop-s1 · 2026-12-07 09:50 · by you\n> about shop-s1 · 2026-12-07 09:50 · Ship the export screen, "
                        f"as {MR}/77 began it\n" + shop.read_text(), encoding="utf-8")
        self.fake(self.said(""))
        digest = self.run_json("digest")
        self.assertEqual({t["story"]: t["about"] for t in digest["stories"]}, {"notes": None, "shop": {
            "text": f"Ship the export screen, as {MR}/77 began it", "at": 1796637000000, "by": "shop-s1"}})
        self.assertIn("\nTask notes · workspace default · needs-you: launch pending: notes-s2 · 1 close\nAbout: none yet.\n", digest["text"])
        self.assertIn(f" · 5 closes\nAbout: Ship the export screen, as {MR}/77 began it\n", digest["text"])
        about = lambda: {s["story"]: s["about"] for s in self.snapshot("--agents", "-", agents=[])["stories"]}
        (shown,) = [s for s in self.snapshot("--agents", "-", agents=[])["stories"] if s["story"] == "shop"]
        self.assertEqual([link for link in shown["links"] if link.endswith("/77")], [], "its link is none of the task's")
        # the check's session writes one for the task with none, once; a line for another task, or with no text, is passed over
        self.fake(self.said("1 keep\nabout shop: Something else\nabout notes:\n- **about `notes`:** \"Keep the notes\x1bapp in sync\"\n"
                            "about notes: A second line\nabout nosuch: x\n"))
        out = self.run_json("check")
        self.assertEqual((out["abouts"], out["kept"]), ([{"story": "notes", "text": "Keep the notes app in sync"}], [1]))
        self.fake("not json")
        self.assertEqual(self.run_json("check", code=1)["abouts"], [], "there whatever happened")
        # apply appends it to a task with none, and only there
        ticks = self.claude / "flowkit" / "board-ticks.json"
        before = ticks.read_text()
        out = self.run_json("apply", "-", stdin=json.dumps([
            {"do": "about", "story": "notes", "text": " \t\n "}, {"do": "about", "story": "notes", "text": "Keep the notes app\nin sync"},
            {"do": "about", "story": "notes", "text": "again"}, {"do": "about", "story": "shop", "text": "x"},
            {"do": "about", "story": "gone", "text": "x"}]))
        self.assertEqual([(r["story"], r["do"], r["result"], r["why"]) for r in out["results"]], [
            ("notes", "about", "refused", "text"), ("notes", "about", "applied", None), ("notes", "about", "already", None),
            ("shop", "about", "already", None), ("gone", "about", "gone", None)])
        self.assertEqual(ticks.read_text(), before, "an about is no tick: the ticks' file stays as it was")
        self.assertRegex(notes.read_text(), r"\n3\. Done by hand\.\n> about to-do-check · \d{4}-\d\d-\d\d \d\d:\d\d · Keep the notes app in sync\n$")
        self.assertEqual((about()["notes"]["by"], about()["notes"]["text"]), ("to-do-check", "Keep the notes app in sync"))
        # a later launch's line is what that launch was for, not the task's goal: the check's stays (up to 0.14.0 it came first)
        with notes.open("a", encoding="utf-8") as f:
            f.write("> launched notes-s2 · 2026-12-09 10:00 · by you\n> about notes-s2 · 2026-12-09 10:00 · Notes in sync, as handed over\n")
        self.assertEqual((about()["notes"]["by"], about()["notes"]["text"]), ("to-do-check", "Keep the notes app in sync"))
        for change in ({"do": "about", "story": "a/b", "text": "x"}, {"do": "about", "story": "notes"}, {"do": "about", "text": "x"},
                       {"do": "about", "story": "notes.tests", "text": "x"}):
            out = self.board("apply", "-", stdin=json.dumps([change]))
            self.assertEqual((out.returncode, out.stdout), (2, ""), change)

    def test_a_drop_counts_while_its_key_is_ticked_at_its_time(self):
        self.world({"version": 1, "ticks": {LOOK: True}, "at": {LOOK: 5}, "drops": {LOOK: 5, MERGE: 5}})
        ticks = self.claude / "flowkit" / "board-ticks.json"

        def dropped():
            return {s["key"]: s["dropped"] for st in self.snapshot("--agents", "-", agents=[])["stories"] for s in st["steps"]
                    if s["key"] in (LOOK, MERGE)}

        self.assertEqual(dropped(), {LOOK: True, MERGE: False}, "not ticked: no drop")
        # board 0.8.0 unticks it and keeps the map; a tick then has a time of its own, and is no drop
        ticks.write_text(json.dumps({"version": 1, "ticks": {}, "at": {}, "drops": {LOOK: 5}}))
        self.assertEqual(self.board("tick", LOOK).returncode, 0)
        self.assertEqual((dropped(), json.loads(ticks.read_text())["drops"]), ({LOOK: False, MERGE: False}, {}))
        ticks.write_text(json.dumps({"version": 1, "ticks": {LOOK: True}, "at": {LOOK: 6}, "drops": {LOOK: 5}}))
        self.assertEqual(dropped()[LOOK], False)
        # an untick takes the drop off with the tick
        ticks.write_text(json.dumps({"version": 1, "ticks": {LOOK: True}, "at": {LOOK: 5}, "drops": {LOOK: 5}}))
        self.board("untick", LOOK)
        file = json.loads(ticks.read_text())
        self.assertLess(abs(file.pop("unticked")[LOOK] / 1000 - time.time()), 60, "and notes when it was taken off")
        self.assertEqual(len(file.pop("putBack")), 1, "and that the user did")
        self.assertEqual(file, {"version": 1, "ticks": {}, "at": {}, "drops": {}})


class PaneStart(unittest.TestCase):
    """The shell line behind the Pane's `start <session>` (register.tsx, START), which the Pane's own tests answer in its place."""

    def test_the_command_is_the_copy_in_local_bin_else_the_installed_handoff_s_and_is_told_the_pane_s_process(self):
        line = re.search(r"^const START = '(.+)'$", (BOARD.parent.parent / "hooks" / "register.tsx").read_text(encoding="utf-8"), re.M).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            home, handoff, older = Path(tmp) / "home", Path(tmp) / "handoff", Path(tmp) / "older"
            key = "plan|plan-s1|approve kim's plan."

            def command(folder, name):
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "flowkit-start").write_text(f'#!/bin/sh\necho "{name}|$CLAUDE_PID|$*"\n')
                (folder / "flowkit-start").chmod(0o755)

            def run():
                return subprocess.run(["/bin/sh", "-c", line, "sh", key, str(handoff)], capture_output=True, text=True,
                                      env={"HOME": str(home), "PATH": f"{older}:/usr/bin:/bin", "CLAUDE_PID": "1"})

            command(older, "older")
            out = run()
            self.assertNotEqual(out.returncode, 0, "one on PATH is never taken")
            self.assertEqual((out.stdout, out.stderr.startswith("sh: "), "flowkit-start" in out.stderr), ("", True, True), out.stderr)
            command(handoff / "bin", "installed")
            self.assertEqual(run().stdout, f"installed|{os.getpid()}|done {key}\n")
            command(home / ".local" / "bin", "copy")
            self.assertEqual(run().stdout, f"copy|{os.getpid()}|done {key}\n")


class BoardVersion(unittest.TestCase):
    """`flowkit-board version` on a PATH of the test's own: the tools the wrapper itself uses, and
    the runtime the case names."""
    NEEDS = "bun, or Node 22.18 or newer"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name).resolve()
        for tool in ("dirname", "sed", "head"):
            (self.bin / tool).symlink_to(shutil.which(tool))

    def board(self, *args):
        out = subprocess.run(["/bin/sh", str(BOARD), *args], capture_output=True, text=True, env={"PATH": str(self.bin)})
        return out.returncode, out.stdout, out.stderr

    def version(self):
        code, out, err = self.board("version", "--json")
        self.assertEqual((code, err), (0, ""))
        said = json.loads(out)
        self.assertEqual(sorted(said), ["board", "check", "needs", "runtime", "snapshot", "thread", "ticks"])
        self.assertEqual((said["snapshot"], said["ticks"], said["check"], said["thread"], said["needs"]), (*[{"version": 1}] * 4, self.NEEDS))
        self.assertRegex(said["board"], r"^\d+\.\d+\.\d+$")
        return said["runtime"]

    def test_with_neither_runtime_it_still_answers_and_says_what_the_rest_needs(self):
        self.assertIsNone(self.version())
        code, out, err = self.board("version")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, rf"^board: \d+\.\d+\.\d+\nsnapshot version: 1\nticks version: 1\ncheck version: 1\nthread version: 1\nruntime: none \(needs {self.NEEDS}\)\n$")
        for verb in (["snapshot"], ["tick", "a|b|c"], ["version", "--jsn"], []):
            self.assertEqual(self.board(*verb), (127, "", f"flowkit-board: needs {self.NEEDS}, on PATH\n"))

    def test_a_node_that_does_not_run_typescript_is_no_runtime(self):
        (self.bin / "node").write_text("#!/bin/sh\nexit 1\n")
        (self.bin / "node").chmod(0o755)
        self.assertIsNone(self.version())

    @unittest.skipUnless(shutil.which("bun"), "needs bun")
    def test_with_bun_on_path_it_names_bun(self):
        (self.bin / "bun").symlink_to(shutil.which("bun"))
        self.assertEqual(self.version(), "bun")
        self.assertEqual(self.board("version")[1].splitlines()[-1], "runtime: bun")

    @unittest.skipUnless(shutil.which("node") and subprocess.run(
        [shutil.which("node"), "-e", "process.exit(process.features.typescript ? 0 : 1)"]).returncode == 0, "needs Node 22.18 or newer")
    def test_with_only_a_fitting_node_it_names_node(self):
        (self.bin / "node").symlink_to(shutil.which("node"))
        self.assertEqual(self.version(), "node")
        code, out, err = self.board("tick")
        self.assertEqual((code, out), (2, ""), "the other verbs run on it")
        self.assertIn("flowkit-board tick <key>...", err)


if __name__ == "__main__":
    unittest.main()
