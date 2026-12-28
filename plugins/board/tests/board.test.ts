import type { CommandSpec, On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

import pending from './fixtures/ask-pending'
import briefTestCases from './fixtures/brief-tests'
import status from './fixtures/capacity-status'
import forMeCases from './fixtures/for-me'
import lastClose from './fixtures/last-close'
import closedCases from './fixtures/closed'
import handoverWindows from './fixtures/handover-windows'
import launchedBy from './fixtures/launched-by'
import launchedRuns from './fixtures/launched-runs'
import priorityMarkCases from './fixtures/priority-marks'
import limitRecords from './fixtures/limit-records'
import ownerCases from './fixtures/owner'
import refusedRecords from './fixtures/refused-records'
import requestUrls from './fixtures/request-urls'
import restartHoldFile from './fixtures/restart-hold'
import restartReasonsFile from './fixtures/restart-reasons'
import restoreFile from './fixtures/restore'
import runningFile from './fixtures/running'
import testLineCases from './fixtures/test-lines'
import watchLineCases from './fixtures/watch-lines'
import {
  CHECK_AUTO_PROMPT,
  CHECK_PROMPT,
  aboutLine,
  aboutOf,
  everyReplyOf,
  answersOf,
  buildSnapshot,
  carryOf,
  closedOf,
  capacityLines,
  capacityParts,
  checksOf,
  exportOf,
  factsOf,
  forTestOf,
  filedOf,
  filesOf,
  formeLines,
  handedOf,
  idOf,
  isCarryDue,
  isShown,
  isStoryFile,
  isYours,
  keptOf,
  limitOf,
  refusedOf,
  mergeTicks,
  openSteps,
  parkedOf,
  parseStory,
  parseTests,
  pendingOf,
  whoOf,
  stepPartsOf,
  messageOf,
  headOf,
  pruneTicks,
  questionNote,
  repliesOf,
  threadOf,
  restartHoldOf,
  restartReasonsOf,
  freeWatchesOf,
  restoreLine,
  restoreOf,
  rolesOf,
  sessionLines,
  startAt,
  startOf,
  stepsOf,
  storyLines,
  testLines,
  tickTimesOf,
  ticksOf,
  tiesOf,
  dropsOf,
  sentOf,
  untickedOf,
  reportTicksOf,
  todoWalkOf,
  unaboutNote,
  usageLines,
  waitingOf,
  watchLines,
  watchesOf,
  windowsOf,
  workspacesOf,
  orderOf,
  stillSet,
} from '../hooks/model'
import type { Agent, Checks, Digest, DigestStep, Look, Stats, Story, Waiting } from '../hooks/model'
import type { CapacityStatus, Restore, RestoreRun } from '../types'

const HOUR = 3_600_000
const DAY = 24 * HOUR
const MIN = 60_000
// Local time, as the closes type their stamps.
const NOW = new Date(2026, 9, 16, 14, 0).getTime()
const stamp = (msAgo: number): string => {
  const d = new Date(NOW - msAgo)
  const p = (n: number): string => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const close = (name: string, msAgo: number, next: string, body = ''): string =>
  `## ${name} · ${stamp(msAgo)}\nSession: ${name}-id · Repo: /w/app\nNext: ${next}\n\nDONE\n- a slice\n\n${body}\nOPEN\n- Nothing blocked.\n\n`

const CHAIN = `# chain — closes\n\n${close('c-s1', 3 * HOUR, 'started c-s2', 'FOR ME\n1. Merge the branch when you choose.\n2. Tap through the new screen on the device,\n   then say which of the two layouts stays.\n   - the first layout is the old one\n\nMR: https://gitlab.com/g/p/-/merge_requests/93.\n')}${close('c-s2', HOUR, 'started c-s3', 'FOR ME\n1. Merge the branch when you choose.\n2. Run the migration.\n')}`

const stories = (): Story[] => {
  const parse = (name: string, text: string, ago: number): Story | undefined => parseStory(name, text, NOW - ago)
  return [
    parse('chain', CHAIN, 20 * MIN),
    parse('stuck', close('k-s1', HOUR, 'started k-s2', 'FOR ME\n- Say go.\n'), HOUR),
    parse('fresh', close('f-s1', 2 * MIN, 'started f-s2'), 2 * MIN),
    parse('idle', close('i-s1', HOUR, 'started i-s2'), HOUR),
    parse('needy', close('n-s1', 30 * MIN, 'started n-s2'), 30 * MIN),
    parse('pend', close('p-s1', 5 * HOUR, 'pending p-s2 (saved prompt)', 'FOR ME\n1. Launch: claude -r p-s2\n'), 5 * HOUR),
    parse('fin', close('x-s1', 6 * HOUR, 'none', 'FOR ME\n- Push main.\n'), 6 * HOUR),
    parse('gone', close('e-s1', 2 * HOUR, 'started e-s2'), 2 * HOUR),
    parse(
      'reported',
      `${close('r-s1', 9 * HOUR, 'none', 'FOR ME\n1. An old step.\n')}## Final report · ${stamp(8 * HOUR)}\nDONE\n- all of it\n\n**FOR ME**\n- Push main.\n\n**OPEN**\n- nothing\n`,
      8 * HOUR,
    ),
    parse('old-stuck', close('o-s1', 30 * DAY, 'started o-s2'), 30 * DAY),
    parseStory('draft', 'a prompt draft with FOR ME in it, no close section\n', NOW),
  ].filter((s): s is Story => s !== undefined)
}

const AGENTS: Agent[] = [
  { kind: 'interactive', status: 'idle', name: 'c-s1', sessionId: 's1', startedAt: NOW - 3 * HOUR, cwd: '/w/app' },
  { kind: 'interactive', status: 'busy', name: 'c-s3', sessionId: 's3', startedAt: NOW - 20 * MIN, cwd: '/w/app' },
  { kind: 'interactive', status: 'idle', name: 'i-s2', sessionId: 's4', startedAt: NOW - HOUR, cwd: '/w/app' },
  {
    kind: 'interactive',
    status: 'waiting',
    name: 'n-s2',
    sessionId: 's5',
    startedAt: NOW - 20 * MIN,
    cwd: '/w/a-repository-with-a-long-name',
    waitingFor: 'permission prompt',
  },
  { kind: 'background', state: 'failed', name: 'e-s2', sessionId: 's6', startedAt: NOW - 2 * HOUR },
  { kind: 'background', state: 'done', name: 'not-in-a-story', sessionId: 's7' },
  { kind: 'interactive', status: 'waiting', name: 'brain-55', sessionId: 's8', startedAt: NOW - HOUR, cwd: '/w/brain', waitingFor: 'input needed' },
  { kind: 'interactive', status: 'idle', name: 'loose-idle', sessionId: 's9', startedAt: NOW - HOUR, cwd: '/w/app' },
]

const snap = (agents: Agent[] = AGENTS) =>
  buildSnapshot(stories(), agents, new Map([['s5', { ctx_pct: 61, cost_usd: 141.2 }]]), NOW)
const card = (name: string) => snap().cards.find(c => c.story === name)

test('a story counts its closes, its Next, its steps and its MR links, and skips what is not a close', () => {
  const story = parseStory('chain', CHAIN, NOW)
  expect(story?.sections.map(s => [s.name, s.next.kind, s.next.names])).toEqual([
    ['c-s1', 'started', ['c-s2']],
    ['c-s2', 'started', ['c-s3']],
  ])
  expect(story?.sections[0]?.forMe).toEqual([
    'Merge the branch when you choose.',
    'Tap through the new screen on the device, then say which of the two layouts stays. - the first layout is the old one',
  ])
  expect(story?.sections[0]?.links).toEqual(['https://gitlab.com/g/p/-/merge_requests/93'])
  expect(parseStory('x', '## x · 2026-10-16 10:00\nNext: spawned a, b (both)\n', 0)?.sections[0]?.next).toMatchObject({
    kind: 'started',
    names: ['a', 'b'],
  })
  expect(parseStory('x', '## x · 2026-10-16 10:00\nNext: none (the merge waits)\nFOR ME — none.\n', 0)?.sections[0]).toMatchObject({
    next: { kind: 'none' },
    forMe: [],
  })
  expect(parseStory('x', '# a plan\n\n## Scope\nFOR ME\n1. x\n\n## review · 2026-10-16 10:00 — findings\n', 0)).toBeUndefined()
  expect(parseStory('x', '## Final report · 2026-10-16 10:00\nDONE\n- x\n', 0)?.sections[0]?.isFinal).toBe(true)
})

test('a story file is <slug>.md; a dotted name beside it is none, a text written for the user among them', () => {
  expect(['chain.md', 'chain.tests.md', 'chain.reply.md', 'chain.md.bak', '.chain.md', 'chain.txt'].filter(isStoryFile)).toEqual(['chain.md'])
})

test('the steps of a story merge the closes and fold a repeat, and the final report replaces them', () => {
  const chain = parseStory('chain', CHAIN, NOW)
  const steps = stepsOf(chain as Story)
  expect(steps.map(s => [s.from, s.text.slice(0, 20)])).toEqual([
    ['c-s2', 'Merge the branch whe'],
    ['c-s2', 'Run the migration.'],
    ['c-s1', 'Tap through the new '],
  ])
  // each carries the time of the section it stands under, a repeat its newest
  expect(steps.map(s => s.at)).toEqual([NOW - HOUR, NOW - HOUR, NOW - 3 * HOUR])
  expect(stepsOf(stories().find(s => s.name === 'reported') as Story).map(s => [s.text, s.at])).toEqual([['Push main.', NOW - 8 * HOUR]])
})

test('the newest final report cuts the steps: its list and every section after it, no older close', () => {
  const report = (msAgo: number, steps: string) => `## Final report · ${stamp(msAgo)}\nDONE\n- all of it\n\n**FOR ME**\n${steps}\n**OPEN**\n- nothing\n\n`
  const watch = (name: string, msAgo: number) => `## ${name} · ${stamp(msAgo)}\nWatch: pipeline green\nNext: none\n\n`
  const text = [
    close('r-s1', 12 * HOUR, 'started r-s2', 'FOR ME\n1. The oldest step.\n'),
    report(10 * HOUR, '- An old report step.\n'),
    close('r-s2', 9 * HOUR, 'none', 'FOR ME\n1. An old step.\n2. Push main.\n'),
    report(8 * HOUR, '- Push main.\n- Tell the team.\n'),
    close('r-fix-1', 2 * HOUR, 'watching lib!9', 'FOR ME\n1. Merge the fix.\n2. Tell the team.\n'),
    watch('lib!9', HOUR),
  ].join('')
  const story = parseStory('cut', text, NOW) as Story
  expect(stepsOf(story).map(s => [s.from, s.text, s.at])).toEqual([
    ['r-fix-1', 'Merge the fix.', NOW - 2 * HOUR],
    ['r-fix-1', 'Tell the team.', NOW - 2 * HOUR],
    ['Final report', 'Push main.', NOW - 8 * HOUR],
  ])
  const exported = (s: Story) => exportOf([s], buildSnapshot([s], [], new Map(), NOW)).stories[0]
  expect(exported(story)?.forMeFrom).toBe('r-fix-1')
  // a report with no list and a watch after it: no step, and no older close named as the list's
  const bare = parseStory('bare', `${close('b-s1', 9 * HOUR, 'none', 'FOR ME\n1. An old step.\n')}${report(8 * HOUR, '- None.\n')}${watch('lib!3', HOUR)}`, NOW) as Story
  expect([stepsOf(bare), exported(bare)?.forMeFrom]).toEqual([[], null])
  // with no final report, every close as before
  expect(stepsOf(parseStory('plain', close('p-s1', 2 * HOUR, 'started p-s2', 'FOR ME\n1. One.\n') + close('p-s2', HOUR, 'none', 'FOR ME\n1. Two.\n'), NOW) as Story).map(s => s.text)).toEqual(['Two.', 'One.'])
})

// A story whose final report a watch's section follows: the old rule listed its closes' steps, the cut
// lists the report's.
const REPORTED = (name: string, steps: string) =>
  `${close(`${name}-s1`, 5 * HOUR, 'none', `FOR ME\n${steps}`)}## Final report · ${stamp(4 * HOUR)}\nDONE\n- all of it\n\n**FOR ME**\n- Tell the team.\n\n**OPEN**\n- nothing\n\n## lib!5 · ${stamp(HOUR)}\nWatch: pipeline green\nNext: none\n`

test('the carry ticks what the cut newly shows on a story that showed nothing open, once per file', () => {
  const of = (name: string, steps: string) => parseStory(name, REPORTED(name, steps), NOW) as Story
  const all = [of('cleared', '1. Merge it.\n'), of('busy', '1. Merge it.\n2. Say yes.\n'), of('bare', 'None.\n'), ...stories()]
  const ticks = { 'cleared|cleared-s1|merge it.': true, 'busy|busy-s1|merge it.': true } as const
  // cleared had its one step ticked; busy has one open; bare showed none; chain and reported have no newly shown step
  expect(carryOf(all, ticks)).toEqual(['cleared|Final report|tell the team.', 'bare|Final report|tell the team.'])
  expect(carryOf(all, { ...ticks, 'cleared|Final report|tell the team.': true })).toEqual(['bare|Final report|tell the team.'])
  // due: a file this version reads that has no `carry`
  for (const [text, isDue] of [
    [undefined, false],
    ['{"version": 1, "ticks": {}}', true],
    ['{"version": 1, "ticks": {}, "carry": {"at": 1, "keys": []}}', false],
    ['{"version": 1, "ticks": {}, "carry": null}', false],
    ['{"version": 2, "ticks": {}}', false],
    ['{', false],
  ] as const) {
    expect([text, isCarryDue(text)]).toEqual([text, isDue])
  }
})

test('each card names the state a person acts on: needs you, stalled, running, done', () => {
  const states = Object.fromEntries(snap().cards.map(c => [c.story, c.state]))
  expect(states).toEqual({
    needy: 'needs-you',
    pend: 'needs-you',
    stuck: 'stalled',
    idle: 'stalled',
    gone: 'stalled',
    'old-stuck': 'stalled',
    chain: 'running',
    fresh: 'running',
    fin: 'done',
    reported: 'done',
  })
  expect(card('needy')?.why).toBe('n-s2 waits (permission prompt)')
  expect(card('pend')?.why).toBe('launch pending: p-s2')
  expect(card('stuck')?.why).toBe('k-s2: no session, no close')
  expect(card('idle')?.why).toBe('i-s2 sits idle, no close')
  expect(card('gone')?.why).toBe('e-s2 failed, no close')
  expect(card('chain')?.why).toBe('c-s3 working')
  expect(card('fresh')?.why).toBe('f-s2 starting')
  expect(card('fin')?.why).toBe('last close says Next: none')
  expect(card('reported')?.why).toBe('final report')
  expect(card('draft')).toBeUndefined()
})

test('cards sort by what needs a person first, and a session outside every story stays loose', () => {
  const s = snap()
  expect(s.cards.map(c => c.state)).toEqual([
    'needs-you',
    'needs-you',
    'stalled',
    'stalled',
    'stalled',
    'stalled',
    'running',
    'running',
    'done',
    'done',
  ])
  expect(s.loose.map(c => c.name)).toEqual(['brain-55', 'loose-idle'])
  expect(card('needy')?.chips[0]).toMatchObject({ name: 'n-s2', state: 'needs-you', detail: 'permission prompt', ctx: 61, cost: 141.2 })
  expect(card('gone')?.chips[0]).toMatchObject({ name: 'e-s2', state: 'ended', detail: 'failed' })
  expect(card('chain')?.links).toEqual(['https://gitlab.com/g/p/-/merge_requests/93'])
})

test('a background session reads its status while its process runs, else its state', () => {
  const bg = (state: string, status?: string, waitingFor?: string): Agent => ({ kind: 'background', state, status, waitingFor, name: 'k-s2', sessionId: 'k' })
  const stuck = (a: Agent) => snap([a]).cards.find(c => c.story === 'stuck')
  expect(stuck(bg('working'))?.state).toBe('running')
  expect(stuck(bg('working', 'busy'))?.state).toBe('running')
  expect(stuck(bg('blocked', 'waiting', 'permission prompt'))?.why).toBe('k-s2 waits (permission prompt)')
  expect(stuck(bg('done', 'idle'))?.why).toBe('k-s2 sits idle, no close')
  expect(stuck(bg('stopped'))?.why).toBe('k-s2 stopped, no close')
})

test('a story whose promised session is working is running, not stalled, even long after its close', () => {
  const agents: Agent[] = [{ kind: 'interactive', status: 'busy', name: 'k-s2', sessionId: 'k' }]
  expect(snap(agents).cards.find(c => c.story === 'stuck')?.state).toBe('running')
  expect(buildSnapshot(stories(), undefined, new Map(), NOW).isAgentsKnown).toBe(false)
  expect(buildSnapshot(undefined, AGENTS, new Map(), NOW).isStoriesKnown).toBe(false)
})

test('quiet stories fold away, a done story with an open step stays, ticks prune with their story', () => {
  const s = snap()
  const shownNames = (ticks: Record<string, true>) => s.cards.filter(c => isShown(c, ticks, NOW)).map(c => c.story)
  expect(shownNames({})).not.toContain('old-stuck')
  expect(shownNames({})).toContain('fin')
  const old = { ...(card('fin') as NonNullable<ReturnType<typeof card>>), touchedMs: NOW - 5 * DAY }
  expect(isShown(old, {}, NOW)).toBe(true)
  const key = old.steps[0]?.key ?? ''
  expect(isShown(old, { [key]: true }, NOW)).toBe(false)
  expect(openSteps(old, { [key]: true })).toEqual([])
  expect(pruneTicks({ [key]: true, 'gone-story|x|y': true }, stories().map(s => s.name))).toEqual({ [key]: true })
  // A file that is there but parsed to nothing (caught half-written) keeps its ticks.
  expect(pruneTicks({ 'half|x|y': true }, ['half'])).toEqual({ 'half|x|y': true })
})

test('a close is read to its own end: other headings, one-line blocks, names with a note, real steps', () => {
  const text = [
    '## a-s1 (re-pointed to main) · 2026-10-16 10:00',
    'Next: started a-s2 (opus/xhigh), a-review (fable/xhigh)',
    'FOR ME',
    '1. Nothing now. At S3: your word on the merge.',
    '2. Nothing.',
    `3. ${'x'.repeat(80)} first`,
    `4. ${'x'.repeat(80)} second`,
    'OPEN: nothing blocked',
    '- not a step',
    '## a-s1 · 2026-10-16 10:00 (addendum)',
    'Next: none',
    'FOR ME',
    '- not a step either',
  ].join('\n')
  const [sec, ...rest] = parseStory('a', text, 0)?.sections ?? []
  expect(rest).toEqual([])
  expect(sec?.name).toBe('a-s1')
  expect(sec?.next).toMatchObject({ kind: 'started', names: ['a-s2', 'a-review'] })
  expect(sec?.forMe).toEqual(['Nothing now. At S3: your word on the merge.', `${'x'.repeat(80)} first`, `${'x'.repeat(80)} second`])
  expect(stepsOf(parseStory('a', text, 0) as Story)).toHaveLength(3)
})

test('a session named in two stories belongs to the one whose newest section names it', () => {
  const older = parseStory('older', close('shared-s1', 5 * HOUR, 'none'), NOW - 5 * HOUR)
  const newer = parseStory('newer', close('n-s1', HOUR, 'started shared-s1'), NOW - HOUR)
  const agents: Agent[] = [{ kind: 'interactive', status: 'busy', name: 'shared-s1', sessionId: 'x' }]
  const s = buildSnapshot([older, newer].filter((x): x is Story => x !== undefined), agents, new Map(), NOW)
  expect(s.cards.find(c => c.story === 'newer')?.chips.map(c => c.name)).toEqual(['shared-s1'])
  expect(s.cards.find(c => c.story === 'older')?.chips).toEqual([])
})

test("a session's story is the one handoff's net finds for it (fixtures/owner.ts)", () => {
  for (const { case: what, stories: files, name, story } of ownerCases) {
    const read = Object.entries<string | undefined>(files).map(([slug, text]) => parseStory(slug, text ?? '', 0, true)).filter((x): x is Story => x !== undefined)
    const s = buildSnapshot(read, [{ kind: 'interactive', status: 'idle', name, sessionId: 'x' }], new Map(), NOW)
    expect([what, s.cards.find(c => c.chips.length > 0)?.story ?? null]).toEqual([what, story])
  }
})

test('the session that needs a person leads, with what it waits for, and no line passes the width', () => {
  const chips = [...snap().cards.flatMap(c => c.chips), ...snap().loose]
  const lines = sessionLines(chips, 's3', NOW, 100)
  expect(lines[0]).toContain('6 live: 2 need you, 1 working, 3 idle')
  expect(lines[2]).toMatch(/^! (n-s2|brain-55) /)
  expect(lines.join('\n')).toMatch(/\n\* c-s3 +working +20m +app$/m)
  expect(lines.join('\n')).not.toContain('e-s2')
  for (const width of [60, 74, 100]) {
    for (const line of sessionLines(chips, 's3', NOW, width).slice(1)) expect(line.length).toBeLessThanOrEqual(width)
  }
})

test('each usage window says how long until its reset, and the Fable week is named as unseen', () => {
  const lines = usageLines(
    [
      { kind: 'five_hour', percentUsed: 51, resetsAt: new Date(NOW + 2 * HOUR + 14 * MIN).toISOString() },
      { kind: 'seven_day', percentUsed: 44.5, resetsAt: new Date(NOW + 3 * DAY + 4 * HOUR).toISOString() },
      { kind: 'spend_limit', percentUsed: 7 },
    ],
    NOW,
  )
  expect(lines[1]).toBe('  5-hour    51%  resets in 2h 14m')
  expect(lines[2]).toBe('  week    44.5%  resets in 3d 4h')
  expect(lines[3]).toBe('  spend_limit    7%')
  expect(lines[4]).toContain('Fable week: not visible to a mod')
  expect(usageLines([{ kind: 'five_hour', percentUsed: 80, resetsAt: new Date(NOW - 90 * MIN).toISOString() }], NOW)[1]).toBe(
    '  5-hour    80%  window reset 1h 30m ago, no reading since',
  )
  expect(usageLines(undefined, NOW)[1]).toContain('no reading yet')
})

test('the story table counts the states, names why a card needs a person, and folds the quiet ones', () => {
  const lines = storyLines(snap().cards, {}, NOW, false)
  expect(lines[0]).toBe('STORIES  2 need you, 4 stalled, 2 running, 2 done')
  expect(lines.join('\n')).toMatch(/\n {2}needy +NEEDS YOU +1 +0 +30m\n +n-s2 waits \(permission prompt\)\n/)
  expect(lines.join('\n')).not.toContain('old-stuck')
  expect(lines[lines.length - 1]).toBe('  1 more (1 not done), quiet: /where all')
  expect(storyLines(snap().cards, {}, NOW, true).join('\n')).toContain('old-stuck')
})

test('/forme wraps the open steps of each story touched in the last three days, or of the one named', () => {
  const cards = snap().cards
  const key = card('chain')?.steps[0]?.key ?? ''
  const lines = formeLines(cards, { [key]: true }, NOW, 60, '')
  expect(lines).toContain('chain  running, touched 20m ago, 1 ticked')
  expect(lines).toContain('  1. Run the migration.')
  expect(lines.join('\n')).not.toContain('Merge the branch')
  expect(lines).toContain('  1. Push main.')
  expect(lines.join('\n')).not.toContain('An old step')
  for (const line of lines.slice(1)) expect(line.length).toBeLessThanOrEqual(60)
  expect(formeLines(cards, {}, NOW, 60, 'old-stuck').join('\n')).toContain('No steps: old-stuck')
  expect(formeLines(cards, {}, NOW, 60, 'nope')).toContain('  no story "nope" with a close section')
})

const QUEUE = `# chain test queue

- Login screen · !93 · iPhone 15 · ready to test · 14:30
Settings toggle · !94 · Pixel 8 · building · 15:10
Vehicles list
`

test('a test queue reads one item per line, skips headings and blanks, and leaves a missing field empty', () => {
  expect(parseTests(QUEUE)).toEqual([
    { item: 'Login screen', mr: '!93', device: 'iPhone 15', state: 'ready to test', eta: '14:30', notes: '', gate: '', stage: 'ready', since: null, afterMerge: false },
    { item: 'Settings toggle', mr: '!94', device: 'Pixel 8', state: 'building', eta: '15:10', notes: '', gate: '', stage: 'building', since: null, afterMerge: false },
    { item: 'Vehicles list', mr: '', device: '', state: '', eta: '', notes: '', gate: '', stage: null, since: null, afterMerge: false },
  ])
  expect(parseTests('a · b · c · d · e · f · g')[0]).toMatchObject({ eta: 'e', notes: 'f · g', gate: '' })
  expect(parseTests('\n# only a heading\n')).toEqual([])
})

test('the gate of a test-queue line is its first whole field that starts "Gate:"', () => {
  const gate = (line: string) => parseTests(line)[0]
  expect(gate('a · !1 · sim · ready to test · 14:30 · on build 412 · Gate: device test (iOS) · Gate: later')).toMatchObject({
    eta: '14:30',
    notes: 'on build 412 · Gate: device test (iOS) · Gate: later',
    gate: 'device test (iOS)',
  })
  expect(gate('a · !1 · Gate: your look')).toMatchObject({ mr: '!1', device: '', state: '', eta: '', notes: 'Gate: your look', gate: 'your look' })
  expect(gate('a · !1 · gate: merges on green · building · 15:00 · a note')).toMatchObject({
    device: 'building',
    state: '15:00',
    eta: 'a note',
    notes: 'gate: merges on green',
    gate: 'merges on green',
  })
  expect(gate('a · held at the gate: his word · the Gate: is review')).toMatchObject({ mr: 'held at the gate: his word', gate: '' })
  expect(gate('Gate: not an item name')).toMatchObject({ item: 'Gate: not an item name', gate: '' })
})

test('test-queue lines are read, and whether each waits on the user is told, as handoff does', () => {
  // a Since note's time as its local words, as the cases give it
  const pad = (n: number): string => String(n).padStart(2, '0')
  const local = (ms: number): string => {
    const d = new Date(ms)
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
  }
  for (const c of testLineCases)
    expect([c.case, parseTests(c.text).map(l => ({ ...l, yours: isYours(l), since: l.since === null ? null : local(l.since) }))]).toEqual([c.case, c.lines])
})

test('every test queue is exported, each line with whether it waits on you and the task its item names', () => {
  const guest = parseStory('guest-4242', `> workspace guest-4242-s1 · ${stamp(2 * HOUR)} · studio\n${close('guest-4242-s1', HOUR, 'none')}`, NOW)
  const all = [...stories(), guest, parseStory('guest', close('guest-s1', HOUR, 'none'), NOW)].filter((s): s is Story => s !== undefined)
  const queues = [
    { name: 'chain', tests: parseTests(QUEUE) },
    { name: 'epic', tests: parseTests('guest-4242-s1 · !5 · Galaxy · ready to test ·  · Gate: your device test\nchain-s9 fix · !6 · sim · building\nsc-1 live map · !7 ·  · ready to test\n') },
    { name: 'studio', tests: parseTests('A look · !9 · browser · ready to test ·  · Gate: merges on green\n') },
    { name: 'loose', tests: parseTests('Nothing named · !1 · sim · testing\n') },
  ]
  for (const s of all) if (s.name === 'chain') s.tests = queues[0]?.tests
  const out = exportOf(all, buildSnapshot(all, [], new Map(), NOW), { workspaces: ['default', 'studio'], queues })
  const brief = (lines: readonly { item: string; yours: boolean; story: string | null }[] | undefined) => lines?.map(l => [l.item, l.yours, l.story])
  // a story's own queue, as before, its lines told too
  expect(brief(out.stories.find(s => s.story === 'chain')?.tests)).toEqual([
    ['Login screen', true, null],
    ['Settings toggle', false, null],
    ['Vehicles list', false, null],
  ])
  expect(out.testQueues.map(q => [q.name, q.story, q.workspace, brief(q.tests)])).toEqual([
    ['chain', 'chain', 'default', brief(out.stories.find(s => s.story === 'chain')?.tests)],
    // no story of its name: the longest story an item names by its first word, and the workspace most
    // of those are in, the first of them at a tie
    ['epic', null, 'studio', [['guest-4242-s1', true, 'guest-4242'], ['chain-s9 fix', false, 'chain'], ['sc-1 live map', true, null]]],
    // its name is a workspace; and none named, the default
    ['studio', null, 'studio', [['A look', false, null]]],
    ['loose', null, 'default', [['Nothing named', true, null]]],
  ])
  expect(Object.keys(out.testQueues[1]?.tests[0] ?? {}).sort()).toEqual(
    ['afterMerge', 'askedBy', 'device', 'eta', 'gate', 'item', 'mr', 'notes', 'readyAt', 'request', 'rig', 'since', 'stage', 'state', 'story', 'yours'],
  )
})

test('/where shows a gate column only when a line has one, and never passes 100 columns', () => {
  const old = parseTests(QUEUE)
  expect(testLines(old, '      ')).toEqual([
    '      Login screen     !93  iPhone 15  ready to test  14:30',
    '      Settings toggle  !94  Pixel 8    building       15:10',
    '      Vehicles list',
  ])
  const gated = parseTests(`${QUEUE}Charging history · !95 · Pixel 8 · ready to test ·  · Gate: device test on the release build\n`)
  expect(testLines(gated, '      ')).toEqual([
    '      Login screen      !93  iPhone 15  ready to test  14:30',
    '      Settings toggle   !94  Pixel 8    building       15:10',
    '      Vehicles list',
    '      Charging history  !95  Pixel 8    ready to test         device test o…',
  ])
  const wide = 'w'.repeat(60)
  const full = testLines(parseTests(`${wide} · ${wide} · ${wide} · ${wide} · ${wide} · Gate: ${wide}\nshort · !1`), '      ')
  expect(full.map(line => line.length)).toEqual([100, 22])
  expect(full[0]).toMatch(/^ {6}w{11}… {2}w{17}… {2}w{13}… {2}w{13}… {2}w{11}… {2}w{13}…$/)
  const plain = testLines(parseTests(`${wide} · ${wide} · ${wide} · ${wide} · ${wide} · ${wide}`), '      ')
  expect(plain[0]).toMatch(/^ {6}w{27}… {2}w{17}… {2}w{13}… {2}w{13}… {2}w{11}…$/)
  expect(plain[0]?.length).toBe(100)
})

test('a queued launch waits for a slot, not for you: running until its session comes up, then stalls like a started one', () => {
  const queued = parseStory('q', close('q-s1', 3 * HOUR, 'queued q-s2'), NOW - 3 * HOUR)
  expect(queued?.sections[0]?.next).toEqual({ kind: 'queued', names: ['q-s2'], text: 'queued q-s2' })
  const of = (agents: Agent[]) => buildSnapshot(queued === undefined ? [] : [queued], agents, new Map(), NOW).cards[0]
  expect([of([])?.state, of([])?.why]).toEqual(['running', 'queued: q-s2, launches when a slot frees'])
  const up = (status: string): Agent[] => [{ kind: 'interactive', status, name: 'q-s2', sessionId: 'q2', startedAt: NOW - MIN }]
  expect(of(up('busy'))?.state).toBe('running')
  expect([of(up('idle'))?.state, of(up('idle'))?.why]).toEqual(['stalled', 'q-s2 sits idle, no close'])
})

// handoff's capacity.py test writes the same shape: one fixture for the writer and this reader.
const at = (s: number): string => {
  const d = new Date(s * 1000)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}
const STATUS = status as CapacityStatus

test('the capacity block reads the shared status.json fixture: slots, queue, each resource, stalled, how old', () => {
  expect(capacityParts(STATUS, STATUS.at * 1000)).toEqual([
    'slots 2/3',
    'cap test 1/1',
    `queued 1 (next ~${at(1786703100)})`,
    `emulator: you, test hold until ${at(1786701800)}`,
    `simulator: demo-s2 since ${at(1786700000)} (take)`,
    'backend free',
  ])
  // the next start is the soonest, not the first in line's: one that waits for a tmux server, or whose start lies
  // before the file was written, is left out
  const row = STATUS.queue[0] as CapacityStatus['queue'][number]
  const etas = [{ eta: 1786703100 }, { eta: 1786702000 }, { eta: 1786700500, waits: 'server' }, { eta: 1786699000 }, { eta: null }]
  const queued = (s: CapacityStatus) => capacityParts(s, STATUS.at * 1000).find(p => p.startsWith('queued'))
  expect(queued({ ...STATUS, queue: etas.map((q, n) => ({ ...row, id: n, ...q })) })).toBe(
    `queued 5 (next ~${at(1786702000)})`,
  )
  expect(queued({ ...STATUS, queue: [{ ...row, eta: 1786699000 }] })).toBe('queued 1')
  const later = {
    ...STATUS,
    agents: 'unknown' as const,
    queue: [],
    chains: [{ story: 'demo', sessions: [{ name: 'demo-s2', stalled: true }] }],
  }
  expect(capacityParts(later, STATUS.at * 1000 + 6 * MIN)).toEqual([
    'slots ?/3',
    `emulator: you, test hold until ${at(1786701800)}`,
    `simulator: demo-s2 since ${at(1786700000)} (take)`,
    'backend free',
    'stalled: demo-s2',
    `as of ${at(STATUS.at)}`,
  ])
  expect(capacityParts({ ...STATUS, version: 2 }, NOW)).toEqual(['status.json version 2, this board reads 3'])
  const lines = capacityLines(capacityParts(STATUS, STATUS.at * 1000), 60)
  expect(lines[0]?.startsWith('CAPACITY  slots 2/3 · cap test 1/1 · queued 1')).toBe(true)
  expect(lines.slice(1).every(l => l.startsWith(' '.repeat(10)) && !l.startsWith(' '.repeat(11)))).toBe(true)
  for (const line of lines) expect(line.length).toBeLessThanOrEqual(60)
})

test("a kind's cap shows after the slots only while it is reached, over it too; unknown, under or absent shows none", () => {
  const test = { kind: 'test', cap: 2, chains: ['a', 'b'] }
  const caps = (rows: CapacityStatus['caps']) => capacityParts({ ...STATUS, queue: [], caps: rows }, STATUS.at * 1000).slice(0, 3)
  expect(caps([{ ...test, used: 2 }, { kind: 'ui', cap: 1, used: 1, chains: ['c'] }])).toEqual([
    'slots 2/3',
    'cap test 2/2',
    'cap ui 1/1',
  ])
  expect(caps([{ ...test, used: 3 }])[1]).toBe('cap test 3/2')
  expect(caps([{ ...test, used: 1 }])[1]).toBe(`emulator: you, test hold until ${at(1786701800)}`)
  expect(caps([{ ...test, used: null }])[1]).toBe(`emulator: you, test hold until ${at(1786701800)}`)
  const unknown = { ...STATUS, agents: 'unknown' as const, queue: [], caps: [{ ...test, used: 2 }] }
  expect(capacityParts(unknown, STATUS.at * 1000)[1]).toBe(`emulator: you, test hold until ${at(1786701800)}`)
  expect(caps({ test: 2 } as unknown as CapacityStatus['caps'])[1]).toBe(`emulator: you, test hold until ${at(1786701800)}`)
  const wrapped = capacityLines(caps([{ ...test, used: 2 }, { kind: 'ui', cap: 1, used: 1, chains: ['c'] }]), 40)
  expect(wrapped).toEqual(['CAPACITY  slots 2/3 · cap test 2/2', '          cap ui 1/1'])
  const { caps: _, ...old } = STATUS
  expect(capacityParts({ ...old, queue: [] }, STATUS.at * 1000)[1]).toBe(`emulator: you, test hold until ${at(1786701800)}`)
})

const MR = 'https://gitlab.com/g/p/-/merge_requests'
const green = (name: string, msAgo: number): string =>
  `## ${name} · ${stamp(msAgo)}\nWatch: pipeline green · sha abc1234 · 41 min · ${MR}/7\nNext: none\nDONE - pipeline green\nFOR ME - nothing new\nOPEN - nothing\nLEFT - nothing left\n\n`

test('a registered watch is no session: the card runs while its name has no section, and is done after', () => {
  const text = close('w-s1', 3 * HOUR, `watching app!7 (${MR}/7)`)
  const story = parseStory('w', text, NOW - 3 * HOUR)
  expect(story?.sections[0]?.next).toMatchObject({ kind: 'watching', names: ['app!7'] })
  expect(story?.sections[0]?.links).toEqual([`${MR}/7`])
  const of = (t: string, agents: Agent[] = []) => {
    const parsed = parseStory('w', t, NOW - HOUR)
    return buildSnapshot(parsed === undefined ? [] : [parsed], agents, new Map(), NOW).cards[0]
  }
  expect([of(text)?.state, of(text)?.why]).toEqual(['running', 'watching app!7'])
  const idle: Agent[] = [{ kind: 'interactive', status: 'idle', name: 'w-s1', sessionId: 'w1', startedAt: NOW - 4 * HOUR }]
  expect(of(text, idle)?.state).toBe('running')
  const done = of(text + green('app!7', 2 * HOUR))
  expect([done?.state, done?.why, done?.closes]).toEqual(['done', 'last close says Next: none', 2])
  // a red: the watch's section starts the fix slice, whose close registers the next arm
  const red = `${text}## app!7 · ${stamp(2 * HOUR)}\nWatch: pipeline red\nNext: started w-fix-1\n\n`
  expect(of(red)?.why).toBe('w-fix-1: no session, no close')
  expect(of(red + close('w-fix-1', HOUR, `watching app!7#2 (${MR}/7)`))?.why).toBe('watching app!7#2')
})

test('a watch added again takes over what its end left: no step of that end, no launch pending, the new arm watched', () => {
  const red = `## cut · ${stamp(3 * HOUR)}\nWatch: check red: not yet · sha abc1234 · 0 min\nNext: pending st-rerun\nPrompt: /p/st-rerun.md — launch: cd /w/app && claude -n st-rerun "$(cat /p/st-rerun.md)"\nDONE - nothing new\nFOR ME - 1. check red: not yet: cut; start st-rerun yourself: \`claude -n st-rerun\`\nOPEN - check red: not yet\nLEFT - nothing left\n\n`
  const rearm = `## cut (re-armed as cut#2) · ${stamp(2 * HOUR)}\nWatch: re-armed as cut#2 · sha abc1234\nNext: watching cut#2\nDONE - cut#2 watches again\nFOR ME - nothing new\nOPEN - nothing\nLEFT - nothing left\n\n`
  const of = (text: string) => {
    const all = [parseStory('re', text, NOW - HOUR) as Story]
    const out = exportOf(all, buildSnapshot(all, [], new Map(), NOW))
    const s = out.stories[0]
    return [s?.state, s?.why, s?.steps.map(x => x.from), s?.forMeFrom, out.needsYou.map(n => n.name)]
  }
  expect(of(red)).toEqual(['needs-you', 'launch pending: st-rerun', ['cut'], 'cut', ['st-rerun']])
  expect(of(red + rearm)).toEqual(['running', 'watching cut#2', [], null, []])
  // the new arm's own end is its own: a red of it is yours again
  const again = `## cut#2 · ${stamp(HOUR)}\nWatch: check red: gone · sha abc1234 · 60 min\nNext: pending st-rerun\nFOR ME - 1. check red: gone: cut#2\n\n`
  expect(of(red + rearm + again)).toEqual(['needs-you', 'launch pending: st-rerun', ['cut#2'], 'cut#2', ['st-rerun']])
})

test('a session closed in another story since it was promised, or launched, owes the story that names it no close', () => {
  const of = (texts: Record<string, string>) => {
    const all = Object.entries(texts).map(([name, text]) => parseStory(name, text, NOW - HOUR, true) as Story)
    return Object.fromEntries(buildSnapshot(all, [], new Map(), NOW).cards.map(c => [c.story, [c.state, c.why]]))
  }
  const started = close('a-s1', 3 * HOUR, 'started x-s2')
  const stalled = ['stalled', 'x-s2: no session, no close']
  expect(of({ a: started, b: close('x-s2', 2 * HOUR, 'none') }).a).toEqual(['done', 'closed in b'])
  // a close of its name before the promise is another run's, and so is one before a newer promise
  expect(of({ a: started, b: close('x-s2', 4 * HOUR, 'none') }).a).toEqual(stalled)
  expect(of({ a: started + close('a-s1', HOUR, 'started x-s2'), b: close('x-s2', 2 * HOUR, 'none') }).a).toEqual(stalled)
  // a last close that says none says so
  expect(of({ a: started + close('a-s2', HOUR, 'none'), b: close('x-s2', 2 * HOUR, 'none') }).a).toEqual(['done', 'last close says Next: none'])
  // a story with no close yet whose launch closed elsewhere is done; its reporter owes nothing
  const launched = `> launched u-report · ${stamp(3 * HOUR)}\n> launched u-s1 · ${stamp(3 * HOUR)}\n`
  expect(of({ u: launched, b: close('u-s1', 2 * HOUR, 'none') }).u).toEqual(['done', 'closed in b'])
  expect(of({ u: launched }).u).toEqual(['stalled', 'u-s1: no session, no close'])
})

test('the open watches of status.json keep a story running whose last close is another repo\'s', () => {
  const text = `${close('t-app', 3 * HOUR, `watching app!7 (${MR}/7)`)}${close('t-lib', 3 * HOUR, `watching lib!4 (${MR}/4)`)}${green('app!7', 2 * HOUR)}`
  const parsed = parseStory('two', text, NOW - 2 * HOUR)
  const of = (watches: CapacityStatus['watches']) => buildSnapshot(parsed === undefined ? [] : [parsed], [], new Map(), NOW, watches).cards[0]
  expect(of([])?.state).toBe('done')
  const arm = (name: string, story: string) => ({ ...(STATUS.watches[0] as CapacityStatus['watches'][number]), name, story })
  expect([of([arm('lib!4', 'two')])?.state, of([arm('lib!4', 'two')])?.why]).toEqual(['running', 'watching lib!4'])
  expect(of([arm('lib!4', 'other')])?.state).toBe('done')
  // an arm that has its section (a red one, kept while its fix runs) is the fix session's to carry
  expect(of([arm('app!7', 'two')])?.state).toBe('done')
  expect(watchesOf(STATUS).map(w => w.name)).toEqual(['app!12', 'lib!9', 'lib!10', 'rerun-cut', 'smoke-up'])
  expect(watchesOf({ ...STATUS, version: 2 })).toEqual([])
  const day = new Date(1786867200 * 1000)
  const date = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`
  expect(watchLines(STATUS.watches, 100)).toEqual([
    `WATCHES   app!12 · demo · pending · armed ${at(1786699400)}`,
    `          lib!9 · side · fixing (side-fix-1 started) · armed ${at(1786696400)}`,
    `          lib!10 · next · waiting-base (lib!9) · armed ${at(1786697000)}`,
    // a watch that sleeps until its time says until when; once it asks, it is pending as any other
    `          rerun-cut · rerun · waiting-at (from ${date} ${at(1786867200)}) · armed ${at(1786698000)}`,
    `          smoke-up · smoke · pending · armed ${at(1786525200)}`,
  ])
  const merging = [{ ...arm('app!7', 'two'), phase: 'merge' }]
  expect(watchLines(merging, 100)).toEqual([`WATCHES   app!7 · two · pending (merge) · armed ${at(1786699400)}`])
  expect(watchLines(merging, 30)).toEqual(['WATCHES   app!7 · two · pendi…'])
  expect(watchLines([], 100)).toEqual([])
})

test('a pane parked at a start-up prompt makes its story need you, until the file drops it or the tick stops', () => {
  const pane = { pane: '%7', tab: 'chain', index: '2', story: 'chain', line: 'Accessing workspace:', since: NOW / 1000 - 90 }
  const file = (msAgo: number, panes: unknown[]): string => JSON.stringify({ at: (NOW - msAgo) / 1000, panes })
  const chain = (text: string) =>
    buildSnapshot(stories(), AGENTS, new Map(), NOW, [], parkedOf(text, NOW)).cards.find(c => c.story === 'chain')
  expect([chain(file(5000, [pane]))?.state, chain(file(5000, [pane]))?.why]).toEqual([
    'needs-you',
    'parked at a start-up prompt: Accessing workspace:',
  ])
  expect(chain(file(5000, [{ ...pane, line: 'x'.repeat(80) }]))?.why).toBe(`parked at a start-up prompt: ${'x'.repeat(60)}`)
  expect(chain(file(5000, []))?.why).toBe('c-s3 working')
  expect(chain(file(5000, [{ ...pane, story: '' }, { ...pane, story: 'another' }]))?.state).toBe('running')
  expect(chain(file(6 * MIN, [pane]))?.state).toBe('running')
  expect(parkedOf('{', NOW)).toEqual([])
  expect(parkedOf(JSON.stringify({ at: NOW / 1000, panes: [null, { story: 3 }, { story: 'chain' }] }), NOW)).toEqual([])
  const needy = buildSnapshot(stories(), AGENTS, new Map(), NOW, [], [{ story: 'needy', line: 'x' }]).cards.find(c => c.story === 'needy')
  expect(needy?.why).toBe('n-s2 waits (permission prompt)')
})

test('the export says the exact model each session runs, as its status line recorded it since its process began, else null', () => {
  const started = NOW - 20 * MIN // n-s2's process
  const stamp = (at: number) => new Date(at).toISOString().replace(/\.\d+Z$/, 'Z') // the status line's, in whole seconds
  const model = (record: Stats | undefined, id = 's5'): (string | null | undefined)[] => {
    // a process starts inside a second, and the record's time is that second
    const agents = AGENTS.map(a => ({ ...a, startedAt: (a.startedAt ?? 0) + 700 }))
    const all = buildSnapshot(stories(), agents, new Map(record === undefined ? [] : [[id, record]]), NOW)
    const out = exportOf(stories(), all)
    return [...out.stories.flatMap(s => s.sessions), ...out.loose].filter(c => c.id === id).map(c => c.model)
  }
  expect(model({ model_id: 'claude-opus-5-5', updated: stamp(NOW) })).toEqual(['claude-opus-5-5'])
  expect(model({ model_id: 'claude-sonnet-5-6[1m]', updated: stamp(started) })).toEqual(['claude-sonnet-5-6[1m]'])
  // a record of the process before a resume, one with no time, one with no model, none at all: nobody knows
  expect(model({ model_id: 'claude-opus-5-5', updated: stamp(started - 1000) })).toEqual([null])
  expect(model({ model_id: 'claude-opus-5-5' })).toEqual([null])
  expect(model({ model_id: null, updated: stamp(NOW) })).toEqual([null])
  expect(model({ model_id: '', updated: stamp(NOW) })).toEqual([null])
  expect(model({ ctx_pct: 61, updated: stamp(NOW) })).toEqual([null])
  expect(model(undefined)).toEqual([null])
  expect(model({ model_id: 'claude-fable-5-2', updated: stamp(NOW) }, 's9')).toEqual(['claude-fable-5-2'])
  expect(model(undefined, 's9')).toEqual([null])
})

test('the export for scripts names each card\'s sessions, the section of its newest FOR ME list and its members', () => {
  const out = exportOf(stories(), snap())
  expect([out.version, out.at, out.isAgentsKnown, out.isStoriesKnown]).toEqual([1, NOW, true, true])
  expect(out.stories.map(s => s.story)).toEqual(snap().cards.map(c => c.story))
  const needy = out.stories.find(s => s.story === 'needy')
  expect(Object.keys(needy ?? {}).sort()).toEqual(
    ['about', 'aboutProposed', 'asks', 'closes', 'creator', 'forMeFrom', 'links', 'markedPriority', 'members', 'next', 'sessions', 'state', 'steps', 'story', 'tests', 'thread', 'touchedMs', 'why', 'workspace'].sort(),
  )
  expect(needy).toMatchObject({ state: 'needs-you', why: 'n-s2 waits (permission prompt)', closes: 1, forMeFrom: null })
  expect(needy?.members).toEqual(['needy-report', 'n-s1', 'n-s2'])
  expect(needy?.sessions).toEqual([
    {
      id: 's5',
      name: 'n-s2',
      state: 'needs-you',
      detail: 'permission prompt',
      ctx: 61,
      cost: 141.2,
      startedAt: NOW - 20 * MIN,
      repo: 'a-repository-with-a-long-name',
      cwd: '/w/a-repository-with-a-long-name',
      isReporter: false,
      model: null,
      workspace: 'default',
      limit: null,
      refused: null,
      closedAt: null,
      stoppedAt: null,
      lastWords: null,
      watches: null,
    },
  ])
  const chain = out.stories.find(s => s.story === 'chain')
  expect([chain?.forMeFrom, chain?.members]).toEqual(['c-s2', ['chain-report', 'c-s1', 'c-s2', 'c-s3']])
  expect(chain?.steps.every(s => s.key.startsWith(`chain|${s.from}|`))).toBe(true)
  expect([...new Set(chain?.steps.map(s => s.from))].sort()).toEqual(['c-s1', 'c-s2'])
  const reported = out.stories.find(s => s.story === 'reported')
  expect([reported?.forMeFrom, reported?.members]).toEqual(['Final report', ['reported-report', 'r-s1']])
  expect(out.loose.map(c => c.name)).toEqual(snap().loose.map(c => c.name))
  expect(JSON.parse(JSON.stringify(out)).stories.length).toBe(out.stories.length)
  expect(exportOf(undefined, buildSnapshot(undefined, undefined, new Map(), NOW))).toEqual({
    version: 1,
    at: NOW,
    isAgentsKnown: false,
    isStoriesKnown: false,
    stories: [],
    loose: [],
    testQueues: [],
    workspaces: ['default'],
    needsYou: [],
    handovers: [],
    restore: null,
    restartReasons: [],
    todoCheck: null,
    todoWalk: null,
  })
})

test('the listed workspaces are read as handoff reads them: default always, a header with nothing after its ]', () => {
  expect(workspacesOf('')).toEqual(['default'])
  const conf = ['# mine', '[studio]', 'target = srv/studio', 'folder=/a', '', '[ mobile ]', 'colour = red', '[default]', '[Studio]']
  const refused = ['[studio]', 'just words', '[notes] # my notes', 'target = srv/notes', '[my notes]', '[notes', '[]', '  [billing]\r']
  expect(workspacesOf([...conf, ...refused].join('\n'))).toEqual(['default', 'studio', 'mobile', 'billing'])
  // a byte-order mark is no white space to handoff, so the line it leads is no header
  expect(workspacesOf('\ufeff[studio]\n[notes]\n')).toEqual(['default', 'notes'])
})

test('a story is in the workspace its last `> workspace` line names, and so is each of its sessions', () => {
  const beside = { workspaces: workspacesOf('[studio]\n[mobile]\n'), filed: filedOf({ sessions: { w1: { workspace: 'mobile' } } }) }
  const agents: Agent[] = [{ kind: 'interactive', status: 'busy', name: 'st-s1', sessionId: 'w1', cwd: '/w/app' }]
  const of = (text: string) => {
    const story = parseStory('st', text, NOW)
    const all = story === undefined ? [] : [story]
    return exportOf(all, buildSnapshot(all, agents, new Map(), NOW), beside).stories[0]
  }
  const line = (session: string, name: string): string => `> workspace ${session} · ${stamp(2 * HOUR)} · ${name}\n`
  const closed = close('st-s1', HOUR, 'none')
  expect(of(`> launched st-s1 · ${stamp(2 * HOUR)}\n${closed}`)?.workspace).toBe('default')
  // the session's own entry says mobile: a story's session is where its story is
  const studio = of(line('st-s1', 'studio') + closed)
  expect([studio?.workspace, studio?.sessions.map(s => [s.name, s.workspace, s.cwd])]).toEqual(['studio', [['st-s1', 'studio', '/w/app']]])
  // moved: the later line counts, wherever it stands
  expect(of(`${line('st-s1', 'studio')}${closed}${line('st-s2', 'mobile')}> launched st-s2 · ${stamp(HOUR)}\n`)?.workspace).toBe('mobile')
  expect(of(line('st-s1', 'studio') + line('st-s2', 'gone') + closed)?.workspace).toBe('default')
  expect(of(`${line('st-s1', 'studio')}> workspace st-s2 mobile\n${closed}`)?.workspace).toBe('default')
  // what a line quotes (a dialog's text) starts no line of its own
  const quoted = `> parked st-s2 · ${stamp(HOUR)} · a dialog\u2028> workspace st-s2 · x · mobile\n`
  expect(of(line('st-s1', 'studio') + quoted + closed)?.workspace).toBe('studio')
  expect(of(line('st-s1', 'default') + closed)?.workspace).toBe('default')
  expect(of(line('st-s1', 'studio').replace('\n', ' \r\n') + closed)?.workspace).toBe('studio')
})

test('a story with no close yet has a card in the export once a launch started it, and its why says so', () => {
  const text = `> workspace new-s1 · ${stamp(3 * HOUR)} · studio\n> launched new-report · ${stamp(3 * HOUR)}\n> launched new-s1 · ${stamp(3 * HOUR)}\n`
  // the Pane keeps to the stories that have a close, and a draft nobody launched is no story anywhere
  expect(parseStory('new', text, NOW - HOUR)).toBeUndefined()
  expect(parseStory('draft', 'a prompt draft, no launch and no close\n', NOW, true)).toBeUndefined()
  const of = (agents: Agent[], body = text) => {
    const story = parseStory('new', body, NOW - HOUR, true)
    const all = story === undefined ? [] : [story]
    return exportOf(all, buildSnapshot(all, agents, new Map(), NOW), { workspaces: ['default', 'studio'] }).stories[0]
  }
  const session = (status: string, more: Partial<Agent> = {}): Agent[] => [
    { kind: 'interactive', status: 'idle', name: 'new-report', sessionId: 'n0' },
    { kind: 'interactive', status, name: 'new-s1', sessionId: 'n1', cwd: '/w/app', ...more },
  ]
  const working = of(session('busy'))
  expect(working).toMatchObject({ story: 'new', state: 'running', why: 'new-s1 working, no close yet', closes: 0, next: '', workspace: 'studio' })
  expect(working).toMatchObject({ steps: [], links: [], forMeFrom: null, members: ['new-report', 'new-s1'] })
  expect(working?.sessions.map(s => [s.name, s.isReporter, s.workspace])).toEqual([['new-report', true, 'studio'], ['new-s1', false, 'studio']])
  expect([of(session('idle'))?.state, of(session('idle'))?.why]).toEqual(['stalled', 'new-s1 sits idle, no close'])
  expect(of(session('waiting', { waitingFor: 'permission prompt' }))?.why).toBe('new-s1 waits (permission prompt)')
  expect([of([])?.state, of([])?.why]).toEqual(['stalled', 'new-s1: no session, no close'])
  // inside the grace of its newest launch it is starting; a line without a time counts from the file's change
  const again = `${text}> launched new-s1 · ${stamp(2 * MIN)}\n`
  expect([of([], again)?.state, of([], again)?.why, of([], again)?.members]).toEqual(['running', 'new-s1 starting', ['new-report', 'new-s1']])
  expect(of([], '> launched new-s1\n')?.why).toBe('new-s1: no session, no close')
  // only its reporter was launched: nobody owes a close
  const reporter = of([], `> launched new-report · ${stamp(3 * HOUR)}\n`)
  expect([reporter?.state, reporter?.why]).toEqual(['running', 'launched, no close yet'])
  // a story that has closes keeps its launched lines too (195), and one whose session is gone reads as before
  const closed = `> launched c-s9 · ${stamp(HOUR)}\n${CHAIN}`
  expect(parseStory('chain', closed, NOW, true)?.launched).toEqual([{ name: 'c-s9', at: NOW - HOUR }])
  const card = (body: string) => {
    const story = parseStory('chain', body, NOW, true)
    const all = story === undefined ? [] : [story]
    const out = exportOf(all, buildSnapshot(all, [], new Map(), NOW)).stories[0]
    return [out?.state, out?.why, out?.sessions]
  }
  expect(card(closed)).toEqual(card(CHAIN))
})

test('a session of no story is in the workspace its own entry names, default without one', () => {
  const entries = { s8: { backend: 'tmux', place: '%3', workspace: 'studio' }, s9: { backend: 'tmux' }, s5: { workspace: 'studio' }, x: null, y: { workspace: 3 } }
  const filed = filedOf({ sessions: entries, places: {} })
  expect([...filed]).toEqual([['s8', 'studio'], ['s5', 'studio']])
  const out = exportOf(stories(), snap(), { workspaces: ['default', 'studio'], filed })
  expect(out.loose.map(c => [c.name, c.workspace, c.cwd])).toEqual([['brain-55', 'studio', '/w/brain'], ['loose-idle', 'default', '/w/app']])
  // needy's file has no line, and its session's entry does not file the story
  expect(out.stories.find(s => s.story === 'needy')?.sessions.map(s => s.workspace)).toEqual(['default'])
  // a name that is listed no more names nothing, and with nothing read everything is in default
  expect(exportOf(stories(), snap(), { workspaces: ['default'], filed }).loose.map(c => c.workspace)).toEqual(['default', 'default'])
  expect(exportOf(stories(), snap()).loose.map(c => c.workspace)).toEqual(['default', 'default'])
  for (const file of [undefined, null, 'x', { sessions: null }, { sessions: 'x' }]) expect(filedOf(file).size).toBe(0)
})

test('a session with a role is one of no story in the export: in its entry\'s workspace, and it turns no card', () => {
  const entries = { sessions: { s1: { workspace: 'studio', role: 'coordinator' }, s3: { workspace: 'studio', role: '' }, s4: { role: 3 } } }
  const roles = rolesOf(entries)
  expect([...roles]).toEqual(['s1'])
  const agents = AGENTS.map(a => (a.sessionId === 's1' ? { ...a, status: 'waiting', waitingFor: 'permission prompt' } : a))
  const all = stories()
  const of = (held: Set<string>) =>
    exportOf(all, buildSnapshot(all, agents, new Map(), NOW, [], [], held), { workspaces: ['default', 'studio'], filed: filedOf(entries) })
  // the Pane hands in no roles: c-s1, whose close is chain's, waits there and turns its card
  const before = of(new Set())
  expect([before.stories.find(s => s.story === 'chain')?.state, before.needsYou.find(n => n.name === 'c-s1')?.story]).toEqual([
    'needs-you',
    'chain',
  ])
  const out = of(roles)
  const chain = out.stories.find(s => s.story === 'chain')
  // a role taken away (the empty one) leaves c-s3 its story's
  expect([chain?.state, chain?.sessions.map(s => [s.name, s.workspace])]).toEqual(['running', [['c-s3', 'default']]])
  expect(chain?.members).toContain('c-s1')
  expect(out.loose.map(c => [c.name, c.workspace])).toEqual([
    ['c-s1', 'studio'],
    ['brain-55', 'default'],
    ['loose-idle', 'default'],
  ])
  expect(out.needsYou.find(n => n.name === 'c-s1')).toMatchObject({ kind: 'prompt', story: null, workspace: 'studio', session: 's1' })
  for (const file of [undefined, null, 'x', { sessions: null }, { sessions: 'x' }]) expect(rolesOf(file).size).toBe(0)
})

test('the export carries the open watches and the capacity of status.json, each time in milliseconds', () => {
  const first = STATUS.queue[0] as CapacityStatus['queue'][number]
  const why = "no tmux server 'default' runs: start tmux, and the launch goes to its session 'studio'"
  const waiting = { ...first, id: 8, name: 'w-s1', story: 'w', needs: [], queued: 1786700200, why, eta: null, waits: 'server', asked: null }
  const out = exportOf(stories(), snap(), { status: { ...STATUS, queue: [first, waiting] } })
  const watch = { phase: 'pipeline', fix: null, waits: null, starts: null, at: null, says: null, deadline: null }
  expect(out.watches).toEqual([
    { ...watch, name: 'app!12', story: 'demo', state: 'pending', url: `${MR}/12`, armedAt: 1786699400000, polledAt: 1786699940000, answer: 'pipeline running' },
    { ...watch, name: 'lib!9', story: 'side', state: 'fixing', url: `${MR}/9`, armedAt: 1786696400000, polledAt: 1786698200000, answer: 'pipeline failed', fix: { name: 'side-fix-1', state: 'started' } },
    { ...watch, name: 'lib!10', story: 'next', state: 'waiting-base', url: `${MR}/10`, armedAt: 1786697000000, polledAt: 1786698260000, answer: 'pipeline failed', waits: 'lib!9' },
    // a start that waits for its time: asleep until `at`, then asking whether its event came
    { ...watch, name: 'rerun-cut', story: 'rerun', state: 'waiting-at', url: '', armedAt: 1786698000000, polledAt: null, answer: '', starts: 'rerun-s2', at: 1786867200000, says: 'the release/2.4 branch is cut' },
    { ...watch, name: 'smoke-up', story: 'smoke', state: 'pending', url: '', armedAt: 1786525200000, polledAt: 1786699980000, answer: 'staging still runs 2.3', starts: 'smoke-s2', at: 1786694400000, says: 'the staging deploy of 2.4', deadline: 1787299200000 },
  ])
  // a status.json of handoff 0.25.0 or older has no starts, at, says or deadline (0.45.0 or older): each is null
  const older = STATUS.watches.slice(0, 1).map(({ starts, at, says, deadline, ...w }) => w)
  expect(exportOf(stories(), snap(), { status: { ...STATUS, watches: older } }).watches).toEqual([out.watches?.[0]])
  const queued = { tree: '/Users/me/lib', by: 'coordinator' }
  // whose tests a hold and a queued launch serve, and how far they are: nobody's here but the simulator's and the first launch's
  const nobodys = { purpose: null, serves: [], phase: null, readyAt: null, readyUntil: null, askedAt: null, steps: null, part: null, readyAbout: null, endsAbout: null }
  const unheld = { held: null, heldUntil: null, pressedAt: null, startsAbout: null }
  expect(out.capacity).toEqual({
    at: 1786700000000,
    slots: 3,
    used: 2,
    queue: [
      // who asked for it, kept until it starts
      { ...queued, id: 7, name: 'next-s1', story: 'next', needs: ['simulator'], why: 'slots 2/3', queuedAt: 1786700100000, eta: 1786703100000, waits: null, group: 'queue', askedBy: { name: 'Dana', where: 'Slack' }, purpose: 'you', serves: first.serves, ...unheld, place: 1 },
      // a launch that waits for a tmux server: its why is the sentence to show
      { ...queued, id: 8, name: 'w-s1', story: 'w', needs: [], why, queuedAt: 1786700200000, eta: null, waits: 'server', group: 'queue', askedBy: null, purpose: 'you', serves: first.serves, ...unheld, place: 1 },
    ],
    resources: [
      { name: 'emulator', session: 'me', holder: 'me', story: '', why: 'test hold', since: 1786700000000, until: 1786701800000, stop: null, label: null, kind: null, left: null, ...nobodys },
      {
        name: 'simulator',
        session: 'aaaaaaaa-5555-5555-5555-555555555555',
        holder: 'demo-s2',
        story: 'demo',
        why: 'take',
        since: 1786700000000,
        until: null,
        stop: null,
        label: null,
        kind: null,
        left: null,
        purpose: 'you',
        serves: [
          { queue: 'demo', item: 'Login screen', readyAt: 1786699700000, result: null },
          { queue: 'demo', item: 'Settings toggle', readyAt: null, result: 'passed' },
        ],
        phase: 'ready',
        readyAt: 1786699700000,
        readyUntil: 1786703300000,
        askedAt: null,
        steps: '/Users/me/.claude/stories/demo.ready-to-test.md',
        part: 'part 1: the sign-in',
        readyAbout: null,
        endsAbout: null,
      },
      // free, stopped by the minute pass at that time, and the build a session left on it
      {
        name: 'backend',
        session: null,
        holder: null,
        story: null,
        why: null,
        since: null,
        until: null,
        stop: { state: 'stopped', at: 1786699200000, code: null },
        label: null,
        kind: null,
        left: { text: 's1 seed !3', at: 1786698900000, by: 'demo-s1' },
        ...nobodys,
      },
    ],
    stalled: [],
    restartHold: null,
  })
  // a status.json an older flowkit-capacity wrote says nothing of it: read from the lease (tests/fixtures/held.json has each state),
  // where `preparing`, an ask a `keep` answered and a list of another shape are worked out as capacity.py does
  const { purpose, serves, phase, readyAt, readyUntil, askedAt, steps, part, ...bare } = STATUS.resources[1] as CapacityStatus['resources'][number]
  const lease = (says: Record<string, unknown>) =>
    exportOf(stories(), snap(), { status: { ...STATUS, resources: [bare] }, held: new Map([['resources/simulator', { session: bare.session, purpose: 'you', serves, ...says }]]) })
      .capacity?.resources[0]
  expect([lease({})?.phase, lease({ phase: 'ready' })?.phase, lease({ serves: serves?.slice(1) })?.phase]).toEqual(['preparing', 'ready', null])
  expect([lease({ askedAt: 1786702400 }), lease({ askedAt: 1786702400, keptAt: 1786702500 })].map(r => r?.askedAt)).toEqual([1786702400000, null])
  expect([lease({ serves: 'Login screen' }), lease({ serves: [null, { queue: 'demo' }] }), lease({ session: 'another' })].map(r => r?.serves)).toEqual([[], [], []])
  const hold = restartHoldOf('{"at": 1786700000, "by": "you"}', 1, 0, 1786700100000)
  expect(hold?.at).toBe(1786700000000)
  expect(exportOf(stories(), snap(), { status: STATUS, restartHold: hold }).capacity?.restartHold).toEqual(hold)
  // a launch's group; a status.json of handoff 0.33.0 or older has none: worked out from who queued it and `first`
  const ungrouped = { ...first, group: undefined }
  const groups = [{ ...first, group: 'priority' }, { ...ungrouped, by: 'watch' }, { ...ungrouped, first: true }, ungrouped, { ...first, group: 'later' }]
  expect(exportOf(stories(), snap(), { status: { ...STATUS, queue: groups } }).capacity?.queue.map(q => q.group)).toEqual([
    'priority',
    'watch',
    'first',
    'queue',
    'queue',
  ])
  // a stop that failed keeps its code; a status.json of handoff 0.25.0 or older has no stop: null
  const failed = { ...(STATUS.resources[2] as CapacityStatus['resources'][number]), stop: { state: 'failed' as const, at: 1786699200, code: 'timeout' } }
  const unstamped = STATUS.resources.slice(0, 1).map(({ stop, ...r }) => r)
  expect(exportOf(stories(), snap(), { status: { ...STATUS, resources: [failed, ...unstamped] } }).capacity?.resources.map(r => r.stop)).toEqual([
    { state: 'failed', at: 1786699200000, code: 'timeout' },
    null,
  ])
  // a device's label and kind; a status.json of handoff 0.34.0 or older has none of label, kind and left: null
  const phone = { ...(STATUS.resources[1] as CapacityStatus['resources'][number]), label: 'Pixel 8', kind: 'test' }
  const unlabelled = STATUS.resources.slice(2).map(({ label, kind, left, ...r }) => r)
  expect(
    exportOf(stories(), snap(), { status: { ...STATUS, resources: [phone, ...unlabelled] } }).capacity?.resources.map(r => [r.label, r.kind, r.left]),
  ).toEqual([
    ['Pixel 8', 'test', null],
    [null, null, null],
  ])
  const uncounted = { ...STATUS, agents: 'unknown', chains: [{ story: 'demo', sessions: [{ name: 'demo-s2', stalled: true }] }] }
  const later = exportOf(stories(), snap(), { status: uncounted }).capacity
  expect([later?.used, later?.stalled]).toEqual([null, ['demo-s2']])
  // no status.json, one of another version or of another shape: these two keys are not there, the rest is
  for (const status of [undefined, null, 'x', { ...STATUS, version: 2 }, { version: 3 }]) {
    const bare = exportOf(stories(), snap(), { status })
    expect(Object.keys(bare).sort()).toEqual(['at', 'handovers', 'isAgentsKnown', 'isStoriesKnown', 'loose', 'needsYou', 'restartReasons', 'restore', 'stories', 'testQueues', 'todoCheck', 'todoWalk', 'version', 'workspaces'])
    expect(bare.stories).toEqual(out.stories)
  }
})

test('whom a brief is for is read from its header as handoff reads it', () => {
  for (const { case: name, text, purpose, serves } of briefTestCases) expect([name, forTestOf(text)]).toEqual([name, { purpose, serves }])
})

test('a test line has the rig that brings it, the nearest first, with the step that holds its start and the hour it is due', () => {
  const at = NOW / 1000
  const min = (minutes: number): number => at + minutes * 60
  const ms = (minutes: number): number => NOW + minutes * 60_000
  const test = { queue: 'demo', item: 'Login screen' }
  const row = STATUS.resources[1] as CapacityStatus['resources'][number]
  const hold = (says: Partial<CapacityStatus['resources'][number]>) => ({
    ...row, name: 'phone', session: 'rig-id', holder: 'demo-rig', story: 'demo', phase: 'preparing', readyAt: null, readyUntil: null, serves: [{ ...test, readyAt: null, result: null }],
    readyAbout: { from: min(10), to: min(20), overdue: false }, ...says,
  })
  const launch = {
    ...(STATUS.queue[0] as CapacityStatus['queue'][number]), id: 9, name: 'demo-rig-2', story: 'demo', serves: [test], place: 2,
    startsAbout: { from: min(30), to: min(50) }, readyAbout: { from: min(40), to: min(65) },
  }
  const saved = (name: string, more = {}) =>
    ({ ...waitingOf(`${name}.json`, JSON.stringify({ name, story: 'demo', prompt: `/p/${name}.md`, at: at - 60 })), serves: [test], ...more }) as Waiting
  const step = '## demo-s0 · 2026-10-16 09:00\nNext: none\n\nFOR ME\n1. Plug in the phone.\n   What to expect: it starts.\n   Starts: demo-rig\n'
  const world = [parseStory('demo', step, NOW)].filter((s): s is Story => s !== undefined)
  const key = 'demo|demo-s0|plug in the phone.'
  const rig = (resources: unknown[], queue: unknown[], beside: Partial<Parameters<typeof exportOf>[2]> = {}) =>
    exportOf(world, buildSnapshot(world, [], new Map(), NOW), {
      status: { ...STATUS, chains: [], resources, queue }, queues: [{ name: 'demo', tests: parseTests('Login screen · !1 · phone · building\nAnother · !2 · phone · building\n') }], ...beside,
    }).testQueues[0]?.tests.map(t => t.rig)[0]
  const about = { from: ms(10), to: ms(20), overdue: false }
  const mine = { name: 'demo-rig', session: 'rig-id', state: 'preparing', step: key, queueId: null, about }
  const queued = { name: 'demo-rig-2', session: null, state: 'queued', step: null, queueId: 9, about: { from: ms(40), to: ms(65), overdue: false } }
  const failed = hold({ serves: [{ ...test, readyAt: null, result: 'failed' }] })
  const older = saved('demo-rig', { savedAt: NOW - 5 })
  expect(rig([], [])).toBe(null)
  expect(rig([hold({})], [launch], { waiting: [older] })).toEqual(mine)
  // on the devices with no result yet: whatever else is on its way; the step goes once it is ticked
  const on = { ...mine, state: 'ready', step: null, about: null }
  expect(rig([hold({ name: 'a' }), hold({ phase: 'ready', serves: [{ ...test, readyAt: at, result: null }] })], [], { ticks: { [key]: true } })).toEqual(on)
  expect(rig([hold({ phase: 'testing', serves: [{ ...test, readyAt: at, result: null }] })], [], { ticks: { [key]: true } })).toEqual({ ...on, state: 'testing' })
  expect(rig([hold({ phase: 'testing', serves: [{ ...test, readyAt: null, result: null }] })], [])).toEqual({ ...mine, about: null }) // another test of its sitting
  // a launch on its way holds the devices under its own process: no session yet; past the hour it is overdue
  expect(rig([hold({ session: 'launch:4242', readyAbout: { from: min(-20), to: min(-1) } })], [])).toEqual({ ...mine, session: null, about: { from: ms(-20), to: ms(-1), overdue: true } })
  // one whose session was told that nobody started gives them back, one where it passed is done: the launch, then the newest saved one
  for (const over of [hold({ unheard: at }), hold({ serves: [{ ...test, readyAt: null, result: 'passed' }] })]) {
    expect(rig([over], [launch, { ...launch, id: 8, place: 1, name: 'demo-first' }], { waiting: [older] })).toEqual({ ...queued, name: 'demo-first', queueId: 8 })
    expect(rig([over], [])).toBe(null)
  }
  expect(rig([failed], [], { waiting: [older, saved('demo-b')] })).toEqual({ ...mine, session: null, state: 'saved', about: null })
  expect(rig([failed], [launch])).toEqual(queued)
  expect(rig([failed], [])).toEqual(mine)
  // no hour where nobody knows when it starts: held back, overdue itself, or while launches wait for the sessions from before a restart
  for (const none of [null, { from: min(-50), to: min(-30) }]) expect(rig([], [{ ...launch, startsAbout: none }])).toEqual({ ...queued, about: null })
  expect(rig([], [{ ...launch, held: 'snoozed', held_until: min(30) }])).toEqual({ ...queued, about: null })
  const restore = { ...(restoreOf(undefined, undefined, [], new Set(), NOW, 0, () => false, undefined) ?? {}), hold: { until: ms(5), names: [] } } as unknown as Restore
  expect(rig([], [launch], { restore })).toEqual({ ...queued, about: null })
})

test('the hours are overdue by the clock of who reads, and an older status.json has what its files have', () => {
  const at = NOW / 1000
  const [first] = STATUS.queue as [CapacityStatus['queue'][number]]
  const row = { ...(STATUS.resources[1] as CapacityStatus['resources'][number]), phase: 'preparing' }
  const hour = { from: at - 600, to: at - 1, overdue: false }
  const shown = { from: NOW - 600_000, to: NOW - 1000, overdue: true }
  const about = (resource: unknown, held?: ReadonlyMap<string, unknown>, launch: unknown = first) => {
    const c = exportOf(stories(), snap(), { status: { ...STATUS, resources: [resource], queue: [launch] }, held }).capacity
    return [c?.resources[0]?.readyAbout, c?.resources[0]?.endsAbout, c?.queue[0]?.startsAbout]
  }
  expect(about({ ...row, readyAbout: hour, endsAbout: { from: at, to: at } }, undefined, { ...first, startsAbout: hour })).toEqual([shown, { from: NOW, to: NOW, overdue: false }, shown])
  expect(about({ ...row, phase: 'ready', readyAbout: hour })).toEqual([null, null, null])
  // handoff 0.52.0 wrote it: the lease has the hour its holder said, while it is that holder's still; how long yours takes is not in it
  const { readyAbout, endsAbout, unheard, ...bare } = row
  const lease = (says: object) => new Map([['resources/simulator', { session: row.session, estimate: hour, ...says }]])
  expect(about(bare, lease({}))).toEqual([shown, null, null])
  expect(about({ ...bare, purpose: 'none', serves: [] }, lease({}))).toEqual([null, shown, null])
  expect(about(bare, lease({ session: 'another' }))).toEqual([null, null, null])
  // a launch's mark, its press and its place in line: by the group, then your presses in their order, then the oldest
  const { held, held_until, pressed, place, startsAbout, ...plain } = first
  const queue = [{ ...plain, id: 1, group: 'first' }, { ...plain, id: 2 }, { ...plain, id: 3, group: 'first' }, { ...plain, id: 4, group: 'first' }]
  const files = new Map<string, unknown>([['queue/2', { held: 'away' }], ['queue/3', { pressed: { at: at - 5 } }], ['queue/4', { pressed: { at: at - 9 } }]])
  expect(exportOf(stories(), snap(), { status: { ...STATUS, queue }, held: files }).capacity?.queue.map(q => [q.held, q.heldUntil, q.pressedAt, q.place])).toEqual([
    [null, null, null, 3], ['away', null, null, 4], [null, null, NOW - 5000, 2], [null, null, NOW - 9000, 1],
  ])
  // of a watch's launches the oldest leads, pressed or not, as capacity.py's in_line has it
  const watched = [{ ...plain, id: 5, group: 'watch' }, { ...plain, id: 6, group: 'watch' }]
  const press = new Map<string, unknown>([['queue/6', { pressed: { at: at - 20 } }]])
  expect(exportOf(stories(), snap(), { status: { ...STATUS, queue: watched }, held: press }).capacity?.queue.map(q => q.place)).toEqual([1, 2])
  const pressedNow = { ...first, held: 'snoozed', held_until: at + 60, pressed: at - 5, place: 7 }
  expect(exportOf(stories(), snap(), { status: { ...STATUS, queue: [pressedNow] }, held: files }).capacity?.queue.map(q => [q.held, q.heldUntil, q.pressedAt, q.place])).toEqual([
    ['snoozed', NOW + 60_000, NOW - 5000, 7],
  ])
})

test('a hand-over waits in the queue at its place by group: watch launches, those put first, priority, the rest', () => {
  const { place: placed, ...first } = STATUS.queue[0] as CapacityStatus['queue'][number]
  const mine = { ...first, id: 31, name: 'queued-s1', story: 'queued', by: 'coord (c0)', eta: 1786700200 }
  const place = (queue: CapacityStatus['queue']) =>
    handedExport({ status: { ...STATUS, queue } }).find(h => h.id === 'aaaaaaa1')?.targets[0]?.queuePlace
  expect(place([mine, { ...first, id: 32, group: 'priority' }])).toBe(2)
  expect(place([{ ...mine, group: 'priority' }, { ...first, id: 32, group: 'priority' }])).toBe(1)
  expect(place([{ ...first, id: 30, group: 'queue' }, mine, { ...first, id: 32, group: 'first' }, { ...first, id: 33, group: 'watch' }])).toBe(4)
  expect(place([mine, { ...first, id: 32, group: 'a group of a later handoff' }])).toBe(1)
  expect(place([{ ...mine, place: 3 }, { ...first, id: 32, place: 1 }])).toBe(3) // as capacity.py numbered them: a press of yours goes first
  // a status.json of handoff 0.33.0 or older names no group: a watch's launch, then one put first, then the oldest
  const { group, ...older } = first
  expect(place([{ ...older, ...mine, group: undefined }, { ...older, id: 32, first: true }])).toBe(2)
})

test('a start the user or a coordinator discarded is pending no more, and with none left the story is done', () => {
  const pend = close('p-s1', 5 * HOUR, 'pending p-s2, p-s3')
  const thrown = (name: string, by = 'you'): string => `> discarded ${name} · ${stamp(HOUR)} · by ${by}\n`
  const of = (text: string) => {
    const all = [parseStory('pend', text, NOW - HOUR) as Story]
    return exportOf(all, buildSnapshot(all, [], new Map(), NOW))
  }
  const one = of(pend + thrown('p-s2'))
  expect(one.stories[0]).toMatchObject({ state: 'needs-you', why: 'launch pending: p-s3' })
  expect(one.needsYou).toEqual([
    { kind: 'next', story: 'pend', workspace: 'default', session: null, name: 'p-s3', text: 'launch pending: p-s3', at: NOW - 5 * HOUR, starts: [{ name: 'p-s3', step: null }], askedBy: null },
  ])
  const both = of(pend + thrown('p-s2') + thrown('p-s3', 'pend-coord: started by hand'))
  expect(both.stories[0]).toMatchObject({ state: 'done', why: 'launch discarded: p-s2, p-s3' })
  expect(both.needsYou).toEqual([])
  // a later close that leaves a start again needs the user again
  const again = of(pend + thrown('p-s2') + thrown('p-s3') + close('p-s1', 30 * MIN, 'pending p-s2'))
  expect(again.needsYou.map(n => [n.kind, n.name])).toEqual([['next', 'p-s2']])
})

test('the starts a last close leaves are read as handoff reads them', () => {
  for (const { case: what, story, left } of lastClose) {
    const parsed = parseStory('x', story, 0)
    expect([what, parsed === undefined ? [] : pendingOf(parsed).left]).toEqual([what, left])
  }
})

test('the FOR ME steps of a story and their keys are what handoff reads in it', () => {
  for (const { case: what, story, steps, ...more } of forMeCases) {
    const parsed = parseStory('st', story, 0)
    expect([what, parsed === undefined ? [] : stepsOf(parsed).map(({ key, text }) => ({ key, text }))]).toEqual([what, steps])
    expect([what, steps.map(s => idOf('st', s.text))]).toEqual([what, more.ids])
    // the session each step holds, as handoff's step_start reads it; no part of a step has the line
    if ('starts' in more && parsed !== undefined) {
      const starts = more.starts as (string | null)[]
      expect([what, stepsOf(parsed).map(s => startOf(parsed, s)), stepsOf(parsed).map(s => startAt(parsed, s.key))]).toEqual([what, starts, starts])
      expect([what, stepsOf(parsed).filter((s, i) => stepPartsOf(s.text)?.expect?.endsWith(starts[i] ?? 'Starts:') === true)]).toEqual([what, []])
    }
    // what each step says of others, as handoff's step_ties reads it; none of it is in What to expect:
    if ('ties' in more && parsed !== undefined) {
      const said = stepsOf(parsed).map(s => s.text)
      expect([what, said.map(tiesOf)]).toEqual([what, more.ties as ReturnType<typeof tiesOf>[]])
      expect([what, said.filter(t => /\b(?:Replaces|After|Unlocks): \S/.test(stepPartsOf(t)?.expect ?? '') && !/What to expect:.*What to do:/.test(t))]).toEqual([what, []])
    }
    // a final report's step ticked under the key of the section that wrote it, or no longer as its own, as handoff's
    // report_ticks reads it
    if ('ticks' in more && parsed !== undefined) {
      const file = JSON.stringify(more.ticks)
      const carried = reportTicksOf([parsed], ticksOf(file) ?? {}, tickTimesOf(file), dropsOf(file), sentOf(file), untickedOf(file))
      const stale = 'staleTicks' in more ? more.staleTicks : []
      expect([what, Object.keys(carried.ticks).sort(), [...carried.stale].sort()]).toEqual([what, more.reportTicks, stale])
    }
  }
})

test('a step waits while what its After: names is to come: a step until its tick, one that was replaced as the one in its place, a request until its merge', () => {
  const PARTS = ' What happened: a. Why you: b. What to do: c. What to expect: d.'
  const at = (hour: number): number => new Date(2026, 9, 16, hour).getTime()
  const say = (name: string, hour: number, ...steps: string[]): string =>
    `## ${name} · 2026-10-16 ${String(hour).padStart(2, '0')}:00\nNext: none\nLinks: https://gitlab.com/g/p/-/merge_requests/12\nFOR ME\n${steps.map(s => `- ${s}\n`).join('')}\n`
  const id = (line: string, story = 'a'): string => idOf(story, line)
  const waits = (...what: string[]): string => `Go live.${PARTS}${what.map(w => ` After: ${w}`).join('')}`
  // what `Go live.` waits for in a task of these sections, the ticks given as key: hour, a drop's `with` beside it
  const go = (texts: Record<string, string>, ticked: Record<string, number | [number, string]> = {}, more: object = {}) => {
    const all = Object.entries(texts).map(([name, text]) => parseStory(name, text, NOW) as Story)
    const keys = Object.entries(ticked).map(([key, t]) => [key, typeof t === 'number' ? { at: at(t), with: null } : { at: at(t[0]), with: t[1] }] as const)
    const ticks = Object.fromEntries(keys.map(([key]) => [key, true as const]))
    const out = exportOf(all, buildSnapshot(all, [], new Map(), NOW), {
      ticks,
      tickedAt: Object.fromEntries(keys.map(([key, t]) => [key, t.at])),
      drops: Object.fromEntries(keys.filter(([, t]) => t.with !== null).map(([key]) => [key, true as const])),
      dropNotes: Object.fromEntries(keys.filter(([, t]) => t.with !== null).map(([key, t]) => [key, { by: 's', why: 'w', with: t.with }])),
      ...more,
    })
    const step = out.stories.flatMap(s => s.steps).find(s => headOf(s.text) === 'Go live.')
    return [step?.later, step?.after.map(a => [a.words, a.open, a.step === null ? (a.request?.state ?? null) : `${a.step.story} ${a.step.text}`])]
  }
  const PLAN = id('Approve the plan.')
  const old = say('s1', 9, `Approve the plan.${PARTS}`, `Send it.${PARTS}`)
  const plan = `#${PLAN} Approve the plan.`
  expect(go({ a: old + say('s2', 10, waits(plan)) })).toEqual([['waits'], [['Approve the plan.', true, 'a Approve the plan.']]])
  expect(go({ a: old + say('s2', 10, waits(plan)) }, { 'a|s1|approve the plan.': 11 })).toEqual([[], [['Approve the plan.', false, 'a Approve the plan.']]])
  // the same words asked again after the tick are another to-do; so is a step no list has, and one a final report left out
  const again = say('s3', 12, `Approve the plan.${PARTS}`)
  expect(go({ a: old + say('s2', 10, waits(plan)) + again }, { 'a|s1|approve the plan.': 11 })[0]).toEqual([])
  expect(go({ a: old + say('s2', 10, waits('#0123456789')) })).toEqual([[], [['#0123456789', false, 'a null']]])
  expect(go({ a: old + say('Final report', 11, waits(plan)) })).toEqual([[], [['Approve the plan.', false, 'a Approve the plan.']]])
  // but one that the report folded into a step of new words, which says so, is waited for as that step: nothing was taken off
  const folded = say('Final report', 11, waits(plan), `Approve both plans.${PARTS} Replaces: ${plan}`)
  expect(go({ a: old + folded })).toEqual([['waits'], [['Approve the plan.', true, 'a Approve both plans.']]])
  expect(go({ a: old + folded }, { 'a|Final report|approve both plans.': 12 })[0]).toEqual([])
  expect(go({ a: old + say('s2', 10, waits(plan), `Approve both plans.${PARTS} Replaces: ${plan}`) })[1]).toEqual([['Approve the plan.', true, 'a Approve the plan.']])
  expect(go({ a: old + say('Final report', 11, `${waits(plan)} Replaces: ${plan}`) })[0]).toEqual([])
  // replaced, before the line was written or since: the step that took its place, and the one in that one's
  const next = say('s3', 12, `Approve the new plan.${PARTS}`, `Approve the last plan.${PARTS}`)
  const [NEW, LAST] = [id('Approve the new plan.'), id('Approve the last plan.')]
  const taken = { 'a|s1|approve the plan.': [9, NEW] as [number, string], 'a|s3|approve the new plan.': [13, LAST] as [number, string] }
  expect(go({ a: old + say('s2', 10, waits(plan)) + next }, taken)).toEqual([['waits'], [['Approve the plan.', true, 'a Approve the last plan.']]])
  expect(go({ a: old + say('s2', 10, waits(plan)) + next }, { ...taken, 'a|s3|approve the last plan.': 14 })[0]).toEqual([])
  expect(go({ a: old + say('s2', 10, waits(plan)) + next }, { ...taken, 'a|s3|approve the new plan.': [13, PLAN] })[0]).toEqual([])
  expect(go({ a: old + say('s2', 10, waits(plan)) }, { 'a|s1|approve the plan.': [11, id('Go live.')] })[0]).toEqual([])
  // a circle holds none of them back, through another task too; one beside it does
  const circle = `Approve the plan.${PARTS} After: b#${id('Look.', 'b')} Look.`
  const back = say('b1', 9, `Look.${PARTS} After: a#${id('Go live.')} Go live.`)
  expect(go({ a: say('s1', 9, circle) + say('s2', 10, waits(plan)), b: back })).toEqual([[], [['Approve the plan.', false, 'a Approve the plan.']]])
  expect(go({ a: say('s1', 9, circle) + say('s2', 10, waits(plan)), b: say('b1', 9, `Look.${PARTS} After: a#${PLAN} x`) })[0]).toEqual(['waits'])
  // a request alone, whose state nobody knows; words, for good; the one line's own words count no more
  const forge = (state: string) => ({ forge: { version: 1, requests: { 'https://gitlab.com/g/p/-/merge_requests/12': { state, answered: NOW / 1000, asked: NOW / 1000 } } } })
  for (const [state, later] of [['open', ['waits']], ['merged', []], ['closed', []]] as const) expect(go({ a: say('s2', 10, waits('!12 is merged')) }, {}, forge(state))).toEqual([later, [['!12 is merged', later.length > 0, state]]])
  expect(go({ a: say('s2', 10, waits('!12')) })).toEqual([['waits'], [['!12', true, 'unknown']]])
  expect(go({ a: say('s2', 10, waits('!12 and the review')) }, {}, forge('merged'))).toEqual([['waits'], [['!12 and the review', true, null]]])
  const once = say('s2', 10, `Tag it once !12 is merged (optional).${PARTS} After: !12`)
  const tag = (more: object) => exportOf([parseStory('a', once, NOW) as Story], buildSnapshot([parseStory('a', once, NOW) as Story], [], new Map(), NOW), more).stories[0]?.steps[0]
  expect([tag(forge('merged'))?.later, tag({})?.later, tag(forge('merged'))?.requests]).toEqual([['optional'], ['waits', 'optional'], []])
  // what `flowkit-board after` set comes first, until the to-do's tick
  const placed = (...what: string[]) => ({ placed: new Map([[id('Go live.'), { story: 'a', what, at: at(11), by: null }]]) })
  expect(go({ a: old + say('s2', 10, waits('words')) }, {}, placed())).toEqual([[], []])
  expect(go({ a: old + say('s2', 10, waits()) }, {}, placed(`a#${id('Send it.')}`))).toEqual([['waits'], [['Send it.', true, 'a Send it.']]])
  const set = new Map([[PLAN, 5], [LAST, 5]])
  expect([...stillSet(set, ms => ms, { 'a|Final report|approve the plan.': 6, 'a|s3|approve the last plan.': 5 }).keys()]).toEqual([LAST])
})

test('the order of a task\'s steps: what a session waits for, what something waits for, the rest, then each that waits below what it waits for', () => {
  const step = (id: string, more: object = {}) => ({ key: `k${id}`, id, later: [] as string[], after: [], before: [], unlocks: null, starts: null, neededBy: null, ...more })
  const on = (...ids: string[]) => ({ later: ['waits'], after: ids.map(id => ({ words: id, open: true, step: { story: 'a', id, key: null, text: null }, request: null })) })
  const order = (...steps: ReturnType<typeof step>[]): string => [...orderOf(steps)].sort((a, b) => a[1] - b[1]).map(([key]) => key.slice(1)).join(' ')
  expect(order(step('a'), step('b', { unlocks: 'x' }), step('c', { neededBy: { session: 's', name: 'n' } }), step('d', { starts: {} }), step('e', { before: [{}] }), step('f'))).toBe('c b d e a f')
  expect(order(step('a', on('b')), step('b', on('c')), step('c', on('z')), step('d', { later: ['optional'] }), step('e'))).toBe('e c b a d')
  expect(order(step('a', on('b')), step('b', on('a')), step('c', { ticked: true }))).toBe('b a')
})

test('a task\'s session that sits at its prompt with nobody told says since when, and what it said last', () => {
  const sid = '0a1b2c3d-0000-4000-8000-0000000000aa'
  const launch = `${close('n-s1', 3 * HOUR, 'started n-s2')}> launched n-s2 · ${stamp(2 * HOUR)} · by you\n`
  const at = (msAgo: number): number => (NOW - msAgo) / 1000
  const words = 'The build runs.\n\nIt takes ten minutes.'
  const record = { session: sid, since: at(25 * MIN), at: at(5 * MIN), words }
  const said = { stoppedAt: NOW - 25 * MIN, lastWords: words }
  const nothing = { stoppedAt: null, lastWords: null }
  type Beside = NonNullable<Parameters<typeof exportOf>[2]>
  const of = (text = launch, agent: Partial<Agent> = {}, beside: Beside = {}, held: unknown = record) => {
    const story = parseStory('n', text, NOW, true) as Story
    const agents: Agent[] = [{ kind: 'interactive', status: 'idle', name: 'n-s2', sessionId: sid, pid: 7, startedAt: NOW - 2 * HOUR, ...agent }]
    const out = exportOf([story], buildSnapshot([story], agents, new Map(), NOW), { stopped: new Map([[sid, held]]), ...beside })
    const { stoppedAt, lastWords } = out.stories[0]?.sessions[0] ?? {}
    return { stoppedAt, lastWords }
  }
  expect(of()).toEqual(said)
  expect(of(launch, {}, {}, null)).toEqual(nothing) // hooks from before the release write none
  expect(of(launch, {}, {}, { ...record, since: 'yesterday' })).toEqual(nothing)
  expect(of(launch, {}, {}, { ...record, words: '' })).toEqual({ ...said, lastWords: null })
  expect(of(launch, { status: 'busy' })).toEqual(nothing) // at work
  expect(of(launch, { status: 'busy' }, { free: new Map([[sid, 1]]) })).toEqual(said) // which only keeps a watch
  expect(of(launch, { status: 'waiting', waitingFor: 'input needed' })).toEqual(nothing) // it asks: needs you already
  // closed: since its launch, in a process of before too; a close of its name before the launch is an earlier session's
  const closed = `${launch}${close('n-s2', HOUR, 'none')}`
  expect(of(closed)).toEqual(nothing)
  expect(of(closed, { startedAt: NOW - 10 * MIN })).toEqual(nothing)
  expect(of(`${close('n-s2', 3 * HOUR, 'none')}${launch}`)).toEqual(said)
  // something else says it: a to-do it waits for, a limit, a refused command
  const need = `${launch}> need n-s2 · ${stamp(HOUR)} · ${sid} · Tap Allow on the phone\n`
  expect(of(need)).toEqual(nothing)
  expect(of(need, {}, { ticks: { 'n|n-s2|tap allow on the phone': true } })).toEqual(said)
  const limit = { record: { pid: 7, at: at(MIN), kind: 'rate_limit' }, pid: 7, isWaiterAlive: false, account: undefined }
  expect(of(launch, {}, { retries: new Map([[sid, limit]]) })).toEqual(nothing)
  expect(of(launch, {}, { refusals: new Map([[sid, { record: { pid: 7, since: at(MIN), tool: 'Bash', command: 'x' }, pid: 7 }]]) })).toEqual(nothing)
  // a reporter waits for closes, and a session of no task has no such field
  expect(of(launch, { name: 'n-report' })).toEqual(nothing)
  const loose = exportOf([], buildSnapshot([], [{ kind: 'interactive', status: 'idle', name: 'x', sessionId: sid }], new Map(), NOW), { stopped: new Map([[sid, record]]) }).loose[0]
  expect(loose !== undefined && 'stoppedAt' in loose).toBe(false)
})

test('a to-do a running session waits for says who waits: while it is open, that session is live and no close of it stands below', () => {
  const sid = '0a1b2c3d-0000-4000-8000-0000000000aa'
  const need = `> need n-s2 · ${stamp(HOUR)} · ${sid} · Tap Allow on the phone What happened: a. Why you: b. What to do: c. What to expect: d.\n`
  const text = `${close('n-s1', 3 * HOUR, 'started n-s2')}> launched n-s2 · ${stamp(2 * HOUR)} · by you\n${need}`
  const live: Agent[] = [{ kind: 'interactive', status: 'idle', name: 'n-s2', sessionId: sid, startedAt: NOW - 2 * HOUR }]
  const of = (body: string, agents: Agent[], ticks?: Record<string, true>) => {
    const story = parseStory('n', body, NOW) as Story
    const out = exportOf([story], buildSnapshot([story], agents, new Map(), NOW), ticks === undefined ? {} : { ticks }).stories[0]
    return out?.steps.map(s => [s.key, s.from, s.origin.name, s.origin.kind, s.neededBy])
  }
  const key = 'n|n-s2|tap allow on the phone'
  expect(of(text, live)).toEqual([[key, 'n-s2', 'n-s2', 'session', { session: sid, name: 'n-s2' }]])
  // a need is no section: nothing closed, and the story's last close is still the one above it
  expect(parseStory('n', text, NOW)?.sections.map(s => s.name)).toEqual(['n-s1'])
  expect(parseStory('n', text, NOW)?.needs).toEqual([{ name: 'n-s2', session: sid, at: NOW - HOUR, text: 'Tap Allow on the phone What happened: a. Why you: b. What to do: c. What to expect: d.', after: 1 }])
  expect(of(text, [])?.[0]?.[4]).toBeNull() // its session is gone: a to-do like any other
  expect(of(text, live, { [key]: true })?.[0]?.[4]).toBeNull() // ticked
  // its session closed below the need: the step stays, nobody waits; the close that lists the words again is the same step
  const closed = of(`${text}${close('n-s2', MIN, 'none')}`, live)
  expect(closed).toEqual([[key, 'n-s2', 'n-s2', 'session', null]])
  const again = of(`${text}${close('n-s2', MIN, 'none', 'FOR ME\n1. Tap Allow on the phone\n   What happened: a.\n   Why you: b.\n   What to do: c.\n   What to expect: d.\n')}`, live)
  expect(again).toEqual([[key, 'n-s2', 'n-s2', 'session', null]])
  // a file with a need alone is a story for every reader, and the need's link is no section's
  expect(parseStory('n', need, NOW)?.sections).toEqual([])
  expect(parseStory('n', `${close('n-s1', 3 * HOUR, 'none')}> need n-s2 · ${stamp(HOUR)} · ${sid} · Approve https://gitlab.com/g/p/-/merge_requests/7 What to do: c.\n`, NOW)?.sections[0]?.links).toEqual([])
})

// A close that saves `<story>-s2` behind its one step, and the entry handoff keeps of it.
const PARTS = '\n   What happened: the plan is written.\n   Why you: it is yours to decide.\n   What to do: read it.\n   What to expect: ten minutes; the next slice starts.'
const saving = (name: string, body = '') =>
  parseStory(name, `${close(`${name}-s1`, 5 * HOUR, `pending ${name}-s2`, `FOR ME\n1. Approve the plan.${PARTS}\n   Starts: ${name}-s2\n`)}${body}`, NOW - HOUR) as Story
const saved = (name: string, more: Record<string, unknown> = {}) =>
  waitingOf(`${name}.json`, JSON.stringify({ name, story: name.replace(/-s\d+$/, ''), workspace: 'default', repo: '/w/app', prompt: `/p/${name}.md`, kind: 'implementation', model: 'opus', effort: 'xhigh', why: 'your approval', by: `${name}-by`, at: NOW / 1000 - 7200, ...more })) as Waiting

test('a step that holds a saved session says so in the export while that session waits for it and the step is open', () => {
  const key = 'plan|plan-s1|approve the plan.'
  const of = (stories: Story[], waiting: Waiting[], agents: Agent[] = [], ticks: Record<string, true> = {}) => {
    const out = exportOf(stories, buildSnapshot(stories, agents, new Map(), NOW), { waiting, ticks })
    return [out.stories.map(c => c.steps.map(s => s.starts)), out.needsYou.map(n => [n.text, n.starts])]
  }
  const plan = saving('plan')
  const held = { name: 'plan-s2', kind: 'implementation', model: 'opus', effort: 'xhigh', confirm: null, savedAt: NOW - 2 * HOUR }
  const asks = (step: string | null) => [['launch pending: plan-s2', [{ name: 'plan-s2', step }]]]
  expect(of([plan], [saved('plan-s2')])).toEqual([[[held]], asks(key)])
  // an effort above xhigh names what --confirm carries, also with no model; what the close did not pick is null
  expect(of([plan], [saved('plan-s2', { effort: 'max' })])[0]).toEqual([[{ ...held, effort: 'max', confirm: 'opus/max' }]])
  expect(of([plan], [saved('plan-s2', { effort: 'max', model: null, kind: null, at: null })])[0]).toEqual([
    [{ ...held, kind: null, model: null, effort: 'max', confirm: '/max', savedAt: null }],
  ])
  expect(of([plan], [saved('plan-s2', { model: null, effort: null })])[0]).toEqual([[{ ...held, model: null, effort: null }]])
  // no entry, one of another story, a live session of its name, a ticked step: none, and the to-do needs you as before
  expect(of([plan], [])).toEqual([[[null]], asks(null)])
  expect(of([plan], [saved('plan-s2', { story: 'other' }), saved('plan-s3')])).toEqual([[[null]], asks(null)])
  expect(of([plan], [saved('plan-s2')], [{ kind: 'interactive', status: 'idle', name: 'plan-s2', sessionId: 'x' }])[0]).toEqual([[null]])
  expect(of([plan], [saved('plan-s2')], [{ kind: 'background', state: 'done', name: 'plan-s2', sessionId: 'x' }])[0]).toEqual([[held]])
  expect(of([plan], [saved('plan-s2')], [], { [key]: true })).toEqual([[[null]], asks(null)])
  // a later section hides the start from the last close, not from the step
  expect(of([saving('plan', close('cut', HOUR, 'none'))], [saved('plan-s2')])).toEqual([[[held]], []])
  // a final report's copy without the line holds what the section before it names, a number at its start aside
  const report = (step: string): string => `## Final report · ${stamp(HOUR)}\nDONE\n- all of it\n\nFOR ME\n1. ${step}${PARTS}\n`
  expect(of([saving('plan', report('2. Approve the plan.'))], [saved('plan-s2')])[0]).toEqual([[held]])
  expect(of([saving('plan', report('Approve the new plan.'))], [saved('plan-s2')])[0]).toEqual([[null]])
  // two open steps that name one session: both hold it, and the item names the newest
  const twice = saving('plan', close('plan-s3', HOUR, 'pending plan-s2, plan-s4', `FOR ME\n1. Say which day.${PARTS}\n   Starts: plan-s2\n`))
  expect(of([twice], [saved('plan-s2')])).toEqual([
    [[held, held]],
    [['launch pending: plan-s2, plan-s4', [{ name: 'plan-s2', step: 'plan|plan-s3|say which day.' }, { name: 'plan-s4', step: null }]]],
  ])
})

test('an entry of a saved session is read as handoff reads it: by its file\'s name, with text where text belongs', () => {
  expect(saved('plan-s2')).toEqual({ name: 'plan-s2', story: 'plan', prompt: '/p/plan-s2.md', kind: 'implementation', model: 'opus', effort: 'xhigh', savedAt: NOW - 2 * HOUR })
  expect(waitingOf('a.json', '{"name": "a", "prompt": "/p/a.md"}')).toEqual({ name: 'a', story: null, prompt: '/p/a.md', kind: null, model: null, effort: null, savedAt: null })
  for (const text of [undefined, '', '[]', 'null', '{"name": "b", "prompt": "/p/a.md"}', '{"name": "a"}', '{"name": "a", "prompt": 3}', '{"name": "a", "prompt": "/p/a.md", "repo": 5}']) {
    expect([text, waitingOf('a.json', text)]).toEqual([text, null])
  }
})

test('who made a story is who its first `> launched` line says launched it, as handoff reads it', () => {
  for (const { case: what, story, creator } of launchedBy) {
    expect([what, parseStory('x', story, 0, true)?.creator ?? null]).toEqual([what, creator])
  }
  // the export carries it on every story, null where nobody is named
  const made = parseStory('made', launchedBy[0]?.story ?? '', NOW, true)
  const all = [made, ...stories()].filter((s): s is Story => s !== undefined)
  const out = exportOf(all, buildSnapshot(all, [], new Map(), NOW)).stories
  expect(out.find(s => s.story === 'made')?.creator).toEqual(launchedBy[0]?.creator)
  expect(out.filter(s => s.story !== 'made').every(s => s.creator === null)).toBe(true)
})

test('a session a `> launched` line names is its task\'s while it runs, as handoff reads it (fixtures/launched-runs.ts)', () => {
  const at = (stamp: string): number => new Date(`${stamp.replace(' ', 'T')}:00`).getTime()
  for (const { case: what, story, other, sessions, at: now, state, listed } of launchedRuns) {
    const all = [parseStory('t', story, at(now), true), other === null ? undefined : parseStory('o', other, at(now), true)].filter(
      (s): s is Story => s !== undefined,
    )
    const agents: Agent[] = Object.entries(sessions).map(([name, status]) =>
      status === 'ended' ? { kind: 'background', state: 'done', name, sessionId: `${name}-id` } : { kind: 'interactive', status, name, sessionId: `${name}-id` },
    )
    const card = buildSnapshot(all, agents, new Map(), at(now)).cards.find(c => c.story === 't')
    expect([what, card?.state, card?.chips.map(c => c.name)]).toEqual([what, state, listed])
  }
})

test('every `Next:` line of a close counts for its own kind, and the card\'s next gives them all', () => {
  const of = (text: string, agents: Agent[] = []) => {
    const story = parseStory('st', text, NOW)
    const all = story === undefined ? [] : [story]
    const out = exportOf(all, buildSnapshot(all, agents, new Map(), NOW)).stories[0]
    return [out?.state, out?.why, out?.next, out?.members]
  }
  const two = (next: string, more: string) => close('st-s1', 2 * HOUR, `${next}\nNext: ${more}`)
  expect(parseStory('st', two('started st-s2', 'watching app!7'), NOW)?.sections[0]?.nexts.map(n => [n.kind, n.names])).toEqual([
    ['started', ['st-s2']],
    ['watching', ['app!7']],
  ])
  expect(parseStory('st', two('started st-s2', 'watching app!7'), NOW)?.sections[0]?.next.kind).toBe('watching')
  expect(of(two('started st-s2', 'watching app!7'))).toEqual(['stalled', 'st-s2: no session, no close', 'started st-s2; watching app!7', ['st-report', 'st-s1', 'st-s2', 'app!7']])
  expect(of(two('queued st-s2', 'queued st-s3'))).toEqual(['running', 'queued: st-s2, st-s3, launches when a slot frees', 'queued st-s2; queued st-s3', ['st-report', 'st-s1', 'st-s2', 'st-s3']])
  expect(of(two('pending st-s2', 'pending st-s3')).slice(0, 2)).toEqual(['needs-you', 'launch pending: st-s2, st-s3'])
  expect(of(two('his word on the copy', 'none')).slice(0, 2)).toEqual(['needs-you', 'next: his word on the copy'])
  // a session the first of two lines started is the story's, not a session of no task
  const run: Agent = { kind: 'interactive', status: 'busy', name: 'st-s2', sessionId: 'st-s2-id' }
  const snap = buildSnapshot([parseStory('st', two('started st-s2', 'watching app!7'), NOW) as Story], [run], new Map(), NOW)
  expect([snap.cards[0]?.state, snap.cards[0]?.chips.map(c => c.name), snap.loose]).toEqual(['running', ['st-s2'], []])
})

test('a line told to a session and a stop are no part of a section, their links none of its own', () => {
  const text = [
    '## a-s1 · 2026-12-01 10:00',
    'Next: none',
    '',
    'FOR ME',
    '1. Merge it.',
    '> told a-s2 · 2026-12-01 10:05 · see https://gitlab.com/g/p/-/merge_requests/12 too',
    '> stopped a-s2 · 2026-12-01 10:06',
    '> told you: https://gitlab.com/g/p/-/merge_requests/13',
    '',
  ].join('\n')
  const story = parseStory('a', text, 0)
  // a quoted line that only begins with the word is the section's own, its link too
  expect([story?.sections[0]?.links, story?.sections[0]?.forMe]).toEqual([['https://gitlab.com/g/p/-/merge_requests/13'], ['Merge it.']])
})

test('a hand-over line is no part of a section and takes no link; its window runs down to the next one', () => {
  const text = [
    '# h',
    '## h-s1 · 2026-12-01 09:00',
    'Next: none',
    '',
    'FOR ME',
    '1. Merge it.',
    '> handover 0123abcd · h-s2 · 2026-12-01 10:00',
    '> launched h-s2 · 2026-12-01 10:00 · by you',
    '## h-s2 · 2026-12-01 11:00',
    'Next: watching app!7',
    'MR: https://gitlab.com/g/p/-/merge_requests/7',
    '> handover 4567cdef · into · 2026-12-01 12:00',
    '> handover 89abcdef · into · 2026-12-01 12:00 · https://gitlab.com/g/p/-/merge_requests/8',
    '',
  ].join('\n')
  const story = parseStory('h', text, 0)
  // a line of another shape is the section's own, its link too
  expect(story?.sections.map(s => [s.name, s.forMe, s.links])).toEqual([
    ['h-s1', ['Merge it.'], []],
    ['h-s2', [], ['https://gitlab.com/g/p/-/merge_requests/7', 'https://gitlab.com/g/p/-/merge_requests/8']],
  ])
  const at = (h: number): number => new Date(2026, 11, 1, h, 0).getTime()
  expect(windowsOf('h', text, 0).map(w => ({ ...w, sections: w.sections.map(s => s.name) }))).toEqual([
    { id: '0123abcd', story: 'h', how: 'launch', name: 'h-s2', at: at(10), until: at(12), startedAt: at(10), sections: ['h-s2'], launched: ['h-s2'], discarded: [] },
    { id: '4567cdef', story: 'h', how: 'into', name: null, at: at(12), until: null, startedAt: at(12), sections: [], launched: [], discarded: [] },
  ])
  expect(windowsOf('h', '# h\n## h-s1 · 2026-12-01 09:00\nNext: none\n', 0)).toEqual([])
  expect(handedOf('{"id":"0123abcd","at":1,"session":"s","name":"","text":"go"}\n{"id":"0123ABCD","at":1,"text":"x"}\n{"id":"4567cdef","at":1.5,"text":"x"}\nnot json\nnull\n')).toEqual([
    { id: '0123abcd', at: 1, session: 's', name: null, workspace: null, text: 'go', about: [] },
  ])
  // the tasks and steps it was filed under, an entry of another shape passed over
  const about = [{ story: 'h', step: '0123456789' }, { story: 'b', step: null }, { step: 'x' }, 'h', null, { story: 'c' }]
  expect(handedOf(JSON.stringify({ id: '0123abcd', at: 1, text: 'go', about }))[0]?.about).toEqual([
    { story: 'h', step: '0123456789' },
    { story: 'b', step: null },
    { story: 'c', step: null },
  ])
})

test("a story's thread is its questions as last filed, each with every reply by its time", () => {
  const line = (kind: string, id: string, at: number, more: Record<string, unknown> = {}) => JSON.stringify({ kind, id, at, text: `${kind} ${id} ${at}`, name: 'coord', session: 'c0', filed: at + 5, ...more })
  const thread = threadOf(
    [
      line('question', 'aaaaaaa1', 100, { steps: ['0123456789'], via: 'hand', by: null }),
      line('reply', 'aaaaaaa1', 300),
      line('question', 'aaaaaaa2', 50, { steps: [], via: 'ask', by: 'x-s1', name: 'sonnet', session: null }),
      line('reply', 'aaaaaaa1', 200, { name: null }),
      line('reply', 'aaaaaaa1', 300), // copied in again
      line('question', 'aaaaaaa3', 400, { steps: [] }),
      line('reply', 'aaaaaaa3', 900),
      line('unfiled', 'aaaaaaa3', 0, { at: undefined, text: undefined, filed: 1000 }),
      line('question', 'aaaaaaa1', 100, { steps: [], via: 'hand', by: null }),
      line('reply', 'aaaaaaa9', 500), // of no question
      '{"kind": "question"}',
      'not json',
      '',
    ].join('\n'),
  )
  const reply = (at: number, name: string | null = 'coord') => ({ at, text: `reply aaaaaaa1 ${at}`, name, session: 'c0' })
  expect(thread).toEqual({
    questions: [
      { id: 'aaaaaaa2', at: 50, text: 'question aaaaaaa2 50', name: 'sonnet', session: null, steps: [], via: 'ask', by: 'x-s1', replies: [] },
      { id: 'aaaaaaa1', at: 100, text: 'question aaaaaaa1 100', name: 'coord', session: 'c0', steps: [], via: 'hand', by: null, replies: [reply(200, null), reply(300)] },
    ],
    lastAt: 1000, // the file's newest line, whatever it is
    lastReplyAt: 300, // of a question filed here now
  })
  expect(threadOf(undefined)).toEqual({ questions: [], lastAt: null, lastReplyAt: null })
  const all = stories()
  const shown = exportOf(all, snap(), { threads: new Map([['chain', thread]]) }).stories
  expect([shown.find(s => s.story === 'chain')?.thread, shown.find(s => s.story !== 'chain')?.thread]).toEqual([
    { questions: 2, lastAt: 1000, lastReplyAt: 300 },
    { questions: 0, lastAt: null, lastReplyAt: null },
  ])
  // the line it leaves in the story file is no part of a section, and no step of it
  const story = parseStory('h', `# h\n## h-s1 · 2026-12-01 09:00\nNext: none\nFOR ME\n1. Merge it.\n${questionNote('0123abcd', NOW)}\n   Once green.\n`, 0)
  expect(story?.sections.map(s => [s.name, s.forMe])).toEqual([['h-s1', ['Merge it. Once green.']]])
})

test('a close with a title in front of its session\'s name is that session\'s, and a hand-over\'s window holds it, as handoff reads them', () => {
  for (const { case: what, story, sections, windows } of handoverWindows) {
    expect([what, parseStory('a', story, 0)?.sections.map(s => s.name)]).toEqual([what, sections])
    expect([what, windowsOf('a', story, 0).map(w => ({ id: w.id, name: w.name, sections: w.sections.map(s => s.name), links: [...new Set(w.sections.flatMap(s => s.links))] }))]).toEqual([what, windows])
  }
})

const MRS = 'https://gitlab.com/g/p/-/merge_requests'
const handOver = (id: string, how: string, hAgo: number): string => `> handover ${id} · ${how} · ${stamp(hAgo * HOUR)}\n`
// One story per state a target can be in, each the target of its own hand-over, and the export of them.
const HANDED: Record<string, string> = {
  queued: `# queued\n${handOver('aaaaaaa1', 'queued-s1', 5)}> queued queued-s1 · ${stamp(5 * HOUR)} · slots 3/3\n`,
  working: `# working\n${handOver('aaaaaaa2', 'working-s1', 5)}> launched working-s1 · ${stamp(5 * HOUR)} · by you\n`,
  ended: `# ended\n${handOver('aaaaaaa3', 'ended-s1', 5)}> launched ended-s1 · ${stamp(5 * HOUR)} · by you\n`,
  asks: `# asks\n${handOver('aaaaaaa4', 'asks-s1', 5)}> launched asks-s1 · ${stamp(5 * HOUR)} · by you\n`,
  step: `# step\n${handOver('aaaaaaa5', 'step-s1', 5)}${close('step-s1', 4 * HOUR, 'none', 'FOR ME\n1. Run the migration.\n')}`,
  open: `# open\n${handOver('aaaaaaa6', 'open-s1', 5)}${close('open-s1', 4 * HOUR, 'none', `MR: ${MRS}/6\n`)}`,
  merged: `# merged\n${handOver('aaaaaaa7', 'merged-s1', 5)}${close('merged-s1', 4 * HOUR, 'watching app!7', `MR: ${MRS}/7\n`)}`,
  done: `# done\n${handOver('aaaaaaa8', 'done-s1', 5)}${close('done-s1', 4 * HOUR, 'none')}`,
  other: `# other\n${handOver('aaaaaaa9', 'other-s1', 5)}${close('other-s1', 4 * HOUR, 'his word on the copy')}`,
  into: `# into\n${close('into-s1', 6 * HOUR, 'started into-s2')}${handOver('aaaaaab1', 'into', 5)}`,
}
const handedExport = (beside: Parameters<typeof exportOf>[2] = {}, texts = HANDED, agents: Agent[] = []) => {
  const all = Object.entries(texts).flatMap(([name, text]) => parseStory(name, text, NOW - HOUR, true) ?? [])
  const run = (name: string, status: string): Agent => ({ kind: 'interactive', status, name, sessionId: `${name}-id`, startedAt: NOW - 5 * HOUR })
  const live = [run('working-s1', 'busy'), run('asks-s1', 'waiting'), run('into-s2', 'idle'), ...agents]
  const ids = Object.values(texts).flatMap(text => [...text.matchAll(/^> handover (\S+)/gm)].map(m => m[1] ?? ''))
  const handed = [...new Set(ids), 'bbbbbbb1'].map((id, n) => ({ id, at: NOW - 6 * HOUR + n * MIN, session: 'c0', name: 'coord', workspace: 'default', text: `work ${id}` }))
  const first = STATUS.queue[0] as CapacityStatus['queue'][number]
  const status = {
    ...STATUS,
    queue: [{ ...first, id: 31, name: 'queued-s1', story: 'queued', by: 'coord (c0)', eta: 1786700200, place: 2 }, { ...first, id: 32, by: 'watch', group: 'watch' }],
    watches: [{ ...(STATUS.watches[0] as CapacityStatus['watches'][number]), name: 'app!7', story: 'merged', phase: 'target', url: `${MRS}/7` }],
  }
  const windows = Object.entries(texts).flatMap(([name, text]) => windowsOf(name, text, NOW - HOUR))
  return exportOf(all, buildSnapshot(all, live, new Map(), NOW), { status, handed, windows, ...beside }).handovers
}

test('each target\'s state is worked out from its window, and a hand-over with none is sent', () => {
  const out = handedExport()
  expect(out.map(h => [h.id, h.state])).toEqual([
    ['aaaaaaa1', 'queued'],
    ['aaaaaaa2', 'working'],
    ['aaaaaaa3', 'ended'],
    ['aaaaaaa4', 'needs-you'],
    ['aaaaaaa5', 'needs-you'],
    ['aaaaaaa6', 'open'],
    ['aaaaaaa7', 'merged'],
    ['aaaaaaa9', 'needs-you'],
    ['aaaaaab1', 'working'],
    ['bbbbbbb1', 'sent'],
    ['aaaaaaa8', 'done'],
  ])
  // its launch waits second in the drain's order, behind a watch's launch
  expect(out[0]).toEqual({
    id: 'aaaaaaa1',
    at: NOW - 6 * HOUR,
    session: 'c0',
    name: 'coord',
    workspace: 'default',
    text: 'work aaaaaaa1',
    state: 'queued',
    doneAt: null,
    targets: [
      { story: 'queued', at: NOW - 5 * HOUR, how: 'launch', name: 'queued-s1', askedBy: null, state: 'queued', queuePlace: 2, eta: 1786700200000, requests: [], outputs: [], closedAt: null, needs: { steps: [], sessions: [] } },
    ],
    about: [],
    reply: null,
    replies: [],
  })
  // entry 34: a reply makes a hand-over with no launch answered, listed with the done ones; one with a launch keeps its state
  const replies = repliesOf(
    [
      JSON.stringify({ id: 'bbbbbbb1', at: NOW - HOUR, session: 'c0', text: 'Nothing to start: !5 merged.' }),
      JSON.stringify({ id: 'bbbbbbb1', at: NOW, session: 'c0', text: 'a second line of an id' }),
      JSON.stringify({ id: 'aaaaaaa1', at: NOW - 5 * HOUR, session: 'c0', text: 'x'.repeat(4100) }),
      'not json',
    ].join('\n'),
  )
  const answered = handedExport({ replies })
  expect(answered.slice(-2).map(h => [h.id, h.state, h.doneAt, h.reply?.text])).toEqual([
    ['aaaaaaa8', 'done', NOW - 4 * HOUR, undefined],
    ['bbbbbbb1', 'answered', NOW - HOUR, 'Nothing to start: !5 merged.'],
  ])
  expect([answered[0]?.state, answered[0]?.reply?.text.length, answered[0]?.reply?.text.endsWith('…')]).toEqual(['queued', 4000, true])
  // every reply of it, by its time, with all its turn said where the line has that; the one above stays the turn's last text
  const lines = [
    { id: 'bbbbbbb1', at: NOW, text: 'And !6 too.' },
    { id: 'bbbbbbb1', at: NOW - HOUR, text: '!5 merged.', whole: 'Looking.\n\n!5 merged.' },
    { id: 'aaaaaaa1', at: NOW, text: 'x', whole: 'y'.repeat(4100) },
  ].map(r => JSON.stringify(r)).join('\n')
  const every = handedExport({ replies: repliesOf(lines), everyReply: everyReplyOf(lines) })
  expect(every.find(h => h.id === 'bbbbbbb1')).toMatchObject({
    reply: { text: 'And !6 too.', at: NOW },
    replies: [{ text: 'Looking.\n\n!5 merged.', at: NOW - HOUR }, { text: 'And !6 too.', at: NOW }],
  })
  expect(every.find(h => h.id === 'aaaaaaa1')?.replies.map(r => [r.text.length, r.text.endsWith('…')])).toEqual([[4000, true]])
  // a line another session added with `flowkit-session reply` before the session that was asked answered is no `reply` of
  // it once that session's own stands; with no line of its own, or no session known, the first line counts as before
  const mixed = ['c9:Looking into it.', 'c0:!5 merged.', 'c0:And !6 too.'].map((said, n) => JSON.stringify({ id: 'bbbbbbb1', at: NOW + n, session: said.split(':')[0], text: said.split(':')[1] })).join('\n')
  const to = (session: string | null) => repliesOf(mixed, new Map([['bbbbbbb1', session]])).get('bbbbbbb1')
  expect([to('c0'), to('c5'), to(null), repliesOf(mixed).get('bbbbbbb1')]).toEqual([
    { text: '!5 merged.', at: NOW + 1 },
    { text: 'Looking into it.', at: NOW },
    { text: 'Looking into it.', at: NOW },
    { text: 'Looking into it.', at: NOW },
  ])
  expect(out.find(h => h.id === 'aaaaaaa6')?.targets[0]?.requests.map(r => [r.url, r.state])).toEqual([[`${MRS}/6`, 'unknown']])
  expect(out.find(h => h.id === 'aaaaaaa7')?.targets[0]?.requests.map(r => [r.url, r.state, r.seenBy])).toEqual([[`${MRS}/7`, 'merged', 'app!7']])
  expect(out.find(h => h.id === 'aaaaaab1')?.targets[0]).toMatchObject({ how: 'into', name: null, closedAt: null })
  expect(out.find(h => h.id === 'aaaaaaa8')).toMatchObject({ state: 'done', doneAt: NOW - 4 * HOUR, targets: [{ closedAt: NOW - 4 * HOUR }] })
  // the step ticked, its target is done; with no agents known, a launch nothing shows is not taken for ended
  const key = stepsOf(parseStory('step', HANDED.step ?? '', NOW) as Story)[0]?.key ?? ''
  expect(handedExport({ ticks: { [key]: true } }).find(h => h.id === 'aaaaaaa5')?.state).toBe('done')
  const all = Object.entries(HANDED).flatMap(([name, text]) => parseStory(name, text, NOW - HOUR, true) ?? [])
  const windows = Object.entries(HANDED).flatMap(([name, text]) => windowsOf(name, text, NOW - HOUR))
  const handed = [{ id: 'aaaaaaa3', at: NOW - HOUR, session: null, name: null, workspace: 'nowhere', text: 'x' }]
  expect(exportOf(all, buildSnapshot(all, undefined, new Map(), NOW), { handed, windows }).handovers.map(h => [h.state, h.workspace])).toEqual([['working', 'default']])
})

test('a target says what holds it at needs-you: its open steps, the step that holds a start, and who asks', () => {
  const texts = {
    two: `# two\n${handOver('00000020', 'two-s1', 5)}${close('two-s1', 4 * HOUR, 'none', 'FOR ME\n1. Run the migration.\n2. Say which name stays.\n')}${close('two-s0', 3 * HOUR, 'none', 'FOR ME\n1. A later step.\n')}`,
    asks: `# asks\n${handOver('00000021', 'asks-s1', 5)}> launched asks-s1 · ${stamp(5 * HOUR)} · by you\n`,
    into: `# into\n${close('into-s1', 6 * HOUR, 'started into-s2')}${handOver('00000022', 'into', 5)}`,
    // the close above the hand-over wrote the step that holds the start this window's close left
    held: `# held\n${close('held-s1', 6 * HOUR, 'none', 'FOR ME\n1. Approve the plan.\n   Why you: it is yours.\n   What to expect: the slice starts.\n   Starts: held-s3\n2. An older step.\n')}${handOver('00000023', 'held-s2', 5)}${close('held-s2', 4 * HOUR, 'pending held-s3')}`,
    words: `# words\n${handOver('00000024', 'words-s1', 5)}${close('words-s1', 4 * HOUR, 'his word on the copy')}`,
    bare: `# bare\n${handOver('00000025', 'bare-s1', 5)}${close('bare-s1', 4 * HOUR, 'pending bare-s2')}`,
    done: `# done\n${handOver('00000026', 'done-s1', 5)}${close('done-s1', 4 * HOUR, 'none')}`,
  }
  const start = waitingOf('held-s3.json', JSON.stringify({ name: 'held-s3', story: 'held', prompt: '/p/held-s3.md' })) as Waiting
  const of = (more: Parameters<typeof handedExport>[0] = {}) =>
    Object.fromEntries(handedExport({ waiting: [start], ...more }, texts).flatMap(h => h.targets.map(t => [t.story, [t.state, t.needs.steps, t.needs.sessions]])))
  const keys = ['two|two-s1|run the migration.', 'two|two-s1|say which name stays.']
  expect(of()).toEqual({
    two: ['needs-you', ['two|two-s0|a later step.', ...keys], []],
    asks: ['needs-you', [], ['asks-s1-id']],
    into: ['working', [], []],
    held: ['needs-you', ['held|held-s1|approve the plan.'], []],
    // nothing to name: words of its own after Next:, a start no open step holds
    words: ['needs-you', [], []],
    bare: ['needs-you', [], []],
    done: ['done', [], []],
  })
  const first = of({ ticks: { [keys[0] ?? '']: true, 'two|two-s0|a later step.': true, 'held|held-s1|approve the plan.': true } })
  expect([first.two, first.held]).toEqual([['needs-you', [keys[1]], []], ['needs-you', [], []]])
  // a question in the answer channel counts as its session's
  const asked = [{ contract: 1, nonce: 'n1', session_id: 'into-s2-id', started: NOW / 1000 - 60, said: 'Which?' }]
  expect(of({ asked }).into).toEqual(['needs-you', [], ['into-s2-id']])
})

test('a launch marked as a person\'s request: its chain by names alone, the steps it listed, the tests of its requests, its queue and asks', () => {
  expect([whoOf('Dana, Slack'), whoOf(' Sam '), whoOf('Dana, Slack, DM'), whoOf('Sam,')]).toEqual([
    { name: 'Dana', where: 'Slack' },
    { name: 'Sam', where: null },
    { name: 'Dana', where: 'Slack, DM' },
    { name: 'Sam', where: null },
  ])
  const text = [
    '# ask',
    handOver('cccccc01', 'ask-s1', 6).trimEnd(),
    `> asked ask-s1 · ${stamp(6 * HOUR)} · Dana, Slack`,
    `> launched ask-s1 · ${stamp(6 * HOUR)} · by you`,
    `> launched side-s1 · ${stamp(6 * HOUR)} · by you`,
    close('ask-s1', 5 * HOUR, 'started ask-s2', `FOR ME\n1. Approve the copy: ${MRS}/94\n   What happened: the copy is in.\n`),
    // a parallel chain, not asked, writes between the chain's sections
    close('side-s1', 4.5 * HOUR, 'queued side-s2', `FOR ME\n1. Review the side change: ${MRS}/95\n`),
    close('ask-s2', 4 * HOUR, 'queued ask-s3', `FOR ME\n1. approve the  copy: ${MRS}/94\n   What happened: reworded.\n2. Send Sam the copy question (message to Sam)\n`),
    // a mark with no comma, of a launch with no close yet
    `> asked late-s1 · ${stamp(HOUR)} · Sam`,
    `> launched late-s1 · ${stamp(HOUR)} · by you`,
  ].join('\n')
  const all = [parseStory('ask', text, NOW - HOUR, true) as Story]
  expect(all[0]?.asks?.map(m => [m.launch, m.name, m.where, m.after])).toEqual([
    ['ask-s1', 'Dana', 'Slack', 0],
    ['late-s1', 'Sam', null, 3],
  ])
  expect(all[0]?.sections.flatMap(s => s.links)).toEqual([`${MRS}/94`, `${MRS}/95`, `${MRS}/94`])
  const first = STATUS.queue[0] as CapacityStatus['queue'][number]
  const status = { ...STATUS, queue: [{ ...first, id: 41, name: 'ask-s3', story: 'ask', asked: null }, { ...first, id: 42, name: 'side-s2', story: 'ask', asked: null }] }
  const queues = [{ name: 'ask', tests: parseTests(`ask-s1 copy · ${MRS}/94 · Pixel 8 · ready\nside-s1 change · !95 · Pixel 8 · ready\nask-s2 old · !80 · Pixel 8 · testing\n`) }]
  const windows = windowsOf('ask', text, NOW - HOUR)
  const handed = [{ id: 'cccccc01', at: NOW - 6 * HOUR, session: 'c0', name: 'coord', workspace: 'default', text: 'from Dana' }]
  const build = (ticks: Record<string, true>) => exportOf(all, buildSnapshot(all, [], new Map(), NOW), { status, queues, windows, handed, ticks })
  const out = build({})
  const story = out.stories[0]
  expect(story?.steps.map(s => [s.text.split(':')[0], s.askedBy])).toEqual([
    ['approve the  copy', { name: 'Dana', where: 'Slack' }],
    ['Send Sam the copy question (message to Sam)', { name: 'Dana', where: 'Slack' }],
    ['Review the side change', null],
  ])
  expect(out.testQueues[0]?.tests.map(t => [t.item, t.askedBy])).toEqual([
    ['ask-s1 copy', { name: 'Dana', where: 'Slack' }],
    ['side-s1 change', null],
    ['ask-s2 old', null],
  ])
  expect(out.capacity?.queue.map(q => [q.name, q.askedBy])).toEqual([
    ['ask-s3', { name: 'Dana', where: 'Slack' }],
    ['side-s2', null],
  ])
  expect(out.handovers[0]?.targets.map(t => [t.name, t.askedBy])).toEqual([['ask-s1', { name: 'Dana', where: 'Slack' }]])
  // what waits on you carries the person its session's chain works for: none without a mark, a name or a story
  const waits: Agent[] = ['late-s1', 'side-s1'].map((name, n) => ({ kind: 'interactive', status: 'waiting', name, sessionId: `s${n}`, waitingFor: 'permission prompt' }))
  const parked = [{ story: 'ask', line: 'Trust this folder?' }]
  const servers = { ...status, queue: [{ ...first, id: 43, name: 'ask-s3', story: 'ask', asked: null, waits: 'server' }] }
  expect(exportOf(all, buildSnapshot(all, waits, new Map(), NOW, [], parked), { status: servers, parked }).needsYou.map(n => [n.kind, n.name, n.askedBy])).toEqual([
    ['prompt', 'late-s1', { name: 'Sam', where: null }],
    ['prompt', 'side-s1', null],
    ['parked', null, null],
    ['launch', 'ask-s3', { name: 'Dana', where: 'Slack' }],
  ])
  expect(story?.asks).toEqual([
    { launch: 'late-s1', at: NOW - HOUR, name: 'Sam', where: null, state: 'ended' },
    { launch: 'ask-s1', at: NOW - 6 * HOUR, name: 'Dana', where: 'Slack', state: 'needs-you' },
  ])
  // a ticked step carries no mark; with every step of the chain ticked, its ask waits on its queued launch
  const keys = Object.fromEntries((story?.steps ?? []).map(s => [s.key, true as const]))
  const ticked = build(keys).stories[0]
  expect(ticked?.steps.map(s => s.askedBy)).toEqual([null, null, null])
  expect(ticked?.asks.map(a => a.state)).toEqual(['ended', 'queued'])
})

test('your priority mark on a task is its markedPriority, as handoff\'s fixture reads it', () => {
  for (const { case: what, text, mark } of priorityMarkCases) {
    const story = parseStory('st', text, NOW, true) as Story
    const [card] = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories
    expect([what, card?.markedPriority]).toEqual([what, mark === 'on'])
  }
})

test('a step in three parts: its labels wherever they stand, its key, asksOnly and later from its head, its message', () => {
  const said = 'Send Sam the copy (message to Sam): /p.md What happened: it stopped. Why you: she answers you. What to do: paste it.'
  expect(stepPartsOf(said)).toEqual({ head: 'Send Sam the copy (message to Sam): /p.md', happened: 'it stopped.', why: 'she answers you.', todo: 'paste it.', expect: null })
  expect(stepPartsOf('Run it. What to do: once. What to do: twice.')).toEqual({ head: 'Run it.', happened: null, why: null, todo: 'once.', expect: null })
  expect([stepPartsOf('Run the migration.'), stepPartsOf('Ask why you: no label'), headOf('Run the migration.')]).toEqual([null, null, 'Run the migration.'])
  expect([messageOf(headOf(said)), messageOf('Send both (Message to Sam and Dana) now'), messageOf('Send it (message to )')]).toEqual([
    { to: 'Sam' },
    { to: 'Sam and Dana' },
    null,
  ])
  const body = `FOR ME\n1. Merge ${MRS}/12\n   What happened: the pipeline went green.\n   Why you: a merge is yours.\n   What to do: merge it once the release is cut.\n`
  const story = parseStory('p', `# p\n\n${close('p-s1', HOUR, 'none', body)}`, NOW) as Story
  const [merge] = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories[0]?.steps ?? []
  expect([merge?.key, merge?.asksOnly, merge?.later, merge?.requests.map(r => r.url), merge?.message]).toEqual([
    `p|p-s1|merge ${MRS}/12`,
    `${MRS}/12`,
    [],
    [`${MRS}/12`],
    null,
  ])
  expect(merge?.parts).toEqual({ head: `Merge ${MRS}/12`, happened: 'the pipeline went green.', why: 'a merge is yours.', todo: 'merge it once the release is cut.', expect: null, by: 'p-s1' })
})

test('a step in four parts: What to expect: is read last or anywhere, ends What to do, and the check gives none', () => {
  const said = 'Send Sam the copy (message to Sam). What happened: it stopped. Why you: she answers you. What to do: paste `/p.md`. What to expect: a minute.'
  expect(stepPartsOf(said)).toEqual({ head: 'Send Sam the copy (message to Sam).', happened: 'it stopped.', why: 'she answers you.', todo: 'paste `/p.md`.', expect: 'a minute.' })
  expect(stepPartsOf('Run it. What to expect: ten minutes. What to do: `make run`.')).toEqual({ head: 'Run it.', happened: null, why: null, todo: '`make run`.', expect: 'ten minutes.' })
  expect([headOf('What to expect: a minute.'), headOf(said)]).toEqual(['What to expect: a minute.', 'Send Sam the copy (message to Sam).'])
  const body = `FOR ME\n1. Merge !12.\n   What happened: the pipeline went green.\n   Why you: a merge is yours.\n   What to do: merge ${MRS}/12\n   What to expect: a few minutes; the watch reports the merge.\n2. Tap through the new screen.\n`
  const story = parseStory('p', `# p\n\n${close('p-s1', HOUR, `watching p!12 (${MRS}/12)`, body)}`, NOW) as Story
  const key = 'p|p-s1|tap through the new screen.'
  const beside = { ticks: {}, parts: { [key]: { happened: 'a.', why: 'b.', todo: 'c.', at: null } } }
  const [merge, tap] = exportOf([story], buildSnapshot([story], [], new Map(), NOW), beside).stories[0]?.steps ?? []
  // the request and the ask stay in the head, so asksOnly still reads it there
  expect([merge?.key, merge?.asksOnly, merge?.parts?.todo, merge?.parts?.expect]).toEqual([
    'p|p-s1|merge !12.',
    `${MRS}/12`,
    `merge ${MRS}/12`,
    'a few minutes; the watch reports the merge.',
  ])
  expect(tap?.parts).toEqual({ head: 'Tap through the new screen.', happened: 'a.', why: 'b.', todo: 'c.', expect: null, by: 'to-do-check' })
})

test('a final report asked early is read as one, its words after its time or before the dot', () => {
  const report = (heading: string) => parseStory('p', `# p\n\n${close('p-s1', 2 * HOUR, 'none')}\n## ${heading}\nFOR ME\n1. Merge !12.\n`, NOW) as Story
  const after = report(`Final report · ${stamp(HOUR)} (asked early)`)
  const before = report(`Final report (asked early) · ${stamp(HOUR)}`)
  const other = report(`p-s2 · ${stamp(HOUR)} (asked early)`)
  expect([after, before].map(s => s.sections.map(x => [x.name, x.isFinal]))).toEqual([
    [['p-s1', false], ['Final report', true]],
    [['p-s1', false], ['Final report', true]],
  ])
  expect([stepsOf(after).map(s => s.key), other.sections.map(x => x.name)]).toEqual([['p|Final report|merge !12.'], ['p-s1']])
})

test('a final report asked early ends no story: its card reads as its watches and closes say', () => {
  const card = (heading: string) => {
    const text = `${close('w-s1', 3 * HOUR, `watching app!7 (${MR}/7)`)}## ${heading}\nFOR ME\n1. Merge !7.\n`
    return buildSnapshot([parseStory('w', text, NOW - HOUR) as Story], [], new Map(), NOW).cards[0]
  }
  const early = [`Final report · ${stamp(2 * HOUR)} (asked early)`, `Final report (asked early) · ${stamp(2 * HOUR)}`].map(card)
  expect(early.map(c => [c?.state, c?.why, c?.steps.map(s => s.key)])).toEqual([
    ['running', 'watching app!7', ['w|Final report|merge !7.']],
    ['running', 'watching app!7', ['w|Final report|merge !7.']],
  ])
  const plain = card(`Final report · ${stamp(2 * HOUR)}`)
  expect([plain?.state, plain?.why]).toEqual(['done', 'final report'])
})

test('the To Do walkthrough started last: its state, the task it is at and its order, from its file', () => {
  const start = (more = {}) => JSON.stringify({ op: 'start', name: 'todo-walk-0814-123000', at: NOW - 10 * 60_000, workspace: 'default', order: ['shop', ' ', 7], result: 'started', ...more })
  const at = JSON.stringify({ op: 'at', name: 'todo-walk-0814-123000', task: 'shop', at: NOW - 5 * 60_000 })
  const end = JSON.stringify({ op: 'end', name: 'todo-walk-0814-123000', at: NOW - 60_000 })
  const live = [{ name: 'todo-walk-0814-123000', state: 'needs-you' as const }]
  expect([todoWalkOf(undefined, [], [], NOW), todoWalkOf('nothing\n{}\n', [], [], NOW)]).toEqual([null, null])
  expect(todoWalkOf(`${start()}\nnot json\n${at}\n`, live, [], NOW)).toEqual({
    name: 'todo-walk-0814-123000',
    at: NOW - 10 * 60_000,
    workspace: 'default',
    state: 'needs-you',
    task: 'shop',
    taskAt: NOW - 5 * 60_000,
    order: ['shop'],
    endedAt: null,
  })
  const state = (text: string, sessions: typeof live | undefined, queued: string[] | undefined, now = NOW) => todoWalkOf(text, sessions, queued, now)?.state
  expect([
    state(`${start()}\n${at}\n${end}`, live, []),
    state(start(), [], ['todo-walk-0814-123000']),
    state(start({ result: 'queued' }), [], undefined),
    state(start(), [], [], NOW - 9 * 60_000),
    state(start(), [], []),
    state(start(), undefined, undefined),
    // an older start's end is no end of the newest
    state(`${end}\n${start({ at: NOW })}`, [], [], NOW),
  ]).toEqual(['ended', 'queued', 'queued', 'starting', 'ended', 'idle', 'starting'])
})

test('two targets show the least advanced; a second hand-over\'s line ends the first\'s window, but for the closes it owes', () => {
  const texts = {
    a: `# a\n${handOver('0000000a', 'a-s1', 5)}> launched a-s1 · ${stamp(5 * HOUR)} · by you\n${handOver('0000000b', 'a-s2', 4)}> launched a-s2 · ${stamp(4 * HOUR)} · by you\n${close('a-s1', 3 * HOUR, 'none')}`,
    b: `# b\n${handOver('0000000a', 'b-s1', 5)}${close('b-s1', 2 * HOUR, 'started b-s2')}${close('b-s2', HOUR, 'none')}`,
  }
  const run = (name: string): Agent => ({ kind: 'interactive', status: 'busy', name, sessionId: `${name}-id`, startedAt: NOW - 4 * HOUR })
  const out = handedExport({}, texts, [run('a-s2')])
  expect(out.map(h => [h.id, h.state, h.targets.map(t => [t.story, t.name, t.state, t.closedAt])])).toEqual([
    ['0000000b', 'working', [['a', 'a-s2', 'working', NOW - 3 * HOUR]]],
    ['bbbbbbb1', 'sent', []],
    // a-s1 closed under the second hand-over's line: its own target's close all the same
    ['0000000a', 'done', [['a', 'a-s1', 'done', NOW - 3 * HOUR], ['b', 'b-s1', 'done', NOW - HOUR]]],
  ])
})

test('a close under a later hand-over\'s line is its own target\'s too, and a follow-up into a task takes its next close', () => {
  const launch = (id: string, name: string): string => `${handOver(id, name, 5)}> launched ${name} · ${stamp(5 * HOUR)} · by you\n`
  const texts = {
    // one hand-over, two sessions side by side in one story: each closes its own target
    p: `# p\n${launch('0000000c', 'p-s1')}${launch('0000000c', 'p-s2')}${close('p-s1', 2 * HOUR, 'started p-s3')}${close('p-s2', HOUR, 'none')}${close('p-s3', HOUR, 'none')}`,
    // two follow-ups into a running task before its close: the close ends all three
    f: `# f\n${launch('0000000d', 'f-s1')}${handOver('0000000e', 'into', 4)}${handOver('0000000f', 'into', 3)}${close('f-s1', HOUR, 'none')}`,
    // a follow-up into a task, then a launch for another hand-over: that launch's close is not the task's
    g: `# g\n${close('g-s0', 6 * HOUR, 'started g-s1')}${handOver('00000010', 'into', 4)}${launch('00000011', 'g-s2')}${close('g-s2', HOUR, 'none')}`,
  }
  const run: Agent = { kind: 'interactive', status: 'busy', name: 'g-s1', sessionId: 'g-s1-id', startedAt: NOW - 6 * HOUR }
  expect(handedExport({}, texts, [run]).map(h => [h.id, h.state, h.targets.map(t => [t.name, t.state, t.closedAt])])).toEqual([
    ['00000010', 'working', [[null, 'working', null]]],
    ['bbbbbbb1', 'sent', []],
    ['0000000c', 'done', [['p-s1', 'done', NOW - HOUR], ['p-s2', 'done', NOW - HOUR]]],
    ['0000000d', 'done', [['f-s1', 'done', NOW - HOUR]]],
    ['0000000e', 'done', [[null, 'done', NOW - HOUR]]],
    ['0000000f', 'done', [[null, 'done', NOW - HOUR]]],
    ['00000011', 'done', [['g-s2', 'done', NOW - HOUR]]],
  ])
})

test('a session nothing shows yet is starting for ten minutes, as on its card, and only then ended', () => {
  const texts = {
    // launched a minute ago, queued hours ago and launched now, a successor a close started now: none is up yet
    fresh: `# fresh\n${handOver('0000000c', 'fresh-s1', MIN / HOUR)}> launched fresh-s1 · ${stamp(MIN)} · by you\n`,
    drained: `# drained\n${handOver('0000000d', 'drained-s1', 5)}> queued drained-s1 · ${stamp(5 * HOUR)} · slots 3/3\n> launched drained-s1 · ${stamp(MIN)} · by you\n`,
    next: `# next\n${handOver('0000000e', 'next-s1', 5)}${close('next-s1', MIN, 'started next-s2')}`,
    late: `# late\n${handOver('0000000f', 'late-s1', 5)}> launched late-s1 · ${stamp(11 * MIN)} · by you\n`,
  }
  expect(handedExport({}, texts).map(h => [h.id, h.state])).toEqual([
    ['0000000c', 'working'],
    ['0000000d', 'working'],
    ['0000000e', 'working'],
    ['0000000f', 'ended'],
    ['bbbbbbb1', 'sent'],
  ])
  expect(windowsOf('drained', texts.drained, NOW).map(w => [w.at, w.startedAt])).toEqual([[NOW - 5 * HOUR, NOW - MIN]])
})

test('a session a close left pending is the user\'s only until it runs', () => {
  const texts = {
    left: `# left\n${handOver('00000010', 'left-s1', 5)}${close('left-s1', 4 * HOUR, 'pending left-s2')}`,
    begun: `# begun\n${handOver('00000011', 'begun-s1', 5)}${close('begun-s1', 4 * HOUR, 'pending begun-s2')}> launched begun-s2 · ${stamp(HOUR)} · by you\n`,
  }
  const run: Agent = { kind: 'interactive', status: 'busy', name: 'begun-s2', sessionId: 'begun-s2-id', startedAt: NOW - HOUR }
  expect(handedExport({}, texts, [run]).map(h => [h.id, h.state])).toEqual([
    ['00000010', 'needs-you'],
    ['00000011', 'working'],
    ['bbbbbbb1', 'sent'],
  ])
})

test('a hand-over whose window ends on a final report is working while a session it launched runs, and done after its close (195)', () => {
  const text = `# fin\n${close('fin-s1', 6 * HOUR, 'none')}${handOver('00000013', 'fin-talk', 5)}> launched fin-talk · ${stamp(5 * HOUR)} · by you\n## Final report · ${stamp(4 * HOUR)}\n`
  const talk = (status: string): Agent => ({ kind: 'interactive', status, name: 'fin-talk', sessionId: 'fin-talk-id', startedAt: NOW - 5 * HOUR })
  const state = (body: string, agents: Agent[]) => handedExport({}, { fin: body }, agents).find(h => h.id === '00000013')?.state
  expect([state(text, [talk('busy')]), state(text, [talk('waiting')]), state(text, [talk('idle')]), state(text, [])]).toEqual([
    'working',
    'needs-you',
    'working',
    'done',
  ])
  expect(state(`${text}${close('fin-talk', 3 * HOUR, 'none')}`, [talk('idle')])).toBe('done')
})

test('a session launched in a window that has closes counts while it runs, and one that is gone changes nothing (195)', () => {
  const text = `# aid\n${handOver('00000014', 'aid-s1', 5)}> launched aid-s1 · ${stamp(5 * HOUR)} · by you\n> launched aid-help · ${stamp(5 * HOUR)} · by you\n${close('aid-s1', 4 * HOUR, 'none')}`
  const help = (status: string): Agent => ({ kind: 'interactive', status, name: 'aid-help', sessionId: 'aid-help-id', startedAt: NOW - 5 * HOUR })
  const ended: Agent = { kind: 'background', state: 'done', name: 'aid-help', sessionId: 'aid-help-id' }
  const state = (agents: Agent[]) => handedExport({}, { aid: text }, agents).find(h => h.id === '00000014')?.state
  expect([state([]), state([ended]), state([help('busy')]), state([help('waiting')])]).toEqual(['done', 'done', 'working', 'needs-you'])
  // an `into` target's the same: the session that closed there was launched below its line
  const into = `# aid\n${close('aid-s0', 6 * HOUR, 'none')}${handOver('00000015', 'into', 5)}> launched aid-s1 · ${stamp(5 * HOUR)} · by you\n> launched aid-help · ${stamp(5 * HOUR)} · by you\n${close('aid-s1', 4 * HOUR, 'none')}`
  expect(handedExport({}, { aid: into }, []).find(h => h.id === '00000015')?.state).toBe('done')
})

test('a request closed without a merge is not merged: its target waits for the watch as open', () => {
  const texts = { shut: `# shut\n${handOver('00000012', 'shut-s1', 5)}${close('shut-s1', 4 * HOUR, 'watching app!9', `MR: ${MRS}/9\n`)}` }
  const forge = { version: 1, requests: { [`${MRS}/9`]: { state: 'closed', answered: (NOW - HOUR) / 1000, asked: (NOW - HOUR) / 1000, error: null } } }
  const out = handedExport({ forge }, texts)
  expect(out.map(h => [h.id, h.state, h.targets.map(t => t.requests.map(r => r.state))])).toEqual([
    ['00000012', 'open', [['closed']]],
    ['bbbbbbb1', 'sent', []],
  ])
})

test('a hand-over is in the export for 7 days from its at, and its outputs are the texts saved in a window', () => {
  const outputs = new Map([['done', [
    { name: 'reply', path: '/me/.claude/stories/done.reply.md', at: NOW - 4 * HOUR },
    { name: 'older', path: '/me/.claude/stories/done.older.md', at: NOW - 6 * HOUR },
  ]]])
  const handed = [6, 8].map(days => ({ id: 'aaaaaaa8', at: NOW - days * DAY, session: 'c0', name: 'coord', workspace: 'default', text: `${days} days` }))
  const out = handedExport({ handed, outputs })
  expect(out.map(h => [h.text, h.targets[0]?.outputs.map(o => o.name)])).toEqual([['6 days', ['reply']]])
})

test('a session\'s closedAt is its close since it started, as handoff\'s tell reads it (fixtures/closed.ts)', () => {
  const at = (stamp: string): number => new Date(stamp.replace(' ', 'T') + (stamp.length === 16 ? ':00' : '')).getTime()
  for (const { case: what, story, name, startedAt, closedAt } of closedCases) {
    expect([what, closedOf(parseStory('st', story, 0, true), { name, startedAt: at(startedAt) })]).toEqual([
      what,
      closedAt === null ? null : at(closedAt),
    ])
  }
})

test('a task\'s goal is its first launch\'s `> about` line, replaced by the lines apply wrote after it, and no part of a section', () => {
  const at = (stamp: string): number => new Date(`${stamp.replace(' ', 'T')}:00`).getTime()
  const text = [
    '> about to-do-check · 2026-12-01 09:00 · From the check',
    '## a-s1 · 2026-12-01 10:00',
    'Next: none',
    '',
    'FOR ME',
    '1. Merge it.',
    '> about a-s2 · 2026-12-02 09:00 · Ship the reminder, as https://gitlab.com/g/p/-/merge_requests/77 began it\r',
    '> about a-s3 · 2026-12-03 09:00 · A later launch',
    '> about a-s4 · 2026-12-04 · no time',
    '> about to merge: https://gitlab.com/g/p/-/merge_requests/78',
    '',
  ].join('\n')
  const story = parseStory('a', text, 0)
  // no launch began it, so no launch's line is its goal; the check's is
  expect(story?.about).toEqual({ text: 'From the check', at: at('2026-12-01 09:00'), by: 'to-do-check' })
  const launch = "> workspace a-s1 · 2026-12-01 08:59 · notes\n> launched a-s1 · 2026-12-01 09:00 · by you\n> about a-s1 · 2026-12-01 09:00 · The first launch's\n"
  const close = '## a-s1 · 2026-12-01 10:00\nNext: started a-s2\n'
  const later = "> launched a-s2 · 2026-12-02 09:00 · by you\n> about a-s2 · 2026-12-02 09:00 · A later launch's\n"
  expect(aboutOf(launch + close + later)).toEqual({ text: "The first launch's", at: at('2026-12-01 09:00'), by: 'a-s1' })
  // a later launch's line is no goal, nor is the line of a first launch that a close came before
  expect(aboutOf('> launched a-s1 · 2026-12-01 09:00 · by you\n' + close + later)).toBeUndefined()
  expect(aboutOf(close + launch)).toBeUndefined()
  // apply's lines replace it, the newest counting; an unabout takes it off until a newer one
  const kept = (words: string, stamp: string): string => `> about to-do-check · ${stamp} · ${words}\n`
  const off = (stamp: string): string => `> unabout to-do-check · ${stamp}\n`
  expect(aboutOf(launch + close + kept('Kept', '2026-12-03 09:00') + later)?.text).toBe('Kept')
  expect(aboutOf(launch + close + kept('Kept', '2026-12-03 09:00') + off('2026-12-04 09:00'))).toBeUndefined()
  expect(aboutOf(launch + off('2026-12-01 09:30') + close + kept('Yours', '2026-12-05 09:00'))?.text).toBe('Yours')
  expect(unaboutNote(at('2026-12-04 09:00'))).toBe('> unabout to-do-check · 2026-12-04 09:00')
  // an unabout line is no part of a section either: no step of it, no link
  expect(parseStory('a', launch + close + 'FOR ME\n1. Merge it.\n' + off('2026-12-04 09:00') + '2. Look.\n', 0)?.sections[0]?.forMe).toEqual(['Merge it.', 'Look.'])
  // a quoted line that only begins with the word is the section's own, its link too
  expect([story?.sections[0]?.links, story?.sections[0]?.forMe]).toEqual([['https://gitlab.com/g/p/-/merge_requests/78'], ['Merge it.']])
  expect(aboutOf('> about to-do-check · 2026-12-01 09:00 · From the check\n> about a-s2 · 2026-12-02 09:00 ·   \n')).toEqual({
    text: 'From the check',
    at: at('2026-12-01 09:00'),
    by: 'to-do-check',
  })
  expect(aboutOf('# a\n> launched a-s1 · 2026-12-01 09:00 · by you\n')).toBeUndefined()
  expect(aboutLine(` one\n\ttwo\u2028three\x1b ${'x'.repeat(250)}`)).toBe(`one two three ${'x'.repeat(185)}…`)
  expect([...aboutLine('é'.repeat(201))].length).toBe(200)
  // the automatic run's goal is proposed until a line of apply's after its digest, one of the digest's own minute too
  const proposed = (file: string, ms: number) => {
    const s = parseStory('a', file, 0) as Story
    const checks = checksOf(JSON.stringify({ version: 1, at: ms, state: 'done', stories: { a: { text: 'Ship it', at: ms } } }))
    return exportOf([s], buildSnapshot([s], [], new Map(), NOW), { checks }).stories[0]?.aboutProposed
  }
  const run = at('2026-12-04 09:00') + 20_000
  expect(proposed(close, run)).toEqual({ text: 'Ship it', at: run })
  expect(proposed(close + off('2026-12-04 09:00'), run)).toBeNull()
  expect(proposed(close + off('2026-12-04 09:00'), run + 40_000)).toEqual({ text: 'Ship it', at: run + 40_000 })
})

test("the check's answer gives a step with no parts its three, each made one line, after its answer's proposal", () => {
  const step = (n: number, parts: DigestStep['parts'] = null): DigestStep =>
    ({ n, key: `a|a-s1|step ${n}.`, story: 'a', text: `Step ${n}.`, from: 'a-s1', at: n, said: [], requests: [], after: [], watch: null, later: [], parts, title: null, sessions: [] }) as DigestStep
  const given = { head: 'Step 3.', happened: 'x', why: null, todo: null, by: 'to-do-check' } as DigestStep['parts']
  const read = answersOf(
    [
      '1 parts: **it stopped** | `you hold the phone` | ',
      `**2** Parts: 'merged' | ${'y'.repeat(250)} | ask\u0007 Sam`,
      '2 shorter: S2',
      '3 parts: a | b | c',
      '1 parts: again',
    ].join('\n'),
    [step(1), step(2), step(3, given)],
  )
  expect(read.proposals.map(p => [p.n, p.answer, p.do, p.parts])).toEqual([
    [1, 'parts', 'parts', { happened: '**it stopped**', why: 'you hold the phone', todo: null }],
    [2, 'shorter', 'title', null],
    [2, 'parts', 'parts', { happened: 'merged', why: `${'y'.repeat(199)}…`, todo: 'ask Sam' }],
  ])
  expect([read.kept, read.unanswered, read.unread.map(u => u.why)]).toEqual([[], [1, 3], ['parts', 'again']])
})

test("the check's answer names who waits on a step, and gives no parts to a line of a watch or a step answered done or outdated", () => {
  const step = (n: number, more: Partial<DigestStep> = {}): DigestStep =>
    ({ n, key: `a|a-s1|step ${n}.`, story: 'a', text: `Step ${n}.`, from: 'a-s1', at: n, said: [], requests: [], after: [], watch: null, later: [], parts: null, title: null, sessions: [], ...more }) as DigestStep
  const watch = { name: 'app!12', alarm: false, request: null } as unknown as DigestStep['watch']
  const steps = [step(1), step(2, { watch }), step(3), step(4), step(5)]
  const read = answersOf(
    [
      '1 done: merged',
      '1 parts: a | b | c', // done: passed over
      '2 keep',
      '2 parts: a | b | c', // a line of a watch: unread
      '3 outdated: replaced',
      '3 parts: x',
      '3 person: None.', // names nobody: passed over
      '4 unsure: no word',
      '4 parts: d | e | f',
      '- **4 person:** `Sam Doe`',
      '4 person: Alex',
      '5 keep',
      '5 person:  ',
      `5 person: ${'n'.repeat(70)}`,
      '9 person: Nobody',
    ].join('\n'),
    steps,
  )
  expect(read.proposals.map(p => [p.n, p.answer])).toEqual([
    [1, 'done'],
    [3, 'outdated'],
    [4, 'unsure'],
    [4, 'parts'],
  ])
  expect(read.people).toEqual([
    { n: 4, key: 'a|a-s1|step 4.', story: 'a', at: 4, person: 'Sam Doe' },
    { n: 5, key: 'a|a-s1|step 5.', story: 'a', at: 5, person: `${'n'.repeat(59)}…` },
  ])
  expect(read.unread.map(u => [u.line, u.why])).toEqual([
    ['2 parts: a | b | c', 'parts'],
    ['4 person: Alex', 'again'],
    ['9 person: Nobody', 'number'],
  ])
  expect([read.kept, read.unanswered]).toEqual([[2, 5], []])
  // the automatic run's: no titles, and a done or an outdated of a step unticked after its `at` is keep
  const auto = answersOf('1 shorter: S1\n3 done: merged\n4 outdated: gone', steps, [], { unticked: { 'a|a-s1|step 3.': 4, 'a|a-s1|step 4.': 3 } })
  expect([auto.kept, auto.proposals.map(p => [p.n, p.answer])]).toEqual([[1, 3], [[4, 'outdated']]])
  expect(CHECK_AUTO_PROMPT.includes('shorter')).toBe(false)
  expect(CHECK_PROMPT.includes('<n> shorter: <a title of at most 60 characters>\n<n> unsure:')).toBe(true)
})

test("a look's facts are each step, the requests it names with a state, the sessions it names, and each task's newest section", () => {
  const key = 'a|a-s1|merge !12.'
  const step = {
    key,
    at: 5,
    requests: [
      { ref: '!12', url: 'https://gitlab.com/g/p/-/merge_requests/12', state: 'merged' },
      { ref: 'PR 7', url: null, state: 'open' },
      { ref: '!13', url: null, state: 'unknown' },
    ],
    said: [{ at: 7, text: 'I merged it.' }],
    sessions: [
      { name: 'a-s2', state: 'working' },
      { name: 'a-s3', state: 'needs-you' },
      { name: 'a-s4', state: 'closed' },
    ],
  }
  const digest = { at: 100, isAgentsKnown: true, steps: [step], stories: [{ story: 'a', about: null }] } as unknown as Digest
  const stories = [{ name: 'a', sections: [{ name: 'a-s1', at: 1 }, { name: 'a!12', at: 9 }] }] as unknown as Story[]
  const own = [`step|${key}|5`, `req|${key}|https://gitlab.com/g/p/-/merge_requests/12|merged`, `req|${key}|PR 7|open`, `said|${key}|7`]
  const facts = factsOf(digest, stories)
  expect([[...facts.steps], facts.stories]).toEqual([[[key, [...own, `ses|${key}|a-s2|live`, `ses|${key}|a-s3|live`, `ses|${key}|a-s4|closed`]]], ['sec|a|a!12|9']])
  // with no list of the sessions, their states are no fact: a flaky list starts no run
  expect(factsOf({ ...digest, isAgentsKnown: false }, stories).steps.get(key)).toEqual(own)

  // a run that answered keeps each answer by key; a step it left unanswered, its entry before while its `at` stands,
  // of its facts those the run before had, and its mark; a goal it proposed
  const at = (n: number, t: number) => ({ ...step, n, key: `a|a-s1|step ${n}.`, story: 'a', text: `Step ${n}.`, at: t, said: [], requests: [], sessions: [], watch: null, parts: null })
  const three = { ...digest, steps: [at(1, 10), at(2, 20), at(3, 30)] } as unknown as Digest
  const read = answersOf('1 done: merged\n1 person: Sam\nabout a: Ship it', three.steps, three.stories)
  const entry = (t: number, answer: string) => ({ answer, why: null, at: t, parts: null, person: null, checkedAt: 50 })
  const before = {
    facts: ['step|a|a-s1|step 2.|20', 'step|a|a-s1|step 3.|29'],
    steps: { 'a|a-s1|step 2.': entry(20, 'unsure'), 'a|a-s1|step 3.': entry(29, 'keep') },
  } as unknown as Checks
  const first = keptOf(before, three, stories, read, f => f)
  expect(first).toEqual({
    steps: { 'a|a-s1|step 1.': { answer: 'done', why: 'merged', at: 10, parts: null, person: 'Sam', checkedAt: 100 }, 'a|a-s1|step 2.': entry(20, 'unsure') },
    stories: { a: { text: 'Ship it', at: 100 } },
    facts: ['step|a|a-s1|step 1.|10', 'step|a|a-s1|step 2.|20', 'skip|a|a-s1|step 2.|20', 'skip|a|a-s1|step 3.|30', 'sec|a|a!12|9'],
  })
  // left unanswered again by the next run, which that news started, a step keeps all its facts: it starts no run by itself
  const again = keptOf({ ...before, ...first } as Checks, three, stories, answersOf('1 keep', three.steps), f => f)
  expect(again.facts).toEqual(['step|a|a-s1|step 1.|10', 'step|a|a-s1|step 2.|20', 'skip|a|a-s1|step 2.|20', 'step|a|a-s1|step 3.|30', 'skip|a|a-s1|step 3.|30', 'sec|a|a!12|9'])
  const look = factsOf(three, stories)
  expect([...[...look.steps.values()].flat(), ...look.stories].filter(f => !again.facts.includes(f))).toEqual([])
})

test("the check is told of each file a step's What to do names: there, changed since the step, the step's lines it holds", () => {
  const at = Date.UTC(2026, 11, 14, 10, 0)
  const conf = '~/.config/flowkit/handoff.conf'
  const todo = `paste \`quiet_hours=22-07\` and \`night=on\` into \`${conf}\`, then run \`flowkit-capacity reload\`; see /tmp/gone.conf.`
  const step = { text: 'Add the quiet hours.', at, parts: { head: 'Add the quiet hours.', happened: 'x', why: 'y', todo, expect: 'z', by: 'a-s1' } }
  const files: Record<string, { modified: number; text: string | null }> = { [conf]: { modified: at + 120_000, text: 'a=1\nquiet_hours=22-07\n' } }
  const look: Look = path => files[path] ?? null
  const told = filesOf(step as unknown as Parameters<typeof filesOf>[0], look)
  expect(told).toEqual([
    { path: conf, isThere: true, isChanged: true, holds: ['quiet_hours=22-07'], lacks: ['night=on', 'flowkit-capacity reload'] },
    { path: '/tmp/gone.conf', isThere: false, isChanged: null, holds: null, lacks: null },
  ])
  // what a look compares: a file whose facts change is news to the automatic run
  const digest = { at: 100, isAgentsKnown: true, steps: [{ key: 'k', at, requests: [], sessions: [], files: told }], stories: [] } as unknown as Digest
  expect(factsOf(digest, []).steps.get('k')).toEqual([`step|k|${at}`, `file|k|${conf}|true|true|quiet_hours=22-07`, 'file|k|/tmp/gone.conf|false|null|'])
  // written within the step's own minute is no change; a text that could not be read holds nothing known
  files[conf] = { modified: at + 59_000, text: null }
  expect(filesOf(step as unknown as Parameters<typeof filesOf>[0], look)[0]).toEqual({ path: conf, isThere: true, isChanged: false, holds: null, lacks: null })
  // a step with no parts: its whole text; white space aside; a span that is a path is no line
  const bare = { text: 'Put `x = 1` in `/etc/a.conf`.', at, parts: null } as unknown as Parameters<typeof filesOf>[0]
  expect(filesOf(bare, path => (path === '/etc/a.conf' ? { modified: at + 60_000, text: 'x   =\t1\n' } : null))).toEqual([
    { path: '/etc/a.conf', isThere: true, isChanged: true, holds: ['x = 1'], lacks: [] },
  ])
  // held is a whole line of the file: a commented-out line, or a longer line that has the step's as a part, lacks it
  files[conf] = { modified: at + 120_000, text: '#quiet_hours=22-07\nmidnight=only\r\n  night=on  \n' }
  expect(filesOf(step as unknown as Parameters<typeof filesOf>[0], look)[0]).toMatchObject({ holds: ['night=on'], lacks: ['quiet_hours=22-07', 'flowkit-capacity reload'] })
  // a folder, as a `cd` names one, is no file a step asks to change: the check is not told of it
  const cd = { text: 'Run `cd /Users/me/shop && make`.', at, parts: null } as unknown as Parameters<typeof filesOf>[0]
  expect(filesOf(cd, () => undefined)).toEqual([])
  // a slash command reads as a path and is none: it is not looked at, and with the folders it takes none of the four places
  const asked: string[] = []
  const slashes = { text: 'Run `/handoff:close`, then /queue, `cd /Users/me/shop`, `/model`, and see /etc/a.conf.', at, parts: null }
  const seen: Look = path => {
    asked.push(path)
    return path === '/Users/me/shop' ? undefined : null
  }
  expect(filesOf(slashes as unknown as Parameters<typeof filesOf>[0], seen)).toEqual([
    { path: '/etc/a.conf', isThere: false, isChanged: null, holds: null, lacks: null },
  ])
  expect(asked).toEqual(['/Users/me/shop', '/etc/a.conf'])
  const many = { text: 'See /a/1.md /a/2.md /a/3.md /a/4.md /a/5.md.', at, parts: null } as unknown as Parameters<typeof filesOf>[0]
  expect(filesOf(many, () => null).map(f => f.path)).toEqual(['/a/1.md', '/a/2.md', '/a/3.md', '/a/4.md'])
  for (const prompt of [CHECK_PROMPT, CHECK_AUTO_PROMPT]) {
    expect(prompt.includes("A file that changed since the step and holds the line the step asks to put in it is ground for done.")).toBe(true)
    // what a step waits for is no part of what it asks, and the user's own word about it is ground
    expect(prompt.includes('means that the step can be done now, never that it is done.')).toBe(true)
    expect(prompt.includes("- A step's The user wrote is the user's own word about it, and ground: where it says that the thing was done, answer done;")).toBe(true)
  }
})

test('the needs-you items are what waits for the user, each with its story and its workspace', () => {
  const none = { session: null, name: null }
  const filed = filedOf({ sessions: { s5: { workspace: 'default' }, s8: { workspace: 'studio' }, zz: { workspace: 'studio' } } })
  const all = stories().map(s => (s.name === 'needy' || s.name === 'fresh' ? { ...s, workspace: 'studio' } : s))
  const agents: Agent[] = [...AGENTS, { kind: 'interactive', status: 'waiting', name: 'chain-report', sessionId: 's0', waitingFor: 'permission prompt' }]
  // the answer channel's own record: brain-55 asks, then a session of chain, then one nobody lists
  const asked = [
    { ...pending, nonce: 'c3', session_id: 'zz', started: pending.started + 2, said: null },
    { ...pending, session_id: 's8' },
    { ...pending, nonce: 'b2', session_id: 's3', started: pending.started + 1 },
    { ...pending, nonce: 'd4', contract: 2 },
    { ...pending, nonce: 5 },
    null,
    'x',
  ]
  const parked = [
    { story: 'fin', line: 'Accessing workspace:', pane: '%7', since: NOW / 1000 - 90 },
    { story: '', line: 'Trust this folder?' },
  ]
  const first = STATUS.queue[0] as CapacityStatus['queue'][number]
  const why = "no tmux server 'default' runs: start tmux, and the launch goes to its session 'studio'"
  const queue = [
    first,
    { ...first, id: 8, name: 'f-s3', story: 'fresh', queued: 1786700200, why, eta: null, waits: 'server' },
    { ...first, id: 9, name: 'f-s4', story: 'fresh', waits: 'restore' },
    { ...first, id: 10, name: 'adhoc-2', story: '', queued: null, why, eta: null, waits: 'server' },
  ]
  const of = (beside: Parameters<typeof exportOf>[2] = {}) =>
    exportOf(all, buildSnapshot(all, agents, new Map(), NOW, [], parked), { workspaces: ['default', 'studio'], filed, ...beside })
  const out = of({ asked, parked, status: { ...STATUS, queue } })
  const at = Math.round(pending.started * 1000)
  expect(out.needsYou).toEqual([
    { kind: 'question', story: null, workspace: 'studio', session: 's8', name: 'brain-55', text: pending.said, at, nonce: pending.nonce, askedBy: null },
    { kind: 'question', story: 'chain', workspace: 'default', session: 's3', name: 'c-s3', text: pending.said, at: at + 1000, nonce: 'b2', askedBy: null },
    { kind: 'question', story: null, workspace: 'studio', session: 'zz', name: null, text: '', at: at + 2000, nonce: 'c3', askedBy: null },
    // in the board's order; a story's session is in its story's workspace, a reporter waits like
    // any other, and brain-55's prompt is its question above
    { kind: 'prompt', story: 'needy', workspace: 'studio', session: 's5', name: 'n-s2', text: 'permission prompt', at: null, askedBy: null },
    { kind: 'prompt', story: 'chain', workspace: 'default', session: 's0', name: 'chain-report', text: 'permission prompt', at: null, askedBy: null },
    { kind: 'parked', story: 'fin', workspace: 'default', ...none, text: 'Accessing workspace:', at: NOW - 90_000, place: '%7', askedBy: null },
    { kind: 'parked', story: null, workspace: 'default', ...none, text: 'Trust this folder?', at: null, place: null, askedBy: null },
    // a launch that waits for a restore resolves by itself
    { kind: 'launch', story: 'fresh', workspace: 'studio', session: null, name: 'f-s3', text: why, at: 1786700200000, queueId: 8, askedBy: null },
    { kind: 'launch', story: null, workspace: 'default', session: null, name: 'adhoc-2', text: why, at: null, queueId: 10, askedBy: null },
    // the session a close left pending is named: `flowkit-start next` takes it
    { kind: 'next', story: 'pend', workspace: 'default', session: null, name: 'p-s2', text: 'launch pending: p-s2', at: NOW - 5 * HOUR, starts: [{ name: 'p-s2', step: null }], askedBy: null },
  ])
  const needy = out.stories.filter(s => s.state === 'needs-you').map(s => s.story)
  expect(needy.sort()).toEqual(['fin', 'needy', 'pend'])
  expect(needy.every(story => out.needsYou.some(n => n.story === story))).toBe(true)
  expect(out.workspaces).toEqual(['default', 'studio'])
  // a story whose pending launch is listed needs the user for that: no `next` item beside it
  const held = of({ status: { ...STATUS, queue: [...queue, { ...first, id: 11, name: 'p-s2', story: 'pend', why, eta: null, waits: 'server' }] } })
  expect(held.needsYou.filter(n => n.story === 'pend').map(n => [n.kind, n.name])).toEqual([['launch', 'p-s2']])
  // with no pending record, no parked pane and no status.json the rest is there: the prompts,
  // and fin's start-up prompt as its card's line
  const bare = of()
  expect(bare.needsYou.map(n => [n.kind, n.name ?? n.story])).toEqual([
    ['prompt', 'n-s2'],
    ['prompt', 'chain-report'],
    ['prompt', 'brain-55'],
    ['next', 'p-s2'],
    ['next', 'fin'],
  ])
  expect(bare.needsYou.find(n => n.story === 'fin')?.text).toBe('parked at a start-up prompt: Accessing workspace:')
  expect(bare.needsYou.find(n => n.name === 'brain-55')).toMatchObject({ story: null, workspace: 'studio', text: 'input needed' })
  expect(of({ status: { ...STATUS, version: 2, queue } }).needsYou).toEqual(bare.needsYou)
  // no sessions: the questions, the panes and the launches still are
  const blind = exportOf(all, buildSnapshot(all, undefined, new Map(), NOW), { asked, parked, status: { ...STATUS, queue } })
  expect(blind.needsYou.map(n => [n.kind, n.session ?? n.story])).toEqual([
    ['question', 's8'],
    ['question', 's3'],
    ['question', 'zz'],
    ['parked', 'fin'],
    ['parked', null],
    ['launch', 'fresh'],
    ['launch', null],
    ['next', 'pend'],
  ])
  expect(blind.needsYou.find(n => n.kind === 'next')?.name).toBe('p-s2')
})

// A story of two requests and their watches: app's !12 on GitLab, lib's PR 7 on GitHub.
const GL = 'https://gitlab.example/g/app/-/merge_requests'
const GH = 'https://github.com/o/lib/pull'
const watchSection = (name: string, msAgo: number, what: string, url: string, next: string, forMe: string) =>
  `## ${name} · ${stamp(msAgo)}\nWatch: ${what} 13:00 · sha abc1234 · 45 min · ${url}\nNext: ${next}\nDONE - nothing new\n${forMe}\nOPEN - nothing\nLEFT - nothing\n\n`
const REQUESTS =
  close(
    'rq-s1',
    6 * HOUR,
    'watching app!12',
    `MR: ${GL}/12, PR: ${GH}/7\n\nFOR ME\n1. Review and merge !12 (approval; gate "your look"). The watch reports the merge.\n` +
      '2. Merge !12, then QA the build on the device.\n3. Merge app!12 and PR #7.\n4. Look at !99 on the dev server.\n' +
      '5. Review and merge !12 (deploy the back end first).\n6. Take !12 out of Draft.\n',
  ) +
  watchSection('app!12', 5 * HOUR, 'auto-merge is off', `${GL}/12`, 'watching app!12#2', `FOR ME - 1. auto-merge is off: ${GL}/12`) +
  close(
    'rq-s2',
    4 * HOUR,
    'watching app!12#2',
    'FOR ME\n1. Give the merge word for MR !12. Why: your approval.\n2. Once the release is out, tell the team.\n' +
      '3. Optional: tidy the old branches.\n4. Nothing now. The pin follows the merge.\n5. After your device test, merge app!12.\n' +
      '6. Approve PR 7: it makes the e-mail field optional.\n',
  ) +
  watchSection(
    'app!12#2',
    2 * HOUR,
    'merged; main pipeline red',
    `${GL}/12`,
    'none',
    `FOR ME - 1. merged; main pipeline red: https://gitlab.example/g/app/-/pipelines/5; its on-green was not run, your call: \`echo pin\``,
  )

// What a request seen by a watch carries beside its state: no ask of the poller's, no failure.
const BY_WATCH = { source: 'watch', askedAt: null, askError: null }

test('a step names its requests, each once, with what the watches last saw of it, and unknown where none did', () => {
  const story = parseStory('rq', REQUESTS, NOW) as Story
  expect(story.sections.map(s => s.watch ?? null)).toEqual([
    null,
    { what: 'auto-merge is off', url: `${GL}/12` },
    null,
    { what: 'merged; main pipeline red', url: `${GL}/12` },
  ])
  const pr7 = { ...status.watches[0], name: 'lib!7', story: 'rq', url: `${GH}/7`, phase: 'merge', polled: (NOW - HOUR) / 1000 }
  const out = exportOf([story], buildSnapshot([story], [], new Map(), NOW), { status: { ...status, watches: [pr7] } })
  const steps = out.stories[0]?.steps ?? []
  const of = (start: string) => steps.find(s => s.text.startsWith(start))
  expect(of('Merge app!12 and PR #7')?.requests).toEqual([
    { ref: 'app!12', number: 12, url: `${GL}/12`, state: 'merged', seenAt: NOW - 2 * HOUR, seenBy: 'app!12#2', watched: false, ...BY_WATCH },
    { ref: 'PR #7', number: 7, url: `${GH}/7`, state: 'open', seenAt: NOW - HOUR, seenBy: 'lib!7', watched: true, ...BY_WATCH },
  ])
  expect(of('Look at !99')?.requests).toEqual([
    { ref: '!99', number: 99, url: null, state: 'unknown', seenAt: null, seenBy: null, watched: false, source: null, askedAt: null, askError: null },
  ])
  expect(of('Merge !12, then')?.requests.map(r => r.url)).toEqual([`${GL}/12`])
  expect(of('Once the release')?.requests).toEqual([])
  // a step names a URL the way it is written; the request it is is the same
  const written = parseStory('w', close('w-s1', HOUR, 'none', `FOR ME\n1. Merge HTTP://GitLab.Example/g/app/merge_requests/12/diffs.\n`), NOW) as Story
  expect(exportOf([story, written], buildSnapshot([story, written], [], new Map(), NOW)).stories.find(s => s.story === 'w')?.steps[0]?.requests).toEqual([
    { ref: 'HTTP://GitLab.Example/g/app/merge_requests/12', number: 12, url: `${GL}/12`, state: 'merged', seenAt: NOW - 2 * HOUR, seenBy: 'app!12#2', watched: false, ...BY_WATCH },
  ])
  // the forge a step names counts: a `PR 12` is not the story's merge request 12
  const forge = parseStory('fg', close('fg-s1', HOUR, 'none', `MR: ${GL}/12\n\nFOR ME\n1. Approve PR 12.\n2. Approve MR 12.\n3. Approve !12.\n`), NOW) as Story
  expect(exportOf([forge], buildSnapshot([forge], [], new Map(), NOW)).stories[0]?.steps.map(s => s.requests.map(r => r.url))).toEqual([
    [null],
    [`${GL}/12`],
    [`${GL}/12`],
  ])
})

test('the restart hold is its file until the machine has booted since; one that does not parse counts from its own time', () => {
  const none = { bootId: null, os: null, limit: null, until: null, readyAt: null, why: null, waits: null, steps: null, cost: null, saved: null }
  expect(restartHoldOf(undefined, undefined, 5000, 60000)).toBeNull()
  expect(restartHoldOf('{"at": 10, "by": "you"}', 1, 5000, 60000)).toEqual({ at: 10000, by: 'you', ...none })
  expect(restartHoldOf('{"at": 10, "by": "you"}', 1, 20000, 60000)).toBeNull()
  expect(restartHoldOf('{"at": 10, "by": "you"}', 1, undefined, 60000)).toEqual({ at: 10000, by: 'you', ...none })
  expect(restartHoldOf('nope', 30000, 20000, 60000)).toEqual({ at: 30000, by: '', ...none })
})

test('a restart hold that gets the machine ready says how far it is, as handoff writes it, until it ends', () => {
  const { panes, looked, ...file } = restartHoldFile
  const read = (more: object, now = 1786700000000) => restartHoldOf(JSON.stringify({ ...restartHoldFile, ...more }), 1, 1786690000000, now)
  expect([panes.length, Object.keys(looked)]).toEqual([1, ['at', 'of']]) // the pass's own, in the file alone
  const said = read({})
  expect(Object.keys(said ?? {}).sort()).toEqual(Object.keys(file).sort())
  expect(said).toEqual({
    ...file,
    at: 1786698500000,
    limit: 1786699700000,
    until: 1786703300000,
    readyAt: 1786699704500,
    waits: file.waits.map(w => ({ ...w, since: w.since * 1000 })),
    saved: { ...file.saved, at: 1786699704000 },
  })
  expect(read({}, 1786703299999)).toEqual(said)
  expect(read({}, 1786703300000)).toBeNull()
  // set a moment ago: no pass has looked or saved yet; then one waits for a launch, which has no session, and its save failed
  const first = { readyAt: null, why: null, waits: null, steps: null, cost: null, saved: null }
  expect(read(first)).toEqual({ ...said, ...first })
  const launch = { name: 'late-s1', sessionId: null, what: 'launch', since: null }
  expect(read({ ...first, waits: [launch], steps: [], saved: { at: 1786698503.5, code: null, said: 'it did not end in 120 s' } })).toEqual({
    ...said,
    ...first,
    waits: [launch],
    steps: [],
    saved: { at: 1786698503500, code: null, said: 'it did not end in 120 s' },
  })
  expect(read({ waits: 'x', steps: {}, cost: [], saved: 3 })).toEqual({ ...said, waits: null, steps: null, cost: null, saved: null })
})

test('why a restart is needed is what the last look in this boot found, as handoff writes it, else an empty list', () => {
  const read = (more: object, booted?: number) => restartReasonsOf(JSON.stringify({ ...restartReasonsFile, ...more }), booted)
  const said = [
    { kind: 'update', why: 'macOS 27.3.1 waits in Software Update', since: 1786406886000 },
    { kind: 'own', why: 'the network buffers are nearly full', since: 1786698900500 },
  ]
  expect([read({}, 1786700099999), read({}, 1786700100000), read({})]).toEqual([said, said, said])
  expect(read({}, 1786700100001)).toEqual([]) // from before the boot
  expect(exportOf(stories(), snap(), { restartReasons: said }).restartReasons).toEqual(said)
  expect([restartReasonsOf(undefined, 1), restartReasonsOf('{', 1), restartReasonsOf('[]', 1)]).toEqual([[], [], []])
  expect([read({ version: 2 }), read({ at: null }), read({ reasons: {} }), read({ reasons: [] })]).toEqual([[], [], [], []])
  // a first offer nobody knows; a kind this board does not know goes on as it is; what has no words is no reason
  const later = { kind: 'later', why: 'something else', since: 1786700000 }
  expect(read({ reasons: [{ kind: 'update', why: 'macOS 28.0 waits in Software Update', since: null }, later, null, { kind: 'own', why: '' }, { why: 'x' }, { kind: 'own', since: 5 }] })).toEqual([
    { kind: 'update', why: 'macOS 28.0 waits in Software Update', since: null },
    { ...later, since: 1786700000000 },
  ])
})

// running.json as handoff's tick pass writes it: s3 (c-s3, pid 703) keeps a Monitor with no end and a wakeup that is past
const RUNNING = {
  version: 1,
  at: NOW / 1000 - 30,
  bootId: 'boot-2',
  boot: NOW / 1000 - DAY / 1000,
  command: true,
  running: [{ id: 's3', name: 'c-s3', cwd: '/w/app', pid: 703, pane: '%3' }],
  background: { 703: { session: 's3', statusAt: 111, work: [], shells: 1, watches: [['monitor', 'b1', 'tail the log', null], ['wakeup', 'w1', 'look again', NOW / 1000 - 5]] } },
  gone: [],
  before: null,
  back: {},
}
const SHELL = JSON.stringify({ pid: 703, sessionId: 's3', status: 'shell', statusUpdatedAt: 111 })

test('a busy session counts free with its watches while its own record still says shell at the time the pass saw', () => {
  const busy = { ...(AGENTS[1] as Agent), pid: 703 }
  const running = JSON.stringify(RUNNING)
  expect(freeWatchesOf(running, SHELL, busy, NOW)).toBe(1)
  expect(freeWatchesOf(running, SHELL, busy, NOW - 10_000)).toBe(2)
  expect(freeWatchesOf(running, JSON.stringify({ ...JSON.parse(SHELL), statusUpdatedAt: 112 }), busy, NOW)).toBe(0)
  expect(freeWatchesOf(running, JSON.stringify({ ...JSON.parse(SHELL), status: 'busy' }), busy, NOW)).toBe(0)
  expect(freeWatchesOf(running, undefined, busy, NOW)).toBe(0)
  expect(freeWatchesOf(JSON.stringify({ ...RUNNING, version: 2 }), SHELL, busy, NOW)).toBe(0)
  expect(freeWatchesOf(running, SHELL, { ...busy, status: 'idle' }, NOW)).toBe(0)
  expect(freeWatchesOf(running, SHELL, { ...busy, kind: 'background' }, NOW)).toBe(0)
  expect(freeWatchesOf(running, SHELL, { ...busy, sessionId: 's4' }, NOW)).toBe(0)
  // the board keeps it working; the export alone says idle, with its watches, and null on every other session
  const out = exportOf(stories(), snap(), { free: new Map([['s3', 1], ['s5', 2]]) })
  const sessions = out.stories.flatMap(c => c.sessions)
  expect(sessions.find(c => c.id === 's3')).toMatchObject({ state: 'idle', watches: 1 })
  expect(sessions.find(c => c.id === 's5')).toMatchObject({ state: 'needs-you', watches: null })
  expect(sessions.filter(c => c.id !== 's3').every(c => c.watches === null)).toBe(true)
  expect(out.loose.every(c => c.watches === null)).toBe(true)
  expect(out.stories.find(c => c.story === 'chain')?.state).toBe(card('chain')?.state)
})

const UUID = (n: number): string => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
const until = NOW / 1000 + 3600
const BEFORE = {
  ...RUNNING,
  before: {
    at: NOW / 1000 - 2 * 3600,
    sessions: [
      { id: UUID(1), name: 'a-s1', cwd: '/w/app', pid: 11, pane: '%1', seen: 0, until },
      { id: UUID(2), name: '', cwd: '/w/notes/', pid: 12, pane: null, seen: 0, until },
      { id: UUID(3), name: 'c-s1', cwd: '/w/app', pid: 13, pane: '%2', seen: 0, until },
      { id: UUID(4), name: 'd-s1', cwd: '/w/app', pid: 14, pane: '%4', seen: 0, until },
      { id: UUID(5), name: 'e-s1', cwd: '/w/app', pid: 15, pane: '%5', seen: 0, until: NOW / 1000 - 1 },
      { id: UUID(6), name: 'f-s1', cwd: '/w/lib', pid: 16, pane: '%6', seen: 0, until },
    ],
  },
  back: { [UUID(3)]: 'c3' },
}
const RUN = { version: 1, result: 'partly', why: null, state: 'done', pid: 99999, bootId: 'boot-2', started: NOW / 1000 - 600, ended: NOW / 1000 - 500, ran: null }

test('the restore lists who ran before the boot and is missing: not back, not live, of no recorded close, still looked for', () => {
  const alive = () => true
  const booted = NOW - DAY
  expect(restoreOf(undefined, undefined, AGENTS, new Set(), NOW, booted, alive)).toBeNull()
  expect(restoreOf(JSON.stringify(RUNNING), undefined, AGENTS, new Set(), NOW, booted, alive)).toBeNull()
  // f-s1 started afresh in its place: the same name and folder
  const live = [...AGENTS, { kind: 'interactive', status: 'idle', name: 'f-s1', sessionId: 'f9', cwd: '/w/lib', pid: 61 }]
  // d-s1's close is recorded: a slice that ended on purpose
  const closed = parseStory('d', `## d-s1 · ${stamp(3 * HOUR)}\nSession: ${UUID(4)} · Repo: /w/app\nNext: none\n`, NOW)?.closedIds ?? []
  expect(closed).toEqual([UUID(4)])
  const tried = { ...RUN, sessions: [{ id: UUID(1), tried: true }] }
  const said = restoreOf(JSON.stringify(BEFORE), JSON.stringify(tried), live, new Set(closed), NOW, booted, alive)
  expect(said).toEqual({
    before: { at: NOW - 2 * HOUR, prepared: null },
    missing: [
      { id: UUID(1), name: 'a-s1', cwd: '/w/app', pane: '%1', restorable: true, tried: true, aside: false, role: null, story: null },
      { id: UUID(2), name: 'notes', cwd: '/w/notes/', pane: null, restorable: false, tried: false, aside: false, role: null, story: null },
    ],
    command: true,
    way: 'command',
    // a restore.json of a handoff before 0.57.0 says neither who asked nor of any login
    run: {
      state: 'done',
      started: NOW - 600_000,
      ended: NOW - 500_000,
      result: 'partly',
      said: null,
      by: null,
      sessions: [{ id: UUID(1), name: '', role: null, story: null, back: false, why: null, as: null, login: null }],
    },
    hold: null,
  })
  expect(restoreLine(said as NonNullable<typeof said>)).toMatch(
    /^2 sessions from before the restart missing · 1 in a tmux pane \(1 tried\) · `flowkit-capacity restore` brings them back · last restore \d\d:\d\d partly$/,
  )
  // a run of another boot tried nobody of this one
  const other = restoreOf(JSON.stringify(BEFORE), JSON.stringify({ ...tried, bootId: 'boot-1' }), live, new Set(closed), NOW, booted, alive)
  expect(other?.missing.map(s => s.tried)).toEqual([false, false])
  const prepared = (v: unknown) => restoreOf(JSON.stringify({ ...BEFORE, before: { ...BEFORE.before, prepared: v } }), undefined, live, new Set(), NOW, booted, alive)?.before?.prepared
  expect([prepared(true), prepared(false), prepared(undefined)]).toEqual([true, false, null])
  // without restore_cmd
  const bare = restoreOf(JSON.stringify({ ...BEFORE, command: false }), undefined, live, new Set(closed), NOW, booted, alive)
  expect([bare?.run, restoreLine(bare as NonNullable<typeof bare>)]).toEqual([null, '2 sessions from before the restart missing · 1 in a tmux pane · no restore_cmd in capacity.conf'])
  // flowkit's own way: launches wait only while its run is at work, from the run's start on
  const own = (run?: object) => restoreOf(JSON.stringify({ ...BEFORE, command: false, way: 'flowkit' }), run && JSON.stringify(run), live, new Set(closed), NOW, booted, alive)
  expect([own()?.way, own()?.command, own()?.hold, restoreLine(own() as NonNullable<typeof said>)]).toEqual([
    'flowkit', false, null, '2 sessions from before the restart missing · 1 in a tmux pane · `flowkit-capacity restore` brings them back'])
  expect(own({ ...tried, state: 'running', started: NOW / 1000 - 30 })?.hold).toEqual({ until: NOW - 30_000 + 15 * MIN })
  expect(own(tried)?.hold).toBeNull()
  expect(said?.way).toBe('command') // a handoff that says nothing of a way
})

test('a running.json written before the boot is turned as the pass would turn it, and a run whose worker is gone ended with no result', () => {
  const booted = NOW - 5 * MIN
  const written = {
    ...BEFORE,
    at: booted / 1000 - 60,
    running: [{ id: UUID(7), name: 'g-s1', cwd: '/w/app', pid: 17, pane: '%7' }],
    gone: [{ id: UUID(8), name: 'h-s1', cwd: '/w/app', pid: 18, pane: '%8', seen: booted / 1000 - 300 }],
    before: {
      ...BEFORE.before,
      turned: booted / 1000 - 7200,
      prepared: true, // of the boot before this one
      sessions: BEFORE.before.sessions.map(s => ({ ...s, role: 'slice', story: 'w', ...(s.name === 'a-s1' ? { aside: true } : {}) })),
    },
  }
  const running = { ...RUN, state: 'running', result: null, ended: null, started: NOW / 1000 - 30 }
  const said = restoreOf(JSON.stringify(written), JSON.stringify({ ...running, started: booted / 1000 - 120, sessions: [{ id: UUID(7), tried: true }] }), AGENTS, new Set(), NOW, booted, () => true)
  // the last pass's running and gone, then the old before not back and still looked for (c-s1 was back, e-s1 is past)
  expect(said?.before).toEqual({ at: booted - 60_000, prepared: null })
  expect(said?.missing.map(s => [s.name, s.tried, s.aside])).toEqual([
    ['g-s1', false, false],
    ['h-s1', false, false],
    ['a-s1', false, true],
    ['notes', false, false],
    ['d-s1', false, false],
    ['f-s1', false, false],
  ])
  // begun before this boot: its worker is gone whatever its pid
  expect({ ...said?.run, sessions: [] }).toEqual({ state: 'done', started: booted - 120_000, ended: null, result: null, said: null, by: null, sessions: [] })
  // the board turned the file itself: no role is known, and nothing holds
  expect([said?.missing.every(s => s.role === null && s.story === null), said?.hold]).toEqual([true, null])
  // of this boot: running while its worker lives, ended with no result once it is gone
  const now = (alive: boolean) => restoreOf(JSON.stringify(BEFORE), JSON.stringify(running), AGENTS, new Set(), NOW, NOW - DAY, () => alive)?.run
  expect(now(true)).toEqual({ state: 'running', started: NOW - 30_000, ended: null, result: null, said: null, by: null, sessions: [] })
  expect(now(false)).toEqual({ state: 'done', started: NOW - 30_000, ended: null, result: null, said: null, by: null, sessions: [] })
  expect(restoreLine({ before: null, missing: [], command: true, way: 'command', run: now(false) ?? null, hold: null })).toMatch(/^last restore \d\d:\d\d ended with no result$/)
  expect(restoreLine({ before: null, missing: [], command: true, way: 'command', run: now(true) ?? null, hold: null })).toMatch(/^restore running since \d\d:\d\d$/)
})

test('running.json and restore.json as handoff writes them (running, restore): one free with its Monitor, two missing, one tried', () => {
  const running = JSON.stringify(runningFile)
  const now = runningFile.at * 1000 + MIN
  const [[pid, entry]] = Object.entries(runningFile.background)
  const coord: Agent = { kind: 'interactive', status: 'busy', name: 'coord-1', sessionId: entry.session, cwd: '/Users/me/repo', pid: Number(pid) }
  const record = (at: number) => JSON.stringify({ pid: Number(pid), sessionId: entry.session, status: 'shell', statusUpdatedAt: at })
  expect(freeWatchesOf(running, record(entry.statusAt), coord, now)).toBe(1)
  expect(freeWatchesOf(running, record(entry.statusAt + 1), coord, now)).toBe(0)
  const closed = new Set(['00000000-0000-4000-8000-000000000004'])
  const said = restoreOf(running, JSON.stringify(restoreFile), [coord], closed, now, runningFile.boot * 1000, () => false)
  expect(said).toEqual({
    before: { at: runningFile.before.at * 1000, prepared: true },
    missing: [
      { id: '00000000-0000-4000-8000-000000000001', name: 'a-s1', cwd: '/Users/me/repo', pane: 'main:@1.%1', restorable: true, tried: false, aside: true, role: 'slice', story: 'a' },
      { id: '00000000-0000-4000-8000-000000000002', name: 'b-s1', cwd: '/Users/me/notes', pane: 'main:@1.%2', restorable: true, tried: true, aside: true, role: 'slice', story: 'b' },
    ],
    command: true,
    way: 'command',
    run: {
      state: 'done',
      started: restoreFile.started * 1000,
      ended: restoreFile.ended * 1000,
      result: 'partly',
      said: 'restored 1 window',
      by: 'prepared',
      sessions: [
        { id: '00000000-0000-4000-8000-000000000002', name: 'b-s1', role: 'slice', story: 'b', back: false, why: null, as: null, login: null },
        { id: '00000000-0000-4000-8000-000000000003', name: 'coord-1', role: 'coordinator', story: null, back: true, why: null, as: null, login: 'out' },
      ],
    },
    hold: null,
  })
  expect(restoreLine(said as NonNullable<typeof said>)).toMatch(/^2 sessions from before the restart missing \(2 slices\) · 2 in a tmux pane \(1 tried\) · `flowkit-capacity restore --beside` brings them back · /)
  // one started afresh in its place runs as another id; of a run in another boot nobody asks the login any more
  const [away, back] = restoreFile.sessions
  const afresh = restoreOf(running, JSON.stringify({ ...restoreFile, sessions: [away, { ...back, as: 'n1' }] }), [coord], closed, now, runningFile.boot * 1000, () => false)
  expect(afresh?.run?.sessions[1]).toEqual({ id: back?.id, name: 'coord-1', role: 'coordinator', story: null, back: true, why: null, as: 'n1', login: 'out' })
  const older = restoreOf(running, JSON.stringify({ ...restoreFile, bootId: 'boot-1' }), [coord], closed, now, runningFile.boot * 1000, () => false)
  expect([older?.run?.by, older?.run?.sessions.map(s => [s.back, s.login])]).toEqual(['prepared', [[false, null], [true, null]]])
})

test('after a restart launches wait for the sessions from before it until they are back, a restore ended, it is lifted or a quarter hour passed', () => {
  const booted = NOW - 10 * MIN
  const turned = booted / 1000 + 60 // the tick's first pass of the boot
  const until = turned * 1000 + 15 * MIN
  const file = { ...BEFORE, at: NOW / 1000 - 15, before: { ...BEFORE.before, turned } }
  type Case = { over?: object; run?: object; off?: object; now?: number; boot?: number; alive?: boolean }
  const hold = (c: Case = {}) =>
    restoreOf(
      JSON.stringify({ ...file, ...c.over }),
      c.run === undefined ? undefined : JSON.stringify({ ...RUN, ...c.run }),
      AGENTS,
      new Set(),
      c.now ?? NOW,
      'boot' in c ? c.boot : booted,
      () => c.alive ?? true,
      c.off === undefined ? undefined : JSON.stringify(c.off),
    )?.hold
  // a-s1, d-s1 and f-s1 ran in a tmux pane just before the boot and are missing
  expect(hold()).toEqual({ until })
  expect(hold({ now: until - 1 })).toEqual({ until })
  expect(hold({ now: until })).toBeNull()
  expect(hold({ over: { command: false } })).toBeNull()
  const carried = BEFORE.before.sessions.map(s => ({ ...s, carried: s.pane !== null }))
  expect(hold({ over: { before: { ...file.before, sessions: carried } } })).toBeNull()
  // a restore of this boot that ended, its worker gone too; not one that declined, one at work or one of another boot
  expect(hold({ run: { result: 'partly' } })).toBeNull()
  expect(hold({ run: { result: 'declined' } })).toEqual({ until })
  expect(hold({ run: { state: 'running', result: null, ended: null } })).toEqual({ until })
  expect(hold({ run: { state: 'running', result: null, ended: null }, alive: false })).toBeNull()
  expect(hold({ run: { bootId: 'boot-1' } })).toEqual({ until })
  // `flowkit-capacity restart-hold off` since the boot, by its time
  expect(hold({ off: { at: booted / 1000 + 120, by: 'you', bootId: 'x' } })).toBeNull()
  expect(hold({ off: { at: booted / 1000 - 120, by: 'you', bootId: 'x' } })).toEqual({ until })
  // the boot's first pass has not written the file, a turn of handoff 0.37.0, or the boot unknown: nothing holds
  expect(hold({ over: { at: booted / 1000 - 60 } })).toBeNull()
  expect(hold({ over: { before: BEFORE.before } })).toBeNull()
  expect(hold({ boot: undefined })).toBeNull()
  // while it holds, the CAPACITY line says so and shows no start before its end; the export's queue too
  const restore = restoreOf(JSON.stringify(file), undefined, AGENTS, new Set(), NOW, booted, () => true)
  const later = { ...(restore as NonNullable<typeof restore>), hold: { until: 1786704000000 } }
  expect(capacityParts(STATUS, STATUS.at * 1000, later).slice(0, 4)).toEqual([
    'slots 2/3',
    'cap test 1/1',
    `restart hold until ${at(1786704000)}: 3 sessions from before the restart not back`,
    `queued 1 (next ~${at(1786704000)})`,
  ])
  expect(capacityParts(STATUS, STATUS.at * 1000, { ...later, hold: { until: 1786700500000 } })[3]).toBe(`queued 1 (next ~${at(1786703100)})`)
  expect(capacityParts(STATUS, STATUS.at * 1000, { ...later, hold: null })).toEqual(capacityParts(STATUS, STATUS.at * 1000))
  const first = STATUS.queue[0] as CapacityStatus['queue'][number]
  const waiting = { ...first, id: 8, eta: null, waits: 'server' }
  expect(exportOf(stories(), snap(), { status: { ...STATUS, queue: [first, waiting] }, restore: later }).capacity?.queue.map(q => q.eta)).toEqual([
    1786704000000,
    null,
  ])
  expect(exportOf(stories(), snap(), { status: STATUS, restore: { ...later, hold: { until: 1786700500000 } } }).capacity?.queue[0]?.eta).toBe(1786703100000)
})

test('the RESTORE line counts the missing by role once every role is known, and says what a restore_cmd that declined said', () => {
  const session = { cwd: '/w/app', pane: '%1', restorable: true, tried: false, aside: false, story: null }
  const missing = (...roles: (string | null)[]) => roles.map((role, n) => ({ ...session, id: UUID(n), name: `s${n}`, role }))
  const line = (roles: (string | null)[], run: RestoreRun | null = null, booted?: number) =>
    restoreLine({ before: { at: NOW - HOUR, prepared: false }, missing: missing(...roles), command: true, way: 'command', run, hold: null }, booted)
  expect(line(['slice', 'coordinator', 'slice'])).toBe('3 sessions from before the restart missing (1 coordinator, 2 slices) · 3 in a tmux pane · `flowkit-capacity restore` brings them back')
  expect(line(['one-off', 'reporter', 'one-off', 'slice'])).toMatch(/^4 sessions from before the restart missing \(1 slice, 1 reporter, 2 one-offs\) · /)
  expect(line(['slice', null])).toMatch(/^2 sessions from before the restart missing · /)
  expect(line(['slice', 'helper'])).toMatch(/^2 sessions from before the restart missing · /)
  const declined: RestoreRun = { state: 'done', started: NOW - 2 * MIN, ended: NOW - MIN, result: 'declined', said: 'a tmux server runs already', by: 'prepared', sessions: [] }
  expect(line(['slice', 'slice'], declined, NOW - HOUR)).toBe(
    `2 sessions from before the restart missing (2 slices) · 2 in a tmux pane · restore_cmd declined at ${at(NOW / 1000 - 60)}: a tmux server runs already`,
  )
  expect(line(['slice'], { ...declined, said: null }, NOW - HOUR)).toBe(`1 session from before the restart missing (1 slice) · 1 in a tmux pane · restore_cmd declined at ${at(NOW / 1000 - 60)}`)
  // one of an older boot: the hint stays, and the run is told as any other
  expect(line(['slice'], declined, NOW - MIN)).toBe(
    `1 session from before the restart missing (1 slice) · 1 in a tmux pane · \`flowkit-capacity restore\` brings them back · last restore ${at(NOW / 1000 - 120)} declined`,
  )
})

test('the RESTORE line names `restore --beside` for the sessions put aside when tmux started empty', () => {
  const session = (n: number, isAside: boolean, isInPane = true) => ({
    id: UUID(n), name: `s${n}`, cwd: '/w/app', pane: isInPane ? '%1' : null, restorable: isInPane, tried: false, aside: isAside, role: null, story: null,
  })
  const hint = (command: boolean, ...missing: ReturnType<typeof session>[]) =>
    restoreLine({ before: { at: NOW - HOUR, prepared: false }, missing, command, way: command ? 'command' : null, run: null, hold: null }).split(' · ')[2]
  expect(hint(true, session(1, true), session(2, true))).toBe('`flowkit-capacity restore --beside` brings them back')
  expect(hint(true, session(1, true), session(2, false), session(3, false))).toBe('`flowkit-capacity restore` brings back 2, with `--beside` the 1 put aside too')
  // one that ran in no pane comes back by neither
  expect(hint(true, session(1, true, false), session(2, false))).toBe('`flowkit-capacity restore` brings them back')
  expect(hint(false, session(1, true))).toBe('no restore_cmd in capacity.conf')
})

test("a session's limit is the retry record of its live process, as handoff wrote it (limit-records)", () => {
  for (const c of limitRecords) expect([c.case, limitOf(c.record, c.pid, c.now * 1000, c.waiter, c.account)]).toEqual([c.case, c.limit])
})

test("a session's refused is the refusal record of its live process its turn ended on, as handoff wrote it (refused-records)", () => {
  for (const c of refusedRecords) expect([c.case, refusedOf(c.record, c.pid)]).toEqual([c.case, c.refused])
  expect(refusedOf({ since: 1, pid: 7, tool: 'Bash' }, 7)).toBeNull()
  expect(refusedOf('{"since": 1}', 7)).toBeNull()
  expect(refusedOf({ since: 1, pid: 7, tool: 'Bash', command: 'ls' }, undefined)).toBeNull()
})

test('the request URLs a step writes out are the ones the watch poller asks the forge about (request-urls)', () => {
  for (const c of requestUrls) {
    const story = parseStory('u', close('u-s1', HOUR, 'none', `FOR ME\n1. ${c.text}\n`), NOW) as Story
    const step = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories[0]?.steps[0]
    expect([c.case, step?.requests.filter(r => /^https?:/i.test(r.ref)).map(r => r.url)]).toEqual([c.case, c.urls])
  }
})

test('a request no watch looks at takes what the forge answered the poller; a failed ask is unknown with its words, never open', () => {
  const U = (n: number): string => `${GL}/${n}`
  const s = (msAgo: number): number => (NOW - msAgo) / 1000
  const steps = [21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31].map((n, i) => `${i + 1}. Merge ${U(n)}.`).join('\n')
  const story = parseStory(
    'fg',
    close('fg-s1', 6 * HOUR, 'none', `FOR ME\n${steps}\n`) +
      watchSection('fg!26', 5 * HOUR, 'no result in 6 h (last answer: running)', U(26), 'none', 'FOR ME - nothing') +
      watchSection('fg!28', 5 * HOUR, 'watch broken: glab: 401 Unauthorized', U(28), 'none', 'FOR ME - nothing') +
      watchSection('fg!29', 5 * HOUR, 'merged; main pipeline green', U(29), 'none', 'FOR ME - nothing') +
      watchSection('fg!30', 5 * HOUR, 'no result in 6 h (last answer: error: glab: 401 Unauthorized)', U(30), 'none', 'FOR ME - nothing'),
    NOW,
  ) as Story
  const forge = {
    version: 1,
    requests: {
      [U(21)]: { state: 'merged', answered: s(2 * HOUR), asked: s(2 * HOUR), error: null },
      [U(22)]: { state: 'closed', answered: s(HOUR), asked: s(HOUR), error: null },
      [U(23)]: { state: 'open', answered: s(5 * MIN), asked: s(5 * MIN), error: null },
      [U(24)]: { state: 'open', answered: s(40 * MIN), asked: s(40 * MIN), error: null },
      [U(25)]: { state: null, answered: null, asked: s(3 * MIN), error: '/usr/local/bin/glab: 401 Unauthorized' },
      [U(26)]: { state: null, answered: null, asked: s(2 * MIN), error: 'no answer in 15 s' },
      [U(29)]: { state: null, answered: null, asked: s(MIN), error: 'no answer in 15 s' },
    },
  }
  const arm = { ...status.watches[0], name: 'fg!27', story: 'fg', url: U(27), polled: s(MIN), answer: 'error: glab: 401 Unauthorized' }
  const merged = { ...arm, name: 'fg!31', url: U(31), phase: 'target' }
  const out = exportOf([story], buildSnapshot([story], [], new Map(), NOW), { status: { ...status, watches: [arm, merged] }, forge })
  const seen = Object.fromEntries(
    (out.stories[0]?.steps ?? []).flatMap(st =>
      st.requests.map(r => [r.number, { state: r.state, source: r.source, seenBy: r.seenBy, seenAt: r.seenAt, watched: r.watched, askedAt: r.askedAt, askError: r.askError }]),
    ),
  )
  const none = { source: null, seenBy: null, seenAt: null }
  expect(seen).toEqual({
    21: { state: 'merged', source: 'forge', seenBy: 'forge', seenAt: NOW - 2 * HOUR, watched: false, askedAt: NOW - 2 * HOUR, askError: null },
    22: { state: 'closed', source: 'forge', seenBy: 'forge', seenAt: NOW - HOUR, watched: false, askedAt: NOW - HOUR, askError: null },
    23: { state: 'open', source: 'forge', seenBy: 'forge', seenAt: NOW - 5 * MIN, watched: false, askedAt: NOW - 5 * MIN, askError: null },
    // an open the poller heard 40 minutes ago is old: nothing says it now
    24: { state: 'unknown', ...none, watched: false, askedAt: NOW - 40 * MIN, askError: null },
    25: { state: 'unknown', ...none, watched: false, askedAt: NOW - 3 * MIN, askError: '/usr/local/bin/glab: 401 Unauthorized' },
    // an ended watch's open, older than the failed ask
    26: { state: 'unknown', ...none, watched: false, askedAt: NOW - 2 * MIN, askError: 'no answer in 15 s' },
    // an open watch whose last ask failed
    27: { state: 'unknown', ...none, watched: true, askedAt: NOW - MIN, askError: 'glab: 401 Unauthorized' },
    // one that watches the target branch after the merge: merged stands, whatever its last ask of that branch
    31: { state: 'merged', source: 'watch', seenBy: 'fg!31', seenAt: NOW - MIN, watched: true, askedAt: null, askError: null },
    // a broken watch's line, or one whose last answer was an error, says no state
    28: { state: 'unknown', ...none, watched: false, askedAt: null, askError: null },
    30: { state: 'unknown', ...none, watched: false, askedAt: null, askError: null },
    // merged stands against a failed ask after it
    29: { state: 'merged', source: 'watch', seenBy: 'fg!29', seenAt: NOW - 5 * HOUR, watched: false, askedAt: NOW - MIN, askError: null },
  })
  // a file of another version is none
  const old = exportOf([story], buildSnapshot([story], [], new Map(), NOW), { forge: { ...forge, version: 2 } })
  expect(old.stories[0]?.steps.flatMap(st => st.requests).find(r => r.number === 21)?.state).toBe('unknown')
})

test('a step asks for its one request alone, or for more: a second half, two requests, an aside or another act', () => {
  const story = parseStory('rq', REQUESTS, NOW) as Story
  const steps = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories[0]?.steps ?? []
  const only = Object.fromEntries(steps.map(s => [s.text.slice(0, 24), s.asksOnly]))
  expect(only).toEqual({
    'Review and merge !12 (ap': `${GL}/12`,
    'Give the merge word for ': `${GL}/12`,
    'Merge !12, then QA the b': null,
    'Merge app!12 and PR #7.': null,
    'Look at !99 on the dev s': null,
    'Review and merge !12 (de': null,
    'Take !12 out of Draft.': null,
    'Once the release is out,': null,
    'Optional: tidy the old b': null,
    'Nothing now. The pin fol': null,
    'After your device test, ': null,
    'Approve PR 7: it makes t': null,
    '1. auto-merge is off: ht': null,
    '1. merged; main pipeline': null,
  })
  // a bare number beside the request is a second thing asked for; the step's own leading number is not
  const more = parseStory(
    'nr',
    close('nr-s1', 2 * HOUR, 'none', `PR: ${GH}/7\n\nFOR ME - 1. Merge PR 7.\n`) +
      close('nr-s2', HOUR, 'none', 'FOR ME\n1. Merge PRs 7 and 8.\n2. Review PR 7, 8.\n3. Merge PR 7 and #8.\n4. Merge PR 7. Unblocks s3.\n'),
    NOW,
  ) as Story
  expect(exportOf([more], buildSnapshot([more], [], new Map(), NOW)).stories[0]?.steps.map(s => [s.text, s.asksOnly])).toEqual([
    ['Merge PRs 7 and 8.', null],
    ['Review PR 7, 8.', null],
    ['Merge PR 7 and #8.', null],
    // what it unblocks is a sentence that only explains
    ['Merge PR 7. Unblocks s3.', `${GH}/7`],
    ['1. Merge PR 7.', `${GH}/7`],
  ])
})

test('a line of a watch says so, with its request; a red after the merge is an alarm, a block is a notice', () => {
  const story = parseStory('rq', REQUESTS, NOW) as Story
  const steps = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories[0]?.steps ?? []
  const watched = steps.filter(s => s.watch !== null).map(s => [s.watch?.name, s.watch?.alarm, s.watch?.request?.url, s.watch?.request?.state])
  expect(watched).toEqual([
    ['app!12#2', true, `${GL}/12`, 'merged'],
    ['app!12', false, `${GL}/12`, 'merged'],
  ])
  expect(steps.filter(s => s.watch === null)).toHaveLength(12)
  // the alarm names no request of its own: the watch's is the one it is about
  expect(steps.find(s => s.watch?.alarm === true)?.requests).toEqual([])
  // a watch of a branch or a command has no request to outgrow its line: the line stands, an alarm
  const cut = `## cut · ${stamp(HOUR)}\nWatch: no result in 6 h (last answer: not yet) 13:00 · 361 min\nNext: none\nDONE - nothing new\nFOR ME - 1. no result in 6 h (last answer: not yet): cut\nOPEN - no result in 6 h\nLEFT - nothing\n`
  const branch = parseStory('br', `# br\n\n${cut}`, NOW) as Story
  expect(exportOf([branch], buildSnapshot([branch], [], new Map(), NOW)).stories[0]?.steps.map(s => s.watch)).toEqual([
    { name: 'cut', request: null, alarm: true },
  ])
})

test('every line a watch writes is read as handoff\'s fixture says: an alarm, or a notice its request outgrows', () => {
  for (const { case: name, section, alarm } of watchLineCases) {
    const story = parseStory('st', `# st\n\n${section}`, NOW) as Story
    const [step, ...more] = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories[0]?.steps ?? []
    const request = section.includes('\nWatch: ') && /· (https:\S+merge_requests\/12)$/m.test(section) ? 'https://gitlab.com/g/p/-/merge_requests/12' : null
    expect([name, more.length, step?.watch?.name, step?.watch?.alarm, step?.watch?.request?.url ?? null]).toEqual([
      name,
      0,
      section.slice(3, section.indexOf(' · ')),
      alarm,
      request,
    ])
  }
})

test('a step that waits on something it names, an optional one and a nothing-now line say why they can wait', () => {
  const story = parseStory('rq', REQUESTS, NOW) as Story
  const steps = exportOf([story], buildSnapshot([story], [], new Map(), NOW)).stories[0]?.steps ?? []
  const later = Object.fromEntries(steps.filter(s => s.later.length > 0).map(s => [s.text.slice(0, 24), s.later]))
  expect(later).toEqual({
    'Once the release is out,': ['waits'],
    'Optional: tidy the old b': ['optional'],
    'Nothing now. The pin fol': ['nothing-now'],
  })
  // `once` as "one time" and `as soon as possible` name nothing to wait on
  const once = parseStory(
    'on',
    close(
      'on-s1',
      HOUR,
      'none',
      'FOR ME\n1. Open the app once and look.\n2. Run it once (as root).\n3. Run the migration once on staging.\n4. Sign in once more.\n' +
        '5. Rotate the key as soon as possible.\n6. The card shows the time at once.\n7. Merge it once the pipeline is green.\n' +
        '8. Test it as soon as the build is out.\n',
    ),
    NOW,
  ) as Story
  const waits = exportOf([once], buildSnapshot([once], [], new Map(), NOW)).stories[0]?.steps.filter(s => s.later.length > 0)
  expect(waits?.map(s => [s.text, s.later])).toEqual([
    ['Merge it once the pipeline is green.', ['waits']],
    ['Test it as soon as the build is out.', ['waits']],
  ])
})

test('the ticks file is read by its version, and a step of the export says whether it is ticked', () => {
  const file = (ticks: unknown, version: unknown = 1): string => JSON.stringify({ version, ticks })
  expect(ticksOf(undefined)).toEqual({})
  expect(ticksOf(file({ 'a|s|x': true, 'a|s|y': false, 'a|s|z': 1 }))).toEqual({ 'a|s|x': true })
  expect(ticksOf(JSON.stringify({ version: 1, ticks: {}, later: [1] }))).toEqual({})
  for (const text of ['', '{', 'null', '[]', file({ 'a|s|x': true }, 2), file({}, '1'), file(null), file(['a|s|x']), file('x'), '{"ticks": {}}']) {
    expect(ticksOf(text)).toBeUndefined()
  }
  const steps = (ticks?: Record<string, true>, tickedAt?: Record<string, number>) =>
    exportOf(stories(), snap(), { ticks, tickedAt }).stories.find(s => s.story === 'chain')?.steps ?? []
  const [first, second] = steps()
  expect(Object.keys(first ?? {})).toEqual(['key', 'text', 'from', 'at', 'id', 'requests', 'asksOnly', 'watch', 'later', 'askedBy', 'message', 'parts', 'origin', 'checked', 'starts', 'neededBy', 'after', 'placed', 'before', 'unlocks', 'replaces', 'order'])
  expect(steps({ [second?.key ?? '']: true, 'gone|s|x': true }).map(s => [s.key === second?.key, 'ticked' in s && s.ticked])).toEqual([
    [false, false],
    [true, true],
    [false, false],
  ])
  expect(steps({}).every(s => 'ticked' in s && s.ticked === false && s.tickedAt === null && s.sentAt === null)).toBe(true)
  // the time of a tick: of a key that is ticked alone, null for one board 0.4.0 set
  const both = { [second?.key ?? '']: 5, [first?.key ?? '']: 6 }
  expect(steps({ [second?.key ?? '']: true }, both).map(s => 'tickedAt' in s && s.tickedAt)).toEqual([null, 5, null])
  expect(steps({ [second?.key ?? '']: true }).map(s => 'tickedAt' in s && s.tickedAt)).toEqual([null, null, null])
})

test('the times of the ticks are those of the keys the file holds ticked, and none of another file', () => {
  const file = (at: unknown, ticks: unknown = { 'a|s|x': true, 'a|s|y': true }, version = 1): string => JSON.stringify({ version, ticks, at })
  expect(tickTimesOf(undefined)).toEqual({})
  expect(tickTimesOf(JSON.stringify({ version: 1, ticks: { 'a|s|x': true } }))).toEqual({})
  // board 0.4.0 kept the time of a key it unticked; a value that is no time is none
  expect(tickTimesOf(file({ 'a|s|x': 5, 'a|s|z': 7, 'a|s|y': '6' }))).toEqual({ 'a|s|x': 5 })
  for (const at of [null, [5], 'x', 5]) expect(tickTimesOf(file(at))).toEqual({})
  expect(tickTimesOf(file({ 'a|s|x': 5 }, { 'a|s|x': true }, 2))).toEqual({})
  expect(tickTimesOf('{')).toEqual({})
})

test('the store and the file are brought together by what the store gained and lost since the last time', () => {
  const file = (...keys: string[]): string => JSON.stringify({ version: 1, ticks: Object.fromEntries(keys.map(k => [k, true])) })
  const set = (...keys: string[]): Record<string, true> => Object.fromEntries(keys.map(k => [k, true as const]))
  const told = (text: string | undefined, store: string[], base: string[]) => {
    const { isRead, ticks, tick, untick } = mergeTicks(text, set(...store), set(...base))
    return [isRead, Object.keys(ticks).sort(), tick, untick]
  }
  // no file yet: every tick of the store is new to it, whatever the base says
  expect(told(undefined, ['a', 'b'], [])).toEqual([true, ['a', 'b'], ['a', 'b'], []])
  expect(told(undefined, ['a'], ['a', 'b'])).toEqual([true, ['a'], ['a'], []])
  // settled: nothing to tell
  expect(told(file('a', 'b'), ['a', 'b'], ['a', 'b'])).toEqual([true, ['a', 'b'], [], []])
  // the release before ticked c and unticked a
  expect(told(file('a', 'b'), ['b', 'c'], ['a', 'b'])).toEqual([true, ['b', 'c'], ['c'], ['a']])
  // the file gained d and lost b through the command: the store has nothing to say against it
  expect(told(file('a', 'd'), ['a', 'b'], ['a', 'b'])).toEqual([true, ['a', 'd'], [], []])
  // both at once, on different steps
  expect(told(file('a', 'd'), ['b', 'c'], ['a', 'b'])).toEqual([true, ['c', 'd'], ['c'], ['a']])
  // the same step ticked on both sides, and unticked on both
  expect(told(file('a', 'c'), ['a', 'c'], ['a'])).toEqual([true, ['a', 'c'], [], []])
  expect(told(file(), [], ['a'])).toEqual([true, [], [], []])
  // a store that was never brought together: only ticks come of it, no untick
  expect(told(file('d'), ['a'], [])).toEqual([true, ['a', 'd'], ['a'], []])
  // a file this release cannot read: the store alone, and nothing told
  expect(told(JSON.stringify({ version: 2, ticks: { d: true } }), ['a'], ['a', 'b'])).toEqual([false, ['a'], [], []])
  expect(told('{', ['a'], [])).toEqual([false, ['a'], [], []])
})

const TICKS_FILE = '/home/n/.claude/flowkit/board-ticks.json'

const stubWorld = (on: On, agentsOut: string = JSON.stringify(AGENTS), capacity: CapacityStatus = STATUS, parked?: string) => {
  const commands: CommandSpec[] = []
  const store: Record<string, unknown> = {}
  // `flowkit-board tick`, `untick` and `carry` as scripts/ticks.mjs does them, once a test says the
  // command runs: a file a tick creates is born carried, and a carry runs once per file
  const verb = { isThere: false, runs: 0, carries: 0, script: '' }
  // `flowkit-start done` as a test says it answers
  const starter = { argv: [] as (readonly string[])[], run: (_: string) => ({ exitCode: 127, stdout: '', stderr: 'sh: flowkit-start: not found\n' }) }
  const tell = (name: string, keys: readonly string[]) => {
    const text = files[TICKS_FILE]
    const held = ticksOf(text)
    if (held === undefined) return { exitCode: 1, stdout: '', stderr: 'no ticks file of version 1' }
    const next: Record<string, true> = { ...held }
    for (const key of keys) {
      if (name === 'tick') next[key] = true
      else delete next[key]
    }
    files[TICKS_FILE] = JSON.stringify({ ...(text === undefined ? { carry: { at: NOW, keys: [] } } : JSON.parse(text)), version: 1, ticks: next })
    return { exitCode: 0, stdout: files[TICKS_FILE], stderr: '' }
  }
  const carry = () => {
    const text = files[TICKS_FILE]
    const held = ticksOf(text)
    if (held === undefined) return { exitCode: 1, stdout: '', stderr: 'no ticks file of version 1' }
    if (!isCarryDue(text)) return { exitCode: 0, stdout: text ?? '', stderr: '' }
    const found = Object.entries(files).flatMap(([path, body]) => {
      const name = /\/stories\/([^/]+)\.md$/.exec(path)?.[1]
      const story = name === undefined || name.endsWith('.tests') ? undefined : parseStory(name, body, 0)
      return story === undefined ? [] : [story]
    })
    const keys = carryOf(found, held)
    files[TICKS_FILE] = JSON.stringify({ ...JSON.parse(text ?? '{}'), ticks: { ...held, ...Object.fromEntries(keys.map(k => [k, true])) }, carry: { at: NOW, keys } })
    return { exitCode: 0, stdout: files[TICKS_FILE], stderr: '' }
  }
  const files: Record<string, string> = {
    '/home/n/.claude/stories/chain.md': CHAIN,
    '/home/n/.claude/stories/chain.tests.md': QUEUE,
    '/home/n/.claude/stories/needy.md': close('n-s1', 30 * MIN, 'started n-s2'),
    '/home/n/.claude/stories/fin.md': close('x-s1', 6 * HOUR, 'none', 'FOR ME\n- Push main.\n'),
    '/home/n/.claude/stories/draft.md': 'a prompt draft with FOR ME in it, no close section\n',
    '/home/n/.claude/session-stats/s5.json': JSON.stringify({ ctx_pct: 61, cost_usd: 141.2 }),
    '/home/n/.claude/session-stats/s1.json': '{"ctx_pct": 4',
    // written now, its launch expected ten minutes on
    '/home/n/.claude/capacity/status.json': JSON.stringify({ ...capacity, at: NOW / 1000, queue: capacity.queue.map(q => ({ ...q, eta: NOW / 1000 + 600 })) }),
    ...(parked === undefined ? {} : { '/home/n/.claude/flowkit/parked.json': parked }),
  }
  const mtimes: Record<string, number> = {
    'chain.md': NOW - 20 * MIN,
    'chain.tests.md': NOW,
    'needy.md': NOW - 30 * MIN,
    'fin.md': NOW - 6 * HOUR,
    'draft.md': NOW,
  }
  mock.env(on, { HOME: '/home/n' })
  mock.clock(on, { now: NOW })
  on('store.get', (_, e) => ({ value: store[e.key] }))
  on('store.set', (_, e) => {
    store[e.key] = e.value
    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => {
    commands.push(e)
    return { value: { command: e.name } }
  })
  on('session.id', () => ({ value: 's3' }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.usage', () => ({
    value: {
      startedAt: NOW - HOUR,
      context: { window: 1_000_000 },
      rateLimits: [{ kind: 'five_hour', percentUsed: 51, resetsAt: new Date(NOW + 2 * HOUR + 14 * MIN).toISOString() }],
    },
  }))
  on('process.run', (_, e) => {
    if (e.argv.join(' ').includes('claude agents --json --all')) {
      return { value: { exitCode: 0, stdout: agentsOut, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    }
    if (e.argv.at(-1) === 'carry' && e.argv.at(-2)?.endsWith('/plugins/board/bin/flowkit-board') === true) {
      verb.carries += 1
      if (!verb.isThere) return { value: { exitCode: 127, stdout: '', stderr: 'needs bun', isStdoutTruncated: false, isStderrTruncated: false } }
      return { value: { ...carry(), isStdoutTruncated: false, isStderrTruncated: false } }
    }
    if (e.argv[2]?.includes('flowkit-start') === true) {
      starter.argv.push(e.argv)
      return { value: { isStdoutTruncated: false, isStderrTruncated: false, ...starter.run(e.argv[4] ?? '') } }
    }
    const [board, name, from] = e.argv.slice(-3)
    if (board?.endsWith('/plugins/board/bin/flowkit-board') !== true || from !== '-') return { deny: `unexpected ${e.argv.join(' ')}` }
    verb.runs += 1
    verb.script = e.argv[2] ?? ''
    if (!verb.isThere) return { value: { exitCode: 127, stdout: '', stderr: 'needs bun', isStdoutTruncated: false, isStderrTruncated: false } }
    return { value: { ...tell(name ?? '', JSON.parse(e.init?.stdin ?? '[]') as string[]), isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('fs.exists', (_, e) => ({ value: files[e.path] !== undefined }))
  on('fs.list', (_, e) =>
    e.path === '/home/n/.claude/flowkit/waiting'
      ? { value: Object.keys(files).filter(f => f.startsWith(`${e.path}/`)).map(f => ({ name: f.slice(e.path.length + 1), kind: 'file' as const, size: 1, mtimeMs: 0, isLink: false })) }
      : e.path === '/home/n/.claude/stories'
      ? {
          value: [
            ...Object.keys(mtimes).map(name => ({ name, kind: 'file' as const, size: 1, mtimeMs: mtimes[name] ?? 0, isLink: false })),
            { name: 'assets', kind: 'dir' as const, size: 0, mtimeMs: 0, isLink: false },
          ],
        }
      : { deny: `unexpected ${e.path}` },
  )
  on('fs.read', (_, e) => {
    const text = files[e.path]
    return text === undefined ? { deny: `ENOENT ${e.path}` } : { value: text }
  })
  return { commands, store, files, mtimes, verb, tell, starter }
}

const run = { args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 120 } } as const

test('/board, /where and /forme register as immediate and answer from the stubbed machine', async ($, on) => {
  const { commands } = stubWorld(on)
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  expect(commands.map(c => [c.name, c.immediate])).toEqual([
    ['board', true],
    ['where', true],
    ['forme', true],
  ])

  const board = (await $.command.run({ ...run, command: 'where' })).text ?? ''
  const lines = board.split('\n')
  expect(lines[0]).toContain('live: 2 need you, 1 working')
  expect(board).toMatch(/\n! (n-s2|brain-55) .*NEEDS YOU/)
  expect(board).toMatch(/\n\* c-s3 +working +20m +app\n/)
  expect(board).toContain('  5-hour    51%  resets in 2h 14m')
  expect(board).toContain('STORIES  1 need you, 0 stalled, 1 running, 1 done')
  expect(board).toMatch(
    /\n\nCAPACITY {2}slots 2\/3 · cap test 1\/1 · queued 1 \(next ~\d\d:\d\d\) · emulator: you, test hold until .*\n(?: {10}\S.*\n)*WATCHES {3}app!12 · demo · pending · armed \d\d:\d\d\n {10}lib!9 · side · fixing \(side-fix-1 started\) · armed \d\d:\d\d\n {10}lib!10 · next · waiting-base \(lib!9\) · armed \d\d:\d\d\n {10}rerun-cut · rerun · waiting-at \(from \d{4}-\d\d-\d\d \d\d:\d\d\) · armed \d\d:\d\d\n {10}smoke-up · smoke · pending · armed \d\d:\d\d\n\nSTORIES /,
  )
  expect(board).not.toContain('draft')
  expect(board).toMatch(
    /\n {2}chain +running .*\n {4}test queue\n {6}Login screen {5}!93 {2}iPhone 15 {2}ready to test {2}14:30\n {6}Settings toggle {2}!94 {2}Pixel 8 {4}building {7}15:10\n {6}Vehicles list\n/,
  )
  expect(board.match(/test queue/g)?.length).toBe(1)
  for (const line of lines) expect(line.length).toBeLessThanOrEqual(100)

  const steps = (await $.command.run({ ...run, command: 'forme' })).text ?? ''
  expect(steps).toContain('  1. Merge the branch when you choose.')
  expect(steps).toContain('  1. Push main.')
  const one = (await $.command.run({ ...run, command: 'forme', args: ' fin ' })).text ?? ''
  expect(one).toContain('FOR ME  the steps of fin')
  expect(one).not.toContain('Merge the branch')
})

test('/where counts a story with an open watch as running, though its last close says Next: none', async ($, on) => {
  const watch = { ...(STATUS.watches[0] as CapacityStatus['watches'][number]), name: 'app!3', story: 'fin' }
  stubWorld(on, JSON.stringify(AGENTS), { ...STATUS, watches: [watch] })
  const board = (await $.command.run({ ...run, command: 'where' })).text ?? ''
  expect(board).toContain('STORIES  1 need you, 0 stalled, 2 running, 0 done')
  expect(board).toMatch(/\nWATCHES {3}app!3 · fin · pending · armed \d\d:\d\d\n\nSTORIES /)
})

test('/where names the start-up prompt a story is parked at', async ($, on) => {
  const pane = { pane: '%7', tab: 'fin', index: '1', story: 'fin', line: 'Accessing workspace:', since: NOW / 1000 - 90 }
  stubWorld(on, JSON.stringify(AGENTS), STATUS, JSON.stringify({ at: NOW / 1000, panes: [pane] }))
  const board = (await $.command.run({ ...run, command: 'where' })).text ?? ''
  expect(board).toContain('STORIES  2 need you, 0 stalled, 1 running, 0 done')
  expect(board).toMatch(/\n {2}fin +NEEDS YOU .*\n +parked at a start-up prompt: Accessing workspace:\n/)
})

test('a section that cannot be read says so and the rest of the board still prints', async ($, on) => {
  mock.env(on, { HOME: '/home/n' })
  mock.clock(on, { now: NOW })
  on('store.get', () => ({ value: undefined }))
  on('session.id', () => ({ value: 's3' }))
  on('session.usage', () => ({ deny: 'no ledger' }))
  on('process.run', () => ({
    value: { exitCode: 127, stdout: '', stderr: 'claude: not found', isStdoutTruncated: false, isStderrTruncated: false },
  }))
  on('fs.list', (_, e) => ({ deny: e.path.endsWith('/.claude/stories') ? 'EACCES' : 'ENOENT' }))

  const board = (await $.command.run({ ...run, command: 'where' })).text ?? ''
  expect(board).toContain('SESSIONS  `claude agents --json` did not answer')
  expect(board).toContain('no reading yet')
  expect(board).toContain('STORIES  ~/.claude/stories could not be read')
})

test('no stories directory yet is no story, not an error', async ($, on) => {
  mock.env(on, { HOME: '/home/n' })
  mock.clock(on, { now: NOW })
  on('store.get', () => ({ value: undefined }))
  on('session.id', () => ({ value: 's3' }))
  on('session.usage', () => ({ deny: 'no ledger' }))
  on('process.run', () => ({
    value: { exitCode: 0, stdout: '[]', stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
  }))
  on('fs.list', () => ({ deny: 'ENOENT' }))
  const board = (await $.command.run({ ...run, command: 'where' })).text ?? ''
  expect(board).toContain('STORIES  0 need you, 0 stalled, 0 running, 0 done')
})

test('an answer that is not a list of sessions costs only the sessions block', async ($, on) => {
  stubWorld(on, '{"error":"busy"}')
  const board = (await $.command.run({ ...run, command: 'where' })).text ?? ''
  expect(board).toContain('SESSIONS  `claude agents --json` did not answer')
  expect(board).toContain('STORIES  0 need you, 2 stalled, 0 running, 1 done')
})

test('the pane says which working session only keeps watches, and who from before the restart is missing', async ($, on) => {
  const agents = AGENTS.map(a => (a.sessionId === 's3' ? { ...a, pid: 703 } : a))
  const { files } = stubWorld(on, JSON.stringify(agents))
  files['/home/n/.claude/capacity/running.json'] = JSON.stringify(BEFORE)
  files['/home/n/.claude/sessions/703.json'] = SHELL
  files['/home/n/.claude/capacity/restore.json'] = JSON.stringify({ ...RUN, sessions: [{ id: UUID(1), tried: true }] })
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  await $.command.run({ ...run, command: 'board' })
  const ui = await $.ui.mount({
    plugin: 'board',
    surface: 'terminal',
    component: 'Pane',
    requestId: 'board',
    props: { title: 'Board', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
    viewport: { columns: 100, rows: 40, isFullscreen: true },
  })
  const all = (await ui.findAll({ type: 'Text' })).map(t => t.text).join('\n')
  expect(all).toContain('c-s3 · working · free, 1 watch only')
  expect(all).toMatch(/RESTORE 4 sessions from before the restart missing · 3 in a tmux pane \(1 tried\) · `flowkit-capacity restore` brings them back · last restore \d\d:\d\d partly/)
})

test('the pane says who waits for a step, and shows a session that stopped ten minutes ago with its last words, in grey', async ($, on) => {
  const sid = UUID(5)
  const agents = [
    ...AGENTS.map(a => (a.sessionId === 's3' ? { ...a, pid: 703 } : a)),
    { kind: 'interactive', status: 'idle', name: 'w-s1', sessionId: sid, pid: 710, startedAt: NOW - HOUR },
    { kind: 'interactive', status: 'idle', name: 'w-s2', sessionId: 's11', pid: 711, startedAt: NOW - HOUR },
    { kind: 'interactive', status: 'idle', name: 'w-s3', sessionId: 's12', pid: 712, startedAt: NOW - HOUR },
    { kind: 'interactive', status: 'idle', name: 'w-s4', sessionId: 's13', pid: 713, startedAt: NOW - HOUR },
    { kind: 'interactive', status: 'idle', name: 'w-s5', sessionId: 's14', pid: 714, startedAt: NOW - HOUR },
  ]
  const { files, mtimes } = stubWorld(on, JSON.stringify(agents))
  mtimes['waits.md'] = NOW - 5 * MIN
  const launched = ['w-s1', 'w-s2', 'w-s3', 'w-s4', 'w-s5'].map(n => `> launched ${n} · ${stamp(HOUR)} · by you\n`).join('')
  files['/home/n/.claude/stories/waits.md'] = `${launched}> need w-s1 · ${stamp(5 * MIN)} · ${sid} · Tap Allow on the phone\n`
  files['/home/n/.claude/capacity/running.json'] = JSON.stringify(RUNNING)
  files['/home/n/.claude/sessions/703.json'] = SHELL
  const stopped = (id: string, msAgo: number, words: string): void => {
    files[`/home/n/.claude/flowkit/stopped/${id}.json`] = JSON.stringify({ session: id, since: (NOW - msAgo) / 1000, at: NOW / 1000, words })
  }
  stopped(sid, 30 * MIN, 'I wait for the tap.') // its to-do says it
  stopped('s11', 25 * MIN, 'The build is done.\n\nWhich of the two  icons stays?')
  stopped('s12', 9 * MIN, 'Too soon.')
  stopped('s13', 30 * MIN, 'It hit the limit.')
  stopped('s14', 30 * MIN, 'A coordinator.')
  stopped('s3', 20 * MIN, 'It watches the pipeline.')
  files['/home/n/.claude/flowkit/retry/s13.json'] = JSON.stringify({ pid: 713, at: NOW / 1000 - 60, kind: 'rate_limit' })
  files['/home/n/.claude/flowkit/sessions.json'] = JSON.stringify({ sessions: { s14: { role: 'coordinator' } }, places: {} })
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  await $.command.run({ ...run, command: 'board' })
  const ui = await $.ui.mount({
    plugin: 'board',
    surface: 'terminal',
    component: 'Pane',
    requestId: 'board',
    props: { title: 'Board', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
    viewport: { columns: 100, rows: 40, isFullscreen: true },
  })
  const texts = await ui.findAll({ type: 'Text' })
  const rows = texts.filter(t => / · stopped \d+m ago| waits for this$/.test(t.text))
  expect(rows.map(t => [t.text.trim(), t.props.dimColor, t.props.color]).sort()).toEqual([
    ['w-s1 waits for this', true, undefined],
    ['○ c-s3 · stopped 20m ago · free, 1 watch only · It watches the pipeline.', true, undefined],
    ['○ w-s2 · stopped 25m ago · The build is done. Which of the two icons stays?', true, undefined],
  ])
  const all = texts.map(t => t.text).join('\n')
  expect(all).toContain('idle at the prompt: w-s1, w-s3, w-s4, w-s5')
  expect(all).not.toContain('c-s3 · working')
  await ui.press({ key: 'step:waits|w-s1|tap allow on the phone' })
  expect((await ui.findAll({ type: 'Text' })).some(t => t.text.includes('waits for this'))).toBe(false) // ticked: the minute tick tells it
})

test('the pane has no RESTORE line once nobody is missing and no restore runs, whatever the last run was', async ($, on) => {
  const { files } = stubWorld(on)
  files['/home/n/.claude/capacity/running.json'] = JSON.stringify(RUNNING)
  files['/home/n/.claude/capacity/restore.json'] = JSON.stringify(RUN)
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  await $.command.run({ ...run, command: 'board' })
  const ui = await $.ui.mount({
    plugin: 'board',
    surface: 'terminal',
    component: 'Pane',
    requestId: 'board',
    props: { title: 'Board', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
    viewport: { columns: 100, rows: 40, isFullscreen: true },
  })
  const all = (await ui.findAll({ type: 'Text' })).map(t => t.text).join('\n')
  expect(all).toContain('CAPACITY')
  expect(all).not.toContain('RESTORE')
  expect(all).toContain('c-s3 · working · 20m')
})

for (const surface of ['terminal', 'desktop', 'vscode'] as const) {
  test(`the pane draws a card per story on ${surface} and a tick persists`, async ($, on) => {
    const { store } = stubWorld(on)
    await $.session.start({ cwd: '/w/app', surface, isInteractive: true })
    const opened = await $.command.run({ ...run, command: 'board' })
    expect(opened.text).toBeDefined()

    const ui = await $.ui.mount({
      plugin: 'board',
      surface,
      component: 'Pane',
      requestId: 'board',
      props: { title: 'Board', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
      viewport: { columns: 100, rows: 40, isFullscreen: true },
    })
    const all = (await ui.findAll({ type: 'Text' })).map(t => t.text).join('\n')
    expect(all).toContain('BOARD')
    expect(all).toMatch(/CAPACITY[\s\S]*slots 2\/3 · cap test 1\/1 · queued 1/)
    expect(all).toContain('NEEDS YOU')
    expect(all).toContain('needy')
    expect(all).toContain('chain')
    expect(all).toContain('c-s3 · working')
    expect(all).toContain('n-s2 waits (permission prompt)')
    expect(all).toContain('TEST QUEUE\nLogin screen · !93 · iPhone 15 · ready to test · 14:30\nSettings toggle · !94 · Pixel 8 · building · 15:10\nVehicles list')
    expect(all.match(/TEST QUEUE/g)?.length).toBe(1)
    expect((await ui.findAll({ type: 'Link' })).map(l => [l.props.href, l.props.label])).toEqual([
      ['https://gitlab.com/g/p/-/merge_requests/93', 'MR !93  p'],
    ])

    const buttons = await ui.findAll({ type: 'Button' })
    expect(buttons.filter(b => b.key?.startsWith('text:')).map(b => b.text)).toEqual([
      'Merge the branch when you choose.',
      'Run the migration.',
      'Tap through the new screen on the device, then say which of the two layouts stays. - the first layout is the old one',
      'Push main.',
    ])
    const boxes = buttons.filter(b => b.key?.startsWith('step:'))
    expect(boxes.map(b => b.text)).toEqual(['[ ]', '[ ]', '[ ]', '[ ]'])
    const first = boxes[0]?.key ?? ''
    await ui.press({ key: first })
    expect(Object.keys(store.ticks as Record<string, true>)).toEqual([first.replace('step:', '')])
    expect((await ui.findAll({ type: 'Button' })).filter(b => b.key?.startsWith('step:')).map(b => b.text)).toEqual(['[x]', '[ ]', '[ ]', '[ ]'])

    await ui.press({ key: first.replace('step:', 'text:') })
    expect(store.ticks).toEqual({})
    await ui.unmount()
  })
}

// The four steps of the stubbed world's cards, as the Pane lists them, and the Pane's boxes.
const paneOf = async ($: Parameters<TestBody>[0]) => {
  await $.command.run({ ...run, command: 'board' })
  const ui = await $.ui.mount({
    plugin: 'board',
    surface: 'terminal',
    component: 'Pane',
    requestId: 'board',
    props: { title: 'Board', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
    viewport: { columns: 100, rows: 40, isFullscreen: true },
  })
  const boxes = async () => (await ui.findAll({ type: 'Button' })).filter(b => b.key?.startsWith('step:'))
  const keys = (await boxes()).map(b => (b.key ?? '').replace('step:', ''))
  return {
    keys,
    press: (key: string) => ui.press({ key: `step:${key}` }),
    // what a refresh of the open Pane does, every eight seconds
    refresh: () => $.command.run({ ...run, command: 'board' }),
    shown: async () => (await boxes()).filter(b => b.text === '[x]').map(b => keys.indexOf((b.key ?? '').replace('step:', ''))),
  }
}

// The mod of the release before, as it read and wrote the ticks: the store's `ticks`, whole.
const before = (store: Record<string, unknown>) => {
  const held = (): Record<string, true> => ({ ...((store.ticks ?? {}) as Record<string, true>) })
  return {
    toggle: (key: string): void => {
      const marks = held()
      if (marks[key] === true) delete marks[key]
      else marks[key] = true
      store.ticks = marks
    },
    shown: (keys: readonly string[]): number[] => keys.flatMap((key, i) => (held()[key] === true ? [i] : [])),
  }
}

const filed = (files: Record<string, string>, keys: readonly string[]): number[] =>
  Object.keys(ticksOf(files[TICKS_FILE]) ?? { unread: true })
    .map(key => keys.indexOf(key))
    .sort()

test('the release before ran first: its ticks reach the file, and what is unticked on either side stays so on both', async ($, on) => {
  const { store, files, verb, tell } = stubWorld(on)
  verb.isThere = true
  const old = before(store)
  // its ticks from before this release, one of a story whose file is gone
  store.ticks = { 'left|l-s1|a step': true }
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  const pane = await paneOf($)
  const [k0 = '', k1 = '', k2 = '', k3 = ''] = pane.keys
  old.toggle(k0)
  old.toggle(k1)
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[0, 1], [0, 1], [0, 1]])
  expect(store.ticks).toEqual({ [k0]: true, [k1]: true })
  // an untick there
  old.toggle(k0)
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[1], [1], [1]])
  // a tick and an untick through the command, by another reader of the file
  tell('tick', [k2])
  tell('untick', [k1])
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[2], [2], [2]])
  // both sides at once, on different steps
  old.toggle(k3)
  tell('untick', [k2])
  tell('tick', [k0])
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[0, 3], [0, 3], [0, 3]])
  // nothing comes back at a later refresh, and a settled refresh starts no command
  const ran = verb.runs
  await pane.refresh()
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys), verb.runs - ran]).toEqual([[0, 3], [0, 3], [0, 3], 0])
  // the release after reads the file alone: it holds everything
  expect(ticksOf(files[TICKS_FILE])).toEqual({ [k0]: true, [k3]: true })
})

test('the Pane carries a file once it holds the store\'s ticks, and never again', async ($, on) => {
  const { store, files, mtimes, verb } = stubWorld(on)
  verb.isThere = true
  files['/home/n/.claude/stories/shipped.md'] = REPORTED('shipped', '1. Merge it.\n')
  mtimes['shipped.md'] = NOW - HOUR
  // a file of board 0.5.0, and a tick that has reached only the store (the release before, or a script)
  files[TICKS_FILE] = JSON.stringify({ version: 1, ticks: {}, at: {} })
  store.ticks = { 'shipped|shipped-s1|merge it.': true }
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  const carried = JSON.parse(files[TICKS_FILE] ?? '{}')
  expect([carried.ticks, carried.carry.keys, verb.carries]).toEqual([
    { 'shipped|shipped-s1|merge it.': true, 'shipped|Final report|tell the team.': true },
    ['shipped|Final report|tell the team.'],
    1,
  ])
  expect(store.ticks).toEqual(carried.ticks)
  expect((await $.command.run({ ...run, command: 'forme', args: 'shipped' })).text).toContain('all ticked')
  // the carried step taken off stays off: the file says the carry ran
  await $.command.run({ ...run, command: 'board' })
  const pane = await paneOf($)
  await pane.press('shipped|Final report|tell the team.')
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  expect([ticksOf(files[TICKS_FILE]), verb.carries]).toEqual([{ 'shipped|shipped-s1|merge it.': true }, 1])
})

test('a session start tells the file what the store holds, with no board open', async ($, on) => {
  const { store, files, verb } = stubWorld(on)
  verb.isThere = true
  const old = before(store)
  old.toggle('chain|c-s2|run the migration.')
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  expect([ticksOf(files[TICKS_FILE]), store.ticksBase, verb.runs]).toEqual([store.ticks, store.ticks, 1])
  // an untick of the release before, and a start that has nothing to tell
  old.toggle('chain|c-s2|run the migration.')
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  expect([ticksOf(files[TICKS_FILE]), store.ticks, store.ticksBase, verb.runs]).toEqual([{}, {}, {}, 2])
})

test('this release ran first: its ticks are in the store for the release before, whose changes it takes back', async ($, on) => {
  const { store, files, verb } = stubWorld(on)
  verb.isThere = true
  const old = before(store)
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  const pane = await paneOf($)
  const [k0 = '', k1 = '', , k3 = ''] = pane.keys
  await pane.press(k0)
  await pane.press(k1)
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[0, 1], [0, 1], [0, 1]])
  // the release before unticks one and ticks another
  old.toggle(k0)
  old.toggle(k3)
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[1, 3], [1, 3], [1, 3]])
  // an untick here
  await pane.press(k3)
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[1], [1], [1]])
  // a tick there of what was unticked here, and back
  old.toggle(k3)
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys)]).toEqual([[1, 3], [1, 3]])
  old.toggle(k3)
  await pane.refresh()
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[1], [1], [1]])
})

test('a press holds while the command cannot run, and is told to the file once it can', async ($, on) => {
  const { store, files, verb, tell } = stubWorld(on)
  const old = before(store)
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  // a tick another reader made, which the Pane shows and the store takes with no command
  verb.isThere = true
  tell('tick', ['chain|c-s2|run the migration.'])
  verb.isThere = false
  const pane = await paneOf($)
  const [k0 = '', k1 = ''] = pane.keys
  expect(k1).toBe('chain|c-s2|run the migration.')
  expect([await pane.shown(), old.shown(pane.keys), verb.runs]).toEqual([[1], [1], 0])
  await pane.press(k0)
  await pane.press(k1)
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[0], [1], [0]])
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys)]).toEqual([[0], [1]])
  verb.isThere = true
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), old.shown(pane.keys)]).toEqual([[0], [0], [0]])
})

test('a ticks file of another version is left alone and the store serves, and a file that went missing is written again', async ($, on) => {
  const { store, files, verb } = stubWorld(on)
  verb.isThere = true
  const later = JSON.stringify({ version: 2, ticks: [{ key: 'chain|c-s2|run the migration.' }] })
  files[TICKS_FILE] = later
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  const pane = await paneOf($)
  const [k0 = '', k1 = ''] = pane.keys
  await pane.press(k0)
  await pane.press(k1)
  await pane.press(k1)
  await pane.refresh()
  expect([await pane.shown(), store.ticks, files[TICKS_FILE], verb.runs]).toEqual([[0], { [k0]: true }, later, 0])
  // the file is gone, though the store was brought together with one: its ticks are not taken for unticked
  delete files[TICKS_FILE]
  store.ticksBase = { [k0]: true, [k1]: true }
  await pane.refresh()
  expect([await pane.shown(), filed(files, pane.keys), store.ticks]).toEqual([[0], [0], { [k0]: true }])
})

test('a step that holds a saved session has "start <name>" beside it: one press starts it and ticks, a refusal is said', async ($, on) => {
  const { files, mtimes, verb, tell, starter } = stubWorld(on)
  verb.isThere = true
  const key = 'plan|plan-s1|approve the plan.'
  files['/home/n/.claude/stories/plan.md'] = close('plan-s1', HOUR, 'pending plan-s2', `FOR ME\n1. Approve the plan.${PARTS}\n   Starts: plan-s2\n2. Read the notes.\n`)
  mtimes['plan.md'] = NOW - HOUR
  const entry = '/home/n/.claude/flowkit/waiting/plan-s2.json'
  files[entry] = JSON.stringify({ name: 'plan-s2', story: 'plan', prompt: '/p/plan-s2.md', at: NOW / 1000 })
  files['/home/n/.claude/plugins/installed_plugins.json'] = JSON.stringify({ plugins: { 'handoff@flowkit': [{ scope: 'user', installPath: '/c/handoff/9' }] } }, null, 2)
  await $.session.start({ cwd: '/w/app', surface: 'terminal', isInteractive: true })
  await $.command.run({ ...run, command: 'board' })
  const ui = await $.ui.mount({
    plugin: 'board',
    surface: 'terminal',
    component: 'Pane',
    requestId: 'board',
    props: { title: 'Board', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
    viewport: { columns: 100, rows: 40, isFullscreen: true },
  })
  const starts = async () => (await ui.findAll({ type: 'Button' })).filter(b => b.key?.startsWith('start:')).map(b => [b.key, b.text])
  const said = async () => (await ui.findAll({ type: 'Text' })).map(t => t.text).filter(t => /plan-s2 was|starting plan-s2/.test(t))
  const box = async () => (await ui.findAll({ type: 'Button' })).find(b => b.key === `step:${key}`)?.text
  expect(await starts()).toEqual([]) // its saved prompt is gone: nothing would start
  files['/p/plan-s2.md'] = 'Repo: x\n\nToday: y\n'
  await $.command.run({ ...run, command: 'board' })
  expect(await starts()).toEqual([[`start:${key}`, 'start plan-s2']])

  // what refuses is said under the step, which stays open; no --confirm is passed by itself
  await ui.press({ key: `start:${key}` })
  expect([await said(), await box(), await starts()]).toEqual([['plan-s2 was not started: sh: flowkit-start: not found'], '[ ]', [[`start:${key}`, 'start plan-s2']]])
  expect(starter.argv[0]?.slice(3)).toEqual(['sh', key, '/c/handoff/9'])
  starter.run = () => ({ exitCode: 13, stdout: JSON.stringify({ result: 'refused', exit: 13, refused: 'effort', text: 'plan-s2 is at opus/max: start it yourself', model: 'opus', effort: 'max', ticked: false, tickError: null }), stderr: '' })
  await ui.press({ key: `start:${key}` })
  expect([await said(), await box()]).toEqual([
    [`plan-s2 was not started: plan-s2 is at opus/max: start it yourself; in a shell of your own: flowkit-start done '${key}' --confirm opus/max`],
    '[ ]',
  ])

  // your own tick starts nothing and passes: the session waits on, its start still beside the step
  await ui.press({ key: `step:${key}` })
  expect([await box(), await starts(), starter.argv.length]).toEqual(['[x]', [[`start:${key}`, 'start plan-s2']], 2])
  expect(verb.script).toMatch(/^unset CLAUDECODE; /) // else the command takes it for the session's own tick and refuses it
  await ui.press({ key: `step:${key}` })

  // started: the entry goes, the step is ticked by flowkit-start itself, and a tick that failed is said
  const isTicking = { value: false }
  starter.run = named => {
    delete files[entry]
    if (isTicking.value) tell('tick', [named])
    return { exitCode: 0, stdout: JSON.stringify({ result: 'started', exit: 0, ticked: isTicking.value, tickError: isTicking.value ? null : 'no lock' }), stderr: '' }
  }
  await ui.press({ key: `start:${key}` })
  expect([await said(), await box(), await starts()]).toEqual([['plan-s2 was started, and the step was not ticked: no lock'], '[ ]', []])
  files[entry] = JSON.stringify({ name: 'plan-s2', story: 'plan', prompt: '/p/plan-s2.md', at: NOW / 1000 })
  isTicking.value = true
  await $.command.run({ ...run, command: 'board' })
  await ui.press({ key: `start:${key}` })
  expect([await said(), await box(), await starts()]).toEqual([[], '[x]', []])

  // a launch that waits in the queue says so under the step it ticked
  files[entry] = JSON.stringify({ name: 'plan-s2', story: 'plan', prompt: '/p/plan-s2.md', at: NOW / 1000 })
  await $.command.run({ ...run, command: 'board' })
  starter.run = () => {
    delete files[entry]
    return { exitCode: 11, stdout: JSON.stringify({ result: 'queued', exit: 11, text: 'all 3 slots are used', ticked: true, tickError: null }), stderr: '' }
  }
  await ui.press({ key: `start:${key}` })
  expect([await said(), await box(), await starts()]).toEqual([['plan-s2 was queued: all 3 slots are used'], '[x]', []])
  await ui.unmount()
})
