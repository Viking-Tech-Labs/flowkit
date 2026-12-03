// flowkit-board tick and untick: the one writer of flowkit/board-ticks.json, the FOR ME ticks (README
// "The ticks' file"). A call takes the lock, reads the file, changes it, writes it whole and prints
// it as it is after. Beside the ticks it keeps when each was set.
import { closeSync, mkdirSync, openSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'

import { TICKS_VERSION, ticksOf } from '../hooks/model.ts'

const USAGE = `flowkit-board tick <key>... | untick <key>...

Sets, or takes off, the tick of each FOR ME step named: a step's \`key\` in \`flowkit-board
snapshot\`. With \`-\` as the only key they are read from stdin, as a JSON list. A tick keeps the
time it was set, in epoch milliseconds; an untick drops it. Prints the ticks' file as it is after:
{"version": ${TICKS_VERSION}, "ticks": {"<key>": true}, "at": {"<key>": <ms>}}.`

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
if ((verb !== 'tick' && verb !== 'untick') || !Array.isArray(keys) || keys.length === 0 || !keys.every(isKey)) {
  console.error(USAGE)
  process.exit(2)
}

const dir = `${process.env.CLAUDE_CONFIG_DIR || `${homedir()}/.claude`}/flowkit`
const file = `${dir}/board-ticks.json`
const lock = `${file}.lock`
const pause = ms => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms)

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
    let text
    try {
      text = readFileSync(file, 'utf8')
    } catch (e) {
      if (e?.code !== 'ENOENT') throw e
    }
    const ticks = ticksOf(text)
    if (ticks === undefined) throw new Error(`${file} is no ticks file of version ${TICKS_VERSION}: it is left as it is`)
    const next = { ...ticks }
    for (const key of keys) {
      if (verb === 'tick') next[key] = true
      else delete next[key]
    }
    // When each tick still set was set: now for one set here, as before for the rest, none for a
    // tick of board 0.4.0 or older. A time of a key no longer ticked goes, and so does one that
    // is no time: those releases copied the map along and kept the time of a key they unticked.
    const before = text === undefined ? {} : JSON.parse(text)
    const was = before.at !== null && typeof before.at === 'object' && !Array.isArray(before.at) ? before.at : {}
    const now = Date.now()
    const at = {}
    for (const key of Object.keys(next)) {
      if (ticks[key] !== true) at[key] = now
      else if (Number.isFinite(was[key])) at[key] = was[key]
    }
    const isTimed = Object.hasOwn(before, 'at') || Object.keys(at).length > 0
    // What a later release keeps beside the ticks stays.
    const out = JSON.stringify({ ...before, version: TICKS_VERSION, ticks: next, ...(isTimed ? { at } : {}) })
    if (Object.keys(next).length !== Object.keys(ticks).length || (isTimed && JSON.stringify(at) !== JSON.stringify(before.at))) {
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
