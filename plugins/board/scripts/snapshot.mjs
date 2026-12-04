// flowkit-board's work: reads what the board reads (README "What it reads"), the listed workspaces,
// the sessions' entries and the answer channel's pending records, and prints its stories, what
// waits for the user, the open watches and the capacity as JSON. A part that cannot be read leaves
// the rest, as on the board.
import { execFileSync } from 'node:child_process'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { homedir } from 'node:os'

import { buildSnapshot, carryOf, exportOf, filedOf, isCarryDue, parkedOf, parseStory, parseTests, rolesOf, tickTimesOf, ticksOf, watchesOf, workspacesOf } from '../hooks/model.ts'

const USAGE = `flowkit-board snapshot [--agents -]
flowkit-board tick <key>... | untick <key>... | carry
flowkit-board version [--json]

snapshot prints one JSON object: the stories of ~/.claude/stories as the board's cards, and the
live sessions of no story. The sessions come from \`claude agents --json --all\`; with \`--agents -\`
they are read from stdin instead (that command's JSON, for a caller that already has it).
tick and untick set and take off the tick of a FOR ME step, named by its \`key\` in the snapshot.`

const TESTS = '.tests.md'
const args = process.argv.slice(2)
if (args[0] !== 'snapshot' || (args.length > 1 && args.slice(1).join(' ') !== '--agents -')) {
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
const text = path => soft(() => readFileSync(path, 'utf8'))
const json = raw => (raw === undefined ? undefined : soft(() => JSON.parse(raw)))

// The story files, and every test queue, <name>.tests.md, by name: beside a story file it is that
// story's too.
const loadStories = () => {
  const dir = `${root}/stories`
  let names
  try {
    names = readdirSync(dir)
  } catch (e) {
    return e?.code === 'ENOENT' ? { stories: [], queues: [] } : { stories: undefined, queues: [] }
  }
  const queues = names
    .filter(n => n.endsWith(TESTS))
    .sort()
    .flatMap(n => {
      const body = text(`${dir}/${n}`)
      return body === undefined ? [] : [{ name: n.slice(0, -TESTS.length), tests: parseTests(body) }]
    })
  const stories = []
  for (const name of names.filter(n => n.endsWith('.md') && !n.endsWith(TESTS))) {
    const body = text(`${dir}/${name}`)
    const mtimeMs = soft(() => statSync(`${dir}/${name}`).mtimeMs)
    const story = body === undefined || mtimeMs === undefined ? undefined : parseStory(name.slice(0, -3), body, mtimeMs, true)
    if (story === undefined) continue
    const queue = queues.find(q => q.name === story.name)
    if (queue !== undefined) story.tests = queue.tests
    stories.push(story)
  }
  return { stories, queues }
}

const loadAgents = () => {
  const raw =
    args.length > 1
      ? text(0)
      : soft(() =>
          execFileSync('claude', ['agents', '--json', '--all'], {
            encoding: 'utf8',
            timeout: 5000,
            stdio: ['ignore', 'pipe', 'ignore'],
            env: { ...env, PATH: `${env.PATH ?? ''}:${homedir()}/.local/bin:/opt/homebrew/bin:/usr/local/bin` },
          }),
        )
  const parsed = json(raw)
  return Array.isArray(parsed) ? parsed : undefined
}

const now = Date.now()
const { stories, queues } = loadStories()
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
const entries = json(text(`${root}/flowkit/sessions.json`))
const ticks = text(`${root}/flowkit/board-ticks.json`)
// A file not carried yet is shown as the carry will leave it (`flowkit-board carry`, which the Pane
// runs): this command writes nothing.
const marks = ticksOf(ticks)
const carried = marks !== undefined && stories !== undefined && isCarryDue(ticks) ? carryOf(stories, marks) : []
const beside = {
  workspaces: workspacesOf(text(`${env.XDG_CONFIG_HOME || `${homedir()}/.config`}/flowkit/workspaces.conf`) ?? ''),
  filed: filedOf(entries),
  status,
  asked,
  parked,
  ticks: marks === undefined ? undefined : { ...marks, ...Object.fromEntries(carried.map(key => [key, true])) },
  tickedAt: tickTimesOf(ticks),
  queues,
}
console.log(JSON.stringify(exportOf(stories, buildSnapshot(stories, agents, stats, now, watches, parked, rolesOf(entries)), beside)))
