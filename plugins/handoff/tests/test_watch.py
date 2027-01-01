"""Run with `python3 -m unittest discover plugins/handoff/tests`. Each test gets its own config dir, a
sandbox repository whose HEAD is one doc commit ahead of `@{u}` (a close commits after its push), a
fake `glab` that answers hand-written JSON per call, stub `claude`, `tmux` and `caffeinate`, and a
clock it sets, so nothing reaches GitLab, a real session or the user's files. The tests of a launch
run a copy of the plugin's scripts beside a fake `flowkit-spawn` that answers what the test left it."""
import importlib.util
import inspect
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
WATCH = PLUGIN / "scripts" / "watch.py"
MR = "https://gitlab.com/g/p/-/merge_requests/12"
PIPELINE = "https://gitlab.com/g/p/-/pipelines/7"
PART = re.compile(r"^   (?:What happened|Why you|What to do|What to expect): .*\n?", re.M)  # a FOR ME step's four parts, which Lines holds


def bare(said):
    """A section's text, or its lines, without its steps' three parts: what these tests look at is each step's one line."""
    return PART.sub("", said) if isinstance(said, str) else [line for line in said if not PART.match(line)]
JOBS = [{"id": 31, "name": "rspec", "stage": "test", "web_url": "https://gitlab.com/g/p/-/jobs/31"},
        {"id": 32, "name": "lint", "stage": "test", "web_url": "https://gitlab.com/g/p/-/jobs/32"}]
SID = "11111111-1111-1111-1111-111111111111"
T0 = 1_800_000_000.0
GIT = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
       "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false"}
GLAB = """#!/bin/sh
d="{dir}"
echo "$PWD|$*" >> "$d/calls"
if [ "$1" = mr ]; then code=0; [ -f "$d/mr.exit" ] && read code < "$d/mr.exit"; exit "$code"; fi
[ -f "$d/sleep" ] && {{ read s < "$d/sleep"; sleep "$s"; }}
n=0; [ -f "$d/count" ] && read n < "$d/count"; n=$((n + 1)); echo "$n" > "$d/count"
for f in "$d/$n" "$d/last"; do
  [ -f "$f.err" ] && {{ cat "$f.err" >&2; exit 1; }}
  [ -f "$f.json" ] && exec cat "$f.json"
done
"""


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **GIT}).stdout.strip()


class Watch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = Path(tempfile.mkdtemp())
        origin, repo = cls.template / "origin.git", cls.template / "repo"
        git(cls.template, "init", "-q", "--bare", "-b", "main", str(origin))
        git(cls.template, "init", "-q", "-b", "main", str(repo))
        git(repo, "commit", "-q", "--allow-empty", "-m", "one")
        git(repo, "remote", "add", "origin", str(origin))
        git(repo, "push", "-q", "-u", "origin", "main")
        git(repo, "checkout", "-q", "-b", "feature")
        git(repo, "commit", "-q", "--allow-empty", "-m", "work")
        git(repo, "push", "-q", "-u", "origin", "feature")
        git(repo, "commit", "-q", "--allow-empty", "-m", "docs: the close's pick-up block")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.template, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        shutil.copytree(self.template, self.tmp, dirs_exist_ok=True)
        self.repo, self.origin = self.tmp / "repo", self.tmp / "origin.git"
        git(self.repo, "remote", "set-url", "origin", str(self.origin))
        self.pushed = git(self.repo, "rev-parse", "@{u}")
        self.claude = self.tmp / "claude"
        self.dir = self.claude / "flowkit" / "watches"
        self.answers = self.tmp / "glab"
        for d in (self.tmp / "bin", self.answers, self.dir):
            d.mkdir(parents=True)
        self.stub("glab", GLAB.format(dir=self.answers))
        self.stub("claude", f"#!/bin/sh\n[ \"$1\" = agents ] && exec cat {self.tmp / 'agents.json'}\n")
        self.stub("tmux", "#!/bin/sh\nexit 0\n")
        self.stub("caffeinate", f"#!/bin/sh\necho \"$@\" >> {self.tmp / 'caffeinate.calls'}\nexec sleep 60\n")
        (self.tmp / "agents.json").write_text("[]")
        self.script = WATCH
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("FLOWKIT_", "TMUX"))}, **GIT,
                    "CLAUDE_CONFIG_DIR": str(self.claude), "XDG_CONFIG_HOME": str(self.tmp / "xdg"), "HOME": str(self.tmp),
                    "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "CLAUDE_PID": "999999"}
        self.park()

    def tearDown(self):
        try:
            pid = int((self.dir / "poller.pid").read_text())
            if pid != os.getpid():  # a poller a test started; the parked pid is this process
                os.kill(pid, signal.SIGTERM)
        except (OSError, ValueError):
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stub(self, name, text):
        path = self.tmp / "bin" / name
        path.write_text(text)
        path.chmod(0o755)

    def park(self):
        """A fresh poller.pid of a live process: `add` and `ensure` start no poller of their own."""
        (self.dir / "poller.pid").write_text(str(os.getpid()))

    def watch(self, *args, at=None, env=None, cwd=None):
        return subprocess.run([sys.executable, str(self.script), *args], cwd=cwd or self.repo, capture_output=True, text=True,
                              env={**self.env, **({"FLOWKIT_WATCH_NOW": str(at)} if at else {}), **(env or {})})

    def add(self, *args, at=T0, **kw):
        out = self.watch("add", "--story", "st", *(args or ("--mr", MR)), at=at, **kw)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return out.stdout.split()[1]

    def says(self, *answers, last=None):
        """The fake glab's next answers, one per call (a str is its stderr with exit 1), then `last` for ever."""
        for old in self.answers.glob("*"):
            if old.name != "calls":
                old.unlink()
        for n, a in enumerate([*answers, last], 1):
            if a is not None:
                name = "last" if n > len(answers) else str(n)
                (self.answers / f"{name}.{'err' if isinstance(a, str) else 'json'}").write_text(a if isinstance(a, str) else json.dumps(a))

    def mr(self, status=None, sha=None, pipeline_sha=None, state="opened", **more):
        sha = sha or self.pushed
        head = status and {"id": 7, "sha": pipeline_sha or sha, "status": status, "web_url": PIPELINE}
        return {"state": state, "sha": sha, "target_branch": "main", "head_pipeline": head, **more}

    def poll(self, at, *answers, name=None, **kw):
        if answers or kw:
            self.says(*answers, **kw)
        out = self.watch("poll", *([name] if name else []), at=at)
        self.assertEqual((out.returncode, out.stderr), (0, ""))

    def arm(self, name="repo!12"):
        try:  # the watch may delete it between a look and the read
            return json.loads((self.dir / f"{name}.json").read_text())
        except FileNotFoundError:
            return None

    def story(self):
        path = self.claude / "stories" / "st.md"
        return path.read_text() if path.exists() else ""

    def events(self, name=None):
        path = self.claude / "capacity" / "log.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [e for e in events if e["event"] == "watch" and name in (None, e["name"])]

    def ops(self, name=None):
        return [e["op"] for e in self.events(name)]

    def calls(self):
        path = self.answers / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def until(self, test, what, seconds=10):
        deadline = time.time() + seconds
        while not test():
            self.assertLess(time.time(), deadline, f"waited {seconds} s for {what}")
            time.sleep(0.05)

    def handoff(self):
        """handoff.py's readers of a story file, which the board's tests hold to the same cases."""
        spec = importlib.util.spec_from_file_location("flowkit_handoff_rearm", self.script.parent / "handoff.py")
        hand = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude), "HOME": str(self.tmp)}):
            spec.loader.exec_module(hand)
        return hand

    @staticmethod
    def stamp(t, fmt="%Y-%m-%d %H:%M"):
        return time.strftime(fmt, time.localtime(t))


class Register(Watch):
    def test_add_arms_the_pushed_sha_not_head(self):
        out = self.watch("add", "--story", "St", "--mr", MR + "/diffs", "--left", "- S2 next", at=T0)
        self.assertEqual((out.stdout, out.stderr), (f"watching repo!12 · sha {self.pushed[:7]} · until green\n", ""))
        arm = self.arm()
        self.assertNotEqual(arm["sha"], git(self.repo, "rev-parse", "HEAD"), "HEAD is the close's doc commit")
        want = {"name": "repo!12", "story": "st", "kind": "gitlab-mr", "project": "g/p", "iid": 12, "url": MR,
                "sha": self.pushed, "tree": str(self.repo), "branch": "feature", "glab": str(self.tmp / "bin" / "glab"),
                "until": "green", "ready": False, "state": "pending", "armed": T0, "rev": 1}
        self.assertEqual({k: arm[k] for k in want}, want)
        self.assertEqual(arm["by"]["left"], "- S2 next")
        self.assertEqual(self.ops(), ["add"])
        self.assertEqual(self.calls(), [], "registering asks GitLab nothing: a close never waits for the network")

    def test_a_name_is_given_once_and_a_pending_arm_is_armed_again_in_place(self):
        self.assertEqual(self.add(), "repo!12")
        git(self.repo, "push", "-q")
        self.assertEqual(self.add(at=T0 + 60), "repo!12", "still pending: the same arm, at the new push")
        arm = self.arm()
        self.assertEqual((arm["sha"], arm["armed"], arm["rev"]), (git(self.repo, "rev-parse", "HEAD"), T0 + 60, 2))
        self.assertEqual(self.watch("drop", "repo!12", at=T0 + 120).stdout, "dropped repo!12\n")
        self.assertEqual(self.add(at=T0 + 180), "repo!12#2", "repo!12 has a section: it never names another arm")
        self.assertEqual(self.ops(), ["add", "arm", "done", "add"])
        self.assertEqual(self.add("--check", "exit 2", "--name", "repo!12"), "repo!12#3")

    def test_what_add_refuses(self):
        def refused(*args, **kw):
            out = self.watch("add", "--story", "st", *args, **kw)
            self.assertEqual((out.returncode, out.stdout), (1, ""))
            return out.stderr
        self.assertIn("merge request's URL", refused("--mr", "https://gitlab.com/g/p/-/issues/12"))
        self.assertIn("--ready ends a watch at green", refused("--mr", MR, "--ready", "--until", "merged"))
        self.assertIn("--check needs --name", refused("--check", "true"))
        dirs = [d for d in os.environ["PATH"].split(os.pathsep) if not os.access(os.path.join(d, "glab"), os.X_OK)]
        (self.tmp / "bin" / "glab").unlink()
        self.assertIn("glab is not on the PATH", refused("--mr", MR, env={"PATH": os.pathsep.join([str(self.tmp / "bin"), *dirs])}))
        git(self.repo, "checkout", "-q", "-b", "unpushed")
        self.assertIn("has no upstream", refused("--mr", MR))
        self.assertEqual(list(self.dir.glob("*.json")), [])

    def test_list_and_drop(self):
        self.assertEqual(self.watch("list").stdout, "no watch is open\n")
        self.add("--mr", MR, "--left", "nothing left")
        self.assertEqual(self.watch("list").stdout,
                         f"repo!12 · st · pending · sha {self.pushed[:7]} · armed {self.stamp(T0, '%H:%M')}\n")
        self.assertEqual(json.loads(self.watch("list", "--json").stdout)[0]["name"], "repo!12")
        self.assertIn("no watch named 'nope'", self.watch("drop", "nope").stderr)
        self.watch("drop", "repo!12", at=T0 + 300)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["poller.pid"], "the arm's file and lock went")
        self.assertEqual(self.story(), "\n".join([
            "# st", "", f"## repo!12 · {self.stamp(T0 + 300)}",
            f"Watch: dropped {self.stamp(T0 + 300, '%H:%M')} · sha {self.pushed[:7]} · 5 min · {MR}", "Next: none",
            "DONE - nothing new", "FOR ME - nothing new", f"OPEN - no longer watched: {MR}", "LEFT - nothing left", ""]))


class Poller(Watch):
    def probe(self):
        """A command arm that never answers, and writes what its poller hands a child: whole, since
        it writes again at every poll and a reader must not meet the file just emptied."""
        out = self.tmp / "env.out"
        return self.add("--check", f"env > {out}.new && mv {out}.new {out}; exit 2", "--name", "probe",
                        env={"FLOWKIT_WATCH_POLL": "0.2", "TMUX_PANE": "%1", "CLAUDE_CODE_ENTRYPOINT": "cli"})

    def pid(self):
        try:
            return int((self.dir / "poller.pid").read_text())
        except (OSError, ValueError):
            return None

    def test_one_poller_that_beats_keeps_awake_and_scrubs_its_children(self):
        (self.dir / "poller.pid").unlink()
        self.probe()
        self.until(lambda: (self.tmp / "env.out").exists() and self.pid(), "the poller add started")
        pid, beat = self.pid(), (self.dir / "poller.pid").stat().st_mtime
        second = self.watch("run", env={"FLOWKIT_WATCH_POLL": "0.2"})
        self.assertEqual((second.stdout, self.pid()), (f"a poller runs already (pid {pid})\n", pid))
        self.until(lambda: (self.dir / "poller.pid").stat().st_mtime > beat, "the next heartbeat")
        self.until((self.tmp / "caffeinate.calls").exists, "the keep-awake")
        self.assertEqual((self.tmp / "caffeinate.calls").read_text(), f"-i -w {pid}\n")
        keys = {line.partition("=")[0] for line in (self.tmp / "env.out").read_text().splitlines()}
        self.assertEqual(keys & {"CLAUDE_PID", "TMUX_PANE", "CLAUDE_CODE_ENTRYPOINT"}, set(),
                         "a child that kept them would be taken for the session that registered the watch")
        self.assertIn("CLAUDE_CONFIG_DIR", keys)
        self.watch("drop", "probe")
        self.until(lambda: self.pid() is None, "the poller to go with its last watch")

        def ended():  # the pidfile goes a moment before the process does
            try:
                os.kill(pid, 0)
            except OSError:
                return True

        self.until(ended, "the poller's process to end")

    def test_a_dead_pollers_pidfile_is_replaced_by_ensure(self):
        self.watch("ensure")
        self.assertEqual(self.pid(), os.getpid(), "no watch is open: nothing to start")
        self.probe()
        self.watch("ensure")
        self.assertEqual(self.pid(), os.getpid(), "a live poller with a fresh heartbeat holds it")
        dead = subprocess.Popen(["true"])
        dead.wait()
        (self.dir / "poller.pid").write_text(str(dead.pid))
        self.watch("ensure", env={"FLOWKIT_WATCH_POLL": "0.2"})
        self.until(lambda: self.pid() not in (None, dead.pid), "a new poller")
        os.utime(self.dir / "poller.pid", (0, 0))
        self.assertEqual(self.watch("run").stdout, f"a poller runs already (pid {self.pid()})\n",
                         "a stale heartbeat of a process that still is the poller: a Mac that slept")

    def test_a_poller_of_an_older_version_makes_way_for_this_one(self):
        own = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"]
        script = self.tmp / "old" / "watch.py"
        script.parent.mkdir()
        script.write_text("import time\ntime.sleep(60)\n")
        # nobody's child, as a poller is: one that ended would stay a zombie of this test, and count as alive
        old = int(subprocess.run(["sh", "-c", f'"{sys.executable}" "{script}" run > /dev/null 2>&1 & echo $!'],
                                 capture_output=True, text=True, check=True).stdout)
        self.addCleanup(lambda: alive() and os.kill(old, signal.SIGKILL))

        def alive():
            try:
                os.kill(old, 0)
                return True
            except OSError:
                return False

        def says(**version):
            (self.dir / "poller.kinds").write_text(json.dumps({"pid": old, "kinds": ["gitlab-mr", "gitlab-ref", "command"], **version}))

        (self.dir / "poller.pid").write_text(str(old))
        says(version="999.0.0")
        self.add("--check", "exit 2", "--name", "probe")
        self.assertTrue(alive(), "a newer one is left: a session started before the update ends nothing")
        says(version=own)
        self.watch("ensure")
        self.assertTrue(alive(), "this version's own")
        says()  # as one of 0.19.0 or older wrote it
        self.watch("ensure", env={"FLOWKIT_WATCH_POLL": "0.2"})
        self.assertFalse(alive(), "an update left it running: a fix in this script would wait for its last watch")

        def taken():
            try:
                said = json.loads((self.dir / "poller.kinds").read_text())
                return said["pid"] == self.pid() != old and said["version"] == own
            except (OSError, ValueError, KeyError):
                return False

        self.until(taken, "the poller that ensure started in its place, which says its version")

    def test_a_long_wait_for_a_merge_is_asked_less_often_and_keeps_nothing_awake(self):
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.mr("success"))
        spec = importlib.util.spec_from_file_location("flowkit_watch", WATCH)
        watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(watch)
        arm = self.arm()
        self.assertEqual([watch.pace(arm, T0 + 60 + minutes * 60) for minutes in (30, 31, 360, 361)], [1, 5, 5, 10])
        self.assertEqual(watch.pace({**arm, "phase": "target"}, T0 + 86400), 1, "the target's pipeline is asked for every minute")
        self.says(last=self.mr("success", merge_when_pipeline_succeeds=True))
        beat, late = self.dir / "poller.pid", T0 + 60 + 31 * 60
        beat.unlink()
        poller = subprocess.Popen([sys.executable, str(WATCH), "run"], cwd=self.tmp,
                                  env={**self.env, "FLOWKIT_WATCH_POLL": "0.2", "FLOWKIT_WATCH_NOW": str(late)})
        self.addCleanup(poller.wait)
        self.addCleanup(poller.terminate)
        self.until(lambda: self.arm()["polled"] == late, "the poller's ask")
        for _ in range(3):
            last = beat.stat().st_mtime
            self.until(lambda: beat.stat().st_mtime > last, "its next beat")
        self.assertFalse((self.tmp / "caffeinate.calls").exists(), "a merge can be days away")
        self.add("--check", "exit 2", "--name", "probe")
        self.until((self.tmp / "caffeinate.calls").exists, "the keep-awake, once an arm is asked every minute")

    def test_of_two_polls_one_wins(self):
        self.add()
        self.says(last=self.mr("success"))
        (self.answers / "sleep").write_text("0.5")
        env = {**self.env, "FLOWKIT_WATCH_NOW": str(T0 + 60)}
        both = [subprocess.Popen([sys.executable, str(WATCH), "poll"], cwd=self.repo, env=env) for _ in range(2)]
        self.assertEqual([p.wait() for p in both], [0, 0])
        self.assertEqual(len([c for c in self.calls() if "merge_requests/12" in c]), 2, "both asked")
        self.assertEqual(self.story().count("## repo!12 · "), 1)
        self.assertEqual(self.ops(), ["add", "green", "done"])
        self.assertIsNone(self.arm())


class Answers(Watch):
    def test_pending_then_green_is_a_section_through_record(self):
        self.add("--mr", MR, "--left", "- S2 next")
        self.poll(T0 + 60, self.mr("running"))
        self.assertEqual((self.arm()["answer"], self.story(), self.ops()), ("running", "", ["add"]))
        self.assertEqual(self.calls(), [f"{self.repo}|api projects/g%2Fp/merge_requests/12"], "asked in the watch's tree")
        self.poll(T0 + 120, self.mr("success"))
        self.assertEqual(self.story(), "\n".join([
            "# st", "", f"## repo!12 · {self.stamp(T0 + 120)}",
            f"Watch: pipeline green {self.stamp(T0 + 120, '%H:%M')} · sha {self.pushed[:7]} · 2 min · {MR}", "Next: none",
            "DONE - pipeline green", "FOR ME - nothing new", "OPEN - nothing", "LEFT - S2 next", ""]))
        self.assertEqual(self.ops(), ["add", "green", "done"])
        self.assertEqual([p.name for p in self.dir.glob("repo*")], [], "the arm's file and lock go with its section")

    def test_status_json_lists_an_arm_from_its_add_to_its_end(self):
        def listed():
            data = json.loads((self.claude / "capacity" / "status.json").read_text())
            return [(w["name"], w["story"], w["state"], w["sha"][:7]) for w in data["watches"]]
        self.add()
        self.assertEqual(listed(), [("repo!12", "st", "pending", self.pushed[:7])])
        self.add("--check", "exit 2", "--name", "smoke")
        self.poll(T0 + 60, self.mr("running"))
        self.assertEqual([name for name, *_ in listed()], ["repo!12", "smoke"])
        self.poll(T0 + 120, self.mr("success"), name="repo!12")
        self.assertEqual([name for name, *_ in listed()], ["smoke"], "gone with its section: a board reads no stale watch")
        self.assertEqual(self.watch("drop", "smoke", at=T0 + 180).stdout, "dropped smoke\n")
        self.assertEqual(listed(), [])

    def test_the_ends_that_need_the_user(self):
        link = "https://gitlab.com/g/p/-/pipelines/7"
        for n, (answer, what) in enumerate([(self.mr("canceled"), "pipeline canceled"), (self.mr("skipped"), "pipeline skipped"),
                                            (self.mr("manual"), "pipeline manual")], 1):
            name = self.add("--mr", f"https://gitlab.com/g/p/-/merge_requests/2{n}")
            self.poll(T0 + 60, answer, name=name)
            with self.subTest(what):
                said = self.story().split("## ")[-1]
                self.assertIn(f"\nWatch: {what} ", said)
                self.assertIn(f"\nNext: watching {name}#2\nDONE - nothing new\nFOR ME - Look at {name}: {what}.\n"
                              f"OPEN - {what}; {name}#2 sleeps until that changes\n", bare(said))
                self.assertIn(f"\n   What to do: look at {link}\n", said)
                self.assertEqual((self.ops(name), self.arm(f"{name}#2")["state"]), (["add", "report", "done"], "sleeping"),
                                 "told once, and the watch sleeps under its next name")
        name = self.add()
        self.poll(T0 + 60, self.mr(state="closed"), name=name)
        said = self.story().split("## ")[-1]
        self.assertIn("\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: MR closed.\nOPEN - MR closed\n", bare(said))
        self.assertIn(f"\n   What to do: look at {MR}\n   What to expect: this watch has ended and writes nothing more.\n", said)
        self.assertEqual((self.ops(name), self.arm("repo!12#2")), (["add", "report", "done"], None), "a request closed is a real end")
        name = self.add()
        self.poll(T0 + 60, self.mr("success", state="merged"), name=name)
        self.assertIn("\nDONE - MR merged\nFOR ME - nothing new\n", self.story().split("## ")[-1])
        self.assertNotIn("flowkit-watch add", self.story(), "no step holds a line that adds a watch again")

    def test_a_head_with_no_pipeline_is_reported_after_15_minutes(self):
        self.add()
        self.poll(T0 + 15 * 60, self.mr())
        self.assertEqual((self.arm()["answer"], self.story()), ("no pipeline yet", ""))
        self.poll(T0 + 15 * 60 + 1, self.mr())
        self.assertIn(f"FOR ME - Look at repo!12: no pipeline for {self.pushed[:7]} after 15 min.\n", self.story())

    def test_a_moved_head_retargets_and_its_old_red_is_never_reported(self):
        self.add()
        moved = "b" * 40
        self.poll(T0 + 60, self.mr("failed", sha=moved, pipeline_sha=self.pushed))
        arm = self.arm()
        self.assertEqual((arm["sha"], arm["targeted"], arm["armed"], arm["retargets"]), (moved, T0 + 60, T0, 1))
        self.assertEqual(self.story(), f"# st\n> watch repo!12 · retarget bbbbbbb · {self.stamp(T0 + 60)}\n",
                         "an interim line, never a section: the promise stays open")
        self.assertEqual(self.ops(), ["add", "retarget"])
        self.poll(T0 + 16 * 60, self.mr("running", sha=moved))
        self.assertEqual(self.arm()["answer"], "running", "the new head has its own 15 minutes")
        self.poll(T0 + 17 * 60, self.mr("success", sha=moved))
        self.assertIn("Watch: pipeline green ", self.story())
        self.assertIn(" · sha bbbbbbb · 17 min · ", self.story())

    def test_a_retarget_racing_an_add_loses(self):
        self.add()
        git(self.repo, "push", "-q")
        with mock.patch.dict(os.environ, {**self.env, "FLOWKIT_WATCH_NOW": str(T0 + 60)}):
            spec = importlib.util.spec_from_file_location("flowkit_watch", WATCH)
            watch = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(watch)

            def ask(arm, t):  # the answer is on its way while the fix's close arms the same MR again
                self.add(at=T0 + 61)
                return watch.answer("retarget", "retarget bbbbbbb", sha="b" * 40, target="main")
            with mock.patch.object(watch, "ask", ask):
                watch.poll("repo!12")
        arm = self.arm()
        self.assertEqual((arm["sha"], arm["armed"], arm["retargets"]), (git(self.repo, "rev-parse", "HEAD"), T0 + 61, 0))
        self.assertEqual((self.ops(), self.story()), (["add", "arm"], ""))

    def test_a_merged_results_pipeline_counts_at_the_second_poll(self):
        """Its sha is the merge result's, so right after a push it cannot be told from the last head's."""
        self.add()
        merged_result = self.mr("failed", pipeline_sha="c" * 40)
        self.poll(T0 + 60, merged_result)
        self.assertEqual((self.arm()["answer"], self.story()), ("failed, asked once more", ""))
        self.poll(T0 + 120, self.mr("running", pipeline_sha="c" * 40))
        self.poll(T0 + 180, self.mr("success", pipeline_sha="c" * 40))
        self.assertEqual(self.story(), "", "another status than the one seen: asked once more again")
        self.poll(T0 + 240, self.mr("success", pipeline_sha="c" * 40))
        self.assertIn("DONE - pipeline green\n", self.story())

    def test_fifteen_errors_in_a_row_are_a_broken_watch(self):
        self.add()
        for n in range(1, 15):
            self.poll(T0 + n * 60, last="glab: 401 Unauthorized")
        self.assertEqual((self.arm()["errors"], self.arm()["answer"], self.ops()), (14, "error: glab: 401 Unauthorized", ["add", "error"]))
        self.poll(T0 + 15 * 60, self.mr("running"))
        self.assertEqual(self.arm()["errors"], 0, "an answer ends the row")
        for n in range(16, 31):
            self.poll(T0 + n * 60, last="glab: 401 Unauthorized")
        self.assertIn("FOR ME - Look at repo!12: watch broken: glab: 401 Unauthorized.\n", self.story())
        self.assertEqual(self.ops(), ["add", "error", "error", "report", "done"])

    def test_the_deadline_is_six_hours_from_the_last_move(self):
        self.add()
        moved = self.mr("running", sha="b" * 40)
        self.poll(T0 + 3600, moved)
        self.poll(T0 + 7 * 3600, moved)
        self.assertNotIn("\n## ", self.story(), "six hours from the retarget, not from the arm")
        self.poll(T0 + 7 * 3600 + 1, moved)
        self.assertIn("FOR ME - Look at repo!12: no result in 6 h.\n   What happened: no result in 6 h (last answer: running) at ", self.story())
        self.assertEqual((self.ops("repo!12"), self.arm("repo!12#2")["state"]), (["add", "retarget", "deadline", "done"], "sleeping"))

    def test_a_ref_arm_asks_for_the_refs_pipeline_at_its_sha(self):
        main = git(self.repo, "rev-parse", "origin/main")
        self.assertEqual(self.add("--ref", "main", "--project", "g/p"), "repo@main")
        self.poll(T0 + 60, [])
        self.assertEqual(self.calls(), [f"{self.repo}|api projects/g%2Fp/pipelines?ref=main&sha={main}"])
        self.poll(T0 + 120, [{"status": "success", "web_url": "u"}, {"status": "failed"}])
        self.assertIn(f"Watch: main pipeline green {self.stamp(T0 + 120, '%H:%M')} · sha {main[:7]} · 2 min\n", self.story())

    def test_a_command_arm_answers_by_its_exit(self):
        code = self.tmp / "code"
        name = self.add("--check", f'echo "$FLOWKIT_WATCH_NAME in $PWD"; exit $(cat {code})', "--name", "build")
        code.write_text("2")
        self.poll(T0 + 60)
        self.assertEqual(self.arm(name)["answer"], f"build in {self.repo}")
        code.write_text("3")
        self.poll(T0 + 120)
        self.assertEqual(self.arm(name)["errors"], 1, "any other exit is an error")
        code.write_text("1")
        self.poll(T0 + 180)
        self.assertIn(f"FOR ME - Look at build: check red: build.\n   What happened: check red: build in {self.repo} at ", self.story())
        self.assertEqual(self.calls(), [], "no glab for a command")

    def test_a_repos_check_answers_for_its_merge_requests(self):
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(f"[{self.repo}]\nslots = 1\ncheck = echo device tests passed on $FLOWKIT_WATCH_SHA\n")
        self.add()
        self.poll(T0 + 60, self.mr("failed", sha="b" * 40))
        self.assertEqual(self.arm()["sha"], "b" * 40, "the MR still says where the head is")
        self.poll(T0 + 120, self.mr("failed", sha="b" * 40))
        self.assertIn(f"DONE - check green: device tests passed on {'b' * 40}\n", self.story())


class Green(Watch):
    def test_ready_takes_the_mr_out_of_draft_before_the_section(self):
        self.add("--mr", MR, "--ready", "--left", "nothing left")
        self.poll(T0 + 60, self.mr("success"))
        self.assertEqual(self.calls()[-1], f"{self.repo}|mr update 12 --ready")
        self.assertIn("DONE - pipeline green; MR ready\nFOR ME - nothing new\n", self.story())
        self.add("--mr", MR, "--ready")
        self.says(self.mr("success"))
        (self.answers / "mr.exit").write_text("1")
        self.poll(T0 + 60)
        self.assertIn(f"DONE - pipeline green; MR still Draft\nFOR ME - Take repo!12 out of Draft.\n", self.story())
        self.assertIn(f"   What to do: mark the MR ready on the forge: {MR}\n", self.story())

    def test_left_comes_from_the_close_that_registered_the_watch(self):
        sid = "11111111-2222-3333-4444-555555555555"
        self.add("--mr", MR, "--session", sid)
        (self.claude / "stories").mkdir()
        (self.claude / "stories" / "st.md").write_text(
            f"# st\n\n## s5 · 2027-01-15 08:00\nSession: {sid} · Repo: /Users/me/repo\nNext: watching repo!12\nDONE\n- pushed\n"
            "FOR ME\n- nothing\nOPEN\n- nothing\nLEFT\n- the review\n- the release\n> launched other · 2027-01-15 08:01\n")
        self.poll(T0 + 60, self.mr("success"))
        self.assertTrue(self.story().endswith("OPEN - nothing\nLEFT\n- the review\n- the release\n"), self.story())

    def test_a_close_its_poller_did_not_finish_is_finished_once(self):
        self.add("--mr", MR, "--ready")
        dead = subprocess.Popen(["true"])
        dead.wait()
        half = {**self.arm(), "state": "closing", "closer": dead.pid, "claimed": time.time(), "did": ["ready"], "ready_error": "",
                "outcome": {"kind": "green", "what": "pipeline green", "at": T0 + 60, "link": ""}}
        (self.dir / "repo!12.json").write_text(json.dumps(half))
        self.poll(T0 + 120)
        self.poll(T0 + 180)
        self.assertEqual(self.story().count("## repo!12 · "), 1)
        self.assertIn("DONE - pipeline green; MR ready\n", self.story())
        self.assertEqual((self.calls(), self.arm()), ([], None), "the MR was readied before the poller died: not again")

    def merged(self, **more):
        return self.mr("success", state="merged", merge_commit_sha=self.pushed, **more)

    def test_until_merged_waits_for_the_merge_then_the_targets_pipeline(self):
        self.add("--mr", MR, "--until", "merged", "--left", "nothing left")
        self.poll(T0 + 60, self.mr("success", merge_when_pipeline_succeeds=True, detailed_merge_status="not_approved"))
        self.assertEqual((self.arm()["phase"], self.story(), self.ops()), ("merge", "", ["add", "green"]))
        for n in (2, 3):
            self.poll(T0 + n * 60, self.mr("success", merge_when_pipeline_succeeds=True, detailed_merge_status="not_approved"))
        self.assertEqual(self.story(), f"# st\n> watch repo!12 · waiting for approval · {self.stamp(T0 + 120)}\n", "said once")
        git(self.origin, "update-ref", "refs/heads/main", self.pushed)
        self.poll(T0 + 240, self.merged())
        arm = self.arm()
        self.assertEqual((arm["phase"], arm["merged_sha"], arm["target"]), ("target", self.pushed, "main"))
        self.assertEqual((git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), git(self.repo, "rev-parse", "HEAD")),
                         ("main", self.pushed), "switched to the default branch and pulled")
        self.assertEqual(git(self.repo, "rev-parse", "feature"), git(self.repo, "rev-parse", "feature@{0}"),
                         "the close's doc commit was never pushed: the branch that holds it stays")
        self.poll(T0 + 300, [])
        self.poll(T0 + 360, [{"status": "success"}])
        self.assertEqual(self.calls()[-1], f"{self.repo}|api projects/g%2Fp/pipelines?ref=main&sha={self.pushed}")
        self.assertEqual(self.story().split("\n\n")[1], "\n".join([
            f"## repo!12 · {self.stamp(T0 + 360)}",
            f"Watch: merged; main pipeline green {self.stamp(T0 + 360, '%H:%M')} · sha {self.pushed[:7]} · 6 min · {MR}",
            "Next: none", "DONE - merged; main pipeline green; back on main, feature kept (it has commits the merge did not take)",
            "FOR ME - nothing new", "OPEN - nothing", "LEFT - nothing left", ""]))
        self.assertEqual(self.ops(), ["add", "green", "merged", "done"])

    def test_a_branch_the_merge_took_whole_is_deleted_and_a_red_target_reported(self):
        git(self.repo, "reset", "-q", "--hard", "@{u}")
        self.add("--mr", MR, "--until", "merged", "--on-green-run", "echo moved")
        git(self.origin, "update-ref", "refs/heads/main", self.pushed)
        self.poll(T0 + 60, self.merged())
        self.assertEqual(git(self.repo, "branch", "--format", "%(refname:short)"), "main")
        self.poll(T0 + 120, [{"status": "failed", "web_url": "https://gitlab.com/g/p/-/pipelines/9"}])
        self.assertIn("FOR ME - Look at repo!12: merged; main pipeline red.\n", self.story())
        self.assertIn("   What to do: look at https://gitlab.com/g/p/-/pipelines/9; its on-green was not run, your call: `echo moved`\n",
                      self.story())
        self.assertNotIn("exit 0", self.story())
        self.assertEqual(self.ops(), ["add", "merged", "report", "done"], "a red target is his call: a fix there is a new MR")

    def test_a_target_left_on_manual_jobs_is_green_unless_a_failed_job_blocks_it(self):
        mark = self.tmp / "labelled"
        self.add("--mr", MR, "--until", "merged", "--on-green-run", f"echo x > {mark}")
        self.poll(T0 + 60, self.merged())
        manual = [{"id": 9, "status": "manual", "web_url": "https://gitlab.com/g/p/-/pipelines/9"}]
        self.poll(T0 + 120, manual, [{"id": 41, "status": "failed", "allow_failure": True}], [])
        scope = "?scope[]=failed&scope[]=canceled&scope[]=created&per_page=100"
        self.assertEqual(self.calls()[-2:], [f"{self.repo}|api projects/g%2Fp/pipelines/9/jobs{scope}",
                                             f"{self.repo}|api projects/g%2Fp/pipelines/9/bridges{scope}"])
        self.assertIn("\nWatch: merged; main pipeline green, manual jobs left ", self.story())
        self.until(mark.exists, "the on-green run")
        self.assertEqual(self.ops(), ["add", "merged", "done"])
        for n, (jobs, bridges, said) in enumerate([
                ([{"id": 42, "status": "failed", "allow_failure": False}], [], "manual, with a failed job"),
                ([{"id": 43, "status": "canceled", "allow_failure": False}], [], "manual, with a failed job"),
                ([], [{"id": 44, "status": "failed", "allow_failure": False}], "manual, with a failed job"),
                ([{"id": 45, "status": "created", "allow_failure": False}], [], "manual, jobs wait behind a manual one")]):
            name = f"again{n}"
            self.add("--mr", MR, "--until", "merged", "--name", name)
            self.poll(T0 + 180, self.merged(), name=name)
            self.poll(T0 + 240, manual, jobs, bridges, name=name)
            self.assertIn(f"FOR ME - Look at {name}: merged; main pipeline {said}.", self.story(), said)
            self.assertIn("What to do: look at https://gitlab.com/g/p/-/pipelines/9", self.story(), said)
            self.assertEqual(self.ops(name), ["add", "merged", "report", "done"], said)

    def test_a_target_cancelled_by_a_later_push_is_judged_by_the_pipeline_that_holds_the_merge(self):
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.merged())
        cancelled = [{"id": 9, "sha": self.pushed, "status": "canceled", "source": "push"}]
        later = [{"id": 10, "sha": "c" * 40, "status": "running", "web_url": "https://gitlab.com/g/p/-/pipelines/10"}]
        self.poll(T0 + 120, cancelled, later, {"id": self.pushed})
        self.assertEqual(self.calls()[-2:], [f"{self.repo}|api projects/g%2Fp/pipelines?ref=main&source=push&per_page=1",
                                             f"{self.repo}|api projects/g%2Fp/repository/merge_base?refs[]={self.pushed}"
                                             f"&refs[]={'c' * 40}"])
        self.assertEqual((self.arm()["phase"], self.ops()), ("target", ["add", "merged"]), "the later one still runs")
        self.poll(T0 + 180, cancelled, [{**later[0], "status": "manual"}], {"id": self.pushed}, [], [])
        self.assertIn("\nWatch: merged; main pipeline green, manual jobs left (a later pipeline, at ccccccc) ", self.story())
        self.assertEqual(self.ops(), ["add", "merged", "done"])
        for n, (answers, said) in enumerate([
                (([{**later[0], "status": "failed"}], {"id": self.pushed}), "red (a later pipeline, at ccccccc)"),
                (([{**later[0], "status": "success"}], {"id": "d" * 40}), "canceled"),
                ((cancelled,), "canceled"),
                (("glab: 404 Not Found",), "canceled")]):
            name = f"again{n}"
            self.add("--mr", MR, "--until", "merged", "--name", name)
            self.poll(T0 + 240, self.merged(), name=name)
            self.poll(T0 + 300, cancelled, *answers, name=name)
            self.assertIn(f"\nWatch: merged; main pipeline {said} ", self.story(), said)
            self.assertEqual(self.ops(name), ["add", "merged", "report", "done"], said)

    def test_every_end_after_the_merge_says_merged_first(self):
        self.add("--mr", MR, "--until", "merged")
        git(self.origin, "update-ref", "refs/heads/main", self.pushed)
        self.poll(T0 + 60, self.merged())
        self.poll(T0 + 120, [{"status": "running"}])
        self.poll(T0 + 60 + 6 * 3600 + 1, [{"status": "running"}])
        self.assertIn("\nWatch: merged; no result in 6 h (last answer: running) ", self.story(), "the board reads it as merged")
        self.assertIn("\nFOR ME - Look at repo!12: merged; no result in 6 h.\n", self.story())
        self.add("--mr", MR, "--until", "merged", "--name", "again")
        self.poll(T0 + 7 * 3600, self.merged(), name="again")
        self.assertEqual(self.watch("drop", "again", at=T0 + 7 * 3600 + 60).returncode, 0)
        self.assertIn(f"## again · {self.stamp(T0 + 7 * 3600 + 60)}\nWatch: merged; dropped ", self.story())

    def test_a_tree_somebody_works_in_stays_on_its_branch(self):
        (self.tmp / "agents.json").write_text(json.dumps([
            {"sessionId": "a", "pid": os.getpid(), "cwd": str(self.repo), "name": "st-report", "status": "idle"},
            {"sessionId": "b", "pid": os.getpid(), "cwd": str(self.repo), "name": "next-slice", "status": "busy"}]))
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.merged())
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "feature")
        self.assertEqual(self.story(), f"# st\n> watch repo!12 · merged; {self.repo} left on feature: session next-slice "
                                       f"works there · {self.stamp(T0 + 60)}\n")

    def test_a_conflict_and_an_auto_merge_seen_on_then_off_are_reported_at_the_second_poll_and_the_watch_goes_on(self):
        self.add("--mr", MR, "--until", "merged", "--left", "nothing left")
        self.poll(T0 + 60, self.mr("success"))
        conflict = self.mr("success", has_conflicts=True)
        self.poll(T0 + 120, conflict)
        self.assertEqual((self.arm()["answer"], self.story()), ("merge blocked: conflict", ""),
                         "the moment between green and the merge looks the same")
        self.poll(T0 + 180, conflict)
        self.assertEqual(bare(self.story()), "\n".join([
            "# st", "", f"## repo!12 · {self.stamp(T0 + 180)}",
            f"Watch: merge blocked: conflict {self.stamp(T0 + 180, '%H:%M')} · sha {self.pushed[:7]} · 3 min · {MR}",
            "Next: watching repo!12#2", "DONE - nothing new", "FOR ME - Look at repo!12: merge blocked: conflict.",
            "OPEN - merge blocked: conflict; repo!12#2 waits for the merge", "LEFT - nothing left", ""]))
        heir = self.arm("repo!12#2")
        self.assertEqual((self.arm(), heir["state"], heir["phase"], heir["until"], heir["armed"], heir["reported"]),
                         (None, "pending", "merge", "merged", T0, [["merge blocked: conflict", self.pushed]]))
        self.assertEqual((self.ops("repo!12"), self.ops("repo!12#2")), (["add", "green", "blocked", "done"], ["add"]))
        for n in (4, 5):
            self.poll(T0 + n * 60, conflict)
        self.assertEqual((self.story().count("\n## "), self.arm("repo!12#2")["answer"]), (1, "merge blocked: conflict"),
                         "one reason is told once per head")
        self.poll(T0 + 360, self.mr("success", merge_when_pipeline_succeeds=True))
        self.assertEqual(self.arm("repo!12#2")["automerge"], self.pushed, "seen on, at the head")
        for n in (7, 8):
            self.poll(T0 + n * 60, self.mr("success", merge_when_pipeline_succeeds=False))
        self.assertIn(f"\nNext: watching repo!12#3\nDONE - nothing new\nFOR ME - Look at repo!12: auto-merge is off.\n",
                      self.story().split("\n## ")[-1], "seen on, then off: nothing was pushed since")
        moved = "b" * 40
        self.poll(T0 + 540, self.mr("running", sha=moved))
        self.poll(T0 + 600, self.mr("success", sha=moved))
        for n in (11, 12, 13):
            self.poll(T0 + n * 60, self.mr("success", sha=moved, has_conflicts=True))
        heir = self.arm("repo!12#4")
        self.assertEqual((heir["sha"], heir["reported"][1:], self.story().count("\n## ")),
                         (moved, [["auto-merge is off", self.pushed], ["merge blocked: conflict", moved]], 3), "told again for the new head")
        other = self.add("--mr", "https://gitlab.com/g/p/-/merge_requests/13", "--until", "merged")
        for n in (1, 2):
            self.poll(T0 + n * 60, self.mr("success", sha=moved), name=other)
        self.assertEqual(self.arm(other)["retargets"], 1, "added from a tree at another commit")
        for n in (3, 4, 5):
            self.poll(T0 + n * 60, self.mr("success", sha=moved, merge_when_pipeline_succeeds=False), name=other)
        self.assertEqual((self.story().count("\n## "), self.arm(other)["answer"], self.story().splitlines()[-1]),
                         (3, "waiting for the merge: auto-merge is off",
                          f"> watch {other} · waiting for the merge: auto-merge is off · {self.stamp(T0 + 180)}"),
                         "a watch added from another commit saw no push, and never saw auto-merge on: no step")

    def test_a_green_merge_request_whose_auto_merge_was_never_on_waits_with_a_line_until_its_merge(self):
        """Decision 186: as a pull request's, a merge request's auto-merge that the watch never saw on is somebody's merge
        by hand: a line, once, and no step."""
        self.add("--mr", MR, "--until", "merged", "--left", "nothing left")
        for n in (1, 2, 3, 4):
            self.poll(T0 + n * 60, self.mr("success", merge_when_pipeline_succeeds=False))
        self.assertEqual(self.story(), f"# st\n> watch repo!12 · waiting for the merge: auto-merge is off · {self.stamp(T0 + 120)}\n")
        self.assertEqual((self.arm()["phase"], self.arm()["automerge"], self.ops()), ("merge", None, ["add", "green"]))
        self.poll(T0 + 300, self.merged())
        self.poll(T0 + 360, [{"status": "success"}])
        self.assertIn("\nWatch: merged; main pipeline green ", self.story())
        self.assertEqual(self.ops(), ["add", "green", "merged", "done"])

    def test_an_auto_merge_seen_on_and_off_after_a_push_is_reported_as_cancelled_by_the_push(self):
        """Decision 186: the watch notes the head it saw auto-merge on at; off after the head moved is a push's cancel."""
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.mr("running", merge_when_pipeline_succeeds=True))
        moved = "b" * 40
        self.poll(T0 + 120, self.mr("running", sha=moved, merge_when_pipeline_succeeds=False))
        self.poll(T0 + 180, self.mr("success", sha=moved, merge_when_pipeline_succeeds=False))
        self.assertEqual((self.arm()["automerge"], self.arm()["sha"], self.arm()["phase"]), (self.pushed, moved, "merge"))
        self.poll(T0 + 240, self.mr("success", sha=moved, merge_when_pipeline_succeeds=False))
        self.assertNotIn("\n## ", self.story(), "the moment between green and the merge looks the same")
        self.poll(T0 + 300, self.mr("success", sha=moved, merge_when_pipeline_succeeds=False))
        self.assertIn("\nFOR ME - Look at repo!12: auto-merge cancelled by a push.\nOPEN - auto-merge cancelled by a push; "
                      "repo!12#2 waits for the merge\n", bare(self.story()))

    def test_a_request_gitlab_is_merging_is_waited_for_and_runs_its_on_green(self):
        self.add("--mr", MR, "--until", "merged", "--on-green-run", "echo moved")
        self.poll(T0 + 60, self.mr(state="locked"))
        self.assertEqual((self.arm()["phase"], self.ops()), ("pipeline", ["add"]), "locked: GitLab is merging it, it is not gone")
        self.poll(T0 + 120, self.mr("success"))
        self.poll(T0 + 180, self.mr("success", state="locked"))
        self.assertEqual((self.arm()["phase"], self.ops()), ("merge", ["add", "green"]))
        self.poll(T0 + 240, self.merged())
        self.poll(T0 + 300, [{"status": "success"}])
        self.assertIn("`echo moved` exit 0: moved", self.story().split("\n## ")[-1])

    def test_a_blocked_merge_request_that_merges_later_runs_its_on_green(self):
        self.add("--mr", MR, "--until", "merged", "--on-green-run", "echo moved")
        self.poll(T0 + 60, self.mr("success"))
        for n in (2, 3):
            self.poll(T0 + n * 60, self.mr("success", has_conflicts=True))
        self.assertEqual((self.arm("repo!12#2")["on_green"]["run"], self.story().count("moved")), ("echo moved", 0))
        self.poll(T0 + 240, self.merged())
        self.poll(T0 + 300, [{"status": "success"}])
        last = self.story().split("\n## ")[-1]
        self.assertTrue(last.startswith(f"repo!12#2 · {self.stamp(T0 + 300)}\nWatch: merged; main pipeline green "), last)
        self.assertRegex(last, r"\nNext: none\nDONE - merged; main pipeline green; .*`echo moved` exit 0: moved\nFOR ME - nothing new\n")
        self.assertEqual((self.ops("repo!12#2"), self.arm("repo!12#2")), (["add", "merged", "done"], None))

    def test_a_merge_more_than_six_hours_after_the_arm_still_runs_the_on_green(self):
        self.add("--mr", MR, "--until", "merged", "--on-green-run", "echo moved")
        waiting = self.mr("success", merge_when_pipeline_succeeds=True, detailed_merge_status="not_approved")
        self.poll(T0 + 60, waiting)
        self.poll(T0 + 7 * 3600, waiting)
        self.assertEqual((self.arm()["phase"], self.story().count("\n## ")), ("merge", 0), "no six hours run while it waits for the merge")
        self.poll(T0 + 2 * 86400, self.merged())
        self.assertEqual(self.arm()["phase"], "target", "the target's six hours count from the merge")
        self.poll(T0 + 2 * 86400 + 60, [{"status": "success"}])
        self.assertIn("`echo moved` exit 0: moved\n", self.story())
        self.assertEqual(self.ops(), ["add", "green", "merged", "done"])

    def test_the_wait_for_a_merge_ends_after_seven_days_whatever_was_reported_meanwhile(self):
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.mr("success"))
        conflict = self.mr("success", has_conflicts=True)
        for n in (2, 3):
            self.poll(T0 + n * 60, conflict)
        self.poll(T0 + 60 + 7 * 86400, conflict)
        self.assertEqual((self.arm("repo!12#2")["merging"], self.story().count("\n## ")), (T0 + 60, 1), "seven days from the green")
        self.poll(T0 + 61 + 7 * 86400, conflict)
        self.assertIn("\nNext: watching repo!12#3\nDONE - nothing new\nFOR ME - Look at repo!12: not merged in 7 days.\n",
                      self.story().split("\n## ")[-1])
        self.assertIn(f"   What to do: look at {MR}\n", self.story().split("\n## ")[-1])
        self.assertEqual((self.ops("repo!12#2"), self.arm("repo!12#2")), (["add", "deadline", "done"], None))
        heir = self.arm("repo!12#3")
        self.assertEqual((heir["state"], heir["phase"], heir["until"]), ("sleeping", "merge", "merged"),
                         "the wait's seven days are over: told once, and the watch sleeps on it")

    def test_a_wait_for_a_merge_is_broken_only_after_hours_with_no_answer(self):
        self.add("--mr", MR, "--until", "merged", "--on-green-run", "echo moved")
        self.poll(T0 + 60, self.mr("success"))
        for n in range(1, 15):
            self.poll(T0 + 60 + n * 600, last="glab: 401 Unauthorized")
        self.poll(T0 + 660 + 6 * 3600, last="glab: 401 Unauthorized")
        self.assertEqual((self.arm()["errors"], self.arm()["failing"], self.story().count("\n## ")), (15, T0 + 660, 0),
                         "fifteen asks in a row, the first six hours ago: asked every tenth minute, a row is no outage yet")
        self.poll(T0 + 661 + 6 * 3600, last="glab: 401 Unauthorized")
        self.assertIn("FOR ME - Look at repo!12: watch broken: glab: 401 Unauthorized.\n", self.story())
        self.assertIn(f"   What to do: look at {MR}; its on-green was not run, your call: `echo moved`\n", self.story())
        self.assertEqual(list(self.dir.glob("repo*.json")), [], "a broken watch is a real end: nothing sleeps on it")

    def test_an_arm_whose_tree_is_gone_asks_from_its_repository(self):
        dep = self.tmp / "dep"
        git(self.repo, "worktree", "add", "-q", "-b", "dep", str(dep))
        git(dep, "commit", "-q", "--allow-empty", "-m", "dep work")
        git(dep, "push", "-q", "-u", "origin", "dep")
        self.add("--mr", MR, "--until", "merged", cwd=dep)
        shutil.rmtree(dep)
        self.poll(T0 + 60, self.mr("success", sha=git(self.repo, "rev-parse", "dep")))
        self.assertEqual((self.arm()["phase"], self.calls()), ("merge", [f"{self.repo}|api projects/g%2Fp/merge_requests/12"]),
                         "the worktree went while the merge was waited for")

    def test_a_hand_over_its_poller_did_not_finish_makes_one_heir(self):
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.mr("success"))
        dead = subprocess.Popen(["true"])
        dead.wait()
        half = {**self.arm(), "state": "closing", "closer": dead.pid, "claimed": time.time(), "blocked": "merge blocked: conflict",
                "heir": "repo!12#3", "next": "watching repo!12#3",
                "outcome": {"kind": "blocked", "what": "merge blocked: conflict", "at": T0 + 180, "link": ""}}
        (self.dir / "repo!12.json").write_text(json.dumps(half))
        conflict = self.mr("success", has_conflicts=True)
        for n in (4, 5, 6):
            self.poll(T0 + n * 60, conflict)
        self.assertEqual((sorted(p.stem for p in self.dir.glob("repo*.json")), self.story().count("\n## ")), (["repo!12#3"], 1),
                         "the name the dead poller had written down, and no other")
        self.assertIn("\nNext: watching repo!12#3\n", self.story())
        self.assertEqual(self.arm("repo!12#3")["reported"], [["merge blocked: conflict", self.pushed]])


if __name__ == "__main__":
    unittest.main()


class Stored(Watch):
    def test_add_keeps_the_model_effort_and_needs_of_the_registering_sessions_prompt(self):
        self.add("--check", "exit 2", "--name", "by-hand")
        by_hand = self.arm("by-hand")
        self.assertEqual((by_hand["model"], by_hand["effort"], by_hand["needs"]), ("", "", []), "a session started by hand")
        (self.claude / "sessions").mkdir()
        (self.claude / "sessions" / "999999.json").write_text(json.dumps({"sessionId": SID, "name": "st-s1"}))
        store = self.claude / "spawned"
        store.mkdir()
        head = "Repo: /Users/me/repo   Session: st-s1   Story: st\n"
        (store / "st-s1-20261116-101500.md").write_text(head + "Model: opus   Effort: high\n\nToday: x\n")
        (store / "st-s1-20261117-101500.md").write_text(head + "Model: fable   Effort: max\nNeeds: simulator, backend\nLeft: 0\n\n"
                                                         "Model: not-in-the-header\n")
        (store / "st-s10-20261118-101500.md").write_text(head + "Model: sonnet\n\nToday: x\n")
        self.add()
        arm = self.arm()
        self.assertEqual((arm["model"], arm["effort"], arm["needs"], arm["by"]["name"], arm["repo"]),
                         ("fable", "max", ["backend", "simulator"], "st-s1", str(self.repo)), "its newest stamped copy")
        (store / "st-s1.md").write_text(head + "Effort: xhigh\n\nToday: x\n")
        self.add("--check", "exit 2", "--name", "probe")
        probe = self.arm("probe")
        self.assertEqual((probe["model"], probe["effort"], probe["needs"]), ("", "xhigh", []), "the saved prompt, <name>.md")

    def test_on_green_takes_a_command_and_a_prompt(self):
        prompt = self.tmp / "st-pin.md"
        prompt.write_text("Repo: /Users/me/backend   Session: st-pin\n\nToday: pin the build.\n")
        other = self.tmp / "backend"
        git(self.tmp, "init", "-q", str(other))
        self.add("--mr", MR, "--on-green-run", "echo moved", "--on-green", str(prompt), "--repo", str(other))
        self.assertEqual(self.arm()["on_green"], {"run": "echo moved", "prompt": str(prompt), "repo": str(other), "name": "st-pin"},
                         "the session is named after the prompt file")
        self.add("--check", "exit 2", "--name", "build", "--on-green", str(prompt), "--on-green-name", "st-pin-2")
        on = self.arm("build")["on_green"]
        self.assertEqual((on["repo"], on["name"], on["run"]), (str(self.repo), "st-pin-2", ""), "--name is the watch's")
        for args, why in [(("--on-green", str(self.tmp / "missing.md")), "is missing or empty"),
                          (("--repo", str(other)), "--repo and --on-green-name say where"),
                          (("--on-green", str(prompt), "--on-green-name", "a b"), "a session's name is letters"),
                          (("--on-green", str(prompt), "--repo", str(self.tmp / "nowhere")), "is no directory")]:
            out = self.watch("add", "--story", "st", "--mr", MR, *args)
            self.assertEqual(out.returncode, 1, args)
            self.assertIn(why, out.stderr)


class Filed(Watch):
    """Decision 203: a task a watch writes into stands in the workspace of the watch's repository, its main checkout,
    else in that of the session that added the watch; a story that names a listed one keeps it."""

    def workspaces(self, **folders):
        conf = self.tmp / "xdg" / "flowkit" / "workspaces.conf"
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text("".join(f"[{name}]\n" + "".join(f"folder = {f}\n" for f in fs) + "\n" for name, fs in folders.items()))

    def adder(self, workspace=None):
        """The session that adds the watch, st-s1, filed under `workspace` in flowkit's sessions file."""
        (self.claude / "sessions").mkdir(exist_ok=True)
        (self.claude / "sessions" / "999999.json").write_text(json.dumps({"sessionId": SID, "name": "st-s1"}))
        entry = {"backend": "tmux", "place": "%1", "pid": 999999, **({"workspace": workspace} if workspace else {})}
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps({"sessions": {SID: entry}, "places": {}}))

    def lines(self, story="st"):
        path = self.claude / "stories" / f"{story}.md"
        return [line for line in path.read_text().splitlines() if line.startswith("> workspace ")] if path.exists() else []

    def test_a_watch_files_its_story_under_its_repository_s_workspace_a_worktree_s_too(self):
        self.workspaces(mobile=[str(self.repo)], notes=[str(self.tmp / "notes")])
        self.adder("notes")
        out = self.watch("add", "--story", "dash-01", "--check", "exit 2", "--name", "dash-01", at=T0)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertTrue(out.stdout.endswith(" · workspace mobile\n"), out.stdout)
        self.assertEqual((self.claude / "stories" / "dash-01.md").read_text(),
                         f"# dash-01\n> workspace dash-01 · {self.stamp(T0)} · mobile\n",
                         "a task file the watch makes is placed at once, by the repository before the session")
        self.assertEqual(self.arm("dash-01")["filed"], "mobile")
        tree = self.tmp / "repo-worktrees" / "w"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree))
        self.add("--check", "exit 2", "--name", "from-tree", cwd=tree)
        self.assertEqual(self.lines(), [f"> workspace from-tree · {self.stamp(T0)} · mobile"],
                         "a worktree beside the main checkout is its repository's")
        self.add("--check", "exit 2", "--name", "again", cwd=tree, at=T0 + 60)
        self.assertEqual(len(self.lines()), 1, "a story that names a listed workspace keeps it")
        self.assertEqual(self.arm("again")["filed"], "")

    def test_with_no_workspace_or_two_for_the_repository_the_adding_session_s_files_it(self):
        self.adder("notes")
        self.workspaces(notes=[str(self.tmp / "notes")])
        self.add("--check", "exit 2", "--name", "one")
        self.assertEqual(self.lines(), [f"> workspace one · {self.stamp(T0)} · notes"], "no workspace lists the repository")
        self.workspaces(mobile=[str(self.repo)], studio=[str(self.tmp)], notes=[str(self.tmp / "notes")])
        self.watch("add", "--story", "two", "--check", "exit 2", "--name", "two", at=T0)
        self.assertEqual(self.lines("two"), [f"> workspace two · {self.stamp(T0)} · notes"],
                         "two workspaces list the repository (one of them a folder above it): it decides nothing")
        self.adder()
        self.watch("add", "--story", "three", "--check", "exit 2", "--name", "three", at=T0)
        self.assertEqual((self.lines("three"), self.arm("three")["filed"]), ([], ""), "nothing names one: no line, `default`")
        self.adder("gone")
        self.watch("add", "--story", "four", "--check", "exit 2", "--name", "four", at=T0)
        self.assertEqual(self.lines("four"), [], "a workspace that is listed no more names none")

    def test_a_watch_of_an_older_version_files_its_story_at_its_first_poll(self):
        self.workspaces(mobile=[str(self.repo)])
        self.add("--check", "exit 2", "--name", "st-up")
        # as an add of 0.45.0 left it: no `filed`, the story's file without the line
        path = self.dir / "st-up.json"
        arm = json.loads(path.read_text())
        del arm["filed"]
        path.write_text(json.dumps(arm))
        (self.claude / "stories" / "st.md").write_text("# st\n> watch st-up · pending · 2026-12-17 16:35")
        self.poll(T0 + 60, name="st-up")
        self.assertEqual((self.claude / "stories" / "st.md").read_text(),
                         f"# st\n> watch st-up · pending · 2026-12-17 16:35\n> workspace st-up · {self.stamp(T0 + 60)} · mobile\n",
                         "after a line end, where the file's last line has none")
        self.assertEqual(self.arm("st-up")["filed"], "mobile")
        self.poll(T0 + 120, name="st-up")
        self.assertEqual(len(self.lines()), 1, "once")

    def test_a_story_file_that_takes_no_line_stops_no_watch(self):
        """Review of PR 49, finding 1: a file that cannot be written files nothing, and the watch is added and asked."""
        self.workspaces(mobile=[str(self.repo)])
        self.add("--check", "echo not yet; exit 2", "--name", "st-up")
        path = self.dir / "st-up.json"
        arm = json.loads(path.read_text())
        del arm["filed"]
        path.write_text(json.dumps(arm))
        story = self.claude / "stories" / "st.md"
        story.unlink()
        story.mkdir()
        self.poll(T0 + 60, name="st-up")
        arm = self.arm("st-up")
        self.assertEqual((arm["filed"], arm["polled"], arm["answer"]), ("", T0 + 60, "not yet"), "asked all the same")
        self.poll(T0 + 120, name="st-up")
        self.assertEqual(self.ops("st-up"), ["add", "error"], "said once, in the log")
        self.assertIn("its story's file took no workspace line (mobile): ", self.events("st-up")[1]["error"])
        (self.claude / "stories" / "dir.md").mkdir()
        out = self.watch("add", "--story", "dir", "--check", "exit 2", "--name", "dir-up", at=T0)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertNotIn("workspace", out.stdout)
        self.assertEqual((self.arm("dir-up")["filed"], self.ops("dir-up")), ("", ["add", "error"]))


class Launches(Watch):
    """A copy of the plugin's scripts beside a fake flowkit-spawn, which writes down how it was
    called and answers what `spawns` left it. A launch is a detached wrapper's: wait for its trace."""

    def setUp(self):
        super().setUp()
        plugin = self.tmp / "plugin"
        shutil.copytree(PLUGIN / "scripts", plugin / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (plugin / "bin").mkdir()
        fake = plugin / "bin" / "flowkit-spawn"
        fake.write_text(f'#!/bin/sh\nd="{self.tmp}"\necho "$PWD|${{CLAUDE_PID:-no CLAUDE_PID}}|$*" >> "$d/spawn.calls"\n'
                        '[ -f "$d/spawn.out" ] && cat "$d/spawn.out"\ncode=0; [ -f "$d/spawn.exit" ] && read code < "$d/spawn.exit"\n'
                        'exit "$code"\n')
        fake.chmod(0o755)
        self.script = plugin / "scripts" / "watch.py"
        self.spawns("SPAWNED pane=1 id=%1 tab=st story=st name=st-fix-1 rc=off prompt=- created=0 try=1")

    def spawns(self, out="", code=0):
        (self.tmp / "spawn.out").write_text(f"{out}\n" if out else "")
        (self.tmp / "spawn.exit").write_text(f"{code}\n")

    def spawned(self):
        path = self.tmp / "spawn.calls"
        return path.read_text().splitlines() if path.exists() else []

    def session(self, header="Model: fable   Effort: xhigh\nNeeds: none"):
        """The registering session st-s1, as Claude Code and flowkit-spawn leave it: its sessions
        file, its prompt in the store, and its close in the story file."""
        for d in ("sessions", "spawned", "stories"):
            (self.claude / d).mkdir(exist_ok=True)
        (self.claude / "sessions" / "999999.json").write_text(json.dumps({"sessionId": SID, "name": "st-s1", "cwd": str(self.repo)}))
        (self.claude / "spawned" / "st-s1.md").write_text(
            f"Repo: /Users/me/repo   Session: st-s1   Story: st\n{header}\nLeft: 0\n\nToday: the slice.\n")
        (self.claude / "stories" / "st.md").write_text(
            "# st\nChain end: merge — the last slice sets auto-merge\n\n## st-s1 · 2026-11-17 10:00\n"
            f"Session: {SID}\nNext: none\nDONE - pushed the branch, MR ready\nFOR ME - nothing new\nOPEN - nothing\nLEFT - nothing left\n")

    def red(self, at=T0 + 60, name=None, jobs=JOBS, **mr):
        """One poll that finds the pipeline failed; the wrapper's brief then asks for the failed jobs."""
        self.poll(at, self.mr("failed", **mr), jobs, name=name)

    def section(self, name="repo!12"):
        """The arm's section once it is written, without its heading's name."""
        self.until(lambda: f"\n## {name} · " in self.story(), f"the section of {name}", 30)
        self.until(lambda: (self.arm(name) or {"state": ""})["state"] != "closing"
                   and ((self.arm(name) or {}).get("fix") or {"state": ""})["state"] != "launching", f"the end of {name}'s wrapper", 30)
        self.until(lambda: self.arm(name) is not None or self.ops(name)[-1:] == ["done"], f"{name}'s done, logged after its file goes", 30)
        return self.story().split(f"\n## {name} · ")[-1].split("\n## ")[0].rstrip("\n").splitlines()

    def fix_closes(self, tree, at):
        """What a fix slice does last: a commit on top, pushed to the MR's branch, the watch armed again from its tree."""
        git(tree, "commit", "-q", "--allow-empty", "-m", "fix")
        git(tree, "push", "-q", "origin", "HEAD:refs/heads/feature")
        return self.add(at=at, cwd=tree), git(self.repo, "rev-parse", "refs/remotes/origin/feature")

    def clock(self, t):
        return self.stamp(t, "%H:%M")

    def module(self):
        spec = importlib.util.spec_from_file_location("flowkit_watch", self.script)
        watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(watch)
        return watch

    def steps(self):
        """The sections whose FOR ME steps the story still lists, as the board and handoff.py read them."""
        hand = self.handoff()
        return [step["section"]["name"] for step in hand.story_steps("st", hand.story_read((self.claude / "stories" / "st.md").read_bytes()))]


class Trees(Launches):
    def planted(self, why):
        """The fix slice's worktree: detached at origin/feature, where flowkit-spawn was started."""
        self.section()
        path = self.repo / ".claude" / "worktrees" / "st-fix-1"
        fix = self.arm()["fix"]
        self.assertEqual((fix["tree"], fix["worktree"], fix["state"]), (str(path), str(path), "started"))
        self.assertRegex(fix["why"], why)
        self.assertEqual((git(path, "rev-parse", "HEAD"), git(path, "rev-parse", "--abbrev-ref", "HEAD")), (self.pushed, "HEAD"))
        self.assertTrue(self.spawned()[0].startswith(f"{path}|no CLAUDE_PID|--from-watch repo!12 --story st --repo {path} --name st-fix-1 "))
        brief = (self.claude / "spawned" / "st-fix-1.md").read_text()
        self.assertRegex(brief, rf"detached at origin/feature, because {why}\.")
        self.assertIn("`git push origin HEAD:refs/heads/feature`", brief)
        return path

    def test_a_free_tree_still_on_the_branch_takes_the_fix(self):
        self.session()
        self.add()
        self.red()
        self.section()
        fix = self.arm()["fix"]
        self.assertEqual((fix["tree"], fix["worktree"], fix["why"]), (str(self.repo), "", ""))
        self.assertEqual(self.spawned(), [
            f"{self.repo}|no CLAUDE_PID|--from-watch repo!12 --story st --repo {self.repo} --name st-fix-1 --model fable "
            f"--effort xhigh {self.claude / 'spawned' / 'st-fix-1.md'}"], "in the tree, as nobody's session")
        brief = (self.claude / "spawned" / "st-fix-1.md").read_text()
        self.assertIn("The tree is on feature, as the slice that pushed left it", brief)
        self.assertIn("`git push`, then `/handoff:close`", brief)
        self.assertIn(f"(`flowkit-watch add --story st --mr {MR}`)", brief, "a watch nobody named is armed again by the bare line")
        self.assertFalse((self.repo / ".claude").exists())

    def fix_from(self, **where):
        """The fix slice's launch for an arm that says where it was registered in that shape."""
        self.session()
        self.add()
        arm = {k: v for k, v in self.arm().items() if k not in ("where", "tmux")}
        (self.dir / "repo!12.json").write_text(json.dumps({**arm, **where}))
        self.red()
        self.section()
        return self.spawned()[0]

    def test_an_arm_of_0_15_0_still_launches_into_the_tmux_session_it_names(self):
        self.assertIn(" --effort xhigh --tmux-socket srv --tmux-session main ", self.fix_from(tmux={"socket": "srv", "session": "main"}))

    def test_an_arm_launches_where_the_watch_was_registered(self):
        self.assertIn(" --effort xhigh --target srv/main ", self.fix_from(where="srv/main"))

    def test_a_watch_keeps_where_it_was_registered_in_the_backend_s_word(self):
        self.stub("tmux", "#!/bin/sh\necho main\n")
        self.session()
        self.add(env={"TMUX": "/tmp/tmux-1/srv,1,0", "TMUX_PANE": "%3"})
        arm = self.arm()
        self.assertEqual((arm["where"], arm["tmux"]), ("srv/main", {"socket": "srv", "session": "main"}),
                         "and, until the first minor after 2026-12-11, tmux's names for a poller of 0.15.0 that still runs")

    def test_a_dirty_tree_gets_a_worktree_that_goes_with_the_next_arms_green(self):
        self.session()
        self.add()
        (self.repo / "work.txt").write_text("not committed\n")
        self.red()
        path = self.planted("the tree has uncommitted changes")
        name, sha = self.fix_closes(path, T0 + 600)
        arm = self.arm(name)
        self.assertEqual((name, arm["tree"], arm["branch"], arm["sha"], arm["worktree"]),
                         ("repo!12#2", str(path), "feature", sha, str(path)), "armed from a detached tree: what it pushed")
        self.assertIsNone(self.arm(), "the red arm went with the fix's close")
        self.assertEqual([(e["op"], e.get("end")) for e in self.events("repo!12")][-1], ("done", "armed"))
        self.poll(T0 + 660, self.mr("success", sha=sha), name=name)
        self.assertIn("DONE - pipeline green; the fix worktree removed\n", self.story())
        self.assertFalse(path.exists())
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_a_tree_moved_on_gets_a_worktree_kept_while_it_holds_changes(self):
        self.session()
        self.add()
        git(self.repo, "checkout", "-q", "main")
        self.red()
        path = self.planted("the tree is on another branch")
        name, sha = self.fix_closes(path, T0 + 600)
        (path / "left.txt").write_text("nobody committed this\n")
        self.poll(T0 + 660, self.mr("failed", sha=sha), JOBS, name=name)
        last = self.story().split("\n## ")[-1]
        self.assertIn("\nWatch: red again after one fix: rspec, lint ", last)
        self.assertRegex(last, rf"\nDONE - worktree {re.escape(str(path))} kept: .*\n")
        self.assertTrue(path.exists(), "a second red ends the arm too; the worktree stays only for what it holds")

    def test_a_tree_somebody_works_in_gets_a_worktree_though_the_branch_is_checked_out_there(self):
        self.session()
        self.add()
        (self.tmp / "agents.json").write_text(json.dumps([{"sessionId": "2" * 8 + SID[8:], "name": "other", "cwd": str(self.repo),
                                                           "status": "busy", "pid": os.getpid()}]))
        self.red()
        self.planted("session other works there")
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "feature")

    def test_what_takes_a_tree(self):
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(f"[{self.repo}]\nresource simulator = a device check\n")
        state, tree = self.claude / "capacity", str(self.repo)
        for d in ("queue", "launching", "resources"):
            (state / d).mkdir(parents=True)
        (self.claude / "stories").mkdir()
        (self.claude / "stories" / "st.md").write_text(f"# st\n\n## st-s1 · 2026-11-17 10:00\nSession: {SID}\nNext: none\n")
        rows = [{"sessionId": SID, "name": "st-s1", "cwd": tree, "status": "idle", "pid": os.getpid()},
                {"sessionId": "3" * 8 + SID[8:], "name": "st-report", "cwd": tree, "status": "busy", "pid": os.getpid()}]
        (self.tmp / "agents.json").write_text(json.dumps(rows))
        with mock.patch.dict(os.environ, self.env):
            taken = self.module().taken
            self.assertEqual(taken(tree), "", "a reporter and a slice whose close is recorded are nobody working")
            (self.claude / "coordination").mkdir()
            (self.claude / "coordination" / "epic.md").write_text("# epic\nCoordinator: `lead` · 2026-11-17\n")
            rows += [{"sessionId": f"{n}" * 8 + SID[8:], "name": name, "cwd": tree, "status": "busy", "pid": os.getpid()}
                     for n, name in ((7, "st-coordinator"), (8, "lead"))]
            (self.tmp / "agents.json").write_text(json.dumps(rows))
            self.assertEqual(taken(tree), "", "nor is a coordinator at work, by its name or by its board")
            os.mkfifo(self.tmp / "fifo")  # nobody's children: a shell that waits, then a server
            shell = int(subprocess.run(["sh", "-c", f"sh -c 'read x < {self.tmp}/fifo' >/dev/null 2>&1 & echo $!"], cwd=tree,
                                       capture_output=True, text=True).stdout)
            self.addCleanup(lambda: subprocess.run(["kill", str(shell)], capture_output=True))
            self.assertEqual(taken(tree), "", "nor is a bare shell")
            server = int(subprocess.run(["sh", "-c", "sleep 30 >/dev/null 2>&1 & echo $!"], cwd=tree, capture_output=True,
                                        text=True).stdout)
            self.addCleanup(lambda: subprocess.run(["kill", str(server)], capture_output=True))
            self.assertEqual(taken(tree), f"sleep (pid {server}) runs there")
            (state / "resources" / "simulator.json").write_text(json.dumps({"session": "me", "until": time.time() + 600}))
            self.assertEqual(taken(tree), "simulator is held for the user's testing")
            (state / "launching" / f"{server}.json").write_text(json.dumps({"tree": tree, "name": "st-s2"}))
            self.assertEqual(taken(tree), "st-s2 is starting there")
            (state / "queue" / "1.json").write_text(json.dumps({"tree": tree, "name": "st-s3"}))
            self.assertEqual(taken(tree), "st-s3 is queued for it")
            (self.tmp / "agents.json").write_text(json.dumps(rows + [{**rows[0], "sessionId": "4" * 8 + SID[8:], "name": "by-hand"}]))
            self.assertEqual(taken(tree), "session by-hand works there")
            (self.tmp / "agents.json").write_text("not json")
            self.assertEqual(taken(tree), "the sessions are unknown (`claude agents` did not answer)")

    def test_one_checkout_takes_the_fix_through_the_gate_and_never_a_worktree(self):
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(f"[{self.repo}]\ncheckouts = 1\n")
        self.session()
        self.add()
        held = self.claude / "capacity" / "resources" / "repo-checkout.json"
        held.parent.mkdir(parents=True)
        held.write_text(json.dumps({"session": "5" * 8 + SID[8:], "name": "st-s2"}))
        (self.repo / "work.txt").write_text("the running slice's\n")
        self.spawns("QUEUED #1, ~10:15 · id=3 · busy: repo-checkout is held by st-s2 since 10:00", 11)
        self.red()
        lines = self.section()
        fix = self.arm()["fix"]
        self.assertEqual((fix["tree"], fix["worktree"], fix["why"], fix["state"]), (str(self.repo), "", "checkout", "queued"))
        self.assertEqual(lines[2:4], ["Next: queued st-fix-1", f"DONE - fix slice st-fix-1 queued (auto) for {self.repo}: "
                                      "busy: repo-checkout is held by st-s2 since 10:00"])
        self.assertIn("This repository has one checkout", (self.claude / "spawned" / "st-fix-1.md").read_text())
        self.assertFalse((self.repo / ".claude").exists())
        # a session there that holds no lease is the user's own: nothing starts under it
        held.unlink()
        (self.repo / "work.txt").unlink()
        (self.tmp / "agents.json").write_text(json.dumps([{"sessionId": "6" * 8 + SID[8:], "name": "by-hand", "cwd": str(self.repo),
                                                           "status": "busy", "pid": os.getpid()}]))
        other = "https://gitlab.com/g/p/-/merge_requests/13"
        self.add("--mr", other)
        self.red(name="repo!13")
        self.assertEqual(self.section("repo!13")[4:6], ["FOR ME - Look at repo!13: pipeline red; no fix slice started.",
                         "   What happened: pipeline red; no fix slice started: session by-hand works there, in the repository's one "
                         f"checkout, without holding repo-checkout at {self.clock(T0 + 60)}, for https://gitlab.com/g/p/-/merge_requests/13"])
        self.assertEqual(len(self.spawned()), 1)

    def test_a_coordinator_sitting_in_the_one_checkout_does_not_stop_the_fix(self):
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(f"[{self.repo}]\ncheckouts = 1\n")
        self.session()
        self.add()
        (self.tmp / "agents.json").write_text(json.dumps([{"sessionId": "7" * 8 + SID[8:], "name": "st-coordinator",
                                                           "cwd": str(self.repo), "status": "busy", "pid": os.getpid()}]))
        self.red()
        self.assertEqual(self.section()[2], "Next: started st-fix-1")
        fix = self.arm()["fix"]
        self.assertEqual((fix["tree"], fix["worktree"], fix["why"], fix["state"]), (str(self.repo), "", "checkout", "started"))

    def test_a_worktree_git_cannot_make_is_a_report(self):
        self.session()
        self.add()
        (self.repo / "work.txt").write_text("not committed\n")
        (self.repo / ".claude" / "worktrees").mkdir(parents=True)
        (self.repo / ".claude" / "worktrees" / "st-fix-1").write_text("in the way\n")
        self.red()
        lines = self.section()
        self.assertEqual(lines[2], "Next: watching repo!12#2")
        self.assertEqual(lines[4], "FOR ME - Look at repo!12: pipeline red; no fix slice started.")
        self.assertRegex(lines[5], r"^   What happened: pipeline red; no fix slice started: the tree has uncommitted changes, and git "
                         r"worktree add failed: .+ at \d\d:\d\d, for ")
        self.assertEqual((self.arm(), self.spawned(), self.ops("repo!12")), (None, [], ["add", "red", "fix", "report", "done"]))
        self.assertEqual(self.arm("repo!12#2")["state"], "sleeping")


class Launch(Launches):
    def test_spawned_is_the_reds_section_and_the_arm_stays_fixing(self):
        self.session("Model: fable   Effort: max\nNeeds: simulator")
        self.add()
        self.red()
        self.assertEqual(self.section(), [
            self.stamp(T0 + 60), f"Watch: pipeline red {self.clock(T0 + 60)} · sha {self.pushed[:7]} · 1 min · {MR}",
            "Next: started st-fix-1", f"DONE - fix slice st-fix-1 started (auto, effort xhigh for max) in {self.repo}",
            "FOR ME - nothing new", f"OPEN - pipeline red: {PIPELINE}", "LEFT - nothing left"])
        arm = self.arm()
        self.assertEqual((arm["state"], arm["fix"]["state"], arm["next"], self.ops()), ("fixing", "started", "started st-fix-1", ["add", "red", "fix"]))
        self.assertIn("--model fable --effort xhigh ", self.spawned()[0], "max is nobody's to give a launch no one approved")
        prompt = self.claude / "spawned" / "st-fix-1.md"
        brief = prompt.read_text()
        self.assertTrue(brief.startswith(
            f"Repo: {self.repo}   Session: st-fix-1   Story: st\n"
            "Model: fable   Effort: xhigh (auto: max is capped for a launch nobody approved)\n"
            "Launched-by: watch repo!12, registered by st-s1\nNeeds: none\nLeft: 0\n\n"), brief)
        for line in (f"{MR} is red at {self.pushed[:12]}: pipeline red ({PIPELINE}).",
                     "- rspec (test, job 31): https://gitlab.com/g/p/-/jobs/31\n- lint (test, job 32): https://gitlab.com/g/p/-/jobs/32\n",
                     "`glab ci trace <job id> -R g/p`", "never a rebase, an amend or a force-push", "Red that main has already",
                     "The slice that pushed held simulator", "DONE - pushed the branch, MR ready\n",
                     "set auto-merge again after your push", "\nChain end: merge — the last slice sets auto-merge\n"):
            self.assertIn(line, brief)
        self.assertNotIn("{", brief, "every word is filled in")
        self.assertEqual(self.calls()[1], f"{self.repo}|api projects/g%2Fp/pipelines/7/jobs?scope[]=failed&per_page=100")
        self.assertIn("SPAWNED pane=1", (self.dir / "launched" / "st-fix-1.log").read_text())
        # no deadline runs while the fix slice works, and nothing is asked
        self.poll(T0 + 7 * 3600)
        self.assertEqual((self.arm()["state"], len(self.calls()), self.story().count("\n## repo!12")), ("fixing", 2, 1))

    def test_the_poller_keeps_nothing_awake_for_an_arm_that_only_waits_for_its_fix_slice(self):
        self.session()
        self.add()
        self.red()
        self.section()
        beat = self.dir / "poller.pid"
        beat.unlink()
        poller = subprocess.Popen([sys.executable, str(self.script), "run"], cwd=self.tmp, env={**self.env, "FLOWKIT_WATCH_POLL": "0.2"})
        self.addCleanup(poller.wait)
        self.addCleanup(poller.terminate)
        self.until(beat.exists, "the poller")
        for _ in range(3):
            last = beat.stat().st_mtime
            self.until(lambda: beat.stat().st_mtime > last, "its next beat")
        self.assertFalse((self.tmp / "caffeinate.calls").exists(), "a fix slice can take hours, or wait for the user")
        self.add("--check", "exit 2", "--name", "probe")
        self.until((self.tmp / "caffeinate.calls").exists, "the keep-awake, once an arm is asked")

    def test_the_exits_that_start_nothing_are_reports(self):
        self.session()
        for n, (code, said, why) in enumerate([
                (4, "a session named 'st-fix-1' is already running (claude agents); pass --force to spawn another", "a session of that name runs"),
                (6, "repo has uncommitted changes; commit them first (or --force):\n M work.txt", "the tree has uncommitted changes"),
                (10, "session 'st-fix-3' exited twice at start-up in pane %3; its output is in the pane", "claude exited twice at start-up")], 1):
            name = self.add("--mr", f"https://gitlab.com/g/p/-/merge_requests/2{n}")
            self.spawns(said, code)
            self.red(name=name)
            with self.subTest(code):
                lines = bare(self.section(name))
                what = (f"pipeline red; the fix slice did not start (flowkit-spawn exit {code}, {why}; its output: "
                        f"{self.dir / 'launched' / f'st-fix-{n}.log'})")
                self.assertEqual(lines[2:6], [f"Next: watching {name}#2", "DONE - nothing new",
                                              f"FOR ME - Look at repo!2{n}: pipeline red; the fix slice did not start.",
                                              f"OPEN - {what}; {name}#2 sleeps until that changes"])
                self.assertEqual((self.arm(name), self.ops(name)), (None, ["add", "red", "fix", "report", "done"]))
        self.assertEqual(len(self.spawned()), 3)

    def test_a_launch_its_wrapper_left_is_made_again_and_never_twice(self):
        self.session()
        self.add()
        dead = subprocess.Popen(["true"])
        dead.wait()
        arm = self.arm()
        half = {**arm, "state": "fixing", "closer": None, "claimed": time.time(), "did": ["launching"],
                "red": {"what": "pipeline red", "link": PIPELINE, "pipeline": 7, "at": T0 + 60},
                "fix": {"name": "st-fix-1", "state": "launching", "at": T0 + 60, "merge": ""}}
        (self.dir / "repo!12.json").write_text(json.dumps(half))
        self.poll(T0 + 120)
        self.assertEqual((self.arm()["rev"], self.spawned()), (arm["rev"], []), "its wrapper is starting: left alone")
        (self.dir / "repo!12.json").write_text(json.dumps({**half, "closer": dead.pid}))
        self.spawns("a session named 'st-fix-1' is already running (claude agents); pass --force to spawn another", 4)
        self.poll(T0 + 180, JOBS)
        self.assertEqual(self.section()[2], "Next: started st-fix-1", "the wrapper that went had started it")
        self.assertEqual((len(self.spawned()), self.arm()["fix"]["state"]), (1, "started"))


class LetGo(Launches):
    """What setup_call.py's `remove` ends each watch with, in the test's own process: watch.py has no command for it."""

    def let_go(self, name, t):
        with mock.patch.dict(os.environ, {**self.env, "FLOWKIT_WATCH_NOW": str(t)}, clear=True):
            watch = self.module()
            return watch.let_go(watch.read(name), t)

    def next_slice(self):
        path = self.claude / "spawned" / "st-s2.md"
        path.write_text("Repo: /Users/me/repo   Session: st-s2   Story: st\nNeeds: none\n\nToday: the next slice.\n")
        return "--on-green", str(path), "--on-green-name", "st-s2"

    def test_it_is_dropped_with_nothing_launched_and_the_fix_worktree_kept(self):
        self.session()
        start, queue = self.next_slice(), self.claude / "capacity" / "queue"
        (self.repo / "half-done.txt").write_text("another session is at work here\n")
        self.add("--mr", MR, *start)
        self.red()
        self.section()
        tree = Path(self.arm()["worktree"])
        (tree / "fix.txt").write_text("half a fix\n")
        git(tree, "add", "fix.txt")
        git(tree, "commit", "-q", "-m", "what no branch has")
        self.add("--check", "exit 2", "--name", "cut", *start)
        queue.mkdir(parents=True, exist_ok=True)
        waits = {"tree": str(self.repo), "name": "st-s3", "story": "st", "argv": ["--repo", str(self.repo), "--name", "st-s3", start[1]]}
        (queue / "1.json").write_text(json.dumps(waits))
        launched = self.spawned()
        self.assertEqual([self.let_go(name, T0 + 600) for name in ("repo!12", "cut")], [True, True])
        self.assertEqual((self.arm(), self.arm("cut"), self.ops("cut")), (None, None, ["add", "done"]))
        self.assertEqual((json.loads((queue / "1.json").read_text()), self.spawned()), (waits, launched),
                         "`handoff.py record` would ring the reporter and start what waits")
        self.assertEqual(((tree / "fix.txt").read_text(), git(tree, "log", "-1", "--format=%s")), ("half a fix\n", "what no branch has"),
                         "the worktree is detached: its commits would go with it")
        fixed, cut = ([part.splitlines()[1:] for part in self.story().split("\n## ") if part.startswith(f"{name} · ") and "Watch: dropped" in part][0]
                      for name in ("repo!12", "cut"))
        self.assertEqual(fixed[2], f"DONE - worktree {tree} kept")
        self.assertNotIn("discarded", "\n".join(fixed), "a fixing watch's section left its start already")
        self.assertEqual(cut[1:], ["Next: none", "DONE - nothing new", "FOR ME - nothing new",
                                   "OPEN - no longer watched: cut; its start st-s2 discarded", "LEFT - nothing left",
                                   f"> discarded st-s2 · {self.stamp(T0 + 600)} · by you: its watch cut dropped"])

    def test_one_whose_end_was_half_done_starts_nothing_more(self):
        """The process that closed it is gone: the next poll would finish the end, and start the session."""
        self.session()
        start = self.next_slice()
        for did, discarded in (([], True), (["launching", "prompt"], False)):
            name = self.add("--check", "exit 2", "--name", "cut", *start)
            arm = {**self.arm(name), "state": "closing", "closer": 999999, "claimed": T0, "did": did, "next": "started st-s2" if did else None,
                   "unstarted": "", "outcome": {"kind": "green", "what": "check green", "at": T0 + 60, "link": ""}}
            (self.dir / f"{name}.json").write_text(json.dumps(arm))
            self.assertTrue(self.let_go(name, T0 + 600))
            self.assertEqual((self.arm(name), self.spawned()), (None, []))
            self.assertEqual("discarded st-s2" in self.story().split(f"\n## {name} · ")[1], discarded, "one that started is not said to be dropped")


class Red(Launches):
    def test_a_second_red_starts_nothing_and_the_next_arm_keeps_what_the_first_close_asked_for(self):
        self.session()
        self.add("--mr", MR, "--ready", "--on-green-run", "echo moved")
        self.red()
        self.section()
        name, sha = self.fix_closes(self.repo, T0 + 600)
        arm = self.arm(name)
        self.assertEqual((name, arm["sha"], arm["ready"], arm["on_green"]["run"], self.arm()),
                         ("repo!12#2", sha, True, "echo moved", None), "the next arm keeps what the first close asked for")
        name, sha = self.fix_closes(self.repo, T0 + 600)
        arm = self.arm(name)
        self.assertEqual((name, arm["sha"], arm["ready"], arm["on_green"]["run"]), ("repo!12#2", sha, True, "echo moved"),
                         "pushed once more: the same arm, and it still keeps them")
        self.poll(T0 + 660, self.mr("failed", sha=sha), JOBS, name=name)
        self.assertEqual(bare(self.story()).split("\n## ")[-1].splitlines()[1:6], [
            f"Watch: red again after one fix: rspec, lint {self.clock(T0 + 660)} · sha {sha[:7]} · 1 min · {MR}", "Next: watching repo!12#3",
            "DONE - nothing new", "FOR ME - Look at repo!12: red again after one fix: rspec, lint.",
            "OPEN - red again after one fix: rspec, lint; repo!12#3 sleeps until that changes"])
        self.assertEqual((len(self.spawned()), self.ops(name), self.arm(name)), (1, ["add", "arm", "red", "done"], None))

    def test_a_named_watchs_fix_slice_arms_it_again_by_its_name(self):
        self.session()
        self.add("--mr", MR, "--name", "st-mr", "--on-green-run", "echo moved")
        self.red(name="st-mr")
        self.section("st-mr")
        line = re.search(r"\(`flowkit-watch (add [^`]+)`\)", (self.claude / "spawned" / "st-fix-1.md").read_text()).group(1)
        self.assertEqual(line, f"add --story st --mr {MR} --name st-mr", "add finds the red arm by the name it was registered with")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "fix")
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/feature")
        out = self.watch(*line.split(), at=T0 + 600)
        self.assertEqual((out.returncode, out.stderr, out.stdout.split()[1]), (0, "", "st-mr#2"))
        self.assertEqual((self.arm("st-mr"), self.arm("st-mr#2")["on_green"]["run"]), (None, "echo moved"),
                         "the red arm is over and the next one keeps its on-green")
        self.assertEqual([(e["op"], e.get("end")) for e in self.events("st-mr")][-1], ("done", "armed"))

    def test_an_auto_merge_the_red_arm_saw_on_is_reported_cancelled_after_the_fix_slice_s_push(self):
        """Decision 186: the fix slice's push cancels the auto-merge the red arm saw on; the arm it registers keeps that
        mark, and reports the cancel once its pipeline is green."""
        self.session()
        self.add("--mr", MR, "--name", "st-mr", "--until", "merged")
        self.red(name="st-mr", merge_when_pipeline_succeeds=True)
        self.section("st-mr")
        line = re.search(r"\(`flowkit-watch (add [^`]+)`\)", (self.claude / "spawned" / "st-fix-1.md").read_text()).group(1)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "fix")
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/feature")
        fixed = git(self.repo, "rev-parse", "HEAD")
        out = self.watch(*line.split(), at=T0 + 600)
        self.assertEqual((out.returncode, out.stderr, self.arm("st-mr#2")["automerge"]), (0, "", self.pushed))
        self.poll(T0 + 660, self.mr("success", sha=fixed), name="st-mr#2")
        for n in (12, 13):
            self.poll(T0 + n * 60, self.mr("success", sha=fixed, merge_when_pipeline_succeeds=False), name="st-mr#2")
        self.assertIn("\nOPEN - auto-merge cancelled by a push; st-mr#3 waits for the merge\n", self.story().split("\n## ")[-1])

    def test_a_fix_slice_that_closes_without_arming_or_is_gone_ends_the_arm(self):
        self.session()
        self.add()
        self.red()
        self.section()
        with (self.claude / "stories" / "st.md").open("a") as f:
            f.write(f"\n## st-fix-1 · 2026-11-17 12:00\nSession: {'7' * 8 + SID[8:]}\nNext: none\nFOR ME - 1. red on main already\n")
        self.poll(T0 + 120)
        self.assertIsNone(self.arm())
        self.assertIn(f"\n> watch repo!12 · st-fix-1 closed without arming the watch again · {self.stamp(T0 + 120)}\n", self.story())
        self.assertEqual([(e["op"], e.get("end")) for e in self.events()][-1], ("done", "closed"))
        other = self.add("--mr", "https://gitlab.com/g/p/-/merge_requests/13")
        self.red(name=other)
        self.section(other)
        row = {"sessionId": "8" * 8 + SID[8:], "name": "st-fix-2", "cwd": str(self.repo), "status": "busy", "pid": os.getpid()}
        (self.tmp / "agents.json").write_text(json.dumps([row]))
        self.poll(T0 + 60 + 1200, name=other)
        self.assertEqual(self.arm(other)["state"], "fixing", "its session runs")
        (self.tmp / "agents.json").write_text("[]")
        self.poll(T0 + 60 + 1260, name=other)
        self.assertEqual(self.arm(other)["state"], "fixing", "asked for every tenth minute")
        self.poll(T0 + 60 + 1800, name=other)
        self.assertIsNone(self.arm(other))
        self.assertIn(f"\n> watch repo!13 · st-fix-2 is gone with no close · {self.stamp(T0 + 60 + 1800)}\n", self.story())

    def dependent(self):
        """An MR of branch dep, in a worktree of its own, whose target is the first MR's branch."""
        dep = self.tmp / "dep"
        git(self.repo, "worktree", "add", "-q", "-b", "dep", str(dep))
        git(dep, "commit", "-q", "--allow-empty", "-m", "dep work")
        git(dep, "push", "-q", "-u", "origin", "dep")
        self.assertEqual(self.add("--mr", "https://gitlab.com/g/p/-/merge_requests/13", cwd=dep), "repo!13")
        return dep, git(dep, "rev-parse", "HEAD")

    def test_a_red_base_is_waited_for_and_its_green_merges_the_base_in(self):
        self.session()
        dep, head = self.dependent()
        self.add("--mr", MR, "--until", "merged")
        self.red(name="repo!12")
        self.section()
        self.poll(T0 + 120, self.mr("failed", sha=head, target_branch="feature"), name="repo!13")
        arm = self.arm("repo!13")
        self.assertEqual((arm["state"], arm["waits"], self.ops("repo!13"), len(self.spawned())),
                         ("waiting-base", {"base": "repo!12", "story": "st", "branch": "feature"}, ["add", "red"], 1))
        self.assertIn(f"\n> watch repo!13 · pipeline red; waiting for its base repo!12, which is red · {self.stamp(T0 + 120)}\n", self.story())
        self.poll(T0 + 7 * 3600, name="repo!13")
        self.assertEqual((self.arm("repo!13")["state"], len(self.calls())), ("waiting-base", 3), "no deadline, nothing asked")
        name, sha = self.fix_closes(self.repo, T0 + 7 * 3600)
        self.poll(T0 + 7 * 3600 + 30, name="repo!13")
        self.assertEqual(self.arm("repo!13")["state"], "waiting-base", "the base's next arm is open")
        self.poll(T0 + 7 * 3600 + 60, self.mr("success", sha=sha), name=name)
        self.assertEqual(self.arm(name)["phase"], "merge", "the base's merge can be days away: its green pipeline is enough")
        self.poll(T0 + 7 * 3600 + 120, JOBS, name="repo!13")
        self.assertEqual(self.section("repo!13")[2:4], ["Next: started st-fix-2", f"DONE - merge slice st-fix-2 started (auto) in {dep}"])
        self.assertTrue(self.spawned()[1].startswith(f"{dep}|no CLAUDE_PID|--from-watch repo!13 --story st --repo {dep} --name st-fix-2 "))
        brief = (self.claude / "spawned" / "st-fix-2.md").read_text()
        self.assertIn("while its base, feature, was red", brief)
        self.assertIn("`git fetch origin feature`, then `git merge origin/feature`", brief)
        self.assertNotIn("Failed jobs", brief)
        self.assertEqual(self.ops("repo!13"), ["add", "red", "fix"])

    def test_a_base_merged_before_anybody_saw_it_green_starts_its_dependent_too(self):
        self.session()
        dep, head = self.dependent()
        self.add("--mr", MR, "--until", "merged")
        self.red(name="repo!12")
        self.section()
        self.poll(T0 + 120, self.mr("failed", sha=head, target_branch="feature"), name="repo!13")
        name, sha = self.fix_closes(self.repo, T0 + 600)
        self.poll(T0 + 660, self.mr("running", sha=sha, state="merged", merge_commit_sha=sha), name=name)
        self.assertEqual((self.arm(name)["phase"], self.ops(name)), ("target", ["add", "merged"]))
        self.poll(T0 + 720, JOBS, name="repo!13")
        self.assertEqual(self.section("repo!13")[2:4], ["Next: started st-fix-2", f"DONE - merge slice st-fix-2 started (auto) in {dep}"])

    def test_a_base_that_stays_red_keeps_its_dependent_waiting_while_it_sleeps_and_reports_it_once_it_ends(self):
        self.session()
        _, head = self.dependent()
        self.add()
        self.red(name="repo!12")
        self.section()
        self.poll(T0 + 120, self.mr("failed", sha=head, target_branch="feature"), name="repo!13")
        name, sha = self.fix_closes(self.repo, T0 + 600)
        red = self.mr("failed", sha=sha)
        self.poll(T0 + 660, red, JOBS, name=name)
        self.poll(T0 + 720, name="repo!13")
        self.assertEqual((self.arm("repo!13")["state"], self.arm("repo!12#3")["state"], self.story().count("Look at repo!13")),
                         ("waiting-base", "sleeping", 0), "its base sleeps on its second red, which is not over")
        self.poll(T0 + 661 + 7 * 86400, red, name="repo!12#3")
        self.section("repo!12#3")
        self.poll(T0 + 720 + 7 * 86400, name="repo!13")
        self.assertIn("\nFOR ME - Look at repo!13: pipeline red; its base repo!12 ended with no green.\n", self.story())
        self.assertEqual((len(self.spawned()), self.ops("repo!13"), self.arm("repo!13"), self.arm("repo!13#2")["state"]),
                         (1, ["add", "red", "report", "done"], None, "sleeping"))


class Asleep(Launches):
    """Decision 220, slice W1: a merge request's watch that ends before the merge with something still to change tells
    the user once and sleeps under its next name, with its flags and its on-green: asked every tenth minute, silent
    while the answer is the one it told, awake at any other, over after seven days. No step holds a line that adds a
    watch again."""
    DAY = 86400

    def second_red(self, *flags):
        """A request red again after its one fix slice: the arm that told it, the one that sleeps, the head and the red."""
        self.session()
        self.add("--mr", MR, *flags)
        self.red()
        self.section()
        name, sha = self.fix_closes(self.repo, T0 + 600)
        red = self.mr("failed", sha=sha)
        self.poll(T0 + 660, red, JOBS, name=name)
        self.section(name)
        return name, "repo!12#3", sha, red

    def test_a_second_red_is_told_once_and_the_watch_sleeps_until_a_rerun_at_the_same_head(self):
        name, heir, sha, red = self.second_red("--ready", "--on-green-run", "echo moved")
        said = self.section(name)
        self.assertEqual(bare(said)[1:6], [
            f"Watch: red again after one fix: rspec, lint {self.clock(T0 + 660)} · sha {sha[:7]} · 1 min · {MR}", f"Next: watching {heir}",
            "DONE - nothing new", "FOR ME - Look at repo!12: red again after one fix: rspec, lint.",
            f"OPEN - red again after one fix: rspec, lint; {heir} sleeps until that changes"])
        self.assertEqual(said[6:9], [
            "   Why you: the watch starts one fix slice for a red, and the request is red again after it.",
            f"   What to do: look at {PIPELINE}",
            f"   What to expect: the watch sleeps as {heir} and writes nothing while nothing changes; a push, a rerun or the merge "
            "wakes it, with its flags and its on-green, and after 7 days asleep it ends."])
        self.assertNotIn("flowkit-watch add", self.story(), "no step holds a line that adds the watch again")
        arm = self.arm(heir)
        self.assertEqual((arm["state"], arm["sha"], arm["ready"], arm["on_green"]["run"], arm["asleep"]["said"], self.arm(name)),
                         ("sleeping", sha, True, "echo moved", ["red", "pipeline red", sha, 7], None))
        self.assertEqual((self.module().pace(arm, T0 + 720), len(self.spawned()), self.ops(name)), (10, 1, ["add", "red", "done"]))
        self.assertEqual(self.steps(), [name])
        before, asked = self.story(), len(self.calls())
        for t in (T0 + 1260, T0 + 7 * 3600, T0 + 3 * self.DAY):
            self.poll(t, red, name=heir)
        arm = self.arm(heir)
        self.assertEqual((self.story(), len(self.calls()) - asked, arm["state"], arm["polled"]), (before, 3, "sleeping", T0 + 3 * self.DAY),
                         "one section and one to-do however long nothing changes")
        t = T0 + 3 * self.DAY + 600
        self.poll(t, self.mr("running", sha=sha), name=heir)
        arm = self.arm(heir)
        self.assertEqual((arm["state"], arm["asleep"], arm["targeted"], arm["answer"]), ("pending", None, t, "running"),
                         "a rerun at the same head wakes it, and its six hours count from there")
        self.assertEqual(self.story().split("\n## ")[-1].splitlines()[:4], [
            f"{name} (re-armed as {heir}) · {self.stamp(t)}", f"Watch: re-armed as {heir} {self.clock(t)} · sha {sha[:7]}",
            f"Next: watching {heir}", f"DONE - {heir} watches again: what {name} left you at {self.clock(T0 + 660)} "
            "(red again after one fix: rspec, lint) is the watch's again"])
        self.assertEqual(self.steps(), [], "its to-do is the watch's again")
        self.poll(t + 60, self.mr("success", sha=sha), name=heir)
        self.assertEqual(self.section(heir)[2:4], ["Next: none", "DONE - pipeline green; MR ready; `echo moved` exit 0: moved"],
                         "it goes on with its flags and its on-green")
        self.assertEqual(self.ops(heir), ["add", "wake", "green", "done"])

    def test_a_push_wakes_it_and_a_red_at_the_new_head_is_told_once_more(self):
        name, heir, sha, red = self.second_red()
        t, new = T0 + 2 * self.DAY, "b" * 40
        self.poll(t, self.mr("running", sha=new), name=heir)
        arm = self.arm(heir)
        self.assertEqual((arm["state"], arm["sha"], arm["phase"]), ("pending", new, "pipeline"))
        self.assertIn(f"\n> watch {heir} · retarget {new[:7]} · {self.stamp(t)}\n", self.story())
        self.poll(t + 60, self.mr("failed", sha=new), JOBS, name=heir)
        self.assertEqual(bare(self.section(heir))[2:5], ["Next: watching repo!12#4", "DONE - nothing new",
                                                         "FOR ME - Look at repo!12: red again after one fix: rspec, lint."])
        arm = self.arm("repo!12#4")
        self.assertEqual((arm["state"], arm["sha"], self.steps(), len(self.spawned())), ("sleeping", new, [heir], 1),
                         "one to-do, the newest red's, and no second fix slice")

    def test_added_again_it_is_armed_in_place_with_its_flags_or_the_ones_given(self):
        name, heir, sha, red = self.second_red("--ready", "--on-green-run", "echo moved")
        again, new = self.fix_closes(self.repo, T0 + self.DAY)
        arm = self.arm(heir)
        self.assertEqual((again, arm["state"], arm["asleep"], arm["sha"], arm["armed"], arm["ready"], arm["on_green"]["run"]),
                         (heir, "pending", None, new, T0 + self.DAY, True, "echo moved"), "a bare add keeps its flags and its on-green")
        self.assertEqual((self.steps(), self.ops(heir), sorted(p.name for p in self.dir.glob("repo*.json"))),
                         ([], ["add", "arm"], [f"{heir}.json"]), "one watch of the request, and the to-do is its again")
        self.poll(T0 + self.DAY + 60, self.mr("canceled", sha=new), name=heir)
        self.section(heir)
        last = "repo!12#4"
        self.assertEqual((self.arm(last)["state"], self.steps()), ("sleeping", [heir]))
        (self.claude / "spawned" / "st-release.md").write_text("Model: opus   Effort: high\n\nToday: the release.\n")
        self.assertEqual(self.add("--mr", MR, "--until", "merged", "--on-green", str(self.claude / "spawned" / "st-release.md"),
                                  at=T0 + 2 * self.DAY), last)
        arm = self.arm(last)
        self.assertEqual((arm["state"], arm["until"], arm["ready"], arm["on_green"]["run"], arm["on_green"]["name"], self.steps()),
                         ("pending", "merged", False, "", "st-release", []), "the flags and the on-green given take the place of its own")

    def test_a_merge_wakes_it_and_ends_it_green(self):
        name, heir, sha, red = self.second_red("--ready", "--on-green-run", "echo moved")
        self.poll(T0 + 5 * self.DAY, self.mr("failed", sha=sha, state="merged"), name=heir)
        self.assertEqual(self.section(heir)[2:4], ["Next: none", "DONE - MR merged; `echo moved` exit 0: moved"],
                         "merged by hand: nothing left to ready, and its on-green runs")
        self.assertEqual((self.ops(heir), self.steps()), (["add", "wake", "green", "done"], []))

    def test_no_merge_in_seven_days_is_told_once_and_the_merge_wakes_it_with_its_on_green(self):
        self.session()
        prompt = self.tmp / "st-pin.md"
        prompt.write_text("Repo: /Users/me/repo   Session: st-pin   Story: st\nModel: opus   Effort: high\n\nToday: pin the build.\n")
        self.add("--mr", MR, "--until", "merged", "--on-green", str(prompt))
        self.poll(T0 + 60, self.mr("success"))
        waits = self.mr("success", detailed_merge_status="not_approved")
        self.poll(T0 + 120, waits)
        end = T0 + 61 + 7 * self.DAY
        self.poll(end, waits)
        self.assertEqual(bare(self.section())[1:6], [
            f"Watch: not merged in 7 days (last answer: waiting for approval) {self.clock(end)} · sha {self.pushed[:7]} · 10081 min · {MR}",
            "Next: watching repo!12#2", "DONE - nothing new", "FOR ME - Look at repo!12: not merged in 7 days.",
            "OPEN - not merged in 7 days (last answer: waiting for approval); repo!12#2 sleeps until that changes"])
        heir = self.arm("repo!12#2")
        self.assertEqual((heir["state"], heir["phase"], heir["on_green"]["name"]), ("sleeping", "merge", "st-pin"))
        copy = self.claude / "spawned" / f"st-pin-{self.stamp(end, '%Y%m%d-%H%M%S')}.md"
        self.assertEqual((heir["on_green"]["prompt"], copy.read_text()), (str(copy), prompt.read_text()))
        prompt.unlink()  # a temporary folder, gone by the day of the merge
        before = self.story()
        self.poll(T0 + 10 * self.DAY, waits, name="repo!12#2")
        self.assertEqual((self.story(), self.spawned()), (before, []), "still waiting for approval: nothing")
        for status in ("unchecked", "not_approved", "mergeable"):  # GitLab looks at it anew after each push to the target
            self.poll(T0 + 11 * self.DAY, self.mr("success", detailed_merge_status=status), name="repo!12#2")
        self.assertEqual((self.story(), self.arm("repo!12#2")["state"]), (before, "sleeping"),
                         "a wait for the merge in other words is still the wait that was told")
        t = T0 + 12 * self.DAY
        self.poll(t, self.mr("success", state="merged", merge_commit_sha=self.pushed), name="repo!12#2")
        self.assertIn("\nDONE - repo!12#2 watches again and starts st-pin on green: what repo!12 left you at ", self.story())
        self.assertEqual(self.arm("repo!12#2")["phase"], "target")
        self.poll(t + 60, [{"status": "success"}], name="repo!12#2")
        self.assertEqual(self.section("repo!12#2")[2], "Next: started st-pin")
        self.assertEqual(self.spawned(), [f"{self.repo}|no CLAUDE_PID|--from-watch repo!12#2 --story st --repo {self.repo} "
                                          f"--name st-pin --model opus --effort high {copy}"])

    def test_a_merge_that_is_blocked_while_it_sleeps_wakes_it_at_the_second_ask(self):
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.mr("success"))
        self.poll(T0 + 61 + 7 * self.DAY, self.mr("success", detailed_merge_status="not_approved"))
        before, t = self.story(), T0 + 8 * self.DAY
        self.poll(t, self.mr("success", has_conflicts=True), name="repo!12#2")
        self.assertEqual((self.story(), self.arm("repo!12#2")["state"]), (before, "sleeping"), "the moment between green and the merge looks the same")
        self.poll(t + 600, self.mr("success", has_conflicts=True), name="repo!12#2")
        self.assertEqual(bare(self.section("repo!12#2"))[2:5], ["Next: watching repo!12#3", "DONE - nothing new",
                                                                "FOR ME - Look at repo!12: merge blocked: conflict."])
        arm = self.arm("repo!12#3")
        self.assertEqual((arm["state"], arm["phase"], arm["merging"], self.steps()), ("pending", "merge", t + 600, ["repo!12#2"]),
                         "told once, in place of the wait, and the watch goes on as a blocked merge's does")

    def test_a_check_of_the_repositorys_own_that_words_every_answer_anew_wakes_nothing(self):
        conf, said = self.tmp / "xdg" / "flowkit" / "capacity.conf", self.tmp / "said"
        conf.parent.mkdir(parents=True)
        conf.write_text(f"[{self.repo}]\nslots = 1\ncheck = read c m < {said}; echo \"$m\"; exit $c\n")
        said.write_text("1 3 tests failed at 10:00\n")
        name, heir, sha, red = self.second_red()
        self.assertEqual(self.arm(heir)["asleep"], {"since": T0 + 660, "said": ["red", "", sha, []], "what": "red again after one fix"})
        before = self.story()
        for n in range(3):
            said.write_text(f"1 3 tests failed at 10:{n + 1}0\n")
            self.poll(T0 + 1260 + n * 600, red, name=heir)
        self.assertEqual((self.story(), self.arm(heir)["answer"]), (before, "check red: 3 tests failed at 10:30"),
                         "the time in its last line is no change")
        said.write_text("2 41 of 90 done\n")
        self.poll(T0 + 3600, red, name=heir)
        self.assertEqual((self.arm(heir)["state"], self.steps()), ("pending", []), "it runs again: awake")
        self.poll(T0 + 3601 + 6 * 3600, red, name=heir)
        before = self.story()
        self.assertIn(f"\nFOR ME - Look at repo!12: no result in 6 h.\n", bare(before))
        said.write_text("2 42 of 90 done\n")
        self.poll(T0 + 8 * 3600, red, name="repo!12#4")
        self.assertEqual((self.story(), self.arm("repo!12#4")["state"]), (before, "sleeping"), "further on and still no result: nothing")
        said.write_text("0 90 of 90 done\n")
        self.poll(T0 + 9 * 3600, red, name="repo!12#4")
        self.assertEqual(self.section("repo!12#4")[3], "DONE - check green: 90 of 90 done")

    def test_nothing_is_asked_while_the_end_it_sleeps_on_is_still_being_written(self):
        """A fix slice that did not start ends in its wrapper, whose record can take long, while the poller asks the rest."""
        name, heir, sha, red = self.second_red("--on-green-run", "echo moved")
        told = {**self.arm(heir), "name": name, "state": "closing", "asleep": None, "heir": heir, "did": ["heir"], "claimed": time.time(),
                "closer": os.getpid(), "outcome": {"kind": "red", "what": "red again after one fix", "at": T0 + 660, "link": ""}}
        (self.dir / f"{name}.json").write_text(json.dumps(told))
        before, asked = self.story(), len(self.calls())
        self.poll(T0 + 665, self.mr("running", sha=sha), name=heir)
        self.assertEqual((self.arm(heir) and self.arm(heir)["state"], self.story(), len(self.calls())), ("sleeping", before, asked),
                         "the watch that writes it is no other watch of the request, and its to-do cannot be taken over yet")
        (self.dir / f"{name}.json").unlink()
        self.poll(T0 + 725, self.mr("running", sha=sha), name=heir)
        self.assertEqual((self.arm(heir)["state"], self.steps()), ("pending", []), "once it stands there, it goes on as ever")

    def test_a_pipeline_cancelled_or_missing_is_slept_on_and_a_request_closed_ends_it(self):
        self.add("--mr", MR, "--until", "merged")
        self.poll(T0 + 60, self.mr("canceled"))
        self.assertIn("   Why you: only a push, a rerun or the merge moves this on, and the watch makes none of them.\n", self.story())
        heir = self.arm("repo!12#2")
        self.assertEqual((heir["state"], heir["asleep"]), ("sleeping", {
            "since": T0 + 60, "said": ["report", "pipeline canceled", self.pushed, 7], "what": "pipeline canceled"}))
        self.assertEqual(self.watch("list").stdout, f"repo!12#2 · st · sleeping (since {self.stamp(T0 + 60)}: pipeline canceled) · "
                         f"sha {self.pushed[:7]} · armed {self.clock(T0)} · {self.clock(T0 + 60)} pipeline canceled\n")
        before = self.story()
        self.poll(T0 + 660, self.mr("canceled"), name="repo!12#2")
        self.assertEqual(self.story(), before)
        self.poll(T0 + 1260, self.mr(state="closed"), name="repo!12#2")
        said = self.section("repo!12#2")
        self.assertEqual(bare(said)[2:6], ["Next: none", "DONE - nothing new", "FOR ME - Look at repo!12: MR closed.", "OPEN - MR closed"])
        self.assertIn("   What to expect: this watch has ended and writes nothing more.", said)
        self.assertEqual(list(self.dir.glob("repo*.json")), [], "closed without a merge: a real end, and nothing sleeps on it")
        name = self.add("--mr", "https://gitlab.com/g/p/-/merge_requests/13")
        self.poll(T0 + 16 * 60, self.mr(), name=name)
        self.assertEqual(self.arm(f"{name}#2")["asleep"]["what"], f"no pipeline for {self.pushed[:7]} after 15 min")
        before = self.story()
        self.poll(T0 + 3600, self.mr(), name=f"{name}#2")
        self.assertEqual(self.story(), before, "still none")
        t = T0 + 7 * 3600
        self.poll(t, self.mr("running"), name=f"{name}#2")
        arm = self.arm(f"{name}#2")
        self.assertEqual((arm["state"], arm["answer"], arm["targeted"]), ("pending", "running", t),
                         "a pipeline that starts wakes it, and its six hours count from there")
        self.poll(t + 6 * 3600 + 1, self.mr("running"), name=f"{name}#2")
        self.assertEqual(bare(self.section(f"{name}#2"))[2:5], [f"Next: watching {name}#3", "DONE - nothing new",
                                                                "FOR ME - Look at repo!13: no result in 6 h."])
        before = self.story()
        self.poll(t + 7 * 3600, self.mr("running"), name=f"{name}#3")
        self.assertEqual(self.story(), before, "it still runs: nothing")
        self.poll(t + 8 * 3600, self.mr("success"), name=f"{name}#3")
        self.assertEqual(self.section(f"{name}#3")[3], "DONE - pipeline green")

    def test_a_fix_slice_that_did_not_start_is_slept_on_and_seven_days_asleep_end_it(self):
        self.session()
        self.add("--mr", MR, "--on-green-run", "echo moved")
        self.spawns("repo has uncommitted changes; commit them first (or --force):", 6)
        red = self.mr("failed", pipeline_sha="c" * 40)  # a merged-results pipeline, whose end counts at the second ask
        self.poll(T0 + 60, red)
        self.red(at=T0 + 120, pipeline_sha="c" * 40)
        self.section()
        heir = self.arm("repo!12#2")
        self.assertEqual((heir["state"], heir["asleep"]["said"], "fix" in heir, "red" in heir),
                         ("sleeping", ["red", "pipeline red", self.pushed, 7], False, False))
        before, asked = self.story(), len(self.calls())
        self.poll(T0 + 720, red, name="repo!12#2")
        arm = self.arm("repo!12#2")
        self.assertEqual((arm["answer"], arm["state"]), ("failed, asked once more", "sleeping"), "no answer yet: no change")
        self.poll(T0 + 1320, red, name="repo!12#2")
        self.assertEqual((self.story(), self.arm("repo!12#2")["answer"], len(self.calls()) - asked), (before, "pipeline red", 2),
                         "the red that was told: nothing written, no failed jobs asked for")
        for n in range(16):
            self.poll(T0 + 1920 + n * 600, last="glab: 401 Unauthorized", name="repo!12#2")
        arm = self.arm("repo!12#2")
        self.assertEqual((arm["state"], arm["errors"], self.story()), ("sleeping", 16, before), "asks that fail wake nothing and end nothing")
        self.poll(T0 + 120 + 7 * self.DAY, red, name="repo!12#2")
        self.assertEqual((self.story(), self.arm("repo!12#2")["errors"]), (before, 0), "seven days to the minute: still asleep")
        self.poll(T0 + 121 + 7 * self.DAY, red, name="repo!12#2")
        said = self.section("repo!12#2")
        self.assertEqual(bare(said)[2:5], ["Next: none", "DONE - nothing new", "FOR ME - Look at repo!12: asleep 7 days with no change: "
                                           "pipeline red; the fix slice did not start."])
        self.assertIn(f"   What to do: look at {MR}; its on-green was not run, your call: `echo moved`", said)
        self.assertIn("   What to expect: this watch has ended and writes nothing more.", said)
        self.assertEqual((self.ops("repo!12#2"), self.arm("repo!12#2")), (["add", "error", "deadline", "done"], None),
                         "ended for good, with a section of its own")
        self.assertIn(f"\n## repo!12 (re-armed as repo!12#2) · {self.stamp(T0 + 121 + 7 * self.DAY)}\n", self.story())
        self.assertIn("\nDONE - repo!12#2 ends with no change, and its own section takes the place of what repo!12 left you at "
                      f"{self.clock(T0 + 120)} (pipeline red; the fix slice did not start", self.story())
        self.assertEqual(self.steps(), ["repo!12#2"], "one to-do of one request, the newest")

    def test_a_watch_that_sleeps_is_over_once_another_watch_of_its_request_is_awake(self):
        self.add("--mr", MR, "--on-green-run", "echo moved")
        self.poll(T0 + 60, self.mr("canceled"))
        other = self.add("--mr", MR, "--name", "st-mr", at=T0 + 120)  # under another name: no sleeping watch is armed in place
        asked = len(self.calls())
        self.poll(T0 + 660, self.mr("running"), name="repo!12#2")
        self.assertEqual((self.arm("repo!12#2"), len(self.calls()) - asked, self.arm(other)["state"]), (None, 0, "pending"),
                         "two watches would both act on a green: the one that sleeps asks nothing more")
        self.assertIn(f"\n> watch repo!12#2 · asleep no longer: st-mr watches {MR} now; its on-green is not that watch's: `echo moved` "
                      f"· {self.stamp(T0 + 660)}\n", self.story())
        self.assertEqual([(e["op"], e.get("end")) for e in self.events("repo!12#2")][-1], ("done", "superseded"))

    def test_the_poller_keeps_nothing_awake_for_a_watch_that_sleeps(self):
        self.add()
        self.poll(T0 + 60, self.mr("canceled"))
        self.says(last=self.mr("canceled"))
        beat = self.dir / "poller.pid"
        beat.unlink()
        poller = subprocess.Popen([sys.executable, str(self.script), "run"], cwd=self.tmp,
                                  env={**self.env, "FLOWKIT_WATCH_POLL": "0.2", "FLOWKIT_WATCH_NOW": str(T0 + 120)})
        self.addCleanup(poller.wait)
        self.addCleanup(poller.terminate)
        self.until(beat.exists, "the poller")
        self.until(lambda: self.arm("repo!12#2")["polled"] == T0 + 120, "its ask of the watch that sleeps")
        for _ in range(3):
            last = beat.stat().st_mtime
            self.until(lambda: beat.stat().st_mtime > last, "its next beat")
        self.assertEqual((self.arm("repo!12#2")["state"], (self.tmp / "caffeinate.calls").exists()), ("sleeping", False),
                         "asked every tenth minute, for days: nothing kept awake")


class OnGreen(Launches):
    def pin(self, header="Model: opus   Effort: max"):
        prompt, other = self.tmp / "st-pin.md", self.tmp / "backend"
        prompt.write_text(f"Repo: /Users/me/backend   Session: st-pin   Story: st\n{header}\n\nToday: pin the build.\n")
        git(self.tmp, "init", "-q", str(other))
        return prompt, other

    def test_the_command_runs_first_then_the_prompt_starts(self):
        self.session()
        prompt, other = self.pin()
        run = f'test ! -e {self.tmp}/spawn.calls && echo "$FLOWKIT_WATCH_NAME ran in $PWD before the launch"'
        self.add("--mr", MR, "--on-green-run", run, "--on-green", str(prompt), "--repo", str(other))
        self.poll(T0 + 60, self.mr("success"))
        self.assertEqual(self.section()[2:5], [
            "Next: started st-pin", f"DONE - pipeline green; `{run}` exit 0: repo!12 ran in {self.repo} before the launch; "
            "started st-pin (auto, effort xhigh for max)", "FOR ME - nothing new"])
        self.assertEqual(self.spawned(), [f"{other}|no CLAUDE_PID|--from-watch repo!12 --story st --repo {other} --name st-pin "
                                          f"--model opus --effort xhigh {prompt}"], "the prompt's own model, its effort capped")
        self.assertEqual((self.arm(), self.ops(), self.events()[-1]["next"]), (None, ["add", "green", "done"], "started st-pin"))

    def test_a_command_that_fails_and_a_prompt_that_does_not_start_are_for_the_user(self):
        self.session()
        prompt, other = self.pin("Needs: none")
        run = "echo no such state >&2; exit 3"
        self.add("--mr", MR, "--on-green-run", run, "--on-green", str(prompt), "--repo", str(other))
        self.spawns("repo has uncommitted changes; commit them first (or --force):", 6)
        self.poll(T0 + 60, self.mr("success"))
        kept = f"{self.claude / 'spawned' / 'st-pin'}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(T0 + 60))}.md"
        self.assertEqual(bare(self.section())[2:10], [
            "Next: pending st-pin", f'Prompt: {kept} — launch: cd {other} && claude -n st-pin --model fable --effort xhigh "$(cat {kept})"',
            "Waits: the watch repo!12 turned green but could not start it: flowkit-spawn exit 6, the tree has uncommitted changes; its "
            f"output: {self.dir / 'launched' / 'st-pin.log'}", f"DONE - pipeline green; `{run}` exit 3: no such state", "FOR ME",
            "1. Run the on-green command of repo!12 yourself.",
            "2. Decide whether st-pin still starts: the tree has uncommitted changes.", "   Starts: st-pin"])
        self.assertIn(f"   What to do: run `{run}` yourself once you see why it failed.", self.section())
        self.assertIn(f"   What to do: settle what stopped it in `{other}`: the tree has uncommitted changes; once st-pin may start, mark "
                      "this done; if it is not wanted any more, run `flowkit-start discard st-pin` first.", self.section())
        self.assertEqual(Path(kept).read_text(), prompt.read_text(), "the user may start it days on: its prompt is kept in the store")
        self.assertEqual(self.held(), {"st-pin": "st|repo!12|decide whether st-pin still starts: the tree has uncommitted changes."})
        self.assertIn(f"--name st-pin --model fable --effort xhigh {prompt}", self.spawned()[0], "the registering slice's model")
        name = self.add("--check", "exit 0", "--name", "build", "--on-green", str(prompt), "--repo", str(other))
        self.spawns("QUEUED #1, ~10:15 · id=3 · busy: backend is held by st-s9 since 10:00", 11)
        self.poll(T0 + 120, name=name)
        self.assertEqual(self.section(name)[2:4], ["Next: queued st-pin", "DONE - check green; queued st-pin (auto): "
                                                   "busy: backend is held by st-s9 since 10:00"])

    def held(self):
        """The sessions that wait for the user's start, each with the key of the step that holds it."""
        out = subprocess.run([sys.executable, str(self.script.parent / "handoff.py"), "start", "waiting"], capture_output=True,
                             text=True, env=self.env, check=True)
        return {entry["name"]: entry["step"] for entry in json.loads(out.stdout)["waiting"]}

    def test_each_end_with_a_session_behind_it_is_one_to_do_that_holds_its_start(self):
        """Decisions 213 and 220: whatever ended the watch, the session it was to start is told of once and kept."""
        self.session()
        prompt, other = self.pin("Model: opus   Effort: max")
        green = ("--on-green", str(prompt), "--repo", str(other))
        story = self.claude / "stories" / "st.md"

        def ended(name, what, why="the watch starts st-pin on green alone, and whether it still starts is your word"):
            said = self.section(name)
            self.assertEqual((said[2], [line for line in said if line.startswith(("FOR ME", "   Why you", "   Starts"))]), (
                "Next: pending st-pin", [f"FOR ME - Decide whether st-pin still starts: {what}.", f"   Why you: {why}.",
                                         "   Starts: st-pin"]), name)
            self.assertEqual(self.held(), {"st-pin": f"st|{name}|decide whether st-pin still starts: {what}.".lower()}, name)
            self.assertEqual(self.spawned(), [line for line in self.spawned() if " --name st-fix-" in line], "nothing started it")
            (self.claude / "flowkit" / "waiting" / "st-pin.json").unlink()

        # its target branch red after the merge
        self.add("--mr", MR, "--until", "merged", *green)
        git(self.origin, "update-ref", "refs/heads/main", self.pushed)
        self.poll(T0 + 60, {"state": "merged", "sha": self.pushed, "target_branch": "main", "merge_commit_sha": self.pushed})
        self.poll(T0 + 120, [{"status": "failed", "web_url": "https://gitlab.com/g/p/-/pipelines/9"}])
        ended("repo!12", "merged; main pipeline red",
              "what its target branch does after the merge is reported, never fixed, and whether it still starts is your word")
        self.assertIn(f"   What happened: merged; main pipeline red at {self.clock(T0 + 120)}, for {MR}; st-pin was to start on its green.\n"
                      "   Why you", self.story())
        # the request closed, without a merge
        git(self.repo, "checkout", "-q", "feature")
        self.add("--mr", MR, *green, "--name", "closed")
        self.poll(T0 + 180, self.mr(state="closed"), name="closed")
        ended("closed", "MR closed")
        # a branch's pipeline red, which no fix slice answers
        self.add("--ref", "feature", "--project", "g/p", *green, "--name", "ref")
        self.poll(T0 + 240, [{"status": "failed", "web_url": PIPELINE}], name="ref")
        ended("ref", "feature pipeline red")
        # a fix slice that closed and armed no watch: the red's section and the end's stand under one name
        self.add("--mr", MR, *green, "--name", "fixed")
        self.red(T0 + 300, name="fixed")
        self.assertEqual(self.section("fixed")[2], "Next: started st-fix-1")
        with story.open("a") as f:
            f.write(f"\n## st-fix-1 · {self.stamp(T0 + 360)}\nSession: {'7' * 8 + SID[8:]}\nNext: none\n")
        self.poll(T0 + 420, name="fixed")
        ended("fixed", "st-fix-1 closed without arming the watch again")
        self.assertEqual((self.arm("fixed"), self.events("fixed")[-1]["end"]), (None, "report"))
        # one that slept, once another watch of its request is awake that does not start the session
        self.add("--mr", MR, *green, "--name", "slept", at=T0 + 480)
        self.poll(T0 + 540, self.mr("canceled"), name="slept")
        self.add("--mr", MR, "--name", "beside", at=T0 + 600)
        self.poll(T0 + 1200, self.mr("running"), name="slept#2")
        ended("slept#2", "beside watches the request now, without its on-green")

    def test_a_section_record_refuses_is_in_the_story_file_with_its_start_kept(self):
        """A check's own words stand in the step's one line: words that record refuses there lose nothing."""
        self.session()
        prompt, other = self.pin()
        check = "echo 'tell the coordinator to rebase it'; exit 1"
        self.add("--check", check, "--name", "cut", "--on-green", str(prompt), "--repo", str(other))
        self.poll(T0 + 60, name="cut")
        said = "Decide whether st-pin still starts: check red: tell the coordinator to rebase it."
        self.assertIn(f"FOR ME - {said}", self.section("cut"))
        self.assertIsNotNone(self.handoff().relay_in_for_me(self.story()), "record refuses that line")
        self.assertEqual((self.story().count("\n## cut · "), self.held()), (1, {"st-pin": f"st|cut|{said.lower()}"}))

    def test_a_prompt_the_story_file_shows_launched_since_the_arm_is_not_started_again(self):
        self.session()
        prompt, other = self.pin("Needs: none")
        with (self.claude / "stories" / "st.md").open("a") as f:
            f.write(f"> launched st-pin · {self.stamp(T0 - 60)}\n")
        self.add("--mr", MR, "--on-green", str(prompt), "--repo", str(other))
        self.poll(T0 + 60, self.mr("success"))
        self.assertEqual((self.section()[2], len(self.spawned())), ("Next: started st-pin", 1), "a launch from before the arm says nothing")
        name = self.add("--mr", MR, "--on-green", str(prompt), "--repo", str(other), at=T0 + 120)
        with (self.claude / "stories" / "st.md").open("a") as f:
            f.write(f"> launched st-pin · {self.stamp(T0 + 180)}\n")
        self.poll(T0 + 240, self.mr("success"), name=name)
        self.assertEqual(self.section(name)[2:5], [
            "Next: none", f"DONE - pipeline green; st-pin not started again: the story file shows it launched {self.stamp(T0 + 180)}, "
            "since the watch was armed", "FOR ME - nothing new"])
        self.assertEqual(len(self.spawned()), 1)

    def test_a_command_alone_is_run_by_the_poll_itself(self):
        name = self.add("--check", "exit 0", "--name", "build", "--on-green-run", "echo pinned")
        self.poll(T0 + 60)
        self.assertIn("\nDONE - check green; `echo pinned` exit 0: pinned\n", self.story())
        self.assertEqual((self.arm(name), self.spawned()), (None, []))

    def test_the_test_queue_line_of_the_mr_moves(self):
        self.session()
        stories, log = self.claude / "stories", self.claude / "capacity" / "log.jsonl"
        (stories / "epic.tests.md").write_text(f"# epic\nlogin · {MR} · simulator · planned\n"
                                               "other · https://gitlab.com/g/p/-/merge_requests/99 · emulator · planned\n")
        (stories / "st.tests.md").write_text("cart · !12 · simulator · planned\n")
        log.parent.mkdir(parents=True)
        log.write_text("".join(json.dumps({"t": T0 - n, "event": "watch", "op": "green", "name": f"repo!{n}", "story": "old",
                                           "repo": str(self.repo), "minutes": n}) + "\n" for n in (10, 20, 60)))

        def raw():
            return (stories / "epic.tests.md").read_text().splitlines()[1:] + (stories / "st.tests.md").read_text().splitlines()

        def lines():  # without the Since: field testq set keeps, which the first look below reads
            return [re.sub(r"(?:\s*·\s*)+Since: [0-9-]+ [0-9:]+$", "", line) for line in raw()]

        self.add()
        eta = self.clock(T0 + 20 * 60)
        self.assertEqual(lines(), [f"login · {MR} · simulator · building · {eta}",
                                   "other · https://gitlab.com/g/p/-/merge_requests/99 · emulator · planned",
                                   f"cart · {MR} · simulator · building · {eta}"],
                         "the ETA is the repository's median green, and a bare !12 gets the MR's link")
        since = time.strftime("%Y-%m-%d %H:%M", time.localtime(T0))
        self.assertEqual([line.endswith(f" · Since: {since}") for line in raw()], [True, False, True])
        self.red()
        self.section()
        self.assertEqual(lines()[::2], [f"login · {MR} · simulator · fixing", f"cart · {MR} · simulator · fixing"])
        name, sha = self.fix_closes(self.repo, T0 + 600)
        self.assertEqual(lines()[0], f"login · {MR} · simulator · building · {self.clock(T0 + 600 + 20 * 60)}")
        self.poll(T0 + 660, self.mr("success", sha=sha), name=name)
        self.assertEqual(lines()[::2], [f"login · {MR} · simulator · ready to test", f"cart · {MR} · simulator · ready to test"])

    def test_a_green_leaves_a_line_the_user_tests_or_passed_and_one_merged_or_dropped(self):
        """With --until merged the green comes after the merge: a line the user is testing or passed, one the
        poller set merged and one dropped stay as they are; a line still fixing turns ready."""
        self.session()
        queue = self.claude / "stories" / "st.tests.md"
        self.add()
        queue.write_text("".join(f"{item} · {MR} · simulator · {state}\n" for item, state in (
            ("a", "testing"), ("b", "passed"), ("c", "merged"), ("d", "dropped"), ("e", "fixing"))))
        self.poll(T0 + 60, self.mr("success"))
        self.assertEqual([re.sub(r"(?:\s*·\s*)+Since: [0-9-]+ [0-9:]+$", "", line) for line in queue.read_text().splitlines()], [
            f"a · {MR} · simulator · testing", f"b · {MR} · simulator · passed", f"c · {MR} · simulator · merged",
            f"d · {MR} · simulator · dropped", f"e · {MR} · simulator · ready to test"])

    def test_a_green_puts_no_device_test_on_a_device(self):
        """A line whose gate is a device test turns ready by its rig's `flowkit-capacity ready` alone. On a green one that
        is `running` or `queued`, its rig's words, or `ready` stays as it is; one still `building` or `fixing` says how far its
        rig is: `running` where a hold serves it, `queued` where a launch that does waits, and where nothing does that it has
        no rig, with one line in the story file. A line with another gate turns ready as before."""
        self.session()
        queue, state = self.claude / "stories" / "st.tests.md", self.claude / "capacity"
        self.add()
        device = "Gate: your device test"
        queue.write_text("".join(f"{item} · {MR} · simulator · {said} ·  · {gate}\n" for item, said, gate in (
            ("a", "running", device), ("b", "queued, wave 2", device), ("c", "ready to test", device), ("d", "building", device),
            ("e", "fixing", device), ("f", "building", device), ("g", "building", "Gate: your look"),
            ("h", "building", "Gate: merges on green"))))
        for folder in ("queue", "resources"):
            (state / folder).mkdir(parents=True, exist_ok=True)
        (state / "resources" / "simulator.json").write_text(json.dumps(
            {"session": SID, "name": "st-rig", "purpose": "you", "serves": [{"queue": "st", "item": "d"}]}))
        brief = self.tmp / "rig.md"
        brief.write_text("For-test: st#e\n\nPut it on the phone.\n")
        (state / "queue" / "1.json").write_text(json.dumps({"tree": str(self.repo), "name": "st-rig-2", "prompt": str(brief)}))
        self.poll(T0 + 60, self.mr("success"))
        lines = [re.sub(r"(?:\s*·\s*)+Since: [0-9-]+ [0-9:]+$", "", line) for line in queue.read_text().splitlines()]
        self.assertEqual([line.split(" · ")[3] for line in lines], [
            "running", "queued, wave 2", "ready to test", "running", "queued", "queued: green, no rig yet", "ready to test",
            "ready to test"])
        story = (self.claude / "stories" / "st.md").read_text()
        self.assertEqual(story.count("no rig serves the device test"), 1, story)
        self.assertIn("no rig serves the device test st#f", story)

    def test_a_rig_that_cannot_be_looked_up_leaves_its_line_and_stops_no_green(self):
        self.session()
        queue, state = self.claude / "stories" / "st.tests.md", self.claude / "capacity"
        self.add()
        queue.write_text(f"a · {MR} · simulator · building ·  · Gate: your device test\nb · {MR} · simulator · building\n")
        (state / "queue").mkdir(parents=True, exist_ok=True)
        (state / "queue" / "1.json").write_text(json.dumps({"tree": str(self.repo), "name": "st-rig", "prompt": 5}))
        self.says(self.mr("success"))
        out = self.watch("poll", at=T0 + 60)
        self.assertEqual((out.returncode, out.stderr.startswith("repo!12: the rig of st#a is not known: TypeError")), (0, True), out.stderr)
        self.assertEqual([line.split(" · ")[3] for line in queue.read_text().splitlines()], ["building", "ready to test"])
        self.assertIsNone(self.arm(), "the watch is over all the same")

    def test_a_line_whose_mr_field_holds_the_link_keeps_the_field_as_written(self):
        """The link goes over a bare !12 alone: a field that names another request beside the link stays as it is,
        so that request's own watch still finds the line."""
        self.session()
        queue, other = self.claude / "stories" / "st.tests.md", "https://gitlab.com/g/q/-/merge_requests/13"
        queue.write_text(f"both · {MR} + {other} · simulator · planned\n")
        self.add()
        self.assertEqual(queue.read_text().split(" · ")[:4], ["both", f"{MR} + {other}", "simulator", "building"])


class Timed(Launches):
    """A check that sleeps until its time (--at), then waits seven days for its result: asked every minute for six
    hours, every tenth minute after."""
    AT = T0 + 3 * 86400  # three days after the watch is added
    WEEK = 7 * 86400

    def test_a_watch_added_days_ahead_asks_nothing_until_its_time_and_its_seven_days_count_from_there(self):
        asked = self.tmp / "asked"
        check = f"echo asked >> {asked}; echo not yet; exit 2"
        out = self.watch("add", "--story", "st", "--check", check, "--name", "cut", "--at", self.stamp(self.AT),
                         "--says", " the release  branch is cut ", at=T0)
        self.assertEqual((out.stdout, out.stderr),
                         (f"watching cut · sha {self.pushed[:7]} · until green · asks from {self.stamp(self.AT)} · "
                          f"deadline {self.stamp(self.AT + self.WEEK)}\n", ""))
        arm = self.arm("cut")
        self.assertEqual((arm["state"], arm["at"], arm["says"], arm["woke"]), ("waiting-at", self.AT, "the release branch is cut", None))
        self.assertEqual(self.watch("list").stdout,
                         f"cut · st · waiting-at (from {self.stamp(self.AT)}) · sha {self.pushed[:7]} · armed {self.clock(T0)} · "
                         f"deadline {self.stamp(self.AT + self.WEEK)}\n")
        self.assertEqual(self.add("--check", check, "--name", "cut", "--at", self.stamp(self.AT + 3600), at=T0 + 60), "cut",
                         "added again while it sleeps: the same watch, at its new time")
        self.assertEqual((self.arm("cut")["at"], self.arm("cut")["state"], self.arm("cut")["says"], self.arm("cut")["deadline"]),
                         (self.AT + 3600, "waiting-at", "the release branch is cut", self.AT + 3600 + self.WEEK),
                         "its words stay when the call gives none, and its seven days move with its time")
        self.add("--check", check, "--name", "cut", "--at", self.stamp(self.AT), "--says", "the release branch is cut", at=T0 + 120)
        for t in (T0 + 180, T0 + 7 * 3600, self.AT - 1):
            self.poll(t)
        arm = self.arm("cut")
        self.assertEqual((asked.exists(), arm["state"], arm["polled"], self.story(), self.ops()),
                         (False, "waiting-at", None, "", ["add", "arm", "arm"]), "no ask and no deadline before its time")
        self.poll(self.AT)
        arm = self.arm("cut")
        self.assertEqual((asked.read_text(), arm["state"], arm["targeted"], arm["woke"], arm["answer"], self.ops()),
                         ("asked\n", "pending", self.AT, self.AT, "not yet", ["add", "arm", "arm", "wake"]), "its first poll at its time asks")
        self.poll(self.AT + 6 * 3600 + 1)
        self.assertEqual((self.story(), self.module().pace(self.arm("cut"), self.AT + 6 * 3600 + 1)), ("", 10),
                         "past six hours it waits on, asked every tenth minute")
        self.poll(self.AT + self.WEEK - 1)
        self.assertEqual(self.story(), "", "seven days from its time, not from its add")
        self.poll(self.AT + self.WEEK)
        self.assertIn(f"\nWatch: no result by {self.stamp(self.AT + self.WEEK)} (last answer: not yet) {self.clock(self.AT + self.WEEK)} "
                      f"· sha {self.pushed[:7]} · 10080 min\n", self.story(), "its minutes count from its first ask")
        self.assertEqual(self.ops(), ["add", "arm", "arm", "wake", "deadline", "done"])
        self.assertEqual(self.events()[-1]["minutes"], 10080)

    def test_what_add_refuses_of_a_timed_watch(self):
        (self.tmp / "p.md").write_text("Today: x\n")
        for args, why in [(("--mr", MR, "--at", self.stamp(self.AT)), "--at and --says are a --check watch's"),
                          (("--ref", "main", "--says", "the cut"), "--at and --says are a --check watch's"),
                          (("--check", "exit 2", "--name", "cut", "--at", "Tue 08:00"), "--at takes a local time, YYYY-MM-DD HH:MM"),
                          (("--check", "exit 2", "--name", "cut", "--says", "the\x07cut"), "--says takes plain words on one line"),
                          (("--check", "exit 2", "--name", "cut", "--at", self.stamp(self.AT), "--on-green", str(self.tmp / "p.md")),
                           "its --on-green prompt is one the store keeps until then")]:
            out = self.watch("add", "--story", "st", *args)
            self.assertEqual((out.returncode, out.stdout), (1, ""), args)
            self.assertIn(why, out.stderr)
        self.assertEqual(list(self.dir.glob("*.json")), [])
        self.assertEqual(self.add("--check", "exit 2", "--name", "now", "--at", self.stamp(T0 - 60)), "now")
        self.assertEqual((self.arm("now")["state"], self.arm("now")["at"]), ("pending", T0 - 60), "a time already past asks at once")
        self.add("--check", "exit 2", "--name", "soon", "--on-green", str(self.tmp / "p.md"))
        kept = self.arm("soon")["on_green"]["prompt"]
        self.assertEqual(Path(kept).parent, self.claude / "spawned", "with no time and no date given, the store gets a copy")
        self.add("--check", "exit 2", "--name", "soon", "--at", self.stamp(self.AT))
        self.assertEqual((self.arm("soon")["state"], self.arm("soon")["on_green"]["prompt"]), ("waiting-at", kept),
                         "which the same watch keeps when a time is given later")
        arm = self.arm("soon")  # an arm of 0.47.0 or older may still keep a prompt from outside the store
        (self.dir / "soon.json").write_text(json.dumps({**arm, "on_green": {**arm["on_green"], "prompt": str(self.tmp / "p.md")}}))
        out = self.watch("add", "--story", "st", "--check", "exit 2", "--name", "soon", "--at", self.stamp(self.AT + 60))
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        self.assertIn("its --on-green prompt is one the store keeps until then", out.stderr, "nor the prompt it keeps of its earlier add")
        self.assertEqual((self.arm("soon")["state"], self.arm("soon")["at"]), ("waiting-at", self.AT))

    def test_a_watch_that_sleeps_keeps_nothing_awake_and_its_time_does(self):
        self.add("--check", "exit 2", "--name", "cut", "--at", self.stamp(self.AT))
        beat = self.dir / "poller.pid"
        beat.unlink()

        def poller(t):
            proc = subprocess.Popen([sys.executable, str(self.script), "run"], cwd=self.tmp,
                                    env={**self.env, "FLOWKIT_WATCH_POLL": "0.2", "FLOWKIT_WATCH_NOW": str(t)})
            self.addCleanup(proc.wait)
            self.addCleanup(proc.terminate)
            return proc

        early = poller(self.AT - 60)
        self.until(beat.exists, "the poller")
        for _ in range(3):
            last = beat.stat().st_mtime
            self.until(lambda: beat.stat().st_mtime > last, "its next beat")
        self.assertEqual((self.arm("cut")["state"], (self.tmp / "caffeinate.calls").exists()), ("waiting-at", False),
                         "a watch that sleeps for days keeps no computer awake")
        early.terminate()
        early.wait()
        poller(self.AT)
        self.until(lambda: self.arm("cut")["state"] == "pending", "its first ask, at its time")
        self.until((self.tmp / "caffeinate.calls").exists, "the keep-awake, once it asks every minute")

    def test_failed_asks_of_a_timed_check_are_a_broken_watch_after_six_hours_and_a_check_that_cannot_run_after_fifteen(self):
        self.add("--check", "echo no network >&2; exit 3", "--name", "cut", "--at", self.stamp(self.AT))
        for n in range(16):
            self.poll(self.AT + n * 60)
        arm = self.arm("cut")
        self.assertEqual((arm["errors"], arm["failing"], self.story()), (16, self.AT, ""), "sixteen failed asks are no outage yet")
        self.poll(self.AT + 6 * 3600)
        self.assertEqual(self.story(), "")
        self.poll(self.AT + 6 * 3600 + 1)
        self.assertIn("\nFOR ME - Look at cut: watch broken: no network.\n", self.story(),
                      "nothing but failed asks for six hours: the check is broken, long before its seven days")
        self.assertEqual(self.ops(), ["add", "wake", "error", "report", "done"])
        check = "gti ls-remote; exit $?"
        name = self.add("--check", check, "--name", "cut", "--at", self.stamp(self.AT + 86400))
        for n in range(15):
            self.poll(self.AT + 86400 + n * 60)
        said = subprocess.run(["sh", "-c", check], capture_output=True, text=True).stderr.strip().splitlines()[-1]
        self.assertIn(f"\nFOR ME - Look at cut: watch broken: {said}.\n", self.story().split("\n## ")[-1],
                      "a check the shell cannot run (exit 127) never answers: no wait mends it")

    def rerun(self, header="Model: opus   Effort: max\nKind: implementation"):
        """The saved prompt of the session the timed watch starts, as a close leaves it."""
        path = self.claude / "spawned" / "st-rerun.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"Repo: /Users/me/repo   Session: st-rerun   Story: st\n{header}\nLeft: 1\n\nToday: the rerun.\n")
        return path

    def test_a_start_whose_watch_ends_with_no_green_waits_for_the_user_again(self):
        prompt = self.rerun()
        launch = f'cd {self.repo} && claude -n st-rerun --model opus --effort max "$(cat {prompt})"'
        code, says = self.tmp / "code", "the release branch is cut"
        check = f'read c m < {code}; echo "$m"; exit $c'
        for n, (end, polls, what, plain) in enumerate([
                ("red", [("1 release 2.4 was deleted", 0)], "check red: release 2.4 was deleted", "check red: release 2.4 was deleted"),
                ("deadline", [("2 not cut yet", 0), ("2 not cut yet", self.WEEK)], "no result by {by} (last answer: not cut yet)",
                 "no result by {by}"),
                ("broken", [("127 gti: not found", m * 60) for m in range(15)], "watch broken: gti: not found",
                 "watch broken: gti: not found")], 1):
            with self.subTest(end):
                at = self.AT + n * 86400
                what, plain = (words.format(by=self.stamp(at + self.WEEK)) for words in (what, plain))
                name = self.add("--check", check, "--name", "cut", "--at", self.stamp(at), "--says", says, "--on-green", str(prompt),
                                at=at - 86400)
                for answer, after in polls:
                    code.write_text(answer)
                    self.poll(at + after)
                self.assertEqual(bare(self.section(name))[1:10], [
                    f"Watch: {what} {self.clock(at + polls[-1][1])} · sha {self.pushed[:7]} · {round(polls[-1][1] / 60)} min",
                    "Next: pending st-rerun", f"Prompt: {prompt} — launch: {launch}",
                    f"Waits: the watch for {says} ended with no green: {what}", "DONE - nothing new",
                    f"FOR ME - Decide whether st-rerun still starts: {plain}.", "   Starts: st-rerun",
                    f"OPEN - {what}; st-rerun waits for your word", "LEFT - see the close that registered this watch"])
                self.assertEqual(self.waiting(), [{"name": "st-rerun", "story": "st", "repo": str(self.repo), "prompt": str(prompt),
                                                   "kind": "implementation", "model": "opus", "effort": "max",
                                                   "why": f"the watch for {says} ended with no green: {what}", "by": name}],
                                 "the start is the user's again, with the prompt's own effort: never dropped with its watch")
                self.assertEqual(self.spawned(), [], "nothing started it")

    def waiting(self):
        """What `flowkit-start waiting` lists, the keys a close's record decides."""
        out = subprocess.run([sys.executable, str(self.script.parent / "handoff.py"), "start", "waiting"], capture_output=True,
                             text=True, env=self.env, check=True)
        return [{k: entry[k] for k in ("name", "story", "repo", "prompt", "kind", "model", "effort", "why", "by")}
                for entry in json.loads(out.stdout)["waiting"]]

    def test_a_start_its_watch_could_not_launch_waits_for_the_user_and_one_launched_meanwhile_does_not(self):
        prompt = self.rerun()
        self.spawns("the tree has uncommitted changes; commit them first (or --force):", 6)
        name = self.add("--check", "exit 0", "--name", "cut", "--at", self.stamp(self.AT), "--says", "the cut", "--on-green", str(prompt))
        self.poll(self.AT)
        why = (f"flowkit-spawn exit 6, the tree has uncommitted changes; its output: {self.dir / 'launched' / 'st-rerun.log'}")
        launch = f'cd {self.repo} && claude -n st-rerun --model opus --effort max "$(cat {prompt})"'
        self.assertEqual(self.section(name)[2:7], [
            "Next: pending st-rerun", f"Prompt: {prompt} — launch: {launch}",
            f"Waits: the watch for the cut turned green but could not start it: {why}", "DONE - check green",
            "FOR ME - Decide whether st-rerun still starts: the tree has uncommitted changes."])
        self.assertEqual([e["name"] for e in self.waiting()], ["st-rerun"], "a launch that failed is no start dropped")
        name = self.add("--check", "exit 1", "--name", "cut", "--at", self.stamp(self.AT + 3600), "--on-green", str(prompt))
        with (self.claude / "stories" / "st.md").open("a") as f:
            f.write(f"> launched st-rerun · {self.stamp(self.AT + 1800)}\n")
        self.poll(self.AT + 3600)
        self.assertEqual(self.section(name)[2:5], [
            "Next: none", f"DONE - st-rerun not left to you: the story file shows it launched {self.stamp(self.AT + 1800)}, "
            "since the watch was armed", "FOR ME - Look at cut: check red."], "started by hand while it slept: never twice")

    def test_a_launch_refused_after_its_own_launched_line_leaves_the_start_to_the_user(self):
        prompt = self.rerun()
        story = self.claude / "stories" / "st.md"
        story.parent.mkdir(parents=True)
        # flowkit-spawn writes its `> launched` line before the pane can still refuse the session
        (self.script.parent.parent / "bin" / "flowkit-spawn").write_text(
            f'#!/bin/sh\necho "> launched st-rerun · {self.stamp(self.AT)} · launched-by: watch cut" >> "{story}"\n'
            'echo "pane %3 is running vim, not an idle shell"\nexit 5\n')
        name = self.add("--check", "exit 0", "--name", "cut", "--at", self.stamp(self.AT), "--says", "the cut", "--on-green", str(prompt))
        self.poll(self.AT)
        why = f"flowkit-spawn exit 5, the pane is busy; its output: {self.dir / 'launched' / 'st-rerun.log'}"
        self.assertEqual((self.section(name)[2], self.section(name)[4:6]), (
            "Next: pending st-rerun", [f"Waits: the watch for the cut turned green but could not start it: {why}", "DONE - check green"]),
            "the line its own launch wrote is no start by somebody else")
        self.assertEqual([e["name"] for e in self.waiting()], ["st-rerun"])

    def test_a_dropped_watch_discards_its_start(self):
        prompt = self.rerun()
        waiting = self.claude / "flowkit" / "waiting"
        waiting.mkdir(parents=True)
        for start, story in (("st-rerun", "st"), ("other-s2", "other")):  # a record an earlier end left, and another story's
            (waiting / f"{start}.json").write_text(json.dumps({"name": start, "story": story, "prompt": str(prompt)}))
        self.add("--check", "exit 2", "--name", "cut", "--at", self.stamp(self.AT), "--on-green", str(prompt))
        out = self.watch("drop", "cut", at=T0 + 600, env={"CLAUDECODE": ""})
        self.assertEqual((out.stdout, out.stderr), ("dropped cut\ndiscarded st-rerun\n", ""))
        self.assertEqual(self.story().split("\n## ")[-1].splitlines()[1:], [
            f"Watch: dropped {self.clock(T0 + 600)} · sha {self.pushed[:7]} · 0 min", "Next: none", "DONE - nothing new",
            "FOR ME - nothing new", "OPEN - no longer watched: cut; its start st-rerun discarded",
            "LEFT - see the close that registered this watch", f"> discarded st-rerun · {self.stamp(T0 + 600)} · by you: its watch cut dropped"])
        self.assertEqual(sorted(p.name for p in waiting.iterdir()), ["other-s2.json"], "its record goes, another story's stays")
        self.assertEqual(self.ops(), ["add", "done"])
        self.session()
        self.add("--check", "exit 2", "--name", "cut", "--at", self.stamp(self.AT), "--on-green", str(prompt))
        self.watch("drop", "cut#2", at=T0 + 660)
        self.assertTrue(self.story().endswith(f"> discarded st-rerun · {self.stamp(T0 + 660)} · by st-s1: its watch cut#2 dropped\n"),
                        "a session that drops it is named")

    def test_a_watch_added_again_takes_over_what_its_red_left_you(self):
        prompt, code = self.rerun(), self.tmp / "code"
        check = f'read c m < {code}; echo "$m"; exit $c'
        code.write_text("1 not yet")
        name = self.add("--check", check, "--name", "cut", "--on-green", str(prompt))
        self.poll(T0 + 60)
        self.assertEqual((bare(self.section(name))[2], [e["name"] for e in self.waiting()]), ("Next: pending st-rerun", ["st-rerun"]))
        code.write_text("2 not yet")
        out = self.watch("add", "--story", "st", "--check", check, "--name", "cut", "--on-green", str(prompt), at=T0 + 600)
        self.assertEqual((out.stdout, out.stderr), (
            f"watching cut#2 · sha {self.pushed[:7]} · until green · deadline {self.stamp(T0 + 600 + self.WEEK)}\n"
            f"took over what cut left you at {self.clock(T0 + 60)} "
            "(check red: not yet): the start of st-rerun and its FOR ME steps are the watch's again\n", ""))
        self.assertEqual(self.story().split("\n## ")[-1].splitlines(), [
            f"cut (re-armed as cut#2) · {self.stamp(T0 + 600)}", f"Watch: re-armed as cut#2 {self.clock(T0 + 600)} · sha {self.pushed[:7]}",
            "Next: watching cut#2", f"DONE - cut#2 watches again and starts st-rerun on green: what cut left you at "
            f"{self.clock(T0 + 60)} (check red: not yet) is the watch's again", "FOR ME - nothing new", "OPEN - nothing",
            "LEFT - see the close that registered this watch"])
        path, hand = self.claude / "stories" / "st.md", self.handoff()
        self.assertEqual((self.waiting(), hand.left_pending(path), hand.story_steps("st", hand.story_read(path.read_bytes()))),
                         ([], [], []), "no start left and no step: the watch makes the start on green")
        before = self.story()
        self.assertEqual(self.add("--check", check, "--name", "cut", "--on-green", str(prompt), at=T0 + 660), "cut#2")
        self.assertEqual(self.story(), before, "added again while it waits: nothing more to take over")
        code.write_text("1 gone")
        self.poll(T0 + 720)
        self.assertEqual(bare(self.section("cut#2"))[2], "Next: pending st-rerun")
        self.assertEqual(hand.left_pending(path), ["st-rerun"], "the red of the watch added again is the user's again")
        out = self.watch("add", "--story", "st", "--check", check, "--name", "cut", "--on-green", str(prompt), at=T0 + 780)
        self.assertEqual(out.stdout.splitlines()[1], f"took over what cut#2 left you at {self.clock(T0 + 720)} (check red: gone): "
                         "the start of st-rerun and its FOR ME steps are the watch's again")
        self.assertTrue(self.story().split("\n## ")[-1].startswith(f"cut#2 (re-armed as cut#3) · {self.stamp(T0 + 780)}\n"))
        self.assertEqual((self.waiting(), hand.left_pending(path)), ([], []))

    def test_a_watch_added_again_leaves_what_it_does_not_take_over(self):
        prompt = self.rerun()
        self.add("--check", "exit 1", "--name", "cut", "--on-green", str(prompt))
        self.poll(T0 + 60)
        self.section("cut")
        out = self.watch("add", "--story", "st", "--check", "exit 2", "--name", "cut", at=T0 + 120)
        self.assertEqual(out.stdout, f"watching cut#2 · sha {self.pushed[:7]} · until green · deadline {self.stamp(T0 + 120 + self.WEEK)}\n",
                         "it makes no start: the start stays yours")
        other = self.tmp / "other.md"
        other.write_text("Today: another.\n")
        out = self.watch("add", "--story", "st", "--check", "exit 2", "--name", "pin", "--on-green", str(other), at=T0 + 180)
        self.assertEqual(out.stdout, f"watching pin · sha {self.pushed[:7]} · until green · deadline {self.stamp(T0 + 180 + self.WEEK)}\n",
                         "another name and another prompt")
        self.assertNotIn("(re-armed as", self.story())
        self.assertEqual([e["name"] for e in self.waiting()], ["st-rerun"])
        # the same prompt under another name takes it over, and so does a request's watch added again after its report
        out = self.watch("add", "--story", "st", "--check", "exit 2", "--name", "cut-again", "--on-green", str(prompt), at=T0 + 240)
        self.assertEqual(out.stdout.splitlines()[1:], ["took over what cut left you at "
                                                       f"{self.clock(T0 + 60)} (check red): the start of st-rerun and its FOR ME "
                                                       "steps are the watch's again"])
        self.assertTrue(self.story().split("\n## ")[-1].startswith("cut (re-armed as cut-again) · "))
        self.add("--mr", MR)
        self.poll(T0 + 16 * 60, self.mr(), name="repo!12")
        self.section()
        out = self.watch("add", "--story", "st", "--mr", MR, at=T0 + 20 * 60)
        self.assertEqual(out.stdout.splitlines()[1:], [f"took over what repo!12 left you at {self.clock(T0 + 16 * 60)} (no pipeline "
                                                       f"for {self.pushed[:7]} after 15 min): its FOR ME steps are the watch's again"])
        self.assertEqual(self.story().split("\n## ")[-1].splitlines()[:3], [
            f"repo!12 (re-armed as repo!12#2) · {self.stamp(T0 + 20 * 60)}",
            f"Watch: re-armed as repo!12#2 {self.clock(T0 + 20 * 60)} · sha {self.pushed[:7]}", "Next: watching repo!12#2"])

    def test_a_request_added_again_takes_over_a_step_of_an_older_version_only_with_the_flags_it_names_and_before_its_merge(self):
        """A step of 0.47.0 or older says how to add its watch again (`to watch it again: …`): a bare add would lose
        the flags that line names. No step says so any more, and a request's end like this one is slept on."""
        was = f"no pipeline for {self.pushed[:7]} after 15 min"
        for d in ("stories", "capacity"):
            (self.claude / d).mkdir(exist_ok=True)
        (self.claude / "stories" / "st.md").write_text(
            f"# st\n\n## repo!12 · {self.stamp(T0 + 16 * 60)}\nWatch: {was} {self.clock(T0 + 16 * 60)} · sha {self.pushed[:7]} · 16 min · {MR}\n"
            f"Next: none\nDONE - nothing new\nFOR ME - 1. Look at repo!12: {was}.\n   What happened: {was} at {self.clock(T0 + 16 * 60)}.\n"
            f"   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at {MR}; to watch it again: "
            f"`flowkit-watch add --story st --mr {MR} --name 'repo!12' --tree {self.repo} --ready`\n   What to expect: this watch has "
            "ended and writes nothing more; armed again, it writes its own section when that pipeline ends.\n"
            f"OPEN - {was}\nLEFT - nothing left\n")
        with (self.claude / "capacity" / "log.jsonl").open("a") as f:
            f.write(json.dumps({"t": T0 + 16 * 60, "event": "watch", "op": "done", "name": "repo!12", "story": "st", "end": "report"}) + "\n")
        out = self.watch("add", "--story", "st", "--mr", MR, at=T0 + 20 * 60)
        self.assertEqual(out.stdout, f"watching repo!12#2 · sha {self.pushed[:7]} · until green\n", "a bare add would lose --ready")
        out = self.watch("add", "--story", "st", "--mr", MR, "--ready", at=T0 + 21 * 60)
        self.assertEqual(out.stdout.splitlines()[1:], [f"took over what repo!12 left you at {self.clock(T0 + 16 * 60)} (no pipeline "
                                                       f"for {self.pushed[:7]} after 15 min): its FOR ME steps are the watch's again"])
        # what a request's target branch does after the merge is reported, never fixed: no watch takes it over
        url = "https://gitlab.com/g/p/-/merge_requests/3"
        with (self.claude / "stories" / "st.md").open("a") as f:
            f.write(f"\n## lib!3 · {self.stamp(T0)}\nWatch: merged; main pipeline red {self.clock(T0)} · sha {self.pushed[:7]} · 5 min · "
                    f"{url}\nNext: none\nDONE - nothing new\nFOR ME - 1. merged; main pipeline red: {url}\nOPEN - nothing\nLEFT - nothing left\n")
        with (self.claude / "capacity" / "log.jsonl").open("a") as f:
            f.write(json.dumps({"t": T0, "event": "watch", "op": "done", "name": "lib!3", "story": "st", "end": "report"}) + "\n")
        out = self.watch("add", "--story", "st", "--mr", url, "--name", "lib!3", at=T0 + 22 * 60)
        self.assertEqual(out.stdout, f"watching lib!3#2 · sha {self.pushed[:7]} · until green\n")


WATCH_LINES = PLUGIN / "tests" / "fixtures" / "watch-lines.json"


class Dated(Launches):
    """Decision 204: a check that waits until the date it is given, in place of six hours: asked every minute for six
    hours, then every tenth minute, with no step for the user before that date unless the check itself breaks."""
    DAY = 86400

    def status(self):
        return {w["name"]: w for w in json.loads((self.claude / "capacity" / "status.json").read_text())["watches"]}

    def test_a_command_that_exits_2_for_a_wrong_call_shows_what_it_said(self):
        self.add("--check", "echo 'usage: poll [--for TAG]' >&2; exit 2", "--name", "pkg")
        self.poll(T0 + 60, name="pkg")
        self.assertEqual((self.arm("pkg")["state"], self.arm("pkg")["answer"]), ("pending", "usage: poll [--for TAG]"),
                         "seven days is long to wait behind a bare `pending`")

    def test_a_wait_over_days_ends_at_its_date_and_asks_less_often_after_six_hours(self):
        until = T0 + 10 * self.DAY
        out = self.watch("add", "--story", "st", "--check", "echo not yet; exit 2", "--name", "pkg", "--deadline",
                         self.stamp(until), at=T0)
        self.assertEqual((out.stdout, out.stderr),
                         (f"watching pkg · sha {self.pushed[:7]} · until green · deadline {self.stamp(until)}\n", ""))
        self.assertEqual((self.arm("pkg")["deadline"], self.status()["pkg"]["deadline"]), (until, until),
                         "the arm and status.json, which the board's export carries")
        self.assertIn(f" · deadline {self.stamp(until)}", self.watch("list").stdout)
        self.assertEqual(json.loads(self.watch("list", "--json").stdout)[0]["deadline"], until)
        watch = self.module()
        for t, every in [(T0, 1), (T0 + 6 * 3600, 1), (T0 + 6 * 3600 + 1, 10), (T0 + 5 * self.DAY, 10)]:
            self.poll(t, name="pkg")
            arm = self.arm("pkg")
            self.assertEqual((watch.pace(arm, t), arm["targeted"], arm["answer"]), (every, t, "not yet"),
                             "each ask moves its last move: a poller of 0.45.0 never finds it six hours old")
        self.assertEqual(self.story(), "", "no step for the user before its date")
        self.assertEqual(watch.pace({**arm, "kind": "gitlab-ref", "deadline": None, "targeted": T0}, T0 + 5 * self.DAY), 1,
                         "an arm with no deadline, which a check no longer is: every minute")
        self.poll(until - 1, name="pkg")
        self.assertEqual(self.story(), "")
        self.poll(until, name="pkg")
        said = self.story()
        self.assertIn(f"\nWatch: no result by {self.stamp(until)} (last answer: not yet) {self.clock(until)} · sha {self.pushed[:7]} "
                      f"· {round((until - T0) / 60)} min\n", said)
        self.assertIn(f"\nFOR ME - Look at pkg: no result by {self.stamp(until)}.\n", said)
        self.assertEqual(self.ops("pkg"), ["add", "deadline", "done"])
        self.assertEqual(self.events("pkg")[1]["what"], f"no result by {self.stamp(until)} (last answer: not yet)")

    def test_a_check_with_no_date_waits_seven_days_asked_less_often_after_six_hours(self):
        until = T0 + 7 * self.DAY
        out = self.watch("add", "--story", "st", "--check", "echo not yet; exit 2", "--name", "pkg", at=T0)
        self.assertEqual((out.stdout, out.stderr),
                         (f"watching pkg · sha {self.pushed[:7]} · until green · deadline {self.stamp(until)}\n", ""))
        arm = self.arm("pkg")
        self.assertEqual((arm["deadline"], arm["deadline_default"], self.status()["pkg"]["deadline"]), (until, True, until),
                         "a real deadline on the arm: status.json, the board's export and `list` follow by themselves")
        self.assertIn(f" · deadline {self.stamp(until)}", self.watch("list").stdout)
        watch = self.module()
        for t, every in [(T0, 1), (T0 + 6 * 3600, 1), (T0 + 6 * 3600 + 1, 10), (T0 + 5 * self.DAY, 10)]:
            self.poll(t, name="pkg")
            arm = self.arm("pkg")
            self.assertEqual((watch.pace(arm, t), arm["answer"]), (every, "not yet"))
        self.poll(until - 1, name="pkg")
        self.assertEqual(self.story(), "", "asked past its six hours, and no step for the user before day 7")
        self.poll(until, name="pkg")
        said = self.story()
        self.assertIn(f"\nWatch: no result by {self.stamp(until)} (last answer: not yet) {self.clock(until)} · sha {self.pushed[:7]} "
                      "· 10080 min\n", said)
        self.assertIn(f"\nFOR ME - Look at pkg: no result by {self.stamp(until)}.\n", said)
        self.assertEqual(self.ops("pkg"), ["add", "deadline", "done"])

    def test_an_arm_of_an_older_version_gets_its_seven_days_at_its_first_ask(self):
        prompt = self.tmp / "p.md"
        prompt.write_text("Today: x\n")
        self.add("--check", "echo not yet; exit 2", "--name", "old", "--on-green", str(prompt))
        self.add("--check", "exit 2", "--name", "timed", "--at", self.stamp(T0 + 2 * self.DAY))
        for name in ("old", "timed"):  # as 0.47.0 wrote them: no date, no mark, the prompt where it was given
            arm = {k: v for k, v in self.arm(name).items() if k not in ("deadline_default", "asleep")}
            (self.dir / f"{name}.json").write_text(json.dumps({**arm, "deadline": None,
                                                               "on_green": {**arm["on_green"], "prompt": arm["on_green"]["prompt"] and str(prompt)}}))
        t = T0 + 7 * 3600
        self.poll(t)
        old, timed = self.arm("old"), self.arm("timed")
        self.assertEqual((old["deadline"], old["deadline_default"], old["answer"], self.story()), (t + 7 * self.DAY, True, "not yet", ""),
                         "its seven days count from its first ask by this version: no end at its six hours")
        copy = Path(old["on_green"]["prompt"])
        self.assertEqual((copy.parent, copy.read_text()), (self.claude / "spawned", "Today: x\n"), "its prompt gets a copy in the store")
        self.assertEqual((timed["deadline"], timed["state"], self.status()["old"]["deadline"]),
                         (T0 + 9 * self.DAY, "waiting-at", t + 7 * self.DAY), "one that still sleeps: seven days from its --at")
        self.poll(t + 7 * self.DAY, name="old")
        self.assertIn(f"\nFOR ME - Decide whether p still starts: no result by {self.stamp(t + 7 * self.DAY)}.\n", self.story())

    def test_seven_days_count_anew_when_a_check_is_added_again_and_a_prompt_outside_the_store_gets_a_copy_there(self):
        prompt = self.tmp / "p.md"
        prompt.write_text("Today: x\n")
        self.add("--check", "exit 2", "--name", "pkg", "--on-green", str(prompt))
        arm = self.arm("pkg")
        copy = Path(arm["on_green"]["prompt"])
        self.assertEqual((arm["deadline"], copy.parent, copy.name, copy.read_text(), arm["on_green"]["name"]),
                         (T0 + 7 * self.DAY, self.claude / "spawned", f"p-{self.stamp(T0, '%Y%m%d-%H%M%S')}.md", "Today: x\n", "p"),
                         "its seven days alone refuse no prompt: the store gets a copy, as at a launch")
        self.add("--check", "exit 2", "--name", "pkg", "--says", "the SDK is published", at=T0 + 600)
        arm = self.arm("pkg")
        self.assertEqual((arm["deadline"], arm["on_green"]["prompt"], arm["rev"]), (T0 + 600 + 7 * self.DAY, str(copy), 2),
                         "added again in place: its seven days count from this add")
        self.add("--check", "exit 2", "--name", "pkg", "--at", self.stamp(T0 + 9 * self.DAY), at=T0 + 660)
        arm = self.arm("pkg")
        self.assertEqual((arm["state"], arm["deadline"]), ("waiting-at", T0 + 16 * self.DAY),
                         "a later --at moves them: no date was given that could refuse it")
        self.add("--check", "exit 2", "--name", "pkg", "--deadline", self.stamp(T0 + 3 * self.DAY), at=T0 + 720)
        self.add("--check", "exit 2", "--name", "pkg", at=T0 + 780)
        arm = self.arm("pkg")
        self.assertEqual((arm["deadline"], arm["deadline_default"]), (T0 + 3 * self.DAY, False), "a date that was given is kept")

    def test_a_dated_wait_keeps_no_computer_awake_after_its_six_hours(self):
        self.add("--check", "exit 2", "--name", "pkg", "--deadline", self.stamp(T0 + 3 * self.DAY))
        self.add("--check", "exit 2", "--name", "plain")  # with no date given: its seven days
        self.poll(T0 + 7 * 3600)
        beat = self.dir / "poller.pid"
        beat.unlink()
        proc = subprocess.Popen([sys.executable, str(self.script), "run"], cwd=self.tmp,
                                env={**self.env, "FLOWKIT_WATCH_POLL": "0.2", "FLOWKIT_WATCH_NOW": str(T0 + 7 * 3600)})
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        self.until(beat.exists, "the poller")
        for _ in range(3):
            last = beat.stat().st_mtime
            self.until(lambda: beat.stat().st_mtime > last, "its next beat")
        self.assertFalse((self.tmp / "caffeinate.calls").exists(), "asked every tenth minute: nothing kept awake")

    def test_a_check_that_breaks_before_its_date_is_reported(self):
        self.add("--check", "echo no network >&2; exit 3", "--name", "pkg", "--deadline", self.stamp(T0 + 10 * self.DAY))
        for n in range(16):
            self.poll(T0 + n * 60, name="pkg")
        self.assertEqual((self.arm("pkg")["errors"], self.story()), (16, ""), "fifteen failed asks are no outage yet")
        self.poll(T0 + 6 * 3600 + 60, name="pkg")
        self.assertIn("\nFOR ME - Look at pkg: watch broken: no network.\n", self.story(),
                      "failed asks for six hours: the check is broken, long before its date")
        check = "gti ls-remote; exit $?"
        self.add("--check", check, "--name", "cut", "--deadline", self.stamp(T0 + 10 * self.DAY), at=T0 + 7 * 3600)
        for n in range(15):
            self.poll(T0 + 7 * 3600 + n * 60, name="cut")
        said = subprocess.run(["sh", "-c", check], capture_output=True, text=True).stderr.strip().splitlines()[-1]
        self.assertIn(f"\nFOR ME - Look at cut: watch broken: {said}.\n", self.story().split("\n## ")[-1],
                      "a check the shell cannot run: after 15 asks, as today")
        self.add("--check", "exit 3", "--name", "late", "--deadline", self.stamp(T0 + 8 * 3600 + 120), at=T0 + 8 * 3600)
        self.poll(T0 + 8 * 3600 + 60, name="late")
        self.poll(T0 + 8 * 3600 + 120, name="late")
        self.assertIn(f"\nWatch: no result by {self.stamp(T0 + 8 * 3600 + 120)} (last answer: error: the check exited 3) ",
                      self.story().split("\n## ")[-1], "its date passed while its asks failed")

    def test_what_add_refuses_of_a_deadline_and_what_an_add_again_keeps(self):
        prompt = self.tmp / "p.md"
        prompt.write_text("Today: x\n")
        for args, why in [(("--mr", MR, "--deadline", self.stamp(T0 + self.DAY)), "--deadline is a --check watch's"),
                          (("--ref", "main", "--deadline", self.stamp(T0 + self.DAY)), "--deadline is a --check watch's"),
                          (("--check", "exit 2", "--name", "x", "--deadline", "next Friday"), "--deadline takes a local date"),
                          (("--check", "exit 2", "--name", "x", "--deadline", self.stamp(T0 - 60)), "is not after now"),
                          (("--check", "exit 2", "--name", "x", "--deadline", self.stamp(T0 + 31 * self.DAY)),
                           "--deadline is at most 30 days ahead"),
                          (("--check", "exit 2", "--name", "x", "--at", self.stamp(T0 + 2 * self.DAY), "--deadline",
                            self.stamp(T0 + self.DAY)), "is not after its --at"),
                          (("--check", "exit 2", "--name", "x", "--deadline", self.stamp(T0 + self.DAY), "--on-green", str(prompt)),
                           "its --on-green prompt is one the store keeps until then")]:  # a date that was given: maybe 30 days
            out = self.watch("add", "--story", "st", *args, at=T0)
            self.assertEqual((out.returncode, out.stdout), (1, ""), args)
            self.assertIn(why, out.stderr)
        self.assertEqual(list(self.dir.glob("*.json")), [])
        day = time.strftime("%Y-%m-%d", time.localtime(T0 + 2 * self.DAY))
        self.add("--check", "exit 2", "--name", "pkg", "--deadline", day)
        until = time.mktime(time.strptime(f"{day} 23:59", "%Y-%m-%d %H:%M"))
        self.assertEqual(self.arm("pkg")["deadline"], until, "a date alone is the end of that day")
        self.add("--check", "exit 2", "--name", "pkg", "--says", "the SDK is published", at=T0 + 600)
        arm = self.arm("pkg")
        self.assertEqual((arm["deadline"], arm["says"], arm["armed"]), (until, "the SDK is published", T0 + 600),
                         "added again with none: it keeps its date")
        out = self.watch("add", "--story", "st", "--check", "exit 2", "--name", "pkg", "--at", self.stamp(until + 60), at=T0 + 660)
        self.assertEqual(out.returncode, 1)
        self.assertIn("give --deadline anew, or drop the watch first", out.stderr)
        self.add("--check", "exit 2", "--name", "pkg", "--deadline", self.stamp(T0 + 5 * self.DAY), at=T0 + 720)
        self.assertEqual(self.arm("pkg")["deadline"], time.mktime(time.strptime(self.stamp(T0 + 5 * self.DAY), "%Y-%m-%d %H:%M")),
                         "a date given anew replaces it")
        self.assertEqual(self.ops("pkg"), ["add", "arm", "arm"])


class Forge(Watch):
    """Decision 127: the poller asks the forge about each request an open FOR ME step writes out by URL
    and no open watch looks at, and keeps what it hears, or why it could not ask, in requests.json."""

    def steps(self, *texts, story="fs"):
        path = self.claude / "stories" / f"{story}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        items = "".join(f"{n}. {text}\n" for n, text in enumerate(texts, 1))
        path.write_text(f"# {story}\n\n## {story}-s1 · 2026-12-07 09:00\nNext: none\n\nFOR ME\n{items}\n")

    def asked(self, at, env=None):
        out = self.watch("requests", at=at, env=env)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        return out.stdout

    def file(self):
        return json.loads((self.claude / "flowkit" / "requests.json").read_text())

    def asks(self):
        return [call.partition("|")[2] for call in self.calls()]

    @staticmethod
    def api(n, project="g%2Fp"):
        return f"api --hostname gitlab.com projects/{project}/merge_requests/{n}"

    def test_a_merged_a_closed_and_an_open_request_are_each_asked_again_as_it_needs(self):
        mr = MR[:-2]
        self.steps(f"Merge {MR} once green.", f"Review {mr}13 and {mr}14/diffs.", "Merge !15 by hand: no URL, never asked.")
        self.says({"state": "merged"}, {"state": "closed"}, {"state": "opened"})
        self.assertEqual(self.asked(T0), f"merged · {MR}\nclosed · {mr}13\nopen · {mr}14\n")
        self.assertEqual(self.calls(), [f"{self.tmp}|{self.api(n)}" for n in (12, 13, 14)], "from the home folder, each once")
        glab = str(self.tmp / "bin" / "glab")
        self.assertEqual(self.file()["requests"], {
            MR: {"state": "merged", "answered": T0, "asked": T0, "error": None, "tool": glab, "tries": 0},
            f"{mr}13": {"state": "closed", "answered": T0, "asked": T0, "error": None, "tool": glab, "tries": 1},
            f"{mr}14": {"state": "open", "answered": T0, "asked": T0, "error": None, "tool": glab, "tries": 0}})
        self.assertEqual(self.file()["tools"], {"glab@gitlab.com": glab})
        self.says({"state": "closed"}, {"state": "opened"})
        written = (self.claude / "flowkit" / "requests.json").stat().st_mtime_ns
        self.asked(T0 + 599)
        self.assertEqual(len(self.calls()), 3, "nothing is due within ten minutes")
        self.assertEqual((self.claude / "flowkit" / "requests.json").stat().st_mtime_ns, written, "and nothing is written")
        self.asked(T0 + 600)
        self.assertEqual(self.asks()[3:], [self.api(13), self.api(14)], "a merged request is never asked again")
        self.says({"state": "opened"})
        self.asked(T0 + 1200)
        self.assertEqual(self.asks()[5:], [self.api(14)], "the open one every ten minutes; one closed twice in a row waits twenty")
        self.says({"state": "closed"}, {"state": "opened"})
        self.asked(T0 + 1800)
        self.assertEqual(self.asks()[6:], [self.api(13), self.api(14)], "the one asked longest ago first")

    def test_a_test_line_s_request_is_asked_and_a_merged_one_ends_the_line_unless_its_gate_waits_past_the_merge(self):
        """Decision 152: a full link, or a bare `!21` the story's sections name once, is asked about; a merged one
        sets its line `merged`, but where the gate waits past the merge; a merged or dropped line is not asked."""
        mr = MR[:-2]
        self.steps(f"Look at {mr}21 when you can.")
        queue = self.claude / "stories" / "fs.tests.md"
        queue.write_text(f"fs-s2 login · {MR} · sim · ready to test\n"
                         "fs-s3 cart · !21 · sim · testing\n"
                         f"fs-s4 menu · {mr}22 · sim · ready ·  · Gate: your look (QA on develop after the release)\n"
                         f"fs-s5 old · {mr}23 · sim · merged\n"
                         "fs-s6 maps · !24 · sim · ready\n")
        self.says({"state": "opened"}, {"state": "merged"}, {"state": "merged"})
        self.assertEqual(self.asked(T0), f"open · {mr}21\nmerged · {MR}\nmerged · {mr}22\n")
        self.assertEqual(self.asks(), [self.api(21), self.api(12), self.api(22)], "the step's first, then the lines', each once")
        self.assertEqual([line.split(" · ")[3] for line in queue.read_text().splitlines()],
                         ["merged", "testing", "ready", "merged", "ready"], "a look after the release stays")
        events = [json.loads(line) for line in (self.claude / "capacity" / "log.jsonl").read_text().splitlines()]
        self.assertEqual([(e["item"], e["before"], e["state"]) for e in events if e["event"] == "test"],
                         [("fs-s2 login", "ready to test", "merged")])
        self.says({"state": "merged"})
        self.asked(T0 + 600)
        self.assertEqual(self.asks()[3:], [self.api(21)], "a merged request is never asked again, and a merged line not at all")
        self.assertEqual(queue.read_text().splitlines()[1].split(" · ")[3], "merged", "a bare !21 the story names is its request")

    def test_a_story_s_links_are_read_once_for_all_its_bare_lines(self):
        mr = MR[:-2]
        self.steps(f"Look at {mr}21 when you can.")
        (self.claude / "stories" / "fs.tests.md").write_text("fs-s2 a · !21 · sim · ready\nfs-s3 b · !21 · sim · testing\n"
                                                             "fs-s4 c · !24 · sim · ready\n")
        spec = importlib.util.spec_from_file_location("flowkit_watch_links", WATCH)
        watch = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude), "HOME": str(self.tmp)}):
            spec.loader.exec_module(watch)
            with mock.patch.object(watch, "forge_links", wraps=watch.forge_links) as read:
                self.assertEqual([url for _, _, url in watch.forge_lines()], [f"{mr}21", f"{mr}21", None])
        self.assertEqual(read.call_count, 1, "the story's file is read once for its three lines")

    def test_a_final_report_asked_early_is_a_section_whose_links_count(self):
        """As the board's parseStory: either heading of a final report asked early is a section, another heading with
        words after its time is none."""
        mr = MR[:-2]
        story = self.claude / "stories" / "fs.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        spec = importlib.util.spec_from_file_location("flowkit_watch_early", WATCH)
        watch = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude), "HOME": str(self.tmp)}):
            spec.loader.exec_module(watch)
            for heading in ("## Final report · 2026-12-07 12:00 (asked early)", "## Final report (asked early) · 2026-12-07 12:00"):
                story.write_text(f"# fs\n\n## fs-s1 · 2026-12-07 09:00\nNext: none\n\n{heading}\nMR: {mr}21\n\n"
                                 f"## fs-s2 · 2026-12-07 13:00 (asked early)\nMR: {mr}22\n")
                self.assertEqual(watch.forge_links("fs"), [f"{mr}21"], heading)

    def test_a_request_a_step_names_without_its_url_is_asked_as_the_board_resolves_it(self):
        """FB6-1: `PR 28` with no URL is the one pull request of that number among its story's links, and `app!31` the
        request the watch of that name looked at: each is asked, and what the forge said reaches the board."""
        mr, pr = MR[:-2], "https://github.com/o/app/pull/28"
        path = self.claude / "stories" / "fs.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# fs\n\n## fs-s1 · 2026-12-07 09:00\nNext: watching app!31\n\nOpened {pr} and {mr}29.\n\n"
                        f"## app!31 · 2026-12-07 10:00\nWatch: pipeline green 10:00 · sha abc1234 · 5 min · {mr}31\nNext: none\n\n"
                        "## fs-s2 · 2026-12-07 11:00\nNext: none\n\nFOR ME\n1. Merge PR 28 once it is green.\n2. Merge app!31.\n"
                        "3. Merge PR 29: its number is an MR's, no PR's.\n4. Merge !30: no link of that number.\n")
        self.stub("gh", GLAB.format(dir=self.answers))
        self.says({"state": "closed", "merged": True, "merged_at": "2026-12-07T12:00:00Z"}, {"state": "opened"})
        self.assertEqual(self.asked(T0), f"merged · {pr}\nopen · {mr}31\n")
        self.assertEqual(self.asks(), ["api --hostname github.com repos/o/app/pulls/28", self.api(31)])
        self.assertEqual((self.file()["requests"][pr]["state"], self.file()["requests"][pr]["tool"]), ("merged", str(self.tmp / "bin" / "gh")))
        board = PLUGIN.parent / "board" / "bin" / "flowkit-board"
        out = subprocess.run([str(board), "snapshot", "--agents", "-"], input="[]", capture_output=True, text=True, env=self.env)
        if out.returncode == 127:
            self.skipTest("the board needs bun, or Node 22.18 or newer")
        (story,) = [s for s in json.loads(out.stdout)["stories"] if s["story"] == "fs"]
        self.assertEqual([[(r["ref"], r["url"], r["state"]) for r in step["requests"]] for step in story["steps"]],
                         [[("PR 28", pr, "merged")], [("app!31", f"{mr}31", "open")], [("PR 29", None, "unknown")], [("!30", None, "unknown")]])

    def test_a_request_an_open_watch_looks_at_or_a_ticked_step_names_is_not_asked(self):
        mr = MR[:-2]
        self.add()
        self.steps(f"Merge {MR}.", f"Merge {mr}16.", f"Merge {mr}17.")
        (self.claude / "flowkit" / "board-ticks.json").write_text(json.dumps(
            {"version": 1, "ticks": {f"fs|fs-s1|merge {mr}17.": True}}))
        self.says({"state": "opened"})
        self.assertEqual(self.asked(T0), f"not asked yet · {MR}\nopen · {mr}16\n")
        self.assertEqual(self.asks(), [self.api(16)])

    def test_a_request_that_after_set_a_step_to_wait_for_is_asked_while_the_step_is_open(self):
        """`flowkit-board after` writes what a step waits for into the ticks' file: nothing else names that request."""
        mr = MR[:-2]
        self.steps("Order the signs.", "Paint the door.", "Sweep.")
        ids = [subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(PLUGIN / 'scripts')!r}); import handoff; "
                               f"print(handoff.step_id('fs', {line!r}))"], capture_output=True, text=True, env=self.env).stdout.strip()
               for line in ("Order the signs.", "Paint the door.", "Sweep.")]
        entry = lambda *what, at=9: {"story": "fs", "what": list(what), "at": at, "by": None}
        (self.claude / "flowkit" / "board-ticks.json").write_text(json.dumps(
            {"version": 1, "ticks": {"fs|fs-s1|paint the door.": True, "fs|fs-s0|sweep.": True}, "at": {"fs|fs-s0|sweep.": 10},
             "after": {ids[0]: entry(f"{mr}16", "the landlord's yes", f"fs#{ids[2]}"), ids[1]: entry(f"{mr}17"), ids[2]: entry(f"{mr}18"),
                       "0123456789": entry(f"{mr}19"), ids[0][::-1]: "no entry"}}))
        self.says({"state": "opened"})
        self.assertEqual(self.asked(T0), f"open · {mr}16\n", "not a ticked step's, nor one set for a to-do ticked since, nor one of no step")

    def test_a_final_reports_step_is_ticked_for_the_asks_as_the_board_ticks_it(self):
        """A step a final report copies from a close where it is ticked counts as ticked, and the report's own tick of
        a step a close asked again after it does not (handoff.py's report_ticks, the board's reportTicksOf)."""
        mr = MR[:-2]
        story = self.claude / "stories" / "fs.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        story.write_text(f"# fs\n\n## fs-s1 · 2026-12-07 09:00\nNext: none\n\nFOR ME\n1. Merge {mr}16.\n2. Merge {mr}17.\n\n"
                         f"## fs-s2 · 2026-12-07 11:00\nNext: none\n\nFOR ME\n1. Merge {mr}17.\n\n"
                         f"## Final report · 2026-12-07 12:00\nFOR ME\n1. Merge {mr}16.\n2. Merge {mr}17.\n")
        ten = time.mktime(time.strptime("2026-12-07 10:00", "%Y-%m-%d %H:%M")) * 1000
        (self.claude / "flowkit" / "board-ticks.json").write_text(json.dumps(
            {"version": 1, "ticks": {f"fs|fs-s1|merge {mr}16.": True, f"fs|Final report|merge {mr}17.": True},
             "at": {f"fs|fs-s1|merge {mr}16.": ten, f"fs|Final report|merge {mr}17.": ten}}))
        self.says({"state": "opened"})
        self.assertEqual(self.asked(T0), f"open · {mr}17\n")
        self.assertEqual(self.asks(), [self.api(17)])

    def test_a_forge_that_cannot_be_asked_is_said_never_open_and_asked_again_later_and_later(self):
        self.steps(f"Merge {MR}.")
        self.says({"state": "opened"}, "glab: 401 Unauthorized, token glpat-abcdefghijklmnop", last={"id": 5})
        self.asked(T0)
        glab = self.tmp / "bin" / "glab"
        self.assertEqual(self.asked(T0 + 600), f"could not ask: {glab}: glab: 401 Unauthorized, token [redacted] · {MR}\n")
        self.assertEqual(self.file()["requests"][MR], {"state": "open", "answered": T0, "asked": T0 + 600, "tool": str(glab),
                                                       "error": f"{glab}: glab: 401 Unauthorized, token [redacted]", "tries": 1},
                         "the last answer is kept beside it: the board reads it as unknown, never open")
        for at, calls in ((1199, 2), (1200, 3), (2399, 3), (2400, 4), (4799, 4), (4800, 5), (8399, 5), (8400, 6)):
            self.asked(T0 + at)
            self.assertEqual(len(self.calls()), calls, f"at +{at} s: ten minutes, doubling, at most an hour")
        self.assertEqual(self.file()["requests"][MR]["error"], f"{glab}: the answer names no state of a request",
                         "an answer with no state is a failure too")
        self.steps(f"Merge {MR}.", f"Merge {MR[:-2]}13.")
        self.says({"state": ["no", "word"]}, {"state": "opened"})  # the one never asked comes first
        said = self.asked(T0 + 8400 + 3600).splitlines()
        self.assertRegex(said[1], rf"^could not ask: {glab}: TypeError: .* · {MR[:-2]}13$", "an answer the reader trips over is that ask's failure")
        self.assertEqual(said[0], f"open · {MR}", "and the pass goes on to the next request")
        self.says({"state": "merged"})
        self.asked(T0 + 8400 + 2 * 3600)
        self.assertEqual({k: self.file()["requests"][MR][k] for k in ("state", "error", "tries")}, {"state": "merged", "error": None, "tries": 0})

    def test_a_forge_that_does_not_answer_is_cut_off_with_the_children_of_its_cli(self):
        self.steps(f"Merge {MR}.")
        self.stub("glab", f"#!/bin/sh\nsleep 30 &\necho $! > {self.tmp / 'child'}\nwait\n")
        began = time.monotonic()
        said = self.asked(T0, env={"FLOWKIT_FORGE_WAIT": "1"})
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual(said, f"could not ask: {self.tmp / 'bin' / 'glab'}: no answer in 1 s · {MR}\n")
        child = int((self.tmp / "child").read_text())

        def gone():
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return True
            return False
        self.until(gone, "the CLI's child, which held its pipes")

    def test_the_cli_is_the_conf_s_else_the_one_that_answered_on_that_host_else_the_path_s(self):
        self.steps(f"Merge {MR}.")
        good = self.tmp / "good" / "glab"
        good.parent.mkdir()
        good.write_text(GLAB.format(dir=self.answers))
        good.chmod(0o755)
        self.stub("glab", "#!/bin/sh\necho 'glab: 401 Unauthorized' >&2\nexit 1\n")
        self.assertIn(f"{self.tmp / 'bin' / 'glab'}: glab: 401 Unauthorized", self.asked(T0))
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text(f"glab = {good}\n")
        self.says({"state": "opened"})
        self.assertEqual(self.asked(T0 + 600), f"open · {MR}\n")
        self.assertEqual((self.file()["requests"][MR]["tool"], self.file()["tools"]), (str(good), {"glab@gitlab.com": str(good)}))
        conf.write_text(f"[{self.repo}]\nglab = {good}\n")
        self.says({"state": "merged"})
        out = self.watch("requests", at=T0 + 1200)
        self.assertEqual(out.stdout, f"merged · {MR}\n", "no conf: the one that last answered there, before the PATH's")
        self.assertEqual(out.stderr, "capacity.conf:2: glab belongs above the first [<repo path>] section\n")

    def test_a_host_a_step_names_is_asked_only_when_it_is_a_forge_s_own_or_the_conf_names_it(self):
        other = "https://gitlab.example/g/p/-/merge_requests/3"
        why = "gitlab.example is not asked: capacity.conf's forge_hosts does not name it"
        self.steps(f"Review {other}.")
        self.assertEqual(self.asked(T0), f"could not ask: {why} · {other}\n")
        self.assertEqual(self.calls(), [], "no CLI, and no token it carries, goes to a host that only a step's text names")
        self.assertEqual(self.file()["requests"][other],
                         {"asked": T0, "error": why, "tool": None, "tries": 1, "state": None, "answered": None})
        conf = self.tmp / "xdg" / "flowkit" / "capacity.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("forge_hosts = forge.example, Gitlab.Example\n")
        self.says({"state": "opened"})
        self.assertEqual(self.asked(T0 + 600), f"open · {other}\n")
        self.assertEqual(self.asks(), ["api --hostname gitlab.example projects/g%2Fp/merge_requests/3"])
        conf.write_text(f"[{self.repo}]\nforge_hosts = gitlab.example\n")
        out = self.watch("requests", at=T0 + 1200)
        self.assertEqual((out.stdout, out.stderr), (f"could not ask: {why} · {other}\n",
                                                    "capacity.conf:2: forge_hosts belongs above the first [<repo path>] section\n"))
        self.assertEqual(len(self.calls()), 1)

    def hand(self, text, ago=3600, hid="0000000a", story="fs"):
        """A hand-over `ago` seconds before T0 and its task's file, `text` under its `> handover` line."""
        with (self.claude / "flowkit" / "handovers.jsonl").open("a") as f:
            f.write(json.dumps({"id": hid, "at": int((T0 - ago) * 1000), "session": "c0", "name": "coord", "workspace": None,
                                "text": "work"}) + "\n")
        path = self.claude / "stories" / f"{story}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {story}\n\n> handover {hid} · {story}-s1 · 2026-12-07 08:00\n> launched {story}-s1 · 2026-12-07 08:00 · by you\n\n{text}")

    @staticmethod
    def closing(name, next_, links="", at="09:00"):
        return f"## {name} · 2026-12-07 {at}\nNext: {next_}\n\nMR: {links}\n\n"

    def test_a_request_only_a_hand_over_names_is_asked_at_a_step_s_pace_until_it_merged(self):
        """Decision 222: the links of its target's sections, a close with a title before its session's name and one under
        a later hand-over's line among them."""
        mr = MR[:-2]
        self.hand(self.closing("The export · fs-s1", "started fs-s2", MR) + "> handover 0000000b · into · 2026-12-07 10:00\n"
                  + self.closing("fs-s2", "none", f"{mr}13", "11:00"))
        self.says({"state": "opened"}, "glab: 502 Bad Gateway", last={"id": 5})
        self.assertEqual(self.asked(T0), f"open · {MR}\ncould not ask: {self.tmp / 'bin' / 'glab'}: glab: 502 Bad Gateway · {mr}13\n")
        self.assertEqual(self.asks(), [self.api(12), self.api(13)])
        self.says({"state": "merged"}, {"state": ["no", "word"]})
        self.asked(T0 + 599)
        self.assertEqual(len(self.calls()), 2, "nothing is due within ten minutes")
        self.asked(T0 + 600)
        self.assertEqual(self.asks()[2:], [self.api(12), self.api(13)], "an open one and a failed ask after ten minutes")
        self.asked(T0 + 1200)
        self.assertEqual(len(self.calls()), 4, "a second failure waits twenty minutes; a merged one is never asked again")
        self.says({"state": "opened"})
        self.asked(T0 + 1800)
        self.assertEqual(self.asks()[4:], [self.api(13)])
        self.assertEqual(self.file()["requests"][MR]["state"], "merged", "its answer stays for the board while the hand-over is listed")

    def test_a_hand_over_past_its_seven_days_one_done_and_one_answered_ask_for_nothing(self):
        mr, week = MR[:-2], 7 * 86400
        watched = lambda n, what: f"## app!{n} · 2026-12-07 10:00\nWatch: {what} 10:00 · sha abc1234 · 5 min · {mr}{n}\nNext: none\n\n"
        self.hand(self.closing("old-s1", "none", f"{mr}21"), ago=week + 60, hid="0000000c", story="old")
        self.hand(self.closing("done-s1", "watching app!22, app!23", f"{mr}22 {mr}23") + watched(22, "merged; main pipeline green")
                  + watched(23, "MR closed"), hid="0000000d", story="done")
        self.hand(self.closing("run-s1", "started run-s2", f"{mr}24") + watched(24, "MR closed"), hid="0000000e", story="run")
        with (self.claude / "flowkit" / "handovers.jsonl").open("a") as f:  # answered: no launch, so no line in any story
            f.write(json.dumps({"id": "0000000f", "at": int(T0 * 1000), "session": "c0", "name": "coord", "workspace": None, "text": MR}) + "\n")
        self.hand(self.closing("new-s1", "none", f"{mr}25"), ago=week - 3600, hid="00000010", story="new")
        self.says({"state": "closed"}, {"state": "closed"})
        self.assertEqual(self.asked(T0), f"closed · {mr}25\nclosed · {mr}24\n")
        self.assertEqual(self.asks(), [self.api(25), self.api(24)], "what a watch saw merged is asked for nobody, what it saw closed only "
                         "while its task still owes a close")
        self.asked(T0 + 600)
        self.assertEqual(self.asks()[2:], [self.api(24)], "a closed one of a hand-over that is done is asked no more")
        self.assertEqual((self.file()["requests"][f"{mr}25"]["state"], self.file()["rest"]), ("closed", [f"{mr}25"]), "and its answer is kept")
        self.assertEqual(self.asked(T0 + week), "", "seven days on, no hand-over is listed")

    def test_with_no_watch_open_the_poller_makes_one_pass_and_ends(self):
        (self.dir / "poller.pid").unlink()
        self.steps(f"Merge {MR}.")
        self.says({"state": "merged"})
        out = self.watch("run", at=T0)
        self.assertEqual((out.returncode, out.stdout), (0, ""))
        self.assertEqual(self.file()["requests"][MR]["state"], "merged")
        self.assertFalse((self.dir / "poller.pid").exists(), "it ends after the pass")

    def test_the_urls_a_step_writes_out_are_the_board_s_own_cases(self):
        spec = importlib.util.spec_from_file_location("flowkit_watch_forge", WATCH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cases = json.loads((PLUGIN / "tests" / "fixtures" / "request-urls.json").read_text(encoding="utf-8"))
        self.assertGreater(len(cases), 5)
        for case in cases:
            self.assertEqual(module.forge_urls(case["text"]), case["urls"], case["case"])


class Lines(Watch):
    """Every FOR ME line a watch's section can hold, and what the board reads in it: whether it stands
    whatever becomes of its request (an alarm), or a newer line about the request, or its merge, makes
    it old. The board's tests read the cases (their copy, tests/fixtures/watch-lines.ts); after a change
    of the words that is meant, FLOWKIT_RENEW_FIXTURES=1 writes the file anew: read its diff."""

    def sections(self):
        """([{case, site, section, alarm}], how many places of section() write a step, this run's words and the fixture's)."""
        self.env["TZ"] = "UTC"  # the add stamps its copy of the prompt, whose path a line holds
        prompt = self.tmp / "st-next.md"
        prompt.write_text("Repo: /r   Session: st-next   Story: st\nModel: opus   Effort: high\n\nPin it.\n")
        self.add("--mr", MR, "--until", "merged", "--on-green-run", "echo pin", "--on-green", str(prompt),
                 "--left", "nothing left")
        request = self.arm()
        self.add("--check", "exit 2", "--name", "cut", "--on-green", str(prompt), "--left", "nothing left")
        check = self.arm("cut")
        self.add("--check", "exit 2", "--name", "dated", "--deadline", self.stamp(T0 + 3 * 86400))
        dated = self.arm("dated")
        spec = importlib.util.spec_from_file_location("flowkit_watch_lines", WATCH)
        watch = importlib.util.module_from_spec(spec)
        self.addCleanup(time.tzset)
        # the fixture's clock is UTC, on any machine
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude), "HOME": str(self.tmp), "TZ": "UTC"}):
            time.tzset()
            spec.loader.exec_module(watch)

            def end(kind, what, arm=request, link="", **more):
                return {**arm, "state": "closing", "did": [], "next": "", "unstarted": "", "ready_error": "",
                        "outcome": {"kind": kind, "what": what, "at": T0 + 2700, "link": link}, **more}

            def slept(kind, what, link=""):  # an end before the merge that the watch sleeps on, under its next name
                arm = end(kind, what, link=link, heir="repo!12#2", next="watching repo!12#2")
                return {**arm, "outcome": {**arm["outcome"], "sleeps": [kind, what, request["sha"], 7]}}

            bare_request = {**request, "until": "green", "on_green": {"run": "", "prompt": "", "repo": "", "name": ""}}

            def green_runs(run, prompt=""):  # a request whose on-green is this command, and with `prompt` that session's start
                return {**request, "on_green": {**request["on_green"], "run": run, "prompt": prompt}}

            adds = f"flowkit-watch add --story st --mr {MR[:-2]}13"

            # (site: which for_me.append of section() writes it, case, arm, alarm)
            cases = [
                (1, "a Draft the watch could not lift", end("green", "pipeline green", did=["ready"],
                                                             ready_error="glab exited 1"), False),
                (2, "an on-green command that failed", end("green", "pipeline green", did=["run"],
                                                           ran={"exit": 1, "last": "no pin"}), True),
                (2, "an on-green command that adds a watch, failed", end("green", "pipeline green", did=["run"], arm=green_runs(adds),
                                                                         ran={"exit": 1, "last": "no upstream"}), True),
                (3, "a start the watch could not make", end(
                    "green", "pipeline green", did=["prompt"], unstarted="flowkit-spawn exit 6, the tree has uncommitted changes; its "
                    f"output: {self.dir / 'launched' / 'st-next.log'}"), True),
                (3, "a start whose prompt is gone", end("green", "pipeline green", did=["prompt"], arm=green_runs("", f"{prompt}.old"),
                                                        unstarted=f"its prompt {prompt}.old is gone"), True),
                (4, "a second red", slept("red", "red again after one fix: rspec", link=PIPELINE), False),
                (4, "a conflict", end("blocked", "merge blocked: conflict", heir="repo!12#2"), False),
                (4, "auto-merge off", end("blocked", "auto-merge is off", heir="repo!12#2"), False),
                (4, "auto-merge cancelled by a push", end("blocked", "auto-merge cancelled by a push", heir="repo!12#2"), False),
                (4, "the request closed", end("report", "MR closed", arm=bare_request), False),
                (4, "the request closed, its on-green command not run", end("report", "MR closed", arm=green_runs("echo pin")), True),
                (4, "the request closed, an on-green command that adds a watch not run",
                 end("report", "MR closed", arm=green_runs(adds)), True),
                (5, "the request closed, a session behind it", end("report", "MR closed"), True),
                (4, "no pipeline", slept("report", "no pipeline for abc1234 after 15 min"), False),
                (4, "a pipeline cancelled", slept("report", "pipeline canceled", link=PIPELINE), False),
                (4, "no result in time", slept("report", "no result in 6 h (last answer: running)"), False),
                (4, "the watch broken", end("report", "watch broken: glab: 401 Unauthorized", arm=bare_request), False),
                (5, "the watch broken, a session behind it", end("report", "watch broken: glab: 401 Unauthorized"), True),
                (4, "no merge in a week", slept("report", "not merged in 7 days (last answer: waiting for approval)"), False),
                (4, "a fix slice that did not start", slept("report", "pipeline red; no fix slice started: session x works there",
                                                            link=PIPELINE), True),
                (4, "seven days asleep", end("report", "asleep 7 days with no change: red again after one fix: rspec",
                                             arm=bare_request), True),
                (5, "a fix slice that closed with no watch, a session behind it", end(
                    "report", "st-fix-1 closed without arming the watch again", arm=green_runs("", str(prompt))), True),
                (4, "a red after the merge", end("report", "merged; main pipeline red", link=PIPELINE, phase="target",
                                                 arm=green_runs("echo pin")), True),
                (5, "a red after the merge, a session behind it", end("report", "merged; main pipeline red", link=PIPELINE,
                                                                      phase="target"), True),
                (5, "no result after the merge", end("report", "merged; no result in 6 h (last answer: running)",
                                                     phase="target"), True),
                (5, "a check's start left to you", end("report", "no result by 2027-01-22 08:00 (last answer: not yet)", arm=check), True),
                (4, "a check's date passed", end("report", "no result by 2027-01-15 08:00 (last answer: not yet)", arm=dated), True),
                (5, "a check's red", end("red", "check red: release 2.4 was deleted", arm=check), True),
            ]
            found = [{"case": case, "site": site, "section": watch.section(arm, T0 + 2760), "alarm": alarm} for site, case, arm, alarm in cases]
            return found, inspect.getsource(watch.section).count("for_me.append("), [
                (str(self.tmp), "/Users/me"), (request["sha"], "f" * 40), (request["sha"][:7], "f" * 7)]

    def test_every_line_a_watch_writes_is_a_case_of_the_fixture(self):
        found, sites, same = self.sections()
        for case in found:  # the paths and the commit are this run's: written as the docs write them
            for this, that in same:
                case["section"] = case["section"].replace(this, that)
        self.assertEqual({case["site"] for case in found}, set(range(1, sites + 1)), "a line of each kind section() writes")
        self.assertTrue(all("\nFOR ME - " in case["section"] for case in found), "one line each")
        if os.environ.get("FLOWKIT_RENEW_FIXTURES") == "1":
            WATCH_LINES.write_text(json.dumps(found, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(found, json.loads(WATCH_LINES.read_text(encoding="utf-8")))

    def test_every_section_goes_through_record_and_its_start_waits(self):
        """Decision 220: `handoff.py record` reads a watch's section as a close's, so no step of one hands the user a line
        that starts a session or adds a watch, and each end with a session behind it keeps that start behind one step."""
        hand, here = self.handoff(), {**self.env, "TZ": "UTC"}
        for n, case in enumerate(self.sections()[0]):
            with self.subTest(case["case"]):
                text, slug = case["section"], f"st-{n}"
                out = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "handoff.py"), "record", slug], input=text,
                                     capture_output=True, text=True, env=here)
                self.assertEqual((out.returncode, out.stderr), (0, ""), text)
                for step in hand.story_read(text.encode())["sections"][0]["forMe"]:
                    said = [hand.step_head(step), hand.step_part(step, "What to do"), hand.step_part(step, "What to expect")]
                    self.assertNotRegex("\n".join(said), r"claude -|flowkit-(?:spawn|watch)|flowkit-start (?!discard )")
                left = [(e["name"], e["step"]) for e in json.loads(subprocess.run(
                    [sys.executable, str(PLUGIN / "scripts" / "handoff.py"), "start", "waiting"], capture_output=True, text=True,
                    env=here, check=True).stdout)["waiting"] if e["story"] == slug]
                held = case["site"] in (3, 5) and "is gone" not in text
                self.assertEqual((["st-next"] if held else [], held), ([name for name, _ in left], "\n   Starts: st-next\n" in text))
                self.assertTrue(all(step.startswith(f"{slug}|") and "|decide whether st-next still starts: " in step for _, step in left), left)

    def test_a_line_keeps_one_full_stop_and_the_words_after_a_path(self):
        self.add("--mr", MR, "--until", "merged")
        request = self.arm()
        spec = importlib.util.spec_from_file_location("flowkit_watch_plain", WATCH)
        watch = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude), "HOME": str(self.tmp)}):
            spec.loader.exec_module(watch)
            heads = [watch.section({**request, "state": "closing", "did": [], "next": "", "unstarted": "", "ready_error": "",
                                    "outcome": {"kind": "report", "what": what, "at": T0 + 2700, "link": ""}}, T0 + 2760)
                     .split("\nFOR ME - ", 1)[1].split("\n", 1)[0]
                     for what in ("merge blocked: conflict.", "watch broken: glab: open /tmp/x/config.yml: permission denied")]
        self.assertEqual(heads, [f"Look at {request['base']}: merge blocked: conflict.",
                                 f"Look at {request['base']}: watch broken: glab: open: permission denied."])
