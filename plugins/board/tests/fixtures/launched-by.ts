// Story files and who launched each, as its first `> launched` line says it (null where that line
// names nobody, where a section stands above it, and with no such line): a copy of handoff's own
// fixture, tests/fixtures/launched-by.json, which test_cli.py holds it to. The board's parseStory reads
// each so, and a reader of these lines in handoff is held to the same cases.
export default [
  {
    "case": "a session launched it: its name and its id",
    "story": "# a\nChain end: a branch per idea\n> workspace a-s1 · 2026-12-03 21:33 · billing\n> launched a-s1 · 2026-12-03 21:33 · by billing-coord (11111111-2222-3333-4444-555555555555)\n",
    "creator": {
      "kind": "session",
      "name": "billing-coord",
      "session": "11111111-2222-3333-4444-555555555555"
    }
  },
  {
    "case": "a name is one word of letters, digits, dots, underscores and dashes",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by Coord_2.b-x (11111111-2222-3333-4444-555555555555)\n",
    "creator": {
      "kind": "session",
      "name": "Coord_2.b-x",
      "session": "11111111-2222-3333-4444-555555555555"
    }
  },
  {
    "case": "a session whose name is not one word: its id alone",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by a session (aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee)\n",
    "creator": {
      "kind": "session",
      "name": null,
      "session": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    }
  },
  {
    "case": "you, from outside any session: an app, a terminal, a script",
    "story": "> launched a-report · 2026-12-03 21:33 · by you\n> launched a-s1 · 2026-12-03 21:33 · by you\n",
    "creator": {
      "kind": "you",
      "name": null,
      "session": null
    }
  },
  {
    "case": "a session named you is a session",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by you (aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee)\n",
    "creator": {
      "kind": "session",
      "name": "you",
      "session": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    }
  },
  {
    "case": "a watch's launch: its arm",
    "story": "> launched a-fix-1 · 2026-12-03 21:33 · launched-by: watch app!7#2\n",
    "creator": {
      "kind": "watch",
      "name": "app!7#2",
      "session": null
    }
  },
  {
    "case": "a later launch does not change who made the story",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by you\n\n## a-s1 · 2026-12-03 22:10\nNext: started a-s2\n\n> launched a-s2 · 2026-12-03 22:11 · by a-s1 (0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d)\n",
    "creator": {
      "kind": "you",
      "name": null,
      "session": null
    }
  },
  {
    "case": "lines that end in CR LF",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by billing-coord (11111111-2222-3333-4444-555555555555)\r\n",
    "creator": {
      "kind": "session",
      "name": "billing-coord",
      "session": "11111111-2222-3333-4444-555555555555"
    }
  },
  {
    "case": "a heading with no time is no section",
    "story": "# a\n\n## The plan\n1. build it\n\n> launched a-s1 · 2026-12-03 21:33 · by you\n",
    "creator": {
      "kind": "you",
      "name": null,
      "session": null
    }
  },
  {
    "case": "a line from before names nobody",
    "story": "> launched a-s1 · 2026-11-29 02:35\n",
    "creator": null
  },
  {
    "case": "the first line decides, though a later one names who launched",
    "story": "> launched a-report · 2026-12-03 21:33\n> launched a-s1 · 2026-12-03 21:33 · by you\n",
    "creator": null
  },
  {
    "case": "who launched but no time: none of the forms",
    "story": "> launched a-s1 · by you\n",
    "creator": null
  },
  {
    "case": "a name with no id: none of the forms",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by billing-coord\n",
    "creator": null
  },
  {
    "case": "who launched ends the line",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by you · later\n",
    "creator": null
  },
  {
    "case": "a lone CR ends no line",
    "story": "> launched a-s1 · 2026-12-03 21:33 · by you\r## a-s1 · 2026-12-03 21:40\n",
    "creator": null
  },
  {
    "case": "a close above the first launch: the story was started by hand",
    "story": "# a\n\n## a-s1 · 2026-12-03 21:00\nNext: started a-s2\n\n> launched a-s2 · 2026-12-03 21:33 · by a-s1 (0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d)\n",
    "creator": null
  },
  {
    "case": "a watch's section above it, as a close",
    "story": "## app!7 · 2026-12-03 21:00\nWatch: pipeline green\nNext: none\n\n> launched a-s2 · 2026-12-03 21:33 · launched-by: watch app!7\n",
    "creator": null
  },
  {
    "case": "a final report above it, as a close",
    "story": "## Final report · 2026-12-03 21:00\nDONE\n- all of it\n\n> launched a-s2 · 2026-12-03 21:33 · by you\n",
    "creator": null
  },
  {
    "case": "a review's findings above it, as a close",
    "story": "## a-review — findings · 2026-12-03 21:00\n1. a finding\n\n> launched a-s1 · 2026-12-03 21:33 · by you\n",
    "creator": null
  },
  {
    "case": "no launched line",
    "story": "## a-s1 · 2026-12-03 21:33\nNext: none\n",
    "creator": null
  },
  {
    "case": "no launched line and no close: a draft",
    "story": "a prompt draft\n",
    "creator": null
  }
]
