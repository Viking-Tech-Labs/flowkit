# ladder

A fixed model ladder for [`handoff`](../handoff/README.md) closes: for each kind of session
(planning, investigation, implementation, review, docs, config) a model and an effort, which the
close writes into the next session's prompt. Nothing moves on its own; you change a row when you
want to.

Install with `claude plugin install ladder@flowkit`, then `/reload-plugins` or a new session, then
`/ladder:setup`.

## Setup by plan

`/ladder:setup` reads your plan (`claude auth status`) and proposes its defaults; it shows the
file as a diff and writes it only on your yes.

| Kind | Max, Team, Enterprise | Pro, API key, unknown |
|---|---|---|
| planning | opus / xhigh | opus / high |
| investigation | opus / high | sonnet / xhigh |
| implementation | opus / medium | sonnet / high |
| review | opus / high | sonnet / xhigh |
| docs | sonnet / high | sonnet / high |
| config | sonnet / high | sonnet / high |
| coordinator | (planning's row) | sonnet / high |

The `coordinator` row, new in 0.5.0, is read by `flowkit-launch coord` and `flowkit-start coord` of
`handoff` 0.60.0 on; without it a coordinator runs on planning's row.

No row starts at effort `max`, and `max` is off.

## Where the table lives

In `~/.config/flowkit/ladder.md` (`$XDG_CONFIG_HOME/flowkit/ladder.md` when that is set), the
file `handoff` reads at its ladder step ("Your own ladder" in its README). It is outside the
plugin, so an uninstall or an update never removes it. Its first line is
`<!-- flowkit-ladder -->`: setup and edit change only a file with that line, so a ladder of your
own in that place stays as it is (move it away first to use this one). Its `## Close step` does
nothing.

## Edit

`/ladder:edit` changes a row (`implementation=opus/high`) or turns `max` on, off or on except
Opus (`max=except-opus`), as a diff you approve. A row at `max` needs `max` on (either kind). The helper does the same by hand:

```
python3 <plugin dir>/scripts/ladder.py show
python3 <plugin dir>/scripts/ladder.py diff implementation=opus/high
python3 <plugin dir>/scripts/ladder.py write implementation=opus/high
```

## The effort gate

Silent until you turn `max` on. From then, a Bash command that launches a Claude session at
effort max (`claude --effort max`, `flowkit-spawn --effort max`, `CLAUDE_CODE_EFFORT_LEVEL=max`, `flowkit-start … --confirm <model>/max`,
and, new with handoff 0.58.0, `flowkit-session restart … --effort max`)
asks for your yes first, even in auto mode; while the `/handoff:away` flag is set it runs at
`xhigh` instead. Set means from the moment the flag is written: handoff 0.10.0 stamps it five
minutes ahead for the coordinators' last call, and `/handoff:close overnight spawn` launches
within those minutes, so they count here (new in 0.1.2; 0.1.1 asked until the stamp had passed).

New in 0.2.0: the gate reads a ladder of your own too. One line of the file, alone on its line,
arms or disarms it: `max: on` or `max: off` (or, from 0.3.0, `max: on except opus`; a `max:` line
with any other value reads as `on`).

| `ladder.md` | `max: on` | `max: off` | no such line |
|---|---|---|---|
| this plugin's table | asks | silent | silent |
| a ladder of your own | asks | silent | asks |
| no file | | | silent |

A ladder of your own that never heard of the line is armed: a file written before the line existed
must not switch the gate off, and a ladder you wrote yourself is the one that may pick `max`.
Until 0.1.2 the gate never fired for such a file, so if you have one and this plugin installed, a
launch at effort max now asks (and runs at `xhigh` while you are away); `max: off` in the file
brings the old behaviour back. `ladder.py show` prints which it is.

New in 0.3.0: `max: on except opus` (`ladder.py write max=except-opus`) arms the gate for every
model but Opus. The command is read as shell words, launch by launch, and passes as it is, away
or not, when every launch in it at `max` names an Opus model (`opus`, `opus[1m]`,
`claude-opus-5-5`; not `opusplan`) and no other: `--model` of `claude` or `flowkit-spawn`, the
model of `flowkit-start … --confirm <model>/max`, or `ANTHROPIC_MODEL=` in front of a direct
`claude`. A model named only in quoted text or in another command counts for nothing. Otherwise the
whole command asks, and runs with every `max` at `xhigh` while you are away (an Opus launch beside
a Fable one included). In a ladder of your own the line reads the same. An older release of the
plugin does not know the value: it reads your own ladder as armed for every model, and the
plugin's table as off.

## Tests

`python3 -m unittest discover plugins/ladder/tests` from the repo root.
