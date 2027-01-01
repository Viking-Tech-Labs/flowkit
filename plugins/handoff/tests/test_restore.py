"""Run with `python3 -m unittest discover plugins/handoff/tests`. restore.py in the world of restart.py's tests: a config folder of the
test's own, a command line that is made up, the test's own clock. What tmux is asked is written down; no session is started."""
import contextlib
import importlib.util
import io
import json
import os
import unittest
from unittest import mock

import test_restart
from test_restart import OTHER, PLUGIN, SID, T, result, stamped, tool

GUARD = '{"permissions":{"deny":["Edit(//Users/me/shop/**)"]}}'
FREE = "flowkit: the computer was restarted, and this session was taken up again at "
TAIL = " The files under /tmp are gone, your scratchpad among them. With nothing under way, say so in one line and end your turn."


END = {"type": "system", "subtype": "turn_duration", "timestamp": stamped(T - 100)}  # the turn is over


class Back(test_restart.World):
    def setUp(self):
        super().setUp()
        self.transcript(END)
        spec = importlib.util.spec_from_file_location("flowkit_restore", PLUGIN / "scripts" / "restore.py")
        self.o = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.o)
        self.o.restart, self.o.handoff, self.o.capacity, self.o.backend = self.r, self.r.handoff, self.r.capacity, self.r.backend
        self.o.time = self.clock
        self.conf = self.tmp / "xdg" / "flowkit" / "handoff.conf"
        self.claim = {"story": "st", "adhoc": False, "workspace": "app", "role": "", "launched": True}

    def line(self, *words, **env):
        """What the pass keeps of the session with that command line and environment."""
        self.started(*words, **{"TMUX": "/private/tmp/tmux-501/work,1,0", **env})
        got = self.o.line({"pid": self.pid})
        return {"process": [self.pid, int((T - 9000) * 1000)], **got, "claim": self.claim, "named": True, "remote": False}

    def was(self, sid=SID, **more):
        return {"id": sid, "name": "s4", "cwd": str(self.repo), "pane": "shop:@1.%2", "seen": T - 60, **more}

    def job(self, kept, **more):
        return self.o.job(self.was(**more), kept, T)

    def refused(self, kept, text, **more):
        with self.assertRaises(self.r.Refused) as said:
            self.job(kept, **more)
        self.assertEqual(str(said.exception), text)

    def another(self, sid):
        """A second session's transcript, the same as the first one's."""
        path = self.transcript(END)
        path.with_name(f"{sid}.jsonl").write_text(path.read_text())


class Kept(Back):
    def test_what_is_kept_of_a_command_line_is_all_but_the_prompt_and_what_belongs_to_a_start(self):
        kept = self.line("--settings", GUARD, "--model", "opus", "--effort", "low", "--name", "s4", "--remote-control", "--chrome", "the prompt",
                         ANTHROPIC_BASE_URL="http://x", CLAUDE_CONFIG_DIR="/c")
        self.assertEqual({k: kept[k] for k in ("flags", "lost", "model", "effort", "called", "connected", "login", "variables", "server", "program")}, {
            "flags": ["--settings", GUARD, "--chrome"], "lost": [], "model": "opus", "effort": "low", "called": True, "connected": True, "login": "/c",
            "variables": ["ANTHROPIC_BASE_URL"], "server": "work", "program": str(self.tmp / "bin" / "claude")})
        self.assertEqual(self.line("--dangerously-skip-permissions")["flags"], ["--dangerously-skip-permissions"], "whether it still does is said later")
        self.assertIsNone(self.line("--print", "x")["flags"])
        self.r.process = lambda pid: None
        self.assertEqual(self.o.line({"pid": self.pid}), {"flags": None})

    def test_a_session_comes_back_with_its_flags_on_the_model_it_had_last(self):
        job = self.job(self.line("--settings", GUARD, "--model", "opus", "--dangerously-skip-permissions"))
        self.assertEqual({k: job[k] for k in ("session", "name", "folder", "flags", "model", "effort", "message", "hand", "server", "tmux", "boot", "pid")}, {
            "session": SID, "name": "s4", "folder": str(self.repo), "flags": ["--settings", GUARD], "model": "claude-opus-5-5", "effort": "high",
            "message": "", "hand": False, "server": "work", "tmux": "shop", "boot": "flowkit-capacity restore", "pid": self.pid})
        self.transcript(END, mode="bypassPermissions")
        self.assertIn("--dangerously-skip-permissions", self.job(self.line("--dangerously-skip-permissions"))["flags"], "it still bypassed them")
        (self.claude / "session-stats" / f"{SID}.json").unlink()
        job = self.job(self.line("--model", "opus", "--effort", "low"), aside=True)
        self.assertEqual((job["model"], job["effort"], job["boot"]), ("opus", "low", "flowkit-capacity restore --beside"), "with no status line: as it was started")
        self.assertEqual((self.job(self.line())["model"], self.job(self.line())["effort"]), (None, None))

    def test_a_session_whose_start_cannot_be_given_again_stays_and_its_line_says_why(self):
        by_hand = f"how it was started is not known, so what it had would be lost: `claude --resume {SID}` in {self.repo} takes it up again"
        self.refused(None, by_hand)
        self.refused({"flags": None}, by_hand)
        self.refused(self.line("--guard", "x"), "it was started with --guard, which flowkit does not know and cannot give it again")
        gone = str(self.tmp / "orders.md")
        self.refused(self.line("--append-system-prompt-file", gone), f"a file its command line names is gone: {gone}")
        self.refused({**self.line(), "program": gone}, f"its claude is gone: {gone}")
        self.conf.write_text("git_push=off\n")
        settings = self.tmp / "own.json"
        settings.write_text("{}")
        kept = self.line("--settings", str(settings))
        with self.assertRaises(self.r.Refused) as said:
            self.job(kept)
        self.assertIn("git_push of", str(said.exception))
        self.claim["launched"] = False
        self.assertEqual(self.job(kept)["flags"], ["--settings", str(settings)], "started by hand: handoff.conf takes nothing from it")
        self.repo.rename(self.tmp / "elsewhere")
        self.refused(self.line(), f"its folder is gone: {self.repo}")

    def words(self, *rows, seen=T - 60):
        return self.o.first_words(self.transcript(*rows), T - 9000, seen, T)

    def test_only_a_session_that_was_cut_off_or_lost_something_of_its_own_is_told_anything(self):
        end, asked = END, {"type": "user", "timestamp": stamped(T - 200), "message": {"content": "do it"}}
        cut = " That cut off your turn: look at what it left half done, then carry on from where you were."
        self.assertEqual(self.words(end), "", "it stood at its prompt")
        self.assertEqual(self.words(end, {**asked, "message": {"content": "[Request interrupted by user]"}}), "", "its user stopped it")
        limit = {"type": "assistant", "timestamp": stamped(T - 150), "uuid": "e1", "isApiErrorMessage": True, "error": "rate_limit",
                 "message": {"content": [{"type": "text", "text": "You've hit your limit"}]}}
        self.assertEqual(self.words(end, asked, limit), "", "a usage limit or an error of the API stopped it: nobody told it to carry on")
        for rows in ([end, asked], [end, asked, tool(T - 90, "Bash", "t1", command="x")], [end, asked, tool(T - 90, "Bash", "t1"), result(T - 80, "t1")]):
            said = self.words(*rows)
            self.assertTrue(said.startswith(FREE) and said.endswith("." + cut + TAIL), said)
        said = self.words(asked, tool(T - 90, "AskUserQuestion", "t2"))
        self.assertIn(" The question you had asked the user is gone with it, unanswered: ask it again, and wait for the answer. The files", said)
        said = self.words(tool(T - 500, "Monitor", "t3", description="the pipeline"), result(T - 500, "t3", taskId="m1"),
                          tool(T - 400, "Bash", "t4", command="x"), result(T - 400, "t4", backgroundTaskId="b1"),
                          tool(T - 300, "CronCreate", "t5"), result(T - 300, "t5", id="c1"), end)
        self.assertIn(". What you had in the background has stopped (the pipeline, a command): look at how things stand first", said)
        self.assertNotIn("cut off", said)
        wakeup = [tool(T - 530, "ScheduleWakeup", "t6", delaySeconds=500), result(T - 530, "t6"), end]
        self.assertEqual((self.words(*wakeup, seen=T - 20), "(a wakeup)" in self.words(*wakeup)), ("", True), "one that was due while the computer was off")


class Opens(Back):
    """bring_back() with tmux and the typed line stood in for: who is opened where, and what is said of the rest."""

    def setUp(self):
        super().setUp()
        self.asked, self.server, self.comes, self.panes, self.jobs = [], {"runs": False, "settled": None}, lambda job: ({"pid": 1}, ""), iter(range(1, 99)), []
        self.t = self.r.backend.TMUX
        for name, does in (("stand", self.stood),
                           ("restores", lambda: False), ("restored", self.over),
                           ("reopened", self.opened)):
            patch = mock.patch.object(self.t, name, does)
            patch.start()
            self.addCleanup(patch.stop)
        self.r.backend.server = lambda sock, sess: dict(self.server)
        self.r.listed = self.listed
        self.table("1 0 launchd\n")
        self.r.capacity.write_json(self.r.capacity.running_path(), {"version": 1, "before": {"sessions": [self.was()]}})

    def stood(self, sess, env):
        self.asked.append(("stand", os.environ["FLOWKIT_TMUX_SOCKET"], sess, env))
        self.server = {**self.server, "runs": True}

    def over(self):
        self.asked.append(("over", os.environ["FLOWKIT_TMUX_SOCKET"]))
        self.server = {**self.server, "settled": True}

    def opened(self, launch):
        self.asked.append(("open", launch.target, launch.story, launch.adhoc, launch.name, launch.cwd, launch.fresh))
        return f"%{next(self.panes)}"

    def listed(self, job, looks):
        path = self.r.job_file(job["session"])
        self.jobs.append((json.loads(path.read_text()), path.stat().st_mode & 0o777))
        return self.comes(job)

    def back(self, *sessions, lines=None, **claim):
        self.claim.update(claim)
        sessions = list(sessions) or [self.was()]
        ran = self.o.bring_back(sessions, {s["id"]: self.line() for s in sessions} if lines is None else lines, {"HOME": "/h"}, T)
        self.assertEqual((ran["code"], ran["said"]), (0, ran["lines"][-1]))
        self.stayed = ran["stayed"]
        return ran["lines"]

    def opens(self):
        return [each[1:] for each in self.asked if each[0] == "open"]

    def test_the_server_is_started_the_sessions_opened_in_their_old_order_and_launches_let_in(self):
        third = OTHER[:-1] + "9"
        self.another(OTHER), self.another(third)
        said = self.back(self.was(third, name="s10", pane="shop:@10.%11"), self.was(OTHER, name="s9", pane="shop:@9.%10"), self.was(pane="lab:@1.%3"))
        self.assertEqual(said, ["3 of 3 taken up again"])
        self.assertEqual([each[:3] for each in self.asked], [
            ("stand", "work", "lab"), ("stand", "work", "shop"), ("open", "work/lab", "st"), ("open", "work/shop", "st"), ("open", "work/shop", "st"), ("over", "work")])
        self.assertEqual([(name, cwd, fresh) for _, _, _, name, cwd, fresh in self.opens()], [(name, str(self.repo), True) for name in ("s4", "s9", "s10")])
        self.assertEqual((self.asked[0][3], {mode for _, mode in self.jobs}), ({"HOME": "/h"}, {0o600}))
        self.assertEqual((list((self.claude / "flowkit" / "restarts").glob("*.json")), "FLOWKIT_TMUX_SOCKET" in os.environ), ([], False), "nothing is left over")

    def test_each_goes_where_its_launch_went_and_one_started_by_hand_into_a_tab_of_its_own(self):
        for claim, group in (({"story": "st"}, ("st", False)), ({"story": "", "adhoc": True}, ("adhoc", True)),
                             ({"story": "", "adhoc": True, "role": "coordinator"}, ("coord", True)),
                             ({"story": "", "adhoc": False, "launched": False, "role": "coordinator"}, ("", False))):
            self.asked.clear()
            self.back(**claim)
            self.assertEqual([each[1:3] for each in self.opens()], [group], claim)
            self.assertEqual(self.jobs[-1][0]["hand"], not self.claim["launched"])

    def test_a_server_that_may_still_restore_its_own_is_waited_for(self):
        def settles():
            self.server = {"runs": True, "settled": self.clock.now >= T + 90}
        new, young, old = {"runs": False, "settled": None}, {"runs": True, "settled": False}, {"runs": True, "settled": True}
        for before, restores, waited in ((new, False, 0), (new, True, 90), (young, False, 90), (old, False, 0)):
            self.clock.now, self.server, self.clock.each, made = T, before, [settles], []
            with mock.patch.object(self.t, "restores", lambda: restores), \
                    mock.patch.object(self.t, "stand", lambda sess, env: (made.append(self.clock.now - T), self.stood(sess, env))):
                self.assertEqual(self.back(), ["1 of 1 taken up again"])
            self.assertIn(self.clock.now - T, range(waited, waited + 3), (before, restores))
            self.assertEqual(made[0] >= 90, before is young, "nothing is made in a server that runs and may still restore its own")
        self.server, self.clock.each = young, [lambda: setattr(self, "server", new)]
        self.assertEqual(self.back(), ["s4: tmux server 'work' ended meanwhile", "0 of 1 taken up again"])

    def test_a_note_that_cannot_be_read_keeps_its_own_session_and_not_the_rest(self):
        said = self.back(self.was(), self.was(OTHER, name="s5"), lines={SID: self.line(), OTHER: {"flags": []}})
        self.assertEqual(said, [f"s5: flowkit could not read what it had noted of it (KeyError: 'lost'): `claude --resume {OTHER}` in {self.repo} "
                                "takes it up again", "1 of 2 taken up again"])
        self.comes = lambda job: {}["pane"]
        self.assertEqual(self.back(), ["s4: flowkit failed on it (KeyError: 'pane'): `flowkit-capacity restore` tries again", "0 of 1 taken up again"])

    def test_one_that_does_not_come_back_says_why_and_its_pane_stays_its_own(self):
        self.comes = lambda job: (None, f"claude exited at its start, and its pane says why: {self.r.bring_back(job)}")
        said = self.back(self.was(), self.was(OTHER, name="s5"), lines={SID: self.line()})
        self.assertEqual(said, [f"s5: how it was started is not known, so what it had would be lost: `claude --resume {OTHER}` in {self.repo} takes it up again",
                                "s4: claude exited at its start, and its pane says why: `flowkit-capacity restore` tries again", "0 of 2 taken up again"])
        record = self.r.backend.kept()["places"]["tmux %1"]
        self.assertEqual({k: record.get(k) for k in ("story", "restart", "launched", "by")}, {"story": "st", "restart": SID, "launched": True, "by": None})
        self.assertFalse(self.r.job_file(SID).exists())

    def test_a_session_that_runs_again_already_is_not_started_twice(self):
        for table in (f"1 0 launchd\n77 1 claude -r {SID}\n", f"1 0 launchd\n77 1 /opt/homebrew/bin/node /x/claude --resume {SID}\n"):
            self.table(table)
            self.assertEqual(self.back(), ["s4: it runs again already", "0 of 1 taken up again"])
        self.table(f"1 0 launchd\n77 1 grep {SID} x\n")
        self.assertEqual(self.back(), ["1 of 1 taken up again"], "a process that only names it")
        self.assertEqual(len(self.opens()), 1)
        (self.claude / "sessions" / "4242.json").write_text(json.dumps({"sessionId": SID}))
        with mock.patch.object(self.r.handoff, "alive", lambda pid: True):
            self.assertEqual(self.back()[0], "s4: it runs again already", "in another process than the old one, whose file may still lie there")

    def test_one_that_was_cut_off_is_told_nothing_where_somebody_started_since_works_in_its_folder(self):
        self.transcript({"type": "user", "timestamp": stamped(T - 100), "message": {"content": "do it"}})
        self.assertEqual(self.back(), ["1 of 1 taken up again"])
        self.assertIn("cut off your turn", self.jobs[-1][0]["message"])
        for cwd, said in ((f"{self.repo}-2", []), (f"{self.repo}/sub", ["s4: a session started since the restart works in its folder: it waits for your word"])):
            (self.claude / "sessions" / "4242.json").write_text(json.dumps({"sessionId": OTHER, "cwd": cwd}))
            with mock.patch.object(self.r.handoff, "alive", lambda pid: True):
                self.assertEqual(self.back(), [*said, "1 of 1 taken up again"])
            self.assertEqual(self.stayed, {}, "it came back, whatever it waits for")
            self.assertEqual(self.jobs[-1][0]["message"] == "", bool(said))

    def test_what_a_launch_noted_of_a_pane_before_the_boot_goes(self):
        boot = self.r.capacity.booted()
        self.r.backend.keep(lambda doc: doc["places"].update({
            "tmux %1": {"story": "old", "born": boot - 5, "name": "x", "by": os.getppid()}, "tmux %8": {"story": "new", "born": boot + 5},
            "background x": {"story": "", "born": boot - 5}}))
        self.back()
        self.assertEqual(sorted(self.r.backend.kept()["places"]), ["background x", "tmux %8"])

    def test_nobody_more_is_begun_once_the_time_is_over(self):
        self.another(OTHER)
        self.comes = lambda job: (self.clock.sleep(self.o.MOST + 1), ({"pid": 1}, ""))[1]
        self.assertEqual(self.back(self.was(), self.was(OTHER, name="s5", pane="shop:@2.%3")),
                         ["s5: no time was left for it: `flowkit-capacity restore` tries again", "1 of 2 taken up again"])


    def test_one_of_three_stays_and_restore_json_says_why_of_it_alone(self):
        third = OTHER[:-1] + "9"
        self.another(OTHER), self.another(third)
        kept, capacity = self.line(), self.r.capacity
        capacity.write_json(capacity.lines_path(), {"version": capacity.LINES_VERSION, "sessions": {SID: kept, third: kept}})
        gone = [{**self.was(sid, name=name), "restorable": True, "tried": False} for sid, name in ((SID, "s4"), (OTHER, "s5"), (third, "s6"))]
        rows = [{"sessionId": sid, "name": name, "cwd": str(self.repo), "kind": "interactive", "pid": 1, "status": "idle"}
                for sid, name in ((SID, "s4"), (third, "s6"))]
        beside = capacity.beside
        with mock.patch.object(capacity, "beside", lambda name: self.o if name == "restore" else beside(name)), \
                mock.patch.object(capacity, "snapshot", lambda: rows), mock.patch.object(capacity, "login_states", lambda sids, t: {}), \
                mock.patch.object(capacity, "RESTORE_QUIET", 0.2), mock.patch.object(capacity, "RESTORE_LOOK", 0.01):
            done = capacity.restore_run(None, gone, {"version": 1, "by": "press", "way": "flowkit"})
        why = f"how it was started is not known, so what it had would be lost: `claude --resume {OTHER}` in {self.repo} takes it up again"
        self.assertEqual((done["result"], [(s["name"], s["tried"], s["why"]) for s in done["sessions"]]),
                         ("partly", [("s4", False, None), ("s5", True, why), ("s6", False, None)]))
        self.assertNotIn("stayed", done["ran"])


class Becomes(Back):
    """`handoff.py resumed` for a restore's job: what the pane's shell turns into."""

    def becomes(self, job):
        path, err, got = self.tmp / "job.json", io.StringIO(), []
        path.write_text(json.dumps(job))
        with mock.patch.object(self.r.backend, "become", lambda line, cwd: got.append((line, cwd))), contextlib.redirect_stderr(err), \
                mock.patch.dict(os.environ):
            code = self.r.resumed(str(path))
        self.assertEqual(code, 1)  # a process that became claude does not return
        return got[0] if got else err.getvalue()

    def setUp(self):
        super().setUp()
        self.table("1 0 launchd\n")

    def test_what_handoff_conf_takes_is_put_in_again_and_one_started_by_hand_gets_its_own_line(self):
        self.conf.write_text("git_push=off\nremote_control=off\n")
        kept = {**self.line("--settings", GUARD), "remote": True}
        line, cwd = self.becomes(self.job(kept))
        settings = json.loads(line[line.index("--settings") + 1])
        self.assertEqual((line[1:3], cwd), (["--resume", SID], str(self.repo)))
        self.assertEqual(settings["permissions"]["deny"], ["Edit(//Users/me/shop/**)", "Bash(git push *)"], "its copy's guard and the line's")
        self.assertEqual((settings["env"]["GIT_CONFIG_COUNT"], settings["remoteControlAtStartup"], "--remote-control" in line), ("2", False, False))
        self.claim["launched"] = False
        line, _ = self.becomes(self.job(kept))
        self.assertEqual(line[3:], ["--settings", GUARD, "--model", "claude-opus-5-5", "--effort", "high", "--name", "s4", "--remote-control"],
                         "as it was started: remote_control=off is for the sessions flowkit launches")
        (self.claude / "session-stats" / f"{SID}.json").unlink()
        self.assertEqual(self.becomes(self.job(self.line()))[0][3:], ["--name", "s4"], "no model was ever named")
        self.conf.write_text("")
        self.assertEqual(self.becomes(self.job(kept))[0][-1], "--remote-control")

    def test_nothing_starts_on_another_account_nor_a_second_time(self):
        kept = self.line(ANTHROPIC_BASE_URL="http://x")
        self.assertEqual(self.becomes(self.job(kept)), "flowkit: nothing was started: the session ran with ANTHROPIC_BASE_URL, which this shell does "
                         f"not have. With it set, `claude --resume {SID}` takes the session up again\n")
        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "http://x"}):
            self.assertEqual(self.becomes(self.job(kept))[0][2], SID)
            self.table(f"1 0 launchd\n77 1 claude --continue\n78 1 claude --resume {SID}\n")
            self.assertEqual(self.becomes(self.job(kept)), "flowkit: nothing was started: the session runs again already\n")


if __name__ == "__main__":
    unittest.main()
