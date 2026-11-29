# The answer channel

A session that asks a question (the AskUserQuestion tool) shows a dialog in its terminal and waits.
The answer channel publishes that question, so that a listener outside the terminal, an app that
draws it as a card, can show it and answer it. This page is its contract: the files, the socket's
messages and the fixtures both sides test against.

**Experimental.** Nothing here is a stable seam yet: until a listener has shipped against it, a
release may change any of it, and the `handoff` README's notes will say so. Its version is the
`contract` number below, 1 today, raised when a key is renamed or dropped and never for a key that
is added: read past what you do not know.

**What is built.** The hook publishes a question, keeps its record true and withdraws it; the
question gate stamps each question. The hook's side of the socket (connecting, checking who
listens, applying an answer) is not built yet, so today every question is still answered in the
terminal. The messages below are fixed now so that a listener can be built beside it.

## Turning it on

The hook publishes only while `~/.config/flowkit/handoff.conf` has a line

```
ask_listener=<who may answer>
```

Whoever answers a question consents in the user's name, so the line is written by hand: `handoff.py
conf` refuses the key, and no skill sets it. Without the line the hook prints nothing and writes
nothing. `flowkit-ask version --json` says whether it is there:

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
half of one; ignore names that start with a dot).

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
`at` means the hook did not run: the listener's cards are off, and it should say so.

## The hook's wait

The hook runs as long as its question waits, up to `timeout` (12 hours); the terminal's dialog stays
usable the whole time, and the first answer wins. It stands aside at once, publishing nothing, while
the user is away (the away flag, [extending.md](extending.md#the-flag-files)) and has not just typed
to that session. It ends, and removes its record, for one of these reasons:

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

## The socket's messages

The listener serves a Unix stream socket at `socket`. The hook connects once per question and
checks who listens before it reads or writes. A message is one JSON object on one line, UTF-8,
ended by a newline; a line whose `type` is unknown is skipped.

1. The listener greets: **`hello`** with its `contract`, and `app` and `version` saying who it is.
   A listener on another contract gets no question.
2. The hook sends **`question`**: every key of the pending record, and `questions`, the tool's own
   list (`question`, `header`, `multiSelect`, and `options` with a `label`, a `description` and
   sometimes a `preview` each).
3. The listener may send **`answer`**: the `nonce`, and `answers`, an object with every question's
   text as a key and a list as its value: the labels picked, in the options' order, exactly one
   unless the question is `multiSelect`; or one string the user typed in place of an option. The
   hook checks it against the questions it was asked and hands Claude Code those answers and
   nothing else from the listener. An answer that fits ends the connection without a further
   message.
4. The hook may send **`withdraw`** at any time: the `nonce` and a `reason` from the table above.
   The card is gone; a reason the listener does not know means the same.

A listener that restarts loses its connections: the hooks that still wait connect again and send
their `question` again, with the same `nonce`.

## The fixtures

`plugins/handoff/tests/fixtures/ask/` holds one example of everything above, indented for reading:
`hook-input.json` and `transcript.jsonl` (what the hook is given), `pending.json`, `asked.json`,
`hello.json`, `question.json`, `answer.json`, `withdraw.json`, `decision.json` (what the hook prints
for that answer) and `version.json`. flowkit's tests (`tests/test_ask.py`) assert that the code
writes and reads exactly these; a listener's tests can replay the same files.
