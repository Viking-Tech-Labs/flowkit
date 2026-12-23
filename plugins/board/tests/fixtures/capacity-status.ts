// capacity/status.json as handoff's capacity.py writes it: the board reads this, and handoff's
// test_capacity.py parses what follows `export default` as JSON and checks its shape against the writer.
export default {
  "version": 3,
  "at": 1786700000.0,
  "agents": "known",
  "slots": 3,
  "used": 2,
  "caps": [
    {
      "kind": "test",
      "cap": 1,
      "used": 1,
      "chains": [
        "demo"
      ]
    }
  ],
  "repos": [
    {
      "path": "/Users/me/app",
      "slots": 1,
      "used": 1
    }
  ],
  "chains": [
    {
      "tree": "/Users/me/app-wt",
      "repo": "/Users/me/app",
      "story": "demo",
      "sessions": [
        {
          "name": "demo-s2",
          "session": "aaaaaaaa-5555-5555-5555-555555555555",
          "status": "busy",
          "stalled": false
        },
        {
          "name": "demo-review",
          "session": "bbbbbbbb-5555-5555-5555-555555555555",
          "status": "idle",
          "stalled": false
        }
      ],
      "pid": null,
      "state": "running",
      "kind": "",
      "weight": 1,
      "kinds": [
        "test"
      ]
    },
    {
      "tree": "/Users/me/lib",
      "repo": "/Users/me/lib",
      "story": "side",
      "sessions": [],
      "state": "launching",
      "pid": "4242",
      "kind": "",
      "weight": 1,
      "kinds": []
    }
  ],
  "resources": [
    {
      "name": "emulator",
      "session": "me",
      "holder": "me",
      "story": "",
      "since": 1786700000.0,
      "why": "test hold",
      "until": 1786701800.0,
      "stop": null,
      "label": null,
      "kind": null,
      "left": null,
      "purpose": null,
      "phase": null,
      "serves": [],
      "readyAt": null,
      "readyUntil": null,
      "steps": null,
      "part": null,
      "askedAt": null,
      "unheard": null,
      "readyAbout": null,
      "endsAbout": null
    },
    {
      "name": "simulator",
      "session": "aaaaaaaa-5555-5555-5555-555555555555",
      "holder": "demo-s2",
      "story": "demo",
      "since": 1786700000.0,
      "why": "take",
      "until": null,
      "stop": null,
      "label": null,
      "kind": null,
      "left": null,
      "purpose": "you",
      "phase": "ready",
      "serves": [
        {
          "queue": "demo",
          "item": "Login screen",
          "readyAt": 1786699700.0,
          "result": null
        },
        {
          "queue": "demo",
          "item": "Settings toggle",
          "readyAt": null,
          "result": "passed"
        }
      ],
      "readyAt": 1786699700.0,
      "readyUntil": 1786703300.0,
      "steps": "/Users/me/.claude/stories/demo.ready-to-test.md",
      "part": "part 1: the sign-in",
      "askedAt": null,
      "unheard": null,
      "readyAbout": null,
      "endsAbout": null
    },
    {
      "name": "backend",
      "session": null,
      "holder": null,
      "story": null,
      "since": null,
      "why": null,
      "until": null,
      "stop": {
        "state": "stopped",
        "at": 1786699200.0,
        "code": null
      },
      "label": null,
      "kind": null,
      "left": {
        "text": "s1 seed !3",
        "at": 1786698900.0,
        "by": "demo-s1"
      },
      "purpose": null,
      "phase": null,
      "serves": [],
      "readyAt": null,
      "readyUntil": null,
      "steps": null,
      "part": null,
      "askedAt": null,
      "unheard": null,
      "readyAbout": null,
      "endsAbout": null
    }
  ],
  "queue": [
    {
      "id": 7,
      "name": "next-s1",
      "story": "next",
      "tree": "/Users/me/lib",
      "needs": [
        "simulator"
      ],
      "left": 2,
      "queued": 1786700100.0,
      "by": "coordinator",
      "continuation": false,
      "why": "slots 2/3",
      "first": false,
      "over_cap": false,
      "group": "queue",
      "asked": "Dana, Slack",
      "purpose": "you",
      "serves": [
        {
          "queue": "next",
          "item": "Guest checkout"
        }
      ],
      "held": null,
      "held_until": null,
      "pressed": null,
      "place": 1,
      "eta": 1786703100.0,
      "startsAbout": null,
      "readyAbout": null
    }
  ],
  "watches": [
    {
      "name": "app!12",
      "story": "demo",
      "state": "pending",
      "phase": "pipeline",
      "url": "https://gitlab.com/g/p/-/merge_requests/12",
      "sha": "1111111111111111111111111111111111111111",
      "armed": 1786699400.0,
      "polled": 1786699940.0,
      "answer": "pipeline running",
      "fix": null,
      "waits": null,
      "starts": null,
      "at": null,
      "says": null,
      "deadline": null
    },
    {
      "name": "lib!9",
      "story": "side",
      "state": "fixing",
      "phase": "pipeline",
      "url": "https://gitlab.com/g/p/-/merge_requests/9",
      "sha": "2222222222222222222222222222222222222222",
      "armed": 1786696400.0,
      "polled": 1786698200.0,
      "answer": "pipeline failed",
      "fix": {
        "name": "side-fix-1",
        "state": "started"
      },
      "waits": null,
      "starts": null,
      "at": null,
      "says": null,
      "deadline": null
    },
    {
      "name": "lib!10",
      "story": "next",
      "state": "waiting-base",
      "phase": "pipeline",
      "url": "https://gitlab.com/g/p/-/merge_requests/10",
      "sha": "3333333333333333333333333333333333333333",
      "armed": 1786697000.0,
      "polled": 1786698260.0,
      "answer": "pipeline failed",
      "fix": null,
      "waits": "lib!9",
      "starts": null,
      "at": null,
      "says": null,
      "deadline": null
    },
    {
      "name": "rerun-cut",
      "story": "rerun",
      "state": "waiting-at",
      "phase": "pipeline",
      "url": "",
      "sha": "4444444444444444444444444444444444444444",
      "armed": 1786698000.0,
      "polled": null,
      "answer": "",
      "fix": null,
      "waits": null,
      "starts": "rerun-s2",
      "at": 1786867200.0,
      "says": "the release/2.4 branch is cut",
      "deadline": null
    },
    {
      "name": "smoke-up",
      "story": "smoke",
      "state": "pending",
      "phase": "pipeline",
      "url": "",
      "sha": "5555555555555555555555555555555555555555",
      "armed": 1786525200.0,
      "polled": 1786699980.0,
      "answer": "staging still runs 2.3",
      "fix": null,
      "waits": null,
      "starts": "smoke-s2",
      "at": 1786694400.0,
      "says": "the staging deploy of 2.4",
      "deadline": 1787299200.0
    }
  ]
}
