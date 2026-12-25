"""Run with `python3 -m unittest discover plugins/handoff/tests`. restart.py in a config folder of the test's own, with a `tmux`,
a `ps` and a `claude` that answer from files: the session is a `sleep`, its command line and environment are made up, and
nothing here ends or types into anything."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
SESSION_BIN = PLUGIN / "bin" / "flowkit-session"
SID, OTHER = "0a1b2c3d-0000-4000-8000-000000000001", "0a1b2c3d-0000-4000-8000-000000000002"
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
        for name, body in (("tmux", f'case "$1" in list-panes) cat {tmp}/panes;; display-message) echo 4242;; *) echo "$@" >> {tmp}/typed;; esac'),
                           ("ps", f"cat {tmp}/ps"), ("claude", "echo '[]'")):
            (tmp / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
            (tmp / "bin" / name).chmod(0o755)
        (tmp / "panes").write_text("4242 %7 0\n")
        self.table(f"4242 1 -zsh\n{self.pid} 4242 claude\n")
        self.shells()
        env = {"PATH": f"{tmp / 'bin'}:/usr/bin:/bin", "HOME": str(tmp / "home"), "CLAUDE_CONFIG_DIR": str(self.claude),
               "XDG_CONFIG_HOME": str(tmp / "xdg"), "TMPDIR": str(tmp), "FLOWKIT_CAPACITY_NOW": str(T), "FLOWKIT_CAPACITY_BOOT": str(T - 86400),
               "FLOWKIT_CAPACITY_SHELLS": str(tmp / "shells"), "FLOWKIT_CAPACITY_STDOUT": str(tmp / "stdout")}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.r = load()
        self.r.time = mock.Mock(time=lambda: T)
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
        return code, json.loads(out.getvalue()) if out.getvalue() else err.getvalue()

    def called_by(self, sid, own=None):
        """A session calls, whose last line of the user's own came at `own`."""
        self.r.handoff.caller = lambda: {"sessionId": sid, "name": "coord-1"}
        (self.claude / "flowkit" / "context" / f"{sid}.json").write_text(json.dumps({"own": own} if own is not None else {"typed": T + 50}))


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
        self.assertEqual(self.ask("yes")[1]["text"], "not built yet", "the user's own tool: its --yes is their word")
        self.shells((60001, 2400, "e2e", "b2"), (60002, 60, "make", "b3"))
        self.assertEqual(self.ask("yes")[0], 8, "something new is named anew")
        self.assertEqual(self.ask("yes")[1]["text"], "not built yet")
        self.shells((60002, 60, "make", "b3"))
        self.assertEqual(self.ask("yes")[1]["text"], "not built yet", "less than was named")
        self.called_by(OTHER, own=T + 5)
        self.assertEqual(self.ask("yes")[0], 8, "another caller was told nothing")
        self.assertEqual(json.loads(note.read_text())["by"], OTHER)
        self.assertEqual(self.ask("yes")[1]["text"], "not built yet", "the user wrote to it after the note")
        for own in (T - 5, 0, None):
            self.called_by(OTHER, own=own)
            self.assertEqual((self.ask("yes")[0], self.ask("yes")[1]["text"]), (5, "nobody said yes yet"), f"own at {own}")
        self.r.handoff.caller, self.r.handoff.in_session = lambda: None, lambda: True
        self.ask()
        self.assertEqual(self.ask("yes")[1]["text"], "nobody said yes yet", "a session that cannot be told which")
        self.shells()
        self.assertEqual(self.ask()[1]["text"], "not built yet", "nothing to cut needs no yes")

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


if __name__ == "__main__":
    unittest.main()
