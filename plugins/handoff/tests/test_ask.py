"""Run with `python3 -m unittest discover plugins/handoff/tests`. The answer channel: the hook on
PermissionRequest, its pending record, the gate's stamp and the contract's golden fixtures
(tests/fixtures/ask/, which a listener's own tests are built from too). `Hook` runs the hook as
Claude Code does, with a config dir of its own and a `sleep` standing in for the session's process;
`Looks` asks one question's wait directly, with a clock of its own."""
import importlib.util
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
HANDOFF = PLUGIN / "scripts" / "handoff.py"
ASK = PLUGIN / "scripts" / "ask.py"
ASK_BIN = PLUGIN / "bin" / "flowkit-ask"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ask"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def load(claude):
    """ask.py as a module of its own, its folders under `claude`."""
    with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(claude)}):
        spec = importlib.util.spec_from_file_location("flowkit_ask_tested", ASK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def line(kind, content):
    return json.dumps({"type": kind, "message": {"role": kind, "content": content}}) + "\n"


def asks(tool_use_id, questions):
    return line("assistant", [{"type": "tool_use", "id": tool_use_id, "name": "AskUserQuestion",
                               "input": {"questions": questions}}])


def result(tool_use_id, error=False):
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": "…"}
    return line("user", [{**block, "is_error": True} if error else block])


class Hook(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.claude = self.tmp / "claude"
        (self.tmp / "home").mkdir()
        self.conf = self.tmp / "config" / "flowkit" / "handoff.conf"
        self.conf.parent.mkdir(parents=True)
        self.session = subprocess.Popen(["sleep", "600"])  # the session's process, as far as the hook can tell
        self.addCleanup(self.end, self.session)
        self.env = {**os.environ, "HOME": str(self.tmp / "home"), "CLAUDE_CONFIG_DIR": str(self.claude),
                    "XDG_CONFIG_HOME": str(self.tmp / "config"), "TMPDIR": str(self.tmp),
                    "CLAUDE_PID": str(self.session.pid)}
        self.transcript = self.tmp / "transcript.jsonl"
        shutil.copyfile(FIXTURES / "transcript.jsonl", self.transcript)
        self.input = {**fixture("hook-input.json"), "transcript_path": str(self.transcript)}
        self.sid = self.input["session_id"]
        self.pending = self.claude / "flowkit" / "ask" / "pending"
        self.status("waiting")

    def end(self, proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe:
                pipe.close()

    def status(self, word):
        """The file Claude Code keeps of the session, saying `word`."""
        path = self.claude / "sessions" / f"{self.session.pid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_suffix(".tmp").write_text(json.dumps({
            "sessionId": self.sid, "pid": self.session.pid, "status": word,
            "waitingFor": "input needed" if word == "waiting" else None}))
        os.replace(path.with_suffix(".tmp"), path)

    def listener(self):
        self.conf.write_text('driver=tmux\nask_listener=identifier "com.example.cards"\n')

    def away(self):
        (self.claude / "away").write_text(time.strftime("%Y-%m-%d %H:%M\n", time.localtime(time.time() - 600)))

    def handoff(self, *args, stdin=""):
        return subprocess.run([sys.executable, str(HANDOFF), *args], input=stdin, capture_output=True, text=True,
                              env=self.env, timeout=20)

    def start(self, data=None):
        """The hook, started as Claude Code starts it; it runs until the test or the hook ends it."""
        proc = subprocess.Popen([sys.executable, str(HANDOFF), "answer-hook"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.addCleanup(self.end, proc)
        proc.stdin.write(json.dumps(self.input if data is None else data))
        proc.stdin.close()
        return proc

    def records(self):
        found = []
        for f in sorted(self.pending.glob("*.json")) if self.pending.is_dir() else []:
            try:
                found.append(json.loads(f.read_text()))
            except (OSError, ValueError):  # gone between the listing and the read
                pass
        return found

    def until(self, check, seconds=10):
        deadline = time.time() + seconds
        while time.time() < deadline:
            found = check()
            if found:
                return found
            time.sleep(0.02)
        self.fail("it did not happen in time")

    def published(self):
        """The one record of a hook that waits, once it names the question's tool_use_id."""
        return self.until(lambda: [r for r in self.records() if r["tool_use_id"]])[0]

    def over(self, proc, seconds=10):
        """The hook ended by itself, said nothing and left no record."""
        try:
            proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            self.fail("the hook still waits")
        self.assertEqual((proc.returncode, proc.stdout.read()), (0, ""))
        self.assertEqual(list(self.pending.iterdir()), [])

    def silent(self, data=None):
        """The hook ended at once: nothing printed, nothing published."""
        out = self.handoff("answer-hook", stdin=json.dumps(self.input if data is None else data))
        self.assertEqual((out.returncode, out.stdout), (0, ""))
        self.assertEqual(self.records(), [])

    # the three branches

    def test_hooks_json_runs_it_for_a_question_with_the_timeout_the_module_explains(self):
        ask = load(self.claude)
        (entry,) = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["PermissionRequest"]
        self.assertEqual(entry["matcher"], ask.TOOL)
        (hook,) = entry["hooks"]
        self.assertTrue(hook["command"].endswith('/scripts/handoff.py" answer-hook'))
        self.assertEqual(hook["timeout"], ask.TIMEOUT)
        self.assertIn("TIMEOUT, 12 hours", ask.__doc__)

    def test_stands_aside_at_once_while_the_user_is_away(self):
        self.listener()
        self.away()
        self.silent()

    def test_publishes_while_away_for_a_session_the_user_just_typed_to(self):
        self.listener()
        self.away()
        mark = self.claude / "flowkit" / "context" / f"{self.sid}.json"
        mark.parent.mkdir(parents=True)
        mark.write_text(json.dumps({"typed": time.time()}))
        proc = self.start()
        self.assertEqual(self.published()["session_id"], self.sid)
        self.assertIsNone(proc.poll())

    def test_publishes_a_question_and_waits_while_a_listener_is_configured(self):
        self.listener()
        proc = self.start()
        self.published()
        time.sleep(1.5)
        self.assertIsNone(proc.poll())
        self.assertEqual(len(self.records()), 1)

    def test_says_nothing_without_a_listener(self):
        self.silent()
        self.conf.write_text("ask_listener=\n")
        self.silent()

    def test_says_nothing_for_another_tool_and_for_input_that_is_no_question(self):
        self.listener()
        self.silent({**self.input, "tool_name": "Bash", "tool_input": {"command": "true"}})
        self.silent({**self.input, "tool_input": {"questions": []}})
        self.silent({**self.input, "tool_input": "?"})
        self.silent({**self.input, "session_id": "../x"})
        self.assertEqual(self.handoff("answer-hook", stdin="not json").stdout, "")

    # the pending record

    def test_the_record_is_the_golden_one(self):
        self.listener()
        proc = self.start()
        record = self.published()
        golden = fixture("pending.json")
        self.assertEqual(list(record), list(golden))
        (path,) = self.pending.iterdir()  # no half-written file beside it
        self.assertEqual(path.name, f"{record['nonce']}.json")
        self.assertRegex(record["nonce"], r"^[0-9a-f]{32}$")
        self.assertEqual((record["hook_pid"], record["session_pid"]), (proc.pid, self.session.pid))
        self.assertLess(abs(record["started"] - time.time()), 20)
        volatile = ("nonce", "hook_pid", "session_pid", "started")
        self.assertEqual({**record, **{k: golden[k] for k in volatile}}, golden)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.pending.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.pending.parent.stat().st_mode), 0o700)

    def test_the_record_is_there_before_the_transcript_has_the_question_and_learns_its_id(self):
        self.listener()
        lines = self.transcript.read_text().splitlines(keepends=True)
        self.transcript.write_text("".join(lines[:-2]))
        self.start()
        first = self.until(self.records)[0]
        self.assertIsNone(first["tool_use_id"])
        self.assertEqual(first["said"], fixture("pending.json")["said"])
        with self.transcript.open("a") as f:
            f.write("".join(lines[-2:]))
        record = self.published()
        self.assertEqual((record["nonce"], record["tool_use_id"]), (first["nonce"], fixture("pending.json")["tool_use_id"]))

    def test_a_record_whose_hook_was_killed_outright_goes_at_the_next_hooks_start(self):
        self.listener()
        killed = self.start()
        left = self.published()
        killed.kill()
        killed.wait()
        self.assertEqual(self.records(), [left])
        stale = self.pending / ".half.json.1"
        stale.write_text("{")
        os.utime(stale, (time.time() - 120,) * 2)
        proc = self.start()
        self.until(lambda: [r for r in self.records() if r["hook_pid"] == proc.pid])
        self.assertEqual([r["hook_pid"] for r in self.records()], [proc.pid])
        self.assertFalse(stale.exists())

    # the withdrawal

    def test_a_signal_ends_the_wait_and_removes_the_record(self):
        self.listener()
        for sig in (signal.SIGTERM, signal.SIGHUP):  # Escape, the timeout and a clean exit; a closed terminal
            proc = self.start()
            self.published()
            proc.send_signal(sig)
            self.over(proc)

    def test_a_result_in_the_transcript_ends_the_wait(self):
        self.listener()
        tool_use = fixture("pending.json")["tool_use_id"]
        for error in (False, True):  # answered in the terminal; Escape or "Chat about this" (the session stays `waiting`)
            shutil.copyfile(FIXTURES / "transcript.jsonl", self.transcript)
            proc = self.start()
            self.published()
            with self.transcript.open("a") as f:
                f.write(result("toolu_01ReadReadReadReadReadRead") + result(tool_use, error))
            self.over(proc)

    def test_a_session_that_no_longer_waits_ends_the_wait(self):
        self.listener()
        proc = self.start()
        self.published()
        self.status("idle")
        self.over(proc)

    def test_a_session_whose_process_is_gone_ends_the_wait(self):
        self.listener()
        proc = self.start()
        self.published()
        self.session.kill()  # as after a kill -9: the file stays, still `waiting`
        self.session.wait()
        self.over(proc)

    def test_a_parent_that_is_gone_ends_the_wait(self):
        self.listener()
        data = self.tmp / "input.json"
        data.write_text(json.dumps(self.input))
        parent = subprocess.Popen(
            [sys.executable, "-c", "import subprocess, sys, time\n"
             "hook = subprocess.Popen([sys.executable, sys.argv[1], 'answer-hook'], stdin=open(sys.argv[2]))\n"
             "print(hook.pid, flush=True)\ntime.sleep(600)\n", str(HANDOFF), str(data)],
            stdout=subprocess.PIPE, text=True, env=self.env)
        self.addCleanup(self.end, parent)
        hook = int(parent.stdout.readline())
        self.addCleanup(lambda: load(self.claude).alive(hook) and os.kill(hook, signal.SIGKILL))
        self.assertEqual(self.published()["hook_pid"], hook)
        parent.kill()  # Claude Code killed outright: nothing signals the hook, and the session's file still says `waiting`
        self.until(lambda: not self.records())
        self.until(lambda: not load(self.claude).alive(hook))

    # the gate's stamp

    def gate(self):
        data = {**self.input, "hook_event_name": "PreToolUse", "tool_use_id": fixture("asked.json")["tool_use_id"]}
        return self.handoff("question-gate", stdin=json.dumps(data)).stdout

    def test_the_gate_stamps_a_question_it_lets_through_while_a_listener_is_configured(self):
        stamp = self.claude / "flowkit" / "ask" / "asked" / f"{self.sid}.json"
        self.assertEqual(self.gate(), "")
        self.assertFalse(stamp.exists())  # no listener: no stamp
        self.listener()
        self.away()
        self.assertIn('"deny"', self.gate())
        self.assertFalse(stamp.exists())  # denied: no dialog, so no record is owed
        (self.claude / "away").unlink()
        self.assertEqual(self.gate(), "")
        found, golden = json.loads(stamp.read_text()), fixture("asked.json")
        self.assertEqual(list(found), list(golden))
        self.assertLess(abs(found["at"] - time.time()), 20)
        self.assertEqual({**found, "at": golden["at"]}, golden)
        self.assertEqual(stat.S_IMODE(stamp.stat().st_mode), 0o600)
        self.start()  # the tripwire's match: the record of that question has the stamp's session and fingerprint
        record = self.published()
        self.assertEqual([record[k] for k in ("session_id", "questions_hash", "tool_use_id")],
                         [found[k] for k in ("session_id", "questions_hash", "tool_use_id")])
        os.utime(stamp, (time.time() - 2 * 86400,) * 2)
        self.start()
        self.until(lambda: not stamp.exists())  # a stamp a day old goes at a hook's start

    # the contract

    def test_version_reports_the_contract(self):
        self.listener()
        found, golden = json.loads(self.handoff("ask", "version", "--json").stdout), fixture("version.json")
        self.assertEqual(found["handoff"], json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"])
        ask = self.claude / "flowkit" / "ask"
        self.assertEqual((found["ask"]["dir"], found["ask"]["socket"]), (str(ask), str(ask / "listener.sock")))
        self.assertEqual(list(found), list(golden))
        self.assertEqual({**found["ask"], "dir": golden["ask"]["dir"], "socket": golden["ask"]["socket"]}, golden["ask"])
        self.conf.write_text("")
        out = subprocess.run([sys.executable, str(ASK_BIN), "version"], capture_output=True, text=True, env=self.env)
        self.assertEqual(out.stdout.splitlines()[1:3], ["ask contract: 1", "ask listener: false"])
        self.assertEqual(self.handoff("ask", "list").returncode, 2)

    def test_no_command_sets_the_listener(self):
        out = self.handoff("conf", "ask_listener", 'identifier "com.example.other"')
        self.assertEqual(out.returncode, 1)
        self.assertIn("write the line into", out.stderr)
        self.assertFalse(self.conf.exists())
        self.assertEqual(self.handoff("conf", "driver", "tmux").returncode, 0)


class Looks(unittest.TestCase):
    """One question's wait, asked look by look."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ask = load(self.tmp / "claude")
        self.clock = 1795810056.25
        patch = mock.patch.object(self.ask, "time", types.SimpleNamespace(time=lambda: self.clock))
        patch.start()
        self.addCleanup(patch.stop)
        self.input = fixture("hook-input.json")
        self.questions = self.input["tool_input"]["questions"]
        self.tool_use = fixture("pending.json")["tool_use_id"]
        self.transcript = self.tmp / "transcript.jsonl"
        shutil.copyfile(FIXTURES / "transcript.jsonl", self.transcript)
        self.file = {"sessionId": self.input["session_id"], "status": "waiting"}

    def question(self, pid=True):
        """A question published by this process, the session's file being `self.file`."""
        env = {"CLAUDE_PID": str(os.getpid()) if pid else ""}
        with mock.patch.dict(os.environ, env):
            question = self.ask.Question({**self.input, "transcript_path": str(self.transcript)},
                                         lambda pid, sid: self.file if str(pid) == str(os.getpid()) else {})
        question.publish()
        self.addCleanup(question.withdraw)
        return question

    def add(self, text):
        with self.transcript.open("a") as f:
            f.write(text)

    def test_the_question_waits_while_nothing_changes(self):
        question = self.question()
        for _ in range(3):
            self.clock += 3600
            self.assertIsNone(question.look())
        self.assertEqual(json.loads(question.path.read_text()), question.record)
        question.withdraw()
        self.assertFalse(question.path.exists())

    def test_a_result_says_how_the_terminal_ended_it(self):
        for error, why in ((False, "answered"), (True, "dismissed")):
            shutil.copyfile(FIXTURES / "transcript.jsonl", self.transcript)
            question = self.question()
            self.add(result("toolu_other") + json.dumps({"type": "attachment", "attachment": {"toolUseID": self.tool_use}}) + "\n"
                     + json.dumps({"type": "api-request-blob", "message": {"content": [
                         {"type": "tool_result", "tool_use_id": self.tool_use}]}}) + "\n")
            self.assertIsNone(question.look())  # another tool's result, and lines that only name this one
            half = result(self.tool_use, error)
            self.add(half[:40])
            self.assertIsNone(question.look())  # a line still being written
            self.add(half[40:])
            self.assertEqual(question.look(), why)

    def test_a_session_that_left_waiting_has_moved_on_once_its_file_has_said_so_for_a_second(self):
        question = self.question()
        self.assertIsNone(question.look())
        self.file = {**self.file, "status": "busy"}
        self.assertIsNone(question.look())
        self.clock += 0.5
        self.assertIsNone(question.look())
        self.clock += 0.5
        self.assertEqual(question.look(), "moved-on")

    def test_a_file_read_while_it_is_rewritten_ends_nothing(self):
        question = self.question()
        waiting, self.file = self.file, {}
        self.assertIsNone(question.look())
        self.file = waiting
        self.clock += 0.5
        self.assertIsNone(question.look())
        self.clock += 5
        self.assertIsNone(question.look())

    def test_a_file_that_is_no_longer_the_sessions_and_a_dead_process_say_session_gone(self):
        question, file = self.question(), self.file
        self.file = {}
        self.assertIsNone(question.look())
        self.clock += 1
        self.assertEqual(question.look(), "session-gone")
        self.file = file
        question = self.question()
        with mock.patch.object(self.ask, "alive", lambda pid: False):
            self.assertEqual(question.look(), "session-gone")

    def test_a_parent_that_changed_says_orphaned(self):
        question = self.question()
        with mock.patch.object(self.ask.os, "getppid", lambda: 1):
            self.assertEqual(question.look(), "orphaned")

    def test_a_session_never_seen_waiting_ends_nothing_while_the_question_is_in_the_transcript(self):
        self.file = {**self.file, "status": "busy"}
        question = self.question()
        self.clock += 3600
        self.assertIsNone(question.look())
        self.file = {**self.file, "status": "waiting"}
        self.assertIsNone(question.look())

    def test_a_hook_that_sees_neither_the_question_nor_a_waiting_session_gives_up(self):
        self.transcript.write_text(line("user", "Import last month's export."))
        self.file = {**self.file, "status": "busy"}
        question = self.question()
        self.assertIsNone(question.record["tool_use_id"])
        self.clock += 29
        self.assertIsNone(question.look())
        self.clock += 1
        self.assertEqual(question.look(), "unseen")
        waiting = self.question()  # one of them is enough to go on
        self.file = {**self.file, "status": "waiting"}
        self.assertIsNone(waiting.look())
        self.clock += 3600
        self.assertIsNone(waiting.look())

    def test_without_a_session_file_the_transcript_and_the_parent_still_end_it(self):
        question = self.question(pid=False)
        self.assertIsNone(question.record["session_pid"])
        self.clock += 3600
        self.assertIsNone(question.look())
        self.add(result(self.tool_use))
        self.assertEqual(question.look(), "answered")

    def test_the_same_questions_asked_before_are_not_this_question(self):
        self.transcript.write_text(asks("toolu_first", self.questions) + result("toolu_first"))
        question = self.question()
        self.assertIsNone(question.record["tool_use_id"])
        self.assertIsNone(question.look())
        self.add(line("assistant", [{"type": "text", "text": "Once more, since the first answer was a slip."}])
                 + asks("toolu_other", self.questions[:1]) + asks("toolu_second", self.questions))
        self.assertIsNone(question.look())
        record = json.loads(question.path.read_text())
        self.assertEqual((record["tool_use_id"], record["said"]),
                         ("toolu_second", "Once more, since the first answer was a slip."))
        self.add(result("toolu_other"))
        self.assertIsNone(question.look())
        self.add(result("toolu_second"))
        self.assertEqual(question.look(), "answered")

    def test_the_text_before_the_question_is_the_turns_last_run_of_text(self):
        said = lambda: self.question().record["said"]
        text = lambda words: line("assistant", [{"type": "text", "text": words}])
        tool = line("assistant", [{"type": "tool_use", "id": "toolu_read", "name": "Read", "input": {}}]) + result("toolu_read")
        ask = asks(self.tool_use, self.questions)
        self.transcript.write_text(text("An earlier turn.") + line("user", "Go on.") + ask)
        self.assertIsNone(said())  # nothing written in this turn
        self.transcript.write_text(line("user", [{"type": "text", "text": "Go on."}]) + text("First.") + tool
                                   + text(" Second. ") + line("assistant", [{"type": "thinking", "thinking": ""}])
                                   + text("Third.") + tool + ask)
        self.assertEqual(said(), "Second.\n\nThird.")  # the nearest run, across a thought and a tool's call
        self.transcript.write_text(text("Kept.") + json.dumps({"type": "user", "isMeta": True, "message": {
            "role": "user", "content": "a note from the harness"}}) + "\n" + ask)
        self.assertEqual(said(), "Kept.")
        with mock.patch.object(self.ask, "SAID", 30):
            self.transcript.write_text(text("A first line that is cut away.\nThe second line stays.") + ask)
            self.assertEqual(said(), "The second line stays.")

    def test_a_long_transcript_is_read_from_its_end(self):
        filler = line("user", [{"type": "tool_result", "tool_use_id": "toolu_big", "content": "x" * 5000}])
        self.transcript.write_text(line("assistant", [{"type": "text", "text": "Far back."}]) + filler * 3
                                   + line("assistant", [{"type": "text", "text": "Near."}])
                                   + asks(self.tool_use, self.questions))
        with mock.patch.object(self.ask, "TAIL", 3000):
            record = self.question().record
        self.assertEqual((record["tool_use_id"], record["said"]), (self.tool_use, "Near."))
        with mock.patch.object(self.ask, "TAIL", 800):  # the cut goes through the question's own line
            self.assertIsNone(self.question().record["tool_use_id"])

    def test_the_messages_and_the_decision_are_the_golden_ones(self):
        ask, pending = self.ask, fixture("pending.json")
        self.assertEqual(pending["questions_hash"], ask.digest(self.questions))
        self.assertNotEqual(ask.digest(self.questions), ask.digest(self.questions[:1]))
        self.assertEqual(ask.question_message(pending, self.questions), fixture("question.json"))
        self.assertEqual(list(fixture("question.json")), ["type", *pending, "questions"])
        answer, withdraw, hello = fixture("answer.json"), fixture("withdraw.json"), fixture("hello.json")
        self.assertEqual(ask.decision(self.input["tool_input"], answer["answers"]), fixture("decision.json"))
        self.assertEqual((list(answer), answer["nonce"]), (["type", "nonce", "answers"], pending["nonce"]))
        self.assertEqual((list(withdraw), withdraw["nonce"]), (["type", "nonce", "reason"], pending["nonce"]))
        reasons = re.findall(r"^ *([a-z-]+) {2,}\S", ask.Question.look.__doc__, re.M)
        self.assertEqual(reasons, ["orphaned", "answered", "dismissed", "session-gone", "moved-on", "unseen"])
        self.assertIn(withdraw["reason"], reasons)
        self.assertEqual((list(hello), hello["contract"]), (["type", "contract", "app", "version"], ask.CONTRACT))
        for name in ("pending.json", "asked.json", "question.json"):
            self.assertEqual(fixture(name)["contract"], ask.CONTRACT)
        doc = (PLUGIN.parent.parent / "docs" / "ask.md").read_text()
        for word in (*reasons, "terminated", "refused", *pending, *fixture("asked.json"), *fixture("version.json")["ask"]):
            self.assertIn(f"`{word}`", doc)

    def test_answers_that_do_not_fit_the_questions_decide_nothing(self):
        tool_input, good = self.input["tool_input"], fixture("answer.json")["answers"]
        rows, report = list(good)
        for answers in (None, [], {}, {rows: good[rows]}, {**good, "Another question?": ["Yes"]},
                        {**good, rows: "Duplicates"}, {**good, rows: []}, {**good, rows: [""]}, {**good, rows: [3]},
                        {**good, report: ["A file in the repo (Recommended)", "The terminal only"]}):
            self.assertIsNone(self.ask.decision(tool_input, answers), answers)
        typed = self.ask.decision(tool_input, {**good, report: ["Mail it to me"]})  # "Other": what the user typed
        self.assertEqual(typed["hookSpecificOutput"]["decision"]["updatedInput"]["answers"][report], "Mail it to me")
        self.assertIsNone(self.ask.decision({"questions": self.questions[:1] * 2}, {rows: ["Duplicates"]}))
        self.assertIsNone(self.ask.decision({"questions": "?"}, good))


if __name__ == "__main__":
    unittest.main()
