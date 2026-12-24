// Story files, a session's name and the story it works for (null: none): a copy of handoff's own fixture,
// tests/fixtures/owner.json, which test_cli.py holds it to. handoff's story_holding (its Stop hook's net) and the
// board's ownerOf (whose card a session stands on) read each the same.
export default [
  {
    "case": "the story of its close, though an older close of another promised it",
    "stories": {
      "older": "## o-s1 · 2026-12-09 09:00\nDONE\n- built\nNext: started shop-s2\n",
      "shop": "## shop-s2 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "a promise newer than its close takes it to the story of the promise",
    "stories": {
      "older": "## shop-s2 · 2026-12-09 09:00\nDONE\n- built\nNext: none\n",
      "shop": "## shop-s1 · 2026-12-09 10:00\nDONE\n- built\nNext: started shop-s2\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "a launch newer than its close takes it",
    "stories": {
      "older": "## shop-s2 · 2026-12-09 09:00\nDONE\n- built\nNext: none\n",
      "shop": "> launched shop-s2 · 2026-12-09 10:00 · by you\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "a promise newer than its launch does not: a launcher's close names what it started for another story",
    "stories": {
      "coord": "## c-s1 · 2026-12-09 10:30\nDONE\n- built\nNext: started shop-s2\n",
      "shop": "> launched shop-s2 · 2026-12-09 10:00 · by you\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "launched in the minute of its close: the launch",
    "stories": {
      "older": "## shop-s2 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n",
      "shop": "> launched shop-s2 · 2026-12-09 10:00 · by you\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "closed since its launch, in another story",
    "stories": {
      "older": "> launched shop-s2 · 2026-12-09 09:00 · by you\n",
      "shop": "## shop-s2 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "named by a promise alone",
    "stories": {
      "shop": "## shop-s1 · 2026-12-09 10:00\nDONE\n- built\nNext: pending shop-s2\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "a close with a title in front of its name",
    "stories": {
      "shop": "> launched shop-s2 · 2026-12-09 09:00 · by you\n## The till · shop-s2 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n"
    },
    "name": "shop-s2",
    "story": "shop"
  },
  {
    "case": "a review's findings are no close",
    "stories": {
      "shop": "## shop-s1 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n## shop-s2 — findings · 2026-12-09 10:30\n1. a finding\n"
    },
    "name": "shop-s2",
    "story": null
  },
  {
    "case": "another session whose name begins with its name",
    "stories": {
      "shop": "> launched shop-s20 · 2026-12-09 09:00 · by you\n## shop-s20 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n"
    },
    "name": "shop-s2",
    "story": null
  },
  {
    "case": "a session that no story names",
    "stories": {
      "shop": "## shop-s1 · 2026-12-09 10:00\nDONE\n- built\nNext: none\n"
    },
    "name": "notes",
    "story": null
  }
]
