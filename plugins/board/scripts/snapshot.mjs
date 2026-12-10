// flowkit-board's work: reads what the board reads (README "What it reads"), the listed workspaces,
// the sessions' entries and the answer channel's pending records, and prints its stories, what
// waits for the user, the open watches and the capacity as JSON. A part that cannot be read leaves
// the rest, as on the board. digest and check number its open steps (README "The To Do Check"), and
// check hands them to one session and reads its answer by number; neither writes anything, but `check --auto`
// its own file (README "The To Do Check by itself").
import { execFileSync, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { linkSync, mkdirSync, readdirSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir, uptime } from 'node:os'

import {
  CHECKS_VERSION,
  CHECK_ARGS,
  CHECK_AUTO_PROMPT,
  CHECK_EFFORT,
  CHECK_MODEL,
  CHECK_PROMPT,
  CHECK_VERSION,
  answersOf,
  buildSnapshot,
  carryOf,
  checkedPartsOf,
  checksOf,
  digestOf,
  dropsOf,
  exportOf,
  factsOf,
  filedOf,
  freeWatchesOf,
  handedOf,
  isCarryDue,
  isKey,
  isStoryFile,
  keptOf,
  parkedOf,
  parseStory,
  parseTests,
  restartHoldOf,
  restoreOf,
  rolesOf,
  sentOf,
  tickTimesOf,
  ticksOf,
  titlesOf,
  untickedOf,
  watchesOf,
  windowsOf,
  workspacesOf,
} from '../hooks/model.ts'

const USAGE = `flowkit-board snapshot [--agents -]
flowkit-board digest [<key>... | -] | check [<key>... | -] | check --auto
flowkit-board tick <key>... | untick <key>... | carry | apply -
flowkit-board version [--json]

snapshot prints one JSON object: the stories of ~/.claude/stories as the board's cards, and the
live sessions of no story. The sessions come from \`claude agents --json --all\`; with \`--agents -\`
they are read from stdin instead (that command's JSON, for a caller that already has it).
digest prints the open FOR ME steps numbered, each with what happened since it was written; check
hands that to one Claude Code session on Sonnet and prints what it proposes for each step, by key.
Both take keys to narrow the steps to, \`-\` for a JSON list on stdin, and write nothing. check --auto
checks every open step when something changed since its last run, and keeps what it said in its own file.
tick and untick set and take off the tick of a FOR ME step, named by its \`key\` in the snapshot;
apply makes the changes you keep of a check's, read as a JSON list from stdin.`

const TESTS = '.tests.md'
// The check's session has this long: it answers a line per step.
const CHECK_MS = 5 * 60_000
const args = process.argv.slice(2)
const verb = args[0]
const isAuto = verb === 'check' && args[1] === '--auto'
let keys
if (isAuto) {
  if (args.length !== 2) {
    console.error(USAGE)
    process.exit(2)
  }
} else if (verb === 'digest' || verb === 'check') {
  const named = args.slice(1)
  if (named.length === 1 && named[0] === '-') {
    try {
      keys = JSON.parse(readFileSync(0, 'utf8'))
    } catch {
      keys = null
    }
    if (!Array.isArray(keys) || keys.length === 0) keys = null
  } else if (named.length > 0) keys = named
  if (keys === null || (keys !== undefined && !keys.every(isKey))) {
    console.error(USAGE)
    process.exit(2)
  }
} else if (verb !== 'snapshot' || (args.length > 1 && args.slice(1).join(' ') !== '--agents -')) {
  console.error(USAGE)
  process.exit(2)
}

const soft = work => {
  try {
    return work()
  } catch {
    return undefined
  }
}
const env = process.env
const root = env.CLAUDE_CONFIG_DIR || `${homedir()}/.claude`
// claude where a program the system starts finds it too
const withClaude = { ...env, PATH: `${env.PATH ?? ''}:${homedir()}/.local/bin:/opt/homebrew/bin:/usr/local/bin` }
const text = path => soft(() => readFileSync(path, 'utf8'))
const json = raw => (raw === undefined ? undefined : soft(() => JSON.parse(raw)))

// The story files, and every test queue, <name>.tests.md, by name: beside a story file it is that
// story's too. With them, the windows of the hand-overs' targets in every story file, and the texts saved
// beside a story that has one (handoff's save-text, <story>.<name>.md).
const loadStories = () => {
  const dir = `${root}/stories`
  let names
  try {
    names = readdirSync(dir)
  } catch (e) {
    return { stories: e?.code === 'ENOENT' ? [] : undefined, queues: [], windows: [], outputs: new Map() }
  }
  const queues = names
    .filter(n => n.endsWith(TESTS))
    .sort()
    .flatMap(n => {
      const body = text(`${dir}/${n}`)
      return body === undefined ? [] : [{ name: n.slice(0, -TESTS.length), tests: parseTests(body) }]
    })
  const stories = []
  const windows = []
  for (const name of names.filter(isStoryFile)) {
    const body = text(`${dir}/${name}`)
    const mtimeMs = soft(() => statSync(`${dir}/${name}`).mtimeMs)
    if (body !== undefined && mtimeMs !== undefined) windows.push(...windowsOf(name.slice(0, -3), body, mtimeMs))
    const story = body === undefined || mtimeMs === undefined ? undefined : parseStory(name.slice(0, -3), body, mtimeMs, true)
    if (story === undefined) continue
    const queue = queues.find(q => q.name === story.name)
    if (queue !== undefined) story.tests = queue.tests
    stories.push(story)
  }
  const handed = new Set(windows.map(w => w.story))
  const outputs = new Map()
  for (const name of names) {
    const saved = /^([^.]+)\.([a-z0-9]+(?:-[a-z0-9]+)*)\.md$/.exec(name)
    const at = saved === null || saved[2] === 'tests' || !handed.has(saved[1]) ? undefined : soft(() => statSync(`${dir}/${name}`).mtimeMs)
    if (at !== undefined) outputs.set(saved[1], [...(outputs.get(saved[1]) ?? []), { name: saved[2], path: `${dir}/${name}`, at: Math.round(at) }])
  }
  return { stories, queues, windows, outputs }
}

const loadAgents = () => {
  const raw =
    verb === 'snapshot' && args.length > 1
      ? text(0)
      : soft(() =>
          execFileSync('claude', ['agents', '--json', '--all'], {
            encoding: 'utf8',
            timeout: 5000,
            stdio: ['ignore', 'pipe', 'ignore'],
            env: withClaude,
          }),
        )
  const parsed = json(raw)
  return Array.isArray(parsed) ? parsed : undefined
}

const now = Date.now()
const booted = env.FLOWKIT_CAPACITY_BOOT ? Number(env.FLOWKIT_CAPACITY_BOOT) * 1000 : now - uptime() * 1000
const isAlive = pid => {
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return e?.code !== 'ESRCH'
  }
}
// The automatic run's process, as its lock or its file's `checking` holds it: one that lives, in this boot (a pid
// is used again after a restart), and began less than ten minutes ago (a run takes five at most).
const CHECKING_MS = 10 * 60_000
const isRunning = held =>
  Number.isInteger(held?.pid) && held.pid > 0 && typeof held.at === 'number' && held.at >= booted && now - held.at < CHECKING_MS && isAlive(held.pid)
// Its file, written by it alone, whole, through a rename; `before` is what it held when the run began.
const STORE = `${root}/flowkit/board-check.json`
const EMPTY = { at: null, state: 'done', error: null, text: null, next: null, session: null, checking: null, facts: [], steps: {}, stories: {} }
const writeStore = kept => {
  const { at, state, error, text: said, next, session: run, checking, facts, steps, stories: told } = { ...EMPTY, ...kept }
  const fresh = `${STORE}.${process.pid}.tmp`
  writeFileSync(fresh, `${JSON.stringify({ version: CHECKS_VERSION, at, state, error, text: said, next, session: run, checking, facts, steps, stories: told })}\n`)
  renameSync(fresh, STORE)
}
let before
if (isAuto) {
  // One run at a time: flowkit/board-check.lock holds its process and its start, made whole beside it and linked in
  // place; one a run holds stops this one at once, any other is taken over by a rename and read again, so that of
  // two that take it over at once one goes on.
  const lock = `${root}/flowkit/board-check.lock`
  const mine = JSON.stringify({ pid: process.pid, at: now })
  const beside = `${lock}.${process.pid}`
  mkdirSync(`${root}/flowkit`, { recursive: true })
  writeFileSync(beside, mine)
  if (soft(() => linkSync(beside, lock) ?? true) === true) unlinkSync(beside)
  else if (isRunning(json(text(lock)))) {
    unlinkSync(beside)
    process.exit(3)
  } else renameSync(beside, lock)
  if (text(lock) !== mine) process.exit(3)
  process.on('exit', () => text(lock) === mine && soft(() => unlinkSync(lock)))
  before = checksOf(text(STORE))
  writeStore({ ...before, checking: { pid: process.pid, at: now } })
}
const { stories, queues, windows, outputs } = loadStories()
const agents = loadAgents()
const stats = new Map()
for (const a of agents ?? []) {
  const found = typeof a?.sessionId === 'string' ? json(text(`${root}/session-stats/${a.sessionId}.json`)) : undefined
  if (found !== undefined && found !== null && typeof found === 'object') stats.set(a.sessionId, found)
}
const status = json(text(`${root}/capacity/status.json`))
const watches = (status !== undefined && soft(() => watchesOf(status))) || []
const parked = parkedOf(text(`${root}/flowkit/parked.json`) ?? '', now)
// The answer channel's pending records (docs/ask.md): one whose hook is gone is stale.
const pending = `${root}/flowkit/ask/pending`
const asked = (soft(() => readdirSync(pending)) ?? [])
  .filter(n => n.endsWith('.json') && !n.startsWith('.'))
  .map(n => json(text(`${pending}/${n}`)))
  .filter(r => Number.isInteger(r?.hook_pid) && r.hook_pid > 0 && isAlive(r.hook_pid))
// The retry record of each live session's process (handoff's handoff.py), whether the waiter that wrote
// its planned continue lives, and for a usage limit the account file of its login (handoff's account_file).
const accounts = new Map()
const accountOf = config => {
  const path = `${config || homedir()}/.claude.json`
  if (!accounts.has(path)) accounts.set(path, json(text(path))?.oauthAccount)
  return accounts.get(path)
}
const retries = new Map()
for (const a of agents ?? []) {
  if (typeof a?.sessionId !== 'string' || !/^[\w.-]+$/.test(a.sessionId) || !Number.isInteger(a.pid)) continue
  const record = json(text(`${root}/flowkit/retry/${a.sessionId}.json`))
  if (record?.pid !== a.pid) continue
  const waiter = record.continues_at?.pid
  const account = record.kind === 'rate_limit' && 'config' in record ? accountOf(record.config) : undefined
  retries.set(a.sessionId, { record, pid: a.pid, isWaiterAlive: Number.isInteger(waiter) && waiter > 0 && isAlive(waiter), account })
}
// The sessions that only keep watches (handoff's capacity.py writes running.json, Claude Code its own record of
// each process), and the sessions from before the boot with the last restore's run: no transcript is read.
const running = text(`${root}/capacity/running.json`)
const free = new Map()
for (const a of agents ?? []) {
  const n = running === undefined || !Number.isInteger(a?.pid) ? 0 : freeWatchesOf(running, text(`${root}/sessions/${a.pid}.json`), a, now)
  if (n > 0) free.set(a.sessionId, n)
}
const closed = new Set((stories ?? []).flatMap(s => s.closedIds ?? []))
const restore = restoreOf(running, text(`${root}/capacity/restore.json`), agents, closed, now, booted, isAlive)
const entries = json(text(`${root}/flowkit/sessions.json`))
const checks = checksOf(text(`${root}/flowkit/board-check.json`))
const ticks = text(`${root}/flowkit/board-ticks.json`)
// A file not carried yet is shown as the carry will leave it (`flowkit-board carry`, which the Pane
// runs): this command writes nothing.
const marks = ticksOf(ticks)
const carried = marks !== undefined && stories !== undefined && isCarryDue(ticks) ? carryOf(stories, marks) : []
const beside = {
  workspaces: workspacesOf(text(`${env.XDG_CONFIG_HOME || `${homedir()}/.config`}/flowkit/workspaces.conf`) ?? ''),
  filed: filedOf(entries),
  status,
  // what the watch poller last heard from the forge of the requests no watch looks at (handoff's watch.py)
  forge: json(text(`${root}/flowkit/requests.json`)),
  retries,
  // the restart hold, as handoff's capacity.py reads it: void once the machine has booted since
  restartHold: restartHoldOf(
    text(`${root}/capacity/restart-hold`),
    soft(() => statSync(`${root}/capacity/restart-hold`).mtimeMs),
    booted,
  ),
  free,
  restore,
  asked,
  parked,
  ticks: marks === undefined ? undefined : { ...marks, ...Object.fromEntries(carried.map(key => [key, true])) },
  tickedAt: tickTimesOf(ticks),
  drops: dropsOf(ticks),
  titles: titlesOf(ticks),
  parts: checkedPartsOf(ticks),
  sent: sentOf(ticks),
  unticked: untickedOf(ticks),
  // the To Do Check's automatic run's file, and whether its run under way lives (a process of this boot)
  checks,
  isChecking: isRunning(checks?.checking),
  queues,
  // what the user handed a session (handoff's `flowkit-session hand`) and where each went
  handed: handedOf(text(`${root}/flowkit/handovers.jsonl`)),
  windows,
  outputs,
}
const exported = exportOf(stories, buildSnapshot(stories, agents, stats, now, watches, parked, rolesOf(entries)), beside)

// A check stopped by a signal stops its session too, and prints nothing.
const session = (input, prompt) =>
  new Promise(resolve => {
    const child = spawn('claude', [...CHECK_ARGS, '--system-prompt', prompt], { cwd: homedir(), env: withClaude })
    const out = { code: null, stdout: '', stderr: '', isMissing: false, isLate: false }
    child.stdout.setEncoding('utf8').on('data', chunk => (out.stdout += chunk))
    child.stderr.setEncoding('utf8').on('data', chunk => (out.stderr += chunk))
    // a session that ends before it read the digest says why on stderr
    child.stdin.on('error', () => {})
    child.stdin.end(input)
    const timer = setTimeout(() => {
      out.isLate = true
      child.kill('SIGTERM')
    }, CHECK_MS)
    for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP']) {
      process.on(signal, () => {
        child.kill('SIGTERM')
        process.exit(1)
      })
    }
    child.on('error', e => {
      clearTimeout(timer)
      resolve({ ...out, isMissing: e?.code === 'ENOENT' })
    })
    child.on('close', code => {
      clearTimeout(timer)
      resolve({ ...out, code })
    })
  })

// A fact of a look, as the automatic run's file keeps it: a short sha1.
const hash = fact => createHash('sha1').update(fact).digest('hex').slice(0, 12)

// digest and check: what is open is known only from a ticks' file this version reads, and the story files.
// Each answers {out, code, said}: what to print on stdout, the exit code, a line for stderr; the automatic run's
// check its digest and what it read of the answer too. That run looks first: with nothing its last run that
// answered was not given (factsOf), it starts no session and says `news` false.
const check = async () => {
  const unknown =
    marks === undefined
      ? ['ticks', `${root}/flowkit/board-ticks.json is no ticks file of version 1: what is open is not known`]
      : stories === undefined
        ? ['stories', `${root}/stories cannot be read`]
        : undefined
  const digest = unknown === undefined ? digestOf(exported, stories, keys) : undefined
  if (verb === 'digest') return digest === undefined ? { code: 1, said: unknown[1] } : { out: digest, code: 0 }
  // Every key of the check's answer is there whatever happened.
  const answer = {
    version: CHECK_VERSION,
    at: digest?.at ?? now,
    isAgentsKnown: exported.isAgentsKnown,
    count: digest?.steps.length ?? 0,
    proposals: [],
    kept: [],
    unanswered: [],
    unread: [],
    abouts: [],
    people: [],
    skipped: digest?.skipped ?? [],
    session: null,
    error: null,
    text: null,
    ...(isAuto ? { news: false } : {}),
  }
  const fail = (word, sentence, more = {}) => ({ out: { ...answer, ...more, error: word, text: sentence }, code: 1, said: sentence })
  if (digest === undefined) return fail(...unknown)
  if (isAuto) {
    const had = new Set(before?.facts ?? [])
    const facts = factsOf(digest, stories)
    if (![...[...facts.steps.values()].flat(), ...facts.stories].some(f => !had.has(hash(f)))) return { out: { ...answer, count: 0, skipped: [] }, code: 0 }
    answer.news = true
  }
  if (digest.steps.length === 0) return { out: answer, code: 0 }
  const run = await session(digest.text, isAuto ? CHECK_AUTO_PROMPT : CHECK_PROMPT)
  if (run.isMissing) return fail('claude', 'claude is not on PATH: no session was started')
  answer.session = { model: CHECK_MODEL, effort: CHECK_EFFORT, id: null, costUsd: null, ms: null }
  if (run.isLate) return fail('timeout', `the session took longer than ${CHECK_MS / 60_000} minutes: it was stopped`)
  const last = run.stderr.trim().split('\n').pop() ?? ''
  if (run.code !== 0 && /unknown option/i.test(run.stderr)) return fail('old', `this claude does not know a flag the check passes: ${last}`)
  const said = json(run.stdout)
  if (said === undefined || said === null || typeof said !== 'object' || Array.isArray(said)) {
    return fail('answer', `the session printed no answer${run.code === 0 ? '' : ` (exit ${run.code})`}${last === '' ? '' : `: ${last}`}`)
  }
  answer.session = {
    ...answer.session,
    id: typeof said.session_id === 'string' ? said.session_id : null,
    costUsd: typeof said.total_cost_usd === 'number' ? said.total_cost_usd : null,
    ms: typeof said.duration_ms === 'number' ? said.duration_ms : null,
  }
  if (run.code !== 0 || said.is_error === true || typeof said.result !== 'string') {
    const why = typeof said.result === 'string' && said.result.trim() !== '' ? said.result.trim() : typeof said.subtype === 'string' ? said.subtype : last || 'no result'
    return fail('failed', `the session failed: ${why}`)
  }
  const read = answersOf(said.result, digest.steps, digest.stories, isAuto ? { unticked: beside.unticked } : undefined)
  if (read.kept.length + read.proposals.length === 0) {
    return fail('answer', `the session's answer names none of the ${digest.steps.length} steps`, { unanswered: read.unanswered, unread: read.unread })
  }
  return { out: { ...answer, ...read }, code: 0, digest, read }
}

// What the automatic run keeps of how it went: a run that answered replaces the steps, goals and facts, a look that
// found nothing changed moves `at` and `next`, a failure keeps them and says why; the next look 15 minutes after
// this one, an hour after a failure.
const NEXT_MS = 15 * 60_000
const FAILED_MS = 60 * 60_000
const keep = ({ out, code, digest, read }) =>
  writeStore(
    code !== 0
      ? { ...before, state: 'failed', error: out?.error ?? null, text: out?.text ?? null, next: Date.now() + FAILED_MS, checking: null }
      : {
          ...before,
          ...(out.news ? { ...keptOf(before, digest, stories, read, hash), session: out.session } : {}),
          at: out.at,
          state: 'done',
          error: null,
          text: null,
          next: out.at + NEXT_MS,
          checking: null,
        },
  )

if (verb === 'snapshot') console.log(JSON.stringify(exported))
else {
  const result = await check()
  const { out, code, said } = result
  if (isAuto) keep(result)
  if (said !== undefined) console.error(`flowkit-board: ${said}`)
  if (out !== undefined) console.log(JSON.stringify(out))
  process.exitCode = code
}
