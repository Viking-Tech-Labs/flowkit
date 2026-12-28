// capacity/running.json as handoff's capacity.py writes it (pass_running, the tick's pass): the board reads
// it (freeWatchesOf, restoreOf), and handoff's test_capacity.py parses what follows `export default` as JSON
// and checks its version and shape against a real pass; test_backend.py reads it with backend.watches().
// coord-1 runs again in this boot, busy with only a Monitor; before the boot a-s1 ran in a tmux pane and is
// missing, b-s1 was tried by the last restore (restore.ts), and d-s1's close is recorded. The boot's first pass
// turned the file (`before.turned`) a minute after the boot, and gave each its role: three slices and coord-1. The
// user had got ready for that restart (`before.prepared`), and tmux was started empty after the restore
// (`aside`, looked for a day from then).
export default {
  "version": 1,
  "at": 1786700000.0,
  "bootId": "boot-2",
  "boot": 1786699000.0,
  "command": true,
  "way": "command",
  "running": [
    {
      "id": "00000000-0000-4000-8000-000000000003",
      "name": "coord-1",
      "cwd": "/Users/me/repo",
      "pid": 803,
      "pane": "main:@1.%3"
    }
  ],
  "background": {
    "803": {
      "session": "00000000-0000-4000-8000-000000000003",
      "statusAt": 1786699950123,
      "work": [
        ["monitor", "b1", 1786699500.0, null]
      ],
      "shells": 1,
      "watches": [
        ["monitor", "b1", 1786699500.0, null]
      ]
    }
  },
  "gone": [
    {
      "id": "00000000-0000-4000-8000-000000000005",
      "name": "e-s1",
      "cwd": "/Users/me/repo",
      "pid": 805,
      "pane": "main:@1.%5",
      "seen": 1786699985.0
    }
  ],
  "before": {
    "at": 1786698900.0,
    "turned": 1786699060.0,
    "prepared": true,
    "sessions": [
      {
        "id": "00000000-0000-4000-8000-000000000001",
        "name": "a-s1",
        "cwd": "/Users/me/repo",
        "pid": 701,
        "pane": "main:@1.%1",
        "seen": 1786698900.0,
        "until": 1786786300.0,
        "carried": false,
        "role": "slice",
        "story": "a",
        "aside": true
      },
      {
        "id": "00000000-0000-4000-8000-000000000002",
        "name": "b-s1",
        "cwd": "/Users/me/notes",
        "pid": 702,
        "pane": "main:@1.%2",
        "seen": 1786698900.0,
        "until": 1786786300.0,
        "carried": false,
        "role": "slice",
        "story": "b",
        "aside": true
      },
      {
        "id": "00000000-0000-4000-8000-000000000003",
        "name": "coord-1",
        "cwd": "/Users/me/repo",
        "pid": 703,
        "pane": "main:@1.%3",
        "seen": 1786698900.0,
        "until": 1786785400.0,
        "carried": false,
        "role": "coordinator",
        "story": null
      },
      {
        "id": "00000000-0000-4000-8000-000000000004",
        "name": "d-s1",
        "cwd": "/Users/me/repo",
        "pid": 704,
        "pane": "main:@1.%4",
        "seen": 1786698900.0,
        "until": 1786786300.0,
        "carried": false,
        "role": "slice",
        "story": "d",
        "aside": true
      }
    ]
  },
  "back": {
    "00000000-0000-4000-8000-000000000003": "00000000-0000-4000-8000-000000000003"
  }
}
