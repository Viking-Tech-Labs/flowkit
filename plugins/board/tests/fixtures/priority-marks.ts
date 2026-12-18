// Story files and your priority mark on the task: a copy of handoff's own fixture,
// tests/fixtures/priority-marks.json, which test_cli.py holds it to. handoff's backend.py (priority_mark) and
// the board's parseStory (a story's markedPriority: true for `on`) read each the same.
export default [
  {
    "case": "no line, no mark",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n## st-s1 · 2026-12-18 11:00\nNext: none\nDONE - landed\n",
    "mark": null
  },
  {
    "case": "your mark",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n",
    "mark": "on"
  },
  {
    "case": "the last line counts: off",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n> priority off · 2026-12-18 10:05 · by lead-coord (0a1b2c3d-0000-4000-8000-00000000000d)\n",
    "mark": "off"
  },
  {
    "case": "the last line counts: on again",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority off · 2026-12-18 10:05 · by lead-coord (0a1b2c3d-0000-4000-8000-00000000000d)\n> priority on · 2026-12-18 10:30 · by you\n",
    "mark": "on"
  },
  {
    "case": "a close after the mark ends nothing",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n## st-s1 · 2026-12-18 11:00\nNext: none\nDONE - landed\n",
    "mark": "on"
  },
  {
    "case": "a final report ends the mark with the task",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n## st-s1 · 2026-12-18 11:00\nNext: none\nDONE - landed\n## Final report · 2026-12-18 12:00\n1. nothing left\n",
    "mark": null
  },
  {
    "case": "a final report ends an off too",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority off · 2026-12-18 10:05 · by lead-coord (0a1b2c3d-0000-4000-8000-00000000000d)\n## Final report · 2026-12-18 12:00\n1. nothing left\n",
    "mark": null
  },
  {
    "case": "a final report asked early ends nothing",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n## Final report · 2026-12-18 12:00 (asked early)\n1. a cut\n",
    "mark": "on"
  },
  {
    "case": "nor does its other heading",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n## Final report (asked early) · 2026-12-18 12:00\n1. a cut\n",
    "mark": "on"
  },
  {
    "case": "a mark after a final report is a new one",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n## Final report · 2026-12-18 12:00\n1. nothing left\n> priority on · 2026-12-18 12:30 · by you\n",
    "mark": "on"
  },
  {
    "case": "a final report's heading with a CRLF ending",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n## Final report · 2026-12-18 12:00\r\n1. done\r\n",
    "mark": null
  },
  {
    "case": "a heading with no time is no final report",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\n## Final report\n",
    "mark": "on"
  },
  {
    "case": "a lone CR ends no line",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority on · 2026-12-18 09:05 · by you\r## Final report · 2026-12-18 12:00\n",
    "mark": "on"
  },
  {
    "case": "a quoted or indented line is none",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\nFOR ME - 1. Mark it: `> priority on · 2026-12-18 09:05 · by you`\n   > priority on · 2026-12-18 09:05 · by you\n",
    "mark": null
  },
  {
    "case": "a word that is not on or off is none",
    "text": "> launched st-s1 · 2026-12-18 09:00 · by you\n> priority maybe · 2026-12-18 09:05 · by you\n> priority on\n",
    "mark": null
  }
]
