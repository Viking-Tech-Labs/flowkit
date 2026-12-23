// Briefs and whom their headers say they are for: a copy of handoff's own fixture, tests/fixtures/brief-tests.json, which
// test_cli.py holds it to. handoff's capacity.py (prompt_tests) and the board's forTestOf read each the same.
export default [
  {
    "case": "one line a test, the item to the line's end",
    "text": "Repo: /r   Session: demo-rig\nNeeds: phone\nFor-test: demo#Login, on the \"Pay\" tab: retry #2\nFor-test: demo# Guest checkout  \n\nToday: x\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Login, on the \"Pay\" tab: retry #2"
      },
      {
        "queue": "demo",
        "item": "Guest checkout"
      }
    ]
  },
  {
    "case": "a line copied whole from the queue, after another field: its item",
    "text": "Kind: test   For-test: demo#Guest checkout \u00b7 !2 \u00b7 phone \u00b7 ready to test\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Guest checkout"
      }
    ]
  },
  {
    "case": "the same test twice is one",
    "text": "For-test: demo#Login\nFor-test: demo#Login\nFor-test: side_2#Login\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Login"
      },
      {
        "queue": "side_2",
        "item": "Login"
      }
    ]
  },
  {
    "case": "for its own check, in any case",
    "text": "Needs: phone\nFor-test: None\n",
    "purpose": "none",
    "serves": []
  },
  {
    "case": "none beside a test: the test",
    "text": "For-test: none\nFor-test: demo#Login\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Login"
      }
    ]
  },
  {
    "case": "nothing said",
    "text": "Needs: phone\nKind: test\n",
    "purpose": null,
    "serves": []
  },
  {
    "case": "words that are neither",
    "text": "For-test: Login\nFor-test: demo#\nFor-test: ../x#Login\nFor-test:\n",
    "purpose": null,
    "serves": []
  },
  {
    "case": "a word that is neither beside none",
    "text": "For-test: Login\nFor-test: none\n",
    "purpose": "none",
    "serves": []
  },
  {
    "case": "below the first blank line it is no header",
    "text": "Needs: phone\n \t \nFor-test: demo#Login\n",
    "purpose": null,
    "serves": []
  },
  {
    "case": "nor in the middle of a sentence, one space before it",
    "text": "Read the For-test: demo#Login line\n",
    "purpose": null,
    "serves": []
  },
  {
    "case": "an indented line, tabs between",
    "text": "\t\tFor-test:\tdemo#\tLogin\t\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Login"
      }
    ]
  },
  {
    "case": "one space before it is no field",
    "text": " For-test: demo#Login\n",
    "purpose": null,
    "serves": []
  },
  {
    "case": "lines that end in CR LF, and in CR alone",
    "text": "Needs: phone\r\nFor-test: demo#Login\rFor-test: demo#Guest\r\n\r\nFor-test: demo#Later\r\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Login"
      },
      {
        "queue": "demo",
        "item": "Guest"
      }
    ]
  },
  {
    "case": "Python's other line ends, one of them a blank line",
    "text": "For-test: demo#Login\u2028For-test: demo#Guest\u0085For-test: demo#Third\f\u001cFor-test: demo#Later\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Login"
      },
      {
        "queue": "demo",
        "item": "Guest"
      },
      {
        "queue": "demo",
        "item": "Third"
      }
    ]
  },
  {
    "case": "a no-break space inside an item stays, one before it is no item",
    "text": "For-test: demo#Guest\u00a0checkout\nFor-test: demo#\u00a0Login\n",
    "purpose": "you",
    "serves": [
      {
        "queue": "demo",
        "item": "Guest\u00a0checkout"
      }
    ]
  },
  {
    "case": "an empty brief",
    "text": "",
    "purpose": null,
    "serves": []
  }
]
