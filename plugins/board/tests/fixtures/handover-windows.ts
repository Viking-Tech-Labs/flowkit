// Story files with `> handover` lines and closes with a title in front of their session's name: the names of
// their sections, and each hand-over's window (its sections' names and their request links, in their order). A
// copy of handoff's own fixture, tests/fixtures/handover-windows.json, which test_cli.py holds it to. handoff's
// story_read and story_windows and the board's parseStory and windowsOf read each the same.
export default [
  {
    "case": "a title in front of the session's name: that session's close",
    "story": "# a\n> handover 0000000a · a-rebase · 2026-12-17 00:20\n> launched a-rebase · 2026-12-17 00:24 · by you\n## Rebase onto develop · a-rebase · 2026-12-17 01:25\nNext: watching a!7#2\nMR: https://gitlab.com/g/p/-/merge_requests/7\n",
    "sections": [
      "a-rebase"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": "a-rebase",
        "sections": [
          "a-rebase"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/7"
        ]
      }
    ]
  },
  {
    "case": "a title that holds a ` · ` itself",
    "story": "# a\n> handover 0000000a · a-rebase · 2026-12-17 00:20\n> launched a-rebase · 2026-12-17 00:24 · by you\n## Rebase · onto develop · a-rebase · 2026-12-17 01:25\nNext: none\n\n",
    "sections": [
      "a-rebase"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": "a-rebase",
        "sections": [
          "a-rebase"
        ],
        "links": []
      }
    ]
  },
  {
    "case": "a title, and an aside after the name",
    "story": "# a\n> launched a-s1 · 2026-12-17 00:24 · by you\n## Second round (late) · a-s1 (re-pointed at develop) · 2026-12-17 01:25\nNext: none\n\n",
    "sections": [
      "a-s1"
    ],
    "windows": []
  },
  {
    "case": "last words that are no session of the file: the heading by all its words",
    "story": "# a\n> handover 0000000a · a-s1 · 2026-12-17 00:20\n> launched a-s1 · 2026-12-17 00:24 · by you\n## Rebase · a-s9 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/7\n",
    "sections": [
      "Rebase · a-s9"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": "a-s1",
        "sections": [
          "Rebase · a-s9"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/7"
        ]
      }
    ]
  },
  {
    "case": "a note with no `Next:` line is no close, whoever it names; the close comes later",
    "story": "# a\n> handover 0000000a · a-s1 · 2026-12-17 00:20\n> launched a-s1 · 2026-12-17 00:24 · by you\n## Note for the team (paste-ready) · a-s1 · 2026-12-17 01:00\nPost it once https://gitlab.com/g/p/-/merge_requests/8 has merged.\n\n## a-s1 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/7\n",
    "sections": [
      "Note for the team (paste-ready) · a-s1",
      "a-s1"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": "a-s1",
        "sections": [
          "Note for the team (paste-ready) · a-s1",
          "a-s1"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/8",
          "https://gitlab.com/g/p/-/merge_requests/7"
        ]
      }
    ]
  },
  {
    "case": "a session that only a `Next:` line above the hand-over names",
    "story": "# a\n## a-s1 · 2026-12-17 01:25\nNext: started a-s2\n\n> handover 0000000b · into · 2026-12-17 00:20\n## The copy · a-s2 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/9\n",
    "sections": [
      "a-s1",
      "a-s2"
    ],
    "windows": [
      {
        "id": "0000000b",
        "name": null,
        "sections": [
          "a-s2"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/9"
        ]
      }
    ]
  },
  {
    "case": "a titled close below a later hand-over's line closes its own target",
    "story": "# a\n> handover 0000000a · a-s1 · 2026-12-17 00:20\n> launched a-s1 · 2026-12-17 00:24 · by you\n> handover 0000000b · a-s2 · 2026-12-17 00:20\n> launched a-s2 · 2026-12-17 00:24 · by you\n## a-s2 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/2\n## The export · a-s1 · 2026-12-17 01:25\nNext: started a-s3\nMR: https://gitlab.com/g/p/-/merge_requests/1\n## a-s3 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/3\n",
    "sections": [
      "a-s2",
      "a-s1",
      "a-s3"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": "a-s1",
        "sections": [
          "a-s1",
          "a-s3"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/1",
          "https://gitlab.com/g/p/-/merge_requests/3"
        ]
      },
      {
        "id": "0000000b",
        "name": "a-s2",
        "sections": [
          "a-s2",
          "a-s1",
          "a-s3"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/2",
          "https://gitlab.com/g/p/-/merge_requests/1",
          "https://gitlab.com/g/p/-/merge_requests/3"
        ]
      }
    ]
  },
  {
    "case": "a follow-up into a task takes its next close, a later line's launch aside",
    "story": "# a\n## a-s0 · 2026-12-17 01:25\nNext: started a-s1\n\n> handover 0000000a · into · 2026-12-17 00:20\n> handover 0000000b · a-s2 · 2026-12-17 00:20\n> launched a-s2 · 2026-12-17 00:24 · by you\n## a-s2 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/2\n## a-s1 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/1\n",
    "sections": [
      "a-s0",
      "a-s2",
      "a-s1"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": null,
        "sections": [
          "a-s1"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/1"
        ]
      },
      {
        "id": "0000000b",
        "name": "a-s2",
        "sections": [
          "a-s2",
          "a-s1"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/2",
          "https://gitlab.com/g/p/-/merge_requests/1"
        ]
      }
    ]
  },
  {
    "case": "people's lines and a review's findings give no link; a link named twice is one",
    "story": "# a\n> handover 0000000a · a-s1 · 2026-12-17 00:20\n> launched a-s1 · 2026-12-17 00:24 · by you\n## a-s1 · 2026-12-17 01:25\nNext: none\nMR: https://gitlab.com/g/p/-/merge_requests/1, and https://gitlab.com/g/p/-/merge_requests/1 again.\n> told a-s1 · 2026-12-17 01:30 · see https://gitlab.com/g/p/-/merge_requests/4\n## a-s1-review — findings · 2026-12-17 02:00\n1. https://gitlab.com/g/p/-/merge_requests/5\n",
    "sections": [
      "a-s1"
    ],
    "windows": [
      {
        "id": "0000000a",
        "name": "a-s1",
        "sections": [
          "a-s1"
        ],
        "links": [
          "https://gitlab.com/g/p/-/merge_requests/1"
        ]
      }
    ]
  }
]
