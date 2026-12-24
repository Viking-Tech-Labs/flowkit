"""transcripts.py: what a session's transcript says since its process started, for the reply line's
close in bin/flowkit-tmux: the last line of its newest real reply, and the background work it started
that has not ended. Only the lines written since the process's start are read, from the
transcript's end back, and what was found is kept in a JSON file by the transcript's path, size,
mtime and that start, and the reader's version, so an idle session's transcript is read once.

Background work starts with a tool's result: a Monitor's `taskId`, a Bash's `backgroundTaskId` (run
in the background, or moved there at its timeout), an async Agent's `agentId`, a Skill forked into
the background and its `agentId`, a SendMessage that takes an ended agent up again and its
`resumedAgentId`, a Workflow's `taskId`, a CronCreate's job `id`, a ScheduleWakeup. It ends with a
task notification that carries a `<status>` (completed, failed, killed, stopped; Claude Code writes
it as a user line, a queued command, or a queue operation alone), a Monitor's expiry notice, a
TaskStop or CronDelete result naming it. A one-shot cron and a wakeup end when their time passes; a
recurring cron does not. An agent that waits on its own background work notifies `completed` and
may go on: that notice ends nothing.
"""
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

CHUNK = 1 << 20  # bytes read from the end at first, doubled until the lines reach back past the start
KEEP = 24 * 3600  # seconds an entry of the cache outlives its last read
READER = 2  # what reply() and background() read: an entry of the cache another version wrote is read again
WAKEUP = (60, 3600)  # the seconds a ScheduleWakeup's delay is held to
INTERRUPTED = "[Request interrupted by user"
WAITS_ON_ITS_OWN = "is waiting on its own background work"  # an agent's interim notice
EXPIRED = "[Monitor expired"


def stamp(row):
    """A line's time as an epoch, None for a line that carries none."""
    try:
        return datetime.fromisoformat(str(row.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def since(path, start):
    """The parsed lines of the transcript written since `start` (epoch seconds), in order."""
    back = CHUNK
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            while True:
                f.seek(max(size - back, 0))
                lines = f.read().split(b"\n")[size > back:]  # a cut starts mid-line
                rows = []
                for line in lines:
                    try:
                        row = json.loads(line.decode(errors="replace"))
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        rows.append(row)
                first = next((at for at in map(stamp, rows) if at is not None), None)
                if size <= back or (first is not None and first < start):
                    break
                back *= 2
    except OSError:
        return []
    at = next((i for i, row in enumerate(rows) if (stamp(row) or 0) >= start), len(rows))
    return rows[at:]


def blocks(row):
    message = row.get("message") if isinstance(row.get("message"), dict) else {}
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def reply(rows):
    """The text of the newest real reply: the last text of an assistant message that ended its turn,
    with no line after it that a user, another session, a coordinator, a task, a schedule or a
    command typed (any user line but a tool's result, and a prompt queued while a turn ran), no
    interrupt and no synthetic line (an API error, a usage limit); "" when there is none. A
    compaction's summary is no line typed: the reply before it stands."""
    text = last = ""
    for row in rows:
        kind = row.get("type")
        if row.get("isSidechain") or row.get("isCompactSummary"):
            continue
        if kind == "assistant":
            message = row.get("message") if isinstance(row.get("message"), dict) else {}
            if message.get("model") == "<synthetic>" or row.get("isApiErrorMessage"):
                text = last = ""
                continue
            for block in blocks(row):  # a message's blocks come a line each, each line with its stop_reason
                if block.get("type") == "text" and str(block.get("text") or "").strip():
                    last = str(block["text"])
                elif block.get("type") == "tool_use":
                    last = ""
            text = last if message.get("stop_reason") == "end_turn" else ""
        elif kind == "user" and not any(b.get("type") == "tool_result" for b in blocks(row)):
            text = last = ""  # a prompt of anyone, an interrupt, a /command's lines
        elif kind == "attachment" and (row.get("attachment") or {}).get("type") == "queued_command":
            text = last = ""
    return text


def last_line(text):
    """A reply's last line that is not blank, without the spaces around it."""
    return next((line.strip() for line in reversed(text.splitlines()) if line.strip()), "")


def notice(text):
    """A task notification's (task id, status, summary, event), or None for a text that is none. The
    status is read from its head alone: an agent's result below it may quote anything."""
    if not text.lstrip().startswith("<task-notification>"):
        return None
    head = re.split(r"<(?:summary|note|event|result)>", text, maxsplit=1)[0]
    task = re.search(r"<task-id>([^<]+)</task-id>", head)
    if not task:
        return None
    status = re.search(r"<status>(\w+)</status>", head)
    summary = re.search(r"<summary>(.*?)</summary>", text, re.S)
    event = re.search(r"<event>(.*?)</event>", text, re.S)
    return (task.group(1).strip(), status.group(1) if status else "", summary.group(1) if summary else "",
            event.group(1) if event else "")


def ended(text):
    """The task a notification ends, or ""."""
    said = notice(text)
    if not said:
        return ""
    task, status, summary, event = said
    if (status and WAITS_ON_ITS_OWN not in summary) or (not status and event.lstrip().startswith(EXPIRED)):
        return task
    return ""


def background(rows):
    """The background work the lines start and do not end, as [kind, id, when it started, until]:
    `until` is when a cron or a wakeup that runs once ends by itself, None for work that ends only
    when it is ended."""
    tools, work = {}, {}
    for row in rows:
        kind, at = row.get("type"), stamp(row)
        if row.get("isSidechain"):
            continue
        if kind == "assistant":
            for block in blocks(row):
                if block.get("type") == "tool_use":
                    tools[block.get("id")] = (block.get("name"), block.get("input") if isinstance(block.get("input"), dict) else {})
            continue
        if kind == "queue-operation":
            work.pop(ended(str(row.get("content") or "")), None)
            continue
        if kind == "attachment":
            work.pop(ended(str((row.get("attachment") or {}).get("prompt") or "")), None)
            continue
        if kind != "user":
            continue
        done = [b for b in blocks(row) if b.get("type") == "tool_result"]
        if not done:
            for block in blocks(row):
                work.pop(ended(str(block.get("text") or "")), None)
            continue
        name, given = tools.get(done[0].get("tool_use_id"), (None, {}))
        got = row.get("toolUseResult") if isinstance(row.get("toolUseResult"), dict) else {}
        if name == "Monitor" and got.get("taskId"):
            work[got["taskId"]] = ["monitor", got["taskId"], at, None]
        elif name == "Bash" and got.get("backgroundTaskId"):
            work[got["backgroundTaskId"]] = ["bash", got["backgroundTaskId"], at, None]
        elif name in ("Agent", "Task") and got.get("isAsync") and got.get("agentId"):
            work[got["agentId"]] = ["agent", got["agentId"], at, None]
        elif name == "Skill" and got.get("status") == "forked" and got.get("background") and got.get("agentId"):
            work[got["agentId"]] = ["agent", got["agentId"], at, None]
        elif name == "SendMessage" and got.get("resumedAgentId"):
            work[got["resumedAgentId"]] = ["agent", got["resumedAgentId"], at, None]
        elif name == "Workflow" and got.get("taskId"):
            work[got["taskId"]] = ["workflow", got["taskId"], at, None]
        elif name == "CronCreate" and got.get("id"):
            fires = got.get("nextFireAt")
            once = not got.get("recurring") and isinstance(fires, (int, float))
            work[got["id"]] = ["cron", got["id"], at, fires / 1000 if once else None]
        elif name == "CronDelete":
            work.pop(got.get("id") or given.get("id"), None)
        elif name == "TaskStop":
            work.pop(got.get("task_id") or given.get("task_id"), None)
        elif name == "ScheduleWakeup" and not done[0].get("is_error"):
            for key in [k for k, w in work.items() if w[0] == "wakeup"]:
                del work[key]  # one wakeup is pending at a time: a new one, or a stop, ends the last
            delay = given.get("delaySeconds")
            if not given.get("stop") and isinstance(delay, (int, float)) and at is not None:
                key = done[0].get("tool_use_id") or "wakeup"
                work[key] = ["wakeup", key, at, at + min(max(delay, WAKEUP[0]), WAKEUP[1])]
    return list(work.values())


def open_work(work, now):
    """The work of background() that is open at `now`."""
    return [w for w in work if w[3] is None or w[3] > now]


def calls(rows):
    """What the lines call by name, for a reader that has met the work itself: ({task id: call}, [call]),
    the calls that ran on as background work, by the id background() has for each, and those with no
    result yet, the oldest first. A call is {"tool", "title", "command", "at"}: `title` is what it says of
    itself (a command's or an agent's description, a workflow's or a skill's name; "" for nothing),
    `command` a Bash command's text, `at` when it was made. A subagent's own transcript reads the same. A
    call the user interrupted, or one the model wrote another message after, is over though its result
    was never written."""
    tasks, running = {}, {}
    for row in rows:
        kind = row.get("type")
        if kind == "call-started" and row.get("toolUseId"):  # written as it starts, before the message that makes it
            running.setdefault(row["toolUseId"], [None, call(row.get("name"), row.get("input"), stamp(row))])
        elif kind == "assistant":
            message = (row.get("message") if isinstance(row.get("message"), dict) else {}).get("id")
            running = {k: v for k, v in running.items() if None in (v[0], message) or v[0] == message}
            for block in blocks(row):
                if block.get("type") == "tool_use":
                    running[block.get("id")] = [message, call(block.get("name"), block.get("input"), stamp(row))]
        elif kind == "user":
            done = [b for b in blocks(row) if b.get("type") == "tool_result"]
            if not done and any(str(b.get("text") or "").startswith(INTERRUPTED) for b in blocks(row)):
                running = {}
            of = [running.pop(b.get("tool_use_id"), None) for b in done]
            got = row.get("toolUseResult") if isinstance(row.get("toolUseResult"), dict) else {}
            task = got.get("backgroundTaskId") or got.get("agentId") or got.get("resumedAgentId") or got.get("taskId")
            if of and of[0] and task:  # an agent a message took up again keeps the title it was started with
                tasks.setdefault(task, {**of[0][1], "title": of[0][1]["title"] or str(got.get("workflowName") or "")})
    return tasks, [v[1] for v in running.values()]


def call(tool, given, at):
    given = given if isinstance(given, dict) else {}
    title = next((given[k] for k in ("description", "name", "skill", "summary") if isinstance(given.get(k), str) and given[k].strip()), "")
    return {"tool": tool, "title": title, "command": str(given.get("command") or ""), "at": at}


def look(path, start, cache):
    """{"line": the last line of the newest real reply, "work": background()} of the transcript at `path`
    since `start`, kept in the JSON file `cache` by path, size, mtime, start and READER; None where the
    transcript cannot be read."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    cache, key = Path(cache), str(path)
    try:
        known = json.loads(cache.read_text())
        known = known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        known = {}
    hit = known.get(key)
    if isinstance(hit, dict) and [hit.get("size"), hit.get("mtime"), hit.get("start"), hit.get("reader")] == [
            stat.st_size, stat.st_mtime, start, READER]:
        return hit
    rows = since(path, start)
    now = time.time()
    found = {"size": stat.st_size, "mtime": stat.st_mtime, "start": start, "reader": READER, "read": now, "line": last_line(reply(rows)),
             "work": background(rows)}
    known = {k: v for k, v in known.items() if isinstance(v, dict) and now - (v.get("read") or 0) < KEEP}
    known[key] = found
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        fresh = cache.with_name(f".{cache.name}.{os.getpid()}")
        fresh.write_text(json.dumps(known))
        os.replace(fresh, cache)
    except OSError:
        pass
    return found
