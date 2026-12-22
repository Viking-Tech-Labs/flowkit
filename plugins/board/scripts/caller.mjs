// The Claude Code session that runs a `flowkit-board` command, and whether the user's word is with it, for a drop a session
// makes (README "A session's drop"). Nothing is written.
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'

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

// Whether the user wrote to the session, or answered its question, in the last five minutes (`typed` in handoff's mark of
// it), or `handover` is the id of a line they handed it: one that another session handed on (`by`) is not their word.
export const hasWord = (root, session, handover) => {
  const typed = json(`${root}/flowkit/context/${session}.json`)?.typed
  if (Number.isFinite(typed) && Date.now() - typed * 1000 < PRESENT_MS) return true
  if (handover == null) return false
  const lines = soft(() => readFileSync(`${root}/flowkit/handovers.jsonl`, 'utf8')) ?? ''
  return lines.split('\n').some(line => {
    const handed = soft(() => JSON.parse(line))
    return handed?.id === handover && handed.session === session && !handed.by
  })
}
