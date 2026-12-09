// Retry records as handoff writes them (handoff.py's waiters, api_error_hook, `flowkit-session claim`) and the
// `limit` the export gives each session for its record, with what `flowkit-session continue` answers then
// ("" where it would type, its line in UTC). A copy of handoff's own fixture, tests/fixtures/limit-records.json,
// which test_cli.py holds this copy to.
export default [
  {
    "case": "a usage limit that waits for its reset, its waiter alive",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786703600,
      "due": 1786703780,
      "continues_at": {
        "at": 1786703780,
        "pid": 4300,
        "stop": 1786699400
      }
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "waiting",
      "reset": 1786703600000,
      "continuesAt": 1786703780000,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": "the limit resets at 10:33"
  },
  {
    "case": "the plan of a waiter that died is none",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786703600,
      "due": 1786703780,
      "continues_at": {
        "at": 1786703780,
        "pid": 4300,
        "stop": 1786699400
      }
    },
    "waiter": false,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "waiting",
      "reset": 1786703600000,
      "continuesAt": null,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": "the limit resets at 10:33"
  },
  {
    "case": "after its reset, a dialog in the way: the next slot",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "dialog",
      "reset": 1786699940,
      "due": 1786701800,
      "continues_at": {
        "at": 1786701800,
        "pid": 4300,
        "stop": 1786699400
      }
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "dialog",
      "reset": 1786699940000,
      "continuesAt": 1786701800000,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": ""
  },
  {
    "case": "a new stop not planned yet: no state, and the plan of the stop before is none",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "reset": 1786696000,
      "continues_at": {
        "at": 1786696200,
        "pid": 4300,
        "stop": 1786696400
      },
      "handled": 1786696400
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": null,
      "reset": 1786696000000,
      "continuesAt": null,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": ""
  },
  {
    "case": "an API error: no reset, no plan to show, no login",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "overloaded",
      "at": 1786699880,
      "pid": 4242,
      "name": "app-s2",
      "attempts": 1,
      "continued_at": 1786699100,
      "continues_at": {
        "at": 1786700060,
        "pid": 4300,
        "stop": 1786699880
      }
    },
    "waiter": true,
    "account": null,
    "limit": {
      "cause": "error",
      "error": "overloaded",
      "at": 1786699880000,
      "state": null,
      "reset": null,
      "continuesAt": null,
      "continuedAt": 1786699100000,
      "tries": 1,
      "login": null,
      "claim": null
    },
    "continue": ""
  },
  {
    "case": "claimed by a hook of his own: the claim, and no continue of flowkit's",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786703600,
      "continues_at": {
        "at": 1786703780,
        "pid": 4300,
        "stop": 1786699400
      },
      "claim": {
        "by": "mover",
        "at": 1786699940,
        "until": 1786700840,
        "pid": 4242
      }
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "waiting",
      "reset": 1786703600000,
      "continuesAt": null,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": {
        "by": "mover",
        "until": 1786700840000
      }
    },
    "continue": "claimed by mover until 09:47"
  },
  {
    "case": "a claim for the process the session ran in before is none",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786699970,
      "continues_at": {
        "at": 1786700150,
        "pid": 4300,
        "stop": 1786699400
      },
      "claim": {
        "by": "mover",
        "at": 1786699100,
        "until": 1786700840,
        "pid": 1111
      }
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "waiting",
      "reset": 1786699970000,
      "continuesAt": 1786700150000,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": ""
  },
  {
    "case": "a claim that ran out is none",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786699970,
      "continues_at": {
        "at": 1786699990,
        "pid": 4300,
        "stop": 1786699400
      },
      "claim": {
        "by": "mover",
        "at": 1786699100,
        "until": 1786699995,
        "pid": 4242
      }
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "waiting",
      "reset": 1786699970000,
      "continuesAt": 1786699990000,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": ""
  },
  {
    "case": "continued by flowkit",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 1,
      "state": "continued",
      "handled": 1786699400,
      "reset": 1786699500,
      "continued_for": 1786699500,
      "continued_at": 1786699700,
      "continues_at": null
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "continued",
      "reset": 1786699500000,
      "continuesAt": null,
      "continuedAt": 1786699700000,
      "tries": 1,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": "flowkit continued it at 09:28"
  },
  {
    "case": "given up after three continues that ended on the limit again",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 3,
      "state": "gave-up",
      "handled": 1786699400,
      "reset": null,
      "continues_at": null
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "gave-up",
      "reset": null,
      "continuesAt": null,
      "continuedAt": null,
      "tries": 3,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": ""
  },
  {
    "case": "a continue being typed",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786699900,
      "typing": 1786699995,
      "continues_at": {
        "at": 1786699980,
        "pid": 4300,
        "stop": 1786699400
      }
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "waiting",
      "reset": 1786699900000,
      "continuesAt": 1786699980000,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": "/Users/me/.claude-work",
        "email": "me@example.com"
      },
      "claim": null
    },
    "continue": "flowkit is typing its continue"
  },
  {
    "case": "Claude Code's own wait, on the default login, whose account file names another account now",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 4242,
      "name": "app-s2",
      "config": null,
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "native",
      "handled": 1786699400,
      "reset": 1786701800,
      "continues_at": null
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-2",
      "organizationUuid": "org-1",
      "emailAddress": "other@example.com"
    },
    "limit": {
      "cause": "usage",
      "error": "rate_limit",
      "at": 1786699400000,
      "state": "native",
      "reset": 1786701800000,
      "continuesAt": null,
      "continuedAt": null,
      "tries": 0,
      "login": {
        "config": null,
        "email": null
      },
      "claim": null
    },
    "continue": "Claude Code continues it itself at the reset"
  },
  {
    "case": "a record of another process than the session's live one is none",
    "now": 1786700000,
    "pid": 4242,
    "record": {
      "session": "s-1",
      "kind": "rate_limit",
      "at": 1786699400,
      "pid": 1111,
      "name": "app-s2",
      "config": "/Users/me/.claude-work",
      "account": {
        "account": "acct-1",
        "organization": "org-1"
      },
      "continues": 0,
      "state": "waiting",
      "reset": 1786703600
    },
    "waiter": true,
    "account": {
      "accountUuid": "acct-1",
      "organizationUuid": "org-1",
      "emailAddress": "me@example.com"
    },
    "limit": null,
    "continue": "no-stop"
  },
  {
    "case": "no record is none",
    "now": 1786700000,
    "pid": 4242,
    "record": null,
    "waiter": true,
    "account": null,
    "limit": null,
    "continue": "no-stop"
  }
]

