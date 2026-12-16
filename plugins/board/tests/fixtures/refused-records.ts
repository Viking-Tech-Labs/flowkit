// Refusal records as handoff writes them (handoff.py's PermissionDenied, PostToolBatch and Stop hooks) and the
// `refused` the export gives each session for its record. A copy of handoff's own fixture,
// tests/fixtures/refused-records.json, which test_cli.py holds this copy to.
export default [
  {
    "case": "a Bash command the session's turn ended on",
    "pid": 4242,
    "record": {
      "session": "s-1",
      "pid": 4242,
      "at": 1786699400.25,
      "call": "toolu_01",
      "prompt": "p-1",
      "tool": "Bash",
      "purpose": "Make the marker the tests read",
      "command": "touch probe-flag && sh run-tests.sh",
      "cut": false,
      "reason": "Destructive or Unwanted Actions",
      "key": "0f3c",
      "since": 1786699412.5
    },
    "refused": {
      "since": 1786699412500,
      "tool": "Bash",
      "purpose": "Make the marker the tests read",
      "command": "touch probe-flag && sh run-tests.sh",
      "cut": false,
      "reason": "Destructive or Unwanted Actions"
    }
  },
  {
    "case": "a record of another process than the session's live one: it was resumed since",
    "pid": 4243,
    "record": {
      "session": "s-1",
      "pid": 4242,
      "at": 1786699400.25,
      "call": "toolu_01",
      "prompt": "p-1",
      "tool": "Bash",
      "purpose": "Make the marker the tests read",
      "command": "touch probe-flag && sh run-tests.sh",
      "cut": false,
      "reason": "Destructive or Unwanted Actions",
      "key": "0f3c",
      "since": 1786699412.5
    },
    "refused": null
  },
  {
    "case": "a command longer than the record keeps: cut, and says so",
    "pid": 4242,
    "record": {
      "session": "s-2",
      "pid": 4242,
      "at": 1786699500,
      "call": "toolu_02",
      "prompt": "p-2",
      "tool": "Bash",
      "purpose": "Write the brief",
      "command": "cat > /Users/me/notes/brief.md <<'EOF'\nRepo: /Users/me/repo\n",
      "cut": true,
      "reason": "The server-side auto mode classifier judged this action dangerous (it gave no explanation)",
      "key": "77aa",
      "since": 1786699511
    },
    "refused": {
      "since": 1786699511000,
      "tool": "Bash",
      "purpose": "Write the brief",
      "command": "cat > /Users/me/notes/brief.md <<'EOF'\nRepo: /Users/me/repo\n",
      "cut": true,
      "reason": "The server-side auto mode classifier judged this action dangerous (it gave no explanation)"
    }
  },
  {
    "case": "a tool that takes no command: its input as JSON, and no purpose",
    "pid": 4242,
    "record": {
      "session": "s-3",
      "pid": 4242,
      "at": 1786699600,
      "call": "toolu_03",
      "prompt": "p-3",
      "tool": "Write",
      "purpose": null,
      "command": "{\"file_path\": \"/Users/me/repo/CLAUDE.md\", \"content\": \"Tests: sh run-tests.sh\\n\"}",
      "cut": false,
      "reason": "Instruction Poisoning",
      "key": "9d21",
      "since": 1786699601
    },
    "refused": {
      "since": 1786699601000,
      "tool": "Write",
      "purpose": null,
      "command": "{\"file_path\": \"/Users/me/repo/CLAUDE.md\", \"content\": \"Tests: sh run-tests.sh\\n\"}",
      "cut": false,
      "reason": "Instruction Poisoning"
    }
  },
  {
    "case": "no record",
    "pid": 4242,
    "record": null,
    "refused": null
  },
  {
    "case": "a record with no end of its turn: never the board's, handoff keeps that one under another name",
    "pid": 4242,
    "record": {
      "session": "s-4",
      "pid": 4242,
      "at": 1786699700,
      "call": "toolu_04",
      "prompt": "p-4",
      "tool": "Bash",
      "purpose": null,
      "command": "rm -f stale.lock",
      "cut": false,
      "reason": "Destructive or Unwanted Actions",
      "key": "5b10"
    },
    "refused": null
  }
]
