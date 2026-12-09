// Test-queue texts and the lines each gives, with whether each waits on the user: a copy of handoff's
// own fixture, tests/fixtures/test-lines.json, which test_cli.py holds it to. handoff's read_tests and
// is_yours and the board's parseTests and isYours read each the same.
export default [
  {
    "case": "a line that waits on you, under a heading",
    "text": "# epic test queue\nLogin · !1 · iPhone 15 · ready to test · 14:30 · Gate: device test\n",
    "lines": [
      {
        "item": "Login",
        "mr": "!1",
        "device": "iPhone 15",
        "state": "ready to test",
        "eta": "14:30",
        "notes": "Gate: device test",
        "gate": "device test",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a gate that starts with merges on green waits on nobody",
    "text": "Fonts · !2 · sim · ready to test ·  · Gate: merges on green once the pipeline is\n",
    "lines": [
      {
        "item": "Fonts",
        "mr": "!2",
        "device": "sim",
        "state": "ready to test",
        "eta": "",
        "notes": "Gate: merges on green once the pipeline is",
        "gate": "merges on green once the pipeline is",
        "yours": false,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a gate written in a field's place is lifted out of it",
    "text": "Colours · !3 · sim · ready to test · Gate: your look\n",
    "lines": [
      {
        "item": "Colours",
        "mr": "!3",
        "device": "sim",
        "state": "ready to test",
        "eta": "",
        "notes": "Gate: your look",
        "gate": "your look",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "the state in any case; merges on green later in the gate is no start",
    "text": "Icons · !4 · sim · Ready To Test ·  · Gate: device test, then merges on green\n",
    "lines": [
      {
        "item": "Icons",
        "mr": "!4",
        "device": "sim",
        "state": "Ready To Test",
        "eta": "",
        "notes": "Gate: device test, then merges on green",
        "gate": "device test, then merges on green",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "the gate's words alone are no state: an old line that passed",
    "text": "Maps · !5 · Galaxy · passed 22 Nov ·  · Gate: your device test\n",
    "lines": [
      {
        "item": "Maps",
        "mr": "!5",
        "device": "Galaxy",
        "state": "passed 22 Nov",
        "eta": "",
        "notes": "Gate: your device test",
        "gate": "your device test",
        "yours": false,
        "stage": "passed",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "building is not yet",
    "text": "Cart · !6 · emulator · building · 15:00 · on build 412 · Gate: device test (Android) · Gate: later\n",
    "lines": [
      {
        "item": "Cart",
        "mr": "!6",
        "device": "emulator",
        "state": "building",
        "eta": "15:00",
        "notes": "on build 412 · Gate: device test (Android) · Gate: later",
        "gate": "device test (Android)",
        "yours": false,
        "stage": "building",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a list marker is dropped; prose with the word gate is a note",
    "text": "- Vehicles · !7 · emulator · to test (you) ·  · held at the gate: his word\n",
    "lines": [
      {
        "item": "Vehicles",
        "mr": "!7",
        "device": "emulator",
        "state": "to test (you)",
        "eta": "",
        "notes": "held at the gate: his word",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "words that do not start with a stage wait on nobody, to test among them",
    "text": "Proto · !8 · sim · untested\nRoute · !9 · sim · waiting to test\n",
    "lines": [
      {
        "item": "Proto",
        "mr": "!8",
        "device": "sim",
        "state": "untested",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      },
      {
        "item": "Route",
        "mr": "!9",
        "device": "sim",
        "state": "waiting to test",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a header row is a line like any other",
    "text": "item · MR · device · state · ETA · notes\n",
    "lines": [
      {
        "item": "item",
        "mr": "MR",
        "device": "device",
        "state": "state",
        "eta": "ETA",
        "notes": "notes",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a missing field is empty, a sentence is an item",
    "text": "Short · !2 ·  ·  · 16:00\nJust a sentence\n",
    "lines": [
      {
        "item": "Short",
        "mr": "!2",
        "device": "",
        "state": "",
        "eta": "16:00",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      },
      {
        "item": "Just a sentence",
        "mr": "",
        "device": "",
        "state": "",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "CRLF line ends and blank lines",
    "text": "A · !1 · sim · ready to test\r\n\r\nB · !2 · sim · tested\r\n",
    "lines": [
      {
        "item": "A",
        "mr": "!1",
        "device": "sim",
        "state": "ready to test",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      },
      {
        "item": "B",
        "mr": "!2",
        "device": "sim",
        "state": "tested",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a # after a list marker is no heading",
    "text": "- # not a heading · !3 · sim · ready to test\n# a heading\n",
    "lines": [
      {
        "item": "# not a heading",
        "mr": "!3",
        "device": "sim",
        "state": "ready to test",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "the stage is the state's first word where it is one of the set; any other first word is none",
    "text": "A · !1 · sim · fixing: the e2e job failed\nB · !2 · sim · queued, wave 2, needs sim · 16:40\nC · !3 · sim · Testing on the phone\nD · !4 · sim · readying\nE · !5 · sim · to test (you)\nF · !6 · sim · merged\n",
    "lines": [
      {
        "item": "A",
        "mr": "!1",
        "device": "sim",
        "state": "fixing: the e2e job failed",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": "fixing",
        "since": null,
        "afterMerge": false
      },
      {
        "item": "B",
        "mr": "!2",
        "device": "sim",
        "state": "queued, wave 2, needs sim",
        "eta": "16:40",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": "queued",
        "since": null,
        "afterMerge": false
      },
      {
        "item": "C",
        "mr": "!3",
        "device": "sim",
        "state": "Testing on the phone",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": true,
        "stage": "testing",
        "since": null,
        "afterMerge": false
      },
      {
        "item": "D",
        "mr": "!4",
        "device": "sim",
        "state": "readying",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      },
      {
        "item": "E",
        "mr": "!5",
        "device": "sim",
        "state": "to test (you)",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": null,
        "since": null,
        "afterMerge": false
      },
      {
        "item": "F",
        "mr": "!6",
        "device": "sim",
        "state": "merged",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false,
        "stage": "merged",
        "since": null,
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a Since note is when the stage last changed, lifted out of a field's place as a gate is; one that is no time is a note",
    "text": "G · https://gitlab.com/g/p/-/merge_requests/7 · Pixel 8 · ready to test ·  · Gate: your device test · Since: 2026-12-09 14:31\nH · !8 · sim · building · 15:00 · Since: 2026-13-40 10:00\nI · !9 · sim · fixing · Since: 2026-12-09 14:31\nJ · !10 · sim · ready · Since: 2026-12-09 9:05 · Since: 2026-12-09 10:00\n",
    "lines": [
      {
        "item": "G",
        "mr": "https://gitlab.com/g/p/-/merge_requests/7",
        "device": "Pixel 8",
        "state": "ready to test",
        "eta": "",
        "notes": "Gate: your device test · Since: 2026-12-09 14:31",
        "gate": "your device test",
        "yours": true,
        "stage": "ready",
        "since": "2026-12-09 14:31",
        "afterMerge": false
      },
      {
        "item": "H",
        "mr": "!8",
        "device": "sim",
        "state": "building",
        "eta": "15:00",
        "notes": "Since: 2026-13-40 10:00",
        "gate": "",
        "yours": false,
        "stage": "building",
        "since": null,
        "afterMerge": false
      },
      {
        "item": "I",
        "mr": "!9",
        "device": "sim",
        "state": "fixing",
        "eta": "",
        "notes": "Since: 2026-12-09 14:31",
        "gate": "",
        "yours": false,
        "stage": "fixing",
        "since": "2026-12-09 14:31",
        "afterMerge": false
      },
      {
        "item": "J",
        "mr": "!10",
        "device": "sim",
        "state": "ready",
        "eta": "Since: 2026-12-09 9:05",
        "notes": "Since: 2026-12-09 10:00",
        "gate": "",
        "yours": true,
        "stage": "ready",
        "since": "2026-12-09 10:00",
        "afterMerge": false
      }
    ]
  },
  {
    "case": "a gate after the release, the merge or the deploy, or QA on develop or staging, waits past the merge",
    "text": "K · !11 · browser · ready to look · Gate: your look (QA on develop after the release)\nL · !12 · sim · ready ·  · Gate: your word, after merge\nM · !13 · sim · ready ·  · Gate: your look, released after the merge request is approved\nN · !14 · sim · ready ·  · Gate: after-merge look\nO · !15 · sim · ready ·  · Gate: your look after deployment\nP · !16 · sim · ready ·  · Gate: your look after the next release\nQ · !17 · sim · merged ·  · Gate: merges on green (the pin); merged, QA on develop left\nR · !18 · sim · ready ·  · Gate: your look on staging\n",
    "lines": [
      {
        "item": "K",
        "mr": "!11",
        "device": "browser",
        "state": "ready to look",
        "eta": "",
        "notes": "Gate: your look (QA on develop after the release)",
        "gate": "your look (QA on develop after the release)",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": true
      },
      {
        "item": "L",
        "mr": "!12",
        "device": "sim",
        "state": "ready",
        "eta": "",
        "notes": "Gate: your word, after merge",
        "gate": "your word, after merge",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": true
      },
      {
        "item": "M",
        "mr": "!13",
        "device": "sim",
        "state": "ready",
        "eta": "",
        "notes": "Gate: your look, released after the merge request is approved",
        "gate": "your look, released after the merge request is approved",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": true
      },
      {
        "item": "N",
        "mr": "!14",
        "device": "sim",
        "state": "ready",
        "eta": "",
        "notes": "Gate: after-merge look",
        "gate": "after-merge look",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      },
      {
        "item": "O",
        "mr": "!15",
        "device": "sim",
        "state": "ready",
        "eta": "",
        "notes": "Gate: your look after deployment",
        "gate": "your look after deployment",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": true
      },
      {
        "item": "P",
        "mr": "!16",
        "device": "sim",
        "state": "ready",
        "eta": "",
        "notes": "Gate: your look after the next release",
        "gate": "your look after the next release",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": true
      },
      {
        "item": "Q",
        "mr": "!17",
        "device": "sim",
        "state": "merged",
        "eta": "",
        "notes": "Gate: merges on green (the pin); merged, QA on develop left",
        "gate": "merges on green (the pin); merged, QA on develop left",
        "yours": false,
        "stage": "merged",
        "since": null,
        "afterMerge": true
      },
      {
        "item": "R",
        "mr": "!18",
        "device": "sim",
        "state": "ready",
        "eta": "",
        "notes": "Gate: your look on staging",
        "gate": "your look on staging",
        "yours": true,
        "stage": "ready",
        "since": null,
        "afterMerge": false
      }
    ]
  }
]
