"""flowkit-start setup: what setting flowkit up would change on a computer, and having it done, one call each.

The golden files are fixtures/start/*setup*.json, held as test_start.py holds the other answers of flowkit-start. Each test has a
home of its own, a `claude` that keeps its plugins in the files the real one does (fake_claude.py) and a `launchctl` that writes
down its calls: none reaches this computer's.
"""
import fcntl
import hashlib
import importlib.util
import json
import os
import plistlib
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import fake_claude
import test_start

NEWEST = {"handoff": "0.60.0", "board": "0.35.0", "ladder": "0.4.0", "coordinate": "0.3.2", "brain": "0.1.0"}
KEYS = ["result", "exit", "refused", "text", "version", "state", "folder", "chainEnd", "plan", "lines", "items", "record"]
ITEM = ["name", "kind", "path", "today", "wanted", "change", "why", "text", "before", "done", "error", "session"]
NOTE = "# written by flowkit's setup; what each line does: the README of flowkit's handoff plugin"
OURS = "autoclose=on\nautoretry=on\nidle_release=on\nreport_to=on\n"


class Home(test_start.Case):
    """The home of somebody new, with `handoff` installed as the app installs it."""
    def setUp(self):
        super().setUp()
        self.env["TMUX_TMPDIR"] = str(self.tmp)  # no tmux server but one a test starts: a removal closes panes
        for name in ("CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME"):
            del self.env[name]
        for name in ("handoff.conf", "ladder.md", "workspaces.conf"):
            (self.config / name).unlink()
        self.claude, self.work = self.tmp / ".claude", self.tmp / ".claude-work"
        self.plist = self.tmp / "Library" / "LaunchAgents" / "flowkit.tick.plist"
        self.bin, self.loaded = self.tmp / ".local" / "bin", self.tmp / "loaded"
        self.stub("claude", f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\nsys.path.insert(0, {str(Path(__file__).parent)!r})\n"
                            f"import fake_claude\nsys.exit(fake_claude.main(Path({str(self.tmp)!r}), sys.argv[1:]))\n")
        self.stub("ioreg", "#!/bin/sh\n")
        self.stub("launchctl", f"""#!/bin/sh
echo "$@" >> {self.tmp / 'launchctl.calls'}
case "$1" in
  bootstrap) [ ! -e {self.tmp / 'refuse'} ] || {{ echo "Bootstrap failed: 5: Input/output error" >&2; exit 5; }}; cp "$3" {self.loaded};;
  bootout) [ -e {self.loaded} ] || exit 3; rm {self.loaded};;
  print) [ -e {self.loaded} ] || exit 113
    grep -q '>Interactive<' {self.loaded} && printf '\\tspawn type = interactive (4)\\n' || printf '\\tspawn type = daemon (3)\\n';;
esac
""")
        self.env["FLOWKIT_LAUNCHCTL"] = str(self.tmp / "bin" / "launchctl")
        self.plan("max")
        self.publish(NEWEST)
        fake_claude.catalog(self.claude, NEWEST)
        fake_claude.put(self.claude, "handoff", "0.60.0")

    def stub(self, name, text):
        (self.tmp / "bin" / name).write_text(text)
        (self.tmp / "bin" / name).chmod(0o755)

    def plan(self, name, signed_in=True):
        fake_claude.write(self.tmp / "auth.json", {"loggedIn": signed_in, **({"subscriptionType": name} if name else {})})

    def publish(self, versions):
        fake_claude.write(self.tmp / "published.json", versions)

    def breaks(self, **what):
        """What goes wrong in `claude` from here on."""
        fake_claude.write(self.tmp / "fail.json", what)

    def ask(self, *args, **env):
        code, answer, err = self.start("setup", *args, **env)
        self.assertEqual(list(answer), KEYS)
        self.assertEqual((code, answer["version"]), (answer["exit"], 1), err)
        for item in answer["items"] or []:
            self.assertEqual(list(item), ITEM)
        return answer

    def item(self, answer, name, folder=None):
        found = [i for i in answer["items"] if i["name"] == name and folder in (None, i["path"])]
        self.assertEqual(len(found), 1, (name, [i["name"] for i in answer["items"]]))
        return found[0]

    def changed(self, answer):
        """What the call did, or would do: {name: change}."""
        return {i["name"]: i["change"] for i in answer["items"] if i["change"]}

    def called(self, name="claude.calls"):
        path = self.tmp / name
        said = path.read_text().splitlines() if path.exists() else []
        path.unlink(missing_ok=True)
        return [json.loads(line) for line in said] if name == "claude.calls" else said

    def everything(self):
        """Every file under the home but the stand-ins' own, with its bytes and when it was written."""
        return {str(p.relative_to(self.tmp)): (p.stat().st_mtime_ns, p.read_bytes()) for p in sorted(self.tmp.rglob("*"))
                if p.is_file() and p.parent != self.tmp and "__pycache__" not in p.parts}

    def by_hand(self):
        """Somebody who set flowkit up in a terminal some weeks ago."""
        self.conf.write_text("driver=tmux\n# mine\nautoclose=on\nreport_to=review-lead\n")
        fake_claude.write(self.claude / "settings.json", {"statusLine": {"type": "command", "command": "my-line"}, "model": "opus"})
        self.bin.mkdir(parents=True)
        for path in [p for p in (test_start.PLUGIN / "bin").iterdir() if p.name in (
                "flowkit-tick", "flowkit-tmux", "flowkit-away", "flowkit-usage", "flowkit-session", "flowkit-launch", "flowkit-start",
                "flowkit-ask")] + [test_start.PLUGIN / "shims" / "flowkit-board"]:
            (self.bin / path.name).write_text("an older one\n")
        (self.config / "kit-version").write_text("0.57.0\n")
        self.timer()

    def timer(self, kind="Interactive", load=True):
        """The timer as an earlier setup wrote it, with that shell's PATH."""
        self.plist.parent.mkdir(parents=True, exist_ok=True)
        self.plist.write_bytes(plistlib.dumps({
            "Label": "flowkit.tick", "ProgramArguments": [str(self.bin / "flowkit-tick"), "--timer"], "StartInterval": 15,
            "RunAtLoad": True, "ProcessType": kind, "EnvironmentVariables": {"PATH": "/my/own:/usr/bin", "LANG": "bg_BG.UTF-8"},
            "StandardOutPath": "/dev/null", "StandardErrorPath": "/dev/null"}))
        if load:
            self.loaded.write_bytes(self.plist.read_bytes())

    def ladder(self, *args):
        """The ladder plugin's own command, as /ladder:setup runs it."""
        subprocess.run([sys.executable, str(fake_claude.REPO / "ladder" / "scripts" / "ladder.py"), *args], env=self.env, check=True,
                       capture_output=True)

    def record(self):
        return json.loads((self.config / "setup.json").read_text())


class Setup(Home):

    # a new person

    def test_a_report_lists_it_all_for_a_new_person_and_changes_nothing(self):
        before = self.everything()
        answer = self.ask("report")
        self.golden("setup-report.json", answer)
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.called(), [[None, "auth", "status", "--json"]], "Claude Code is asked for the plan alone")
        self.assertFalse([c for c in self.called("launchctl.calls") if not c.startswith("print ")])

    def test_a_new_person_is_set_up_and_a_second_call_changes_nothing(self):
        answer = self.ask("apply")
        self.golden("setup-applied.json", answer)
        self.assertEqual(self.conf.read_text(), f"{NOTE}\ngit_push=off\nremote_control=off\n{OURS}")
        self.assertEqual([c[1:4] for c in self.called() if c[1] == "plugin"],
                         [["plugin", "install", f"{name}@flowkit"] for name in ("board", "ladder", "coordinate")],
                         "the marketplace was asked a moment ago, so it is not asked again")
        table = (self.config / "ladder.md").read_text()
        self.assertIn("| implementation | opus | medium |", table)
        self.assertIn("\nmax: off\n", table)
        self.assertFalse((self.config / "capacity.conf").exists(), "a Max plan runs what a computer without the file runs")
        settings = json.loads((self.claude / "settings.json").read_text())
        self.assertEqual(settings["statusLine"], {"type": "command", "command": f'python3 "{self.config / "statusline.py"}"'})
        self.assertEqual(sorted(settings["enabledPlugins"]), ["board@flowkit", "coordinate@flowkit", "ladder@flowkit"], "as Claude Code left it")
        self.assertTrue((self.config / "statusline.py").is_file())
        self.assertEqual(len(list(self.bin.iterdir())), 9)
        self.assertTrue(all(os.access(p, os.X_OK) for p in self.bin.iterdir()))
        job = plistlib.loads(self.plist.read_bytes())
        self.assertIn(str(self.bin), job["EnvironmentVariables"]["PATH"].split(os.pathsep), "the folder this call made is on it")
        self.assertEqual(self.loaded.read_bytes(), self.plist.read_bytes())
        self.assertFalse((self.tmp / ".tmux.conf").exists() or (self.config / "tmux.conf").exists(), "an app needs no line in it")
        before = self.everything()
        self.called("launchctl.calls")
        self.golden("setup-unchanged.json", self.ask("apply"))
        self.assertEqual(self.everything(), before)
        self.assertFalse([c for c in self.called("launchctl.calls") if not c.startswith("print ")])
        self.assertEqual([c for c in self.called() if c[1] == "plugin"], [])
        self.assertEqual((self.ask("report")["state"], self.changed(self.ask("report"))), ("flowkit", {}))

    def test_a_pro_plan_gets_the_light_table_and_one_slot(self):
        self.plan("pro")
        self.golden("setup-report-pro.json", self.ask("report"))
        self.golden("setup-applied-pro.json", self.ask("apply"))
        self.assertIn("| implementation | sonnet | high |", (self.config / "ladder.md").read_text())
        self.assertRegex((self.config / "capacity.conf").read_text(), r"(?m)^slots = 1$")

    def test_the_answer_handed_in_is_what_a_finished_task_leaves_behind(self):
        self.golden("setup-report-draft-mr.json", self.ask("report", "--chain-end", "draft-mr"))
        answer = self.ask("apply", "--chain-end", "draft-mr")
        self.assertEqual((answer["result"], answer["lines"]), ("applied", {"git_push": "on", "remote_control": "off"}))
        self.assertEqual(self.conf.read_text(), f"{NOTE}\nchain_end=draft-mr\nremote_control=off\n{OURS}")
        answer = self.ask("apply")
        self.assertEqual((answer["result"], answer["chainEnd"]), ("unchanged", "draft-mr"), "what was written holds")

    def test_each_answer_has_its_words(self):
        for end in ("mr-ready", "merge"):
            item = self.item(self.ask("report", "--chain-end", end), "chain_end")
            self.assertEqual((item["wanted"], item["today"], item["text"] is None), (end, "mr-ready", False))

    def test_an_answer_that_is_flowkit_s_default_is_written_down_all_the_same(self):
        """Else the next call, made without it, would take pushing for a question nobody answered, and switch it off."""
        answer = self.ask("apply", "--chain-end", "mr-ready")
        self.assertEqual((self.item(answer, "chain_end")["done"], self.conf.read_text().splitlines()[1]), (True, "chain_end=mr-ready"))
        answer = self.ask("apply")
        self.assertEqual((answer["result"], answer["chainEnd"], answer["lines"]["git_push"]), ("unchanged", "mr-ready", "on"))

    def test_an_answer_that_came_too_late_is_refused_and_never_dropped_without_a_word(self):
        self.ask("apply")
        before = self.everything()
        self.golden("refused-setup-settled.json", self.ask("apply", "--chain-end", "draft-mr"))
        self.assertEqual(self.ask("report", "--chain-end", "draft-mr")["refused"], "settled")
        self.assertEqual(self.ask("apply", "--chain-end", "branch")["result"], "unchanged", "the one that holds is no other answer")
        self.assertEqual(self.everything(), before)
        self.conf.write_text("git_push=on\nchain_end=merge\n")
        answer = self.ask("report")
        self.assertEqual((answer["chainEnd"], self.item(answer, "git_push")["today"]), ("merge", "on"), "as the person has it now")
        self.assertIn("`handoff.py conf git_push off` changes it", self.ask("report", "--chain-end", "branch")["text"])

    def test_an_unknown_plan_gets_the_light_table_and_somebody_signed_out_gets_it_later(self):
        self.plan(None)  # an API key
        answer = self.ask("report")
        self.assertEqual((answer["plan"], self.item(answer, "models")["wanted"]), ({"name": None, "signedIn": True}, "light"))
        self.plan(None, signed_in=False)
        answer = self.ask("report")
        self.assertEqual((answer["plan"], self.item(answer, "models")["wanted"]), ({"name": None, "signedIn": False}, None))
        answer = self.ask("apply")
        item = self.item(answer, "models")
        self.assertEqual((answer["result"], item["done"], item["today"]), ("partly", False, None))
        self.assertIn("sign in", item["error"])
        self.assertEqual([i["name"] for i in answer["items"] if i["done"] is False], ["models"], "everything else is done")
        self.plan("team")
        answer = self.ask("apply")
        self.assertEqual((answer["result"], self.changed(answer), self.item(answer, "models")["today"]), ("applied", {"models": "write"}, "full"))

    def test_what_could_not_be_done_is_named_and_the_next_call_does_that_alone(self):
        self.breaks(ladder='Plugin "ladder" not found in marketplace "flowkit"')
        (self.tmp / "refuse").write_text("")
        self.golden("setup-partly.json", self.ask("apply"))
        (self.tmp / "refuse").unlink()
        self.breaks()
        report = self.ask("report")
        self.assertEqual((report["state"], self.changed(report)), ("flowkit", {"ladder": "install", "models": "write", "timer": "install"}))
        answer = self.ask("apply")
        self.assertEqual((answer["result"], self.changed(answer)), ("applied", self.changed(report)))
        self.assertEqual(self.ask("apply")["result"], "unchanged")

    def test_done_is_what_stands_there_afterwards_not_what_was_said(self):
        fake_claude.put(self.claude, "board", "0.31.0")
        self.breaks(board=None, coordinate=None)
        answer = self.ask("apply")
        for name, today in (("board", "0.31.0"), ("coordinate", None)):
            item = self.item(answer, name)
            self.assertEqual((item["done"], item["today"], item["error"]), (False, today, f"it reads {today or 'nothing'} afterwards"))
        self.assertEqual([c["name"] for c in self.record()["changes"] if not c["done"]], ["board", "coordinate"])

    def test_without_claude_the_settings_are_written_and_the_rest_is_named(self):
        (self.tmp / "bin" / "claude").unlink()
        answer = self.ask("apply", PATH=f"{self.tmp / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin")
        self.assertEqual((answer["result"], answer["plan"]), ("partly", {"name": None, "signedIn": None}))
        self.assertIn("no `claude` answers", self.item(answer, "board")["error"])
        self.assertEqual(answer["lines"], {"git_push": "off", "remote_control": "off"})

    # what is a person's

    def test_a_setting_changed_or_taken_out_since_is_theirs(self):
        self.ask("apply")
        self.conf.write_text(self.conf.read_text().replace("git_push=off", "git_push=on").replace("autoclose=on\n", ""))
        (self.config / "ladder.md").write_text((self.config / "ladder.md").read_text().replace("| review | opus | high |", "| review | opus | xhigh |"))
        settings = json.loads((self.claude / "settings.json").read_text())
        fake_claude.write(self.claude / "settings.json", {k: v for k, v in settings.items() if k != "statusLine"})
        before = self.everything()
        answer = self.ask("apply")
        self.assertEqual((answer["result"], answer["lines"]["git_push"]), ("unchanged", "on"))
        self.assertEqual({i["name"]: (i["today"], i["why"]) for i in answer["items"] if i["why"] == "yours"},
                         {"git_push": ("on", "yours"), "autoclose": ("off", "yours"), "models": ("yours", "yours"), "statusline": (None, "yours")})
        self.assertEqual(self.everything(), before)

    def test_another_plan_moves_what_is_still_as_it_was_written(self):
        self.plan("pro")
        self.ask("apply")
        self.plan("max")
        answer = self.ask("apply")
        self.assertEqual((answer["result"], self.changed(answer)), ("applied", {"models": "write", "slots": "write"}))
        self.assertEqual([(i["before"], i["today"]) for i in answer["items"] if i["done"]], [("light", "full"), ("1", "3")])
        self.assertIn("| implementation | opus | medium |", (self.config / "ladder.md").read_text())
        self.assertRegex((self.config / "capacity.conf").read_text(), r"(?m)^slots = 3$")
        self.assertEqual({c["name"]: c["before"] for c in self.record()["changes"] if c["name"] in ("models", "slots")},
                         {"models": None, "slots": None}, "before the setup there was neither")
        for name in ("ladder.md", "capacity.conf"):
            (self.config / name).write_text((self.config / name).read_text() + "# mine now\n")
        self.plan("pro")
        before = self.everything()
        answer = self.ask("apply")
        self.assertEqual((answer["result"], [(self.item(answer, name)["today"], self.item(answer, name)["why"]) for name in ("models", "slots")]),
                         ("unchanged", [("yours", "yours"), ("3", "yours")]))
        self.assertEqual(self.everything(), before)

    def test_what_flowkit_runs_on_is_put_back(self):
        self.ask("apply")
        (self.bin / "flowkit-board").unlink()
        self.loaded.unlink()  # booted out by hand
        listed = fake_claude.read(self.claude / "plugins" / "installed_plugins.json")
        del listed["plugins"]["board@flowkit"]
        fake_claude.write(self.claude / "plugins" / "installed_plugins.json", listed)
        job = self.plist.read_bytes()
        answer = self.ask("apply", LANG="bg_BG.UTF-8")
        self.assertEqual((answer["result"], self.changed(answer)), ("applied", {"board": "install", "commands": "install", "timer": "install"}))
        self.assertEqual([self.item(answer, name)["before"] for name in ("commands", "timer")], [None, "stopped"])
        self.assertTrue((self.bin / "flowkit-board").is_file())
        self.assertEqual((self.loaded.read_bytes(), self.plist.read_bytes()), (job, job), "loaded as it was written")

    def test_somebody_who_set_flowkit_up_keeps_every_value(self):
        self.by_hand()
        fake_claude.put(self.claude, "board", "0.31.0")
        fake_claude.put(self.claude, "brain", "0.1.0")
        mine = self.conf.read_bytes(), self.plist.read_bytes()
        self.golden("setup-report-yours.json", self.ask("report"))
        self.assertEqual(self.ask("apply", "--chain-end", "merge")["refused"], "settled")
        self.golden("setup-applied-yours.json", self.ask("apply"))
        self.assertEqual((self.conf.read_bytes(), self.plist.read_bytes()), mine)
        settings = json.loads((self.claude / "settings.json").read_text())
        self.assertEqual((settings["statusLine"]["command"], settings["model"]), ("my-line", "opus"))
        self.assertFalse((self.config / "ladder.md").exists() or (self.config / "capacity.conf").exists() or (self.config / "statusline.py").exists())
        self.assertNotIn("an older one", (self.bin / "flowkit-tick").read_text())
        self.assertEqual(self.ask("apply")["result"], "unchanged")
        self.conf.unlink()
        self.assertEqual(self.ask("report")["state"], "yours", "what a person was at the first call counts")

    def test_somebody_who_worked_with_flowkit_and_set_nothing_is_no_new_person(self):
        (self.claude / "stories").mkdir()
        (self.claude / "stories" / "billing.md").write_text("# billing\n")
        answer = self.ask("apply")
        self.assertEqual((answer["state"], answer["lines"]), ("yours", {"git_push": "on", "remote_control": "on"}))
        self.assertFalse(self.conf.exists())

    def test_the_app_s_own_line_is_no_setup(self):
        self.conf.write_text('# the app\nask_listener=identifier "x"')
        self.assertEqual(self.ask("apply")["state"], "new")
        self.assertEqual(self.conf.read_text(), f'# the app\nask_listener=identifier "x"\n{NOTE}\ngit_push=off\nremote_control=off\n{OURS}')

    def test_the_settings_are_written_in_one_step_through_a_link(self):
        real = self.tmp / "dotfiles" / "handoff.conf"
        real.parent.mkdir()
        real.write_text("# mine\n")
        real.chmod(0o600)
        self.conf.symlink_to(real)
        os.link(real, self.tmp / "dotfiles" / "as-it-was")
        self.ask("apply")
        self.assertTrue(self.conf.is_symlink())
        self.assertIn("git_push=off", real.read_text())
        self.assertEqual((self.tmp / "dotfiles" / "as-it-was").read_text(), "# mine\n", "a new file took its place, and nothing was emptied")
        self.assertEqual((real.stat().st_mode & 0o777, sorted(p.name for p in real.parent.iterdir())), (0o600, ["as-it-was", "handoff.conf"]))

    def test_a_table_of_models_that_is_the_recommended_one_does_not_differ(self):
        self.conf.write_text("autoretry=on\n")
        fake_claude.put(self.claude, "ladder", "0.4.0")
        self.ladder("write", "--reset")
        item = self.item(self.ask("report"), "models")
        self.assertEqual((item["today"], item["why"]), ("full", "same"))
        self.plan("pro")
        item = self.item(self.ask("report"), "models")
        self.assertEqual((item["today"], item["wanted"], item["why"]), ("yours", "light", "yours"))
        (self.config / "ladder.md").write_text("# my own ladder\n")
        self.assertEqual(self.item(self.ask("report"), "models")["today"], "yours")

    def test_a_settings_file_that_is_no_json_is_left_alone(self):
        (self.claude / "settings.json").write_text('{"model": "opus",}')
        item = self.item(self.ask("report"), "statusline")
        self.assertEqual((item["today"], item["change"], item["why"]), ("yours", None, "yours"))

    # the plugins, in each config folder

    def test_each_config_folder_that_has_flowkit_is_brought_up_to_date(self):
        self.by_hand()
        self.conf.write_text("autoclose=on\nautoretry=on\n")
        (self.config / "kit-version").write_text("0.60.0\n")
        for name in ("board", "ladder", "coordinate"):
            fake_claude.put(self.claude, name, NEWEST[name])
        fake_claude.write(self.claude / "settings.json", {"statusLine": {"type": "command", "command": f'python3 "{self.config / "statusline.py"}"'}})
        self.ladder("write", "--reset")
        old = {"handoff": "0.57.0", "board": "0.31.0"}
        for name, version in old.items():
            fake_claude.put(self.work, name, version)
        fake_claude.catalog(self.work, {**NEWEST, **old}, asked=30 * 86400)
        fake_claude.write(self.work / ".claude.json", {})
        for name in (".claude-backup", ".claude-other"):  # a copy Claude Code never ran in; one without flowkit
            fake_claude.catalog(self.tmp / name, NEWEST)
        fake_claude.put(self.tmp / ".claude-backup", "handoff", "0.57.0")
        fake_claude.write(self.tmp / ".claude-other" / ".claude.json", {})
        self.golden("setup-report-two-folders.json", self.ask("report"))
        self.called()
        self.golden("setup-applied-two-folders.json", self.ask("apply"))
        self.assertEqual([c for c in self.called() if c[1] == "plugin"],
                         [[str(self.work), "plugin", "marketplace", "update", "flowkit"],
                          [str(self.work), "plugin", "update", "handoff@flowkit", "--scope", "user", "--json"],
                          [str(self.work), "plugin", "update", "board@flowkit", "--scope", "user", "--json"]])
        # called for the second folder, the first is the other one, and it is named to nobody
        answer = self.ask("report", CLAUDE_CONFIG_DIR=str(self.work))
        self.assertEqual((answer["folder"], self.item(answer, "ladder", str(self.work))["change"]), (str(self.work), "install"))
        self.publish({**NEWEST, "board": "0.36.0"})
        fake_claude.catalog(self.claude, NEWEST, asked=86400)
        self.called()
        self.ask("apply", CLAUDE_CONFIG_DIR=str(self.work))
        self.assertIn([None, "plugin", "update", "board@flowkit", "--scope", "user", "--json"], self.called())

    def test_a_folder_on_another_line_of_the_marketplace_has_its_own_versions(self):
        self.by_hand()
        fake_claude.put(self.work, "handoff", "0.57.0")
        fake_claude.catalog(self.work, {**NEWEST, "handoff": "0.57.0"})
        fake_claude.write(self.work / ".claude.json", {})
        known = self.work / "plugins" / "known_marketplaces.json"
        self.assertEqual(self.item(self.ask("report"), "handoff", str(self.work))["change"], "update")
        fake_claude.write(known, {"flowkit": {**fake_claude.read(known)["flowkit"], "source": {"source": "github", "ref": "early"}}})
        self.assertEqual(self.item(self.ask("report"), "handoff", str(self.work))["why"], "same")

    def test_a_marketplace_that_names_releases(self):
        at = self.claude / "plugins" / "marketplaces" / "flowkit" / ".claude-plugin" / "marketplace.json"
        fake_claude.write(at, {"name": "flowkit", "plugins": [
            {"name": "handoff", "source": {"source": "git-subdir", "url": "https://x", "path": "plugins/handoff", "ref": "handoff-v0.61.0"}},
            {"name": "board", "source": {"source": "git-subdir", "url": "https://x", "path": "plugins/board"}, "version": "0.36.0"}]})
        answer = self.ask("report")
        self.assertEqual([(self.item(answer, name)["wanted"], self.item(answer, name)["change"]) for name in ("handoff", "board", "commands")],
                         [("0.61.0", "update"), ("0.36.0", "install"), ("0.61.0", "install")])

    def test_a_plugin_whose_newest_version_nobody_names_is_installed_all_the_same(self):
        at = self.claude / "plugins" / "marketplaces" / "flowkit" / ".claude-plugin" / "marketplace.json"
        fake_claude.write(at, {"name": "flowkit", "plugins": [{"name": "board", "source": {"source": "npm", "package": "x"}}]})
        item = self.item(self.ask("apply"), "board")
        self.assertEqual((item["wanted"], item["today"], item["done"]), (None, "0.35.0", True))

    def test_two_folders_that_share_their_plugins_are_one(self):
        self.work.mkdir()
        (self.work / "plugins").symlink_to(self.claude / "plugins")
        fake_claude.write(self.work / ".claude.json", {})
        self.assertEqual({i["path"] for i in self.ask("report")["items"] if i["kind"] == "plugin"}, {str(self.claude)})

    def test_a_newer_version_is_looked_for_first(self):
        self.ask("apply")
        self.publish({**NEWEST, "handoff": "0.61.0", "board": "0.35.1"})
        self.assertEqual(self.ask("apply")["result"], "unchanged", "the marketplace was asked less than ten minutes ago")
        fake_claude.catalog(self.claude, NEWEST, asked=3600)
        self.assertEqual(self.changed(self.ask("report")), {}, "the report knows what Claude Code last saw")
        answer = self.ask("apply")
        self.assertEqual((answer["result"], self.changed(answer)), ("applied", {"handoff": "update", "board": "update", "commands": "update"}))
        self.assertEqual([(i["before"], i["today"]) for i in answer["items"] if i["change"]],
                         [("0.60.0", "0.61.0"), ("0.35.0", "0.35.1"), ("0.60.0", "0.61.0")])
        self.assertEqual((self.config / "kit-version").read_text(), "0.61.0\n", "copied from the one that is new")

    def test_a_marketplace_that_does_not_answer_is_said_once(self):
        self.ask("apply")
        fake_claude.catalog(self.claude, NEWEST, asked=3600)
        self.breaks(marketplace="could not reach github.com")
        answer = self.ask("apply")
        self.assertEqual((answer["result"], self.changed(answer)), ("partly", {"handoff": "update"}))
        self.assertIn("could not reach github.com", self.item(answer, "handoff")["error"])

    def test_a_plugin_that_is_off_or_newer_or_a_project_s_own(self):
        fake_claude.put(self.claude, "board", "0.31.0")
        fake_claude.write(self.claude / "settings.json", {"enabledPlugins": {"board@flowkit": False}})
        fake_claude.put(self.claude, "ladder", "0.5.0")
        fake_claude.put(self.claude, "coordinate", "0.3.2", scope="project")
        answer = self.ask("apply")
        self.assertEqual({name: (self.item(answer, name)["today"], self.item(answer, name)["change"], self.item(answer, name)["why"])
                          for name in ("board", "ladder", "coordinate")},
                         {"board": ("0.31.0", None, "off"), "ladder": ("0.5.0", None, "newer"), "coordinate": ("0.3.2", "install", None)},
                         "an older one would take a person back, and one project's plugin is not the person's")

    # the timer

    def test_an_older_timer_is_brought_up_to_date_and_keeps_its_path(self):
        self.by_hand()
        for kind, load in (("Standard", True), ("Interactive", False)):
            self.timer(kind, load)
            answer = self.ask("apply")
            item = self.item(answer, "timer")
            self.assertEqual((item["before"], item["today"], item["done"]), ("old" if load else "stopped", "on", True), kind)
            job = plistlib.loads(self.plist.read_bytes())
            self.assertEqual((job["ProcessType"], job["EnvironmentVariables"]), ("Interactive", {"PATH": "/my/own:/usr/bin", "LANG": "bg_BG.UTF-8"}))
            self.assertEqual(self.loaded.read_bytes(), self.plist.read_bytes())
            self.loaded.unlink()
        self.timer()
        self.loaded.write_bytes(self.plist.read_bytes().replace(b"Interactive", b"Standard"))  # the file is new, and an older one runs
        self.assertEqual(self.item(self.ask("report"), "timer")["today"], "old")

    def test_a_timer_that_works_for_another_config_folder_is_named_and_left(self):
        self.by_hand()
        job = plistlib.loads(self.plist.read_bytes())
        job["EnvironmentVariables"]["CLAUDE_CONFIG_DIR"] = str(self.work)
        self.plist.write_bytes(plistlib.dumps(job))
        self.loaded.write_bytes(self.plist.read_bytes())
        before = self.plist.read_bytes()
        item = self.item(self.ask("apply"), "timer")
        self.assertEqual((item["today"], item["change"], item["why"]), ("elsewhere", None, "yours"))
        self.assertEqual(self.plist.read_bytes(), before)
        fake_claude.put(self.work, "handoff", "0.60.0")
        self.assertEqual(self.item(self.ask("report", CLAUDE_CONFIG_DIR=str(self.work)), "timer")["today"], "on")

    def test_no_timer_where_there_is_no_launchd(self):
        answer = self.ask("apply", FLOWKIT_LAUNCHCTL=str(self.tmp / "no-launchctl"))
        self.assertEqual((answer["result"], [i["name"] for i in answer["items"] if i["kind"] == "part"]), ("applied", ["commands"]))
        self.assertEqual(len(list(self.bin.iterdir())), 9)

    def test_the_tmux_kit_s_own_files_move_with_the_commands(self):
        self.by_hand()
        (self.config / "tmux.conf").write_text("an older kit\n")
        self.ask("apply")
        self.assertNotIn("an older kit", (self.config / "tmux.conf").read_text())

    # the record, which `remove` reads

    def test_the_record_has_each_change_with_the_value_before(self):
        self.by_hand()
        self.ask("apply")
        record = self.record()
        self.assertEqual((record["version"], record["person"]), (1, "yours"))
        kept = {(c["name"], c["path"]): (c["before"], c["after"], c["done"]) for c in record["changes"]}
        self.assertEqual(kept, {("board", str(self.claude)): (None, "0.35.0", True), ("ladder", str(self.claude)): (None, "0.4.0", True),
                                ("coordinate", str(self.claude)): (None, "0.3.2", True), ("commands", str(self.bin)): ("0.57.0", "0.60.0", True)})

    def test_the_record_tells_a_file_that_is_as_it_was_written(self):
        self.plan("pro")
        self.ask("apply")
        record = self.record()
        self.assertEqual(record["person"], "new")
        kept = {c["name"]: c for c in record["changes"]}
        self.assertEqual((kept["git_push"]["before"], kept["git_push"]["after"]), (None, "off"))
        for name, path in (("models", self.config / "ladder.md"), ("slots", self.config / "capacity.conf"), ("timer", self.plist)):
            self.assertEqual(kept[name]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest(), name)

    def test_a_call_that_was_cut_off_is_taken_up_where_it_stopped(self):
        fake_claude.write(self.config / "setup.json", {"version": 1, "person": "new", "changes": [
            {"name": "git_push", "path": str(self.conf), "before": None, "after": "off", "done": False},
            {"name": "autoclose", "path": str(self.conf), "before": None, "after": "on", "done": True}]})
        self.conf.write_text("remote_control=off\n")
        answer = self.ask("apply")
        self.assertEqual((answer["state"], answer["result"]), ("flowkit", "applied"))
        self.assertEqual([self.item(answer, name)["change"] for name in ("git_push", "remote_control", "autoclose", "autoretry")],
                         ["write", None, None, "write"], "autoclose was written, and somebody took it out")

    def test_a_call_that_was_cut_off_before_it_could_say_so_wrote_all_the_same(self):
        """The lines are written before the plugins are asked for, which can take minutes, and each is only then noted as
        written: what a call that broke off in between left has to stay known as flowkit's."""
        self.plan("pro")
        self.ask("apply")
        record = self.record()
        fake_claude.write(self.config / "setup.json", {**record, "changes": [
            {**{k: c[k] for k in ("name", "path", "before", "after")}, "done": False} for c in record["changes"]]})
        answer = self.ask("apply")
        self.assertEqual((answer["state"], self.changed(answer)), ("new", {"git_push": "write"}), "the answer alone is written once more")
        as_it_was = lambda rec: {c["name"]: {k: c.get(k) for k in ("before", "after", "done", "sha256")} for c in rec["changes"]}
        self.assertEqual(as_it_was(self.record()), as_it_was(record))
        self.assertEqual(self.ask("apply", "--chain-end", "merge")["refused"], "settled")

    # after a removal

    def taken_back(self, conf, **record):
        """Somebody who took flowkit out: the record is a mark, their tasks are still there, and so are lines of their own."""
        fake_claude.write(self.config / "setup.json", {"version": 1, "person": "new", "changes": [], **record})
        (self.claude / "stories").mkdir(exist_ok=True)
        (self.claude / "stories" / "billing.md").write_text("# billing\n")
        self.conf.write_text(conf)

    def test_the_answer_goes_over_a_line_that_a_removal_left(self):
        mine = "# mine\ngit_push=on\nchain_end=merge\nremote_control=on\nremind=on\n"
        rest = f"# mine\nremote_control=on\nremind=on\n{NOTE}\n"
        for args, line, lines in (((), "git_push=off", {"git_push": "off", "remote_control": "on"}),
                                  (("--chain-end", "draft-mr"), "chain_end=draft-mr", {"git_push": "on", "remote_control": "on"})):
            self.taken_back(mine)
            name = line.partition("=")[0]
            report = self.ask("report", *args)
            self.assertEqual((report["state"], self.item(report, name)["change"]), ("new", "write"))
            answer = self.ask("apply", *args)
            self.assertEqual((self.item(answer, name)["done"], answer["lines"], answer["chainEnd"]), (True, lines, args[-1] if args else "branch"))
            self.assertEqual(self.conf.read_text(), f"{rest}{line}\n{OURS}", "the app says what they answered, and an old line said another thing")
            self.assertEqual(self.item(answer, "remote_control")["why"], "yours", "no answer was asked for: it holds again")
            self.assertEqual(self.ask("report", "--chain-end", "merge")["refused"], "settled")

    def test_an_answer_that_an_old_line_says_already_is_written_all_the_same(self):
        self.taken_back("chain_end=merge\ngit_push=no\n")
        answer = self.ask("apply")
        self.assertEqual((self.item(answer, "git_push")["done"], self.conf.read_text()), (True, f"{NOTE}\ngit_push=off\nremote_control=off\n{OURS}"),
                         "else the next answer would be taken, and a slip of the pen would keep pushing off")

    def test_after_a_removal_that_broke_off_what_is_gone_was_never_written(self):
        self.ask("apply")
        changes = self.record()["changes"]
        for left, state, change in (([], "new", "write"), (["git_push=off"], "flowkit", None)):
            self.taken_back("".join(f"{line}\n" for line in left), removing=True, changes=changes)
            self.loaded.unlink(missing_ok=True)
            self.plist.unlink(missing_ok=True)
            for name in ("board", "coordinate", "ladder"):
                fake_claude.main(self.tmp, ["plugin", "uninstall", f"{name}@flowkit", "--scope", "user", "--json"])
            for path in (*self.bin.iterdir(), self.config / "ladder.md", self.claude / "settings.json"):
                path.unlink()
            report = self.ask("report")
            self.assertEqual((report["state"], self.item(report, "git_push")["change"]), (state, change), left)
            self.assertEqual(self.ask("report", "--chain-end", "merge")["refused"], "settled" if left else None)
            answer = self.ask("apply")
            self.assertEqual((answer["result"], answer["lines"], self.changed(answer).get("autoclose")),
                             ("applied", {"git_push": "off", "remote_control": "off"}, "write"))
            self.assertEqual(("removing" in self.record(), {c["done"] for c in self.record()["changes"]}), (False, {True}))
            self.assertEqual(self.ask("apply")["result"], "unchanged")

    # who may call

    def test_what_refuses_a_call(self):
        before = self.everything()
        self.golden("refused-setup-inside.json", self.ask("apply", CLAUDECODE="1"))
        self.assertEqual(self.ask("report", CLAUDECODE="1")["result"], "report", "a session may look")
        for args in ((), ("take",), ("apply", "now"), ("apply", "--dry-run"), ("remove", "now"), ("remove", "--chain-end", "merge"), ("apply", "--chain-end"), ("apply", "--chain-end", "push"), ("report", "--dry-run")):
            answer = self.ask(*args)
            self.assertEqual((answer["exit"], answer["refused"], answer["items"]), (2, "usage", None), args)
        self.assertEqual(self.everything(), before)
        lock = self.config / "setup.lock"
        with lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            answer = self.ask("apply")
            self.assertEqual((answer["exit"], answer["refused"]), (1, "lock"))
            self.assertEqual(self.ask("report")["result"], "report")

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_an_answer_comes_whatever_happens(self):
        self.config.chmod(0o500)
        self.addCleanup(self.config.chmod, 0o700)
        answer = self.ask("apply")
        self.assertEqual((answer["result"], answer["exit"], answer["refused"]), ("refused", 1, "failed"))
        self.assertIn("Permission denied", answer["text"])
        self.assertEqual([c for c in self.called() if c[1] == "plugin"], [], "nothing is done that cannot be written down")

    def test_the_plans_with_the_full_table_are_the_ladder_plugin_s(self):
        def load(path):
            spec = importlib.util.spec_from_file_location(f"held_{path.stem}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            ours, ladder = load(test_start.PLUGIN / "scripts" / "setup_call.py"), load(fake_claude.REPO / "ladder" / "scripts" / "ladder.py")
        self.assertEqual(set(ours.FULL), ladder.FULL_PLANS)
        self.assertEqual(set(ladder.DEFAULTS), {"full", "light"})


class Conf(test_start.Case):
    def test_conf_writes_the_file_in_one_step(self):
        """A launch that reads the file while an app's switch writes it finds the old lines or the new ones, never none."""
        self.conf.write_text("git_push=off\n" + "# a line of mine\n" * 200)
        empty, over = [], threading.Event()

        def look():
            while not over.is_set():
                if not self.conf.read_text().startswith("git_push=off\n"):
                    empty.append(time.time())
        looker = threading.Thread(target=look)
        looker.start()
        os.link(self.conf, self.tmp / "as-it-was")
        for n in range(5):
            code, out, err = self.run_it(test_start.HANDOFF, "conf", "autoretry", "on" if n % 2 else "off")
            self.assertEqual(code, 0, err)
        over.set()
        looker.join()
        self.assertEqual(empty, [])
        self.assertNotIn("autoretry", (self.tmp / "as-it-was").read_text(), "the file was replaced, not emptied and filled")
        self.assertEqual(self.conf.read_text().splitlines()[-1], "autoretry=off")


if __name__ == "__main__":
    unittest.main()
