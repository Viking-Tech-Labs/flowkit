# Extending flowkit

flowkit's plugins meet what is yours (a guard, a hook, a launcher, a script that runs at night) at
a few places. This page lists every one of them: what it is for, what you may read, write or call,
and what is promised to stay. The details of each are in the README of its plugin; the links say
where.

**Stable** below means: its names, arguments, output and exit codes change only in a minor release
whose README notes say so, and a field or a line that is added is no change. Everything this page
does not name is flowkit's own and may change in any release: the other files under
`~/.claude/flowkit/`, the functions of its scripts, the options it sets on tmux panes and windows,
the words of its warnings.

| Seam | You use it to | Promise |
|---|---|---|
| [The flag files](#the-flag-files) | tell every session that you are away, or out but reachable | stable |
| [The launch hold](#the-launch-hold) | make every launch wait while the machine is short of something | stable |
| [Before a restart](#before-a-restart-restart-check-and-the-restart-hold) | ask what a restart of this machine costs now, what to wait for and why one is needed, as text or JSON, and make every launch wait until it has | new, not yet stable |
| [After a restart](#after-a-restart-restore) | bring back the sessions that ran before the last restart and are missing, by a command of yours, and read how it went, as text or JSON | new, not yet stable |
| [The story file's lines](#the-story-files-lines) | read what happened in a story, and add a line of your own | stable |
| [The sessions file](#the-sessions-file) | read where each session runs and which story it is filed under | stable to read, never to write |
| [`flowkit-session`](#flowkit-session-a-session-from-outside) | find a session, read its screen, watch it as frames, type a line into it, press a key, turn the terminal to it, read its last text | stable; `watch`, `key`, `pick`, `last`, `restart`, `read --above` and a text of several lines not yet |
| [The hand-off at a usage limit](#the-hand-off-at-a-usage-limit) | take a session over that a usage limit stopped | stable |
| [`flowkit-launch`](#flowkit-launch-a-session-at-its-kinds-rung) | start a session by hand at the rung your own ladder gives its kind | stable |
| [`remote_control` and `git_push`](#remote_control-and-git_push-what-sessions-go-without) | keep the phone app and pushing off for every session flowkit starts | stable |
| [`flowkit-start`](#flowkit-start-a-start-by-a-program) | start a coordinator, a session, a session that waits for your start or tmux from a program with no terminal, read the workspace list, what waits and the coordinators that run outside a workspace, make a workspace and end a start that waits, as JSON | new, not yet stable |
| [`flowkit-start setup`](#flowkit-start-setup-flowkit-set-up-by-a-program) | set flowkit up for somebody from an app: ask what it would change on this computer, and have it done | new, not yet stable |
| [Workspaces](#workspaces) | group stories and sessions by line of work, and say which group a launch joins | new, not yet stable |
| [The board's JSON](#the-boards-json) | get the stories, their states and what waits for you as data, tick a FOR ME step, and have its open steps checked by one session | stable, versioned; its newest keys and verbs not yet |
| [A launch driver](#a-launch-driver) | run sessions in another multiplexer or terminal than tmux | experimental |
| [The answer channel](#the-answer-channel) | show a session's question outside its terminal, and answer it | experimental, not yet stable |

No key of `~/.config/flowkit/handoff.conf` hooks a command of yours into a session's moments, and
none will: what runs when a session stops, closes or is launched goes in your own hook or shell
function, which calls the commands below, so there is one place to look when something ran. Six
keys of that file are run as a command, each at a moment of its own: `notify`, when the tick has a
reminder that nothing else carried, `rung_cmd` and `account_cmd`, only when you type
`flowkit-launch` ([below](#flowkit-launch-a-session-at-its-kinds-rung)) or a program of yours calls
`flowkit-start` for a coordinator or a session ([below](#flowkit-start-a-start-by-a-program)),
`tmux_cmd`, only when a program of yours calls `flowkit-start tmux`, without `--fresh`, and no tmux server runs, and
`away_cmd` and `back_cmd`, when `away` sets the away flag and when `back` clears the flags,
whichever way either is called ([below](#the-flag-files)). `/handoff:setup` lists the six as they
are set, and `handoff.py conf` never writes the last five.

## Where the commands are

`flowkit-session`, `flowkit-launch`, `flowkit-start`, `flowkit-away`, `flowkit-usage`, `flowkit-ask`,
`flowkit-tmux` and `flowkit-tick` are on the `PATH` of a session's Bash tool. A hook, a timer or a shell outside a session does not have that
`PATH`: `/handoff:setup-tmux` (and the timer's setup) copies them to `~/.local/bin`, and every
session start keeps the copies at the plugin's version. A copy finds the newest installed
`handoff` by itself, so nothing of yours names a version or a path into the plugin cache. Call
them by name with `~/.local/bin` on your `PATH`, or as `~/.local/bin/flowkit-session`. A link of
your own at a copy's place is replaced by the copy: nothing is written to the file it names.

`flowkit-board` is the `board` plugin's command, on that `PATH` where the plugin is installed. The
same setup keeps a copy of it in `~/.local/bin`, which finds the newest installed `board` and runs
it with the same arguments; without that plugin the copy says so and exits 1.

## The flag files

`~/.claude/away` and `~/.claude/awake` (under `$CLAUDE_CONFIG_DIR` when that is set). A file that
is there and young enough is the flag; reading them is always safe.

| File | First line | Means | Counts |
|---|---|---|---|
| `away` | `YYYY-MM-DD HH:MM`, the minute it takes effect; then `by: <name>` and `set: <time>` | you are away: questions are denied, the recommended option is taken, marked "(auto)" | from that minute, for 12 hours after it or after the file's last write, whichever is later |
| `awake` | the time, then `by: <name>` | out but reachable: the computer stays up, questions are asked | for 12 hours from the file's last write |

Write them with `flowkit-away away|awake|back [--by <name>]`, which also tells the running
sessions; a file written raw (`date '+%Y-%m-%d %H:%M' > ~/.claude/away`) works too, in effect at
once, and removing a file clears its flag. `flowkit-away waiting` lists the sessions that wait on
you, a line each. What your own setup adds beside the flag goes into `away_cmd=` and `back_cmd=`
of `handoff.conf` (new in 0.30.0), lines only you write: `away` runs the first when it sets the flag, `back` the
second each time it runs, so `/handoff:away`, `flowkit-away` and an app that calls it all run them;
each says `<key>: ran` or `<key>: failed (<why>); …`, and a failure never stops the flag. Full
text: the `handoff` README, "The flag files and `flowkit-away`: the seam".

## The away log

New in 0.26.0 and not yet stable. With `permission_gate=on` in `handoff.conf` the night gate denies a
permission prompt that opens while you are away, and `~/.claude/flowkit/away.jsonl` (under
`$CLAUDE_CONFIG_DIR` when that is set) gets one JSON line per denial: `at`, `kind` (`permission`),
`away` (the flag's stamp), `session_id`, `name`, `cwd`, `tool_name`, `what`, `count` and
`stopped`. `flowkit-away back` adds a line of `kind` `back` when it listed denials; the denials
after the last such line are the ones the user has not been shown. Read it, never write it, and
pass over a `kind` you do not know. Full text: the `handoff` README, "The night gate".

## The launch hold

While `~/.claude/load-hold` exists, `flowkit-spawn` waits before anything else, looks again every
30 seconds, and launches once the file is gone. Two lines: an ISO time
(`2026-11-13T16:30:00+01:00`), then the reason. A guard of yours writes it (a memory watchdog, a
backup that must not be disturbed) and removes it; a hold longer than two hours rewrites the time,
since an older one is taken for stale and ignored. The launch says `> held <name> · <time> ·
<reason>` in the story file. Full text: the `handoff` README, "Starting the next session: spawn".

## Before a restart: `restart-check` and the restart hold

New, and not yet stable: both commands, their lines, their exit codes and the JSON.
`flowkit-capacity restart-check` reads what a restart of this machine costs now and what to wait for, and
writes nothing (but the answer of your restore check and those of the logins, below), so
a program of yours (a script that restarts the machine at night, an update tool) can run it first:

| Exit | Means |
|---|---|
| 0 | nothing to wait for, nothing to do first |
| 20 | something should end first, or is yours to do first |
| 21 | the sessions are not known (`claude agents` did not answer): ask again |

**Exit 0 does not promise that no command starts over**: a session whose turn is over waits for
nothing while a test run of its own is 40 minutes in. New in `handoff` 0.57.0: a script that must not
lose work goes on only on exit 0 with `cost.level` `none` or `cut` in `--json`. The text's first line is
the cost since then (`Restart: nothing is lost`), no longer the verdict: read the exit code, not the line.

A crash exits 1 and a usage error 2, as with any command. `--json` prints one object, with the
same exit code:

```json
{"version": 1, "at": 1796700000.0, "verdict": "after", "until": 1796702400.0, "hold": null,
 "cost": {"level": "work", "text": "real work is lost: \"Run the E2E suite\", 40 minutes in, would have to …",
          "cut": [{"name": "demo-coord", "sessionId": "cccccccc-…", "kind": "coordinator", "what": "turn"}],
          "lost": [{"name": "demo-s2", "sessionId": "dddddddd-…", "kind": "slice", "what": "command",
                    "title": "Run the E2E suite", "since": 1796697600.0,
                    "why": "\"Run the E2E suite\", 40 minutes in, would have to start over"}],
          "byHand": [{"name": "bg-1", "sessionId": "99999999-…", "kind": "one-off", "why": "it runs in the background"}]},
 "sessions": [{"name": "demo-s2", "sessionId": "dddddddd-2222-2222-2222-222222222222",
               "pane": "main:@1.%2", "kind": "slice",
               "reasons": [{"kind": "wait", "why": "demo-s2 closes about 04:00", "until": 1796702400.0}]}],
 "notes": [{"kind": "note", "why": "1 watch open: they go on after login …", "until": null}],
 "reasons": [{"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": 1796440800.0}]}
```

`verdict` is `safe`, `after` or `unknown`; `until` is the latest wait's time in epoch seconds with
`after`, else null; `hold` is the restart hold in effect or null: `at` and `by`, and for one with `--minutes` all its
file says ([below](#getting-ready-restart-hold-on---minutes)). `sessions` has a
row for every live session `claude agents` lists but the one asking, and one for each launch on
its way, sorted by name. A row's `kind` is `slice` (a story's session), `one-off`, `coordinator`,
`reporter` or `launch` (with a null `sessionId`); `pane` is the tmux pane Claude Code recorded for
the session, null for none; `reasons` may be empty. A reason's `kind` is `wait` (with `until`),
`step` (yours to do first, no `until`) or `note` (what the restart costs: never in the verdict);
`why` is for people and may be reworded. `notes` holds the reasons of no session: your test hold,
the restart hold, open watches and queued launches. `reasons`, at the top, is another list: [why a restart
is needed](#why-a-restart-is-needed-reasons), new in `handoff` 0.56.0. Pass over a key or a `kind` you do not know.

`cost` (new in `handoff` 0.57.0, not yet stable) is what a restart would cost at this moment, whatever the
verdict. `level`: `none`; `cut` (sessions are cut off or need you after it, or something under 10
minutes old starts over); `work` (real work is lost); `unknown` (`claude agents` or `ps` did not answer).
`text` is the sentence of the first line, for people; the first of `notes` has it too, `from: "cost"`.
`cut` has the sessions in the middle of a turn (`what` `turn`) or at an open question (`question`) that
come back by themselves: in a tmux pane, that a restore brings back (your `restore_cmd`, or, new in `handoff` 0.61.0, flowkit's own
way where it knows how the session was started), on a login that is not out. `lost`, the
longest first, is what would have to start over: `what` is `command` (one that works: it uses the CPU),
`agent`, `workflow`, `launch` (a `flowkit-spawn` on its way that is in no queue; `sessionId` null) or
`staged` (devices ready for your test), `title` what it calls itself, `since` when it started (epoch
seconds, null when that is not known). `byHand` has the sessions, idle ones too, that need you after the
restart, `why` in words. A command that only waits or serves is a note of its session, and so is every
entry of `lost` but a launch. The session that asks has no row in `sessions` and is never in `cut`; what it
runs is in `lost`, its notes in `notes`. A login that is out, or ends within 12 hours, is a note with `from:
"login"`; it moves neither the verdict nor the exit code. How each is told: the `handoff` README, "Before a
restart".

New in `handoff` 0.31.0, and not yet stable: tmux's save. `capacity.conf`'s `restore_check =
<command>` (above its first section, the value taken whole, a `#` included) is a command of yours
that says whether the save the restore after login reads holds. `restart-check` runs it from your
home folder with `FLOWKIT_OWN_COMMAND=restore_check` set, and runs none itself under that variable,
so a check that asks `restart-check` gets a note instead of a loop; its process group goes after 10
seconds, and its answer is kept for 60 seconds in `capacity/restore-check.json` (beside it
`login-check.json`, what the logins answered: whether each holds and until when, nothing else). Exit 0: the save holds, and each line it prints is a `note`. Exit 1: it does
not, and each line is a `step` (one, `tmux's save does not hold (restore_check): save it first`, when
it prints none). Anything else: one `step`, `the restore check failed: <why>`. Without the key, one
`note`: `tmux's save is not checked: capacity.conf names no restore_check`. Each of these reasons is
in `notes` and has `from: "restore"`; other reasons have no `from`.

`flowkit-capacity restart-hold on|off` (exit 0; 2 for another word) writes or removes
`~/.claude/capacity/restart-hold` (under `$CLAUDE_CONFIG_DIR` when that is set), JSON with `at`
(epoch seconds) and `by`. While it is younger than the last boot, the gate queues every launch,
a chain's next slice and a watch's launch too, with why `restart hold`; the drain starts none and
`flowkit-capacity start` exits 11. Once the machine has booted again it counts no more, and a
tick removes it as soon as the boot's first pass has read it; new in `handoff` 0.41.0, with a `restore_cmd` the hold after a restart
([below](#after-a-restart-restore)) holds the queue from then on, under its own rule. Read the file to
know that a restart is planned; write it only through the command. New in `handoff` 0.41.0: every
`off` also writes `~/.claude/capacity/restart-hold-off`, `{"at": <epoch seconds>, "by": "<who>",
"bootId": "<the boot's id>"}`, which lifts the hold after a restart for the rest of that boot; a
reader with no boot id takes it as of this boot when its `at` is at or after the boot. Full text: the
`handoff` README, "Before a restart".

### Why a restart is needed: `reasons`

New in `handoff` 0.57.0, and not yet stable: the file, its fields and `reason_cmd`. The tick's pass looks whether
this machine needs a restart, at its first run in a boot and every ten minutes after, and writes what it found to
`~/.claude/capacity/restart-reasons.json` (under `$CLAUDE_CONFIG_DIR` when that is set):

```json
{"version": 1, "at": 1786700100.0, "bootId": "boot-1",
 "reasons": [{"kind": "update", "why": "macOS 27.3.1 waits in Software Update", "since": 1786406886.0},
             {"kind": "own", "why": "the network buffers are nearly full", "since": 1786698900.5}]}
```

`restart-check --json` has the same list as `reasons`, its text a line `reason · <why>` for each, the last ones,
and the board's export as `restartReasons`, `since` in milliseconds. A reason moves neither the verdict nor the
exit code nor the cost, and an empty list means that nothing asks for a restart. Its `kind`:

- `update` is flowkit's own. On macOS: an update of the system that waits in Software Update and is newer than what
  runs, by macOS's own record (`/Library/Preferences/com.apple.SoftwareUpdate.plist`), `since` its first offer, null
  where the record has none; never another program's. On Linux: `/var/run/reboot-required` is there, `since` the
  file's time. What cannot be read is no reason.
- `own` is yours: each line that `capacity.conf`'s `reason_cmd = <command>` (above its first section, taken whole)
  prints at exit 0, 10 lines of 200 characters at most. flowkit judges no memory and no network by itself: say it here.

The tick alone runs `reason_cmd`, one at a time, as `restart-check` runs `restore_check` (above): from your home folder,
its process group gone after 10 seconds, with `FLOWKIT_OWN_COMMAND=reason_cmd`; the rest of its environment is the
tick's, and a timer has none of your shell's variables. When it exits with anything but 0 it claims nothing, whatever
it printed, and leaves a line in `capacity/log.jsonl` (`restart-reasons`, with its `code` and `why`). A reason is its
words: `since` stands while your command prints the same line, and a page where you can put one off knows it by them,
so a figure that moves at every look makes a new reason each time.

Read the file, never write it. One of another boot counts for nothing (its `bootId`, or an `at` before the boot), and
where no tick runs there is none. Show a `kind` you do not know by its `why`.
`plugins/board/tests/fixtures/restart-reasons.ts` is one such file, which handoff's tests hold to the writer.

### Getting ready: `restart-hold on --minutes`

New in `handoff` 0.57.0, and not yet stable: the flags, the file's fields and `save_cmd`.
`flowkit-capacity restart-hold on --minutes <n> [--keep <n>]` is the same hold with an end of its own. It
saves tmux, waits for what runs, `<n>` minutes at most, says when this machine is ready, and holds the
launches `--keep` minutes more (60). Then it is over, restarted or not; the restart itself is yours. Over a
hold that stands it takes that one's place, with new times and a new save; a plain `on` over it changes
nothing, and `off` lifts either. Exit 2 for a number under 1, for either flag with `off`, and for `--keep`
alone. With `--json` every `restart-hold` prints `{"version": 1, "hold": <the hold after it, or null>, "said":
"<the line it prints without>"}`. A session that sets such a hold should end its turn then: that turn is
waited for like any other.

`~/.claude/capacity/restart-hold` says how far it is, and so do `hold` in `restart-check --json` and the
board's `capacity.restartHold` (its times in milliseconds):

```json
{"at": 1786698500.0, "by": "you", "bootId": "boot-1", "os": "26B131",
 "limit": 1786699700.0, "until": 1786703300.0, "readyAt": 1786699704.5, "why": "limit",
 "waits": [{"name": "demo-s2", "sessionId": "aaaaaaaa-…", "what": "turn", "since": 1786699100.25}],
 "steps": ["release your test hold (emulator): flowkit-capacity release --for me"],
 "cost": {"level": "work", "text": "real work is lost: \"Run the E2E suite\", 25 minutes in, would have to …"},
 "saved": {"at": 1786699704.0, "code": 0, "said": "saved 3 panes"}}
```

| Field | Written by | Says |
|---|---|---|
| `at`, `by` | the command | when it was set, and by whom |
| `bootId`, `os` | the command | the boot and the system's build it was set in (on Linux the kernel's release) |
| `limit`, `until` | the command | when it stops waiting, and when it is over; neither moves after |
| `readyAt`, `why` | the tick's pass | when it got ready, null before that: `quiet`, nothing was left to wait for, or `limit` |
| `waits` | the tick's pass | who it waits for, and once it is ready who still worked then: `what` is `turn`, `command`, `agent`, `workflow` or `launch` (its `sessionId` null), `since` null when not known. Never a session at an open question, nor what has run for an hour |
| `steps` | the tick's pass | what is yours to do first, a sentence each: a save that failed, a timer of an older class (where something restores: [nothing would come back by itself](#after-a-restart-restore)), then `restart-check`'s steps |
| `cost` | the tick's pass | `level` and `text` of `restart-check`'s `cost` |
| `saved` | the tick's pass | the last save: when it was over, `save_cmd`'s exit code (null when it did not end in time, or there is none) and what it said |

The pass runs every 15 seconds where the tick does, looks again when a session's status changed and once a
minute, and `waits`, `steps`, `cost` and `saved` are null until it has. Read the file, never write it, by
three rules. **`readyAt` is ready**, not an empty `waits`; a turn that begins later takes nothing back, and
`cost`, renewed until the end, says so. **`steps` hold nothing back**: ready with one left reads "ready, 1
step is yours first". **Past `until` there is no hold**, whatever the file says: the next tick removes it.
Its `panes` and `looked` are the pass's own. `plugins/board/tests/fixtures/restart-hold.ts` is one such file,
which handoff's tests hold to the writer.

`capacity.conf`'s `save_cmd = <command>` (above its first section, taken whole) is a command of yours that
saves tmux now, for your `restore_cmd` to read after the restart. It runs as that one does ([After a
restart](#after-a-restart-restore)), with `FLOWKIT_OWN_COMMAND=save_cmd`, and its process group goes after 120
seconds. Exit 0: saved. Exit 75, on purpose only: there is nothing to save here (no tmux server runs, say)
and it left the save it found alone. Anything else: not saved, which is a step, `tmux was not saved: <its
last line, of its errors first>`. It runs at the first pass, once more when it gets ready, for a session in a
pane that began after the last save, and again a minute after one that failed; never while a restore runs
or sessions from before the last boot are awaited, when a step says what the save waits for and only the
limit makes it ready. Without the key nothing is saved, and `saved.said` says so.

## After a restart: `restore`

New in `handoff` 0.37.0, and not yet stable: the command, its lines, its exit codes and the JSON.
`flowkit-capacity restore` brings back the sessions that ran before the last restart and are
missing (not seen since the boot, not live now, of no recorded close, within 24 hours of the boot, or of an empty start since, below):
by flowkit's own way, or, where you wrote one, by `capacity.conf`'s `restore_cmd`, a command of yours
([Workspaces](#workspaces) has what it should do about tmux). A detached worker runs either, your command
from your home folder, with no terminal and an allowlisted environment, its process group gone after 120
seconds, then waits for the missing sessions that
ran in a tmux pane (`restorable`) to be listed again: until all are back, 30 seconds pass with none
new, or 120 seconds. It runs nothing when none is restorable, and refuses a run while another's
worker lives. With `--detach` it returns as soon as the worker has its job; without, once the run
is over. New in `handoff` 0.41.0: your command exits 75 (`EX_TEMPFAIL`), on purpose only, when it
restored nothing here (a tmux server runs already, say): the run is `declined`, waits for nobody
and marks nobody `tried`. It must not launch through `flowkit-spawn`: after a restart every launch
waits for the sessions from before it, its own too.

New in `handoff` 0.61.0, and not yet stable: **flowkit's own way**, where `capacity.conf` names no `restore_cmd` and
`handoff.conf` no `tmux_cmd` (where only the second stands, nothing restores: `refused`, `no-command`). It takes each missing
session that ran in a tmux pane up again in its folder, in a tab as its launch got one, with what it was started with, from
what the tick noted of it in `flowkit/lines.json` (flowkit's own file, for its owner alone: a command line can hold a key; no
program of yours reads it). One whose start cannot be given again stays, and its `why` says so. What comes back and what
does not: the `handoff` README, "After a restart".

New in `handoff` 0.57.0, and not yet stable: after a restart you got ready for ([Getting
ready](#getting-ready-restart-hold-on---minutes)) the run begins by itself, a tick or two after the
login. The tick's pass starts it, once for one preparation, while all of this holds:

- `before.prepared` in `~/.claude/capacity/running.json` is true: at the last pass before the boot such a
  hold stood, and the login before the boot ended in order (macOS's `last` gives it an end that is no
  `crash`) or the system has another build now, as after an update. What cannot be read is a no;
- the boot's first pass (`before.turned`) is less than 15 minutes ago, and `claude agents` answers;
- `restore.json` has no run of this boot, whoever began it: when the machine goes down while the sessions
  come back, the next boot is yours;
- something restores (not a `tmux_cmd` alone, above), and the timer that launchd runs is of the class `/handoff:setup`
  writes since 0.57.0: what an older one starts would run below the rest of the Mac.

Your command has 300 seconds then, and the wait goes on until 60 seconds pass with nobody new, 300 at most (flowkit's own
way begins no further session after 300 seconds, pressed or not). After an exit 75 such a run waits for the sessions too, since a restore of your terminal's own may
have been first: `done` when all are back, else `declined`. After a crash, or a restart nobody got ready
for, the command is yours to run.

New in `handoff` 0.59.0, and not yet stable: **the day after an empty start.** When flowkit starts a tmux
server itself ([`flowkit-start tmux`](#flowkit-start-a-start-by-a-program), with no `tmux_cmd` or with
`--fresh`, and `new`), the sessions from before the restart that are still missing are put aside: `aside: true` in
`running.json`'s `before.sessions` (no other session there has the key), and looked for until 24 hours after that start
instead of after the boot. A plain `restore`, yours or the one that begins by itself, leaves them alone:
with nobody else missing it is `nothing`, exit 0, and says who they are. `flowkit-capacity restore --beside`
brings them back too, beside the sessions that run now. A `restore_cmd` then finds in its environment

- `FLOWKIT_RESTORE_IDS`: the session ids to bring back, a blank between two, those that ran in a tmux pane alone. It is
  set for `--beside` only, whether a tmux server runs or not.

With it the command opens a window of its own for each id and touches no other pane: a restore of a whole saved
layout would type into the panes of the new sessions. It takes the variable out of its environment
before it starts a tmux server, since every pane of that server would keep it. A command that does not know the
variable needs no change when it exits 75 over a server that runs: the run is `declined` and nobody is
tried. A program offers `--beside` for the sessions with `aside` alone, as the board's `restore.missing` has them
([The board's JSON](#the-boards-json)).

| Exit | `result` | Means |
|---|---|---|
| 0 | `done`, `nothing`, `started` | all back; nothing to bring back; with `--detach`, the worker has its job |
| 22 | `partly` | not all came back: the rest are `tried` |
| 23 | `refused` | not run; `why` says why: `no-command` (nothing restores: a `tmux_cmd` and no `restore_cmd`), `running` (a run is at work), `unknown` (`claude agents` did not answer) |
| 24 | `unknown` | `claude agents` did not answer at the end, or the worker ended with no result |
| 25 | `declined` | new in `handoff` 0.41.0: your command exited 75, it restored nothing here; nobody is tried |

A crash exits 1 and a usage error 2, as with any command. `--json` prints one object always, with
the same exit code:

```json
{"version": 1, "result": "partly", "why": null, "by": "press", "way": "command", "state": "done", "pid": 48211,
 "bootId": "boot-2", "started": 1786699700.0, "ended": 1786699760.0,
 "sessions": [{"id": "00000000-0000-4000-8000-000000000002", "name": "b-s1", "cwd": "/Users/me/notes",
               "pane": "main:@1.%2", "restorable": true, "aside": false, "tried": true, "why": null, "role": "slice", "story": "demo",
               "as": null, "status": null, "login": null}],
 "ran": {"code": 0, "why": null, "lines": ["restored 1 window"], "said": "restored 1 window"}}
```

`why` is set with `refused` alone; `by` (new in `handoff` 0.57.0) is who asked for the run: `press`, this
command, or `prepared`, the tick after a restart you got ready for; null where no run is told of; `way` (new in `handoff`
0.61.0) is what the run is by, `command` or `flowkit`, null where none ran; `state` is
`running` or `done`; times are epoch seconds. A session
is `id`, `name` (else its folder, else the start of its id), `cwd`, `pane`, `restorable`, `tried`,
new in `handoff` 0.59.0 `aside` (true or false: put aside, above), new in 0.41.0 `role` (`coordinator`, `slice`, `reporter`, `one-off`, or null when the
release before turned the file) and `story` (a slice's story, else null), and once back `as` (the id
it runs as, when that is another), `status` and, new in 0.57.0, `login`, all null while it is not. A session's own `why` (new in
`handoff` 0.61.0) is the sentence flowkit's own way has for one it did not bring back, on one line, the command to type in it where
there is one; null for one that came back, while the run is at work, and for a `restore_cmd`'s run. `login` is
`ok`, `out` (it stands at an expired login: type `/login` in it, or in another session of that login), or null
where flowkit does not know it, as for a session outside tmux. The tick asks a login that is `out` again
once a minute while this boot lasts, and writes `ok` into the file once it is, or null when that session has
gone; so `out` is as good as now, and every other field is as the run ended. `ran` is what the command
did (`code`, `why`, `lines`, and new in 0.41.0 `said`: its last line, of its errors first when it
exited other than 0, else of its output first, with terminal sequences and control characters taken out,
null for none), null before it ran; flowkit's own way exits 0 and has as its lines a `<name>: <why>` for each that stayed, then
`<n> of <m> taken up again`. Pass over a key or a word you do not know.

New in `handoff` 0.41.0, and not yet stable: launches wait after a restart. With a `restore_cmd`
set, while a session that ran in a tmux pane just before the boot is missing, the gate queues every
launch with why `restart hold`, the drain starts none and `flowkit-capacity start` exits 11, until
they are back, a restore of this boot has ended (a `declined` one does not count), 15 minutes after
the tick's first pass of the boot (`running.json`'s `before.turned`), or `flowkit-capacity
restart-hold off`. Without one, new in `handoff` 0.61.0, launches wait only while flowkit's own way is at work, from its start,
15 minutes at most: nobody may ever ask for the sessions. Nothing writes the hold itself: work it out from those files, or read the
board's `restore.hold` ([The board's JSON](#the-boards-json)). The run is kept in `~/.claude/capacity/restore.json` (under
`$CLAUDE_CONFIG_DIR` when that is set), the same fields, written `running` before the worker starts
and `done` by it (a run that fails on the way too, as `unknown`): read it as you like, never write it. A reader takes `state: running` only while
its `pid` lives and its `bootId` is this boot's: else that run ended with no result.
`plugins/board/tests/fixtures/restore.ts` is one such file, which handoff's tests hold to the writer.
Full text: the `handoff` README, "After a restart".

## The story file's lines

`~/.claude/stories/<slug>.md` is the record of a story: one `## <session> · <YYYY-MM-DD HH:MM>`
section per close (the `handoff` README, "What a close writes"), and between the sections one line
per event, each starting with `> `:

| Line | Written when |
|---|---|
| `> launched <name> · <time> · by <who>` | `flowkit-spawn` started a session for the story. `<who>` (new in 0.25.0, not yet stable) launched it: `<name> (<session id>)` of the nearest session `claude agents` lists among the launch's parent processes, `a session (<session id>)` where its name is not one word, `you` from outside any session (an app, a terminal, a script of yours); a queued launch keeps who queued it. A watch's launch ends `· launched-by: watch <arm>` instead, and a line from before has neither. The story's first such line, with no section above it, is who made it: the board's export gives it as the story's `creator` ([The board's JSON](#the-boards-json)). New in board 0.20.0 and handoff 0.43.0, and not yet stable: the session the file's newest such line of its name started is the story's while it runs, until a close of its name at or after that line's minute, a `> discarded` line of its name below it, a close of it in another story since, or a newer such line of its name in another story; meanwhile the story reads by that session, whatever its last section says, a final report too. One that ended or is gone changes nothing |
| `> copy <name> · <time> · <folder> · <branch>` | the launch of `<name>` made the task a copy of the project (`flowkit-spawn --copy`, new in 0.60.0, not yet stable): its folder and its branch, once for each copy. Every later session of the task runs there |
| `> queued <name> · …`, `> launch failed <name> · …` | the capacity gate held a launch, a launch could not start (its story's turn did not come, its typed line never ran, the tmux session it goes to may not be made yet), or a queued one failed. New in handoff 0.49.0, and not yet stable: a queued launch that failed six times also gets a section of its own, `## queue-<id> · <time>`, its first line `Watch: <name> not started after <n> tries <HH:MM>`: no session's close, and its FOR ME step holds the start |
| `> launch lost <name> · <time> · <why>` | a queued launch failed and its entry was gone from the queue: nothing starts it again |
| `> held <name> · <time> · <reason>` | a launch waited in the launch hold |
| `> parked <name> · <time> · <first line>` | a launched session sits at a start-up prompt |
| `> retry <session> · <time> · <error> · <details>` | a turn ended on an API error or a usage limit |
| `> limit <session> · <time> · <what>` | what the usage-limit waiter does: `continues at …`, `not continued: …`, an account change, a claim |
| `> remote <session> · <time> · <what>` | Remote Control did not come back after an account change |
| `> watch <name> · … · <time>` | a watch opened, changed or ended |
| `> discarded <name> · <time> · by <who>` | `flowkit-start discard` ended a start the last close left for you ([below](#flowkit-start-a-start-by-a-program)): the board lists it no more. New in 0.26.0, and not yet stable: `flowkit-watch drop` writes one under the section of a watch it drops that would have started that session (`by <who>: its watch <arm> dropped`) |
| `> workspace <session> · <time> · <name>` | a launch found no workspace named in the file and wrote the one it belongs to ([Workspaces](#workspaces)); the last such line is the story's workspace. New in handoff 0.46.0, and not yet stable: `flowkit-watch add` writes one too, the watch's name in place of a session's: the workspace that lists the watch's repository (its main checkout), else that of the session that added it |
| `> dropped <name> · <time> · by <who>` | `flowkit-capacity drop` took a queued launch of the story out of the queue: nothing starts it. `<who>` as on a `> launched` line |
| `> autoclosed <name> · <time> · <reason>` | the tick closed a session of the story by its last reply (`autoclose_reply=` in `handoff.conf`, the `handoff` README's "The tmux kit"); `~/.claude/flowkit/autoclosed.log` has the line that takes it up again |
| `> about <name> · <time> · <line>` | what the task is for, a reminder for whoever comes back to it: `flowkit-spawn --about <line>` (and `flowkit-start session … --about`) writes it after its `> launched` line while the file has no such line of a launch yet, so a task's first launch that says it writes it, once; a queued launch keeps it until it starts. `flowkit-board apply` writes the To Do Check's, `> about to-do-check · <time> · <line>`, for a task with no goal, and new in board 0.15.0 with `replace` in place of its goal ([The board's JSON](#the-boards-json)). Its text is everything after the second ` · `: one line (white space and control characters one space) of at most 200 characters, cut with `…`; no request link is read from it. The task's goal, which the board's export gives as the story's `about`, is the line of the launch that started the story (its first `> launched` line, with no section above it), replaced by each line `apply` wrote after it, an `> unabout` taking it off; a later launch's line says what that launch was for. New in board 0.15.0; before, the first line of a launch, else the check's first. New in handoff 0.31.0 and board 0.10.0, and not yet stable |
| `> unabout <name> · <time>` | `flowkit-board apply` took a task's goal off (its `unabout`, a To Do page's Remove): the task has none until a newer `> about` line of `apply`'s ([The board's JSON](#the-boards-json)). New in board 0.15.0, and not yet stable |
| `> told <name> · <time> · <line>` | `flowkit-session tell` typed a line to the session: its text as typed (new in handoff 0.44.0, a line a session sent opens with `From session <name>, not the user. ` or `From a session, not the user. `), one line (white space one space) of at most 200 characters, cut with `…` (Allow Once's, see `refused`, without its command: ` …` stands for it; new in 0.45.0), everything after the second ` · `; no request link is read from it. New in handoff 0.32.0 and board 0.11.0, and not yet stable |
| `> stopped <name> · <time>` | `flowkit-session stop` (or `tell --stop`) pressed Escape to end the session's turn. New in handoff 0.32.0, and not yet stable |
| `> restarted <name> · <time> · <old model> → <new model> · by <who>` | `flowkit-session restart` ended the session after its turn and brought it back, at work on the new model: exact ids, the old one `a model not recorded` where nothing recorded it. `<who>` is the session that asked, `you` for a call with no session above it. A restart that did not bring it back writes none. New in handoff 0.58.0, and not yet stable |
| `> handover <id> · <name> · <time>` | where a hand-over of `flowkit-session hand` went: a launch for it, `<name>` the launched session's, written before its `> launched` line (before `> queued` for a launch the gate queues); `into` in place of the name for one sent into a task already running (`flowkit-session hand --into`). The file from it down to the next `> handover` line is that target's window, which the board works its state out from; no request link is read from it. New in handoff 0.32.0 and board 0.11.0, and not yet stable |
| `> question <id> · <time>` | a question about the task was filed under it (`flowkit-session hand --about`, `about`, `flowkit-board ask`): its words and every reply are in `<slug>.thread.jsonl` beside the file ([below](#a-tasks-thread)). `<time>` is when it was filed, `<id>` its hand-over's. Once for each question; one filed elsewhere since keeps its line, which then says nothing. No part of a section. New in handoff 0.51.0 and board 0.26.0, and not yet stable |
| `> need <name> · <time> · <session id> · <the step>` | a running session waits for your hands: `handoff.py need <story>` wrote the to-do it waits for, its one line and its four parts on this one line, under no heading, since a section is a close and this session goes on (the `handoff` README, "A to-do mid-run"). A reader takes it as a FOR ME step listed under the session's name: its key is `<slug>|<name>|<its words>`, the one a close of that session gives the same words; it is no section, ends no session's work, and a request link in it is no section's. New in handoff 0.55.0 and board 0.30.0, and not yet stable |
| `> asked <name> · <time> · <who>, <where>` | a launch marked as a person's request, on your word (`flowkit-spawn --asked-by "Dana, Slack"`): written before its `> launched` line, once it starts (a queued launch keeps the mark until then). The mark rides that session and, by name alone, those its chain owes (the board README's "What a To Do page reads"); `<where>` is what follows the first comma, none without one. No request link is read from it. New in handoff 0.35.0 and board 0.13.0, and not yet stable |
| `> priority on · <time> · by <who>` | your priority mark on the task, on your word: `flowkit-capacity priority --story <slug> on\|off`, `flowkit-capacity priority <id\|name> on\|off` for a launch of it that waits, or `flowkit-spawn --priority on\|off` at a launch (`off` in place of `on` takes it off); `<who>` as on a `> launched` line. The last such line counts, until a final report (not one asked early) after it, which ends the mark with the task; the board's export gives it as the story's `markedPriority` ([The board's JSON](#the-boards-json)), and a launch into the task with no `--priority` of its own waits in the queue with it, `on` among the priority ones and `off` among the rest. No request link is read from it. New in handoff 0.46.0 and board 0.23.0, and not yet stable; its cases are `plugins/handoff/tests/fixtures/priority-marks.json`: hold a reader of your own to them |

Stable: the file's place, the section heading, the `Next:` line of a close (a close may carry
several, and since board 0.20.0 and handoff 0.43.0 each counts for its own kind), and for each line above
but `> discarded`, `> dropped`, `> autoclosed`, `> about`, `> unabout`, `> told`, `> stopped`, `> restarted`, `> handover`, `> question`, `> need`, `> asked` and `> priority` its first word and that a name follows
it. The text after that is for people and may be reworded, but for the `· by <who>` that ends a
`> launched` line and the whole of a `> about` line, which are data, new and not yet stable.
`> discarded`, `> dropped`, `> autoclosed` and `> about` are new and not yet stable, as what writes
them.
New, and not yet stable: a close's `Next: pending <name>` with the `Prompt:` line under it is also
kept as data, which `flowkit-start waiting` prints ([below](#flowkit-start-a-start-by-a-program)),
and so is a watch's section that leaves its start to you the same way.
New in handoff 0.40.0 and board 0.17.0, and not yet stable: a watch added again that takes over what
an end of the same watch left you writes a section under that end's name,
`## <name> (re-armed as <new>) · <time>`, with `Next: watching <new>` (the `handoff` README's
"Watches"). A reader takes the part in brackets off the name, as of any heading, reads that `Next:`
as a close's like any other, and lists no FOR ME step of a watch's section that a later watch's
section of its name follows, as the board and `handoff.py` do. From `handoff` 0.48.0 a watch that
slept on its end writes the same section when it wakes, and no step of a watch holds a
`flowkit-watch add` line: one of 0.47.0 or older may (`; to watch it again: …`).
New in handoff 0.50.0 and board 0.25.0, and not yet stable: a close may have a title in front of its
session's name, `## <title> · <session> · <YYYY-MM-DD HH:MM>`. It is that session's close, read by
its name, where the words after the heading's last ` · ` before the time are a session the file
names (a `> launched` line, a `> handover` line, a `Next:` line) and the section has a `Next:` line,
as every close has. Any other heading with a ` · ` in it, a note that ends in a session's name among
them, is read by all its words, as before. A FOR ME step under such a close has the session's name
in its `key` from then on, where it had the whole heading's words: a tick set on it under a board of
0.24.0 or older comes off once. Cases: `plugins/handoff/tests/fixtures/handover-windows.json`.

New in handoff 0.49.0, and not yet stable: a FOR ME step may hold a session's start. Its last words are
then `Starts: <session>`, a line of its own under `What to expect:` and indented as that one is, with one
session's name and nothing after it; marked done, that session starts (`flowkit-start done`,
[below](#flowkit-start-a-start-by-a-program)). Read it only there, at the very end of a step's text, so
that no sentence makes one; a step without it is read as before, and its key, which its one line makes,
is the same with it and without. A step that a Final report copied without the line holds the session
that the newest section before that report names in a step of the same words, a number at their start
aside. The cases are `starts` in `plugins/handoff/tests/fixtures/for-me.json`, beside `steps`: hold a
reader of your own to them. `handoff.py record` refuses a close whose `Next: pending <name>` no step
holds, unless its `Waits:` line reads `your word: <what you said>` (the `handoff` README, "A to-do that
holds a start"). A watch that ends with a session behind it, whatever it watched, and a launch the
queue gave up leave the start the same way: `Next: pending <name>` and one step that ends in `Starts:
<name>`. From 0.49.0 no step of any section holds a line that starts or resumes a session or adds a
watch; one from before may.

New in handoff 0.56.0 and board 0.31.0, and not yet stable: a FOR ME step may say what it does to other
to-dos, each on a line of its own under `What to expect:`, indented as it is, above `Starts:`:
`Replaces: <step>` and `After: <what>` (a line for each) and `Unlocks: <one sentence>`. `handoff.py
record` writes a step that such a line names as `#<id> <its one line>` (`<story>#<id> …` for another
task's) and a request as its URL, so a reader takes an id or a URL at the start of an `After:` as that
step or request and anything else as words; it never looks a step up by its words. A step's `key` and
`id` are the same with these lines and without. A close also says what became of a to-do that it does
not replace, outside FOR ME, a list's `- ` in front or not: `Withdrawn: <step> — <why>` (over without
being done) and `Stands: <step>` (yours to do still). They are written as the session wrote them and no
reader takes them: `record` acts on them once, and what a reader sees is the drop (the `handoff`
README, "What a close writes"; the `board` README, "What a step says of others"). Where a close has no
`Did:` line, a task's page shows its first DONE item as what it did, so these stand behind DONE's items
or under OPEN. The cases are `ties` in `plugins/handoff/tests/fixtures/for-me.json`.

New in handoff 0.51.0, and not yet stable: a close's header may carry `Did: <one sentence>`, under its
`Resume:` line: what that session did for the task, in words for whoever comes back to it.

A line of your own: append `> <word> <session> · <YYYY-MM-DD HH:MM> · <text>` with a word that is
not in the table (your tool's name is a good one). flowkit reads past a line it does not know.
Append whole lines in one write, and only to a file that exists: a story's file is made by its
first launch or close.

A file of that folder whose name has a dot before `.md` is never a story: `<slug>.tests.md` is
the story's test queue, `<slug>.<name>.md` a text a close saved for you to send or paste
(`handoff.py save-text`). Neither the board nor its export nor flowkit's readers take such a file
for a story, so a file of your own beside a story takes a dotted name too. New in handoff 0.27.0
and board 0.7.0, and not yet stable.

### A task's thread

New in handoff 0.51.0 and board 0.26.0, and not yet stable. `~/.claude/stories/<slug>.thread.jsonl`,
beside the story file, holds the questions asked about the task and every reply to them, for good: it
is appended to only, a JSON object a line, never cut and never written again. Read it through
`flowkit-board thread <slug>` ([The board's JSON](#the-boards-json)); write it through
`flowkit-session hand --about`, `about` and `reply` ([below](#flowkit-session-a-session-from-outside)).

- `{"kind": "question", "id", "at", "text", "steps", "name", "session", "via", "by", "filed"}`: `id` the
  hand-over's, `at` when it was asked, `text` as handed, `steps` the ids of the FOR ME steps it is
  about (`[]` for the task as a whole), `name` and `session` whom it went to, `via` `hand` or `ask`
  (`flowkit-board ask`), `by` the session that asked, `null` for you. The last such line of an id counts.
- `{"kind": "reply", "id", "at", "text", "name", "session", "filed"}`: a reply, whole, and who gave it.
- `{"kind": "unfiled", "id", "filed"}`: the question is about other tasks now, or none.

`filed` is when the line was written; times are epoch milliseconds. Pass over a `kind` you do not know.

## The sessions file

`~/.claude/flowkit/sessions.json` is what flowkit knows of each session and no terminal has to
keep for it:

```json
{"sessions": {"<session id>": {"backend": "tmux", "place": "%12", "story": "billing", "adhoc": false,
                               "pid": 4242, "at": 1795810056, "born": 1795810054,
                               "workspace": "billing"}},
 "places": {"tmux %14": {"story": "billing", "adhoc": false, "born": 1795810100, "name": "billing-s3", "by": 4301}}}
```

A session's entry is written at its start and kept for a day after its process went: `backend`
(`tmux`, `background`, or an outside driver's name) and `place` (the place's id there) say where it
runs, `story` which story it was started for (`""` outside one, and for a one-off, which has
`"adhoc": true`), `born` when its launch was typed. New in 0.57.0, and not yet stable: `config`, its
`CLAUDE_CONFIG_DIR` as it spells it, `null` when it has none, which is the login it runs on; an entry
written before has no such key, nor has a background session's, which its launcher writes. New in 0.60.0, and
not yet stable: `launched`, `true` for a session that flowkit started, for as long as that process
runs, over a `/clear` and over a [restart](#flowkit-session-a-session-from-outside) by flowkit too. It is gone once the
session is taken up again any other way, and one started before 0.60.0 has none. `places` holds what a launch wrote for a place
no session has registered in yet; since 0.19.0 with `name`, the session it starts there, and `by`,
the launcher's pid, which make the place that launch's while the launcher runs and for three
minutes from `born`. Stable to read: those keys, with those meanings. New in 0.22.0, and not
yet stable: `workspace`, the [workspace](#workspaces) a session is filed under, absent when
nothing named one (read that as `default`), and `role`, `coordinator` for a session started as
one or tagged so, and `""` once `flowkit-session tag --role -` took it away (read that as none,
like a missing one). A place's entry has `role` too while a launch is starting a coordinator
there (`flowkit-start coord`); the session takes it over as it registers. New in 0.25.0, and not yet
stable: an entry that holds a `role`, a word or the empty one, outlives its day for as long as
Claude Code keeps the session's transcript (`projects/*/<session id>.jsonl` in the same config
folder), so that a session resumed after a restart is filed as it was. Such an entry runs
nowhere until its session registers again: it has no `backend`, `place` or `pid` once its day is
over or another session registers in its place, since after a restart a pane's id and a pid are
soon another's. Also new and not yet stable: a third `backend`, `remote`, for a thread of
Claude Code's Remote Control bridge (`claude remote-control`, which runs a Projects thread as a
session with no terminal of its own). Its `place` is its own session id, and its `story` is `""`:
a thread is started by no launch, and its story is the one its first close records. No key
changed and none was added for it, so a reader of the release before sees a well-formed entry
with a backend it does not know. flowkit's own older code looks an entry up by backend and place
together and so takes none for a pane or for a place of your driver, but for the tmux tick of the
release before, which goes by a session's processes: it still takes a thread for the session of
its bridge's pane, as it always did, and with a `remote` entry shows that pane without its story.
A reader of yours should skip a backend it does not know. `remote` is therefore no name for an
outside driver: `driver=remote` finds none. Never write it:
flowkit replaces the file whole under a lock of its own, and a writer beside it loses entries. To
ask about one session, `flowkit-session locate` reads it for you and checks it against what runs
now.

## `flowkit-session`: a session from outside

New in `handoff` 0.17.0. Three things a hook of yours needs of a running session, whichever driver
it runs under (a tmux pane, a background session, a place of an outside driver), through the code
flowkit's own lines go through:

```text
flowkit-session locate <session> [--json]       where it runs, which story it was started for
flowkit-session read <session> [--rows <n>]     the rows its place shows now, as plain text
flowkit-session read <session> --box            one word: free, or what is in a typed line's way
flowkit-session type <session> <text> [--how free|line|over|escape|command]
                                                one line as its next prompt
flowkit-session tag <session> [--workspace <name>] [--role <word>]
                                                its workspace and its role (new in 0.22.0)
flowkit-session key <session> <key>...          keys pressed where it runs (new, not yet stable)
flowkit-session pick <session>                  the terminal turns to its place (new, not yet stable)
flowkit-session last <session> [--json]         the last text it wrote (new, not yet stable)
flowkit-session watch <session>                 its screen as frames, while it is read (new in 0.26.0, not yet stable)
flowkit-session read <session> --above <n>      the rows that scrolled off it (new in 0.26.0, not yet stable)
flowkit-session key <session> --hex <bytes>     one key by a terminal's bytes for it (new in 0.26.0, not yet stable)
flowkit-session turns <session> --after <ms> [--json] [--earlier]
                                                its turns since a time (new in 0.26.0, not yet stable);
                                                --earlier (new in 0.30.0): those of its name's sessions
                                                before it too
flowkit-session stop <session>                  ends its turn with one Escape, only while it works and
                                                asks nothing (new in 0.32.0, not yet stable)
flowkit-session tell <session> <text> [--stop]  one line while it runs: queued at work, its next prompt
                                                when idle; --stop ends the turn first (new in 0.32.0,
                                                not yet stable)
flowkit-session leave <session>                 the command auto mode refused, on which it ended its
                                                turn, waits on you no more: its `refused` is `null`
                                                (new in 0.45.0, not yet stable)
flowkit-session hand <session> <text>           hands it a piece of work: typed as `type` types it,
                                                `[hand-over <id>]` at its end, and recorded (new in
                                                0.32.0, not yet stable)
flowkit-session hand --into <story> [--handover <id>]
                                                a hand-over sent into a task already running: its
                                                `> handover` line (new in 0.32.0, not yet stable)
flowkit-session hand <session> <text> --about <story>[#<step id>]
                                                handed over as a question about a task, once for each
                                                task or step (new in 0.51.0, not yet stable)
flowkit-session about <hand-over id> <story>[#<step id>]...
                                                files a hand-over under those tasks and no other;
                                                `-` under none (new in 0.51.0, not yet stable)
flowkit-session reply <hand-over id> -          one more reply to it, on stdin (new in 0.51.0, not
                                                yet stable)
flowkit-session restart <session> [--model <model>] [--effort <level>] [--within <minutes>] [--yes] [--dry-run] [--json]
                                                ends it after its turn and resumes it in its pane on
                                                that model (new in 0.58.0, not yet stable)
flowkit-session restart <session> --off         calls off a restart that still waits (the same)
```

`stop` and `tell` are what an app's Stop and its line to a session call. Each reads the session file
and the screen again right before its key, under a lock of the session's own that it takes without
waiting (`another stop or line is under way`): `stop` presses only where Claude Code says `busy` and
the screen shows `esc to interrupt` below the prompt box with no dialog there, and counts the turn
stopped once the transcript has Claude Code's interrupt from after the press; `tell --stop` types its
line only after that, as the next prompt, so an Escape never ends a turn that has read it. Both refuse
once the session's close is recorded (a line would start it again; the close's last steps would be
cut), and `tell` while a usage limit or an API error has stopped it (flowkit's waiter or `continue`
types into that box). A line goes into the story file as `> told`, a stop as `> stopped`
([The story file's lines](#the-story-files-lines)), so its coordinator sees them. New in handoff
0.43.0, and not yet stable: a line `tell` types, into a session with a story or without one, is
noted in `~/.claude/flowkit/told.jsonl` (under `$CLAUDE_CONFIG_DIR` when that is set), one JSON
object a line, never its text: `{"session": "<session id>", "name": "<name>", "at": <epoch ms>,
"sha256": "<hex>"}`, the digest of the line's UTF-8 with each run of white space one space and none
at either end, as Python's `" ".join(text.split())` leaves it. A prompt hook of yours can tell such
a line from one typed at the session's terminal by it: the session reads it at once when idle, at
its next pause when at work. The note goes in before the keys and comes out again when the line is
refused, so a refused line is noted nowhere; one that cannot be written stops no line; a note
leaves the file 8 days after its `at`. New in handoff 0.44.0, and not yet stable: a line a Claude Code
session sends opens with flowkit's own words, `From session <name>, not the user. `, before the text on
the same line, `<name>` the nearest session among the processes above `tell` (never `CLAUDE_PID`);
`From a session, not the user. ` where that name is no one word, where `CLAUDECODE` is set and where the
processes cannot be listed. No option sets or drops them; the app and the user's own terminal type
the line as given. The `> told` line and the note's digest are of the line as typed. Their lines and exit
codes: `flowkit-session stop --help`, `flowkit-session tell --help`. Seen on Claude Code 2.1.340: a
line typed while a turn runs is queued (`⎿ Queued`) and taken at the next tool's end within that
turn; an Escape with a line queued ends the turn and sends the line at once as the next prompt.
New in handoff 0.47.0: the away line `flowkit-away nudge` types and the last call `away` types
are noted in told.jsonl the same way; they carry no `From session` words, so a hook tells them by
their note alone. So is, new in 0.55.0, the `Done by me:` line your `flowkit-start done` types.

`hand` is what an app's Hand over calls. The text is typed as `type --how free` types it, with the
hand-over's id at its end (`[hand-over <id>]`, eight hexadecimal digits) so that the session can name
it, and once typed one line goes into `~/.claude/flowkit/handovers.jsonl`: `{"id", "at", "session",
"name", "workspace", "text"}`, `at` in epoch milliseconds from before the typing, `text` as given,
without the id. It prints the id; refused as `type` is refused, it writes nothing. A line leaves the
file at the first hand-over 8 days after its `at`, which writes the file again whole through a
temporary file. Where the work went is a `> handover` line in each story's file ([The story file's
lines](#the-story-files-lines)): `flowkit-spawn --handover <id>` writes one for its launch, and
without the option, the launching session's newest hand-over read in the turn it is in: in the
prompt that began the turn, or in a line queued while it worked; `hand --into <story>` writes one
for a hand-over sent into a task already running, the one `--handover` names, else the calling
session's newest read the same way. What a session starts in a later turn, whatever began it (a
task's notice, another session's message, a /command of yours), is not counted to a hand-over it
read before: there it names the hand-over with `--handover`, as does a session that reads two in
one turn, since the newest is all the fallback finds. The board works each target's state out from
there (`handovers` in [The board's JSON](#the-boards-json)).

New in handoff 0.51.0, and not yet stable: a hand-over as a question about a task. `hand --about
<story>[#<step id>]`, before the text and once for each task or step (`#` and a FOR ME step's `id` in
the board's export), types the same text and files it in each task's thread ([A task's
thread](#a-tasks-thread)); the line in `handovers.jsonl` has `about`, `[{"story", "step"}]`, and `by`
where a session ran `hand`. Exit 5 with nothing typed for a task with no story file; a step the file
does not hold refuses nothing. `about <id> <story>…` files one afterwards, with the replies it has: the
list is the whole of it and the last call wins, `-` in its place files it under none, the same list
again changes nothing, and exit 5 names an id, a task or a step nobody has. Its line may have left
`handovers.jsonl` by then: a thread that holds it is enough. A reply is what the turn that read the
hand-over said from there on, which the Stop hook keeps in `handover-replies.jsonl` (`text`, the turn's
last text, at most 4,000 characters, and `whole`, where that is more) and in each thread, whole; `reply <id>
-` adds one from its standard input, a later one or one for each hand-over where a turn read several, and
the Stop hook adds none to a hand-over its session has replied to by then.

`<session>` is a session id, a name as `claude agents` lists it, or a process id (digits alone).
New in handoff 0.54.0, and not yet stable: `last` and `turns` take the id of a session that has ended too.
A hook gets the first as `session_id` on its standard input and the last as `$CLAUDE_PID`.

**`locate`** prints `key: value` lines, or one JSON object with `--json`:

```text
session: 0a1b2c3d-0000-4000-8000-00000000000d
name: billing-s2
pid: 4242
kind: interactive
status: idle
cwd: /Users/me/repo
backend: tmux
place: %12
place_pid: 4100
copy: no
story: billing
workspace: billing
role: -
rc: https://claude.ai/code/session_01AbCdEf
```

`status` is Claude Code's own word, passed on from the session's file: `idle`, `busy`, `waiting`
or `shell` today, so test for the one you need. `place_pid` is the process the place itself started
(a pane's shell): when it is the parent of `pid`, the shell takes the keyboard back once the
session ends. `-` (JSON `null`) stands for what is not known. It exits 4, with the same lines and
no place, for a session that runs where flowkit cannot reach it. `workspace` and `role` are new
in 0.22.0: what the session's own entry says ([Workspaces](#workspaces)), `default` when
nothing named a workspace.

New, not yet stable: `rc`, the session's Remote Control link, the one `flowkit-spawn` prints as
`rc=` at a launch, `-` (JSON `null`) while the session has none. It is read from the file Claude
Code keeps of the session, so it is the link as it is now, also after it went and came back. And
`backend: remote` with the session's own id as `place`, for a thread of the Remote Control bridge
(`claude remote-control`, a Projects thread). Such a session has no terminal of its own, and the
pane above its process is its bridge's, where a typed line would reach the bridge. flowkit knows
one by two signs: a bridge among the processes above it, and the bridge's `--sdk-url` on its own
command line. With both it is `remote`; with one it has no place and `locate` exits 4; with either
it is never found in the pane. `read` says `no screen` for a thread, `type` and `read --box` say
`no prompt box`, and `key` and `pick` exit 4.

**`type`** types only into a free prompt box unless told otherwise: on screen, empty, no dialog
below it, not in copy mode; a background session that is neither at work nor waiting on a prompt is
resumed with the text. It prints the place's id, or why nothing was typed (exit 5): `copy mode`,
`no prompt box`, `dialog`, `draft`, `waiting`, `busy` (a launch or a restart of flowkit's own has the pane), and, new in
0.58.0, `it is being restarted`, which `tell`, `stop` and `hand` say too. `--how line` types without a look, `over`
clears a half-typed line first, `escape` sends Escape first (it ends a question's turn), `command`
is for a slash command. `read` and `type` take `--place <id>` in place of a session, for a place of
the configured driver with no session in it: a shell that should start one, say.

```sh
flowkit-session type --place %12 --how line "claude --resume 0a1b2c3d-0000-4000-8000-00000000000d"
```

New, not yet stable: a text of several lines is one prompt. It is pasted, not typed, so that no
line's end is an Enter of its own, and Enter follows once: tmux puts the paste in brackets where
the program in the pane asked for them, as Claude Code does (a shell that did not ask gets the
lines one by one, as from a terminal's paste); an outside driver gets the text in those brackets
in one `type` request; a background session takes it as it is. A pane in copy mode takes no paste,
whatever `--how` says (`copy mode`, exit 5): there it would arrive without its brackets and
without the Enter.

```sh
flowkit-session type billing-coord "Import last month's export.
Rows without a date get the file's own."
```

**`key`** (new, not yet stable) presses keys where the session runs, with no look at the screen
first: the answer to a dialog, which `type` refuses.

```sh
flowkit-session key billing-s2 down enter    # a permission prompt: one row down, and confirmed
flowkit-session key --place %12 1            # a start-up prompt, in a pane where no session runs yet
```

One to eight keys, pressed in the order given, half a second apart (keys that arrive together are
read as a paste). The keys: `enter`, `escape`, `tab`, `space`, `backspace`, `up`, `down`, `left`,
`right` and `0` to `9`. It prints the place's id, or why not (exit 5): `copy mode`, `not typed`.
A key that is not in the list is exit 6, with the word on standard error and no key pressed, so a
caller written for a later list can tell "this flowkit does not know that key" from a call that
is wrong. Exit 4 also for a session no terminal shows: a background session, a thread.

`--hex <bytes>` (new in 0.26.0, not yet stable) presses one key by the bytes a terminal sends for it, in
place of the names: two hexadecimal digits a byte, 1 to 256 bytes.

```sh
flowkit-session key billing-s2 --hex 1b5b41    # the up arrow: ESC [ A
flowkit-session key --place %12 --hex 78       # the letter x
```

It is for a program that shows a terminal of its own: such a program is handed exactly those bytes
for every key, so it needs no table of names, and no name stands for a letter. The bytes reach the
session's program whole, in one read: an arrow's three, read apart, are an Escape and two letters.
One call is one key. The bytes of two keys in one call are read together as well, which Claude
Code takes for a paste, and an Escape with a key behind it for that key with Alt. It prints and
exits as with names (`copy mode`, `not typed`, exit 4) and never with 6: digits that are no bytes,
more than 256 of them, or a name beside them are a wrong call (exit 2). An outside driver gets the
bytes as the characters of one `type` request, and cannot be handed byte 0 (`not typed`).

**`pick`** (new, not yet stable) turns your terminal to the session's place:

```sh
flowkit-session pick billing-s2
flowkit-session pick --place %12
```

In tmux the client you used last goes to the pane's tmux session, its window and the pane, from
whichever tmux session it shows; an outside driver is asked with its `pick` request. It prints the
place's id, or why not (exit 5): `no client` when tmux runs and no terminal is attached to it,
`not picked` when the driver refused. Exit 4 as for `key`. It does not bring the terminal's own
window to the front: that is the caller's to do.

**`last`** (new, not yet stable) prints the last text the session wrote, read from its
transcript: its last run of text with no tool call in between, whatever came after it, of which
the last 8000 characters are kept, from the start of a line. `--json` prints one object:

```sh
flowkit-session last billing-s2 --json
```

```json
{"session": "0a1b2c3d-0000-4000-8000-00000000000d", "text": "The export has 14 rows without a date."}
```

`text` is `null`, and the plain form prints nothing, for a session that has written none, both
with exit 0. The transcript's last megabyte is read first, and further back only while that
holds no text. Later versions may add keys.

**`watch`** (new in 0.26.0, not yet stable) writes what a session's place shows for as long as somebody reads
it: the frames from which a program that has a terminal view of its own draws the session live.

```sh
flowkit-session watch billing-s2
```

It looks at the place about four times a second and writes a **frame** at its first look, at
once, and after every look that found the screen, the cursor or the size changed. While nothing
changes it writes nothing, not a byte. A frame is one line: a JSON object in ASCII, ended by a
line feed. This one is a place of 20 columns and 3 rows, the cursor behind its prompt:

```json
{"cols": 20, "rows": 3, "x": 2, "y": 2, "cursor": true, "data": "\u001b[?25l\u001b)0\u000f\u001b[H\u001b[0m\u001b[2K\u001b[1mbilling\u001b[0m\r\n\u001b[0m\u001b[2K14 rows\r\n\u001b[0m\u001b[2K> \u001b[0m\u001b[3;3H\u001b[?25h"}
```

| Key | What it holds |
|---|---|
| `cols`, `rows` | the size of the place, in cells |
| `x`, `y` | the cursor's column and row, counted from 0 |
| `cursor` | `false` while the program in the place hides its cursor |
| `data` | what a terminal of that size is fed to show the screen |

`data` holds these and nothing else, in this order:

1. the cursor hidden (`ESC [ ? 25 l`), the line-drawing set named as the terminal's second
   character set (`ESC ) 0`) and the first one shifted in (byte 15), and the cursor sent home
   (`ESC [ H`);
2. every row of the screen from the top, a carriage return and a line feed between two rows. A row
   is: the attributes off (`ESC [ 0 m`); the row erased (`ESC [ 2 K`); what the rows above left
   set, as one `ESC [ … m`, where they left something; then the row as tmux's `capture-pane -e -N`
   prints it, which is its text, its changes of attributes (`ESC [ … m`), a link's `ESC ] 8` and
   the blanks it ends on. A tab the program wrote is a tab (byte 9; tmux 3.5 and later), and a
   cell of the line-drawing set stands between a shift out (byte 14) and a shift in (byte 15).
   One thing is not as tmux prints it: overline, which tmux writes as `5:3`, comes as `53`;
3. the attributes off, the cursor's place (`ESC [ <y+1> ; <x+1> H`) and, when `cursor` is true,
   the cursor shown again (`ESC [ ? 25 h`).

A row is erased before it is drawn and never after: behind a row as wide as the screen the cursor
waits on the last column, which an erase to the end of the line would take. And tmux writes a
change of attributes once, not again on the next row, so a row that goes on in the colour of the
one above starts with that colour put back. It does the same with the two shift bytes: a run of
line-drawing cells that goes over a row's end is shifted out once, and one the screen ends in is
not shifted in again, which is why every frame starts by shifting in.

Every frame draws the whole screen, so a frame needs none of the frames before it: feed each to
your terminal as it comes, or only the newest. A change of size is a frame like the others, with
other `cols` and `rows`: give the terminal that size before you feed it. Later versions may add
keys.

What it shows is the place as its program draws it. A pane in tmux's copy mode comes with the
program's screen and the program's cursor, not as the copy mode scrolls it. And the place is
watched, not the session: a pane whose session has ended is shown on, with its shell. `--place
<id>` watches a pane with no session in it. It carries no rows from above the screen: `read
--above` has those.

It runs until you end it, or the place does:

| Exit | When | What it writes |
|---|---|---|
| 0 | you closed its output, which it finds at once, also while nothing changes; or you sent it `TERM`, `INT` or `HUP` | nothing more. A last line without its line feed is no frame: the signal came while it wrote |
| 7 | the place it showed is gone: the pane was closed, or tmux ended | one line on standard error, after at least one frame |
| 5 | at the first look the place shows no screen: a background session, a thread, a place of an outside driver, a pane tmux does not have | `no screen` on standard output, and no frame |
| 4 | the session runs in no place | one line on standard error, and no frame |

and 1, 2 and 3 as for every command. Each look is one short `tmux` command, and nothing is left
running behind it. `plugins/handoff/tests/fixtures/watch/` holds a recorded stream to build a
reader against: `shots.json` is four looks tmux gave at a pane (a prompt box, a letter typed into
it, a dialog whose chosen rows are coloured to the screen's edge, the same after the pane got
smaller), and `stream.jsonl` the four frames `watch` wrote for them. flowkit's tests hold the one
to the other.

**`read --above <n>`** (new in 0.26.0, not yet stable) prints the rows above the screen in place of the
screen's own: the `n` nearest it (1 to 10000), the oldest first, as plain text. They are what has
scrolled off a tmux pane, of which tmux keeps as many as its `history-limit` says.

```sh
flowkit-session read billing-s2 --above 200
```

Fewer rows come where fewer are kept, and none, with exit 0, where nothing has scrolled off; a row
of the screen is never among them. `no screen` (exit 5) where the backend keeps none: a background
session, a thread, a place of an outside driver. It goes with `--place`, and not with `--rows` or
`--box`.

**`turns`** (new in 0.26.0, not yet stable) gives what a session did since a time, for a program that draws
it as a chat: each of its prompts, each step it took in one line, its runs of text and the reply
that ended each turn, every one with its time, read from its transcript. `--after` is a time in
epoch milliseconds, and every turn that has a line at or after it is given whole, from its
prompt: a poll with the time a text was sent gets the turn that answers it, also when that turn
began before. `--json` prints one object, `{"session", "after", "turns"}`; without it a line each,
`HH:MM you: <text>`, `HH:MM · <step>`, `HH:MM <text>` and `HH:MM <how it ended>`.

```sh
flowkit-session turns billing-s2 --after 1796403660000 --json
```

A turn:

- `id`: the prompt's line in the transcript (its `uuid`), the same at every poll. `at`, `from`
  and `text` are the prompt's: `from` is `you`, `flowkit` (a line flowkit types), `task` (a
  background task's notice), `agent` (a subagent's report), `session` (another session's
  message), `schedule` (a scheduled task's prompt) or `other`. A text is cut at 20,000
  characters, ending in `…`. A `/command` the model answered (a skill, a command of your own)
  is a prompt from `you`, its `text` the command and its arguments (`/import-check December`),
  and a notice Claude Code writes itself (a session you sent a message is idle) one from
  `other`: these two and a scheduled task's are a turn from the model's first text, step or
  error on, not from when they were sent.
- `state`: `running`, `done`, `interrupted` (Escape), `error` (an API error or a usage limit),
  or `stopped` (a prompt came with no end before it, or the session's process is gone). `end` is
  the time it ended, `null` while it runs. A turn that went on after an error (Claude Code goes
  on by itself when a connection is lost mid-response) is `running` again, the error among its
  `items`.
- `reply`: the run of text that a turn no longer running ended on, `null` while it runs, and
  when it wrote none or a step or an error came after its last (an Escape during a step).
- `items`, in the transcript's order: `{"kind": "text", "at", "id", "text"}`, a run of text with
  no step between its parts; `{"kind": "step", "at", "id", "line", "error"}`, a tool's call as
  its name and its input's most telling field (`Bash: Import the November rows`), at most 200
  characters, `error` true or false once its result is in, `null` before (the tool's output is
  never given); `{"kind": "prompt", "at", "id", "from", "text"}`, a text sent while the turn
  ran, which Claude Code hands to the running turn; `{"kind": "error", "at", "id", "text"}`.

Times are epoch milliseconds from the transcript; they are not in order within `items` (a text
typed while a turn runs carries the time it was sent). Left out: a reminder or other text Claude
Code adds (`isMeta`, except another session's message and a prompt of Claude Code's own), a
`/command` Claude Code ran itself (`/model`) and a `!` line with their output, a subagent's own
lines, the summary a compaction writes, thinking. To tie a reply to a
text you sent at time T with `type`: poll `--after` T, and the first prompt from `you` at T or
later (allow a second or two), its text the same once whitespace is folded, is yours; a turn's
`reply` answers every prompt in it, its first and those in its items. The transcript's last
megabyte is read first, and further back, 64 MB at most, while the first prompt read is not
older than T: a turn whose prompt lies further back is given from there, its `id`, `from` and
`text` `null`. `turns` is `[]` for a session with no transcript. Exit 0 either way, 2 without
`--after` in digits, 3 without a session.

New in 0.54.0: the id of a session that has ended gives the same, from its transcript: `turns <id> --after 0
--json` is its whole history (of a transcript longer than 64 MB, the end), a turn its end cut off `stopped`. By
its id alone, such as a close or a card in `flowkit-board thread` has it (`session`): a name finds only what
runs, since names repeat, and exits 3, as an id with no transcript does. `last` answers for such an id too. About half
a second, and a second or so for a transcript of tens of megabytes.

`--earlier` (new in 0.30.0, not yet stable) adds a coordinator's day across a restart: the turns
since the same time of the sessions that went by the same name before this one (a transcript is
named by its last `agent-name` line, else its first `custom-title`), oldest first, each that has a
turn since then and whose first line is older than this session's, but not one the sessions file
has filed under another workspace than this one. `--json` then adds `earlier`, a list of
`{"session", "turns"}` (`[]` for none), its turns as above, the last one's `stopped` where it never
ended; without `--earlier` the object is as it was. The lines put `== <session id>, earlier` over
each of those sessions and `== <session id>` over this one's, when there is an earlier one. Every
transcript written since `<ms>` is searched for its name (a day of ninety transcripts, 580 MB, in
under a second), so ask when a day is opened, not at every poll, and not from a time far back.

`plugins/handoff/tests/fixtures/turns/` holds a made-up `transcript.jsonl` with one of each line
`turns` reads or leaves out, and `turns.json`, what `turns --after 1796403660000 --json` prints
for it; flowkit's tests hold the two to each other, so a program's tests can replay them.

**`tag`** files a running session under a [workspace](#workspaces), gives it a role, or both:
`flowkit-session tag billing-coord --workspace billing --role coordinator`. The name is `default`
or one of `workspaces.conf`; the role is a word of your own, `coordinator` being the one flowkit
writes itself, and `--role -` takes it away. It prints `workspace: <name>` and `role: <word>` as
they are now, and exits 5 with `no workspace named <name> in <file>` for one that is not listed.
What the session spawns from then on goes to its workspace. Not yet stable, like the rest of
workspaces.

**`restart`** (new in 0.58.0, not yet stable) ends a running session once its turn is over and resumes the same one in its tmux
pane, on the model named. It is a call's alone: no tick and no watch of flowkit's makes one. What it cuts is said first, and
`--json` gives that as one object, here of exit 8, with nothing ended:

```json
{"session": "0a1b2c3d-0000-4000-8000-00000000000d", "name": "billing-s2", "status": "shell", "model": "claude-opus-5-6", "effort": "high", "cuts": [{"id": "b0a1b2c3d", "what": "command", "title": "Run the E2E suite", "since": 1798190400}], "rearm": [{"what": "monitor", "title": "Watch the pipeline"}], "text": "cuts \"Run the E2E suite\", 40 minutes in; 1 Monitor stops and is armed again (\"Watch the pipeline\"); once the user says yes: the same command with --yes"}
```

| Key | What it holds |
|---|---|
| `session`, `name`, `status` | the session's id, its name (`null` for none) and Claude Code's word for what it does |
| `model`, `effort` | what it is resumed on: the call's, else what it runs on now; after exit 0 the model of its first answer. `null` where the call was refused before they were read |
| `cuts` | what is lost for good and needs the user's yes, each `id`, `what` (`command`, `workflow`, `refused`, `flag` or `variable`), `title` and `since` (epoch seconds, `null` for the last two) |
| `rearm` | what stops and is armed again by the session itself, each `what` (`monitor` or `wakeup`) and `title` |
| `text` | the line the plain form prints: a sentence to show or relay as it stands |

Show `text`, and call again with `--yes` once the user agreed: it counts for the same caller and for what was named. Without a
cut the same call goes ahead. The call lasts until the session's first answer, `--within` minutes and more; killed, it stops
nothing of the restart. Its exit codes beside the common ones: 0 also for `--dry-run` with nothing to cut and for a session
that restarts itself, 5 with the session as it was, 8 for a cut nobody agreed to, 9 for a session that ended and is not back,
or not at work, where the same command on the ended session takes it up again. From the signal until it is listed again
`claude agents` does not have it. `flowkit-capacity` counts it as busy meanwhile, under the process id of what restarts it, so that
its slot and its leases stay; a program that reads `claude agents` itself sees it leave and come back. The rest is in `flowkit-session
restart --help` and the `handoff` README, "Restarting a session".

Every command exits 0 when done, 1 when the driver's program did not answer (or the plugin is not
installed), 2 when called wrongly, 3 when no session answers to the word or more than one does, 4
when the session runs in no place flowkit reaches, and 5 when it was not done, with the reason as
the one line it prints; `restart` alone exits 8 and 9. `flowkit-session <command> --help` has each command's output in full.
Stable: the commands, their arguments, the keys `locate` prints, the reason words and the exit
codes. Not yet stable, and so not in that promise: `key` with its `--hex`, `pick` and `last`, their
reason words (`no client`, `not picked`) and `key`'s exit 6, `watch` with its frames and its exit
7, `restart` with its JSON, its exits 8 and 9 and `it is being restarted`, `read --above`, `turns`, `rc` and the backend `remote` in what `locate` prints, and what `type` does
with a text of several lines.

A line that a script types counts as typed by you unless it starts the way flowkit's own lines do.
Start yours with `wake: ` and flowkit reads it as a script's: it does not clear the away flag
(`idle_release=on`) and does not open the five minutes in which a session may still ask you.

## The hand-off at a usage limit

A turn that ends on a usage limit starts flowkit's waiter, which types a continue line into the
session once the limit has reset (the `handoff` README, "Usage limits"). A hook of yours may know
something better to do with that session: start it again under another login, move it to another
machine, tell somebody. Two of you typing into one session is the thing to avoid, so there is a
hand-off:

```text
flowkit-session claim <session> --by <name> [--for <minutes>] [--wait <seconds>]
flowkit-session release <session> --by <name>
```

`claim` takes the stop over: flowkit's waiter stands down, types nothing, and the story file says
`> limit <session> · <time> · <name> took it over until <time>: flowkit does not continue it
meanwhile`. The claim holds for `--for` minutes (15 without it, above 0 and 1440 at most; claim
again under the same name to hold it longer), only while the session runs in the same process, and
ends with the stop's record at the session's next clean turn end. `release` gives the session
back, and so does a claim that runs out: the waiter plans the stop again and continues the session
as it would have, with a line saying so. A claimer that dies therefore strands nothing.

Of a claim and the waiter's continue that come at the same moment exactly one wins. `claim` exits
0 and prints `claimed until <YYYY-MM-DD HH:MM>` only when nothing was typed and nothing will be;
it exits 5 with `flowkit continued it at <HH:MM>`, `flowkit is typing its continue` or `claimed by
<other> until <HH:MM>` when the session is not yours to take, and 3 when no usage-limit stop is
recorded for it. Your `StopFailure` hook runs beside flowkit's, which writes that record, so
`claim` waits up to `--wait` seconds for it (5 without it), and as long before it answers `flowkit
continued it` or `flowkit is typing its continue`: a continued session that stops again keeps the
record of the stop before until flowkit's hook has written the new one.

Exit 3 has two meanings, told apart by what is printed. With no record of a stop, so no waiter of
flowkit's that could type, the first line printed is the word `no-stop` (since 0.19.0); with no
session of that name, or two, nothing is printed. Read the first line alone: in 0.19.0 a second
one repeats the sentence that also goes to stderr, `flowkit-session: no usage-limit stop is
recorded for <session>`, which was all that 0.18.0 said, and a later release drops that second
line.

The shape of a hook that uses it (a `StopFailure` hook with the matcher `rate_limit`; keep the
hook itself short and do the work in a process it starts):

```sh
sid=$(jq -r .session_id)                                  # the hook's standard input
flowkit-session claim "$sid" --by mover --for 20 || exit 0    # not mine: flowkit carries on
if ! move_it_elsewhere "$sid"; then                       # yours: where it goes, and how
  flowkit-session release "$sid" --by mover               # changed my mind: flowkit continues it
fi
```

New in `handoff` 0.31.0, and not yet stable: `flowkit-session continue <session>` is the other way
in, a button's: it types the continue line now, into a session that a usage limit or an API error
stopped, and takes the stop as the waiter does, under the same lock, so of a press and the waiter's
continue at one moment only one types, and the press counts as one of the waiter's continues. It
prints `continued` (exit 0), or exits 5 with one line: `claimed by <name> until <HH:MM>`, `flowkit is
typing its continue`, `flowkit continued it at <HH:MM>`, `it went on after the stop`, `Claude Code
continues it itself at the reset`, `the limit resets at <HH:MM>` (a reset flowkit knows that is still
ahead), or what was in the line's way (`not idle`, `not in a tmux pane`, `copy mode`, `no prompt
box`, `dialog`, `draft`); exit 3 with the word `no-stop` when no stop of the session's process is
recorded. A waiter that gave up (`gave-up`, three continues ended on the limit again) or cannot reach
the session refuses nothing. Its line says the limit has reset only where flowkit knows the reset.
What the board shows of a stop, the `limit` of each session in [the board's JSON](#the-boards-json),
is read from the same record, and a claim is shown there, never fought.

A session whose process ended (you stopped it to start it elsewhere) needs no release: its waiter
ends with the process. Sessions that started before `handoff` 0.17.0 was installed still run the
older waiter, which knows no claim, until they are restarted. Stable: the two commands, their
output lines and exit codes, the word `no-stop`, and the `> limit` line's first word. The record a stop leaves
(`~/.claude/flowkit/retry/<session id>.json`) is flowkit's own: read it if you must, never write
it.

## `flowkit-launch`: a session at its kind's rung

New in `handoff` 0.20.0. A launcher of your own (a shell function, an alias, a menu) calls this
instead of working out a model and an effort itself:

```text
flowkit-launch [--dry-run] [--workspace <name>] <kind> [<repo>] [<claude arguments>…]
```

It starts Claude Code in the terminal it is typed in, in `<repo>` (this folder without one), at
the rung of `<kind>`: `planning`, `investigation`, `implementation`, `review`, `docs`, `config`
(`plan`, `invest`, `impl` for short) or `coord`, a coordinator on planning's rung or the ladder's `coordinator` row. The `handoff`
README, "Starting a session by hand", has the whole of it. Stable:

- **The arguments**: the kinds and their short forms, the folder as the word after the kind
  unless it starts with `-`, everything after it handed to `claude` untouched, `--dry-run` before
  the kind.
- **Where the rung comes from**, in this order: `rung_cmd=` of `handoff.conf`; the kind's row in
  the table under `## Rung` of `~/.config/flowkit/ladder.md`, read by its header's columns `Kind`,
  `Model` and `Effort`; neither, and Claude Code starts with no `--model` and no `--effort`.
- **The two command keys.** `rung_cmd=<command>` and `account_cmd=<command>` are lines of
  `handoff.conf`, run through the shell in the repo, with nothing on their standard input and 30
  seconds each. Both get `FLOWKIT_KIND` (one of the six kinds; `planning` for `coord`) and
  `FLOWKIT_REPO` (the folder, absolute); `rung_cmd` also gets `FLOWKIT_ACCOUNT`, the first word
  `account_cmd` printed, empty when that key is not set or gave none. `rung_cmd` prints
  `<model>/<effort>` as its first line; what it prints after that is shown to the user as it is.
  A variable added to the three is no change.
- **What `coord` adds**: `coord_compact=<percent>` and `coord_orders=<file>` of `handoff.conf`,
  and that a coordinator taken up again (`--resume`, `-r`, `--continue`, `-c`) is passed no model.
- **`--dry-run`**: the command line on stdout, one line, quoted for a shell, exit 0, nothing
  started; the two commands are asked as for a launch.
- **The exit codes** before Claude Code starts (after that the code is its own): 0 `--dry-run` or
  `--help` printed; 1 `claude` could not be started; 2 called wrongly, or a value of
  `handoff.conf` cannot be used; 3 `rung_cmd` is set and gave no rung; 4 refused, for want of a
  terminal on standard input or for effort `max` inside a Claude Code session.

Not stable: the words of the lines it writes to stderr (the kind, the rung and where it came
from), and how Claude Code is told the compaction percent and the orders file. Nor, yet,
`--workspace <name>` (new in 0.22.0, before the kind like `--dry-run`, in either order): it
files the session under that [workspace](#workspaces), exit 2 for one that is not listed, and
the session reads it, and a coordinator's role, from `FLOWKIT_WORKSPACE` and `FLOWKIT_ROLE` in its
environment as it registers.

**Who writes the two keys.** They are read from `handoff.conf` alone: never from the environment,
never from a file of the repository a session is started in. `handoff.py conf`, which the skills
write that file with and which a session may be allowed to run, refuses both keys and any value
that holds a line break, so the two lines get into the file by your own edit only; that refusal is
part of the promise. It is no wall: a session that may write any file can write this one. What
shows you such a line is `/handoff:setup`, which lists every key that is run as a command
(`handoff.py conf --commands`), and the first line of every launch, which prints each of the two
commands it ran.

## `remote_control` and `git_push`: what sessions go without

New in `handoff` 0.60.0, and stable: both names and both values stay as they are, and every later
release reads them. They are two lines of `~/.config/flowkit/handoff.conf`, for a program that sets
flowkit up for somebody and for a switch in its settings:

| Line | A session flowkit starts |
|---|---|
| `remote_control=off` | is started without Remote Control, and does not connect it by itself |
| `git_push=off` | is refused `git push`, and its chain ends as `chain_end=branch` says |

- **Values**: `on` and `off`. No line, and an empty one, is `on`. Every other word is `off`, so that
  neither a typo nor a value of a later release leaves something on in this one. The last line of a key
  counts.
- **When**: at every start flowkit makes, a queued launch as it starts, a watch's, a reporter's, a
  restart and `flowkit-launch` among them. A change reaches no session that runs.
- **Writing them**: `handoff.py conf git_push off`, with `handoff.py` at
  `<installPath>/scripts/handoff.py` ([Where the commands are](#where-the-commands-are)). It leaves
  every other line as it is and takes `on` and `off` alone. From inside a Claude Code session it writes
  `off`, but never `on` where the line says `off`: that switch is the person's, and this refusal is
  part of the promise (exit 1, the reason on standard error). It is no wall: a session that may write
  any file can write this one.
- **What `git_push=off` does not stop** is in the `handoff` README ("The phone app and pushing"): a push
  by other means than `git push`, a script that clears git's variables. How it refuses, a deny rule of
  Claude Code's and git settings in the session's environment, is not part of the promise and may change.

## `flowkit-start`: a start by a program

New in `handoff` 0.23.0, and not yet stable: its verbs, the answer's keys, the refusals' words
and its own exit codes may still change until a release's notes say they stay. A program of yours
that has no terminal (an app, a menu, a script behind a key) starts a session with it, reads
the list of [workspaces](#workspaces) and adds to it:

```text
flowkit-start workspaces
flowkit-start coord <workspace> [<prompt file>] [--repo <folder>]
                    [--confirm <model>/<effort>] [--dry-run]
flowkit-start session <workspace> --kind <kind> (--story <slug> [--copy] | --single) [<prompt file>]
                    [--repo <folder>] [--name <name>] [--about <line>] [--confirm <model>/<effort>]
                    [--dry-run]
flowkit-start waiting
flowkit-start found
flowkit-start next <name> [--confirm <model>/<effort>] [--dry-run]
flowkit-start done <step>... [--answer <one line>] [--confirm <model>/<effort>] [--dry-run]
flowkit-start tmux <workspace> [--fresh] [--dry-run]
flowkit-start new <name> --folder <path> [--folder <path>…] [--target <server>/<session>]
                  [--story <slug>…] (--take <session> | [<prompt file>] [--confirm <model>/<effort>])
                  [--dry-run]
flowkit-start discard (<name> [--story <slug>] | --story <slug>) [--why <text>] [--dry-run]
flowkit-start todo-walk [<workspace>] [--repo <folder>] [--order <task>[,<task>…]]
                        [--confirm <model>/<effort>] [--dry-run]
flowkit-start todo-walk --name <its name> (--at <task> | --end)
flowkit-start first-task [<workspace>] [--repo <folder>] [--confirm <model>/<effort>] [--dry-run]
```

It needs no terminal and no `$TMUX`, and it answers with one JSON object on standard output and
nothing else there; the lines `flowkit-spawn` prints, and the line that says where the rung came
from, go to standard error. It looks for `claude` and `tmux` in `~/.local/bin`,
`/opt/homebrew/bin` and `/usr/local/bin` after the caller's own `PATH`: a program the system
starts has none of them, and with no `PATH` at all the system's own folders come first, never
the folder it is called from. An option's value is never a word that starts with `-`: `--confirm
--dry-run` is a wrong call (exit 2), not a start. `--about` and `--answer` are the ones whose value is
free text, a `-` at its start too.

**`workspaces`** prints the list, `default` first and then as `workspaces.conf` has them, read
only. `target` is `null` for a workspace that names none, and `driver` is the launch driver of
`handoff.conf`: under `tmux` a start from outside tmux needs the workspace's `target`. New in `handoff` 0.59.0:
`launchMode`, the permission mode new sessions start in, `permission_mode=` of `handoff.conf`, else
`permissions.defaultMode` of your Claude Code settings, and `null` where neither is set. New in
`handoff` 0.60.0, and not yet stable: `effectiveMode`, the mode they really start in. Where neither is set
that is Claude Code's own start, `auto` since 2.1.283; an `auto` that your settings switch off
(`disableAutoMode`), or your organisation's settings file on this computer does, is `default`, and so is
`manual`, Claude Code's other word for it. `null` means that flowkit cannot tell: no `claude` answers, or
it is an older one, whose own start hangs on the plan. What it does not see either: a mode that a
project's own settings name, an organisation that switches auto mode off from its admin page, and a model
that has none.

```json
{"file": "/Users/me/.config/flowkit/workspaces.conf", "driver": "tmux", "launchMode": null, "effectiveMode": "auto",
 "workspaces": [{"name": "default", "target": null, "folders": []},
                {"name": "shop", "target": "default/shop", "folders": ["/Users/me/shop", "/Users/me/shop-api"]}]}
```

**`coord`** starts the workspace's coordinator with what `flowkit-launch coord` gives one typed
by hand: planning's rung or the ladder's `coordinator` row, `coord_compact`, its orders, and the session filed under the
workspace with the role `coordinator`. Its name is `<workspace>-coord`, a name the capacity gate
knows a coordinator by, so what it launches is counted as a chain of its own. It is a one-off as
the launch driver sees it: no story, no reporter, never counted
against the capacity gate's slots, in a tab `coord` of the workspace's tmux session. A workspace
has one coordinator: while a session filed there with that role runs, or a launch is starting
one, a second start is refused (exit 4, `"refused": "coordinator"`) and `session` says which.
`flowkit-session tag <session> --role -` takes the role from a session that is none.

**`session`** starts a session at the rung of `<kind>` (`planning`, `investigation`,
`implementation`, `review`, `docs`, `config`; `plan`, `invest`, `impl` for short): a story's with
`--story <slug>`, which takes a prompt file, gets the story's reporter where `reporter=on` and may
be queued by the capacity gate; or a one-off with `--single`. A prompt file whose header carries
`Kind:`, `Needs:` and `Left:` is counted by the gate as a session's own launch is. `--about <line>`
(new in handoff 0.31.0, not yet stable) says what the task is for, the person's own words where
they handed it over: `flowkit-spawn --about` writes it as the story's `> about` line at the launch
while the story has none of a launch yet ([The story file's lines](#the-story-files-lines)); a
one-off writes none, and an empty one is a wrong call.

**`waiting`** prints the sessions that wait for your start, the oldest first, read only. A close
that drafted the next session's prompt and launched nothing writes `Next: pending <name>` into the
story file with the launch line under it; `handoff.py record` keeps the same as one file per
session, `~/.claude/flowkit/waiting/<name>.json`, which is what this prints:

```json
{"folder": "/Users/me/.claude/flowkit/waiting",
 "waiting": [{"name": "billing-s2", "story": "billing", "workspace": "shop", "repo": "/Users/me/shop",
              "prompt": "/Users/me/.claude/spawned/billing-s2.md", "kind": "implementation",
              "model": "sonnet", "effort": "high", "why": "the plan needs your yes",
              "by": "billing-s1", "at": 1796110200, "step": "billing|billing-s1|approve the plan.",
              "savedAt": 1796110200000, "purpose": null, "serves": []}]}
```

`model` and `effort` are those of the launch line (`null`: your own defaults), `kind` the saved
prompt's `Kind:`, `workspace` the one a launch by the closing session would be filed under, `why`
the close's `Waits:` line (a sentence of its own without one), `by` the session that closed and
`at` when, in seconds. New in 0.49.0: `step` is the key of the open FOR ME step that holds the
session, which `done` takes (the newest where two do, `null` where none does: you held it back
yourself, or ticked its step), and `savedAt` is `at` in milliseconds. `purpose` and `serves` (new in
0.53.0, not yet stable) say whose tests its launch will be for, as its saved prompt says now: `you` with each test's
`queue` and `item`, `none`, or `null`. A session waits no more, and
its file goes, once `flowkit-spawn` started or queued a session of that name, once that session
closed, once the session that left it closes again, and once `discard` ended it. Another session's close, a watch's section and the story's
final report end nothing: a reporter writes that report while the session still waits, and keeps
the step that holds it. New in 0.26.0, and not yet stable: a watch leaves a start too. A close
whose next session waits for a time or an event a command can check registers a watch that starts it
(`flowkit-watch add --check … --at … --on-green <saved prompt>`, the `handoff` README's
"Watches"), and says `Next: watching <arm>`: nothing waits for you meanwhile. When that watch ends
with no green, or its launch does not start, its section says `Next: pending <name>` with the
`Prompt:` and `Waits:` lines, so the start is listed here again, `by` the watch's name; and
`flowkit-watch drop <arm>` discards it, as `discard` does. New in 0.49.0: so does any watch with an
`--on-green` prompt, a request's or a ref's too, with a step that holds the start, and so does the
launch queue for a launch it gave up after six tries, `by` `queue-<id>`.
The list also leaves out a name a live session carries (one started by hand with the launch line)
and one whose saved prompt is gone.

**`found`** (new in 0.25.0, and not yet stable) lists, read only, the coordinators that run outside a listed
workspace and what each of them launched, for a program that offers to make their workspaces
(`new <name> --folder <path> --take <session> --story <slug>…`, then `flowkit-session tag <session>
--workspace <name>` for each one-off):

```json
{"coordinators": [{"session": "0a1b2c3d-0000-4000-8000-000000000001", "name": "shop-coordinator",
                   "folder": "/Users/me/shop", "started": 1796110000, "by": "name", "workspace": null,
                   "suggest": "shop", "tasks": [{"story": "billing", "source": "line", "also": []}],
                   "sessions": [{"session": "0a1b2c3d-0000-4000-8000-000000000009", "name": "look-1",
                                 "folder": "/Users/me/shop", "started": 1796110700}]}],
 "unfound": [{"story": "notes-sweep", "creator": {"kind": "you", "name": null, "session": null}}],
 "loose": []}
```

- **A coordinator** is a session that runs (Claude Code's own list of live sessions) whose entry in
  [the sessions file](#the-sessions-file) has the role `coordinator` (`by`: `role`); else, with no
  `role` in its entry, one whose name the capacity gate takes for a coordinator's (`coord` or
  `coordinator` at its start or after a `-`, then a `-<n>` or nothing: `shop-coord`,
  `shop-coordinator-2`; `name`) or that a coordination board's `Coordinator:` line names (`board`).
  Another role, and the empty one a role taken away leaves, is none, whatever the name. It is
  outside a listed workspace when its entry names none, `default`, or one `workspaces.conf` does not
  list: `workspace` holds that one, else `null`. An entry kept past its day whose session does not
  run is not listed; the same session running again is. `folder` is where it runs, `started` its
  start in seconds; the oldest first, then by session id.
- **`suggest`** is a name for its workspace, one `new` takes: its own unlisted workspace, else its
  name without what made it a coordinator's (`shop-coordinator-2` gives `shop`), in lowercase with
  any other character as `-`. It is `null`, and the program asks for a name, where nothing is
  left, where the name is `default` or listed, or where an older coordinator is offered it or
  another one's own workspace has it.
- **A task** is a story the board reads as one and would show as live: a session of it runs (its
  reporter aside) or a watch of it is open; else it is not over by its file and the file changed
  within the board's 7 days. Not over: a session its `> launched` lines started is the story's
  while it runs (new in handoff 0.43.0, [the story file's lines](#the-story-files-lines)); else its
  last section is no Final report, and it has no close
  yet, a session a close started has not closed (new in handoff 0.40.0 and board 0.17.0: a close of
  it in another story counts from the minute of its newest promise here, of its launch in a story with no close
  yet, where one whose every launch closed so is over), or a `Next:` line of its last close is `queued`,
  `watching` a watch whose section is not in, `pending` with a start that was not discarded, or
  words of none of the forms. A story filed under
  a listed workspace (its last `> workspace` line) is none, nor is a slug with a `.`
  (`billing.tests`) or a file named as a coordinator is. The newest-changed first, then by slug.
- **Whose task** is the first of these that answers, which `source` names:
  1. `line`: the story's first `> launched` line, with no section's heading above it, names a
     coordinator in this list: by its session id, else by its name where one coordinator has it (a
     `/clear` gives a session another id). It is read as the board reads it
     ([the story file's lines](#the-story-files-lines)).
  2. `watch`: that line is a watch's launch: the watch's record names a coordinator in this list as
     who registered it (while the watch is open); else the watch's story (its record's, or once it
     ended capacity's `log.jsonl`'s) is another story, whose coordinator these rules find with no
     further hop.
  3. `hop`: that line names a session that is no coordinator: the story it was started for (its
     entry's while that is kept, else the story whose `> launched` line named it last by then) is
     another story, whose coordinator these rules find with no further hop.
  4. `transcript`: a coordinator's own transcript (`projects/*/<session id>.jsonl` in Claude Code's
     config folder) holds a Bash call that runs `flowkit-spawn` or `flowkit-start session` with
     `--story <slug>` (without it, `--name`'s), or `flowkit-watch add --story <slug> … --on-green
     …`, where a command starts; a dry run, a help text, a coordinator's start and a heredoc's
     lines are none. The earliest call wins.
  5. `story`: the story's file names one coordinator in this list and no other, with no letter,
     digit, `_` or `-` on either side, no `.` before it and no `.` with a letter after it.

  `also` holds the session ids of the other coordinators whose transcript launched it too. A task
  none of them answers for is in `unfound`, with the `creator` [the board's export](#the-boards-json)
  gives it (`null` without one): the person picks its coordinator.
- **A one-off** is a session flowkit started with `--single` that runs, outside a listed workspace:
  under `sessions` of the coordinator whose transcript launched it (`--single --name <name>`, the
  earliest call), else in `loose`. A session you start yourself is none.

Only a session's current transcript is read, so what a coordinator launched before a `/clear` is
found by its launch line alone. The answer is a moment's: a session id can be another's a moment
later (a `/clear`, a restart), so a program that acts on it and is refused with 18 (`session`) or
4 (`coordinator`) asks `found` again, never with the same id twice. Nothing is started or written,
so no gate applies: exit 0.

**`next`** starts one of them: the story's session `<name>` with its saved prompt, in its folder
and its workspace, on the model and the effort its close picked. The ladder is not asked again:
the session's own header and whatever the close logged name that rung (`confirm` reads `/max`
for a launch line with that effort and no model). The gates below apply, and
the start is `flowkit-spawn`'s as for `session`. A name that does not wait is exit 16, `"refused":
"gone"`. `rung` in the answer reads `the close of <session>`. An entry whose workspace is `default`
is started with no workspace asked for: nothing named one, and the story is not held in `default`
by this start. New in 0.49.0: the session's system prompt says when its brief was saved and how long
ago, and to check the brief's facts against the tree first.

**`done`** (new in 0.49.0, and not yet stable) marks a to-do done and starts the session it holds, or
(new in 0.55.0) tells the running session that waits for it: the press behind an app's "Done, Start" and
"Done, Tell". `<step>` is the `key` of a FOR ME step as the board's export and `waiting`'s `step` give it,
or its `id` (`steps[].id`; new in 0.55.0), and the keys of its copies may follow. For a step that ends in
`Starts: <session>` ([the story file's lines](#the-story-files-lines)) the start is `next`'s, with its
gates, its answer, its exit codes and the queue; once the session started, or its launch was queued,
every key given is ticked through `flowkit-board tick`.

- A start that is refused ticks nothing: the answer is the refusal `next` gives, and the to-do stays
  open.
- A session that runs already, or whose launch waits in the capacity queue, is not started again: the
  keys alone are ticked, `"result": "ticked"`, exit 0, whatever gate is closed, since nothing starts.
  So a second call on the same step starts nothing twice, and where two open steps name one session
  either starts it and is ticked alone.
- A start that went with a tick that did not is exit 0 (11 when it was queued) with `"ticked": false`
  and the reason in `tickError`: tick it with `flowkit-board tick`, or call `done` again. A tick that
  fails where nothing was started is exit 1, `failed`.
- A step that holds no session that waits is exit 16, `gone` (no `Starts:`; a start that was
  discarded, or whose session closed): `flowkit-board tick` marks it done. Keys of steps that hold
  different sessions are a wrong call (exit 2).
- A session may call it, where the thing has happened or you said so. `--confirm` is not its to give,
  as for `next`, and the `> launched` line names it as who launched the session.
- The started session is told in its system prompt which to-do it waited for, that you or the session
  that called marked it done, that this allows no command (one that was refused, and any other that
  needs your yes, is asked for there), and how old its brief is. A queued launch keeps that text until
  it starts.

New in 0.55.0, and not yet stable: where a running session waits for the step (`handoff.py need`, the
`handoff` README's "A to-do mid-run"; the export's `neededBy` says which), nothing is started and no gate
applies. The step is ticked, then one line is typed into that session: `Done by me: "<the step's one
line>"`, with ` — <answer>` after it where `--answer` gave one.

- The session took the line: `"result": "told"`, exit 0, `told` its name. The story's file gets the
  `> told` line `flowkit-session tell` writes, and told.jsonl its note.
- It certainly took none (it asks something, a line half typed stands in its box, its pane is in tmux's
  copy mode, or it runs where no line can be typed): the tick is taken back and the answer is exit 20,
  `"refused": "untold"`, with `text` saying which.
- Its terminal gave no answer, or it works in the background, where a line would stop it: the tick stays,
  `"result": "ticked"`, exit 0, `told` null, and the minute tick types the same line, your answer in it.
  The two never both tell a session.
- Called from inside a session it is not your press: the line reads `flowkit: session <name> marked your
  to-do done: "…"`. The waiting session's own call ticks the step and types nothing (`ticked`).
- `--answer` where no running session waits for the step is exit 16, `gone`, and ticks nothing: the answer
  would reach nobody. An empty one, or one of several lines, is a wrong call.

`flowkit-board tick` on a step that holds a start, and `discard`, start nothing; from inside a session that
tick is refused while the session waits (board 0.24.0). The answer has four more keys (`told` is new in
0.55.0):

```json
{"result": "started", "exit": 0, "refused": null, "text": null, "kind": "implementation", "model": "sonnet",
 "effort": "high", "rung": "the close of billing-s1", "confirm": null, "name": "billing-s2", "story": "billing",
 "workspace": "shop", "role": null, "repo": "/Users/me/shop", "driver": "tmux",
 "session": {"name": "billing-s2", "id": "0a1b2c3d-0000-4000-8000-00000000000d", "backend": "tmux",
             "place": "%15", "rc": "https://claude.ai/code/session_01AbCdEf", "listed": true, "parked": null},
 "reporter": null, "queue": null, "plan": null,
 "step": "billing|billing-s1|approve the plan.", "ticked": true, "tickError": null, "told": null}
```

**`tmux`** starts the tmux server of the workspace's `target = <server>/<session>` when none
runs, in one of two ways:

- **by your own line**, where `handoff.conf` has one: `tmux_cmd=`, your restore. That line starts the server
  and nothing else does, since flowkit knows no restore of yours, and a server started beside one could keep it
  from running. Only a restore needs the line;
- **an empty server** (new in `handoff` 0.59.0, and not yet stable), where there is no such line, and with `--fresh`
  whatever it says. flowkit runs `tmux -L <server> new-session -d -s <session>` itself, from your home folder and
  in the environment a `restore_cmd` gets ([After a restart](#after-a-restart-restore)), never your
  `tmux_cmd` or `restore_cmd`. It sets `@flowkit_restored` on the server in the same call, so launches go into it
  at once ([Workspaces](#workspaces)). The sessions from before a restart that are still missing are put aside:
  for 24 hours `flowkit-capacity restore --beside` brings them back beside the new ones.

tmux-continuum brings its last save back by itself when any tmux server starts, where your `tmux.conf` sets
`@continuum-restore` to `on`. `--fresh` does not stop that. The server is then not marked, so that no launch lands in the
middle of that restore: launches wait the two minutes, one into the session the server began with too.

Up to `handoff` 0.58.0 a call without the line was refused (exit 2, `conf`). `--fresh` does not lift the hold after a
restart: the queue goes on by its own rule, and a coordinator never waits in it. Over a server that runs
`--fresh` is refused, exit 4, `"refused": "running"`, since that one is not empty; and while a restore
is at work no empty server is started (exit 1, `"refused": "lock"`).

Your own line is run through the shell with the workspace, the server and the session as `$1`, `$2`
and `$3`, from your home folder, with 120 seconds: past them its shell is ended and the answer is
`failed`, while what the command started by then (a restore) is not ended. They are arguments and not variables because a
tmux server keeps the environment it is started with for every pane: the command gets no
`FLOWKIT_` and no `TMUX` variable. A command that starts another server than `$2` is answered as
failed. `handoff.py conf` refuses the key, as it does `rung_cmd`: the line is yours to write.
Started means your line ended with exit 0 and the server runs; one that failed is exit 1,
`"refused": "failed"`, whatever it left behind, since a restore that broke off leaves a server
too. flowkit's own command is told by the server: started is a server that began with the command and has the
target's session, also where your `tmux.conf` makes that session itself and the command ends on a duplicate. A server
that ran before the command is `up`, as below, and nobody is put aside for it.
A server that runs is never touched: exit 0, `"result": "up"`, without `--fresh`. One call at a time holds a
lock from the look at the server to the command's end (a second call meanwhile is exit 1,
`"refused": "lock"`); a server you start by hand in that moment is not seen. What the command
starts is not gated one by one, so the call is: refused while away, under a launch hold (exit
15), and from inside a Claude Code session (exit 17, `"refused": "inside"`). Its answer has one
more key, `tmux`:

```json
{"result": "started", "exit": 0, "refused": null, "text": null, "kind": null, "model": null,
 "effort": null, "rung": null, "confirm": null, "name": null, "story": null, "workspace": "shop",
 "role": null, "repo": null, "driver": "tmux", "session": null, "reporter": null, "queue": null,
 "plan": null,
 "tmux": {"server": "default", "session": "shop", "runs": true, "since": 1796110200, "settled": true,
          "sessions": 1, "there": true, "command": null}}
```

`settled` is what a launch into a session that is not there yet, or into the one an empty start began with, waits for
([Workspaces](#workspaces)): the server is two minutes old, or its restore has set
`@flowkit_restored`, as an empty start does itself. `command` is `tmux_cmd` as it is set, `null` without it, also where
`--fresh` passed it over. `there` says whether the target's own session is among the server's
`sessions`.

**`new`** (new in 0.24.0, not yet stable) makes a workspace in one act with its coordinator. New in 0.59.0, it can be the
first command of a new person, with no workspace listed and no tmux running: `flowkit-start new shop --folder
/Users/me/shop`. It appends to
`workspaces.conf` a blank line (after a line end where the file's last line has none) and:

```
# made by flowkit-start new · 2026-12-01 09:30
[shop]
target = default/shop
folder = /Users/me/shop
```

Nothing that is in the file is changed, moved or removed: a workspace made by mistake is yours
to take out by hand. The file and its folder are made where they are missing, and a file that is
a link is appended to through it. One call at a time writes, and reads the list again first, so
a name listed meanwhile is refused; an editor of yours that writes the file at that moment is
not held back.

- `<name>`: lowercase letters, digits and `-`; not `default` and not listed already (exit 2,
  `"refused": "exists"`).
- `--folder`: once for each folder, at least once; a whole path (`~` is read) to a folder, checked
  and written as given and not through links: `<a link>/../x` is the `x` beside the link. A value
  with a line end or another control character in it, or blanks around it, is refused (exit 2,
  `folder`): the file would read it otherwise; so is one with bytes that are no UTF-8. A folder
  that another workspace lists too, or one inside or above such a folder, is allowed and named in
  `new.shared`: there the folder names no launch's workspace (step 4 of
  [Workspaces](#workspaces)).
- `--target`: where its launches go, as `target =` takes it. Without it, under the tmux driver,
  `default/<name>`: a tmux session named as the workspace on the server plain `tmux` starts, which
  its first launch makes once the server has settled. New in 0.59.0: where no such server runs, flowkit starts an
  empty one first, as `tmux` does, with that session in it (its first window has a bare shell, beside the
  coordinator's tab). Not with a `tmux_cmd=` line, which would lose your restore its turn, nor from inside a
  Claude Code session, whose limits every pane would keep: there the call is refused as before (exit 1, `server`),
  and nothing is written. `--dry-run` answers `"would": "start"` and says in `text` that a server is started
  first. Under the background driver or an outside
  driver no `target` line is written unless `--target` is given. Under the tmux driver it is
  `<server>/<session>` with no `:` in either half (exit 2, `usage`). A value `--folder` refuses
  for what is in it is refused here too (`usage`).
- The coordinator: started as `coord <name>` starts one, in the first folder, with a prompt file
  and `--confirm` as `coord` takes them; or, with `--take <session>` (a session id, a name as
  `claude agents` lists it, or a process id), a session that runs is filed under the workspace
  with the role `coordinator`, as `flowkit-session tag <session> --workspace <name> --role
  coordinator` does. Nothing is started then, so no gate applies, and the call takes no prompt
  file and no `--confirm` (`usage`). A word no running session answers to, or that two do, is exit
  18, `session`: a session whose process has ended is none. The coordinator of another listed
  workspace is exit 4, `coordinator` (`flowkit-session tag <session> --role -` takes the role from
  it first), as is a live session still filed under a workspace of that name as its coordinator.
- `--story <slug>`, as often as needed: the story's file gets `> workspace - · <YYYY-MM-DD HH:MM> ·
  <name>` appended, the line a launch writes, so the story is in the new workspace from then on,
  wherever it was (the last such line counts). A story with no file is exit 2, `story`. The line
  changes the file's time: whatever orders stories by it, as the board's `touchedMs` does, sees
  the story touched now.

Every check comes first, and a call that is refused writes nothing: the call's form, the name,
the folders, the target, the stories, the session to take, and for a start the gates below and
the coordinator's own dry run on the workspace as it would be (what `flowkit-spawn` refuses there:
a session of the coordinator's name, a coordinator the name still has, a launch hold, no tmux
server, one still restoring its sessions). Then the lines are appended, the stories filed and the
coordinator started or taken. A start that fails once it began (Claude Code did not start, or
exited) leaves the workspace written with no coordinator: `result` is `refused` with
`new.written` true, and `flowkit-start coord <name>` starts one. So does a story whose file
cannot be written (no coordinator is started then) and, with `--take`, a session that cannot be
filed as its coordinator (`flowkit-session tag <session> --workspace <name> --role coordinator`
does it); `text` says what failed and names the way out. `--dry-run` writes nothing and
starts nothing: `new.lines` is what would be appended, `plan` the coordinator's as `coord
--dry-run` answers it once the workspace is listed, and with `--take` `session` is the session
that would be taken. The answer has one more key, `new`, and `result` is `taken` for a session
taken:

```json
{"result": "taken", "exit": 0, "refused": null, "text": null, "kind": "coord", "model": null, "effort": null,
 "rung": null, "confirm": null, "name": "shop-lead", "story": null, "workspace": "shop", "role": "coordinator",
 "repo": "/Users/me/shop", "driver": "tmux",
 "session": {"name": "shop-lead", "id": "0a1b2c3d-0000-4000-8000-00000000000d", "backend": "tmux", "place": "%14",
             "rc": null, "listed": true, "parked": null},
 "reporter": null, "queue": null, "plan": null,
 "new": {"file": "/Users/me/.config/flowkit/workspaces.conf", "created": false, "written": true,
         "lines": ["# made by flowkit-start new · 2026-12-01 09:30", "[shop]", "target = default/shop",
                   "folder = /Users/me/shop"],
         "target": "default/shop", "folders": ["/Users/me/shop"], "shared": [], "stories": ["billing"]}}
```

**`discard`** (new in 0.24.0, not yet stable) ends a start that waits, by hand: yours (an app's Discard
beside its Start) or a session's, a coordinator that decided it. Nothing leaves by age: a start
waits until it is started, discarded, or ended by a later close of the session that left it.

- `<name>`: the session that waits. Its entry under `~/.claude/flowkit/waiting/` goes whatever
  stands in the story after the close that left it, so `waiting` lists it no more and `next`
  starts it no more; a close from before 0.23.0, which left no entry, is ended by its line alone.
  The name is looked for in its entry's story, else in the one story whose last close leaves it:
  a name two stories leave is exit 2, `usage`, until `--story` names one. A name no entry and no
  last close leaves is exit 16, `gone`, which a second press of the same Discard gets too (its row
  is gone already). A name a live session carries is exit 4, `running`: it was started by hand,
  and its own close ends what it left.
- `--story <slug>`: the story to look in, where an entry of another story's is left as it is (a
  story with no file is exit 2, `story`). Alone, it ends every start the story's last close
  leaves that no live session carries: what one row of the board shows. Words after `Next:
  pending` that are no session's name (free text) are no start, and it passes over them: with
  nothing else left, exit 16, `gone`, and its text names them.
- `--why <text>`: a sentence on one line, which the line keeps. From inside a Claude Code session
  it is required (exit 2, `usage`, without it), so the story says who dropped your start and why.

Its story's file gets one line per start:

```
> discarded billing-s2 · 2026-12-01 09:30 · by you
> discarded billing-s3 · 2026-12-01 09:31 · by shop-coord: billing-s4 does both
```

`by you` from outside a session; inside one, the session's name (`a session` where it has none).
The board reads the line: a start that a `> discarded` line below the last close names is pending
no more, and a story whose last close leaves none is `done` (`launch discarded: <names>`), with
no `next` item in [`needsYou`](#the-boards-json). A later close that leaves the same name counts
again. `board` 0.3.0 and older do not read the line: there the row stays until a later close. The
saved prompt stays, so the launch line in the story file still starts it by hand.
Nothing is started, so no gate applies; `--dry-run` writes nothing and answers what would go. The
answer has one more key, `discard`, `result` is `discarded`, and `workspace` is the story's, as
the board files its row:

```json
{"result": "discarded", "exit": 0, "refused": null, "text": null, "kind": null, "model": null, "effort": null,
 "rung": null, "confirm": null, "name": "billing-s2", "story": "billing", "workspace": "shop", "role": null,
 "repo": null, "driver": null, "session": null, "reporter": null, "queue": null, "plan": null,
 "discard": {"names": ["billing-s2"], "file": "/Users/me/.claude/stories/billing.md",
             "lines": ["> discarded billing-s2 · 2026-12-01 09:30 · by you"],
             "entries": ["/Users/me/.claude/flowkit/waiting/billing-s2.json"], "written": true}}
```

A launch that waits in the capacity queue for a tmux server (the board's `launch` item) is no
start a close left, and `discard` does not end it: it starts by itself once tmux runs.

**`session --copy`** (new in `handoff` 0.60.0, and not yet stable) starts the task in a copy of the project, a git
worktree beside it on the branch `flowkit/<story>` (the handoff README's "A copy of the project for each task"), so
uncommitted changes in the project refuse nothing. `repo` in the answer is the copy's folder. A project of which no copy
can be made is refused, exit 1, `copy`. A one-off takes none (exit 2).

**`first-task`** (new in `handoff` 0.60.0, and not yet stable) is the one press of an app for somebody who has just set
flowkit up: "Suggest three small improvements". It gives the task to the workspace's coordinator as if the person had
typed it, and the coordinator starts a session for it in a copy of the project, which asks them on one question card which
of the three to make. Without a workspace it takes the first that lists a folder, else `default`. With no coordinator
running the answer is `coord`'s, `started` or its refusal; one that runs is handed the task as `flowkit-session hand`
does it: `told`, or, where it takes no line now, exit 20, `untold`, with nothing left behind. In both, `name` and
`session` are the coordinator's and `story` is the task's own, `<project>-improvements` (`-2` for a second one): the
board lists that story once the coordinator has started its session.

**`todo-walk`** (new in `handoff` 0.39.0, and not yet stable) starts the walkthrough of the To Do
list, an app's Walk Me Through (the `handoff` README's "Walk Me Through"): `session <workspace>
--kind investigation --single`, named `todo-walk-<MMDD>-<HHMMSS>` (the start's local time), whose
prompt is the plugin's `scripts/todo-walk.md` with that name put in and, given `--order`, the tasks
in that order as its last line (`Order: <task>, …`; an app passes its page's order), saved as
`~/.claude/spawned/<name>.md` (gone again when the start neither started nor queued). A task is a story's name. Without `<workspace>` it starts in the
first one `workspaces.conf` lists with a folder, else `default`. Every gate of `session` applies,
and its answer is `session`'s. One runs at a time: while the walkthrough started last has not
ended, a start is exit 4, `running`, its `name` the one that runs and its `text` its state
(`starting`, `queued`, `working`, `needs-you`, `idle`, or unknown while `claude agents` gives no
list) and the task it is at. It has ended once it said so, or once its session is gone and its
launch is not queued; one not listed yet runs for two minutes from its start. A lock,
`~/.claude/flowkit/todo-walk.lock`, is held from that look to the start's line, so a second press
at the same moment waits for it (two minutes at most) and is refused, exit 4. A dry run takes no
lock and writes no prompt, and is refused the same.

The walkthrough says where it is, by the name its prompt carries: `--at <task>` before each task,
`--end` once the person stops or the list is through. They start nothing and pass no gate, and
answer `"result": "noted"` (exit 0), or exit 16, `gone`, when the name is not the walkthrough
started last or it has ended. A name that is not the one started last first waits for a start
under way (the lock, two minutes at most), since `flowkit-spawn` answers only once the session
shows its link: so the walkthrough's first `--at` finds its own start's line. Each call is one line of `~/.claude/flowkit/todo-walk.jsonl`, times
in epoch milliseconds; a start's is written once `flowkit-spawn` started or queued it, and a
refusal and a dry run write none:

```json
{"op": "start", "name": "todo-walk-1210-183000", "at": 1796927400000, "workspace": "shop", "repo": "/Users/me/shop", "order": ["billing", "shop"], "result": "started"}
{"op": "at", "name": "todo-walk-1210-183000", "task": "billing", "at": 1796927520000}
{"op": "end", "name": "todo-walk-1210-183000", "at": 1796928300000}
```

The board's export reads them as its `todoWalk` (the `board` README): the walkthrough started last,
its state and the task it is at.

The folder is `--repo`, else the first folder the workspace lists. The rung is found as
`flowkit-launch` finds it, so `rung_cmd` and `account_cmd` of `handoff.conf` are run by this
command too, with the same environment and the same 30 seconds, at a dry run and again at the
start: its first line on standard error says which command it ran, and `rung` in the answer too.
The start itself is `flowkit-spawn`'s: the workspace's `target` or the background driver, the
refusal of a tree with uncommitted changes, the capacity gate and its queue apply as they do to a
launch a session makes. One thing differs: [the launch hold](#the-launch-hold) is a refusal here
(exit 15, `"refused": "held"`, the hold's reason in `text`), where a session's launch waits for
it, so that the answer comes at once.

**The gates.** A session's own launch passes whatever hooks you have on its Bash tool; a program's
launch passes none of them, so the command carries two itself:

- **Away.** While [the away flag](#the-flag-files) is in effect nothing is started: exit 12,
  `"refused": "away"`. A flag that is set and not yet in effect stops nothing.
- **Effort.** A rung whose effort is above `xhigh` is started only with `--confirm
  <model>/<effort>`, the rung itself: the program passes it once the person has said yes to that
  model and that effort. Without it, or with another rung, exit 13, `"refused": "effort"`, and
  `confirm` holds what must be passed. From inside a Claude Code session it is exit 13 whatever
  is passed: a session cannot say yes for the person. A session is known by `CLAUDECODE` in the
  environment, or by a session's process among the processes above the command, and where those
  cannot be listed (no `ps` on the `PATH`) the start is refused the same way; and the `ladder`
  plugin's effort gate asks before a Bash command that holds `flowkit-start` and `--confirm
  <model>/max`, as it does for `--effort max` (with `max: on except opus`, not when that model
  is an Opus one).

Both gate the call. A launch they let through that the capacity gate then queues starts when its
turn comes, as every queued launch does, whether the away flag is set by then or not. `next` and
`done` have both; `tmux` has the first, and its own two above.

**`--dry-run`** starts nothing and answers what a start would: the rung, `confirm` (`null` when
the rung needs no yes, or when `--confirm` already carries it), and in `plan` whether it would
start, wait in the queue, or be refused for want of a tmux server. A start that would be refused is refused by the dry run too, with
the same exit code: while the away flag is in effect, and for a rung above `xhigh` from inside a
session. The one start it does not refuse is the one that lacks only `--confirm`: `confirm` is
there to say so. For `tmux` it answers `"would": "start"` with your line in `tmux.command`, or, where flowkit starts the
server itself, with its command in `plan.where`; else the refusal a start would get, or `up` as the start itself would.

**The answer.** Every key is there whatever the answer, `null` where it has nothing to say:

| Key | Holds |
|---|---|
| `result` | `started`, `queued`, `refused` or `dry-run`; from `tmux` also `up`: a server runs and nothing was done; from `new --take` also `taken`; from `discard` also `discarded`; from `done` also `ticked`: the session ran or was queued already, and the to-do alone was marked; from `todo-walk --at` and `--end` also `noted` |
| `exit` | the exit code |
| `refused` | why not, one word (below) |
| `text` | the sentence that goes with a refusal or a queued launch, for a person: it names the way out where there is one |
| `kind`, `model`, `effort`, `rung` | the kind asked for (`coord` for a coordinator; for `next` and `done` the saved prompt's own), the rung's two halves (`null`: your own defaults), and where the rung came from |
| `confirm` | the `<model>/<effort>` that `--confirm` must carry, `null` when none is needed |
| `name`, `story`, `workspace`, `role`, `repo`, `driver` | the session's name, its story's slug (`null` for a one-off and a coordinator), the workspace it is filed under (a story's own wins over the one asked for), `coordinator` or `null`, its folder, the launch driver |
| `session` | what was started: `name`, `id` (Claude Code's session id, `null` when it had not listed the session within 15 seconds), `backend`, `place` (as `flowkit-session locate` prints it), `rc` (the Remote Control link, `null` while there is none), `listed`, `parked` (the first line of a start-up dialog it sits at). For the refusal `coordinator`: the one the workspace has. For `new --take`: the session taken |
| `reporter` | the same for a reporter the launch started |
| `queue` | for a queued launch: `id` (a number, the queue entry's own: the `queueId` of [the board's](#the-boards-json) `launch` item), `position` (its place in the whole line, as `flowkit-capacity status` numbers it), `eta` (`HH:MM`, or `null` while it is held back until the user is back) and `waits` (`server` or `restore` when it waits for tmux, else `null`) |
| `plan` | for a dry run: `would` (`start`, `queue`, or `refuse` for a coordinator or a one-off that cannot start now and is never queued, with `text` saying why), `gate` (the capacity gate's own words), `waits`, `target` (where it goes, in the driver's word) and `where` (the tab or the command line, for a person; for `tmux` the command flowkit would run itself, `null` with your own line) |
| `tmux` | in the answer of `tmux` alone, every answer of it: `server`, `session`, `runs`, `since` (the server's start, in seconds), `settled`, `sessions`, `there`, `command` (`tmux_cmd` as it is set, `null` without it); `null` before a target is known |
| `new` | in the answer of `new` alone: `file` (the list's path), `created` (the file was made), `written`, `lines` (what is or would be appended), `target` (`null`: none written), `folders`, `shared` (those of its folders another workspace's overlap), `stories` (those filed, or to be); `null` where the call or one of its values is refused (`usage`, `exists`, `folder`, `story`) |
| `discard` | in the answer of `discard` alone: `names` (the starts ended, or to be), `file` (their story's file, `null` without one), `lines` (what is or would be appended), `entries` (the entry files that go), `written`; `null` where the call is refused (`usage`, `story`, `running`, `gone`), and there with `failed`, saying what was written |
| `step`, `ticked`, `tickError` | in the answer of `done` alone: the key given that holds the session (`null` before one is found), whether this call ticked the keys (`true` or `false`, never `null`: `false` for a refusal and a dry run), and why `flowkit-board` did not (`null` unless it failed) |
| `told` | in the answer of `done` alone (new in 0.55.0): the name of the running session that was told, `null` where none was |

```json
{"result": "started", "exit": 0, "refused": null, "text": null, "kind": "coord", "model": "opus",
 "effort": "xhigh", "rung": "~/.config/flowkit/ladder.md", "confirm": null, "name": "shop-coord",
 "story": null, "workspace": "shop", "role": "coordinator", "repo": "/Users/me/shop", "driver": "tmux",
 "session": {"name": "shop-coord", "id": "0a1b2c3d-0000-4000-8000-00000000000d", "backend": "tmux",
             "place": "%14", "rc": "https://claude.ai/code/session_01AbCdEf", "listed": true, "parked": null},
 "reporter": null, "queue": null, "plan": null}
```

**Exit codes and the words of `refused`.** The codes are `flowkit-spawn`'s, with seven of its own
(12 to 14, 16 to 18 and 20):

| Exit | `refused` | Means |
|---|---|---|
| 0 | | started, a dry run answered, a list printed, a tmux server that runs already (`up`), a session taken (`taken`), a start discarded (`discarded`), a to-do ticked whose session ran or was queued already or hears of it from the minute tick (`ticked`), the running session that waits for a to-do told (`told`), or a walkthrough's line written (`noted`) |
| 1 | `server`, `restore`, `lock`, `unstarted`, `failed` | not started and not queued: a coordinator or a one-off whose tmux server does not run (`server`) or may still be restoring its sessions (`restore`), one that stood behind another launch for a minute, a typed line that never ran, anything else. For `tmux`: the command failed, took too long or left no server (`failed`), or another call is starting it, or a restore is at work where flowkit would start an empty one (`lock`) |
| 1 | `copy` | with `--copy`: no copy of the project can be made (no git repository, no commit yet, git's own refusal); nothing was started (new in 0.60.0) |
| 2 | `usage`, `workspace`, `folder`, `conf`, `exists`, `story` | called wrongly; a workspace that is not listed; no folder (the workspace lists none and `--repo` gave none, or it is no folder); a value of `handoff.conf` that cannot be used; for `new` a name that is listed already; for `new`, `discard` and `done` a story with no file |
| 3 | `outside`, `nowhere` | no place to launch in: the tmux driver, run outside tmux, for a workspace with no `target`; a target with nothing to launch in |
| 4 | `running`, `coordinator` | a session of that name runs or is being started; the workspace has a coordinator; for `new --take`, the session is another workspace's coordinator; for `discard`, a session of that name runs; for `tmux --fresh`, the server runs already (new in 0.59.0); for `todo-walk`, the walkthrough started last has not ended |
| 5 | `busy` | the place is another launch's |
| 6 | `dirty` | the folder has uncommitted changes (a story's session; a one-off and a coordinator share the tree as it is) |
| 7 | `driver` | the launch driver `handoff.conf` names is not available |
| 8 | `untrusted` | the background driver, in a folder Claude Code was never started in |
| 9 | `start` | `claude --bg` refused the start |
| 10 | `exited` | the session exited at its start, twice |
| 11 | | queued (`result` is `queued`): by the capacity gate, or until a tmux server runs or has settled |
| 12 | `away` | the away flag is in effect |
| 13 | `effort` | the rung needs `--confirm`, or cannot be confirmed from inside a session |
| 14 | `rung` | `rung_cmd` is set and gave no rung |
| 15 | `held` | a launch hold is set: start again once it is gone |
| 16 | `gone` | `next`, `discard`: no session of that name waits; `done`: none waits behind that to-do; `todo-walk --at`, `--end`: the name is not the walkthrough started last, or it ended |
| 17 | `inside` | `tmux`: not from inside a Claude Code session |
| 18 | `session` | `new --take`: no running session answers to the word, or more than one does |
| 19 | `queued` | the launch waits in the capacity queue already (an entry with its story and name, or its prompt file), so no second one is made; `text` is `already queued as id=<n> (#<position>, ~HH:MM): flowkit-capacity start <n> launches it now`, and for a launch given `--priority` (new in `handoff` 0.34.0) `; flowkit-capacity priority <n> on\|off sets its group` after it. New, and not yet stable |
| 20 | `untold` | `first-task`: the coordinator that runs takes no line now. `done`: the running session that waits for the to-do takes no line now, and the to-do stays open. New in 0.55.0, and not yet stable |

A reader should take a word it does not know as a refusal with its `text`, and a key it does not
know as nothing: later versions may add both.

**`flowkit-spawn --json`** is what the command passes on: the same object without `kind`, `rung`
and `confirm`, from the launcher a session uses (`--json` moves its `SPAWNED`, `REPORTER` and
`QUEUED` lines to standard error). It applies neither gate, since a session's launch is seen by
the session's hooks, it waits for a launch hold unless `--no-wait` is passed, and it is on a
session's `PATH` only: a program outside one calls `flowkit-start`.

Golden files of the answers are in `plugins/handoff/tests/fixtures/start/`, one object each, which
flowkit's own tests hold the command to: `workspaces.json`; `coord-started.json`,
`coord-dry-run.json` (a rung that needs a yes); `session-started.json` (with a reporter),
`session-dry-run.json`, `session-queued.json` (held by the capacity gate),
`session-waits-for-tmux.json`; and the refusals `refused-away.json`, `refused-effort.json`,
`refused-coordinator.json`, `refused-workspace.json`, `refused-outside.json`,
`refused-server.json` and `refused-held.json`; `waiting.json` (the list), `next-started.json`,
`next-dry-run.json`, `next-queued.json` and `refused-gone.json`; `done-started.json`,
`done-dry-run.json`, `done-ticked.json` (its session ran already), `done-told.json` (a running session that
waited for it), `refused-done-dirty.json` (`next`'s own refusal, nothing ticked), `refused-done-gone.json`
and `refused-done-untold.json`; `tmux-started.json`,
`tmux-dry-run.json`, `tmux-up.json`, `tmux-own-started.json` and `tmux-own-dry-run.json` (an empty server, by flowkit
itself) and `refused-tmux-fresh.json` (`--fresh` over a server that runs); `new-started.json`,
`new-dry-run.json` (a folder another workspace holds, a story to file), `new-taken.json`,
`new-refused-server.json` (the tmux driver, its default target, no server and a `tmux_cmd`: nothing written),
`refused-exists.json`, `refused-folder.json` (bytes that are no UTF-8) and `refused-session.json`; `discard-name.json` (a start ended by its name: its entry
and its line), `discard-no-entry.json` (a close from before 0.23.0: the line alone),
`discard-story-dry-run.json` (every start a story's last close leaves) and
`refused-discard-gone.json`; `found.json` (a coordinator of each mark, a task from each source, two coordinators
of one name and a one-off of each kind) and `found-none.json`. Build a reader's tests from them: `exit` in each is the exit code that
goes with it.

## `flowkit-start setup`: flowkit set up by a program

New in `handoff` 0.60.0, and not yet stable: its keys and words may still change until a release's
notes say they stay. `/handoff:setup` asks a person in the terminal, one thing after another. A
program with a Set Up button uses two calls instead: one says what setting flowkit up would change
on this computer, the other does it. A third [takes it back](#taking-it-back-remove).

```text
flowkit-start setup report [--chain-end branch|draft-mr|mr-ready|merge]
flowkit-start setup apply  [--chain-end branch|draft-mr|mr-ready|merge]
flowkit-start setup remove [--dry-run]
```

**Before the first call** the program adds the marketplace and installs `handoff`, which the
command is part of:

```sh
claude plugin marketplace add Viking-Tech-Labs/flowkit
claude plugin install handoff@flowkit
```

It finds the command in that plugin's `bin` folder, `<installPath>/bin/flowkit-start`
([Where the commands are](#where-the-commands-are)); `~/.local/bin` has it once `apply` ran. A
`handoff` from before 0.60.0 does not know the word: it answers exit 2, `"refused": "usage"`, with
[a start's other keys](#flowkit-start-a-start-by-a-program) and none of those below. Bring it up to
date first, with `claude plugin marketplace update flowkit` and `claude plugin update
handoff@flowkit`.

**The environment** is the person's own, as their login shell has it. An app that macOS starts has
almost none, so it takes `PATH`, and `XDG_CONFIG_HOME` where it is set, from that shell: the timer
keeps the `PATH` of the call that sets it up, and finds `claude`, `tmux` and the code host's command
through it. `CLAUDE_CONFIG_DIR` names the config folder the call works for. Leave it unset for
`~/.claude`: Claude Code reads another account file once it is set, whatever it says.

**`report`** changes nothing. It lists everything a setup looks at: what is there today, what
flowkit recommends, and what `apply` would do about it. **`apply`** does that, and answers with the
same list as it is afterwards. It asks nothing: the program asks, and hands the answer in. There is
one, what a finished task leaves behind:

| `--chain-end` | A finished task | Written |
|---|---|---|
| `branch`, also without the option | stays on this computer, committed on a branch | `git_push=off` |
| `draft-mr`, `mr-ready`, `merge` | is pushed, and goes as far as [the word says](../plugins/handoff/README.md#where-a-chain-ends) | `chain_end=<the word>` |

Hand it in while `state` is `new`, and with the same call again after a `partly`. Once it is written,
or where the settings are somebody's own, another answer is refused (exit 2, `settled`), since the
call would not do what the person just said: `text` names the commands that change it.

**Whose settings they are** is `state`, and it decides what `apply` may write:

| `state` | flowkit was set up here | `apply` |
|---|---|---|
| `new` | by nobody yet, or it was [taken back](#taking-it-back-remove) | writes each setting that has no value yet, and your answer to `--chain-end` also over a line of yours that a removal left |
| `flowkit` | by this command | writes a setting it has not written yet: one that failed, one that a later release adds. What you changed or took out since is yours and stays. The table of models and the number of tasks follow a change of plan as long as nobody touched them |
| `yours` | by you: `handoff.conf` had a setting in it at the first call (an `ask_listener=` line alone is none), or there was a story file. It stays `yours` | writes no setting, and lists those that differ |

What flowkit needs to run is no setting: the plugins, the commands and the timer. Whatever the
`state`, `apply` adds what is missing there and brings up to date what is old.

**The answer** is one JSON object on standard output; a line per step goes to standard error. Every
key is there whatever the answer, `null` where it has nothing to say.

| Key | Holds |
|---|---|
| `result` | `report`; from `apply` `applied`, `unchanged` (there was nothing to do) or `partly` (something was not done, and the item says why: the same call again tries that alone); `refused` |
| `exit`, `refused`, `text` | the exit code, why not in one word, and the sentence that goes with a refusal or with `partly`, for a person |
| `version` | `1`. It goes up when a key changes its meaning or goes away; a new key, a new `id` or a new word is no change |
| `state` | `new`, `flowkit` or `yours`, as the call found it |
| `folder` | Claude Code's config folder the call works for: `$CLAUDE_CONFIG_DIR`, else `~/.claude` |
| `chainEnd` | what a finished task leaves behind: the answer handed in, and once that is settled what holds now, one of the four words |
| `plan` | `name` (`pro`, `max`, `team`, `enterprise`, as `claude auth status` has it, `null` without one) and `signedIn` (`null`: no `claude` answers) |
| `lines` | [`git_push` and `remote_control`](#remote_control-and-git_push-what-sessions-go-without) as flowkit reads them now, `on` or `off`: what a misspelt line comes to shows here |
| `items` | the list, one object each (below) |
| `record` | the file in which `apply` keeps what it changed, with the value before. It is flowkit's own, for taking the setup back: read `items` |

**An item:**

| Key | Holds |
|---|---|
| `name`, `path` | which one (below), and the file it stands in: for a plugin its config folder, for the commands theirs. Only the two together name one item, since a plugin can be in two config folders |
| `kind` | `plugin`, `setting` or `part` |
| `today` | what holds now, flowkit's own default included where no line says anything; `null` for nothing. In `apply`'s answer: afterwards |
| `wanted` | what flowkit recommends |
| `change` | what `apply` does, or did: `install`, `update`, `write`, `null` for nothing |
| `why` | why nothing: `same` (it is as recommended), `yours` (your own value stays), `newer` (yours is newer than the marketplace's), `off` (you switched the plugin off in Claude Code) |
| `text` | what the recommended value means, a sentence for a person; it begins with `Recommended:` where another one holds and stays. `null` for a flowkit plugin that is not among the four. A program that does not know a `name` shows this |
| `before`, `done`, `error` | in `apply`'s answer, for an item with a `change`: what held before, whether it was done, and why not |
| `session` | in `remove`'s answer, for a session: its id, as `flowkit-session` takes it. `null` for all else |

| `name` | `kind` | `wanted` |
|---|---|---|
| `handoff`, `board`, `ladder`, `coordinate` | `plugin` | the version the marketplace names, as Claude Code knew it when it last looked, in whichever config folder that was. `apply` looks anew where that was over ten minutes ago or another of your config folders knows a newer one, so it may bring a newer one |
| another flowkit plugin that is installed | `plugin` | the same; none is added |
| `git_push` or `chain_end`, `remote_control`, `autoclose`, `autoretry`, `idle_release`, `report_to` | `setting` | that line of `handoff.conf`. `idle_release` on macOS alone |
| `models` | `setting` | the `ladder` plugin's table: `full` for a Max, Team or Enterprise plan, else `light`; `null` while nobody is signed in, and then `apply` fails here and says so. `today` is `yours` for a table that differs, `null` without one: every session runs on your own default |
| `slots` | `setting` | how many tasks run at once, in `capacity.conf`: `1` on a Pro plan, else `3`, which needs no file |
| `statusline` | `setting` | `flowkit`. `today` is `yours` for a status line of your own. It stays, and flowkit then knows neither how full a conversation is nor what it cost: `/handoff:setup` offers to put its own before yours, which goes on showing |
| `commands` | `part` | the version of `handoff` they are copied from |
| `timer` | `part` | `on`. `today` is `stopped` for one that is there and does not run, `old` for one that an earlier flowkit wrote (it keeps the `PATH` it was set up with), `elsewhere` for one that works for another config folder, which it does for one alone: that one stays. The item is there on macOS alone |

```json
{"name": "remote_control", "kind": "setting", "path": "/Users/me/.config/flowkit/handoff.conf",
 "today": "off", "wanted": "off", "change": "write", "why": null,
 "text": "The Claude app on your phone is not connected to the sessions flowkit starts.",
 "before": "on", "done": true, "error": null, "session": null}
```

- **More than one config folder.** flowkit is added to `folder` alone. The flowkit plugins of every
  other one are brought up to date: of `~/.claude` and of each `~/.claude-<name>` in which Claude Code
  has run and `handoff` is installed. The settings and the commands are one for the computer; the
  timer works for one config folder.
- **Twice.** A second `apply` changes nothing, but for a version that came out since. One runs at a
  time (exit 1, `lock`).
- **Not from inside a session.** `apply` is refused there (exit 17, `inside`): these are a person's
  settings, so the press is theirs. `report` answers anywhere.
- **Give it time.** For a new person `apply` takes about ten seconds; each of Claude Code's own plugin
  commands in it has 90 seconds, so a slow network can make it minutes.
- **What it leaves alone.** Your tmux.conf: the kit of `/handoff:setup-tmux` is for people who work in
  tmux themselves. The settings it does not name keep flowkit's default, `driver`, `permission_mode`,
  `limitresume`, `permission_gate` and `remind` among them. A session that runs keeps the plugins it
  started with until it is started again.
- **After it** a setting is changed with `handoff.py conf <key> <value>`, as above.

| Exit | |
|---|---|
| 0 | a report, or nothing is left to do |
| 1 | `partly`; `lock`; or `failed`: the call broke off, and `text` says on what |
| 2 | `usage`, `settled` |
| 17 | `inside` |

Golden files of the answers are in `plugins/handoff/tests/fixtures/start/`, and flowkit's own tests hold
the command to them: a new person on a Max plan (`setup-report.json`, `setup-applied.json`), on a Pro plan
(`setup-report-pro.json`, `setup-applied-pro.json`) and with another answer (`setup-report-draft-mr.json`);
somebody who set flowkit up by hand (`setup-report-yours.json`, `setup-applied-yours.json`), one of them
with two config folders (`setup-report-two-folders.json`, `setup-applied-two-folders.json`); a second
`apply` (`setup-unchanged.json`), one that could not do everything (`setup-partly.json`) and two refusals
(`refused-setup-inside.json`, `refused-setup-settled.json`).

### Taking it back: `remove`

For a button like "Remove Flowkit…". `flowkit-start setup remove --dry-run` changes nothing and says
what would go and what would stay, so that the program can show it before the press.
`flowkit-start setup remove` does it, and answers with the same list as it is afterwards. The
environment is the one above, and so is the answer; `chainEnd`, `plan` and `lines` are `null` in it.
Call it as `<installPath>/bin/flowkit-start`: the copy in `~/.local/bin` is one of the things that go.

**What goes** is what `apply` wrote, thing by thing, and only where flowkit's value still stands
there, and what flowkit runs or is about to start. In this order, which is the list's too:

1. the timer, so that nothing starts by itself meanwhile;
2. what would start a session later: a task that waits for its turn, a watch on a pull request, on
   checks or on a time. The task's file says that it was dropped. With them go flowkit's waiters,
   which take a session up again after a usage limit or an error, your own sessions' too;
3. the sessions flowkit started, whatever they are at. Each has ten seconds to end. One that is
   being launched is waited for and closed once it is up;
4. the settings, among them the table of models, the number of tasks and the status line, which go
   back to nothing: `apply` wrote none where there was a value;
5. the commands in `~/.local/bin`, and with them the tmux kit where somebody installed it, since
   it runs them. They stay where a timer does that you set up anew for another config folder;
6. the plugins that `apply` installed;
7. `git_push`, `chain_end` and `remote_control`, last of all: without its line each of them is on. They
   stay while anything above is not done.

**What stays** is in the list too, and its `text` says why: a value you changed after the setup and a
line of your own; a session you started yourself, or took up again yourself, also one that was made a
coordinator since; your tasks' files (`~/.claude/stories`), the saved prompts and the list of your
projects; flowkit's own notes; `handoff`, which the command is part of, and the marketplace. No
conversation goes, and nothing in a project: `claude --resume` in a session's folder opens it again,
and its branch and its worktree are as it left them. Not in the list, and left as well: the copies
named `….flowkit-bak` of files flowkit changed, and a tmux server that flowkit started, which runs on
with its first, empty tab until you log out.

| `state` | `remove` |
|---|---|
| `new`, `flowkit` | takes out all of the above |
| `yours` | takes out what `apply` added alone: the plugins, and the commands and the timer where there were none. Your own flowkit stays, and with it its sessions and what it is to start |

**What the program takes out itself**, once `result` is `removed` or `unchanged` (after a `partly` the
same call is needed again, and it is part of `handoff`):

- `handoff`, where the program installed it, which it has to remember: `claude plugin uninstall
  handoff@flowkit`. Its `why` is `last` where flowkit takes it for the program's, since nobody had set
  flowkit up before;
- then the marketplace, where the `why` of its item is `last`: `claude plugin marketplace remove
  flowkit`. Claude Code uninstalls every plugin that came from it together with it, so the item says
  `yours` as long as another one is there, also one that is installed for a single project;
- its `ask_listener=` line, which is not in the list, and `handoff.conf` with it where nothing else
  is in there.

**An item** has the keys above. What differs:

| Key | In `remove`'s answer |
|---|---|
| `name`, `path` | for a session its name and its folder; for a start the name of the session it would start, or of the watch, and its folder; `null` where that is not known. Two sessions can share both: `session` tells them apart |
| `kind` | also `session`; `start`, what would start a session later; `data`, files of yours |
| `today` | what stands there now, `null` once it is gone. A session: `busy` (at work), `waiting` (on you) or `idle`. A start: `queued`, `starting` (it is being launched) or `watching`. Data: how many, `null` where a number says nothing |
| `wanted` | always `null` |
| `change` | `remove`; `close` for a session; `null` for what stays |
| `why` | for what stays: `yours`, or `last` for what the program takes out |

| `name` | `kind` | |
|---|---|---|
| `tmux-kit` | `part` | the kit of `/handoff:setup-tmux`, where it is installed: its files, and its line in your tmux.conf (a copy is kept beside that) |
| `away` | `part` | you are marked away or awake: that ends |
| `marketplace` | `part` | where flowkit's plugins come from, in that config folder |
| `sessions` | `session` | Claude Code does not say which sessions run: it stands in for all of them, its `today` is `unknown`, and it is never done |
| `stories`, `prompts`, `workspaces`, `notes` | `data` | your tasks' files, the prompts your sessions were started with, the list of your projects, what flowkit noted for itself |

`result` is `dry-run`, `removed`, `unchanged` (there was nothing to take out), `partly` or `refused`.

- **Afterwards** the record stays as a mark, with nothing in it but whose settings they were. So a
  person who comes back is `new` again, though their tasks' files are still there: `--chain-end` is
  asked anew, and without it nothing is pushed. A line that stayed because they had changed it holds
  again, `remote_control` too; `lines` says so.
- **What could not be taken out** is named, with exit 1 and `partly`: a session that does not end, a
  plugin Claude Code does not uninstall. The same call tries those again. After a `partly`, and after
  a call that was cut off, `apply` works as well: it sets up anew what is gone.
- **Not from inside a session**, as `apply`: exit 17, `inside`. `--dry-run` answers anywhere.
- **One config folder's sessions.** The settings, the commands, the timer and the plugins are those
  `apply` wrote, whichever config folder it worked for. The sessions and what waits are those of the
  folder this call works for: where `apply` ran for more than one, call it for each.
- **A session that stays open** keeps the plugins it began with until it is started again. Their
  files stay for it: Claude Code deletes those of an uninstalled plugin some days later. From then
  on it runs none of their hooks: each one says `Plugin directory does not exist`, and the session
  takes its prompts and tool calls as before (Claude Code 2.1.358).
- **Set up by hand.** `/handoff:setup remove` takes away the timer, the commands and the tmux kit, and
  no setting. Where a program's `apply` added settings or plugins, its last line names this call.

| Exit | |
|---|---|
| 0 | a dry run, or nothing is left to take out |
| 1 | `partly`; `lock`; or `failed`: the call broke off, and `text` says on what |
| 2 | `usage` |
| 17 | `inside` |

Golden files, beside those above: all as it was written (`setup-remove-dry-run.json`,
`setup-removed.json`); some of it changed by the person (`setup-remove-dry-run-changed.json`,
`setup-removed-changed.json`); somebody who had a flowkit of their own
(`setup-remove-dry-run-yours.json`, `setup-removed-yours.json`); on a Pro plan with sessions at work,
what waits, the away mark and the tmux kit (`setup-remove-dry-run-sessions.json`,
`setup-removed-sessions.json`); a second call (`setup-remove-unchanged.json`); one that could not take
out everything, with a session that was being launched (`setup-remove-partly.json`); and two refusals
(`refused-setup-remove-inside.json`, `refused-setup-lock.json`, which `apply` gives as well).

## Workspaces

New in `handoff` 0.22.0, and not yet stable: the file's form and the keys below may still change
until a release's notes say they stay. A workspace groups the stories and sessions of one line of
work (a product, a client, your own notes), so that whatever shows them can show one group at a
time. Everyone has the workspace `default`, and with no list everything is in it: nothing below
asks you to make one.

The list is `~/.config/flowkit/workspaces.conf` (under `$XDG_CONFIG_HOME` when that is set), yours
to write; [`flowkit-start new`](#flowkit-start-a-start-by-a-program) appends a workspace to it and
changes nothing else:

```
[billing]
target = default/billing
folder = /Users/me/billing
folder = /Users/me/billing-api

[notes]
folder = /Users/me/notes
```

A `[<name>]` line (lowercase letters, digits, `-`) starts a workspace; `folder = <path>` names a
folder it works in, one line each, by its whole path (`~` allowed); `target = <word>` says where
its launches go, in the launch driver's own word (what `flowkit-spawn --target` takes). For the
tmux driver that is `<server>/<session>`: the server as `tmux -L` names it, `default` unless you
start tmux with `-L`, and the name of the session whose tabs the workspace's stories join. The
background driver and an outside driver have no such word, and the line means nothing to them. A
line that starts with `#` is a comment, and a line that does not parse is skipped with one line on
stderr. A header takes nothing after its `]`, a comment neither: one that is refused starts no
workspace, and the lines under it go to none. `[default]` may be listed too, for a target or
folders of its own.

**Which workspace a launch belongs to** is the first of these that names a listed one:

1. the story's own: the last `> workspace` line of its story file;
2. `--workspace <name>` on `flowkit-spawn` or `flowkit-launch`, and the workspace `flowkit-start` is given;
3. the workspace of the session that spawns it;
4. the launch's folder, when exactly one workspace lists it or a folder above it (a folder two
   workspaces list decides nothing);
5. `default`.

So a story stays in the workspace its first launch gave it, whoever launches its next slice, and
a launch started apart from a session (a queued one, a watch's fix slice) has no step 3. A launch
whose story file has no such line appends `> workspace <session> · <time> · <name>` before its own
line, unless step 5 was the one: `default` by lack of anything else is never written down, so the
next launch that knows better files the story. To move a story, append a line of that form with
the new name; the last one counts. A name that is listed no more names nothing, until a workspace
of that name is listed again: then the stories whose last line names it are in it once more.

**Where a launch goes** is the first of these that names a place:

1. `--target <word>` on `flowkit-spawn` (or `--tmux-session`), and what a queued launch kept: that
   was resolved by these steps when the launch was queued;
2. its workspace's `target`;
3. where the launch runs: the tmux session of the calling pane, and for a launch started apart
   from one (a watch's) the session the watch was registered in.

So a story's sessions open in its workspace's tmux session whichever session launches them, a
watch's fix slice included. `--pane` names the place itself and none of this applies. A session is
asked for by its exact name: `stud` never reaches `studio`, and a `.` in a name is part of the
name. One with a `:` in its name cannot be a target: for tmux the colon ends a session's name. And
where tmux rewrites a name itself (3.4 makes `my.proj` into `my_proj`), the target is the name
`tmux list-sessions` shows.

A target that a queued launch or a watch kept and whose tmux session is gone since is resolved
again by steps 2 and 3. A session that is missing still (a workspace's, never opened or closed
since) is made by the launch, with the story's tab as its window (by `tmux -N new-session`, which
takes tmux 3.2 or newer), but only on a tmux server that has settled: one that started two minutes
ago or longer, or one whose restore says it is over. Whatever brings your sessions back after a
restart (a restore plugin, a script of your own) says so by setting the global option
`@flowkit_restored` (`set-option -g`: that one is read) to anything but an empty value at its end,
and takes it away when it starts on a server that runs already:

```
tmux set-option -g @flowkit_restored "$(date +%s)"     # the restore is over
tmux set-option -gu @flowkit_restored                  # a restore starts
```

`capacity.conf`'s `restore_cmd` (new in `handoff` 0.37.0, beside `restore_check`; it should tell a session
that was cut off in the middle of a turn to carry on and to arm its Monitors, crons and wakeups again,
since `restart-check` says of such a session that it carries on by itself) is the command
`flowkit-capacity restore` runs to bring your sessions back after a restart, instead of flowkit's own way (new in 0.61.0: without the
line flowkit brings them back itself; the `handoff` README, "After a restart"): it starts what it needs, a tmux server too, from an allowlisted environment and
with no terminal. A restore it starts is one these lines are for: set the option at its end, so
that launches into the server it started need not wait for its third minute. What it brings back is
told by `claude agents`, not by the option: `restore` waits for the sessions themselves. It brings
them back in their panes and never through `flowkit-spawn`, whose launches wait after a restart for
the very sessions it brings back ([After a restart](#after-a-restart-restore)); when a server runs
already and it restores nothing into it, it exits 75 (new in `handoff` 0.41.0). With `FLOWKIT_RESTORE_IDS` set (new in
`handoff` 0.59.0) it brings back those sessions alone, each in a window of its own, into the server that runs or
one it starts, and takes the variable out of its environment first; one that does not know it exits 75
there ([After a restart](#after-a-restart-restore)).

A new server starts without the option, so with nothing that sets it a missing session is made
from the server's third minute on. A launch never starts a tmux server: `flowkit-start tmux` does, by the command
you name for that or, new in `handoff` 0.59.0, an empty one itself, which it sets the option on, and so does `flowkit-start
new` ([above](#flowkit-start-a-start-by-a-program)). Until the session may be
made, the launch is queued (`QUEUED`, exit 11) and its entry says what it waits for: `"waits":
"restore"` (the server may still be restoring its sessions) or `"waits": "server"` (no tmux
server runs: this one is yours to start), with the sentence as its `why`. Both are in
`capacity/queue/<id>.json` and in the `queue` rows of `capacity/status.json`. Such an entry is
looked at again every 5 minutes and counts no try, however long the wait: the 6 tries of a queued
launch are for launches that were started and failed. So a launch that waits for a tmux server
stays queued until that server runs, and `flowkit-capacity drop <id>` takes it out.

**What a session is filed under** is in its entry of [the sessions file](#the-sessions-file):
`workspace`, and `role` for a coordinator. A session `flowkit-spawn` starts in a tmux pane or in
the background gets its launch's workspace; one an outside driver starts is not filed by its
launch. One you start yourself registers in a tmux pane and nowhere else, and gets, as it does,
its story's (in a story's tab), else what `flowkit-launch --workspace` named, else the one
workspace that lists its folder; `flowkit-launch coord` adds `"role": "coordinator"`, and so does
`flowkit-start coord`, under either built-in driver.
`flowkit-session tag` sets both for a session that runs already, wherever it runs, and a session
that registers again in the same process (after `/clear`, after a compaction) keeps them, a role
taken away with `--role -` too. New in 0.25.0, and not yet stable: so does the same session taken up again
in another process (`claude --resume <id>`, a terminal's restore), whatever its story or its folder
says, for as long as its entry is kept ([the sessions file](#the-sessions-file)); only the words of a
start count as a tag does: `flowkit-launch --workspace <name>`, and `flowkit-launch coord`, which
gives back a role taken away. A workspace has one coordinator: a session that becomes one takes
the role from every session that held it there and ended, so none of them comes back as a second.
One that was its coordinator already and registers again (a resume, a `/clear`) takes nothing,
and nothing is taken in `default`: the coordinators you start yourself with `flowkit-launch
coord`, which refuses no second one, run there side by side, and each comes back as one.

## The board's JSON

`flowkit-board snapshot` prints what the board knows as one JSON object: the stories with their
states (`needs-you`, `stalled`, `running`, `done`), the sessions of each, the FOR ME steps, and
the live sessions of no story. Its `version` field is raised when a field is renamed or dropped.
The format is the promise, the code behind it is not: the `board` README, "`flowkit-board
snapshot`: the stories as JSON". It needs `bun`, or Node 22.18 or newer.

New in `board` 0.3.0, and not yet stable: their names and what they hold may still change
until a release's notes say they stay, and while they do `version` does not count them.

- `workspace` on every story, on each of its sessions and on each session of no story: the
  [workspace](#workspaces) it is in. The board reads the list and
  [the sessions file](#the-sessions-file) itself for it. A story's is its file's last
  `> workspace` line's; its sessions take the story's, and a session of no story its own entry's.
  A session whose entry gives it a role (a coordinator) is one of no story there, in `loose` and
  in its own entry's workspace, whatever story names it, and it turns no story's card.
  `default` stands for no name and for one that is listed no more.
- `cwd` on a session: its folder's whole path, beside `repo`, the folder's name.
- An object for a story that a launch started and no session has closed yet (`closes` is `0`).
- `watches` and `capacity` at the top: the open watches, and the capacity gate's slots, its queue
  and its resources, from `capacity/status.json`. A launch that waits for a tmux server is a
  `queue` row whose `waits` is `server`, with the sentence to show as its `why`. New in board 0.6.0, and not yet
  stable: on a watch, `starts` (the session it starts when it turns green), `at` (epoch
  milliseconds: the time a watch of a start that waits for its time sleeps until, its `state`
  `waiting-at` until then and `pending` from its first ask on) and `says` (the event it waits for,
  in plain words), each null where the watch has none and where `handoff` 0.25.0 or older wrote
  `status.json`, whose version stays 3. Take a `state` you do not know as a watch that is open:
  `sleeping` (new in `handoff` 0.48.0, not yet stable) is a merge or pull request's watch that told
  its end before the merge and goes on once the answer changes (the `handoff` README's "Watches").
  New in board 0.12.0 and `handoff` 0.34.0, and not yet stable: a `queue` row's `group`, the part
  of the line it waits in, `watch`, `first`, `priority` or `queue` (the rest), in the drain's
  order; the rows stay oldest first, and sorted by `group` in that order, then by `id`, they are
  in the order `flowkit-capacity status` numbers them. Take a group you do not know as `queue`.

- `workspaces` at the top: the listed names, `default` first, also those nothing is in.
- `needsYou` at the top: everything that waits for you, each with its `kind`, `story`, `workspace`,
  `session`, `name`, `text` and `at`: a `question` of [the answer channel](#the-answer-channel)
  (with the pending record's `nonce`; the board reads the records itself and leaves out one whose
  hook is gone), a session at a `prompt`, a pane `parked` at a start-up prompt (with its `place`),
  a `launch` that waits for a tmux server (with its `queueId`), and a story whose last close left
  the `next` step to you (a start a `> discarded` line ended is not). A story's item takes its
  story's workspace, one of no story its session's.
- `ticked` on a FOR ME step: whether its tick is set, and beside it `tickedAt` (new in board 0.5.0, not yet
  stable): when, from the ticks' file's `at`, null for a step that is not ticked and for a tick
  that `board` 0.4.0 or older set, which keep no time.
- `at` on a FOR ME step (new in board 0.5.0, not yet stable): the time in the heading of the section that lists
  it, its `from`; a step listed again stands once, under its newest section, with that one's
  time. `board` 0.4.0 and older give none.
- `creator` on every story (new in board 0.5.0, not yet stable): who launched its first session, from the first
  `> launched` line of its file ([The story file's lines](#the-story-files-lines)):
  `{"kind": "session", "name": "<name>", "session": "<session id>"}` for a session (`name` is null
  where its name is not one word), `{"kind": "you", "name": null, "session": null}` from outside
  any session, `{"kind": "watch", "name": "<the watch's name>", "session": null}` for a watch's
  launch. It is null where that line names nobody (a line from before), where a heading
  `## <title> · <YYYY-MM-DD HH:MM>` stands above it (a close, a watch's section, a final report,
  a review's findings: the story began before that launch), and with no such line. `board` 0.4.0
  and older give none. Every form and every null case is a case of
  `plugins/handoff/tests/fixtures/launched-by.json`, which the board's tests read too: hold a
  reader of the line of your own to it.
- `markedPriority` on every story (new in board 0.23.0 and handoff 0.46.0, not yet stable): `true`
  while the task carries your priority mark (its file's last `> priority` line says `on` and no
  final report, but one asked early, stands after it: [The story file's lines](#the-story-files-lines)),
  `false` otherwise. A board of 0.22.0 or older gives none: read a missing field as `false`. It is
  your own word on one task: a `priority =` folder of `capacity.conf` and a queue row's `group` say
  nothing of it.
- `deadline` on a watch (new in board 0.23.0 and handoff 0.46.0, not yet stable): the time a
  `--check` watch waits until, epoch milliseconds: its `--deadline`, or from `handoff` 0.48.0, where
  none was given, seven days after its add or its `--at` (before, `null` for such a watch, which
  waited six hours); `null` for a watch of a request or a ref and from a `status.json` of `handoff`
  0.45.0 or older.
- `askedBy` on every item of `needsYou` (new in board 0.23.0, not yet stable): `{"name", "where"}`,
  the person whose request the chain of the item's session works for, as a step's `askedBy` reads
  the `> asked` lines; `null` otherwise. `handoff`'s reminder puts what a person waits on first by it.
- `starts` on every FOR ME step (new in board 0.24.0, with `handoff` 0.49.0, not yet stable): the saved
  session that starts once the step is marked done ([The story file's lines](#the-story-files-lines)),
  `{"name", "kind", "model", "effort", "confirm": "<model>/<effort>" | null, "savedAt": <ms>}`, or
  `null`. It is given only while the step is open, `~/.claude/flowkit/waiting/<name>.json` holds that
  session for that story with its saved prompt there, and no live session has its name; `confirm` is
  what `--confirm` has to carry, for an effort above `xhigh` alone. The press behind a "Done, Start" is
  `flowkit-start done <the step's key>` ([above](#flowkit-start-a-start-by-a-program)). And on an item of
  `needsYou` of kind `next`: `[{"name", "step": <key> | null}]`, one for each session the story's last
  close left for you to start, with the key of the open step whose `starts` names it. Its `text` is as
  it was. A step's `parts.expect` leaves the `Starts:` line out.
- `about` on every story (new in board 0.10.0 and handoff 0.31.0, not yet stable): what the task is
  for, from a `> about` line of its file ([The story file's lines](#the-story-files-lines)): `{"text":
  "<one line>", "at": <epoch ms>, "by": "<the session its launch started, or to-do-check>"}`, the
  first line of a launch, else the To Do Check's first; null with neither. A section's links and
  requests take nothing from it.

- A story's `steps` are cut (new in board 0.6.0): the newest `## Final report`'s list and the steps of each
  section after it (a watch's, a fix's close); every close's where there is no final report.
  `forMeFrom` is one of those sections, or null. Once per ticks' file the carry ticks what the cut
  newly shows on a story that showed no open step before (`flowkit-board carry`, which the Pane
  runs; the file keeps the keys it ticked as `carry`), and the export shows a file not carried yet
  as the carry will leave it: it writes nothing. A carried tick has no `tickedAt`.
- `testQueues` at the top (new in board 0.6.0, not yet stable): every `<name>.tests.md` of the stories folder,
  beside a story file or not, with its `story` (null with none of its name) and its `workspace`
  (its story's; else its name where that is a listed workspace; else the one most of its lines'
  tasks are in; else `default`). Each line, there and in a story's `tests`, gains `yours`, whether
  it waits on you by the rule `handoff`'s reminders apply (a stage of `ready` or `testing` and a gate that does
  not start `merges on green`), and `story`, the story its item names by its first word (equal, or
  that name and a `-`), else null. Both readers of the lines are held to
  `plugins/handoff/tests/fixtures/test-lines.json`: hold yours to it too.
- Four more fields on every FOR ME step (new in board 0.8.0, not yet stable): what the board reads
  in it beside its text, for a reader that groups and folds steps. The board ticks, drops and
  rewrites nothing by them, and a step's `key` is built as before. `requests`: the merge and pull
  requests its text names (a URL, `!12`, `app!12`, `MR !12`, `PR 24`), each with its `url` (a name
  without one resolved through a watch of that name, else among the story's own URLs; `null` where
  that gives none or several), its `state` (`open`, `merged`, `closed` or `unknown`: what flowkit
  last saw of that URL, an open watch in `capacity/status.json`, the newest section of one that
  ended, or what the forge answered the watch poller about a request no watch looks at (below); a
  close's words are no state), `seenAt`, `seenBy` and `watched` (whether an open watch still looks
  at it, or the state is as last seen). `asksOnly`: the
  URL of the one request the step asks to be reviewed or merged when it asks nothing else, read
  narrowly; two steps of one story with the same `asksOnly` ask the same thing. `watch`: on a line
  of a watch's section, the watch's `name`, the `request` its section is about and `alarm`, whether
  the line stands whatever becomes of that request (a start that failed, a red after the merge)
  rather than one that a newer line about it, or its merge, makes old. `later`: why it can wait
  (`waits`, `optional`, `nothing-now`; read a word you do not know as one that can wait). The
  `board` README has each rule. Every line a watch writes, with what the board reads in it, is a
  case of `plugins/handoff/tests/fixtures/watch-lines.json`: hold a reader of your own to it.
- `stop` on each of `capacity.resources` (new in board 0.6.0, not yet stable): on a free resource that `handoff`'s
  minute pass stopped (its `stop` line), `{"state": "stopped" | "failed", "at": <ms>, "code":
  <words, or null>}`, until a lease or a session's command on it; else null. It is what flowkit did,
  not a look at the device.
- `purpose`, `serves`, `phase`, `readyAt`, `readyUntil`, `askedAt`, `steps` and `part` on each of `capacity.resources`, and
  `purpose` and `serves` on each of `capacity.queue` (new in board 0.27.0 with `handoff` 0.52.0, not yet stable): whose tests a
  session's devices are held for and how far they are. The `board` README ("What a To Do page reads") has each;
  `plugins/board/tests/fixtures/held.json` has one hold of each state and what the commands below answer. `phase` `ready` is a
  test to do now: ring once per `readyAt`, show `readyUntil` as the time it waits until, and ask again while `askedAt` is set. A
  test line's own `readyAt` is older and another thing: since when it is built.
- `rig` on each test line, `readyAbout` and `endsAbout` on each of `capacity.resources`, and `held`, `heldUntil`, `pressedAt`, `place` and
  `startsAbout` on each of `capacity.queue` (new in board 0.28.0 with `handoff` 0.53.0, not yet stable): the session that puts a test on the
  devices and how near it is, and the hours of what is held and of what waits, each `{"from": <ms>, "to": <ms>, "overdue": <bool>}` or null.
  Show an hour as its range, say overdue where it says so, and show none for null: nobody knows. The `board` README ("What a To Do page
  reads") has each; `held.json` has a rig in each state.
- What an app runs for a test on the devices (new in `handoff` 0.52.0, not yet stable), `<queue>#<item>` one argument. Each
  prints a line on stdout with exit 0, else one on stderr: exit 1 the state does not allow it now (the line says who has the test
  and how far it is), 2 a wrong call, which an older `handoff` answers to a command it does not know as well.
  `flowkit-capacity testing <queue>#<item>` is the user's Start: exit 0 also when they have started already, 1 where the test is not
  `ready` (not on the devices of a hold that waits for them). `flowkit-capacity keep <queue>#<item> [--minutes 60]`: the devices wait that long from now; 1 unless `ready`.
  `flowkit-capacity result <queue>#<item> passed|failed [--words <text>]`: the test's line and the hold that serves it keep the
  result; 1 where the queue has no such line. None of them types into a session: tell the holder yourself
  (`flowkit-session hand`).
- What an app runs for a test that is not on the devices (new in `handoff` 0.53.0, not yet stable; "Prepare, and a rig that waits for
  you" in its README). `flowkit-capacity prepare <queue>#<item>`: the rig that serves it is next. Exit 0 it is on its way or on the devices, 11 it waits,
  both with a line on stdout; 3 no rig is queued or saved for it: ask for one; 12 it is a saved start and the user is marked
  away (`flowkit-away back` first); 13 press again with `--confirm <model>/<effort>` once they said yes to that rung (the step's
  `starts.confirm`); 15 a launch hold is set and nothing is kept of the press; 1 not now, and the line on stderr says why. One that starts a saved session answers once that session is up, as
  `flowkit-start done` does. `--undo` takes the press back while the rig waits, 1 once it started.
  `flowkit-capacity defer <queue>#<item> --until <YYYY-MM-DD HH:MM>`: the test's rig is held back until then, `--undo` ends that; 1
  no such line, or not put off, 2 a time that is past. The line of an 11 names what it waits for, and the hours only where they are known: the
  export's `startsAbout` has them too.
- `source`, `askedAt` and `askError` on every request of a step and on a watch's `request` (new in
  board 0.10.0, not yet stable), with `handoff` 0.31.0, whose watch poller asks GitLab or GitHub,
  about every ten minutes, about each request whose URL an open FOR ME step writes out and no open
  watch looks at, and keeps what it hears in `~/.claude/flowkit/requests.json` (flowkit's own: read
  it if you must, never write it). `source` is `watch` or `forge`, where `state` comes from, `null`
  with `unknown`; a forge's answer has `seenBy` `forge`, and its `open` counts for 30 minutes.
  `askedAt` is when flowkit last tried the forge about it, else `null`. `askError` is why that try
  failed, else `null`: a failed ask newer than an `open` makes `state` `unknown`, never `open`
  (`merged` and `closed` stand), and a reader shows "could not ask: <askError>" in its place. The
  CLI the poller asks through is `capacity.conf`'s `glab =` or `gh =`, else the newest open watch's
  on that host, the one that last answered there, the one on its `PATH`. It asks gitlab.com,
  github.com and the hosts `capacity.conf`'s `forge_hosts =` names (apart by spaces or commas, above
  the first section), no other: a request on another host has the `askError` `<host> is not asked:
  capacity.conf's forge_hosts does not name it`. The URLs it reads in a
  step are the cases of `plugins/handoff/tests/fixtures/request-urls.json`, which the board's tests
  read too: hold a reader of your own to it.
- `restartHold` in `capacity` (new in board 0.10.0, not yet stable): the restart hold, `{"at": <ms>,
  "by": "<who>"}`, read from `capacity/restart-hold` itself (not from `status.json`) and `null` once the
  machine has booted since it was set, as `flowkit-capacity restart-hold` and the gate read it ([Before
  a restart](#before-a-restart-restart-check-and-the-restart-hold)); `null` without one. New in board
  0.32.0: `bootId`, `os`, `limit`, `until`, `readyAt`, `why`, `waits`, `steps`, `cost` and `saved`, what
  the file of one that gets the machine ready says ([Getting ready](#getting-ready-restart-hold-on---minutes)),
  every time in milliseconds, each null for a plain one; and `null` past its `until`.
- `restartReasons` at the top (new in board 0.32.0, not yet stable), with `handoff` 0.57.0: why this machine needs a
  restart, each `{"kind", "why", "since"}` as [`restart-check`'s `reasons`](#why-a-restart-is-needed-reasons) has it but
  for `since`, in milliseconds or null. Always a list, empty while nothing asks for one, whatever `status.json` says.
- `limit` on every session, in `stories[].sessions` and in `loose` (new in board 0.10.0, not yet
  stable), with `handoff` 0.31.0: why the session stopped and what becomes of it, from its record of
  the stop (`~/.claude/flowkit/retry/<session id>.json`, [the hand-off at a usage
  limit](#the-hand-off-at-a-usage-limit)), `null` without one and for a record of another process
  than the session's live one: `{cause, error, at, state, reset, continuesAt, continuedAt, tries, login, claim}`. `cause` is `usage` or `error`, `error`
  Claude Code's word (`rate_limit`, `overloaded`, ...), `state` the waiter's word or `null` before it
  has one (`waiting`, `native`, `continued`, `moved`, `unreachable`, `gave-up`, `switched`, or what
  was in a continue's way; take a word you do not know as one that waits), `reset` a usage limit's
  reset where flowkit knows it, `continuesAt` when flowkit types its continue (only while the waiter
  that wrote it for this stop lives and no claim holds; never for an API error), `continuedAt` its
  last continue, `tries` the continues typed, `login` a usage limit's `{config, email}` (the email
  only while that login's account file names the stop's account), `claim` `{by, until}` while one
  holds. Times in epoch milliseconds. A button that continues it runs `flowkit-session continue
  <session>`. Every case, with that command's answer, is one of
  `plugins/handoff/tests/fixtures/limit-records.json`, which the board's tests read too: hold a
  reader of your own to it. New in board 0.25.0 and `handoff` 0.50.0, and not yet stable: `waits`,
  `true` where nothing continues the stop by itself any more, so that it waits for you: a kind
  flowkit does not continue, its tries used up (`gave-up`; a login's second stop), `unreachable` (a
  usage limit's or an API error's: no tmux pane), any API error while `autoretry` is off or while
  you are at the computer and the session is no coordinator's, its waiter alive or not, and a usage
  limit whose resume is off (Claude Code's own wait may still continue that one: flowkit does not
  look); `false` while a waiter that would type, Claude Code's own wait or a claim has it, and once
  it went on. A board of 0.24.0 or older gives none: there take `gave-up`, `unreachable`
  and every API error but `server_error` and `overloaded` as waiting for you.
- `refused` on every session, in `stories[].sessions` and in `loose` (new in board 0.22.0, not yet
  stable), with `handoff` 0.45.0: the command auto mode refused on which the session ended its turn,
  from its record (`~/.claude/flowkit/refused/<session id>.json`, `handoff`'s README "A command auto
  mode refused"), `null` without one and for a record of another process than the session's live
  one: `{since, tool, purpose, command, cut, reason}`. `since` is when that turn ended (epoch
  milliseconds), `tool` the refused tool, `purpose` what the call said it was for or `null`,
  `command` its command (a tool that takes none: its input as JSON), `cut` whether it was cut at 8000
  characters, `reason` auto mode's. No card state and no `needsYou` item comes of it. Allow Once
  runs `flowkit-session tell <session> 'Yes, run this exact command once, as one whole string:
  "<command>"'` with the command whole (never while `cut` is true): auto mode checks it again and
  lets it through for such a line, not for a bare yes. Leave It runs `flowkit-session leave
  <session>`: `left` (exit 0), or the word `no-refusal` (exit 3) when none waits. Every case is one
  of `plugins/handoff/tests/fixtures/refused-records.json`, which the board's tests read too.
- `closedAt` on every session in `stories[].sessions` (new in board 0.11.0, not yet stable), with
  `handoff` 0.32.0: when its close was recorded in its story file (the newest section of its name,
  not a final report, at or after the minute it started), epoch milliseconds, `null` while none. A
  session with one gets neither a line box nor Stop: `flowkit-session tell` and `stop` refuse it on
  the same rule. Every case is one of `plugins/handoff/tests/fixtures/closed.json`, which the
  board's tests read too.
- `model` on every session in `stories[].sessions` and `loose` (new in board 0.33.0, not yet stable): the exact id of the
  model the session is set to, also while a fallback model answers, as `handoff`'s status line last wrote it into
  `session-stats/<session id>.json` (`model_id`, for example `claude-opus-5-5`); `null` with no such record and with one from before the session's process began, never a guess.
  It says nothing of newer versions: a session on an older one of a family than another live session is the reader's to tell.
- `stoppedAt` and `lastWords` on every session in `stories[].sessions` (new in board 0.30.0, not yet
  stable), with `handoff` 0.55.0: a task's session that sits at its prompt with nobody told of it. Since
  when, epoch milliseconds (the end of its first turn after the last line you or another session sent it: a
  turn that a notice or a line of flowkit's started does not move it, but for the line that tells it of a
  Done, a tick or a drop of the to-do it waits for), and the start of its last reply, at
  most 600 characters, cut with `…`, line breaks kept, `null` where it has said nothing. Both are `null`
  while the session works or asks, once it has closed since its launch, while it has a `limit` or a
  `refused` or a step's `neededBy` names it, for the story's reporter, and for a session whose hooks are
  older. No card state and no `needsYou` item comes of it, and how long is long enough to show it is the
  reader's: the board's Pane takes ten minutes. They come from `~/.claude/flowkit/stopped/<session
  id>.json`, which `handoff`'s hooks alone write (its README, "A to-do mid-run"); read the export, not
  the file.
- `handovers` (new in board 0.11.0, not yet stable), with `handoff` 0.32.0: what you handed a
  session through `flowkit-session hand`, one object each for 7 days from its `at`, whatever its
  state, the open ones first, then by `at`, oldest first: `id`, `at` (epoch milliseconds),
  `session`, `name` and `workspace` (the session it was handed to; its workspace as listed, else
  `default`), `text` (as handed, without the id), `state`, `doneAt` (when it was done: the newest
  close or merge of its targets, epoch milliseconds; `null` while it is not done) and `targets`,
  where the work went, oldest first: `story`, `at` (its `> handover` line's time), `how` (`launch`,
  or `into` a task already running), `name` (the launched session's, `null` for `into`), `state`,
  `queuePlace` and `eta` (where its launch waits, as `flowkit-capacity status` numbers the queue,
  and when it is expected to start; `null` when nothing of it waits), `requests` (the merge and pull
  requests its window names, each the object a step's `requests` holds), `outputs` (the texts
  `handoff.py save-text` saved beside the story in its window: `name`, `path`, `at`) and `closedAt`
  (its window's newest close, `null` while none). A target's state comes from its window, the story
  file from its `> handover` line down to the next one, and from the closes below that of the
  sessions it owes (a session that closes after a later hand-over's line still closes its own
  target; a hand-over sent `into` a task takes that task's next close): `queued` (its launch
  waits), `working`, `needs-you` (a question, a prompt, an unticked FOR ME step of the window, a
  close whose `Next:` names no session's start), `open` (a request named and not merged, or a watch
  it waits for), `merged` (a watch it waits for and a request of its window merged; one closed
  without a merge is not), `done` (a close whose `Next:` is none, or a final report, with no
  request open; new in board 0.20.0, a session a `> launched` line of the window started holds the
  target `working` or `needs-you` while it runs with no close of its own there, a final report
  notwithstanding, and one that ended or is gone changes nothing),
  `ended` (its sessions gone with no close; a session nothing shows yet counts as
  `working` for ten minutes from its launch or from the close that started it, as on its card). A
  session a close of the window started, queued or left pending takes the target with it until its
  own close stands there; one left pending is `needs-you` only until it runs or waits in the queue.
  The hand-over's `state` is its least advanced target's, in this order: `needs-you`, `ended`,
  `queued`, `working`, `open`, `merged`, `done`; `sent` while it has none. New in board 0.15.0 (not
  yet stable), with `handoff` 0.38.0: `reply`, `{text, at}` or `null`, the last text of the turn of
  the session it was handed to that read it (`flowkit/handover-replies.jsonl`, written by handoff's
  Stop hook), at most 4,000 characters, cut with `…`, on every hand-over that has one; and a
  hand-over with no target that has a reply is `answered`, listed with the done ones, its `doneAt`
  the reply's `at`. New in board 0.25.0, and not yet stable: `needs` on every target, `{"steps":
  ["<step key>"], "sessions": ["<session id>"]}`, what holds it at `needs-you`: the open steps that
  wait for you, by the `key` `flowkit-board tick` takes (the unticked ones of its window, and the step
  that holds a start its close left to you), and its sessions that ask you something. Both `[]` on a
  target that is not `needs-you`, and where neither names what waits (a close whose `Next:` is words
  of its own, a start no open step holds). A board of 0.24.0 or older gives none.
- A task's thread (new in board 0.26.0 with `handoff` 0.51.0, not yet stable). `id` on every FOR ME
  step: ten hexadecimal digits, opaque, made of its story and the words of its one line, so that a
  Final report's copy, the step it copies and the same words listed again have the same one (each
  case of `plugins/handoff/tests/fixtures/for-me.json` has them, `ids`). Link to a step by it; tick by
  the `key`. `about` on every hand-over: the tasks and steps it was filed under as a question,
  `[{"story", "step"}]`, `step` a step's `id` or `null` for the task as a whole, `[]` for none; and
  `replies`, every reply to it, `[{"text", "at"}]` by `at`, each with everything its turn said, at most
  4,000 characters (the thread has it whole): `reply` stays the last text of the turn that read it,
  and a line another session added with `flowkit-session reply` is `reply` only until the session
  that was asked has one of its own.
  `thread` on every story: `{"questions", "lastAt", "lastReplyAt"}`, how many questions are filed under
  it, when its thread file last got a line and when the newest reply to one of them came, `0`, `null`
  and `null` without any: ask `flowkit-board thread` again when `lastAt` or `touchedMs` moves. An answered
  card moves neither: ask again too once a question of one of the task's sessions is answered, and once more
  about five seconds later, since the transcript gets the answer after the export loses the question.
- `watches` on every session, in `stories[].sessions` and in `loose` (new in board 0.14.0, not yet
  stable), with `handoff` 0.37.0: how many watches (Monitors, crons, wakeups) alone keep busy a
  session whose turn is over, read from `capacity/running.json` and Claude Code's record of its
  process, which must still say `shell` at the time the tick's pass saw. Such a session is `state:
  idle` here, though the board keeps it `working` on its cards and lists; `watches` is `null` on
  every other session. `plugins/board/tests/fixtures/running.ts` is that file as handoff writes it.
  The `board` README has it in full ("`flowkit-board snapshot`: the stories as JSON").
- `restore` at the top (new in board 0.14.0, not yet stable), with `handoff` 0.37.0: the sessions
  that ran before the last restart and are missing, and the last restore, `{before, missing,
  command, way, run, hold}`, read from `capacity/running.json` and `capacity/restore.json` as `flowkit-capacity
  restore` reads them ([After a restart](#after-a-restart-restore)); `null` when nothing is missing
  and no run is known. A button that brings them back runs `flowkit-capacity restore --detach`.
  New in board 0.19.0, with `handoff` 0.41.0: each missing session's `role` (`coordinator`,
  `slice`, `reporter`, `one-off`, or `null` while unknown) and `story` (a slice's story, else
  `null`); the run's `said` (the command's last line, `null` for none) and the result `declined`
  (it restored nothing here); and `hold`, `{"until": <ms>}` while launches wait for the sessions
  from before the restart, else `null` ([After a restart](#after-a-restart-restore)); while it
  holds, no `eta` in `capacity.queue` is earlier than its `until`.
  New in board 0.32.0, with `handoff` 0.57.0: the run's `by` (`press`, or `prepared` for one that began by
  itself, `null` of an older handoff) and `sessions`, each `{id, name, role, story, back, as, login}`: whom it
  was for, whether it saw each back, and whether that one stands at a login that is `out`. `missing` is live,
  `sessions` as the run ended but for `login`: count who is back by `missing`.
  New in board 0.34.0, with `handoff` 0.59.0: `before.prepared`, whether you had got ready for that restart, so that a run
  by itself is due (`null` until the tick's first pass of the boot, and of a handoff before 0.57.0; none comes where
  every missing session that ran in a tmux pane is `aside`), and on each missing
  session `aside`: a tmux server was started empty since, and only `flowkit-capacity restore --beside --detach` brings
  that one back.
  New in board 0.35.0, with `handoff` 0.61.0: `way`, what a restore brings them back by (`command`, `flowkit`, its own way, or
  null for nothing; offer the button where it is not null, and of an older board where `command` is true), and on each of the
  run's `sessions` `why`, the sentence for one flowkit's own way did not bring back, else null.
  `plugins/board/tests/fixtures/running.ts` and `restore.ts` are the two files as handoff writes
  them. The `board` README has it in full ("`flowkit-board snapshot`: the stories as JSON").
- `dropped`, `title` and `titledAt` on a FOR ME step (new in board 0.9.0, not yet stable), beside
  `ticked` and like it only when the ticks' file is one the board reads: whether its tick is a drop
  (taken off the list as outdated, not done; it is ticked too), the short title `flowkit-board apply`
  keeps over its text (the text stays as it is), else null, and when that title was set, else null.
  New in board 0.29.0, not yet stable: `drop`, who dropped it and why, `{"at", "by", "why"}`, `null` for a step that is
  not dropped: `at` its `tickedAt`, `by` the session that did, `null` for you, `why` its line, `null` where nothing was
  said. `dropped` stays the boolean it is.
  New in board 0.31.0, not yet stable: `drop.with`, and on every step `after` (what it waits for), `placed`,
  `before` (the steps that wait for it), `unlocks`, `replaces` (the steps it took the place of) and `order` (which to
  do first); `requests` leaves out what an `After:` names (the board README, "What a step says of others").

One whole export is `plugins/board/tests/fixtures/snapshot.json`, which the board's tests assert:
build your reader's tests from it.

More verbs, new and not yet stable too (the `board` README has each in full):

- `flowkit-board tick <key>...` and `untick <key>...` set a FOR ME step's tick and take it off
  (and, new in board 0.6.0, `carry` runs the carry above, once),
  by the step's `key` in the snapshot. With `apply` below, they are the one writer of the ticks' file,
  `~/.claude/flowkit/board-ticks.json` (`{"version": 1, "ticks": {"<key>": true}}`), under a lock: read
  the file as you like, and write it through them. New in board 0.5.0, and not yet stable: beside `ticks`, `at`
  holds when each tick was set (`{"<key>": <epoch ms>}`). `board` 0.4.0 and older write no time
  and keep the time of a key they untick: take a time only for a key `ticks` holds, as the
  export does. For one release the plugin also keeps its earlier copy of the ticks and brings the
  two together at a session's start and at the Pane's refresh, for the sessions that still run the
  release before.
  New in board 0.9.0, and not yet stable: beside them, `drops` (`{"<key>": <epoch ms>}`: the ticked
  keys whose tick is a drop, each with the time of the tick it marks; a drop counts only while `at`
  holds that time for its key, since `board` 0.8.0 and older keep the map when they untick) and
  `titles` (`{"<key>": {"title": "<one line>", "at": <epoch ms>}}`), which `apply` writes, and
  `untick` takes a drop off with its tick.
  New in board 0.24.0, and not yet stable: `tick` from inside a Claude Code session (`CLAUDECODE` is set)
  refuses a step whose `starts` is not `null`: exit 1, nothing ticked, the line on stderr naming
  `flowkit-start done`, which starts the session and ticks the step. `apply` refuses such a `tick`, `drop`
  or `sent` alone (`why` `starts`) and makes the list's other changes. From outside a session both pass
  and start nothing.
  New in board 0.29.0, and not yet stable: `apply`'s `drop` takes `why` and `by`, kept beside `drops` in `dropNotes`
  (`{"<key>": {"at", "by", "why"}}`, `at` the time of the drop it is of, which it counts for alone), and an `untick`
  takes them off. A drop from inside a session needs a `why` (else `refused`, `why` `why`), has that session's name
  as `by`, and takes off only the steps of its own chain, the sessions and watches the story's `Next:` lines
  join (a coordinator is of none); another's (else `refused`, `why` `chain`) within five minutes of a line of yours to that session, or with
  `"handover": "<id>"`, a hand-over of yours to it. Your own drop is refused for none of this (the board README,
  "A session's drop").
  New in board 0.31.0, and not yet stable: `apply`'s `drop` takes `"with": "<step id>"`, the step that takes its
  place; a session's drop is refused too (`why` `kept`) where you put the step back or chose Keep since it was
  written; and `apply --dry-run -` answers the same and writes nothing. `flowkit-board after <step id> [<what>]…`
  sets what an open step waits for (the board README, "`flowkit-board after`"). Both keep their part of the ticks'
  file, by the step's `id`: `after` and `putBack`. `putBack` notes your own untick alone: not a session's, and not
  one of flowkit's, which runs `untick` with `FLOWKIT_BOARD_BY=flowkit` and no `CLAUDECODE` to open again what it
  had ticked for a Done that came to nothing. A program of yours that unticks on its own, not on your press, sets
  that variable too.
- `flowkit-board digest`, `check` and `apply` (new in board 0.9.0) are the To Do Check. `digest` prints
  the open FOR ME steps (every step that is not ticked, or those of the keys given) numbered, each with
  what happened since it was written: its story's state and the sections after it, the state of each
  request it names as flowkit last saw it, and the state of each session it names; and the same in
  words. `check` hands that to one Claude Code session (`claude -p`, Sonnet at effort high, safe mode,
  no tools, nothing saved), which answers each number `keep`, `done`, `outdated`, `shorter` with a
  title, or `unsure`, and prints the proposals by key, each with the `do` `apply` takes for it, and the
  numbers it kept, left unanswered or named wrongly; a failure has its word in `error`. Nothing is
  written. A watch's line is never dropped, and a watch's alarm never proposed for removal. `apply`
  takes the changes a person keeps, `tick`, `drop`, `title` and the way back, `untick` and `untitle`,
  on stdin as a JSON list, each with the step's `at` as the check saw it, makes them under the ticks'
  file's lock and reports each one: `applied`, `already`, `gone` (the step as the check saw it is not
  there now: its story's file changed since, and nothing is made for it) or `refused` (a drop of a
  watch's line, which is only ticked, or a title that is no one shorter line). Up to board 0.14.0
  nothing started a check by itself; new in 0.15.0, with `handoff` 0.38.0, `check --auto` does (the
  board README, "The To Do Check by itself"). New in board 0.10.0, and not yet stable: what a task is for. The digest's `stories` each
  have the story's `about` (null with none), its text says `About: <line>` or `About: none yet.`
  under each task, and the session writes `about <task>: <line>` for a task with none: `check`
  prints them in `abouts`, `[{"story", "text"}]`, one a task at most, made one line of at most 200
  characters (`[]` whatever happened, a failure too; the check's `version` stays 1). `apply` takes
  `{"do": "about", "story": "<slug>", "text": "<one line>"}` and appends `> about to-do-check · <time> ·
  <text>` to that story's file while it has no `> about` line at all; its result has `story` where a
  step's has `key`: `applied`, `already` (the file has one, a launch's or the check's), `gone` (no such
  story file), or `refused` (`why`: `text`, nothing left of it once made one line; `story`, its file
  could not be read). An about is no tick: it leaves the ticks' file as it is. New in board 0.15.0:
  it appends while the task has no goal (the story's `about`), and with `"replace": true` whatever
  goal it has, `already` for the same text; `{"do": "unabout", "story": "<slug>"}` appends `> unabout
  to-do-check · <time>` while the task has a goal, `already` while it has none (the board README,
  "`flowkit-board digest`, `check` and `apply`").
- `flowkit-board thread <story> [--json]` (new in board 0.26.0) prints what happened in one task, in order:
  the requests and launches, each close in one line, each watch's end, the lines told, the FOR ME
  steps as they were written, ticked and dropped, every question about it with its replies, and (`card`, new in
  0.29.0) what its sessions asked you on a card with your answers, while handoff.conf names a listener for the
  answers (`docs/ask.md`). It
  reads that task's files alone, and of the sessions that asked something the transcripts, and starts nothing,
  so a page may ask often; `token` changes when one of them says something new. `--close <ref>` prints one close whole, `--brief` what a session needs before it answers
  about the task. The `board` README has each field. The answers for a made-up task are
  `plugins/board/tests/fixtures/thread/`, which the board's tests hold the command to: build your
  reader's tests from them.
- `flowkit-board version [--json]` prints the plugin's version, the snapshot's and the ticks'
  file's, and the runtime it found (`bun`, `node` or none). It answers without a runtime: that is
  how a caller learns one is missing. New in board 0.9.0: `check`, the version of the To Do Check's
  JSON, which a board without its verbs does not give. New in board 0.26.0: `thread`, the version of
`flowkit-board thread`'s.

## A launch driver

`driver=<name>` in `handoff.conf` starts every session through an executable of your own,
`flowkit-driver-<name>`, which answers three requests (`open`, `list`, `type`) and up to four more.
[`drivers.md`](drivers.md) is its contract, and `flowkit-driver test <name>` tries one request by
request. It is experimental until a driver written outside this repository passes: until then a
release may still change the requests, and the `handoff` README's notes name any change.
`flowkit-session` works over an outside driver as it does over tmux.

## The answer channel

A session's question (the AskUserQuestion tool) is published while it waits, and one program of
yours may show it and answer it over a Unix socket: the one whose code signature meets the
requirement in `handoff.conf`, `ask_listener=<code requirement>`, a line you write by hand and no
command sets. [`ask.md`](ask.md) is its contract: the files under `~/.claude/flowkit/ask/`, the
socket's messages, `flowkit-ask` (`status`, `list --json`, `answers`, `version --json`) and the
fixtures a listener's tests replay. It is not yet stable: until a listener has shipped against it a
release may change any of it, and the `handoff` README's notes name any change. The check of who
listens needs macOS; elsewhere a question is published and never answered from outside.

## More places that take something of yours

Each is described where it lives, and each takes a value or a file, never code inside flowkit:

- your own model ladder, `~/.config/flowkit/ladder.md`: the `handoff` README, "Your own ladder";
- a step of your own in every close: the `handoff` README, "Close step";
- a watch on anything a command can check, and a command run when it turns green
  (`flowkit-watch add --check …`, `--on-green-run …`), or a session started then, from a time on
  (`--at …`, `--on-green …`): the `handoff` README, "Watches";
- machine resources that only one session may use at a time (a device, a local stack): the
  `handoff` README, "Capacity";
- the plan's usage as data, `flowkit-usage --json`: the `handoff` README, "The flag files and
  `flowkit-away`: the seam".
