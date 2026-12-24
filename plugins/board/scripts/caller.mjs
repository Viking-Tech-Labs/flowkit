// The Claude Code session that runs a `flowkit-board` command, and whether the user's word is with it, for a drop a session
// makes (README "A session's drop"). Nothing is written.
import { execFileSync } from 'node:child_process'
import { readFileSync, readdirSync } from 'node:fs'

import { chainOf, originOf, rolesOf } from '../hooks/model.ts'

// How long a line of the user's to a session counts as their word: handoff's handoff.py (PRESENT).
const PRESENT_MS = 5 * 60_000
const ABOVE_MAX = 32

const soft = work => {
  try {
    return work()
  } catch {
    return undefined
  }
}
const json = path => soft(() => JSON.parse(readFileSync(path, 'utf8')))

// The nearest process above this one that is a session's, by Claude Code's own record of each process, as handoff's
// handoff.py (caller) finds it: {id, name}, undefined for none, or where the processes cannot be listed.
export const callerIn = root => {
  const listed = soft(() => execFileSync('ps', ['-axo', 'pid=,ppid='], { encoding: 'utf8' })) ?? ''
  const above = new Map(listed.split('\n').map(row => row.trim().split(/\s+/).map(Number)))
  let pid = above.get(process.pid)
  for (let n = 0; n < ABOVE_MAX && pid > 1; n += 1) {
    const info = json(`${root}/sessions/${pid}.json`)
    if (info?.sessionId) return { id: info.sessionId, name: info.name || null }
    pid = above.get(pid)
  }
  return undefined
}

// The sessions that are no chain's: those flowkit's sessions file gives a role (a coordinator), by their ids, and the
// names of those that run now, by Claude Code's record of each.
export const coordinatorsIn = root => {
  const ids = rolesOf(json(`${root}/flowkit/sessions.json`))
  const names = new Set()
  for (const file of ids.size === 0 ? [] : (soft(() => readdirSync(`${root}/sessions`)) ?? [])) {
    const info = json(`${root}/sessions/${file}`)
    if (ids.has(info?.sessionId) && info.name) names.add(info.name)
  }
  return { ids, names }
}

// The names of a session's own chain in a story: of what the `Next:` lines join to its name, and to each name its sections and its
// to-dos there have by its id (one renamed since). None for a coordinator (`apart`, coordinatorsIn's), and outside a session.
export const ownChain = (story, who, apart) => {
  if (who === undefined || apart.ids.has(who.id)) return new Set()
  const filed = who.id === null ? [] : [...story.sections.filter(s => !s.isFinal && s.session === who.id), ...(story.needs ?? []).filter(w => w.session === who.id)]
  return new Set([who.name, ...filed.map(s => s.name)].filter(n => n !== null).flatMap(n => [...chainOf(story, n, apart.names)]))
}
// Whether a step is of that chain: one of its names lists it now, or first wrote it.
export const isOwn = (chain, story, step, ticks) => chain.size > 0 && (chain.has(step.from) || chain.has(originOf(story, step, ticks).name))

// Whether the user wrote to the session, or answered its question, in the last five minutes (`own` in handoff's mark of
// it: no line another session had typed there; a session started before handoff 0.55.0 has no `own` and is read by
// `typed`, which such a line stamps too), or `handover` is the id of a line they handed it: one that another session
// handed on (`by`) is not their word.
export const hasWord = (root, session, handover) => {
  const mark = json(`${root}/flowkit/context/${session}.json`)
  const said = mark?.own ?? mark?.typed
  if (Number.isFinite(said) && Date.now() - said * 1000 < PRESENT_MS) return true
  if (handover == null) return false
  const lines = soft(() => readFileSync(`${root}/flowkit/handovers.jsonl`, 'utf8')) ?? ''
  return lines.split('\n').some(line => {
    const handed = soft(() => JSON.parse(line))
    return handed?.id === handover && handed.session === session && !handed.by
  })
}
