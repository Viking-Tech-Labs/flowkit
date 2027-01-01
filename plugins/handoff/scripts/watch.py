#!/usr/bin/env python3
"""flowkit-watch: a pipeline watched by a script, so no session waits for it.

  flowkit-watch add --story <slug> --mr <url> [--ready] [--until merged] [--left <text>]
  flowkit-watch add --story <slug> --ref <branch> [--sha <sha>] [--project <path>] [--name <n>]
  flowkit-watch add --story <slug> --check '<command>' --name <n> [--at 'YYYY-MM-DD HH:MM'] [--says '<words>']
      [--deadline 'YYYY-MM-DD[ HH:MM]']
      any of them: [--on-green-run '<command>'] [--on-green <prompt> [--repo <tree>] [--on-green-name <n>]]
  flowkit-watch list [--json]
  flowkit-watch drop <name>
  flowkit-watch poll [<name>]   one pass, as the poller makes every minute
  flowkit-watch requests        one pass over the requests no watch looks at (below), and what it knows of each
  flowkit-watch run             the poller: one per machine, gone when no watch is open
  flowkit-watch ensure          starts the poller when a watch is open and none runs
  flowkit-watch launch <name>   the detached wrapper of a launch the watch makes

`add` runs in the tree that was pushed and arms the sha of `@{u}`, not HEAD: a close commits its
docs after the push. It prints `watching <name> · …`; the name is unique per arm (`<repo dir>!<iid>`,
then `…#2`), so a section recorded for one arm never stands for the next. Kinds: `gitlab-mr` (the
MR's head pipeline, or the repo's `check = <command>` of capacity.conf), `gitlab-ref` (a branch's
pipeline at a sha) and `command` (exit 0 green, 1 red, 2 pending, anything else an error; its last
stdout line is the summary). `--mr` (or `--pr`) takes a GitHub pull request's URL too: `github-pr`
is the same watch asked through `gh` (the checks of the head as GitHub rolls them up), and a ref of
a github.com repository is a `github-ref`. A head that moved re-targets the arm; green, red and
every answer that ends a watch become a section in the story file through `handoff.py record`.

An MR's first red starts one fix slice (fix-brief.md, through `flowkit-spawn --from-watch`): in the
registered tree when it is free and still on the MR's branch, in a repository of one checkout
(`checkouts = 1` in capacity.conf) queued for that checkout, else in a detached worktree under
`.claude/worktrees/`, which goes with the arm. The arm stays `fixing` until the fix slice's close
arms the next name; a second red is reported. An MR whose target is the branch of another arm that
is red waits for it (`waiting-base`). On green `--on-green-run` runs a command in the tree and
`--on-green` starts a prompt (in --repo, as --on-green-name, default the prompt file's name). A
command with `--at` sleeps until that time (`waiting-at`: no ask, no keep-awake, no deadline). A
command waits seven days for its result, from its add or its `--at`, or until its `--deadline` (at
most 30 days after the add): the date is the arm's `deadline` either way (`deadline_default` when
none was given), and it is asked every tenth minute once its first six hours are over; an arm of
0.47.0 or older gets its date at its first poll (lasting). A merge or pull request's watch that
ends before the merge with something still to change (a second red, a pipeline cancelled, manual or
skipped, none in 15 minutes, no result in six hours, no merge in seven days, a fix slice that did
not start, a base that ended red) says so once and sleeps under its next name (`sleeping`, with its
flags and its on-green): asked every tenth minute, silent while the answer is the one it told,
awake at any other (doze), over after seven days of that. An end with a session behind it, the
--on-green prompt that did not start (start_owed), leaves the user one step, `Decide whether
<session> still starts: …`, that holds that start (`Starts: <session>`). No step holds a line that
starts a session or adds a watch. A watch added again takes over what the red or report of the same watch (its base, or its
on-green prompt) left the user: a section under that end's name, `(re-armed as <name>)`, says
`Next: watching <name>` (rearmed); so does a sleeping watch that wakes. An arm files its story
under a workspace when the story's file names none (filed): the one that lists its repository,
else that of the session that added it.

The poller also asks GitLab or GitHub, about every ten minutes, about each request that an open FOR
ME step of a story file writes out by URL or `flowkit-board after` set such a step to wait for, or a
hand-over of the last seven days names in its targets' sections, and no open watch looks at (decision 127): through
capacity.conf's `glab =` or `gh =`, else the CLI of the newest watch on that host, the one that last
answered there, the one on the PATH. It asks gitlab.com, github.com and the hosts capacity.conf's
`forge_hosts =` names, no other: a URL in a step's text sends no CLI to a host of its choosing. What
it hears, or why it could not ask, goes to flowkit/requests.json, which the board reads. With no
watch open it makes one such pass and ends; the tick starts it for one once that file is ten minutes
old.

State: ${CLAUDE_CONFIG_DIR:-~/.claude}/flowkit/watches/<name>.json (one arm), <name>.lock, and
poller.pid, whose mtime is the poller's heartbeat (poller.kinds: the kinds of arm that poller
asks); launched/<session>.log is the output of a launch
the watch made. Events go to capacity's log.jsonl as `watch`; capacity's status.json lists the open
arms (`watches`), rewritten whenever one opens, changes state or goes.
"""
import argparse
import contextlib
import fcntl
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
POLL = 60  # seconds between two asks of one arm
ASK = 30  # seconds one ask may take
STALE = 3 * 60  # a heartbeat older than this no longer says a poller runs
NO_PIPELINE = 15 * 60  # a head with no pipeline for this long is reported
ERRORS = 15  # asks failed in a row (about 15 minutes) before the watch is reported broken
SILENT = 6 * 3600  # a wait for a merge is broken only once such a row has also lasted this long
DEADLINE = 6 * 3600  # from an arm's last move into its pipeline or target phase
FURTHEST = 30 * 24 * 3600  # how far after its add a check's --deadline may lie
WAITS = 7 * 24 * 3600  # how long a check with no --deadline waits for its result, from its add or its --at
ASLEEP = 7 * 24 * 3600  # how long a request's watch that told its end sleeps with no change before it ends
UNMERGED = 7 * 24 * 3600  # the wait for a merge ends after this long, in wall time
BRISK = 30 * 60  # a wait for a merge is asked about every minute this long, then every 5th, every 10th after DEADLINE
TAKEOVER = 10 * 60  # a close claimed this long ago is finished by whoever polls next
STARTING = 60  # a launch wrapper that has not claimed its arm this long after its start is started again
BEAT = 30  # seconds between two beats of a wrapper's claim while flowkit-spawn runs (a load hold can take long)
GONE = 10 * 60  # a fix slice not listed, queued or closed this long after its launch is gone
RUN = 5 * 60  # seconds an --on-green-run command may take
CAPPED = {"max": "xhigh"}  # the effort of a launch nobody approved
SHELLS = {"zsh", "bash", "fish", "sh", "dash", "ksh", "tcsh", "csh"}  # a bare shell in a tree is nobody working
EXITS = {2: "bad arguments", 3: "no tmux to launch in", 4: "a session of that name runs", 5: "the pane is busy",
         6: "the tree has uncommitted changes", 7: "the launch driver is not available",
         8: "the folder is not trusted yet", 9: "`claude --bg` failed", 10: "claude exited twice at start-up"}
SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # a session name flowkit-spawn takes
RUNNING = {"created", "waiting_for_resource", "preparing", "pending", "running", "scheduled"}
SETTLED = {"mergeable", "ci_still_running", "ci_must_pass", "checking", "unchecked", "preparing", "approvals_syncing"}
MR_URL = re.compile(r"^https?://[^/\s]+/(.+?)/-/merge_requests/(\d+)")
PR_URL = re.compile(r"^https?://([^/\s]+)/([^/\s]+/[^/\s]+)/pull/(\d+)")
REMOTE = re.compile(r"^(?:https?://[^/]+/|(?:ssh://)?[^/@]+@[^:/]+[:/])(.+?)(?:\.git)?/?$")
HOST = re.compile(r"^(?:[a-z+]+://)?(?:[^/@]+@)?([^:/]+)")  # a remote URL's host
KINDS = ("gitlab-mr", "gitlab-ref", "command", "github-pr", "github-ref")  # a poller of 0.17.0 or older asks the first three
REQUESTS = ("gitlab-mr", "github-pr")  # a merge request or a pull request: what a red starts a fix slice for
NO_RIG_YET = "queued: green, no rig yet"  # a device test's line after a green, where no rig serves it (testq())
FAILED = {"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ERROR"}  # a GitHub check that a fix slice can answer
STOPPED = ("CANCELLED", "ACTION_REQUIRED", "STALE")  # one that only its user can
# one ask for a GitHub arm: a commit's checks as GitHub rolls them up and, for a pull request, its state
QUERY = """query($owner:String!,$name:String!,$oid:GitObjectID!%s){repository(owner:$owner,name:$name){%s
object(oid:$oid){...on Commit{statusCheckRollup{state contexts(first:100){nodes{__typename
...on CheckRun{name conclusion startedAt detailsUrl checkSuite{workflowRun{workflow{name}}}}
...on StatusContext{context state targetUrl createdAt}}}}}}}}"""
PULL = ("pullRequest(number:$number){state headRefOid baseRefName mergeable mergeStateStatus reviewDecision "
        "autoMergeRequest{enabledAt} mergeCommit{oid}}")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._!#@+-]*$")
SCRUB = ("CLAUDE_PID", "TMUX_PANE", "FLOWKIT_TARGET")  # with CLAUDE_CODE_*: what would pass the poller off as a session, and where another arm's ring went
SHOWN = ("state", "phase", "sha", "fix", "waits", "at", "says", "on_green", "deadline")  # what capacity's status.json says of an open arm, besides its name


def _capacity():
    spec = importlib.util.spec_from_file_location("flowkit_capacity", HERE / "capacity.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cap = _capacity()


class Broken(Exception):
    """An ask that got no answer: glab's auth, the network, a command that cannot run."""


class Unrunnable(Broken):
    """A check the shell cannot run (exit 126 or 127: not executable, not found): no wait mends it."""


class Stuck(Exception):
    """No tree for a slice the watch would start: a report, never a guess."""


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def now():
    """The clock; FLOWKIT_WATCH_NOW (epoch seconds) stands in for it in tests."""
    return float(os.environ.get("FLOWKIT_WATCH_NOW") or time.time())


def stamp(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def watches():
    return cap.claude_dir() / "flowkit" / "watches"


def pidfile():
    return watches() / "poller.pid"


def story_file(slug):
    return cap.claude_dir() / "stories" / f"{slug}.md"


def sh(argv, cwd, timeout=ASK, env=None, stdin=None):
    """Exit code (None when it did not run or did not answer in time), stdout, the last stderr line."""
    try:
        proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                              **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
    except subprocess.TimeoutExpired:
        return None, "", f"no answer in {timeout:g} s"
    except OSError as e:
        return None, "", str(e)
    err = proc.stderr.strip().splitlines()
    return proc.returncode, proc.stdout, err[-1] if err else ""


def scrubbed():
    return {k: v for k, v in os.environ.items() if k not in SCRUB and not k.startswith("CLAUDE_CODE_")}


# ---- the arms ----

@contextlib.contextmanager
def locked(name):
    """<name>.lock, held only to read, compare and write: never across an ask."""
    watches().mkdir(parents=True, exist_ok=True)
    fd = os.open(watches() / f"{name}.lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def read(name):
    try:
        arm = json.loads((watches() / f"{name}.json").read_text())
    except (OSError, ValueError):
        return None
    return arm if isinstance(arm, dict) and arm.get("name") == name else None


def arms():
    try:
        names = sorted(e.name[:-5] for e in os.scandir(watches()) if e.name.endswith(".json") and e.name[0] != ".")
    except OSError:
        return []
    return [arm for arm in map(read, names) if arm]


def commit(arm, **changes):
    """Compare-on-write: under the arm's lock the changes land only while the file still holds the
    revision this caller read, so of two pollers, or a poll and an add, one wins. The arm as
    written, or None."""
    with locked(arm["name"]):
        have = read(arm["name"])
        if have is None or have.get("rev") != arm.get("rev"):
            return None
        new = {**have, **changes, "rev": have["rev"] + 1}
        cap.write_json(watches() / f"{arm['name']}.json", new)
    if any(new.get(k) != have.get(k) for k in SHOWN):
        cap.write_watches(now())
    return new


def log(op, arm, t, **fields):
    cap.log("watch", t, op=op, name=arm["name"], story=arm["story"], **fields)


def note(arm, text, t):
    """An interim line in the story file: never a section, so it stands for no promise."""
    path = story_file(arm["story"])
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "" if path.exists() else f"# {arm['story']}\n"
    with path.open("a") as f:
        f.write(f"{head}> watch {arm['name']} · {text} · {stamp(t)}\n")


# ---- add, list, drop ----

def git(tree, *args):
    code, out, _ = sh(["git", "-C", str(tree), *args], None)
    return out.strip() if code == 0 else ""


def unique(base, story):
    """base, then base#2, base#3: a name an open arm, a section of the story or the log already
    carries is never given again."""
    used = {arm["name"] for arm in arms()}
    with contextlib.suppress(OSError):
        used.update(cap.HEADING.findall(story_file(story).read_text(errors="replace")))
    used.update(ev.get("name") for ev in cap.events() if ev["event"] == "watch")
    n = 1
    while (name := base if n == 1 else f"{base}#{n}") in used:
        n += 1
    return name


def where():
    """Where the watch was registered, in the word of the backend that has one for it (backend.py's
    target()): where its launches and its doorbell go. "" when none has."""
    spec = importlib.util.spec_from_file_location("flowkit_backend", HERE / "backend.py")
    backend = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(backend)
        for at in backend.BACKENDS.values():
            with contextlib.suppress(backend.Refused, OSError, subprocess.SubprocessError):
                word = at.target()
                if word:
                    return word
    except Exception:
        pass
    return ""


_BACKEND = []


def backend():
    """backend.py, loaded once: the workspaces and the sessions file as a launch reads them."""
    if not _BACKEND:
        spec = importlib.util.spec_from_file_location("flowkit_backend", HERE / "backend.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _BACKEND.append(module)
    return _BACKEND[0]


def session_workspace(sid):
    """The workspace flowkit's sessions file names for a session, "" for none."""
    if not sid:
        return ""
    entry = backend().kept()["sessions"].get(sid)
    return str(entry.get("workspace") or "") if isinstance(entry, dict) else ""


def filing(arm):
    """The workspace a watch files its story under (decision 203), "" for none: none while the story's file names a
    listed one, which it keeps; else the one workspace that lists the watch's repository (its main checkout, so a
    worktree beside it counts, and none when two list it); else that of the session that added the watch, as at the
    add, or for an arm of before as the sessions file names it now."""
    b = backend()
    known = b.workspaces()
    if b.story_workspace(arm["story"], known):
        return ""
    by = arm.get("by") or {}
    name = b.folder_workspace(arm.get("repo") or arm["tree"], known) or by.get("workspace") or session_workspace(by.get("session"))
    return name if name in known and name != b.DEFAULT else ""


def file_story(arm, name, t):
    """The line a launch writes, `> workspace <arm> · <time> · <name>`, appended to the arm's story file: the name,
    or "" for a file that cannot be written, which stops no watch (logged as `error`)."""
    path = story_file(arm["story"])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            text = path.read_bytes()
        except FileNotFoundError:
            text = b""
        with path.open("a") as f:
            f.write(("\n" if text and not text.endswith(b"\n") else "" if text else f"# {arm['story']}\n")
                    + f"> workspace {arm['name']} · {stamp(t)} · {name}\n")
    except OSError as e:
        log("error", arm, t, error=f"its story's file took no workspace line ({name}): {e}")
        return ""
    return name


def filed(arm, t):
    """An arm `add` filed (its `filed`: the workspace it filed its story under, "" for none) as it is; one of an
    older version files its story now, at its first poll by this one."""
    if arm.get("filed") is not None:
        return arm
    name = filing(arm)
    return commit(arm, filed=name and file_story(arm, name, t)) or arm


def reach(arm):
    """How the arm's doorbell and its launches reach where it was registered: (the environment of
    a ring, flowkit-spawn's options). An arm of before 0.15.1 names a tmux server and session."""
    old = arm.get("tmux") or {}
    if arm.get("where"):
        return {"FLOWKIT_TARGET": arm["where"]}, ["--target", arm["where"]]
    if old.get("socket"):
        return {"FLOWKIT_TMUX_SOCKET": old["socket"]}, ["--tmux-socket", old["socket"],
                                                        *(["--tmux-session", old["session"]] if old.get("session") else [])]
    return {}, []


def tmux_target():
    """The same for a poller of 0.15.0 or older that still runs when the watch is added: it reads
    the tmux server and session from the arm. Goes with the first minor after 2026-12-11."""
    sock = os.environ.get("FLOWKIT_TMUX_SOCKET") or os.path.basename(os.environ.get("TMUX", "").split(",")[0])
    if not sock:
        return {"socket": "", "session": ""}
    pane = ["-t", os.environ["TMUX_PANE"]] if os.environ.get("TMUX_PANE") else []
    code, out, _ = sh(["tmux", "-L", sock, "display-message", "-p", *pane, "#{session_name}"], None, timeout=5)
    return {"socket": sock, "session": out.strip() if code == 0 else ""}


def header_of(path):
    """A prompt header's Model, Effort and Needs: the lines before its first blank one."""
    try:
        head = Path(path).read_text(errors="replace").split("\n\n", 1)[0]
    except (OSError, TypeError):
        return {"model": "", "effort": "", "needs": []}
    found = {key: m.group(1) if (m := re.search(rf"(?:^|\s{{2,}}){key.capitalize()}:\s*(\S+)", head, re.M)) else ""
             for key in ("model", "effort")}
    return {**found, "needs": sorted(cap.prompt_header(path)[0])}


def prompt_of(session):
    """The prompt a session was started with, in flowkit-spawn's store: <name>.md, else its newest
    stamped copy; None for a session started by hand."""
    store = cap.claude_dir() / "spawned"
    if not session:
        return None
    if (store / f"{session}.md").is_file():
        return store / f"{session}.md"
    copies = sorted(p for p in store.glob("*.md") if re.fullmatch(rf"{re.escape(session)}-\d{{8}}-\d{{6}}\.md", p.name))
    return copies[-1] if copies else None


def github(arm):
    """Whether an arm asks GitHub, through gh; the other merge requests and refs ask GitLab, through glab."""
    return arm["kind"].startswith("github")


def named(name, base):
    """Whether name is one of base's arms: base, base#2, …"""
    return name == base or str(name).startswith(f"{base}#") and str(name)[len(base) + 1:].isdigit()


def kept(before, args):
    """What an arm keeps of the one before it (the red arm a fix slice answers, or itself armed
    again) when the call does not say: --ready or --until merged, what to do on green, the
    event in plain words and the deadline it was given (its seven days with none given count anew,
    from this add). A fix slice's close registers the bare MR."""
    given = before.get("deadline") is not None and not before.get("deadline_default")
    return {**({"ready": before["ready"], "until": before["until"]} if not args.ready and args.until == "green" else {}),
            **({"on_green": before["on_green"]} if not args.on_green and not args.on_green_run else {}),
            **({"says": before.get("says") or ""} if not args.says else {}),
            **({"deadline": before["deadline"], "deadline_default": False} if given and not args.deadline else {})}


def keep_prompt(on, t):
    """An on-green whose prompt lies outside flowkit-spawn's store, with a stamped copy of it there in
    its place, as flowkit-spawn makes one at a launch (`<name>-<date>-<time>.md`, which `handoff.py
    refresh` prunes after 30 days): a check with no --deadline waits seven days, and a temporary folder
    may be gone by then. As it is when the copy cannot be made."""
    store = cap.claude_dir() / "spawned"
    if not on["prompt"] or Path(on["prompt"]).resolve().parent == store.resolve():
        return on
    copy = store / f"{on['name']}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(t))}.md"
    try:
        store.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(on["prompt"], copy)
    except OSError:
        return on
    return {**on, "prompt": str(copy)}


def add(args):
    t = now()
    story = re.sub(r"[^a-z0-9]+", "-", args.story.lower()).lstrip("-")[:32].rstrip("-")  # as `handoff.py record`
    if not story:
        fail(f"--story needs a slug: {args.story!r}")
    if args.ready and args.until == "merged":
        fail("--ready ends a watch at green; with --until merged the MR is out of Draft at the push")
    if (args.at or args.says) and not args.check:
        fail("--at and --says are a --check watch's: it sleeps until --at, then asks its command")
    if args.deadline and not args.check:
        fail("--deadline is a --check watch's: a merge request's wait for its merge runs seven days already")
    at, says, deadline = None, " ".join((args.says or "").split()), None
    if args.at:
        try:
            at = time.mktime(time.strptime(args.at, "%Y-%m-%d %H:%M"))
        except (ValueError, OverflowError):
            fail(f"--at takes a local time, YYYY-MM-DD HH:MM: {args.at!r}")
    if args.deadline:
        try:  # a date alone is the end of that day
            deadline = time.mktime(time.strptime(args.deadline if " " in args.deadline.strip() else f"{args.deadline} 23:59",
                                                 "%Y-%m-%d %H:%M"))
        except (ValueError, OverflowError):
            fail(f"--deadline takes a local date, YYYY-MM-DD, or a time, YYYY-MM-DD HH:MM: {args.deadline!r}")
        if deadline <= max(t, at or t):
            fail(f"--deadline is the time a check waits until: {stamp(deadline)} is not after "
                 + (f"its --at, {stamp(at)}" if at and at > t else "now"))
        if deadline > t + FURTHEST:
            fail(f"--deadline is at most 30 days ahead, {stamp(t + FURTHEST)}: {stamp(deadline)}")
    lasts = max(t, at or t) + WAITS if args.check and deadline is None else None  # a check's seven days, with none given
    if re.search(r"[\x00-\x1f\x7f]", says):
        fail("--says takes plain words on one line")
    tree = cap.toplevel(args.tree or os.getcwd())
    repo = cap.main_checkout(tree)
    repo_dir = re.sub(r"[^A-Za-z0-9._+-]", "-", os.path.basename(repo))
    branch = git(tree, "rev-parse", "--abbrev-ref", "HEAD")
    upstream = git(tree, "rev-parse", "@{u}")
    check = old = None
    if args.mr:
        m, pr = MR_URL.match(args.mr), PR_URL.match(args.mr)
        if m:
            target = {"kind": "gitlab-mr", "project": m.group(1), "iid": int(m.group(2)), "url": m.group(0)}
        elif pr:
            target = {"kind": "github-pr", "project": pr.group(2), "iid": int(pr.group(3)), "url": pr.group(0), "host": pr.group(1)}
        else:
            fail("--mr takes a merge request's URL (…/-/merge_requests/<iid>) or a pull request's (…/pull/<number>), "
                 f"not {args.mr!r}")
        base = args.name or f"{repo_dir}!{target['iid']}"
        old = next((a for a in arms() if a["state"] == "fixing" and a["story"] == story and a["base"] == base
                    and all(a.get(k) == v for k, v in target.items())), None)
        if old and branch != old["branch"]:
            # the fix slice's tree is a detached worktree, or the one checkout switched back: what
            # it pushed is origin/<the MR's branch>
            branch = old["branch"]
            upstream = git(tree, "rev-parse", f"refs/remotes/origin/{branch}")
        if not upstream:
            fail(f"nothing to watch: the branch in {tree} has no upstream (a watch arms the sha of @{{u}})")
        sha = upstream
        check = (cap.repo_section(cap.load_config(), tree) or {}).get("check")
    elif args.ref:
        origin = git(tree, "remote", "get-url", "origin")
        remote, host = REMOTE.match(origin), HOST.match(origin)
        project = args.project or (remote.group(1) if remote else "")
        sha = args.sha or git(tree, "rev-parse", f"refs/remotes/origin/{args.ref}")
        if not project or not sha:
            fail(f"--ref needs a project and a sha: {tree} has no origin/{args.ref} to take them from "
                 "(--project, --sha)")
        target = {"kind": "github-ref" if host and host.group(1) == "github.com" else "gitlab-ref", "project": project,
                  "ref": args.ref}
        base = args.name or f"{repo_dir}@{args.ref}"
    else:
        if not args.name:
            fail("--check needs --name: what the watch is called in the story file")
        target, base, sha = {"kind": "command", "command": args.check}, args.name, upstream
    if not NAME.match(base):
        fail(f"a watch's name is letters, digits and . _ ! # @ + -: {base!r}")
    tool = "" if target["kind"] == "command" else "gh" if github(target) else "glab"
    found = shutil.which(tool) if tool else None
    if tool and not found:
        fail(f"{tool} is not on the PATH: a {'GitHub' if tool == 'gh' else 'GitLab'} watch asks through it")
    on_green = {"run": args.on_green_run or "", "prompt": "", "repo": "", "name": ""}
    if args.on_green:
        prompt = os.path.abspath(args.on_green)
        if not os.path.isfile(prompt) or not os.path.getsize(prompt):
            fail(f"--on-green takes a prompt file: {args.on_green!r} is missing or empty")
        if args.repo and not os.path.isdir(args.repo):
            fail(f"--repo is where the --on-green prompt starts: {args.repo!r} is no directory")
        on_green.update(prompt=prompt, repo=cap.toplevel(args.repo or tree), name=args.on_green_name or Path(prompt).stem)
        if not SESSION.match(on_green["name"]):
            fail(f"a session's name is letters, digits and . _ -: {on_green['name']!r} (--on-green-name)")
    elif args.repo or args.on_green_name:
        fail("--repo and --on-green-name say where and under which name the --on-green prompt starts")
    store = cap.claude_dir() / "spawned"

    def stored(on, until):
        """The prompt a timed watch, or one with a deadline, starts, given now or kept of its earlier add."""
        if (at is not None or until is not None) and on["prompt"] and Path(on["prompt"]).resolve().parent != store.resolve():
            fail(f"{'--at waits for its time' if at is not None else '--deadline waits'}, maybe for days: its --on-green prompt "
                 f"is one the store keeps until then, {store} (`handoff.py save-prompt <name>` saves it there), not {on['prompt']}")
    stored(on_green, deadline)
    if lasts is not None:
        on_green = keep_prompt(on_green, t)
    me = {"sessionId": args.session, "name": ""} if args.session else cap.self_session(None)
    fresh = {**target, "base": base, "story": story, "sha": sha, "tree": tree, "repo": repo, "check": check,
             "branch": branch, "target": "",
             "glab": os.path.abspath(found) if tool == "glab" else "", **({"gh": os.path.abspath(found)} if tool == "gh" else {}),
             "until": args.until, "ready": args.ready,
             "by": {"session": me["sessionId"], "name": me["name"], "left": args.left or "",
                    "workspace": session_workspace(me["sessionId"])}, "where": where(), "tmux": tmux_target(),
             **header_of(prompt_of(me["name"])), "on_green": on_green, "worktree": "", "at": at, "says": says,
             "deadline": lasts if deadline is None else deadline, "deadline_default": lasts is not None,
             "woke": t if at is not None and at <= t else None,
             "state": "waiting-at" if at is not None and at > t else "pending", "phase": "pipeline", "armed": t, "targeted": t,
             "polled": None, "answer": "", "asleep": None,
             "errors": 0, "seen": None, "blocked": None, "noted": [], "retargets": 0, "did": []}
    fresh["filed"] = filing(fresh)
    if old:  # the auto-merge it saw on stays seen: the fix slice's push cancels it (merging())
        fresh.update(kept(old, args), worktree=old["fix"].get("worktree") or "", automerge=old.get("automerge"))
    arm = None
    for _ in range(5):  # an arm of this target still pending, or asleep, is armed again in place, under its own name
        same = next((a for a in arms() if a["state"] in ("pending", "waiting-at", "sleeping") and a["story"] == story
                     and a["base"] == base and all(a.get(k) == v for k, v in target.items())), None)
        keeps = kept(same, args) if same else {}
        if same:
            stored(keeps.get("on_green") or on_green, keeps.get("deadline", deadline))
            if at is not None and keeps.get("deadline") is not None and keeps["deadline"] <= at:
                fail(f"{base} waits until {stamp(keeps['deadline'])}, its --deadline, which is not after this --at, {stamp(at)}: "
                     "give --deadline anew, or drop the watch first")
            if lasts is not None and "on_green" in keeps and "deadline" not in keeps:
                keeps["on_green"] = keep_prompt(keeps["on_green"], t)
        if not same or (arm := commit(same, **{**fresh, **keeps, "worktree": same["worktree"] or fresh["worktree"]})):
            break
    if arm:
        log("arm", arm, t, sha=sha)
    while not arm:
        name = unique(base, story)
        with locked(name):
            if read(name) is None:
                arm = {"name": name, **fresh, "added": t, "rev": 1}
                cap.write_json(watches() / f"{name}.json", arm)
        if arm:
            log("add", arm, t, kind=arm["kind"], sha=sha, tree=tree, until=arm["until"])
            cap.write_watches(t)
    if old and old["name"] != arm["name"]:  # the fix slice's close: the red arm it answers is over
        retire(old, t, f"armed again as {arm['name']}", "armed")
    if fresh["filed"] and not file_story(arm, fresh["filed"], t):
        fresh["filed"] = ""
        arm = commit(arm, filed="") or arm
    over = rearmed(arm, t)
    took = pipeline_minutes(repo) if queued_tests(arm) else None
    testq(arm, t, "building", t + took * 60 if took else None)
    print(" · ".join(filter(None, [f"watching {arm['name']}", sha and f"sha {sha[:7]}", f"until {arm['until']}",
                                   arm["state"] == "waiting-at" and f"asks from {stamp(arm['at'])}",
                                   arm.get("deadline") and f"deadline {stamp(arm['deadline'])}",
                                   fresh["filed"] and f"workspace {fresh['filed']}"])))
    if over:
        print(over)
    ensure()


def listing(as_json):
    found = arms()
    if as_json:
        print(json.dumps(found, indent=2))
        return
    for a in found:
        more = f"{a['fix']['name']} {a['fix']['state']}" if a["state"] == "fixing" else \
            a["waits"]["base"] if a["state"] == "waiting-base" else f"from {stamp(a['at'])}" if a["state"] == "waiting-at" else \
            f"since {stamp(a['asleep']['since'])}: {a['asleep']['what']}" if a["state"] == "sleeping" else \
            "" if a["phase"] == "pipeline" else a["phase"]
        print(" · ".join(filter(None, [
            a["name"], a["story"], a["state"] + (f" ({more})" if more else ""),
            a["sha"] and f"sha {a['sha'][:7]}", f"armed {clock(a['armed'])}",
            a.get("deadline") and f"deadline {stamp(a['deadline'])}",
            a["polled"] and f"{clock(a['polled'])} {a['answer']}"])))
    if not found:
        print("no watch is open")


def discarded(arm):
    """The start that leaves with a watch dropped now, "" for none and for one that was made. A fixing arm's section is its
    red's, written already: nothing more is said of it."""
    on = arm["on_green"]
    return on["name"] if on["prompt"] and arm["state"] != "fixing" and "prompt" not in arm["did"] else ""


def let_go(arm, t):
    """A watch that ends because flowkit is taken out (setup_call.py): dropped by the user's hand, and quietly. Nobody is rung,
    since a ring takes a stopped reporter up again, nothing that waits is launched, and the fix slice's worktree stays: it is
    detached, so its commits may be on no branch. The end another process left half done becomes this one. False when the arm
    changed first."""
    tree = "worktree" not in arm["did"] and arm["worktree"]
    return close(arm, "dropped", "dropped", t, dropper="you", discards=discarded(arm), quiet=True,
                 **({"did": arm["did"] + ["worktree"], "kept": f"worktree {tree} kept"} if tree else {}))


def drop(name, t):
    """A watch ended by hand. Its on-green start leaves with it, by the same hand: a `> discarded`
    line under the section (`Next: none`) says so, as `flowkit-start discard` writes one (`by you`
    outside a session, else the session's name), and a waiting record of the start goes."""
    me = cap.self_session(None)
    who = (me["name"] or "a session") if me["sessionId"] or os.environ.get("CLAUDECODE") else "you"
    for _ in range(5):
        arm = read(name)
        if arm is None:
            fail(f"no watch named {name!r} (flowkit-watch list)")
        if arm["state"] == "closing":
            fail(f"{name} is closing: its section is being recorded")
        discards = discarded(arm)
        if close(arm, "dropped", "dropped", t, dropper=who, discards=discards):
            print(f"dropped {name}")
            if discards:
                print(f"discarded {discards}")
            return
    fail(f"{name} kept changing; try again")


def rearmed(arm, t, over=False):
    """What a watch added again takes over: the newest watch's section of its story whose name is one
    of the base's arms, or whose start (`Next: pending`, with its `Prompt:` line) is this arm's
    on-green prompt. When no later watch's section of its name stands after it, it ended red or in a
    report (the log's `done`), and it left the user a start or a FOR ME step, any start being the one
    this arm makes on green and, of a merge or pull request, before its merge, any flag its step's
    `to watch it again` line names (a step of 0.47.0 or older) being this arm's too, a section under
    that end's name, `(re-armed as <this arm>)`, says `Next: watching <this arm>`: the board and handoff then read no start as left (pendingOf, left_pending)
    and none of that end's steps (listing, story_steps), and record ends the start's waiting entry. A
    line that says what was taken over, or None. A watch that wakes from its sleep (doze) takes over
    the same way what the end before it left; so does one that ends asleep (`over`), whose own section
    follows and asks for the same."""
    try:
        data = story_file(arm["story"]).read_bytes()
    except OSError:
        return None
    hand = cap.handoff()
    story = hand.story_read(data)
    blocks, lines = [], None  # each section's own lines, as story_read reads it: from its heading to the next
    for line in data.decode("utf-8", errors="replace").split("\n"):
        head = story_head(line)
        if head and not head.group(1).endswith(" — findings"):
            lines = []
            blocks.append(lines)
        elif line.startswith("## "):
            lines = None
        elif lines is not None:
            lines.append(line)
    sections = story["sections"] if story else []
    if len(blocks) != len(sections):
        return None
    on, found = arm["on_green"], None
    for section, block in zip(sections, blocks):
        said = next((m for line in block if (m := hand.LAUNCH_LINE.match(line))), None)  # its Prompt: line
        prompt = said and os.path.realpath(os.path.expanduser(said.group(1).strip().strip("'\"")))
        same = bool(on["prompt"]) and prompt == os.path.realpath(on["prompt"])
        if section["watch"] and not section["final"] and (named(section["name"], arm["base"]) or same):
            found = section, block, same
        elif found and section["watch"] and section["name"] == found[0]["name"]:
            found = None  # taken over already
    if not found:
        return None
    section, block, same = found
    ends = [ev.get("end") for ev in cap.events()
            if ev["event"] == "watch" and ev.get("op") == "done" and ev.get("name") == section["name"] and ev.get("story") == arm["story"]]
    pending = section["next"][1] if section["next"][0] == "pending" else []
    if ends[-1:] not in (["red"], ["report"]) or not (pending or section["forMe"]) \
            or pending and not (on["prompt"] and (on["name"] in pending or same)):
        return None
    what = re.sub(r"\s+\d{2}:\d{2}\s*$", "", block[0][len("Watch: "):].split(" · ")[0]).strip()
    asked = next((m.group(1) for text in section["forMe"] if (m := AGAIN.search(text))), None)
    if what.startswith("merged;") or asked and not flags(asked) <= flags_of(arm):
        return None  # a request's end after its merge, or one whose step names flags this arm lacks: the step stays
    starts = f" and starts {on['name']} on green" if on["prompt"] else ""
    left = f"what {section['name']} left you at {section['at'][11:]} ({what})"
    record(arm, "\n".join([
        f"## {section['name']} (re-armed as {arm['name']}) · {stamp(t)}",
        " · ".join(filter(None, [f"Watch: re-armed as {arm['name']} {clock(t)}", arm["sha"] and f"sha {arm['sha'][:7]}"])),
        f"Next: watching {arm['name']}",
        f"DONE - {arm['name']} ends with no change, and its own section takes the place of {left}" if over else
        f"DONE - {arm['name']} watches again{starts}: {left} is the watch's again", "FOR ME - nothing new", "OPEN - nothing",
        left_line(arm)]))
    for name in pending:
        unwait({"discards": name, "story": arm["story"]})
    gone = " and ".join(filter(None, [pending and f"the start of {', '.join(pending)}", section["forMe"] and "its FOR ME steps"]))
    return (f"took over {left}: {gone} "
            f"{'are' if section['forMe'] else 'is'} the watch's again")


# ---- the asks ----

def answer(kind, text, **more):
    """pending, green, red, report (an end that needs the user; `gone` when its request is closed or
    locked, which no watch sleeps on), blocked (a merge that needs the user, while the watch goes
    on), retarget or merged."""
    return {"is": kind, "text": text, **more}


def heard(arm, found):
    """What an answer says, as a sleeping arm keeps it to tell a change by: its kind, its words, the
    head it is of and its pipeline, or for a pull request's red the ids of its failed checks, which a
    rerun at the same head changes. No words of a wait (`running`, `waiting for approval`: a forge that
    looks at a merge anew words it anew, and nothing happened) nor of a repository's own check, which
    may count or tell the time."""
    words = "" if found["is"] == "pending" or arm["check"] else found["text"]
    return [found["is"], words, found.get("sha") or arm["sha"],
            found.get("pipeline") or sorted(str(job.get("id") or job.get("url") or "") for job in found.get("jobs") or [])]


def unchanged(arm, found):
    """Whether a sleeping arm's answer is the one it told (heard). So is a pull request's red whose
    failed checks are those it told and more: GitHub says red at the first that fails, and the others
    of the same run end after it."""
    says, told = heard(arm, found), arm["asleep"]["said"]
    return says == told or says[0] == "red" and says[:3] == told[:3] and isinstance(says[3], list) \
        and isinstance(told[3], list) and set(told[3]) <= set(says[3])


def heard_red(arm):
    """heard() of the red an arm keeps while its fix slice or its base is waited for."""
    return heard(arm, {"is": "red", "text": arm["red"]["what"], "pipeline": arm["red"].get("pipeline"), "jobs": arm["red"].get("jobs")})


def asked_in(arm):
    """Where an arm's asks run: its tree; once that is gone (a worktree removed while the merge was
    waited for) its repository, else home."""
    return next((d for d in (arm["tree"], arm["repo"]) if os.path.isdir(d)), str(Path.home()))


def glab_api(arm, path):
    code, out, err = sh([arm["glab"], "api", path], asked_in(arm))
    if code != 0:
        raise Broken(err or (out.strip().splitlines() or [f"glab exited {code}"])[-1])
    try:
        return json.loads(out)
    except ValueError:
        raise Broken("glab api: the answer is not JSON") from None


def verdict(status, what, link):
    if status == "success":
        return answer("green", f"{what} green", link=link)
    if status == "failed":
        return answer("red", f"{what} red", link=link)
    if status in ("canceled", "skipped", "manual"):
        return answer("report", f"{what} {status}", link=link)
    return answer("pending", str(status))


def pipeline_of(arm, ref, sha, t, merged=False):
    """A ref's newest pipeline at a sha; after the merge (`merged`) as merged_target() judges it."""
    rows = glab_api(arm, f"projects/{quote(arm['project'], safe='')}/pipelines?ref={quote(ref, safe='')}&sha={sha}")
    if not isinstance(rows, list):
        raise Broken("glab api: not a list of pipelines")
    if not rows:
        if t - arm["targeted"] > NO_PIPELINE:
            return answer("report", f"no pipeline for {sha[:7]} on {ref} after 15 min")
        return answer("pending", "no pipeline yet")
    if merged:
        return merged_target(arm, ref, rows[0])
    return verdict(rows[0].get("status"), f"{ref} pipeline", rows[0].get("web_url") or "")


def merged_target(arm, ref, row):
    """The target branch's pipeline at the merge commit. One that ends `manual` with only manual
    jobs left open (a publish, a release) is green when none of its jobs or trigger jobs failed or
    was cancelled with `allow_failure` false, red otherwise, and a report while jobs still wait
    behind a manual one; before the merge a manual job is a real gate and stays a report. One
    `canceled` while the branch's newest pipeline of the same source is another, at a commit that
    holds the merge (a later push superseded it), is judged by that newest one; a lookup that fails
    leaves it the report it was."""
    project = quote(arm["project"], safe="")
    later = ""
    if row.get("status") == "canceled":
        try:
            rows = glab_api(arm, f"projects/{project}/pipelines?ref={quote(ref, safe='')}"
                                 f"&source={row.get('source') or 'push'}&per_page=1")
            newest = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
            if newest.get("id") not in (None, row.get("id")) and isinstance(newest.get("sha"), str) and newest["sha"]:
                base = glab_api(arm, f"projects/{project}/repository/merge_base?refs[]={arm['merged_sha']}&refs[]={newest['sha']}")
                if isinstance(base, dict) and base.get("id") == arm["merged_sha"]:
                    row, later = newest, f" (a later pipeline, at {newest['sha'][:7]})"
        except Broken:
            pass
    what, link = f"{ref} pipeline", row.get("web_url") or ""
    if row.get("status") != "manual":
        found = verdict(row.get("status"), what, link)
        return {**found, "text": found["text"] + later} if found["is"] != "pending" else found
    jobs = []
    for kind in ("jobs", "bridges"):
        some = glab_api(arm, f"projects/{project}/pipelines/{row.get('id')}/{kind}"
                             "?scope[]=failed&scope[]=canceled&scope[]=created&per_page=100")
        if not isinstance(some, list):
            raise Broken(f"glab api: not a list of {kind}")
        jobs += [job for job in some if isinstance(job, dict)]
    if any(job.get("status") in ("failed", "canceled") and not job.get("allow_failure") for job in jobs):
        return answer("red", f"{what} manual, with a failed job{later}", link=link)
    if any(job.get("status") == "created" for job in jobs):
        return answer("report", f"{what} manual, jobs wait behind a manual one{later}", link=link)
    return answer("green", f"{what} green, manual jobs left{later}", link=link)


def command(arm, cmd):
    code, out, err = sh(["sh", "-c", cmd], asked_in(arm), env=told(arm))
    last = (out.strip().splitlines() or [""])[-1]
    if code == 0:
        return answer("green", f"check green: {last}" if last else "check green")
    if code == 1:
        return answer("red", f"check red: {last}" if last else "check red")
    if code == 2:
        return answer("pending", last or err or "pending")  # a command's usage error exits 2, too: `list` then shows it
    raise (Unrunnable if code in (126, 127) else Broken)(err or last or f"the check exited {code}")


def blocked(arm, why, more):
    """A merge that will not come as things are: the user is told once per reason and head, at the
    second poll in a row that sees it (the moment between green and the merge looks the same)."""
    said = [why, arm["sha"]] in (arm.get("reported") or [])
    return answer("blocked" if arm["blocked"] == why and not said else "pending", why, blocked=why, **more)


def merging(arm, mr, more):
    """A green MR that waits for its merge (--until merged): an approval keeps the watch polling
    with a line, a conflict is the user's to lift (blocked). GitLab does not say whether an
    auto-merge was cancelled or never set: one the watch never saw on waits for somebody's merge
    with a line, as a pull request's does; one it saw on (`automerge`, the head it was on at) and
    finds off is the user's, cancelled by a push when the head moved since."""
    status = mr.get("detailed_merge_status") or ""
    if mr.get("has_conflicts") or status in ("conflict", "need_rebase"):
        return blocked(arm, "merge blocked: conflict", more)
    if mr.get("merge_when_pipeline_succeeds") is False and arm.get("automerge"):
        return blocked(arm, "auto-merge cancelled by a push" if arm["automerge"] != arm["sha"] else "auto-merge is off", more)
    if mr.get("merge_when_pipeline_succeeds") is False:
        return answer("pending", "waiting for the merge: auto-merge is off", note="waiting for the merge: auto-merge is off", **more)
    text = "" if status in SETTLED or not status else \
        "waiting for approval" if status == "not_approved" else f"waiting for the merge: {status.replace('_', ' ')}"
    return answer("pending", text or "waiting for the merge", note=text, **more)


def merge_request(arm, t):
    mr = glab_api(arm, f"projects/{quote(arm['project'], safe='')}/merge_requests/{arm['iid']}")
    if not isinstance(mr, dict) or not mr.get("state"):
        raise Broken("glab api: not a merge request")
    more = {"target": mr.get("target_branch") or ""}
    if mr["state"] == "opened" and mr.get("merge_when_pipeline_succeeds") is True:  # seen on, at this head (merging())
        more["automerge"] = mr.get("sha") or arm["sha"]
    if mr["state"] == "merged":
        return answer("merged", "MR merged", head=mr.get("sha") or arm["sha"], **more,
                      merged_sha=mr.get("merge_commit_sha") or mr.get("squash_commit_sha") or mr.get("sha") or arm["sha"])
    if mr["state"] == "locked":  # GitLab is merging it
        return answer("pending", "merging", **more)
    if mr["state"] != "opened":
        return answer("report", f"MR {mr['state']}", gone=True, **more)
    if mr.get("sha") and mr["sha"] != arm["sha"]:  # someone pushed: the armed sha is no longer the head
        return answer("retarget", f"retarget {mr['sha'][:7]}", sha=mr["sha"], **more)
    if arm["phase"] == "merge":
        return merging(arm, mr, more)
    if arm["check"]:
        return {**command(arm, arm["check"]), **more}
    head = mr.get("head_pipeline")
    if not isinstance(head, dict) or not head.get("status"):
        if t - arm["targeted"] > NO_PIPELINE:
            return answer("report", f"no pipeline for {arm['sha'][:7]} after 15 min", **more)
        return answer("pending", "no pipeline yet", **more)
    found = {**verdict(head["status"], "pipeline", head.get("web_url") or ""), "pipeline": head.get("id")}
    seen = [head.get("id"), head["status"]]
    if found["is"] != "pending" and head.get("sha") != mr["sha"] and arm["seen"] != seen:
        # a merged-results pipeline carries another sha, so for the seconds after a push it cannot be
        # told from the last head's: its end counts at the second poll that sees it
        return answer("pending", f"{head['status']}, asked once more", seen=seen, **more)
    return {**found, **more}


def gh_api(arm, sha, number=None):
    """GitHub's answer to QUERY, through `gh api graphql`: the repository, with the commit as
    `object` and, for a number, its `pullRequest`."""
    owner, _, name = arm["project"].partition("/")
    query = QUERY % ((",$number:Int!", PULL) if number else ("", ""))
    code, out, err = sh([arm["gh"], "api", "graphql", "--hostname", arm.get("host") or "github.com", "-f", f"query={query}",
                         "-f", f"owner={owner}", "-f", f"name={name}", "-f", f"oid={sha}",
                         *(["-F", f"number={number}"] if number else [])], asked_in(arm))
    if code != 0:
        raise Broken(err or (out.strip().splitlines() or [f"gh exited {code}"])[-1])
    try:
        repo = json.loads(out)["data"]["repository"]
    except (ValueError, KeyError, TypeError):
        repo = None
    if not isinstance(repo, dict):
        raise Broken("gh api: the answer names no repository")
    return repo


def checks(arm, commit, what, link, on, t):
    """A commit's checks, check runs and statuses alike, by GitHub's own roll-up of them. A red
    carries its failed checks as jobs (id, name, stage, url: an Actions job's id, the workflow as
    its stage); checks that were cancelled or wait for somebody are a report, as a cancelled
    pipeline is."""
    roll = commit.get("statusCheckRollup") if isinstance(commit, dict) else None
    state = roll.get("state") if isinstance(roll, dict) else None
    if not state:
        if t - arm["targeted"] > NO_PIPELINE:
            return answer("report", f"no checks for {on} after 15 min")
        return answer("pending", "no checks yet")
    if state == "SUCCESS":
        return answer("green", f"{what} green", link=link)
    if state not in ("FAILURE", "ERROR"):
        return answer("pending", f"{what} {state.lower()}")
    newest = {}  # a job run again is listed with its older tries: of one workflow run the newest counts
    nodes = [n for n in (roll.get("contexts") or {}).get("nodes") or [] if isinstance(n, dict)]
    for n in sorted(nodes, key=lambda n: n.get("startedAt") or n.get("createdAt") or ""):
        url = n.get("detailsUrl") or n.get("targetUrl") or ""
        run, job = re.search(r"/actions/runs/(\d+)", url), re.search(r"/job/(\d+)", url)
        flow = (((n.get("checkSuite") or {}).get("workflowRun") or {}).get("workflow") or {}).get("name") or ""
        name = n.get("name") or n.get("context") or ""
        newest[flow, name, run and run.group(1)] = (n.get("conclusion") or n.get("state") or "", {
            "id": job.group(1) if job else "", "name": name, "stage": flow, "url": url})
    jobs = [job for end, job in newest.values() if end in FAILED]
    stopped = next((end for end in STOPPED if end in {end for end, _ in newest.values()}), "")
    if stopped and not jobs:
        return answer("report", f"{what} {stopped.lower().replace('_', ' ')}", link=link)
    return answer("red", f"{what} red", link=link, jobs=jobs)


def checks_of(arm, ref, sha, t):
    """A ref's checks at a sha: pipeline_of() for GitHub."""
    commit = gh_api(arm, sha).get("object")
    return checks(arm, commit, f"{ref} checks", f"https://{arm.get('host') or 'github.com'}/{arm['project']}/commit/{sha}/checks",
                  f"{sha[:7]} on {ref}", t)


def pulling(arm, pr, more):
    """merging() for a pull request. GitHub does not say whether an auto-merge was cancelled or
    never set, and many repositories allow none: a green pull request with auto-merge off waits
    for somebody's merge, with a line, where a merge request's is reported."""
    status = pr.get("mergeStateStatus") or ""
    if pr.get("mergeable") == "CONFLICTING" or status == "DIRTY":
        return blocked(arm, "merge blocked: conflict", more)
    text = "waiting for approval" if pr.get("reviewDecision") == "REVIEW_REQUIRED" else \
        "waiting for the merge: changes requested" if pr.get("reviewDecision") == "CHANGES_REQUESTED" else \
        "waiting for the merge: auto-merge is off" if not pr.get("autoMergeRequest") else \
        "" if status in ("", "CLEAN", "UNSTABLE", "HAS_HOOKS", "UNKNOWN") else f"waiting for the merge: {status.lower()}"
    return answer("pending", text or "waiting for the merge", note=text, **more)


def pull_request(arm, t):
    """merge_request() for a GitHub pull request, in one ask: its state and the checks of the armed sha."""
    repo = gh_api(arm, arm["sha"], arm["iid"])
    pr = repo.get("pullRequest")
    if not isinstance(pr, dict) or not pr.get("state"):
        raise Broken("gh api: not a pull request")
    more = {"target": pr.get("baseRefName") or ""}
    head = pr.get("headRefOid") or arm["sha"]
    if pr["state"] == "MERGED":
        return answer("merged", "PR merged", head=head, **more, merged_sha=(pr.get("mergeCommit") or {}).get("oid") or head)
    if pr["state"] != "OPEN":
        return answer("report", f"PR {pr['state'].lower()}", gone=True, **more)
    if head != arm["sha"]:  # someone pushed: the armed sha is no longer the head
        return answer("retarget", f"retarget {head[:7]}", sha=head, **more)
    if arm["phase"] == "merge":
        return pulling(arm, pr, more)
    if arm["check"]:
        return {**command(arm, arm["check"]), **more}
    return {**checks(arm, repo.get("object"), "checks", f"{arm['url']}/checks", arm["sha"][:7], t), **more}


def ask(arm, t):
    if arm["kind"] == "command":
        return command(arm, arm["command"])
    of = checks_of if github(arm) else pipeline_of
    if arm["kind"].endswith("-ref"):
        return of(arm, arm["ref"], arm["sha"], t)
    if arm["phase"] != "target":
        return (pull_request if github(arm) else merge_request)(arm, t)
    if not arm["target"]:
        raise Broken("the MR named no target branch")
    found = checks_of(arm, arm["target"], arm["merged_sha"], t) if github(arm) else \
        pipeline_of(arm, arm["target"], arm["merged_sha"], t, merged=True)
    if found["is"] == "pending":
        return found
    # a red target is reported, never fixed: a fix there is a new MR
    return {**found, "is": "green" if found["is"] == "green" else "report", "text": f"merged; {found['text']}"}


# ---- one poll ----

def poll(name, t=None):
    t = now() if t is None else t
    with locked(name):
        arm = read(name)
    if arm is None:
        return
    if arm["state"] == "closing" or launching(arm):  # an end or a launch its poller or wrapper did not finish
        if held(arm):
            return
        if launching(arm) or wrapped(arm):
            if commit(arm, closer=None, claimed=time.time()):
                wrap(name)
        elif mine := commit(arm, closer=os.getpid(), claimed=time.time()):
            finish(mine, t)
        return
    arm = lasting(filed(arm, t), t)
    if arm["state"] == "sleeping":
        doze(arm, t)
    elif arm["state"] == "fixing":
        follow(arm, t)
    elif arm["state"] == "waiting-base":
        waiting(arm, t)
    elif arm["state"] == "waiting-at" and t >= arm["at"]:  # its time came: this first ask starts its six hours
        arm = commit(arm, state="pending", targeted=t, woke=t)
        if arm:
            log("wake", arm, t, at=arm["at"])
    if not arm or arm["state"] != "pending":
        return
    try:
        found = ask(arm, t)
    except Exception as e:  # an answer in a shape nobody expected is an ask that failed, too
        n = arm["errors"] + 1
        err = str(e) or type(e).__name__
        since = arm.get("failing") or t if arm["errors"] else t
        new = commit(arm, errors=n, failing=since, polled=t, answer=f"error: {err}", **dated(arm, t))
        if new and n == 1:
            log("error", new, t, error=err)
        # a merge is asked about less often, for days; a check's event may come after hours of a network that is
        # down, before its deadline, which failed asks do not stretch; a check the shell cannot run never answers
        timed = new and (new.get("at") is not None or new.get("deadline") is not None)
        lenient = new and (new["phase"] == "merge" or timed and not isinstance(e, Unrunnable))
        over = timed and overdue(new, t)
        if over:
            close(new, "report", f"{over} (last answer: error: {err})", t, op="deadline")
        elif new and n >= ERRORS and (not lenient or t - since > SILENT):
            close(new, "report", f"watch broken: {err}", t)
        return
    settle(arm, found, t)


def settle(arm, found, t):
    keep = {"polled": t, "answer": found["text"], "errors": 0, "seen": found.get("seen"), "blocked": found.get("blocked"),
            "target": found.get("target") or arm["target"], "automerge": found.get("automerge") or arm.get("automerge"),
            **dated(arm, t)}
    kind = found["is"]
    if kind == "retarget":
        new = commit(arm, **keep, sha=found["sha"], targeted=t, phase="pipeline", retargets=arm["retargets"] + 1)
        if new:
            log("retarget", new, t, sha=found["sha"])
            note(new, found["text"], t)
    elif kind == "pending":
        text = found.get("note") if found.get("note") not in arm["noted"] else ""
        new = commit(arm, **keep, noted=arm["noted"] + [text] if text else arm["noted"])
        if new and text:
            note(new, text, t)
    elif kind == "green" and arm["until"] == "merged" and arm["phase"] == "pipeline":
        new = commit(arm, **keep, phase="merge", merging=t)
        if new:
            log("green", new, t, sha=new["sha"], **took(new, t))
    elif kind == "merged" and arm["until"] == "merged":
        new = commit(arm, **keep, phase="target", merged_sha=found["merged_sha"], targeted=t)
        if new:
            log("merged", new, t, sha=found["merged_sha"])
            back, why = back_to_default(new, found["head"])
            if why:
                note(new, f"merged; {new['tree']} left on {new['branch']}: {why}", t)
            new = commit(new, back=back) or new
    elif kind == "red" and arm["kind"] in REQUESTS and arm["phase"] == "pipeline":
        red(arm, found, keep, t)
        return
    else:
        if kind == "merged":  # merged by hand before the watch saw green: nothing left to ready
            keep["ready"] = False
        close(arm, "green" if kind in ("green", "merged") else kind, found["text"], t, link=found.get("link") or "",
              sleeps=heard(arm, found) if kind == "report" and not found.get("gone") else None, **keep)
        return
    if new and new["phase"] == "merge":
        if t - merging_since(new) > UNMERGED:
            close(new, "report", f"not merged in 7 days (last answer: {found['text']})", t, op="deadline", sleeps=heard(new, found))
    elif new and (over := overdue(new, t)):
        close(new, "report", f"{over} (last answer: {found['text']})", t, op="deadline", sleeps=heard(new, found))


def lasting(arm, t):
    """A check `add` gave its date as it is; one of 0.47.0 or older that was given none gets its seven
    days now, at its first poll by this version (from its --at while it still sleeps), and its
    on-green prompt a copy in the store (keep_prompt)."""
    if arm["kind"] != "command" or arm.get("deadline") is not None or arm["state"] not in ("pending", "waiting-at"):
        return arm
    return commit(arm, deadline=max(t, arm.get("at") or t) + WAITS, deadline_default=True,
                  on_green=keep_prompt(arm["on_green"], t)) or arm


def doze(arm, t):
    """A sleeping arm's ask, every tenth minute (pace): the watch of a request that told its end before
    the merge and goes on under this name once something changes. While the answer is the one that
    was told (unchanged: its kind, words, head and pipeline) nothing is written; any other wakes it (a
    push, a rerun at the same head, the merge, the request closed, a merge that is now blocked): the
    arm is pending again, its six hours and its wait for the merge count from now, what its end left
    the user is the watch's again (rearmed) and the answer is handled as any is. An ask that fails
    ends nothing. After seven days of this it ends, with a section of its own in the place of the
    one it slept on. Nothing is asked while that one is still being written, by the wrapper of a fix
    slice that did not start or by whoever takes over a dead poller's close: the arm that writes it is
    no other watch, and there is nothing to take over yet. Once another arm of its request is awake in
    its story (added under another name, or by an `add` of 0.47.0 or older, which arms no sleeping
    watch in place) it is over with an interim line, asked nothing: two watches would both act on a
    green. Where that one does not start the session this one was to, it ends with a section whose
    step holds that start."""
    was, on, found = arm["asleep"], arm["on_green"], arms()
    if any(a.get("heir") == arm["name"] for a in found):
        return
    other = next((a for a in found if a["name"] != arm["name"] and a["state"] != "sleeping" and a["story"] == arm["story"]
                  and all(a.get(k) == arm.get(k) for k in ("kind", "project", "iid"))), None)
    if other:
        same = all(other["on_green"][k] == on[k] for k in ("run", "name"))  # its prompt may be a copy of the other's
        lost = [] if same else [call for call in (on["run"] and f"`{on['run']}`", on["prompt"] and on["name"]) if call]
        if lost and on["prompt"] and not launched_since(arm, on["name"]):  # a session is behind it: an end of its own says so
            close(arm, "report", f"{other['name']} watches the request now, without its on-green", t)
        elif retire(arm, t, f"{other['name']} watches its request", "superseded"):
            note(arm, f"asleep no longer: {other['name']} watches {arm['url']} now"
                 + (f"; its on-green is not that watch's: {', '.join(lost)}" if lost else ""), t)
        return
    try:
        found = ask(arm, t)
    except Exception as e:
        err = str(e) or type(e).__name__
        new = commit(arm, errors=arm["errors"] + 1, polled=t, answer=f"error: {err}")
        if new and new["errors"] == 1:
            log("error", new, t, error=err)
        last = f"error: {err}"
    else:
        last = ""
        if unchanged(arm, found) or found["is"] == "pending" and found.get("seen"):
            # what counts at the second ask that sees it, a merged-results pipeline's end (merge_request) and a
            # merge that is blocked (blocked), is no answer yet at the first
            new = commit(arm, errors=0, polled=t, answer=found["text"], seen=found.get("seen") or arm["seen"],
                         blocked=found.get("blocked"))
        else:
            new = commit(arm, state="pending", asleep=None, errors=0, targeted=t,
                         **({"merging": t} if arm["phase"] == "merge" else {}))
            if new:
                log("wake", new, t, was=was["what"], answer=found["text"])
                rearmed(new, t)
                settle(new, found, t)
            return
    if new and t - was["since"] > ASLEEP:
        rearmed(new, t, over=True)
        close(new, "report", f"asleep 7 days with no change: {was['what']}" + (f" (last answer: {last})" if last else ""), t,
              op="deadline")


def dated(arm, t):
    """What an ask moves of an arm with a --deadline: its last move, so that a poller of 0.45.0 or older, which knows
    no deadline and ends a wait six hours after that move, ends none of it while it runs (pace() counts the first
    six hours from the add, or the first ask)."""
    return {"targeted": t} if arm.get("deadline") is not None else {}


def overdue(arm, t):
    """Why an arm's wait for a result is over at t, else "": its deadline passed (a check's --deadline, or its seven
    days with none given), else six hours since its last move."""
    if arm.get("deadline") is not None:
        return f"no result by {stamp(arm['deadline'])}" if t >= arm["deadline"] else ""
    return "no result in 6 h" if t - arm["targeted"] > DEADLINE else ""


def merging_since(arm):
    """When the arm's wait for its merge began: its heirs wait on from there. An arm of 0.18.0 or
    older wrote none down: its last move stands in."""
    return arm.get("merging") or arm["targeted"]


def pace(arm, t):
    """How many polls apart an arm is asked: every one; a wait for a merge every 5th after its
    first 30 minutes and every 10th after 6 hours, a check every 10th after its first 6 hours, a
    sleeping arm every 10th, and from then it keeps no machine awake."""
    if arm["state"] == "sleeping":
        return 10
    if arm["state"] == "pending" and arm.get("deadline") is not None:
        return 1 if t - (arm.get("woke") or arm["armed"]) <= DEADLINE else 10
    if arm["state"] != "pending" or arm["phase"] != "merge" or t - merging_since(arm) <= BRISK:
        return 1
    return 5 if t - merging_since(arm) <= DEADLINE else 10


def minutes_of(arm, t):
    """An arm's minutes up to t, from its arm; a timed one's (--at) from its first ask, and none
    while it slept."""
    return round((t - (arm.get("woke") or (arm["armed"] if arm.get("at") is None else t))) / 60)


def took(arm, t):
    """What a green's log line says for the next arm's ETA: the repository and the minutes from the arm."""
    return {"repo": arm["repo"], "minutes": minutes_of(arm, t)}


def close(arm, kind, what, t, op=None, link="", sleeps=None, **keep):
    """An arm's end (green, red, report or dropped), claimed under its lock; the claimer alone
    finishes it, or the wrapper it starts when the end launches a session (an on-green prompt).
    False when another poll or an add changed the arm first. Every end after the merge says so first
    (`merged; …`), a deadline, a broken or a dropped watch too: the board reads its request's state there.
    sleeps: the answer that was told (heard), for an end the watch sleeps on under its next name
    (hand_over), which only a merge or pull request's has, before its merge."""
    if arm["phase"] == "target" and not what.startswith("merged"):
        what = f"merged; {what}"
    launches = kind == "green" and bool(arm["on_green"]["prompt"])
    sleeps = sleeps if arm["kind"] in REQUESTS and arm["phase"] != "target" else None
    new = commit(arm, **keep, state="closing", closer=None if launches else os.getpid(), claimed=time.time(),
                 outcome={"kind": kind, "what": what, "at": t, "link": link, **({"sleeps": sleeps} if sleeps else {})})
    if not new:
        return False
    if kind != "dropped" and (kind != "green" or new["phase"] != "target"):  # a merged arm's green is in the log
        log(op or kind, new, t, what=what, sha=new["sha"], **(took(new, t) if kind == "green" else {}))
    if launches:
        wrap(new["name"])
    else:
        finish(new, t)
    return True


def launching(arm):
    """Whether the arm's fix slice is still to be launched: a wrapper's work."""
    return arm["state"] == "fixing" and (arm.get("fix") or {}).get("state") == "launching"


def held(arm):
    """Whether another process is at this arm's end or launch: a wrapper that is still starting, or
    a holder that lives and has claimed or beaten within TAKEOVER."""
    holder, age = arm.get("closer"), time.time() - arm["claimed"]
    if holder is None:
        return age <= STARTING
    return holder != os.getpid() and cap.pid_alive(holder) and age <= TAKEOVER


def wrapped(arm):
    """Whether a closing arm's end is a wrapper's to finish: it still has a session to start."""
    return arm["outcome"]["kind"] == "green" and bool(arm["on_green"]["prompt"]) and "prompt" not in arm["did"]


def wrap(name):
    """The detached wrapper of one launch (`watch.py launch <arm>`): flowkit-spawn can wait long (a
    load hold, a session's start-up), and the poller asks its other arms meanwhile."""
    out = watches() / "launched" / "wrapper.log"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a") as f:
        subprocess.Popen([sys.executable, str(HERE / "watch.py"), "launch", name], stdin=subprocess.DEVNULL, stdout=f,
                         stderr=subprocess.STDOUT, start_new_session=True, env=scrubbed(), cwd=str(Path.home()))


def launch(name):
    """The wrapper: claims the arm, then starts the fix slice of a red, or finishes a green whose
    on-green prompt is to be started, and writes down what flowkit-spawn answered."""
    t = now()
    with locked(name):
        arm = read(name)
    if arm is None:
        return
    fixes = launching(arm)
    if not fixes and arm["state"] != "closing" or arm.get("closer") is not None and held(arm):
        return
    mine = commit(arm, closer=os.getpid(), claimed=time.time())
    if mine:
        (fix if fixes else finish)(mine, t)


def finish(arm, t):
    """What a claimed arm still owes: the MR out of Draft (--ready), the --on-green-run command, the
    --on-green prompt started, its fix worktree gone, its section through `handoff.py record`, then
    its file goes. A step done is written down first, so a poller that takes over a dead one's
    close repeats nothing."""
    out = arm["outcome"]
    green = out["kind"] == "green"
    if green and arm["ready"] and "ready" not in arm["did"]:
        argv = [arm["gh"], "pr", "ready", arm["url"]] if github(arm) else [arm["glab"], "mr", "update", str(arm["iid"]), "--ready"]
        code, _, err = sh(argv, arm["tree"], timeout=60)
        arm = commit(arm, did=arm["did"] + ["ready"],
                     ready_error="" if code == 0 else err or f"{'gh' if github(arm) else 'glab'} exited {code}")
        if arm is None:
            return
    if green and arm["on_green"]["run"] and "run" not in arm["did"]:
        code, said, err = sh(["sh", "-c", arm["on_green"]["run"]], arm["tree"] if os.path.isdir(arm["tree"]) else None,
                             timeout=RUN, env=told(arm))
        arm = commit(arm, did=arm["did"] + ["run"], ran={"exit": code, "last": (said.strip().splitlines() or [err])[-1]})
        if arm is None:
            return
    if green and arm["on_green"]["prompt"] and "prompt" not in arm["did"]:
        on = arm["on_green"]
        model, effort, capped = launch_as(arm, on["prompt"])
        already = "" if "launching" in arm["did"] else launched_since(arm, on["name"])
        if already:
            how, why = "", "launched already"
        elif not os.path.isfile(on["prompt"]) or not os.path.isdir(on["repo"]):
            how, why = "", f"its prompt {on['prompt']} is gone" if os.path.isdir(on["repo"]) else f"its folder {on['repo']} is gone"
        else:
            how, why, arm = spawn(arm, on["name"], on["repo"], on["prompt"], model, effort)
        arm = arm and commit(arm, did=arm["did"] + ["prompt"], next=f"{how} {on['name']}" if how else "", unstarted=why,
                             capped=capped, already=already)
        if arm is None:
            return
    if (out["kind"] == "blocked" or out.get("sleeps")) and "heir" not in arm["did"]:
        arm = hand_over(arm, t)
        if arm is None:
            return
    if arm["worktree"] and "worktree" not in arm["did"]:
        arm = commit(arm, did=arm["did"] + ["worktree"], kept=unplant(arm))
        if arm is None:
            return
    if green:
        testq(arm, t, "ready to test", "")
    if start_owed(arm):  # the user may start it days from now: a prompt from outside the store is kept there
        arm = commit(arm, on_green=keep_prompt(arm["on_green"], t))
        if arm is None:
            return
    if not recorded(arm):
        record(arm, section(arm, t))
    if out["kind"] == "dropped" and arm.get("discards"):
        unwait(arm)
    with locked(arm["name"]):
        for suffix in ("json", "lock"):
            (watches() / f"{arm['name']}.{suffix}").unlink(missing_ok=True)
    log("done", arm, t, outcome=out["what"], end=out["kind"], minutes=minutes_of(arm, out["at"]),
        **({"next": arm["next"]} if arm.get("next") else {}))
    cap.write_watches(t)


def hand_over(arm, t):
    """A blocked arm's heir, the next name: the watch goes on under it in the merge phase, with this
    arm's flags and on-green and with what was reported, so one reason is told once per head. The
    heir of an end the watch sleeps on (its outcome's `sleeps`) is `sleeping`, in the arm's phase and
    at its head, with the answer that was told: doze() asks it, for days, so an on-green prompt from
    outside the store is kept there from now (keep_prompt). The
    name is written down first: a poller that takes over a dead one's close makes no second heir.
    The arm with the step done, or None once it changed."""
    if not arm.get("heir"):
        name = unique(arm["base"], arm["story"])
        arm = commit(arm, heir=name, next=f"watching {name}")
        if arm is None:
            return None
    name, heir = arm["heir"], None
    with locked(name):
        if read(name) is None and not any(ev["event"] == "watch" and ev.get("name") == name for ev in cap.events()):
            out = arm["outcome"]
            left = ("closer", "claimed", "outcome", "heir", "next") + (("fix", "red", "waits") if out.get("sleeps") else ())
            heir = {**{k: v for k, v in arm.items() if k not in left}, "name": name, "rev": 1, "added": t, "did": [], "worktree": "",
                    **({"state": "sleeping", "errors": 0, "asleep": {"since": t, "said": out["sleeps"], "what": out["what"]},
                        "on_green": keep_prompt(arm["on_green"], t)}
                       if out.get("sleeps") else
                       {"state": "pending", "reported": (arm.get("reported") or []) + [[out["what"], arm["sha"]]]})}
            cap.write_json(watches() / f"{name}.json", heir)
    if heir:
        log("add", heir, t, kind=heir["kind"], sha=heir["sha"], tree=heir["tree"], until=heir["until"], after=arm["name"])
        cap.write_watches(t)
    return commit(arm, did=arm["did"] + ["heir"])


def unwait(arm):
    """The waiting record of the start a drop discarded goes, as `flowkit-start discard` takes one
    away: when it is this story's, or names none."""
    path = cap.claude_dir() / "flowkit" / "waiting" / f"{arm['discards']}.json"
    try:
        story = json.loads(path.read_text()).get("story")
    except FileNotFoundError:
        return
    except (OSError, ValueError, AttributeError):
        story = ""
    if not isinstance(story, str) or story in ("", arm["story"]):
        with contextlib.suppress(OSError):
            path.unlink()


def launched_since(arm, name):
    """The stamp of the story file's last `> launched <name>` line that is no older than the arm,
    or "": somebody started the on-green's session while the watch waited (for a merge, for days),
    and a second one would work beside it. Never this watch's own launch: flowkit-spawn writes its
    line before a pane can still refuse the session."""
    try:
        text = story_file(arm["story"]).read_text(errors="replace")
    except OSError:
        return ""
    lines = re.findall(rf"^> launched {re.escape(name)} · (\d{{4}}-\d\d-\d\d \d\d:\d\d)(.*)$", text, re.M)
    return next((s for s, by in reversed(lines) if s >= stamp(arm["armed"]) and by != f" · launched-by: watch {arm['name']}"), "")


def record(arm, text):
    """An arm's section into its story's file (cap.record), its doorbell rung where the watch was registered, but for one let go."""
    cap.record(arm["story"], text, {**os.environ, **reach(arm)[0]}, bool(arm.get("quiet")))


def retire(arm, t, how, end):
    """A fixing or waiting arm's end that owes no section of its own: its file and lock go, and
    `done` says how. False when the arm changed meanwhile."""
    with locked(arm["name"]):
        have = read(arm["name"])
        if have is None or have["rev"] != arm["rev"]:
            return False
        for suffix in ("json", "lock"):
            (watches() / f"{arm['name']}.{suffix}").unlink(missing_ok=True)
    log("done", arm, t, outcome=how, end=end, minutes=round((t - arm["armed"]) / 60))
    cap.write_watches(t)
    return True


def recorded(arm):
    """Whether the story file holds the section of what the arm says now: its red while it is `fixing`, else its
    end, which stands under the same name where the fix slice of that red ended with no watch (follow)."""
    said = arm["red"] if arm["state"] == "fixing" else arm["outcome"]
    try:
        text = story_file(arm["story"]).read_text(errors="replace")
    except OSError:
        return False
    return bool(re.search(rf"^## {re.escape(arm['name'])} · .*\nWatch: {re.escape(said['what'])} ", text, re.M))


def left_of(arm):
    """The LEFT of the close that registered the watch, from the story file, when `add` got none."""
    try:
        text = story_file(arm["story"]).read_text(errors="replace")
    except OSError:
        return ""
    for part in re.split(r"^(?=## )", text, flags=re.M):
        if arm["by"]["session"] and f"Session: {arm['by']['session']}" in part:
            m = re.search(r"^LEFT\b[ \t]*-?[ \t]*(.*?)(?=^> |\Z)", part, re.M | re.S)
            return m.group(1).strip() if m else ""
    return ""


def left_line(arm):
    """A section's LEFT: that of the close that registered the watch."""
    left = (arm["by"]["left"] or left_of(arm) or "see the close that registered this watch").strip()
    return f"LEFT\n{left}" if "\n" in left else f"LEFT - {left.removeprefix('- ')}"


WHY_YOU = {"red": "the watch starts one fix slice for a red, and the request is red again after it",
           "asleep": "only a push, a rerun or the merge moves this on, and the watch makes none of them",
           "red of no request": "the watch starts a fix slice for a merge or pull request alone, and the red of a check or a branch ends it",
           "blocked": "the merge waits for a hand the watch does not have",
           "report": "the watch has ended, and nothing else looks at it"}


def section(arm, t):
    """An arm's section: its end, or, for an arm that stays `fixing`, its red with the fix slice as `Next:`.
    Each FOR ME step is one plain line that names its request or its session, then four parts from what the
    watch saw (cap.parts): its commands and links stand there, never in the line. An end with a session
    behind it (start_owed) is one step that holds that session's start (cap.start_step)."""
    done, for_me, still = [], [], "nothing"
    if arm["state"] == "fixing":
        f, out = arm["fix"], arm["red"]
        done.append(f"{'merge' if f.get('merge') else 'fix'} slice {f['name']} {f['state']} (auto"
                    + (f", effort {CAPPED[f['capped']]} for {f['capped']}" if f.get("capped") else "") + ") "
                    + ("in" if f["state"] == "started" else "for") + f" {f['tree']}" + (f": {f['queued']}" if f.get("queued") else ""))
        still = f"{out['what']}: {out['link'] or arm['url']}"
    else:
        out = arm["outcome"]
    on = arm["on_green"]
    owed_start = arm["state"] != "fixing" and start_owed(arm)
    seen = owed_start and launched_since(arm, on["name"])
    back = owed_start and not seen  # whether it still starts is the user's: `pending`, so waits() keeps it
    if arm["state"] != "fixing" and out["kind"] == "green":
        done.append(out["what"])
        mr = "PR" if github(arm) else "MR"
        if "ready" in arm["did"] and arm["ready_error"]:
            done.append(f"{mr} still Draft")
            for_me.append(f"Take {arm['base']} out of Draft." + cap.parts(
                f"{out['what']} at {clock(out['at'])}, and taking the {mr} out of Draft failed: {arm['ready_error']}",
                "the watch tries it once", f"mark the {mr} ready on the forge: {arm['url']}",
                f"a minute; the {mr} then shows ready for review, and this watch writes nothing more"))
        elif "ready" in arm["did"]:
            done.append(f"{mr} ready")
        if arm.get("back"):
            done.append(arm["back"])
        ran = arm.get("ran")
        if ran:
            done.append(f"`{on['run']}` " + ("did not finish" if ran["exit"] is None else f"exit {ran['exit']}")
                        + (f": {ran['last']}" if ran["last"] else ""))
            if ran["exit"] != 0:
                line = f"Run the on-green command of {arm['base']} yourself." if handed(on["run"]) else \
                    f"Look at the on-green command of {arm['base']}, which failed."
                for_me.append(line + cap.parts(
                    f"{out['what']} at {clock(out['at'])}, and `{on['run']}` "
                    + ("did not finish" if ran["exit"] is None else f"exited {ran['exit']}") + (f": {ran['last']}" if ran["last"] else ""),
                    "the watch runs it once, and what it is for is not done",
                    f"run `{on['run']}` yourself once you see why it failed" if handed(on["run"]) else
                    "see why it failed, and decide whether what it was to start is still wanted",
                    "what that command is for happens once it runs; this watch has ended and writes nothing more"))
        if "prompt" in arm["did"] and arm["next"]:
            done.append(f"{arm['next'].split()[0]} {on['name']} (auto"
                        + (f", effort {CAPPED[arm['capped']]} for {arm['capped']}" if arm.get("capped") else "") + ")"
                        + (f": {arm['unstarted']}" if arm["unstarted"] else ""))
        elif "prompt" in arm["did"] and arm.get("already"):
            done.append(f"{on['name']} not started again: the story file shows it launched {arm['already']}, since the watch was armed")
        elif "prompt" in arm["did"] and not seen:
            stopped = re.sub(r"^flowkit-spawn exit \S+, |; its output: .*$", "", arm["unstarted"])
            for_me.append(cap.start_step(
                f"Decide whether {on['name']} still starts: {cap.plain(stopped)}",
                f"{out['what']} at {clock(out['at'])}, and starting {on['name']} failed: {arm['unstarted']}",
                "the watch starts it once, so whether it still starts is your word",
                f"settle what stopped it in `{on['repo']}`: {cap.plain(stopped)}", on["name"], on["prompt"],
                "this watch has ended and writes nothing more"))
    elif arm["state"] != "fixing" and out["kind"] == "dropped":
        still = f"no longer watched: {arm.get('url') or arm['name']}" + \
            (f"; its start {arm['discards']} discarded" if arm.get("discards") else "")
    elif arm["state"] != "fixing":
        sleeps = bool(out.get("sleeps"))
        link, run = out["link"] or arm.get("url") or arm["name"], "" if out["kind"] == "blocked" or sleeps else on["run"]
        expect = (f"the watch goes on as {arm['heir']}, which writes its own section once the request merges or is blocked again"
                  if out["kind"] == "blocked" else
                  f"the watch sleeps as {arm['heir']} and writes nothing while nothing changes; a push, a rerun or the merge "
                  "wakes it, with its flags and its on-green, and after 7 days asleep it ends" if sleeps
                  else "nothing more comes from this watch" if arm["phase"] == "target"
                  else "this watch has ended and writes nothing more")
        if arm["kind"] == "command":
            expect += f"; a session that adds it again with the same name{' and prompt' if back else ''} takes this step" \
                f"{' and the start' if back else ''} off your list"
        happened = f"{out['what']} at {clock(out['at'])}" + (f", for {arm['url']}" if arm.get("url") and arm["url"] != link else "") \
            + (": the check exited 1, which a watch reads as red; while what it waits for has not happened, a check exits 2"
               if arm["kind"] == "command" and out["kind"] == "red" else "") \
            + (f"; its on-green was not run: `{run}`" if run and not handed(run) else "")
        why = "the request has merged, and what its target branch does after is reported, never fixed" if arm["phase"] == "target" \
            else WHY_YOU["red" if arm["kind"] in REQUESTS else "red of no request"] if out["kind"] == "red" \
            else WHY_YOU["asleep"] if sleeps else WHY_YOU.get(out["kind"], WHY_YOU["report"])
        todo = f"look at {link}" if "://" in link else "see what it waited for"
        run = run if run and handed(run) else ""
        if not back:
            for_me.append(f"Look at {arm['base']}: {cap.plain(out['what'])}." + cap.parts(
                happened, why, todo + (f"; its on-green was not run, your call: `{run}`" if run else ""), expect))
        else:
            for_me.append(cap.start_step(
                f"Decide whether {on['name']} still starts: {cap.plain(out['what'])}", f"{happened}; {on['name']} was to start on its green",
                ("what its target branch does after the merge is reported, never fixed, and" if arm["phase"] == "target"
                 else f"the watch starts {on['name']} on green alone, and") + " whether it still starts is your word",
                todo + (f"; run `{run}` where it still applies (the watch runs it on green, before that start)" if run else ""),
                on["name"], on["prompt"], expect))
        still = out["what"] + (f"; {arm['heir']} waits for the merge" if out["kind"] == "blocked" else
                               f"; {arm['heir']} sleeps until that changes" if sleeps else
                               f"; {on['name']} waits for your word" if back else "")
    if seen:
        done.append(f"{on['name']} not left to you: the story file shows it launched {seen}, since the watch was armed")
    if "worktree" in arm["did"]:
        done.append(arm["kept"] or "the fix worktree removed")
    left = left_line(arm)
    mine = "FOR ME\n" + "\n".join(f"{n}. {text}" for n, text in enumerate(for_me, 1)) if len(for_me) > 1 else \
        f"FOR ME - {for_me[0] if for_me else 'nothing new'}"  # one step with no number: its key, its words, has none
    watch = " · ".join(filter(None, [f"Watch: {out['what']} {clock(out['at'])}", arm["sha"] and f"sha {arm['sha'][:7]}",
                                     f"{minutes_of(arm, out['at'])} min", arm.get("url")]))
    head, tail = [f"## {arm['name']} · {stamp(t)}", watch, f"Next: {arm.get('next') or 'none'}"], []
    if back:
        watcher = f"the watch {'for ' + arm['says'] if arm.get('says') else arm['name']}"
        why = f"{watcher} turned green but could not start it: {arm['unstarted']}" if out["kind"] == "green" else \
            f"{watcher} ended with no green: {out['what']}"
        model, effort, capped = launch_as(arm, on["prompt"])  # never capped: the user starts it
        head[2:] = cap.start_lines(on["name"], on["prompt"], on["repo"], model, capped or effort, why)
    elif arm["state"] != "fixing" and arm.get("discards"):  # the start leaves by the hand that dropped the watch
        tail = [f"> discarded {arm['discards']} · {stamp(t)} · by {arm.get('dropper') or 'you'}: its watch {arm['name']} dropped"]
    return "\n".join([*head, f"DONE - {'; '.join(done) or 'nothing new'}", mine, f"OPEN - {still}", left, *tail])


def start_owed(arm):
    """Whether an ended arm still owes its on-green start: one that ended with no green (a red or a report no
    watch goes on from, the request closed, its target branch red after the merge), or whose launch failed, and
    that was not dropped. Unless the story file shows it launched meanwhile, its section leaves the start to
    the user, never ended with the watch."""
    out = arm["outcome"]
    return bool(arm["on_green"]["prompt"]) and out["kind"] not in ("dropped", "blocked") and not out.get("sleeps") \
        and (out["kind"] != "green" or "prompt" in arm["did"] and not arm.get("next") and not arm.get("already"))


def handed(run):
    """Whether an on-green command may stand in a step as the user's to run: not one that starts a session or
    adds a watch, which `handoff.py record` refuses there."""
    return not cap.handoff().LAUNCH_STEP.search(run)


AGAIN = re.compile(r"; to watch it again: `(.+?)`(?=;|\s|$)")  # the line a step of 0.47.0 or older holds: how to add its watch again


def flags_of(arm):
    """An arm's own --ready, --until and on-green, as flags() reads them from a line."""
    on = arm["on_green"]
    return {*([("--ready", "")] if arm["ready"] else []), *([("--until", "merged")] if arm["until"] == "merged" else []),
            *([("--on-green-run", on["run"])] if on["run"] else []),
            *([("--on-green", os.path.realpath(on["prompt"])), ("--on-green-name", on["name"])] if on["prompt"] else [])}


def flags(line):
    """What a `flowkit-watch add` line asks of a watch beyond its request, as a step of 0.47.0 or older holds
    one (AGAIN): its --ready, --until and on-green, each (flag, value), a prompt by its real path. A line that
    does not parse is itself, which no other line's flags hold."""
    try:
        argv = shlex.split(line)
    except ValueError:
        return {("", line)}
    return {(word, "") for word in argv if word == "--ready"} | {
        (word, os.path.realpath(value) if word == "--on-green" else value) for word, value in zip(argv, argv[1:])
        if word in ("--until", "--on-green-run", "--on-green", "--on-green-name")}


def told(arm):
    """What a command the watch runs for an arm is told, in its environment: the arm's name, sha, branch and MR."""
    return {**os.environ, "FLOWKIT_WATCH_NAME": arm["name"], "FLOWKIT_WATCH_SHA": arm["sha"],
            "FLOWKIT_WATCH_BRANCH": arm["branch"], "FLOWKIT_WATCH_MR": arm.get("url") or ""}


# ---- the sessions a watch starts ----

def launch_as(arm, prompt=None):
    """The model and effort of a session the watch starts: its prompt's own, else the registering
    slice's, an effort above xhigh capped, since nobody approved this launch: (model, effort, the
    effort it was capped from or "")."""
    own = header_of(prompt) if prompt else {}
    model, effort = own.get("model") or arm["model"], own.get("effort") or arm["effort"]
    return model, CAPPED.get(effort, effort), effort if effort in CAPPED else ""


def spawn(arm, name, tree, prompt, model, effort):
    """flowkit-spawn for a session the watch starts, its output kept in launched/<name>.log:
    ("started", "queued" or "", why it is queued or did not start, the arm, None once it changed
    under the wrapper). The claim is beaten while flowkit-spawn runs. A launch that a dead wrapper
    left half done counts as started when its session runs already (exit 4)."""
    again = "launching" in arm["did"]
    arm = commit(arm, did=arm["did"] + ([] if again else ["launching"]), claimed=time.time())
    if arm is None:
        return "", "", None
    argv = [str(HERE.parent / "bin" / "flowkit-spawn"), "--from-watch", arm["name"], "--story", arm["story"],
            "--repo", str(tree), "--name", name, *(["--model", model] if model else []),
            *(["--effort", effort] if effort else [])]
    argv += [*reach(arm)[1], str(prompt)]
    out = watches() / "launched" / f"{name}.log"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "ab") as f:
        f.write(f"--- {stamp(time.time())} · {' '.join(argv)}\n".encode())
        f.flush()
        start = f.tell()
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=scrubbed(),
                                    cwd=str(tree))
        except OSError as e:
            return "", str(e), arm
        while True:
            try:
                code = proc.wait(timeout=BEAT)
                break
            except subprocess.TimeoutExpired:
                arm = commit(arm, claimed=time.time()) or arm
    said = [line for line in out.read_bytes()[start:].decode(errors="replace").splitlines() if line.strip()]
    if code == 0 and any(line.startswith("SPAWNED ") for line in said) or code == 4 and again:
        return "started", "", arm
    if code == cap.QUEUED:
        line = next((line for line in reversed(said) if line.startswith("QUEUED ")), "")
        return "queued", line.partition(" · id=")[2].partition(" · ")[2], arm
    return "", f"flowkit-spawn exit {code}, {EXITS.get(code) or (said[-1] if said else 'no output')}; its output: {out}", arm


# ---- red ----

def reds(arm):
    """How many reds the log holds for this MR, under any of its arms' names: the count outlives the arms' files."""
    return sum(ev["event"] == "watch" and ev.get("op") == "red" and ev.get("story") == arm["story"]
               and named(ev.get("name"), arm["base"]) for ev in cap.events())


def failed(arm, red):
    """A red's failed jobs (id, name, stage, url): a pull request's came with its answer, a
    pipeline's are asked for; none when they cannot be asked: a repository's own check, glab down."""
    if "jobs" in red:
        return red["jobs"]
    pipeline = red.get("pipeline")
    if not pipeline or arm["check"]:
        return []
    try:
        rows = glab_api(arm, f"projects/{quote(arm['project'], safe='')}/pipelines/{pipeline}/jobs?scope[]=failed&per_page=100")
    except Broken:
        return []
    return [{"id": r.get("id"), "name": r.get("name") or "", "stage": r.get("stage") or "", "url": r.get("web_url") or ""}
            for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def red(arm, found, keep, t):
    """A merge request's red. The first one starts one fix slice, unless the MR's target is the
    branch of another arm that is red itself: that base is fixed in its own story, and this arm
    waits for it (`waiting-base`). A second red is the user's: a section, no slice, and the watch
    sleeps on it under its next name (doze)."""
    link = found.get("link") or ""
    if reds(arm):
        names = ", ".join(job["name"] for job in failed(arm, found))
        close(arm, "red", "red again after one fix" + (f": {names}" if names else ""), t, link=link,
              sleeps=heard(arm, found), **keep)
        return
    was = {"what": found["text"], "link": link, "pipeline": found.get("pipeline"), "at": t,
           **({"jobs": found["jobs"]} if "jobs" in found else {})}
    base = next((a for a in arms() if a["name"] != arm["name"] and a["kind"] == arm["kind"] and a["project"] == arm["project"]
                 and a["branch"] == keep["target"] and a["state"] in ("fixing", "waiting-base")), None)
    if base:
        new = commit(arm, **keep, state="waiting-base", red=was,
                     waits={"base": base["base"], "story": base["story"], "branch": base["branch"]})
        if new:
            log("red", new, t, what=was["what"], sha=new["sha"], waits=base["name"])
            note(new, f"{was['what']}; waiting for its base {base['name']}, which is red", t)
            testq(new, t, "fixing", "")
        return
    new = commit(arm, **keep, red=was, **fixing(arm, t))
    if new:
        log("red", new, t, what=was["what"], sha=new["sha"])
        log("fix", new, t, fix=new["fix"]["name"])
        wrap(new["name"])


def fixing(arm, t, merge=""):
    """The fields of an arm whose fix slice is to be launched: `<story>-fix-<n>`, n counting the
    story's fix slices in the log. merge: the base branch a waiting arm's slice merges in instead."""
    n = 1 + sum(ev["event"] == "watch" and ev.get("op") == "fix" and ev.get("story") == arm["story"] for ev in cap.events())
    return {"state": "fixing", "closer": None, "claimed": time.time(),
            "fix": {"name": f"{arm['story']}-fix-{n}", "state": "launching", "at": t, "merge": merge}}


def fix(arm, t):
    """The wrapper's launch of a fix slice: its tree, its brief, flowkit-spawn. Then the red's
    section, `Next: started|queued <session>`, while the arm stays `fixing`; or a report when no
    session started, which the watch sleeps on as on a second red."""
    f, was = arm["fix"], arm["red"]
    try:
        tree, planted, why = place(arm)
    except Stuck as e:
        close(arm, "report", f"{was['what']}; no fix slice started: {e}", t, link=was["link"], sleeps=heard_red(arm))
        return
    model, effort, capped = launch_as(arm)
    arm = commit(arm, fix={**f, "tree": tree, "worktree": planted, "why": why, "capped": capped},
                 worktree=planted or arm["worktree"])
    if arm is None:
        return
    prompt = cap.claude_dir() / "spawned" / f"{f['name']}.md"
    prompt.parent.mkdir(parents=True, exist_ok=True)
    prompt.write_text(brief(arm, model, effort))
    how, why, arm = spawn(arm, f["name"], tree, prompt, model, effort)
    if arm is None:
        return
    if not how:
        close(arm, "report", f"{was['what']}; the fix slice did not start ({why})", t, link=was["link"], sleeps=heard_red(arm))
        return
    arm = commit(arm, fix={**arm["fix"], "state": how, "queued": why}, next=f"{how} {f['name']}", closer=None)
    if arm is None:
        return
    testq(arm, t, "fixing", "")
    if not recorded(arm):
        record(arm, section(arm, t))


def brief(arm, model, effort):
    """The fix slice's prompt, from fix-brief.md: head, the red or the base to merge in, how its
    tree is to be used, the last close of the story and its Chain end."""
    blocks, name = {}, None
    for line in (HERE / "fix-brief.md").read_text().splitlines():
        if line.startswith("=== "):
            name = line[4:].strip()
            blocks[name] = []
        elif name:
            blocks[name].append(line)
    f, was = arm["fix"], arm["red"]
    own = re.sub(r"[^A-Za-z0-9._+-]", "-", os.path.basename(arm["repo"])) + f"!{arm['iid']}"
    jobs = failed(arm, was)
    hub = github(arm)
    try:
        story = story_file(arm["story"]).read_text(errors="replace")
    except OSError:
        story = ""
    closes = [part.strip() for part in re.split(r"^(?=## )", story, flags=re.M) if re.search(r"^Session: ", part, re.M)]
    end = re.search(r"^Chain end:[ \t]*(.+)$", re.split(r"^## ", story, maxsplit=1, flags=re.M)[0], re.M)
    end = end.group(1).strip() if end else "none is written in the story file: push nothing but the fix"
    line = "   ".join(filter(None, [model and f"Model: {model}", effort and f"Effort: {effort}"]))
    values = {
        "tree": f["tree"], "session": f["name"], "story": arm["story"], "arm": arm["name"],
        "model": f"{line}{' (auto: ' + f['capped'] + ' is capped for a launch nobody approved)' if f['capped'] else ''}\n" if line else "",
        "by": arm["by"]["name"] or arm["by"]["session"] or "a session started by hand",
        "url": arm["url"], "sha": arm["sha"][:12], "what": was["what"], "link": was["link"] or arm["url"],
        "project": arm["project"], "target": arm["target"] or "the target branch", "branch": arm["branch"],
        "base": f.get("merge") or "", "why": f.get("why") or "",
        # add() finds the red arm by the name the watch was registered with: one of its own is said again
        "named": "" if arm["base"] == own else f" --name {shlex.quote(arm['base'])}",
        "push": f"git push origin HEAD:refs/heads/{arm['branch']}" if f["worktree"] else "git push",
        "request": "pull request" if hub else "merge request",
        "log": f"gh run view --job <job id> --log-failed -R {arm['project']}" if hub else f"glab ci trace <job id> -R {arm['project']}",
        "retry": f"gh run rerun --job <job id> -R {arm['project']}" if hub else f"glab ci retry <job id> -R {arm['project']}",
        "jobs": "\n".join(f"- {j['name']} ({j['stage']}, job {j['id']}): {j['url']}" if j["id"] else f"- {j['name']}: {j['url']}"
                          for j in jobs)
                or (f"- the repository's own check said: {was['what']}" if arm["check"] else f"- not listed: see {was['link'] or arm['url']}"),
        "needs": (f"The slice that pushed held {', '.join(arm['needs'])}: take one only for a step that uses it "
                  "(`flowkit-capacity take <name>`) and give it back after.\n\n") if arm["needs"] else "",
        "last": "\n".join(closes[-1].splitlines()[:60]) if closes else "(the story file holds no close yet)",
        "chain_end": end,
    }
    how = "worktree" if f["worktree"] else "checkout" if f["why"] == "checkout" else "tree"
    parts = ["head", "base" if f.get("merge") else "red", how, *(["merge"] if re.match(r"merge\b", end) else []), "tail"]
    text = "\n\n".join("\n".join(blocks[part]).strip("\n") for part in parts)
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), text) + "\n"


def place(arm):
    """Where the fix slice works: (tree, the worktree made for it or "", why). The registered tree
    when it is free and still on the MR's branch; the one checkout of a `checkouts = 1` repository,
    where the gate queues the launch behind the lease's holder; else a fresh worktree, detached at
    origin/<branch> (the branch itself may be checked out elsewhere). Stuck when there is none."""
    f, tree, branch = arm["fix"], arm["tree"], arm["branch"]
    if f.get("tree") and os.path.isdir(f["tree"]):  # a wrapper before this one got that far
        return f["tree"], f["worktree"], f["why"]
    main = arm["repo"]
    if not os.path.isdir(main):
        raise Stuck(f"{main} is gone")
    one = cap.checkout(cap.load_config(), main)
    if one:
        who = "" if one in cap.leases() else sessions_in(main)[0]
        if who:
            raise Stuck(f"{who}, in the repository's one checkout, without holding {one}")
        return main, "", "checkout"
    busy = "the tree is gone" if not os.path.isdir(tree) else \
        "the tree is on another branch" if git(tree, "rev-parse", "--abbrev-ref", "HEAD") != branch else \
        taken(tree) or ("the tree has uncommitted changes" if dirty(tree) else "")
    if not busy:
        return tree, "", ""
    if branch in ("", "HEAD"):
        raise Stuck(f"{busy}, and the watch knows no branch to make a worktree of")
    path = os.path.join(main, ".claude", "worktrees", f["name"])
    sh(["git", "-C", main, "worktree", "prune"], None)
    sh(["git", "-C", main, "fetch", "origin", branch], None, timeout=120)
    code, _, err = sh(["git", "-C", main, "worktree", "add", "--detach", path, f"origin/{branch}"], None, timeout=120)
    if code != 0:
        raise Stuck(f"{busy}, and git worktree add failed: {err}")
    return path, path, busy


def dirty(tree):
    """Uncommitted changes, an untracked `.claude/` aside (a session's worktrees live there), as flowkit-spawn reads it."""
    code, out, _ = sh(["git", "-C", str(tree), "status", "--porcelain"], None)
    return code != 0 or any(line and not line.startswith("?? .claude/") for line in out.splitlines())


def sessions_in(tree):
    """Who works in the tree ("" for nobody), and the pids of the sessions there that do not count:
    a reporter, a coordinator (busy or not: it launches and watches from there and edits nothing),
    and a slice whose close is recorded unless it is busy again. Sessions unknown counts as
    somebody."""
    rows = cap.snapshot()
    if rows is None:
        return "the sessions are unknown (`claude agents` did not answer)", set()
    _, closed = cap.stories()
    coords = cap.coordinators()
    who, idle = "", set()
    for row in rows:
        name = row.get("name") or ""
        if not row.get("pid") or not row.get("cwd") or cap.toplevel(row["cwd"]) != os.path.realpath(tree):
            continue
        if name.endswith("-report") or cap.COORD_NAME.search(name) or name in coords \
                or row["sessionId"] in closed and row.get("status") != "busy":
            idle.add(row["pid"])
        else:
            who = who or f"session {name or row['sessionId'][:8]} works there"
    return who, idle


def taken(tree):
    """Why a tree is not free for the watch to work in, or "": a live session there, a launch
    queued or starting for it, a resource of its repository held for the user's testing, or any
    other process with its cwd in it (a Metro, a dev server). In a `checkouts = 1` repository the
    checkout's lease stands for the process test: its dev server always runs there."""
    who, idle = sessions_in(tree)
    if who:
        return who
    real = os.path.realpath(tree)
    for entry in cap.entries():
        if entry.get("tree") and os.path.realpath(entry["tree"]) == real:
            return f"{entry.get('name') or 'a launch'} is queued for it"
    for mark in cap.markers():
        if mark["alive"] and mark.get("tree") and os.path.realpath(mark["tree"]) == real:
            return f"{mark.get('name') or 'a launch'} is starting there"
    cfg, leases = cap.load_config(), cap.leases()
    one = cap.checkout(cfg, real)
    if one:
        return f"{one} is held by {leases[one].get('name') or leases[one]['session']}" if one in leases else ""
    mine = sorted(n for n in (cap.repo_section(cfg, real) or {"resources": {}})["resources"]
                  if n in leases and leases[n]["session"] == cap.ME and leases[n].get("until", 0) > time.time())
    if mine:
        return f"{', '.join(mine)} is held for the user's testing"
    return process_in(real, idle)


def process_in(tree, idle):
    """A process with its cwd in the tree, as "<command> (pid <n>) runs there", or "". Not counted:
    a bare shell, this process with its parents and children, and what the sessions in idle run.
    An lsof that does not answer counts as a process."""
    _, out, _ = sh(["lsof", "-a", "-d", "cwd", "-Fn"], None)
    if not out:
        return "the processes are unknown (lsof did not answer)"
    inside, pid = [], None
    for line in out.splitlines():
        if line[:1] == "p" and line[1:].isdigit():
            pid = int(line[1:])
        elif line[:1] == "n" and pid and (line[1:] == tree or line[1:].startswith(tree + os.sep)):
            inside.append(pid)
    if not inside:
        return ""
    parent, command = {}, {}
    for line in sh(["ps", "-axo", "pid=,ppid=,comm="], None)[1].splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[0].isdigit() and fields[1].isdigit():
            parent[int(fields[0])], command[int(fields[0])] = int(fields[1]), os.path.basename(fields[2]).lstrip("-")

    def line_of(pid):
        up = []
        while pid and pid not in up and len(up) < 64:
            up.append(pid)
            pid = parent.get(pid, 0)
        return up

    own = set(line_of(os.getpid()))
    for pid in sorted(inside):
        up = set(line_of(pid))
        if pid in command and pid not in own and os.getpid() not in up and not idle & up and command[pid] not in SHELLS:
            return f"{command[pid]} (pid {pid}) runs there"
    return ""


def unplant(arm):
    """The fix worktree goes with its arm's end, unless a session still works in it or it holds
    what nobody committed: "" once it is gone, else what the section says."""
    path = arm["worktree"]
    if not os.path.isdir(path):
        return ""
    who = sessions_in(path)[0]
    if who:
        return f"worktree {path} kept: {who}"
    code, _, err = sh(["git", "-C", arm["repo"], "worktree", "remove", path], None, timeout=60)
    sh(["git", "-C", arm["repo"], "worktree", "prune"], None)
    return "" if code == 0 else f"worktree {path} kept: {err}"


def follow(arm, t):
    """A fixing arm after its launch waits for the fix slice's close to arm the next name (`add`
    retires it then); no deadline runs meanwhile. A fix slice that closed without arming, or that
    is gone with no close, ends the arm with an interim line, or where a session was to start on its
    green with a section, whose step holds that start."""
    f = arm["fix"]
    if not recorded(arm):  # the wrapper went between the launch and the section
        record(arm, section(arm, t))
    try:
        closed = re.search(rf"^## {re.escape(f['name'])} · ", story_file(arm["story"]).read_text(errors="replace"), re.M)
    except OSError:
        closed = None
    if closed:
        how, end = f"{f['name']} closed without arming the watch again", "closed"
    elif t - f["at"] > GONE and int((t - f["at"]) // POLL) % 10 == 0 and gone(f["name"]):
        how, end = f"{f['name']} is gone with no close", "gone"
    else:
        return
    if arm["on_green"]["prompt"] and not launched_since(arm, arm["on_green"]["name"]):  # a session is behind it: its end is a section
        close(arm, "report", how, t, next="")
        return
    kept = unplant(arm) if arm["worktree"] else ""
    if retire(arm, t, how, end):
        note(arm, "; ".join(filter(None, [how, kept])), t)


def gone(name):
    """Whether a session the watch started is neither running, queued nor starting; unknown is not gone."""
    rows = cap.snapshot()
    return rows is not None and not any(r.get("name") == name and r.get("pid") for r in rows) \
        and not any(e.get("name") == name for e in cap.entries()) \
        and not any(m["alive"] and m.get("name") == name for m in cap.markers())


def waiting(arm, t):
    """A waiting-base arm: while its base has an arm open and no green pipeline it waits, with no
    deadline. The base's green pipeline (not its merge, which can be days away; a merge nobody
    saw green counts too) starts one slice that merges the base in, through the fix slice's path;
    a base that ended with no green is reported with this arm's red."""
    base, was = arm["waits"], arm["red"]
    still = [a for a in arms() if a["base"] == base["base"] and a["story"] == base["story"]]
    if still and all(a["phase"] == "pipeline" for a in still):
        return
    if any(ev["event"] == "watch" and ev.get("op") in ("green", "merged") and ev["t"] >= was["at"] and ev.get("story") == base["story"]
           and named(ev.get("name"), base["base"]) for ev in cap.events()):
        new = commit(arm, **fixing(arm, t, merge=base["branch"]))
        if new:
            log("fix", new, t, fix=new["fix"]["name"], merge=base["branch"])
            wrap(new["name"])
    elif not still:
        close(arm, "report", f"{was['what']}; its base {base['base']} ended with no green", t, link=was["link"],
              sleeps=heard_red(arm))


# ---- the test queue ----

def queued_tests(arm):
    """The test-queue lines that name this arm's MR, as (story, item): its URL or `<repo dir>!<iid>`
    in any story's queue, a bare `!<iid>` in its own story's."""
    if arm["kind"] not in REQUESTS:
        return []
    own = re.sub(r"[^A-Za-z0-9._+-]", "-", os.path.basename(arm["repo"])) + f"!{arm['iid']}"
    found = []
    for path in sorted((cap.claude_dir() / "stories").glob("*.tests.md")):
        story = path.name[:-len(".tests.md")]
        found += [(story, line[0]) for line in cap.read_tests(story)[1]
                  if line[1] and (arm["url"] in line[1] or line[1] == own or story == arm["story"] and line[1] == f"!{arm['iid']}")]
    return found


def testq(arm, t, state, eta=None):
    """The MR's test-queue lines moved: `building` at the arm, `ready to test` on green, `fixing` on red;
    a line that named it by `!<iid>` gets its full link, one whose field holds the link keeps the field
    as written (it may name another request beside it). A `merged` or `dropped`
    line stays as it is, and on green one the user is `testing` or has `passed` too: with `--until
    merged` that green comes after the merge. A green puts nothing on a device: a line whose gate is a
    device test (capacity.py's DEVICE) turns ready by its rig's `flowkit-capacity ready` alone. On green
    one that is `ready`, `running` or `queued` stays as it is, and any other says how far its rig is
    (on_rig()), with a line in the story file where it has none."""
    green = cap.stage_of(state) == "ready"
    kept = ("merged", "dropped") + (("testing", "passed") if green else ())
    for story, item in queued_tests(arm):
        line = next((x for x in cap.read_tests(story)[1] if x[0] == item), None)
        device = green and line is not None and bool(cap.DEVICE.search(cap.gate_of(line)))
        try:
            said = on_rig(story, item, t) if device else state  # before the lock: it reads the saved starts
        except Exception as e:  # a queued or saved start that cannot be read: the line stays as it is, and the arm's end goes on
            print(f"{arm['name']}: the rig of {story}#{item} is not known: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        with cap.lock():
            line = next((x for x in cap.read_tests(story)[1] if x[0] == item), None)
            if line is None or cap.stage_of(line[3]) in kept + (("ready", "running", "queued") if device else ()):
                continue
            cap.testq_set(story, item, t, state=said, eta=eta, mr=None if arm["url"] in line[1] else arm["url"])
        if said == NO_RIG_YET:
            note(arm, f"green, and no rig serves the device test {story}#{item}: its line says `{NO_RIG_YET}` until one is started", t)


def on_rig(story, item, t):
    """What a green says of a device test that is not on the devices: `running` where a hold serves it, `queued` where
    a launch that serves it waits in the queue or is saved for a step, NO_RIG_YET where nothing does (capacity.py's
    holds_for, rig_of and saved_rig, which `flowkit-capacity prepare` asks too)."""
    test = {"queue": story, "item": item}
    if cap.holds_for(test, cap.leases())[0]:
        return "running"
    return "queued" if cap.rig_of(test, cap.load_config(), t) or cap.saved_rig(test)[0] else NO_RIG_YET


def pipeline_minutes(repo):
    """A repository's median minutes from an arm to its green, from the log; None under three greens."""
    spans = [ev["minutes"] for ev in cap.events() if ev["event"] == "watch" and ev.get("op") == "green"
             and ev.get("repo") == repo and isinstance(ev.get("minutes"), (int, float))]
    return statistics.median(spans) if len(spans) >= cap.MIN_SPANS else None


# ---- after the merge ----

def back_to_default(arm, head):
    """The mechanical back-to-default once the MR merged: only in a main checkout still on the MR's
    branch, clean and free (taken). Switches to the default branch, pulls fast-forward
    only and deletes the branch when the merged head holds all of it. Returns what was done for the
    section's DONE, and why nothing was (an interim line)."""
    tree, branch = arm["tree"], arm["branch"]

    def run(*args, timeout=ASK):
        return sh(["git", "-C", tree, *args], None, timeout=timeout)

    if not os.path.isdir(tree):
        return "", "the tree is gone"
    if cap.main_checkout(tree) != os.path.realpath(tree):
        return "", "a worktree, not the main checkout"
    if run("rev-parse", "--abbrev-ref", "HEAD")[1].strip() != branch:
        return "", "another branch is checked out"
    if run("status", "--porcelain", "--untracked-files=no")[1].strip():
        return "", "uncommitted changes"
    who = taken(tree)
    if who:
        return "", who
    default = run("symbolic-ref", "--short", "refs/remotes/origin/HEAD")[1].strip().partition("/")[2] or arm["target"]
    if not default or default == branch:
        return "", "no default branch to switch to"
    code, _, err = run("switch", default)
    if code != 0:
        return "", f"git switch {default}: {err}"
    code, _, err = run("pull", "--ff-only", timeout=120)
    if code != 0:
        return f"on {default}, not pulled ({err}), {branch} kept", ""
    if run("merge-base", "--is-ancestor", branch, head)[0] != 0:
        return f"back on {default}, {branch} kept (it has commits the merge did not take)", ""
    code, _, err = run("branch", "-D", branch)
    return f"back on {default}, {branch} " + ("deleted" if code == 0 else f"kept ({err})"), ""


# ---- the requests no watch looks at: flowkit asks the forge ----

FORGE_EVERY = 10 * 60  # seconds between two scans of the steps, and between two asks about a request seen open
FORGE_MOST = 60 * 60  # a request closed, or not answered, is asked again after FORGE_EVERY, doubling up to this
FORGE_WAIT = 15  # seconds one ask may take; its whole process group goes then
FORGE_SAID = 160  # the characters kept of why an ask failed
FORGE_HOSTS = ("gitlab.com", "github.com")  # the hosts asked unnamed; another only when capacity.conf's forge_hosts names it
JS_S = "\t\n\v\f\r \xa0  -     　﻿"  # JavaScript's \s, inside a class
# the board's REF (hooks/model.ts), of which a step's request URLs are the first part
FORGE_REF = re.compile(rf"(https?://[^{JS_S})>\]`'\"]+/(?:merge_requests|pull)/[0-9]+)"
                       rf"|\b(MR|PR|merge request|pull request)s?[{JS_S}]*[!#]?([0-9]+)\b"
                       r"|(?<![\w.!#/-])([A-Za-z0-9][\w.-]*)?!([0-9]+)(?:#[0-9]+)?(?!\w)", re.I | re.A)
HANDED_DAYS = 7  # the board's HANDOVER_DAYS: how long after its `at` it lists a hand-over
STORY_HEAD = re.compile(r"^## (.+?) · ([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2})\s*$")  # a section's heading, as parseStory's
STORY_EARLY = re.compile(r"^(## Final report · [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}) \(asked early\)(\s*)$")  # its EARLY


def story_head(line):
    """A section's heading, as parseStory's headingOf reads it: a final report asked early as the plain one."""
    return STORY_HEAD.match(STORY_EARLY.sub(r"\1\2", line))


BARE_REF = re.compile(r"^([A-Za-z0-9][\w.-]*)?!([0-9]+)$")  # a test line's request named by its number alone
FORGE_URL = re.compile(r"^https?://([^/\s]+)/(.+?)/(?:-/)?(merge_requests|pull)/([0-9]+)", re.I)  # the board's REQUEST
FORGE_SECRET = re.compile(r"\b(?:gl[a-z]{2,5}-|gh[opusr]_|github_pat_)[A-Za-z0-9_-]{8,}|\bBearer\s+\S+", re.I)


def forge_file():
    return cap.claude_dir() / "flowkit" / "requests.json"


def forge_canonical(url):
    """A request's URL as the board's canonical() writes it (`https`, the host in lower case, the path
    up to the number, GitLab's with its `/-/`), None for none."""
    m = FORGE_URL.match(url)
    if not m:
        return None
    host, path, what, n = m.groups()
    return f"https://{host.lower()}/{path}/{'pull' if what.lower() == 'pull' else '-/merge_requests'}/{n}"


def forge_urls(text, links=(), named=None):
    """The request URLs a step's text names, canonical, each once, in its order, as the board's refsOf
    reads them: a URL as written; a name without its URL (`!12`, `PR 7`, `app!12`) the request a watch
    of that name looked at (`named`, forge_watched), else the one of that number among its story's links
    (`links`, forge_links), of its repository where the name has one and of its forge where its word
    says (MR, PR); with none or several, none (FB6-1: `PR 28` with no URL used to be none)."""
    found = {}
    for m in FORGE_REF.finditer(text):
        link, word, word_n, repo, short_n = m.groups()
        if link:
            url = forge_canonical(link)
        else:
            n = int(word_n or short_n)
            url = (named or {}).get(f"{repo}!{n}") if repo else None
            if not url:
                forge = "/" if not word else "/-/merge_requests/" if word.lower() in ("mr", "merge request") else "/pull/"
                mine = [u for u in links if u.endswith(f"/{n}") and forge in u
                        and (not repo or re.search(r"/([^/]+)/(?:-/merge_requests|pull)/[0-9]+$", u).group(1).lower() == repo.lower())]
                url = mine[0] if len(mine) == 1 else None
        if url:
            found[url] = None
    return list(found)


def forge_endings():
    """What the watches that ended wrote of their requests: (the section's name, its time, its words without
    their clock, the request's URL) for each `Watch:` line right under a section's heading, in every story
    file, whose last field is a request's URL, as the board's watchOf reads one."""
    for path in sorted((cap.claude_dir() / "stories").glob("*.md")):
        if "." in path.name[:-3]:
            continue
        try:
            text = path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        head = None
        for line in text.split("\n"):
            fields = line[len("Watch: "):].split(" · ") if head and line.startswith("Watch: ") else []
            url = forge_canonical(fields[-1].strip()) if len(fields) > 1 and re.fullmatch(r"https?://\S+", fields[-1].strip()) else None
            if url:
                yield *head.groups(), re.sub(r"\s+[0-9]{2}:[0-9]{2}\s*$", "", fields[0]).strip(), url
            head = story_head(line)


def forge_watched():
    """The request URL each watch looked at, by its name before any `#`, as the board's namedOf: the
    sections of those that ended (forge_endings), then the open watches."""
    named = {re.sub(r"#[0-9]+$", "", name): url for name, _, _, url in forge_endings()}
    for arm in arms():
        url = forge_canonical(arm.get("url") or "")
        if url and arm.get("name"):
            named[re.sub(r"#[0-9]+$", "", arm["name"])] = url
    return named


def forge_named():
    """The request URLs that the open FOR ME steps name, each once: the steps of every story file
    (`<slug>.md`, a slug with no dot) as the board shows them, read by handoff.py's port of its
    reader, less those the board counts ticked (none where it would read no ticks): the ticks' file's,
    and a final report's step as its report_ticks reads it; a name without its URL resolved as the
    board resolves it (forge_urls); and those that `flowkit-board after` set such a step to wait for."""
    hand = cap.handoff()
    marks = hand.board_tick_marks()
    folder = cap.claude_dir() / "stories"
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    found, named, waits = {}, None, hand.board_waits()
    for name in names:
        if not name.endswith(".md") or "." in name[:-3]:
            continue
        try:
            story = hand.story_read((folder / name).read_bytes())
        except OSError:
            continue
        links = None
        carried, stale = hand.report_ticks(name[:-3], story, *marks) if marks else (set(), set())
        ticked = marks[0] - stale | carried if marks else set()
        for step in hand.story_steps(name[:-3], story):
            if step["key"] not in ticked:
                if links is None:  # a story's links and the watches' names read once, and only for an open step
                    links, named = forge_links(name[:-3]), forge_watched() if named is None else named
                found.update(dict.fromkeys(forge_urls(step["text"], links, named)))
                for what in waits.get(hand.step_id(name[:-3], step["text"]), ()) if waits else ():
                    found.update(dict.fromkeys(filter(None, [forge_canonical(what)])))
    return list(found)


def forge_linked(sections):
    """The request URLs sections (handoff.py's story_read) name, canonical, each once."""
    return list(dict.fromkeys(filter(None, (forge_canonical(link) for section in sections for link in section["links"]))))


def forge_links(story):
    """The request URLs the sections of a story's file name, canonical, each once: what the board's
    export reads a bare `!12` against (parseStory's links; a review's findings and the `> ` lines of
    people's words are none)."""
    try:
        read = cap.handoff().story_read((cap.claude_dir() / "stories" / f"{story}.md").read_bytes())
    except OSError:
        return []
    return forge_linked(read["sections"] if read else [])


def forge_said():
    """The state of each request by the newest word of the watches that ended, as the board's saidOf and
    seenOf read them: `merged; …` and `MR merged` merged, `MR closed` closed, a dropped or a broken
    watch's, one's whose last ask failed and another state's nothing, the rest open."""
    said = {}
    for _, at, what, url in forge_endings():
        word = re.match(r"(?:MR|PR) (\w+)", what)
        state = "merged" if re.match(r"merged\b", what) else \
            None if re.match(r"dropped\b|watch broken: ", what) or "(last answer: error: " in what else word.group(1) if word else "open"
        if state in ("open", "merged", "closed") and at >= said.get(url, ("",))[0]:
            said[url] = at, state
    return {url: state for url, (_, state) in said.items()}


def forge_handed(t, known):
    """The request URLs named by the hand-overs the board still lists (handovers.jsonl, HANDED_DAYS): the
    links of their targets' sections (handoff.py's story_windows). Two lists: those to ask about, and
    those asked about no more whose answer stays in the file (`known`, its entries), the board's only
    word of them: a closed one once its target's last section is a final report or owes no session's
    close. One that only a watch saw merged is in neither: the board has that from its section. A
    hand-over answered with no launch has no target, and names none."""
    hand = cap.handoff()
    listed = {row["id"] for row in hand.handovers() if row["at"] >= (t - HANDED_DAYS * 86400) * 1000}
    ask, rest, said = {}, {}, None
    for path in sorted((cap.claude_dir() / "stories").glob("*.md")) if listed else ():
        try:
            data = path.read_bytes() if "." not in path.name[:-3] else b""
        except OSError:
            continue
        for target in hand.story_windows(data) if b"> handover " in data else ():
            sections = target["sections"] if target["id"] in listed else []
            over = bool(sections) and (sections[-1]["final"] and not sections[-1]["early"] or not target["owes"])
            for url in forge_linked(sections):
                said = forge_said() if said is None else said
                heard = known[url].get("state") if isinstance(known.get(url), dict) else None
                if heard == "merged" or said.get(url) != "merged":
                    (rest if over and (heard or said.get(url)) == "closed" else ask)[url] = None
    return list(ask), [url for url in rest if url not in ask]


def forge_lines():
    """Every test-queue line whose stage is not merged or dropped, as (queue, line, its request's URL or
    None): a full link canonical, a bare `!12` (or `<repo>!12`) the one request of that number among the
    links of the story its item's first word names (the longest such, as the board's taskOf), else of
    its queue's story (decision 152)."""
    folder = cap.claude_dir() / "stories"
    names = sorted((p.name[:-3] for p in folder.glob("*.md") if "." not in p.name[:-3]), key=len, reverse=True)
    links, out = {}, []
    for path in sorted(folder.glob("*.tests.md")):
        queue = path.name[:-len(".tests.md")]
        for line in cap.read_tests(queue)[1]:
            if cap.stage_of(line[3]) in ("merged", "dropped"):
                continue
            url, bare = forge_canonical(line[1]), BARE_REF.match(line[1].strip())
            if not url and bare:
                head = line[0].split()[0] if line[0].split() else ""
                story = next((n for n in names if head == n or head.startswith(f"{n}-")), queue)
                if story not in links:  # a story's file read once for all its lines
                    links[story] = forge_links(story)
                found = [u for u in links[story] if u.endswith(f"/{bare.group(2)}")
                         and (not bare.group(1) or u.split("/")[-4 if "/-/" in u else -3].lower() == bare.group(1).lower())]
                url = found[0] if len(found) == 1 else None
            out.append((queue, line, url))
    return out


def forge_merged(data, t):
    """Decision 152: each test-queue line whose request the forge said merged is set `merged`, under the
    lock and read again there, but one whose gate waits for something after the merge (a look after the
    release) and one that is merged or dropped already."""
    merged = {url for url, entry in data["requests"].items() if isinstance(entry, dict) and entry.get("state") == "merged"}
    for queue, item in dict.fromkeys((q, line[0]) for q, line, url in (forge_lines() if merged else ())
                                     if url in merged and not cap.after_merge(line)):
        with cap.lock():
            if any(q == queue and line[0] == item and url in merged and not cap.after_merge(line) for q, line, url in forge_lines()):
                cap.testq_set(queue, item, t, state="merged")


def forge_read():
    try:
        data = json.loads(forge_file().read_text())
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("requests"), dict):
        return {"version": 1, "at": None, "scanned": None, "tools": {}, "requests": {}}
    data["tools"] = data["tools"] if isinstance(data.get("tools"), dict) else {}
    return data


def forge_words(text):
    """Why an ask failed, as the file keeps it: one line, a token's shape replaced, FORGE_SAID long."""
    return FORGE_SECRET.sub("[redacted]", " ".join(str(text).split()))[:FORGE_SAID]


def forge_due(entry, t):
    """Whether a request is asked in this pass: never once it merged; FORGE_EVERY after an answer of
    open; after a closed answer or a failed ask FORGE_EVERY, doubling with each such in a row, at
    most FORGE_MOST."""
    if entry.get("state") == "merged":
        return False
    asked, tries = entry.get("asked"), entry.get("tries") or 0
    if not isinstance(asked, (int, float)) or t < asked:
        return True
    return t - asked >= min(FORGE_EVERY * 2 ** max(tries - 1, 0), FORGE_MOST)


def forge_tools(url, data):
    """(the CLI's name, the host, the CLIs to try in order) for a request's forge: capacity.conf's
    `glab =` or `gh =` alone where it is set; else the one of the newest open watch on that host, the
    one that last answered there, the one on the PATH. None in the CLIs' place for a host that is not
    asked: one that is neither GitLab's nor GitHub's own nor named by capacity.conf's `forge_hosts =`.
    A step's text is no ground to send a CLI, and the token it carries, to a host of the text's choosing."""
    m = FORGE_URL.match(url)
    key, host = ("gh" if m.group(3).lower() == "pull" else "glab"), m.group(1).lower()
    cfg = cap.load_config()
    if host not in (*FORGE_HOSTS, *cfg.get("forge_hosts", ())):
        return key, host, None
    said = cfg.get(key)
    if said:
        return key, host, [said]

    def host_of(arm):
        found = FORGE_URL.match(arm.get("url") or "")
        return found and found.group(1).lower()
    newest = sorted(arms(), key=lambda arm: arm.get("added") or 0, reverse=True)
    tools = [arm[key] for arm in newest if arm.get(key) and host_of(arm) == host]
    tools += [data["tools"].get(f"{key}@{host}") or "", shutil.which(key) or ""]
    return key, host, [tool for tool in dict.fromkeys(tools) if tool]


def forge_run(argv):
    """Exit code (None when it did not run or did not answer in FORGE_WAIT), stdout and the last
    stderr line, as sh(), in a process group of its own that goes whole when the time is up: a
    wrapper's child that holds the pipes never keeps the poller waiting."""
    wait = float(os.environ.get("FLOWKIT_FORGE_WAIT") or FORGE_WAIT)
    try:
        proc = subprocess.Popen(argv, cwd=str(Path.home()), env=scrubbed(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as e:
        return None, "", str(e)
    try:
        out, err = proc.communicate(timeout=wait)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
            proc.communicate(timeout=2)
        return None, "", f"no answer in {wait:g} s"
    lines = err.strip().splitlines()
    return proc.returncode, out, lines[-1] if lines else ""


def forge_ask(url, tool):
    """What the forge says of a request through `tool`: open (GitLab's opened and locked too), merged
    or closed. Broken, with the tool and why, when it could not tell."""
    host, path, what, n = FORGE_URL.match(url).groups()
    hub = what.lower() == "pull"
    api = f"repos/{path}/pulls/{n}" if hub else f"projects/{quote(path, safe='')}/merge_requests/{n}"
    code, out, err = forge_run([tool, "api", "--hostname", host.lower(), api])
    if code != 0:
        raise Broken(f"{tool}: {err or (out.strip().splitlines() or [f'exit {code}'])[-1]}")
    try:
        found = json.loads(out)
    except ValueError:
        raise Broken(f"{tool}: the answer is not JSON") from None
    state = found.get("state") if isinstance(found, dict) else None
    if hub and isinstance(found, dict) and (found.get("merged") is True or found.get("merged_at")):
        state = "merged"
    state = {"opened": "open", "locked": "open"}.get(state, state)
    if state not in ("open", "merged", "closed"):
        raise Broken(f"{tool}: the answer names no state of a request")
    return state


def forge_pass(t, one=False, beat=None):
    """Decision 127: flowkit asks the forge about each request that an open FOR ME step writes out by
    URL, a test-queue line or a hand-over the board still lists names (forge_lines, forge_handed) and
    that no open watch looks at, so a request merged or closed with no watch reaches the
    board. They are scanned once every FORGE_EVERY; a request is asked when forge_due says so,
    `one` at most one of them (a pass of the poller's loop: a forge that hangs holds the watches up
    by FORGE_WAIT at most). Each answer, or why the ask failed, goes to flowkit/requests.json, which
    the board reads, written only when a scan or an ask changed it; a request none of them names any
    more leaves it at the next scan, and `rest` are those kept in it and asked about no more."""
    with locked(".requests"):
        data = forge_read()
        scanned = data.get("scanned")
        if not isinstance(scanned, (int, float)) or not 0 <= t - scanned < FORGE_EVERY:
            kept = data["requests"]
            handed, rest = forge_handed(t, kept)
            named = dict.fromkeys(forge_named() + [url for _, _, url in forge_lines() if url] + handed)
            data["rest"] = [url for url in rest if url not in named and isinstance(kept.get(url), dict)]
            data["requests"] = {url: kept[url] if isinstance(kept.get(url), dict) else {} for url in [*named, *data["rest"]]}
            data["scanned"] = data["at"] = t
            cap.write_json(forge_file(), data)
        due = [url for url, entry in data["requests"].items() if url not in (data.get("rest") or ()) and forge_due(entry, t)]
        if due:
            covered = {forge_canonical(arm.get("url") or "") for arm in arms() if arm.get("kind") in REQUESTS}
            due = sorted((url for url in due if url not in covered), key=lambda url: data["requests"][url].get("asked") or 0)
        for url in due[:1] if one else due:
            entry = data["requests"][url]
            key, host, tools = forge_tools(url, data)
            failed = "" if tools is not None else forge_words(f"{host} is not asked: capacity.conf's forge_hosts does not name it")
            for tool in tools or ():
                try:
                    state = forge_ask(url, tool)
                except Exception as e:  # whatever fails is this ask's failure: the pass goes on to the next request
                    failed = failed or forge_words(e if isinstance(e, Broken) else f"{tool}: {type(e).__name__}: {e}")
                    continue
                entry.update(state=state, answered=t, asked=t, error=None, tool=tool,
                             tries=(entry.get("tries") or 0) + 1 if state == "closed" else 0)
                data["tools"][f"{key}@{host}"] = tool
                break
            else:
                entry.update(asked=t, error=failed or f"no {key} to ask with: none in capacity.conf, a watch or the PATH",
                             tool=tools[0] if tools else None, tries=(entry.get("tries") or 0) + 1)
                entry.setdefault("state", None)
                entry.setdefault("answered", None)
            data["at"] = t
            cap.write_json(forge_file(), data)
            if beat:
                beat()
    forge_merged(data, t)
    return data


def forge_listing(data):
    for url, entry in data["requests"].items():
        said = f"could not ask: {entry['error']}" if entry.get("error") else entry.get("state") or "not asked yet"
        print(f"{said} · {url}")


# ---- the poller ----

def poller():
    """The pid in poller.pid while a poller holds it: alive, and either its heartbeat is fresh or
    the process still is this script (a pid can be given to something else)."""
    try:
        pid = int(pidfile().read_text())
        fresh = time.time() - pidfile().stat().st_mtime < STALE
    except (OSError, ValueError):
        return None
    if not cap.pid_alive(pid):
        return None
    return pid if fresh or "watch.py" in sh(["ps", "-o", "command=", "-p", str(pid)], None)[1] else None


def take():
    """poller.pid, created with O_EXCL; one a dead poller left is replaced. False while another
    poller holds it."""
    with locked(".poller"):
        if poller() not in (None, os.getpid()):
            return False
        pidfile().unlink(missing_ok=True)
        cap.write_json(watches() / "poller.kinds",  # before the pid: never a pid without them
                       {"pid": os.getpid(), "kinds": KINDS, "version": ".".join(map(str, version()))})
        fd = os.open(pidfile(), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True


def asks(pid):
    """The kinds of arm the poller that runs can ask: poller.kinds, which it wrote when it took
    poller.pid; a poller of 0.17.0 or older wrote none and asks GitLab for all that is no command."""
    try:
        said = json.loads((watches() / "poller.kinds").read_text())
        return set(said["kinds"]) if said["pid"] == pid else set(KINDS[:3])
    except (OSError, ValueError, KeyError, TypeError):
        return set(KINDS[:3])


def version(pid=None):
    """A flowkit version as numbers, () for none: this script's (the plugin.json above it), or the
    one the poller that runs wrote into poller.kinds, which one of 0.19.0 or older did not."""
    try:
        if pid is None:
            said = json.loads((HERE.parent / ".claude-plugin" / "plugin.json").read_text())
        else:
            said = json.loads((watches() / "poller.kinds").read_text())
            if said["pid"] != pid:
                return ()
        return tuple(int(n) for n in said["version"].split("."))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ()


def start():
    subprocess.Popen([sys.executable, str(HERE / "watch.py"), "run"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=scrubbed(),
                     cwd=str(Path.home()))


def end_poller(pid):
    """The poller of that pid ended: the one that starts next takes over whatever it was in the middle of, as it would a dead
    poller's. A pid that is another process by now is left alone."""
    if re.search(r"watch\.py run\s*$", sh(["ps", "-o", "command=", "-p", str(pid)], None)[1]):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
        for _ in range(100):
            if not cap.pid_alive(pid):
                break
            time.sleep(0.1)


def ensure():
    """Every `handoff.py record`, every flowkit-spawn end and every add call this: a watch that
    is open with no poller gets one (the tick's own check does only that). A poller of an older
    flowkit than this script's (still running after an update), or one that cannot ask an open
    arm's kind, is ended first."""
    found, pid = arms(), poller()
    if pid and (version(pid) < version() or not {arm["kind"] for arm in found} <= asks(pid)):
        end_poller(pid)
        pid = poller()
    if found and pid is None:
        start()


def run():
    """The one poller: asks every open arm once a minute (pace(): a long wait for a merge, a check
    past its first six hours and a sleeping arm less often), keeps the machine awake while an arm is
    asked every minute or ending (never for one that only waits for its fix slice, its base or, past
    its first half hour, its merge, nor for one that sleeps), touches its heartbeat every loop and is
    gone when no arm is open."""
    for key in set(os.environ) - set(scrubbed()):
        del os.environ[key]
    if not take():
        print(f"a poller runs already (pid {poller()})")
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    awake = None
    every = float(os.environ.get("FLOWKIT_WATCH_POLL") or POLL)
    asked = {}

    def beat():
        with contextlib.suppress(OSError):
            os.utime(pidfile())

    def forging(beat, one=False):
        try:
            forge_pass(now(), one, beat)
        except Exception as e:
            print(f"requests: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        while True:
            try:
                os.utime(pidfile())
            except OSError:
                if not take():
                    return
            found = arms()
            gaps = {arm["name"]: every * pace(arm, now()) for arm in found}
            asking = any((arm["state"] in ("pending", "closing") or launching(arm)) and gaps[arm["name"]] == every for arm in found)
            if asking and awake is None and shutil.which("caffeinate"):
                awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif not asking and awake:
                awake.terminate()
                awake = None
            if not gaps:
                forging(beat)  # the requests no watch looks at: what is due of them, then the poller ends
                pidfile().unlink(missing_ok=True)
                if not arms() or not take():  # an add can land as the last watch goes
                    return
                continue
            for name, gap in gaps.items():
                if time.monotonic() - asked.get(name, -gap) >= gap:
                    asked[name] = time.monotonic()
                    try:
                        poll(name)
                    except Exception as e:
                        print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
                    beat()
            forging(beat, one=True)
            time.sleep(min(every, 5))
    finally:
        if awake:
            awake.terminate()
        with locked(".poller"):
            with contextlib.suppress(OSError, ValueError):
                if int(pidfile().read_text()) == os.getpid():
                    pidfile().unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="flowkit-watch", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--story", required=True)
    what = a.add_mutually_exclusive_group(required=True)
    what.add_argument("--mr", "--pr")
    what.add_argument("--ref")
    what.add_argument("--check")
    for flag in ("--name", "--sha", "--project", "--tree", "--left", "--session", "--on-green-run", "--on-green", "--repo",
                 "--on-green-name", "--at", "--says", "--deadline"):
        a.add_argument(flag)
    a.add_argument("--ready", action="store_true")
    a.add_argument("--until", choices=("green", "merged"), default="green")
    sub.add_parser("list").add_argument("--json", action="store_true")
    sub.add_parser("drop").add_argument("name")
    sub.add_parser("poll").add_argument("name", nargs="?")
    sub.add_parser("requests")
    sub.add_parser("run")
    sub.add_parser("ensure")
    sub.add_parser("launch").add_argument("name")
    args = parser.parse_args(argv)
    if args.cmd == "add":
        add(args)
    elif args.cmd == "list":
        listing(args.json)
    elif args.cmd == "drop":
        drop(args.name, now())
    elif args.cmd == "poll":
        for name in [args.name] if args.name else [arm["name"] for arm in arms()]:
            poll(name)
    elif args.cmd == "requests":
        forge_listing(forge_pass(now()))
    elif args.cmd == "run":
        run()
    elif args.cmd == "launch":
        launch(args.name)
    else:
        ensure()


if __name__ == "__main__":
    main()
