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
                           record soon after it and no line of that session in answers.jsonl since
                           says the hook did not run
  listener.sock            where the listener serves
  answers.jsonl            one line per question that ended: when, whose, and how (`log`)

The hook publishes only while handoff.conf has a line `ask_listener=<who may answer>`, which no
command writes: a code requirement, as `codesign -R` takes one. Whoever answers a question consents
in the user's name, so the hook talks to one program only. It connects to the socket, asks the
system which process is on the other end (`peer`) and `codesign` whether that process meets the
requirement (`signed`), and reads or writes nothing before both have answered; no setting, variable
or flag skips that, and where there is no `codesign` nobody is trusted and the hook never connects.
Then `Channel` reads the listener's `hello`, sends `question` and takes its `answer`, of which only
the picks reach Claude Code (`decision`). Its `timeout` in hooks.json is TIMEOUT, 12 hours, where Claude Code's default is 600
seconds: a card lives as long as its question waits, a question waits for the user as long as they
stay out (the awake flag holds 12 hours), and Claude Code ends the hook at the timeout while the
terminal's dialog stays, so a shorter one would take the card away under a question still open.

Claude Code ends a waiting hook itself only on Escape, at the timeout and when it exits cleanly, so
the hook ends its own wait on everything else (`Question.look`), and removes its record on each."""
import contextlib
import hashlib
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

CONTRACT = 1  # raised when a key of a record, a stamp or a message is renamed or dropped, never for an added one
TIMEOUT = 43200
LISTENER = "ask_listener"  # the handoff.conf key that names who may answer; set by hand, never by `conf`
TOOL = "AskUserQuestion"
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
ASK = CLAUDE / "flowkit" / "ask"
PENDING, ASKED, SOCKET, LOG = ASK / "pending", ASK / "asked", ASK / "listener.sock", ASK / "answers.jsonl"
TAIL = 1 << 20  # bytes of the transcript's end read at the first look: the question and the text before it
SAID = 8000  # characters a record keeps of the text before the question
TICK = 0.25  # seconds between two looks
SETTLE = 1.0  # seconds the session's file must say the same before it is believed: it is rewritten in place
BLIND = 30  # seconds a hook waits that sees neither its question in the transcript nor the session waiting
STALE = 86400  # seconds after which a stamp goes
SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
CODESIGN = "/usr/bin/codesign"  # macOS's, by its full path: the PATH is the session's to set
CHECK = 10  # seconds codesign has for its verdict
RETRY = 2  # seconds between two tries to reach a listener: while nobody listens, and after a connection ended
GREET = 5  # seconds a listener has for its `hello` before the hook hangs up and tries again
UNNAMED = 1.0  # seconds after which `question` goes out without the question's tool_use_id
SEND = 1  # seconds a listener has to take a message
LINE = 1 << 20  # bytes of one message at most
APP = "app"  # how a question ended that a listener answered
PROBE = 2  # seconds `status` gives a listener to take its connection and to greet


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
    that finds a stamp, three seconds on no pending record of the same session and fingerprint,
    and no line of that session in the answer log since the stamp knows that the hook did not run
    and that its cards are off."""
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
    look; `events` is what its lines said so far, as `parse` reads a line (`events` above, unless
    another reader's is given)."""

    def __init__(self, path, parse=events):
        self.path, self.at, self.rest, self.events, self.parse = path, None, b"", [], parse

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
            self.events.extend(self.parse(line))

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


def peer(sock):
    """The process on the other end of a connected Unix socket, None where the system does not say.
    macOS names the process that last used that end (LOCAL_PEERPID), not the one that opened it, so
    a process that takes a connection over from the one that was checked shows at its next line."""
    if sys.platform != "darwin":
        return None
    try:
        return sock.getsockopt(0, 2) or None  # SOL_LOCAL, LOCAL_PEERPID
    except OSError:
        return None


def signed(pid, requirement):
    """Whether the running process `pid` meets a code requirement, as (verdict, codesign's words):
    True, False, or None when codesign gave no verdict (it is not there, did not start, did not end
    in CHECK seconds). The requirement is one argument of codesign's, never a line a shell reads."""
    try:
        out = subprocess.run([CODESIGN, "--verify", f"-R={requirement}", str(pid)], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=CHECK)
    except (OSError, subprocess.SubprocessError) as e:
        return None, " ".join(str(e).split())
    return out.returncode == 0, " ".join(out.stderr.split())


class Channel:
    """The hook's side of the listener's socket, for one question. A turn reaches the listener when
    no connection stands, checks who it is before a byte is read or written, reads its `hello`,
    sends `question` and hands back its `answer`. Whatever goes wrong ends the connection and
    nothing else: the question waits in the terminal as before, and the next try comes RETRY seconds
    on. A listener that is not the one handoff.conf names, that greets with another contract or
    that sends a line which is no message gets nothing more from this hook (`shunned`) until another
    process serves the socket."""

    def __init__(self, question, requirement):
        self.question, self.requirement = question, requirement
        self.off = not requirement or not os.path.exists(CODESIGN)  # nobody to trust: never connect
        self.sock, self.pid, self.shunned, self.again = None, None, None, 0
        self.rest, self.since, self.greeted, self.asked = b"", 0, False, False

    def close(self, shun=False):
        if shun:
            self.shunned = self.pid
        if self.sock is not None:
            with contextlib.suppress(OSError):
                self.sock.close()
        self.sock, self.rest, self.greeted, self.asked = None, b"", False, False

    def connect(self):
        """A connection to a listener that passed the check, or none."""
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(SEND)
        try:
            sock.connect(str(SOCKET))
        except OSError as e:
            sock.close()  # nobody listens, or not now; a path too long for a socket (no errno) stays too long
            self.off = e.errno is None and not isinstance(e, socket.timeout)
            return
        self.sock, self.pid, self.since = sock, peer(sock), time.time()
        if self.pid is None or self.pid == self.shunned:
            return self.close()
        passes = signed(self.pid, self.requirement)[0]
        who = peer(sock)
        if passes and who is None:
            return self.close()  # the end went away while it was checked: nobody to blame, the next try checks again
        if not passes or who != self.pid:
            self.close(shun=passes is not None)  # no verdict is no refusal: the next try asks again

    def send(self, message):
        """One message, whole: True when it went. A listener that does not take it in SEND seconds
        loses the connection. Signals wait meanwhile, so that the withdrawal a signal sends never
        lands inside another line."""
        if self.sock is None or peer(self.sock) != self.pid:
            self.close()
            return False
        held = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        try:
            self.sock.sendall((json.dumps(message) + "\n").encode())
            return True
        except OSError:
            self.close()
            return False
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, held)

    def read(self):
        """The messages that arrived. The listener's end of the connection, a process other than the
        checked one on it and a line that is no JSON object each end the connection. So does an end
        that is gone once its lines are read: the system no longer says who wrote them, so they are
        dropped, an `answer` too, and the checked process is not blamed for them."""
        try:
            chunk = self.sock.recv(1 << 16)
        except OSError:
            chunk = b""
        if not chunk:
            self.close()  # the listener hung up or is gone: its next run gets the question again
            return []
        *lines, rest = (self.rest + chunk).split(b"\n")
        found = []
        for raw in lines:
            try:
                found.append(json.loads(raw))
            except (ValueError, RecursionError):
                found.append(None)
        who = peer(self.sock)
        if who is None:
            self.close()  # the next connection gets the question again
            return []
        if who != self.pid or len(rest) > LINE or not all(isinstance(m, dict) for m in found):
            self.close(shun=True)
            return []
        self.rest = rest
        return found

    def turn(self, seconds):
        """One step of the wait, `seconds` long unless a line arrives sooner. Returns the listener's
        `answer` to this question, or None."""
        now, record = time.time(), self.question.record
        if self.sock is None and not self.off and now >= self.again:
            self.again = now + RETRY
            self.connect()
        if self.sock is None:
            time.sleep(seconds)
            return None
        if not self.greeted and now - self.since >= GREET:
            self.close()
            return None
        try:
            ready = select.select([self.sock], [], [], seconds)[0]
        except (OSError, ValueError):
            ready = [self.sock]  # the read says what is wrong with it
        for message in self.read() if ready else []:
            kind = message.get("type")
            if not self.greeted:
                if kind == "hello" and message.get("contract") != CONTRACT:
                    self.close(shun=True)  # a listener on another contract gets no question
                    return None
                self.greeted = kind == "hello"
            elif kind == "answer" and self.asked and message.get("nonce") == record["nonce"]:
                return message
        if self.greeted and not self.asked and (record["tool_use_id"] or time.time() - self.question.started >= UNNAMED):
            self.asked = self.send(question_message(record, self.question.questions))
        return None

    def withdraw(self, reason):
        """Tell the listener that its card is gone, when this connection gave it one, and hang up."""
        if self.asked:
            self.send({"type": "withdraw", "nonce": self.question.record["nonce"], "reason": reason})
        self.close()


def log(record, how):
    """The answer log's line for a question that ended: when, whose it was and how it ended. APP
    says that the hook printed a listener's answer as its decision, not that this answer counted:
    Claude Code takes the first decision it gets, and the hook cannot see whether an answer typed
    in the terminal at the same moment came first."""
    entry = {"contract": CONTRACT, "at": round(time.time(), 3), "how": how,
             **{key: record[key] for key in ("session_id", "agent_id", "tool_use_id", "nonce")}}
    with contextlib.suppress(OSError):
        ASK.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(entry) + "\n").encode())
        finally:
            os.close(fd)


def answers(since=None):
    """The answer log counted, from `since` on (seconds since 1970) or all of it: the questions
    answered through the listener (`app`), those answered in the terminal (`terminal`: the wait
    ended as `answered`), and the rest by the reason their wait ended (`other`)."""
    found = {"app": 0, "terminal": 0, "other": {}}
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            entry = json.loads(line)
            at, how = float(entry["at"]), str(entry["how"])
        except (ValueError, KeyError, TypeError):
            continue
        if since is not None and at < since:
            continue
        if how in (APP, "answered"):
            found["app" if how == APP else "terminal"] += 1
        else:
            found["other"][how] = found["other"].get(how, 0) + 1
    return found


def wait(data, session_file, requirement):
    """Publish a question and wait until it is over; returns how it ended: a reason of
    `Question.look`, APP when the listener that meets `requirement` answered it (its decision is
    printed, the hook's whole output), or `refused` when that answer did not fit the questions. A
    signal ends the wait at once as `terminated` (Claude Code sends SIGTERM on Escape, at the hook's
    timeout and when it exits). The record goes on every way out, the listener hears `withdraw` on
    every one but its own answer applied, and the answer log gets its line: one, since a wait that
    is over hears no signal (Escape brings a result in the transcript and a SIGTERM behind it)."""
    question = Question(data, session_file)
    channel = Channel(question, requirement)

    def deaf():
        for sig in SIGNALS:
            signal.signal(sig, signal.SIG_IGN)

    def over(*_):
        deaf()
        channel.withdraw("terminated")
        question.withdraw()
        log(question.record, "terminated")
        os._exit(0)

    for sig in SIGNALS:
        signal.signal(sig, over)
    try:
        sweep()
        question.publish()
        why = found = None
        while not why:
            why = question.look()
            answer = None if why else channel.turn(TICK)
            if answer:
                found = decision(data["tool_input"], answer.get("answers"))
                why = APP if found else "refused"
        deaf()  # the decision goes out whole, and no second ending after this one
        if found:
            print(json.dumps(found), flush=True)
        else:
            channel.withdraw(why)
        log(question.record, why)
        return why
    finally:
        channel.close()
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


def pending():
    """The questions that wait now: the pending records whose hook still runs, oldest first."""
    found = []
    try:
        files = [f for f in PENDING.iterdir() if f.suffix == ".json" and not f.name.startswith(".")]
    except OSError:
        files = []
    for f in files:
        try:
            record = json.loads(f.read_text())
            if alive(int(record["hook_pid"])):
                found.append((float(record["started"]), record["nonce"], record))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return [record for _, _, record in sorted(found, key=lambda entry: entry[:2])]


def status(requirement, conf):
    """What `flowkit-ask status` prints, as (lines, whether a listener can answer a question now):
    the steps a hook takes, one line each, up to the first that fails, which the last line names.
    It asks nothing of the listener: it connects, checks who listens as a hook does, reads the
    `hello` and hangs up."""
    lines = []

    def off(why):
        return [*lines, f"cards: off: {why}"], False

    if not requirement:
        return off(f"no line {LISTENER}=<code requirement> in {conf} (it is written by hand: no command sets it)")
    lines.append(f"{LISTENER}: {requirement}")
    if not os.path.exists(CODESIGN):
        return off(f"no {CODESIGN} on this system: nobody who listens can be checked, so nobody is trusted")
    lines.append(f"socket: {SOCKET}")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(PROBE)
    try:
        try:
            sock.connect(str(SOCKET))
        except OSError as e:
            return off(f"nobody listens on the socket ({e.strerror or e})")
        pid = peer(sock)
        passes, words = signed(pid, requirement) if pid else (None, "the system does not say who listens")
        if not passes or peer(sock) != pid:
            what = "does not meet the requirement" if passes is False else "could not be checked"
            return off(f"the listener (process {pid}) {what}" + (f": {words}" if words else ""))
        try:
            with sock.makefile("rb") as said:
                hello = json.loads(said.readline(LINE))
        except (OSError, ValueError, RecursionError):
            hello = None
        if not isinstance(hello, dict) or hello.get("type") != "hello":
            return off(f"the listener (process {pid}) meets the requirement and did not greet in {PROBE} seconds")
        if hello.get("contract") != CONTRACT:
            return off(f"the listener is on contract {hello.get('contract')}, this plugin on contract {CONTRACT}")
        lines.append(f"listener: process {pid} meets the requirement and greets as {hello.get('app')} "
                     f"{hello.get('version')}, contract {CONTRACT}")
    finally:
        sock.close()
    return [*lines, f"questions waiting: {len(pending())}", "cards: on"], True


def version(handoff, listener):
    """What `flowkit-ask version --json` prints: the plugin's version, and of the answer channel its
    contract, where it lives and whether a listener is configured."""
    return {"handoff": handoff, "ask": {"contract": CONTRACT, "listener": bool(listener), "dir": str(ASK),
                                         "socket": str(SOCKET), "timeout": TIMEOUT}}
