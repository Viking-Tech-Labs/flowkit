# The answer channel

A session that asks a question (the AskUserQuestion tool) shows a dialog in its terminal and waits.
The answer channel publishes that question, so that a listener outside the terminal, an app that
draws it as a card, can show it and answer it. This page is its contract: the files, the socket's
messages, the commands and the fixtures both sides test against.

**Experimental.** Nothing here is a stable seam yet: until a listener has shipped against it, a
release may change any of it, and the `handoff` README's notes will say so. Its version is the
`contract` number below, 1 today, raised when a key is renamed or dropped and never for a key that
is added: read past what you do not know.

**What is built.** The hook's whole side: it publishes a question, keeps its record true and
withdraws it; it connects to the listener's socket, checks who listens, sends the question and
prints a fitting answer as its decision; the question gate stamps each question; the answer log
says how each question ended. No listener ships with flowkit, so until you run one every question
is answered in the terminal as before. The check of who listens needs macOS (`codesign`): on
another system the hook publishes and never connects.

## Turning it on

The hook publishes only while `~/.config/flowkit/handoff.conf` has a line

```
ask_listener=<who may answer>
```

Whoever answers a question consents in the user's name, so the line is written by hand: `handoff.py
conf` refuses the key, and no skill sets it. Its value is a code requirement, as `codesign -R`
takes one, that only the listener meets: its identifier and the team that signed it.

```
ask_listener=identifier "com.example.cards" and anchor apple generic and certificate leaf[subject.OU] = "A1B2C3D4E5"
```

Without the line the hook prints nothing and writes nothing. `flowkit-ask version --json` says
whether it is there:

```json
{"handoff": "0.19.0", "ask": {"contract": 1, "listener": true, "dir": "/Users/me/.claude/flowkit/ask",
                              "socket": "/Users/me/.claude/flowkit/ask/listener.sock", "timeout": 43200}}
```

`handoff` is the plugin's version; under `ask`, `contract` is this page's number, `listener` whether
the line is set, `dir` the folder below, `socket` where the listener serves and `timeout` the
seconds Claude Code lets the hook wait. `dir` follows `$CLAUDE_CONFIG_DIR`, so a login with a config
folder of its own has an answer channel of its own. Other parts of flowkit add keys of their own
beside `ask`.

## The files

All under `dir`, in folders only the user can read, every file written whole (a reader never sees
half of one; ignore names that start with a dot). A listener that starts before any hook ran makes
`dir` itself, with mode 0700: the hook leaves a folder that is there as it finds it.

### `pending/<nonce>.json`: a question that waits

Written when the hook starts, written again once it knows the question's `tool_use_id`, removed
when the hook ends, whichever way.

| Key | |
|---|---|
| `contract` | 1 |
| `nonce` | 32 hex digits, new for every run of the hook: the record's name, and the key of the socket's messages |
| `session_id` | the session that asks |
| `agent_id` | the subagent that asks, `null` for the session itself |
| `tool_use_id` | the question's call in the transcript; `null` for the first quarter of a second, and for good when the transcript never shows it |
| `questions_hash` | a fingerprint of the questions: equal strings mean the same questions. Compare it, never compute it |
| `hook_pid` | the hook's process: a record whose hook is gone is stale (the next hook's start removes it) |
| `session_pid` | the session's Claude Code process, `null` when the hook could not tell |
| `started` | when the hook started, seconds since 1970 with a fraction |
| `said` | what the session wrote before it asked: the last run of text in its turn, at most 8,000 characters (markdown), or `null` |

The questions themselves are not in the record. A file can be written by any process of the user,
so a card is drawn from the socket's `question`, on the connection its answer goes back on.

### `asked/<session id>.json`: the gate's stamp

Claude Code's documentation does not promise that the hook's event fires for a question. So the
question gate, which runs earlier on a documented event, stamps every question it lets through
while a listener is configured: `contract`, `session_id`, `tool_use_id`, `questions_hash` and `at`
(seconds since 1970). One file per session, replaced by its next question, removed after a day.

A stamp with no pending record of the same `session_id` and `questions_hash` three seconds after
`at` is the first look only, and a second look, at the answer log, follows it: a question answered
in the terminal inside those three seconds had a record that came and went. When the listener saw
no such record and `answers.jsonl` has no line of that `session_id` at or after `at` either, the
hook did not run: the listener's cards are off, and it should say so.

### `answers.jsonl`: the answer log

One line per question whose wait ended, appended when it ends, each a JSON object: `contract`, `at`
(when it ended, seconds since 1970), `how`, and the record's `session_id`, `agent_id`,
`tool_use_id` and `nonce`. `how` is `app` when the hook printed a listener's answer as its
decision, else the reason from the table below. Nothing trims the file. `flowkit-board thread` finds a task's
answered cards by it, and their words in the session's transcript (new in board 0.29.0).

`app` says what the hook did, not what Claude Code took. Claude Code applies the first decision it
gets, and the hook cannot see whether an answer typed in the terminal in the same instant came
first; then the log says `app` for a question the terminal answered. The other way round, a
question whose hook ended early (`refused`, `unseen`, `moved-on`) may still be answered in the
terminal, and the log has no line for that answer.

## The hook's wait

The hook runs as long as its question waits, up to `timeout` (12 hours); the terminal's dialog stays
usable the whole time, and the first answer wins. It stands aside at once, publishing nothing, while
the user is away (the away flag, [extending.md](extending.md#the-flag-files)) and has not just typed
to that session. A hook that already waits when the flag takes effect goes on: its question is
still open in the terminal, so its record stays true and a listener's answer still counts, and it
ends when the question does (in a tmux pane the away nudge ends the question with Escape, and the
hook with it). It ends, and removes its record, when a listener's answer was applied, or for one
of these reasons:

| Reason | |
|---|---|
| `answered` | the question was answered in the terminal |
| `dismissed` | it was dismissed there: Escape, or "Chat about this" |
| `terminated` | Claude Code ended the hook: Escape, the timeout, or the session exiting |
| `orphaned` | Claude Code was killed |
| `session-gone` | the session's process is gone |
| `moved-on` | the session no longer waits, and the transcript does not say how the question ended |
| `unseen` | the hook could see neither the question in the transcript nor the session waiting, and gave up after 30 seconds |
| `refused` | the listener's answer did not fit the questions |

The hook is the plugin's only one on PermissionRequest, so it also runs for the permission prompt
of every other tool. Such a prompt is never published and is no part of this contract: the hook
ends at once and prints nothing, unless the night gate is on (`permission_gate=on`, the `handoff`
README's "The night gate"), which denies it while the user is away.

## Who listens

The listener serves a Unix stream socket at `socket`. Each waiting hook connects to it, and before
it reads or writes a byte it checks who is on the other end: it asks the system for that process
(`LOCAL_PEERPID`) and runs `codesign --verify -R=<the ask_listener value> <pid>`, the value passed
as one argument. A process that does not meet the requirement hears nothing and is read nothing
from: the hook hangs up, and says and reads nothing on the socket until another process serves it
(it still connects, to ask the system who does). No setting, environment variable or flag skips
the check.

Three things follow for a listener:

- **One process serves the socket.** macOS names the process that last used the listener's end of a
  connection, and the hook asks again at every line it reads and before every line it writes. The
  process that accepts, reads and writes must be the one the requirement names, not a helper of it.
- **A listener replaced on disk while it runs does not pass** (`codesign` compares the running code
  with its file) until it is started again. An installer that quits, swaps and relaunches is fine.
- **A connection may bring no question.** `flowkit-ask status` connects, checks, reads the `hello`
  and hangs up.

What the check is worth: it keeps a session, a script or another app from answering a question by
serving the socket, and a file from being taken for an answer. The process is checked once per
connection, and after that only its process id is compared, for as long as the connection stands.
So it is no boundary against a program that already runs as the user and sets out to defeat it;
such a program can also type into the session's terminal, and it can write the `ask_listener` line
itself.

## The socket's messages

A message is one JSON object on one line, UTF-8, ended by a newline, at most 1 MiB; a line whose
`type` is unknown is skipped. A line that is no JSON object ends the connection, and the process
that wrote it gets nothing more of this question, unless its end was gone by the time the hook had
read the line: then the system no longer says who wrote it, and the hook's next connection brings
the question again.

1. The listener greets: **`hello`** with its `contract`, and `app` and `version` saying who it is.
   A listener on another contract gets no question, and one that has not greeted after 5 seconds is
   hung up on and tried again.
2. The hook sends **`question`**: every key of the pending record, and `questions`, the tool's own
   list (`question`, `header`, `multiSelect`, and `options` with a `label`, a `description` and
   sometimes a `preview` each). It goes out once per connection, as soon as the record has its
   `tool_use_id`, or a second after the hook's start without one (the pending record still learns
   it later).
3. The listener may send **`answer`**: the `nonce`, and `answers`, an object with every question's
   text as a key and a list as its value: the labels picked, in the options' order, exactly one
   unless the question is `multiSelect`; or one string the user typed in place of an option. The
   hook checks that every question's text is a key and that no other key is there, each with a
   list that is not empty, of strings that are not blank (a typed answer of spaces only is none),
   one unless the question is `multiSelect`; the labels and their order are the listener's to
   get right. Questions that share a text cannot be told apart by their key, so no `answer` fits
   them and they stay the terminal's. The hook hands Claude Code those answers and nothing else
   from the listener. An answer that fits ends the connection without a further message. One that
   does not fit is not applied: the hook sends `withdraw` with the reason `refused` and ends, and
   the question stays the terminal's. A listener keeps its connection open after `answer` until
   the hook ends it: the hook asks the system who wrote a line once it has read it, and of an end
   that is gone the system says nothing. So an `answer` followed by the listener's own close may
   not be applied: it is when the hook read it before the close landed, and when it is not, the
   question comes again. An `answer` with another `nonce`, or one that is read before the
   `question` went out, is skipped.
4. The hook may send **`withdraw`** at any time: the `nonce` and a `reason` from the table above.
   The card is gone; a reason the listener does not know means the same. It is sent on every
   ending but an applied answer, to the listener that was sent the `question`.

A connection that ends takes its card with it, with or without `withdraw`: a hook that is killed
outright sends none, and neither does a signal in the instant after the `question` went out. A hook
that still waits sends its `question` again on its next connection, as below.

While nobody listens, a waiting hook tries the socket again every 2 seconds. A listener that
restarts loses its connections: the hooks that still wait connect again, check it again and send
their `question` again, with the same `nonce`. A listener that does not take a message within a
second loses the connection the same way.

## The commands

`flowkit-ask` is on the `PATH` of a session's Bash tool, and in `~/.local/bin` once the tmux kit or
the timer is set up ([extending.md](extending.md#where-the-commands-are)). No command answers a
question.

| Command | |
|---|---|
| `flowkit-ask version [--json]` | the plugin's version and the channel's contract, as above |
| `flowkit-ask status` | whether a listener can answer a question now: the steps a hook takes, one line each (the `ask_listener` line, the socket, who listens and whether it meets the requirement, its `hello`), ending in `cards: on`, or at the first step that fails in `cards: off: <why>`. Exit 0 when on, 1 when off. The lines are for reading: their wording is not part of the contract |
| `flowkit-ask list [--json]` | the questions that wait now: `{"contract": 1, "pending": [...]}`, the pending records whose hook still runs, oldest first. Without `--json`, a line each: when it started, the session, the `tool_use_id` |
| `flowkit-ask answers [--since <YYYY-MM-DD>] [--json]` | the answer log counted, from that day's start (local time) or all of it: `{"contract": 1, "since": "2026-01-31", "app": 9, "terminal": 4, "other": {"dismissed": 1}}`. `app` and `terminal` are the questions that ended as `app` and as `answered`; `other` has the rest by reason |

## The fixtures

`plugins/handoff/tests/fixtures/ask/` holds one example of everything above, indented for reading:
`hook-input.json` and `transcript.jsonl` (what the hook is given), `pending.json`, `asked.json`,
`hello.json`, `question.json`, `answer.json`, `withdraw.json`, `decision.json` (what the hook prints
for that answer), `version.json` and `list.json`. flowkit's tests (`tests/test_ask.py`) assert that
the code writes and reads exactly these; a listener's tests can replay the same files.
