// Every FOR ME line a watch's section can hold, and whether the board reads it as an alarm (a line that
// stands whatever becomes of its request): a copy of handoff's own fixture, tests/fixtures/watch-lines.json,
// which handoff's test_watch.py builds from watch.py's section() and test_cli.py holds this copy to.
export default [
  {
    "case": "a Draft the watch could not lift",
    "site": 1,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green; MR still Draft\nFOR ME - Take repo!12 out of Draft.\n   What happened: pipeline green at 08:45, and taking the MR out of Draft failed: glab exited 1.\n   Why you: the watch tries it once.\n   What to do: mark the MR ready on the forge: https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: a minute; the MR then shows ready for review, and this watch writes nothing more.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "an on-green command that failed",
    "site": 2,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green; `echo pin` exit 1: no pin\nFOR ME - Run the on-green command of repo!12 yourself.\n   What happened: pipeline green at 08:45, and `echo pin` exited 1: no pin.\n   Why you: the watch runs it once, and what it is for is not done.\n   What to do: run `echo pin` yourself once you see why it failed.\n   What to expect: what that command is for happens once it runs; this watch has ended and writes nothing more.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "an on-green command that adds a watch, failed",
    "site": 2,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green; `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/13` exit 1: no upstream\nFOR ME - Look at the on-green command of repo!12, which failed.\n   What happened: pipeline green at 08:45, and `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/13` exited 1: no upstream.\n   Why you: the watch runs it once, and what it is for is not done.\n   What to do: see why it failed, and decide whether what it was to start is still wanted.\n   What to expect: what that command is for happens once it runs; this watch has ended and writes nothing more.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a start the watch could not make",
    "site": 3,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch repo!12 turned green but could not start it: flowkit-spawn exit 6, the tree has uncommitted changes; its output: /Users/me/claude/flowkit/watches/launched/st-next.log\nDONE - pipeline green\nFOR ME - Decide whether st-next still starts: the tree has uncommitted changes.\n   What happened: pipeline green at 08:45, and starting st-next failed: flowkit-spawn exit 6, the tree has uncommitted changes; its output: /Users/me/claude/flowkit/watches/launched/st-next.log.\n   Why you: the watch starts it once, so whether it still starts is your word.\n   What to do: settle what stopped it in `/Users/me/repo`: the tree has uncommitted changes; once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; this watch has ended and writes nothing more.\n   Starts: st-next\nOPEN - nothing\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a start whose prompt is gone",
    "site": 3,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline green 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - pipeline green\nFOR ME - Decide whether st-next still starts: its prompt is gone.\n   What happened: pipeline green at 08:45, and starting st-next failed: its prompt /Users/me/st-next.md.old is gone.\n   Why you: the watch starts it once, so whether it still starts is your word.\n   What to do: st-next's saved prompt, `/Users/me/st-next.md.old`, is gone, so nothing can start it: decide whether it needs a new one, then mark this done.\n   What to expect: nothing starts once this is marked done; this watch has ended and writes nothing more.\nOPEN - nothing\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a second red",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: red again after one fix: rspec 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: watching repo!12#2\nDONE - nothing new\nFOR ME - Look at repo!12: red again after one fix: rspec.\n   What happened: red again after one fix: rspec at 08:45, for https://gitlab.com/g/p/-/merge_requests/12\n   Why you: the watch starts one fix slice for a red, and the request is red again after it.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7\n   What to expect: the watch sleeps as repo!12#2 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.\nOPEN - red again after one fix: rspec; repo!12#2 sleeps until that changes\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "a conflict",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merge blocked: conflict 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: merge blocked: conflict.\n   What happened: merge blocked: conflict at 08:45.\n   Why you: the merge waits for a hand the watch does not have.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: the watch goes on as repo!12#2, which writes its own section once the request merges or is blocked again.\nOPEN - merge blocked: conflict; repo!12#2 waits for the merge\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "auto-merge off",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: auto-merge is off 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: auto-merge is off.\n   What happened: auto-merge is off at 08:45.\n   Why you: the merge waits for a hand the watch does not have.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: the watch goes on as repo!12#2, which writes its own section once the request merges or is blocked again.\nOPEN - auto-merge is off; repo!12#2 waits for the merge\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "auto-merge cancelled by a push",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: auto-merge cancelled by a push 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: auto-merge cancelled by a push.\n   What happened: auto-merge cancelled by a push at 08:45.\n   Why you: the merge waits for a hand the watch does not have.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: the watch goes on as repo!12#2, which writes its own section once the request merges or is blocked again.\nOPEN - auto-merge cancelled by a push; repo!12#2 waits for the merge\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "the request closed",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: MR closed 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: MR closed.\n   What happened: MR closed at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: this watch has ended and writes nothing more.\nOPEN - MR closed\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "the request closed, its on-green command not run",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: MR closed 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: MR closed.\n   What happened: MR closed at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12; its on-green was not run, your call: `echo pin`\n   What to expect: this watch has ended and writes nothing more.\nOPEN - MR closed\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "the request closed, an on-green command that adds a watch not run",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: MR closed 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: MR closed.\n   What happened: MR closed at 08:45; its on-green was not run: `flowkit-watch add --story st --mr https://gitlab.com/g/p/-/merge_requests/13`\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: this watch has ended and writes nothing more.\nOPEN - MR closed\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "the request closed, a session behind it",
    "site": 5,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: MR closed 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch repo!12 ended with no green: MR closed\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: MR closed.\n   What happened: MR closed at 08:45; st-next was to start on its green.\n   Why you: the watch starts st-next on green alone, and whether it still starts is your word.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12; run `echo pin` where it still applies (the watch runs it on green, before that start); once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; this watch has ended and writes nothing more.\n   Starts: st-next\nOPEN - MR closed; st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "no pipeline",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: no pipeline for abc1234 after 15 min 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: watching repo!12#2\nDONE - nothing new\nFOR ME - Look at repo!12: no pipeline for abc1234 after 15 min.\n   What happened: no pipeline for abc1234 after 15 min at 08:45.\n   Why you: only a push, a rerun or the merge moves this on, and the watch makes none of them.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: the watch sleeps as repo!12#2 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.\nOPEN - no pipeline for abc1234 after 15 min; repo!12#2 sleeps until that changes\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "a pipeline cancelled",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline canceled 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: watching repo!12#2\nDONE - nothing new\nFOR ME - Look at repo!12: pipeline canceled.\n   What happened: pipeline canceled at 08:45, for https://gitlab.com/g/p/-/merge_requests/12\n   Why you: only a push, a rerun or the merge moves this on, and the watch makes none of them.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7\n   What to expect: the watch sleeps as repo!12#2 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.\nOPEN - pipeline canceled; repo!12#2 sleeps until that changes\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "no result in time",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: no result in 6 h (last answer: running) 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: watching repo!12#2\nDONE - nothing new\nFOR ME - Look at repo!12: no result in 6 h.\n   What happened: no result in 6 h (last answer: running) at 08:45.\n   Why you: only a push, a rerun or the merge moves this on, and the watch makes none of them.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: the watch sleeps as repo!12#2 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.\nOPEN - no result in 6 h (last answer: running); repo!12#2 sleeps until that changes\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "the watch broken",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: watch broken: glab: 401 Unauthorized 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: watch broken: glab: 401 Unauthorized.\n   What happened: watch broken: glab: 401 Unauthorized at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: this watch has ended and writes nothing more.\nOPEN - watch broken: glab: 401 Unauthorized\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "the watch broken, a session behind it",
    "site": 5,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: watch broken: glab: 401 Unauthorized 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch repo!12 ended with no green: watch broken: glab: 401 Unauthorized\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: watch broken: glab: 401 Unauthorized.\n   What happened: watch broken: glab: 401 Unauthorized at 08:45; st-next was to start on its green.\n   Why you: the watch starts st-next on green alone, and whether it still starts is your word.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12; run `echo pin` where it still applies (the watch runs it on green, before that start); once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; this watch has ended and writes nothing more.\n   Starts: st-next\nOPEN - watch broken: glab: 401 Unauthorized; st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "no merge in a week",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: not merged in 7 days (last answer: waiting for approval) 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: watching repo!12#2\nDONE - nothing new\nFOR ME - Look at repo!12: not merged in 7 days.\n   What happened: not merged in 7 days (last answer: waiting for approval) at 08:45.\n   Why you: only a push, a rerun or the merge moves this on, and the watch makes none of them.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: the watch sleeps as repo!12#2 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.\nOPEN - not merged in 7 days (last answer: waiting for approval); repo!12#2 sleeps until that changes\nLEFT - nothing left",
    "alarm": false
  },
  {
    "case": "a fix slice that did not start",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: pipeline red; no fix slice started: session x works there 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: watching repo!12#2\nDONE - nothing new\nFOR ME - Look at repo!12: pipeline red; no fix slice started.\n   What happened: pipeline red; no fix slice started: session x works there at 08:45, for https://gitlab.com/g/p/-/merge_requests/12\n   Why you: only a push, a rerun or the merge moves this on, and the watch makes none of them.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7\n   What to expect: the watch sleeps as repo!12#2 and writes nothing while nothing changes; a push, a rerun or the merge wakes it, with its flags and its on-green, and after 7 days asleep it ends.\nOPEN - pipeline red; no fix slice started: session x works there; repo!12#2 sleeps until that changes\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "seven days asleep",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: asleep 7 days with no change: red again after one fix: rspec 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: asleep 7 days with no change: red again after one fix: rspec.\n   What happened: asleep 7 days with no change: red again after one fix: rspec at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12\n   What to expect: this watch has ended and writes nothing more.\nOPEN - asleep 7 days with no change: red again after one fix: rspec\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a fix slice that closed with no watch, a session behind it",
    "site": 5,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: st-fix-1 closed without arming the watch again 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch repo!12 ended with no green: st-fix-1 closed without arming the watch again\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: st-fix-1 closed without arming the watch again.\n   What happened: st-fix-1 closed without arming the watch again at 08:45; st-next was to start on its green.\n   Why you: the watch starts st-next on green alone, and whether it still starts is your word.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12; once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; this watch has ended and writes nothing more.\n   Starts: st-next\nOPEN - st-fix-1 closed without arming the watch again; st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a red after the merge",
    "site": 4,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merged; main pipeline red 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: none\nDONE - nothing new\nFOR ME - Look at repo!12: merged; main pipeline red.\n   What happened: merged; main pipeline red at 08:45, for https://gitlab.com/g/p/-/merge_requests/12\n   Why you: the request has merged, and what its target branch does after is reported, never fixed.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7; its on-green was not run, your call: `echo pin`\n   What to expect: nothing more comes from this watch.\nOPEN - merged; main pipeline red\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a red after the merge, a session behind it",
    "site": 5,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merged; main pipeline red 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch repo!12 ended with no green: merged; main pipeline red\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: merged; main pipeline red.\n   What happened: merged; main pipeline red at 08:45, for https://gitlab.com/g/p/-/merge_requests/12; st-next was to start on its green.\n   Why you: what its target branch does after the merge is reported, never fixed, and whether it still starts is your word.\n   What to do: look at https://gitlab.com/g/p/-/pipelines/7; run `echo pin` where it still applies (the watch runs it on green, before that start); once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; nothing more comes from this watch.\n   Starts: st-next\nOPEN - merged; main pipeline red; st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "no result after the merge",
    "site": 5,
    "section": "## repo!12 · 2027-01-15 08:46\nWatch: merged; no result in 6 h (last answer: running) 08:45 · sha fffffff · 45 min · https://gitlab.com/g/p/-/merge_requests/12\nNext: pending st-next\nPrompt: /Users/me/st-next.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/st-next.md)\"\nWaits: the watch repo!12 ended with no green: merged; no result in 6 h (last answer: running)\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: merged; no result in 6 h.\n   What happened: merged; no result in 6 h (last answer: running) at 08:45; st-next was to start on its green.\n   Why you: what its target branch does after the merge is reported, never fixed, and whether it still starts is your word.\n   What to do: look at https://gitlab.com/g/p/-/merge_requests/12; run `echo pin` where it still applies (the watch runs it on green, before that start); once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; nothing more comes from this watch.\n   Starts: st-next\nOPEN - merged; no result in 6 h (last answer: running); st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a check's start left to you",
    "site": 5,
    "section": "## cut · 2027-01-15 08:46\nWatch: no result by 2027-01-22 08:00 (last answer: not yet) 08:45 · sha fffffff · 45 min\nNext: pending st-next\nPrompt: /Users/me/claude/spawned/st-next-20270115-080000.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/claude/spawned/st-next-20270115-080000.md)\"\nWaits: the watch cut ended with no green: no result by 2027-01-22 08:00 (last answer: not yet)\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: no result by 2027-01-22 08:00.\n   What happened: no result by 2027-01-22 08:00 (last answer: not yet) at 08:45; st-next was to start on its green.\n   Why you: the watch starts st-next on green alone, and whether it still starts is your word.\n   What to do: see what it waited for; once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; this watch has ended and writes nothing more; a session that adds it again with the same name and prompt takes this step and the start off your list.\n   Starts: st-next\nOPEN - no result by 2027-01-22 08:00 (last answer: not yet); st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  },
  {
    "case": "a check's date passed",
    "site": 4,
    "section": "## dated · 2027-01-15 08:46\nWatch: no result by 2027-01-15 08:00 (last answer: not yet) 08:45 · sha fffffff · 45 min\nNext: none\nDONE - nothing new\nFOR ME - Look at dated: no result by 2027-01-15 08:00.\n   What happened: no result by 2027-01-15 08:00 (last answer: not yet) at 08:45.\n   Why you: the watch has ended, and nothing else looks at it.\n   What to do: see what it waited for.\n   What to expect: this watch has ended and writes nothing more; a session that adds it again with the same name takes this step off your list.\nOPEN - no result by 2027-01-15 08:00 (last answer: not yet)\nLEFT - see the close that registered this watch",
    "alarm": true
  },
  {
    "case": "a check's red",
    "site": 5,
    "section": "## cut · 2027-01-15 08:46\nWatch: check red: release 2.4 was deleted 08:45 · sha fffffff · 45 min\nNext: pending st-next\nPrompt: /Users/me/claude/spawned/st-next-20270115-080000.md — launch: cd /Users/me/repo && claude -n st-next --model opus --effort high \"$(cat /Users/me/claude/spawned/st-next-20270115-080000.md)\"\nWaits: the watch cut ended with no green: check red: release 2.4 was deleted\nDONE - nothing new\nFOR ME - Decide whether st-next still starts: check red: release 2.4 was deleted.\n   What happened: check red: release 2.4 was deleted at 08:45: the check exited 1, which a watch reads as red; while what it waits for has not happened, a check exits 2; st-next was to start on its green.\n   Why you: the watch starts st-next on green alone, and whether it still starts is your word.\n   What to do: see what it waited for; once st-next may start, mark this done; if it is not wanted any more, run `flowkit-start discard st-next` first.\n   What to expect: st-next starts once this is marked done; this watch has ended and writes nothing more; a session that adds it again with the same name and prompt takes this step and the start off your list.\n   Starts: st-next\nOPEN - check red: release 2.4 was deleted; st-next waits for your word\nLEFT - nothing left",
    "alarm": true
  }
]
