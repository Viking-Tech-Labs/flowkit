import { atom, read, update } from 'claude-code'
import type { CommandRunInput, EngineInterface, Register } from 'claude-code'

import type { CapacityStatus, Card, Chip, Snapshot } from '../types'
import {
  STOPPED_MS,
  aboutLine,
  age,
  buildSnapshot,
  capacityLines,
  capacityParts,
  countsOf,
  formeLines,
  freeWatchesOf,
  heldOf,
  isCarryDue,
  isShown,
  isStoryFile,
  limitOf,
  mergeTicks,
  neededOf,
  openSteps,
  parkedOf,
  pruneTicks,
  refusedOf,
  restoreLine,
  restoreOf,
  rolesOf,
  sessionLines,
  stateLabel,
  stateWord,
  stoppedOf,
  storyLines,
  watchLines,
  watchesOf,
  parseStory,
  parseTests,
  usageLines,
  usd,
  waitingOf,
  watchesLabel,
} from './model'
import type { Agent, NeededBy, Stats, Stopped, Story, Ticks, Waiting } from './model'

const PANE = 'board'
// A card with more steps than this lists the open ones only, until its button shows all.
const CAP = 5
const REFRESH_MS = 8000
// Characters of a stopped session's last words in its row, of which the Pane shows what fits its width.
const LAST_WORDS = 200
const TESTS = '.tests.md'
const TICKS = 'flowkit/board-ticks.json'
// A launch waits for its story's lock, for its session to be listed and for its link: minutes at most.
const START_MS = 5 * 60_000
// The sessions come from `claude agents --json --all`: interactive ones carry `status`, background
// ones `state`, and `status` too while their process runs.
const AGENTS = [
  '/bin/sh',
  '-c',
  'PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH" exec claude agents --json --all',
]

const snapshot = atom({ plugin: 'board', key: 'snapshot' } as const, null)
const ticks = atom({ plugin: 'board', key: 'ticks' } as const, {})
const isOlderShown = atom({ plugin: 'board', key: 'isOlderShown' } as const, false)
const expanded = atom({ plugin: 'board', key: 'expanded' } as const, {})
const startNotes = atom({ plugin: 'board', key: 'startNotes' } as const, {})

const soft = <T,>(work: Promise<T>): Promise<T | undefined> => work.catch(() => undefined)

const widthOf = (e: CommandRunInput): number => Math.min(100, Math.max(60, e.presentation.columns - 6))

// The story files, and the names of all of them: a file that cannot be read is left out of the
// first and kept in the second. No stories directory yet is no story, not an error.
const loadStories = async ($: EngineInterface, root: string): Promise<{ stories: Story[]; files: string[] }> => {
  const dir = `${root}/stories`
  const listed = await $.fs.list(dir).catch((e: unknown) => {
    if (/ENOENT|no such file|not found/i.test(String(e instanceof Error ? e.message : e))) return []
    throw e
  })
  // <story>.tests.md beside a story file is its test queue, not a story.
  const queues = new Set(listed.filter(f => f.kind === 'file' && f.name.endsWith(TESTS)).map(f => f.name.slice(0, -TESTS.length)))
  const files = listed.filter(f => f.kind === 'file' && isStoryFile(f.name))
  const rows = await Promise.all(
    files.map(async f => {
      const text = await soft($.fs.read(`${dir}/${f.name}`))
      const story = text === undefined ? undefined : parseStory(f.name.slice(0, -3), text, f.mtimeMs)
      if (story !== undefined && queues.has(story.name)) {
        const tests = await soft($.fs.read(`${dir}/${story.name}${TESTS}`))
        if (tests !== undefined) story.tests = parseTests(tests)
      }
      return story
    }),
  )
  return { stories: rows.filter((r): r is Story => r !== undefined), files: files.map(f => f.name.slice(0, -3)) }
}

const rootOf = async ($: EngineInterface): Promise<string> =>
  (await $.env.get('CLAUDE_CONFIG_DIR')) || `${(await $.env.get('HOME')) ?? ''}/.claude`

// The ticks are flowkit/board-ticks.json, which `flowkit-board tick` and `untick` alone write. For this
// release the store still holds a copy under `ticks`, as the release before reads and writes it,
// and under `ticksBase` what that copy held when the two were last brought together (model.ts,
// mergeTicks). The release after reads the file alone and drops both keys.
type Held = { text: string | undefined; store: Ticks; base: Ticks }

const stored = async ($: EngineInterface, key: string): Promise<Ticks> => {
  const value = await soft($.store.get(key))
  return typeof value === 'object' && value !== null ? (value as Ticks) : {}
}

// The plugin's own command, with the usual homes of bun and Node after the session's PATH, and no CLAUDECODE: what
// the Pane ticks is your press, not the session's that shows it.
const board = ($: EngineInterface, args: readonly string[], stdin?: string) =>
  soft(
    $.process.run(
      ['/bin/sh', '-c', 'unset CLAUDECODE; PATH="$PATH:$HOME/.bun/bin:/opt/homebrew/bin:/usr/local/bin" exec "$0" "$@"', `${$.plugin.root}/bin/flowkit-board`, ...args],
      { ...(stdin === undefined ? {} : { stdin }), timeoutMs: 10_000 },
    ),
  )

const loadTicks = async ($: EngineInterface, root: string): Promise<Held> => ({
  text: await soft($.fs.read(`${root}/${TICKS}`)),
  store: await stored($, 'ticks'),
  base: await stored($, 'ticksBase'),
})

const put = async ($: EngineInterface, verb: 'tick' | 'untick', keys: readonly string[]): Promise<boolean> => {
  if (keys.length === 0) return true
  return (await board($, [verb, '-'], JSON.stringify(keys)))?.exitCode === 0
}

const isSame = (a: Ticks, b: Ticks): boolean => Object.keys(a).length === Object.keys(b).length && Object.keys(a).every(key => b[key] === true)

// Brings the file and the store's copy together, without the ticks of a story whose file is gone,
// and returns the ticks to show. What the file could not be told (the command did not run, the
// file is not one this release reads) stays in the store and is told at a later refresh. A file not
// carried yet is carried once it holds what the store adds (`flowkit-board carry`), and the two are
// brought together again.
const settle = async ($: EngineInterface, held: Held, files: readonly string[] | undefined): Promise<Ticks> => {
  const merged = mergeTicks(held.text, held.store, held.base)
  const kept = files === undefined ? merged.ticks : pruneTicks(merged.ticks, files)
  if (!merged.isRead) {
    if (!isSame(held.store, kept)) await $.store.set('ticks', kept)
    return kept
  }
  const tick = merged.tick.filter(key => kept[key] === true)
  const untick = Object.keys(merged.file).filter(key => kept[key] !== true)
  if ((await put($, 'tick', tick)) && (await put($, 'untick', untick))) {
    if (!isSame(held.store, kept)) await $.store.set('ticks', kept)
    if (!isSame(held.base, kept)) await $.store.set('ticksBase', kept)
    if (isCarryDue(held.text) && (await board($, ['carry']))?.exitCode === 0) {
      const carried = await loadTicks($, await rootOf($))
      if (!isCarryDue(carried.text)) return settle($, carried, files)
    }
  }
  return kept
}

type World = { snap: Snapshot; files: string[] | undefined; held: Held; marks: Ticks }

// The saved sessions that wait for their start: handoff's entries whose saved prompt is still there.
const loadWaiting = async ($: EngineInterface, root: string): Promise<Waiting[]> => {
  const dir = `${root}/flowkit/waiting`
  const rows = await Promise.all(
    (await $.fs.list(dir))
      .filter(f => f.name.endsWith('.json'))
      .map(async f => {
        const entry = waitingOf(f.name, await soft($.fs.read(`${dir}/${f.name}`)))
        return entry !== null && (await soft($.fs.exists(entry.prompt))) === true ? entry : null
      }),
  )
  return rows.filter((w): w is Waiting => w !== null)
}

// The machine's boot time (epoch ms), asked once per process (no process outlives a boot), and whether a
// restore's worker (`pid`) lives, asked of the system only while running.json or restore.json is there to read:
// unknown, a run is taken as its file says it.
let bootedMs: number | undefined
const system = async ($: EngineInterface, pid: number | undefined): Promise<{ booted?: number; isAlive: boolean }> => {
  const boot = bootedMs === undefined ? "{ sysctl -n kern.boottime || grep '^btime' /proc/stat; } 2>/dev/null" : ''
  const alive = pid === undefined ? '' : `kill -0 ${pid} 2>/dev/null && echo alive`
  if (boot === '' && alive === '') return { booted: bootedMs, isAlive: true }
  const ran = await soft($.process.run(['/bin/sh', '-c', [boot, alive].filter(c => c !== '').join('; ')], { timeoutMs: 5000 }))
  const found = /sec = (\d+)|^btime (\d+)/m.exec(ran?.stdout ?? '')
  if (found !== null) bootedMs = Number(found[1] ?? found[2]) * 1000
  return {
    ...(bootedMs === undefined ? {} : { booted: bootedMs }),
    isAlive: ran === undefined || pid === undefined || /^alive$/m.test(ran.stdout),
  }
}

// The working sessions that only keep watches, by id, and the restore: from handoff's running.json,
// restore.json and restart-hold-off and Claude Code's own record of each busy process, never a transcript.
const sessionsOf = async ($: EngineInterface, root: string, agents: readonly Agent[] | undefined, stories: readonly Story[] | undefined, now: number) => {
  const [running, restored, off] = await Promise.all([
    soft($.fs.read(`${root}/capacity/running.json`)),
    soft($.fs.read(`${root}/capacity/restore.json`)),
    soft($.fs.read(`${root}/capacity/restart-hold-off`)),
  ])
  const free: Record<string, number> = {}
  if (running !== undefined) {
    await Promise.all(
      (agents ?? [])
        .filter(a => a.status === 'busy' && a.pid !== undefined && a.sessionId !== undefined)
        .map(async a => {
          const n = freeWatchesOf(running, await soft($.fs.read(`${root}/sessions/${a.pid}.json`)), a, now)
          if (n > 0) free[a.sessionId ?? ''] = n
        }),
    )
  }
  if (running === undefined && restored === undefined) return { free }
  let pid: number | undefined
  try {
    const run = JSON.parse(restored ?? '{}') as { state?: unknown; pid?: unknown }
    if (run.state === 'running' && Number.isInteger(run.pid)) pid = run.pid as number
  } catch {}
  const { booted, isAlive } = await system($, pid)
  const closed = new Set((stories ?? []).flatMap(s => s.closedIds ?? []))
  const restore = restoreOf(running, restored, agents, closed, now, booted, () => isAlive, off)
  return restore === null ? { free } : { free, restore }
}

// The tasks' sessions that sit at their prompt with nobody told, by id (stoppedOf), from handoff's records: a session's
// retry and refusal records are read where it has one of these, and a coordinator is none, whatever story names it.
const stoppedIn = async (
  $: EngineInterface,
  root: string,
  agents: readonly Agent[] | undefined,
  stories: readonly Story[] | undefined,
  snap: Snapshot,
  needed: ReadonlyMap<string, NeededBy>,
): Promise<Map<string, Stopped>> => {
  const record = async (path: string): Promise<unknown> => {
    try {
      return JSON.parse((await soft($.fs.read(`${root}/flowkit/${path}`))) ?? '') as unknown
    } catch {
      return undefined
    }
  }
  const records = new Map<string, unknown>()
  const held = rolesOf(await record('sessions.json'))
  await Promise.all(
    (agents ?? []).map(async a => {
      const id = a.sessionId ?? ''
      const stopped = id === '' ? undefined : await record(`stopped/${id}.json`)
      if (stopped === undefined) return
      records.set(id, stopped)
      const [limit, refused] = await Promise.all([record(`retry/${id}.json`), record(`refused/${id}.json`)])
      if (limitOf(limit, a.pid, snap.at, false, undefined) !== null || refusedOf(refused, a.pid) !== null) held.add(id)
    }),
  )
  return stoppedOf(stories, snap, records, needed, id => (snap.free?.[id] ?? 0) > 0, id => held.has(id))
}

// Everything the board and the text commands draw from: the sessions, the story files, the stats the
// status line writes, the ticks. A part that cannot be read leaves the rest.
const gather = async ($: EngineInterface): Promise<World> => {
  const root = await rootOf($)
  const [now, ran, loaded, held, stuck, waiting] = await Promise.all([
    $.clock.now(),
    soft($.process.run(AGENTS, { timeoutMs: 5000 })),
    soft(loadStories($, root)),
    soft($.fs.read(`${root}/capacity/status.json`)),
    soft($.fs.read(`${root}/flowkit/parked.json`)),
    soft(loadWaiting($, root)),
  ])
  let agents: Agent[] | undefined
  try {
    const parsed: unknown = ran?.exitCode === 0 ? JSON.parse(ran.stdout) : undefined
    if (Array.isArray(parsed)) agents = parsed as Agent[]
  } catch {
    agents = undefined
  }
  const stats = new Map<string, Stats>()
  await Promise.all(
    (agents ?? [])
      .filter(a => a.sessionId !== undefined)
      .map(async a => {
        const text = await soft($.fs.read(`${root}/session-stats/${a.sessionId}.json`))
        if (text === undefined) return
        try {
          stats.set(a.sessionId ?? '', JSON.parse(text) as Stats)
        } catch {
          // a file caught half-written: the row prints without its figures
        }
      }),
  )
  // Read last: a tick made while the slow reads ran is not overwritten.
  const marked = await loadTicks($, root)
  const found = await soft(sessionsOf($, root, agents, loaded?.stories, now))
  // No status.json is no capacity gate set up: the block is left out.
  let status: CapacityStatus | undefined
  let capacity: string[] | undefined
  try {
    if (held !== undefined) {
      status = JSON.parse(held) as CapacityStatus
      capacity = capacityParts(status, now, found?.restore)
    }
  } catch {
    status = undefined
    capacity = ['capacity/status.json could not be read']
  }
  const watches = status === undefined ? [] : watchesOf(status)
  const snap = buildSnapshot(loaded?.stories, agents, stats, now, watches, stuck === undefined ? [] : parkedOf(stuck, now))
  if (capacity !== undefined) snap.capacity = capacity
  if (watches.length > 0) snap.watches = watches
  if (found !== undefined && Object.keys(found.free).length > 0) snap.free = found.free
  if (found?.restore !== undefined) snap.restore = found.restore
  snap.starts = Object.fromEntries([...heldOf(loaded?.stories ?? [], snap, waiting ?? [])].map(([key, w]) => [key, w.name]))
  const marks = mergeTicks(marked.text, marked.store, marked.base).ticks
  const needed = neededOf(loaded?.stories, snap, marks)
  if (needed.size > 0) snap.needed = Object.fromEntries([...needed].map(([key, w]) => [key, w.name]))
  const stopped = await soft(stoppedIn($, root, agents, loaded?.stories, snap, needed))
  if (stopped !== undefined && stopped.size > 0) snap.stopped = Object.fromEntries(stopped)
  return { snap, files: loaded?.files, held: marked, marks }
}

const refresh = async ($: EngineInterface): Promise<void> => {
  const { snap, files, held } = await gather($)
  await update($, snapshot, () => snap)
  const kept = await settle($, held, files)
  await update($, ticks, () => kept)
}

// A press is written as the store's copy says it against its base, a tick it gained or one it
// lost, and then told to the file like any other: so it holds while the command cannot run.
const toggle = async ($: EngineInterface, key: string): Promise<void> => {
  const held = await loadTicks($, await rootOf($))
  const merged = mergeTicks(held.text, held.store, held.base)
  const isOn = merged.ticks[key] !== true
  const mark = (marks: Ticks, isIn: boolean): Ticks => {
    const { [key]: _, ...rest } = marks
    return isIn ? { ...rest, [key]: true } : rest
  }
  const store = mark(held.store, isOn)
  const base = merged.isRead ? mark(held.base, !isOn) : held.base
  await $.store.set('ticks', store)
  if (merged.isRead) await $.store.set('ticksBase', base)
  const kept = await settle($, { text: held.text, store, base }, undefined)
  await update($, ticks, () => kept)
}

// "start <name>" beside a step that holds a saved session's start: handoff's `flowkit-start done` starts the session
// behind its own gates and ticks the step once that went; what it refuses or queues is said under the step. The command is
// the copy in ~/.local/bin that handoff's setup leaves, which finds the newest handoff, else the installed handoff's
// own ($2), never one on PATH: a session's PATH may name an older release's folder. CLAUDE_PID is the process that
// shows the Pane: one inherited from a tmux server may name another session as who marked the step done.
const START = 'export CLAUDE_PID=$PPID; s="$HOME/.local/bin/flowkit-start"; [ -x "$s" ] || s="$2/bin/flowkit-start"; exec "$s" done "$1"'
const startingNote = (name: string): string => `starting ${name}…`
const startHeld = async ($: EngineInterface, key: string, name: string): Promise<void> => {
  const note = (text?: string) =>
    update($, startNotes, v => {
      const { [key]: _, ...rest } = v
      return text === undefined ? rest : { ...rest, [key]: text }
    })
  await note(startingNote(name))
  const plugins = await soft($.fs.read(`${await rootOf($)}/plugins/installed_plugins.json`))
  const handoff = /"handoff@flowkit":\s*\[[^\]]*?"installPath":\s*"([^"]+)"/.exec(plugins ?? '')?.[1] ?? ''
  const ran = await soft($.process.run(['/bin/sh', '-c', START, 'sh', key, handoff], { timeoutMs: START_MS }))
  let said: { result?: unknown; refused?: unknown; text?: unknown; model?: unknown; effort?: unknown; tickError?: unknown } = {}
  try {
    said = JSON.parse(ran?.stdout ?? '') as typeof said
  } catch {
    said = { text: ran?.stderr.trim().split('\n').pop() || 'flowkit-start gave no answer' }
  }
  const isGone = said.result === 'started' || said.result === 'queued' || said.result === 'ticked'
  // an effort above xhigh takes your own yes, which nothing inside a session can give: the line that gives it
  const line = said.refused === 'effort' ? `; in a shell of your own: flowkit-start done '${key.replace(/'/g, "'\\''")}' --confirm ${String(said.model ?? '')}/${String(said.effort)}` : ''
  if (!isGone) await note(`${name} was not started: ${String(said.text)}${line}`)
  else if (typeof said.tickError === 'string') await note(`${name} was ${said.result}, and the step was not ticked: ${said.tickError}`)
  else await note(said.result === 'queued' ? `${name} was queued: ${String(said.text)}` : undefined)
  await refresh($)
}

const hhmm = (ms: number): string => {
  const d = new Date(ms)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}:${String(d.getSeconds()).padStart(2, '0')}`
}

const linkLabel = (href: string): string => {
  const m = /([^/]+)\/(merge_requests|pull)\/(\d+)$/.exec(href.replace('/-/', '/'))
  return m === null ? href.replace(/^https?:\/\//, '') : `${m[2] === 'pull' ? 'PR #' : 'MR !'}${m[3]}  ${m[1]}`
}

const COLOR = { 'needs-you': 'warning', stalled: 'error', running: 'success', done: 'inactive' } as const

const chipLine = (c: Chip, now: number, free?: Record<string, number>): string =>
  [
    c.isReporter ? `${c.name} (reporter)` : c.name,
    stateLabel(c),
    c.state === 'working' && (free?.[c.id] ?? 0) > 0 ? watchesLabel(free?.[c.id] ?? 0) : '',
    c.ctx === undefined ? '' : `ctx ${c.ctx}%`,
    c.cost === undefined ? '' : usd(c.cost),
    c.startedAt === undefined ? '' : age(now - c.startedAt),
  ]
    .filter(part => part !== '')
    .join(' · ')

// "st-s1 · stopped 25m ago · The build runs…": its last words on one line, cut where the Pane ends.
const stoppedLine = (c: Chip, snap: Snapshot): string => {
  const { stoppedAt = snap.at, lastWords = null } = snap.stopped?.[c.id] ?? {}
  const watches = c.state === 'working' ? (snap.free?.[c.id] ?? 0) : 0
  return [c.name, `stopped ${age(snap.at - stoppedAt)} ago`, watches > 0 ? watchesLabel(watches) : '', aboutLine(lastWords ?? '', LAST_WORDS)].filter(part => part !== '').join(' · ')
}

const answer = (work: Promise<string>): Promise<{ text: string }> =>
  work.then(
    text => ({ text }),
    (error: unknown) => ({ text: `could not answer: ${String(error)}` }),
  )

const where = async ($: EngineInterface, e: CommandRunInput): Promise<string> => {
  const [{ snap, marks }, me, usage] = await Promise.all([gather($), $.session.id(), soft($.session.usage())])
  const chips = [...snap.cards.flatMap(c => c.chips), ...snap.loose]
  return [
    ...(snap.isAgentsKnown
      ? sessionLines(chips, me, snap.at, widthOf(e))
      : ['SESSIONS  `claude agents --json` did not answer']),
    '',
    ...usageLines(usage?.rateLimits, snap.at),
    '',
    ...(snap.capacity === undefined
      ? []
      : [...capacityLines(snap.capacity, widthOf(e)), ...watchLines(snap.watches ?? [], widthOf(e)), '']),
    ...(snap.isStoriesKnown
      ? storyLines(snap.cards, marks, snap.at, e.args.trim() === 'all')
      : ['STORIES  ~/.claude/stories could not be read']),
  ].join('\n')
}

const forme = async ($: EngineInterface, e: CommandRunInput): Promise<string> => {
  const { snap, marks } = await gather($)
  return formeLines(snap.cards, marks, snap.at, widthOf(e), e.args.trim()).join('\n')
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    // A reload fires session.start again; the commands are registered by then, which is no fault.
    await soft(
      $.command.register({
        name: 'board',
        description: 'Open the board: a card per story, its FOR ME steps to tick, its MR links',
        immediate: true,
      }),
    )
    await soft(
      $.command.register({
        name: 'where',
        description: 'Live sessions, usage windows and stories, now (no model turn)',
        argumentHint: '[all]',
        immediate: true,
      }),
    )
    await soft(
      $.command.register({
        name: 'forme',
        description: 'The FOR ME steps of each recent story, or of one (no model turn)',
        argumentHint: '[story]',
        immediate: true,
      }),
    )
    $.clock.every(REFRESH_MS, async () => {
      // Only a pane that is open costs a `claude agents` call.
      if ((await soft($.ui.panes()))?.some(p => p.id === PANE)) await soft(refresh($))
    })
    // A start under way when the plugin was loaded again is followed no more.
    await update($, startNotes, () => ({}))
    // With no board open: a reader of the ticks' file has what the store holds from this start on.
    await soft(rootOf($).then(async root => settle($, await loadTicks($, root), undefined)))
    return next(e)
  })

  on('command.run', { command: 'board' }, async $ => {
    const opened = await $.ui.open({ id: PANE, title: 'Board' })
    await soft(refresh($))
    return { text: opened.isPlaced ? 'Board opened.' : `The board could not be placed: ${opened.reason}` }
  })
  on('command.run', { command: 'where' }, ($, e) => answer(where($, e)))
  on('command.run', { command: 'forme' }, ($, e) => answer(forme($, e)))

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button, Link } = $.ui.resolve(e)
    const snap = await read($, snapshot)
    const marks = await read($, ticks)
    const isOlder = await read($, isOlderShown)
    const wide = await read($, expanded)
    const notes = await read($, startNotes)

    if (snap === null) return <Text dimColor>Reading the sessions and the story files…</Text>

    const counts = countsOf(snap.cards)
    const quiet = snap.cards.filter(c => !isShown(c, marks, snap.at))
    const shown = isOlder ? snap.cards : snap.cards.filter(c => !quiet.includes(c))
    const waitingLoose = snap.loose.filter(c => c.state === 'needs-you')
    let hot = 0

    const card = (c: Card) => {
      const open = openSteps(c, marks)
      // ten minutes at its prompt with nobody told: a grey row with its last words, in place of its line among the rest
      const stopped = c.chips.filter(chip => snap.at - (snap.stopped?.[chip.id]?.stoppedAt ?? Infinity) >= STOPPED_MS)
      const others = c.chips.filter(chip => !stopped.includes(chip))
      const live = others.filter(chip => chip.state === 'working' || chip.state === 'needs-you')
      const idle = others.filter(chip => chip.state === 'idle')
      const isFull = c.steps.length <= CAP || wide[c.story] === true
      const listed = isFull ? c.steps : open.slice(0, CAP)
      return (
        <Box key={`card:${c.story}`} flexDirection="column" borderStyle="round" borderColor={COLOR[c.state]} paddingX={1}>
          <Box flexDirection="row" justifyContent="space-between">
            <Text>
              <Text color={COLOR[c.state]} weight="bold">
                {stateWord(c.state)}
              </Text>{' '}
              <Text weight="bold">{c.story}</Text>
            </Text>
            <Text dimColor>
              {c.closes} {c.closes === 1 ? 'close' : 'closes'} · {age(snap.at - c.touchedMs)}
            </Text>
          </Box>
          <Text dimColor wrap="truncate-end">
            {c.why}
          </Text>
          {live.map(chip => (
            <Text key={`chip:${chip.id || chip.name}`} color={chip.state === 'needs-you' ? 'warning' : undefined} wrap="truncate-end">
              {chip.state === 'needs-you' ? '! ' : '● '}
              {chipLine(chip, snap.at, snap.free)}
            </Text>
          ))}
          {idle.length > 0 && (
            <Text dimColor wrap="truncate-end">
              idle at the prompt: {idle.map(chip => chip.name).join(', ')}
            </Text>
          )}
          {stopped.map(chip => (
            <Text key={`stopped:${chip.id}`} dimColor wrap="truncate-end">
              ○ {stoppedLine(chip, snap)}
            </Text>
          ))}
          {c.tests.length > 0 && (
            <Box flexDirection="column" marginTop={1}>
              <Text weight="bold">TEST QUEUE</Text>
              {c.tests.map((t, i) => (
                <Text key={`test:${c.story}:${i}`} wrap="truncate-end">
                  {[t.item, t.mr, t.device, t.state, t.eta, t.notes].filter(f => f !== '').join(' · ')}
                </Text>
              ))}
            </Box>
          )}
          {c.steps.length > 0 && (
            <Box flexDirection="column" marginTop={1}>
              <Text weight="bold">
                FOR ME{' '}
                <Text dimColor weight="regular">
                  {open.length} of {c.steps.length} to do
                </Text>
              </Text>
              {listed.flatMap(step => {
                const isDone = marks[step.key] === true
                const name = snap.starts?.[step.key]
                const waits = isDone ? undefined : snap.needed?.[step.key]
                const note = notes[step.key]
                hot += 1
                return [
                  <Box key={`row:${step.key}`} flexDirection="row" gap={1}>
                    <Button
                      key={`step:${step.key}`}
                      plain
                      dimColor={isDone}
                      hotkey={hot <= 9 ? String(hot) : undefined}
                      onPress={() => toggle($, step.key)}
                    >
                      {isDone ? '[x]' : '[ ]'}
                    </Button>
                    <Box flexShrink={1}>
                      <Button key={`text:${step.key}`} plain dimColor={isDone} onPress={() => toggle($, step.key)}>
                        {step.text}
                      </Button>
                    </Box>
                    {name !== undefined && note !== startingNote(name) && (
                      <Button key={`start:${step.key}`} plain onPress={() => startHeld($, step.key, name)}>
                        {`start ${name}`}
                      </Button>
                    )}
                  </Box>,
                  ...(waits === undefined ? [] : [<Text key={`waits:${step.key}`} dimColor>{`    ${waits} waits for this`}</Text>]),
                  ...(note === undefined ? [] : [<Text key={`note:${step.key}`} color="warning">{note}</Text>]),
                ]
              })}
              {c.steps.length > CAP && (
                <Button
                  plain
                  dimColor
                  key={`all:${c.story}`}
                  onPress={() =>
                    update($, expanded, v => {
                      const next = { ...v }
                      if (next[c.story] === true) delete next[c.story]
                      else next[c.story] = true
                      return next
                    })
                  }
                >
                  {isFull ? 'show the open steps only' : `show all ${c.steps.length} steps (${c.steps.length - listed.length} more)`}
                </Button>
              )}
            </Box>
          )}
          {c.links.length > 0 && (
            <Box flexDirection="column" marginTop={1}>
              {c.links.map(href => (
                <Link key={`link:${href}`} href={href} label={linkLabel(href)} />
              ))}
            </Box>
          )}
        </Box>
      )
    }

    return (
      <Box flexDirection="column">
        <Text>
          <Text weight="bold">BOARD</Text>{' '}
          <Text dimColor>
            {counts['needs-you'] + waitingLoose.length} need you · {counts.stalled} stalled · {counts.running} running · {counts.done}{' '}
            done · {hhmm(snap.at)}
          </Text>
        </Text>
        {snap.capacity !== undefined && (
          <Text>
            <Text weight="bold">CAPACITY</Text> <Text dimColor>{snap.capacity.join(' · ')}</Text>
          </Text>
        )}
        {snap.restore !== undefined && (snap.restore.missing.length > 0 || snap.restore.run?.state === 'running') && (
          <Text color={snap.restore.missing.some(s => s.restorable) ? 'warning' : undefined}>
            <Text weight="bold">RESTORE</Text> <Text dimColor>{restoreLine(snap.restore, bootedMs)}</Text>
          </Text>
        )}
        {!snap.isStoriesKnown && <Text color="error">~/.claude/stories could not be read</Text>}
        {!snap.isAgentsKnown && <Text color="error">`claude agents` did not answer: session states are missing</Text>}
        {snap.isStoriesKnown && snap.cards.length === 0 && (
          <Text dimColor>No story yet: a /handoff:close in a session with a Story line writes ~/.claude/stories/&lt;story&gt;.md.</Text>
        )}
        {waitingLoose.length > 0 && (
          <Box flexDirection="column" borderStyle="round" borderColor="warning" paddingX={1}>
            <Text color="warning" weight="bold">
              NEEDS YOU · sessions outside a story
            </Text>
            {waitingLoose.map(chip => (
              <Text key={`loose:${chip.id || chip.name}`} wrap="truncate-end">
                ! {chipLine(chip, snap.at)}
              </Text>
            ))}
          </Box>
        )}
        {shown.map(card)}
        {quiet.length > 0 && (
          <Button plain dimColor key="older" onPress={() => update($, isOlderShown, v => !v)}>
            {isOlder ? 'hide' : 'show'} {quiet.length} quiet {quiet.length === 1 ? 'story' : 'stories'}
          </Button>
        )}
        {snap.loose.length > 0 && (
          <Text dimColor>
            {snap.loose.filter(c => c.state === 'working').length} working and {snap.loose.filter(c => c.state === 'idle').length}{' '}
            idle outside a story: /where lists them
          </Text>
        )}
      </Box>
    )
  })
}
