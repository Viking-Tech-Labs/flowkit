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
        "yours": true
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
        "yours": false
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
        "yours": true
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
        "yours": true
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
        "yours": false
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
        "yours": false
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
        "yours": true
      }
    ]
  },
  {
    "case": "to test as a whole word only",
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
        "yours": false
      },
      {
        "item": "Route",
        "mr": "!9",
        "device": "sim",
        "state": "waiting to test",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": true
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
        "yours": false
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
        "yours": false
      },
      {
        "item": "Just a sentence",
        "mr": "",
        "device": "",
        "state": "",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false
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
        "yours": true
      },
      {
        "item": "B",
        "mr": "!2",
        "device": "sim",
        "state": "tested",
        "eta": "",
        "notes": "",
        "gate": "",
        "yours": false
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
        "yours": true
      }
    ]
  }
]
