// Step texts and the request URLs written out in them, canonical, each once: what the watch poller asks the
// forge about (handoff's watch.py, forge_urls) and the URLs the board reads among a step's requests. A copy of
// handoff's own fixture, tests/fixtures/request-urls.json, which test_cli.py holds this copy to.
export default [
  {
    "case": "a GitLab URL",
    "text": "Merge https://gitlab.com/g/p/-/merge_requests/12 once it is green.",
    "urls": [
      "https://gitlab.com/g/p/-/merge_requests/12"
    ]
  },
  {
    "case": "written another way: scheme, host case, no /-/, a path after the number",
    "text": "Review HTTP://GitLab.Example/g/sub/app/merge_requests/7/diffs and https://github.com/o/r/pull/9#issuecomment-1",
    "urls": [
      "https://gitlab.example/g/sub/app/-/merge_requests/7",
      "https://github.com/o/r/pull/9"
    ]
  },
  {
    "case": "a name without its URL is none",
    "text": "Merge !12, app!13 and PR 7, then MR #8.",
    "urls": []
  },
  {
    "case": "one request written twice is one",
    "text": "Approve https://gitlab.com/g/p/-/merge_requests/12 (same as https://GITLAB.com/g/p/merge_requests/12).",
    "urls": [
      "https://gitlab.com/g/p/-/merge_requests/12"
    ]
  },
  {
    "case": "in a link, in code, in brackets",
    "text": "See [the MR](https://gitlab.com/g/p/-/merge_requests/3), `https://github.com/o/r/pull/4` and <https://gitlab.com/g/p/-/merge_requests/5>.",
    "urls": [
      "https://gitlab.com/g/p/-/merge_requests/3",
      "https://github.com/o/r/pull/4",
      "https://gitlab.com/g/p/-/merge_requests/5"
    ]
  },
  {
    "case": "an issue, a pipeline, a commit are none",
    "text": "Look at https://gitlab.com/g/p/-/issues/5, https://gitlab.com/g/p/-/pipelines/6 and https://github.com/o/r/commit/abc.",
    "urls": []
  },
  {
    "case": "a name and a URL beside it",
    "text": "Merge app!12 and https://gitlab.com/g/app/-/merge_requests/13 in that order.",
    "urls": [
      "https://gitlab.com/g/app/-/merge_requests/13"
    ]
  },
  {
    "case": "a URL ended by a quote or a space of another kind",
    "text": "Open 'https://gitlab.com/g/p/-/merge_requests/21' and https://gitlab.com/g/p/-/merge_requests/22 now.",
    "urls": [
      "https://gitlab.com/g/p/-/merge_requests/21",
      "https://gitlab.com/g/p/-/merge_requests/22"
    ]
  }
]
