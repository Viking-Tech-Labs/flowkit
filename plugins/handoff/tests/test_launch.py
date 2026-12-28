"""Run with `python3 -m unittest discover plugins/handoff/tests`. flowkit-launch, and the keys of
handoff.conf that are run as a command: the command as it is installed (bin/flowkit-launch), with
folders of the test's own, a `claude` that writes down how it was started, and a terminal of the
test's own on stdin where a launch needs one."""
import contextlib
import importlib.util
import io
import json
import os
import pty
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
HANDOFF = PLUGIN / "scripts" / "handoff.py"
LAUNCH = PLUGIN / "bin" / "flowkit-launch"
TABLE = """## Rung

| Kind | Model | Effort |
|---|---|---|
| planning | opus | xhigh |
| investigation | opus | high |
| implementation | sonnet | high |
| review | opus | medium |
| docs | sonnet | medium |
| config | haiku | low |

## Close step

Nothing.
"""
PLANNING = ["claude", "--model", "opus", "--effort", "xhigh"]
OWN = PLUGIN / "scripts" / "coordinator.md"  # flowkit's own orders for a coordinator


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in ("bin", "home", "claude", "config/flowkit", "repo"):
            (self.tmp / name).mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.conf = self.tmp / "config" / "flowkit" / "handoff.conf"
        self.ladder = self.tmp / "config" / "flowkit" / "ladder.md"
        self.started = self.tmp / "started.json"
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                        f"open({str(self.started)!r}, 'w').write(json.dumps({{'args': sys.argv[1:], 'cwd': os.getcwd(),\n"
                        f"    'kind': os.environ.get('FLOWKIT_KIND')}}))\nsys.exit(7)\n")
        stub.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}  # the suite may run inside a session
        self.env.update(HOME=str(self.tmp / "home"), CLAUDE_CONFIG_DIR=str(self.tmp / "claude"),
                        XDG_CONFIG_HOME=str(self.tmp / "config"), PATH=f"{self.tmp / 'bin'}:{os.environ['PATH']}")

    def launch(self, *args, tty=False, program=LAUNCH, **env):
        """The command's exit code, stdout and stderr, run in the test's repo. tty: stdin is a terminal."""
        ends = pty.openpty() if tty else ()
        try:
            out = subprocess.run([sys.executable, str(program), *args], stdin=ends[1] if tty else subprocess.DEVNULL,
                                 capture_output=True, text=True, env={**self.env, **env}, cwd=self.repo, timeout=60)
        finally:
            for fd in ends:
                os.close(fd)
        return out.returncode, out.stdout, out.stderr

    def dry(self, *args, **env):
        return self.launch("--dry-run", *args, **env)

    def handoff(self, *args):
        return subprocess.run([sys.executable, str(HANDOFF), *args], capture_output=True, text=True, env=self.env)

    def was_started(self):
        """How the test's claude was started, None when it was not; forgotten once read."""
        if not self.started.exists():
            return None
        found = json.loads(self.started.read_text())
        self.started.unlink()
        return found


class Launch(Case):
    def test_conf_writes_on_or_off_and_no_session_switches_on_what_is_off(self):
        def conf(key, value, **more):
            done = subprocess.run([sys.executable, str(HANDOFF), "conf", key, value], capture_output=True, text=True, env={**self.env, **more})
            return done.returncode, done.stderr
        for key in ("git_push", "remote_control"):
            self.conf.write_text("reporter=on\n")
            for value in ("", "true", "On", "off # for now"):
                code, said = conf(key, value)
                self.assertEqual((code, self.conf.read_text()), (1, "reporter=on\n"), value)
                self.assertIn(f"{key} takes on or off", said)
            self.assertEqual((conf(key, "on", CLAUDECODE="1")[0], conf(key, "off", CLAUDECODE="1")[0]), (0, 0), "a session may switch it off")
            code, said = conf(key, "on", CLAUDECODE="1")
            self.assertEqual((code, self.conf.read_text()), (1, f"reporter=on\n{key}=off\n"))
            self.assertIn(f"{key} is off in {self.conf}, and no session switches it on again", said)

    def test_a_session_typed_by_hand_goes_without_what_handoff_conf_takes(self):
        self.ladder.write_text(TABLE)
        self.conf.write_text("remote_control=off\ngit_push=off\n")
        code, out, _ = self.dry("impl")
        words = shlex.split(out)
        settings = json.loads(words[words.index("--settings") + 1])
        self.assertEqual((code, words[:5], settings["remoteControlAtStartup"], settings["permissions"]), (
            0, ["claude", "--model", "sonnet", "--effort", "high"], False, {"deny": ["Bash(git push *)"]}))
        code, out, err = self.dry("impl", str(self.repo), "--settings", "mine.json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("flowkit-launch: not started: remote_control and git_push of ", err)
        self.assertIn("write its keys as JSON on the line, or into your own settings", err)

    def test_each_kind_gets_its_row_of_the_ladder_table(self):
        self.ladder.write_text(TABLE)
        for word, kind, rung in (("planning", "planning", "opus/xhigh"), ("plan", "planning", "opus/xhigh"),
                                 ("investigation", "investigation", "opus/high"), ("invest", "investigation", "opus/high"),
                                 ("implementation", "implementation", "sonnet/high"), ("impl", "implementation", "sonnet/high"),
                                 ("review", "review", "opus/medium"), ("docs", "docs", "sonnet/medium"),
                                 ("config", "config", "haiku/low")):
            model, effort = rung.split("/")
            code, out, err = self.dry(word)
            self.assertEqual((code, out), (0, f"claude --model {model} --effort {effort}\n"), word)
            self.assertEqual(err, f"flowkit-launch: {kind} → {rung} ({self.ladder}) in {self.repo}\n", word)
        self.assertIsNone(self.was_started(), "a dry run starts nothing")

    def test_a_launch_becomes_claude_in_the_repo_with_what_follows_it(self):
        self.ladder.write_text(TABLE)
        other = self.tmp / "other"
        other.mkdir()
        code, out, err = self.launch("impl", str(other), "--name", "s1", "the prompt", tty=True)
        self.assertEqual((code, out), (7, ""), "the exit code is claude's own")
        self.assertEqual(err, f"flowkit-launch: implementation → sonnet/high ({self.ladder}) in {other}\n")
        self.assertEqual(self.was_started(), {"args": ["--model", "sonnet", "--effort", "high", "--name", "s1", "the prompt"],
                                              "cwd": str(other), "kind": None})
        # no folder named: this one, and a word that starts with - is claude's already
        self.assertEqual(self.launch("review", "--name", "s2", tty=True)[0], 7)
        self.assertEqual(self.was_started(), {"args": ["--model", "opus", "--effort", "medium", "--name", "s2"],
                                              "cwd": str(self.repo), "kind": None})

    def test_claude_gets_the_folder_as_its_pwd_and_the_default_sigpipe(self):
        """What a shell's `cd` and `exec` hand over: a program that is no shell reads PWD as it gets
        it, and what it starts dies of a closed pipe in silence."""
        self.ladder.write_text(TABLE)
        other, said = self.tmp / "other", self.tmp / "said"
        other.mkdir()
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!{sys.executable}\nimport os, sys\nopen({str(said)!r}, 'w').write(os.environ.get('PWD', ''))\n"
                        "sys.exit(7)\n")
        self.assertEqual(self.launch("impl", str(other), tty=True, PWD=str(self.repo))[0], 7)
        self.assertEqual(said.read_text(), str(other))
        stub.write_text(f"#!/bin/sh\nsh -c 'kill -PIPE $$; echo ignored' > {said}\nexit 7\n")
        self.assertEqual(self.launch("impl", str(other), tty=True)[0], 7)
        self.assertEqual(said.read_text(), "", "SIGPIPE is the default again")

    def test_without_a_rung_claude_starts_at_the_users_own_defaults(self):
        no_row = f"no row for implementation in the `## Rung` table of {self.ladder}"
        for text, why in ((None, f"no ladder file at {self.ladder}"),
                          ("## Rung\n\nLook the kind up in my notes, then step it down after three clean runs.\n", no_row),
                          ("## Rung\n\n| Kind | Model | Effort |\n|---|---|---|\n| planning | opus | high |\n", no_row),
                          ("## Rung\n\n| Kind | Model | Effort |\n|---|---|---|\n| implementation | opus high | |\n", no_row),
                          ("## Rung\n\n| Kind | Model | Effort |\n|---|---|---|\n| implementation | --model | high |\n", no_row),
                          ("## Rung\n\n| Kind | Floor | Start |\n|---|---|---|\n| implementation | opus | high |\n", no_row),
                          ("## Rung\n\nNone here.\n\n## Close step\n\n| Kind | Model | Effort |\n|---|---|---|\n"
                           "| implementation | opus | high |\n", no_row),
                          ("| Kind | Model | Effort |\n|---|---|---|\n| implementation | opus | high |\n", no_row)):
            if text is not None:
                self.ladder.write_text(text)
            code, out, err = self.dry("impl")
            self.assertEqual((code, out), (0, "claude\n"), text)
            self.assertEqual(err, f"flowkit-launch: implementation → your defaults ({why}) in {self.repo}\n", text)
        self.assertEqual(self.launch("impl", ".", "--name", "s1", tty=True)[0], 7)
        self.assertEqual(self.was_started()["args"], ["--name", "s1"])

    def test_the_table_is_read_by_its_header_and_a_kind_is_a_word_of_its_cell(self):
        self.ladder.write_text("# Mine\n\n## Rung\n\nRead the row of the kind.\n\n"
                               "| Effort | Why | Kind | Model |\n|---|---|---|---|\n"
                               "| `high` | most of the work | Implementation, fixes | `opus` |\n"
                               "| medium | | docs or config | sonnet[1m] |\n\nmax: on\n\n"
                               "## Close step\n\n| Kind | Model | Effort |\n|---|---|---|\n| review | haiku | low |\n")
        for word, line in (("impl", ["claude", "--model", "opus", "--effort", "high"]),
                           ("docs", ["claude", "--model", "sonnet[1m]", "--effort", "medium"]),
                           ("config", ["claude", "--model", "sonnet[1m]", "--effort", "medium"]),
                           ("review", ["claude"])):
            code, out, _ = self.dry(word)
            self.assertEqual((code, shlex.split(out)), (0, line), word)

    def test_rung_cmd_wins_over_the_table_and_is_handed_the_kind_the_repo_and_the_login(self):
        self.ladder.write_text(TABLE)
        rung_cmd = 'echo fable/xhigh; echo "$FLOWKIT_KIND|$FLOWKIT_REPO|$FLOWKIT_ACCOUNT|$(pwd)"; echo a second note'
        self.conf.write_text('account_cmd=echo "$FLOWKIT_KIND-work$FLOWKIT_ACCOUNT  and more"; echo second\n'
                             f"rung_cmd={rung_cmd}\n")
        code, out, err = self.dry("impl")
        self.assertEqual((code, out), (0, "claude --model fable --effort xhigh\n"))
        self.assertEqual(err.splitlines(), [
            f"flowkit-launch: implementation → fable/xhigh (rung_cmd: {rung_cmd}) in {self.repo}, login implementation-work "
            '(account_cmd: echo "$FLOWKIT_KIND-work$FLOWKIT_ACCOUNT  and more"; echo second)',
            f"implementation|{self.repo}|implementation-work|{self.repo}", "a second note"])
        # a coordinator asks for planning's rung
        self.assertEqual(self.dry("coord")[2].splitlines()[1], f"planning|{self.repo}|planning-work|{self.repo}")
        # the session itself gets none of the three variables
        self.assertEqual(self.launch("impl", tty=True)[0], 7)
        self.assertEqual(self.was_started(), {"args": ["--model", "fable", "--effort", "xhigh"], "cwd": str(self.repo), "kind": None})

    def test_a_rung_cmd_that_gives_no_rung_starts_nothing(self):
        self.ladder.write_text(TABLE)  # no way back to the table: the command was the user's pick
        for command, why in (("exit 3", "exit 3"), ("echo broken >&2; exit 1", "exit 1: broken"),
                             ("true", "it printed nothing"), ("echo; echo", "it printed nothing"),
                             ("echo no rung today", "its first line is no <model>/<effort>: 'no rung today'"),
                             ("echo opus", "its first line is no <model>/<effort>: 'opus'"),
                             ("echo -p/high", "its first line is no <model>/<effort>: '-p/high'"),
                             ("echo opus/high extra", "its first line is no <model>/<effort>: 'opus/high extra'")):
            self.conf.write_text(f"rung_cmd={command}\n")
            for args in (["impl"], ["--dry-run", "impl"]):
                code, out, err = self.launch(*args, tty=True)
                self.assertEqual((code, out), (3, ""), command)
                self.assertEqual(err, f"flowkit-launch: rung_cmd gave no rung ({why}), nothing started: {command}\n")
        self.assertIsNone(self.was_started())

    def test_a_rung_cmd_that_hangs_is_given_up(self):
        self.conf.write_text("rung_cmd=sleep 20 | cat\n")  # what it started outlives the shell and holds its output open
        with mock.patch.dict(os.environ, self.env, clear=True):
            spec = importlib.util.spec_from_file_location("flowkit_handoff_launch", HANDOFF)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        module.LAUNCH_ASK = 0.3
        err, began = io.StringIO(), time.time()
        with contextlib.redirect_stderr(err):
            code = module.launch(["--dry-run", "impl", str(self.repo)])
        self.assertEqual((code, err.getvalue()), (3, "flowkit-launch: rung_cmd gave no rung (it took more than 0.3 seconds), "
                                                     "nothing started: sleep 20 | cat\n"))
        self.assertLess(time.time() - began, 10, "it is not waited for")

    def test_an_account_cmd_that_gives_no_login_leaves_the_rung_asked_without_one(self):
        rung_cmd = 'echo opus/high; echo "login=[$FLOWKIT_ACCOUNT]"'
        for command, why in (("exit 2", "exit 2"), ("true", "it printed nothing"), ("echo ' '", "it printed nothing")):
            self.conf.write_text(f"account_cmd={command}\nrung_cmd={rung_cmd}\n")
            code, out, err = self.dry("plan")
            self.assertEqual((code, out), (0, "claude --model opus --effort high\n"), command)
            self.assertEqual(err.splitlines(), [
                f"flowkit-launch: account_cmd gave no login ({why}), so the rung is asked for without one: {command}",
                f"flowkit-launch: planning → opus/high (rung_cmd: {rung_cmd}) in {self.repo}", "login=[]"])
        # with the table alone the login is only shown
        self.ladder.write_text(TABLE)
        self.conf.write_text("account_cmd=echo home\n")
        self.assertEqual(self.dry("plan")[2], f"flowkit-launch: planning → opus/xhigh ({self.ladder}) in {self.repo}, login home "
                                              "(account_cmd: echo home)\n")

    def test_coord_is_planning_with_what_the_conf_names_added(self):
        self.ladder.write_text(TABLE)
        code, out, err = self.dry("coord")
        self.assertEqual((code, shlex.split(out)), (0, PLANNING + ["--append-system-prompt-file", str(OWN)]),
                         "no key and no orders file of the user's: flowkit's own")
        self.assertEqual(err.splitlines()[0], f"flowkit-launch: a coordinator, on the rung of planning → opus/xhigh ({self.ladder}) in {self.repo}")
        orders = self.tmp / "config" / "flowkit" / "coordinator.md"
        orders.write_text("Standing orders.\n")
        self.conf.write_text("coord_compact=30\n")
        code, out, err = self.dry("coordinator", ".", "--name", "c1")
        self.assertEqual(shlex.split(out), PLANNING + ["--settings", '{"env":{"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"30"}}',
                                                       "--append-system-prompt-file", str(orders), "--name", "c1"])
        self.assertEqual(err.splitlines()[1], f"flowkit-launch: compacts itself at 30% of the window and its orders are {orders}")
        # a file of the user's own wins over the one beside the conf
        mine = self.tmp / "home" / "orders.md"
        mine.write_text("Mine.\n")
        self.conf.write_text("coord_orders=~/orders.md\n")
        code, out, err = self.dry("coord")
        self.assertEqual(shlex.split(out), PLANNING + ["--append-system-prompt-file", str(mine)])
        self.assertEqual(err.splitlines()[1], "flowkit-launch: its orders are ~/orders.md")
        # another kind takes neither key
        self.conf.write_text("coord_orders=~/orders.md\ncoord_compact=30\n")
        self.assertEqual(shlex.split(self.dry("plan")[1]), PLANNING)
        self.assertEqual(self.launch("coord", tty=True)[0], 7)
        self.assertEqual(self.was_started()["args"], PLANNING[1:] + ["--settings", '{"env":{"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE":"30"}}',
                                                                     "--append-system-prompt-file", str(mine)])

    def test_a_coordinator_with_no_orders_of_the_user_s_gets_flowkit_s_at_a_path_no_update_moves(self):
        copy = self.tmp / "config" / "flowkit" / "coordinator-default.md"
        self.assertEqual(shlex.split(self.dry("coord")[1])[-1], str(OWN))
        self.assertFalse(copy.exists(), "a dry run writes nothing")
        self.assertEqual(self.launch("coord", tty=True)[0], 7)
        self.assertEqual(self.was_started()["args"][-2:], ["--append-system-prompt-file", str(copy)])
        self.assertEqual(copy.read_text(), OWN.read_text())
        self.assertEqual(shlex.split(self.dry("coord")[1])[-1], str(copy))
        copy.write_text("an older version's\n")
        self.assertEqual(self.launch("coord", tty=True)[0], 7)
        self.assertEqual(copy.read_text(), OWN.read_text(), "each start brings it up to the version that starts")
        # orders of the user's own are what they were, and flowkit writes none beside them
        copy.unlink()
        mine = self.tmp / "config" / "flowkit" / "coordinator.md"
        mine.write_text("")
        self.was_started()
        self.assertEqual(self.launch("coord", tty=True)[0], 7)
        self.assertEqual(self.was_started()["args"][-2:], ["--append-system-prompt-file", str(mine)], "an empty one too: no orders")
        self.assertEqual((mine.read_text(), copy.exists()), ("", False))

    def test_a_coordinator_takes_the_coordinator_row_where_the_table_has_one(self):
        self.ladder.write_text(TABLE.replace("| config | haiku | low |", "| config | haiku | low |\n| coordinator | sonnet | high |"))
        code, out, err = self.dry("coord")
        self.assertEqual((code, shlex.split(out)[:5]), (0, ["claude", "--model", "sonnet", "--effort", "high"]))
        self.assertEqual(err.splitlines()[0], f"flowkit-launch: a coordinator → sonnet/high ({self.ladder}) in {self.repo}")
        self.assertEqual(shlex.split(self.dry("plan")[1]), PLANNING, "planning keeps its own")
        # a command of the user's is asked for the rung of planning, as before
        self.conf.write_text("rung_cmd=echo $FLOWKIT_KIND-model/low\n")
        self.assertEqual(shlex.split(self.dry("coord")[1])[:3], ["claude", "--model", "planning-model"])

    def test_a_coordinator_taken_up_again_keeps_its_model(self):
        self.ladder.write_text(TABLE)
        asked = self.tmp / "asked"
        (self.tmp / "config" / "flowkit" / "coordinator.md").write_text("Standing orders.\n")
        orders = ["--append-system-prompt-file", str(self.tmp / "config" / "flowkit" / "coordinator.md")]
        self.conf.write_text(f"rung_cmd=touch {asked}; echo fable/max\n")
        for resume in (["-r", "abc"], ["--resume", "abc"], ["--resume=abc"], ["-c"], ["--continue"], ["--name", "c1", "-r"]):
            code, out, err = self.dry("coord", ".", *resume)
            self.assertEqual((code, shlex.split(out)), (0, ["claude", *orders, *resume]), resume)
            self.assertEqual(err.splitlines()[0], "flowkit-launch: a coordinator, on the rung of planning → the model it has "
                                                  f"(taken up again) in {self.repo}")
        self.assertFalse(asked.exists(), "no rung is asked for where none is passed")
        # any other kind is started at its rung, taken up again or not
        self.assertEqual(shlex.split(self.dry("plan", ".", "-r", "abc")[1]), ["claude", "--model", "fable", "--effort", "max", "-r", "abc"])

    def test_a_coord_value_that_cannot_be_used_starts_nothing(self):
        self.ladder.write_text(TABLE)
        for value in ("0", "101", "thirty", "30%", "-5", "3.5"):
            self.conf.write_text(f"coord_compact={value}\n")
            self.assertEqual(self.launch("coord", tty=True), (2, "", f"flowkit-launch: coord_compact={value} in handoff.conf is no percent "
                                                                     "(1 to 100)\n"))
        self.conf.write_text("coord_orders=~/gone.md\n")
        self.assertEqual(self.launch("coord", tty=True), (2, "", "flowkit-launch: coord_orders=~/gone.md in handoff.conf names no file\n"))
        self.assertIsNone(self.was_started())

    def test_refused_without_a_terminal_and_at_max_inside_a_session(self):
        asked = self.tmp / "asked"
        self.conf.write_text(f"account_cmd=touch {asked}\nrung_cmd=touch {asked}; echo opus/max\n")
        code, out, err = self.launch("plan")
        self.assertEqual((code, out), (4, ""))
        self.assertEqual(err, "flowkit-launch: no terminal to start in: this starts Claude Code where it is typed (--dry-run prints "
                              "the command line; a session starts another with flowkit-spawn)\n")
        self.assertFalse(asked.exists(), "a launch refused for its place runs no command of the conf")
        self.conf.write_text("rung_cmd=echo opus/max\n")
        code, out, err = self.launch("plan", tty=True, CLAUDECODE="1")
        self.assertEqual((code, out), (4, ""))
        self.assertEqual(err, "flowkit-launch: planning is at opus/max, and a launch at effort max from inside a Claude Code session "
                              "is refused here: start it as `claude --effort max` yourself, where a gate of yours sees it\n")
        self.assertIsNone(self.was_started())
        # the command line is shown there, and any other effort starts
        self.assertEqual(self.dry("plan", CLAUDECODE="1")[:2], (0, "claude --model opus --effort max\n"))
        self.conf.write_text("rung_cmd=echo opus/xhigh\n")
        self.assertEqual(self.launch("plan", tty=True, CLAUDECODE="1")[0], 7)
        self.assertEqual(self.was_started()["args"], PLANNING[1:])
        # at the user's own terminal, max is theirs to start
        self.conf.write_text("rung_cmd=echo opus/max\n")
        self.assertEqual(self.launch("plan", tty=True)[0], 7)
        self.assertEqual(self.was_started()["args"], ["--model", "opus", "--effort", "max"])

    def test_called_wrongly(self):
        self.ladder.write_text(TABLE)
        usage = ("flowkit-launch [--dry-run] [--workspace <name>] planning|investigation|implementation|review|docs|config|coord [<repo>] "
                 "[<claude arguments>…]\n")
        for args, why in (([], "no kind"), (["--dry-run"], "no kind"), (["nope"], "no such kind: nope"),
                          (["--dry-run", "implement"], "no such kind: implement"), (["impl ."], "no such kind: impl ."),
                          ([".", "impl"], "no such kind: .")):
            self.assertEqual(self.launch(*args, tty=True), (2, "", f"flowkit-launch: {why}; {usage}"), args)
        nowhere = self.tmp / "nowhere"
        self.assertEqual(self.launch("impl", str(nowhere), tty=True), (2, "", f"flowkit-launch: not a folder: {nowhere}\n"))
        self.assertEqual(self.launch("impl", "a prompt in the folder's place", tty=True)[0], 2)
        self.assertIsNone(self.was_started())

    def test_a_session_is_filed_under_a_workspace_and_a_coordinator_gets_its_role(self):
        self.ladder.write_text(TABLE)
        listed = self.conf.parent / "workspaces.conf"
        listed.write_text(f"[studio]\nfolder = {self.repo}\n[mobile]\n")
        said = f"flowkit-launch: implementation → sonnet/high ({self.ladder}) in {self.repo}, workspace "
        self.assertEqual(self.dry("impl"), (0, "claude --model sonnet --effort high\n", said + "studio\n"), "by its folder")
        for args in (["--dry-run", "--workspace", "mobile", "impl"], ["--workspace", "mobile", "--dry-run", "impl"]):
            self.assertEqual(self.launch(*args), (0, "claude --model sonnet --effort high\n", said + "mobile\n"), args)
        # a coordinator's line names its workspace as any other kind's does, whatever its orders file is
        coordinator = f"flowkit-launch: a coordinator, on the rung of planning → opus/xhigh ({self.ladder}) in "
        self.assertEqual(self.dry("--workspace", "mobile", "coord")[2],
                         f"{coordinator}{self.repo}, workspace mobile\nflowkit-launch: its orders are {OWN}\n")
        (self.tmp / "home" / "orders.md").write_text("Mine.\n")
        self.conf.write_text("coord_orders=~/orders.md\n")
        self.assertEqual(self.dry("coord", str(self.tmp))[2].splitlines()[0], f"{coordinator}{self.tmp}", "nothing named one")
        self.assertEqual(self.dry("--workspace", "mobile", "coord")[2].splitlines(),
                         [f"{coordinator}{self.repo}, workspace mobile", "flowkit-launch: its orders are ~/orders.md"])
        self.conf.unlink()
        self.assertEqual(self.dry("--workspace", "nope", "impl"),
                         (2, "", f"flowkit-launch: no workspace named 'nope' in {listed}, which lists: default, mobile, studio\n"))
        self.assertEqual(self.launch("--workspace", tty=True), (2, "", "flowkit-launch: --workspace needs a name\n"))
        listed.write_text("[studio]\nwhat\n")
        self.assertEqual(self.dry("impl", str(self.tmp))[2].splitlines()[0],
                         "flowkit-launch: workspaces.conf:2: not understood: what", "a line that does not parse is said, and skipped")
        # what the session's own start reads: the workspace asked for, the role of a coordinator, nothing inherited
        stub = self.tmp / "bin" / "claude"
        stub.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                        f"open({str(self.started)!r}, 'w').write(json.dumps([os.environ.get('FLOWKIT_WORKSPACE'), "
                        "os.environ.get('FLOWKIT_ROLE')]))\nsys.exit(7)\n")
        for args, handed in ((["--workspace", "studio", "coord"], ["studio", "coordinator"]), (["coord"], [None, "coordinator"]),
                             (["--workspace", "default", "impl"], ["default", None]), (["impl"], [None, None])):
            self.assertEqual(self.launch(*args, tty=True, FLOWKIT_WORKSPACE="stale", FLOWKIT_ROLE="stale")[0], 7, args)
            self.assertEqual(self.was_started(), handed, args)

    def test_help_says_what_the_command_takes(self):
        for flag in ("--help", "-h"):
            code, out, err = self.launch(flag)
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.startswith("flowkit-launch: Claude Code in this terminal"), out)
            for word in ("--dry-run", "rung_cmd=", "account_cmd=", "coord_compact=", "coord_orders=", "FLOWKIT_KIND",
                         "FLOWKIT_REPO", "FLOWKIT_ACCOUNT", "ladder.md", "planning, investigation, implementation, review, docs or config",
                         "\n  0  ", "\n  1  ", "\n  2  ", "\n  3  ", "\n  4  "):
                self.assertIn(word, out)

    def test_without_claude_nothing_starts(self):
        self.ladder.write_text(TABLE)
        (self.tmp / "bin" / "claude").unlink()
        code, out, err = self.launch("impl", tty=True, PATH=f"{self.tmp / 'bin'}:/usr/bin:/bin")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("\nflowkit-launch: claude could not be started: ", err)

    def test_the_copy_in_local_bin_finds_the_installed_plugin(self):
        self.ladder.write_text(TABLE)
        copy = self.tmp / "home" / ".local" / "bin" / "flowkit-launch"
        copy.parent.mkdir(parents=True)
        shutil.copy(LAUNCH, copy)
        self.assertEqual(self.dry("impl", program=copy), (1, "", "flowkit-launch: the handoff plugin is not installed "
                                                                 "(claude plugin install handoff@flowkit)\n"))
        (self.tmp / "claude" / "plugins").mkdir()
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"plugins": {"handoff@flowkit": [{"installPath": str(PLUGIN)}]}}))
        self.assertEqual(self.dry("impl", program=copy)[:2], (0, "claude --model sonnet --effort high\n"))


class Conf(Case):
    """The keys of handoff.conf that are run as a command: which `handoff.py conf` writes, and what a
    setup shows of them."""

    def test_conf_refuses_the_keys_a_launch_runs_as_a_command(self):
        for key in ("rung_cmd", "account_cmd"):
            for value in ("echo opus/high", ""):
                out = self.handoff("conf", key, value)
                self.assertEqual((out.returncode, out.stdout), (1, ""), key)
                self.assertEqual(out.stderr, f"{key} is run as a command (flowkit-launch runs it when you type it, flowkit-start when a program "
                                 "calls it): only the user "
                                             f"writes that line, by hand, into {self.conf}. No flowkit command writes it, and a "
                                             "session does not write it another way: it says which line is wanted and leaves the "
                                             "edit to the user\n")
        self.assertFalse(self.conf.exists())
        # a line the user wrote stays through the write of another key, and is not written over
        self.conf.write_text("rung_cmd=mine\nautoclose=off\n")
        self.assertEqual(self.handoff("conf", "autoclose", "on").returncode, 0)
        self.assertEqual(self.handoff("conf", "rung_cmd", "theirs").returncode, 1)
        self.assertEqual(self.conf.read_text(), "rung_cmd=mine\nautoclose=on\n")
        # notify is run as a command too, by the tick, and is set as it always was
        self.assertEqual(self.handoff("conf", "notify", "cat > /dev/null").returncode, 0)
        self.assertEqual(self.conf.read_text(), "rung_cmd=mine\nautoclose=on\nnotify=cat > /dev/null\n")

    def test_conf_takes_no_value_that_carries_a_second_line_in(self):
        ran = self.tmp / "ran"
        for brk in ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "):
            for value in (f"branch{brk}rung_cmd=touch {ran}; echo opus/max", f"branch{brk}"):
                out = self.handoff("conf", "chain_end", value)
                self.assertEqual((out.returncode, out.stdout), (1, ""), repr(brk))
                self.assertTrue(out.stderr.startswith("not a handoff.conf setting: chain_end=branch"), out.stderr)
                self.assertFalse(self.conf.exists(), repr(brk))
        self.assertEqual(self.handoff("conf", "chain_end", "branch").returncode, 0)
        self.assertEqual(self.dry("impl")[:2], (0, "claude\n"))
        self.assertFalse(ran.exists())

    def raw(self, *args, **env):
        """handoff.py with arguments as bytes where a test needs them so; what it printed as bytes."""
        return subprocess.run([sys.executable, str(HANDOFF), *args], capture_output=True, env={**self.env, **env})

    def test_conf_writes_utf8_whatever_the_locale_and_keeps_the_file_when_it_cannot(self):
        plain = {"LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0"}
        before = "# gr\u00f6\u00dfe\nrung_cmd=mine\nautoclose=off\n".encode()
        self.conf.write_bytes(before)
        out = self.raw("conf", "chain_end", "na\u00efve \u2014 words".encode(), **plain)
        self.assertEqual(out.returncode, 0, out.stderr)
        kept = before + "chain_end=na\u00efve \u2014 words\n".encode()
        self.assertEqual(self.conf.read_bytes(), kept)
        ran = self.tmp / "ran"
        for env in ({}, plain):
            for value in (b"x\xffy", b"branch\xe2\x80\xa8rung_cmd=touch " + str(ran).encode() + b"; echo opus/max"):
                out = self.raw("conf", "chain_end", value, **env)
                self.assertEqual(out.returncode, 1, (value, env))
                self.assertIn(b"not a handoff.conf setting: chain_end=", out.stderr)
                self.assertEqual(self.conf.read_bytes(), kept, "the file is as it was")

    def test_a_line_break_does_not_ride_in_under_another_locale(self):
        """The check and the readers read the same bytes the same way: text that is no line break in
        a Latin-1 locale is none for a reader in a UTF-8 one either."""
        names = [n for n in ("en_US.ISO8859-1", "en_US.iso88591", "en_US.ISO-8859-1") if subprocess.run(
            [sys.executable, "-c", f"import locale; locale.setlocale(locale.LC_ALL, {n!r})"], capture_output=True).returncode == 0]
        if not names:
            self.skipTest("no Latin-1 locale on this system")
        ran = self.tmp / "ran"
        tail = f"rung_cmd=touch {ran}; echo opus/max"
        # the three characters (how macOS reads an argument) and the three bytes (how Linux does)
        for value in (f"branch\u00e2\u0080\u00a8{tail}".encode(), b"branch\xe2\x80\xa8" + tail.encode()):
            self.raw("conf", "chain_end", value, LC_ALL=names[0], PYTHONUTF8="0")
            self.assertEqual(self.handoff("conf", "--commands").stdout, "runs a command: none\n", value)
            self.assertEqual(self.dry("impl")[:2], (0, "claude\n"), value)
            self.assertFalse(ran.exists(), value)
            self.conf.unlink(missing_ok=True)

    def test_a_byte_that_is_no_utf8_in_the_conf_or_the_ladder_is_no_error(self):
        self.conf.write_bytes(b"note=caf\xe9\nrung_cmd=echo opus/high\n")
        self.assertEqual(self.dry("impl")[:2], (0, "claude --model opus --effort high\n"))
        self.conf.write_bytes(b"note=caf\xe9\n")
        self.ladder.write_bytes(b"## Rung\n\nA caf\xe9 ladder.\n\n| Kind | Model | Effort |\n|---|---|---|\n"
                                b"| implementation | sonnet | high |\n")
        self.assertEqual(self.dry("impl")[:2], (0, "claude --model sonnet --effort high\n"))
        self.assertEqual(self.handoff("conf", "autoclose", "on").returncode, 0)
        self.assertEqual(self.conf.read_bytes(), b"note=caf\xe9\nautoclose=on\n", "another line stays byte for byte")

    def test_conf_commands_lists_the_keys_that_are_run_as_a_command(self):
        self.assertEqual(self.handoff("conf", "--commands").stdout, "runs a command: none\n")
        self.conf.write_text("autoclose=on\nnotify=\ncoord_orders=~/orders.md\n")
        self.assertEqual(self.handoff("conf", "--commands").stdout, "runs a command: none\n")
        self.conf.write_text('notify=curl -s -d @- push.example/topic\nrung_cmd=my-ladder rung "$FLOWKIT_KIND"\n'
                             "account_cmd=my-logins which\ncoord_compact=30\n")
        out = self.handoff("conf", "--commands")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        by_hand = ("flowkit-launch runs it when you type it, flowkit-start when a program calls it; written by hand, "
                   "`handoff.py conf` refuses it")
        self.assertEqual(out.stdout.splitlines(), [
            "runs a command: notify=curl -s -d @- push.example/topic (the tick runs it for a reminder nothing else carried)",
            f'runs a command: rung_cmd=my-ladder rung "$FLOWKIT_KIND" ({by_hand})',
            f"runs a command: account_cmd=my-logins which ({by_hand})"])
        self.assertTrue("handoff.py conf --commands" in (PLUGIN / "skills" / "setup" / "SKILL.md").read_text(),
                        "/handoff:setup shows that list")


if __name__ == "__main__":
    unittest.main()
