// flowkit-board's work: reads what the board reads (README "What it reads"), the listed workspaces,
// the sessions' entries and the answer channel's pending records, and prints its stories, what
// waits for the user, the open watches and the capacity as JSON. A part that cannot be read leaves
// the rest, as on the board. digest and check number its open steps (README "The To Do Check"), and
// check hands them to one session and reads its answer by number; neither writes anything.
import { execFileSync, spawn } from 'node:child_process'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { homedir, uptime } from 'node:os'

import {
  CHECK_ARGS,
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
  filedOf,
  freeWatchesOf,
  handedOf,
  isCarryDue,
  isKey,
  isStoryFile,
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
flowkit-board digest [<key>... | -] | check [<key>... | -]
flowkit-board tick <key>... | untick <key>... | carry | apply -
flowkit-board version [--json]

snapshot prints one JSON object: the stories of ~/.claude/stories as the board's cards, and the
live sessions of no story. The sessions come from \`claude agents --json --all\`; with \`--agents -\`
they are read from stdin instead (that command's JSON, for a caller that already has it).
digest prints the open FOR ME steps numbered, each with what happened since it was written; check
hands that to one Claude Code session on Sonnet and prints what it proposes for each step, by key.
Both take keys to narrow the steps to, \`-\` for a JSON list on stdin, and write nothing.
tick and untick set and take off the tick of a FOR ME step, named by its \`key\` in the snapshot;
apply makes the changes you keep of a check's, read as a JSON list from stdin.`

const TESTS = '.tests.md'
// The check's session has this long: it answers a line per step.
const CHECK_MS = 5 * 60_000
const args = process.argv.slice(2)
const verb = args[0]
let keys
if (verb === 'digest' || verb === 'check') {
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
const isAlive = pid => {
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return e?.code !== 'ESRCH'
  }
}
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
const booted = env.FLOWKIT_CAPACITY_BOOT ? Number(env.FLOWKIT_CAPACITY_BOOT) * 1000 : now - uptime() * 1000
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
  isChecking: checks?.checking != null && checks.checking.at >= booted && isAlive(checks.checking.pid),
  queues,
  // what the user handed a session (handoff's `flowkit-session hand`) and where each went
  handed: handedOf(text(`${root}/flowkit/handovers.jsonl`)),
  windows,
  outputs,
}
const exported = exportOf(stories, buildSnapshot(stories, agents, stats, now, watches, parked, rolesOf(entries)), beside)

// A check stopped by a signal stops its session too, and prints nothing.
const session = digest =>
  new Promise(resolve => {
    const child = spawn('claude', [...CHECK_ARGS, '--system-prompt', CHECK_PROMPT], { cwd: homedir(), env: withClaude })
    const out = { code: null, stdout: '', stderr: '', isMissing: false, isLate: false }
    child.stdout.setEncoding('utf8').on('data', chunk => (out.stdout += chunk))
    child.stderr.setEncoding('utf8').on('data', chunk => (out.stderr += chunk))
    // a session that ends before it read the digest says why on stderr
    child.stdin.on('error', () => {})
    child.stdin.end(digest.text)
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

// digest and check: what is open is known only from a ticks' file this version reads, and the story files.
// Each answers {out, code, said}: what to print on stdout, the exit code, a line for stderr.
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
    skipped: digest?.skipped ?? [],
    session: null,
    error: null,
    text: null,
  }
  const fail = (word, sentence, more = {}) => ({ out: { ...answer, ...more, error: word, text: sentence }, code: 1, said: sentence })
  if (digest === undefined) return fail(...unknown)
  if (digest.steps.length === 0) return { out: answer, code: 0 }
  const run = await session(digest)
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
  const read = answersOf(said.result, digest.steps, digest.stories)
  if (read.kept.length + read.proposals.length === 0) {
    return fail('answer', `the session's answer names none of the ${digest.steps.length} steps`, { unanswered: read.unanswered, unread: read.unread })
  }
  return { out: { ...answer, ...read }, code: 0 }
}

if (verb === 'snapshot') console.log(JSON.stringify(exported))
else {
  const { out, code, said } = await check()
  if (said !== undefined) console.error(`flowkit-board: ${said}`)
  if (out !== undefined) console.log(JSON.stringify(out))
  process.exitCode = code
}
