// capacity/restart-hold as handoff's capacity.py writes it (`restart-hold on --minutes 20`, then the tick's pass,
// move_hold): ready at its limit, while demo-s2's turn and its test run still went on. The board reads it
// (restartHoldOf) but for `panes` and `looked`, which are that pass's own, and handoff's test_capacity.py parses what
// follows `export default` as JSON and checks its shape against a real pass.
export default {
  "at": 1786698500.0,
  "by": "you",
  "bootId": "boot-1",
  "os": "26B131",
  "limit": 1786699700.0,
  "until": 1786703300.0,
  "readyAt": 1786699704.5,
  "why": "limit",
  "waits": [
    {
      "name": "demo-s2",
      "sessionId": "aaaaaaaa-5555-5555-5555-555555555555",
      "what": "turn",
      "since": 1786699100.25
    },
    {
      "name": "demo-s2",
      "sessionId": "aaaaaaaa-5555-5555-5555-555555555555",
      "what": "command",
      "since": 1786698204.0
    }
  ],
  "steps": ["release your test hold (emulator): flowkit-capacity release --for me"],
  "cost": {
    "level": "work",
    "text": "real work is lost: \"Run the E2E suite\", 25 minutes in, would have to start over (demo-s2); 1 session is cut off and carries on by itself (demo-s2)"
  },
  "saved": {
    "at": 1786699704.0,
    "code": 0,
    "said": "saved 3 panes"
  },
  "looked": {
    "at": 1786699704.5,
    "of": 2893417061
  },
  "panes": ["aaaaaaaa-5555-5555-5555-555555555555"]
}
