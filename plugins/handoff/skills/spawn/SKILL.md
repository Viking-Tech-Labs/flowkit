---
name: spawn
description: Start a Claude Code session with a prompt through flowkit-spawn - in its story's tmux tab (or in the background with driver=background), or with `single` as a one-off in the shared adhoc tab - with Remote Control on. Use when the user types /handoff:spawn, or says "spawn it", "spawn a new session for X", "open a fresh session in <repo>", "a new session with Remote Control on named X". A close with `spawn` launches its own next session; this skill is for any other launch.
argument-hint: [single | copy | in-place] [name=<x>] [story=<x>] [repo=<path>] [model=<x>] [effort=<x>] [report_to=<name|none>] <prompt file or text>
---

# /handoff:spawn

Arguments: `$ARGUMENTS`

Options, as words anywhere in the arguments; the rest is the prompt, or the path of a saved prompt
file:

- `single`: a one-off outside any story, in the shared `adhoc` tab. No reporter, no dirty-tree
  refusal (it may share a working tree with another session, and is told so), a taken name gets
  `-2`, and the prompt may be empty.
- `name=<x>`: the session's name. Default: `<repo folder>-<slice>` when the prompt names a slice,
  else the repo folder's name; a saved prompt from `~/.claude/spawned/` is named after its file.
- `story=<x>`: the story whose tab it joins. Default: the story tab this session runs in.
- `repo=<absolute path>`: its working directory. Default: this session's repo.
- `copy`: a story's task in a copy of the project (`--copy`): a git worktree beside it, on the branch
  `flowkit/<story>`, so the folder the user has open is never touched and what is unsaved in it stops
  nothing. A story that a coordinator starts for a user with no orders of their own has one without
  the word. `in-place` (`--in-place`): no copy, in the folder itself; only when the user wants that.
- `model=<x>`, `effort=<x>`: passed as given; without them the session runs at the user's defaults
  (or the `Model:` and `Effort:` lines of the prompt, when it carries them).
- `report_to=<name|none>`: the session the new one sends its verdict to when it is done (the plugin
  README's "A helper reports back"), or `none` for no report. Default: the `report_to` key of
  `~/.config/flowkit/handoff.conf` (`handoff.py state` prints it as `report-to:`): `on` is this
  session, named by `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" self` (exit 4: name this
  session with `/rename` first); a name is that session; `off`, the default, nobody. A `single`
  without a prompt carries no report whatever the key says: there is no task to report on.

1. **The prompt.** A path to an existing file: use it. Text: save it with
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" save-prompt <name>`, the text on stdin; it
   prints the saved path. A story session starts cold and has only its prompt: never launch one on
   a one-line prompt. Draft it from the repo's pick-up block with the close's
   `prompt-template.md` (in `${CLAUDE_PLUGIN_ROOT}/skills/close/`) when the text is only a slice
   name. A story prompt written any other way still says its `Kind:` in its header (the lines
   before its first blank one; the template says what the word is): without it the gate counts
   the chain as unmarked. With a report (the `report_to` option above), save with `save-prompt <name> --report-to
   <session>`, a file too (the file on stdin; one from the store under that name is rewritten in
   place): it puts `Report-to: <session>` into the prompt's header, on the `Repo:` line of a
   brief or as a first line of its own, and leaves a prompt whose header already names a
   `Report-to:`, or that carries a coordinator's `REPORTING` line, as it is.
   **A command** (the prompt's first line starts with `/`, a skill only the user can start, as in
   the close's "Command-first"): the prompt is that one line, nothing after it, since every word
   after the command reaches it as arguments; `save-prompt` refuses more lines and adds no
   `Report-to:` (it says so on stderr). The brief, with any `Report-to:`, goes into the `Brief:`
   line of the story's pick-up block, where `flowkit-spawn` tells the new session to read it: the
   one kept beside the story (`~/.claude/stories/<slug>.pickup.md`, written through `handoff.py
   pickup <slug>`) where that file is there, else the repo's pick-up doc; the one-line rule above
   does not apply.
2. **Launch**, absolute paths, no `cd`:
   ```sh
   "${CLAUDE_PLUGIN_ROOT}/bin/flowkit-spawn" --repo <repo> --name <name> [--single | --copy | --in-place] \
     [--story <slug>] [--about '<what the task is for>'] [--model <model>] [--effort <effort>] [<saved path>]
   ```
   A story launch carries `--about`: one line of what the task is for, the user's own words where
   they handed it over (their request, quoted), else the brief's goal; a reminder for whoever comes
   back to the task, never where it stands. `flowkit-spawn` writes it into the story file at the
   task's first launch that carries one and leaves a later one's unwritten, so pass it on every
   story launch. A `single` carries none.
   When `~/.claude/load-hold` exists the launch waits until it is gone, which can outlast any
   timeout: run it with `run_in_background: true` and relay its notification.
3. **Relay its last line** in plain words: `SPAWNED …` gives the tab, the slot and the Remote
   Control link (a `REPORTER` line before it means a new story tab with its reporter in slot 1);
   with `try=2` (claude exited at start-up once, stderr said `warning: session '<name>' exited at
   start-up in <pane>; typed again`, and the second launch came up) add "launched at the second
   try". `SPAWNED driver=background …` gives its id and link, and `claude attach <name>` opens it.
   `SPAWNED driver=<another name> id=<id> …` is a launch through an outside driver
   (`docs/drivers.md`): the id is the place in that driver's own words.
   `parked=<line>` at the line's end means the pane sits at the start-up prompt that begins with
   that line: tell the user the prompt, the tab and the slot; it is theirs to answer, never yours.
   `listed=0` in the line, with a `warning: no session … came up` before it, means the launch is
   real (its typed line ran) but Claude Code did not list the session within 15 s: it most likely waits at a folder-trust prompt: tell the
   user which tab and slot to look at, then look at `claude agents --json` and the pane
   (`tmux capture-pane -p -t <id>`) yourself: a pane at a shell may be relaunched through
   `flowkit-spawn` again without `--pane` (exit 4 guards against a namesake); a pane at a prompt
   is the user's to answer; never a launch typed by hand, since a window opened by hand carries
   no story mark and gets no labels, no autoclose and no reporter. Exit 10, stderr `session
   '<name>' exited twice at start-up in pane <id>; its output is in the pane`: the launch was
   typed twice and claude exited both times, nothing runs in that pane (a `REPORTER` line before
   it means the reporter came up and runs): say so, name the tab and slot, and give the user the
   launch line. Exit 3 (not inside tmux): give the user the printed launch
   line. Both are an answer in this reply, never a FOR ME step: `handoff.py record` refuses a step
   with a launch line, and a close that saves this session instead writes the step it waits for,
   ending in `Starts: <name>` (the close, step 7). Exit 11, `QUEUED #<n>, ~<HH:MM> · id=<id> · <why>`, is not a failure: the launch waits in
   the machine's queue and starts by itself (no slot or resource was free, the user is away and it
   is for a test of theirs, which has no hour, another launch of the
   story held its turn for a minute, or the line typed for it never ran and was taken back): say
   so with the time and the why, and never launch it again. A one-off (`single`) is not queued in
   the last two cases: exit 1, `not started: …; launch it again`, and you launch it once more.
   Exit 19, `already queued as id=<id> (#<n>, ~<HH:MM>): flowkit-capacity start <id> launches it
   now`: that launch waits in the queue already, so none was added; say so, and run
   `flowkit-capacity start <id>` only when the user wants it now.
   Exit 8 (background, a folder never trusted): the user runs `claude` there once and
   accepts the prompt, then you launch again. Exit 1 with `no copy for the task: <why>`: nothing
   was started; say why, and ask whether the task may work in the folder itself (`in-place`). Exit 4
   (that name runs, or another launch is starting it) or 6 (uncommitted changes; with `copy` the
   task starts all the same and leaves them where they are, but does not have them):
   say so and stop; never add `--force`
   on your own, since two sessions on one working tree overwrite each other's work.

4. **The report.** When the launched session's message arrives (a SendMessage from the session
   named in the `SPAWNED` line), relay it to the user in plain words: the verdict line, the
   findings by number, the links; then act on it as the user's rules say (a worth-fixing finding
   goes to the story's next slice). A helper whose message never arrives (held for the receiver's
   approval, or a send that failed) put the verdict in its DONE: read it in its tab.

A story session launched here owns its repo from then on: this session makes no more edits or
commits there.
