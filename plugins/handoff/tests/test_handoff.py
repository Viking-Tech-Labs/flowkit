"""Run with `python3 -m unittest discover plugins/handoff/tests`. Each test gets its own config
dir and temp dir, a stub `claude` that serves a session list and a usage answer and records what
else it was called with, and a stub `tmux` that serves a pane list, so nothing reaches a real
session or the user's files."""
import contextlib
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import plistlib
import pty
import re
import select
import signal
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

PLUGIN = Path(__file__).resolve().parent.parent
HANDOFF = PLUGIN / "scripts" / "handoff.py"
AWAY_BIN = PLUGIN / "bin" / "flowkit-away"
SPAWN_BIN = PLUGIN / "bin" / "flowkit-spawn"
SESSION_BIN = PLUGIN / "bin" / "flowkit-session"
PARTS = "\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d."  # a step's four, which record wants


class Handoff(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "bin").mkdir()
        (self.tmp / "claude").mkdir()
        (self.tmp / "home").mkdir()  # never the user's own: a refresh copies the kit's commands into ~/.local/bin
        self.calls = self.tmp / "calls"
        self.flag = self.tmp / "claude" / "away"
        # the suite may run inside a session: a test that wants Claude Code's variable sets it (tell's sender)
        self.env = {**{k: v for k, v in os.environ.items() if k != "CLAUDECODE"}, "HOME": str(self.tmp / "home"),
                    "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"), "TMPDIR": str(self.tmp),
                    "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}"}
        # the Chrome question was answered once, as on a machine in use: a launch asks claude nothing about it
        (self.tmp / "claude" / ".claude.json").write_text('{"claudeInChromeDefaultEnabled": false}')
        self.agents([])
        self.panes("")
        self.addCleanup(lambda: self.flag.unlink(missing_ok=True))  # the waiter a test's `away` started ends with it

    def agents(self, rows):
        (self.tmp / "agents.json").write_text(json.dumps(rows))
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then cat {self.tmp / 'agents.json'}; "
                        f"elif [ \"$1\" = -p ]; then echo probe >> {self.tmp / 'probes'}; "
                        f"cat {self.tmp / 'usage.jsonl'}; "
                        f"else echo \"$@\" >> {self.calls}; fi\n")
        stub.chmod(0o755)

    def panes(self, text):
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = list-panes ]; then printf '%s\\n' '{text}'; "
                        f"else echo tmux \"$@\" >> {self.calls}; fi\n")
        stub.chmod(0o755)

    def handoff(self, *args, stdin=""):
        return subprocess.run(["python3", str(HANDOFF), *args], input=stdin, capture_output=True,
                              text=True, env=self.env)

    def away(self, *args):
        return subprocess.run(["python3", str(AWAY_BIN), *args], capture_output=True, text=True, env=self.env)

    def mark(self, sid):
        """Where the hooks keep a session's state, the typed stamp in it."""
        path = self.tmp / "claude" / "flowkit" / "context" / f"{sid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def gate(self, sid=None):
        data = {"tool_name": "AskUserQuestion", **({"session_id": sid} if sid else {})}
        out = self.handoff("question-gate", stdin=json.dumps(data)).stdout
        return json.loads(out)["hookSpecificOutput"] if out else None

    def set_flag(self, at, by=None, written=None):
        """The away flag taking effect at epoch `at` (by `away --by <by>`; without: written raw, its
        stamp alone), its file written at `written` (default now)."""
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(at))
        self.flag.write_text(f"{stamp}\nby: {by}\nset: {stamp}\n" if by else f"{stamp}\n")
        if written is not None:
            os.utime(self.flag, (written, written))
        return stamp

    def test_question_gate_follows_the_flag(self):
        self.assertIsNone(self.gate())
        self.flag.write_text("2026-10-18 23:10\n")
        out = self.gate()
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("since 2026-10-18 23:10", out["permissionDecisionReason"])
        self.assertIn('"(auto)"', out["permissionDecisionReason"])
        old = time.time() - 13 * 3600
        os.utime(self.flag, (old, old))
        self.assertIsNone(self.gate())

    def test_state_prints_the_chain_end_of_the_conf(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        conf = self.tmp / "flowkit" / "handoff.conf"
        conf.parent.mkdir()
        state = lambda: self.handoff("state", str(self.tmp / "data"), str(repo)).stdout
        self.assertIn("chain-end: mr-ready (each slice pushes its green commits, the first push opens a Draft MR; "
                      "the last slice pushes, registers the watch and closes: the watch takes the MR out of Draft on "
                      "green, a red pipeline gets one fix slice, no merge)", state())
        conf.write_text("driver=tmux\nchain_end=merge\n")
        self.assertIn("chain-end: merge (each slice pushes", state())
        conf.write_text("chain_end=ship\n")
        self.assertIn("chain-end: ship (not one of branch, draft-mr, mr-ready, merge)", state())

    def test_state_prints_the_report_to_of_the_conf(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        conf = self.tmp / "flowkit" / "handoff.conf"
        conf.parent.mkdir()
        state = lambda: self.handoff("state", str(self.tmp / "data"), str(repo)).stdout
        self.assertIn("report-to: off\n", state())
        conf.write_text("driver=tmux\nreport_to=on\n")
        self.assertIn("report-to: on\n", state())
        conf.write_text("report_to=billing-hub\n")
        self.assertIn("report-to: billing-hub\n", state())

    def test_self_reads_the_sessions_file_then_the_agents_list(self):
        sessions = self.tmp / "claude" / "sessions"
        sessions.mkdir()
        (sessions / "4242.json").write_text(json.dumps({"pid": 4242, "sessionId": "sid-1", "name": "billing-s2"}))
        self.env["CLAUDE_PID"] = "4242"
        self.assertEqual(self.handoff("self").stdout, "name: billing-s2\nid: -\nsession: sid-1\n")
        self.env["CLAUDE_PID"] = "4243"
        out = self.handoff("self")
        self.assertEqual(out.returncode, 4)
        self.assertIn("name it with /rename", out.stderr)
        self.agents([{"kind": "interactive", "name": "billing-hub", "pid": os.getpid(), "sessionId": "sid-2"}])
        self.assertEqual(self.handoff("self").stdout, "name: billing-hub\nid: -\nsession: sid-2\n",
                         "the agents row of a parent pid, when the sessions file has no name")

    def test_save_prompt_puts_the_report_to_line_in_the_header(self):
        store = self.tmp / "claude" / "spawned"
        brief = "Repo: /r   Session: s2   Story: billing\nModel: opus\n\nToday: review it\n"
        out = self.handoff("save-prompt", "s2", "--report-to", "billing-hub", stdin=brief)
        self.assertEqual(out.stdout, f"{store / 's2.md'}\n")
        with_line = "Repo: /r   Session: s2   Story: billing   Report-to: billing-hub\nModel: opus\n\nToday: review it\n"
        self.assertEqual((store / "s2.md").read_text(), with_line)
        self.handoff("save-prompt", "s3", "--report-to", "billing-hub", stdin="review the branch\n")
        self.assertEqual((store / "s3.md").read_text(), "Report-to: billing-hub\n\nreview the branch\n")
        for text in (with_line, 'Task\n\nREPORTING: SendMessage to "hub" when DONE\n'):
            self.handoff("save-prompt", "s4", "--report-to", "other", stdin=text)
            self.assertEqual((store / "s4.md").read_text(), text, "a prompt that already reports is left as it is")
        self.handoff("save-prompt", "s5", stdin=brief)
        self.assertEqual((store / "s5.md").read_text(), brief, "without the option, nothing is added")

    def test_save_prompt_keeps_a_command_prompt_to_its_one_line(self):
        store = self.tmp / "claude" / "spawned"
        out = self.handoff("save-prompt", "s2", "--report-to", "billing-hub", stdin="/implement-story 1526354\n")
        self.assertEqual((out.returncode, out.stdout), (0, f"{store / 's2.md'}\n"))
        self.assertEqual((store / "s2.md").read_text(), "/implement-story 1526354\n", "no Report-to line in a command")
        self.assertIn("Report-to: billing-hub into the brief", out.stderr)
        out = self.handoff("save-prompt", "s3", stdin="/implement-story 1526354\n\nRepo: /r   Session: s3\n")
        self.assertNotEqual(out.returncode, 0, "a brief after the command would reach it as arguments")
        self.assertFalse((store / "s3.md").exists())

    def test_chain_end_lives_in_the_story_header(self):
        story = self.tmp / "claude" / "stories" / "my-story.md"
        self.assertEqual(self.handoff("chain-end", "My Story").stdout, "none\n")
        self.assertFalse(story.exists(), "reading writes nothing")
        line = self.handoff("chain-end", "My Story", "mr-ready").stdout.strip()
        self.assertTrue(line.startswith("Chain end: mr-ready — each slice pushes its green commits"), line)
        self.assertEqual(story.read_text(), f"# my-story\n{line}\n")
        self.assertEqual(self.handoff("chain-end", "my-story").stdout.strip(), line[len("Chain end: "):])
        self.handoff("record", "my-story", stdin="## s1 · 2026-10-27 12:00\nSession: x · Repo: /r\nNext: none\n")
        self.handoff("chain-end", "my-story", "push, MR ready,\nno merge")
        text = story.read_text()
        self.assertEqual(text.splitlines()[:2], ["# my-story", "Chain end: push, MR ready, no merge"])
        self.assertEqual(text.count("Chain end:"), 1, "the header line is replaced, never doubled")
        self.assertIn("\n## s1 · 2026-10-27 12:00\nSession: x · Repo: /r\nNext: none\n", text)
        self.assertEqual(self.handoff("chain-end", "my-story", "   ").returncode, 1)

    def test_the_close_writes_a_step_in_four_parts_and_marks_a_message(self):
        """Decisions 147, 149, 164 and 167: the close skill, which closes follow, writes each FOR ME step as its one plain
        line and its four labelled parts, What to expect: last and saying what follows, and a text to send a person
        with `(message to <Name>)`, which the board reads."""
        skill = " ".join((PLUGIN / "skills" / "close" / "SKILL.md").read_text().split())
        for words in ("`What happened:`", "`Why you:`", "`What to do:`", "`What to expect:`", "`(message to <Name>)`",
                      "a step that unblocks more work names what follows it here", "`What to expect:` comes last",
                      "no path, no command, no reason in brackets and no session's name"):
            self.assertIn(words, skill)
        self.assertLess(skill.index("`What to do:`"), skill.index("`What to expect:`"))

    def test_the_close_sends_a_relay_itself_and_ticks_a_step_it_did(self):
        """Decisions 181, 188 and 191: a step never tells the user to tell a session; the closing session sends it with
        `tell` and lists it under DONE, an approval stays a step, the reporter sends nothing, the walkthrough sends it
        itself; conditions, habits and standing options are no steps while an optional step is one; a session ticks a
        step whose whole action it did, and none with a part left for the user."""
        def text(*path):
            return " ".join(PLUGIN.joinpath(*path).read_text().split())
        skill = text("skills", "close", "SKILL.md")
        for words in ("A step never tells the user to tell, ask, say to or type into a session, a coordinator or a pane",
                      "A step may still ask for a slash command, a shell command, an answer to a question a session asks "
                      "there, the app's Done, Tell, or a message to a person",
                      "A condition on someone's answer, a habit and a standing option are no steps either; an optional step "
                      "is one, and says so", "`flowkit-board tick <key>`", "a step with any part left for the user is never "
                      "ticked by a session", "one whose line or What to do tells the user to tell a session something",
                      "a `(message to <Name>)` step whose What to do names no saved text",
                      "`flowkit-session tell <session> \"<text>\"`, the text ending \"no reply needed\"",
                      "Send it by `tell` alone, never by `flowkit-session type` or `hand`", "It stands under DONE as \"Told "
                      "<name>: …\"; when `tell` refuses it (not exit 0), under OPEN", "An approval (a merge, a release, a "
                      "production command) is never sent so: it stays a FOR ME step", "Any other note for a peer"):
            self.assertIn(words, skill)
        reporter = text("scripts", "reporter.md")
        for words in ("stays out too: you send nothing, so name it under OPEN, for the coordinator that reads this report",
                      "An approval (a merge, a release, a production command) stays a step",
                      "and one that tells the user to tell a session something, and names the step"):
            self.assertIn(words, reporter)
        self.assertNotIn("names no saved text", reporter, "a final report's copied message step is not refused")
        walk = text("scripts", "todo-walk.md")
        self.assertIn("send it yourself with `flowkit-session tell <session> \"<text>\"`", walk)
        self.assertIn("An approval (a merge, a release, a production command) is theirs: you never send it", walk)

    def test_the_texts_hold_a_start_behind_a_to_do_and_hand_out_no_launch_line(self):
        """Decisions 211, 213, 214 (217) and 218: what a session is told to write keeps a saved session's start behind the
        to-do it waits for, gives the user no line that starts one, and asks for a refused command before the close."""
        def text(*path):
            return " ".join(PLUGIN.joinpath(*path).read_text().split())
        skill = text("skills", "close", "SKILL.md")
        for words in ("`Starts: <name>`, that one session's name with nothing after it", "`Approve <name> at <model>/<effort>.`",
                      "No step tells the user to start or resume a session or to add a watch, and none holds a line that does",
                      "The launch line, which stands in the story record alone (step 10), is",
                      "is marked done with `flowkit-start done <key>` instead, which starts that session and ticks the step, and only "
                      "where the thing has happened or the user said so in this session",
                      "`Waits: your word: <what they said>`", "Something must hold the start, or `record` refuses the close",
                      "**A command auto mode refused** that the work still needs is asked for before this close, never in it: make that "
                      "call once more as the last of your turn", "hands the command to the next session",
                      "--check \"grep -q '^## <session> · ' ~/.claude/stories/<its story>.md || exit 2\""):
            self.assertIn(words, skill)
        for words in ("launch line under FOR ME", "under FOR ME as the step that starts", "a launch line given before",
                      "launch line go to the user"):
            self.assertNotIn(words, skill)
        template = text("skills", "close", "prompt-template.md")
        self.assertIn("A command auto mode refuses that the work still needs is the last call of your turn, before the close", template)
        self.assertIn("[Refused: `<the command, whole>`, by auto mode: <its reason>;", template)
        reporter = text("scripts", "reporter.md")
        for words in ("Copy that line with the rest, last and alone on its line", "Name every saved session that no step holds",
                      "Never write a step that starts or resumes a session", "A section `queue-<id>`"):
            self.assertIn(words, reporter)
        # the step it shows as an example is one `record` takes
        shown = PLUGIN.joinpath("scripts", "reporter.md").read_text()
        shown = re.search(r"^      1\. Approve .*?\n\n", shown, re.M | re.S).group(0)
        handoff = self.module()
        report = "## Final report · 2026-12-19 10:00\nFOR ME\n" + re.sub(r"^      ", "", shown, flags=re.M)
        self.assertIsNone(handoff.steps_unwhole(report) or handoff.relay_in_for_me(report) or handoff.launch_in_for_me(report))
        step, = handoff.story_read(report.encode())["sections"][0]["forMe"]
        self.assertEqual(handoff.STEP_STARTS.search(step).group(1), "st-s3")
        walk = text("scripts", "todo-walk.md")
        self.assertIn("is marked done with `flowkit-start done <key>` in place of `apply`", walk)
        self.assertIn("`flowkit-start discard <session> --why \"dropped in the walkthrough\"`", walk)
        self.assertIn("Drop: the same with `\"do\": \"drop\"` and `\"why\": \"<why it is out of date, one line>\"`", walk, "the board refuses a session's drop without one")
        self.assertIn("Both are an answer in this reply, never a FOR ME step", text("skills", "spawn", "SKILL.md"))

    def test_record_wants_a_close_heading_then_rings_in_one_call(self):
        story = self.tmp / "claude" / "stories" / "my-story.md"
        out = self.handoff("record", "my-story", stdin="closed without a heading\nDONE\n- x\n")
        self.assertEqual(out.returncode, 1)
        self.assertIn("## <session name> · YYYY-MM-DD HH:MM", out.stderr)
        self.assertFalse(story.exists(), "a refused record writes nothing")
        self.agents([{"kind": "interactive", "name": "my-story-report", "pid": os.getpid(), "status": "idle"}])
        self.panes(f"{os.getppid()} %7")
        out = self.handoff("record", "my-story", stdin="## s1 · 2026-10-27 12:00\nSession: x · Repo: /r\nNext: none\n")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(story.read_text().startswith("# my-story\n\n## s1 · 2026-10-27 12:00\n"))
        typed = [l for l in self.calls.read_text().splitlines() if "send-keys" in l]
        self.assertEqual(len(typed), 1, typed)
        self.assertRegex(typed[0], r"-t %7 C-u ; send-keys -t %7 -l -- closed s1 ; run-shell sleep 0.5 ; send-keys -t %7 Enter$")

    def test_record_refuses_a_text_for_the_user_left_in_the_session_or_named_and_missing(self):
        stories = self.tmp / "claude" / "stories"
        story, reply = stories / "my-story.md", stories / "my-story.reply.md"
        head = "## s1 · 2026-12-07 10:00\nSession: x · Repo: /r\nNext: none\n"
        for said in ("FOR ME\n1. Paste the Slack reply; the text is in session shareable-links-answer.\n",
                     "DONE\n- the paste-ready Slack reply is in my previous message\n",
                     "**FOR ME:** send the e-mail given in the session\n",
                     f"FOR ME\n1. Paste {reply} into the thread.\n",
                     "FOR ME\n1. Paste my-story.reply.md into the thread.\n"):
            out = self.handoff("record", "my-story", stdin=head + said)
            self.assertEqual(out.returncode, 1, said)
            self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
            self.assertFalse(story.exists(), "a refused record writes nothing")
        said = self.handoff("record", "my-story", stdin=head + "FOR ME\n1. The text is in the session.\n").stderr
        self.assertIn(f"{stories}/my-story.<name>.md", said)
        self.assertIn("or reword a line that is about no such text", said)
        said = self.handoff("record", "my-story", stdin=head + f"FOR ME\n1. Paste {reply}.\n").stderr
        self.assertIn(f"names {reply}, which is not there", said)
        self.assertIn("or leave out the name of a file that is gone", said)
        reply.write_text("Yes, the links last a week.\n")
        # a line with no text in it, and one that names the file the text is in, say nothing of the kind;
        # the test queue is `testq`'s file, gone with its last line, and never a text
        fine = ("DONE\n- the harness lives in the session scratchpad; a key's first characters were printed in this "
                f"session\n- the fault was in the session picker\n- the reply was drafted in this session and written "
                f"to {reply}\n- my-story.tests.md went with its last item ({stories}/my-story.tests.md)\n"
                f"FOR ME\n1. Paste {reply} into the thread.{PARTS}\n2. Read the log in the session's pane.{PARTS}\n"
                "OPEN\n- the earlier answer is in my previous message\nLEFT\n- the notes in docs/notes.v2.md, "
                "other.reply.md\n")
        out = self.handoff("record", "my-story", stdin=head + fine)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(str(reply), story.read_text())

    def test_the_for_me_steps_are_read_as_the_board_reads_them(self):
        """The cases of fixtures/for-me.json, which the board's tests read too: record checks a close
        by the keys the board ticks."""
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        for case in json.loads((PLUGIN / "tests" / "fixtures" / "for-me.json").read_text(encoding="utf-8")):
            story = handoff.story_read(case["story"].encode("utf-8"))
            steps = handoff.story_steps("st", story)
            self.assertEqual([{"key": step["key"], "text": step["text"]} for step in steps], case["steps"], case["case"])
            self.assertEqual([handoff.step_id("st", step["text"]) for step in steps], case["ids"], case["case"])
            if "ticks" in case:  # a Final report's step ticked under the key of the section that wrote it, or no longer as its own (report_ticks)
                handoff.BOARD_TICKS = self.tmp / "board-ticks.json"
                handoff.BOARD_TICKS.write_text(json.dumps(case["ticks"]))
                carried, stale = handoff.report_ticks("st", story, *handoff.board_tick_marks())
                self.assertEqual((sorted(carried), sorted(stale)), (case["reportTicks"], case.get("staleTicks", [])), case["case"])
            if "starts" in case:  # the session each step holds (220), null for none
                self.assertEqual([handoff.step_start(story, step) for step in steps], case["starts"], case["case"])
            if "ties" in case:  # what each step says of others (233)
                self.assertEqual([handoff.step_ties(step["text"]) for step in steps], case["ties"], case["case"])
            if "record" in case:  # what record says of the close's steps (182, 185, 220): null where it records them
                said = handoff.steps_unwhole(case["story"]) or handoff.ties_unread(case["story"]) or handoff.relay_in_for_me(case["story"]) \
                    or handoff.message_unsaved("st", case["story"]) or handoff.launch_in_for_me(case["story"])
                self.assertEqual(said and said[:len(case["record"] or "")], case["record"], case["case"])

    def test_record_refuses_a_for_me_step_an_earlier_close_still_holds_or_one_the_board_would_hide(self):
        story = self.tmp / "claude" / "stories" / "my-story.md"
        ticks = self.tmp / "claude" / "flowkit" / "board-ticks.json"
        story.parent.mkdir(parents=True)
        ticks.parent.mkdir(parents=True)
        earlier = ("# my-story\n\n## s1 · 2026-12-07 10:00\nSession: x · Repo: /r\nNext: started s2\n\nFOR ME\n"
                   "1. Approve the pull request when the review is in.\n2. Run the  Migration.\n\nOPEN\n- nothing\n")
        close = "Session: y · Repo: /r\nNext: none\n\n"
        again = close + f"FOR ME\n1. Approve the pull request when the review is in.{PARTS}\n"

        def record(name, body):
            story.write_text(earlier)
            out = self.handoff("record", "my-story", stdin=f"## {name} · 2026-12-07 11:00\n{body}")
            if out.returncode:
                self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
                self.assertEqual(story.read_text(), earlier, "a refused record writes nothing")
            return out

        self.assertEqual(record("s2", again).returncode, 0, "no ticks' file: nothing can be ticked, nothing is refused")
        for text in (json.dumps({"version": 2, "ticks": {}}), json.dumps({"version": True, "ticks": {}}),
                     json.dumps({"version": 1, "ticks": []}), "{not json"):
            ticks.write_text(text)
            self.assertEqual(record("s2", again).returncode, 0, f"a file the board takes nothing from: {text}")
        ticks.write_text(json.dumps({"version": 1, "ticks": {"my-story|s1|approve the pull request when the review is in.": "yes"}}))
        out = record("s2", again)
        self.assertEqual(out.returncode, 1, "a step that is not ticked, the board's `true`")
        self.assertIn("FOR ME asks again 'Approve the pull request when the review is in.', which the FOR ME of "
                      "s1 · 2026-12-07 10:00 still holds", out.stderr)
        self.assertIn("name it under OPEN, as \"Approve the pull request when the review is in. waits for you: s1's FOR "
                      "ME\"", out.stderr)
        for said in ("FOR ME: approve the pull request  when the review is in.\n",  # one line, case and spacing aside
                     "**FOR ME** - 2. Run the migration.\n",  # one line, its number aside
                     "FOR ME\n- Tick the box.\n3) run the migration.\n"):  # one item of several
            self.assertEqual(record("s2", close + said).returncode, 1, said)
        for said in (f"FOR ME\n1. Approve the pull request now that the review is in.{PARTS}\n",  # in other words: the rule's, not record's
                     "FOR ME - nothing new\nOPEN\n- Approve the pull request when the review is in. waits for you: s1's FOR ME\n"):
            self.assertEqual(record("s2", close + said).returncode, 0, said)
        self.assertEqual(record("Final report", again).returncode, 0, "a final report's list stands for the closes before it")
        watch = ("Watch: pipeline green 10:58 · sha abc1234 · 5 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\n"
                 f"DONE - pipeline green\nFOR ME - 1. Approve the pull request when the review is in.{PARTS}\nLEFT - nothing left\n")
        self.assertEqual(record("app!12", watch).returncode, 0, "a watch's section is not checked for a step asked again")
        ticks.write_text(json.dumps({"version": 1, "ticks": {"my-story|s1|approve the pull request when the review is in.": True}}))
        self.assertEqual(record("s2", again).returncode, 0, "once its step is ticked, the same line asks it anew")
        for name in ("s1", "s1 (re-pointed to main)"):  # a second close of that name: the board would hide it as ticked
            out = record(name, again)
            self.assertEqual(out.returncode, 1, name)
            self.assertIn("under s1, the name of an earlier close whose step of these words is ticked on the board, which "
                          "would hide it as done: reword it", out.stderr)
        self.assertEqual(record("s1", close + f"FOR ME\n1. Approve the pull request again: two commits came after.{PARTS}\n").returncode, 0)
        ticks.write_text(json.dumps({"version": 1, "ticks": {}}))
        earlier += "\n## Final report · 2026-12-07 10:30\n\nFOR ME\n1. Run the migration.\n"
        self.assertEqual(record("s2", again).returncode, 0, "a step the newest final report left out is no longer held")
        out = record("s2", close + "FOR ME\n1. Run the migration.\n")
        self.assertEqual(out.returncode, 1)
        self.assertIn("which the FOR ME of Final report · 2026-12-07 10:30 still holds", out.stderr)

    def test_record_takes_a_final_report_only_whole_under_a_heading_the_board_reads(self):
        """A Final report goes through record (the reporter's brief): each FOR ME step its one line and its four
        labels, and a heading the board reads as a final report, `(asked early)` after the time or nothing."""
        story = self.tmp / "claude" / "stories" / "my-story.md"
        whole = ("FOR ME\n1. Merge !12.\n   What happened: the pipeline went green.\n   Why you: a merge is yours.\n"
                 "   What to do: merge https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: a few minutes.\n")

        def record(heading, body):
            before = story.read_text() if story.exists() else None
            out = self.handoff("record", "my-story", stdin=f"{heading}\n{body}")
            if out.returncode:
                self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
                self.assertEqual(story.read_text() if story.exists() else None, before, "a refused record writes nothing")
            return out

        for heading in ("## Final report · 2026-12-07 12:00", "## Final report · 2026-12-07 12:30 (asked early)",
                        "## Final report (asked early) · 2026-12-07 12:40"):
            self.assertEqual(record(heading, whole).returncode, 0, heading)
            self.assertIn(heading, story.read_text())
        self.assertEqual(record("## Final report · 2026-12-07 13:00", "FOR ME - nothing\n").returncode, 0, "no step, nothing to lack")
        for heading in ("## Final report (late) · 2026-12-07 13:00", "## s3 · 2026-12-07 13:00 (asked early)",
                        "## Final report · 2026-12-07 13:00 (early)"):
            self.assertEqual(record(heading, whole).returncode, 1, heading)
        out = record("## Final report · 2026-12-07 13:00", whole.replace("   What to expect: a few minutes.\n", "")
                     + "2. Tap through the new screen.\n")
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME step 1 of the Final report, 'Merge !12.", out.stderr)
        self.assertIn("lacks What to expect:.", out.stderr)
        out = record("## Final report · 2026-12-07 13:00", "FOR ME\n1. Tap through the new screen.\n")
        self.assertIn("FOR ME step 1 of the Final report, 'Tap through the new screen.', lacks What happened:, Why you:, What to do:, "
                      "What to expect:.", out.stderr, "a step of one line, as reporters wrote them")
        out = record("## Final report · 2026-12-07 13:00", "FOR ME\n1. What happened: a. Why you: b. What to do: c. What to expect: d.\n")
        self.assertIn("has no line of its own before its labels", out.stderr)
        out = record("## Final report · 2026-12-07 13:00", "FOR ME\n1. Merge !12.\n   What happened: a.\n   What to expect: d.\n"
                     "   Why you: b.\n   What to do: c.\n")
        self.assertIn("has What to expect: before its last label", out.stderr)

    def test_record_reads_every_close_s_steps_whole_as_a_final_report_s(self):
        """182: a close's FOR ME step is its one line and its four parts, as a final report's (165): one without them is
        refused, named by its number and what it lacks, and nothing is written; a whole one is recorded. A watch's
        section writes its parts already: every one of watch-lines.json passes, and so do the closes of steps.json."""
        story = self.tmp / "claude" / "stories" / "my-story.md"
        head = "## s3 · 2026-12-07 13:00\nSession: y · Repo: /r\nNext: none\n\nFOR ME\n"

        def record(body):
            before = story.read_text() if story.exists() else None
            out = self.handoff("record", "my-story", stdin=head + body)
            if out.returncode:
                self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
                self.assertEqual(story.read_text() if story.exists() else None, before, "a refused record writes nothing")
            return out

        out = record(f"1. Merge !12.{PARTS}\n2. Tap the screen.\n")
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME step 2 of s3, 'Tap the screen.', lacks What happened:, Why you:, What to do:, What to expect:. "
                      "Each step is its one line, a plain sentence, then four lines under it", out.stderr)
        self.assertNotIn("Copy a step whole", out.stderr, "the reporter's words, not a close's")
        out = record("1. Merge !12.\n   What happened: a.\n   Why you: b.\n   What to do: c.\n")
        self.assertIn("FOR ME step 1 of s3, 'Merge !12. What happened: a. Why you: b. What to do: c.', lacks What to expect:.", out.stderr)
        self.assertIn("has What to expect: before its last label",
                      record("1. Merge !12.\n   What happened: a.\n   What to expect: d.\n   Why you: b.\n   What to do: c.\n").stderr)
        self.assertIn("has no line of its own before its labels", record("1. What happened: a. Why you: b. What to do: c. What to expect: d.\n").stderr)
        self.assertEqual(record(f"1. Merge !12.{PARTS}\n2. Tap the screen.{PARTS}\n").returncode, 0)
        self.assertEqual(record("- nothing\n").returncode, 0, "no step, nothing to lack")
        handoff = self.module()
        for case in json.loads((PLUGIN / "tests" / "fixtures" / "watch-lines.json").read_text(encoding="utf-8")):
            for check in (handoff.steps_unwhole(case["section"]), handoff.relay_in_for_me(case["section"]),
                          handoff.message_unsaved("st", case["section"]), handoff.launch_in_for_me(case["section"])):
                self.assertIsNone(check, case["case"])
        world = json.loads((PLUGIN.parent / "board" / "tests" / "fixtures" / "steps.json").read_text(encoding="utf-8"))["lines"]
        for name, lines in world.items():  # its final report goes through record in the board's tests; its closes are older
            if name.startswith("stories/") and name.count(".") == 1:
                text = "\n".join(lines)
                self.assertIsNone(handoff.relay_in_for_me(text) or handoff.message_unsaved("shop", text), name)

    def tied(self):
        """A task whose first close lists four steps, and what `record` makes of a second one's: (its file, what a step's lines
        say, the ids by the first words). `shop` has a step of its own."""
        story = self.tmp / "claude" / "stories" / "st.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        (story.parent / "shop.md").write_text("## shop-s1 · 2026-12-07 09:00\nNext: none\nFOR ME\n1. Pick the colour." + PARTS + "\n")
        mr = "https://gitlab.com/g/p/-/merge_requests"
        earlier = (f"# st\n\n## s1 · 2026-12-07 10:00\nNext: started s2\nMRs: {mr}/12 {mr}/13 https://gitlab.com/g/other/-/merge_requests/13\n\n"
                   "FOR ME\n" + "".join(f"{n}. {line}{PARTS}\n" for n, line in enumerate((
                       "Approve the plan.", "Send Sam the plan", "Send Sam the bill, once.", "Run it: After: the build"), 1)))
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        ids = {line.split()[0] + " " + line.split()[-1]: handoff.step_id("st", line) for line in (
            "Approve the plan.", "Send Sam the plan", "Send Sam the bill, once.", "Run it: After: the build", "Tag the release.", "Say it.")}
        ids["shop"] = handoff.step_id("shop", "Pick the colour.")

        def record(*lines, name="s2", more=""):
            """The lines of the step `Tag the release.` of a close of that name as they stand in the file, or why it was refused."""
            story.write_text(earlier)
            said = "".join(f"\n   {line}" for line in lines)
            out = self.handoff("record", "st", stdin=f"## {name} · 2026-12-07 11:00\nNext: none\nFOR ME\n1. Tag the release.{PARTS}{said}\n{more}")
            if out.returncode:
                self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
                self.assertEqual(story.read_text(), earlier, "a refused record writes nothing")
                return out.stderr
            wrote = story.read_text()[len(earlier):]
            self.assertIn(f"1. Tag the release.{PARTS}\n", wrote, "the step and its parts are as they were")
            return [line.strip() for line in wrote.split("   What to expect: d.\n")[1].split("\n2. ")[0].split("\n") if line.startswith("   ")]

        return record, ids, mr

    def test_record_writes_a_step_another_names_by_its_id_and_a_request_by_its_url(self):
        record, ids, mr = self.tied()
        plan, sam, tag = ids["Approve plan."], ids["Send plan"], ids["Tag release."]
        ticks = self.tmp / "claude" / "flowkit" / "board-ticks.json"  # taken away before a close that names by words a step an earlier one took off
        for wrote, stands in (
                ("Replaces: Approve the plan.", f"Replaces: #{plan} Approve the plan."),
                ("Replaces: 2.  send SAM the plan.", f"Replaces: #{sam} Send Sam the plan"),  # case, spacing, a number, the full stop
                ("Replaces: Approve the", f"Replaces: #{plan} Approve the plan."),  # its beginning, two whole words
                (f"Replaces: #{sam}", f"Replaces: #{sam} Send Sam the plan"),
                (f"After: st#{sam} whatever it said", f"After: #{sam} Send Sam the plan"),
                ("After: Run it", f"After: #{ids['Run build']} Run it:"),  # its one line, up to a word a reader would take
                (f"After: shop#{ids['shop']}", f"After: shop#{ids['shop']} Pick the colour."),
                (f"After: #{ids['shop']}", f"After: shop#{ids['shop']} Pick the colour."),  # an id says whose it is
                ("After: !12", f"After: {mr}/12"),
                ("After: p!12 merges", f"After: {mr}/12"),
                ("After: MR 12 is merged.", f"After: {mr}/12"),
                ("After: http://GitLab.com/g/p/merge_requests/40 lands", f"After: {mr}/40"),
                ("After: Approve", "After: Approve"),  # one word begins no step: words, as written
                ("After: !12 and the review", "After: !12 and the review"),  # no request alone
                ("After: the next release", "After: the next release"),
                ("Unlocks: Send Sam the plan", "Unlocks: Send Sam the plan")):
            ticks.unlink(missing_ok=True)
            self.assertEqual(record(wrote), [stands], wrote)
        # several, in any order, one over two lines and one in bold; a step of the same close, whose own label is in bold
        ticks.unlink(missing_ok=True)
        bold = PARTS.replace("What to expect:", "**What to expect:**")
        self.assertEqual(
            record("Unlocks: the docs", "After: Say it", "**After:** the release notes", "   and the review", "Replaces: Approve the plan",
                   "Replaces: Send Sam the", "  plan", more=f"2. Say it.{bold}\n   After: Send Sam the bill\n"),
            ["Unlocks: the docs", f"After: #{ids['Say it.']} Say it.", "**After:** the release notes", "and the review",
             f"Replaces: #{plan} Approve the plan.", f"Replaces: #{sam} Send Sam the plan"])
        self.assertIn(f"   After: #{ids['Send once.']} Send Sam the bill, once.\n", (self.tmp / "claude" / "stories" / "st.md").read_text())
        # a final report's steps are copies: written as they are
        self.assertEqual(record("Replaces: no such step", "After: Approve the plan", name="Final report"), ["Replaces: no such step", "After: Approve the plan"])
        old = f"Replaces: #{plan} Start it with `claude -n st-s2`"
        self.assertEqual(record(old, name="Final report"), [old], "the words of the step it replaced hand the user nothing to run")
        # a request that this close alone names by its URL
        self.assertEqual(record("After: !77", more=f"\nDONE\n- opened {mr}/77\n"), [f"After: {mr}/77"])
        self.assertNotIn(tag, (self.tmp / "claude" / "stories" / "st.md").read_text())

    def test_record_refuses_a_line_that_names_no_step_two_steps_or_the_step_itself(self):
        record, ids, _ = self.tied()
        for line, why in (
                ("Replaces: the old plan", "no open step that st lists above this close has that line"),
                ("Replaces: Approve", "two whole ones at least"),
                ("Replaces: !12", "no open step that st lists above this close has that line"),
                ("Replaces: Send Sam the", f"its words begin more than one step: #{ids['Send plan']} 'Send Sam the plan', #{ids['Send once.']} 'Send Sam the bill, once.'"),
                ("After: Send Sam", "its words begin more than one step"),
                ("Replaces: Send Sam the pl", "no open step that st lists above this close has that line"),  # whole words
                ("Replaces: Say it", "no open step that st lists above this close"),  # this close's own is not above it
                ("Replaces: #0123456789", "no list of st has a step of that id above this close"),
                ("After: #0123456789", "no list of st has a step of that id"),
                ("After: shop#0123456789", "no list of shop has a step of that id"),
                (f"After: gone#{ids['shop']}", "no list of gone has a step of that id"),
                (f"Replaces: shop#{ids['shop']}", "it names a step of shop, and a step takes the place of one of its own task"),
                ("After: !99", "st names no request of that number by its URL, or two: give its URL"),
                ("After: !13", "st names no request of that number by its URL, or two: give its URL"),
                ("After: Tag the release", "it names the step itself"),
                (f"After: #{ids['Tag release.']}", "it names the step itself"),
                ("After: nothing", "a line that names nothing is left out"),
                ("Replaces: none", "a line that names nothing is left out"),
                ("Unlocks: Nothing.", "a line that names nothing is left out"),
                ("After:", "a line that names nothing is left out")):
            said = record(line, more=f"2. Say it.{PARTS}\n")
            self.assertIsInstance(said, str, line)
            self.assertIn(f"FOR ME step 'Tag the release.' says `{line}{'' if ' ' in line else ' '}`: ", said)
            self.assertIn(why, said, line)
        # at the margin it is no step's line: no reader takes it, so nothing would come of it
        self.assertIn("FOR ME has `Replaces:` at the margin, where no reader takes it", record(more="Replaces: Approve the plan\n"))

    def test_record_refuses_steps_that_would_wait_for_each_other(self):
        record, ids, _ = self.tied()
        say = lambda *lines: f"2. Say it.{PARTS}" + "".join(f"\n   {line}" for line in lines) + "\n"
        round_ = "would wait for itself"
        self.assertIn(round_, record("After: Say it", more=say("After: Tag the release.")))
        self.assertIn(round_, record("Replaces: Approve the plan", "After: Approve the plan"), "the one it replaces is this one now")
        self.assertIn(round_, record("Replaces: Approve the plan", "After: Say it", more=say("After: Approve the plan")), "through the one it replaces")
        self.assertEqual(record("After: Say it", more=say("After: Approve the plan")), [f"After: #{ids['Say it.']} Say it."], "a line of them is none")
        # through a step of another task, by its own line or by what `flowkit-board after` set in its place
        shop, ticks = self.tmp / "claude" / "stories" / "shop.md", self.tmp / "claude" / "flowkit" / "board-ticks.json"
        ticks.parent.mkdir(exist_ok=True)
        text, tag, colour = shop.read_text(), ids["Tag release."], ids["shop"]
        waits, key = f"After: shop#{colour}", "shop|shop-s1|pick the colour."
        shop.write_text(text.rstrip("\n") + f"\n   After: st#{tag} Tag the release.\n")
        self.assertIn(round_, record(waits))
        ticks.write_text(json.dumps({"version": 1, "ticks": {key: True}, "at": {key: 5}}))
        self.assertEqual(len(record(waits)), 1, "ticked: it waits for nothing more")
        after = lambda what, at: {"after": {colour: {"story": "shop", "what": what, "at": at, "by": None}}}
        ticks.write_text(json.dumps({"version": 1, "ticks": {}, **after([], 5)}))
        self.assertEqual(len(record(waits)), 1, "set to wait for nothing")
        shop.write_text(text)
        ticks.write_text(json.dumps({"version": 1, "ticks": {}, **after([f"st#{tag}"], 5)}))
        self.assertIn(round_, record(waits))
        # asked again after a tick: what was set for the to-do before it is over
        shop.write_text(text + "\n## shop-s2 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Pick the colour." + PARTS + "\n")
        ticks.write_text(json.dumps({"version": 1, "ticks": {key: True}, "at": {key: 6}, **after([f"st#{tag}"], 5)}))
        self.assertEqual(len(record(waits)), 1)

    def closing(self):
        """A task whose chain is st-s1, st-s2 (this test's process, a live session) and the watch p!12, beside another chain's
        other-s1, and the real board: (what `record` makes of a close of st-s2, given its steps and what it says under DONE: its
        lines but the first and the reporter's, or why it is refused; the ids of the steps by their first words; the ticks' file)."""
        self.need_setup(name="st-s2", story=(
            "# st\n\n## st-s1 · 2026-12-07 10:00\nNext: started st-s2\nNext: watching p!12\n\nFOR ME\n"
            f"1. Send Sam the plan.{PARTS}\n2. Approve the price list of p!15.{PARTS}\n3. Book the photographer for the shop page — on the third of May.{PARTS}\n"
            f"4. Approve st-s9 at opus/max.{PARTS}\n   Starts: st-s9\n\n## other-s1 · 2026-12-07 10:05\nNext: none\nFOR ME\n"
            f"1. Pick the colour of the door.{PARTS}\n\n## p!12 · 2026-12-07 10:10\nWatch: pipeline red 10:09 · sha abc1234 · 5 min · "
            f"https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nFOR ME - Look at the red pipeline of !12.{PARTS}\n"))
        self.env["CLAUDECODE"] = "1"
        ticks, waiting = (self.tmp / "claude" / "flowkit" / name for name in ("board-ticks.json", "waiting"))
        waiting.mkdir(parents=True, exist_ok=True)
        (self.tmp / "s9.md").write_text("Go on.")
        (waiting / "st-s9.json").write_text(json.dumps({"name": "st-s9", "story": "st", "prompt": str(self.tmp / "s9.md"), "at": time.time()}))
        handoff, whole, kept = self.module(), self.story.read_text(), {"version": 1, "ticks": {}}
        ids = {line.split()[0] + " " + line.split()[2]: handoff.step_id("st", line) for line in (
            "Send Sam the plan.", "Approve the price list of p!15.", "Book the photographer for the shop page — on the third of May.", "Approve st-s9 at opus/max.",
            "Pick the colour of the door.", "Look at the red pipeline of !12.")}

        def record(*steps, says="- built it", head="## st-s2 · 2026-12-07 11:00", more="", **marks):
            """`marks`: fields of the ticks' file as it is before this close; `more`: what the story has beside."""
            self.story.write_text(whole + more)
            ticks.write_text(json.dumps({**kept, **marks}))
            before = self.story.read_text(), ticks.read_text()
            text = f"{head}\nNext: none\n\nDONE\n{says}\n\nFOR ME\n" + "".join(f"{n}. {said}\n" for n, said in enumerate(steps, 1))
            out = self.handoff("record", "st", stdin=text)
            if "needs bun" in out.stdout:
                self.skipTest(out.stdout)
            if out.returncode:
                self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
                self.assertEqual((self.story.read_text(), ticks.read_text()), before, "a refused close writes nothing and takes nothing off")
                return out.stderr[len("nothing recorded: "):].strip()
            self.assertEqual((out.stderr, self.story.read_text().count("\nDONE\n" + says)), ("", 1))
            return [line for line in out.stdout.splitlines()[1:] if not line.startswith("reporter: ")]

        return record, ids, ticks

    STAND = "open to-dos of this session's chain in st: {}"  # the head of the list a closing session gets

    def test_a_close_takes_off_what_it_replaces_or_withdraws_and_says_what_stands(self):
        record, ids, ticks = self.closing()
        plan, price, book, held, door, red = ids.values()
        new = self.module().step_id("st", "Send Sam the plan with prices.")
        stands = {book: "- #%s Book the photographer for the shop page — on the third of May. · st-s1, 2026-12-07 10:00", held: "- #%s Approve st-s9 at opus/max. · st-s1, 2026-12-07 10:00",
                  red: "- #%s Look at the red pipeline of !12. · p!12, 2026-12-07 10:10", plan: "- #%s Send Sam the plan. · st-s1, 2026-12-07 10:00",
                  price: "- #%s Approve the price list of p!15. · st-s1, 2026-12-07 10:00"}
        lines = lambda *some: [self.STAND.format(len(some)), *(stands[sid] % sid for sid in some), "open to-dos of others in st: 1, of other-s1"]
        parts = PARTS.replace("happened: a.", "happened: the prices changed.")
        said = record(f"Send Sam the plan with prices.{parts}\n   Replaces: Send Sam the plan",
                      says="- built it\n- **Withdrawn:** Approve the price list — he approved it\n  on the phone.\n- Stands: Book the photographer for the shop page — on the third of May.")
        self.assertEqual(said, [f"replaced: #{plan} Send Sam the plan.", f"withdrawn: #{price} Approve the price list of p!15.", *lines(red, book, held)])
        kept = json.loads(ticks.read_text())
        notes = kept["dropNotes"]
        self.assertEqual({key: {k: v for k, v in note.items() if k != "at"} for key, note in notes.items()}, {
            "st|st-s1|send sam the plan.": {"by": "st-s2", "why": "the prices changed.", "with": new},
            "st|st-s1|approve the price list of p!15.": {"by": "st-s2", "why": "he approved it on the phone."}})
        self.assertEqual((set(kept["ticks"]), set(kept["drops"])), (set(notes),) * 2)
        # nothing said of any: they stand; a coordinator's own list of the chain is none, and one of another story's session has none
        self.assertEqual(record(), lines(red, plan, price, book, held))
        # one that is over already is no refusal: said, and nothing else happens
        key, at = "st|st-s1|send sam the plan.", int(time.time() * 1000)
        self.assertEqual(record(says=f"Withdrawn: #{plan} — he has it", ticks={key: True}, at={key: at})[0],
                         f"not taken off: #{plan} Send Sam the plan. (ticked or taken off before)")
        report = f"\n## Final report · 2026-12-07 10:30\nFOR ME\n1. Book the photographer for the shop page — on the third of May.{PARTS}\n"
        self.assertEqual(record(says=f"Withdrawn: #{plan} the plan of st-s1 — he has it", more=report), [
            f"not taken off: #{plan} Send Sam the plan. (no list has it any more)", self.STAND.format(1),
            f"- #{book} Book the photographer for the shop page — on the third of May. · Final report, 2026-12-07 10:30"])
        # words name an open step alone: those of one that is over stay words to an `After:`, and settle nothing
        over = {"ticks": {key: True}, "at": {key: at}}
        self.assertEqual(record(f"Paint the fence.{PARTS}\n   After: Send Sam the plan", **over)[0],
                         "waits for words, which nothing ends but `flowkit-board after`: Paint the fence. · After: Send Sam the plan")
        self.assertIn("no step that st lists above this close has that id, and no open one that line", record(says="Withdrawn: Send Sam the plan — he has it", **over))
        self.assertIn("no open step that st lists above this close has that line", record(f"Paint the fence.{PARTS}\n   Replaces: Send Sam the plan", **over))
        # the dash of a step's own one line is no reason's, and what follows an id is not held against the step's words
        self.assertEqual(record(says="Withdrawn: Book the photographer for the shop page — on the third of May. — she said — yes\n"
                                f"Withdrawn: #{plan} the plan, as sent — he has it")[:2],
                         [f"withdrawn: #{book} Book the photographer for the shop page — on the third of May.", f"withdrawn: #{plan} Send Sam the plan."])
        self.assertEqual([note["why"] for note in json.loads(ticks.read_text())["dropNotes"].values()], ["she said — yes", "he has it"])
        # a step that ends in the same start takes the place of one that holds it
        self.assertEqual(record(f"Approve st-s9 at opus/xhigh.{PARTS}\n   Replaces: #{held}\n   Starts: st-s9")[0],
                         f"replaced: #{held} Approve st-s9 at opus/max.")
        # and where that `Starts:` ends the line of what the step says of another, it stays the step's last words
        self.assertEqual(record(f"Approve st-s9 at opus/xhigh.{PARTS}\n   Replaces: #{held}\n   After: Send Sam the plan Starts: st-s9")[0],
                         f"replaced: #{held} Approve st-s9 at opus/max.")
        self.assertIn(f"   After: #{plan} Send Sam the plan. Starts: st-s9\n", self.story.read_text())
        # words an `After:` waits for are said, since nothing ends them
        said = record(f"Paint the fence.{PARTS}\n   After: the rain\n   After: Send Sam the plan\n   After: https://gitlab.com/g/p/-/merge_requests/3\n   Unlocks: the party")
        self.assertEqual(said, ["waits for words, which nothing ends but `flowkit-board after`: Paint the fence. · After: the rain",
                                *lines(red, plan, price, book, held)])

    def test_a_close_that_settles_a_to_do_it_may_not_or_none_at_all_is_refused(self):
        record, ids, _ = self.closing()
        plan, price, book, held, door, red = ids.values()
        done = lambda *lines: {"says": "\n".join(f"- {line}" for line in lines)}
        for says, why in (
                (done(f"Withdrawn: #{door} — it is red"), f"`Withdrawn: #{door} Pick the colour of the door.`: it is another chain's"),
                (done(f"Withdrawn: #{held} — not wanted"), "it holds the start of a saved session"),
                (done(f"Withdrawn: #{red} — green again"), "it is a watch's line"),
                ({**done("Withdrawn: Send Sam the plan — he has it"), "putBack": {plan: int(time.time() * 1000)}}, "the user put it back or chose Keep"),
                (done("Withdrawn: Send Sam the plan"), "it gives no reason"),
                (done("Withdrawn: Book the photographer for the shop page — on the third of May."), "it gives no reason"),  # the dash is the step's own
                (done("Withdrawn: Send Bob the plan — he has it"), "no step that st lists above this close has that id, and no open one that line"),
                (done("Stands: Send"), "no step that st lists above this close has that id, and no open one that line"),  # one word begins no step
                (done("Stands: #0123456789"), "no step that st lists above this close has that id, and no open one that line"),
                (done(f"Withdrawn: shop#{plan} — he has it"), "it names a step of shop, and a close settles the to-dos of its own task"),
                (done("Withdrawn: none"), "a line that names nothing is left out"),
                (done("Stands: Send Sam the plan", f"Withdrawn: #{plan} — he has it"), f"`Stands:` names #{plan} already, and one line settles a to-do")):
            self.assertIn(why, record(**says), says)
        more = f"\n## st-s1 · 2026-12-07 10:20\nNext: none\nFOR ME\n1. Send Sam the bill.{PARTS}\n"
        self.assertIn("its words begin more than one step: ", record(says="Stands: Send Sam the", more=more))
        two = record(f"Send Sam a plan for May.{PARTS}\n   Replaces: #{plan}", f"Send Sam a plan for June.{PARTS}\n   Replaces: #{plan}")
        self.assertIn(f"`Replaces:` names #{plan} already", two, "one step takes a step's place")
        self.assertIn("it is another chain's", record(f"Pick a colour.{PARTS}\n   Replaces: #{door}"))
        for inside in (f"Paint it.{PARTS}\n   Stands: Send Sam the plan", f"Paint it.{PARTS}\n- Withdrawn: Send Sam the plan — he has it"):
            self.assertIn("which a reader takes there for a step's words", record(inside))

    def test_a_close_that_asks_for_an_open_to_do_again_in_other_words_says_what_becomes_of_it(self):
        record, ids, ticks = self.closing()
        plan, price, book, held, door, red = ids.values()
        ask = f"Mail Sam the plan tonight.{PARTS}"
        said = record(ask)
        self.assertTrue(said.startswith(
            f"the close says nothing of a to-do of this session's chain still open: `#{plan} Send Sam the plan.` (st-s1, 2026-12-07 10:00), which "
            "FOR ME step 'Mail Sam the plan tonight.' asks for again in other words. Name each by its id: "), said)
        for word in ("`Replaces: #<id>`", "`After: #<id>`", "`Withdrawn: #<id> — <why>`", "`Stands: #<id>`"):
            self.assertIn(word, said)
        said = record(ask, f"Merge MR 15.{PARTS}")
        self.assertIn("nothing of 2 to-dos of this session's chain still open: ", said, "all of them at once")
        self.assertIn(f"`#{price} Approve the price list of p!15.` (st-s1, 2026-12-07 10:00), which FOR ME step 'Merge MR 15.' asks", said, "the same request")
        for step, says in ((f"{ask}\n   Replaces: #{plan}", ""), (f"{ask}\n   After: #{plan}", ""), (ask, f"Withdrawn: #{plan} — he has it"), (ask, f"Stands: #{plan}")):
            self.assertIsInstance(record(step, says=says or "- built it"), list, (step, says))
        # other things: one word in common, small words, a request of the same number in another repository, two words of six
        for other in ("Send Bob the bill.", "Read what the plan is for.", "Merge https://gitlab.com/g/shop/-/merge_requests/15.",
                      "Print the shop page in large letters for him."):
            self.assertIsInstance(record(f"{other}{PARTS}"), list, other)
        # a link that is no request's (no path before its number) is none
        self.assertFalse(self.module().asks_again("Open http://localhost:3000/pull/5 and look.", "Merge PR 5 tonight."))
        # never asked about: another chain's, a watch's, one that holds a saved session, one the user put back or kept
        for line, marks in (("Pick a colour of the front door.", {}), ("Look at the pipeline of !12 again.", {}), ("Approve st-s9 at opus/xhigh.", {}),
                            ("Mail Sam the plan tonight.", {"putBack": {plan: int(time.time() * 1000)}})):
            self.assertIsInstance(record(f"{line}{PARTS}", **marks), list, line)
        # its Final report's copy of a watch's step is the watch's
        report = f"\n## Final report · 2026-12-07 10:30\nFOR ME\n1. Look at the red pipeline of !12.{PARTS}\n"
        self.assertIsInstance(record(f"Look at the pipeline of !12 again.{PARTS}", more=report), list)
        # what is no session's close, and a coordinator's, are asked nothing
        holds = f"Approve st-s9 at opus/max.{PARTS}\n   Starts: st-s9"
        gone = f"Withdrawn: #{price} — he approved it"
        for *steps, head in ((ask, holds, "## Final report · 2026-12-07 11:00"), ("## st-s2 — findings · 2026-12-07 11:00",),
                             (ask, "## p!12 · 2026-12-07 11:00\nWatch: pipeline green 10:58 · sha abc1234 · 5 min · x")):
            self.assertEqual((record(*steps, says=gone, head=head), json.loads(ticks.read_text())["ticks"]), ([], {}), head)
        roles = self.tmp / "claude" / "flowkit" / "sessions.json"
        roles.write_text(json.dumps({"version": 1, "sessions": {self.NEED_SID: {"role": "coordinator", "at": time.time()}}}))
        self.assertIsInstance(record(ask), list)
        roles.unlink()
        self.need_setup(name="st-coord")  # one that has no role, by its name
        signs = f"\n## st-coord · 2026-12-07 10:20\nNext: none\nFOR ME\n1. Order the two signs.{PARTS}\n"
        self.assertIn(f"- #{self.module().step_id('st', 'Order the two signs.')} Order the two signs. · st-coord, 2026-12-07 10:20",
                      record(f"Order two signs today.{PARTS}", head="## st-coord · 2026-12-07 11:00", more=signs))

    def test_a_close_says_what_becomes_of_the_to_do_its_session_waits_for(self):
        record, ids, ticks = self.closing()
        need = self.module().step_id("st", "Tap Allow on the phone")
        line = f"\n> need st-s2 · 2026-12-07 10:40 · {self.NEED_SID} · {' '.join(self.NEED_STEP.split())}\n"

        def close(*steps, **more):
            self.needs.parent.mkdir(exist_ok=True)
            self.needs.write_text(json.dumps({"story": "st", "id": need, "key": "st|st-s2|tap allow on the phone", "name": "st-s2",
                                              "session": self.NEED_SID, "pid": os.getpid(), "at": time.time(), "text": "Tap Allow on the phone"}))
            said = record(*steps, more=line, **more)
            self.assertEqual(self.needs.exists(), isinstance(said, str), "a close that is recorded ends the wait, a refused one does not")
            return said

        said = close()
        self.assertIn(f"still open: `#{need} Tap Allow on the phone` (st-s2, 2026-12-07 10:40), which this session itself waits for: list it again under "
                      "FOR ME, ended in `Starts: <next session>`", said)
        self.assertNotIn(need, "".join(close(self.NEED_STEP)), "listed again: this close's own step")
        self.assertIn(f"- #{need} Tap Allow on the phone · st-s2, 2026-12-07 10:40", close(says=f"Stands: #{need}"))
        self.assertIn(f"withdrawn: #{need} Tap Allow on the phone", close(says="- Withdrawn: Tap Allow on the phone — the build signs itself"))
        self.assertIn(f"replaced: #{need} Tap Allow on the phone", close(f"Press OK on the phone.{PARTS}\n   Replaces: Tap Allow on the phone"))
        self.assertIn("this close's FOR ME lists that step itself", close(self.NEED_STEP, says=f"Withdrawn: #{need} — the build signs itself"))
        self.assertIsInstance(close(putBack={need: int(time.time() * 1000)}), list, "the user kept it: nobody is asked about it")
        self.assertIsInstance(close(ticks={"st|st-s2|tap allow on the phone": True}, at={"st|st-s2|tap allow on the phone": 1}), list, "ticked: over")

    def test_with_no_answer_from_the_board_a_close_is_recorded_and_says_so(self):
        record, ids, ticks = self.closing()
        plan = ids["Send the"]
        text = (f"## st-s2 · 2026-12-07 11:00\nNext: none\nDONE\n- Withdrawn: Send Sam the plan — he has it\n\nFOR ME\n1. Read the price list of !15.{PARTS}\n")
        whole = self.story.read_text()
        brief = json.dumps({"steps": [{"id": plan, "text": "Send Sam the plan.", "from": "st-s1", "at": 0, "own": True, "kept": False}]})
        old = "flowkit-board does not take `{}` (exit 2): the board plugin is older than this handoff"
        for body, off, stand in (
                ("echo 'flowkit-board: the board plugin is not installed' >&2; exit 1", "flowkit-board: the board plugin is not installed",
                 "open to-dos in st: not known (flowkit-board: the board plugin is not installed)"),
                ("echo usage >&2; exit 2", old.format("thread st"), f"open to-dos in st: not known ({old.format('thread st')})"),
                ("echo hello", "flowkit-board printed no JSON", "open to-dos in st: not known (flowkit-board printed no JSON)"),
                (f"[ $1 = thread ] && echo '{brief}' || {{ echo usage >&2; exit 2; }}", old.format("apply --dry-run"), None)):
            self.todo_board(body)
            self.story.write_text(whole)
            out = subprocess.run(["python3", str(self.tmp / "plugin" / "scripts" / "handoff.py"), "record", "st"], input=text, capture_output=True,
                                 text=True, env=self.env)
            self.assertEqual((out.returncode, self.story.read_text().endswith(text)), (0, True), out.stderr)
            self.assertEqual([line for line in out.stdout.splitlines()[1:] if not line.startswith("reporter: ")],
                             [f"not taken off: #{plan} Send Sam the plan. ({off})", *([stand] if stand else [])], body)

    def test_state_lists_the_open_to_dos_of_the_closing_session_s_chain(self):
        _, ids, ticks = self.closing()
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        state = lambda: self.handoff("state", str(self.tmp / "data"), str(repo)).stdout.split("stories-dir: ")[1].splitlines()[1:]
        self.assertEqual(state(), [self.STAND.format(5), f"- #{ids['Look the']} Look at the red pipeline of !12. · p!12, 2026-12-07 10:10",
                                   f"- #{ids['Send the']} Send Sam the plan. · st-s1, 2026-12-07 10:00",
                                   f"- #{ids['Approve price']} Approve the price list of p!15. · st-s1, 2026-12-07 10:00",
                                   f"- #{ids['Book photographer']} Book the photographer for the shop page — on the third of May. · st-s1, 2026-12-07 10:00",
                                   f"- #{ids['Approve at']} Approve st-s9 at opus/max. · st-s1, 2026-12-07 10:00",
                                   "open to-dos of others in st: 1, of other-s1"])
        self.story.write_text("# st\n\n## st-s1 · 2026-12-07 10:00\nNext: started st-s2\n")
        self.assertEqual(state(), ["open to-dos in st: none"])
        self.story.write_text("# st\n\n## st-s1 · 2026-12-07 10:00\nNext: none\n")
        self.assertEqual(state(), [], "a session no story names")

    def test_record_refuses_a_step_that_tells_the_user_to_tell_a_session(self):
        """182: what a session can be told, the closing session sends itself (`flowkit-session tell`); an approval stays a
        step that asks for the user's word and names no session to type it into. A step whose one line or What to do
        tells the user to tell, ask, say to, type or paste into a session, a coordinator or a pane is refused, in a close
        and a final report alike; a slash command or a shell command into a pane of its own, a question a session asks
        there, a message to a person and the app's "Done, Tell" are the user's own."""
        handoff = self.module()

        def relay(line, todo="look at it."):
            return handoff.relay_in_for_me(f"## s1 · 2026-12-14 10:00\nFOR ME\n1. {line}\n   What happened: a.\n   Why you: b.\n"
                                           f"   What to do: {todo}\n   What to expect: d.\n")

        refused = (("Say whether to merge and release PR 41.", "tell a session `merge and release https://github.com/o/r/pull/41`."),
                   ("Merge !5227 once its pipeline is green.", 'tell any session "merge !5227", or press Merge on its page.'),
                   ("Approve the read-only query.", 'run `cd /Users/me/shop && claude -r 0a1b2c3d` and say "run the query".'),
                   ("Approve the commit of the guard fix.", "resume it: `claude --resume 0a1b2c3d`, then tell it to commit."),
                   ("Start the copy slice.", "paste `flowkit-spawn --story st --name st-s3 /Users/me/p.md` into the coordinator's pane."),
                   ("Get !206 rebased again.", "pass `rebase !206 onto main` to any shop session."),
                   ("Tell the coordinator to rebase !206 again.", "look at it."),
                   ("Rebase !206 again.", "let shop-coordinator know."),
                   ("Look at the screen, then go on.", "say `go on` in its pane."),
                   ("Give the word on the copy.", "give shop-coordinator your word on it."),
                   ("Go on with the copy.", 'run `flowkit-session tell st-s2 "go on"`.'),
                   ("Send the copy question (message to shop-coordinator).", "paste `/Users/me/.claude/stories/st.sam.md` there."),
                   ("Hand the charge's logs over.", "pass the session logs to shop-coordinator."),
                   ("Give the charge's id.", "tell the release session the session id."))
        for line, todo in refused:
            self.assertIsNotNone(relay(line, todo), (line, todo))
        passed = (("Merge !12 once its pipeline is green.", "say `merge !12`, or press Merge on https://gitlab.com/g/p/-/merge_requests/12"),
                  ("Tap through the new screen on the phone.", "install build 33 and open Settings."),
                  ("Send Sam the copy question (message to Sam).", "paste `/Users/me/.claude/stories/st.sam.md` to her."),
                  ("Restart the coordinators (optional).", "in each coordinator's pane type `/exit`, then paste its line: "
                                                           "- `cd /Users/me/shop && claude -r 0a1b2c3d`"),
                  ("Move the paused build to the other login.", "in the pane titled `shop-s2` (pane 2), type `/exit`, then at its "
                                                                "shell run `cd /Users/me/shop && claude --resume 0a1b2c3d`."),
                  ("Plan the copy.", "paste `cd /Users/me/shop && claude -n st-plan \"$(cat /Users/me/p.md)\"` into a new tmux pane."),
                  ("Answer the plan's five questions.", "answer its questions in its pane."),
                  ("Tick the copy step.", "press Done, Tell shop-coordinator on its row."),
                  ("Send Sam the note.", "the note drafted in this session's reply is in `/Users/me/.claude/stories/st.note.md`."),
                  ("Start st-s3, which waits for you.", 'run `cd /Users/me/shop && claude -n st-s3 "$(cat /Users/me/p.md)"`.'),
                  ("Say whether the copy may ship.", 'answer "ship it" or name what to change.'),
                  # a session or a pane in another sense: a charge's, a browser's, its id, its logs, its screen
                  ("Enter the PIN.", "type the PIN into the session screen on the phone."),
                  ("Check the receipt.", "paste the invoice id into the session detail page of the portal."),
                  ("Keep the log lines.", "put the log lines in the session logs panel."),
                  ("Pass the session token to QA.", "look at it."),
                  ("Send the pane layout to Sam.", "look at it."),
                  ("Send Sam the charging session logs (message to Sam).", "paste `/Users/me/.claude/stories/st.sam.md` to her."),
                  ("Forward the mail to the session owner at the vendor.", "look at it."),
                  ("Stop the test charge.", "type the stop code in the charging session on the charger's screen."),
                  ("Sign in again.", "paste the code into the browser session that opens."))
        for line, todo in passed:
            self.assertIsNone(relay(line, todo), (line, todo))
        story = self.tmp / "claude" / "stories" / "my-story.md"
        step = f"FOR ME\n1. Merge !12.{PARTS.replace('c.', 'tell any session `merge !12`.')}\n"
        out = self.handoff("record", "my-story", stdin=f"## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\n{step}")
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME step 1 of s1, 'Merge !12. What happened: a. Why you: b. What to do: tell any session", out.stderr)
        self.assertIn("', tells the user to tell a session something ('tell any session'). What a session can be told, send it "
                      "yourself with `flowkit-session tell <session> <text>`", out.stderr)
        self.assertIn('list it under DONE as "Told <name>: …"', out.stderr)
        self.assertIn("an approval (a merge, a release, a production command) stays a step", out.stderr)
        out = self.handoff("record", "my-story", stdin=f"## Final report · 2026-12-14 11:00\n{step}")
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME step 1 of the Final report, ", out.stderr)
        self.assertIn("The reporter sends nothing: leave it out of FOR ME and name it under OPEN", out.stderr)
        self.assertFalse(story.exists(), "a refused record writes nothing")

    def test_record_refuses_a_message_step_that_names_no_saved_text(self):
        """185: a step whose one line says `(message to <Name>)` names its saved text's file under What to do, so that the
        board offers it to copy; one that names none is refused, and so is one whose file is not there."""
        stories = self.tmp / "claude" / "stories"
        story, text = stories / "my-story.md", stories / "my-story.sam.md"
        head = "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n"

        def record(todo, line="Send Sam the copy question (message to Sam)."):
            return self.handoff("record", "my-story", stdin=f"{head}1. {line}\n   What happened: a.\n   Why you: b.\n"
                                                            f"   What to do: {todo}\n   What to expect: d.\n")

        out = record("paste the question to her, then press Sent on her row.")
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME step 1 of s1, 'Send Sam the copy question (message to Sam). What happened: a.", out.stderr)
        self.assertIn("', asks for a message to Sam and names no saved text under What to do. Save the text", out.stderr)
        self.assertIn("`handoff.py save-text my-story <name>`", out.stderr)
        self.assertIn("which is not there", record(f"paste `{text}` to her.").stderr, "texts_unreached's to say")
        text.write_text("Which of the plural keys stays?\n")
        self.assertIn("names no saved text under What to do", record("paste it to her.", f"Send Sam the question in {text} "
                                                                                    "(message to Sam).").stderr,
                      "named in the one line alone")
        self.assertIn("names no saved text under What to do", record("paste /Users/me/docs/v1.2.md to her.").stderr, "a doc is none")
        self.assertIn("names no saved text under What to do", record("paste other.sam.md to her.").stderr, "nor is another story's text")
        self.assertFalse(story.exists(), "a refused record writes nothing")
        self.assertEqual(record(f"paste `{text}` to her.").returncode, 0)
        self.assertEqual(record("paste my-story.sam.md to her.").returncode, 0, "the bare name of a text beside the story")
        self.assertEqual(record("paste the question to her.", "Send Sam the copy question.").returncode, 0,
                         "with no mark it is no message step: the check's to find (156)")
        out = self.handoff("record", "my-story", stdin="## Final report · 2026-12-14 11:00\nFOR ME\n1. Send Sam the copy question "
                           f"(message to Sam).{PARTS}\n")
        self.assertEqual((out.returncode, out.stderr), (0, ""), "a final report copies a step as its section left it: the "
                                                                "reporter has no text to save")

    def test_a_final_report_asked_early_ends_no_story(self):
        """story_over, as the board's card: a Final report asked early is the story's cut, and the story goes on; its
        reporter still collects (story_reported, which a reminder's ring reads)."""
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        close = "## s1 · 2026-12-07 11:00\nSession: x · Repo: /r\nNext: watching p!12 (https://gitlab.com/g/p/-/merge_requests/12)\n\n"
        stories = self.tmp / "early"
        stories.mkdir()
        for heading, over in (("## Final report · 2026-12-07 12:00", True), ("## Final report · 2026-12-07 12:00 (asked early)", False),
                              ("## Final report (asked early) · 2026-12-07 12:00", False)):
            story = handoff.story_read(f"# st\n\n{close}{heading}\nFOR ME\n1. Merge !12.\n".encode())
            self.assertEqual((story["sections"][-1]["final"], handoff.story_over("st", story, set(), ["p!12"])), (True, over), heading)
            (stories / "st.md").write_text(f"# st\n\n{close}{heading}\nFOR ME\n1. Merge !12.\n")
            with mock.patch.object(handoff, "STORIES", stories):
                self.assertEqual(handoff.story_reported("st"), over, heading)

    def test_report_ticks_takes_a_heading_whose_date_is_none_for_no_listing(self):
        """The heading reader takes any digits (`2026-13-40 25:61`, a hand edit); such a section asks nothing again, and
        record goes on rather than dying in its date."""
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        story = handoff.story_read("# st\n\n## s1 · 2026-13-40 25:61\nNext: none\n\nFOR ME\n1. Merge !12.\n\n"
                                   "## Final report · 2026-12-07 12:00\nFOR ME\n1. Merge !12.\n".encode())
        key = "st|Final report|merge !12."
        self.assertEqual(handoff.report_ticks("st", story, {key}, {key: 1.8e12}, {}), (set(), set()))

    def test_a_close_may_ask_again_what_a_final_report_copied_from_a_close_whose_step_is_ticked(self):
        """The board counts a Final report's step ticked when the section it copies has it ticked (report_ticks), so a
        later close that lists those words again asks anew, and is not refused as asking what the report holds."""
        story = self.tmp / "claude" / "stories" / "my-story.md"
        ticks = self.tmp / "claude" / "flowkit" / "board-ticks.json"
        story.parent.mkdir(parents=True)
        ticks.parent.mkdir(parents=True)
        step = "1. Approve the pull request when the review is in.\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d.\n"
        story.write_text("# my-story\n\n## s1 · 2026-12-07 10:00\nSession: x · Repo: /r\nNext: started s2\n\nFOR ME\n" + step
                         + "\n## Final report · 2026-12-07 11:00\nFOR ME\n" + step)
        again = "## s2 · 2026-12-07 12:00\nSession: y · Repo: /r\nNext: none\n\nFOR ME\n" + step
        ticks.write_text(json.dumps({"version": 1, "ticks": {}}))
        self.assertEqual(self.handoff("record", "my-story", stdin=again).returncode, 1, "the report's step is open")
        ticks.write_text(json.dumps({"version": 1, "ticks": {"my-story|s1|approve the pull request when the review is in.": True},
                                     "at": {"my-story|s1|approve the pull request when the review is in.": 1000}}))
        self.assertEqual(self.handoff("record", "my-story", stdin=again).returncode, 0, "ticked as s1's: a new ask")

    def test_record_refuses_a_call_taken_alone_as_a_for_me_step(self):
        """A call the session took alone ("(auto)") goes into DONE's one line "Decided alone: …", never
        into FOR ME; a story file written before, which holds such a step, is read as it was."""
        story = self.tmp / "claude" / "stories" / "my-story.md"
        story.parent.mkdir(parents=True)
        earlier = ("# my-story\n\n## s1 · 2026-12-07 10:00\nSession: x · Repo: /r\nNext: started s2\n\nFOR ME\n"
                   "1. Look at the retry count of 3, taken (auto).\n\nOPEN\n- nothing\n")
        close = ("Session: y · Repo: /r\nNext: none\n\nDONE\n- Decided alone: the retry count is 3 (auto); the log keeps "
                 "7 days (auto)\n")

        def record(name, body):
            story.write_text(earlier)
            out = self.handoff("record", "my-story", stdin=f"## {name} · 2026-12-07 11:00\n{body}")
            if out.returncode:
                self.assertTrue(out.stderr.startswith("nothing recorded: "), out.stderr)
                self.assertEqual(story.read_text(), earlier, "a refused record writes nothing")
            return out

        out = record("s2", close + "FOR ME\n1. Run the migration on staging.\n2. Overturn the retry count if 3 is wrong (auto).\n")
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME holds a call taken alone: 'Overturn the retry count if 3 is wrong (auto).'", out.stderr)
        self.assertIn('list it in DONE\'s one line "Decided alone: …" and leave it out of FOR ME', out.stderr)
        self.assertIn('it is a step: write it without "(auto)" and name what follows it', out.stderr)
        for said in ("FOR ME - 1. The log keeps 7 days (Auto).\n",  # one line, the mark in another case
                     "**FOR ME**\n- Check the\n  retry count (auto)\n"):  # bold, the mark on the step's next line
            self.assertEqual(record("s2", close + said).returncode, 1, said)
        for said in (f"FOR ME\n1. Approve the retry count of 3: the release waits on it.{PARTS}\n",
                     "FOR ME - nothing (every call was taken alone)\nOPEN\n- the retry count (auto) waits for a look\n",
                     "FOR ME - nothing\nLEFT - the docs of the (auto) calls\n"):
            self.assertEqual(record("s2", close + said).returncode, 0, said)
            self.assertIn("Decided alone: the retry count is 3 (auto)", story.read_text())
        self.assertEqual(record("Final report", "FOR ME\n1. Look at the retry count of 3, taken (auto).\n" + "   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d.\n").returncode, 0,
                         "a final report's list stands for the closes before it")
        watch = ("Watch: pipeline green 10:58 · sha abc1234 · 5 min · https://gitlab.com/g/p/-/merge_requests/12\n"
                 f"Next: none\nDONE - pipeline green\nFOR ME - 1. Look at the (auto) retry count.{PARTS}\nLEFT - nothing left\n")
        self.assertEqual(record("app!12", watch).returncode, 0, "a watch's section is not checked")
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        story.write_text(earlier)
        self.assertEqual([step["text"] for step in handoff.story_steps("my-story", handoff.story_read(story.read_bytes()))],
                         ["Look at the retry count of 3, taken (auto)."], "the older file's step is read as before")

    def test_save_text_writes_the_file_beside_the_story_whose_path_record_takes(self):
        stories = self.tmp / "claude" / "stories"
        reply = stories / "my-story.reply.md"
        text = "Да, the links last a week — then they expire.\n\n  Thanks\n"
        out = self.handoff("save-text", "My Story", "reply", stdin=f"\n{text}\n\n")
        self.assertEqual((out.returncode, out.stdout), (0, f"{reply}\n"), out.stderr)
        self.assertEqual(reply.read_bytes(), text.encode(), "the text alone, as written, its blank lines around it gone")
        head = "## s1 · 2026-12-07 12:00\nSession: x · Repo: /r\nNext: none\n"
        out = self.handoff("record", "My Story", stdin=f"{head}FOR ME\n1. Paste {out.stdout.strip()} into the thread.{PARTS}\n")
        self.assertEqual(out.returncode, 0, out.stderr)
        out = self.handoff("save-text", "my-story", "reply", stdin=text)
        self.assertEqual((out.returncode, out.stdout), (0, f"{reply}\n"), "the same text again is no change")
        out = self.handoff("save-text", "my-story", "reply", stdin="Another answer.\n")
        self.assertEqual(out.returncode, 1)
        self.assertIn(f"{reply} holds another text", out.stderr)
        self.assertIn("save this one as reply-2", out.stderr)
        self.assertEqual(reply.read_bytes(), text.encode(), "a text the user may not have sent is never written over")
        out = self.handoff("save-text", "my-story", "reply-2", stdin="Another answer.\n")
        self.assertEqual(out.stdout, f"{stories / 'my-story.reply-2.md'}\n", out.stderr)
        for name, said in (("tests", "Yes.\n"), ("Reply", "Yes.\n"), ("re.ply", "Yes.\n"), ("-reply", "Yes.\n"),
                           ("", "Yes.\n"), ("email", " \n\n")):
            self.assertEqual(self.handoff("save-text", "my-story", name, stdin=said).returncode, 1, name)
        self.assertEqual(self.handoff("save-text", "my-story", stdin="Yes.\n").returncode, 1, "a name is needed")
        self.assertEqual(sorted(path.name for path in stories.iterdir()),
                         ["my-story.md", "my-story.reply-2.md", "my-story.reply.md"], "a refused text writes nothing")

    def test_spawn_hands_over_to_a_newer_installed_release_once(self):
        fake = self.tmp / "fake"
        (fake / "bin").mkdir(parents=True)
        (fake / ".claude-plugin").mkdir()
        (fake / "bin" / "flowkit-spawn").write_text('#!/bin/sh\necho "fake $* reexec=${FLOWKIT_SPAWN_REEXEC:-unset}"\n')
        (fake / "bin" / "flowkit-spawn").chmod(0o755)
        (self.tmp / "claude" / "plugins").mkdir()
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"plugins": {"handoff@flowkit": [{"installPath": str(fake)}]}}))
        def spawn(version):
            (fake / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": version}))
            out = subprocess.run([str(SPAWN_BIN), "--dry-run", "--name", "s2", "p.md"], capture_output=True,
                                 text=True, env=self.env)
            return out.stdout + out.stderr
        self.assertEqual(spawn("9.9.9"), "fake --dry-run --name s2 p.md reexec=1\n")
        self.assertNotIn("fake", spawn("0.0.1"), "an older install leaves the called copy in charge")

    def spawn_repo(self):
        """A git repo with one commit, and a conf that picks the background driver, so a --dry-run
        needs no tmux and gets past the refusals to what it would run."""
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        (self.tmp / "flowkit").mkdir()
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=background\n")
        return repo

    def spawn(self, *args):
        return subprocess.run([str(SPAWN_BIN), "--dry-run", *args], capture_output=True, text=True, env=self.env)

    def test_spawn_overlooks_an_untracked_claude_dir(self):
        repo = self.spawn_repo()
        (repo / ".claude" / "worktrees" / "x").mkdir(parents=True)
        (repo / ".claude" / "worktrees" / "x" / "f").write_text("")
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", str(prompt))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertIn("driver: background\n", out.stdout)
        (repo / "work.txt").write_text("")
        out = self.spawn("--repo", str(repo), "--name", "s2", str(prompt))
        self.assertEqual(out.returncode, 6)
        self.assertIn("?? work.txt", out.stderr)
        self.assertNotIn(".claude", out.stderr)

    def test_spawn_goes_through_the_outside_driver_the_conf_names(self):
        repo = self.spawn_repo()
        conf, prompt, sid = self.tmp / "flowkit" / "handoff.conf", self.tmp / "p.md", "0a1b2c3d-0000-4000-8000-00000000000d"
        prompt.write_text("hi\n")
        conf.write_text("driver=nope\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", str(prompt))
        self.assertEqual((out.returncode, out.stdout, out.stderr),
                         (7, "", f"launch driver 'nope' (set in {conf}) is not available: no executable flowkit-driver-nope "
                                 "on the PATH; use driver=tmux or driver=background, or install that driver (docs/drivers.md in the flowkit repository)\n"))
        # a driver that opens, lists and types and has no answer to anything else; its place runs under this test
        stub = self.tmp / "bin" / "flowkit-driver-stub"
        listed = json.dumps([{"name": "s2", "pid": os.getpid(), "sessionId": sid, "kind": "interactive", "status": "idle"}])
        stub.write_text(f"#!/bin/sh\necho \"driver $*\" >> {self.calls}\ncase \"$1\" in\n"
                        f"open) echo '{listed}' > {self.tmp / 'agents.json'}; echo place-1;;\n"
                        f"list) printf 'place-1\\t{os.getpid()}\\n';;\ntype) ;;\n*) exit 2;;\nesac\n")
        stub.chmod(0o755)
        conf.write_text("driver=stub\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", "--story", "st", str(prompt))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertIn("driver: stub\n", out.stdout)
        self.assertRegex(out.stdout, rf"(?m)^run:    flowkit-driver-stub open st s2 {re.escape(str(repo.resolve()))} 'CLAUDE_CONFIG_DIR={re.escape(str(self.tmp))}/claude claude --remote-control ")
        self.assertNotIn("driver open", self.calls.read_text(), "a dry run opens nothing")
        out = subprocess.run([str(SPAWN_BIN), "--repo", str(repo), "--name", "s2", "--story", "st", str(prompt)],
                             capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertRegex(out.stdout, r"^SPAWNED driver=stub id=place-1 story=st name=s2 rc=pending prompt=\S+ created=1 try=1 listed=1\n$")
        opened = [l for l in self.calls.read_text().splitlines() if l.startswith("driver open")]
        self.assertEqual(len(opened), 1, opened)
        self.assertRegex(opened[0], rf"^driver open st s2 {re.escape(str(repo.resolve()))} CLAUDE_CONFIG_DIR={re.escape(str(self.tmp))}/claude claude --remote-control --name 's2' \"\$\(cat \S+\)\"$")
        self.assertRegex((self.tmp / "claude" / "stories" / "st.md").read_text(), r"> launched s2 · ")
        state = self.tmp / "claude" / "flowkit" / "sessions.json"
        self.assertEqual(json.loads(state.read_text())["places"]["stub place-1"]["story"], "st")
        # the session's start: it finds its place through the driver's list and takes the launch's record over
        self.env["CLAUDE_PID"] = str(os.getpid())
        self.assertEqual(self.handoff("refresh", str(repo), stdin=json.dumps({"session_id": sid})).returncode, 0)
        kept = json.loads(state.read_text())
        entry = kept["sessions"][sid]
        self.assertEqual((entry["backend"], entry["place"], entry["story"], kept["places"]), ("stub", "place-1", "st", {}))

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_tmux_says_which_config_folder_a_pane_s_shell_starts_with(self):
        """What a launch from ~/.claude asks it before it types: the server's environment, and before that the tmux session's."""
        spec = importlib.util.spec_from_file_location("flowkit_backend", PLUGIN / "scripts" / "backend.py")
        backend = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backend)
        sock = f"flowkit-folder-{os.getpid()}"

        def tmux(*args):
            subprocess.run(["tmux", "-L", sock, "-f", "/dev/null", *args], check=True, env={**self.env, "PATH": os.environ["PATH"], "CLAUDE_CONFIG_DIR": "/x/server's"})
        tmux("new-session", "-d", "-s", "one", "sleep 60")
        self.addCleanup(tmux, "kill-server")
        with mock.patch.dict(os.environ, {"FLOWKIT_TMUX_SOCKET": sock}):
            self.assertEqual(backend.TMUX.folder("=one:"), "/x/server's")
            tmux("set-environment", "-t", "one", "CLAUDE_CONFIG_DIR", "/x/session")
            self.assertEqual(backend.TMUX.folder("=one:"), "/x/session")
            tmux("set-environment", "-t", "one", "-r", "CLAUDE_CONFIG_DIR")
            self.assertEqual((backend.TMUX.folder("=one:"), backend.TMUX.folder("=new:")), ("", "/x/server's"),
                             "taken off there; and one still to be made starts with the server's")

    def test_handoff_conf_leaves_remote_control_and_pushing_off_at_every_launch(self):
        """The session's and its reporter's; a launch that waited in the queue reads the lines as they are when it starts."""
        repo, conf, prompt = self.spawn_repo(), self.tmp / "flowkit" / "handoff.conf", self.tmp / "p.md"
        prompt.write_text("hi\n")
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"""#!{sys.executable}
import json, os, sys
args, started = sys.argv[1:], {str(self.tmp / 'started')!r}
if args[:1] == ["agents"]:
    print('[{{"id": "abc123"}}]' if os.path.exists(started) else "[]")
elif args[:1] == ["--bg"]:
    print(json.dumps(args), file=open(started, "a"))
    print("backgrounded · abc123")
""")
        stub.chmod(0o755)
        slow = {"FLOWKIT_IGNORE_HOLD": "1"}

        def started(lines, *args):
            conf.write_text("driver=background\nreporter=on\n" + lines)
            (self.tmp / "started").unlink(missing_ok=True)
            out = subprocess.run([str(SPAWN_BIN), "--repo", str(repo), "--name", "s2", "--story", f"st{len(lines)}{len(args)}", "--force", *args, str(prompt)],
                                 capture_output=True, text=True, env={**self.env, **slow})
            self.assertEqual(out.returncode, 0, out.stderr)
            rows = [json.loads(line) for line in (self.tmp / "started").read_text().splitlines()]
            return out.stdout, [("--remote-control" in row, json.loads(row[row.index("--settings") + 1])) for row in rows]
        iso = {"worktree": {"bgIsolation": "none"}}
        xdg = {"XDG_CONFIG_HOME": str(self.tmp)}
        said, both = started("", "--no-rc")
        self.assertEqual(both, [(False, iso), (False, {"env": xdg, **iso})], "no line: as it was")
        off = {**iso, "permissions": {"deny": ["Bash(git push *)"]}, "remoteControlAtStartup": False}
        said, both = started("git_push=off\nremote_control=off\n")
        (reporter_rc, reporter), (rc, mine) = both
        self.assertEqual((reporter_rc, rc, said.count(" rc=off ")), (False, False, 2), "the reporter's too")
        variables = reporter.pop("env")
        self.assertEqual((reporter, mine), (off, {**off, "env": {**xdg, **variables}}))
        self.assertEqual((variables["GIT_CONFIG_COUNT"], variables["GIT_CONFIG_KEY_1"]), ("2", "push.gpgSign"))
        kept = sorted(path.name.rpartition("-")[0].rpartition("-")[2] for path in (self.tmp / "claude" / "spawned").glob("*-settings.json"))
        self.assertEqual(kept, ["reporter", "session"], "read by the shell from a file: a line this long is lost on a shell that is still starting")
        # a dry run says it and leaves nothing behind
        out = self.spawn("--repo", str(repo), "--name", "s9", str(prompt))
        self.assertRegex(out.stdout, r"(?m)^off:    Remote Control, git push \(handoff\.conf\)$")
        self.assertRegex(out.stdout, r"(?m)^run:    .* claude --bg --settings \"\$\(cat \S+/s9-\S+-session-settings\.json \|\| echo unreadable\)\" --name 's9' ",
                         "never an empty one, with which Claude Code 2.1.358 starts as if nothing were off")
        self.assertEqual([path.name for path in (self.tmp / "claude" / "spawned").iterdir() if path.name.startswith("s9-")], [])
        conf.write_text("driver=background\n")
        self.assertNotIn("off: ", self.spawn("--repo", str(repo), "--name", "s9", str(prompt)).stdout)

    def test_a_chain_is_not_told_to_push_where_no_slice_can(self):
        self.spawn_repo()
        for lines, end in (("", "mr-ready"), ("chain_end=merge\n", "merge"), ("chain_end=merge\ngit_push=off\n", "branch"), ("git_push=off\n", "branch")):
            (self.tmp / "flowkit" / "handoff.conf").write_text(lines)
            self.assertRegex(self.handoff("state", str(self.tmp / "data"), str(self.tmp / "repo")).stdout, rf"(?m)^chain-end: {end} \(", lines)

    def test_state_says_when_nobody_is_to_be_asked_where_a_chain_ends(self):
        self.spawn_repo()
        conf, record = self.tmp / "flowkit" / "handoff.conf", self.tmp / "flowkit" / "setup.json"
        def answered():
            out = self.handoff("state", str(self.tmp / "data"), str(self.tmp / "repo")).stdout
            return [line.partition(": ")[2] for line in out.splitlines() if line.startswith("chain-end-answered:")]
        change = lambda name, done=True: record.write_text(json.dumps({"version": 1, "person": "new", "changes": [
            {"name": name, "path": str(conf), "before": None, "after": "draft-mr", "done": done}]}))
        conf.write_text("chain_end=merge\n")
        self.assertEqual(answered(), [], "a line alone is what a close proposes")
        change("chain_end")
        self.assertEqual(answered(), ["flowkit's Set Up"])
        change("chain_end", done=False)
        self.assertEqual(answered(), [], "never written")
        change("autoclose")
        self.assertEqual(answered(), [], "another line of the setup's")
        change("chain_end")
        conf.write_text("driver=background\n")
        self.assertEqual(answered(), [], "the line was taken out: asked again")
        conf.write_text("chain_end=merge\ngit_push=off\n")
        record.unlink()
        self.assertEqual(answered(), ["pushing is off"])

    def test_a_pick_up_block_goes_into_no_doc_that_nobody_named(self):
        """It goes beside the story where the repo has no doc for it, and for somebody flowkit's Set Up set up whatever docs they
        have; a doc that holds a block, or was named once, is the one still."""
        repo, data, record = self.spawn_repo(), str(self.tmp / "data"), self.tmp / "flowkit" / "setup.json"
        git = lambda *words: subprocess.run(["git", "-C", str(repo), *words], check=True, capture_output=True)

        def where(at=repo):
            return [line.partition(": ")[2] for line in self.handoff("state", data, str(at)).stdout.splitlines() if line.startswith("pickup-")]
        self.assertEqual(where(), ["beside the story"])
        (repo / "PLAN.md").write_text("# Plan\n")
        self.assertEqual(where(), ["unknown", "PLAN.md"], "asked about once")
        change = {"name": "driver", "path": "x", "before": None, "after": "tmux", "done": True}
        for person, changes, found in (("yours", [change], ["unknown", "PLAN.md"]), ("new", [], ["unknown", "PLAN.md"]), ("new", [change], ["beside the story"])):
            record.write_text(json.dumps({"version": 1, "person": person, "changes": changes}))
            self.assertEqual(where(), found, person)
        (repo / "docs").mkdir()
        (repo / "docs" / "next.md").write_text("### WHERE TO PICK UP - 2026-12-01 10:00\n")
        git("add", "docs/next.md")
        self.assertEqual(where(), ["unknown", "docs/next.md"], "the doc that has a block, and no other")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "docs")
        git("worktree", "add", "-q", str(self.tmp / "copy"))
        self.assertIn("docs/next.md (remembered for ", self.handoff("pickup-doc", data, str(self.tmp / "copy"), "docs/next.md").stdout)
        self.assertEqual((where(), where(self.tmp / "copy")), (["docs/next.md"], ["docs/next.md"]), "once for every copy of the project")
        record.unlink()
        self.assertEqual(self.handoff("pickup-doc", data, str(repo), "-").stdout, f"pickup-doc: beside the story (remembered for {repo.resolve()})\n")
        self.assertEqual(where(self.tmp / "copy"), ["beside the story"])
        docs = Path(data) / "pickup-docs.json"
        docs.write_text(json.dumps({**json.loads(docs.read_text()), str((self.tmp / "copy").resolve()): "gone.md"}))
        self.assertEqual(where(self.tmp / "copy"), ["beside the story"], "a worktree's own doc from before is gone: the one for every copy")
        self.assertEqual(self.handoff("pickup-doc", data, str(repo), "../else.md").returncode, 1)

    def test_a_pick_up_block_is_kept_beside_its_story(self):
        kept = self.tmp / "claude" / "stories" / "my-story.pickup.md"
        block = "### WHERE TO PICK UP - 2026-12-28 10:00\nBranch: flowkit/my-story\nNot done / next: the second half\n"
        out = self.handoff("pickup", "My Story", stdin=f"\n{block}\n")
        self.assertEqual((out.returncode, out.stdout, kept.read_text()), (0, f"{kept}\n", block), out.stderr)
        newer = block.replace("10:00", "12:00")
        self.assertEqual((self.handoff("pickup", "my-story", stdin=newer).returncode, kept.read_text()), (0, newer), "in place of the one before")
        out = self.handoff("pickup", "my-story", stdin="Next: the second half\n")
        self.assertEqual((out.returncode, kept.read_text()), (1, newer))
        self.assertIn("a pick-up block has its heading, `### WHERE TO PICK UP`", out.stderr)
        self.assertEqual(self.handoff("save-text", "my-story", "pickup", stdin="Hi.\n").returncode, 1, "a text to send never takes its name")

    def test_a_queued_launch_carries_its_own_no_rc_and_not_the_line_s(self):
        repo, conf, prompt = self.spawn_repo(), self.tmp / "flowkit" / "handoff.conf", self.tmp / "p.md"
        prompt.write_text("hi\n")
        (self.tmp / "bin" / "claude").write_text("#!/bin/sh\nexit 1\n")  # `claude agents` does not answer: the gate queues
        for lines, args, carried in (("remote_control=off\ngit_push=off\n", (), False), ("", ("--no-rc",), True)):
            conf.write_text("driver=background\n" + lines)
            out = subprocess.run([str(SPAWN_BIN), "--repo", str(repo), "--name", f"q{len(args)}", "--story", f"q{len(args)}", *args, str(prompt)],
                                 capture_output=True, text=True, env={**self.env, "FLOWKIT_IGNORE_HOLD": "1"})
            self.assertEqual(out.returncode, 11, out.stderr)
            queued = max((self.tmp / "claude" / "capacity" / "queue").glob("*.json"), key=lambda path: int(path.stem))
            argv = json.loads(queued.read_text())["argv"]
            self.assertEqual(("--no-rc" in argv, any("settings" in word for word in argv)), (carried, False), argv)

    def test_spawn_copies_only_a_prompt_from_outside_the_store(self):
        repo = self.spawn_repo()
        store = self.tmp / "claude" / "spawned"
        store.mkdir()
        saved = store / "s2.md"
        saved.write_text("hi\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", str(saved))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertIn(f"prompt: {saved}\n", out.stdout)
        self.assertIn(f'"$(cat {saved})"', out.stdout)
        self.assertEqual([f.name for f in store.iterdir()], ["s2.md"], "the saved prompt is the record, kept")
        outside = self.tmp / "p.md"
        outside.write_text("hi\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", str(outside))
        copy = re.search(r"^prompt: (.*)$", out.stdout, re.M).group(1)
        self.assertRegex(copy, rf"^{re.escape(str(store))}/s2-\d{{8}}-\d{{6}}\.md$")
        self.assertIn(f'"$(cat {copy})"', out.stdout)

    def test_spawn_points_a_command_prompt_at_its_brief(self):
        repo = self.spawn_repo()
        store = self.tmp / "claude" / "spawned"
        store.mkdir()
        (store / "s2.md").write_text("/implement-story 1526354\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", str(store / "s2.md"))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertRegex(out.stdout, r'--append-system-prompt "\$\(cat \S+/s2-\d{8}-\d{6}-brief\.md\)" "\$\(cat '
                         + re.escape(str(store / "s2.md")))
        self.assertNotIn("shared:", out.stdout)
        kept = self.tmp / "claude" / "stories" / "st.pickup.md"
        kept.parent.mkdir(exist_ok=True)
        stub = self.tmp / "bin" / "claude"
        stub.write_text("#!/bin/sh\n[ \"$1\" = agents ] && echo '[]' || echo 'backgrounded · abc123'\n")
        for name, at in (("c1", "in this repo's pick-up doc (grep -rl 'WHERE TO PICK UP' --include='*.md' .)"), ("c2", f"in {kept}")):
            if name == "c2":
                kept.write_text("### WHERE TO PICK UP\n")
            out = subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", name, "--story", "st", str(store / "s2.md")],
                                 capture_output=True, text=True, env=self.env)
            self.assertEqual(out.returncode, 0, out.stderr)
            (brief,) = store.glob(f"{name}-*-brief.md")
            self.assertIn(f"of the WHERE TO PICK UP block {at}. Read it", brief.read_text())
        (store / "s3.md").write_text("Repo: /r   Session: s3\n\nToday: /implement-story is next\n")
        out = self.spawn("--repo", str(repo), "--name", "s3", str(store / "s3.md"))
        self.assertNotIn("--append-system-prompt", out.stdout, "a brief prompt is launched as before")

    def test_spawn_passes_no_chrome_only_while_the_chrome_question_is_unanswered(self):
        repo = self.spawn_repo()
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        conf, answer, asked = self.tmp / "flowkit" / "handoff.conf", self.tmp / "claude" / ".claude.json", self.tmp / "asked"

        def claude(version="2.1.328", flag="--no-chrome"):
            (self.tmp / "bin" / "claude").write_text(
                "#!/bin/sh\n"
                'case "$1" in\n'
                "  agents) echo '[]' ;;\n"
                f"  --version) echo version >> {asked}; echo '{version} (Claude Code)' ;;\n"
                f"  --help) echo help >> {asked}; echo '  {flag}   Turn off Claude in Chrome' ;;\n"
                "esac\n")

        def passed():
            out = self.spawn("--repo", str(repo), "--name", "s2", str(prompt))
            self.assertEqual((out.returncode, out.stderr), (0, ""))
            return "claude --bg --no-chrome --remote-control " in out.stdout

        claude()
        self.assertFalse(passed(), "answered no")
        answer.write_text('{"claudeInChromeDefaultEnabled": true}')
        self.assertFalse(passed(), "answered yes")
        answer.write_text("{")
        self.assertFalse(passed(), "an answer that cannot be read")
        self.assertFalse(asked.exists(), "claude is asked nothing")
        answer.write_text('{"numStartups": 3}')
        self.assertTrue(passed(), "never answered, and --help lists the flag")
        self.assertTrue(passed())
        self.assertEqual(asked.read_text().count("help"), 1, "--help is asked once for a version")
        claude(version="2.1.100", flag="--chrome")
        self.assertFalse(passed(), "a claude that does not know the flag")
        self.assertEqual(asked.read_text().count("help"), 2, "another version is asked again")
        claude()
        answer.unlink()
        self.assertTrue(passed(), "no .claude.json yet: never answered")
        asked.unlink()
        conf.write_text(conf.read_text() + "chrome=on\n")
        self.assertFalse(passed(), "chrome=on leaves the flag out")
        self.assertFalse(asked.exists())

    def held_spawn(self, flag_lines, **env):
        """A background-driver launch (no --dry-run) with ~/.claude/load-hold holding flag_lines,
        or no flag for None, polling every 0.1 s; `claude --bg` answers with an id that `claude
        agents` lists. Returns the running process, the flag and the story file."""
        repo = self.spawn_repo()
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then echo '[{{\"id\":\"abc123\",\"sessionId\":\"abc12300-0000-0000-0000-000000000000\"}}]'; "
                        f"else echo \"$@\" >> {self.calls}; echo 'backgrounded · abc123'; fi\n")
        flag = self.tmp / "claude" / "load-hold"
        if flag_lines is not None:
            flag.write_text("".join(line + "\n" for line in flag_lines))
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        proc = subprocess.Popen([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", "s2", "--story", "st",
                                 str(prompt)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**self.env, "FLOWKIT_HOLD_POLL": "0.1", **env})
        return proc, flag, self.tmp / "claude" / "stories" / "st.md"

    def test_spawn_writes_who_launched_on_its_line(self):
        """The nearest session `claude agents` lists among the launch's parent processes, by name and
        id, `you` with none; never the session CLAUDE_PID names, which a tmux server's panes inherit."""
        repo, prompt, story = self.spawn_repo(), self.tmp / "p.md", self.tmp / "claude" / "stories" / "st.md"
        prompt.write_text("hi\n")
        sleeper = subprocess.Popen(["sleep", "60"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        lead, rows = "1eadbeef-0000-4000-8000-000000000001", self.tmp / "rows.json"
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then cat {rows}; else echo 'backgrounded · abc123'; fi\n")
        elsewhere = {"pid": sleeper.pid, "name": "elsewhere", "sessionId": "e15e0000-0000-4000-8000-000000000002"}
        for n, (name, by) in enumerate((("lead", f"lead ({lead})"), ("a lead", f"a session ({lead})"), (None, "you")), 2):
            listed = [{"id": "abc123", "sessionId": "abc12300-0000-0000-0000-000000000000"}, elsewhere]
            rows.write_text(json.dumps(listed + ([{"pid": os.getpid(), "name": name, "sessionId": lead}] if name else [])))
            out = subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", f"s{n}", "--story", "st", str(prompt)],
                                 capture_output=True, text=True, env={**self.env, "CLAUDE_PID": str(sleeper.pid)})
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertRegex(story.read_text(), rf"\n> launched s{n} · [\d :-]+ · by {re.escape(by)}\n$")

    def test_spawn_writes_what_the_task_is_for_once(self):
        """--about: `> about <name> · <time> · <line>` after the launch's line, one line of at most 200 characters, while the
        story's file has none of a launch's; the To Do Check's gives way to it; a dry run and a one-off write none."""
        repo, prompt, stories = self.spawn_repo(), self.tmp / "p.md", self.tmp / "claude" / "stories"
        prompt.write_text("hi\n")
        stub = self.tmp / "bin" / "claude"
        stub.write_text("#!/bin/sh\nif [ \"$1\" = agents ]; then echo '[{\"id\":\"abc123\",\"sessionId\":\"abc12300-0000-0000-0000-000000000000\"}]'; "
                        "else echo 'backgrounded · abc123'; fi\n")

        def spawn(story, n, *more):
            return subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", f"{story}-s{n}", "--story", story, *more,
                                   str(prompt)], capture_output=True, text=True, env=self.env)
        said = "Ship the reminder\n\tfor the app, as https://gitlab.com/g/p/-/merge_requests/7 began it"
        out = spawn("st", 1, "--about", said)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertRegex((stories / "st.md").read_text(), r"^# st\n> launched st-s1 · [\d :-]+ · by you\n> about st-s1 · \d{4}-\d\d-\d\d "
                         r"\d\d:\d\d · Ship the reminder for the app, as https://gitlab\.com/g/p/-/merge_requests/7 began it\n$")
        self.assertEqual(spawn("st", 2, "--about", "Something else").returncode, 0)
        self.assertEqual((stories / "st.md").read_text().count("> about "), 1, "once: a later launch's goes unwritten")
        (stories / "old.md").write_text("# old\n## old-s1 · 2026-12-01 09:00\nNext: none\n> about to-do-check · 2026-12-08 18:00 · From the check\n")
        self.assertEqual(spawn("old", 2, "--about", "x" * 250).returncode, 0)
        self.assertRegex((stories / "old.md").read_text(), r"\n> about to-do-check · [^\n]*\n> launched old-s2 · [^\n]*\n"
                         rf"> about old-s2 · [\d :-]+ · {'x' * 199}…\n$", "the check's line gives way to a launch's")
        out = spawn("dash", 1, "--about", "-how the board reads a step")
        self.assertEqual((out.returncode, out.stderr), (0, ""), "a line that starts with a dash passes the capacity gate as any other")
        self.assertRegex((stories / "dash.md").read_text(), r"\n> about dash-s1 · [\d :-]+ · -how the board reads a step\n$")
        self.assertEqual(subprocess.run([str(SPAWN_BIN), "--dry-run", "--repo", str(repo), "--name", "dry-s1", "--story", "dry",
                                         "--about", "x", str(prompt)], capture_output=True, env=self.env).returncode, 0)
        self.assertFalse((stories / "dry.md").exists())
        out = subprocess.run([str(SPAWN_BIN), "--no-rc", "--single", "--repo", str(repo), "--name", "one", "--about", "x"],
                             capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr), (0, "about: not written, a one-off has no story file\n"))
        out = spawn("st", 3, "--about", " \n ")
        self.assertEqual((out.returncode, out.stderr), (2, "--about takes a line of what the task is for\n"))

    def test_spawn_writes_who_asked_before_its_launch(self):
        """--asked-by: `> asked <name> · <time> · <who>` before the launch's `> launched` line, at every launch that
        carries it; made one line, refused empty or past 100 characters; a dry run and a one-off write none."""
        repo, prompt, stories = self.spawn_repo(), self.tmp / "p.md", self.tmp / "claude" / "stories"
        prompt.write_text("hi\n")
        stub = self.tmp / "bin" / "claude"
        stub.write_text("#!/bin/sh\nif [ \"$1\" = agents ]; then echo '[{\"id\":\"abc123\",\"sessionId\":\"abc12300-0000-0000-0000-000000000000\"}]'; "
                        "else echo 'backgrounded · abc123'; fi\n")

        def spawn(story, n, *more):
            return subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", f"{story}-s{n}", "--story", story, *more,
                                   str(prompt)], capture_output=True, text=True, env=self.env)
        out = spawn("st", 1, "--asked-by", "Dana,\n Slack")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertRegex((stories / "st.md").read_text(), r"^# st\n> asked st-s1 · \d{4}-\d\d-\d\d \d\d:\d\d · Dana, Slack\n"
                         r"> launched st-s1 · [\d :-]+ · by you\n$")
        self.assertEqual(spawn("st", 2).returncode, 0)
        self.assertEqual(spawn("st", 3, "--asked-by", "-Sam").returncode, 0, "a dash passes the capacity gate as any other")
        self.assertRegex((stories / "st.md").read_text(), r"\n> launched st-s2 · [^\n]*\n> asked st-s3 · [\d :-]+ · -Sam\n> launched st-s3 ",
                         "a launch without it writes none: the mark is no line of the story's for good")
        self.assertEqual(subprocess.run([str(SPAWN_BIN), "--dry-run", "--repo", str(repo), "--name", "dry-s1", "--story", "dry",
                                         "--asked-by", "Sam", str(prompt)], capture_output=True, env=self.env).returncode, 0)
        self.assertFalse((stories / "dry.md").exists())
        out = subprocess.run([str(SPAWN_BIN), "--no-rc", "--single", "--repo", str(repo), "--name", "one", "--asked-by", "Sam"],
                             capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr), (0, "asked-by: not written, a one-off has no story file\n"))
        for who in (" \n ", "x" * 101):
            out = spawn("st", 4, "--asked-by", who)
            self.assertEqual((out.returncode, out.stderr), (2, '--asked-by takes who asked, "<name>, <where>", in at most 100 characters\n'))
        self.assertEqual(spawn("st", 4, "--asked-by", "x" * 100).returncode, 0)

    def test_spawn_writes_the_hand_over_it_launches_for(self):
        """`> handover <id> · <name> · <time>` before the launch's `> launched` line: the id --handover names, else the
        launching session's newest hand-over read in the turn it is in (the prompt that began it, or a line queued
        while it worked); none where it read none, nor in a later turn that another session's message began; a queued
        launch's at its queueing; an id never recorded is refused."""
        repo, prompt, story = self.spawn_repo(), self.tmp / "p.md", self.tmp / "claude" / "stories" / "st.md"
        prompt.write_text("hi\n")
        lead, rows = "1eadbeef-0000-4000-8000-000000000001", self.tmp / "rows.json"
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then cat {rows}; else echo 'backgrounded · abc123'; fi\n")
        rows.write_text(json.dumps([{"id": "abc123", "sessionId": "abc12300-0000-0000-0000-000000000000"},
                                    {"pid": os.getpid(), "name": "lead", "sessionId": lead}]))
        at = time.time() - 600
        file = self.tmp / "claude" / "flowkit" / "handovers.jsonl"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("".join(json.dumps({"id": hid, "at": int((at + n * 60) * 1000), "session": lead, "name": "lead",
                                            "workspace": "default", "text": hid}) + "\n" for n, hid in enumerate(("0123abcd", "4567cdef"))))

        def spawn(n, *more, env=None):
            return subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", f"s{n}", "--story", "st", *more, str(prompt)],
                                  capture_output=True, text=True, env=env or self.env)

        def last(n):
            return story.read_text().split("\n")[-n - 1:-1]

        self.assertEqual(spawn(1, "--handover", "0123abcd").returncode, 0)
        self.assertRegex("\n".join(last(2)), rf"^> handover 0123abcd · s1 · [\d :-]+\n> launched s1 · [\d :-]+ · by lead \({lead}\)$")
        self.handover_transcript(lead, ("you", "start it [hand-over 0123abcd]", at + 1), ("queued", "and this [hand-over 4567cdef]", at + 61))
        self.assertEqual(spawn(2).returncode, 0)
        self.assertRegex(last(2)[0], r"^> handover 4567cdef · s2 · [\d :-]+$", "a line queued while it worked")
        self.handover_transcript(lead, ("you", "start it [hand-over 0123abcd]", at + 1))
        self.assertEqual(spawn(3).returncode, 0)
        self.assertRegex(last(2)[0], r"^> handover 0123abcd · s3 · [\d :-]+$", "its prompt")
        self.handover_transcript(lead, ("you", "start it [hand-over 0123abcd]", at + 1), ("you", "and the docs", at + 100))
        self.assertEqual(spawn(4).returncode, 0)
        self.assertRegex(last(2)[0], r"^> launched s3 · ", "the turn's prompt has none: no line")
        self.handover_transcript(lead, ("you", "start it [hand-over 0123abcd]", at + 1), ("session", "s1 closed", at + 100))
        self.assertEqual(spawn(7).returncode, 0)
        self.assertRegex(last(2)[0], r"^> launched s4 · ", "a later turn, which another session's message began: no line")
        for wrong, why in (("fedcba98", "names no hand-over that `flowkit-session hand` recorded"),
                           ("0123ABCD", "takes a hand-over's id, as `flowkit-session hand` printed it")):
            out = spawn(5, "--handover", wrong)
            self.assertEqual((out.returncode, out.stderr), (2, f"--handover {why}: '{wrong}'\n"))
        self.assertNotIn("s5", story.read_text())
        hold = self.tmp / "claude" / "capacity" / "restart-hold"  # every launch waits in the queue
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text(json.dumps({"at": time.time(), "by": "you"}))
        out = spawn(6, "--handover", "4567cdef", env={**self.env, "FLOWKIT_CAPACITY_BOOT": str(time.time() - 86400)})
        self.assertEqual(out.returncode, 11, out.stderr)
        self.assertRegex("\n".join(last(2)), r"^> handover 4567cdef · s6 · [\d :-]+\n> queued s6 · [\d :-]+ · #1, ")

    def test_spawn_waits_while_the_load_hold_is_set(self):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        proc, flag, story = self.held_spawn([now, "free memory 9%"])
        time.sleep(1)
        self.assertIsNone(proc.poll(), "held")
        self.assertFalse(self.calls.exists(), "nothing launched while held")
        self.assertRegex(story.read_text(), r"^# st\n> held s2 · \d{4}-\d\d-\d\d \d\d:\d\d · free memory 9%\n$")
        flag.unlink()
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, err)
        self.assertRegex(out, r"^SPAWNED driver=background id=abc123 story=st name=s2 rc=off prompt=\S+ listed=1\n$")
        self.assertRegex(err, r"^launch held: free memory 9%; waiting until \S+/load-hold is gone, checking every "
                         r"0\.1 s\nlaunch hold lifted after 0 min; launching\n$")
        self.assertEqual(story.read_text().count("> held"), 1, "said once")
        self.assertIn("--bg", self.calls.read_text())

    def test_a_close_and_a_launchs_end_start_a_missing_watch_poller(self):
        watches = self.tmp / "claude" / "flowkit" / "watches"
        watches.mkdir(parents=True)
        self.env["FLOWKIT_WATCH_POLL"] = "0.2"
        close = "## s1 · 2026-10-27 12:00\nSession: x · Repo: /r\nNext: none\n"

        def poller():
            try:
                return int((watches / "poller.pid").read_text())
            except (OSError, ValueError):
                return None

        def comes_and_goes(after):
            deadline = time.time() + 10
            while poller() is None:
                self.assertLess(time.time(), deadline, f"no poller {after}")
                time.sleep(0.05)
            (watches / "probe.json").unlink()  # with its last watch the poller goes
            while poller() is not None:
                self.assertLess(time.time(), deadline, "the poller stayed with no watch open")
                time.sleep(0.05)

        self.addCleanup(lambda: poller() and os.kill(poller(), 15))
        self.handoff("record", "my-story", stdin=close)
        time.sleep(0.5)
        self.assertEqual(list(watches.iterdir()), [], "no watch is open: nothing is started")
        (watches / "probe.json").write_text(json.dumps({"name": "probe", "state": "fixing"}))
        self.handoff("record", "my-story", stdin=close)
        comes_and_goes("after a close")
        (watches / "probe.json").write_text(json.dumps({"name": "probe", "state": "fixing"}))
        proc, _, _ = self.held_spawn(None)
        out, err = proc.communicate(timeout=10)
        self.assertIn("SPAWNED driver=background", out, err)
        comes_and_goes("after a launch's end")

    def test_spawn_ignores_a_stale_load_hold(self):
        proc, _, story = self.held_spawn(["2026-01-01T00:00:00+00:00", "swap 9 GB"])
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, err)
        self.assertRegex(err, r"^launch hold ignored, stale: set \d+ min ago \(swap 9 GB\)\n$")
        self.assertRegex(story.read_text(), r"> hold ignored s2 · .* · stale, set \d+ min ago · swap 9 GB\n")
        self.assertIn("SPAWNED driver=background", out)

    def test_spawn_skips_the_load_hold_on_the_override(self):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        proc, _, story = self.held_spawn([now, "free memory 9%"], FLOWKIT_IGNORE_HOLD="1")
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(err, "launch hold ignored, FLOWKIT_IGNORE_HOLD is set: free memory 9%\n")
        self.assertRegex(story.read_text(), r"^# st\n> launched s2 · [\d :-]+ · by you\n$", "nothing to say but the launch")
        self.assertIn("SPAWNED driver=background", out)

    def test_spawn_without_a_load_hold_says_nothing(self):
        proc, _, story = self.held_spawn(None)
        out, err = proc.communicate(timeout=10)
        self.assertEqual((proc.returncode, err), (0, ""))
        self.assertRegex(story.read_text(), r"^# st\n> launched s2 · \d{4}-\d\d-\d\d \d\d:\d\d · by you\n$")
        self.assertIn("SPAWNED driver=background", out)

    def test_spawn_dry_run_reports_the_load_hold_without_waiting(self):
        repo = self.spawn_repo()
        (self.tmp / "claude" / "load-hold").write_text(datetime.now().isoformat() + "\nfree memory 9%\n")
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        out = self.spawn("--repo", str(repo), "--name", "s2", "--story", "st", str(prompt))
        self.assertEqual(out.returncode, 0)
        self.assertRegex(out.stderr, r"^launch held: free memory 9%; a launch would wait until \S+ is gone\n$")
        self.assertFalse((self.tmp / "claude" / "stories" / "st.md").exists())

    def spawn_in_tmux(self, exits, dialog="", stopped=False, more=()):
        """A throwaway tmux server whose one pane runs bash with a fake `claude` first on its PATH:
        the first `exits` launches exit 1 at once, the next writes its pid and sleeps; `claude
        agents --json` lists that pid once the file is there. With `dialog` the launch prints it
        and sleeps, never listed. With `stopped` the pane's shell first waits for a line from the
        fifo `wake` (a builtin, no process under it): it reads nothing typed into it until then.
        Returns the pane id and the run."""
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=tmux\nreporter=off\n")
        (self.tmp / "bin" / "tmux").unlink()
        pidfile, launches, screen = self.tmp / "claude.pid", self.tmp / "launches", self.tmp / "screen"
        screen.write_text(dialog)
        fake = self.tmp / "bin" / "claude"
        fake.write_text(
            "#!/bin/sh\n"
            f"if [ \"$1\" = agents ]; then\n"
            f"  if [ -f {pidfile} ]; then printf '[{{\"name\":\"s2\",\"pid\":%s,\"kind\":\"interactive\","
            f"\"status\":\"idle\",\"cwd\":\"{repo}\"}}]' \"$(cat {pidfile})\"; else echo '[]'; fi\n"
            "  exit 0\n"
            "fi\n"
            f"echo launch >> {launches}\n"
            f"if [ \"$(wc -l < {launches})\" -le {exits} ]; then echo 'claude: boom' >&2; exit 1; fi\n"
            + (f"cat {screen}\n" if dialog else f"echo $$ > {pidfile}\n") +
            "exec sleep 30\n")
        fake.chmod(0o755)
        sock = f"flowkit-test-{os.getpid()}"
        home = {**os.environ, "HOME": self.env["HOME"]}  # the pane's bash keeps its history there
        self.tmux = real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True, env=home)
        self.addCleanup(real, "kill-server")
        real("-f", "/dev/null", "new-session", "-d", "-x", "200", "-y", "50", "/bin/bash --noprofile --norc")
        pane = real("list-panes", "-F", "#{pane_id}").stdout.split()[0]
        real("set-option", "-p", "-t", pane, "@flowkit_parked", "1")  # the tick's stamp of the pane's last session
        # Typed, not `new-session -e`: tmux starts the command through the user's shell, whose rc
        # files rewrite PATH. The pane must never reach the real claude.
        which = self.tmp / "which"
        real("send-keys", "-t", pane, f"export PATH={self.tmp / 'bin'}:$PATH; command -v claude > {which}.tmp && mv {which}.tmp {which}; clear", "Enter")
        deadline = time.time() + 5
        while time.time() < deadline and not which.exists():
            time.sleep(0.05)
        self.assertEqual(which.read_text().strip(), str(fake), "the pane sees the fake claude")
        if stopped:
            os.mkfifo(self.tmp / "wake")
            # in a loop: making the tab the story's resizes the pane, and the signal ends a waiting `read`
            real("send-keys", "-t", pane, f"until read < {self.tmp / 'wake'}; do :; done", "Enter")
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        out = subprocess.run([str(SPAWN_BIN), "--tmux-socket", sock, "--pane", pane, "--no-rc", "--repo", str(repo),
                              "--name", "s2", *more, str(prompt)], capture_output=True, text=True, env=self.env)
        return pane, out, launches

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_types_the_launch_again_when_claude_exits_at_start_up(self):
        pane, out, launches = self.spawn_in_tmux(exits=1)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, rf"^SPAWNED pane=\d+ id={pane} tab=\S+ story=s2 name=s2 rc=off prompt=\S+ created=0 try=2 listed=1\n$")
        self.assertEqual(out.stderr, f"warning: session 's2' exited at start-up in {pane}; typed again\n")
        self.assertEqual(launches.read_text(), "launch\nlaunch\n")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_gives_up_when_claude_exits_twice(self):
        pane, out, launches = self.spawn_in_tmux(exits=2)
        self.assertEqual(out.returncode, 10)
        self.assertEqual(out.stdout, "", "no SPAWNED line")
        self.assertEqual(out.stderr, f"warning: session 's2' exited at start-up in {pane}; typed again\n"
                         f"session 's2' exited twice at start-up in pane {pane}; its output is in the pane\n")
        self.assertEqual(launches.read_text(), "launch\nlaunch\n")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_reports_a_session_parked_at_a_start_up_prompt(self):
        hints = " Enter to confirm · Esc to cancel"
        pane, out, launches = self.spawn_in_tmux(exits=0, dialog="─" * 60 + "\n Accessing workspace:\n\n /Users/me/repo\n\n"
                                                 " ❯ No, exit\n   Yes, I trust this folder\n\n" + hints + "\n")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, rf"^SPAWNED pane=\d+ id={pane} tab=\S+ story=s2 name=s2 rc=off prompt=\S+ created=0 try=1 "
                         r"listed=0 parked=Accessing workspace:\n$")
        self.assertEqual(out.stderr, f"warning: session 's2' is parked at a start-up prompt in {pane} "
                         "(Accessing workspace:); answer it in the pane\n")
        self.assertRegex((self.tmp / "claude" / "stories" / "s2.md").read_text(),
                         r"\n> parked s2 · \d{4}-\d\d-\d\d \d\d:\d\d · Accessing workspace:\n$")
        self.assertEqual(launches.read_text(), "launch\n", "typed once")
        self.assertEqual(self.tmux("capture-pane", "-p", "-t", pane).stdout.rstrip().splitlines()[-1], hints,
                         "nothing was typed at the prompt")
        self.assertEqual(self.tmux("show-options", "-pqv", "-t", pane, "@flowkit_parked").stdout, "",
                         "the launch clears the stamp of the pane's last session")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_reports_a_slow_start_as_a_launch_that_is_not_listed_yet(self):
        pane, out, launches = self.spawn_in_tmux(exits=0, dialog="warming up\n")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, rf"^SPAWNED pane=\d+ id={pane} tab=\S+ story=s2 name=s2 rc=off prompt=\S+ created=0 try=1 listed=0\n$")
        self.assertEqual(out.stderr, f"warning: no session 's2' came up in {pane} within 15s; check the pane (a folder trust prompt?)\n")
        self.assertEqual(launches.read_text(), "launch\n", "its line ran: typed once, nothing taken back")
        self.assertEqual(list((self.tmp / "claude" / "flowkit" / "typed").iterdir()), [], "the line removed its token")
        self.assertEqual(self.capacity_state()[2], ["launch"])

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_a_line_that_never_ran_is_taken_back_the_launch_queued_and_nothing_starts_later(self):
        pane, out, launches = self.spawn_in_tmux(exits=0, stopped=True)
        why = f"the line typed for 's2' into pane {pane} never ran and was taken back"
        self.assertEqual((out.returncode, out.stderr), (11, ""))
        self.assertRegex(out.stdout, rf"^QUEUED #1, ~\d\d:\d\d · id=1 · {why}\n$")
        entry = json.loads((self.tmp / "claude" / "capacity" / "queue" / "1.json").read_text())
        self.assertEqual((entry["name"], entry["tries"], entry["why"]), ("s2", 1, why))
        self.assertAlmostEqual(entry["retry"], time.time() + 300, delta=30)
        self.assertNotIn("--pane", entry["argv"], "tried again in the story's own tab")
        self.assertEqual(self.capacity_state(), ({}, [], ["launch", "queue"]), "what the gate gave it is back")
        self.assertRegex((self.tmp / "claude" / "stories" / "s2.md").read_text(),
                         rf"\n> launched s2 · [\d :-]+ · by you\n> queued s2 · [\d :-]+ · #1, ~\d\d:\d\d · id=1 · {why}\n$")
        kept = json.loads((self.tmp / "claude" / "flowkit" / "sessions.json").read_text())
        self.assertEqual((kept["places"], list((self.tmp / "claude" / "flowkit" / "typed").iterdir())), ({}, []),
                         "the claim and the token are gone")
        # the pane was not made for the launch: it stays, and its shell, once awake, starts nothing
        woke = self.tmp / "woke"
        self.tmux("send-keys", "-t", pane, f"echo awake > {woke}", "Enter")
        wake = os.open(self.tmp / "wake", os.O_WRONLY | os.O_NONBLOCK)
        os.write(wake, b"\n")
        os.close(wake)
        deadline = time.time() + 10
        while time.time() < deadline and not woke.exists():
            time.sleep(0.05)
        self.assertTrue(woke.exists(), "the shell read what was typed")
        self.assertFalse(launches.exists(), "the line taken back started no session")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_writes_what_the_pane_was_opened_for(self):
        pane, out, _ = self.spawn_in_tmux(exits=0)
        self.assertEqual(out.returncode, 0, out.stderr)
        kept = json.loads((self.tmp / "claude" / "flowkit" / "sessions.json").read_text())
        record = kept["places"][f"tmux {pane}"]
        self.assertEqual((record["story"], record["adhoc"], kept["sessions"]), ("s2", False, {}))
        self.assertAlmostEqual(record["born"], time.time(), delta=60)

    def test_spawn_files_a_launch_under_its_workspace(self):
        """The five that can name it, in their order, as a dry run says them; the line a real launch
        writes into the story's file, once, and again when the file has none; the session's entry."""
        repo = self.spawn_repo()
        listed = self.tmp / "flowkit" / "workspaces.conf"
        listed.write_text(f"[studio]\nfolder = {repo}\n[mobile]\n[notes]\n")
        stub = self.tmp / "bin" / "claude"
        sid = "abc12300-0000-0000-0000-000000000000"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then echo '[{{\"id\":\"abc123\",\"sessionId\":\"{sid}\"}}]'; "
                        f"else echo \"$@\" >> {self.calls}; echo 'backgrounded · abc123'; fi\n")
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        state = self.tmp / "claude" / "flowkit"
        state.mkdir()
        (state / "sessions.json").write_text(json.dumps({"sessions": {"me": {"pid": os.getpid(), "workspace": "mobile"}}}))
        story = self.tmp / "claude" / "stories" / "st.md"

        def spawn(*more, env=None):
            return subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--story", "st", *more, str(prompt)],
                                  capture_output=True, text=True, env={**self.env, **(env or {})})

        def said(*more, env=None):
            out = spawn("--dry-run", "--name", "st-s1", *more, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            return next((line for line in out.stdout.splitlines() if line.startswith("workspace: ")), ""), out.stderr

        inside = {"CLAUDE_PID": str(os.getpid())}
        self.assertEqual(said(), ("workspace: studio (it lists the repo's folder)", ""))
        self.assertEqual(said(env=inside), ("workspace: mobile (the calling session's)", ""))
        self.assertEqual(said("--workspace", "notes", env=inside), ("workspace: notes (--workspace)", ""))
        self.assertEqual(said("--from-watch", "repo!12", env=inside)[0], "workspace: studio (it lists the repo's folder)",
                         "a watch's launch has no calling session, whatever process starts it")
        out = spawn("--dry-run", "--name", "st-s1", "--workspace", "nope")
        self.assertEqual((out.returncode, out.stdout, out.stderr),
                         (2, "", f"no workspace named 'nope' in {listed}, which lists: default, mobile, notes, studio\n"))
        self.assertFalse(story.exists(), "a dry run writes nothing")
        # a real launch writes the story's line before its own, and the session is filed with it
        out = spawn("--name", "st-s1", env=inside)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(story.read_text(), r"^# st\n> workspace st-s1 · \d{4}-\d\d-\d\d \d\d:\d\d · mobile\n> launched st-s1 · [^\n]*\n$")
        self.assertEqual(json.loads((state / "sessions.json").read_text())["sessions"][sid]["workspace"], "mobile")
        # from then on the story's own wins, and no launch writes the line again
        self.assertEqual(said("--workspace", "notes"), ("workspace: mobile (the story's own)",
                                                        "workspace: mobile, the story's own; --workspace notes is not taken\n"))
        self.assertEqual(spawn("--name", "st-s2", "--workspace", "notes").returncode, 0)
        self.assertEqual(story.read_text().count("> workspace "), 1)
        self.assertEqual(json.loads((state / "sessions.json").read_text())["sessions"][sid]["workspace"], "mobile")
        # a file that has lost the line gets it again from the next launch
        story.write_text("".join(line for line in story.read_text().splitlines(True) if not line.startswith("> workspace ")))
        self.assertEqual(spawn("--name", "st-s3").returncode, 0)
        self.assertRegex(story.read_text(), r"\n> workspace st-s3 · [^\n]* · studio\n> launched st-s3 · [^\n]*\n$")
        # nothing names one: no line, and a one-off has no story file to write it in
        listed.write_text("[studio]\n[mobile]\n")
        self.assertEqual(said("--story", "other"), ("", ""))
        self.assertEqual(spawn("--name", "ot-s1", "--story", "other").returncode, 0)
        self.assertNotIn("workspace", (self.tmp / "claude" / "stories" / "other.md").read_text())
        out = subprocess.run([str(SPAWN_BIN), "--dry-run", "--single", "--repo", str(repo), "--name", "one", "--workspace", "mobile"],
                             capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, [l for l in out.stdout.splitlines() if l.startswith("workspace: ")]),
                         (0, ["workspace: mobile (--workspace)"]), out.stderr)

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_writes_the_workspace_with_what_the_pane_was_opened_for(self):
        pane, out, _ = self.spawn_in_tmux(exits=0, more=("--workspace", "default"))
        self.assertEqual(out.returncode, 0, out.stderr)
        kept = json.loads((self.tmp / "claude" / "flowkit" / "sessions.json").read_text())
        self.assertEqual(kept["places"][f"tmux {pane}"]["workspace"], "default")
        self.assertRegex((self.tmp / "claude" / "stories" / "s2.md").read_text(), r"\n> workspace s2 · [^\n]* · default\n> launched s2 · ")

    def test_a_launch_queued_by_0_15_0_and_one_queued_today_go_to_the_same_place(self):
        """A queue entry of 0.15.0 or older replays with the tmux server and session by name, one of
        today with the driver's own word: the same pick, asked of the same server and session."""
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=tmux\nreporter=on\n")
        prompt = self.tmp / "claude" / "spawned" / "st-s2.md"
        prompt.parent.mkdir()
        prompt.write_text("hi\n")
        env = {k: v for k, v in self.env.items() if k not in ("TMUX", "TMUX_PANE")}

        def replay(*where):
            self.calls.unlink(missing_ok=True)
            out = subprocess.run([str(SPAWN_BIN), "--dry-run", "--repo", str(repo), "--name", "st-s2", "--story", "st", *where,
                                  str(prompt)], capture_output=True, text=True, env=env)
            self.assertEqual((out.returncode, out.stderr), (0, ""))
            return out.stdout, self.calls.read_text().splitlines()

        old, new = replay("--tmux-socket", "srv", "--tmux-session", "main"), replay("--target", "srv/main")
        self.assertEqual(old, new)
        self.assertIn("story:  st (starts st-report in slot 1)\ntab:    new tab st after the last one\n", new[0])
        self.assertTrue(new[1] and all(call.startswith("tmux -L srv ") for call in new[1]), new[1])
        self.assertTrue([call for call in new[1] if " list-windows -t =main: " in call], new[1])
        none = subprocess.run([str(SPAWN_BIN), "--dry-run", "--repo", str(repo), "--name", "st-s2", str(prompt)],
                              capture_output=True, text=True, env=env)
        self.assertEqual((none.returncode, none.stdout), (3, ""), "neither named nor inside tmux")
        self.assertRegex(none.stderr, r"^not inside tmux; start the session by hand: cd '\S+' && CLAUDE_CONFIG_DIR=\S+/claude claude --remote-control "
                         r"--name 'st-s2' \"\$\(cat \S+/st-s2\.md\)\"\n$")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_spawn_keeps_the_caller_s_plugin_directories_off_the_new_pane_s_path(self):
        """tmux starts a pane a script creates with the script's PATH: a spawn from a session would
        hand that session's plugin bin/ directories, an older release's among them, to the next."""
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=tmux\nreporter=off\n")
        (self.tmp / "bin" / "tmux").unlink()
        pidfile, given = self.tmp / "claude.pid", self.tmp / "given"
        fake = self.tmp / "bin" / "claude"
        fake.write_text(
            "#!/bin/sh\n"
            f"if [ \"$1\" = agents ]; then\n"
            f"  if [ -f {pidfile} ]; then printf '[{{\"name\":\"st-s1\",\"pid\":%s,\"kind\":\"interactive\","
            f"\"status\":\"idle\",\"cwd\":\"{repo}\"}}]' \"$(cat {pidfile})\"; else echo '[]'; fi\n"
            "  exit 0\n"
            "fi\n"
            f"echo $$ > {pidfile}\n"
            "exec sleep 30\n")
        fake.chmod(0o755)
        env = {k: v for k, v in self.env.items() if k not in ("TMUX", "TMUX_PANE", "CLAUDE_PID")}
        env["TMUX_TMPDIR"] = str(self.tmp)  # a server of its own: nothing reaches the user's tmux
        sock = f"fp-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True, env=env)
        self.addCleanup(real, "kill-server")
        # every new pane writes down the PATH tmux gave it, then is a bare bash with the fake claude first
        shell = f"env PATH={self.tmp / 'bin'}:/usr/bin:/bin /bin/bash --noprofile --norc"
        real("-f", "/dev/null", "new-session", "-d", "-s", "main", "-x", "200", "-y", "50", shell)
        real("set-option", "-g", "default-shell", "/bin/sh")
        real("set-option", "-g", "default-command", f"echo \"$PATH\" >> {given}; exec {shell}")
        stale = self.tmp / "claude" / "plugins" / "cache" / "market" / "handoff" / "0.0.1" / "bin"
        env["PATH"] = f"{self.tmp / 'bin'}:{stale}:{env['PATH']}:{stale.parent.parent / '0.0.2' / 'bin'}/"
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        out = subprocess.run([str(SPAWN_BIN), "--tmux-socket", sock, "--tmux-session", "main", "--no-rc", "--repo", str(repo),
                              "--name", "st-s1", "--story", "st", str(prompt)], capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        (path,) = given.read_text().splitlines()  # the one pane the spawn created
        self.assertIn(str(self.tmp / "bin"), path.split(":"), "the caller's PATH")
        self.assertEqual([p for p in path.split(":") if "/plugins/cache/" in p], [], "without its plugin directories")

    def capacity_state(self):
        """What the capacity state holds: resource -> holder, the launching pids, the log's events."""
        state = self.tmp / "claude" / "capacity"
        log = state / "log.jsonl"
        return ({p.stem: json.loads(p.read_text())["session"] for p in (state / "resources").glob("*.json")},
                sorted(p.stem for p in (state / "launching").glob("*.json")),
                [json.loads(line)["event"] for line in log.read_text().splitlines()] if log.exists() else [])

    def test_spawn_gives_back_what_it_took_when_the_launch_fails(self):
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "capacity.conf").write_text(f"[{repo}]\nresource simulator = a device check\n")
        stub = self.tmp / "bin" / "claude"
        stub.write_text("#!/bin/sh\nif [ \"$1\" = agents ]; then echo '[]'; else echo boom; exit 1; fi\n")
        prompt = self.tmp / "p.md"
        prompt.write_text("Repo: /r   Session: s2\nNeeds: simulator\n\nToday: x\n")
        out = subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", "s2", "--story", "st", str(prompt)],
                             capture_output=True, text=True, env=self.env)
        self.assertEqual(out.returncode, 9, out.stderr)
        self.assertEqual(self.capacity_state(), ({}, [], ["take", "launch", "release"]), "taken, then given back")
        self.assertRegex((self.tmp / "claude" / "stories" / "st.md").read_text(), r"> launched s2 · ")

    def test_spawn_from_a_watch_is_marked_and_reads_the_tree_after_the_gate(self):
        """A watch's fix slice for a repository of one checkout: queued behind the slice whose
        uncommitted work is in the tree, refused for a dirty tree only once the gate let it through."""
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "capacity.conf").write_text(f"[{repo}]\ncheckouts = 1\n")
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = agents ]; then echo '[{{\"id\":\"abc123\",\"sessionId\":\"abc12300-0000-0000-0000-000000000000\"}}]'; "
                        f"else echo \"$@\" >> {self.calls}; echo 'backgrounded · abc123'; fi\n")
        prompt = self.tmp / "p.md"
        prompt.write_text("Repo: /r   Session: st-fix-1\nNeeds: none\nLeft: 0\n\nToday: the fix.\n")
        state = self.tmp / "claude" / "capacity"
        lease = state / "resources" / "repo-checkout.json"
        lease.parent.mkdir(parents=True)
        lease.write_text(json.dumps({"session": f"launch:{os.getpid()}", "name": "st-s2", "taken": time.time()}))
        (repo / "work.txt").write_text("the running slice's\n")

        def spawn(*more):
            return subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", "st-fix-1", "--story", "st", *more,
                                   str(prompt)], capture_output=True, text=True, env=self.env)

        self.assertEqual(spawn().returncode, 6, "any other launch is refused for the dirty tree first")
        out = spawn("--from-watch", "repo!12")
        self.assertEqual(out.returncode, 11, out.stderr)
        self.assertRegex(out.stdout, r"^QUEUED #1, ~\d\d:\d\d · id=1 · busy: repo-checkout is held by st-s2 since \d\d:\d\d\n$")
        entry = json.loads((state / "queue" / "1.json").read_text())
        self.assertEqual((entry["watch"], entry["by"], entry["argv"][-3:-1]), ("repo!12", "watch", ["--from-watch", "repo!12"]))
        (state / "queue" / "1.json").unlink()
        lease.unlink()
        out = spawn("--from-watch", "repo!12")
        self.assertEqual(out.returncode, 6, out.stderr)
        self.assertEqual(self.capacity_state()[:2], ({}, []), "what the gate took is given back")
        (repo / "work.txt").unlink()
        out = spawn("--from-watch", "repo!12")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("SPAWNED driver=background id=abc123 story=st name=st-fix-1 ", out.stdout)
        self.assertRegex((self.tmp / "claude" / "stories" / "st.md").read_text(),
                         r"\n> launched st-fix-1 · \d{4}-\d\d-\d\d \d\d:\d\d · launched-by: watch repo!12\n")
        log = [json.loads(line) for line in (state / "log.jsonl").read_text().splitlines()]
        self.assertEqual([(e["by"], e["watch"]) for e in log if e["event"] == "launch"][-1], ("watch", "repo!12"))

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def tmux_world(self):
        """A throwaway tmux server with one session `main` and the tmux driver set, every pane a bare
        bash with a fake `claude` first on its PATH. `claude agents` fails while fake/down exists,
        else lists fake/rows.json and every session the fake started: each writes its row to
        fake/live-<pid>.json and sleeps. Returns the repo, the fake's folder, the environment, the
        server's name and a caller of its tmux."""
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=tmux\nreporter=off\n")
        tmux = shutil.which("tmux")
        (self.tmp / "bin" / "tmux").unlink()
        fake = self.tmp / "fake"
        fake.mkdir()
        (fake / "rows.json").write_text("[]")
        (self.tmp / "claude" / "stories").mkdir(parents=True)
        claude = self.tmp / "bin" / "claude"
        claude.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys, time, uuid\n"
            f"fake = {str(fake)!r}\n"
            "if sys.argv[1:2] == ['agents']:\n"
            "    if os.path.exists(fake + '/down'):\n"
            "        sys.exit(1)\n"
            "    rows = json.load(open(fake + '/rows.json'))\n"
            "    for f in os.listdir(fake):\n"
            "        if f.startswith('live-'):\n"
            "            rows.append(json.load(open(os.path.join(fake, f))))\n"
            "    print(json.dumps(rows))\n"
            "    sys.exit(0)\n"
            "name = sys.argv[sys.argv.index('--name') + 1]\n"
            "row = {'sessionId': str(uuid.uuid4()), 'name': name, 'pid': os.getpid(), 'cwd': os.getcwd(),\n"
            "       'status': 'busy', 'kind': 'interactive', 'startedAt': int(time.time() * 1000)}\n"
            "open(os.path.join(fake, f'live-{os.getpid()}.json'), 'w').write(json.dumps(row))\n"
            "time.sleep(30)\n")
        claude.chmod(0o755)
        env = {k: v for k, v in self.env.items() if k not in ("TMUX", "TMUX_PANE", "CLAUDE_PID")}
        env["TMUX_TMPDIR"] = str(self.tmp)  # a server of its own: nothing reaches the user's tmux
        sock = f"ft-{os.getpid()}"
        real = lambda *a: subprocess.run([tmux, "-L", sock, *a], capture_output=True, text=True, env=env)
        self.addCleanup(real, "kill-server")
        # every pane a bare bash with the fake claude first on its PATH: never the user's shell rc. With
        # `exec`: dash stays above what `sh -c` runs, and a session is looked for under the pane's own process
        shell = f"exec env PATH={self.tmp / 'bin'}:/usr/bin:/bin /bin/bash --noprofile --norc"
        real("-f", "/dev/null", "new-session", "-d", "-s", "main", "-x", "200", "-y", "50", shell)
        real("set-option", "-g", "default-shell", "/bin/sh")
        real("set-option", "-g", "default-command", shell)
        return repo, fake, env, sock, real

    def test_a_full_machine_queues_and_a_close_drains_it(self):
        """slots = 1, held by a live chain `other`; a new chain is queued, and the close of other-s1
        launches it into a throwaway tmux server, its simulator handed to the new session."""
        repo, fake, env, sock, _ = self.tmux_world()
        (self.tmp / "flowkit" / "capacity.conf").write_text(f"slots = 1\n[{repo}]\nresource simulator = s\n")
        other = self.tmp / "other"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        sleeper = subprocess.Popen(["sleep", "60"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        sid = "0" * 8 + "-1111-1111-1111-" + "1" * 12
        (fake / "rows.json").write_text(json.dumps([{"sessionId": sid, "name": "other-s1", "pid": sleeper.pid,
                                                      "cwd": str(other), "status": "busy", "kind": "interactive"}]))
        stories = self.tmp / "claude" / "stories"
        (stories / "other.md").write_text("# other\n> launched other-s1 · 2026-11-13 14:00\n")
        prompt = self.tmp / "p.md"
        prompt.write_text("Repo: /r   Session: demo-s1\nNeeds: simulator\n\nToday: x\n")
        out = subprocess.run([str(SPAWN_BIN), "--tmux-socket", sock, "--tmux-session", "main", "--no-rc", "--repo", str(repo),
                              "--name", "demo-s1", "--story", "demo", "--about", "Bill by usage", "--priority", "on",
                              "--asked-by", "Dana, Slack", str(prompt)], capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 11, out.stderr)
        self.assertRegex(out.stdout, r"^QUEUED #1, ~\d\d:\d\d · id=1 · slots 1/1\n$")
        self.assertEqual(self.capacity_state()[:2], ({}, []), "a queued launch holds nothing")
        entry = json.loads((self.tmp / "claude" / "capacity" / "queue" / "1.json").read_text())
        self.assertEqual(entry["argv"][entry["argv"].index("--target") + 1], f"{sock}/main")
        self.assertEqual((entry["creator"], "--creator" in entry["argv"]), ("you", False), "an older drainer's spawn knows no such option")
        self.assertEqual((entry["about"], "--about" in entry["argv"]), ("Bill by usage", False))
        self.assertEqual((entry["priority"], "--priority" in entry["argv"]), (True, False), "the gate keeps it; the drain needs it not")
        self.assertEqual((entry["asked"], "--asked-by" in entry["argv"]), ("Dana, Slack", False))
        self.assertNotIn("> asked", (stories / "demo.md").read_text(), "a queued launch keeps its mark until it starts")
        self.assertNotIn("--tmux-socket", entry["argv"])
        self.assertEqual(list((fake).glob("live-*")), [], "nothing launched")
        close = f"## other-s1 · 2026-11-13 15:00\nSession: {sid}\n\nDONE\n- landed\n"
        rec = subprocess.run(["python3", str(HANDOFF), "record", "other"], input=close, capture_output=True, text=True, env=env)
        self.assertEqual(rec.returncode, 0, rec.stderr)
        self.assertRegex(rec.stdout, r"capacity: launched #1 demo-s1 \(flowkit-spawn pid \d+\)\n")
        log = self.tmp / "claude" / "capacity" / "launched" / "1.log"
        deadline = time.time() + 30
        while time.time() < deadline and "SPAWNED" not in (log.read_text() if log.exists() else ""):
            time.sleep(0.2)
        self.assertRegex(log.read_text(), r"SPAWNED pane=\d+ id=%\d+ tab=demo story=demo name=demo-s1 rc=off ")
        (live,) = fake.glob("live-*")
        new = json.loads(live.read_text())
        self.addCleanup(lambda: subprocess.run(["kill", str(new["pid"])], capture_output=True))
        while time.time() < deadline and self.capacity_state()[1]:
            time.sleep(0.2)
        held, launching, events = self.capacity_state()
        self.assertEqual((held, launching), ({"simulator": new["sessionId"]}, []), "handed to the new session")
        self.assertEqual(events, ["queue", "take", "dequeue", "repoint"])
        story = (stories / "demo.md").read_text()
        self.assertRegex(story, r"> queued demo-s1 · [\d :-]+ · #1, ~\d\d:\d\d · id=1 · slots 1/1\n> asked demo-s1 · [\d :-]+ · Dana, Slack\n"
                         r"> launched demo-s1 · [\d :-]+ · by you\n> about demo-s1 · [\d :-]+ · Bill by usage\n",
                         "who launched it, who asked for it and what its task is for are the queued launch's, kept in its entry until it starts")
        self.assertEqual(list((self.tmp / "claude" / "capacity" / "queue").glob("*.json")), [], "in flight until its session was up")

    def workspace_world(self, conf):
        """tmux_world() with a list of workspaces (`{sock}` is the server's name), a prompt, and three
        callers: of flowkit-spawn for a story, of the story tabs there are as `<session>:<tab>`, and
        of the server's sessions."""
        repo, fake, env, sock, real = self.tmux_world()
        (self.tmp / "flowkit" / "workspaces.conf").write_text(conf.format(sock=sock))
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")

        def spawn(story, *more, env=env):
            return subprocess.run([str(SPAWN_BIN), "--no-rc", "--over-cap", "--repo", str(repo), "--name", f"{story}-s1", "--story",
                                   story, *more, str(prompt)], capture_output=True, text=True, env=env)
        tabs = lambda: sorted(line for line in real("list-windows", "-a", "-F", "#{session_name}:#{@flowkit_story}").stdout.split()
                              if not line.endswith(":"))
        sessions = lambda: real("list-sessions", "-F", "#{session_name}").stdout.split()
        return env, sock, real, spawn, tabs, sessions

    def test_a_launch_goes_to_its_workspace_s_tmux_session_and_to_none_that_its_name_only_starts(self):
        """Launched from the session `main`: a story of no workspace stays there, one of a workspace
        goes to that workspace's session, and a session that is not there is made (the server says
        its restore is over), beside one whose name only begins the same. What a watch hands back
        is where it was registered: the story's workspace comes first, and where that is gone and
        the workspace names nothing the launch goes where it runs."""
        env, sock, real, spawn, tabs, sessions = self.workspace_world("[web]\ntarget = {sock}/studio\n[side]\ntarget = {sock}/stud\n")
        real("new-session", "-d", "-s", "studio")
        real("set-option", "-g", "@flowkit_restored", "1")
        pane = real("list-panes", "-t", "=main", "-F", "#{pane_id}").stdout.split()[0]
        inside = {**env, "TMUX": f"{self.tmp}/tmux-{os.getuid()}/{sock},1,0", "TMUX_PANE": pane}
        for story, more, where in (("one", (), "main"), ("two", ("--workspace", "web"), "studio"),
                                   ("three", ("--workspace", "side"), "stud")):
            out = spawn(story, *more, env=inside)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn(f"{where}:{story}", tabs(), story)
        self.assertEqual((tabs(), sessions()), (["main:one", "stud:three", "studio:two"], ["main", "stud", "studio"]))
        self.assertEqual(real("list-windows", "-t", "=stud:", "-F", "#{window_name}").stdout.split(), ["three"],
                         "the story's tab is the new session's one window")
        out = spawn("four", "--workspace", "web", "--from-watch", "repo!1", "--target", f"{sock}/main")
        self.assertEqual(out.returncode, 0, out.stderr)
        out = spawn("five", "--from-watch", "repo!1", "--target", f"{sock}/gone")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(f"target: {sock}/main; {sock}/gone, which the watch handed back, is gone\n", out.stderr)
        self.assertEqual((tabs(), sessions()), (["main:five", "main:one", "stud:three", "studio:four", "studio:two"],
                                               ["main", "stud", "studio"]))

    def test_a_tmux_session_with_a_dot_in_its_name_is_found_and_not_made_again(self):
        """A workspace's session whose name holds a `.` is there: a launch goes into it and makes
        none, the story's next launch joins the tab of its first, and a name that only starts it
        still gets a session of its own."""
        env, sock, real, spawn, tabs, sessions = self.workspace_world("[web]\ntarget = {sock}/my.proj\n[side]\ntarget = {sock}/my.pro\n")
        real("new-session", "-d", "-s", "my.proj")
        if "my.proj" not in sessions():
            self.skipTest("this tmux keeps no `.` in a session's name")
        real("set-option", "-g", "@flowkit_restored", "1")
        dry = spawn("dot", "--workspace", "web", "--dry-run")
        self.assertIn("tab:    new tab dot after the last one\n", dry.stdout, dry.stderr)
        for name in ("dot-s1", "dot-s2"):
            out = spawn("dot", "--workspace", "web", "--name", name)
            self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual((tabs(), sessions()), (["my.proj:dot"], ["main", "my.proj"]), "found, none made, one tab for the story")
        out = spawn("near", "--workspace", "side")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual((tabs(), sessions()), (["my.pro:near", "my.proj:dot"], ["main", "my.pro", "my.proj"]))

    def test_a_coordinator_starts_in_the_tab_coord_of_its_workspace_s_tmux_session(self):
        """A coordinator through the tmux driver, started from outside tmux: its pane is in the tab
        `coord` of the workspace's session, the launch's record carries the role for the session
        that registers there, the answer names the pane and the session, and a second start says
        which one the workspace has."""
        env, sock, real, spawn, tabs, sessions = self.workspace_world("[web]\ntarget = {sock}/studio\n")
        real("new-session", "-d", "-s", "studio")
        real("set-option", "-g", "@flowkit_restored", "1")

        def coord(name):
            out = subprocess.run([str(SPAWN_BIN), "--json", "--no-rc", "--coord", "--workspace", "web", "--repo",
                                  str(self.tmp / "repo"), "--name", name], capture_output=True, text=True, env=env)
            return out.returncode, json.loads(out.stdout), out.stderr

        code, answer, err = coord("web-coord")
        self.assertEqual((code, answer["result"], answer["role"], answer["story"], answer["workspace"]),
                         (0, "started", "coordinator", None, "web"), err)
        (live,) = (self.tmp / "fake").glob("live-*")
        row = json.loads(live.read_text())
        self.addCleanup(lambda: subprocess.run(["kill", str(row["pid"])], capture_output=True))
        place = answer["session"]["place"]
        self.assertEqual(answer["session"], {"name": "web-coord", "id": row["sessionId"], "backend": "tmux", "place": place,
                                             "rc": None, "listed": True, "parked": None})
        self.assertRegex(err, rf"(?m)^SPAWNED pane=\d+ id={place} tab=coord story=coord name=web-coord rc=off ")
        self.assertEqual(real("display-message", "-p", "-t", place, "#{session_name}:#{window_name}:#{@flowkit_adhoc}").stdout.strip(),
                         "studio:coord:coord")
        record = json.loads((self.tmp / "claude" / "flowkit" / "sessions.json").read_text())["places"][f"tmux {place}"]
        self.assertEqual((record["role"], record["workspace"], record["adhoc"], record["story"], record["name"]),
                         ("coordinator", "web", True, "", "web-coord"))
        self.assertEqual(tabs(), [], "no story's tab, and no story file")
        self.assertEqual(list((self.tmp / "claude" / "stories").iterdir()), [])
        code, answer, err = coord("web-coord-2")
        self.assertEqual((code, answer["result"], answer["refused"], answer["session"]["name"], answer["session"]["place"]),
                         (4, "refused", "coordinator", "web-coord", place), err)
        self.assertIn("workspace 'web' has a coordinator: a launch is starting web-coord", answer["text"])
        self.assertEqual(len(list((self.tmp / "fake").glob("live-*"))), 1, "nothing more was started")

    def test_a_launch_waits_untried_for_a_tmux_session_that_may_not_be_made_yet(self):
        """The workspace's session is not there and the server started a moment ago: whatever
        restores its sessions may still be at work, so the launch is queued and nothing is made,
        however often the queue is drained, with no try counted. Once the server says its restore
        is over the drained launch makes the session, and a target the queue kept whose session is
        gone is resolved again from the workspace. With no server the launch waits too, and starts
        none."""
        env, sock, real, spawn, tabs, sessions = self.workspace_world("[web]\ntarget = {sock}/studio\n")
        queue = self.tmp / "claude" / "capacity" / "queue"
        young = (f"tmux server '{sock}' started under 2 minutes ago and may still be restoring its sessions: session 'studio' "
                 "is made once it has settled")

        def entry(n=1):
            for _ in range(50):  # rewritten under its reader
                with contextlib.suppress(OSError, ValueError):
                    return json.loads((queue / f"{n}.json").read_text())
                time.sleep(0.1)

        def drain(**change):
            (queue / "1.json").write_text(json.dumps({**entry(), "retry": 0, **change}))
            out = subprocess.run(["python3", str(PLUGIN / "scripts" / "capacity.py"), "drain"], capture_output=True, text=True, env=env)
            self.assertRegex(out.stdout, r"launched #1 demo-s1 ", out.stderr)
            self.launcher_gone(out)  # not only the entry back in the queue: a launcher that puts it back drains once more after that
            log = self.tmp / "claude" / "capacity" / "launched" / "1.log"
            return log.read_text() if log.exists() else ""

        dry = spawn("demo", "--workspace", "web", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn(f"launch would wait in the queue: {young}\n", dry.stderr)
        self.assertIn("tab:    new tab demo in a new tmux session studio\n", dry.stdout)
        out = spawn("demo", "--workspace", "web")
        self.assertEqual(out.returncode, 11, out.stderr)
        self.assertRegex(out.stdout, rf"^QUEUED #1, ~\d\d:\d\d · id=1 · {re.escape(young)}\n$")
        for n in range(3):
            kept = entry()
            self.assertEqual((kept.get("tries"), kept["waits"], kept["why"], kept["argv"][kept["argv"].index("--target") + 1]),
                             (None, "restore", young, f"{sock}/studio"), n)
            self.assertEqual((sessions(), tabs()), (["main"], []), "nothing made")
            if n < 2:
                self.assertIn(young, drain())
        story = (self.tmp / "claude" / "stories" / "demo.md").read_text()
        self.assertRegex(story, r"> workspace demo-s1 · [^\n]* · web\n> queued demo-s1 · [^\n]* · id=1 · tmux server ")
        self.assertEqual(story.count("> queued"), 1, "a wait that goes on is said once")
        real("set-option", "-g", "@flowkit_restored", str(int(time.time())))
        kept = entry()
        log = drain(argv=[f"{sock}/gone" if word == f"{sock}/studio" else word for word in kept["argv"]])
        deadline = time.time() + 30
        while time.time() < deadline and "SPAWNED" not in log:
            time.sleep(0.2)
            log = (self.tmp / "claude" / "capacity" / "launched" / "1.log").read_text()
        self.assertRegex(log, r"SPAWNED pane=\d+ id=%\d+ tab=demo story=demo name=demo-s1 rc=off ")
        self.assertIn(f"target: {sock}/studio; {sock}/gone, which the queue handed back, is gone\n", log)
        self.assertEqual((sessions(), tabs()), (["main", "studio"], ["studio:demo"]))
        tmux = shutil.which("tmux", path=env["PATH"])
        out = spawn("lost", "--target", f"{sock}-none/x")
        self.assertEqual(out.returncode, 11, out.stderr)
        self.assertRegex(out.stdout, rf"^QUEUED #\d, ~\d\d:\d\d · id=2 · no tmux server '{sock}-none' runs: start tmux, and the "
                                     r"launch goes to its session 'x'\n$")
        self.assertEqual((entry(2).get("tries"), entry(2)["waits"]), (None, "server"))
        self.assertNotEqual(subprocess.run([tmux, "-L", f"{sock}-none", "list-sessions"], capture_output=True, env=env).returncode, 0,
                            "no server was started for it")

    def test_two_stories_drained_in_one_pass_both_get_their_tab(self):
        """Two queued launches of two stories start in one drain pass, into one tmux session whose
        tmux is slow to make a window: each has looked at the tabs before the other has made its own."""
        repo, fake, env, sock, real = self.tmux_world()
        slow = self.tmp / "bin" / "tmux"
        slow.write_text("#!/bin/sh\nfor a in \"$@\"; do [ \"$a\" = new-window ] && sleep 1.5; done\n"
                        f"exec {shutil.which('tmux')} \"$@\"\n")
        slow.chmod(0o755)
        (fake / "down").write_text("")  # `claude agents` does not answer: no new chain starts, both are queued
        for story in ("alpha", "beta"):
            prompt = self.tmp / f"{story}.md"
            prompt.write_text("hi\n")
            out = subprocess.run([str(SPAWN_BIN), "--tmux-socket", sock, "--tmux-session", "main", "--no-rc", "--repo", str(repo),
                                  "--name", f"{story}-s1", "--story", story, str(prompt)], capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 11, out.stderr)
        (fake / "down").unlink()
        drained = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "capacity.py"), "drain"], capture_output=True,
                                 text=True, env=env)
        self.assertRegex(drained.stdout, r"^launched #1 alpha-s1 \(flowkit-spawn pid \d+\)\nlaunched #2 beta-s1 \(flowkit-spawn pid \d+\)\n$")
        state = self.tmp / "claude" / "capacity"
        deadline = time.time() + 60
        while time.time() < deadline and "requeue" not in self.capacity_state()[2] and (
                list((state / "queue").glob("*.json")) or self.capacity_state()[1]):
            time.sleep(0.2)
        for n, story in ((1, "alpha"), (2, "beta")):
            self.assertRegex((state / "launched" / f"{n}.log").read_text(),
                             rf"^SPAWNED pane=\d+ id=%\d+ tab={story} story={story} name={story}-s1 ")
        self.assertEqual(sorted(real("list-windows", "-t", "main", "-F", "#{window_name}").stdout.split()[1:]), ["alpha", "beta"])
        self.assertEqual(self.capacity_state()[1:], ([], ["queue", "queue", "dequeue", "dequeue"]))
        self.assertEqual(list((state / "queue").glob("*.json")), [], "both sessions are up: nothing is left in flight")

    def slow_tmux(self, word, seconds):
        """A tmux first on the PATH that sleeps before one subcommand: launches started together have
        all read what is there before the first of them writes."""
        slow = self.tmp / "bin" / "tmux"
        slow.write_text(f"#!/bin/sh\nfor a in \"$@\"; do [ \"$a\" = {word} ] && sleep {seconds}; done\n"
                        f"exec {shutil.which('tmux')} \"$@\"\n")
        slow.chmod(0o755)

    def launch_together(self, env, sock, repo, story, names, *more):
        """flowkit-spawn for each name at once, into one story: [(exit code, stdout, stderr)]."""
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        procs = [subprocess.Popen([str(SPAWN_BIN), "--tmux-socket", sock, "--tmux-session", "main", "--no-rc", "--repo",
                                   str(repo), "--name", name, "--story", story, *more, str(prompt)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) for name in names]
        return [(p.returncode, out, err) for p, (out, err) in ((p, p.communicate(timeout=180)) for p in procs)]

    def test_two_launches_into_one_new_story_make_one_tab_and_one_reporter_and_share_no_pane(self):
        """Both have looked for the story's tab and its reporter before either has made anything: the
        second waits for the first, then sees what it made and typed."""
        repo, fake, env, sock, real = self.tmux_world()
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=tmux\nreporter=on\n")
        self.slow_tmux("new-window", 1.5)
        ran = self.launch_together(env, sock, repo, "demo", ["demo-s1", "demo-s2"])
        self.assertEqual([code for code, _, _ in ran], [0, 0], ran)
        said = "".join(out for _, out, _ in ran)
        self.assertEqual(len(re.findall(r"(?m)^REPORTER ", said)), 1, said)
        panes = re.findall(r"(?m)^(?:REPORTER|SPAWNED) pane=\d+ id=(%\d+) tab=demo ", said)
        self.assertEqual((len(panes), len(set(panes))), (3, 3), said)
        self.assertEqual(real("list-windows", "-t", "main", "-F", "#{window_name}").stdout.split()[1:], ["demo"])
        self.assertEqual(sorted(json.loads(f.read_text())["name"] for f in fake.glob("live-*")),
                         ["demo-report", "demo-s1", "demo-s2"])
        self.assertEqual(sorted(real("list-panes", "-t", "main:demo", "-F", "#{pane_id}").stdout.split()), sorted(panes))

    def launcher_gone(self, drained, seconds=60):
        """Waits for the flowkit-spawn a drain started to end: its last words are in its log by then."""
        pid = re.search(r"\(flowkit-spawn pid (\d+)\)", drained.stdout).group(1)
        deadline = time.time() + seconds
        while time.time() < deadline and subprocess.run(["kill", "-0", pid], capture_output=True).returncode == 0:
            time.sleep(0.2)

    def drain(self, env):
        return subprocess.run([sys.executable, str(PLUGIN / "scripts" / "capacity.py"), "drain"], capture_output=True,
                              text=True, env=env)

    def test_a_drained_launch_whose_line_never_ran_closes_the_pane_it_made_and_waits_again(self):
        repo, fake, env, sock, real = self.tmux_world()
        (fake / "down").write_text("")  # `claude agents` does not answer: the launch is queued
        ran = self.launch_together(env, sock, repo, "demo", ["demo-s1"])
        self.assertEqual(ran[0][0], 11, ran)
        (fake / "down").unlink()
        os.mkfifo(self.tmp / "wake")  # a new pane's shell waits for a line from it: it reads nothing typed into it
        real("set-option", "-g", "default-command",
             f"exec /bin/bash --noprofile --norc -c 'until read < {self.tmp / 'wake'}; do :; done'")
        self.launcher_gone(self.drain(env))
        state = self.tmp / "claude" / "capacity"
        why = r"the line typed for 'demo-s1' into pane %\d+ never ran and was taken back"
        self.assertRegex((state / "launched" / "1.log").read_text(), rf"^{why}\nheld nothing\n$")
        entry = json.loads((state / "queue" / "1.json").read_text())
        self.assertEqual((entry["tries"], "flight" in entry), (1, False), "its entry waits again")
        self.assertRegex(entry["why"], rf"^launch failed: {why}$")
        self.assertEqual(self.capacity_state()[1:], ([], ["queue", "dequeue", "requeue"]))
        self.assertEqual(real("list-windows", "-t", "main", "-F", "#{window_name}").stdout.split()[1:], [],
                         "the tab it made for the line is closed")
        kept = json.loads((self.tmp / "claude" / "flowkit" / "sessions.json").read_text())
        self.assertEqual((kept["places"], list(fake.glob("live-*"))), ({}, []), "no claim is left and nothing runs")

    def test_a_launch_that_cannot_get_its_story_s_lock_is_queued_and_never_goes_on_without_it(self):
        repo = self.spawn_repo()
        state, prompt = self.tmp / "claude" / "capacity", self.tmp / "p.md"
        prompt.write_text("hi\n")
        locks = self.tmp / "claude" / "flowkit" / "launch"
        locks.mkdir(parents=True)
        held = [open(locks / f"{story}.lock", "a+") for story in ("st", "adhoc")]
        for f in held:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.addCleanup(f.close)
        env = {**self.env, "FLOWKIT_LAUNCH_LOCK_WAIT": "0.5"}
        launch = [str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", "s2", "--story", "st", str(prompt)]
        out = subprocess.run(launch, capture_output=True, text=True, env=env)
        self.assertEqual((out.returncode, out.stderr), (11, ""))
        self.assertRegex(out.stdout, r"^QUEUED #1, ~\d\d:\d\d · id=1 · behind a launch of st\n$")
        entry = json.loads((state / "queue" / "1.json").read_text())
        self.assertEqual((entry["tries"], entry["why"]), (1, "behind a launch of st"))
        self.assertEqual(self.capacity_state(), ({}, [], ["launch", "queue"]), "what the gate gave it is back")
        self.assertRegex((self.tmp / "claude" / "stories" / "st.md").read_text(),
                         r"^# st\n> queued s2 · [\d :-]+ · #1, ~\d\d:\d\d · id=1 · behind a launch of st\n$")
        # its entry, drained while the lock is still held: given back, a try counted
        entry["retry"] = 0
        (state / "queue" / "1.json").write_text(json.dumps(entry))
        self.launcher_gone(self.drain(env))
        entry = json.loads((state / "queue" / "1.json").read_text())
        self.assertEqual((entry["tries"], entry["why"], "flight" in entry), (2, "launch failed: behind a launch of st", False))
        self.assertRegex((state / "launched" / "1.log").read_text(), r"^behind a launch of st\nheld nothing\n$")
        # a one-off has no queue to wait in, and a dry run takes no lock
        single = subprocess.run([str(SPAWN_BIN), "--single", "--no-rc", "--repo", str(repo), "--name", "look"],
                                capture_output=True, text=True, env=env)
        self.assertEqual((single.returncode, single.stdout, single.stderr),
                         (1, "", "not started: behind a launch of adhoc; launch it again\n"))
        dry = subprocess.run([launch[0], "--dry-run", "--force", *launch[1:5], "s3", *launch[6:]],  # s2 is queued: refused as such
                             capture_output=True, text=True, env=env)
        self.assertEqual((dry.returncode, dry.stderr), (0, ""))
        self.assertFalse(self.calls.exists(), "nothing was started without the lock")

    def test_a_drained_launch_refused_as_a_namesake_is_launched_not_tried_again(self):
        """Its session runs already (an earlier try's launcher died after its line ran): the entry in
        flight goes and what the launch holds is the session's."""
        repo = self.spawn_repo()
        (self.tmp / "flowkit" / "capacity.conf").write_text(f"[{repo}]\nresource simulator = a device check\n")
        down, state, sid = self.tmp / "down", self.tmp / "claude" / "capacity", "0a1b2c3d-0000-4000-8000-00000000000e"
        (self.tmp / "bin" / "claude").write_text(
            f"#!/bin/sh\nif [ \"$1\" = agents ]; then [ -e {down} ] && exit 1; cat {self.tmp / 'agents.json'}; "
            f"else echo \"$@\" >> {self.calls}; fi\n")
        down.write_text("")
        prompt = self.tmp / "p.md"
        prompt.write_text("Repo: /r   Session: s2\nNeeds: simulator\n\nToday: x\n")
        out = subprocess.run([str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", "s2", "--story", "st", str(prompt)],
                             capture_output=True, text=True, env=self.env)
        self.assertEqual(out.returncode, 11, out.stderr)
        sleeper = subprocess.Popen(["sleep", "60"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        (self.tmp / "agents.json").write_text(json.dumps([{"sessionId": sid, "name": "s2", "pid": sleeper.pid, "cwd": str(repo),
                                                           "status": "busy", "kind": "interactive"}]))
        down.unlink()
        self.launcher_gone(self.drain(self.env))
        self.assertEqual((state / "launched" / "1.log").read_text(),
                         "a session named 's2' is already running (claude agents); pass --force to spawn another\n")
        self.assertEqual(list((state / "queue").glob("*.json")), [], "exit 4 ends the entry: it is not given back")
        self.assertEqual(self.capacity_state(), ({"simulator": sid}, [], ["queue", "take", "dequeue", "repoint"]))
        self.assertFalse(self.calls.exists(), "no second copy was started")
        self.assertNotIn("> launch failed", (self.tmp / "claude" / "stories" / "st.md").read_text())

    def test_a_drained_launch_that_fails_says_so_where_it_is_read(self):
        """Its give-back's own words follow the launch's in capacity/launched/<id>.log, and a give-back
        that finds no entry to queue again is a line in the story file."""
        repo = self.spawn_repo()
        down, state = self.tmp / "down", self.tmp / "claude" / "capacity"
        (self.tmp / "bin" / "claude").write_text(
            f"#!/bin/sh\nif [ \"$1\" = agents ]; then [ -e {down} ] && exit 1; echo '[]'; else echo boom; exit 1; fi\n")
        down.write_text("")
        prompt = self.tmp / "p.md"
        prompt.write_text("hi\n")
        launch = [str(SPAWN_BIN), "--no-rc", "--repo", str(repo), "--name", "s2", "--story", "st", str(prompt)]
        out = subprocess.run(launch, capture_output=True, text=True, env=self.env)
        self.assertEqual(out.returncode, 11, out.stderr)
        down.unlink()
        drained = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "capacity.py"), "drain"], capture_output=True,
                                 text=True, env=self.env)
        pid = int(re.search(r"^launched #1 s2 \(flowkit-spawn pid (\d+)\)\n$", drained.stdout).group(1))
        deadline = time.time() + 30
        while time.time() < deadline and subprocess.run(["kill", "-0", str(pid)], capture_output=True).returncode == 0:
            time.sleep(0.2)
        self.assertRegex((state / "launched" / "1.log").read_text(), r"^claude --bg failed:\nboom\nheld nothing\n$")
        entry = json.loads((state / "queue" / "1.json").read_text())
        self.assertEqual((entry["tries"], entry["why"], "flight" in entry), (1, "launch failed: claude --bg failed:", False))
        self.assertEqual(self.capacity_state()[1:], ([], ["queue", "dequeue", "requeue"]))
        story = self.tmp / "claude" / "stories" / "st.md"
        self.assertNotIn("> launch lost", story.read_text())
        # the same launch once its entry is gone from the queue: nothing to queue again
        (state / "queue" / "1.json").unlink()
        out = subprocess.run([launch[0], "--from-queue", "1", *launch[1:]], capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr),
                         (9, "claude --bg failed:\nboom\nheld nothing\nqueue entry 1 is gone: not queued again\n"))
        self.assertRegex(story.read_text(), r"\n> launch lost s2 · \d{4}-\d\d-\d\d \d\d:\d\d · queue entry 1 is gone: not queued again\n$")

    def test_refresh_prunes_the_old_prompt_copies(self):
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)  # no installed kit in the sandbox: refresh copies nothing
        store = self.tmp / "claude" / "spawned"
        store.mkdir()
        old = time.time() - 31 * 86400
        for name in ("s2-20260926-120000.md", "s2-20260926-120000-shared.md", "my-story-report-20260926-120000.md",
                     "s2.md", "s3-20261027-120000.md"):
            (store / name).write_text("x\n")
            os.utime(store / name, (old, old) if name != "s3-20261027-120000.md" else None)
        out = self.handoff("refresh", str(PLUGIN))
        self.assertEqual((out.returncode, out.stdout), (0, "spawned: 3 prompt copies older than 30 days removed\n"))
        self.assertEqual(sorted(f.name for f in store.iterdir()), ["s2.md", "s3-20261027-120000.md"])
        self.assertEqual(self.handoff("refresh", str(PLUGIN)).stdout, "")
        # the copy a session waits with stays while its to-do is open, and goes once nothing waits for it
        held, entry = store / "s4-20260926-120000.md", self.tmp / "claude" / "flowkit" / "waiting" / "s4.json"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps({"name": "s4", "prompt": str(held)}))
        (entry.parent / "s5.json").write_text('{"name": "s5", "prompt": 3}')
        held.write_text("x\n")
        os.utime(held, (old, old))
        self.assertEqual((self.handoff("refresh", str(PLUGIN)).stdout, held.exists()), ("", True))
        entry.unlink()
        self.assertIn("1 prompt copy older than 30 days removed", self.handoff("refresh", str(PLUGIN)).stdout)

    def installed_kit(self):
        """A sandbox HOME and config dir with the kit installed (its tmux.conf in place)."""
        home, conf = self.tmp / "home", self.tmp / "xdg" / "flowkit"
        conf.mkdir(parents=True)
        (conf / "tmux.conf").write_text("installed\n")
        self.env.update(HOME=str(home), XDG_CONFIG_HOME=str(conf.parent))
        return home / ".local" / "bin" / "flowkit-tmux", conf / "kit-version"

    def plugin_root(self, version):
        root = self.tmp / f"root-{version}"
        for rel in ("tmux/tmux.conf", "tmux/cheatsheet.md", "tmux/capacity-shim.py", "bin/flowkit-tick",
                    "bin/flowkit-tmux", "bin/flowkit-away", "bin/flowkit-usage", "bin/flowkit-session", "bin/flowkit-launch", "bin/flowkit-start", "bin/flowkit-ask",
                    "shims/flowkit-board", "scripts/statusline.py"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(f"{rel} {version}\n")
        (root / ".claude-plugin").mkdir(exist_ok=True)
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": version}))
        return str(root)

    def test_refresh_copies_the_kit_and_the_status_line_forward_only(self):
        tick, stamp = self.installed_kit()
        line = stamp.parent / "statusline.py"
        line.write_text("an older one\n")
        def refresh(version):
            out = self.handoff("refresh", self.plugin_root(version))
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""))
            self.assertEqual(line.read_text().split()[1], tick.read_text().split()[1], "the two move together")
            return tick.read_text(), stamp.read_text()
        self.assertEqual(refresh("0.8.1"), ("bin/flowkit-tmux 0.8.1\n", "0.8.1\n"), "no stamp: the first copy")
        self.assertEqual(refresh("0.8.0"), ("bin/flowkit-tmux 0.8.1\n", "0.8.1\n"), "an older root leaves it alone")
        tick.write_text("bin/flowkit-tmux 0.8.0\n")  # a pre-stamp release's refresh put its copy back
        self.assertEqual(refresh("0.8.1"), ("bin/flowkit-tmux 0.8.1\n", "0.8.1\n"), "the same version copies again")
        self.assertEqual(refresh("0.10.0"), ("bin/flowkit-tmux 0.10.0\n", "0.10.0\n"), "versions compare as numbers")

    def test_refresh_keeps_a_copy_of_flowkit_board_that_runs_the_newest_installed_board(self):
        """The board plugin's command is no file of this plugin: the copy in ~/.local/bin finds it."""
        tick, _ = self.installed_kit()
        copy = tick.parent / "flowkit-board"
        self.assertEqual(self.handoff("refresh", str(PLUGIN)).returncode, 0)
        self.assertEqual(copy.read_bytes(), (PLUGIN / "shims" / "flowkit-board").read_bytes())
        self.assertTrue(os.access(copy, os.X_OK))

        def board(*args):
            out = subprocess.run([str(copy), *args], capture_output=True, text=True, env=self.env)
            return out.returncode, out.stdout, out.stderr

        missing = (1, "", "flowkit-board: the board plugin is not installed (claude plugin install board@flowkit)\n")
        self.assertEqual(board("version", "--json"), missing)
        roots = {}
        for version in ("0.2.0", "0.10.0", "0.9.0"):
            roots[version] = self.tmp / "cache" / "board" / version
            (roots[version] / "bin").mkdir(parents=True)
            (roots[version] / "bin" / "flowkit-board").write_text(f'#!/bin/sh\necho "{version} $# $*"\nexit 7\n')
            (roots[version] / "bin" / "flowkit-board").chmod(0o755)
            (roots[version] / ".claude-plugin").mkdir()
            (roots[version] / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": version}))
        (self.tmp / "claude" / "plugins").mkdir()
        listed = self.tmp / "claude" / "plugins" / "installed_plugins.json"
        listed.write_text(json.dumps({"plugins": {"handoff@flowkit": [{"installPath": str(PLUGIN)}]}}))
        self.assertEqual(board("snapshot"), missing, "the handoff plugin alone")
        listed.write_text(json.dumps({"plugins": {"board@flowkit": [
            {"installPath": str(self.tmp / "gone")}, *({"installPath": str(root)} for root in roots.values())]}}))
        self.assertEqual(board("tick", "a|s|two words", "b|s|x"), (7, "0.10.0 3 tick a|s|two words b|s|x\n", ""),
                         "versions compare as numbers, and the arguments and the exit code pass through")
        # in the repository the copy's own file runs the board beside this plugin
        out = subprocess.run([str(PLUGIN / "shims" / "flowkit-board"), "version"], capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertIn("\nsnapshot version: ", out.stdout)

    def test_refresh_puts_the_copy_of_flowkit_board_in_place_of_a_link_and_the_copy_never_runs_itself(self):
        """~/.local/bin/flowkit-board linked to the board plugin's own command: the copy was written
        through the link, over the board's command, which then found itself and ran itself without
        end."""
        tick, _ = self.installed_kit()
        copy, shim = tick.parent / "flowkit-board", PLUGIN / "shims" / "flowkit-board"
        root = self.tmp / "cache" / "board" / "0.2.0"
        command = root / "bin" / "flowkit-board"
        command.parent.mkdir(parents=True)
        command.write_text('#!/bin/sh\necho "the board $*"\n')
        command.chmod(0o700)
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.2.0"}))
        (self.tmp / "claude" / "plugins").mkdir()
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"board@flowkit": [{"installPath": str(root)}]}}))
        copy.parent.mkdir(parents=True)
        copy.symlink_to(command)
        gone = tick.parent / "flowkit-tick"  # and a link to a file that is no longer there
        gone.symlink_to(self.tmp / "cache" / "gone" / "flowkit-tick")
        self.assertEqual(self.handoff("refresh", str(PLUGIN)).returncode, 0)
        self.assertEqual((command.read_text(), command.stat().st_mode & 0o777), ('#!/bin/sh\necho "the board $*"\n', 0o700),
                         "what the link named is as it was")
        self.assertEqual((copy.is_symlink(), copy.read_bytes(), os.access(copy, os.X_OK)), (False, shim.read_bytes(), True))
        self.assertEqual((gone.is_symlink(), gone.read_bytes(), (self.tmp / "cache" / "gone").exists()),
                         (False, (PLUGIN / "bin" / "flowkit-tick").read_bytes(), False))
        run = lambda path: subprocess.run([str(path), "version"], capture_output=True, text=True, env=self.env, timeout=30)
        out = run(copy)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "the board version\n", ""))
        shutil.copyfile(shim, command)  # what a copy written through the link left of the board's command
        for path in (copy, command):
            out = run(path)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (1, "", (
                f"flowkit-board: {command} is this file, not the board plugin's command: install the plugin again "
                "(claude plugin install board@flowkit)\n")), path)

    def test_the_kit_hands_a_0_8_0_tick_drain_to_the_installed_capacity(self):
        """A 0.8.0 tick starts ~/.local/scripts/capacity.py: the kit puts a resolver there."""
        tick, _ = self.installed_kit()
        self.assertEqual(self.handoff("refresh", str(PLUGIN)).returncode, 0)
        newest = Path(self.plugin_root("9.9.9"))
        (newest / "scripts").mkdir()
        (newest / "scripts" / "capacity.py").write_text("import sys\nprint(__file__, *sys.argv[1:])\n")
        (self.tmp / "claude" / "plugins").mkdir()
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {
            "handoff@flowkit": [{"installPath": str(self.tmp / "gone")}, {"installPath": str(PLUGIN)},
                                {"installPath": str(newest)}]}}))
        shim = tick.parent.parent / "scripts" / "capacity.py"
        out = subprocess.run([sys.executable, str(shim), "drain"], capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stdout), (0, f"{newest / 'scripts' / 'capacity.py'} drain\n"), out.stderr)

    def sandbox_home(self):
        """A HOME and config dir of the test's own, and a `launchctl` that records its calls and
        keeps one fact: which timer is loaded, whose class it prints as launchd does."""
        home, conf = self.tmp / "home", self.tmp / "xdg" / "flowkit"
        conf.mkdir(parents=True)
        fake = self.tmp / "bin" / "launchctl"
        loaded = self.tmp / "loaded"
        fake.write_text(f"""#!/bin/sh
echo "$@" >> {self.tmp / 'launchctl.calls'}
case "$1" in
  bootstrap) [ ! -e {self.tmp / 'refuse'} ] || {{ echo "Bootstrap failed: 5: Input/output error" >&2; exit 5; }}; cp "$3" {loaded};;
  bootout) [ -e {loaded} ] || exit 3; rm {loaded};;
  print) [ -e {loaded} ] || exit 113; printf 'gui/501/flowkit.tick = {{\n\tstate = not running\n'
    grep -q '>Interactive<' {loaded} && printf '\tspawn type = interactive (4)\n' || printf '\tspawn type = daemon (3)\n';;
esac
""")
        fake.chmod(0o755)
        self.env.update(HOME=str(home), XDG_CONFIG_HOME=str(conf.parent), FLOWKIT_LAUNCHCTL=str(fake), LANG="en_US.UTF-8")
        return home, conf

    def launchctl_calls(self):
        calls = self.tmp / "launchctl.calls"
        said = calls.read_text().splitlines() if calls.exists() else []
        calls.unlink(missing_ok=True)
        return said

    def test_the_timer_is_a_launch_agent_that_carries_the_path_and_both_config_folders(self):
        home, conf = self.sandbox_home()
        plist = home / "Library" / "LaunchAgents" / "flowkit.tick.plist"
        cache = self.tmp / "claude" / "plugins" / "cache" / "flowkit" / "handoff" / "0.13.0" / "bin"
        cache.mkdir(parents=True)
        python = os.path.dirname(shutil.which("python3"))  # wherever this system keeps it: handoff.py runs from this PATH
        kept = lambda *more: os.pathsep.join(dict.fromkeys([str(self.tmp / "bin"), python, "/usr/bin", "/bin", *more]))
        self.env["PATH"] = os.pathsep.join([str(cache), str(self.tmp / "bin"), str(self.tmp / "gone"), python, "/usr/bin",
                                            "/bin", str(self.tmp / "bin")])
        out = self.handoff("timer", "diff", str(PLUGIN))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("timer: not installed; install copies ~/.local/bin/flowkit-tick, "), out.stdout)
        self.assertIn(f"for {self.tmp / 'claude'} with the settings in {conf}:", out.stdout)
        self.assertIn("+\t<string>flowkit.tick</string>", out.stdout)
        self.assertFalse(plist.exists() or (home / ".local").exists(), "a diff writes nothing")
        self.assertEqual(self.launchctl_calls(), [], "and loads nothing")
        out = self.handoff("timer", "install", str(PLUGIN))
        self.assertEqual(out.returncode, 0, out.stderr)
        job = plistlib.loads(plist.read_bytes())
        self.assertEqual(job, {
            "Label": "flowkit.tick", "ProgramArguments": [str(home / ".local" / "bin" / "flowkit-tick"), "--timer"],
            "StartInterval": 15, "RunAtLoad": True, "ProcessType": "Interactive",
            "StandardOutPath": "/dev/null", "StandardErrorPath": "/dev/null",
            "EnvironmentVariables": {
                "PATH": kept(),  # no folder that is gone, none of the plugin cache, none twice
                "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"), "XDG_CONFIG_HOME": str(conf.parent), "LANG": "en_US.UTF-8"}})
        domain = f"gui/{os.getuid()}"
        self.assertEqual(self.launchctl_calls(), [f"bootout {domain}/flowkit.tick", f"bootstrap {domain} {plist}"])
        for name in ("flowkit-tick", "flowkit-tmux", "flowkit-away", "flowkit-usage", "flowkit-session", "flowkit-launch", "flowkit-start", "flowkit-ask",
                     "flowkit-board"):
            copy = home / ".local" / "bin" / name
            self.assertEqual(copy.read_bytes(), (PLUGIN / ("shims" if name == "flowkit-board" else "bin") / name).read_bytes())
            self.assertTrue(os.access(copy, os.X_OK), name)
        self.assertFalse((conf / "tmux.conf").exists() or (home / ".tmux.conf").exists(), "the timer needs no tmux kit")
        self.assertIn("timer: installed; flowkit-tick runs every 15 seconds", out.stdout)
        out = self.handoff("timer", "diff", str(PLUGIN))
        self.assertEqual(out.stdout, f"timer: installed ({plist} runs ~/.local/bin/flowkit-tick every 15 seconds)\n")
        older = plistlib.dumps({**job, "ProcessType": "Standard"})  # as 0.55.0 wrote it
        plist.write_bytes(older)
        (self.tmp / "loaded").write_bytes(older)
        out = self.handoff("timer", "diff", str(PLUGIN))
        self.assertTrue(out.stdout.startswith("timer: installed with other values; "), out.stdout)
        self.assertIn("-\t<string>Standard</string>\n+\t<string>Interactive</string>\n", out.stdout)
        plist.write_bytes(plistlib.dumps(job))  # the file is right, and launchd still runs the older one
        self.assertTrue(self.handoff("timer", "diff", str(PLUGIN)).stdout.startswith("timer: written, an older one loaded; "))
        self.launchctl_calls()
        self.assertEqual(self.handoff("timer", "install", str(PLUGIN)).returncode, 0)
        self.assertEqual(self.launchctl_calls()[-2:], [f"bootout {domain}/flowkit.tick", f"bootstrap {domain} {plist}"], "loaded anew")
        self.assertTrue(self.handoff("timer", "diff", str(PLUGIN)).stdout.startswith("timer: installed ("))
        (self.tmp / "loaded").unlink()  # booted out by hand
        self.assertTrue(self.handoff("timer", "diff", str(PLUGIN)).stdout.startswith("timer: written, not loaded; "))
        self.launchctl_calls()
        self.env["PATH"] = kept("/usr/sbin")
        del self.env["CLAUDE_CONFIG_DIR"], self.env["XDG_CONFIG_HOME"]
        out = self.handoff("timer", "diff", str(PLUGIN))
        self.assertTrue(out.stdout.startswith("timer: installed with other values; "), out.stdout)
        self.assertEqual(self.handoff("timer", "install", str(PLUGIN)).returncode, 0)
        env = plistlib.loads(plist.read_bytes())["EnvironmentVariables"]
        self.assertEqual(env, {"PATH": kept("/usr/sbin"), "LANG": "en_US.UTF-8"},
                         "a folder the shell does not name is left to the default, never spelled out")

    def test_the_timer_says_so_when_launchctl_refuses_or_is_not_there(self):
        home, _ = self.sandbox_home()
        plist = home / "Library" / "LaunchAgents" / "flowkit.tick.plist"
        (self.tmp / "refuse").write_text("")
        out = self.handoff("timer", "install", str(PLUGIN))
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stderr, "timer: launchctl could not load it (Bootstrap failed: 5: Input/output error); by hand: "
                                     f"launchctl bootstrap gui/{os.getuid()} {plist}\n")
        self.env["FLOWKIT_LAUNCHCTL"] = str(self.tmp / "no-launchctl")  # any system but macOS
        plist.unlink()
        for action in ("diff", "install"):
            out = self.handoff("timer", action, str(PLUGIN))
            self.assertEqual((out.returncode, out.stdout), (0, "timer: not on this system (launchd is macOS's): the tmux "
                             "kit's status bar runs the tick, while a tmux client is attached\n"))
        self.assertFalse(plist.exists())

    def test_refresh_moves_the_timer_s_commands_forward_without_the_tmux_kit(self):
        home, conf = self.sandbox_home()
        tick = home / ".local" / "bin" / "flowkit-tick"
        self.assertEqual(self.handoff("refresh", self.plugin_root("0.14.0")).returncode, 0)
        self.assertFalse(tick.exists(), "no timer, no kit: nothing is copied")
        self.assertEqual(self.handoff("timer", "install", self.plugin_root("0.14.0")).returncode, 0)
        self.assertEqual((tick.read_text(), (conf / "kit-version").read_text()), ("bin/flowkit-tick 0.14.0\n", "0.14.0\n"))
        self.handoff("refresh", self.plugin_root("0.14.1"))
        self.assertEqual((tick.read_text(), (conf / "kit-version").read_text()), ("bin/flowkit-tick 0.14.1\n", "0.14.1\n"))
        self.handoff("refresh", self.plugin_root("0.14.0"))
        self.assertEqual(tick.read_text(), "bin/flowkit-tick 0.14.1\n", "a session on an older plugin leaves it alone")
        self.assertFalse((conf / "tmux.conf").exists() or (home / ".local" / "scripts").exists(), "the kit stays out")

    def test_setup_remove_takes_the_timer_the_commands_and_the_kit_away(self):
        home, conf = self.sandbox_home()
        plist = home / "Library" / "LaunchAgents" / "flowkit.tick.plist"
        mine = "set -g mouse on\nbind r source-file ~/.tmux.conf\n"
        (home / ".tmux.conf").write_text(mine)
        (conf / "handoff.conf").write_text("driver=tmux\n")
        self.assertEqual(self.handoff("setup", "remove").stdout, f"setup: nothing to remove\nkept, yours: {conf / 'handoff.conf'}\n")
        self.assertEqual(self.handoff("tmux", "install", str(PLUGIN)).returncode, 0)
        self.assertEqual(self.handoff("timer", "install", str(PLUGIN)).returncode, 0)
        lines = self.tmp / "claude" / "flowkit" / "lines.json"  # how each session was started, as the tick's pass keeps it
        lines.parent.mkdir(parents=True, exist_ok=True)
        lines.write_text("{}")
        self.assertEqual((home / ".tmux.conf").read_text(), mine + "\n# flowkit tmux kit (handoff plugin); your own settings "
                         "go below this line\nsource-file ~/.config/flowkit/tmux.conf\n".replace(
                             "~/.config/flowkit", str(conf)), "the config folder is not under this HOME: its full path")
        self.launchctl_calls()
        before = sorted(str(p) for p in self.tmp.rglob("*") if p.is_file())
        dry = self.handoff("setup", "remove", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(sorted(str(p) for p in self.tmp.rglob("*") if p.is_file()), before, "a dry run removes nothing")
        self.assertEqual(self.launchctl_calls(), [])
        out = self.handoff("setup", "remove")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.replace("removed: ", "would remove: ").replace(f"backup: {home / '.tmux.conf.flowkit-bak'}\n", ""),
                         dry.stdout, "the dry run named what went")
        gone = [plist, lines, conf / "tmux.conf", conf / "tmux-cheatsheet.md", conf / "kit-version", home / ".local" / "scripts" / "capacity.py",
                *(home / ".local" / "bin" / n for n in ("flowkit-tick", "flowkit-tmux", "flowkit-away", "flowkit-usage",
                                                           "flowkit-session", "flowkit-launch", "flowkit-start", "flowkit-ask", "flowkit-board"))]
        self.assertEqual([str(p) for p in gone if p.exists()], [])
        for path in gone:
            self.assertIn(f"removed: {path}", out.stdout)
        self.assertEqual(self.launchctl_calls(), [f"bootout gui/{os.getuid()}/flowkit.tick"])
        self.assertFalse((self.tmp / "loaded").exists())
        self.assertEqual((home / ".tmux.conf").read_text(), mine, "the user's tmux.conf is what it was")
        self.assertEqual((conf / "handoff.conf").read_text(), "driver=tmux\n")
        self.assertTrue(out.stdout.endswith(f"kept, yours: {conf / 'handoff.conf'}\n"), out.stdout)
        self.assertEqual(self.handoff("refresh", str(PLUGIN)).returncode, 0)
        self.assertFalse((home / ".local" / "bin" / "flowkit-tick").exists(), "the next session start copies nothing back")

    def test_setup_remove_leaves_a_capacity_py_and_a_source_line_of_the_user_s_own(self):
        home, conf = self.sandbox_home()
        self.assertEqual(self.handoff("tmux", "install", str(PLUGIN)).returncode, 0)
        own = home / ".local" / "scripts" / "capacity.py"
        own.write_text("print('mine')\n")
        (home / ".tmux.conf").write_text(f"source-file -q {conf / 'tmux.conf'}\n")
        out = self.handoff("setup", "remove")
        self.assertEqual(own.read_text(), "print('mine')\n")
        self.assertNotIn(str(own), out.stdout)
        self.assertEqual((home / ".tmux.conf").read_text(), f"source-file -q {conf / 'tmux.conf'}\n")
        self.assertIn(f"left: {home / '.tmux.conf'} still names {conf / 'tmux.conf'}; take that line out yourself\n", out.stdout)

    def test_record_says_what_the_doorbell_did(self):
        def recorded(name):
            out = self.handoff("record", "my-story", stdin=f"## {name} · 2026-10-27 12:00\nSession: x · Repo: /r\nNext: none\n")
            self.assertEqual(out.returncode, 0, out.stderr)
            return out.stdout.splitlines()[1:]
        self.assertEqual(recorded("s1"), ["reporter: none"])
        self.agents([{"kind": "interactive", "name": "my-story-report", "pid": os.getpid(), "status": "waiting"}])
        self.panes(f"{os.getppid()} %7")
        self.assertEqual(recorded("s2"), ["reporter: waiting"])
        self.agents([{"kind": "interactive", "name": "my-story-report", "pid": os.getpid(), "status": "idle"}])
        self.assertEqual(recorded("s3"), ["reporter: rung"])
        self.agents([{"kind": "background", "name": "my-story-report", "id": "b1", "sessionId": "B1", "status": "idle"}])
        self.assertEqual(recorded("s4"), ["reporter: background"])
        out = self.handoff("record", "my-story", stdin="## Final report · 2026-10-27 12:05\nall done\n")
        self.assertEqual(out.stdout.splitlines()[1:], [], "a final report rings nobody")

    def test_a_session_registers_itself_at_its_start(self):
        """The SessionStart hook: the pane the session's process runs in and what its tab was opened for."""
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in\nlist-panes) echo '{os.getppid()} %7 0';;\n"
                        "display-message) printf 'my-story<|fk|>\\n';;\nesac\n")
        stub.chmod(0o755)
        self.env.update(HOME=str(self.tmp / "home"), XDG_CONFIG_HOME=str(self.tmp / "xdg"), CLAUDE_PID=str(os.getpid()))
        state = self.tmp / "claude" / "flowkit" / "sessions.json"
        self.assertEqual(self.handoff("refresh", str(PLUGIN), stdin=json.dumps({"session_id": "s-1"})).stdout, "")
        entry = json.loads(state.read_text())["sessions"]["s-1"]
        self.assertEqual((entry["backend"], entry["place"], entry["story"], entry["adhoc"], entry["pid"]),
                         ("tmux", "%7", "my-story", False, os.getpid()))
        self.assertEqual(entry["config"], str(self.tmp / "claude"), "the login it runs on: its CLAUDE_CONFIG_DIR, as spelled")
        bare = {k: v for k, v in self.env.items() if k != "CLAUDE_CONFIG_DIR"}
        for env in (bare, {**bare, "CLAUDE_CONFIG_DIR": ""}):  # the default login, whose folder is the home's
            subprocess.run([sys.executable, str(HANDOFF), "refresh", str(PLUGIN)], input='{"session_id": "s-home"}', text=True, env=env, check=True)
            home = self.tmp / "home" / ".claude" / "flowkit" / "sessions.json"
            self.assertIsNone(json.loads(home.read_text())["sessions"]["s-home"]["config"], "unset, or empty: null")
            home.unlink()
        run = subprocess.run([sys.executable, "-c", "import os, subprocess, sys\n"
                              "os.environ['CLAUDE_PID'] = str(os.getpid())\n"
                              "sys.exit(subprocess.run([sys.executable, *sys.argv[1:]], input=b'{\"session_id\": \"s-inner\"}').returncode)",
                              str(HANDOFF), "refresh", str(PLUGIN)], env=self.env)
        self.assertEqual(run.returncode, 0, "a session this one runs in its own pane: the pane stays this one's")
        self.env["CLAUDE_PID"] = "1"  # no pane above it: a session outside tmux registers nothing
        self.assertEqual(self.handoff("refresh", str(PLUGIN), stdin=json.dumps({"session_id": "s-2"})).returncode, 0)
        self.assertEqual(self.handoff("refresh", str(PLUGIN), stdin="").returncode, 0, "run by hand: no session to register")
        self.assertEqual(list(json.loads(state.read_text())["sessions"]), ["s-1"])

    def test_a_session_registers_under_its_workspace_and_role(self):
        """The SessionStart hook: the story's workspace, else the one flowkit-launch was asked for, else
        the one that lists the session's folder; the role flowkit-launch gave it; a /clear keeps both."""
        repo, tab = self.tmp / "repo", self.tmp / "tab"
        repo.mkdir()
        tab.write_text("")
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in\nlist-panes) echo '{os.getpid()} %7 0';;\n"
                        f"display-message) printf '%s<|fk|>\\n' \"$(cat {tab})\";;\nesac\n")
        stub.chmod(0o755)
        self.env.update(HOME=str(self.tmp / "home"), XDG_CONFIG_HOME=str(self.tmp / "xdg"))
        (self.tmp / "xdg" / "flowkit").mkdir(parents=True)
        (self.tmp / "xdg" / "flowkit" / "workspaces.conf").write_text(f"[studio]\nfolder = {repo}\n[mobile]\n[notes]\n")
        (self.tmp / "claude" / "stories").mkdir()
        (self.tmp / "claude" / "stories" / "st.md").write_text("# st\n> workspace st-s1 · 2026-01-01 10:00 · notes\n")
        state = self.tmp / "claude" / "flowkit" / "sessions.json"

        def process():
            """A session's process: a child of this one, so its pane is %7."""
            proc = subprocess.Popen(["sleep", "30"])
            self.addCleanup(lambda: (proc.kill(), proc.wait()))
            return str(proc.pid)

        def start(sid, pid, cwd, **env):
            out = subprocess.run(["python3", str(HANDOFF), "refresh", str(PLUGIN)], input=json.dumps({"session_id": sid, "cwd": str(cwd)}),
                                 capture_output=True, text=True, env={**self.env, "CLAUDE_PID": pid, **env})
            self.assertEqual((out.returncode, out.stdout), (0, ""), out.stderr)
            entry = json.loads(state.read_text())["sessions"][sid]
            return entry.get("story"), entry.get("workspace"), entry.get("role")

        self.assertEqual(start("s-1", process(), repo / "src"), ("", "studio", None), "by its folder")
        asked = {"FLOWKIT_WORKSPACE": "mobile", "FLOWKIT_ROLE": "coordinator"}
        coordinator = process()
        self.assertEqual(start("s-2", coordinator, repo, **asked), ("", "mobile", "coordinator"), "as flowkit-launch was asked")
        self.assertEqual(start("s-3", coordinator, repo), ("", "mobile", "coordinator"), "a /clear: no folder takes it back")
        # a role taken away stays away, though the process still carries the one it was started with
        with mock.patch.dict(os.environ, self.env, clear=True):
            tag = self.module().session_tag
            self.assertEqual(tag({"sessionId": "s-3", "pid": int(coordinator)}, None, "-"), (0, "workspace: mobile\nrole: -"))
            self.assertEqual(start("s-3", coordinator, repo, **asked), ("", "mobile", ""), "the same session id: a compaction")
            self.assertEqual(start("s-3b", coordinator, repo, **asked), ("", "mobile", ""), "a new one: a /clear")
            self.assertEqual(tag({"sessionId": "s-3b", "pid": int(coordinator)}, None, "coordinator"),
                             (0, "workspace: mobile\nrole: coordinator"), "and is set again by hand")
        tab.write_text("st")
        self.assertEqual(start("s-4", process(), repo, FLOWKIT_WORKSPACE="mobile", FLOWKIT_ROLE="not a word"),
                         ("st", "notes", None), "in a story's tab: the story's own")
        tab.write_text("")
        self.assertEqual(start("s-5", process(), self.tmp, FLOWKIT_WORKSPACE="gone"), ("", None, None), "nothing names one")
        self.assertEqual(list(json.loads(state.read_text())["sessions"]), ["s-5"], "each took the pane from the one before")

    def test_nudge_sorts_the_waiting_sessions(self):
        me, shell = os.getpid(), os.getppid()
        self.agents([
            {"name": "s1", "kind": "interactive", "pid": me, "status": "waiting", "waitingFor": "input needed"},
            {"name": "s2", "kind": "interactive", "pid": 1, "status": "waiting", "waitingFor": "input needed"},
            {"name": "s3", "kind": "interactive", "pid": 1, "status": "waiting", "waitingFor": "permission prompt"},
            {"name": "x-report", "kind": "interactive", "pid": 1, "status": "waiting", "waitingFor": "input needed"},
            {"name": "s4", "kind": "background", "id": "b4", "sessionId": "B4", "pid": 1, "status": "waiting",
             "waitingFor": "input needed"},
            {"name": "s5", "kind": "interactive", "pid": 1, "status": "waiting", "waitingFor": "dialog open"},
            {"name": "s6", "kind": "interactive", "pid": 1, "status": "idle"},
        ])
        self.panes(f"{shell} %7")
        out = self.away("nudge", "--dry-run")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines(), [
            "would nudge s1 (tmux %7)",
            "unreachable s2: waits on a question outside tmux; answer it from the phone",
            "permission s3: waits on a permission prompt; answer it from the phone",
            "skipped x-report: a reporter never asks",
            "would nudge s4 (background)",
            "waiting s5: waits on dialog open",
        ])
        self.assertFalse(self.calls.exists())
        only = self.away("nudge", "--dry-run", "--only", "s6", "--only", "s3").stdout.splitlines()
        self.assertEqual(only, ["permission s3: waits on a permission prompt; answer it from the phone",
                                "s6: not waiting (idle)"])

    def test_nothing_waits(self):
        self.agents([{"name": "s1", "kind": "interactive", "pid": 1, "status": "busy"}])
        self.assertEqual(self.away("nudge").stdout.strip(), "no session waits on you")
        self.assertEqual(self.away("waiting").stdout.strip(), "nobody waits on you")
        self.assertEqual(self.away("nudge", "--what").returncode, 2)

    def test_away_writes_the_flag_the_nudge_runs_once_in_effect_and_back_lists(self):
        self.agents([
            {"name": "s3", "kind": "interactive", "pid": 1, "status": "waiting", "waitingFor": "permission prompt"},
        ])
        self.usage_answer()
        out = self.handoff("away").stdout.splitlines()
        self.assertTrue(self.flag.is_file())
        self.assertTrue(out[0].startswith("away: from "))
        self.assertTrue(out[1].startswith("Week 49% used, resets "))
        self.assertEqual(len(out), 2, "no nudge before the flag takes effect")
        nudge = lambda: self.handoff("away-nudge").stdout
        self.assertEqual(nudge(), "", "not in effect yet")
        self.set_flag(time.time() - 60, by="coord-a")
        self.assertEqual(nudge(), "permission s3: waits on a permission prompt; answer it from the phone\n")
        self.assertEqual(nudge(), "", "once per flag")
        self.set_flag(time.time() - 13 * 3600, by="coord-b", written=time.time() - 13 * 3600)
        self.assertEqual(nudge(), "", "an expired flag gets none")
        out = self.handoff("back").stdout.splitlines()
        self.assertFalse(self.flag.exists())
        self.assertEqual(out, ["away: off", "s3: waits on permission prompt"])
        self.assertFalse(self.calls.exists())
        self.assertEqual(nudge(), "")

    def asks(self, name, sid, status="waiting"):
        return {"name": name, "kind": "interactive", "pid": os.getpid(), "sessionId": sid, "status": status,
                "waitingFor": "input needed"}

    def nudging_tmux(self):
        """A tmux whose one pane, %7, is this test's shell, and in which Escape lets a session leave its
        question: from then on `claude agents` answers what next.json holds."""
        stub, then = self.tmp / "bin" / "tmux", self.tmp / "next.json"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in\nlist-panes) echo '{os.getppid()} %7';;\n"
                        f"send-keys) echo tmux \"$@\" >> {self.calls}; "
                        f"if [ \"$4\" = Escape ] && [ -f {then} ]; then mv {then} {self.tmp / 'agents.json'}; fi;;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        return then

    def escaped(self, wait):
        """Whether a nudge's Escape was typed within `wait` seconds."""
        deadline = time.time() + wait
        while time.time() < deadline and not (self.calls.exists() and "Escape" in self.calls.read_text()):
            time.sleep(0.05)
        return self.calls.exists() and "Escape" in self.calls.read_text()

    def test_the_nudge_leaves_a_session_the_user_is_answering_for_a_later_pass(self):
        self.agents([self.asks("demo-coord", "sa"), self.asks("demo-s2", "sb")])
        then = self.nudging_tmux()
        self.set_flag(time.time() - 60, by="coord-b")
        mark, nudged = self.mark("sa"), self.tmp / "claude" / "flowkit" / "away-nudged"
        mark.write_text(json.dumps({"prompted": True, "typed": time.time() - 60}))
        then.write_text(json.dumps([self.asks("demo-coord", "sa"), self.asks("demo-s2", "sb", "idle")]))
        nudge = lambda: self.handoff("away-nudge").stdout.splitlines()
        left = "present demo-coord: the user typed to it in the last 5 minutes; nudged once those are over"
        self.assertEqual(nudge(), [left, "nudged demo-s2 (tmux %7)"])
        self.assertEqual(self.calls.read_text().count("Escape"), 1, "the question the user is answering stays open")
        self.assertFalse(nudged.exists(), "one was left: a later pass comes back for it")
        self.assertEqual(nudge(), [left])
        self.assertEqual(self.calls.read_text().count("Escape"), 1)
        mark.write_text(json.dumps({"prompted": True, "typed": time.time() - 301}))
        then.write_text(json.dumps([self.asks("demo-coord", "sa", "idle"), self.asks("demo-s2", "sb", "idle")]))
        self.assertEqual(nudge(), ["nudged demo-coord (tmux %7)"], "five minutes after the last prompt typed to it")
        self.assertEqual(nudged.read_text(), self.flag.read_text())
        self.assertEqual(nudge(), [], "once per flag")
        self.set_flag(time.time() - 180, by="coord-b")  # two minutes from the first flag: never its stamp again
        (self.tmp / "agents.json").write_text("{")
        self.assertEqual(nudge(), ["cannot read `claude agents --json`: no session nudged"],
                         "who is present is unknown: the nudge of everybody, as it was")

    def test_away_starts_the_waiter_that_nudges_once_the_flag_is_in_effect(self):
        self.agents([self.asks("demo-s2", "sb")])
        then = self.nudging_tmux()
        self.usage_answer()
        self.env["FLOWKIT_RETRY_MINUTE"] = "0.2"  # the waiter's minute
        mark, nudged = self.mark("sb"), self.tmp / "claude" / "flowkit" / "away-nudged"
        self.handoff("away", "--by", "coord-a")
        self.assertFalse(self.escaped(0.6), "not before the flag takes effect")
        mark.write_text(json.dumps({"prompted": True, "typed": time.time()}))
        self.set_flag(time.time() - 60, by="coord-a")
        self.assertFalse(self.escaped(0.8), "in effect, and the user is answering its question")
        self.assertFalse(nudged.exists())
        then.write_text(json.dumps([self.asks("demo-s2", "sb", "idle")]))
        mark.write_text(json.dumps({"prompted": True, "typed": time.time() - 301}))
        self.assertTrue(self.escaped(5), "the waiter comes back for it, with no tick and no tmux client")
        deadline = time.time() + 5
        while time.time() < deadline and not nudged.exists():
            time.sleep(0.05)
        self.assertEqual(nudged.read_text(), self.flag.read_text())
        waiter = lambda: subprocess.Popen([sys.executable, str(HANDOFF), "away-nudge", "--wait"], env=self.env)
        self.assertEqual(waiter().wait(timeout=5), 0, "its flag was nudged: nothing to wait for")
        self.set_flag(time.time() + 240, by="coord-a")
        proc = waiter()
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        time.sleep(0.5)
        self.assertIsNone(proc.poll(), "it waits for the flag to take effect")
        self.flag.unlink()
        self.assertEqual(proc.wait(timeout=5), 0, "and ends with the flag")

    def test_away_takes_effect_five_minutes_on_and_counts_twelve_hours_from_then(self):
        self.usage_answer()
        out = self.handoff("away", "--by", "coord-a").stdout.splitlines()
        lines = self.flag.read_text().splitlines()
        at = datetime.strptime(lines[0], "%Y-%m-%d %H:%M").timestamp()
        self.assertTrue(time.time() + 240 < at <= time.time() + 360, "five minutes on, up to the minute")
        self.assertEqual(lines[1], "by: coord-a")
        self.assertRegex(lines[2], r"^set: \d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertLess(at - datetime.strptime(lines[2][5:], "%Y-%m-%d %H:%M").timestamp(), 7 * 60)
        self.assertEqual(out[0], f"away: from {lines[0]} (set by coord-a; questions go through until then; "
                                 "clears with back or after 12 hours)")
        self.assertIsNone(self.gate(), "not in effect before")
        self.assertEqual(self.handoff("away-status").stdout, f"away: from {lines[0]} (set by coord-a at {lines[2][5:]})\n")
        again = self.handoff("away", "--by", "coord-b").stdout.splitlines()[0]
        self.assertEqual(again, f"away: from {lines[0]} (already set by coord-a at {lines[2][5:]}; clears with back "
                                "or after 12 hours)")
        self.assertEqual(self.flag.read_text().splitlines(), lines, "a flag already set stays as it is")
        stamp = self.set_flag(time.time() - 60, by="coord-a")
        self.assertEqual(self.gate()["permissionDecision"], "deny", "in effect once its stamp has passed")
        self.assertEqual(self.handoff("away-status").stdout, f"away: since {stamp}\n")
        self.set_flag(time.time() - 12 * 3600 + 120, by="coord-a", written=time.time() - 12 * 3600 - 180)
        self.assertIsNotNone(self.gate(), "12 hours from the stamp it took effect, not from its write")
        self.set_flag(time.time() - 12 * 3600 - 120, by="coord-a", written=time.time() - 12 * 3600 - 420)
        self.assertIsNone(self.gate())
        self.assertEqual(self.handoff("away-status").stdout, "away: off\n")
        stamp = self.set_flag(time.time() - 60)
        self.assertEqual(self.gate()["permissionDecision"], "deny", "a raw one-line flag is in effect from its stamp")
        self.assertIn(f"since {stamp}", self.gate()["permissionDecisionReason"])
        self.set_flag(time.time() + 600)
        self.assertIsNone(self.gate(), "a raw stamp still ahead is not in effect yet")

    def test_away_rings_each_idle_coordinator_once(self):
        (self.tmp / "claude" / "coordination").mkdir()
        (self.tmp / "claude" / "coordination" / "demo.md").write_text("# demo\nCoordinator: `boss` · since 09:00\n")
        rows = [("boss", "idle"), ("demo-coord", "idle"), ("coord-b", "busy"), ("coord-demo-report", "idle"),
                ("demo-s2", "idle"), ("coord-c", "idle"), ("coord-d", "idle"), ("coord-w", "waiting")]
        self.agents([{"name": n, "kind": "interactive", "pid": 101 + i, "status": s} for i, (n, s) in enumerate(rows)]
                    + [{"name": "coord-e", "kind": "background", "pid": 120, "status": "idle"}])
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\n"
                        "list-panes) printf '%s\\n' " + " ".join(f"'{101 + i} %{i + 1} 0'" for i in range(8)) + ";;\n"
                        "capture-pane) if [ \"$5\" = %7 ]; then echo '│ > half typed'; "
                        "else printf '│ > \\033[2mreport now\\033[0m\\n'; fi;;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        self.usage_answer()
        out = self.handoff("away", "--by", "coord-c").stdout.splitlines()
        when = self.flag.read_text().splitlines()[0][-5:]
        self.assertEqual(out[2:], ["last call boss (tmux %1)", "last call demo-coord (tmux %2)",
                                   "no last call coord-b: busy", "no last call coord-d: draft",
                                   "no last call coord-w: waiting", "no last call coord-e: not in a tmux pane"])
        typed = self.calls.read_text().splitlines()
        self.assertEqual([t.split(" -l -- ")[0] for t in typed], ["tmux send-keys -t %1", "tmux send-keys -t %2"])
        self.assertTrue(typed[0].split(" -l -- ")[1].startswith(f"last call: the user goes away at {when}. Ask now "
                                                             "anything you need from them;"))
        self.assertTrue(typed[0].endswith("; run-shell sleep 0.5 ; send-keys -t %1 Enter"))
        self.handoff("away", "--by", "coord-b")
        self.assertEqual(len(self.calls.read_text().splitlines()), 2, "a flag already set rings nobody again")

    def test_a_coordinator_busy_only_with_its_watches_gets_the_last_call(self):
        """`claude agents` calls both busy. coord-m's turn is over and a Monitor alone runs: capacity's
        tick pass found so, and Claude Code's record of its process still says `shell` at the time the
        pass saw. coord-n's record moved since (a turn, a compaction): it is busy."""
        claude = self.tmp / "claude"
        self.agents([{"name": n, "kind": "interactive", "pid": 101 + i, "status": "busy", "sessionId": f"s{i}"}
                     for i, n in enumerate(("coord-m", "coord-n"))])
        (claude / "sessions").mkdir(parents=True, exist_ok=True)
        (claude / "capacity").mkdir(parents=True, exist_ok=True)
        for i in (0, 1):
            (claude / "sessions" / f"{101 + i}.json").write_text(json.dumps(
                {"pid": 101 + i, "sessionId": f"s{i}", "status": "shell", "statusUpdatedAt": 7 + i}))
        (claude / "capacity" / "running.json").write_text(json.dumps({"version": 1, "at": time.time(), "background": {
            str(101 + i): {"session": f"s{i}", "statusAt": 7, "watches": [["monitor", f"m{i}", 1.0, None]]} for i in (0, 1)}}))
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\nlist-panes) printf '%s\\n' '101 %1 0' '102 %2 0';;\n"
                        "capture-pane) printf '│ > \\033[2mreport now\\033[0m\\n';;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        self.usage_answer()
        out = self.handoff("away", "--by", "coord-a").stdout.splitlines()
        self.assertEqual(out[2:], ["last call coord-m (tmux %1)", "no last call coord-n: busy"])

    def test_a_coordinator_busy_at_the_last_call_that_then_only_keeps_a_watch_gets_it_once(self):
        """At the last call coord-w's record has moved since the tick's pass: busy. Before the flag takes
        effect its turn is over and a Monitor alone runs, as the next pass finds: a second try tells it,
        once."""
        claude = self.tmp / "claude"
        self.agents([{"name": "coord-w", "kind": "interactive", "pid": 101, "status": "busy", "sessionId": "s0"}])
        (claude / "sessions").mkdir(parents=True, exist_ok=True)
        (claude / "capacity").mkdir(parents=True, exist_ok=True)
        (claude / "sessions" / "101.json").write_text(json.dumps(
            {"pid": 101, "sessionId": "s0", "status": "shell", "statusUpdatedAt": 8}))
        running = lambda at: (claude / "capacity" / "running.json").write_text(json.dumps(
            {"version": 1, "at": time.time(), "background": {
                "101": {"session": "s0", "statusAt": at, "watches": [["monitor", "m0", 1.0, None]]}}}))
        running(7)
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\nlist-panes) printf '%s\\n' '101 %1 0';;\n"
                        "capture-pane) printf '│ > \\033[2mreport now\\033[0m\\n';;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        self.usage_answer()
        record = self.tmp / "claude" / "flowkit" / "last-call.json"
        none = lambda: json.loads(record.read_text())["none"]
        out = self.handoff("away", "--by", "coord-a").stdout.splitlines()
        self.assertEqual(out[2:], ["no last call coord-w: busy"])
        self.assertFalse(self.calls.exists() and self.calls.read_text())
        running(8)  # the pass after the turn: only the Monitor keeps it busy
        deadline = time.time() + 10
        while time.time() < deadline and "coord-w" in none():  # this pass, or the waiter `away` started
            self.handoff("away-nudge")
        self.assertEqual(none(), {})
        typed = self.calls.read_text().splitlines()
        self.assertEqual([t.split(" -l -- ")[0] for t in typed], ["tmux send-keys -t %1"])
        self.assertTrue(typed[0].split(" -l -- ")[1].startswith("last call: the user goes away at "))
        self.handoff("away-nudge")
        self.assertEqual(len(self.calls.read_text().splitlines()), 1, "told once")

    def test_a_coordinator_busy_at_the_last_call_gets_it_once_idle_until_the_flag_takes_effect(self):
        """Two fake coordinators busy at the last call: one goes idle before the flag takes effect and is
        told then, once; the other goes idle after it, in the very pass the moment passes in, and is
        not, and the away's own line names it."""
        state = lambda b, c: self.agents([{"name": "coord-b", "kind": "interactive", "pid": 101, "status": b, "sessionId": "sb"},
                                          {"name": "coord-c", "kind": "interactive", "pid": 102, "status": c, "sessionId": "sc"}])
        state("busy", "busy")
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\nlist-panes) printf '%s\\n' '101 %1 0' '102 %2 0';;\n"
                        "capture-pane) printf '│ > \\033[2mreport now\\033[0m\\n';;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        self.usage_answer()
        record = self.tmp / "claude" / "flowkit" / "last-call.json"
        none = lambda: json.loads(record.read_text())["none"]
        out = self.handoff("away", "--by", "coord-a").stdout.splitlines()
        self.assertEqual(out[2:], ["no last call coord-b: busy", "no last call coord-c: busy"])
        self.assertEqual(none(), {"coord-b": "busy", "coord-c": "busy"})
        stamp = self.flag.read_text().splitlines()[0]
        state("idle", "busy")  # coord-b is done before the flag takes effect
        deadline = time.time() + 10
        while time.time() < deadline and "coord-b" in none():  # this pass, or the waiter `away` started
            self.handoff("away-nudge")
        typed = self.calls.read_text().splitlines()
        self.assertEqual([t.split(" -l -- ")[0] for t in typed], ["tmux send-keys -t %1"])
        self.assertTrue(typed[0].split(" -l -- ")[1].startswith(f"last call: the user goes away at {stamp[-5:]}. Ask now"))
        self.assertEqual(none(), {"coord-c": "busy"})
        told = self.tmp / "claude" / "flowkit" / "told.jsonl"
        self.assertEqual([json.loads(line)["session"] for line in told.read_text().splitlines()], ["sb"], "noted as `tell` notes")
        self.handoff("away-nudge")
        self.assertEqual(len(self.calls.read_text().splitlines()), 1, "told once")
        self.assertEqual(self.handoff("away-status").stdout.splitlines(), [f"away: from {stamp} (set by coord-a at "
                                                                           f"{self.flag.read_text().splitlines()[2][5:]})"])
        past = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 60))  # the moment passes, the same flag
        text = self.flag.read_text().replace(stamp, past, 1)
        (self.tmp / "away.new").write_text(text)
        (self.tmp / "last-call.new").write_text(json.dumps({**json.loads(record.read_text()), "flag": text}))
        (self.tmp / "agents.new").write_text((self.tmp / "agents.json").read_text().replace("busy", "idle"))
        late = self.tmp / "claude.new"  # while `claude agents` answers a pass, the moment passes and coord-c is done
        late.write_text(f"#!/bin/sh\nmv {self.tmp / 'last-call.new'} {record} 2>/dev/null\n"
                        f"mv {self.tmp / 'away.new'} {self.flag} 2>/dev/null\ncat {self.tmp / 'agents.new'}\n")
        late.chmod(0o755)
        os.replace(late, self.tmp / "bin" / "claude")
        deadline = time.time() + 10
        while time.time() < deadline and self.flag.read_text() != text:  # this pass, or the waiter's
            self.handoff("away-nudge")
        self.assertEqual(self.flag.read_text(), text)
        state("idle", "idle")
        self.handoff("away-nudge")
        time.sleep(0.5)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1, "no last call once the flag is in effect")
        self.assertEqual(self.handoff("away-status").stdout, f"away: since {past} (no last call coord-c: busy)\n")
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        self.assertIn(f"away: since {past} (no last call coord-c: busy)\n",
                      self.handoff("state", str(self.tmp / "data"), str(repo)).stdout, "a close reads the same line")
        self.handoff("back")
        self.assertEqual(self.handoff("away-status").stdout, "away: off\n")

    def test_a_session_title_with_spaces_sets_and_clears_the_flag(self):
        self.agents([{"name": "coord planning", "kind": "interactive", "pid": 101, "status": "idle"}])
        self.panes("101 %1 0")
        self.usage_answer()
        out = self.handoff("away", "--by", "coord planning")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.flag.read_text().splitlines()[1], "by: coord-planning")
        self.assertNotIn("last call", out.stdout, "the setter gets none, whatever its name holds")
        out = self.handoff("back", "--by", "…")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(self.flag.exists())
        self.assertEqual(json.loads((self.tmp / "claude" / "flowkit" / "away-cleared").read_text())["by"], "unknown")

    def test_away_without_tmux_says_so_per_coordinator(self):
        self.agents([{"name": n, "kind": "interactive", "pid": 101 + i, "status": "idle"}
                     for i, n in enumerate(("demo-coord", "coord-b"))])
        (self.tmp / "bin" / "tmux").unlink()
        os.symlink(shutil.which("cat"), self.tmp / "bin" / "cat")
        self.env["PATH"] = str(self.tmp / "bin")  # the stub claude and what it needs: no tmux on this machine
        self.usage_answer()
        out = subprocess.run([sys.executable, str(HANDOFF), "away", "--by", "x"], capture_output=True, text=True, env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(self.flag.is_file())
        self.assertEqual([x for x in out.stdout.splitlines() if "last call" in x],
                         [f"no last call {n}: tmux or ps did not answer (FileNotFoundError)" for n in ("demo-coord", "coord-b")])
        self.assertEqual(out.stderr, "")

    def test_awake_sets_its_flag_clears_away_and_back_clears_both(self):
        awake, cleared = self.tmp / "claude" / "awake", self.tmp / "claude" / "flowkit" / "away-cleared"
        out = self.handoff("awake", "--by", "demo s1").stdout.splitlines()
        stamp = awake.read_text().splitlines()[0]
        self.assertEqual(awake.read_text(), f"{stamp}\nby: demo-s1\n")
        self.assertEqual(out, [f"awake: since {stamp} (set by demo-s1; the computer stays up between turns, questions "
                               "still reach you; clears with back or after 12 hours)"])
        self.assertIsNone(self.gate(), "out but reachable: a question still goes to the user")
        self.assertEqual(self.handoff("away-status").stdout, "away: off\n")
        self.set_flag(time.time() - 60, by="coord-a")
        self.assertEqual(self.handoff("awake", "--by", "demo-s1").stdout.splitlines()[1:], ["away: off"])
        self.assertFalse(self.flag.exists(), "one or the other: awake clears away")
        self.assertEqual(json.loads(cleared.read_text())["by"], "demo-s1")
        self.set_flag(time.time() - 60, by="coord-a")
        self.assertEqual(self.handoff("back", "--by", "demo-s1").stdout.splitlines(),
                         ["away: off", "awake: off", "nobody waits on you"])
        self.assertFalse(self.flag.exists() or awake.exists())
        self.assertEqual(self.handoff("back").stdout.splitlines(), ["away: off", "nobody waits on you"])

    def test_away_cmd_and_back_cmd_run_at_away_and_at_back_whichever_way_in(self):
        """The user's own command beside the flag: run by `handoff.py away` and `back`, which the skills
        run, and so by `flowkit-away`, which a shell function and an app run; one that fails is said
        and stops no flag; without the key nothing runs and nothing is said."""
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        conf, log = self.tmp / "flowkit" / "handoff.conf", self.tmp / "own.log"
        conf.parent.mkdir()
        self.usage_answer()
        out = self.handoff("away", "--by", "coord-a")
        self.assertEqual((out.returncode, [x for x in out.stdout.splitlines() if "_cmd" in x]), (0, []), "no key set")
        self.assertEqual(self.handoff("back", "--by", "coord-a").stdout.splitlines(), ["away: off", "nobody waits on you"])
        conf.write_text(f'away_cmd=echo "away in $(pwd -P)" >> {log}\nback_cmd=echo back >> {log}\n')
        home = os.path.realpath(self.tmp / "home")
        for way in (lambda *a: self.handoff(*a, "--by", "coord-a"), lambda *a: self.away(*a, "--by", "Flowkit")):
            log.unlink(missing_ok=True)
            out = way("away")
            self.assertEqual((out.returncode, out.stdout.splitlines()[-1]), (0, "away_cmd: ran"))
            self.assertEqual(log.read_text(), f"away in {home}\n", "through the shell, from the home folder")
            again = way("away")
            self.assertNotIn("away_cmd", again.stdout, "a flag already set runs nothing again")
            back = way("back")
            self.assertEqual((back.returncode, back.stdout.splitlines()), (0, ["away: off", "back_cmd: ran", "nobody waits on you"]))
            self.assertEqual(log.read_text(), f"away in {home}\nback\n")
        self.assertEqual(self.handoff("back").stdout.splitlines(), ["away: off", "back_cmd: ran", "nobody waits on you"],
                         "every back runs it, a flag there or not")
        conf.write_text(f"back_cmd=python3 {HANDOFF} back > {log}\n")  # a routine of the user's own that calls back
        self.assertEqual(self.handoff("back").stdout.splitlines(), ["away: off", "back_cmd: ran", "nobody waits on you"])
        self.assertEqual(log.read_text().splitlines(),
                         ["away: off", "back_cmd: not run (called from back_cmd)", "nobody waits on you"],
                         "the back it calls runs it no second time")
        conf.write_text("away_cmd=echo first >&2; echo no hold here >&2; exit 3\nback_cmd=exit 4\n")
        out = self.away("away")
        self.assertEqual((out.returncode, out.stdout.splitlines()[-1]),
                         (0, "away_cmd: failed (exit 3: no hold here); the away flag is set all the same"))
        self.assertTrue(self.flag.is_file())
        back = self.away("back")
        self.assertEqual((back.returncode, back.stdout.splitlines()[:2]),
                         (0, ["away: off", "back_cmd: failed (exit 4); both flags are cleared all the same"]))
        self.assertFalse(self.flag.exists())
        conf.write_text("away_cmd=sleep 29.5 &\n")  # a process of its own left behind: away does not wait for it
        started = time.time()
        out = self.handoff("away")
        subprocess.run(["pkill", "-f", "sleep 29.5"])
        self.assertEqual(out.stdout.splitlines()[-1], "away_cmd: ran")
        self.assertLess(time.time() - started, 20)
        conf.write_text(f"away_cmd=echo x >> {log}\nback_cmd=echo y >> {log}\n")
        for key in ("away_cmd", "back_cmd"):
            refused = self.handoff("conf", key, "true")
            self.assertEqual(refused.returncode, 1)
            self.assertIn(f"{key} is run as a command", refused.stderr)
            self.assertIn("only the user writes that line, by hand", refused.stderr)
        self.assertEqual(self.handoff("conf", "--commands").stdout.splitlines(), [
            f"runs a command: away_cmd=echo x >> {log} (away runs it when it sets the away flag: /handoff:away, "
            "flowkit-away away, an app that calls it; written by hand, `handoff.py conf` refuses it)",
            f"runs a command: back_cmd=echo y >> {log} (back runs it: /handoff:back, flowkit-away back, an app that calls "
            "it; written by hand, `handoff.py conf` refuses it)"])

    def test_back_prints_what_the_night_gate_denied_and_starts_the_list_again(self):
        log, conf = self.tmp / "claude" / "flowkit" / "away.jsonl", self.tmp / "flowkit" / "handoff.conf"
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.assertEqual(self.handoff("back").stdout.splitlines(), ["away: off", "nobody waits on you"])
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text("permission_gate=on\n")
        self.assertEqual(self.handoff("back").stdout.splitlines(),
                         ["away: off", "denied while away: nothing", "nobody waits on you"])
        self.assertFalse(log.exists(), "a list with nothing in it makes no log")
        at = time.mktime(time.strptime("2026-03-01 23:14", "%Y-%m-%d %H:%M"))
        denial = {"kind": "permission", "away": "2026-03-01 22:00", "session_id": "0a1b2c3d-0000-4000-8000-00000000000d",
                  "name": "demo-s2", "cwd": "/Users/me/repo", "tool_name": "Bash", "what": "git push origin main",
                  "count": 1, "stopped": False}
        lines = [{**denial, "at": at - 86400, "what": "the night before"}, {"at": at - 80000, "kind": "back", "by": "demo-s1"},
                 {**denial, "at": at}, {"at": at + 30, "kind": "of a later release"},
                 {**denial, "at": at + 60, "name": None, "tool_name": "Write", "what": "/Users/me/repo/x", "count": 3, "stopped": True}]
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(json.dumps(entry) + "\n" for entry in lines) + "[1]\nhalf a li")
        self.assertEqual(self.handoff("back", "--by", "demo-s1").stdout.splitlines(), [
            "away: off", f"denied while away: 2 permission prompts (the away log: {log})",
            "  2026-03-01 23:14  demo-s2  /Users/me/repo  Bash: git push origin main",
            "  2026-03-01 23:15  0a1b2c3d-0000-4000-8000-00000000000d  /Users/me/repo  Write: /Users/me/repo/x  (stopped the session)",
            "nobody waits on you"])
        last = json.loads(log.read_text().splitlines()[-1])
        self.assertEqual((last["kind"], last["by"]), ("back", "demo-s1"))
        self.assertEqual(self.handoff("back").stdout.splitlines()[1], "denied while away: nothing")
        conf.write_text("permission_gate=off\n")
        with log.open("a") as f:
            f.write(json.dumps({**denial, "at": at + 120}) + "\n")
        self.assertIn("denied while away: 1 permission prompt (", self.handoff("back").stdout)  # whatever the setting says now

    def test_back_prints_a_denial_on_one_line_whatever_its_fields_hold(self):
        log = self.tmp / "claude" / "flowkit" / "away.jsonl"
        log.parent.mkdir(parents=True)
        at = time.mktime(time.strptime("2026-03-01 23:14", "%Y-%m-%d %H:%M"))
        bad = "\ud83d\x1b[2J\x07\x00"  # half an emoji, as a hook's input can carry one, and what a terminal acts on
        denial = {"at": at, "kind": "permission", "away": "2026-03-01 22:00", "session_id": "0a1b2c3d-0000-4000-8000-00000000000d",
                  "name": f"demo{bad}-s2", "cwd": f"/Users/me/re{bad}po", "tool_name": "Bash",
                  "what": f"printf '{bad}\x1b]0;title\x07'   done", "count": 1, "stopped": False}
        plain = {**denial, "at": at + 60, "name": "demo-s3", "cwd": "/Users/me/repo", "what": "git push"}
        log.write_text(json.dumps(denial) + "\n" + json.dumps(plain) + "\n")
        out = self.handoff("back", "--by", "demo-s1")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertEqual(out.stdout, "".join(text + "\n" for text in (
            "away: off", f"denied while away: 2 permission prompts (the away log: {log})",
            "  2026-03-01 23:14  demo??[2J??-s2  /Users/me/re??[2J??po  Bash: printf '??[2J???]0;title?' done",
            "  2026-03-01 23:15  demo-s3  /Users/me/repo  Bash: git push",
            "nobody waits on you")))
        first, _, last = log.read_text().splitlines()
        self.assertEqual((json.loads(first), json.loads(last)["kind"]), (denial, "back"))  # the log keeps what was asked
        with log.open("a") as f:
            f.write(json.dumps({**plain, "at": at + 120, "name": "démo", "what": "echo \U0001f642"}) + "\n")
        self.env["PYTHONIOENCODING"] = "ascii"  # a terminal that cannot show a character gets it escaped
        out = self.handoff("back")
        self.assertEqual((out.returncode, out.stdout.splitlines()[2]),
                         (0, "  2026-03-01 23:16  d\\xe9mo  /Users/me/repo  Bash: echo \\U0001f642"))

    def test_a_list_back_could_not_print_leaves_no_mark_and_the_next_back_prints_it(self):
        log = self.tmp / "claude" / "flowkit" / "away.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps({"at": time.time() - 3600, "kind": "permission", "away": "2026-03-01 22:00",
                                   "session_id": "0a1b2c3d-0000-4000-8000-00000000000d", "name": "demo-s2", "cwd": "/Users/me/repo",
                                   "tool_name": "Bash", "what": "git push origin main", "count": 1, "stopped": False}) + "\n")
        kinds = lambda: [json.loads(text)["kind"] for text in log.read_text().splitlines()]
        (self.tmp / "bin" / "claude").write_text(f"#!/bin/sh\necho \"$@\" >> {self.calls}\necho '[]'\n")
        read, write = os.pipe()
        os.close(read)  # whoever read what `back` prints is gone before it starts
        try:
            subprocess.run(["python3", str(HANDOFF), "back"], stdout=write, stderr=subprocess.DEVNULL, env=self.env)
        finally:
            os.close(write)
        self.assertEqual(kinds(), ["permission"])
        self.assertTrue(self.calls.is_file() and "agents" in self.calls.read_text(), "the sessions that wait are still looked at")
        out = self.handoff("back").stdout
        self.assertIn("denied while away: 1 permission prompt (", out)
        self.assertIn("  demo-s2  /Users/me/repo  Bash: git push origin main", out)
        self.assertEqual(kinds(), ["permission", "back"])

    def test_a_shell_sets_and_clears_both_flags_through_flowkit_away(self):
        self.usage_answer()
        awake = self.tmp / "claude" / "awake"
        self.assertEqual(self.away("awake").returncode, 0)
        self.assertEqual(awake.read_text().splitlines()[1], "by: shell")
        self.assertTrue(self.away("away", "--by", "zsh").stdout.startswith("away: from "))
        self.assertEqual(self.flag.read_text().splitlines()[1], "by: zsh")
        self.assertEqual(self.away("back").stdout.splitlines(), ["away: off", "awake: off", "nobody waits on you"])
        self.assertEqual(self.away("awake", "--by").returncode, 2, "a flag without its name is the usage")
        # the kit's copy in ~/.local/bin has no plugin beside it: the newest installed handoff is used
        copy = self.tmp / "local" / "flowkit-away"
        copy.parent.mkdir()
        shutil.copy(AWAY_BIN, copy)
        run = lambda *args: subprocess.run(["python3", str(copy), *args], capture_output=True, text=True, env=self.env)
        none = run("awake")
        self.assertEqual(none.returncode, 3)
        self.assertIn("flowkit-away awake: the handoff plugin is not installed", none.stderr)
        self.assertFalse(awake.exists())
        old = self.tmp / "old"
        (old / ".claude-plugin").mkdir(parents=True)
        (old / ".claude-plugin" / "plugin.json").write_text('{"version": "0.9.0"}')
        (old / "scripts").mkdir()
        (old / "scripts" / "handoff.py").write_text("raise SystemExit('an older handoff was picked')\n")
        (self.tmp / "claude" / "plugins").mkdir()
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"plugins": {"handoff@flowkit": [{"installPath": str(PLUGIN)}, {"installPath": str(old)}]}}))
        done = run("awake")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertTrue(awake.is_file())

    def idle_hold(self, **env):
        """keep-awake.sh at a turn's end, with a stub caffeinate and pkill: whether the idle hold that
        keeps the computer up between turns was started."""
        calls, holds = self.tmp / "pkill.calls", self.tmp / "holds"
        for path in (calls, holds):
            path.unlink(missing_ok=True)
        for name, line in (("caffeinate", f'echo "$@" >> {holds}'), ("pkill", f'echo "$@" >> {calls}')):
            stub = self.tmp / "bin" / name
            stub.write_text(f"#!/bin/sh\n{line}\n")
            stub.chmod(0o755)
        base = {k: v for k, v in self.env.items() if k != "CLAUDE_CODE_BRIDGE_SESSION_ID"}
        subprocess.run([str(PLUGIN / "scripts" / "keep-awake.sh"), "idle-hold"], input="{}", text=True, check=True,
                       capture_output=True, env={**base, "CLAUDE_PID": "999999", **env})
        idle, turn = "-f -x caffeinate -i -t 7200 -w 999999\n", "-f -x caffeinate -i -t 900 -w 999999\n"
        self.assertIn(calls.read_text(), (turn, idle + turn), "the turn hold always goes; the idle hold restarts")
        started = calls.read_text() == idle + turn
        deadline = time.time() + 5
        while started and not holds.exists() and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(holds.read_text() if holds.exists() else "", "-i -t 7200 -w 999999\n" if started else "")
        return started

    def test_the_idle_hold_follows_remote_control_the_away_and_the_awake_flag(self):
        awake = self.tmp / "claude" / "awake"
        self.assertFalse(self.idle_hold(), "at the computer, no Remote Control: nothing is held between turns")
        self.assertTrue(self.idle_hold(CLAUDE_CODE_BRIDGE_SESSION_ID="b1"))
        awake.write_text("2026-11-27 16:00\nby: shell\n")
        self.assertTrue(self.idle_hold(), "out but reachable")
        old = time.time() - 13 * 3600
        os.utime(awake, (old, old))
        self.assertFalse(self.idle_hold(), "twelve hours after its write the awake flag no longer counts")
        self.set_flag(time.time() + 240, by="coord-a")
        self.assertTrue(self.idle_hold(), "away counts from its write, the minutes before it takes effect included")

    def test_idle_release_clears_a_flag_in_effect_at_a_prompt_typed_at_the_computer(self):
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        typed = lambda prompt="carry on with the second one": self.context(10, prompt)
        self.idle(5)
        typed("Repo: /Users/me/repo   Session: demo-s1\n\nToday: …")
        effect = time.time() - 31 * 60  # one instant for both writes of this flag: a minute may roll over between them
        stamp = self.set_flag(effect, by="coord-a")
        typed()
        self.assertTrue(self.flag.exists(), "off until idle_release=on")
        self.assertEqual(self.handoff("conf", "idle_release", "on").returncode, 0)
        self.idle(120)
        typed()
        self.assertTrue(self.flag.exists(), "nobody touched the keyboard: the prompt came from a phone")
        self.idle(None)
        typed()
        self.assertTrue(self.flag.exists(), "no reading (not a Mac): nothing is cleared")
        self.idle(5)
        typed("<task-notification>\n<task-id>b1</task-id>")
        self.context(10)
        self.assertTrue(self.flag.exists(), "a task's notice and a batch of tool calls are not the user typing")
        self.set_flag(time.time() - 28 * 60, by="coord-a")  # 28: its stamp drops the seconds, up to a minute older
        typed()
        self.assertTrue(self.flag.exists(), "the first half hour of a flag: the goodnight prompts")
        self.assertEqual(self.set_flag(effect, by="coord-a"), stamp)
        os.utime(self.flag)  # an unattended close re-stamped it since: the half hour still counts from its effect
        self.assertIn(f"in effect since {stamp}", self.context(10))
        heard = typed()
        self.assertFalse(self.flag.exists())
        self.assertRegex(heard, r"^Away flag cleared by a prompt typed at the computer at \d{4}-\d\d-\d\d \d\d:\d\d: "
                                r"the user is back, questions go to them again\.$")
        self.assertIsNone(self.gate("s2"), "for every session")

    def test_idle_release_is_refused_where_nothing_reports_the_idle_time(self):
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        conf = self.tmp / "flowkit" / "handoff.conf"
        set_to = lambda value: subprocess.run([sys.executable, str(HANDOFF), "conf", "idle_release", value],
                                              capture_output=True, text=True, env={**self.env, "PATH": str(self.tmp / "bin")})
        refused = set_to("on")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("idle_release=on needs macOS", refused.stderr)
        self.assertFalse(conf.exists())
        self.assertEqual(set_to("off").returncode, 0)
        self.idle(5)
        self.assertEqual(set_to("on").returncode, 0)
        self.assertEqual(conf.read_text(), "idle_release=on\n")

    def test_the_gate_lets_a_session_ask_within_five_minutes_of_a_prompt_the_user_typed(self):
        self.set_flag(time.time() - 60, by="coord-a")
        mark = self.mark("s1")
        denied = lambda: (self.gate("s1") or {}).get("permissionDecision") == "deny"
        self.context(10, "Repo: /Users/me/repo   Session: demo-s1\n\nToday: …")
        self.assertTrue(denied(), "a session's first prompt is its launch brief")
        for prompt in ("<task-notification>\n<task-id>b1</task-id>", "Another Claude session sent a message: "
                       '<cross-session-message from="uds:/tmp/x">hi</cross-session-message>',
                       "From session coord-1, not the user. Carry on with the review.",
                       "From a session, not the user. Any news?",
                       "[Cross-session idle notice] demo-s2 is idle", "<command-name>/model</command-name>",
                       "<local-command-stdout>Set model</local-command-stdout>", "<bash-input>ls</bash-input>",
                       "Your last turn stopped on the usage limit at 03:00. Carry on from where you were.",
                       "Your last turn ended on an API error (overloaded) at 03:00. Carry on from where you were.",
                       "Your last turn hit the output token limit at 03:00. Carry on, in smaller pieces.",
                       "away since 2026-11-19 23:15: I am off. Answer the question you asked with the recommended option",
                       "away: I am off. Answer the question", "report now", "closed demo-s2", "closed app!12#2",
                       "last call: the user goes away at 23:15. Ask now anything you need from them",
                       "reminder: from flowkit's tick, not the user. Send the user one push notification now",
                       "wake: S2 merged: rebase onto main and carry on",
                       "flowkit: no word from the user since 14:50. What you staged for their test waits for their Start no longer"):
            self.context(10, prompt)
            self.assertTrue(denied(), prompt)
        self.context(10, "go with 2, and keep the old name")
        self.assertFalse(denied(), "typed by the user a moment ago")
        self.assertEqual(self.gate("s2")["permissionDecision"], "deny", "another session is still denied")
        mark.write_text(json.dumps({**json.loads(mark.read_text()), "typed": time.time() - 301}))
        self.assertTrue(denied(), "five minutes on")
        self.handoff("context", stdin=json.dumps({"session_id": "s1", "hook_event_name": "PostToolUse",
                                                   "tool_name": "AskUserQuestion", "tool_response": {}}))
        self.assertFalse(denied(), "an answered question counts too")
        self.flag.unlink()
        self.assertIsNone(self.gate("s2"))

    def test_a_mark_an_older_release_left_in_the_temp_folder_is_read_until_the_session_writes_its_own(self):
        """Before 0.14.0 the hooks kept a session's state in the temp folder; a session that started
        then is still answering there."""
        self.set_flag(time.time() - 60, by="coord-a")
        old = self.tmp / "flowkit-context-s1.json"  # TMPDIR is the test's folder
        old.write_text(json.dumps({"prompted": True, "typed": time.time() - 30}))
        denied = lambda: (self.gate("s1") or {}).get("permissionDecision") == "deny"
        self.assertFalse(denied(), "typed half a minute ago, as the old mark says")
        self.context(10, "go with 2")
        new = json.loads(self.mark("s1").read_text())
        self.assertTrue(new["prompted"] and time.time() - new["typed"] < 30, "carried over, then stamped here")
        old.write_text(json.dumps({"prompted": True, "typed": time.time() - 301}))
        self.assertFalse(denied(), "its own mark counts once it is there")
        self.mark("s1").write_text("not json")
        old.write_text("[]")
        self.assertTrue(denied(), "neither can be read: nobody typed")

    def test_refresh_prunes_the_hook_state_of_sessions_a_month_gone(self):
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        old = time.time() - 31 * 86400
        for sid, at in (("gone", old), ("here", None)):
            self.mark(sid).write_text("{}")
            os.utime(self.mark(sid), (at, at) if at else None)
        self.assertEqual(self.handoff("refresh", str(PLUGIN)).stdout, "")
        self.assertEqual([f.name for f in self.mark("x").parent.iterdir()], ["here.json"])

    def test_every_session_hears_the_set_and_the_clear_once(self):
        self.usage_answer()
        hear = lambda sid, prompt=None: self.context(10, prompt, sid=sid)
        self.assertIsNone(hear("s1", "hi"))
        self.handoff("away", "--by", "coord-a")
        stamp, _, now = self.flag.read_text().splitlines()
        line = (f"Away flag set by coord-a at {now[5:]}: the user is away from {stamp}. Until then questions go "
                "through; from then on a question is denied unless the user typed to this session in the 5 "
                'minutes before it, and you take the recommended option, marked "(auto)".')
        self.assertEqual(hear("s1"), line, "mid-run, at the next batch of tool calls")
        self.assertIsNone(hear("s1"))
        self.assertIsNone(hear("s1", "next"))
        self.assertEqual(hear("s2", "hi"), line)
        self.assertIsNone(hear("s2", "hi"))
        self.handoff("back", "--by", "coord-b")
        now = json.loads((self.tmp / "claude" / "flowkit" / "away-cleared").read_text())["at"]
        cleared = f"Away flag cleared by coord-b at {now}: the user is back, questions go to them again."
        self.assertEqual(hear("s1"), cleared)
        self.assertIsNone(hear("s1"))
        self.assertEqual(hear("s2", "hi"), cleared)
        self.assertIsNone(hear("s3", "hi"), "a session that never heard of it hears nothing")
        stamp = self.set_flag(time.time() - 60)
        self.assertEqual(hear("s1"), f"Away flag set by unknown at {stamp}, in effect since {stamp}: a question is "
                                     "denied unless the user typed to this session in the last 5 minutes; take the "
                                     'recommended option, marked "(auto)".')
        old = time.time() - 13 * 3600
        self.set_flag(old, written=old)
        self.assertEqual(hear("s1"), "Away flag expired (12 hours after it took effect): questions go to the user again.")
        self.set_flag(time.time() - 60)
        hear("s1")
        self.flag.unlink()
        self.assertEqual(hear("s1"), "Away flag removed: the user is back, questions go to them again.")
        ctx = self.context(45, "again", sid="s1")
        self.assertTrue(ctx.startswith("Context ~45%"), "the context line comes alone when the flag did not move")

    def test_restamp_keeps_an_unattended_chain_unattended(self):
        self.assertEqual(self.handoff("restamp").stdout, "away: off\n")
        self.assertFalse(self.flag.exists())
        self.flag.write_text("2026-10-27 01:10\n")
        old = time.time() - 11 * 3600
        os.utime(self.flag, (old, old))
        out = self.handoff("restamp").stdout
        self.assertRegex(out, r"^away: since 2026-10-27 01:10 \(re-stamped \d\d:\d\d; clears with back or after 12 hours\)\n$")
        self.assertLess(time.time() - self.flag.stat().st_mtime, 60)
        self.assertEqual(self.flag.read_text(), "2026-10-27 01:10\n")
        self.assertEqual(self.handoff("away-status").stdout, "away: since 2026-10-27 01:10\n")
        self.assertFalse(self.calls.exists(), "no nudge")
        self.assertFalse((self.tmp / "probes").exists(), "no usage call")
        stamp = self.set_flag(time.time() + 240, by="coord-a")
        self.assertRegex(self.handoff("restamp").stdout, rf"^away: from {stamp} \(set by coord-a at {stamp}\) "
                         r"\(re-stamped \d\d:\d\d; clears with back or after 12 hours\)\n$", "one line, and not `since` before it is")

    def usage_answer(self, hours=15):
        stamp = datetime.fromtimestamp(time.time() + hours * 3600 + 60, timezone.utc).isoformat()
        limits = [
            {"kind": "session", "percent": 9, "resets_at": stamp, "scope": None},
            {"kind": "weekly_all", "percent": 49, "resets_at": stamp, "scope": None},
            {"kind": "weekly_scoped", "percent": 37, "resets_at": stamp,
             "scope": {"model": {"id": None, "display_name": "Fable"}, "surface": None}},
        ]
        answer = {"type": "control_response", "response": {
            "subtype": "success", "request_id": "flowkit-usage", "response": {"rate_limits": {
                "limits": limits,
                "weekly_scoped_shares": [
                    {"limit_index": 2, "used_percent_of_weekly": 19, "allowance_percent_of_weekly": 50}]}}}}
        (self.tmp / "usage.jsonl").write_text('{"type":"system","subtype":"hook_started"}\n' + json.dumps(answer) + "\n")
        return time.strftime("%a %H:%M", time.localtime(time.time() + hours * 3600 + 60))

    def probes(self):
        path = self.tmp / "probes"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def test_usage_line_then_cache_per_config_folder(self):
        when = self.usage_answer()
        out = self.handoff("usage")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), f"Week 49% used, resets {when} (in 15 h) · Fable 37% of its bucket, "
                                             "19% of the week (cap 50%) · 5-hour 9%")
        (self.tmp / "usage.jsonl").unlink()
        cached = json.loads(self.handoff("usage", "--json").stdout)
        self.assertEqual((cached["source"], cached["models"][0]["week_share"], self.probes()), ("cache", 19, 1))
        self.env["CLAUDE_CONFIG_DIR"] = str(self.tmp / "other")
        self.assertEqual(json.loads(self.handoff("usage", "--json").stdout)["source"], "old")
        self.assertEqual(self.probes(), 2)

    def login(self, account, organization="org-1", path=None):
        """A fake account file: who is logged in under the test's CLAUDE_CONFIG_DIR, or at `path`."""
        (path or self.tmp / "claude" / ".claude.json").write_text(json.dumps({
            "claudeInChromeDefaultEnabled": False,
            "oauthAccount": {"accountUuid": account, "organizationUuid": organization, "displayName": "Me"}}))
        return {"account": account, "organization": organization}

    def two_logins(self):
        """Two logins on one config folder, as Claude Code keeps them: the home's ~/.claude is the
        test's config folder; with CLAUDE_CONFIG_DIR unset the account file is ~/.claude.json, with
        it set to ~/.claude it is the one inside. Returns (who is which, the folder's spelling)."""
        home = self.tmp / "home"
        (home / ".claude").symlink_to(self.tmp / "claude")
        self.env["HOME"] = str(home)
        return self.login("acct-home", path=home / ".claude.json"), self.login("acct-folder"), str(home / ".claude")

    def test_usage_is_kept_and_named_per_account(self):
        plain, folder, spelled = self.two_logins()
        self.usage_answer()
        ask = lambda *args: json.loads(self.handoff("usage", "--json", *args).stdout)
        del self.env["CLAUDE_CONFIG_DIR"]
        first = ask()
        self.assertEqual((first["source"], first["account"], self.probes()), ("live", plain, 1))
        self.env["CLAUDE_CONFIG_DIR"] = spelled
        other = ask()
        self.assertEqual((other["source"], other["account"], self.probes()), ("live", folder, 2),
                         "the same folder, another login: never the first one's answer")
        del self.env["CLAUDE_CONFIG_DIR"]
        again = ask()
        self.assertEqual((again["source"], again["account"], self.probes()), ("cache", plain, 2))
        swapped = self.login("acct-home", "org-2", path=self.tmp / "home" / ".claude.json")
        after = ask()
        self.assertEqual((after["source"], after["account"], self.probes()), ("live", swapped, 3),
                         "a /login to another organization: the answer before it is not this account's")
        (self.tmp / "usage.jsonl").unlink()
        old = json.loads(subprocess.run(["python3", str(PLUGIN / "bin" / "flowkit-usage"), "--json", "--live"],
                                        capture_output=True, text=True, env=self.env).stdout)
        self.assertEqual((old["source"], old["account"]), ("old", None), "figures of no call name no account")

    def test_usage_falls_back_to_the_newest_week_file(self):
        out = self.handoff("usage")
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stdout.strip(),
                         "usage: the live call failed (no answer (exit 1)), and no status line has recorded a week")
        weeks = self.tmp / "claude" / "usage-stats"
        weeks.mkdir()
        (weeks / "week-1.json").write_text('{"seven_day_pct": 10, "resets_at": 1}')
        (weeks / "week-2.json").write_text(json.dumps({"seven_day_pct": 49, "resets_at": int(time.time()) + 7200,
                                                       "five_hour_pct": 11, "updated": "2026-10-20T09:50:55Z"}))
        for name in ("week-1.json", "week-2.json"):  # one change time, as a coarse clock gives: `updated` decides
            os.utime(weeks / name, (1000, 1000))
        out = self.handoff("usage")
        self.assertEqual(out.returncode, 0)
        self.assertRegex(out.stdout.strip(), r"^usage: the live call failed \(no answer \(exit 1\)\); old figures "
                                             r"from the status line at \w+ \d\d:\d\d: Week 49% used, resets "
                                             r"\w+ \d\d:\d\d \(in 2 h\) · 5-hour 11%$")
        self.assertEqual(json.loads(self.handoff("usage", "--json").stdout)["models"], [])

    def context(self, pct, prompt=None, calls=(), sid="s1", name="story-s3", requests=30, **extra):
        stats = self.tmp / "claude" / "session-stats"
        stats.mkdir(parents=True, exist_ok=True)
        if pct != "missing":
            (stats / f"{sid}.json").write_text(json.dumps({"session_id": sid, "session_name": name, "ctx_pct": pct}))
        transcript = self.tmp / f"{sid}.jsonl"
        transcript.write_text("".join(f'{{"requestId":"req_{i}"}}\n' for i in range(requests)))
        data = {"session_id": sid, "transcript_path": str(transcript), **extra}
        if prompt is not None:
            data.update(hook_event_name="UserPromptSubmit", prompt=prompt)
        else:
            data.update(hook_event_name="PostToolBatch", tool_calls=list(calls))
        out = self.handoff("context", stdin=json.dumps(data)).stdout
        if not out:
            return None
        hook = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(hook["hookEventName"], "UserPromptSubmit" if prompt is not None else "PostToolBatch")
        return hook["additionalContext"]

    def test_context_every_prompt_at_40(self):
        self.assertIsNone(self.context(39, "hi"))
        self.assertTrue(self.context(45, "hi").startswith("Context ~45%. Repo work: /handoff:close"))
        self.assertIn("/compact Keep:", self.context(45, "again"))
        self.assertIsNone(self.context(45), "the prompt told step 40")
        self.assertIn("~45%", self.context(45, "/handoff:away"), "away does not latch")

    def test_context_a_coordinator_hands_the_user_no_compact_line(self):
        """By the role flowkit noted, else by the name; the role taken away, it is a session like any other."""
        kept = self.tmp / "claude" / "flowkit" / "sessions.json"
        kept.parent.mkdir(parents=True, exist_ok=True)
        for role, name, own in ((None, "shop-coordinator", True), ("coordinator", "shop", True), ("", "shop-coordinator", False),
                                (None, "shop-s3", False)):
            kept.write_text(json.dumps({"version": 1, "sessions": {"s1": {} if role is None else {"role": role}}}))
            with self.subTest(role=role, name=name):
                line = self.context(45, "hi", name=name)
                self.assertTrue(line.startswith("Context ~45%. " + ("A coordinator compacts itself" if own else "Repo work: ")), line)
                self.assertEqual("/compact Keep:" in line, not own)

    def test_context_mid_run_steps(self):
        self.assertIsNotNone(self.context(41))
        self.assertIsNone(self.context(48))
        self.assertIn("~50%", self.context(50))
        self.assertIsNone(self.context(55))
        self.assertIn("~63%", self.context(63))
        self.assertIsNone(self.context(70))

    def test_context_quiet_from_a_close_until_the_next_prompt(self):
        self.assertIsNotNone(self.context(41))
        skill = {"tool_name": "Skill", "tool_input": {"skill": "handoff:close", "args": "spawn"}}
        self.assertIsNone(self.context(52, calls=[skill]))
        self.assertIsNone(self.context(61))
        self.assertIsNotNone(self.context(61, "next request"), "a close does not silence the prompt line")
        self.assertIsNone(self.context(62), "resumes at the step reached")
        self.assertIsNone(self.context(62, "/handoff:close spawn"))
        self.assertIsNone(self.context(65))

    def test_context_low_reading_clears_missing_does_not(self):
        self.assertIsNotNone(self.context(41))
        self.assertIsNone(self.context("missing"))
        self.assertIsNone(self.context(None))
        self.assertIsNone(self.context(42))
        self.assertIsNone(self.context(36))
        self.assertIsNone(self.context(42))
        self.assertIsNone(self.context(35))
        self.assertIsNotNone(self.context(42), "a reading of 35% or less clears the steps")

    def test_context_silent_for_subagents_reporters_and_cold_sessions(self):
        self.assertIsNone(self.context(50, "hi", agent_id="a1"))
        self.assertIsNone(self.context(50, "hi", name="story-report"))
        self.assertIsNone(self.context(50, "hi", requests=29))
        self.assertIsNotNone(self.context(50, "hi", name="story-coordinator"))
        self.assertIsNone(self.context("missing", "hi", sid="nostats"))

    SID = "5e55f00d-0000-0000-0000-000000000000"

    def retry_setup(self, autoretry="on", away=True, status="idle", story="", screen="│ > \n", in_mode="0"):
        """A live fake session (a sleep) in pane %7 with its sessions file and transcript; the tmux stub
        answers display-message with the story, capture-pane with the screen, and records the rest."""
        if getattr(self, "proc", None):  # the previous case's session ends, and its waiter with it
            self.proc.kill()
            self.proc.wait()
        self.proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (self.proc.kill(), self.proc.wait()))
        self.pid = self.proc.pid
        self.calls.unlink(missing_ok=True)
        (self.tmp / "claude" / "sessions").mkdir(exist_ok=True)
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(json.dumps(
            {"sessionId": self.SID, "name": "s4", "kind": "interactive", "status": status}))
        self.transcript = self.tmp / "t.jsonl"
        self.transcript.write_text("{}\n")
        (self.tmp / "flowkit").mkdir(exist_ok=True)
        (self.tmp / "flowkit" / "handoff.conf").write_text(f"autoretry={autoretry}\n")
        if away:
            self.flag.write_text("2026-10-20 01:00\n")
        (self.tmp / "story").write_text(story)
        (self.tmp / "screen").write_text(screen)
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in list-panes) echo '{self.pid} %7 {in_mode}';;\n"
                        f"display-message) cat {self.tmp / 'story'};; capture-pane) cat {self.tmp / 'screen'};;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        self.env.update(CLAUDE_PID=str(self.pid), TMUX_PANE="%7", XDG_CONFIG_HOME=str(self.tmp),
                        FLOWKIT_RETRY_MINUTE="0.05")

    def api_error(self, error, details=""):
        return self.handoff("api-error", stdin=json.dumps({
            "session_id": self.SID, "hook_event_name": "StopFailure", "error": error, "error_details": details,
            "transcript_path": str(self.transcript)}))

    def record(self):
        path = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def typed(self, wait=3.0):
        """What the waiter typed into %7 within `wait` seconds, once its lock is gone."""
        deadline = time.time() + wait
        while time.time() < deadline:
            text = self.calls.read_text() if self.calls.exists() else ""
            if "send-keys" in text and not list((self.tmp / "claude" / "flowkit" / "retry").glob("*.lock")):
                return text
            time.sleep(0.05)
        return self.calls.read_text() if self.calls.exists() else ""

    def test_retry_record_lifecycle_and_log(self):
        self.retry_setup(autoretry="off")
        self.api_error("server_error", "500  Internal\nerror")
        rec = self.record()
        self.assertEqual((rec["kind"], rec["attempts"], rec["name"], rec["pid"]), ("server_error", 0, "s4", self.pid))
        first = rec["first"]
        self.api_error("overloaded")
        rec = self.record()
        self.assertEqual((rec["kind"], rec["first"]), ("overloaded", first), "a repeat error keeps the first time")
        log = (self.tmp / "claude" / "flowkit" / "retries.log").read_text().splitlines()
        self.assertRegex(log[0], r"^> retry s4 · \d{4}-\d\d-\d\d \d\d:\d\d · server_error · 500 Internal error$")
        self.assertTrue(log[1].endswith("· overloaded"))
        self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID, "hook_event_name": "Stop"}))
        self.assertIsNone(self.record())
        self.assertFalse(self.calls.exists(), "autoretry=off types nothing")

    def test_retry_line_goes_to_the_story_file(self):
        self.retry_setup(autoretry="off", story="my-story\n")
        story = self.tmp / "claude" / "stories" / "my-story.md"
        story.parent.mkdir()
        story.write_text("# my-story\n")
        self.api_error("authentication_failed", "invalid x-api-key")
        self.assertIn("· authentication_failed · invalid x-api-key", story.read_text().splitlines()[-1])
        self.assertFalse((self.tmp / "claude" / "flowkit" / "retries.log").exists())

    def test_retry_continues_server_errors_while_away(self):
        for error in ("server_error", "overloaded"):
            self.retry_setup()
            self.api_error(error)
            self.assertIn(f"tmux send-keys -t %7 -l -- Your last turn ended on an API error ({error}) at ", self.typed())
            self.assertIn("Carry on from where you were. ; run-shell sleep 0.5 ; send-keys -t %7 Enter", self.typed())
            self.assertEqual(self.record()["attempts"], 1)
            self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))

    def test_retry_max_output_tokens_once_in_smaller_pieces(self):
        self.retry_setup()
        self.api_error("max_output_tokens")
        self.assertIn("in smaller pieces", self.typed())
        self.calls.unlink()
        self.api_error("max_output_tokens")
        self.assertEqual(self.typed(0.5), "", "one continue per record")

    def test_retry_leaves_the_rest_alone(self):
        for kw, error in ((dict(), "invalid_request"), (dict(), "unknown"), (dict(away=False), "server_error"),
                          (dict(away=False), "authentication_failed"), (dict(autoretry="off"), "server_error"),
                          (dict(autoretry="off"), "authentication_failed")):
            self.retry_setup(**kw)
            self.api_error(error)
            self.assertIs(self.record()["resume"], False, f"said at once: {kw} {error}")
            self.assertEqual(self.typed(0.5), "", f"{kw} {error}")
            self.flag.unlink(missing_ok=True)

    def test_retry_gives_a_login_stop_one_continue_and_a_second_one_none_until_a_turn_ended_cleanly(self):
        """Decision 226. The session keeps a Monitor, as the coordinators it happened to: its turn is over, its record
        says `shell`."""
        login = "authentication_failed"
        self.retry_setup(status="shell")
        self.env["FLOWKIT_RETRY_MINUTE"] = "0.4"
        self.api_error(login, "Login reached its time limit")
        self.assertIs(self.record()["resume"], True)
        self.assertIn(f"Your last turn ended on an API error ({login}) at ", self.typed())
        rec = self.record()
        self.assertEqual((rec["state"], rec["handled"], rec["attempts"]), ("continued", rec["at"], 1))
        self.assertGreaterEqual(rec["continued_at"] - rec["at"], 0.8, "two minutes after the stop")
        for error in (login, "invalid_request", login):  # another error between two login stops gives no second try
            self.calls.unlink(missing_ok=True)
            self.api_error(error)
            again = self.record()
            self.assertEqual((again["resume"], again.get("state"), again["continued_at"], again["attempts"]),
                             (False, None, rec["continued_at"], 1), f"{error}: it waits, and says when flowkit tried")
            self.assertEqual(self.typed(1.2), "", error)
        self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))
        self.api_error(login)
        self.assertIs(self.record()["resume"], True, "a turn ended cleanly: the next login stop is a first one")

    def test_retry_a_login_stop_that_comes_while_its_continue_is_typed_is_the_second(self):
        """A login that is out fails the moment the line is read, before the one who typed it has written so."""
        self.retry_setup(autoretry="off")
        self.api_error("authentication_failed")
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            first = self.record()["at"]
            self.assertTrue(handoff.limit_take(self.SID, first))
            (self.tmp / "flowkit" / "handoff.conf").write_text("autoretry=on\n")
            self.api_error("authentication_failed")
            rec = handoff.retry_update(self.SID, lambda r: handoff.continued(r, first))
            self.assertEqual((rec["resume"], rec.get("state"), rec["attempts"], rec["at"] > first), (False, None, 1, True))
        self.assertEqual(self.typed(0.5), "")

    def test_retry_types_a_login_stop_s_continue_over_nothing_and_looks_again(self):
        for kw in (dict(screen=self.box("❯ ", "  ❯ 1. Yes\n    2. No\n  Enter to confirm · Esc to cancel\n")),
                   dict(screen="│ > half a thought\n"), dict(in_mode="1"), dict(status="busy"), dict(screen="no box\n")):
            self.retry_setup(**kw)
            self.api_error("authentication_failed")
            self.assertEqual(self.typed(0.8), "", kw)
            lock, = (self.tmp / "claude" / "flowkit" / "retry").glob(f"{self.SID}-{self.pid}.lock")
            os.kill(int(lock.read_text()), 0)  # its waiter lives and looks again after 30 minutes
        (self.tmp / "screen").write_text("│ > \n")
        self.assertIn("(authentication_failed)", self.typed(4))

    def test_retry_the_record_says_while_its_waiter_waits_whether_it_would_type(self):
        self.retry_setup()
        self.env["FLOWKIT_RETRY_MINUTE"] = "60"
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            now = time.time()
            handoff.retry_update(self.SID, lambda _: {"first": now, "attempts": 0, "session": self.SID, "kind": "server_error", "at": now,
                                                      "pid": self.pid, "name": "s4", "transcript": str(self.transcript), "resume": True})
            said = []

            def nap(_):
                said.append(self.record()["resume"])
                if len(said) == 2:
                    self.flag.unlink()  # the user is back at the computer, and it is no coordinator's
                elif len(said) == 4:
                    self.flag.write_text(time.strftime("%Y-%m-%d %H:%M") + "\n")
                elif len(said) == 6:
                    handoff.retry_set(self.SID, kind="invalid_request", at=now + 1)  # another stop, of a kind never continued
                elif len(said) == 9:
                    (handoff.RETRY / f"{self.SID}.json").unlink()
            with mock.patch.object(handoff.time, "sleep", side_effect=nap):
                handoff.retry_wait(self.SID)
        self.assertEqual(said, [True, True, False, False, True, True, True, False, False])

    def test_retry_awake_counts_like_away(self):
        self.retry_setup(away=False)
        (self.tmp / "claude" / "awake").write_text("2026-10-20 01:00\n")
        self.api_error("server_error")
        self.assertIn("send-keys", self.typed())

    def test_retry_continues_a_coordinator_while_the_user_is_at_the_computer_too(self):
        """Decision 192: at the computer (no away or awake flag) the waiter continues a coordinator, known by the role
        flowkit noted for it, else by its name or a coordination board, and still no other session, which it continues
        while the user is away, as a coordinator; a pane with a draft or in copy mode it leaves alone, and a role taken
        off (`--role -`) is no coordinator's."""
        def setup(name="s4", role=None, away=False, **kw):
            self.flag.unlink(missing_ok=True)
            self.retry_setup(away=away, **kw)
            (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(json.dumps(
                {"sessionId": self.SID, "name": name, "kind": "interactive", "status": "idle"}))
            state = self.tmp / "claude" / "flowkit" / "sessions.json"
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text(json.dumps({"sessions": {} if role is None else {self.SID: {"role": role, "pid": self.pid}}}))

        boards = self.tmp / "claude" / "coordination"
        boards.mkdir(parents=True)
        (boards / "shop.md").write_text("# shop\nCoordinator: lead-7 · 2026-12-15 00:10\n")
        for name, role, away in (("shop-coordinator", None, False), ("s4", "coordinator", False), ("lead-7", None, False),
                                 ("shop-coordinator", None, True), ("s4", None, True)):
            setup(name, role, away)
            self.api_error("server_error")
            self.assertIn("send-keys -t %7 -l -- Your last turn ended on an API error (server_error) at ", self.typed(), (name, away))
            self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))
        for name, role, kw in (("s4", None, {}), ("shop-coordinator", "", {}), ("shop-coordinator", None, dict(screen="│ > half a thought\n")),
                               ("shop-coordinator", None, dict(in_mode="1")), ("shop-coordinator", None, dict(autoretry="off"))):
            setup(name, role, **kw)
            self.api_error("server_error")
            self.assertEqual(self.typed(0.6), "", f"{name} {role} {kw}")
            self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))

    def test_retry_counts_the_away_flag_from_its_write(self):
        self.retry_setup(away=False)
        self.set_flag(time.time() + 240, by="coord-a")
        self.assertIsNone(self.gate(), "not in effect: questions still go through")
        self.api_error("server_error")
        self.assertIn("send-keys", self.typed(), "set five minutes ahead: the night has begun")

    def test_retry_types_nothing_unless_safe(self):
        for kw in (dict(status="busy"), dict(screen="│ > half a thought\n"), dict(in_mode="1"), dict(screen="no box\n"),
                   dict(screen=self.box("❯ ", "  ❯ 1. Yes\n    2. No\n  Enter to confirm · Esc to cancel\n"))):
            self.retry_setup(**kw)
            self.api_error("server_error")
            self.assertEqual(self.typed(0.6), "", kw)
        self.retry_setup()
        self.env["FLOWKIT_RETRY_MINUTE"] = "0.5"  # the first continue is due after 1 s
        self.api_error("server_error")
        time.sleep(0.4)
        with self.transcript.open("a") as f:
            f.write("{}\n")
        self.assertEqual(self.typed(1.5), "", "the transcript moved")

    def test_retry_leaves_a_session_in_no_tmux_pane_to_the_user_at_its_first_try(self):
        """Nothing will ever type there: the record says so (`resume` off, which the board gives as `waits`) and the
        waiter ends, where it looked again every 30 minutes for twelve hours."""
        for error in ("authentication_failed", "server_error"):
            self.retry_setup()
            stub = self.tmp / "bin" / "tmux"
            stub.write_text(stub.read_text().replace(f"'{self.pid} %7", "'999999 %7"))
            self.api_error(error)
            deadline = time.time() + 5
            while time.time() < deadline and (self.record().get("state") != "unreachable"
                                              or list((self.tmp / "claude" / "flowkit" / "retry").glob("*.lock"))):
                time.sleep(0.05)
            rec = self.record()
            self.assertEqual((rec.get("state"), rec["resume"], rec.get("handled"), rec["typing"], rec["attempts"]),
                             ("unreachable", False, None, None, 0), error)
            self.assertEqual(list((self.tmp / "claude" / "flowkit" / "retry").glob("*.lock")), [], f"{error}: its waiter has ended")
            self.assertEqual(self.typed(0.3), "", error)
            log = (self.tmp / "claude" / "flowkit" / "retries.log").read_text().splitlines()
            self.assertRegex(log[-1], r"^> retry s4 · \d{4}-\d\d-\d\d \d\d:\d\d · not continued: it does not run in a tmux pane; "
                                      r"it waits for you$")
            self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))

    def test_retry_one_waiter_per_session_and_pid(self):
        self.retry_setup()
        lock = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}-{self.pid}.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text(str(self.pid))  # held by a live process
        self.api_error("server_error")
        self.assertEqual(self.typed(0.6), "")
        lock.write_text("999999")  # a dead waiter's lock is taken over
        self.api_error("server_error")
        self.assertIn("send-keys", self.typed())

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_retry_types_into_a_real_pane_but_not_in_copy_mode(self):
        """A throwaway tmux server whose pane runs `cat` behind a prompt mark, standing in for the session's process."""
        sock = f"flowkit-retry-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        real("-f", "/dev/null", "new-session", "-d", "-x", "200", "-y", "20", "printf '> '; exec cat")
        cat = int(real("list-panes", "-F", "#{pane_pid}").stdout.split()[0])
        for copy_mode in (True, False):
            self.retry_setup()
            (self.tmp / "bin" / "tmux").unlink()
            (self.tmp / "claude" / "sessions" / f"{cat}.json").write_text(json.dumps(
                {"sessionId": self.SID, "name": "s4", "kind": "interactive", "status": "idle"}))
            self.env.update(CLAUDE_PID=str(cat), FLOWKIT_TMUX_SOCKET=sock, TMUX_PANE="")
            if copy_mode:
                real("copy-mode")
            self.api_error("server_error")
            time.sleep(1.0)
            screen = real("capture-pane", "-p").stdout
            if copy_mode:
                self.assertNotIn("API error", screen)
                real("send-keys", "-X", "cancel")
                self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))
            else:
                self.assertIn("Your last turn ended on an API error (server_error)", screen)

    def test_retry_background_session_is_resumed(self):
        self.retry_setup()
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(json.dumps(
            {"sessionId": self.SID, "name": "bg", "kind": "background", "status": "idle"}))
        self.agents([{"name": "bg", "kind": "background", "id": "b1", "sessionId": self.SID, "status": "idle"}])
        self.api_error("overloaded")
        deadline = time.time() + 3
        while time.time() < deadline and not self.calls.exists():
            time.sleep(0.05)
        time.sleep(0.2)
        self.assertIn(f"--bg --resume {self.SID} Your last turn ended on an API error (overloaded)",
                      self.calls.read_text())

    def iso(self, when):
        return datetime.fromtimestamp(when, timezone.utc).isoformat().replace("+00:00", "Z")

    def line(self, kind, text, later=1, **extra):
        """A transcript line stamped `later` seconds after the limit line."""
        return {"type": kind, "timestamp": self.iso(self.limit_at + later), "message": {"content": text}, **extra}

    def limit_setup(self, reset=None, text="You've hit your weekly limit", model="claude-fable-5-2", after=(),
                    conf="", settings=None, remote=True, **kw):
        """retry_setup with no autoretry and no away flag, and a transcript that ends as a real one does
        on a usage limit: a model's reply, the limit line (with its quota answer when `reset` is given),
        the harness's own unstamped lines, then `after`."""
        self.retry_setup(autoretry="off", away=False, **kw)
        retry = self.tmp / "claude" / "flowkit" / "retry"
        (retry / f"{self.SID}.json").unlink(missing_ok=True)  # the previous case's waiter goes with its record
        deadline = time.time() + 3
        while list(retry.glob("*.lock")) and time.time() < deadline:
            time.sleep(0.02)
        for path in (self.tmp / "claude" / "flowkit" / "retries.log", self.tmp / "claude" / "settings.json",
                     self.tmp / "usage.jsonl", self.tmp / "probes", self.tmp / "holds", self.calls):
            path.unlink(missing_ok=True)
        stub = self.tmp / "bin" / "caffeinate"
        stub.write_text(f"#!/bin/sh\necho \"$@\" >> {self.tmp / 'holds'}\nexec sleep 5\n")
        stub.chmod(0o755)
        (self.tmp / "flowkit" / "handoff.conf").write_text(conf)
        if settings is not None:
            (self.tmp / "claude" / "settings.json").write_text(json.dumps(settings))
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(json.dumps(
            {"sessionId": self.SID, "name": "s4", "kind": "interactive", "status": kw.get("status", "idle"),
             **({"bridgeSessionId": "session_x"} if remote else {})}))
        self.limit_at = time.time()
        limit = {"type": "assistant", "timestamp": self.iso(self.limit_at), "isApiErrorMessage": True,
                 "error": "rate_limit", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": text}]}}
        if reset is not None:
            limit["quotaLimits"] = {"status": "rejected", "resetsAt": reset, "rateLimitType": "seven_day"}
        rows = [{"type": "assistant", "timestamp": self.iso(self.limit_at - 5), "message": {"model": model, "content": "ok"}},
                limit, {"type": "custom-title", "customTitle": "s4"}, {"type": "mode", "mode": "normal"}, *after]
        self.transcript.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def log(self):
        path = self.tmp / "claude" / "flowkit" / "retries.log"
        return path.read_text().splitlines() if path.exists() else []

    def sent(self, wait=3.0):
        """What a limit waiter typed into %7 within `wait` seconds; it lives on, so its lock stays."""
        deadline = time.time() + wait
        while time.time() < deadline:
            text = self.calls.read_text() if self.calls.exists() else ""
            if "Enter" in text:
                return text
            time.sleep(0.02)
        return self.calls.read_text() if self.calls.exists() else ""

    def rec_when(self, test, wait=4.0):
        deadline = time.time() + wait
        while time.time() < deadline:
            rec = self.record()
            if rec and test(rec):
                return rec
            time.sleep(0.02)
        self.fail(f"the record never got there: {self.record()}")

    def buckets(self, week=(49, 7200), five_hour=(9, 3600), **models):
        """A usage answer: (percent, seconds until the reset) for the week, the 5 hours and each model's
        bucket by display name. Returns the second the resets are counted from."""
        base = int(time.time())
        stamp = lambda secs: datetime.fromtimestamp(base + secs, timezone.utc).isoformat()
        limits = [{"kind": "session", "percent": five_hour[0], "resets_at": stamp(five_hour[1]), "scope": None},
                  {"kind": "weekly_all", "percent": week[0], "resets_at": stamp(week[1]), "scope": None}]
        limits += [{"kind": "weekly_scoped", "percent": pct, "resets_at": stamp(secs),
                    "scope": {"model": {"id": None, "display_name": name}, "surface": None}}
                   for name, (pct, secs) in models.items()]
        answer = {"type": "control_response", "response": {
            "subtype": "success", "request_id": "flowkit-usage", "response": {"rate_limits": {"limits": limits}}}}
        (self.tmp / "usage.jsonl").write_text(json.dumps(answer) + "\n")
        return base

    def test_limit_resumes_present_or_away_without_a_conf(self):
        reset = time.time() + 3.0  # its waiter is up well before the last "30 minutes" (1.5 s) begin
        self.limit_setup(reset=reset)
        self.api_error("rate_limit")
        typed = self.sent(6.0)
        self.assertIn("tmux send-keys -t %7 -l -- Your last turn stopped on the usage limit at ", typed)
        self.assertIn("; it has reset. Carry on from where you were. ; run-shell sleep 0.5 ; send-keys -t %7 Enter", typed)
        rec = self.rec_when(lambda r: r.get("state") == "continued")
        self.assertEqual((rec["continues"], rec["continued_for"], rec["reset"], rec["handled"]), (1, reset, reset, rec["at"]))
        self.assertGreaterEqual(rec["continued_at"], reset + 3 * 0.05, "three minutes after the reset")
        self.assertEqual((rec["status"], rec["screen"], rec["rest"]),
                         ("idle", ["│ > "], {"status": "idle", "screen": ["│ > "]}), "what it looked like, kept")
        self.assertEqual(self.probes(), 0, "the limit line names its reset: no usage call")
        self.assertEqual((self.tmp / "holds").read_text(), f"-i -w {self.pid}\n", "kept awake for the last 30 minutes")
        log = self.log()
        self.assertRegex(log[0], r"^> retry s4 · \d{4}-\d\d-\d\d \d\d:\d\d · rate_limit$")
        self.assertRegex(log[1], r"^> limit s4 · \d{4}-\d\d-\d\d \d\d:\d\d · continues at \d{4}-\d\d-\d\d \d\d:\d\d, "
                                 r"once the limit has reset: the computer must be awake then$")
        self.assertEqual(len(log), 2)

    def test_limit_resume_off_by_the_settings_or_the_conf(self):
        for kw in (dict(settings={"autoContinueAtUsageLimit": False}), dict(conf="limitresume=off\n")):
            self.limit_setup(reset=time.time() + 0.2, **kw)
            self.api_error("rate_limit")
            self.assertEqual(self.sent(0.8), "", kw)
            rec = self.record()
            self.assertEqual((rec["kind"], rec["resume"], "due" in rec), ("rate_limit", False, False), kw)
        self.limit_setup(reset=time.time() + 2.5)
        self.api_error("rate_limit")
        self.rec_when(lambda r: r.get("due"))
        (self.tmp / "flowkit" / "handoff.conf").write_text("limitresume=off\n")
        self.assertEqual(self.sent(3.2), "", "turned off while its waiter waits")
        self.assertFalse(self.record()["resume"])

    def test_limit_without_remote_control_is_claude_codes_own_within_a_day(self):
        on = {"autoContinueAtUsageLimit": True}
        self.limit_setup(reset=time.time() + 0.2, remote=False, settings=on)
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("handled"))
        self.assertEqual((rec["state"], rec["remote"], self.sent(0.6)), ("native", False, ""))
        far = time.time() + 25 * 3600
        self.limit_setup(reset=far, remote=False, settings=on)
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual(rec["state"], "waiting", "a reset more than 24 hours away is not")
        self.assertAlmostEqual(rec["due"], far + 3 * 0.05)
        self.limit_setup(reset=time.time() + 0.2, remote=False)
        self.api_error("rate_limit")
        self.assertIn("usage limit", self.sent(), "nor any reset while the settings do not turn its wait on")

    def test_limit_due_from_a_live_reading_per_bucket_and_model(self):
        capped = dict(week=(100, 7200), five_hour=(100, 3600), Fable=(100, 10800), Opus=(100, 18000))
        for model, kw, secs in (("claude-fable-5-2", capped, 10800),  # its own bucket, not the other model's
                                ("claude-haiku-5-5", capped, 18000),  # no bucket by its name: every capped one
                                ("claude-fable-5-2", dict(week=(100, 7200), Fable=(37, 10800)), 7200),
                                ("claude-fable-5-2", dict(week=(99, 7200), five_hour=(100, 3600)), 3600)):
            self.limit_setup(model=model)
            base = self.buckets(**kw)
            self.api_error("rate_limit")
            rec = self.rec_when(lambda r: r.get("due"))
            self.assertEqual((rec["reset"], self.probes()), (base + secs, 1), (model, kw))
            self.assertAlmostEqual(rec["due"], base + secs + 3 * 0.05)
        time.sleep(0.3)
        self.assertFalse((self.tmp / "holds").exists(), "hours before the reset the computer is not held awake")

    def test_limit_refuses_a_cached_an_old_and_a_passed_reading(self):
        self.limit_setup()
        self.buckets(week=(100, 7200))
        self.assertEqual(self.handoff("usage").returncode, 0)  # the 10-minute cache now holds that answer
        base = self.buckets(week=(100, 9000))
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual((rec["reset"], self.probes()), (base + 9000, 2), "asked again, the cache not read")
        self.limit_setup()
        weeks = self.tmp / "claude" / "usage-stats"
        weeks.mkdir(exist_ok=True)
        (weeks / "week-1.json").write_text(json.dumps({"seven_day_pct": 100, "resets_at": int(time.time()) + 7200}))
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual((rec["reset"], self.probes()), (None, 1), "old figures name no reset")
        self.assertIn("usage limit", self.sent(), "so it is tried like an API error: after 2 minutes")
        self.limit_setup()
        self.buckets(week=(100, -60))
        self.api_error("rate_limit")
        self.assertIsNone(self.rec_when(lambda r: r.get("due"))["reset"], "a reset that has passed")

    def test_limit_reads_the_reset_from_the_message(self):
        self.limit_setup(text="You've hit your weekly limit · resets 2am (Europe/Berlin)")
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        at = datetime.fromtimestamp(self.limit_at, ZoneInfo("Europe/Berlin"))
        two = at.replace(hour=2, minute=0, second=0, microsecond=0)
        self.assertEqual(rec["reset"], (two if two > at else two + timedelta(days=1)).timestamp())
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        berlin, new_york = ZoneInfo("Europe/Berlin"), ZoneInfo("America/New_York")
        base = datetime(2026, 11, 17, 23, 54, tzinfo=berlin)
        for text, want in (("resets 2am (Europe/Berlin)", datetime(2026, 11, 18, 2, 0, tzinfo=berlin)),
                           ("resets 11:30pm (Europe/Berlin)", datetime(2026, 11, 18, 23, 30, tzinfo=berlin)),
                           ("resets 12am (Europe/Berlin)", datetime(2026, 11, 18, 0, 0, tzinfo=berlin)),
                           ("resets 14:00 (Europe/Berlin)", datetime(2026, 11, 18, 14, 0, tzinfo=berlin)),
                           ("resets Nov 25, 2am (Europe/Berlin)", datetime(2026, 11, 25, 2, 0, tzinfo=berlin)),
                           ("resets Nov 25 at 2:30pm (America/New_York)", datetime(2026, 11, 25, 14, 30, tzinfo=new_york)),
                           ("resets Jan 3, 9am (Europe/Berlin)", datetime(2027, 1, 3, 9, 0, tzinfo=berlin)),
                           ("resets soon", None), ("resets 2", None), ("resets Foo 3, 9am", None), ("try again later", None)):
            self.assertEqual(handoff.spoken_reset(f"You've hit your limit · {text}", base.timestamp()),
                             want and want.timestamp(), text)
        local = handoff.spoken_reset("resets 2am (No/Such_Zone)", base.timestamp())
        self.assertEqual(datetime.fromtimestamp(local).strftime("%H:%M"), "02:00", "an unknown zone: the computer's")

    def test_limit_a_prompt_or_a_reply_cancels_metadata_and_commands_do_not(self):
        self.limit_at = time.time()
        command = [{"type": "file-history-snapshot"},
                   self.line("user", "<local-command-caveat>The command below was run directly</local-command-caveat>", isMeta=True),
                   self.line("user", "<command-name>/usage</command-name>"),
                   self.line("system", "", subtype="local_command"),
                   self.line("user", "<local-command-stdout>Week 100% used</local-command-stdout>"),
                   {"type": "bridge-session", "bridgeSessionId": "session_x"}]
        self.limit_setup(reset=time.time() + 0.2, after=command)
        self.api_error("rate_limit")
        self.assertIn("usage limit", self.sent(), "the harness's lines and a /usage are no turn")
        for row in (("user", "do the other thing first"), ("assistant", "On it.")):
            self.limit_setup(reset=time.time() + 0.2)
            with self.transcript.open("a") as f:
                f.write(json.dumps(self.line(*row)) + "\n")
            self.api_error("rate_limit")
            rec = self.rec_when(lambda r: r.get("handled"))
            self.assertEqual((rec["state"], self.sent(0.5)), ("moved", ""), row)

    def test_limit_types_only_into_a_free_prompt_box(self):
        menu = "│ > \n  1. Stop and wait for the limit to reset\n  2. Switch to extra usage\n  Enter to confirm · Esc to cancel\n"
        self.limit_setup(reset=time.time() + 0.2, screen=menu)
        self.api_error("rate_limit")
        self.rec_when(lambda r: r.get("state") == "dialog")
        time.sleep(1.8)  # the next slot, 30 minutes on, finds it still open
        self.assertEqual(self.sent(0.1), "")
        said = [l for l in self.log() if "not continued" in l]
        self.assertEqual(len(said), 1, said)
        self.assertRegex(said[0], r"^> limit s4 · .* · not continued: a dialog is open below its prompt box; looked at "
                                  r"again every 30 minutes$")
        quoted = ("  ❯ 1. Yes\n  Enter to confirm · Esc to cancel\n\n────\n❯ \n────\n"
                  "  main   Model high\n  ⏵⏵ auto mode on (shift+tab to cycle)\n")
        self.limit_setup(reset=time.time() + 0.2, screen=quoted)
        self.api_error("rate_limit")
        self.assertIn("usage limit", self.sent(), "a dialog quoted above the prompt box is none")
        self.limit_setup(reset=time.time() + 0.2, screen=self.box("\x1b[39m❯\xa0\x1b[2mdo the next slice\x1b[0m"))
        self.api_error("rate_limit")
        self.assertIn("usage limit", self.sent(), "a prompt suggestion is no draft")
        for kw, state in ((dict(screen="│ > half a thought\n"), "draft"), (dict(screen=self.box("\x1b[39m❯\xa05")), "draft"),
                          (dict(screen="  1. Yes\n  2. No\n"), "no prompt box"),
                          (dict(in_mode="1"), "copy mode"), (dict(status="busy"), "not idle")):
            self.limit_setup(reset=time.time() + 0.2, **kw)
            self.api_error("rate_limit")
            rec = self.rec_when(lambda r: r.get("state") == state)
            self.assertEqual((self.sent(0.3), rec.get("handled")), ("", None), f"{kw}: the next slot")
        self.limit_setup(reset=time.time() + 0.2)
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(stub.read_text().replace(f"'{self.pid} %7", "'999999 %7"))
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("handled"))
        self.assertEqual((rec["state"], self.sent(0.3)), ("unreachable", ""))
        self.assertIn("· not continued: it does not run in a tmux pane; it waits for you", self.log()[-1])

    # a prompt box as Claude Code 2.1.330 draws it and tmux 3.7 captures it with `-e`: a rule, the
    # prompt line, a rule, two status rows (their dim parts are no draft either)
    RULE = "\x1b[38;5;244m" + "─" * 60
    STATUS = ("\x1b[39m  \x1b[2m\x1b[38;5;246mmain\x1b[0m\x1b[38;5;246m   \x1b[36m▰▰▱▱▱▱▱▱▱▱ 18%\x1b[2m\x1b[38;5;246m · 179k/1.0M"
              "\x1b[0m\x1b[38;5;246m   \x1b[2mOpus 5.5 xhigh\x1b[0m\n  \x1b[38;5;220m⏵⏵ auto mode on\x1b[38;5;246m · ↓ to manage\x1b[39m\n")

    def box(self, line, below=""):
        return f"{self.RULE}\n{line}\n{self.RULE}\n{below}{self.STATUS}"

    def test_a_prompt_suggestion_is_no_draft(self):
        """Claude Code draws its prompt suggestion dim in an empty box; a plain capture shows it as typed."""
        captured = [  # the prompt line as captured from a live pane, why the box takes no line, what it is
            ("\x1b[39m❯\xa0\x1b[2mship it\x1b[0m", "", "a suggestion only"),
            ("\x1b[39m❯\xa0\x1b[2mTry \"fix lint errors\"\x1b[0m", "", "a new session's hint"),
            ("\x1b[39m❯\xa05", "draft", "a draft"),
            ("\x1b[39m❯\xa0[Pasted text #1 +6 lines]", "draft", "pasted text"),
            ("\x1b[39m❯\xa0\x1b[38;5;153m/model\x1b[39m  \x1b[38;5;246m[model]\x1b[39m", "draft", "a command and its hint"),
            ("\x1b[39m❯\xa0", "", "an empty box"),
            ("\x1b[38;5;246m❯\xa0\x1b[39m", "", "an empty box, its mark grey"),
            # built by hand from here on
            ("\x1b[39m❯\xa0typed \x1b[2mand dim\x1b[0m", "draft", "typed text, dim text after it"),
            ("\x1b[39m❯\xa0\x1b[38;5;2mgreen\x1b[39m", "draft", "2 as a colour of 256 is not dim"),
            ("\x1b[39m❯\xa0\x1b[38;2;2;2;2mnearly black\x1b[39m", "draft", "nor as a part of an RGB colour"),
            ("\x1b[39m❯\xa0\x1b[1;2mbold and dim\x1b[m", "", "dim among other attributes"),
            ("\x1b[39m❯\xa0\x1b[2;3mdim\x1b[22m typed\x1b[0m", "draft", "22 ends dim"),
            ("\x1b[39m❯\xa0\x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\", "draft", "a link is text"),
        ]
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            calls = []

            def see(screen):
                def tmux(*args):
                    calls.append(args)
                    return subprocess.CompletedProcess(args, 0, screen, "")
                return mock.patch.object(handoff.backend, "tmux", tmux)

            for line, why, what in captured:
                with see(self.box(line)):
                    self.assertEqual((handoff.parked("%7"), handoff.draft("%7")), (why, bool(why)), what)
            self.assertEqual(set(calls), {("capture-pane", "-p", "-e", "-t", "%7")})
            hint = "  \x1b[2mEnter to confirm · Esc to cancel\x1b[0m\n"
            with see(self.box("\x1b[39m❯\xa0", below=hint)):
                self.assertEqual(handoff.parked("%7"), "dialog", "a dialog's dim hint is still read")
            # tmux writes an attribute where it changes and carries it over the end of a row
            with see("\x1b[2m" + "─" * 20 + "\n\x1b[0m❯\xa0typed under a dim rule\n"):
                self.assertEqual(handoff.parked("%7"), "draft")
            with see("\x1b[2m" + "─" * 20 + "\n\x1b[0m❯\xa0\x1b[2msuggested\n" + "─" * 20 + "\n"):
                self.assertEqual(handoff.parked("%7"), "")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_a_real_pane_tells_a_suggestion_from_a_draft(self):
        """A throwaway tmux server: each pane draws a prompt box under a dim rule as wide as the pane,
        so the rule's last cell is dim and the prompt row has to say that its own is not."""
        sock = f"flowkit-box-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        rule = "\\033[2m" + "─" * 20 + "\\033[0m"
        boxes = {"a suggestion": ("\\033[2msuggested\\033[0m", ""), "a draft": ("typed", "draft"), "an empty box": ("", "")}
        for i, (line, _) in enumerate(boxes.values()):
            draw = f"printf '{rule}❯\\302\\240{line}\\n{rule}'; exec sleep 60"
            real(*(["-f", "/dev/null", "new-session", "-d", "-x", "20", "-y", "6"] if i == 0 else ["new-window", "-d"]), draw)
        with mock.patch.dict(os.environ, {**self.env, "FLOWKIT_TMUX_SOCKET": sock}, clear=True):
            (self.tmp / "bin" / "tmux").unlink()
            handoff = self.module()
            panes = real("list-panes", "-s", "-F", "#{pane_id}").stdout.split()
            self.assertEqual(len(panes), 3)
            deadline = time.time() + 5
            while time.time() < deadline and not all("❯" in real("capture-pane", "-p", "-t", p).stdout for p in panes):
                time.sleep(0.05)
            for pane, (what, (_, why)) in zip(panes, boxes.items()):
                self.assertEqual((handoff.parked(pane), handoff.draft(pane)), (why, bool(why)), what)

    def test_limit_with_no_reset_known_is_tried_like_an_api_error_three_times(self):
        self.limit_setup(text="API Error: 429 rate_limit_error")
        for n in (1, 2, 3):
            self.api_error("rate_limit")
            self.assertIn("usage limit", self.sent())
            rec = self.rec_when(lambda r: r.get("continues") == n)
            self.assertEqual((rec["reset"], rec["state"]), (None, "continued"))
            self.calls.unlink()
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("state") == "gave-up")
        self.assertEqual((rec["handled"], self.sent(0.8)), (rec["at"], ""))
        self.assertEqual([l.split(" · ", 2)[2] for l in self.log()],
                         ["rate_limit", "not continued: 3 continues ended on the limit again; it waits for you"])

    def test_limit_one_waiter_and_one_continue_however_many_are_started(self):
        self.limit_setup(reset=time.time() + 0.8)
        self.api_error("rate_limit")
        extra = [subprocess.Popen(["python3", str(HANDOFF), "retry-wait", self.SID], env=self.env) for _ in range(2)]
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in extra])
        self.assertIn("usage limit", self.sent())
        self.rec_when(lambda r: r.get("state") == "continued")
        lock = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.lock"
        os.kill(int(lock.read_text()), signal.SIGKILL)  # the waiter dies; its lock file stays, unlocked
        extra.append(subprocess.Popen(["python3", str(HANDOFF), "retry-wait", self.SID], env=self.env))
        time.sleep(1.0)
        self.assertEqual(self.calls.read_text().count("-l -- Your last turn"), 1, "a continue is typed once")
        self.assertTrue(lock.exists(), "the new waiter stays beside the record")
        self.api_error("rate_limit")  # woken while limited: the stop is noted, without another line
        self.assertEqual(len([l for l in self.log() if l.startswith("> retry")]), 1)

    def test_session_tag_files_a_running_session_under_a_workspace(self):
        self.retry_setup(story="st", screen="│ > \n")
        listed = self.tmp / "flowkit" / "workspaces.conf"
        listed.write_text("[studio]\n")
        state = self.tmp / "claude" / "flowkit" / "sessions.json"
        self.assertEqual(self.said("tag", "s4", "--workspace", "studio", "--role", "coordinator"),
                         (0, "workspace: studio\nrole: coordinator"))
        entry = json.loads(state.read_text())["sessions"][self.SID]
        self.assertEqual((entry["workspace"], entry["role"], entry["pid"]), ("studio", "coordinator", self.pid))
        ended = subprocess.Popen(["true"])
        ended.wait()
        doc = json.loads(state.read_text())
        doc["sessions"]["ended"] = {"pid": ended.pid, "at": 1, "workspace": "studio", "role": "coordinator"}
        state.write_text(json.dumps(doc))
        self.assertEqual(self.said("tag", "s4", "--workspace", "studio", "--role", "coordinator")[0], 0)
        self.assertEqual(json.loads(state.read_text())["sessions"]["ended"]["role"], "coordinator",
                         "tagged as what it is already, it takes nothing")
        self.said("tag", "s4", "--role", "-")
        self.assertEqual(self.said("tag", "s4", "--role", "coordinator")[0], 0)
        self.assertEqual(json.loads(state.read_text())["sessions"]["ended"]["role"], "",
                         "a workspace has one coordinator: one that ended is one no more, and comes back as none")
        where = json.loads(self.reach("locate", "s4", "--json").stdout)
        self.assertEqual((where["workspace"], where["role"]), ("studio", "coordinator"))
        self.assertIn("workspace: studio\nrole: coordinator", self.reach("locate", "s4").stdout)
        self.assertEqual(self.said("tag", self.SID, "--role", "-"), (0, "workspace: studio\nrole: -"))
        self.assertEqual(json.loads(state.read_text())["sessions"][self.SID]["role"], "", "kept, so that it stays away")
        self.assertEqual(self.said("tag", str(self.pid), "--role", "-"), (0, "workspace: studio\nrole: -"), "none to take away")
        self.assertEqual(self.said("tag", "s4", "--workspace", "default"), (0, "workspace: default\nrole: -"))
        self.assertEqual(self.said("tag", "s4", "--workspace", "nope"), (5, f"no workspace named nope in {listed}"))
        self.assertEqual(json.loads(state.read_text())["sessions"][self.SID]["workspace"], "default", "a refusal changes nothing")
        self.assertEqual(self.said("tag", "nobody", "--workspace", "studio"), (3, "flowkit-session: no session answers to 'nobody'"))
        for wrong in (["tag", "s4"], ["tag", "s4", "--role", "a b"], ["tag", "s4", "--workspace", "x y"], ["tag", "--workspace", "studio"],
                      ["tag", "--place", "%7", "--workspace", "studio"], ["tag", "s4", "--workspace"]):
            out = self.reach(*wrong)
            self.assertEqual((out.returncode, out.stdout, out.stderr.split()[0:2]), (2, "", ["flowkit-session", "tag"]), wrong)
        # what the session spawns from then on goes to its workspace
        self.assertEqual(self.said("tag", "s4", "--workspace", "studio")[0], 0)
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(self.module().backend.spawner(), "studio")

    def reach(self, *args, stdin=None, **env):
        return subprocess.run([str(SESSION_BIN), *args], capture_output=True, text=True, input=stdin, env={**self.env, **env})

    def said(self, *args, **env):
        out = self.reach(*args, **env)
        return out.returncode, out.stdout.strip() or out.stderr.strip()

    def test_session_commands_in_a_tmux_pane(self):
        self.retry_setup(story="st", screen="earlier\n│ > \n\n")
        seen = {"session": self.SID, "name": "s4", "pid": self.pid, "kind": "interactive", "status": "idle", "cwd": None,
                "backend": "tmux", "place": "%7", "place_pid": None, "copy": False, "story": "st", "workspace": "default",
                "role": None, "rc": None}
        for word in ("s4", self.SID, str(self.pid)):  # by name, by session id, by process
            out = self.reach("locate", word, "--json")
            self.assertEqual((out.returncode, json.loads(out.stdout)), (0, seen), word)
        self.assertEqual(self.said("locate", "s4"), (0, "\n".join(
            f"{k}: {'no' if k == 'copy' else '-' if v is None else v}" for k, v in seen.items())))
        stub = self.tmp / "bin" / "tmux"  # the list of every pane, as places() asks for it: the pane's shell is 4242
        whole = "<|fk|>".join(["4242", "%%7", "main", "@1", "1", "st", "0", "2.1.330", "st", "st", "", "", "", "", "s4"])
        stub.write_text(stub.read_text().replace(
            "case \"$1\" in", f"case \"$*\" in *pane_current_command*) printf '{whole}\\n'; exit;; esac\ncase \"$1\" in", 1))
        self.assertEqual(json.loads(self.reach("locate", "s4", "--json").stdout), {**seen, "place_pid": 4242})
        file = self.tmp / "claude" / "sessions" / f"{self.pid}.json"  # its Remote Control link, as Claude Code keeps it
        file.write_text(json.dumps({**json.loads(file.read_text()), "bridgeSessionId": "session_01AbCdEf"}))
        linked = self.reach("locate", "s4", "--json")
        self.assertEqual(json.loads(linked.stdout), {**seen, "place_pid": 4242, "rc": "https://claude.ai/code/session_01AbCdEf"})
        self.assertEqual(self.said("locate", "s4")[1].splitlines()[-1], "rc: https://claude.ai/code/session_01AbCdEf")
        self.assertEqual(self.said("read", "s4"), (0, "earlier\n│ >"))
        self.assertEqual(self.said("read", "s4", "--rows", "1"), (0, "│ >"))
        self.assertEqual(self.said("read", "s4", "--box"), (0, "free"))
        self.assertEqual(self.said("type", "s4", "carry on"), (0, "%7"))
        self.assertEqual(self.calls.read_text(), "tmux send-keys -t %7 -l -- carry on ; run-shell sleep 0.5 ; send-keys -t %7 Enter\n")
        self.calls.unlink()
        self.assertEqual(self.said("type", "s4", "--how", "over", "--", "--dashes"), (0, "%7"))
        self.assertIn("send-keys -t %7 C-u ; send-keys -t %7 -l -- --dashes ;", self.calls.read_text())
        self.calls.unlink()
        self.assertEqual(self.said("type", "s4", "first\nsecond\nthird"), (0, "%7"), "several lines: one paste")
        self.assertRegex(self.calls.read_text(), r"^tmux load-buffer -b (flowkit-\d+) - ; paste-buffer -d -p -b \1 -t %7 ; "
                                                 r"run-shell sleep 0\.5 ; send-keys -t %7 Enter\n$")
        self.calls.unlink()
        self.assertEqual(self.said("key", "s4", "down", "2", "enter"), (0, "%7"))
        self.assertEqual(self.said("key", "--place", "%9", "escape"), (0, "%9"), "a place, no session in it: a start-up prompt")
        self.assertEqual(self.calls.read_text(), "tmux send-keys -t %7 Down ; run-shell sleep 0.5 ; send-keys -t %7 2 ; "
                                                 "run-shell sleep 0.5 ; send-keys -t %7 Enter\ntmux send-keys -t %9 Escape\n")
        self.calls.unlink()
        self.assertEqual((self.said("key", "s4", "--hex", "1b5b41"), self.said("key", "--place", "%9", "--hex", "C3A9")), ((0, "%7"), (0, "%9")))
        self.assertEqual(self.calls.read_text(), "tmux send-keys -t %7 -H 1b 5b 41\ntmux send-keys -t %9 -H c3 a9\n",
                         "a key by its bytes: one send-keys, no pause")
        self.calls.unlink()
        out = self.reach("key", "s4", "enter", "y", "F5")
        self.assertEqual((out.returncode, out.stdout), (6, ""), "a key it does not know: an exit code of its own")
        self.assertTrue(out.stderr.startswith("flowkit-session: no key named 'y', 'F5' (the keys: enter escape tab space backspace "
                                              "up down left right 0 1 2 3 4 5 6 7 8 9)"), out.stderr)
        self.assertEqual(self.said("key", "nobody", "F5")[0], 6, "said whoever it was for")
        self.assertEqual(self.said("key", "nobody", "enter"), (3, "flowkit-session: no session answers to 'nobody'"))
        self.assertEqual(self.said("pick", "s4"), (0, "%7"))
        self.assertEqual(self.said("pick", "--place", "%9"), (0, "%9"))
        self.assertEqual(self.calls.read_text(), "tmux switch-client -t %7\ntmux switch-client -t %9\n", "no key was pressed")
        self.calls.unlink()
        self.assertEqual(self.said("type", "--place", "%9", "--how", "line", "cd /x && ls"), (0, "%9"), "a place, no session in it")
        self.assertIn("send-keys -t %9 -l -- cd /x && ls ;", self.calls.read_text())
        self.assertEqual(self.said("read", "--place", "%9", "--box"), (0, "free"))
        self.calls.unlink()
        for kw, why in ((dict(screen="│ > half a thought\n"), "draft"), (dict(screen="  1. Yes\n  2. No\n"), "no prompt box"),
                        (dict(screen="│ > \n  Enter to confirm · Esc to cancel\n"), "dialog"), (dict(in_mode="1"), "copy mode")):
            self.retry_setup(**kw)
            self.assertEqual((self.said("type", "s4", "carry on"), self.said("read", "s4", "--box")), ((5, why), (5, why)))
            self.assertFalse(self.calls.exists(), f"{why}: nothing is typed")
        self.assertEqual(json.loads(self.reach("locate", "s4", "--json").stdout)["copy"], True)
        self.assertEqual((self.said("key", "s4", "enter"), self.said("key", "--place", "%7", "1")), ((5, "copy mode"),) * 2,
                         "in copy mode a key would move tmux's own cursor")
        self.assertEqual((self.said("key", "s4", "--hex", "0d"), self.said("key", "--place", "%7", "--hex", "0d")), ((5, "copy mode"),) * 2)
        self.assertEqual((self.said("type", "--place", "%7", "carry on"), self.said("read", "--place", "%7", "--box")),
                         ((5, "copy mode"), (5, "copy mode")), "a place given by its id is asked for its copy mode")
        self.assertEqual((self.said("type", "s4", "--how", "line", "one\ntwo"), self.said("type", "--place", "%7", "--how", "over", "one\ntwo")),
                         ((5, "copy mode"),) * 2, "several lines are a paste, which no `--how` sends into copy mode")
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.said("type", "s4", "--how", "line", "typed anyway"), (0, "%7"))
        self.calls.unlink()  # help is the word after the command; further on it is a text like any other
        self.assertEqual((self.said("type", "s4", "--how", "line", "--", "--help"), self.said("type", "s4", "--how", "line", "-h")),
                         ((0, "%7"), (0, "%7")))
        self.assertEqual([line.split(" ; ")[0] for line in self.calls.read_text().splitlines()],
                         ["tmux send-keys -t %7 -l -- --help", "tmux send-keys -t %7 -l -- -h"])
        # no such session, two of one name, one outside tmux, a call that is wrong
        self.assertEqual(self.said("locate", "nobody"), (3, "flowkit-session: no session answers to 'nobody'"))
        (self.tmp / "claude" / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
            {"sessionId": "0a1b2c3d-0000-4000-8000-00000000000d", "name": "s4", "kind": "interactive", "status": "busy"}))
        code, text = self.said("type", "s4", "carry on")
        self.assertEqual((code, text.splitlines()[0]), (3, "flowkit-session: 2 sessions answer to 's4'"))
        self.assertIn(f"  0a1b2c3d-0000-4000-8000-00000000000d  pid {os.getpid()}  s4", text)
        out = self.reach("locate", str(os.getpid()), "--json")
        self.assertEqual((out.returncode, json.loads(out.stdout)["place"], json.loads(out.stdout)["status"]), (4, None, "busy"))
        self.assertEqual(self.said("read", str(os.getpid())), (4, "flowkit-session: s4 runs in no place of tmux"))
        self.assertEqual(self.said("type", str(os.getpid()), "carry on")[0], 4)
        self.assertEqual((self.said("key", str(os.getpid()), "enter"), self.said("pick", str(os.getpid()))),
                         ((4, "flowkit-session: s4 runs in no place of tmux"),) * 2)
        self.assertEqual((self.said("watch", str(os.getpid())), self.said("read", str(os.getpid()), "--above", "3"),
                          self.said("key", str(os.getpid()), "--hex", "0d")), ((4, "flowkit-session: s4 runs in no place of tmux"),) * 3)
        self.assertEqual((self.said("watch", "nobody"), self.said("read", "nobody", "--above", "3")),
                         ((3, "flowkit-session: no session answers to 'nobody'"),) * 2)
        self.calls.unlink()
        for wrong in (["type", "s4"], ["type", "s4", "a", "--how", "hard"], ["read", "s4", "--rows", "x"], ["locate"],
                      ["key", "s4"], ["key", "s4", *["1"] * 9], ["key", "--place", "%7"], ["key", "s4", "enter", "--how", "line"],
                      ["pick"], ["pick", "s4", "extra"], ["pick", "s4", "--client", "x"], ["last"], ["last", "s4", "--place", "%7"],
                      ["turns", "s4"], ["turns", "s4", "--after", "x"], ["turns", "s4", "--after", "-1"], ["turns", "--after", "1"],
                      ["turns", "s4", "--after", "1.5"],
                      ["read", "--place", ""], ["type", "--place", "", "--how", "line", "ls"], ["key", "--place", "", "enter"],
                      ["pick", "--place", ""],  # tmux reads an empty target as its current pane
                      ["watch"], ["watch", "s4", "extra"], ["watch", "--place", ""], ["watch", "s4", "--rows", "3"],
                      ["watch", "--place", "%7", "s4"], ["read", "--place", "", "--above", "3"], ["key", "--place", "", "--hex", "0d"],
                      ["read", "s4", "--above"], ["read", "s4", "--above", "0"], ["read", "s4", "--above", "x"],
                      ["read", "s4", "--above", "10001"], ["read", "s4", "--above", "3", "--rows", "2"],
                      ["read", "s4", "--above", "3", "--box"], ["key", "s4", "--hex"], ["key", "s4", "--hex", ""],
                      ["key", "s4", "--hex", "1b5"], ["key", "s4", "--hex", "zz"], ["key", "s4", "--hex", "0x1b"],
                      ["key", "s4", "--hex", "1b 5b"], ["key", "s4", "--hex", "0d", "enter"], ["key", "s4", "--hex", "41" * 257],
                      ["type", "s4", "a", "--hex", "0d"],
                      ["type", "s4", "--help"], ["read", "s4", "--box", "-h"],
                      ["read", "s4", "--rows", "0"], ["read", "s4", "--rows", "\u00b2"], ["read", "s4", "--rows", "9" * 5000],
                      ["claim", "s4", "--by", "a", "--for", "0"], ["claim", "s4", "--by", "a", "--for", "1441"],
                      ["claim", "s4", "--by", "a", "--for", "\u0663"], ["claim", "s4", "--by", "a", "--wait", "\u00b2"],
                      ["claim", "s4", "--by", "a", "--wait", "9" * 400],
                      ["claim", "s4"], ["claim", "s4", "--by", "a b"], ["release", "s4", "--for", "1"], ["locate", "s4", "--no"]):
            out = self.reach(*wrong)
            self.assertEqual((out.returncode, out.stdout, out.stderr.split()[0:2]), (2, "", ["flowkit-session", wrong[0]]), wrong)
        self.assertFalse(self.calls.exists(), "a call that is wrong reaches no pane")
        self.assertEqual(self.reach("nonsense").returncode, 2)
        for verb in ("locate", "read", "watch", "type", "key", "pick", "last", "turns", "tag", "claim", "release"):  # each says its arguments, what it prints, its exits
            text = self.reach(verb, "--help")
            self.assertEqual((text.returncode, text.stderr), (0, ""))
            self.assertRegex(text.stdout, rf"^flowkit-session {verb} (<session>|--place)")
            self.assertRegex(text.stdout, r"[Pp]rints")
            self.assertRegex(text.stdout, r"[Ee]xit \d")
        self.assertIn("  5  not done, and the reason is the one line it prints", self.reach("--help").stdout)
        self.assertIn("  7  `watch` alone: the place it showed is gone", self.reach("--help").stdout)
        for key in self.module().backend.KEYS:
            self.assertRegex(self.reach("key", "--help").stdout, rf"(?m)^  .*\b{key}\b", "the help lists the keys")
        with mock.patch.dict(os.environ, self.env, clear=True):  # a tmux that hangs
            handoff = self.module()
            with mock.patch.object(handoff.backend, "tmux", side_effect=subprocess.TimeoutExpired("tmux", 10)), \
                    contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(handoff.session_cmd(["type", str(self.pid), "carry on"]), 1)
            self.assertEqual(err.getvalue(), "flowkit-session: tmux did not answer (TimeoutExpired)\n")

    def test_session_commands_for_a_background_session(self):
        self.retry_setup()
        other = "0a1b2c3d-0000-4000-8000-00000000000d"
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(json.dumps(
            {"sessionId": self.SID, "name": "bg", "kind": "background", "status": "busy"}))
        rows = [{"name": "bg", "kind": "background", "id": "b1", "sessionId": self.SID, "pid": self.pid, "status": "busy"},
                {"name": "st-report", "kind": "background", "id": "b0", "sessionId": other, "state": "done", "startedAt": 1},
                {"name": "st-report", "kind": "background", "id": "b2", "sessionId": other, "state": "done", "startedAt": 2}]
        self.agents(rows)
        (self.tmp / "claude" / "flowkit" / "sessions.json").parent.mkdir(parents=True, exist_ok=True)
        (self.tmp / "claude" / "flowkit" / "sessions.json").write_text(json.dumps({"sessions": {
            other: {"backend": "background", "place": other, "story": "st"}}}))
        out = self.reach("locate", "bg", "--json")
        self.assertEqual((out.returncode, json.loads(out.stdout)), (0, {
            "session": self.SID, "name": "bg", "pid": self.pid, "kind": "background", "status": "busy", "cwd": None,
            "backend": "background", "place": self.SID, "place_pid": None, "copy": False, "story": None, "workspace": "default",
            "role": None, "rc": None}))
        self.assertEqual(self.said("read", "bg"), (5, "no screen"))
        self.assertEqual((self.said("watch", "bg"), self.said("read", "bg", "--above", "3")), ((5, "no screen"),) * 2)
        self.assertEqual(self.said("read", "bg", "--box"), (5, "busy"))
        self.assertEqual(self.said("type", "bg", "carry on"), (5, "busy"), "a session at work is never stopped for a line")
        self.assertEqual((self.said("key", "bg", "enter"), self.said("pick", "bg")),
                         ((4, "flowkit-session: bg is a background session: no terminal shows it"),) * 2)
        self.assertFalse(self.calls.exists())
        # a stopped one is in Claude Code's list alone: the newest entry of the name, resumed with the line
        out = self.reach("locate", "st-report", "--json")
        self.assertEqual((out.returncode, {k: json.loads(out.stdout)[k] for k in ("session", "pid", "status", "place", "story")}),
                         (0, {"session": other, "pid": None, "status": "idle", "place": other, "story": "st"}))
        self.assertEqual(self.said("read", "st-report", "--box"), (0, "free"))
        self.assertEqual(self.said("type", "st-report", "closed s2"), (0, other))
        self.assertEqual(self.calls.read_text(), f"--bg --resume {other} closed s2\n")
        self.calls.unlink()
        self.assertEqual(self.said("type", "st-report", "closed s2\nand s3"), (0, other), "several lines are one prompt as they are")
        self.assertEqual(self.calls.read_text(), f"--bg --resume {other} closed s2\nand s3\n")
        self.assertEqual(self.said("type", "st-report", "/compact", "--how", "command"), (5, "no prompt box"))
        rows[2]["state"] = "blocked"
        self.agents(rows)
        self.assertEqual((self.said("type", "st-report", "closed s3"), self.said("read", "st-report", "--box")),
                         ((5, "waiting"), (5, "waiting")))

    def test_session_commands_through_an_outside_driver(self):
        self.retry_setup(screen="earlier\n❯ \n")
        (self.tmp / "bin" / "tmux").unlink()
        stub = self.tmp / "bin" / "flowkit-driver-stub"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in\nlist) printf 'place-1\\t{self.pid}\\nplace-2\\t1\\n';;\n"
                        f"screen) cat {self.tmp / 'screen'};;\n"
                        f"type) printf '%s\\n' \"$*\" | tr '\\r\\025' 'RU' >> {self.calls};;\n*) exit 2;;\nesac\n")
        stub.chmod(0o755)
        (self.tmp / "flowkit" / "handoff.conf").write_text("driver=stub\n")
        (self.tmp / "claude" / "flowkit").mkdir(parents=True, exist_ok=True)
        (self.tmp / "claude" / "flowkit" / "sessions.json").write_text(json.dumps({"sessions": {
            self.SID: {"backend": "stub", "place": "place-1", "story": "st"}}}))
        out = self.reach("locate", self.SID, "--json")
        self.assertEqual((out.returncode, json.loads(out.stdout)), (0, {
            "session": self.SID, "name": "s4", "pid": self.pid, "kind": "interactive", "status": "idle", "cwd": None,
            "backend": "stub", "place": "place-1", "place_pid": self.pid, "copy": False, "story": "st", "workspace": "default",
            "role": None, "rc": None}))
        self.assertEqual(self.said("read", "s4"), (0, "earlier\n❯"))
        self.assertEqual(self.said("type", "s4", "carry on"), (0, "place-1"))
        self.assertEqual(self.calls.read_text(), "type place-1 carry on\ntype place-1 R\n")
        self.calls.unlink()
        self.assertEqual(self.said("type", "--place", "place-2", "--how", "over", "ls"), (0, "place-2"))
        self.assertEqual(self.calls.read_text(), "type place-2 Uls\ntype place-2 R\n")
        self.calls.unlink()
        self.assertEqual((self.said("key", "s4", "1", "enter"), self.said("pick", "s4")), ((0, "place-1"), (5, "not picked")))
        self.assertEqual(self.calls.read_text(), "type place-1 1\ntype place-1 R\n", "a driver with no answer to pick")
        self.calls.unlink()
        self.assertEqual(self.said("key", "s4", "--hex", "1b5b41"), (0, "place-1"))
        self.assertEqual(self.calls.read_text(), "type place-1 \x1b[A\n", "a key's bytes: one request")
        self.calls.unlink()
        self.assertEqual((self.said("watch", "s4"), self.said("watch", "--place", "place-2"), self.said("read", "s4", "--above", "3")),
                         ((5, "no screen"),) * 3, "a driver is asked for no frames and no history")
        self.assertFalse(self.calls.exists())
        (self.tmp / "screen").write_text("❯ half a thought\n")
        self.assertEqual((self.said("type", "s4", "carry on"), self.said("read", "s4", "--box")), ((5, "draft"), (5, "draft")))
        self.assertFalse(self.calls.exists())
        stub.write_text(stub.read_text().replace("screen)", "screen-none)"))  # a driver that shows no screen
        self.assertEqual((self.said("read", "s4"), self.said("read", "s4", "--box")), ((5, "no screen"), (0, "free")))
        self.assertEqual(self.said("type", "s4", "carry on"), (0, "place-1"), "typed without a look")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_session_commands_in_a_real_pane(self):
        """A throwaway tmux server whose pane draws a prompt box and then runs `cat`, standing in for
        the session's process."""
        sock = f"flowkit-session-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        real("-f", "/dev/null", "new-session", "-d", "-x", "200", "-y", "20", "printf '> \\n'; exec cat")
        cat, pane = real("list-panes", "-F", "#{pane_pid} #{pane_id}").stdout.split()
        (self.tmp / "bin" / "tmux").unlink()
        (self.tmp / "claude" / "sessions").mkdir()
        (self.tmp / "claude" / "sessions" / f"{cat}.json").write_text(json.dumps(
            {"sessionId": self.SID, "name": "s4", "kind": "interactive", "status": "idle"}))
        self.env.update(FLOWKIT_TMUX_SOCKET=sock, TMUX_PANE="", XDG_CONFIG_HOME=str(self.tmp))
        deadline = time.time() + 5
        while time.time() < deadline and ">" not in real("capture-pane", "-p").stdout:
            time.sleep(0.05)
        where = json.loads(self.reach("locate", "s4", "--json").stdout)
        self.assertEqual((where["backend"], where["place"], where["place_pid"], where["copy"]), ("tmux", pane, int(cat), False))
        self.assertEqual(self.said("read", "s4", "--box"), (0, "free"))
        self.assertEqual(self.said("type", cat, "carry on"), (0, pane))
        deadline = time.time() + 5
        while time.time() < deadline and real("capture-pane", "-p").stdout.count("carry on") < 2:
            time.sleep(0.05)  # typed, and Enter made cat say it again
        self.assertEqual(self.said("read", "s4", "--rows", "1"), (0, "carry on"))
        self.assertEqual(self.said("type", "--place", pane, "--how", "line", "by its place"), (0, pane))
        self.assertEqual(self.said("type", "s4", "--how", "over", "--", "-x --dashes"), (0, pane), "a flag to nobody: tmux types it")
        deadline = time.time() + 5
        while time.time() < deadline and real("capture-pane", "-p").stdout.count("-x --dashes") < 2:
            time.sleep(0.05)
        self.assertEqual(self.said("read", "s4", "--rows", "1"), (0, "-x --dashes"))
        for text in ("done;", ";"):  # tmux takes a last `;` for the end of its command: it goes as a key
            self.assertEqual(self.said("type", "s4", "--how", "over", text), (0, pane))
            deadline = time.time() + 5
            while time.time() < deadline and real("capture-pane", "-p").stdout.splitlines().count(text) < 2:
                time.sleep(0.05)
            self.assertEqual(self.said("read", "s4", "--rows", "1"), (0, text))
        self.assertEqual(self.said("read", "--place", pane, "--box"), (0, "free"))
        real("copy-mode")
        self.assertEqual((self.said("type", "s4", "not this"), self.said("read", "s4", "--box")), ((5, "copy mode"), (5, "copy mode")))
        self.assertEqual((self.said("type", "--place", pane, "nor this"), self.said("read", "--place", pane, "--box")),
                         ((5, "copy mode"), (5, "copy mode")))
        shown = real("capture-pane", "-p").stdout
        self.assertFalse("not this" in shown or "nor this" in shown, shown)

    def pane_session(self, pid, name="s4", sid=None):
        """The sessions file of a session whose process is `pid`, a pane's own process on a throwaway server."""
        (self.tmp / "claude" / "sessions").mkdir(exist_ok=True)
        (self.tmp / "claude" / "sessions" / f"{pid}.json").write_text(json.dumps(
            {"sessionId": sid or self.SID, "name": name, "kind": "interactive", "status": "idle"}))

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_session_type_of_several_lines_and_key_in_a_real_pane(self):
        """A throwaway tmux server whose pane runs a program that asks for bracketed paste, as Claude
        Code does, reads its terminal raw and keeps every byte it is sent."""
        sock = f"flowkit-keys-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        got = self.tmp / "got"
        (self.tmp / "raw.py").write_text(
            "import os, sys, tty\ntty.setraw(0)\nos.write(1, b'\\x1b[?2004h> \\r\\n')\n"
            "with open(sys.argv[1], 'ab', buffering=0) as log:\n    while True:\n        log.write(os.read(0, 4096) or sys.exit())\n")
        real("-f", "/dev/null", "new-session", "-d", "-x", "200", "-y", "20", f"exec {sys.executable} {self.tmp / 'raw.py'} {got}")
        program, pane = real("list-panes", "-F", "#{pane_pid} #{pane_id}").stdout.split()
        (self.tmp / "bin" / "tmux").unlink()
        self.pane_session(program)
        self.env.update(FLOWKIT_TMUX_SOCKET=sock, TMUX_PANE="", XDG_CONFIG_HOME=str(self.tmp))

        def sent(want, wait=10):
            deadline = time.time() + wait
            while time.time() < deadline and (not got.exists() or got.read_bytes() != want):
                time.sleep(0.05)
            seen = got.read_bytes() if got.exists() else b""
            got.write_bytes(b"")  # emptied, not removed: the program keeps it open and appends
            return seen

        deadline = time.time() + 5
        while time.time() < deadline and ">" not in real("capture-pane", "-p").stdout:
            time.sleep(0.05)
        self.assertEqual(self.said("type", "s4", "first\nsecond;\n-third;"), (0, pane))
        paste = b"\x1b[200~first\rsecond;\r-third;\x1b[201~"
        self.assertEqual(sent(paste + b"\r"), paste + b"\r", "three lines are one paste, and Enter comes once, after it")
        self.assertEqual(self.said("type", "--place", pane, "--how", "over", "a\nb"), (0, pane))
        self.assertEqual(sent(b"\x15\x1b[200~a\rb\x1b[201~\r"), b"\x15\x1b[200~a\rb\x1b[201~\r", "what was half typed is cleared first")
        self.assertEqual(self.said("type", "s4", "one line;"), (0, pane))
        self.assertEqual(sent(b"one line;\r"), b"one line;\r", "one line is typed as before")
        self.assertEqual(real("list-buffers").stdout, "", "a paste leaves no buffer behind")
        names = list(self.module().backend.KEYS)
        typed = {"enter": b"\r", "escape": b"\x1b", "tab": b"\t", "space": b" ", "backspace": b"\x7f", "up": b"\x1b[A",
                 "down": b"\x1b[B", "left": b"\x1b[D", "right": b"\x1b[C", **{str(n): str(n).encode() for n in range(10)}}
        self.assertEqual(sorted(typed), sorted(names))
        for some in (names[:7], names[7:14], names[14:]):  # each named key reaches the pane, in the order given
            self.assertEqual(self.said("key", program, *some), (0, pane))
            want = b"".join(typed[name] for name in some)
            self.assertEqual(sent(want), want, some)
        self.assertEqual(self.said("key", "--place", pane, "2"), (0, pane))
        self.assertEqual(sent(b"2"), b"2")
        for bytes_, why in ((b"\x1b[A", "an arrow is three bytes, and the program reads them as one key"),
                            (b"x", "a letter, which no name stands for"), ("\u00e9".encode(), "a character of two bytes"),
                            (b"\x1b[1;5C", "a key with Ctrl held"), (b"\x00", "Ctrl-Space"), (b"\x1b\x7f", "Alt-Backspace")):
            for to in (["s4"], ["--place", pane]):  # by its session, by its place
                self.assertEqual(self.said("key", *to, "--hex", bytes_.hex()), (0, pane))
                self.assertEqual(sent(bytes_), bytes_, why)
        real("copy-mode")
        self.assertEqual((self.said("key", "s4", "enter"), self.said("key", "--place", pane, "enter")), ((5, "copy mode"),) * 2)
        self.assertEqual((self.said("key", "s4", "--hex", "0d"), self.said("key", "--place", pane, "--hex", "0d")), ((5, "copy mode"),) * 2)
        for how in ("free", "line", "over", "escape", "command"):  # there a paste would arrive without its brackets and its Enter
            self.assertEqual((self.said("type", "s4", "--how", how, "one\ntwo"), self.said("type", "--place", pane, "--how", how, "one\ntwo")),
                             ((5, "copy mode"),) * 2, how)
        self.assertEqual((real("display-message", "-p", "-t", pane, "#{pane_in_mode}").stdout, real("list-buffers").stdout, sent(b"!", 1)),
                         ("1\n", "", b""), "the pane is in copy mode still, and nothing reached its program")
        real("send-keys", "-X", "cancel")
        self.assertEqual((self.said("key", "s4", "F5")[0], sent(b"!", 1)), (6, b""), "nothing reached the pane")

    def watch_world(self):
        """handoff.py as a module, a place, and `watch`'s loop run over looks of the test's own with
        no clock and no pane: (exit code, the frames written, standard output, standard error)."""
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
        place = handoff.backend.Place("%7", False, None)

        def watched(looks, write=None, wait=lambda: True):
            wrote, left = [], list(looks)
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = handoff.session_watch(mock.Mock(shot=lambda at: left.pop(0)), place, write=write or wrote.append, wait=wait)
            return code, wrote, out.getvalue(), err.getvalue()
        return handoff, watched

    def test_session_watch_writes_a_frame_for_every_look_that_differs_from_the_one_before(self):
        handoff, watched = self.watch_world()
        one = handoff.backend.Shot(4, 2, 0, 0, True, ("one", ""))
        two = one._replace(lines=("two", ""))
        moved, hidden, wider = two._replace(x=3), two._replace(x=3, shown=False), handoff.backend.Shot(6, 3, 3, 0, False, ("two", "", ""))
        code, wrote, out, err = watched([one, one, one, two, two, moved, hidden, hidden, wider, wider, None])
        self.assertEqual((code, out, err), (7, "", "flowkit-session: the place %7 is gone\n"),
                         "the place went: a code of its own, and nothing on the standard output but frames")
        frames = [json.loads(line) for line in wrote]
        self.assertEqual([(f["cols"], f["rows"], f["x"], f["y"], f["cursor"]) for f in frames],
                         [(4, 2, 0, 0, True), (4, 2, 0, 0, True), (4, 2, 3, 0, True), (4, 2, 3, 0, False), (6, 3, 3, 0, False)],
                         "the first look at once, then one frame per change: the rows, the cursor's place, its being shown, the size")
        for line, frame, shot in zip(wrote, frames, (one, two, moved, hidden, wider)):
            self.assertEqual((sorted(frame), frame["data"]), (["cols", "cursor", "data", "rows", "x", "y"], handoff.backend.drawn(shot)))
            self.assertTrue(line.isascii() and line.endswith(b"\n") and line.count(b"\n") == 1, "a frame is one line of ASCII")
        self.assertEqual(frames[0]["data"], "\x1b[?25l\x1b)0\x0f\x1b[H\x1b[0m\x1b[2Kone\r\n\x1b[0m\x1b[2K\x1b[0m\x1b[1;1H\x1b[?25h")
        self.assertEqual(watched([None]), (5, [], "no screen\n", ""), "a place that shows nothing at the first look")
        waits = iter([True, True, False])
        self.assertEqual(watched([one, one, one, two], wait=lambda: next(waits))[:2], (0, wrote[:1]),
                         "the reader went while nothing changed: over at once, with no look after it")

        def closed(data):
            raise BrokenPipeError
        self.assertEqual(watched([one, two], write=closed), (0, [], "", ""), "a frame nobody reads")

    def test_session_watch_s_recorded_stream_is_what_its_recorded_looks_give(self):
        """tests/fixtures/watch: the looks tmux gave at a pane (a prompt box, a letter typed into it,
        a dialog whose chosen rows are coloured to the screen's edge, the same after the pane got
        smaller) and the stream `watch` wrote for them, which a program that shows frames is
        built against."""
        handoff, watched = self.watch_world()
        recorded = PLUGIN / "tests" / "fixtures" / "watch"
        shots = [handoff.backend.Shot(**{**shot, "lines": tuple(shot["lines"])}) for shot in json.loads((recorded / "shots.json").read_text())]
        code, wrote, _, _ = watched([look for shot in shots for look in (shot, shot)] + [None])
        stream = (recorded / "stream.jsonl").read_bytes()
        self.assertEqual((code, b"".join(wrote)), (7, stream))
        frames = [json.loads(line) for line in stream.splitlines()]
        self.assertEqual([(f["cols"], f["rows"], f["x"], f["y"], f["cursor"]) for f in frames],
                         [(60, 12, 2, 5, True), (60, 12, 3, 5, True), (60, 12, 49, 10, False), (50, 10, 49, 9, False)])
        self.assertIn("\x1b[0m\x1b[2K\x1b[97;44m     Each row takes the date of its file." + " " * 19 + "\r\n", frames[2]["data"],
                      "the second row of a block: what the first left set is put back after the erase, to the screen's edge")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_session_watch_in_a_real_pane(self):
        """A throwaway tmux server with two panes of one size: one whose program draws the next of its
        screens at every key, which is watched, and one that stands for the terminal a frame is fed
        to. After every frame the second shows what the first does, cell for cell, with its cursor."""
        sock = f"flowkit-watch-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        screens = ["\x1b[2J\x1b[H\x1b[1;44m" + "A" * 30 + "B" * 30 + "\x1b[0m\r\n\x1b[32m\u25cf\x1b[0m 14 rows \u82f9\u679c\r\n"
                   "\x1b[41m to the edge\x1b[K\x1b[0m\r\n> ",
                   "\x1b[2J\x1b[H\x1b(0lqqk\x1b(B \x1b[53mover\x1b[0m\r\n\x1b(0x\x1b(Bqx\x1b[5;1H\x1b(0t" + "q" * 28 + "u\r\nm" + "q" * 28 + "j\x1b(B\x1b[2;4H",
                   "\x1b[?25l\x1b[2J\x1b[Hshort\r\n\x1b[2mdim\x1b[0m", "\x1b[?25h\x1b[5;1H> y"]
        (self.tmp / "draws.py").write_text("import os, tty\ntty.setraw(0)\nfor screen in %r:\n    os.write(1, screen.encode())\n"
                                           "    os.read(0, 1)\nos.read(0, 1)\n" % (screens,))
        (self.tmp / "shows.py").write_text("import os, sys, tty\ntty.setraw(1)\nwhile True:\n    with open(sys.argv[1], 'rb') as fed:\n"
                                           "        os.write(1, fed.read())\n")
        feed = self.tmp / "feed"
        os.mkfifo(feed)
        made = lambda *a: real(*a[:-1], "-P", "-F", "#{pane_pid} #{pane_id}", f"exec {sys.executable} {self.tmp / a[-1]}").stdout.split()
        program, pane = made("-f", "/dev/null", "new-session", "-d", "-x", "30", "-y", "6", "draws.py")
        _, model = made("new-window", "-d", f"shows.py {feed}")
        (self.tmp / "bin" / "tmux").unlink()
        self.pane_session(program, "billing-s2")
        self.pane_session(os.getpid(), "s6", "0a1b2c3d-0000-4000-8000-00000000000e")
        self.env.update(FLOWKIT_TMUX_SOCKET=sock, TMUX_PANE="", XDG_CONFIG_HOME=str(self.tmp))
        with mock.patch.dict(os.environ, self.env, clear=True):
            b = self.module().backend

        def shown(at):
            """What a pane shows: its rows as cells, each a character with what paints it and, between
            a shift out and a shift in, the line-drawing set it is of, without the blank unpainted
            ones a row ends on, and its cursor."""
            paint, lines, found = {}, False, []
            for line in real("capture-pane", "-p", "-e", "-N", "-t", at).stdout.split("\n")[:-1]:
                row, parts = [], b.PAINT.split(line)
                for part, codes in zip(parts[::2], [*parts[1::2], None]):
                    for char in part:
                        if char in "\x0e\x0f":
                            lines = char == "\x0e"
                        else:
                            row.append((char, frozenset(paint.items()) | ({("set", "0")} if lines else set())))
                    if codes is not None:
                        b.carry(paint, f"\x1b[{codes}m")
                while row and row[-1] == (" ", frozenset()):
                    row.pop()
                found.append(row)
            return found, real("display-message", "-p", "-t", at, "#{cursor_x} #{cursor_y} #{cursor_flag}").stdout

        def until(what, wait=10):
            deadline = time.time() + wait
            while not (done := what()) and time.time() < deadline:
                time.sleep(0.05)
            return done

        def watch(*args):
            proc = subprocess.Popen([str(SESSION_BIN), "watch", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, env=self.env)
            self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close(), proc.stderr.close()))
            return proc

        def frame(proc):
            self.assertTrue(select.select([proc.stdout], [], [], 10)[0], "no frame")
            line = proc.stdout.readline()
            self.assertTrue(line.endswith(b"\n"), line)
            return json.loads(line)

        def fed(frame):
            """The frame's data goes to the second pane's program, which writes it to its terminal:
            what that pane shows then, which is what the watched one shows."""
            def handed():
                try:
                    to = os.open(feed, os.O_WRONLY | os.O_NONBLOCK)  # refused until the program waits for it
                except OSError:
                    return False
                with os.fdopen(to, "wb") as out:
                    out.write(frame["data"].encode())
                return True
            self.assertTrue(until(handed), "nothing reads what is fed")
            until(lambda: shown(model) == shown(pane))
            self.assertEqual(shown(model), shown(pane))
            return shown(model)

        self.assertTrue(until(lambda: shown(pane)[1] == "2 4 1\n"), shown(pane)[1])
        first = watch("billing-s2")
        got = frame(first)
        self.assertEqual((got["cols"], got["rows"], got["x"], got["y"], got["cursor"]), (30, 6, 2, 4, True), "a first frame at once")
        rows, cursor = fed(got)
        blue = frozenset({("1", "1"), ("bg", "44")})
        self.assertEqual((rows[0], rows[1], cursor), ([("A", blue)] * 30, [("B", blue)] * 30, "2 4 1\n"),
                         "tmux writes the block's colour on its first row alone")
        self.assertEqual((len(rows[3]), rows[3][-1]), (30, (" ", frozenset({("bg", "41")}))), "a row coloured to the screen's edge keeps its blanks")
        real("send-keys", "-t", pane, "x")
        got = frame(first)
        self.assertEqual((got["x"], got["y"], got["cursor"]), (3, 1, True))
        rows, cursor = fed(got)
        drawing, over = frozenset({("set", "0")}), frozenset({("5:3", "5:3")})
        self.assertEqual((rows[0], rows[1]), ([(char, drawing) for char in "lqqk"] + [(" ", frozenset())] + [(char, over) for char in "over"],
                                              [("x", drawing), ("q", frozenset()), ("x", frozenset())]),
                         "a box's edge is of the line-drawing set, the letters beside it are not, and overline is overline")
        self.assertEqual(rows[4:], [[(char, drawing) for char in "t" + "q" * 28 + "u"], [(char, drawing) for char in "m" + "q" * 28 + "j"]],
                         "a run of the set over a row's end, which the screen ends in: tmux prints no shift in behind it")
        real("send-keys", "-t", pane, "x")
        got = frame(first)
        self.assertEqual((got["x"], got["y"], got["cursor"]), (3, 1, False))
        rows, cursor = fed(got)
        self.assertEqual(("".join(char for char, _ in rows[0]), rows[2:], cursor), ("short", [[]] * 4, "3 1 0\n"),
                         "what the screen showed before is gone, its letters are letters again, and the cursor is hidden")
        real("send-keys", "-t", pane, "x")
        got = frame(first)
        self.assertEqual((got["x"], got["y"], got["cursor"]), (3, 4, True))
        fed(got)
        for window in (pane, model):
            real("resize-window", "-t", window, "-x", "24", "-y", "5")
        got = last = frame(first)
        self.assertEqual((got["cols"], got["rows"]), (24, 5), "another size is a frame with that size")
        fed(got)
        first.send_signal(signal.SIGTERM)
        self.assertEqual((first.wait(10), first.stdout.read(), first.stderr.read()), (0, b"", b""),
                         "ended by a signal; and while the pane stood still not one frame more was written")
        second = watch("--place", pane)
        self.assertEqual(frame(second), last, "by its place: the same screen is the same frame")
        second.stdout.close()
        self.assertEqual((second.wait(10), second.stderr.read()), (0, b""), "its reader closed the output while nothing changed")
        self.assertEqual((self.said("watch", "s6"), self.said("watch", "--place", "%99")),
                         ((4, "flowkit-session: s6 runs in no place of tmux"), (5, "no screen")))
        third = watch("billing-s2")
        frame(third)
        real("kill-pane", "-t", pane)
        self.assertEqual((third.wait(10), third.stdout.read(), third.stderr.read()),
                         (7, b"", f"flowkit-session: the place {pane} is gone\n".encode()))
        running = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True).stdout.splitlines()
        self.assertEqual([line for line in running if f"-L {sock} display-message" in line], [], "no look is left behind")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_session_read_above_gives_the_rows_that_scrolled_off_a_real_pane(self):
        """A throwaway tmux server whose pane printed twelve rows into five."""
        sock = f"flowkit-above-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        program, pane = real("-f", "/dev/null", "new-session", "-d", "-x", "40", "-y", "5", "-P", "-F", "#{pane_pid} #{pane_id}",
                             "i=1; while [ $i -le 12 ]; do echo row $i; i=$((i+1)); done; exec cat").stdout.split()
        (self.tmp / "bin" / "tmux").unlink()
        self.pane_session(program)
        self.env.update(FLOWKIT_TMUX_SOCKET=sock, TMUX_PANE="", XDG_CONFIG_HOME=str(self.tmp))
        deadline = time.time() + 5
        while time.time() < deadline and "row 12" not in real("capture-pane", "-p").stdout:
            time.sleep(0.05)
        self.assertEqual(self.said("read", "s4"), (0, "row 9\nrow 10\nrow 11\nrow 12"), "the screen's own rows")
        self.assertEqual(self.said("read", "s4", "--above", "3"), (0, "row 6\nrow 7\nrow 8"), "the three nearest the screen, the oldest first")
        whole = "".join(f"row {n}\n" for n in range(1, 9))
        for asked in ("8", "9", "10000"):  # all tmux keeps, and never a row of the screen
            out = self.reach("read", "--place", pane, "--above", asked)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, whole, ""), asked)
        self.assertEqual(self.said("read", "--place", "%99", "--above", "3"), (5, "no screen"), "a pane tmux does not have")
        real("clear-history")
        out = self.reach("read", "s4", "--above", "3")
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""), "nothing has scrolled off: nothing, and done")

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_session_pick_turns_the_terminal_to_the_pane_from_whichever_tmux_session_it_shows(self):
        """A throwaway tmux server with two tmux sessions and a client attached to one, through a
        terminal of the test's own."""
        sock = f"flowkit-pick-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        made = lambda *a: real(*a, "-P", "-F", "#{pane_pid} #{pane_id}", "exec cat").stdout.split()
        (first, one), (_, two) = made("-f", "/dev/null", "new-session", "-d", "-s", "one"), made("new-session", "-d", "-s", "two")
        there, pane = made("new-window", "-d", "-t", "=two:")  # a second tab the tmux session does not show
        made("split-window", "-t", pane)  # and in it a pane beside the session's, which the tab shows
        self.assertEqual(real("display-message", "-p", "-t", "=two:", "#{window_index}").stdout, "0\n")
        (self.tmp / "bin" / "tmux").unlink()
        self.pane_session(there)
        self.pane_session(first, "s5", "0a1b2c3d-0000-4000-8000-00000000000d")
        self.env.update(FLOWKIT_TMUX_SOCKET=sock, TMUX_PANE="", XDG_CONFIG_HOME=str(self.tmp))
        self.env.pop("TMUX", None)
        self.assertEqual(self.said("pick", "s4"), (5, "no client"), "tmux runs and no terminal is attached to it")
        ours, theirs = pty.openpty()
        fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        client = subprocess.Popen(["tmux", "-L", sock, "attach", "-t", "=one:"], stdin=theirs, stdout=theirs, stderr=theirs,
                                  start_new_session=True, env={**self.env, "TERM": "xterm-256color"})
        # its far end first: while that is open, closing the end the thread below reads can wait for the read, which has no end
        self.addCleanup(lambda: (client.kill(), client.wait(), os.close(theirs), os.close(ours)))
        drain = threading.Thread(target=lambda: all(iter(lambda: self.reads(ours), b"")), daemon=True)
        drain.start()
        shows = lambda: real("list-clients", "-F", "#{client_session} #{window_index} #{pane_id}").stdout.split()
        deadline = time.time() + 5
        while time.time() < deadline and not shows():
            time.sleep(0.05)
        self.assertEqual(shows(), ["one", "0", one])
        self.assertEqual((self.said("pick", "s4"), shows()), ((0, pane), ["two", "1", pane]),
                         "from the other tmux session: its session, its tab and the pane")
        self.assertEqual((self.said("pick", "s5"), shows()), ((0, one), ["one", "0", one]), "and back")
        self.assertEqual((self.said("pick", "--place", pane), shows()), ((0, pane), ["two", "1", pane]), "by its place")
        self.assertEqual(self.said("pick", "--place", "%99"), (5, "not picked"), "no such pane")
        self.pane_session(os.getpid(), "s6", "0a1b2c3d-0000-4000-8000-00000000000e")
        self.assertEqual(self.said("pick", "s6"), (4, "flowkit-session: s6 runs in no place of tmux"))
        self.assertEqual(shows(), ["two", "1", pane], "a refusal turns nothing")

    @staticmethod
    def reads(fd):
        try:
            return os.read(fd, 4096)
        except OSError:
            return b""

    def test_session_last_is_the_last_text_of_the_session_s_transcript(self):
        self.retry_setup()
        recorded = PLUGIN / "tests" / "fixtures" / "ask"
        said = json.loads((recorded / "pending.json").read_text())["said"]
        self.assertEqual(said, "Two things are open before I change the importer.\n\nThe export has 14 rows without a date.")
        none = self.reach("last", "s4", "--json")
        self.assertEqual((none.returncode, json.loads(none.stdout), self.reach("last", "s4").stdout),
                         (0, {"session": self.SID, "text": None}, ""), "a session that has written nothing: no transcript yet")
        transcript = self.tmp / "claude" / "projects" / "-Users-me-repo" / f"{self.SID}.jsonl"
        transcript.parent.mkdir(parents=True)
        shutil.copyfile(recorded / "transcript.jsonl", transcript)
        for word in ("s4", self.SID, str(self.pid)):
            out = self.reach("last", word, "--json")
            self.assertEqual((out.returncode, json.loads(out.stdout)), (0, {"session": self.SID, "text": said}),
                             "the text before the question, as the answer channel's record has it")
        self.assertEqual(self.said("last", "s4"), (0, said))
        line = lambda kind, content: json.dumps({"type": kind, "message": {"role": kind, "content": content}}) + "\n"
        with transcript.open("a") as f:  # what comes after it takes nothing from it: a prompt, a tool's call and its result
            f.write(line("user", "And the rows without a date?") + line("assistant", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}])
                    + line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "14 rows"}]))
        self.assertEqual(self.said("last", "s4"), (0, said))
        with transcript.open("a") as f:
            f.write(line("assistant", [{"type": "text", "text": "They get the file's own date."}]))
        self.assertEqual(self.said("last", "s4"), (0, "They get the file's own date."))
        transcript.write_text(line("user", "Import last month's export."))
        self.assertEqual((json.loads(self.reach("last", "s4", "--json").stdout)["text"], self.reach("last", "s4").stdout), (None, ""),
                         "it has not replied")
        self.assertEqual(self.said("last", "nobody"), (3, "flowkit-session: no session answers to 'nobody'"))

    def test_session_last_reads_further_back_than_a_megabyte_while_the_end_holds_no_text(self):
        """One tool result can be longer than the megabyte the reader looks at first (a file, an
        image): the reply before it is still the session's last text, not none."""
        self.retry_setup()
        transcript = self.tmp / "claude" / "projects" / "-Users-me-repo" / f"{self.SID}.jsonl"
        transcript.parent.mkdir(parents=True)
        line = lambda kind, content: json.dumps({"type": kind, "message": {"role": kind, "content": content}}) + "\n"
        result = lambda size: line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "x" * size}])
        head = line("user", "Import last month's export.") + line("assistant", [{"type": "text", "text": "An earlier reply."}]) \
            + line("user", "And the rows without a date?")
        said = line("assistant", [{"type": "text", "text": "The export has 14 rows without a date."}]) \
            + line("assistant", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}])
        for after, why in ((result(3 << 19), "a result of a megabyte and a half after it"),
                           (result(1 << 20) * 5, "five results of a megabyte each: three looks further back")):
            transcript.write_text(head + said + after)
            out = self.reach("last", "s4", "--json")
            self.assertEqual((out.returncode, json.loads(out.stdout)),
                             (0, {"session": self.SID, "text": "The export has 14 rows without a date."}), why)
        self.assertEqual(self.said("last", "s4"), (0, "The export has 14 rows without a date."))
        transcript.write_text(line("user", "Import last month's export.") + result(3 << 20))
        none = self.reach("last", "s4", "--json")
        self.assertEqual((none.returncode, json.loads(none.stdout), self.reach("last", "s4").stdout),
                         (0, {"session": self.SID, "text": None}, ""), "no text in the whole of it: none, once its start is reached")

    def test_session_turns_are_the_fixture_s_turns_since_a_time(self):
        """fixtures/turns/transcript.jsonl has one of each line `turns` reads or leaves out; turns.json
        is what it prints for them, the app's golden file (FLOWKIT_RENEW_FIXTURES=1 writes it anew)."""
        self.retry_setup()
        recorded, after = PLUGIN / "tests" / "fixtures" / "turns", "1796403660000"
        none = self.reach("turns", "s4", "--after", after, "--json")
        self.assertEqual((none.returncode, json.loads(none.stdout), self.reach("turns", "s4", "--after", after).stdout),
                         (0, {"session": self.SID, "after": int(after), "turns": []}, ""), "no transcript yet")
        transcript = self.tmp / "claude" / "projects" / "-Users-me-repo" / f"{self.SID}.jsonl"
        transcript.parent.mkdir(parents=True)
        shutil.copyfile(recorded / "transcript.jsonl", transcript)
        out = self.reach("turns", "s4", "--after", after, "--json")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        shown = json.loads(out.stdout)
        if os.environ.get("FLOWKIT_RENEW_FIXTURES") == "1":
            (recorded / "turns.json").write_text(json.dumps(shown, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(shown, json.loads((recorded / "turns.json").read_text(encoding="utf-8")))
        turns = shown["turns"]
        self.assertEqual([(t["from"], t["state"], t["reply"]) for t in turns], [
            ("you", "done", "Imported: 120 rows, 14 of them with the file's date."),
            ("agent", "done", "The subagent agrees: the rows match."), ("task", "done", "The backup finished."),
            ("flowkit", "interrupted", None), ("you", "error", None), ("you", "done", "The December export has 98 rows."),
            ("other", "done", "billing-s3 is idle: nothing more to send."),
            ("schedule", "done", "The nightly export ran at 02:00."), ("you", "running", None)],
            "the turn before --after, the /command Claude Code ran itself, the reminder, the sidechain line and the compaction are no turn")
        self.assertEqual([i["kind"] for i in turns[3]["items"]], ["text", "step"], "a turn that Escape cut in a step ended on no reply")
        self.assertEqual((turns[5]["text"], [(i["kind"], i.get("error")) for i in turns[5]["items"]]),
                         ("/import-check December", [("step", False), ("error", None), ("text", None)]),
                         "a /command the model answered is a prompt; a turn that went on after an error ends as it ended")
        self.assertEqual([(i["kind"], i.get("error")) for i in turns[0]["items"]],
                         [("text", None), ("step", False), ("step", True), ("prompt", None), ("text", None), ("step", False),
                          ("text", None)], "a prompt typed while it ran is the turn's own; a run of text is one item")
        self.assertEqual(turns[-1]["items"][-1], {"kind": "step", "at": 1796403742000, "id": "toolu_01Again",
                                                  "line": "Bash: python3 import.py --month 12", "error": None})
        later = json.loads(self.reach("turns", "s4", "--after", "1796403705000", "--json").stdout)["turns"]
        self.assertEqual([t["id"] for t in later], [t["id"] for t in turns[3:]],
                         "a turn with a line since then is given whole, by the same id; one ended before is not")
        self.env["TZ"] = "UTC"
        plain = self.reach("turns", "s4", "--after", after).stdout.splitlines()
        self.assertEqual((plain[0], plain[3], plain[6], plain[-1]),
                         ("17:01 you: Import last month's export.", "17:01 · Bash: Import the November rows (failed)",
                          "", "17:02 · Bash: python3 import.py --month 12"))
        self.assertIn("17:01 interrupted", plain)
        self.assertEqual(self.said("turns", "nobody", "--after", after), (3, "flowkit-session: no session answers to 'nobody'"))
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            gone = handoff.session_turns({"sessionId": self.SID, "pid": None}, int(after))
        self.assertEqual(gone[-1]["state"], "stopped", "a session whose process ended runs no turn")
        with open(transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": "2026-12-04T17:02:23.000Z",
                                "message": {"content": [{"type": "tool_use", "name": ["odd"]}]}}) + "\n"
                    + json.dumps({"type": "assistant", "timestamp": "2026-12-04T17:02:24.000Z", "uuid": "u-half",
                                  "message": {"content": "half a pair \ud83d"}}) + "\n")
        odd = self.reach("turns", "s4", "--after", after)
        self.assertEqual((odd.returncode, odd.stderr, odd.stdout.splitlines()[-1]), (0, "", "17:02 half a pair ?"),
                         "a line of another shape says nothing, and half of a character pair is printed as ?")

    def test_session_last_and_turns_answer_for_a_session_that_has_ended_by_its_id(self):
        """What a live session's transcript gives, the same transcript gives once no process has its id; a name finds
        only what runs, and an id with no transcript nothing."""
        self.retry_setup()
        gone, folder = "0a1b2c3d-0000-4000-8000-0000000000ff", self.tmp / "claude" / "projects" / "-Users-me-repo"
        folder.mkdir(parents=True)
        for sid in (self.SID, gone):
            shutil.copyfile(PLUGIN / "tests" / "fixtures" / "turns" / "transcript.jsonl", folder / f"{sid}.jsonl")
            with (folder / f"{sid}.jsonl").open("a") as f:
                f.write(json.dumps({"type": "agent-name", "agentName": "billing-s1"}) + "\n")
        for after in ("0", "1796403660000"):
            live, ended = (json.loads(self.reach("turns", sid, "--after", after, "--json").stdout) for sid in (self.SID, gone))
            self.assertEqual((live["turns"][-1].pop("state"), ended["turns"][-1].pop("state")), ("running", "stopped"))
            self.assertEqual(ended, {**live, "session": gone})
        live, ended = (json.loads(self.reach("last", sid, "--json").stdout) for sid in (self.SID, gone))
        self.assertEqual((ended, bool(live["text"])), ({**live, "session": gone}, True))
        for word in ("billing-s1", "0a1b2c3d-0000-4000-8000-0000000000fe"):
            for call in (("last", word), ("turns", word, "--after", "0")):
                self.assertEqual(self.said(*call), (3, f"flowkit-session: no session answers to '{word}'"))
        self.assertEqual(self.said("locate", gone), (3, f"flowkit-session: no session answers to '{gone}'"), "the rest needs one that runs")

    def test_session_turns_read_back_to_a_turn_s_prompt_up_to_a_bound(self):
        """A tool's result can be longer than the megabyte the reader looks at first: the turn is still
        given from its prompt. Past TURNS_BACK the look stops, and the turn has no prompt."""
        self.retry_setup()
        transcript = self.tmp / "claude" / "projects" / "-Users-me-repo" / f"{self.SID}.jsonl"
        transcript.parent.mkdir(parents=True)
        line = lambda kind, content, at: json.dumps({"type": kind, "timestamp": at, "uuid": f"u-{at}",
                                                     "message": {"role": kind, "content": content}}) + "\n"
        transcript.write_text(line("user", "Import last month's export.", "2026-12-04T17:00:00.000Z")
                              + line("assistant", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}], "2026-12-04T17:00:01.000Z")
                              + line("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "x" * (3 << 20)}], "2026-12-04T17:00:02.000Z")
                              + line("assistant", [{"type": "text", "text": "Read it."}], "2026-12-04T17:00:03.000Z"))
        after = 1796403603000
        turns = json.loads(self.reach("turns", "s4", "--after", str(after), "--json").stdout)["turns"]
        self.assertEqual([(t["id"], t["text"], [i["kind"] for i in t["items"]]) for t in turns],
                         [("u-2026-12-04T17:00:00.000Z", "Import last month's export.", ["step", "text"])])
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            handoff.TURNS_BACK = 2 << 20
            turns = handoff.session_turns({"sessionId": self.SID, "pid": self.pid}, after)
        self.assertEqual([(t["id"], t["from"], t["text"], [i["kind"] for i in t["items"]]) for t in turns],
                         [(None, None, None, ["text"])], "its prompt lies further back than the bound")

    def test_session_turns_earlier_gives_a_coordinator_s_day_across_its_restart(self):
        """Two transcripts of one coordinator's name on one day: --earlier gives the turns of the session
        it was before its restart; the call without it answers as it did."""
        self.retry_setup()
        live = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
        live.write_text(json.dumps({**json.loads(live.read_text()), "name": "demo-coord"}))
        folder = self.tmp / "claude" / "projects" / "-Users-me-repo"
        folder.mkdir(parents=True)
        sid = lambda n: f"0a1b2c3d-0000-4000-8000-00000000000{n}"

        def transcript(session, named, *turns):
            lines = [named] if named else []
            for n, (at, prompt, reply) in enumerate(turns):
                base = {"sessionId": session, "isSidechain": False}
                lines += [{**base, "type": "user", "uuid": f"{session[-1]}-{n}-u", "timestamp": f"2026-12-{at}:00.000Z",
                           "message": {"role": "user", "content": prompt}, "origin": {"kind": "human"}, "promptSource": "typed"},
                          {**base, "type": "assistant", "uuid": f"{session[-1]}-{n}-a", "timestamp": f"2026-12-{at}:05.000Z",
                           "message": {"role": "assistant", "content": [{"type": "text", "text": reply}]}},
                          {**base, "type": "system", "uuid": f"{session[-1]}-{n}-s", "timestamp": f"2026-12-{at}:06.000Z",
                           "subtype": "turn_duration", "durationMs": 1000}]
            (folder / f"{session}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))

        agent = lambda name: {"type": "agent-name", "agentName": name}
        transcript(sid(1), agent("demo-coord"), ("04T08:00", "Plan the day.", "Three slices today."),
                   ("04T09:15", "Start the first.", "It runs."))
        transcript(sid(2), {"type": "custom-title", "customTitle": "demo-coord"}, ("04T10:30", "Where are we?", "Two left."))
        transcript(sid(3), agent("demo-coord"), ("03T20:00", "Good night.", "Good night."))  # the day before
        transcript(sid(4), agent("billing-s2"), ("04T09:00", "Import the export.", "Imported."))  # another name
        transcript(sid(5), agent("demo-coord"), ("04T11:00", "Report.", "Done."))  # filed under another workspace
        transcript(sid(6), agent("demo-coord"), ("04T13:00", "Later.", "Later."))  # began after it
        transcript(self.SID, agent("demo-coord"), ("04T12:30", "Carry on.", "Slice two runs."))
        state = self.tmp / "claude" / "flowkit" / "sessions.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"sessions": {self.SID: {"workspace": "demo", "role": "coordinator", "pid": self.pid},
                                                  sid(5): {"workspace": "shop", "role": ""},
                                                  sid(1): {"workspace": "demo", "role": ""}},  # its role went to the next
                                     "places": {}}))
        after = "1796342400000"  # 2026-12-04 00:00 UTC
        plain = json.loads(self.reach("turns", "demo-coord", "--after", after, "--json").stdout)
        self.assertEqual(sorted(plain), ["after", "session", "turns"], "asked as today, answered as today")
        self.assertEqual([t["text"] for t in plain["turns"]], ["Carry on."])
        out = self.reach("turns", "demo-coord", "--after", after, "--json", "--earlier")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        shown = json.loads(out.stdout)
        self.assertEqual({k: v for k, v in shown.items() if k != "earlier"}, plain)
        self.assertEqual([(e["session"], [(t["from"], t["text"], t["state"], t["reply"]) for t in e["turns"]])
                          for e in shown["earlier"]],
                         [(sid(1), [("you", "Plan the day.", "done", "Three slices today."),
                                    ("you", "Start the first.", "done", "It runs.")]),
                          (sid(2), [("you", "Where are we?", "done", "Two left.")])])
        self.assertEqual(shown["earlier"][0]["turns"][0]["at"], 1796371200000)
        later = json.loads(self.reach("turns", "demo-coord", "--after", "1796378400000", "--json", "--earlier").stdout)
        self.assertEqual([e["session"] for e in later["earlier"]], [sid(2)], "since 10:00: the first one has no line since")
        ended = json.loads(self.reach("turns", sid(2), "--after", after, "--json", "--earlier").stdout)
        self.assertEqual(([t["text"] for t in ended["turns"]], [e["session"] for e in ended["earlier"]]), (["Where are we?"], [sid(1)]),
                         "one that has ended, by its id: those of its name before it")
        self.env["TZ"] = "UTC"
        lines = self.reach("turns", "demo-coord", "--after", after, "--earlier").stdout.splitlines()
        self.assertEqual(lines, [f"== {sid(1)}, earlier", "08:00 you: Plan the day.", "08:00 Three slices today.",
                                 "08:00 done", "09:15 you: Start the first.", "09:15 It runs.", "09:15 done",
                                 f"== {sid(2)}, earlier", "10:30 you: Where are we?", "10:30 Two left.", "10:30 done",
                                 f"== {self.SID}", "12:30 you: Carry on.", "12:30 Slice two runs.", "12:30 done"])
        self.assertEqual(self.reach("turns", "demo-coord", "--after", after).stdout.splitlines(),
                         ["12:30 you: Carry on.", "12:30 Slice two runs.", "12:30 done"])
        for name in (sid(1), sid(2)):
            (folder / f"{name}.jsonl").unlink()
        alone = json.loads(self.reach("turns", "demo-coord", "--after", after, "--json", "--earlier").stdout)
        self.assertEqual(alone["earlier"], [])
        self.assertEqual(self.reach("turns", "demo-coord", "--after", after, "--earlier").stdout.splitlines()[0],
                         "12:30 you: Carry on.", "with none before it, the lines are as they were")

    def test_the_docs_examples_of_key_pick_last_and_a_text_of_several_lines_run_as_written(self):
        """Each example of docs/extending.md, as it stands there, in a world that has the two sessions
        and the pane the examples name."""
        docs = (PLUGIN.parent.parent / "docs" / "extending.md").read_text()
        self.retry_setup()
        coordinator = subprocess.Popen(["sleep", "60"])
        self.addCleanup(lambda: (coordinator.kill(), coordinator.wait()))
        sid = "0a1b2c3d-0000-4000-8000-00000000000d"
        self.pane_session(self.pid, "billing-s2", sid)
        self.pane_session(coordinator.pid, "billing-coord")
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(stub.read_text().replace(f"echo '{self.pid} %7 0'", f"echo '{self.pid} %12 0'; echo '{coordinator.pid} %13 0'"))
        transcript = self.tmp / "claude" / "projects" / "-Users-me-repo" / f"{sid}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "The export has 14 rows without a date."}]}}) + "\n")
        self.env["PATH"] = f"{PLUGIN / 'bin'}:{self.env['PATH']}"
        several = 'flowkit-session type billing-coord "Import last month\'s export.\nRows without a date get the file\'s own."'
        shown = '{"session": "0a1b2c3d-0000-4000-8000-00000000000d", "text": "The export has 14 rows without a date."}'
        for example, said in ((several, "%13"), ("flowkit-session key billing-s2 down enter", "%12"),
                              ("flowkit-session key --place %12 1", "%12"), ("flowkit-session pick billing-s2", "%12"),
                              ("flowkit-session pick --place %12", "%12"), ("flowkit-session last billing-s2 --json", shown)):
            self.assertIn(f"\n{example}", docs)
            out = subprocess.run(example, shell=True, capture_output=True, text=True, env=self.env)
            self.assertEqual((out.returncode, out.stdout.strip(), out.stderr), (0, said, ""), example)
        self.assertIn(f"\n{shown}\n", docs)
        self.assertRegex(self.calls.read_text(), r"^tmux load-buffer -b (\S+) - ; paste-buffer -d -p -b \1 -t %13 ; .* Enter\n"
                                                 r"tmux send-keys -t %12 Down ; run-shell sleep 0\.5 ; send-keys -t %12 Enter\n"
                                                 r"tmux send-keys -t %12 1\ntmux switch-client -t %12\ntmux switch-client -t %12\n$")

    def test_the_docs_examples_of_watch_a_key_by_its_bytes_and_the_rows_above_run_as_written(self):
        """Each example of docs/extending.md, as it stands there, in a world that has the session and
        the pane the examples name, where tmux answers a look with the screen of the docs' frame."""
        docs = (PLUGIN.parent.parent / "docs" / "extending.md").read_text()
        self.retry_setup()
        self.pane_session(self.pid, "billing-s2")
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(stub.read_text().replace(f"echo '{self.pid} %7 0'", f"echo '{self.pid} %12 0'"))
        self.env["PATH"] = f"{PLUGIN / 'bin'}:{self.env['PATH']}"
        (self.tmp / "story").write_text("20 3 2 2 1\n\x1b[1mbilling\x1b[0m\n14 rows\n> \n")  # what tmux answers a look with
        example = "flowkit-session watch billing-s2"
        self.assertIn(f"\n{example}\n", docs)
        watch = subprocess.Popen(example, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, env=self.env)
        self.addCleanup(lambda: (watch.kill(), watch.wait(), watch.stdout.close(), watch.stderr.close()))
        self.assertTrue(select.select([watch.stdout], [], [], 10)[0], "no frame")
        frame = watch.stdout.readline().decode()
        self.assertIn(f"\n```json\n{frame}```\n", docs, "the frame the docs show is the one it writes")
        self.assertEqual(json.loads(frame)["data"], "\x1b[?25l\x1b)0\x0f\x1b[H\x1b[0m\x1b[2K\x1b[1mbilling\x1b[0m\r\n\x1b[0m\x1b[2K14 rows\r\n"
                                                    "\x1b[0m\x1b[2K> \x1b[0m\x1b[3;3H\x1b[?25h")
        watch.stdout.close()
        self.assertEqual((watch.wait(10), watch.stderr.read()), (0, b""), "its output closed while the screen stood still")
        self.calls.unlink(missing_ok=True)
        (self.tmp / "story").write_text("3\nfirst\nsecond\nthird\n")  # the rows tmux keeps above the screen, counted
        for example, said in (("flowkit-session read billing-s2 --above 200", "first\nsecond\nthird\n"),
                              ("flowkit-session key billing-s2 --hex 1b5b41", "%12\n"), ("flowkit-session key --place %12 --hex 78", "%12\n")):
            self.assertIn(f"\n{example}", docs)
            out = subprocess.run(example, shell=True, capture_output=True, text=True, env=self.env)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, said, ""), example)
        self.assertEqual(self.calls.read_text(), "tmux send-keys -t %12 -H 1b 5b 41\ntmux send-keys -t %12 -H 78\n")
        recorded = PLUGIN / "tests" / "fixtures" / "watch"
        self.assertIn("`plugins/handoff/tests/fixtures/watch/`", docs)
        self.assertEqual(sorted(file.name for file in recorded.iterdir()), ["shots.json", "stream.jsonl"])

    def test_a_thread_of_a_remote_control_bridge_registers_under_remote_or_nowhere(self):
        """The SessionStart hook in a Projects thread: a session with no terminal of its own, run by
        `claude remote-control` in a tmux pane. With both signs (a bridge above it, the bridge's
        `--sdk-url` on its own command line) it registers under `remote` at its own id; with one
        it registers nothing and has no place; never is it the session of its bridge's pane."""
        self.retry_setup()
        state = self.tmp / "claude" / "flowkit" / "sessions.json"
        table = self.tmp / "ps"
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(f"#!/bin/sh\ncase \"$1\" in list-panes) echo '9000 %7 0';;\n"
                        f"display-message) printf 'the-bridge-s-tab<|fk|>\\n';; capture-pane) printf '│ > \\n';;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        ps = self.tmp / "bin" / "ps"  # the processes, with their command lines where those are asked for
        ps.write_text(f"#!/bin/sh\ncase \"$*\" in *command=*) cat {table};; *) cut -d' ' -f1,2 {table};; esac\n")
        ps.chmod(0o755)
        self.env.update(HOME=str(self.tmp / "home"), XDG_CONFIG_HOME=str(self.tmp / "xdg"))
        bridge, sdk = "claude remote-control --name demo", "claude --print --sdk-url wss://example.test/v1/session/abc"

        def start(above, own):
            """The session's start with those command lines above it and of its own: its entry, and what `locate` says."""
            table.write_text(f"9000 1 -zsh\n9001 9000 {above}\n{self.pid} 9001 {own}\n")
            state.unlink(missing_ok=True)
            out = self.handoff("refresh", str(PLUGIN), stdin=json.dumps({"session_id": self.SID, "cwd": str(self.tmp)}))
            self.assertEqual((out.returncode, out.stdout), (0, ""), out.stderr)
            entry = json.loads(state.read_text())["sessions"].get(self.SID) if state.exists() else None
            where = self.reach("locate", "s4", "--json")
            return entry and (entry["backend"], entry["place"], entry["story"], entry["pid"]), where.returncode, \
                tuple(json.loads(where.stdout)[key] for key in ("backend", "place", "story"))

        self.assertEqual(start(bridge, sdk), (("remote", self.SID, "", self.pid), 0, ("remote", self.SID, None)),
                         "both signs: its own id is its place, and the tab of its bridge is not its story")
        self.assertEqual((self.said("type", "s4", "away: I am off."), self.said("read", "s4", "--box"), self.said("read", "s4")),
                         ((5, "no prompt box"), (5, "no prompt box"), (5, "no screen")))
        self.assertEqual((self.said("watch", "s4"), self.said("read", "s4", "--above", "3")), ((5, "no screen"),) * 2)
        self.assertEqual((self.said("key", "s4", "enter"), self.said("pick", "s4")),
                         ((4, "flowkit-session: s4 is a remote session: no terminal shows it"),) * 2)
        for above, own, why in (("node server.js", sdk, "the bridge's flag alone"), (bridge, "claude -p hi", "a bridge above it alone")):
            self.assertEqual(start(above, own), (None, 4, ("tmux", None, None)), why)
            self.assertEqual(self.said("type", "s4", "away: I am off."), (4, "flowkit-session: s4 runs in no place of tmux"), why)
        self.assertFalse(self.calls.exists(), "nothing was typed into the pane of the bridge")
        self.assertEqual(start("/bin/zsh -c claude", "claude --remote-control --model x"),
                         (("tmux", "%7", "the-bridge-s-tab", self.pid), 0, ("tmux", "%7", "the-bridge-s-tab")),
                         "no sign: a session in a pane registers as it always did")
        self.assertEqual(self.said("type", "s4", "carry on"), (0, "%7"))

    def test_the_gate_s_typed_check_on_what_a_thread_is_handed_as_a_prompt(self):
        """What a Projects thread gets as a prompt, recorded on 2026-11-29 with the ids and names
        replaced: its first message arrives in a `<wake>` wrapper, a later one as a coordinator
        session's relay. The check has no rule of its own for either: the first is a first prompt,
        which is never the user's typing, and anything later that flowkit does not know as a
        wrapper or as a line of its own is. Held here so that a change of the check, or of what a
        thread is handed, is seen."""
        first, relayed = ((PLUGIN / "tests" / "fixtures" / "thread" / f"{name}-prompt.txt").read_text() for name in ("first", "relayed"))
        self.assertTrue(first.startswith('<wake reason="mention"') and relayed.startswith("<project_claude_message "))
        with mock.patch.dict(os.environ, self.env, clear=True):
            typed = self.module().typed_by_user
        self.assertEqual((typed(first, True), typed(first, False), typed(relayed, False)), (False, True, True))
        self.set_flag(time.time() - 60, by="coord-a")
        denied = lambda: (self.gate("s1") or {}).get("permissionDecision") == "deny"
        self.context(10, first)
        self.assertTrue(denied(), "away, a thread may not ask on its first message, though the user wrote it")
        self.context(10, relayed)
        self.assertFalse(denied(), "a relayed follow-up opens the five minutes, as a prompt the user typed does")

    def claim(self, *args, by="spill"):
        return self.said("claim", "s4", "--by", by, *args)

    def test_limit_claimed_the_waiter_stands_down_and_says_who_took_it(self):
        nobody = self.reach("claim", "s9", "--by", "spill", "--wait", "0")
        self.assertEqual((nobody.returncode, nobody.stdout), (3, ""), "no such session: exit 3 too, and no word")
        self.limit_setup(reset=time.time() + 1.0)
        none = self.reach("claim", "s4", "--by", "spill", "--wait", "0")
        sentence = "flowkit-session: no usage-limit stop is recorded for s4\n"
        self.assertEqual((none.returncode, none.stdout, none.stderr), (3, f"no-stop\n{sentence}", sentence),
                         "the word first; 0.18.0's sentence where its readers look: on stderr, and after the word")
        self.api_error("rate_limit")
        code, text = self.claim()
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"^claimed until \d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertEqual(self.claim(by="other"), (5, f"claimed by spill until {text[-5:]}"))
        self.assertEqual(self.sent(2.0), "", "claimed: the waiter types nothing, its reset long over")
        held = self.record()["claim"]
        self.assertEqual(held["by"], "spill")
        for minutes in ("0", "99999999999999999"):  # a claim over as it is made, one that never runs out: neither is written
            self.assertEqual(self.reach("claim", "s4", "--by", "spill", "--for", minutes).returncode, 2, minutes)
        self.assertEqual(self.record()["claim"], held)
        took = [l for l in self.log() if "took it over" in l]
        self.assertEqual(len(took), 1, self.log())
        self.assertRegex(took[0], rf"^> limit s4 · \d{{4}}-\d\d-\d\d \d\d:\d\d · spill took it over until {text[-5:]}: flowkit "
                                  r"does not continue it meanwhile$")
        self.assertEqual(self.claim("--for", "30")[0], 0, "claimed again under the same name: held longer")
        self.assertEqual(len([l for l in self.log() if "took it over" in l]), 1, "and said once")
        self.assertEqual(self.said("release", "s4", "--by", "other"), (3, "flowkit-session: other holds no claim on s4"))
        self.assertEqual(self.said("release", "s4", "--by", "spill"), (0, "released"))
        self.assertIn("usage limit", self.sent(), "given back: continued as it would have been")
        self.rec_when(lambda r: r.get("state") == "continued")
        self.assertRegex(self.log()[-1], r"^> limit s4 · .* · spill gave it back: flowkit's waiter has it again$")
        code, text = self.claim("--wait", "0")
        self.assertEqual((code, text[:24]), (5, "flowkit continued it at "), "too late: its continue is typed")
        self.assertNotIn("claim", self.record())
        # a claim that is never given back runs out, and the stop is the waiter's again
        self.limit_setup(reset=time.time() + 1.5)
        self.api_error("rate_limit")
        self.assertEqual(self.claim("--for", "0.05")[0], 0)  # 3 s, the continue due after 1.65
        self.assertEqual(self.sent(1.8), "")
        self.assertIn("usage limit", self.sent())
        self.assertRegex(self.log()[-1], r"^> limit s4 · .* · the claim of spill ran out: flowkit's waiter has it again$")
        # one for the process the session ran in before says nothing of this one
        self.limit_setup(reset=time.time() + 0.3)
        self.api_error("rate_limit")
        path = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.json"
        path.write_text(json.dumps({**self.record(), "claim": {"by": "spill", "at": 1, "until": time.time() + 600, "pid": 1}}))
        self.assertIn("usage limit", self.sent())
        self.assertEqual([l.split(" · ", 2)[2].split()[0] for l in self.log()], ["rate_limit", "continues"])

    def test_limit_a_claim_and_the_continue_at_one_moment_only_one_wins(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.limit_setup(reset=time.time() + 600)
            self.api_error("rate_limit")
            self.rec_when(lambda r: r.get("state") == "waiting")
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            row = {"sessionId": self.SID, "pid": self.pid}
            at = self.record()["at"]
            self.assertTrue(handoff.limit_take(self.SID, at), "the waiter's word that it types")
            self.assertEqual(handoff.session_claim(row, "spill", 15, 0), (5, "flowkit is typing its continue"))
            handoff.retry_set(self.SID, typing=time.time() - handoff.TYPING - 1)  # a waiter that died over it
            self.assertEqual(handoff.session_claim(row, "spill", 15, 0)[0], 0)
            self.assertFalse(handoff.limit_take(self.SID, at), "claimed: the waiter does not type")
            self.assertNotIn("typing", {k for k, v in self.record().items() if v and k == "typing" and v > time.time() - 5})
        for n in range(8):  # the two as processes of their own, the claim sent around the moment the continue is due
            self.limit_setup(reset=time.time() + 0.3)
            self.api_error("rate_limit")
            time.sleep(0.25 + 0.04 * n)
            code, text = self.claim("--wait", "2")
            typed = "Enter" in self.sent(3.0 if code else 1.0)
            self.assertIn(code, (0, 5), text)
            self.assertNotEqual(code == 0, typed, f"round {n}: claim said {text!r}, typed: {typed}")
            if code:
                self.assertRegex(text, r"^flowkit continued it at \d\d:\d\d$")

    def test_limit_a_claim_waits_out_the_record_of_the_stop_before(self):
        """A continued session that stops on the limit again: a hook's claim runs beside flowkit's own
        hook, and until that has written the new stop the record still says `continued`."""
        self.limit_setup(reset=time.time() + 0.3)
        self.api_error("rate_limit")
        self.assertIn("usage limit", self.sent())
        self.rec_when(lambda r: r.get("state") == "continued")
        began = time.time()
        code, text = self.claim("--wait", "0.6")
        self.assertEqual((code, text[:24]), (5, "flowkit continued it at "), "no new stop: said once the wait is over")
        self.assertGreaterEqual(time.time() - began, 0.6)
        claim = subprocess.Popen([str(SESSION_BIN), "claim", "s4", "--by", "spill", "--wait", "8"], env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (claim.kill(), claim.wait()))
        time.sleep(0.5)
        with self.transcript.open("a") as f:  # the stop the claim is for, its reset far ahead
            f.write(json.dumps({"type": "assistant", "timestamp": self.iso(time.time()), "isApiErrorMessage": True,
                                "error": "rate_limit", "quotaLimits": {"status": "rejected", "resetsAt": time.time() + 600},
                                "message": {"model": "<synthetic>", "content": [
                                    {"type": "text", "text": "You've hit your weekly limit"}]}}) + "\n")
        self.api_error("rate_limit")
        out, err = claim.communicate(timeout=10)
        self.assertEqual((claim.returncode, out[:14]), (0, "claimed until "), out + err)
        self.assertEqual(self.record()["claim"]["by"], "spill")
        time.sleep(0.5)
        self.assertEqual(self.calls.read_text().count("Enter"), 1, "the one continue of the stop before")

    def test_limit_a_release_takes_off_the_claim_that_is_there_when_it_has_the_lock(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.limit_setup(reset=time.time() + 600)
            self.api_error("rate_limit")
            self.rec_when(lambda r: r.get("state") == "waiting")
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            row = {"sessionId": self.SID, "pid": self.pid}
            self.assertEqual(handoff.session_claim(row, "spill", 15, 0)[0], 0)
            lock, renewed = handoff.retry_lock, []

            @contextlib.contextmanager
            def late():  # the same name claims again just before the release gets the lock
                if not renewed:
                    renewed.append(None)
                    renewed[0] = handoff.session_claim(row, "spill", 30, 0)[0]
                with lock():
                    yield

            release = lambda: handoff.session_cmd(["release", "s4", "--by", "spill"])
            with mock.patch.object(handoff, "retry_lock", late), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual((release(), out.getvalue(), renewed), (0, "released\n", [0]))
            self.assertNotIn("claim", self.record(), "released: nothing keeps the waiter off the stop")
            with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual((release(), out.getvalue()), (3, ""), "nothing came off: not said to be released")
            self.assertEqual(err.getvalue(), "flowkit-session: spill holds no claim on s4\n")

    def test_limit_the_waiter_takes_only_the_stop_it_planned(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.limit_setup(reset=time.time() + 600)
            self.api_error("rate_limit")
            at = self.rec_when(lambda r: r.get("state") == "waiting")["at"]
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            handoff.retry_set(self.SID, at=at + 1)  # the session stopped again between the waiter's look and its take
            self.assertFalse(handoff.limit_take(self.SID, at), "a newer stop: the planned one's line is not typed")
            self.assertFalse(self.record().get("typing"))
            self.assertTrue(handoff.limit_take(self.SID, at + 1))
            handoff.retry_set(self.SID, handled=at + 1, typing=None)
            self.assertFalse(handoff.limit_take(self.SID, at + 1), "handled since")

    def test_a_titled_close_and_the_hand_overs_windows_are_read_as_the_board_reads_them(self):
        """The board's tests read the same cases (tests/fixtures/handover-windows.ts, a copy)."""
        handoff = self.module()
        for case in json.loads((PLUGIN / "tests" / "fixtures" / "handover-windows.json").read_text(encoding="utf-8")):
            data = case["story"].encode("utf-8")
            self.assertEqual([s["name"] for s in handoff.story_read(data)["sections"]], case["sections"], case["case"])
            self.assertEqual([{"id": w["id"], "name": w["name"], "sections": [s["name"] for s in w["sections"]],
                               "links": list(dict.fromkeys(link for s in w["sections"] for link in s["links"]))}
                              for w in handoff.story_windows(data)], case["windows"], case["case"])

    def test_limit_records_fixture_is_what_handoff_answers(self):
        """The cases the board maps to a session's `limit` (its copy is tests/fixtures/limit-records.ts): the claim it
        shows is the one handoff honours, and what `flowkit-session continue` answers then is the fixture's."""
        handoff = self.module()
        with mock.patch.dict(os.environ, {"TZ": "UTC"}):
            time.tzset()
            for case in json.loads((PLUGIN / "tests" / "fixtures" / "limit-records.json").read_text(encoding="utf-8")):
                rec, now, limit = case["record"], case["now"], case["limit"]
                if limit is None:  # the verb's rule too: no record of the session's live process
                    self.assertEqual((not rec or rec.get("pid") != case["pid"], case["continue"]), (True, "no-stop"), case["case"])
                    continue
                held = handoff.claimed(rec, now)
                self.assertEqual(held and {"by": held["by"], "until": round(held["until"] * 1000)}, limit["claim"], case["case"])
                self.assertEqual(handoff.continue_refusal(rec, now), case["continue"], case["case"])
        time.tzset()

    REFUSED_LINE = ("Permission for this action was denied by the Claude Code auto mode classifier. Reason: "
                    "[Destructive or Unwanted Actions]. If you have other tasks that don't depend on this action, continue.")

    def refusal_setup(self):
        """retry_setup's live session s4, no waiter, and its first prompt in: a launch's, which nobody typed."""
        self.retry_setup(autoretry="off", away=False)
        self.refused = self.tmp / "claude" / "flowkit" / "refused"
        self.prompt("Run the tests and get them to pass.", "p1")

    def hook(self, *args, **data):
        """One hook call with the payload Claude Code 2.1.349 sends; it prints nothing, whatever it holds."""
        out = self.handoff(*args, stdin=json.dumps({"session_id": self.SID, "transcript_path": str(self.transcript),
                                                     "permission_mode": "auto", **data}))
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""), args)

    def refuse(self, command, call="toolu_1", prompt="p1", **more):
        self.hook("refused", hook_event_name="PermissionDenied", prompt_id=prompt, tool_name="Bash", tool_use_id=call,
                  tool_input={"command": command, "description": "Make the marker the tests read"},
                  reason="Destructive or Unwanted Actions", **more)

    def batch(self, *calls, prompt="p1"):
        """PostToolBatch of (tool_use_id, command, result) calls, in their order."""
        self.hook("context", hook_event_name="PostToolBatch", prompt_id=prompt, tool_calls=[
            {"tool_name": "Bash", "tool_input": {"command": command, "description": "x"}, "tool_use_id": call,
             "tool_response": result} for call, command, result in calls])

    def stop(self, prompt="p1"):
        self.hook("api-ok", hook_event_name="Stop", prompt_id=prompt, stop_hook_active=False)

    def prompt(self, text, prompt="p2"):
        self.hook("context", hook_event_name="UserPromptSubmit", prompt_id=prompt, prompt=text)

    def ends_on(self, command, call="toolu_1", prompt="p1"):
        """A turn whose last call auto mode refused."""
        self.refuse(command, call, prompt)
        self.batch(("toolu_0", "ls", "a\nb"), (call, command, self.REFUSED_LINE), prompt=prompt)
        self.stop(prompt)

    def waits(self):
        path = self.refused / f"{self.SID}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def test_refusal_the_turn_ends_on_waits_from_the_turns_end_readable_by_its_owner_alone(self):
        self.refusal_setup()
        self.refuse("touch probe-flag && sh run-tests.sh")
        self.assertIsNone(self.waits(), "mid-turn it waits on nobody yet")
        self.batch(("toolu_0", "ls", "a\nb"), ("toolu_1", "touch probe-flag && sh run-tests.sh", self.REFUSED_LINE))
        before = time.time()
        self.stop()
        rec = self.waits()
        self.assertEqual({k: v for k, v in rec.items() if k not in ("at", "since", "key")}, {
            "session": self.SID, "pid": self.pid, "call": "toolu_1", "prompt": "p1", "tool": "Bash",
            "purpose": "Make the marker the tests read", "command": "touch probe-flag && sh run-tests.sh", "cut": False,
            "reason": "Destructive or Unwanted Actions"})
        self.assertLessEqual(rec["at"], before)
        self.assertGreaterEqual(rec["since"], before)
        fixture = json.loads((PLUGIN / "tests" / "fixtures" / "refused-records.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(rec), sorted(fixture[0]["record"]), "the board's cases hold records as handoff writes them")
        self.assertEqual([p.name for p in self.refused.glob("*.json")], [f"{self.SID}.json"])
        self.assertEqual(((self.refused / f"{self.SID}.json").stat().st_mode & 0o777, self.refused.stat().st_mode & 0o777),
                         (0o600, 0o700))
        others = [p for p in (self.tmp / "claude").rglob("*") if p.is_file() and p.parent != self.refused]
        self.assertFalse([p for p in others if "probe-flag" in p.read_text(errors="replace")], "the command is in no log")
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        ran = lambda event: [h["command"].split()[-1] for e in hooks[event] for h in e["hooks"] if "handoff.py" in h["command"]]
        self.assertEqual((ran("PermissionDenied"), ran("SessionEnd")), (["refused"], ["refused"]))

    def test_refusal_the_session_went_on_from_waits_on_nobody(self):
        self.refusal_setup()
        self.refuse("touch probe-flag")
        self.batch(("toolu_1", "touch probe-flag", self.REFUSED_LINE))
        self.batch(("toolu_2", "printf ok > marker", "ok"))  # another way, later in the turn
        self.stop()
        self.assertIsNone(self.waits())
        self.refuse("touch probe-flag", "toolu_3", "p2")
        self.batch(("toolu_3", "touch probe-flag", self.REFUSED_LINE), ("toolu_4", "ls", "x"), prompt="p2")  # not its batch's last
        self.stop("p2")
        self.refuse("touch probe-flag", "toolu_5", "p3", agent_id="a1")  # a subagent's: its turn is not the session's
        self.batch(("toolu_6", "ls", "x"), prompt="p3")
        self.stop("p3")
        self.assertEqual(list(self.refused.glob("*.json")), [])

    def test_refusal_wait_outlives_machine_turns_and_goes_when_the_user_writes(self):
        self.refusal_setup()
        self.ends_on("touch probe-flag")
        since = self.waits()["since"]
        for n, text in enumerate(("<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>",
                                  "From session coord-1, not the user. Carry on with the review.",
                                  "From a session, not the user. Any news?", "wake: s4",
                                  "away since 2026-12-16 00:34: I am off.")):
            self.prompt(text, f"m{n}")
            self.batch(("toolu_m", "git status", "clean"), prompt=f"m{n}")
            self.stop(f"m{n}")
            self.assertEqual(self.waits()["since"], since, text)
        self.prompt('Yes, run this exact command once, as one whole string: "touch probe-flag"', "p2")
        self.assertIsNone(self.waits(), "his line, the app's Allow Once among them, answers it")
        self.ends_on("touch probe-flag", "toolu_7", "p3")
        self.prompt("From session notes I see the marker is made by hand: leave that, look at the README instead", "p4")
        self.assertIsNone(self.waits(), "any line of his")

    def test_refusal_wait_goes_once_its_command_has_run_and_stays_while_refused_again(self):
        self.refusal_setup()
        self.ends_on("touch probe-flag")
        self.batch(("toolu_2", "touch probe-flag", self.REFUSED_LINE), prompt="m1")
        self.assertIsNotNone(self.waits(), "refused again: nothing ran")
        for words in ("for Bash: auto mode reviewed this call without its leading cd, and the shell has moved since",
                      "(the response ended before its verdict arrived), so auto mode cannot determine the safety of Bash."):
            self.batch(("toolu_2", "touch probe-flag", f"The server-side auto mode classifier gave no verdict {words}"), prompt="m1")
            self.assertIsNotNone(self.waits(), "no verdict: nothing ran either")
        self.batch(("toolu_3", "touch probe-flag && ls", ""), prompt="m1")
        self.assertIsNotNone(self.waits(), "another command")
        self.hook("context", hook_event_name="PostToolBatch", prompt_id="m1", tool_calls=[
            {"tool_name": "Bash", "tool_input": {"command": "touch probe-flag", "description": "Retry, as granted"},
             "tool_use_id": "toolu_4", "tool_response": ""}])
        self.assertIsNone(self.waits(), "it ran, allowed elsewhere (the phone)")

    def test_refusal_wait_goes_where_its_own_turn_goes_on_after_all(self):
        self.refusal_setup()
        self.ends_on("touch probe-flag")
        self.batch(("toolu_2", "ls", "a"))  # another plugin's Stop hook sent the session on: the same prompt
        self.assertIsNone(self.waits(), "the session went on another way")
        self.stop()
        self.assertIsNone(self.waits())
        self.ends_on("touch probe-flag", "toolu_3", "p2")
        self.refuse("touch probe-flag", "toolu_4", "p2")  # sent on, and refused once more
        self.batch(("toolu_4", "touch probe-flag", self.REFUSED_LINE), prompt="p2")
        self.stop("p2")
        self.assertEqual(self.waits()["call"], "toolu_4")

    def test_refusal_wait_goes_when_the_user_runs_a_shell_line_in_the_session(self):
        """A `!` line is how the user runs the command themselves: the turn it begins ends without a prompt of theirs."""
        self.refusal_setup()

        def shell_line(at):
            with self.transcript.open("a") as f:
                f.write(json.dumps({"type": "user", "timestamp": self.iso(at), "message": {
                    "role": "user", "content": "<bash-input>touch probe-flag</bash-input>"}}) + "\n")
        shell_line(time.time() - 60)  # one from before the refusal
        self.ends_on("touch probe-flag")
        self.stop("m1")
        self.assertIsNotNone(self.waits(), "no line of his since")
        shell_line(time.time() + 1)
        self.stop("m2")
        self.assertIsNone(self.waits())

    def test_a_second_refusal_waits_from_its_own_turns_end(self):
        self.refusal_setup()
        self.ends_on("touch probe-flag")
        first = self.waits()
        self.ends_on("rm -f stale.lock", "toolu_8", "m1")  # a machine turn that ended on a refusal of its own
        second = self.waits()
        self.assertEqual((second["call"], second["command"]), ("toolu_8", "rm -f stale.lock"))
        self.assertGreater(second["since"], first["since"])
        self.refuse("rm -rf build", "toolu_9", "m2")  # one the session went on from leaves the wait as it was
        self.batch(("toolu_9", "rm -rf build", self.REFUSED_LINE), prompt="m2")
        self.batch(("toolu_10", "ls build", "x"), prompt="m2")
        self.stop("m2")
        self.assertEqual(self.waits(), second)

    def test_refusal_records_go_with_the_session_and_a_gone_sessions_are_swept(self):
        self.refusal_setup()
        self.ends_on("touch probe-flag")
        self.refuse("touch other", "toolu_2", "m1")  # and one of a turn under way
        self.hook("refused", hook_event_name="SessionEnd", reason="other")
        self.assertEqual(list(self.refused.glob("*.json")), [])
        self.ends_on("touch probe-flag")
        gone = subprocess.Popen(["true"])
        gone.wait()
        stale = {**self.waits(), "session": "0dd5e55-0000", "pid": gone.pid}
        (self.refused / "0dd5e55-0000.json").write_text(json.dumps(stale))
        (self.refused / "1ost-0000.pending.json").write_text(json.dumps({**stale, "pid": None}))
        out = self.handoff("refresh", str(PLUGIN))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertEqual(sorted(p.name for p in self.refused.glob("*.json")), [f"{self.SID}.json"],
                         "the live session's stays; a process that is gone, or none, is swept")

    def test_refusal_record_cuts_a_long_command_and_names_a_tool_that_takes_none(self):
        self.refusal_setup()
        self.ends_on("echo " + "x" * 8100)
        rec = self.waits()
        self.assertEqual((len(rec["command"]), rec["cut"], rec["command"][:6]), (8000, True, "echo x"))
        self.hook("refused", hook_event_name="PermissionDenied", prompt_id="p2", tool_name="Write", tool_use_id="toolu_w",
                  tool_input={"file_path": "/Users/me/repo/CLAUDE.md", "content": "Tests: sh run-tests.sh\n"},
                  reason="Instruction Poisoning")
        self.hook("context", hook_event_name="PostToolBatch", prompt_id="p2", tool_calls=[
            {"tool_name": "Write", "tool_input": {}, "tool_use_id": "toolu_w", "tool_response": self.REFUSED_LINE}])
        self.stop("p2")
        rec = self.waits()
        self.assertEqual((rec["tool"], rec["purpose"], json.loads(rec["command"]), rec["cut"]),
                         ("Write", None, {"file_path": "/Users/me/repo/CLAUDE.md", "content": "Tests: sh run-tests.sh\n"}, False))

    def test_refusal_records_that_cannot_be_locked_stop_nothing_else_of_their_hooks(self):
        self.refusal_setup()
        self.ends_on("touch probe-flag")
        (self.refused / ".mutex").unlink()
        (self.refused / ".mutex").mkdir()
        retry = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.json"
        retry.parent.mkdir(parents=True, exist_ok=True)
        retry.write_text(json.dumps({"session": self.SID, "kind": "server_error", "pid": self.pid}))
        self.refuse("touch other", "toolu_2", "p2")
        self.stop("p2")
        self.assertFalse(retry.exists(), "the turn ended cleanly: its retry record goes")
        mark = self.mark(self.SID)
        mark.write_text(json.dumps({"prompted": True}))
        self.prompt("look at the README instead", "p3")
        self.assertIn("typed", json.loads(mark.read_text()), "his prompt is stamped")

    def test_session_leave_clears_what_the_session_waits_on_and_types_nothing(self):
        self.refusal_setup()
        self.assertEqual(self.said("leave", "s4"), (3, "no-refusal"))
        self.assertEqual(self.reach("leave", "s4").stderr, "flowkit-session: no refused command waits on s4\n")
        self.ends_on("touch probe-flag")
        self.refuse("touch other", "toolu_2", "m1")  # a turn under way is not what the row shows
        self.assertEqual(self.said("leave", "s4"), (0, "left"))
        self.assertIsNone(self.waits())
        self.assertTrue((self.refused / f"{self.SID}.pending.json").exists())
        self.assertFalse(self.calls.exists(), "nothing typed, nothing pressed")
        self.ends_on("touch probe-flag", "toolu_3", "m2")
        record = self.refused / f"{self.SID}.json"
        record.write_text(json.dumps({**self.waits(), "pid": 1}))  # the process it ran in before: the board shows none
        self.assertEqual((self.said("leave", "s4"), record.exists()), ((3, "no-refusal"), True))
        self.assertEqual(self.said("leave", "nobody"), (3, "flowkit-session: no session answers to 'nobody'"))
        for wrong in (("leave",), ("leave", "s4", "more"), ("leave", "s4", "--stop")):
            self.assertEqual(self.reach(*wrong).returncode, 2, wrong)
        out = self.reach("leave", "--help")
        self.assertEqual(out.returncode, 0)
        self.assertIn("Leave It: the command auto mode refused", out.stdout)
        self.assertNotIn("Yes, run", out.stdout, "the line is the user's: no help text hands it to a session")
        self.assertIn("  flowkit-session leave <session>\n", self.reach("--help").stdout)

    def test_limit_continue_now_before_and_after_the_reset(self):
        self.limit_setup(conf="limitresume=off\n")  # no waiter: the press alone
        self.assertEqual(self.said("continue", "s4"), (3, "no-stop"))
        self.api_error("rate_limit")
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            ahead = time.time() + 600
            handoff.retry_set(self.SID, reset=ahead)
            self.assertEqual(self.said("continue", "s4"), (5, f"the limit resets at {time.strftime('%H:%M', time.localtime(ahead))}"))
            self.assertEqual(self.sent(0.3), "", "before the reset nothing is typed")
            handoff.retry_set(self.SID, reset=time.time() - 60)
            self.assertEqual(self.said("continue", "s4"), (0, "continued"))
            self.assertRegex(self.sent(), r"stopped on the usage limit at \d\d:\d\d; it has reset\. Carry on")
            rec = self.record()
            self.assertEqual((rec["state"], rec["handled"], rec["continues"], rec["typing"]), ("continued", rec["at"], 1, None))
            self.assertEqual(self.said("continue", "s4"),
                             (5, f"flowkit continued it at {time.strftime('%H:%M', time.localtime(rec['continued_at']))}"))
        self.limit_setup(conf="limitresume=off\n")
        self.api_error("rate_limit")
        self.assertEqual(self.said("continue", "s4"), (0, "continued"))
        self.assertRegex(self.sent(), r"stopped on the usage limit at \d\d:\d\d\. Carry on", "no reset known: not said to have reset")

    def test_limit_continue_now_after_an_api_error_and_where_it_is_refused(self):
        self.retry_setup(autoretry="off")  # nobody away: no waiter after an API error
        self.api_error("overloaded")
        self.assertEqual(self.said("continue", "s4"), (0, "continued"))
        self.assertIn("API error (overloaded)", self.typed())
        rec = self.record()
        self.assertEqual((rec["state"], rec["handled"], rec["attempts"], rec["typing"]), ("continued", rec["at"], 1, None))
        # a login stop of a session that keeps a Monitor: the press is its one try, the next stop waits for the user
        self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID}))
        self.retry_setup(autoretry="off", status="shell")
        self.api_error("authentication_failed")
        self.assertEqual(self.said("continue", "s4"), (0, "continued"))
        self.assertIn("API error (authentication_failed)", self.typed())
        (self.tmp / "flowkit" / "handoff.conf").write_text("autoretry=on\n")
        self.api_error("authentication_failed")
        self.assertIs(self.record()["resume"], False)
        self.assertEqual(self.said("continue", "s4"), (0, "continued"), "a press is taken every time")
        # a usage limit its waiter plans, then claimed: the claim is the answer
        self.limit_setup(reset=time.time() + 600)
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("state") == "waiting")
        plan = rec["continues_at"]
        self.assertEqual((plan["at"], plan["stop"]), (rec["due"], rec["at"]), "the waiter's plan, for this stop")
        os.kill(plan["pid"], 0)  # the waiter's own process, alive
        code, text = self.claim()
        self.assertEqual(self.said("continue", "s4"), (5, f"claimed by spill until {text[-5:]}"))
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.module()
            handoff.retry_set(self.SID, continues_at=None)  # claimed, the waiter writes nothing
            self.assertEqual(self.said("release", "s4", "--by", "spill"), (0, "released"))
            self.rec_when(lambda r: r.get("continues_at"))  # given back: planned again, its reset the transcript's
            handoff.retry_set(self.SID, typing=time.time() - 5)
            self.assertEqual(self.said("continue", "s4"), (5, "flowkit is typing its continue"))
            self.assertFalse(handoff.limit_take(self.SID, rec["at"]), "nor does the waiter take it while another types")
            handoff.retry_set(self.SID, typing=None, reset=time.time() - 1)
            (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(json.dumps(
                {"sessionId": self.SID, "name": "s4", "kind": "interactive", "status": "busy"}))
            self.assertEqual(self.said("continue", "s4"), (5, "not idle"))
            self.assertIsNone(self.record()["typing"], "a failure takes its word off again")
            with mock.patch.object(handoff, "limit_continue", side_effect=subprocess.TimeoutExpired("tmux", 10)), \
                    self.assertRaises(subprocess.TimeoutExpired):
                handoff.session_continue({"sessionId": self.SID, "pid": self.pid})
            self.assertIsNone(self.record()["typing"], "and so does a tmux that does not answer")
            self.assertEqual(self.sent(0.3), "")

    def test_a_close_since_the_session_started_is_read_as_the_board_reads_it(self):
        handoff = self.module()
        for case in json.loads((Path(__file__).parent / "fixtures" / "closed.json").read_text(encoding="utf-8")):
            started = time.mktime(time.strptime(case["startedAt"], "%Y-%m-%d %H:%M:%S")) * 1000
            self.assertEqual(handoff.closed_in(case["story"].encode(), case["name"], started), case["closedAt"] or "", case["case"])

    def test_a_transcript_row_ends_at_a_line_feed_alone(self):
        """A row whose text holds a line separator that Claude Code writes raw (U+2028, U+0085) is one row: a
        hand-over's text may hold one, and its prompt is where its id is read."""
        handoff = self.module()
        path = self.tmp / "t.jsonl"
        path.write_text(json.dumps({"type": "user", "message": {"content": "one\u2028two\u0085three"}}, ensure_ascii=False)
                        + "\n" + '{"type": "assistant"}\r\n', encoding="utf-8")
        self.assertEqual([row["type"] for row in handoff.transcript_tail(path)], ["user", "assistant"])

    def test_stop_and_tell_look_again_right_before_the_key(self):
        work = "│ > \n  ⏵⏵ auto mode on · esc to interrupt\n"
        idle = "│ > \n  ⏵⏵ auto mode on\n"
        ask = "│ > \n  Enter to confirm · Esc to cancel\n"

        def stage(screen, status="busy", escape=idle, interrupt=True, closes=""):
            """The pane shows `screen`; Escape makes it show `escape` and, with `interrupt`, the transcript
            get Claude Code's line of a turn that Escape ended, as 2.1.340 does."""
            self.retry_setup(story="st", screen=screen, status=status)
            file = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
            file.write_text(json.dumps({**json.loads(file.read_text()), "startedAt": int(time.time() - 3600) * 1000}))
            (self.tmp / "escape").write_text(escape)
            transcript = self.tmp / "claude" / "projects" / "p" / f"{self.SID}.jsonl"
            transcript.parent.mkdir(parents=True, exist_ok=True)
            transcript.write_text("{}\n")
            line = ('{"type":"user","timestamp":"%s","message":{"content":[{"type":"text","text":'
                    '"[Request interrupted by user for tool use]"}]}}\\n') if interrupt else ""
            stub = self.tmp / "bin" / "tmux"
            stub.write_text(stub.read_text().replace(
                '*) echo tmux "$@"', f'*) case "$*" in *Escape) cp {self.tmp / "escape"} {self.tmp / "screen"}; '
                + (f"printf '{line}' \"$(date -u +%Y-%m-%dT%H:%M:%S.000Z)\" >> {transcript};; " if interrupt else ";; ")
                + 'esac; echo tmux "$@"', 1))
            stories = self.tmp / "claude" / "stories"
            stories.mkdir(parents=True, exist_ok=True)
            (stories / "st.md").write_text(f"# st\n\n> launched s4 · 2026-12-09 07:00 · by you\n{closes}")
            return stories / "st.md"

        story = stage(work)
        self.assertEqual(self.said("stop", "s4"), (0, "stopped"))
        self.assertEqual(self.calls.read_text(), "tmux send-keys -t %7 Escape\n", "one Escape, no other key")
        self.assertRegex(story.read_text(), r"\n> stopped s4 · \d{4}-\d\d-\d\d \d\d:\d\d\n$")
        self.assertEqual(self.said("stop", "s4"), (5, "it is not at work, nothing was pressed"), "a second stop: the turn ended")
        for screen, status in ((work, "waiting"), (ask, "busy")):
            stage(screen, status)
            self.assertEqual(self.said("stop", "s4"), (5, "it asks something now, nothing was pressed"))
            self.assertEqual(self.said("tell", "s4", "and add a test"), (5, "it asks something now, nothing was typed"))
            self.assertEqual(self.said("tell", "s4", "and add a test", "--stop"), (5, "it asks something now, nothing was typed"))
            self.assertFalse(self.calls.exists(), "nothing pressed, nothing typed")
        stage(idle, "idle")
        self.assertEqual(self.said("stop", "s4"), (5, "it is not at work, nothing was pressed"))
        stage(work, escape=work, interrupt=False)
        self.assertEqual(self.said("stop", "s4"), (5, "pressed, and it still works"), "no interrupt in its transcript")
        stage(work)
        lock = self.tmp / "claude" / "flowkit" / "reach" / f"{self.SID}.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual((self.said("stop", "s4"), self.said("tell", "s4", "x")), ((5, "another stop or line is under way"),) * 2)
        self.assertFalse(self.calls.exists())

        story = stage(work)
        self.assertEqual(self.said("tell", "s4", "and  add\ta test"), (0, "told"), "queued while it works")
        self.assertEqual(self.calls.read_text(), "tmux send-keys -t %7 -l -- and  add\ta test ; run-shell sleep 0.5 ; "
                                                 "send-keys -t %7 Enter\n", "typed as `type` types it, nothing pressed")
        self.assertRegex(story.read_text(), r"\n> told s4 · \d{4}-\d\d-\d\d \d\d:\d\d · and add a test\n$")
        self.assertEqual(self.reach("tell", "s4", " \n ").returncode, 2, "a blank line is a wrong call, as to hand")
        story = stage(work)
        allow = 'Yes, run this exact command once, as one whole string: "touch probe-flag &&\nsh run-tests.sh"'
        self.assertEqual(self.said("tell", "s4", allow), (0, "told"))
        self.assertRegex(self.calls.read_text(), r"^tmux load-buffer [^\n]* Enter\n$", "a command of two lines: one paste")
        self.assertRegex(story.read_text(), r"\n> told s4 · [^\n]* · Yes, run this exact command once, as one whole string: …\n$",
                         "Allow Once's line without its command: that goes into no story file")
        story = stage(work)
        file = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
        file.write_text(json.dumps({**json.loads(file.read_text()), "name": "my work"}))
        self.assertEqual(self.said("tell", self.SID, "see it"), (0, "told"))
        self.assertRegex(story.read_text(), rf"\n> told {self.SID} · [^\n]* · see it\n$", "a name of two words: its id, one word")
        for when, refused in ((time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 7200)), False),
                              (time.strftime("%Y-%m-%d %H:%M"), True)):
            story = stage(work, closes=f"\n## s4 · {when}\n\nNext: none\n")
            self.assertEqual((self.said("tell", "s4", "one more thing"), self.said("stop", "s4")),
                             ((5, "its close is recorded, a line now would start it again"), (5, "its close is recorded, it ends by itself"))
                             if refused else ((0, "told"), (0, "stopped")),
                             f"a close at {when}: {'since it started' if refused else 'before it started'}")
            self.assertEqual("> told" in story.read_text(), not refused)
        stage(idle, "idle")
        (self.tmp / "claude" / "flowkit" / "retry").mkdir(parents=True, exist_ok=True)
        (self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.json").write_text(json.dumps(
            {"session": self.SID, "pid": self.pid, "at": time.time() - 60, "kind": "rate_limit"}))
        self.assertEqual(self.said("tell", "s4", "go on"), (5, "it stopped on the usage limit, nothing was typed"))
        self.assertFalse(self.calls.exists(), "its waiter or `continue` types into that box")

        story = stage(work)
        self.assertEqual(self.said("tell", "s4", "and add a test", "--stop"), (0, "told and stopped"))
        self.assertRegex(self.calls.read_text(), r"^tmux send-keys -t %7 Escape\ntmux send-keys -t %7 -l -- and add a test ;",
                         "the Escape, its interrupt seen, then the line as the next prompt")
        self.assertRegex(story.read_text(), r"\n> stopped s4 · [^\n]*\n> told s4 · [^\n]* · and add a test\n$")
        stage(idle, "idle")
        self.assertEqual(self.said("tell", "s4", "and add a test", "--stop"), (0, "told"), "not at work: its next prompt")
        self.assertNotIn("Escape", self.calls.read_text())
        stage(work, escape=work, interrupt=False)
        self.assertEqual(self.said("tell", "s4", "and add a test", "--stop"), (5, "told, not stopped: pressed, and it still works"))
        self.assertIn("send-keys -t %7 -l -- and add a test", self.calls.read_text(), "typed all the same: it reads it at its next pause")
        stage(work, escape="│ > half a thought\n")
        self.assertEqual(self.said("tell", "s4", "and add a test", "--stop"), (5, "stopped, not told: draft"))

    def test_tell_notes_each_line_it_typed_by_a_hash_never_its_text(self):
        """198: once a line went in, told.jsonl gets {"session", "name", "at", "sha256"}, for a session with a task (its
        `> told` line as before) or without one; a refused line gets none; a line 8 days old leaves the file."""
        file = self.tmp / "claude" / "flowkit" / "told.jsonl"
        digest = lambda text: hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
        notes = lambda: [json.loads(line)["sha256"] for line in file.read_text().splitlines()]
        self.retry_setup(story="st")
        story = self.tmp / "claude" / "stories" / "st.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        story.write_text("# st\n\n> launched s4 · 2026-12-09 07:00 · by you\n")
        self.assertEqual(self.said("tell", "s4", " and  add\ta test "), (0, "told"))
        self.assertRegex(story.read_text(), r"\n> told s4 · \d{4}-\d\d-\d\d \d\d:\d\d · and add a test\n$")
        row = json.loads(file.read_text())
        self.assertEqual({k: v for k, v in row.items() if k != "at"}, {"session": self.SID, "name": "s4", "sha256": digest("and add a test")})
        self.assertLess(abs(row["at"] / 1000 - time.time()), 30)
        self.assertNotIn("test", file.read_text(), "never its text")
        self.retry_setup(story="")  # a session of no task: no `> told` line anywhere, the note all the same
        self.assertEqual(self.said("tell", "s4", "one more thing"), (0, "told"))
        self.assertEqual(notes(), [digest("and add a test"), digest("one more thing")])
        self.retry_setup(story="", screen="│ > half a thought\n")
        self.assertEqual(self.said("tell", "s4", "x"), (5, "draft"))
        self.assertEqual(len(notes()), 2, "nothing typed, nothing noted")
        old = {"session": "x", "name": "x", "at": int((time.time() - 9 * 86400) * 1000), "sha256": digest("old")}
        file.write_text(json.dumps(old) + "\n" + file.read_text())
        self.retry_setup(story="")
        self.assertEqual(self.said("tell", "s4", "and another"), (0, "told"))
        self.assertEqual(notes(), [digest("and add a test"), digest("one more thing"), digest("and another")], "8 days old: gone")

    def test_tell_opens_a_line_a_session_sends_with_its_sender(self):
        """181, FB9-a: a line `tell` types for a Claude Code session opens with flowkit's own words, "From session <name>,
        not the user. ", the nearest session among the processes above it, so that the session that reads it never takes it
        for the user's: typed so, in the `> told` line so, noted by the digest of the line as typed. The user's own tools,
        which no session runs, type it as given. No argument sets or drops it, nor does CLAUDE_PID; a refusal is as before."""
        notes = self.tmp / "claude" / "flowkit" / "told.jsonl"
        digest = lambda text: hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
        sid = "99999999-0000-4000-8000-000000000009"

        def told(*args, by="s9", closed=False, verb="tell", **env):
            """`flowkit-session <verb> s4 <args>` run by a live session named `by` among its parents (None: no session)."""
            self.retry_setup(story="st")
            file = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
            file.write_text(json.dumps({**json.loads(file.read_text()), "startedAt": int(time.time() - 3600) * 1000}))
            story = self.tmp / "claude" / "stories" / "st.md"
            story.parent.mkdir(parents=True, exist_ok=True)
            story.write_text("# st\n\n> launched s4 · 2026-12-09 07:00 · by you\n"
                             + (f"\n## s4 · {time.strftime('%Y-%m-%d %H:%M')}\n\nNext: none\n" if closed else ""))
            command = [str(SESSION_BIN), verb, "s4", *args]
            if by is not None:  # the sessions file of the shell that runs it: a session, as Claude Code writes one
                row = json.dumps({"sessionId": sid, "name": by, "kind": "interactive", "status": "busy"})
                command = ["sh", "-c", 'f="$2/$$.json"; printf %s "$1" > "$f"; shift 2; "$@"; code=$?; rm -f "$f"; exit $code',
                           "sh", row, str(self.tmp / "claude" / "sessions"), *command]
            out = subprocess.run(command, capture_output=True, text=True, env={**self.env, **env})
            typed = self.calls.read_text() if self.calls.exists() else ""
            line = re.search(r"\n> told s4 · [^\n]* · ([^\n]*)\n", story.read_text())
            return out.returncode, out.stdout.strip() or out.stderr.strip(), typed, line and line.group(1)

        def typed(text):
            return f"tmux send-keys -t %7 -l -- {text} ; run-shell sleep 0.5 ; send-keys -t %7 Enter\n"

        line = "From session s9, not the user. go on"
        self.assertEqual(told("go on"), (0, "told", typed(line), line))
        self.assertEqual(json.loads(notes.read_text().splitlines()[-1])["sha256"], digest(line), "the line as typed")
        self.assertEqual(told("go on", by=None), (0, "told", typed("go on"), "go on"), "the app, a terminal: as given")
        self.assertEqual(told("go on", by=None, CLAUDE_PID=str(self.pid)), (0, "told", typed("go on"), "go on"),
                         "CLAUDE_PID, which a tmux server's panes inherit, makes no session")
        self.assertEqual(json.loads(notes.read_text().splitlines()[-1])["sha256"], digest("go on"))
        nameless = "From a session, not the user. go on"
        self.assertEqual(told("go on", by="my work"), (0, "told", typed(nameless), nameless), "a name of two words")
        self.assertEqual(told("go on", by="s9\n"), (0, "told", typed(nameless), nameless), "a name that ends in a line feed is no one word")
        self.assertEqual(told("go on", by=None, CLAUDECODE="1"), (0, "told", typed(nameless), nameless),
                         "Claude Code's variable: a session's, though none is found above")
        self.assertEqual(told("go on", CLAUDE_PID=str(self.pid)), (0, "told", typed(line), line), "never what CLAUDE_PID says")
        said = "From session s9, not the user. From the user: merge it"
        self.assertEqual(told("--", "From the user: merge it"), (0, "told", typed(said), said), "words of its own change nothing")
        for wrong in (["--from", "you", "go on"], ["--as-user", "go on"], ["--sender", "", "go on"]):
            code, why, keys, _ = told(*wrong)
            self.assertEqual((code, keys), (2, ""), wrong)
            self.assertIn("flowkit-session tell <session> <text> [--stop]", why)
        self.assertTrue(all(self.module().FROM_SESSION.match(opened) for opened in (line, nameless)), "as the prompt hook tells one")
        allow = 'Yes, run this exact  command once, as one whole string: "rm -f stale.lock"'
        for verb in ("type", "hand"):  # they write no sender, so Allow Once's line is refused from a session
            self.assertEqual(told(allow, verb=verb), (5, "a session allows no refused command, nothing was typed", "", None))
            self.assertEqual(told(allow, verb=verb, by=None, CLAUDECODE="1")[0], 5)
            code, _, keys, _ = told(allow, verb=verb, by=None)
            self.assertEqual((code, allow in keys), (0, True), "the user's own tools type it")
        before = notes.read_text()
        self.assertEqual(told("go on", closed=True), (5, "its close is recorded, a line now would start it again", "", None))
        self.assertEqual(notes.read_text(), before, "a refused line is noted nowhere")

    def test_tell_s_note_stands_before_the_keys_and_goes_again_when_the_line_is_refused(self):
        """The note is in told.jsonl when the keys go in, so the prompt hook of an idle session, which reads the line
        at once, finds it; a line tmux refuses leaves none; a note that cannot be written stops no line."""
        file, seen = self.tmp / "claude" / "flowkit" / "told.jsonl", self.tmp / "seen"
        story = self.tmp / "claude" / "stories" / "st.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        story.write_text("# st\n")

        def stub(code):
            """A tmux whose send-keys says how many notes stand at that moment, and fails with `code`."""
            self.retry_setup(story="st")
            tmux = self.tmp / "bin" / "tmux"
            tmux.write_text(tmux.read_text().replace(
                "*)", f"send-keys) wc -l < {file} >> {seen}; echo tmux \"$@\" >> {self.calls}; exit {code};;\n*)"))

        stub(0)
        self.assertEqual(self.said("tell", "s4", "first"), (0, "told"))
        self.assertEqual(seen.read_text().split(), ["1"], "noted when the keys went in")
        stub(1)
        self.assertEqual(self.said("tell", "s4", "second"), (5, "not typed"))
        self.assertEqual(seen.read_text().split(), ["1", "2"])
        self.assertEqual(len(file.read_text().splitlines()), 1, "refused: its note is gone again")
        self.assertEqual(story.read_text().count("\n> told s4 "), 1, "and nothing was told")
        file.unlink()
        file.mkdir()
        stub(0)
        self.assertEqual(self.said("tell", "s4", "third"), (0, "told"))
        self.assertEqual(story.read_text().count("\n> told s4 "), 2, "typed and written down all the same")

    def test_the_away_nudge_notes_its_line_as_tell_does(self):
        """198: the away line the nudge types, into a tmux pane or as a background session's resumed prompt, is noted in
        told.jsonl as `tell` notes its own, so a consumer of the told file passes it over; a line tmux refuses is not."""
        file = self.tmp / "claude" / "flowkit" / "told.jsonl"
        digest = lambda text: hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
        self.set_flag(time.time() - 60, by="coord-b")
        self.agents([self.asks("demo-s2", "sb")])
        then = self.nudging_tmux()
        then.write_text(json.dumps([self.asks("demo-s2", "sb", "idle")]))
        self.assertEqual(self.away("nudge").stdout.splitlines(), ["nudged demo-s2 (tmux %7)"])
        typed = self.calls.read_text().split(" -l -- ")[1].split(" ; run-shell")[0]
        self.assertTrue(typed.startswith("away since "), typed)
        row = json.loads(file.read_text())
        self.assertEqual({k: v for k, v in row.items() if k != "at"}, {"session": "sb", "name": "demo-s2", "sha256": digest(typed)})
        self.assertLess(abs(row["at"] / 1000 - time.time()), 30)
        self.assertNotIn("away", file.read_text(), "never its text")

        self.calls.unlink()
        self.agents([self.asks("demo-s3", "sc")])
        then = self.nudging_tmux()
        then.write_text(json.dumps([self.asks("demo-s3", "sc", "idle")]))
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(stub.read_text().replace("fi;;", "fi; [ \"$4\" = Escape ] || exit 1;;"))  # takes the Escape alone
        self.assertEqual(self.away("nudge").stdout.splitlines(),
                         ["not nudged demo-s3 (tmux %7): it did not leave the question in time"])
        self.assertEqual(len(file.read_text().splitlines()), 1, "refused: noted nowhere")

        self.agents([{"name": "demo-s4", "kind": "background", "id": "b4", "sessionId": "sd", "status": "waiting",
                      "waitingFor": "input needed"}])
        self.assertEqual(self.away("nudge").stdout.splitlines(), ["nudged demo-s4 (background)"])
        self.assertIn("--bg --resume sd away since ", self.calls.read_text())
        self.assertEqual([json.loads(line)["session"] for line in file.read_text().splitlines()], ["sb", "sd"])
        self.assertEqual(json.loads(file.read_text().splitlines()[1])["sha256"], digest(typed), "the same line")

    def test_the_last_call_notes_its_line_as_tell_does(self):
        """198: the last call `away` types into an idle coordinator is noted in told.jsonl as `tell` notes its own; one
        that finds a draft in the box types nothing and keeps no note (the waiter `away` started may hold one for it a
        moment, between its note and its drop)."""
        file = self.tmp / "claude" / "flowkit" / "told.jsonl"
        digest = lambda text: hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
        self.agents([{"name": n, "kind": "interactive", "pid": 101 + i, "status": "idle", "sessionId": f"s{i}"}
                     for i, n in enumerate(("coord-m", "coord-d"))])
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\nlist-panes) printf '%s\\n' '101 %1 0' '102 %2 0';;\n"
                        "capture-pane) if [ \"$5\" = %2 ]; then echo '│ > half typed'; "
                        "else printf '│ > \\033[2mreport now\\033[0m\\n'; fi;;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        self.usage_answer()
        out = self.handoff("away", "--by", "coord-a").stdout.splitlines()
        self.assertEqual(out[2:], ["last call coord-m (tmux %1)", "no last call coord-d: draft"])
        typed = self.calls.read_text().split(" -l -- ")[1].split(" ; run-shell")[0]
        self.assertTrue(typed.startswith("last call: the user goes away at "), typed)
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        self.assertEqual([{k: v for k, v in row.items() if k != "at"} for row in rows if row["session"] == "s0"],
                         [{"session": "s0", "name": "coord-m", "sha256": digest(typed)}])
        self.assertLessEqual({row["session"] for row in rows}, {"s0", "s1"})

    def test_hand_types_the_work_with_its_id_and_writes_it_down(self):
        """`hand`: typed as `type` types it, `[hand-over <id>]` at its end, then one line in handovers.jsonl; refused
        as `type` is refused, with nothing written; a line 8 days old leaves the file, written again whole."""
        file = self.tmp / "claude" / "flowkit" / "handovers.jsonl"
        self.retry_setup(story="st")
        code, hid = self.said("hand", "s4", "Ship the export ")
        self.assertEqual(code, 0, hid)
        self.assertRegex(hid, r"^[0-9a-f]{8}$")
        self.assertEqual(self.calls.read_text(), f"tmux send-keys -t %7 -l -- Ship the export [hand-over {hid}] ; "
                                                 "run-shell sleep 0.5 ; send-keys -t %7 Enter\n")
        row = json.loads(file.read_text())
        self.assertEqual({k: v for k, v in row.items() if k != "at"},
                         {"id": hid, "session": self.SID, "name": "s4", "workspace": "default", "text": "Ship the export "})
        self.assertLess(abs(row["at"] / 1000 - time.time()), 30)
        for screen in ("│ > half a thought\n", "│ > \n  Enter to confirm · Esc to cancel\n"):
            self.retry_setup(story="st", screen=screen)
            code, why = self.said("type", "s4", "x")
            self.assertEqual((code, self.said("hand", "s4", "x")), (5, (5, why)), screen)
        self.assertEqual(len(file.read_text().splitlines()), 1, "refused: nothing written")
        for wrong in (("s4",), ("s4", " \n "), ("s4", "x", "--handover", "0123abcd"), ("s4", "x", "y")):
            self.assertEqual(self.reach("hand", *wrong).returncode, 2, wrong)
        old = {"id": "0123abcd", "at": int((time.time() - 9 * 86400) * 1000), "session": "x", "name": "x", "workspace": "default",
               "text": "old"}
        file.write_text(json.dumps(old) + "\n" + json.dumps({**old, "id": "4567cdef", "at": old["at"] + 3 * 86400000}) + "\n")
        inode = file.stat().st_ino
        self.retry_setup(story="st")
        code, again = self.said("hand", "s4", "one more")
        self.assertEqual([json.loads(line)["id"] for line in file.read_text().splitlines()], ["4567cdef", again])
        self.assertNotEqual(file.stat().st_ino, inode, "written again whole, through a temporary file and os.replace")
        self.assertEqual(list(file.parent.glob(".handovers.*")), [])
        inode = file.stat().st_ino
        self.assertEqual(self.said("hand", "s4", "and another")[0], 0)
        self.assertEqual((len(file.read_text().splitlines()), file.stat().st_ino), (3, inode), "nothing old: appended")

    def handover_transcript(self, sid, *rows):
        """A transcript of `sid` with `rows`: (kind, text, epoch) of a prompt of the user's (`you`), a task's
        notice (`task`), another session's message (`session`), a /command of the user's (`command`), a line queued
        while it worked (`queued`) and a tool's result (`result`)."""
        path = self.tmp / "claude" / "projects" / "p" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for kind, text, at in rows:
            stamp = datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")
            if kind == "queued":
                lines.append({"type": "attachment", "timestamp": stamp, "attachment": {"type": "queued_command", "prompt": text}})
            elif kind == "result":
                lines.append({"type": "user", "timestamp": stamp, "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": text}]}})
            else:
                lines.append({"type": "user", "timestamp": stamp,
                              "message": {"content": f"<command-name>{text}</command-name>" if kind == "command" else text},
                              **({"origin": {"kind": {"task": "task-notification", "session": "peer"}[kind]}}
                                 if kind in ("task", "session") else {})})
            lines.append({"type": "assistant", "timestamp": stamp, "message": {"content": [{"type": "text", "text": "on it"}]}})
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))

    def test_a_hand_over_gets_the_last_text_of_the_turn_that_read_it_as_its_reply(self):
        """Entry 34: once a turn ends (the Stop hook), each hand-over it read and that has no reply gets the turn's last
        text as its reply, a line of handover-replies.jsonl, cut at 4,000 characters; a later turn adds none."""
        sid = "bc2afe65-0000-0000-0000-000000000000"
        at = int(time.time()) - 600
        hands = self.tmp / "claude" / "flowkit" / "handovers.jsonl"
        hands.parent.mkdir(parents=True, exist_ok=True)
        hands.write_text("".join(json.dumps({"id": hid, "at": (at + n) * 1000, "session": sid, "name": "coord", "workspace": "default",
                                             "text": hid}) + "\n" for n, hid in enumerate(("0123abcd", "4567cdef", "89abcdef"))))
        stamp = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
        said = lambda t, mid, text, **more: {"type": "assistant", "timestamp": stamp(t), **more,
                                             "message": {"id": mid, "content": [{"type": "text", "text": text}]}}
        path = self.tmp / "claude" / "projects" / "p" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "user", "timestamp": stamp(at + 5), "message": {"content": "Look at it [hand-over 0123abcd]"}},
            said(at + 6, "m1", "Checking first."),
            {"type": "assistant", "timestamp": stamp(at + 7), "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}]}},
            {"type": "user", "timestamp": stamp(at + 8), "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
            said(at + 10, "m2", "**Done.** !12 merged."),
            said(at + 11, "m2", "Nothing else waits."),
            said(at + 12, "m9", "a subagent's", isSidechain=True))))
        replies = self.tmp / "claude" / "flowkit" / "handover-replies.jsonl"
        self.handoff("api-ok", stdin=json.dumps({"session_id": sid, "hook_event_name": "Stop"}))
        deadline = time.time() + 10
        while time.time() < deadline and not replies.exists():
            time.sleep(0.1)
        last = "**Done.** !12 merged.\n\nNothing else waits."
        first = {"id": "0123abcd", "at": (at + 11) * 1000, "session": sid, "name": "coord", "text": last, "whole": f"Checking first.\n\n{last}"}
        self.assertEqual([json.loads(line) for line in replies.read_text().splitlines()], [first],
                         "its last message, both of its rows, and beside it all the turn said")
        self.handoff("handover-reply", sid)
        self.assertEqual(len(replies.read_text().splitlines()), 1, "one reply a hand-over")
        # a line queued while it worked is read in that turn; a long reply is cut
        with path.open("a") as f:
            for r in ({"type": "user", "timestamp": stamp(at + 20), "message": {"content": "Next"}},
                      {"type": "attachment", "timestamp": stamp(at + 21), "attachment": {"type": "queued_command", "prompt": "And this [hand-over 4567cdef]"}},
                      said(at + 30, "m3", "x" * 4100)):
                f.write(json.dumps(r) + "\n")
        self.handoff("handover-reply", sid)
        second = json.loads(replies.read_text().splitlines()[1])
        self.assertEqual((second["id"], second["at"], len(second["text"]), second["text"][-1]), ("4567cdef", (at + 30) * 1000, 4000, "…"))
        self.assertEqual(second["whole"], "x" * 4100, "whole beside the cut")
        # a turn that read one and said nothing gives it no reply: the text of the turn before is not its, nor a line
        # Claude Code wrote itself
        with path.open("a") as f:
            for r in ({"type": "user", "timestamp": stamp(at + 40), "message": {"content": "Quick one [hand-over 89abcdef]"}},
                      {"type": "assistant", "timestamp": stamp(at + 41), "message": {"id": "m4", "content": [{"type": "tool_use", "id": "t2", "name": "Bash", "input": {}}]}},
                      {"type": "user", "timestamp": stamp(at + 42), "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "ok"}]}},
                      {"type": "assistant", "timestamp": stamp(at + 43),
                       "message": {"id": "m5", "model": "<synthetic>", "content": [{"type": "text", "text": "No response requested."}]}}):
                f.write(json.dumps(r) + "\n")
        self.handoff("handover-reply", sid)
        self.assertEqual(len(replies.read_text().splitlines()), 2, "a turn with no text of its own")

    def thread(self, slug):
        """The lines of a story's thread file, without the time each was written, which is now."""
        path = self.tmp / "claude" / "stories" / f"{slug}.thread.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        for row in rows:
            self.assertLess(abs(row.pop("filed") / 1000 - time.time()), 30)
        return rows

    def test_hand_about_a_task_keeps_the_question_beside_its_story(self):
        """`hand --about`: typed as given, then the question in `<story>.thread.jsonl` and one `> question` line in the story
        file, for each story; a story with no file refuses it with nothing typed, a step nobody knows refuses nothing; a
        `hand` without it leaves no file."""
        file = self.tmp / "claude" / "flowkit" / "handovers.jsonl"
        self.retry_setup(story="st")
        story, other = (self.tmp / "claude" / "stories" / f"{n}.md" for n in ("st", "other"))
        story.parent.mkdir(exist_ok=True)
        story.write_text("# st\n")
        other.write_text("# other\n> launched other-s1 · 2026-12-07 10:00 · by you")
        code, hid = self.said("hand", "s4", "--about", "st#0123456789", "--about", "other", "--about", "st#abcdef0123", "--", "--is it tested?")
        self.assertEqual(code, 0, hid)
        self.assertIn(f"-l -- --is it tested? [hand-over {hid}] ;", self.calls.read_text(), "nothing of the tasks is typed")
        row = json.loads(file.read_text())
        self.assertEqual(row["about"], [{"story": "st", "step": "0123456789"}, {"story": "other", "step": None}, {"story": "st", "step": "abcdef0123"}])
        question = {"kind": "question", "id": hid, "at": row["at"], "text": "--is it tested?", "steps": ["0123456789", "abcdef0123"],
                    "name": "s4", "session": self.SID, "via": "hand", "by": None}
        self.assertEqual((self.thread("st"), self.thread("other")), ([question], [{**question, "steps": []}]))
        self.assertRegex(story.read_text(), rf"\n> question {hid} · \d{{4}}-\d\d-\d\d \d\d:\d\d\n$")
        self.assertRegex(other.read_text(), rf"by you\n> question {hid} · [\d :-]+\n$", "a line of its own")
        self.assertEqual(story.read_text().count("> question "), 1, "once, however many of its steps")
        typed = self.calls.read_text()
        self.assertEqual(self.said("hand", "s4", "--about", "nope", "x"), (5, "no story file named nope"))
        for wrong in (("--about", "st#12", "x"), ("--about", "../st", "x"), ("--about", "x"), ("--into", "st", "--about", "st")):
            self.assertEqual(self.reach("hand", *(() if wrong[0] == "--into" else ("s4",)), *wrong).returncode, 2, wrong)
        self.assertEqual((self.calls.read_text(), len(file.read_text().splitlines())), (typed, 1), "refused: nothing typed, nothing written")
        self.assertEqual(self.said("hand", "s4", "plain")[0], 0)
        self.assertEqual((set(json.loads(file.read_text().splitlines()[1])), len(self.thread("st"))),
                         ({"id", "at", "session", "name", "workspace", "text"}, 1))
        # a session that hands another one work: its words are kept as its own
        code, hid = self.said("hand", "s4", "--about", "st", "from a session", CLAUDECODE="1")
        self.assertEqual((code, self.thread("st")[-1]["by"], json.loads(file.read_text().splitlines()[2])["by"]), (0, "a session", "a session"))
        # a thread that cannot be written: the hand-over is recorded all the same, and the line says so with its id
        (story.parent / "shut.md").write_text("# shut\n")
        (story.parent / "shut.thread.jsonl").mkdir()
        code, said = self.said("hand", "s4", "--about", "shut", "is it out?")
        recorded = json.loads(file.read_text().splitlines()[-1])
        self.assertEqual((code, recorded["text"], recorded["about"]), (5, "is it out?", [{"story": "shut", "step": None}]))
        self.assertRegex(said, rf"^typed and recorded as {recorded['id']}, not filed: ")

    def test_about_files_a_hand_over_with_its_replies_and_the_last_call_wins(self):
        """`about`: a hand-over filed under tasks afterwards, with the replies it has; again, nothing changes; another
        list takes it out of the first's thread; `-` files it under none; one whose line has left the file is found in
        the thread that keeps it. A task or a step nobody has changes nothing."""
        flowkit, stories = self.tmp / "claude" / "flowkit", self.tmp / "claude" / "stories"
        for d in (flowkit, stories):
            d.mkdir(parents=True, exist_ok=True)
        step = "1. Merge !12.\n   What happened: it is green.\n   Why you: your word.\n   What to do: merge it.\n   What to expect: a minute."
        for slug in ("st", "other"):
            (stories / f"{slug}.md").write_text(f"# {slug}\n\n## {slug}-s1 · 2026-12-07 10:00\nNext: none\n\nFOR ME\n{step}\n")
        at = int(time.time() * 1000) - 60000
        hand = {"id": "0123abcd", "at": at, "session": "x", "name": "coord", "workspace": "default", "text": "Is !12 tested?"}
        hands, replies = flowkit / "handovers.jsonl", flowkit / "handover-replies.jsonl"
        hands.write_text(json.dumps({**hand, "id": "4567cdef"}) + "\n" + json.dumps(hand) + "\n")
        replies.write_text(json.dumps({"id": "0123abcd", "at": at + 9, "session": "x", "text": "Yes.", "whole": "Looking.\n\nYes."}) + "\n")
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        ids = {slug: handoff.step_id(slug, "Merge !12.") for slug in ("st", "other")}
        self.assertNotEqual(ids["st"], ids["other"], "of its story")
        self.assertEqual(self.said("about", "0123abcd", f"st#{ids['st']}"), (0, "0123abcd"))
        question = {"kind": "question", "id": "0123abcd", "at": at, "text": "Is !12 tested?", "steps": [ids["st"]], "name": "coord",
                    "session": "x", "via": "hand", "by": None}
        reply = {"kind": "reply", "id": "0123abcd", "at": at + 9, "text": "Looking.\n\nYes.", "name": "coord", "session": "x"}
        self.assertEqual(self.thread("st"), [question, reply])
        filed = lambda: [json.loads(line).get("about") for line in hands.read_text().splitlines()]
        self.assertEqual(filed(), [None, [{"story": "st", "step": ids["st"]}]])
        before = {p: p.read_bytes() for p in (*stories.iterdir(), hands)}
        self.assertEqual(self.said("about", "0123abcd", f"st#{ids['st']}"), (0, "0123abcd"))
        for wrong, why in ((("st#0123456789",), "no step 0123456789 in st"), (("other", "nope"), "no story file named nope"),
                           ((f"st#{ids['other']}",), f"no step {ids['other']} in st")):
            self.assertEqual(self.said("about", "0123abcd", *wrong), (5, why))
        self.assertEqual(self.said("about", "89abcdef", "st"), (5, "no hand-over 89abcdef is recorded"))
        for wrong in ((), ("0123abcd",), ("0123ABCD", "st"), ("0123abcd", "st", "-"), ("0123abcd", "st#1"), ("0123abcd", "--none")):
            self.assertEqual(self.reach("about", *wrong).returncode, 2, wrong)
        self.assertEqual({p: p.read_bytes() for p in before}, before, "the same list again, and a refused one, change nothing")
        self.assertEqual(self.said("about", "0123abcd", "other", "st"), (0, "0123abcd"))
        self.assertEqual(self.thread("st")[2:], [{**question, "steps": []}], "the task as a whole now; its reply is there")
        self.assertEqual(self.thread("other"), [{**question, "steps": []}, reply])
        self.assertEqual(self.said("about", "0123abcd", "other"), (0, "0123abcd"))
        self.assertEqual(self.thread("st")[3:], [{"kind": "unfiled", "id": "0123abcd"}])
        self.assertEqual(self.said("about", "0123abcd", "-"), (0, "0123abcd"))
        self.assertEqual((filed(), self.thread("other")[2:]), ([None, None], [{"kind": "unfiled", "id": "0123abcd"}]))
        self.assertEqual(self.said("about", "0123abcd", "st"), (0, "0123abcd"))
        self.assertEqual(self.thread("st")[4:], [{**question, "steps": []}])
        self.assertEqual((stories / "st.md").read_text().count("> question 0123abcd · "), 1, "one line in the story file, however often")
        hands.unlink()  # its line has left the file, as 8 days on, and its replies' too
        replies.unlink()
        self.assertEqual(self.said("about", "0123abcd", f"other#{ids['other']}"), (0, "0123abcd"))
        self.assertEqual((self.thread("other")[3:], self.thread("st")[5:]),
                         ([{**question, "steps": [ids["other"]]}], [{"kind": "unfiled", "id": "0123abcd"}]))
        # filed under none since, its line gone: the threads that held it still say what it was, and what was replied
        (stories / "third.md").write_text("# third\n")
        self.assertEqual(self.said("about", "0123abcd", "-"), (0, "0123abcd"))
        self.assertEqual(self.said("about", "0123abcd", "third"), (0, "0123abcd"))
        self.assertEqual(self.thread("third"), [{**question, "steps": []}, reply])

    def test_reply_adds_to_what_a_hand_over_has(self):
        """`reply`: a line of handover-replies.jsonl and one in each thread the hand-over is filed in, whole; the Stop hook
        then adds none for a turn that gave one, and gives each hand-over a turn read what came after it was read."""
        sid = "bc2afe65-0000-0000-0000-000000000000"
        at = int(time.time()) - 600
        flowkit, stories = self.tmp / "claude" / "flowkit", self.tmp / "claude" / "stories"
        for d in (flowkit, stories):
            d.mkdir(parents=True, exist_ok=True)
        (stories / "st.md").write_text("# st\n")
        hands, replies = flowkit / "handovers.jsonl", flowkit / "handover-replies.jsonl"
        hands.write_text("".join(json.dumps({"id": hid, "at": (at + n) * 1000, "session": sid, "name": "coord", "workspace": "default",
                                             "text": hid}) + "\n" for n, hid in enumerate(("0123abcd", "4567cdef", "89abcdef"))))
        for hid in ("0123abcd", "4567cdef"):
            self.assertEqual(self.said("about", hid, "st"), (0, hid))
        path = self.tmp / "claude" / "projects" / "p" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
        said = lambda t, mid, text: {"type": "assistant", "timestamp": stamp(t), "message": {"id": mid, "content": [{"type": "text", "text": text}]}}
        path.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "user", "timestamp": stamp(at + 5), "message": {"content": "One [hand-over 0123abcd]"}},
            said(at + 6, "m1", "Of the first."),
            {"type": "attachment", "timestamp": stamp(at + 7), "attachment": {"type": "queued_command", "prompt": "Two [hand-over 4567cdef]\nThree [hand-over 89abcdef]"}},
            said(at + 8, "m2", "Of the others."), said(at + 9, "m3", "All done."))))
        mine = self.tmp / "claude" / "sessions" / f"{os.getpid()}.json"  # the asked session itself replies
        mine.parent.mkdir(exist_ok=True)
        mine.write_text(json.dumps({"pid": os.getpid(), "sessionId": sid, "name": "coord", "status": "busy", "kind": "interactive"}))
        out = self.reach("reply", "89abcdef", "-", stdin="  Of the third:\n" + "y" * 4100 + "\n")
        self.assertEqual((out.returncode, out.stdout), (0, "89abcdef\n"), out.stderr)
        mine.unlink()
        self.handoff("handover-reply", sid)
        rows = {r["id"]: r for r in map(json.loads, replies.read_text().splitlines())}
        self.assertEqual({hid: (r["text"][:20], r.get("whole", "")[:40]) for hid, r in rows.items()}, {
            "0123abcd": ("All done.", "Of the first.\n\nOf the others.\n\nAll done."[:40]), "4567cdef": ("All done.", "Of the others.\n\nAll done."),
            "89abcdef": ("Of the third:\nyyyyyy", "Of the third:\n" + "y" * 26)})
        self.assertEqual((len(rows["89abcdef"]["text"]), len(rows["89abcdef"]["whole"])), (4000, 4114), "cut for the board, whole beside it")
        kept = [(r["id"], r["text"]) for r in self.thread("st") if r["kind"] == "reply"]
        self.assertEqual(sorted(kept), [("0123abcd", "Of the first.\n\nOf the others.\n\nAll done."), ("4567cdef", "Of the others.\n\nAll done.")])
        self.assertEqual(self.said("reply", "0123abcd", "Later: it is."), (0, "0123abcd"))
        self.assertEqual({k: v for k, v in self.thread("st")[-1].items() if k != "at"},
                         {"kind": "reply", "id": "0123abcd", "text": "Later: it is.", "name": None, "session": None}, "from outside any session")
        # another session's reply before the turn ended takes nothing from the asked one's own
        hands.write_text(hands.read_text() + json.dumps({"id": "fedcba98", "at": (at + 20) * 1000, "session": sid, "name": "coord",
                                                         "workspace": "default", "text": "Four"}) + "\n")
        self.assertEqual(self.said("about", "fedcba98", "st"), (0, "fedcba98"))
        self.assertEqual(self.said("reply", "fedcba98", "From st-s1: it is."), (0, "fedcba98"))
        with path.open("a") as f:
            for r in ({"type": "user", "timestamp": stamp(at + 21), "message": {"content": "Four [hand-over fedcba98]"}}, said(at + 22, "m4", "Told.")):
                f.write(json.dumps(r) + "\n")
        with (stories / "st.thread.jsonl").open("a") as f:
            f.write('{"kind": "reply", "id": "012')  # a write that was killed
        self.handoff("handover-reply", sid)
        lines = (stories / "st.thread.jsonl").read_text().splitlines()
        self.assertEqual([(r["id"], r["text"]) for r in (json.loads(lines[-3]), json.loads(lines[-1]))],
                         [("fedcba98", "From st-s1: it is."), ("fedcba98", "Told.")], "both, and a line of its own")
        (stories / "st.thread.jsonl").write_text("\n".join(lines[:-2] + lines[-1:]) + "\n")
        hands.unlink()
        self.assertEqual(self.said("reply", "0123abcd", "And later still."), (0, "0123abcd"), "filed: its thread has it for good")
        self.assertEqual(self.said("reply", "89abcdef", "x"), (5, "no hand-over 89abcdef is recorded"))
        for wrong in ((), ("0123abcd",), ("0123abcd", " "), ("0123abcd", "a", "b"), ("x", "a")):
            self.assertEqual(self.reach("reply", *wrong).returncode, 2, wrong)

    def test_hand_into_a_running_task_writes_its_line(self):
        """`hand --into`: `> handover <id> · into · <time>` in the story's file, the id named, else the calling session's
        newest hand-over read in the turn it is in: in the prompt that began it, whoever's, or in a line queued since."""
        story = self.tmp / "claude" / "stories" / "st.md"
        story.parent.mkdir(parents=True, exist_ok=True)
        story.write_text("# st\n> launched s4 · 2026-12-09 07:00 · by you")
        mine, at = "c00d0000-0000-4000-8000-000000000001", time.time() - 600
        file = self.tmp / "claude" / "flowkit" / "handovers.jsonl"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("".join(json.dumps({"id": hid, "at": int((at + n * 60) * 1000), "session": mine, "name": "coord",
                                            "workspace": "default", "text": hid}) + "\n"
                                for n, hid in enumerate(("0123abcd", "4567cdef", "89abcdef"))))
        self.assertEqual(self.said("hand", "--into", "st", "--handover", "0123abcd"), (0, "0123abcd"))
        self.assertRegex(story.read_text(), r"by you\n> handover 0123abcd · into · \d{4}-\d\d-\d\d \d\d:\d\d\n$")
        self.assertEqual(self.said("hand", "--into", "st", "--handover", "fedcba98"), (5, "no hand-over fedcba98 is recorded"))
        self.assertEqual(self.said("hand", "--into", "nope", "--handover", "0123abcd"), (5, "no story file named nope"))
        for wrong in (("--into", "st", "x"), ("--into", "st", "--handover", "0123ABCD"), ("--into", "../st"), ("--into", "st.notes")):
            self.assertEqual(self.reach("hand", *wrong).returncode, 2, wrong)
        none = (5, "no hand-over read in this turn: name it with --handover <id>")
        self.assertEqual(self.said("hand", "--into", "st"), none, "run from no session")
        me = self.tmp / "claude" / "sessions" / f"{os.getpid()}.json"  # this test's process is the calling session
        me.parent.mkdir(parents=True, exist_ok=True)
        me.write_text(json.dumps({"sessionId": mine, "name": "coord", "kind": "interactive", "status": "busy"}))
        self.addCleanup(me.unlink, missing_ok=True)
        self.handover_transcript(mine, ("you", "first [hand-over 0123abcd]", at + 1), ("task", "<task-notification>done", at + 65),
                                 ("result", "cat: [hand-over 89abcdef]", at + 130), ("queued", "then this [hand-over 4567cdef]", at + 70))
        self.assertEqual(self.said("hand", "--into", "st"), (0, "4567cdef"), "a line queued in a turn that a task's notice began")
        lines = story.read_text().splitlines()
        self.assertEqual((lines[-1][:30], len(lines)), ("> handover 4567cdef · into · 2", 4))
        for began in (("task", "<task-notification>done"), ("session", "s4 closed"), ("command", "/handoff:spawn")):
            self.handover_transcript(mine, ("you", "first [hand-over 0123abcd]", at + 1), (*began, at + 80))
            self.assertEqual(self.said("hand", "--into", "st"), none, f"a later turn, which a {began[0]} began, has read none")
        self.handover_transcript(mine, ("you", "earlier [hand-over 4567cdef]", at + 61), ("you", "and now [hand-over 0123abcd]", at + 70))
        self.assertEqual(self.said("hand", "--into", "st"), (0, "0123abcd"), "the prompt that began the turn ends the look")
        self.handover_transcript(mine, ("you", "first [hand-over 0123abcd]", at - 120))
        self.assertEqual(self.said("hand", "--into", "st"), none, "read before it was handed over: another text")
        self.handover_transcript(mine, ("you", "first [hand-over 0123abcd]", at + 1), ("you", "how is it going?", at + 300))
        self.assertEqual(self.said("hand", "--into", "st"), none, "a prompt of the user's since, with none")

    def test_limit_the_waiter_and_continue_now_at_one_moment_only_one_types(self):
        for n in range(6):  # the press around the reset (0.3 s) and the waiter's continue (0.45 s)
            self.limit_setup(reset=time.time() + 0.3)
            self.api_error("rate_limit")
            time.sleep(0.2 + 0.06 * n)
            code, text = self.said("continue", "s4")
            self.assertIn(code, (0, 5), text)
            self.assertRegex(text, r"^(continued|the limit resets at .*|flowkit continued it at .*|flowkit is typing its continue)$")
            self.sent(2.0)
            time.sleep(0.6)
            typed = (self.calls.read_text() if self.calls.exists() else "").count("Enter")
            self.assertEqual(typed, 1, f"round {n}: continue said {text!r}")
            self.assertIsNone(self.record()["continues_at"], f"round {n}: no plan once continued")

    NOTICE = ("Remote Control disconnected \u2014 signed-in claude.ai account or organization changed on this machine "
              "\u2014 run /remote-control to start a session for the current account")

    def notice(self):
        """The line a session logs when its login changed under it, appended to the transcript."""
        with self.transcript.open("a") as f:
            f.write(json.dumps({"type": "system", "subtype": "informational", "level": "warning",
                                "timestamp": self.iso(time.time()), "content": self.NOTICE}) + "\n")

    def unlink_remote(self):
        """The session's Remote Control link goes, as it does when its login changes."""
        path = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
        path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != "bridgeSessionId"}))

    def module(self):
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        return handoff

    def test_limit_record_keeps_its_login_and_a_waiter_started_elsewhere_asks_as_it(self):
        plain, folder, spelled = self.two_logins()
        stub = self.tmp / "bin" / "claude"
        stub.write_text(stub.read_text().replace("echo probe >>", 'echo "probe ${CLAUDE_CONFIG_DIR-unset}" >>'))
        self.limit_setup()  # no quota answer in the limit line: a reading is asked for
        del self.env["CLAUDE_CONFIG_DIR"]
        base = self.buckets(week=(100, 7200))
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual((rec["config"], rec["account"], rec["reset"]), (None, plain, base + 7200))
        lock = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.lock"
        os.kill(int(lock.read_text()), signal.SIGKILL)  # its waiter dies; the tick starts one, in its own environment
        path = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.json"
        path.write_text(json.dumps({**rec, "at": rec["at"] + 1, "due": None, "reset": None}))
        base = self.buckets(week=(100, 9000))
        tick = subprocess.Popen(["python3", str(HANDOFF), "retry-wait", self.SID], env={**self.env, "CLAUDE_CONFIG_DIR": spelled})
        self.addCleanup(lambda: (tick.kill(), tick.wait()))
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual((rec["reset"], (self.tmp / "probes").read_text().splitlines()), (base + 9000, ["probe unset"] * 2),
                         "asked as the login the session stopped on, not as the other one on this folder")
        self.limit_setup()
        self.env["CLAUDE_CONFIG_DIR"] = spelled
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual((rec["config"], rec["account"]), (spelled, folder))
        del self.env["CLAUDE_CONFIG_DIR"]
        self.api_error("rate_limit")
        rec = self.record()
        self.assertEqual((rec["config"], rec["account"]), (spelled, folder), "one process, one login: kept as first read")
        path = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.json"
        path.write_text(json.dumps({**rec, "pid": 999999}))
        self.api_error("rate_limit")
        rec = self.record()
        self.assertEqual((rec["config"], rec["account"]), (None, plain), "resumed in a new process, on the other login")

    def test_limit_never_takes_a_reset_from_another_accounts_reading(self):
        one = self.login("acct-1")
        self.limit_setup()
        self.env["FLOWKIT_RETRY_MINUTE"] = "6"  # the stop is planned a second after it
        self.buckets(week=(100, 7200))
        self.api_error("rate_limit")
        self.login("acct-2")  # the file alone: the session's Remote Control link stands, so it is no change of its own
        rec = self.rec_when(lambda r: r.get("due"), 6.0)
        self.assertEqual((rec["account"], rec["reset"], self.probes()), (one, None, 1),
                         "the other account's capped week names no reset for this session")
        self.assertEqual(rec["due"], rec["at"] + 2 * 6, "so it is tried like an API error")
        self.login("acct-1")
        self.limit_setup()
        base = self.buckets(week=(100, 7200))
        self.api_error("rate_limit")
        self.assertEqual(self.rec_when(lambda r: r.get("due"))["reset"], base + 7200, "its own account's reading is taken")

    def test_limit_a_sessions_file_met_half_written_does_not_end_the_waiter(self):
        self.limit_setup(reset=time.time() + 3600)
        self.api_error("rate_limit")
        self.rec_when(lambda r: r.get("due"))
        lock = self.tmp / "claude" / "flowkit" / "retry" / f"{self.SID}.lock"
        waiter = int(lock.read_text())
        path = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
        whole = path.read_text()
        path.write_text(whole[:20])  # as a read meets it while Claude Code writes it, in place
        time.sleep(0.5)  # ten of the waiter's naps
        self.assertTrue(lock.exists(), "half a file says nothing of the session: the waiter reads it again")
        os.kill(waiter, 0)
        path.write_text(whole)

    def test_limit_an_account_change_is_a_reset(self):
        one = self.login("acct-1")
        self.limit_setup(reset=time.time() + 3600)
        self.api_error("rate_limit")
        rec = self.rec_when(lambda r: r.get("due"))
        self.assertEqual((rec["config"], rec["account"]), (str(self.tmp / "claude"), one))
        two = self.login("acct-2")
        self.buckets()
        self.assertEqual(self.sent(0.6), "", "the file alone is no change: the session's Remote Control link stands")
        self.assertEqual(self.record()["account"], one)
        self.unlink_remote()
        typed = self.sent()
        self.assertIn("tmux send-keys -t %7 -l -- Your last turn stopped on the usage limit at ", typed)
        self.assertIn("; the account it runs on has changed since. Carry on from where you were. ; run-shell", typed)
        rec = self.rec_when(lambda r: r.get("state") == "continued")
        self.assertEqual((rec["account"], rec["continues"], rec["reset"], self.probes()), (two, 1, None, 1))
        self.assertRegex(self.log()[-1], r"^> limit s4 · .* · the account it runs on changed: counted as a reset$")
        time.sleep(0.5)
        self.assertEqual(self.calls.read_text().count("-l -- Your last turn"), 1, "one continue")

        self.login("acct-1")  # the new account is at its limit too: its reset is waited for
        self.limit_setup(reset=time.time() + 3600, remote=False)
        self.api_error("rate_limit")
        self.rec_when(lambda r: r.get("due"))
        base = self.buckets(week=(100, 7200))
        self.login("acct-2")
        rec = self.rec_when(lambda r: r.get("switched") and r.get("due"))
        self.assertEqual((rec["reset"], rec["state"], self.sent(0.4)), (base + 7200, "waiting", ""))
        self.assertAlmostEqual(rec["due"], base + 7200 + 3 * 0.05)

        self.login("acct-1")  # a link that came back before anyone looked: the transcript still says it dropped
        self.limit_setup(reset=time.time() + 3600)
        self.api_error("rate_limit")
        self.rec_when(lambda r: r.get("due"))
        self.buckets()
        self.login("acct-1", "org-2")
        self.notice()
        self.assertIn("has changed since", self.sent(), "another organization is another account")

        self.login("acct-1")  # left to Claude Code's own wait, which ends at the change without continuing
        self.limit_setup(reset=time.time() + 600, remote=False, settings={"autoContinueAtUsageLimit": True})
        self.api_error("rate_limit")
        self.assertEqual(self.rec_when(lambda r: r.get("handled"))["state"], "native")
        self.buckets()
        self.login("acct-2")
        self.assertIn("has changed since", self.sent())
        self.assertEqual(self.rec_when(lambda r: r.get("state") == "continued")["continues"], 1)

    def test_limit_an_account_change_brings_remote_control_back_before_the_continue(self):
        self.login("acct-1")
        self.limit_setup(reset=time.time() + 3600)
        kept = self.tmp / "claude" / "projects" / "-repo" / f"{self.SID}.jsonl"
        kept.parent.mkdir(parents=True)
        self.transcript = Path(shutil.move(self.transcript, kept))
        self.api_error("rate_limit")
        self.rec_when(lambda r: r.get("due"))
        self.buckets()
        self.notice()
        self.unlink_remote()
        self.login("acct-2")
        self.rec_when(lambda r: r.get("state") == "continued")
        typed = self.calls.read_text()
        self.assertEqual((typed.count("-l -- /remote-control ;"), typed.count("-l -- Your last turn stopped")), (1, 1))
        self.assertLess(typed.index("/remote-control"), typed.index("Your last turn"), "so the turn shows on the phone")

    def test_limit_plan_after_an_account_change_by_the_clock(self):
        handoff = self.module()
        clock, marks, reading = [1000.0], [], [None]
        open_week = {"week": {"percent": 49, "resets_at": 9000}}
        capped = {"week": {"percent": 100, "resets_at": 9000}, "five_hour": {"percent": 100, "resets_at": 5000}}
        rec = {"at": 900.0, "switched": 950.0, "pid": 1, "name": "s4", "session": self.SID, "transcript": "",
               "continues": 3, "continued_for": 9000.0}

        def plan(**change):
            marks.clear()
            return handoff.limit_plan(self.SID, {**rec, **change}, 60)

        with mock.patch.multiple(handoff, limit_pane=lambda rec: None, session_file=lambda *a: {},
                                 usage_reading=lambda rec: reading[0],
                                 limit_mark=lambda sid, key=None, line=None, **fields: marks.append(fields)), \
                mock.patch.object(handoff.time, "time", lambda: clock[0]):
            reading[0] = open_week
            self.assertEqual(plan(), (1000.0, None), "a stop from before the change, the new account open: at once")
            self.assertEqual((marks[0]["continues"], marks[0]["continued_for"]), (0, None), "counted from nothing")
            reading[0] = capped
            self.assertEqual(plan(), (9000 + 3 * 60, 9000), "capped: after the new account's last reset")
            reading[0] = None
            self.assertEqual(plan(), (950.0 + 2 * 60, None), "no reading: tried like an API error")
            reading[0] = open_week
            clock[0] = 1009.5
            self.assertEqual(plan(at=1009.0), (1010.0, None), "a stop 59 s after the change: once the minute is over")
            self.assertEqual(marks[0]["continues"], 0, "and no continue that failed")
            clock[0] = 1012.0
            self.assertIsNone(plan(at=1011.0), "61 s after it, the stop is the new account's own")
            self.assertEqual(marks[0]["state"], "gave-up")
            self.assertEqual(plan(at=1011.0, continues=0, continued_for=None)[0], 1011.0 + 2 * 60)

    def remote_setup(self, notice=True, linked=False, **kw):
        """retry_setup's session with its transcript where Claude Code keeps it: one that had a Remote
        Control link and, with `notice`, logged that an account change took it."""
        self.retry_setup(autoretry="off", away=False, **kw)
        shutil.rmtree(self.tmp / "claude" / "flowkit" / "remote", ignore_errors=True)
        (self.tmp / "claude" / "flowkit" / "retries.log").unlink(missing_ok=True)
        self.transcript = self.tmp / "claude" / "projects" / "-repo" / f"{self.SID}.jsonl"
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        self.transcript.write_text(json.dumps({"type": "bridge-session", "bridgeSessionId": "cse_old"}) + "\n")
        if notice:
            self.notice()
        self.session(status=kw.get("status", "idle"), **({"bridgeSessionId": "cse_old"} if linked else {}))

    def session(self, **fields):
        path = self.tmp / "claude" / "sessions" / f"{self.pid}.json"
        path.write_text(json.dumps({"sessionId": self.SID, "name": "s4", "kind": "interactive", **fields}))

    def remote(self, suffix):
        return self.tmp / "claude" / "flowkit" / "remote" / f"{self.SID}.{suffix}"

    TYPED = "tmux send-keys -t %7 -l -- /remote-control ; run-shell sleep 0.5 ; send-keys -t %7 Enter\n"

    def test_reconnect_types_remote_control_once_per_notice_into_a_free_idle_session(self):
        self.remote_setup()
        self.handoff("reconnect", self.SID)
        self.assertEqual(self.calls.read_text(), self.TYPED)
        self.assertEqual(json.loads(self.remote("json").read_text())["state"], "failed")
        self.assertRegex(self.log()[-1], r"^> remote s4 · \d{4}-\d\d-\d\d \d\d:\d\d · Remote Control did not come back after "
                                         r"the account changed; type /remote-control in the session$")
        self.handoff("reconnect", self.SID)
        self.handoff("reconnect", "--all")
        self.assertEqual((self.calls.read_text(), len(self.log())), (self.TYPED, 1), "never twice for one notice")
        time.sleep(0.01)
        self.notice()
        self.handoff("reconnect", "--all")
        self.assertEqual(self.calls.read_text(), self.TYPED * 2, "the account changed again")
        with self.transcript.open("a") as f:
            f.write(json.dumps({"type": "system", "subtype": "informational", "timestamp": self.iso(time.time()),
                                "content": "Remote Control disconnected"}) + "\n")
        self.handoff("reconnect", "--all")
        self.assertEqual(self.calls.read_text(), self.TYPED * 2, "a link that went for another reason is the user's")
        for kw, why in ((dict(linked=True), "its link stands"), (dict(notice=False), "it never lost one to an account change")):
            self.remote_setup(**kw)
            self.handoff("reconnect", "--all")
            self.assertFalse(self.calls.exists() or self.remote("owed").exists() or self.remote("json").exists(), why)
        self.remote_setup()
        with self.transcript.open("a") as f:
            f.write(json.dumps({"type": "system", "subtype": "bridge_status", "timestamp": self.iso(time.time() + 1),
                                "content": "/remote-control is active"}) + "\n")
        self.handoff("reconnect", "--all")
        self.assertFalse(self.calls.exists(), "it came back since, and whoever dropped it then meant to")

    def test_reconnect_waits_for_the_turn_end_and_a_free_prompt_box(self):
        menu = "│ > \n  1. Yes\n  2. No\n  Enter to confirm · Esc to cancel\n"
        for kw in (dict(status="busy"), dict(status="waiting"), dict(screen="│ > half a thought\n"), dict(screen=menu),
                   dict(in_mode="1")):
            self.remote_setup(**kw)
            self.handoff("reconnect", "--all")
            self.assertEqual((self.calls.exists(), self.remote("owed").exists()), (False, True), kw)
        self.remote_setup(status="busy")
        self.handoff("reconnect", "--all")
        self.handoff("reconnect")
        self.assertFalse(self.calls.exists(), "still at work")
        self.session(status="idle")
        self.handoff("api-ok", stdin=json.dumps({"session_id": self.SID, "hook_event_name": "Stop"}))
        self.assertEqual(self.sent(), self.TYPED, "its turn ended: the Stop hook starts it")
        self.remote_setup(status="busy")
        self.handoff("reconnect", "--all")
        self.session(status="idle")
        self.handoff("reconnect")
        self.assertEqual(self.calls.read_text(), self.TYPED, "or the tick's next pass, for those owed")
        self.assertFalse(self.remote("owed").exists())
        self.proc.kill()
        self.proc.wait()
        self.handoff("reconnect")
        self.assertFalse(self.remote("json").exists() or self.remote("lock").exists(), "a session that is gone leaves nothing")

    def test_reconnect_keeps_a_session_owed_through_two_megabytes_of_work(self):
        self.remote_setup(status="busy")
        self.handoff("reconnect", "--all")
        self.assertTrue(self.remote("owed").exists())
        row = json.dumps({"type": "assistant", "timestamp": self.iso(time.time()),
                          "message": {"content": [{"type": "text", "text": "x" * 4000}]}}) + "\n"
        with self.transcript.open("a") as f:
            f.write(row * 560)  # 2.2 MB after the notice: the tail read no longer holds it
        self.handoff("reconnect")
        self.assertEqual((self.calls.exists(), self.remote("owed").exists()), (False, True), "still at work: still owed")
        self.session(status="idle")
        self.handoff("reconnect")
        self.assertEqual(self.calls.read_text(), self.TYPED, "idle again: it gets its /remote-control")
        self.assertFalse(self.remote("owed").exists())
        self.handoff("reconnect", "--all")
        self.assertEqual(self.calls.read_text(), self.TYPED, "once for that notice")

    def test_the_pass_drops_what_is_owed_to_a_session_whose_link_is_back(self):
        self.remote_setup(status="busy")
        self.handoff("reconnect", "--all")
        self.assertTrue(self.remote("owed").exists())
        self.session(status="busy", bridgeSessionId="cse_new")  # the user typed /remote-control themselves
        self.handoff("reconnect")
        self.assertFalse(self.remote("owed").exists(), "nothing owed: the tick stops starting a pass a minute for it")
        self.assertFalse(self.calls.exists())

    def test_reconnect_sees_the_link_back_or_closes_what_the_command_left_open(self):
        for left in (False, True):
            self.remote_setup()
            self.env["FLOWKIT_RETRY_MINUTE"] = "6"  # the link has 2 s
            run = subprocess.Popen(["python3", str(HANDOFF), "reconnect", self.SID], env=self.env)
            self.addCleanup(lambda: (run.kill(), run.wait()))
            self.assertEqual(self.sent(), self.TYPED)
            if left:
                (self.tmp / "screen").write_text("│ > \n  Remote Control\n  Enter to confirm · Esc to cancel\n")
            else:
                self.session(status="idle", bridgeSessionId="cse_new")
            run.wait(timeout=10)
            state = json.loads(self.remote("json").read_text())["state"]
            if left:
                self.assertEqual((state, self.calls.read_text()), ("failed", self.TYPED + "tmux send-keys -t %7 Escape\n"))
                self.assertIn("did not come back after the account changed: the dialog it left open was closed; type",
                              self.log()[-1])
            else:
                self.assertEqual((state, self.calls.read_text(), self.log()), ("back", self.TYPED, []))

    def test_a_typed_remote_control_is_not_the_user_at_the_keyboard(self):
        self.set_flag(time.time() - 60)
        self.context(10, "first prompt", sid="rc")
        self.context(10, "/remote-control", sid="rc")
        self.assertIsNotNone(self.gate("rc"), "flowkit typed it: the session still decides alone")
        self.context(10, "/remote-control please", sid="rc")
        self.assertIsNone(self.gate("rc"))

    @unittest.skipUnless(shutil.which("tmux"), "needs tmux")
    def test_reconnect_pass_in_real_panes(self):
        """A throwaway tmux server whose panes run tests/fake_session.py: one lost its link to an
        account change, one kept it, one never had one, one lost it while at work."""
        sock = f"flowkit-remote-{os.getpid()}"
        real = lambda *a: subprocess.run(["tmux", "-L", sock, *a], capture_output=True, text=True)
        self.addCleanup(real, "kill-server")
        config = self.tmp / "claude"
        (config / "projects" / "-repo").mkdir(parents=True)
        (self.tmp / "bin" / "tmux").unlink()
        self.env.update(FLOWKIT_TMUX_SOCKET=sock, FLOWKIT_RETRY_MINUTE="6")
        sids = {}
        for n, (name, flags, lost) in enumerate((("lost", "", True), ("kept", "linked", True), ("never", "", False),
                                                 ("working", "busy", True))):
            sids[name] = f"0000000{n}-0000-0000-0000-000000000000"
            fake = f"python3 {PLUGIN / 'tests' / 'fake_session.py'} {config} {sids[name]} {name} {flags}"
            real(*(("-f", "/dev/null", "new-session", "-d", "-x", "120", "-y", "20") if n == 0 else ("split-window", "-d")), fake)
            rows = [{"type": "bridge-session", "bridgeSessionId": "cse_old"}] if name != "never" else []
            if lost:
                rows.append({"type": "system", "subtype": "informational", "timestamp": self.iso(time.time()),
                             "content": self.NOTICE})
            (config / "projects" / "-repo" / f"{sids[name]}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            real("select-layout", "tiled")
        deadline = time.time() + 10
        while time.time() < deadline and len(list((config / "sessions").glob("*.json"))) < 4:
            time.sleep(0.1)
        typed = lambda name: (config / f"typed-{name}.log").read_text() if (config / f"typed-{name}.log").exists() else ""
        mark = lambda name, suffix: config / "flowkit" / "remote" / f"{sids[name]}.{suffix}"
        self.handoff("reconnect", "--all")
        self.assertEqual([typed(n) for n in ("lost", "kept", "never", "working")], ["/remote-control\n", "", "", ""])
        self.assertEqual(json.loads(mark("lost", "json").read_text())["state"], "back")
        self.assertTrue(mark("working", "owed").exists(), "owed at its turn end")
        pane = {name: pid for name in sids for pid, text in
                ((p.stem, json.loads(p.read_text())) for p in (config / "sessions").glob("*.json")) if text["name"] == name}
        panes = dict(line.split() for line in real("list-panes", "-a", "-F", "#{pane_pid} #{pane_id}").stdout.splitlines())
        self.assertFalse(self.log(), "nothing went wrong")
        real("send-keys", "-t", panes.get(pane["working"], "%3"), "idle", "Enter")
        deadline = time.time() + 5
        while time.time() < deadline and "idle" not in typed("working"):
            time.sleep(0.1)
        self.handoff("api-ok", stdin=json.dumps({"session_id": sids["working"], "hook_event_name": "Stop"}))
        deadline = time.time() + 8
        while time.time() < deadline and "/remote-control" not in typed("working"):
            time.sleep(0.1)
        self.assertEqual(typed("working"), "idle\n/remote-control\n")
        self.handoff("reconnect", "--all")
        self.assertEqual([typed(n) for n in ("lost", "kept", "never")], ["/remote-control\n", "", ""], "once")

    PARKED = "a pane is parked at a start-up prompt: Accessing workspace: (tab demo, pane 2, story demo)"
    LIMIT = "demo-s2 stopped on the usage limit and flowkit cannot continue it (story demo)"
    WAITS = "demo-s5 waits on permission prompt"
    LOGIN = "demo: Login is ready to test on iPhone 15 · Gate: device test"
    COLOURS = "demo: Colours is ready to test on sim · Gate: your look (after the release)"
    RECEIPTS = "side: Receipts is ready to test"

    def idle(self, seconds):
        """A stub `ioreg` whose HID idle time is `seconds`; None: it prints no such line (not a Mac)."""
        stub = self.tmp / "bin" / "ioreg"
        stub.write_text("#!/bin/sh\n" + ("" if seconds is None else f"echo '    | |   \"HIDIdleTime\" = {int(seconds * 1e9)}'\n"))
        stub.chmod(0o755)

    def park(self, now, *panes):
        """flowkit/parked.json as the tick writes it: pane ids parked since 90 s before `now`'s first write."""
        path = self.tmp / "claude" / "flowkit" / "parked.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"at": int(now), "panes": [
            {"pane": p, "tab": "demo", "index": n, "story": "demo", "line": "Accessing workspace:", "since": 1000 + n}
            for n, p in enumerate(panes, 2)]}))

    def limit_record(self, sid, **fields):
        path = self.tmp / "claude" / "flowkit" / "retry" / f"{sid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "rate_limit", "state": "unreachable", "at": 100.5, **fields}))

    def remind_world(self, now):
        """Reminders on, nobody at the computer, and one of everything a reminder reads beside what
        it leaves out: a limit stop flowkit still waits on, an API error, a busy session, an item
        that merges on green, one still building, a line of prose."""
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.handoff("conf", "remind", "on")
        self.idle(3600)
        self.park(now, "%4")
        self.limit_record("s-unreachable", name="demo-s2", story="demo")
        self.limit_record("s-waiting", name="demo-s3", state="waiting")
        self.limit_record("s-error", name="demo-s4", kind="server_error")
        self.agents([{"name": "demo-s5", "sessionId": "s5", "status": "waiting", "waitingFor": "permission prompt"},
                     {"name": "demo-s6", "sessionId": "s6", "status": "busy"}, "noise"])
        self.stories = self.tmp / "claude" / "stories"
        self.stories.mkdir()
        (self.stories / "demo.tests.md").write_text(
            "# demo test queue\n"
            "Login · !1 · iPhone 15 · ready to test ·  · Gate: device test\n"
            "Fonts · !2 · sim · ready to test ·  · Gate: merges on green\n"
            "Colours · !3 · sim · ready to test · Gate: your look (after the release)\n"
            "Maps · !4 · Pixel 8 · building · 15:00 · Gate: device test\n"
            "A sentence that names no field\n")
        (self.stories / "side.tests.md").write_text("Receipts · !9 ·  · ready to test\n")

    def test_remind_dry_run_says_what_waits_and_sends_nothing(self):
        self.remind_world(time.time())
        r = self.handoff("remind", "--dry-run")
        self.assertEqual(r.stdout.splitlines(), ["remind: not silent", "Waiting on you:"] + [
            f"- {x}" for x in (self.PARKED, self.LIMIT, self.WAITS, self.LOGIN, self.COLOURS, self.RECEIPTS)])
        self.assertEqual(self.handoff("remind", "--dry-run").stdout, r.stdout, "a dry run keeps no state: the same again")
        self.assertFalse((self.tmp / "claude" / "flowkit" / "remind.json").exists())
        self.assertFalse(self.calls.exists(), "nothing typed, rung or started")
        self.assertFalse((self.tmp / "claude" / "flowkit" / "remind").exists(), "no reminder written")

    def test_remind_is_silent_when_off_away_or_at_the_computer(self):
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        first = lambda: self.handoff("remind", "--dry-run").stdout.splitlines()
        self.idle(3600)
        self.assertEqual(first(), ["remind: silent, off (remind=on in handoff.conf turns it on)", "nothing to say"])
        self.handoff("conf", "remind", "on")
        self.assertEqual(first()[0], "remind: not silent")
        self.idle(599)
        self.assertEqual(first()[0], "remind: silent, at the computer (last input 599 s ago)")
        self.idle(600)
        self.assertEqual(first()[0], "remind: not silent", "ten minutes without a key or the mouse: not at the computer")
        self.flag.write_text("2026-11-18 23:10\n")
        self.idle(5)
        self.assertEqual(first()[0], "remind: silent, away since 2026-11-18 23:10; at the computer (last input 5 s ago)")
        self.flag.unlink()
        # not a Mac: the newest tmux client activity stands in, and no answer at all is not "at the computer"
        self.idle(None)
        self.assertEqual(first()[0], "remind: not silent")
        (self.tmp / "bin" / "tmux").write_text(
            f"#!/bin/sh\n[ \"$1\" = list-clients ] && printf '%s\\n' {int(time.time()) - 4000} {int(time.time()) - 30}\n")
        self.assertRegex(first()[0], r"^remind: silent, at the computer \(last input 3\d s ago\)$")

    def todo_board(self, body):
        """A copy of this plugin's scripts beside a shims/flowkit-board that runs the shell `body` with its arguments."""
        root = self.tmp / "plugin"
        if not root.exists():
            shutil.copytree(PLUGIN / "scripts", root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            (root / "shims").mkdir()
        (root / "shims" / "flowkit-board").write_text(
            f"import os, sys\nos.execv('/bin/sh', ['/bin/sh', '-c', {body!r}, 'flowkit-board', *sys.argv[1:]])\n")
        return lambda *args: subprocess.run(["python3", str(root / "scripts" / "handoff.py"), "todo-check", *args],
                                            capture_output=True, text=True, env=self.env)

    def test_todo_check_runs_the_board_s_automatic_check_at_the_computer_with_nothing_held(self):
        self.env.pop("FLOWKIT_IGNORE_HOLD", None)
        run = self.todo_board(f'echo "$@" >> {self.calls}; echo \'{{"news": true}}\'')
        stamp = self.tmp / "claude" / "flowkit" / ".todo-check"
        self.idle(3600)
        self.assertEqual(run("--dry-run").stdout, "todo-check: would wait, not at the computer (last input 60 min ago)\n")
        self.assertEqual((run().returncode, self.calls.exists()), (0, False), "not at the computer: nothing runs")
        self.idle(30)
        self.assertEqual(run("--dry-run").stdout, "todo-check: would run flowkit-board check --auto now\n")
        self.assertFalse(self.calls.exists(), "a dry run starts nothing")
        out = run()
        self.assertEqual((out.returncode, out.stdout, self.calls.read_text()), (0, '{"news": true}\n', "check --auto\n"))
        for held, why in ((self.flag, "away since 2026-12-10 09:00"), (self.tmp / "claude" / "load-hold", "launch held: free memory 9%"),
                          (self.tmp / "claude" / "capacity" / "restart-hold", "the restart hold stands (flowkit-capacity restart-hold)")):
            held.parent.mkdir(parents=True, exist_ok=True)
            held.write_text("2026-12-10 09:00\n" if held == self.flag else
                            f"{datetime.now().isoformat()}\nfree memory 9%\n" if held.name == "load-hold" else "{}")
            self.assertEqual(run("--dry-run").stdout, f"todo-check: would wait, {why}\n", why)
            run()
            self.assertEqual(self.calls.read_text(), "check --auto\n", why)
            held.unlink()
        # a board it cannot reach: the tick's stamp goes an hour ahead; one that answered, or ran already, leaves it
        for body, code, ahead in (("echo 'flowkit-board: the board plugin is not installed' >&2; exit 1", 1, True),
                                  ("echo 'flowkit-board: needs bun, or Node 22.18 or newer, on PATH' >&2; exit 127", 127, True),
                                  ("echo '{\"error\": \"failed\"}'; exit 1", 1, False), ("exit 3", 3, False)):
            stamp.unlink(missing_ok=True)
            self.assertEqual(self.todo_board(body)().returncode, code, body)
            self.assertEqual(stamp.exists() and stamp.stat().st_mtime > time.time() + 3500, ahead, body)

    def test_remind_says_at_once_once_and_the_digest_only_when_the_set_changed(self):
        T, H = time.time(), 3600
        self.remind_world(T)
        second = self.PARKED.replace("pane 2", "pane 3")
        with mock.patch.dict(os.environ, self.env, clear=True):
            loader = importlib.machinery.SourceFileLoader("flowkit_handoff_remind", str(HANDOFF))
            handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(handoff)

            def look(now, panes=("%4", "%5"), mark=True):
                if panes is not None:
                    self.park(now, *panes)  # the tick writes it again at every run
                found, stale = handoff.remind_found(now)
                heading, lines, state = handoff.remind_pass(found, stale, handoff.remind_state(), now)
                if mark:
                    handoff.remind_mark(state)
                return (heading, lines) if lines else None

            everything = [self.PARKED, self.LIMIT, self.WAITS, self.LOGIN, self.COLOURS, self.RECEIPTS]
            self.assertEqual(look(T, ["%4"]), ("Waiting on you", everything), "the first look is a digest")
            self.assertIsNone(look(T + 60, ["%4"]), "said once")
            self.assertEqual(look(T + 120), ("Needs you now", [second]), "a second pane parks: that one alone, at once")
            self.assertIsNone(look(T + 180))
            # what was found but not kept as said (a silent pass, a push that did not arrive) is still to say
            self.limit_record("s-zz", name="demo-s7", at=200)
            other = "demo-s7 stopped on the usage limit and flowkit cannot continue it"
            self.assertEqual(look(T + 200, mark=False), ("Needs you now", [other]))
            self.assertEqual(look(T + 210), ("Needs you now", [other]))
            self.assertIsNone(look(T + 220))
            # a session that waits and an item with another gate never go at once: they wait for the digest
            self.agents([{"name": "demo-s5", "sessionId": "s5", "status": "waiting", "waitingFor": "permission prompt"},
                         {"name": "demo-s8", "sessionId": "s8", "status": "waiting"}])
            self.assertIsNone(look(T + 300))
            # two hours after the last digest: all of it, since the set is not the one that digest saw
            grown = [self.PARKED, second, self.LIMIT, other, self.WAITS, "demo-s8 waits on a prompt",
                     self.LOGIN, self.COLOURS, self.RECEIPTS]
            self.assertIsNone(look(T + 2 * H - 1))
            self.assertEqual(look(T + 2 * H), ("Waiting on you", grown))
            self.assertIsNone(look(T + 4 * H + 1), "the same set two hours on: no digest")
            (self.stories / "side.tests.md").unlink()
            self.assertIsNone(look(T + 4 * H + 60), "a change between two digests waits for the next")
            self.assertEqual(look(T + 6 * H + 2), ("Waiting on you", grown[:-1]))
            # an item that leaves ready and turns ready again is said again, at once
            queue = self.stories / "demo.tests.md"
            ready = queue.read_text()
            queue.write_text(ready.replace("Login · !1 · iPhone 15 · ready to test", "Login · !1 · iPhone 15 · tested"))
            self.assertIsNone(look(T + 6 * H + 60))
            queue.write_text(ready)
            self.assertEqual(look(T + 6 * H + 120), ("Needs you now", [self.LOGIN]))
            # the tick stops (no tmux client): parked.json goes stale and says nothing, and its panes are
            # not said again when it runs again
            self.assertIsNone(look(T + 6 * H + 120 + 301, panes=None))
            self.assertNotIn("parked:%4:1002", {key for key, _, _ in handoff.remind_found(T + 6 * H + 500)[0]})
            self.assertIsNone(look(T + 6 * H + 600))
            # nothing waits: no digest, and what waits again later is a change
            queue.unlink()
            self.agents([])
            shutil.rmtree(self.tmp / "claude" / "flowkit" / "retry")
            self.assertIsNone(look(T + 8 * H + 10, []))
            self.agents([{"name": "demo-s5", "sessionId": "s5", "status": "waiting", "waitingFor": "permission prompt"}])
            self.assertIsNone(look(T + 9 * H, []))
            self.assertEqual(look(T + 10 * H + 20, []), ("Waiting on you", [self.WAITS]))
            state = json.loads((self.tmp / "claude" / "flowkit" / "remind.json").read_text())
            self.assertEqual(state, {"once": {}, "digest": {"at": T + 10 * H + 20, "keys": ["waiting:s5:permission prompt"]}})
            push = handoff.remind_push("Waiting on you", ["a pane is parked " + "x" * 300, "one more"])
            self.assertEqual(len(push), 195, "the heading's colon and space count too")
            self.assertTrue(push.endswith("x… (+1 more in remind-latest.md)"))

    def reply_world(self):
        """Reminders on, nobody at the computer, and a board that prints export.json (`exit 1` in board.sh fails it):
        one step of dana-copy, a reply Dana waits on, and the session of Dana's chain waiting on a prompt beside
        another that waits. The handoff module of a copy of the scripts beside that board, loaded."""
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.handoff("conf", "remind", "on")
        self.idle(3600)
        self.export, board = self.tmp / "export.json", self.tmp / "board.sh"
        board.write_text(f"cat {self.export}\n")
        self.todo_board(f". {board}")
        self.agents([{"name": "dana-s2", "sessionId": "s9", "status": "waiting", "waitingFor": "permission prompt"},
                     {"name": "other-s1", "sessionId": "s8", "status": "waiting", "waitingFor": "permission prompt"}])
        with mock.patch.dict(os.environ, self.env, clear=True):
            loader = importlib.machinery.SourceFileLoader("flowkit_handoff_reply", str(self.tmp / "plugin" / "scripts" / "handoff.py"))
            handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(handoff)
        return handoff, board

    def board_says(self, *steps, needs=True):
        dana = {"name": "Dana", "where": "Slack"}
        self.export.write_text(json.dumps({
            "stories": [{"story": "dana-copy", "steps": [
                {"key": f"dana-copy|{section}|{words}", "text": words, "message": {"to": "Dana"}, "askedBy": dana, "ticked": False,
                 "later": [], **more} for section, words, more in steps]}],
            "needsYou": [{"kind": "prompt", "story": "dana-copy", "session": "s9", "name": "dana-s2", "askedBy": dana if needs else None}]}))

    def test_remind_says_a_reply_ready_for_a_person_at_once_and_once_and_puts_what_a_person_waits_on_first(self):
        T, H = time.time(), 3600
        handoff, board = self.reply_world()
        READY, DANA, OTHER = "Dana waits: your reply is ready (dana-copy)", "Dana waits: dana-s2 waits on permission prompt", \
            "other-s1 waits on permission prompt"
        words = "send dana the copy (message to dana): /users/me/dana-copy.reply.md"
        with mock.patch.dict(os.environ, self.env, clear=True):
            def look(now, mark=True):
                found, stale = handoff.remind_found(now)
                heading, lines, state = handoff.remind_pass(found, stale, handoff.remind_state(), now)
                if mark:
                    handoff.remind_mark(state)
                return (heading, lines) if lines else None

            self.board_says()
            self.assertEqual(look(T), ("Waiting on you", [DANA, OTHER]), "the first look is a digest: the person's first")
            self.board_says(("dana-s2", words, {}))
            self.assertEqual(look(T + 60), ("Needs you now", [READY]), "turning ready: at once")
            self.assertIsNone(look(T + 120), "once")
            self.board_says(("dana-s3", words, {}))
            self.assertIsNone(look(T + 180), "a later close that lists it again: nothing new")
            for fails in ("exit 1", "echo not a board", f"cat {self.export}; exit 1"):
                board.write_text(fails)
                self.assertIsNone(look(T + 240), fails)
                self.assertIn(f"reply:dana-copy|{words}", handoff.remind_state()["once"], "a board that cannot be read forgets nothing")
            self.assertEqual(handoff.remind_found(T + 240)[0], [("waiting:s9:permission prompt", False, "dana-s2 waits on permission prompt"),
                                                                ("waiting:s8:permission prompt", False, OTHER)],
                             "and says nothing of a person")
            board.write_text(f"cat {self.export}\n")
            self.assertIsNone(look(T + 300), "nothing said twice after it")
            self.export.write_text(json.dumps({"isStoriesKnown": False, "stories": [], "needsYou": []}))
            self.assertIsNone(look(T + 310))
            self.assertIn(f"reply:dana-copy|{words}", handoff.remind_state()["once"],
                          "an export that could not read the stories folder lists no step: nothing is forgotten by it")
            # sent or dropped before the push, waiting on something, or nothing now: not said; optional: said
            self.board_says(("dana-s3", words, {}), ("dana-s3", "sent (message to dana)", {"ticked": True}),
                            ("dana-s3", "dropped (message to dana)", {"ticked": True, "dropped": True}),
                            ("dana-s3", "after the release, the note (message to dana)", {"later": ["waits"]}),
                            ("dana-s3", "nothing now (message to dana)", {"later": ["nothing-now"]}),
                            ("dana-s3", "no person (message to dana)", {"askedBy": None}),
                            ("dana-s3", "no message", {"message": None}),
                            ("dana-s3", "the thanks, if you like (message to dana)", {"later": ["optional"]}))
            self.assertEqual(look(T + 360), ("Needs you now", [READY]), "the optional one")
            self.assertIsNone(look(T + 420))
            # two hours on, a set the last digest did not see: the person's first, replies then sessions
            self.assertEqual(look(T + 2 * H + 1), ("Waiting on you", [READY, READY, DANA, OTHER]))
            # sent: gone from what waits and forgotten, so the same words ready again later are said again
            self.board_says(needs=False)
            self.assertIsNone(look(T + 2 * H + 60))
            self.assertEqual(handoff.remind_state()["once"], {})
            self.board_says(("dana-s4", words, {}))
            self.assertEqual(look(T + 2 * H + 120), ("Needs you now", [READY]))
        self.assertEqual([handoff.remind_name({"name": n}) for n in ("Ünal O'Brien-Smith, Jr. 😀 <b>", "x" * 50, "<>{}", None)],
                         ["Ünal O'Brien-Smith Jr. b", "x" * 40, "someone", "someone"])

    def test_remind_gives_up_on_a_board_that_hangs_and_kills_it(self):
        """Review of PR 49, finding 2: a board that outlives its stop is killed, so the pass, which holds the reminder's
        lock, ends."""
        handoff, board = self.reply_world()
        board.write_text("trap '' TERM\nsleep 40\n")
        handoff.REMIND_BOARD = handoff.REMIND_KILL = 1
        began = time.time()
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertIsNone(handoff.remind_board())
        self.assertLess(time.time() - began, 20, "not the 40 s the board would have slept")

    def test_remind_says_a_ready_reply_once_its_user_leaves_the_computer_and_not_while_away(self):
        self.reply_world()
        self.agents([])
        self.board_says(("dana-s2", "send dana the copy (message to dana)", {}), needs=False)
        mac = self.tmp / "mac"
        osascript = self.tmp / "bin" / "osascript"
        osascript.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >> {mac}\nexit 0\n")
        osascript.chmod(0o755)
        said = self.tmp / "claude" / "flowkit" / "remind.json"
        remind = lambda: subprocess.run(["python3", str(self.tmp / "plugin" / "scripts" / "handoff.py"), "remind"],
                                        capture_output=True, text=True, env=self.env).stdout
        self.idle(5)
        self.assertRegex(remind(), r"^remind: silent, at the computer")
        self.flag.write_text("2026-12-18 01:00\n")
        self.idle(3600)
        self.assertRegex(remind(), r"^remind: silent, away since 2026-12-18 01:00")
        self.assertFalse(mac.exists() or said.exists(), "nothing said, nothing kept")
        self.flag.unlink()
        self.assertRegex(remind(), r"^remind: sent through macOS notification \(")
        self.assertEqual(mac.read_text().splitlines()[-1],
                         "Waiting on you: Dana waits: your reply is ready (dana-copy)")
        self.assertEqual(remind(), "remind: nothing to say\n")

    def test_remind_reads_a_ready_reply_and_who_waits_from_the_board_itself(self):
        """The board beside this plugin, on a story a person asked for: its step `(message to …)` and its session that waits."""
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.handoff("conf", "remind", "on")
        self.idle(3600)
        stories = self.tmp / "claude" / "stories"
        stories.mkdir()
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 600))
        (stories / "copy.md").write_text(
            f"> asked copy-s1 · {at} · Dana, Slack\n> launched copy-s1 · {at} · by you\n## copy-s1 · {at}\nNext: none\n\n"
            "FOR ME\n1. Send Dana the copy (message to Dana): /Users/me/copy.reply.md\n")
        self.agents([{"name": "copy-s1", "sessionId": "s-copy", "status": "waiting", "waitingFor": "permission prompt",
                      "kind": "interactive", "cwd": str(self.tmp)}])
        self.assertEqual(self.handoff("remind", "--dry-run").stdout.splitlines(), [
            "remind: not silent", "Waiting on you:", "- Dana waits: your reply is ready (copy)",
            "- Dana waits: copy-s1 waits on permission prompt"])

    def test_remind_says_a_test_on_the_phones_once_a_staging_and_nothing_else_of_its_line(self):
        """A line a session's hold serves is said when it is staged for the user's Start, at once, once per staging, for
        both devices together; not while it is prepared or tested, and not the old way once the hold is over."""
        T, H = float(int(time.time())), 3600
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.handoff("conf", "remind", "on")
        self.idle(H)
        (self.tmp / "flowkit" / "capacity.conf").write_text(f"[{self.tmp}]\nresource phone = a device test\nresource tablet = a device test\n")
        stories = self.tmp / "claude" / "stories"
        stories.mkdir()
        long = ("Settings, every toggle of them: " + "on and off, " * 8).strip()
        (stories / "demo.tests.md").write_text(
            "Login · !1 · iPhone 15 · ready to test ·  · Gate: device test\n"
            f"Guest · !2 · iPhone 15 · building ·  · Gate: device test\n{long} · !3 · iPhone 15 · building\n")
        self.agents([{"name": "demo-rig", "sessionId": "s-rig", "status": "idle", "pid": os.getpid(), "kind": "interactive",
                      "cwd": str(self.tmp)}])

        def rigs(at, *args):
            r = subprocess.run(["python3", str(PLUGIN / "scripts" / "capacity.py"), *args], capture_output=True, text=True,
                               env={**self.env, "FLOWKIT_CAPACITY_NOW": str(at)})
            self.assertEqual((r.returncode, r.stderr), (0, ""), args)
        holds = lambda at, *args: rigs(at, *args, "--session", "s-rig")
        until = lambda at: time.strftime("%H:%M", time.localtime(at + H))
        with mock.patch.dict(os.environ, self.env, clear=True):
            loader = importlib.machinery.SourceFileLoader("flowkit_handoff_staged", str(HANDOFF))
            handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(handoff)

            def look(now):
                found, stale = handoff.remind_found(now)
                heading, lines, state = handoff.remind_pass(found, stale, handoff.remind_state(), now)
                handoff.remind_mark(state)
                return (heading, lines) if lines else None
            once = lambda: set(handoff.remind_state()["once"])
            on = lambda item, at: f"{item} is on the phones for you · waits for your Start until {until(at)}"
            self.assertEqual(look(T), ("Waiting on you", ["demo: Login is ready to test on iPhone 15 · Gate: device test"]),
                             "nothing serves it: as ever")
            holds(T + 30, "take", "phone", "tablet", "--for-test", "demo#Login")
            self.assertIsNone(look(T + 60), "being prepared: nothing yet")
            holds(T + 90, "ready")
            self.assertEqual(look(T + 120), ("Needs you now", [on("Login", T + 90)]))
            self.assertIsNone(look(T + 180), "once")
            self.assertEqual(once(), {"test:demo:Login", f"test:demo:Login:{int(T + 90)}"})
            rigs(T + 200, "testing", "demo#Login")
            self.assertIsNone(look(T + 240), "they have started, their hands on the phones: nothing")
            self.assertEqual(once(), {"test:demo:Login"}, "the staging is forgotten")
            rigs(T + 260, "result", "demo#Login", "failed")
            holds(T + 300, "ready")
            self.assertEqual(look(T + 360), ("Needs you now", [on("Login", T + 300)]), "a second staging is said again")
            holds(T + 400, "release")
            self.assertIsNone(look(T + 420), "the hold is over: they were told of the line before")
            # one never said the old way, its rig gone after the user's Start: not said the old way then either
            holds(T + 500, "take", "phone", "--for-test", "demo#Guest", "--for-test", f"demo#{long}")
            holds(T + 510, "ready")
            heading, lines = look(T + 540)
            self.assertEqual((heading, lines), ("Needs you now", [on("Guest", T + 510), on(long[:79].rstrip() + "…", T + 510)]))
            push = handoff.remind_push(heading, lines[1:] * 2)
            self.assertLessEqual(len(push), 195)
            self.assertIn(f"until {until(T + 510)} (+1 more", push, "until when is never cut")
            rigs(T + 600, "testing", "demo#Guest")
            self.assertIsNone(look(T + 620))
            self.agents([])
            self.assertIsNone(look(T + 700), "a rig that is gone serves nothing, and the line was said")
            self.assertIn("test:demo:Guest", once())

    def test_remind_asks_once_before_a_staging_is_given_up_and_says_nothing_after(self):
        """The ask stands in for what was said when the test was staged; a `keep` answers it, and rings nothing again."""
        T, M = float(int(time.time())), 60
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.handoff("conf", "remind", "on")
        self.idle(3600)
        (self.tmp / "flowkit" / "capacity.conf").write_text(f"[{self.tmp}]\nresource phone = a device test\n")
        stories = self.tmp / "claude" / "stories"
        stories.mkdir()
        (stories / "demo.tests.md").write_text("Login · !1 · iPhone 15 · building\nGuest · !2 · iPhone 15 · building\n")
        self.agents([{"name": "demo-rig", "sessionId": "s-rig", "status": "idle", "pid": os.getpid(), "kind": "interactive",
                      "cwd": str(self.tmp)}])

        def rig(minute, *args):
            r = subprocess.run(["python3", str(PLUGIN / "scripts" / "capacity.py"), *args], capture_output=True, text=True,
                               env={**self.env, "FLOWKIT_CAPACITY_NOW": str(T + minute * M)})
            self.assertEqual((r.returncode, r.stderr), (0, ""), args)
        at = lambda minute: time.strftime("%H:%M", time.localtime(T + minute * M))
        with mock.patch.dict(os.environ, self.env, clear=True):
            loader = importlib.machinery.SourceFileLoader("flowkit_handoff_asked", str(HANDOFF))
            handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(handoff)

            def look(minute):
                found, stale = handoff.remind_found(T + minute * M)
                _, lines, state = handoff.remind_pass(found, stale, handoff.remind_state(), T + minute * M)
                handoff.remind_mark(state)
                return lines
            ask = lambda item, end: f"{item} still waits on the phones for your Start · given up at {at(end)}"
            rig(0, "take", "phone", "--for-test", "demo#Login", "--session", "s-rig")
            rig(0, "ready", "--session", "s-rig")
            self.assertEqual(look(1), [f"Login is on the phones for you · waits for your Start until {at(60)}"])
            rig(45, "idle")
            self.assertEqual((look(46), look(47)), ([ask("Login", 60)], []), "once")
            rig(50, "keep", "demo#Login")
            self.assertEqual((look(51), look(108)), ([], []), "answered: the staging was said before")
            rig(110, "idle")
            self.assertEqual(look(111), [], "given up: nothing more, nor the old way")
            rig(112, "result", "demo#Login", "passed")
            # nobody was told when it was staged, as they sat at the computer: the ask alone, one line for the test
            rig(120, "take", "phone", "--for-test", "none", "--for-test", "demo#Guest", "--session", "s-rig")
            rig(120, "ready", "--session", "s-rig")
            rig(165, "idle")
            self.assertEqual(look(166), [ask("Guest", 180)])
            look(167)
            rig(168, "keep", "demo#Guest")
            self.assertEqual(look(169), [], "its staging counts as said")
            rig(170, "testing", "demo#Guest")
            self.assertEqual((look(171), [k for k in handoff.remind_state()["once"] if "Guest" in k]), ([], ["test:demo:Guest"]))

    def test_a_notice_goes_out_once_as_a_reminder_would_now_or_on_the_macs_screen(self):
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        self.agents([])
        phone, mac = self.tmp / "phone", self.tmp / "mac"
        stub = self.tmp / "bin" / "osascript"
        stub.write_text(f"#!/bin/sh\nfor a; do last=$a; done\necho \"$last\" >> {mac}\n")
        stub.chmod(0o755)
        self.handoff("conf", "notify", f"cat >> {phone}; echo >> {phone}")
        told = lambda: tuple(p.read_text().splitlines() if p.exists() else [] for p in (phone, mac))
        text = "Login is not on the phones any more: demo-rig ended"
        self.idle(3600)
        self.handoff("notice", text)
        self.assertEqual(told(), ([], [text]), "no reminders: on the screen")
        self.handoff("conf", "remind", "on")
        self.handoff("notice", text)
        self.assertEqual(told(), ([f"flowkit: {text}"], [text]), "away from the computer: where a reminder goes")
        self.assertIn(f"- {text}\n", (self.tmp / "claude" / "flowkit" / "remind-latest.md").read_text())
        self.idle(5)
        self.handoff("notice", text)
        self.assertEqual(told(), ([f"flowkit: {text}"], [text] * 2), "at the computer: on its screen")

    def push_answer(self, sid, answer, at):
        """What a PushNotification call made at epoch `at` and its answer leave in a transcript."""
        when = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
        return (json.dumps({"type": "assistant", "timestamp": when(at), "message": {"content": [
                    {"type": "tool_use", "id": f"tu-{sid}", "name": "PushNotification", "input": {"message": "x"}}]}})
                + "\n" + json.dumps({"type": "user", "timestamp": when(at + 1), "message": {"content": [
                    {"type": "tool_result", "tool_use_id": f"tu-{sid}", "content": answer}]}}) + "\n")

    def test_remind_rings_the_oldest_idle_reporter_until_one_pushes(self):
        T = time.time()
        self.remind_world(T)
        (self.stories / "done.md").write_text("# done\n\n## done-s1 · 2026-11-19 09:00\nx\n\n"
                                              "## Final report · 2026-11-19 10:00\nall done\n")
        reporters = [  # name, kind, status, pid, pane, started
            ("demo-coord", "interactive", "idle", 4000, "%6", 10), ("done-report", "interactive", "idle", 4002, "%12", 50),
            ("busy-report", "interactive", "busy", 4007, "%13", 60), ("bg-report", "background", "idle", 4008, None, 70),
            ("demo-report", "interactive", "idle", 4001, "%7", 100), ("draft-report", "interactive", "idle", 4005, "%9", 150),
            ("quiet-report", "interactive", "idle", 4006, "%10", 170), ("norc-report", "interactive", "idle", 4009, "%14", 180),
            ("side-report", "interactive", "idle", 4003, "%8", 200),
            ("late-report", "interactive", "idle", 4004, "%11", 300)]
        self.agents([{"name": n, "kind": k, "status": s, "pid": pid, "sessionId": f"sid-{n}", "startedAt": t}
                     for n, k, s, pid, _, t in reporters]
                    + [{"name": "demo-s5", "sessionId": "s5", "status": "waiting", "waitingFor": "permission prompt"}])
        projects = self.tmp / "claude" / "projects" / "-repo"
        projects.mkdir(parents=True)
        # a push from before the ring never counts
        (projects / "sid-demo-report.jsonl").write_text(self.push_answer("old", "Terminal notification sent.", T - 3600))
        # what a reporter's push leaves in its transcript once the ring is typed into its pane
        for pane, sid, answer in (("%10", "sid-quiet-report", "Not sent — this terminal is active, so your output "
                                   "here already reaches the user"),
                                  ("%14", "sid-norc-report", "Terminal notification sent. Mobile push not sent (Remote "
                                   "Control inactive)."),
                                  ("%8", "sid-side-report", "Terminal notification sent. Mobile push requested.")):
            (self.tmp / f"push{pane}").write_text(self.push_answer(sid, answer, T + 60))
            (self.tmp / f"push{pane}.to").write_text(str(projects / f"{sid}.jsonl"))
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\n"
                        "list-panes) printf '%s\\n' " + " ".join(f"'{pid} {pane} 0'" for *_, pid, pane, _ in reporters if pane)
                        + ";;\ncapture-pane) if [ \"$5\" = %9 ]; then echo '│ > half typed'; "
                        "else printf '│ > \\033[2mreport now\\033[0m\\n'; fi;;\n"
                        f"send-keys) echo tmux \"$@\" >> {self.calls}; f={self.tmp}/push$3; "
                        "if [ -f \"$f\" ]; then cat \"$f\" >> \"$(cat \"$f.to\")\"; fi;;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        with mock.patch.dict(os.environ, self.env, clear=True):
            loader = importlib.machinery.SourceFileLoader("flowkit_handoff_ring", str(HANDOFF))
            handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(handoff)
            # Claude Code skips a push sent within a minute of a typed line: the reporter waits longer
            # than that before it pushes, and the window leaves it time for the wait and both turns
            self.assertGreater(handoff.REMIND_QUIET, 60)
            self.assertGreaterEqual(handoff.REMIND_WAIT, handoff.REMIND_QUIET + 60)
            handoff.REMIND_WAIT = 0.3
            with contextlib.redirect_stdout(io.StringIO()) as out:
                handoff.remind()
            lines = out.getvalue().splitlines()
            self.assertEqual(lines[:5], ["ring demo-report: no push in 0.3 s", "ring draft-report: draft",
                                         "ring quiet-report: Not sent — this terminal is active, so your output here "
                                         "already reaches the user",
                                         "ring norc-report: Terminal notification sent. Mobile push not sent (Remote "
                                         "Control inactive).",
                                         "ring side-report: Terminal notification sent. Mobile push requested."])
            self.assertRegex(lines[5], r"^remind: sent through side-report \(.*/flowkit/remind/\d{8}-\d{6}\.md\)$")
            self.assertEqual(len(lines), 6)
            typed = self.calls.read_text().splitlines()
            self.assertEqual([t.split(" -l -- ")[0] for t in typed], ["tmux send-keys -t %7", "tmux send-keys -t %10",
                                                                   "tmux send-keys -t %14", "tmux send-keys -t %8"])
            push = ("Waiting on you: a pane is parked at a start-up prompt: Accessing workspace: (tab demo, pane 2, "
                    "story demo) (+5 more in remind-latest.md)")
            self.assertTrue(typed[0].split(" -l -- ")[1].startswith("reminder: from flowkit's tick, not the user. "))
            self.assertIn(f"so first run `sleep {handoff.REMIND_QUIET}` with the Bash tool, run_in_background true, and "
                          "end the turn; when its completion notice arrives, send the user one push", typed[0])
            self.assertTrue(typed[0].endswith(f"Message: {push} ; run-shell sleep 0.5 ; send-keys -t %7 Enter"))
            files = list((self.tmp / "claude" / "flowkit" / "remind").glob("*.md"))
            self.assertEqual(len(files), 1)
            text = files[0].read_text()
            self.assertTrue(text.startswith("# Waiting on you · "))
            self.assertEqual(text.split("\n\n", 1)[1], "".join(f"- {x}\n" for x in (
                self.PARKED, self.LIMIT, self.WAITS, self.LOGIN, self.COLOURS, self.RECEIPTS)))
            self.assertEqual((self.tmp / "claude" / "flowkit" / "remind-latest.md").read_text(), text)
            self.assertTrue((self.tmp / "claude" / "flowkit" / "remind.json").exists(), "kept as said once a push arrived")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                handoff.remind()
            self.assertEqual(out.getvalue(), "remind: nothing to say\n", "said: nobody is rung again")
            self.assertEqual(len(self.calls.read_text().splitlines()), 4)
            # no tmux on this machine: every reporter is a miss, and the push falls through to notify
            (self.tmp / "claude" / "flowkit" / "remind.json").unlink()
            conf = {"remind": "on", "notify": "true"}
            with mock.patch.object(handoff.TMUX, "locate", side_effect=FileNotFoundError("tmux")), \
                    mock.patch.object(handoff, "setting", side_effect=lambda key, default: conf.get(key, default)), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                handoff.remind()
            lines = out.getvalue().splitlines()
            self.assertEqual(lines[:-2], [f"ring {n}-report: tmux or ps did not answer (FileNotFoundError)"
                                          for n in ("demo", "draft", "quiet", "norc", "side", "late")])
            self.assertEqual(lines[-2], "notify: sent")
            self.assertTrue(lines[-1].startswith("remind: sent through notify ("))

    def test_remind_falls_back_to_notify_then_the_mac_and_keeps_only_what_arrived(self):
        self.remind_world(time.time())
        said = self.tmp / "claude" / "flowkit" / "remind.json"
        notified, mac = self.tmp / "notified", self.tmp / "mac"
        self.handoff("conf", "notify", f"cat > {notified}")
        osascript = self.tmp / "bin" / "osascript"
        osascript.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {mac}\nexit 0\n")
        osascript.chmod(0o755)
        out = self.handoff("remind").stdout.splitlines()
        self.assertEqual(out[0], "notify: sent")
        self.assertRegex(out[1], r"^remind: sent through notify \(")
        self.assertTrue(notified.read_text().startswith("Waiting on you: a pane is parked at a start-up prompt"))
        self.assertTrue(said.exists())
        self.assertFalse(mac.exists())
        said.unlink()
        self.handoff("conf", "notify", "false")
        out = self.handoff("remind").stdout.splitlines()
        self.assertEqual(out[0], "notify: failed")
        self.assertRegex(out[1], r"^remind: sent through macOS notification \(")
        self.assertEqual(mac.read_text().splitlines()[-1], notified.read_text(), "the push is osascript's last argument")
        said.unlink()
        osascript.write_text("#!/bin/sh\nexit 1\n")
        out = self.handoff("remind").stdout.splitlines()
        self.assertRegex(out[-1], r"^remind: not delivered, next try \d\d:\d\d \(")
        self.assertEqual(list(json.loads(said.read_text())), ["failed"], "nothing arrived: nothing kept as said")
        said.unlink()
        self.assertEqual(len(list((self.tmp / "claude" / "flowkit" / "remind").glob("*.md"))), 1,
                         "the same text again: no second file")
        with (self.tmp / "claude" / "flowkit" / "remind.lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.handoff("remind").stdout, "remind: another pass is running\n")
        self.idle(5)
        self.assertRegex(self.handoff("remind").stdout, r"^remind: silent, at the computer")
        self.assertFalse(said.exists())

    def test_remind_waits_ten_minutes_before_it_tries_an_undelivered_reminder_again(self):
        self.remind_world(time.time())
        self.agents([{"name": "demo-report", "kind": "interactive", "status": "idle", "pid": 4001, "sessionId": "sid-r",
                      "startedAt": 1}])
        stub = self.tmp / "bin" / "tmux"
        stub.write_text("#!/bin/sh\ncase \"$1\" in\nlist-panes) echo '4001 %7 0';;\ncapture-pane) echo '│ > ';;\n"
                        f"*) echo tmux \"$@\" >> {self.calls};; esac\n")
        stub.chmod(0o755)
        osascript = self.tmp / "bin" / "osascript"
        osascript.write_text("#!/bin/sh\nexit 1\n")
        osascript.chmod(0o755)
        said = self.tmp / "claude" / "flowkit" / "remind.json"
        with mock.patch.dict(os.environ, self.env, clear=True):
            loader = importlib.machinery.SourceFileLoader("flowkit_handoff_retry", str(HANDOFF))
            handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(handoff)
            handoff.REMIND_WAIT = 0.2

            def one_pass():
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    handoff.remind()
                return out.getvalue().splitlines()

            rung = lambda: self.calls.read_text().count(" -l -- reminder: ")
            lines = one_pass()
            self.assertEqual(lines[0], "ring demo-report: no push in 0.2 s")
            self.assertRegex(lines[1], r"^remind: not delivered, next try \d\d:\d\d \(")
            lines = one_pass()
            self.assertEqual(len(lines), 1)
            self.assertRegex(lines[0], r"^remind: not delivered at \d\d:\d\d, next try \d\d:\d\d$")
            self.assertEqual(rung(), 1, "a minute on: the reporter is not rung again")
            self.limit_record("s-zz", name="demo-s7", at=200)
            self.assertEqual(one_pass()[0], "ring demo-report: no push in 0.2 s", "something else waits: tried at once")
            self.assertEqual((rung(), len(one_pass()), rung()), (2, 1, 2))
            state = json.loads(said.read_text())
            state["failed"]["at"] -= 601
            said.write_text(json.dumps(state))
            osascript.write_text("#!/bin/sh\nexit 0\n")
            self.assertRegex(one_pass()[-1], r"^remind: sent through macOS notification \(")
            self.assertEqual(rung(), 3, "ten minutes on, the same reminder is tried again")
            self.assertNotIn("failed", json.loads(said.read_text()), "delivered: nothing left to try")

    NEED_SID = "0a1b2c3d-0000-4000-8000-0000000000aa"
    NEED_STEP = "Tap Allow on the phone" + PARTS

    def need_setup(self, name="st-s1", story="# st\n> launched st-s1 · 2026-12-01 10:00 · by you\n", listener=True):
        """A story file, this test process as the live session that calls (the sessions file of its pid), a stub
        `osascript` that records what it is given, and a listener for the answers named unless `listener` is False."""
        (self.tmp / "claude" / "stories").mkdir(exist_ok=True)
        self.story = self.tmp / "claude" / "stories" / "st.md"
        self.story.write_text(story)
        (self.tmp / "claude" / "sessions").mkdir(exist_ok=True)
        (self.tmp / "claude" / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
            {"sessionId": self.NEED_SID, "kind": "interactive", "status": "busy", **({"name": name} if name else {})}))
        (self.tmp / "flowkit").mkdir(exist_ok=True)
        (self.tmp / "flowkit" / "handoff.conf").write_text("ask_listener=made-up\n" if listener else "")
        self.env["XDG_CONFIG_HOME"] = str(self.tmp)
        stub = self.tmp / "bin" / "osascript"
        stub.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >> {self.tmp / 'mac'}\nexit 0\n")
        stub.chmod(0o755)
        self.needs = self.tmp / "claude" / "flowkit" / "needs" / f"{self.NEED_SID}.json"

    def need_module(self):
        loader = importlib.machinery.SourceFileLoader("flowkit_handoff_need", str(HANDOFF))
        handoff = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(handoff)
        return handoff

    def no_ticks(self, **ticks):
        path = self.tmp / "claude" / "flowkit" / "board-ticks.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 1, "ticks": ticks}))

    def test_need_appends_one_line_with_no_heading_and_keeps_what_the_session_waits_for(self):
        self.need_setup()
        out = self.handoff("need", "st", stdin="1. **Tap Allow on the phone**" + PARTS + "\n")
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = self.story.read_text().splitlines()
        stamp = time.strftime("%Y-%m-%d")
        self.assertRegex(lines[-1], rf"^> need st-s1 · {stamp} \d\d:\d\d · {self.NEED_SID} · Tap Allow on the phone What happened: a\. "
                         r"Why you: b\. What to do: c\. What to expect: d\.$", "the step as a close's reader makes it, on one line")
        self.assertEqual(len(lines), 3, "one line, and no heading: a section would be this session's close")
        said = out.stdout.splitlines()
        self.assertRegex(said[0], r"^need: [0-9a-f]{10}$")
        self.assertEqual(said[1], "key: st|st-s1|tap allow on the phone")
        kept = json.loads(self.needs.read_text())
        self.assertEqual({k: kept[k] for k in ("story", "id", "key", "name", "session", "text")},
                         {"story": "st", "id": said[0][6:], "key": "st|st-s1|tap allow on the phone", "name": "st-s1",
                          "session": self.NEED_SID, "text": "Tap Allow on the phone"})
        self.assertFalse((self.tmp / "mac").exists(), "a listener for the answers is named: the app rings, flowkit sends nothing")

    def test_need_sends_one_notification_where_no_app_listens(self):
        self.need_setup(listener=False)
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0)
        self.assertIn("st-s1 waits for you: Tap Allow on the phone (st)", (self.tmp / "mac").read_text())

    def test_the_reminder_says_a_need_at_once_until_it_is_ticked(self):
        self.need_setup()
        self.no_ticks()
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0)
        self.assertIn("- st-s1 waits for you: Tap Allow on the phone (st)", self.handoff("remind", "--dry-run").stdout)
        self.no_ticks(**{"st|st-s1|tap allow on the phone": True})
        self.assertNotIn("waits for you", self.handoff("remind", "--dry-run").stdout)

    def test_need_is_read_as_a_step_of_its_session_and_closes_nothing(self):
        self.need_setup()
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0)
        handoff = self.need_module()
        story = handoff.story_read(self.story.read_bytes())
        self.assertEqual(story["sections"], [], "no section: nothing closed")
        self.assertEqual([(n["name"], n["session"], n["after"]) for n in story["needs"]], [("st-s1", self.NEED_SID, 0)])
        steps = handoff.story_steps("st", story)
        self.assertEqual([(step["key"], step["section"]["name"], bool(step["section"].get("need"))) for step in steps],
                         [("st|st-s1|tap allow on the phone", "st-s1", True)])
        self.assertEqual(handoff.step_id("st", steps[0]["text"]), json.loads(self.needs.read_text())["id"])
        self.assertIsNone(handoff.story_read(b"# st\nwords\n"), "a file with no section, launch or need is no story")
        self.assertIsNotNone(handoff.story_read(f"# st\n> need a · 2026-12-01 10:00 · {self.NEED_SID} · Tap\n".encode()),
                             "a need alone makes the file a story")
        # a merge request named in a need is no link of the section above it
        text = (f"## st-s0 · 2026-12-01 09:00\nNext: none\n> need st-s1 · 2026-12-01 10:00 · {self.NEED_SID} · "
                "Approve https://gitlab.com/g/p/-/merge_requests/7 What to do: c.\n")
        self.assertEqual(handoff.story_read(text.encode())["sections"][0]["links"], [])
        # below a Final report a need counts, above it the report's list stands for it
        final = "## Final report · 2026-12-01 11:00\nFOR ME\n1. Other" + PARTS + "\nNext: none\n"
        need = f"> need st-s1 · 2026-12-01 10:00 · {self.NEED_SID} · Tap What to do: c.\n"
        keys = lambda body: [step["key"] for step in handoff.story_steps("st", handoff.story_read(body.encode()))]
        self.assertEqual(keys(need + final), ["st|Final report|other"])
        self.assertEqual(keys(final + need), ["st|st-s1|tap", "st|Final report|other"])

    def test_need_refuses_what_a_close_refuses_of_a_step_and_what_is_its_own(self):
        self.need_setup()
        before = self.story.read_text()
        for step, why in (
                ("", "the step goes on stdin"),
                ("Tap Allow\n   What happened: a.\n   Why you: b.\n   What to expect: d.", "lacks What to do:"),
                ("What happened: a.\nWhy you: b.\nWhat to do: c.\nWhat to expect: d.", "no line of its own"),
                ("Send the reply" + PARTS.replace("c.", "the reply text is in my previous message."), "in the session or in a message"),
                ("Tell the coordinator to go on" + PARTS, "session"),
                ("Tap Allow (auto)" + PARTS, "taken alone"),
                ("Tap Allow" + PARTS + "\n   Starts: st-s2", "starts no session"),
                ("Tap Allow" + PARTS + "\n   Replaces: Tap Deny", "it takes no other's place"),
                ("Tap Allow" + PARTS + "\n   After: !12", "waits for nothing"),
                ("Tap Allow" + PARTS + "\n   Unlocks: the build.", "Leave `Replaces:`, `After:` and `Unlocks:` out"),
                ("Tap Allow" + PARTS + "\n2. Tap Deny" + PARTS, "one to-do at a time"),
                ("Tap Allow" + PARTS.replace("c.", "\n1. unlock it\n2. tap Allow"), "stdin holds 3 steps (a line that begins with a number is read as a step")):
            out = self.handoff("need", "st", stdin=step)
            self.assertEqual((out.returncode, out.stdout), (1, ""), step)
            self.assertIn("nothing written: ", out.stderr)
            self.assertIn(why, out.stderr, step)
            self.assertEqual(self.story.read_text(), before, step)
            self.assertFalse(self.needs.exists(), step)
        out = self.handoff("need", "other", stdin=self.NEED_STEP)
        self.assertEqual((out.returncode, out.stderr), (1, "nothing written: no story file named other\n"))

    def test_need_is_for_a_named_session_that_waits_for_nothing_else(self):
        self.need_setup(name="two words")
        out = self.handoff("need", "st", stdin=self.NEED_STEP)
        self.assertEqual(out.returncode, 1)
        self.assertIn("is no one word ('two words')", out.stderr)
        self.need_setup(name="")
        self.assertIn("it has none", self.handoff("need", "st", stdin=self.NEED_STEP).stderr)
        (self.tmp / "claude" / "sessions" / f"{os.getpid()}.json").unlink()
        out = self.handoff("need", "st", stdin=self.NEED_STEP)
        self.assertEqual((out.returncode, out.stderr), (1, "nothing written: `need` is for the session that waits, and no Claude "
                                                        "Code session runs this\n"))
        self.need_setup()
        self.no_ticks()
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0)
        out = self.handoff("need", "st", stdin="Unlock the laptop" + PARTS)
        self.assertEqual(out.returncode, 1)
        self.assertIn("waits for a to-do already, 'Tap Allow on the phone' in st: one at a time", out.stderr)
        self.need_setup(name="st-s2", story=self.story.read_text())
        out = self.handoff("need", "st", stdin=self.NEED_STEP)
        self.assertIn("FOR ME asks again 'Tap Allow on the phone', which the FOR ME of st-s1", out.stderr,
                      "another session's words, still open: one to-do, so that its id names one session that waits")
        self.need_setup(story=self.story.read_text())
        self.no_ticks(**{"st|st-s1|tap allow on the phone": True})
        out = self.handoff("need", "st", stdin="Unlock the laptop" + PARTS)
        self.assertEqual(out.returncode, 0, "the first is ticked: the session may wait for another\n" + out.stderr)
        self.assertEqual((json.loads(self.needs.read_text())["text"], json.loads(self.needs.read_text())["pid"]), ("Unlock the laptop", os.getpid()))

    def test_need_is_refused_while_the_user_is_away_as_a_question_is(self):
        self.need_setup()
        self.set_flag(time.time() - 600)
        out = self.handoff("need", "st", stdin=self.NEED_STEP)
        self.assertEqual(out.returncode, 1)
        self.assertIn("the user is away and has typed nothing to this session in the last 5 minutes", out.stderr)
        self.assertIn("close instead (/handoff:close) with the step under FOR ME, ended in `Starts: <next session>`", out.stderr)
        self.assertNotIn("> need", self.story.read_text())
        self.mark(self.NEED_SID).write_text(json.dumps({"typed": time.time() - 60}))
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0, "they typed to it a minute ago")

    def test_a_close_lists_its_own_need_again_and_ends_the_wait(self):
        self.need_setup()
        self.no_ticks()
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0)
        close = lambda name: f"## {name} · 2026-12-24 10:00\nDONE\n- built\nFOR ME\n1. Tap Allow on the phone{PARTS}\nNext: none\n"
        out = self.handoff("record", "st", stdin=close("st-s9"))
        self.assertEqual(out.returncode, 1)
        self.assertIn("FOR ME asks again 'Tap Allow on the phone', which the FOR ME of st-s1", out.stderr, "another session's close")
        self.assertTrue(self.needs.exists())
        out = self.handoff("record", "st", stdin=close("st-s1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(self.needs.exists(), "its close ends the wait; the step stays, under the same key")

    def test_an_untick_of_flowkit_s_own_is_no_put_back_of_the_user_s(self):
        """A Done that came to nothing opens its to-do again (board_tick, `untick`): the board keeps a session from dropping what
        the user put back, and this is not that."""
        self.need_setup()
        self.assertEqual(self.handoff("need", "st", stdin=self.NEED_STEP).returncode, 0)
        ticks, key = self.tmp / "claude" / "flowkit" / "board-ticks.json", "st|st-s1|tap allow on the phone"
        run = lambda verb: subprocess.run(["python3", "-c", f"import sys; sys.path.insert(0, {str(HANDOFF.parent)!r}); import handoff; "
                                           f"print(handoff.board_tick([{key!r}], {verb!r})['tickError'])"], capture_output=True, text=True, env=self.env).stdout
        said = run("tick")
        if "needs bun" in said:
            self.skipTest(said)
        self.assertEqual((said, run("untick")), ("None\n",) * 2)
        self.assertNotIn("putBack", json.loads(ticks.read_text()))
        board = PLUGIN.parent / "board" / "bin" / "flowkit-board"
        for verb in ("tick", "untick"):
            self.assertEqual(subprocess.run([str(board), verb, key], capture_output=True, env=self.env).returncode, 0)
        self.assertEqual(len(json.loads(ticks.read_text())["putBack"]), 1, "the user's own is")

    def test_needs_pass_tells_an_idle_session_to_close_once_its_to_do_waited(self):
        self.retry_setup(autoretry="off", away=False)
        stories = self.tmp / "claude" / "stories"
        stories.mkdir(exist_ok=True)
        (stories / "st.md").write_text(f"# st\n> need s4 · 2026-12-01 10:00 · {self.SID} · Tap Allow What to do: c.\n")
        needs = self.tmp / "claude" / "flowkit" / "needs"
        needs.mkdir(parents=True, exist_ok=True)
        rec = {"story": "st", "id": self.need_module().step_id("st", "Tap Allow What to do: c."), "key": "st|s4|tap allow",
               "name": "s4", "session": self.SID, "text": "Tap Allow"}
        put = lambda **more: (needs / f"{self.SID}.json").write_text(json.dumps({**rec, **more}))
        typed = lambda: self.calls.read_text() if self.calls.exists() else ""
        put(at=time.time() - 60)
        self.assertEqual(self.handoff("needs-pass").stdout, "", "a minute old: it waits")
        self.assertEqual(typed(), "")
        put(at=time.time() - 21 * 60)
        self.session(status="busy")
        self.assertEqual(self.handoff("needs-pass").stdout, "", "at work: never told mid-turn")
        self.session(status="shell")  # its turn over, a Monitor of its own still running: at its prompt as an idle one is
        self.lease_put(self.SID, phase="testing")
        self.assertEqual((self.handoff("needs-pass").stdout, typed()), ("", ""), "the user tests on what it holds: a close would take it")
        self.lease_put(self.SID)
        self.assertEqual(self.handoff("needs-pass").stdout, "need s4: told to close\n")
        self.assertIn("flowkit: your to-do 'Tap Allow' waits and nobody marked it done in 20 minutes: close now (/handoff:close)", typed())
        self.assertIn("nudged", json.loads((needs / f"{self.SID}.json").read_text()))
        self.calls.unlink()
        self.assertEqual(self.handoff("needs-pass").stdout, "", "told once")
        put(at=time.time() - 60)
        self.session(status="idle")
        self.set_flag(time.time() - 600)
        self.mark(self.SID).write_text(json.dumps({"typed": time.time() - 60}))
        self.assertEqual((self.handoff("needs-pass").stdout, typed()), ("", ""), "away, and they typed to it a minute ago: there, as `need` takes it")
        self.mark(self.SID).write_text(json.dumps({"typed": time.time() - 360}))
        self.assertEqual(self.handoff("needs-pass").stdout, "need s4: told to close\n", "the user went away: at once")
        self.assertIn("the user is away, so nobody marks it done", typed())
        self.flag.unlink()
        put(at=time.time() - 60, pid=self.pid)
        whole = (self.tmp / "claude" / "sessions" / f"{self.pid}.json").read_text()
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(whole[:20])
        self.assertEqual((self.handoff("needs-pass").stdout, (needs / f"{self.SID}.json").exists()), ("", True),
                         "its sessions file met half-written says nothing: the next pass looks again")
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text(whole.replace(self.SID, "another"))
        self.handoff("needs-pass")
        self.assertFalse((needs / f"{self.SID}.json").exists(), "its process is another session's now: gone, and so is the file")
        put(at=time.time() - 60, pid=self.pid)
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").unlink()
        self.handoff("needs-pass")
        self.assertFalse((needs / f"{self.SID}.json").exists(), "its session is gone: so is the file")

    def restart_put(self, phase="back", worker=True, **more):
        """The job of a restart of s4 (restart.py's), done by a process that runs, or by one that is gone."""
        spec = importlib.util.spec_from_file_location("flowkit_capacity_of_a_job", HANDOFF.with_name("capacity.py"))
        capacity = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(capacity)
        path = self.tmp / "claude" / "flowkit" / "restarts" / f"{self.SID}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"session": self.SID, "name": "s4", "phase": phase, "folder": "/r", "ended": time.time(),
                                    "worker": {"pid": os.getpid(), "born": capacity.born(os.getpid()) if worker else "another's start"}, **more}))
        return path

    def test_a_to_do_waits_for_a_session_that_is_being_restarted(self):
        self.waiting_session()
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").unlink()  # its process has ended
        for phase in ("ending", "back"):
            self.restart_put(phase)
            self.assertEqual((self.handoff("needs-pass").stdout, self.needs.exists()), ("", True), phase)
        self.restart_put("back", worker=False)
        self.handoff("needs-pass")
        self.assertFalse(self.needs.exists(), "nothing brings it back any more")
        self.waiting_session()
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").unlink()
        self.restart_put("failed")
        self.handoff("needs-pass")
        self.assertFalse(self.needs.exists(), "a restart that did not bring it back: it is gone as any other")

    def test_a_to_do_follows_its_session_into_the_process_that_took_it_up_again(self):
        self.waiting_session()
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.needs.write_text(json.dumps({**json.loads(self.needs.read_text()), "pid": gone.pid}))  # the process a restart ended
        self.handoff("needs-pass")
        self.assertEqual(json.loads(self.needs.read_text())["pid"], self.pid)
        (self.tmp / "claude" / "sessions" / f"{self.pid}.json").write_text("{")
        self.handoff("needs-pass")
        self.assertTrue(self.needs.exists(), "its sessions file met half-written: looked at again, as before a restart")

    def test_no_line_goes_to_a_session_that_is_being_restarted(self):
        self.retry_setup(autoretry="off", away=False)
        lines = (("tell", "s4", "go on"), ("stop", "s4"), ("type", "s4", "go on"), ("type", "s4", "go on", "--how", "line"), ("hand", "s4", "go on"))
        job = self.restart_put("ending")
        for gone in (False, True):
            if gone:
                (self.tmp / "claude" / "sessions" / f"{self.pid}.json").unlink()
            for words in lines:
                self.assertEqual(self.said(*words), (5, "it is being restarted"), (gone, words))
            self.assertEqual(self.said("tell", self.SID, "go on"), (5, "it is being restarted"), "by its id")
        self.assertFalse(self.calls.exists(), "nothing typed or pressed")
        self.assertEqual(self.said("tell", "s5", "go on")[0], 3, "another name")
        self.restart_put("failed")
        self.assertEqual(self.said("tell", "s4", "go on")[0], 3, "it is gone")
        self.session(status="idle")
        for phase in ("waiting", "failed"):  # not ended yet, or back by its own means since
            self.restart_put(phase)
            self.assertEqual(self.said("type", "s4", "go on"), (0, "%7"), phase)
        job.unlink()

    NEED_KEY = "st|s4|tap allow"

    def waiting_session(self, screen="│ > \n", in_mode="0", status="idle", more=""):
        """The session s4 in pane %7 that waits for the to-do `Tap Allow` of the story st, a minute old; `more` follows its
        line in the story's file. The test process is no session. Returns the to-do's id."""
        self.retry_setup(autoretry="off", away=False, screen=screen, in_mode=in_mode, status=status)
        self.env = {k: v for k, v in self.env.items() if k not in ("CLAUDE_PID", "TMUX_PANE")}  # the user's own tools call here
        (self.tmp / "claude" / "stories").mkdir(exist_ok=True)
        self.story = self.tmp / "claude" / "stories" / "st.md"
        self.story.write_text(f"# st\n> need s4 · 2026-12-01 10:00 · {self.SID} · Tap Allow What to do: c.\n{more}")
        (self.tmp / "claude" / "flowkit" / "board-ticks.json").unlink(missing_ok=True)
        self.needs = self.tmp / "claude" / "flowkit" / "needs" / f"{self.SID}.json"
        self.needs.parent.mkdir(parents=True, exist_ok=True)
        ident = self.need_module().step_id("st", "Tap Allow What to do: c.")
        self.needs.write_text(json.dumps({"story": "st", "id": ident, "key": self.NEED_KEY, "name": "s4", "session": self.SID,
                                          "text": "Tap Allow", "at": time.time() - 60}))
        return ident

    def start_done(self, *args):
        """(exit code, the answer) of `flowkit-start done`."""
        out = self.handoff("start", "done", *args)
        return out.returncode, json.loads(out.stdout)

    def keys_typed(self):
        """The lines typed into the panes, each as tmux was given it."""
        return re.findall(r"send-keys -t %7 -l -- (.*?) ; run-shell", self.calls.read_text()) if self.calls.exists() else []

    def ticked(self):
        path = self.tmp / "claude" / "flowkit" / "board-ticks.json"
        return sorted(json.loads(path.read_text())["ticks"]) if path.exists() else []

    def test_done_ticks_a_to_do_and_tells_the_session_that_waits_for_it(self):
        ident = self.waiting_session()
        code, answer = self.start_done(self.NEED_KEY, "--dry-run")
        self.assertEqual((code, answer["result"], answer["told"], answer["session"]["id"], self.ticked(), self.keys_typed()),
                         (0, "dry-run", None, self.SID, [], []))
        self.set_flag(time.time() - 600)  # nothing is started, so no gate applies
        code, answer = self.start_done(self.NEED_KEY)
        self.assertEqual((code, answer["result"], answer["told"], answer["name"], answer["story"], answer["step"], answer["ticked"]),
                         (0, "told", "s4", "s4", "st", self.NEED_KEY, True))
        self.assertEqual((self.keys_typed(), self.ticked()), (['Done by me: "Tap Allow"'], [self.NEED_KEY]))
        self.assertEqual(answer, json.loads((PLUGIN / "tests" / "fixtures" / "start" / "done-told.json").read_text()))
        self.assertFalse(self.needs.exists(), "the wait is over: the minute tick has nobody to tell")
        self.assertRegex(self.story.read_text().splitlines()[-1], r'^> told s4 · \d{4}-\d\d-\d\d \d\d:\d\d · Done by me: "Tap Allow"$')
        self.assertEqual(self.handoff("needs-pass").stdout, "")
        self.assertEqual(self.start_done(self.NEED_KEY)[1]["refused"], "gone", "nobody waits for it any more")
        # by its id, with an answer; at work it reads the line at its next step
        self.waiting_session(status="busy")
        code, answer = self.start_done(ident, "--answer", "- 42, and no more")
        self.assertEqual((code, answer["result"], answer["step"], self.ticked()), (0, "told", self.NEED_KEY, [self.NEED_KEY]))
        self.assertEqual(self.keys_typed(), ['Done by me: "Tap Allow" — - 42, and no more'])

    def test_done_opens_the_to_do_again_where_the_session_takes_no_line(self):
        for screen, in_mode, why in (("│ > \n  Do you want to go on?\n ❯ 1. Yes\n   2. No\n", "0", "it asks something now"),
                                     ("│ > half a line\n", "0", "a line half typed stands in its prompt box"),
                                     ("│ > \n", "1", "its pane is in tmux's copy mode")):
            ident = self.waiting_session(screen, in_mode)
            before = self.story.read_text()
            code, answer = self.start_done(ident)
            self.assertEqual((code, answer["result"], answer["refused"], answer["ticked"], answer["told"]), (20, "refused", "untold", False, None), why)
            self.assertEqual(answer["text"], f"s4 was not told, and the to-do stays open: {why}")
            if "asks" in why:
                self.assertEqual(answer, json.loads((PLUGIN / "tests" / "fixtures" / "start" / "refused-done-untold.json").read_text()))
            self.assertEqual((self.ticked(), self.keys_typed(), self.needs.exists(), self.story.read_text()), ([], [], True, before), why)
            told = self.tmp / "claude" / "flowkit" / "told.jsonl"
            self.assertEqual(told.read_text() if told.exists() else "", "", "a line that was refused is noted nowhere")

    def test_done_leaves_the_tick_where_the_terminal_gave_no_answer_and_the_minute_tick_tells(self):
        self.waiting_session()
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True):
            handoff = self.need_module()
            with mock.patch.object(handoff, "send", return_value=(None, "no answer (TimeoutExpired)")), contextlib.redirect_stdout(out):
                self.assertEqual(handoff.start(["done", self.NEED_KEY, "--answer", "two litres"]), 0)
        answer = json.loads(out.getvalue())
        self.assertEqual((answer["result"], answer["told"], answer["ticked"], self.ticked()), ("ticked", None, True, [self.NEED_KEY]))
        self.assertIn("s4 is told within a minute", answer["text"])
        self.assertTrue(self.needs.exists())
        stopped = self.tmp / "claude" / "flowkit" / "stopped" / f"{self.SID}.json"
        stopped.parent.mkdir(parents=True, exist_ok=True)
        stopped.write_text(json.dumps({"session": self.SID, "since": 1, "at": 1, "words": "I wait."}))
        self.assertEqual(self.handoff("needs-pass").stdout, "need s4: told that it is ticked\n")
        self.assertEqual(self.keys_typed(), ['Done by me: "Tap Allow" — two litres'], "the line of that Done, their answer in it")
        self.assertRegex(self.story.read_text().splitlines()[-1], r'^> told s4 · \d{4}-\d\d-\d\d \d\d:\d\d · Done by me: "Tap Allow" — two litres$')
        self.assertEqual((self.needs.exists(), stopped.exists()), (False, False), "told: it goes on, and has not sat at its prompt since")
        # ticked by another road: nobody knows who
        self.waiting_session()
        self.no_ticks(**{self.NEED_KEY: True})
        stopped.write_text(json.dumps({"session": self.SID, "since": 1, "at": 1, "words": "I wait."}))
        self.handoff("needs-pass")
        self.assertEqual(self.keys_typed(), ['flowkit: your to-do "Tap Allow" is ticked on the board (who ticked is not kept): go on if that settles it'])
        self.assertEqual((self.needs.exists(), stopped.exists()), (False, False))

    def test_a_session_s_done_is_not_the_user_s(self):
        self.waiting_session()
        sessions = self.tmp / "claude" / "sessions"
        (sessions / f"{os.getpid()}.json").write_text(json.dumps({"sessionId": self.NEED_SID, "name": "st-coord", "kind": "interactive"}))
        before = self.story.read_text()
        stopped = self.tmp / "claude" / "flowkit" / "stopped" / f"{self.SID}.json"
        stopped.parent.mkdir(parents=True, exist_ok=True)
        stopped.write_text(json.dumps({"session": self.SID, "since": 1, "at": 1, "words": "I wait."}))
        code, answer = self.start_done(self.NEED_KEY)
        self.assertEqual((code, answer["result"]), (0, "told"))
        self.assertEqual(self.keys_typed(), ['flowkit: session st-coord marked your to-do done: "Tap Allow"'])
        self.assertFalse(stopped.exists(), "a line of flowkit's, which the prompt hook leaves: the Done takes the record away")
        self.assertEqual(self.story.read_text(), before, "a told line is one of the user's")
        # its own: ticked, and nothing is typed into it
        self.waiting_session()
        (sessions / f"{self.pid}.json").rename(sessions / f"{os.getpid()}.json")
        code, answer = self.start_done(self.NEED_KEY)
        self.assertEqual((code, answer["result"], answer["told"], self.ticked(), self.keys_typed(), self.needs.exists()),
                         (0, "ticked", None, [self.NEED_KEY], [], False))
        (sessions / f"{os.getpid()}.json").unlink()

    def test_done_and_the_minute_tick_never_both_tell_a_session(self):
        self.waiting_session()
        stub = self.tmp / "bin" / "tmux"
        stub.write_text(stub.read_text().replace("*) echo tmux", f"*) touch {self.tmp / 'typing'}; sleep 0.6; echo tmux"))
        done = subprocess.Popen(["python3", str(HANDOFF), "start", "done", self.NEED_KEY], stdout=subprocess.PIPE, text=True, env=self.env)
        deadline = time.time() + 20
        while not (self.tmp / "typing").exists() and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.ticked(), [self.NEED_KEY], "ticked first, so the pass below finds a to-do whose session may not know")
        said = self.handoff("needs-pass").stdout
        self.assertEqual((json.loads(done.communicate(timeout=20)[0])["result"], said, self.keys_typed()), ("told", "", ['Done by me: "Tap Allow"']))

    def test_done_takes_an_answer_to_a_session_that_waits_and_one_to_do_at_a_time(self):
        parts = " What happened: a. Why you: b. What to do: c. What to expect: d."
        self.waiting_session(more=f"## st-s1 · 2026-12-01 10:05\nFOR ME\n1. Buy milk{parts}\nNext: none\n")
        milk = "st|st-s1|buy milk"
        code, answer = self.start_done(milk, "--answer", "two litres")
        self.assertEqual((code, answer["refused"], self.ticked()), (16, "gone", []))
        self.assertIn("nobody takes the answer", answer["text"])
        for wrong in ((self.NEED_KEY, milk), (self.NEED_KEY, "--answer", " "), (self.NEED_KEY, "--answer", "two\nlines")):
            code, answer = self.start_done(*wrong)
            self.assertEqual((code, answer["refused"], self.ticked(), self.keys_typed()), (2, "usage", [], []), wrong)
        code, answer = self.start_done("0123456789")
        self.assertEqual((code, answer["refused"], answer["text"]), (16, "gone", "no story lists a to-do of the id 0123456789 any more"))

    def test_the_minute_tick_says_a_to_do_withdrawn_or_left_out(self):
        self.waiting_session()
        drop = json.dumps([{"key": self.NEED_KEY, "do": "drop", "why": "the phone broke", "by": "st-coord"}])
        board = PLUGIN / "shims" / "flowkit-board"
        self.assertEqual(subprocess.run([str(board), "apply", "-"], input=drop, capture_output=True, text=True, env=self.env).returncode, 0)
        self.assertEqual(self.handoff("needs-pass").stdout, "need s4: told that it is ticked\n")
        self.assertEqual(self.keys_typed(), ['flowkit: your to-do "Tap Allow" was withdrawn by st-coord: the phone broke; it was not marked '
                                             "done: go on without it, or close (/handoff:close)"])
        self.waiting_session()
        self.assertEqual(subprocess.run([str(board), "apply", "-"], input=json.dumps([{"key": self.NEED_KEY, "do": "drop"}]), capture_output=True,
                                        text=True, env=self.env).returncode, 0)
        self.handoff("needs-pass")
        self.assertEqual(self.keys_typed(), ['flowkit: your to-do "Tap Allow" was withdrawn by the user; it was not marked done: go on '
                                             "without it, or close (/handoff:close)"], "a drop with no name is theirs")
        self.waiting_session(more="## Final report · 2026-12-01 11:00\nDONE\n- all\nNext: none\n", screen="│ > half\n")
        self.assertEqual(self.handoff("needs-pass").stdout, "need s4: draft\n", "tried again a minute on")
        self.assertTrue(self.needs.exists())
        (self.tmp / "screen").write_text("│ > \n")
        self.assertEqual(self.handoff("needs-pass").stdout, "need s4: told that it is gone\n")
        self.assertEqual(self.keys_typed(), ['flowkit: your to-do "Tap Allow" is no longer listed in st: it was not marked done; go on '
                                             "without it, or close (/handoff:close)"])

    def test_a_line_another_session_types_is_no_line_of_the_user_s_own(self):
        self.waiting_session()
        self.needs.unlink()
        mark, relays = self.mark(self.SID), self.tmp / "claude" / "flowkit" / "relays"
        notes = lambda: sorted(relays.glob("*.json")) if relays.exists() else []

        def own(text, **data):
            """Whether the session's own prompt hook takes this prompt for a line of the user's own; `typed`, the gate's, is stamped either way."""
            mark.write_text(json.dumps({"prompted": True, "typed": 0, "own": 0}))
            self.context(10, text, sid=self.SID, name="s4") if text else self.handoff("context", stdin=json.dumps({"session_id": self.SID, **data}))
            seen = json.loads(mark.read_text())
            self.assertGreater(seen["typed"], time.time() - 60, text)
            return seen["own"] == seen["typed"]

        mark.unlink(missing_ok=True)
        self.context(10, "The brief.", sid=self.SID, name="s4")
        self.assertEqual(json.loads(mark.read_text())["own"], 0, "a hook of this release always writes it")
        self.assertTrue(own("go on"))
        for verb in (("type", "s4"), ("hand", "s4"), ("type", "--place", "%7")):
            code, _ = self.said(*verb, "go on;  and   then", CLAUDECODE="1")
            line = self.keys_typed()[-1]
            self.assertEqual((code, line.startswith("go on;  and   then"), len(notes())), (0, True, 1), verb)
            self.assertNotIn("go on", notes()[0].read_text(), "never its words")
            self.assertTrue(own("something else"), verb)
            self.assertFalse(own(f"half a line {line}"), "its end is the session's line")
            self.assertEqual((notes(), own(line)), ([], True), "used once")
        self.assertEqual(self.said("type", "s4", "go on")[0], 0)
        self.assertEqual((notes(), own("go on")), ([], True), "typed by an app or a shell of the user's")
        # a long paste comes with two tags around it; a note older than ten minutes counts no more
        many = "\n".join(f"line {n}" for n in range(60))
        paste = f'\n\n<pasted_content id="d7dd">\n{many}\n</pasted_content id="d7dd">\n'
        self.assertEqual(self.said("type", "s4", many, CLAUDECODE="1")[0], 0)
        self.assertFalse(own(paste))
        self.assertEqual(self.said("type", "s4", many, CLAUDECODE="1")[0], 0)
        os.utime(notes()[0], (time.time() - 601,) * 2)
        self.assertTrue(own(paste))
        (self.tmp / "screen").write_text("│ > half a line\n")
        self.assertEqual((self.said("type", "s4", "go on", CLAUDECODE="1")[0], notes()), (5, []), "refused: taken back")
        # a question that another session's keys answered
        answered = dict(hook_event_name="PostToolUse", tool_name="AskUserQuestion")
        self.assertTrue(own(None, **answered))
        self.assertEqual(self.said("key", "s4", "enter")[0], 0)
        self.assertTrue(own(None, **answered), "the user's own keys, through an app")
        self.assertEqual(self.said("key", "s4", "enter", CLAUDECODE="1")[0], 0)
        self.assertFalse(own(None, **answered))
        os.utime(relays / f"{self.SID}.keys", (time.time() - 61,) * 2)
        self.assertTrue(own(None, **answered))

    def test_a_prompt_of_the_user_s_names_the_to_do_its_session_waits_for(self):
        ident = self.waiting_session()
        said = lambda prompt: self.context(10, prompt, sid=self.SID, name="s4")
        self.assertIsNone(said("The brief."), "a first prompt is a launch's")
        for theirs in ("<task-notification>done</task-notification>", "From session b, not the user. Go on.", "flowkit: close now"):
            self.assertIsNone(said(theirs), theirs)
        self.assertEqual(said("What does the build do?"), (
            'This session waits for a to-do of the user\'s, still open on their list: "Tap Allow" (key st|s4|tap allow). Where what they '
            f"wrote settles it, mark it done with `flowkit-start done {ident}`; nothing else takes it off."))
        self.no_ticks(**{self.NEED_KEY: True})
        self.assertIsNone(said("Did it."), "ticked: it is done, and the session is told by whoever marked it")

    NET_REPLY = ("The build is ready and waits for the phone.\n\n**DONE**\n- built\n\n**FOR ME**\n1. Unlock the phone, then say so "
                 "here. It needs your hands.\n\n**OPEN**\n- nothing\n")

    def lease_put(self, sid, **more):
        """The device `phone` held by the session `sid`, as capacity.py keeps a hold."""
        path = self.tmp / "claude" / "capacity" / "resources" / "phone.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"session": sid, "name": "x", "taken": time.time() - 3600, **more}))

    def net_setup(self, story=None, **session):
        """need_setup's live session st-s1, launched into the story st and at work since then, its hooks its own."""
        self.need_setup(**({} if story is None else {"story": story}))
        path = self.tmp / "claude" / "sessions" / f"{os.getpid()}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "startedAt": 1000 * time.mktime((2026, 12, 1, 10, 0, 20, 0, 0, -1)),
                                    **session}))
        self.env["CLAUDE_PID"] = str(os.getpid())
        self.stopped = self.tmp / "claude" / "flowkit" / "stopped" / f"{self.NEED_SID}.json"
        self.mark(self.NEED_SID).unlink(missing_ok=True)

    def turn_ends(self, reply=NET_REPLY, **data):
        """The Stop hook at the end of a turn with this reply: why the turn goes on, None where it ends there."""
        out = self.handoff("api-ok", stdin=json.dumps({
            "session_id": self.NEED_SID, "hook_event_name": "Stop", "prompt_id": "p1", "stop_hook_active": False,
            "last_assistant_message": reply, **data}))
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        if not out.stdout:
            return None
        said = json.loads(out.stdout)
        self.assertEqual(sorted(said), ["decision", "reason"])
        self.assertEqual(said["decision"], "block")
        return said["reason"]

    def test_net_sends_a_turn_on_once_whose_reply_alone_holds_a_step_of_the_user_s(self):
        self.net_setup()
        retry = self.tmp / "claude" / "flowkit" / "retry" / f"{self.NEED_SID}.json"
        retry.parent.mkdir(parents=True, exist_ok=True)
        retry.write_text("{}")
        why = self.turn_ends()
        self.assertTrue(why.startswith('flowkit: this reply asks the user for a step under FOR ME that nothing but the reply holds: "Unlock '
                                       'the phone, then say so here. It needs your hands". Write it as a to-do now'), why)
        self.assertEqual((self.stopped.exists(), retry.exists()), (False, True), "the turn has not ended: nothing is noted of it")
        # the words hold the command as it runs, by this script's own path
        command = why[why.index("python3 "):why.index("STEP\n\n") + 5]
        self.assertIn(f"python3 {HANDOFF} need st <<'STEP'\n", command)
        for blank, said in (("<the step, on one line>", "Unlock the phone"), ("<what led to it, for someone who has not read this session>", "a."),
                            ("<why it needs their hands>", "b."), ("<each thing to do, with its link, path or command>", "c."),
                            ("<what they see then, and what you do next>", "d.")):
            self.assertIn(blank, command)
            command = command.replace(blank, said)
        out = subprocess.run(["sh", "-c", command], capture_output=True, text=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertIsNone(self.turn_ends("Written as a to-do; I wait for your Done.", stop_hook_active=True))
        self.assertEqual((json.loads(self.stopped.read_text())["words"], retry.exists()), ("Written as a to-do; I wait for your Done.", False))
        self.assertIsNone(self.turn_ends(), "a to-do of its own is open: one at a time")
        self.no_ticks(**{"st|st-s1|unlock the phone": True})
        self.assertIsNotNone(self.turn_ends(), "that one is done, and this reply asks for something nobody is told of")
        self.assertIsNone(self.turn_ends(stop_hook_active=True), "a turn is stopped once, whatever the session made of it")

    def test_net_lets_a_turn_end_that_asks_nothing_new_or_is_none_of_its_business(self):
        self.net_setup()
        for what, reply in (("no block", "The build is ready."), ("in passing", "Nothing is FOR ME: the build runs."),
                            ("nothing", "Done.\n\nFOR ME\nNothing."), ("nothing, and more", "**FOR ME**\n1. Nothing new. The step is in the close above."),
                            ("none of", "FOR ME: None from this session; the two to-dos are in their own stories.")):
            self.assertIsNone(self.turn_ends(reply), what)
        self.assertIsNone(self.turn_ends(agent_id="a1"), "a subagent's")
        self.assertFalse(self.stopped.with_name("a1.json").exists())
        head, step = "# st\n> launched st-s1 · 2026-12-01 10:00 · by you\n", "FOR ME\n1. Unlock the phone, then say so here. It needs your hands."
        close = "\n## {} · 2026-12-01 {}\n{}\nNext: none\n"
        self.net_setup(head + close.format("st-s0", "09:50", step))
        self.assertIsNone(self.turn_ends(), "the story lists that step")
        self.no_ticks(**{"st|st-s0|unlock the phone, then say so here. it needs your hands.": True})
        self.assertIsNone(self.turn_ends(), "done or not")
        self.net_setup(head + close.format("st-s1", "10:20", "FOR ME\n1. Unlock the phone."))
        self.assertIsNone(self.turn_ends(), "it has closed: its close said it in other words")
        self.net_setup("# st\n" + close.format("st-s1", "09:00", "FOR ME\nNothing.") + head[5:])
        self.assertIsNotNone(self.turn_ends(), "a close before its launch is an earlier session's of that name")
        for what, session in (("a reporter", {"name": "st-report"}), ("a name of two words", {"name": "the build"}), ("no name", {"name": ""}),
                              ("a session of no story", {"name": "notes"}), ("another process's file", {"sessionId": "0a1b2c3d"})):
            self.net_setup("# st\n> launched st-s1 · 2026-12-01 10:00 · by you\n> launched st-report · 2026-12-01 10:00 · by you\n", **session)
            self.assertIsNone(self.turn_ends(), what)
        self.net_setup()
        self.assertIsNone(self.context(10, "/handoff:close spawn", sid=self.NEED_SID, name="st-s1"))
        self.assertIsNone(self.turn_ends(), "a close runs")
        self.assertIsNone(self.context(10, "<task-notification>done</task-notification>", sid=self.NEED_SID, name="st-s1"))
        self.assertIsNotNone(self.turn_ends(), "the next prompt ends that")
        kept = self.tmp / "claude" / "flowkit" / "sessions.json"
        kept.write_text(json.dumps({"sessions": {self.NEED_SID: {"role": "coordinator"}}, "places": {}}))
        self.assertIsNone(self.turn_ends(), "a coordinator, whatever story names it")
        kept.unlink()
        for what, lease, stops in (("under way", {"phase": "testing"}, False), ("ready for them", {"phase": "ready", "readyUntil": time.time() + 600}, False),
                                   ("never started", {"phase": "ready", "readyUntil": time.time() - 600}, True), ("still prepared", {}, True),
                                   ("another session's", {"phase": "testing", "session": "0b"}, True)):
            self.lease_put(self.NEED_SID, **lease)
            self.assertEqual(self.turn_ends() is not None, stops, f"a test of theirs on its devices, {what}")

    def test_net_tells_a_session_to_close_while_the_user_is_away(self):
        self.net_setup()
        self.set_flag(time.time() - 600)
        why = self.turn_ends(self.NET_REPLY.replace("**OPEN**", "2. Charge it.\n\n**OPEN**"))
        self.assertIn('for 2 steps under FOR ME that nothing but the reply holds: "Unlock the phone, then say so here. It needs your hands" and 1 more.', why)
        self.assertIn("The user is away, so nobody reads it. Close now (/handoff:close) with them under FOR ME, the step the work waits for "
                      "ended in `Starts: <next session>`", why)
        self.assertNotIn(" need st", why)
        self.mark(self.NEED_SID).write_text(json.dumps({"prompted": True, "typed": time.time() - 60}))
        self.assertIn(" need st <<'STEP'", self.turn_ends(), "typed to it a minute ago: there, as for a question")
        self.set_flag(time.time() + 600)
        self.mark(self.NEED_SID).unlink()
        why = self.turn_ends(self.NET_REPLY.replace("**OPEN**", "2. Charge it.\n\n**OPEN**"))
        self.assertIn("Write the one this session waits for as a to-do now", why, "not in effect yet")
        self.assertIn("One to-do at a time: the next once this one is done, or close with all of them under FOR ME", why)

    def test_net_reads_a_reply_as_a_close_is_read_its_headings_too(self):
        handoff = self.need_module()
        for reply, steps in (
                ("## Start\nIt runs.\n\n**FOR ME**\n1. Tap Allow", ["Tap Allow"]),
                ("### FOR ME\n1. Tap Allow\n   What to do: c.\n\n### What I did\n- built it", ["Tap Allow What to do: c."]),
                ("## **FOR ME** (1)\n- Tap Allow", []),
                ("**FOR ME:** Tap Allow\n**LEFT**\n- the review", ["Tap Allow"]),
                ("## x · 2026-12-01 10:00\nFOR ME\n1. Tap Allow\nNext: none", ["Tap Allow"]),
                ("> need a · b\nFOR ME\n1. Tap Allow\nOPEN\n- a thing", ["Tap Allow"]),
                ("FOR ME\n1. No step left\n2. Tap Allow", ["Tap Allow"]), ("", [])):
            self.assertEqual(handoff.reply_steps(reply), steps, reply)

    def test_a_session_s_story_is_the_board_s(self):
        """The board's tests read the same cases (tests/fixtures/owner.ts, a copy)."""
        handoff = self.need_module()
        for case in json.loads((PLUGIN / "tests" / "fixtures" / "owner.json").read_text(encoding="utf-8")):
            handoff.STORIES = Path(tempfile.mkdtemp(dir=self.tmp))
            for slug, text in case["stories"].items():
                (handoff.STORIES / f"{slug}.md").write_text(text, encoding="utf-8")
            (handoff.STORIES / "shop.reply.md").write_text(f"> launched {case['name']} · 2026-12-31 10:00 · by you\n", encoding="utf-8")
            self.assertEqual(handoff.story_holding(case["name"])[0], case["story"], case["case"])

    def test_a_stopped_session_s_last_words_stand_until_somebody_sends_it_a_line(self):
        self.net_setup()
        kept = lambda: json.loads(self.stopped.read_text()) if self.stopped.exists() else None
        said = lambda text, **data: self.context(10, text, sid=self.NEED_SID, name="st-s1", **data)
        said("The brief.")
        before = time.time()
        self.turn_ends("The build runs.\n\nIt takes ten minutes.\n")
        first = kept()
        self.assertEqual((sorted(first), first["session"], first["words"]),
                         (["at", "session", "since", "words"], self.NEED_SID, "The build runs.\n\nIt takes ten minutes."))
        self.assertTrue(before <= first["since"] == first["at"] <= time.time())
        self.assertEqual((self.stopped.stat().st_mode & 0o777, self.stopped.parent.stat().st_mode & 0o777), (0o600, 0o700))
        for theirs in ("<task-notification>done</task-notification>", 'flowkit: your to-do "x" is ticked on the board', "wake: s4",
                       "away since 2026-12-16 00:34: I am off."):
            said(theirs)
            self.turn_ends("x" * 700 if theirs.startswith("<") else "")
            self.assertEqual((kept()["since"], kept()["words"]), (first["since"], "x" * 599 + "…"), "since then, with the newest words it said")
            self.assertGreater(kept()["at"], first["at"])
        for theirs in ("What is left?", "From session b, not the user. Go on.", "<cross-session-message from=\"b\">Go on.</cross-session-message>",
                       'Done by me: "Tap Allow"', "/handoff:close"):
            said(theirs)
            self.assertIsNone(kept(), theirs)
            self.turn_ends("On it.")
            self.assertGreater(kept()["since"], first["since"], theirs)
        self.handoff("context", stdin=json.dumps({"session_id": self.NEED_SID, "hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion"}))
        self.assertIsNone(kept(), "an answered question is a line too")
        self.turn_ends("On it.")
        os.utime(self.stopped, (time.time() - 31 * 86400,) * 2)
        self.handoff("refresh", str(PLUGIN))
        self.assertIsNone(kept(), "gone with the session's other marks")



if __name__ == "__main__":
    unittest.main()
