// Story files and the starts their last close leaves for the user (`Next: pending`, less those a
// `> discarded` line below that close ended): a copy of handoff's own fixture,
// tests/fixtures/last-close.json, which test_cli.py holds it to. handoff's left_pending and the
// board's pendingOf read each the same.
export default [
  {
    "case": "a close that left one start",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "several, a note in brackets dropped",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2, a-s3 (saved prompts)\n",
    "left": [
      "a-s2",
      "a-s3"
    ]
  },
  {
    "case": "the word in any case",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: Pending a-s2\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a heading's note in brackets: the same close",
    "story": "## a-s1 (re-pointed) · 2026-12-01 09:30\nNext: pending a-s2\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "every Next line of a close counts for its own kind",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\nNext: none\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a pending one after another",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: started a-s2\nNext: pending a-s3\n",
    "left": [
      "a-s3"
    ]
  },
  {
    "case": "a pending one above a watch",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\nNext: watching app!7\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a later close counts, a watch's section among them",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n\n## app!7 · 2026-12-01 09:40\nWatch: green\nNext: none\n",
    "left": []
  },
  {
    "case": "a final report is no close",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n\n## Final report · 2026-12-01 10:00\nNext: none\nFOR ME\n1. start a-s2\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "another heading ends a close's lines",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n\n## Addendum\nNext: none\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a review's findings are no close",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n\n## review — findings · 2026-12-01 09:45\nNext: none\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a discarded start",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2, a-s3\n> discarded a-s2 · 2026-12-01 09:50 · by you\n",
    "left": [
      "a-s3"
    ]
  },
  {
    "case": "a discard below a final report or another heading",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2, a-s3\n\n## Final report · 2026-12-01 10:00\n> discarded a-s2 · 2026-12-01 10:05 · by you\n\n## Notes\n> discarded a-s3 · 2026-12-01 10:06 · by a-coord: done by hand\n",
    "left": []
  },
  {
    "case": "a close that leaves the name again after its discard",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n> discarded a-s2 · 2026-12-01 09:50 · by you\n\n## a-s1 · 2026-12-01 10:30\nNext: pending a-s2\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a discard above the close is none",
    "story": "> discarded a-s2 · 2026-12-01 09:00 · by you\n## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "a line ends at a line feed alone: a carriage return in it ends nothing",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\nFOR ME\n- the bar went 10%\rNext: none\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "nor does a line separator of Unicode's: it makes no heading",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\n> discarded a-s9 · 2026-12-01 09:40 · by you: x\u2028## a-s3 · 2026-12-01 09:41\n",
    "left": [
      "a-s2"
    ]
  },
  {
    "case": "no close, no start",
    "story": "# a plan\n\nNext: pending a-s2\n",
    "left": []
  },
  {
    "case": "a watch's end that left a start, then the section of that watch added again: no start is left",
    "story": "## cut · 2026-12-07 10:00\nWatch: check red: not yet 10:00 · sha abc1234 · 0 min\nNext: pending st-rerun\nPrompt: /Users/me/.claude/spawned/st-rerun.md — launch: cd /Users/me/repo && claude -n st-rerun \"$(cat /Users/me/.claude/spawned/st-rerun.md)\"\nWaits: the watch cut ended with no green: check red: not yet\nDONE - nothing new\nFOR ME - 1. check red: not yet: cut; start st-rerun yourself: `cd /Users/me/repo && claude -n st-rerun \"$(cat /Users/me/.claude/spawned/st-rerun.md)\"`\n   What happened: check red: not yet at 10:00.\n   Why you: the watch starts a fix slice for a merge or pull request alone, and the red of a check or a branch ends it.\n   What to do: see what it waited for.\nOPEN - check red: not yet\nLEFT - see the close that registered this watch\n\n## cut (re-armed as cut#2) · 2026-12-07 10:20\nWatch: re-armed as cut#2 10:20 · sha abc1234\nNext: watching cut#2\nDONE - cut#2 watches again and starts st-rerun on green: what cut left you at 10:00 (check red: not yet) is the watch's again\nFOR ME - nothing new\nOPEN - nothing\nLEFT - see the close that registered this watch\n\n",
    "left": []
  }
]
