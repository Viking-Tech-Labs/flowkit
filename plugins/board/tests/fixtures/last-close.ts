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
    "case": "the last Next line of a close counts",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: pending a-s2\nNext: none\n",
    "left": []
  },
  {
    "case": "a pending one after another",
    "story": "## a-s1 · 2026-12-01 09:30\nNext: started a-s2\nNext: pending a-s3\n",
    "left": [
      "a-s3"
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
  }
]
