// capacity/restart-reasons.json as handoff's capacity.py writes it (the tick's pass, pass_reasons): an update of macOS that
// waits, and a line of the person's own reason_cmd. The board reads it (restartReasonsOf), and handoff's test_capacity.py
// parses what follows `export default` as JSON and holds it to a real pass.
export default {
  "version": 1,
  "at": 1786700100.0,
  "bootId": "boot-1",
  "reasons": [
    {
      "kind": "update",
      "why": "macOS 27.3.1 waits in Software Update",
      "since": 1786406886.0
    },
    {
      "kind": "own",
      "why": "the network buffers are nearly full",
      "since": 1786698900.5
    }
  ]
}
