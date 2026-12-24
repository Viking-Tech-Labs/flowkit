// The ticks as a reader shows them, of the text of flowkit/board-ticks.json and the stories read: what is ticked, when, and
// which of those ticks are drops, by whom and why, or sends. Nothing is written. `ticks` is undefined for a file this version does not read.
import { carryOf, dropNotesOf, dropsOf, isCarryDue, placedOf, putBackOf, reportTicksOf, sentOf, stillSet, tickTimesOf, ticksOf, untickedOf } from '../hooks/model.ts'

export const tickedOf = (stories, text) => {
  const marks = ticksOf(text)
  // A file not carried yet is shown as the carry will leave it (`flowkit-board carry`, which the Pane runs).
  const carried = marks !== undefined && stories !== undefined && isCarryDue(text) ? Object.fromEntries(carryOf(stories, marks).map(key => [key, true])) : {}
  // a final report's step copied whole from a section whose listing you ticked is ticked too, and a report's key whose
  // own tick a later listing of its words outdated is not, its time, drop and send with it (reportTicksOf)
  const reported =
    marks === undefined || stories === undefined
      ? undefined
      : reportTicksOf(stories, { ...marks, ...carried }, tickTimesOf(text), dropsOf(text), sentOf(text), untickedOf(text))
  const own = map => Object.fromEntries(Object.entries(map).filter(([key]) => reported?.stale.includes(key) !== true))
  const notes = dropNotesOf(text)
  const copied = Object.entries(reported?.from ?? {}).filter(([, from]) => notes[from] !== undefined).map(([key, from]) => [key, notes[from]])
  return {
    ticks: marks === undefined ? undefined : { ...own(marks), ...carried, ...reported?.ticks },
    tickedAt: { ...own(tickTimesOf(text)), ...reported?.at },
    drops: { ...own(dropsOf(text)), ...reported?.drops },
    dropNotes: { ...own(notes), ...Object.fromEntries(copied) },
    sent: { ...own(sentOf(text)), ...reported?.sent },
    // what `flowkit-board after` set for a to-do, until its tick
    placed: stillSet(placedOf(text), p => p.at, tickTimesOf(text)),
    // and which the user put back or kept, by their ids
    putBack: stillSet(putBackOf(text), ms => ms, tickTimesOf(text)),
  }
}
