// flowkit-board's work: reads what the board reads (README "What it reads"), the listed workspaces,
// the sessions' entries and the answer channel's pending records, and prints its stories, what
// waits for the user, the open watches and the capacity as JSON. A part that cannot be read leaves
// the rest, as on the board. digest and check number its open steps (README "The To Do Check"), and
// check hands them to one session and reads its answer by number; neither writes anything, but `check --auto`
// its own file (README "The To Do Check by itself").
import { execFileSync, spawn } from 'node:child_process'
import { createHash, randomBytes } from 'node:crypto'
import { appendFileSync, linkSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir, uptime } from 'node:os'

import {
  ASK_FILES,
  ASK_PROMPT,
  ASK_QUESTION,
  ASK_VERSION,
  CHECKS_VERSION,
  CHECK_ARGS,
  CHECK_AUTO_PROMPT,
  CHECK_EFFORT,
  CHECK_MODEL,
  CHECK_PROMPT,
  CHECK_VERSION,
  THREAD_FILE,
  answersOf,
  askTextOf,
  buildSnapshot,
  checkedPartsOf,
  checksOf,
  digestOf,
  everyReplyOf,
  exportOf,
  factsOf,
  filedOf,
  freeWatchesOf,
  handedOf,
  idOf,
  isKey,
  isStoryFile,
  keptOf,
  namerOf,
  parkedOf,
  parseStory,
  parseTests,
  pathsOf,
  questionNote,
  repliesOf,
  restartHoldOf,
  restartReasonsOf,
  restoreOf,
  rolesOf,
  threadOf,
  ticksOf,
  titlesOf,
  untickedOf,
  watchesOf,
  windowsOf,
  workspacesOf,
} from '../hooks/model.ts'
import { tickedOf } from './ticked.mjs'
import { waitingIn } from './waiting.mjs'

const USAGE = `flowkit-board snapshot [--agents -]
flowkit-board digest [<key>... | -] | check [<key>... | -] | check --auto
flowkit-board ask <key> [--question <text>] [--before <file>]
flowkit-board thread <story> [--json] [--brief | --close <ref>]
flowkit-board tick <key>... | untick <key>... | carry | apply [--dry-run] -
flowkit-board after <step id> [<what>]...
flowkit-board version [--json]

snapshot prints one JSON object: the stories of ~/.claude/stories as the board's cards, and the
live sessions of no story. The sessions come from \`claude agents --json --all\`; with \`--agents -\`
they are read from stdin instead (that command's JSON, for a caller that already has it).
digest prints the open FOR ME steps numbered, each with what happened since it was written; check
hands that to one Claude Code session on Sonnet and prints what it proposes for each step, by key.
Both take keys to narrow the steps to, \`-\` for a JSON list on stdin, and write nothing. check --auto
checks every open step when something changed since its last run, and keeps what it said in its own file.
ask hands one step, with its story's file from the section that listed it and the files it names, to one
session, prints its answer and keeps both in the task's thread; --before names a file of what was asked and
answered before.
tick and untick set and take off the tick of a FOR ME step, named by its \`key\` in the snapshot;
apply makes the changes you keep of a check's, read as a JSON list from stdin; after sets what a step waits for.`

const TESTS = '.tests.md'
// The check's session has this long: it answers a line per step (FLOWKIT_SESSION_MS, a test's).
const CHECK_MS = Number(process.env.FLOWKIT_SESSION_MS) || 5 * 60_000
const args = process.argv.slice(2)
const verb = args[0]
const isAuto = verb === 'check' && args[1] === '--auto'
let keys
// ask's key, question and what was said before (the --before file's text)
let asking
if (verb === 'ask') {
  const [, key, ...rest] = args
  const given = new Map()
  for (let i = 0; i < rest.length; i += 2) {
    if (!['--question', '--before'].includes(rest[i]) || rest[i + 1] === undefined || given.has(rest[i])) given.set('', '')
    given.set(rest[i], rest[i + 1])
  }
  let before = null
  if (given.has('--before')) {
    try {
      before = readFileSync(given.get('--before'), 'utf8')
    } catch (e) {
      console.error(`flowkit-board: --before ${given.get('--before')} cannot be read: ${e?.code ?? e}`)
      process.exit(2)
    }
  }
  if (!isKey(key) || given.has('')) {
    console.error(USAGE)
    process.exit(2)
  }
  asking = { key, question: given.get('--question') ?? null, before }
} else if (isAuto) {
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
// beside a story that has one (handoff's save-text, <story>.<name>.md), and each story's thread file.
const loadStories = () => {
  const dir = `${root}/stories`
  let names
  try {
    names = readdirSync(dir)
  } catch (e) {
    return { stories: e?.code === 'ENOENT' ? [] : undefined, queues: [], windows: [], outputs: new Map(), threads: new Map() }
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
  const threads = new Map(names.filter(n => n.endsWith(THREAD_FILE)).map(n => [n.slice(0, -THREAD_FILE.length), threadOf(text(`${dir}/${n}`))]))
  return { stories, queues, windows, outputs, threads }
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
const { stories, queues, windows, outputs, threads } = loadStories()
const agents = loadAgents()
const stats = new Map()
for (const a of agents ?? []) {
  const found = typeof a?.sessionId === 'string' ? json(text(`${root}/session-stats/${a.sessionId}.json`)) : undefined
  if (found !== undefined && found !== null && typeof found === 'object') stats.set(a.sessionId, found)
}
const status = json(text(`${root}/capacity/status.json`))
const watches = (status !== undefined && soft(() => watchesOf(status))) || []
// Whose tests a hold or a queued launch is for stands in its own file too, and most of its hours and its place, for a status.json an older
// flowkit-capacity wrote: a session that runs since before an update keeps the command it started with.
const held = new Map()
for (const [folder, key, newest] of [['resources', 'name', 'readyAbout'], ['queue', 'id', 'startsAbout']]) {
  for (const row of Array.isArray(status?.[folder]) ? status[folder] : []) {
    if (row?.[newest] === undefined && /^[\w.-]+$/.test(row?.[key])) held.set(`${folder}/${row[key]}`, json(text(`${root}/capacity/${folder}/${row[key]}.json`)))
  }
}
const parked = parkedOf(text(`${root}/flowkit/parked.json`) ?? '', now)
// The answer channel's pending records (docs/ask.md): one whose hook is gone is stale.
const pending = `${root}/flowkit/ask/pending`
const asked = (soft(() => readdirSync(pending)) ?? [])
  .filter(n => n.endsWith('.json') && !n.startsWith('.'))
  .map(n => json(text(`${pending}/${n}`)))
  .filter(r => Number.isInteger(r?.hook_pid) && r.hook_pid > 0 && isAlive(r.hook_pid))
// The retry record of each live session's process (handoff's handoff.py), whether its waiter lives (a usage
// limit's: the one that wrote the planned continue; an API error's: the one whose lock holds its pid), and for a
// usage limit the account file of its login (handoff's account_file).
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
  const waiter = record.kind === 'rate_limit' ? record.continues_at?.pid : Number(text(`${root}/flowkit/retry/${a.sessionId}-${a.pid}.lock`))
  const account = record.kind === 'rate_limit' && 'config' in record ? accountOf(record.config) : undefined
  retries.set(a.sessionId, { record, pid: a.pid, isWaiterAlive: Number.isInteger(waiter) && waiter > 0 && isAlive(waiter), account })
}
// The command auto mode refused, on which each live session's process ended its turn (handoff's handoff.py).
const refusals = new Map()
for (const a of agents ?? []) {
  if (typeof a?.sessionId !== 'string' || !/^[\w.-]+$/.test(a.sessionId) || !Number.isInteger(a.pid)) continue
  const record = json(text(`${root}/flowkit/refused/${a.sessionId}.json`))
  if (record?.pid === a.pid) refusals.set(a.sessionId, { record, pid: a.pid })
}
// Since when each live session sits at its prompt, and its last words (handoff's handoff.py): a session resumed since keeps them.
const stopped = new Map()
for (const a of agents ?? []) {
  if (typeof a?.sessionId !== 'string' || !/^[\w.-]+$/.test(a.sessionId)) continue
  const record = json(text(`${root}/flowkit/stopped/${a.sessionId}.json`))
  if (record?.session === a.sessionId) stopped.set(a.sessionId, record)
}
// The sessions that only keep watches (handoff's capacity.py writes running.json, Claude Code its own record of
// each process), and the sessions from before the boot with the last restore's run and the hold after the boot
// (restart-hold-off lifts it): no transcript is read.
const running = text(`${root}/capacity/running.json`)
const free = new Map()
for (const a of agents ?? []) {
  const n = running === undefined || !Number.isInteger(a?.pid) ? 0 : freeWatchesOf(running, text(`${root}/sessions/${a.pid}.json`), a, now)
  if (n > 0) free.set(a.sessionId, n)
}
const closed = new Set((stories ?? []).flatMap(s => s.closedIds ?? []))
const restore = restoreOf(running, text(`${root}/capacity/restore.json`), agents, closed, now, booted, isAlive, text(`${root}/capacity/restart-hold-off`))
const entries = json(text(`${root}/flowkit/sessions.json`))
const answered = text(`${root}/flowkit/handover-replies.jsonl`)
const handed = handedOf(text(`${root}/flowkit/handovers.jsonl`))
const checks = checksOf(text(`${root}/flowkit/board-check.json`))
const ticks = text(`${root}/flowkit/board-ticks.json`)
const marks = ticksOf(ticks)
const beside = {
  workspaces: workspacesOf(text(`${env.XDG_CONFIG_HOME || `${homedir()}/.config`}/flowkit/workspaces.conf`) ?? ''),
  filed: filedOf(entries),
  status,
  held,
  // what the watch poller last heard from the forge of the requests no watch looks at (handoff's watch.py)
  forge: json(text(`${root}/flowkit/requests.json`)),
  retries,
  refusals,
  stopped,
  // the restart hold, as handoff's capacity.py reads it: void once the machine has booted since, or past its end
  restartHold: restartHoldOf(
    text(`${root}/capacity/restart-hold`),
    soft(() => statSync(`${root}/capacity/restart-hold`).mtimeMs),
    booted,
    now,
  ),
  // why a restart is needed, by the last look of handoff's tick pass in this boot
  restartReasons: restartReasonsOf(text(`${root}/capacity/restart-reasons.json`), booted),
  free,
  restore,
  asked,
  parked,
  // the sessions closes left for the user to start (handoff's flowkit/waiting), for the steps that hold one
  waiting: waitingIn(root),
  ...tickedOf(stories, ticks),
  titles: titlesOf(ticks),
  parts: checkedPartsOf(ticks),
  unticked: untickedOf(ticks),
  // the To Do Check's automatic run's file, and whether its run under way lives (a process of this boot)
  checks,
  isChecking: isRunning(checks?.checking),
  queues,
  // what the user handed a session (handoff's `flowkit-session hand`) and where each went
  handed,
  // and what the session it went to answered, at the end of the turn that read it
  replies: repliesOf(answered, new Map(handed.map(h => [h.id, h.session]))),
  everyReply: everyReplyOf(answered),
  // the questions kept beside each story file
  threads,
  windows,
  outputs,
  todoWalk: text(`${root}/flowkit/todo-walk.jsonl`),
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

// What a session's run said: its session as started and as it said it, and its result; or why it failed, a word
// and a sentence (README "The To Do Check").
const outcome = run => {
  if (run.isMissing) return { session: null, error: ['claude', 'claude is not on PATH: no session was started'] }
  const started = { model: CHECK_MODEL, effort: CHECK_EFFORT, id: null, costUsd: null, ms: null }
  if (run.isLate) return { session: started, error: ['timeout', `the session took longer than ${CHECK_MS / 60_000} minutes: it was stopped`] }
  const last = run.stderr.trim().split('\n').pop() ?? ''
  if (run.code !== 0 && /unknown option/i.test(run.stderr)) return { session: started, error: ['old', `this claude does not know a flag the check passes: ${last}`] }
  const said = json(run.stdout)
  if (said === undefined || said === null || typeof said !== 'object' || Array.isArray(said)) {
    return { session: started, error: ['answer', `the session printed no answer${run.code === 0 ? '' : ` (exit ${run.code})`}${last === '' ? '' : `: ${last}`}`] }
  }
  const told = {
    ...started,
    id: typeof said.session_id === 'string' ? said.session_id : null,
    costUsd: typeof said.total_cost_usd === 'number' ? said.total_cost_usd : null,
    ms: typeof said.duration_ms === 'number' ? said.duration_ms : null,
  }
  if (run.code !== 0 || said.is_error === true || typeof said.result !== 'string') {
    const why = typeof said.result === 'string' && said.result.trim() !== '' ? said.result.trim() : typeof said.subtype === 'string' ? said.subtype : last || 'no result'
    return { session: told, error: ['failed', `the session failed: ${why}`] }
  }
  return { session: told, result: said.result }
}

// A file a step's What to do names, for the check (filesOf, decision 189): its time and its text, the text of a file of
// at most LOOK_MAX bytes only; null where nothing is there, undefined for a folder or anything else that is no file.
const LOOK_MAX = 1_000_000
const look = path => {
  const real = soft(() => realpathSync(path.replace(/^~(?=\/)/, homedir()).replace(/^\$\{?CLAUDE_CONFIG_DIR\}?(?=\/)/, root)))
  const stat = real === undefined ? undefined : soft(() => statSync(real))
  if (stat === undefined) return null
  if (!stat.isFile()) return undefined
  return { modified: stat.mtimeMs, text: stat.size <= LOOK_MAX ? (text(real) ?? null) : null }
}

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
  const digest = unknown === undefined ? digestOf(exported, stories, keys, look, threads) : undefined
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
  const told = outcome(await session(digest.text, isAuto ? CHECK_AUTO_PROMPT : CHECK_PROMPT))
  answer.session = told.session
  if (told.error !== undefined) return fail(...told.error)
  const read = answersOf(told.result, digest.steps, digest.stories, isAuto ? { unticked: beside.unticked } : undefined)
  if (read.kept.length + read.proposals.length === 0) {
    return fail('answer', `the session's answer names none of the ${digest.steps.length} steps`, { unanswered: read.unanswered, unread: read.unread })
  }
  return { out: { ...answer, ...read }, code: 0, digest, read }
}

// The files in the stories folder a step's text names by path (pathsOf), its story's own aside, at most ASK_FILES:
// each resolved, through a link too, and none that leads out of the folder.
const namedFiles = (said, story) => {
  const dir = soft(() => realpathSync(`${root}/stories`))
  const own = soft(() => realpathSync(`${root}/stories/${story}.md`))
  const files = []
  for (const path of pathsOf(said)) {
    const real = soft(() => realpathSync(path.replace(/^~(?=\/)/, homedir()).replace(/^\$\{?CLAUDE_CONFIG_DIR\}?(?=\/)/, root)))
    if (dir === undefined || real === undefined || !real.startsWith(`${dir}/`) || real === own || files.some(f => f.real === real)) continue
    const body = soft(() => statSync(real).isFile()) === true ? text(real) : undefined
    if (body !== undefined) files.push({ real, path, text: body })
    if (files.length === ASK_FILES) break
  }
  return files
}

// What ask asked and was answered, kept as a question about its step: two lines of the story's thread file (threadOf) and
// the `> question` line of its story file. Its id, null where it could not be written.
const keepAsked = (story, step, said, run) =>
  soft(() => {
    const [id, filed, path] = [randomBytes(4).toString('hex'), Date.now(), `${root}/stories/${story}`]
    const from = { name: CHECK_MODEL, session: run.id, filed }
    const question = asking.question?.trim() || ASK_QUESTION
    const rows = [
      { kind: 'question', id, at: now, text: question, steps: [idOf(story, step.text)], via: 'ask', by: env.CLAUDECODE ? 'a session' : null, ...from },
      { kind: 'reply', id, at: filed, text: said, ...from },
    ]
    const append = (file, lines) => {
      const body = text(file) ?? ''
      appendFileSync(file, `${body === '' || body.endsWith('\n') ? '' : '\n'}${lines.join('\n')}\n`)
    }
    append(`${path}${THREAD_FILE}`, rows.map(r => JSON.stringify(r)))
    append(`${path}.md`, [questionNote(id, filed)])
    return id
  }) ?? null

// ask: one session's answer about one step of the snapshot, open or ticked, kept in its task's thread.
const ask = async () => {
  const answer = { version: ASK_VERSION, at: now, key: asking.key, id: null, answer: null, session: null, error: null, text: null }
  const fail = (word, sentence, more = {}) => ({ out: { ...answer, ...more, error: word, text: sentence }, code: 1, said: sentence })
  if (stories === undefined) return fail('stories', `${root}/stories cannot be read`)
  const card = exported.stories.find(c => c.steps.some(s => s.key === asking.key))
  const step = card?.steps.find(s => s.key === asking.key)
  if (step === undefined) return fail('gone', `no step has the key ${asking.key} now`)
  const told = outcome(
    await session(
      askTextOf({
        at: now,
        step,
        story: card.story,
        about: card.about,
        sessions: namerOf(stories, exported)(step.text),
        file: text(`${root}/stories/${card.story}.md`) ?? '',
        files: namedFiles(step.text, card.story),
        before: asking.before,
        question: asking.question,
      }),
      ASK_PROMPT,
    ),
  )
  if (told.error !== undefined) return fail(...told.error, { session: told.session })
  if (told.result.trim() === '') return fail('answer', 'the session said nothing', { session: told.session })
  const said = told.result.trim()
  return { out: { ...answer, id: keepAsked(card.story, step, said, told.session), answer: said, session: told.session }, code: 0 }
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
  const result = await (verb === 'ask' ? ask() : check())
  const { out, code, said } = result
  if (isAuto) keep(result)
  if (said !== undefined) console.error(`flowkit-board: ${said}`)
  if (out !== undefined) console.log(JSON.stringify(out))
  process.exitCode = code
}
