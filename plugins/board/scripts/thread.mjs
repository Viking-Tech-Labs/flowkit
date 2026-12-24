// flowkit-board thread: one task's events in order, from its story file, its thread file, the ticks and the cards its
// sessions asked the user (README "`flowkit-board thread`"). Those files are read and nothing is written or started: no
// session is asked for, no other story is read, so that a page can ask as often as it likes; but for --brief where an open
// step waits for something, which may be another task's.
import { createHash } from 'node:crypto'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { homedir } from 'node:os'

import {
  ASKED,
  LAUNCHED,
  NEED,
  QUESTION,
  THREAD_FILE,
  THREAD_VERSION,
  aboutLine,
  creatorOf,
  digitsOf,
  forgeOf,
  gateOf,
  headOf,
  headingOf,
  idOf,
  isStoryFile,
  laterWith,
  parseStory,
  requestsOf,
  stampOf,
  stepsOf,
  strip,
  threadOf,
  tiesOf,
  waitsIn,
  whoOf,
} from '../hooks/model.ts'
import { callerIn, coordinatorsIn, isOwn, ownChain } from './caller.mjs'
import { cardsIn } from './cards.mjs'
import { tickedOf } from './ticked.mjs'

const USAGE = `flowkit-board thread <story> [--json] [--brief | --close <ref>]

What happened in one task, in order: the requests and launches its story file names, each session's close,
each watch's end, the lines told to a session, its FOR ME steps as they were written and ticked, every
question asked about it with its replies, and what its sessions asked you, with your answers. A line each;
with --json one object.
--close prints one close (or watch's section) whole, by the \`ref\` its event has.
--brief prints what a session needs before it answers about the task: its open steps, the last close and
the last five questions.`

const DID_MAX = 300
const BRIEF_QUESTIONS = 5
const args = process.argv.slice(3)
const flags = { json: false, brief: false, close: undefined }
let name
let isWrong = false
while (args.length > 0) {
  const word = args.shift()
  if (word === '--json' || word === '--brief') flags[word.slice(2)] = true
  else if (word === '--close' && args.length > 0) flags.close = args.shift()
  else if (name === undefined && /^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(word)) name = word
  else isWrong = true
}
if (isWrong || name === undefined || (flags.brief && flags.close !== undefined)) {
  console.error(USAGE)
  process.exit(2)
}
const fail = why => {
  console.error(`flowkit-board: ${why}`)
  process.exit(1)
}

const root = process.env.CLAUDE_CONFIG_DIR || `${homedir()}/.claude`
const text = path => {
  try {
    return readFileSync(path, 'utf8')
  } catch {
    return undefined
  }
}
const body = text(`${root}/stories/${name}.md`)
if (body === undefined) fail(`no story file named ${name}`)
const filed = text(`${root}/stories/${name}${THREAD_FILE}`)
let kept
try {
  kept = JSON.parse(text(`${root}/flowkit/sessions.json`))
} catch {
  // no sessions file: the closes name the task's sessions
}
const story = parseStory(name, body, 0, true)
const ticked = tickedOf(story === undefined ? [] : [story], text(`${root}/flowkit/board-ticks.json`))

// ---- one close: its header, its four blocks and what it says beside them ----

// A line another tool wrote into the file (docs/extending.md, "The story file's lines"): no close's words.
const NOTE = /^> [a-z][a-z-]*(?: [a-z]+)? .*· \d{4}-\d{2}-\d{2} \d{2}:\d{2}(?: · |$)|^> launched \S+$/
const HEADER = /^(Session|Resume|Next|Prompt|Waits|Did|Watch): *(.*)$/
// A block's heading as closes write it: `DONE`, `**DONE:**`, `### DONE`, `DONE (app repo)`; what follows on its line is the block's.
const BLOCK = /^(?:#{1,6}\s+)?[*_`]*(DONE|FOR ME|OPEN|LEFT)[*_`]*(?=\s*$|\s*[:—–-]|\s+\()(?:\s+\([^)]*\))?\s*[:—–-]?[*_`]*\s*(.*)$/
const BLOCKS = { DONE: 'done', 'FOR ME': 'forMe', OPEN: 'open', LEFT: 'left' }
const written = lines => lines.join('\n').replace(/^(?:[ \t]*\n)+/, '').trimEnd() || null
const partsOf = lines => {
  const said = {}
  const blocks = { done: [], forMe: [], open: [], left: [], rest: [] }
  let at = 'rest'
  for (const line of lines) {
    const block = BLOCK.exec(line)
    const head = HEADER.exec(line)
    if (block !== null) {
      at = BLOCKS[block[1]]
      if (block[2] !== '') blocks[at].push(block[2])
    } else if (head !== null && (at === 'rest' || head[1] === 'Next')) said[head[1]] ??= strip(head[2])
    else blocks[at].push(line)
  }
  return { said, ...Object.fromEntries(Object.entries(blocks).map(([k, v]) => [k, written(v)])) }
}
// What a close did in one line: its `Did:` line, else the first item of its DONE that is not the state line a story's
// close opens with ("code left … · safe to close this session: yes") nor, where another follows, one that says what became
// of a repo's branch ("app: branch x, committed yes, pushed yes"); or of what it says where it has no DONE (a note).
const STATE = /\bsafe to close\b|^(?:story\b[^:]*:\s*)?code left\b/i
const REPO = /\b(?:committed|pushed)\b|^(?:branch|merge)\b/i
const ITEM = /^\s{0,3}(?:[-*•]|\d+[.)])\s+(.*)$/
const didOf = ({ said, done, rest }) => {
  const items = []
  let isOpen = false
  for (const line of (done ?? rest ?? '').split('\n')) {
    const item = ITEM.exec(line)?.[1]
    const isBlank = line.trim() === ''
    if (!isBlank && (item !== undefined || !isOpen)) items.push(item ?? line)
    else if (!isBlank) items[items.length - 1] += ` ${line}`
    isOpen = !isBlank
  }
  const told = items.map(i => i.replace(/\*\*/g, '')).filter(i => !STATE.test(i))
  const did = said.Did || (told.find(i => !REPO.test(i)) ?? told[0])
  return did === undefined ? null : aboutLine(did.replace(/\*\*/g, ''), DID_MAX) || null
}

// ---- the events, in the file's order ----

const timeOf = (y, mo, d, h, mi) => (y === undefined ? null : new Date(Number(y), Number(mo) - 1, Number(d), Number(h), Number(mi)).getTime())
const TOLD = /^> told (\S+) · (\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}) · (.*)$/
// the ids of the steps a session waits for (`> need`): a close that lists one again did not write it
const waited = new Set()
const thread = threadOf(filed)
const questions = new Map(thread.questions.map(q => [q.id, q]))
const events = []
const closes = new Map()
// each step's words by its id, and the steps a section that is no final report wrote before
const steps = new Map()
const refs = new Map()
let sections = 0
let cur
for (const line of body.split('\n')) {
  const head = headingOf(line)
  if (head !== null || line.startsWith('## ')) {
    cur = undefined
    if (head === null || / — findings$/.test(head[1])) continue
    const section = story.sections[sections++]
    const n = (refs.get(line) ?? 0) + 1
    refs.set(line, n)
    const ref = digitsOf(line) + (n === 1 ? '' : `-${n}`)
    const own = [...new Map(section.forMe.map(t => [idOf(name, t), t]))].filter(([id]) => (!section.isFinal || !steps.has(id)) && !waited.has(id))
    const next = section.nexts.map(({ kind, names, text: words }) => ({ kind, names, text: words }))
    const event =
      section.watch === undefined
        ? { kind: 'close', at: section.at, ref, name: section.name, session: null, resume: null, final: section.isFinal, early: section.isEarly === true, did: null, next, wrote: own.map(([id]) => id) }
        : { kind: 'watch', at: section.at, ref, name: section.name, what: section.watch.what, url: section.watch.url, next, wrote: own.map(([id]) => id) }
    cur = []
    closes.set(ref, { event, lines: cur })
    events.push(event)
    for (const [id, words] of own) {
      steps.set(id, headOf(words))
      events.push({ kind: 'step', at: section.at, what: 'written', id, text: headOf(words), ref })
    }
    continue
  }
  const waits = NEED.exec(line)
  if (waits !== null) {
    if (waits[8].trim() !== '') {
      const id = idOf(name, waits[8].trim())
      waited.add(id)
      steps.set(id, headOf(waits[8].trim()))
      events.push({ kind: 'need', at: timeOf(...waits.slice(2, 7)), id, text: headOf(waits[8].trim()), name: waits[1], session: waits[7], ref: null })
    }
    continue
  }
  const begun = LAUNCHED.exec(line)
  const asked = ASKED.exec(line)
  const told = TOLD.exec(line)
  const question = QUESTION.exec(line)
  if (begun !== null) events.push({ kind: 'launched', at: timeOf(...begun.slice(2)), name: begun[1], by: creatorOf(line) ?? null })
  else if (asked !== null) events.push({ kind: 'asked', at: timeOf(...asked.slice(2, 7)), launch: asked[1], ...whoOf(asked[7]) })
  else if (told !== null) events.push({ kind: 'told', at: timeOf(...told.slice(2, 7)), name: told[1], text: told[7] })
  // where its question stands (below), and no event: it has no time, so that it says nothing about where another one
  // stands; a line whose question was filed elsewhere since is none
  else if (question !== null) questions.has(question[1]) && events.push({ kind: 'place', at: null, id: question[1] })
  else if (!NOTE.test(line)) cur?.push(line)
}
for (const { event, lines } of closes.values()) {
  if (event.kind !== 'close') continue
  const parts = partsOf(lines)
  event.session = /^[0-9A-Za-z-]+/.exec(parts.said.Session ?? '')?.[0] ?? null
  event.resume = parts.said.Resume || null
  event.did = didOf(parts)
}

// A question, a tick and a card stand where they happened, not where they were written down: at most as low as a question's line in
// the file (the end, without one), a tick below the line that wrote its step, and between the two where the fewest
// lines contradict its time, those above it later and those below it earlier, the upper of two such places; a section
// counts once, not again for each step it wrote. The file's
// own lines keep the file's order, which is the true one: a heading's minute is typed by its session, and some are hours off.
const ticks = Object.entries(ticked.ticks === undefined ? {} : ticked.tickedAt).flatMap(([key, at]) => {
  const id = key.startsWith(`${name}|`) ? idOf(name, key.split('|').slice(2).join('|')) : undefined
  const { by = null, why = null, with: into = null } = ticked.dropNotes[key] ?? {}
  // one that another step took the place of (`with`) is dropped too: an app that knows no other word shows it ended
  const drop = ticked.drops[key] === true ? { by, why, with: into === null ? null : { id: into, text: steps.get(into) ?? null } } : undefined
  return steps.has(id) ? [{ kind: 'step', at, what: drop === undefined ? 'ticked' : 'dropped', id, text: steps.get(id), ref: null, ...drop }] : []
})
const once = [...new Map(ticks.map(t => [`${t.id} ${t.at}`, t])).values()]
// Its sessions: those flowkit's sessions file has under it, which may have no close yet, and those its closes name.
const sessions = new Map()
for (const [id, entry] of Object.entries(kept?.sessions ?? {})) if (entry?.story === name) sessions.set(id, null)
for (const { event } of closes.values()) if (event.session) sessions.set(event.session, event.final ? null : event.name)
const cards = cardsIn(root, sessions)
for (const event of [...thread.questions.map(q => ({ kind: 'question', ...q })), ...once, ...cards].sort((a, b) => a.at - b.at)) {
  const { kind, id, at } = event
  const place = kind === 'question' ? events.findLastIndex(e => e.kind === 'place' && e.id === id) : -1
  const floor = kind === 'question' ? 0 : events.findIndex(e => e.kind === 'step' && e.id === id) + 1
  let n = place < 0 ? events.length : place
  let [against, least] = [0, 0]
  for (let i = n; i > floor; i -= 1) {
    const { at: above, what } = events[i - 1]
    if (above === null || what === 'written') continue
    against += above > at ? -1 : 1
    if (against <= least) [n, least] = [i - 1, against]
  }
  events.splice(n, 0, event)
}
const shown = events
  .filter(e => e.kind !== 'place')
  .map(e => (e.kind === 'question' ? (({ kind, at, id, text: words, steps: ids, name: to, session, via, by, replies }) => ({ kind, at, id, text: words, steps: ids, name: to, session, via, by, replies }))(e) : e))

// ---- what is printed ----

const mine = map => Object.entries(map ?? {}).filter(([key]) => key.startsWith(`${name}|`))
const token = createHash('sha1')
  .update(JSON.stringify([body, filed ?? null, mine(ticked.ticks), mine(ticked.tickedAt), mine(ticked.drops), cards.map(c => c.id)]))
  .digest('hex')
  .slice(0, 16)
const top = { version: THREAD_VERSION, story: name, token }
const minute = at => (at === null ? '                ' : stampOf(at))
const under = (words, by = '    ') => words.split('\n').map(l => (l === '' ? l : `${by}${l}`)).join('\n')
const asker = q => `${q.by ?? 'you'} asked ${q.name ?? 'a session'}${q.steps.length === 0 ? '' : ` about ${q.steps.map(id => `#${id}`).join(', ')}`} (${q.id})`
const lineOf = e => {
  if (e.kind === 'launched') return `launched ${e.name}${e.by === null ? '' : ` · by ${e.by.name ?? (e.by.kind === 'you' ? 'you' : 'a session')}`}`
  if (e.kind === 'asked') return `asked for by ${e.name}${e.where === null ? '' : `, ${e.where}`} · ${e.launch}`
  if (e.kind === 'told') return `told ${e.name}: ${e.text}`
  if (e.kind === 'card') {
    const said = e.questions.flatMap(q => [under(q.question ?? ''), under(q.answer ?? 'no answer', '      '), ...(q.notes === null ? [] : [under(`(${q.notes})`, '      ')])])
    return [`${e.name ?? 'a session'} asked, you answered in the ${e.via}:`, ...said].join('\n')
  }
  if (e.kind === 'step') return `${e.what === 'written' ? 'to do' : e.what} #${e.id}: ${e.text}${e.by ? ` · by ${e.by}` : ''}${e.why ? ` · ${e.why}` : ''}${e.with ? ` · in its place #${e.with.id}: ${e.with.text ?? '(no longer listed)'}` : ''}`
  if (e.kind === 'watch') return `watch ${e.name}: ${e.what} [${e.ref}]`
  if (e.kind === 'need') return `${e.name} waits for you, to do #${e.id}: ${e.text}`
  if (e.kind === 'close') return `${e.final ? 'final report' : `closed ${e.name}`} [${e.ref}]${e.did === null ? '' : `: ${e.did}`}${e.next.map(n => ` · Next: ${n.text}`).join('')}`
  return [`${asker(e)}:`, under(e.text), ...e.replies.map(r => `  ${minute(r.at)} ${r.name ?? 'reply'}:\n${under(r.text)}`)].join('\n')
}
const print = (object, words) => console.log(flags.json ? JSON.stringify(object) : words)

if (flags.close !== undefined) {
  const found = closes.get(flags.close)
  if (found === undefined) fail(`no close ${flags.close} in ${name}`)
  const { said, ...blocks } = partsOf(found.lines)
  const session = /^[0-9A-Za-z-]+/.exec(said.Session ?? '')?.[0] ?? null
  let folders = []
  try {
    folders = session === null ? [] : readdirSync(`${root}/projects`)
  } catch {
    // no transcripts here: none is its
  }
  const close = {
    ...found.event,
    repo: /· Repo: (.*)$/.exec(said.Session ?? '')?.[1]?.trim() || null,
    ...blocks,
    hasTranscript: folders.some(f => existsSync(`${root}/projects/${f}/${session}.jsonl`)),
  }
  const block = (word, words) => (words === null ? [] : ['', word, words])
  print(
    { ...top, close },
    [`${minute(close.at)} ${lineOf(close)}`, ...(close.resume ? [`Resume: ${close.resume}`] : []), ...(close.rest === null ? [] : ['', close.rest]),
      ...block('DONE', close.done), ...block('FOR ME', close.forMe), ...block('OPEN', close.open), ...block('LEFT', close.left)].join('\n'),
  )
} else if (flags.brief) {
  const open = (story === undefined ? [] : stepsOf(story)).filter(s => ticked.ticks?.[s.key] !== true)
  // What a step waits for, read as the export reads it: against every story, the forge's answers and the open watches.
  let waits
  if (open.some(s => tiesOf(s.text).after.length > 0 || ticked.placed.has(idOf(name, s.text)))) {
    const read = path => JSON.parse(text(path) ?? 'null') ?? undefined
    const stories = readdirSync(`${root}/stories`).filter(isStoryFile).flatMap(n => parseStory(n.slice(0, -3), text(`${root}/stories/${n}`) ?? '', 0) ?? [])
    let [status, forge] = []
    try {
      ;[status, forge] = [read(`${root}/capacity/status.json`), read(`${root}/flowkit/requests.json`)]
    } catch {
      // a file caught half-written: what it says is not known, and a request then reads as open
    }
    const shown = tickedOf(stories, text(`${root}/flowkit/board-ticks.json`))
    waits = waitsIn(stories, shown, requestsOf(stories, gateOf(status).watches ?? [], forgeOf(forge), Date.now()))
  }
  // the calling session's own chain, whose to-dos it settles; none where no session calls
  const chain = process.env.CLAUDECODE && open.length > 0 ? ownChain(story, callerIn(root), coordinatorsIn(root)) : new Set()
  const waitsOf = s => waits?.of(story, s) ?? { after: [], isSaid: false }
  const brief = {
    ...top,
    about: story?.about?.text ?? null,
    steps: open.map(s => ({
      id: idOf(name, s.text),
      key: s.key,
      text: headOf(s.text),
      from: s.from,
      at: s.at,
      own: isOwn(chain, story, s, ticked.ticks),
      kept: ticked.putBack.has(idOf(name, s.text)),
      later: laterWith(headOf(s.text), waitsOf(s)),
      after: waitsOf(s).after,
    })),
    close: shown.findLast(e => e.kind === 'close') ?? null,
    questions: shown.filter(e => e.kind === 'question').slice(-BRIEF_QUESTIONS),
  }
  print(
    brief,
    [
      `${name}${brief.about === null ? '' : `: ${brief.about}`}`,
      '',
      `Open to-dos: ${brief.steps.length === 0 ? 'none' : brief.steps.length}`,
      ...brief.steps.map(s => {
        const on = s.after.filter(a => a.open).map(a => (a.step === null ? a.words : `${a.step.story === name ? '' : a.step.story}#${a.step.id} ${a.step.text ?? a.words}`))
        return `- #${s.id} ${s.text} (${s.from}, ${minute(s.at)})\n  key: ${s.key}${on.length === 0 ? '' : `\n  waits for: ${on.join('; ')}`}`
      }),
      '',
      `Last close: ${brief.close === null ? 'none' : `${minute(brief.close.at)} ${lineOf(brief.close)}`}`,
      '',
      `Questions about it: ${brief.questions.length === 0 ? 'none' : `the last ${brief.questions.length}`}`,
      ...brief.questions.map(q => `${minute(q.at)} ${lineOf(q)}${q.replies.length === 0 ? '\n  no reply yet' : ''}`),
    ].join('\n'),
  )
} else print({ ...top, events: shown }, shown.map(e => `${minute(e.at)} ${lineOf(e)}`).join('\n'))
