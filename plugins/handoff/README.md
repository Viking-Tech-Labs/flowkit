# handoff

Close a Claude Code session so the next one starts cold, with nothing lost and nothing worked out
twice: green work committed, stale docs fixed, a pick-up block written into the repo's plan doc,
the next session's prompt drafted when repo work is left, and the close recorded in the story's
file.

Install, after adding the flowkit marketplace (see the root README): `claude plugin install handoff@flowkit`.

Skills are always typed with the plugin's name in front (`/handoff:close`), so a skill of your own
called `handoff` keeps working beside this one.

| Skill | What it does |
|---|---|
| `/handoff:close [modes] [what next]` | Closes the session: commits green work (never pushes), fixes docs it made stale, writes the pick-up block, drafts the next session's prompt when repo work is left, closes with `DONE` / `FOR ME` / `OPEN` / `LEFT` and records the close in the story file. |
| `/handoff:away` | Marks you away (`~/.claude/away`, in effect five minutes later, cleared by `/handoff:back` or 12 hours after): the idle coordinators get a last call at once; then every session, running already or started later, stops asking and takes the recommended option, marked "(auto)", unless you typed to it in the last five minutes; a session already sitting on a question is told so (below). |
| `/handoff:awake` | Marks you out but reachable from a phone (`~/.claude/awake`, for 12 hours or until `/handoff:back`): the computer is kept awake between turns as while away, and sessions still ask you. It clears an away flag. |
| `/handoff:back` | Clears both flags, so sessions ask you again, and lists the sessions waiting on you right now, after the permission prompts the night gate denied while you were away (below, off by default). |
| `/handoff:spawn [single] <prompt>` | Starts any session with a prompt the way a close's `spawn` does: in its story's tab, or with `single` as a one-off in a shared `adhoc` tab ("open a fresh session in that repo"); with `report_to=on` the new session reports its verdict back here (below). |
| `/handoff:setup` | Offers the status line below, as a diff of your settings, and writes it only on your yes; asks which launch driver spawned sessions use, and for background sessions offers two settings of yours; offers the `handoff.conf` keys below (tabs closing on their own, continuing after an API error, clearing away at the keyboard, where a chain ends, a helper reporting back) and lists the ones that are run as a command; on macOS offers the timer that runs the tick (see "The tick"). `/handoff:setup remove` takes away what the setups installed. |
| `/handoff:setup-tmux` | Offers the tmux kit below and the one line that loads it from your tmux.conf, and writes only on your yes; explains the launch settings. |

Modes, combined freely: `quick` skips the docs sweep; `prompt-only` prints only the next prompt
(or the one line saying what remains); `overnight` runs unattended and sets the away flag; `spawn`
saves the prompt and starts the next session in the story's tmux tab, or in the background (below). Any other text is what the next
session should do, passed into its prompt as written.

## Starting the next session: spawn

`/handoff:close spawn` saves the next prompt and starts that session through `flowkit-spawn`
(`bin/`, on the PATH of Claude's Bash tool), with Remote Control on so you can follow it from
your phone (`remote_control=off` leaves it off). Two drivers are built in and set once with `/handoff:setup`; a third kind is an
executable of your own (see "An outside driver" below). The tmux driver:

- each story gets its own tab, named after the story; its sessions are tiled in launch order, up
  to 9, then a second tab `<story>-2`;
- it refuses when a session of that name already runs or the repo has uncommitted changes, since
  two sessions on one working tree overwrite each other's work (an untracked `.claude/`, where
  EnterWorktree keeps a session's worktrees, does not count); `--copy` starts the task in a copy of
  the project instead ("A copy of the project for each task" below);
- one launch into a story at a time finds or makes its tab, its reporter and its panes and types
  its lines; a second launch into the story waits for that (seconds: the wait for a session to
  come up is each launch's own), then sees the tab and the reporter the first one made. A pane a
  launch has taken is no other launch's, whatever runs in it yet (`--pane` on it is refused as
  busy, exit 5), and a session another launch is starting counts as running (exit 4). A launch
  that waited 60 seconds for its story's turn is queued instead (`QUEUED … · behind a launch of
  <story>`, exit 11): none goes on without it;
- it waits 15 seconds until `claude agents` lists the new session and prints its Remote Control
  link. `SPAWNED` says the launch is real: `listed=1` in it when Claude Code listed the session
  within that wait, `listed=0` when it had not yet but the typed line ran (or a process sits
  under the pane's shell). Such a session is most often waiting at a folder-trust prompt, and a
  pane that sits at one is reported with the prompt's first line (see "Start-up prompts");
- a line that never ran (the pane's shell read nothing in those 15 seconds) is taken back. The
  typed line starts claude only after it removed a token file; the launcher removes that file
  itself, and without it the line starts nothing, whenever the shell gets to it. A pane the
  launch made is closed, and the launch is queued (`QUEUED … · the line typed for '<name>' into
  pane <id> never ran and was taken back`, exit 11; a queued launch waits in the queue again),
  tried 5 minutes on like a queued launch that failed. A one-off (`--single`) has no queue to
  wait in: exit 1;
- a claude that exits at start-up (a bad flag, a broken install: within those 15 seconds the
  pane is a bare shell again and nothing is listed) gets the launch typed once more into the
  same pane, after the same refusals, with `warning: session '<name>' exited at start-up in
  <pane>; typed again` on stderr and `try=2` in the `SPAWNED` line; a second exit ends with exit
  10, `session '<name>' exited twice at start-up in pane <id>; its output is in the pane`, no
  session started, and the close records the prompt as pending with that pane under FOR ME;
- with `reporter=on`, a launch that finds no `<story>-report` running starts one first, so a
  story whose reporter died gets a new one at its next launch: in slot 1 of a new story tab,
  else in a pane split after the last one of the session's window (slot 2 of a one-pane window
  handed over with `--pane`). Each close's record says `reporter: rung`, `waiting` or `none`.

Every driver first honours a **launch hold**: while `~/.claude/load-hold` exists, `flowkit-spawn`
waits before anything else, checking every 30 seconds, and launches once the file is gone. Any
guard of your own can write it (a memory watchdog, say): two lines, an ISO time (`2026-11-13T16:30:00+01:00`)
then the reason. The launch says once, on stderr and as `> held <name> · <time> · <reason>` in the
story file, that it is held and why, and `launch hold lifted after <n> min` on stderr when it goes.
A flag whose time is more than 2 hours old is stale: it is ignored, with a line saying so (a guard
that holds longer rewrites the time). `FLOWKIT_IGNORE_HOLD=1` skips the wait; `--dry-run` only
says the launch would wait. A close or `/handoff:spawn` that finds the file runs the launch as a
background task, since the wait can outlast the Bash tool's timeout.

Outside tmux nothing launches: the close records the prompt as pending, behind a FOR ME step that
asks for a place to launch in (since 0.49.0; "A to-do that holds a start", below). After a launch the closing session leaves the repo alone.

Whichever copy of `flowkit-spawn` is called, the installed release answers: a session keeps the
plugin directory it started with, and an older cache directory can sit before the newest on the
PATH, so a copy older than the one `installed_plugins.json` names hands over to that one
(`--dry-run` says which copy answered). A close in a session started before a release spawns
with the newest release anyway; only the skill text waits for a restart.

New in 0.10.2: a pane `flowkit-spawn` creates no longer starts with the caller's plugin
directories on its PATH. tmux gives a pane a script creates the script's PATH, so a session
spawned by a session kept that one's `bin/` directories ahead of its own, release after release,
and the other commands of an older release answered there (`command -v flowkit-capacity` naming
an old version is the sign). A pane created before 0.10.2 keeps that PATH until it is closed.

New in 0.19.0: launches that meet no longer collide. A story takes one launch at a time, so two at
once start one reporter and never share a pane: the second waits for its turn, 60 seconds at most,
and is then queued (exit 11). A pane another launch has taken is busy (exit 5), a session another
launch is starting runs already (exit 4), and a story's new tab goes after the last one, so two
stories that open tabs at once both get one. The reporter and the session start side by side. Every
`SPAWNED` and `REPORTER` line says `listed=0|1`, before `parked=` where there is one, and in tmux a
typed line that never ran is no longer reported as `SPAWNED`: it is taken back and the launch
queued (a one-off exits 1).

The background driver (`driver=background`) starts the session with `claude --bg`, Claude's own
background sessions, so no tmux is needed (and one account only, see "Two logins on one config
folder"):

- the session shows in `claude agents`, in the board and on your phone (Remote Control);
  `claude attach <name>` opens it in a terminal;
- the same refusals as tmux (a running namesake, uncommitted changes), plus one of its own: a
  folder you never opened in Claude refuses to start until you run `claude` there once and
  accept the trust prompt;
- one launch into a story at a time, as in tmux, so two launches at once start one reporter. An
  id that `claude --bg` printed is a launch: `SPAWNED … listed=0` when `claude agents` did not
  list it within 15 seconds;
- with `reporter=on` the story's first launch also starts `<story>-report` in the background.
  Each close rings it: `handoff.py record` wakes it with `closed <session>` as its prompt
  (stopping it first when it sits idle, since a running background session cannot be typed into);
- a background session idle at its prompt for some hours (8 h on Claude Code 2.1.301; the
  number changes between versions) is stopped by Claude, its conversation kept: the next ring wakes a stopped reporter, and `claude attach` reopens any;
- `claude --bg` does not pass on your shell's environment; the next session gets
  `XDG_CONFIG_HOME` from the one that started it, so both read the same settings.

An outside driver (`driver=<name>`, new in 0.16.0 and experimental) starts the session through an
executable of your own, `flowkit-driver-<name>`, for another multiplexer or terminal than tmux:

- the executable answers three requests (open a place for a story's session, list its places, type
  into one) and up to four more (show a place's screen, label it, close it, turn your terminal to
  it); [`docs/drivers.md`](../../docs/drivers.md) has them, and what flowkit does without each
  optional one;
- everything above that is flowkit's and the same as with tmux: the refusals, the reporter, one
  launch into a story at a time, the wait until `claude agents` lists the session, one more try
  when claude exits at start-up (a place is opened once more; exit 10 at the second exit), the
  story file, the gate. The launch's line is `SPAWNED driver=<name> id=<the place, in the driver's
  words> …`; a place the driver still lists after the wait is a launch, `listed=0` in the line
  when Claude Code lists no session for it yet;
- the sessions in the driver's places are then the ones a close rings, the tick labels, continues
  after an API error or a usage limit and, with `autoclose=on`, closes; the tmux kit is not used;
- `flowkit-driver test <name>` tries a driver with a harmless program in place of claude and says,
  request by request, what passed, what failed and what the driver leaves out;
- `flowkit-driver-screen` ships as the reference: `driver=screen` runs each session in a GNU screen
  session of its own (`screen -ls` lists them, `screen -r <id>` opens one). The screen macOS ships
  cannot show flowkit a window's text faithfully, so that driver leaves the screen out: a launch's
  line says `rc=pending` and a line is typed without a look at the prompt box;
- a name with no executable ends a launch with exit 7 and the file it looked for. `/handoff:setup`
  offers the two built-in drivers; write this line into the file yourself.

The settings are plain `key=value` lines in `~/.config/flowkit/handoff.conf`, outside the plugin
so an update or an uninstall keeps them, and readable by the scripts that run outside Claude. The
file is UTF-8: `handoff.py conf` writes it so and reads it so, whatever the locale:

| Key | Default | Means |
|---|---|---|
| `driver` | `tmux` | How the next session starts: `tmux` (a tab per story), `background` (`claude --bg`), or the name of an outside driver, an executable `flowkit-driver-<name>` (`screen` ships with the plugin; [`docs/drivers.md`](../../docs/drivers.md)). |
| `reporter` | `off` | `on` starts a `<story>-report` session whenever a story's launch finds none running (in the background with that driver): it collects the story's closes and writes one final report when the story is done, through `handoff.py record`, its FOR ME the steps still open, each copied whole from the section that wrote it (new in 0.39.0, "A Final report goes through `record` too"); the story's `Chain end:` line is the yardstick of its LEFT and of the report's first line. Each close rings it: `handoff.py record` types `closed <session>` into its pane, or wakes the background one with it. |
| `permission_mode` | empty | The `--permission-mode` of spawned sessions; empty keeps your default. A chain that runs while you are away needs a mode that does not stop to ask. |
| `remote_control` | `on` | `off` starts every session without Remote Control: none of it reaches the phone app or claude.ai (see "The phone app and pushing: `remote_control` and `git_push`"). New in 0.60.0. |
| `git_push` | `on` | `off` refuses `git push` in every session flowkit starts, and a chain ends with a committed branch (the same section). New in 0.60.0. |
| `autoclose` | `off` | `on` lets the tick close a finished story's tab on its own (see "The tmux kit"). `/handoff:setup` offers it. |
| `autoclose_reply` | empty | A Python regular expression for the last line of a session's last reply: with `autoclose=on`, a story's or the adhoc tab's session whose reply ends on a line it matches whole closes once idle (see "The tmux kit"). Empty closes nothing that way. New and not yet stable. |
| `autoclose_idle` | `30` | The minutes such a session must sit idle, and its terminal unused, before `autoclose_reply` closes it. New and not yet stable. |
| `autoretry` | `off` | `on` lets a session an API error stopped carry on by itself while you are away, and a coordinator at any time (see "API errors"). `/handoff:setup` offers it. |
| `limitresume` | `on` | `off` leaves a session that a usage limit stopped where it is; by default it is continued after the limit resets (see "Usage limits"). |
| `chrome` | empty | `on` never passes `--no-chrome` to a spawned session. Empty passes it only while Claude Code's Chrome question has never been answered on this machine (see "Start-up prompts"). |
| `remind` | `off` | `on` lets the tick push what waits on you while you are neither away nor at the computer (see "Reminders"). `/handoff:setup` offers it. |
| `notify` | empty | A shell command that gets a reminder's line on its stdin when no reporter could push it (see "Reminders"); empty falls back to a macOS notification. |
| `todo_check` | `off` | `on` lets the tick start the board's To Do Check by itself while you are at the computer and something changed: a turn of Sonnet a run (see "The To Do Check by itself"). New in 0.38.0, and not yet stable. |
| `ask_listener` | empty | The one program that may answer a session's questions outside the terminal, as a code requirement (see "A question outside the terminal"). Written by hand: `handoff.py conf` refuses it. |
| `permission_gate` | `off` | `on` denies a permission prompt that opens while you are away, writes it to the away log and stops a session at its third (see "The night gate"). New in 0.26.0 and not yet stable. `handoff.py conf` refuses `on` while sessions start in a permission mode that asks by default. `/handoff:setup` offers it. |
| `permission_gate_wait` | `3` | The seconds the night gate waits before it denies, so that a hook of your own decides first, 1 to 600 (the same section). New in 0.26.0 and not yet stable. |
| `chain_end` | `mr-ready` | What a story's chain ends with, proposed when its first prompt is drafted (see "Where a chain ends"): `branch`, `draft-mr`, `mr-ready` or `merge`. `/handoff:setup` offers it. |
| `report_to` | `off` | `on` writes `Report-to: <the launching session>` into the brief of a helper (`/handoff:spawn` with a prompt, or a close's review or investigation beside the chain), so its close sends the verdict back (see "A helper reports back"); a name sends every helper's verdict to that session. `/handoff:setup` offers it. |
| `restart_login` | `session` | The login `flowkit-session restart` resumes a session on: `session`, the config folder its process had; `folder`, the default one, for a `claude` of your own that picks the login by the folder it runs in (see "Restarting a session"). New in 0.58.0, and not yet stable. Written by hand. |
| `rung_cmd` | empty | A shell command that prints the rung `flowkit-launch` starts a session at (see "Starting a session by hand"). Yours to write: `handoff.py conf` refuses it. |
| `account_cmd` | empty | A shell command that prints the login a session in a folder gets, for `rung_cmd` (the same section). Yours to write as well. |
| `tmux_cmd` | empty | A shell command that brings your tmux up when no server runs, your restore: what `flowkit-start tmux` runs. Only a restore needs it: without the line, and with `--fresh`, flowkit starts an empty server itself (new in 0.59.0, see "Starting from a program"). With the line, and no `restore_cmd`, flowkit's own way back after a restart is off too ("After a restart"). Yours to write as well. |
| `away_cmd` | empty | A shell command of your own that `away` runs when it sets the away flag, whichever way it is called (see "The flag files and `flowkit-away`: the seam"). Yours to write as well. New in 0.30.0. |
| `back_cmd` | empty | A shell command of your own that `back` runs every time, right after it cleared the flags (the same section). Yours to write as well. New in 0.30.0. |
| `coord_compact` | empty | A percent: the share of the context window at which a coordinator started with `flowkit-launch coord` compacts itself. Empty leaves it to Claude Code. |
| `coord_orders` | `~/.config/flowkit/coordinator.md`, else flowkit's own | A file added to the end of the system prompt of a coordinator started with `flowkit-launch coord`. Without the line and without that file, flowkit's short orders (new in 0.60.0). |

Six of the keys are run as a command: `notify` by the tick, `rung_cmd` and `account_cmd` by
`flowkit-launch` when you type it, `tmux_cmd` by `flowkit-start tmux`, `away_cmd` and `back_cmd` by
`away` and `back`. A session cannot set the last five: `handoff.py conf`, which the
skills write this file with, refuses those keys and any value with a line break in it, so those five
lines get into the file by your own edit only. `/handoff:setup` lists all six as they are set
(`handoff.py conf --commands`). A session that may write any file can still write this one: that
list, and the first line of every launch, are where a line you did not write shows.

The model and effort of the next session come from its prompt (see "Your own ladder"), passed as
they are.

### A copy of the project for each task: `--copy`

New in 0.60.0. `flowkit-spawn --copy` (`copy` for `/handoff:spawn`, `--copy` for `flowkit-start session`)
starts a story's task in a git worktree of its own, so the folder you have open is never touched and what
is unsaved in it stops nothing:

- **Where.** Beside the project, named after both, `shop-fix-login` beside `shop`, on the branch
  `flowkit/fix-login`, from the commit the project is at. Not inside it, where Claude Code keeps its own
  worktrees (`.claude/worktrees`): the project's test runner and dev server would read it there too. A folder
  inside a repository gets a copy of the repository and starts in the same folder of that. A worktree of a
  project you trust brings no trust question.
- **What is not in it.** Changes nobody committed, and what git ignores (installed packages, `.env`). The
  session is told so at the end of its system prompt, with the names of the unsaved files, and that a path in
  its prompt means the same path in the copy. Its file tools are kept out of your folder by a rule it is
  started with (`Edit(//<project>/**)`, which holds for a `sed -i` too): a guard against a slip, no lock.
- **More work on the task** goes on in the same copy, whoever starts it: a close's next session, a launch with
  `--copy` from the project. Once its work is in the project it is brought up to the project's commit first.
  What a session that died left uncommitted there stops no launch; the next one is told of it.
- **What comes of it.** The close's DONE names the branch, the folder and the command that takes the work into
  your own folder, `git merge flowkit/fix-login`. The story file has `> copy <session> · <time> · <folder> ·
  <branch>`.
- **What takes it away.** The next start with a copy in that project, with the branch: once the task is
  finished (`Next: none`), its work is in the commit your folder is on, nothing in the copy is uncommitted, no
  session is in it and nobody started there within the hour. What git ignores in the copy (installed packages,
  a build's output, a local database) goes with it. Else you do: `git worktree remove <folder>`, `git
  branch -D <branch>`. A launch that is refused takes back the copy it made.
- **Without the option** a launch into a story's own copy is one, and so is a story that a coordinator starts
  while you have no orders of your own for one (flowkit's tell it that each task has a copy), unless the story
  was launched before and has no copy: that one goes on in the folder itself. `--in-place` says no. A one-off
  has none: it looks at your folder as it is.
- **None can be made** outside a git repository, before its first commit, or where git refuses: exit 1, `no
  copy for the task: <why>`, and nothing is started.

### The phone app and pushing: `remote_control` and `git_push`

New in 0.60.0. Two lines of `handoff.conf` take something away from the sessions flowkit starts.
Without a line, or with `on`, everything is as it was. Every other word switches off, so that a slip
leaves nothing on that you meant to be off.

```text
remote_control=off
git_push=off
```

Both are read whenever flowkit starts a session: the next one of a chain and its reporter, one that
waited in the queue, one a watch starts, one you restart, one you type with `flowkit-launch`. A
session that runs keeps what it was started with. A session you start or resume with `claude`
yourself is not flowkit's and gets neither. `flowkit-spawn --dry-run` says what is off (`off:`): look
there once after writing a line by hand, since a misspelt key is no line at all.

**`remote_control=off`.** While Remote Control is connected, Claude Code keeps the conversation on
Anthropic's servers, so that the phone app and claude.ai can show it
([its page](https://code.claude.com/docs/en/remote-control)). With the line no session is started
with it, and none connects by itself where your own settings or a default of Claude Code's would; an
organisation's managed settings still can. To follow one session from the phone after all, type
`/remote-control` in it. The computer is no longer kept awake between turns for the phone's sake (see
"Keeping the computer awake").

**`git_push=off`.** A finished task stays on this computer, committed on its branch, until you push
it: a chain's end is `branch`, whatever `chain_end` says. A session that tries is refused, by Claude
Code before anything runs (`Permission to use Bash with command git push … has been denied`) or,
where the push stands in a script, an alias or `git -C <folder> push`, by git itself:

```text
git: 'remote-git-push-is-off-in-handoff.conf' is not a git command. See 'git --help'.
```

A remote with a push address of its own answers `the receiving end does not support --signed push`
instead. Commits, fetches, pulls, clones and `git stash push` work as always. It is a guard against
a push you did not ask for, not a lock:

- what changes your code host without `git push` is not stopped: `gh pr merge`, `gh api`, a
  connector, `git lfs push`. Nor is a script that clears git's own variables; and git before 2.31
  does not know them, so there only Claude Code's refusal counts;
- your own `! git push` typed into such a session is refused as well: push from a terminal;
- `git remote -v` shows the changed push address, a test that pushes to a repository on this
  computer fails, and so does `git push . <branch>:<branch>`. Git settings of your own in
  `GIT_CONFIG_COUNT` do not reach the session.

**Switching on again** is yours alone: in the file, in a terminal with `handoff.py conf git_push on`,
which a session is refused, or in the app that wrote the line. It counts from the next start on.
`flowkit-session restart <session>` gives a running session pushing back; Remote Control you switch on
there with `/remote-control`. Beside a settings file of your own (`flowkit-launch impl . --settings <file>`)
neither line can be kept, so that start is refused: write its keys as JSON on the line instead.

## The tmux kit

`/handoff:setup-tmux` copies a small tmux setup to `~/.config/flowkit/tmux.conf` (and
`flowkit-away`, `flowkit-usage`, `flowkit-session`, `flowkit-launch`, `flowkit-start` and `flowkit-ask`, see "Being away", "Sessions from outside", "Starting a session by hand", "Starting from a program" and "A question outside the terminal"; and `flowkit-board`, which runs the `board` plugin's command where that plugin is installed) and adds one line to your tmux.conf: `source-file
~/.config/flowkit/tmux.conf`. It keeps tmux's Ctrl-b prefix
and adds: mouse on, tabs and panes counted from 1, **⚑ n need you** in the status bar with ⚑n on
each tab that has sessions waiting on you, a one-word state after each story or adhoc tab's
name (`3:my-story · running`), `prefix a` to list every Claude session and jump to one, and `prefix H` for the one-page cheat sheet (`tmux/cheatsheet.md`). The conf calls the
helpers in `~/.local/bin/` (`flowkit-tick` for the status bar, `flowkit-tmux` for the keys), copies kept at the plugin's version by a session-start
hook, because the plugin's own directory moves with every version; the hook does nothing until
you install the kit or the timer. Since 0.8.1 the copy only goes forward (a session on an older plugin leaves a newer kit alone; `~/.config/flowkit/kit-version` names the version it came from) and finds the plugin's scripts through the newest handoff in `installed_plugins.json`; `~/.local/scripts/capacity.py` does the same for a 0.8.0 tick, whose drain looked there. The status bar prints the line the tick kept (see "The tick"), since tmux reruns a `#()` job at
every redraw that falls in a new second, not every 15 seconds. Put your own changes below the `source-file` line: a setting there wins.
Sessions started in the background have no pane and are not counted; `prefix a` lists them.

New in 0.19.0: the tmux driver and the kit work with tmux 3.5a, the one Debian 13 ships. It prints a
control character in command output escaped, so the separator between the fields flowkit asks tmux
for was read as part of them: no pane was listed and no label was written. The separator is
printable now.

The tab's word is its most urgent session's state, in this order: **needs you** (a question or a
permission, or a pane left at a start-up prompt, see "Start-up prompts"), **error** (the last turn
failed on an API error), **limit** (it stopped on a usage
limit and waits for the reset, see "Usage limits"), **stalled** (idle 15 minutes or
more, transcript and forks untouched, no close recorded), **running**, **watching** (closed, but a
watch or background task still runs; also a story with an open `flowkit-watch` and nothing more
urgent in its tab, see "Watches"), **done** (closed and idle). A close counts once the story
file has its `Session:` line. Your own windows, without a story or adhoc mark, get no word.

New in 0.5.0, off until you turn it on: with `autoclose=on` in `handoff.conf`, the same tick
closes a story's tab once the story is finished, so finished tabs no longer pile up. A story is
finished when its reporter's final report is in, or, with no reporter left, when every session a
close launched has recorded its own close (a session started after the final report needs its
own close either way); while the closes are still missing, the tick types
`report now` into an idle reporter (at most every 5 minutes) so it writes that report, though never
while a watch of the story is open: its own section rings the reporter when the pipeline ends. The whole
story goes at once, every pane in every one of its tabs, the reporter last, and only when nothing
in it is busy, waiting on you, watching or in error, no session's devices wait for your test or are tested on
(new in 0.52.0), no pane runs anything but Claude or a bare
shell, the story file has sat 5 minutes and every session's transcript and forks have been still
for 5 minutes. A tab whose sessions all exited closes too, but a tab `flowkit-spawn` opened, or
a pane it typed a launch into, less than 2 minutes ago is left alone, and the tick looks again
right before it kills (it lists the panes once and decides a `claude agents` later). `tmux
set-option -w @flowkit_hold 1` in a tab keeps its story open; the adhoc tab and your own windows
are never closed, except a one-pane window of your own that you hand `flowkit-spawn --pane`: that
becomes the story's next tab and goes with the story. A reporter started in a window of your own
(a tab with other panes in it, handed over with `--pane`) stays with that window.

With `autoclose=on` the tick also closes a finished slice's pane before the story ends, so a long
chain's tab does not fill with idle sessions: once the slice's close is recorded in the story file
and a session its `Next: started` or `Next: queued` line names is running (in a pane or in the
background), or a watch its `Next: watching` line names is open; a session that closed more than
once is read at its last close. Never
the reporter, a coordinator (a name on a `~/.claude/coordination/*.md` board's `Coordinator:` line,
or one with `coord` at the start or after a `-`), a session in the adhoc tab or a window with no
story mark, a held tab, or a session that is busy, waits on you, is in error or whose transcript
moved in the last 5 minutes. `flowkit-tmux closable` is a dry run: it prints the panes the tick
would close and closes nothing.

New and not yet stable: with `autoclose_reply=` set too, a story's session or a one-off of the
adhoc tab also goes by its last reply. That is the last text of a reply that ended its turn, from
the process now running, with no prompt, interrupt or API error after it (a compaction's summary is
none of them), and its last line must match the pattern whole: `^\**Close:\** safe\.?$` matches
`Close: safe` and `**Close:** safe`, never `Close: safe once you've uploaded`. The session must also
have sat idle `autoclose_idle` minutes (30 by default), its transcript and forks untouched, and the
background work it started must all have ended: a Monitor, a Bash run in the background or moved
there at its timeout, an async agent, a skill forked into the background, an agent a message took up
again, a workflow, a cron job, a wakeup. Never the reporter, a coordinator, a held tab, a pane a
launch was just typed into, a session that waits on you or stopped on an error or a usage limit, new in
0.52.0 one whose devices wait for your test or that you test with, the
pane an attached tmux client shows when that client was used within `autoclose_idle`, a window of
your own, a session whose transcript is not found, or anything while `~/.claude/awake` exists (a
closed session cannot be taken up again from the phone); under an outside driver, nothing. Each such
close writes one line to `~/.claude/flowkit/autoclosed.log`: when, the session's name and id,
why, and `cd <folder> && claude --resume <id>` to take it up again, with `· its folder is gone`
when that folder is no longer there. A story's session also gets `> autoclosed <name> · <time> ·
<reason>` in the story file. `flowkit-tmux closable --why` lists every idle Claude pane with the
first condition that keeps it open on each way the tick closes: `pane:` (its slice), `story:`
(its story's tabs) and `reply:` (its last reply).

## The tick

Some of the plugin's work happens while nobody types, in a pass every 15 seconds that

- drains the capacity queue, stops a resource left free and keeps the clock of what is staged for your test ("Capacity");
- moves on the hold that gets this machine ready for a restart ("Before a restart"), and brings the
  sessions back after it ("After a restart");
- looks every ten minutes whether this machine needs a restart ("Why one is needed" under "Before a restart");
- starts again a watch poller or a usage-limit waiter whose process went ("Watches", "Usage
  limits");
- brings Remote Control back after the account of a login changed ("Two logins on one config
  folder");
- sends the reminders, with `remind=on` ("Reminders");
- starts the board's To Do Check by itself, with `todo_check=on` ("The To Do Check by itself");
- in tmux, marks the panes and tabs and, with `autoclose=on`, closes what is finished ("The tmux
  kit").

That pass is `flowkit-tick`, and each job in it runs on its own: one that fails, or whose program
is not installed, stops no other. Two things can run it:

- **A timer, on macOS**, new in 0.14.0. `/handoff:setup` offers it: a LaunchAgent,
  `~/Library/LaunchAgents/flowkit.tick.plist`, that runs `~/.local/bin/flowkit-tick --timer` every
  15 seconds from login on, with tmux attached, detached or not installed at all, so a chain on
  the `background` driver gets its queue drained and its reminders too. launchd starts a job with
  almost no environment, so the setup writes yours into the file: the `PATH` it ran with (your
  `claude`, `tmux` and code host's command are found through it) and `CLAUDE_CONFIG_DIR`,
  `XDG_CONFIG_HOME` and `LANG` where your shell sets them. The timer ticks the one config folder
  the setup ran in; run the setup again after you change any of those and it shows the difference.
  New in 0.57.0: the job's `ProcessType` is `Interactive`, the class of an app. What the tick starts keeps
  the class of its job: with `Standard`, which the setup wrote since 0.20.1, a tmux server that comes up
  from it after a restart, and every session and build in it, would run below the rest of the Mac
  (priority 20, not 31) until the next restart; with `Background`, before that, a minute pass that had the
  capacity lock kept every launch waiting for minutes. Run the setup again once: it shows the changed
  line and loads the job anew. Until then no session comes back by itself after a restart ("After a restart").
  Two limits of a job launchd starts. It has none of your shell's other variables: a token your
  code host's command reads from the environment has to be in that command's own config. And it
  is not your terminal: macOS may ask once, for `python3`, before the tick's work reads a
  repository under Desktop, Documents or Downloads.
- **The tmux status bar, anywhere.** Where no timed pass ran in the last minute (Linux, or macOS
  without the timer), the kit's status-bar job runs the pass itself, at most every 10 seconds, as
  it did before 0.14.0. It stops while no tmux client is attached.

With a timer the status bar only prints the line the last pass kept. `flowkit-tick status` says
who keeps the tick, when its last pass ran and what failed in it, and exits 1 when none ran in the
last minute.

The tick's lock and what it keeps are `~/.claude/flowkit/tick.lock` and `tick.json`, and the hooks
keep each session's state (the context steps it was told, when you last typed to it) in
`~/.claude/flowkit/context/<session id>.json`, dropped 30 days after its last prompt; `board` reads
from it when you last typed (`own`, seconds, 0 for never; new in 0.55.0), for a step that session drops.
`own` is `typed`, the question gate's, but for a line another session typed there with `flowkit-session
hand` or `type`, and a question its `key` or `pick` answered: such a call leaves a note under
`~/.claude/flowkit/relays/` before it types (a digest of the line's end, never its words; used up by the
prompt it announces, void after ten minutes). Before
0.14.0 all of these were in the temp folder, which a timer and a terminal do not always share.
What an older version left there is ignored, except that a session started before the update is
still read from there until it is resumed. A tmux.conf the kit wrote before 0.14.0 runs
`flowkit-tmux waiting` in its status bar, which hands over to `flowkit-tick bar`: its line and its
tick go on, and it needs no change.

New in 0.15.0: what flowkit knows of a session is in one file, `~/.claude/flowkit/sessions.json`,
whatever the session runs in. A session registers itself there at its start (the SessionStart
hook, at a resume too): the tmux pane it runs in and the story that pane's tab was opened for. The
tick adds when it last rang a story's reporter and, by pane, when it first saw a start-up prompt.
The tab words, `autoclose` and the story a session's lines are filed under are read from that
file, not from tmux. What tmux still holds is what it shows (the word and the count on a tab, the
state in a pane's border), your own switch (`@flowkit_hold`), and what `flowkit-spawn` marks as it
launches: the tab's story, read once by the session as it registers and for a pane with no
session in it, and the stamp of a launch just typed. A session that started before 0.15.0
registered nothing: it is read from its tab as before until it starts again, and what an older
tick kept in a pane is still honoured; both stop with the first minor release after 2026-12-11
(0.16.0 and 0.17.0 came within a day of this one and still read them: the promise is a date now,
not a version). The file is flowkit's own: read it if you like, write it through nothing but a
session's start.

New in 0.57.0: an entry has `config`, the session's `CLAUDE_CONFIG_DIR` as it spells it, `null` when
it has none: which login the session runs on ("Two logins on one config folder"), for `restart-check`.
Only the session's own start writes it: a background session, which its launcher registers, has none.

New in 0.15.1: a launch writes that file too. Before `flowkit-spawn` types a launch into a pane it
writes, under the pane, the story the pane was opened for and when the launch was typed; the
session takes both over as it registers, so the tab words, `autoclose` and the two minutes a
starting pane is left alone no longer depend on what the tab is marked with. A launch whose
session never comes up leaves its record, and the pane still counts as the story's; a pane used
again is the new launch's. A background session's story is written under its session id once
Claude Code lists it. The tab keeps its mark as its place in the layout (which tab is a story's
first, second, third: the launch finds a free slot through it), and a pane keeps the stamp a tick
of 0.15.0 reads. A tab opened by 0.15.0 or older has no record in the file: it is read from its
mark as before, until the first minor release after 2026-12-11. `flowkit-spawn` itself reaches tmux and `claude --bg` only through
`scripts/backend.py` now; its options, its lines and its exit codes are what they were. A queued
launch and a watch keep where to launch as one word of the launch driver's own (`--target`,
`<server>/<session>` for tmux) in place of `--tmux-socket` and `--tmux-session`; both options
stay, and a launch queued or a watch added by 0.15.0 still starts with them. New in 0.22.0:
the session in that word is asked for by its exact name, and a launch with no `--target` goes to
its workspace's (see [Workspaces](#workspaces)).

`~/.local/bin/flowkit-tick` is a copy with no version in its path, like `flowkit-tmux`,
`flowkit-away`, `flowkit-usage`, `flowkit-session`, `flowkit-launch`, `flowkit-start`, `flowkit-ask` and `flowkit-board` beside it: moved forward at every session start once the timer
or the kit is installed, and finding the plugin's scripts through the newest handoff in
`installed_plugins.json` (`flowkit-board` finds the newest `board` the same way).

**Taking it away.** `/handoff:setup remove` (`handoff.py setup remove`; `--dry-run` shows it
first) unloads and deletes the timer and deletes the commands in `~/.local/bin`, the kit's
files in `~/.config/flowkit/` and the `source-file` line in your tmux.conf (a backup beside it); new
in 0.61.0, also `~/.claude/flowkit/lines.json` ("After a restart").
Your settings stay: `handoff.conf`, `capacity.conf`, a ladder, the status line. Do it before you
uninstall the plugin: a timer left behind runs a tick that finds no plugin. Set up by an app's Set
Up button? Its settings and plugins stay too: the last line of `/handoff:setup remove` names the
command that takes them out, typed once for each config folder ("Set up by a program"). The timer alone, by
hand: `launchctl bootout gui/$(id -u)/flowkit.tick; rm ~/Library/LaunchAgents/flowkit.tick.plist`.

## Being away

New in 0.10.0: the flag takes effect five minutes after it is set, with a last call to the
coordinators first; a session you typed to in the last five minutes may still ask; every session
hears who set and who cleared it.

New in 0.10.1: the nudge at the minute the flag takes effect comes from a process `away` starts,
so it runs without the tmux tick too, and it leaves a session you are answering until five minutes
after your last prompt to it; the ladder plugin's `max` gate and `autoretry` count the flag from
the moment it is set; a coordinator's wake of a stopped worker no longer counts as you typing (nor,
since 0.45.0, does a line another session sends with `flowkit-session tell`);
`away --by` takes a session's title, spaces and all.

`/handoff:away` runs `handoff.py away --by <this session>`, the one command that sets the flag.
It writes `~/.claude/away`:

```text
2026-11-19 23:15
by: demo-coord
set: 2026-11-19 23:10
```

The first line is the stamp the flag takes effect, five minutes after it was set; the flag counts
for 12 hours from then, and every unattended close re-stamps it with `handoff.py restamp` while it
exists (the file's time moves, the text stays), so a chain that runs longer than that stays
unattended until `/handoff:back`. A flag written raw, its stamp alone on one line, still works: it
is in effect from its stamp, set by `unknown`. Running `away` while a flag is set leaves it as it
is. `handoff.py away-status` prints `away: since <stamp>` (in effect, followed by `(no last call
<name>: <why>; …)` when a coordinator never got the last call), `away: from <stamp> (set by
<name> at <time>)` (not yet) or `away: off`. Whatever asks whether you can still be asked means in
effect: the question gate, the closes' "unattended", the coordinators' "ask nothing" and the
reminders' silence. What only needs to know that the night has begun counts the flag from the
moment it is written, the five minutes included: the keep-awake hook (the computer stays up for
the nudge at the effective time), the ladder plugin's `max` gate and `autoretry`, since
`/handoff:close overnight spawn` launches within those minutes and an API error can end a turn in
them.

- **A last call first.** `away` types one line into every idle coordinator at once (`last call:
  the user goes away at 23:15. Ask now anything you need from them; …`), so a coordinator that
  still needs a decision asks it while you are there. A coordinator is a name on a
  `~/.claude/coordination/*.md` board's `Coordinator:` line, or one with `coord` at the start or
  after a `-`. One that only keeps a watch counts as idle (new in 0.37.0; "A session that only
  keeps a watch"). The line is typed as the doorbells type, only into an idle session in a tmux pane
  whose prompt box is free (no draft, no dialog, not in copy mode); never into a reporter, the
  session that set the flag, or a session that is busy or waits. One line per coordinator comes
  back: `last call <name>`, or `no last call <name>: <why>`. A draft is what you typed or pasted:
  the dim text Claude Code draws in an empty box (its prompt suggestion, a new session's `Try …`)
  is none, here and wherever flowkit types into a pane (new in 0.10.2). A coordinator that got none
  is tried again once it is idle (new in 0.30.0), by the process `away` starts, every ten seconds
  or so until the flag takes effect, and then no more; from then on `away-status` (and the `away:` line of
  `handoff.py state`) names each coordinator that never got it, with the last reason, as
  `(no last call <name>: <why>; …)`.
- **Then no session asks you anything.** A PreToolUse hook on AskUserQuestion (`hooks/hooks.json`)
  denies the question while the flag is in effect, with a reason the session acts on: take the
  recommended option, mark it "(auto)" in its decision log and its close, carry on, never end a
  turn on a question. The harness enforces it in every session that loads the plugin, hand-started
  or spawned, in a pane or in the background, so nothing depends on a session remembering to read
  the flag. One exception keeps a conversation going: a session you typed a prompt to, or whose
  question you answered, in the last five minutes may still ask, at the computer or from the
  phone. Typed by you means not a task's notification, another session's message, a `/command`'s
  or a `!` line's wrapper, a line flowkit types (the doorbells, the limit and error continues, the
  away nudge, the last call, a `/remote-control`, a coordinator's `wake: ` of a stopped worker, new
  in 0.52.0 any that starts `flowkit: `),
  nor the session's first prompt, which is its launch brief. The context hook keeps that stamp per
  session (UserPromptSubmit, and PostToolUse on AskUserQuestion).
- **Every session hears of it.** At its next prompt or batch of tool calls, each session gets one
  line when the flag is set (who set it, when, and when it takes effect) and one when it is
  cleared (by whom and when, or that it expired or was removed by hand).
- **A session already sitting on a question is nudged** once the flag takes effect: `away` starts
  a process of its own (`handoff.py away-nudge --wait`) that waits for that minute and then runs
  `bin/flowkit-away nudge`, once per flag. It reads `claude agents --json`; each session with
  `status: waiting` on `input needed` gets the away line: in a tmux pane, Escape ends the
  question's turn and the line is typed as its next prompt (as the reporter doorbell types); a
  background session is stopped and resumed with the line as its prompt. One session is left
  alone: the one you typed to, or whose question you answered, in the last five minutes, since
  you may be answering it right now; the process comes back once a minute and nudges it when
  those five minutes are over. The nudge needs no tmux: with `driver=background`, without the kit
  or with no client attached it runs the same, and a background session parked on a question is
  resumed with the line; only a question in a plain terminal outside tmux cannot be reached, and
  waits for you. A flag written raw starts no such process: a shell function that writes one
  calls `flowkit-away nudge` itself. `flowkit-away nudge` sorts the sessions as `nudged`,
  `permission` (a permission prompt that is already open is left to you, since nothing here
  approves on your behalf: answer it from the phone; "The night gate" below denies one that opens
  after the flag took effect, when you turn it on), `unreachable` (a question in a plain terminal
  outside tmux),
  `skipped` (a `<story>-report`, which never asks). Idle and busy sessions are left alone, since
  the hook catches their next question; a session that ended its turn on a question in prose
  stays as it is.

`/handoff:back` runs `handoff.py back --by <this session>`: the away flag and the awake flag go,
every session hears who cleared the away flag, and the sessions waiting on you are listed, after
the permission prompts the night gate denied meanwhile (see "The night gate").

### Out but reachable: awake

New in 0.12.0. `/handoff:awake` runs `handoff.py awake --by <this session>` and writes
`~/.claude/awake` (the time, then `by: <name>`). It is for going out with the phone: sessions keep
asking you, over Remote Control, and a launch at effort `max` still asks, but the computer is
kept awake between turns as while away (see "Keeping the computer awake"), and with
`autoretry=on` a session an API error stopped carries on (see "API errors"). The flag counts for
12 hours from its write; setting it again starts them again; `/handoff:back` clears it. The two
flags are one or the other: `awake` clears an away flag (every session hears it), and `back`
clears both.

### Back at the keyboard: `idle_release`

New in 0.12.0, off by default. With `idle_release=on` in `handoff.conf`, a prompt you type at the
computer clears an away flag that has been in effect for 30 minutes or more, so a flag left behind
by a day out does not keep the sessions silent all evening. "At the computer" is read from the
keyboard and the mouse: one of them was used in the last two minutes (macOS's HID idle time), so
a prompt sent from the phone clears nothing, and neither does anything nobody typed (a task's
notice, another session's message, a line flowkit types, a session's launch brief). The first 30
minutes belong to the goodnight prompts. Every session hears `Away flag cleared by a prompt typed
at the computer`. The awake flag is left as it is. `handoff.py conf idle_release on` refuses where
no `ioreg` answers (anything but macOS); a key set by hand there does nothing.

### The night gate: `permission_gate`

New in 0.26.0 and not yet stable, off by default: the setting, the wait before a denial and the away log's
lines may change in a release, and these notes will say so.

A session in a permission mode that does not ask by default still meets a permission prompt now
and then, and overnight that prompt waits until morning with the whole chain behind it. With
`permission_gate=on` in `handoff.conf`, a permission prompt that opens while the away flag is in
effect is denied instead, and the session is told what to do. Nothing is ever approved.

- **What is denied.** A prompt of any tool but a question (a question is the question gate's,
  above), in a session you have not typed to in the last five minutes and whose permission mode is
  `auto`, `dontAsk` or `bypassPermissions`. In `default`, `acceptEdits` and `plan` nearly every
  step asks, so the gate leaves a session in one of those alone, and `handoff.py conf
  permission_gate on` refuses while sessions start in one: the mode it reads is `permission_mode=`
  of `handoff.conf`, else `permissions.defaultMode` of your settings, else the one Claude Code starts
  in by itself (`auto` since 2.1.283; new in 0.60.0, before it was read as `default`). A prompt that
  was already open when the flag took effect stays open: the last call's five minutes are for it.
- **What the session hears.** That you are away and nobody can approve the step, that it is in the
  away log, and to leave the step, carry on with what does not depend on it and name it in its
  close.
- **The third denial stops the session.** Denials are counted per session and per absence (one
  away flag). The second says that the next one stops the session; the third, and each one after
  it, ends the session's turn together with the denial, since a session that keeps running into
  prompts is not doing what you left it to do. Claude Code shows `Interrupted` and tells that
  session only that the step was rejected; it stays idle, as it is, for you to carry on with.
- **A hook of your own comes first.** Claude Code takes the first decision a PermissionRequest
  hook gives and tells no other hook that one was given. So the gate waits 3 seconds before it
  denies (`permission_gate_wait=<seconds>`, 1 to 600, when a hook of yours takes longer; never
  under a second, since the step reaches the transcript a moment after the hook starts), then
  looks at the session: one that no longer waits, or whose transcript has the step's result, had
  its prompt allowed or denied by your hook, or answered from the phone, and the gate says and
  writes nothing. Your list of what to approve stays your own hook, and a hook of yours that
  decides every prompt leaves the away log empty and nothing counted. A session whose state
  cannot be read is denied. Nothing Claude Code leaves behind tells a step that runs from one
  that waits, so a step your hook allowed can be listed and counted though it ran: one that still
  runs after the wait while its session waits on another prompt (calls made side by side), a
  subagent's step in such a session even once it has finished (the session's transcript never
  shows it), and one that still runs in a session whose state cannot be read. The late denial
  changes nothing for the step.
- **The away log.** Each denial is one line of `~/.claude/flowkit/away.jsonl` (under
  `$CLAUDE_CONFIG_DIR` when that is set), a file only you can read:

  ```json
  {"at": 1795138200.123, "kind": "permission", "away": "2026-11-19 23:15", "session_id": "0a1b2c3d-0000-4000-8000-00000000000d", "name": "demo-s2", "cwd": "/Users/me/repo", "tool_name": "Bash", "what": "git push origin main", "count": 3, "stopped": true}
  ```

  `at` is seconds since 1970; `away` the stamp of the flag the denial belongs to; `name` the
  session's name, `null` where Claude Code's file of the session gives none; `what` the command,
  path or URL the prompt was about, as one line of 300 characters at most (the tool's whole input
  as JSON when it has none of those); `count` which denial of that session in that absence it is;
  `stopped` whether it also stopped the session. `handoff.py back` prints the denials since the
  last `back`, a line each (a character that is not printable as `?`), and once they are out adds
  a line of its own, `{"at": 1795158000.5, "kind": "back", "by": "demo-coord"}`, after which the
  list starts again; with nothing to list it adds no line, and prints `denied while away: nothing`
  while the gate is on. A reader passes over a `kind` it does not know.
- **Only `back` prints the list.** A flag that ends another way (`idle_release`,
  `/handoff:awake`, its 12 hours) ends without it: the denials stay in the log, and the next
  `back` lists them together with whatever was denied since.

### The flag files and `flowkit-away`: the seam

Two files are the whole interface, for a shell function, a launcher or a hook of your own:

| File | Written by | Means | Counts |
|---|---|---|---|
| `~/.claude/away` | `handoff.py away` (the stamp it takes effect, `by:`, `set:`) | you are away: no questions, "(auto)" | from its stamp, for 12 hours after the stamp or the file's last write, whichever is later |
| `~/.claude/awake` | `handoff.py awake` (the time, `by:`) | out but reachable: the computer stays up, questions are asked | for 12 hours from the file's last write |

Both sit under `$CLAUDE_CONFIG_DIR` when that is set. Reading them is always safe: a file that is
there and young enough is the flag. Writing them is better left to the commands, which also tell
the sessions: `/handoff:setup-tmux` copies `flowkit-away` to `~/.local/bin` beside `flowkit-tmux`,
kept at the plugin's version at every session start, so a shell function of your own calls

```text
flowkit-away away [--by <name>]     handoff.py away: the flag, the last call, the nudge at its minute
flowkit-away awake [--by <name>]    handoff.py awake
flowkit-away back [--by <name>]     handoff.py back: both flags cleared, who waits on you
flowkit-away nudge [--dry-run] [--only <name>]...
flowkit-away waiting
```

`--by` is the name the sessions hear (`shell` without it); the copy finds the newest installed
`handoff` by itself, so nothing of yours names a version or a path into the plugin cache. A flag
written raw still works (`date '+%Y-%m-%d %H:%M' > ~/.claude/away`: in effect at once, set by
`unknown`, no last call and no nudge; the same line into `~/.claude/awake` for the other), and
removing a file clears its flag. The flag is the record and the nudge a courtesy: a session the
nudge could not reach still reads the flag at its next question.

**A command of yours at away and at back** (new in 0.30.0). What your own setup adds beside the flag (a power
setting, a hold of your own) goes into two lines of `handoff.conf`, `away_cmd=<command>` and
`back_cmd=<command>`, so it runs whichever way the flag is set or cleared: `/handoff:away` and
`/handoff:back`, `flowkit-away` from a shell function, an app that calls it. `away` runs
`away_cmd` when it sets the flag, after the last call; `back` runs `back_cmd` every time, right
after it cleared the flags. Each runs through the shell from your home folder, for 30 seconds at
most, its output not shown, and leaves one line: `away_cmd: ran`, or `away_cmd: failed (<why>);
the away flag is set all the same` (`back_cmd`: `both flags are cleared all the same`). A command
that fails never stops the flag, and the exit code stays 0. A command that itself calls `away` or
`back` (a routine of your own that ends in `flowkit-away back`) starts no second one: it runs with
`FLOWKIT_OWN_COMMAND` set, under which neither key is run (`back_cmd: not run (called from
back_cmd)`). `away` on a flag already set runs no
`away_cmd`, and a flag that ends another way (`awake`, `idle_release`, its 12 hours, the file
removed) runs no `back_cmd`. Both lines are yours to write: `handoff.py conf` refuses them, as it
does `tmux_cmd`, and `handoff.py conf --commands` lists them as they are set.

`/handoff:away` (and so `/handoff:close overnight`) also prints how much of your plan is left, so
you see before you leave whether the night fits:

```text
Week 49% used, resets Tue 02:59 (in 15 h) · Fable 37% of its bucket, 19% of the week (cap 50%) · 5-hour 9%
```

New in 0.6.0, the same line from `handoff.py usage` (`--json` for the fields), or `flowkit-usage`,
which `/handoff:setup-tmux` copies to `~/.local/bin`. Claude Code answers it itself (a `get_usage`
request through `claude -p`, no model call, no transcript, about 5 s), kept 10 minutes per
account (`--json` names it, see "Two logins on one config folder"). A failed call says so and
falls back to the newest `~/.claude/usage-stats/week-*.json`, marked old: the status line of
`/handoff:setup` writes one per week and login since 0.13.0 (see "The status line"), and a week of
another login is passed over; a file that names no login, as a status line of your own may write,
still counts.

## API errors

New in 0.7.0. When an API error ends a turn, Claude Code fires `StopFailure` instead of `Stop`, and
the session sits there until something prompts it. A hook on it (`handoff.py api-error`) always:

- keeps the computer awake between turns, as `Stop` would have (see "Keeping the computer awake")
- writes `~/.claude/flowkit/retry/<session id>.json`, which labels the tab `error` (`limit` for a
  usage limit) until the session's next clean turn end deletes it
- logs `> retry <session> · <time> · <error> · <details>` in the story file, or in
  `~/.claude/flowkit/retries.log` outside a story

Off until you turn it on (`autoretry=on`, which `/handoff:setup` offers), and only while you are
away or awake (`/handoff:awake`: out but reachable), but for a coordinator, which it continues while
you are at the computer too (new in 0.44.0, and not yet stable: the role flowkit noted for the
session, else a name with `coord` at its start or after a `-`, or a coordination board's
`Coordinator:` line): a `server_error` or `overloaded` stop gets one detached waiter per session, which keeps
the computer awake while it waits 2, 5, 10, 20 and 30 minutes, then every 30, for up to 12 hours
from the first error. Then it types `Your last turn ended on an API error (<error>) at <time>. Carry
on from where you were.` into the session's pane, in one tmux call, but only when the session is
idle, its transcript has not moved, the pane is the one its live process runs in, and the pane is
neither in copy mode nor holding a draft. The continue is its own probe: another error starts the
next wait, the count kept. A background session is resumed with the line (`handoff.py wake --id`).
A stop on the output-token limit gets one continue asking for smaller pieces. A `rate_limit` stop
has a waiter of its own (see "Usage limits"); anything else (an invalid request) is only recorded.

New in 0.50.0, and not yet stable: a stop on the login (`authentication_failed`, "Login reached its
time limit") gets one try, since the saved login often works again by then: about two minutes after it
flowkit types the same line, under the same switch and for the same sessions as after a server error,
and never over a dialog or into a pane that shows no prompt box, where it looks again every 30 minutes.
That holds for every continue of this waiter now: before, the line after a server error was held
back by copy mode and a draft alone, and went into a pane with a dialog open. A session that
runs in no tmux pane is left to you at the waiter's first try: its record says `unreachable`, as a
usage limit's does, one line says `not continued: it does not run in a tmux pane; it waits for you`,
and the waiter ends, where it looked again every 30 minutes for twelve hours. A login
stop after that try (or after Continue Now, `flowkit-session continue`) gets none until a turn of the
session has ended cleanly: it waits for you. The record says for each API error whether flowkit
continues it as things are now (`resume`), which the board's `limit` gives as `waits`. A session whose turn
is over while a background shell of its own still runs (a Monitor: Claude Code's record of its
process says `shell`) is at rest for every continue flowkit types; before, it was looked at again
every 30 minutes and typed into only once that shell had ended. And the hint Claude Code puts in the
empty box after such a stop (`Once fixed, send a message`) is no draft, whether or not the cursor
stands on its first letter, for every line flowkit types.

## Usage limits

New in 0.10.0. A turn that ends on a usage limit (`You've hit your weekly limit · resets 2am`) fires
`StopFailure` with `rate_limit`, and the session sits at its prompt until someone types. Claude
Code's own wait (`autoContinueAtUsageLimit`) does not start in a session with Remote Control on,
and `flowkit-spawn` starts every session with `--remote-control` unless told `--no-rc`; it also
waits only for a reset less than 24 hours away, stops after three continues and skips background
sessions. So a chain that hits the limit at night would still be sitting there in the morning.

On by default, whether you are away or not: the hook starts one waiter per session, which

- learns when the limit resets from the first source that knows: the limit line in the session's
  transcript (it carries the reset the API named), else a fresh `flowkit-usage --live` reading (the
  latest reset among the capped buckets that bind the session: the week, the 5 hours and its
  model's own; never the 10-minute cache or old figures), else the message's words (`resets 2am
  (Europe/Berlin)`). When none of them names one, the stop is tried like an API error: after 2, 5
  and 10 minutes.
- writes one line where the retry line went: `> limit <session> · <time> · continues at <time>, once
  the limit has reset: the computer must be awake then`. It holds a `caffeinate` only from 30
  minutes before that time, not for the days a weekly limit can take; a reset the computer slept
  through is continued once it wakes.
- three minutes after the reset types `Your last turn stopped on the usage limit at <time>; it has
  reset. Carry on from where you were.` into the session's pane, in one tmux call, when the session
  is idle, the pane is the one its live process runs in and is not in copy mode, its prompt box is
  on screen and empty with no dialog below it (a menu's options, an `Enter to confirm` hint), and
  the session has not gone on since the limit line: a reply or a prompt after it means someone
  already took over, while the harness's own lines and a `/usage` do not count. When one of these
  is in the way it looks again every 30 minutes. A background session is resumed with the line.
- stays until the session's next clean turn end, so a continue that hits the limit again (another
  bucket, a reset that came late) is waited out the same way. After three continues with no clean
  turn end in between it stops and says so in the story file, as it does for a session that runs
  outside tmux, where nothing can be typed: `> limit <session> · <time> · not continued: …`. The
  tab keeps its `limit` word until you prompt the session.

The tick starts a waiter again when its process died, at most once a minute. A session
without Remote Control is left to Claude Code's own wait when your settings turn that on
(`autoContinueAtUsageLimit: true`) and the reset is less than 24 hours away.

Off with `autoContinueAtUsageLimit: false` in your `settings.json`, or with `limitresume=off` in
`handoff.conf` (`handoff.py conf limitresume off`); the stop is still recorded and the tab labelled.
New in 0.17.0: a hook of your own can take a stopped session over, and the waiter then stands
down and types nothing (`flowkit-session claim`, see "Sessions from outside").
New in 0.20.0: a waiter that meets the session's file half written (Claude Code writes it in place)
reads it again. It took that for a session that is gone and ended, so nothing was typed until the
tick started another.

The record (`~/.claude/flowkit/retry/<session id>.json`) keeps what the waiter knows: `reset`,
`due`, `continues`, a `state` (`waiting`, `continued`, `moved`, `native`, `unreachable`, new in
0.31.0 `gave-up` after three continues, or what is in the way: `not idle`, `copy mode`, `draft`,
`dialog`, `no prompt box`; none for a new stop until it is planned), the session's status
and bottom pane rows as it stopped and at rest, the login it stopped on (`config`, `account`;
next section), and while one holds the `claim` of a hook outside flowkit (`by`, `until`). New in
0.31.0: `continues_at`, the continue the waiter plans (`at`, its own `pid`, the `stop` it is for),
and `continued_at` after an API error's continue too.

## A command auto mode refused

New in 0.45.0, and not yet stable. In auto mode Claude Code's classifier can refuse a call. Most
often the session goes on another way; where it still needs the call it makes it its last, and when
the turn ends Claude Code asks you about it, over the prompt box (`Blocked by auto mode: <reason>`)
and on your phone, while `claude agents` calls the session idle. The hooks keep a record of such a
wait, which the board exports as the session's `refused`:

- `PermissionDenied` (`handoff.py refused`) notes each refusal as its turn's
  (`~/.claude/flowkit/refused/<session id>.pending.json`); a subagent's is left out. The hook
  returns no decision: the refusal stands, and nothing in flowkit retries or allows a call.
- `PostToolBatch` drops it once a later call of the turn has run. `Stop` makes a turn that ended on
  it the session's wait (`<session id>.json`, `since` the turn's end), in place of one an earlier
  turn ended on; a turn that ends otherwise leaves that wait as it is.
- The wait goes when you write to the session (at its terminal, on your phone, or through an app's
  `tell`; a task's notice, another session's `tell` and flowkit's own lines do not count), at the end
  of the turn that a `!` line of yours began (so you run the command yourself), once that very
  command has run (allowed elsewhere; a call auto mode gave no verdict on has not), where its own
  turn goes on after all (a `Stop` hook sent it on), on `flowkit-session leave`, when the session
  ends (`SessionEnd`), and at the next session's start for one that ended without that hook.

The record holds the session's `pid`, when the call was refused (`at`) and when the turn ended
(`since`), the tool, what the call said it was for (`purpose`), its command (a tool that takes none:
its input as JSON) cut at 8000 characters with `cut` saying so, and auto mode's `reason`, in a file
only you can read; nothing of it goes into a log or a story file (the `> told` line of Allow Once
ends before the command). Allow Once is `flowkit-session tell <session> 'Yes, run this exact command
once, as one whole string: "<command>"'`, the command whole: auto mode checks it again, and let it
through for such a line where it refused a bare "yes, run it" again (Claude Code 2.1.349). The line
is yours to send, from the app or your terminal: a session's `tell` opens with its sender, and `type`
and `hand`, which write none, refuse it from a session (exit 5). Leave It is `flowkit-session leave
<session>`: nothing is typed, and the ask in the session's pane stays.

New in 0.49.0, and not yet stable: a close never hands such a command to you as a step. A session that still
needs it makes the call once more as the last of its turn, before its close, so that Allow Once can
answer it, and closes once it ran; one whose work goes on without it gives the command to the next
session, in its prompt, and that session asks the same way. No ended session is resumed for it.

## Two logins on one config folder

New in 0.10.0. Claude Code keeps who is logged in in one file, `.claude.json`: inside
`CLAUDE_CONFIG_DIR`, or in your home folder (`~/.claude.json`) when the variable is unset. So a
session started with `CLAUDE_CONFIG_DIR=$HOME/.claude` and one started without it share `~/.claude`
whole (settings, hooks, plugins, transcripts, flowkit's own files) and differ only in the account
they run on. flowkit works on the folder, so it sees the sessions of both. Where the account
matters it reads that file as the session's own environment names it and compares the account
and organization ids in it; it has no label or variable of its own for a login.

New in 0.10.1: a session owed its Remote Control stays owed however much it writes before its turn
ends (0.10.0 forgot it past 2 MB of transcript), and what is owed is dropped once you bring the
link back yourself.

- `flowkit-usage` keeps its 10-minute answer per account and names the account in `--json`
  (`account`), so one login never answers for the other, nor for the account before a `/login`.
- A usage-limit record keeps the login its session stopped on: `config` (its `CLAUDE_CONFIG_DIR`,
  `null` when it had none) and `account`. Its waiter asks for usage as that login, also when the
  tick started it from the tmux server's environment or the timer's, and refuses a reading that names another
  account.
- **An account change counts as a reset.** A `/login` moves every session of that login to the
  new account. A waiter notices when the ids in its record's account file change and the session
  shows it too: its Remote Control link is gone, or its transcript says it dropped because the
  account changed. The record then starts over: no continue counted, and what it was left to is
  open again (you, after three continues; Claude Code's own wait, which ends at an account change
  without continuing; the tick starts a waiter for those when none lives). The story file gets
  `> limit <session> · <time> · the account it runs on changed: counted as a reset`. Only a live
  reading of the new account counts then, the limit line being the old one's: with no capped
  bucket for the session's model the waiter types `Your last turn stopped on the usage limit at
  <time>; the account it runs on has changed since. Carry on from where you were.` at once; with
  one capped it waits for that reset; with no reading it tries after 2 minutes. A stop within a
  minute of the change (a request already under way) is not counted and is looked at again once
  the minute is over.
- **Remote Control comes back.** At an account change Claude Code drops the link of every session
  on that login, says so in each transcript and reconnects none. The tick sees the change in the
  account files (`~/.claude/flowkit/logins.json` keeps what it last saw there) and `handoff.py
  reconnect` types `/remote-control` into each session that shows no link and whose transcript
  says it lost one that way: once per notice, and only while the session is idle and its prompt
  box is on screen, empty, with no dialog below it. A session at work or on a question gets it at
  its next clean turn end (the Stop hook) or at the tick's next pass; a limited one gets it just
  before its continue. The link has 20 seconds to show. When it does not, a dialog the command
  left open is closed with Esc and the story file gets one line: `> remote <session> · <time> ·
  Remote Control did not come back after the account changed; type /remote-control in the
  session`. A session whose link stands, one that never had Remote Control and one you
  disconnected yourself get nothing, and no session is restarted for it.

**Two accounts in two folders** are another matter (`CLAUDE_CONFIG_DIR=~/.claude-work claude`, the way
Claude Code documents it). New in 0.60.0: a session starts on the folder of the session that starts
it, and so does its reporter. Before, one started in tmux went to the folder the tmux server happened
to have, mostly the first account's, and its launch did not find it. flowkit has to be installed in
both folders, and each keeps its own stories, slots, queue and away flag. A launch from `~/.claude`
stays there too, also where the tmux server was started from the other folder.

Moving a session from one login to the other is not flowkit's: which of two logins on one folder a
session starts on, and whether a stopped one may carry on under the other, are yours to decide and to
script (a wrapper that sets `CLAUDE_CONFIG_DIR` by folder, say): a launch names only a folder other
than `~/.claude`, never that one. What such a script needs of flowkit is in
the next section: where the session runs, a line typed into its pane, and the waiter out of its
way. `driver=background` is single-account:
`claude --bg` has one daemon per config folder, which keeps the environment of whoever started
it first, so every background session runs on that caller's login until the daemon idles out.

## Sessions from outside: `flowkit-session`

New in 0.17.0, for a hook or a script of your own that has to reach a running session: the
commands flowkit's own lines go through, whichever driver the session runs under.

```text
flowkit-session locate <session> [--json]       where it runs, which story it was started for
flowkit-session read <session> [--rows <n>]     the rows its place shows now, as plain text
flowkit-session read <session> --box            one word: free, or what is in a typed line's way
flowkit-session type <session> <text> [--how free|line|over|escape|command]
                                                one line as its next prompt
flowkit-session tag <session> [--workspace <name>] [--role <word>]
                                                its workspace and role ("Workspaces")
flowkit-session key <session> <key>...          keys pressed where it runs
flowkit-session pick <session>                  the terminal turns to its place
flowkit-session last <session> [--json]         the last text it wrote
flowkit-session watch <session>                 its screen as frames, while it is read
flowkit-session read <session> --above <n>      the rows that scrolled off it
flowkit-session key <session> --hex <bytes>     one key by a terminal's bytes for it
flowkit-session turns <session> --after <ms> [--json] [--earlier]
                                                its turns since a time; --earlier: those of the
                                                sessions of its name before it too
                                                (last and turns: an ended session's id too, new in 0.54.0)
flowkit-session claim <session> --by <name> [--for <minutes>] [--wait <seconds>]
flowkit-session release <session> --by <name>
flowkit-session continue <session>              types its continue now, after a usage limit or an
                                                API error (new in 0.31.0)
flowkit-session leave <session>                 the command auto mode refused, on which it ended
                                                its turn, waits on you no more (new in 0.45.0)
flowkit-session stop <session>                  ends its turn with one Escape, only while it works and
                                                asks nothing (new in 0.32.0)
flowkit-session tell <session> <text> [--stop]  one line while it runs; --stop ends its turn first
                                                (new in 0.32.0); a session's line opens with
                                                `From session <name>, not the user.` (new in 0.44.0)
flowkit-session hand <session> <text>           hands it a piece of work, with its id, and records it
                                                (new in 0.32.0)
flowkit-session hand --into <story> [--handover <id>]
                                                a hand-over sent into a task already running (new in
                                                0.32.0)
flowkit-session hand <session> <text> --about <story>[#<step id>]
                                                a question about a task, or a step of it, kept for
                                                good beside its story file (new in 0.51.0)
flowkit-session about <hand-over id> <story>[#<step id>]...
                                                files a hand-over under tasks afterwards (new in
                                                0.51.0)
flowkit-session reply <hand-over id> -          one more reply to it, on stdin (new in 0.51.0)
flowkit-session restart <session> [--model <model>] [--effort <level>] [--within <minutes>] [--yes] [--dry-run] [--json]
                                                ends it after its turn and resumes it in its pane on that
                                                model, what that cuts said first ("Restarting a session";
                                                new in 0.58.0)
flowkit-session restart <session> --off         calls off a restart that still waits (new in 0.58.0)
```

`<session>` is a session id, a name as `claude agents` lists it, or a process id. `locate` prints
`key: value` lines (`session`, `name`, `pid`, `kind`, `status`, `cwd`, `backend`, `place`,
`place_pid`, `copy`, `story`, new in 0.22.0 `workspace` and `role`, and new in 0.23.0 `rc`), one
JSON object with `--json`. `type` types only into a free prompt box unless `--how` says otherwise, and prints the
place it typed into or why it did not (`copy mode`, `no prompt box`, `dialog`, `draft`, `waiting`,
`busy`); `read` and `type` take `--place <id>` in place of a session, for a pane with none in it.
Exit codes, the same for all: 0 done, 1 the driver's program did not answer, 2 called wrongly, 3
no such session (or more than one of the name), 4 it runs in no place flowkit reaches, 5 not
done, the reason printed; 8 and 9 are `restart`'s alone. `flowkit-session <command> --help` has each in full. On the `PATH` of a
session's Bash tool; for a hook outside a session `/handoff:setup-tmux` and the timer's setup
copy it to `~/.local/bin`.

`claim` is the hand-off at a usage limit. A `StopFailure` hook of yours that knows something
better to do with a stopped session (start it again under another login, say) claims it first:
the waiter stands down and types nothing, and the story file gets `> limit <session> · <time> ·
<name> took it over until <time>: flowkit does not continue it meanwhile`. The claim holds for
`--for` minutes (15 without it), while the session runs in the same process, and until `release`
or the session's next clean turn end; given back or run out, the waiter plans the stop again and
continues the session as it would have, with a line saying so. Of a claim and the waiter's
continue that come at the same moment exactly one wins: `claim` exits 0 only when nothing was
typed, and 5 with `flowkit continued it at <HH:MM>` when it came too late, said once `--wait` is
over: a continued session that stops again keeps that record until flowkit's own hook has written
the new stop. Unclaimed, a stop is continued as before. A session that started before 0.17.0 was
installed runs the older waiter, which knows no claim, until it is restarted. `handoff.conf` has
no key that runs a command at a stop: what yours does there is your hook's.

New in 0.31.0, and not yet stable: `continue` types the continue line now into a session a usage
limit or an API error stopped, as the waiter would once it is due, and counts as one of its
continues: Continue Now in an app. The stop is taken under the records' lock, so of the waiter and
a press at one moment only one types. Exit 5 with the reason while the stop is claimed, being
typed, continued already, gone on or Claude Code's own to continue, and while a reset flowkit knows
is ahead (`the limit resets at <HH:MM>`); exit 3 with `no-stop` without a record. After three
continues that ended on the limit again the record's state is `gave-up`, which was `unreachable`,
and the waiter writes the continue it plans (`continues_at`), which the board's `limit` shows.

New in 0.32.0, and not yet stable: `hand` is an app's Hand over. It types the text as `type`
does, with `[hand-over <id>]` at its end, and records it in `~/.claude/flowkit/handovers.jsonl`;
refused, it writes nothing. Where the work went is a `> handover <id> · <name> · <time>` line in
each story's file: `flowkit-spawn --handover <id>` writes one for its launch (at its queueing for a
queued one), and without the option the launching session's newest hand-over read in the turn it
is in; `hand --into <story>` writes `into` for one sent into a task already running.
The board's `handovers` works each target's state out from there; `docs/extending.md` has it all.

New in 0.51.0, and not yet stable: a hand-over may be a question about a task. `hand --about
<story>[#<step id>]`, once for each task or step, files it as it is handed over, and `about` files
one afterwards, the last call winning; the text typed is the same either way. The question is kept in
`~/.claude/stories/<story>.thread.jsonl`, a file that is never cut, with a `> question <id> · <time>`
line in the story file, and so is every reply: what the turn that read it said from there on, which
the Stop hook keeps whole, and each one `reply` adds. A turn that read several questions answers each
with a `reply` of its own; the Stop hook adds none to a question its session has replied to. `flowkit-board thread <story>`
prints a task's questions among its other events.

New in 0.43.0, and not yet stable: a line `tell` types, into a session with a story or
without one, is noted in `~/.claude/flowkit/told.jsonl`, one JSON object a line and never the
text: `session` (its id), `name`, `at` (epoch milliseconds) and `sha256`, the hex digest of the
line's UTF-8 with each run of white space one space and none at either end, as Python's
`" ".join(text.split())` leaves it. A prompt hook of yours that keeps what you type at a terminal
can tell such a line from yours by it: an idle session reads the line at once, one at work at its
next pause, minutes later. The note goes in before the keys, so the hook finds it however soon the
line is read, and comes out again when the line is refused: a refused line is noted nowhere. A note
that cannot be written stops no line. A note leaves the file 8 days after its `at`, as a
hand-over's line does.

New in 0.44.0, and not yet stable: a line a Claude Code session sends with `tell` opens with
flowkit's own words, `From session <name>, not the user. `, before the text on the same line:
`<name>` is the nearest session among the processes above `tell`, never `CLAUDE_PID`, which a tmux
server's panes inherit. Where that name is no one word, where Claude Code's `CLAUDECODE` says a
session runs it, and where the processes cannot be listed, the words are `From a session, not the
user. `. No option sets or drops them. The app and your own terminal, with no session above them
and no `CLAUDECODE`, type the line as given; a shell in a pane of a tmux server a session started
inherits `CLAUDECODE` and gets the second form. A session that reads such a line takes it as
another session's, never as your word, and a prompt hook of yours can tell it by its first words.
The `> told` line and the note's `sha256` are of the line as typed, those words included. A
close sends with `tell` what would have been a step asking you to tell a session something ("A
step in four parts").

New in 0.47.0: the away line `flowkit-away nudge` types into a session parked on a question, and
the last call `away` types into each idle coordinator, are noted in told.jsonl the same way. They
are flowkit's own lines and carry no `From session` words: a hook tells them by their note.

New in 0.18.0: `claim` answers `flowkit continued it` only once `--wait` is over (5 seconds
without it), and `release` is exit 3 when the claim was already gone. Help is only the word right
after the command, so `type <session> --help` is exit 2; so are `--for` 0 or above 1440, `--wait`
above 86400 and `--rows` above 10000. `--place` says `copy mode` for a pane in copy mode, and a
typed text that starts with `-` is typed.

New in 0.19.0: a typed text that ends in `;` is typed whole: tmux took that `;` for the end of its
command, so `done;` arrived as `done`. And `claim`'s exit 3 for a stop with no record prints the
word `no-stop` as its first line, which tells it from exit 3 for no such session (nothing
printed); the sentence 0.18.0 wrote to stderr is still written there, and in this release as a
second line after the word too.

New in 0.23.0, and not yet stable (`docs/extending.md` has each in full):

- `type` takes a text of several lines as one prompt: it is pasted (in brackets, where the program
  in the pane asked for them, as Claude Code does), and Enter follows once. A pane in copy mode
  takes none, whatever `--how` says (`copy mode`). One line is typed as before.
- `key` presses keys where a session runs, with no look at the screen: the answer to a permission
  prompt's row or a start-up prompt. `enter`, `escape`, `tab`, `space`, `backspace`, `up`, `down`,
  `left`, `right` and `0` to `9`, one to eight a call, half a second apart; `--place <id>` for a
  pane with no session in it. Exit 6 for a key it does not know; `copy mode` and `not typed` are
  its reasons.
- `pick` turns your terminal to a session's pane, from whichever tmux session the terminal shows
  (`--place <id>` too). `no client` when tmux runs with no terminal attached, `not picked` when
  the driver refused.
- `locate` prints `rc`, the session's Remote Control link as it is now (`-`, JSON `null`, without
  one).
- `last` prints the last text a session wrote, from its transcript; `--json` gives `{"session":
  "<id>", "text": "<the text>"}`, with `null` for a session that has written none.
- A thread of Claude Code's Remote Control bridge (`claude remote-control`, a Projects thread) is
  no longer taken for the session of the pane its bridge runs in, where the away line was typed
  into the bridge. It registers in the sessions file under the backend `remote` with its own
  session id as its place, when two signs agree (a bridge among the processes above it, the
  bridge's `--sdk-url` on its own command line); with one sign it registers nothing and has no
  place (exit 4). It has no screen and no prompt box here: `read` says `no screen`, `type` says
  `no prompt box`, `key` and `pick` exit 4. `remote` is no name for an outside driver.
- `watch` writes what a session's pane shows for as long as it is read, for a program that draws
  a session live in a terminal view of its own: a frame at once, then one after every look (about
  four a second) that found the screen, the cursor or the size changed, and nothing while nothing
  changes. A frame is one line of JSON in ASCII: `cols`, `rows`, the cursor's `x` and `y` from 0,
  `cursor` (false while it is hidden) and `data`, what a terminal of that size is fed to show the
  whole screen. Exit 0 once its output is closed or it gets `TERM`, `INT` or `HUP`; exit 7 once
  the pane is gone; `no screen` (exit 5) for a background session, a thread and a place of an
  outside driver. `--place <id>` too.
- `key --hex <bytes>` presses one key by the bytes a terminal sends for it (`1b5b41` is the up
  arrow), 1 to 256 bytes, handed to the session's program whole: what a terminal view is given for
  every key, a letter included. One call is one key.
- `read --above <n>` prints the rows that scrolled off a tmux pane, the `n` nearest the screen,
  the oldest first; nothing where nothing has scrolled off, `no screen` where the backend keeps
  none.

New in 0.26.0, and not yet stable: `turns <session> --after <ms> [--json]` gives a session's turns that have
a line at or after a time (epoch milliseconds), each whole from its prompt, for a program that
draws the session as a chat: its prompts (and who sent each), each tool step in one line, its runs
of text, how each turn ended and its reply, every one with its time, read from its transcript.
`docs/extending.md` has the keys; `tests/fixtures/turns/` a transcript and what `turns` prints for
it. With `--earlier` (new in 0.30.0) the sessions that went by the same name before it come too, oldest first, each
with its turns since that time (`earlier` in the JSON): a coordinator started anew at noon still
has its morning. New in 0.54.0, and not yet stable: `turns` and `last` answer for a session that has ended too, by
its id, from its transcript, with the same JSON; `--after 0` is its whole history.

[`docs/extending.md`](../../docs/extending.md) lists every place where something of yours meets
flowkit (the flag files, the launch hold, the story file's lines, the sessions file, these
commands, `flowkit-launch`, workspaces, the board's JSON, a launch driver) and says which of it is
promised to stay.

### Restarting a session

New in 0.58.0, and not yet stable. A running session keeps the model it was started on until somebody types `/model` in it.
`flowkit-session restart` moves it from outside: it ends the session once its turn is over and resumes the same one, same
id, same pane, on the model you name. Nothing of flowkit's starts one by itself.

```sh
flowkit-session restart billing-s2 --model opus --dry-run    # what it would cut; nothing is ended
flowkit-session restart billing-s2 --model opus              # does it, or says what it would cut (exit 8)
flowkit-session restart billing-s2 --model opus --yes        # you said yes to what the last answer named
flowkit-session restart billing-s2 --off                     # calls off one that still waits
```

- **What it costs is said first.** `nothing is cut; 1 Monitor stops and is armed again ("Watch the pipeline")` goes ahead at
  once. `cuts "Run the E2E suite", 40 minutes in; once the user says yes: the same command with --yes` is exit 8, with
  nothing ended. Cut are its background commands and workflows, a command auto mode refused that waits for you, a start
  flag flowkit does not know, and a variable of its start that picks an account or a provider (by its name, never its value).
  What starts after you said yes is named anew. Asked by a session, `--yes` counts only once you have written to that session
  or answered its question: a scheduled prompt of its own is no such line.
- **It waits for the turn**, for a question and for its agents, 30 minutes at most (`--within`), and for a free prompt box.
- **It comes back as it was**: its name, its flags, its permission mode, its story, workspace and role, its slot and the devices
  it holds. `--effort` names another effort. Its first message says that it was restarted and which Monitors, wakeups and
  background commands stopped, so that it starts again what is still needed. Crons come back by themselves.
- **The outcome** is `restarted on <model>`, by its first answer, and a line in the story file: `> restarted billing-s2 ·
  2026-12-25 10:20 · claude-sonnet-5-5 → claude-opus-5-6 · by billing-coord`.
- **When it does not come back** (exit 9) the line says why, and you get it as a notification: claude exited at its start, a
  dialog waits in its pane, the model is refused. The same command on the ended session brings it back.
- **From a session**, run it in the background, since it may wait longer than a call lasts; it goes on when that call or that
  session ends. A session may restart itself: it is told to end its turn, and the restart follows.

**Its login.** A session is resumed on the config folder its process had, whatever its pane's shell has now. Where a `claude` of your
own picks the login by the folder it runs in, set `restart_login=folder` in `handoff.conf`: the resume then leaves that choice to
it. A config folder other than `~/.claude` is kept either way, since the transcript is in it. The outcome says so when the
account is another than before.

**Limits.**

- Only a session in a tmux pane whose shell started it: a background session, a thread of the Remote Control bridge, one in an
  outside driver's place or in a terminal outside tmux is exit 4, a pane that would close with its session exit 5.
- Folders added with `/add-dir` are not restored, and nothing names them; those of `--add-dir` are kept.
- A session you moved into bypass mode by hand, started with the flag that only allows it, comes back in the default mode:
  Claude Code restores every mode but that one, and flowkit adds no flag its start did not have.
- On a subscription Claude Code may ask `Resume this conversation?` first, for a long one after a break or on another model.
  flowkit never answers it: exit 9, and the session goes on by itself once you chose in its pane.

## A question outside the terminal

New in 0.21.0, off until you write the `ask_listener=` line: a PermissionRequest hook publishes a
session's question to a listener you name, and `flowkit-ask` says whether one can answer and
counts how questions ended. With it, `handoff.conf` is read and written as UTF-8 whatever the
locale, and `handoff.py conf` refuses a value that holds a second line.

Experimental, off until you turn it on by hand, and of use only with a listener: an app of yours
that shows a session's question (the AskUserQuestion tool) as a card and answers it. No listener
ships with flowkit. [`docs/ask.md`](../../docs/ask.md) is the contract such an app is built
against; none of it is a stable seam yet.

What the plugin does with a question once `handoff.conf` has the line `ask_listener=<code
requirement>`:

- **It publishes it.** The plugin's PermissionRequest hook (`hooks/hooks.json`, with a `timeout`
  of 12 hours; for a tool that is no question it is the night gate, or nothing) writes a record
  under `~/.claude/flowkit/ask/pending/` and waits as long
  as the question does. The terminal's dialog stays as it is and stays usable: whichever answer
  comes first counts. The record goes when the question ends, whichever way.
- **It lets one program answer.** The hook connects to the listener's socket and, before it reads
  or writes anything, asks the system which process listens and `codesign` whether that process
  meets the requirement in your line. Only then does it send the question, and of the answer that
  comes back it hands Claude Code the picks and nothing else, after checking them against the
  questions asked. An answer is consent in your name, which is why the line is yours alone to
  write: `handoff.py conf` refuses the key, no skill sets it, no command answers a question, and
  nothing switches the check off. It needs macOS: where there is no `codesign` nobody is trusted,
  and the hook publishes and never connects.
- **It keeps count.** `~/.claude/flowkit/ask/answers.jsonl` gets a line per question that ended:
  through the listener, in the terminal, or otherwise. `flowkit-ask answers --since 2026-01-31`
  counts them.
- **It stands aside while you are away.** The question gate denies the question as before (see
  "Being away"), and the hook publishes nothing. A question that was already open when the flag
  took effect stays published, and its answer still counts, until the question ends.

```text
flowkit-ask status                      can a listener answer now? each step, and what is in the way
flowkit-ask list [--json]               the questions that wait now
flowkit-ask answers [--since <day>]     answered through the listener, in the terminal, otherwise
flowkit-ask version [--json]            the plugin's version and the contract's number
```

Without the line nothing of this runs: the hook prints nothing and writes nothing.

## Start-up prompts

New in 0.10.0. Claude Code can ask a question before a session exists: whether you trust the
folder, whether to use Chrome by default. A spawned pane
that gets one sits there unseen: `claude agents` lists no session for it, so no tab says `needs
you` and nothing pushes to your phone. flowkit shows such a pane and never answers it: what a
start-up prompt asks is yours to decide.

**What is detected.** A dialog is a screen whose bottom 8 rows carry its key hints (`Enter to
confirm`, `Enter to select`, `Enter to continue`, `Esc to cancel` or any other `Esc to …` but
`esc to interrupt`). Its first line, the first row with a letter below the last rule row above
the hints (`Accessing workspace:`, `Claude will use your Chrome browser by default …`), is what
every report carries. A prompt that shows no such hints is not recognised.

- `flowkit-spawn`: a pane where no session came up in the 15 seconds and whose screen ends on a
  dialog gets `warning: session '<name>' is parked at a start-up prompt in <pane> (<first
  line>); answer it in the pane` instead of the plain warning, `listed=0 parked=<first line>` at
  the end of the `SPAWNED` line, and `> parked <name> · <time> · <first line>` in the story file. The close
  that launched it puts the prompt, the tab and the slot under FOR ME.
- The tick, in tmux: a pane that runs claude with no session listed for it, its screen ending
  on a dialog for a minute (since `flowkit-spawn` typed the launch, or since the tick first saw
  the dialog), is marked like a session that waits on you: `NEEDS YOU` on the pane's border, the
  tab's `needs you`, a count in **⚑ n need you**, and a row in `prefix a` with the dialog's first
  line as its name. A claude pane with no dialog on it (`claude agents`, a picker, a `-p` job) is
  left alone, and the mark goes when the dialog does.
- `~/.claude/flowkit/parked.json` lists those panes while they wait: `at` (when the tick last
  wrote it) and `panes`, each with `pane`, `tab`, `index`, `story` (empty outside a story tab),
  `line` and `since`. The tick writes it again at every run and removes it with the last pane; a
  file older than 5 minutes is a tick that stopped (no timer, no tmux client attached) and is read as
  empty. The [`board`](../board/README.md) turns the story's card to NEEDS YOU from it.

**What is prevented.** One prompt can be skipped without deciding anything for you. Until you
have answered Claude Code's Chrome question once (`claudeInChromeDefaultEnabled` in
`~/.claude.json`), every new session asks it; `flowkit-spawn` then starts its sessions with
`--no-chrome`, so they come up without the question and without Chrome, and the question waits
for a session you start yourself. The flag is passed only when `claude --help` lists it (asked
once for each Claude Code version, kept in `~/.claude/flowkit/no-chrome`) and never once you
have answered, whatever the answer. `chrome=on` in `handoff.conf` (`handoff.py conf chrome on`)
leaves it out always, for chains that use Chrome on a machine where the question is still open:
answer it once in a session of your own first.

## Reminders

New in 0.10.0, off until you turn it on (`handoff.py conf remind on`, or `/handoff:setup`). New in
0.10.1: a reminder that reached nobody is tried again after 10 minutes, not at every pass. New in
0.10.2: an idle reporter whose prompt box shows Claude Code's prompt suggestion is rung (0.10.1
read that dim text as a draft of yours, rang nobody and fell through to the next carrier). New in
0.10.3: a rung reporter waits 70 seconds before it pushes. Claude Code takes the typed ring line for
you at that terminal and skipped the push the line asked for (`Not sent`), so no reminder reached
the phone through a reporter; and an answer that says the phone got nothing (Remote Control off)
no longer counts as sent.
Claude Code pushes to your phone when a session waits on you, but some things that wait on you
it cannot see: a pane parked at a start-up prompt has no session yet, a session a usage limit
stopped that flowkit cannot continue (outside tmux, or three continues that ended on the limit
again) looks idle, and a test-queue item turning ready is a line in a file. With `remind=on` the
tick runs `handoff.py remind` at most once a minute, which

- stays silent while you are away (the flag in effect, "Being away": you asked for silence) and
  while you are at the computer: keyboard or mouse input in the last 10 minutes (macOS's HID idle
  time; elsewhere the newest activity of a tmux client).
- says at once, and once, what Claude Code's own pushes cannot see: a pane parked at a start-up
  prompt, a usage-limit stop flowkit cannot continue, a test-queue item ready to test whose gate
  names a device test. Every 2 hours, and only when the set changed since the last time, a
  digest: those plus the sessions waiting on you and every item ready to test, with its `Gate:`.
  An item whose gate starts `merges on green` waits on nobody and is left out; FOR ME steps are
  not reminded (a reporter's final report pushes `<n> for you`), but for a reply ready for a
  person (below).
- writes the text to `~/.claude/flowkit/remind/<stamp>.md` and `~/.claude/flowkit/remind-latest.md`,
  then sends one line under 200 characters (the first thing and `+<n> more in remind-latest.md`)
  through the first of these that carries it:
  1. a story's reporter (`reporter=on`): the oldest idle `<story>-report` in a tmux pane whose
     story has no final report after its last close; never a coordinator. One line is typed into
     its pane as the doorbells type it, only into a free prompt box: `reminder: from flowkit's
     tick, not the user. … first run sleep 70 … run_in_background … when its completion notice
     arrives, send the user one push notification … Message: <the line>`. The wait is there because
     Claude Code takes a line typed into a session for you at that terminal and skips a push for a
     minute after it (`Not sent`): the reporter starts a 70-second wait in the background, ends its
     turn and pushes from the turn the end of the wait opens. It counts as sent once the reporter's
     transcript shows its PushNotification call and the tool's answer within 150 seconds, and not
     when the answer says `not sent` (the terminal active again, Remote Control off, pushes turned
     off in `/config`); then the next reporter is rung. The line says what to do itself, so a
     reporter started before this version does it too.
  2. `notify=<command>` in `handoff.conf`: run through the shell with the line on its stdin, sent
     when it exits 0 (`notify=curl -s -d @- ntfy.sh/<your topic>`).
  3. a macOS notification (`osascript`).
- keeps what it said in `~/.claude/flowkit/remind.json` only once something carried it. A
  reminder that reached nobody is tried again 10 minutes later (the same text, no second file),
  not at every pass, since each try rings every idle reporter; when what waits changes in
  between, the new one is tried at once. One pass runs at a time; one prints a line per reporter
  it rang and what carried the push, or `remind: not delivered at <time>, next try <time>`.

New in 0.52.0, and not yet stable: a test that is on the phones. A test-queue line that a session's hold serves
("Whose test a device is held for") is said when it is staged and waits for your Start, at once and once per staging:
`<item> is on the phones for you · waits for your Start until 15:04` (an item past 80 characters cut, so that the time
stays). A second staging, after your result or a new hold, is said again. 15 minutes before the devices stop waiting you are
asked, once a staging, in that line's place: `<item> still waits on the phones for your Start · given up at 15:04`. While the devices are being prepared, and once
you have started, nothing is said of the line, nor the old way, `<story>: <item> is ready to test on <device>`, once the
hold is over and you were told or had started. A ready line that no hold serves is said as before.

New in 0.46.0, and not yet stable: a reply ready for a person. A FOR ME step that asks you to send a
text to a person (`(message to <Name>)`), in a task a person asked for (`flowkit-spawn --asked-by`,
the board's `askedBy`), open and waiting for nothing (its `later` has no `waits` or `nothing-now`),
is said at once and once: `<name> waits: your reply is ready (<story>)`, the name of the person who
asked and never the reply's words, the name cut to letters, digits, spaces and `.'-`, at most 40
characters. A close or a final report that lists the step again says nothing new. The digest puts
what a person waits on first: those replies, then the sessions that wait in a chain a person asked
for (`<name> waits: <session> waits on <what>`), then the rest as before. It reads the board's
export for these (`flowkit-board snapshot`, only when a pass is not silent); with no board, one
that fails, one that has not answered in 60 seconds (stopped then) or one that could not read the
stories folder, none of them and the rest as before, and what was said of them stays said. A reply
said through the macOS notification alone counts as said, as any reminder does.

`handoff.py remind --dry-run` prints what a pass would say now and why it would stay silent; it
sends nothing and keeps nothing. The ring line is a line flowkit types: it never counts as you
typing to the reporter ("Being away").

A coordinator of yours that keeps its own reminder timer should drop it when you turn this on, or
both push.

## The To Do Check by itself

New in 0.38.0, with `board` 0.15.0; off until you turn it on (`handoff.py conf todo_check on`): a
run costs one turn of Sonnet, about 10 to 15 cents for 60 steps. The board's To Do Check (its
README, "The To Do Check by itself") reads your open FOR ME steps and proposes what is done, what
is outdated, a reading of each step and a goal for a task with none; it writes only its own file,
never a tick or a story. With `todo_check=on` the tick starts `handoff.py todo-check` detached, at
most once a minute while a look is due (the board's file says when: 15 minutes after the last look,
an hour after a run that failed; at once without the file) and no run is under way. That run goes
on only

- while you are at the computer: not away ("Being away") and with keyboard or mouse input in the
  last 10 minutes, the reminders' test ("Reminders");
- while no launch hold (`~/.claude/load-hold`, younger than two hours) and no restart hold
  (`flowkit-capacity restart-hold`) stands;

and then runs `flowkit-board check --auto` and waits for it, seven minutes at most: a look (the snapshot, which asks `claude
agents`), and a check of every open step when something changed since the last run. So while you
are away nothing runs, and the first minute you are back a look runs. It reaches the board through
`~/.local/bin/flowkit-board`'s way to the newest board plugin; with no board, or one that cannot start
(no `bun` nor a Node that runs it), or one that prints no answer (an older board that knows no
`--auto`), it tries again an hour later. The tick keeps when it last started
one in the time of `~/.claude/flowkit/.todo-check`, set an hour ahead after a run that could not
reach the board. Its session runs on the login of
the tick's environment, the timer's (`CLAUDE_CONFIG_DIR` where `/handoff:setup` found it set).

`handoff.py todo-check --dry-run` says whether a run would go on now, and why not (`todo-check: would
wait, not at the computer (last input 60 min ago)`); it starts nothing. Run without it, it runs the
look now when nothing holds it, whatever the board's file says of the next one, and prints what the
board printed.

## Keeping the computer awake

The plugin's hooks hold a `caffeinate -i` while a turn runs, and between turns while Remote Control
is attached or you are away or awake (`/handoff:awake`, new in 0.12.0), so a chain of sessions
keeps going overnight. A flag counts from a session's next turn end: one that was already idle
when you set it holds nothing. Each hold is bound to its
Claude process and ends with it. The display still sleeps, and **a closed laptop lid still sleeps
the computer and pauses the chain**: leave the lid open and the power connected. Where `caffeinate`
does not exist (anything but macOS) the hooks do nothing.

## The status line

Claude Code hands a session's context use and cost only to the status line, so a close cannot see
them unless one records them. `/handoff:setup` offers one that does: on every refresh it records
the numbers (the files below) and shows `Opus high · ctx 34% · $1.23`. If you already have a
status line, yours keeps showing: the new command records the numbers, then runs yours. The script
is copied to `~/.config/flowkit/statusline.py` and kept at the plugin's version by a session-start
hook and by `flowkit-start setup apply`, which do nothing when you have not installed it; a session on an
older plugin leaves a newer copy alone. Your previous settings are kept as
`settings.json.flowkit-bak`.

What it writes, all under `~/.claude` (your `CLAUDE_CONFIG_DIR`), as one line of JSON each; a
field Claude Code did not send is `null`:

- `session-stats/<session id>.json`, and `session-stats/by-name/<name>.json` for a named session
  (a `/` in the name becomes `-`), rewritten at every refresh: `session_id`, `session_name`,
  `model_id`, `effort`, `cost_usd`, `api_ms` and `wall_ms` (time in API calls, and since the
  session started), `ctx_pct` (context used, percent), `ctx_size` (the context window in tokens,
  new in 0.13.0), `lines_added`, `lines_removed`, `cwd`, `updated` (UTC). The context line below,
  the `board` plugin and a ladder's log read it.
- `usage-stats/week-<reset>-<login>.json`, new in 0.13.0: one file per weekly window of your
  plan, named by the window's reset (epoch seconds) and a key of the login (left out when no
  login can be read). `resets_at`, `account` (the login's account and organization ids, as
  `flowkit-usage --json` names them), `seven_day_pct` (the week used, the highest reading),
  `five_hour_pct` and `five_hour_resets_at` (the 5-hour window that ends then, its highest
  reading), `five_hour_peak_pct` (the highest 5-hour reading of the week), `full_at` (when the
  week first read 100), `reset_at` and `pre_reset_pct` (when the limit was reset before its time,
  and what the week read then), `updated`. `flowkit-usage` falls back to it when Claude Code does
  not answer.
- `usage-stats/series.jsonl`, new in 0.13.0: one line each time a week file changed, with `t`,
  that file's `resets_at`, `account`, `seven_day_pct`, `five_hour_pct` and `five_hour_resets_at`
  as they then were, and the `session_id`, `model_id` and `cost_usd` of the session that moved
  them. It only grows; delete it when you like.

Every session of a login reports the same two windows, and an idle one keeps showing the figures
of its last API call. So a week file keeps the highest reading and is rewritten only when a figure
changes; only a session that made an API call since its previous refresh can report a reset (a
reading 5 points or more under the stored one), and after a reset only such a session raises the
week. Two logins on one config folder get a file each.

New in 0.6.0, a session hears its own context use from that file: a hook on every prompt and
after every batch of tool calls adds one line, `Context ~45%. Repo work: /handoff:close at a
stopping point. A hub or coordinator: a paste-ready /compact Keep: … line under FOR ME.` (a session
flowkit knows as a coordinator, by its role or its name, hears instead that it compacts itself and
hands you no such line, new in 0.56.0). It comes
on every prompt at 40% or more, and mid-run once at each of 40, 50 and 60%; from a
`/handoff:close` it stays quiet until your next prompt. A reading of 35% or less (after a
`/compact`) lets the steps fire again. Subagents, reporters (`*-report`) and a session's first 30
requests hear nothing, and without the status line the hook stays silent.

## What a close writes

- **The pick-up block**, under `### WHERE TO PICK UP`, in place of the previous one: in the repo's own
  plan doc, or beside the story file, `~/.claude/stories/<slug>.pickup.md` (`handoff.py pickup`). Which
  doc is found once per repo (an existing pick-up block) or asked once (a `PLAN.md`-like file), and
  remembered in the plugin's data directory for the project and every worktree of it. A close makes no
  file in a repo for it: with no such doc it goes beside the story without a question, and so it does
  for somebody flowkit's Set Up set up, whatever docs they have, since nobody asked for a block in
  them. `handoff.py pickup-doc <data-dir> <repo> <doc>` names a doc, `-` in its place none. The
  block's shape is `skills/close/pickup-template.md`.
- **The next session's prompt**, only when repo work is left: repo, session name, story, the
  sections to read, verified facts, today's items with their checks, the fences, the story's
  Chain end line and the stop condition. Its shape is `skills/close/prompt-template.md`. The
  prompt is saved under `~/.claude/spawned/<name>.md`, launched or not, and that file is the
  record of what the session started with: `flowkit-spawn` launches it as it is, and copies
  into the store only a prompt from elsewhere (a coordinator's brief, a file of yours) and each
  reporter's prompt, stamped; `handoff.py refresh` (every session start) removes those copies
  after 30 days and says how many went.
- **The story file**, `~/.claude/stories/<slug>.md`, when the session's prompt names a `Story:`:
  one section per close with the session id, how to resume it, what it did in one sentence (`Did:`,
  new in 0.51.0, the line a task's page shows for it), the four close blocks and a
  `Next:` line: `started <name>`, `queued <name>` (the capacity gate holds the launch),
  `pending <name>` (a saved prompt nothing started, which `flowkit-start waiting` lists), `watching <name>` (the last slice pushed and
  a watch has its pipeline, see "Watches") or `none`. `Next: none` is written only when no repo
  work is left; on the last close (a watch's own section is one), with no session of the story
  still live, it is what marks the story done. Its header carries the story's
  `Chain end:` line (below). A FOR ME step that an earlier close still holds is not written
  again: the close names it under OPEN ("<the ask> waits for you: <that close>'s FOR ME"). Where
  the board's ticks' file is (`~/.claude/flowkit/board-ticks.json`, version 1), `handoff.py record`
  refuses, writing nothing, a FOR ME line that repeats word for word (case, spacing and a leading
  number aside) a step that is not ticked in the story's newest Final report or a section after
  it (else in any section), and one that asks again a step the board shows ticked under the very
  name of this close, which the board would hide as done. It reads the steps and their keys as
  the board does, both held to `tests/fixtures/for-me.json`. A Final report and a watch's section
  are not checked. New in 0.28.0. It refuses as well, new in 0.30.0, a FOR ME line that holds "(auto)": a call the
  session took alone is no step for you, and the close lists every such call in one line of its
  DONE, `Decided alone: …`, where you find them all and overturn one. A look
  or a try you meet anyway by using what was built is no step either, unless something waits on
  it; then it is a step and names what follows. A Final report, a watch's section and the story
  files written before are read as they are. New in 0.39.0, and not yet stable: a FOR ME step of a
  Final report counts as ticked when the newest section before that report that lists the same
  words has it ticked (the board README, "Ticked under an earlier key"), so a close may list it again
  as a new ask. New in 0.44.0, and not yet stable, it refuses in every section it records, a
  close, a Final report or a watch's: a FOR ME step without its four labels ("A step in four
  parts", below), a step whose one line or What to do tells you to tell, ask, say to or type into
  a session, a coordinator or a pane, and, but in a Final report, whose reporter copies a step as
  its section left it, a step whose line asks for a `(message to <Name>)` and whose What to do
  names no saved text, the story's own `<slug>.<name>.md` (below). Each refusal names the step,
  its section and what to do instead.
- **A Final report goes through `record` too** (new in 0.39.0, not yet stable): the reporter writes
  it with `handoff.py record <story>`, which refuses it, writing nothing, under a heading the board
  does not read as a final report (it reads `## Final report · <YYYY-MM-DD HH:MM>`, which may end in
  ` (asked early)`, and `## Final report (asked early) · <YYYY-MM-DD HH:MM>`; no other words), and
  when a FOR ME step of it lacks one of the four labels below, has no line of its own before them,
  or has `What to expect:` anywhere but last: the refusal names the step by its number and what it
  lacks. New in 0.44.0, the reporter, which sends nothing, leaves a step that tells you to tell a
  session something out of FOR ME and names it under OPEN, for the coordinator that reads the
  report. Its FOR ME holds the steps `flowkit-board digest` lists open for the story (one you
  ticked, under its own key or an earlier one, stays out), each copied whole from the section that
  wrote it, its line and its parts, the newest wording where several ask the same, and given a
  fourth part where that section wrote three; a step of the reporter's own (several folded into
  one, a launch left pending) has the same four parts, and no step's line names the session it
  came from (the board's `origin` does). `flowkit-spawn` writes the path of its own plugin's
  `handoff.py` into the reporter's brief. A close's refusals of a step asked again and of a call taken alone do not apply to a
  report, whose list stands for the closes before it; a text's file it names must be there, as in a
  close. A report appended by an older reporter, outside `record`, is read as it is.
- **A text for you to send or paste** (a chat reply, an e-mail, a review comment), whenever the
  session drafted one: a file beside the story file, `~/.claude/stories/<slug>.<name>.md` (`<name>`
  a short word such as `reply`), holding the text alone, ready to paste, and the FOR ME step that
  asks you to send it names that file's path. The close saves it with `handoff.py save-text
  <story> <name>`, the text on stdin: it prints the path, and refuses a name that another text of
  the story holds, so a text you have not sent yet is never written over. The text is never left
  in the session alone: `handoff.py record` refuses a DONE or FOR ME line that says a text (a
  reply, a message, a comment) is "in the session" or "in my previous message" and names no such
  file, and one that names a `<slug>.<name>.md` that is not there (but the test queue,
  `<slug>.tests.md`, which goes with its last line). The board and the story readers skip every
  dotted name in that folder, so the file is never read as a story. New in 0.27.0.
- **A step in four parts** (three new in 0.35.0, the fourth in 0.39.0; not yet stable): a FOR ME step
  is its one line, then four labelled lines under it, each indented three spaces, in this order:
  `What happened:` (what the session did or found that leaves this to you), `Why you:` (why no
  session can do it: a device, a console, a person, your word), `What to do:` (the one thing, in
  full, with its link, and every command and path it needs in backticks) and `What to expect:`
  (how long it takes, what you see when it worked, and what starts or is unblocked after it; a step
  that unblocks more work names what follows here). The label `What to expect:` comes last, so a
  board of 0.15.0 or older, which knows three, reads it as part of What to do.

  The one line is one plain sentence, verb first, that keeps the person or the request it is about
  (`!78`, `PR 36`): no path, no command, no reason in brackets, no session's name (the board names
  the session that wrote the step, its `origin`). A step that can wait says so in its one line, in
  the middle of the sentence (`Merge !12 once its pipeline is green`, `…, after the release`, `…
  (optional)`), where the board reads a wait. A step that asks you to send a person a text says so
  in its one line, `(message to <Name>)`, and names the text's file under What to do (`record`
  refuses one that names none, new in 0.44.0). A step never
  sends you to another section, a DONE or "the line above" for what it needs. A list inside a step
  uses `-`: a line indented three spaces or fewer that starts with a number is read as a new step:

```
FOR ME
1. Send Sam the copy question (message to Sam).
   What happened: the copy stopped at the plural keys, which her answer settles.
   Why you: she answers you, not a session.
   What to do: paste `/Users/me/.claude/stories/demo.sam.md` to her, then press Sent on the board's row.
   What to expect: a minute; once she answers, the copy slice starts on her keys.
```

  New in 0.49.0, and not yet stable: a step that holds a session's start has one line more under these
  four, `Starts: <session>` ("A to-do that holds a start", below).

  `handoff.py record` writes them as they are; the board reads the labels, wherever they stand in
  the step, into its parts and the mark into `message` (the board README, "What a To Do page
  reads"). The step's tick key is made of its one line alone, the words before its first label (its whole
  text where nothing stands before it), so
  a close that lists it again with its parts reworded asks the same step (and `record` refuses it
  while it is not ticked, as above). A step without its four labels is refused, in a close as in a
  Final report (above); a story file written before is read as it is.

  New in 0.44.0, and not yet stable: a step never asks you to tell, ask, say to or type into a
  session, a coordinator or a pane. What a session can be told, the closing session sends itself
  with `flowkit-session tell`, to the session that needs it or the workspace's coordinator, the
  text ending "no reply needed" and opened by flowkit's sender's words ("Sessions from outside"),
  and lists it under DONE as "Told <name>: …", under OPEN when `tell` refused it. A step may still
  ask for a slash command, a shell command into a pane of its own, an answer to a question a
  session asks there, the app's Done, Tell, or a message to a person. An approval (a merge, a
  release, a production command) is never sent between sessions: it stays a step that asks for
  your word and names no session to type it into. A condition on someone's answer, a habit and a
  standing option are no steps; an optional step is one, and says so (`… (optional)`). A step of
  an earlier close whose whole action a session did (it sent the relay, ran the command) that
  session ticks with `flowkit-board tick <key>` and names under DONE; one with any part left for
  you it never ticks.

  New in 0.56.0, and not yet stable: a step says what it does to other to-dos in up to three more lines under the four, indented as
  they are, above `Starts:`, in any order:

```
FOR ME
1. Send Sam the new plan (message to Sam).
   What happened: the prices changed.
   Why you: Sam is a person.
   What to do: send `/Users/me/.claude/stories/shop.sam-2.md`.
   What to expect: a yes, or two remarks.
   Replaces: Send Sam the plan
   After: !12 is merged
   Unlocks: Sam can send the link out.
```

  `Replaces: <step>` (a line for each) takes the place of an open to-do, `After: <what>` (a line for each) holds this one back until
  that is over, and `Unlocks: <one sentence>` (one) says what follows from it. The close names a step by its one line (the beginning
  of it in whole words, two at least) or by its id, `#<id>`, which `handoff.py state` and `flowkit-board thread <story> --brief`
  print. Words name an open step alone, since a line of words may begin one that was done long ago: a step that is over is named by
  its id. `record` looks it up once and writes `#<id> <its one line>` into the story (`<story>#<id>` for another task's step), and a
  request as its URL, so that no reader ever looks for words. `Replaces:` names a step the story lists above this close, `After:` one
  of this close too, or another task's by its id; a request is `!12`, `shop!12` or `PR 12` alone (`is merged` may follow) or its URL;
  anything else in an `After:` is words, which nothing ends but `flowkit-board after`, and `record` says so when it records them.
  `record` refuses, writing nothing: a label in the middle of a line, above What to expect, at the margin (a step's lines are
  indented), or a second `Unlocks:` (so a sentence that only holds `After:` is worded another way); a line that names nothing (`After: nothing`); an id no list has; `Replaces:` words
  that no open step begins with; words that begin two steps; another task's step under `Replaces:`; a request it cannot place (give its
  URL); the step itself; and a circle. A Final report copies the lines with the step and `record` changes none: its `Replaces:` takes
  nothing off, but a step that waited for the to-do it names (`#<id>`) waits for the new step from then on; one that waited for a
  to-do the report leaves out with no such line waits for it no more. What a reader makes of the lines is in
  the board README, "What a step says of others".

- **What a close says of older to-dos** (new in 0.56.0, and not yet stable): a to-do that your work made untrue should not stand. A
  close takes it off with `Replaces:` on the step that takes its place, or with a line outside FOR ME, under DONE behind its items or
  under OPEN, a list's `- ` in front or not:

```
Withdrawn: #<id> — <why it is over>
Stands: #<id>
```

  `Withdrawn:` is for a to-do that is over without being done; `Stands:` (a reason may follow) says you still have it to do. A to-do
  whose whole action the session did is ticked instead (`flowkit-board tick`, above). The step is named by its id, its one line or the
  beginning of it, as above (words: an open step's), and one line settles one to-do. `record` asks the board what it may take off before it writes anything
  (`flowkit-board apply --dry-run`, "A session's drop" in the board README), writes the section, then takes the to-dos off and prints
  what became of each: `replaced: #<id> …`, `withdrawn: #<id> …`, or `not taken off: #<id> … (<why>)`. Then it prints the open to-dos
  that stand, `open to-dos of this session's chain in <story>: <n>` with a `- #<id> <one line> · <session>, <when>` line for each, and
  `open to-dos of others in <story>: <n>, of <sessions>`. A session's chain is it and the sessions its story's `Next:` lines join to
  it. `handoff.py state`, the close's first command, prints the same lists (`open to-dos in <story>: none` for none), so that the close
  is written with them in sight.

  A close is refused, nothing written, for:
  - a `Replaces:`, `Withdrawn:` or `Stands:` that names no step above the close, or two, or nothing; another task's step; a to-do
    named twice; one that this close's FOR ME lists (but `Stands:`); a `Withdrawn:` with no reason; either line inside FOR ME;
  - a drop the board would refuse: the to-do is another chain's (which a session takes off on your word alone), you put it back or
    chose Keep, it holds the start of a saved session (only a step that ends in the same `Starts:` takes its place), or it is a
    watch's line;
  - a to-do of its own chain that it says nothing of, in two cases only: a FOR ME step of this close asks for it again in other words
    (both name the same request, or share half of the shorter one's content words, two at least), or it is the one this session waits
    for (`need`). Name it in `Replaces:`, `After:`, `Withdrawn:` or `Stands:`, or, for the second, list it again. Every other open
    to-do stands without a word. One you put back or chose Keep on, a watch's and one that holds a saved session are never asked about,
    and a coordinator's close is asked nothing.

  With no `board` plugin, or one that gives no answer, the close is recorded, takes nothing off and says so (`open to-dos in <story>:
  not known (<why>)`). A close recorded outside any session drops as your own call would and is asked nothing; a Final report, a
  watch's or the queue's section and a review's findings are not asked and take nothing off.

- **A to-do that holds a start** (new in 0.49.0, and not yet stable). A saved session that waits for you
  waits for one thing, and that thing is the to-do: you mark it done, and the session starts. The step
  says so in a line of its own after `What to expect:`, indented as its four labels are:

```
FOR ME
1. Approve the importer's plan.
   What happened: the plan is written and reviewed; the first slice's prompt is saved.
   Why you: the plan sets the file format, which is yours to decide.
   What to do: read `/Users/me/shop/docs/importer.md`, then mark this done.
   What to expect: ten minutes of reading; demo-s2 starts once this is marked done, and builds the reader.
   Starts: demo-s2
```

  It is one session's name with nothing after it, read only as a step's very last words, so that no
  sentence makes one; a session is held by one step (where two open ones name it, either starts it).
  `flowkit-start done <the step's key>` is the press ("Starting from a program", below), which the
  board's Pane shows as `start <session>` beside the step (board 0.24.0): it starts the
  session behind `next`'s gates and ticks the step once that went. What flowkit writes itself holds a
  start the same way: a watch that ended with a session behind it ("Watches") and a launch the
  capacity queue gave up ("Capacity"). `handoff.py record` holds a close, and a watch's or the queue's
  section, to it, and each refusal names the way out:
  - `Next: pending <name>` needs the step that holds `<name>`, in this close or an open one of an earlier
    close, or your own word against the start: `Waits: your word: <what you said>`. What waits for a slot,
    a device or a busy checkout is launched, since the capacity gate queues it, and what a command can
    check is a watch's.
  - A step that ends in `Starts: <name>` names a session this close saves (its `Next: pending` with the
    `Prompt:` line, the prompt there) or one that waits already: else its Done would start nothing.
  - A Final report keeps every open step that holds a session that waits, in its words or in another
    step with that session's `Starts:`; the line itself it may lose, since a reader takes it from the
    section that wrote the step.
  - No step of any section hands you a line that starts or resumes a session or adds a
    watch (`claude -n …`, `claude -r …`, `flowkit-spawn …`, `flowkit-start next …`, `flowkit-launch …`,
    `flowkit-capacity start …`, `flowkit-watch add …`) in its one line, its What to do or its What to
    expect. What happened may name one, and `claude` alone, which trusts a new folder, is yours to run.

Unattended (`overnight`, the away flag set, or a headless run without the question tool) the close
never asks: it takes the recommended option at every fork, marks it "(auto)" and lists it under
`Decided alone: …` in its DONE.

## A to-do mid-run

New in 0.55.0, and not yet stable. A session that needs your hands in the middle of its work (a tap
on a phone, a console, a key only you hold) does not have to close, and must not leave the step in
its reply alone, where nothing rings. It writes the step as a to-do and waits for it:

```
handoff.py need <story> <<'STEP'
Tap Allow on the phone
What happened: the build is installed and asks for the camera.
Why you: the phone is in your hand, not in mine.
What to do: unlock the phone and tap Allow.
What to expect: ten seconds; the run goes on by itself.
STEP
```

The step is a FOR ME step as a close writes one: its one line, then the four labelled lines (a line
that begins with a number is a step of its own for that reader, so what a part lists goes on the part's
line). `need`
appends one line to the story's file, `> need <session> · <time> · <session id> · <the step>`, under
no heading (a `## <session> · <time>` section is that session's close: its slot, its devices and a
start it holds would go), and keeps what the session waits for in
`~/.claude/flowkit/needs/<session id>.json`. It prints `need: <step id>` and `key: <its key>`. The
board lists it as a step under the session's name, with the key a close of that session gives the
same words, and its export says who waits (`steps[].neededBy`, the board README).

It rings: the reminder (`remind=on`) says it at once, as it says what Claude Code's own pushes
cannot see, and where `handoff.conf` names no listener for the answers (`ask_listener`, no app that
rings for it) `need` sends one macOS notification on the spot.

Refused, with nothing written, exit 1 and one line that says why:

- as `handoff.py record` refuses a step: a part missing (all four, `What to do:` among them), no
  line before the labels, words that point at an earlier message or at "the session", a step that
  tells you to tell a session something, a line that starts a session, a call taken alone
  ("(auto)"), a message to a person with no saved text;
- `Starts:` in it: a to-do of `need` starts nothing, its own session goes on;
- new in 0.56.0, `Replaces:`, `After:` or `Unlocks:` in it: it is asked for now, so it takes no other's place and waits for nothing;
- outside a session, for a session whose name is not one word, and for a story with no file;
- while a step of the same words is open in the story, whoever wrote it, and while this session
  waits for another to-do: one at a time;
- while you are away and typed nothing to the session in the last five minutes, as a question is
  denied then: the words say to close with the step under FOR ME, ended in `Starts: <next session>`.

Your Done reaches it. `flowkit-start done <step>` with the step's key or its id, which is what an app's
button runs, ticks the step and types `Done by me: "<its one line>"` into the session, with your answer
after it where `--answer <one line>` gave one, and the session goes on. A session that takes no line now
(it asks something, a line half typed stands in its box) is not told and the step stays open; the command
says why ([docs/extending.md](../../docs/extending.md#flowkit-start-a-start-by-a-program)). Where the line
cannot go in at once (its terminal gave no answer, or it works in the background) the step stays ticked and
the tick types the same line, your answer in it, within a minute or as soon as the session takes one. A tick
by any other road, a drop, or a Final report that leaves the step out reaches the session within a minute, from
the tick, as a line of flowkit's. Nothing takes the step off by itself: a prompt you type into the
session meanwhile comes to it with one line that names the open to-do and how to mark it done, since what
you wrote may be about something else. A session that marks another one's to-do done (a coordinator that
took your word) is named in the line; the waiting session's own `flowkit-start done` ticks the step and
types nothing.

The step stays a to-do like any other, and a close of the same session may list the same words again,
now ended in `Starts:` (the same step, the same key; one that is ticked is not listed again). New in
0.56.0, a close of the session that waits for it says what becomes of it: it lists it again, or settles
it with `Replaces:`, `After:`, `Withdrawn:` or `Stands:` ("What a close writes"), else it is refused. What ends is the wait: at the step's tick, at that session's close, or when the
session is gone. The session holds its slot and its devices meanwhile as any idle session does, so
the wait has an end: 20 minutes after the later of the to-do's writing and the session's last turn
end, and at once while you are away and typed nothing to it in the last five minutes, the tick types one
line into the session, once it is at its prompt (idle, or with a Monitor of its own running), telling it to close with the step under FOR ME, ended in `Starts: <next session>`; your Done then
starts that session. While a test of yours is on the devices it holds, ready for you or under way, the 20
minutes do not count: a close would take them from you. The line opens with `flowkit: `, so it never
counts as your word.

**A step left in a reply.** A session that asks you for something in its reply alone is stopped once.
Where the reply lists a step under FOR ME that its story does not list (by its words), the Stop hook
(`handoff.py api-ok`) sends the turn on with the command above, the story's name filled in, before it
notes anything of the turn; Claude Code shows `stop hook problem` beside that turn. While you are away
and typed nothing to the session in the last five minutes, it is told to close with the step instead. A
turn is stopped once: a session that finds it was no step for you, or that your list holds it in other
words, ends the turn as it is. The reply is read as a close's FOR ME is, its heading plain, in `**` or a
Markdown one, and a line that says Nothing, whatever follows, is no step. Only a session of a story is
stopped (the story whose newest close or `> launched` line names it, as the board files it), and never
one that runs a close or has closed since its launch, one that waits for a to-do already, one with a test
of yours on its devices (ready for you or under way: the test's line has told you), a reporter, a session
with a role, one whose name is not one word, or a subagent. A turn you interrupt ends with no Stop hook,
so nothing stops it.

**A session that just stopped.** A question in plain words rings for nobody. At every other turn end the
hook keeps since when the session sits at its prompt, and the first 600 characters of its last reply, in
`~/.claude/flowkit/stopped/<session id>.json`, readable by you alone: `since` (the end of its first turn
after the last line you or another session sent it), `at` (its newest turn's end), both in epoch seconds,
and `words`. A line you or a session sends it takes the file away, and so do a question you answer and
the line that tells it of a Done, a tick or a drop of the to-do it waits for; a task's notice and any other
line of flowkit's leave it, so a session that a finished build woke still says since
when it waits. The board shows such a session with its last words in grey, with no sound, and its export
has `stoppedAt` and `lastWords` (the board README). The file goes 30 days after the session's last turn.

## Where a chain ends

New in 0.7.3. A chain of spawned sessions used to stop short of what you meant by done: every brief
said "never push", so the last slice landed its commits and waited for your word on the push, the
MR and the merge, which no one was there to give. Now the story carries one line, `Chain end:`,
saying what the chain's last slice leaves behind, and every brief repeats it next to `Stop when:`,
the last slice told that it is the last. The close that drafts a story's first prompt asks once,
proposing `chain_end=` from `handoff.conf` (`/handoff:setup` offers it; `mr-ready` until it is set).
New in 0.60.0: it asks nobody where the answer is there already, because flowkit's Set Up wrote it
("Setting flowkit up in one call") or `git_push=off` leaves only `branch`; `handoff.py state` then
prints a `chain-end-answered:` line. The values:
`branch` (no slice pushes, no watch), `draft-mr` (each slice pushes its green commits, the first
push opens a Draft MR; the last slice pushes, registers the watch and closes, and the MR stays in
Draft), `mr-ready` (as `draft-mr`, and the watch takes the MR out of Draft on green; no merge) or
`merge` (the last slice takes the MR out of Draft, sets auto-merge, registers the watch until it is
merged and closes; the watch reports the merge and the target branch's pipeline); your own words
are taken as they are. Since 0.9.0 the last slice does not sit through its pipeline: its close
registers a watch (step 9a, with or without `spawn`) and a red pipeline gets one fix slice, see
"Watches". A slice in the middle of a chain still reads the pipeline of the one before it and fixes
a red it caused. Unattended, the close takes the conf value "(auto)".
The line lives in the story file's header (`handoff.py chain-end <story>` prints it, with a value
or words sets it) and in the pick-up block. The close itself still never pushes: the slices do, as
the line says.

## A slice that starts with a command

New in 0.7.7. Some skills only you can start: one with `disable-model-invocation: true` answers
"type /x" instead of running, so a spawned slice whose work begins with it stopped until you typed
the command yourself. Claude Code runs a first prompt that starts with `/` as your own command, so
when the next slice is driven by such a command the close (or `/handoff:spawn`) saves the command
line alone as the prompt, for example `/implement-story 1526354`, and `flowkit-spawn` launches it
as `claude … "/implement-story 1526354"`. Every word after the command's name reaches the skill as
its arguments, which a skill may read as answers to its own questions, so the brief never rides
along: it goes, in full, into the `Brief:` line of the repo's pick-up block, and `flowkit-spawn`
appends one system-prompt note telling the new session to read it there and follow its Chain end,
Report-to and Stop when. `handoff.py save-prompt` refuses a command prompt with more lines and
puts no `Report-to:` line into one. Every other prompt is launched as before.

## A helper reports back

New in 0.7.6. A review or investigation launched beside a story's chain used to end in its own
tab, and the session that launched it learned the verdict only when you pasted it over. With
`report_to=on` in `handoff.conf`, the brief of such a helper carries `Report-to: <session>` in its
header, naming the session that launched it (`handoff.py self` prints a session's own name, from
`~/.claude/sessions/$CLAUDE_PID.json` or the `claude agents` row of its parent process; `handoff.py
state` prints the key as `report-to:`), and its `Stop when:` ends with the send: at its close the
helper sends that session one message, the verdict in one line, the findings by number with a
worth-fixing word, the links, at most ten lines (the close skill's step 8, the one exception to
"do not send unless asked"); the launching session relays it in plain words and acts on it as
your rules say. Which launches carry it: `/handoff:spawn` with a prompt (`report_to=<name>` or
`report_to=none` on the command override the conf; `save-prompt <name> --report-to <session>`
writes the line, on the `Repo:` line of a brief or as a first line of its own), and a close's
helper beside the chain; never the chain's next slice, never a `single` without a prompt, and a
prompt whose header already names a `Report-to:`, or that carries a coordinator's `REPORTING`
line, is left as it is. A name instead of `on` sends every helper's verdict to that session; off
by default, since a colleague's spawns have nowhere to report. The caveat: a message between
sessions of different permission modes waits for the receiver's approval, one to a session parked
on a question waits with it, and a stopped background session gets none; so the helper's close
and DONE carry the verdict too, and a held or failed send loses nothing but the ring.

## Capacity

A machine runs a few chains at once, and some things a repo has only one of: an iOS simulator, an
Android emulator, a local backend, a dev-server port. `flowkit-capacity` (`bin/`, over
`scripts/capacity.py`) counts the first and leases the second, and `flowkit-spawn` is the gate that
holds every story launch to both.

New in 0.11.0: slots counted by weight, a prompt's `Kind:` saying what a launch counts as ("Slots
by weight"); a free resource with a `stop` line stopped once it sat free ("A free resource is
stopped"); a chain is a story in a working tree, so other stories in the same checkout count as
chains of their own; a queued launch that ends with no session is queued again instead of lost.

The numbers live in `${XDG_CONFIG_HOME:-~/.config}/flowkit/capacity.conf`; with no file a machine
runs 3 chains and declares no resources:

```
slots = 3                   # chains at once on this machine
slice_minutes = 50          # ETA fallback until the log has history
coordinator_growth = 300k   # context tokens a coordinator may add per day
stop_minutes = 20           # how long a resource with a `stop` line sits free before it is stopped
glab = /Users/me/bin/glab   # optional: what the watch poller asks GitLab through about a request no watch looks at
gh = /Users/me/bin/gh       # optional: the same for GitHub
forge_hosts = gitlab.example   # optional: the hosts it asks so beside gitlab.com and github.com
restore_check = /Users/me/bin/check-tmux-save   # optional: restart-check's word on tmux's save
restore_cmd = /Users/me/bin/restore-sessions     # optional: your own restore, which `restore` runs instead of flowkit's
save_cmd = /Users/me/bin/save-sessions           # optional: what saves tmux for it while this machine gets ready for a restart
reason_cmd = /Users/me/bin/why-restart           # optional: why this machine needs a restart, a line for each reason
priority = /Users/me/work   # optional, any number: launches into repos under it wait among the priority ones
wait_minutes = 120          # the wait limit: a launch queued this long joins priority and is passed by none

[/Users/me/app]             # a repo's main checkout; its worktrees inherit the section
slots = 2                   # optional: at most 2 of the machine's slots for this repo
checkouts = 1               # optional: its sessions switch branches in this one checkout
check = ./ci-status         # optional: what a watch asks for this repo's merge requests
resource simulator = install a build, run a device check, hand over a test
resource backend   = start the local stack; release once it is stopped
audit simulator    = xcrun simctl (install|launch)|maestro test   # optional: the audit hook's pattern
stop simulator     = /Users/me/bin/stop-simulators                # optional: what stops it once it sat free
label simulator    = iPhone 15 simulator                          # optional: what to call it (new in 0.35.0, not yet stable)
```

A `label <name> = <words>` line (new in 0.35.0, not yet stable) is what `status` and the board's export call
a resource and the words a test-queue line names its device by; without one, the first
comma-separated part of the first bracket in its `resource` line's words is its label (`resource
phone = install a build on the test phone (Pixel 8, USB)` is `Pixel 8`), and with neither it has
none.

New in 0.13.0, `/handoff:setup` writes a starter file by asking two things: how many chains at
once, and what the repository you are in has only one of. It runs `flowkit-capacity init --slots
<n> [--repo <path> --resource '<name>=<what a session does with it>' ...]`, which prints the file
it wrote and leaves a file that exists exactly as it is; everything past `slots` and the
`resource` lines is yours to add by hand.

Resource names are machine-wide: two repos that both declare `simulator` share one lease. So are
`audit` patterns (Python regular expressions, searched in a Bash command) and `stop` commands (a
second, different one for the same name is refused with one stderr line).

`checkouts = 1` is for a repository whose sessions all work in its main checkout and switch
branches there, so one works in it at a time: the checkout becomes a resource of its own,
`<repo dir>-checkout` (`app-checkout`), which every launch into the main checkout takes without
naming it in `Needs:`. A slice there may still take a device. `check = <command>` is the command a
watch runs for a merge request of this repository in place of asking GitLab (exit 0 green, 1 red,
2 still running; see "Watches"). `glab =` and `gh =` (new in 0.31.0) name the CLI the watch poller
asks a forge through about a request no watch looks at, above the first section (see "Watches");
`forge_hosts =` (new in 0.31.0) names the hosts it asks so beside gitlab.com and github.com, apart
by spaces or commas, above the first section too. A host is matched whole, case aside: a request at
`gitlab.example:8443` or `www.gitlab.example` is asked only when `forge_hosts` names that very string.
`restore_check =` (new in 0.31.0) is a command of yours that `restart-check` runs for tmux's save,
above the first section; its value is taken whole, a `#` in it included (see "Before a restart").
`restore_cmd =` (new in 0.37.0; it should tell a session that was cut off in the middle of a turn to
carry on and to arm its Monitors, crons and wakeups again: `restart-check` counts on it) is a restore of
your own, which `flowkit-capacity restore` then runs instead of flowkit's own way (new in 0.61.0: without
the line flowkit brings your sessions back itself; new in 0.57.0: the tick starts either by itself after a
restart you got ready for),
above the first section and taken whole like `restore_check`:
an executable or a shell line, with absolute paths, not a shell function or an alias (it runs
through `/bin/sh` with an environment of its own, where your shell's functions are not; see "After a
restart"). It brings the sessions back in their panes (tmux's own restore, `claude --resume`), never
through `flowkit-spawn`: after a restart every launch waits for the sessions from before it, so a
launch of the restore's would wait for the restore itself. New in 0.41.0: it exits 75, on purpose
only, to say it restored nothing here.
`save_cmd =` (new in 0.57.0) is the command of yours that saves tmux now, as `restore_cmd` restores it, while
this machine gets ready for a restart: above the first section, taken whole and run like that one. It exits
0 when it saved, 75, on purpose only, when there is nothing to save here and it left the save it found alone,
and with anything else when the save does not hold (see "Before a restart").
`reason_cmd =` (new in 0.57.0) is the command of yours that says why this machine needs a restart: above the first
section, taken whole and run like `restore_check`, by the tick every ten minutes. Each line it prints at exit 0 is a
reason, none is none, and any other exit claims nothing (see "Why one is needed" under "Before a restart").
`priority =` and `wait_minutes =` (new in 0.34.0) order the queue, above the first section too
(see "Priority, and what passes in the queue").

**Slots are counted, never leased.** A slot is a story with a live session in a working tree, read
from `claude agents --json --all` and the story files each time it is asked, so a crashed or resumed
session cannot leak one. A session belongs to a story when the story file names it (a close
heading, a `Next:` line, a `> launched <name>` line). Reporters (`<story>-report`) and coordinators
do not count, nor a session whose close is recorded (by its `Session:` id) unless it is busy again;
a review in the same tree as the next slice shares its slot, while sessions of other stories in that
tree (a main checkout several stories read in) count as chains of their own; a chain whose sessions
sat 2 hours with no close shows as `stalled` and stops counting. When `claude agents` fails, hangs or answers in a
shape it does not know, the count is unknown, never zero: nothing is reclaimed.

**Slots by weight.** A chain counts one slot unless the file gives kinds of work a weight:

```
slots = 8
weight review = 1           # what a chain of this kind counts toward the slots
weight implementation = 2
weight test = 4
unmarked = implementation   # the kind a session with no Kind: line counts as

[/Users/me/app]
resource simulator = install a build, run a device check, hand over a test
kind simulator = test       # a chain holding the simulator counts as a test
```

A kind is a word of your own (letters, digits, `.`, `_`, `-`; case does not matter). `weight` and
`unmarked` are machine lines, above the first section; `kind <resource> = <kind>` belongs to a
section, holds machine-wide like the resource's name, and names a kind that has a `weight` line.
A launch says its kind in its prompt's header, `Kind: implementation`, and the gate keeps it as
`work` on the log line, the `launching/` marker and the queue entry. A queued launch is read
again when its turn comes (since 0.19.0), so a `Kind:` line written into the prompt meanwhile
counts; the prompt is the one the launch starts with, your file when it lies in
`~/.claude/spawned/`, else the copy made of it there.

- A chain counts the largest of: its sessions' kinds (each session's latest start in the log, a
  marker's own) and the kinds that the resources it holds imply. Sessions of one story sharing
  a tree count once, at the largest.
- A session in neither the log nor a marker is unmarked, and so are a kind with no `weight` line
  and, since 0.19.0, a prompt with no `Kind:` line while weights are set (one stderr line at the
  gate for either). Unmarked counts as the `unmarked` line's kind, or 1 without that line.
- Your own test hold on a resource that implies a kind counts that kind's weight once, however
  many such resources it holds, until it runs out. New in 0.26.0: a hold placed from a session of a story
  (a slice handing its device test over to you) records that story, and while the hold lasts it
  and that story's heaviest counted chain are one test: the hold counts the heavier of the two
  weights, in the chain's repo, and the chain counts nothing. A hold placed from your shell or a
  coordinator records no story and counts on its own, as does the chain of any other story;
  renewed from there, a hold keeps the story it has. A forecast counts the two together until the
  later of their ends. New in 0.35.0, not yet stable: `hold --story <story>` records that story from
  anywhere, and a hold that records a story joins that story's chain while one is counted, as
  above, and counts nothing while none is (`chain yours · test hold until 20:40 · with <story>,
  counts 0`): your test of a task is no test chain of its own, so a question queued meanwhile is
  not held back by it.
- `used` is the sum, for the machine and for a repo with its own `slots` (a `limit` moves that
  number as before). A new chain counts as its `Kind:` or as what its `Needs:` imply, whichever
  is more, and starts when the sum plus that is within `slots`, or when nothing else is counted:
  a launch heavier than the whole budget still starts on an empty machine. Otherwise it is queued
  with both numbers, `slots 7/8, implementation needs 2`.
- A chain's own next slice and a watch's launch never wait, as before, so the sum may run over
  `slots`; new chains then wait until it is back under.
- `status` ends each chain's line with its kind and weight (`· implementation 2`) and lists a
  counted test hold as `chain yours · test hold until 12:30 · test 4`. A hold counted with a
  story's chain adds `· with <story>`, and that chain's line ends `· counted with your test hold`
  in place of its weight.

With no `weight` line every chain counts 1, whatever its `Kind:` says and whatever it holds.

**A kind's cap** (new in 0.33.0). `cap <kind> = <n>` is the most chains of a kind that run at
once, whatever room the slots leave. Tests that load the machine more than their weight says get
a number of their own, and the slots stay wide for the rest:

```
slots = 10
weight implementation = 2
weight test = 2
cap test = 2                # at most 2 test chains at once; without a cap line a kind has none
```

- A `cap` line is a machine line, above the first section, names a kind that has a `weight` line
  and a whole number, 1 or more (one stderr line otherwise).
- A chain is of a kind when its sessions' `Kind:` says so, a resource it holds implies it, or
  its next slice, launched and not yet listed, says so. Every kind it has counts, not only the
  heaviest one its weight comes from: an implementation that holds the simulator is a test,
  whatever the two weigh. Your test hold is one chain of its kinds; counted with a story's chain,
  the two are one.
- A launch of the kind waits in the queue while `n` chains of it run, `cap test 2/2 (a, b)`: a new
  chain, and a chain's next slice that would make it one, whose closer gives back what it holds,
  as when a device it needs is busy. A launch into a chain of the kind already, or the next slice
  of one, adds no chain and does not wait. `start`, `--over-cap` and a watch's launch go over the
  cap as over the slots, logged `over-cap`.
- A launch that waits for its kind's cap holds back no later launch of another kind: none waits
  behind it for a slot or for a resource it needs, so a review starts beside it. Launches of its
  kind keep their order. One that waits for a slot holds back no resource either (new in
  0.36.0), but once it has waited `wait_minutes` every later launch that needs a slot waits behind
  it.
- `take` of a resource that would make the session's chain one chain too many of a capped kind
  is refused with exit 1, as a busy one is: `cap test 2/2 (a, yours): take it again once one of
  them is done`. A chain of that kind already takes more. Your own `hold` is never refused, and it
  counts, so the count can run over the cap. A `take` while `claude agents` does not answer, or by
  a session no story file names (it has no chain), checks no cap.
- `status` prints `cap test 1/2 · a` after the slots line (the stories counted, `yours` for your
  hold; `?/2` while `claude agents` does not answer), and the `waves` plan line follows its slots
  with `cap test 1/2`.

Choosing the numbers: `slots` is the budget in units of the lightest kind, and a weight says how
many of those one chain of a kind stands for, by what it takes of the machine next to the others
and how fast it spends usage. Start from the most the machine has carried without trouble (the
report's peak of sessions at once and its minutes over the slots), then read the numbers back as
mixes: `slots` divided by a weight is how many chains of that kind run at once on their own (8
with implementation 2: four), and what is left beside one of the heaviest is what runs during it
(8 with a test at 4: two implementations, or four reviews). The file is read at every gate call,
so a number can move at any time.

The weights count only what the prompts say. Every word a `Kind:` line may carry needs a `weight`
line spelled the same, since a word with none counts as unmarked. The close writes the line from
its prompt template (with a ladder, the ladder's kind for the slice: planning, investigation,
implementation, review, docs or config), the `coordinate` plugin's briefs carry it, and a `waves`
item names it as its fourth field. A prompt typed by hand, or drafted before the prompts carried
the line, has no kind: set `unmarked` to what such a session most likely is, and expect the sum to
read high until the chains started that way reach their next slice.

**Resources are leased to a session id**, all of a set or none:

| Command | What it does |
|---|---|
| `flowkit-capacity status [--json]` | One line for the slots, then one per kind's cap (new in 0.33.0, "A kind's cap"), one per repo limit, the restart hold while it is in effect (when, by whom, and that `restart-hold off` lifts it; new in 0.41.0, after a restart the one that waits for the sessions from before it, with whom it waits for and until when; not in the JSON), chain, resource, queued launch (numbered in the order the drain takes them, with its `id=`; new in 0.34.0, the group of one that is not of the rest after `queue`, `queue watch #1`, `queue first #2`, `queue priority #3`, `queue #4`, and a line of the rest ends with when it joins priority, "Priority, and what passes in the queue") and open watch. New in 0.53.0, a hold and a queued launch show their hours as ranges, `~14:40 to 15:00`, and none where nobody knows ("When a test is ready, and when a device is free"); a queued launch had the forecast's one hour before. |
| `flowkit-capacity take simulator,backend` | Leases the set to this session, or nothing if any of it is held; refused while the session holds something outside the set (release first: nobody waits for more while holding some), and (new in 0.33.0) when it would make the session's chain one too many of a kind with a `cap`. New in 0.52.0, not yet stable: `--for-test <queue>#<item>` says whose test they are for ("Whose test a device is held for" below). |
| `flowkit-capacity ready [<queue>#<item>…] [--minutes 60] [--steps <file>] [--part <words>]` | New in 0.52.0, not yet stable: the devices this session holds are staged for your test, and wait that long for your Start. See "Whose test a device is held for" below, as for the next three. |
| `flowkit-capacity ready-about <HH:MM>` | New in 0.53.0, not yet stable: when that will be, or, for a session's own check, when it gives the devices back: the holder's own and newer word for its brief's `Ready-in:`. See "When a test is ready, and when a device is free" below. |
| `flowkit-capacity testing <queue>#<item>` | New in 0.52.0, not yet stable: your Start of a test that is ready. |
| `flowkit-capacity keep <queue>#<item> [--minutes 60]` | New in 0.52.0, not yet stable: a test that is ready waits for your Start that long from now. |
| `flowkit-capacity result <queue>#<item> passed\|failed [--words <text>]` | New in 0.52.0, not yet stable: your result of a test. |
| `flowkit-capacity prepare <queue>#<item> [--undo] [--confirm <model>/<effort>]` | New in 0.53.0, not yet stable: your Prepare of a test that is built and not on the devices: the session that puts it there is next. Exit 0 it is on its way or there, 11 it waits, and for what, 3 nothing is queued or saved for it. See "Prepare, and a rig that waits for you" below, as for the next. |
| `flowkit-capacity defer <queue>#<item> (--until <time> \| --undo)` | New in 0.53.0, not yet stable: you put a test off: nothing starts for it before that time (`16:00`, its next showing, or `2026-12-24 09:00`). |
| `flowkit-capacity release [names] [--left "<item> <request>"]` | Gives back what this session holds, all of it without names. New in 0.35.0, not yet stable: `--left`, with the names of what it gives back (exit 2 without names), notes on each the build it leaves there (`release phone --left "Login fix https://gitlab.com/g/p/-/merge_requests/93"`), with when and by whom, which `status` and the board's export show until a session's next lease of that resource (`take`, a launch's `Needs:`) or a command a session runs on it without one (an `audit` match); your own hold keeps it. A rig that installs a build on a phone and hands it over to you releases the phone so, and the rest as before. |
| `flowkit-capacity hold simulator --for me --minutes 60 [--story <story>]` | Your test hold: no slice takes it until the minutes run out or `release --for me`; run it again to renew. Run from a story's session, it records the story ("Slots by weight"); new in 0.35.0, not yet stable: `--story` names the story whose test it is from anywhere (the app, a coordinator), and such a hold counts no slots of its own (below). It says when a resource it holds was stopped while free: the session you tell starts it. |
| `flowkit-capacity drain` | Launches what the queue holds that can start now (it also runs on its own, see below). |
| `flowkit-capacity start <id\|name>` | Launches a queued launch now, over the cap and first in line (behind a watch's launches only): its id, from the `QUEUED` line, the story file or `status`, or its name when one queued launch alone has it. While a resource it needs is held or wanted by a launch ahead of it, a launch hold is set, it waits for its tmux server (`waits`), or it is held back until you are there (new in 0.53.0, "Prepare, and a rig that waits for you"), it launches nothing, says what it waits for (and, where somebody knows, when it starts), and exits 11: it starts first once that is gone. One the drain is starting says since when. Logged as `start`, and as `over-cap` with the chains counted when it had no slot. |
| `flowkit-capacity drop <id\|name>` | Takes a waiting launch out of the queue: its test-queue tie goes, `drop` is logged and the story file gets `> dropped <name> · <time> · by <who>`. One the drain is starting is refused. Both commands refuse when the lock stays busy (exit 1), and exit 2, listing the ids queued now, for an id or a name that names no queued launch, or a name more than one has. |
| `flowkit-capacity priority <id\|name> on\|off` | New in 0.34.0: puts a waiting launch among the priority ones (`on`) or the rest (`off`), over what its folder says, and prints its place as `status` does, `id=7 demo-s1 (demo) · priority on · queue priority #3`; one of the rest also says when it joins priority, and one a watch launches or `start` put first that it goes first anyway. It stops nothing and starts nothing over the slots: a launch it moves up starts once the drain finds room. It drains right after, and a launch that starts then gets the drain's line under its place, `launched #7 demo-s1 (flowkit-spawn pid 4242)`. Refused, as `drop` is, for one the drain is starting and when the lock stays busy (exit 1), and exit 2 the same way. Logged as `priority` with `on` and who ran it. A coordinator runs it only on your explicit word ("make X priority", "X can wait"). New in 0.46.0, and not yet stable: it writes the launch's task's `> priority` line too, and `priority --story <slug> on\|off` marks a task whether it runs or waits, with each of its waiting launches ("Priority, and what passes in the queue"); `story demo · priority on · 1 waiting launch marked`, exit 2 for a story with no file. |
| `flowkit-capacity restart-check [--json]` | What a restart costs now, in one line (`Restart: nothing is lost`, `Restart: 3 sessions are cut off and carry on by themselves (a, b, c)`, `Restart: real work is lost: …`), then a line for each thing to wait for, to do first or that it costs, and, new in 0.57.0, for each reason why one is needed. Exit 0: nothing to wait for or to do first; 20: something is; 21: `claude agents` did not answer. Writes nothing but a restore check's answer and the logins'. See "Before a restart" below. |
| `flowkit-capacity restart-hold on\|off` | on: every launch waits in the queue until the machine has booted again; off: launches go on, and the queue drains (new in 0.41.0: it also lifts the hold after a restart for the rest of that boot). Exit 0. See "Before a restart" and "After a restart" below. |
| `flowkit-capacity restart-hold on --minutes <n> [--keep <n>] [--json]` | New in 0.57.0: gets this machine ready for a restart: saves tmux (`capacity.conf`'s `save_cmd`), waits at most `<n>` minutes for what runs, says when it is ready, holds launches `--keep` minutes more (60) and then ends by itself. `off` lifts it. Exit 0; 2 for flags that do not go together. See "Getting ready" under "Before a restart" below. |
| `flowkit-capacity restore [--beside] [--json] [--detach]` | New in 0.37.0: brings back the sessions that ran before the last restart and are missing, by flowkit's own way (new in 0.61.0), or by `capacity.conf`'s `restore_cmd` where you wrote one: exit 0 (all back, nothing to bring back, or started with `--detach`), 22 (not all came back), 23 (not run), 24 (`claude agents` did not answer at the end), and new in 0.41.0 25 (`restore_cmd` declined: it restored nothing here). New in 0.57.0: after a restart you got ready for the tick starts it by itself. New in 0.59.0: `--beside` brings back those put aside when tmux was started empty too, beside the sessions that run. See "After a restart" below. |
| `flowkit-capacity running` | New in 0.37.0: the tick's pass, which writes `capacity/running.json`: which sessions in a terminal only keep a watch, and which ran before the boot (the tick runs it; see "A session that only keeps a watch"). New in 0.41.0: with `claude agents` unknown it still writes a new boot's turn. New in 0.57.0: it moves a restart hold with `--minutes` on, starts the restore by itself after that restart, asks a login again that a session came back on and that is out, and looks every ten minutes why a restart is needed (`capacity/restart-reasons.json`). |
| `flowkit-capacity idle` | The minute pass: stops a resource with a `stop` line that sat free for its minutes (the tick runs it, see "A free resource is stopped"), and new in 0.52.0 keeps the clock of what is staged for your test ("Whose test a device is held for"). |
| `flowkit-capacity waves a=/Users/me/app:2:simulator b=/Users/me/lib [--story s --write]` | Plans a batch (`NAME=TREE[:SLICES[:NEEDS[:KIND]]]`, needs joined by `+`, in launch order; `b=/Users/me/lib:1::review` names a kind and no need): each item's wave, start and ready times, and one plan line. See "Waves" below. |
| `flowkit-capacity testq <story> [set\|drop <item>] [--state …] [--eta HH:MM] [--mr …] [--device …] [--gate …] [--launch name]` | The story's test queue, `<story>.tests.md`, one line at a time under the lock, each change logged as `test`. The file goes once its last line does. `--gate` sets what the item waits for before it merges ("The test queue's fields" below). `--launch` ties a line to a queued launch: its drain sets it `running` with its ready time. |
| `flowkit-capacity limit /Users/me/app -1 [--hours 12]` | The repo runs one slot fewer (never under one) for the hours given; `0` ends it. Logged as `limit`. |
| `flowkit-capacity report [--since 7d] [--until …] [--baseline] [--against base.json] [--json]` | The numbers of a week under the gate: see "Report" below. |
| `flowkit-capacity note collision "two installs on the simulator"` | A line for the report, from any session or by hand, when two things met on one resource. |

A lease goes free on its own when the holder's close is recorded, when the holder has no pid, or
when it has been not busy with its transcript untouched for 30 minutes; never while `claude agents`
is unknown (a test hold still runs out on the clock). New in 0.52.0: those 30 minutes never run out while its
devices wait for your test or you test on them ("Whose test a device is held for").

**A free resource is stopped.** A simulator left booted after its last user holds memory for
nothing. Give the resource a `stop <resource> = <command>` line and it is stopped once it sat free
for `stop_minutes` (20):

- The clock starts when a lease on the resource ends, and a pass of its own keeps it:
  `flowkit-capacity idle`, which the tick starts detached at most once a minute while
  the file has a `stop` line (with neither the timer nor tmux, run it from cron). It costs one file read with no such
  line (since 0.52.0 a look at the leases too), and no `claude agents` call while no such resource is leased or counting. A lease shorter
  than a minute between two passes is not seen. A resource nobody leased has no clock: one you
  started by hand, and one that was stopped and that you start again, is left alone until a
  session next takes it and gives it back.
- A lease ends the spell: a session's, a launch's, your test hold. A command a session runs on the
  resource without the lease (an `audit` match) counts the minutes from that command again; it
  never starts a clock. A resource a queued launch waits for is left up. Nothing watches your own
  hands: say that you are testing, and the session you tell runs
  `flowkit-capacity hold <resource> --for me`, after starting the resource when `take` or `status`
  says it was stopped.
- When the minutes are over the pass takes the resource itself for as long as the command runs
  (`held by idle stop`), so nobody takes it mid-stop, and runs the command outside the lock:
  through `sh -c`, from your home directory, with the tick's environment (give absolute paths),
  killed with everything it started after 60 seconds. A pass that does not get the lock within a
  second leaves that minute out.
- Exit 0 ends the spell: the command runs once per free spell. Any other exit, or the timeout, is
  tried again by the next pass, five times in all; then the spell ends as failed, with one macOS
  notification. So let the command prove its own result: stop, then look, and exit 0 only when
  nothing is left running. Every try is a `stop` line in the log. `flowkit-capacity status` shows
  `free · stopped 14:20` or `free · stop failed (exit 1) 14:25` until the resource's next lease,
  and the `take` that follows a stop says `simulator was stopped at 14:20, left free: start it
  first`.
- New in 0.35.0, not yet stable: your own hold is the lease that keeps the mark. A resource stopped while
  free and then held for you stays `stopped 14:20` under your hold (`held for you until 15:30 ·
  stopped 14:20`, and `hold` says so), so the session you tell still starts it; a command a session
  runs on it (an `audit` match) ends the mark, as it does on a free one. Once your hold ends, its
  free spell's clock starts as after any lease, so one you started by hand is stopped again. A `take` or a `hold` that
  comes while the pass is stopping the resource is told `busy: simulator is being stopped, free for
  20 min since 14:00: ask again in a minute` in place of the stop's holder.

**Whose test a device is held for** (new in 0.52.0, and not yet stable). A test that is built is not yet one you can
start: a session has to put it on the devices first. A hold says which of your tests it serves, and the session that
holds the devices says with one command that they are staged for you.

A brief that puts a test on the devices for you names it in its header, a line of its own per test:

```
Needs: phone, tablet
Kind: test
For-test: demo#Login screen
For-test: demo#Settings toggle, on and off
Ready-in: 40
```

- A test is `<queue>#<item>`: the name of its test queue (`demo` of `demo.tests.md`), up to the first `#`, and the item as
  its line has it, to the line's end (cut at a `·`, which parts a line's fields). `For-test: none` says that the session
  takes the devices for its own check. A brief that says neither is read as before: whom it serves is not known, never
  "not you". The gate says so on stderr for a `Kind: test` brief that needs a resource of kind `test`, and names an item
  its queue has no line for, with those that read alike.
- A session that takes the devices itself says it with `take phone,tablet --for-test "demo#Login screen"`, once per test, or
  `--for-test none`. Each call adds tests, `none` clears them first, and on names the session holds already nothing is
  taken. All a session holds serves the same tests.
- It is read at the gate, whenever the queue's rows are written, and when the launch's turn comes, as the brief reads
  then. It stays on the queue entry and on the leases (`purpose`: `you` or `none`; `serves`) through a failed try, `start` and
  the hand-over to the session's name. A chain's next slice says its own; one whose brief is silent and that takes over a
  device its closer held for a test goes on with the closer's tests and their results, never with a `none`. The repository's
  one checkout (`checkouts = 1`), which every slice takes, is no device: with it alone no test goes on.
- At the drain a line the launch serves that says `queued` turns `running` with its ready time, as one that `testq set --launch`
  tied does. A served line that says anything else keeps it: a ready one stays ready while it is put on the devices.

How far a hold is, its `phase`: `preparing` until its session says more, `ready`, `testing`, and none once every test it
serves has passed.

- `ready`, run by the holder once the devices are staged, sets `readyAt` and, 60 minutes on or as `--minutes` says,
  `readyUntil`: how long they wait for your Start. `--steps` is the hand-over you test from (a file, kept as its whole path)
  and `--part` which part of the test is ready. On the devices goes every test it serves but one you passed on this hold and
  one whose line says `passed`, `merged` or `dropped` or is gone; the lines of the rest turn `ready to test`. It never adds a
  line. Exit 1 with one line when the session holds nothing, serves no test (the line gives the `take` to run) or has no
  test left.
- Said again while it is `ready` or `testing` it is the same sitting: no new time and no new clock. `--steps` and `--part` replace
  theirs, a test added since goes on the devices, and one named (`ready "demo#Login screen"`) goes on them again, its result
  gone: the one you failed, once its fix is there.
- `testing <queue>#<item>` is your Start, which an app calls: the hold that has the test on its devices and is ready turns
  `testing`, and no clock runs any more. It names the test and never a device: a press that comes after the phone went to
  the next session, or for a test the hold serves and has not staged, is refused (exit 1, with who has it), and marks
  nobody's test started. Without a test it is the holder's own word.
- `result <queue>#<item> passed|failed --words "<what you said>"` writes the line, `passed` or `fixing: <words>` (one line, at most 200
  characters), and keeps the result on the hold, since a watch rewrites the line at every push. It types nothing. Your first
  result of a test that is on the devices is a Start too. Once every test on them has its result the sitting is over: the
  hold is `preparing` again, and the next `ready` is a new staging.

- `keep <queue>#<item>` is your word that they should wait on, which an app calls: they wait for your Start 60 minutes from
  now, or as `--minutes` says. It is yours alone (a session that says `ready` again moves no clock), and only while they wait:
  exit 1, with who has the test and how far it is, once you have started or where the test is not staged.

How long they wait is kept by the minute pass, `flowkit-capacity idle`, which the tick starts while a hold serves a test of
yours, with a `stop` line in `capacity.conf` or without:

- 15 minutes before the end (in the last quarter of a wait shorter than an hour) you are asked whether they should wait on,
  once a staging: `askedAt` in `status.json`, for an app to show, until `keep` or your Start answers it, and a push while you
  are not at the computer ("Reminders" above).
- At the end with no Start the sitting is over: no test is on the devices any more, and the hold is `preparing`. Its session is
  typed one line, `flowkit: no word from the user since 14:04. …` (since they were staged, or your last `keep`), only into a
  free prompt box, as every line flowkit types; one at work reads it with its next tool result. While it cannot be typed (no
  tmux pane, a dialog, a draft in the box) the next pass tries again, as long as the session holds the devices. The session's
  brief says what it does then; the line says to give the devices back where the brief does not. A Start before the end stops
  the ask and the end.
- Idleness frees no device that waits for you or that you test on: its 30 minutes count from the end of the wait, so that the
  session can take down what it staged, not at all while you test, and from your last result, which its session has yet to
  hear of. Nor is such a session's pane closed by its last reply or
  with its story ("The tmux kit"), and its chain is not `stalled`.
- A session that closes or dies with your test on its devices loses them as ever, and you are told once, whatever it held:
  `Login screen (+1 more) is not on the phones any more: demo-rig ended`, the way a reminder goes out where one would now
  ("Reminders"), else as a macOS notification. Not of a test that another hold or a queued launch serves: the chain's next
  slice goes on with it.

A session keeps the `flowkit-capacity` it started with. One that has run since before 0.52.0 frees an idle holder by the old
rule at each command it runs, and writes `status.json` without these fields. Until you have restarted those sessions, a session
whose devices wait for you keeps a Monitor or a background command open meanwhile: `claude agents` then calls it busy, and no
release's rule takes its devices.

`until` stays your own hold's: a session's hold has no end, and the time it waits for your Start is no end of it. `status`
shows it all on the resource's line, `· ready for you until 15:04: Login screen (+1 more) · part: the sign-in`, and on a queued
launch's `· for you: Login screen`; the reminders push a test that is on the phones ("Reminders" above).

**When a test is ready, and when a device is free** (new in 0.53.0, and not yet stable). An hour is shown only where somebody said it or
the log measured it, as a range, and never as the end (`until`) of a session's hold.

- `Ready-in: <minutes>` in a brief's header says how long from its launch until the tests it serves are on the devices, or, with `For-test: none`,
  until its own check is done and it gives them back. A queued launch counts from its own start, by its brief as it reads then. A word that is
  no whole number of minutes is named on stderr and ignored.
- `ready-about <HH:MM>` is the holder's newer word for the same, once the estimate has moved (`YYYY-MM-DD HH:MM` for more than half a day on).
  Exit 1 where the session holds nothing, while a sitting runs (no hour is kept then), or where no test it serves is still to be put on
  the devices. The next `ready` ends it.
- What is said is good for a while past it: half as long again as it lay ahead (said at 14:00 for 14:40: 14:40 to 15:00). After that it is
  `overdue`, and stays the hour it was.
- A hold for its session's own check ends when that said. One that serves you ends when it is ready plus your part: how long it took before from
  `ready` to your last result, or to the end of the wait for your Start (the middle half of the log's sittings, none before there are three).
  One that says nothing has no hour, nor has a repository's one checkout, which goes with its chain.
- A queued launch starts when what it waits for ends: a device by those hours, a slot by how long the slices of that repository take (the
  middle half again, none before the log has three). The forecast is replayed with every span at its short and at its long end, and the range is
  from the sooner to the later of the two. Behind a hold or a chain whose end nobody knows, a chain that runs longer than most included, there is none; nor for a launch that is held back until
  you are back, one whose tmux server does not run, and any while launches are on hold. The first launch behind a hold that is overdue is overdue
  with it, and what comes after that has no hour.

`status` shows them, `· ready ~14:40 to 15:00 · free ~15:10 to 15:50` on a resource and `· ~15:10 to 15:50` on a queued launch, with
`, overdue` past the end, and `status.json` has `readyAbout` and `endsAbout` on a resource, `startsAbout` and, for a rig, `readyAbout` on a queued
launch: `{from, to, overdue}`, or null. `eta`, and the hour in `QUEUED #2, ~14:52`, stay the plan's one guess ("Waves" below).

**Prepare, and a rig that waits for you** (new in 0.53.0, and not yet stable). A rig is the session that puts a test of yours on
the devices: its brief has the test's `For-test:` line. Until it holds them it waits in the queue, or it is a saved start: a session
a close left behind a step of yours that ends in `Starts: <name>` ("Starting the next session: spawn"), whose brief says whom it
will serve before it is queued (`purpose` and `serves` in `flowkit-start waiting`).

- `prepare <queue>#<item>` is your button on such a test, which an app calls. A rig that waits in the queue goes as
  `flowkit-capacity start` launches it, over the slots and a kind's cap, and what still stands in its way (a device another session
  holds, a hold on launches) is said with exit 11: it starts first once that is gone. Several presses go in the order you made
  them, before what `start` put first. A saved start (the newest that serves the test) is started as `flowkit-start done` does it with the step that holds it, which marks
  that step done, and is next in the queue where it has to wait; one that no open step holds, as `flowkit-start next`. Pressed again it
  keeps its place and tries again; two presses at once start a saved one once. A session runs it only on your word.
- Exit 0 with the hold's line where a session holds devices for the test already. A hold on which it failed counts only where no
  other rig is queued or saved for it, and one whose session was told that you did not start, and gives the devices back, not at all.
  Exit 3 where no rig is queued or saved: somebody has to write one. A rig whose brief has no `Needs:` line is known here once it takes the devices.
- For a saved start, as `flowkit-start` answers them: 12 while you are marked away, 13 above `xhigh` until `--confirm <model>/<effort>` says
  your yes, 15 while a launch hold is set (nothing is kept of the press). Exit 1 for any other reason, which the line says: uncommitted changes where it
  would run, a start the launch queue gave up (the step that left says what to clear), a queue with no such line.
- `prepare <queue>#<item> --undo` takes the press back while its rig still waits: the launch stands where it stood, and a saved start
  leaves the queue, waits for its start again and its step is open again; a test the press had ended the putting off of is put off again,
  unless `defer` said something of it since the press.
  Exit 1 once the rig has started. A rig that serves several tests has one press, and one undo.
- **A rig does not start while you are away** (the away flag, from the moment it is set) or out and reachable (`awake`): it
  would put a test on the devices for nobody. It is held back until you are back, whoever launched it, a watch and a chain's own next slice included, and
  whatever is free: the gate queues it (`QUEUED #2 · id=8 · held back until you are back`, with no hour), and `start` and `prepare`
  say so with exit 11. Nobody behind it waits for it: other launches pass it and take the devices it needs, a closing session hands them to its own
  next slice, and a free one it needs is stopped as if nobody waited. Once you are back it goes in its turn. Your own press on Prepare, from
  outside a session, since the awake flag was set passes that flag, which nothing but `back` and 12 hours clears; it does not pass the away flag.
- Not held back: a launch whose brief says `For-test: none` or nothing (a next slice that goes on with its closer's tests
  too), and a next slice that takes over devices on which its closer has one of its tests staged for you or under test.
- `defer <queue>#<item> --until <time>` holds the test's rig back the same way until then, your "not now"; one test put off holds a
  rig that serves several. It takes no device from a session that has it. `defer --undo` or `prepare` ends it; a rig you had
  pressed keeps its place for then.

`status.json` has it on a queued launch: `held` (`away`, `snoozed` or null), `held_until` (when it is no longer put off), `pressed` (when you pressed) and
`place` (its place in the whole line), and `eta` is null while nobody can say. A session keeps the `flowkit-capacity` it started with: one that runs since before 0.53.0 leaves a
launch alone that is held back (its entry has a `retry` a day on, which the next drain takes off), and writes `status.json` without
these fields until you have restarted it.

**The gate.** Every story launch through `flowkit-spawn` (`--single` excepted) asks it first,
after the refusals and before anything is typed:

- A launch that opens a **new chain** while the machine's slots, or its repo's, are all used, or
  while `claude agents` does not answer, is not launched but queued: `flowkit-spawn` prints
  `QUEUED #<position>, ~<HH:MM> · id=<id> · <why>` (no hour while it is held back until you are back), writes `> queued <name> · …` into the story
  file and exits 11. The position is its place in the whole line, as `status` numbers it (since
  0.34.0 a priority launch goes ahead of the rest); the time is the waves forecast's (below). `--over-cap` launches it anyway,
  logged as `over-cap`.
- A launch the gate let through that then could not start is queued the same way, whatever the
  room: one that waited 60 seconds behind another launch of its story, and one whose typed line
  never ran and was taken back ("Starting the next session: spawn"). Its entry is tried 5 minutes
  on and counts as tried once.
- A chain's **own next slice** never waits for a slot: the launching session belongs to the same
  story (or, named in no story file, runs in the tree the launch goes to: a first slice started by
  hand). A coordinator's or a reporter's launch is always a new chain, as is a launch of another
  story. A launch into a tree that already holds a counted chain of its story (a review beside the
  next slice) needs no slot either.
- The prompt's header (the lines before its first blank one) may carry `Needs: simulator, backend`,
  `Left: 2` (slices left after this one, for ETAs), `Kind: implementation` (what the chain
  counts, "Slots by weight" above), `For-test:` lines ("Whose test a device is held for" above) and `Ready-in: 40` ("When a test is
  ready" above). What `Needs:` names is taken all or none
  for the launch, before anything waits; a name no section declares is ignored with one stderr
  line. A continuation's closer hands over what it holds only when every need is free at once;
  otherwise it gives back everything it holds and the launch is queued holding nothing, so two
  closers crossing over a simulator and a backend never wait on each other.
- The queue keeps its order: a watch's launches, those `start` put first, priority, the rest,
  each oldest first ("Priority, and what passes in the queue" below). A launch never passes an
  earlier one that waits for a resource it needs too; since 0.34.0 it passes one that waits for a
  slot when it fits itself, until that one has waited `wait_minutes`, and since 0.36.0 one that
  waits for a slot wants none of its needs until it has room. `flowkit-capacity start`
  puts a launch first in line, behind a watch's launches, and over the cap; a chain's next slice
  whose closer holds a resource such a launch needs is queued behind it, as behind a watch's launch.
- A launch that waits in the queue already is not made twice: one whose story and name, or whose
  prompt file, a waiting entry has is refused, `already queued as id=<n> (#<position>, ~<HH:MM>):
  flowkit-capacity start <n> launches it now`, and `flowkit-spawn` exits 19 with that line
  (`--json`: refused `queued`). A watch's launch and one the gate let through that then could not
  start are not refused.
- While the restart hold is set ("Before a restart" below), and new in 0.41.0 after a restart while
  the sessions from before it are not back ("After a restart"), every launch is queued, a chain's own
  next slice and a watch's launch too, with why `restart hold`.
- A launch a watch makes (`flowkit-spawn --from-watch <watch>`: a red pipeline's fix slice, an
  on-green prompt) is never the calling session's own next slice. It never waits for a slot, since
  its story's slot went back when the last slice closed (logged `over-cap`); it waits for its
  needs like any other, goes first when the queue drains, and a chain's next slice whose closer
  holds a resource the fix waits for (the one checkout) is queued behind it.
- The launch's holds go to the new session once `flowkit-spawn` prints `SPAWNED`, and back on any
  other exit (a refusal, a failed start, a kill: an EXIT trap, and the `launching/` marker goes
  with the pid). Every story launch writes `> launched <name> · <time> · by <who>` into the
  story file, which is what makes the new session count before its first close; `<who>` (new in 0.25.0, not
  yet stable) is the session the launch ran in, `<name> (<session id>)`, or `you` from outside one,
  and a queued launch keeps it in its queue entry for the drain.

**Priority, and what passes in the queue** (new in 0.34.0). The queue has two groups, priority
and the rest, and a launch that fits starts ahead of one that waits for slots:

- The drain takes a watch's launches first, then those `start` put first, then the priority
  ones, then the rest; inside each, the oldest first. A launch is priority when its tree, or its
  repository's main checkout, lies in a folder a `priority =` line names (the folder or below it;
  any number of lines, above the first section, `~` for your home folder), whoever launched it.
  `flowkit-spawn --priority on|off` at a launch wins over the folder, and `flowkit-capacity
  priority <id|name> on|off` changes a launch that waits. A launch of the rest that has waited
  `wait_minutes` (120 unless the file sets another) joins priority, in its launch order, so
  nothing waits without end while work keeps coming; a launch set `off` joins too. The wait counts
  from when it was queued, a restart hold, a load hold or a wait for a tmux server included, so
  after a long hold the launches queued before it are all priority, in launch order.
  `wait_minutes = 0` puts every launch in one line in launch order that nobody passes for a slot,
  as before, and a launch that waits for slots wants none of its needs (new in 0.36.0).
- A launch that fits starts ahead of earlier ones that wait for slots, the machine's or its
  repo's, whatever their group: a light one starts while a heavier one waits for room, a light
  launch of the rest beside a priority one too, inside the slots, never over them. Once a launch
  has waited `wait_minutes` and still waits for slots, nobody passes it: every later launch that
  needs a slot waits behind it, as all of them did before. That ends the passing, not the wait:
  the chains that started meanwhile run their next slices, which never wait for a slot, so it
  still waits for them to end, as a launch always waited for the chains already running.
  Resources keep their rule: a launch never passes an earlier one that has room and waits for a
  resource it needs too, and such a one wants every need on its `Needs:` line. With the slots
  full, everything that needs one waits, or starts on `flowkit-capacity start`.
- A launch that waits for slots wants none of its needs until it has room, whatever its wait
  (new in 0.36.0). A launch that fits, or a chain's next slice that needs no slot, takes them
  meanwhile, so a repository's one checkout no longer sits free behind a launch that waits for
  room. Once that launch has room it wants them again, and waits for the chain that took one.
- Priority changes the order only: it stops nothing that runs, keeps no slot back and lifts no
  cap. A chain's next slice still takes over what its closer holds, the one checkout of a
  `checkouts = 1` repository included, so a priority launch that needs it waits for that chain.
  A next slice that had to wait in the queue (its closer gave back what it held, since something
  it needs was busy) waits in its group like any other launch.
- A coordinator passes `--priority` or runs `flowkit-capacity priority` only on your explicit
  word ("make X priority", "X can wait"); otherwise the folder decides.
- New in 0.46.0, and not yet stable: your mark on a task. "Make X priority" was a mark on a
  launch that waits, and nothing of it stayed once the launch ran. Now it is the task's:
  `flowkit-capacity priority --story <slug> on|off` marks the task whether it runs or waits, by
  appending `> priority on · <time> · by <who>` (`off` for off; `<who>` as on a `> launched` line)
  to the story's file and giving each of the task's waiting launches the mark `priority <id> on|off`
  gives one. `flowkit-capacity priority <id|name> on|off` writes its launch's task's line too, and
  so does `flowkit-spawn --priority on|off`; each moves that one launch, and the task's other
  waiting launches keep their place until `priority --story` marks them. A launch into a task
  whose last such line stands, with no `--priority` of its own, is queued with it: `on` among the
  priority ones, `off` among the rest, over its folder's word. The mark ends with the task: a
  final report (not one asked early) after its line ends it, and a later launch carries none until
  a new line.
  A `priority =` folder marks no task. The board's export gives it as each story's
  `markedPriority`, so that an app can tell what you called priority in your own words.
- `status` numbers the queued launches in the drain's order, the whole line, and names the group
  of one that is not of the rest: `queue watch #1`, `queue first #2`, `queue priority #3`,
  `queue #4`; a line of the rest ends with when it joins priority, `· priority from 16:05`.
  `status.json` and the board's export carry the group as `group`.

**The queue drains itself.** `capacity.py drain` launches, under the lock and in line (a
watch's launches, then those `start` put first, then priority, then the rest, each oldest first),
every queued launch whose slot and needs are free, unless a load hold or the restart hold is set
(after a restart too),
as a detached `flowkit-spawn --from-queue <id>` with the arguments it was queued with (where it was
to launch included, as `--target`; output in `capacity/launched/<id>.log`), and who launched it and
what its task is for (`--about`), which its entry keeps for the story's lines. It runs on every
recorded close (`handoff.py record`, which counts the closing session as gone though it is still
busy), every release, every launch that ends, and the tick (`flowkit-tick`, detached, at
most every `FLOWKIT_CAPACITY_POLL` seconds, 15 by default). An empty queue costs one directory
read, unless a restart hold is set: then the tick's drain runs to remove it once the machine has
booted again. With the background driver, no timer and no tmux there is no tick: the queue drains
on those events only.

**A queued launch that fails is queued again.** A drained `flowkit-spawn` that ends with no session
(a refusal such as uncommitted changes in the tree, a tmux window it could not open, a process
that died) puts its entry back under its id, so it keeps its place: tried again 5 minutes on,
the first line that try printed as its `why` (`launch failed: …`), logged as `requeue`, and at the
first failure a `> launch failed <name> · … · queued again` line in the story file. After 6 failed
tries it leaves the queue (`give-up`) and a notification tells you. New in 0.49.0, and not yet stable:
its start is then yours again, behind a to-do ("A to-do that holds a start"), in a section the queue
writes into the story file once its lock is free. The section stands under the queue's own name for the
launch, `queue-<id>`, with a `Watch:` line as a watch's has, so nothing takes it for the session's close:

```
## queue-12 · 2026-12-19 08:10
Watch: demo-s2 not started after 6 tries 08:10
Next: pending demo-s2
Prompt: /Users/me/.claude/spawned/demo-s2.md — launch: cd /Users/me/shop && claude -n demo-s2 "$(cat /Users/me/.claude/spawned/demo-s2.md)"
Waits: the launch queue gave it up after 6 tries: repo has uncommitted changes; commit them first (or --force)
DONE - nothing new
FOR ME - Look at why demo-s2 does not start: repo has uncommitted changes.
   What happened: the launch queue tried demo-s2 6 times, 5 minutes apart, and no session came up; the last try said: repo has uncommitted changes; commit them first (or --force).
   Why you: the queue gives a launch up after that, and what stops this one it cannot clear.
   What to do: clear that in `/Users/me/shop`; once demo-s2 may start, mark this done; if it is not wanted any more, run `flowkit-start discard demo-s2` first.
   What to expect: demo-s2 starts once this is marked done; where it still cannot start, you are told why.
   Starts: demo-s2
OPEN - demo-s2 has not started: repo has uncommitted changes; commit them first (or --force)
LEFT - see the close that launched demo-s2
```

(Before, the story file said to launch it by hand.) A launch whose tmux session is not there and may not be made yet (see
[Workspaces](#workspaces)) is no failed try either: its entry stays queued with `waits` (`restore`
or `server`) and the reason as its `why`, logged as `wait`, looked at again 5 minutes on for as
long as it takes, and the story file gets one `> queued` line per thing waited for. A drained
launch refused because a session of its name runs already (exit 4) is no
failure: the session it was queued for is there, so its entry goes and what it held is that
session's.

New in 0.19.0: a drained launch never leaves the queue before its session is up. The drain marks
its entry in flight (`flight`, with the pid of its `flowkit-spawn`) instead of deleting it; the
entry goes once that `flowkit-spawn` has printed `SPAWNED`, and waits again when it ends any other
way: at its own give-back, or, when it died without one, at the next look at the queue that finds
its pid gone. A launch in flight is not started twice and nothing waits behind it. What the
give-back says follows the launch's own output in `capacity/launched/<id>.log`, and a give-back
that finds the entry gone from the queue, with nothing to put back, writes `> launch lost <name> ·
<time> · <why>` into the story file: that one is yours to launch by hand. A launch the gate let
through that then could not start joins the queue too (see "The gate"), and a drained launch
refused because a session of its name runs already counts as launched, no longer as a failed try.

**Before a restart.** `flowkit-capacity restart-check` says what a restart of this machine costs now
and what to wait for or to do first, and writes nothing: no status.json, no log line, no cache (but the
answer of a restore check and those of the logins, below). What is over (a dead `launching/` marker,
an in-flight entry whose `flowkit-spawn` is gone, a lease that ended) is left out as it is read, and
so is the session that asks. New in 0.57.0, and not yet stable: its first line is the cost (it was the
verdict, `Restart: safe now` or `Restart: after …, about HH:MM`):

| First line | `cost.level` | Means |
|---|---|---|
| `Restart: nothing is lost` | `none` | nobody is cut off, and every session comes back by itself |
| `Restart: 3 sessions are cut off and carry on by themselves (a, b, c)` | `cut` | in the middle of a turn, in a tmux pane, that a restore brings back: your `restore_cmd`, which should tell each to carry on, or flowkit's own way, which does, where it knows how the session was started ("After a restart") |
| `Restart: real work is lost: "Run the E2E suite", 40 minutes in, would have to start over (demo-s2), and 2 more` | `work` | a command, an agent or a workflow that has run for 10 minutes; a launch on its way that is in no queue; devices staged for your test |
| `Restart: not known (claude agents did not answer)` | `unknown` | ask again; also when `ps` did not answer |

A sentence goes on with what else applies: `; 1 loses its open question (d)`, `; 2 need you after it
(e, f)`, `; 2 commands under 10 minutes old start over`. The verdict is the exit code:

| Exit | Means |
|---|---|
| 0 | nothing to wait for, nothing to do first. It never promised that no command starts over: a script reads `cost.level` in `--json` |
| 20 | a wait or a step below stands |
| 21 | `claude agents` did not answer; the lines that need none follow |

Then one line for each finding, each once: `wait · …` (it ends first), `step · …` (yours to do
first) or `note · …` (what the restart costs); and last, new in 0.57.0, `reason · …` for each reason why a
restart is needed ("Why one is needed", below):

| Finding | Line |
|---|---|
| a story's slice busy | wait: `<name> closes about HH:MM`, its latest start plus its repo's median slice (`slice_minutes` until the log has three), now + 10 minutes once that is past; without the restart hold also the step `a slice's close starts the next one: hold launches first (flowkit-capacity restart-hold on)` |
| another session busy | wait: `<name> finishes its turn, about HH:MM`, now + 10 minutes |
| a launch on its way | wait: `<name>'s launch: its slice closes about HH:MM`; a `flowkit-spawn` with no marker yet (asleep in the load hold, a one-off): `<name>'s launch, about HH:MM: …, and a reboot loses it` |
| your test hold | step: `release your test hold (<resources>): flowkit-capacity release --for me` |
| a session waiting on you | note: `<name> waits on you: its open prompt is lost; answer it first if it matters` |
| a coordinator or a reporter busy | note: `<name> is cut off mid-turn; the restore tells it to carry on` |
| a resource a session holds | note: `<resource> (held by <name>) stops: what runs on it does not come back` |
| background work open | what the session started since its process started and has not ended, read from its transcript. Monitors, crons and wakeups are a note, `<name>: 2 Monitors, 1 cron stop; the restore tells it to re-arm them`. An agent (a forked skill, one a message took up again) and a workflow start over: `<name>: the agent "Review the diff", 12 minutes in, would have to start over`. A session busy with such work alone, its last turn ended, waits for nothing else |
| a command that works (new in 0.57.0) | note: `<name>: "Run the E2E suite", 40 minutes in, would have to start over`; the session's own or a subagent's, in the foreground or not |
| a command that waits or serves (new in 0.57.0) | note: `<name>: "Start Metro", 48 minutes old, stops (it uses next to no CPU: a wait, a server, or work done elsewhere)`: work in a container, on another machine or in a build daemon looks the same from here, so its title and age are there to judge by |
| a login (new in 0.57.0) | note: `the login of 7 sessions expired at 20:14: type /login in one of them (<name>) before the restart`, `is out` where Claude Code gives no time, `expires at …` from 12 hours before |
| macOS (new in 0.57.0) | note: `files under /private/tmp go with a restart, every session's scratchpad among them` |
| a session in no pane | note: an interactive one is not in the tmux restore; a background one says how to take it up again, `cd <folder> && claude --bg --resume <id>`. Reporters are left out |
| open watches, queued launches | note: they go on after login, once the tick runs and, with `driver=tmux`, a tmux server is up |
| tmux's save (new in 0.31.0) | what `capacity.conf`'s `restore_check =` answers: exit 0, the save holds, each line it prints a note; exit 1, it does not, each line a step (`tmux's save does not hold (restore_check): save it first` when it prints none); anything else a step `the restore check failed: <why>` (its exit code and last stderr line, or `it did not answer in 10 s`). Without the key one note: `tmux's save is not checked: capacity.conf names no restore_check` |

New in 0.31.0: the restore check runs from your home folder with `FLOWKIT_OWN_COMMAND=restore_check`
in its environment, and a `restart-check` run under that variable runs none (a check of yours that
asks `restart-check` itself gets the note `restore_check: not run (called from restore_check)`). Its
whole process group goes after 10 seconds, and its answer is kept for a minute in
`~/.claude/capacity/restore-check.json`, so a page that asks
again and again runs it once a minute. In `--json` each of its reasons has `from: "restore"`, and all
of them are machine-wide, in `notes`.

New in 0.57.0, how the cost is read. **What works.** Claude Code runs a command as a shell, a child of
the session's process. A command works when its process tree used a CPU second or more for each minute
of its age, its first minute a whole one: a test run or a build does (2 to 50), a wait or a dev server
does not (0.01 to 0.3). Its children that ended count too, read from the kernel, since `ps` leaves them
out and a suite that runs a process per module then looks idle. A loop that looks every few seconds may
pass for work. **What it is called.** The shell's stdout is `…/tasks/<id>.output`, and `<id>` is the
task of the call in the transcript; a call in the foreground is the one with no result yet whose text
the shell runs; a subagent's are in `<session>/subagents/`. The title is the call's description, else the
command's first 60 characters, else `a command`. A Monitor's shell writes to a pipe: it is never lost,
since the restore has it armed again. **Who asks.** Of the session that asks its turn is left out; what it
runs counts, but for the command `restart-check` itself runs in. **Who needs you after it**: a session
in the background, in no tmux pane, that no restore brings back, or on a login that is out; a
reporter for its login alone, since its story's next launch starts one.

**The logins.** A session's start keeps its `CLAUDE_CONFIG_DIR` (`config` in `flowkit/sessions.json`), and
each login the sessions run on is asked once, `claude auth status --json`, of which `loggedIn` and
`loginExpiresAt` alone are read and kept, in `~/.claude/capacity/login-check.json`: for ten minutes, for one
when it says out, soon out or nothing, so that a `/login` shows. `loggedIn` false counts as out only where
the login's account file names an account: it is false too for an API key that the asking process does
not have. Of a session that started before 0.57.0, or outside tmux, nothing is claimed. A login moves
neither the verdict nor the exit code.

**Why one is needed** (new in 0.57.0). The tick looks at a boot's first pass and every ten minutes after, and keeps what
it found in `~/.claude/capacity/restart-reasons.json`; `restart-check` reads it, a line each, `reason · macOS 27.3.1
waits in Software Update`. flowkit's own reason is an update of the system: on macOS each that waits in Software Update
and is newer than what runs, never another program's; on Linux `/var/run/reboot-required`. The others are yours: each
line that `capacity.conf`'s `reason_cmd` prints at exit 0 (network buffers, memory, whatever wears this machine out). A
command that fails claims nothing and leaves a line in `capacity/log.jsonl`. A reason moves neither the verdict nor the
exit code, one from before the last boot counts for nothing, and without a tick there is none.

`cost` in `--json` is `{level, text, cut, lost, byHand}`; `text` is the first line without `Restart: `, and
`notes` starts with the same sentence, `from: "cost"` (a login's note has `from: "login"`).

`--json` prints the same as data, new and not yet stable (`docs/extending.md`, "Before a
restart").

A running chain never sits still: every close starts the next slice. `flowkit-capacity
restart-hold on` makes every launch wait for the restart. While `~/.claude/capacity/restart-hold`
(the time and who set it) is younger than the last boot (`sysctl kern.boottime` on macOS,
`/proc/stat` on Linux), the gate queues every launch, a chain's next slice and a watch's launch
too, with why `restart hold`; the drain starts none, and `start` says it waits for the hold. So
"after" ends once the slices running now have closed, and their successors wait in the queue, a
file that outlives the reboot. The hold's own file does not: once the machine has booted again it
counts no more, and a tick removes it as soon as the boot's first pass has read it (logged `restart-hold` void). New in 0.41.0: with a
`restore_cmd`, the hold after a restart ("After a restart") takes over at once, so the launches
queued for the restart wait on until the sessions from before it are back, 15 minutes at most;
without one (flowkit's own way holds them only while it is at work), or with none of them missing, the
queue drains as before.
`restart-hold off` lifts it by hand and drains the queue; `on` while a hold is in effect leaves it as
it is, and `flowkit-capacity status` has a line for it until then. Both exit 0, and each change is logged as `restart-hold`. A `--single` launch never meets the
gate, so the hold does not stop it.

**Getting ready** (new in 0.57.0). `flowkit-capacity restart-hold on --minutes 20` is that hold with an end:
it gets this machine ready, and you restart it. Launches wait in the queue at once, and the tick's pass
moves it on, one pass at a time (`restart-hold.lock`), the first as soon as it is set:

- **It saves tmux** by `capacity.conf`'s `save_cmd`, run as `restore_cmd` is ("After a restart"), locale
  included, for 120 seconds at most: at the first pass, once more when it gets ready, for a session in a pane
  that began after the last save, and again a minute after a save that failed. Never while a restore runs or
  sessions from before the last boot are awaited: the save has them.
- **It waits** for every session in the middle of a turn, and for the commands that work, the agents, the
  workflows and the launches in no queue that `restart-check` calls lost, but one that has run for an hour.
  Never for a session at an open question, nor for one whose turn is over while a command of a subagent
  runs on: that command is waited for if it works.
- **It is ready** once nothing is left, or when the 20 minutes are over, whatever still works. A turn that
  begins later does not take that back: the cost, renewed until the end, says it.
- **It ends by itself** `--keep` minutes after the limit (60), when no restart came: launches go on at that
  moment, whoever looks, and the next tick removes the file (logged `expired`).
- **After the restart** the sessions come back by themselves ("After a restart", "Back by itself").

`flowkit-capacity status` says how far it is (`getting ready until 14:52 at most, waits for a-s1`, `ready since
14:40`), and `restart-hold off` lifts it at any time. What is yours to do first (a save that failed, a test
hold of yours, a timer of an older class) is in `steps` and holds nothing back. A session that sets such a hold should end its turn
then, since it waits for that turn too. Where no tick runs it makes its first pass alone, and still
ends at its time. The file's fields, how to read them and `save_cmd`'s exit codes: `docs/extending.md`, "Getting
ready".

**A session that only keeps a watch** (new in 0.37.0). A session whose turn has ended while a
Monitor, a cron or a wakeup of its own runs on is listed by `claude agents` as busy, and nothing
could type into it. The tick's pass, `flowkit-capacity running` (detached, one at a time, every
timed tick), looks at each session in a terminal that `claude agents` calls busy: when Claude Code's
own record of its process (`~/.claude/sessions/<pid>.json`) says `shell`, its turn is over and a
background shell runs; only then is its transcript read, and the record again after (a record that
moved meanwhile gives nothing). What it read is kept by the record's `statusUpdatedAt`, which every
turn and compaction moves, so a quiet session costs one read. The session is free when its open work
is watches alone, one or more, and its process runs no more shells than its Monitors (one `ps` a
pass: a subagent's background command is in no transcript of the session's). The pass writes
`~/.claude/capacity/running.json`; a reader counts the session free with its watches while its record
still says `shell` at that `statusUpdatedAt`, with no transcript read and no time limit on the file.
Free, a coordinator gets `away`'s last call and its second tries ("A last call first"). Nothing else
changes: such a session still counts busy for the slots, `restart-check`, `flowkit-session` and the
tabs; the board keeps it `working`, and its export alone says `idle` with `watches` (the board's
README, "The export").

**After a restart** (new in 0.37.0). The same pass keeps the sessions it saw in a terminal
(`running`, with their tmux pane), and for 10 minutes those that left (`gone`, so a shutdown that
ends them before the last pass loses none). A new boot, told by its id (`kern.bootsessionuuid` on
macOS, `boot_id` on Linux), turns them into `before`, with the old `before` sessions not back yet
carried on; `back` holds those seen since, by their id, else by the same name and folder (one
started afresh in its place). A pass that cannot read the boot id or the sessions writes nothing
(new in 0.41.0: but a new boot's turn, which it writes with nobody known live), and a reader that
finds the file of an older boot turns it itself. Missing is `before` less `back`, less the sessions
live now, less those whose close is recorded (a `Session: <id>` line: they ended on purpose), each
for 24 hours after the boot (new in 0.59.0, or after an empty start since, below); `restorable` when a tmux pane was recorded. New in 0.41.0, the turn
notes when it ran (`before.turned`: the tick's first pass of the boot), marks each session it
carries on from an older `before` (`carried`: it did not run just before this boot), and gives
every session its `role` by `restart-check`'s rule: `reporter` (a name ending `-report`),
`coordinator`, `slice` (a story file names it; `story` is that story) or `one-off`; `story` is null
but for a slice, and both are null in a turn of 0.37.0. New in 0.57.0, it notes whether you had got
ready for this restart (`before.prepared`): a restart hold with `--minutes` stood at the last pass before
the boot, set in that boot, and your last login at the screen before it ended in order, by macOS's own
record (`last -y`: a time or `shutdown`, not `crash`), or the system has another build now (an update
starts that record anew). What cannot be read is a no, as on Linux, whose record says no such thing.

**Back by itself** (new in 0.57.0). After a restart you got ready for the same pass starts `restore`, below,
with nobody pressing: once, a tick or two after the login, or as soon as `claude agents` answers, for 15
minutes after the boot's first pass. Any run of this boot counts, yours too, so one preparation is one run:
a Mac that goes down while the sessions come back leaves the next boot to you, as a crash does and a
restart you did not get ready for. Such a run has more time, since at a login all is slower: 300 seconds for
your command, then the wait until 60 seconds pass with nobody new, 300 at most (flowkit's own way begins no further session after 300 seconds, pressed or not). It waits for the sessions
after an exit 75 too: a restore of your terminal's own was first then, and brings them. When all are back it is
`done`, else it stays `declined`, with nobody `tried`, and launches wait on. What goes wrong is in
`restore.json` and never tried again: you press. Nothing starts by itself where nothing restores (a
`tmux_cmd` and no `restore_cmd`), nor while
launchd runs the timer in the class the setup wrote before 0.57.0 ("The tick"): getting ready has a step for
that.

**Launches wait for them** (new in 0.41.0). With a `restore_cmd` set, a restart holds every launch
while a session that ran in a tmux pane just before it is missing (a `carried` one aside), as the
restart hold does: the gate queues it, a chain's next slice and a watch's launch too, with why
`restart hold`, the drain starts none, and `start` says so and exits 11. It ends once they are back,
once a restore of this boot has ended (one that was `declined` does not count: it restored
nothing), 15 minutes after the tick's first pass of the boot, or at `flowkit-capacity restart-hold
off`, which lifts it for the rest of that boot (every `off` writes the time, who ran it and the
boot's id into `~/.claude/capacity/restart-hold-off`). Nothing writes the hold: each gate, drain,
`start` and `status` works it out from the files and `claude agents`. Before the boot's first pass
has written the file, a reader turns it itself and holds once the tick has started a pass in this
boot, until 15 minutes after the boot at most (a pass that never writes the file holds no longer);
without a tick (no timer, no tmux status line), or with the boot's id or time unknown, nothing holds.
`flowkit-capacity status` has one line for it, `restart hold · after the restart · every launch
waits in the queue until a-s1, b-s1 are back, a restore has run, or 10:15 · flowkit-capacity
restart-hold off lifts it`, and no queued time it or the gate shows is earlier than its end;
`status.json` holds none of it. A session you quit by hand in the 10 minutes before the restart is
missing too: a restore, `restart-hold off` or the 15 minutes end that wait. Without a `restore_cmd` nobody
may ever ask for them, so launches wait only while flowkit's own way is at work, from its start, for 15
minutes at most.

`flowkit-capacity restore` brings them back: by flowkit's own way (below), or, where you wrote one, by
`capacity.conf`'s `restore_cmd` (yours; the command, an executable or a shell line with absolute paths,
not a shell function). A detached worker runs either. It runs your command from your home folder, with
no terminal, its output to files and its own process waited for (a tmux server it starts holds nothing
of ours open), its process group gone after 120 seconds. Its environment, and that of a tmux server
flowkit's own way starts, comes from an allowlist, since a tmux server hands its environment to every
pane and every later launch there: `HOME`, `USER`, `LOGNAME`, `SHELL`, `TMPDIR`, `TMUX_TMPDIR`,
`SSH_AUTH_SOCK`, `TZ`, `CLAUDE_CONFIG_DIR`, every `XDG_` and `LC_` name, `LANG`, and a `PATH` with
`~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin` first and the plugins' own bin folders taken
out; on macOS with none of `LANG`, `LC_ALL` and `LC_CTYPE`, `LANG` is your region's UTF-8 locale, as
Terminal sets it. Then it waits for the restorable missing sessions to be listed, each at two looks
in a row (3 seconds apart), until all are back or 30 seconds pass with none new, 120 at most; those
that did not come back are `tried`. New in 0.57.0, it then asks `claude auth status` for the login of each that
did, one question a login ("Before a restart" has how a login is known), and the tick asks one that is
out again once a minute until it is not: seven sessions back at an expired login are back, and do nothing.
The run is kept in `~/.claude/capacity/restore.json`, written
`running` before the worker starts and `done` by it; a run is refused while its worker lives
(`restore.lock`). It runs nothing when no missing session is restorable. New in 0.41.0: a
`restore_cmd` that restored nothing here (a tmux server runs already, say) exits 75 (`EX_TEMPFAIL`),
on purpose only; the run is then `declined`: nobody is waited for or marked `tried`, and the board
shows the command's last line.

**flowkit's own way** (new in 0.61.0, and not yet stable). Without a `restore_cmd` flowkit brings the
sessions back itself, so you have nothing to write. *What comes back:* every missing session that ran in a
tmux pane, in its folder, in a tab like the one its launch got, on the tmux server it was on (started where
none runs), with the flags, model and effort it had, and, for one flowkit launched, what `handoff.conf`
switches off (`remote_control`, `git_push`). One cut off in the middle of a turn is told so and carries on;
one that had a Monitor, wakeup, command, agent or workflow running is told to start what it still needs (a
cron comes back by itself); one that waited for your answer asks again; one that stood at its prompt is
taken up without a turn, which costs nothing. Where a session started since the restart works in the same
folder, it is taken up without a word, and waits for yours. *What does not come back:* a session in no tmux
pane or in the background; one put aside by an empty start, until `--beside`; one whose close is recorded;
and one whose start cannot be given again: it was never noted (it began after the last pass), it has said
nothing yet, it has a flag flowkit does not know, its folder, its `claude` or a file its command line names
is gone, its `--settings` is a file that `handoff.conf`'s lines cannot go into, or the new pane's shell lacks
a variable that picked its account (that one's `why` says that its `claude` exited at its start, and its pane
names the variable). The run says which and why (`why`, below), and `claude --resume <id>` in
its folder takes the conversation up. *Started by hand:* it comes back as it was started,
with its own flags and nothing of `handoff.conf`, and stays yours: never counted as one flowkit launched.
*What is kept:* once a minute the tick's pass notes how each session in a tmux pane was started, in
`~/.claude/flowkit/lines.json`, which you alone can read, since a command line can hold a key: its flags
(never the prompt), model, effort, `claude`, config folder, the names (never the values) of the variables
that pick an account, the tmux server, and whose it is. It stays while the session runs, 10 minutes after
it left, and after a restart for as long as the session is looked for. Without a tick nothing is noted.
*It is off* where `capacity.conf` names a `restore_cmd` or `handoff.conf` a `tmux_cmd` (what starts your
tmux may restore sessions of its own, and two at once would run one twice): no file is kept then.
`/handoff:setup remove` deletes the file, and so does `flowkit-start setup remove`, which first ends a run
at work.

**The day after an empty start** (new in 0.59.0, and not yet stable). You may rather begin afresh after a restart: `flowkit-start
tmux <workspace> --fresh` ("Starting from a program") starts an empty tmux server. The sessions from before the restart that are
still missing are not lost by it: they are put aside (`aside` in `before.sessions`) and looked for until 24 hours after that
start, where the others are looked for until 24 hours after the boot. The same holds for every server flowkit starts
itself. A plain `restore`, pressed or by itself, neither waits for them nor tries them; with nobody else
missing it names them and the way back, `flowkit-capacity restore --beside`, which opens a window for each
beside the sessions that run. A `restore_cmd` is handed their ids, a blank between two, in
`FLOWKIT_RESTORE_IDS`. It takes the variable out of its environment before it starts a tmux server, whose
panes would all keep it. A `restore_cmd` that does not know the variable exits 75 when a server runs:
`declined`, nobody tried. After the day each conversation is still
there, `claude --resume` in its folder. A new session with an old one's name and folder stands for it, so that one is
not offered again.

| Exit | `result` | Means |
|---|---|---|
| 0 | `done`, `nothing`, `started` | all back; nothing to bring back; `--detach`: the worker has its job, `restore.json` says how it went |
| 22 | `partly` | not all came back: the rest are `tried` |
| 23 | `refused` | not run, `why`: `no-command` (nothing restores: a `tmux_cmd` and no `restore_cmd`), `running` (a run is at work), `unknown` (`claude agents` did not answer) |
| 24 | `unknown` | `claude agents` did not answer at the end, or the worker ended with no result |
| 25 | `declined` | new in 0.41.0: `restore_cmd` exited 75, it restored nothing here; nobody is tried |

`--json` prints one object always: `version`, `result`, `why` (with `refused`, else null), new in 0.57.0
`by` (`press`, or `prepared` for a run that began by itself), new in 0.61.0 `way` (`command` or `flowkit`, what the run is by;
null where nothing ran), `state`, `pid`, `bootId`, `started`, `ended`, `sessions` and `ran` (`code`, `why`, `lines`: what the command
did, or null before it ran; new in 0.41.0, `said`: the last line it printed, its errors' first when it
exited other than 0, else its output's first, from the whole of each, with terminal sequences and control
characters taken out, cut to 200 characters, null for none). A session is `id`, `name` (else its
folder, else the start of its id), `cwd`, `pane`, `restorable`, `tried`, new in 0.61.0 `why` (flowkit's own way's sentence for one it
did not bring back, else null), new in 0.59.0 `aside` (true or false), new in 0.41.0 `role` and
`story` (as `before` has them), and once back `as` (the id it runs as, when that is another), `status`
and, new in 0.57.0, `login` (`ok`, `out`, or null where it is not known). A reader of `restore.json` takes `state: running` only while its `pid` lives and its
`bootId` is this boot's: else that run ended with no result. Without `--json` the first line says how
it went (`Restore: 2 of 3 came back`; `Restore: declined: <what it said>`), then who came back, who of
them needs a `/login`, who did not, who ran in no tmux pane, and what the command said or, of flowkit's own way, why each stayed; with nothing to bring back, who
was put aside.

**Waves.** `waves` and every queued ETA replay the drain's rules forward in time: the running
chains end after their current slice and the `Left:` count of their latest launch, the queue goes
first, then the batch in order; a new chain waits for a slot (for room for its weight, each running
chain at the weight it counts now), every item for all its needs at once and for its kind's cap,
in the drain's order at each moment (a launch of the rest joins priority once it has waited
`wait_minutes`, and an item in a `priority` folder is priority); a launch that fits passes an
earlier one that waits for a slot until that one has waited `wait_minutes`, and nobody passes an
earlier one that wants the same resource; one that waits for a slot wants none (new in
0.36.0). A slice lasts its repo's
median from the log (from a slice's launch to its own gate call for the next one, the minutes that
call sat in a load hold taken off, spans over 12 hours left out), or `slice_minutes` until a repo
has three spans. A running slice already past its median is given ten minutes yet. Every time is
printed with `~`: it is a forecast. An item that needs no resource is `shed`: a coordinator gives
it a chain of its own. The plan line reads

```
Plan: 1 of 3 now (a) · 1 queued (c ~16:40) · 1 shed (b) · slots 3/3 · 1 wait on your testing
```

the last part counting the story's test-queue lines whose stage is `ready` or `testing`, less those whose
gate starts `merges on green`. With a `cap` line the slots are followed by the chains of its kind
once what starts now has started, `slots 3/3 · cap test 1/2`. With `--write`, every item that does not start now gets a
test-queue line (`queued, wave 2, needs simulator`, its ready time) tied to its launch name.

**The test queue's fields.** A line is `item · MR · device · state · ETA`; a sixth field and on
are notes, kept as written whatever `testq set` changes. New in 0.35.0, and not yet stable: the **state**
starts with one fixed word, its **stage**, and any words after it are free: `building`, `running`,
`queued`, `ready`, `testing`, `fixing`, `passed`, `merged` or `dropped` (`ready to test`, `fixing:
the e2e job failed`). `testq set --state` refuses another first word (exit 2, the line unchanged):
the drain's `running`, the waves' `queued, wave 2` and a watch's `building`, `ready to test` and
`fixing` are in the set. A line written by hand with another word stays as it is and has no stage.
At every change of stage `testq set` writes a field of its own, `Since: <YYYY-MM-DD HH:MM>`, when
the line turned what it is now (from `ready` to `testing` is no change), so a reader orders the
ready lines by when they turned ready and says how old a line still `building` is. The **MR** is a
full link (`--mr https://gitlab.com/g/p/-/merge_requests/93`): the poller asks the forge about it
(a merged one turns `merged`, "A request no watch looks at" under "Watches"). A bare `!93` is kept
and asked about only where the story's sections name one request of that number (the story of the
item's first word, else the queue's), and a watch that moves the line writes its full link over it. A line **waits on you** while its stage is `ready` or `testing` and its gate
does not start `merges on green`, whatever its task's state (up to 0.34.0, while its state said `to
test`): the reminders, the plan line and the board's `yours` count those. The **gate** is what the item waits for
between a green pipeline and its merge: a whole field that starts `Gate:`, set with `testq set
<item> --gate "<text>"` (an empty text removes it). The first such field after the item counts; a
second one stays a note, and "held at the gate" inside a sentence is no gate. The text is free and
flowkit knows three rules about it: a gate that starts `merges on green` waits on nobody, any other
(and a line without one) waits on you once its stage is `ready` or `testing`; `device` anywhere in
it makes it a device test; and one whose words say `after the release`, `after release`, `after the
next release`, `after the merge`, `after merge`, `after the deploy`, `after deploy`, `after
deployment`, `QA on develop` or `QA on staging` waits for something after the merge: a To Do page
counts such a line as yours once its request has merged (the board's `afterMerge` and `request`; the
reminders and the plan line count it by its stage alone), and a merge does not end it (new in 0.35.0, not yet stable). Which gates a repository has is the repository's to say, in its
`CLAUDE.local.md` or `CLAUDE.md`; a coordinator reads them there at planning (the `coordinate`
plugin, `/coordinate:start`).

**The audit hook.** A `PreToolUse` hook on Bash (`capacity.py audit`) logs `audit` when a command
matches a resource's `audit` pattern and the session running it does not hold that resource: the
resource, the session, who holds it (or nobody) and the command's first 200 characters. When
nobody holds a resource that has a `stop` line, the match also counts its free minutes from that
command again. It never
denies and prints nothing; with no `capacity.conf`, or no `audit` line, it costs one file check.

**Report.** `flowkit-capacity report --since 7d` reads the log and the transcripts for a window:

- launch holds (launches that sat in a load hold first) and their minutes;
- queued launches, the minutes they waited, the median launch ETA error (the queued line's time
  against the drain) and the median ready ETA error (a test-queue line's first ETA against the
  moment its stage first turns `ready` or `testing`, or, in a log of 0.34.0 or older, its state first says
  `to test`). A wait counts when it ended (its `dequeue`) or while
  its entry is still in the queue, to the window's end; a launch that left the queue by hand
  (its `queue/<id>.json` removed) counts nothing and is told beside them, `1 more left the queue
  by hand`;
- resource waits per resource (queued launches whose reason names it) and their minutes;
- reclaims and over-cap launches;
- idle with a queue: a drain that launched an entry logs `gap`, the time since the drain before it
  (which could not start it), so the gap bounds how long the entry sat startable. Gaps over 10
  minutes count, split by day and by night (22:00 to 08:00, keyed by the evening's date);
- collisions: `audit` lines and `note collision` lines;
- batches: `waves --write` runs, those of 4 items or more;
- watched: the minutes the watches that ended in the window were open, how many they were, and
  the fix slices they started. A watch's own log lines, and the gate's for a launch a watch made,
  are in no other count;
- from the transcripts (`projects/*/*.jsonl` touched in the window): the peak of sessions at once
  and the minutes over the machine's slots (a session counts while it wrote within 30 minutes),
  and per coordinator (a name like `*-coord`, or on a coordination board) per day: its context
  growth (the coordinate plugin's `growth()`, the 24 hours up to that midnight, or to now on the
  last day; it needs that plugin installed beside this one), its compactions, the prompts typed to
  it (Remote Control included; a peer session's message, a hook's text or a task notification is
  not typed) and those asking for status.

It ends with the battle test's pass line: enough batches (3 of 4+), no night idle with a queue over
an hour, median ready ETA error at most 30 minutes, every coordinator day under
`coordinator_growth`, status asks per day at most half the baseline's, no collision. `--baseline`
reads the transcripts and story files only, for a week before the gate ran; save its `--json` and
pass it as `--against` to the battle test's report.

State lives under `${CLAUDE_CONFIG_DIR:-~/.claude}/capacity/`: `resources/<name>.json` (the
leases; new in 0.52.0, one that says whose test it serves has `purpose`, `serves` and, once staged, `phase`, `readyAt`, `readyUntil`, `steps` and
`part`, `askedAt` and `keptAt` once you were asked and kept them, `overAt` once your last result ended a sitting, and after a wait with no Start `unheard`: `since` when, `at` its end, and
`told` once its session was or `why` not yet; new in 0.53.0, `estimate`, the hour its brief or its holder said, `from`, `to` and `at`, when that was said), `launching/<pid>.json` (an in-flight launch, counted while its pid lives), `queue/<id>.json`
(a queued launch: its arguments, prompt, story, tree, needs, left, work, by, queued-at, `waits`
while what it goes to is not there yet, `over_cap` and `first` once `start` marked it, `priority`
(`true` or `false`) once `--priority` or the `priority` command set it, its folder deciding while
it has none, new in 0.53.0 `ready_in`, its brief's `Ready-in:`, `pressed` once you pressed Prepare for it (when, by whom and when last, and what the undo needs) and `held`
with a `retry` a day on while it is held back, and
`flight` from the drain that starts it until its session is up, with its pid and since when), `deferred.json` (new in 0.53.0: the
tests you put off, each with its `queue`, `item`, `until`, `at` and `by`), `log.jsonl`
(one line per take, release, free, reclaim, hold, stop, ready, ready-about, keep, ask, no-start, told, testing, result, over, launch, queue, dequeue, requeue, wait, give-up, gone,
start, prepare, defer, drop, priority, repoint, over-cap, test, limit, waves, audit, note and watch; new in 0.53.0, `over` is the end of a
sitting by your last result, with its `readyAt`, which `release` and `free` have too when a sitting ends with them, `ready-about` has the
`estimate`, and so has the `ready` that ends one; `prepare` has the
`test`, the launch it moved or started and `undo` when the press was taken back, `defer` the `test` and `until`, null when it ended; `start`, `drop` and
`priority` with the entry's `id` and who ran them, `by`, `priority` with `on`; `reclaim` when the holder died, and it and `free`
with the `phase` of a hold that was staged for your test; new in 0.52.0, `ask` when you are asked whether staged devices should wait on, `no-start`
when their wait ended, `told` when its session was typed the line, or with `why` when it was not, once for each reason; `stop`
is one try of a `stop` command, with the `resource`, `since` (what its free minutes were counted from), `minutes`,
`code` (the exit code, or `timeout`), `seconds`, `tries` and, when it failed, its last line of
`output`; launch, queue and dequeue carry
the repo, `Left:`, `Kind:` as `work` and, for a gate call, the launcher and its load-hold seconds; dequeue its `gap`;
a hold the story it records, when it records one (new in 0.26.0);
queue and over-cap carry `chains`, the chains counted then: each one's `name` (its sessions; its
story while it launches; `yours` for your test hold), `state` (`busy` when one of its sessions is,
`idle`, `launching` or `hold`), `holds` (its resources), `kind` and `weight` (new in 0.26.0: and `with`
on your test hold counted with a chain, naming its story, and on that chain, `yours`), or `null` when
`claude agents` did not answer; `gone` is a queued launch that left the queue with no drain, its
file removed by hand, logged once by the next gate call, drain, take, release, hold or status;
the gate's lines for a watch's launch carry `watch`),
`drained` (the last drain of a non-empty queue), `limits.json`, `testq.json` (test-queue lines tied
to queued launches), `idle/<name>.json` (the minute pass's stamp for a resource with a `stop` line:
`held`, `free` with `since` and `tries`, `stopped` or `failed` with `at`; beside it `<name>.used`,
the time of the last command a session ran on it without the lease) and
`status.json`, rewritten on every change with a `version` field (3 since it lists the open
watches as `watches`; a chain's `kind` and `weight` came later without a new version, and so
did `with`, as on the log lines, and, new in 0.26.0, a resource's `stop`: on a free resource the
minute pass stopped, its stamp's `state` (`stopped` or `failed`), `at` and `code` (`exit 1`,
`timeout`), until a lease or a command a session runs on it without one (its `.used`, which the
next minute pass writes into the file), else `null`, and a queued launch's `first` and `over_cap`;
new in 0.33.0, `caps`, one per `cap` line with its `kind`, `cap`, `used` (`null` while `claude
agents` does not answer) and `chains` (the stories counted, `yours` for your test hold), and a
chain's `kinds`; new in 0.34.0, a queued launch's `group`, the part of the line it waits in when
the file is written: `watch`, `first`, `priority` or `queue` (the rest), the drain's order; its
rows stay oldest first; new in 0.52.0, a resource's `purpose`, `serves` (each test's `queue`, `item`, `readyAt` and `result`), `phase`, `readyAt`,
`readyUntil`, `askedAt`, `steps` and `part`, and a queued launch's `purpose` and `serves`; new in 0.53.0, the hours above, and a resource's
`unheard`, when the wait for your Start ended with none; `../board/tests/fixtures/capacity-status.ts` shows its shape). Every change runs under one lock that is
tried for 10 seconds and then gone on without, with one stderr line, so a stuck holder never
stalls the machine. New in 0.20.1: a command reads what is slow to get and needs no lock (every
story file, the sessions' transcripts' times, what `git` says of a tree) before it asks for the
lock, and the notification of a launch that is given up comes after it; before, each command
scanned the story files under the lock, twice.

## Watches

New in 0.9.0. A chain's last slice used to sit in its session until the pipeline of what it pushed
was green: a slot, a device lease and a working tree held for an hour of waiting. Now nobody waits
for green, and red wakes somebody. The last slice pushes, its close registers a watch (step 9a)
and records `Next: watching <name>`, and the session is over: its slot, its leases and its tree are
free that minute. A script asks for the pipeline once a minute, at no tokens and no slot. Only
starting work is optimistic: a merge you did not ask for, a release and a message to a person
still wait for green and for your word.

```
flowkit-watch add --story <slug> --mr <url> [--ready] [--until merged] [--left <text>]
flowkit-watch add --story <slug> --ref <branch> [--sha <sha>] [--project <path>] [--name <n>]
flowkit-watch add --story <slug> --check '<command>' --name <n> [--at 'YYYY-MM-DD HH:MM'] [--says '<words>']
    [--deadline 'YYYY-MM-DD[ HH:MM]']
    any of them: [--on-green-run '<command>'] [--on-green <prompt> [--repo <tree>] [--on-green-name <n>]]
flowkit-watch list [--json]
flowkit-watch drop <name>
flowkit-watch requests
```

New in 0.19.0: a merge that takes days no longer loses its watch. `--until merged` waits up to seven
days from the green, and a conflict, or on GitLab an auto-merge that is off, is reported while the
watch goes on as `<name>#2` with its `--on-green` (the log's `op` is `blocked`). The six hours that
used to run from `add` now count from the watch's last move and stand still while it waits for the
merge. A watch with `--until merged`, `--ready` or an on-green that ends before the merge prints the
`flowkit-watch add` line that registers it again, a merge request that waits for a red base starts
its merge slice on the base's green pipeline, and an `--on-green` session the story file shows
launched since the watch was registered is not started twice.

New in 0.20.0: the fix slice a red starts re-arms a watch registered with a `--name` of its own by
that name (it made a second watch and left the red one `fixing`), and an update no longer leaves the
older version's poller running while a watch is open: the next `add`, recorded close or
`flowkit-spawn` ends it.

New in 0.20.1: a coordinator's session no longer counts as somebody working in the tree it sits in.
A red in a `checkouts = 1` repository whose coordinator runs in the checkout ended in a report
(`session <name> works there, in the repository's one checkout`) and started no fix slice. The
same reading lets a merged branch's main checkout go back to the default branch under a
coordinator.

New in 0.26.0, and not yet stable: a start that waits for its time. A close whose next session cannot start
before a time, or before an event a command can check (a release branch cut on Tuesday morning),
saves its prompt and registers a watch that starts it, in place of leaving the start to you:

```
flowkit-watch add --story <slug> --check '<command>' --name <n> --at 'YYYY-MM-DD HH:MM' \
    [--says '<the event, in plain words>'] --on-green <saved prompt> [--repo <tree>]
```

- Until `--at`, a local time, the watch sleeps (`waiting-at`): read every minute and asked
  nothing, with no deadline, keeping no computer awake. A computer asleep or off at that time
  asks at its next wake. From its first ask at or after `--at` it is a command's watch like any
  other, and the minutes its section and the log give count from that ask; its seven days (0.48.0,
  below; six hours before) count from `--at`. An `--at` already past asks at once; the same `--check` and `--name` added
  again while it sleeps moves it to the new time, its `--says` and its `--on-green` kept where
  the call gives none.
- `--check` exits 0 once the event happened and 2 while it has not: `git ls-remote --exit-code
  origin refs/heads/<branch>` exits 2 for a branch that is not cut yet.
- Asks that fail (the network down at that hour) end it only as a broken watch, once 15 in a
  row have also lasted six hours (since 0.48.0; before, at its six hours, as no result). A check
  the shell cannot run (exit 126 or 127) is reported after 15 failed asks, as any watch's.
- Its prompt is one the store keeps until then, `~/.claude/spawned/` (`handoff.py save-prompt`
  saves it there): `add` refuses any other, also one the watch keeps of an earlier `add`, since
  a temporary folder may be gone by that day.
- Green starts the session as any `--on-green` does: through the capacity gate, an effort above
  `xhigh` capped, whether or not you are away. With no green (red, its date passed, a broken check),
  or a launch that did not start, the start is yours again: the watch's section says `Next:
  pending <name>` with its `Prompt:` and `Waits:` lines, as a close that launched nothing does,
  so `flowkit-start waiting` lists it again, with the prompt's own model and effort, and its FOR ME
  step holds that start (since 0.49.0, below; before, the step carried the launch line). Not when the story file shows that session launched since the watch
  was registered, by anything but this watch's own launch: DONE says so instead. This holds for
  every `--check` watch with an `--on-green` prompt, timed or not.
- `flowkit-watch drop <name>` discards the start with the watch: the section says `Next: none`
  with a `> discarded <name> · <time> · by <who>: its watch <arm> dropped` line under it, which
  ends the start as `flowkit-start discard` does (`by you` outside a session), and a waiting
  record of that start in this story goes. It prints `dropped <arm>`, then `discarded <name>`.
- `status.json` gives each watch `starts` (the session it starts on green), `at` and `says`
  (null where it has none), and the [`board`](../board/README.md)'s export carries them; the
  log's `wake` is the first ask of a watch that slept.
- A poller of 0.25.0 or older wakes no such watch: the next `add`, recorded close or
  `flowkit-spawn` of this version ends it and starts one that does. The tick starts a poller
  only where none runs.

New in handoff 0.40.0, and not yet stable: a watch added again takes over what its end left you.
A check whose `--on-green` start its red left to you (`Next: pending`, its FOR ME step, its line in
`flowkit-start waiting`) stayed yours after the same watch was added again, though the new one makes
that start on green; so did a request's report. Now `add` looks at the newest watch's section of the
story whose name is one of the new watch's (its `--name`, else `<repo dir>!<iid>` or
`<repo dir>@<branch>`, and their `#2`, `#3`), or whose `Prompt:` line is its `--on-green` prompt. When that watch ended red or in a report,
left you a start or a FOR ME step, and any start it left is one the new watch makes, `add` records a
section under that end's name, prints `took over what <name> left you at <time> (…)` and ends the
start's waiting record:

```
## cut (re-armed as cut#2) · 2026-12-10 23:50
Watch: re-armed as cut#2 23:50 · sha abc1234
Next: watching cut#2
DONE - cut#2 watches again and starts st-next on green: what cut left you at 23:11 (check red: not yet) is the watch's again
FOR ME - nothing new
OPEN - nothing
LEFT - see the close that registered this watch
```

The board and `handoff.py` then read no start as left there, and list no FOR ME step of a watch's
section that a later watch's section of its name follows; the reporter's next Final report leaves
them out too, and one written before the watch was added again keeps its list until then. What a
green left (a Draft the watch could not lift, an on-green command that failed, a start it could not
make) is not taken over, nor is a start the new watch does not make, nor a request's end after its
merge (`merged; …`, reported and never fixed), nor one whose step says how to add it again
(`to watch it again: …`, which a step of 0.47.0 or older holds) by a watch that lacks one of that line's `--ready`, `--until merged` and
on-green: a bare add would drop them. A check still ends red when it exits 1, its FOR ME step says
so, with the 2 of a check whose event has not happened yet, and that adding the watch again takes
the step off your list.

New in 0.46.0, and not yet stable: a check that waits until a date. A watch on an event days away
(a package another team publishes, a branch cut next week) ended after six hours with a step for
you, and was added again by hand or by a schedule of its own. `--deadline` gives a `--check` watch
its own end:

```
flowkit-watch add --story <slug> --check '<command>' --name <n> --deadline 'YYYY-MM-DD[ HH:MM]' \
    [--at 'YYYY-MM-DD HH:MM'] [--says '<words>'] [--on-green <saved prompt>]
```

- It waits until that local time in place of six hours (of seven days, since 0.48.0); a date alone is the end of that day
  (23:59). `add` refuses one that is not after the add (and after `--at`) or that lies more than 30
  days after it, and refuses the option on a merge request or a ref, whose wait for the merge runs
  seven days already.
- It is asked every minute for its first six hours (from the add, or from its first ask with
  `--at`), then every tenth minute, and keeps no computer awake from then.
- The date passed with no green and no red, it is reported as six hours are: `no result by
  2026-12-31 18:00 (last answer: …)`, with its FOR ME step, logged as `deadline`.
- Before the date nothing becomes your step unless the check itself breaks: asks that fail are
  reported (`watch broken: …`) once 15 in a row have also lasted six hours, as a wait for a merge's
  are, and a check the shell cannot run (exit 126 or 127) after 15 failed asks, as today. What it
  costs: a wait that will never end stays quiet until its date.
- Its `--on-green` prompt is one the store keeps (`~/.claude/spawned/`), as with `--at`.
- The same `--check` and `--name` added again while it waits or sleeps keeps its date where the
  call gives none, as it keeps `--says`, and `add` refuses a new `--at` that is not before that
  date. A date that passed meanwhile ends the watch at its next ask. Nothing takes a date off but
  `drop` and `add` again.
- `add` and `list` print `deadline <YYYY-MM-DD HH:MM>`; `list --json` and `status.json` give each
  watch's `deadline` (epoch seconds, `null` without one), and the board's export carries it.

New in 0.48.0, and not yet stable: a watch that ran out no longer hands you a line to run. A check
that ended `no result in 6 h` left you its session to start, and a request's watch that ended before
the merge a `flowkit-watch add` line. Three changes:

- **A check waits seven days.** A `--check` watch with no `--deadline` waits seven days for its
  result, from its add or from its `--at`, where it waited six hours. The date is its `deadline`,
  like one that was given: `add` and `list` print it, `list --json`, `status.json` and the board's
  export carry it, and the arm's `deadline_default` says that none was given. It is asked every
  minute for its first six hours and every tenth minute after, keeping no computer awake from
  then, and ends on day 7 as `no result by <date>`. `--deadline` still sets another date, 30 days
  ahead at most. A watch that is open at the update gets its seven days at its first ask by this
  version. Added again while it waits, it keeps a date that was given, and its seven days count
  anew. Asks that fail are reported as `watch broken: …` once 15 in a row have also lasted six
  hours, a watch's with `--at` too. An `--on-green` prompt from outside the store, which six hours
  could leave where it was, gets a copy in `~/.claude/spawned/` (`<name>-<date>-<time>.md`, as
  `flowkit-spawn` makes one at a launch) and the watch starts that copy; with `--at` or
  `--deadline`, `add` still refuses it.
- **A request's watch sleeps on an end that can still change.** A merge or pull request's watch
  that ends before the merge with something left to change (red again after one fix; a pipeline or
  checks cancelled, manual or skipped; none after 15 minutes; no result in six hours; no merge in
  seven days; a fix slice that did not start; a base that ended red) writes its section with its
  one FOR ME step, then goes on under its next name (`app!12#2`) in the state `sleeping`, with its
  `--ready`, its `--until merged` and its on-green: asked every tenth minute, the computer not kept
  awake. While the answer is the one it told (its kind and words, the head, its pipeline; for a
  pull request the ids of its failed checks) it writes nothing: one section and one step however
  long that lasts. A wait in other words (`running`, `waiting for approval`), other words of a
  repository's own `check =`, and one more failed check beside those it told are no change. Any
  other answer wakes it: a push, a rerun at the same head, the merge, a merge that is now blocked,
  the request closed. It is `pending` again, its six hours and its wait for the merge count from
  there, a section `<name> (re-armed as <name>#2)` takes the step off your list, and the answer is
  handled as any is: a red after it is told once more and slept on again. An ask that fails writes
  nothing to the story and ends nothing. An `--on-green` prompt from outside the store is copied
  into it when the sleep begins. After seven days asleep it ends, with a section of its own (`asleep
  7 days with no change: …`) whose step takes the place of the first. A request closed without a
  merge, an end after the merge, a broken watch and `drop` are ends as they were. A merge request
  that waits for a red base waits on while the base's watch sleeps. A watch that sleeps is over,
  with a `> watch` line, once another watch of its request is awake in the same story (one added
  under another `--name`, or by a session that still runs 0.47.0).
- **No step holds a `flowkit-watch add` line.** The step of an end the watch sleeps on says what
  to look at. One of a real end before the merge names the on-green that was not run (`its
  on-green was not run, your call: …`), as an end after the merge does. `flowkit-watch add` for a
  request whose watch sleeps arms that watch again in place.

New in 0.49.0, and not yet stable: an end with a session behind it is one to-do. A watch with an
`--on-green` prompt that ends with that session not started asks you whether it still starts, in one
step that holds the start ("A to-do that holds a start"): marked done, the session starts.

```
## app!12 · 2026-12-19 16:05
Watch: merged; main pipeline red 16:04 · sha abc1234 · 41 min · https://gitlab.com/g/p/-/merge_requests/12
Next: pending app-s2
Prompt: /Users/me/.claude/spawned/app-s2.md — launch: cd /Users/me/app && claude -n app-s2 --model opus --effort high "$(cat /Users/me/.claude/spawned/app-s2.md)"
Waits: the watch app!12 ended with no green: merged; main pipeline red
DONE - nothing new
FOR ME - Decide whether app-s2 still starts: merged; main pipeline red.
   What happened: merged; main pipeline red at 16:04, for https://gitlab.com/g/p/-/merge_requests/12; app-s2 was to start on its green.
   Why you: what its target branch does after the merge is reported, never fixed, and whether it still starts is your word.
   What to do: look at https://gitlab.com/g/p/-/pipelines/7; once app-s2 may start, mark this done; if it is not wanted any more, run `flowkit-start discard app-s2` first.
   What to expect: app-s2 starts once this is marked done; nothing more comes from this watch.
   Starts: app-s2
OPEN - merged; main pipeline red; app-s2 waits for your word
LEFT - <the registering close's LEFT>
```

- The start is kept whatever ended the watch and whatever it watched: a red check or its date passed, a
  ref's red, a launch that did not start, a request closed without a merge, a broken watch, seven days
  asleep, a target branch red, or with no result, after the merge. Before, a check's alone was kept. A
  watch that sleeps on its end, or goes on past a blocked merge, has the start with it, and asks nothing.
- So is the start of a watch that used to end with a line alone: one whose fix slice closed without
  registering the next watch, or is gone (a section under the same name as its red's), and one that
  slept while another watch of its request, without its on-green, was added.
- A prompt from outside `~/.claude/spawned/` is copied into it at that end, since you may start the
  session days later. One whose prompt is gone starts nothing: its step says so and holds no start.
- An `--on-green-run` command that was not run, or failed, stays in the step as yours to run, unless it
  starts a session or adds a watch itself: then What happened: names it, and no step hands it to you.
- That adding a check's watch again takes the step and the start off your list stands under What to
  expect:, as something a session does.
- `handoff.py record` reads a watch's section as a close's. One it refuses, for words a check printed
  say, is appended as it is, and its start is kept. A section's only step has no number before it
  (`FOR ME - Look at …`), so a report that copies it under a number has the same words.

**Registering.** `add` runs in the tree that was pushed and arms the sha of `@{u}`, not `HEAD`: a
close commits its docs after the push. It asks the code host nothing, so a close never waits for the
network. It keeps `glab`'s path (`gh`'s for GitHub) from the session's PATH, the tree and its
branch, the session that
registered it with its close's LEFT, and the model, effort and `Needs:` of that session's prompt.
A watch's name is its own: `<repo dir>!<iid>` for a merge request (`app!12`), `<repo dir>@<branch>`
for a ref, `--name` for a command, and `…#2` for the next watch of the same target, so a section
written for one never stands for the next. There are three kinds: a merge request (its head
pipeline, through `glab api`, counted while the MR's head is the sha that was armed; or the
repository's `check = <command>` of `capacity.conf`), a ref (a branch's pipeline at a sha) and a
command (exit 0 green, 1 red, 2 still running, anything else an error; its last line of output is
the summary).

**GitHub.** New in 0.18.0. `--mr` (or `--pr`, the same flag) takes a GitHub pull request's URL as
well (`https://github.com/o/r/pull/12`), and the host is read from the URL per watch, so one
machine watches merge requests and pull requests side by side:

```
flowkit-watch add --story <slug> --pr <pull request URL> [--ready] [--until merged]
```

It needs `gh` on the PATH, logged in to that host (`gh auth status`); `glab` is not asked. The
name is the same (`app!12`), and so are `--ready`, the one fix slice of a first red, `--until
merged`, a head that moved, a red base, `check =`, `--on-green` and the test queue. What differs:

- The answer is the checks of the head commit as GitHub rolls them up, check runs and commit
  statuses alike, in one `gh api graphql` ask a minute. The sections say `checks green`, `checks
  red`, `PR ready`, `PR merged` and `no checks for <sha> after 15 min` where a merge request's say
  `pipeline` and `MR`. Checks that were cancelled, or that wait for somebody (`action required`),
  are reported, as a cancelled pipeline is.
- A red's failed checks come with that answer (of a commit's first 100), and the fix slice's brief
  names `gh run view --job <id> --log-failed` and `gh run rerun --job <id>` in place of `glab ci`.
- `--until merged`: GitHub does not say whether an auto-merge was cancelled or never set, and a
  repository has auto-merge only when its settings allow it. A green pull request with auto-merge
  off gets a line (`waiting for the merge: auto-merge is off`) and the watch goes on until
  somebody merges it or its seven days end; a conflict is reported as it is for a merge request.
  After the merge, the checks of the merge commit on the target branch are reported.
- `--ref <branch>` asks GitHub when the tree's `origin` is on github.com; on GitHub Enterprise a
  ref is watched with `--check` and a `gh` command.
- An update while a watch is open leaves the older version's poller running, and that one would
  ask `glab` for a pull request. The first GitHub watch that is added, like every start of the
  poller below, ends it and starts one that knows both hosts.

**The poller.** One per machine (`poller.pid`, whose mtime is its heartbeat), started by `add`
and gone when no watch is open. It asks each watch once a minute, 30 seconds at most per ask,
under no capacity lock, with `CLAUDE_PID`, `TMUX_PANE` and `CLAUDE_CODE_*` taken out of its
environment so that nothing it starts passes for a session, and keeps the computer awake
(`caffeinate`, where there is one) while a watch is pending. A watch that has waited half an hour
for its merge is asked every five minutes from then, every ten after six hours, and keeps the
computer awake no longer: a merge can be days away. A check past its first six hours and a watch
that sleeps (0.48.0) are asked every tenth minute and keep nothing awake either. The tick, every recorded close and every `flowkit-spawn` that ends start
it again when it is gone or its heartbeat is older than three minutes. Since 0.18.0 a poller
writes the kinds of watch it asks into `poller.kinds`, and since 0.20.0 its version; one
that cannot ask an open watch (see GitHub above), or whose version is older than that of the
session calling (an update leaves it running while a watch is open), is ended by the next `add`,
recorded close or `flowkit-spawn`, and the poller that starts finishes whatever it was in the
middle of.

**What an answer does.** Pending does nothing. Everything that ends a watch is a section of the
story file under the watch's name, written through `handoff.py record`, so the reporter is rung
and the capacity queue drains; what does not end it is a `> watch <name> · … · <time>` line there,
which stands for no promise.

- **Green**:
  ```
  ## app!12 · 2026-11-17 16:05
  Watch: pipeline green 16:04 · sha abc1234 · 41 min · https://gitlab.com/g/p/-/merge_requests/12
  Next: none
  DONE - pipeline green
  FOR ME - nothing new
  OPEN - nothing
  LEFT - <the registering close's LEFT>
  ```
  With `--ready` the watch takes the merge request out of Draft first. `--on-green-run` runs a
  command in the tree (five minutes at most; its exit and last line go into DONE), and
  `--on-green` starts a session with that prompt, in `--repo`, named `--on-green-name` (the prompt
  file's name by default), recorded as `Next: started <name>` or `queued <name>`: "when this is
  green, start that". A session of that name which the story file shows launched (`> launched
  <name>`) since the watch was registered is not started a second time, and DONE says so.
- **`--until merged`** (the chain end `merge`): after green the watch waits for the merge, seven
  days at most, counted on the wall clock from the green (`not merged in 7 days` is reported, and
  since 0.48.0 slept on: Asleep, below). A
  missing approval is a line and the wait goes on. Since 0.19.0 a merge that will not come as
  things are no longer ends the watch: a conflict, or on GitLab an auto-merge the watch saw on and
  now finds off (`auto-merge cancelled by a push` when the head moved since it was seen on, else
  `auto-merge is off`), is reported once two asks in a row have seen it, and the watch goes on
  under its next name (new in 0.44.0, and not yet stable: GitLab does not say whether an
  auto-merge was cancelled or never set, so the watch notes the head it last saw one on at, the
  arm's `automerge`, which the arm a fix slice registers keeps; one it never saw on is somebody's
  merge by hand, a line `waiting for the merge: auto-merge is off` as a pull request's and no
  step; and a watch added from a tree at another commit no longer counts as a push):
  ```
  ## app!12 · 2026-11-17 16:09
  Watch: merge blocked: conflict 16:09 · sha abc1234 · 45 min · https://gitlab.com/g/p/-/merge_requests/12
  Next: watching app!12#2
  DONE - nothing new
  FOR ME - Look at app!12: merge blocked: conflict. <its four parts, as below>
  OPEN - merge blocked: conflict; app!12#2 waits for the merge
  LEFT - <the registering close's LEFT>
  ```
  `app!12#2` still waits for the merge, with the first watch's `--on-green` and its seven days;
  one reason is reported once per head. Once merged it watches the target branch's pipeline at
  the merge commit and reports the result. A target pipeline that ends `manual` with only manual
  jobs left open (a publish, a release) is green when none of its jobs or trigger jobs failed or
  was cancelled with `allow_failure` false, red when one did, and reported while jobs still wait
  behind a manual one; one `canceled` while the branch's newest pipeline of the same source is
  another, at a commit that holds the merge (a later push superseded it), is judged by that newest
  one, and its line says so. Both on GitLab only; before the merge a `manual` pipeline stays a
  report, since a manual job there is a real gate. A red target is reported, never fixed (a fix there is a
  new merge request: your call), with the `--on-green-run` command that was not run as your call too
  and, since 0.49.0, the `--on-green` session behind that step. Every end after the merge begins `merged; ` (new in 0.28.0), no result in six
  hours, a broken and a dropped watch too: the board reads the request as merged there.
  Then, when the tree is the main checkout on that branch, clean and nobody works in it (read
  as for a fix slice's tree: a coordinator that sits there is nobody), it
  switches to the default branch, pulls and deletes the merged branch.
- **The head moved** (someone pushed, the pipeline was cancelled for a newer one): the watch moves
  to the new head with a `retarget` line, and never starts a fix for a sha that is no longer the
  head.
- **Red**, the first of a merge request: one fix slice, marked "(auto)". The watch fills
  `scripts/fix-brief.md` in as `~/.claude/spawned/<story>-fix-<n>.md` and launches it through
  `flowkit-spawn --from-watch <name>`: in the registered tree when that is still on the branch
  and free (no session, queued launch, test hold or other process in it, nothing uncommitted; a
  reporter, a coordinator and a slice whose close is recorded are no session there, and what
  they run is no process); in
  a `checkouts = 1` repository, queued for the checkout; else in a detached worktree under
  `.claude/worktrees/`, which goes when the watch ends. An effort of `max` is lowered to `xhigh`,
  since nobody approved it. The red's section says `Next: started <session>` or `queued
  <session>`, the watch stays open as `fixing`, and the fix slice's close registers the next
  watch (`app!12#2`) with a bare `flowkit-watch add --story <slug> --mr <url>`, which keeps the
  flags of the one before; a watch registered with a `--name` of its own is found by it, so the
  brief's line carries that `--name`. A red after one fix is reported with its failed jobs: the
  second is yours, and the watch sleeps on it (below). A red command or ref is reported too.
- **A red base.** A merge request whose target is the branch of another watch that is red waits
  for it (`waiting-base`): the base is fixed in its own story, and the base's green pipeline, not
  its merge, starts the one slice that merges the base in.
- **Reported**, each a section: no pipeline for the armed head after 15 minutes;
  a pipeline that is `manual`, `canceled` or `skipped` (after the merge, only as said above); 15
  asks failed in a row (`watch broken:` with the error: `glab`'s login, the network, a command that cannot run; while a watch waits for
  its merge, and for a check, only once the first of them is also six hours old, unless the check
  cannot run); six hours with no result since
  the watch last moved (registered, a new head, the merge), the time it spent waiting for a
  merge, `fixing` or `waiting-base` aside; for a check, its date (seven days, or its
  `--deadline`). The section says `Next: none`, but for a merge or pull request's end before the
  merge that something can still change, which the watch sleeps on (next). An ask whose tree is
  gone by then (a worktree removed while the merge was waited for) is made from the repository.
- **Asleep** (new in 0.48.0, and not yet stable): a merge or pull request's watch whose end before
  the merge can still change (a second red, a pipeline cancelled, manual or skipped, none in 15
  minutes, no result in six hours, no merge in seven days, a fix slice that did not start, a base
  that ended red) tells it once and goes on under its next name, `sleeping`:
  ```
  ## app!12#2 · 2026-11-17 16:40
  Watch: red again after one fix: rspec 16:40 · sha def5678 · 9 min · https://gitlab.com/g/p/-/merge_requests/12
  Next: watching app!12#3
  DONE - nothing new
  FOR ME - Look at app!12: red again after one fix: rspec.
     What happened: red again after one fix: rspec at 16:40, for https://gitlab.com/g/p/-/merge_requests/12
     Why you: the watch starts one fix slice for a red, and the request is red again after it.
     What to do: look at https://gitlab.com/g/p/-/pipelines/7
     What to expect: the watch sleeps as app!12#3 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.
  OPEN - red again after one fix: rspec; app!12#3 sleeps until that changes
  LEFT - <the registering close's LEFT>
  ```
  `app!12#3` is asked every tenth minute and keeps no computer awake. The same answer (its kind and
  words, the head, its pipeline; a pull request's failed checks by their ids) writes nothing, nor
  does a wait, or the answer of a repository's own `check =`, in other words, or one more failed
  check of the same run; nor does an ask that fails, which `flowkit-watch list` shows. A rerun of a
  GitLab job that is red again before the next ask is the red that was told: the pipeline is the
  same. Any other answer wakes it: it is `pending` again, a section `app!12#2 (re-armed as
  app!12#3)` takes the step off your list, and the answer is handled as any is (green readies, runs
  and starts what the first watch was given; a new red is told once more). Seven days asleep end it
  with a section of its own, `asleep 7 days with no change: …`, whose step takes the place of the
  first and names an on-green command that was not run, or holds the start of its session. `flowkit-watch list` shows since when it sleeps and
  on what. A request closed without a merge, an end after the merge, a broken watch and a drop are
  never slept on.
- `flowkit-watch drop <name>` ends a watch with a section of its own (`Watch: dropped`); one with an
  `--on-green` prompt discards that start with it (above).

**A request no watch looks at** (new in 0.31.0, and not yet stable). A request you merge or close by
hand, with no watch on it or after its watch ended, used to keep the state the watches last saw,
and its FOR ME step stayed under "Review and merge". Now the poller asks GitLab or GitHub about it:
each request an open FOR ME step names (a step not ticked on the board, in any story file) and no
open watch looks at (new in 0.56.0, also each request `flowkit-board after` set such a step to wait for): by its URL, and new in 0.38.0 by a name without it, `PR 28`, `!12` or `app!31`, as
the board resolves one (the request the watch of that name looked at, else the one of that number
among its story's links, of its repository and forge where the name says them; none with none or
several), about every ten minutes; a merged one never again, a closed one
and one it could not ask after ten minutes, doubling, at most an hour. What it hears, or why it could
not ask, goes to `flowkit/requests.json`, which the [`board`](../board/README.md) reads into each
request's state; a failed ask never reads as open there. It asks through `glab api` or `gh api`: the
CLI that `glab =` or `gh =` of `capacity.conf` names, else the one the newest open watch on that host
was registered with, the one that last answered on that host, the one on the poller's `PATH`, in that
order until one answers; an error names the one that failed, so a package manager's CLI found
before your own is told, not taken for an answer. It asks gitlab.com, github.com and the hosts that
`forge_hosts =` of `capacity.conf` names, and no other: a step's text is written by a session from
whatever it read, and a URL in it must not send your CLI, and the token it carries, to a host of that
text's choosing. A request on another host says `could not ask: <host> is not asked: capacity.conf's
forge_hosts does not name it`; a watch you register on a request asks its host as before. An ask
that does not answer in 15 seconds goes, with every process it started. With a watch open the poller makes at most one such ask a pass;
with none, the tick starts it once that file is ten minutes old, it makes one pass over the
requests and ends. `flowkit-watch requests` makes a pass now and prints each request with what is
known of it.

New in 0.35.0, and not yet stable: the poller asks as well about the request of every test-queue line
("The test queue's fields") whose stage is not `merged` or `dropped` and whose MR field is a full
link, or a bare `!93` that the links of its story's sections resolve to one request, as it asks
about a step's. Once it hears that such a request merged it sets each of those lines `merged` with
`testq set` (logged as `test`), unless the line's gate waits for something after the merge (`after
the release`, `QA on develop` and the like): a look after the release stays as it is. A request an
open watch looks at is the watch's, as before, so its lines go `merged` once that watch has ended.

New in 0.50.0, and not yet stable: the poller asks as well about each request a hand-over of the
last seven days names (`flowkit-session hand`), so that what you handed over reads merged once it
has merged: every link in the sections of its targets, those under its `> handover` line and the
closes further down of the sessions it owes, as the board reads them. The pace is a step's. One that has merged, by the forge's
word or that of a watch that ended, is asked about no more, and neither is a closed one once no
session of that hand-over is owed a close.

**What reads `Next: watching`.** It is a promise like `started`: the story is not complete until
the name has its own section. The tmux kit shows the story's tab as `watching` while nothing in it
is more urgent, closes the pane of the slice that registered the watch, and does not ring the
reporter for a final report while a watch is open; the reporter writes that report once every
`watching` name has its section. `flowkit-capacity status` prints a `watch` line per open watch
and `status.json` lists them as `watches`, rewritten whenever one opens, changes state or goes;
the [`board`](../board/README.md) plugin reads them there, so a story of two repositories is not
done while its second watch runs. A line of a story's test queue that names the merge request
moves with it: `building` with an ETA (the repository's median from registering to green, once
the log has three), `fixing`, `ready to test`; new in 0.35.0, not yet stable, a line that names it by a bare
`!<iid>` gets its full link then (one whose field holds the link keeps the field as written). A line that is `merged` or `dropped` stays as it is, and so does, on
green, one you are `testing` or `passed`: with `--until merged` that green comes after the merge.
New in 0.61.0: a green puts nothing on a device, so a line whose gate says `device` turns ready by its rig's
`flowkit-capacity ready` alone. On green such a line stays as it is while it says `ready`, `running` or `queued`; any
other says how far its rig is: `running` where a hold serves it, `queued` where a launch that serves it waits in the
queue or is saved for a step, and `queued: green, no rig yet`, with a line in the story file, where nothing does.

New in 0.35.0, and not yet stable: every FOR ME step a watch writes in its own section comes in three parts,
from the watch's own facts, under the step's one line: `What happened:` (which request, what its
pipeline did, which job failed, what merged), `Why you:` (what is blocked on you, or why no session
can do it) and `What to do:` (the one thing, with its link), as "What a close writes" has them. New
in 0.39.0: a fourth, `What to expect:`, what the watch does next and what you will see (a session
it did not start starts once you mark the step done, since 0.49.0; a watch armed again writes its own section when
that pipeline ends; nothing more comes from a watch that ended); the one line is a plain sentence
with the request it is about, its commands and the failed command's words under What to do and
What happened, never "see DONE".

State lives under `${CLAUDE_CONFIG_DIR:-~/.claude}/flowkit/watches/`: `<name>.json` (one watch;
the file goes once its last section is recorded), `<name>.lock`, `poller.pid`, `poller.kinds` and
`launched/<session>.log` (the output of a launch the watch made), and beside it
`flowkit/requests.json`, what the forge answered about the requests no watch looks at (flowkit's
own: read it if you must, never write it). Events go to capacity's
`log.jsonl` as `watch` with an `op`: add, arm, wake, retarget, green, red, fix, report, blocked,
merged, error, deadline, done (how it ended, and its minutes).

## Your own ladder

A close can choose the next session's model and effort, and run a step of yours, from one file:
`~/.config/flowkit/ladder.md` (`$XDG_CONFIG_HOME/flowkit/ladder.md` when that is set). It lives
outside the plugin so an uninstall or an update never touches it. Without the file the close skips
this step and the next prompt carries no model or effort: the next session runs at your defaults.

The file is plain instructions in two sections, which the close reads and follows:

- `## Rung`: how to pick Model, Effort and a one-line Why for the next session from its kind
  (planning, investigation, implementation, review, docs or config).
- `## Close step`: what to do at every close, before the story record. It may run your own
  scripts; give them by absolute path.

A model or effort you name in the session wins over the file. A worked example, a fixed table
plus a log line:

```markdown
## Rung

| Kind | Model | Effort |
|---|---|---|
| planning | opus | high |
| investigation | opus | medium |
| implementation | sonnet | high |
| review | opus | medium |
| docs or config | sonnet | medium |

Why line: "<kind> from the fixed table".

## Close step

Append one line to `~/notes/sessions.log`:
`<date> <this session's name> <kind> <model>/<effort> next=<next session's name or none>`.
```

## Starting a session by hand: `flowkit-launch`

New in 0.20.0. A close picks the next session's model and effort from your ladder; a session
you start yourself got whatever your settings say. `flowkit-launch` starts Claude Code in the
terminal you type it in, at the rung of the kind of work you name:

```text
flowkit-launch [--dry-run] [--workspace <name>] <kind> [<repo>] [<claude arguments>…]
```

`<kind>` is `planning`, `investigation`, `implementation`, `review`, `docs` or `config` (`plan`,
`invest` and `impl` for short), or `coord`, below. `<repo>` is the folder the session starts in:
this one when the word after the kind is missing or starts with `-`. What follows goes to `claude`
as it is, so a prompt of yours comes after the folder: `flowkit-launch impl . "<prompt>"`. Before
Claude Code starts, one line says the kind, the rung, where the rung came from and the folder.
`--dry-run` prints the command line and starts nothing. `--workspace <name>` (new in 0.22.0)
files the session under a workspace of yours: see "Workspaces".

The rung is the first of these that is there:

1. **`rung_cmd=` in `handoff.conf`**, for a ladder that is more than a table (one in prose, one
   that moves): a command of yours, run through the shell in the repo with `FLOWKIT_KIND`,
   `FLOWKIT_REPO` and `FLOWKIT_ACCOUNT` in its environment. The first line it prints is
   `<model>/<effort>`; further lines are shown as they are (why this rung today). A command that
   fails, prints nothing, takes more than 30 seconds or prints no `<model>/<effort>` starts
   nothing (exit 3): there is no way back to the table.
2. **The ladder file's table**: the row of the kind in the table under `## Rung` of
   `~/.config/flowkit/ladder.md` ("Your own ladder"; the [`ladder`](../ladder/README.md) plugin
   writes such a file). The table's header names the columns `Kind`, `Model` and `Effort`, in any
   order and with others beside them, and a kind is one of the words of its `Kind` cell (`docs or
   config`).
3. **Neither**: no file, no table, no row for the kind. Claude Code starts at your own defaults,
   as after a close without a ladder, and the line says which of the three it was.

`account_cmd=`, when it is set, is asked first, the same way (`FLOWKIT_KIND` and `FLOWKIT_REPO`):
the first word it prints is the login a session in that folder gets. The line shows it and
`rung_cmd` gets it as `FLOWKIT_ACCOUNT`, for a ladder that differs per login; a command that gives
none is said in a line and the rung is asked for without one. flowkit does nothing else with the
login.

```
# ~/.config/flowkit/handoff.conf
account_cmd=my-logins which "$FLOWKIT_REPO"
rung_cmd=my-ladder rung "$FLOWKIT_KIND" --login "$FLOWKIT_ACCOUNT"
```

Both lines are yours to write. They are read from `handoff.conf` alone, never from the environment
or a file of the repo, and `handoff.py conf` refuses the two keys, so no skill and no session
writes them through flowkit (see the settings table under "Starting the next session: spawn").

**A coordinator.** `flowkit-launch coord [<repo>]` starts a session on planning's rung, or on the
`coordinator` row of your ladder where it has one (the `ladder` plugin writes it in the table for Pro,
`sonnet/high`, new in 0.60.0), with its standing orders and what `handoff.conf` names for it:

- `coord_compact=<percent>`: the session compacts itself at that share of the context window
  (`coord_compact=30`; a coordinator runs for days and mostly routes messages). Without the line
  nothing is passed.
- `coord_orders=<file>`, `~/.config/flowkit/coordinator.md` without the line: the file is added to
  the end of the session's system prompt, so its standing orders outlast every compaction. A file
  the line names and that is missing starts nothing (exit 2). New in 0.60.0: without the line and
  without that file, the orders are flowkit's own (the plugin's `scripts/coordinator.md`: route the
  work, do none of it), copied at each start to `~/.config/flowkit/coordinator-default.md`, a path
  no update moves. Yours stay as they are; an empty `coordinator.md` gives a coordinator none.

With `--resume`, `-r`, `--continue` or `-c` among the arguments the coordinator keeps the model it
has: no rung is asked for, and the two additions are passed again.

It is a command for a person at a terminal. Without one on its standard input it starts nothing
(exit 4): a session starts another with `/handoff:spawn`. At effort `max` it refuses inside a
Claude Code session too, so it is no way around an effort gate of yours
([`ladder`](../ladder/README.md), "The effort gate"); at your own terminal `max` is yours to
start. `flowkit-launch --help` has the exit codes, and
[`docs/extending.md`](../../docs/extending.md) says what of this is stable.

A shell outside a session finds the command in `~/.local/bin`, where `/handoff:setup-tmux` and the
timer's setup copy it ("The tick"). A shell alias makes a kind one word: `alias
cplan='flowkit-launch plan'`.

## Starting from a program: `flowkit-start`

New in 0.23.0, and not yet stable ([`docs/extending.md`](../../docs/extending.md),
"`flowkit-start`: a start by a program", which has the whole contract). `flowkit-launch` starts a
session where you type it, and `flowkit-spawn` is a session's own launcher. A program of yours
with no terminal (an app, a menu) calls `flowkit-start`, which needs neither a terminal nor
`$TMUX` and answers with one JSON object:

```text
flowkit-start workspaces                          the list, with each workspace's target and folders, and the
                                                  permission mode new sessions start in (new in 0.59.0)
flowkit-start coord <workspace>                   the workspace's coordinator
flowkit-start session <workspace> --kind <kind> (--story <slug> | --single) [<prompt file>]
                                                  a story's session, or a one-off, at its kind's rung
flowkit-start waiting                             the sessions a close left for you to start
flowkit-start found                               the coordinators outside a workspace, and what each launched
flowkit-start next <name>                         one of them, on the rung its close picked
flowkit-start done <step>…                        the to-do that holds one of them, marked done: the
                                                  session starts (new in 0.49.0); one a running
                                                  session waits for: that session is told (new in 0.55.0)
flowkit-start todo-walk [<workspace>]             a walkthrough of the To Do list, one at a time
                                                  (new in 0.39.0, "Walk Me Through" below)
flowkit-start first-task [<workspace>]            somebody new's ready first task, one press
                                                  (new in 0.60.0, "The ready first task" below)
flowkit-start tmux <workspace>                    the workspace's tmux server, by your own tmux_cmd, else an
                                                  empty one; --fresh: an empty one (both new in 0.59.0)
flowkit-start new <name> --folder <path>…         a workspace, made with its coordinator
flowkit-start discard <name>                      a start that waits, ended by hand
```

`coord` and `session` take `--repo <folder>` (else the workspace's first folder), `--dry-run` and
`--confirm <model>/<effort>`, and `session` a `--name <name>` and (new in 0.31.0, not yet stable)
`--about <line>`, what the task is for, which `flowkit-spawn --about` writes. The rung is found as
`flowkit-launch` finds it, and the start is `flowkit-spawn`'s: the workspace's tmux session or the
background driver, the dirty-tree refusal, the capacity gate and its queue, unchanged; a launch
hold is a refusal here (exit 15) where a session's launch waits. A coordinator gets what
`flowkit-launch coord` gives one (`coord_compact`, `coord_orders`, the role `coordinator` under
its workspace), the name `<workspace>-coord`, a tab `coord` of its own, and a workspace has one: a
second start is refused and names the one that runs.

A session's launch is seen by the hooks you have on its Bash tool; a program's is seen by none,
so the command carries two gates itself. While the away flag is in effect it starts nothing
(exit 12). And a rung above `xhigh` starts only with `--confirm <model>/<effort>`, the rung as
`--dry-run` named it (exit 13 without): the program passes it once you said yes to that model
and that effort, and from inside a Claude Code session it is refused whatever is passed. Every
refusal comes as a word (`refused`) and a sentence with the way out (`text`).

A close that drafted the next prompt and launched nothing (`Next: pending <name>`) is kept as
`~/.claude/flowkit/waiting/<name>.json` too: `waiting` lists those, and `next <name>` starts one
behind the same two gates, with the model and the effort of its launch line. It waits no more once
it is started or queued, once it closed, or once the session that left it closes again; the
story's final report ends nothing, since a reporter writes it while the session still waits.

`done <step key>` (new in 0.49.0, and not yet stable) is the same start by the to-do that holds it ("A
to-do that holds a start", above; `waiting` gives the key as `step`): the session starts as `next` starts
it, and then the to-do is ticked, with any copies' keys you give. A start that is refused ticks nothing;
a session that runs or is queued already is not started twice, the to-do alone is ticked. A session may
call it where the thing has happened or you said so. What it started is told, in its system prompt, which
to-do was marked done and by whom, and that this allows no command: one that was refused is asked for
there. Both verbs tell it how old its brief is ("saved on …, 4 days before this start").

A start you will not make leaves by hand, never by age: `discard <name>` (new in 0.24.0, not yet stable;
`--story <slug>` alone ends every start the story's last close leaves) appends `> discarded
<name> · <time> · by you` to the story's file, which the board reads, and removes its entry. From
inside a session it needs `--why <text>`, which the line keeps beside the session's name. The
saved prompt stays, and so does a launch that waits for a tmux server: that one starts by itself.

`found` (new in 0.25.0, and not yet stable) is for a program that offers to make a workspace for each
coordinator you run outside one: read only, it lists those coordinators (a session with the role
`coordinator`, else one named as a coordinator is or on a coordination board), each with a name
to suggest for its workspace, the live stories it launched and the one-offs; and the live stories
and one-offs nobody is found for. A story is a coordinator's by its first `> launched` line, the
watch or the story that launched it, the coordinator's own transcript, or its file naming that one
coordinator; `source` says which. `new <name> --take <session> --story <slug>…` then makes the
workspace, and `flowkit-session tag <session> --workspace <name>` files a one-off there.

`tmux <workspace>` is for a computer where no tmux server runs (after a restart). Where `handoff.conf` has a
`tmux_cmd=` line, one only you write, it runs that and nothing else, because flowkit knows no
restore and a server started beside one can keep it from running (the
workspace, the server and the session are `$1`, `$2` and `$3`). New in 0.59.0, without the line it starts an empty
server itself, with the workspace's session in it, and launches go into it at once; `--fresh` does so whatever the line says,
for a day you want to begin with nothing. The sessions from before the restart are then put aside for 24 hours
("After a restart"). A server that runs is never touched (`"result": "up"`, exit 0; with `--fresh` a refusal, exit
4), and the start is refused while away, under a launch hold and
from inside a session. One thing `--fresh` does not stop: tmux-continuum with `@continuum-restore on` in your `tmux.conf`
restores its save when any server starts, and launches then wait two minutes for it.

`new <name> --folder <path>…` (new in 0.24.0, not yet stable) makes a workspace in one act with its
coordinator. It appends the workspace to `workspaces.conf` under a comment line that says so, and
changes no line that is there: the file is yours, and a workspace made by mistake is taken out by
hand. Under the tmux driver its `target` is `default/<name>`, a tmux session of its own that its
first launch makes (`--target` names another). New in 0.59.0, it is all a new person needs: with no tmux server
running and no `tmux_cmd=` line it starts an empty one first, though not from inside a session. Then it starts the coordinator as `coord` does, or
with `--take <session>` makes a session that runs already the coordinator, starting nothing.
`--story <slug>` moves a story into it as well. Every check, the gates and the coordinator's own
dry run come first, so a refused call writes nothing.

`flowkit-spawn --json` prints the same object for a session's own launch, with its `SPAWNED`,
`REPORTER` and `QUEUED` lines on stderr; `--coord`, `--compact <percent>`, `--orders <file>`,
`--no-wait` and `--about <line>` are what `flowkit-start` passes it.

`flowkit-spawn --about <line>` (new in 0.31.0, not yet stable) says what a task is for, a reminder
for whoever comes back to it after a while: `> about <name> · <time> · <line>` in the story's file,
after the launch's `> launched` line, while the file has no such line of a launch yet, so the
task's first launch that says it writes it, once. The line is made one line (white space and
control characters one space) of at most 200 characters, cut with `…`; a queued launch keeps it
until it starts; a one-off writes none; an empty one is refused (exit 2). The To Do Check writes
one for a task without, `> about to-do-check · …` (the board README's "The To Do Check";
[`docs/extending.md`](../../docs/extending.md), "The story file's lines"). New in 0.38.0, with
board 0.15.0: the board takes a launch's line as the task's goal only where that launch started the
story (its first `> launched` line, with no section above it), and a line the check's `apply` writes
after it replaces it, or takes it off (`> unabout`); a later launch's line says what that launch was for.

`flowkit-spawn --asked-by "<name>, <where>"` (new in 0.35.0, not yet stable) marks a launch as a person's
request, on your word alone (a colleague's message you pasted, with whom it is from: `--asked-by
"Dana, Slack"`): `> asked <name> · <time> · Dana, Slack` in the story's file, before the
launch's `> launched` line, as a hand-over's line goes. A queued launch keeps it until it starts; a
one-off writes none; an empty one, or one of more than 100 characters, is refused (exit 2). The
mark rides that launch and, by name alone, the sessions its chain owes (each `Next:` name of its
closes, a watch it registered and that watch's fix slice), and the FOR ME steps they write, until
those are ticked; it is no line of the story's header, so the task's later launches do not carry
it, nor does another chain that writes into the story meanwhile. The board's export gives it as
`askedBy` on those steps, on the test lines whose request a section of the chain names, on the
queued launch and in the story's `asks` (the board README, "What a To Do page reads"). Start
such a launch at once: a coordinator passes it with `flowkit-capacity start` when the gate queued
it.

## Set up by a program: `flowkit-start setup`

New in 0.60.0, and not yet stable ([`docs/extending.md`](../../docs/extending.md#flowkit-start-setup-flowkit-set-up-by-a-program)
has the whole contract). An app with a Set Up button does in one call what `/handoff:setup` and
`/ladder:setup` ask you one by one. `flowkit-start setup report` says what that would change on this
computer, and changes nothing; `flowkit-start setup apply` does it. Somebody new gets:

| Where | What |
|---|---|
| Claude Code | the plugins `board`, `ladder` and `coordinate`, beside `handoff`, which the app installs first |
| `~/.config/flowkit/handoff.conf` | `git_push=off` and `remote_control=off`: a finished task stays on this computer, and the phone app is not connected ("The phone app and pushing"). `autoclose`, `autoretry`, `idle_release` and `report_to` are on. The app may ask what a finished task leaves behind; with another answer pushing stays on and `chain_end` says it |
| `~/.config/flowkit/ladder.md` | which model does which kind of work, by your plan |
| `~/.config/flowkit/capacity.conf` | `slots = 1`, one task at a time, on a Pro plan alone |
| `~/.claude/settings.json` | the status line, where you have none |
| `~/.local/bin` | flowkit's commands, for programs outside Claude Code |
| `~/Library/LaunchAgents/flowkit.tick.plist` | the timer ("The tick"), on macOS |

**What is yours stays.** If you set flowkit up by hand, or have worked with it already, the call
writes none of your settings: the app shows which of them differ from this list. It brings flowkit's
plugins up to date in every config folder that has them, and adds or updates the commands and the
timer. A setting it wrote for you is yours from then on: change it or delete its line, and the next
call leaves it as you have it. Only the table of models and the number of tasks move with your plan,
and only while you have not touched them.

What it wrote, and what was there before, is in `~/.config/flowkit/setup.json`.

**Taking it out again**, for a button like Remove Flowkit…. `flowkit-start setup remove --dry-run`
lists what would go and what would stay, and changes nothing; `flowkit-start setup remove` does it.
Run it from the app or from a terminal outside Claude Code, as the plugin's own `bin/flowkit-start`:
the copy in `~/.local/bin` is one of the things that go. `/handoff:setup remove` prints the whole
command.

| Goes | Stays, and the list says why |
|---|---|
| the timer | a setting you changed after the setup, and every line of your own |
| the sessions flowkit started, and whatever would start one later | a session you started yourself, and every conversation |
| the settings and plugins the setup added | your tasks' files, the saved prompts, the list of your projects |
| flowkit's commands in `~/.local/bin`, and its coordinator orders | `handoff` and the marketplace, which you remove afterwards |

Nothing in your projects is touched: branches and worktrees are as the sessions left them. After it,
`claude plugin uninstall handoff@flowkit`, and `claude plugin marketplace remove flowkit` where no
other plugin from it is left. If you set flowkit up by hand before the button, only what the button
added goes. A session that was open keeps flowkit until you start it again. Some days later Claude
Code deletes the files; from then on that session prints "hook failed" lines as it goes, and works
on.

## Walk Me Through: `flowkit-start todo-walk`

New in 0.39.0, and not yet stable: an app's Walk Me Through… on its To Do page. One press starts one
session that takes you through the whole To Do list, a task at a time, and stops when you stop.

```text
flowkit-start todo-walk [<workspace>] [--repo <folder>] [--order <task>[,<task>…]]
                        [--confirm <model>/<effort>] [--dry-run]
flowkit-start todo-walk --name <its name> --at <task>      the walkthrough says where it is
flowkit-start todo-walk --name <its name> --end            the walkthrough says it ended
```

The start is `session <workspace> --kind investigation --single` with a brief of its own: the
plugin's `scripts/todo-walk.md`, one fixed text, which the start saves as
`~/.claude/spawned/<name>.md` with the session's name put in and, given `--order`, the tasks in
that order (an app passes its page's order, the most urgent group first) as its last line; a
start that neither started nor queued takes it away again. Its
name is `todo-walk-<MMDD>-<HHMMSS>`, the start's local time. Everything `session` does applies:
the away flag (exit 12), the effort gate (exit 13; `--confirm` as there), the rung of an
investigation (`rung_cmd`, else the ladder file's row, else your own defaults; exit 14 when
`rung_cmd` gives none), the capacity gate and its queue, a launch hold (exit 15), and the answer's
keys. `<workspace>` is the one it starts in, else the first that `workspaces.conf` lists with a
folder, else `default`; `--repo` is its folder, else that workspace's first.

One runs at a time. While the walkthrough started last has not ended, a start is refused, exit 4,
`refused: running` (as `coord` refuses a second coordinator), with that walkthrough's `name` and a
`text` that says its state and the task it is at: an app shows that one instead. It has ended once
it said so (`--end`), or once its session is gone and its launch is not queued; a start that is not
listed yet counts as running for two minutes, and while `claude agents` gives no list a start is
refused as running (`unknown` in its `text`). A lock, `~/.claude/flowkit/todo-walk.lock`, is held
from that look to the start's line, so two presses at one moment start one walkthrough: the second
waits for the lock and is refused, exit 4. Read only, a dry run says the same.

What it does, as its brief says: it reads `flowkit-board digest` and checks each task's steps
against what happened since, with its own tools and read only (a story file's sections, a request's
state); for each task in the order given (else the To Do page's: a person waits, a test ready,
review and merge, the rest, later), one message with each step in its four parts ("A step in four
parts") and its verdict, then one question card for that task: tick it, do it now, later, drop it.
It ticks and drops through `flowkit-board apply` as you answer, so what you answered
stays done when you stop. It sends no message to a person, merges nothing, changes no tracker and
edits no repo.

It tells flowkit where it is, by its own name, which its brief carries: `--at <task>` before each
task and `--end` once you stop or the list is through. Each is a line of
`~/.claude/flowkit/todo-walk.jsonl`, as the start's is: `{"op": "start", "name", "at", "workspace",
"repo", "order", "result"}` (written once flowkit-spawn started or queued it; a refusal and a dry
run write none), `{"op": "at", "name", "task", "at"}`, `{"op": "end", "name", "at"}`. They start
nothing, pass no gate and answer `noted`; exit 16, `gone`, unless the name is the walkthrough
started last and it has not ended, so a walkthrough left over from before can never end or move a newer one. A
name that is not the one started last first waits for a start under way to write its line (the
lock, two minutes at most): flowkit-spawn answers only once the session shows its link, so the
walkthrough's first `--at` may come before its own start's line. The
board's export gives it as `todoWalk` (its README), for a page's head line: its session, its state
and the task it is at.

## The ready first task: `flowkit-start first-task`

New in 0.60.0, not yet stable. An app's one press for somebody who has just set flowkit up: "Suggest three
small improvements".

```text
flowkit-start first-task [<workspace>] [--repo <folder>] [--confirm <model>/<effort>] [--dry-run]
```

The task goes to the workspace's coordinator as if they had typed it. With none running the coordinator is
started with it (`result` `started`; whatever refuses a coordinator's start refuses it); one that runs is handed
it, as `flowkit-session hand` does (`told`, or exit 20, `untold`, where it takes no line now). The answer is that
of `coord`, but `story` is the task's: `<project>-improvements`, `-2` for a second one. The coordinator starts one
session in that story, in a copy of the project, with a brief of flowkit's own (`scripts/first-task.md`, saved as
`~/.claude/spawned/<story>.md`): it looks through the project, asks on one question card which of three small
improvements to make, makes that one on its branch and closes.

## Workspaces

New in 0.22.0, and not yet stable ([`docs/extending.md`](../../docs/extending.md), "Workspaces").
When one computer runs several lines of work at once (two products, a client, your own notes), a
workspace is the group each story and session belongs to, so that what shows them can show one
line of work at a time. Everyone has the workspace `default`; until you list another, everything
is in it and nothing here asks anything of you.

List yours in `~/.config/flowkit/workspaces.conf`, by hand or with `flowkit-start new`, which
appends one with its coordinator and changes nothing that is there ("Starting from a program"):

```
[billing]
target = default/billing
folder = /Users/me/billing
folder = /Users/me/billing-api

[notes]
folder = /Users/me/notes
```

A name in brackets (lowercase letters, digits, `-`) with nothing after it on its line, then the
folders it works in, one `folder =` line each with the folder's whole path, and `target =`, where
its launches go, in the launch driver's own word: for tmux `<server>/<session>`, the server being
`default` unless you start tmux with `-L <name>`. A launch belongs to the first of these that
names a listed workspace:

1. its story's own, once the story has one;
2. `flowkit-spawn --workspace <name>`, or `flowkit-launch --workspace <name> <kind>`;
3. the workspace of the session that spawns it;
4. its folder, when exactly one workspace lists that folder or one above it;
5. `default`.

A story keeps the workspace its first launch gave it: that launch writes `> workspace <session> ·
<time> · <name>` into the story's file, and every later launch of the story reads it, whoever
starts it (a watch's fix slice and a queued launch have no spawning session to go by). Nothing is
written when only step 5 applied. `flowkit-spawn --dry-run` shows the pick as `workspace: <name>
(<what named it>)` when something named one. To move a story, append such a line with the new
name to `~/.claude/stories/<story>.md`: the last one counts.

New in 0.46.0, and not yet stable: a watch files its story too. A task that only a watch wrote into
(a watch named after a task of its own, its section the file's first) stood under `default`. Now
`flowkit-watch add` writes `> workspace <watch name> · <time> · <name>` when its story's file names
no listed workspace (and a watch an older version added writes it at its first poll by this
version): the one workspace that lists the watch's repository, its main checkout, so a worktree
beside it counts; else the workspace of the session that added it; with neither, no line, and a
file that cannot be written gets none and stops no watch (logged as `error`). A story
that has its line keeps it, and the watch's line binds the story's later launches as a launch's
does. A `--check` watch's repository is the folder `add` runs in: add it from the repository it
waits on, or give `--tree`.

With a `target`, a workspace's sessions open in its own tmux session, whichever session launches
them: `flowkit-spawn --target` comes first, then the workspace's `target`, then the session the
launch runs in. A session is found by its exact name (one with a `:` in its name cannot be a
target), and one that is not there is made with the story's tab in it, which takes tmux 3.2 or
newer. flowkit waits with that while tmux may still be bringing your sessions back: on
a server that started under two minutes ago the launch is queued instead (`QUEUED`, exit 11) and
looked at again every 5 minutes, unless whatever restores your sessions has said it is done (`tmux
set-option -g @flowkit_restored 1` at its end; a server that `flowkit-start` starts empty has it from the start). With no tmux
server running the launch waits the same way until one runs: a launch starts none, `flowkit-start tmux` does. Neither wait counts as a failed try, and
`flowkit-capacity status` shows the reason beside the launch; a launch that waits for a server
stays queued until that server runs, and removing its `queue/<id>.json` under
`~/.claude/capacity/` is the one way to drop it. A queued launch or a watch whose
tmux session is gone since (renamed, closed) goes to the workspace's, else to the session it is
started from.

A session carries its workspace in flowkit's sessions file, and a coordinator its role:

```text
flowkit-launch --workspace billing coord        a coordinator for billing, noted as one
flowkit-session tag <session> --workspace billing --role coordinator
                                                the same for a session that runs already
flowkit-session locate <session>                shows both: workspace: billing, role: coordinator
```

`flowkit-launch` files the session it starts when that starts in a tmux pane, the one place a
session started by hand registers; anywhere else, `flowkit-session tag` does it.

What a tagged session spawns goes to its workspace (step 3), so a coordinator's stories land in
its workspace without an option on any launch. `--role -` takes a role away; `--workspace default`
puts a session back.

New in 0.25.0, and not yet stable: a coordinator stays one after a restart. Its entry waits for it while
Claude Code keeps its transcript, and a resume (`claude --resume <id>`, a terminal's restore) files
it as it was, whatever its story or its folder says; `flowkit-launch --workspace <name>` and
`flowkit-launch coord` count as a tag does. A session that becomes a listed workspace's
coordinator takes the role from every session that held it there and ended, so an old one resumed
later is none; in `default`, where the ones you start yourself run side by side, none is taken
([extending.md](../../docs/extending.md#workspaces)).
