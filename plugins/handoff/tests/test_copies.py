"""Run with `python3 -m unittest discover plugins/handoff/tests`. A copy of the project for each task: scripts/copies.py on git
repositories of the test's own, then flowkit-spawn --copy as it is installed, with a `claude` that writes down how it was
started."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_start import SID, Case

PLUGIN = Path(__file__).resolve().parent.parent
CLOSED = "# {0}\n> launched {0}-1 · 2026-12-28 10:00 · by you\n\n## {0}-1 · 2026-12-28 11:00\nNext: none\n\nDONE\n- it\n"


def load():
    spec = importlib.util.spec_from_file_location("flowkit_copies", PLUGIN / "scripts" / "copies.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(folder, *words, ok=True):
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *words], capture_output=True, text=True)
    if ok and done.returncode:
        raise AssertionError(f"git {' '.join(words)}: {done.stderr}")
    return done.stdout.rstrip("\n")


def commit(folder, name, text="", message=None):
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(folder, "add", name)
    git(folder, "commit", "-qm", message or name)


def everything(folder):
    """The person's folder as they left it: each file's bytes, what is staged, the commit, the branch and the stash."""
    files = {str(p.relative_to(folder)): p.read_bytes() for p in Path(folder).rglob("*") if p.is_file() and ".git" not in p.relative_to(folder).parts}
    return files, git(folder, "status", "--porcelain"), git(folder, "diff", "--cached"), git(folder, "rev-parse", "HEAD"), git(folder, "branch", "--show-current"), \
        git(folder, "stash", "list")


def unsaved(folder):
    """One file changed, one staged, one git does not know."""
    (folder / "app.py").write_text("half a thought\n")
    (folder / "staged.py").write_text("staged\n")
    git(folder, "add", "staged.py")
    (folder / "notes.txt").write_text("mine\n")


class Copies(unittest.TestCase):
    def setUp(self):
        self.copies = load()
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.shop = self.tmp / "shop"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.shop)], check=True)
        commit(self.shop, "app.py", "one\n")

    def folders(self):
        return sorted(p.name for p in self.tmp.iterdir())

    def test_a_copy_lies_beside_the_project_and_what_is_unsaved_stays_where_it_is(self):
        commit(self.shop, "old.py", "a name\n")
        unsaved(self.shop)
        git(self.shop, "mv", "old.py", "new.py")
        (self.shop / ".claude").mkdir()
        (self.shop / ".claude" / "mine.md").write_text("")
        before = everything(self.shop)
        made = self.copies.make(self.shop, "fix-login")
        self.assertEqual((made.folder, made.cwd, made.branch, made.project, made.made),
                         (str(self.tmp / "shop-fix-login"), str(self.tmp / "shop-fix-login"), "flowkit/fix-login", str(self.shop), True))
        copy = Path(made.folder)
        self.assertEqual((git(copy, "branch", "--show-current"), git(copy, "rev-parse", "HEAD"), git(copy, "status", "--porcelain")),
                         ("flowkit/fix-login", git(self.shop, "rev-parse", "HEAD"), ""))
        self.assertEqual(sorted(p.name for p in copy.iterdir()), [".git", "app.py", "old.py"])
        self.assertEqual((copy / "app.py").read_text(), "one\n", "as it was committed")
        self.assertEqual(sorted(made.unsaved), ["app.py", "new.py", "notes.txt", "staged.py"], "what the task has to know is missing")
        commit(copy, "app.py", "two\n")
        self.assertEqual(everything(self.shop), before)

    def test_a_dry_run_makes_nothing_and_names_what_it_would(self):
        made = self.copies.make(self.shop, "fix-login", dry=True)
        self.assertEqual((made.folder, made.made), (str(self.tmp / "shop-fix-login"), False))
        self.assertEqual((self.folders(), git(self.shop, "branch", "--format=%(refname:short)")), (["shop"], "main"))

    def test_a_task_goes_on_in_its_copy(self):
        first = self.copies.make(self.shop, "fix-login")
        commit(first.folder, "login.py", "done\n")
        for at in (self.shop, first.folder):
            again = self.copies.make(at, "fix-login")
            self.assertEqual((again.folder, again.project, again.made), (first.folder, str(self.shop), False), at)
        self.assertEqual((self.copies.story_of(first.folder), self.copies.story_of(self.shop), self.copies.story_of(self.tmp)), ("fix-login", "", ""))
        shutil.rmtree(first.folder)  # by hand, git not told
        self.assertEqual(self.copies.make(self.shop, "fix-login").folder, first.folder)
        self.assertEqual((Path(first.folder) / "login.py").read_text(), "done\n", "its branch had it")
        git(self.shop, "worktree", "remove", first.folder)
        again = self.copies.make(self.shop, "fix-login")
        self.assertEqual((again.added, again.made), (True, False), "its branch was there: nothing takes that back")
        self.assertEqual((Path(first.folder) / "login.py").read_text(), "done\n")

    def test_a_follow_up_starts_where_the_project_is_once_the_work_is_in_there(self):
        copy = Path(self.copies.make(self.shop, "fix-login").folder)
        commit(copy, "login.py", "done\n")
        commit(self.shop, "more.py")
        self.copies.make(self.shop, "fix-login")
        self.assertFalse((copy / "more.py").exists(), "its own work is not in the project yet: left as it is")
        git(self.shop, "merge", "-q", "-m", "take it", "flowkit/fix-login")
        (copy / "half.py").write_text("")
        self.copies.make(self.shop, "fix-login")
        self.assertFalse((copy / "more.py").exists(), "nor with work nobody committed in it")
        (copy / "half.py").unlink()
        for rows in ([{"cwd": str(copy)}], None):
            self.copies.make(self.shop, "fix-login", lambda: rows)
            self.assertFalse((copy / "more.py").exists(), "nor under a session, or where nobody can say")
        os.utime(copy / ".git", (0, 0))
        self.copies.make(self.shop, "fix-login")
        self.assertEqual(git(copy, "rev-parse", "HEAD"), git(self.shop, "rev-parse", "HEAD"))
        self.assertLess(time.time() - os.path.getmtime(copy / ".git"), 60, "sweep's hour runs from the last start in it")

    def test_a_folder_inside_the_repository_is_the_same_folder_inside_the_copy(self):
        commit(self.shop, "apps/web/index.html", "hi\n")
        made = self.copies.make(self.shop / "apps" / "web", "fix-login")
        self.assertEqual((made.folder, made.cwd, made.project),
                         (str(self.tmp / "shop-fix-login"), str(self.tmp / "shop-fix-login" / "apps" / "web"), str(self.shop)))
        (self.shop / "new").mkdir()
        with self.assertRaisesRegex(self.copies.NoCopy, "new is in no commit of "):
            self.copies.make(self.shop / "new", "other")
        self.assertEqual(self.folders(), ["shop", "shop-fix-login"])

    def test_a_worktree_of_the_person_s_own_is_the_project_where_they_work_in_it(self):
        git(self.shop, "worktree", "add", "-q", "-b", "wip", str(self.tmp / "mine"))
        commit(self.tmp / "mine", "wip.py")
        made = self.copies.make(self.tmp / "mine", "fix-login")
        self.assertEqual((made.folder, made.project), (str(self.tmp / "shop-fix-login"), str(self.tmp / "mine")))
        self.assertTrue((Path(made.folder) / "wip.py").exists(), "from the commit that folder is on")
        self.assertEqual(self.copies.closed_to(made), [str(self.tmp / "mine"), str(self.shop)])
        self.assertEqual(self.copies.story_of(self.tmp / "mine"), "")
        again = self.copies.make(made.folder, "fix-login")
        self.assertEqual((again.project, self.copies.closed_to(again)), (str(self.tmp / "mine"), [str(self.tmp / "mine"), str(self.shop)]),
                         "a launch from inside the copy, as a close makes it, knows whose folder it was made for")
        git(self.shop, "worktree", "remove", "--force", str(self.tmp / "mine"))
        self.assertEqual(self.copies.make(made.folder, "fix-login").project, str(self.shop), "that folder is gone: the repository's own")

    def test_names(self):
        (self.tmp / "shop-fix-login").mkdir()
        self.assertEqual(self.copies.make(self.shop, "fix-login").folder, str(self.tmp / "shop-fix-login-2"), "a folder that is there is nobody's to take")
        self.assertEqual(self.copies.make(self.shop, "shop-improvements").folder, str(self.tmp / "shop-improvements"), "the project once")

    def test_where_no_copy_can_be_made(self):
        plain, empty = self.tmp / "plain", self.tmp / "empty"
        plain.mkdir()
        subprocess.run(["git", "init", "-q", str(empty)], check=True)
        for at, said in ((plain, "plain is in no git repository"), (empty, "empty has no commit yet")):
            with self.assertRaisesRegex(self.copies.NoCopy, said):
                self.copies.make(at, "fix-login")
        git(self.shop, "branch", "flowkit")
        with self.assertRaisesRegex(self.copies.NoCopy, "flowkit"):  # git's own words
            self.copies.make(self.shop, "fix-login")
        self.assertEqual(self.folders(), ["empty", "plain", "shop"])
        git(self.shop, "branch", "-m", "flowkit", "mine")
        hook = self.shop / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho no node here >&2\nexit 1\n")
        hook.chmod(0o755)
        self.assertTrue(self.copies.make(self.shop, "fix-login").made, "a hook of the project's that fails takes nothing from it")
        self.assertEqual((self.tmp / "shop-fix-login" / "app.py").read_text(), "one\n")
        hook.unlink()
        git(self.shop, "worktree", "remove", str(self.tmp / "shop-fix-login"))
        git(self.shop, "switch", "-q", "flowkit/fix-login")
        with self.assertRaisesRegex(self.copies.NoCopy, "shop is on the task's own branch, flowkit/fix-login: switch it"):
            self.copies.make(self.shop, "fix-login")

    def test_a_launch_that_came_to_nothing_takes_its_copy_back(self):
        made = self.copies.make(self.shop, "fix-login")
        self.copies.unmake(made)
        self.assertEqual((self.folders(), git(self.shop, "branch", "--format=%(refname:short)")), (["shop"], "main"))
        self.copies.make(self.shop, "fix-login")
        self.copies.unmake(self.copies.make(self.shop, "fix-login"))
        self.assertEqual(self.folders(), ["shop", "shop-fix-login"], "one that was there before the launch stays")
        self.copies.unmake(made)
        for change in (lambda f: commit(f, "login.py"), lambda f: (f / "half.py").write_text("")):
            made = self.copies.make(self.shop, "fix-login")
            change(Path(made.folder))
            self.copies.unmake(made)
            self.assertTrue(Path(made.folder).exists(), "with work in it, it stays")
            again = self.copies.make(self.shop, "fix-login")
            self.copies.unmake(again)
            self.assertTrue(Path(made.folder).exists(), "nor does one that was there go")
            git(self.shop, "worktree", "remove", "--force", made.folder)
            git(self.shop, "branch", "-D", made.branch)

    def test_the_copy_of_a_finished_task_goes_once_its_work_is_in_the_project(self):
        """And only then: closed for good by its story's file, all its commits in the project, nothing left in it, nobody there."""
        stories, hour = self.tmp / "stories", time.time() - 3700
        stories.mkdir()

        def world(merged=True, story=CLOSED.format("done"), left=False, old=True):
            for name in ("shop-done",):
                if (self.tmp / name).exists():
                    git(self.shop, "worktree", "remove", "--force", str(self.tmp / name))
                    git(self.shop, "branch", "-D", "flowkit/done")
            copy = Path(self.copies.make(self.shop, "done").folder)
            commit(copy, "done.py", str(time.time()))
            if merged:
                git(self.shop, "merge", "-q", "-m", "take it", "flowkit/done")
            if left:
                (copy / "left.py").write_text("")
            (stories / "done.md").write_text(story) if story else (stories / "done.md").unlink(missing_ok=True)
            if old:
                os.utime(copy / ".git", (hour, hour))
            return copy

        def swept(rows=(), keep="other"):
            return self.copies.sweep(self.shop, keep, stories, lambda: rows)

        copy = world()
        (copy / "node_modules").mkdir()
        git(self.shop, "config", "core.excludesFile", str(self.tmp / "ignored"))
        (self.tmp / "ignored").write_text("node_modules\n")
        (copy / "node_modules" / "x").write_text("")
        self.assertEqual(swept(), ["done"])
        self.assertEqual((copy.exists(), git(self.shop, "branch", "--format=%(refname:short)")), (False, "main"))
        for why, how, rows in (
                ("its work is not in the project", {"merged": False}, ()), ("something in it is not committed", {"left": True}, ()),
                ("the task is not closed", {"story": "# done\n> launched done-1 · 2026-12-28 10:00 · by you\n"}, ()),
                ("its last close starts another session", {"story": CLOSED.format("done").replace("Next: none", "Next: pending done-2")}, ()),
                ("it was started again", {"story": CLOSED.format("done") + "> launched done-2 · 2026-12-28 12:00 · by you\n"}, ()),
                ("it waits for its turn", {"story": CLOSED.format("done") + "> queued done-2 · 2026-12-28 12:00 · #1\n"}, ()),
                ("no file tells", {"story": ""}, ()), ("it was in use a minute ago", {"old": False}, ()),
                ("a session is in it", {}, [{"cwd": str(self.tmp / "shop-done" / "src")}]), ("nobody can say who is in it", {}, None)):
            with self.subTest(why):
                copy = world(**how)
                self.assertEqual((swept(rows), copy.exists()), ([], True))
        copy = world()
        self.assertEqual((swept(keep="done"), copy.exists()), ([], True), "the task that starts")
        self.assertEqual(swept([{"cwd": str(self.shop)}, {}]), ["done"], "a session elsewhere is no matter")
        git(self.shop, "worktree", "add", "-q", "-b", "wip", str(self.tmp / "mine"))
        os.utime(self.tmp / "mine" / ".git", (hour, hour))
        (stories / "wip.md").write_text(CLOSED.format("wip"))
        self.assertEqual((swept(), (self.tmp / "mine").exists()), ([], True), "a worktree of the person's own is not flowkit's")

    def test_what_the_session_is_told(self):
        unsaved(self.shop)
        made = self.copies.make(self.shop, "fix-login")
        said = self.copies.words(made)
        for part in (f"in a copy of the project: {made.folder}, ", "on the branch `flowkit/fix-login`", f"The folder the user has open is {self.shop}",
                     "Not saved in a commit there, and so not in this copy: app.py, notes.txt, staged.py.", f"`git -C {self.shop} merge flowkit/fix-login`"):
            self.assertIn(part, said)
        self.assertNotIn("left uncommitted", said)
        for n in range(12):
            (self.shop / f"more-{n:02}.txt").write_text("")
        self.assertIn("more-06.txt and 7 more.", self.copies.words(self.copies.make(self.shop, "fix-login")))
        made.unsaved, made.left = [], ["login.py"]
        said = self.copies.words(made)
        self.assertNotIn("Not saved in a commit", said)
        self.assertIn("The task's last session left uncommitted work here: login.py.", said)


class Launched(Case):
    """flowkit-spawn --copy, in the background: how `claude` was started, and where."""

    def setUp(self):
        super().setUp()
        stub = self.tmp / "bin" / "claude"
        text = stub.read_text().replace("import json, sys\n", "import json, os, sys\n", 1).replace(
            """                 "kind": "background"})""", """                 "kind": "background", "cwd": os.getcwd()})""", 1).replace(
            """"/calls", "a").write(json.dumps(args)""", """"/calls", "a").write(json.dumps([os.getcwd(), *args])""", 1)
        self.assertEqual(text.count("os.getcwd()"), 2)
        stub.write_text(text)
        commit(self.shop, "app.py", "one\n")
        self.prompt = self.tmp / "brief.md"
        self.prompt.write_text("Kind: implementation\n\nMend the sign-in.\n")
        self.copy, self.story = self.tmp / "shop-fix-login", self.tmp / ".claude" / "stories" / "fix-login.md"

    def launch(self, *more, story="fix-login", n=1, repo=None, **env):
        return self.spawn("--repo", str(repo or self.shop), "--story", story, "--name", f"{story}-{n}", *more, str(self.prompt), **env)

    def one(self):
        """The session `claude` was started for: (its folder, its settings, what its system prompt has at the end)."""
        (line,) = self.started()
        given = lambda flag: line[line.index(flag) + 1] if flag in line else ""
        return line[0], json.loads(given("--settings") or "{}"), given("--append-system-prompt")

    def coordinator(self, role="coordinator"):
        """The launch comes from a session of that role: this test's process is above it."""
        self.agents([{"name": "shop-coord", "sessionId": "c0", "pid": os.getpid(), "kind": "interactive", "cwd": str(self.shop)}])
        sessions = self.tmp / ".claude" / "flowkit" / "sessions.json"
        sessions.parent.mkdir(parents=True, exist_ok=True)
        sessions.write_text(json.dumps({"version": 1, "places": {}, "sessions": {
            "c0": {"backend": "background", "place": "c0", "pid": os.getpid(), "workspace": "shop", "role": role}}}))

    def test_a_task_starts_in_a_project_with_unsaved_changes_and_they_are_untouched(self):
        unsaved(self.shop)
        before = everything(self.shop)
        code, answer, err = self.launch()
        self.assertEqual((code, answer["refused"], self.started(), self.copy.exists()), (6, "dirty", [], False), "in the folder itself it is refused")
        code, answer, err = self.launch("--copy")
        self.assertEqual((code, answer["result"], answer["repo"]), (0, "started", str(self.copy)), err)
        folder, settings, told = self.one()
        self.assertEqual((folder, git(self.copy, "branch", "--show-current"), git(self.copy, "status", "--porcelain")),
                         (str(self.copy), "flowkit/fix-login", ""))
        self.assertEqual(settings["permissions"], {"deny": [f"Edit(/{self.shop}/**)"]}, "its file tools are kept out of the user's folder")
        self.assertIn(f"in a copy of the project: {self.copy}, ", told)
        self.assertIn("Not saved in a commit there, and so not in this copy: app.py, notes.txt, staged.py.", told)
        self.assertRegex(self.story.read_text(), rf"\n> launched fix-login-1 · [^\n]*\n> copy fix-login-1 · \d{{4}}-\d\d-\d\d \d\d:\d\d · {re.escape(str(self.copy))} · flowkit/fix-login\n$")
        self.assertEqual(everything(self.shop), before)

    def test_every_session_of_the_task_is_told_and_kept_out(self):
        """The next slice is started in the copy by the one before it, with no word of a copy."""
        self.conf.write_text("driver=background\ngit_push=off\n")
        self.launch("--copy")
        self.started()
        self.agents([])
        commit(self.copy, "login.py")
        code, answer, err = self.launch(n=2, repo=self.copy)
        self.assertEqual((code, answer["repo"]), (0, str(self.copy)), err)
        folder, settings, told = self.one()
        self.assertEqual((folder, settings["permissions"]["deny"]), (str(self.copy), [f"Edit(/{self.shop}/**)", "Bash(git push *)"]))
        self.assertIn("in a copy of the project", told)
        self.assertEqual(self.story.read_text().count("> copy "), 1, "the line is the copy's, not each session's")

    def test_what_a_session_that_died_left_in_the_copy_stops_no_follow_up(self):
        self.launch("--copy")
        self.started()
        (self.copy / "half.py").write_text("")
        code, answer, err = self.launch("--copy", n=2)
        self.assertEqual((code, answer["refused"]), (6, "dirty"), "a session is there: its work is not landed")
        self.agents([])
        code, answer, err = self.launch("--copy", n=2)
        self.assertEqual(code, 0, err)
        self.assertIn("The task's last session left uncommitted work here: half.py.", self.one()[2])

    def test_a_coordinator_on_flowkit_s_own_orders_gives_every_task_a_copy(self):
        unsaved(self.shop)
        self.coordinator()
        code, answer, err = self.launch()
        self.assertEqual((code, answer["repo"]), (0, str(self.copy)), err)
        self.started()
        self.coordinator()
        self.assertEqual(self.launch("--in-place", story="other")[:1], (6,), "the user wants it in the folder itself")
        begun = self.story.with_name("begun.md")
        begun.write_text(CLOSED.format("begun"))
        self.assertEqual(self.launch(story="begun")[1]["refused"], "dirty", "a story that was begun in the folder itself goes on there")
        begun.write_text(CLOSED.format("begun") + f"> copy begun-1 · 2026-12-28 10:00 · {self.tmp / 'shop-begun'} · flowkit/begun\n")
        self.assertEqual(self.launch(story="begun", n=2)[1]["repo"], str(self.tmp / "shop-begun"), "and one that had a copy gets it again")
        self.started()
        self.coordinator()
        for why, change in (("one with orders of the user's", lambda: (self.config / "coordinator.md").write_text("Mine.\n")),
                            ("named in handoff.conf", lambda: self.conf.write_text("driver=background\ncoord_orders=mine.md\n")),
                            ("a session that is none", lambda: self.coordinator(role=""))):
            change()
            self.assertEqual(self.launch(story="other")[1]["refused"], "dirty", why)
            (self.config / "coordinator.md").unlink(missing_ok=True)
            self.conf.write_text("driver=background\n")
        self.assertFalse((self.tmp / "shop-other").exists())
        self.coordinator()
        code, answer, err = self.spawn("--repo", str(self.shop), "--single", "--name", "look", str(self.prompt))
        self.assertEqual((code, answer["repo"]), (0, str(self.shop)), "a one-off looks at the folder as it is")

    def test_no_copy_can_be_made(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.coordinator()
        code, answer, err = self.launch(repo=plain)
        self.assertEqual((code, answer["refused"], self.started()), (1, "copy", []))
        self.assertEqual(answer["text"], f"no copy for the task: {plain} is in no git repository. In the folder itself it starts with "
                         "--in-place, once the user agrees to that")
        code, answer, err = self.spawn("--copy", "--single", "--repo", str(self.shop), "--name", "look", str(self.prompt))
        self.assertEqual((code, answer["refused"]), (2, "usage"))
        self.assertEqual(self.launch("--copy", "--in-place")[1]["refused"], "usage")

    def test_a_dry_run_and_a_launch_that_fails_leave_nothing(self):
        code, out, err = self.run_it(PLUGIN / "bin" / "flowkit-spawn", "--dry-run", "--copy", "--repo", str(self.shop), "--story", "fix-login",
                                     "--name", "fix-login-1", str(self.prompt))
        self.assertEqual((code, self.copy.exists(), self.story.exists()), (0, False, False), err)
        self.assertIn(f"repo:   {self.copy} (a copy of {self.shop}, on flowkit/fix-login)\n", out)
        stub = self.tmp / "bin" / "claude"
        stub.write_text(stub.read_text().replace('elif args[:1] == ["--bg"]:', 'elif args[:1] == ["--bg"]:\n    sys.exit("no room")', 1))
        code, answer, err = self.launch("--copy")
        self.assertEqual((code, answer["refused"]), (9, "start"), err)
        self.assertEqual((self.copy.exists(), git(self.shop, "branch", "--list", "flowkit/*")), (False, ""))

    def test_a_task_that_waits_for_its_turn_has_its_copy_and_starts_in_it(self):
        (self.config / "capacity.conf").write_text("slots = 1\n")
        self.assertEqual(self.launch("--copy", story="first")[0], 0)
        self.started()
        code, answer, err = self.launch("--copy")
        self.assertEqual((code, answer["result"], self.copy.exists()), (11, "queued", True), err)
        (entry,) = [json.loads(p.read_text()) for p in (self.tmp / ".claude" / "capacity" / "queue").glob("*.json")]
        self.assertEqual((entry["tree"], entry["argv"][:2], "--copy" in entry["argv"]), (str(self.copy), ["--repo", str(self.copy)], True))
        self.agents([])
        self.assertEqual(self.run_it(PLUGIN / "bin" / "flowkit-capacity", "drain")[0], 0)
        until = time.time() + 30
        while not self.calls.exists() and time.time() < until:
            time.sleep(0.2)
        folder, settings, told = self.one()
        self.assertEqual((folder, settings["permissions"]), (str(self.copy), {"deny": [f"Edit(/{self.shop}/**)"]}))
        self.assertIn("in a copy of the project", told)
        self.assertEqual(self.story.read_text().count("> copy "), 1)

    def test_the_next_task_s_start_takes_the_copy_of_a_finished_one(self):
        self.launch("--copy")
        self.started()
        self.agents([])
        commit(self.copy, "login.py")
        git(self.shop, "merge", "-q", "flowkit/fix-login")
        self.story.write_text(CLOSED.format("fix-login"))
        os.utime(self.copy / ".git", (time.time() - 3700,) * 2)
        code, answer, err = self.launch("--copy", story="next")
        self.assertEqual((code, self.copy.exists(), (self.tmp / "shop-next" / "login.py").exists()), (0, False, True), err)
        self.assertIn("copy of fix-login removed: the task is finished and its work is in the project\n", err)

    def test_a_program_starts_a_task_in_a_copy(self):
        unsaved(self.shop)
        code, answer, err = self.start("session", "shop", "--kind", "implementation", "--story", "fix-login", "--copy", str(self.prompt))
        self.assertEqual((code, answer["repo"]), (0, str(self.copy)), err)
        code, answer, err = self.start("session", "shop", "--kind", "implementation", "--single", "--copy", str(self.prompt))
        self.assertEqual((code, answer["refused"]), (2, "usage"))
