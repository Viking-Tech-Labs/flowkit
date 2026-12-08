---
name: back
description: Clear the away flag, so sessions ask the user again instead of deciding unattended, and show which sessions wait on them now. Use when the user types /handoff:back, or says they are back.
---

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" self` for this session's name, then
`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/handoff.py" back --by "<name>"` (the name in quotes;
without a name, `back` alone), and relay its lines: the flag is off, and when `back_cmd=` of
`handoff.conf` is set, how the user's own command ran (`back_cmd: ran`, or `back_cmd: failed
(<why>); …`), then, where the night gate
denied permission prompts while they were away, `denied while away:` and a line per prompt (when,
which session, where, what it wanted, and whether that denial stopped the session), as they are:
those steps were left out, and a stopped session waits for them to carry on. Then one line per
session waiting on the user right now (or `nobody waits on you`), so they know where to go first.
Every session hears at its next
turn that the flag was cleared, by whom and when. Then say that whatever was decided while they
were away is marked "(auto)" in the closes recorded under `~/.claude/stories/` (each close's
`Decided alone: …` line in its DONE) and in the repos' pick-up blocks, for them to review.
