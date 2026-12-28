export type CardState = 'needs-you' | 'stalled' | 'running' | 'done'

export type Chip = {
  id: string
  name: string
  state: 'working' | 'needs-you' | 'idle' | 'ended'
  detail?: string
  ctx?: number
  cost?: number
  model?: string
  startedAt?: number
  repo?: string
  cwd?: string
  isReporter: boolean
}

// at: the time in the heading of the section that lists it (`from`), epoch milliseconds.
export type Step = { key: string; text: string; from: string; at: number }

// A line of the story's test queue, <story>.tests.md: item · MR · device · state · ETA, then its
// notes as written; gate is the text of the notes' first "Gate:" field, empty without one; stage the
// state's fixed first word or null; since its "Since:" note's time, epoch milliseconds, or null; and
// afterMerge whether its gate waits for something after the merge.
export type TestLine = {
  item: string
  mr: string
  device: string
  state: string
  eta: string
  notes: string
  gate: string
  stage: 'building' | 'running' | 'queued' | 'ready' | 'testing' | 'fixing' | 'passed' | 'merged' | 'dropped' | null
  since: number | null
  afterMerge: boolean
}

export type Card = {
  story: string
  state: CardState
  why: string
  closes: number
  touchedMs: number
  next: string
  chips: Chip[]
  steps: Step[]
  links: string[]
  tests: TestLine[]
}

// capacity/status.json, as handoff's capacity.py writes it (version 3); the board only reads it.
// What a hold, or a queued launch, says of the tests of yours it is for, as handoff's capacity.py keeps it on the lease and on
// the queue entry (STAGING there); times in epoch seconds.
// An hour somebody said or the log measured, as handoff's capacity.py (hours) gives it; in epoch seconds.
export type Hour = { from: number; to: number; overdue?: boolean }

export type Served = {
  purpose?: string | null
  serves?: { queue: string; item: string; readyAt?: number | null; result?: string | null }[]
  phase?: string | null
  readyAt?: number | null
  readyUntil?: number | null
  askedAt?: number | null
  keptAt?: number | null
  steps?: string | null
  part?: string | null
  // since when its session was to be told that nobody started (a lease has more of it), and the hours: when the tests will be on it, and
  // when its session gives it back. A status.json of handoff 0.52.0 or older has none of the three; a lease has the hour its holder said
  unheard?: unknown
  readyAbout?: Hour | null
  endsAbout?: Hour | null
  estimate?: Hour | null
}

export type CapacityStatus = {
  version: number
  at: number
  agents: 'known' | 'unknown'
  slots: number
  used: number | null
  // per `cap` line of the config: its kind, cap and counted chains (used null while claude agents did not
  // answer); a status.json of handoff 0.32.0 or older has none
  caps?: { kind: string; cap: number; used: number | null; chains: string[] }[]
  chains: { story: string; sessions: { name: string; stalled: boolean }[] }[]
  resources: ({
    name: string
    session: string | null
    holder: string | null
    story: string | null
    since: number | null
    why: string | null
    until: number | null
    // the minute pass's stop of a free resource, until its next lease: a status.json of handoff 0.25.0 or older has none
    stop?: { state: 'stopped' | 'failed'; at: number; code: string | null } | null
    // what to call it, the kind its holder counts as and the build a session left on it: a status.json of handoff 0.34.0 or older has none
    label?: string | null
    kind?: string | null
    left?: { text: string; at: number; by: string } | null
    // whose tests its holder serves, and how far they are: a status.json of handoff 0.51.0 or older has none, nor has one that an
    // older flowkit-capacity wrote since, in a session that runs since before the update
  } & Served)[]
  queue: ({
    id: number
    name: string
    story: string
    tree: string
    needs: string[]
    queued: number | null
    by: string
    why: string
    eta: number | null
    waits?: string
    // who asked for it, kept until it starts (flowkit-spawn --asked-by): a status.json of handoff 0.34.0 or older has none
    asked?: string | null
    // put first in the drain's order (`flowkit-capacity start`), which the export's queue does not carry
    first?: boolean
    // the part of the line it waits in, in the drain's order: watch, first, priority or queue (the rest);
    // a status.json of handoff 0.33.0 or older has none
    group?: string
    // why it is held back until the user is there (`away`, `snoozed`) and until when, when the user pressed Prepare for it, and its
    // place in the whole line: a status.json of handoff 0.52.0 or older has none
    held?: string | null
    held_until?: number | null
    pressed?: number | null
    place?: number
    // when it starts: a status.json of handoff 0.52.0 or older has none
    startsAbout?: Hour | null
    // whose tests it serves, as on a resource, and when they would be on the devices it takes then
  } & Pick<Served, 'purpose' | 'serves' | 'readyAbout'>)[]
  watches: Watch[]
}

// An open watch of handoff's watch.py: a pipeline a script polls for a story, until its own section is recorded.
export type Watch = {
  name: string
  story: string
  state: string
  phase: string
  url: string
  armed: number
  polled: number | null
  answer: string
  fix: { name: string; state: string } | null
  waits: string | null
  // the session it starts on green, the time it sleeps until (epoch s) and the event in plain words:
  // a status.json of handoff 0.25.0 or older has none
  starts?: string | null
  at?: number | null
  says?: string | null
  // the time a check waits until in place of six hours (epoch s): a status.json of handoff 0.45.0 or older has none
  deadline?: number | null
}

// A pane parked at a start-up prompt, from handoff's flowkit/parked.json: claude asked before any
// session existed, so no session row says it waits. `line` is the prompt's first line.
export type Parked = { story: string; line: string; pane?: string; since?: number }

// The sessions from before the machine last booted that are missing, and the last run of `flowkit-capacity
// restore` (handoff's capacity/running.json and capacity/restore.json), and until when launches wait for them
// (`hold`, capacity.py's boot_hold, also capacity/restart-hold-off); times in epoch milliseconds. `aside`: put aside when
// tmux started empty, so only `restore --beside` brings it back. `prepared`: the user had got ready for the restart, null
// while no pass of handoff's has turned running.json since the boot, or an older one wrote it.
export type RestoreSession = {
  id: string
  name: string
  cwd: string
  pane: string | null
  restorable: boolean
  tried: boolean
  aside: boolean
  role: string | null
  story: string | null
}
// `by` who asked for the run (`press`, or `prepared` for one that began by itself; null of a handoff before
// 0.57.0), and whom it was for: whether it saw each back, why flowkit's own way did not bring one back (null for the
// others and for a restore_cmd's run), the id it runs as when that is another, and its login (`ok`, `out`)
export type RestoreRun = {
  state: 'running' | 'done'
  started: number | null
  ended: number | null
  result: string | null
  said: string | null
  by: string | null
  sessions: { id: string; name: string; role: string | null; story: string | null; back: boolean; why: string | null; as: string | null; login: string | null }[]
}
export type Restore = {
  before: { at: number | null; prepared: boolean | null } | null
  missing: RestoreSession[]
  command: boolean
  way: string | null
  run: RestoreRun | null
  hold: { until: number } | null
}

export type Snapshot = {
  at: number
  cards: Card[]
  loose: Chip[]
  isAgentsKnown: boolean
  isStoriesKnown: boolean
  capacity?: string[]
  watches?: Watch[]
  // by session id, the watches of each working session that only keeps watches
  free?: Record<string, number>
  restore?: Restore
  // by step key, the saved session a step holds while it waits for its start
  starts?: Record<string, string>
  // by step key, the running session that waits for the step (handoff's `need`)
  needed?: Record<string, string>
  // by session id, a task's session that sits at its prompt with nobody told: since when, and what it said last
  stopped?: Record<string, { stoppedAt: number; lastWords: string | null }>
}

declare module 'claude-code' {
  interface PluginState {
    board: {
      snapshot: Snapshot | null
      ticks: Record<string, true>
      isOlderShown: boolean
      expanded: Record<string, true>
      // by step key, what the Pane says under a step whose start was pressed: that it starts, or why it did not
      startNotes: Record<string, string>
    }
  }
}
