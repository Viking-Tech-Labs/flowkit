"""A copy of a project for one task: a git worktree on a branch of its own, so that the folder the user has open is never touched
and what is unsaved in it stops nothing. flowkit-spawn makes it at a story's launch (its --copy).

git alone keeps the record: a copy is a worktree on a branch `flowkit/<story>`, whose settings name the folder it was made for. It lies beside the project, never inside it as
Claude Code's own do (`.claude/worktrees`), where the project's test runner and dev server would read it too."""
import os
import re
import shlex
import subprocess
import time
import types

PREFIX = "flowkit/"  # of a copy's branch, before the story's slug
AT_REST = 3600  # seconds since the last start in a copy before sweep() may take it
MADE_FOR = "flowkit-project"  # the key of the branch's own settings in git that names the folder the copy was made for; gone with the branch
NAMED = 8  # the files words() names of a longer list, less the one that says how many more there are


class NoCopy(Exception):
    """No copy can be made; the text says why, for a person."""


class Copy(types.SimpleNamespace):
    """`folder`; `cwd`: the same, or the folder in it that the launch named inside the repository; `branch`; `project`: the folder
    the user has open; `main`: the repository's main worktree; `unsaved`: the project's files that hold what no commit does;
    `left`: the copy's own; `added`: this launch put it there; `made`: its branch too."""
    unsaved = left = ()
    added = made = False


def git(folder, *words):
    """(git's exit code, its output, its error)."""
    done = subprocess.run(["git", "-C", str(folder), *words], capture_output=True, text=True, errors="replace")
    return done.returncode, done.stdout.rstrip("\n"), done.stderr.strip()


def changed(folder):
    """The files of a worktree that hold what no commit does, None where git does not say. An untracked `.claude/` is no work, as
    flowkit-spawn reads it."""
    code, out, _ = git(folder, "status", "--porcelain", "-z")
    found, rows = [], iter(out.split("\0"))
    for row in rows:
        if "R" in row[:2] or "C" in row[:2]:
            next(rows, None)  # the name it had
        if row and not row.startswith("?? .claude/"):
            found.append(row[3:])
    return None if code else found


def worktrees(folder):
    """The repository's worktrees, the main one first: {"worktree": its path, "branch": its ref, …} of each."""
    blocks = git(folder, "worktree", "list", "--porcelain")[1].split("\n\n")
    return [dict(line.partition(" ")[::2] for line in block.split("\n") if line) for block in blocks if block.strip()]


def occupied(folder, rows):
    """Whether a session of Claude Code's list works in the folder."""
    at = os.path.realpath(folder)
    return any((os.path.realpath(row.get("cwd") or "/") + "/").startswith(at + "/") for row in rows)


def story_of(folder):
    """The story whose copy the folder lies in, "" where it lies in none."""
    code, out, _ = git(folder, "rev-parse", "--git-dir", "--git-common-dir", "--abbrev-ref", "HEAD")
    if code:
        return ""
    own, common, branch = out.split("\n")
    linked = os.path.realpath(os.path.join(folder, own)) != os.path.realpath(os.path.join(folder, common))
    return branch[len(PREFIX):] if linked and branch.startswith(PREFIX) else ""


def make(repo, story, sessions=lambda: (), dry=False):
    """The story's copy of the project at `repo`, made where it has none: at the commit the project is at. One that is there goes on
    as it is, but for one whose own work is all in the project by now: that is brought up to the project's commit, unless a
    session works in it (`sessions()`: Claude Code's list, None where it gave none). A dry run makes nothing. NoCopy where none
    can be made."""
    repo = os.path.realpath(repo)
    code, out, _ = git(repo, "rev-parse", "--show-toplevel", "--git-dir", "--git-common-dir", "--show-prefix")
    if code:
        raise NoCopy(f"{repo} is in no git repository")
    top, own, common, inside = (out.split("\n") + [""])[:4]
    trees, branch = worktrees(top), PREFIX + story
    linked = os.path.realpath(os.path.join(repo, own)) != os.path.realpath(os.path.join(repo, common))
    main = os.path.realpath(trees[0]["worktree"]) if linked else top
    there = next((os.path.realpath(tree["worktree"]) for tree in trees if tree.get("branch") == f"refs/heads/{branch}"), "")
    if there == main:
        raise NoCopy(f"{main} is on the task's own branch, {branch}: switch it to another one first")
    # a launch from inside the copy: the folder it was made for, which may be a worktree of the person's own, while that is there
    theirs = os.path.realpath(git(top, "config", "--get", f"branch.{branch}.{MADE_FOR}")[1] or main) if there == top else top
    project = theirs if theirs != there and theirs in (os.path.realpath(tree["worktree"]) for tree in trees) else main
    code, commit, _ = git(project, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if code:
        raise NoCopy(f"{project} has no commit yet")
    inside = inside.rstrip("/")
    if inside and git(project, "cat-file", "-e", f"{commit}:{inside}")[0]:
        raise NoCopy(f"{repo} is in no commit of {project}")
    folder = there or free(main, story)
    copy = Copy(folder=folder, cwd=os.path.join(folder, inside) if inside else folder, branch=branch, project=project, main=main,
                unsaved=changed(project) or [])
    if dry:
        return copy
    known = not git(project, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}")[0]
    if not os.path.isdir(folder):  # `there` too where it was deleted by hand: git holds the place until --force
        code, _, said = git(project, "worktree", "add", *(["--force"] if there else []),
                            *([folder, branch] if known else ["-b", branch, folder, commit]))
        if code and story_of(folder) != story:  # a hook of the project's that fails takes nothing from the copy
            if not known:
                git(project, "branch", "-d", branch)
            raise NoCopy(f"git made no copy of {project}: {(said or 'no word why').splitlines()[-1]}")
        copy.added, copy.made = True, not known
    os.utime(os.path.join(folder, ".git"))
    git(project, "config", f"branch.{branch}.{MADE_FOR}", project)
    if known:
        copy.left = changed(folder) or []
        if not copy.left and not git(folder, "merge-base", "--is-ancestor", "HEAD", commit)[0]:
            rows = sessions()
            if rows is not None and not occupied(folder, rows):
                git(folder, "merge", "--ff-only", "--quiet", commit)
    return copy


def free(main, story):
    """A folder for the story's copy that is not there yet, beside the project and named after both, the project once."""
    name = os.path.basename(main)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    name += "-" + (story[len(slug) + 1:] if slug and story.startswith(slug + "-") else story)
    first = folder = os.path.join(os.path.dirname(main), name)
    n = 2
    while os.path.lexists(folder):
        folder, n = f"{first}-{n}", n + 1
    return folder


def unmake(copy):
    """The copy of a launch that came to nothing taken back, where that launch made it and nothing was done in it."""
    if copy.made and not git(copy.project, "merge-base", "--is-ancestor", copy.branch, "HEAD")[0] \
            and not git(copy.project, "worktree", "remove", copy.folder)[0]:
        git(copy.project, "branch", "-d", copy.branch)


def over(text):
    """Whether a story's file ends the task: its last close says `Next: none`, and nothing was launched or queued since."""
    last = text[text.rfind("\nNext: ") + 1:]
    return last.startswith("Next: none") and not re.search(r"^> (?:launched|queued) ", last, re.M)


def sweep(repo, keep, stories, sessions):
    """The copies of finished tasks taken away, with their branches, and those stories: the task is closed (over), all its work is
    in the project's commit, nothing in the copy is uncommitted, nobody works in it and nobody started there within the hour.
    `keep`: the story that starts now; `stories`: the folder of the story files; `sessions()`: Claude Code's list, None where it
    gave none. git has the last word: it takes no worktree with changes and no branch that is not merged."""
    gone, refs = [], f"refs/heads/{PREFIX}"
    for tree in worktrees(repo)[1:]:
        folder, ref = tree["worktree"], tree.get("branch", "")
        story = ref[len(refs):] if ref.startswith(refs) else ""
        if not story or story == keep:
            continue
        try:
            if time.time() - os.path.getmtime(os.path.join(folder, ".git")) < AT_REST:
                continue
            with open(os.path.join(stories, f"{story}.md"), encoding="utf-8", errors="replace") as f:
                if not over(f.read()):
                    continue
        except OSError:
            continue
        if git(repo, "merge-base", "--is-ancestor", ref, "HEAD")[0] or changed(folder) != []:
            continue
        rows = sessions()
        if rows is not None and not occupied(folder, rows) and not git(repo, "worktree", "remove", folder)[0]:
            git(repo, "branch", "-d", PREFIX + story)
            gone.append(story)
    return gone


def closed_to(copy):
    """The folders the session's file tools are kept out of: the user's own."""
    return list(dict.fromkeys([copy.project, copy.main]))


def listed(files):
    """At most NAMED words for a list of files."""
    files = sorted(files)
    return ", ".join(files) if len(files) <= NAMED else ", ".join(files[:NAMED]) + f" and {len(files) - NAMED} more"


def words(copy):
    """What a session in a copy is told of it, at the end of its system prompt."""
    said = [f"This session works in a copy of the project: {copy.cwd}, in a git worktree on the branch `{copy.branch}`, made for this "
            f"task alone. The folder the user has open is {copy.project}: change nothing in it, neither its files nor its branches. Where "
            "your prompt names a path in it, take the same path in this copy."]
    if copy.unsaved:
        said.append(f"Not saved in a commit there, and so not in this copy: {listed(copy.unsaved)}. Where the task needs one of them, "
                    "say so and ask; never bring it over yourself.")
    if copy.left:
        said.append(f"The task's last session left uncommitted work here: {listed(copy.left)}. Look at it before you begin.")
    said.append("What git ignores is not here either (installed packages, `.env` files): install what the task needs, and ask before "
                "you copy a file that may hold a secret.")
    said.append(f"Commit your work on `{copy.branch}`, and merge it nowhere unless your prompt's `Chain end:` line says so. In your "
                "close the branch's line under DONE is for somebody who never saw this folder: it names the branch, this folder, "
                f"which they can open in their editor, and `git -C {shlex.quote(copy.project)} merge {copy.branch}`, which takes the "
                "work into theirs.")
    return "\n".join(said) + "\n"
