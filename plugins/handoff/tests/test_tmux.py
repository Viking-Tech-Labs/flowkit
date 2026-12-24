"""Run with `python3 -m unittest discover plugins/handoff/tests`. Loads flowkit-tmux as a module and
swaps the command runners of the backend.py it loads for a stub that serves panes, windows and
`claude agents`, and records the tmux writes, so nothing reaches a real tmux server or the user's
files."""
import contextlib
import importlib.machinery
import io
import importlib.util
import json
import os
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

BIN = Path(__file__).resolve().parent.parent / "bin" / "flowkit-tmux"
SEP = "<|fk|>"


def load(path=BIN):
    loader = importlib.machinery.SourceFileLoader("flowkit_tmux", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def backend(ft, tmp):
    """The backend.py a loaded flowkit-tmux reaches tmux and claude through, its file under tmp."""
    b = ft.backend()
    b.STATE = tmp / "flowkit" / "sessions.json"
    b.CONF = tmp / "handoff.conf"  # never the user's driver
    return b


# Transcript lines as Claude Code 2.1.330 to 2.1.339 writes them, built from real transcripts with
# the text replaced and the ids made up; `ago` is how many seconds before now a line was written.
REPLY = r"^\**Close:\** safe\.?$"


def at(ago):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - ago))


def asked(ago, text="TEXT", **row):
    """A prompt: the user's, or with `origin` another session's."""
    return {"type": "user", "timestamp": at(ago), "isSidechain": False, "message": {"role": "user", "content": text}, **row}


def said(ago, text="TEXT\n\n**Close:** safe", stop="end_turn", model="claude-opus-5-5", **row):
    """An assistant line with one text block; a message's blocks are a line each, each with its stop_reason."""
    return {"type": "assistant", "timestamp": at(ago), "isSidechain": False, **row,
            "message": {"id": "msg_01TEXT", "model": model, "stop_reason": stop, "content": [{"type": "text", "text": text}]}}


def used(ago, tool, tid, **given):
    return {"type": "assistant", "timestamp": at(ago), "isSidechain": False, "message": {
        "id": "msg_01TOOL", "model": "claude-opus-5-5", "stop_reason": "tool_use",
        "content": [{"type": "tool_use", "id": tid, "name": tool, "input": given, "caller": {"type": "direct"}}]}}


def got(ago, tid, text="TEXT", **result):
    return {"type": "user", "timestamp": at(ago), "isSidechain": False, "toolUseResult": result,
            "message": {"role": "user", "content": [{"tool_use_id": tid, "type": "tool_result", "content": text}]}}


def notified(ago, task, status="", summary='Background command "TEXT" completed (exit code 0)', event="", how="user"):
    """A task's notification: a user line, a queued command (it came while a turn ran) or a queue
    operation alone, the one place 2.1.33x writes `killed`."""
    text = (f"<task-notification>\n<task-id>{task}</task-id>\n<tool-use-id>toolu_01START</tool-use-id>\n"
            + (f"<output-file>/Users/me/repo/tasks/{task}.output</output-file>\n<status>{status}</status>\n" if status else "")
            + f"<summary>{summary}</summary>\n" + (f"<event>{event}</event>\n" if event else "") + "</task-notification>")
    origin = {"kind": "task-notification", "producer": "session-task"}
    if how == "queue":
        return {"type": "queue-operation", "operation": "enqueue", "timestamp": at(ago), "content": text}
    if how == "queued":
        return {"type": "attachment", "timestamp": at(ago), "isSidechain": False, "attachment": {
            "type": "queued_command", "prompt": text, "commandMode": "task-notification", "origin": origin}}
    return {"type": "user", "timestamp": at(ago), "isSidechain": False, "origin": origin, "message": {"role": "user", "content": text}}


def monitor(ago, task):
    return [used(ago, "Monitor", f"toolu_{task}", command="echo hi", description="TEXT", timeout_ms=1800000),
            got(ago, f"toolu_{task}", f"Monitor started (task {task}, expires in 30m unless the source ends first)",
                taskId=task, timeoutMs=1800000, persistent=False)]


def bash(ago, task, moved=False):
    """A Bash run in the background, or one moved there at its timeout."""
    out = {"stdout": "TEXT" if moved else "", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False,
           "backgroundTaskId": task, **({"timedOutAfterMs": 120000} if moved else {})}
    text = (f"TEXT\nCommand did not complete within its 120s timeout and was moved to the background (ID: {task})." if moved
            else f"Command running in background with ID: {task}. Output is being written to: /Users/me/repo/tasks/{task}.output")
    return [used(ago, "Bash", f"toolu_{task}", command="echo hi", description="TEXT", **({} if moved else {"run_in_background": True})),
            got(ago, f"toolu_{task}", text, **out)]


def agent(ago, task):
    return [used(ago, "Agent", f"toolu_{task}", description="TEXT", model="sonnet", run_in_background="true", prompt="TEXT"),
            got(ago, f"toolu_{task}", [{"type": "text", "text": f"Async agent launched successfully. agentId: {task}"}],
                isAsync=True, status="async_launched", agentId=task, description="TEXT", outputFile=f"/Users/me/repo/tasks/{task}.output")]


def forked(ago, task, background=True):
    """A skill forked into the background, or with background False one that ran in the foreground."""
    done = {"success": True, "commandName": "TEXT", "status": "forked", "agentId": task,
            **({"background": True, "result": "Running in the background as @TEXT"} if background else {"result": "TEXT"})}
    return [used(ago, "Skill", f"toolu_{task}", skill="TEXT", args="TEXT"), got(ago, f"toolu_{task}", "TEXT", **done)]


def resumed(ago, task):
    """A SendMessage that takes an ended agent up again."""
    done = {"success": True, "message": "Resuming agent TEXT", "resumedAgentId": task, "revivedAgentId": task}
    return [used(ago, "SendMessage", f"toolu_{task}", to=task, message="TEXT"), got(ago, f"toolu_{task}", json.dumps(done), **done)]


def workflow(ago, task):
    done = {"status": "async_launched", "taskId": task, "taskType": "local_workflow", "workflowName": "TEXT", "runId": "wf_TEXT",
            "summary": "TEXT"}
    return [used(ago, "Workflow", f"toolu_{task}", scriptPath="TEXT"),
            got(ago, f"toolu_{task}", f"Workflow launched in background. Task ID: {task}\nSummary: TEXT", **done)]


def compacted(ago):
    """An auto-compaction: its boundary, its summary (a user line no one typed) and a file it re-reads."""
    return [{"type": "system", "subtype": "compact_boundary", "content": "Conversation compacted", "timestamp": at(ago),
             "isSidechain": False, "compactMetadata": {"trigger": "auto", "preTokens": 1000}},
            asked(ago, "This session is being continued from a previous conversation that ran out of context. TEXT",
                  isVisibleInTranscriptOnly=True, isCompactSummary=True),
            {"type": "attachment", "timestamp": at(ago), "isSidechain": False,
             "attachment": {"type": "compact_file_reference", "filename": "/Users/me/repo/TEXT.md", "displayPath": "TEXT.md"}}]


def cron(ago, job, recurring=True, fires=3600):
    return [used(ago, "CronCreate", f"toolu_{job}", cron="47 */2 * * *", prompt="TEXT", recurring=recurring),
            got(ago, f"toolu_{job}", f"Scheduled {'recurring job' if recurring else 'one-shot task'} {job} (TEXT).", id=job,
                humanSchedule="TEXT", recurring=recurring, durable=False, nextFireAt=(time.time() + fires) * 1000)]


def stopped(ago, task, tool="TaskStop"):
    """A TaskStop of a task, or with tool CronDelete the end of a cron job."""
    if tool == "CronDelete":
        return [used(ago, tool, f"toolu_stop_{task}", id=task), got(ago, f"toolu_stop_{task}", f"Cancelled job {task}.", id=task)]
    done = {"message": f"Successfully stopped task: {task} (echo hi)", "task_id": task, "task_type": "local_bash", "command": "echo hi"}
    return [used(ago, tool, f"toolu_stop_{task}", task_id=task), got(ago, f"toolu_stop_{task}", json.dumps(done), **done)]


class Labels(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for sub in ("stories", "sessions", "flowkit/retry", "projects/-repo"):
            (self.tmp / sub).mkdir(parents=True)
        self.ft = load()
        self.ft.CLAUDE = self.tmp
        self.ft.CONFIG = self.tmp  # never the user's handoff.conf
        self.b = backend(self.ft, self.tmp)
        self.b.tmux = lambda *cmd: types.SimpleNamespace(stdout=self.run_stub("tmux", *cmd), returncode=0)
        self.b.agents = lambda *cmd: json.loads(self.run_stub("claude", "agents", "--json"))
        self.b.processes = dict
        self.rows, self.pane_list, self.windows, self.writes = [], [], {}, []
        self.later, self.listed, self.asked = None, 0, 0  # a second pane list, served from the second list-panes on
        self.screens = {}  # pane id → what capture-pane shows
        self.clients = {}  # pane id → when an attached client that shows it last had input

    def test_a_test_reads_its_own_handoff_conf(self):
        (self.tmp / "handoff.conf").write_text("remind=on\n")
        self.assertEqual(self.ft.setting("remind"), "on")

    def run_stub(self, *cmd):
        if cmd[:2] == ("claude", "agents"):
            self.asked += 1
            return json.dumps(self.rows)
        if cmd[:2] == ("tmux", "list-panes") and cmd[4].startswith("p" + SEP):  # what each pane and tab shows now
            return "".join(SEP.join(["p", p[1], p[8]]) + "\n" for p in self.pane_list) + \
                "".join(SEP.join(["w", wid, "", label]) + "\n" for wid, label in self.windows.items())
        if cmd[:2] == ("tmux", "list-panes"):  # a pane's row here keeps what it shows at 8, its rung before its born
            self.listed += 1
            panes = self.later if self.later is not None and self.listed > 1 else self.pane_list
            return "".join(SEP.join(p[i] for i in (0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 13, 12, 14)) + "\n" for p in panes)
        if cmd[:2] == ("tmux", "capture-pane"):
            return self.screens.get(cmd[-1], "")
        if cmd[:2] == ("tmux", "list-clients"):
            return "".join(f"{pane}{SEP}{int(at)}\n" for pane, at in self.clients.items())
        self.writes.append(cmd[1:])
        return ""

    def window(self, wid, story="", label="", hold=""):
        self.windows[wid] = label
        self.story = story
        self.wid = wid
        self.hold = hold

    def pane(self, pid, n, cmd, born="", parked=""):
        slug = "" if self.story == "adhoc" else self.story
        self.pane_list.append([pid, f"%{n}", "work", self.wid, "1", "w", str(n), cmd, "", self.story, slug, self.hold, "",
                               born, parked])

    def session(self, n, status, live=None, idle_for=0, closed=False, retry=False, touched=None, name=""):
        """A claude pane in the current window, its agents row and, optionally, its sessions file."""
        sid = f"{n:08d}-0000-0000-0000-000000000000"
        pid = str(1000 + n)
        self.pane(pid, n, "2.1.304")
        self.rows.append({"kind": "interactive", "pid": int(pid), "sessionId": sid, "status": status, "name": name,
                          "startedAt": (time.time() - 2 * 3600) * 1000})
        updated = (time.time() - idle_for) * 1000
        (self.tmp / "sessions" / f"{pid}.json").write_text(json.dumps(
            {"pid": int(pid), "sessionId": sid, "status": live or status, "statusUpdatedAt": updated}))
        transcript = self.tmp / "projects" / "-repo" / f"{sid}.jsonl"
        transcript.write_text("{}\n")
        old = time.time() - (idle_for if touched is None else touched)
        os.utime(transcript, (old, old))
        if closed:
            with (self.tmp / "stories" / f"{self.story or 'other'}.md").open("a") as f:
                f.write(f"\n## s{n} · 2026-10-20 12:00\nSession: {sid} · Repo: /repo\n")
        if retry:
            (self.tmp / "flowkit" / "retry" / f"{sid}.json").write_text(json.dumps(retry if isinstance(retry, dict) else {}))
        return sid

    def lease(self, sid, **says):
        """The session holds the phone: capacity's lease, with what it says of a test of the user's."""
        path = self.tmp / "capacity" / "resources" / "phone.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"session": sid, **says}))

    def transcript(self, n, *lines, idle=40 * 60):
        """Session n's transcript: the lines given, untouched for `idle` seconds."""
        path = self.tmp / "projects" / "-repo" / f"{n:08d}-0000-0000-0000-000000000000.jsonl"
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        os.utime(path, (time.time() - idle, time.time() - idle))
        return path

    def arm(self, name, story="st"):
        """An open watch of the story: its arm file, as scripts/watch.py keeps it until its section is in."""
        path = self.tmp / "flowkit" / "watches" / f"{name}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"name": name, "story": story, "state": "pending"}))
        return path

    def label(self, wid):
        self.writes.clear()
        self.ft.closed.cache_clear()
        with contextlib.redirect_stdout(io.StringIO()):
            self.ft.waiting()
        for args in self.writes:
            for i, arg in enumerate(args):
                if arg == "@flowkit_tab" and args[i - 1] == wid:
                    return None if args[i - 3] == "-u" else args[i + 1]
        return "unchanged"

    def one(self, **kw):
        self.setUp()
        self.window("@1", "st")
        self.session(1, **kw)
        return self.label("@1")

    def test_each_state(self):
        self.assertEqual(self.one(status="waiting"), "needs you")
        self.assertEqual(self.one(status="busy", retry=True), "error")
        self.assertEqual(self.one(status="idle", retry={"kind": "server_error"}), "error")
        self.assertEqual(self.one(status="idle", retry={"kind": "rate_limit"}), "limit")
        self.assertEqual(self.one(status="busy"), "running")
        self.assertEqual(self.one(status="busy", live="shell"), "running")
        self.assertEqual(self.one(status="busy", live="shell", closed=True), "watching")
        self.assertEqual(self.one(status="idle", idle_for=16 * 60), "stalled")
        self.assertEqual(self.one(status="idle", closed=True), "done")
        self.assertEqual(self.one(status="idle", idle_for=60), "unchanged")
        self.assertEqual(self.one(status="idle", idle_for=16 * 60, name="st-report"), "unchanged")

    def test_not_stalled_while_the_transcript_or_a_fork_moves(self):
        self.assertEqual(self.one(status="idle", idle_for=16 * 60, touched=60), "unchanged")
        self.setUp()
        self.window("@1", "st")
        sid = self.session(1, status="idle", idle_for=16 * 60)
        forks = self.tmp / "projects" / "-repo" / sid / "subagents"
        forks.mkdir(parents=True)
        (forks / "agent-a.jsonl").write_text("{}\n")
        self.assertEqual(self.label("@1"), "unchanged")

    def test_a_reused_pid_is_not_this_session(self):
        self.setUp()
        self.window("@1", "st")
        self.session(1, status="busy", live="shell", closed=True)
        path = self.tmp / "sessions" / "1001.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "sessionId": "someone-else"}))
        self.assertEqual(self.label("@1"), "running")

    def test_a_close_in_another_story_counts_only_on_the_adhoc_tab(self):
        self.window("@1", "st")
        self.story = "other"
        self.session(1, status="idle", closed=True)
        self.story = "st"
        self.pane_list[-1][9] = "st"
        self.assertEqual(self.label("@1"), "unchanged")
        self.pane_list[-1][9] = "adhoc"
        self.assertEqual(self.label("@1"), "done")

    def test_most_urgent_wins_and_workspace_windows_stay_bare(self):
        self.window("@1", "st", label="done")
        self.session(1, status="idle", closed=True)
        self.session(2, status="busy", live="shell", closed=True)
        self.session(3, status="busy")
        self.session(4, status="idle", idle_for=20 * 60)
        self.assertEqual(self.label("@1"), "stalled")
        self.session(8, status="idle", retry={"kind": "rate_limit"})
        self.assertEqual(self.label("@1"), "limit")
        self.session(5, status="busy", retry=True)
        self.assertEqual(self.label("@1"), "error")
        self.session(6, status="waiting")
        self.assertEqual(self.label("@1"), "needs you")
        self.window("@2")
        self.session(7, status="waiting")
        self.assertEqual(self.label("@2"), "unchanged")

    def test_a_story_with_an_open_watch_is_watching_while_nothing_is_more_urgent(self):
        self.window("@1", "st", label="done")
        self.session(1, status="idle", idle_for=60, name="st-report")
        self.session(2, status="idle", closed=True)
        self.window("@2", "other")
        self.session(3, status="idle", closed=True)
        self.assertEqual((self.label("@1"), self.label("@2")), ("unchanged", "done"))
        arm = self.arm("app!7")
        (arm.parent / ".app!7.json.123").write_text("{")  # a write caught halfway
        self.assertEqual((self.label("@1"), self.label("@2")), ("watching", "done"))
        self.session(4, status="busy")
        self.assertEqual(self.label("@2"), "running")
        self.wid, self.story = "@1", "st"
        self.session(5, status="idle", idle_for=20 * 60)
        self.assertEqual(self.label("@1"), "stalled")
        self.rows.pop(), self.pane_list.pop()
        arm.unlink()
        self.assertEqual(self.label("@1"), "unchanged")  # back to done, which the tab still says

    def test_a_label_goes_when_its_sessions_do(self):
        self.window("@1", "st", label="running")
        self.assertIsNone(self.label("@1"))


# Claude Code's folder-trust prompt as a pane shows it: a rule row, the text, the options, the key hints.
TRUST = "\n" + "─" * 120 + """
 Accessing workspace:

 /Users/me/repo

 Quick safety check: Is this a project you created or one you trust? If not, take a moment to
 review what's in this folder first.

 Claude Code'll be able to read, edit, and execute files here.

 ❯ No, exit
   Yes, I trust this folder

 Enter to confirm · Esc to cancel
""" + "\n" * 20
CHROME = """  Claude will use your Chrome browser by default — navigating sites, filling forms, and capturing screenshots.
  ❯ No, keep browser tools off
    Yes, use my browser
  Enter to confirm · Esc to keep browser tools off
"""
SESSIONS = """ 3 sessions

 ❯ demo-s1   working   2m
   demo-s2   idle      1h
"""
WORKING = """⏺ Reading the plan.

✻ Working… (12s · esc to interrupt)

""" + "─" * 120 + "\n❯ \n" + "─" * 120 + "\n  ⏵⏵ auto mode on\n"


class Outside(unittest.TestCase):
    """The marks with an outside driver named in handoff.conf: its places in place of tmux's panes."""

    def test_the_marks_go_to_the_driver_the_conf_names(self):
        tmp = Path(tempfile.mkdtemp())
        for sub in ("stories", "sessions", "flowkit", "bin"):
            (tmp / sub).mkdir()
        stub = tmp / "bin" / "flowkit-driver-stub"
        stub.write_text(f"#!/bin/sh\necho \"driver $*\" >> {tmp}/calls\ncase \"$1\" in\n"
                        "list) printf 'p1\\t500\\np2\\t\\n';;\nscreen) echo nothing;;\nlabel) ;;\n*) exit 2;;\nesac\n")
        stub.chmod(0o755)
        ft = load()
        ft.CLAUDE = ft.CONFIG = tmp
        b = backend(ft, tmp)
        b.CONF.write_text("driver=stub\n")
        sid = "00000001-0000-0000-0000-000000000000"
        b.agents = lambda *cmd: [{"kind": "interactive", "pid": 700, "sessionId": sid, "status": "waiting", "name": "st-s1",
                                  "startedAt": time.time() * 1000}]
        b.processes = lambda: {700: (600, "claude"), 600: (500, "-zsh")}
        b.tmux = lambda *cmd: self.fail(f"tmux {cmd}")
        said = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": f"{tmp / 'bin'}{os.pathsep}{os.defpath}"}):
            self.assertIs(ft.terminal(), b.driver("stub"))
            b.register(sid, "stub", "p1", "st")
            with contextlib.redirect_stdout(said):
                ft.waiting()
        calls = (tmp / "calls").read_text().splitlines()
        self.assertEqual([c for c in calls if c.startswith("driver label")], ["driver label p1 waiting", "driver label p2 "])
        self.assertIn("driver screen p2", calls, "a place with no session listed may sit at a start-up prompt")
        self.assertNotIn("driver screen p1", calls)
        self.assertIn("1 needs you", said.getvalue())


class Parked(Labels):
    """A claude pane no session is listed for, its screen ending on a dialog for a minute: a start-up
    prompt nobody answered. The pane waits on the user, its tab says `needs you`, and
    flowkit/parked.json lists it while it does."""

    def setUp(self):
        super().setUp()
        self.window("@1", "st")
        self.now = int(time.time())
        self.file = self.tmp / "flowkit" / "parked.json"

    def seen(self, at=None):
        """When pane %1's dialog was first seen, as the backend's file keeps it; `at` sets it."""
        if at:
            self.b.keep(lambda doc: doc["places"].update({"tmux %1": {"parked": at}}))
        return self.b.kept()["places"].get("tmux %1", {}).get("parked")

    def tick(self):
        """One tick: what it printed and the tmux options it wrote, one tuple each."""
        self.writes.clear()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.ft.waiting()
        sets, cmd = [], []
        for arg in [a for args in self.writes for a in (*args, ";")]:
            if arg == ";":
                sets.append(tuple(cmd))
                cmd = []
            else:
                cmd.append(arg)
        return out.getvalue(), sets

    def test_a_dialog_is_a_screen_that_ends_on_key_hints(self):
        first = self.ft.dialog
        self.assertEqual(first(TRUST.splitlines()), "Accessing workspace:")
        self.assertEqual(first(CHROME.splitlines()), CHROME.splitlines()[0].strip()[:80])
        self.assertEqual(first(SESSIONS.splitlines()), "", "a list has no key hints")
        self.assertEqual(first(WORKING.splitlines()), "", "a session at work")
        self.assertEqual(first((TRUST.rstrip() + "\n" + "a reply\n" * 8).splitlines()), "",
                         "hints above the bottom 8 rows are quoted text")
        self.assertEqual(first([]), "")

    def test_a_start_up_prompt_needs_you_once_it_has_stood_a_minute(self):
        self.pane("900", 1, "2.1.328", born=str(self.now - 20))
        self.screens["%1"] = TRUST
        out, sets = self.tick()
        self.assertEqual(out, "", "a launch 20 s old may still be answered")
        self.assertEqual(sets, [])
        self.assertAlmostEqual(self.seen(), self.now, delta=5, msg="first seen")
        self.assertFalse(self.file.exists())

        self.seen(self.now - 61)
        self.pane_list[0][13] = str(self.now - 81)
        out, sets = self.tick()
        self.assertIn("⚑ 1 needs you", out)
        self.assertEqual(sets, [("set-option", "-p", "-t", "%1", "@flowkit_state", "waiting"),
                                ("set-option", "-w", "-t", "@1", "@flowkit_wait", "1"),
                                ("set-option", "-w", "-t", "@1", "@flowkit_tab", "needs you")])
        listed = json.loads(self.file.read_text())
        self.assertAlmostEqual(listed["at"], self.now, delta=5)
        self.assertEqual(listed["panes"], [{"pane": "%1", "tab": "w", "index": "1", "story": "st",
                                            "line": "Accessing workspace:", "since": self.now - 61}])

        self.pane_list[0][8], self.windows["@1"] = "waiting", "needs you"
        out, sets = self.tick()
        self.assertIn("⚑ 1 needs you", out)
        self.assertEqual([s for s in sets if "@flowkit_wait" not in s], [], "marked once, not again at every tick")
        self.assertTrue(self.file.exists())

        # answered: the session comes up, claude agents lists it
        self.screens["%1"] = WORKING
        self.rows.append({"kind": "interactive", "pid": 900, "status": "busy", "name": "st-s2"})
        out, sets = self.tick()
        self.assertEqual(out, "")
        self.assertIsNone(self.seen())
        self.assertIn(("set-option", "-p", "-t", "%1", "@flowkit_state", "working"), sets)
        self.assertIn(("set-option", "-w", "-t", "@1", "@flowkit_tab", "running"), sets)
        self.assertFalse(self.file.exists(), "the file drops a pane that no longer waits")

    def test_a_launch_stamped_a_minute_ago_needs_you_at_first_sight(self):
        self.window("@2")  # no story: the pane and the count, no tab word
        self.pane("900", 1, "2.1.328", born=str(self.now - 61))
        self.screens["%1"] = CHROME
        out, sets = self.tick()
        self.assertIn("⚑ 1 needs you", out)
        self.assertIn(("set-option", "-p", "-t", "%1", "@flowkit_state", "waiting"), sets)
        self.assertNotIn("@flowkit_tab", [s[4] for s in sets])
        self.assertEqual(json.loads(self.file.read_text())["panes"][0]["story"], "")

    def test_a_claude_pane_with_no_dialog_on_it_is_left_alone(self):
        self.pane("900", 1, "2.1.328", born=str(self.now - 3600))  # `claude agents`, a picker, a `-p` job
        self.screens["%1"] = SESSIONS
        self.pane("901", 2, "2.1.328", born=str(self.now - 3600))  # a session claude agents has not listed yet
        self.screens["%2"] = WORKING
        self.assertEqual(self.tick(), ("", []))
        self.assertFalse(self.file.exists())

    def test_a_pane_used_again_starts_from_nothing(self):
        self.pane("900", 1, "zsh")  # its claude exited at the prompt
        self.seen(self.now - 3600)
        self.screens["%1"] = TRUST  # still on the screen, above the shell's prompt
        self.file.write_text(json.dumps({"at": self.now - 10, "panes": [{"pane": "%1"}]}))
        self.assertEqual(self.tick(), ("", []))
        self.assertFalse(self.file.exists())
        self.assertIsNone(self.seen())
        self.pane_list[0][7] = "2.1.328"  # a claude started there by hand
        self.assertEqual(self.tick(), ("", []), "its prompt is new: a minute from now")
        self.assertAlmostEqual(self.seen(), self.now, delta=5)
        self.seen(self.now - 3600)
        self.pane_list[0][13] = str(self.now - 20)  # a launch typed there since: the dialog is that session's
        self.assertEqual(self.tick(), ("", []))
        self.assertAlmostEqual(self.seen(), self.now, delta=5)
        self.pane_list.pop()
        self.tick()
        self.assertAlmostEqual(self.seen(), self.now, delta=5, msg="no pane listed at all: tmux did not answer, nothing has gone")
        self.pane("901", 2, "zsh")
        self.tick()
        self.assertIsNone(self.seen(), "a pane that is gone keeps no stamp")

    def test_a_dialog_s_stamp_is_kept_beside_what_the_launch_wrote(self):
        self.window("@1", "")  # the tab has no mark: the launch's record says whose pane it is
        self.pane("900", 1, "2.1.328")
        self.b.launched("tmux", "%1", "st")
        self.b.keep(lambda doc: doc["places"]["tmux %1"].update(born=self.now - 61))
        self.screens["%1"] = TRUST
        self.assertIn("⚑ 1 needs you", self.tick()[0], "launched a minute ago, by the file's stamp")
        self.assertEqual(json.loads(self.file.read_text())["panes"][0]["story"], "st")
        self.assertEqual(self.b.kept()["places"]["tmux %1"], {"story": "st", "adhoc": False, "born": self.now - 61, "parked": self.seen()})
        self.screens["%1"] = ""
        self.tick()
        self.assertEqual(self.b.kept()["places"]["tmux %1"], {"story": "st", "adhoc": False, "born": self.now - 61},
                         "the dialog went, the launch's record stays until a session takes it")
        self.pane_list.pop()
        self.pane("901", 2, "zsh")
        self.tick()
        self.assertEqual(self.b.kept()["places"], {}, "nothing is kept of a pane that is gone")

    def test_what_a_tick_before_0_15_0_kept_in_the_pane_still_counts(self):
        self.pane("900", 1, "2.1.328", parked=str(self.now - 61))
        self.screens["%1"] = TRUST
        self.assertIn("⚑ 1 needs you", self.tick()[0])
        self.assertEqual(json.loads(self.file.read_text())["panes"][0]["since"], self.now - 61)
        self.assertIsNone(self.seen(), "the file gets no stamp of its own while the pane's is read")

    def test_the_list_shows_a_parked_pane_among_those_that_wait(self):
        self.pane("900", 1, "2.1.328", born=str(self.now - 61))
        self.screens["%1"] = TRUST
        self.ft.input = lambda prompt="": "1"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.ft.list_sessions()
        self.assertRegex(out.getvalue(), r"\n  1   work:w\.1 +Accessing workspace: +NEEDS YOU \(start-up\) +0m\n")
        self.assertEqual(self.writes[-1], ("switch-client", "-t", "%1"), "its number jumps there")


class Asks(Labels):
    """The marks ask `claude agents` once a call (the tick decides how often: tests/test_tick.py),
    `list` asks every time, and a program that is not installed is one that failed."""

    def setUp(self):
        super().setUp()
        self.window("@1", "st")

    def test_marks_print_the_line_and_ask_once(self):
        self.session(1, status="waiting")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.ft.main(["marks"])
        self.assertEqual((out.getvalue(), self.asked), ("#[reverse] ⚑ 1 needs you #[noreverse] ", 1))

    def test_list_asks_every_time(self):
        self.session(1, status="waiting")
        self.ft.input = lambda prompt="": ""
        with contextlib.redirect_stdout(io.StringIO()):
            self.ft.list_sessions()
            self.ft.list_sessions()
        self.assertEqual(self.asked, 2)

    def test_a_program_that_is_not_installed_ends_no_pass(self):
        """No tmux, or no claude, on the PATH raised out of the marks and took the whole tick along."""
        ft = load()
        b = backend(ft, self.tmp)

        def missing(*cmd):
            raise FileNotFoundError("flowkit-no-such-program")
        b.tmux = b.agents = b.processes = missing  # what every call does on a computer with neither
        self.assertIsNone(ft.ask(b.TMUX.places))
        ft.CLAUDE = ft.CONFIG = self.tmp
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ft.main(["marks"])
        self.assertEqual(out.getvalue(), "")


class Closer(Labels):
    """autoclose=on: a finished story's tab goes as a whole, reporter last; anything else stays."""

    def setUp(self):
        super().setUp()
        (self.tmp / "handoff.conf").write_text("driver=tmux\nautoclose=on\n")
        self.killed = []
        self.ft.terminate = lambda pid: self.killed.append(pid) or True
        self.window("@1", "st")

    def note(self, *lines, age=10 * 60):
        path = self.tmp / "stories" / "st.md"
        with path.open("a") as f:
            f.write("".join(f"{line}\n" for line in lines))
        os.utime(path, (time.time() - age, time.time() - age))

    def shell(self, n, born=""):
        self.pane(str(5000 + n), n, "zsh", born)

    def closes(self):
        self.writes.clear()
        self.listed = 0
        self.ft.closed.cache_clear()
        with contextlib.redirect_stdout(io.StringIO()):
            self.ft.waiting()
        return [a[2] for a in self.writes if a[0] == "kill-pane"]

    def rang(self):
        return any("report now" in a for a in self.writes)

    def finished(self):
        """A story of two sessions, both closed, with its reporter's final report in."""
        self.note("# st", "Next: spawned s2 (opus/high)")
        self.session(2, status="idle", idle_for=10 * 60, closed=True)
        self.session(1, status="idle", idle_for=10 * 60, name="st-report")
        self.session(3, status="idle", idle_for=10 * 60, closed=True)
        self.note(self.final())

    def final(self):
        return f"## Final report · {time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 3600))}"

    def test_a_finished_story_goes_reporter_last(self):
        self.finished()
        self.shell(4)
        self.assertEqual(self.closes(), ["%4", "%2", "%3", "%1"])
        self.assertEqual(self.killed, [1002, 1003, 1001])

    def test_a_rig_whose_devices_are_with_the_user_keeps_its_story(self):
        """A final report asked for early covers a session that never closed: not one the user tests with, or that waits for them."""
        self.note("# st", "Next: spawned s2, s3")
        self.session(1, status="idle", idle_for=20 * 60, name="st-report")
        rig = self.session(2, status="idle", idle_for=20 * 60, name="st-rig")
        self.note(self.final() + " (asked early)")
        now = time.time()
        for says in ({"phase": "testing"}, {"phase": "ready", "readyUntil": now + 60}):
            self.lease(rig, **says)
            self.assertEqual((self.closes(), self.killed), ([], []), says)
            why = {}
            self.ft.close_stories(self.ft.panes(), self.ft.placed(self.rows, self.ft.panes()), {}, why)
            self.assertRegex(why["st"], r"^st-rig \(%2\): (you are testing on its devices|its devices wait for your test)$")
        self.lease(rig, phase="ready", readyUntil=now - 60)
        self.assertEqual(self.closes(), ["%2", "%1"], "a wait that is over keeps nothing")

    def test_a_final_report_naming_missing_sessions_ends_the_wait(self):
        self.note("# st", "Next: spawned s2, s9")
        self.session(2, status="idle", idle_for=20 * 60, closed=True)
        self.session(1, status="idle", idle_for=20 * 60, name="st-report")
        self.session(3, status="idle", idle_for=20 * 60)  # never closed
        self.assertEqual(self.closes(), [])
        self.assertTrue(self.rang())
        self.note(self.final(), "s9 never closed; s3 recorded from its transcript")
        self.assertEqual(self.closes(), ["%2", "%3", "%1"])

    def test_a_session_started_after_the_final_report_needs_its_own_close(self):
        self.finished()
        self.session(5, status="idle", idle_for=10 * 60)
        self.rows[-1]["startedAt"] = (time.time() - 30 * 60) * 1000
        self.assertEqual(self.closes(), [])

    def test_the_newest_final_report_counts_though_its_heading_has_no_time(self):
        """A traced tab that stayed open: a session started between two final reports recorded its
        close under its name, not its id, and the newer report's heading gave a date alone. The
        closer read the older report's time, took the session for one started after it with no
        close, and kept the tab for good."""
        day, midnight = 24 * 3600, time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        self.note("# st", "Next: spawned s2", f"## Final report · {time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 2 * day))}")
        self.session(2, status="idle", idle_for=20 * 60, closed=True)
        self.session(1, status="idle", idle_for=20 * 60, name="st-report")
        for n, started in ((3, time.time() - 1.5 * day), (4, midnight + 120)):
            self.session(n, status="idle", idle_for=20 * 60, name=f"s{n}")
            self.rows[-1]["startedAt"] = started * 1000
            self.note(f"## s{n} · 2026-11-24 00:2x", f"Session: s{n} · Repo: /Users/me/repo", "Next: none")
        self.note(f"## Final report · {time.strftime('%Y-%m-%d')} (asked early)")
        self.assertEqual(self.closes(), [], "s4 started on the newest report's date, after its start: it needs its own close")
        self.rows.pop(), self.pane_list.pop()
        self.assertEqual(self.closes(), ["%2", "%3", "%1"], "s3 started before it: the newest report covers it")

    def test_a_complete_story_rings_its_reporter_until_the_report_is_in(self):
        self.note("# st", "Next: spawned s2")
        self.session(2, status="idle", idle_for=10 * 60, closed=True)
        reporter = self.session(1, status="idle", idle_for=10 * 60, name="st-report")
        self.pane_list[-1][12] = str(int(time.time()))
        self.assertEqual(self.closes(), [])
        self.assertFalse(self.rang(), "a tick before 0.15.0 rang it and kept that in the pane")
        self.pane_list[-1][12] = ""
        self.closes()
        self.assertEqual([a for a in self.writes if a[0] == "send-keys"], [("send-keys", "-t", "%1", "C-u", ";", "send-keys", "-t", "%1", "-l", "--", "report now",
                                        ";", "run-shell", "sleep 0.5", ";", "send-keys", "-t", "%1", "Enter")])
        self.assertAlmostEqual(self.b.kept()["sessions"][reporter]["rung"], time.time(), delta=5)
        self.closes()
        self.assertFalse(self.rang())  # rung a moment ago: not again yet

    def test_an_open_watch_keeps_the_story_and_its_reporter_unrung(self):
        self.note("# st")
        sid = self.session(2, status="idle", idle_for=20 * 60)
        self.note("## s2 · 2026-11-17 15:20", f"Session: {sid} · Repo: /repo",
                  "Next: watching app!7 (https://gitlab.com/g/p/-/merge_requests/7)")
        reporter = self.session(1, status="idle", idle_for=20 * 60, name="st-report")
        arm = self.arm("app!7")
        self.assertEqual(self.closes(), ["%2"], "the slice's pane goes; the story and its reporter stay")
        self.assertFalse(self.rang(), "a watch longer than the backfill's 15 minutes")
        self.rows.pop(0), self.pane_list.pop(0)
        self.assertEqual(self.closes(), [])
        self.assertFalse(self.rang())
        arm.unlink()  # gone with no section: the promise is still open, and the backfill is back
        self.assertEqual(self.closes(), [])
        self.assertTrue(self.rang())
        self.note("## app!7 · 2026-11-17 16:05", "Watch: pipeline green 16:04", "Next: none")
        self.b.note(reporter, rung=0)
        self.assertEqual(self.closes(), [])
        self.assertTrue(self.rang(), "complete: the reporter writes its final report")
        self.note(self.final())
        self.assertEqual(self.closes(), ["%1"])

    def test_a_tab_whose_claudes_exited_still_closes(self):
        self.note("# st", "Next: spawned s2")
        self.shell(1)
        self.shell(2)
        self.assertEqual(self.closes(), ["%1", "%2"])
        self.assertEqual(self.killed, [])

    def test_a_tab_flowkit_spawn_just_opened_stays_until_its_sessions_come_up(self):
        self.note("# st", "Next: spawned s2")
        self.shell(1, born=str(int(time.time())))
        self.shell(2, born=str(int(time.time()) - 5))
        self.assertEqual(self.closes(), [])
        for p in self.pane_list:
            p[13] = str(int(time.time() - self.ft.SPAWN_GRACE - 1))
        self.assertEqual(self.closes(), ["%1", "%2"])

    def test_a_launch_the_file_alone_knows_of_keeps_its_tab_too(self):
        self.note("# st", "Next: spawned s2")
        self.shell(1)
        self.shell(2)
        self.b.launched("tmux", "%2", "st")
        self.assertEqual(self.closes(), [], "no stamp in tmux: the launch's record in the file is read")
        self.b.keep(lambda doc: doc["places"]["tmux %2"].update(born=int(time.time() - self.ft.SPAWN_GRACE - 1)))
        self.assertEqual(self.closes(), ["%1", "%2"])

    def test_a_shell_just_reused_in_a_finished_tab_keeps_the_story(self):
        self.finished()
        self.shell(4, born=str(int(time.time())))
        self.assertEqual(self.closes(), [])
        self.assertEqual(self.killed, [])

    def test_a_launch_that_landed_since_the_pane_list_keeps_the_story(self):
        self.finished()
        self.shell(4)
        self.later = [list(p) for p in self.pane_list]
        self.later[-1][13] = str(int(time.time()))  # stamped between the list and the kill
        self.assertEqual(self.closes(), [])
        self.later[-1][13] = ""
        self.later[-1][7] = "2.1.304"  # its claude is up, not yet in claude agents
        self.assertEqual(self.closes(), [])
        self.assertEqual(self.killed, [])
        self.later = None
        self.assertEqual(self.closes(), ["%4", "%2", "%3", "%1"])

    def test_a_session_whose_transcript_or_fork_moved_lately_is_not_killed(self):
        self.finished()
        transcript = next((self.tmp / "projects" / "-repo").glob("00000003-*.jsonl"))
        os.utime(transcript, None)
        self.assertEqual(self.closes(), [])
        os.utime(transcript, (time.time() - 600, time.time() - 600))
        forks = transcript.with_suffix("") / "subagents"
        forks.mkdir(parents=True)
        (forks / "agent-a.jsonl").write_text("{}\n")
        self.assertEqual(self.closes(), [])

    def test_a_fresh_story_file_waits_out_the_grace(self):
        self.finished()
        self.note(age=60)
        self.writes.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            self.ft.waiting()
        self.assertEqual([a for a in self.writes if a[0] == "kill-pane"], [])

    def test_the_close_stops_the_background_work_nothing_waits_on(self):
        """The other traced tab: a wait loop that hit its Bash timeout went on in the background and
        kept its session busy after the close, and with it the story's tab, for 39 hours."""
        skill = (BIN.parent.parent / "skills" / "close" / "SKILL.md").read_text()
        self.assertIn("Stop with TaskStop the background work this session started", " ".join(skill.split()))

    def test_watching_working_and_held_tabs_stay(self):
        self.finished()
        self.session(5, status="busy", live="shell", closed=True)
        self.assertEqual(self.closes(), [])
        for hold in ("@flowkit_hold", "@cc_hold"):
            self.setUp()
            self.window("@1", "st", hold="1")
            self.finished()
            self.assertEqual(self.closes(), [], hold)

    def test_a_pane_running_something_else_keeps_the_story(self):
        self.finished()
        self.pane("6000", 6, "vim")
        self.assertEqual(self.closes(), [])

    def test_workspace_windows_are_never_touched_and_adhoc_ones_only_by_a_reply_line(self):
        self.window("@2")
        self.shell(1)
        self.session(2, status="idle", idle_for=60 * 60)
        self.window("@3", "adhoc")
        self.session(3, status="idle", idle_for=60 * 60, closed=True)
        self.assertEqual(self.closes(), [])
        self.assertEqual(self.killed, [])
        for n in (2, 3):
            self.transcript(n, asked(5400), said(5300), idle=60 * 60)
        self.assertEqual(self.closes(), [], "autoclose_reply is unset")
        (self.tmp / "handoff.conf").write_text(f"driver=tmux\nautoclose=on\nautoclose_reply={REPLY}\n")
        self.assertEqual(self.closes(), ["%3"])
        self.assertEqual(self.killed, [1003])

    def test_autoclose_off_kills_nothing(self):
        for conf in ("driver=tmux\n", "autoclose=on\nautoclose=off\n"):
            (self.tmp / "handoff.conf").write_text(conf)
            self.finished()
            self.shell(4)
            self.assertEqual(self.closes(), [], conf)
            self.assertFalse(self.rang())
            self.setUp()
            (self.tmp / "handoff.conf").write_text(conf)


class PaneCloser(Closer):
    """autoclose=on: a finished slice's pane goes once its close is recorded and its successor runs."""

    def slice_done(self, n=1, nxt="s2", name="", **kw):
        """Session n idle 10 minutes with its close recorded, `Next: started <nxt>`."""
        sid = self.session(n, status=kw.pop("status", "idle"), idle_for=10 * 60, name=name or f"s{n}", **kw)
        self.note(f"## s{n} · 2026-11-13 09:00", f"Session: {sid} · Repo: /repo", f"Next: started {nxt}")
        return sid

    def successor(self, n=2, status="busy"):
        self.session(n, status=status, name=f"s{n}")

    def test_a_finished_slice_goes_once_its_successor_runs(self):
        self.slice_done()
        self.successor()
        self.assertEqual(self.closes(), ["%1"])
        self.assertEqual(self.killed, [1001])

    def test_a_successor_in_the_background_counts(self):
        self.slice_done()
        self.rows.append({"kind": "background", "pid": 4242, "name": "s2", "status": "busy"})
        self.assertEqual(self.closes(), ["%1"])

    def test_a_slice_that_registered_a_watch_goes_while_the_watch_is_open(self):
        sid = self.session(1, status="idle", idle_for=10 * 60, name="s1")
        self.note("## s1 · 2026-11-17 15:20", f"Session: {sid} · Repo: /repo",
                  "Next: watching app!7 (https://gitlab.com/g/p/-/merge_requests/7)")
        self.session(9, status="idle", idle_for=60, name="st-report")
        self.assertEqual(self.closes(), [], "no arm is open")
        self.arm("app!7", story="other")
        self.assertEqual(self.closes(), [], "another story's arm")
        self.arm("app!7")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.ft.closable()
        self.assertEqual(out.getvalue(), "would close work:w.1 %1 s1 (watch app!7 is open)\n")
        self.assertEqual(self.closes(), ["%1"])
        self.assertEqual(self.killed, [1001])

    def test_no_successor_running_or_no_close_recorded_keeps_the_pane(self):
        self.slice_done()
        self.assertEqual(self.closes(), [], "the successor is not running")
        self.setUp()
        self.session(1, status="idle", idle_for=10 * 60, name="s1")
        self.note("# st", "Next: started s2")  # a line outside its close section
        self.successor()
        self.assertEqual(self.closes(), [], "no close recorded")

    def test_the_reporter_and_a_coordinator_stay(self):
        self.slice_done(name="st-report")
        self.successor()
        self.assertEqual(self.closes(), [], "reporter")
        for name in ("st-coord", "st-coordinator", "coord-7"):
            self.setUp()
            self.slice_done(name=name)
            self.successor()
            self.assertEqual(self.closes(), [], name)
        self.setUp()
        (self.tmp / "coordination").mkdir()
        (self.tmp / "coordination" / "st.md").write_text("# st - coordination board\nCoordinator: `lead` · Mission: x\n")
        self.slice_done(name="lead")
        self.successor()
        self.assertEqual(self.closes(), [], "named on a coordination board")

    def test_a_busy_waiting_or_lately_touched_session_stays(self):
        for kw in ({"status": "busy"}, {"status": "waiting"}, {"touched": 60}, {"retry": True},
                   {"retry": {"kind": "rate_limit"}}):
            self.setUp()
            self.slice_done(**kw)
            self.successor()
            self.assertEqual(self.closes(), [], kw)
            self.assertEqual(self.killed, [], kw)

    def test_unmarked_and_held_tabs_stay_and_adhoc_ones_go_by_a_reply_line_alone(self):
        for story, hold in (("adhoc", ""), ("", ""), ("st", "1")):
            self.setUp()
            self.window("@2", story, hold=hold)
            self.slice_done()
            self.successor()
            self.assertEqual(self.closes(), [], (story, hold))
            self.transcript(1, asked(5400), said(5300))
            (self.tmp / "handoff.conf").write_text(f"driver=tmux\nautoclose=on\nautoclose_reply={REPLY}\n")
            self.assertEqual(self.closes(), ["%1"] if story == "adhoc" else [], (story, hold))

    def test_autoclose_off_closes_no_pane(self):
        (self.tmp / "handoff.conf").write_text("driver=tmux\n")
        self.slice_done()
        self.successor()
        self.assertEqual(self.closes(), [])

    def test_closable_prints_and_closes_nothing(self):
        self.slice_done()
        self.successor()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.ft.closable()
        self.assertEqual(out.getvalue(), "would close work:w.1 %1 s1 (successor s2 runs)\n")
        self.assertEqual((self.killed, [a for a in self.writes if a[0] == "kill-pane"]), ([], []))

    def test_a_queued_successor_counts_once_it_runs(self):
        self.slice_done(nxt="s2")
        self.note("Next: queued s3 (#1, ~14:10)")
        self.assertEqual(self.closes(), [], "queued, not yet running")
        self.successor(3)
        self.assertEqual(self.closes(), ["%1"])

    def test_the_last_close_of_a_session_names_its_successors(self):
        sid = self.slice_done(nxt="s2")
        self.note("## s1 · 2026-11-13 11:00", f"Session: {sid} · Repo: /repo", "Next: started s3")
        self.successor(2)
        self.assertEqual(self.closes(), [], "s2 was the first close's successor")
        self.successor(3)
        self.assertEqual(self.closes(), ["%1"])

    def test_a_pane_that_would_not_go_leaves_the_story_close_its_turn(self):
        """close_panes said a pane went when it had found one, so a session that would not stop
        kept every story from closing, tick after tick."""
        self.slice_done(nxt="s2")
        self.successor(2)
        self.ft.terminate = lambda pid: self.killed.append(pid) or pid != 1001
        self.window("@2", "done")
        self.shell(5)
        (self.tmp / "stories" / "done.md").write_text("# done\nNext: none\n")
        old = time.time() - 600
        os.utime(self.tmp / "stories" / "done.md", (old, old))
        found = self.ft.placed(self.rows, self.ft.panes())
        self.assertFalse(self.ft.close_panes(self.rows, found, {}))
        self.assertEqual(self.closes(), ["%5"], "the other story goes in the same tick")
        self.assertEqual(self.killed, [1001, 1001])

    def test_closable_why_names_what_keeps_each_idle_pane(self):
        self.slice_done(nxt="s2")
        self.successor(2)
        self.session(9, status="idle", idle_for=60, name="st-report")
        self.window("@2", "adhoc")
        self.session(3, status="idle", idle_for=60 * 60, name="one-off")
        self.window("@3")
        self.session(4, status="idle", name="mine")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.ft.main(["closable", "--why"])
        self.assertEqual(out.getvalue().splitlines(), [
            "work:w.1 %1 s1 · pane: would close (successor s2 runs) · story: s2 (%2) at work",
            "work:w.9 %9 st-report · pane: the story's reporter · story: s2 (%2) at work",
            "work:w.3 %3 one-off · pane: no story mark",
            "work:w.4 %4 mine · pane: no story mark"])
        self.assertEqual((self.killed, [a for a in self.writes if a[0] in ("kill-pane", "send-keys")]), ([], []))
        self.rows[1]["status"] = "idle"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.ft.closable(why=True)
        self.assertIn("work:w.2 %2 s2 · pane: no close recorded · story: its reporter has written no final report since "
                      "the last close\n", out.getvalue())
        self.assertEqual([a for a in self.writes if a[0] in ("kill-pane", "send-keys")], [], "a dry run rings no reporter")

    def test_a_thread_of_a_remote_control_bridge_is_the_session_of_no_pane(self):
        """A Projects thread runs under `claude remote-control`, and that bridge in a pane: the
        tick took the thread for the pane's session, counted it there, listed it there and, once
        its close was recorded, ended it and closed the pane of its bridge. Staged as `ps` shows
        it: the pane's shell, the bridge under it, the thread under the bridge, and beside them a
        session that is no thread, found through its shell as before."""
        bridge, sdk = "claude remote-control --name demo", "claude --print --sdk-url wss://example.test/v1/session/abc"
        thread = self.slice_done(1, nxt="s2", name="demo")
        self.pane_list[-1][0] = "9000"  # the pane's process is the shell the bridge was started in
        self.successor()
        self.pane_list[-1][0] = "5000"
        table = {9000: (1, "-zsh"), 9001: (9000, bridge), 1001: (9001, sdk), 5000: (1, "-zsh"), 1002: (5000, "claude --model x")}
        read = []
        self.b.processes = lambda: read.append(1) or table

        def placed():
            panes = self.ft.panes()
            return [(p["id"], r["name"]) for p, r in self.ft.placed(self.rows, panes)], {p["id"]: p["slug"] for p in panes}

        self.assertEqual((self.closes(), self.killed), ([], []), "its close is recorded and its successor runs: neither it nor the pane goes")
        self.assertEqual(len(read), 1, "the processes are read once a pass, not once a session")
        self.assertEqual(placed(), ([("%2", "s2")], {"%1": "st", "%2": "st"}))
        self.b.keep(lambda doc: doc["sessions"].update({thread: {"backend": "remote", "place": thread, "story": "", "pid": 1001}}))
        self.assertEqual(placed(), ([("%2", "s2")], {"%1": "st", "%2": "st"}), "its own entry takes no story from the pane")
        for above, own, why in (("node server.js", sdk, "the bridge's flag alone"), (bridge, "claude -p hi", "a bridge above it alone")):
            table.update({9001: (9000, above), 1001: (9001, own)})
            self.assertEqual(placed()[0], [("%2", "s2")], why)
        table.update({9001: (9000, bridge), 1001: (9001, sdk)})
        self.rows[0]["status"] = "waiting"  # at a prompt of its own, which is answered in the app
        self.assertEqual(self.label("@1"), "running", "the tab's word is its other session's")
        self.ft.input = lambda prompt="": ""
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.ft.main(["marks"])
            self.ft.list_sessions()
        self.assertFalse(out.getvalue().startswith("#[reverse]"), "it adds nothing to the count of those that need you")
        self.assertEqual([line.split()[1:3] for line in out.getvalue().splitlines() if line.strip()[:1].isdigit()], [["work:w.2", "s2"]])
        table.update({9001: (9000, "/bin/zsh -c claude"), 1001: (9001, "claude --remote-control --model x")})
        self.assertEqual(placed()[0], [("%1", "demo"), ("%2", "s2")], "no sign: a session in a pane is found as before")


class Replies(Labels):
    """autoclose_reply=: a story's or the adhoc tab's session goes once its newest real reply ends
    on a line the pattern matches whole and it has sat idle autoclose_idle minutes with no
    background work open. Each session here started 2 hours ago."""
    note, closes = Closer.note, Closer.closes

    def setUp(self):
        super().setUp()
        (self.tmp / "handoff.conf").write_text(f"driver=tmux\nautoclose=on\nautoclose_reply={REPLY}\n")
        self.killed = []
        self.ft.terminate = lambda pid: self.killed.append(pid) or True
        self.window("@2", "adhoc")
        self.log = self.tmp / "flowkit" / "autoclosed.log"

    def talk(self, n=1, *lines, name="", idle=40 * 60, **kw):
        """Session n, idle, its transcript the lines given: by default a prompt and a reply that ends
        on the line, written `idle` seconds ago."""
        sid = self.session(n, status=kw.pop("status", "idle"), idle_for=idle, name=name or f"one-{n}", **kw)
        self.rows[-1]["cwd"] = str(self.tmp)
        self.transcript(n, *(lines or (asked(idle + 120), said(idle + 60))), idle=idle)
        return sid

    def test_a_reply_that_ends_on_the_line_closes_its_session_and_says_so(self):
        sid = self.talk(1)
        self.assertEqual(self.closes(), ["%1"])
        self.assertEqual(self.killed, [1001])
        line = self.log.read_text()
        self.assertRegex(line, rf"^\d{{4}}-\d\d-\d\d \d\d:\d\d · one-1 · {sid} · its last reply ended on \*\*Close:\*\* safe, "
                               rf"idle 40 min · cd {self.tmp} && claude --resume {sid}\n$")
        del self.rows[0], self.pane_list[0]  # gone
        self.window("@1", "st")
        self.note("# st")
        sid = self.talk(2, name="st-s4")
        self.rows[-1]["cwd"] = "/Users/me/gone"
        self.assertEqual(self.closes(), ["%2"])
        self.assertTrue(self.log.read_text().splitlines()[-1].endswith(f"claude --resume {sid} · its folder is gone"))
        self.assertRegex((self.tmp / "stories" / "st.md").read_text(),
                         r"\n> autoclosed st-s4 · \d{4}-\d\d-\d\d \d\d:\d\d · its last reply ended on \*\*Close:\*\* safe, idle 40 min\n$")

    def test_unset_or_broken_the_line_closes_nothing(self):
        self.talk(1)
        for conf in ("driver=tmux\nautoclose=on\n", "driver=tmux\nautoclose=on\nautoclose_reply=(\n",
                     f"driver=tmux\nautoclose_reply={REPLY}\n"):
            (self.tmp / "handoff.conf").write_text(conf)
            self.assertEqual(self.closes(), [], conf)
        self.assertFalse(self.log.exists())

    def test_the_line_is_matched_whole(self):
        for text in ("Close: safe once you've uploaded", "Close: safe to leave running", "keep it. Close: safe",
                     "Close: safe\n\nOne more thing."):
            self.setUp()
            self.talk(1, asked(3000), said(2900, f"TEXT\n{text}"))
            self.assertEqual(self.closes(), [], text)
        self.setUp()
        self.talk(1, asked(3000), said(2900, "TEXT\n\nClose: safe.\n  \n"))
        self.assertEqual(self.closes(), ["%1"])

    def test_what_keeps_a_session_open(self):
        def case(why, **kw):
            self.setUp()
            arrange = kw.pop("then", None)
            if "story" in kw:
                self.window("@3", kw.pop("story"), hold=kw.pop("hold", ""))
            self.talk(1, **kw)
            if arrange:
                arrange()
            self.assertEqual(self.closes(), [], why)
            self.assertEqual(self.killed, [], why)
        case("a reporter", name="st-report", story="st")
        case("a coordinator", name="coord-7")
        case("a window of your own", story="")
        case("a held tab", story="st", hold="1")
        case("waiting on you", status="waiting")
        case("at work", status="busy")
        case("in error", retry=True)
        case("at a usage limit", retry={"kind": "rate_limit"})
        case("idle under 30 minutes", idle=20 * 60)
        case("a launch typed into it", then=lambda: self.pane_list[-1].__setitem__(13, str(int(time.time()))))
        case("you are out and reachable", then=lambda: (self.tmp / "awake").touch())
        case("you looked at it", then=lambda: self.clients.update({"%1": time.time() - 25 * 60}))
        case("no transcript", then=lambda: next((self.tmp / "projects").glob("*/*.jsonl")).unlink())
        sid = f"{1:08d}-0000-0000-0000-000000000000"
        case("its devices wait for your test", then=lambda: self.lease(sid, phase="ready", readyUntil=time.time() + 60))
        case("you test on its devices", then=lambda: self.lease(sid, phase="testing"))
        for holder, says in (("another", {"phase": "testing"}), (sid, {"phase": "ready", "readyUntil": time.time() - 60}), (sid, {})):
            self.setUp()
            self.talk(1)
            self.lease(holder, **says)
            self.assertEqual(self.closes(), ["%1"], "another session's test, a wait that is over, no test at all")
        self.setUp()
        (self.tmp / "handoff.conf").write_text(f"driver=tmux\nautoclose=on\nautoclose_reply={REPLY}\nautoclose_idle=15\n")
        self.talk(1, idle=20 * 60)
        self.clients.update({"%1": time.time() - 16 * 60, "%9": time.time()})
        self.assertEqual(self.closes(), ["%1"], "autoclose_idle=15: idle 20 minutes, its terminal used 16 minutes ago")

    def test_an_older_reply_does_not_count_after_a_prompt_an_interrupt_or_an_error(self):
        peer = {"isMeta": True, "origin": {"kind": "peer", "from": "uds:/tmp/x.sock", "name": "peer-session"}}
        for after in ([asked(2500)],
                      [asked(2500), {"type": "user", "timestamp": at(2490), "isSidechain": False,
                                     "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}],
                      [asked(2500), said(2490, "You've hit your weekly limit · resets 2am (UTC)", stop="stop_sequence",
                                         model="<synthetic>", isApiErrorMessage=True)],
                      [asked(2500, "Another Claude session sent a message:\n<cross-session-message>TEXT</cross-session-message>", **peer)],
                      [{"type": "attachment", "timestamp": at(2500), "isSidechain": False, "attachment": {
                          "type": "queued_command", "prompt": "TEXT", "commandMode": "prompt", "origin": {"kind": "human"}}}],
                      [said(2500, "TEXT", stop="tool_use")]):
            self.setUp()
            self.talk(1, asked(3000), said(2900), *after)
            self.assertEqual(self.closes(), [], after[-1])
            self.setUp()
            self.talk(1, asked(3000), said(2900), *after, said(2400, "TEXT\nClose: safe"))
            self.assertEqual(self.closes(), ["%1"], after[-1])

    def test_a_compaction_after_the_reply_leaves_it_standing(self):
        self.talk(1, asked(3000), said(2900), *compacted(2800))
        self.assertEqual(self.closes(), ["%1"], "no one typed the summary")
        self.setUp()
        self.talk(1, asked(3000), said(2900), *compacted(2800), asked(2700))
        self.assertEqual(self.closes(), [], "a prompt after it still does")

    def test_background_work_keeps_its_session_until_it_ends(self):
        event = 'Monitor event: "TEXT"'
        wakeup = [used(3000, "ScheduleWakeup", "toolu_w1", delaySeconds=3600, prompt="TEXT", reason="TEXT"), got(3000, "toolu_w1")]
        for started, after, goes in (
                (monitor(3000, "bm1"), [], False),
                (monitor(3000, "bm1"), [notified(2800, "bm1", summary=event, event="TEXT")], False),
                (monitor(3000, "bm1"), [notified(2800, "bm1", "completed", 'Monitor "TEXT" stream ended')], True),
                (monitor(3000, "bm1"), [notified(2800, "bm1", "failed", 'Monitor "TEXT" script failed (exit 1)')], True),
                (monitor(3000, "bm1"), [notified(2800, "bm1", "killed", 'Monitor "TEXT" stopped', how="queue")], True),
                (monitor(3000, "bm1"), [notified(2800, "bm1", summary=event, event="[Monitor expired after 30m with no events.]")], True),
                (monitor(3000, "bm1"), stopped(2800, "bm1"), True),
                (bash(3000, "bb1"), [], False),
                (bash(3000, "bb1"), [notified(2800, "bb1", "failed", 'Background command "TEXT" failed with exit code 1')], True),
                (bash(3000, "bb1", moved=True), [], False),
                (bash(3000, "bb1", moved=True), [notified(2800, "bb9", "completed")], False),
                (bash(3000, "bb1", moved=True), stopped(2800, "bb1"), True),
                (bash(3000, "bb1", moved=True), [notified(2800, "bb1", "stopped", how="queued")], True),
                (agent(3000, "a1"), [], False),
                (agent(3000, "a1"), [notified(2800, "a1", "completed", 'Agent "TEXT" is waiting on its own background work',
                                              how="queued")], False),
                (agent(3000, "a1"), [notified(2800, "a1", "completed", 'Agent "TEXT" finished')], True),
                (forked(3000, "a2"), [], False),
                (forked(3000, "a2"), [notified(2800, "a2", "completed", 'Agent "TEXT" finished', how="queue")], True),
                (forked(3000, "a2", background=False), [], True),
                (resumed(3000, "a3"), [], False),
                (resumed(3000, "a3"), [notified(2800, "a3", "completed", 'Agent "TEXT" finished', how="queue")], True),
                (workflow(3000, "w1"), [], False),
                (workflow(3000, "w1"), [notified(2800, "w1", "completed", 'Workflow "TEXT" completed', how="queue")], True),
                (workflow(3000, "w1"), stopped(2800, "w1"), True),
                (cron(3000, "c1"), [], False),
                (cron(3000, "c1"), stopped(2800, "c1", "CronDelete"), True),
                (cron(3000, "c1", recurring=False, fires=600), [], False),
                (cron(3000, "c1", recurring=False, fires=-600), [], True),
                (wakeup, [], False),
                (wakeup, [used(2800, "ScheduleWakeup", "toolu_w2", stop=True), got(2800, "toolu_w2")], True)):
            self.setUp()
            self.talk(1, asked(3100), *started, *after, said(2700))
            self.assertEqual(self.closes(), ["%1"] if goes else [], (started[0]["message"]["content"][0]["name"], after))

    def test_a_wakeup_ends_when_its_time_has_passed(self):
        self.talk(1, asked(3100), used(3000, "ScheduleWakeup", "toolu_w1", delaySeconds=1200, prompt="TEXT", reason="TEXT"),
                  got(3000, "toolu_w1"), said(2900))
        self.assertEqual(self.closes(), ["%1"])

    def test_work_from_before_the_process_start_is_ignored(self):
        self.talk(1, *monitor(3 * 3600, "bm1"), *bash(3 * 3600, "bb1", moved=True), asked(3100), said(3000))
        self.assertEqual(self.closes(), ["%1"], "started by the process before this one: it went with it")
        self.setUp()
        self.talk(1, *monitor(90 * 60, "bm1"), asked(3100), said(3000))
        self.assertEqual(self.closes(), [])

    def test_a_reply_from_before_the_process_start_does_not_count(self):
        self.talk(1, asked(3 * 3600), said(3 * 3600 - 60))
        self.assertEqual(self.closes(), [], "the session was taken up again since and has not replied")

    def test_closable_why_names_what_keeps_each_pane_from_its_reply_line(self):
        self.talk(1)
        self.talk(2, asked(3000), said(2900, "Close: safe once you've uploaded"))
        self.talk(3, *monitor(3000, "bm1"), asked(2900), said(2800))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.ft.main(["closable", "--why"])
        self.assertEqual(out.getvalue().splitlines(), [
            "work:w.1 %1 one-1 · pane: no story mark · reply: would close",
            "work:w.2 %2 one-2 · pane: no story mark · reply: its last reply ends on: Close: safe once you've uploaded",
            "work:w.3 %3 one-3 · pane: no story mark · reply: background work open: monitor bm1"])
        self.assertEqual((self.killed, self.log.exists()), ([], False))
        (self.tmp / "handoff.conf").write_text("driver=tmux\nautoclose=on\nautoclose_reply=(\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.ft.closable(why=True)
        self.assertEqual(out.getvalue().splitlines()[0], "autoclose_reply is no pattern Python reads: (")


class Transcripts(unittest.TestCase):
    """scripts/transcripts.py: the reader the reply line's close asks."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.tx = load().transcripts()
        self.path = self.tmp / "t.jsonl"
        self.path.write_text("".join(json.dumps(line) + "\n" for line in (
            asked(7200), said(7100, "old"), {"type": "api-request-blob", "message": {"content": [{"type": "text", "text": "TEXT"}]}},
            asked(600), said(500, "TEXT\nClose: safe"))))

    def test_only_the_lines_since_the_start_are_read_from_the_end_back(self):
        self.tx.CHUNK = 64
        rows = self.tx.since(self.path, time.time() - 3600)
        self.assertEqual([r["type"] for r in rows], ["user", "assistant"])
        self.assertEqual(self.tx.reply(rows), "TEXT\nClose: safe")
        self.assertEqual(len(self.tx.since(self.path, 0)), 5)

    def test_what_was_found_is_kept_by_path_size_mtime_and_start(self):
        cache, read = self.tmp / "flowkit" / "transcripts.json", []
        since = self.tx.since
        self.tx.since = lambda path, start: read.append(start) or since(path, start)
        start = time.time() - 3600
        first = self.tx.look(self.path, start, cache)
        self.assertEqual((first["line"], first["work"]), ("Close: safe", []))
        self.assertEqual(self.tx.look(self.path, start, cache)["line"], "Close: safe")
        self.assertEqual(len(read), 1, "the same file and start: read once")
        self.tx.look(self.path, start - 60, cache)
        with self.path.open("a") as f:
            f.write(json.dumps(asked(10)) + "\n")
        self.assertEqual(self.tx.look(self.path, start - 60, cache)["line"], "")
        self.assertEqual(len(read), 3)
        self.assertIsNone(self.tx.look(self.tmp / "gone.jsonl", start, cache))
        known = json.loads(cache.read_text())
        known[str(self.path)]["reader"] = self.tx.READER - 1
        cache.write_text(json.dumps(known))
        self.tx.look(self.path, start - 60, cache)
        self.assertEqual(len(read), 4, "an entry another version of the reader wrote is read again")

    def test_the_calls_that_run_have_the_title_they_gave_themselves(self):
        begun = lambda ago, tid, **given: {"type": "call-started", "timestamp": at(ago), "toolUseId": tid, "name": "Bash", "input": given}
        rows = [used(900, "Bash", "t1", command="make all", description="Build it all"), got(890, "t1", backgroundTaskId="b1"),
                used(880, "Bash", "t2", command="make test"), got(700, "t2", backgroundTaskId="b2", timedOutAfterMs=120000),
                used(690, "Agent", "t3", description="Review the diff", prompt="TEXT"), got(689, "t3", isAsync=True, agentId="a3"),
                used(600, "SendMessage", "t4", to="a3", summary="Go on"), got(599, "t4", resumedAgentId="a3"),
                used(590, "SendMessage", "t5", to="a5", summary="Go on"), got(589, "t5", resumedAgentId="a5"),
                *workflow(580, "w6"), used(570, "Skill", "t7", skill="code-review"), got(569, "t7", status="forked", agentId="a7"),
                *monitor(560, "m8"), used(550, "Read", "t9", file_path="TEXT"), got(549, "t9", type="text")]
        tasks, running = self.tx.calls(rows)
        self.assertEqual({k: (c["tool"], c["title"], c["command"]) for k, c in tasks.items()}, {
            "b1": ("Bash", "Build it all", "make all"), "b2": ("Bash", "", "make test"), "a3": ("Agent", "Review the diff", ""),
            "a5": ("SendMessage", "Go on", ""), "w6": ("Workflow", "TEXT", ""), "a7": ("Skill", "code-review", ""),
            "m8": ("Monitor", "TEXT", "echo hi")}, "an agent taken up again keeps its title")
        self.assertEqual(running, [])
        two = [used(60, "Bash", "t20", command="ls", description="List"), used(60, "Bash", "t21", command="sleep 9", description="Wait"), got(59, "t20")]
        titles = lambda lines: [c["title"] for c in self.tx.calls(lines)[1]]
        self.assertEqual(titles(two), ["Wait"], "two calls of one message, one still running")
        self.assertEqual(titles([begun(60, "t21", command="sleep 9", description="Wait")]), ["Wait"], "it started before its message was written")
        self.assertEqual(titles([{**row, "isSidechain": True} for row in two]), ["Wait"], "a subagent's own transcript")
        later = used(50, "Bash", "t22", command="pwd", description="Where")
        later["message"]["id"] = "msg_02TOOL"
        self.assertEqual(titles([*two, later]), ["Where"], "the model wrote on: the call before is over, its result never written")
        self.assertEqual(titles([*two, asked(50, "[Request interrupted by user for tool use]")]), [])

if __name__ == "__main__":
    unittest.main()
