# Design Level Event Storming

The third Event Storming level, run mostly by developers (bring a domain expert for the
rules). It adds the **aggregate**: the note that groups the commands, rules and events
guarding one piece of state and enforcing its invariants inside one transaction — a
consistency guardian.

## Legend

| Note | Usual colour | Meaning |
|---|---|---|
| Actor | small yellow | who issues the command |
| Command | blue | the requested state change |
| Rule | lilac | invariant or business rule checked before the change |
| Aggregate | large yellow | the consistency boundary that owns the state and checks the rules |
| Event | orange | the past-tense fact that results |

Timeline runs left to right. Each column reads top to bottom: actor → command → rules →
aggregate → event.

## Procedure

1. **Start a new board.** For a greenfield design do not edit the Big Picture or Process
   Level boards; copy the relevant events over.
2. **Restate the current process with all its rules.** Take the Process Level board, the
   canvas "business decisions" and the regulations that triggered the redesign.
3. **Lay out columns**: one per command, in time order: actor, command, the rules that
   must hold, the resulting event (past tense).
4. **Group** the commands, rules and events that guard the **same state**. Place one
   aggregate note between the rules and the events of each group and name it after the
   state it protects (Prescription, Course).
5. **Separate stateless steps.** Steps that do not change state (browsing drugs, selecting
   options) are not aggregates. Consider moving them wholly to the frontend, keeping their
   transient state in browser local storage so it survives a closed tab; if such a step
   later becomes complex and stateful, it becomes its own aggregate.
6. **Test the boundaries.** For every use case ask: does it change exactly one aggregate?
   If not, the boundaries are wrong — move rules or split/merge aggregates.
7. **Repeat** whenever something needs designing. The author's teams did this sometimes
   several times a week; it is a design tool, not a one-off ceremony.

## Finding aggregates from invariants

Ask "what must stay consistent within one transaction?" Every rule that compares or
constrains several pieces of state at once points to the state an aggregate must own.

Book case (drug prescription under new regulation), invariants:
- at most 10 drugs on one prescription;
- no adverse interaction with the patient's current drugs;
- a unique number on registration, never deletable;
- only the preparing doctor may change it, and only before it is provided;
- it can be provided only with valid insurance;
- immutable after provision, but the issuing doctor may cancel it within one hour.

All of them guard one thing — the prescription — so the four services that used to mutate
it separately (prepare, modify, provide, cancel) collapse into one **Prescription**
aggregate with the methods Prepare, AddDrug, Provide and Cancel. Drug selection, which
changes nothing, moves to the frontend (or becomes a Drug Selection aggregate if it grows
complex).

Second book example (root plus inner entity): a **Course** aggregate with an `Enroll`
method that checks the course has not started, seats are free and the student is not yet
enrolled, then adds a CourseParticipant inner entity.

## Text board (for `pa board lint`)

```markdown
# Board: Drug prescription (design level)
Level: design
State: to-be

## Processes
- Drug prescription

## Lane: Drug Prescription
### Prescription
A: Doctor
C: Prepare prescription
R: Patient has a valid registration number
AG: Prescription
E: Prescription prepared
A: Doctor
C: Add drug
R: At most 10 drugs
R: No adverse interaction with current drugs
R: Only the preparing doctor, only before provision
AG: Prescription
E: Drug added to prescription
A: Doctor
C: Provide prescription
R: Patient has valid insurance
AG: Prescription
E: Prescription provided [p]
A: Doctor
C: Cancel prescription
R: Issuing doctor, within 1 hour of provision
AG: Prescription
E: Prescription cancelled [p]
N: Drug selection changes no state: it stays in the frontend (local storage)
```

Save it as `docs/architecture/domain/drug-prescription-design.board.md` and lint it with
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/drug-prescription-design.board.md`.
At design level the lint reports a command that reaches its event without an aggregate
(`ES-NO-AGGREGATE`) or through several (`ES-MULTI-AGGREGATE`), besides the usual tense and
grammar checks. Prefixes: `A:` actor, `C:` command, `R:` rule, `AG:` aggregate, `E:` event,
`N:` comment; the full format lives in the `domain-discovery-workshops` skill
(`references/board-format.md`). Expect `ES-COMMAND-ECHO` (low) here: at design level a
command usually names the aggregate method that raises the matching event (Prepare →
Prescription prepared). Echo is a process-level smell, so treat it as informational on a
design board.

## Pitfalls

- Drawing over higher-level boards: you lose the business view. Start a new board.
- Aggregates named after technical things (Manager, Data) instead of the state they guard.
- One giant aggregate holding the whole module: transactions collide and every change
  locks everything. Keep aggregates as small as the invariants allow.
- Rules without an owner: every lilac note must sit under exactly one aggregate.
- Events in the present tense or phrased as commands.
