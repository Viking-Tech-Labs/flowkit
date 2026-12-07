"""Run with `python3 -m unittest discover plugins/board/tests`: drives bin/flowkit-board against a
config folder of the test's own and a stub `claude`. Skipped where neither bun nor a Node that runs
TypeScript is on PATH, but for `version`, which answers without one; what the JSON holds is tested in
board.test.ts, and one whole export is the fixture tests/fixtures/snapshot.json. The ticks' file is
written here by the command itself."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

BOARD = Path(__file__).resolve().parent.parent / "bin" / "flowkit-board"
STORY = "## a-s1 · 2026-10-16 10:00\nNext: started a-s2\n\nFOR ME\n1. Push main.\n"
KEY = "a|a-s1|push main."  # that step's key
STEP_AT = 1792144800000  # and its close's time, read in UTC
MARKS = {"requests": [], "asksOnly": None, "watch": None, "later": []}  # what the board reads in it: nothing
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
# prompt, held left its next launch to the user, and plan's newest close is billing's coordinator's.
# rerun's next session waits for a time (its watch sleeps until then), smoke's for an event its
# watch asks about since that time came. shipped and reworked have a final report a later section
# follows: its list cuts the closes before it; shipped's one step before was ticked, so the report's
# newly shown step is carried (no carry has run on the ticks' file yet), reworked's had one open.
# Who made each, by its first launch: billing's coordinator demo and rerun, you side and smoke, a watch
# next, a session whose name is not one word fresh; held's line is from before, plan's comes after a
# close, late has none.
WORLD = {
    "demo": ("> workspace demo-s1 · 2026-08-13 09:00 · billing\n> launched demo-s1 · 2026-08-13 09:00 · by billing-coord "
             "(66666666-5555-5555-5555-555555555555)\n"
             "## demo-s1 · 2026-08-13 10:00\nNext: started demo-s2, demo-review\n\n"
             f"FOR ME\n1. Merge {MR}/12 once it is green.\n2. Say which of the two names stays.\n\n"
             "> launched demo-s2 · 2026-08-13 10:01\n", 1786699000),
    "side": (f"> launched side-s1 · 2026-08-12 14:59 · by you\n## side-s1 · 2026-08-12 15:00\nNext: watching lib!9 ({MR}/9)\n\n"
             "## lib!9 · 2026-08-12 16:00\nWatch: pipeline red\nNext: started side-fix-1\n\n", 1786698000),
    "next": ("> workspace next-s0 · 2026-08-11 11:00 · archive\n> launched next-s0 · 2026-08-11 11:00 · launched-by: watch lib!7\n"
             "## next-s0 · 2026-08-11 12:00\nNext: queued next-s1\n\n", 1786697000),
    "fresh": ("> workspace fresh-s1 · 2026-08-13 08:00 · notes\n"
              "> launched fresh-report · 2026-08-13 08:00 · by a session (12121212-5555-5555-5555-555555555555)\n"
              "> launched fresh-s1 · 2026-08-13 08:00 · by a session (12121212-5555-5555-5555-555555555555)\n", 1786696000),
    "late": ("> workspace late-s1 · 2026-08-10 09:00 · notes\n"
             "## late-s1 · 2026-08-10 10:00\nNext: started late-s2\n\n", 1786695000),
    "held": ("> launched held-s1 · 2026-08-09 09:00\n## held-s1 · 2026-08-09 10:00\nNext: pending held-s2 (saved prompt)\n\n"
             "FOR ME\n1. Start held-s2 when you choose.\n", 1786694000),
    "plan": ("> workspace billing-coord · 2026-08-13 06:00 · notes\n## billing-coord · 2026-08-13 06:30\nNext: none\n\n"
             "> launched plan-s2 · 2026-08-13 06:31 · by billing-coord (66666666-5555-5555-5555-555555555555)\n", 1786693500),
    "rerun": ("> workspace rerun-s1 · 2026-08-14 08:20 · billing\n> launched rerun-s1 · 2026-08-14 08:20 · by billing-coord "
              "(66666666-5555-5555-5555-555555555555)\n## rerun-s1 · 2026-08-14 09:00\nNext: watching rerun-cut\n", 1786698000),
    "smoke": ("> launched smoke-s1 · 2026-08-12 08:30 · by you\n## smoke-s1 · 2026-08-12 09:00\nNext: watching smoke-up\n", 1786525200),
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
# The ticks: demo's second step ticked at a time; its first unticked by board 0.4.0, which kept the
# time it had; held's ticked by board 0.4.0, which wrote none; the steps before shipped's and
# reworked's final reports, but reworked's second.
TICKS = {"version": 1,
         "ticks": {"demo|demo-s1|say which of the two names stays.": True, "held|held-s1|start held-s2 when you choose.": True,
                   "shipped|sh-s1|merge it.": True, "reworked|rw-s1|merge it.": True},
         "at": {"demo|demo-s1|say which of the two names stays.": 1786699500000,
                f"demo|demo-s1|merge {MR}/12 once it is green.": 1786699400000}}
S2, REVIEW = "aaaaaaaa-5555-5555-5555-555555555555", "bbbbbbbb-5555-5555-5555-555555555555"  # as capacity-status.ts names them
SCRATCH, ADHOC = "cccccccc-5555-5555-5555-555555555555", "dddddddd-5555-5555-5555-555555555555"
ASKER = "77777777-5555-5555-5555-555555555555"
COORD = "66666666-5555-5555-5555-555555555555"


def session(name, ident, status, cwd, started, **more):
    return {"kind": "interactive", "status": status, "name": name, "sessionId": ident, "cwd": cwd, "startedAt": started, **more}


WORLD_AGENTS = [
    session("demo-report", "eeeeeeee-5555-5555-5555-555555555555", "idle", "/Users/me/app", 1786690000000),
    session("demo-s2", S2, "busy", "/Users/me/app-wt", 1786698000000),
    session("demo-review", REVIEW, "idle", "/Users/me/app-wt", 1786699000000),
    {"kind": "background", "state": "done", "name": "side-s1", "sessionId": "ffffffff-5555-5555-5555-555555555555"},
    session("side-fix-1", "99999999-5555-5555-5555-555555555555", "waiting", "/Users/me/lib", 1786698300000,
            waitingFor="permission prompt"),
    session("fresh-s1", "88888888-5555-5555-5555-555555555555", "idle", "/Users/me/notes", 1786693000000),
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
# The pane late's next session was launched into, as flowkit-tmux writes it into parked.json.
PARKED = {"pane": "%21", "tab": "late", "index": "1", "story": "late", "line": "Do you trust the files in this folder?",
          "since": 1786700300}
# The answer channel's pending record: the board's copy, and handoff's own where the plugins are side by side.
ASK_PENDING = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "ask" / "pending.json"
# Story files and the starts their last close leaves: the board's copy, and handoff's own.
LAST_CLOSE = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "last-close.json"
# Story files and who launched each: the board's copy, and handoff's own.
LAUNCHED_BY = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "launched-by.json"
# Test-queue texts, their lines and whether each waits on the user: the board's copy, and handoff's own.
TEST_LINES = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "test-lines.json"
# Every line a watch writes and whether it is an alarm: the board's copy, and handoff's own.
WATCH_LINES = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "watch-lines.json"
# Story texts and their FOR ME steps with the keys the board ticks: the board's copy, and handoff's own.
FOR_ME = Path(__file__).resolve().parents[2] / "handoff" / "tests" / "fixtures" / "for-me.json"


def module(name):
    """A fixture that is a module for the TypeScript tests: the JSON after its `export default`."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8").split("\nexport default ", 1)[1])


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
                                              "cost": 2.5, "repo": "app", "cwd": "/w/app", "isReporter": False,
                                              "workspace": "default"}])
        self.assertEqual(story["steps"], [{"key": KEY, "text": "Push main.", "from": "a-s1", "at": STEP_AT, **MARKS, "ticked": False,
                                           "tickedAt": None}])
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
        (self.claude / "session-stats" / f"{S2}.json").write_text('{"ctx_pct": 33.6, "cost_usd": 2.5}')
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps(ENTRIES))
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
        out = self.snapshot("--agents", "-", agents=WORLD_AGENTS)
        self.assertEqual(json.loads((self.claude / "flowkit" / "board-ticks.json").read_text()), TICKS, "the export writes nothing")
        self.assertLess(abs(out["at"] / 1000 - time.time()), 60)
        out["at"] = AT
        if os.environ.get("FLOWKIT_RENEW_FIXTURES"):
            GOLDEN.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(out, json.loads(GOLDEN.read_text(encoding="utf-8")))

    @unittest.skipUnless(ASK_PENDING.is_file(), "the handoff plugin is not beside this one")
    def test_the_pending_record_is_the_answer_channel_s_own_fixture(self):
        self.assertEqual(module("ask-pending.ts"), json.loads(ASK_PENDING.read_text(encoding="utf-8")))

    def test_the_last_close_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("last-close.ts"), json.loads(LAST_CLOSE.read_text(encoding="utf-8")))

    def test_the_launched_by_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("launched-by.ts"), json.loads(LAUNCHED_BY.read_text(encoding="utf-8")))

    def test_the_test_line_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("test-lines.ts"), json.loads(TEST_LINES.read_text(encoding="utf-8")))

    def test_the_watch_line_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("watch-lines.ts"), json.loads(WATCH_LINES.read_text(encoding="utf-8")))

    def test_the_for_me_cases_are_handoff_s_own_fixture(self):
        self.assertEqual(module("for-me.ts"), json.loads(FOR_ME.read_text(encoding="utf-8")))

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
        self.assertEqual(sorted(said), ["board", "needs", "runtime", "snapshot", "ticks"])
        self.assertEqual((said["snapshot"], said["ticks"], said["needs"]), ({"version": 1}, {"version": 1}, self.NEEDS))
        self.assertRegex(said["board"], r"^\d+\.\d+\.\d+$")
        return said["runtime"]

    def test_with_neither_runtime_it_still_answers_and_says_what_the_rest_needs(self):
        self.assertIsNone(self.version())
        code, out, err = self.board("version")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, rf"^board: \d+\.\d+\.\d+\nsnapshot version: 1\nticks version: 1\nruntime: none \(needs {self.NEEDS}\)\n$")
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
