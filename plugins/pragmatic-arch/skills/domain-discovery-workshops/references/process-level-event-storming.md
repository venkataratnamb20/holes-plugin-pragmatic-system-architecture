# Process Level Event Storming (in-depth)

Second Event Storming level. Run it as soon as the Big Picture pass of a critical process
is done. Same room or board set-up; invite the experts who know the process inside out
(headcount may shrink; newcomers are fine). Gaps found at the high level, such as a missed
area, are fixed here.

## Legend (added to the Big Picture notes)

| Note | Usual colour | Meaning |
|---|---|---|
| Actor | small yellow, placed on its command | person or role that issues a command or receives information |
| Command | blue | state-changing action phrased as a verb ("Schedule appointment") |
| Read model | green | the data someone needs before acting; a draft translation of an event |
| Policy | purple | business or legal rule deciding what may or must happen next; often triggers a command |
| Event | orange | past-tense business fact (unchanged from Big Picture) |
| External system | pink | placed at the end of the chain it receives |
| Hot spot / comment | red / yellow | as before |

## Grammar of one step

Read model → Actor + Command → Event → Policy → (next) Read model → next command.

Example from the book's case, subprocess 1 (scheduling):
1. Read model *doctor, patient and date availability* → Front desk + *Request appointment*
   → **Appointment requested**.
2. Front desk + *Confirm with doctor and patient* → **Appointment confirmed**.
3. Policy *no valid insurance, no appointment* → Front desk + *Book examination room* →
   **Appointment scheduled**.

## Procedure

1. Start from the Big Picture board: events in lanes, hot spots, external systems.
2. Introduce the four new note types with one worked example.
3. Per subprocess, add the actor and command before each event, the read models needed or
   produced, policies after events, and the external systems involved.
4. **Clean up:**
   - A command that merely echoes its event ("Prepare treatment plan" → "Treatment plan
     prepared") hides the real activity. Name what people actually do ("Analyse exam
     results and existing medical records").
   - Drop Big Picture events that only restate a command (the case dropped "Treatment
     results reviewed").
   - When one subprocess looks like another (follow-up vs initial scheduling), ask in the
     room; if confirmed, reuse one process.
5. **Number subprocesses** 1..n; suffix parallel branches (6A, 6B).
6. Resolve hot spots where possible, keep the rest, add new ones.
7. Commit the board (text plus photo or export) to the repo.

## Questions per subprocess

- Who triggers it and what exactly do they do?
- Which event results?
- What data do they need, and where does it come from?
- Which business or legal rule applies, and what happens when it is violated?
- Does the command just echo its event? Is an old event now redundant?
- Is this subprocess identical to another one?
- What runs in parallel after this event; when and how often (for example an end-of-day
  batch)?
- Which earlier hot spots are answered now; what is new?

## Book case outline (patient treatment)

1. Patient contacts the front desk → appointment requested → confirmed → scheduled; policy:
   no insurance, no appointment.
2. Doctor analyses exam results and records → plan prepared → patient agrees → doctor picks
   from available drugs; policy: no contraindications → prescription provided → treatment
   started.
3. Follow-up scheduling; policy: requires an earlier appointment; possible reuse of (1).
4. Front desk sends prescription copies to the national registry once a day.
5. Doctor analyses results → treatment completed with a summary (the hot spot about the
   meaning of "completed" is resolved; the redundant review event is dropped).
6A. Records updated, approved by the doctor, sent automatically to the national system.
6B. Costs summarised → invoice prepared → reviewed → sent.

## Bounded Context Event Storming (optional extra level)

Radek Maziarka's level sits between Process (too abstract for boundaries) and Design (too
technical). Use it when the canvas alone cannot settle where one context ends; see the
`bounded-contexts` skill.

## Transcription

Write the board in `docs/architecture/domain/<process>.board.md` with `Level: process`
(format in `board-format.md`): keep the `## Lane:` headings from the Big Picture and add a
`### <n> <name>` heading per numbered subprocess (`### 6A …` for parallel branches); inside,
write `RM:`, `A:`, `C:`, `E:`, `P:` lines in reading order. Lint it with
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/<process>.board.md`;
the lint checks that every command has an actor and is followed by an event, that policies
follow events, and flags command/event echoes.
