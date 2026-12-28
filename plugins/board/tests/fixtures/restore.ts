// capacity/restore.json as handoff's capacity.py writes it (restore, its worker's restore_run): a run of
// this boot that nobody pressed, done `partly`, b-s1 tried and not back, coord-1 back on a login that is out.
// The board reads it (restoreOf) beside running.ts, and handoff's test_capacity.py parses what follows
// `export default` as JSON and checks its version and shape against a real run.
export default {
  "version": 1,
  "result": "partly",
  "why": null,
  "by": "prepared",
  "way": "command",
  "state": "done",
  "pid": 48211,
  "bootId": "boot-2",
  "started": 1786699700.0,
  "ended": 1786699760.0,
  "sessions": [
    {
      "id": "00000000-0000-4000-8000-000000000002",
      "name": "b-s1",
      "cwd": "/Users/me/notes",
      "pane": "main:@1.%2",
      "restorable": true,
      "aside": false,
      "tried": true,
      "why": null,
      "role": "slice",
      "story": "b",
      "as": null,
      "status": null,
      "login": null
    },
    {
      "id": "00000000-0000-4000-8000-000000000003",
      "name": "coord-1",
      "cwd": "/Users/me/repo",
      "pane": "main:@1.%3",
      "restorable": true,
      "aside": false,
      "tried": false,
      "why": null,
      "role": "coordinator",
      "story": null,
      "as": null,
      "status": "busy",
      "login": "out"
    }
  ],
  "ran": {
    "code": 0,
    "why": null,
    "lines": ["restored 1 window"],
    "said": "restored 1 window"
  }
}
