---
name: close
description: Close a session so the next one starts cold - lands green work, sweeps stale docs, writes the pick-up block, drafts the next session's prompt when repo work is left, closes with DONE / FOR ME / OPEN / LEFT and records the close in the story file. Use when the user types /handoff:close, or says "give me the prompt for the next session", "continue in a new session", "is everything written", "we are at 40% context", "I'm going to bed".
argument-hint: [quick | prompt-only | overnight | spawn] [what the next session should do]
---

# /handoff:close

Close this session so a fresh one picks up with nothing lost and nothing worked out twice.

Arguments: `$ARGUMENTS`

The helper script is called as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" <command> …`
(`handoff.py` below). Pass every value to it as an argument or on stdin; never write its files
with the Write or Edit tool.

## Modes

Any of these words in the arguments, combined freely; the rest of the text is what the next
session should do and goes into its Today section verbatim.

- `quick`: skip the docs sweep (step 3).
- `prompt-only`: print only the next session's prompt, or, when step 5 drafts none, only the one
  line saying what remains. Every other step still runs.
- `overnight`: unattended. Run `handoff.py away --by "<this session's name>"` first (`handoff.py
  self` prints the name; keep the quotes, a title may hold spaces), so the idle coordinators get
  their last call and every session down the chain knows the user is off five minutes later, and
  put its usage line in the close; then follow "Unattended" below.
- `spawn`: after the close, start the next session without the user (step 9): save its prompt
  and launch it through `flowkit-spawn` with Remote Control on: in the story's tmux tab, or in
  the background with `driver=background`. Where it cannot launch, the saved session waits for a
  FOR ME step, and starts when the user marks that step done (step 7).

**Unattended** applies with `overnight`, when `handoff.py state` reports `away: since …`, or when
the AskUserQuestion tool is not available to you (a headless run). Decide by those three facts,
never by guessing whether the user is watching. Unattended, never end on a question: take the
recommended option at every fork, mark it "(auto)" in the decision log and in the close's
"Decided alone: …" line of DONE (never as a FOR ME step), and never reopen an "(auto)" item the
user already reviewed. The close must exist even if the run
failed: a failed run with a clear OPEN is a good handoff, a silent one is not. Unattended, run
`handoff.py restamp` before step 9: the away flag counts for 12 hours from when it took effect, and the
re-stamp (no nudge, no usage line) keeps a chain longer than that unattended until the user
says back; it does nothing once the flag is gone. Unattended, the
story's last close also stops what its sessions started (simulators, local servers) when no
other session still uses them, and ends with what is ready for the user to try in the morning.

## Procedure

1. **Establish state, read-only.** Run `handoff.py state "${CLAUDE_PLUGIN_DATA}" <repo>` for this
   session's repo. For every repo this session touched, with absolute paths and no `cd`:
   `git -C <path> status --porcelain`, the branch, commits not on its upstream
   (`git -C <path> log @{u}.. --oneline`, or "no upstream"), and whether the repo's validation
   (its test, lint or validate command) last ran green. Note other sessions in play on the same
   story. The last lines of `state` are the story's open to-dos, your chain's with their ids: read
   them, step 7 settles them.
2. **Land what is landable.** Validation green and uncommitted changes: run validation once more
   if nothing proves it green since the last edit, then commit in the repo's style, one commit
   per logical change. Never push. Validation red: do not commit; say why under OPEN. Do not
   start new work here. Stop with TaskStop the background work this session started that
   nothing waits on any more, a Bash moved to the background at its timeout among it: a task
   left running keeps the session busy, and no tick closes its tab. DONE names what stays.
   **A command auto mode refused** that the work still needs is asked for before this close, never
   in it: make that call once more as the last of your turn, with nothing of the close begun. The
   turn ends on it, the user sees the whole command and allows it once, it runs, and this session
   closes then, however long that takes. Never a FOR ME step that asks for it, nor one that resumes
   an ended session for it. Work that goes on without it hands the command to the next session: its
   prompt gives the command, whole, and why it was refused, and that session asks the same way.
3. **Docs sweep** (skipped with `quick`). Every doc this session touched or made stale: the plan
   doc gets a dated subsection with the decisions taken (each "(auto)" where taken unattended);
   statements that no longer match the code are fixed in the same commit. A docs commit may come
   before the code; it may never contradict it.
4. **Write the pick-up block** from `pickup-template.md` (next to this file), in place of the
   previous one. `state` says where it goes; never make a new file in the repo for it:
   - `pickup-doc: beside the story`: pipe it into `handoff.py pickup <slug>`, which keeps it beside
     the story file and prints its path (the slug is the prompt's `Story:`; with none, this
     session's name). Nothing goes into the repo, and nobody is asked.
   - `pickup-doc: <path>`: into that doc of the repo.
   - `pickup-doc: unknown` with exactly one candidate that already holds a `WHERE TO PICK UP`
     block: use it and remember it.
   - Otherwise ask once with AskUserQuestion: each candidate, or beside the story. Unattended, take
     the first candidate, "(auto)".
   Whenever `state` printed `pickup-doc: unknown`, run `handoff.py pickup-doc
   "${CLAUDE_PLUGIN_DATA}" <repo> <doc>` with the doc you used (`-` for beside the story), so the
   question never comes again for this repo. Commit a doc of the repo as in step 2.
5. **Draft the next session's prompt only when repo work remains**, however small or far off.
   No prompt when the work is finished in the repos, or when everything left needs the user's
   own hands (a device, a console, an approval): those are FOR ME items, and no session can be
   launched for them. Then the close says in ONE line what remains and where it is written, or
   that nothing is left. The pick-up block of step 4 is written either way: it, not the prompt,
   is the real handoff. When drafted, fill `prompt-template.md` (next to this file). Name the
   next session `<repo or story>-<slice>`, for example `billing-s3`.
   **The chain's end.** With a `Story:`, the prompt carries the story's `Chain end:` line: what
   the chain's last slice leaves behind (the branch committed, a Draft MR, the MR ready, merged),
   which `handoff.py chain-end <slug>` prints, or `none`. With `none` and a `chain-end-answered:`
   line from `state`, ask nothing: write the value of `state`'s `chain-end:` line. With `none`
   otherwise (the story's first prompt:
   the close that follows plan approval), ask once with AskUserQuestion: the conf value `state`
   printed as `chain-end:` recommended, the other values `/handoff:setup` offers as the
   alternatives, the user's own words taken as they are; unattended, take the conf value
   "(auto)". Write the answer with `handoff.py chain-end <slug> <value or words>` before the
   prompt is filled, so the story file, the pick-up block and every later brief carry one line. A
   planning session that settled it in its interview writes it the same way. The slice you draft
   is the chain's last when no repo work is left after it: say so on its Chain end line, end its
   Today with that work, and let its Stop when close without `spawn`.
   **Command-first.** When the next slice's work starts with a slash command that only the user
   can start (a skill with `disable-model-invocation: true`, which says "type /x" instead of
   running), the saved prompt is that command line alone, for example `/implement-story 1526354`:
   Claude Code runs a first prompt starting with `/` as the user's own command and passes every
   word after the command's name to it as arguments, which a skill may read as answers. The brief
   goes, in full, into the pick-up block's `Brief:` line (draft it before writing step 4's block,
   or amend the block and its commit), with its `Report-to:` when it has one; `flowkit-spawn` tells the new session to read it
   there. Never put brief text after the command. Every other slice is prompted as before.
   **A helper reports back.** A prompt for a helper beside the chain (a review or investigation
   the user asked for, or the ladder's owed review; never the chain's next slice) carries
   `Report-to: <session>` in its header and the send sentence of its Stop when, when `state`
   printed `report-to: on` (this session's name, which `handoff.py self` prints) or a name (that
   session); with `report-to: off`, neither.
6. **The ladder step**, only when `state` printed `ladder: <path>`. Read that file and follow it:
   its "Rung" section says how to choose Model, Effort and the Why line for the next session
   from its kind (planning, investigation, implementation, review, docs or config), the word
   the prompt's `Kind:` line carries; its "Close step" section is what to do at every close,
   before step 10 (log a row, grade the previous session, launch a review it owes). It may name
   its own scripts; run them as it says. With `ladder: none`, skip this step and leave the
   Model, Effort and Why lines out of the prompt: the next session runs at the user's defaults.
   Its `Kind:` line stays, since the gate counts the chain by it. A model or effort the user
   named in this session wins over the ladder; say so in the Why line.
7. **Close** with these four blocks, each line short and plain:
   - `DONE`: one line per item. Per repo touched: branch, committed yes/no, pushed yes/no, and
     where they apply: how it was verified, the pipeline result, links to the change request
     and the story or ticket, changes outside the repo, anything left running. A story that
     spans sessions opens with one line: code left · shipped · safe to close this session:
     yes/no. Every call this session took alone ("(auto)") goes into one line, `Decided alone:
     …`, so the user finds them in one place and can overturn one.
   - `FOR ME`: numbered, only steps that need the user's hands. Each step is its one line, then
     four lines under it, each indented three spaces, in this order: `What happened:` (what this
     session did or found that leaves it to the user), `Why you:` (why no session can do it: a
     device, a console, a person, the user's word), `What to do:` (the one thing, in full, with its
     link, and every command and path it needs in backticks) and `What to expect:` (how long it
     takes, what the user sees when it worked, and what starts or is unblocked after it: a step
     that unblocks more work names what follows it here). `What to expect:` comes last. The board
     gives them as the step's parts (the README's "A step in four parts").
     **A step that holds the next session's start.** A session this close saves and does not launch
     (`Next: pending <name>`, step 10) waits for one thing only the user can do: an answer, a
     decision, a device, a folder to trust, their yes. That thing is the step, and it ends in one
     line more under `What to expect:`, indented as it is: `Starts: <name>`, that one session's name
     with nothing after it. The user marks the step done and the session starts (the README's "A
     to-do that holds a start"); What to expect says so. One session is held by one step. For a
     session whose effort needs the user's yes the step is that yes: `Approve <name> at
     <model>/<effort>.` No step tells the user to start or resume a session or to add a watch, and
     none holds a line that does (`claude -n …`, `claude -r …`, `flowkit-spawn …`, `flowkit-watch add
     …`). What waits for nothing of theirs is no step: it is launched (step 9), since the capacity
     gate queues what waits for a slot, a device or a busy checkout, or it is a watch's (step 9b).
     The one line is one
     plain sentence, verb first, that keeps the person or the request it is about (`!78`, `PR
     36`), and holds no path, no command, no reason in brackets and no session's name (but for the
     yes to one's effort); a step that can wait says so in the middle of that sentence (`Merge !12
     once its pipeline is green`, `…, after the release`, `… (optional)`). A step that asks the user
     to send a person a text says
     so in its one line, `(message to <Name>)`. A step never sends the user to another section, a
     DONE or "the line above" for what it needs; a list inside a step uses `-`, since a line that
     starts with a number is read as a new step. A step never tells the user to tell, ask, say to or
     type into a session, a coordinator or a pane: what a session can be told, this session sends
     itself (step 8). A step may still ask for a slash command, a shell command, an answer to a
     question a session asks there, the app's Done, Tell, or a message to a person. A call taken
     alone ("(auto)"), and a look or try the user meets anyway by using what was built, are no
     steps, unless something waits on it; then it is a step and names what follows. A condition on
     someone's answer, a habit and a standing option are no steps either; an optional step is one,
     and says so (`… (optional)`). "Nothing" when nothing needs them. A step of an earlier close
     whose whole action this session did (it sent the relay, ran the command, merged) this session
     ticks, `flowkit-board tick <key>` (its key from `flowkit-board digest`), and names under DONE,
     as "Ticked: <its one line>", which step 10 records in the story file; a step with any part left
     for the user is never ticked by a session. One that ends in `Starts: <name>` is marked done with
     `flowkit-start done <key>` instead, which starts that session and ticks the step, and only where
     the thing has happened or the user said so in this session. A step an earlier close of the
     story still holds (in the FOR ME of the story file's newest Final report or a section after
     it, else of any section, and not ticked on the board) is not written again, in the same
     words or in others (the same request asked again): name it
     under OPEN instead, as "<the ask> waits for you: <that close>'s FOR ME", so the reply still
     says it. A step that changed is written new, with `Replaces: <the old one>` under its What to
     expect:.
     **The open to-dos of your chain** (step 1's list): each that your work made untrue is replaced,
     or withdrawn with its reason; the rest stands, without a word. `Withdrawn: <step> — <why>` (over
     without being done) and `Stands: <step>` (the user's still) are lines of their own under DONE,
     behind its items, or under OPEN, never in FOR ME; `<step>` is its `#<id>` or its words. A to-do
     whose whole action you did is ticked, as above, not withdrawn. `record` refuses a close whose
     new step asks in other words for an open to-do of your chain, or that says nothing of the one
     this session waits for (`need`): name that one by `#<id>` in `Replaces:`, `After:`,
     `Withdrawn:` or `Stands:` (the waited-for one may be listed again instead), then record again.
     A step that waits for another step or a request says so in an `After: <what>` line under What
     to expect:, and one that unblocks something in `Unlocks: <one sentence>`, above `Starts:`.
     `handoff.py record` (step 10) refuses a FOR ME line that repeats such a step word for word,
     and one that asks again, under the name of the close that listed it, a step the board shows
     ticked (it would stay hidden: reword it), one that holds "(auto)", a step without its four
     labels or with `What to expect:` not last, one whose line or What to do tells the user to
     tell a session something, a `(message to <Name>)` step whose What to do names no saved
     text, a step that gives the user a line that starts or resumes a session or adds a watch,
     `Starts:` anywhere but last or with a session nothing saved, and a `Next: pending` no step
     holds (step 10); fix the close and record it again.
   - **A text for the user is a file.** Every text this session drafted for the user to send or
     paste (a chat reply, an e-mail, a review comment) is saved, before the close blocks, with
     `handoff.py save-text <story> <name>`, the text alone on stdin, ready to paste: no heading,
     no fence, no note around it. `<story>` is the slug step 10 records under (with no `Story:`,
     this session's name), `<name>` a short kebab word (`reply`, `email`, `review-comment`; never
     `tests`, the test queue's name). It writes the file beside the story file and prints its
     path; the FOR ME step that asks the user to send it names that printed path. A name that
     another text of the story holds is refused: save under the name it proposes. Never say a
     text is "in the session", "in my previous message" or "given in the session":
     `handoff.py record` (step 10) refuses such a DONE or FOR ME, and one that names a text's
     file that is not there; fix the close and record it again.
   - `OPEN`: what is blocked, and on what, and each step FOR ME leaves out because an earlier
     close still holds it.
   - `LEFT`: what is left on the story, or "nothing left".
   Then the prompt in a fenced block when step 5 drafted one, otherwise its one line. With
   `prompt-only`, print only that block or that line.
8. **Peers.** What would have been a FOR ME step asking the user to tell a session or a
   coordinator something, this session sends itself before the close blocks, to the session that
   needs it or the workspace's coordinator: `flowkit-session tell <session> "<text>"`, the text
   ending "no reply needed". flowkit opens the line with `From session <name>, not the user.`, so
   the receiver never takes it for the user's word. Send it by `tell` alone, never by
   `flowkit-session type` or `hand`, which write no sender. It stands under DONE as "Told <name>:
   …"; when `tell` refuses it (not exit 0), under OPEN with the text and the reason. An approval
   (a merge, a release, a production command) is never sent so: it stays a FOR ME step that asks
   for the user's word and names no session to type it into. A relay an earlier close listed as a
   step, once sent, is ticked (step 7). Any other note for a peer (one waiting on a contract, a
   coordinator): put the message to send under OPEN. Do not send it unless asked, or unless the
   prompt this session started from (started from a command: its brief) carries a `Report-to:`
   line naming a session: then send the verdict as that line says (SendMessage, loaded with ToolSearch: one line, findings by number with a
   worth-fixing word, the links, at most ten lines), and on any error or delivery notice (held
   for the receiver's approval, not reachable) say so under OPEN; DONE carries the verdict
   either way.
9. **With `spawn`**, when step 5 drafted a prompt that can start now (one that waits for a time
   or an event is never launched here: step 9b). Spawn needs a clean tree (step 2 committed
   everything green); a dirty tree goes under OPEN and nothing launches. Never save two prompts
   for one slice.
   1. Save the prompt: `handoff.py save-prompt <next name>`, the prompt on stdin. It prints the
      saved path. The launch line, which stands in the story record alone (step 10), is
      `cd <repo> && claude -n <next name> [--model <model>] [--effort <effort>] "$(cat <saved path>)"`.
   2. Launch it, absolute paths, no `cd`:
      ```sh
      "${CLAUDE_PLUGIN_ROOT}/bin/flowkit-spawn" --repo <repo> --name <next name> \
        [--story <slug>] [--model <model>] [--effort <effort>] <saved path>
      ```
      `--story` is this session's `Story:` slug (step 10); leave it out when there is none. Pass
      the model and effort of the prompt as they are, `max` included; leave out what the prompt
      leaves out. The launch driver is `spawn-driver` in `state` (set in
      `~/.config/flowkit/handoff.conf`); `flowkit-spawn` reads it itself. Run it with a
      5-minute Bash timeout: two launches (the reporter, then the session), each typed once
      more when claude exits at start-up, and the wait for the Remote Control link add up.
      When `~/.claude/load-hold` exists the launch waits until it is gone, which can outlast any
      timeout: run it with `run_in_background: true` instead and read its notification; DONE
      says the launch was held and why (its stderr).
   3. Read its last line and exit code:
      - `SPAWNED pane=<n> … tab=<tab> … rc=<url|pending> … try=<1|2>`: started. DONE gets one
        line: the session's name, its tab and slot, its Remote Control link; with `try=2`
        (claude exited at start-up once, stderr said `warning: session '<name>' exited at
        start-up in <pane>; typed again`, and the second launch came up) that line adds
        "launched at the second try". A `REPORTER` line before it means the story had no
        `<slug>-report` running and one was started (slot 1 of a new tab, else a pane of its
        own; its slot is in the line). Step 10 writes `Next: started <name>`. `listed=0` in
        the line, with a `warning: no session … came up` before it, means the typed line ran but
        Claude Code did not list the session within 15 s, most often a folder-trust prompt
        waiting for a yes: still `started`, plus a FOR ME step to look at that tab and slot
        (`listed=1`: it was listed). `parked=<line>` at the
        line's end (stderr: `warning: session '<name>' is parked at a start-up prompt …`) means
        the pane sits at the start-up prompt that begins with that line: still `started`, and
        the FOR ME step names the prompt, the tab and the slot; never answer it yourself, what
        it asks is the user's to decide. Before anything else after
        that warning, look at `claude agents --json` and the pane
        (`tmux capture-pane -p -t <id>`): the session is usually there, starting or at a prompt.
        A pane at a shell may be relaunched through `flowkit-spawn` again without `--pane`
        (refusal 2 guards against a namesake); a pane at a prompt is FOR ME; never a launch
        typed by hand: a window opened by hand carries no story mark, so it gets no labels, no
        autoclose and no reporter, and the chain runs unreported.
      - exit 10, stderr `session '<name>' exited twice at start-up in pane <id>; its output is
        in the pane`: the launch was typed twice and claude exited both times; nothing runs in
        that pane (a `REPORTER` line before it means the reporter came up and runs). Say so
        under OPEN. The FOR ME step is to look at that tab and slot, where claude exited twice with
        its output in the pane, and to clear what it says; it ends in `Starts: <name>`, and step 10
        writes `Next: pending <name>`.
      - `SPAWNED driver=background id=<id> … rc=<url|pending> listed=<0|1>`: started in the
        background. DONE gets one line: the session's name, `claude attach <name>` to open it,
        its Remote Control link; with `listed=0` (`claude agents` did not list it within 15 s)
        add `claude logs <id>` as where to look. A `REPORTER driver=background` line before it
        means the story's reporter was started too. Step 10 writes `Next: started <name>`.
      - `SPAWNED driver=<name> id=<id> … rc=<url|pending> … try=<1|2>`, with any other name:
        started through an outside driver (`docs/drivers.md`). DONE gets one line: the
        session's name, the driver and the id, which is the place in that driver's own words,
        and its Remote Control link; `try=2`, `listed=0` and `parked=<line>` mean what they
        mean for a pane, the place standing in for the pane. Step 10 writes `Next: started <name>`.
      - exit 11, `QUEUED #<n>, ~<HH:MM> · id=<id> · <why>`: the launch is queued. Either the
        capacity gate queued it (the machine's slots are all used by other chains, or a resource
        in its `Needs:` is held): it starts by itself when a slot or the resource frees, and this
        close's own record is one of the moments that checks. Or its brief's `For-test:` names a
        test of the user's and they are away (`held back until you are back`, with no hour): it
        starts by itself once they are back. Or it could not start, and the
        queue tries it 5 minutes on: `behind a launch of <story>` (another launch of the story
        held its turn for a minute) or `the line typed for … never ran and was taken back` (the
        pane's shell read nothing in 15 s; that line starts nothing later, so never type it
        again by hand). Nothing is held for it meanwhile. DONE gets one line: the session's
        name, `queued #<n>, starts ~<HH:MM>`, and why. Step 10 writes `Next: queued <name>`.
        Never relaunch a queued launch, and never with `--over-cap` unless the user says "over cap".
      - exit 19, stderr `already queued as id=<id> (#<n>, ~<HH:MM>): flowkit-capacity start <id>
        launches it now`: the launch waits in the queue already (an earlier try queued it), and
        the gate made no second one; it starts by itself, as exit 11's does. DONE gets one line:
        the session's name, `queued as id=<id>, starts ~<HH:MM>`. Step 10 writes `Next: queued
        <name>`. Run `flowkit-capacity start <id>` (over the cap, first in line) only when the
        user says so.
      - exit 4 (a session of that name runs, or another launch is starting it): look at
        `claude agents --json`. Where it is this very slice, started before, step 10 writes `Next:
        started <name>`. Where another session has the name, save the prompt under a new one
        (`<name>-2`) and launch that.
      - exit 3 (not inside tmux), 6 (uncommitted changes), 7 (driver not available), 8 (the folder
        was never trusted) or 9 (`claude --bg` failed, its output printed): nothing launched. Say
        why under OPEN, and step 10 writes `Next: pending <name>`. The FOR ME step is what stands in
        the way, and ends in `Starts: <name>`: give the launch a place (open tmux, or give the
        workspace a `target`), say what becomes of the uncommitted changes, name a driver that is
        there, run `claude` in the repo once and accept the prompt, look at what `claude --bg` said.
      - Never retry with `--force`: a running namesake or a dirty tree means two sessions would
        share one working tree.
   After a successful spawn this session touches the repo no more: no edits, no commits; the
   next session owns the working tree.

9a. **Register the watch**, on every close of a chain's last slice that pushed, with or without
    `spawn`, before step 10. The slice is the last when its brief's `Chain end:` line says so,
    and it pushed when that line has the slices push (`draft-mr`, `mr-ready`, `merge`, or the
    user's words to that effect); with `branch`, or nothing pushed, there is no watch. Nobody
    waits for the pipeline: a script polls it, so this session's slot, its leases and its tree
    are free at the close. With a `Story:`, from the tree that was pushed:
    ```sh
    "${CLAUDE_PLUGIN_ROOT}/bin/flowkit-watch" add --story <slug> --mr <merge request URL> \
      [--ready] [--until merged]
    ```
    - `draft-mr`: neither flag; the MR stays in Draft.
    - `mr-ready`: `--ready`; the watch takes the MR out of Draft on green, so the slice leaves
      it in Draft.
    - `merge`: `--until merged`; the slice took the MR out of Draft and set auto-merge at its
      push, and the watch reports the merge and the target branch's pipeline.
    - The user's own words: the flags that carry them out; what no flag covers stays a FOR ME
      step.
    It arms what was pushed (`@{u}`), not `HEAD`, so the commits of steps 2 to 4 change nothing,
    and it asks the forge nothing, so the close never waits for the network. A slice that pushed
    in two repos registers one watch per merge request, each from its own tree. A GitHub pull
    request's URL goes to the same `--mr` (the watch reads the host from the URL and asks through
    `gh`). A push with no merge request is watched as `--ref <branch>`; a pipeline that is
    neither GitLab's nor GitHub's as
    `--check '<command>' --name <name>` (exit 0 green, 1 red, 2 still running). A fix slice a
    watch started registers the next watch the same way, with no flags but the `--name` its
    brief gives (a watch with a name of its own is found by it): it keeps those of the watch
    before it.
    Its last line is `watching <name> · sha <sha> · until <green|merged>`: step 10 writes
    `Next: watching <name> (<merge request URL>)`, and DONE gets one line, "pipeline watched as
    <name>". The pipeline goes under neither FOR ME, OPEN nor LEFT: the watch owns it, and writes
    its own section under `<name>` when the pipeline ends, with this close's LEFT in it. Green
    is `Next: none`; the first red starts one fix slice in the story, marked "(auto)"; a second
    red, a pipeline that never starts and a broken watch are reported to the user there, once, and
    the watch sleeps on what a push, a rerun or the merge can still change: no step tells the user
    to add it again. A merge
    (other than `merge`'s own auto-merge), a release and a message to a person still wait for
    the user's word.
    When `add` fails (exit 1, the reason on stderr: no `glab` on the PATH, or `gh` for a pull
    request, not a merge request's or a pull request's URL, no upstream): say why under OPEN, put the pipeline's link under FOR ME as the step to
    look at, and step 10 writes `Next: none`. Never wait for the pipeline in its place.
9b. **A next session that waits for a time or an event.** When the session step 5 drafted cannot
    start yet, and what it waits for is a time, or an event a command can check (a release branch
    cut on Tuesday morning, a deploy that lands, a file a job writes), neither launch it (step 9.2)
    nor leave it `pending`: save its prompt (step 9.1, with or without `spawn`) and register a
    watch that starts it, from the repo's tree:
    ```sh
    "${CLAUDE_PLUGIN_ROOT}/bin/flowkit-watch" add --story <slug> --name <slug>-<event> \
      --check '<command>' [--at 'YYYY-MM-DD HH:MM'] --says '<the event, in the Waits: words>' \
      --on-green <saved path> [--repo <the next session's repo>]
    ```
    - `--check` exits 0 once the event happened and 2 while it has not; 1 is red, anything else
      an error. For a branch not cut yet: `git ls-remote --exit-code origin refs/heads/<branch>`,
      which exits 2 while the branch is missing.
    - `--at` is the local time from which to ask, when the event has one: until then the watch
      sleeps (no ask, the computer not kept awake). Without `--at` it asks from now.
    - It waits seven days for its result, from now or from `--at`: asked every minute for six
      hours, every tenth minute after. `--deadline 'YYYY-MM-DD[ HH:MM]'` gives another date, 30
      days ahead at most, for an event further away. Never add the same watch again on a schedule
      to stretch a wait.
    - `--says` is the event in plain words, what a `Waits:` line would have said: the app and the
      board's export show it.
    - On green the watch starts the session as it starts any `--on-green` prompt: through the
      capacity gate, an effort above `xhigh` capped, since nobody approved that launch, whether or
      not the user is away. With no green (red, its date passed, a check that keeps failing) its
      section asks the user whether the session still starts, a step that holds that start, and
      `flowkit-watch drop <name>` discards it.
    - **Another session's close** is such an event:
      `--check "grep -q '^## <session> · ' ~/.claude/stories/<its story>.md || exit 2"`. Never for a
      tree that session's own next slice takes: the two would share it.
    Its last line is `watching <name> · …`, ending `· asks from <time>` when `--at` lies ahead:
    step 10 writes `Next: watching <name>`, and DONE gets one line, "<next name> starts on
    <name>: <the event>", with ", from <time>" when the line gave one. A
    wait no command can check (a person's answer, a review, a decision) is the user's: the session
    stays `pending` (step 10) behind a FOR ME step that ends in `Starts: <next name>` (step 7). So
    does one whose `add` failed, with the reason under OPEN: its step asks the user to mark it done
    once the event has happened.
10. **Record the close in the story file**, as the last tool call before the reply. The story's
    slug is the `Story:` of the prompt this session started from (started from a command: of the
    brief in the pick-up block); with none, skip this step. Pipe
    the record into `handoff.py record <slug>`:
    ```
    ## <this session's name> · <date "+%Y-%m-%d %H:%M">
    Session: ${CLAUDE_SESSION_ID} · Repo: <path>
    Resume: cd <path> && claude -r ${CLAUDE_SESSION_ID}
    Did: <one sentence>
    Next: started <name> | queued <name> | pending <name> | watching <name> (<link>) | none
    [Prompt: <saved path> — launch: <launch line>]
    [Waits: <why nothing launched it, one line>]
    <the DONE / FOR ME / OPEN / LEFT of step 7, verbatim>
    ```
    This session's name is the `Session:` of its prompt; with none, `<repo>-<branch>`. `Did` is what
    this session did for the task, in one plain sentence for someone who comes back to it after a
    week: what changed for them, with no branch, commit or path (`The returns page takes a return for
    each line of an order, with a reason.`). The task's page shows it as the close's one line. `Next`
    says what follows:
    - `started <name>` when a session was launched;
    - `queued <name>` when the launch was queued (exit 11): it starts by itself;
    - `pending <name>` when step 5 drafted a prompt, nothing launched it and no watch of step 9b
      starts it. The prompt must be
      saved: if step 9 did not save it, run `handoff.py save-prompt <name>` now, and add the
      `Prompt:` line with the path it printed and the launch line of step 9.1, and under it a
      `Waits:` line with the reason in one line (`the plan needs your yes`, `flowkit-spawn
      exit 6, uncommitted changes`). Something must hold the start, or `record` refuses the close:
      - a FOR ME step of this close, or an open one of an earlier close of the story, that ends in
        `Starts: <name>` (step 7): whatever waits for the user's answer, their hands, a folder to
        trust or their yes to an effort;
      - else, only where the user held the start back themselves (a `/handoff:close` without
        `spawn`, `prompt-only`, "don't spawn", "stop after this slice"), their own word: `Waits:
        your word: <what they said>`. The session then waits with no step, where the user's app or
        `flowkit-start waiting` lists it.
      `handoff.py record` then prints `waiting: <name>`: the session is kept, and the step's Done
      or `flowkit-start next <name>` starts it. No such line means the `Prompt:` line was not in step
      9.1's form, and nothing would start the session: record the heading once more with its
      `Next:`, `Prompt:` and `Waits:` lines alone, put right;
    - `watching <name> (<link>)` when step 9a or 9b registered a watch: the name `flowkit-watch add`
      printed, several joined by `, ` before the one bracket (a watch of step 9b has no link). The story is not done until each
      has its own section. A close that also started a session writes that `Next:` line first
      and this one under it;
    - `none` only when step 5 drafted nothing and step 9a registered no watch: no repo work is left on the story. `Next: none` on the last close (a watch's own section is one), with none of the story's sessions still live,
    is what marks the story done. `handoff.py record` also types `closed <this session's name>`
    into the pane of the story's live `<slug>-report` session, so do not message it yourself;
    without a reporter, the file is the record. Its second line says what that doorbell did:
    `reporter: rung`, `background` (woken), `waiting` (at a prompt, not rung) or `none` (no
    reporter runs). `waiting` or `none` goes into the reply's DONE as one line, so a story
    running without its reporter is seen; never start one by hand (the next spawn does).
