// Every FOR ME line a watch's section can hold, and whether the board reads it as an alarm (a line that
// stands whatever becomes of its request): a copy of handoff's own fixture, tests/fixtures/watch-lines.json,
// which handoff's test_watch.py builds from watch.py's section() and test_cli.py holds this copy to.
export default [
  {
    "case": "a Draft the watch could not lift",
    "site": 1,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green; MR still Draft\nFOR ME - 1. take the MR out of Draft, the watch could not (glab exited 1): https://gitlab.com/g/p/-/merge_requests/12\n   What happened: pipeline green at 08:45, and taking the MR out of Draft failed: glab exited 1.\n   Why you: the watch tries it once.\n   What to do: mark the MR ready on the forge: https://gitlab.com/g/p/-/merge_requests/12.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "an on-green command that failed",
    "site": 2,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green; `echo pin` exit 1: no pin\nFOR ME - 1. the on-green command failed, see DONE: `echo pin`\n   What happened: pipeline green at 08:45, and `echo pin` exited 1: no pin.\n   Why you: the watch runs it once, and what it is for is not done.\n   What to do: run `echo pin` yourself once you see why it failed.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a start the watch could not make",
    "site": 3,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green\nFOR ME - 1. start st-next, the watch could not (the tree has uncommitted changes): `flowkit-spawn --story st --repo /Users/me/repo --name st-next /Users/me/st-next.md`\n   What happened: pipeline green at 08:45, and starting st-next failed: the tree has uncommitted changes.\n   Why you: the watch starts it once.\n   What to do: start it once that is cleared: `flowkit-spawn --story st --repo /Users/me/repo --name st-next /Users/me/st-next.md`.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a second red",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: red again after one fix: rspec 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. red again after one fix: rspec: https://gitlab.com/g/p/-/pipelines/7; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: red again after one fix: rspec at 08:45, for https://gitlab.com/g/p/-/merge_requests/12.\n   Why you: the watch starts one fix slice for a red, and the request is red again after it.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7, then run what the line above names, if you want it.\nOPEN - red again after one fix: rspec\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "a conflict",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merge blocked: conflict 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. merge blocked: conflict: https://gitlab.com/g/p/-/merge_requests/12\n   What happened: merge blocked: conflict at 08:45.\n   Why you: the merge waits for a hand the watch does not have.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12.\nOPEN - merge blocked: conflict; repo!12#2 waits for the merge\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "auto-merge off",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: auto-merge is off 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. auto-merge is off: https://gitlab.com/g/p/-/merge_requests/12\n   What happened: auto-merge is off at 08:45.\n   Why you: the merge waits for a hand the watch does not have.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12.\nOPEN - auto-merge is off; repo!12#2 waits for the merge\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "the request closed",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: MR closed 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. MR closed: https://gitlab.com/g/p/-/merge_requests/12; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: MR closed at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12, then run what the line above names, if you want it.\nOPEN - MR closed\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "no pipeline",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: no pipeline for abc1234 after 15 min 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. no pipeline for abc1234 after 15 min: https://gitlab.com/g/p/-/merge_requests/12; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: no pipeline for abc1234 after 15 min at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12, then run what the line above names, if you want it.\nOPEN - no pipeline for abc1234 after 15 min\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "a pipeline cancelled",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline canceled 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. pipeline canceled: https://gitlab.com/g/p/-/pipelines/7; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: pipeline canceled at 08:45, for https://gitlab.com/g/p/-/merge_requests/12.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7, then run what the line above names, if you want it.\nOPEN - pipeline canceled\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "no result in time",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: no result in 6 h (last answer: running) 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. no result in 6 h (last answer: running): https://gitlab.com/g/p/-/merge_requests/12; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: no result in 6 h (last answer: running) at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12, then run what the line above names, if you want it.\nOPEN - no result in 6 h (last answer: running)\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "the watch broken",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: watch broken: glab: 401 Unauthorized 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. watch broken: glab: 401 Unauthorized: https://gitlab.com/g/p/-/merge_requests/12; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: watch broken: glab: 401 Unauthorized at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12, then run what the line above names, if you want it.\nOPEN - watch broken: glab: 401 Unauthorized\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "no merge in a week",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: not merged in 7 days (last answer: waiting for approval) 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. not merged in 7 days (last answer: waiting for approval): https://gitlab.com/g/p/-/merge_requests/12; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: not merged in 7 days (last answer: waiting for approval) at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12, then run what the line above names, if you want it.\nOPEN - not merged in 7 days (last answer: waiting for approval)\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "a fix slice that did not start",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline red; no fix slice started: session x works there 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. pipeline red; no fix slice started: session x works there: https://gitlab.com/g/p/-/pipelines/7; to watch it again: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/12 --name 'repo!12' --tree /Users/me/repo --until merged --on-green-run 'echo pin' --on-green /Users/me/st-next.md --repo /Users/me/repo --on-green-name st-next --left 'nothing left'`\n   What happened: pipeline red; no fix slice started: session x works there at 08:45, for https://gitlab.com/g/p/-/merge_requests/12.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7, then run what the line above names, if you want it.\nOPEN - pipeline red; no fix slice started: session x works there\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a red after the merge",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merged; main pipeline red 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. merged; main pipeline red: https://gitlab.com/g/p/-/pipelines/7; its on-green was not run, your call: `echo pin`, `flowkit-spawn --story st --repo /Users/me/repo --name st-next /Users/me/st-next.md`\n   What happened: merged; main pipeline red at 08:45, for https://gitlab.com/g/p/-/merge_requests/12.\n   Why you: the request has merged, and what its target branch does after is reported, never fixed.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7, then run what the line above names, if you want it.\nOPEN - merged; main pipeline red\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "no result after the merge",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merged; no result in 6 h (last answer: running) 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - 1. merged; no result in 6 h (last answer: running): https://gitlab.com/g/p/-/merge_requests/12; its on-green was not run, your call: `echo pin`, `flowkit-spawn --story st --repo /Users/me/repo --name st-next /Users/me/st-next.md`\n   What happened: merged; no result in 6 h (last answer: running) at 08:45.\n   Why you: the request has merged, and what its target branch does after is reported, never fixed.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12, then run what the line above names, if you want it.\nOPEN - merged; no result in 6 h (last answer: running)\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a check's start left to you",
    "site": 4,
    "section": "## cut · 2027-01-15 08:46\nWatch: no result in 6 h (last answer: not yet) 08:45 · sha fffffff · 45 min\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch cut ended with no green: no result in 6 h (last answer: not yet)\nDONE - nothing new\nFOR ME - 1. no result in 6 h (last answer: not yet): cut; start st-next yourself: `cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"`\n   What happened: no result in 6 h (last answer: not yet) at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: see what it waited for, then run what the line above names, if you want it.\nOPEN - no result in 6 h (last answer: not yet)\nLEFT - nothing left",
    "alarm": true
  }
]
