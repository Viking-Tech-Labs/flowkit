// The saved sessions that wait for the user's start: handoff's entries under flowkit/waiting whose saved prompt is
// still there, as its `flowkit-start waiting` lists them, each with whom its prompt says it is for. Whether a live session has the name
// is the caller's to see.
import { readdirSync, readFileSync, statSync } from 'node:fs'

import { forTestOf, waitingOf } from '../hooks/model.ts'

const soft = work => {
  try {
    return work()
  } catch {
    return undefined
  }
}

export const waitingIn = root => {
  const dir = `${root}/flowkit/waiting`
  return (soft(() => readdirSync(dir)) ?? [])
    .filter(n => n.endsWith('.json'))
    .map(n => waitingOf(n, soft(() => readFileSync(`${dir}/${n}`, 'utf8'))))
    .filter(w => w !== null && soft(() => statSync(w.prompt).isFile()) === true)
    .map(w => ({ ...w, ...forTestOf(soft(() => readFileSync(w.prompt, 'utf8')) ?? '') }))
}

// The names of the live sessions, by Claude Code's own record of each process, as handoff's handoff.py (sessions) reads them.
export const liveNames = root =>
  new Set(
    (soft(() => readdirSync(`${root}/sessions`)) ?? []).flatMap(n => {
      const pid = Number(/^(\d+)\.json$/.exec(n)?.[1])
      const info = Number.isInteger(pid) ? soft(() => JSON.parse(readFileSync(`${root}/sessions/${n}`, 'utf8'))) : undefined
      if (!info?.sessionId) return []
      try {
        process.kill(pid, 0)
      } catch (e) {
        if (e?.code === 'ESRCH') return []
      }
      return [info.name]
    }),
  )
