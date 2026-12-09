// flowkit-board tick, untick, carry and apply: the one writer of flowkit/board-ticks.json, the FOR ME
// ticks (README "The ticks' file"). A call takes the lock, reads the file, changes it, writes it whole
// and prints it as it is after. Beside the ticks it keeps when each was set, what the carry ticked, and
// the drops and titles apply makes (README "The To Do Check"), and appends the check's `> about` line of a
// task to its story's file.
import { appendFileSync, closeSync, mkdirSync, openSync, readdirSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'

import { TICKS_VERSION, aboutLine, aboutNote, aboutOf, carryOf, isCarryDue, isKey, isStoryFile, parseStory, sectionOf, stepsOf, ticksOf, titlesOf } from '../hooks/model.ts'

const USAGE = `flowkit-board tick <key>... | untick <key>... | carry | apply -

Sets, or takes off, the tick of each FOR ME step named: a step's \`key\` in \`flowkit-board
snapshot\`. With \`-\` as the only key they are read from stdin, as a JSON list. A tick keeps the
time it was set, in epoch milliseconds; an untick drops it. Prints the ticks' file as it is after:
{"version": ${TICKS_VERSION}, "ticks": {"<key>": true}, "at": {"<key>": <ms>}, "carry": {"at": <ms>, "keys": [...]}}.
carry, once per file: ticks what the newest final report's cut of the steps newly
shows on a story that showed no open step before it, and keeps those keys in \`carry\`. The Pane
runs it; a file a tick creates is born carried.
apply: the changes read from stdin as a JSON list, each {"key": "<key>", "do": "tick" | "drop" |
"title" | "untick" | "untitle"}, a title's with "title": "<one line>", and any with "at": <the
step's at as the check saw it>; or {"do": "about", "story": "<slug>", "text": "<one line>"}, which
appends \`> about to-do-check · <time> · <text>\` to a story file with no \`> about\` line. Prints
{"results": [{"key", "do", "result", "why"}], "file": ...}, an about's result with "story" for "key".`

// What apply can be asked to do; the first three to a step the story files list now.
const CHANGES = new Set(['tick', 'drop', 'title', 'untick', 'untitle'])
const TO_STEP = new Set(['tick', 'drop', 'title'])
// The story an `about` names: its file's name without .md, as isStoryFile takes one.
const STORY = /^[A-Za-z0-9][A-Za-z0-9_-]*$/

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
const isCarry = verb === 'carry' && named.length === 0
const isApply = verb === 'apply' && named.length === 1 && named[0] === '-'
const isChange = c =>
  c !== null &&
  typeof c === 'object' &&
  (c.do === 'about'
    ? typeof c.story === 'string' && STORY.test(c.story) && typeof c.text === 'string'
    : isKey(c.key) &&
      CHANGES.has(c.do) &&
      (c.do !== 'title' || typeof c.title === 'string') &&
      (c.at === undefined || Number.isFinite(c.at)))
const changes = isApply ? keys : []
if (isApply ? !Array.isArray(changes) || changes.length === 0 || !changes.every(isChange) : !isCarry && ((verb !== 'tick' && verb !== 'untick') || !Array.isArray(keys) || keys.length === 0 || !keys.every(isKey))) {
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

// The story files a carry needs, and those an apply needs for a change to a step, as the snapshot reads
// them: read before the lock is taken, and only while the file is still to be carried. None where their
// folder cannot be read: nothing is carried, nothing applied.
let stories
let isDue = false
try {
  isDue = isCarry && isCarryDue(read())
} catch {
  // the file cannot be read: the write below says so
}
if (isDue || changes.some(c => TO_STEP.has(c.do))) {
  try {
    stories = readdirSync(`${root}/stories`)
      .filter(isStoryFile)
      .flatMap(n => {
        try {
          return [parseStory(n.slice(0, -3), readFileSync(`${root}/stories/${n}`, 'utf8'), 0)].filter(s => s !== undefined)
        } catch {
          return []
        }
      })
  } catch (e) {
    if (e?.code !== 'ENOENT') {
      console.error(`flowkit-board: ${root}/stories cannot be read: nothing is ${isApply ? 'applied' : 'carried'}`)
      process.exit(1)
    }
    stories = []
  }
}
// The steps an apply can change, by key: when their newest section was written, their text, and
// whether that section is a watch's.
const steps = new Map()
for (const story of isApply ? (stories ?? []) : []) {
  for (const step of stepsOf(story)) steps.set(step.key, { at: step.at, text: step.text, isWatch: sectionOf(story, step)?.watch !== undefined })
}
// A title is one line with no control character in it, shorter than its step's text.
const isTitle = (title, text) => {
  const line = title.trim()
  return line !== '' && !/[\p{Cc}\p{Zl}\p{Zp}]/u.test(line) && line.length < text.length
}

// apply's `about`: the To Do Check's line of what a task is for, appended to its story's file while that file has
// no `> about` line, a launch's or the check's; under the ticks' file's lock, so that two applies never both write one.
const about = c => {
  const done = (result, why = null) => ({ story: c.story, do: c.do, result, why })
  const path = `${root}/stories/${c.story}.md`
  let body
  try {
    body = readFileSync(path, 'utf8')
  } catch (e) {
    return e?.code === 'ENOENT' ? done('gone') : done('refused', 'story')
  }
  const text = aboutLine(c.text)
  if (text === '') return done('refused', 'text')
  if (aboutOf(body) !== undefined) return done('already')
  appendFileSync(path, `${body === '' || body.endsWith('\n') ? '' : '\n'}${aboutNote(text, Date.now())}\n`)
  return done('applied')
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
    const carried = isCarry && stories !== undefined && isCarryDue(text) ? carryOf(stories, ticks) : undefined
    const next = { ...ticks }
    for (const key of carried ?? []) next[key] = true
    for (const key of isCarry || isApply ? [] : keys) {
      if (verb === 'tick') next[key] = true
      else delete next[key]
    }
    // apply's changes, in their order, each with what became of it; a drop is a tick, marked. A key
    // unticked here and ticked after is ticked anew: its time is this call's, and a drop marks that tick.
    const titles = isApply ? { ...titlesOf(text) } : {}
    const dropped = new Set()
    const unticked = new Set()
    const results = changes.map(c => {
      if (c.do === 'about') return about(c)
      const step = steps.get(c.key)
      const done = (result, why = null) => ({ key: c.key, do: c.do, result, why })
      if (TO_STEP.has(c.do) && step === undefined) return done('gone')
      if (TO_STEP.has(c.do) && c.at !== undefined && c.at !== step.at) return done('gone', 'again')
      if (c.do === 'drop' && step.isWatch) return done('refused', 'watch')
      if (c.do === 'title' && !isTitle(c.title, step.text)) return done('refused', 'title')
      if (c.do === 'tick' || c.do === 'drop') {
        if (next[c.key] === true) return done('already')
        next[c.key] = true
        if (c.do === 'drop') dropped.add(c.key)
      } else if (c.do === 'untick') {
        if (next[c.key] !== true) return done('already')
        delete next[c.key]
        dropped.delete(c.key)
        unticked.add(c.key)
      } else if (c.do === 'title') {
        if (titles[c.key]?.title === c.title.trim()) return done('already')
        titles[c.key] = { title: c.title.trim(), at: Date.now() }
      } else {
        if (titles[c.key] === undefined) return done('already')
        delete titles[c.key]
      }
      return done('applied')
    })
    // When each tick still set was set: now for one set here, as before for the rest, none for a
    // tick of board 0.4.0 or older nor for a carried one. A time of a key no longer ticked goes,
    // and so does one that is no time: those releases copied the map along and kept the time of a
    // key they unticked.
    const before = text === undefined ? {} : JSON.parse(text)
    const was = before.at !== null && typeof before.at === 'object' && !Array.isArray(before.at) ? before.at : {}
    const now = Date.now()
    const at = {}
    for (const key of Object.keys(next)) {
      if ((ticks[key] !== true || unticked.has(key)) && carried?.includes(key) !== true) at[key] = now
      else if (Number.isFinite(was[key])) at[key] = was[key]
    }
    const isTimed = Object.hasOwn(before, 'at') || Object.keys(at).length > 0
    // A drop is the time of the tick it marks: one whose key is not ticked at that time goes, the
    // drop a release before kept of a key it unticked and ticked again too.
    const kept = before.drops !== null && typeof before.drops === 'object' && !Array.isArray(before.drops) ? before.drops : {}
    const drops = {}
    for (const [key, ms] of Object.entries(kept)) if (next[key] === true && Number.isFinite(ms) && at[key] === ms) drops[key] = ms
    for (const key of dropped) drops[key] = at[key]
    const hasDrops = Object.hasOwn(before, 'drops') || Object.keys(drops).length > 0
    const hasTitles = isApply && (Object.hasOwn(before, 'titles') || Object.keys(titles).length > 0)
    const isChanged =
      Object.keys(next).length !== Object.keys(ticks).length ||
      (isTimed && JSON.stringify(at) !== JSON.stringify(before.at)) ||
      (hasDrops && JSON.stringify(drops) !== JSON.stringify(before.drops)) ||
      results.some(r => r.result === 'applied' && r.do !== 'about')
    // What a later release keeps beside the ticks stays. A carry keeps the keys it ticked; a file
    // this call creates had no ticks to carry and is born carried.
    const mark =
      carried !== undefined ? { carry: { at: now, keys: carried } } : text === undefined && isChanged ? { carry: { at: now, keys: [] } } : {}
    const out = JSON.stringify({
      ...before,
      version: TICKS_VERSION,
      ticks: next,
      ...(isTimed ? { at } : {}),
      ...(hasDrops ? { drops } : {}),
      ...(hasTitles ? { titles } : {}),
      ...mark,
    })
    if (isChanged || carried !== undefined) {
      const fresh = `${file}.${process.pid}.tmp`
      writeFileSync(fresh, `${out}\n`)
      renameSync(fresh, file)
    }
    return isApply ? JSON.stringify({ results, file: JSON.parse(out) }) : out
  })
  console.log(after)
} catch (e) {
  console.error(`flowkit-board: ${e?.message ?? e}`)
  process.exit(1)
}
