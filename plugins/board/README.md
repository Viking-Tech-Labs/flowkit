# board

A live board of your story chains. `/board` opens a Pane with one card per story: what runs, what
needs you, what has **stalled**, what is done, the FOR ME steps you tick off, and the merge-request
links. It refreshes every few seconds while it is open. `/where` and `/forme` print the same facts
as text, with no model turn.

Install with `claude plugin install board@flowkit`, then `/reload-plugins` or a new session, then
`/board`. It reads the story files that [`handoff`](../handoff/README.md) writes, so it is most
useful with that plugin; a file in the same format from anywhere else works too.

## What a card says

| Card | Meant when |
|---|---|
| **NEEDS YOU** | a session of the story waits on you (a question, a permission), or a pane of its tab sits at a start-up prompt (`parked at a start-up prompt: <its first line>`: no session exists yet, so none is listed), or the last close left a launch pending (`Next: pending <name>`, until `flowkit-start discard` ends it with a `> discarded <name>` line below that close) or a free-text `Next:` |
| **STALLED** | no session of the story is working or waiting, and a session any close promised (`Next: started …`) never wrote its own close: it never came up, ended, or sits idle at its prompt. A new session gets 10 minutes to come up first; a stalled story nobody touches for seven days folds into the "more" line. New in 0.17.0: a close of that session in another story, written at or after the minute of the story's newest close that promised it (of its launch, in a story with no close yet), counts too: a launch whose brief filed its close elsewhere. New in 0.20.0: a session launched into the story that still runs and sits idle with no close since its launch (below) stalls it too, a final report above that launch notwithstanding |
| **running** | a session of the story is working, or the promised or launched one is still starting, or the last close queued its successor (`Next: queued <name>`: it waits for a slot, not for you, until a session of that name comes up; one that then ends without a close stalls the story), or a watch of the story is open (`watching <name>`: a script polls a pipeline and no session waits, see "Watches") |
| **done** | a `## Final report` newer than the last close (not one asked early) while no session launched since runs, or the last close says `Next: none` with nothing working, or every launch it left pending was discarded (`launch discarded: <names>`; new in 0.4.0), or the sessions it started closed in another story (`closed in <stories>`; new in 0.17.0) |

A story's sessions are the names in its file: every close's section name and every name a `Next:`
line gives (new in 0.20.0, each of a close's `Next:` lines, for its own kind: before, a close
with two kept its last), plus `<story>-report`, and (new in 0.20.0, in a file with closes too)
every name a `> launched` line gives. A session named in several stories belongs to the one whose
newest section or `> launched` line names it; a `Next:` line newer than its newest `> launched`
line does not take it away (that is a launcher's close, in its own story, naming what
`flowkit-spawn` started for another). A session a close promised that runs as another story's
owes the close nothing meanwhile (`<name> runs in <story>`, running). Sessions idle at their prompt do not hold a story
open, but for one launched into it (new in 0.20.0, decision 195 of the app's feedback): while a
session the newest `> launched` line of its name started runs, with no close of its name at or
after that line's minute, no `> discarded` line of its name below it and no close in another
story since, the story reads by it (running, needs you, or stalled once it sits idle past the
10 minutes), whatever its last section says, a final report too; once it has ended, the story
reads as its sections say, and one that is gone changes nothing. A session that belongs to no
story shows only when it needs you.

The FOR ME list is every close's steps, newest first, a step repeated in a later close folded into
that one. A final report cuts it (new in 0.6.0): the newest `## Final report`'s own list stands for
every section before it, and the steps of each section after it (a watch's, a fix's close) join
it. New in 0.17.0: a watch's section that a later watch's section of its name follows
lists none, since that later one is the watch added again (handoff's "Watches"), which took over
the start and the steps its end left you. Click a `[ ]`
or its text, press its number key while the Pane has the keyboard (`ctrl+x` then `tab`, or a
click, hands it over), or Tab to it and press Enter: the tick is kept between sessions and shared
by every session that has the board open. A card with more than five steps lists the open ones;
its last line shows them all. Stories untouched for a week, and done ones after three days (unless
a step of theirs is still open), fold into one line that unfolds.

New in 0.24.0, with `handoff` 0.49.0: a step that holds a saved session's start (its last words are
`Starts: <session>`, the `handoff` README's "A to-do that holds a start") has `start <session>` beside
it while that session waits. One press runs `handoff`'s `flowkit-start done <key>`, which starts the
session and ticks the step. Under the step the Pane says what came in the way: a refusal, which leaves
the step open (you are marked away, uncommitted changes), or that the launch waits in the queue. An
effort above `xhigh` needs your own yes, which nothing inside a session can give: the Pane names the
line to run in a shell of your own. The start is noted as made by the session that shows the Pane. The
`[ ]` and the text tick alone, as before: they start nothing, and the session waits on with `start
<session>` still beside the ticked step.

New in 0.30.0, with `handoff` 0.55.0 (its README's "A to-do mid-run"): under a step that a running
session waits for the Pane says who, `<session> waits for this`, until it is ticked; the session is told
of the tick within a minute. A task's session that has sat at its prompt for ten minutes with nobody told
of it has a grey row in its card, `○ <session> · stopped 25m ago · <its last words>`, cut where the Pane
ends, in place of its name among the idle ones: the export's `stoppedAt` (below) says which sessions those
are. It changes no state and no count.

## What it reads

- `~/.claude/stories/<story>.md`: sections `## <session> · <YYYY-MM-DD HH:MM>` with their `Next:` lines
  (`started`, `spawned`, `queued`, `pending`, `watching` or `none`), the FOR ME block and any
  merge-request URL, the `> launched <name>` lines of `flowkit-spawn`, the `> discarded <name>` lines of `flowkit-start discard`, and (new in 0.10.0)
  the `> about` line of what the task is for, whose link is none of the story's. A story's name
  has no dot: a dotted name beside it (`<story>.tests.md`, a text a close wrote for you such as
  `<story>.reply.md`) is never read as a story, even when it quotes a close (new in 0.7.0).
- `~/.claude/stories/<story>.thread.jsonl`: the questions asked about the task and their replies, for the
  export and `flowkit-board thread` (new in 0.26.0).
- For `flowkit-board thread` alone (new in 0.29.0): `~/.claude/flowkit/ask/answers.jsonl`, `handoff`'s log of the
  questions that ended (`docs/ask.md`), and of the task's sessions that are in it the transcripts,
  `~/.claude/projects/*/<session id>.jsonl`; which sessions those are, the story file's `Session:` lines and
  `~/.claude/flowkit/sessions.json` say.
- For a drop from inside a session alone (new in 0.29.0): `~/.claude/sessions/<pid>.json` of the processes above
  the command (`ps`), `handoff`'s `~/.claude/flowkit/context/<session id>.json` and `~/.claude/flowkit/handovers.jsonl`,
  and, for who is a coordinator, `~/.claude/flowkit/sessions.json` and every `~/.claude/sessions/*.json`.
- `claude agents --json --all`: interactive sessions by `status`, background ones by `state`.
  Called only while the board is open.
- `~/.claude/session-stats/<session id>.json`, for the context and cost figures. The `handoff`
  status-line offer writes them; a session without the file shows without the numbers.

- `~/.claude/stories/<story>.tests.md`, when it exists: the story's test queue (below). The export
  reads every `*.tests.md`, one with no story file beside it too.
- `~/.claude/capacity/status.json`, when it exists: the [`handoff`](../handoff/README.md) capacity
  gate's snapshot, for the CAPACITY block and the open watches (below).
- `~/.claude/capacity/resources/<name>.json` and `~/.claude/capacity/queue/<id>.json` (new in 0.27.0, not yet stable), for the
  export alone: whose tests a held resource or a queued launch is for, where `status.json` does not say it, as one that a session
  running since before `handoff` 0.52.0 has written does not.
- `~/.claude/capacity/running.json` and `~/.claude/capacity/restore.json`, when they exist (new in
  0.14.0): `handoff`'s tick pass and `flowkit-capacity restore` (0.37.0) write them; with them
  Claude Code's own record of each busy session's process, `~/.claude/sessions/<pid>.json`, never a
  transcript. The Pane says `free, N watches only` beside a working session that only keeps
  watches, and, while sessions from before the restart are missing or a restore runs, a RESTORE
  line under CAPACITY: how many are missing (new in 0.19.0, by role once every one's is known:
  `3 sessions from before the restart missing (1 coordinator, 2 slices)`), how many in a tmux pane
  (and tried), whether `flowkit-capacity restore` can bring them back (new in 0.34.0, `--beside` with it for those put
  aside when tmux was started empty), and the last restore's run
  (new in 0.19.0, after one since the boot that declined, `restore_cmd declined at 10:02: <what it said>`
  in place of the last two). New in 0.19.0, while `handoff`'s hold after a restart holds the queue (0.41.0),
  the CAPACITY line says `restart hold until 10:15: 2 sessions from before the restart not back`,
  and its `next ~HH:MM` is no earlier than that; for it the board reads
  `~/.claude/capacity/restart-hold-off` too, which `flowkit-capacity restart-hold off` writes. To know
  the boot (once) and whether a run's worker lives, it asks the system (`sysctl kern.boottime`,
  `/proc/stat`, `kill -0`) while either file is there.
- `~/.claude/capacity/restart-reasons.json`, when it exists (new in 0.32.0), for the export alone: why this machine needs a
  restart, as `handoff`'s tick pass last wrote it (0.57.0).
- `~/.claude/flowkit/parked.json`, when it exists: the panes the `handoff` tmux kit found parked
  at a start-up prompt (its README's "Start-up prompts"), by story. The kit rewrites the file
  every few seconds while a pane waits and removes it after, so the card goes back once the
  prompt is answered; a file older than five minutes is ignored.
- `~/.claude/flowkit/board-ticks.json`, when it exists: the FOR ME ticks (below, "`flowkit-board tick`
  and `untick`: the ticks' file").
- `~/.claude/flowkit/waiting/*.json` (new in 0.24.0): the saved sessions that wait for your start, as
  `handoff`'s closes leave them, and whether each one's saved prompt is still there.
- `~/.claude/flowkit/stopped/<session id>.json` (new in 0.30.0): since when a session sits at its prompt,
  and its last words, as `handoff`'s Stop hook leaves them. For a session with such a file the Pane reads
  the export's `~/.claude/flowkit/retry/` and `refused/` records of it too, and who has a role from
  `~/.claude/flowkit/sessions.json`.

The Pane writes one thing, a tick, and that through `flowkit-board tick` and `untick`, and once the
carry through `flowkit-board carry` (the same section); `start <session>` runs `flowkit-start done`, the
copy in `~/.local/bin` or the installed `handoff`'s own. For this release it keeps a copy
of the ticks in the plugin's own store too (the same section says why).

## The test queue

What you can test now, and when the rest will be ready, kept by whoever runs the story (a
`coordinate` coordinator, or any session or script) beside the story file as
`~/.claude/stories/<story>.tests.md`. Plain text, one line per item, five fields between ` · `,
then any notes and the gate:

```
# my-story test queue
Login screen · https://gitlab.com/g/p/-/merge_requests/93 · iPhone 15 · ready to test ·  · Gate: device test · Since: 2026-12-09 14:31
Settings toggle · !94 · Pixel 8 · building · 15:10 · on the release build · Gate: merges on green · Since: 2026-12-09 14:52
```

| Field | Holds |
|---|---|
| item | what to test, in a few words |
| MR | the merge request, a full link (`!93` is read against the story's links, and asked about where they name one request of that number), empty before one exists |
| device | where to test it (a phone, a simulator, a browser) |
| state | a fixed first word, then free words: `building`, `running`, `queued`, `ready`, `testing`, `fixing`, `passed`, `merged` or `dropped` (`ready to test`, `fixing: the e2e job failed`) |
| ETA | a clock time (`14:30`) when it will be ready to test, empty once it is |
| notes | a sixth field and on: free words, kept as written |
| gate | `Gate: <text>`, a field of its own: what the item waits for between green and its merge (`merges on green`, `device test`, `your look`); a line without one has no gate |
| since | `Since: <YYYY-MM-DD HH:MM>`, a field of its own that `testq set` writes: when the line's first word last changed (`ready` to `testing` aside) |

Blank lines and `#` lines are skipped, a leading `- ` is dropped, and a missing field stays empty.
The gate is the first whole field after the item that starts `Gate:`, wherever it stands; a second
one is a note, and so is "held at the gate" inside a sentence. The writer (handoff's
`flowkit-capacity testq`, which reads the line the same way) rewrites the whole file whenever a
line changes and deletes it when the queue is empty. `/board` lists each line whole on the story's
card under TEST QUEUE; `/where` puts the five fields in columns under the story's row, with a gate
column of at most 14 characters when a line has one, and no line wider than 100 columns. A story
without the file shows nothing.

## Capacity

With the `handoff` capacity gate in use, `/where` prints a CAPACITY block above STORIES and the
Pane a CAPACITY line under its heading, both from `status.json`:

```
CAPACITY  slots 3/3 · cap test 2/2 · queued 2 (next ~16:40) · simulator: demo-s2 since 14:10 (take)
          emulator free · backend: you, test hold until 15:30 · stalled: side-s1
```

Slots used of the machine's (`?` while `claude agents` did not answer), since 0.18.0 each kind's
cap (`handoff`'s `cap <kind> = <n>`) in the words of `flowkit-capacity status` while it is reached
(`cap test 2/2`; an over-cap launch, a watch's or `flowkit-capacity start`'s, can pass it, `3/2`; none while `claude agents` did not answer, nor
from a `status.json` of `handoff` 0.32.0 or older), the queue with the
soonest forecast start among its launches (since 0.12.0: a light launch may start before the first
in line, `handoff`'s "Priority, and what passes in the queue"; one that waits for a tmux server,
or whose start lies before the file was written, is left out), each resource with who holds it, since when and why, and the sessions
shown as stalled. The board computes nothing: the file is written by `capacity.py` on every take,
release, launch and drain, and a file older than five minutes adds `as of HH:MM`. A `status.json`
of another version prints only that. Without the file there is no block.
`tests/fixtures/capacity-status.ts` is the shape both sides test against. Whose tests a resource is held for, and how far they
are (new in 0.27.0, not yet stable), is in the export alone, `capacity.resources` and `capacity.queue` ("What a To Do page reads"
below), not in this block.

## Watches

A chain's last slice no longer waits for its pipeline: its close registers a watch with `handoff`
(`flowkit-watch`), a script polls the pipeline, and the close says `Next: watching <name>`. A watch
is no session, so nothing of it shows under SESSIONS; its name is open until the watch writes its
own section (`## <name> · …`: green, red, or what it reports). The card is **running** with
`watching <name>` while the last close says so, and while `status.json` lists an open watch of the
story whose section is not in yet: a story of two repositories is not done at the first green,
when the last section says `Next: none` and the second watch still runs. A red watch's section
starts a fix slice (`Next: started <name>`), which the card follows like any promised session.

`/where` lists the open watches under CAPACITY, one line each: the name, the story, the state
(`pending`, `fixing` with its fix slice, `waiting-base` with the watch it waits for, `waiting-at`
with the time it sleeps until, `sleeping` from `handoff` 0.48.0 for a request's watch that told its
end and waits for a change, or the phase after the pipeline: `merge`, `target`) and when it
was armed:

```
WATCHES   app!12 · demo · pending · armed 14:10
          lib!9 · side · fixing (side-fix-1 started) · armed 13:20
```

`status.json` carries them as `watches` (version 3), rewritten whenever a watch opens, changes
state or goes.

## Surfaces

The Pane is drawn by the terminal (docked beside the transcript in fullscreen, else above the
prompt), the Desktop Code tab and the VS Code extension where they attach a surface. The plugin's
tests draw it on `terminal`, `desktop` and `vscode`, tick a step and read it back; they exercise
the hooks and the tree, not a surface's paint.

## Commands

| Command | Does |
|---|---|
| `/board` | opens the Pane |
| `/where [all]` | live sessions with context and cost, the usage windows, capacity and the open watches, the stories table; `all` adds the quiet ones |
| `/forme [story]` | the open FOR ME steps of every story touched in the last three days, or of one |

### `flowkit-board snapshot`: the stories as JSON

New in 0.2.0, for a script of your own (a queue, a morning digest) that wants what the board
knows without reading the plugin's files: the format below is the promise, the code behind it is
not. It is a shell command, not a slash command: on `PATH` inside a session, and from a shell at
`bin/flowkit-board` under the plugin's install folder (`installPath` in `claude plugin list
--json`). With the `handoff` plugin's tmux kit or timer set up it is in `~/.local/bin` too
([extending.md](../../docs/extending.md#where-the-commands-are)). The board's model is
TypeScript, so it needs `bun`, or Node 22.18 or newer.

```sh
flowkit-board snapshot              # asks `claude agents --json --all` itself
flowkit-board snapshot --agents -   # reads that command's JSON from stdin instead
```

It reads what the board reads ("What it reads"), and three things the Pane does not: the list of
[workspaces](../../docs/extending.md#workspaces), `~/.config/flowkit/workspaces.conf`, the
sessions' entries, `~/.claude/flowkit/sessions.json` (of which the Pane takes the roles alone), and the
pending records of `handoff`'s [answer channel](../../docs/ask.md), `~/.claude/flowkit/ask/pending/`. It starts no command but
`claude agents`. It prints one JSON object:

| Field | Holds |
|---|---|
| `version` | `1`; raised when a field here is renamed or dropped (a new field raises nothing) |
| `at` | when it was taken, epoch milliseconds, as every time below is |
| `isAgentsKnown`, `isStoriesKnown` | `false` when the sessions, or the stories folder, could not be read; the rest still prints |
| `stories` | one object per story file, in the board's order: needs you, stalled, running, done, the newest first within each |
| `loose` | the live sessions of no story, each as a session below, and (new in 0.5.0, not yet stable) every live session with a role, a coordinator |
| `testQueues` | new in 0.6.0, not yet stable: every test queue, `~/.claude/stories/<name>.tests.md` ("The test queue"), beside a story file or not, by file name, as below |
| `workspaces` | new, not yet stable: the names of the listed workspaces, `default` first, then in the file's order: also those with no story and no session |
| `needsYou` | new, not yet stable: everything that waits for you, one object each, as below |
| `handovers` | new in 0.11.0, not yet stable: what you handed a session (`handoff`'s `flowkit-session hand`, 0.32.0) and where it went, as below |
| `watches` | new, not yet stable: the open watches, each as a watch below |
| `capacity` | new, not yet stable: the capacity gate's slots, queue and resources, as below |
| `restore` | new in 0.14.0, not yet stable: the sessions from before the last restart that are missing, and the last restore, as below; `null` when nothing is missing and no run is known |
| `restartReasons` | new in 0.32.0, not yet stable: why this machine needs a restart (`handoff` 0.57.0, its README's "Before a restart"), each `{kind, why, since}`: `kind` `update` or `own`, `why` the sentence to show, `since` in epoch milliseconds or `null`; `[]` while nothing asks for one, and for what was found before the last boot |
| `todoCheck` | new in 0.15.0, not yet stable: where the To Do Check's automatic run stands, for a page's head line: `at`, `state`, `error`, `text` and `next` ("The To Do Check by itself" below); `null` while no run has left its file |
| `todoWalk` | new in 0.16.0, not yet stable: the walkthrough of the To Do list started last (an app's Walk Me Through…), for a page's head line: `name`, `at`, `workspace`, `state`, `task`, `taskAt`, `order` and `endedAt` (below); `null` while none was started |

`watches` and `capacity` come from `~/.claude/capacity/status.json`: with no such file, or one of a
version this board does not read, the two are left out and the rest prints.

A story:

| Field | Holds |
|---|---|
| `story` | the story's name (its file's, without `.md`) |
| `state` | `needs-you`, `stalled`, `running` or `done`, as its card shows |
| `why` | the card's one line of why (`c-s3 working`, `launch pending: p-s2`) |
| `closes` | how many closes the file holds; `0` for a story no session has closed yet (below) |
| `touchedMs` | the file's change time, epoch milliseconds |
| `next` | the last close's `Next:` text, at most 60 characters; new in 0.20.0, of a close with several `Next:` lines, their texts joined with `; ` |
| `sessions` | the story's sessions that `claude agents` lists |
| `steps` | the FOR ME steps, newest first, ticked or not: `text`, `from` (the section that lists it), `key` (what a tick is stored under) and, new and not yet stable, `at`: the time in that section's heading (a step listed again stands once, under its newest section, with that one's time); `ticked`: whether the ticks' file holds its key, and `tickedAt`: when its tick was set, `null` when it is not ticked and for a tick of `board` 0.4.0 or older, which keep no time; both left out when that file is not one this version reads. `board` 0.4.0 and older give neither `at` nor `tickedAt` |
| `forMeFrom` | the newest section that lists FOR ME steps, or `null`; new in 0.6.0: one of the sections `steps` come from (the newest final report and those after it, else all), `null` where none of them lists any |
| `links` | up to six merge-request URLs, newest first |
| `tests` | the test queue's lines: `item`, `mr`, `device`, `state`, `eta`, `notes`, `gate`, and (new in 0.6.0, not yet stable) `yours` and `story`, as in `testQueues`, and the fields of "What a To Do page reads" below |
| `members` | every session name the file gives: its reporter (`<story>-report`), each close and each name a `Next:` line carries, and (new in 0.20.0, in a file with closes too) each name a `> launched` line carries |
| `workspace` | new, not yet stable: the workspace the story is in, the one its file's last `> workspace` line names; `default` without such a line, and when that name is listed no more |
| `creator` | new in 0.5.0, not yet stable: who launched the story's first session, as its file's first `> launched` line says: `kind` (`session`, `you` from outside any session, or `watch`), `name` (the session's, null where it is not one word; the watch's; null for `you`) and `session` (the session's id, else null). `null` where that line names nobody (a line from before), where a heading `## <title> · <YYYY-MM-DD HH:MM>` stands above it (a close, a watch's section, a final report, a review's findings: the story began before that launch), and with no such line. `board` 0.4.0 and older give none |
| `about` | new in 0.10.0 (with handoff 0.31.0), not yet stable: what the task is for, from a `> about <session> · <YYYY-MM-DD HH:MM> · <line>` line of its file: `text` (everything after the second ` · `), `at` (epoch milliseconds) and `by` (the session a launch started, or `to-do-check`). A launch writes it with `flowkit-spawn --about` while the story has none of a launch yet; `flowkit-board apply` writes `to-do-check`'s (below). No link or request of the story is taken from it. New in 0.15.0, it is the task's goal: a launch's line counts only when that launch started the story, its session the one the file's first `> launched` line names, with no section above that line, and the `> about` line above the file's first section; a later launch's line is what that launch was for, not the task's, and is not given. A line `apply` wrote replaces it, the last of them in the file counting: `to-do-check`'s (a proposal you kept, or your words in its place), and `> unabout to-do-check · <YYYY-MM-DD HH:MM>`, which takes the goal off until a later line. `null` with none. Up to 0.14.0 a launch's first line counted whichever launch wrote it, else the check's first |
| `aboutProposed` | new in 0.15.0, not yet stable: the goal the To Do Check's automatic run proposes for a task whose `about` is `null`, `{text, at}` (`at`, when that run took its digest), else `null`; `null` too once a line `apply` wrote of the goal is newer than `at` (one of `at`'s own minute counts as newer: the line keeps its minute alone), so a goal kept and then taken off is not proposed again from the same run. To show greyed beside the task until you keep it (`apply`'s `about`) or change it; nothing writes it by itself |
| `thread` | new in 0.26.0 (with handoff 0.51.0), not yet stable: the questions asked about the task, which `flowkit-board thread` prints: `questions` (how many), `lastAt` (when its thread file last got a line) and `lastReplyAt` (the newest reply's time); `0`, `null` and `null` without any |
| `markedPriority` | new in 0.23.0 (with handoff 0.46.0), not yet stable: `true` while the task carries your priority mark, `false` otherwise. The mark is the last `> priority on · <YYYY-MM-DD HH:MM> · by <who>` line of its file (`> priority off · …` takes it off), written on your word by `flowkit-capacity priority --story <slug> on`, `flowkit-capacity priority <id|name> on` or `flowkit-spawn --priority on`, and it ends with the task: a final report (not one asked early) after that line ends it. A `priority =` folder of `capacity.conf` and a queue row's `group` say nothing of it. `board` 0.22.0 and older give none: read a missing field as `false`. Its cases are `handoff`'s `tests/fixtures/priority-marks.json`, which the board's tests read too |

New in 0.26.0, and not yet stable: `id` on every step, ten hexadecimal digits made of its story and
the words of its one line alone (case, spacing, its number and its parts aside). A final report's
copy, the step it copies and the same words listed again have the same `id`, whatever their `key`;
other words are another step. Link to a step by its `id`, tick it by its `key`. `handoff` makes the
same, held to the `ids` of its `tests/fixtures/for-me.json`.

A step also says what the board reads in it beside its text (new in 0.8.0, and not yet stable), for
a reader that groups and folds the steps: which merge or pull requests it names and what became
of each, whether it asks for one of them alone, whether a watch wrote it, and whether it can wait.
The board ticks, drops and rewrites nothing by them; its own Pane and `/forme` show the steps as
before, and a step's `key` is built as before, so no tick moves. `board` 0.7.0 and older give none
of the four:

| Field | Holds |
|---|---|
| `requests` | the merge and pull requests its text names, each once, in the order it names them; `[]` for none (new in 0.31.0: the words of its `Replaces:`, `After:` and `Unlocks:` lines are not read, and a request it waits for is in `after`, not here: "What a step says of others" below). Each is `ref`, how the text names it (a URL, `!12`, `app!12`, `MR !12`, `PR 24`, `pull request #24`; a bare `#24` is never read), `number`, `url`, `state`, `seenAt`, `seenBy` and `watched`, below |
| `asksOnly` | the `url` of the one request the step asks you to review, approve or merge, when it asks nothing else; else `null`. Two steps of one story with the same `asksOnly` ask the same thing, as two closes put it |
| `watch` | `null`, or, for a line of a watch's section (the `handoff` README's "Watches"): `name`, the watch's; `request`, the request its section is about, as an entry of `requests` whose `ref` is its URL, or `null` for a watch of a branch or a command; and `alarm`, below |
| `later` | why the step can wait, `[]` when nothing says so: `waits` (it waits on something it names: it begins `After`, `Once`, `As soon as`, `Only if`, `Only once` or `Only after`, or says `once <something>`, `as soon as <something>` or `, after <something>`, but for something of yours, `once you …`, for `once` as "one time", `once and …`, `once in …`, `once (…)`, `at once`, and for `as soon as possible`), `optional` (it begins `Optional` or `Optionally`, or says `(optional)`, `if you want`, `when you like`, `nothing waits` and the like), `nothing-now` (it begins `Nothing now`, `Nothing yet`, `None for now` and the like, with more after: a line with nothing after is no step). Read a word you do not know as a step that can wait. New in 0.31.0, and not yet stable: a step with an `After:` line, or one that `flowkit-board after` set, says `waits` while something it waits for is open, and its own words' `waits` no longer counts ("What a step says of others" below) |

A request's `url` is the one written, or, for a name without one, the request that name gives: a
watch of that name or its next arm (`app!12`, `app!12#2`) where a story's section or an open watch
has one, else the one request of that number among the URLs of the step's own story (of that
repository where the name has one: the last part of the URL's project; of the forge `MR` or `PR`
says). With none or several, `url` is `null`, and so is a name of another story's request; a URL of
the same number that a later section adds can make it `null` then. It is written as a watch stores
one: `https`, the host in lower case, the path up to the number, GitLab's with its `/-/`.

Its `state` is what flowkit last saw of that URL; a close's words are no state. Of an open watch
(`status.json`), `merged` once it watches the target branch after the merge, else `open`; of the
newest section of a watch that ended, by its `Watch:` line, `merged` (`merged; …`, `MR merged`, `PR
merged`), `closed` (`MR closed`, `PR closed`) or else `open`, a dropped watch's, a broken one's
(`watch broken: …`) and one whose last answer was an error (`… (last answer: error: …)`) saying
nothing; and, new in 0.10.0, of `flowkit/requests.json`, what GitLab or GitHub answered `handoff`'s
watch poller (0.31.0) about a request an open step names and no open watch looks at (by its URL;
from `handoff` 0.38.0 by a name too, `PR 28` or `app!31`, which it resolves as `url` above is; from 0.56.0 about one that `flowkit-board after` set a step to wait for too), which
it asks about every ten minutes: `merged` and `closed` for good, an `open` for 30 minutes
after it was heard. The newest of them counts, but a failed ask newer than an `open` (an open
watch whose last ask failed, or the poller's own ask) makes it `unknown`: a failed ask never reads as
`open`, and `merged` and `closed` stand against it. `unknown` where `url` is `null` or nothing could
tell. Read a value you do not know as `unknown`. `seenAt` is when it was seen (epoch milliseconds:
an open watch's last ask, else when it was registered; the section's heading time; the forge's
answer), `seenBy` the watch's name, or `forge` for the forge's answer, both `null` with `unknown`.
`watched` is true while an open watch looks at it, so its `state` follows the request; false where
it comes from a watch that ended or from the forge, a state as last seen.

New in 0.10.0, and not yet stable, beside them: `source`, `watch` or `forge` for where `state`
comes from, `null` with `unknown`; `askedAt`, when flowkit last tried the forge about it (the
poller's ask; beside an `askError`, the try that failed, an open watch's too), else `null`; and
`askError`, why that try failed (one line, at most 160 characters, a token's shape replaced), else
`null`. Show a request with an `askError` as "could not ask: <askError>" in place of its state.

`asksOnly` is read narrowly, so that one tick of two such steps never ticks a second thing: the
step names exactly one request and its `url` is known; what is left of its text without that
request's names holds only words of asking for a review or a merge (`review`, `approve`, `merge`,
`give the merge word`) and small words, and no number but the step's own leading one (`PRs 24 and
25` asks for two requests, of which one is read); a `(…)` or `[…]` aside and a sentence that only
explains (`Why: …`, `Needs you: …`, `Unblocks …`, `The watch …`) hold nothing else but approval and
gate words, slice and story names. A look, a check, a Draft to lift, a device test, `then …` or a
second request are something else: `null`. The reading may take more words in a later release,
never a looser meaning.

A watch's line is an `alarm` when it stands whatever becomes of its request: a session the watch
could not start, an on-green command that failed, what it saw after the merge (the target branch's
pipeline, or no result there), a fix slice that did not start. `false` for a line that tells the
request's way to its merge (a red, a block, auto-merge off, a Draft it could not lift, no pipeline,
no result in time, the watch broken, the request closed): a newer line about the request, or its
merge, makes such a line old. A line of a watch's words that this release does not know is an alarm,
and so is every line of a watch that has no request (a branch's, a command's): nothing makes it old.
Each line a watch writes is a case of `handoff`'s `tests/fixtures/watch-lines.json`, which the
board's tests read too: hold a reader of your own to it.

Beside `ticked` and `tickedAt`, and like them only when the ticks' file is one this version reads, a
step says (new in 0.9.0, and not yet stable) what `flowkit-board apply` ("The To Do Check", below)
kept of it: `dropped`, true when its tick is a drop, the step taken off the list as outdated rather
than done (it is `ticked` too, so a reader that knows only `ticked` hides it as before); `title`, a
short line kept over its text, else `null`: the text stays as it is, for a reader to show a click
away; and `titledAt`, when that title was set, else `null`. New in 0.29.0, and not yet stable: `drop`, who dropped
it and why, `{"at", "by", "why"}`, `null` for a step that is not dropped: `at` is its `tickedAt`, `by` the session that
dropped it, `null` for you, and `why` the line given with it, `null` for none. `dropped` stays as it was. New in 0.31.0, and not yet
stable: `drop.with`, `{"id", "text"}` of the step that took this one's place, `text` its one line (`null` once no file has it),
else `null`.

A session: `id`, `name`, `state` (`working`, `needs-you`, `idle` or `ended`), `isReporter`, and,
left out when not known, `detail` (what it waits for, or how it ended), `ctx` (context used,
percent), `cost` (dollars), `startedAt` (epoch milliseconds) and `repo` (its folder's name). New,
and not yet stable: `cwd`, its folder's whole path, left out when not known, and `workspace`. A
story's session is in its story's workspace, whatever its own entry in the sessions file says (an
entry is not rewritten when its story moves); a session of no story is in the one its entry names,
`default` without an entry, without a name in it, and when that name is listed no more. New, and
not yet stable: a session whose entry gives it a role (`coordinator`, or a word of yours; not the
empty one a role taken away leaves) is a session of no story here, whatever story names it: it is
in `loose`, in its own entry's workspace, it turns no story's card, and what it waits on is a
`needsYou` item with no story. A story's `members` still name it. The Pane, which reads no
entries, still shows it under that story.

New in 0.10.0, and not yet stable: `restartHold` in `capacity`, the restart hold `{at, by}` (`at` in
epoch milliseconds) while `~/.claude/capacity/restart-hold` is set and the machine has not booted
since, else `null`. It is read from that file, as `handoff`'s gate reads it, not from `status.json`.
New in 0.32.0, with `handoff` 0.57.0: what a hold that gets the machine ready for a restart
(`restart-hold on --minutes`) says of itself, each null for a plain one: `bootId` and `os`, the boot and
the system's build it was set in; `limit` and `until`, when it stops waiting and when it is over (past
that `restartHold` is `null`); `readyAt` and `why` (`quiet` or `limit`); `waits` (`{name, sessionId,
what, since}`), who it waits for; `steps`, what is yours to do first; `cost` (`{level, text}`); and `saved`
(`{at, code, said}`), tmux's last save. Every time is in epoch milliseconds, and `waits`, `steps`,
`cost` and `saved` are null until the tick's pass has looked and saved. How to read them:
`docs/extending.md`, "Getting ready".

New in 0.10.0, and not yet stable: `limit` on every session, in `stories` and in `loose`: why a
session stopped and what becomes of it, from `handoff`'s record of the stop
(`~/.claude/flowkit/retry/<session id>.json`, 0.31.0), `null` without one and for a record of
another process than the session's live one. `cause` is `usage` (a usage limit) or `error` (an API
error); `error` the word Claude Code gave (`rate_limit` for a usage limit, `overloaded`,
`server_error`, ...); `at` when it stopped; `state` the waiter's word for the stop, `null` before
it has one: `waiting` (for the reset, or the next try), `native` (Claude Code's own wait has it),
`continued`, `moved` (it went on by itself), `unreachable` (outside tmux: it waits for you),
`gave-up` (three continues ended on the limit again: it waits for you), `switched` (its account
changed: counted as a reset), or what was in a continue's way (`not idle`, `copy mode`, `no prompt
box`, `dialog`, `draft`); read a word you do not know as one that waits. `reset` is when a usage
limit resets, where flowkit knows it, else `null`. `continuesAt` is when flowkit types its continue,
only while the waiter that planned it for this stop lives and no claim holds, never for an API error,
else `null`. `continuedAt` is when flowkit last continued it, `tries` how many continues it typed
(a usage limit's, since its account last changed; an API error's attempts). `login` is a usage
limit's `{config, email}`: its `CLAUDE_CONFIG_DIR` (`null` for the default) and the email of that
login's account file while it names the record's account, else `null`; `null` for an API error.
`claim` is `{by, until}` while a hook of yours holds the stop (`flowkit-session claim`), else
`null`. Times are epoch milliseconds. Continue Now is `flowkit-session continue <session>`
(`handoff`'s README); the cases are `plugins/handoff/tests/fixtures/limit-records.json`, which the
board's tests read too, with what that command answers for each.

New in 0.25.0 (with `handoff` 0.50.0), and not yet stable: `waits` in `limit`, `true` where nothing
continues the stop by itself any more, so that it waits for you: an API error flowkit does not
continue (a kind other than `server_error`, `overloaded`, `authentication_failed` and
`max_output_tokens`; `autoretry` off; you at the computer while the session is no coordinator's), one
whose tries are used up (a login or an output limit that stopped the session again after flowkit's one
continue, twelve hours of errors), one of a session that runs in no tmux pane (`unreachable`), and a
usage limit that is `gave-up` or `unreachable` or whose resume is off (Claude Code's own wait may
still continue that last one, where your settings have it: flowkit does not look). `false` while a
waiter that would type has the stop (an API error's waiter that still lives after you came back to
the computer would not: `true`), Claude Code's own wait does (`native`) or a `claim` holds, and once
it was `continued` or `moved`. Of a login's second stop `continuedAt` says when flowkit tried. A session you prompt at its terminal keeps its `limit` until that turn ends
cleanly, so read `waits` on one that is not `working`. A board of 0.24.0 or older gives none.

New in 0.22.0, and not yet stable: `refused` on every session, in `stories` and in `loose`: the
command auto mode refused on which the session ended its turn, so that Claude Code asks you about it
in its pane (and on your phone) while `claude agents` calls the session idle. It is read from
`handoff`'s record of it (`~/.claude/flowkit/refused/<session id>.json`, 0.45.0), `null` without
one and for a record of another process than the session's live one. `since` is when that turn
ended, epoch milliseconds; `tool` the refused tool (`Bash`, ...); `purpose` what the call said it was
for (a Bash call's description), `null` where it said nothing; `command` the call's command, for a
tool that takes none its input as JSON; `cut` whether `handoff` cut a longer command at 8000
characters; `reason` why auto mode refused it, as Claude Code gave it. A card's state and `needsYou`
stay as they are: a row for it is yours to make from the field. Allow Once is `flowkit-session tell
<session> 'Yes, run this exact command once, as one whole string: "<command>"'` with the command
whole (with `cut` true there is no whole one here), Leave It `flowkit-session leave <session>`
(`handoff`'s README, "A command auto mode refused"); the cases are
`plugins/handoff/tests/fixtures/refused-records.json`, which the board's tests read too.

New in 0.14.0, and not yet stable: `watches` on every session, in `stories` and in `loose`. A
session that `claude agents` calls busy while only its watches (Monitors, crons, wakeups) keep it
busy, its turn over, is `state: idle` here with `watches`, how many (`handoff` 0.37.0, its README's "A
session that only keeps a watch": `capacity/running.json` with Claude Code's record of its process,
which must still say `shell` at the time the tick's pass saw); `watches` is `null` on every other
session, an idle one with a cron included. The board itself keeps such a session `working` for its
cards and lists, and its card's state does not change.

New in 0.14.0, and not yet stable: `restore`, from `capacity/running.json` and
`capacity/restore.json` (`handoff` 0.37.0, its README's "After a restart"). `before` is `{at, prepared}`, when the
last pass before the boot ran and, new in 0.34.0, whether that restart was got ready for (below), or `null`; `missing` the sessions that ran before the boot and are
not back: not seen since, not live now (by id, else the same name and folder), of no recorded
close (a story file's `Session: <id>` line) and within 24 hours of the boot (new in 0.34.0, or of an empty start since, below); each `id`, `name` (else
its folder, else the start of its id), `cwd`, `pane` (`null` for none), `restorable` (a tmux pane
was recorded), `tried` (the last restore of this boot did not bring it back), new in 0.34.0 `aside` (below) and, new in 0.19.0,
`role` (`coordinator`, `slice`, `reporter` or `one-off`, as `handoff` worked it out when it turned
the file; `null` before the boot's first pass and in a file of `handoff` 0.37.0) and `story` (a
slice's story, else `null`). `command` is whether `capacity.conf` names a `restore_cmd`, new in 0.35.0 `way` what a restore
brings them back by (`command`, that `restore_cmd`; `flowkit`, `handoff` 0.61.0's own way, where no line is needed; `null` for
nothing, and in a file of an older `handoff` without a `restore_cmd`), and `run`
the last restore, `{state, started, ended, result, said}` (`state` `running` or `done`; `result`
`done`, `partly`, `unknown`, new in 0.19.0 `declined` (the command restored nothing here), or `null`;
`said`, new in 0.19.0, the command's last line, `null` before it ran or when it printed none; new in
0.32.0, `by`, who asked for it, `press`, or `prepared` for one that began by itself after a restart
`handoff` 0.57.0 had got ready for, `null` of an older one; and `sessions`, below), else
`null`. New in 0.19.0, `hold` is `{until}` (epoch milliseconds) while `handoff`'s hold after a restart
holds the queue (its README's "After a restart": a `restore_cmd` is named, a session that ran in a
tmux pane just before the boot is missing, no restore of this boot has ended but a declined one,
`restart-hold off` has not run since the boot, and `until`, 15 minutes after the tick's first pass of
the boot, is ahead; new in 0.35.0, where `way` is `flowkit`, only while such a run is at work, `until` 15 minutes after its start),
else `null`; the board shows it once that first pass has written the file. A
`running.json` written before this boot is turned as the tick's pass would turn it, by the boot
time: the board has no boot id. A run that says `running` while its worker is gone, or that began
before this boot, is `done` with `ended` and `result` `null`: it ended with no result. While
`isAgentsKnown` is `false`, `missing` is what the files say alone: a session back since the last
pass may be in it.

New in 0.32.0, and not yet stable: `run.sessions`, whom the last restore was for, each `id` (the one from
before the boot, as in `missing`), `name`, `role`, `story`, `back` (the run saw it back), `as` (the id it
runs as, `null` when that is `id`), new in 0.35.0 `why` (the sentence for one flowkit's own way did not bring back, else
`null`) and `login`: `ok`, `out` (it came back at an expired login and does nothing
until somebody types `/login` in it, or in another session of that login) or `null` where that is not
known, in a run of another boot too. They are as the run ended, nobody back while it is at work, but for a
`login` that was `out`: `handoff`'s tick asks it again once a minute. `missing` is live: count by it who is
back, since one may come after the run ended.

New in 0.34.0, with `handoff` 0.59.0 and not yet stable, two keys for a program that offers to bring the sessions back or to
start with none. `before.prepared` is `true` when you had got ready for that restart, so `handoff`'s tick brings them back by
itself within 15 minutes of its first pass, where `way` is not `null` (wait for `run` before you offer anything; no run comes where every missing session with a `pane` is `aside`, since that run leaves those alone), `false` when you had not, and `null` while nobody can say: the tick's first
pass of the boot has not run yet, or a `handoff` before 0.57.0 wrote the file. `aside` on each of `missing` is `true` for a session
put aside when flowkit started an empty tmux server after the restart: it is looked for until 24 hours after that start,
and `flowkit-capacity restore --beside` alone brings it back; `false` for every other, which a plain `restore` brings.

New in 0.16.0, and not yet stable: `todoWalk`, the walkthrough of the To Do list that `handoff`'s
`flowkit-start todo-walk` started last (0.39.0, its README's "Walk Me Through: `flowkit-start
todo-walk`"), from `~/.claude/flowkit/todo-walk.jsonl`, `null` while that file holds no start.
`name` is its session's (`todo-walk-<MMDD>-<HHMMSS>`), `at` when it was started, `workspace` the
workspace it was started in, `task` the task it is at now (a story's name, as its last `--at` gave
it; `null` before the first), `taskAt` when it got there, `order` the tasks in the order its start
was given them (`--order`; `[]` for none) and `endedAt` when it said it ended (`--end`), else
`null`. Only lines of its own name count, from its start on. `state` is `queued` while the capacity
gate holds its launch (with no `capacity/status.json` to read, while its start said `queued` and no
session of its name is listed), `starting` for two minutes after a start that is not listed yet,
then its session's own state as a session here has it (`working`, `needs-you`, `idle`), and `ended`
once it said so or its session is gone. A queued one the gate started more than two minutes after
its start reads `ended` for the few seconds between leaving the queue and being listed. One that is
not `ended` is the one a second start names and refuses (`handoff`'s exit 4, `running`). While
`isAgentsKnown` is `false` a started one is `starting` for its two minutes, then `idle` until it
says it ended: the board cannot see whether its session runs.

New in 0.11.0, and not yet stable: `closedAt` on every session in `stories`: when its close was
recorded in its story file (the newest section of its name, not a final report, at or after the
minute it started), epoch milliseconds, `null` while none. An app shows such a session no line box
and no Stop; `handoff`'s `flowkit-session tell` and `stop` (0.32.0) refuse it on the same rule
(`plugins/handoff/tests/fixtures/closed.json`, which the board's tests read too). A `> told` or
`> stopped` line of a story file is no part of a section: no request link is taken from it.

New in 0.33.0, and not yet stable: `model` on every session in `stories` and `loose`, the exact id of the model it runs
(`claude-opus-5-5`), as `handoff`'s status line last recorded it: the one it is set to, also while a fallback model answers; `null` where nothing did (no status line of `handoff`'s) and
while the only record is from before the session's process began. A session keeps the version it started with, so two of one
family may differ. Whether a newer one is out is the reader's to say, from the other sessions.

New in 0.30.0, and not yet stable: `stoppedAt` and `lastWords` on every session in `stories`: a session
that sits at its prompt with nobody told of it. `stoppedAt` is since when, epoch milliseconds: the end of
its first turn after the last line you or another session sent it, so a turn that a task's notice started
does not move it. `lastWords` is the start of its last reply, at most 600 characters, cut with `…`, its
line breaks kept; `null` where it has said nothing yet. Both come from `handoff`'s record
(`~/.claude/flowkit/stopped/<session id>.json`, 0.55.0) and are `null` for a session that works or asks
(one that only keeps watches is idle here), that has closed since its launch (its newest `> launched`
line, or its start where that is earlier, so one resumed after its close stays closed), that has a
`limit` or a `refused`, that a step's `neededBy` names, for the story's reporter, and for one whose hooks
are older than the record. A session in `loose` has neither key. How long is long enough is yours to say:
the Pane shows a row after ten minutes. A card's state and `needsYou` stay as they are.

New in 0.11.0, and not yet stable: `handovers`, what you handed a session through `handoff`'s
`flowkit-session hand` (0.32.0, `~/.claude/flowkit/handovers.jsonl`), one object each for 7 days
from its `at`, the open ones first, then the oldest first: `id`, `at`, `session`, `name`,
`workspace`, `text`, `state`, `doneAt` and `targets`. A target is a `> handover <id> · <name>|into ·
<time>` line of a story file: `story`, `at`, `how` (`launch` or `into`), `name`, `state`,
`queuePlace`, `eta`, `requests`, `outputs` (the texts saved beside the story meanwhile) and
`closedAt`, its state worked out from the file below its line, down to the next such line, and
from the closes further down of the sessions it owes; the hand-over shows its least advanced
target's, `sent` while it has none. New in 0.20.0 (decision 195): a session a `> launched` line of a target's window
started holds the target `working` (or `needs-you`) while it runs with no close of its own there, a
final report at the window's end notwithstanding. Such a session that ended or is gone changes
nothing: the target reads as before. A `> handover` line is no
part of a section either. New in 0.15.0, and not yet stable, with `handoff` 0.38.0 (entry 34, amending
decision 122): `reply`, what the session it was handed to answered, `{text, at}` or `null`: the last
text of its turn that read the hand-over (`~/.claude/flowkit/handover-replies.jsonl`, which handoff's
Stop hook writes), at most 4,000 characters, cut with `…`; on every hand-over that has one. A
hand-over with no target and a reply is `answered`, listed with the done ones, its `doneAt` the
reply's `at`. New in 0.26.0, and not yet stable, with `handoff` 0.51.0: `about`, the tasks and steps it
was filed under as a question about them, `[{story, step}]` (`step` a step's `id`, `null` for the task as
a whole); and `replies`, every reply to it by `at`, each with all its turn said and cut as `reply` is.
`docs/extending.md` ("The board's JSON") has each field in full.

New in 0.25.0, and not yet stable: `needs` on every target, `{steps, sessions}`, what holds it at
`needs-you`. `steps` are the `key`s of the open steps that wait for you, in the order of the story's
`steps`: the unticked ones of its window's sections, and the one that holds a start a close of the
window left to you (its `starts`). `sessions` are the ids of its sessions that ask you something, a
question or a prompt. Each key is a step of the target's `story` in the same export, and what `flowkit-board
tick` takes. Both are `[]` on a target that is not `needs-you`, and on one that waits for something
neither can name, a close whose `Next:` is words of its own or a start no open step holds: show its
state alone there. A board of 0.24.0 or older gives none.

New, and not yet stable: a story that a launch started and no session has closed yet has an
object too (before, a story file without a close gave none). Its file holds `> launched` lines and
no section, so `closes` is `0`, `next` is empty, and `sessions` and `members` are the names those
lines carry. Each of them owes a close, as a session that a close promised does: `why` says
`n-s1 working, no close yet`, `n-s1 sits idle, no close` (stalled), `n-s1: no session, no close`
(stalled), or `n-s1 starting` in the ten minutes after its newest launch; new in 0.17.0,
`closed in <stories>` (done) once each launch closed in another story since. A file with neither a
close nor a launch (a draft) is still no story. The Pane, `/where` and `/forme` show the stories
that have a close, as before. New in 0.20.0, a story with closes reads its `> launched` lines too
("What a card says"): a session one of them started is among its `sessions` while it runs, not in
`loose`, and its `why` says so (`n-s4 working`, `n-s4 sits idle, no close`).

A test queue (new in 0.6.0, not yet stable): `name` (its file's, without `.tests.md`), `story` (the story of that
name, `null` where no story file of that name is exported), `workspace` (its story's; with none, the
workspace its name is, else the one most of its lines' `story` are in, the first of them at a tie,
else `default`) and `tests`, its lines. A line has the fields of a story's `tests` and two more:

- `yours`: whether it waits on you, by the rule `handoff`'s reminders apply: its `stage` is `ready`
  or `testing` and its gate does not start `merges on green` ("What a To Do page reads" below; up
  to `board` 0.12.0 its `state` had to say `to test`). The gate's words alone count for nothing: a
  line long tested still says `Gate: your device test`. A line stands on its own stage, whatever
  state its story is in.
- `story`: the story its item names by its first word: that word is the story's name, or starts
  with it before a `-` (`guest-notice-4242-s1` is `guest-notice-4242`'s), the longest such;
  `null` where it names none. Such a line is its queue's.

A watch (new, not yet stable): `name`, `story`, `state` (`pending`, `fixing`, `waiting-base` and
the watch's other states), `phase` (`pipeline`, `merge` or `target`), `url`, `armedAt`, `polledAt` (`null`
before its first look), `answer` (what that look said, in words for people), `fix` (the fix slice
a red started, `name` and `state`, or `null`) and `waits` (the watch whose green it waits for, or
`null`). New in 0.6.0, and not yet stable, for a start that waits for its time (`flowkit-watch add --check …
--at …`, the `handoff` README's "Watches"): `starts`, the session it starts on green, `at`, the time
it sleeps until (its `state` is `waiting-at` until then, `pending` from its first ask on), and
`says`, the event it waits for in plain words; each is `null` where the watch has none, and a
`status.json` written by `handoff` 0.25.0 or older carries none of them.
New in 0.23.0 (with `handoff` 0.46.0), and not yet stable: `deadline`, the time a `--check` watch waits
until (`flowkit-watch add … --deadline`; from `handoff` 0.48.0, with none given, seven days after its
add or its `--at`), epoch milliseconds; `null` without one
and from a `status.json` of `handoff` 0.45.0 or older. With `handoff` 0.48.0 a watch's `state` may
also be `sleeping`: a request's watch that told its end before the merge and goes on once the
answer changes.

`capacity` (new, not yet stable):

| Field | Holds |
|---|---|
| `at` | when `status.json` was written |
| `slots`, `used` | how many sessions may run at once and how many do; `used` is `null` when the sessions could not be counted |
| `queue` | the launches that wait, oldest first: `id`, `name`, `story`, `tree` (the folder it starts in), `needs` (the resources it asked for), `by` (who queued it), `why` (the sentence to show), `queuedAt`, `eta` (when it is expected to start, or `null`; new in 0.19.0, no earlier than `restore.hold`'s `until` while it holds) and `waits`: `null` for a slot or a resource, `restore` while a tmux server may still be restoring its sessions (it resolves by itself), `server` when no tmux server runs (this one is yours to start); new in 0.12.0, and not yet stable, `group`: the part of the line it waits in, `watch` (a watch's launch), `first` (put first by `flowkit-capacity start`), `priority` or `queue` (the rest), in the order the drain takes them: the rows sorted by `group` in that order, then by `id`, are numbered as `flowkit-capacity status` numbers them (a `status.json` of `handoff` 0.33.0 or older has no group: it is worked out from `by` and `first`, and is never `priority`); new in 0.28.0, `place` is that number, by which your presses on Prepare go first ("What a To Do page reads" below) |
| `resources` | each declared resource: `name`, `session` (the id of the session that holds it, `me` for a test hold of your own, `null` when free), `holder` (that session's name), `story`, `why`, `since`, `until`, and (new in 0.6.0, not yet stable) `stop`: on a free resource that `handoff`'s minute pass stopped after it sat free (its `stop` line), `{"state": "stopped", "at": <when>, "code": null}`, or `"state": "failed"` with the stop command's `code` in words (`"exit 1"`, `"timeout"`) once it gave up; `null` otherwise, from the first lease after, and once a session ran a command on it without one (a `status.json` of `handoff` 0.25.0 or older has none: `null`). It says what flowkit did, not whether the resource is down now: one you started by hand outside a session still says `stopped` |
| `stalled` | the names of the sessions the gate counts as stalled |

`needsYou` (new, not yet stable) lists what waits for you: first the questions, the oldest first,
then the sessions at a prompt in the order of `stories` and `loose`, the parked panes, the
launches, and the stories. Every item has:

| Field | Holds |
|---|---|
| `kind` | `question`, `prompt`, `parked`, `launch` or `next`, as below |
| `story` | the story it belongs to, or `null` |
| `workspace` | its story's workspace; of a session of no story, the one its entry names; `default` where neither is known |
| `session`, `name` | the session's id and its name, `null` where there is none or `claude agents` does not list it; a `launch` has the name of the session it starts, and a `next` (new with `flowkit-start next`, not yet stable) the name of the session its story's last close left pending, the first where it left several, `null` for a free-text `Next:` |
| `text` | what to show |
| `at` | since when it waits, or `null` where nobody knows |
| `starts` | new in 0.24.0, not yet stable, on a `next` alone: one `{name, step}` for each session the story's last close left for you to start (every one its `text` speaks of; `[]` for a free-text `Next:`). `step` is the `key` of the open step whose own `starts` names that session ("What a To Do page reads" below), the newest where two do, else `null`. A session started or queued since is in the list until its story's file says more: `flowkit-start waiting` says which still wait |
| `askedBy` | new in 0.23.0, not yet stable: `{name, where}`, the person whose request the session's chain works for ("What a To Do page reads" below: the chain of an `> asked` line whose names hold the item's `name`), else `null`; `null` for a `parked` pane |

| `kind` | Is | Its `text` | Its own key |
|---|---|---|---|
| `question` | a question a session asked that waits in the answer channel: a pending record whose hook still runs | what the session wrote before it asked (the record's `said`), empty without | `nonce`, the record's: the key of the socket's messages |
| `prompt` | a session that waits at a prompt (a permission, a dialog); left out when a `question` of that session is listed, which is what it waits for | what it waits for, as the session's `detail`; empty when not known | none: its `session` |
| `parked` | a pane that sits at a start-up prompt, before a session exists | the prompt's first line | `place`: the pane, as `flowkit-session read --place` takes it, or `null` |
| `launch` | a launch that waits because no tmux server runs: a `capacity.queue` row whose `waits` is `server` | the row's `why` | `queueId`: the row's `id` |
| `next` | a story that needs you for none of these: its last close left a launch pending that no `> discarded` line ended, or a free-text `Next:` | the story's `why` | none: its `name`, where it has one, is what `flowkit-start next <name>` starts and `flowkit-start discard <name>` ends (`--story <story>` ends each the close left), and that command's dry run says whether the session still waits |

Every story whose `state` is `needs-you` has an item. A story's reporter that waits at a prompt has
one too, though it does not turn its story's card. A kind whose source cannot be read (no pending
record, no `status.json`, no sessions) is not listed, and the others still are.

**What a To Do page reads** (new in 0.13.0, not yet stable, with `handoff`'s test-queue stages, device
notes and marks of the same release). Every field here is added to an object described above; a
reader that does not know one reads the rest as before. `tests/fixtures/todo.json` holds one of
each (`held.json` the holds of 0.27.0), with the lines of the files that make them and the commands run on them: the plugin's tests
build that world through `handoff`'s `capacity.py` and this board, and assert that the export, cut
to the keys the file shows, is the file.

A test-queue line (a story's `tests`, a queue's `tests`) has six more:

| Field | Holds |
|---|---|
| `stage` | the first word of its `state` in lower case, where it is one of the fixed set `building`, `running`, `queued`, `ready`, `testing`, `fixing`, `passed`, `merged` and `dropped` (`handoff`'s `testq set --state` refuses any other); the words after it are free. `null` for a line that starts with another word: one written by hand, or before the set (`ready to test` is `ready`; `tested`, `to test` and `rebase queued` are `null`). A line with no stage is neither under To test nor under Coming: it stands with its task, as written |
| `since` | when the line turned what it is now: its `Since: <YYYY-MM-DD HH:MM>` field, read wherever it stands as a gate is, which `testq set` writes at every change of stage (from `ready` to `testing` is none); `null` without one. Coming (`building`, `running`, `queued`, `fixing`) says how old a line is by it |
| `readyAt` | when the line turned ready: its `since` while its stage is `ready` or `testing`, else `null`. To test numbers its lines oldest first; a line with no `readyAt` was written by hand or before flowkit noted the time, so those come first, in their file's order |
| `request` | the request its MR field names, as an entry of a step's `requests` (`ref`, `number`, `url`, `state`, `seenAt`, …, below): a full link as written, a bare `!12` resolved against its task's links as a step's is (its queue's story where its item names no task); `null` where the field names none. `state` is what flowkit last heard: `handoff`'s poller asks the forge about the request of every line that is not `merged` or `dropped` and whose link is full or resolves so |
| `afterMerge` | whether its gate waits for something after the merge: its words say `after the release`, `after release`, `after the next release`, `after the merge`, `after merge`, `after the deploy`, `after deploy`, `after deployment`, `QA on develop` or `QA on staging` (`Gate: your look (QA on develop after the release)`). Such a line is yours only once its request has merged: until `request.state` is `merged` it waits under Coming. The poller sets a line `merged` once it hears that its request merged, unless its gate is such |
| `askedBy` | `{name, where}`, the person the line's request is for: the mark of a chain (below) one of whose sections names that request; `null` otherwise, and for a line with no request |

`yours` has a new rule: a line waits on you while its `stage` is `ready` or `testing` and its gate
does not start `merges on green` (a line without a gate waits on you too), whatever state its task
is in. The words `to test` count for nothing any more, and a `merged` line is never yours. What you
do to a line is written with these words: `testing` once you start, `passed`, and `fixing` when it
failed; `testq set` changes the first line of the item it names.

A resource (`capacity.resources`) has three more, and `stop` is given under your own hold too:

| Field | Holds |
|---|---|
| `label` | what to call it: the words of its `label <name> = <words>` line in `capacity.conf`, else the first comma-separated part of the first bracket in its `resource` line's words (`resource android-phone = install a build on the test phone (Pixel 8, USB)` is `Pixel 8`), else `null`. A test line names its device by such words |
| `kind` | the kind its `kind <name> = <kind>` line makes its holder count as (`test`), else `null`. The devices of a To Do page are the resources of kind `test` that have a label: a `kind` line is a weight, so a local stack of kind `test` with no label is no device, and a simulator needs a `label` line to be one |
| `left` | the build a session left on it: `{text, at, by}` from `flowkit-capacity release <names> --left "<item> <request>"`, `text` as given, `at` when, `by` the releasing session's name; `null` otherwise. A session's next lease of it (`take`, a launch's `Needs:`) clears it, and so does a command a session runs on it without a lease (an `audit` match); your own hold does not, since you test what is there |
| `stop` | as above, and also while you hold it: a resource stopped while it sat free stays `stopped` under your hold, so the session you tell still starts it, until a session runs a command on it. Started by your own hands, it still says `stopped` |

New in 0.27.0, with `handoff` 0.52.0, and not yet stable: whose tests a resource is held for, and how far they are (`handoff`'s
"Whose test a device is held for"). Every device of one session says the same. `until` is the end of a test hold of your own
alone: a session's hold has none.

| Field | Holds |
|---|---|
| `purpose` | `you` (it serves tests of yours), `none` (its holder's own check), or `null`: free, held by you, or by a session that did not say |
| `serves` | the tests: `queue` and `item` name a test-queue line, `readyAt` since when this test is on the devices (`null` while it is not), `result` `passed`, `failed` or `null`; `[]` where none is said |
| `phase` | `preparing`, `ready` (it waits for your Start), `testing`, or `null`: nobody's test, nothing said, or every test passed |
| `readyAt`, `readyUntil` | when they were staged for you, one value per staging (ring once for each), and, while `phase` is `ready` alone, until when they wait |
| `askedAt` | when you were asked whether they should wait on, about 15 minutes before that: show the ask while it stands; `null` before, once `keep` or your Start answered it, and once the wait is over |
| `steps`, `part` | the whole path of the hand-over to test from and which part is ready, each `null` where not said |

A queued launch (`capacity.queue`) has `purpose` and `serves` (`queue` and `item` alone) as well. Take a word you do not know as
`null`. A `status.json` that an older `flowkit-capacity` wrote, as a session that runs since before the update does at each command,
has none of it: the board then reads the lease's and the queue entry's own file. A test-queue line's `readyAt` (above) is another
time: since when it is built. `tests/fixtures/held.json` has one hold of each state, a queued launch that serves two tests, a rig in each
state (below) and the answers of the commands an app calls, built as `todo.json` is.

New in 0.28.0, with `handoff` 0.53.0, and not yet stable: who puts a test on the devices, and when (`handoff`'s "When a test is ready, and when a
device is free" and "Prepare, and a rig that waits for you"). An hour is `{from, to, overdue}`, `from` and `to` in epoch milliseconds, or `null` where nobody
knows: show none then, never one of your own. `overdue` is true once `to` is past and it has not happened: say so, beside the hour as it was.

| On | Field | Holds |
|---|---|---|
| a test-queue line | `rig` | `null`, or the session that brings this test: `{name, session, state, step, queueId, about}`. `state`, the nearest first: `ready` or `testing` (this test is on the devices, with no result yet); `preparing` (a session holds devices for it, or its launch is on its way); `queued` (`queueId` is the `id` of its row in `capacity.queue`); `saved` (a session a close left for you to start, the newest whose brief names this test); and `preparing` again for a session on whose devices it failed, which may bring it back. A session that was told you did not start gives the devices back and is none. `session` is its id, `null` before there is one. `step` is the `key` of the open step that ends in `Starts: <name>`, whatever the `state`, so that you show the step and the test once. `about` is when the test should be on the devices, `null` once it is, and for a saved rig and one held back |
| a resource | `readyAbout` | while `phase` is `preparing`: when the tests it serves will be on it |
| a resource | `endsAbout` | when its session gives it back; `null` for a hold that says nothing, and for one that serves you until three of your tests have been measured. It is no `until`: the device is not free for being past it |
| a queued launch | `held`, `heldUntil` | `away` (you are away, or out and reachable: it waits until you are back), `snoozed` (you put a test of its off, until `heldUntil`), or `null` |
| a queued launch | `pressedAt` | when you pressed Prepare for it: offer Undo while it is set |
| a queued launch | `place` | its place in the whole line, those held back counted. The next for a device is the first by `place` that is not `held` among those whose `needs` name it |
| a queued launch | `startsAbout` | when it starts; `null` behind a hold whose end nobody knows (say "after" its holder). `eta` stays, one guess, and is `null` for one held back that nobody can place |

A `status.json` that an older `flowkit-capacity` wrote has none of these. The board then reads from the leases and the queue entries what they have
(the hour a holder said, a press, the mark of one held back) and works the `place` out; the rest is `null`, which is "not known". A hand-over's
`queuePlace` is the same `place`.

A step has four more:

| Field | Holds |
|---|---|
| `askedBy` | `{name, where}`, the person the step's chain works for, or `null`. `flowkit-spawn --asked-by "<name>, <where>"` marks a launch with an `> asked <session> · <YYYY-MM-DD HH:MM> · <name>, <where>` line in the story's file. Its chain is that session and, by name alone, every session the chain owes: the names its sections' `Next:` lines carry (`started`, `spawned`, `queued`, `pending`), a watch it registered (`watching`) and the names that watch's section carries (its fix slice); a section of another chain written between its lines is none of it. A step carries the mark while it is open when a section of the chain listed it (the same words before its first label, case and spacing aside), whichever section lists it now. `where` is `null` for a mark with no comma. No line of the story's header carries it, so a later launch of the task has none of it |
| `message` | `{to}` where its text says `(message to <Name>)`, a text you send a person (`to` as written: `Sam`, `Sam and Dana`); `null` otherwise |
| `parts` | the step in three parts, or `null`: `happened`, `why` and `todo`, the words after its `What happened:`, `Why you:` and `What to do:` labels (each `null` where its label is missing), new in 0.16.0 `expect`, the words after `What to expect:` (below), `head`, the words before the first label (the row's first line), and `by`, who wrote them: the section's name, a close's or a watch's, for labels in the step's own text; `to-do-check` for the parts the To Do Check gave a step whose text has none (`apply`'s `parts`, "The To Do Check" below). A step with labels has its `key`, `asksOnly` and `later` from its head alone (its whole text where nothing stands before its first label), so one listed again with its parts reworded keeps its tick; its `requests` come from its whole text |
| `sentAt` | when you marked it sent (`apply`'s `sent`, a tick that notes the send), else `null`; given where `ticked` is |

A story has `asks`: the marks of its launches, newest first, each `launch` (the session it
started), `at`, `name`, `where` and `state`, that chain's state worked out as a hand-over's target's
is (`needs-you`, `ended`, `queued`, `working`, `open`, `merged`, `done`); `[]` for none. A queued
launch (`capacity.queue`) and a hand-over's target have `askedBy`, the mark of the chain they are
in, or `null`.

New in 0.15.0, and not yet stable, for a page that groups the steps by task: a step has two more,
and a story `aboutProposed` (above). `tests/fixtures/checked.json` holds one of each, with the lines
that make them, as `todo.json` does:

| Field | Holds |
|---|---|
| `origin` | `{name, at, kind}`: the session the step came from, and when it listed the step. The oldest section of its story's file, a final report included, that lists the same words before its first label (case and spacing aside, as its `key` reads them; the rule `askedBy` follows a step by), whichever section lists it now, but none older than the newest other section whose listing of those words is ticked: words listed again after a tick are another step; a final report's step that is ticked as that section's ("Ticked under an earlier key" below) is that section's step, so its origin is that section. Where that is a final report, whose reporter words each item anew and names the session it came from in an aside (`(v22c, v20)`): the session the item's asides name, the last aside that names one: a section of that name, else of the story's name, a `-` and that name, else one ending in `-` and that name, its newest up to the report; else the close whose `Next: pending` left the session whose launch the item carries; else the report itself. `kind` is `session` (a close), `watch` (a watch's section) or `report` (a final report). On a board of 66 open steps, 42 of them a final report's, this names a session or a watch for 37 of the 42 |
| `checked` | what the To Do Check's automatic run last said of the step, `{answer, why, at, parts, person, checkedAt}` ("The To Do Check by itself" below), or `null`: for a ticked step, one no run answered, and once its `at` is no longer the one that run saw |

New in 0.24.0, and not yet stable, with `handoff` 0.49.0: a step says which saved session starts once it
is marked done (the `handoff` README, "A to-do that holds a start"):

| Field | Holds |
|---|---|
| `starts` | `{name, kind, model, effort, confirm, savedAt}`, or `null`. `name` is the session its last words name, `Starts: <session>`; a step that a final report copied without that line holds the one the newest section before that report names in a step of the same words, a number at their start aside. It is given only while the step is open, `~/.claude/flowkit/waiting/<name>.json` holds that session for this story with its saved prompt there, and no live session has its name. `kind`, `model` and `effort` are what its close picked, each `null` where it picked none (your own defaults); `confirm` is what `--confirm` has to carry, `<model>/<effort>`, for an effort above `xhigh`, else `null`; `savedAt` is when it was saved, epoch milliseconds, or `null` |
| `neededBy` | `{session, name}`, or `null`: the session that waits for this step, by its id and its name. A running session wrote it with `handoff.py need` (a `> need` line of the story's file, the `handoff` README's "A to-do mid-run") and goes on when it is done. Set while the step is open, no close of that session stands below its line and the session is live; `null` once it is ticked, the session closed or is gone, and on every other step. The step is listed under that session's name (`from`, `origin.name`), with the key a close of the session gives the same words. A file that holds such a line is a story with no section and no launch line too. New in 0.30.0 (handoff 0.55.0), and not yet stable |

The press behind it is `flowkit-start done <key>`, with `--confirm <confirm>` once the person said yes to
that rung: it starts the session, or queues it, and ticks the step. `parts.expect` leaves the line out;
`text` keeps it. The cases are `starts` in `handoff`'s `tests/fixtures/for-me.json`, which the board's
tests read too.

New in 0.16.0, and not yet stable, with `handoff` 0.39.0: a step in four parts, a final report that
keeps a step whole, and a ticked step that stays ticked. Nothing is renamed; a reader that does not
know a field reads the rest as before. `tests/fixtures/steps.json` holds one of each, with the
lines that make them and the export they give, as `checked.json` does, and the `todoWalk` above.

- **What to expect.** A step's fourth label, written last, under `What to do:`: `What to expect:`
  says how long it takes, what you see when it worked, and what starts or is unblocked after it.
  `parts.expect` holds its words, `null` where the label is missing; it ends `todo` as each label
  ends the part before it. The To Do Check proposes none: the parts it gives (`apply`'s `parts`,
  `checked.parts`) have no `expect`, and a step given them has `expect` `null`. A board of 0.15.0 or
  older knows three labels and leaves a fourth, with its words, inside `todo`; an app that reads
  three parts reads them as before and does not show `expect`. A step's `key`, `asksOnly` and
  `later` still come from its head alone.
- **The first line.** `parts.head`, a row's first line, is one plain sentence, verb first, that
  keeps the person or the request it is about (`!78`, `PR 36`, `(message to Sam)`), and holds no
  path, no command, no reason in brackets and no session's name: the commands and paths stand in
  backticks under `What to do:` (`handoff`'s README, "A step in four parts"). The board checks none
  of it: it reads `asksOnly`, `message` and `later` from the head as before, which is why the
  request, the mark and a wait stay there (a wait in its mid-sentence forms: `… once <X>`, `…,
  after <X>`, `(optional)`). It joins a step's lines with a space, so a command written on a line
  of its own reaches a reader as a backtick span inside `todo`, never as a line: a reader finds a
  step's commands by those spans. A line under a step that starts with a number indented three
  spaces or fewer is read as a new step: a list inside a step uses `-`.
- **A final report asked early.** A section headed `## Final report · <YYYY-MM-DD HH:MM> (asked
  early)`, as a reporter heads a report you asked for before the story ended, or `## Final report
  (asked early) · <YYYY-MM-DD HH:MM>`, is a final report like one under the plain heading: its
  list is the story's cut. Before, the first was no section at all and the second no final report,
  so a story could keep an older report's list. No other heading takes words after its time. It
  ends no story: the card's `state` and `why` read as its sessions, watches and last close say,
  never `done` for that report alone.
- **Ticked under an earlier key.** A final report copies a step whole from the section that wrote
  it, so the step's head is that section's. Such a step is `ticked` when the newest section before
  that report that lists the same words before its first label (case and spacing aside) has it
  ticked under its own key; `tickedAt` and `dropped` are that tick's. A step whose words changed is
  another step and shows; so is one that a section after that tick listed again in the same words
  and that is not ticked there. Every final report of a story gives a step of the same words the
  same key, so a tick of the report's key itself counts only while no section that is no final
  report lists those words from that tick's minute on: a close that asks again shows in the next
  report, and a tick of it there is a tick anew. `flowkit-board untick <the report's key>` (an
  app's Untick) after that tick ends it, by the time the ticks' file notes under `unticked`, though
  the file holds no tick of that key. The digest, the check,
  `handoff`'s `record` and its watch poller's asks count such a step ticked too (`handoff`'s
  `tests/fixtures/for-me.json`, which the board's tests read as well); the Pane does not: it counts
  a step as the ticks' file and its own store of fresh ticks hold it. Of a report's step copied
  whole, `origin` names the section that wrote it by these words, so a report no longer names a
  session in an aside; a report written before keeps the aside rule above.

**What a step says of others** (new in 0.31.0, with `handoff` 0.56.0, and not yet stable): which to-do takes whose place, what a step
waits for, what it unblocks, and the order to do a task's steps in. A close or a final report writes it as lines under the step, behind
the words of its last `What to expect:` (`handoff`'s README, "A step in four parts"), each on a line of its own: `Replaces: <step>` (a
line for each one), `After: <what>` (a line for each) and `Unlocks: <one sentence>`. `parts.expect` is given without them, `text`
keeps them, and no step's `key` or `id` changes for them. `flowkit-board after` sets what a step waits for instead. A step named in one
of these lines is written `#<id>`, or `<story>#<id>` for another task's, and a request as its URL: `handoff`'s `record` puts them
there, so a reader never looks for words. A step waits while one of the things it waits for is open:

- a step, while its task lists it, it is not ticked, and no listing of its words was ticked since the line that names it was written (the
  same words asked again later are another to-do). One that was replaced (`drop.with`) stands for the step that took its place, and so does
  one that no list has any more and nothing ticked, where a step listed now says `Replaces: #<id>` of it (a final report's folded
  step, which takes nothing off). Any other id no list has is over, and so is one that leads back to the step itself;
- a request, until it is merged or closed; one whose state nobody knows is open;
- words, always: nothing ends them but `flowkit-board after`.

Every step has these, on top of those above:

| Field | Holds |
|---|---|
| `after` | what it waits for, `[]` for none, each `{words, open, step, request}`: `words` as written, without an id in front (an id alone reads as that step's one line); `open` whether it is still to come; `step` `{story, id, key, text}` of the step that stands for it now (`text` its one line; `key` and `text` `null` once no file has it), else `null`; `request` as an entry of `requests`, else `null`. Words have `step` and `request` `null` |
| `placed` | `{at, by}` where `flowkit-board after` set `after` (`by` the session, `null` for you), else `null`: the step's own lines speak |
| `before` | `[{story, id, key, text}]`: the open steps, of any task, that wait for this one; `[]` for none, and on a ticked step |
| `unlocks` | the writer's sentence for what this step unblocks, else `null` |
| `replaces` | `[{id, text, at, parts}]`: the steps whose drop names this one (`drop.with`), so one you put back is not among them: `id` and `text` (whole) of the replaced step, `at` when a section last listed it, `parts` as this export gives them. `[]` for none |
| `order` | `1` for the step to do first, then up, among the task's open steps; `null` on a ticked one. First those that wait for nothing: of them the one a running session waits for (`neededBy`), then those that something waits for (`starts`, `before` or `unlocks`), then the rest; then those that can wait (`later`), each below the steps of this task it waits for. Within each, as the list has them, the newest first. The list `steps` keeps its own order |

For "what comes next" under a step, take the first of these that says something: `starts` (the session it starts), `before` (the steps
that wait for it), `unlocks`. Never `parts.expect`. `tests/fixtures/waits.json` is an excerpt of one export with every field above
filled, the lines that make it and, in `about`, what it shows; `tests/test_cli.py` builds that world and holds the export to it.

One whole export, with every key above, is `tests/fixtures/snapshot.json`: the plugin's tests
build a small world and assert that the command prints that file, so a reader's own tests can be
built from it.

### `flowkit-board tick` and `untick`: the ticks' file

New, and not yet stable. The FOR ME ticks are a file, `~/.claude/flowkit/board-ticks.json` (under
`$CLAUDE_CONFIG_DIR` where that is set):

```json
{"version": 1, "ticks": {"my-story|my-story-s2|merge the branch.": true}, "at": {"my-story|my-story-s2|merge the branch.": 1786699500000}}
```

A key is a step's `key` in the snapshot; a step that is not ticked has none. `version` is raised
when this form changes, and a key added beside `ticks` raises nothing. Read the file as you like.
New in 0.5.0, and not yet stable: `at` holds when each tick was set, epoch milliseconds. A tick keeps its
first time while it stays set, an untick drops it, and every write drops a time whose key is not
ticked. A tick the Pane held while the command could not run (below) has the time it reached the
file. `board` 0.4.0 and older write no time, and when they write they keep the times there,
that of a key they untick too: take a time only for a key `ticks` holds, as the snapshot's
`tickedAt` does. A step that one of them unticks and ticks again carries its first tick's time.
Write it only through the command, which takes a lock so that two writers lose nothing:

```sh
flowkit-board tick "<key>" ["<key>" ...]            # set the tick of each step
flowkit-board untick "<key>" ["<key>" ...]          # take it off
echo '["<key>", "<key>"]' | flowkit-board tick -    # the keys as a JSON list on stdin
```

Each prints the file as it is after and exits 0. It exits 2 for anything that is not a list of
keys, and 1, with a line on stderr and the file as it was, when the file is not one this version
reads (another `version`, another shape) or its lock stays held for five seconds.

New in 0.24.0, and not yet stable: a tick starts nothing, so from inside a Claude Code session
(`CLAUDECODE` is set) `tick` refuses a step that is not ticked and holds a session that waits ("What a
To Do page reads", `starts`; a key of an older section that holds it too): exit 1, the file as it was,
none of the keys ticked, and the line on stderr names `flowkit-start done <key>`, which starts the
session and ticks the step. It keeps a session from a slip, no more: a call without that variable is
taken for yours. A tick from outside a session is yours and passes, and so does one in the
Pane: the session then waits with no step that holds it, for `flowkit-start next <session>` or
`flowkit-start discard <session>`.

New in 0.9.0, and not yet stable: two more keys beside the ticks, which `flowkit-board apply`
writes ("The To Do Check", below), and `version` stays 1:

```json
{"version": 1, "ticks": {"my-story|my-story-s2|merge the branch.": true}, "at": {"my-story|my-story-s2|merge the branch.": 1786699500000},
 "drops": {"my-story|my-story-s2|merge the branch.": 1786699500000},
 "titles": {"my-story|my-story-s3|look at the export screen on the simulator, then say which of the two names stays.": {"title": "Pick the export screen's name", "at": 1786699600000}}}
```

`drops` holds the ticked keys whose tick is a drop, outdated rather than done, each with the time of
the tick it marks. A drop counts only while its key's time in `at` is that time: `board` 0.8.0 and
older keep the map when they untick, and a key they untick and tick again gets a time of its own, a
tick that is no drop. Read it so, as the snapshot's `dropped` does. An untick takes the drop off with
the tick, and every write drops a drop that no longer counts. `titles` holds a short title over a
step's text, whether the step is ticked or not, with when it was set; `apply` sets and takes it off,
and every other write keeps it as it is.

New in 0.15.0, and not yet stable: `unticked` holds each key that `untick` (or `apply`'s) took a tick
off, or that `apply`'s `keep` kept open, with when: `{"unticked": {"<key>": <ms>}}`. A tick leaves
it. New in 0.16.0: a final report's step ticked as the section it copies ("Ticked under an earlier
key") has no tick in `ticks`; an untick of its key is noted here all the same (`apply`'s answers
`applied`), and the step is open. The To Do Check's automatic run proposes no `done` or `outdated` for a step noted there after
its `at` ("The To Do Check by itself").

New in 0.29.0, and not yet stable: `dropNotes` holds who dropped a step and why, where either was said:
`{"dropNotes": {"<key>": {"at": <ms>, "by": "<session>" | null, "why": "<one line>" | null}}}`, and `handover` where the
drop named one. A note counts while its drop does and has its time, as `at` holds it; it goes with the drop. A final
report's copy of a dropped step has the note of the step it copies.

New in 0.31.0, and not yet stable: two more maps, both keyed by a step's `id` (not its `key`, so that a final report's copy has them
too):

```json
{"after": {"a8bdaad9ab": {"story": "shop", "what": ["shop#09a17dec91", "https://gitlab.com/g/shop/-/merge_requests/12", "the landlord's yes"], "at": 1796551200000, "by": "shop-coordinator"}},
 "putBack": {"8220b3ac9e": 1796551500000}}
```

`after` holds what `flowkit-board after` set a step to wait for (`what`: `<story>#<id>` for a step, a URL, else words; `[]` for
nothing; `by` the session, `null` for you). It goes for the to-do it was set for: it is void once a listing of that id is ticked after
`at`, and the next write takes it out. `putBack` holds when you, not a session, put a step back or chose Keep (`untick` or `apply`'s
`keep`); an untick by a session, or by flowkit itself where a Done came to nothing, is none. It ends the same way, with the to-do's
tick.

**The carry** (new in 0.6.0, and not yet stable). The cut ("What a card says") shows the list
of a story's newest final report where the board showed every close's steps before, when a section
came after that report: items nobody could tick before. Once per file, `flowkit-board carry` ticks
each step the cut newly shows on a story that showed no open step by the rule before, so a story
you had cleared stays clear; a story with an open step keeps them open. It writes beside the ticks
`"carry": {"at": <ms>, "keys": [<the keys it ticked>]}` and never runs again on a file that has it,
whatever the key holds: `flowkit-board untick` takes off a carried tick like any other, and the
list says which they were. A carried tick has no time (`tickedAt` is `null`). The Pane runs it at
a session's start and at its refresh, once what the plugin's store holds has reached the file; a
file that a tick creates had nothing to carry and is born with `"keys": []`, and with no file it
writes nothing. It exits 1, marking nothing, when the stories folder cannot be read.
`flowkit-board snapshot` writes nothing: on a file not carried yet it shows each step as the carry
will leave it. One case is not carried: ticks that sit only in the store of `board` 0.4.0 or older,
with no ticks' file yet, reach a file born carried.

The Pane ticks through the same command. **For this one release** it also keeps the copy of the
ticks it had before, in the plugin's own store: a session that still runs the release before reads
and writes that copy alone. At a session's start and at every refresh of the Pane the two are
brought together, by what the copy gained and lost since the last time, so a tick or an untick
made on either side holds on both. The release after reads the file alone. Where the command cannot run (neither `bun` nor a fitting Node
on the session's `PATH`), a tick is kept in the store and reaches the file at the first refresh
that can run it. The ticks of a story whose file is gone are dropped at a refresh.

### `flowkit-board after`: what a step waits for

New in 0.31.0, and not yet stable. Sets what an open step waits for, in place of its own `After:` lines and the waiting words of its
one line:

```sh
flowkit-board after <step id> '#<other step id>' 'https://gitlab.com/g/shop/-/merge_requests/12'
flowkit-board after <step id> "the landlord's yes"
flowkit-board after <step id>                                   # it waits for nothing
```

Each `<what>` is a step by its id (`#<id>`, `<story>#<id>`, or the id alone, since a shell reads a bare `#…` as a comment), a request
(`!12` or its URL), else words. It prints `{"id", "story", "key", "text", "what": [...]}` and writes the entry under `after` in the
ticks' file; the export gives it in `after` and `placed`. It exits 1, with a line on stderr and nothing written, for: no open step of
that id; an id no list has; a request the task cannot place (no request, or two, of that number: give its URL); words that are a step's
one line, or the beginning of it (the line names that step's id); the step itself; a circle; and, from inside a Claude Code session,
words for a step of another chain ("A session's drop" below says which steps are its own) without your word, since words never end and
would bury the step. Exit 2 is a wrong call, which is also how an older board answers it: a step that has `after` in the export is how
a program knows the board has the verb.

### `flowkit-board digest`, `check` and `apply`: the To Do Check

New in 0.9.0, and not yet stable. A check of the open FOR ME steps by one cheap session, for a
program that offers it behind a button (or for you in a shell): flowkit numbers the steps with what
happened since each was written, a Claude Code session on Sonnet reads that and answers by number,
and nothing changes until the proposals you keep are passed to `apply`, which reports each step it
no longer finds. Up to 0.14.0 nothing started a check by itself; new in 0.15.0, with `handoff`
0.38.0, a run of its own while you are at the computer and something changed, which keeps its
proposals in a file of its own and writes nothing else ("The To Do Check by itself" below).

```sh
flowkit-board digest [<key>... | -]                          # the numbered digest; writes nothing
flowkit-board check [<key>... | -]                           # the digest, one session's answer, its proposals; writes nothing
flowkit-board check --auto                                   # the automatic run: a look, and a check when something changed
echo '[{"key": "<key>", "do": "tick"}]' | flowkit-board apply -   # the changes you keep, each with its result
flowkit-board ask <key> [--question <text>] [--before <file>]   # one session's answer about one step; writes nothing
```

**Which steps.** Without keys, every open step: each step of the snapshot that is not ticked (a
file not carried yet counted as the carry will leave it). With keys, as arguments or with `-` as a
JSON list on stdin, those of them that are open steps now, in the snapshot's order; every other one
is in `skipped`, with `why` `gone` (no step has that key now) or `ticked`. One check numbers 150 steps
at most: the open steps past them are in `skipped` too, `why` `limit`. A ticks' file of another
version or shape is exit 1, since what is open is not known, and so is a stories folder that cannot
be read; `digest` then prints nothing on stdout and a line on stderr.

**The digest** is one JSON object:

| Field | Holds |
|---|---|
| `version` | `1`; raised when a field here is renamed or dropped |
| `at` | when it was taken, epoch milliseconds |
| `isAgentsKnown` | as the snapshot's: `false` when `claude agents` gave no list. A story's `state` and `why` and a session's `state` are then read from the story files and the watches alone, so a session at work reads `closed` or `named`; `text` says so, and the session is told to rest no `done` or `outdated` on them |
| `steps` | the open steps, numbered from 1 in the snapshot's order (story by story, newest first within one): `n`, `key`, `story`, `text`, `from`, `at`, `title` (the one `apply` kept, else `null`), `requests`, `watch` and `later` as in the snapshot, `parts` as in the snapshot (new in 0.13.0, not yet stable: `null` for a step whose text has no labels and that the check gave none), (new in 0.31.0, not yet stable) `after` as in the snapshot and `said`, below, `sessions`, below, and (new in 0.21.0, not yet stable) `files`: each file its What to do (its whole text where it has no parts) names by path, below |
| `stories` | one per story that has a step there: `story`, `workspace`, `state`, `why`, `closes` and (new in 0.10.0) `about` as in the snapshot, `since`: the sections of its file after the oldest of its steps' sections, oldest first, the newest eight of them, each `name`, `at`, `final` (a final report), `next` (its `Next:` text, at most 80 characters, else `null`) and `watch` (the words of a watch's `Watch:` line, else `null`), and `earlier`: how many older ones `since` leaves out |
| `skipped` | the keys asked for that are no open step now, and the open steps past the 150, each `key` and `why` |
| `text` | what the check's session reads: the same, in words, with the time it was taken |

A step's `said` (new in 0.31.0, and not yet stable) is what you wrote about it since it was written, the last three, oldest first,
`[{at, text}]`: what you handed a session with that step ("`flowkit-board thread`" below, a question), each made one line. A reply and
Ask's own question are none, nor is a question a session asked. `text` gives each as `The user wrote <time>: "…"`, and what a step
waits for as one `Waits for: …` line that ends `: it can be done now` or `: it still waits`, apart from `Requests:`, so that a merge
that makes a step ready never reads as done; `ask` (below) is told that line too.

A step's `sessions` are the sessions its text names: a name a story file, `claude agents` or an
open watch knows (a section's, a `Next:` line's, a `> discarded` line's, a story's reporter's, a
`> launched` line's, a live session's or an open watch's), with a `-`
or a digit in it, that stands in the text with no letter, digit,
`_`, `-` or `/` on either side (so no part of a path or of a link); never a story's own name, nor one with a `!` (a request: `app!12` is in
`requests`). Each is `name`, `state` and `at`, the first of these that holds:

| `state` | Means | `at` |
|---|---|---|
| `working`, `needs-you` | a session of that name runs, as `claude agents` lists it | its start, or `null` |
| `closed` | it wrote a close: a section of its name that is no watch's | its newest close |
| `idle`, `ended` | a session of that name sits at its prompt, or ended, and wrote no close | its start, or `null` |
| `watching` | an open watch of that name | when it was armed |
| `watch-ended` | a watch of that name wrote its section | its newest section |
| `pending` | its story's last close leaves its start to you (`Next: pending`) | that close |
| `discarded` | a `> discarded` line ended that start | `null` |
| `named` | none of these: a story file only names it | `null` |

A step's `files` (new in 0.21.0, decision 189 of the app's feedback, and not yet stable) are the
paths its What to do names (`~/…`, `$CLAUDE_CONFIG_DIR/…`, `/…`), at most four, as the check is told
of them: `path` as written, `isThere`, `isChanged` (written after the minute of the step's section;
`null` when it is not there), and `holds` and `lacks`: which of the step's lines in backticks that
are no path are a line of it, white space aside, one that stands there only as a part of a longer
line being lacked (`null` when it is not there, or holds more than a megabyte, or could not be
read). A path that is a folder (a `cd`'s) is left out, and so is a slash
command (`/exit`), which reads as a path; neither takes one of the four places. `text` gives them
on the step's `Files:` line, each path there (changed or unchanged since the step, the lines it
holds and lacks) or not there, and the check's prompt reads a file that changed since the step and
holds the line the step asks to put in it as ground for `done`: proposed under Probably done, never
ticked by itself. Nothing of a file's text but those lines goes to the session.

**The check** builds the same digest and, when it has a step, starts one Claude Code session on it:
`claude -p --safe-mode --model sonnet --effort high --tools ""`, with no MCP server, no skill and
nothing saved, for five minutes at most. Safe mode leaves out your CLAUDE.md, hooks and plugins, so
nothing of yours runs and nothing of yours is told about it; it needs a Claude Code that knows
`--safe-mode`. The session reads the digest and nothing else, and answers each number on a line of
its own: `<n> keep`, `<n> done: <why>`, `<n> outdated: <why>`, `<n> shorter: <a title>` or `<n>
unsure: <why>`; and (new in 0.10.0) for a task whose `about` is `null` one line `about <task>: <what
it is for>`, the digest's `text` saying `About: none yet.` under it; and (new in 0.13.0, not yet stable) for a step whose `parts` is `null` one line `<n> parts: <what happened> | <why you> | <what to do>`, the digest's `text` saying `Parts: none yet.` under it. A step with labels of its own, or with the parts an earlier check gave it, gets none. New in 0.15.0, and not yet stable: nor does a line of a watch (the digest writes no `Parts:` under it), and the parts of a step it answers `done` or `outdated` are passed over; and for a step about one person outside the sessions, whom it asks you to message or a colleague who waits on you, one line `<n> person: <their name>`. Its answer names numbers only: flowkit maps each back to its step's key, so an
answer can name no step the digest did not number, and a step's text, whatever it says, cannot
make the session write anything. The check prints one JSON object, every key there whatever
happened:

| Field | Holds |
|---|---|
| `version`, `at`, `isAgentsKnown` | as the digest's |
| `count` | how many steps the session was given |
| `proposals` | in the order of their numbers, one per step the session proposes something for: `n`, `key`, `story`, `text`, `at` (the step's, to hand to `apply`), `answer` (`done`, `outdated`, `shorter` or `unsure`), `do` (what `apply` would do: `tick`, `drop`, `title`, or `null` for nothing), `title` (for `shorter`, else `null`) and `why` (the session's words, else `null`). New in 0.13.0, and not yet stable: a step's `parts` line is a proposal of its own, after its answer's, with `answer` and `do` `parts`, `title` and `why` `null`, and `parts`, `{happened, why, todo}`, each made one line as `apply` keeps it (`null` where the session left it empty), to hand to `apply` as they are, at the top of its change (`{"key", "do": "parts", "at", "happened", "why", "todo"}`), never as the proposal whole, whose own `why` is the session's; every other proposal has `parts` `null`. A `parts` line is no answer: a step it alone names is in `unanswered` |
| `kept` | the numbers it answered `keep` |
| `unanswered` | the numbers it gave no answer that was read: nothing, or only lines in `unread` |
| `unread` | its lines that begin with a number and answer nothing, each `line` and `why`: `number` (no step has that number), `again` (a second answer for a number), `word` (none of the five answers, or one with other words after it than a why or a title behind a `:`, a dash or a full stop), `title` (`shorter` without a title shorter than the step's text), and (new in 0.13.0) `parts` (a `parts` line for a step whose `parts` is not `null`, from 0.15.0 for a line of a watch too, with no word in any part, or with more than three parts; a second one for a number is `again`) |
| `abouts` | new in 0.10.0: what the session says a task with no `about` is for, a task at most once, each `story` and `text` (made one line, white space and control characters one space, at most 200 characters, cut with `…`), to hand to `apply`. A line for a task that has one, that the digest does not list, or with no text is passed over |
| `people` | new in 0.15.0, not yet stable: who waits on a step, by the session's reading, one per step it named someone for, in the order of their numbers: `n`, `key`, `story`, `at` and `person` (one line of at most 60 characters, cut with `…`). A `person` line is no answer either; one for no step's number is unread (`number`), a second for a number `again`, one with no name, or one that names nobody (`none`, `n/a`, `-`), passed over |
| `skipped` | as the digest's |
| `session` | `null` when none was started (no open step), else `model` and `effort` as started, and `id`, `costUsd` and `ms` as the session said them (each `null` where it did not) |
| `error` | `null`, or one word for why the check failed: `claude` (no `claude` on `PATH`), `old` (it does not know a flag the check passes), `timeout`, `failed` (the session failed: not logged in, a refusal, an error), `answer` (it printed no answer, or one that names none of the steps), `ticks` (a ticks' file of another version or shape), `stories` (a stories folder that cannot be read). Take a word you do not know as a failure with its `text` |
| `text` | `null`, or the sentence that goes with `error`, for a person |

A line that begins with no number is passed over, and so are the answer's words around the lines; a
control character in the answer is read as a space.
`done already` is read as `done`, and `not sure` as `unsure`. A number answered twice in other words
is `unsure`, its `why` saying both. `do` is what `apply` takes for the proposal: `done` is a `tick`,
`outdated` a `drop`, `shorter` a `title`, and `unsure` nothing (`null`): it asks for your look, and a
program offers no change for it or lets you pick one. A line of a watch is never dropped, only ticked:
its `outdated` keeps its word and has `do` `tick`. And an alarm of a watch (the snapshot's
`watch.alarm`: it stands whatever becomes of its request, and can be the only one) is never proposed
for removal: its `done` and `outdated` are `unsure`, the `why` saying what the session answered. The
session's instructions are `CHECK_PROMPT` in `hooks/model.ts`: their words may change in any release.

It exits 0 when the session answered, whatever it answered, and when there was nothing to check; 1,
with `error`, when it did not; 2 for a wrong call, printing nothing on stdout. On exit 1 the lists
are empty, but for an answer that names none of the steps: `unanswered` and `unread` say what it
was. A check stopped by a signal stops its session too and prints nothing. A run costs one turn of
one session on Sonnet.

**Apply** takes a JSON list on stdin, one change each, `{"key": "<a step's key>", "do": "<what>"}`:
`tick` (done), `drop` (outdated: the step is ticked and its tick marked a drop), `title` (with
`"title": "<one line>"`, kept over the step's text, which stays as it is; it replaces a title kept
before, so the way back to that one is `title` with it, from the snapshot), and the way back:
`untick` (the tick goes, and a drop with it) and `untitle`. A change to a step may carry `"at"`, the
step's `at` as the check saw it: a program hands on the proposal's, so that a step a newer section
lists again under the same name (a second final report, a session that closed twice) is not changed. It reads the story files as they are
now, takes the ticks' file's lock once, makes each change in the order given, writes the file once
and prints `{"results": [...], "file": <the ticks' file as it is after>}`, a result per change in
the same order: `key`, `do`, `result` and `why`:

| `result` | Means |
|---|---|
| `applied` | made |
| `already` | nothing to make: ticked already (a drop is a tick), not ticked, the same title, no title |
| `gone` | the step as the check saw it is not there now, so nothing is made: no step has that key (a close after the check listed it again under its own name, or reworded it, a final report cut the list, its story's file is gone), or, `why` `again`, a newer section lists it under the same name, its `at` not the one given |
| `refused` | not made; `why` says why: `watch`, a drop of a watch's line (tick it); `title`, a title that is empty, more than one line, holds a control character, or is no shorter than the step's text; new in 0.24.0, `starts`, a `tick`, a `drop` or a `sent` from inside a Claude Code session of a step that is not ticked and holds a session that waits, as `tick` refuses it (above): `flowkit-start done <key>` starts the session and ticks the step, and a start not wanted is ended first, `flowkit-start discard <session> --why <text>`; new in 0.29.0, `chain` and `why`, a session's `drop` ("A session's drop", below), and new in 0.31.0, `kept` (there too). The list's other changes are made |

New in 0.10.0, and not yet stable: `{"do": "about", "story": "<slug>", "text": "<one line>"}`, the
check's `abouts` as they are. Under the same lock it appends `> about to-do-check · <YYYY-MM-DD
HH:MM> · <text>` (the text made one line of at most 200 characters) to `~/.claude/stories/<slug>.md`
while that file has no `> about` line, a launch's or the check's; a launch's line written later comes
before it. Its result has `story` in the place of `key`: `applied`; `already` (the file has one);
`gone` (no such story file); `refused` with `why` `text` (nothing left of it once made one line) or
`story` (its file could not be read). An about is no tick: a list of them alone leaves the ticks'
file as it is and creates none.

New in 0.15.0, and not yet stable: the goal is the snapshot's `about` (above), so a story whose only
`> about` line is a later launch's has none, and the line is appended. With `"replace": true` it is
appended whatever goal the story has (Change…: your words in place of the goal), `already` when
the goal's text is the same. `{"do": "unabout", "story": "<slug>"}` takes the goal off (Remove):
it appends `> unabout to-do-check · <YYYY-MM-DD HH:MM>` while the story has a goal, `already`
when it has none, and `gone` and `refused` `story` as above. A launch's line stays in the file;
the last line `apply` wrote decides.

**A session's drop** (new in 0.29.0, and not yet stable). A `drop` may carry `"why": "<one line>"` and `"by": "<name>"`
(each made one line of at most 200 characters), which the snapshot gives in `drop` and the thread with the drop, and
`untick` puts the step back. New in 0.31.0, and not yet stable: a drop may carry `"with": "<step id>"`, the step that takes this one's
place, which the export gives as `drop.with` and in the replacing step's `replaces`. From inside a Claude Code session (`CLAUDECODE`
is set):

- `why` is required: without one the drop is `refused`, `why` `why`;
- `by` is that session, found among the processes above the command, whatever the change says;
- it takes off its own chain's steps: those first written, or listed now, by a session or a watch that the
  story's `Next:` lines join to it, forwards and backwards. Who launched whom joins nothing. A step of the
  final report's own words is no chain's;
- a session that `handoff`'s sessions file gives a role (a coordinator) is of no chain, whatever it noted in the
  story file, and while it runs the `Next:` lines under its own name join none: it takes a step off on your word;
- it takes off another chain's only on your word: you typed to that session, or answered its question, in the
  last five minutes, or the change names a hand-over of yours to it, `"handover": "<id>"` (one that another session
  handed on is not yours). Else it is `refused`, `why` `chain`. New in 0.30.0 with `handoff` 0.55.0: a line that
  another session types into it with `flowkit-session hand` or `type`, and a question another session's `key` or
  `pick` answered, are not yours (`own` in `handoff`'s mark of the session). `handoff`'s question gate still counts
  them, and so does this rule for a session that started before that release;
- new in 0.31.0, it takes off no step that you put back or chose Keep on since it was written (`kept`), unless your word is with it;
- a step that holds a session that waits is refused before all this (`starts`), but one whose `with` step holds that same session's
  start passes: the session loses nothing.

Your own drop, from the app or a shell of yours, is refused for none of it. Like the rule for a tick it keeps a
session from a slip, no more: a call without that variable is taken for yours.

`flowkit-board apply --dry-run -` (new in 0.31.0) answers the same list with the same `results` and writes nothing, so that a program
can ask first. A drop whose `with` step is not written yet may say `"starts": "<session>"`, the session that step will hold; a drop
that counts reads the file and takes no such word.

New in 0.15.0, and not yet stable: `{"key": "<key>", "do": "keep", "at": <its at>}`, a To Do page's "not
done" on a step the automatic run calls `done` or `outdated`: nothing is ticked, and the step is
noted under `unticked` as an untick notes it, so that the run proposes neither again for it. Its
result: `applied`; `gone` as above.

New in 0.13.0, and not yet stable: `{"key": "<key>", "do": "parts", "happened": "<line>", "why": "<line>",
"todo": "<line>"}`, the three parts of an older step whose text has none ("What a To Do page reads"
above), kept in the ticks' file beside the titles under `parts` (its key's `{happened, why, todo,
at}`) and given by the export as the step's `parts` with `by` `to-do-check`; a later call replaces
them, and `unparts` removes them. Each part is one line of at most 200 characters, cut with `…`; a
part left out or empty is `null`. Its result: `applied`; `already` (the same three); `gone` as
above; `refused` with `why` `parts` (none of the three has a word) or `labelled` (the step's text
has parts of its own, which stand).

New in 0.13.0, and not yet stable: `{"key": "<key>", "do": "sent"}`, a To Do page's Sent on a message: the
step is ticked and its tick notes the send, under `sent` in the ticks' file (its key's time), which
the export gives as the step's `sentAt`; `untick` takes the note with the tick. Its result: `applied`;
`already` (sent before); `gone` as above.

New in 0.15.0, and not yet stable: an `untick` that takes a tick off notes it under `unticked`
("The ticks' file" above), and so does the plain `flowkit-board untick`.

`why` is `null` but for `refused` and that `gone`. `untick` and `untitle` need no step: they put
back what the file holds for that key, whether a step has it now or not, and a list of them alone
reads no story file. A file `apply` creates is born carried, as one a tick creates. It exits 0 with
the results, whatever each was; 1 when the ticks' file is of another version or shape, when its lock
stays held for five seconds, and when the stories folder cannot be read for a change to a step; 2 for
anything that is not a list of such changes. On 1 and 2 it writes nothing and prints nothing on
stdout, and a line on stderr.

### The To Do Check by itself: `check --auto` and its file

New in 0.15.0, and not yet stable. `handoff` 0.38.0's minute pass starts it with `todo_check=on`, at
most every 15 minutes and only while you are at the computer (its README, "The To Do Check by
itself"); you can run it yourself too:

```sh
flowkit-board check --auto     # a look; a check of every open step when something changed; keeps what it says
```

**A look** takes the digest of every open step, as the check does. Something changed since the
last run that answered when the digest holds anything that run was not given: a step (a new one,
one reworded, or one a newer section lists again: a new `key` or `at`); a state of a request a step
names (`open`, `merged` or `closed`; `unknown` is none); a state of a session a step names (`working`,
`needs-you` and `idle` count as one state, each other state as its own; none while `claude agents`
gives no list, so a list that fails starts no run); new in 0.21.0, what a step's `files` say of a file
(there or not, changed since the step, the lines it holds), so the check runs after you paste a
step's line into the file it names; a newer section of a task with a step there. A step ticked since is no news. With nothing changed, the look moves `at` and
`next` and starts no session; else it runs the check over every open step, as `check` does, with two
changes: its session is asked for no `shorter` (one it writes anyway reads `keep`), and a `done` or
`outdated` of a step noted under `unticked` after its `at` reads `keep`. A request a step names
reads `unknown`, which is no news, until a watch or the forge answered flowkit about it (`handoff`
0.38.0's watch poller asks about every request an open step names, a `PR 28` its story's links
resolve too). One run at a time: `flowkit/board-check.lock` holds the run's process and its start; a
run that finds it held by a process that lives, in this boot, and started less than ten minutes ago
exits 3 at once and prints nothing; any other it takes over.

It prints the check's JSON, with one more key, `news`: whether a session ran (with `false`, `count`
is `0`, `session` `null` and the lists empty). Exit 0 and 1 as the check's, 2 for a wrong call, 3
for another run under way.

**Its file**, `~/.claude/flowkit/board-check.json` (under `$CLAUDE_CONFIG_DIR` where that is set),
is written by this run alone, whole, through a rename. Read it as you like:

```json
{"version": 1, "at": 1786712400000, "state": "done", "error": null, "text": null, "next": 1786713300000,
 "session": {"model": "sonnet", "effort": "high", "id": "…", "costUsd": 0.12, "ms": 61000}, "checking": null,
 "facts": ["3f2a…"],
 "steps": {"<key>": {"at": 1786708800000, "answer": "done", "why": "!12 merged at 12:40, as its watch saw it",
                     "parts": null, "person": null, "checkedAt": 1786712400000}},
 "stories": {"side": {"text": "Move the side job onto the new library", "at": 1786712400000}}}
```

| Field | Holds |
|---|---|
| `version` | `1`; raised when a field here is renamed or dropped |
| `at` | when the open steps were last known checked: when the last run that answered took its digest, or a later look that found nothing changed took its own; `null` before any |
| `state` | how the last run went: `done` (it answered, or a look found nothing changed) or `failed` |
| `error`, `text` | the check's `error` and `text` for a failed run, else `null` |
| `next` | the earliest time of the next look: 15 minutes after the last look, an hour after a run that failed |
| `session` | the last run's session, as the check's `session`, else `null` |
| `checking` | `{pid, at}` while a run is under way (its process, when it began), else `null` |
| `facts` | what the last run that answered was given and answered, a short hash each: what a look compares |
| `steps` | each step that run answered, by key: `at` (the step's, as it saw it), `answer` (`keep`, `done`, `outdated` or `unsure`, as the check maps them: an alarm's `done` is `unsure`), `why` (the session's words, `null` for `keep`), `parts` (`{happened, why, todo}`, Sonnet's reading of a step with no parts of its own or kept; `null` for a line of a watch and a step it answered `done` or `outdated`), `person` (the one person outside the sessions the step is about, by the session's reading: whom it asks you to message, or a colleague who waits on you; else `null`) and `checkedAt` (when that run took its digest). A step the session left unanswered keeps the entry of the run before while its `at` is the same |
| `stories` | each task with no goal that run proposed one for: `text` (one line, at most 200 characters) and `at` |

A run that answered replaces `steps`, `stories` and `facts` whole; a failed run, and a look that
found nothing changed, leave them as they were. A step the session left unanswered keeps, of its
facts, those the run before had, and one that no run answered before has none: the next look counts
what changed of it as news, once. Left unanswered by the run before too (`facts` holds a mark of
each step a run left unanswered), it keeps them all, so a step the session never answers starts no
run by itself: the next run something else starts asks it again. Nothing else is written: no tick, no title, no
parts, no goal. What you keep of it goes through `apply`, as a proposal of the check's does.

**What the snapshot gives of it.** A step's `checked` is its entry while the step is open and its
`at` is the entry's, with two changes: a `done` or `outdated` of a step noted under `unticked` after
its `at` reads `keep`, `why` `null`; and `parts` is `null` once the step has parts (its own, or
kept). A story's `aboutProposed` is its entry, as that row says. `todoCheck` is the file's `at`,
`state`, `error`, `text` and `next`, `state` reading `checking` while `checking` names a process
that lives, in this boot, and began less than ten minutes ago; `null` without the file, or with one
of another version. So a proposal is made once and stands while its step does: Keep (`apply`'s
`parts`, `about` or `keep`), a tick or an untick ends it.

### `flowkit-board ask`: one step, one answer

New in 0.15.0, and not yet stable. One Claude Code session on Sonnet answers one question about one
step, started as the check's session is (safe mode, no tools, nothing saved, five minutes at most).
New in 0.26.0: the question and its answer are kept in the task's thread ("`flowkit-board thread`"
below), as a question about that step; an ask that fails keeps nothing. Before, it wrote nothing.

```sh
flowkit-board ask "<key>"                                                  # what is this step, and what do I do about it?
flowkit-board ask "<key>" --question "Is !12 merged?" --before said.md     # a follow-up, after what was said
```

The session is given the step (its text, its task's name and goal, `origin`, and the state of each
request and session it names, as the digest gives them); its story's file from the section that
first listed it to the end, at most 40,000 characters (past that, the start of that section and the
newest part, the middle left out and said so); each file under `~/.claude/stories` its text names by
path (`~/…`, `$CLAUDE_CONFIG_DIR/…` or a whole path; resolved, links too, and none that leads out of the
folder; its story's own file aside), at most four, each at most 20,000 characters, the start kept; what the `--before` file holds,
the questions and answers before, its newest 20,000 characters; and the question, else "What is this
step about, and what should I do about it?". The check's reading is not given: the answer is a
second look, not the same one. Any step the snapshot has, ticked or open.

It prints one JSON object, every key there whatever happened:

```json
{"version": 1, "at": 1786713600000, "key": "<key>", "id": "0123abcd", "answer": "!12 merged at 12:40, so …", "session": {"model": "sonnet", "effort": "high", "id": "…", "costUsd": 0.03, "ms": 41000}, "error": null, "text": null}
```

`id` (new in 0.26.0) is the question's in the thread, `null` where nothing was kept; `answer` is the session's words (Markdown), `null` with an error; `session` as the check's;
`error` `null` or a word, `claude`, `old`, `timeout`, `failed` and `answer` (nothing said) as the
check's, `stories` (the stories folder cannot be read) and `gone` (no step has that key now); `text`
the sentence for a person. Exit 0 with an answer, 1 with an error, 2 for a wrong call, printing
nothing. A run costs one turn of one session on Sonnet.

### `flowkit-board thread`: one task, from its first request to now

New in 0.26.0, with `handoff` 0.51.0, and not yet stable. What happened in one task, in order, with
every question you asked about it and its replies.

```sh
flowkit-board thread <story>                      # a line an event
flowkit-board thread <story> --json               # the same as one object
flowkit-board thread <story> --close <ref>        # one close whole; with --json too
flowkit-board thread <story> --brief              # what a session needs before it answers about the task; with --json too
```

It reads the story file, its thread file (`<story>.thread.jsonl`, `docs/extending.md`, "A task's
thread"), the ticks' file and, new in 0.29.0, what its sessions asked you ("What it reads"); it reads no other story
and asks no session, and starts and writes nothing. Exit 1
with a line on stderr for a task with no story file and for a `ref` it does not hold, 2 for a wrong
call. `--json` prints `version` (`1`), `story`, `token` (it changes when the story file, the thread
file, a tick of the task or the answered cards of its sessions do) and `events`. Each event has `kind` and `at`, epoch
milliseconds, `null` for a `> launched` line without a time. Pass over a `kind`, and a step's `what`,
that you do not know: later releases add some.

| `kind` | Also holds |
|---|---|
| `asked` | a `> asked` line: `launch`, `name`, `where` |
| `launched` | a `> launched` line: `name`, `by` (`{kind, name, session}` as a story's `creator`, or `null`) |
| `question` | a question about the task: `id`, `text` as handed, `steps` (the `id`s of the steps it is about, `[]` for the task as a whole), `name` and `session` (whom it went to; `sonnet` for `flowkit-board ask`), `via` (`hand` or `ask`), `by` (`null` for you, else the session that asked) and `replies`, `[{at, text, name, session}]`, oldest first, each whole |
| `close` | a session's section, or a final report: `ref`, `name`, `session` (its id), `resume` (the command of its `Resume:` line), `final`, `early` (a final report asked early), `did`, `next` (`[{kind, names, text}]`, one for each `Next:` line) and `wrote` (the `id`s of the steps it wrote; of a final report those it did not copy) |
| `watch` | a watch's section: `ref`, `name`, `what` (`pipeline green`), `url`, `next`, `wrote` |
| `told` | a `> told` line: `name`, `text` |
| `need` | a `> need` line, the to-do a running session waits for: `id`, `text` (its one line), `name` and `session` (who waits), `ref` null. A close that lists the same words later does not have the id in `wrote`. New in 0.30.0, and not yet stable |
| `card` | new in 0.29.0: what a session asked you on one card, once you answered: `id` (its call, the `id` of that step in `flowkit-session turns`), `name` and `session` (who asked), `via` (`app` or `terminal`) and `questions`, `[{header, question, answer, notes}]`: `answer` what you picked, several joined by `, `, or typed in its place, `null` for one you left; `notes` what you wrote beside a pick, else `null` |
| `step` | a FOR ME step: `what` (`written`, `ticked` or `dropped`), `id`, `text` (its one line) and `ref` (the section that wrote it; `null` for a tick). A `dropped` one also has `by` and `why`, as the snapshot's `drop` (new in 0.29.0), and, new in 0.31.0, `with`, `{id, text}` of the step that took its place (`text` `null` once no file has it), else `null`: a replaced step is `dropped` too, so a reader that does not know `with` still shows it ended. A tick whose time is not known is not there |

`did` is what a close did in one line of at most 300 characters: its `Did:` line, else the first item
of its DONE that is neither the state line a close opens with (`code left … · safe to close this
session: yes`) nor, where another follows, one that says what became of a branch (`committed yes, pushed
yes`), or of what a section with no DONE says; `null` for none. A review's findings are no event, nor are the lines other tools write.

The cards are those of the sessions a close of the task names (`Session:`) and of those `handoff`'s sessions file has
under the task, which may have no close yet. Whether one was answered, and when (its `at`), the transcript says; a card
nobody answered is not there, nor is one whose transcript is gone. Three limits. `handoff` logs a question only while
handoff.conf names a listener for the answers (`ask_listener`, `docs/ask.md`): without one a task has no cards. It keeps
a session's entry in its sessions file until another session takes its place, or a day after its process is gone: the
cards of a session that ended with no close go with the entry. And Claude Code writes an answer into the transcript some
seconds after it was given: a reader that asks at the answer asks once more about five seconds later.

The lines of the story file keep the file's order, which is the true one: the minute in a heading is
typed by its session. A question, a card and a tick stand where they happened: a question filed an hour
after it was asked stands above what happened in that hour.

`--close` prints `close` in place of `events`: the event with `repo`, `done`, `forMe`, `open` and `left` (each
block's Markdown as written, `null` without it), `rest` (what the section says outside them) and
`hasTranscript`, whether its session has a transcript on this computer. `--brief` prints `about` (the
task's goal, or `null`), `steps` (the open ones: `id`, `key`, `text`, `from`, `at`, and, new in 0.31.0 and not yet stable, `own`,
whether the step is of the calling session's own chain, `false` where no session calls; `kept`, whether you put it back or chose Keep
since it was written, so that nobody asks about it; and `later` and `after` as the snapshot's), `close` (the last
close's event, or `null`) and `questions` (the last five). `tests/fixtures/thread/` has every one of these
answers for a made-up task.

### `flowkit-board version`

New, and not yet stable. It prints the plugin's version, the versions of the snapshot, of the
ticks' file, of the To Do Check's JSON and of `flowkit-board thread`'s, and the runtime it found, a line each; with `--json`:

```json
{"board": "0.26.0", "snapshot": {"version": 1}, "ticks": {"version": 1}, "check": {"version": 1}, "thread": {"version": 1}, "runtime": "bun", "needs": "bun, or Node 22.18 or newer"}
```

`check` (new in 0.9.0) is the version of the digest's and the check's JSON ("The To Do Check"); a
board that has neither verb gives no `check`, which is how a program learns whether to offer it; so it
is with `thread` (new in 0.26.0).

`runtime` is `bun`, `node` or `null`. This is the one verb that needs no runtime: with neither on
`PATH` it still answers, exit 0, with `"runtime": null`, and `needs` says what the other verbs
need (they exit 127 then, with that sentence on stderr).

## Tests

`claude plugin test plugins/board` runs `tests/board.test.ts`, and `python3 -m unittest discover
plugins/board/tests` drives `bin/flowkit-board` (skipped without bun or a Node that runs
TypeScript, but for `version`).
