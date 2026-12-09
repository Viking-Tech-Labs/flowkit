// Story files and when a session's close is recorded in one: a copy of handoff's own fixture,
// tests/fixtures/closed.json, which test_cli.py holds it to. handoff's closed_in (`flowkit-session
// tell` refuses a line) and the board's closedOf (a session's `closedAt`) read each the same.
export default [
  {
    "case": "a close of its name since it started",
    "story": "## s4 · 2026-12-09 10:05\nNext: none\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": "2026-12-09 10:05"
  },
  {
    "case": "a close in the minute it started counts",
    "story": "## s4 · 2026-12-09 10:00\nNext: none\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": "2026-12-09 10:00"
  },
  {
    "case": "a close before it started is an earlier session's of that name",
    "story": "## s4 · 2026-12-09 09:59\nNext: none\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": null
  },
  {
    "case": "another session's close",
    "story": "## s5 · 2026-12-09 10:05\nNext: none\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": null
  },
  {
    "case": "a review's findings are no close",
    "story": "## s4 — findings · 2026-12-09 10:05\n1. a finding\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": null
  },
  {
    "case": "the newest of two",
    "story": "## s4 · 2026-12-09 10:05\nNext: none\n\n## s4 · 2026-12-09 10:20\nNext: none\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": "2026-12-09 10:20"
  },
  {
    "case": "a note in brackets after the name",
    "story": "## s4 (opus/max) · 2026-12-09 10:05\nNext: none\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": "2026-12-09 10:05"
  },
  {
    "case": "a launch line is no close",
    "story": "> launched s4 · 2026-12-09 10:05 · by you\n",
    "name": "s4",
    "startedAt": "2026-12-09 10:00:30",
    "closedAt": null
  }
]
