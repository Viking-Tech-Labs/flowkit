"""flowkit's own way back after a restart of the computer, for somebody who wrote no restore_cmd: the sessions that ran in a tmux
pane go on, each in its folder, in a tab like the one its launch got, with what it was started with.

A command line goes with its process, so the tick's pass keeps it while the session runs: capacity.py (keep_lines()) asks line()
once for each process and writes <config>/flowkit/lines.json, readable by its owner alone, since a command line can hold a key.
After the boot the worker of `flowkit-capacity restore` calls bring_back() where it would run a restore_cmd. A session is taken
up again as restart.py takes up one it has ended: its job is written, and the line `handoff.py resumed <job>`, typed into its
new pane, becomes its `claude` (restart.listed(), restart.resumed())."""
import contextlib
import importlib.util
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


def _beside(name):
    """A module beside this file, as handoff.py loads its own."""
    spec = importlib.util.spec_from_file_location(f"flowkit_{name}", Path(__file__).resolve().parent / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


restart = _beside("restart")
handoff, capacity, backend = restart.handoff, restart.capacity, restart.backend

LOOKS = 30  # looks a session has to run in its new pane
MOST = 300  # seconds after which no further session is begun: capacity.PREPARED_RUN, a restore_cmd's at a login
STOPPED = {"monitor": "a Monitor", "wakeup": "a wakeup", "bash": "a command", "agent": "an agent", "workflow": "a workflow"}
# what of a session's own a restart ends for good, by its name where it has no title; a cron comes back by itself


def line(row):
    """What lines.json keeps of how the running session `row` was started: its `flags`, without the prompt and what belongs to a
    start (restart.ANEW; the one that bypasses permissions stays, since its transcript says whether it still does), `lost`, those
    nobody can give again, the `model` and `effort` named there, the `program`, the `login` (its CLAUDE_CONFIG_DIR), the names of
    the `variables` that picked its account, and the `server` its pane is on. `flags` is None where that cannot be read."""
    ran = restart.process(row["pid"])
    if ran is None:
        return {"flags": None}
    _, argv, env = ran
    words = restart.own_words(argv)
    given = {name: values for name, _, values, _ in restart.parsed(words)}
    flags, lost = restart.kept_flags(words, "bypassPermissions")
    program = shutil.which("claude", path=env.get("PATH", ""))
    return {"flags": None if program is None or "--print" in given else flags, "lost": lost, "program": program,
            "model": next(iter(given.get("--model") or []), None), "effort": next(iter(given.get("--effort") or []), None),
            "called": "--name" in given, "connected": "--remote-control" in given, "login": env.get("CLAUDE_CONFIG_DIR") or None,
            "variables": sorted(name for name, value in env.items() if value and restart.ACCOUNT.fullmatch(name)),
            "server": os.path.basename((env.get("TMUX") or "default").split(",")[0])}


def job(s, kept, t):
    """All that takes up the session `s` of running.json's `before` again, as restart.py keeps it for one it has ended; `kept` is its
    entry in lines.json. Raises restart.Refused with what is in the way."""
    sid = s["id"]
    if not kept or kept.get("flags") is None:
        raise restart.Refused("how it was started is not known, so what it had would be lost: "
                              f"`claude --resume {sid}` in {s.get('cwd') or 'its folder'} takes it up again")
    if kept["lost"]:
        raise restart.Refused(f"it was started with {', '.join(kept['lost'])}, which flowkit does not know and cannot give it again")
    row, own = {"sessionId": sid, "cwd": s.get("cwd"), "startedAt": kept["process"][1]}, kept["claim"]
    path, folder, flags, _ = restart.taken_up(row, kept["flags"], hand=not own["launched"])
    if not os.path.exists(kept["program"]):
        raise restart.Refused(f"its claude is gone: {kept['program']}")
    stats = restart.recorded(row)
    return {"id": os.urandom(4).hex(), "session": sid, "name": s.get("name") or None, "named": kept["named"], "folder": folder,
            "program": kept["program"], "flags": flags, "variables": kept["variables"], "login": restart.login_again(kept["login"]),
            "model": stats.get("model_id") or kept["model"], "remote": kept["remote"],
            "effort": next((e for e in (stats.get("effort"), kept["effort"]) if e in restart.EFFORTS), None),
            "message": first_words(path, row["startedAt"] / 1000, s.get("seen") or t, t), "claim": own, "hand": not own["launched"],
            "boot": "flowkit-capacity restore" + (" --beside" if s.get("aside") else ""),
            "pid": kept["process"][0], "server": kept["server"], "tmux": s["pane"].partition(":")[0]}


def first_words(path, started, seen, t):
    """What a session reads first after the boot, "" for one that stood at its prompt with nothing of its own at work: that one is
    taken up without a turn, which would cost a reading of all it has said. `seen` is when it was last known to run: a wakeup
    due since then is one it missed."""
    tx = capacity.transcript_reader()
    rows = [row for row in tx.since(path, started) if not row.get("isSidechain")]
    said = [each for row in rows for each in handoff.turn_said(row) if each[0] != "asked"]
    cut, calls = bool(said) and said[-1][0] not in ("end", "error"), tx.calls(rows)[0]  # stopped on an error: at its prompt too
    asks = cut and said[-1][0] == "step" and said[-1][3].startswith("AskUserQuestion")
    stopped = [capacity.one_line((calls.get(task) or {}).get("title")) or STOPPED[kind]
               for kind, task, *_ in tx.open_work(tx.background(rows), seen) if kind in STOPPED]
    if not cut and not stopped:
        return ""
    return " ".join([
        f"flowkit: the computer was restarted, and this session was taken up again at {capacity.clock(t)}.",
        *(["The question you had asked the user is gone with it, unanswered: ask it again, and wait for the answer."] if asks else
          ["That cut off your turn: look at what it left half done, then carry on from where you were."] if cut else []),
        *([f"What you had in the background has stopped ({', '.join(stopped)}): look at how things stand first, since events meanwhile "
           "were missed, then start again what is still needed."] if stopped else []),
        "The files under /tmp are gone, your scratchpad among them. With nothing under way, say so in one line and end your turn."])


def spot(s):
    """Where a session's pane stood, by Claude Code's own word for it (`<tmux session>:@<window>.%<pane>`): they come back in that order."""
    sess, _, rest = s["pane"].partition(":")
    return sess, [int(n) for n in re.findall(r"\d+", rest)]


@contextlib.contextmanager
def aimed(server):
    """backend's tmux calls go to that server."""
    before = os.environ.get("FLOWKIT_TMUX_SOCKET")
    os.environ["FLOWKIT_TMUX_SOCKET"] = server
    try:
        yield
    finally:
        os.environ.pop("FLOWKIT_TMUX_SOCKET")
        if before is not None:
            os.environ["FLOWKIT_TMUX_SOCKET"] = before


def stand(server, sessions, env):
    """The tmux server with these tmux sessions in it, started where it does not run. One that flowkit starts has nothing to bring
    back but these; any other that has not settled may still be restoring its own, as tmux-continuum does at a server's start:
    that is waited for, as a launch waits (Tmux.absent), and nothing is made in one that runs before it has."""
    new = not backend.server(server, "")["runs"]
    if new:
        backend.TMUX.stand(sessions[0], env)
    ours = new and not backend.TMUX.restores()
    while not ours:
        now = backend.server(server, "")
        if not now["runs"]:
            raise backend.Refused("server", f"tmux server '{server}' ended meanwhile")
        if now["settled"]:
            break
        time.sleep(restart.LOOK)
    for sess in sessions[1:] if new else sessions:
        backend.TMUX.stand(sess, env)


def opened(job, before):
    """Takes one session up again in a new pane: "" once it runs there, else why it does not. `before`: the ids of all that ran
    before the boot."""
    sid, own, tmux = job["session"], job["claim"], backend.TMUX
    if restart.runs_again(job):
        return "it runs again already"
    if job["message"] and any(f"{row.get('cwd')}/".startswith(f"{job['folder']}/") for row in handoff.sessions() if row["sessionId"] not in before):
        job["message"], job["quiet"] = "", True  # two at work in one folder: this one goes on at its user's word alone
    group = own["story"] or ("coord" if own["role"] == "coordinator" else "adhoc") if own["adhoc"] or own["story"] else ""
    job["pane"] = tmux.reopened(backend.Launch(story=group, adhoc=own["adhoc"], name=job["name"] or sid[:8], cwd=job["folder"], fresh=True,
                                               target=f"{job['server']}/{job['tmux']}"))
    note = handoff.told_note({"sessionId": sid, "name": job["name"]}, job["message"]) if job["message"] else None
    handoff.RESTARTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    restart.put(job)
    try:
        row, why = restart.listed(job, LOOKS)
    finally:
        restart.drop(job)
    if row is None:
        if not job.get("ran"):
            handoff.told_drop(note)
        # no claim any more, and still whose pane it is: an answer to a start-up dialog brings it back later
        backend.launched(tmux.name, job["pane"], own["story"], own["adhoc"], workspace=own["workspace"], role=own["role"], restart=sid,
                         ours=own["launched"])
    return why


def forget_places():
    """What a launch noted of a tmux pane before the boot goes: the panes' ids begin anew with their server."""
    boot = capacity.booted() or 0

    def change(doc):
        for key, record in list(doc["places"].items()):
            if key.startswith(f"{backend.TMUX.name} ") and (record.get("born") or 0) < boot:
                del doc["places"][key]
    backend.keep(change)


def bring_back(sessions, lines, env, t):
    """Takes these sessions of running.json's `before` up again, those of one tmux server after the other, each as soon as the one
    before it runs. `lines` is lines.json's, `env` what a tmux server is started with. Returns what a restore_cmd's run gives
    (capacity.run_restore()): a line for each that did not come back, with why, then how many did; and `stayed`, those
    reasons alone by the session's id."""
    said, stayed, jobs, back, before = [], {}, [], 0, {s["id"] for s in (capacity.read_running().get("before") or {}).get("sessions") or sessions}
    forget_places()
    for s in sorted(sessions, key=spot):
        try:
            jobs.append(job(s, lines.get(s["id"]), t))
        except Exception as e:  # one session's, never the run's: the others come back
            stayed[s["id"]] = str(e) if isinstance(e, restart.Refused) else (
                f"flowkit could not read what it had noted of it ({type(e).__name__}: {e}): "
                f"`claude --resume {s['id']}` in {s.get('cwd') or 'its folder'} takes it up again")
            said.append(f"{s.get('name') or s['id'][:8]}: {stayed[s['id']]}")
    for server in dict.fromkeys(each["server"] for each in jobs):
        its = [each for each in jobs if each["server"] == server]
        with aimed(server):
            why = ""
            try:
                stand(server, list(dict.fromkeys(each["tmux"] for each in its)), env)
            except (OSError, subprocess.SubprocessError, backend.Refused) as e:
                why = str(e) or type(e).__name__
            began = time.time()
            for each in its:
                try:
                    no = why or (f"no time was left for it: `{each['boot']}` tries again" if time.time() - began > MOST else opened(each, before))
                except (OSError, subprocess.SubprocessError, backend.Refused) as e:
                    no = str(e) or type(e).__name__
                except Exception as e:  # one session's too
                    no = f"flowkit failed on it ({type(e).__name__}: {e}): `{each['boot']}` tries again"
                back += not no
                if no:
                    stayed[each["session"]] = no
                no = no or (each.get("quiet") and "a session started since the restart works in its folder: it waits for your word")
                said += [f"{each['name'] or each['session'][:8]}: {no}"] if no else []
            if not why:
                backend.TMUX.restored()
    said.append(f"{back} of {len(sessions)} taken up again")
    return {"code": 0, "why": "", "lines": said, "said": said[-1], "stayed": stayed}
