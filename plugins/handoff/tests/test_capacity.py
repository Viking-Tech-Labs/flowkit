"""Run with `python3 -m unittest discover plugins/handoff/tests`. Each test gets its own config dir,
claude dir and temp git repos, and a stub `claude` whose `agents` answer the test sets (a list, a
failure or a hang), so nothing reaches a real session or the user's files."""
import contextlib
import importlib.util
import io
import json
import os
import plistlib
import pwd
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
CAPACITY = PLUGIN / "scripts" / "capacity.py"
FIXTURE = PLUGIN.parent / "board" / "tests" / "fixtures" / "capacity-status.ts"  # the board reads it in its own tests
RUNNING_FIXTURE = FIXTURE.with_name("running.ts")  # running.json, which the board and backend.watches() read
RESTORE_FIXTURE = FIXTURE.with_name("restore.ts")  # restore.json, which the board reads
HOLD_FIXTURE = FIXTURE.with_name("restart-hold.ts")  # restart-hold, which the board reads
REASONS_FIXTURE = FIXTURE.with_name("restart-reasons.ts")  # restart-reasons.json, which the board reads
spec = importlib.util.spec_from_file_location("capacity", CAPACITY)
capacity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capacity)


def shape(value):
    """The keys of a JSON value, all the way down, with every list's items merged."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        merged = {}
        for item in value:
            item = shape(item)
            if isinstance(item, dict):
                for k, v in item.items():
                    merged[k] = v if merged.get(k) in (None, "*") else merged[k]
        return [merged]
    return "*"


def fixture(path):
    """A board fixture's JSON: what follows its `export default`."""
    return json.loads(path.read_text().split("\nexport default ", 1)[1])


def keyed(running):
    """running.json with its maps by pid and by id made lists, so that shape() compares their entries."""
    return {**running, "background": list(running["background"].values()), "back": list(running["back"].values())}


def git(*args):
    subprocess.run(["git", *args], check=True, capture_output=True)


T = 1796700000.0  # restart-check's clock in its tests (FLOWKIT_CAPACITY_NOW); the boot is a day before
GOLDEN = PLUGIN / "tests" / "fixtures" / "restart-check.json"
GOES = "files under /private/tmp go with a restart, every session's scratchpad among them"  # restart-check's fixed note on macOS
SNAPSHOT = "/Users/me/.claude/shell-snapshots/snapshot-zsh-1.sh"  # how Claude Code starts a Bash command's or a Monitor's shell


def sid(c):
    return c * 8 + "-2222-2222-2222-" + "2" * 12


# Transcript lines as transcripts.py reads them (test_tmux has the full shapes), at an epoch time.
def stamped(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def tool_use(t, tool, tid, **given):
    return {"type": "assistant", "timestamp": stamped(t), "message": {
        "model": "claude-opus-5-5", "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": tid, "name": tool, "input": given}]}}


def tool_result(t, tid, **result):
    return {"type": "user", "timestamp": stamped(t), "toolUseResult": result,
            "message": {"role": "user", "content": [{"tool_use_id": tid, "type": "tool_result", "content": "TEXT"}]}}


def ended_turn(t, text="TEXT"):
    return {"type": "assistant", "timestamp": stamped(t), "message": {
        "model": "claude-opus-5-5", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}


def task_done(t, task):
    return {"type": "user", "timestamp": stamped(t), "message": {"role": "user", "content": (
        f"<task-notification>\n<task-id>{task}</task-id>\n<status>completed</status>\n<summary>TEXT</summary>\n"
        "</task-notification>")}}


class Capacity(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "xdg" / "flowkit").mkdir(parents=True)
        self.conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        self.claude = self.tmp / "claude"
        (self.claude / "stories").mkdir(parents=True)
        (self.tmp / "bin").mkdir()
        # a notice of macOS is kept in the file `told`: none from a test reaches the person
        stub = self.tmp / "bin" / "osascript"
        stub.write_text(f"#!/bin/sh\nfor a; do last=$a; done\necho \"$last\" >> {self.tmp / 'told'}\n")
        stub.chmod(0o755)
        self.env = {"CLAUDE_CONFIG_DIR": str(self.claude), "XDG_CONFIG_HOME": str(self.tmp / "xdg"),
                    "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "FLOWKIT_CAPACITY_AGENTS_TIMEOUT": "3",
                    "FLOWKIT_LAUNCHCTL": str(self.tmp / "bin" / "launchctl")}  # none, until timer() makes one
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        self.agents([])

    def agents(self, rows, mode="list"):
        """The stub `claude agents`: lists rows, fails, hangs or answers in an unknown shape."""
        (self.tmp / "agents.json").write_text(json.dumps(rows))
        body = {"list": f"cat {self.tmp / 'agents.json'}", "fail": "echo boom >&2; exit 1",
                "hang": "exec sleep 30", "shape": "echo '{\"sessions\": []}'"}[mode]
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then {body}; fi\n"
                        "if [ \"$*\" = 'auth status --json' ]; then\n  name=unset\n"
                        "  if [ -n \"${CLAUDE_CONFIG_DIR+set}\" ]; then name=$(basename \"$CLAUDE_CONFIG_DIR\"); fi\n"
                        f"  echo $name >> {self.tmp / 'asked'}\n  . {self.tmp}/login-$name\nfi\n")
        stub.chmod(0o755)

    def login(self, name, loggedin=True, ends=None, more=""):
        """What `claude auth status --json` answers under a CLAUDE_CONFIG_DIR of that last name (`unset` without
        one), as 2.1.358 does: an address and an organization beside what is read. `ends` is an epoch time,
        `more` a line the stub runs first."""
        answer = {"loggedIn": loggedin, "loginExpiresAt": ends and stamped(ends), "email": "me@example.com", "orgName": "Example Org"}
        (self.tmp / f"login-{name}").write_text(f"{more}\necho '{json.dumps(answer)}'\n")

    def timer(self, kind):
        """The stub `launchctl`, as it prints a loaded timer of that class; None: none is loaded."""
        stub = self.tmp / "bin" / "launchctl"
        stub.write_text(f"#!/bin/sh\n[ \"$*\" = print\\ gui/{os.getuid()}/flowkit.tick ] || exit 64\n" + (
            f"printf 'gui/501/flowkit.tick = {{\\n\\tstate = not running\\n\\tspawn type = {kind}\\n}}\\n'\n" if kind else
            "echo 'Could not find service' >&2; exit 113\n"))
        stub.chmod(0o755)

    def configs(self, by_letter):
        """flowkit/sessions.json with the sessions of those letters (sid()), each with the `config` given."""
        path = self.claude / "flowkit" / "sessions.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"places": {}, "sessions": {sid(c): {"backend": "tmux", "place": "%1", "config": config}
                                                               for c, config in by_letter.items()}}))

    def row(self, name, sid, cwd, status="busy", pid=4242):
        return {"id": sid[:8], "sessionId": sid, "name": name, "cwd": str(cwd), "kind": "interactive",
                "status": status, "pid": pid, "startedAt": int(time.time() * 1000)}

    def cli(self, *args, at=None):
        env = {**os.environ, **({"FLOWKIT_CAPACITY_NOW": str(at)} if at else {})}
        return subprocess.run(["python3", str(CAPACITY), *args], capture_output=True, text=True, env=env)

    def log_events(self):
        path = self.claude / "capacity" / "log.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def held(self):
        return {p.stem: json.loads(p.read_text())["session"]
                for p in (self.claude / "capacity" / "resources").glob("*.json")}

    def lock_free(self):
        """Whether nobody holds capacity's lock right now, this process included."""
        fd = os.open(self.claude / "capacity" / ".lock", os.O_RDWR | os.O_CREAT)
        try:
            capacity.fcntl.flock(fd, capacity.fcntl.LOCK_EX | capacity.fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def devices(self):
        app = self.repo("app")
        self.conf.write_text(f"[{app}]\nresource simulator = a device check\nresource emulator = a device check\n")
        return app

    def story(self, slug, text):
        (self.claude / "stories" / f"{slug}.md").write_text(text)

    def arm(self, name, story, t, **more):
        """An open watch, as scripts/watch.py keeps it: only what a status line reads of an arm file."""
        path = self.claude / "flowkit" / "watches" / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "name": name, "story": story, "state": "pending", "phase": "pipeline", "sha": "1" * 40, "armed": t - 600,
            "url": f"https://gitlab.com/g/p/-/merge_requests/{name.partition('!')[2]}", "polled": t - 60,
            "answer": "pipeline running", "on_green": {"run": "", "prompt": ""}, "rev": 3, **more}))
        return path

    def repo(self, name):
        path = self.tmp / name
        path.mkdir()
        git("-C", str(path), "init", "-q")
        git("-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
            "--allow-empty", "-m", "init")
        return path

    def test_no_file_is_three_slots_and_no_resources(self):
        cfg = capacity.load_config(self.conf)
        self.assertEqual(cfg["slots"], 3)
        self.assertEqual(cfg["repos"], {})
        self.assertEqual(capacity.declared(cfg), set())

    def test_init_writes_a_starter_file_and_leaves_an_existing_one(self):
        repo = self.tmp / "app"
        repo.mkdir()
        for args in (["--slots", "0"], ["--resource", "simulator=install a build"],
                     ["--repo", str(repo), "--resource", "two words=install a build"],
                     ["--repo", str(repo), "--resource", "simulator="],
                     ["--repo", str(repo), "--resource", "simulator=a build # the newest"]):
            out = self.cli("init", *args)
            self.assertEqual((out.returncode, out.stdout), (2, ""), args)
            self.assertTrue(out.stderr.startswith("capacity init: "), out.stderr)
        self.assertFalse(self.conf.exists(), "an answer that would not read back writes nothing")
        out = self.cli("init", "--slots", "4", "--repo", str(repo), "--resource",
                       "simulator=install a build, run a device check", "--resource", "backend = start the local stack")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertEqual(out.stdout.splitlines()[0], f"capacity.conf: wrote {self.conf}")
        self.assertEqual(out.stdout.split("\n", 1)[1], self.conf.read_text(), "it prints the file it wrote")
        cfg = capacity.load_config()
        self.assertEqual((cfg["slots"], cfg["repos"]), (4, {str(repo): {"resources": {
            "simulator": "install a build, run a device check", "backend": "start the local stack"}}}))
        text = self.conf.read_text()
        out = self.cli("init", "--slots", "9", "--repo", str(repo), "--resource", "emulator=boot it")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, f"capacity.conf: {self.conf} exists, left as it is"))
        self.assertEqual(self.conf.read_text(), text)

    def test_init_with_no_answers_writes_the_defaults(self):
        self.assertEqual(self.cli("init").returncode, 0)
        self.assertIn("\nslots = 3\n", self.conf.read_text())
        self.assertEqual(capacity.load_config(), {**capacity.DEFAULTS, "weights": {}, "caps": {}, "unmarked": "", "repos": {},
                                                  "stops": {}, "priority": [], "labels": {}})

    def test_machine_keys_only(self):
        self.conf.write_text("slots = 5   # more\nslice_minutes = 40\ncoordinator_growth = 250k\n")
        cfg = capacity.load_config(self.conf)
        self.assertEqual((cfg["slots"], cfg["slice_minutes"], cfg["coordinator_growth"]), (5, 40, 250_000))
        self.assertEqual(cfg["repos"], {})

    def test_repo_section_with_resources(self):
        app = self.repo("app")
        self.conf.write_text(f"slots = 4\n\n[{app}]\nslots = 2\nresource simulator = install a build\n"
                             "resource backend  = start the local stack\n")
        cfg = capacity.load_config(self.conf)
        section = capacity.repo_section(cfg, app)
        self.assertEqual(section["slots"], 2)
        self.assertEqual(section["resources"], {"simulator": "install a build", "backend": "start the local stack"})
        self.assertEqual(capacity.declared(cfg), {"simulator", "backend"})
        self.assertIsNone(capacity.repo_section(cfg, self.repo("other")))

    def test_a_worktree_inherits_its_main_checkouts_section(self):
        app = self.repo("app")
        tree = self.tmp / "app-wt"
        git("-C", str(app), "worktree", "add", "-q", str(tree), "-b", "side")
        self.conf.write_text(f"[{app}]\nresource emulator = run a device check\n")
        cfg = capacity.load_config(self.conf)
        self.assertEqual(capacity.main_checkout(tree), str(app))
        self.assertEqual(capacity.repo_section(cfg, tree)["resources"], {"emulator": "run a device check"})

    def test_a_bad_line_is_skipped(self):
        self.conf.write_text("slots = many\nresource orphan = x\nnonsense\nslots = 2\n")
        r = subprocess.run(["python3", "-c", f"import importlib.util as u; s=u.spec_from_file_location('c', '{CAPACITY}');"
                            f"m=u.module_from_spec(s); s.loader.exec_module(m); print(m.load_config(m.Path('{self.conf}'))['slots'])"],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "2")
        self.assertEqual(len(r.stderr.strip().splitlines()), 3)

    def test_liveness_is_three_valued(self):
        sid = "a" * 8 + "-0000-0000-0000-" + "0" * 12
        self.agents([self.row("x", sid, self.tmp)])
        rows = capacity.snapshot()
        self.assertEqual(capacity.liveness(rows, sid), "live")
        self.assertEqual(capacity.liveness(rows, "b" * 36), "dead")
        for mode in ("fail", "hang", "shape"):
            self.agents([], mode)
            started = time.time()
            self.assertIsNone(capacity.snapshot(), mode)
            self.assertLess(time.time() - started, 5, mode)
            self.assertEqual(capacity.liveness(None, sid), "unknown")
            self.assertIsNone(capacity.chains(None))
            self.assertIsNone(capacity.slots(capacity.load_config(), None))

    def restarted(self, sid, phase="back", **more):
        """restart.py's job of a session, done by this process, whose folder is `folder`."""
        path = self.claude / "flowkit" / "restarts" / f"{sid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"session": sid, "name": "demo-s1", "phase": phase, "ended": T, "pid": 4242,
                                    "worker": {"pid": os.getpid(), "born": capacity.born(os.getpid())}, **more}))
        return path

    def test_a_process_is_named_by_its_pid_and_its_start(self):
        own = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (own.kill(), own.wait()))
        born = capacity.born(own.pid)
        self.assertAlmostEqual(datetime.strptime(born, "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc).timestamp(), time.time(), delta=5)
        self.assertEqual((capacity.runs({"pid": own.pid, "born": born}), capacity.runs({"pid": own.pid, "born": "Thu Dec 25 01:50:00 2025"})),
                         (True, False), "its pid came round again")
        with mock.patch.object(capacity, "born", return_value=""):
            self.assertTrue(capacity.runs({"pid": own.pid, "born": born}), "ps says nothing: it lives, so it is that one")
        own.kill()
        own.wait()
        self.assertEqual((capacity.born(own.pid), capacity.born(None), capacity.runs({"pid": own.pid, "born": born})), ("", "", False))
        for none in (None, {}, {"pid": None, "born": ""}, "x"):
            self.assertFalse(capacity.runs(none), none)

    def test_a_session_that_is_being_restarted_keeps_its_slot_and_its_devices(self):
        """Between its process's end and its return nothing lists it: its job stands in, while what restarts it runs."""
        app, a = self.devices(), sid("a")
        self.story("demo", "> launched demo-s1\n")
        listed = [self.row("demo-s1", a, app)]
        self.agents(listed)
        t = time.time()
        self.assertEqual(capacity.take(capacity.snapshot(), a, {"simulator"}, t=t)[0], 0)
        used = lambda: capacity.slots(capacity.load_config(), capacity.chains(capacity.snapshot(), t))["used"]
        job = self.restarted(a, "waiting", folder=str(app))
        self.assertEqual(capacity.snapshot(), listed, "it still runs")
        for phase in ("ending", "back"):
            self.restarted(a, phase, folder=str(app))
            self.agents(listed)
            self.assertEqual(capacity.snapshot(), listed, "listed as itself")
            self.agents([])
            self.assertEqual(capacity.snapshot(), [{"pid": os.getpid(), "sessionId": a, "name": "demo-s1", "cwd": str(app), "kind": "interactive",
                                                    "status": "busy", "startedAt": int(T * 1000)}])
            self.agents([{k: v for k, v in listed[0].items() if k != "pid"}])
            self.assertEqual([r.get("pid") for r in capacity.snapshot()], [None, os.getpid()], "listed with no process")
            self.agents([])
            capacity.refresh(capacity.snapshot(), t + 3 * 3600)
            self.assertEqual((used(), self.held()), (1, {"simulator": a}), phase)
        for mode in ("fail", "shape"):
            self.agents([], mode)
            self.assertIsNone(capacity.snapshot(), "unknown stays unknown")
        self.agents([])
        for over in ({"phase": "failed"}, {"phase": "waiting"}, {"worker": {"pid": os.getpid(), "born": "another's"}}, {"worker": None}, {"session": None}):
            self.restarted(a, **{"phase": "back", "folder": str(app), **over})
            self.assertEqual(capacity.snapshot(), [], over)
        job.write_text("{")
        job.with_name(f"{a}.asked.json").write_text(json.dumps({"at": T, "by": "", "cuts": []}))
        self.assertEqual((capacity.snapshot(), used()), ([], 0))
        capacity.refresh(capacity.snapshot(), t)
        self.assertEqual(self.held(), {}, "it did not come back: what it held is free")

    def test_a_restart_that_ends_the_session_while_claude_lists_is_seen(self):
        a = sid("a")
        def listing():
            self.restarted(a, "ending", folder=str(self.tmp))
            return []
        with mock.patch.object(capacity, "listed_agents", side_effect=listing):
            self.assertEqual([r["sessionId"] for r in capacity.snapshot()], [a], "read once more behind the list")
        job = self.claude / "flowkit" / "restarts" / f"{a}.json"
        with mock.patch.object(capacity, "listed_agents", side_effect=lambda: job.unlink() or []):
            self.assertEqual([r["sessionId"] for r in capacity.snapshot()], [a], "and before it: back since, and not in that list yet")

    def test_a_kill_at_the_timeout_that_finds_the_group_gone_is_unknown(self):
        # `claude agents` ends just after the timeout: its leader exited, not yet reaped, and killpg says EPERM
        proc = mock.Mock(pid=4242)
        proc.communicate.side_effect = [subprocess.TimeoutExpired("claude", 15), ("", None)]
        with mock.patch.object(capacity.subprocess, "Popen", return_value=proc), \
                mock.patch.object(capacity.os, "killpg", side_effect=PermissionError(1, "Operation not permitted")) as kill:
            self.assertIsNone(capacity.snapshot())
        kill.assert_called_once_with(4242, signal.SIGKILL)
        self.assertEqual(proc.communicate.call_count, 2)

    def test_slot_count(self):
        app, lib, other = self.repo("app"), self.repo("lib"), self.repo("other")
        tree = self.tmp / "app-wt"
        git("-C", str(app), "worktree", "add", "-q", str(tree), "-b", "s2")
        (app / "sub").mkdir()
        ids = {n: f"{i:08x}-0000-0000-0000-000000000000" for i, n in enumerate(
            ["demo-s1", "demo-s2", "demo-review", "demo-report", "demo-coord", "lone", "demo-s0", "side-s1", "back"])}
        self.story("demo", f"> launched demo-review\n\n## demo-s1 · 2026-11-13 10:00\nSession: {ids['demo-s1']}\n"
                           f"Next: started demo-s2 (opus/high)\n\n## demo-s0 · 2026-11-12 09:00\n"
                           f"Session: {ids['demo-s0']}\nNext: started demo-s1\n")
        self.story("side", "> launched side-s1\n> launched back\n## back · 2026-11-13 08:00\n"
                           f"Session: {ids['back']}\n")
        self.story("demo.tests", "> launched lone\n")
        rows = [self.row("demo-s1", ids["demo-s1"], app, "idle"),  # closed and idle: out
                self.row("demo-s2", ids["demo-s2"], tree / ".", "busy"),  # the next slice in a worktree
                self.row("demo-review", ids["demo-review"], tree, "idle"),  # same tree: shares the slot
                self.row("demo-report", ids["demo-report"], app),  # reporter: out
                self.row("demo-coord", ids["demo-coord"], app),  # coordinator: out
                self.row("lone", ids["lone"], other),  # in no story: out
                self.row("demo-s0", ids["demo-s0"], app, pid=None),  # no pid: out
                self.row("side-s1", ids["side-s1"], lib, "idle"),  # stalled below
                self.row("back", ids["back"], app / "sub", "busy")]  # closed but busy again: counts
        self.agents(rows)
        transcript = self.claude / "projects" / "-x" / f"{ids['side-s1']}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n")
        old = time.time() - 3 * 3600
        os.utime(transcript, (old, old))
        self.conf.write_text(f"[{app}]\nslots = 1\n")
        found = capacity.chains(capacity.snapshot())
        by_tree = {c["tree"]: c for c in found}
        self.assertEqual(set(by_tree), {str(tree), str(lib), str(app)})
        self.assertEqual(sorted(s["name"] for s in by_tree[str(tree)]["sessions"]), ["demo-review", "demo-s2"])
        self.assertEqual((by_tree[str(tree)]["story"], by_tree[str(tree)]["repo"]), ("demo", str(app)))
        self.assertEqual(by_tree[str(lib)]["state"], "stalled")
        self.assertEqual([s["name"] for s in by_tree[str(app)]["sessions"]], ["back"])
        used = capacity.slots(capacity.load_config(), found)
        self.assertEqual((used["slots"], used["used"]), (3, 2))
        self.assertEqual(used["repos"], {str(app): {"slots": 1, "used": 2}})

    def test_stories_sharing_a_tree_are_chains_of_their_own(self):
        app = self.repo("app")
        self.conf.write_text("slots = 2\n")
        sa, sb = "a" * 8 + "-1111-1111-1111-" + "1" * 12, "b" * 8 + "-1111-1111-1111-" + "1" * 12
        self.story("sa", "> launched sa-s1\n")
        self.story("sb", "> launched sb-s1\n")
        rows = [self.row("sa-s1", sa, app), self.row("sb-s1", sb, app)]
        self.agents(rows)
        found = capacity.chains(rows)
        self.assertEqual([(c["tree"], c["story"]) for c in found], [(str(app), "sa"), (str(app), "sb")])
        self.assertEqual(capacity.slots(capacity.load_config(), found)["used"], 2)
        code, msg = capacity.gate(rows, "4242", app, "sc", "sc-s1", "", [], {}, dry=True)
        self.assertIn(" · slots 2/2 (dry run", msg, "a third story in the same checkout needs a slot")
        self.assertEqual(capacity.gate(rows, "4242", app, "sa", "sa-review", "", [], {}, dry=True), (0, "new chain"),
                         "a review beside its own story's slice shares that slot")
        me = {"sessionId": sa, "name": "sa-s1", "cwd": str(app)}
        self.assertEqual((capacity.continues(me, "sa", str(app)), capacity.continues(me, "sc", str(app))), (True, False))

    def test_a_launching_marker_holds_its_tree_while_its_pid_lives(self):
        app = self.repo("app")
        launching = self.claude / "capacity" / "launching"
        launching.mkdir(parents=True)
        (launching / f"{os.getpid()}.json").write_text(json.dumps({"tree": str(app), "story": "demo"}))
        dead = subprocess.Popen(["true"])
        dead.wait()
        (launching / f"{dead.pid}.json").write_text(json.dumps({"tree": str(self.repo("lib")), "story": "x"}))
        found = capacity.chains(capacity.snapshot())
        self.assertEqual([(c["tree"], c["state"], c["story"]) for c in found], [(str(app), "launching", "demo")])


    def test_two_processes_taking_at_once(self):
        app = self.devices()
        ids = [f"{i:08x}-1111-1111-1111-111111111111" for i in range(6)]
        self.agents([self.row(f"s{i}", sid, app) for i, sid in enumerate(ids)])
        env = {**os.environ}
        procs = [subprocess.Popen(["python3", str(CAPACITY), "take", "simulator,emulator", "--session", sid],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) for sid in ids]
        codes = [p.wait() for p in procs]
        for p in procs:
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(sorted(codes), [0, 1, 1, 1, 1, 1])
        winner = ids[codes.index(0)]
        self.assertEqual(self.held(), {"simulator": winner, "emulator": winner})
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "take"])

    def test_all_or_nothing_and_the_union_rule(self):
        app = self.devices()
        a, b = "a" * 8 + "-2222-2222-2222-" + "2" * 12, "b" * 8 + "-2222-2222-2222-" + "2" * 12
        self.agents([self.row("demo-s1", a, app), self.row("demo-s2", b, app)])
        self.assertEqual(self.cli("take", "simulator", "--session", a).returncode, 0)
        r = self.cli("take", "simulator", "emulator", "--session", b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("simulator is held by demo-s1", r.stderr)
        self.assertEqual(self.held(), {"simulator": a})  # b got nothing, not even the free emulator
        r = self.cli("take", "emulator", "--session", a)
        self.assertEqual(r.returncode, 3)
        self.assertIn("holding simulator outside the set", r.stderr)
        self.assertEqual(self.cli("take", "simulator,emulator", "--session", a).returncode, 0)
        self.assertEqual(self.held(), {"simulator": a, "emulator": a})
        self.assertEqual(self.cli("take", "printer", "--session", a).returncode, 2)
        self.assertEqual(self.cli("release", "emulator", "--session", a).returncode, 0)
        self.assertEqual(self.held(), {"simulator": a})
        self.cli("release", "--session", a)
        self.assertEqual(self.held(), {})
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "take", "release", "release"])

    def test_free_rules(self):
        app = self.devices()
        idle, closed, dead, other = (f"{c * 8}-3333-3333-3333-333333333333" for c in "abcd")
        rows = [self.row("demo-s1", idle, app, "idle"), self.row("demo-s2", closed, app, "idle"),
                self.row("x", dead, app), self.row("y", other, app)]
        self.agents(rows)
        t = time.time()
        self.assertEqual(self.cli("take", "simulator", "--session", idle, at=t).returncode, 0)
        self.assertEqual(self.cli("take", "emulator", "--session", closed, at=t).returncode, 0)
        self.assertEqual(self.cli("take", "simulator", "--session", other, at=t + 10 * 60).returncode, 1)
        self.story("demo", f"## demo-s2 · 2026-11-13 10:00\nSession: {closed}\n")
        self.agents([], "fail")  # liveness unknown: nothing goes, not even the closed holder's
        self.assertEqual(self.cli("take", "simulator,emulator", "--session", other, at=t + 5 * 3600).returncode, 1)
        self.assertEqual(self.held(), {"simulator": idle, "emulator": closed})
        self.agents(rows)
        self.assertEqual(self.cli("take", "simulator,emulator", "--session", other, at=t + 31 * 60).returncode, 0)
        frees = {e["resource"]: e["reason"] for e in self.log_events() if e["event"] == "free"}
        self.assertEqual(frees, {"simulator": "idle", "emulator": "closed"})
        self.agents(rows[:3])  # other's pid is gone
        self.assertEqual(self.cli("take", "simulator", "--session", dead, at=t + 32 * 60).returncode, 0)
        reclaim = [e for e in self.log_events() if e["event"] == "reclaim"]
        self.assertEqual([(e["resource"], e["session"], e["holder"]) for e in reclaim],
                         [("emulator", other, "y"), ("simulator", other, "y")])

    def test_the_users_test_hold(self):
        app = self.devices()
        a = "a" * 8 + "-4444-4444-4444-" + "4" * 12
        self.agents([self.row("demo-s1", a, app)])
        t = time.time()
        r = self.cli("hold", "simulator", "--for", "me", "--minutes", "60", at=t)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.cli("take", "simulator", "--session", a, at=t + 59 * 60).returncode, 1)
        self.cli("hold", "simulator", "--for", "me", "--minutes", "60", at=t + 59 * 60)  # renewed
        self.agents([], "hang")  # a test hold runs out on the clock alone
        self.assertEqual(self.cli("take", "simulator", "--session", a, at=t + 100 * 60).returncode, 1)
        self.assertEqual(self.cli("take", "simulator", "--session", a, at=t + 120 * 60).returncode, 0)
        self.assertEqual([(e["event"], e.get("reason")) for e in self.log_events()],
                         [("hold", None), ("hold", None), ("free", "expired"), ("take", None)])
        self.assertEqual(self.cli("hold", "simulator", "--for", "me").returncode, 1)
        self.assertEqual(self.cli("release", "--for", "me").stdout.strip(), "held nothing")

    def stops(self, command, more=""):
        """Two devices, the simulator with a stop line: (the repo, the file a stub command writes)."""
        app = self.repo("app")
        self.conf.write_text(f"{more}[{app}]\nresource simulator = a device check\nresource emulator = a device check\n"
                             f"stop simulator = {command}\n")
        return app, self.tmp / "stopped"

    def mark(self, name="simulator"):
        return capacity.stamps().get(name, {}).get("state")

    def test_a_stop_line_and_its_minutes(self):
        app = self.repo("app")
        self.conf.write_text(f"stop_minutes = 5\nstop early = no\n[{app}]\nresource simulator = s\n"
                             "stop simulator = /Users/me/bin/stop-devices --all\nstop simulator = other\n"
                             "stop simulator = /Users/me/bin/stop-devices --all\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = capacity.load_config(self.conf)
        self.assertEqual((cfg["stop_minutes"], cfg["stops"]), (5, {"simulator": "/Users/me/bin/stop-devices --all"}))
        self.assertEqual([line.split(": ", 1)[1] for line in err.getvalue().splitlines()],
                         ["a stop line belongs under a [<repo path>] section", "simulator already has another stop line"])
        self.assertEqual(capacity.load_config(self.tmp / "none")["stop_minutes"], 20)

    def test_a_resource_left_free_is_stopped_once(self):
        app, out = self.stops(f"echo down >> {self.tmp / 'stopped'}")
        a = "a" * 8 + "-5555-5555-5555-" + "5" * 12
        rows = [self.row("demo-s1", a, app)]
        self.agents(rows)
        t = int(time.time())
        self.assertEqual(capacity.idle(rows, t), [], "never leased: no clock")
        self.assertIsNone(self.mark())
        self.assertEqual(capacity.take(rows, a, {"simulator", "emulator"}, t=t)[0], 0)
        capacity.idle(rows, t + 60)
        self.assertEqual((self.mark(), self.mark("emulator")), ("held", None), "no stop line, no stamp")
        capacity.release(rows, a, t=t + 120)
        self.assertEqual(capacity.idle(rows, t + 180), [])
        self.assertEqual(capacity.stamps()["simulator"], {"state": "free", "since": t + 180, "tries": 0})
        self.assertEqual(capacity.idle(rows, t + 180 + 19 * 60), [])
        self.assertFalse(out.exists())
        said = capacity.idle(rows, t + 180 + 20 * 60)
        self.assertEqual(out.read_text(), "down\n")
        self.assertEqual(len(said), 1)
        self.assertIn("simulator: stopped, free since", said[0])
        stop = [e for e in self.log_events() if e["event"] == "stop"]
        self.assertEqual([(e["resource"], e["since"], e["minutes"], e["code"], e["tries"]) for e in stop],
                         [("simulator", t + 180, 20, 0, 1)])
        self.assertEqual((self.mark(), self.held()), ("stopped", {}))
        capacity.idle(rows, t + 3 * 3600)
        self.assertEqual(out.read_text(), "down\n", "once per free spell")
        r = self.cli("status")
        self.assertIn("resource simulator · free · stopped ", r.stdout)
        self.assertIn("resource emulator · free\n", r.stdout)
        code, msg = capacity.take(rows, a, {"simulator"}, t=t + 4 * 3600)
        self.assertEqual(code, 0)
        self.assertRegex(msg, r"^took simulator; simulator was stopped at \d\d:\d\d, left free: start it first$")
        capacity.idle(rows, t + 4 * 3600 + 60)
        capacity.release(rows, a, t=t + 4 * 3600 + 120)
        capacity.idle(rows, t + 4 * 3600 + 180)
        capacity.idle(rows, t + 4 * 3600 + 180 + 20 * 60)
        self.assertEqual(out.read_text(), "down\ndown\n", "the next lease starts the next spell")

    def test_a_lease_a_test_hold_a_launch_or_a_command_keeps_it_up(self):
        app, out = self.stops(f"echo down >> {self.tmp / 'stopped'}")
        self.conf.write_text(self.conf.read_text() + "audit simulator = xcrun simctl\n")
        a, b = ("a" * 8 + "-6666-6666-6666-" + "6" * 12, "b" * 8 + "-6666-6666-6666-" + "6" * 12)
        rows = [self.row("demo-s1", a, app), self.row("other-s1", b, app)]
        self.agents(rows)
        t = int(time.time())

        def spell(start):
            """Taken, seen held, released, seen free at start + 120."""
            self.assertEqual(capacity.take(rows, a, {"simulator"}, t=start)[0], 0)
            capacity.idle(rows, start + 30)
            capacity.release(rows, a, t=start + 60)
            capacity.idle(rows, start + 120)
            self.assertEqual(self.mark(), "free")
            return start + 120

        free = spell(t)
        self.assertEqual(capacity.take(rows, b, {"simulator"}, t=free + 10 * 60)[0], 0)  # a session takes it
        capacity.idle(rows, free + 25 * 60)
        self.assertEqual((self.mark(), out.exists()), ("held", False))
        capacity.release(rows, b, t=free + 26 * 60)
        capacity.idle(rows, free + 27 * 60)
        self.assertEqual(capacity.stamps()["simulator"]["since"], free + 27 * 60, "the clock starts again")
        capacity.hold(rows, {"simulator"}, 60, t=free + 30 * 60)  # the user's test hold
        capacity.idle(rows, free + 60 * 60)
        self.assertEqual((self.mark(), out.exists()), ("held", False))
        capacity.idle(rows, free + 91 * 60)  # the hold ran out: free from here
        self.assertEqual(self.mark(), "free")
        capacity.reserve(os.getpid(), str(app), "demo", "demo-s2", {"simulator"}, free + 100 * 60)  # a launch in flight
        capacity.idle(rows, free + 200 * 60)
        self.assertEqual((self.mark(), self.held(), out.exists()), ("held", {"simulator": f"launch:{os.getpid()}"}, False))
        (self.claude / "capacity" / "resources" / "simulator.json").unlink()
        (self.claude / "capacity" / "launching" / f"{os.getpid()}.json").unlink()
        free = free + 201 * 60
        capacity.idle(rows, free)
        capacity.audit({"session_id": b, "cwd": str(app), "tool_input": {"command": "xcrun simctl install booted App.app"}},
                       t=free + 15 * 60)  # a session's command without the lease
        self.assertEqual(capacity.idle(rows, free + 20 * 60), [])
        self.assertEqual(capacity.idle(rows, free + 34 * 60), [])
        (self.claude / "capacity" / "queue").mkdir(parents=True, exist_ok=True)
        entry = self.claude / "capacity" / "queue" / "7.json"
        entry.write_text(json.dumps({"id": 7, "name": "next-s1", "tree": str(app), "needs": ["simulator"], "queued": free}))
        self.assertEqual(capacity.idle(rows, free + 40 * 60), [], "a queued launch waits for it")
        entry.unlink()
        self.assertFalse(out.exists())
        self.assertEqual(len(capacity.idle(rows, free + 41 * 60)), 1)
        stop = [e for e in self.log_events() if e["event"] == "stop"]
        self.assertEqual([(e["since"], e["minutes"]) for e in stop], [(free + 15 * 60, 26)])
        capacity.audit({"session_id": b, "cwd": str(app), "tool_input": {"command": "xcrun simctl boot X"}},
                       t=free + 50 * 60)
        capacity.idle(rows, free + 120 * 60)
        self.assertEqual((self.mark(), out.read_text()), ("stopped", "down\n"), "a command starts no clock")

    def test_a_failing_stop_is_tried_five_times_then_told(self):
        app, out = self.stops(f"echo no >> {self.tmp / 'stopped'}; echo still booted; exit 3")
        told = self.tmp / "told"
        a = "a" * 8 + "-7777-7777-7777-" + "7" * 12
        rows = [self.row("demo-s1", a, app)]
        self.agents(rows)
        t = int(time.time())
        capacity.take(rows, a, {"simulator"}, t=t)
        capacity.idle(rows, t + 30)
        capacity.release(rows, a, t=t + 60)
        capacity.idle(rows, t + 120)
        due = t + 120 + 20 * 60
        for n in range(1, 5):
            said = capacity.idle(rows, due + (n - 1) * 60)
            self.assertIn(f"simulator: stop failed (exit 3), try {n} of 5", said[0])
            self.assertEqual((self.mark(), self.held(), told.exists()), ("free", {}, False))
        capacity.idle(rows, due + 4 * 60)
        self.assertEqual(self.mark(), "failed")
        self.assertEqual(told.read_text(), "simulator: stop failed (exit 3) after 5 tries; it is still up\n")
        capacity.idle(rows, due + 5 * 60)
        self.assertEqual(out.read_text(), "no\n" * 5, "the spell is over")
        stop = [e for e in self.log_events() if e["event"] == "stop"]
        self.assertEqual([(e["code"], e["tries"], e["output"]) for e in stop], [(3, n, "still booted") for n in range(1, 6)])
        self.assertIn("resource simulator · free · stop failed (exit 3) ", self.cli("status").stdout)

    def test_a_stop_runs_outside_the_lock_holding_the_resource_and_is_killed_when_slow(self):
        b = "b" * 8 + "-8888-8888-8888-" + "8" * 12
        took = self.tmp / "took"
        app, _ = self.stops(f"python3 {CAPACITY} take simulator --session {b} > {took} 2>&1; echo $? >> {took}")
        a = "a" * 8 + "-8888-8888-8888-" + "8" * 12
        rows = [self.row("demo-s1", a, app), self.row("other-s1", b, app)]
        self.agents(rows)
        t = int(time.time())

        def spell(start):
            capacity.take(rows, a, {"simulator"}, t=start)
            capacity.idle(rows, start + 30)
            capacity.release(rows, a, t=start + 60)
            capacity.idle(rows, start + 120)

        spell(t - 3600)  # in the past: the command's own take reads the real clock
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_LOCK_WAIT": "5"}):
            said = capacity.idle(rows, t)
        self.assertLess(time.monotonic() - started, 4, "the take inside the command never waited for the lock")
        self.assertIn("simulator: stopped", said[0])
        answer = took.read_text()
        self.assertRegex(answer, r"^busy: simulator is being stopped, free for \d+ min since \d\d:\d\d: ask again in a minute\n")
        self.assertTrue(answer.endswith("\n1\n"), answer)
        self.assertEqual(self.held(), {})
        # a command that runs on: its whole group is killed, the lease goes only then, and it is a failure
        mark = self.tmp / "survived"
        self.conf.write_text(self.conf.read_text().split("stop simulator")[0] +
                             f"stop simulator = (sleep 2; echo late > {mark}) & sleep 30\n")
        spell(t + 3600)
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_STOP_TIMEOUT": "0.3"}):
            said = capacity.idle(rows, t + 3 * 3600)
        self.assertIn("simulator: stop failed (timeout), try 1 of 5", said[0])
        self.assertEqual((self.mark(), self.held()), ("free", {}))
        time.sleep(2.2)
        self.assertFalse(mark.exists(), "the child of the command went with it")
        # a lock nobody gives back: the pass leaves this minute out
        fd = os.open(self.claude / "capacity" / ".lock", os.O_RDWR)
        capacity.fcntl.flock(fd, capacity.fcntl.LOCK_EX)
        try:
            other = subprocess.run(["python3", "-c", f"import importlib.util as u, sys, json\n"
                                    f"s = u.spec_from_file_location('c', {str(CAPACITY)!r}); c = u.module_from_spec(s); "
                                    f"s.loader.exec_module(c)\nprint(json.dumps(c.idle([], {t + 4 * 3600})))"],
                                   capture_output=True, text=True, env={**os.environ, "FLOWKIT_CAPACITY_STOP_TIMEOUT": "0.3"})
        finally:
            os.close(fd)
        self.assertEqual((other.stdout.strip(), other.stderr), ("[]", ""))

    def test_no_stop_line_and_nothing_to_watch_cost_no_snapshot(self):
        app = self.devices()
        a = "a" * 8 + "-9999-9999-9999-" + "9" * 12
        rows = [self.row("demo-s1", a, app)]
        self.agents(rows)
        t = int(time.time())
        capacity.take(rows, a, {"simulator"}, t=t)
        self.agents([], "hang")
        start = time.monotonic()
        r = self.cli("idle")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertLess(time.monotonic() - start, 0.9, "no `claude agents` call without a stop line")
        self.assertFalse((self.claude / "capacity" / "idle").exists())
        capacity.release(rows, a, t=t + 60)
        self.conf.write_text(self.conf.read_text() + "stop simulator = exit 0\n")
        start = time.monotonic()
        r = self.cli("idle")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertLess(time.monotonic() - start, 0.9, "nothing leased and no clock: no `claude agents` call")
        self.agents(rows)
        capacity.take(rows, a, {"simulator"}, t=t + 120)
        self.assertEqual(self.cli("idle", at=t + 130).returncode, 0)
        self.assertEqual(self.mark(), "held")
        self.conf.write_text(self.conf.read_text().replace("stop simulator = exit 0\n", ""))
        self.assertEqual(self.cli("idle", at=t + 190).returncode, 0)
        self.assertEqual(capacity.stamps(), {}, "a stamp whose stop line went is removed")

    def test_a_story_file_slow_to_read_is_waited_for_before_the_lock_never_under_it(self):
        app, _ = self.stops("exit 0")
        a = "a" * 8 + "-7777-7777-7777-" + "7" * 12
        rows = [self.row("demo-s1", a, app)]
        self.agents(rows)
        t = int(time.time())
        capacity.take(rows, a, {"simulator"}, t=t)
        slow = self.claude / "stories" / "slow.md"
        os.mkfifo(slow)  # a story file that does not come: its reader waits until somebody writes
        proc = subprocess.Popen(["python3", str(CAPACITY), "idle"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, "FLOWKIT_CAPACITY_NOW": str(t + 60)})
        self.addCleanup(proc.communicate)
        self.addCleanup(proc.kill)
        deadline, pipe = time.monotonic() + 30, None
        while pipe is None:
            try:
                pipe = os.open(slow, os.O_WRONLY | os.O_NONBLOCK)  # refused until the pass reads it
            except OSError:
                self.assertIsNone(proc.poll(), "the pass ended without reading the story file")
                self.assertLess(time.monotonic(), deadline, "the pass never read the story file")
                time.sleep(0.05)
        self.addCleanup(lambda: pipe is None or os.close(pipe))
        self.assertTrue(self.lock_free(), "the pass holds the lock while it waits for a story file")
        os.write(pipe, b"# slow\n> launched slow-s1\n")
        os.close(pipe)
        pipe = None
        _, err = proc.communicate(timeout=30)  # a second read of the pipe, under the lock, would never end
        self.assertEqual((proc.returncode, err), (0, ""))
        self.assertEqual(self.mark(), "held", "and the pass did its work")

    def test_what_a_command_read_before_the_lock_it_does_not_read_again(self):
        app, lib, side = self.devices(), self.repo("lib"), self.repo("side")
        a, b, c = ("a" * 8 + "-6666-6666-6666-" + "6" * 12, "b" * 8 + "-6666-6666-6666-" + "6" * 12,
                   "c" * 8 + "-6666-6666-6666-" + "6" * 12)
        rows = [self.row("demo-s1", a, app, "idle"), self.row("lead", b, app), self.row("solo", c, side)]
        self.story("demo", "# demo\n> launched demo-s1 · 2026-11-30 10:00\n> launched lead · 2026-11-30 10:00\n")
        board = self.claude / "coordination" / "epic.md"
        board.parent.mkdir()
        board.write_text("# epic\nCoordinator: `lead` · 2026-11-30\n")
        transcript = self.claude / "projects" / "p" / f"{a}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n")
        os.utime(transcript, (time.time() - 3 * 3600,) * 2)
        capacity.write_json(self.claude / "capacity" / "queue" / "1.json", {
            "name": "next-s1", "story": "next", "tree": str(lib), "queued": time.time(), "by": "user"})
        real = subprocess.run

        def run(*args, **kw):
            self.assertTrue(self.lock_free(), f"under the lock: {args[0]}")
            return real(*args, **kw)
        with mock.patch.object(capacity, "_SEEN", None):
            capacity.see(rows)
            for gone in ("stories", "coordination", "projects"):
                shutil.rmtree(self.claude / gone)
            with mock.patch.object(capacity.subprocess, "run", run):
                data = capacity.status(rows)
                self.assertEqual(capacity.take(rows, c, {"simulator"})[0], 0, "a taker named in no story: asked before the lock")
                self.assertEqual(capacity.gate(rows, "4242", lib, "next", "next-s2", "", [], {}, dry=True)[0], 0)
            self.assertEqual([(ch["story"], ch["repo"], ch["state"], [s["name"] for s in ch["sessions"]]) for ch in data["chains"]],
                             [("demo", str(app), "stalled", ["demo-s1"])],
                             "the story files, the board and the transcript's time as they were before the lock")
            self.assertEqual([q["name"] for q in data["queue"]], ["next-s1"], "a queued launch's repository was read too")
            self.assertEqual(self.held()["simulator"], c)
        self.assertEqual(capacity.stories(), ({}, set()), "a process that called no see() reads at every call")

    def test_a_busy_lock_is_waited_for_then_gone_on_without(self):
        self.devices()
        (self.claude / "capacity").mkdir(parents=True)
        holder = subprocess.Popen(["python3", "-c", "import fcntl,sys,time; f=open(sys.argv[1],'a');"
                                   "fcntl.flock(f, fcntl.LOCK_EX); print('locked', flush=True); time.sleep(30)",
                                   str(self.claude / "capacity" / ".lock")], stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.kill)
        holder.stdout.readline()
        started = time.time()
        r = subprocess.run(["python3", str(CAPACITY), "take", "simulator", "--session", "x" * 36], capture_output=True,
                           text=True, env={**os.environ, "FLOWKIT_CAPACITY_LOCK_WAIT": "1"})
        self.assertGreaterEqual(time.time() - started, 1)
        self.assertEqual(r.returncode, 0)
        self.assertIn("going on without it", r.stderr)
        holder.kill()
        holder.wait()
        holder.stdout.close()


    def test_status_and_status_json(self):
        app = self.devices()
        self.conf.write_text("weight test = 1\ncap test = 1\n" + self.conf.read_text() +
                             "resource backend = the local stack\nstop backend = true\nslots = 1\nkind simulator = test\n")
        tree = self.tmp / "app-wt"
        git("-C", str(app), "worktree", "add", "-q", str(tree), "-b", "s2")
        lib = self.repo("lib")
        s2, review = "a" * 8 + "-5555-5555-5555-" + "5" * 12, "b" * 8 + "-5555-5555-5555-" + "5" * 12
        self.story("demo", "> launched demo-s2\n> launched demo-review\n")
        self.agents([self.row("demo-s2", s2, tree), self.row("demo-review", review, tree, "idle")])
        launching = self.claude / "capacity" / "launching"
        launching.mkdir(parents=True)
        (launching / f"{os.getpid()}.json").write_text(json.dumps({"tree": str(lib), "story": "side"}))
        t = time.time()
        (self.claude / "capacity" / "idle").mkdir()
        (self.claude / "capacity" / "idle" / "backend.json").write_text(json.dumps({"state": "stopped", "at": t - 600, "since": t - 1800}))
        (self.claude / "capacity" / "left").mkdir()
        (self.claude / "capacity" / "left" / "backend.json").write_text(json.dumps({"text": "s1 seed !3", "at": t - 900, "by": "demo-s1"}))
        self.assertEqual(self.cli("take", "simulator", "--session", s2, at=t).returncode, 0)
        self.assertEqual(self.cli("hold", "emulator", "--for", "me", "--minutes", "30", at=t).returncode, 0)
        (self.claude / "capacity" / "queue").mkdir()
        (self.claude / "capacity" / "queue" / "7.json").write_text(json.dumps(
            {"name": "next-s1", "story": "next", "tree": str(lib), "prompt": self.prompt("For-test: next#Guest checkout"),
             "argv": ["/p.md"], "needs": ["simulator"], "left": 2, "continuation": False, "queued": t, "by": "coordinator",
             "why": "slots 2/3", "eta": t + 3000, "asked": "Dana, Slack"}))
        self.arm("app!12", "demo", t)
        self.arm("lib!9", "side", t, state="fixing", answer="pipeline failed", red={"what": "pipeline failed"},
                 fix={"name": "side-fix-1", "state": "started", "at": t - 300, "tree": str(lib)})
        self.arm("lib!10", "next", t, state="waiting-base", waits={"base": "lib!9", "story": "side", "branch": "s9"})
        self.arm("lib!11", "next", t, phase="merge", sha="", polled=None, answer="")
        self.arm("rerun-cut", "rerun", t, state="waiting-at", url="", polled=None, answer="", at=t + 86400, says="the cut",
                 on_green={"run": "", "prompt": "/p.md", "repo": str(lib), "name": "rerun-s2"})
        (self.claude / "flowkit" / "watches" / ".lib!12.json.4242").write_text("{")  # a write caught halfway
        (self.claude / "flowkit" / "watches" / "poller.pid").write_text("4242")
        r = self.cli("status", at=t)
        self.assertEqual(r.returncode, 0, r.stderr)
        hm = time.strftime("%H:%M", time.localtime(t))
        until = time.strftime("%H:%M", time.localtime(t + 30 * 60))
        armed, asked = (time.strftime("%H:%M", time.localtime(t - s)) for s in (600, 60))
        mr = "https://gitlab.com/g/p/-/merge_requests"
        self.assertEqual(r.stdout.splitlines(), [
            "slots 2/3",
            "cap test 1/1 · demo",  # it holds the simulator: a test, though its weight's kind is unmarked (a tie at 1)
            f"repo {app} · 1/1",
            f"chain demo · running · {tree} · demo-s2 (busy), demo-review (idle)",
            f"chain side · launching · {lib} · flowkit-spawn pid {os.getpid()}",
            f"resource backend · free · stopped {time.strftime('%H:%M', time.localtime(t - 600))} · left by demo-s1 at "
            f"{time.strftime('%H:%M', time.localtime(t - 900))}: s1 seed !3",
            f"resource emulator · held for you until {until} (test hold)",
            f"resource simulator (test) · held by demo-s2 (demo) since {hm} (take)",
            f"queue #1 next-s1 (next) · id=7 · slots 2/3 · needs simulator · for you: Guest checkout · queued {hm} by coordinator · "
            f"priority from {time.strftime('%H:%M', time.localtime(t + 7200))}",  # no hour: demo-s2 did not say when it is done with it
            f"watch app!12 (demo) · pending · sha 1111111 · armed {armed} · asked {asked}: pipeline running · {mr}/12",
            f"watch lib!10 (next) · waiting-base (lib!9) · sha 1111111 · armed {armed} · asked {asked}: pipeline running · {mr}/10",
            f"watch lib!11 (next) · pending (merge) · armed {armed} · {mr}/11",
            f"watch lib!9 (side) · fixing (side-fix-1 started) · sha 1111111 · armed {armed} · asked {asked}: pipeline failed · {mr}/9",
            f"watch rerun-cut (rerun) · waiting-at (from {time.strftime('%Y-%m-%d %H:%M', time.localtime(t + 86400))}) · "
            f"sha 1111111 · armed {armed}"])
        data = json.loads((self.claude / "capacity" / "status.json").read_text())
        self.assertEqual(data["version"], capacity.STATUS_VERSION)
        self.assertEqual((data["agents"], data["used"], data["slots"]), ("known", 2, 3))
        self.assertEqual([(c["story"], c["state"]) for c in data["chains"]], [("demo", "running"), ("side", "launching")])
        self.assertEqual((data["caps"], [c["kinds"] for c in data["chains"]]),
                         ([{"kind": "test", "cap": 1, "used": 1, "chains": ["demo"]}], [["test"], []]))
        self.assertEqual({r["name"]: r["session"] for r in data["resources"]}, {"simulator": s2, "emulator": "me", "backend": None})
        self.assertEqual({r["name"]: r["stop"] for r in data["resources"]},
                         {"backend": {"state": "stopped", "at": t - 600, "code": None}, "emulator": None, "simulator": None},
                         "a free resource the minute pass stopped carries its stamp, a held one none")
        self.assertEqual([(w["name"], w["state"], w["fix"], w["waits"]) for w in data["watches"]], [
            ("app!12", "pending", None, None), ("lib!10", "waiting-base", None, "lib!9"), ("lib!11", "pending", None, None),
            ("lib!9", "fixing", {"name": "side-fix-1", "state": "started"}, None), ("rerun-cut", "waiting-at", None, None)])
        self.assertEqual([(w["starts"], w["at"], w["says"]) for w in data["watches"]], [(None, None, None)] * 4 + [("rerun-s2", t + 86400, "the cut")],
                         "the session a watch starts, the time it sleeps until and its event, of a timed watch alone")
        self.assertEqual(json.loads(self.cli("status", "--json", at=t).stdout), data)
        fixture = json.loads(FIXTURE.read_text().split("\nexport default ", 1)[1])
        self.assertEqual(fixture["version"], capacity.STATUS_VERSION)
        self.assertEqual(shape(fixture), shape(data))  # change the fixture with the schema, and the board with it
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "hold"])
        # whose tests a hold serves: both sides' rows have the same keys there too
        (self.claude / "stories" / "demo.tests.md").write_text("Login screen · !1 · iPhone 15 · building\n")
        self.assertEqual(self.cli("take", "simulator", "--session", s2, "--for-test", "demo#Login screen", at=t).returncode, 0)
        self.assertEqual(self.cli("ready", "--session", s2, at=t).returncode, 0)
        held, shown = (next(r for r in x["resources"] if r["name"] == "simulator")
                       for x in (json.loads(self.cli("status", "--json", at=t).stdout), fixture))
        self.assertEqual((held["phase"], shape(held["serves"])), (shown["phase"], shape(shown["serves"])))
        self.agents([], "fail")
        r = self.cli("status", at=t)
        self.assertTrue(r.stdout.startswith("slots ?/3 · claude agents did not answer"))
        self.assertEqual(r.stdout.splitlines()[1], "cap test ?/1")
        data = json.loads((self.claude / "capacity" / "status.json").read_text())
        self.assertEqual((data["agents"], data["used"], data["chains"]), ("unknown", None, []))
        self.assertEqual(data["caps"], [{"kind": "test", "cap": 1, "used": None, "chains": []}])
        self.assertEqual(len(data["resources"]), 3)

    def test_status_json_says_a_free_resource_was_stopped_until_a_lease_or_a_use(self):
        app = self.devices()
        self.conf.write_text(self.conf.read_text() + "stop simulator = true\nstop emulator = true\n")
        idle = self.claude / "capacity" / "idle"
        idle.mkdir(parents=True)
        t = time.time()
        (idle / "simulator.json").write_text(json.dumps({"state": "failed", "at": t - 600, "since": t - 1800, "code": 1}))
        (idle / "emulator.json").write_text(json.dumps({"state": "stopped", "at": t - 600, "since": t - 1800}))

        def stops():
            return {r["name"]: r["stop"] for r in capacity.status_data([], t)["resources"]}

        self.assertEqual(stops(), {"emulator": {"state": "stopped", "at": t - 600, "code": None},
                                   "simulator": {"state": "failed", "at": t - 600, "code": "exit 1"}}, "a code is words")
        (idle / "simulator.json").write_text(json.dumps({"state": "failed", "at": t - 600, "since": t - 1800, "code": "timeout"}))
        (idle / "emulator.used").write_text(json.dumps(t - 60))
        self.assertEqual(stops(), {"emulator": None, "simulator": {"state": "failed", "at": t - 600, "code": "timeout"}},
                         "a command a session ran on it since says nothing of the stop")
        a = "a" * 8 + "-5555-5555-5555-" + "5" * 12
        self.assertEqual(capacity.take([self.row("demo-s1", a, app)], a, {"simulator"}, t=t)[0], 0)
        self.assertEqual(stops(), {"emulator": None, "simulator": None}, "nor a lease")

    def test_the_minute_pass_writes_status_json_again_once_a_stopped_resource_was_used(self):
        """The audit stamps a command a session runs on a free resource and writes no status: the next
        minute pass does, once, so the file does not go on saying stopped."""
        app, _ = self.stops("exit 0")
        self.conf.write_text(self.conf.read_text() + "audit simulator = xcrun simctl\n")
        idle, status = self.claude / "capacity" / "idle", self.claude / "capacity" / "status.json"
        idle.mkdir(parents=True)
        t = int(time.time())
        (idle / "simulator.json").write_text(json.dumps({"state": "stopped", "at": t - 600, "since": t - 1800}))
        self.agents([])
        said = lambda: {r["name"]: r["stop"] for r in json.loads(status.read_text())["resources"]}["simulator"]  # noqa: E731
        self.assertEqual(self.cli("status", at=t).returncode, 0)
        self.assertEqual(said(), {"state": "stopped", "at": t - 600, "code": None})
        before = status.read_text()
        self.assertEqual((self.cli("idle", at=t + 60).returncode, status.read_text()), (0, before),
                         "a stop that stands: nothing to look at, nothing written")
        self.assertEqual(capacity.audit({"session_id": "b" * 8 + "-5555-5555-5555-" + "5" * 12, "cwd": str(app),
                                         "tool_input": {"command": "xcrun simctl boot booted"}}, t=t + 90), ["simulator"])
        self.assertEqual(said(), {"state": "stopped", "at": t - 600, "code": None}, "the audit writes no status")
        self.assertEqual((self.cli("idle", at=t + 120).returncode, said()), (0, None), "the next pass does")
        after = status.read_text()
        self.assertEqual((self.cli("idle", at=t + 180).returncode, status.read_text()), (0, after), "once")

    def test_a_label_line_or_a_resource_lines_bracket_names_a_device_and_status_says_its_kind(self):
        self.weighted()
        self.conf.write_text("label early = no\n" + self.conf.read_text()
                             + "resource phone = install a build on the test phone (Pixel 8, USB), hand over a test\n"
                             "resource port = a dev server ()\nkind phone = test\nlabel emulator = Android emulator\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = capacity.load_config()
        self.assertEqual(err.getvalue(), "capacity.conf:1: a label line belongs under a [<repo path>] section\n")
        self.assertEqual({n: capacity.label_of(cfg, n) for n in ("emulator", "phone", "port", "simulator")},
                         {"emulator": "Android emulator", "phone": "Pixel 8", "port": None, "simulator": None})
        data = capacity.status_data([], time.time())
        self.assertEqual({r["name"]: (r["label"], r["kind"], r["left"]) for r in data["resources"]}, {
            "emulator": ("Android emulator", "test", None), "phone": ("Pixel 8", "test", None),
            "port": (None, None, None), "simulator": (None, "test", None)})
        self.assertEqual([line for line in capacity.status_lines(data) if line.startswith("resource ")], [
            "resource emulator (Android emulator, test) · free", "resource phone (Pixel 8, test) · free",
            "resource port · free", "resource simulator (test) · free"])

    def test_a_build_left_on_a_device_stands_until_a_sessions_lease_or_command(self):
        """A rig leaves a build on the phone: status and the board say so, under the user's own hold
        too, until a session takes the phone, a launch needs it or a session runs a command on it."""
        app = self.devices()
        self.conf.write_text(self.conf.read_text() + "resource phone = install a build (Pixel 8, USB)\naudit phone = adb install\n")
        rig, other = "a" * 8 + "-7777-7777-7777-" + "7" * 12, "b" * 8 + "-7777-7777-7777-" + "7" * 12
        rows = [self.row("demo-rig", rig, app), self.row("other-s1", other, app)]
        self.agents(rows)
        t = int(time.time())
        build = "demo-s2 login https://gitlab.com/g/p/-/merge_requests/94"
        self.assertEqual(self.cli("release", "--session", rig, "--left", build, at=t).returncode, 2, "names first")
        self.assertEqual(self.cli("release", "phone", "--session", rig, "--left", " ", at=t).returncode, 2, "and a build")
        self.assertEqual(capacity.take(rows, rig, {"phone", "simulator"}, t=t)[0], 0)
        r = self.cli("release", "phone", "simulator", "--session", rig, "--left", build, at=t + 60)
        self.assertEqual((r.returncode, r.stdout), (0, "released phone, simulator; noted the build on phone, simulator\n"))
        note = {"text": build, "at": t + 60, "by": "demo-rig"}
        self.assertEqual(capacity.builds(), {"phone": note, "simulator": note})
        hm = time.strftime("%H:%M", time.localtime(t + 60))
        status = self.claude / "capacity" / "status.json"
        self.assertEqual({r["name"]: r["left"] for r in json.loads(status.read_text())["resources"]},
                         {"emulator": None, "phone": note, "simulator": note})
        self.assertIn(f"resource phone (Pixel 8) · free · left by demo-rig at {hm}: {build}", self.cli("status", at=t + 90).stdout)
        self.assertEqual(capacity.take(rows, other, {"emulator"}, t=t + 100)[0], 0)
        self.assertEqual(capacity.release(rows, rig, {"emulator", "phone"}, t=t + 110, left="x !1"),
                         (0, "held nothing; noted the build on phone"), "not on what another session holds")
        self.assertEqual(capacity.builds()["phone"], {"text": "x !1", "at": t + 110, "by": "demo-rig"})
        capacity.hold(rows, {"phone"}, 60, t=t + 120)
        self.assertEqual(capacity.audit({"session_id": other, "cwd": str(app), "tool_input": {"command": "git status"}}), [])
        self.assertIn("phone", capacity.builds(), "the user's own hold keeps it: he tests what is there")
        self.assertIn("left by demo-rig", [line for line in self.cli("status", at=t + 130).stdout.splitlines()
                                           if line.startswith("resource phone")][0])
        self.assertEqual(capacity.audit({"session_id": other, "cwd": str(app),
                                         "tool_input": {"command": "adb install app.apk"}}, t=t + 140), ["phone"])
        self.assertEqual((set(capacity.builds()), {r["name"]: r["left"] for r in json.loads(status.read_text())["resources"]}),
                         ({"simulator"}, {"emulator": None, "phone": None, "simulator": note}),
                         "a session's command ends it, and status.json says so at once")
        self.assertEqual(capacity.take(rows, rig, {"simulator"}, t=t + 150)[0], 0)
        self.assertEqual(capacity.builds(), {}, "a session's lease ends it")
        capacity.release(rows, rig, t=t + 160, left="y !2")
        self.assertEqual(capacity.builds(), {}, "with no names, nothing is noted")
        capacity.release(rows, rig, {"simulator"}, t=t + 170, left="y !2")
        capacity.reserve(os.getpid(), str(app), "demo", "demo-s3", {"simulator"}, t + 180)
        self.assertEqual(capacity.builds(), {}, "and so does a launch that needs it")
        self.assertEqual([e["resource"] for e in self.log_events() if e["event"] == "left"], ["phone", "simulator", "phone", "simulator"])

    def test_a_hold_for_a_story_joins_its_chain_and_counts_nothing_without_one(self):
        self.weighted()
        t = time.time()
        hm = time.strftime("%H:%M", time.localtime(t + 3600))
        r = self.cli("hold", "emulator", "--for", "me", "--story", "demo", at=t)
        self.assertEqual((r.returncode, r.stdout), (0, f"held emulator for you until {hm}\n"))
        self.assertEqual(json.loads((self.claude / "capacity" / "resources" / "emulator.json").read_text())["story"], "demo")
        rows = []
        self.assertEqual(self.used(rows), 0, "no chain of demo: the user's test of it is no test chain of its own")
        self.assertEqual(capacity.status_lines(capacity.status(rows, t))[:2],
                         ["slots 0/8", f"chain yours · test hold until {hm} · with demo, counts 0"])
        capacity.hold(rows, {"simulator"}, 60, t=t)  # one resource with no story: the hold counts on its own
        self.assertEqual(self.used(rows), 4)
        capacity.release(rows, capacity.ME, {"simulator"}, t=t)
        self.assertEqual(self.launch(rows, "demo", "Kind: implementation"), (0, "new chain"))
        self.assertEqual([(c["story"], c["weight"], c.get("with")) for c in capacity.chains(rows, t)],
                         [("demo", 0, "yours"), ("", 4, "demo")], "a chain of demo: one test with it, as from its session")

    def test_the_users_hold_keeps_a_stopped_mark_and_a_stop_under_way_is_busy(self):
        app, out = self.stops(f"echo down >> {self.tmp / 'stopped'}")
        self.conf.write_text(self.conf.read_text() + "audit simulator = xcrun simctl\n")
        a = "a" * 8 + "-8888-8888-8888-" + "8" * 12
        rows = [self.row("demo-s1", a, app)]
        self.agents(rows)
        t = int(time.time())
        hm = lambda s: time.strftime("%H:%M", time.localtime(s))  # noqa: E731
        capacity.take(rows, a, {"simulator"}, t=t)
        capacity.idle(rows, t + 60)
        capacity.release(rows, a, t=t + 120)
        capacity.idle(rows, t + 180)
        stop = {"session": f"launch:{os.getpid()}", "name": "idle stop", "story": "", "tree": "", "taken": t + 1380,
                "why": capacity.STOPPING, "until": t + 1440, "free": t + 180}
        (self.claude / "capacity" / "resources" / "simulator.json").write_text(json.dumps(stop))  # the pass mid-stop
        busy = f"busy: simulator is being stopped, free for 20 min since {hm(t + 180)}: ask again in a minute"
        self.assertEqual(capacity.take(rows, a, {"simulator"}, t=t + 1390), (1, busy))
        self.assertEqual(capacity.hold(rows, {"simulator"}, 60, t=t + 1390), (1, busy))
        (self.claude / "capacity" / "resources" / "simulator.json").unlink()
        self.assertEqual(len(capacity.idle(rows, t + 180 + 20 * 60)), 1)
        self.assertEqual(self.mark(), "stopped")
        stopped = capacity.stamps()["simulator"]["at"]
        self.assertEqual(capacity.hold(rows, {"simulator"}, 60, t=t + 1500), (0, (
            f"held simulator for you until {hm(t + 1500 + 3600)}; simulator was stopped at {hm(stopped)}: "
            "the session you tell starts it")))
        capacity.idle(rows, t + 1560)
        self.assertEqual(self.mark(), "stopped", "his hold keeps the mark: the session he tells still starts it")
        data = capacity.status_data(rows, t + 1570)
        self.assertEqual({r["name"]: r["stop"] for r in data["resources"]},
                         {"emulator": None, "simulator": {"state": "stopped", "at": stopped, "code": None}})
        self.assertIn(f"resource simulator · held for you until {hm(t + 5100)} (test hold) · stopped {hm(stopped)}",
                      capacity.status_lines(data))
        self.assertEqual(capacity.audit({"session_id": a, "cwd": str(app), "tool_input": {"command": "xcrun simctl boot X"}},
                                        t=t + 1600), ["simulator"])
        self.assertEqual({r["name"]: r["stop"] for r in capacity.status_data(rows, t + 1610)["resources"]},
                         {"emulator": None, "simulator": None}, "a session's command on it ends the mark")
        capacity.idle(rows, t + 1620)
        self.assertEqual(self.mark(), "held")
        capacity.idle(rows, t + 1500 + 3601)
        self.assertEqual(self.mark(), "free", "the hold run out, its free spell's clock starts")
        self.assertEqual(out.read_text(), "down\n")

    def test_the_users_hold_on_a_stopped_mark_starts_its_clock_once_it_ends_with_no_command_run(self):
        """Started by his own hands under his hold, it saw no session's command: once the hold ends, the pass counts
        its free spell and stops it again, as after any lease."""
        app, out = self.stops(f"echo down >> {self.tmp / 'stopped'}")
        a = "a" * 8 + "-8888-8888-8888-" + "8" * 12
        rows = [self.row("demo-s1", a, app)]
        self.agents(rows)
        t = int(time.time())
        capacity.take(rows, a, {"simulator"}, t=t)
        capacity.idle(rows, t + 60)
        capacity.release(rows, a, t=t + 120)
        capacity.idle(rows, t + 180)
        self.assertEqual(len(capacity.idle(rows, t + 180 + 20 * 60)), 1)
        capacity.hold(rows, {"simulator"}, 60, t=t + 1500)
        capacity.idle(rows, t + 1560)
        self.assertEqual(self.mark(), "stopped", "his hold keeps the mark")
        capacity.idle(rows, t + 1500 + 3601)
        self.assertEqual(self.mark(), "free", "the hold run out: its clock starts")
        self.assertEqual(len(capacity.idle(rows, t + 1500 + 3601 + 20 * 60)), 1)
        self.assertEqual(out.read_text(), "down\ndown\n")

    def test_a_watch_that_opens_or_goes_rewrites_its_part_of_status_json(self):
        path = self.claude / "capacity" / "status.json"
        t = time.time()
        arm = self.arm("app!12", "demo", t)
        capacity.write_watches(t)  # no snapshot yet: a whole one
        data = json.loads(path.read_text())
        self.assertEqual((data["version"], data["used"], [w["name"] for w in data["watches"]]), (3, 0, ["app!12"]))
        path.write_text(json.dumps({**data, "used": 2, "at": t - 900}))
        arm.unlink()
        self.agents([], "hang")
        capacity.write_watches()
        self.assertEqual(json.loads(path.read_text()), {**data, "used": 2, "at": t - 900, "watches": []},
                         "the rest stays as it was, and `claude agents` is not asked")
        self.agents([])
        path.write_text(json.dumps({**data, "version": 2}))
        capacity.write_watches(t)
        self.assertEqual(json.loads(path.read_text())["version"], 3, "an older snapshot is written anew")

    def test_a_watching_name_belongs_to_its_story(self):
        self.story("demo", "## demo-s2 · 2026-11-17 15:20\nSession: " + "a" * 8 + "-5555-5555-5555-" + "5" * 12 +
                   "\nNext: watching app!12 (https://gitlab.com/g/p/-/merge_requests/12)\n")
        self.assertEqual(capacity.stories()[0], {"demo-s2": "demo", "app!12": "demo"})
        # a text a close wrote for the user beside it, quoting another story's close, is no story
        (self.claude / "stories" / "a.reply.md").write_text("## other-s1 · 2026-11-17 15:00\nNext: started other-s2\n")
        self.assertEqual(capacity.stories()[0], {"demo-s2": "demo", "app!12": "demo"})

    def sleeper(self):
        """A live pid that is not this process: a launch's flowkit-spawn stand-in."""
        proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc.pid

    def prompt(self, header):
        path = self.tmp / f"p{len(list(self.tmp.glob('p*.md')))}.md"
        path.write_text(header + "\n\nToday: the slice.\nNeeds: not-in-the-header\n")
        return str(path)

    def queue(self):
        return [(e["name"], e["why"]) for e in capacity.entries()]

    def test_the_prompt_header(self):
        self.assertEqual(capacity.prompt_header(self.prompt("Repo: /r   Session: s2\nNeeds: simulator, backend\nLeft: 2")),
                         ({"simulator", "backend"}, 2))
        self.assertEqual(capacity.prompt_header(self.prompt("Repo: /r\nModel: opus   Needs: emulator   Left: 0")),
                         ({"emulator"}, 0))
        self.assertEqual(capacity.prompt_header(self.prompt("Repo: /r\nNeeds: none")), (set(), None))
        self.assertEqual(capacity.prompt_header(self.prompt("Repo: /r")), (set(), None), "the body is not the header")
        self.assertEqual(capacity.prompt_header(self.tmp / "missing.md"), (set(), None))

    def full_machine(self):
        """slots = 1, taken by a live chain `other` in its own repo; app declares the devices."""
        app = self.devices()
        self.conf.write_text("slots = 1\n" + self.conf.read_text())
        other = self.repo("other")
        sid = "0" * 8 + "-1111-1111-1111-" + "1" * 12
        self.story("other", "> launched other-s1\n")
        rows = [self.row("other-s1", sid, other, pid=os.getpid())]
        self.agents(rows)
        return app, rows, sid

    def test_a_full_machine_queues_a_new_chain(self):
        app, rows, _ = self.full_machine()
        prompt = self.prompt("Repo: /r\nNeeds: simulator\nLeft: 1")
        code, msg = capacity.gate(rows, "4242", app, "demo", "demo-s1", prompt, ["--name", "demo-s1", prompt], {})
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"^QUEUED #1, ~\d\d:\d\d · id=1 · slots 1/1$")
        (entry,) = capacity.entries()
        self.assertEqual({k: entry[k] for k in ("name", "story", "tree", "prompt", "argv", "needs", "left", "continuation", "by")},
                         {"name": "demo-s1", "story": "demo", "tree": str(app), "prompt": prompt,
                          "argv": ["--name", "demo-s1", prompt], "needs": ["simulator"], "left": 1,
                          "continuation": False, "by": "user"})
        self.assertEqual((self.held(), capacity.markers()), ({}, []), "a queued launch holds nothing")
        code, msg = capacity.gate(rows, "4243", self.repo("lib"), "side", "side-s1", "", [], {})
        self.assertEqual((code, self.queue()[1]), (capacity.QUEUED, ("side-s1", "slots 1/1")))
        self.assertIn("QUEUED #2,", msg)
        code, msg = capacity.gate(rows, "4244", app, "demo", "demo-s2", self.prompt("Needs: simulator"), [], {}, dry=True)
        self.assertEqual(code, 0)
        self.assertIn("QUEUED #3, ", msg)
        self.assertIn("(dry run: nothing queued)", msg)
        self.assertEqual(len(capacity.entries()), 2, "a dry run queues nothing")
        self.assertEqual([e["event"] for e in self.log_events()], ["queue", "queue"])

    def test_over_cap_launches_anyway(self):
        app, rows, _ = self.full_machine()
        pid = str(self.sleeper())
        code, msg = capacity.gate(rows, pid, app, "demo", "demo-s1", self.prompt("Needs: simulator"), [], {}, over_cap=True,
                                  held=90)
        self.assertEqual((code, msg), (0, "new chain"))
        self.assertEqual(self.held(), {"simulator": f"launch:{pid}"})
        self.assertEqual([m["pid"] for m in capacity.markers()], [pid])
        self.assertEqual([e["event"] for e in self.log_events()], ["over-cap", "take", "launch"])
        self.assertEqual(self.log_events()[-1]["held"], 90, "the load-hold seconds, not the leases")

    def test_a_continuation_never_waits_for_a_slot(self):
        app, rows, _ = self.full_machine()
        self.story("demo", "> launched demo-s1\n")
        me = {"sessionId": "d" * 8 + "-1111-1111-1111-" + "1" * 12, "name": "demo-s1", "cwd": str(app)}
        rows.append(self.row("demo-s1", me["sessionId"], app))
        self.agents(rows)
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-s2", "", [], me), (0, "continuation"))
        # while `claude agents` is unknown no new chain starts, but a chain goes on
        self.assertEqual(capacity.gate(None, "4250", self.repo("lib"), "side", "side-s1", "", [], {})[0], capacity.QUEUED)
        self.assertEqual(self.queue(), [("side-s1", "claude agents did not answer")])
        self.assertEqual(capacity.gate(None, str(self.sleeper()), app, "demo", "demo-s2", "", [], me), (0, "continuation"))
        # a first slice started by hand, in the tree it launches into, is not in any story file yet
        hand = {"sessionId": "e" * 8 + "-1111-1111-1111-" + "1" * 12, "name": "app-main", "cwd": str(app)}
        self.assertTrue(capacity.continues(hand, "demo", str(app)))
        self.assertFalse(capacity.continues({**hand, "name": "demo-coord"}, "demo", str(app)), "a coordinator starts chains")

    def test_two_closers_crossing_resources_never_deadlock(self):
        app = self.devices()
        self.conf.write_text(f"[{app}]\nresource simulator = s\nresource backend = b\n")
        a, b = "a" * 8 + "-1111-1111-1111-" + "1" * 12, "b" * 8 + "-1111-1111-1111-" + "1" * 12
        self.story("sa", "> launched sa-s1\n")
        self.story("sb", "> launched sb-s1\n")
        tree_a, tree_b = self.tmp / "wt-a", self.tmp / "wt-b"
        git("-C", str(app), "worktree", "add", "-q", str(tree_a), "-b", "a")
        git("-C", str(app), "worktree", "add", "-q", str(tree_b), "-b", "b")
        rows = [self.row("sa-s1", a, tree_a), self.row("sb-s1", b, tree_b)]
        self.agents(rows)
        self.assertEqual(capacity.take(rows, a, {"simulator"})[0], 0)
        self.assertEqual(capacity.take(rows, b, {"backend"})[0], 0)
        me_a = {"sessionId": a, "name": "sa-s1", "cwd": str(tree_a)}
        me_b = {"sessionId": b, "name": "sb-s1", "cwd": str(tree_b)}
        both = self.prompt("Needs: simulator, backend")
        code, msg = capacity.gate(rows, "5001", tree_a, "sa", "sa-s2", both, ["a"], me_a)
        self.assertEqual(code, capacity.QUEUED)
        self.assertIn("busy: backend is held by sb-s1", msg)
        self.assertEqual(self.held(), {"backend": b}, "the closer gave back what it held: no hold-and-wait")
        code, msg = capacity.gate(rows, "5002", tree_b, "sb", "sb-s2", self.prompt("Needs: simulator, backend"), ["b"], me_b)
        self.assertEqual(code, capacity.QUEUED)
        self.assertIn("simulator wanted by an earlier launch", msg)
        self.assertEqual(self.held(), {}, "nobody holds anything while waiting")
        pids = iter([self.sleeper(), self.sleeper()])
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: next(pids)):
            first = capacity.drain(rows)
            self.assertEqual([e["name"] for e in first], ["sa-s2"])
            self.assertEqual(set(self.held().values()), {f"launch:{first[0]['pid']}"})
            self.assertEqual(capacity.drain(rows), [], "the second waits for both")
            capacity.launched(rows, first[0]["pid"], "sa-s2")  # its session came up and closed: not listed now
            self.assertEqual([e["name"] for e in capacity.drain(rows)], ["sb-s2"])
        self.assertEqual(capacity.entries(), [])

    def test_drain_is_first_in_first_out(self):
        app, rows, sid = self.full_machine()
        for n in (1, 2):
            capacity.gate(rows, str(4300 + n), self.repo(f"r{n}"), f"q{n}", f"q{n}-s1", "", [f"q{n}"], {})
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            self.assertEqual(capacity.drain(rows), [])
            (self.claude / "load-hold").write_text("free memory 9%\n")
            self.assertEqual(capacity.drain(rows, ending={sid}), [], "a load hold stops the drain")
            (self.claude / "load-hold").unlink()
            started = capacity.drain(rows, ending={sid})  # other-s1's close is being recorded
        self.assertEqual(launched, ["q1-s1"], "one slot: the oldest, and the next one waits")
        self.assertEqual([c["state"] for c in capacity.chains(rows)], ["running", "launching"])
        self.assertEqual(self.queue(), [("q2-s1", "slots 1/1")])
        self.assertEqual(started[0]["argv"], ["q1"])
        self.assertEqual([e["event"] for e in self.log_events()][-1], "dequeue")
        self.assertLessEqual(self.log_events()[-1]["gap"], self.log_events()[-1]["waited"], "idle-with-queue's bound")
        status = json.loads((self.claude / "capacity" / "status.json").read_text())
        self.assertEqual([q["name"] for q in status["queue"]], ["q2-s1"])

    def test_a_drained_launch_that_ends_with_no_session_is_queued_again(self):
        app = self.repo("app")
        self.story("demo", "")
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-s1", "", ["demo"], {})[0], capacity.QUEUED)
        out = self.claude / "capacity" / "launched" / "1.log"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("an earlier try's line\n")
        pid = self.sleeper()

        def window_taken(entry):
            with open(out, "a") as f:
                f.write("create window failed: index 37 in use\n")
            return pid
        t = float(int(time.time()))
        with mock.patch.object(capacity, "spawn", side_effect=window_taken):
            self.assertEqual([e["name"] for e in capacity.drain([], t=t)], ["demo-s1"])
        capacity.launched([], pid, t=t + 5)  # flowkit-spawn ended before SPAWNED and gave back
        (entry,) = capacity.entries()
        self.assertEqual((entry["id"], entry["tries"], entry["retry"], entry["why"], entry["argv"]),
                         (1, 1, t + 5 + capacity.RETRY, "launch failed: create window failed: index 37 in use", ["demo"]))
        self.assertEqual((capacity.markers(), self.log_events()[-1]["event"]), ([], "requeue"))
        self.assertIn("> launch failed demo-s1 · ", (self.claude / "stories" / "demo.md").read_text())
        dead = subprocess.Popen(["true"])
        dead.wait()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: dead.pid):
            self.assertEqual(capacity.drain([], t=t + 60), [], "not before its retry time")
            self.assertEqual(len(capacity.drain([], t=t + 5 + capacity.RETRY)), 1)
        # this flowkit-spawn died before it could give back: the next refresh finds its marker dead
        free, record = [], capacity.record
        with mock.patch.object(capacity, "tell", side_effect=lambda text: free.append(self.lock_free())) as told, \
                mock.patch.object(capacity, "record", side_effect=lambda *a: free.append(self.lock_free()) or record(*a)), \
                mock.patch.object(capacity, "RETRY_TRIES", 2):
            capacity.take([], "nobody", set(), t=t + 400)
        self.assertEqual(free, [True, True], "the story and the user are told once the lock is given back, never under it")
        self.assertEqual((capacity.entries(), capacity.markers()), ([], []))
        self.assertEqual([e["event"] for e in self.log_events()][-2:], ["reclaim", "give-up"])
        self.assertEqual(self.log_events()[-1]["why"], "no session came up")
        said = (self.claude / "stories" / "demo.md").read_text()
        self.assertIn("2 tries, not queued again\n", said)
        # no session's close, and with no saved prompt left nothing to start (test_start has one that starts)
        self.assertIn(f"\n## queue-1 · {time.strftime('%Y-%m-%d %H:%M', time.localtime(t + 400))}\nWatch: demo-s1 not started after 2 tries "
                      f"{capacity.clock(t + 400)}\nNext: none\nDONE - nothing new\nFOR ME - Look at why demo-s1 does not start: no session "
                      "came up.\n", said)
        self.assertIn("   What to do: demo-s1's saved prompt, ``, is gone, so nothing can start it: ", said)
        self.assertNotIn("Starts:", said)
        told.assert_called_once()
        self.assertEqual(self.queue_files(), [], "given up: its entry is gone, in flight or not")

    def queue_files(self):
        return sorted(p.name for p in (self.claude / "capacity" / "queue").glob("*.json"))

    def test_a_launch_that_waits_for_its_place_is_queued_again_with_no_try_counted(self):
        """What a launch goes to is not there and may not be made yet: flowkit-spawn says what it
        waits for, and the entry stays queued however often that is found, with no try counted."""
        app = self.repo("app")
        self.story("demo", "")
        t = float(int(time.time()))
        why = "no tmux server 'main' runs: start tmux"
        code, said = capacity.gate([], "4242", app, "demo", "demo-s1", "", ["demo"], {}, t=t, forced=why, waits="server")
        self.assertEqual((code, said.split(" · ", 1)[1]), (capacity.QUEUED, f"id=1 · {why}"))
        (entry,) = capacity.entries()
        self.assertEqual((entry.get("tries"), entry["waits"], entry["retry"], entry["why"]), (None, "server", t + capacity.RETRY, why))
        self.assertEqual(capacity.status_data([], t)["queue"][0]["waits"], "server")
        pid = self.sleeper()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid):
            self.assertEqual(capacity.drain([], t=t + 60), [], "not before its retry time")
            for n in range(1, capacity.RETRY_TRIES + 3):
                at = t + n * (capacity.RETRY + 1)
                self.assertEqual(len(capacity.drain([], t=at)), 1, n)
                young = "tmux server 'main' may still be restoring"
                code, _ = capacity.launched([], pid, t=at + 1, queued=1, waits=("restore", young) if n > 1 else ("server", why))
                (entry,) = capacity.entries()
                self.assertEqual((code, entry.get("tries"), entry["waits"], entry["retry"], capacity.markers()),
                                 (0, None, "restore" if n > 1 else "server", at + 1 + capacity.RETRY, []), n)
        story = (self.claude / "stories" / "demo.md").read_text()
        self.assertEqual((story.count("> queued demo-s1 · "), story.count(f" · {young}\n")), (1, 1), "said once per thing waited for")
        self.assertEqual(self.log_events()[-1]["event"], "wait")
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid):
            capacity.drain([], t=at + 1 + capacity.RETRY)
        capacity.launched([], pid, t=at + 2 + capacity.RETRY)  # a try that failed is counted as before
        (entry,) = capacity.entries()
        self.assertEqual((entry["tries"], "waits" in entry), (1, False))
        self.assertNotIn("waits", capacity.status_data([], at)["queue"][0])

    def test_a_drained_entry_stays_in_flight_until_launched_names_its_session(self):
        app = self.repo("app")
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-s1", "", ["demo"], {})[0], capacity.QUEUED)
        pid, t = self.sleeper(), float(int(time.time()))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid) as spawned:
            self.assertEqual([e["name"] for e in capacity.drain([], t=t)], ["demo-s1"])
            kept = json.loads((self.claude / "capacity" / "queue" / "1.json").read_text())
            self.assertEqual((kept["flight"]["pid"], kept["argv"]), (pid, ["demo"]), "marked with its launcher's pid, not deleted")
            self.assertEqual((capacity.entries(), [e["id"] for e in capacity.entries(True)]), ([], [1]))
            self.assertEqual(capacity.drain([], t=t + 30), [], "a launch in flight is not started again")
            self.assertEqual(spawned.call_count, 1)
        self.assertEqual(json.loads((self.claude / "capacity" / "status.json").read_text())["queue"], [], "nor shown as waiting")
        self.assertEqual(capacity.launched([], pid, t=t + 35, queued=1)[0], 0)  # a first try that failed gives it back
        self.assertEqual(([e["tries"] for e in capacity.entries()], capacity.entries(True)), ([1], []))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid):
            self.assertEqual(len(capacity.drain([], t=t + 35 + capacity.RETRY)), 1)
        self.assertEqual(capacity.launched([], pid, "demo-s1", t=t + 40 + capacity.RETRY)[0], 0)
        self.assertEqual(self.queue_files(), [], "its session is up: the entry goes")
        self.assertEqual([e["event"] for e in self.log_events()], ["queue", "dequeue", "requeue", "dequeue"])

    def test_nothing_waits_behind_a_launch_in_flight(self):
        app, lib = self.repo("app"), self.repo("lib")
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-s1", "", ["demo"], {})[0], capacity.QUEUED)
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual(len(capacity.drain([])), 1)
        pid = str(self.sleeper())
        self.assertEqual(capacity.gate([], pid, lib, "side", "side-s1", "", ["side"], {}), (0, "new chain"),
                         "the gate's `behind the queue` is for launches that wait")
        (self.claude / "capacity" / "queue" / ".seq").unlink()
        self.assertEqual(capacity.gate(None, "4243", lib, "more", "more-s1", "", ["more"], {})[0], capacity.QUEUED)
        self.assertEqual(self.queue_files(), ["1.json", "2.json"], "an id in flight is never given out again")

    def test_a_launcher_that_dies_before_its_session_is_up_leaves_its_entry_in_the_queue(self):
        """What a queued launch looked like when it was lost: started by the drain, its launcher gone,
        no marker and no line in the log. The entry itself says who had it, so it comes back."""
        app = self.repo("app")
        self.story("demo", "")
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-s1", "", ["demo"], {})[0], capacity.QUEUED)
        launcher = subprocess.Popen(["sleep", "60"])
        t = float(int(time.time()))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launcher.pid):
            self.assertEqual(len(capacity.drain([], t=t)), 1)
        capacity.take([], "nobody", set(), t=t + 5)
        self.assertEqual((capacity.entries(), len(capacity.entries(True))), ([], 1), "its launcher lives: in flight")
        launcher.kill()
        launcher.wait()
        for mark in capacity.markers():
            mark["path"].unlink()  # whatever became of its marker
        capacity.take([], "nobody", set(), t=t + 20)  # any refresh
        (entry,) = capacity.entries()
        self.assertEqual((entry["id"], entry["tries"], entry["retry"], entry["why"], entry["argv"], "flight" in entry),
                         (1, 1, t + 20 + capacity.RETRY, "launch failed: no session came up", ["demo"], False))
        self.assertEqual([e["event"] for e in self.log_events()], ["queue", "dequeue", "requeue"])
        self.assertIn("> launch failed demo-s1 · ", (self.claude / "stories" / "demo.md").read_text())

    def test_a_give_back_that_cannot_queue_says_the_launch_is_lost(self):
        app = self.repo("app")
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-s1", "", ["demo"], {})[0], capacity.QUEUED)
        pid = self.sleeper()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid):
            self.assertEqual(len(capacity.drain([])), 1)
        (self.claude / "capacity" / "queue" / "1.json").unlink()  # gone, by hand or by a fault
        code, msg = capacity.launched([], pid, queued=1)
        self.assertEqual((code, msg), (capacity.LOST, "held nothing\nqueue entry 1 is gone: not queued again"))
        self.assertEqual(capacity.markers(), [], "the rest of the give-back is done")
        self.assertEqual(capacity.launched([], pid), (0, "held nothing"), "a launch the gate let through has no entry to lose")
        # an entry that is somebody else's by now (put back and started again) is not this launcher's to lose
        self.assertEqual(capacity.gate(None, "4243", app, "demo", "demo-s2", "", ["demo"], {})[0], capacity.QUEUED)
        other = self.sleeper()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: other):
            self.assertEqual(len(capacity.drain([])), 1)
        self.assertEqual(capacity.launched([], pid, queued=2), (0, "held nothing"))
        self.assertEqual(len(capacity.entries(True)), 1, "and stays in flight under its own launcher")
        # one that could not be written back is still in flight: it comes back once its launcher is gone
        with mock.patch.object(capacity, "requeue", side_effect=OSError("No space left on device")), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(capacity.launched([], other, queued=2), (0, "held nothing"))
        self.assertIn("No space left on device", said.getvalue())
        self.assertEqual(len(capacity.entries(True)), 1)

    def test_spawn_runs_the_entry_detached(self):
        self.assertTrue(capacity.queued() is False)
        entry = {"id": 3, "tree": str(self.tmp), "argv": ["--help"]}
        pid = capacity.spawn(entry)
        deadline = time.time() + 10
        out = self.claude / "capacity" / "launched" / "3.log"
        while time.time() < deadline and capacity.pid_alive(pid):
            time.sleep(0.05)
        self.assertIn("Usage: flowkit-spawn", out.read_text())

    def one_checkout(self):
        """app has one checkout (`checkouts = 1`) and a device; demo-s1 is a live slice of story demo in it."""
        app = self.repo("app")
        self.conf.write_text(f"[{app}]\ncheckouts = 1\nresource simulator = a device check\n")
        sid = "d" * 8 + "-1111-1111-1111-" + "1" * 12
        self.story("demo", "> launched demo-s1\n")
        rows = [self.row("demo-s1", sid, app, pid=os.getpid())]
        self.agents(rows)
        return app, rows, {"sessionId": sid, "name": "demo-s1", "cwd": str(app)}

    def test_one_checkout_is_a_resource_every_launch_into_it_takes(self):
        app, rows, me = self.one_checkout()
        cfg = capacity.load_config(self.conf)
        self.assertEqual((capacity.checkout(cfg, app), capacity.repo_section(cfg, app)["resources"]["app-checkout"]),
                         ("app-checkout", "the repository's one checkout"))
        tree = self.tmp / "wt"
        git("-C", str(app), "worktree", "add", "-q", str(tree), "-b", "side")
        self.assertIsNone(capacity.checkout(cfg, tree), "a worktree is not the one checkout")
        self.assertIsNone(capacity.checkout(cfg, self.repo("lib")))
        pid = str(self.sleeper())
        self.assertEqual(capacity.gate([], pid, app, "demo", "demo-s1", "", [], {}), (0, "new chain"))
        self.assertEqual(self.held(), {"app-checkout": f"launch:{pid}"}, "no prompt names it")
        code, msg = capacity.gate([], "4301", app, "side", "side-s1", "", [], {})
        self.assertEqual(code, capacity.QUEUED)
        self.assertIn("busy: app-checkout is held by demo-s1", msg)
        capacity.launched(rows, pid, "demo-s1")
        self.assertEqual(capacity.take(rows, me["sessionId"], {"simulator"}), (0, "took simulator"),
                         "the checkout its launch took for it is no hold-and-wait")

    def test_a_watchs_launch_takes_its_storys_slot_back_and_is_nobodys_next_slice(self):
        app, rows, sid = self.full_machine()
        pid = str(self.sleeper())
        self.assertEqual(capacity.gate(rows, pid, app, "demo", "demo-fix-1", self.prompt("Needs: none\nLeft: 0"), [], {},
                                       watch="app!12"), (0, "watch launch"))
        events = self.log_events()
        self.assertEqual([e["event"] for e in events], ["over-cap", "launch"])
        self.assertEqual((events[1]["by"], events[1]["watch"], events[1]["kind"]), ("watch", "app!12", "watch launch"))
        # the poller's children carry no session, and one that did would still not be that session's next slice
        other = rows[0]["cwd"]
        (self.claude / "sessions").mkdir()
        (self.claude / "sessions" / "777.json").write_text(json.dumps({"sessionId": sid, "name": "other-s1", "cwd": other}))
        gate = ("gate", "--pid", "4302", "--tree", other, "--story", "other", "--name", "other-fix-1", "--dry-run")
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "777"}):
            self.assertEqual(self.cli(*gate).stdout, "continuation\n")
            self.assertEqual(self.cli(*gate, "--from-watch", "other!3").stdout, "watch launch\n")

    def test_a_watchs_fix_goes_before_the_chains_next_slice_in_one_checkout(self):
        app, rows, me = self.one_checkout()
        self.assertEqual(capacity.take(rows, me["sessionId"], {"app-checkout"})[0], 0)  # as its launch handed it over
        self.assertEqual(capacity.gate(rows, "4400", app, "side", "side-s1", "", ["side"], {})[0], capacity.QUEUED)
        code, msg = capacity.gate(rows, "4401", app, "demo", "demo-fix-1", "", ["fix"], {}, watch="app!12")
        self.assertEqual(code, capacity.QUEUED)
        self.assertIn("busy: app-checkout is held by demo-s1", msg)
        self.assertEqual(capacity.entries()[1]["watch"], "app!12")
        code, msg = capacity.gate(rows, "4402", app, "demo", "demo-s2", "", ["next"], me)  # the slice closes with spawn
        self.assertEqual(code, capacity.QUEUED)
        self.assertIn("app-checkout goes to a watch's launch first", msg)
        self.assertEqual(self.held(), {}, "no hand-over past the fix: the closer gave the checkout back")
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            capacity.drain(rows, ending={me["sessionId"]})
            self.assertEqual(launched, ["demo-fix-1"], "before the older launch and the chain's next slice")
            self.assertEqual([name for name, _ in self.queue()], ["side-s1", "demo-s2"])
            self.assertEqual(capacity.drain(rows, ending={me["sessionId"]}), [], "one works in the checkout at a time")

    # start, drop and the gate's guard: a queued launch started now, or taken out, by hand

    def test_start_launches_a_queued_launch_over_a_full_machine_by_id_or_by_name(self):
        app, rows, _ = self.full_machine()
        for n in (1, 2):
            self.assertEqual(capacity.gate(rows, str(4300 + n), self.repo(f"r{n}"), f"q{n}", f"q{n}-s1", "", [f"q{n}"], {})[0],
                             capacity.QUEUED)
        pids = [self.sleeper(), self.sleeper()]
        me = {"sessionId": "f" * 8 + "-1111-1111-1111-" + "1" * 12, "name": "demo-coord"}
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pids[0]) as spawned:
            self.assertEqual(capacity.start(rows, "2", me),
                             (0, f"started id=2 q2-s1 over the cap · slots 2/1 · flowkit-spawn pid {pids[0]}"))
        self.assertEqual(spawned.call_args[0][0]["argv"], ["q2"])
        kept = json.loads((self.claude / "capacity" / "queue" / "2.json").read_text())
        self.assertEqual((kept["first"], kept["over_cap"], kept["flight"]["pid"]), (True, True, pids[0]))
        self.assertEqual(self.queue(), [("q1-s1", "slots 1/1")], "the older one waits on")
        start, over, dequeue = self.log_events()[2:]
        self.assertEqual([e["event"] for e in (start, over, dequeue)], ["start", "over-cap", "dequeue"])
        self.assertEqual((start["by"], over["why"], [c["name"] for c in over["chains"]], dequeue["id"]),
                         (f"demo-coord ({me['sessionId']})", "slots 1/1", ["other-s1"], 2))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pids[1]):
            self.assertEqual(capacity.start(rows, "q1-s1", {}),
                             (0, f"started id=1 q1-s1 over the cap · slots 3/1 · flowkit-spawn pid {pids[1]}"))
        self.assertEqual((self.queue(), self.log_events()[-3]["by"]), ([], "you"))

    def test_start_with_a_held_need_goes_first_before_an_older_launch_and_a_continuations_hand_over(self):
        app = self.devices()
        tree = self.tmp / "wt-a"
        git("-C", str(app), "worktree", "add", "-q", str(tree), "-b", "a")
        a = "a" * 8 + "-1111-1111-1111-" + "1" * 12
        self.story("sa", "> launched sa-s1\n")
        rows = [self.row("sa-s1", a, tree)]
        self.agents(rows)
        self.assertEqual(capacity.take(rows, a, {"simulator"})[0], 0)
        sim = self.prompt("Needs: simulator")
        for n, story in ((1, "sy"), (2, "sx")):
            code, msg = capacity.gate(rows, str(4400 + n), self.repo(story), story, f"{story}-s1", self.prompt("Needs: simulator"),
                                      [story], {})
            self.assertEqual(code, capacity.QUEUED, msg)
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            code, msg = capacity.start(rows, "sx-s1", {})
            self.assertEqual(code, capacity.QUEUED)
            self.assertRegex(msg, r"^id=2 sx-s1 waits for simulator, held by sa-s1 since \d\d:\d\d: starts first when it frees$")
            self.assertEqual(launched, [], "it launches nothing while its need is held")
            (entry,) = [e for e in capacity.entries() if e["id"] == 2]
            self.assertEqual((entry["first"], entry["over_cap"], "retry" in entry), (True, True, False))
            # sa-s1 closes with its next slice, which needs the simulator too: no hand-over past the started one
            code, msg = capacity.gate(rows, "4403", tree, "sa", "sa-s2", sim, ["sa"], {"sessionId": a, "name": "sa-s1", "cwd": str(tree)})
            self.assertEqual(code, capacity.QUEUED)
            self.assertIn("simulator goes to a launch put first", msg)
            self.assertEqual(self.held(), {}, "the closer gave the simulator back")
            capacity.drain(rows, ending={a})
        self.assertEqual(launched, ["sx-s1"], "before the older sy-s1 and before the chain's next slice")
        self.assertEqual([name for name, _ in self.queue()], ["sy-s1", "sa-s2"])

    def test_start_says_what_it_waits_for_under_a_load_hold_and_for_its_place(self):
        app, rows, _ = self.full_machine()
        self.assertEqual(capacity.gate(rows, "4301", self.repo("r1"), "q1", "q1-s1", "", ["q1"], {})[0], capacity.QUEUED)
        why = "no tmux server 'main' runs: start tmux"
        self.assertEqual(capacity.gate([], "4302", self.repo("r2"), "q2", "q2-s1", "", ["q2"], {}, forced=why, waits="server")[0],
                         capacity.QUEUED)
        hold = self.claude / "load-hold"
        hold.write_text("free memory 9%\n")
        with mock.patch.object(capacity, "spawn") as spawned:
            self.assertEqual(capacity.start(rows, "1", {}),
                             (capacity.QUEUED, f"id=1 q1-s1 waits for the launch hold ({hold}): starts first when it lifts"))
            hold.unlink()
            self.assertEqual(capacity.start(rows, "q2-s1", {}),
                             (capacity.QUEUED, f"id=2 q2-s1 waits for its target ({why}): starts first once it exists"))
            spawned.assert_not_called()
        self.assertEqual([(e["first"], e["over_cap"], "retry" in e) for e in capacity.entries()], [(True, True, False)] * 2,
                         "both go first, over the cap, at the next drain")
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual([e["name"] for e in capacity.drain(rows)], ["q1-s1", "q2-s1"])

    def test_start_of_a_launch_in_flight_marks_its_entry_so_a_requeue_keeps_it_first(self):
        app = self.repo("app")
        self.story("demo", "")
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-s1", "", ["demo"], {})[0], capacity.QUEUED)
        pid, t = self.sleeper(), float(int(time.time()))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid) as spawned:
            self.assertEqual(len(capacity.drain([], t=t)), 1)
            self.assertEqual(capacity.start([], "1", {}, t=t + 60),
                             (0, f"id=1 demo-s1 launching since {capacity.clock(t)}, flowkit-spawn pid {pid} (alive)"))
            self.assertEqual(spawned.call_count, 1, "nothing launches twice")
        kept = json.loads((self.claude / "capacity" / "queue" / "1.json").read_text())
        self.assertEqual((kept["first"], kept["over_cap"], kept["flight"]["pid"], kept["retry"]), (True, True, pid, t + capacity.DAY))
        capacity.launched([], pid, t=t + 90)  # it ended with no session
        (entry,) = capacity.entries()
        self.assertEqual((entry["first"], entry["over_cap"], entry["tries"]), (True, True, 1), "the requeue keeps the marks")

    def test_start_and_drop_refuse_without_the_lock(self):
        self.full_machine()
        self.assertEqual(capacity.gate(None, "4301", self.repo("r1"), "q1", "q1-s1", "", ["q1"], {})[0], capacity.QUEUED)
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_LOCK_WAIT": "0.3"}), capacity.lock():
            start, drop = self.cli("start", "1"), self.cli("drop", "1")
        self.assertEqual((start.returncode, start.stdout, start.stderr),
                         (1, "", "capacity: the lock stayed busy: nothing was started; run it again\n"))
        self.assertEqual((drop.returncode, drop.stderr), (1, "capacity: the lock stayed busy: nothing was dropped; run it again\n"))
        self.assertEqual(([e.get("first") for e in capacity.entries()], self.log_events()[-1]["event"]), ([None], "queue"))

    def test_start_and_drop_name_one_queued_launch(self):
        app, rows, _ = self.full_machine()
        self.assertEqual(capacity.gate(rows, "4301", self.repo("r1"), "q", "q-s1", "", ["a"], {})[0], capacity.QUEUED)
        self.assertEqual(capacity.gate(rows, "4302", self.repo("r2"), "q", "q-s1", "", ["b"], {}, forced="its line never ran")[0],
                         capacity.QUEUED)
        listed = "queued now: id=1 q-s1, id=2 q-s1"
        for which, why in (("q-s1", "2 queued launches are named q-s1"), ("9", "no queued launch has id 9"),
                           ("nobody", "no queued launch is named nobody")):
            for run in (capacity.start, capacity.drop):
                self.assertEqual(run(rows, which, {}), (2, f"{why}; {listed}"), (which, run))
        r = self.cli("start", "9")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", f"no queued launch has id 9; {listed}\n"))
        self.assertEqual(len(capacity.entries()), 2)
        self.assertEqual([e["event"] for e in self.log_events()], ["queue", "queue"], "a refusal logs nothing")

    def test_the_gate_refuses_a_launch_queued_already_but_a_watchs_and_a_forced_one(self):
        app, rows, _ = self.full_machine()
        prompt = self.prompt("Needs: simulator")
        self.assertEqual(capacity.gate(rows, "4301", app, "demo", "demo-s1", prompt, ["a"], {})[0], capacity.QUEUED)
        said = r"^already queued as id=1 \(#1, ~\d\d:\d\d\): flowkit-capacity start 1 launches it now$"
        for args, more in (((app, "demo", "demo-s1", self.prompt("Needs: simulator")), {}),  # its story and name
                           ((self.repo("lib"), "side", "side-s1", prompt), {}),  # its prompt file, under another name
                           ((app, "demo", "demo-s1", ""), {"dry": True})):
            code, msg = capacity.gate(rows, "4302", *args, [], {}, **more)
            self.assertEqual(code, capacity.ALREADY, args)
            self.assertRegex(msg, said)
        self.assertEqual((len(capacity.entries()), [e["event"] for e in self.log_events()]), (1, ["queue"]), "nothing queued, nothing logged")
        pid = str(self.sleeper())
        self.assertEqual(capacity.gate(rows, pid, app, "demo", "demo-s1", "", [], {}, watch="app!12"), (0, "watch launch"))
        code, msg = capacity.gate(rows, "4303", app, "demo", "demo-s1", prompt, ["b"], {}, forced="its line never ran")
        self.assertEqual(code, capacity.QUEUED, msg)

    def test_the_forecast_takes_a_watchs_launch_then_one_put_first_then_the_oldest(self):
        a, b, c = (self.repo(n) for n in "abc")
        waiting = [{"id": 1, "tree": str(a), "needs": ["simulator"], "left": 0},
                   {"id": 2, "tree": str(b), "needs": ["simulator"], "left": 0, "first": True, "over_cap": True},
                   {"id": 3, "tree": str(c), "needs": ["simulator"], "left": 0, "watch": "c!1", "over_cap": True}]
        self.assertEqual(self.plan([], [], [], waiting=waiting), [(100, 150, 3), (50, 100, 2), (0, 50, 1)])

    def test_the_status_numbers_the_queue_in_drain_order_with_its_ids(self):
        """A watch's launches, those `start` put first, priority (by its mark, or by the wait limit), the
        rest: each in launch order."""
        t = float(int(time.time()))
        queue = self.claude / "capacity" / "queue"
        queue.mkdir(parents=True)
        for n, more in ((1, {"queued": t - 120 * 60}), (2, {}), (3, {"priority": True}), (4, {"first": True, "over_cap": True}),
                        (5, {"watch": "lib!9", "by": "watch", "over_cap": True}), (6, {})):
            (queue / f"{n}.json").write_text(json.dumps({
                "name": f"q{n}-s1", "story": f"q{n}", "tree": str(self.tmp), "prompt": "", "argv": [], "needs": [], "left": 0,
                "continuation": False, "queued": t, "by": "user", "why": "slots 3/3", "eta": t, **more}))
        data = capacity.status([], t)
        self.assertEqual([(q["id"], q["first"], q["over_cap"], q["group"]) for q in data["queue"]], [
            (1, False, False, "priority"), (2, False, False, "queue"), (3, False, False, "priority"), (4, True, True, "first"),
            (5, False, True, "watch"), (6, False, False, "queue")], "1 has waited 120 minutes: it joins priority")
        self.assertEqual([e["id"] for e in capacity.in_line(capacity.entries(), capacity.load_config(), t)], [5, 4, 1, 3, 2, 6])
        self.assertEqual([line.split(" · slots")[0] for line in capacity.status_lines(data) if line.startswith("queue ")], [
            "queue watch #1 q5-s1 (q5) · id=5", "queue first #2 q4-s1 (q4) · id=4", "queue priority #3 q1-s1 (q1) · id=1",
            "queue priority #4 q3-s1 (q3) · id=3", "queue #5 q2-s1 (q2) · id=2", "queue #6 q6-s1 (q6) · id=6"])
        joins = time.strftime("%H:%M", time.localtime(t + 120 * 60))
        self.assertEqual([line.rsplit(" · ", 1)[1] for line in capacity.status_lines(data) if line.startswith("queue #")],
                         [f"priority from {joins}"] * 2, "a line of the rest says when it joins priority")
        self.assertEqual(capacity.group(capacity.load_config(), capacity.entries()[1], t + 120 * 60 - 1), "queue",
                         "2 joins priority at 120 minutes, not before")

    def test_a_priority_line_puts_the_launches_into_repos_under_its_folder_first(self):
        for folder in ("work", "work2", "side", "home"):
            (self.tmp / folder).mkdir()
        app, beside, side, home = (self.repo(n) for n in ("work/app", "work2/x", "side/y", "home/z"))
        tree = self.tmp / "app-wt"
        git("-C", str(app), "worktree", "add", "-q", "--detach", str(tree))
        self.conf.write_text(f"slots = 1\npriority = {self.tmp}/work\npriority = ~/side/  # a second folder\n[{home}]\n"
                             f"priority = {self.tmp}/home\n")
        home_dir = mock.patch.dict(os.environ, {"HOME": str(self.tmp)})
        home_dir.start()
        self.addCleanup(home_dir.stop)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = capacity.load_config()
        self.assertEqual(cfg["priority"], [str(self.tmp / "work"), str(self.tmp / "side")])
        self.assertEqual(err.getvalue(), "capacity.conf:5: a priority line belongs above the first [<repo path>] section\n")
        self.assertEqual([capacity.prioritized(cfg, str(t)) for t in (app, tree, beside, side, home)], [True, True, False, True, False],
                         "a worktree of a repo under one is too; work2 lies beside work, not under it")
        # a full machine queues all four; those under a folder go first, whoever launched them
        self.conf.write_text(f"slots = 1\npriority = {self.tmp}/work\npriority = ~/side/\n")
        other = self.repo("other")
        self.story("other", "> launched other-s1\n")
        rows = [self.row("other-s1", "0" * 8 + "-1111-1111-1111-" + "1" * 12, other, pid=os.getpid())]
        coordinator = {"sessionId": "c" * 8 + "-1111-1111-1111-" + "1" * 12, "name": "work-coord"}
        said = [capacity.gate(rows, str(self.sleeper()), str(t), n, f"{n}-s1", "", [n], me)[1].split(",")[0]
                for t, n, me in ((home, "z", {}), (beside, "x", {}), (app, "app", coordinator), (side, "y", {}))]
        self.assertEqual(said, ["QUEUED #1", "QUEUED #2", "QUEUED #1", "QUEUED #2"])
        self.assertEqual([(e["name"], e["by"]) for e in capacity.in_line(capacity.entries(), cfg, capacity.now())],
                         [("app-s1", "coordinator"), ("y-s1", "user"), ("z-s1", "user"), ("x-s1", "user")])
        # with no priority line, launch order, as before
        self.conf.write_text("slots = 1\n")
        self.assertEqual([e["name"] for e in capacity.in_line(capacity.entries(), capacity.load_config(), capacity.now())],
                         ["z-s1", "x-s1", "app-s1", "y-s1"])

    def test_priority_puts_a_waiting_launch_among_the_priority_ones_or_the_rest(self):
        _, rows, _ = self.full_machine()
        for story in ("a", "b", "c"):
            capacity.gate(rows, str(self.sleeper()), self.repo(story), story, f"{story}-s1", "", [story], {})
        self.assertEqual(capacity.prioritize(rows, "3", True, {}), (0, "id=3 c-s1 (c) · priority on · queue priority #1"))
        self.assertEqual(capacity.prioritize(rows, "b-s1", True, {}), (0, "id=2 b-s1 (b) · priority on · queue priority #1"),
                         "by its name; the older of the two goes first")
        code, msg = capacity.prioritize(rows, "c-s1", False, {})
        self.assertEqual(code, 0)
        self.assertRegex(msg, r"^id=3 c-s1 \(c\) · priority off · queue #3 · priority from \d\d:\d\d$")
        self.assertEqual(capacity.prioritize(rows, "nobody", True, {}),
                         (2, "no queued launch is named nobody; queued now: id=1 a-s1, id=2 b-s1, id=3 c-s1"))
        self.assertEqual([(e["id"], e.get("priority")) for e in capacity.entries()], [(1, None), (2, True), (3, False)])
        self.assertEqual([(e["id"], e["on"], e["by"]) for e in self.log_events() if e["event"] == "priority"],
                         [(3, True, "you"), (2, True, "you"), (3, False, "you")])
        self.assertEqual([line.split(" · ")[0] for line in capacity.status_lines(capacity.status(rows)) if line.startswith("queue ")],
                         ["queue priority #1 b-s1 (b)", "queue #2 a-s1 (a)", "queue #3 c-s1 (c)"])
        r = self.cli("priority", "a-s1", "on")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "id=1 a-s1 (a) · priority on · queue priority #1\n", ""))
        self.assertEqual((self.cli("priority", "9", "on").returncode, self.cli("priority", "1", "maybe").returncode), (2, 2))

    def test_priority_says_what_its_drain_launched(self):
        """The command drains once the mark is written; a launch that starts then is said, as `drain` says it,
        not left at its place in line."""
        _, rows, _ = self.full_machine()
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo("a"), "a", "a-s1", "", ["a"], {})[0], capacity.QUEUED)
        self.agents([])  # the chain that filled the machine has ended; no drain ran since
        pid, out = self.sleeper(), io.StringIO()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid), contextlib.redirect_stdout(out), \
                mock.patch.object(capacity, "_SEEN", None):  # main's see() would keep its reads for the tests after
            self.assertEqual(capacity.main(["priority", "a-s1", "on"]), 0)
        self.assertEqual(out.getvalue(), f"id=1 a-s1 (a) · priority on · queue priority #1\nlaunched #1 a-s1 (flowkit-spawn pid {pid})\n")

    def test_your_mark_on_a_task_is_its_story_s_line_and_its_waiting_launches_mark(self):
        """`priority --story`: a task whether it runs or waits, each of its waiting launches marked as `priority <id>` marks
        one, which writes its task's line too."""
        _, rows, _ = self.full_machine()
        a = self.repo("a")
        for story, name, tree in (("a", "a-s1", a), ("a", "a-s2", a), ("b", "b-s1", self.repo("b"))):
            self.story(story, f"# {story}\n")
            capacity.gate(rows, str(self.sleeper()), tree, story, name, "", [story], {})
        stamp = r"\d{4}-\d\d-\d\d \d\d:\d\d"
        self.assertEqual(capacity.prioritize_story(rows, "a", True, {}), (0, "story a · priority on · 2 waiting launches marked"))
        self.assertEqual([(e["name"], e.get("priority")) for e in capacity.entries()], [("a-s1", True), ("a-s2", True), ("b-s1", None)])
        coord = {"sessionId": sid("c"), "name": "lead-coord"}
        self.assertEqual(capacity.prioritize_story(rows, "a", False, coord), (0, "story a · priority off · 2 waiting launches marked"))
        self.assertRegex((self.claude / "stories" / "a.md").read_text(),
                         rf"^# a\n> priority on · {stamp} · by you\n> priority off · {stamp} · by lead-coord \({sid('c')}\)\n$")
        self.assertEqual(capacity.prioritize_story(rows, "other", True, {}), (0, "story other · priority on · 0 waiting launches marked"),
                         "a task that runs: its line alone")
        self.assertRegex((self.claude / "stories" / "other.md").read_text(), rf"^> launched other-s1\n> priority on · {stamp} · by you\n$")
        self.assertEqual(capacity.prioritize(rows, "b-s1", True, {})[0], 0)
        self.assertRegex((self.claude / "stories" / "b.md").read_text(), rf"^# b\n> priority on · {stamp} · by you\n$", "a launch's mark is its task's")
        self.assertEqual([(e.get("id"), e["story"], e["on"], e["by"]) for e in self.log_events() if e["event"] == "priority"],
                         [(None, "a", True, "you"), (None, "a", False, f"lead-coord ({sid('c')})"), (None, "other", True, "you"),
                          (3, "b", True, "you")])
        for story in ("nobody", "../stories/a", ""):
            code, msg = capacity.prioritize_story(rows, story, True, {})
            self.assertEqual((code, msg.split(":")[0]), (2, f"no story file for {story!r} in {self.claude / 'stories'}"))
        r = self.cli("priority", "--story", "b", "off")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "story b · priority off · 1 waiting launch marked\n", ""))
        for args in (("--story", "b", "3", "on"), ("on",), ("--story", "nobody", "on")):
            self.assertEqual(self.cli("priority", *args).returncode, 2, args)
        for args in (("b-s1",), ("b-s1", "maybe"), ("--story", "b", "maybe")):  # the state forgotten, or no state
            r = self.cli("priority", *args)
            self.assertEqual((r.returncode, r.stdout, r.stderr.splitlines()[-1]), (2, "", "capacity: priority takes on or off after a "
                             f"waiting launch's id or name, or after --story <slug>: {args[-1]!r}"), args)
        self.assertEqual([(e["name"], e.get("priority")) for e in capacity.entries()], [("a-s1", False), ("a-s2", False), ("b-s1", False)])

    def test_a_launchs_priority_flag_wins_over_its_folder_and_a_second_launch_changes_nothing(self):
        _, rows, _ = self.full_machine()
        (self.tmp / "work").mkdir()
        app = self.repo("work/app")
        self.conf.write_text(f"priority = {self.tmp}/work\n" + self.conf.read_text())
        brief = self.prompt("Repo: /r")
        said = [capacity.gate(rows, str(self.sleeper()), str(t), n, f"{n}-s1", prompt, [n], {}, priority=mark)[1].split(",")[0]
                for t, n, prompt, mark in ((self.repo("a"), "a", "", None), (app, "app", brief, False), (self.repo("b"), "b", "", True))]
        self.assertEqual(said, ["QUEUED #1", "QUEUED #2", "QUEUED #1"], "app waits among the rest though its folder is priority")
        self.assertEqual([(e["name"], e.get("priority")) for e in capacity.in_line(capacity.entries(), capacity.load_config(), capacity.now())],
                         [("b-s1", True), ("a-s1", None), ("app-s1", False)])
        code, msg = capacity.gate(rows, "4242", str(app), "app", "app-s1", brief, [], {}, priority=True)
        self.assertEqual(code, capacity.ALREADY)
        self.assertRegex(msg, r"^already queued as id=2 \(#3, ~\d\d:\d\d\): flowkit-capacity start 2 launches it now; "
                              r"flowkit-capacity priority 2 on sets its group$")
        self.assertRegex(capacity.gate(rows, "4242", str(app), "app", "app-s2", brief, [], {})[1],
                         r"^already queued as id=2 \(#3, ~\d\d:\d\d\): flowkit-capacity start 2 launches it now$", "as before")
        self.assertEqual(capacity.entries()[1].get("priority"), False, "a second launch changes nothing")

    def test_the_forecast_lets_a_launch_of_the_rest_join_priority_at_the_wait_limit(self):
        f1, a, b = (self.repo(n) for n in ("f1", "a", "b"))
        cfg = {**capacity.DEFAULTS, "slots": 2, "weights": {"implementation": 2}, "repos": {}}
        log = [{"t": self.T - 10 * self.M, "event": "launch", "name": "f1-s1", "story": "f1", "tree": str(f1), "left": 0}]

        def starts(queued):  # a of the rest, queued at `queued`, and b of priority, queued now: f1 ends 40 minutes on
            waiting = [{"id": 1, "tree": str(a), "needs": [], "left": 0, "work": "implementation", "queued": queued},
                       {"id": 2, "tree": str(b), "needs": [], "left": 0, "work": "implementation", "queued": self.T,
                        "priority": True}]
            out = capacity.forecast(cfg, [{**self.running(f1), "weight": 2}], waiting, [], self.T, log)
            return [round((out[("queue", n)]["start"] - self.T) / self.M) for n in (1, 2)]
        self.assertEqual(starts(self.T - 30 * self.M), [90, 40], "b goes first")
        self.assertEqual(starts(self.T - 100 * self.M), [40, 90], "a joins priority 20 minutes on, ahead of b by its launch")

    def test_the_forecast_starts_a_launch_at_the_wait_limit_when_joining_priority_lets_it_start(self):
        """q of the rest fits beside f1 and f2 but waits for the emulator that p, a priority launch that has
        room and waits for the simulator, wants; at q's limit it goes ahead of p and starts, as the drain's
        tick starts it, not when the next chain ends."""
        f1, f2, q, p = (self.repo(n) for n in ("f1", "f2", "q", "p"))
        self.devices()
        capacity.hold(None, {"simulator"}, 90, t=self.T)
        cfg = {**capacity.DEFAULTS, "slots": 4, "weights": {"light": 1, "implementation": 2}, "repos": {}}
        log = [{"t": self.T - 10 * self.M, "event": "launch", "name": f"{n}-s1", "story": n, "tree": str(t), "left": 0}
               for n, t in (("f1", f1), ("f2", f2))]
        waiting = [{"id": 1, "tree": str(q), "needs": ["emulator"], "left": 0, "work": "light", "queued": self.T - 110 * self.M},
                   {"id": 2, "tree": str(p), "needs": ["simulator", "emulator"], "left": 0, "work": "implementation",
                    "queued": self.T - 5 * self.M, "priority": True}]
        out = capacity.forecast(cfg, [{**self.running(f1), "weight": 1}, {**self.running(f2), "weight": 1}], waiting, [], self.T, log)
        self.assertEqual([round((out[("queue", n)]["start"] - self.T) / self.M) for n in (1, 2)], [10, 90],
                         "q at its limit, 10 minutes on; p once your hold on the simulator ends")

    def test_the_gate_numbers_a_queued_launch_by_its_place_in_line(self):
        app, rows, _ = self.full_machine()
        for story in ("a", "b"):
            self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo(story), story, f"{story}-s1", "", [story], {})[0],
                             capacity.QUEUED)
        capacity.hold(rows, {"simulator"}, 30)
        code, msg = capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-fix-1", self.prompt("Needs: simulator"), [], {},
                                  watch="app!3")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"^QUEUED #1, ~\d\d:\d\d · id=3 · busy: simulator ", "a watch's launch goes ahead of the two")
        self.assertEqual([e["id"] for e in capacity.in_line(capacity.entries(), capacity.load_config(), capacity.now())], [3, 1, 2])

    def test_drop_takes_a_waiting_launch_out_and_refuses_one_in_flight(self):
        app, rows, _ = self.full_machine()
        for n in (1, 2):
            self.story(f"q{n}", "")
            self.assertEqual(capacity.gate(rows, str(4300 + n), self.repo(f"r{n}"), f"q{n}", f"q{n}-s1", "", [f"q{n}"], {})[0],
                             capacity.QUEUED)
        self.assertEqual(self.cli("testq", "q1", "set", "build", "--state", "queued", "--launch", "q1-s1").returncode, 0)
        t = float(int(time.time()))
        self.assertEqual(capacity.drop(rows, "1", {"sessionId": "c" * 36, "name": "two words"}, t=t), (0, "dropped id=1 q1-s1 (q1)"))
        self.assertEqual((self.queue_files(), capacity.ties()), (["2.json"], {}), "its tie goes with it")
        self.assertEqual(self.log_events()[-1], {"t": t, "event": "drop", "id": 1, "name": "q1-s1", "story": "q1",
                                                 "by": f"a session ({'c' * 36})"})
        self.assertEqual((self.claude / "stories" / "q1.md").read_text(),
                         f"> dropped q1-s1 · {time.strftime('%Y-%m-%d %H:%M', time.localtime(t))} · by a session ({'c' * 36})\n")
        self.assertEqual([q["id"] for q in json.loads((self.claude / "capacity" / "status.json").read_text())["queue"]], [2])
        pid = self.sleeper()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid):
            self.assertEqual(capacity.start(rows, "2", {})[0], 0)
        self.assertEqual(capacity.drop(rows, "q2-s1", {}), (1, f"id=2 q2-s1 is launching (flowkit-spawn pid {pid}): not dropped"))
        self.assertEqual(self.queue_files(), ["2.json"])
        status = self.claude / "capacity" / "status.json"
        status.write_text(json.dumps({**json.loads(status.read_text()), "queue": [{"id": 1, "name": "q1-s1"}]}))  # an older snapshot
        capacity.status(rows)
        self.assertNotIn("gone", [e["event"] for e in self.log_events()], "a dropped launch did not leave by hand")

    def test_an_empty_queue_drains_in_one_read(self):
        self.agents([], "hang")
        start = time.monotonic()
        r = self.cli("drain")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertLess(time.monotonic() - start, 0.9, "no `claude agents` call")
        self.assertFalse((self.claude / "capacity" / "status.json").exists())

    def test_launched_hands_over_or_gives_back(self):
        app = self.devices()
        new = "c" * 8 + "-1111-1111-1111-" + "1" * 12
        rows = [self.row("demo-s2", new, app)]
        for pid, name, want in ((self.sleeper(), "demo-s2", {"simulator": new}), (self.sleeper(), None, {})):
            for f in (self.claude / "capacity" / "resources").glob("*.json"):
                f.unlink()
            with capacity.lock():
                capacity.reserve(pid, str(app), "demo", "demo-s2", {"simulator"}, time.time())
            capacity.launched(rows, pid, name)
            self.assertEqual((self.held(), capacity.markers()), (want, []))
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "repoint", "take", "release"])

    def test_the_wrapper_runs_status_with_nothing_configured(self):
        r = subprocess.run([str(PLUGIN / "bin" / "flowkit-capacity"), "status"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "slots 0/3\n", ""))
        self.assertTrue((self.claude / "capacity" / "status.json").exists())

    # waves: the scheduler over the queue and the running chains

    T = 1_800_000_000.0  # a fixed clock for the scheduler fixtures
    M = 60

    def running(self, tree, sid="0" * 8 + "-2222-2222-2222-" + "2" * 12):
        return {"tree": str(tree), "repo": str(tree), "story": Path(tree).name, "state": "running",
                "sessions": [{"session": sid, "name": "x"}]}

    def plan(self, found, items, log, slots=3, waiting=()):
        cfg = {**capacity.DEFAULTS, "slots": slots, "repos": {}}
        out = capacity.forecast(cfg, found, list(waiting), items, self.T, log)
        return [(round((p["start"] - self.T) / self.M), round((p["ready"] - self.T) / self.M), p["wave"])
                if p["start"] is not None else None for _, p in sorted(out.items(), key=lambda kv: (kv[0][0] != "queue", kv[0][1]))]

    def item(self, tree, slices=1, needs=()):
        return {"name": Path(tree).name, "tree": str(tree), "slices": slices, "needs": set(needs)}

    def test_waves_three_slots_foreign_chains_and_fallback_minutes(self):
        f1, f2, a, b, c = (self.repo(n) for n in ("f1", "f2", "a", "b", "c"))
        log = [  # two foreign chains: f1 started 10 min ago with 2 slices left after it, f2 40 min ago, its last
            {"t": self.T - 10 * self.M, "event": "launch", "name": "f1-s1", "story": "f1", "tree": str(f1), "left": 2},
            {"t": self.T - 40 * self.M, "event": "launch", "name": "f2-s3", "story": "f2", "tree": str(f2), "left": 0}]
        # no spans in the log: every repo is planned at slice_minutes (50)
        self.assertEqual(self.plan([self.running(f1), self.running(f2)],
                                   [self.item(a), self.item(b, 2), self.item(c)], log), [
            (0, 50, 1),    # a: the third slot, now
            (10, 110, 2),  # b: f2's last slice ends at its 50 minutes
            (50, 100, 3)]) # c: a ends; f1 still has 140 minutes to go
        # a slice past its median gets ten minutes yet, and a chain with no launch in the log one slice from now
        log[1]["t"] = self.T - 90 * self.M
        self.assertEqual(self.plan([self.running(f2)], [self.item(a)], log, slots=1), [(10, 60, 2)])
        self.assertEqual(self.plan([self.running(f2)], [self.item(a)], [], slots=1), [(50, 100, 2)])

    def test_waves_a_shared_resource_and_the_users_hold(self):
        a, b, c, d = (self.repo(n) for n in "abcd")
        self.devices()
        capacity.hold(None, {"emulator"}, 30, t=self.T)
        self.assertEqual(self.plan([], [self.item(a, 2, ["simulator"]), self.item(b, 1, ["simulator"]), self.item(c),
                                        self.item(d, 1, ["emulator"])], [], slots=4), [
            (0, 100, 1),    # a takes the simulator
            (100, 150, 3),  # b waits for it
            (0, 50, 1),     # c needs nothing: it passes b, which waits for a resource only
            (30, 80, 2)])   # d: the emulator is the user's for 30 minutes
        # a running chain holds its lease to its end; a queued launch goes before the batch
        sid = "e" * 8 + "-2222-2222-2222-" + "2" * 12
        capacity.take([self.row("x", sid, a)], sid, {"simulator"}, t=self.T)
        queued = [{"id": 4, "tree": str(c), "needs": ["simulator"], "left": 1, "continuation": False}]
        self.assertEqual(self.plan([self.running(a, sid)], [self.item(b, 1, ["simulator"])], [], waiting=queued), [
            (50, 150, 2),    # the queued launch, two slices, once the chain in a lets the simulator go
            (150, 200, 3)])  # the batch behind it

    def test_waves_medians_leave_out_held_time_and_parked_chains(self):
        r = self.repo("r")
        ev = lambda m, event, **kw: {"t": self.T + m * self.M, "event": event, "story": "r", "tree": str(r), **kw}
        log = [ev(0, "launch", name="r-s1", by="user"),
               ev(20, "launch", name="r-s2", by="chain", launcher="r-s1"),            # 20
               ev(50, "launch", name="r-s3", by="chain", launcher="r-s2"),            # 30
               ev(100, "queue", id=7, name="r-s4", by="chain", launcher="r-s3", held=600),  # 50 less 10 held
               {"t": self.T + 130 * self.M, "event": "dequeue", "id": 7, "name": "r-s4", "story": "r"},
               ev(130 + 13 * 60, "launch", name="r-s5", by="chain", launcher="r-s4")]  # parked: left out
        self.assertEqual(capacity.medians(log), {str(r): 30 * self.M})
        self.assertEqual(capacity.medians(log[:3]), {}, "two spans: slice_minutes stands in")

    def test_a_launch_drained_again_and_again_while_it_waits_is_one_start(self):
        r = self.repo("r")
        ev = lambda m, event, **kw: {"t": self.T + m * self.M, "event": event, "story": "r", **kw}
        log = [ev(0, "queue", id=7, name="r-s1", tree=str(r), by="user", left=2),
               *(ev(m, "dequeue", id=7, name="r-s1") for m in (5, 10, 15, 20)),  # three looks while it waited, then its start
               ev(50, "launch", name="r-s2", tree=str(r), by="chain", launcher="r-s1")]
        self.assertEqual([(s["t"], s["name"], s["left"]) for s in capacity.starts(log)],
                         [(self.T + 20 * self.M, "r-s1", 2), (self.T + 50 * self.M, "r-s2", None)])
        with mock.patch.object(capacity, "MIN_SPANS", 1):
            self.assertEqual(capacity.medians(log), {str(r): 30 * self.M}, "one span, from its last dequeue")

    def test_the_gate_queues_with_the_forecast_eta(self):
        app, rows, _ = self.full_machine()
        code, msg = capacity.gate(rows, "4242", app, "demo", "demo-s1", self.prompt("Left: 1"), [], {}, t=self.T)
        self.assertEqual(code, capacity.QUEUED)
        self.assertEqual(capacity.entries()[0]["eta"], self.T + 50 * self.M, "other-s1's one slice at slice_minutes")
        self.assertEqual(self.log_events()[-1]["left"], 1)

    def test_waves_plan_line_and_the_test_queue(self):
        app = self.devices()
        a, b, c = (self.repo(n) for n in "abc")
        self.story("epic", "> launched app-s1\n")
        rows = [self.row("app-s1", "f" * 8 + "-2222-2222-2222-" + "2" * 12, app)]
        self.agents(rows)
        (self.claude / "stories" / "epic.tests.md").write_text(
            "# epic test queue\nLogin · !1 · sim · ready to test ·  · on the release build\nOld · !2 · sim · tested · \n")
        lines = capacity.waves(rows, [f"a={a}:2:simulator", f"b={b}", f"c={c}:1:emulator+simulator"], "epic",
                               write=True, t=self.T)
        hm = lambda m: time.strftime("%H:%M", time.localtime(self.T + m * self.M))
        self.assertEqual(lines, [
            f"a · wave 1 · now · ready ~{hm(100)} · 2 slices · needs simulator",
            f"b · wave 1 · now · ready ~{hm(50)} · 1 slice · shed",
            f"c · wave 2 · start ~{hm(100)} · ready ~{hm(150)} · 1 slice · needs emulator, simulator",
            f"Plan: 1 of 3 now (a) · 1 queued (c ~{hm(100)}) · 1 shed (b) · slots 3/3 · 1 wait on your testing"])
        day = lambda m: "Since: " + time.strftime("%Y-%m-%d %H:%M", time.localtime(self.T + m * self.M))
        self.assertEqual(capacity.read_tests("epic")[1][-1],
                         ["c", "", "", "queued, wave 2, needs emulator, simulator", hm(150), day(0)])
        self.assertEqual(capacity.ties(), {"c": {"story": "epic", "item": "c"}})
        self.assertIn(("waves", 3), [(e["event"], e.get("items")) for e in self.log_events()], "a batch, for the report")
        # the drain moves the line to running with its ready time
        capacity.write_json(self.claude / "capacity" / "queue" / "1.json",
                            {"name": "c", "story": "epic", "tree": str(c), "argv": [], "needs": ["simulator"], "left": 0,
                             "continuation": False, "queued": self.T})
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            capacity.drain([], t=self.T + 5 * self.M)
        self.assertEqual(capacity.read_tests("epic")[1][-1][3:], ["running", hm(55), day(5)], "a new stage, a new Since")
        self.assertEqual(capacity.read_tests("epic")[1][0], ["Login", "!1", "sim", "ready to test", "", "on the release build"],
                         "a sixth field is a note, not the ETA, and a rewrite keeps it")
        self.assertEqual(capacity.ties(), {})
        with self.assertRaises(ValueError):
            capacity.waves(rows, ["no-tree"], t=self.T)

    def test_testq_writes_through_the_lock(self):
        procs = [subprocess.Popen(["python3", str(CAPACITY), "testq", "epic", "set", f"{w}-{n}", "--state", "building",
                                   "--eta", "14:30"], stdout=subprocess.DEVNULL) for w in "ab" for n in range(8)]
        self.assertEqual([p.wait() for p in procs], [0] * 16)
        _, lines = capacity.read_tests("epic")
        self.assertEqual(sorted(x[0] for x in lines), sorted(f"{w}-{n}" for w in "ab" for n in range(8)), "no write lost")
        self.assertEqual({x[4] for x in lines}, {"14:30"})
        r = self.cli("testq", "epic", "set", "a-0", "--state", "ready to test", "--eta", "", "--mr", "!9", at=self.T)
        self.assertEqual(r.stdout.strip(), f"a-0 · !9 ·  · ready to test ·  · Since: {time.strftime('%Y-%m-%d %H:%M', time.localtime(self.T))}")
        test = [e for e in self.log_events() if e["event"] == "test"]
        self.assertEqual(len(test), 17)
        self.assertEqual((test[-1]["before"], test[-1]["state"], test[-1]["eta"]), ("building", "ready to test", ""))
        for w in "ab":
            for n in range(8):
                self.assertEqual(self.cli("testq", "epic", "drop", f"{w}-{n}").returncode, 0)
        self.assertFalse(capacity.tests_path("epic").exists(), "an empty queue deletes the file")
        self.assertEqual(self.cli("testq", "epic", "drop", "a-0").returncode, 1)

    def test_testq_state_starts_with_a_stage_and_since_notes_each_change_of_it(self):
        """Decision 152: a state's first word is one of the stages, Since: when it last changed (ready and
        testing are one), and a line is yours by its stage and gate alone (146)."""
        stamp = lambda t: "Since: " + time.strftime("%Y-%m-%d %H:%M", time.localtime(t))
        link = "https://gitlab.com/g/p/-/merge_requests/9"
        r = self.cli("testq", "epic", "set", "Login", "--state", "to test (you)")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("starts with one of building, running, queued, ready, testing, fixing, passed, merged, dropped", r.stderr)
        self.assertFalse(capacity.tests_path("epic").exists(), "nothing is written")
        for n, state in enumerate(("building", "ready to test", "testing on the phone", "ready, again")):
            self.assertEqual(self.cli("testq", "epic", "set", "Login", "--state", state, "--mr", link, at=self.T + n * 600).returncode, 0)
        line = capacity.read_tests("epic")[1][0]
        self.assertEqual(line, ["Login", link, "", "ready, again", "", stamp(self.T + 600)], "ready and testing are one stage")
        self.assertTrue(capacity.is_yours(line))
        self.cli("testq", "epic", "set", "Login", "--state", "fixing: the e2e job failed", at=self.T + 3000)
        line = capacity.read_tests("epic")[1][0]
        self.assertEqual((line[5:], capacity.is_yours(line)), ([stamp(self.T + 3000)], False))
        self.assertEqual(self.cli("testq", "epic", "set", "Login", "--state", "").returncode, 2, "an empty state has no stage")

    def test_testq_eta_is_the_fifth_field_and_the_notes_stay(self):
        notes = "sim build 412 · dark mode too · see the story · after the release · ask before merging"
        path = capacity.tests_path("epic")
        path.write_text(f"# epic test queue\nLogin · !1 · sim · building · 14:30 · {notes}\nShort · !2\nJust a sentence\n")
        r = self.cli("testq", "epic", "set", "Login", "--eta", "15:10", "--state", "ready to test", at=self.T)
        notes += f" · Since: {time.strftime('%Y-%m-%d %H:%M', time.localtime(self.T))}"
        self.assertEqual(r.stdout.strip(), f"Login · !1 · sim · ready to test · 15:10 · {notes}")
        self.assertEqual(self.cli("testq", "epic", "set", "Login", "--eta", "").stdout.strip(),
                         f"Login · !1 · sim · ready to test ·  · {notes}", "a cleared ETA leaves its place, the notes stay sixth")
        self.assertEqual(self.cli("testq", "epic", "set", "Short", "--eta", "16:00").stdout.strip(), "Short · !2 ·  ·  · 16:00")
        self.assertEqual(path.read_text(), "# epic test queue\n"
                         f"Login · !1 · sim · ready to test ·  · {notes}\nShort · !2 ·  ·  · 16:00\nJust a sentence\n")
        self.assertEqual(self.cli("testq", "epic").stdout.splitlines()[0], f"Login · !1 · sim · ready to test ·  · {notes}")

    def test_the_gate_is_a_whole_field_that_starts_with_its_label(self):
        path = capacity.tests_path("epic")
        old = ("# epic test queue\n# kept by the coordinator\n"
               "Receipts list · !7 · sim · ready to test · 14:30 · held at the gate: his word · the Gate: is review\n"
               "Vehicles · !8 · emulator · building · 15:00 · on build 412 · Gate: device test (Android) · Gate: later\n"
               "Colours · !9 · Gate: your look (after the release)\n"
               "Fonts · !10 · gate: merges on green · tested\n"
               "Gate: not an item's gate\n"
               "A sentence that names no field at all\n")
        path.write_text(old)
        lines = capacity.read_tests("epic")[1]
        self.assertEqual([capacity.gate_of(x) for x in lines],
                         ["", "device test (Android)", "your look (after the release)", "merges on green", "", ""],
                         "prose with the word in it is no gate; the first field with the label wins")
        self.assertEqual(lines[1][5:], ["on build 412", "Gate: device test (Android)", "Gate: later"], "a second one stays a note")
        self.assertEqual(lines[2], ["Colours", "!9", "", "", "", "Gate: your look (after the release)"],
                         "one written in a field's place is lifted out of it")
        self.assertEqual(lines[3][:6], ["Fonts", "!10", "tested", "", "", "gate: merges on green"])
        # a write of another line leaves every line without a gate, and one whose gate is a note, as written
        self.cli("testq", "epic", "set", "New", "--state", "building", at=self.T)
        since = f"Since: {time.strftime('%Y-%m-%d %H:%M', time.localtime(self.T))}"
        self.assertEqual(path.read_text(), old.replace("Colours · !9 · Gate:", "Colours · !9 ·  ·  ·  · Gate:").replace(
            "Fonts · !10 · gate: merges on green · tested", "Fonts · !10 · tested ·  ·  · gate: merges on green")
            + f"New ·  ·  · building ·  · {since}\n")
        # --gate: free text, replaced where it stands, added last, removed by an empty one
        self.assertEqual(self.cli("testq", "epic", "set", "Vehicles", "--gate", "your look, then merges on green").stdout.strip(),
                         "Vehicles · !8 · emulator · building · 15:00 · on build 412 · Gate: your look, then merges on green · Gate: later")
        self.assertEqual(self.cli("testq", "epic", "set", "New", "--gate", "Gate: device test").stdout.strip(),
                         f"New ·  ·  · building ·  · {since} · Gate: device test")
        self.assertEqual(self.cli("testq", "epic", "set", "Receipts list", "--gate", "merges on green", "--eta", "").stdout.strip(),
                         "Receipts list · !7 · sim · ready to test ·  · held at the gate: his word · the Gate: is review"
                         " · Gate: merges on green")
        self.assertEqual(self.cli("testq", "epic", "set", "New", "--gate", "").stdout.strip(), f"New ·  ·  · building ·  · {since}")
        self.assertEqual([e.get("gate") for e in self.log_events() if e["event"] == "test"],
                         [None, "your look, then merges on green", "Gate: device test", "merges on green", ""])

    def test_the_test_line_cases_read_as_the_board_reads_them(self):
        """The cases of fixtures/test-lines.json, which the board's tests read too."""
        for case in json.loads((PLUGIN / "tests" / "fixtures" / "test-lines.json").read_text(encoding="utf-8")):
            capacity.tests_path("case").write_bytes(case["text"].encode("utf-8"))
            lines = [{"item": x[0], "mr": x[1], "device": x[2], "state": x[3], "eta": x[4], "notes": " · ".join(x[5:]),
                      "gate": capacity.gate_of(x), "yours": capacity.is_yours(x), "stage": capacity.stage_of(x[3]) or None,
                      "since": capacity.since_of(x) and time.strftime("%Y-%m-%d %H:%M", time.localtime(capacity.since_of(x))),
                      "afterMerge": capacity.after_merge(x)} for x in capacity.read_tests("case")[1]]
            self.assertEqual(lines, case["lines"], case["case"])

    def test_the_plan_line_leaves_out_what_merges_on_green(self):
        app = self.devices()
        self.agents([])
        capacity.tests_path("epic").write_text(
            "Login · !1 · sim · ready to test\n"
            "Fonts · !2 · sim · ready to test ·  · Gate: merges on green once the pipeline is\n"
            "Colours · !3 · sim · ready to test · Gate: your look\n"
            "Icons · !4 · sim · ready to test ·  · Gate: device test, then merges on green\n"
            "Maps · !5 · sim · building · 15:00 · Gate: device test\n")
        self.assertEqual(capacity.waves([], [f"a={app}"], "epic", t=self.T)[-1].rsplit(" · ", 1)[1], "3 wait on your testing")
        self.assertEqual([bool(capacity.DEVICE.search(capacity.gate_of(x))) for x in capacity.read_tests("epic")[1]],
                         [False, False, False, True, True])

    # the tests of the user's that a hold serves: a brief's `For-test:`, `take --for-test`, ready, testing, result

    LOGIN, GUEST = "1798 [13] Login, on the \"Pay\" tab: retry #2", "Guest checkout"

    def rig(self, *header, stage="ready to test: build 5"):
        """app with two devices of kind test and its test queue `demo`, each line at stage; a full machine; a brief with header."""
        app = self.repo("app")
        self.conf.write_text("slots = 1\nweight test = 1\nweight implementation = 1\n"
                             f"[{app}]\nresource phone = s\nresource tablet = s\nkind phone = test\nkind tablet = test\n")
        capacity.tests_path("demo").write_text("".join(
            f"{item} · !{n} · phone · {stage} · 14:30 · Gate: device test\n" for n, item in enumerate((self.LOGIN, self.GUEST), 1)))
        self.story("demo", "> launched demo-rig\n")
        self.agents([self.row("demo-rig", self.RIG, app)])
        return app, self.prompt("\n".join(["Repo: /r   Session: demo-rig", "Needs: phone, tablet", "Kind: test", *header]))

    RIG = "d" * 8 + "-1111-1111-1111-" + "1" * 12

    def lease(self, name="phone"):
        return json.loads((self.claude / "capacity" / "resources" / f"{name}.json").read_text())

    def says(self, name="phone"):
        return {k: v for k, v in self.lease(name).items() if k in capacity.STAGING}

    def line_of(self, data, name="phone"):
        return next(line for line in capacity.status_lines(data) if line.startswith(f"resource {name} "))

    def lines(self, queue="demo"):
        return [x[3] for x in capacity.read_tests(queue)[1]]

    def test_a_briefs_for_test_lines_name_the_tests_its_launch_serves(self):
        """One header line a test, the item to the line's end whatever it holds; `none`; or nothing said."""
        said = lambda *header: capacity.prompt_tests(self.prompt("\n".join(["Repo: /r", *header])))
        login, guest = ({"queue": "demo", "item": item} for item in (self.LOGIN, self.GUEST))
        self.assertEqual(said(f"For-test: demo#{self.LOGIN}", "Needs: phone   Left: 0", f"For-test: demo# {self.GUEST}  "),
                         ("you", [login, guest], []))
        self.assertEqual(said(f"Kind: test   For-test: demo#{self.GUEST} · !2 · phone · ready to test"), ("you", [guest], []),
                         "a whole line copied: its item")
        self.assertEqual((said("For-test: none"), said("For-test: None", f"For-test: demo#{self.GUEST}")),
                         (("none", [], []), ("you", [guest], [])))
        self.assertEqual(said("Needs: phone", "", f"For-test: demo#{self.GUEST}"), (None, [], []), "the body is not the header")
        self.assertEqual(said("For-test: Login form", "For-test: demo#", "For-test: ../x#Login", "For-test:"),
                         (None, [], ["Login form", "demo#", "../x#Login", ""]))
        self.assertEqual(capacity.prompt_header(self.prompt(f"For-test: demo#{self.LOGIN}\nNeeds: phone\nLeft: 1")), ({"phone"}, 1))

    def test_whom_a_brief_is_for_reads_as_the_shared_cases_say(self):
        """tests/fixtures/brief-tests.json, whose cases the board's forTestOf reads the same."""
        brief = self.tmp / "brief.md"
        for case in json.loads((Path(__file__).parent / "fixtures" / "brief-tests.json").read_text(encoding="utf-8")):
            brief.write_bytes(case["text"].encode())
            self.assertEqual(capacity.prompt_tests(brief)[:2], (case["purpose"], case["serves"]), case["case"])

    def test_a_brief_that_says_no_test_launches_and_queues_as_before(self):
        app, brief = self.rig()
        pid, side = self.sleeper(), self.prompt("Needs: phone\nKind: test")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(capacity.gate([], str(pid), app, "demo", "demo-rig", brief, [], {})[0], 0)
            self.assertEqual(capacity.gate([], "4242", app, "side", "side-rig", side, [], {})[0], capacity.QUEUED)
        self.assertEqual(set(self.lease()), {"session", "name", "story", "tree", "taken", "why"})
        (entry,) = capacity.entries()
        self.assertFalse({"purpose", "serves", "handed"} & set(entry))
        data = capacity.status([])
        self.assertEqual([(r["purpose"], r["serves"], r["phase"], r["readyAt"], r["until"]) for r in data["resources"]], [(None, [], None, None, None)] * 2)
        self.assertEqual([(q["purpose"], q["serves"]) for q in data["queue"]], [(None, [])])
        self.assertEqual([line for line in said.getvalue().splitlines() if "For-test" in line],
                         [f"capacity: {p} has no For-test: line in its header: whose test its devices are for is not said"
                          for p in (brief, side)], "said to a device test's launcher")
        for header in ("Needs: phone\nKind: implementation", "Needs: none\nKind: test", "Needs: phone\nKind: test\nFor-test: none"):
            with contextlib.redirect_stderr(io.StringIO()) as said:
                capacity.gate([], "4243", app, "more", "more-s1", self.prompt(header), [], {}, dry=True)
            self.assertNotIn("For-test", said.getvalue(), header)

    def test_whom_a_launch_serves_stays_through_the_queue_a_start_a_failed_try_and_its_session(self):
        app, brief = self.rig(f"For-test: demo#{self.GUEST}", "For-test: demo#Guest chekout", "For-test: Login", stage="building")
        t = float(int(time.time()))
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-rig", brief, ["rig"], {}, t=t)[0], capacity.QUEUED)
        self.assertEqual(said.getvalue().splitlines(), [
            "capacity: For-test: Login is not <queue>#<item>: ignored",
            "capacity: demo.tests.md has no line `Guest chekout`; it has `Guest checkout`"])
        serves = [{"queue": "demo", "item": item} for item in (self.GUEST, "Guest chekout")]
        self.assertEqual([(e["purpose"], e["serves"]) for e in capacity.entries()], [("you", serves)])
        # the brief as it reads now: in the queue's row at once, on the lease at the drain
        Path(brief).write_text(Path(brief).read_text().replace("For-test: demo#Guest chekout", f"For-test: demo#{self.LOGIN}"))
        serves = [{"queue": "demo", "item": item} for item in (self.GUEST, self.LOGIN)]
        data = capacity.status(None, t=t)
        self.assertEqual([(q["purpose"], q["serves"]) for q in data["queue"]], [("you", serves)])
        self.assertIn(f" · needs phone, tablet · for you: {self.GUEST} (+1 more) · queued ", capacity.status_lines(data)[-1])
        pid = self.sleeper()
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: pid):
            self.assertEqual(capacity.start([], "demo-rig", {}, t=t)[0], 0)
            self.assertEqual((self.says(), self.says("tablet")), ({"purpose": "you", "serves": serves},) * 2)
            capacity.launched([], pid, t=t + 5)  # no session came up: queued again
            self.assertEqual([(e["purpose"], e["tries"]) for e in capacity.entries()], [("you", 1)])
            self.assertEqual(len(capacity.drain([], t=t + 5 + capacity.RETRY)), 1)
            self.assertEqual(self.says()["serves"], serves)
        # an older drain writes the leases without it: the launch's own end puts it in
        path = self.claude / "capacity" / "resources" / "phone.json"
        path.write_text(json.dumps({k: v for k, v in self.lease().items() if k not in capacity.STAGING}))
        rows = [self.row("demo-rig", self.RIG, app)]
        capacity.launched(rows, pid, "demo-rig", t=t + 400)
        self.assertEqual((self.held(), self.says(), self.says("tablet")),
                         ({"phone": self.RIG, "tablet": self.RIG}, *({"purpose": "you", "serves": serves},) * 2))
        self.assertIn(f"held by demo-rig (demo) since {capacity.clock(t + 5 + capacity.RETRY)} (launch) · being prepared for you: "
                      f"{self.GUEST} (+1 more)", self.line_of(capacity.status(rows, t=t + 400)))

    def test_a_chains_next_slice_goes_on_with_the_tests_of_the_device_it_takes_over(self):
        """Its own brief says whom it serves; a silent one keeps its closer's tests and their results, never a `none`, and
        only with the device; how far the closer was never passes."""
        app, _ = self.rig()
        self.conf.write_text(self.conf.read_text().replace("slots = 1", "slots = 9"))
        rows = [self.row("demo-rig", self.RIG, app)]
        me = {"sessionId": self.RIG, "name": "demo-rig", "cwd": str(app)}
        guest, login = {"queue": "demo", "item": self.GUEST}, {"queue": "demo", "item": self.LOGIN}

        def closes(*header, needs="Needs: phone", took=(f"demo#{self.GUEST}", f"demo#{self.LOGIN}")):
            (self.claude / "capacity" / "resources" / "phone.json").unlink(missing_ok=True)  # the slice before is over
            self.assertEqual(capacity.take(rows, self.RIG, {"phone"}, for_test=took)[0], 0)
            if took != ("none",):
                capacity.tests_path("demo").write_text(capacity.tests_path("demo").read_text().replace("passed", "ready"))
                self.assertEqual((capacity.ready(rows, self.RIG)[0], capacity.result(rows, guest, True, "", {})[0]), (0, 0))
            with contextlib.redirect_stderr(io.StringIO()):
                code, _ = capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-s2", self.prompt("\n".join([needs, *header])), [], me)
            return code, self.says() if "phone" in self.held() else capacity.entries()[-1]
        kept = {"purpose": "you", "serves": [{**guest, "result": "passed"}, login]}
        self.assertEqual(closes("Kind: implementation"), (0, kept))
        self.assertEqual(closes(f"For-test: demo#{self.GUEST}"), (0, {"purpose": "you", "serves": [{**guest, "result": "passed"}]}))
        self.assertEqual(closes("For-test: none"), (0, {"purpose": "none", "serves": []}))
        self.assertEqual(closes("Kind: test", took=("none",)), (0, {}), "`none` was the closer's word on its own check")
        code, own = closes(needs="Needs: none")
        self.assertEqual((code, own["phase"]), (0, "testing"), "it takes no device over: the closer's hold is as it was")
        # queued, since a device it needs is busy: the closer gives back what it holds, the entry keeps the tests
        other = "e" * 8 + "-1111-1111-1111-" + "1" * 12
        rows.append(self.row("side-s1", other, app))
        self.assertEqual(capacity.take(rows, other, {"tablet"})[0], 0)
        code, entry = closes(needs="Needs: phone, tablet")
        self.assertEqual((code, {k: entry[k] for k in ("purpose", "serves", "handed")}), (capacity.QUEUED, {**kept, "handed": True}))
        self.assertEqual(capacity.serving(entry), ("you", kept["serves"]), "its brief is silent still")
        Path(entry["prompt"]).write_text(f"Needs: phone, tablet\nFor-test: demo#{self.LOGIN}\n")
        self.assertEqual(capacity.serving(entry), ("you", [login]))
        # the repository's one checkout, which every slice takes, is no device: with it alone no test goes on
        self.conf.write_text(self.conf.read_text() + "checkouts = 1\n")
        shutil.rmtree(self.claude / "capacity")
        self.assertEqual(capacity.take(rows, self.RIG, {"app-checkout", "phone"}, for_test=[f"demo#{self.LOGIN}"])[0], 0)
        self.assertEqual(self.says("app-checkout"), self.says(), "all it holds says the same")
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-s3", self.prompt("Needs: none\nKind: docs"), [], me)
        self.assertEqual((code, self.says("app-checkout"), self.says()["serves"]), (0, {}, [login]))

    def test_take_for_test_says_whom_a_sessions_devices_serve(self):
        app, _ = self.rig()
        take = lambda *args: self.cli("take", *args, "--session", self.RIG)
        r = take("phone", "--for-test", f"demo#{self.GUEST}")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, f"took phone · being prepared for you: {self.GUEST}\n", ""))
        # what it takes beside it serves the same; a test more, on names it holds, takes nothing; an unknown item is said
        self.assertEqual(take("phone", "tablet").returncode, 0)
        self.assertEqual(self.says("tablet"), {"purpose": "you", "serves": [{"queue": "demo", "item": self.GUEST}]})
        r = take("phone", "--for-test", "demo#guest checkout page", "--for-test", f"demo#{self.GUEST}")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (
            0, f"phone · being prepared for you: {self.GUEST} (+1 more)\n",
            "capacity: demo.tests.md has no line `guest checkout page`; it has `Guest checkout`\n"))
        self.assertEqual([s["item"] for s in self.says("tablet")["serves"]], [self.GUEST, "guest checkout page"], "all it holds")
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "take"])
        self.assertEqual([e.get("purpose") for e in self.log_events()], ["you", "you"])
        self.assertEqual(take("phone", "--for-test", "none", "--for-test", f"demo#{self.LOGIN}").returncode, 0, "`none` clears first")
        self.assertEqual([s["item"] for s in self.says()["serves"]], [self.LOGIN])
        r = take("phone", "--for-test", "none")
        self.assertEqual((r.stdout, self.says()), ("phone · for its own check\n", {"purpose": "none"}))
        r = take("phone", "--for-test", "Login")
        self.assertEqual((r.returncode, r.stderr), (2, "take --for-test takes <queue>#<item>, or none: Login\n"))

    def test_a_briefs_ready_in_counts_from_its_launch_and_not_from_the_gate_that_queued_it(self):
        """Kept on every device of the launch: at the gate, from the queue as the brief reads then, and anew at a hand-over."""
        app, brief = self.rig(f"For-test: demo#{self.LOGIN}", "Left: 0   Ready-in: 40 minutes, a build among them")
        t, m = float(int(time.time())), 60
        said = lambda name="phone": self.lease(name).get("estimate")
        pid = self.sleeper()
        self.assertEqual(capacity.gate([], str(pid), app, "demo", "demo-rig", brief, [], {}, t=t)[0], 0)
        self.assertEqual((said(), said("tablet")), ({"from": t + 40 * m, "to": t + 60 * m, "at": t},) * 2, "its end half as long again as it lay ahead")
        rows = [self.row("demo-rig", self.RIG, app)]
        self.agents(rows)
        capacity.launched(rows, pid, "demo-rig", t=t + 5)
        self.assertEqual((self.held()["phone"], said()["at"]), (self.RIG, t), "the session that came up has it")
        # a hand-over: the next slice's own brief says it, a silent one says nothing of what its closer said
        closer = {"sessionId": self.RIG, "name": "demo-rig", "cwd": str(app)}
        for header, estimate in ((f"Needs: phone\nKind: test\nReady-in: 10\nFor-test: demo#{self.LOGIN}", {"from": t + 70 * m, "to": t + 75 * m, "at": t + 60 * m}),
                                 (f"Needs: tablet\nKind: test\nFor-test: demo#{self.LOGIN}", None)):
            self.assertEqual(capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-s2", self.prompt(header), [], closer, t=t + 60 * m)[0], 0)
            self.assertEqual(said("phone" if estimate else "tablet"), estimate)
        # queued: as the brief reads when its turn comes, from then on; with the prompt gone what the gate read
        shutil.rmtree(self.claude / "capacity")
        brief = self.prompt(f"Needs: phone\nKind: test\nFor-test: demo#{self.LOGIN}\nReady-in: 40")
        self.assertEqual(capacity.gate(None, "4242", app, "side", "side-rig", brief, [], {}, t=t)[0], capacity.QUEUED)
        (entry,) = capacity.entries()
        self.assertEqual((entry["ready_in"], capacity.ready_in(entry)), (40, 40))
        text = Path(brief).read_text()
        Path(brief).write_text(text.replace("Ready-in: 40", "Ready-in: 20"))
        self.assertEqual(capacity.ready_in(entry), 20)
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual(len(capacity.drain([], t=t + 90 * m)), 1)
        self.assertEqual(said(), {"from": t + 110 * m, "to": t + 120 * m, "at": t + 90 * m})
        Path(brief).unlink()
        self.assertEqual(capacity.ready_in(entry), 40)
        # a word that is no number of minutes is said, and nothing is kept of it
        for word in ("1h", "0", "-5", "", "40min"):
            brief = self.prompt(f"Needs: none\nReady-in: {word}")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                capacity.gate([], "4243", self.repo(f"odd{len(word)}{word.strip('-')}"), "odd", "odd-s1", brief, [], {}, dry=True, t=t)
            self.assertIn(f"capacity: Ready-in: {word} is no whole number of minutes: ignored\n", err.getvalue())
            self.assertEqual(capacity.prompt_ready_in(brief), (None, word))
        self.assertEqual(capacity.prompt_ready_in(self.prompt("Needs: phone\n\nReady-in: 40")), (None, None), "the body is not the header")

    def test_ready_about_is_the_holders_newer_word_until_it_is_ready(self):
        app, _ = self.rig()
        rows = [self.row("demo-rig", self.RIG, app)]
        self.agents(rows)
        t = float(int(time.time()))
        at = lambda minutes: time.strftime("%Y-%m-%d %H:%M", time.localtime(t + minutes * 60))
        say = lambda word: self.cli("ready-about", word, "--session", self.RIG)
        estimate = lambda name="phone": self.lease(name).get("estimate")
        self.assertEqual((say(at(40)).returncode, say(at(40)).stderr), (1, "this session holds nothing\n"))
        capacity.take(rows, self.RIG, {"phone"})
        r = say(at(40))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertRegex(r.stdout, r'^phone · ~[-\d: ]+ to \d\d:\d\d, shown once it is said whom it is for: `flowkit-capacity take phone --for-test '
                                   r'"<queue>#<item>"`, or none\n$')
        # said whom it is for, and with a device more: the same hour on both; `none` in its place is another thing's hour
        self.assertEqual(self.cli("take", "phone", "tablet", "--session", self.RIG, "--for-test", f"demo#{self.LOGIN}").returncode, 0)
        kept = estimate()
        self.assertEqual((kept["from"], kept, self.says()["purpose"]), (capacity.until_arg(at(40), t), estimate("tablet"), "you"))
        self.assertAlmostEqual(kept["to"] - kept["from"], (kept["from"] - kept["at"]) / 2, places=3)
        self.assertEqual((capacity.take(rows, self.RIG, {"phone"}, for_test=["none"])[0], estimate(), estimate("tablet")), (0, None, None))
        self.assertRegex(say(at(30)).stdout, r"^phone, tablet · for its own check · free ~[-\d: ]+ to \d\d:\d\d\n$")
        self.assertEqual(capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.LOGIN}"])[0], 0)
        self.assertIsNone(estimate())
        r = say(at(20))
        self.assertRegex(r.stdout, rf"^phone, tablet · being prepared for you: {capacity.re.escape(self.LOGIN)} · ready ~[-\d: ]+ to \d\d:\d\d\n$")
        event = self.log_events()[-1]
        self.assertEqual((event["event"], event["resources"], event["estimate"]), ("ready-about", ["phone", "tablet"], estimate()))
        # ready: the estimate is over, and the log has what it was; while they wait, and while they test, there is none to say
        said = estimate()
        self.assertEqual(capacity.ready(rows, self.RIG)[0], 0)
        self.assertEqual((estimate(), estimate("tablet"), self.log_events()[-1]["estimate"]), (None, None, said))
        r = say(at(60))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, rf"^phone, tablet · ready for you until \d\d:\d\d: {capacity.re.escape(self.LOGIN)}: no hour is kept while that sitting runs\n$")
        self.assertEqual(capacity.result(rows, {"queue": "demo", "item": self.LOGIN}, False, "", {})[0], 0)
        self.assertEqual((say(at(60)).returncode, estimate()["from"]), (0, capacity.until_arg(at(60), t)), "it failed: when it is there again")
        self.assertEqual(capacity.testing(rows, {"sessionId": self.RIG})[0], 0)
        self.assertIsNone(estimate(), "the holder's own word that they test is a staging too")
        # wrong calls, and a session nobody lists
        for word in ("soon", "25:00", at(-5), ""):
            r = say(word)
            self.assertEqual((r.returncode, r.stdout), (2, ""), word)
            self.assertIn("ready-about takes a time to come", r.stderr)
        noon = datetime(2026, 11, 3, 12, 0).timestamp()
        self.assertEqual([capacity.about_arg(word, noon) for word in ("12:40", "00:00", "11:59", "2026-11-05 09:00")],
                         [datetime(2026, 11, 3, 12, 40).timestamp(), datetime(2026, 11, 4, 0, 0).timestamp(), None, datetime(2026, 11, 5, 9, 0).timestamp()],
                         "one that has just passed is no time of tomorrow's")
        self.agents([])
        r = subprocess.run(["python3", str(CAPACITY), "ready-about", at(40)], capture_output=True, text=True, env={**os.environ, "CLAUDE_PID": ""})
        self.assertEqual((r.returncode, r.stderr), (4, f"{capacity.UNLISTED}\n"))

    # the hours: when a hold is ready and given back, when a queued launch starts, as far as somebody said it or the log measured it

    def busy_devices(self, **tests):
        """app with one device of kind test per name, each held since self.T by a session of its own (`<name>-rig`) for the test of demo's
        given with it, for its own check (`none`), or with nothing said (""); the clock stands at self.T. The rows of `claude agents`."""
        app = self.repo("app")
        self.conf.write_text(f"slots = 9\nweight test = 1\nweight implementation = 1\n[{app}]\n" + "".join(f"resource {n} = s\nkind {n} = test\n" for n in tests))
        items = {test for test in tests.values() if test not in ("", "none")} | {self.LOGIN}
        capacity.tests_path("demo").write_text("".join(f"{item} · !1 · phone · building\n" for item in sorted(items)))
        rows = [self.row(f"{n}-rig", f"{k:08x}-3333-3333-3333-333333333333", app) for k, n in enumerate(tests, 1)]
        clock = mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_NOW": str(self.T)})
        clock.start()
        self.addCleanup(clock.stop)
        for row, (n, test) in zip(rows, tests.items()):
            said = {"": [], "none": ["none"]}.get(test, [f"demo#{test}"])
            self.assertEqual(capacity.take(rows, row["sessionId"], {n}, for_test=said, t=self.T)[0], 0)
        return rows

    def log_lines(self, *lines):
        """Lines of the log of days before self.T."""
        with open(self.claude / "capacity" / "log.jsonl", "a") as f:
            f.write("".join(json.dumps(line) + "\n" for line in lines))

    def sat(self, *minutes):
        """The log of sittings that took so many minutes each."""
        self.log_lines(*({"t": self.T - capacity.DAY + m * self.M, "event": "over", "session": f"x{m}", "readyAt": self.T - capacity.DAY} for m in minutes))

    def hours(self, rows, after=0):
        """Every hour of status.json as it is so many minutes after self.T, by the resource's or the launch's name: readyAbout, then
        endsAbout or startsAbout, each (from, to, overdue) in minutes from self.T or None."""
        at = lambda hour: hour and (*(round((hour[k] - self.T) / self.M) for k in ("from", "to")), hour["overdue"])  # noqa: E731
        data = capacity.status(rows, self.T + after * self.M)
        self.assertEqual({r["until"] for r in data["resources"]}, {None}, "never the end of a session's hold")
        return {**{r["name"]: (at(r["readyAbout"]), at(r["endsAbout"])) for r in data["resources"]},
                **{q["name"]: (at(q["readyAbout"]), at(q["startsAbout"])) for q in data["queue"]}}

    def clocks(self, *minutes):
        """A hold's or a launch's hour as a status line has it."""
        return "~" + " to ".join(time.strftime("%H:%M", time.localtime(self.T + m * self.M)) for m in minutes)

    def test_a_holds_hours_are_what_was_said_and_measured_and_none_where_nobody_knows(self):
        rows = self.busy_devices(check="none", phone=self.LOGIN, silent="")
        check, phone, silent = (row["sessionId"] for row in rows)
        none = (None, None)
        self.assertEqual(self.hours(rows), {"check": none, "phone": none, "silent": none})
        for sid, minutes in ((check, 40), (phone, 20), (silent, 10)):
            self.assertEqual(capacity.ready_about(rows, sid, self.T + minutes * self.M, t=self.T)[0], 0)
        self.sat(20, 60)
        self.assertEqual(self.hours(rows), {"check": (None, (40, 60, False)), "phone": ((20, 30, False), None), "silent": none},
                         "the user's part is measured by three sittings, not by two; and whom silent holds it for is not said")
        self.sat(100)
        self.assertEqual(self.hours(rows)["phone"], ((20, 30, False), (60, 110, False)), "ready, plus the quartiles 40 and 80")
        line = lambda name, after=0: self.line_of(capacity.status(rows, self.T + after * self.M), name).split(" (take) · ")[-1]  # noqa: E731
        self.assertEqual(line("check"), f"for its own check · free {self.clocks(40, 60)}")
        self.assertEqual(line("phone"), f"being prepared for you: {self.LOGIN} · ready {self.clocks(20, 30)} · free {self.clocks(60, 110)}")
        # past its end and not there: overdue, and the hour stays what it was
        self.assertEqual(self.hours(rows, 60)["check"], (None, (40, 60, False)))
        self.assertEqual(self.hours(rows, 61), {"check": (None, (40, 60, True)), "phone": ((20, 30, True), (60, 110, False)), "silent": none})
        self.assertEqual(line("check", 61), f"for its own check · free {self.clocks(40, 60)}, overdue")
        # once it is on the devices the user's part counts from there, and nothing is to be ready any more
        self.assertEqual(capacity.ready(rows, phone, t=self.T + 70 * self.M)[0], 0)
        self.assertEqual(self.hours(rows, 70)["phone"], (None, (110, 150, False)))
        self.assertEqual(capacity.testing(rows, {}, {"queue": "demo", "item": self.LOGIN}, t=self.T + 90 * self.M)[0], 0)
        self.assertEqual(self.hours(rows, 151)["phone"], (None, (110, 150, True)))
        # it failed: when it is there again nobody said yet; it passed: nothing is to come
        self.assertEqual(capacity.result(rows, {"queue": "demo", "item": self.LOGIN}, False, "", {}, t=self.T + 160 * self.M)[0], 0)
        self.assertEqual(self.hours(rows, 160)["phone"], none)
        self.assertEqual(capacity.ready_about(rows, phone, self.T + 180 * self.M, t=self.T + 160 * self.M)[0], 0)
        self.assertEqual(self.hours(rows, 160)["phone"][0], (180, 190, False))
        self.assertEqual(capacity.result(rows, {"queue": "demo", "item": self.LOGIN}, True, "", {}, t=self.T + 170 * self.M)[0], 0)
        self.assertEqual(self.hours(rows, 170)["phone"], none)

    def test_the_log_has_how_long_each_sitting_took_however_it_ended(self):
        rows = self.busy_devices(a=self.LOGIN, b=self.LOGIN, c=self.LOGIN, d=self.LOGIN, e=self.LOGIN, f="none")
        ids = {row["name"][0]: row["sessionId"] for row in rows}
        at = lambda minutes: self.T + minutes * self.M  # noqa: E731
        took = lambda: sorted(round(s / self.M) for s in capacity.sittings(capacity.events()))  # noqa: E731
        test = {"queue": "demo", "item": self.LOGIN}
        self.conf.write_text(self.conf.read_text() + "resource stack = s\n")
        self.assertEqual(capacity.take(rows, ids["b"], {"b", "stack"}, t=at(0))[0], 0)
        for name in "abcde":
            self.assertEqual(capacity.ready(rows, ids[name], t=at(0))[0], 0)
        self.assertEqual(capacity.release(rows, ids["b"], {"stack"}, t=at(5))[0], 0)  # one of the two it holds: the sitting goes on
        self.assertEqual((took(), "readyAt" in self.log_events()[-1]), ([], False))
        self.assertEqual(capacity.release(rows, ids["b"], t=at(12))[0], 0)  # the user said it in its pane, and it gave them back
        self.story("side", f"## c-rig · 2027-01-15 10:00\nSession: {ids['c']}\nNext: none\n")
        rows[2]["status"] = "idle"
        capacity.status(rows, at(15))  # it closed
        rows = [row for row in rows if row["name"] != "d-rig"]
        with mock.patch.object(capacity, "notice"):
            capacity.status(rows, at(18))  # it died: no word of the user's part
        self.assertEqual(took(), [12, 15])
        self.assertEqual(capacity.keep(rows, {}, test, 20, t=at(30))[0], 0)
        self.assertEqual(capacity.testing(rows, {}, test, t=at(31))[0], 0)
        self.assertEqual(capacity.result(rows, test, True, "", {}, t=at(45))[0], 0)
        self.assertEqual((took(), [e["event"] for e in self.log_events()][-3:]), ([12, 15, 45, 45], ["over", "over", "result"]), "a and e at once")
        self.assertEqual(capacity.release(rows, ids["a"], t=at(50))[0], 0)
        self.assertEqual(len(took()), 4, "what it held on after the last result is no part of the user's")
        self.assertEqual(capacity.ready(rows, ids["e"], [test], t=at(60))[0], 0)
        self.assertIn("e-rig: not told that nobody started", capacity.idle(rows, t=at(121))[0])
        self.assertEqual(took(), [12, 15, 45, 45, 61], "nobody started")

    def behind(self, rows, name, *header):
        """A launch queued at self.T, with the header lines of its brief."""
        with contextlib.redirect_stderr(io.StringIO()):
            code, msg = capacity.gate(rows, "4242", self.repo(name), name, name, self.prompt("\n".join(header)), [name], {}, t=self.T)
        self.assertEqual(code, capacity.QUEUED, msg)

    def test_a_queued_launch_starts_when_what_it_waits_for_ends_and_at_no_hour_where_nobody_knows(self):
        rows = self.busy_devices(check="none", phone=self.LOGIN, silent="")
        check, phone, _ = (row["sessionId"] for row in rows)
        for sid, minutes in ((check, 40), (phone, 20)):
            self.assertEqual(capacity.ready_about(rows, sid, self.T + minutes * self.M, t=self.T)[0], 0)
        self.behind(rows, "first", "Needs: check", "Kind: test", "Ready-in: 10", f"For-test: demo#{self.LOGIN}")
        self.behind(rows, "second", "Needs: check", "Kind: test", "Ready-in: 10")  # says not whom it is for
        self.behind(rows, "third", "Needs: check", "Kind: test", "Ready-in: 10", "For-test: none")
        self.behind(rows, "quiet", "Needs: silent", "Kind: test", "Ready-in: 10", "For-test: none")
        self.behind(rows, "both", "Needs: check, silent", "Kind: test", "For-test: none")
        self.behind(rows, "user", "Needs: phone", "Kind: test", "Ready-in: 10", "For-test: none")
        self.behind(rows, "next", "Needs: phone", "Kind: test", "For-test: none")
        none = (None, None)
        self.assertEqual({n: h for n, h in self.hours(rows).items() if n not in ("check", "phone", "silent")}, {
            "first": ((50, 75, False), (40, 60, False)), **dict.fromkeys(("second", "third", "quiet", "both", "user", "next"), none)},
            "the user's part of first's hold is not measured, nor is that of the phone's")
        self.sat(20, 60, 100)
        self.assertEqual({n: h for n, h in self.hours(rows).items() if n not in ("check", "phone", "silent")}, {
            "first": ((50, 75, False), (40, 60, False)), "second": (None, (90, 155, False)), "third": none, "quiet": none, "both": none,
            "user": (None, (60, 110, False)), "next": (None, (70, 125, False))}, "an own check that takes 10 minutes: 10 to 15")
        lines = {line.split(" (")[0].split()[-1]: line for line in capacity.status_lines(capacity.status(rows, self.T)) if line.startswith("queue ")}
        self.assertIn(f" by user · {self.clocks(40, 60)} · priority from ", lines["first"])
        self.assertIn(" by user · priority from ", lines["quiet"], "no hour, though the plan's `eta` has one")
        self.assertTrue(all(q["eta"] for q in capacity.status(rows, self.T)["queue"]), "which stays as it was")
        # within the range `from` is now; past it the first in line is overdue, by the hour that was said, and nobody knows the rest
        self.assertEqual(self.hours(rows, 50)["first"], ((60, 75, False), (50, 60, False)))
        late = self.hours(rows, 61)
        self.assertEqual((late["first"], late["second"], late["user"]), ((None, (40, 60, True)), none, (None, (61, 110, False))))
        self.assertIn(f" · {self.clocks(40, 60)}, overdue", next(line for line in capacity.status_lines(capacity.status(rows, self.T + 61 * self.M))
                                                                if " first " in line))
        # it gives them back: the first starts now, and so the next in line has its hour again
        self.assertEqual(capacity.release(rows, check, t=self.T + 61 * self.M)[0], 0)
        after = self.hours(rows, 62)
        self.assertEqual((after["first"], after["second"]), (((72, 77, False), (62, 62, False)), (None, (112, 157, False))))

    def test_what_holds_every_launch_back_leaves_none_an_hour_and_a_put_off_moves_it(self):
        rows = self.busy_devices(check="none")
        self.assertEqual(capacity.ready_about(rows, rows[0]["sessionId"], self.T + 40 * self.M, t=self.T)[0], 0)
        self.behind(rows, "rig", "Needs: check", "Kind: test", "Ready-in: 10", f"For-test: demo#{self.LOGIN}")
        self.behind(rows, "own", "Needs: check", "Kind: test", "For-test: none")
        said = lambda: tuple(self.hours(rows)[n][1] for n in ("rig", "own"))  # noqa: E731
        self.assertEqual(said(), ((40, 60, False), None))
        self.assertEqual(capacity.defer(rows, {"queue": "demo", "item": self.LOGIN}, self.T + 50 * self.M, {}, t=self.T)[0], 0)
        self.assertEqual(said(), (None, None), "whichever of the two has it first, nobody knows until when")
        capacity.put_off(self.T, [{"queue": "demo", "item": self.LOGIN}])
        entry = self.claude / "capacity" / "queue" / "2.json"
        entry.rename(entry.with_name("2.off"))
        self.assertEqual(capacity.defer(rows, {"queue": "demo", "item": self.LOGIN}, self.T + 50 * self.M, {}, t=self.T)[0], 0)
        self.assertEqual(self.hours(rows)["rig"], ((60, 75, False), (50, 60, False)))
        capacity.put_off(self.T, [{"queue": "demo", "item": self.LOGIN}])
        first = self.claude / "capacity" / "queue" / "1.json"
        kept = first.read_text()
        first.write_text(json.dumps({**json.loads(kept), "retry": self.T + 45 * self.M}))
        self.assertEqual(self.hours(rows)["rig"][1], (45, 60, False), "a try that failed is made again no sooner")
        first.write_text(json.dumps({**json.loads(kept), "waits": "server"}))
        self.assertIsNone(self.hours(rows)["rig"][1], "where it goes is not there yet")
        first.write_text(kept)
        for name, text in (("away", time.strftime("%Y-%m-%d %H:%M\nby: x\n")), ("load-hold", ""), ("capacity/restart-hold", f"{self.T}\nby: you\n")):
            flag = self.claude / name
            flag.write_text(text)
            self.assertIsNone(self.hours(rows)["rig"][1], name)
            flag.unlink()
        self.assertEqual(self.hours(rows)["rig"][1], (40, 60, False))
        with mock.patch.object(capacity, "snapshot", return_value=None):
            self.assertIsNone(self.hours(None)["rig"][1], "claude agents did not answer")

    def test_a_launch_that_waits_for_a_slot_starts_by_the_measured_spans_and_two_replays_may_cross(self):
        rows = self.busy_devices(check="none")
        self.conf.write_text(self.conf.read_text().replace("slots = 9", "slots = 1"))
        lib, new = self.repo("lib"), self.repo("new")
        ev = lambda m, event, **kw: {"t": self.T - capacity.DAY + m * self.M, "event": event, "story": "old", "tree": str(lib), **kw}  # noqa: E731
        spans = [ev(0, "launch", name="o1", by="user"), *(ev(m, "launch", name=f"o{n}", by="chain", launcher=f"o{n - 1}")
                                                         for n, m in ((2, 40), (3, 100), (4, 160)))]  # 40, 60, 60: quartiles 50 and 60
        self.story("busy", "> launched busy-s1\n")
        runs = [*rows, self.row("busy-s1", "b" * 8 + "-3333-3333-3333-" + "3" * 12, lib)]
        began = {"t": self.T - 10 * self.M, "event": "launch", "name": "busy-s1", "story": "busy", "tree": str(lib), "by": "user"}
        self.behind(runs, "slot", "Kind: implementation")
        self.assertEqual(self.hours(runs)["slot"], (None, None), "neither measured nor in the log")
        self.log_lines(*spans)
        self.assertIsNone(self.hours(runs)["slot"][1], "when it began is not in the log")
        self.log_lines({**began, "left": 0})
        self.assertEqual(self.hours(runs)["slot"][1], (40, 50, False))
        self.assertEqual(self.hours(runs, 45)["slot"][1], (45, 50, False))
        self.assertIsNone(self.hours(runs, 51)["slot"][1], "it runs longer than most: nobody knows how long yet")
        self.log_lines({**began, "left": 2})
        self.assertEqual(self.hours(runs)["slot"][1], (140, 170, False), "two slices after it")
        self.log_lines({**began, "left": 0})
        # hand waits for a slot and the check's device; own needs no slot, so it takes the device before hand where that comes free first
        (self.claude / "capacity" / "queue" / "1.json").unlink()
        self.assertEqual(capacity.ready_about(rows, rows[0]["sessionId"], self.T + 10 * self.M, t=self.T - 90 * self.M)[0], 0)
        self.assertEqual(self.hours(runs)["check"][1], (10, 60, False))
        self.behind(runs, "hand", "Needs: check", "Kind: test", "Ready-in: 20", "For-test: none")
        self.behind(runs, "own", "Needs: check", "Kind: test", "Ready-in: 100", "For-test: none")
        path = next((self.claude / "capacity" / "queue").glob("3.json"))
        path.write_text(json.dumps({**json.loads(path.read_text()), "over_cap": True, "tree": str(lib)}))  # its chain's length is measured
        about = self.hours(runs)
        self.assertEqual((about["hand"][1], about["own"][1]), ((60, 110, False), (10, 90, False)),
                         "low: own at 10 for 100 minutes, then hand; high: hand at 60 for 30, then own")

    def test_a_repositorys_one_checkout_goes_with_its_chain(self):
        rows = self.busy_devices(check="none")
        self.conf.write_text(self.conf.read_text() + "checkouts = 1\n")
        app = self.tmp / "app"
        self.story("busy", "> launched busy-s1\n")
        runs = [*rows, self.row("busy-s1", "b" * 8 + "-3333-3333-3333-" + "3" * 12, app)]
        self.assertEqual(capacity.take(runs, runs[1]["sessionId"], {"app-checkout"}, for_test=["none"], t=self.T)[0], 0)
        self.assertEqual(capacity.ready_about(runs, runs[1]["sessionId"], self.T + 40 * self.M, t=self.T)[0], 0)
        ev = lambda m, event, **kw: {"t": self.T - capacity.DAY + m * self.M, "event": event, "story": "old", "tree": str(app), **kw}  # noqa: E731
        self.log_lines(ev(0, "launch", name="o1", by="user"),
                    *(ev(m, "launch", name=f"o{n}", by="chain", launcher=f"o{n - 1}") for n, m in ((2, 60), (3, 120), (4, 180))),
                    {"t": self.T, "event": "launch", "name": "busy-s1", "story": "busy", "tree": str(app), "by": "user", "left": 1})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(capacity.gate(runs, "4242", app, "wait", "wait-s1", self.prompt("Kind: docs"), [], {}, t=self.T)[0], capacity.QUEUED)
        about = self.hours(runs)
        self.assertEqual((about["app-checkout"], about["wait-s1"]), ((None, None), (None, (120, 120, False))),
                         "what its holder says is of the devices; the checkout is free when both slices are done")

    def test_ready_stages_the_tests_a_session_holds_devices_for(self):
        """The holder's word: a time and a clock on every device it holds, the lines ready, the same sitting while it lasts."""
        app, _ = self.rig(stage="building")
        rows = [self.row("demo-rig", self.RIG, app)]
        ready = lambda *args, at=0: self.cli("ready", *args, "--session", self.RIG, at=self.T + at)
        r = ready()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (
            1, "", 'this session holds nothing: `flowkit-capacity take <names> --for-test "<queue>#<item>"` first\n'))
        capacity.take(rows, self.RIG, {"phone", "tablet"}, t=self.T - 600)
        self.assertEqual((ready().returncode, ready().stderr), (
            1, "what this session holds serves no test of the user's: `flowkit-capacity take phone,tablet --for-test "
               '"<queue>#<item>"` says which, then ready again\n'))
        capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.GUEST}", f"demo#{self.LOGIN}", "demo#No such line"], t=self.T - 500)
        steps = self.claude / "stories" / "demo.ready-to-test.md"
        self.assertEqual((ready("--steps", str(steps)).returncode, ready("--minutes", "0").returncode, ready("Login").returncode), (2, 2, 2))
        self.assertEqual(self.lines(), ["building"] * 2, "a wrong call writes nothing")
        steps.write_text("# Steps\n")
        r = ready("--steps", str(steps), "--minutes", "45", "--part", "part 1:\n the sign-in")
        until = capacity.clock(self.T + 45 * 60)
        self.assertEqual((r.returncode, r.stderr, r.stdout), (
            0, "", f"phone, tablet · ready for you until {until}: {self.GUEST} (+1 more) · part: part 1: the sign-in\n"))
        on = [{"queue": "demo", "item": item, "readyAt": self.T} for item in (self.GUEST, self.LOGIN)]
        own = {"purpose": "you", "serves": [*on, {"queue": "demo", "item": "No such line"}], "phase": "ready", "readyAt": self.T,
               "readyUntil": self.T + 45 * 60, "steps": str(steps), "part": "part 1: the sign-in"}
        self.assertEqual((self.says(), self.says("tablet")), (own, own))
        self.assertEqual((self.lines(), [x[4] for x in capacity.read_tests("demo")[1]]), (["ready to test"] * 2, [""] * 2),
                         "no line is added for the one with none")
        data = json.loads((self.claude / "capacity" / "status.json").read_text())
        row = data["resources"][0]
        self.assertEqual({k: row[k] for k in (*own, "until", "why")},
                         {**own, "serves": [{**s, "readyAt": s.get("readyAt"), "result": None} for s in own["serves"]], "until": None, "why": "take"},
                         "the time it waits until is no end of the hold")
        self.assertIn(f"(take) · ready for you until {until}: {self.GUEST} (+1 more) · part: part 1: the sign-in", self.line_of(data))
        event = [e for e in self.log_events() if e["event"] == "ready"][-1]
        self.assertEqual((event["resources"], event["readyAt"] - event["taken"], event["part"]), (["phone", "tablet"], 600, own["part"]))
        # said again: the same sitting, its times stay; only a part, or steps, that are given change
        self.assertEqual(ready("--part", "part 2", "--minutes", "90", at=300).returncode, 0)
        self.assertEqual(self.says(), {**own, "part": "part 2"})
        self.assertEqual((ready(at=400).returncode, self.says()), (0, {**own, "part": "part 2"}))
        self.assertEqual(ready("demo#Settings").stderr, "this session does not serve demo#Settings: `flowkit-capacity take phone,tablet "
                         '--for-test "<queue>#<item>"` adds a test\n')
        self.assertEqual(ready("demo#No such line").returncode, 1)

    def test_testing_is_the_users_start_of_a_test_that_is_ready_and_of_no_other(self):
        app, _ = self.rig()
        other = "e" * 8 + "-1111-1111-1111-" + "1" * 12
        rows = [self.row("demo-rig", self.RIG, app), self.row("side-rig", other, app)]
        self.agents(rows)
        start = lambda test, at=0: self.cli("testing", f"demo#{test}", at=self.T + at)
        r = start(self.GUEST)
        self.assertEqual((r.returncode, r.stderr), (1, f"{self.GUEST} is not ready for you: no session holds a device for it\n"))
        capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.GUEST}"], t=self.T)
        capacity.take(rows, other, {"tablet"}, for_test=[f"demo#{self.LOGIN}"], t=self.T)
        r = start(self.GUEST)
        self.assertEqual((r.returncode, r.stderr), (1, f"{self.GUEST} is not ready for you: phone is held by demo-rig · being "
                                                       f"prepared for you: {self.GUEST}\n"), "still being staged")
        capacity.ready(rows, self.RIG, t=self.T)
        capacity.ready(rows, other, t=self.T)
        r = start(self.GUEST, at=60)
        self.assertEqual((r.returncode, r.stdout), (0, f"phone · you are testing: {self.GUEST}\n"))
        self.assertEqual({k: self.says().get(k) for k in ("phase", "readyAt", "readyUntil")}, {"phase": "testing", "readyAt": self.T, "readyUntil": None})
        self.assertEqual(self.says("tablet")["phase"], "ready", "the other rig's test waits on")
        event = self.log_events()[-1]
        self.assertEqual((event["event"], event["by"], event["resources"], event["t"] - event["readyAt"]), ("testing", "you", ["phone"], 60))
        self.assertEqual((start(self.GUEST, at=90).returncode, len([e for e in self.log_events() if e["event"] == "testing"])), (0, 1), "once")
        self.assertEqual(self.lines(), ["ready to test: build 5"] * 2, "the line stays as it is")
        # ready again while they test: no clock and no new time; a test named again is on the devices anew
        capacity.ready(rows, self.RIG, part="part 2", t=self.T + 100)
        self.assertEqual({k: self.says().get(k) for k in ("phase", "readyAt", "readyUntil", "part")},
                         {"phase": "testing", "readyAt": self.T, "readyUntil": None, "part": "part 2"})
        # the holder's own word needs no test, and no `ready` before it
        capacity.release(rows, other)
        capacity.take(rows, other, {"tablet"}, for_test=[f"demo#{self.LOGIN}"], t=self.T)
        r = self.cli("testing", "--session", other, at=self.T + 200)
        self.assertEqual((r.returncode, r.stdout), (0, f"tablet · you are testing: {self.LOGIN}\n"))
        self.assertEqual((self.says("tablet")["readyAt"], self.says("tablet").get("readyUntil")), (self.T + 200, None))
        self.assertEqual(self.cli("testing", "Login", at=self.T).returncode, 2)

    def test_a_result_stands_on_the_hold_and_the_last_one_ends_the_sitting(self):
        app, _ = self.rig()
        rows = [self.row("demo-rig", self.RIG, app)]
        capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.GUEST}", f"demo#{self.LOGIN}"], t=self.T)
        capacity.ready(rows, self.RIG, steps="/s.md", part="part 1", t=self.T)
        given = lambda test, *args, at=0: self.cli("result", f"demo#{test}", *args, at=self.T + at)
        results = lambda: [(s.get("result"), s.get("readyAt")) for s in self.says()["serves"]]
        r = given(self.GUEST, "failed", "--words", "the total\nis · off\u2028by a cent", at=60)
        self.assertEqual((r.returncode, r.stdout), (0, f"{self.GUEST} · fixing: the total is , off by a cent\n"))
        self.assertEqual(self.lines(), ["ready to test: build 5", "fixing: the total is , off by a cent"])
        self.assertEqual((self.says()["phase"], self.says().get("readyUntil"), results()),
                         ("testing", None, [("failed", self.T), (None, self.T)]), "the first result is a Start")
        # a watch rewrites both lines at the fix's push: whose result is missing is the hold's to say
        for item in (self.GUEST, self.LOGIN):
            capacity.testq_set("demo", item, self.T + 90, state="building")
        # the fixed test is back on the devices: named, it has no result again; the other never left
        self.assertEqual(capacity.ready(rows, self.RIG, [{"queue": "demo", "item": self.GUEST}], t=self.T + 120)[0], 0)
        self.assertEqual((self.says()["phase"], self.says()["readyAt"], results()), ("testing", self.T, [(None, self.T + 120), (None, self.T)]))
        self.assertEqual(self.lines(), ["building", "ready to test"])
        self.assertEqual(given(self.GUEST, "passed", at=150).stdout, f"{self.GUEST} · passed\n")
        r = given(self.LOGIN, "failed", at=180)
        self.assertEqual(r.stdout, f"{self.LOGIN} · fixing · every test on demo-rig's devices has its result\n")
        self.assertEqual(self.says(), {"purpose": "you", "steps": "/s.md", "serves": [
            {"queue": "demo", "item": self.GUEST, "result": "passed"}, {"queue": "demo", "item": self.LOGIN, "result": "failed"}],
            "overAt": self.T + 180})
        self.assertEqual(capacity.phase_of(self.lease()), "preparing", "the failed one will be staged again")
        # a second staging: a new time, and nothing of the one that passed, whatever its line says since
        capacity.testq_set("demo", self.GUEST, self.T + 200, state="ready to test")
        self.assertEqual(capacity.ready(rows, self.RIG, t=self.T + 300)[0], 0)
        self.assertEqual((self.says()["readyAt"], results()), (self.T + 300, [("passed", None), (None, self.T + 300)]))
        self.assertEqual(given(self.LOGIN, "passed", "--words", "at last", at=360).returncode, 0)
        self.assertEqual((self.lines(), capacity.phase_of(self.lease())), (["passed: at last", "ready to test"], None))
        self.assertIn(f" · you passed: {self.GUEST} (+1 more)", self.line_of(capacity.status(rows, t=self.T + 400)))
        r = self.cli("ready", "--session", self.RIG, at=self.T + 400)
        self.assertEqual((r.returncode, r.stderr), (1, f"no test it serves is left to test: {self.GUEST} (passed), {self.LOGIN} (passed); "
                                                       "name one to stage it all the same\n"))
        self.assertEqual(self.cli("ready", f"demo#{self.LOGIN}", "--session", self.RIG, at=self.T + 400).returncode, 0)
        self.assertEqual((self.lines()[0], self.says()["phase"]), ("ready to test", "ready"))
        r = given("Guest chekout", "passed")
        self.assertEqual((r.returncode, r.stderr), (1, "demo.tests.md has no line `Guest chekout`; it has `Guest checkout`\n"))
        self.assertEqual((given("x", "maybe").returncode, self.cli("result", "Login", "passed").returncode), (2, 2))
        self.assertEqual([(e["item"], e["result"], e["by"]) for e in self.log_events() if e["event"] == "result"][:2],
                         [(self.GUEST, "failed", "you"), (self.GUEST, "passed", "you")])
        # a test no hold serves: the line alone
        capacity.release(rows, self.RIG)
        self.assertEqual((given(self.GUEST, "failed").returncode, self.lines()[1]), (0, "fixing"))

    # how long staged devices wait for the user: keep, the ask, the end; what idleness, a close and a death do meanwhile

    OTHER = "e" * 8 + "-1111-1111-1111-" + "1" * 12

    def staging(self, *tests, names=("phone",), at=0, quiet=0, status="idle"):
        """demo-rig's row, its transcript untouched for quiet seconds before `at`; it holds names for tests, staged where there are any."""
        row = self.row("demo-rig", self.RIG, self.tmp / "app", status)
        self.quiet(row, self.T + at - quiet)
        self.assertEqual(capacity.take([row], self.RIG, set(names), for_test=[f"demo#{x}" for x in tests], t=self.T + at)[0], 0)
        if tests:
            self.assertEqual(capacity.ready([row], self.RIG, t=self.T + at)[0], 0)
        return [row]

    def quiet(self, row, at):
        """The session's transcript was last written at `at`."""
        transcript = self.claude / "projects" / "-x" / f"{row['sessionId']}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("{}\n")
        os.utime(transcript, (at, at))

    def typed(self, *answers):
        """capacity's handoff.py with a `send` that answers so, one answer a call, the last for every later one: what it was given."""
        sent, answers = [], list(answers or ("",))
        fake = mock.Mock(send=lambda row, line: sent.append((row["name"], line)) or (None, answers.pop(0) if len(answers) > 1 else answers[0]))
        patch = mock.patch.object(capacity, "handoff", return_value=fake)
        patch.start()
        self.addCleanup(patch.stop)
        return sent

    def notices(self):
        """What a `notice` said, in this process."""
        said = []
        patch = mock.patch.object(capacity, "notice", side_effect=said.append)
        patch.start()
        self.addCleanup(patch.stop)
        return said

    def test_keep_moves_the_end_of_the_wait_and_only_while_it_waits(self):
        self.rig()
        rows = self.staging(self.GUEST, names=("phone", "tablet"))
        self.agents(rows)
        kept = lambda *args, at=0: self.cli("keep", *args, at=self.T + at)
        r = kept(f"demo#{self.GUEST}", at=600)
        self.assertEqual((r.returncode, r.stderr, r.stdout), (0, "", f"tablet · ready for you until {capacity.clock(self.T + 4200)}: {self.GUEST}\n"))
        self.assertEqual({k: v for k, v in self.says("tablet").items() if k not in ("purpose", "serves", "phase")},
                         {"readyAt": self.T, "readyUntil": self.T + 4200, "keptAt": self.T + 600}, "no new staging: its time stays")
        data = json.loads((self.claude / "capacity" / "status.json").read_text())
        self.assertEqual([(x["readyAt"], x["readyUntil"], x["until"]) for x in data["resources"]], [(self.T, self.T + 4200, None)] * 2)
        event = self.log_events()[-1]
        self.assertEqual((event["event"], event["by"], event["minutes"], event["readyUntil"]), ("keep", "you", 60, self.T + 4200))
        self.assertEqual(kept(f"demo#{self.GUEST}", "--minutes", "90", at=700).returncode, 0)
        self.assertEqual(self.says()["readyUntil"], self.T + 700 + 90 * 60)
        # a rig that says `ready` again moves nothing
        self.assertEqual(capacity.ready(rows, self.RIG, minutes=5, t=self.T + 800)[0], 0)
        self.assertEqual(self.says()["readyUntil"], self.T + 700 + 90 * 60)
        self.assertEqual((kept("Login").returncode, kept(f"demo#{self.GUEST}", "--minutes", "0").returncode, kept().returncode), (2, 2, 2))
        r = kept(f"demo#{self.LOGIN}")
        self.assertEqual((r.returncode, r.stderr), (1, f"{self.LOGIN} is not ready for you: no session holds a device for it\n"))
        self.assertEqual(self.cli("testing", f"demo#{self.GUEST}", at=self.T + 900).returncode, 0)
        r = kept(f"demo#{self.GUEST}", at=960)
        self.assertEqual((r.returncode, r.stderr), (1, f"{self.GUEST} is not ready for you: tablet is held by demo-rig · you are testing: {self.GUEST}\n"))
        self.assertNotIn("readyUntil", self.says(), "no clock for one who has started")

    def test_a_press_for_a_test_that_is_not_on_the_devices_moves_no_sitting(self):
        """A test the hold serves and has not staged (added since, or left out of this sitting) is not ready: a Start and a
        `keep` of it are refused, and a result of it is kept and starts nothing."""
        self.rig()
        rows = self.staging(self.GUEST)
        self.agents(rows)
        self.assertEqual(capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.LOGIN}"], t=self.T)[0], 0)
        why = f"{self.LOGIN} is not ready for you: phone is held by demo-rig · ready for you until {capacity.clock(self.T + 3600)}: {self.GUEST}\n"
        for verb in ("testing", "keep"):
            r = self.cli(verb, f"demo#{self.LOGIN}", at=self.T + 60)
            self.assertEqual((r.returncode, r.stderr), (1, why), verb)
        self.assertEqual(self.cli("result", f"demo#{self.LOGIN}", "failed", at=self.T + 90).returncode, 0)
        own = self.says()
        self.assertEqual((own["phase"], own["readyUntil"], own["serves"][1]),
                         ("ready", self.T + 3600, {"queue": "demo", "item": self.LOGIN, "result": "failed"}), "the staged one waits on")
        self.assertEqual(self.cli("testing", f"demo#{self.GUEST}", at=self.T + 120).returncode, 0)
        self.assertEqual(self.says()["phase"], "testing")

    def test_a_rig_keeps_its_devices_half_an_hour_after_the_users_last_result(self):
        """A rig that was quiet all through a test has not heard of the result that ended it: its half hour of idleness
        counts from then, and a new staging counts its own."""
        self.rig()
        rows, M, test = self.staging(self.GUEST), 60, {"queue": "demo", "item": self.GUEST}
        free = lambda at: capacity.status(rows, t=self.T + at) and not self.held()
        self.assertEqual(capacity.testing(rows, {}, test, t=self.T + M)[0], 0)
        self.assertEqual(capacity.result(rows, test, False, "the button is dead", {}, t=self.T + 40 * M)[0], 0)
        self.assertEqual(self.says(), {"purpose": "you", "serves": [{**test, "result": "failed"}], "overAt": self.T + 40 * M})
        self.assertEqual((free(40 * M + 5), free(70 * M), free(70 * M + 1)), (False, False, True))
        self.assertEqual(self.log_events()[-1]["reason"], "idle")
        rows = self.staging(self.GUEST)
        capacity.result(rows, test, True, "", {}, t=self.T + 40 * M)
        self.assertEqual(capacity.ready(rows, self.RIG, [test], t=self.T + 41 * M)[0], 0)
        self.assertNotIn("overAt", self.says(), "a new sitting")

    def test_idleness_frees_no_device_that_waits_for_the_user_or_that_they_test_on(self):
        """An idle holder with an untouched transcript loses its devices after half an hour, as ever; not while its test waits
        for their Start, which that half hour then follows, and never while they test. A close and a death free them all."""
        self.rig()
        said, M = self.notices(), 60
        free = lambda rows, at: capacity.status(rows, t=self.T + at) and not self.held()

        def case(stage):
            shutil.rmtree(self.claude / "capacity", True)
            rows = self.staging(*([self.GUEST] if stage != "none" else []))
            if stage == "preparing":
                capacity.release(rows, self.RIG)
                capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.GUEST}"], t=self.T)
            if stage == "testing":
                capacity.testing(rows, {}, {"queue": "demo", "item": self.GUEST}, t=self.T + 60)
            return rows
        for stage in ("none", "preparing"):
            rows = case(stage)
            self.assertEqual((free(rows, 30 * M), free(rows, 30 * M + 1)), (False, True), stage)
        rows = case("ready")
        self.assertEqual((free(rows, 60 * M - 1), self.says()["phase"]), (False, "ready"))
        self.assertEqual((free(rows, 90 * M), free(rows, 90 * M + 1)), (False, True), "with no pass to end it, half an hour after its end")
        rows = case("testing")
        self.assertFalse(free(rows, 26 * 60 * M), "a day: they test as long as they like")
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "ready", "testing"])
        self.assertEqual(said, [], "nobody went")
        # and its chain counts all that time: `stalled` is a rig that waits for nobody
        self.assertEqual([(c["story"], c["state"]) for c in capacity.chains(rows, self.T + 26 * 60 * M)], [("demo", "running")])
        capacity.release(rows, self.RIG)
        self.assertEqual([(c["story"], c["state"]) for c in capacity.chains(rows, self.T + 26 * 60 * M)], [("demo", "stalled")])
        # the holder's close, and its death, free what it holds, whatever is on it
        for stage in ("ready", "testing"):
            case(stage)
            self.assertTrue(free([], 5 * M), stage)
            rows = case(stage)
            with mock.patch.object(capacity, "stories", return_value=({}, {self.RIG})):
                self.assertTrue(free(rows, 5 * M), stage)

    def test_the_minute_pass_looks_at_a_test_of_the_users_with_no_stop_line_at_all(self):
        """Nothing else looks at such a hold: a rig that died, or an hour that ended, would stand until somebody ran a command."""
        self.rig()
        cfg, pending = capacity.load_config(), lambda: capacity.idle_pending(capacity.load_config())
        self.assertEqual(cfg["stops"], {})
        rows = self.staging(self.GUEST)
        self.agents(rows)
        phases = [(capacity.phase_of(self.lease()), pending())]
        for verb in (("testing", f"demo#{self.GUEST}"), ("result", f"demo#{self.GUEST}", "failed"), ("ready", f"demo#{self.GUEST}", "--session", self.RIG),
                     ("result", f"demo#{self.GUEST}", "passed")):
            self.assertEqual(self.cli(*verb, at=self.T + 60).returncode, 0, verb)
            phases.append((capacity.phase_of(self.lease()), pending()))
        self.assertEqual(phases, [("ready", True), ("testing", True), ("preparing", True), ("ready", True), (None, False)])
        for words in ((), ("none",)):  # nobody's test: as before
            capacity.release(rows, self.RIG)
            capacity.take(rows, self.RIG, {"phone"}, for_test=words, t=self.T)
            self.assertFalse(pending(), words)
        capacity.release(rows, self.RIG)
        rows = self.staging(self.LOGIN, at=600)
        self.agents([])  # the rig died
        self.assertEqual((self.cli("idle", at=self.T + 700).returncode, self.held()), (0, {}))
        self.assertEqual([r["phase"] for r in json.loads((self.claude / "capacity" / "status.json").read_text())["resources"]], [None, None])

    def test_the_user_is_asked_once_and_a_start_stops_the_clock(self):
        """Asked 15 minutes before the end, once a staging, whatever is kept since; a Start before the ask or after it ends both."""
        self.rig()
        sent, M = self.typed(), 60
        asked = lambda: (self.says().get("askedAt"), json.loads((self.claude / "capacity" / "status.json").read_text())["resources"][0]["askedAt"])
        start = lambda at: capacity.testing(rows, {}, {"queue": "demo", "item": self.GUEST}, t=self.T + at)[0]
        rows = self.staging(self.GUEST)
        capacity.idle(rows, self.T + 45 * M - 1)
        self.assertEqual(asked(), (None, None))
        for minute in (45, 46):
            capacity.idle(rows, self.T + minute * M)
            self.assertEqual(asked(), (self.T + 45 * M,) * 2, "once: its time stays")
        self.assertEqual(capacity.keep(rows, {}, {"queue": "demo", "item": self.GUEST}, t=self.T + 50 * M)[0], 0)
        for minute in (50, 95, 109):
            capacity.idle(rows, self.T + minute * M)
            self.assertEqual(asked(), (self.T + 45 * M, None), "answered, and not asked of this staging again")
        self.assertEqual((start(109 * M + 59), asked()), (0, (None, None)))
        for minute in (110, 1000):
            capacity.idle(rows, self.T + minute * M)
        self.assertEqual((self.says()["phase"], self.says()["readyAt"], sent), ("testing", self.T, []), "they started: nothing ends")
        self.assertEqual([e["event"] for e in self.log_events()], ["take", "ready", "ask", "keep", "testing"])
        # a Start before the ask: neither comes
        capacity.release(rows, self.RIG)
        rows = self.staging(self.GUEST, at=0)
        self.assertEqual(start(44 * M), 0)
        for minute in (45, 60, 61):
            capacity.idle(rows, self.T + minute * M)
        self.assertEqual((self.says()["phase"], asked(), sent), ("testing", (None, None), []))
        # a short wait is asked about in its last quarter; one kept before the ask, before its new end
        for minutes, kept, due in ((20, None, 15), (200, None, 185), (60, 30, 75)):
            capacity.release(rows, self.RIG)
            rows = self.staging(self.GUEST)
            capacity.release(rows, self.RIG)
            capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.GUEST}"], t=self.T)
            capacity.ready(rows, self.RIG, minutes=minutes, t=self.T)
            if kept:
                capacity.keep(rows, {}, {"queue": "demo", "item": self.GUEST}, t=self.T + kept * M)
            capacity.idle(rows, self.T + due * M - 1)
            self.assertEqual(asked()[0], None, minutes)
            capacity.idle(rows, self.T + due * M)
            self.assertEqual(asked()[0], self.T + due * M, minutes)

    def test_with_no_start_the_wait_ends_and_the_rig_is_told_until_the_line_lands(self):
        self.rig()
        M, hm = 60, lambda minute: capacity.clock(self.T + minute * 60)
        sent = self.typed("draft", "draft", "dialog", "")
        rows = self.staging(self.GUEST, self.LOGIN, names=("phone", "tablet"))
        self.assertEqual(capacity.idle(rows, self.T + 60 * M - 1), [])
        self.assertEqual(self.says()["phase"], "ready")
        # the end: no test is on the devices any more, whether or not the line lands
        self.assertEqual(capacity.idle(rows, self.T + 60 * M), ["demo-rig: not told that nobody started (draft)"])
        own = {"purpose": "you", "serves": [{"queue": "demo", "item": x} for x in (self.GUEST, self.LOGIN)],
               "unheard": {"since": self.T, "at": self.T + 60 * M, "why": "draft"}}
        self.assertEqual((self.says(), self.says("tablet")), (own, own))
        row = json.loads((self.claude / "capacity" / "status.json").read_text())["resources"][0]
        self.assertEqual({k: row[k] for k in ("phase", "readyAt", "readyUntil", "askedAt", "until")},
                         {"phase": "preparing", "readyAt": None, "readyUntil": None, "askedAt": None, "until": None})
        self.assertEqual(self.lines(), ["ready to test: build 5"] * 2, "the lines say what is built, as before")
        r = capacity.testing(rows, {}, {"queue": "demo", "item": self.GUEST}, t=self.T + 60 * M + 5)
        self.assertEqual(r[0], 1, "a press that comes after it")
        self.assertEqual(capacity.idle(rows, self.T + 61 * M), ["demo-rig: not told that nobody started (draft)"])
        self.assertEqual(capacity.idle(rows, self.T + 62 * M), ["demo-rig: not told that nobody started (dialog)"])
        self.assertEqual(capacity.idle(rows, self.T + 63 * M), ["demo-rig: told that nobody started"])
        self.assertEqual(capacity.idle(rows, self.T + 64 * M), [], "once it landed, no more")
        line = capacity.UNHEARD.format(since=hm(0))
        self.assertTrue(line.startswith(f"flowkit: no word from the user since {hm(0)}. "), line)
        self.assertEqual(sent, [("demo-rig", line)] * 4)
        self.assertEqual([(e["event"], e.get("since"), e.get("why")) for e in self.log_events()[3:]], [
            ("ask", None, None), ("no-start", self.T, None), ("told", self.T, "draft"), ("told", self.T, "dialog"), ("told", self.T, None)],
            "a refusal once for each reason")
        # idle since it said ready: its half hour counts from the end, so it can take down what it staged
        self.assertEqual((capacity.status(rows, t=self.T + 90 * M) and self.held(), capacity.status(rows, t=self.T + 90 * M + 1) and self.held()),
                         ({"phone": self.RIG, "tablet": self.RIG}, {}))
        # with a keep, since then; a rig that stages again before the line lands is told nothing
        sent.clear()
        rows = self.staging(self.GUEST)
        capacity.keep(rows, {}, {"queue": "demo", "item": self.GUEST}, t=self.T + 40 * M)
        capacity.idle(rows, self.T + 100 * M)
        self.assertEqual(sent, [("demo-rig", capacity.UNHEARD.format(since=hm(40)))])
        capacity.release(rows, self.RIG)
        rows, sent = self.staging(self.GUEST), self.typed("draft")
        capacity.idle(rows, self.T + 60 * M)
        self.assertEqual(capacity.ready(rows, self.RIG, t=self.T + 61 * M)[0], 0)
        self.assertEqual((self.says()["phase"], self.says()["readyAt"], "unheard" in self.says()), ("ready", self.T + 61 * M, False))
        capacity.idle(rows, self.T + 62 * M)
        self.assertEqual(len(sent), 1)
        # `claude agents` unknown: the clock runs on, and the line waits for the pass that knows the session
        capacity.idle(None, self.T + 121 * M)
        self.assertEqual((self.says()["unheard"], len(sent)), ({"since": self.T + 61 * M, "at": self.T + 121 * M}, 1))
        capacity.idle(rows, self.T + 122 * M)
        self.assertEqual(len(sent), 2)

    def test_the_line_goes_into_the_rigs_own_prompt_box(self):
        """Through the pass itself, handoff.py and a tmux of the test's own: refused while a draft stands in the box, typed
        once it is free, a turn that runs or not."""
        self.rig()
        rows = self.staging(self.GUEST, status="busy")
        self.agents(rows)
        keys, screen = self.tmp / "keys", self.tmp / "screen"
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in\nlist-panes) echo '4242 %7 0';;\ncapture-pane) cat {screen};;\n"
                        f"send-keys) printf '%s\\n' \"$@\" >> {keys};;\nesac\n")
        stub.chmod(0o755)
        screen.write_text("│ > half typed\n")
        r = self.cli("idle", at=self.T + 3600)
        self.assertEqual((r.returncode, r.stdout, r.stderr, keys.exists()), (0, "demo-rig: not told that nobody started (draft)\n", "", False))
        screen.write_text("✳ Waiting… (esc to interrupt)\n│ > \n  esc to interrupt\n")
        r = self.cli("idle", at=self.T + 3660)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "demo-rig: told that nobody started\n", ""))
        self.assertIn(capacity.UNHEARD.format(since=capacity.clock(self.T)), keys.read_text().splitlines())

    def test_a_rig_that_went_with_a_test_on_its_devices_is_said_once(self):
        """The test and the session, however many devices and tests; nothing of a hold with nothing on it."""
        self.rig()
        said, close = self.notices(), lambda: mock.patch.object(capacity, "stories", return_value=({}, {self.RIG}))
        self.staging(self.GUEST, self.LOGIN, names=("phone", "tablet"))
        capacity.status([], t=self.T + 60)
        self.assertEqual((said, self.held()), ([f"{self.GUEST} (+1 more) is not on the phones any more: demo-rig ended"], {}))
        capacity.status([], t=self.T + 120)
        self.assertEqual(len(said), 1)
        self.assertEqual([(e["event"], e["resource"], e["phase"]) for e in self.log_events()[-2:]],
                         [("reclaim", "phone", "ready"), ("reclaim", "tablet", "ready")])
        said.clear()
        rows = self.staging(self.GUEST, self.LOGIN)
        capacity.result(rows, {"queue": "demo", "item": self.GUEST}, True, "", {}, t=self.T + 60)
        with close():
            capacity.status(rows, t=self.T + 90)
        self.assertEqual(said, [f"{self.LOGIN} is not on the phones any more: demo-rig closed"], "the one they had not finished")
        said.clear()
        capacity.testq_set("demo", self.GUEST, self.T, state="ready to test")
        rows = self.staging(self.GUEST)
        capacity.result(rows, {"queue": "demo", "item": self.GUEST}, False, "", {}, t=self.T + 60)
        capacity.status([], t=self.T + 90)  # every test had its result
        rows = self.staging(self.GUEST)
        self.typed()
        capacity.idle(rows, self.T + 3600)
        capacity.status([], t=self.T + 3700)  # its wait was over
        rows = self.staging(self.GUEST)
        capacity.release(rows, self.RIG, t=self.T + 60)  # it gave them back
        for words in ([], ["none"], [f"demo#{self.GUEST}"]):  # never staged
            capacity.take(rows, self.RIG, {"phone"}, for_test=words, t=self.T)
            capacity.status([], t=self.T + 90)
        self.assertEqual((said, self.held()), ([], {}))
        # the words: a long item is cut, so that what became of it is read
        long = "Settings, " * 20 + "end"
        capacity.testq_set("demo", long, self.T, state="building")
        self.staging(long)
        capacity.status([], t=self.T + 60)
        self.assertRegex(said[0], r"^Settings, .{60,70}… is not on the phones any more: demo-rig ended$")

    def test_a_test_that_goes_on_in_the_chains_next_slice_is_not_said(self):
        """Launched at once or queued, with one device or all; said where the next slice does not serve the test."""
        app, _ = self.rig()
        self.conf.write_text(self.conf.read_text().replace("slots = 1", "slots = 9"))
        said, me = self.notices(), {"sessionId": self.RIG, "name": "demo-rig", "cwd": str(app)}

        def closes(*header, needs="phone", busy=False):
            shutil.rmtree(self.claude / "capacity", True)
            said.clear()
            rows = self.staging(self.GUEST, names=("phone",) if busy else ("phone", "tablet"))
            if busy:  # another session has a device the next slice needs: it is queued, and the closer gives back all it holds
                rows.append(self.row("side-s1", self.OTHER, app))
                self.assertEqual(capacity.take(rows, self.OTHER, {"tablet"}, t=self.T)[0], 0)
            with contextlib.redirect_stderr(io.StringIO()):
                code, _ = capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-s2",
                                        self.prompt("\n".join([f"Needs: {needs}", *header])), [], me, t=self.T + 60)
            at_the_gate = list(said)
            with mock.patch.object(capacity, "stories", return_value=({}, {self.RIG})):  # the close is recorded
                capacity.status(rows, t=self.T + 90)
            return code, at_the_gate, said
        gone = [f"{self.GUEST} is not on the phones any more: demo-rig closed"]
        self.assertEqual(closes(), (0, [], []), "a silent brief goes on with the closer's test; the tablet goes free")
        self.assertEqual(closes(f"For-test: demo#{self.GUEST}"), (0, [], []))
        self.assertEqual(closes(needs="phone, tablet", busy=True), (capacity.QUEUED, [], []), "queued: it has the test")
        self.assertEqual(closes("For-test: none", needs="phone, tablet"), (0, gone, gone), "once, at the gate that took them over")
        self.assertEqual(closes(f"For-test: demo#{self.LOGIN}", needs="phone, tablet", busy=True), (capacity.QUEUED, gone, gone))
        self.assertEqual(closes(needs="none"), (0, [], gone), "it takes nothing over: said once the close frees them")

    def test_a_notice_is_given_by_a_process_of_its_own_once_the_lock_is_free(self):
        self.rig()
        self.staging(self.GUEST)
        self.agents([])
        self.assertEqual(self.cli("status", at=self.T + 60).returncode, 0)
        told, deadline = self.tmp / "told", time.time() + 60
        while not (told.exists() and told.read_text()):
            self.assertLess(time.time(), deadline, "the notice of a rig that died")
            time.sleep(0.05)
        self.assertEqual(told.read_text(), f"{self.GUEST} is not on the phones any more: demo-rig ended\n")
        free = []
        self.staging(self.GUEST)
        with mock.patch.object(capacity, "notice", side_effect=lambda text: free.append(self.lock_free())):
            capacity.status([], t=self.T + 60)
        self.assertEqual(free, [True])

    def test_a_rig_waits_until_the_user_is_back_in_every_place_that_replays_the_queue_and_nobody_waits_for_it(self):
        app, brief = self.rig(f"For-test: demo#{self.LOGIN}")
        self.conf.write_text(self.conf.read_text().replace("slots = 1", "slots = 4").replace("resource tablet", "stop phone = true\nresource tablet"))
        t, launched, me = float(int(time.time())), [], {}
        own = self.prompt("Needs: phone\nKind: test\nFor-test: none")
        names = lambda: [e["name"] for e in capacity.entries()]
        away = self.claude / "away"
        away.write_text(time.strftime("%Y-%m-%d %H:%M", time.localtime(t + 240)) + "\nby: night\n")  # set, in effect in four minutes
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            for more in ({}, {"watch": "app!7"}, {"over_cap": True}):  # a watch's launch and one over the cap too
                self.assertEqual(capacity.gate([], "4242", app, "demo", "demo-rig", brief, ["rig"], me, dry=True, t=t, **more),
                                 (0, "QUEUED #1 · held back until you are back (dry run: nothing queued)"))
            self.assertEqual(capacity.gate([], "4242", app, "demo", "demo-rig", brief, ["rig"], me, t=t),
                             (capacity.QUEUED, "QUEUED #1 · id=1 · held back until you are back"))
            self.assertEqual(self.log_events()[-1]["eta"], None)
            (entry,) = capacity.entries()
            self.assertEqual((entry["held"], entry["retry"]), ("away", t + capacity.DAY), "a drain of before 0.53.0 knows `retry` alone")
            code, msg = capacity.gate([], "4242", app, "demo", "demo-rig", brief, ["rig"], me, t=t)
            self.assertEqual((code, msg), (capacity.ALREADY, "already queued as id=1 (#1, held back until you are back): "
                                                             "flowkit-capacity start 1 launches it first then"))
            # started first by hand it waits all the same, and a chain's own check passes it, at the gate as from the queue
            self.assertEqual(capacity.start([], "1", me, t=t), (capacity.QUEUED, "id=1 demo-rig is held back until you are back; it starts first then "
                                                                               "(`flowkit-away back` says you are)"))
            self.assertEqual(capacity.entries()[0]["retry"], t + capacity.DAY)
            pid = self.sleeper()
            self.assertEqual(capacity.gate([], str(pid), app, "side", "side-s1", own, [], me, t=t), (0, "new chain"), "the phone is free for it")
            self.assertEqual(capacity.gate([], "4243", app, "late", "late-s1", own, ["late"], me, t=t)[0], capacity.QUEUED)
            data = capacity.status([], t=t)
            self.assertEqual([(q["name"], q["group"], q["held"], q["held_until"], q["eta"] is None) for q in data["queue"]],
                             [("demo-rig", "first", "away", None, True), ("late-s1", "queue", None, None, False)])
            self.assertRegex(capacity.status_lines(data)[-2], r"^queue first #1 demo-rig \(demo\) · id=1 · held back until you are back · needs phone, tablet"
                                                              rf" · for you: {capacity.re.escape(self.LOGIN)} · queued \d\d:\d\d by user$")
            self.assertEqual((capacity.drain([], t=t + 1), capacity.idle([], t=t + 1)), ([], []))
            capacity.launched([], pid, t=t + 2)  # the phone is free again
            self.assertEqual(([e["name"] for e in capacity.drain([], t=t + 3)], names()), (["late-s1"], ["demo-rig"]))
            # nor does it keep a free phone up through the night
            capacity.launched([], next(e["flight"]["pid"] for e in capacity.entries(True)), "late-s1", t=t + 4)
            self.assertEqual(capacity.idle([], t=t + 5), [])
            self.assertEqual(capacity.idle([], t=t + 5 + 21 * 60), [f"phone: stopped, free since {capacity.clock(t + 5)}"])
            away.unlink()
            (self.claude / "awake").write_text("out\n")  # out, reachable from a phone: the devices are at home
            self.assertEqual((capacity.drain([], t=t + 1300), capacity.status([], t=t)["queue"][0]["held"]), ([], "away"))
            (self.claude / "awake").unlink()
            (row,) = capacity.status([], t=t + 1300)["queue"]
            self.assertEqual((row["held"], row["why"], row["eta"]), (None, "waits for its turn", t + 1300))
            self.assertEqual([e["name"] for e in capacity.drain([], t=t + 1300)], ["demo-rig"])
            self.assertNotIn("held", capacity.entries(True)[0])
        self.assertEqual(launched, ["late-s1", "demo-rig"])

    def test_a_launch_queued_before_the_user_left_is_marked_by_the_next_drain_and_their_press_since_an_outing_counts(self):
        app, brief = self.rig(f"For-test: demo#{self.LOGIN}")
        self.conf.write_text(self.conf.read_text().replace("slots = 1", "slots = 4"))
        t, login = float(int(time.time())), {"queue": "demo", "item": self.LOGIN}
        rows = [self.row("own-s1", self.RIG, app)]
        self.assertEqual(capacity.take(rows, self.RIG, {"phone"}, t=t)[0], 0)
        self.assertEqual(capacity.gate(rows, "4242", app, "demo", "demo-rig", brief, ["rig"], {}, t=t)[0], capacity.QUEUED)
        self.assertIn("waits for phone", capacity.prepare(rows, login, {}, t=t + 5)[1])
        self.assertNotIn("held", capacity.entries()[0])
        capacity.release(rows, self.RIG, t=t + 6)
        flag = self.claude / "awake"
        flag.write_text("out\n")
        os.utime(flag, (t + 10, t + 10))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual((capacity.drain([], t=t + 20), capacity.entries()[0]["held"]), ([], "away"))
            session = {"sessionId": self.RIG, "name": "demo-coord"}
            self.assertEqual(capacity.prepare([], login, session, t=t + 30)[0], capacity.QUEUED, "a session's press is no sign that the user is there")
            code, msg = capacity.prepare([], login, {}, t=t + 40)
            self.assertEqual((code, msg.split(" · ")[0]), (0, "started id=1 demo-rig"), "pressed at the computer, once more: the user is back")
            self.assertEqual(capacity.entries(True)[0]["pressed"]["at"], t + 5, "with the place of the first press")

    def test_a_closers_devices_go_past_a_rig_that_is_held_back_to_the_chains_next_slice(self):
        app, brief = self.rig(f"For-test: demo#{self.LOGIN}")
        rows = [self.row("demo-rig", self.RIG, app)]
        self.assertEqual(capacity.take(rows, self.RIG, {"phone"})[0], 0)
        (self.claude / "awake").write_text("out\n")
        self.assertEqual(capacity.gate(rows, "4242", app, "other", "other-rig", brief, [], {})[0], capacity.QUEUED)
        self.assertEqual(capacity.start(rows, "other-rig", {})[0], capacity.QUEUED)  # put first: a hand-over would wait for it
        closer = {"sessionId": self.RIG, "name": "demo-rig", "cwd": str(app)}
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), app, "demo", "demo-s2", self.prompt("Needs: phone"), [], closer), (0, "continuation"))
        self.assertEqual(self.lease()["name"], "demo-s2")
        # a next slice whose brief says no test goes on with its closer's, and is not held back
        self.assertEqual(capacity.take(rows, self.RIG, {"tablet"}, for_test=[f"demo#{self.LOGIN}"])[0], 0)
        self.assertEqual(capacity.gate(rows, "4244", app, "demo", "demo-s4", self.prompt("Needs: tablet"), [], closer, dry=True),
                         (0, "continuation, takes tablet"))
        self.assertRegex(capacity.gate(rows, "4244", app, "demo", "demo-s4", self.prompt("Needs: tablet, phone"), [], closer, dry=True)[1],
                         r"^QUEUED #2, ~\d\d:\d\d · busy: phone is held by demo-s2 ", "and where it waits for another reason it has its hour")
        # nor one that takes over what is staged for the user: they may be testing on it
        same = self.prompt(f"Needs: tablet\nFor-test: demo#{self.LOGIN}")
        self.assertIn("held back", capacity.gate(rows, "4244", app, "demo", "demo-s4", same, [], closer, dry=True)[1])
        self.assertEqual(capacity.ready(rows, self.RIG)[0], 0)
        self.assertEqual(capacity.gate(rows, "4244", app, "demo", "demo-s4", same, [], closer, dry=True), (0, "continuation, takes tablet"))
        # its own next slice that ends with the user on another test waits too, and gives the devices back
        code, msg = capacity.gate(rows, "4243", app, "demo", "demo-s3", self.prompt(f"Needs: tablet\nFor-test: demo#{self.GUEST}"), [], closer)
        self.assertEqual((code, msg), (capacity.QUEUED, "QUEUED #2 · id=2 · held back until you are back"))

    def test_a_test_put_off_holds_its_rig_back_until_then(self):
        app, brief = self.rig(f"For-test: demo#{self.LOGIN}", f"For-test: demo#{self.GUEST}", stage="building")
        self.conf.write_text(self.conf.read_text().replace("slots = 1", "slots = 4"))
        t = float(int(time.time()))
        ahead = lambda minutes: time.strftime("%Y-%m-%d %H:%M", time.localtime(t + minutes * 60))
        until = capacity.until_arg(ahead(90), t)
        guest = {"queue": "demo", "item": self.GUEST}
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-rig", brief, ["rig"], {}, t=t)[0], capacity.QUEUED)
        out = self.cli("defer", f"demo#{self.GUEST}", "--until", ahead(90))
        self.assertEqual((out.returncode, out.stdout), (0, f"{self.GUEST} is put off until {capacity.when(until)} · id=1 demo-rig is held back "
                                                           f"until {capacity.when(until)}: its test is put off\n"), out.stderr)
        data = capacity.status([], t=t)
        (row,) = data["queue"]
        self.assertEqual((row["held"], row["held_until"], row["eta"]), ("snoozed", until, until), "one of its tests is enough: one sitting")
        self.assertIn(f"held back until {capacity.when(until)}: its test is put off", capacity.status_lines(data)[-1])
        self.assertEqual(capacity.drain([], t=until - 1), [])
        self.assertEqual(capacity.held_back(capacity.entries(), until), {}, "over by itself")
        capacity.testq_set("demo", self.GUEST, t, state="passed")
        self.assertEqual(capacity.held_back(capacity.entries(), t), {}, "a test that passed holds nothing back")
        capacity.testq_set("demo", self.GUEST, t, state="fixing")
        # a second word on it is the one that counts, and --undo ends it, whereupon the rig may go
        self.assertEqual(self.cli("defer", f"demo#{self.GUEST}", "--until", ahead(120)).returncode, 0)
        self.assertEqual(capacity.status([], t=t)["queue"][0]["held_until"], capacity.until_arg(ahead(120), t))
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(capacity.main(["defer", f"demo#{self.GUEST}", "--undo"]), 0)
        self.addCleanup(setattr, capacity, "_SEEN", None)
        self.assertRegex(said.getvalue(), rf"^{self.GUEST} is put off no longer · id=1 demo-rig waits for its turn\nlaunched #1 demo-rig \(flowkit-spawn pid \d+\)\n$")
        self.assertEqual(capacity.deferred(t), [])
        for args, code, words in ((("--undo",), 1, f"{self.GUEST} is not put off"), (("--until", ahead(-5)), 2, "takes a time to come"),
                                  (("--until", "noon"), 2, "takes a time to come")):
            out = self.cli("defer", f"demo#{self.GUEST}", *args)
            self.assertEqual((out.returncode, out.stdout), (code, ""), args)
            self.assertIn(words, out.stderr)
        out = self.cli("defer", "demo#Guest chekout", "--until", ahead(90))
        self.assertEqual((out.returncode, out.stderr), (1, "demo.tests.md has no line `Guest chekout`; it has `Guest checkout`\n"))
        self.assertEqual(self.cli("defer", self.GUEST, "--until", ahead(90)).returncode, 2, "no queue named")
        noon = datetime(2026, 11, 3, 12, 0).timestamp()
        self.assertEqual([capacity.until_arg(word, noon) for word in ("12:00", "13:30", "2026-11-04 09:00", "2026-11-03 11:59")],
                         [datetime(2026, 11, 4, 12, 0).timestamp(), datetime(2026, 11, 3, 13, 30).timestamp(), datetime(2026, 11, 4, 9, 0).timestamp(), None])

    def test_prepare_puts_the_rig_of_a_test_next_in_the_order_of_the_presses_and_undo_takes_a_press_back(self):
        app, brief = self.rig(f"For-test: demo#{self.LOGIN}")
        self.conf.write_text(self.conf.read_text().replace("weight test = 1", "weight test = 1\ncap test = 1"))
        t = float(int(time.time()))
        login, guest = ({"queue": "demo", "item": item} for item in (self.LOGIN, self.GUEST))
        rows = [self.row("own-s1", self.RIG, app)]
        self.agents(rows)
        self.story("own", "> launched own-s1\n")
        self.assertEqual(capacity.take(rows, self.RIG, {"phone"}, t=t)[0], 0)
        for name, header in (("old-s1", "Needs: phone\nKind: test"), ("guest-rig", f"Needs: phone\nKind: test\nFor-test: demo#{self.GUEST}"),
                             ("login-rig", f"Needs: phone\nKind: test\nFor-test: demo#{self.LOGIN}")):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(capacity.gate(rows, "4242", app, name, name, self.prompt(header), [name], {}, t=t)[0], capacity.QUEUED)
        order = lambda: [e["name"] for e in capacity.in_line(capacity.entries(), capacity.load_config(), t)]
        entry = lambda name: next(e for e in capacity.entries() if e["name"] == name)
        before = entry("login-rig")
        self.assertEqual(order(), ["old-s1", "guest-rig", "login-rig"])
        code, msg = capacity.prepare(rows, login, {}, t=t + 10)
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"^id=3 login-rig waits for phone, held by own-s1 since \d\d:\d\d: starts first when it frees$")
        self.assertEqual(capacity.prepare(rows, guest, {}, t=t + 20)[0], capacity.QUEUED)
        self.assertEqual(capacity.start(rows, "old-s1", {}, t=t + 30)[0], capacity.QUEUED)
        self.assertEqual(order(), ["login-rig", "guest-rig", "old-s1"], "the presses as they came, then what start put first")
        self.assertEqual(capacity.prepare(rows, login, {}, t=t + 40)[0], capacity.QUEUED)
        self.assertEqual([(q["name"], q["pressed"], q["group"]) for q in capacity.status(rows, t=t + 40)["queue"]],
                         [("old-s1", None, "first"), ("guest-rig", t + 20, "first"), ("login-rig", t + 10, "first")], "a second press keeps the place")
        self.assertEqual(self.log_events()[-1]["event"], "prepare")
        self.assertEqual([line.split(" · ")[0] for line in capacity.status_lines(capacity.status(rows, t=t + 40))[-3:]],
                         ["queue first #1 login-rig (login-rig)", "queue first #2 guest-rig (guest-rig)", "queue first #3 old-s1 (old-s1)"])
        # a press ends what put the test off, and its undo brings that back with the place it had
        self.assertEqual(capacity.unprepare(rows, login, {}, t=t + 50), (0, "id=3 login-rig waits as it did before"))
        self.assertEqual({**entry("login-rig"), "first": None}, {**before, "first": None}, "over_cap and all")
        self.assertEqual(capacity.unprepare(rows, login, {}, t=t + 50), (1, f"nothing to take back: Prepare was not pressed for {self.LOGIN}"))
        capacity.defer(rows, login, t + 7200, {}, t=t + 60)
        off = capacity.deferred(t)
        self.assertEqual((capacity.prepare(rows, login, {}, t=t + 70)[0], capacity.deferred(t)), (capacity.QUEUED, []))
        self.assertEqual((capacity.unprepare(rows, login, {}, t=t + 80)[0], capacity.deferred(t)), (0, off))
        # but not over a word on the test since the press: put off anew, that stands; ended, none comes back
        self.assertEqual(capacity.prepare(rows, login, {}, t=t + 81)[0], capacity.QUEUED)
        capacity.defer(rows, login, t + 9000, {}, t=t + 82)
        newer = capacity.deferred(t)
        self.assertEqual((capacity.unprepare(rows, login, {}, t=t + 83)[0], capacity.deferred(t)), (0, newer))
        self.assertEqual((capacity.prepare(rows, login, {}, t=t + 84)[0], capacity.deferred(t)), (capacity.QUEUED, []))
        self.assertEqual(capacity.defer(rows, login, None, {}, t=t + 85)[0], 0)
        self.assertEqual((capacity.unprepare(rows, login, {}, t=t + 86)[0], capacity.deferred(t)), (0, []))
        self.assertEqual(order(), ["guest-rig", "old-s1", "login-rig"])
        # the phone frees: over a full machine and past the kind's cap, the press goes first
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            capacity.release(rows, self.RIG, t=t + 90)
            code, msg = capacity.prepare(rows, guest, {}, t=t + 100)
            self.assertEqual(code, 0)
            self.assertRegex(msg, r"^started id=2 guest-rig( over the cap)? · slots \d/1 · flowkit-spawn pid \d+$")
        # on its way it is a hold's: pressed again it says so, and there is nothing left to take back
        self.assertRegex(capacity.prepare(rows, guest, {}, t=t + 110)[1], r"^id=2 guest-rig launching since \d\d:\d\d, flowkit-spawn pid \d+ \(alive\)$")
        self.assertEqual(capacity.unprepare(rows, guest, {}, t=t + 110),
                         (1, f"{self.GUEST}: its rig has started: phone is held by guest-rig · being prepared for you: {self.GUEST}"))

    def test_a_press_that_waited_for_another_sees_the_rig_that_one_started_and_leaves_its_devices(self):
        app, _ = self.rig()
        rows, guest = [self.row("demo-rig", self.RIG, app)], {"queue": "demo", "item": self.GUEST}
        self.agents([])
        self.addCleanup(setattr, capacity, "_SEEN", None)
        real, waited = capacity.fcntl.flock, []

        def flock(fd, how):
            if how == capacity.fcntl.LOCK_EX and not waited:  # the wait for the press before this one, which starts the rig meanwhile
                waited.append(how)
                self.agents(rows)
                self.assertEqual(capacity.take(rows, self.RIG, {"phone"}, for_test=[f"demo#{self.GUEST}"])[0], 0)
            return real(fd, how)
        with mock.patch.object(capacity.fcntl, "flock", side_effect=flock):
            self.assertEqual(capacity.prepare([], guest, {}), (0, f"phone is held by demo-rig · being prepared for you: {self.GUEST}"))
        self.assertEqual((len(waited), self.held()), (1, {"phone": self.RIG}))

    def test_prepare_answers_with_the_hold_that_serves_the_test_and_with_no_rig_at_all(self):
        app, _ = self.rig()
        rows = [self.row("demo-rig", self.RIG, app)]
        out = self.cli("prepare", f"demo#{self.GUEST}")
        self.assertEqual((out.returncode, out.stdout, out.stderr), (capacity.NO_RIG, "", f"no rig is queued or saved for {self.GUEST}\n"))
        self.assertEqual(self.cli("take", "phone", "--session", self.RIG, "--for-test", f"demo#{self.GUEST}").returncode, 0)
        later = ("--until", time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 7200)))
        self.assertEqual(self.cli("defer", f"demo#{self.GUEST}", *later).returncode, 0)
        out = self.cli("prepare", f"demo#{self.GUEST}")
        self.assertEqual((out.returncode, out.stdout), (0, f"phone is held by demo-rig · being prepared for you: {self.GUEST}\n"))
        self.assertEqual(capacity.deferred(time.time()), [], "the press ends what put the test off, where a session has the devices too")
        # it failed there: the session has it still, but a launch that serves it goes first
        self.assertEqual(self.cli("result", f"demo#{self.GUEST}", "failed").returncode, 0)
        self.assertEqual(self.cli("defer", f"demo#{self.GUEST}", *later).returncode, 0)
        self.assertEqual((self.cli("prepare", f"demo#{self.GUEST}").returncode, capacity.deferred(time.time())), (0, []))
        with contextlib.redirect_stderr(io.StringIO()):
            capacity.gate(None, "4242", app, "fix", "fix-rig", self.prompt(f"Needs: phone\nFor-test: demo#{self.GUEST}"), [], {})
        self.assertRegex(self.cli("prepare", f"demo#{self.GUEST}").stdout, r"^id=1 fix-rig waits for phone, held by demo-rig ")
        self.assertEqual(self.cli("drop", "1").returncode, 0)
        # the hour is over and its session was told to give them back: nobody brings the test
        phone = self.claude / "capacity" / "resources" / "phone.json"
        phone.write_text(json.dumps({**json.loads(phone.read_text()), "unheard": {"since": time.time(), "at": time.time()}}))
        out = self.cli("prepare", f"demo#{self.GUEST}")
        self.assertEqual((out.returncode, out.stderr), (capacity.NO_RIG, f"no rig is queued or saved for {self.GUEST}: phone is held by demo-rig"
                                                                         f" · being prepared for you: {self.GUEST}\n"))
        self.assertEqual((self.cli("result", f"demo#{self.GUEST}", "passed").returncode, self.cli("prepare", f"demo#{self.GUEST}").returncode),
                         (0, capacity.NO_RIG), "it passed there")
        out = self.cli("prepare", "demo#Guest chekout")
        self.assertEqual((out.returncode, out.stderr), (1, "demo.tests.md has no line `Guest chekout`; it has `Guest checkout`\n"))
        self.assertEqual(self.cli("prepare", self.GUEST).returncode, 2)
        self.assertEqual(self.cli("prepare", f"demo#{self.GUEST}", "--undo").returncode, 1)

    def test_the_drain_moves_a_served_line_that_waits_for_its_launch_and_no_other(self):
        """`For-test:` ties a line to a launch as `testq set --launch` does: `queued` turns running; a ready one stays ready."""
        app, brief = self.rig(f"For-test: demo#{self.GUEST}", f"For-test: demo#{self.LOGIN}", "Left: 0")
        capacity.testq_set("demo", self.GUEST, self.T, state="queued, wave 2, needs phone")
        capacity.testq_set("demo", "Settings", self.T, state="building")
        self.assertEqual(self.cli("testq", "demo", "set", self.LOGIN, "--launch", "demo-rig").returncode, 0)
        self.assertEqual(capacity.gate(None, "4242", app, "demo", "demo-rig", brief, ["rig"], {}, t=self.T)[0], capacity.QUEUED)
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual(len(capacity.drain([], t=self.T + 60)), 1)
        self.assertEqual([(x[3], x[4]) for x in capacity.read_tests("demo")[1]], [
            ("ready to test: build 5", "14:30"), ("running", capacity.clock(self.T + 60 + 50 * 60)), ("building", "")])
        self.assertEqual(capacity.ties(), {}, "the tie is spent")

    def test_limit_runs_a_repo_slots_fewer_for_a_while(self):
        app, lib = self.devices(), self.repo("lib")
        self.conf.write_text(self.conf.read_text() + f"[{lib}]\nslots = 1\n")
        t = time.time()
        self.assertEqual(self.cli("limit", str(app), "-1", "--hours", "2", at=t).stdout.strip(),
                         f"repo {app}: 2 slots until {time.strftime('%H:%M', time.localtime(t + 7200))}")
        self.cli("limit", str(lib), "-1", at=t)
        cfg = capacity.load_config()
        self.assertEqual((cfg["repos"][str(app)]["slots"], cfg["repos"][str(lib)]["slots"]), (2, 1), "never under one")
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_NOW": str(t + 7300)}):
            self.assertNotIn("slots", capacity.load_config()["repos"][str(app)], "run out")
        self.cli("limit", str(lib), "0", at=t)
        self.assertEqual(capacity.load_config()["repos"][str(lib)]["slots"], 1)
        self.assertEqual([(e["event"], e["delta"]) for e in self.log_events()], [("limit", -1), ("limit", -1), ("limit", 0)])

    def weighted(self, slots=8):
        """Slots counted by weight: light 1, implementation 2, test 4, an unmarked session an
        implementation; app declares the devices, and holding one makes a chain a test."""
        app = self.repo("app")
        self.conf.write_text(f"slots = {slots}\nweight light = 1\nweight implementation = 2\nweight test = 4\n"
                             f"unmarked = implementation\n[{app}]\nresource simulator = a device check\n"
                             "resource emulator = a device check\nkind simulator = test\nkind emulator = test\n")
        return app

    def launch(self, rows, story, header="", tree=None):
        """A new chain `<story>-s1` through the gate and, when it passes, on to its live session
        (a row added to rows): the gate's answer."""
        tree = tree or self.repo(story)
        name, pid = f"{story}-s1", str(self.sleeper())
        answer = capacity.gate(rows, pid, tree, story, name, self.prompt(header) if header else "", [story], {})
        if answer[0] == 0:
            self.story(story, f"> launched {name}\n")
            rows.append(self.row(name, f"{len(rows):08x}-3333-3333-3333-333333333333", tree, pid=os.getpid()))
            self.agents(rows)
            capacity.launched(rows, pid, name)
        return answer

    def used(self, rows):
        return capacity.slots(capacity.load_config(), capacity.chains(rows))["used"]

    def test_weight_lines_the_unmarked_kind_and_what_a_resource_implies(self):
        app = self.weighted()
        cfg = capacity.load_config(self.conf)
        self.assertEqual((cfg["slots"], cfg["weights"], cfg["unmarked"]),
                         (8, {"light": 1, "implementation": 2, "test": 4}, "implementation"))
        self.assertEqual(capacity.repo_section(cfg, app)["kinds"], {"simulator": "test", "emulator": "test"})
        self.assertEqual(capacity.implied(cfg, {"simulator", "backend"}), ["test"])
        self.assertEqual([capacity.weigh(cfg, *a) for a in (("light",), ("implementation",), ("",), ("typo",),
                                                            ("light", {"simulator"}), ("test", {"emulator"}))],
                         [("light", 1), ("implementation", 2), ("implementation", 2), ("implementation", 2),
                          ("test", 4), ("test", 4)])
        # no weight line: as before, every chain counts 1 whatever its kind and whatever it holds
        self.conf.write_text(f"slots = 5\n[{app}]\nresource simulator = s\n")
        cfg = capacity.load_config(self.conf)
        self.assertEqual((cfg["slots"], cfg["weights"], cfg["unmarked"]), (5, {}, ""))
        self.assertEqual([capacity.weigh(cfg, k, n) for k, n in (("", ()), ("test", {"simulator"}))], [("", 1), ("", 1)])
        # a bad line is skipped with one stderr line each, and the rest of the file stands
        self.conf.write_text("weight Light = 1\nweight heavy = lots\nweight odd = -1\nkind simulator = light\n"
                             f"unmarked = review\n[{app}]\nweight test = 4\nunmarked = light\nkind simulator = test\n"
                             "kind emulator = LIGHT\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = capacity.load_config(self.conf)
        self.assertEqual((cfg["weights"], cfg["unmarked"], cfg["repos"][str(app)]["kinds"]),
                         ({"light": 1}, "", {"emulator": "light"}))
        self.assertEqual(len(err.getvalue().splitlines()), 7, err.getvalue())
        self.assertEqual([capacity.weigh(cfg, k) for k in ("", "typo")], [("", 1), ("", 1)],
                         "with no unmarked line an unmarked session counts 1")

    def test_the_prompt_headers_kind(self):
        self.assertEqual(capacity.prompt_kind(self.prompt("Repo: /r   Session: s2\nKind: Implementation\nLeft: 2")),
                         "implementation")
        self.assertEqual(capacity.prompt_kind(self.prompt("Repo: /r\nModel: opus   Kind: test   Left: 0")), "test")
        self.assertEqual(capacity.prompt_kind(self.prompt("Repo: /r\nNeeds: none")), "")
        body = self.tmp / "body.md"
        body.write_text("Repo: /r\n\nKind: test\n")
        self.assertEqual(capacity.prompt_kind(body), "", "the body is not the header")
        self.assertEqual(capacity.prompt_kind(self.tmp / "missing.md"), "")

    def test_the_gate_sums_the_chains_weights(self):
        self.weighted()
        rows = []
        for story, header in (("a", "Kind: implementation"), ("b", "Kind: implementation\nLeft: 1"), ("c", "Kind: light"),
                              ("d", "")):  # d is unmarked: an implementation
            self.assertEqual(self.launch(rows, story, header), (0, "new chain"), story)
        self.assertEqual([(c["story"], c["kind"], c["weight"]) for c in capacity.chains(rows)],
                         [("a", "implementation", 2), ("b", "implementation", 2), ("c", "light", 1),
                          ("d", "implementation", 2)])
        data = capacity.status(rows)
        self.assertEqual((data["used"], data["slots"], [c["weight"] for c in data["chains"]]), (7, 8, [2, 2, 1, 2]))
        lines = capacity.status_lines(data)
        self.assertEqual(lines[0], "slots 7/8")
        self.assertTrue(lines[1].endswith(" · a-s1 (busy) · implementation 2"), lines[1])
        code, msg = self.launch(rows, "e", "Kind: implementation")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r" · id=1 · slots 7/8, implementation needs 2$")
        self.assertEqual(self.launch(rows, "f", "Kind: light"), (0, "new chain"), "it fits: it passes e, which waits for room")
        self.assertEqual([e["work"] for e in capacity.entries()], ["implementation"])
        self.assertEqual([(e["name"], e["work"]) for e in self.log_events() if e["event"] in ("launch", "queue")],
                         [("a-s1", "implementation"), ("b-s1", "implementation"), ("c-s1", "light"), ("d-s1", ""),
                          ("e-s1", "implementation"), ("f-s1", "light")])
        self.assertEqual(self.log_events()[0]["kind"], "new chain", "the launch line's own `kind` is what it was")
        # a kind with no weight line counts as unmarked, with one stderr line
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, msg = capacity.gate(rows, "4242", self.repo("g"), "g", "g-s1", self.prompt("Kind: reveiw"), [], {}, dry=True)
        self.assertIn(" · slots 8/8, implementation needs 2 (dry run", msg)
        self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
        self.assertIn("Kind: reveiw has no weight line", err.getvalue())

    def four_chains(self, rows):
        """weighted(): a, b and d implementations, c a light one: 7 of 8 slots."""
        for story, header in (("a", "Kind: implementation"), ("b", "Kind: implementation"), ("c", "Kind: light"),
                              ("d", "Kind: implementation")):
            self.assertEqual(self.launch(rows, story, header), (0, "new chain"), story)

    def test_a_launch_that_fits_passes_one_that_waits_for_slots(self):
        """A light launch starts while a heavier one waits for room: inside the slots, never over them."""
        self.weighted()
        rows = []
        self.four_chains(rows)
        self.assertRegex(self.launch(rows, "e", "Kind: implementation")[1], r" · id=1 · slots 7/8, implementation needs 2$")
        self.assertEqual(self.launch(rows, "f", "Kind: light"), (0, "new chain"))
        code, msg = self.launch(rows, "g", "Kind: light")
        self.assertRegex(msg, r"^QUEUED #2, ~\d\d:\d\d · id=2 · slots 8/8, light needs 1$", "the slots are full: it waits")
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            self.assertEqual(capacity.drain(rows), [], "nothing starts over the slots")
            del rows[2]  # c's light chain has ended: room for g, not for e
            capacity.drain(rows)
        self.assertEqual(launched, ["g-s1"])
        self.assertEqual(self.queue(), [("e-s1", "slots 7/8, implementation needs 2")])

    def test_a_launch_that_waited_the_limit_for_slots_is_passed_by_nobody(self):
        self.weighted()
        self.conf.write_text("wait_minutes = 30\n" + self.conf.read_text())
        self.assertEqual(capacity.load_config()["wait_minutes"], 30)
        rows = []
        self.four_chains(rows)
        t = time.time()
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo("e"), "e", "e-s1", self.prompt("Kind: implementation"),
                                       ["e"], {}, t=t)[0], capacity.QUEUED)
        light = self.prompt("Kind: light")
        self.assertEqual(capacity.gate(rows, "4242", self.repo("f"), "f", "f-s1", light, ["f"], {}, dry=True, t=t + 29 * 60),
                         (0, "new chain"), "short of the limit it passes e")
        later = t + 30 * 60
        code, msg = capacity.gate(rows, str(self.sleeper()), self.repo("g"), "g", "g-s1", light, ["g"], {}, t=later)
        self.assertEqual((code, self.queue()[1]), (capacity.QUEUED, ("g-s1", "behind the queue")),
                         "e has waited 30 minutes for slots: nobody passes it")
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            self.assertEqual(capacity.drain(rows, t=later), [], "g would fit, and waits behind e")
            del rows[0]  # a has ended: room for e, then for g beside it
            capacity.drain(rows, t=later)
        self.assertEqual(launched, ["e-s1", "g-s1"])

    def test_the_drain_lets_a_launch_take_what_one_that_waits_for_slots_needs(self):
        """A launch that waits for slots wants none of its needs until it has room; one that has room
        and waits for a resource still holds back a later launch for every need it names (141)."""
        self.weighted()
        self.conf.write_text("wait_minutes = 30\n" + self.conf.read_text() + "resource port = a dev server\nresource db = a database\n")
        rows = []
        self.four_chains(rows)
        self.assertEqual(capacity.take(rows, rows[0]["sessionId"], {"port"})[0], 0)
        self.assertRegex(self.launch(rows, "e", "Kind: implementation\nNeeds: port, db")[1], r" · id=1 · slots 7/8, implementation needs 2$")
        self.assertEqual(self.launch(rows, "f", "Kind: light\nNeeds: port")[0], capacity.QUEUED)
        self.assertTrue(self.queue()[1][1].startswith("busy: port is held by a-s1"), self.queue())
        capacity.release(rows, rows[0]["sessionId"], {"port"})
        b = {"sessionId": rows[1]["sessionId"], "name": rows[1]["name"], "cwd": rows[1]["cwd"]}
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            capacity.drain(rows)
            self.assertEqual(launched, ["f-s1"], "e waits for room and wants no port meanwhile: f fits and takes it")
            del rows[2]  # c's light chain has ended: room for a light launch
            self.assertEqual(self.launch(rows, "g", "Kind: light\nNeeds: port, db")[0], capacity.QUEUED)
            self.assertEqual(self.launch(rows, "h", "Kind: light\nNeeds: db")[0], capacity.QUEUED)
            self.assertEqual(capacity.gate(rows, str(self.sleeper()), b["cwd"], "b", "b-s2", self.prompt("Kind: implementation\nNeeds: db"),
                                           [], b)[0], capacity.QUEUED)
            capacity.drain(rows)
            self.assertEqual(launched, ["f-s1"], "g has room and waits for the port f holds: h and b's next slice wait for the db g wants")
            capacity.drain(rows, t=time.time() + 30 * 60)
        self.assertEqual(launched, ["f-s1", "b-s2"],
                         "e has waited the limit for slots: g and h wait behind it for a slot, and none of the three wants the db")
        self.assertEqual([n for n, _ in self.queue()], ["e-s1", "g-s1", "h-s1"])
        self.assertEqual(sorted(self.held()), ["db", "port"])

    def test_the_gate_lets_a_launch_take_what_one_that_waits_for_slots_needs(self):
        """Past the wait limit too: such a launch holds back every later one that needs a slot, and
        wants none of its needs (two next slices once waited hours behind such a claim)."""
        self.weighted()
        self.conf.write_text("wait_minutes = 30\n" + self.conf.read_text() +
                             "resource port = a dev server\nresource db = a database\nresource cache = a cache\n")
        rows = []
        self.four_chains(rows)
        self.assertRegex(self.launch(rows, "e", "Kind: implementation\nNeeds: port, db")[1], r" · id=1 · slots 7/8, implementation needs 2$")
        self.assertEqual(self.launch(rows, "f", "Kind: light\nNeeds: port"), (0, "new chain"), "e waits for slots: it wants no port")
        a, b = ({"sessionId": r["sessionId"], "name": r["name"], "cwd": r["cwd"]} for r in rows[:2])
        later = time.time() + 30 * 60
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), a["cwd"], "a", "a-s2", self.prompt("Kind: implementation\nNeeds: db"),
                                       [], a, t=later), (0, "continuation"),
                         "e has waited the limit for slots and still wants no db: a's next slice takes it")
        del rows[2]  # c's light chain has ended: room for a light launch
        self.assertEqual(self.launch(rows, "g", "Kind: light\nNeeds: port, cache")[0], capacity.QUEUED)
        code, msg = capacity.gate(rows, str(self.sleeper()), b["cwd"], "b", "b-s2", self.prompt("Kind: implementation\nNeeds: cache"),
                                  [], b)
        self.assertEqual((code, self.queue()[2]), (capacity.QUEUED, ("b-s2", "cache wanted by an earlier launch")),
                         "g has room and waits for the port f holds: it wants the cache as well")
        self.assertEqual(sorted(self.held()), ["db", "port"])

    def test_the_gate_lets_a_launch_take_what_one_behind_a_slot_waiter_past_the_limit_needs(self):
        """As the drain: behind a launch that has waited the limit for slots, a later one that needs a
        slot has no room and wants nothing, unless the first is in its retry wait, which the drain skips."""
        self.weighted()
        self.conf.write_text("wait_minutes = 30\n" + self.conf.read_text() + "resource port = a dev server\nresource db = a database\n")
        rows = []
        self.four_chains(rows)
        a, b = ({"sessionId": r["sessionId"], "name": r["name"], "cwd": r["cwd"]} for r in rows[:2])
        self.assertEqual(capacity.take(rows, a["sessionId"], {"port"})[0], 0)
        self.assertRegex(self.launch(rows, "e1", "Kind: implementation")[1], r" · id=1 · slots 7/8, implementation needs 2$")
        self.assertEqual(self.launch(rows, "e2", "Kind: light\nNeeds: port, db")[0], capacity.QUEUED)
        self.assertRegex(self.queue()[1][1], r"^busy: port", "e2 has room and waits for the port a holds")
        later = time.time() + 31 * 60
        slice_ = self.prompt("Kind: implementation\nNeeds: db")
        path = capacity.state_dir() / "queue" / f"{capacity.entries()[0]['id']}.json"
        entry = json.loads(path.read_text())
        capacity.write_json(path, {**entry, "retry": later + capacity.RETRY})
        code, msg = capacity.gate(rows, str(self.sleeper()), b["cwd"], "b", "b-s2", slice_, [], b, dry=True, t=later)
        self.assertRegex(msg, r"^QUEUED #3, .* · db wanted by an earlier launch \(dry run",
                         "e1 is in its retry wait, which the drain skips: e2 has room and wants the db, as the drain holds it")
        capacity.write_json(path, entry)
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), b["cwd"], "b", "b-s2", slice_, [], b, t=later),
                         (0, "continuation"), "e1 has waited the limit for slots, so e2 has no room either and wants no db")
        self.assertEqual(sorted(self.held()), ["db", "port"])

    def test_the_forecast_lets_a_launch_take_what_one_that_waits_for_slots_needs(self):
        f1, a, b, x = (self.repo(n) for n in ("f1", "a", "b", "x"))
        cfg = {**capacity.DEFAULTS, "slots": 4, "weights": {"light": 1, "implementation": 2, "test": 4}, "repos": {}}
        log = [{"t": self.T - 10 * self.M, "event": "launch", "name": "f1-s1", "story": "f1", "tree": str(f1), "left": 0}]

        def starts(found, first, second):  # in minutes from now
            waiting = [{"id": 1, "tree": str(a), "left": 0, **first}, {"id": 2, "tree": str(b), "left": 0, "queued": self.T, **second}]
            out = capacity.forecast(cfg, found, waiting, [], self.T, log)
            return [round((out[("queue", n)]["start"] - self.T) / self.M) for n in (1, 2)]
        f1_runs = [{**self.running(f1), "weight": 2}]  # until 40 minutes on
        self.assertEqual(starts(f1_runs, {"needs": ["port"], "work": "test", "queued": self.T - 20 * self.M},
                                {"needs": ["port"], "work": "light"}), [50, 0],
                         "the test waits for slots and wants no port: the light one takes it now")
        self.assertEqual(starts(f1_runs, {"needs": ["port"], "work": "test", "queued": self.T - 120 * self.M},
                                {"needs": ["port"], "work": "light", "continuation": True}), [50, 0],
                         "past the wait limit too, for a next slice that needs no slot")
        self.conf.write_text(f"[{x}]\nresource port = a dev server\nresource db = a database\n")
        sid = "e" * 8 + "-2222-2222-2222-" + "2" * 12
        self.assertEqual(capacity.take([self.row("x", sid, x)], sid, {"port"}, t=self.T)[0], 0)
        self.assertEqual(starts([self.running(x, sid)], {"needs": ["port", "db"], "work": "light", "queued": self.T},
                                {"needs": ["db"], "work": "light"}), [50, 100],
                         "the first has room and waits for the port x holds: the second waits behind it for the db")

    def test_the_forecast_lets_a_launch_that_fits_pass_until_the_wait_limit(self):
        f1, a, b = (self.repo(n) for n in ("f1", "a", "b"))
        cfg = {**capacity.DEFAULTS, "slots": 4, "weights": {"light": 1, "implementation": 2, "test": 4}, "repos": {}}
        log = [{"t": self.T - 10 * self.M, "event": "launch", "name": "f1-s1", "story": "f1", "tree": str(f1), "left": 0}]

        def starts(queued):  # a test queued at `queued`, then a light launch queued now, beside f1's implementation
            waiting = [{"id": 1, "tree": str(a), "needs": [], "left": 0, "work": "test", "queued": queued},
                       {"id": 2, "tree": str(b), "needs": [], "left": 0, "work": "light", "queued": self.T}]
            out = capacity.forecast(cfg, [{**self.running(f1), "weight": 2}], waiting, [], self.T, log)
            return [round((out[("queue", n)]["start"] - self.T) / self.M) for n in (1, 2)]
        self.assertEqual(starts(self.T - 20 * self.M), [50, 0], "the light one starts beside f1; the test alone, once it ends")
        self.assertEqual(starts(self.T - 120 * self.M), [40, 90], "the test has waited the limit: the light one waits for it")

    def test_a_queued_launch_counts_as_its_prompt_says_when_its_turn_comes(self):
        """A brief queued with no `Kind:` line stayed unmarked whatever was written into it later."""
        self.conf.write_text("slots = 3\nweight review = 1\nweight implementation = 2\nunmarked = implementation\n")
        rows, err = [], io.StringIO()
        self.assertEqual(self.launch(rows, "a", "Kind: implementation"), (0, "new chain"))
        brief = self.prompt("Repo: /r   Left: 0")
        with contextlib.redirect_stderr(err):
            code, msg = capacity.gate(rows, str(self.sleeper()), self.repo("b"), "b", "b-s1", brief, ["b"], {})
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r" · id=1 · slots 2/3, implementation needs 2$")
        self.assertEqual(err.getvalue(), f"capacity: {brief} has no Kind: line in its header: counted as unmarked\n")
        self.assertEqual(capacity.entries()[0]["work"], "")
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            self.assertEqual(capacity.drain(rows), [], "unmarked is an implementation: no room for 2 more")
            Path(brief).write_text("Repo: /r   Left: 0\nKind: review\n\nToday: the slice.\n")
            capacity.drain(rows)
            self.assertEqual(launched, ["b-s1"], "a review fits")
            self.assertEqual([(e["event"], e["work"]) for e in self.log_events()][-1], ("dequeue", "review"))
            self.assertEqual([(c["story"], c["kind"], c["weight"]) for c in capacity.chains(rows)],
                             [("a", "implementation", 2), ("b", "review", 1)])
            # a brief that is gone when its turn comes: the kind the gate read
            gone = self.prompt("Kind: review")
            self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo("c"), "c", "c-s1", gone, ["c"], {})[0],
                             capacity.QUEUED)
            Path(gone).unlink()
            rows.clear()
            self.agents(rows)
            capacity.drain(rows)
        self.assertEqual(launched, ["b-s1", "c-s1"])
        self.assertEqual([(e["event"], e["work"]) for e in self.log_events()][-1], ("dequeue", "review"))

    def test_sessions_sharing_a_tree_count_once_at_the_largest_weight(self):
        self.weighted()
        rows = []
        self.launch(rows, "a", "Kind: light")
        tree, pid = rows[0]["cwd"], str(self.sleeper())
        self.assertEqual(capacity.gate(rows, pid, tree, "a", "a-review", self.prompt("Kind: implementation"), [], {}),
                         (0, "new chain"))
        self.assertEqual(self.used(rows), 1, "a marker in a tree that is counted adds nothing")
        self.story("a", "> launched a-s1\n> launched a-review\n")
        rows.append(self.row("a-review", "f" * 8 + "-3333-3333-3333-" + "3" * 12, tree, pid=os.getpid()))
        self.agents(rows)
        capacity.launched(rows, pid, "a-review")
        (chain,) = capacity.chains(rows)
        self.assertEqual((len(chain["sessions"]), chain["kind"], chain["weight"]), (2, "implementation", 2))

    def test_holding_a_device_counts_as_the_kind_it_implies(self):
        self.weighted()
        rows = []
        self.launch(rows, "a", "Kind: light")
        self.assertEqual(self.used(rows), 1)
        self.assertEqual(capacity.take(rows, rows[0]["sessionId"], {"simulator"})[0], 0)
        (chain,) = capacity.chains(rows)
        self.assertEqual((chain["kind"], chain["weight"]), ("test", 4), "whatever its Kind: line says")
        # a launch that needs a device counts as a test at the gate, before it holds it
        self.assertEqual(self.launch(rows, "b", "Kind: light\nNeeds: emulator"), (0, "new chain"))
        self.assertEqual((self.held()["emulator"], self.used(rows)), (rows[1]["sessionId"], 8))
        code, msg = capacity.gate(rows, "4242", self.repo("c"), "c", "c-s1", self.prompt("Kind: light"), [], {}, dry=True)
        self.assertIn(" · slots 8/8, light needs 1 (dry run", msg)
        code, msg = capacity.gate(rows, "4242", self.repo("d"), "d", "d-s1", self.prompt("Kind: light\nNeeds: simulator"),
                                  [], {}, dry=True)
        self.assertIn(" · slots 8/8, test needs 4 (dry run", msg)
        capacity.release(rows, rows[0]["sessionId"])
        self.assertEqual(self.used(rows), 5, "the device given back, the chain is light again")

    def test_the_users_hold_on_a_device_counts_its_weight_once(self):
        self.weighted()
        t = time.time()
        capacity.hold([], {"simulator", "emulator"}, 30, t=t)
        found = capacity.chains([], t)
        self.assertEqual([(c["state"], c["kind"], c["weight"], c["until"], c["sessions"]) for c in found],
                         [("hold", "test", 4, t + 1800, [])])
        self.assertEqual(capacity.status_lines(capacity.status([], t))[:2], [
            "slots 4/8", f"chain yours · test hold until {time.strftime('%H:%M', time.localtime(t + 1800))} · test 4"])
        rows = []
        self.assertEqual(self.launch(rows, "a", "Kind: implementation"), (0, "new chain"))
        self.assertEqual(self.launch(rows, "b", "Kind: implementation"), (0, "new chain"))
        code, msg = self.launch(rows, "c", "Kind: implementation")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"slots 8/8, implementation needs 2$")
        self.assertEqual(capacity.entries()[0]["eta"], t + 1800, "the forecast gives the weight back when the hold runs out")
        self.assertEqual([c["state"] for c in capacity.chains(rows, t + 1801)], ["running", "running"])
        # a hold on a resource that implies no kind counts nothing, as before
        self.conf.write_text(self.conf.read_text().replace("kind simulator = test\nkind emulator = test\n", ""))
        self.assertEqual([c["state"] for c in capacity.chains(rows, t)], ["running", "running"])

    def logged(self, event):
        return [e["chains"] for e in self.log_events() if e["event"] == event]

    def test_a_queue_and_an_over_cap_line_name_the_chains_counted_then(self):
        app, rows, sid = self.full_machine()
        self.assertEqual(capacity.take(rows, sid, {"emulator"})[0], 0)
        other = {"name": "other-s1", "state": "busy", "holds": ["emulator"], "kind": "", "weight": 1}
        pid = str(self.sleeper())
        self.assertEqual(capacity.gate(rows, pid, app, "demo", "demo-s1", self.prompt("Needs: simulator"), [], {},
                                       over_cap=True), (0, "new chain"))
        self.assertEqual(self.logged("over-cap"), [[other]])
        rows[0]["status"] = "idle"
        self.assertEqual(capacity.gate(rows, "4243", self.repo("lib"), "side", "side-s1", "", [], {})[0], capacity.QUEUED)
        self.assertEqual(self.logged("queue"), [[
            {"name": "demo", "state": "launching", "holds": ["simulator"], "kind": "", "weight": 1},
            {**other, "state": "idle"}]], "a launch in flight by its story, with what it took")
        self.assertEqual(capacity.gate(None, "4244", self.repo("x"), "x", "x-s1", "", [], {})[0], capacity.QUEUED)
        self.assertEqual(self.logged("queue")[1], None, "nothing was counted: claude agents did not answer")
        capacity.gate(rows, "4245", self.repo("y"), "y", "y-s1", "", [], {}, dry=True)
        self.assertEqual(len(self.logged("queue")), 2, "a dry run logs nothing")

    def test_the_chains_on_a_queue_line_carry_kind_and_weight(self):
        self.weighted()
        t = time.time()
        rows = []
        self.launch(rows, "a", "Kind: implementation")
        self.launch(rows, "b", "Kind: light\nNeeds: simulator")
        rows[1]["status"] = "idle"
        self.story("a", "> launched a-s1\n> launched a-review\n")
        rows.append(self.row("a-review", "9" * 8 + "-4444-4444-4444-" + "4" * 12, self.tmp / "a", "idle", os.getpid()))
        capacity.hold(rows, {"emulator"}, 30, t=t)
        code, msg = self.launch(rows, "c", "Kind: implementation")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"slots 10/8, implementation needs 2$")
        self.assertEqual(self.logged("queue"), [[
            {"name": "a-s1, a-review", "state": "busy", "holds": [], "kind": "implementation", "weight": 2},
            {"name": "b-s1", "state": "idle", "holds": ["simulator"], "kind": "test", "weight": 4},
            {"name": "yours", "state": "hold", "holds": ["emulator"], "kind": "test", "weight": 4}]])

    def test_a_hold_placed_from_a_storys_session_is_one_test_with_its_chain(self):
        """A rig hands its device test over: it gives the devices back and holds them for you. Its
        chain and your hold counted 4 each for one test."""
        self.weighted()
        self.conf.write_text(self.conf.read_text() + "resource backend = the local stack\nresource port = a dev server\n")
        t = time.time()
        hm = lambda s: time.strftime("%H:%M", time.localtime(s))  # noqa: E731
        rows = []
        self.assertEqual(self.launch(rows, "s", "Kind: test"), (0, "new chain"))
        self.assertEqual(capacity.take(rows, rows[0]["sessionId"], {"backend"})[0], 0)
        capacity.hold(rows, {"simulator", "emulator"}, 60, t=t)  # from a shell: no story
        self.assertEqual(self.used(rows), 8, "as before: the rig's 4 and your hold's 4")
        capacity.hold(rows, {"port"}, 60, t=t, story="s")
        self.assertEqual(self.used(rows), 8, "a story on a resource that implies no kind links nothing")
        capacity.release(rows, capacity.ME, t=t)
        self.assertEqual(capacity.hold(rows, {"simulator", "emulator"}, 60, t=t, story="s"),
                         (0, f"held emulator, simulator for you until {hm(t + 3600)}"))
        self.assertEqual(self.used(rows), 4)
        self.assertEqual(capacity.status_lines(capacity.status(rows, t))[:3], [
            "slots 4/8", f"chain s · running · {self.tmp / 's'} · s-s1 (busy) · counted with your test hold",
            f"chain yours · test hold until {hm(t + 3600)} · test 4 · with s"])
        capacity.hold(rows, {"simulator", "emulator"}, 60, t=t + 600)  # renewed from a shell: it keeps its story
        self.assertEqual(self.used(rows), 4)
        self.assertEqual([(e["resource"], e.get("story")) for e in self.log_events() if e["event"] == "hold"], [
            ("emulator", None), ("simulator", None), ("port", "s"), ("emulator", "s"), ("simulator", "s"),
            ("emulator", "s"), ("simulator", "s")])
        self.assertEqual([self.launch(rows, story, "Kind: implementation")[0] for story in ("a", "b", "c")],
                         [0, 0, capacity.QUEUED], "the room the second 4 took")
        self.assertEqual(self.logged("queue"), [[
            {"name": "a-s1", "state": "busy", "holds": [], "kind": "implementation", "weight": 2},
            {"name": "b-s1", "state": "busy", "holds": [], "kind": "implementation", "weight": 2},
            {"name": "s-s1", "state": "busy", "holds": ["backend"], "kind": "test", "weight": 0, "with": "yours"},
            {"name": "yours", "state": "hold", "holds": ["emulator", "simulator"], "kind": "test", "weight": 4,
             "with": "s"}]])
        # the hold run out, the rig counts on its own; the rig gone, the hold of its story counts nothing
        self.assertEqual([(c["story"], c["weight"], c.get("with")) for c in capacity.chains(rows, t + 4201)],
                         [("a", 2, None), ("b", 2, None), ("s", 4, None)])
        self.assertEqual([(c["story"], c["weight"], c.get("with")) for c in capacity.chains(rows[1:], t)],
                         [("a", 2, None), ("b", 2, None), ("", 0, "s")])

    def test_a_hold_of_another_story_joins_no_chain_and_counts_nothing_without_its_own(self):
        """A test of another story is none of these chains': only the story the hold records shares it,
        and while that story has no counted chain the hold counts nothing."""
        self.weighted()
        rows = []
        self.launch(rows, "a", "Kind: implementation")
        self.launch(rows, "b", "Kind: light\nNeeds: simulator")
        capacity.hold(rows, {"emulator"}, 30, story="x")  # x's rig has closed
        self.assertEqual(self.launch(rows, "c", "Kind: implementation"), (0, "new chain"))
        self.assertEqual([(c["story"], c["weight"], c.get("with")) for c in capacity.chains(rows)],
                         [("a", 2, None), ("b", 4, None), ("c", 2, None), ("", 0, "x")])

    def test_the_forecast_counts_a_hold_with_its_chain_until_the_later_end(self):
        self.weighted(slots=4)
        rows = []
        self.launch(rows, "s", "Kind: test")  # its slice is planned to end 50 minutes after its start
        (start,) = [e["t"] for e in self.log_events() if e["event"] == "launch"]
        t, cfg = start + 60, capacity.load_config()
        item = [{"name": "x", "tree": str(self.repo("x")), "slices": 1, "needs": set(), "kind": "light"}]
        for minutes, ready in ((60, t + 3600), (30, start + 3000)):  # the hold runs out after the slice ends; before
            capacity.release(rows, capacity.ME, t=t)
            capacity.hold(rows, {"simulator"}, minutes, t=t, story="s")
            found = capacity.chains(rows, t)
            self.assertEqual([c["weight"] for c in found], [0, 4])
            self.assertEqual(capacity.forecast(cfg, found, [], item, t)[("item", 0)]["start"], ready, minutes)

    def test_a_hold_records_the_story_of_the_chain_its_session_counts_in(self):
        app = self.weighted()
        rig, coord = ("a" * 8 + "-7777-7777-7777-" + "7" * 12, "b" * 8 + "-7777-7777-7777-" + "7" * 12)
        self.story("s", "> launched s-rig\n> launched s-coord\n")
        self.agents([self.row("s-rig", rig, app), self.row("s-coord", coord, app, pid=4243)])
        (self.claude / "sessions").mkdir()
        for pid, sid, name in (("777", rig, "s-rig"), ("778", coord, "s-coord")):
            (self.claude / "sessions" / f"{pid}.json").write_text(json.dumps({"sessionId": sid, "name": name, "cwd": str(app)}))
        t = time.time()
        hm = lambda s: time.strftime("%H:%M", time.localtime(s))  # noqa: E731

        def hold(pid, *names, at):
            with mock.patch.dict(os.environ, {"CLAUDE_PID": pid}):
                r = self.cli("hold", *names, "--for", "me", at=at)
            self.assertEqual(r.returncode, 0, r.stderr)
        hold("777", "simulator", at=t)
        hold("778", "simulator", "emulator", at=t + 60)  # a coordinator: a renewal keeps the story, a new lease has none
        hold("779", "emulator", at=t + 120)  # your shell: no session
        self.assertEqual([(e["resource"], e.get("story")) for e in self.log_events() if e["event"] == "hold"],
                         [("simulator", "s"), ("emulator", None), ("simulator", "s"), ("emulator", None)])
        self.assertEqual(self.cli("status", at=t + 180).stdout.splitlines()[:3], [
            "slots 4/8", f"chain s · running · {app} · s-rig (busy) · counted with your test hold",
            f"chain yours · test hold until {hm(t + 3720)} · test 4 · with s"])

    def test_a_hold_and_its_chain_count_the_heavier_weight_and_a_stalled_chain_joins_nothing(self):
        self.weighted()
        self.conf.write_text(self.conf.read_text() + "resource pad = a tablet\nkind pad = light\n")
        t = time.time()
        rows = []
        self.launch(rows, "s", "Kind: test")
        capacity.hold(rows, {"pad"}, 300, t=t, story="s")  # a light hold beside a test chain
        self.assertEqual([(c["state"], c["kind"], c["weight"], c.get("with")) for c in capacity.chains(rows, t)],
                         [("running", "test", 0, "yours"), ("hold", "test", 4, "s")])
        rows[0]["status"] = "idle"  # three hours with no close: stalled, it counts nothing and joins nothing
        self.assertEqual([(c["state"], c["kind"], c["weight"], c.get("with")) for c in capacity.chains(rows, t + 3 * 3600)],
                         [("stalled", "test", 4, None), ("hold", "light", 0, "s")], "nor does the hold of its story")

    def test_a_launch_heavier_than_the_budget_starts_on_an_empty_machine(self):
        self.weighted(slots=3)
        rows = []
        self.assertEqual(self.launch(rows, "l", "Kind: light"), (0, "new chain"))
        code, msg = self.launch(rows, "t", "Kind: test")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"slots 1/3, test needs 4$")
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual(capacity.drain(rows), [], "one light chain is counted: the test waits")
            started = capacity.drain(rows, ending={rows[0]["sessionId"]})  # l-s1's close is being recorded
        self.assertEqual([e["name"] for e in started], ["t-s1"], "nothing else is counted: it starts, over the budget")
        self.assertEqual((capacity.markers()[0]["work"], self.log_events()[-1]["event"], self.log_events()[-1]["work"]),
                         ("test", "dequeue", "test"))
        self.assertEqual([(c["state"], c["kind"], c["weight"]) for c in capacity.chains(rows)],
                         [("running", "light", 1), ("launching", "test", 4)])
        # a chain's own next slice never waits for the budget, whatever it weighs
        me = {"sessionId": rows[0]["sessionId"], "name": "l-s1", "cwd": rows[0]["cwd"]}
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), rows[0]["cwd"], "l", "l-s2", self.prompt("Kind: test"),
                                       [], me), (0, "continuation"))
        self.assertEqual(capacity.gate(rows, "4242", self.repo("n"), "n", "n-s1", self.prompt("Kind: light"), [], {},
                                       dry=True)[1].split(" · ")[1], "slots 5/3, light needs 1 (dry run: nothing queued)")

    def test_a_repos_slots_are_summed_by_weight(self):
        app = self.weighted()
        self.conf.write_text(self.conf.read_text() + "slots = 2\n")
        tree = self.tmp / "app-wt"
        git("-C", str(app), "worktree", "add", "-q", str(tree), "-b", "s2")
        rows = []
        self.assertEqual(self.launch(rows, "a", "Kind: test", tree=app), (0, "new chain"),
                         "heavier than the repo's slots, with nothing else counted in it")
        self.assertEqual(self.launch(rows, "c", "Kind: light"), (0, "new chain"), "another repo")
        used = capacity.slots(capacity.load_config(), capacity.chains(rows))
        self.assertEqual((used["used"], used["repos"]), (5, {str(app): {"slots": 2, "used": 4}}))
        code, msg = self.launch(rows, "b", "Kind: light", tree=tree)
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"repo slots 4/2, light needs 1$")
        capacity.limit(str(app), -1, 2, time.time())
        self.assertIn("repo slots 4/1, light needs 1", capacity.gate(rows, "4242", tree, "b", "b-s2", self.prompt(
            "Kind: light"), [], {}, dry=True)[1])

    def test_waves_by_weight(self):
        f1, a, b, c, d = (self.repo(n) for n in ("f1", "a", "b", "c", "d"))
        cfg = {**capacity.DEFAULTS, "slots": 4, "weights": {"light": 1, "implementation": 2, "test": 4},
               "unmarked": "implementation", "repos": {}}
        log = [{"t": self.T - 10 * self.M, "event": "launch", "name": "f1-s1", "story": "f1", "tree": str(f1), "left": 0}]
        items = [{**self.item(a), "kind": "light"}, {**self.item(b), "kind": "test"}, {**self.item(c), "kind": "light"},
                 self.item(d)]
        out = capacity.forecast(cfg, [{**self.running(f1), "weight": 2}], [], items, self.T, log)
        self.assertEqual([(round((p["start"] - self.T) / self.M), round((p["ready"] - self.T) / self.M), p["wave"])
                          for _, p in sorted(out.items(), key=lambda kv: kv[0][1])], [
            (0, 50, 1),      # a: light beside f1's implementation, 3 of 4
            (90, 140, 3),    # b: a test needs all 4; it starts once d ends
            (0, 50, 1),      # c: light, it fits beside f1 and a: it passes b, which waits for room
            (40, 90, 2)])    # d: unmarked, an implementation: it passes b once f1 ends
        # a queued launch counts as its kind and what its needs imply; a spec may name the kind
        self.weighted(slots=4)
        queued = [{"id": 4, "tree": str(d), "needs": [], "left": 0, "continuation": False, "work": "test"}]
        plan = capacity.forecast(capacity.load_config(), [], queued, [{**self.item(a), "kind": "light"}], self.T, [])
        self.assertEqual([(p["start"] - self.T) / self.M for _, p in sorted(plan.items())], [50, 0],
                         "the item waits for the queued test to end")
        lines = capacity.waves([], [f"a={a}:1::light", f"b={b}:1:simulator:light", f"c={c}"], t=self.T)
        hm = lambda m: time.strftime("%H:%M", time.localtime(self.T + m * self.M))  # noqa: E731
        self.assertEqual(lines, [
            f"a · wave 1 · now · ready ~{hm(50)} · 1 slice · shed",
            f"b · wave 2 · start ~{hm(50)} · ready ~{hm(100)} · 1 slice · needs simulator",
            f"c · wave 1 · now · ready ~{hm(50)} · 1 slice · shed",  # an implementation fits beside a: it passes b
            f"Plan: 0 of 3 now (-) · 1 queued (b ~{hm(50)}) · 2 shed (a, c) · slots 3/4"])

    def capped_tests(self, cap=2):
        """slots = 10, light 1, implementation 2 and a test 2 as well (a tie: an implementation that
        holds a device counts as an implementation), at most `cap` tests at once; app has three
        devices, each a test, and a port that implies no kind."""
        app = self.repo("app")
        self.conf.write_text(f"slots = 10\nweight light = 1\nweight implementation = 2\nweight test = 2\ncap test = {cap}\n"
                             f"unmarked = implementation\n[{app}]\nresource simulator = s\nresource emulator = e\n"
                             "resource phone = p\nresource port = a dev server\nkind simulator = test\n"
                             "kind emulator = test\nkind phone = test\n")
        return app

    def test_a_cap_line_names_a_kind_with_a_weight(self):
        app = self.capped_tests()
        cfg = capacity.load_config(self.conf)
        self.assertEqual(cfg["caps"], {"test": 2})
        self.assertEqual((capacity.weigh(cfg, "implementation", {"simulator"}), capacity.kinds_of(cfg, "implementation", {"simulator"})),
                         (("implementation", 2), ["implementation", "test"]), "the cap sees every kind, the weight the heaviest")
        # a bad line is skipped with one stderr line each; a weight line may come after its cap
        self.conf.write_text(f"cap Test = 5\ncap test = lots\ncap odd = -1\ncap ghost = 1\nweight test = 2\n[{app}]\ncap test = 3\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = capacity.load_config(self.conf)
        self.assertEqual(cfg["caps"], {"test": 5})
        self.assertEqual(len(err.getvalue().splitlines()), 4, err.getvalue())
        self.assertIn("capacity.conf:4: no weight line for kind ghost", err.getvalue())
        # no whole number holds inf, a cap is 1 or more: such a line is skipped, the rest of the file stands
        self.conf.write_text("slots = 1e999\ncap test = inf\nweight odd = 1e999\nweight test = 2\ncap test = 0\ncap test = 1\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cfg = capacity.load_config(self.conf)
        self.assertEqual((cfg["slots"], cfg["weights"], cfg["caps"]), (capacity.DEFAULTS["slots"], {"test": 2}, {"test": 1}))
        self.assertEqual(err.getvalue().splitlines(), ["capacity.conf:1: not a number: 1e999", "capacity.conf:2: not a cap: inf",
                                                       "capacity.conf:3: not a weight: 1e999", "capacity.conf:5: not a cap: 0"])

    def test_the_gate_holds_a_test_past_the_cap_and_the_rest_passes_it(self):
        self.capped_tests()
        rows = []
        self.assertEqual(self.launch(rows, "a", "Kind: implementation\nNeeds: simulator"), (0, "new chain"))
        self.assertEqual(self.launch(rows, "b", "Kind: test"), (0, "new chain"))
        code, msg = self.launch(rows, "c", "Kind: light\nNeeds: emulator")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r" · id=1 · cap test 2/2 \(a, b\)$")
        self.assertEqual(self.launch(rows, "d", "Kind: light"), (0, "new chain"), "it passes a launch that waits for its cap")
        self.assertEqual([(c["story"], c["kind"], c["kinds"]) for c in capacity.chains(rows)], [
            ("a", "implementation", ["implementation", "test"]), ("b", "test", ["test"]), ("d", "light", ["light"])])
        self.assertEqual(capacity.status_lines(capacity.status(rows))[:2], ["slots 5/10", "cap test 2/2 · a, b"])
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            self.assertEqual(capacity.drain(rows), [])
            del rows[1]  # b's session is gone
            capacity.drain(rows)
        self.assertEqual(launched, ["c-s1"])
        self.assertEqual(self.held()["emulator"], f"launch:{capacity.markers()[0]['pid']}")

    def test_a_launch_that_waits_for_its_cap_wants_no_resource(self):
        app = self.capped_tests(cap=1)
        self.conf.write_text(self.conf.read_text() + "checkouts = 1\n")
        rows = []
        self.assertEqual(self.launch(rows, "t", "Kind: test"), (0, "new chain"))
        code, msg = self.launch(rows, "a", "Kind: test", tree=app)
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r" · id=1 · cap test 1/1 \(t\)$")
        self.assertEqual(self.launch(rows, "b", "Kind: light", tree=app), (0, "new chain"),
                         "app's one checkout is not wanted by a launch that waits for its cap")
        self.assertEqual(self.launch(rows, "c", "Kind: light"), (0, "new chain"), "nor is it behind the queue")
        self.assertEqual(self.held()["app-checkout"], rows[1]["sessionId"])

    def test_a_chains_next_slice_waits_for_the_cap_unless_its_chain_is_a_test(self):
        self.capped_tests(cap=1)
        rows = []
        self.launch(rows, "t", "Kind: test")
        self.launch(rows, "i", "Kind: implementation")
        t_me, i_me = ({"sessionId": r["sessionId"], "name": r["name"], "cwd": r["cwd"]} for r in rows)
        self.assertEqual(capacity.take(rows, i_me["sessionId"], {"port"})[0], 0)
        code, msg = capacity.gate(rows, str(self.sleeper()), i_me["cwd"], "i", "i-s2", self.prompt("Kind: test\nNeeds: port"),
                                  [], i_me)
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r" · cap test 1/1 \(t\)$")
        self.assertEqual((self.held(), capacity.entries()[0]["continuation"]), ({}, True),
                         "its closer gave the port back, as when a device is busy")
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), t_me["cwd"], "t", "t-s2", self.prompt("Kind: test"), [], t_me,
                                       dry=True), (0, "continuation"), "a test's next slice takes its place")
        launched = []
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: launched.append(e["name"]) or self.sleeper()):
            self.assertEqual(capacity.drain(rows), [])
            del rows[0]  # t's chain has ended
            capacity.drain(rows)
        self.assertEqual(launched, ["i-s2"])

    def test_a_next_slice_that_makes_its_chain_a_test_counts_before_its_session_is_listed(self):
        self.capped_tests(cap=1)
        rows = []
        self.launch(rows, "i", "Kind: implementation")
        i_me = {"sessionId": rows[0]["sessionId"], "name": rows[0]["name"], "cwd": rows[0]["cwd"]}
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), i_me["cwd"], "i", "i-s2", self.prompt("Kind: test"), [], i_me),
                         (0, "continuation"))
        self.assertEqual([(c["story"], c["weight"], c["kinds"]) for c in capacity.chains(rows)],
                         [("i", 2, ["implementation", "test"])], "its marker adds its kind, not its weight")
        code, msg = self.launch(rows, "j", "Kind: test")
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r" · cap test 1/1 \(i\)$")

    def test_take_is_refused_at_the_cap_and_your_hold_counts_but_is_never_refused(self):
        self.capped_tests()
        rows = []
        for story in "abc":
            self.launch(rows, story, "Kind: implementation")
        a, b, c = (r["sessionId"] for r in rows)
        self.assertEqual(capacity.take(rows, a, {"simulator"})[0], 0)
        self.assertEqual(capacity.hold(rows, {"emulator"}, 30)[0], 0)  # from your shell: a test of its own
        self.assertEqual(capacity.take(rows, b, {"phone"}), (1, "cap test 2/2 (a, yours): take it again once one of them is done"))
        self.assertNotIn("phone", self.held())
        self.assertEqual(capacity.take(rows, a, {"simulator", "phone"})[0], 0, "a test that takes more is still one test")
        capacity.release(rows, a)
        self.assertEqual(capacity.take(rows, b, {"phone"})[0], 0)
        self.assertEqual(capacity.take(rows, c, {"simulator"})[0], 1)
        capacity.release(rows, capacity.ME)
        self.assertEqual(capacity.take(rows, c, {"simulator"})[0], 0)
        self.assertEqual(capacity.hold(rows, {"emulator"}, 30)[0], 0, "your hold is never refused")
        self.assertEqual(capacity.status_lines(capacity.status(rows))[1], "cap test 3/2 · b, c, yours")
        # a hold placed from a story's session is one test with that story's chain, as it is one weight
        capacity.release(rows, capacity.ME)
        capacity.hold(rows, {"emulator"}, 30, story="c")
        self.assertEqual(capacity.status_lines(capacity.status(rows))[1], "cap test 2/2 · b, yours")
        c_me = {"sessionId": c, "name": "c-s1", "cwd": rows[2]["cwd"]}
        self.assertEqual(capacity.gate(rows, "4242", c_me["cwd"], "c", "c-s2", self.prompt("Kind: test"), [], c_me, dry=True),
                         (0, "continuation"), "it follows the test your hold is counted with")
        code, msg = capacity.gate(rows, "4242", self.repo("e"), "e", "e-s1", self.prompt("Kind: test"), [], {}, dry=True)
        self.assertIn(" · cap test 2/2 (b, yours) (dry run", msg)

    def test_start_and_a_watchs_launch_go_over_a_kinds_cap(self):
        self.capped_tests(cap=1)
        rows = []
        self.launch(rows, "a", "Kind: test")
        self.assertEqual(self.launch(rows, "b", "Kind: test")[0], capacity.QUEUED)
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            code, msg = capacity.start(rows, "1", {})
        self.assertEqual(code, 0)
        self.assertRegex(msg, r"^started id=1 b-s1 over the cap · slots 4/10 · flowkit-spawn pid \d+$")
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo("w"), "w", "w-fix", self.prompt("Kind: test"), [], {},
                                       watch="w!1"), (0, "watch launch"))
        self.assertEqual([e["why"] for e in self.log_events() if e["event"] == "over-cap"],
                         ["cap test 1/1 (a)", "cap test 2/1 (a, b)"])

    def test_waves_count_a_kinds_cap(self):
        self.capped_tests(cap=1)
        rows = []
        self.launch(rows, "a", "Kind: test")  # its slice is planned to end 50 minutes after its start
        (t,) = [e["t"] for e in self.log_events() if e["event"] == "launch"]
        x, y = self.repo("x"), self.repo("y")
        hm = lambda m: time.strftime("%H:%M", time.localtime(t + m * self.M))  # noqa: E731
        self.assertEqual(capacity.waves(rows, [f"x={x}:1::test", f"y={y}:1::light"], t=t), [
            f"x · wave 2 · start ~{hm(50)} · ready ~{hm(100)} · 1 slice · shed",
            f"y · wave 1 · now · ready ~{hm(50)} · 1 slice · shed",  # it passes x, which waits for its cap
            f"Plan: 0 of 2 now (-) · 2 shed (x ~{hm(50)}, y) · slots 3/10 · cap test 1/1"])

    def write_log(self, *events):
        path = self.claude / "capacity" / "log.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in events))

    def write_transcript(self, sid, name, entries):
        """A transcript under projects/: an agent-name line, then (seconds, entry) pairs."""
        iso = lambda s: datetime.fromtimestamp(s, timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
        path = self.claude / "projects" / "-w-app" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in [{"type": "agent-name", "agentName": name, "sessionId": sid}] + [
            {**e, "timestamp": iso(at), "sessionId": sid} for at, e in entries]))

    def test_report_over_a_synthetic_log(self):
        T = datetime(2026, 11, 10, 12, 0).timestamp()
        M = 60
        night = datetime(2026, 11, 10, 23, 0).timestamp()
        self.write_log(
            {"t": T, "event": "launch", "name": "a-s1", "held": 120},
            {"t": T + M, "event": "queue", "id": 1, "name": "b-s1", "needs": ["simulator"],
             "why": "busy: simulator is held by a-s1 since 12:00 (take)", "eta": T + 31 * M, "held": 0},
            {"t": T + 41 * M, "event": "dequeue", "id": 1, "name": "b-s1", "waited": 2400, "gap": 900},
            {"t": night - 90 * M, "event": "queue", "id": 2, "name": "c-s1", "needs": [], "why": "slots 3/3",
             "eta": night - 30 * M},
            {"t": night, "event": "dequeue", "id": 2, "name": "c-s1", "waited": 5400, "gap": 5400},
            {"t": T + 2 * M, "event": "reclaim", "resource": "emulator"},
            {"t": T + 3 * M, "event": "over-cap", "name": "d-s1"},
            {"t": T + 4 * M, "event": "audit", "resource": "simulator", "session": "s9", "holder": "a-s1",
             "command": "xcrun simctl install booted x"},
            {"t": T + 5 * M, "event": "note", "kind": "collision", "text": "two installs on the simulator"},
            *({"t": T + n, "event": "waves", "story": "epic", "items": n} for n in (4, 5, 6, 2)),
            {"t": T, "event": "test", "story": "epic", "item": "b", "op": "set", "before": None,
             "state": "queued, wave 2", "eta": T + 60 * M},
            {"t": T + 80 * M, "event": "test", "story": "epic", "item": "b", "op": "set", "before": "queued, wave 2",
             "state": "ready to test"},
            {"t": T - 2 * capacity.DAY, "event": "over-cap", "name": "before-the-window"},
            # a watch's own lines, and the gate's for the launches it made: in no count but `watched`
            {"t": T + 6 * M, "event": "watch", "op": "add", "name": "app!12", "story": "epic"},
            {"t": T + 30 * M, "event": "watch", "op": "red", "name": "app!12", "story": "epic"},
            {"t": T + 30 * M, "event": "watch", "op": "fix", "name": "app!12", "story": "epic", "fix": "epic-fix-1"},
            {"t": T + 30 * M, "event": "over-cap", "name": "epic-fix-1", "watch": "app!12"},
            {"t": T + 30 * M, "event": "queue", "id": 3, "name": "epic-fix-1", "needs": ["simulator"], "by": "watch",
             "why": "busy: simulator is held by a-s1 since 12:00 (take)", "eta": T + 35 * M, "held": 60, "watch": "app!12"},
            {"t": T + 50 * M, "event": "dequeue", "id": 3, "name": "epic-fix-1", "waited": 1200, "gap": 1200, "watch": "app!12"},
            {"t": T + 50 * M, "event": "launch", "name": "epic-fix-2", "held": 300, "by": "watch", "watch": "app!13"},
            {"t": T + 55 * M, "event": "watch", "op": "done", "name": "app!12", "story": "epic", "end": "armed", "minutes": 49},
            {"t": T + 95 * M, "event": "watch", "op": "green", "name": "app!12#2", "story": "epic", "minutes": 40},
            {"t": T + 95 * M, "event": "watch", "op": "done", "name": "app!12#2", "story": "epic", "end": "green", "minutes": 40},
            {"t": T - 2 * capacity.DAY, "event": "watch", "op": "done", "name": "app!3", "end": "green", "minutes": 500},
        )
        usage = lambda n: {"type": "assistant", "message": {"usage": {"input_tokens": n}}}  # noqa: E731
        typed = lambda text: {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}}  # noqa: E731
        self.write_transcript("c" * 8, "epic-coord", [
            (T + 10 * M, typed("go on with the batch")),
            (T + 11 * M, usage(100_000)),
            (T + 20 * M, {"type": "user", "isMeta": True, "origin": {"kind": "peer"}, "message": {"content": "slice done"}}),
            (T + 21 * M, {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}),
            (T + 30 * M, typed("what's the status?")),
            (T + 60 * M, {"type": "system", "subtype": "compact_boundary",
                          "compactMetadata": {"preTokens": 150_000, "postTokens": 20_000}}),
            (T + 70 * M, usage(50_000)),
        ])
        self.write_transcript("d" * 8, "app-s1", [(T + 15 * M, typed("a worker's prompt")), (T + 40 * M, usage(10))])
        data = capacity.report(T, T + capacity.DAY)
        self.assertEqual(data["launch_holds"], {"count": 1, "minutes": 2})
        self.assertEqual(data["queued"], {"count": 2, "minutes": 130, "gone": 0, "launch_eta_error": 20,
                                          "ready_eta_error": 20, "ready_items": 1})
        self.assertEqual(data["resource_waits"], {"simulator": {"count": 1, "minutes": 40}})
        self.assertEqual((data["reclaims"], data["over_cap"], data["batches"]), (1, 1, 3))
        self.assertEqual(data["idle_with_queue"], {"day": 15 + 30, "nights": {"2026-11-10": 60}})
        self.assertEqual(len(data["collisions"]), 2)
        self.assertEqual(data["watched"], {"count": 2, "minutes": 89, "fixes": 1})
        self.assertEqual((data["sessions"], data["over_slots_minutes"]), (2, 0))
        self.assertEqual(data["coordinators"], {"epic-coord": {"2026-11-10": {
            "typed": 2, "status": 1, "compactions": 1, "growth": 50_000 + 130_000}}})
        lines = capacity.report_lines(data)
        self.assertIn("coordinator     epic-coord: 11-10 180k, 1 compacted, 2 typed (1 status)", lines)
        self.assertEqual(lines[-2], "watched         89 min over 2 watches · 1 fix slice")
        self.assertEqual(lines[-1], "pass            batches enough · idle nights pass · ETA error pass · growth pass"
                                    " (180k epic-coord 11-10) · status asks no baseline given · collisions FAIL")
        base = capacity.report(T, T + capacity.DAY, baseline=True)
        self.assertNotIn("queued", base)
        self.assertEqual(capacity.report_lines(base)[-1], "typed prompts   2.0/day to coordinators, 1.0/day asking for status")
        against = {**base, "coordinators": {"x-coord": {"2026-11-03": {"typed": 9, "status": 4, "compactions": 0}}}}
        self.assertIn("status asks pass (1.0 vs 4.0/day)", capacity.report_lines(data, against)[-1])
        r = self.cli("report", "--since", "2026-11-10", "--until", "2026-11-12", "--json")
        self.assertEqual((r.returncode, json.loads(r.stdout)["over_cap"]), (0, 1), r.stderr)
        self.assertEqual(self.cli("report", "--since", "last week").returncode, 2)

    def test_a_wait_counts_when_it_ended_or_is_still_queued(self):
        T = datetime(2026, 11, 10, 12, 0).timestamp()
        M = 60
        why = "busy: simulator is held by a-s1 since 12:00 (take)"
        self.write_log(
            {"t": T, "event": "queue", "id": 1, "name": "b-s1", "needs": ["simulator"], "why": why},
            {"t": T + 10 * M, "event": "dequeue", "id": 1, "name": "b-s1", "waited": 600},
            {"t": T + 20 * M, "event": "queue", "id": 2, "name": "c-s1", "needs": ["simulator"], "why": why},
            {"t": T + 30 * M, "event": "queue", "id": 3, "name": "d-s1", "needs": ["simulator"], "why": why},
        )
        queue = self.claude / "capacity" / "queue"
        queue.mkdir()
        (queue / "3.json").write_text(json.dumps({"name": "d-s1", "story": "d", "tree": str(self.tmp), "queued": T + 30 * M}))
        data = capacity.report(T, T + 60 * M)
        self.assertEqual({k: data["queued"][k] for k in ("count", "minutes", "gone")}, {"count": 2, "minutes": 10 + 30, "gone": 1},
                         "the ended wait, and the one still queued to the window's end; c-s1 left by hand")
        self.assertEqual(data["resource_waits"], {"simulator": {"count": 2, "minutes": 40}})
        self.assertIn("queued          2 launches, 40 min queued, 1 more left the queue by hand · launch ETA",
                      "\n".join(capacity.report_lines(data)))
        (queue / "3.json").unlink()
        self.assertEqual({k: capacity.report(T, T + 60 * M)["queued"][k] for k in ("count", "minutes", "gone")},
                         {"count": 1, "minutes": 10, "gone": 2})

    def test_an_entry_that_left_the_queue_by_hand_is_logged_once(self):
        _, rows, sid = self.full_machine()
        for n in (1, 2, 3):
            capacity.gate(rows, str(4300 + n), self.repo(f"r{n}"), f"q{n}", f"q{n}-s1", "", [f"q{n}"], {})
        gone = lambda: [(e["id"], e["name"], e["story"]) for e in self.log_events() if e["event"] == "gone"]  # noqa: E731
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()):
            self.assertEqual([e["name"] for e in capacity.drain(rows, ending={sid})], ["q1-s1"])
        capacity.status(rows)
        self.assertEqual(gone(), [], "a drained entry left by its dequeue")
        (self.claude / "capacity" / "queue" / "2.json").unlink()
        t = time.time()
        capacity.status(rows, t)
        capacity.status(rows, t + 60)
        self.assertEqual(gone(), [(2, "q2-s1", "q2")])
        self.assertEqual(self.log_events()[-1]["t"], round(t, 3), "when it was noticed, once")
        self.assertEqual([name for name, _ in self.queue()], ["q3-s1"])
        # a status.json that still lists a drained entry (a drain that died before it wrote it)
        path = self.claude / "capacity" / "status.json"
        data = json.loads(path.read_text())
        path.write_text(json.dumps({**data, "queue": [{"id": 1, "name": "q1-s1", "story": "q1"}, *data["queue"]]}))
        capacity.status(rows)
        self.assertEqual(gone(), [(2, "q2-s1", "q2")])

    def test_the_audit_hook_logs_a_match_and_never_denies(self):
        app = self.repo("app")
        self.conf.write_text(f"[{app}]\nresource simulator = s\naudit simulator = xcrun simctl|maestro test\n"
                             "audit emulator = adb ( \nresource backend = b\n")
        mine, other = "a" * 8 + "-1111-1111-1111-" + "1" * 12, "b" * 8 + "-1111-1111-1111-" + "1" * 12
        call = lambda sid, cmd: capacity.audit({"session_id": sid, "cwd": str(app),  # noqa: E731
                                                "tool_input": {"command": cmd}}, t=100)
        self.assertEqual(call(mine, "git status"), [])
        self.assertEqual(call(mine, "xcrun simctl install booted App.app"), ["simulator"], "free, not taken: logged")
        rows = [self.row("app-s1", mine, app)]
        self.agents(rows)
        self.assertEqual(capacity.take(rows, mine, {"simulator"})[0], 0)
        self.assertEqual(call(mine, "maestro test flow.yaml"), [], "the holder runs it")
        self.assertEqual(call(other, "maestro test flow.yaml"), ["simulator"])
        audits = [e for e in self.log_events() if e["event"] == "audit"]
        self.assertEqual([(e["session"], e["holder"]) for e in audits], [(mine, None), (other, "app-s1")])
        for stdin in ('{"session_id": "x", "tool_input": {"command": "xcrun simctl boot"}}', "not json", ""):
            r = subprocess.run(["python3", str(CAPACITY), "audit"], input=stdin, capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, ""), "never denies, never answers the harness")
        self.assertEqual(len([e for e in self.log_events() if e["event"] == "audit"]), 3)
        self.assertEqual(self.cli("note", "collision", "two installs").stdout.strip(), "noted collision: two installs")
        self.assertEqual(self.log_events()[-1], {"t": self.log_events()[-1]["t"], "event": "note", "kind": "collision",
                                                 "text": "two installs"})

    # restart-check and the restart hold

    def restart_env(self):
        """restart-check's stand-ins: the boot a day before T, its id, the system's build and version, empty process
        lists and record of logins, and no record of updates (updates()), so that no test reads this machine's."""
        ps, self.shells_file, self.stdout_file, self.last_file = (
            self.tmp / name for name in ("ps.txt", "shells.txt", "stdout.txt", "last.txt"))
        for file in (ps, self.shells_file, self.stdout_file, self.last_file):
            file.write_text("")
        patch = mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_BOOT": str(T - 86400), "FLOWKIT_CAPACITY_BOOT_ID": "boot-1",
                                             "FLOWKIT_CAPACITY_PS": str(ps), "FLOWKIT_CAPACITY_SHELLS": str(self.shells_file),
                                             "FLOWKIT_CAPACITY_STDOUT": str(self.stdout_file), "FLOWKIT_CAPACITY_OS": "26B131",
                                             "FLOWKIT_CAPACITY_LAST": str(self.last_file), "FLOWKIT_CAPACITY_VERSION": "27.2.1",
                                             "FLOWKIT_CAPACITY_UPDATES": str(self.tmp / "updates")})
        patch.start()
        self.addCleanup(patch.stop)
        return ps

    def runs(self, pid, session, age, cpu, command, out):
        """A shell Claude Code started for the session of that pid `age` seconds ago, whose one child used `cpu`
        seconds. `out` is the task id its stdout is the file of, None for a Monitor's pipe."""
        since, spelled = f"{age // 60:02d}:{age % 60:02d}", command.replace("'", "'\"'\"'").replace("\n", "\\012")
        with self.shells_file.open("a") as f:
            f.write(f"{pid} {session} {since} 0:00.05 /bin/zsh -c source {SNAPSHOT} 2>/dev/null || true && "
                    f"eval '{spelled}' < /dev/null && pwd -P >| /tmp/cwd\n"
                    f"{pid + 100} {pid} {since} {cpu // 60}:{cpu % 60:02d}.00 node work.js\n")
        with self.stdout_file.open("a") as f:
            f.write(f"{pid} " + (f"/private/tmp/claude-501/-Users-me-repo/x/tasks/{out}.output\n" if out else "->0x5f2c91\n"))

    def gone(self):
        """The pid of a process that has ended."""
        done = subprocess.Popen(["true"])
        done.wait()
        return done.pid

    def restart_machine(self):
        """Every row of restart-check's table once, at T: demo-s3 asks (pid 777, its sessions file
        says so) and runs a build; the slice demo-s2 is busy, holds the simulator and runs a suite and a
        dev server in the background and a type check in the foreground; side-1 is busy, asker waits on
        you, the coordinator is busy beside an agent of its own, the reporter is busy, quiet-1 is busy
        with a Monitor alone, which works hard, bg-1 runs in the background, loose-1 in no pane, idle-1
        has nothing; demo-fix-1 launches from the queue and late-s1's flowkit-spawn has no marker yet;
        your test hold on the backend, a watch and two queued launches. side-1 and idle-1 are on a login
        that ended 83 minutes ago, demo-s3 and the coordinator on another, which holds; of the rest none
        is kept. What is over is there too and left out: a dead session, a dead marker, a dead in-flight
        entry, an expired test hold and a lease of a dead launch. The last look at why a restart is needed found an
        update and a reason of the user's own."""
        ps = self.restart_env()
        self.conf.write_text("restore_cmd = /Users/me/bin/restore-sessions\n")
        self.configs({"0": None, "c": None, "e": "/Users/me/.claude", "7": "/Users/me/.claude"})
        self.login("unset", ends=T + 20 * 86400)
        self.login(".claude", ends=T - 83 * 60)
        app = self.repo("app")
        self.story("demo", "> launched demo-s2\n> launched demo-fix-1\n")
        (self.claude / "sessions").mkdir()
        (self.claude / "projects" / "-repo").mkdir(parents=True)
        rows = [{"id": "6" * 8, "sessionId": sid("6"), "name": "old-1", "cwd": str(app), "kind": "background", "state": "done",
                 "startedAt": int((T - 7200) * 1000)}]
        for name, c, pid, status, kind, pane in (
                ("demo-s3", "0", 777, "busy", "interactive", "main:@1.%1"), ("demo-s2", "d", 51002, "busy", "interactive", "main:@1.%2"),
                ("side-1", "e", 51003, "busy", "interactive", "main:@2.%3"), ("asker", "a", 51004, "waiting", "interactive", "main:@3.%4"),
                ("demo-coord", "c", 51005, "busy", "interactive", "main:@4.%5"), ("demo-report", "f", 51006, "busy", "interactive", None),
                ("bg-1", "9", 51007, "idle", "background", ""), ("quiet-1", "b", 51008, "busy", "interactive", "main:@5.%6"),
                ("loose-1", "8", 51009, "idle", "interactive", None), ("idle-1", "7", 51010, "idle", "interactive", "main:@6.%7")):
            cwd = "/Users/me/repo" if kind == "background" else str(app)
            rows.append({"id": sid(c)[:8], "sessionId": sid(c), "name": name, "cwd": cwd, "kind": kind, "status": status,
                         "pid": pid, "startedAt": int((T - 3600) * 1000)})
            if pane != "":
                (self.claude / "sessions" / f"{pid}.json").write_text(json.dumps(
                    {"pid": pid, "sessionId": sid(c), "name": name, "cwd": cwd, **({"tmux": pane} if pane else {})}))
        self.agents(rows)
        transcripts = self.claude / "projects" / "-repo"
        quiet = [tool_use(T - 7200, "Bash", "t0"), tool_result(T - 7200, "t0", backgroundTaskId="old0"),  # before its start
                 tool_use(T - 500, "Monitor", "t1"), tool_result(T - 500, "t1", taskId="m1"), ended_turn(T - 400)]
        slice_ = [tool_use(T - 2880, "Bash", "t5", command="npm start", description="Start Metro"),
                  tool_result(T - 2880, "t5", backgroundTaskId="b5"),
                  tool_use(T - 2400, "Bash", "t3", command="npm run e2e", description="Run the E2E suite"),
                  tool_result(T - 2400, "t3", backgroundTaskId="b3"),
                  tool_use(T - 550, "Monitor", "t2"), tool_result(T - 550, "t2", taskId="m2"), task_done(T - 450, "m2"),
                  tool_use(T - 10, "Bash", "t4", command="npm run types")]
        coord = [tool_use(T - 720, "Agent", "t8", description="Review the diff"), tool_result(T - 720, "t8", isAsync=True, agentId="a8")]
        asks = [tool_use(T - 300, "Bash", "t7", command="make all", description="Build it all"), tool_result(T - 300, "t7", backgroundTaskId="b7")]
        for c, lines in (("b", quiet), ("d", slice_), ("c", coord), ("0", asks)):
            (transcripts / f"{sid(c)}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
        self.runs(60003, 51002, 2400, 300, "npm run e2e", "b3")
        self.runs(60004, 51002, 10, 12, "npm run types", "f4")  # in the foreground: its id is in no transcript yet
        self.runs(60005, 51002, 2880, 13, "npm start", "b5")
        self.runs(60007, 777, 300, 60, "make all", "b7")
        self.runs(60008, 51008, 500, 900, "watch", None)
        with self.shells_file.open("a") as f:
            f.write("61001 1 02:00 0:00.30 Python flowkit-spawn --name late-s1\n")
        state, dead, alive = self.claude / "capacity", self.gone(), self.sleeper()
        for sub in ("resources", "launching", "queue"):
            (state / sub).mkdir(parents=True)
        (state / "log.jsonl").write_text(json.dumps({"t": T - 600, "event": "launch", "name": "demo-s2", "story": "demo",
                                                     "tree": str(app), "repo": str(app), "left": 2}) + "\n")
        for name, lease in (("simulator", {"session": sid("d"), "name": "demo-s2", "story": "demo", "tree": str(app), "why": "take"}),
                            ("backend", {"session": "me", "name": "me", "story": "", "tree": "", "why": "test hold", "until": T + 3000}),
                            ("emulator", {"session": "me", "name": "me", "story": "", "tree": "", "why": "test hold", "until": T - 60}),
                            ("printer", {"session": f"launch:{dead}", "name": "gone-s1", "story": "", "tree": "", "why": "launch"})):
            (state / "resources" / f"{name}.json").write_text(json.dumps({**lease, "taken": T - 500}))
        for pid in (alive, dead):
            marker = state / "launching" / f"{pid}.json"
            marker.write_text(json.dumps({"tree": str(app), "story": "demo", "name": "demo-fix-1" if pid == alive else "gone-s1"}))
            os.utime(marker, (T - 300, T - 300))
        entry = {"story": "q", "tree": str(app), "prompt": "", "argv": [], "needs": [], "queued": T - 50, "by": "user"}
        (state / "queue" / "5.json").write_text(json.dumps({**entry, "name": "q-s1"}))
        (state / "queue" / "6.json").write_text(json.dumps({**entry, "name": "q-s2", "flight": {"pid": dead, "log_at": 0, "at": T - 40}}))
        self.arm("app!12", "demo", T)
        (state / "restart-reasons.json").write_text(json.dumps({"version": 1, "at": T - 300, "bootId": "boot-1", "reasons": [
            {"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": T - 3 * 86400},
            {"kind": "own", "why": "the network buffers are nearly full", "since": T - 900}]}))
        ps.write_text(f"{alive} /usr/bin/python3 /Users/me/plugins/handoff/bin/flowkit-spawn --from-queue 3 --name demo-fix-1\n"
                      "61001 /opt/homebrew/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python -u "
                      "/Users/me/plugins/handoff/bin/flowkit-spawn --repo /Users/me/repo --name late-s1 --story late\n"
                      "61002 claude --name side-2 Today: flowkit-spawn --name nobody\n"
                      "61003 python3 /Users/me/plugins/handoff/bin/flowkit-spawn --name dry-s1 --dry-run\n")
        return app, rows

    def test_restart_check_rows_every_finding_and_the_latest_time_wins(self):
        app, rows = self.restart_machine()
        data = capacity.restart_check(rows, {"sessionId": sid("0")}, t=T)
        c, nxt, rearm, cut = capacity.clock, capacity.NEXT_SLICE, "the restore tells it to re-arm them", "the restore tells it to carry on"
        over = "would have to start over"
        self.assertEqual({s["name"]: (s["kind"], [(x["kind"], x["why"], x["until"]) for x in s["reasons"]]) for s in data["sessions"]}, {
            "asker": ("one-off", [("note", "asker waits on you: its open prompt is lost; answer it first if it matters", None)]),
            "bg-1": ("one-off", [("note", "bg-1 runs in the background, in no pane: after the restart, cd /Users/me/repo && "
                                          f"claude --bg --resume {sid('9')}", None)]),
            "demo-coord": ("coordinator", [("note", f"demo-coord is cut off mid-turn; {cut}", None),
                                           ("note", f'demo-coord: the agent "Review the diff", 12 minutes in, {over}', None)]),
            "demo-fix-1": ("launch", [("wait", f"demo-fix-1's launch: its slice closes about {c(T + 2700)}", T + 2700),
                                      ("step", nxt, None)]),
            "demo-report": ("reporter", [("note", f"demo-report is cut off mid-turn; {cut}", None)]),
            "demo-s2": ("slice", [("wait", f"demo-s2 closes about {c(T + 2400)}", T + 2400), ("step", nxt, None),
                                  ("note", "simulator (held by demo-s2) stops: what runs on it does not come back", None),
                                  ("note", 'demo-s2: "Start Metro", 48 minutes old, stops (it uses next to no CPU: a wait, a server, '
                                           'or work done elsewhere)', None),
                                  ("note", f'demo-s2: "Run the E2E suite", 40 minutes in, {over}', None),
                                  ("note", f'demo-s2: "npm run types", under a minute in, {over}', None)]),
            "idle-1": ("one-off", []),
            "late-s1": ("launch", [("wait", f"late-s1's launch, about {c(T + 600)}: not started yet, and a reboot loses it",
                                    T + 600)]),
            "loose-1": ("one-off", [("note", "loose-1 is in no tmux pane: not in the tmux restore", None)]),
            "quiet-1": ("one-off", [("note", f"quiet-1: 1 Monitor stop; {rearm}", None)]),
            "side-1": ("one-off", [("wait", f"side-1 finishes its turn, about {c(T + 600)}", T + 600)])},
            "the asker demo-s3 is left out, as is all that is over")
        self.assertEqual([(x["kind"], x["why"], x.get("from")) for x in data["notes"]], [
            ("note", data["cost"]["text"], "cost"),
            ("step", "release your test hold (backend): flowkit-capacity release --for me", None),
            ("note", "1 watch open, 2 launches queued: they go on after login once the tick runs and, with driver=tmux, "
                     "a tmux server is up", None),
            ("note", "tmux's save is not checked: capacity.conf names no restore_check", "restore"),
            ("note", f'demo-s3: "Build it all", 5 minutes in, {over}', None),
            ("note", f"the login of 2 sessions expired at {capacity.when(T - 83 * 60)}: type /login in one of them (idle-1) "
                     "before the restart", "login"), *([("note", GOES, None)] if sys.platform == "darwin" else [])],
            "what the asking session runs has no row, so it is here")
        self.assertEqual((data["verdict"], data["until"], data["hold"]), ("after", T + 2700, None), "the latest time wins")
        self.assertEqual([(s["pane"], s["sessionId"]) for s in data["sessions"] if s["name"] in ("demo-s2", "demo-fix-1")],
                         [(None, None), ("main:@1.%2", sid("d"))])
        lines = capacity.restart_lines(data)
        self.assertEqual(lines[0], (
            'Restart: real work is lost: "Run the E2E suite", 40 minutes in, would have to start over (demo-s2), and 2 more; 2 sessions '
            "are cut off and carry on by themselves (demo-coord, demo-s2); 1 loses its open question (asker); 4 need you after it "
            "(bg-1, idle-1, loose-1, side-1); 2 commands under 10 minutes old start over"), "the cost, whatever the verdict")
        self.assertEqual(lines[1:6], [f"wait · late-s1's launch, about {c(T + 600)}: not started yet, and a reboot loses it",
                                      f"wait · side-1 finishes its turn, about {c(T + 600)}", f"wait · demo-s2 closes about {c(T + 2400)}",
                                      f"wait · demo-fix-1's launch: its slice closes about {c(T + 2700)}", f"step · {nxt}"])
        self.assertEqual(len(lines), 1 + 4 + 2 + 15 + (sys.platform == "darwin") + 2, "each line once: the two slices' step is one, "
                         "and the cost's note is the first line")
        self.assertEqual(lines[-2:], ["reason · macOS 27.3.1 waits in Software Update", "reason · the network buffers are nearly full"])
        # a load hold puts the launch with no marker to sleep in it
        (self.claude / "load-hold").write_text("free memory 9%\n")
        late = next(s for s in capacity.restart_check(rows, {"sessionId": sid("0")}, t=T)["sessions"] if s["name"] == "late-s1")
        self.assertIn("asleep in the load hold, and a reboot loses it", late["reasons"][0]["why"])

    def test_restart_check_reads_a_reply_past_a_compaction_and_a_workflow_as_background_work(self):
        app, rows = self.restart_machine()
        transcript = self.claude / "projects" / "-repo" / f"{sid('b')}.jsonl"
        summary = {"type": "user", "timestamp": stamped(T - 300), "isCompactSummary": True, "isVisibleInTranscriptOnly": True,
                   "message": {"role": "user", "content": "This session is being continued from a previous conversation. TEXT"}}
        with transcript.open("a") as f:
            for line in ({"type": "system", "subtype": "compact_boundary", "timestamp": stamped(T - 300)}, summary,
                         {"type": "attachment", "timestamp": stamped(T - 300), "attachment": {"type": "compact_file_reference"}}):
                f.write(json.dumps(line) + "\n")
        quiet = next(s for s in capacity.restart_check(rows, {"sessionId": sid("0")}, t=T)["sessions"] if s["name"] == "quiet-1")
        self.assertEqual([(x["kind"], x["why"]) for x in quiet["reasons"]],
                         [("note", "quiet-1: 1 Monitor stop; the restore tells it to re-arm them")], "its turn has ended: no wait")
        lines = [tool_use(T - 500, "Workflow", "t9"), tool_result(T - 500, "t9", status="async_launched", taskId="w9",
                                                                  taskType="local_workflow", workflowName="review-all"), ended_turn(T - 400)]
        transcript.write_text("".join(json.dumps(line) + "\n" for line in lines))
        quiet = next(s for s in capacity.restart_check(rows, {"sessionId": sid("0")}, t=T)["sessions"] if s["name"] == "quiet-1")
        self.assertEqual([(x["kind"], x["why"]) for x in quiet["reasons"]],
                         [("note", 'quiet-1: the workflow "review-all", 8 minutes in, would have to start over')])

    def test_restart_check_is_safe_on_an_idle_machine_leaves_its_caller_out_and_is_unknown_without_agents(self):
        self.restart_env()
        self.conf.write_text("restore_cmd = /Users/me/bin/restore-sessions\n")
        app, goes = self.repo("app"), [GOES] if sys.platform == "darwin" else []
        self.story("demo", "> launched demo-s1\n> launched demo-s2\n")
        (self.claude / "sessions").mkdir()
        for pid, name, c in ((777, "demo-s2", "0"), (51001, "demo-s1", "1")):
            (self.claude / "sessions" / f"{pid}.json").write_text(json.dumps({"sessionId": sid(c), "name": name, "cwd": str(app),
                                                                              "tmux": f"main:@1.%{c}"}))
        self.agents([self.row("demo-s2", sid("0"), app, "busy", pid=777), self.row("demo-s1", sid("1"), app, "idle", pid=51001)])
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "777"}):  # demo-s2 asks: its own busy turn is no wait
            out = self.cli("restart-check", at=T)
            self.assertEqual((out.returncode, out.stdout.splitlines()), (0, [
                "Restart: nothing is lost", "note · tmux's save is not checked: capacity.conf names no restore_check",
                *(f"note · {why}" for why in goes)]), out.stderr)
            data = json.loads(self.cli("restart-check", "--json", at=T).stdout)
        self.assertEqual((data["verdict"], data["until"], data["notes"]), ("safe", None, [
            {"kind": "note", "why": "nothing is lost", "until": None, "from": "cost"},
            {"kind": "note", "why": "tmux's save is not checked: capacity.conf names no restore_check", "until": None, "from": "restore"},
            *({"kind": "note", "why": why, "until": None} for why in goes)]))
        self.assertEqual(data["cost"], {"level": "none", "text": "nothing is lost", "cut": [], "lost": [], "byHand": []})
        self.assertEqual([(s["name"], s["kind"], s["pane"], s["reasons"]) for s in data["sessions"]],
                         [("demo-s1", "slice", "main:@1.%1", [])])
        self.agents([], mode="fail")
        out = self.cli("restart-check", at=T)
        self.assertEqual((out.returncode, out.stdout), (capacity.RESTART_UNKNOWN, "Restart: not known (claude agents did not answer)\n"
                                                        "note · tmux's save is not checked: capacity.conf names no restore_check\n"))
        data = json.loads(self.cli("restart-check", "--json", at=T).stdout)
        self.assertEqual((data["verdict"], data["sessions"], data["cost"]["level"]), ("unknown", [], "unknown"))

    def test_restart_check_json_is_its_golden_file(self):
        self.restart_machine()
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "777", "TZ": "UTC"}):
            out, text = self.cli("restart-check", "--json", at=T), self.cli("restart-check", at=T)
        self.assertEqual((out.returncode, text.returncode), (capacity.RESTART_AFTER, capacity.RESTART_AFTER), out.stderr)
        golden = json.loads(GOLDEN.read_text())
        self.assertEqual(golden["notes"].pop()["why"], GOES)  # macOS's alone
        data = json.loads(out.stdout)
        self.assertEqual([x["why"] for x in data["notes"][len(golden["notes"]):]], [GOES] if sys.platform == "darwin" else [])
        self.assertEqual({**data, "notes": data["notes"][:len(golden["notes"])]}, golden)
        self.assertEqual(text.stdout.splitlines()[0], f"Restart: {golden['cost']['text']}")

    def test_restart_check_asks_the_restore_check_of_capacity_conf(self):
        self.restart_env()
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True, exist_ok=True)
        ran = self.tmp / "ran"

        def check(command, at=T):
            conf.write_text(f"restore_check = echo x >> {ran}; {command}\n")
            with mock.patch.dict(os.environ, {"CLAUDE_PID": "777"}):
                out = self.cli("restart-check", "--json", at=at)
            data = json.loads(out.stdout)
            return out.returncode, data["verdict"], [(x["kind"], x["why"], x["from"]) for x in data["notes"] if x.get("from") == "restore"]

        self.assertEqual(check("printf 'saved at 04:10 #3\\n\\n'"), (0, "safe", [("note", "saved at 04:10 #3", "restore")]),
                         "exit 0: the save holds, its lines are notes, a # is no comment")
        self.assertEqual(check("echo 'no save since the boot'; exit 1"),
                         (capacity.RESTART_AFTER, "after", [("step", "no save since the boot", "restore")]))
        self.assertEqual(check("exit 1"), (capacity.RESTART_AFTER, "after",
                                           [("step", "tmux's save does not hold (restore_check): save it first", "restore")]))
        self.assertEqual(check("echo oops >&2; exit 3"), (capacity.RESTART_AFTER, "after",
                                                          [("step", "the restore check failed: exit 3: oops", "restore")]))
        ran.unlink()
        for n in range(3):  # its answer is kept a minute: asked again, it does not run again
            self.assertEqual(check("echo kept", at=T + 30 * n)[2], [("note", "kept", "restore")])
        self.assertEqual(ran.read_text(), "x\nx\n", "run at T and at T + 60, not at T + 30")
        # a check that asks restart-check itself is told it was not run, and so it does not run again inside
        inner = self.tmp / "inner.json"
        self.assertEqual(check(f"python3 {CAPACITY} restart-check --json > {inner}; echo checked", at=T + 600)[2],
                         [("note", "checked", "restore")])
        self.assertIn({"kind": "note", "why": "restore_check: not run (called from restore_check)", "until": None, "from": "restore"},
                      json.loads(inner.read_text())["notes"])
        conf.write_text("[/w/app]\nrestore_check = true\n")
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "777"}):
            out = self.cli("restart-check", "--json", at=T + 900)
        self.assertIn("restore_check belongs above the first [<repo path>] section", out.stderr)

    def test_a_restore_check_that_does_not_answer_goes_with_its_children(self):
        self.restart_env()
        child = self.tmp / "child.pid"
        with mock.patch.object(capacity, "RESTORE_WAIT", 0.5):
            started = time.time()
            said = capacity.restore_reasons(f"sleep 30 & echo $! > {child}; wait", T)
        self.assertLess(time.time() - started, 5)
        self.assertEqual(said, [{"kind": "step", "why": "the restore check failed: it did not answer in 0.5 s", "until": None,
                                 "from": "restore"}])
        pid = int(child.read_text())
        deadline = time.time() + 3
        while time.time() < deadline and capacity.pid_alive(pid):
            time.sleep(0.05)
        self.assertFalse(capacity.pid_alive(pid), "its whole process group went")
        # a child that left the group and holds the pipes is not waited for
        away = f"{sys.executable} -c 'import os, time; os.setsid(); time.sleep(20)' & echo $! > {child}; sleep 30"
        with mock.patch.object(capacity, "RESTORE_WAIT", 0.5):
            started = time.time()
            said = capacity.restore_reasons(away, T + 100)
        self.assertLess(time.time() - started, 8)
        self.assertEqual(said[0]["why"], "the restore check failed: it did not answer in 0.5 s")
        os.kill(int(child.read_text()), signal.SIGKILL)

    def updates(self, *entries, first=None, **more):
        """macOS's record of the updates that wait, as com.apple.SoftwareUpdate.plist has them: each (its version, its product
        key), or a whole entry; `first` are the first offers by product key, in UTC and with no zone, as plistlib reads them."""
        record = {"RecommendedUpdates": [e if isinstance(e, dict) else {
            "Display Name": f"macOS {e[0]}", "Display Version": e[0], "Identifier": e[1], "MobileSoftwareUpdate": True, "Product Key": e[1]}
            for e in entries], "FirstOfferDateDictionary": first or {}, "LastResultCode": 2, **more}
        (self.tmp / "updates").write_bytes(plistlib.dumps(record, fmt=plistlib.FMT_BINARY))

    def test_an_update_of_the_system_that_is_newer_than_it_is_a_reason_and_no_other_programs(self):
        self.restart_env()
        tools = {"Display Name": "Command Line Tools for Xcode 27.3", "Display Version": "27.3", "Identifier": "Command Line Tools for Xcode 27.3",
                 "Product Key": "142-28105"}
        waits = lambda version: f"macOS {version} waits in Software Update"
        said = lambda: [(x["kind"], x["why"], x["since"]) for x in capacity.waiting_updates()]
        patch = capacity.version_of
        self.assertEqual([patch(v) for v in ("27.3.1", "27.3", "28", "27.3.1 (a)", "Tahoe", "", None)],
                         [(27, 3, 1), (27, 3, 0), (28, 0, 0), (27, 3, 1), None, None, None])
        with mock.patch.object(capacity.sys, "platform", "darwin"):
            self.assertEqual(said(), [], "no record, as on this machine without one: no reason")
            key, offered = "MSU_UPDATE_26C91_patch_27.3.1_minor", datetime(2026, 12, 21, 23, 8, 6)
            self.updates(tools, ("27.3.1", key), first={key: offered, "MSU_UPDATE_26C62_patch_27.3_minor": datetime(2026, 12, 14, 22, 43, 4)})
            self.assertEqual(said(), [("update", waits("27.3.1"), 1797894486.0)], "the tools are newer by their number, and another program's")
            self.assertEqual(datetime.fromtimestamp(1797894486, timezone.utc).replace(tzinfo=None), offered, "its first offer, told in UTC")
            for here in ("27.3.1", "27.4", "28.0"):
                with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_VERSION": here}):
                    self.assertEqual(said(), [], f"{here} is as new or newer: the record outlives the update")
            self.updates(("27.10", "a"), ("28.0", "b"), ("27.10", "c"), first={"b": offered})
            with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_VERSION": "27.9.3"}):
                self.assertEqual(said(), [("update", waits("27.10"), None), ("update", waits("28.0"), 1797894486.0)],
                                 "by its numbers, not its letters; each once; one with no first offer has no since")
            self.updates(("27.3", "a"))
            with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_VERSION": "27.3.0"}):
                self.assertEqual(said(), [], "27.3 is no newer than 27.3.0")

    def test_what_cannot_be_read_of_the_updates_is_no_reason(self):
        self.restart_env()
        record = self.tmp / "updates"
        with mock.patch.object(capacity.sys, "platform", "darwin"):
            for text in (b"", b"no plist", b"<?xml version='1.0'?><plist><dict>", plistlib.dumps(["27.3.1"]), plistlib.dumps({"LastResultCode": 2}),
                         plistlib.dumps({"RecommendedUpdates": ["27.3.1"]})):
                record.write_bytes(text)
                self.assertEqual(capacity.waiting_updates(), [], text)
            self.updates(("27.3.1", "a"), ("soon", "b"), {"MobileSoftwareUpdate": True}, first={"a": "yesterday"})
            self.assertEqual([(x["why"], x["since"]) for x in capacity.waiting_updates()], [("macOS 27.3.1 waits in Software Update", None)],
                             "an entry with no version, or a first offer that is no time, takes nothing from the others")
            record.chmod(0)
            if os.getuid():
                self.assertEqual(capacity.waiting_updates(), [], "not ours to read")
            record.chmod(0o600)
            os.environ.pop("FLOWKIT_CAPACITY_VERSION")
            with mock.patch.object(capacity.subprocess, "run", side_effect=subprocess.TimeoutExpired("sysctl", 5)):
                self.assertEqual(capacity.waiting_updates(), [], "newer than what is not known: not claimed")
            with mock.patch.object(capacity.subprocess, "run", return_value=mock.Mock(stdout="27.2.1\n")) as run:
                self.assertEqual(len(capacity.waiting_updates()), 1)
            self.assertEqual(run.call_args[0][0], ["sysctl", "-n", "kern.osproductversion"])

    def test_on_linux_an_update_waits_while_its_package_tools_say_a_reboot_is_required(self):
        self.restart_env()
        with mock.patch.object(capacity.sys, "platform", "linux"):
            self.assertEqual(capacity.waiting_updates(), [])
            (self.tmp / "updates").write_text("*** System restart required ***\n")
            os.utime(self.tmp / "updates", (T - 7200, T - 7200))
            self.assertEqual(capacity.waiting_updates(), [
                {"kind": "update", "why": "an update waits for a restart (/var/run/reboot-required)", "since": T - 7200}])
            os.environ.pop("FLOWKIT_CAPACITY_UPDATES")
            with mock.patch.object(capacity.Path, "stat", autospec=True, return_value=mock.Mock(st_mtime=T)) as stat:
                self.assertEqual(len(capacity.waiting_updates()), 1)
            self.assertEqual(str(stat.call_args[0][0]), "/var/run/reboot-required")
        with mock.patch.object(capacity.sys, "platform", "darwin"), \
                mock.patch.object(capacity.Path, "read_bytes", autospec=True, side_effect=OSError) as read:
            self.assertEqual(capacity.waiting_updates(), [])
        self.assertEqual(str(read.call_args[0][0]), "/Library/Preferences/com.apple.SoftwareUpdate.plist")

    def test_reason_cmd_gives_a_reason_a_line_and_one_that_fails_claims_nothing(self):
        self.restart_env()
        self.conf.write_text("  reason_cmd =  echo buffers   # nearly full  \n[/w]\nreason_cmd = false\n")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(capacity.load_config()["reason_cmd"], "echo buffers   # nearly full", "taken whole")
        self.assertIn("capacity.conf:3: reason_cmd belongs above the first [<repo path>] section", err.getvalue())
        old = [{"kind": "own", "why": "memory ran out", "since": T - 900}]
        for command, want in (
                ("printf '  the network buffers\tare nearly full \n\nmemory ran out\nmemory ran out\n'; echo aside >&2",
                 [("the network buffers are nearly full", T), ("memory ran out", T - 900)]),
                ("true", []), ("seq 1 12", [(str(n), T) for n in range(1, 11)]), (f"printf '%0300d' 0", [("0" * 200, T)])):
            self.assertEqual(capacity.own_reasons(command, old, T), [{"kind": "own", "why": why, "since": since} for why, since in want], command)
        self.assertEqual(self.log_events(), [], "exit 0 is no failure, with lines or none")
        failed = [("echo memory ran out; exit 1", 1, ""), ("echo memory ran out; echo cannot read it >&2; exit 3", 3, "cannot read it"),
                  ("/x/no-such-check 2>/dev/null", 127, "")]
        for command, _, _ in failed:
            self.assertEqual(capacity.own_reasons(command, old, T), [], command)
        left = self.tmp / "left.pid"
        with mock.patch.object(capacity, "RESTORE_WAIT", 2):
            self.assertEqual(capacity.own_reasons(f"echo memory ran out; sleep 30 & echo $! > {left}; wait", old, T), [])
        deadline = time.time() + 5
        while time.time() < deadline and capacity.pid_alive(int(left.read_text())):
            time.sleep(0.05)
        self.assertFalse(capacity.pid_alive(int(left.read_text())), "its whole process group went")
        self.assertEqual(self.log_events(), [{"t": T, "event": "restart-reasons", "code": code, "why": why}
                                             for _, code, why in [*failed, (None, None, "it did not answer in 2 s")]])

    def reasons(self):
        """capacity/restart-reasons.json as it is written."""
        return json.loads((self.claude / "capacity" / "restart-reasons.json").read_text())

    def test_the_pass_looks_at_a_boots_first_and_every_ten_minutes_why_a_restart_is_needed(self):
        self.restart_env()
        ran, says = self.tmp / "ran", self.tmp / "says"
        says.write_text("memory ran out\n")
        self.conf.write_text(f"reason_cmd = echo $FLOWKIT_OWN_COMMAND in $PWD >> {ran}; cat {says}\n")
        own = lambda why, since: {"kind": "own", "why": why, "since": since}

        def passes(at):
            out = self.cli("running", at=at)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))
            return self.reasons()
        self.assertEqual(passes(T), {"version": 1, "at": T, "bootId": "boot-1", "reasons": [own("memory ran out", T)]})
        self.assertEqual(ran.read_text(), f"reason_cmd in {os.path.realpath(Path.home())}\n")
        says.write_text("the network buffers are nearly full\nmemory ran out\n")
        self.assertEqual(passes(T + 599)["at"], T, "not yet")
        self.assertEqual(passes(T + 600), {"version": 1, "at": T + 600, "bootId": "boot-1", "reasons": [
            own("the network buffers are nearly full", T + 600), own("memory ran out", T)]}, "its words stand: so does its since")
        says.write_text("memory ran out again\n")
        self.assertEqual(passes(T + 1200)["reasons"], [own("memory ran out again", T + 1200)], "other words are another reason")
        self.assertEqual(passes(T + 900)["at"], T + 900, "a clock put back does not stop it")
        with self.booting(2, T + 1000):
            self.assertEqual(passes(T + 1010), {"version": 1, "at": T + 1010, "bootId": "boot-2", "reasons": [
                own("memory ran out again", T + 1010)]}, "a boot's first pass, whenever the last look was: nothing is carried over")
            self.agents([], mode="fail")
            self.assertEqual(passes(T + 1610)["at"], T + 1610, "it needs no `claude agents`")
            line = self.conf.read_text()
            self.conf.write_text("")
            self.assertEqual(passes(T + 2210)["reasons"], [], "its line is gone from capacity.conf, and so is what it said")
            self.assertEqual(len(ran.read_text().splitlines()), 6, "nothing is run")
            self.conf.write_text(line)
            self.assertEqual(passes(T + 2810)["reasons"], [own("memory ran out again", T + 2810)])
            says.unlink()
            self.assertEqual(passes(T + 3410)["reasons"], [], "one that fails claims nothing, nor what it said before")
        with mock.patch.object(capacity, "boot_id", return_value=None):
            self.at(T + 9000)
            capacity.pass_reasons()
        self.assertEqual(self.reasons()["at"], T + 3410, "the boot's id unknown: nobody could tell whose it is")

    @unittest.skipUnless(sys.platform == "darwin", "macOS's record")
    def test_the_pass_writes_the_update_that_waits_and_the_users_own_after_it(self):
        self.restart_env()
        self.conf.write_text("reason_cmd = echo memory ran out\n")
        self.updates(("27.3.1", "a"), first={"a": datetime(2026, 12, 21, 23, 8, 6)})
        self.assertEqual(self.cli("running", at=T).returncode, 0)
        self.assertEqual(self.reasons()["reasons"], [
            {"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": 1797894486.0},
            {"kind": "own", "why": "memory ran out", "since": T}])

    def test_the_boards_restart_reasons_fixture_is_what_the_pass_writes(self):
        self.restart_env()
        self.at(T)
        self.conf.write_text("reason_cmd = echo the network buffers are nearly full\n")
        self.updates(("27.3.1", "a"), first={"a": datetime(2026, 12, 21, 23, 8, 6)})
        with mock.patch.object(capacity.sys, "platform", "darwin"):
            capacity.pass_reasons()
        real, board = self.reasons(), fixture(REASONS_FIXTURE)
        self.assertEqual(shape(board), shape(real))  # change the fixture with the file, and the board with it
        told = lambda x: (x["version"], [(r["kind"], r["why"]) for r in x["reasons"]])
        self.assertEqual(told(board), told(real))

    def test_reason_cmd_runs_once_at_a_time_and_under_no_lock(self):
        self.restart_env()
        self.at(T)
        state, tries = self.claude / "capacity", self.tmp / "locks.py"
        tries.write_text("import fcntl, glob, sys\nfor path in [sys.argv[1] + '/.lock', *glob.glob(sys.argv[1] + '/*.lock')]:\n"
                         "    try:\n        fcntl.flock(open(path), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                         "    except BlockingIOError:\n        print(path)\nprint('looked')\n")
        self.conf.write_text(f"reason_cmd = {sys.executable} {tries} {state}\n")
        capacity.hold_restart([], True, {}, minutes=20)
        self.assertEqual(self.cli("running", at=T).returncode, 0)
        self.assertEqual([x["why"] for x in self.reasons()["reasons"]], ["looked"], "every lock of flowkit's is free meanwhile")
        self.assertEqual(sorted(p.name for p in state.glob("*.lock")), [".lock", "restart-hold.lock", "running.lock"])
        seen, answer = [], {"code": 0, "lines": ["memory ran out"], "why": ""}

        def check(command, own):  # while the user's command runs, another pass comes by
            seen.append(self.reasons())
            if len(seen) < 3:
                capacity.pass_reasons()
            return answer
        self.at(T + 600)
        waits = [{"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": None}]
        capacity.write_json(state / "restart-reasons.json", {**self.reasons(), "reasons": waits + self.reasons()["reasons"]})
        with mock.patch.object(capacity, "run_check", side_effect=check), mock.patch.object(capacity, "waiting_updates", return_value=waits):
            capacity.pass_reasons()
            self.assertEqual(seen, [{"version": 1, "at": T + 600, "bootId": "boot-1", "reasons": [
                *waits, {"kind": "own", "why": "looked", "since": T}]}], "one look, whoever comes by; a reader has the last one's until it is over")
            self.assertEqual(self.reasons()["reasons"], [*waits, {"kind": "own", "why": "memory ran out", "since": T + 600}])
            self.at(T + 1200)
            with open(state / ".lock", "w") as held:
                capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
                capacity.pass_reasons()
            self.assertEqual((len(seen), self.reasons()["at"]), (1, T + 600), "without the lock it is left to the next tick")
            real = capacity.read_reasons
            with mock.patch.object(capacity, "read_reasons", side_effect=[{}, real("boot-1") | {"at": T + 1200}]):
                capacity.pass_reasons()
            self.assertEqual(len(seen), 1, "another pass was first between its look at the file and the lock")

    def test_restart_check_says_why_a_restart_is_needed_and_its_verdict_does_not_ask(self):
        self.restart_env()
        path, goes = self.claude / "capacity" / "restart-reasons.json", [f"note · {GOES}"] if sys.platform == "darwin" else []
        path.parent.mkdir()
        found = {"version": 1, "at": T - 300, "bootId": "boot-1", "reasons": [
            {"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": None}, {"kind": "own", "why": "memory ran out", "since": T - 900}]}
        for reasons in (found["reasons"], []):
            path.write_text(json.dumps({**found, "reasons": reasons}))
            out, data = self.cli("restart-check", at=T), json.loads(self.cli("restart-check", "--json", at=T).stdout)
            self.assertEqual((out.returncode, data["verdict"], data["until"], data["reasons"]), (0, "safe", None, reasons), out.stderr)
            self.assertEqual(out.stdout.splitlines(), [
                "Restart: nothing is lost", "note · tmux's save is not checked: capacity.conf names no restore_check",
                *(f"reason · {x['why']}" for x in reasons)])
        for text in (json.dumps({**found, "bootId": "boot-0"}), json.dumps({**found, "version": 2}), "[]", "{"):
            path.write_text(text)
            self.assertEqual(json.loads(self.cli("restart-check", "--json", at=T).stdout)["reasons"], [], text)
        path.unlink()
        self.assertEqual(json.loads(self.cli("restart-check", "--json", at=T).stdout)["reasons"], [])
        self.assertFalse(path.exists(), "it writes nothing: the pass alone looks")

    def test_restart_check_writes_nothing(self):
        self.restart_machine()

        def files():
            return {str(p.relative_to(self.claude)): p.is_file() and (p.stat().st_mtime_ns, p.read_bytes())
                    for p in self.claude.rglob("*") if p.name != "login-check.json"}
        before = files()
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "777"}):
            for args in (["restart-check"], ["restart-check", "--json"]):
                self.assertEqual(self.cli(*args, at=T).returncode, capacity.RESTART_AFTER)
        self.assertEqual(files(), before, "no refresh, no status.json, no log line, no transcripts cache")
        self.assertEqual(json.loads((self.claude / "capacity" / "login-check.json").read_text()), {"answers": [
            {"config": None, "at": T, "loggedIn": True, "loginExpiresAt": stamped(T + 20 * 86400)},
            {"config": "/Users/me/.claude", "at": T, "loggedIn": True, "loginExpiresAt": stamped(T - 83 * 60)}]},
            "but what the logins answered: nothing of who is logged in")

    def cost_world(self, *names, transcripts=None, status="idle", conf="restore_cmd = /Users/me/bin/restore-sessions\n"):
        """Live sessions of those names, the first with pid 51000 and the id sid("0"), each in a tmux pane, idle
        unless `status` says otherwise, with the transcript lines given by name; the rows of `claude agents`."""
        self.restart_env()
        self.conf.write_text(conf)
        for folder in ("sessions", "projects/-repo"):
            (self.claude / folder).mkdir(parents=True)
        rows = []
        for n, name in enumerate(names):
            rows.append({"sessionId": sid(str(n)), "name": name, "cwd": "/w", "kind": "interactive", "pid": 51000 + n,
                         "status": status, "startedAt": int((T - 7200) * 1000)})
            (self.claude / "sessions" / f"{51000 + n}.json").write_text(json.dumps({"sessionId": sid(str(n)), "tmux": f"main:@{n}.%{n}"}))
            (self.claude / "projects" / "-repo" / f"{sid(str(n))}.jsonl").write_text(
                "".join(json.dumps(line) + "\n" for line in (transcripts or {}).get(name, [])))
        return rows

    def costs(self, rows, me=None):
        """The cost restart_check gives, and the notes with it, by session and by nobody."""
        data = capacity.restart_check(rows, {"sessionId": me}, t=T)
        return data["cost"], [x["why"] for row in data["sessions"] for x in row["reasons"]] + [
            x["why"] for x in data["notes"] if x.get("from") not in ("cost", "restore") and x["why"] != GOES]

    def test_restart_check_names_a_login_that_is_out_before_the_restart(self):
        rows = self.cost_world("a", "b", "c", "d", "old")
        self.configs({"0": None, "1": "/Users/me/.claude", "2": "/Users/me/.claude", "3": "/Users/me/.claude"})  # old keeps none
        self.agents(rows)
        self.login("unset", ends=T + 3 * 3600)
        self.login(".claude", ends=T - 83 * 60)
        with mock.patch.dict(os.environ, {"CLAUDE_PID": "1", "TZ": "UTC"}):
            out = self.cli("restart-check", "--json", at=T)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data["verdict"]), (0, "safe"), "a login moves neither the verdict nor the exit code")
        soon, gone = "06:20", "01:57"  # UTC; T is 03:20
        self.assertEqual([x["why"] for x in data["notes"] if x.get("from") == "login"], [
            f"the login of a expires at {soon}: type /login in it before the restart",
            f"the login of 3 sessions expired at {gone}: type /login in one of them (b) before the restart"], "two logins on one folder")
        self.assertEqual([(s["name"], s["why"]) for s in data["cost"]["byHand"]], [(n, f"its login expired at {gone}") for n in "bcd"],
                         "out, not soon out; of the session with no `config` nothing is claimed")
        self.assertEqual((data["cost"]["level"], data["cost"]["text"]), ("cut", "3 sessions need you after it (b, c, d)"))
        self.assertEqual((self.tmp / "asked").read_text().split(), ["unset", ".claude"], "asked once for each login")
        self.assertNotIn("example", out.stdout + (self.claude / "capacity" / "login-check.json").read_text().lower())

    def test_an_answer_about_a_login_is_kept_ten_minutes_and_one_that_says_out_one_minute(self):
        self.restart_env()
        asked = lambda: len((self.tmp / "asked").read_text().split())
        self.login("unset", ends=T + 20 * 86400)
        for at, n in ((0, 1), (590, 1), (601, 2), (300, 3)):  # the last: a clock set back
            self.assertEqual(capacity.login_answers([None], T + at), {None: (False, T + 20 * 86400)})
            self.assertEqual(asked(), n, at)
        self.login("work", ends=T - 60)
        for at, n in ((0, 4), (50, 4), (61, 5)):
            self.assertEqual(capacity.login_answers(["/x/work"], T + at), {"/x/work": (True, T - 60)})
            self.assertEqual(asked(), n, at)
        self.login("work", ends=T + 86400)  # after a /login
        self.assertEqual(capacity.login_answers(["/x/work"], T + 122), {"/x/work": (False, T + 86400)})

    def test_a_login_is_out_only_where_an_account_is_named_and_claimed_only_when_it_answers(self):
        self.restart_env()
        home, work = self.tmp / "home", self.tmp / "work"
        for folder in (home, work):
            folder.mkdir()
        (work / ".claude.json").write_text('{"oauthAccount": {"accountUuid": "u-1"}}')
        for name in ("unset", "work"):
            self.login(name, loggedin=False)
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            self.assertEqual(capacity.login_answers([None, str(work)], T), {None: (False, None), str(work): (True, None)},
                             "with no account it may be an API key that this process does not have")
        (self.tmp / "login-odd").write_text("echo not json\n")
        self.login("slow", more="sleep 30")
        with mock.patch.object(capacity, "LOGIN_WAIT", 0.5):
            started = time.time()
            self.assertEqual(capacity.login_answers(["/x/odd", "/x/slow", "/x/none"], T), {})
        self.assertLess(time.time() - started, 4, "side by side, and what it left goes with it")
        rows = self.cost_world("a", "b")
        self.configs({"0": str(work), "1": "/x/odd"})
        cost, notes = self.costs(rows)
        self.assertEqual((cost["text"], notes), ("1 session needs you after it (a)", [
            "the login of a is out: type /login in it before the restart"]))

    def test_restart_check_calls_a_command_what_its_call_said(self):
        long = "until curl -s http://localhost:8080/health | grep -q 'it is \"up\"'; do\n  printf 'not yet…\\012'; sleep 1; done"
        rows = self.cost_world("a", "b", transcripts={
            "a": [tool_use(T - 1200, "Bash", "t1", command="make all", description="Build · it\nall"), tool_result(T - 1200, "t1", backgroundTaskId="b1"),
                  tool_use(T - 900, "Bash", "t2", command=long), tool_result(T - 780, "t2", backgroundTaskId="b2"),
                  tool_use(T - 60, "Bash", "t3", command="npm test", description="Run the tests"),
                  tool_use(T - 60, "Bash", "t4", command="npm test -- --only=api", description="Run the API's tests")]})
        self.runs(60001, 51000, 1200, 600, "make all", "b1")  # moved to the background or started there: by its task's id
        self.runs(60002, 51000, 900, 600, long, "b2")
        self.runs(60004, 51000, 59, 55, "npm test -- --only=api", "x4")  # in the foreground, side by side: by its text
        self.runs(60003, 51000, 58, 55, "npm test", "x3")
        self.runs(60005, 51001, 700, 600, "npm test", "x5")  # b's transcript has none: another session's call is never taken
        cost = self.costs(rows)[0]
        self.assertEqual([(x["name"], x["title"], T - x["since"], x["what"]) for x in cost["lost"]], [
            ("a", "Build , it all", 1200, "command"), ("a", "until curl -s http://localhost:8080/health | grep -q 'it is…", 900, "command"),
            ("b", "a command", 700, "command"), ("a", "Run the API's tests", 59, "command"), ("a", "Run the tests", 58, "command")])
        self.assertEqual([x["why"] for x in cost["lost"][1:4]], [
            "\"until curl -s http://localhost:8080/health | grep -q 'it is…\", 15 minutes in, would have to start over",
            "a command, 11 minutes in, would have to start over", '"Run the API\'s tests", under a minute in, would have to start over'])

    def test_restart_check_reads_the_commands_and_agents_of_subagents(self):
        rows = self.cost_world("a", status="busy", transcripts={"a": [
            tool_use(T - 1500, "Agent", "t1", description="Check the build"), tool_use(T - 1500, "Agent", "t2"), tool_result(T - 1400, "t2")]})
        folder = self.claude / "projects" / "-repo" / sid("0") / "subagents"
        for path, lines in ((folder / "agent-1.jsonl", [tool_use(T - 1400, "Bash", "s1", command="make", description="Build in a subagent"),
                                                        tool_result(T - 1400, "s1", backgroundTaskId="b1")]),
                            (folder / "workflows" / "wf_1" / "agent-2.jsonl", [tool_use(T - 800, "Bash", "s2", command="make test", description="Test in one")]),
                            (folder / "agent-3.jsonl", [tool_use(T - 9000, "Bash", "s3", command="make test", description="Long over")])):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps({**line, "isSidechain": True}) + "\n" for line in lines))
        os.utime(folder / "agent-3.jsonl", (T - 9000, T - 9000))
        self.runs(60001, 51000, 1400, 600, "make", "b1")
        self.runs(60002, 51000, 790, 600, "make test", "x2")
        cost = self.costs(rows)[0]
        self.assertEqual([(x["what"], x["title"], T - x["since"]) for x in cost["lost"]], [
            ("agent", "Check the build", 1500), ("command", "Build in a subagent", 1400), ("command", "Test in one", 790)],
            "an agent in the foreground has no result yet")
        self.assertEqual(cost["text"], 'real work is lost: the agent "Check the build", 25 minutes in, would have to start over (a), and 2 more; '
                                       "1 session is cut off and carries on by itself (a)")

    def test_a_forked_skill_in_the_foreground_and_an_agent_at_a_prompt_are_work_too(self):
        rows = self.cost_world("a", "b", "c", "d", status="busy", transcripts={
            "a": [tool_use(T - 1200, "Skill", "t1", skill="code-review", args="xhigh")],
            "b": [tool_use(T - 900, "Agent", "t1", description="Port the tests")],
            "c": [tool_use(T - 30, "Skill", "t1", skill="queue"), tool_result(T - 30, "t1", success=True)],
            "d": [tool_use(T - 5000, "Agent", "t1", description="Cut off long ago")]})
        rows[1]["status"], rows[3]["status"] = "waiting", "idle"  # b's agent asks for a permission; d's never wrote its result
        cost = self.costs(rows)[0]
        self.assertEqual([(x["name"], x["what"], x["title"], T - x["since"]) for x in cost["lost"]],
                         [("a", "agent", "code-review", 1200), ("b", "agent", "Port the tests", 900)],
                         "a skill that runs in the session has its result at once; a forked one is an agent with none yet; an idle session runs none")
        self.assertEqual((cost["level"], [(s["name"], s["what"]) for s in cost["cut"]]), ("work", [("a", "turn"), ("b", "question"), ("c", "turn")]))

    def test_a_turn_that_is_over_while_a_subagent_s_command_runs_on_is_no_turn_to_wait_for(self):
        rows = self.cost_world("a", "b", status="busy")
        self.record(51000, sid("0"), "shell", (T - 600) * 1000)  # Claude Code's own record: the turn ended, a shell runs on
        self.runs(60001, 51000, 300, 100, "make", "x1")
        data, waits = capacity.restart_look(rows, {}, T)
        self.assertEqual(([s["name"] for s in data["cost"]["cut"]], [(w["name"], w["what"]) for w in waits]), (["b"], [("b", "turn"), ("a", "command")]),
                         "the command is what a restart hold waits for, and for an hour at most")
        self.assertIn("a finishes its turn", " ".join(x["why"] for row in data["sessions"] for x in row["reasons"]), "the verdict's rule is as it was")
        self.record(51000, sid("9"), "shell", (T - 600) * 1000)
        self.assertEqual([s["name"] for s in capacity.restart_look(rows, {}, T)[0]["cost"]["cut"]], ["a", "b"], "another session's record says nothing")

    def test_restart_check_tells_work_from_what_waits_or_serves(self):
        rows = self.cost_world("a", "b", transcripts={
            "a": [tool_use(T - 3000, "Bash", "t1", command="npm start", description="Start the server"), tool_result(T - 3000, "t1", backgroundTaskId="b1"),
                  tool_use(T - 3000, "Bash", "t2", command="npm test", description="Test"), tool_result(T - 3000, "t2", backgroundTaskId="b2")]})
        self.runs(60001, 51000, 3000, 49, "npm start", "b1")  # 50 minutes old: 50 s of CPU is work, 49 s is not
        self.runs(60002, 51000, 3000, 50, "npm test", "b2")
        self.runs(60003, 51000, 20, 0, "sleep 600", "x3")  # its shell alone took 0.05 s
        self.runs(60004, 51001, 3000, 3000, "tail -f log", None)  # a Monitor's shell writes to a pipe
        cost, notes = self.costs(rows)
        quiet = "stops (it uses next to no CPU: a wait, a server, or work done elsewhere)"
        self.assertEqual([x["title"] for x in cost["lost"]], ["Test"])
        self.assertEqual(notes, [f'a: "Start the server", 50 minutes old, {quiet}', f"a: a command, under a minute old, {quiet}",
                                 'a: "Test", 50 minutes in, would have to start over'], "never a Monitor's: the restore has it armed again")
        self.stdout_file.write_text(self.stdout_file.read_text().replace("60002 ", "60009 "))
        self.assertEqual(self.costs(rows)[0]["lost"], [], "a shell that ended before its stdout was asked")
        lines = [tool_use(T - 3000, "Monitor", "t4", command="tail -f log"), tool_result(T - 3000, "t4", taskId="m4")]
        (self.claude / "projects" / "-repo" / f"{sid('1')}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
        with mock.patch.object(capacity, "outputs", return_value=None):
            self.assertEqual([x["title"] for x in self.costs(rows)[0]["lost"]], ["Test"], "lsof did not answer: each is told by its text")

    def test_a_command_whose_shell_became_its_last_program_is_told_by_its_output_s_file(self):
        rows = self.cost_world("a", transcripts={"a": [tool_use(T - 1200, "Bash", "t1", command="cd app; sh serve.sh", description="Serve the app"),
                                                       tool_result(T - 1200, "t1", backgroundTaskId="b1")]})
        self.shells_file.write_text("60001 51000 20:00 9:00.00 sh serve.sh\n60002 51000 20:00 9:00.00 node mcp-server.js\n")
        self.stdout_file.write_text("60001 /private/tmp/claude-501/-Users-me-repo/x/tasks/b1.output\n60002 ->0x5f2c91\n")
        self.assertEqual([x["title"] for x in self.costs(rows)[0]["lost"]], ["Serve the app"], "no snapshot in its line; a server of the session's own is none")
        live = [{"name": "a", "sessionId": sid("0"), "pid": 51000, "path": None, "calls": ({}, [])}]
        table = capacity.processes()
        self.assertEqual([(title, since, name, front) for _, title, since, _, name, front in capacity.commands(live, table, T)],
                         [("a command", T - 1200, "b1", False)], "its id is its task's")
        front = {"tool": "Bash", "title": "Serve", "command": "sh serve.sh", "at": T - 1200}
        live[0]["calls"] = ({}, [front])
        self.assertEqual([x[4:] for x in capacity.commands(live, table, T)], [("b1", True)], "a call with no result yet: in the foreground")
        table[60003] = (51000, 1200.0, 540.0, f"/bin/zsh -c source {SNAPSHOT} && eval 'make all'")
        with mock.patch.object(capacity, "outputs", return_value=None):
            self.assertEqual([x[4:] for x in capacity.commands(live, table, T)], [(f"60003@{round(T - 1200)}", False)],
                             "with no stdout known, a shell Claude Code started, by its process")

    def test_restart_check_counts_what_the_asking_session_runs_but_not_its_turn(self):
        rows = self.cost_world("me", "b", status="busy", transcripts={"me": [
            tool_use(T - 700, "Agent", "t1", description="Look it up"), tool_result(T - 700, "t1", isAsync=True, agentId="a1"),
            tool_use(T - 650, "Bash", "t2", command="make", description="Build"), tool_result(T - 650, "t2", backgroundTaskId="b2"),
            tool_use(T - 5, "Bash", "t3", command="flowkit-capacity restart-check", description="Ask")]})
        self.runs(60002, 51000, 650, 600, "make", "b2")
        self.runs(60003, 51000, 5, 3, "flowkit-capacity restart-check", "x3")
        with self.shells_file.open("a") as f:
            f.write(f"{os.getpid()} 60103 00:01 0:02.00 python3 capacity.py restart-check\n")  # this very process
        cost, notes = self.costs(rows, me=sid("0"))
        self.assertEqual([(x["name"], x["title"]) for x in cost["lost"]], [("me", "Look it up"), ("me", "Build")],
                         "not the command it runs in")
        self.assertEqual([s["name"] for s in cost["cut"]], ["b"])
        self.assertIn('me: "Build", 10 minutes in, would have to start over', notes)
        self.assertEqual([s["name"] for s in self.costs(rows)[0]["cut"]], ["b", "me"], "asked from outside, both are cut off")

    def test_the_cpu_of_a_command_counts_its_children_that_ended(self):
        burn = f"{sys.executable} -c 'import time\nwhile time.process_time() < 0.6: pass'"
        out = self.tmp / "tasks" / "b77.output"
        out.parent.mkdir()
        with open(out, "w") as f:
            shell = subprocess.Popen(["sh", "-c", f"{burn}; echo over; sleep 30"], stdout=f, start_new_session=True)
        self.addCleanup(lambda: (os.killpg(shell.pid, signal.SIGKILL), shell.wait()))
        piped = subprocess.Popen(["sleep", "30"], stdout=subprocess.PIPE)
        self.addCleanup(lambda: (piped.kill(), piped.wait(), piped.stdout.close()))
        deadline = time.time() + 20
        while "over" not in out.read_text() and time.time() < deadline:
            time.sleep(0.05)
        table = capacity.processes()
        parent, age, used, command = table[shell.pid]
        self.assertEqual((parent, command.split()[0]), (os.getpid(), "sh"))
        self.assertLess(used, 0.5, "ps has its own time alone")
        self.assertGreater(age, -1)
        self.assertGreaterEqual(capacity.ended_cpu(shell.pid), 0.5)
        self.assertEqual(capacity.ended_cpu(self.gone()), 0.0)
        where = capacity.outputs([shell.pid, piped.pid, self.gone()])
        self.assertEqual(sorted(where), sorted([shell.pid, piped.pid]), "one that ended is not in it")
        self.assertEqual(capacity.TASK_OUTPUT.search(where[shell.pid]).group(1), "b77")
        self.assertIsNone(capacity.TASK_OUTPUT.search(where[piped.pid]))

    def test_ps_times_are_read_in_each_form(self):
        self.assertEqual([capacity.ps_seconds(x) for x in ("00:07", "05:00", "02:05:54", "1-00:00:01", "820:12.34", "0:00,10")],
                         [7, 300, 7554, 86401, 49212.34, 0.1])

    def test_a_launch_in_no_queue_and_staged_devices_are_real_work(self):
        rows = self.cost_world("a", "b")
        ps, alive, queued = self.tmp / "ps.txt", self.sleeper(), self.sleeper()
        state = self.claude / "capacity"
        for sub in ("launching", "resources", "queue"):
            (state / sub).mkdir(parents=True)
        for pid, name in ((alive, "a-s2"), (queued, "a-s3")):
            marker = state / "launching" / f"{pid}.json"
            marker.write_text(json.dumps({"tree": "/w", "story": "", "name": name}))
            os.utime(marker, (T - 40, T - 40))
        (state / "queue" / "4.json").write_text(json.dumps({"story": "", "name": "a-s3", "flight": {"pid": queued, "at": T - 40}}))
        ps.write_text("61001 python3 /x/bin/flowkit-spawn --name solo --single\n61002 python3 /x/bin/flowkit-spawn --from-queue 7 --name a-s4\n")
        cost = self.costs(rows)[0]
        self.assertEqual((cost["level"], [(x["name"], x["what"], x["since"]) for x in cost["lost"]]),
                         ("work", [("a-s2", "launch", T - 40), ("solo", "launch", None)]), "one the queue holds is launched again")
        self.assertEqual(cost["text"], "real work is lost: the launch, which is in no queue, would have to be started again (a-s2), and 1 more")
        self.assertEqual([x["name"] for x in self.costs([*rows, {**rows[1], "sessionId": sid("9"), "name": "solo", "pid": 51009}])[0]["lost"]],
                         ["a-s2"], "one whose session is up already is not lost")
        ps.write_text("")
        (state / "launching" / f"{alive}.json").unlink()
        self.story("demo.tests", "- login on the phone · !1 · ios · ready · \n")
        lease = {"session": sid("1"), "name": "b", "story": "", "tree": "/w", "why": "take", "taken": T - 300, "purpose": "you", "phase": "ready",
                 "readyAt": T - 200, "readyUntil": T + 900, "serves": [{"queue": "demo", "item": "login on the phone", "readyAt": T - 200}]}
        for name in ("simulator", "backend"):
            (state / "resources" / f"{name}.json").write_text(json.dumps(lease))
        cost, notes = self.costs(rows)
        self.assertEqual((cost["level"], [(x["name"], x["what"], x["title"], x["since"]) for x in cost["lost"]]),
                         ("work", [("b", "staged", "login on the phone", T - 200)]), "once, whatever it holds")
        self.assertEqual(cost["text"], "real work is lost: what is staged for your test (login on the phone) would have to be set up again (b)")
        self.assertIn("b: what is staged for your test (login on the phone) would have to be set up again", notes)

    def tmux_cmd(self, command=""):
        """handoff.conf names this restore of the user's as what starts tmux, or none."""
        self.conf.with_name("handoff.conf").write_text(f"tmux_cmd={command}\n" if command else "")
        capacity.beside.cache_clear()
        self.addCleanup(capacity.beside.cache_clear)

    def test_restart_check_says_who_needs_you_after_the_restart(self):
        rows = self.cost_world("bg", "loose", "x-report", "fine", conf="")
        rows[0]["kind"] = "background"
        for n in (1, 2):
            (self.claude / "sessions" / f"{51000 + n}.json").write_text(json.dumps({"sessionId": sid(str(n))}))
        for why in ("how it was started is not known", "capacity.conf names no restore_cmd"):
            self.assertEqual([(s["name"], s["why"]) for s in self.costs(rows)[0]["byHand"]], [
                ("bg", "it runs in the background"), ("fine", why), ("loose", "it runs in no tmux pane")],
                "a reporter does not: its story's next launch starts one")
            self.tmux_cmd("/Users/me/bin/start-tmux")
        self.tmux_cmd()
        capacity.write_json(capacity.lines_path(), {"version": 1, "sessions": {sid("3"): {"flags": []}}})
        self.assertEqual([s["name"] for s in self.costs(rows)[0]["byHand"]], ["bg", "loose"], "flowkit's own way brings it back")
        capacity.write_json(capacity.lines_path(), {"version": 1, "sessions": {sid("3"): {"flags": [], "lost": ["--future"]}}})
        self.assertEqual([(s["name"], s["why"]) for s in self.costs(rows)[0]["byHand"]][1],
                         ("fine", "it was started with --future, which flowkit cannot give it again"), "as its restore will say")
        capacity.lines_path().unlink()
        self.conf.write_text("restore_cmd = /Users/me/bin/restore-sessions\n")
        for row in rows:
            row["status"] = "waiting"
        cost = self.costs(rows)[0]
        self.assertEqual(([s["name"] for s in cost["byHand"]], [(s["name"], s["what"]) for s in cost["cut"]], cost["level"]),
                         (["bg", "loose"], [("fine", "question")], "cut"))
        (self.claude / "sessions" / "51003.json").write_text('{"sessionId": ')  # Claude Code writes it in place
        self.assertEqual([s["name"] for s in self.costs(rows)[0]["byHand"]], ["bg", "loose"], "a record met half-written claims nothing")
        with mock.patch.object(capacity, "processes", return_value=None):
            cost = self.costs(rows)[0]
        self.assertEqual((cost["level"], cost["text"]), ("unknown", "not known (ps did not answer)"))

    def test_the_cost_in_one_sentence(self):
        who = lambda names, **more: [{"name": n, **more} for n in names]
        lost = lambda what, title, minutes, name="demo-s2": {"name": name, "what": what, "title": title, "since": T - minutes * 60}

        def said(cut=(), work=(), by_hand=()):
            for x in work:
                x["why"] = capacity.lost_words(x, T)
            heavy = [x for x in work if T - x["since"] >= capacity.LOST_AFTER]
            return capacity.cost_text(heavy, list(cut), list(work), list(by_hand), T)
        turn, asks, suite = who("abc", what="turn"), who("d", what="question"), lost("command", "Run the E2E suite", 40)
        for sentence, given in {
            "nothing is lost": {},
            "3 sessions are cut off and carry on by themselves (a, b, c)": {"cut": turn},
            "1 session is cut off and carries on by itself (a)": {"cut": turn[:1]},
            "3 sessions are cut off and carry on by themselves (a, b, c); 1 loses its open question (d); 2 need you after it (e, f)":
                {"cut": turn + asks, "by_hand": who("ef")},
            "1 session loses its open question (d)": {"cut": asks},
            "2 sessions lose their open questions (d, e)": {"cut": who("de", what="question")},
            "1 session needs you after it (e)": {"by_hand": who("e")},
            "7 sessions need you after it (e, f, g, h, i and 2 more)": {"by_hand": who("efghijk")},
            'real work is lost: "Run the E2E suite", 40 minutes in, would have to start over (demo-s2)': {"work": [suite]},
            'real work is lost: "Run the E2E suite", 40 minutes in, would have to start over (demo-s2), and 2 more; '
            "3 sessions are cut off and carry on by themselves (a, b, c); 2 commands under 10 minutes old start over":
                {"cut": turn, "work": [suite, lost("agent", "Review", 12), lost("command", "x", 10), lost("command", "y", 9), lost("command", "z", 0)]},
            "1 command under 10 minutes old starts over": {"work": [lost("command", "x", 9)]},
            "2 commands, 1 agent and 1 workflow under 10 minutes old start over":
                {"work": [lost("command", "x", 9), lost("agent", "x", 8), lost("workflow", "x", 7), lost("command", "x", 6)]},
            "real work is lost: an agent, 3 hours in, would have to start over (a-coord)": {"work": [lost("agent", "an agent", 200, "a-coord")]},
        }.items():
            self.assertEqual(said(**given), sentence)
        self.assertEqual([capacity.lasted(s) for s in (0, 59, 60, 7199, 7200, 86400)],
                         ["under a minute", "under a minute", "1 minute", "119 minutes", "2 hours", "24 hours"])

    def sessions_world(self):
        """Six live sessions for the tick's pass: coord-1's and slice-1's turns are over with only
        watches open (a Monitor; a Monitor and a cron that fires once, later), work-1's with a
        background command beside its Monitor, deep-1 is in a turn though a Monitor of its runs,
        bg-1 runs in the background and idle-1 is idle; each with Claude Code's record of its process,
        and the shells each runs (a Monitor's, a background command's)."""
        self.restart_env()
        for i, pid in enumerate((52001, 52002, 52003, 52003, 52004)):
            self.runs(60000 + i, pid, 500, 1, "watch", None)
        (self.claude / "sessions").mkdir()
        folder = self.claude / "projects" / "-repo"
        folder.mkdir(parents=True)
        rows = []
        lines = {"c": [tool_use(T - 500, "Monitor", "t1"), tool_result(T - 500, "t1", taskId="m1"), ended_turn(T - 400)],
                 "s": [tool_use(T - 500, "Monitor", "t2"), tool_result(T - 500, "t2", taskId="m2"),
                       tool_use(T - 450, "CronCreate", "t3"), tool_result(T - 450, "t3", id="c3", nextFireAt=(T + 600) * 1000),
                       ended_turn(T - 400)],
                 "w": [tool_use(T - 500, "Monitor", "t4"), tool_result(T - 500, "t4", taskId="m4"),
                       tool_use(T - 450, "Bash", "t5"), tool_result(T - 450, "t5", backgroundTaskId="b5"), ended_turn(T - 400)],
                 "d": [tool_use(T - 500, "Monitor", "t6"), tool_result(T - 500, "t6", taskId="m6"), tool_use(T - 10, "Bash", "t7")]}
        for name, c, pid, status, kind, record in (
                ("coord-1", "c", 52001, "busy", "interactive", "shell"), ("slice-1", "5", 52002, "busy", "interactive", "shell"),
                ("work-1", "6", 52003, "busy", "interactive", "shell"), ("deep-1", "d", 52004, "busy", "interactive", "busy"),
                ("bg-1", "b", 52005, "busy", "background", "shell"), ("idle-1", "1", 52006, "idle", "interactive", "idle")):
            rows.append({"id": sid(c)[:8], "sessionId": sid(c), "name": name, "cwd": "/w/app", "kind": kind, "status": status,
                         "pid": pid, "startedAt": int((T - 3600) * 1000)})
            self.record(pid, sid(c), record, 53000 + pid - 52000)
            key = {"5": "s", "6": "w"}.get(c, c)
            (folder / f"{sid(c)}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines.get(key, [ended_turn(T - 900)])))
        return rows

    def record(self, pid, session, status, at):
        """Claude Code's record of a session's process, as ~/.claude/sessions/<pid>.json holds it."""
        (self.claude / "sessions" / f"{pid}.json").write_text(json.dumps(
            {"pid": pid, "sessionId": session, "status": status, "statusUpdatedAt": at, "tmux": f"main:@1.%{pid - 52000}"}))

    def test_the_pass_keeps_the_work_of_a_session_whose_turn_is_over(self):
        rows = self.sessions_world()
        data = capacity.pass_running(rows, T)
        self.assertEqual({k: ([w[0] for w in e["work"]], [w[0] for w in e["watches"]], e["shells"])
                          for k, e in data["background"].items()},
                         {"52001": (["monitor"], ["monitor"], 1), "52002": (["monitor", "cron"], ["monitor", "cron"], 1),
                          "52003": (["monitor", "bash"], [], 2)},
                         "deep-1 is in a turn, bg-1 in the background, idle-1 idle: none is looked at")
        self.assertEqual((data["background"]["52001"]["session"], data["background"]["52001"]["statusAt"]), (sid("c"), 53001))
        self.assertEqual([(s["name"], s["pid"], s["pane"]) for s in data["running"]],
                         [("coord-1", 52001, "main:@1.%1"), ("slice-1", 52002, "main:@1.%2"), ("work-1", 52003, "main:@1.%3"),
                          ("deep-1", 52004, "main:@1.%4"), ("idle-1", 52006, "main:@1.%6")])
        self.assertEqual(json.loads(capacity.running_path().read_text()), data)
        kept = json.loads(json.dumps(data))
        kept["background"]["52001"]["work"] = [["monitor", "kept", None, None]]
        capacity.write_json(capacity.running_path(), kept)
        with mock.patch.object(capacity.transcript_reader(), "since", side_effect=AssertionError("read")):
            again = capacity.pass_running(rows, T + 15)
        self.assertEqual(again["background"]["52001"]["work"], [["monitor", "kept", None, None]], "its record as it was: no read")
        self.runs(61009, 52001, 60, 1, "make test", "b9")
        self.assertEqual(capacity.pass_running(rows, T + 20)["background"]["52001"]["watches"], [],
                         "a second shell beside its one Monitor, a subagent's command: work")
        self.record(52001, sid("c"), "shell", 53501)
        self.assertEqual(capacity.pass_running(rows, T + 30)["background"]["52001"]["work"], [["monitor", "m1", T - 500, None]],
                         "a record that moved: read again")
        moving = lambda path, start: self.record(52001, sid("c"), "shell", 53601) or []
        with mock.patch.object(capacity.transcript_reader(), "since", side_effect=moving):
            self.record(52001, sid("c"), "shell", 53600)
            self.assertNotIn("52001", capacity.pass_running(rows, T + 40)["background"], "it moved while it was read: no entry")
        self.record(52001, sid("x"), "shell", 53700)
        self.assertNotIn("52001", capacity.pass_running(rows, T + 45)["background"], "a record of another session's is none")
        with open(capacity.state_dir() / "running.lock", "w") as held:
            capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
            self.assertIsNone(capacity.pass_running(rows, T + 50), "another pass at work: this one writes nothing")
        self.agents(rows, mode="fail")
        self.assertEqual(self.cli("running", at=T + 60).returncode, 0)
        self.assertEqual(json.loads(capacity.running_path().read_text())["at"], T + 45, "claude agents unknown: nothing written")

    def booting(self, n, at):
        """The machine as it is after its nth boot, at `at`: the boot's id and time."""
        return mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_BOOT_ID": f"boot-{n}", "FLOWKIT_CAPACITY_BOOT": str(at)})

    def last(self, *rows):
        """The record of logins as macOS's `last -y` prints it, the newest first: each (who, when it began, its end as
        printed, "" for a login that runs), or (None, the time of a boot)."""
        day = lambda t: time.strftime("%a %b %e %Y %H:%M", time.localtime(t))
        self.last_file.write_text("".join(
            f"{'reboot time':<42} {day(row[1])} \n" if row[0] is None else
            f"{row[0]:<10} {'console':<8} {'':<22} {day(row[1])} " + (f"- {row[2]} (4+20:18)\n" if row[2] else "  still logged in\n")
            for row in rows) + "\nwtmp begins Sun Dec  6 16:49 \n")

    ME = pwd.getpwuid(os.getuid()).pw_name

    def test_a_boot_was_prepared_when_a_hold_with_a_limit_stood_at_the_last_pass_and_the_login_ended_in_order(self):
        rows = self.sessions_world()
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        capacity.pass_running(rows, T + 15)
        path = self.claude / "capacity" / "restart-hold"
        hold, boot = self.hold(), T + 640  # 40 seconds into its minute, as the login after it is 50 into the same one
        now_, before, ended = (self.ME, T + 650, ""), (self.ME, T - 80000, "21:35"), "a time as its end"

        def turn(*logins, hold=hold, **boots):
            path.unlink(missing_ok=True)
            if hold:
                capacity.write_json(path, hold)
            if logins:
                self.last(*logins)
            capacity.write_json(capacity.running_path(), last)
            with self.booting(2, boot), mock.patch.dict(os.environ, boots):
                read = capacity.running_read([], T + 700)["before"]["prepared"]
                data = capacity.pass_running([], T + 700)
                self.assertEqual(read, data["before"]["prepared"], "whoever turns it")
                self.assertEqual(capacity.pass_running([], T + 715)["before"]["prepared"], read, "and it stays so in this boot")
            return read

        last = capacity.read_running()
        self.assertIs(turn(now_, (None, boot), before), True, ended)
        self.assertIs(turn((self.ME, T + 760, ""), (None, boot), before), True, "a login minutes after the boot")
        self.assertIs(turn(now_, (None, boot), (self.ME, T - 80000, "shutdown")), True, "a shutdown from a shell, with no logout")
        self.assertIs(turn(now_, (None, boot), (self.ME, T - 80000, "crash")), False)
        self.assertIs(turn(now_, (None, boot), (self.ME, T - 80000, "")), False, "no end is told: the record misses the boot")
        self.assertIs(turn(now_, (None, boot), before, (self.ME, T - 90000, "crash")), True, "the newest before the boot")
        self.assertIs(turn(now_, (None, boot), (self.ME, T - 80000, "crash"), (self.ME, T - 90000, "09:12")), False, "that one alone")
        self.assertIs(turn(now_, (None, boot), ("somebody", T - 70000, "crash"), before), True, "the user's own")
        self.assertIs(turn(now_, (None, boot), ("somebody", T - 70000, "21:35"), (self.ME, T - 80000, "crash")), False)
        # an update starts the record anew: another build says so in its place
        self.assertIs(turn(now_, (None, boot)), False, "no login before the boot is on record")
        self.assertIs(turn(now_, (None, boot), FLOWKIT_CAPACITY_OS="26C91"), True, "the system was updated")
        with mock.patch.object(capacity, "system_build", return_value=None):
            self.assertIs(turn(now_, (None, boot)), False, "a build that cannot be read is no other build")
        self.assertIs(turn(now_, (None, boot), hold={**hold, "os": None}, FLOWKIT_CAPACITY_OS="26C91"), False)
        # an answer that cannot be read
        for text in ("", "last: illegal option -- y\n", f"{self.ME}  console  yesterday\n",
                     f"{self.ME}   console            Wod Dez  9 2026 01:17 - 21:35 (4+20:18)\n"):
            self.last_file.write_text(text)
            self.assertIs(turn(), False, text)
        self.assertIs(turn(FLOWKIT_CAPACITY_LAST=str(self.tmp / "none")), False)
        with mock.patch.object(capacity, "booted", return_value=None):
            self.assertIs(turn(now_, (None, boot), before), False, "the boot's time unknown")
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_LAST": ""}), mock.patch.object(
                capacity.subprocess, "run", return_value=mock.Mock(stdout=self.last_file.read_text())) as asked:
            self.assertTrue(capacity.login_ended(boot))
        self.assertEqual((asked.call_args[0][0], asked.call_args[1]["env"]["LC_ALL"]), (["last", "-y"], "C"))
        # and a hold that did not get ready for this restart: none, a plain one, another boot's, one that was over
        order = (now_, (None, boot), before)
        for other in (None, {"at": T, "by": "you"}, {**hold, "bootId": "boot-0"}, {**hold, "bootId": None}, {**hold, "until": T + 15},
                      {**hold, "until": None}, {**hold, "limit": None}, {k: v for k, v in hold.items() if k != "until"}):
            self.assertIs(turn(*order, hold=other), False, other)
        self.assertIs(turn(*order, hold={**hold, "until": T + 16}), True, "over before the boot, but not at the last pass")

    def test_the_drain_leaves_a_hold_from_before_the_boot_to_the_pass_that_reads_it(self):
        rows = self.sessions_world()
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        capacity.pass_running(rows, T + 15)
        self.last((self.ME, T + 760, ""), (None, T + 600), (self.ME, T - 80000, "21:35"))
        path = self.claude / "capacity" / "restart-hold"
        with self.booting(2, T + 600):
            capacity.void_hold(T + 700)
            self.assertTrue(path.exists(), "the first tick's drain came before its pass")
            self.assertIsNone(capacity.restart_hold(T + 700), "it holds nothing meanwhile")
            self.assertIs(capacity.pass_running([], T + 701)["before"]["prepared"], True)
            capacity.void_hold(T + 715)
            self.assertFalse(path.exists(), "read: it goes")
        self.assertEqual([(e["state"], e["t"]) for e in self.log_events() if e["event"] == "restart-hold"], [("on", T), ("void", T + 715)])
        with self.booting(3, T + 900):  # the machine went down while they came back
            self.assertIs(capacity.pass_running([], T + 1000)["before"]["prepared"], False, "one preparation, one restart")
        capacity.hold_restart(rows, True, {}, minutes=20)
        with self.booting(4, T + 2000), mock.patch.object(capacity, "read_running", return_value={}):
            capacity.void_hold(T + 2100)
            self.assertFalse(path.exists(), "with no running.json there is nothing to wait for")

    def test_a_boot_nobody_logged_in_at_uses_up_no_preparation(self):
        rows = self.sessions_world()
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        capacity.pass_running(rows, T + 15)  # boot-2, an update's own, ran no tick
        self.last((self.ME, T + 1300, ""), (None, T + 1200), (None, T + 600), (self.ME, T - 80000, "21:35"))
        with self.booting(3, T + 1200):
            capacity.void_hold(T + 1310)
            self.assertIs(capacity.pass_running([], T + 1311)["before"]["prepared"], True)

    def test_a_new_boot_turns_who_ran_into_before_and_the_pass_keeps_who_came_back(self):
        rows = self.sessions_world()
        live = lambda *names: [r for r in rows if r["name"] in names]
        first = capacity.pass_running(rows, T)
        self.assertEqual((first["bootId"], first["boot"], first["gone"], first["before"], first["back"]),
                         ("boot-1", T - 86400, [], None, {}))
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_BOOT": str(T - 86400 + 30)}):
            self.assertIsNone(capacity.pass_running(rows, T + 15)["before"], "a boot time the clock moved: the same boot id")
        afresh = {**live("coord-1")[0], "id": sid("e")[:8], "sessionId": sid("e"), "pid": 52007}  # coord-1 started anew
        with self.booting(2, T + 600):
            data = capacity.pass_running(live("idle-1"), T + 700)
            self.assertEqual((data["bootId"], data["before"]["at"], data["back"], data["gone"]),
                             ("boot-2", T + 15, {sid("1"): sid("1")}, []), "the turning pass: idle-1 runs again")
            self.assertEqual([(s["name"], s["pane"], s["seen"], s["until"]) for s in data["before"]["sessions"]],
                             [(name, f"main:@1.%{n}", T + 15, T + 600 + 86400) for name, n in (
                                 ("coord-1", 1), ("slice-1", 2), ("work-1", 3), ("deep-1", 4), ("idle-1", 6))])
            capacity.pass_running(live("idle-1") + [afresh], T + 715)
            data = capacity.pass_running([], T + 730)
            self.assertEqual(data["back"], {sid("1"): sid("1"), sid("c"): sid("e")},
                             "back by its id, else as the session of its name in its folder; live now or not")
            self.assertEqual([s["name"] for s in capacity.missing(data, live("deep-1"), T + 730)], ["slice-1", "work-1"])
            self.assertEqual(capacity.missing(data, [], T + 600 + capacity.RESTORE_HOURS * 3600 + 1), [], "a day on: none")
        with self.booting(3, T + 9000):
            data = capacity.pass_running(live("slice-1"), T + 9100)
        self.assertEqual((data["before"]["at"], data["back"]), (T + 730, {sid("5"): sid("5")}))
        self.assertEqual([(s["name"], s["id"], s["until"]) for s in data["before"]["sessions"]],
                         [("idle-1", sid("1"), T + 9000 + 86400), ("coord-1", sid("e"), T + 9000 + 86400),
                          ("slice-1", sid("5"), T + 600 + 86400), ("work-1", sid("6"), T + 600 + 86400),
                          ("deep-1", sid("d"), T + 600 + 86400)],
                         "a second boot: those that left just before the last pass, then those of the first not back "
                         "yet, each looked for a day after its own boot")
        self.assertEqual([s["name"] for s in capacity.missing(data, [], T + 600 + 86400 + 1)], ["idle-1", "coord-1"])

    def test_the_turn_gives_each_session_from_before_the_boot_its_role_and_a_slice_its_story(self):
        rows = self.sessions_world()
        rows[3]["name"] = "demo-report"
        rows.append({**rows[5], "id": sid("9")[:8], "sessionId": sid("9"), "name": "", "cwd": "/w/loose", "pid": 52009})
        capacity.pass_running(rows, T)
        self.story("demo", "> launched coord-1 · 2026-12-10 03:00 · by you\n> launched slice-1 · 2026-12-10 03:05 · by coord-1\n"
                           "> launched demo-report · 2026-12-10 03:00 · by coord-1\n")
        board = self.claude / "coordination" / "epic.md"
        board.parent.mkdir()
        board.write_text("# epic\nCoordinator: `work-1` · 2026-12-10\nCoordinator: `` · 2026-12-10\n")
        self.assertEqual(capacity.coordinators(), {"work-1", ""}, "a board's line with no name holds the empty one")
        with self.booting(2, T + 600):
            data = capacity.pass_running([], T + 700)
        self.assertEqual({s["name"]: (s["role"], s["story"]) for s in data["before"]["sessions"]}, {
            "coord-1": ("coordinator", None), "slice-1": ("slice", "demo"), "work-1": ("coordinator", None),
            "demo-report": ("reporter", None), "idle-1": ("one-off", None), "": ("one-off", None)},
            "a coordinator a story file names stays one; a reporter too; an empty name is a one-off whatever a board says")
        self.assertEqual({s["name"]: s["kind"] for s in capacity.restart_check(rows, {}, t=T)["sessions"]}, {
            "coord-1": "coordinator", "slice-1": "slice", "work-1": "coordinator", "demo-report": "reporter", "bg-1": "one-off",
            "idle-1": "one-off", sid("9")[:8]: "one-off"}, "restart-check's rule is the same")
        (self.claude / "stories" / "demo.md").unlink()
        board.unlink()
        data["before"]["sessions"] = [{k: v for k, v in s.items() if k not in ("role", "story")} if s["name"] == "work-1" else s
                                      for s in data["before"]["sessions"]]  # as a turn of 0.37.0 wrote it
        capacity.write_json(capacity.running_path(), data)
        with self.booting(3, T + 2000):
            data = capacity.pass_running([], T + 2100)
            gone = capacity.missing(data, [], T + 2100)
        self.assertEqual({s["name"]: (s["carried"], s["role"], s["story"]) for s in data["before"]["sessions"]
                          if s["name"] in ("slice-1", "work-1")}, {"slice-1": (True, "slice", "demo"), "work-1": (True, "one-off", None)},
                         "a carried session keeps the role its own turn gave it; one with none gets one now")
        self.assertEqual([(s["name"], s["role"], s["story"]) for s in map(capacity.restore_view, gone) if s["name"] in ("slice-1", "coord-1")],
                         [("coord-1", "coordinator", None), ("slice-1", "slice", "demo")], "restore tells them as the turn gave them")

    def test_the_boards_running_fixture_is_what_the_pass_writes(self):
        rows = self.sessions_world()
        live = lambda *names: [r for r in rows if r["name"] in names]
        capacity.pass_running(rows, T)
        with self.booting(2, T + 600):
            capacity.pass_running(live("coord-1", "idle-1", "deep-1"), T + 700)
            capacity.put_aside(T + 710)
            data = capacity.pass_running(live("coord-1", "idle-1"), T + 715)  # deep-1 is gone in this boot
        self.assertTrue(data["background"] and data["gone"] and data["before"] and data["back"])
        board = fixture(RUNNING_FIXTURE)
        self.assertEqual(board["version"], capacity.RUNNING_VERSION)
        self.assertEqual(shape(keyed(board)), shape(keyed(data)))  # change the fixture with the schema, and the board with it

    def lined(self, rows, *names):
        """sessions_world()'s sessions with nobody's restore_cmd, those of `names` filed by their own start in flowkit/sessions.json;
        restore.py's line() stands in, and what it was asked is returned."""
        self.conf.write_text("")
        capacity.beside.cache_clear()
        self.addCleanup(capacity.beside.cache_clear)
        path = self.claude / "flowkit" / "sessions.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"places": {}, "sessions": {r["sessionId"]: {
            "pid": r["pid"], "story": "demo", "adhoc": False, "workspace": "shop", "launched": True} for r in rows if r["name"] in names}}))
        asked, beside = [], capacity.beside
        line = types.SimpleNamespace(line=lambda r: asked.append(r["name"]) or {"flags": ["--chrome"], "called": False, "connected": False})
        patch = mock.patch.object(capacity, "beside", lambda name: line if name == "restore" else beside(name))
        patch.start()
        self.addCleanup(patch.stop)
        return asked

    def test_a_pass_keeps_how_each_session_in_a_tmux_pane_was_started_and_whose_it_is(self):
        rows = self.sessions_world()
        asked, coord, slice_ = self.lined(rows, "slice-1"), sid("c"), sid("5")
        (self.claude / "sessions" / "52006.json").write_text(json.dumps({"sessionId": sid("1"), "status": "idle"}))  # idle-1 is in no pane
        data = capacity.pass_running(rows, T)
        lines = capacity.read_lines()
        self.assertEqual((data["way"], data["command"], sorted(asked)), ("flowkit", False, ["coord-1", "deep-1", "slice-1", "work-1"]))
        self.assertEqual(lines[slice_], {"process": [52002, int((T - 3600) * 1000)], "flags": ["--chrome"], "called": False, "connected": False, "named": False,
                                         "remote": False, "claim": {"story": "demo", "adhoc": False, "workspace": "shop", "role": "", "launched": True}})
        self.assertFalse(lines[coord]["claim"]["launched"], "nobody filed it: it is its user's")
        self.assertEqual(capacity.lines_path().stat().st_mode & 0o777, 0o600, "a command line can hold a key")
        asked.clear()
        doc = json.loads((self.claude / "flowkit" / "sessions.json").read_text())
        doc["sessions"][coord] = {**doc["sessions"][slice_], "pid": 52001, "role": "coordinator"}
        doc["sessions"][slice_]["pid"] = 4242
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps(doc))
        capacity.pass_running(rows, T + 60)
        lines = capacity.read_lines()
        self.assertEqual((asked, lines[coord]["claim"]["role"], lines[slice_]["claim"]["launched"]), ([], "coordinator", False),
                         "a process is asked once, whose it is at each pass, and an entry of another process says nothing of this one")
        rows[1]["pid"], rows[1]["startedAt"] = 52009, int(T * 1000)
        self.record(52009, slice_, "idle", 53009)
        capacity.pass_running(rows, T + 120)
        self.assertEqual((asked, capacity.read_lines()[slice_]["process"][0]), (["slice-1"], 52009), "taken up again in another process")

    def test_how_a_session_was_started_is_kept_while_it_may_come_back_and_not_for_somebody_with_a_restore_of_their_own(self):
        rows = self.sessions_world()
        self.lined(rows)
        capacity.pass_running(rows, T)
        capacity.pass_running(rows[1:], T + 60)
        self.assertIn(sid("c"), capacity.read_lines(), "it left a minute ago")
        capacity.pass_running(rows[1:], T + 60 + capacity.GONE)
        self.assertNotIn(sid("c"), capacity.read_lines(), "it left for good")
        with self.booting(2, T + 1000):
            capacity.pass_running([], T + 1100)
            self.assertEqual(len(capacity.read_lines()), 4, "all are missing after the boot")
            capacity.pass_running([], T + 1000 + 25 * 3600)
            self.assertEqual(capacity.read_lines(), {}, "a day later nobody looks for them")
            capacity.pass_running(rows, T + 1100 + 25 * 3600)
            self.assertTrue(capacity.lines_path().exists())
            self.conf.write_text("restore_cmd = /Users/me/bin/restore-sessions\n")
            self.assertEqual(capacity.pass_running(rows, T + 1160 + 25 * 3600)["way"], "command")
            self.assertFalse(capacity.lines_path().exists(), "no command line is kept that nothing needs")

    def test_a_pass_goes_on_where_how_a_session_was_started_cannot_be_kept(self):
        rows = self.sessions_world()
        self.lined(rows)
        with mock.patch.object(capacity, "keep_lines", side_effect=KeyError("x")):
            self.assertEqual(len(capacity.pass_running(rows, T)["running"]), 5)
        self.assertEqual([(e["event"], e["why"]) for e in capacity.events()], [("lines", "KeyError: 'x'")])

    def test_a_session_that_is_another_after_a_clear_is_not_missing_after_a_restart(self):
        rows = self.sessions_world()
        capacity.pass_running(rows, T)
        rows[0]["sessionId"] = sid("e")
        self.assertEqual(capacity.pass_running(rows, T + 60)["gone"], [], "its process runs on")
        self.assertEqual([s["name"] for s in capacity.pass_running(rows[1:], T + 120)["gone"]], ["coord-1"])

    def test_without_a_restore_cmd_a_restore_is_flowkits_own_way_and_launches_wait_while_it_is_at_work(self):
        rows, seen = self.restore_world(command=False)
        self.conf.write_text("")
        capacity.beside.cache_clear()
        capacity.write_json(capacity.lines_path(), {"version": 1, "sessions": {sid("5"): {"flags": []}}})
        capacity.pass_running(rows, T + 700)
        self.assertIsNone(capacity.boot_hold(rows, T + 710), "nobody may ever ask for them")
        given = []
        run = {**capacity.NO_RUN, "way": "flowkit", "by": "press", "state": "running", "pid": os.getpid(), "bootId": "boot-2", "started": T + 5000}

        def bring_back(gone, lines, env, t):
            given.append(([s["name"] for s in gone], lines, "FLOWKIT_CAPACITY_NOW" in env))
            shutil.copy(self.tmp / "after.json", self.tmp / "agents.json")
            return {"code": 0, "why": "", "lines": ["work-1:  its folder\nis gone", "1 of 2 taken up again"], "said": "1 of 2 taken up again",
                    "stayed": {sid("6"): "its folder\nis gone"}}
        beside, own = capacity.beside, types.SimpleNamespace(bring_back=bring_back)
        with mock.patch.object(capacity, "beside", lambda name: own if name == "restore" else beside(name)), \
                mock.patch.object(capacity, "RESTORE_QUIET", 0.2), mock.patch.object(capacity, "RESTORE_LOOK", 0.01):
            done = capacity.restore_run(None, capacity.missing(capacity.read_running(), rows, T + 700), run)
        self.assertEqual([(names, lines[sid("5")], known) for names, lines, known in given], [(["slice-1", "work-1"], {"flags": []}, False)])
        self.assertEqual((done["result"], done["way"], done["ran"]["lines"][0]), ("partly", "flowkit", "work-1: its folder is gone"))
        self.assertEqual(([s["why"] for s in done["sessions"]], sorted(done["ran"])),
                         ([None, "its folder is gone"], ["code", "lines", "said", "why"]))
        self.assertEqual(capacity.restore_lines({**done, "why": None}), [
            "Restore: 1 of 2 came back", "came back: slice-1", "did not come back: work-1", "note · work-1: its folder is gone"])
        many = {"code": 0, "why": "", "lines": [*(f"s{n}: stays" for n in range(12)), "0 of 12 taken up again"], "said": "0 of 12 taken up again", "stayed": {}}
        with mock.patch.object(capacity, "beside", lambda name: types.SimpleNamespace(bring_back=lambda *_: many)):
            self.assertEqual(capacity.own_restore([])["lines"], [*(f"s{n}: stays" for n in range(capacity.RESTORE_LINES)), "0 of 12 taken up again"],
                             "the count is no reason: it is not cut with them, and none is dropped for it")
        self.assertEqual(capacity.restore_lines({**capacity.failed_run(run, KeyError("lost")), "why": None})[-1], "note · the restore failed: 'lost'",
                         "a run of flowkit's own that broke says of what")
        self.assertFalse(seen.exists())
        capacity.write_json(capacity.restore_path(), run)
        hold = capacity.boot_hold(rows, T + 5010)
        self.assertEqual(hold, {"until": T + 5000 + capacity.BOOT_HOLD, "names": ["slice-1", "work-1"]}, "hours after the boot, as long as it runs")
        capacity.write_json(capacity.restore_path(), {**run, "state": "done", "result": "partly"})
        self.assertIsNone(capacity.boot_hold(rows, T + 5020))

    def test_a_removal_ends_flowkits_own_run_and_no_other(self):
        self.restore_world(command=False)
        for way, state, ends in (("flowkit", "done", False), ("command", "running", False), ("flowkit", "running", True)):
            worker = subprocess.Popen(["sleep", "30"])
            self.addCleanup(lambda own=worker: (own.kill(), own.wait()))
            capacity.write_json(capacity.restore_path(), {**capacity.NO_RUN, "way": way, "state": state, "pid": worker.pid, "bootId": "boot-2"})
            alive = capacity.pid_alive
            with mock.patch.object(capacity, "pid_alive", lambda pid: worker.poll() is None and alive(pid)):
                capacity.end_run()
            self.assertEqual(worker.poll() is not None, ends, (way, state))

    def test_a_pass_that_cannot_read_the_boot_id_writes_nothing_and_a_reader_turns_an_older_boots_file(self):
        rows = self.sessions_world()
        capacity.pass_running(rows, T)
        with self.booting(2, T + 600), mock.patch.object(capacity, "boot_id", return_value=None):
            self.assertIsNone(capacity.pass_running([], T + 700), "a reboot whose id it cannot read: nothing written")
            self.assertIsNone(capacity.running_now([], T + 700)["before"], "nor turned by a reader")
        self.assertEqual(json.loads(capacity.running_path().read_text())["at"], T)
        with self.booting(2, T + 600), open(capacity.state_dir() / "running.lock", "w") as held:
            capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
            data = capacity.running_now([r for r in rows if r["name"] == "idle-1"], T + 700)
        self.assertEqual((data["bootId"], [s["name"] for s in data["before"]["sessions"]], data["back"]),
                         ("boot-2", ["coord-1", "slice-1", "work-1", "deep-1", "idle-1"], {sid("1"): sid("1")}),
                         "no pass since the boot (another at work): the reader turns the file itself")
        self.assertEqual(json.loads(capacity.running_path().read_text())["bootId"], "boot-1", "and writes nothing")
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_BOOT_ID": ""}):
            with mock.patch.object(capacity.subprocess, "run", return_value=mock.Mock(stdout="0F1E2D3C-4B5A-4978-8796-A5B4C3D2E1F0\n")):
                self.assertEqual(capacity.boot_id(), "0F1E2D3C-4B5A-4978-8796-A5B4C3D2E1F0", "macOS's sysctl kern.bootsessionuuid")
            with mock.patch.object(capacity.subprocess, "run", side_effect=OSError), \
                    mock.patch.object(capacity.Path, "read_text", side_effect=OSError):
                self.assertIsNone(capacity.boot_id())

    def test_a_shutdown_that_ends_the_sessions_before_the_last_pass_loses_none(self):
        rows = self.sessions_world()
        live = lambda *names: [r for r in rows if r["name"] in names]
        capacity.pass_running(rows, T)
        data = capacity.pass_running(live("idle-1"), T + 15)  # the restart routine kills the tmux server
        self.assertEqual([(s["name"], s["seen"]) for s in data["gone"]],
                         [("coord-1", T), ("slice-1", T), ("work-1", T), ("deep-1", T)])
        last = capacity.pass_running([], T + 30)
        self.assertEqual([(s["name"], s["seen"]) for s in last["gone"]],
                         [("idle-1", T + 15), ("coord-1", T), ("slice-1", T), ("work-1", T), ("deep-1", T)])
        with self.booting(2, T + 600):
            data = capacity.pass_running([], T + 700)
        self.assertEqual(([s["name"] for s in data["before"]["sessions"]], data["before"]["at"]),
                         (["idle-1", "coord-1", "slice-1", "work-1", "deep-1"], T + 30), "the pass before the boot saw none run")
        capacity.write_json(capacity.running_path(), last)  # had the machine run on instead
        data = capacity.pass_running(live("work-1"), T + capacity.GONE + 1)
        self.assertEqual([(s["name"], s["seen"]) for s in data["gone"]], [("idle-1", T + 15)],
                         f"kept {capacity.GONE} s after it was last seen, and work-1 runs again")

    def test_missing_leaves_out_a_session_with_a_recorded_close_and_says_which_can_be_restored_and_which_were_tried(self):
        rows = self.sessions_world()
        (self.claude / "sessions" / "52003.json").write_text(json.dumps(  # work-1 runs in no tmux pane
            {"pid": 52003, "sessionId": sid("6"), "status": "shell", "statusUpdatedAt": 53003}))
        capacity.pass_running(rows, T)
        self.story("demo", f"## slice-1 · 2026-12-10 04:00\nSession: {sid('5')} · Repo: /w/app\nNext: none\n")
        with self.booting(2, T + 600):
            data = capacity.pass_running([], T + 700)
        capacity.write_json(capacity.restore_path(), {"version": 1, "bootId": "boot-2", "sessions": [
            {"id": sid("d"), "tried": True}, {"id": sid("c"), "tried": False}]})
        self.assertEqual([(s["name"], s["restorable"], s["tried"]) for s in capacity.missing(data, [], T + 700)],
                         [("coord-1", True, False), ("work-1", False, False), ("deep-1", True, True), ("idle-1", True, False)],
                         "slice-1 closed: it is not missing")
        capacity.write_json(capacity.restore_path(), {"version": 1, "bootId": "boot-1", "sessions": [{"id": sid("d"), "tried": True}]})
        self.assertFalse([s for s in capacity.missing(data, [], T + 700) if s["tried"]], "a restore in another boot tried none")

    def restore_world(self, command=None, back=("slice-1",)):
        """slice-1 and work-1 ran before the boot and do not run, coord-1, deep-1 and idle-1 run again;
        the conf names a script that lists `back` again as a restore would, says what it was given and
        prints a line."""
        rows = self.world = self.sessions_world()
        capacity.pass_running(rows, T)
        seen = self.tmp / "seen.txt"
        script = self.tmp / "restore.sh"
        again = [r for r in rows if r["name"] in ("coord-1", "deep-1", "idle-1")]
        (self.tmp / "after.json").write_text(json.dumps(again + [r for r in rows if r["name"] in back]))
        given = " ".join(f"${{{name}:-none}}" for name in self.GIVEN)
        script.write_text(f"#!/bin/sh\necho \"$(pwd) ${{PATH%%:*}} {given}\" > {seen}\ncp {self.tmp / 'after.json'} "
                          f"{self.tmp / 'agents.json'}\necho restored 1 window\necho one pane was gone >&2\n")
        script.chmod(0o755)
        if command is not False:
            self.conf.write_text(f"restore_cmd = {script}   # the save of tonight\n")
        self.agents(again)
        os.environ.update({"FLOWKIT_CAPACITY_BOOT": str(T + 600), "FLOWKIT_CAPACITY_BOOT_ID": "boot-2"})
        return again, seen

    GIVEN = ("CLAUDECODE", "FLOWKIT_OWN_COMMAND", "FLOWKIT_ROLE", "FLOWKIT_TARGET", "FLOWKIT_CAPACITY_NOW", "FLOWKIT_RESTORE_IDS",
             "XDG_CONFIG_HOME", "LANG")

    def aside_world(self, **more):
        """restore_world() once flowkit started an empty tmux server in boot-2, at T + 3600: slice-1 and work-1 are put aside."""
        rows, seen = self.restore_world(**more)
        capacity.pass_running(rows, T + 700)
        capacity.put_aside(T + 3600)
        return rows, seen

    def test_the_sessions_put_aside_are_looked_for_until_a_day_after_the_empty_start(self):
        rows, _ = self.restore_world()
        capacity.pass_running(rows, T + 700)
        self.assertEqual(capacity.boot_hold(rows, T + 800)["names"], ["slice-1", "work-1"])
        capacity.put_aside(T + 790)
        self.assertEqual(capacity.boot_hold(rows, T + 800)["names"], ["slice-1", "work-1"], "the hold after the boot stands as it stood")
        capacity.put_aside(T + 3600)

        def looked(t):
            return [s["name"] for s in capacity.missing(capacity.running_now(rows, t), rows, t)]
        self.assertEqual(looked(T + 600 + 24 * 3600 + 60), ["slice-1", "work-1"], "a day after the boot")
        self.assertEqual((looked(T + 3600 + 23 * 3600), looked(T + 3600 + 25 * 3600)), (["slice-1", "work-1"], []))
        sessions = capacity.read_running()["before"]["sessions"]
        self.assertEqual({s["name"]: s.get("aside", False) for s in sessions},
                         {"coord-1": False, "slice-1": True, "work-1": True, "deep-1": False, "idle-1": False}, "nobody who is back")
        capacity.put_aside(T + 3600 + 25 * 3600)
        self.assertEqual(capacity.read_running()["before"]["sessions"], sessions, "a later empty start revives nobody given up")

    def test_an_empty_start_before_the_boot_s_first_pass_turns_the_file_and_one_with_no_file_writes_none(self):
        self.restore_world()
        capacity.put_aside(T + 700)
        data = capacity.read_running()
        self.assertEqual((data["bootId"], data["before"]["turned"], {s["aside"] for s in data["before"]["sessions"]}), ("boot-2", T + 700, {True}))
        capacity.running_path().unlink()
        capacity.put_aside(T + 710)
        self.assertFalse(capacity.running_path().exists())

    def test_a_plain_restore_leaves_the_sessions_put_aside_alone_and_says_how_they_come_back(self):
        rows, seen = self.aside_world()
        out = self.cli("restore", at=T + 4000)
        self.assertEqual((out.returncode, out.stdout.splitlines()), (0, [
            "Restore: nothing to bring back", "put aside when tmux started empty, `restore --beside` brings them back: slice-1, work-1"]), out.stderr)
        self.assertEqual((seen.exists(), capacity.read_restore()), (False, {}), "nothing ran")
        self.conf.write_text("")
        self.tmux_cmd("/Users/me/bin/start-tmux")
        out = self.cli("restore", at=T + 4000)
        self.assertEqual((out.returncode, out.stdout.splitlines()[1]), (
            0, "put aside when tmux started empty, and capacity.conf names no restore_cmd to bring them back: slice-1, work-1"), out.stderr)
        self.assertEqual(self.cli("restore", "--beside", at=T + 4000).stdout.splitlines()[0], "Restore: not run: capacity.conf names no restore_cmd")
        self.tmux_cmd()
        self.assertIn("`restore --beside` brings them back", self.cli("restore", at=T + 4000).stdout, "by flowkit's own way")

    def test_a_restart_in_the_day_after_brings_back_the_day_s_own_sessions_and_tries_nobody_put_aside(self):
        rows, _ = self.aside_world()
        new = {**self.world[1], "sessionId": sid("e"), "name": "fresh-1"}
        self.record(new["pid"], sid("e"), "busy", 53002)
        capacity.pass_running([new], T + 30000)
        self.agents([])
        (self.tmp / "after.json").write_text(json.dumps([new]))
        with self.booting(3, T + 30600):
            self.at(T + 30700)
            capacity.pass_running([], T + 30700)
            self.assertEqual(capacity.boot_hold([], T + 30710)["names"], ["fresh-1"], "launches wait for nobody put aside")
            code, done = capacity.restore([], by="prepared")
            self.assertEqual((code, done["result"], [(s["name"], s["aside"]) for s in done["sessions"]]), (0, "done", [("fresh-1", False)]))
            looked = capacity.missing(capacity.running_now([new], T + 40000), [new], T + 40000)
            self.assertEqual([(s["name"], s["aside"], s["tried"]) for s in looked], [("slice-1", True, False), ("work-1", True, False)])

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_restore_beside_hands_the_command_their_ids_over_a_server_that_runs(self):
        """A stand-in for a restore_cmd that knows the ids: a window of its own for each, in the server that runs; without
        them it exits 75, as one that does not know them does there."""
        rows, _ = self.aside_world(back=("slice-1", "work-1"))
        os.environ["TMUX_TMPDIR"] = str(self.tmp)
        self.addCleanup(os.environ.pop, "TMUX_TMPDIR", None)
        tmux = lambda *a: subprocess.run(["tmux", "-L", "beside", *a], capture_output=True, text=True).stdout
        self.addCleanup(tmux, "kill-server")
        tmux("-f", "/dev/null", "new-session", "-d", "-s", "main", "-n", "new")
        script = self.tmp / "restore.sh"
        script.write_text("#!/bin/sh\ntmux -L beside has-session && [ -z \"$FLOWKIT_RESTORE_IDS\" ] && echo a server runs already && exit 75\n"
                          "for id in $FLOWKIT_RESTORE_IDS; do tmux -L beside new-window -d -t main: -n \"$id\"; done\n"
                          f"cp {self.tmp / 'after.json'} {self.tmp / 'agents.json'}\n")
        out = self.cli("restore", "--beside", "--json", at=T + 3600 + 23 * 3600)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data["result"], data["by"], [(s["name"], s["aside"], bool(s["status"])) for s in data["sessions"]]),
                         (0, "done", "press", [("slice-1", True, True), ("work-1", True, True)]), out.stderr)
        self.assertEqual(tmux("list-windows", "-t", "main:", "-F", "#{window_name}").split(), ["new", sid("5"), sid("6")])

    def test_restore_beside_with_a_command_that_does_not_know_the_ids_is_declined_and_tries_nobody(self):
        rows, _ = self.aside_world()
        (self.tmp / "restore.sh").write_text("#!/bin/sh\necho a tmux server runs already\nexit 75\n")
        out = self.cli("restore", "--beside", at=T + 4000)
        self.assertEqual((out.returncode, out.stdout.splitlines()[:3]), (capacity.RESTORE_DECLINED, [
            "Restore: declined: a tmux server runs already", "not restored: slice-1, work-1", "restore_cmd: exit 75"]), out.stderr)
        looked = capacity.missing(capacity.running_now(rows, T + 4100), rows, T + 4100)
        self.assertEqual([(s["name"], s["aside"], s["tried"]) for s in looked], [("slice-1", True, False), ("work-1", True, False)])
        out = self.cli("restore", "--beside", at=T + 3600 + 25 * 3600)
        self.assertEqual((out.returncode, out.stdout), (0, "Restore: nothing to bring back\n"), "the day is over")

    def short(self, **times):
        """restore's times, cut short: run, quiet, most, look."""
        return mock.patch.multiple(capacity, **{f"RESTORE_{k.upper()}": v for k, v in times.items()})

    def looks(self, *listings):
        """The stub `claude agents` answers each of `listings` in turn, one a call, then the last again;
        None fails."""
        folder = self.tmp / "looks"
        folder.mkdir()
        for n, rows in enumerate(listings):
            (folder / f"{n}.json").write_text("" if rows is None else json.dumps(rows))
        (folder / "n").write_text("0")
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\n[ \"$1\" = agents ] || exit 0\nn=$(cat {folder}/n)\n[ -e {folder}/$n.json ] || "
                        f"n={len(listings) - 1}\necho $((n + 1)) > {folder}/n\n[ -s {folder}/$n.json ] || exit 1\n"
                        f"cat {folder}/$n.json\n")
        stub.chmod(0o755)

    def test_restore_runs_the_users_command_and_waits_for_the_sessions_it_brings_back(self):
        rows, seen = self.restore_world()
        gone = capacity.missing(capacity.running_now(rows, T + 700), rows, T + 700)
        self.assertEqual([(s["name"], s["restorable"], s["tried"]) for s in gone], [("slice-1", True, False), ("work-1", True, False)])
        self.assertEqual(capacity.load_config()["restore_cmd"], f"{self.tmp / 'restore.sh'}   # the save of tonight")
        run = {"version": 1, "result": None, "why": None, "state": "running", "pid": 1, "bootId": "boot-2", "started": T + 700,
               "ended": None, "sessions": [], "ran": None, "by": "press", "way": "command"}
        env = {"CLAUDECODE": "1", "FLOWKIT_OWN_COMMAND": "away_cmd", "FLOWKIT_ROLE": "coordinator", "FLOWKIT_TARGET": "main",
               "FLOWKIT_CAPACITY_NOW": str(T + 730), "LANG": "xx_XX.UTF-8"}
        with mock.patch.dict(os.environ, env), self.short(quiet=0.6, most=10, look=0.1):
            started = time.monotonic()
            done = capacity.restore_run(capacity.load_config()["restore_cmd"], gone, run)
            took = time.monotonic() - started
        self.assertEqual(seen.read_text().split(), [str(Path.home()), str(Path.home() / ".local" / "bin"), "none", "none", "none",
                                                    "none", "none", "none", str(self.tmp / "xdg"), "xx_XX.UTF-8"],
                         "from home, with nothing of the session that asked: a tmux server it starts hands it to every pane")
        self.assertGreaterEqual(took, 0.6, "work-1 never came: the wait went on until 0.6 s passed with none new")
        self.assertLess(took, 8)
        self.assertEqual((done["state"], done["result"], done["started"], done["ended"]), ("done", "partly", T + 700, T + 730))
        self.assertEqual(done["sessions"], [
            {"id": sid("5"), "name": "slice-1", "cwd": "/w/app", "pane": "main:@1.%2", "restorable": True, "aside": False, "tried": False,
             "why": None, "role": "one-off", "story": None, "as": None, "status": "busy", "login": None},
            {"id": sid("6"), "name": "work-1", "cwd": "/w/app", "pane": "main:@1.%3", "restorable": True, "aside": False, "tried": True,
             "why": None, "role": "one-off", "story": None, "as": None, "status": None, "login": None}])
        self.assertEqual(done["ran"], {"code": 0, "why": "one pane was gone", "lines": ["restored 1 window"], "said": "restored 1 window"})
        board = fixture(RESTORE_FIXTURE)
        self.assertEqual(board["version"], capacity.RESTORE_VERSION)
        self.assertEqual(shape(board), shape(done))  # change the fixture with the schema, and the board with it
        self.assertEqual(capacity.restore_lines(done), ["Restore: 1 of 2 came back", "came back: slice-1", "did not come back: work-1",
                                                        "restore_cmd: exit 0", "note · restored 1 window"])
        self.assertEqual(self.log_events()[-1], {"t": T + 730, "event": "restore", "result": "partly", "code": 0, "back": 1,
                                                 "missing": 1, "by": "press"})

    def test_restores_wait_counts_a_session_back_at_two_looks_and_ends_quiet_at_most_or_unknown(self):
        gone = [{"id": sid("5"), "name": "slice-1", "cwd": "/w/app", "pane": "main:@1.%2", "restorable": True, "tried": False},
                {"id": sid("6"), "name": "work-1", "cwd": "/w/app", "pane": "main:@1.%3", "restorable": True, "tried": True},
                {"id": sid("8"), "name": "", "cwd": "/w/loose/", "pane": None, "restorable": False, "tried": False}]
        row = lambda c, name, status="idle": {"sessionId": sid(c), "name": name, "cwd": "/w/app", "kind": "interactive", "pid": 1,
                                              "status": status}
        run = lambda **times: self.short(**{"quiet": 0.4, "most": 10, "look": 0.05, **times})

        def ran(*listings, **times):
            shutil.rmtree(self.tmp / "looks", ignore_errors=True)
            self.looks(*listings)
            with run(**times):
                started = time.monotonic()
                done = capacity.restore_run("true", gone, {"version": 1})
            return done, time.monotonic() - started
        done, took = ran([row("5", "slice-1")], [], [row("e", "slice-1")], [row("e", "slice-1", "waiting")])
        self.assertEqual([(s["name"], s["status"], s["as"], s["tried"]) for s in done["sessions"]],
                         [("slice-1", "waiting", sid("e"), False), ("work-1", None, None, True), ("loose", None, None, False)],
                         "listed once is not back; slice-1 started anew in its place is, at two looks; loose was never waited for")
        self.assertEqual(capacity.restore_lines(done), [
            "Restore: 1 of 2 came back", f"came back: slice-1 (as {sid('e')[:8]})", "did not come back: work-1",
            "in no tmux pane: loose", "restore_cmd: exit 0"])
        done, took = ran(*[[row("6", "work-1")], []] * 60, quiet=1.5, most=2)
        self.assertEqual((done["result"], took >= 2, took < 8), ("partly", True, True),
                         "work-1 listed at every other look: new each time, so the wait went on to its most")
        done, took = ran([row("5", "slice-1"), row("6", "work-1")], quiet=5)
        self.assertEqual((done["result"], [s["tried"] for s in done["sessions"]], took < 4), ("done", [False, False, False], True),
                         "both back at two looks: over then, long before a quiet spell")
        done, took = ran(None)
        self.assertEqual((done["result"], [s["tried"] for s in done["sessions"]]), ("unknown", [False, True, False]),
                         "claude agents never answered: nobody counts as tried anew")
        self.assertEqual(capacity.restore_lines(done)[:2], ["Restore: 0 of 2 came back; claude agents did not answer at the end",
                                                            "not seen back: slice-1, work-1"])

    def test_restore_waits_for_its_commands_process_not_its_output_and_ends_its_group_at_its_time(self):
        left = self.tmp / "left.pid"
        started = time.monotonic()
        ran = capacity.run_restore(f"sleep 30 & echo $! > {left}; echo started")
        self.assertLess(time.monotonic() - started, 10, "a process it left behind holds nothing of ours open")
        self.assertEqual(ran, {"code": 0, "why": "", "lines": ["started"], "said": "started"})
        os.kill(int(left.read_text()), signal.SIGKILL)
        with mock.patch.object(capacity, "RESTORE_RUN", 0.5):
            ran = capacity.run_restore(f"sleep 30 & echo $! > {left}; wait")
        self.assertEqual((ran["code"], ran["why"], ran["lines"]), (None, "it did not end in 0.5 s", []), "its shell may still say Killed")
        deadline = time.time() + 5
        while time.time() < deadline and capacity.pid_alive(int(left.read_text())):
            time.sleep(0.05)
        self.assertFalse(capacity.pid_alive(int(left.read_text())), "its whole process group went")
        self.assertEqual(capacity.run_restore("echo oops >&2; exit 3"), {"code": 3, "why": "oops", "lines": [], "said": "oops"})

    def test_a_restore_cmd_that_restored_nothing_here_is_declined_at_once_and_says_its_last_line(self):
        ran = capacity.run_restore("echo saved; echo no save here >&2; echo; exit 1")
        self.assertEqual((ran["said"], ran["why"]), ("no save here", "no save here"), "a failure: its errors' last line first")
        ran = capacity.run_restore("for n in 1 2 3 4 5 6 7 8 9 10 11 12; do echo line $n; done; echo warned >&2")
        self.assertEqual((ran["said"], len(ran["lines"])), ("line 12", capacity.RESTORE_LINES), "exit 0: its output's, from the whole")
        self.assertEqual(capacity.run_restore("echo only this >&2")["said"], "only this", "no output: its errors'")
        self.assertIsNone(capacity.run_restore("printf '\\033[0m\\n  \\n'; exit 2")["said"], "nothing left once cleaned: none")
        self.assertEqual(capacity.last_line("first\n\x1b[1;31mred\x1b[0m\tand\u200b bold\x07\x00\n\n"), "red and bold",
                         "terminal sequences out, a tab a space, control and format characters gone")
        self.assertEqual(capacity.last_line("\x1b(B\x1b[m done \x1b(B\x1b[m"), "done", "a charset select too")
        self.assertEqual(capacity.last_line("\x1b]0;title\x07\x1b]8;;https://x.example\x1b\\a link\x1b]8;;\x1b\\"), "a link",
                         "and an OSC to BEL or ST: a title, a link")
        self.assertEqual(capacity.last_line("\x1b[1m" * 50 + "y" * 250), "y" * capacity.RESTORE_WIDTH, "cut once cleaned")
        rows, seen = self.restore_world()
        script = self.tmp / "restore.sh"
        script.write_text(f"#!/bin/sh\necho \"$(pwd)\" > {seen}\nfor n in 1 2 3 4 5 6 7 8 9 10 11; do echo step $n; done\n"
                          "printf '\\033[1ma tmux server runs already:\\033[0m\\tnothing restored\\a\\n'\nexit 75\n")
        capacity.write_json(capacity.restore_path(), {"version": 1, "state": "done", "result": "partly", "bootId": "boot-2",
                                                      "sessions": [{"id": sid("6"), "tried": True}]})
        gone = capacity.missing(capacity.running_now(rows, T + 700), rows, T + 700)
        run = {"version": 1, "result": None, "why": None, "state": "running", "pid": 1, "bootId": "boot-2", "started": T + 700,
               "ended": None, "sessions": [], "ran": None}
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_NOW": str(T + 710)}), \
                mock.patch.object(capacity, "snapshot", side_effect=AssertionError("claude agents asked")):
            started = time.monotonic()
            done = capacity.restore_run(capacity.load_config()["restore_cmd"], gone, run)
        self.assertLess(time.monotonic() - started, 10, "no wait for anybody")
        self.assertEqual((done["state"], done["result"], done["ended"]), ("done", "declined", T + 710))
        self.assertEqual([(s["name"], s["tried"], s["status"], s["as"]) for s in done["sessions"]],
                         [("slice-1", False, None, None), ("work-1", True, None, None)], "nobody tried by it; an earlier run's stays")
        self.assertEqual((done["ran"]["code"], done["ran"]["said"], done["ran"]["lines"][-1]),
                         (capacity.NOTHING_RESTORED, "a tmux server runs already: nothing restored", "step 10"))
        self.assertEqual(self.log_events()[-1], {"t": T + 710, "event": "restore", "result": "declined", "code": 75, "by": None})
        capacity.restore_path().unlink()
        out = self.cli("restore", at=T + 720)
        self.assertEqual((out.returncode, out.stdout.splitlines()[:4]), (capacity.RESTORE_DECLINED, [
            "Restore: declined: a tmux server runs already: nothing restored", "not restored: slice-1, work-1", "restore_cmd: exit 75",
            "note · step 1"]), out.stderr)
        script.write_text("#!/bin/sh\necho gone wrong >&2\nexit 75\n")
        out = self.cli("restore", "--json", at=T + 730)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data["result"], data["ran"], [s["tried"] for s in data["sessions"]]),
                         (capacity.RESTORE_DECLINED, "declined", {"code": 75, "why": "gone wrong", "lines": [], "said": "gone wrong"},
                          [False, False]), out.stderr)
        self.assertEqual(capacity.restore_lines(data), ["Restore: declined: gone wrong", "not restored: slice-1, work-1",
                                                        "restore_cmd: exit 75"], "its why is its said: not twice")
        self.assertEqual(capacity.restore_lines({**data, "ran": {**data["ran"], "said": None}})[0], "Restore: declined")

    def test_restore_hands_its_command_an_allowlisted_environment_and_a_locale(self):
        env = {"HOME": "/Users/me", "USER": "me", "PATH": "/x/bin:/usr/bin:/Users/me/.claude/plugins/cache/flowkit/handoff/0.3.0/bin",
               "CLAUDECODE": "1", "CLAUDE_CONFIG_DIR": "/Users/me/.claude", "XDG_DATA_HOME": "/x", "LC_TIME": "C",
               "NODE_OPTIONS": "--x", "FLOWKIT_TARGET": "t", "TMUX": "/tmp/tmux-1/default,1,0", "TERM": "xterm"}
        head = "/Users/me/.local/bin:/opt/homebrew/bin:/usr/local/bin"
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(capacity, "region_locale", return_value="en_BG.UTF-8"):
            with mock.patch.object(capacity.sys, "platform", "darwin"):
                self.assertEqual(capacity.restore_env(), {
                    "HOME": "/Users/me", "USER": "me", "CLAUDE_CONFIG_DIR": "/Users/me/.claude", "XDG_DATA_HOME": "/x", "LC_TIME": "C",
                    "PATH": f"{head}:/x/bin:/usr/bin", "LANG": "en_BG.UTF-8"})
                os.environ["LC_ALL"] = "de_AT.UTF-8"
                self.assertNotIn("LANG", capacity.restore_env(), "a locale of the caller's stands")
            with mock.patch.object(capacity.sys, "platform", "linux"):
                del os.environ["LC_ALL"]
                self.assertNotIn("LANG", capacity.restore_env(), "only macOS's terminal sets one")
                del os.environ["PATH"]
                self.assertEqual(capacity.restore_env()["PATH"], f"{head}:{os.defpath}")
        listed = "C\nPOSIX\nen_US.UTF-8\nde_AT.UTF-8\n"
        for region, want in (("en_BG", "en_US.UTF-8"), ("de_AT@rg=atzzzz", "de_AT.UTF-8"), ("", "en_US.UTF-8")):
            answer = lambda argv, **kw: mock.Mock(stdout=f"{region}\n" if argv[0] == "defaults" else listed)
            with mock.patch.object(capacity.subprocess, "run", side_effect=answer):
                self.assertEqual(capacity.region_locale(), want, region)
        with mock.patch.object(capacity.subprocess, "run", side_effect=OSError):
            self.assertEqual(capacity.region_locale(), "en_US.UTF-8")

    def test_restore_runs_nothing_without_a_command_while_one_runs_with_claude_agents_unknown_or_none_to_restore(self):
        rows, seen = self.restore_world(command=False)
        self.tmux_cmd("/Users/me/bin/start-tmux")
        code, data = capacity.restore(rows, t=T + 700)
        self.assertEqual((code, data["result"], data["why"], [s["name"] for s in data["sessions"]]),
                         (capacity.RESTORE_REFUSED, "refused", "no-command", ["slice-1", "work-1"]))
        self.assertEqual(sorted(data), ["bootId", "by", "ended", "pid", "ran", "result", "sessions", "started", "state", "version", "way", "why"])
        self.assertEqual(capacity.restore_lines(data), ["Restore: not run: capacity.conf names no restore_cmd",
                                                        "not running: slice-1, work-1"])
        self.conf.write_text(f"restore_cmd = {self.tmp / 'restore.sh'}\n")
        capacity.write_json(capacity.restore_path(), {"version": 1, "state": "running", "pid": 4321, "bootId": "boot-2",
                                                      "started": T + 650, "sessions": data["sessions"][:1]})
        with open(capacity.state_dir() / "restore.lock", "w") as held:
            capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
            code, data = capacity.restore(rows, t=T + 700)
        self.assertEqual((code, data["why"], data["pid"], data["started"]), (capacity.RESTORE_REFUSED, "running", 4321, T + 650))
        self.assertEqual(capacity.restore_lines(data), ["Restore: not run: a restore runs already (pid 4321)", "waits for: slice-1"])
        code, data = capacity.restore(None, t=T + 700)
        self.assertEqual((code, data["why"], capacity.restore_lines(data)),
                         (capacity.RESTORE_REFUSED, "unknown", ["Restore: not run: claude agents did not answer"]))
        self.assertFalse(seen.exists(), "nothing was run")
        data = capacity.read_running()
        data["before"]["sessions"] = [{**s, "pane": None} if s["name"] == "work-1" else s for s in data["before"]["sessions"]]
        capacity.write_json(capacity.running_path(), data)
        code, data = capacity.restore(rows + [r for r in self.world if r["name"] == "slice-1"], t=T + 700)
        self.assertEqual((code, data["result"], [(s["name"], s["restorable"]) for s in data["sessions"]]),
                         (0, "nothing", [("work-1", False)]), "work-1 ran in no tmux pane: a restore cannot bring it back")
        self.assertEqual(capacity.restore_lines(data), ["Restore: nothing to bring back", "in no tmux pane: work-1"])
        self.assertFalse(seen.exists())

    def test_restore_from_a_shell_runs_detached_refuses_a_second_meanwhile_and_waits_when_asked(self):
        self.restore_world(back=("slice-1", "work-1"))
        script = self.tmp / "restore.sh"
        script.write_text(script.read_text().replace("#!/bin/sh\n", "#!/bin/sh\nsleep 1\n", 1))
        out = self.cli("restore", "--detach", "--json", at=T + 700)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data["result"], data["by"], data["state"], data["started"], [s["name"] for s in data["sessions"]]),
                         (0, "started", "press", "running", T + 700, ["slice-1", "work-1"]), out.stderr)
        self.assertEqual(capacity.read_restore()["pid"], data["pid"])
        out = self.cli("restore", "--json", at=T + 705)
        self.assertEqual((out.returncode, json.loads(out.stdout)["why"], json.loads(out.stdout)["pid"]),
                         (capacity.RESTORE_REFUSED, "running", data["pid"]), "its worker lives on after the call that started it")
        deadline = time.time() + 30
        while capacity.read_restore().get("state") != "done" and time.time() < deadline:
            time.sleep(0.2)
        done = capacity.read_restore()
        self.assertEqual((done["result"], done["pid"], [(s["name"], s["status"]) for s in done["sessions"]]),
                         ("done", data["pid"], [("slice-1", "busy"), ("work-1", "busy")]))
        out = self.cli("restore", at=T + 760)
        self.assertEqual((out.returncode, out.stdout.splitlines()), (0, ["Restore: nothing to bring back"]), out.stderr)
        self.agents([])  # a new boot, and nobody runs
        with self.booting(3, T + 800):
            out = self.cli("restore", "--json", at=T + 900)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data["result"], data["state"], data["ended"]), (0, "done", "done", T + 900), out.stderr)
        self.assertEqual([(s["name"], s["status"]) for s in data["sessions"]], [
            ("coord-1", "busy"), ("deep-1", "busy"), ("idle-1", "idle"), ("slice-1", "busy"), ("work-1", "busy")])

    # the restore nobody pressed, after a restart the user had got ready for

    def prepared_world(self, **more):
        """restore_world() after a restart the user had got ready for: a hold with a limit stood at boot-1's last pass,
        and the login before boot-2 ended in order. The clock is at boot-2's first pass."""
        rows, _ = self.restore_world(**more)
        with self.booting(1, T - 86400):
            self.at(T)
            capacity.hold_restart(self.world, True, {}, minutes=20)
        self.last((self.ME, T + 660, ""), (None, T + 600), (self.ME, T - 80000, "21:35"))
        self.at(T + 700)
        return rows

    def test_after_a_prepared_restart_the_tick_brings_the_sessions_back_once_and_nobody_presses(self):
        self.prepared_world(back=("slice-1", "work-1"))
        out = self.cli("running")
        run = capacity.read_restore()
        self.assertEqual((out.returncode, out.stdout, run["by"], run["state"], run["started"], run["bootId"], [s["name"] for s in run["sessions"]]),
                         (0, "", "prepared", "running", T + 700, "boot-2", ["slice-1", "work-1"]), out.stderr)
        self.at(T + 715)
        self.cli("running")
        self.assertEqual(capacity.read_restore()["pid"], run["pid"], "one at work: the next pass starts none")
        deadline = time.time() + 30
        while capacity.read_restore()["state"] != "done" and time.time() < deadline:
            time.sleep(0.1)
        done = capacity.read_restore()
        self.assertEqual((done["result"], done["by"], done["pid"], [(s["name"], s["status"]) for s in done["sessions"]]),
                         ("done", "prepared", run["pid"], [("slice-1", "busy"), ("work-1", "busy")]))
        self.at(T + 730)
        self.agents([])  # tmux went down in this boot, with all of them
        self.cli("running")
        self.assertEqual((capacity.read_restore(), [e["by"] for e in self.log_events() if e["event"] == "restore"]), (done, ["prepared"]),
                         "one preparation, one run")

    def test_a_restore_begins_by_itself_only_while_everything_for_it_holds(self):
        rows = self.prepared_world()
        path, conf, turned = capacity.restore_path(), self.conf.read_text(), T + 700
        with mock.patch.object(capacity, "restore") as run:
            def began(t, mode="list"):
                self.at(t)
                self.agents(rows, mode)
                self.assertEqual(capacity.main(["running"]), 0)
                calls = [(c[0], c[1]) for c in run.call_args_list]
                run.reset_mock()
                self.assertIn(calls, ([], [((rows,), {"detach": True, "t": t, "by": "prepared"})]))
                return bool(calls)
            self.assertFalse(began(turned, "fail"), "claude agents did not answer")
            self.assertEqual(capacity.read_running()["before"]["turned"], turned, "the clock of the quarter hour runs")
            self.assertTrue(began(turned + 15), "it answers now")
            self.assertTrue(began(turned + capacity.BOOT_HOLD - 1))
            self.assertFalse(began(turned + capacity.BOOT_HOLD), "a quarter hour after the boot's first pass")
            for by, boot, state in (("prepared", "boot-2", "running"), ("press", "boot-2", "done"), ("press", "boot-1", "done")):
                capacity.write_json(path, {"version": 1, "bootId": boot, "state": state, "by": by, "pid": 1, "sessions": []})
                self.assertEqual(began(turned + 30), boot == "boot-1", "one run of this boot, whoever began it")
            path.unlink()
            with open(capacity.state_dir() / "running.lock", "w") as held:
                capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
                self.assertFalse(began(turned + 30), "another pass is at work")
            for kind, begins in (("daemon (3)", False), ("interactive (4)", True), (None, True)):
                self.timer(kind)
                self.assertIs(began(turned + 30), begins, kind)
            self.conf.write_text("")
            self.assertTrue(began(turned + 30), "no restore_cmd: flowkit's own way")
            self.tmux_cmd("/Users/me/bin/start-tmux")
            self.assertFalse(began(turned + 30), "a restore of the user's starts tmux")
            self.tmux_cmd()
            self.conf.write_text(conf)
            self.assertTrue(began(turned + 45))
            data = capacity.read_running()
            capacity.write_json(capacity.running_path(), {**data, "before": {**data["before"], "prepared": False}})
            self.assertFalse(began(turned + 45), "after a crash, or a restart nobody got ready for, the user presses")
            del data["before"]["prepared"]
            capacity.write_json(capacity.running_path(), data)
            self.assertFalse(began(turned + 45), "as the release before turned it")

    def test_a_mac_that_goes_down_while_the_sessions_come_back_leaves_the_next_boot_to_the_user(self):
        rows = self.prepared_world()
        with mock.patch.object(capacity, "restore") as run:
            capacity.main(["running"])
            self.assertEqual(run.call_count, 1)
            self.last((self.ME, T + 960, ""), (None, T + 900), (self.ME, T + 660, "03:35"), (None, T + 600), (self.ME, T - 80000, "21:35"))
            with self.booting(3, T + 900):
                self.at(T + 1000)
                capacity.main(["running"])
            self.assertEqual((run.call_count, capacity.read_running()["before"]["prepared"]), (1, False))
            self.assertIn("slice-1", [s["name"] for s in capacity.missing(capacity.read_running(), rows, T + 1000)], "still looked for")

    def test_two_passes_at_once_make_one_run_of_one_preparation(self):
        rows = self.prepared_world()
        self.assertTrue(capacity.pass_running(rows, T + 700)["before"]["prepared"])
        ran = {"version": 1, "bootId": "boot-2", "state": "done", "result": "partly", "by": "prepared", "pid": 1, "sessions": []}
        capacity.write_json(capacity.restore_path(), ran)  # by the pass that was first, and over already
        with mock.patch.object(capacity.subprocess, "Popen", side_effect=AssertionError("a second run")):
            self.assertEqual(capacity.restore(rows, detach=True, by="prepared")[1]["result"], "nothing")
        self.assertEqual(capacity.read_restore(), ran)
        self.assertEqual(capacity.restore(rows, detach=True)[1]["result"], "started", "the user may press as often as they like")
        self.assertEqual(capacity.read_restore()["by"], "press")

    def test_a_run_nobody_pressed_has_longer_times_and_looks_for_the_sessions_after_a_declined_command_too(self):
        self.assertEqual((capacity.PREPARED_RUN, capacity.PREPARED_QUIET, capacity.PREPARED_MOST), (300, 60, 300))
        gone = [{"id": sid(c), "name": name, "cwd": "/w/app", "pane": "main:@1.%2", "restorable": True, "tried": c == "6"}
                for c, name in (("5", "slice-1"), ("6", "work-1"))]
        row = lambda c, name: {"sessionId": sid(c), "name": name, "cwd": "/w/app", "kind": "interactive", "pid": 1, "status": "busy"}
        first, both = [row("5", "slice-1")], [row("5", "slice-1"), row("6", "work-1")]
        long = {"PREPARED_RUN": 10, "PREPARED_QUIET": 1, "PREPARED_MOST": 10}

        def ran(by, command, *listings, **times):
            shutil.rmtree(self.tmp / "looks", ignore_errors=True)
            self.looks(*listings)
            with self.short(run=0.3, quiet=0.2, most=0.6, look=0.05), mock.patch.multiple(capacity, **{**long, **times}):
                started = time.monotonic()
                done = capacity.restore_run(command, gone, {"version": 1, "by": by})
            return done, time.monotonic() - started
        self.assertEqual([ran(by, "sleep 0.8", both)[0]["ran"]["code"] for by in ("press", "prepared")], [None, 0], "the command's own time")
        for by, least, most in (("press", 0.2, 0.9), ("prepared", 1, 5)):
            took = ran(by, "true", [])[1]
            self.assertTrue(least <= took < most, f"{by}: quiet after {took}")
        flips = [[row("6", "work-1")], []] * 60  # new at every other look: only the most ends it
        self.assertGreaterEqual(ran("prepared", "true", *flips, PREPARED_MOST=2)[1], 2)
        told = lambda done: (done["result"], [(s["name"], s["status"], s["tried"]) for s in done["sessions"]])
        self.assertEqual(told(ran("prepared", "exit 75", [], [], first, both, both)[0]),
                         ("done", [("slice-1", "busy", False), ("work-1", "busy", False)]), "the terminal's own restore was first, and brought them back")
        done = ran("prepared", "echo a tmux server runs already; exit 75", first)[0]
        self.assertEqual((told(done), done["ran"]["said"]), (("declined", [("slice-1", "busy", False), ("work-1", None, True)]), "a tmux server runs already"),
                         "one is not back: nobody is tried anew")
        self.assertEqual(self.log_events()[-1]["result"], "declined")
        self.assertEqual(told(ran("prepared", "exit 75", None)[0])[0], "declined")
        self.assertEqual(told(ran("press", "exit 75", both)[0]), ("declined", [("slice-1", None, False), ("work-1", None, True)]), "one pressed: at once")

    def test_launches_wait_on_after_a_declined_run_nobody_pressed_that_brought_not_all_back(self):
        rows = self.prepared_world()
        capacity.pass_running(rows, T + 700)
        for result, holds in (("declined", True), ("partly", False)):
            capacity.write_json(capacity.restore_path(), {"version": 1, "bootId": "boot-2", "state": "done", "by": "prepared", "result": result})
            self.assertIs(bool(capacity.boot_hold(rows, T + 800)), holds, "the terminal's own restore may still be at work" if holds else "")

    def test_what_fails_in_a_run_nobody_pressed_ends_in_restore_json(self):
        rows = self.prepared_world()
        capacity.pass_running(rows, T + 700)
        self.agents(rows)
        hold = mock.patch.object(capacity, "pass_hold")
        with mock.patch.object(capacity, "missing", side_effect=OSError("no more processes")), hold as held:
            self.assertEqual(capacity.main(["running"]), 0, "never an exception of the pass")
            held.assert_called_once()
        failed = capacity.read_restore()
        self.assertEqual((failed["state"], failed["result"], failed["by"], failed["bootId"], failed["started"], failed["ended"], failed["ran"]["why"]),
                         ("done", "unknown", "prepared", "boot-2", T + 700, T + 700, "the restore failed: no more processes"))
        with mock.patch.object(capacity, "restore") as run:
            capacity.main(["running"])
            run.assert_not_called()
        for by in ("press", "prepared"):
            job = {"command": "true", "sessions": [], "run": {**failed, "state": "running", "by": by, "ran": None}}
            with mock.patch.object(capacity, "restore_run", side_effect=ValueError("odd")), mock.patch("sys.stdin", io.StringIO(json.dumps(job))):
                self.assertEqual(capacity.restore_worker(), 0)
            self.assertEqual([capacity.read_restore()[k] for k in ("by", "result", "state")], [by, "unknown", "done"])
            self.assertEqual(capacity.read_restore()["ran"]["why"], "the restore failed: odd")
        with mock.patch.object(capacity, "restore", side_effect=OSError), mock.patch.object(capacity, "write_json", side_effect=OSError("disk full")):
            capacity.restore_path().unlink()
            capacity.restore_prepared(capacity.read_running(), rows)  # nowhere to write it: the pass goes on all the same

    def out_world(self):
        """boot-2 once a restore brought coord-1, slice-1 (as another session) and deep-1 back: the first two on a login
        that is out, deep-1 on one that holds, idle-1 on one nobody keeps, and work-1, on the login that is out, not
        back; the rows of `claude agents`."""
        self.prepared_world()
        rows = [r if r["name"] != "slice-1" else {**r, "sessionId": sid("e")} for r in self.world if r["name"] not in ("work-1", "bg-1")]
        self.configs({"c": "/Users/me/.claude", "5": None, "e": "/Users/me/.claude", "6": "/Users/me/.claude", "d": None})
        self.login(".claude", ends=T + 60)
        self.login("unset", ends=T + 90 * 86400)
        self.agents(rows)
        gone = capacity.missing(capacity.pass_running([], T + 700), [], T + 700)
        with self.short(quiet=0.2, most=5, look=0.05):
            run = capacity.restore_run("true", gone, {"version": 1, "bootId": "boot-2", "state": "running", "by": "press", "pid": 1, "started": T + 700,
                                                      "ended": None, "why": None})
        capacity.write_json(capacity.restore_path(), run)
        return rows

    def told(self):
        """The `login` of each session of restore.json."""
        return {s["name"]: s["login"] for s in capacity.read_restore()["sessions"]}

    def asked(self):
        """How often `claude auth status` was asked, by login."""
        path = self.tmp / "asked"
        said = path.read_text().split() if path.exists() else []
        return {name: said.count(name) for name in set(said)}

    def test_restore_says_of_each_session_that_is_back_whether_its_login_is_out(self):
        self.out_world()
        self.assertEqual(self.told(), {"coord-1": "out", "slice-1": "out", "work-1": None, "deep-1": "ok", "idle-1": None},
                         "by the login of the session it runs as; null for one not back and where nothing is kept")
        self.assertEqual(self.asked(), {".claude": 1, "unset": 1}, "one question a login")
        lines = capacity.restore_lines(capacity.read_restore())
        self.assertEqual(lines[:4], ["Restore: 4 of 5 came back", f"came back: coord-1, slice-1 (as {sid('e')[:8]}), deep-1, idle-1",
                                     f"on a login that is out, type /login there: coord-1, slice-1 (as {sid('e')[:8]})", "did not come back: work-1"])

    def test_a_login_that_is_out_is_asked_again_once_a_minute_until_it_is_ok(self):
        rows = self.out_world()
        written = capacity.restore_path().stat().st_ino
        for t, times in ((715, 1), (755, 1), (760, 2), (775, 2), (820, 3)):
            self.at(T + t)
            capacity.look_logins(rows)
            self.assertEqual((self.asked()[".claude"], self.told()["coord-1"]), (times, "out"), t)
        self.assertEqual(capacity.restore_path().stat().st_ino, written, "nothing changed: nothing is written")
        self.login(".claude", ends=T + 90 * 86400)  # /login in coord-1
        self.at(T + 880)
        self.assertEqual(self.cli("running").returncode, 0)
        self.assertEqual(self.told(), {"coord-1": "ok", "slice-1": "ok", "work-1": None, "deep-1": "ok", "idle-1": None}, "one /login serves both")
        asked = self.asked()
        self.at(T + 9000)
        capacity.look_logins(rows)
        self.assertEqual((self.asked(), asked["unset"]), (asked, 1), "nobody is out: nothing is asked any more, nor one that was ok")

    def test_the_look_at_a_login_that_is_out_keeps_to_this_boot_to_who_is_listed_and_to_the_file_as_it_read_it(self):
        rows = self.out_world()
        path, kept = capacity.restore_path(), capacity.read_restore()
        self.login(".claude", ends=T + 90 * 86400)
        self.at(T + 900)

        def look(rows=rows, run=kept):
            capacity.write_json(path, run)
            capacity.look_logins(rows)
            return self.told()
        with self.booting(3, T + 800):
            self.assertEqual(look()["coord-1"], "out", "a run of another boot is history")
        self.assertEqual(look(run={**kept, "state": "running"})["coord-1"], "out", "a run at work writes its own")
        self.assertEqual(look()["coord-1"], "ok")
        self.assertEqual(look(rows=None)["coord-1"], "ok", "claude agents silent: asked all the same")
        with mock.patch.object(capacity, "login_answers", return_value={}):
            self.assertEqual(look(), {s["name"]: s["login"] for s in kept["sessions"]}, "no answer is no `ok`")
        self.login(".claude", ends=T + 60)
        (capacity.state_dir() / "login-check.json").unlink()
        left = look(rows=[r for r in rows if r["name"] != "coord-1"])
        self.assertEqual((left["coord-1"], left["slice-1"]), (None, "out"), "nobody can type /login in a session that is gone")
        cleared = [{**r, "sessionId": sid("a")} if r["name"] == "coord-1" else r for r in rows]
        self.configs({"a": None, "e": "/Users/me/.claude"})
        self.assertEqual([look(rows=cleared)[name] for name in ("coord-1", "slice-1")], ["ok", "out"], "a /clear: the one in its place is asked for")
        self.configs({"c": "/Users/me/.claude", "e": "/Users/me/.claude"})
        self.login(".claude", ends=T + 90 * 86400)
        (capacity.state_dir() / "login-check.json").unlink()
        with open(capacity.state_dir() / "restore.lock", "w") as held:
            capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
            self.assertEqual(look()["coord-1"], "out", "a run is at work: its own file comes")
        answers, new = capacity.login_answers, {**kept, "started": T + 899, "pid": 2}

        def meanwhile(*args):
            with open(capacity.state_dir() / "restore.lock", "w") as held:
                capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX | capacity.fcntl.LOCK_NB)  # free while the login is asked: a press is not refused
            capacity.write_json(path, new)
            return answers(*args)
        with mock.patch.object(capacity, "login_answers", side_effect=meanwhile):
            look()
        self.assertEqual(capacity.read_restore(), new, "another run ended meanwhile: its file stays")

    def test_the_restart_hold_queues_a_continuation_and_a_watchs_launch_and_launches_nothing(self):
        self.restart_env()
        app, rows, me = self.one_checkout()
        hold = self.claude / "capacity" / "restart-hold"
        self.assertEqual(capacity.hold_restart(rows, True, {}, t=T), (0, "restart hold set: every launch waits in the queue until "
                                                                     "the restart; `flowkit-capacity restart-hold off` lifts it"))
        self.assertEqual(json.loads(hold.read_text()), {"at": T, "by": "you"})
        self.assertEqual(capacity.status_lines(capacity.status(rows, T))[1],
                         f"restart hold · set {time.strftime('%Y-%m-%d %H:%M', time.localtime(T))} by you · every launch waits "
                         "in the queue until the restart · flowkit-capacity restart-hold off lifts it")
        self.assertNotIn("hold", json.loads((self.claude / "capacity" / "status.json").read_text()), "status.json is as it was")
        self.assertEqual(capacity.hold_restart(rows, True, me, t=T + 30)[1],
                         f"restart hold already set at {capacity.clock(T)} by you: every launch waits in the queue until the restart")
        code, msg = capacity.gate(rows, "4402", app, "demo", "demo-s2", "", ["next"], me, t=T + 60)  # the slice closes with spawn
        self.assertEqual(code, capacity.QUEUED)
        self.assertRegex(msg, r"^QUEUED #1, ~\d\d:\d\d · id=1 · restart hold$")
        code, msg = capacity.gate(rows, "4403", app, "demo", "demo-fix-1", "", ["fix"], {}, watch="app!12", t=T + 60)
        self.assertEqual((code, msg.rpartition(" · ")[2]), (capacity.QUEUED, "restart hold"))
        self.assertEqual([(e["name"], e["continuation"], e.get("watch")) for e in capacity.entries()],
                         [("demo-s2", True, None), ("demo-fix-1", False, "app!12")])
        code, msg = capacity.gate(rows, "4404", self.repo("lib"), "side", "side-s1", "", [], {}, dry=True, t=T + 60)
        self.assertRegex(msg, r"^QUEUED #3, ~\d\d:\d\d · restart hold \(dry run: nothing queued\)$")
        with mock.patch.object(capacity, "spawn") as spawned:
            self.assertEqual(capacity.drain(rows, t=T + 120), [])
            self.assertEqual(capacity.start(rows, "demo-fix-1", {}, t=T + 120),
                             (capacity.QUEUED, "id=2 demo-fix-1 waits for the restart hold: starts first after the restart, or "
                                               "once `flowkit-capacity restart-hold off` lifts it"))
            spawned.assert_not_called()
        data = capacity.restart_check(rows, {}, t=T + 120)  # it names the hold, and the busy slice waits for its own end alone
        self.assertEqual(([x["kind"] for s in data["sessions"] for x in s["reasons"]], data["hold"]), (["wait"], {"at": T, "by": "you"}))
        self.assertIn(f"restart hold set at {capacity.clock(T)} by you: every launch waits in the queue until the restart; "
                      "flowkit-capacity restart-hold off lifts it", [x["why"] for x in data["notes"]])
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()) as spawned:
            self.assertEqual(capacity.hold_restart(rows, False, {}, t=T + 180), (0, "restart hold lifted: the queue drains again"))
            self.assertEqual(spawned.call_args_list[0][0][0]["name"], "demo-fix-1", "the watch's launch first")
        self.assertEqual((hold.exists(), capacity.hold_restart(rows, False, {}, t=T + 200)), (False, (0, "no restart hold was set")))
        self.assertFalse([line for line in capacity.status_lines(capacity.status(rows, T + 200)) if line.startswith("restart hold")])
        self.assertEqual([(e["state"], e["by"]) for e in self.log_events() if e["event"] == "restart-hold"], [("on", "you"), ("off", "you")])

    def test_the_restart_hold_is_void_after_a_new_boot_and_the_first_drain_removes_it(self):
        self.restart_env()
        app, rows, me = self.one_checkout()
        hold = self.claude / "capacity" / "restart-hold"
        out = self.cli("restart-hold", "on", at=T)
        self.assertEqual((out.returncode, json.loads(hold.read_text())["at"]), (0, T), out.stderr)
        self.assertEqual(capacity.gate(rows, "4402", app, "demo", "demo-s2", "", ["next"], me, t=T + 60)[0], capacity.QUEUED)
        with mock.patch.object(capacity, "booted", return_value=None):
            self.assertEqual(capacity.restart_hold()["at"], T, "with the boot unknown it holds")
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_BOOT": str(T + 300)}):  # the machine restarted
            self.assertIsNone(capacity.restart_hold())
            self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo("lib"), "side", "side-s1", "", [], {}, t=T + 400),
                             (0, "new chain"))
            capacity.void_hold(T + 400)
            self.assertFalse(hold.exists())
            hold.write_text("not json")  # counts from its own time
            os.utime(hold, (T, T))
            self.assertEqual(capacity.drop(rows, "1", {}, t=T + 410)[0], 0)
            out = self.cli("drain", at=T + 420)  # the tick's, on an empty queue
            self.assertEqual((out.returncode, hold.exists()), (0, False), out.stderr)
        self.assertEqual([(e["state"], e.get("boot")) for e in self.log_events() if e["event"] == "restart-hold"],
                         [("on", None), ("void", T + 300), ("void", T + 300)])
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_BOOT": ""}), mock.patch.object(
                capacity.subprocess, "run", return_value=mock.Mock(stdout="{ sec = 1796568594, usec = 234222 } Sun Dec  6 16:49:54 2026\n")):
            self.assertEqual(capacity.booted(), 1796568594.0, "macOS's sysctl kern.boottime")

    def test_after_a_restart_launches_wait_for_the_sessions_from_before_it_a_restore_or_a_quarter_hour(self):
        rows, _ = self.restore_world()  # boot-2: slice-1 and work-1 ran in a tmux pane before it and are missing
        lib = self.repo("lib")
        stamp = self.claude / "capacity" / ".running"  # the tick's, when it starts a pass
        stamp.touch()
        os.utime(stamp, (T + 500, T + 500))
        self.assertIsNone(capacity.boot_hold(rows, T + 700), "no tick in this boot: no first pass, nothing holds")
        os.utime(stamp, (T + 690, T + 690))
        self.assertEqual(capacity.boot_hold(rows, T + 700), {"until": T + 600 + capacity.BOOT_HOLD, "names": ["slice-1", "work-1"]},
                         "the tick's first pass is under way: a reader turns the file from the boot's time, and writes nothing")
        self.assertIsNone(capacity.boot_hold(rows, T + 600 + capacity.BOOT_HOLD), "a pass that never writes holds no longer")
        with mock.patch.object(capacity, "booted", return_value=None):
            self.assertIsNone(capacity.boot_hold(rows, T + 700), "the boot's time unknown: no tick known in this boot, nothing holds")
        self.assertEqual(capacity.read_running()["bootId"], "boot-1")
        self.assertEqual(capacity.pass_running(None, T + 705)["before"]["turned"], T + 705,
                         "claude agents unknown: the boot's first pass writes its turn all the same")
        self.assertIsNone(capacity.pass_running(None, T + 708), "and nothing more in the same boot")
        self.assertEqual(capacity.pass_running(rows, T + 710)["before"]["turned"], T + 705, "kept within the boot")
        until = T + 705 + capacity.BOOT_HOLD
        code, msg = capacity.gate(rows, str(self.sleeper()), lib, "side", "side-s1", "", ["s1"], {}, t=T + 730)
        self.assertEqual((code, msg.rpartition(" · ")[2]), (capacity.QUEUED, "restart hold"))
        self.assertRegex(msg, rf"^QUEUED #1, ~{capacity.clock(until)} · ", "no earlier than the hold's end")
        kept = [json.loads((self.claude / "capacity" / "queue" / "1.json").read_text())["eta"],
                *[e["eta"] for e in self.log_events() if e["event"] == "queue"]]
        self.assertTrue(len(kept) == 2 and max(kept) < until, "the entry and the log keep the forecast: the hold floors what is shown")
        self.assertEqual(capacity.gate(rows, str(self.sleeper()), lib, "side", "side-s1", "", ["s1"], {}, t=T + 732),
                         (capacity.ALREADY, f"already queued as id=1 (#1, ~{capacity.clock(until)}): "
                                            f"flowkit-capacity start 1 launches it now"), "nor the line of one queued already")
        self.assertRegex(capacity.gate(rows, str(self.sleeper()), lib, "side", "side-s2", "", ["s2"], {}, dry=True, t=T + 732,
                                       forced="its line never ran")[1],
                         rf"^QUEUED #\d+, ~{capacity.clock(until)} · its line never ran", "nor a forced one's")
        code, msg = capacity.gate(rows, str(self.sleeper()), lib, "side", "side-fix-1", "", ["fix"], {}, watch="lib!3", t=T + 730)
        self.assertEqual((code, msg.rpartition(" · ")[2]), (capacity.QUEUED, "restart hold"), "a watch's launch too")
        with mock.patch.object(capacity, "spawn") as spawned:
            self.assertEqual(capacity.drain(rows, t=T + 740), [])
            self.assertEqual(capacity.start(rows, "side-s1", {}, t=T + 740),
                             (capacity.QUEUED, f"id=1 side-s1 waits for the restart hold after the restart: starts first once it ends, "
                                               f"{capacity.clock(until)} at the latest, or once `flowkit-capacity restart-hold off` lifts it"))
            spawned.assert_not_called()
        said = f"restart hold · after the restart · every launch waits in the queue until slice-1, work-1 are back, a restore has run, " \
               f"or {capacity.clock(until)} · flowkit-capacity restart-hold off lifts it"
        lines = capacity.status_lines(capacity.status(rows, T + 740), rows)
        self.assertIn(said, lines)
        self.assertEqual([line.split(" · ")[-1] for line in lines if line.startswith("queue ")][:1], [f"~{capacity.when(until)}"])
        self.assertNotIn("hold", json.loads((self.claude / "capacity" / "status.json").read_text()), "status.json is as it was")
        rows = rows + [r for r in self.world if r["name"] == "slice-1"]  # the restore brings slice-1 back
        self.assertEqual(capacity.boot_hold(rows, T + 745)["names"], ["work-1"])
        self.assertEqual(capacity.boot_hold(None, T + 745)["names"], ["slice-1", "work-1"], "claude agents unknown: the pass's back alone")
        for run, holds in (({"state": "running", "pid": self.sleeper(), "bootId": "boot-2"}, True),
                           ({"state": "running", "pid": self.gone(), "bootId": "boot-2"}, False),
                           ({"state": "done", "pid": 1, "bootId": "boot-2", "result": "partly"}, False),
                           ({"state": "done", "pid": 1, "bootId": "boot-2", "result": "declined"}, True),
                           ({"state": "done", "pid": 1, "bootId": "boot-1"}, True)):
            capacity.write_json(capacity.restore_path(), {"version": 1, **run})
            self.assertEqual(bool(capacity.boot_hold(rows, T + 750)), holds, run)
        capacity.restore_path().unlink()
        self.assertEqual((bool(capacity.boot_hold(rows, until - 1)), capacity.boot_hold(rows, until)), (True, None), "a quarter hour on")
        conf = self.conf.read_text()
        self.conf.write_text("")
        self.assertIsNone(capacity.boot_hold(rows, T + 750), "no restore_cmd: nothing to wait for")
        self.conf.write_text(conf)
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()) as spawned:
            self.assertEqual(capacity.hold_restart(rows, False, {}, t=T + 760), (0, "restart hold lifted: the queue drains again"))
            self.assertEqual([c[0][0]["name"] for c in spawned.call_args_list], ["side-fix-1", "side-s1"],
                             "the watch's launch, then the one `start` put first")
        mark = self.claude / "capacity" / "restart-hold-off"
        self.assertEqual(json.loads(mark.read_text()), {"at": T + 760, "by": "you", "bootId": "boot-2"})
        self.assertEqual((capacity.boot_hold(rows, T + 770), capacity.hold_restart(rows, False, {}, t=T + 770)),
                         (None, (0, "no restart hold was set")), "lifted for the rest of this boot")
        self.assertEqual(json.loads(mark.read_text())["at"], T + 770, "every off writes it")
        mark.write_text(json.dumps({"at": T, "by": "you", "bootId": "boot-1"}))
        self.assertTrue(capacity.boot_hold(rows, T + 770), "a lift in another boot lifts nothing")
        data = capacity.read_running()
        del data["before"]["turned"]
        capacity.write_json(capacity.running_path(), data)
        self.assertIsNone(capacity.boot_hold(rows, T + 770), "a boot the release before turned holds nothing")
        self.assertEqual([(e["state"], e["by"]) for e in self.log_events() if e["event"] == "restart-hold"], [("off", "you")])
        capacity.pass_running(rows, T + 1900)  # slice-1 runs again in boot-2
        with self.booting(3, T + 2000):  # work-1, missing since boot-2, did not run just before boot-3
            data = capacity.pass_running(rows, T + 2100)
            self.assertEqual([(s["name"], s["carried"]) for s in data["before"]["sessions"] if s["name"] in ("slice-1", "work-1")],
                             [("slice-1", False), ("work-1", True)])
            self.assertIsNone(capacity.boot_hold(rows, T + 2110), "a session carried on from an older boot holds nothing")

    def test_a_restart_hold_set_before_a_restart_goes_on_after_it_under_the_rule_of_the_hold_after_a_boot(self):
        rows, _ = self.restore_world()
        lib = self.repo("lib")
        os.environ.update({"FLOWKIT_CAPACITY_BOOT": str(T - 86400), "FLOWKIT_CAPACITY_BOOT_ID": "boot-1"})
        self.assertEqual(capacity.hold_restart(self.world, True, {}, t=T + 10)[0], 0)
        self.assertEqual(capacity.gate(self.world, str(self.sleeper()), lib, "side", "side-s1", "", ["s1"], {}, t=T + 20)[0],
                         capacity.QUEUED)
        os.environ.update({"FLOWKIT_CAPACITY_BOOT": str(T + 600), "FLOWKIT_CAPACITY_BOOT_ID": "boot-2"})  # the restart
        stamp = self.claude / "capacity" / ".running"  # the first tick starts a pass beside its drain
        stamp.touch()
        os.utime(stamp, (T + 690, T + 690))
        capacity.void_hold(T + 700)
        self.assertTrue((self.claude / "capacity" / "restart-hold").exists(), "the pass reads it first")
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()) as spawned:
            self.assertEqual(capacity.drain(rows, t=T + 700), [], "slice-1 and work-1 are missing: the launch waits on")
            self.assertIs(capacity.pass_running(rows, T + 701)["before"]["prepared"], False, "a hold with no limit prepares nothing")
            capacity.void_hold(T + 702)
            self.assertFalse((self.claude / "capacity" / "restart-hold").exists(), "its file goes at the tick after")
            self.assertTrue(capacity.status_lines(capacity.status(rows, T + 700), rows)[1].startswith("restart hold · after the restart"))
            self.conf.write_text("")
            self.assertEqual([e["name"] for e in capacity.drain(rows, t=T + 710)], ["side-s1"],
                             "without a restore_cmd the hold ends at the boot, as before")
            spawned.assert_called_once()


    # getting ready for a restart: the restart hold with a limit (restart-hold on --minutes)

    def at(self, t):
        """The clock of all that runs from here on, in this process and in those it starts."""
        os.environ["FLOWKIT_CAPACITY_NOW"] = str(t)

    def hold(self):
        """capacity/restart-hold as it is written."""
        return json.loads((self.claude / "capacity" / "restart-hold").read_text())

    def saver(self, more="echo saved 3 panes"):
        """A save_cmd that leaves a line in the file `saves` each time it runs."""
        script = self.tmp / "save.sh"
        script.write_text(f"#!/bin/sh\necho saved >> {self.tmp / 'saves'}\n{more}\n")
        script.chmod(0o755)
        return f"restore_cmd = /x/restore\nsave_cmd = {script}\n"

    def saves(self):
        path = self.tmp / "saves"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def passes(self, t, rows, mode="list"):
        """The tick's pass at `t`, with `rows` what `claude agents` lists then; the hold after it."""
        self.at(t)
        self.agents(rows, mode)
        capacity.pass_hold(rows if mode == "list" else None)
        return self.hold()

    def test_save_cmd_saves_tmux_and_each_end_of_it_is_told(self):
        self.restart_env()
        self.at(T + 5)
        state, left = self.claude / "capacity", self.tmp / "left.pid"
        state.mkdir()
        kept = state / "restore-check.json"
        self.conf.write_text("  save_cmd =  echo saved   # tonight's  \n[/w]\nsave_cmd = false\n")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(capacity.load_config()["save_cmd"], "echo saved   # tonight's", "taken whole")
        self.assertIn("capacity.conf:3: save_cmd belongs above the first [<repo path>] section", err.getvalue())
        for command, code, said in (
                ("echo one; echo 3 panes saved", 0, "3 panes saved"), ("true", 0, None),
                ("echo no tmux server runs >&2; exit 75", 75, "no tmux server runs"),
                ("echo wrote it; echo 2 panes of 9 >&2; exit 1", 1, "2 panes of 9"), ("exit 3", 3, "exit 3"),
                ("/x/no-such-save 2>/dev/null", 127, "exit 127")):
            kept.write_text("{}")
            self.assertEqual(capacity.save_tmux(command, []), ({"at": T + 5, "code": code, "said": said}, None), command)
            self.assertFalse(kept.exists(), "what restore_check said is from before the save")
        with mock.patch.object(capacity, "RESTORE_RUN", 0.5):
            self.assertEqual(capacity.save_tmux(f"sleep 30 & echo $! > {left}; wait", []),
                             ({"at": T + 5, "code": None, "said": "it did not end in 0.5 s"}, None))
        deadline = time.time() + 5
        while time.time() < deadline and capacity.pid_alive(int(left.read_text())):
            time.sleep(0.05)
        self.assertFalse(capacity.pid_alive(int(left.read_text())), "its whole process group went")
        kept.write_text("{}")
        self.assertEqual(capacity.save_tmux(None, []), ({"at": T + 5, "code": None, "said": "capacity.conf names no save_cmd"}, None))
        self.assertTrue(kept.exists(), "nothing was saved")
        self.assertEqual([(e["state"], e["code"]) for e in self.log_events()],
                         [("save", code) for code in (0, 0, 75, 1, 3, 127, None)])

    def test_save_cmd_runs_as_restore_cmd_does_with_a_locale_and_its_own_mark(self):
        self.restart_env()
        (self.claude / "capacity").mkdir()
        seen = self.tmp / "seen"
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "TMUX": "/tmp/tmux-1/default,1,0"}), \
                mock.patch.object(capacity, "region_locale", return_value="en_BG.UTF-8"), \
                mock.patch.object(capacity.sys, "platform", "darwin"):
            for name in ("LANG", "LC_ALL", "LC_CTYPE"):
                os.environ.pop(name, None)
            code = capacity.save_tmux(f"pwd > {seen}; env >> {seen}", [])[0]["code"]
        where, *env = seen.read_text().splitlines()
        self.assertEqual((code, where), (0, str(Path.home())))
        self.assertIn("LANG=en_BG.UTF-8", env, "without a locale tmux-resurrect writes an empty save and exits 0")
        self.assertIn("FLOWKIT_OWN_COMMAND=save_cmd", env)
        self.assertFalse([line for line in env if line.startswith(("CLAUDECODE=", "TMUX="))], "nothing of the session that asked")

    def test_tmux_is_not_saved_while_a_restore_runs_or_sessions_from_before_the_boot_are_awaited(self):
        rows, _ = self.restore_world()  # boot-2: slice-1 and work-1 are missing
        self.conf.write_text(self.saver())
        self.at(T + 710)
        capacity.pass_running(rows, T + 705)
        awaited = "the sessions from before the last restart are not back yet (slice-1, work-1)"
        self.assertEqual(capacity.save_tmux(capacity.load_config()["save_cmd"], rows), (None, awaited), "the save has them: not over it")
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold = self.passes(T + 711, rows)
        self.assertEqual((self.saves(), hold["saved"], hold["readyAt"], hold["steps"]), (0, None, None, [f"tmux waits to be saved: {awaited}"]),
                         "not ready with a restart that would lose them")
        with open(capacity.state_dir() / "restore.lock", "w") as held:
            capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
            hold = self.passes(T + 726, self.world)  # all are back, and the restore still runs
            self.assertEqual((self.saves(), hold["steps"]), (0, ["tmux waits to be saved: a restore is at work"]))
            hold = self.passes(T + 1910, self.world)
            self.assertEqual((hold["why"], hold["readyAt"], hold["saved"]), (
                "limit", T + 1910, {"at": T + 1910, "code": None, "said": "a restore is at work"}), "the limit waits for nobody")
        self.assertEqual((self.passes(T + 1971, self.world)["saved"]["code"], self.saves()), (0, 1), "over: saved now")
        locked = self.tmp / "locked"
        capacity.save_tmux(f"{sys.executable} -c 'import fcntl; fcntl.flock(open(\"{capacity.state_dir()}/restore.lock\"), 6)' 2> {locked}", self.world)
        self.assertIn("BlockingIOError", locked.read_text(), "and no restore starts while it saves")

    def test_restart_hold_on_minutes_writes_its_file_whole_and_fixes_its_limit_and_its_end(self):
        self.restart_env()
        self.at(T)
        _, rows, me = self.one_checkout()
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_OS": "26B131"}):
            code, msg = capacity.hold_restart(rows, True, me, minutes=20)
        clock = capacity.when
        self.assertEqual((code, msg), (0, f"getting ready for a restart: what runs has until {clock(T + 1200)}, and every launch waits in the "
                                          f"queue until the restart, until {clock(T + 4800)} at most; `flowkit-capacity restart-hold off` lifts it"))
        new = {"at": T, "by": capacity.runner(me), "bootId": "boot-1", "os": "26B131", "limit": T + 1200, "until": T + 4800,
               "readyAt": None, "why": None, "waits": None, "steps": None, "cost": None, "saved": None}
        self.assertEqual((self.hold(), capacity.restart_hold()), (new, new))
        self.assertEqual(self.log_events()[-1], {"t": T, "event": "restart-hold", "state": "on", "by": capacity.runner(me),
                                                 "limit": T + 1200, "until": T + 4800})
        line = lambda: capacity.status_lines(capacity.status(rows, T + 60))[1]
        said = f"restart hold · set {time.strftime('%Y-%m-%d %H:%M', time.localtime(T))} by {capacity.runner(me)} · %severy launch waits in " \
               f"the queue until the restart, until {clock(T + 4800)} at most · flowkit-capacity restart-hold off lifts it"
        self.assertEqual(line(), said % f"getting ready until {clock(T + 1200)} at most · ")
        turn = {"name": "demo-s1", "sessionId": sid("d"), "what": "turn", "since": None}
        capacity.write_json(self.claude / "capacity" / "restart-hold", {**new, "waits": [turn, {**turn, "what": "command"}], "panes": [sid("d")]})
        self.assertEqual(line(), said % f"getting ready until {clock(T + 1200)} at most, waits for demo-s1 · ", "each name once")
        self.assertNotIn("panes", capacity.restart_check(rows, {}, t=T + 60)["hold"], "a key of flowkit's own is in no answer")
        capacity.write_json(self.claude / "capacity" / "restart-hold", {**new, "readyAt": T + 300, "why": "quiet"})
        self.assertEqual(line(), said % f"ready since {clock(T + 300)} · ")
        self.assertEqual(capacity.gate(rows, "4402", self.tmp / "app", "demo", "demo-s2", "", ["next"], me, t=T + 60)[1].rpartition(" · ")[2],
                         "restart hold")
        self.assertEqual(capacity.start(rows, "demo-s2", {}, t=T + 61), (capacity.QUEUED, (
            f"id=1 demo-s2 waits for the restart hold: starts first after the restart, at {clock(T + 4800)} without one, or once "
            "`flowkit-capacity restart-hold off` lifts it")))
        self.assertIn(f"every launch waits in the queue until the restart, until {clock(T + 4800)} at most; flowkit-capacity restart-hold off "
                      "lifts it", "".join(x["why"] for x in capacity.restart_check(rows, {}, t=T + 60)["notes"]))
        with mock.patch.dict(os.environ, {"FLOWKIT_CAPACITY_OS": ""}):
            for out, platform, build in (("26B131\n", "darwin", "26B131"), ("", "linux", os.uname().release), ("", "darwin", None)):
                with mock.patch.object(capacity.subprocess, "run", return_value=mock.Mock(stdout=out)), \
                        mock.patch.object(capacity.sys, "platform", platform):
                    self.assertEqual(capacity.system_build(), build)

    def test_past_its_until_a_hold_holds_nothing_whoever_looks_and_the_drain_removes_it(self):
        self.restart_env()
        self.at(T)
        app, rows, me = self.one_checkout()
        path, until = self.claude / "capacity" / "restart-hold", T + 180
        capacity.hold_restart(rows, True, {}, minutes=1, keep=2)
        self.assertEqual(capacity.gate(rows, "4402", app, "demo", "demo-s2", "", ["next"], me, t=until - 1)[0], capacity.QUEUED)
        with mock.patch.object(capacity, "spawn", side_effect=lambda e: self.sleeper()) as spawned:
            self.assertEqual(capacity.drain(rows, t=until - 1), [])
            capacity.void_hold(until - 1)
            self.assertTrue(path.exists())
            self.at(until)
            self.assertIsNone(capacity.restart_hold())
            self.assertFalse([line for line in capacity.status_lines(capacity.status(rows, until), rows) if line.startswith("restart hold")])
            self.assertIsNone(capacity.restart_check(rows, {}, t=until)["hold"])
            self.assertEqual(capacity.gate(rows, str(self.sleeper()), self.repo("lib"), "side", "side-s1", "", [], {}, dry=True, t=until)[0], 0)
            before = path.read_text()
            capacity.pass_hold(rows)
            self.assertEqual(path.read_text(), before, "no pass writes into it")
            self.assertEqual([e["name"] for e in capacity.drain(rows, t=until)], ["demo-s2"], "the queue goes on, its file still there")
            spawned.assert_called_once()
        out = self.cli("drain")  # the tick's, on an empty queue too
        self.assertEqual((out.returncode, path.exists()), (0, False), out.stderr)
        self.assertEqual([(e["state"], e.get("t")) for e in self.log_events() if e["event"] == "restart-hold"], [("on", T), ("expired", until)])
        capacity.hold_restart(rows, True, {}, minutes=1, keep=1)
        self.at(until + 500)
        self.assertEqual(capacity.hold_restart(rows, False, {}),
                         (0, f"restart hold removed: it ended at {capacity.when(until + 120)}"))
        capacity.hold_restart(rows, True, {}, minutes=1, keep=1)
        self.at(until + 900)
        self.assertTrue(capacity.hold_restart(rows, True, {})[1].startswith("restart hold set: "), "a plain one in the place of one that ended")
        self.assertEqual(self.hold(), {"at": until + 900, "by": "you"})

    def test_a_restart_hold_over_one_that_stands(self):
        self.restart_env()
        self.at(T)
        _, rows, me = self.one_checkout()
        capacity.hold_restart(rows, True, {})
        self.at(T + 60)
        capacity.hold_restart(rows, True, me, minutes=20, keep=180)  # over a plain one
        first = self.hold()
        self.assertEqual((first["at"], first["by"], first["limit"], first["until"]),
                         (T + 60, capacity.runner(me), T + 1260, T + 60 + 200 * 60))
        capacity.write_json(self.claude / "capacity" / "restart-hold", first := {**first, "readyAt": T + 90, "saved": {"at": T + 61, "code": 0, "said": None}})
        self.at(T + 120)
        self.assertEqual(capacity.hold_restart(rows, True, {}), (0, (
            f"restart hold already set at {capacity.clock(T + 60)} by {capacity.runner(me)}: every launch waits in the queue until the restart, "
            f"until {capacity.when(first['until'])} at most")), "a plain on changes nothing")
        self.assertEqual(self.hold(), first)
        capacity.hold_restart(rows, True, {}, minutes=10)
        self.assertEqual((self.hold()["limit"], self.hold()["until"], self.hold()["readyAt"], self.hold()["saved"]),
                         (T + 720, T + 4320, None, None), "new times, and a new save")
        self.assertEqual(capacity.hold_restart(rows, False, {}), (0, "restart hold lifted: the queue drains again"))
        self.assertEqual((capacity.restart_hold(), json.loads((self.claude / "capacity" / "restart-hold-off").read_text())["at"]), (None, T + 120))
        for args in (["on", "--minutes", "0"], ["on", "--keep", "5"], ["on", "--minutes", "5", "--keep", "0"], ["off", "--minutes", "5"],
                     ["on", "--minutes", "soon"]):
            self.assertEqual((self.cli("restart-hold", *args).returncode, capacity.restart_hold()), (2, None), args)
        out = self.cli("restart-hold", "on", "--json", at=T + 130)
        self.assertEqual(json.loads(out.stdout), {"version": 1, "hold": {"at": T + 130, "by": capacity.runner(me)}, "said": (
            "restart hold set: every launch waits in the queue until the restart; `flowkit-capacity restart-hold off` lifts it")}, out.stderr)
        self.assertIsNone(json.loads(self.cli("restart-hold", "off", "--json", at=T + 140).stdout)["hold"])

    def test_getting_ready_saves_waits_for_what_runs_and_saves_again_once_nothing_is_left(self):
        lines = {"build": [tool_use(T - 900, "Bash", "t1", command="npm test", description="Test"), tool_result(T - 900, "t1", backgroundTaskId="b1"),
                           tool_use(T - 300, "Agent", "t2", description="Review"), tool_result(T - 300, "t2", isAsync=True, agentId="a2")],
                 "soak": [tool_use(T - 3700, "Bash", "t3", command="make soak", description="Soak"), tool_result(T - 3700, "t3", backgroundTaskId="b3")]}
        rows = self.cost_world("asks", "build", "soak", "works", conf=self.saver(), transcripts=lines)
        rows[0]["status"], rows[3]["status"] = "waiting", "busy"
        self.record(51003, sid("3"), "busy", (T - 120) * 1000)
        self.runs(60001, 51001, 900, 600, "npm test", "b1")
        self.runs(60003, 51002, 3700, 3700, "make soak", "b3")
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold = self.passes(T + 1, rows)
        self.assertEqual((self.saves(), hold["saved"]), (1, {"at": T + 1, "code": 0, "said": "saved 3 panes"}), "at the first pass")
        self.assertEqual([(w["name"], w["sessionId"], w["what"], w["since"]) for w in hold["waits"]], [
            ("works", sid("3"), "turn", T - 120), ("build", sid("1"), "command", T + 1 - 900), ("build", sid("1"), "agent", T - 300)],
            "not one at an open question, nor what has run for an hour")
        self.assertEqual((hold["readyAt"], hold["steps"], hold["cost"]["level"]), (None, [], "work"))
        self.assertEqual(hold["cost"]["text"], capacity.restart_check(rows, {})["cost"]["text"])
        rows[3]["status"] = "idle"  # its turn is over, and the test run and the agent have ended
        self.shells_file.write_text("".join(line for line in self.shells_file.read_text().splitlines(True) if "6000" in line and "60001" not in line and "60101" not in line))
        with (self.claude / "projects" / "-repo" / f"{sid('1')}.jsonl").open("a") as f:
            f.writelines(json.dumps(task_done(T + 20, task)) + "\n" for task in ("b1", "a2"))
        hold = self.passes(T + 31, rows)
        self.assertEqual((self.saves(), hold["saved"]["at"], hold["waits"], hold["readyAt"], hold["why"]), (2, T + 31, [], T + 31, "quiet"))
        self.assertIn('"Soak"', hold["cost"]["text"], "what it does not wait for is in the cost")
        rows[3]["status"] = "busy"
        hold = self.passes(T + 46, rows)
        self.assertEqual((hold["readyAt"], hold["why"], hold["waits"], self.saves()), (T + 31, "quiet", [], 2),
                         "a turn that begins later takes nothing back")
        self.assertIn("1 session is cut off and carries on by itself (works)", hold["cost"]["text"], "the cost says it")
        self.assertEqual((hold["limit"], hold["until"]), (T + 1200, T + 4800))
        self.assertEqual([(e["state"], e["t"], e.get("why")) for e in self.log_events() if e["event"] == "restart-hold"], [
            ("on", T, None), ("save", T + 1, None), ("save", T + 31, None), ("ready", T + 31, "quiet")])

    def test_the_boards_restart_hold_fixture_is_what_the_pass_writes(self):
        rows = self.cost_world("demo-s2", status="busy", conf=self.saver(), transcripts={"demo-s2": [
            tool_use(T - 900, "Bash", "t1", command="npm run e2e", description="Run the E2E suite"), tool_result(T - 900, "t1", backgroundTaskId="b1")]})
        self.record(51000, sid("0"), "busy", (T - 120) * 1000)
        self.runs(60001, 51000, 900, 600, "npm run e2e", "b1")
        lease = self.claude / "capacity" / "resources" / "emulator.json"
        lease.parent.mkdir(parents=True)
        lease.write_text(json.dumps({"session": "me", "name": "me", "story": "", "tree": "", "why": "test hold", "until": T + 9000, "taken": T}))
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold, board = self.passes(T + 1200, rows), fixture(HOLD_FIXTURE)
        self.assertEqual(shape(board), shape(hold))  # change the fixture with the file, and the board with it
        self.assertEqual(sorted(board), sorted(["at", "by", *capacity.HOLD_FIELDS, "looked", "panes"]))
        told = lambda x: (x["why"], [w["what"] for w in x["waits"]], x["steps"], x["cost"]["level"], x["saved"]["code"], x["saved"]["said"])
        self.assertEqual(told(board), told(hold))

    def test_getting_ready_with_nothing_to_wait_for_takes_one_pass_and_one_save_and_goes_on_without_a_save_cmd(self):
        rows = self.cost_world("a", conf=self.saver())
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold = self.passes(T + 1, rows)
        self.assertEqual((self.saves(), hold["readyAt"], hold["why"], hold["waits"], hold["cost"]), (
            1, T + 1, "quiet", [], {"level": "none", "text": "nothing is lost"}))
        self.conf.write_text("restore_cmd = /x/restore\n")
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold = self.passes(T + 2, rows)
        self.assertEqual((hold["saved"], hold["steps"], hold["readyAt"]), (
            {"at": T + 2, "code": None, "said": "capacity.conf names no save_cmd"}, [], T + 2), "no save, and no step of the user's")
        self.conf.write_text("save_cmd = /x\n")
        self.agents(rows)
        capacity.hold_restart(rows, True, {}, minutes=20)
        with mock.patch.object(capacity, "restart_look", side_effect=ValueError("odd")):
            self.at(T + 3)
            capacity.pass_hold(rows)
            self.assertEqual((self.hold()["cost"], self.hold()["waits"], self.hold()["readyAt"]), (
                {"level": "unknown", "text": "not known (odd)"}, None, None), "a look that fails is told, never taken for quiet")
            self.at(T + 1300)
            capacity.pass_hold(rows)
            self.assertEqual(self.hold()["why"], "limit", "and the clock goes on")

    def test_a_hold_is_ready_at_its_limit_with_who_still_works(self):
        rows = self.cost_world("a", status="busy", conf=self.saver())
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=1, keep=1)
        self.assertIsNone(self.passes(T + 1, rows)["readyAt"])
        self.assertIsNone(self.passes(T + 59, rows)["readyAt"])
        hold = self.passes(T + 60, rows)
        self.assertEqual((hold["readyAt"], hold["why"], [w["name"] for w in hold["waits"]], hold["saved"]["at"], self.saves()),
                         (T + 60, "limit", ["a"], T + 60, 2))
        rows[0]["status"] = "idle"
        self.assertEqual([w["name"] for w in self.passes(T + 75, rows)["waits"]], ["a"], "who still worked then")

    def test_the_clocks_run_while_claude_agents_is_silent(self):
        rows = self.cost_world("a", conf=self.saver())
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=2, keep=1)
        hold = self.passes(T + 1, [], mode="fail")
        self.assertEqual((hold["saved"]["code"], hold["waits"], hold["readyAt"], hold["cost"]), (
            0, None, None, {"level": "unknown", "text": "not known (claude agents did not answer)"}), "saved, and never taken for quiet")
        rows[0]["status"] = "busy"
        waits = self.passes(T + 16, rows)["waits"]
        self.assertEqual([w["name"] for w in waits], ["a"])
        hold = self.passes(T + 31, [], mode="fail")
        self.assertEqual((hold["waits"], hold["cost"]["level"]), (waits, "unknown"), "unknown is not that nobody is left")
        hold = self.passes(T + 120, [], mode="fail")
        self.assertEqual((hold["readyAt"], hold["why"], hold["waits"]), (T + 120, "limit", waits))
        self.at(T + 180)
        self.assertIsNone(capacity.restart_hold())

    def test_an_off_in_the_middle_of_a_pass_is_never_undone_and_a_new_hold_is_taken_up(self):
        rows = self.cost_world("a", conf=self.saver())
        path = self.claude / "capacity" / "restart-hold"
        run, look = capacity.run_restore, capacity.restart_look
        for where, real in (("run_restore", run), ("restart_look", look)):
            def meanwhile(*args, **kw):
                capacity.hold_restart(rows, False, {})
                return real(*args, **kw)
            self.at(T)
            capacity.hold_restart(rows, True, {}, minutes=20)
            with mock.patch.object(capacity, where, side_effect=meanwhile):
                self.at(T + 1)
                capacity.pass_hold(rows)
            self.assertFalse(path.exists(), f"off during {where}")

            def anew(*args, **kw):
                capacity.hold_restart(rows, False, {})
                capacity.hold_restart(rows, True, {})
                return real(*args, **kw)
            capacity.hold_restart(rows, True, {}, t=T, minutes=20)
            with mock.patch.object(capacity, where, side_effect=anew):
                capacity.pass_hold(rows)
            self.assertEqual(self.hold(), {"at": T + 1, "by": "you"}, f"off, and a plain hold set, during {where}")
            capacity.hold_restart(rows, False, {})
        calls = []

        def renewed(*args, **kw):
            calls.append(self.hold()["at"])
            if len(calls) == 1:
                self.at(T + 40)
                capacity.hold_restart(rows, True, {}, minutes=5)
            return run(*args, **kw)
        capacity.hold_restart(rows, True, {}, t=T, minutes=20)
        with mock.patch.object(capacity, "run_restore", side_effect=renewed):
            capacity.pass_hold(rows)
        self.assertEqual((calls, self.hold()["at"], self.hold()["limit"], self.hold()["readyAt"]), ([T, T + 40], T + 40, T + 340, T + 40),
                         "the pass at work goes on with the hold set anew, whose own first pass could not")

    def test_a_shutdown_starts_no_save_and_a_session_that_starts_is_saved(self):
        rows = self.cost_world("a", "b", conf=self.saver())
        a, b = {**rows[0], "status": "busy"}, rows[1]
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        self.passes(T + 1, [a, b])
        hold = self.passes(T + 16, [b])
        self.assertEqual((self.saves(), hold["readyAt"], hold["waits"]), (1, None, []), "who it waited for is gone: a shutdown takes sessions too")
        hold = self.passes(T + 31, [b])
        self.assertEqual((self.saves(), hold["readyAt"], hold["why"]), (2, T + 31, "quiet"), "still here at the next look: ready")
        self.assertEqual((self.passes(T + 100, [])["readyAt"], self.saves()), (T + 31, 2), "fewer sessions: no save")
        new = {**b, "sessionId": sid("7"), "name": "new", "pid": 51007}
        self.passes(T + 170, [b, new])
        self.assertEqual(self.saves(), 2, "in no pane: no restore brings it back")
        self.record(51007, sid("7"), "idle", (T + 160) * 1000)
        self.passes(T + 185, [b, new])
        self.assertEqual((self.saves(), self.hold()["readyAt"]), (3, T + 31))
        again = {**new, "sessionId": sid("8")}  # a /clear: another session in the same pane
        self.passes(T + 200, [b, again])
        self.assertEqual(self.saves(), 3, "a minute apart")
        self.passes(T + 246, [b, again])
        self.assertEqual(self.saves(), 4)

    def test_a_save_that_failed_is_a_step_stops_nothing_and_is_tried_again(self):
        rows = self.cost_world("a", conf=self.saver("echo 1 pane of 9 >&2; exit 1"))
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold = self.passes(T + 1, rows)
        self.assertEqual((hold["saved"]["code"], hold["saved"]["said"], hold["steps"], hold["readyAt"]),
                         (1, "1 pane of 9", ["tmux was not saved: 1 pane of 9"], T + 1))
        self.passes(T + 60, rows)
        self.assertEqual(self.saves(), 1)
        self.saver()
        hold = self.passes(T + 61, rows)
        self.assertEqual((self.saves(), hold["saved"]["code"], hold["steps"], hold["readyAt"]), (2, 0, [], T + 1), "its step goes")
        self.saver("echo no server; exit 75")
        capacity.hold_restart(rows, True, {}, minutes=20)
        hold = self.passes(T + 62, rows)
        self.assertEqual((hold["saved"]["code"], hold["steps"], hold["readyAt"]), (75, [], T + 62), "nothing to save is no failure")
        self.passes(T + 130, rows)
        self.assertEqual(self.saves(), 3)

    def test_a_save_that_fails_after_one_that_worked_is_tried_again_too(self):
        rows = self.cost_world("a", status="busy", conf=self.saver())
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        self.passes(T + 1, rows)
        self.saver("echo busy >&2; exit 1")
        rows[0]["status"] = "idle"
        hold = self.passes(T + 31, rows)
        self.assertEqual((self.saves(), hold["readyAt"], hold["steps"]), (2, T + 31, ["tmux was not saved: busy"]),
                         "the save at ready failed; the first one has the session")
        self.passes(T + 60, rows)
        self.assertEqual(self.saves(), 2, "a minute apart")
        self.saver()
        hold = self.passes(T + 92, rows)
        self.assertEqual((self.saves(), hold["saved"]["code"], hold["steps"]), (3, 0, []), "tried again though no session is new: its step goes")
        self.passes(T + 200, rows)
        self.assertEqual(self.saves(), 3, "one that worked is not made again")

    def test_a_timer_of_an_older_class_is_a_step_while_this_machine_gets_ready(self):
        rows = self.cost_world("a", conf=self.saver())
        for t, kind, lags in ((0, "daemon (3)", True), (100, "background (5)", True), (200, "interactive (4)", False), (300, None, False)):
            self.timer(kind)
            self.assertIs(capacity.timer_lags(), lags, kind)
            self.at(T + t)
            capacity.hold_restart(rows, True, {}, minutes=20)
            hold = self.passes(T + t + 1, rows)
            self.assertEqual((hold["steps"], hold["why"]), ([capacity.OLD_TIMER] if lags else [], "quiet"), "it holds nothing back")
        (self.tmp / "bin" / "launchctl").write_text("#!/bin/sh\necho 'state = running'\n")
        self.assertIs(capacity.timer_lags(), False, "an answer that does not say the class")
        (self.tmp / "bin" / "launchctl").unlink()
        self.assertIs(capacity.timer_lags(), False, "no launchd")
        self.timer("daemon (3)")
        self.assertEqual(capacity.restart_check(rows, {})["verdict"], "safe", "no step of restart-check's: it would move the exit code")
        self.conf.write_text(self.conf.read_text().replace("restore_cmd = /x/restore\n", ""))
        capacity.hold_restart(rows, True, {}, minutes=20)
        self.assertEqual(self.passes(T + 401, rows)["steps"], [capacity.OLD_TIMER], "flowkit's own way is a start of tmux too")
        self.tmux_cmd("/Users/me/bin/start-tmux")
        capacity.hold_restart(rows, False, {})
        capacity.hold_restart(rows, True, {}, minutes=20)
        self.assertEqual(self.passes(T + 402, rows)["steps"], [], "nothing comes back by itself anyway")

    def test_one_pass_at_a_time_and_one_that_finds_nothing_changed_costs_no_look(self):
        rows = self.cost_world("a", "b", status="busy", conf=self.saver())
        self.at(T)
        capacity.hold_restart(rows, True, {}, minutes=20)
        with open(self.claude / "capacity" / "restart-hold.lock", "w") as held:
            capacity.fcntl.flock(held, capacity.fcntl.LOCK_EX)
            self.assertEqual((self.passes(T + 1, rows)["saved"], self.saves()), (None, 0), "another pass is at work")
        with mock.patch.object(capacity, "restart_look", wraps=capacity.restart_look) as look:
            for t, status, looks in ((1, "busy", 1), (16, "busy", 1), (31, "idle", 2), (46, "idle", 2), (90, "idle", 2), (91, "idle", 3), (80, "idle", 4)):
                rows[1]["status"] = status
                self.passes(T + t, rows)
                self.assertEqual(look.call_count, looks, f"{t}: a status changed, or a minute passed; the last, a clock set back")
        self.assertTrue(self.lock_free())

    def test_a_hold_waits_for_every_session_that_works_not_only_for_those_that_come_back_by_themselves(self):
        rows = self.cost_world("a", "b", status="busy", conf="")  # no restore_cmd: both need the user after a restart
        data, waits = capacity.restart_look(rows, {}, T)
        self.assertEqual((data["cost"]["cut"], [(w["name"], w["what"]) for w in waits]), ([], [("a", "turn"), ("b", "turn")]))
        (self.tmp / "ps.txt").write_text("61001 python3 /x/bin/flowkit-spawn --name solo --single\n")
        self.assertEqual(capacity.restart_look(rows, {}, T)[1][-1], {"name": "solo", "sessionId": None, "what": "launch", "since": None},
                         "a launch on its way: its turn is about to begin")

    def test_restart_hold_on_minutes_from_a_shell_starts_its_first_pass_at_once(self):
        rows = self.cost_world("a", conf=self.saver())
        self.agents(rows)
        out = self.cli("restart-hold", "on", "--minutes", "20", "--keep", "30", "--json", at=T)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data["version"], data["hold"]["limit"], data["hold"]["until"], sorted(data["hold"])), (
            0, 1, T + 1200, T + 3000, sorted(["at", "by", *capacity.HOLD_FIELDS])), out.stderr)
        self.assertTrue(data["said"].startswith("getting ready for a restart: "))
        deadline = time.time() + 30
        while not self.hold()["readyAt"] and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual((self.hold()["readyAt"], self.hold()["why"], self.saves()), (T, "quiet", 1))
        self.assertTrue(capacity.running_path().exists(), "it is the tick's pass")
        self.assertEqual(self.cli("restart-hold", "off", at=T + 5).stdout, "restart hold lifted: the queue drains again\n")


if __name__ == "__main__":
    unittest.main()
