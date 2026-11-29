"""The answer channel: a question a session asks, published so that a listener outside the terminal
(an app that draws it as a card) can show it and, over a socket of its own, answer it. handoff.py
wires it in: the plugin's PermissionRequest hook (`handoff.py answer-hook`), the question gate's
stamp, and `flowkit-ask version`. Experimental: docs/ask.md is its contract, and none of it is a
stable seam yet.

Under ~/.claude/flowkit/ask/ (CLAUDE_CONFIG_DIR's when that is set), readable by the user alone:

  pending/<nonce>.json     one question that waits: written when the hook starts, completed with the
                           question's tool_use_id once the transcript shows it, removed when the hook
                           ends, whichever way it ends
  asked/<session id>.json  the gate's stamp of a session's last question: a stamp with no pending
                           record soon after it says the hook did not run
  listener.sock            where the listener serves

The hook publishes only while handoff.conf has a line `ask_listener=<who may answer>`, which no
command writes. Its `timeout` in hooks.json is TIMEOUT, 12 hours, where Claude Code's default is 600
seconds: a card lives as long as its question waits, a question waits for the user as long as they
stay out (the awake flag holds 12 hours), and Claude Code ends the hook at the timeout while the
terminal's dialog stays, so a shorter one would take the card away under a question still open.

Claude Code ends a waiting hook itself only on Escape, at the timeout and when it exits cleanly, so
the hook ends its own wait on everything else (`Question.look`), and removes its record on each."""
import contextlib
import hashlib
import json
import os
import signal
import time
from pathlib import Path

CONTRACT = 1  # raised when a key of a record, a stamp or a message is renamed or dropped, never for an added one
TIMEOUT = 43200
LISTENER = "ask_listener"  # the handoff.conf key that names who may answer; set by hand, never by `conf`
TOOL = "AskUserQuestion"
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
ASK = CLAUDE / "flowkit" / "ask"
PENDING, ASKED, SOCKET = ASK / "pending", ASK / "asked", ASK / "listener.sock"
TAIL = 1 << 20  # bytes of the transcript's end read at the first look: the question and the text before it
SAID = 8000  # characters a record keeps of the text before the question
TICK = 0.25  # seconds between two looks
SETTLE = 1.0  # seconds the session's file must say the same before it is believed: it is rewritten in place
BLIND = 30  # seconds a hook waits that sees neither its question in the transcript nor the session waiting
STALE = 86400  # seconds after which a stamp goes
SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def digest(questions):
    """A question's fingerprint: the same questions give the same string in the stamp, the record
    and the socket's message. A reader compares it and never computes it."""
    text = json.dumps(questions, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def put(path, obj):
    """Write a file whole, for its owner's eyes: a reader never sees half of one."""
    for folder in (ASK, path.parent):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(obj, f)
        os.replace(fresh, path)
    except BaseException:
        drop(fresh)
        raise


def drop(path):
    with contextlib.suppress(OSError):
        path.unlink()


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def stamp(data):
    """The question gate's stamp of a question it let through (its PreToolUse input): the tripwire.
    Claude Code's docs do not promise the PermissionRequest event for a question, so a listener
    that finds a stamp and, three seconds on, no pending record of the same session and
    fingerprint knows that the hook did not run and that its cards are off."""
    put(ASKED / f"{data['session_id']}.json", {
        "contract": CONTRACT, "session_id": data["session_id"], "tool_use_id": data.get("tool_use_id"),
        "questions_hash": digest((data.get("tool_input") or {}).get("questions")), "at": round(time.time(), 3)})


def sweep():
    """What an earlier hook left: the record of one that was killed outright, a file half written
    at that moment, a stamp STALE seconds old."""
    now = time.time()
    for folder in (PENDING, ASKED):
        try:
            files = list(folder.iterdir())
        except OSError:
            continue
        for f in files:
            try:
                age = now - f.stat().st_mtime
                if f.name.startswith("."):
                    gone = age > 60
                elif folder == ASKED:
                    gone = age > STALE
                else:
                    gone = not alive(int(json.loads(f.read_text())["hook_pid"]))
            except (OSError, ValueError, KeyError, TypeError):
                gone = True
            if gone:
                drop(f)


def events(line):
    """What a transcript line says that a waiting question cares about: text the session wrote
    ("text", str), a question it asked ("ask", id, questions), another tool's call ("tool",), a
    tool's result ("result", id, is_error) and a prompt ("prompt",)."""
    try:
        entry = json.loads(line)
        kind, content = entry["type"], entry["message"]["content"]
    except (ValueError, KeyError, TypeError):
        return []
    if kind not in ("assistant", "user") or entry.get("isMeta"):
        return []
    if isinstance(content, str):
        return [("prompt",)] if kind == "user" else [("text", content)]
    found = []
    for block in content if isinstance(content, list) else []:
        what = block.get("type") if isinstance(block, dict) else None
        if kind == "assistant" and what == "text":
            found.append(("text", str(block.get("text") or "")))
        elif kind == "assistant" and what == "tool_use":
            asked = block.get("name") == TOOL and isinstance(block.get("input"), dict)
            found.append(("ask", block.get("id"), block["input"].get("questions")) if asked else ("tool",))
        elif kind == "user" and what == "tool_result":
            found.append(("result", block.get("tool_use_id"), bool(block.get("is_error"))))
        elif kind == "user" and what == "text":
            found.append(("prompt",))
    return found


class Transcript:
    """A session's transcript, read forward as it grows from TAIL bytes before its end at the first
    look; `events` is what its lines said so far."""

    def __init__(self, path):
        self.path, self.at, self.rest, self.events = path, None, b"", []

    def read(self):
        try:
            with open(self.path, "rb") as f:
                if self.at is None:
                    self.at = max(0, f.seek(0, os.SEEK_END) - TAIL)
                    f.seek(self.at)
                    if self.at:
                        f.readline()  # the rest of a line the cut went through
                        self.at = f.tell()
                f.seek(self.at)
                chunk = f.read()
        except (OSError, TypeError, ValueError):
            return
        self.at += len(chunk)
        *lines, self.rest = (self.rest + chunk).split(b"\n")
        for line in lines:
            self.events.extend(events(line))

    def find(self, questions):
        """Where these questions were asked, as (index, tool_use_id): their last call that has no
        result yet, since the same questions asked earlier are answered already. None until the
        transcript has it, a quarter of a second after the hook starts."""
        done = {e[1] for e in self.events if e[0] == "result"}
        for at in range(len(self.events) - 1, -1, -1):
            e = self.events[at]
            if e[0] == "ask" and e[1] and e[1] not in done and e[2] == questions:
                return at, e[1]
        return None

    def said(self, upto):
        """The text the session wrote before the event at `upto`: its last run of text in this turn,
        of which the last SAID characters are kept, from the start of a line."""
        texts = []
        for e in reversed(self.events[:upto]):
            if e[0] == "text":
                texts.append(e[1].strip())
            elif e[0] == "prompt" or texts:
                break
        text = "\n\n".join(t for t in reversed(texts) if t)
        if len(text) > SAID:
            text = text[-SAID:]
            text = text[text.find("\n") + 1:]
        return text or None

    def result(self, tool_use_id):
        """How a question ended in the terminal: `answered`, `dismissed` (Escape, "Chat about this"),
        or None while it has no result."""
        for e in self.events:
            if e[0] == "result" and e[1] == tool_use_id:
                return "dismissed" if e[2] else "answered"
        return None


def claude_pid(sid, session_file):
    """The Claude Code process of this session: $CLAUDE_PID, else this hook's parent, when the file
    of that pid under sessions/ is this session's; None when neither is."""
    for pid in (os.environ.get("CLAUDE_PID", ""), str(os.getppid())):
        if pid.isdigit() and session_file(pid, sid):
            return int(pid)
    return None


class Question:
    """One question's wait: its pending record, and the look that says whether the wait is over.
    `session_file(pid, sid)` reads the file Claude Code keeps of a session, {} when it is not that
    session's."""

    def __init__(self, data, session_file):
        self.sid, self.questions = data["session_id"], data["tool_input"]["questions"]
        self.session_file, self.transcript = session_file, Transcript(data.get("transcript_path"))
        self.parent, self.pid = os.getppid(), claude_pid(self.sid, session_file)
        self.started, self.waited, self.why, self.since = time.time(), False, None, 0
        self.record = {
            "contract": CONTRACT, "nonce": os.urandom(16).hex(), "session_id": self.sid,
            "agent_id": data.get("agent_id"), "tool_use_id": None, "questions_hash": digest(self.questions),
            "hook_pid": os.getpid(), "session_pid": self.pid, "started": round(self.started, 3), "said": None}
        self.path = PENDING / f"{self.record['nonce']}.json"

    def locate(self):
        """Read on in the transcript; True when the record learned its tool_use_id from it."""
        self.transcript.read()
        found = None if self.record["tool_use_id"] else self.transcript.find(self.questions)
        if found:
            self.record.update(tool_use_id=found[1], said=self.transcript.said(found[0]))
        return bool(found)

    def publish(self):
        if not self.locate():
            self.record["said"] = self.transcript.said(len(self.transcript.events))
        put(self.path, self.record)

    def withdraw(self):
        drop(self.path)

    def look(self):
        """Why the wait is over, or None while the question waits:

          orphaned      this hook's parent is gone: Claude Code was killed, and nothing else ends the hook
          answered      the transcript has the question's result: it was answered in the terminal
          dismissed     that result is an error: Escape, or "Chat about this"
          session-gone  the session's process is gone, or its file is no longer this session's
          moved-on      the session's file said `waiting` and no longer does, with no result seen
          unseen        BLIND seconds in, neither the question in the transcript nor a waiting
                        session: this hook cannot tell when its question ends"""
        if os.getppid() != self.parent:
            return "orphaned"
        if self.locate():
            put(self.path, self.record)
        how = self.record["tool_use_id"] and self.transcript.result(self.record["tool_use_id"])
        if how:
            return how
        now = time.time()
        if self.pid:
            if not alive(self.pid):
                return "session-gone"
            status = self.session_file(self.pid, self.sid).get("status")
            if status == "waiting":
                self.waited, why = True, None
            elif status:
                why = "moved-on" if self.waited else None
            else:
                why = "session-gone"
            if why != self.why:
                self.why, self.since = why, now
            if why and now - self.since >= SETTLE:
                return why
        if not self.waited and not self.record["tool_use_id"] and now - self.started >= BLIND:
            return "unseen"
        return None


def wait(data, session_file):
    """Publish a question and wait until it is over; returns why (`Question.look`). A signal ends it
    at once (Claude Code sends SIGTERM on Escape, at the hook's timeout and when it exits), and the
    record goes on every way out."""
    question = Question(data, session_file)

    def over(*_):
        question.withdraw()
        os._exit(0)

    for sig in SIGNALS:
        signal.signal(sig, over)
    try:
        sweep()
        question.publish()
        while True:
            why = question.look()
            if why:
                return why
            time.sleep(TICK)
    finally:
        question.withdraw()


def question_message(record, questions):
    """The socket's `question`: the pending record and the questions themselves, so that a card is
    drawn from the connection its answer goes back on, never from a file."""
    return {"type": "question", **record, "questions": questions}


def decision(tool_input, answers):
    """The hook's output that answers a question with the `answers` of the socket's `answer`
    ({question text: [what was picked or typed]}), or None when they do not fit the questions asked:
    every question once, one pick unless it is multiSelect. Only the answers are the listener's;
    the input is this hook's own, and several picks are joined as the terminal joins them."""
    questions = tool_input.get("questions")
    if not isinstance(answers, dict) or not isinstance(questions, list):
        return None
    texts = [q.get("question") if isinstance(q, dict) else None for q in questions]
    if None in texts or len(set(texts)) != len(texts) or set(answers) != set(texts):
        return None
    given = {}
    for q in questions:
        picks = answers[q["question"]]
        if (not isinstance(picks, list) or not picks or (len(picks) > 1 and not q.get("multiSelect"))
                or not all(isinstance(p, str) and p.strip() for p in picks)):
            return None
        given[q["question"]] = ", ".join(picks)
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {
        "behavior": "allow", "updatedInput": {**tool_input, "answers": given}}}}


def version(handoff, listener):
    """What `flowkit-ask version --json` prints: the plugin's version, and of the answer channel its
    contract, where it lives and whether a listener is configured."""
    return {"handoff": handoff, "ask": {"contract": CONTRACT, "listener": bool(listener), "dir": str(ASK),
                                         "socket": str(SOCKET), "timeout": TIMEOUT}}
