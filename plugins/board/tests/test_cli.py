"""Run with `python3 -m unittest discover plugins/board/tests`: drives bin/flowkit-board against a
config folder of the test's own and a stub `claude`. Skipped where neither bun nor a Node that runs
TypeScript is on PATH; what the JSON holds is tested in board.test.ts, and one whole export is the
fixture tests/fixtures/snapshot.json."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

BOARD = Path(__file__).resolve().parent.parent / "bin" / "flowkit-board"
STORY = "## a-s1 · 2026-10-16 10:00\nNext: started a-s2\n\nFOR ME\n1. Push main.\n"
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
# prompt and held left its next launch to the user.
WORLD = {
    "demo": ("> workspace demo-s1 · 2026-08-13 09:00 · billing\n> launched demo-s1 · 2026-08-13 09:00\n"
             "## demo-s1 · 2026-08-13 10:00\nNext: started demo-s2, demo-review\n\n"
             f"FOR ME\n1. Merge {MR}/12 once it is green.\n2. Say which of the two names stays.\n\n"
             "> launched demo-s2 · 2026-08-13 10:01\n", 1786699000),
    "side": (f"## side-s1 · 2026-08-12 15:00\nNext: watching lib!9 ({MR}/9)\n\n"
             "## lib!9 · 2026-08-12 16:00\nWatch: pipeline red\nNext: started side-fix-1\n\n", 1786698000),
    "next": ("> workspace next-s0 · 2026-08-11 11:00 · archive\n"
             "## next-s0 · 2026-08-11 12:00\nNext: queued next-s1\n\n", 1786697000),
    "fresh": ("> workspace fresh-s1 · 2026-08-13 08:00 · notes\n> launched fresh-report · 2026-08-13 08:00\n"
              "> launched fresh-s1 · 2026-08-13 08:00\n", 1786696000),
    "late": ("> workspace late-s1 · 2026-08-10 09:00 · notes\n"
             "## late-s1 · 2026-08-10 10:00\nNext: started late-s2\n\n", 1786695000),
    "held": ("## held-s1 · 2026-08-09 10:00\nNext: pending held-s2 (saved prompt)\n\n", 1786694000),
}
TEST_QUEUE = "# demo test queue\nthe export screen · !12 · simulator · waiting · 14:30 · Gate: pipeline green\n"
S2, REVIEW = "aaaaaaaa-5555-5555-5555-555555555555", "bbbbbbbb-5555-5555-5555-555555555555"  # as capacity-status.ts names them
SCRATCH, ADHOC = "cccccccc-5555-5555-5555-555555555555", "dddddddd-5555-5555-5555-555555555555"
ASKER = "77777777-5555-5555-5555-555555555555"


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
]
# demo-s2's own entry says notes: a story's session is where its story is. adhoc-1 names none.
ENTRIES = {"sessions": {
    S2: {"backend": "tmux", "place": "%12", "story": "demo", "adhoc": False, "pid": 4242, "at": 1786698001,
         "born": 1786698000, "workspace": "notes"},
    SCRATCH: {"backend": "tmux", "place": "%14", "story": "", "adhoc": True, "pid": 4301, "at": 1786695001,
              "born": 1786695000, "workspace": "notes"},
    ADHOC: {"backend": "tmux", "place": "%15", "story": "", "adhoc": True, "pid": 4302, "at": 1786699501, "born": 1786699500},
    ASKER: {"backend": "tmux", "place": "%16", "story": "", "adhoc": True, "pid": 4303, "at": 1786699601,
            "born": 1786699600, "workspace": "billing"}},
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

    def board(self, *args, agents=None):
        return subprocess.run([str(BOARD), *args], input=None if agents is None else json.dumps(agents),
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
        self.assertEqual(story["steps"], [{"key": "a|a-s1|push main.", "text": "Push main.", "from": "a-s1"}])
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
        (self.claude / "stories" / "demo.tests.md").write_text(TEST_QUEUE, encoding="utf-8")
        for folder in ("session-stats", "flowkit", "capacity"):
            (self.claude / folder).mkdir()
        (self.claude / "session-stats" / f"{S2}.json").write_text('{"ctx_pct": 33.6, "cost_usd": 2.5}')
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps(ENTRIES))
        status = module("capacity-status.ts")
        status["queue"].append(WAITING)
        (self.claude / "capacity" / "status.json").write_text(json.dumps(status))
        (self.claude / "flowkit" / "parked.json").write_text(json.dumps({"at": int(time.time()), "panes": [PARKED]}))
        asked = module("ask-pending.ts")
        (self.claude / "flowkit" / "ask" / "pending").mkdir(parents=True)
        (self.claude / "flowkit" / "ask" / "pending" / f"{asked['nonce']}.json").write_text(
            json.dumps({**asked, "session_id": ASKER, "hook_pid": os.getpid(), "started": 1786700350.25}))
        conf = self.tmp / ".config" / "flowkit" / "workspaces.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(WORKSPACES)
        out = self.snapshot("--agents", "-", agents=WORLD_AGENTS)
        self.assertLess(abs(out["at"] / 1000 - time.time()), 60)
        out["at"] = AT
        if os.environ.get("FLOWKIT_RENEW_FIXTURES"):
            GOLDEN.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(out, json.loads(GOLDEN.read_text(encoding="utf-8")))

    @unittest.skipUnless(ASK_PENDING.is_file(), "the handoff plugin is not beside this one")
    def test_the_pending_record_is_the_answer_channel_s_own_fixture(self):
        self.assertEqual(module("ask-pending.ts"), json.loads(ASK_PENDING.read_text(encoding="utf-8")))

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


if __name__ == "__main__":
    unittest.main()
