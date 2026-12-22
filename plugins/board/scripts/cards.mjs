// The cards on which a task's sessions asked the user something and got an answer, for `flowkit-board thread`: which
// ones, and where each was answered, from the answer channel's log (docs/ask.md, `answers.jsonl`), which holds no words;
// the questions, the answers and when they came from the session's transcript. The log says what the hook did, the
// transcript what the session got: a card without answers there (dismissed, its transcript gone) is none, and one
// answered in the terminal after the hook's wait ended stands at its answer. Nothing is written.
import { existsSync, readFileSync, readdirSync } from 'node:fs'

const soft = work => {
  try {
    return work()
  } catch {
    return undefined
  }
}
const json = text => soft(() => JSON.parse(text))
const isObject = v => v !== null && typeof v === 'object' && !Array.isArray(v)

// The line of a transcript (its bytes) that `at` stands in, and where it ends.
const lineAt = (data, at) => {
  const end = data.indexOf(10, at)
  return { line: data.toString('utf8', data.lastIndexOf(10, at) + 1, end < 0 ? data.length : end), end: end < 0 ? data.length : end }
}
// What a call got, from its result's row at or below `from`: only the rows that name the call are parsed, since a
// transcript can be a hundred megabytes. A result that holds no answer (the question went on unanswered) is none.
const resultOf = (data, id, from) => {
  for (let at = data.indexOf(id, from); at >= 0; ) {
    const { line, end } = lineAt(data, at)
    const row = line.includes('"toolUseResult"') ? json(line) : undefined
    const answers = row?.type === 'user' ? row.toolUseResult?.answers : undefined
    if (isObject(answers) && Object.keys(answers).length > 0 && row.message?.content?.some?.(b => b?.tool_use_id === id)) return { got: row.toolUseResult, end, at: Date.parse(row.timestamp) }
    at = data.indexOf(id, end)
  }
  return undefined
}
const nameIn = data => {
  const at = data.lastIndexOf('"agent-name"')
  return at < 0 ? null : (json(lineAt(data, at).line)?.agentName ?? null)
}

// `sessions`: the task's, their names by their ids, null for one whose transcript says it.
export const cardsIn = (root, sessions) => {
  const asked = new Map()
  for (const line of (soft(() => readFileSync(`${root}/flowkit/ask/answers.jsonl`, 'utf8')) ?? '').split('\n')) {
    const r = json(line)
    if (!sessions.has(r?.session_id) || typeof r.tool_use_id !== 'string' || r.tool_use_id === '' || !Number.isFinite(r.at)) continue
    asked.set(r.session_id, [...(asked.get(r.session_id) ?? []), r])
  }
  const folders = asked.size === 0 ? [] : (soft(() => readdirSync(`${root}/projects`)) ?? [])
  return [...asked].flatMap(([session, rows]) => {
    const folder = folders.find(f => existsSync(`${root}/projects/${f}/${session}.jsonl`))
    const data = soft(() => readFileSync(`${root}/projects/${folder}/${session}.jsonl`))
    if (data === undefined) return []
    const name = sessions.get(session) ?? nameIn(data)
    let from = 0
    return rows
      .sort((a, b) => a.at - b.at)
      .flatMap(({ at, how, tool_use_id: id }) => {
        const found = resultOf(data, id, from) ?? resultOf(data, id, 0) // the log and the transcript run in one order
        if (found === undefined) return []
        from = found.end
        const { questions, answers, annotations } = found.got
        const said = (Array.isArray(questions) ? questions : []).map(q => ({
          header: q?.header ?? null,
          question: q?.question ?? null,
          answer: answers[q?.question] ?? null,
          notes: annotations?.[q?.question]?.notes ?? null,
        }))
        return [{ kind: 'card', at: Number.isFinite(found.at) ? found.at : Math.round(at * 1000), id, name, session, via: how === 'app' ? 'app' : 'terminal', questions: said }]
      })
  })
}
