// flowkit-board tick, untick, carry, apply and after: the one writer of flowkit/board-ticks.json, the FOR ME
// ticks (README "The ticks' file"). A call takes the lock, reads the file, changes it, writes it whole
// and prints it as it is after. Beside the ticks it keeps when each was set, what the carry ticked, the
// drops, titles, parts and sends apply makes (README "The To Do Check"), what `after` set for a to-do and
// which steps the user put back, and appends the check's `> about` line of a task to its story's file.
import { appendFileSync, closeSync, mkdirSync, openSync, readdirSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'

import {
  TICKS_VERSION,
  aboutLine,
  aboutNote,
  aboutOf,
  carryOf,
  checkedPartsOf,
  dropsOf,
  headOf,
  idOf,
  idOfKey,
  isCarryDue,
  isKey,
  isStoryFile,
  parseStory,
  placeOf,
  placedOf,
  putBackOf,
  reportTicksOf,
  requestsOf,
  sectionOf,
  sentOf,
  startAt,
  startOf,
  stepPartsOf,
  stepsOf,
  stillSet,
  tickTimesOf,
  ticksOf,
  titlesOf,
  unaboutNote,
  untickedOf,
  waitsIn,
  watchesOf,
} from '../hooks/model.ts'
import { callerIn, coordinatorsIn, hasWord, isOwn, ownChain } from './caller.mjs'
import { tickedOf } from './ticked.mjs'
import { liveNames, waitingIn } from './waiting.mjs'

const USAGE = `flowkit-board tick <key>... | untick <key>... | carry | apply [--dry-run] - | after <step id> [<what>]...

Sets, or takes off, the tick of each FOR ME step named: a step's \`key\` in \`flowkit-board
snapshot\`. With \`-\` as the only key they are read from stdin, as a JSON list. A tick keeps the
time it was set, in epoch milliseconds; an untick drops it. A tick starts nothing: from inside a
Claude Code session one of a step that holds a saved session's start (\`Starts: <session>\`) is
refused while that session waits: \`flowkit-start done <key>\` starts it and ticks the step. Prints
the ticks' file as it is after:
{"version": ${TICKS_VERSION}, "ticks": {"<key>": true}, "at": {"<key>": <ms>}, "carry": {"at": <ms>, "keys": [...]}}.
carry, once per file: ticks what the newest final report's cut of the steps newly
shows on a story that showed no open step before it, and keeps those keys in \`carry\`. The Pane
runs it; a file a tick creates is born carried.
apply: the changes read from stdin as a JSON list, each {"key": "<key>", "do": "tick" | "drop" |
"title" | "untick" | "untitle" | "parts" | "unparts" | "sent" | "keep"}, a title's with "title": "<one line>",
parts' with "happened", "why" and "todo" (a line each), a drop's with "why": "<one line>", "by": "<who>" and
"with": "<the id of the step that takes its place>", and any with "at": <the step's at as the check saw it>; or {"do": "about", "story": "<slug>", "text": "<one line>"}, which appends
\`> about to-do-check · <time> · <text>\` to a story file whose task has no goal (with "replace": true
whatever goal it has), and {"do": "unabout", "story": "<slug>"}, which takes its goal off. A tick, a
drop or a sent that \`tick\` would refuse is refused alone, its why "starts"; a drop whose "with" step holds the
same start passes. From inside a Claude Code session a drop needs its "why", is that session's, and takes off its
own chain's steps alone (its why "chain"), and none that the user put back or kept ("kept"): either only within
five minutes of a line of the user's to it or with "handover": "<the id of one of theirs to it>". Prints
{"results": [{"key", "do", "result", "why"}], "file": ...}, an about's result with "story" for "key"; with
--dry-run the same, and nothing is written ("starts": the session the "with" step will hold, for one not written yet).
after: sets what an open step waits for, in place of its \`After:\` lines: each <what> a step by its id (\`#<id>\`,
\`<story>#<id>\`, or the id alone, since a shell takes a bare # for a comment), a request (\`!12\`, its URL), else
words, which nothing ends; with none it waits for nothing. Prints {"id", "story", "key", "text", "what": [...]}. From
inside a session words are for a step of its own chain, or on the user's word, as a drop is.`

// What apply can be asked to do; those in TO_STEP to a step the story files list now.
const CHANGES = new Set(['tick', 'drop', 'title', 'untick', 'untitle', 'parts', 'unparts', 'sent', 'keep'])
const TO_STEP = new Set(['tick', 'drop', 'title', 'parts', 'sent', 'keep'])
const PARTS = ['happened', 'why', 'todo']
const HANDOVER = /^[0-9a-f]{8}$/
const STEP_ID = /^[0-9a-f]{10}$/
const isLineOrNone = v => v === undefined || v === null || typeof v === 'string'
// The story an `about` names: its file's name without .md, as isStoryFile takes one.
const STORY = /^[A-Za-z0-9][A-Za-z0-9_-]*$/

// A writer holds the lock for milliseconds, so one this old was left by a writer that was killed.
// Two waiters that take such a lock away in the same instant can both go on: one's change is then
// lost, the file stays whole.
const STALE_MS = 10_000
const WAIT_MS = 5000

const [verb, ...given] = process.argv.slice(2)
const isDry = verb === 'apply' && given[0] === '--dry-run'
const named = isDry ? given.slice(1) : given
const isAfter = verb === 'after' && STEP_ID.test(named[0] ?? '') && named.every(w => aboutLine(w) !== '')
let keys = isAfter ? [] : named
if (!isAfter && named.length === 1 && named[0] === '-') {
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
  (c.do === 'about' || c.do === 'unabout'
    ? typeof c.story === 'string' &&
      STORY.test(c.story) &&
      (c.do === 'unabout' || (typeof c.text === 'string' && (c.replace === undefined || typeof c.replace === 'boolean')))
    : isKey(c.key) &&
      CHANGES.has(c.do) &&
      (c.do !== 'title' || typeof c.title === 'string') &&
      (c.do !== 'parts' || PARTS.every(p => isLineOrNone(c[p]))) &&
      (c.do !== 'drop' ||
        (isLineOrNone(c.why) &&
          isLineOrNone(c.by) &&
          isLineOrNone(c.starts) &&
          [[c.handover, HANDOVER], [c.with, STEP_ID]].every(([v, shape]) => v == null || (typeof v === 'string' && shape.test(v))))) &&
      (c.at === undefined || Number.isFinite(c.at)))
const changes = isApply ? keys : []
if (isApply ? !Array.isArray(changes) || changes.length === 0 || !changes.every(isChange) : !isCarry && !isAfter && ((verb !== 'tick' && verb !== 'untick') || !Array.isArray(keys) || keys.length === 0 || !keys.every(isKey))) {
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
// folder cannot be read: nothing is carried, nothing applied. A tick and an untick read them too, for the
// ticks a final report's steps have as the board reads them (reportTicksOf below); without them those
// count as the file has them.
let stories
let isDue = false
try {
  isDue = isCarry && isCarryDue(read())
} catch {
  // the file cannot be read: the write below says so
}
const isNeeded = isDue || isAfter || changes.some(c => TO_STEP.has(c.do))
if (isNeeded || !isCarry) {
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
    if (e?.code !== 'ENOENT' && isNeeded) {
      console.error(`flowkit-board: ${root}/stories cannot be read: nothing is ${isApply ? 'applied' : isAfter ? 'set' : 'carried'}`)
      process.exit(1)
    }
    stories = e?.code === 'ENOENT' ? [] : undefined
  }
}
// The steps an apply can change, by key: when their newest section was written, their text, whether
// that section is a watch's, and whether the text has parts of its own.
const steps = new Map()
for (const story of isApply ? (stories ?? []) : []) {
  for (const step of stepsOf(story))
    steps.set(step.key, { at: step.at, text: step.text, isWatch: sectionOf(story, step)?.watch !== undefined, isLabelled: stepPartsOf(step.text) !== null })
}
// The saved session a step holds while it waits for its start (handoff's flowkit/waiting), for a call from inside a
// session: its tick would leave that session with nothing to start it, so it is refused, and `flowkit-start done` starts
// the session and ticks the step. A tick from outside a session is the user's own, which starts nothing and passes;
// so do the Pane's and that of `flowkit-start done` itself, which call this with no CLAUDECODE.
const waiting = process.env.CLAUDECODE && (verb === 'tick' || isApply) ? waitingIn(root) : []
const live = waiting.length === 0 ? new Set() : liveNames(root)
const holds = key => {
  const story = waiting.length === 0 ? undefined : stories?.find(s => s.name === key.split('|')[0])
  const name = story === undefined ? null : startAt(story, key)
  return name !== null && !live.has(name) && waiting.some(w => w.name === name && w.story === story.name) ? name : null
}
// The step that takes a dropped one's place (its change's `with`) holds the same start: the session loses nothing. A dry run is
// told what that step will hold (`starts`), and goes by it.
const holdsToo = (c, isTicked) => {
  // an older listing of the same words is not the step the close is about to write
  if (isDry && c.with != null && c.starts !== undefined) return c.starts === holds(c.key)
  const story = stories.find(s => s.name === c.key.split('|')[0])
  const step = c.with == null || story === undefined ? undefined : stepsOf(story).find(s => idOf(story.name, s.text) === c.with)
  return step !== undefined && !isTicked(step.key) && startOf(story, step) === holds(c.key)
}
// The session that drops a step or sets what one waits for (undefined for the user's own call, which is refused none), whether
// the step is its own chain's, and whether the user's word is with it.
const dropper = process.env.CLAUDECODE && (isAfter || changes.some(c => c.do === 'drop')) ? (callerIn(root) ?? { id: null, name: null }) : undefined
const apart = dropper === undefined ? undefined : coordinatorsIn(root)
const isTheirs = (story, step, ticks) => isOwn(ownChain(story, dropper, apart), story, step, ticks)
const isWord = handover => dropper.id !== null && hasWord(root, dropper.id, handover)
// An untick the user made: not a session's, nor handoff's own, which opens again what it had ticked for a Done that came to nothing.
const isUsers = !process.env.CLAUDECODE && process.env.FLOWKIT_BOARD_BY !== 'flowkit'
// A part, or a drop's reason, as the file keeps it: one line of at most 200 characters, cut with `…`; null for none.
const partOf = value => (typeof value === 'string' ? aboutLine(value) : '') || null
// A title is one line with no control character in it, shorter than its step's text.
const isTitle = (title, text) => {
  const line = title.trim()
  return line !== '' && !/[\p{Cc}\p{Zl}\p{Zp}]/u.test(line) && line.length < text.length
}

// apply's `about`: the To Do Check's line of what a task is for, appended to its story's file while its task has no
// goal (aboutOf), or with `replace` whatever goal it has but the same; and `unabout`, the line that takes a goal off,
// while it has one. Under the ticks' file's lock, so that two applies never both write one.
const about = c => {
  const done = (result, why = null) => ({ story: c.story, do: c.do, result, why })
  const path = `${root}/stories/${c.story}.md`
  let body
  try {
    body = readFileSync(path, 'utf8')
  } catch (e) {
    return e?.code === 'ENOENT' ? done('gone') : done('refused', 'story')
  }
  const goal = aboutOf(body)
  const append = line => isDry || appendFileSync(path, `${body === '' || body.endsWith('\n') ? '' : '\n'}${line}\n`)
  if (c.do === 'unabout') {
    if (goal === undefined) return done('already')
    append(unaboutNote(Date.now()))
    return done('applied')
  }
  const text = aboutLine(c.text)
  if (text === '') return done('refused', 'text')
  if (goal !== undefined && (c.replace !== true || goal.text === text)) return done('already')
  append(aboutNote(text, Date.now()))
  return done('applied')
}

// after's step and what it waits for, as the ticks' file keeps it, against the ticks as they are shown; or an error that says why not.
const setting = text => {
  const shown = tickedOf(stories, text)
  const [id, ...whats] = named
  const [story, step] = stories.flatMap(s => stepsOf(s).filter(x => shown.ticks[x.key] !== true && idOf(s.name, x.text) === id).map(x => [s, x]))[0] ?? []
  if (step === undefined) throw new Error(`no open step has the id ${id}: nothing is set`)
  let watches = []
  try {
    watches = watchesOf(JSON.parse(readFileSync(`${root}/capacity/status.json`, 'utf8')))
  } catch {
    // no list of the open watches: a request is named by its task's links
  }
  const requests = requestsOf(stories, watches, new Map(), Date.now())
  const placed = placeOf(stories, story, step, whats, requests)
  if (typeof placed === 'string') throw new Error(`${placed}. Nothing is set`)
  const entry = { story: story.name, what: placed.what, at: Date.now(), by: dropper === undefined ? null : (dropper.name ?? 'a session') }
  if (waitsIn(stories, { ...shown, placed: new Map([...shown.placed, [id, entry]]) }, requests).isRound(story, step)) {
    throw new Error(`#${id} would wait for itself: what it is to wait for waits for it. Nothing is set`)
  }
  if (placed.hasWords && dropper !== undefined && !isTheirs(story, step, shown.ticks) && !isWord()) {
    throw new Error(`#${id} is another chain's step, and words never end: a session sets them there on the user's word alone. Name a step by its id or a request. Nothing is set`)
  }
  return { id, entry, said: { id, story: story.name, key: step.key, text: headOf(step.text), what: placed.what } }
}

const locked = work => {
  if (isDry) return work()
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
    const set = isAfter ? setting(text) : undefined
    const putBack = stillSet(putBackOf(text), ms => ms, tickTimesOf(text))
    // The carry, on a file still to be carried under the lock too (else another carry came first).
    const carried = isCarry && stories !== undefined && isCarryDue(text) ? carryOf(stories, ticks) : undefined
    const next = { ...ticks }
    for (const key of carried ?? []) next[key] = true
    // A final report's key ticked as the section it copies is (`reported.ticks`): an untick of it is noted, so
    // that the board no longer counts it. One whose own tick a later listing of its words outdated
    // (`reported.stale`) is open on the board: a tick of it is a tick anew, its time this call's (`renewed`).
    const reported = stories === undefined || isCarry ? undefined : reportTicksOf(stories, ticks, tickTimesOf(text), dropsOf(text), sentOf(text), untickedOf(text))
    const stale = new Set(reported?.stale)
    const renewed = new Set()
    const isTicked = key => next[key] === true && (!stale.has(key) || renewed.has(key))
    for (const key of isCarry || isApply ? [] : keys) {
      const name = verb === 'tick' && !isTicked(key) ? holds(key) : null
      if (name !== null) {
        throw new Error(
          `${JSON.stringify(key)} holds the start of ${name}, which waits for it, and a tick starts nothing: \`flowkit-start done <key>\` starts ${name} and ticks the step (for a start not wanted, \`flowkit-start discard ${name} --why <text>\` first). Nothing is ticked`,
        )
      }
      if (verb === 'tick' && stale.has(key)) renewed.add(key)
      if (verb === 'tick') next[key] = true
      else delete next[key]
    }
    // apply's changes, in their order, each with what became of it; a drop is a tick, marked. A key
    // unticked here and ticked after is ticked anew: its time is this call's, and a drop marks that tick.
    const titles = isApply ? { ...titlesOf(text) } : {}
    const parts = isApply ? { ...checkedPartsOf(text) } : {}
    const dropped = new Map()
    const unticked = new Set()
    const sending = new Set()
    const keeping = new Set()
    const results = changes.map(c => {
      if (c.do === 'about' || c.do === 'unabout') return about(c)
      const step = steps.get(c.key)
      const done = (result, why = null) => ({ key: c.key, do: c.do, result, why })
      if (TO_STEP.has(c.do) && step === undefined) return done('gone')
      if (TO_STEP.has(c.do) && c.at !== undefined && c.at !== step.at) return done('gone', 'again')
      if (c.do === 'drop' && step.isWatch) return done('refused', 'watch')
      if (c.do === 'title' && !isTitle(c.title, step.text)) return done('refused', 'title')
      if (c.do === 'parts' && step.isLabelled) return done('refused', 'labelled')
      if (c.do === 'parts' && PARTS.every(p => partOf(c[p]) === null)) return done('refused', 'parts')
      if (['tick', 'drop', 'sent'].includes(c.do) && !isTicked(c.key) && holds(c.key) !== null && !(c.do === 'drop' && holdsToo(c, isTicked))) return done('refused', 'starts')
      if (c.do === 'drop' && dropper !== undefined && !isTicked(c.key)) {
        const story = stories.find(s => s.name === c.key.split('|')[0])
        const isTheUsers = isWord(c.handover)
        if (!isTheUsers && !isTheirs(story, stepsOf(story).find(s => s.key === c.key), ticks)) return done('refused', 'chain')
        if (!isTheUsers && putBack.has(idOfKey(c.key))) return done('refused', 'kept')
        if (partOf(c.why) === null) return done('refused', 'why')
      }
      if (c.do === 'tick' || c.do === 'drop') {
        if (isTicked(c.key)) return done('already')
        if (stale.has(c.key)) renewed.add(c.key)
        next[c.key] = true
        const by = dropper === undefined ? partOf(c.by) : (dropper.name ?? 'a session')
        if (c.do === 'drop') dropped.set(c.key, { by, why: partOf(c.why), ...(c.handover == null ? {} : { handover: c.handover }), ...(c.with == null ? {} : { with: c.with }) })
      } else if (c.do === 'untick') {
        if (next[c.key] !== true && (reported?.ticks[c.key] !== true || unticked.has(c.key))) return done('already')
        delete next[c.key]
        dropped.delete(c.key)
        sending.delete(c.key) // a send of this call goes with the tick, as a drop does
        unticked.add(c.key)
      } else if (c.do === 'title') {
        if (titles[c.key]?.title === c.title.trim()) return done('already')
        titles[c.key] = { title: c.title.trim(), at: Date.now() }
      } else if (c.do === 'parts') {
        const kept = Object.fromEntries(PARTS.map(p => [p, partOf(c[p])]))
        if (parts[c.key] !== undefined && PARTS.every(p => parts[c.key][p] === kept[p])) return done('already')
        parts[c.key] = { ...kept, at: Date.now() }
      } else if (c.do === 'keep') {
        // kept open: noted as an untick is, so that the To Do Check's automatic run proposes no done or outdated again
        keeping.add(c.key)
      } else if (c.do === 'unparts') {
        if (parts[c.key] === undefined) return done('already')
        delete parts[c.key]
      } else if (c.do === 'sent') {
        // a tick that notes the send: one ticked before is noted now, one sent before is already
        if (sending.has(c.key) || (isTicked(c.key) && !unticked.has(c.key) && sentOf(text)[c.key] !== undefined)) return done('already')
        if (stale.has(c.key) && !isTicked(c.key)) renewed.add(c.key)
        next[c.key] = true
        sending.add(c.key)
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
      if ((ticks[key] !== true || unticked.has(key) || renewed.has(key)) && carried?.includes(key) !== true) at[key] = now
      else if (Number.isFinite(was[key])) at[key] = was[key]
    }
    const isTimed = Object.hasOwn(before, 'at') || Object.keys(at).length > 0
    // A drop is the time of the tick it marks: one whose key is not ticked at that time goes, the
    // drop a release before kept of a key it unticked and ticked again too.
    const kept = before.drops !== null && typeof before.drops === 'object' && !Array.isArray(before.drops) ? before.drops : {}
    const drops = {}
    for (const [key, ms] of Object.entries(kept)) if (next[key] === true && Number.isFinite(ms) && at[key] === ms) drops[key] = ms
    for (const key of dropped.keys()) drops[key] = at[key]
    const hasDrops = Object.hasOwn(before, 'drops') || Object.keys(drops).length > 0
    // Who dropped it and why, where either was said, with the time of its drop: it goes when the drop does.
    const dropNotes = {}
    for (const [key, note] of Object.entries(before.dropNotes ?? {})) if (drops[key] !== undefined && note?.at === drops[key] && !dropped.has(key)) dropNotes[key] = note
    for (const [key, note] of dropped) if (note.by !== null || note.why !== null || note.with !== undefined) dropNotes[key] = { at: at[key], ...note }
    const hasDropNotes = Object.hasOwn(before, 'dropNotes') || Object.keys(dropNotes).length > 0
    const hasTitles = isApply && (Object.hasOwn(before, 'titles') || Object.keys(titles).length > 0)
    const hasParts = isApply && (Object.hasOwn(before, 'parts') || Object.keys(parts).length > 0)
    // A send noted is kept while its key is ticked: an untick takes it with the tick.
    const sent = {}
    for (const [key, ms] of Object.entries(sentOf(text))) if (next[key] === true && !unticked.has(key) && !renewed.has(key)) sent[key] = ms
    for (const key of sending) sent[key] = now
    const hasSent = Object.hasOwn(before, 'sent') || Object.keys(sent).length > 0
    // When an untick took a tick off, for the To Do Check's automatic run (README "The ticks' file"); a tick leaves it.
    const untickedAt = { ...untickedOf(text) }
    const wasTicked = key => ticks[key] === true || reported?.ticks[key] === true
    for (const key of verb === 'untick' ? keys : [...unticked, ...keeping]) if (verb !== 'untick' || wasTicked(key)) untickedAt[key] = now
    const hasUnticked = Object.hasOwn(before, 'unticked') || Object.keys(untickedAt).length > 0
    // The steps the user put back or kept, and what `after` set, by the step's id: each goes for its to-do. One whose to-do was ticked
    // since is over, and goes at the next write, but where that write takes the tick off again (a press by mistake).
    const stood = Object.fromEntries(Object.entries(tickTimesOf(text)).filter(([key]) => next[key] === true && !unticked.has(key)))
    const backs = stillSet(putBackOf(text), ms => ms, stood)
    if (isUsers) for (const key of Object.keys(untickedAt)) if (untickedAt[key] === now && next[key] !== true) backs.set(idOfKey(key), now)
    const placed = stillSet(placedOf(text), p => p.at, stood)
    if (set !== undefined) placed.set(set.id, set.entry)
    const hasBacks = Object.hasOwn(before, 'putBack') || backs.size > 0
    const hasPlaced = Object.hasOwn(before, 'after') || placed.size > 0
    const isChanged =
      Object.keys(next).length !== Object.keys(ticks).length ||
      (isTimed && JSON.stringify(at) !== JSON.stringify(before.at)) ||
      (hasDrops && JSON.stringify(drops) !== JSON.stringify(before.drops)) ||
      (hasDropNotes && JSON.stringify(dropNotes) !== JSON.stringify(before.dropNotes)) ||
      (hasSent && JSON.stringify(sent) !== JSON.stringify(before.sent)) ||
      set !== undefined ||
      (verb === 'untick' && keys.some(key => ticks[key] !== true && reported?.ticks[key] === true)) ||
      results.some(r => r.result === 'applied' && r.do !== 'about' && r.do !== 'unabout')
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
      ...(hasDropNotes ? { dropNotes } : {}),
      ...(hasTitles ? { titles } : {}),
      ...(hasParts ? { parts } : {}),
      ...(hasSent ? { sent } : {}),
      ...(hasUnticked ? { unticked: untickedAt } : {}),
      ...(hasPlaced ? { after: Object.fromEntries(placed) } : {}),
      ...(hasBacks ? { putBack: Object.fromEntries(backs) } : {}),
      ...mark,
    })
    if (!isDry && (isChanged || carried !== undefined)) {
      const fresh = `${file}.${process.pid}.tmp`
      writeFileSync(fresh, `${out}\n`)
      renameSync(fresh, file)
    }
    return isApply ? JSON.stringify({ results, file: JSON.parse(out) }) : set !== undefined ? JSON.stringify(set.said) : out
  })
  console.log(after)
} catch (e) {
  console.error(`flowkit-board: ${e?.message ?? e}`)
  process.exit(1)
}
