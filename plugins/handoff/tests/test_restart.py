"""Run with `python3 -m unittest discover plugins/handoff/tests`. restart.py in a config folder of the test's own, with a `tmux`,
a `ps` and a `claude` that answer from files: the session is a `sleep`, its command line and environment are made up, the clock
is the test's own, and what happens meanwhile happens while restart.py sleeps. No real session is ended or typed into."""
import contextlib
import fcntl
import hashlib
import heapq
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
SESSION_BIN = PLUGIN / "bin" / "flowkit-session"
SID, OTHER, BEAT = "0a1b2c3d-0000-4000-8000-000000000001", "0a1b2c3d-0000-4000-8000-000000000002", "0a1b2c3d-0000-4000-8000-000000000003"
T = 1796700000.0
YES = "; once the user says yes: the same command with --yes"
SNAPSHOT = "/Users/me/.claude/shell-snapshots/snapshot-zsh-1.sh"


def load():
    spec = importlib.util.spec_from_file_location("flowkit_restart", PLUGIN / "scripts" / "restart.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stamped(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def tool(t, which, tid, **given):
    return {"type": "assistant", "timestamp": stamped(t), "message": {"id": tid, "content": [{"type": "tool_use", "id": tid, "name": which, "input": given}]}}


def result(t, tid, **got):
    return {"type": "user", "timestamp": stamped(t), "toolUseResult": got, "message": {"content": [{"type": "tool_result", "tool_use_id": tid}]}}


class Clock:
    """restart.py's `time`: sleep() waits for nothing, and what is due by then happens."""

    def __init__(self, now):
        self.now, self.due, self.each = now, [], []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        while self.due and self.due[0][0] <= self.now:
            heapq.heappop(self.due)[2]()
        for look in list(self.each):
            look()

    def after(self, seconds, what):
        heapq.heappush(self.due, (self.now + seconds, len(self.due), what))


class World(unittest.TestCase):
    def setUp(self):
        self.tmp = tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.claude, self.repo = tmp / "claude", tmp / "re.po"
        for folder in (tmp / "bin", tmp / "xdg" / "flowkit", tmp / "home", self.repo, self.claude / "sessions", self.claude / "session-stats",
                       self.claude / "stories", self.claude / "flowkit" / "context"):
            folder.mkdir(parents=True)
        self.proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (self.proc.kill(), self.proc.wait()))
        self.pid = self.proc.pid
        for name, body in (("tmux", f'case "$1" in list-panes) cat {tmp}/panes;; display-message) cat {tmp}/shell;; capture-pane) cat {tmp}/screen;;\n'
                                    f'new-window) echo %9; echo "4343 %9 0" >> {tmp}/panes; echo 4343 > {tmp}/shell;; '
                                    f'set-option|has-session) ;; *) echo "$@" >> {tmp}/typed;; esac'),
                           ("ps", f'case "$2" in pgid=*) cat {tmp}/front;; *) cat {tmp}/ps;; esac'), ("claude", "echo '[]'")):
            (tmp / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
            (tmp / "bin" / name).chmod(0o755)
        (tmp / "panes").write_text("4242 %7 0\n")
        (tmp / "shell").write_text("4242\n")
        (tmp / "front").write_text(" 4242  4242\n")
        self.shows()
        self.table(f"4242 1 -zsh\n{self.pid} 4242 claude\n")
        self.shells()
        env = {"PATH": f"{tmp / 'bin'}:/usr/bin:/bin", "HOME": str(tmp / "home"), "CLAUDE_CONFIG_DIR": str(self.claude),
               "XDG_CONFIG_HOME": str(tmp / "xdg"), "TMPDIR": str(tmp), "FLOWKIT_CAPACITY_NOW": str(T), "FLOWKIT_CAPACITY_BOOT": str(T - 86400),
               "FLOWKIT_CAPACITY_SHELLS": str(tmp / "shells"), "FLOWKIT_CAPACITY_STDOUT": str(tmp / "stdout")}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.r = load()
        self.clock = self.r.time = Clock(T)
        self.clock.each.append(self.proc.poll)  # the pane's shell, which waits for what it started
        alive = self.r.capacity.pid_alive
        self.r.capacity.pid_alive = lambda pid: pid == 4242 or alive(pid)  # the pane's shell, which is no process here
        self.r.capacity.born = lambda pid: f"born {pid}" if pid == 4242 or self.r.capacity.pid_alive(pid) else ""
        self.follow, self.r.follow = self.r.follow, lambda job, opts: self.r.answer(opts, 0, "restarts", job)  # agreed, and no further
        self.notices = []
        self.r.capacity.notice = self.notices.append
        self.r.handoff.caller, self.r.handoff.in_session = lambda: None, lambda: False  # a tool of the user's own calls
        (self.claude / "flowkit" / "sessions.json").write_text(json.dumps({"places": {}, "sessions": {SID: {
            "backend": "tmux", "place": "%7", "story": "st", "adhoc": False, "workspace": "app", "role": "coordinator"}}}))
        (self.claude / "stories" / "st.md").write_text("# st\n")
        self.session()
        self.transcript()
        self.stats()
        self.started()

    def table(self, text):
        (self.tmp / "ps").write_text(text)

    def shows(self, box="\u276f\u00a0", *below):
        """What the pane shows: Claude Code's prompt box, a free one unless said."""
        (self.tmp / "screen").write_text("\n".join(["an answer", "─" * 20, box, "─" * 20, *below]) + "\n")

    def typed(self):
        """What went into the panes: the arguments of tmux's calls that changed something."""
        path = self.tmp / "typed"
        return path.read_text() if path.exists() else ""

    def session(self, status="idle", **more):
        row = {"pid": self.pid, "sessionId": SID, "name": "s4", "nameSource": "user", "kind": "interactive", "status": status,
               "cwd": str(self.repo), "startedAt": int((T - 9000) * 1000), **more}
        (self.claude / "sessions" / f"{self.pid}.json").write_text(json.dumps(row))
        return row

    def transcript(self, *lines, mode="auto"):
        folder = self.claude / "projects" / str(self.repo).replace("/", "-").replace(".", "-").replace("_", "-")
        folder.mkdir(parents=True, exist_ok=True)
        rows = [{"type": "user", "timestamp": stamped(T - 8900), "cwd": str(self.repo), "message": {"content": "go"}}, *lines,
                {"type": "permission-mode", "permissionMode": mode}]
        (folder / f"{SID}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        return folder / f"{SID}.jsonl"

    def stats(self, model="claude-opus-5-5", effort="high", at=T - 60):
        (self.claude / "session-stats" / f"{SID}.json").write_text(json.dumps(
            {"session_id": SID, "model_id": model, "effort": effort, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))}))

    def started(self, *words, **env):
        """The session's command line behind `claude`, and what of its environment is not its PATH."""
        self.r.process = lambda pid: ("/x/bin/claude", ["claude", *words], {"PATH": str(self.tmp / "bin"), **env}) if pid == self.pid else None

    def shells(self, *runs):
        """Shells of the session, each (pid, seconds old, the command, its task's id or None for a Monitor's pipe)."""
        (self.tmp / "shells").write_text("".join(
            f"{pid} {self.pid} {age // 3600:02d}:{age % 3600 // 60:02d}:{age % 60:02d} 0:00.05 /bin/zsh -c source {SNAPSHOT} && eval '{line}'\n" for pid, age, line, _ in runs))
        (self.tmp / "stdout").write_text("".join(f"{pid} " + (f"/tmp/x/tasks/{task}.output" if task else "->0x5f") + "\n" for pid, _, _, task in runs))

    def ask(self, *flags, status=None, **opts):
        """(exit code, the answer) of `restart s4 <flags> --json`; an option with a value by its name."""
        file = self.claude / "sessions" / f"{self.pid}.json"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.r.command(json.loads(file.read_text()), {"--json": True, **{f"--{f}": True for f in flags}, **{f"--{k}": v for k, v in opts.items()}})
        self.said = err.getvalue()
        return code, json.loads(out.getvalue()) if out.getvalue() else err.getvalue()

    def called_by(self, sid, own=None, **line):
        """A session calls, whose last line of the user's own came at `own` and stands in its transcript: one they typed, unless said."""
        self.r.handoff.caller = lambda: {"sessionId": sid, "name": "coord-1"}
        (self.claude / "flowkit" / "context" / f"{sid}.json").write_text(json.dumps({"own": own} if own is not None else {"typed": T + 50}))
        if own:
            self.heard(sid, {"type": "user", "timestamp": stamped(own), "message": {"content": "yes"}, **line})

    def heard(self, sid, *rows):
        """Lines more in a session's transcript."""
        path = next((self.claude / "projects").glob(f"*/{sid}.jsonl"), self.claude / "projects" / "-coord" / f"{sid}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write("".join(json.dumps(row) + "\n" for row in rows))


class Flags(World):
    def test_each_kind_of_flag_takes_its_own_words_and_the_prompt_is_none(self):
        kept = lambda *words, mode="auto": self.r.kept_flags(words, mode)
        self.assertEqual(kept("--verbose", "a prompt"), (["--verbose"], []))
        self.assertEqual(kept("a prompt", "--agent", "-odd", "--chrome"), (["--agent", "-odd", "--chrome"], []), "one word, whatever it is")
        self.assertEqual(kept("--debug", "hooks", "--debug", "--chrome", "p"), (["--debug", "hooks", "--debug", "--chrome"], []), "one, unless a flag follows")
        self.assertEqual(kept("--debug", "--model", "opus", "p"), (["--debug"], []))
        self.assertEqual(kept("--add-dir", "/a", "/b", "--model", "opus", "p"), (["--add-dir", "/a", "/b"], []))
        self.assertEqual(kept("--allowedTools", "Bash(git *)", "Edit", "the prompt?"), (["--allowedTools", "Bash(git *)", "Edit", "the prompt?"], []),
                         "Claude Code gives a list every word up to the next flag, so it was no prompt")
        self.assertEqual(kept("--allowedTools=Edit", "p", "--settings={\"a\": 1}"), (["--allowedTools=Edit", "--settings={\"a\": 1}"], []))
        self.assertEqual(kept("--chrome", "--", "--not-a-flag", "x"), (["--chrome"], []), "a prompt that starts with a dash stands behind --")
        self.assertEqual(kept("-", "--tools", ""), (["--tools", ""], []), "an empty word is a value")

    def test_an_unknown_flag_is_kept_unless_a_bare_word_stands_behind_it(self):
        kept = lambda *words: self.r.kept_flags(words, "auto")
        self.assertEqual(kept("--new=1", "p"), (["--new=1"], []))
        self.assertEqual(kept("--new", "--chrome", "--newer"), (["--new", "--chrome", "--newer"], []))
        self.assertEqual(kept("--new", "x", "--chrome", "--new", "y"), (["--chrome"], ["--new"]), "its value or the prompt: nobody can tell")

    def test_what_is_set_anew_or_belongs_to_a_start_is_left_out(self):
        kept = lambda *words, mode="auto": self.r.kept_flags(words, mode)[0]
        live = [["--remote-control", "--permission-mode", "auto", "--model", "opus", "--effort", "high", "--name", "s4", "Repo: /r\nToday: --chrome"],
                ["--resume", SID, "--remote-control", "--permission-mode", "auto", "--model", "opus", "--name", "s4"], [], ["-c"], ["-r", SID, "go"],
                ["--worktree", "side", "--tmux=classic", "p"], ["-nmine", "-cr", SID], ["--from-pr", "12", "--fork-session", "--init"]]
        self.assertEqual([kept(*words) for words in live], [[]] * len(live))
        self.assertEqual(kept("--settings", '{"env":{}}', "--append-system-prompt-file", "/o.md", "--resume", SID, "--model", "opus"),
                         ["--settings", '{"env":{}}', "--append-system-prompt-file", "/o.md"], "a coordinator's")
        self.assertEqual(kept("-cd", "hooks", "p"), ["-d", "hooks"], "short flags in one word, the last with a value")
        for words in (["--dangerously-skip-permissions"], ["--permission-mode", "bypassPermissions"], ["--permission-mode=bypassPermissions"]):
            self.assertEqual((kept(*words, "p"), kept(*words, "p", mode="bypassPermissions")), ([], words),
                             "Claude Code restores every mode but this one, and only while the session is still in it")
        self.assertEqual(kept("--permission-mode", "plan", mode="bypassPermissions"), [])

    def test_a_process_s_words_and_environment_are_read_from_the_system(self):
        words = [sys.executable, "-c", "import time; time.sleep(30)", "--model", "opus", "", "two\nlines ü"]
        own = subprocess.Popen(words, env={"PATH": "/usr/bin:/bin", "CLAUDE_CONFIG_DIR": "/made up"})
        self.addCleanup(lambda: (own.kill(), own.wait()))
        read, deadline = load().process, time.time() + 10
        while time.time() < deadline and not (seen := read(own.pid)):
            time.sleep(0.05)
        self.assertEqual((seen[1][1:], seen[2].get("CLAUDE_CONFIG_DIR"), seen[2].get("PATH")), (words[1:], "/made up", "/usr/bin:/bin"))
        for argv, titled in ((["claude"], False), (["/x/2.1.358"], False), (["claude --resume x"], True), (["claude", "", ""], True), ([], True),
                             (["claude", "", "x"], False)):
            self.assertEqual(self.r.titled("/x/2.1.358", argv), titled, argv)
        done = subprocess.Popen(["true"])
        done.wait()
        self.assertIsNone(read(done.pid))

    def test_only_the_pane_s_own_shell_may_be_left_alone_with_it(self):
        def why(*above):
            """The session's process under these command lines, the pane's own last."""
            table = {10: (11, "claude")}
            table.update({11 + n: (12 + n, line) for n, line in enumerate(above)})
            return self.r.in_front(10, 10 + len(above), table)
        for shell in ("-zsh", "/bin/zsh -il", "bash", "fish"):
            self.assertEqual(why(shell), "", shell)
        self.assertEqual(why("/bin/bash /Users/me/bin/claude --model opus", "-zsh"), "", "the user's own `claude`, a script")
        closes = "its pane has no shell of its own above it: it would close with the session"
        for lines in ((), ("zsh -lic claude",), ("sh /x/run.sh",), ("login -fp me",)):
            self.assertEqual(why(*lines), closes, lines)
        self.assertEqual(self.r.in_front(10, 99, {10: (11, "claude"), 11: (1, "x")}), closes, "not in that pane at all")
        self.assertRegex(why("sh /x/loop.sh --token abc", "-zsh"), r"^sh stands between it and its pane's shell")


class Says(World):
    def test_a_session_with_nothing_to_cut_is_named_whole(self):
        self.started("--remote-control", "--settings", "{}", "--name", "s4", "the brief")
        code, said = self.ask("dry-run")
        self.assertEqual((code, said), (0, {"session": SID, "name": "s4", "status": "idle", "model": "claude-opus-5-5", "effort": "high",
                                            "cuts": [], "rearm": [], "text": "nothing is cut"}))
        self.assertEqual(list(said), list(self.r.KEYS))
        row = json.loads((self.claude / "sessions" / f"{self.pid}.json").read_text())
        seen = self.r.facts(row, {"--model": "opus"}, {"id": ""}, T)
        self.assertEqual({k: seen[k] for k in ("model", "was", "flags", "folder", "program", "pane", "login", "variables", "named", "remote", "claim")}, {
            "model": "opus", "was": "claude-opus-5-5", "flags": ["--settings", "{}"], "folder": str(self.repo), "program": str(self.tmp / "bin" / "claude"),
            "pane": "%7", "login": None, "variables": [], "named": True, "remote": True,
            "claim": {"story": "st", "adhoc": False, "workspace": "app", "role": "coordinator"}})
        self.assertFalse((self.tmp / "typed").exists(), "nothing typed")
        self.session(nameSource="auto")
        self.started("the brief")
        seen = self.r.facts(self.session(nameSource="auto"), {}, {"id": ""}, T)
        self.assertEqual((seen["named"], seen["remote"]), (False, False), "a title Claude Code gave it is no name to give it again")
        self.assertTrue(self.r.facts(self.session(bridgeSessionId="session_1"), {}, {"id": ""}, T)["remote"], "a link it has now")

    def test_monitors_and_wakeups_are_armed_again_and_agents_and_crons_named_nowhere(self):
        self.transcript(tool(T - 900, "Monitor", "t1", command="w", description="Watch the pipeline"), result(T - 900, "t1", taskId="m1"),
                        tool(T - 800, "Monitor", "t2", command="v"), result(T - 800, "t2", taskId="m2"),
                        tool(T - 100, "ScheduleWakeup", "t3", delaySeconds=1200), result(T - 100, "t3"),
                        tool(T - 90, "CronCreate", "t4"), result(T - 90, "t4", id="c1", recurring=True),
                        tool(T - 80, "Agent", "t5", description="Look"), result(T - 80, "t5", isAsync=True, agentId="a1"))
        self.shells((60001, 900, "w", None))
        at = time.strftime("%H:%M", time.localtime(T + 1100))
        code, said = self.ask("dry-run")
        self.assertEqual((code, said["cuts"], said["rearm"]), (0, [], [{"what": "monitor", "title": "Watch the pipeline"},
                                                                       {"what": "monitor", "title": "a Monitor"}, {"what": "wakeup", "title": f"at {at}"}]))
        self.assertEqual(said["text"], f'nothing is cut; 2 Monitors stop and are armed again ("Watch the pipeline", a Monitor); 1 wakeup stops and is set again (at {at})')

    def test_everything_lost_for_good_is_a_cut_and_named_in_one_sentence(self):
        self.transcript(tool(T - 7300, "Bash", "t1", command="npm start", description="Metro"), result(T - 7300, "t1", backgroundTaskId="b1"),
                        tool(T - 2400, "Bash", "t2", command="e2e", description="Run the E2E suite"), result(T - 2400, "t2", backgroundTaskId="b2"),
                        tool(T - 600, "Workflow", "t3", name="review"), result(T - 600, "t3", taskId="w1"),
                        tool(T - 5, "Bash", "t4", command="make types", description="Check the types"))
        self.shells((60001, 7300, "npm start", "b1"), (60002, 2400, "e2e", "b2"), (60003, 5, "make types", "x9"))
        refused = self.claude / "flowkit" / "refused" / f"{SID}.json"
        refused.parent.mkdir()
        refused.write_text(json.dumps({"session": SID, "pid": self.pid, "at": T - 60, "call": "toolu_1", "purpose": "Push it", "command": "push --token abc"}))
        self.started("--new", "x", ANTHROPIC_API_KEY="sk-made-up", GOOGLE_MAPS_API_KEY="no", ANTHROPIC_BASE_URL="", ANTHROPIC_MODEL="opus")
        self.session("busy")
        code, said = self.ask("dry-run")
        self.assertEqual((code, [(x["what"], x["id"], x["title"], x["since"]) for x in said["cuts"]]), (8, [
            ("command", "b1", "Metro", T - 7300), ("command", "b2", "Run the E2E suite", T - 2400), ("workflow", "w1", "review", T - 600),
            ("refused", "toolu_1", "Push it", T - 60), ("flag", "--new", "--new", None), ("variable", "ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", None)]),
            "one the turn runs in the foreground is waited for")
        self.assertEqual(said["text"], 'cuts "Metro", 2 hours in, "Run the E2E suite", 40 minutes in, the workflow "review", 10 minutes in, "Push it", refused by '
                                       "auto mode, which waits for the user's yes, the flag --new it was started with, which flowkit does not know, and the variable "
                                       "ANTHROPIC_API_KEY it was started with" + YES)
        self.assertNotRegex(json.dumps(said), "sk-made-up|token", "never a value, nor a refused command's text")
        self.session("shell")
        self.assertIn("Check the types", [x["title"] for x in self.ask("dry-run")[1]["cuts"]], "at rest no command is a turn's, whatever its transcript lacks")
        refused.write_text(refused.read_text().replace(str(self.pid), "1"))
        self.assertNotIn("Push it", self.ask("dry-run")[1]["text"], "refused in a process before this one")

    def test_the_yes_counts_for_who_was_told_and_for_what_was_named(self):
        self.shells((60001, 2400, "e2e", "b2"))
        note = self.claude / "flowkit" / "restarts" / f"{SID}.asked.json"
        named = 'cuts a command, 40 minutes in' + YES
        code, said = self.ask("yes")
        self.assertEqual((code, said["text"]), (8, named), "a yes to nothing named")
        self.assertEqual((json.loads(note.read_text())["by"], note.stat().st_mode & 0o777), ("", 0o600))
        self.assertEqual(self.ask("yes")[1]["text"], "restarts", "the user's own tool: its --yes is their word")
        self.shells((60001, 2400, "e2e", "b2"), (60002, 60, "make", "b3"))
        self.assertEqual(self.ask("yes")[0], 8, "something new is named anew")
        self.assertEqual(self.ask("yes")[1]["text"], "restarts")
        self.shells((60002, 60, "make", "b3"))
        self.assertEqual(self.ask("yes")[1]["text"], "restarts", "less than was named")
        self.called_by(OTHER, own=T + 5)
        self.assertEqual(self.ask("yes")[0], 8, "another caller was told nothing")
        self.assertEqual(json.loads(note.read_text())["by"], OTHER)
        self.assertEqual(self.ask("yes")[1]["text"], "restarts", "the user wrote to it after the note")
        for own in (T - 5, 0, None):
            self.called_by(OTHER, own=own)
            self.assertEqual((self.ask("yes")[0], self.ask("yes")[1]["text"]), (5, "nobody said yes yet"), f"own at {own}")
        self.called_by(BEAT, own=T + 5, isMeta=True, turnOrigin="scheduled", promptSource="system")
        self.assertEqual((self.ask("yes")[0], self.ask("yes")[1]["text"]), (8, "nobody said yes yet"), "a cron's prompt sets the mark, and is nobody's word")
        self.heard(BEAT, tool(T + 6, "AskUserQuestion", "q1"), result(T + 7, "q1"))
        self.assertEqual(self.ask("yes")[1]["text"], "restarts", "the user answered its question")
        self.r.handoff.caller, self.r.handoff.in_session = lambda: None, lambda: True
        self.ask()
        self.assertEqual(self.ask("yes")[1]["text"], "nobody said yes yet", "a session that cannot be told which")
        self.shells()
        self.assertEqual(self.ask()[1]["text"], "restarts", "nothing to cut needs no yes")

    def test_a_command_known_by_its_process_alone_is_the_same_one_a_second_later(self):
        a = lambda id, what="command": {"id": id, "what": what}
        same = self.r.same
        self.assertTrue(same(a("60001@1796699000"), a("60001@1796699001")))
        for one, other in (("60001@1796699000", "60001@1796699900"), ("60001@1796699000", "60002@1796699000"), ("b1", "b2"), ("b1", "60001@1796699000")):
            self.assertFalse(same(a(one), a(other)), (one, other))
        self.assertFalse(same(a("--x", "flag"), a("--x", "variable")))

    def test_the_model_and_the_effort_are_the_ones_it_runs_at_unless_named(self):
        named = lambda *flags, **opts: (lambda code, said: (code, said["model"], said["effort"]))(*self.ask("dry-run", *flags, **opts))
        self.assertEqual(named(model="opus", effort="low"), (0, "opus", "low"))
        self.stats(at=T - 9500)
        self.assertEqual(self.ask("dry-run")[1]["text"], "its model is not recorded: name one with --model", "recorded before its process began")
        self.started("--effort", "medium")
        self.assertEqual(named(model="opus"), (0, "opus", "medium"), "its own flag, where nothing newer is recorded")
        self.stats(effort="max")
        self.assertEqual(named(), (0, "claude-opus-5-5", "max"))
        self.called_by(OTHER)
        self.assertEqual((self.ask("dry-run")[0], self.ask("dry-run")[1]["text"]),
                         (5, "it runs at effort max, which a session names on the line: --effort max, or another"))
        self.assertEqual((named(effort="max"), named(effort="high")), ((0, "claude-opus-5-5", "max"), (0, "claude-opus-5-5", "high")))

    def test_the_login_is_the_process_s_own_unless_the_folder_picks_it(self):
        login = lambda: self.r.facts(self.session(), {}, {"id": ""}, T)["login"]
        (self.tmp / "home" / ".claude").mkdir()
        homes = {None: None, "~/.claude": "~/.claude", "/elsewhere": "/elsewhere"}
        for conf, own in (("", homes), ("restart_login=folder\n", {**homes, "~/.claude": None})):
            (self.tmp / "xdg" / "flowkit" / "handoff.conf").write_text(conf)
            for config, want in own.items():
                self.started(**({"CLAUDE_CONFIG_DIR": config} if config else {}))
                self.assertEqual(login(), want, (conf, config))


class Refuses(World):
    def refused(self, text, code=5):
        """The same call says so before anything is ended, asked as a dry run and not."""
        for flags in ((), ("dry-run",)):
            self.assertEqual((lambda c, said: (c, said["text"] if isinstance(said, dict) else said))(*self.ask(*flags)), (code, text))
        self.assertFalse((self.claude / "flowkit" / "restarts").exists(), "nothing named, nothing noted")

    def test_what_would_not_come_back_is_refused(self):
        self.table(f"4242 1 -zsh\n77 4242 sh /x/loop.sh\n{self.pid} 77 claude\n")
        self.refused("sh stands between it and its pane's shell, and may start it again or go on without it")
        self.table(f"4242 1 -zsh\n{self.pid} 4242 claude\n")
        self.r.process = lambda pid: None
        self.refused("its command line or its environment cannot be read, so what it was started with would be lost")
        self.started("--settings", "gone.json")
        self.refused("a file its command line names is gone: gone.json")
        (self.repo / "gone.json").write_text("{}")
        self.assertEqual(self.ask("dry-run")[0], 0, "from the folder it is resumed in")
        shutil.rmtree(self.claude / "flowkit" / "restarts")
        self.started("--print", "x")
        self.refused("it was started with --print: it has no prompt of its own")
        self.started()
        (self.tmp / "bin" / "claude").unlink()
        self.refused("there is no `claude` on its own PATH")
        self.transcript().unlink()
        self.refused("it has no transcript yet: there is nothing to resume")
        self.transcript()
        shutil.rmtree(self.repo)
        self.refused(f"its folder is gone: {self.repo}")

    def test_one_that_ends_anyway_is_refused(self):
        closed = time.strftime("%Y-%m-%d %H:%M", time.localtime(T - 60))
        (self.claude / "stories" / "st.md").write_text(f"# st\n\n## s4 · {closed}\n\nNext: none\n")
        self.refused("its close is recorded, it ends by itself")
        (self.claude / "stories" / "st.md").write_text("# st\n")
        (self.claude / "capacity").mkdir()
        (self.claude / "capacity" / "restart-hold").write_text(json.dumps({"at": T - 60, "by": "me"}))
        self.refused("this computer is getting ready for a restart, which ends every session: nothing was done")

    def test_a_session_in_no_pane_is_exit_4(self):
        (self.tmp / "panes").write_text("")
        code, said = self.ask("dry-run")
        self.assertEqual((code, said), (4, "flowkit-session: s4 runs in no tmux pane (a terminal outside tmux): it is restarted where it was started\n"))
        self.session(kind="background")
        self.assertEqual(self.ask("dry-run")[0], 4)

    def test_the_folder_is_the_one_its_transcript_is_filed_under(self):
        side = self.tmp / "side"
        side.mkdir()
        self.assertEqual(self.r.facts(self.session(cwd=str(side)), {}, {"id": ""}, T)["folder"], str(self.repo), "it moved since")
        path = self.transcript()
        path.write_text(path.read_text().replace(json.dumps(str(self.repo)), json.dumps(str(side))))
        self.refused("the folder its transcript is filed under is not known: a resume would not find it")


class Restarts(World):
    """A restart from the call to its outcome, its worker in this process. The pane's shell runs a line typed into it as soon as
    restart.py sleeps, `runs` says what comes of it; whatever else happens meanwhile is put on the clock."""
    AGAIN = f"`flowkit-session restart {SID}` "

    def setUp(self):
        super().setUp()
        self.r.follow, self.runs, self.fresh, self.died, self.later = self.follow, self.comes, None, None, None
        self.places = lambda: self.r.backend.kept()["places"]
        self.job = self.claude / "flowkit" / "restarts" / f"{SID}.json"
        self.front(False)
        self.clock.each.append(self.pane)
        self.r.os = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
        self.r.os.kill = lambda pid, sig: (os.kill(pid, sig), self.proc.wait())  # gone at once: the made clock waits for no process
        world = self

        class Worker:
            """In place of the process follow() starts."""
            def __init__(self, args, stdout, **more):
                self.stdout = []
                if stdout == subprocess.DEVNULL:
                    job = json.loads(world.job.read_text())
                    world.job.write_text(json.dumps({**job, "worker": {"pid": 1, "born": "born 1"}}))
                    world.later = lambda: world.serve(args)
                else:
                    self.stdout = world.serve(args)

            def wait(self):
                pass
        self.r.subprocess = types.SimpleNamespace(Popen=Worker, **{k: getattr(subprocess, k) for k in ("DEVNULL", "PIPE", "run", "SubprocessError")})

    def serve(self, args):
        self.assertEqual(args[2], "restart-wait")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.r.serve(*args[3:])
        return out.getvalue().splitlines(True)

    def dies(self):
        self.proc.kill()
        self.proc.wait()

    def front(self, shell):
        (self.tmp / "front").write_text(f" 4242  {4242 if shell else 5151}\n")

    def pane(self):
        if self.proc.poll() is not None and self.died is None:
            self.died = self.clock.now
            (self.claude / "sessions" / f"{self.pid}.json").unlink(missing_ok=True)
            self.table("4242 1 -zsh\n")
            self.front(True)
        for token in re.findall(r"command rm -- '([^']+)'", self.typed()):
            if self.runs and os.path.exists(token):
                os.unlink(token)
                self.runs()

    def row(self, text="Done.", model="claude-opus-5-6", **more):
        return {"type": "assistant", "timestamp": stamped(self.clock.now), "message": {"model": model, "content": [{"type": "text", "text": text}]}, **more}

    def comes(self, *rows, status="idle", **more):
        """The session runs in its pane again, in another process, with these lines more in its transcript (an answer unless said)."""
        self.gap = json.loads(self.job.read_text()), self.places().get("tmux %7"), self.job.stat().st_mode & 0o777
        self.fresh = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda own=self.fresh: (own.kill(), own.wait()))
        self.table(f"4242 1 -zsh\n4343 1 -zsh\n{self.fresh.pid} {(self.tmp / 'shell').read_text().strip() or 1} claude\n")
        self.front(False)
        (self.claude / "sessions" / f"{self.fresh.pid}.json").write_text(json.dumps(
            {"pid": self.fresh.pid, "sessionId": SID, "name": "s4", "kind": "interactive", "status": status, **more}))
        self.says(*(rows or [self.row()]))

    def says(self, *rows):
        with next((self.claude / "projects").glob(f"*/{SID}.jsonl")).open("a") as f:
            f.write("".join(json.dumps(row) + "\n" for row in rows if row))

    def lines(self):
        """The lines typed into a pane that take the session up again."""
        return re.findall(r"send-keys -t (%\d) (cd .*) Enter", self.typed())

    def untouched(self, code, text, *flags, **opts):
        """The same restart is not done, and the session runs on with nothing of flowkit's left on it."""
        got, said = self.ask(*flags, **opts)
        self.assertEqual((got, said["text"] if isinstance(said, dict) else said), (code, text))
        self.assertEqual((self.lines(), self.job.exists(), self.places(), self.notices), ([], False, {}, []))
        return said

    def lost(self, text, phase="failed", **opts):
        """The restart ends the session and does not bring it back, or not to work."""
        code, said = self.ask(**opts)
        self.assertEqual((code, said["text"], self.notices), (9, text, [text]))
        self.assertEqual(json.loads(self.job.read_text())["phase"] if self.job.exists() else None, phase)
        self.assertNotIn("restarted s4", (self.claude / "stories" / "st.md").read_text())
        place = self.places().get("tmux %7") or {}
        self.assertNotIn("by", place, "no claim is left")
        if place:
            self.assertEqual(place["restart"], SID, "what registers there is no session a launch of flowkit's started")

    def test_a_session_at_rest_is_ended_and_comes_back_in_its_pane(self):
        self.started("--chrome", "the brief")
        code, said = self.ask(model="opus")
        self.assertEqual((code, said["text"], said["model"], said["cuts"], self.said), (0, "restarted on claude-opus-5-6", "claude-opus-5-6", [], ""))
        self.assertEqual((self.proc.returncode, self.died - T >= 3), (-signal.SIGTERM, True), "three seconds at rest first")
        job, place, mode = self.gap
        self.assertEqual((job["phase"], job["model"], job["flags"], mode), ("back", "opus", ["--chrome"], 0o600))
        self.assertEqual({k: v for k, v in place.items() if k != "born"}, {
            "story": "st", "adhoc": False, "workspace": "app", "role": "coordinator", "name": "s4", "by": os.getpid(), "restart": SID},
            "what it is filed under, for its registration")
        (pane, line), = self.lines()
        self.assertEqual(pane, "%7")
        self.assertRegex(line, rf"^cd '{re.escape(str(self.repo))}' && clear; command rm -- '\S+' 2>/dev/null && \S+ \S+/handoff\.py resumed "
                               rf"{re.escape(str(self.job))}$")
        self.assertLess(self.typed().index("copy-mode -q -t %7"), self.typed().index(line), "keys in copy mode reach no shell")
        self.assertEqual((self.job.exists(), self.places(), self.notices), (False, {}, []))
        self.assertRegex((self.claude / "stories" / "st.md").read_text(),
                         r"\n> restarted s4 · \d{4}-\d\d-\d\d \d\d:\d\d · claude-opus-5-5 → claude-opus-5-6 · by you\n$")
        note = json.loads((self.claude / "flowkit" / "told.jsonl").read_text())
        self.assertEqual((note["session"], note["sha256"]), (SID, hashlib.sha256(job["message"].encode()).hexdigest()))

    def test_it_waits_for_the_turn_s_end(self):
        self.session("busy")
        self.clock.after(100, lambda: self.session("shell"))
        self.assertEqual(self.ask()[0], 0)
        self.assertEqual((103 <= self.died - T <= 106, self.said),
                         (True, "waits until it sits at its prompt with nothing in the way, 30 minutes at most\n"))

    def test_what_is_in_the_way_when_the_time_is_over_is_said(self):
        free = lambda: (self.session(), self.shows(), (self.tmp / "panes").write_text("4242 %7 0\n"))
        lock = self.claude / "flowkit" / "reach" / f"{SID}.lock"
        lock.parent.mkdir(parents=True)
        retry = self.claude / "flowkit" / "retry" / f"{SID}.json"
        retry.parent.mkdir()
        for why, comes in (("its turn still ran", lambda: self.session("busy")),
                           ("it still waited on a question or a permission", lambda: self.session("waiting")),
                           ("a draft stood in its prompt box", lambda: self.shows("\u276f\u00a0half")),
                           ("a dialog was open in its pane", lambda: self.shows("\u276f\u00a0", "Enter to confirm · Esc to cancel")),
                           ("its pane showed no prompt box", lambda: (self.tmp / "screen").write_text("$\n")),
                           ("its pane was in copy mode", lambda: (self.tmp / "panes").write_text("4242 %7 1\n"))):
            comes()
            self.untouched(5, f"not restarted: after 0.2 minutes {why}", within="0.2")
            free()
        retry.write_text(json.dumps({"typing": self.clock.now + 50}))
        self.untouched(5, "not restarted: after 0.2 minutes flowkit was typing into it", within="0.2")
        retry.unlink()
        with lock.open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.untouched(5, "not restarted: after 0.2 minutes a line or a stop of another's was under way", within="0.2")
        with mock.patch.object(self.r.backend.TMUX, "parked", side_effect=subprocess.TimeoutExpired("tmux", 10)):
            self.untouched(1, "not restarted: after 1 minute tmux or ps did not answer", within="1")
        self.assertIsNone(self.proc.poll())

    def test_a_cut_nobody_was_asked_about_stops_it_and_is_named(self):
        self.session("busy")
        self.clock.after(20, lambda: (self.shells((60001, 60, "e2e", "b2")), self.session("shell")))
        said = self.untouched(8, "cuts a command, 1 minute in" + YES)
        self.assertEqual([x["id"] for x in said["cuts"]], ["b2"])
        self.assertEqual(self.ask("yes")[0], 0, "named by then: the yes counts for it")
        self.assertRegex(self.gap[0]["message"], r"background commands stopped \(a command\): look at how things stand first")

    def test_one_that_ends_or_becomes_another_meanwhile_is_left_alone(self):
        story = self.claude / "stories" / "st.md"
        closed = f"# st\n\n## s4 · {time.strftime('%Y-%m-%d %H:%M', time.localtime(T))}\n\nNext: none\n"
        self.session("busy")
        self.clock.after(9, lambda: (story.write_text(closed), self.session()))
        self.untouched(5, "not restarted: its close is recorded, it ends by itself")
        story.write_text("# st\n")
        self.clock.after(2, lambda: self.session(sessionId=OTHER))
        self.untouched(5, "not restarted: it is another conversation now")
        self.session()
        self.clock.after(2, self.dies)
        self.untouched(5, "not restarted: it ended by itself")

    def test_what_comes_in_the_way_at_the_last_look_puts_the_end_off(self):
        seen, claim = [], self.r.claim

        def claiming(job):
            got = claim(job)
            seen.append(json.loads(self.job.read_text())["phase"])
            if len(seen) == 1:
                self.shows("\u276f\u00a0typed just now")
                self.clock.after(1, lambda: seen.append((json.loads(self.job.read_text())["phase"], self.places())))
                self.clock.after(30, self.shows)
            return got
        self.r.claim = claiming
        self.assertEqual(self.ask()[0], 0)
        self.assertEqual((seen, self.died - T >= 33), (["ending", ("waiting", {}), "ending"], True), "given back, and waited for anew")

    def test_off_calls_off_what_still_waits_and_no_more(self):
        self.session("busy")
        got = []
        self.clock.after(5, lambda: got.append(self.r.under_way(json.loads(self.job.read_text()))))
        self.clock.after(6, lambda: got.append(self.r.call_off(SID)))
        self.untouched(5, "not restarted: it was called off")
        self.assertEqual(got, ["a restart of it waits already: --off calls it off", (0, "called off")])
        self.session()
        comes = self.comes
        self.runs = lambda: (got.append(self.r.call_off(SID)), comes())
        self.assertEqual((self.ask()[0], got[2]), (0, (5, "it is being restarted")), "its process has ended")

    def test_one_restart_at_a_time_and_one_whose_process_is_gone_is_none(self):
        self.job.parent.mkdir()
        put = lambda phase, born: self.job.write_text(json.dumps({"session": SID, "id": "x", "phase": phase, "worker": {"pid": os.getpid(), "born": born}}))
        for phase, said in (("waiting", "a restart of it waits already: --off calls it off"), ("ending", "it is being restarted"),
                            ("back", "it is being restarted")):
            put(phase, f"born {os.getpid()}")
            self.assertEqual([self.ask(*flags)[1]["text"] for flags in ((), ("dry-run",), ("yes",))], [said] * 3, phase)
        for phase in ("waiting", "failed"):
            put(phase, "another's")
            self.assertEqual(self.ask("off")[1]["text"], "no restart of it waits")
        self.assertEqual(self.ask()[0], 0, "the session runs: a job left behind is replaced")

    def test_a_process_that_is_slow_to_end_is_waited_for(self):
        ends, claims, claim = [], [], self.r.claim
        self.r.os.kill = lambda pid, sig: ends.append((pid, sig))
        self.r.claim = lambda job: claims.append(self.clock.now) or claim(job)
        self.clock.after(150, self.dies)
        self.assertEqual(self.ask()[0], 0)
        self.assertEqual((ends, len(claims)), ([(self.pid, signal.SIGTERM)], 3), "asked once, never killed; its pane stays claimed")
        self.assertEqual(self.said, "s4 is still ending after 90 seconds: it is waited for, and brought back once it is gone\n")

    def test_a_line_that_does_not_run_is_taken_back_and_typed_again(self):
        comes, self.runs = self.comes, None
        self.clock.after(16, lambda: setattr(self, "runs", comes))
        self.assertEqual(self.ask()[0], 0)
        self.assertEqual(len(self.lines()), 3, "every five looks")
        self.assertEqual(list((self.claude / "flowkit" / "typed").iterdir()), [], "one of them ran, the others never will")

    def test_a_line_that_never_runs_is_9_with_the_way_back(self):
        self.runs = None
        self.lost(f"s4 ended and is not back: the line typed into its pane never ran: {self.AGAIN}tries again")
        self.assertEqual((list((self.claude / "flowkit" / "typed").iterdir()), (self.claude / "flowkit" / "told.jsonl").read_text()), ([], ""),
                         "it starts nothing later, and nothing was told")
        self.assertEqual(self.places()["tmux %7"]["story"], "st", "whose pane it is stays known")

    def test_a_pane_that_went_is_9(self):
        self.clock.each.append(lambda: self.died and (self.tmp / "shell").write_text(""))
        self.lost(f"s4 ended and is not back: its pane is gone: {self.AGAIN}brings it back in a new tab")
        self.assertEqual(self.lines(), [])

    def test_something_else_in_the_pane_is_never_typed_into(self):
        self.clock.each.append(lambda: self.front(False))
        self.lost(f"s4 ended and is not back: something else runs in its pane: {self.AGAIN}tries again")
        self.assertEqual(self.lines(), [])

    def test_a_claude_that_exits_at_its_start_is_9_at_once(self):
        self.runs = lambda: None
        self.lost(f"s4 ended and is not back: claude exited at its start, and its pane says why: {self.AGAIN}tries again")
        self.assertLess(self.clock.now - self.died, 8)

    def test_a_start_up_dialog_is_named_and_never_answered(self):
        asks = ("Resume this conversation?", "❯ 1. Resume", "Enter to confirm · Esc to cancel")
        self.runs = lambda: (self.front(False), self.shows("x", *asks))
        self.lost('s4 ended and is not back: it waits at a start-up dialog in its pane, "Resume this conversation?": answer it there, and it goes on by itself')
        self.assertEqual(len(re.findall("send-keys", self.typed())), 2, "the line alone, a C-u before it")

    def test_one_taken_up_again_by_hand_is_not_started_twice(self):
        def by_hand():
            if self.died and not self.fresh:
                self.comes()
                self.table(f"4242 1 -zsh\n5555 1 -zsh\n{self.fresh.pid} 5555 claude\n")
                (self.tmp / "panes").write_text("4242 %7 0\n5555 %8 0\n")
        self.clock.each.append(by_hand)
        self.lost("s4 ended and is not back: it was taken up again in another place meanwhile")
        self.assertEqual(self.lines(), [])

    def test_the_first_answer_says_how_it_went(self):
        said = "There's an issue with the selected model (opus)."
        self.runs = lambda: self.comes(self.row("No response requested.", "<synthetic>"), self.row(said, "<synthetic>", isApiErrorMessage=True))
        self.lost(f's4 is back, and its first answer is an error: "{said}": `flowkit-session restart {SID} --model claude-opus-5-5` '
                  "puts it back on the model it had", None, model="opus")

    def test_a_synthetic_line_is_no_answer_and_none_yet_while_it_works_is_fine(self):
        self.runs = lambda: self.comes(self.row("No response requested.", "<synthetic>"), status="busy")
        self.assertEqual(self.ask(model="opus")[1]["text"], "restarted on opus: its first answer is still to come")
        self.assertGreater(self.clock.now - self.died, 110)

    def test_one_that_is_back_and_silent_is_9(self):
        self.runs = lambda: self.comes(None)
        self.lost("s4 is back and has not answered: look at its pane", None)

    def test_one_that_ends_at_once_is_9_with_the_way_back(self):
        self.runs = lambda: (self.comes(None, status="busy"), self.clock.after(3, lambda: (self.fresh.kill(), self.fresh.wait())))
        self.lost(f"s4 came back and ended before its first answer: {self.AGAIN}tries again")

    def test_a_session_that_restarts_itself_is_told_to_end_its_turn(self):
        self.called_by(SID, own=T)
        self.session("busy")
        code, said = self.ask()
        self.assertEqual((code, said["text"], self.proc.poll()), (0, "restarts once this turn is over: end your turn", None))
        self.session()
        self.later()
        self.assertEqual((self.proc.returncode, "asked for by the session itself." in self.gap[0]["message"]), (-signal.SIGTERM, True))
        self.assertIn("· by coord-1\n", (self.claude / "stories" / "st.md").read_text())

    def test_a_session_that_is_not_restarted_after_all_is_told_so(self):
        self.called_by(SID, own=T)
        told = lambda: re.findall(r"-l -- (flowkit: .*?) ; run-shell", self.typed())
        for text, before, after in (
                ("flowkit: this session was not restarted: after 0.2 minutes its turn still ran", lambda: self.session("busy"), None),
                ("flowkit: this session was not restarted: it cuts a command, 1 minute in" + YES, self.session, lambda: self.shells((60001, 60, "e2e", "b2")))):
            before()
            self.assertEqual(self.ask(within="0.2")[0], 0)
            if after:
                after()
            self.later()
            self.assertEqual((told()[-1:], self.notices), ([text], []))
            self.shells()
        count = len(told())
        self.assertEqual(self.ask(within="0.2")[0], 0)
        self.shows("\u276f\u00a0half")
        self.later()
        self.assertEqual((len(told()), self.notices), (count, ["s4 was not restarted: after 0.2 minutes a draft stood in its prompt box"]),
                         "no free box: the user hears it")
        self.shows()
        self.assertEqual(self.ask()[0], 0)
        self.r.call_off(SID)
        self.later()
        self.assertEqual((len(told()), len(self.notices)), (count, 1), "called off: nobody waits for word")

    def test_a_prompt_that_came_in_as_it_ended_is_named(self):
        prompt = lambda text, **more: {"type": "user", "timestamp": stamped(self.clock.now), "message": {"content": text}, **more}
        job = {"path": str(self.transcript()), "ended": T}
        said = lambda *rows: (self.transcript(*rows), self.r.unanswered(job))[1]
        self.assertEqual(said(prompt("Look at the\nlogs")), "Look at the logs")
        self.assertEqual(said(prompt("Look"), prompt("<task-notification>\n<task-id>b1</task-id>")), "Look")
        for rows in ((), (prompt("Look"), self.row()), (prompt("<task-notification>x"),), (prompt("<local-command-stdout>x"),),
                     (result(T, "t1"),), ({**prompt("Look"), "timestamp": stamped(T - 60)},)):
            self.assertEqual(said(*rows), "", rows)

    def test_the_first_message_says_what_stopped_and_who_asked(self):
        at = time.strftime("%H:%M", time.localtime(time.time()))
        self.r.capacity.clock = lambda t: at
        full = {"rearm": [{"what": "monitor", "title": "Watch"}, {"what": "monitor", "title": "a Monitor"}, {"what": "wakeup", "title": "at 14:20"}],
                "cuts": [{"what": "command", "title": "Metro"}, {"what": "refused", "title": "Push it"}, {"what": "flag", "title": "--x"}],
                "model": "opus", "own": False, "who": "coord-1"}
        ends = " With nothing under way, say so in one line and end your turn."
        self.assertEqual(self.r.first_message(full, "Look at the logs"), (
            f"flowkit: this session was restarted at {at} on opus, asked for by coord-1. Its Monitors, wakeups and background commands stopped (\"Watch\", a Monitor, "
            "a wakeup at 14:20, \"Metro\"): look at how things stand first, since events meanwhile were missed, then start again what is still needed and carry on from "
            "where you were. What auto mode refused (\"Push it\") waits for the user no more: ask for it again where it is still needed. A prompt came in as it ended and "
            "has no answer yet, so answer it first: \"Look at the logs\"" + ends))
        self.assertEqual(self.r.first_message({**full, "rearm": [], "cuts": [], "who": ""}), (
            f"flowkit: this session was restarted at {at} on opus, asked for by the user. Nothing of it ran in the background: carry on from where you were." + ends))

    def test_the_pane_s_process_becomes_that_claude_on_its_own_login(self):
        self.job.parent.mkdir()
        job = {"session": SID, "message": "flowkit: x", "program": "/x/claude", "flags": ["--chrome"], "model": "opus", "effort": "high", "name": "s4",
               "named": True, "remote": True, "login": None, "variables": ["ANTHROPIC_BASE_URL"], "folder": str(self.repo)}
        own = {"ANTHROPIC_API_KEY": "of the shell alone", "ANTHROPIC_BASE_URL": "its own", "CLAUDE_CODE_EFFORT_LEVEL": "low", "CLAUDE_CONFIG_DIR": "/shell's"}

        def became(**more):
            self.job.write_text(json.dumps({**job, **more}))
            seen = []
            become = lambda line, cwd: seen.append((line, cwd, {k: os.environ.get(k) for k in own}))
            with mock.patch.dict(os.environ, own), mock.patch.object(self.r.backend, "become", side_effect=become):
                self.assertEqual(self.r.resumed(str(self.job)), 1)
            return seen[0]
        self.assertEqual(became(), (["/x/claude", "--resume", SID, "flowkit: x", "--chrome", "--model", "opus", "--effort", "high", "--name", "s4", "--remote-control"],
                                    str(self.repo), {**dict.fromkeys(own), "ANTHROPIC_BASE_URL": "its own"}))
        line, _, env = became(login="~/.other", named=False, remote=False, effort=None, flags=[], variables=[])
        self.assertEqual((line[4:], env["CLAUDE_CONFIG_DIR"], env["ANTHROPIC_BASE_URL"]), (["--model", "opus"], "~/.other", None))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(self.r.backend, "become", side_effect=FileNotFoundError(2, "No such file", "/x/claude")):
            self.assertEqual((self.r.resumed(str(self.job)), self.r.resumed("/gone.json")), (1, 1))
        self.assertEqual(err.getvalue(), "flowkit: nothing was started: [Errno 2] No such file: '/x/claude'\n"
                                         "flowkit: nothing was started, the restart's job is gone: /gone.json\n")

    def test_what_handoff_conf_takes_holds_for_a_session_started_again(self):
        """Read as it starts: pushing off since the session began is off from here on, and on again is given back."""
        self.job.parent.mkdir()
        job = {"session": SID, "message": "flowkit: x", "program": "/x/claude", "flags": [], "model": "opus", "effort": None, "name": "s4", "named": False,
               "remote": True, "login": None, "variables": [], "folder": str(self.repo)}
        b, seen = self.r.backend, []
        push = {"env": b.PUSH_OFF, "permissions": {"deny": [b.PUSH_RULE]}}

        def became(conf, *flags):
            b.CONF.parent.mkdir(parents=True, exist_ok=True)
            b.CONF.write_text(conf)
            self.job.write_text(json.dumps({**job, "flags": list(flags)}))
            with mock.patch.object(b, "become", side_effect=lambda line, cwd: seen.append(line)):
                self.assertEqual(self.r.resumed(str(self.job)), 1)
            return seen.pop()[4:] if seen else None
        self.addCleanup(b.CONF.unlink)
        text = b.compactly
        self.assertEqual(became(""), ["--model", "opus", "--remote-control"])
        self.assertEqual(became("git_push=off\nremote_control=off\n", "--chrome"),
                         ["--chrome", "--settings", text({**push, "remoteControlAtStartup": False}), "--model", "opus"])
        self.assertEqual(became("git_push=off\n", "--settings", '{"x":1}'), ["--settings", text({"x": 1, **push}), "--model", "opus", "--remote-control"])
        self.assertEqual(became("git_push=on\n", "--settings", text({**push, "x": 1})), ["--settings", '{"x":1}', "--model", "opus", "--remote-control"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(became("git_push=off\n", "--settings", "mine.json"))
        self.assertRegex(err.getvalue(), r"^flowkit: nothing was started: git_push of \S+ cannot be put into the --settings of its line \(mine\.json\)")

    def test_an_account_that_is_another_one_since_is_said(self):
        who = {None: {"account": "a", "organization": "o"}, "/other": {"account": "b", "organization": "o"}}
        own, self.r.handoff.identity = self.r.process, who.get
        self.r.process = lambda pid: own(pid) or ("/x", ["claude"], {"PATH": "/bin", "CLAUDE_CONFIG_DIR": "/other"})
        self.assertEqual(self.ask()[1]["text"], "restarted on claude-opus-5-6, on another account than before")

    def again(self, word, *flags, **opts):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.r.again(word, {**{f"--{f}": True for f in flags}, **{f"--{k}": v for k, v in opts.items()}})
        return code, out.getvalue().strip()

    def test_a_session_that_did_not_come_back_is_brought_back_by_the_same_command(self):
        comes, self.runs = self.comes, lambda: None
        self.assertEqual(self.ask(model="opus")[0], 9)
        self.assertEqual((self.again("nobody"), self.again(OTHER)), ((None, ""), (None, "")))
        self.assertEqual(self.again("s4", "off"), (5, "no restart of it waits"))
        self.assertEqual(self.again("s4", "dry-run"), (0, "it has ended, so nothing is cut: the same command without --dry-run brings it back"))
        self.table(f"4242 1 -zsh\n777 4242 claude --resume {SID} flowkit: x\n")
        self.assertEqual(self.again("s4"), (5, "a claude that takes it up again runs already: answer what it asks in its pane"))
        self.table("4242 1 -zsh\n")
        hold = self.claude / "capacity" / "restart-hold"
        hold.parent.mkdir()
        hold.write_text(json.dumps({"at": T - 60, "by": "me"}))
        self.assertEqual(self.again("s4")[0], 5, "this computer is getting ready for a restart")
        hold.unlink()
        self.runs, before = comes, len(self.lines())
        self.assertEqual(self.again("s4", model="claude-opus-5-6"), (0, "restarted on claude-opus-5-6"))
        self.assertEqual((self.lines()[before][0], self.gap[0]["model"], self.job.exists()), ("%7", "claude-opus-5-6", False), "in its own pane")
        self.assertEqual(self.again(SID), (None, ""), "no job of it any more")

    def test_one_whose_pane_went_comes_back_in_a_new_tab(self):
        comes, self.runs = self.comes, None
        self.assertEqual(self.ask()[0], 9)
        (self.tmp / "panes").write_text("")
        (self.tmp / "shell").write_text("")
        self.runs = comes
        self.assertEqual(self.again(SID), (0, "restarted on claude-opus-5-6"))
        self.assertEqual((self.lines()[-1][0], self.gap[0]["pane"], self.gap[0]["shell"]["pid"]), ("%9", "%9", 4343))

    def test_one_that_came_back_by_itself_since_is_no_restart_s_any_more(self):
        self.runs = lambda: self.front(False)
        self.assertEqual(self.ask()[0], 9)
        self.says(self.row())  # its start-up dialog was answered, and it ended later
        self.assertEqual((self.again("s4"), self.job.exists()), ((None, ""), False))
        self.job.write_text(json.dumps({"session": SID, "id": "x", "phase": "waiting", "worker": {"pid": 1, "born": "x"}}))
        self.assertEqual((self.again(SID), self.job.exists()), ((None, ""), False), "it ended by itself while a restart waited")

    def test_a_worker_that_goes_without_a_word_is_told_by_its_job(self):
        def gone(phase, ended):
            def serve(args):
                self.job.write_text(json.dumps({**json.loads(self.job.read_text()), "phase": phase}))
                if ended:
                    self.dies()
                return []
            self.serve = serve
            return self.ask()
        for phase in ("waiting", "ending"):
            code, said = gone(phase, False)
            self.assertEqual((code, said["text"], self.job.exists()), (1, "not restarted: the process that does it ended without a word", False), phase)
        for ended in (False, True):  # the signal went: the job brings it back, also where its process is still ending
            code, said = gone("back", ended)
            self.assertEqual((code, said["text"], self.job.exists()), (9, f"s4 ended and is not back, what restarted it is gone: {self.AGAIN}tries again", True))
            if not ended:
                self.job.unlink()
        self.job.write_text(json.dumps({**json.loads(self.job.read_text()), "worker": {"pid": 1, "born": "x"}}))
        self.serve = lambda args: []
        self.assertEqual((self.again("s4"), self.job.exists()), ((9, f"s4 ended and is not back, what restarted it is gone: {self.AGAIN}tries again"), True),
                         "the one that takes it up again went too: its job still brings it back")

    def test_a_session_brings_none_back_at_effort_max_unless_it_names_it(self):
        comes, self.runs = self.comes, lambda: None
        self.stats(effort="max")
        self.assertEqual(self.ask()[0], 9)
        self.called_by(OTHER)
        self.assertEqual((self.again("s4"), self.job.exists(), len(self.lines())),
                         ((5, "it ran at effort max, which a session names on the line: --effort max, or another"), True, 1))
        self.runs = comes
        self.assertEqual((self.again("s4", effort="max"), self.gap[0]["effort"]), ((0, "restarted on claude-opus-5-6"), "max"))

    def test_one_called_off_before_its_worker_ran_says_so(self):
        serve = self.serve
        self.serve = lambda args: (self.r.call_off(SID), serve(args))[1]
        self.untouched(5, "not restarted: it was called off")

    def test_a_fault_of_flowkit_s_own_leaves_no_session_without_a_word(self):
        seen = self.r.facts(self.session(), {}, {"id": ""}, T)
        with mock.patch.object(self.r, "facts", side_effect=[seen, KeyError("x")]):
            self.untouched(1, "not restarted: KeyError: 'x'")
        self.called_by(SID, own=T)
        with mock.patch.object(self.r, "facts", side_effect=[seen, KeyError("x")]):
            self.assertEqual(self.ask()[0], 0)
            self.later()
        self.assertEqual((re.findall(r"-l -- (flowkit: .*?) ; run-shell", self.typed()), self.job.exists()),
                         (["flowkit: this session was not restarted: KeyError: 'x'"], False), "the session that asked for its own hears it")
        self.r.handoff.caller = lambda: None
        with mock.patch.object(self.r, "first_message", side_effect=OSError(28, "No space left on device")):
            self.lost(f"s4 ended and is not back (OSError: [Errno 28] No space left on device): {self.AGAIN}tries again")


class Called(World):
    def run_(self, *args):
        out = subprocess.run([sys.executable, str(SESSION_BIN), "restart", *args], capture_output=True, text=True)
        return out.returncode, out.stdout, out.stderr

    def test_a_wrong_call_is_exit_2_with_the_help(self):
        for args in ((), ("s4", "more"), ("s4", "--model", "gpt"), ("s4", "--model", "--effort"), ("s4", "--model", "opus;x"), ("s4", "--effort", "huge"),
                     ("s4", "--within", "0"), ("s4", "--within", "1441"), ("s4", "--off", "--yes"), ("s4", "--place", "%7")):
            code, out, err = self.run_(*args)
            self.assertEqual((code, out, err[:27]), (2, "", "flowkit-session restart <se"), args)
        handoff = self.r.handoff
        for name in ("opus", "opus[1m]", "claude-opus-5-6", "us.anthropic.claude-opus-5-6-v1:0", "arn:aws:bedrock:eu-west-1:1:profile/x", "Fable"):
            self.assertTrue(handoff.MODEL.fullmatch(name), name)

    def test_the_command_reads_a_real_process(self):
        """Through flowkit-session itself: the session is a Python whose words are a session's, under the pane's shell."""
        os.environ.pop("FLOWKIT_CAPACITY_NOW")
        script = self.tmp / "claude.py"
        script.write_text("import time\ntime.sleep(60)\n")
        own = subprocess.Popen([sys.executable, str(script), "--chrome", "--new", "x", "--model", "opus"],
                               env={"PATH": os.environ["PATH"], "ANTHROPIC_AUTH_TOKEN": "made-up"})
        self.addCleanup(lambda: (own.kill(), own.wait()))
        (self.claude / "sessions" / f"{self.pid}.json").unlink()
        self.pid = own.pid
        self.session()
        self.stats(at=time.time())
        self.table(f"4242 1 -zsh\n{self.pid} 4242 claude\n")
        time.sleep(0.3)
        code, out, err = self.run_("s4", "--dry-run")
        self.assertEqual((code, out, err), (8, "cuts the flag --new it was started with, which flowkit does not know, and the variable ANTHROPIC_AUTH_TOKEN "
                                               f"it was started with{YES}\n", ""))
        self.assertEqual(self.run_("nobody")[0], 3)
        self.assertEqual(self.run_("s4", "--off")[:2], (5, "no restart of it waits\n"))

    def test_the_command_restarts_a_real_process(self):
        """From the call to its outcome with nothing patched: the worker is a process of its own, the pane's shell is a stub of
        tmux's that runs what is typed, and `claude` a script that is listed, answers and stays."""
        tmp, shell = self.tmp, subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (shell.kill(), shell.wait()))
        (tmp / "claude.py").write_text("import time\ntime.sleep(60)\n")
        own = subprocess.Popen([sys.executable, str(tmp / "claude.py"), "--chrome", "--model", "opus"], env={"PATH": os.environ["PATH"], "HOME": str(tmp / "home"),
                                                                                                        "CLAUDE_CONFIG_DIR": str(self.claude)})
        threading.Thread(target=own.wait, daemon=True).start()  # its parent, as the pane's shell is, waits for it
        self.addCleanup(own.kill)
        (self.claude / "sessions" / f"{self.pid}.json").unlink()
        self.pid = own.pid
        self.session(startedAt=int((time.time() - 60) * 1000))
        self.stats(at=time.time())
        (tmp / "panes").write_text(f"{shell.pid} %7 0\n")
        (tmp / "shell").write_text(f"{shell.pid}\n")
        self.table(f"{shell.pid} 1 -zsh\n{self.pid} {shell.pid} claude\n")
        path = self.transcript()
        done = '{\\"type\\": \\"assistant\\", \\"timestamp\\": \\"$(date -u +%Y-%m-%dT%H:%M:%S).999Z\\", \\"message\\": {\\"model\\": \\"claude-opus-5-6\\", \\"content\\": []}}'
        listed = '{\\"pid\\": $$, \\"sessionId\\": \\"' + SID + '\\", \\"name\\": \\"s4\\", \\"kind\\": \\"interactive\\", \\"status\\": \\"idle\\"}'
        stubs = {"tmux": (tmp / "bin" / "tmux").read_text().replace("*) echo", f'*resumed*) touch {tmp}/back; sh -c "$4" >/dev/null 2>&1 & ;; *) echo').replace('case "$1" in', 'case "$1 $4" in')
                 .replace("list-panes)", "list-panes*)").replace("display-message)", "display-message*)").replace("capture-pane)", "capture-pane*)")
                 .replace("new-window)", "new-window*)").replace("set-option|has-session)", "set-option*|has-session*)"),
                 "ps": f'#!/bin/sh\ncase "$2" in lstart=) exec /bin/ps "$@";; pgid=*) if kill -0 {self.pid} 2>/dev/null || [ -f {tmp}/back ]; then echo 1 2; else echo 1 1; fi;;\n'
                       f'*) cat {tmp}/ps;; esac\n',
                 "claude": f'#!/bin/sh\n[ "$1" = --resume ] || {{ echo "[]"; exit; }}\nprintf "%s|" "$@" "$CLAUDE_CONFIG_DIR" "$PWD" > {tmp}/args\n'
                           f'echo "$$ {shell.pid} claude" >> {tmp}/ps\necho "{listed}" > {self.claude}/sessions/$$.json\nsleep 0.3\necho "{done}" >> {path}\n'
                           f"echo $$ > {tmp}/fresh\nexec sleep 30\n"}
        for name, body in stubs.items():
            (tmp / "bin" / name).write_text(body)
        os.environ.pop("FLOWKIT_CAPACITY_NOW")
        os.environ["FLOWKIT_RESTART_LOOK"] = "0.1"
        code, out, err = self.run_("s4", "--model", "opus", "--effort", "low")
        self.addCleanup(lambda: (tmp / "fresh").exists() and os.kill(int((tmp / "fresh").read_text()), signal.SIGKILL))
        self.assertEqual((code, out, err), (0, "restarted on claude-opus-5-6\n", ""))
        words = (tmp / "args").read_text().split("|")
        self.assertRegex(words.pop(2), r"^flowkit: this session was restarted at \d\d:\d\d on opus, asked for by the user\. ")
        self.assertEqual(words[:-1], ["--resume", SID, "--chrome", "--model", "opus", "--effort", "low", "--name", "s4", str(self.claude), str(self.repo)])
        self.assertEqual([f.name for f in (self.claude / "flowkit" / "restarts").iterdir()], [".lock"], "no job and no note is left")


if __name__ == "__main__":
    unittest.main()
