// flowkit-board tick, untick and carry: the one writer of flowkit/board-ticks.json, the FOR ME ticks
// (README "The ticks' file"). A call takes the lock, reads the file, changes it, writes it whole and
// prints it as it is after. Beside the ticks it keeps when each was set, and what the carry ticked.
import { closeSync, mkdirSync, openSync, readdirSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'

import { TICKS_VERSION, carryOf, isCarryDue, parseStory, ticksOf } from '../hooks/model.ts'

const USAGE = `flowkit-board tick <key>... | untick <key>... | carry

Sets, or takes off, the tick of each FOR ME step named: a step's \`key\` in \`flowkit-board
snapshot\`. With \`-\` as the only key they are read from stdin, as a JSON list. A tick keeps the
time it was set, in epoch milliseconds; an untick drops it. Prints the ticks' file as it is after:
{"version": ${TICKS_VERSION}, "ticks": {"<key>": true}, "at": {"<key>": <ms>}, "carry": {"at": <ms>, "keys": [...]}}.
carry, once per file: ticks what the newest final report's cut of the steps (board 0.6.0) newly
shows on a story that showed no open step before it, and keeps those keys in \`carry\`. The Pane
runs it; a file a tick creates is born carried.`

// A writer holds the lock for milliseconds, so one this old was left by a writer that was killed.
// Two waiters that take such a lock away in the same instant can both go on: one's change is then
// lost, the file stays whole.
const STALE_MS = 10_000
const WAIT_MS = 5000

const [verb, ...named] = process.argv.slice(2)
let keys = named
if (named.length === 1 && named[0] === '-') {
  try {
    keys = JSON.parse(readFileSync(0, 'utf8'))
  } catch {
    keys = undefined
  }
}
const isKey = key => typeof key === 'string' && key.split('|').length >= 3
const isCarry = verb === 'carry' && named.length === 0
if (!isCarry && ((verb !== 'tick' && verb !== 'untick') || !Array.isArray(keys) || keys.length === 0 || !keys.every(isKey))) {
  console.error(USAGE)
  process.exit(2)
}

const root = process.env.CLAUDE_CONFIG_DIR || `${homedir()}/.claude`
const dir = `${root}/flowkit`
const file = `${dir}/board-ticks.json`
const lock = `${file}.lock`
const pause = ms => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms)
const read = () => {
  try {
    return readFileSync(file, 'utf8')
  } catch (e) {
    if (e?.code !== 'ENOENT') throw e
    return undefined
  }
}

// The story files a carry needs, as the snapshot reads them: read before the lock is taken, and only
// while the file is still to be carried. None where their folder cannot be read: nothing is carried.
let stories
let isDue = false
try {
  isDue = isCarry && isCarryDue(read())
} catch {
  // the file cannot be read: the write below says so
}
if (isDue) {
  try {
    stories = readdirSync(`${root}/stories`)
      .filter(n => n.endsWith('.md') && !n.endsWith('.tests.md'))
      .flatMap(n => {
        try {
          return [parseStory(n.slice(0, -3), readFileSync(`${root}/stories/${n}`, 'utf8'), 0)].filter(s => s !== undefined)
        } catch {
          return []
        }
      })
  } catch (e) {
    if (e?.code !== 'ENOENT') {
      console.error(`flowkit-board: ${root}/stories cannot be read: nothing is carried`)
      process.exit(1)
    }
    stories = []
  }
}

const locked = work => {
  mkdirSync(dir, { recursive: true })
  const until = Date.now() + WAIT_MS
  let held
  while (held === undefined) {
    try {
      held = openSync(lock, 'wx')
    } catch (e) {
      if (e?.code !== 'EEXIST') throw e
      try {
        if (Date.now() - statSync(lock).mtimeMs > STALE_MS) unlinkSync(lock)
      } catch {
        // gone meanwhile: the next try takes it
      }
      if (Date.now() > until) throw new Error(`${lock} is held by another writer`)
      pause(20)
    }
  }
  try {
    return work()
  } finally {
    closeSync(held)
    unlinkSync(lock)
  }
}

try {
  const after = locked(() => {
    const text = read()
    const ticks = ticksOf(text)
    if (ticks === undefined) throw new Error(`${file} is no ticks file of version ${TICKS_VERSION}: it is left as it is`)
    // The carry, on a file still to be carried under the lock too (else another carry came first).
    const carried = stories !== undefined && isCarryDue(text) ? carryOf(stories, ticks) : undefined
    const next = { ...ticks }
    for (const key of carried ?? []) next[key] = true
    for (const key of isCarry ? [] : keys) {
      if (verb === 'tick') next[key] = true
      else delete next[key]
    }
    // When each tick still set was set: now for one set here, as before for the rest, none for a
    // tick of board 0.4.0 or older nor for a carried one. A time of a key no longer ticked goes,
    // and so does one that is no time: those releases copied the map along and kept the time of a
    // key they unticked.
    const before = text === undefined ? {} : JSON.parse(text)
    const was = before.at !== null && typeof before.at === 'object' && !Array.isArray(before.at) ? before.at : {}
    const now = Date.now()
    const at = {}
    for (const key of Object.keys(next)) {
      if (ticks[key] !== true && carried?.includes(key) !== true) at[key] = now
      else if (Number.isFinite(was[key])) at[key] = was[key]
    }
    const isTimed = Object.hasOwn(before, 'at') || Object.keys(at).length > 0
    const isChanged = Object.keys(next).length !== Object.keys(ticks).length || (isTimed && JSON.stringify(at) !== JSON.stringify(before.at))
    // What a later release keeps beside the ticks stays. A carry keeps the keys it ticked; a file
    // this call creates had no ticks to carry and is born carried.
    const mark =
      carried !== undefined ? { carry: { at: now, keys: carried } } : text === undefined && isChanged ? { carry: { at: now, keys: [] } } : {}
    const out = JSON.stringify({ ...before, version: TICKS_VERSION, ticks: next, ...(isTimed ? { at } : {}), ...mark })
    if (isChanged || carried !== undefined) {
      const fresh = `${file}.${process.pid}.tmp`
      writeFileSync(fresh, `${out}\n`)
      renameSync(fresh, file)
    }
    return out
  })
  console.log(after)
} catch (e) {
  console.error(`flowkit-board: ${e?.message ?? e}`)
  process.exit(1)
}
