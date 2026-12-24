// Story texts and the FOR ME steps the board reads in each, with their tick keys, as stepsOf gives them:
// a copy of handoff's own fixture, tests/fixtures/for-me.json, which test_cli.py holds this copy to.
// handoff's record reads the steps and their keys the same way (story_read, story_steps), held to the
// same cases, so that it refuses a FOR ME line by the keys the board ticks.
export default [
  {
    "case": "numbered items; an indented line goes on with the step before, an indented bullet too, and so does a number indented four spaces",
    "story": "## s1 · 2026-12-07 10:00\nSession: x · Repo: /r\nNext: started s2\n\nDONE\n- the branch is pushed\n\nFOR ME\n1. Approve the pull request when the review is in.\n2. Tap through the new screen on the device,\n   then say which of the two layouts stays.\n   - the first layout is the old one\n3) Run the migration.\n 10. Read the notes.\n    4. Four spaces in.\n\nOPEN\n- nothing blocked\n",
    "steps": [
      {
        "key": "st|s1|approve the pull request when the review is in.",
        "text": "Approve the pull request when the review is in."
      },
      {
        "key": "st|s1|tap through the new screen on the device, then say which of the two layouts stays. - the first layout is the old one",
        "text": "Tap through the new screen on the device, then say which of the two layouts stays. - the first layout is the old one"
      },
      {
        "key": "st|s1|run the migration.",
        "text": "Run the migration."
      },
      {
        "key": "st|s1|read the notes. 4. four spaces in.",
        "text": "Read the notes. 4. Four spaces in."
      }
    ],
    "ids": ["4b64acecd9", "567ec689e4", "1e2141818c", "b4cafdf261"]
  },
  {
    "case": "a heading in bold, a step's bold taken out; bullets of either kind; a step that is only bold is none",
    "story": "## s1 · 2026-12-07 10:00\n**FOR ME**\n- **Merge** the branch.\n* Restart the app.\n- **\n",
    "steps": [
      {
        "key": "st|s1|merge the branch.",
        "text": "Merge the branch."
      },
      {
        "key": "st|s1|restart the app.",
        "text": "Restart the app."
      }
    ],
    "ids": ["aea41e1c00", "704e5613b6"]
  },
  {
    "case": "a first step on the heading's own line, after a colon, a dash or a long dash",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME: Push main.\n2. Push the tags.\n\n## s2 · 2026-12-07 11:00\n**FOR ME** - Tick the box.\n\n## s3 · 2026-12-07 12:00\nFOR ME — Read the report.\n",
    "steps": [
      {
        "key": "st|s3|read the report.",
        "text": "Read the report."
      },
      {
        "key": "st|s2|tick the box.",
        "text": "Tick the box."
      },
      {
        "key": "st|s1|push main.",
        "text": "Push main."
      },
      {
        "key": "st|s1|push the tags.",
        "text": "Push the tags."
      }
    ],
    "ids": ["9ed19a4609", "61664abcad", "95825afb19", "e2bb3a36de"]
  },
  {
    "case": "a line that is only a marker is no step; one with a sentence after its stop is",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n- Nothing.\n- None for now\n- n/a\n- No steps left\n- Nothing now. At the gate: your word.\n\n## s2 · 2026-12-07 11:00\nFOR ME: Nothing\n",
    "steps": [
      {
        "key": "st|s1|nothing now. at the gate: your word.",
        "text": "Nothing now. At the gate: your word."
      }
    ],
    "ids": ["cf1d5055ee"]
  },
  {
    "case": "DONE, OPEN, LEFT, a Next: line and another heading end the block; a blank line or a note in it does not",
    "story": "## s1 · 2026-12-07 10:00\nDONE\n- 1. not a step: DONE comes first\nFOR ME\n1. First.\n\nMR: https://gitlab.com/g/p/-/merge_requests/12\n2. Second.\nOPEN: nothing\n3. Not a step: OPEN ended the block.\nFOR ME\n4. Third.\nLEFT - the rest\n5. Not a step: LEFT ended the block.\nFOR ME\n6. Fourth.\nNext: none\n7. Not a step: the Next line ended the block.\nFOR ME\n8. Fifth.\n## Notes\n9. Not a step: another heading ends the section.\n",
    "steps": [
      {
        "key": "st|s1|first.",
        "text": "First."
      },
      {
        "key": "st|s1|second.",
        "text": "Second."
      },
      {
        "key": "st|s1|third.",
        "text": "Third."
      },
      {
        "key": "st|s1|fourth.",
        "text": "Fourth."
      },
      {
        "key": "st|s1|fifth.",
        "text": "Fifth."
      }
    ],
    "ids": ["d53b7e2515", "07a17a1b3f", "6796a951d2", "57c94992d9", "2e036ded93"]
  },
  {
    "case": "a step listed again stands once, under its newest section; its key is in lower case with its spaces squeezed, and a section's name loses its trailing (…)",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Approve   PR 25.\n2. Run the migration.\n\n## s2 (re-pointed to main) · 2026-12-07 11:00\nFOR ME\n1. approve pr 25.\n",
    "steps": [
      {
        "key": "st|s2|approve pr 25.",
        "text": "approve pr 25."
      },
      {
        "key": "st|s1|run the migration.",
        "text": "Run the migration."
      }
    ],
    "ids": ["666c10b034", "1e2141818c"]
  },
  {
    "case": "the cut: the newest Final report and every section after it",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Gone with the report.\n2. Kept by the report.\n\n## Final report · 2026-12-07 12:00\nFOR ME\n1. Kept by the report.\n\n## s2 · 2026-12-07 13:00\nFOR ME\n1. New after the report.\n",
    "steps": [
      {
        "key": "st|s2|new after the report.",
        "text": "New after the report."
      },
      {
        "key": "st|Final report|kept by the report.",
        "text": "Kept by the report."
      }
    ],
    "ids": ["4496b61b6b", "db281fd068"]
  },
  {
    "case": "a review's findings are no section, and their lines belong to none",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Merge it.\n\n## s1 — findings · 2026-12-07 10:30\nFOR ME\n1. Not a step: a finding.\n",
    "steps": [
      {
        "key": "st|s1|merge it.",
        "text": "Merge it."
      }
    ],
    "ids": ["b5a6826cc8"]
  },
  {
    "case": "a watch's section: the step on the heading's line keeps its number",
    "story": "## st-watch · 2026-12-07 14:00\nWatch: pipeline red 13:58 · sha abc1234 · 12 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline red\nFOR ME - 1. the pipeline is red: https://gitlab.com/g/p/-/merge_requests/12\nOPEN - nothing\nLEFT - nothing left\n",
    "steps": [
      {
        "key": "st|st-watch|1. the pipeline is red: https://gitlab.com/g/p/-/merge_requests/12",
        "text": "1. the pipeline is red: https://gitlab.com/g/p/-/merge_requests/12"
      }
    ],
    "ids": ["cdc1cb4464"]
  },
  {
    "case": "a line ends at a line feed alone: a carriage return or a line separator in a line, or at its end, makes it no item",
    "story": "## s1 · 2026-12-07 10:00\r\nNext: none\r\nFOR ME\r\n1. Push main.\r\n\r\n## s2 · 2026-12-07 11:00\nFOR ME\n1. Push\rthe tags.\n2. Tap the\u2028button.\n3. Merge it.\n",
    "steps": [
      {
        "key": "st|s2|merge it.",
        "text": "Merge it."
      }
    ],
    "ids": ["b5a6826cc8"]
  },
  {
    "case": "JavaScript's spaces, not Python's: a no-break space and a byte-order mark are spaces, a next-line character is none",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1.\u00a0Tap\u00a0the  button.\n2.\ufeffOpen the app.\n3. Read the\u0085log.\n",
    "steps": [
      {
        "key": "st|s1|tap the button.",
        "text": "Tap\u00a0the  button."
      },
      {
        "key": "st|s1|open the app.",
        "text": "Open the app."
      },
      {
        "key": "st|s1|read the\u0085log.",
        "text": "Read the\u0085log."
      }
    ],
    "ids": ["cabfa1b312", "8086836808", "b3bb330ff0"]
  },
  {
    "case": "a story with no section has no step",
    "story": "# st\nChain end: a branch per idea\n> launched st-s1 · 2026-12-07 10:00 · by you\n",
    "steps": [],
    "ids": []
  },
  {
    "case": "a step in three parts: its key is its head's, the words before its first label wherever that stands, so a step listed again with its parts reworded stands once, under its newest section; a `> asked` line is no line of a step",
    "story": "## s1 · 2026-12-07 10:00\nSession: x · Repo: /r\nNext: started s2\n\nFOR ME\n1. Send Sam the copy question (message to Sam): /Users/me/.claude/stories/st.sam.md\n   What happened: the copy stopped at the plural keys.\n   Why you: she answers you, not a session.\n   What to do: paste the text to her.\n2. Run the migration. What to do: run it once.\n\n> asked s2 · 2026-12-07 10:05 · Dana, Slack\n> launched s2 · 2026-12-07 10:05 · by you\n## s2 · 2026-12-07 11:00\nSession: y · Repo: /r\nNext: none\n\nFOR ME\n1. Send Sam the copy question (message to Sam): /Users/me/.claude/stories/st.sam.md\n   What happened: reworded, the keys are settled.\n   Why you: she answers you.\n   What to do: paste it.\n",
    "steps": [
      {
        "key": "st|s2|send sam the copy question (message to sam): /users/me/.claude/stories/st.sam.md",
        "text": "Send Sam the copy question (message to Sam): /Users/me/.claude/stories/st.sam.md What happened: reworded, the keys are settled. Why you: she answers you. What to do: paste it."
      },
      {
        "key": "st|s1|run the migration.",
        "text": "Run the migration. What to do: run it once."
      }
    ],
    "ids": ["9435c78f6a", "1e2141818c"]
  },
  {
    "case": "a step with nothing before its first label is keyed by its whole text, so two such steps of one section stand apart",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. What happened: a. Why you: b. What to do: c.\n2. What happened: d. What to do: e.\n",
    "steps": [
      {
        "key": "st|s1|what happened: a. why you: b. what to do: c.",
        "text": "What happened: a. Why you: b. What to do: c."
      },
      {
        "key": "st|s1|what happened: d. what to do: e.",
        "text": "What happened: d. What to do: e."
      }
    ],
    "ids": ["6aed4f93d3", "9348018994"]
  },
  {
    "case": "a step in four parts: a reader takes What to expect: as a label as it takes the other three, in any order (a writer puts it last), and a step that has only it is keyed by its whole text",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Send Sam the copy question (message to Sam).\n   What happened: the copy stopped at the plural keys.\n   Why you: she answers you, not a session.\n   What to do: paste `/Users/me/.claude/stories/st.sam.md` to her.\n   What to expect: a minute; the copy slice starts once she answers.\n\n## s2 · 2026-12-07 11:00\nFOR ME\n1. Send Sam the copy question (message to Sam).\n   What to expect: the copy slice starts once she answers.\n   What happened: the copy still waits on her.\n2. What to expect: nothing before it.\n",
    "steps": [
      {
        "key": "st|s2|send sam the copy question (message to sam).",
        "text": "Send Sam the copy question (message to Sam). What to expect: the copy slice starts once she answers. What happened: the copy still waits on her."
      },
      {
        "key": "st|s2|what to expect: nothing before it.",
        "text": "What to expect: nothing before it."
      }
    ],
    "ids": ["d4025cb565", "44980829c7"]
  },
  {
    "case": "a Final report asked early, its words after its time, is a final report: its list is the cut",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Push the tags.\n\n## Final report · 2026-12-07 12:00 (asked early)\nFOR ME\n1. Merge !12.\n",
    "steps": [
      {
        "key": "st|Final report|merge !12.",
        "text": "Merge !12."
      }
    ],
    "ids": ["50f041a94d"]
  },
  {
    "case": "a Final report asked early, its words before the ` · `, is a final report too; a section after it stays in the cut",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Push the tags.\n\n## Final report (asked early) · 2026-12-07 11:00\nFOR ME\n1. Merge !12.\n\n## s2 · 2026-12-07 11:30\nFOR ME\n1. Tap through the new screen.\n",
    "steps": [
      {
        "key": "st|s2|tap through the new screen.",
        "text": "Tap through the new screen."
      },
      {
        "key": "st|Final report|merge !12.",
        "text": "Merge !12."
      }
    ],
    "ids": ["e7d4464b9f", "50f041a94d"]
  },
  {
    "case": "a Final report's step copied whole counts as ticked when the section that wrote it has it ticked; a step whose words changed does not",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Send Sam the copy question (message to Sam).\n   What happened: the copy stopped at the plural keys.\n   Why you: she answers you, not a session.\n   What to do: paste `/Users/me/.claude/stories/st.sam.md` to her.\n   What to expect: a minute; the copy slice starts once she answers.\n2. Approve the pricing table.\n\n## Final report · 2026-12-07 12:00\nFOR ME\n1. Send Sam the copy question (message to Sam).\n   What happened: the copy stopped at the plural keys.\n   Why you: she answers you, not a session.\n   What to do: paste `/Users/me/.claude/stories/st.sam.md` to her.\n   What to expect: a minute; the copy slice starts once she answers.\n2. Approve the pricing table with this year's prices.\n",
    "ticks": {
      "version": 1,
      "ticks": {
        "st|s1|send sam the copy question (message to sam).": true,
        "st|s1|approve the pricing table.": true
      },
      "at": {
        "st|s1|send sam the copy question (message to sam).": 1000,
        "st|s1|approve the pricing table.": 1000
      }
    },
    "reportTicks": [
      "st|Final report|send sam the copy question (message to sam)."
    ],
    "steps": [
      {
        "key": "st|Final report|send sam the copy question (message to sam).",
        "text": "Send Sam the copy question (message to Sam). What happened: the copy stopped at the plural keys. Why you: she answers you, not a session. What to do: paste `/Users/me/.claude/stories/st.sam.md` to her. What to expect: a minute; the copy slice starts once she answers."
      },
      {
        "key": "st|Final report|approve the pricing table with this year's prices.",
        "text": "Approve the pricing table with this year's prices."
      }
    ],
    "ids": ["d4025cb565", "1c7bd02c69"]
  },
  {
    "case": "the newest section before the report decides: words a later close listed again and left open are a new step; an untick of the report's key after the tick ends it, one before it does not",
    "story": "## s1 · 2026-12-07 10:00\nFOR ME\n1. Push the tags.\n2. Run the migration.\n3. Read the notes.\n\n## s2 · 2026-12-07 11:00\nFOR ME\n1. Push the tags.\n\n## Final report · 2026-12-07 12:00\nFOR ME\n1. Push the tags.\n2. Run the migration.\n3. Read the notes.\n",
    "ticks": {
      "version": 1,
      "ticks": {
        "st|s1|push the tags.": true,
        "st|s1|run the migration.": true,
        "st|s1|read the notes.": true
      },
      "at": {
        "st|s1|push the tags.": 1000,
        "st|s1|run the migration.": 1000,
        "st|s1|read the notes.": 3000
      },
      "unticked": {
        "st|Final report|run the migration.": 2000,
        "st|Final report|read the notes.": 2000
      }
    },
    "reportTicks": [
      "st|Final report|read the notes."
    ],
    "steps": [
      {
        "key": "st|Final report|push the tags.",
        "text": "Push the tags."
      },
      {
        "key": "st|Final report|run the migration.",
        "text": "Run the migration."
      },
      {
        "key": "st|Final report|read the notes.",
        "text": "Read the notes."
      }
    ],
    "ids": ["e2bb3a36de", "1e2141818c", "abf8b441ab"]
  },
  {
    "case": "every final report's step of the same words has one key: its own tick counts only while no section that is no final report lists the words from the tick's minute on; a close that asks again shows in the next report, ticked there only as that close's tick",
    "story": "## s1 · 2026-12-05 10:00\nFOR ME\n1. Push the tags.\n2. Run the migration.\n3. Read the notes.\n\n## Final report · 2026-12-05 11:00\nFOR ME\n1. Push the tags.\n2. Run the migration.\n3. Read the notes.\n\n## s2 · 2026-12-07 13:00\nFOR ME\n1. Push the tags.\n2. Read the notes.\n\n## Final report · 2026-12-07 14:00\nFOR ME\n1. Push the tags.\n2. Run the migration.\n3. Read the notes.\n",
    "ticks": {
      "version": 1,
      "ticks": {
        "st|Final report|push the tags.": true,
        "st|Final report|run the migration.": true,
        "st|Final report|read the notes.": true,
        "st|s2|read the notes.": true
      },
      "at": {
        "st|Final report|push the tags.": 1796558400000,
        "st|Final report|run the migration.": 1796558400000,
        "st|Final report|read the notes.": 1796558400000,
        "st|s2|read the notes.": 1796731200000
      }
    },
    "reportTicks": [
      "st|Final report|read the notes."
    ],
    "staleTicks": [
      "st|Final report|push the tags.",
      "st|Final report|read the notes."
    ],
    "steps": [
      {
        "key": "st|Final report|push the tags.",
        "text": "Push the tags."
      },
      {
        "key": "st|Final report|run the migration.",
        "text": "Run the migration."
      },
      {
        "key": "st|Final report|read the notes.",
        "text": "Read the notes."
      }
    ],
    "ids": ["e2bb3a36de", "1e2141818c", "abf8b441ab"]
  },
  {
    "case": "a watch's section that a later watch's section of its name follows lists no step: that later one is the watch added again, which took over what the end left; a watch's section of another name keeps its own, and so does each close of a session that closed twice",
    "story": "## cut · 2026-12-07 10:00\nWatch: check red: not yet 10:00 · sha abc1234 · 0 min\nNext: pending st-rerun\nPrompt: /Users/me/.claude/spawned/st-rerun.md — launch: cd /Users/me/repo && claude -n st-rerun \"$(cat /Users/me/.claude/spawned/st-rerun.md)\"\nWaits: the watch cut ended with no green: check red: not yet\nDONE - nothing new\nFOR ME - 1. check red: not yet: cut; start st-rerun yourself: `cd /Users/me/repo && claude -n st-rerun \"$(cat /Users/me/.claude/spawned/st-rerun.md)\"`\n   What happened: check red: not yet at 10:00.\n   Why you: the watch starts a fix slice for a merge or pull request alone, and the red of a check or a branch ends it.\n   What to do: see what it waited for.\nOPEN - check red: not yet\nLEFT - see the close that registered this watch\n\n## lib!9 · 2026-12-07 10:05\nWatch: pipeline red 10:05 · sha abc1234 · 5 min · https://gitlab.com/g/p/-/merge_requests/9\nNext: none\nDONE - nothing new\nFOR ME - 1. pipeline red: https://gitlab.com/g/p/-/merge_requests/9\nOPEN - pipeline red\nLEFT - nothing left\n\n## s1 · 2026-12-07 10:10\nNext: started s1\nFOR ME\n1. One.\n\n## cut (re-armed as cut#2) · 2026-12-07 10:20\nWatch: re-armed as cut#2 10:20 · sha abc1234\nNext: watching cut#2\nDONE - cut#2 watches again and starts st-rerun on green: what cut left you at 10:00 (check red: not yet) is the watch's again\nFOR ME - nothing new\nOPEN - nothing\nLEFT - see the close that registered this watch\n\n## s1 · 2026-12-07 10:30\nNext: none\nFOR ME\n1. Two.\n",
    "steps": [
      {
        "key": "st|s1|two.",
        "text": "Two."
      },
      {
        "key": "st|s1|one.",
        "text": "One."
      },
      {
        "key": "st|lib!9|1. pipeline red: https://gitlab.com/g/p/-/merge_requests/9",
        "text": "1. pipeline red: https://gitlab.com/g/p/-/merge_requests/9"
      }
    ],
    "ids": ["850342510f", "bb1006aa1a", "a95e2bfccc"]
  },
  {
    "case": "record reads a close's steps as a final report's (182): a word on a merge, a look on a device and a message to a person whose saved text What to do names, each in its four parts, are recorded",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Merge !12 once its pipeline is green.\n   What happened: s1 pushed the importer as !12.\n   Why you: a merge into main is your word.\n   What to do: say `merge !12`, or press Merge on https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: a few minutes; the watch reports the merge and main's pipeline after it.\n2. Tap through the new screen on the phone.\n   What happened: s1 built the screen; nobody has seen it on a phone.\n   Why you: the phone is in your hands.\n   What to do: install build 33 and open Settings, then Language.\n   What to expect: five minutes; once you tick it, the copy slice starts.\n3. Send Sam the copy question (message to Sam).\n   What happened: the copy stopped at the plural keys.\n   Why you: she answers you, not a session.\n   What to do: paste `/Users/me/.claude/stories/st.sam.md` to her, then press Sent on her row.\n   What to expect: a minute; once she answers, the copy slice takes her keys.\n",
    "steps": [
      {
        "key": "st|s1|merge !12 once its pipeline is green.",
        "text": "Merge !12 once its pipeline is green. What happened: s1 pushed the importer as !12. Why you: a merge into main is your word. What to do: say `merge !12`, or press Merge on https://gitlab.com/g/p/-/merge_requests/12 What to expect: a few minutes; the watch reports the merge and main's pipeline after it."
      },
      {
        "key": "st|s1|tap through the new screen on the phone.",
        "text": "Tap through the new screen on the phone. What happened: s1 built the screen; nobody has seen it on a phone. Why you: the phone is in your hands. What to do: install build 33 and open Settings, then Language. What to expect: five minutes; once you tick it, the copy slice starts."
      },
      {
        "key": "st|s1|send sam the copy question (message to sam).",
        "text": "Send Sam the copy question (message to Sam). What happened: the copy stopped at the plural keys. Why you: she answers you, not a session. What to do: paste `/Users/me/.claude/stories/st.sam.md` to her, then press Sent on her row. What to expect: a minute; once she answers, the copy slice takes her keys."
      }
    ],
    "ids": ["86ebcf2e91", "d9294c15f6", "d4025cb565"],
    "record": null
  },
  {
    "case": "record refuses a close whose step has no label, naming the step by its number and what it lacks",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Merge !12 once its pipeline is green.\n   What happened: s1 pushed the importer as !12.\n   Why you: a merge into main is your word.\n   What to do: say `merge !12`, or press Merge on https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: a few minutes; the watch reports the merge and main's pipeline after it.\n2. Tap through the new screen on the phone.\n",
    "steps": [
      {
        "key": "st|s1|merge !12 once its pipeline is green.",
        "text": "Merge !12 once its pipeline is green. What happened: s1 pushed the importer as !12. Why you: a merge into main is your word. What to do: say `merge !12`, or press Merge on https://gitlab.com/g/p/-/merge_requests/12 What to expect: a few minutes; the watch reports the merge and main's pipeline after it."
      },
      {
        "key": "st|s1|tap through the new screen on the phone.",
        "text": "Tap through the new screen on the phone."
      }
    ],
    "ids": ["86ebcf2e91", "d9294c15f6"],
    "record": "FOR ME step 2 of s1, 'Tap through the new screen on the phone.', lacks What happened:, Why you:, What to do:, What to expect:."
  },
  {
    "case": "record refuses a step that tells the user to tell a session a word (182)",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Say whether to merge and release PR 41.\n   What happened: PR 41 is green and ready.\n   Why you: a merge and a release are your word.\n   What to do: tell a session `merge and release https://github.com/o/r/pull/41`.\n   What to expect: ten minutes; the release session merges, releases and installs it.\n",
    "steps": [
      {
        "key": "st|s1|say whether to merge and release pr 41.",
        "text": "Say whether to merge and release PR 41. What happened: PR 41 is green and ready. Why you: a merge and a release are your word. What to do: tell a session `merge and release https://github.com/o/r/pull/41`. What to expect: ten minutes; the release session merges, releases and installs it."
      }
    ],
    "ids": ["d96fe90339"],
    "record": "FOR ME step 1 of s1, 'Say whether to merge and release PR 41. What happened: PR 41 is green and ready.', tells the user to tell a session something ('tell a session')."
  },
  {
    "case": "record refuses a step that resumes a session for the user to say a phrase there",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Approve the read-only query on the staging copy.\n   What happened: the permission check refused the read.\n   Why you: a read of a copy of production needs your word.\n   What to do: run `cd /Users/me/shop && claude -r 0a1b2c3d-0000-4000-8000-00000000000d` and say \"run the query\".\n   What to expect: a minute; the session reads the table and goes on.\n",
    "steps": [
      {
        "key": "st|s1|approve the read-only query on the staging copy.",
        "text": "Approve the read-only query on the staging copy. What happened: the permission check refused the read. Why you: a read of a copy of production needs your word. What to do: run `cd /Users/me/shop && claude -r 0a1b2c3d-0000-4000-8000-00000000000d` and say \"run the query\". What to expect: a minute; the session reads the table and goes on."
      }
    ],
    "ids": ["2ea568e3b4"],
    "record": "FOR ME step 1 of s1, 'Approve the read-only query on the staging copy. What happened: the permission c', tells the user to tell a session something ('say \"run the query\"')."
  },
  {
    "case": "record refuses a launch line to paste into a coordinator's pane: the session launches it, or names the coordinator's word, and a shell command into a pane of its own is the user's hands",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Start the copy slice.\n   What happened: s1 saved the copy slice's prompt.\n   Why you: nothing launched it.\n   What to do: paste `flowkit-spawn --story st --name st-s3 /Users/me/.claude/spawned/st-s3.md` into the coordinator's pane.\n   What to expect: a minute; st-s3 starts in the story's tab.\n",
    "steps": [
      {
        "key": "st|s1|start the copy slice.",
        "text": "Start the copy slice. What happened: s1 saved the copy slice's prompt. Why you: nothing launched it. What to do: paste `flowkit-spawn --story st --name st-s3 /Users/me/.claude/spawned/st-s3.md` into the coordinator's pane. What to expect: a minute; st-s3 starts in the story's tab."
      }
    ],
    "ids": ["37fe124457"],
    "record": "FOR ME step 1 of s1, \"Start the copy slice. What happened: s1 saved the copy slice's prompt. Why you: \", tells the user to tell a session something (\"paste `flowkit-spawn --story st --name st-s3 /Users/me/.claude/spawned/st-s3.md` into the coordinator's pane\")."
  },
  {
    "case": "record refuses a phrase for the user to pass to any session of a kind",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Get !206 rebased again.\n   What happened: main moved under !206.\n   Why you: the coordinator waits on it.\n   What to do: pass `rebase !206 onto main` to any shop session.\n   What to expect: a few minutes.\n",
    "steps": [
      {
        "key": "st|s1|get !206 rebased again.",
        "text": "Get !206 rebased again. What happened: main moved under !206. Why you: the coordinator waits on it. What to do: pass `rebase !206 onto main` to any shop session. What to expect: a few minutes."
      }
    ],
    "ids": ["952d937f89"],
    "record": "FOR ME step 1 of s1, 'Get !206 rebased again. What happened: main moved under !206. Why you: the coord', tells the user to tell a session something ('pass `rebase !206 onto main` to any shop session')."
  },
  {
    "case": "record refuses a message to a person whose What to do names no saved text (185)",
    "story": "## s1 · 2026-12-14 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Send Sam the copy question (message to Sam).\n   What happened: the copy stopped at the plural keys.\n   Why you: she answers you, not a session.\n   What to do: paste the question to her, then press Sent on her row.\n   What to expect: a minute; once she answers, the copy slice takes her keys.\n",
    "steps": [
      {
        "key": "st|s1|send sam the copy question (message to sam).",
        "text": "Send Sam the copy question (message to Sam). What happened: the copy stopped at the plural keys. Why you: she answers you, not a session. What to do: paste the question to her, then press Sent on her row. What to expect: a minute; once she answers, the copy slice takes her keys."
      }
    ],
    "ids": ["d4025cb565"],
    "record": "FOR ME step 1 of s1, 'Send Sam the copy question (message to Sam). What happened: the copy stopped at ', asks for a message to Sam and names no saved text under What to do."
  },
  {
    "case": "a step's last words `Starts: <session>`, a line of its own under What to expect:, are the session it holds (`starts`, beside each step, null for none); its key is its head's as before",
    "story": "## s1 · 2026-12-19 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Approve the plan.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2\n2. Tap through the new screen.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n3. Say which layout stays.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts:  st_v2.b \n",
    "steps": [
      {
        "key": "st|s1|approve the plan.",
        "text": "Approve the plan. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts. Starts: st-s2"
      },
      {
        "key": "st|s1|tap through the new screen.",
        "text": "Tap through the new screen. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts."
      },
      {
        "key": "st|s1|say which layout stays.",
        "text": "Say which layout stays. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts. Starts:  st_v2.b"
      }
    ],
    "ids": ["09140221ab", "e7d4464b9f", "70ad77af9b"],
    "starts": [
      "st-s2",
      null,
      "st_v2.b"
    ],
    "record": null
  },
  {
    "case": "only its last words, one session's name: `Starts:` in the middle of a step, before another word, with two names, a name that ends in a stop, or inside a word, holds none; a step of one line or of three parts may",
    "story": "## s1 · 2026-12-19 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Approve the plan. Starts: st-s2\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n2. Say when the job runs.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: the log line says Starts: at 10:00.\n3. Tap the two screens.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2, st-s3\n4. Read the notes.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2.\n5. Look at the page.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: it reads\n   RestStarts: st-s2\n6. Push the tags. Starts: st-s4\n",
    "steps": [
      {
        "key": "st|s1|approve the plan. starts: st-s2",
        "text": "Approve the plan. Starts: st-s2 What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts."
      },
      {
        "key": "st|s1|say when the job runs.",
        "text": "Say when the job runs. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: the log line says Starts: at 10:00."
      },
      {
        "key": "st|s1|tap the two screens.",
        "text": "Tap the two screens. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts. Starts: st-s2, st-s3"
      },
      {
        "key": "st|s1|read the notes.",
        "text": "Read the notes. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts. Starts: st-s2."
      },
      {
        "key": "st|s1|look at the page.",
        "text": "Look at the page. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: it reads RestStarts: st-s2"
      },
      {
        "key": "st|s1|push the tags. starts: st-s4",
        "text": "Push the tags. Starts: st-s4"
      }
    ],
    "ids": ["81c893891f", "d0494dadfe", "95dca4f409", "abf8b441ab", "6cdba6a228", "fb6ed2d932"],
    "starts": [
      null,
      null,
      null,
      null,
      null,
      "st-s4"
    ]
  },
  {
    "case": "a step a Final report copied without the line holds the session the newest section before it names in a step of the same words, a leading number aside; one in other words holds none, and neither does a close's step that repeats the words without it",
    "story": "## s1 · 2026-12-19 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Approve the plan.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2\n2. Tap the screen.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s3\n3. Read the notes.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s5\n\n## s2 · 2026-12-19 11:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. approve  the plan.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s4\n2. Read the notes.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n\n## Final report · 2026-12-19 12:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. 2. Approve the plan.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n2. Tap the new screen.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n3. Tap the screen.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s6\n\n## s3 · 2026-12-19 13:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Tap the screen.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n",
    "steps": [
      {
        "key": "st|s3|tap the screen.",
        "text": "Tap the screen. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts."
      },
      {
        "key": "st|Final report|2. approve the plan.",
        "text": "2. Approve the plan. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts."
      },
      {
        "key": "st|Final report|tap the new screen.",
        "text": "Tap the new screen. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts."
      }
    ],
    "ids": ["0b801aaf62", "09140221ab", "e8030f7f4d"],
    "starts": [
      null,
      "st-s4",
      null
    ]
  },
  {
    "case": "a watch's step, on the heading's own line, holds a session as a close's does",
    "story": "## st-cut · 2026-12-19 14:00\nWatch: check red 13:58 · sha abc1234 · 12 min\nNext: none\nDONE - nothing new\nFOR ME - 1. Decide whether st-s2 still starts: the check is red.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2\nOPEN - nothing\nLEFT - nothing left\n",
    "steps": [
      {
        "key": "st|st-cut|1. decide whether st-s2 still starts: the check is red.",
        "text": "1. Decide whether st-s2 still starts: the check is red. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts. Starts: st-s2"
      }
    ],
    "ids": ["8f98a30ced"],
    "starts": [
      "st-s2"
    ],
    "record": null
  },
  {
    "case": "record refuses a step whose `Starts:` is not its last words with one session's name",
    "story": "## s1 · 2026-12-19 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Approve the plan.\n   What happened: s1 saved the next slice.\n   Why you: it is your call.\n   What to do: say yes.\n   Starts: st-s2\n   What to expect: a minute.\n",
    "steps": [
      {
        "key": "st|s1|approve the plan.",
        "text": "Approve the plan. What happened: s1 saved the next slice. Why you: it is your call. What to do: say yes. Starts: st-s2 What to expect: a minute."
      }
    ],
    "ids": ["09140221ab"],
    "starts": [
      null
    ],
    "record": "FOR ME step 1 of s1, 'Approve the plan. What happened: s1 saved the next slice. Why you: it is your ca', has `Starts:` where no reader takes it for the session the step holds."
  },
  {
    "case": "record refuses a step with two sessions behind it",
    "story": "## s1 · 2026-12-19 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Approve the plan.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: tap through the screen.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2\n   Starts: st-s3\n",
    "steps": [
      {
        "key": "st|s1|approve the plan.",
        "text": "Approve the plan. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: tap through the screen. What to expect: a minute; the next slice starts. Starts: st-s2 Starts: st-s3"
      }
    ],
    "ids": ["09140221ab"],
    "starts": [
      "st-s3"
    ],
    "record": "FOR ME step 1 of s1, 'Approve the plan. What happened: s1 saved the next slice. Why you: only you can ', has `Starts:` where no reader takes it"
  },
  {
    "case": "record refuses a step that hands the user a line that starts a session, resumes one or adds a watch, and reads past one that What happened: names; `claude` alone, which trusts a folder, is the user's hands",
    "story": "## s1 · 2026-12-19 10:00\nSession: x · Repo: /r\nNext: none\n\nFOR ME\n1. Trust the new folder.\n   What happened: `flowkit-spawn --story st --name st-s2 /Users/me/.claude/spawned/st-s2.md` ended with exit 8.\n   Why you: only you can tap the device.\n   What to do: run `cd /Users/me/shop && claude` once and accept the prompt.\n   What to expect: a minute; the next slice starts.\n   Starts: st-s2\n2. Start the copy slice.\n   What happened: s1 saved the next slice.\n   Why you: only you can tap the device.\n   What to do: run `cd /Users/me/shop && claude -n st-s3 --model opus \"$(cat /Users/me/.claude/spawned/st-s3.md)\"`\n   What to expect: a minute; the next slice starts.\n",
    "steps": [
      {
        "key": "st|s1|trust the new folder.",
        "text": "Trust the new folder. What happened: `flowkit-spawn --story st --name st-s2 /Users/me/.claude/spawned/st-s2.md` ended with exit 8. Why you: only you can tap the device. What to do: run `cd /Users/me/shop && claude` once and accept the prompt. What to expect: a minute; the next slice starts. Starts: st-s2"
      },
      {
        "key": "st|s1|start the copy slice.",
        "text": "Start the copy slice. What happened: s1 saved the next slice. Why you: only you can tap the device. What to do: run `cd /Users/me/shop && claude -n st-s3 --model opus \"$(cat /Users/me/.claude/spawned/st-s3.md)\"` What to expect: a minute; the next slice starts."
      }
    ],
    "ids": ["c01ec59afa", "37fe124457"],
    "starts": [
      "st-s2",
      null
    ],
    "record": "FOR ME step 2 of s1, 'Start the copy slice. What happened: s1 saved the next slice. Why you: only you ', gives the user a line that starts or resumes a session or adds a watch ('claude -n st-s3"
  },
  {
    "case": "a step's id is made of its story and its words alone: a Final report's copy, its number and its parts aside, and the same words in another case listed again after it are one step; other words are another",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\n\nFOR ME\n1. Approve the importer's plan.\n   What happened: s1 wrote the plan.\n2. Büro öffnen (optional)\n\n## Final report · 2026-12-07 11:00\nNext: none\n\nFOR ME\n1. 2. Approve the importer's plan.\n   What happened: s1 wrote it down.\n2. Büro öffnen (optional)\n\n## s2 · 2026-12-07 12:00\nNext: none\n\nFOR ME\n1. APPROVE the  importer's plan.\n2. Approve the exporter's plan.\n",
    "steps": [
      {
        "key": "st|s2|approve the importer's plan.",
        "text": "APPROVE the  importer's plan."
      },
      {
        "key": "st|s2|approve the exporter's plan.",
        "text": "Approve the exporter's plan."
      },
      {
        "key": "st|Final report|2. approve the importer's plan.",
        "text": "2. Approve the importer's plan. What happened: s1 wrote it down."
      },
      {
        "key": "st|Final report|büro öffnen (optional)",
        "text": "Büro öffnen (optional)"
      }
    ],
    "ids": ["44e77c5349", "1ba3faac57", "44e77c5349", "82579aeab8"]
  },
  {
    "case": "a need alone below a launch line: a step of its session's name, in a file with no section",
    "story": "# st\n> launched s1 · 2026-12-07 09:00 · by you\n> need s1 · 2026-12-07 10:00 · 0a1b2c3d-0000-4000-8000-0000000000aa · Tap Allow on the phone What happened: the build is on the phone. Why you: a device. What to do: tap Allow. What to expect: the run goes on.\n",
    "steps": [
      {
        "key": "st|s1|tap allow on the phone",
        "text": "Tap Allow on the phone What happened: the build is on the phone. Why you: a device. What to do: tap Allow. What to expect: the run goes on."
      }
    ],
    "ids": [
      "b680c70858"
    ]
  },
  {
    "case": "a need is no part of the FOR ME above it; its session's close that lists the words again is the same step, with the close's text; another session's need stands between them",
    "story": "## s0 · 2026-12-07 09:00\nNext: started s1\n\nFOR ME\n1. Read the plan.\n> need s1 · 2026-12-07 10:00 · 0a1b2c3d-0000-4000-8000-0000000000aa · Tap Allow on the phone What happened: the build is on the phone. Why you: a device. What to do: tap Allow. What to expect: the run goes on.\n> need s2 · 2026-12-07 10:30 · 0a1b2c3d-0000-4000-8000-0000000000bb · Unlock the laptop What to do: type the password.\n## s1 · 2026-12-07 11:00\nNext: pending s3\n\nFOR ME\n1. Tap Allow on the phone\n   What happened: the build is on the phone.\n   Why you: a device.\n   What to do: tap Allow.\n   What to expect: the run goes on.\n   Starts: s3\n",
    "starts": [
      "s3",
      null,
      null
    ],
    "steps": [
      {
        "key": "st|s1|tap allow on the phone",
        "text": "Tap Allow on the phone What happened: the build is on the phone. Why you: a device. What to do: tap Allow. What to expect: the run goes on. Starts: s3"
      },
      {
        "key": "st|s2|unlock the laptop",
        "text": "Unlock the laptop What to do: type the password."
      },
      {
        "key": "st|s0|read the plan.",
        "text": "Read the plan."
      }
    ],
    "ids": [
      "b680c70858",
      "0d4164b1dc",
      "7b5b78651f"
    ]
  },
  {
    "case": "a need above a final report is the report's to list, and its copy there is ticked as the need was; a need below the report counts; a line that is no need (no session id, no step) is none",
    "story": "> launched s1 · 2026-12-07 09:00 · by you\n> need s1 · 2026-12-07 10:00 · 0a1b2c3d-0000-4000-8000-0000000000aa · Tap Allow What to do: tap it.\n> need s1 · 2026-12-07 10:10 · 0a1b2c3d-0000-4000-8000-0000000000aa · Sign the form What to do: sign it.\n## Final report · 2026-12-07 12:00\nFOR ME\n1. Tap Allow What to do: tap it.\n\n> need s2 · 2026-12-07 13:00 · 0a1b2c3d-0000-4000-8000-0000000000bb · Plug the cable in What to do: plug it.\n> need s2 · 2026-12-07 13:05 · no-id · Not a need\n> need s2 · 2026-12-07 13:06 · 0a1b2c3d-0000-4000-8000-0000000000bb ·  \n",
    "ticks": {
      "version": 1,
      "ticks": {
        "st|s1|tap allow": true
      },
      "at": {
        "st|s1|tap allow": 1796641200000
      }
    },
    "steps": [
      {
        "key": "st|s2|plug the cable in",
        "text": "Plug the cable in What to do: plug it."
      },
      {
        "key": "st|Final report|tap allow",
        "text": "Tap Allow What to do: tap it."
      }
    ],
    "ids": [
      "d9e49e2724",
      "e85fcba8c5"
    ],
    "reportTicks": [
      "st|Final report|tap allow"
    ]
  },
  {
    "case": "what a step says of others (`ties`), behind What to expect:: the steps it takes the place of and what it waits for, a line for each, in any order, and what follows; no part holds them, and the key and the id are the same step's without them",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Send Sam the new plan.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n   Replaces: Send Sam the plan\n   Replaces: #4b64acecd9\n   After: Approve the plan.\n   After: !12\n   After: the next release, whenever that is\n   Unlocks: Sam can start on the screens.\n   Starts: st-s2\n2. Run it.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n   Unlocks: the rest.\n   After: demo#567ec689e4\n3. Read it.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n",
    "steps": [
      {
        "key": "st|s1|send sam the new plan.",
        "text": "Send Sam the new plan. What happened: x. Why you: y. What to do: z. What to expect: ten minutes. Replaces: Send Sam the plan Replaces: #4b64acecd9 After: Approve the plan. After: !12 After: the next release, whenever that is Unlocks: Sam can start on the screens. Starts: st-s2"
      },
      {
        "key": "st|s1|run it.",
        "text": "Run it. What happened: x. Why you: y. What to do: z. What to expect: ten minutes. Unlocks: the rest. After: demo#567ec689e4"
      },
      {
        "key": "st|s1|read it.",
        "text": "Read it. What happened: x. Why you: y. What to do: z. What to expect: ten minutes."
      }
    ],
    "ids": ["463592098f", "f77972cb2d", "c39f4123ee"],
    "ties": [
      {"replaces": ["Send Sam the plan", "#4b64acecd9"], "after": ["Approve the plan.", "!12", "the next release, whenever that is"], "unlocks": "Sam can start on the screens."},
      {"replaces": [], "after": ["demo#567ec689e4"], "unlocks": "the rest."},
      {"replaces": [], "after": [], "unlocks": null}
    ]
  },
  {
    "case": "none anywhere else: in a step's one line, in another part, in a step with no What to expect: or with it not last, with nothing after it, in lower case; a Final report's copy keeps its own",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. After: the release, merge !12.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n2. Tag it.\n   What happened: x. After: y.\n   Why you: y.\n   What to do: z.\n   What to expect: a minute, after: the build.\n   After:\n3. Say it. Unlocks: all of it.\n4. Do it.\n   What to expect: a minute. After: that.\n   What to do: z.\n\n## Final report · 2026-12-07 12:00\nFOR ME\n1. Send Sam the new plan.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n   Replaces: Send Sam the plan\n   After: Approve the plan\n",
    "steps": [
      {
        "key": "st|Final report|send sam the new plan.",
        "text": "Send Sam the new plan. What happened: x. Why you: y. What to do: z. What to expect: ten minutes. Replaces: Send Sam the plan After: Approve the plan"
      }
    ],
    "ids": ["463592098f"],
    "ties": [
      {"replaces": ["Send Sam the plan"], "after": ["Approve the plan"], "unlocks": null}
    ]
  },
  {
    "case": "record refuses what a step says of others above its What to expect:, where no reader takes it",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Send Sam the plan.\n   What happened: x.\n   Why you: y.\n   After: !12\n   What to do: z.\n   What to expect: ten minutes.\n",
    "steps": [
      {
        "key": "st|s1|send sam the plan.",
        "text": "Send Sam the plan. What happened: x. Why you: y. After: !12 What to do: z. What to expect: ten minutes."
      }
    ],
    "ids": ["05d7540cda"],
    "ties": [
      {"replaces": [], "after": [], "unlocks": null}
    ],
    "record": "FOR ME has `After:` above the step's What to expect:, where no reader takes it: 'After: !12'."
  },
  {
    "case": "record refuses a sentence under What to expect: that a reader takes for what the step says of others",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Send Sam the plan.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: before: the list is empty. After: it shows three rows.\n",
    "steps": [
      {
        "key": "st|s1|send sam the plan.",
        "text": "Send Sam the plan. What happened: x. Why you: y. What to do: z. What to expect: before: the list is empty. After: it shows three rows."
      }
    ],
    "ids": ["05d7540cda"],
    "ties": [
      {"replaces": [], "after": ["it shows three rows."], "unlocks": null}
    ],
    "record": "FOR ME has `After:` in the middle of a line, where a reader takes it for what the step says of others: "
  },
  {
    "case": "record refuses a second Unlocks:",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Send Sam the plan.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n   Unlocks: one thing.\n   Unlocks: another.\n",
    "steps": [
      {
        "key": "st|s1|send sam the plan.",
        "text": "Send Sam the plan. What happened: x. Why you: y. What to do: z. What to expect: ten minutes. Unlocks: one thing. Unlocks: another."
      }
    ],
    "ids": ["05d7540cda"],
    "ties": [
      {"replaces": [], "after": [], "unlocks": "one thing."}
    ],
    "record": "FOR ME has `Unlocks:` a second time in one step"
  },
  {
    "case": "record takes them each on a line of its own, `After:` in another part's sentence too",
    "story": "## s1 · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Send Sam the plan.\n   What happened: x. After: that, y.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n   After: !12\n   Unlocks: one thing.\n2. Tag it.\n   What happened: x.\n   Why you: y.\n   What to do: z.\n   What to expect: ten minutes.\n   Unlocks: another.\n",
    "steps": [
      {
        "key": "st|s1|send sam the plan.",
        "text": "Send Sam the plan. What happened: x. After: that, y. Why you: y. What to do: z. What to expect: ten minutes. After: !12 Unlocks: one thing."
      },
      {
        "key": "st|s1|tag it.",
        "text": "Tag it. What happened: x. Why you: y. What to do: z. What to expect: ten minutes. Unlocks: another."
      }
    ],
    "ids": ["05d7540cda", "4523d3c82a"],
    "ties": [
      {"replaces": [], "after": ["!12"], "unlocks": "one thing."},
      {"replaces": [], "after": [], "unlocks": "another."}
    ],
    "record": null
  },
  {
    "case": "a Final report copies a step as it is",
    "story": "## Final report · 2026-12-07 10:00\nNext: none\nFOR ME\n1. Send Sam the plan.\n   What happened: x.\n   Why you: y.\n   After: !12\n   What to do: z.\n   What to expect: ten minutes.\n",
    "steps": [
      {
        "key": "st|Final report|send sam the plan.",
        "text": "Send Sam the plan. What happened: x. Why you: y. After: !12 What to do: z. What to expect: ten minutes."
      }
    ],
    "ids": ["05d7540cda"],
    "ties": [
      {"replaces": [], "after": [], "unlocks": null}
    ],
    "record": null
  }
]
