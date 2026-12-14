// Story files of a task `t` (and `o`, another task where one is given), the sessions that run (Claude Code's status of
// each, `ended` for one that ended) and what the board's card of `t` reads at a time: a copy of handoff's own fixture,
// tests/fixtures/launched-runs.json, which test_cli.py holds it to. A session a `> launched` line names is its task's
// while it runs (195): the board's cardOf gives `state` and lists `listed`; handoff's story_over is the card done.
export default [
  {
    "case": "a session launched below a final report, at work: the task's, running again",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "busy"
    },
    "at": "2026-12-14 12:40",
    "state": "running",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "the same, asking",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "waiting"
    },
    "at": "2026-12-14 12:40",
    "state": "needs-you",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "the same, idle in the ten minutes after its launch: starting",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 12:40",
    "state": "running",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "the same, idle past them: stalled",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 12:50",
    "state": "stalled",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "the same once it closed: as its sections say",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n## t-talk · 2026-12-14 12:52\nNext: none\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "a close in its launch's own minute ends it",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n## t-talk · 2026-12-14 12:33\nNext: none\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "a close of its name before the launch is an earlier session's",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## t-talk · 2026-12-14 11:00\nNext: none\n\n## Final report · 2026-12-14 11:30\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "stalled",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "gone with no close: the final report stands",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {},
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": []
  },
  {
    "case": "ended with no close: the final report stands",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "ended"
    },
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "a discarded line of its name below the launch ends it",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n> discarded t-talk · 2026-12-14 12:40 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "launched again after a discard: the newest launch counts",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 11:00 · by you\n> discarded t-talk · 2026-12-14 11:05 · by you\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "stalled",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "the task's reporter is none of this",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-report · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-report": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": [
      "t-report"
    ]
  },
  {
    "case": "launched in another task since: that task's",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": "## o-s1 · 2026-12-14 08:00\nNext: none\n\n> launched t-talk · 2026-12-14 13:00 · by you\n",
    "sessions": {
      "t-talk": "busy"
    },
    "at": "2026-12-14 13:05",
    "state": "done",
    "listed": []
  },
  {
    "case": "launched in another task before: this one's",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": "## o-s1 · 2026-12-14 08:00\nNext: none\n\n> launched t-talk · 2026-12-14 12:00 · by you\n",
    "sessions": {
      "t-talk": "busy"
    },
    "at": "2026-12-14 13:05",
    "state": "running",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "closed in another task since its launch: done here",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": "## t-talk · 2026-12-14 12:45\nNext: none\n",
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "done",
    "listed": []
  },
  {
    "case": "launched into the task by a session of another, whose close names it after: the task's",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": "## o-s1 · 2026-12-14 12:35\nNext: started t-talk\n",
    "sessions": {
      "t-talk": "busy"
    },
    "at": "2026-12-14 12:40",
    "state": "running",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "a close here started a session launched into another task: running while it runs there",
    "story": "## t-s1 · 2026-12-14 12:35\nNext: started o-talk\n",
    "other": "## o-s0 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched o-talk · 2026-12-14 12:33 · by you\n",
    "sessions": {
      "o-talk": "idle"
    },
    "at": "2026-12-14 13:10",
    "state": "running",
    "listed": []
  },
  {
    "case": "the same once it is gone: no session, no close",
    "story": "## t-s1 · 2026-12-14 12:35\nNext: started o-talk\n",
    "other": "## o-s0 · 2026-12-14 09:00\nNext: none\n\n## Final report · 2026-12-14 10:00\n> launched o-talk · 2026-12-14 12:33 · by you\n",
    "sessions": {},
    "at": "2026-12-14 13:10",
    "state": "stalled",
    "listed": []
  },
  {
    "case": "launched below a close that says Next: none, at work",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "busy"
    },
    "at": "2026-12-14 12:40",
    "state": "running",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "the same, idle past the ten minutes: stalled",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: none\n\n> launched t-talk · 2026-12-14 12:33 · by you\n",
    "other": null,
    "sessions": {
      "t-talk": "idle"
    },
    "at": "2026-12-14 12:50",
    "state": "stalled",
    "listed": [
      "t-talk"
    ]
  },
  {
    "case": "launched by a close whose Next: names another session, at work",
    "story": "> launched t-s3 · 2026-12-14 10:00 · by you\n## t-s2 · 2026-12-14 10:01\nNext: started t-s4\n\n## t-s4 · 2026-12-14 11:00\nNext: none\n",
    "other": null,
    "sessions": {
      "t-s3": "busy"
    },
    "at": "2026-12-14 11:30",
    "state": "running",
    "listed": [
      "t-s3"
    ]
  },
  {
    "case": "named by the first of two Next: lines, started over watching, at work",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: started t-s2\nNext: watching app!7\n\n## app!7 · 2026-12-14 09:30\nWatch: green 09:30\nNext: none\n",
    "other": null,
    "sessions": {
      "t-s2": "busy"
    },
    "at": "2026-12-14 10:00",
    "state": "running",
    "listed": [
      "t-s2"
    ]
  },
  {
    "case": "started over watching: the start owes its close as the watch does",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: started t-s2\nNext: watching app!7\n",
    "other": null,
    "sessions": {
      "t-s2": "idle"
    },
    "at": "2026-12-14 10:00",
    "state": "stalled",
    "listed": [
      "t-s2"
    ]
  },
  {
    "case": "started twice: both owe a close",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: started t-s2\nNext: started t-s3\n\n## t-s3 · 2026-12-14 09:30\nNext: none\n",
    "other": null,
    "sessions": {
      "t-s2": "busy"
    },
    "at": "2026-12-14 10:00",
    "state": "running",
    "listed": [
      "t-s2"
    ]
  },
  {
    "case": "started over pending: the start at work",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: started t-s2\nNext: pending t-s3\n",
    "other": null,
    "sessions": {
      "t-s2": "busy"
    },
    "at": "2026-12-14 10:00",
    "state": "running",
    "listed": [
      "t-s2"
    ]
  },
  {
    "case": "started over pending: once the start closed, the pending start is left",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: started t-s2\nNext: pending t-s3\n\n## t-s2 · 2026-12-14 09:30\nNext: pending t-s3\n",
    "other": null,
    "sessions": {},
    "at": "2026-12-14 10:00",
    "state": "needs-you",
    "listed": []
  },
  {
    "case": "a pending start above Next: none is left",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: pending t-s2\nNext: none\n",
    "other": null,
    "sessions": {},
    "at": "2026-12-14 10:00",
    "state": "needs-you",
    "listed": []
  },
  {
    "case": "finished tasks whose launched sessions are gone stay done",
    "story": "## t-s1 · 2026-12-14 09:00\nNext: started t-s2\n\n> launched t-s2 · 2026-12-14 09:00 · by you\n## t-s2 · 2026-12-14 10:00\nNext: none\n\n> launched t-talk · 2026-12-14 11:00 · by you\n",
    "other": null,
    "sessions": {},
    "at": "2026-12-14 13:00",
    "state": "done",
    "listed": []
  },
  {
    "case": "a task with no close yet reads as before: gone with no close is a stall",
    "story": "> launched t-s1 · 2026-12-14 09:00 · by you\n",
    "other": null,
    "sessions": {},
    "at": "2026-12-14 10:00",
    "state": "stalled",
    "listed": []
  }
]
