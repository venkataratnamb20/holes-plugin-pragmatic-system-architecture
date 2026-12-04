# Text formats for boards and stories (`pa board lint`)

Boards and stories live as Markdown in `docs/architecture/domain/`. The suffix picks the
linter: `*.board.md` → Event Storming board (`ES-` rules), `*.story.md` → domain story
(`DS-` rules). Lint one file at a time:

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/patient-treatment.board.md
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/patient-treatment.story.md --format json
```

Findings come most severe first. By default the command only reports (exit 0); add
`--fail-on medium` (or `low`, `high`) to exit 1 when a finding reaches that severity, e.g.
in CI. Exit 2 = unreadable file or usage error. MEDIUM findings (wrong tense, technical
events, commands without events, numbering gaps, incomplete sentences, coverage gaps)
should be fixed before the hand-off; LOW and INFO ones are questions for the next
session. `--kind board|story` overrides detection by suffix.

## Kickoff process list (discovery coverage)

Coverage compares the kickoff processes with the board's lane names or the story's group
names. The list comes from the file's own `## Processes` section; otherwise from
`case-profile.md`, `context-map.json` or `context-map.md` in the same folder (or one folder
up), first match wins; `--processes FILE` names a source explicitly. Mark critical ones:

```markdown
## Processes
- Patient treatment (critical)
- Drug prescription
```

A board scoped to part of the domain should carry its own `## Processes` section listing
only the processes in scope, so the rest are not reported as gaps.

## 1. Event Storming board (`*.board.md`)

One sticky note per line: `<PREFIX>: <text>`, optionally after a list bullet; prefixes are
case-insensitive. Any other line is free text (titles, dates, participants are fine).

| Prefix | Note | Level |
|---|---|---|
| `E:` | event (past-tense business fact) | all |
| `HS:` | hot spot; `HS: [x] …` marks it resolved | all |
| `X:` | external system, right after the note it interacts with | all |
| `N:` or `CM:` | comment, right after the note it clarifies | all |
| `A:` | actor, right before its command | process, design |
| `C:` | command | process, design |
| `RM:` | read model | process |
| `P:` | policy, right after the event that triggers it | process |
| `R:` | business rule / invariant | design |
| `AG:` | aggregate, between the rules and the event | design |

- Pivotal event: `[p]`, `(p)` or `[pivotal]` after the text.
- Removed note: strike it through, `~~E: Review button clicked~~` (kept visible, ignored).
- Optional header lines: `Level: big-picture | process | design` (otherwise inferred from
  the notes) and `State: as-is | to-be`.
- Swim lane: `## Lane: <name>` (or `## Swim lane: <name>`). A subprocess inside a lane:
  `### 1 Request appointment`; parallel branches `### 6A …`, `### 6B …`.
- Order is time: left to right within a lane, top to bottom within a column. Every heading
  starts a new segment; the command grammar is checked inside a segment.

### Big Picture example

```markdown
# Board: Patient treatment
Level: big-picture
State: as-is
Session: 2026-03-02 · head nurse, doctor, COO, legacy developer

## Processes
- Appointment scheduling
- Patient treatment (critical)
- Drug prescription

## Lane: Appointment Scheduling
E: Appointment requested
E: Appointment confirmed
E: Appointment scheduled [p]

## Lane: Patient Treatment
E: Treatment plan prepared
E: Treatment plan agreed [p]
E: Treatment completed [p]
HS: When is treatment considered complete?

## Lane: Drug Prescription
E: Prescription provided [p]
E: Prescription copy sent [p]
X: National prescription registry
~~E: Review button clicked~~
```

### Process level example

```markdown
# Board: Appointment scheduling (process level)
Level: process
State: as-is

## Processes
- Appointment scheduling

## Lane: Appointment Scheduling
### 1 Request and book an appointment
RM: Doctor, patient and date availability
A: Front desk
C: Request appointment for the patient
E: Appointment requested
A: Front desk
C: Get doctor and patient approval
E: Appointment confirmed
P: No valid insurance, no appointment
A: Front desk
C: Book examination room
E: Appointment scheduled [p]
```

### Design level example

See the `domain-model-design` skill (`references/design-level-event-storming.md`):
columns of `A:`, `C:`, `R:`…, `AG:`, `E:`; every command reaches its event through exactly
one aggregate.

### Board checks (`ES-` rules)

| Rule | Severity | Meaning |
|---|---|---|
| `ES-NOT-PAST-TENSE` | medium | event not a past-tense fact (often a command in disguise) |
| `ES-TECHNICAL-EVENT` | medium | UI or integration detail (click, button, API request, export, row …) |
| `ES-COMMAND-NO-EVENT` | medium | a command not followed by its event |
| `ES-COVERAGE-GAP` | medium | a kickoff process without a matching lane |
| `ES-NEAR-DUPLICATE` | low | two events look alike — ask the authors, never auto-delete |
| `ES-NO-LANES`, `ES-EVENT-OUTSIDE-LANE`, `ES-UNNAMED-LANE` | low | stopped at the snake / ungrouped or unnamed lanes |
| `ES-COMMAND-NO-ACTOR`, `ES-POLICY-NOT-AFTER-EVENT`, `ES-COMMAND-ECHO` | low | process-level grammar; echo = command repeats its event's words |
| `ES-NO-AGGREGATE` / `ES-MULTI-AGGREGATE` | low / info | design level: no aggregate, or several, between a command and its event |
| `ES-EMPTY` | low | no notes found |
| `ES-UNATTACHED-NOTE`, `ES-OPEN-HOT-SPOTS`, `ES-PIVOTAL-CANDIDATE`, `ES-LEVEL-MISMATCH`, `ES-COVERAGE-UNKNOWN` | info | prompts: attach notes, carry hot spots to the backlog, mark irreversible events, keep levels on separate boards, add a process list |

## 2. Domain story (`*.story.md`)

```markdown
# Story: Patient treatment
Granularity: coarse
State: as-is
Storyteller: head nurse · modeller: architect · 2026-02-27

## Actors
- Patient
- Front desk (group)
- Doctor

## Processes
- Appointment scheduling
- Patient treatment (critical)
- Invoicing

## Group: Appointment Scheduling
1. Patient makes a call to the Front desk
2. Front desk schedules an appointment for the Patient

## Group: Patient Treatment
3. Doctor examines the Patient
4. Patient starts a treatment
> If the treatment does not work, the doctor adjusts the drugs (separate story)
5. Doctor reviews the treatment results

## Group: Invoicing
6. Front desk prepares the invoice
7. Front desk sends the invoice to the Patient
```

- Header lines (optional): `Granularity: coarse | between | fine` (coarse is the default)
  and `State: as-is | to-be`.
- `## Actors`: declared roles (never personal names); `(group)` or `(system)` notes are
  allowed.
- `## Group: <name>` (or `## Area: <name>`) outlines a cohesive group; the sentences below
  it belong to it.
- Sentence: `n. Actor verb work-object [preposition receiving-actor]`. Explicit forms work
  too: `n. Actor | verb | work object | to | Actor` or `n. [Actor] verb object to [Actor]`.
- Annotation: `Annotation 4: …` (or `Note 4: …`), or a `> …` line that annotates the
  sentence above it.

### Story checks (`DS-` rules)

| Rule | Severity | Meaning |
|---|---|---|
| `DS-NUMBERING` | medium | numbering not 1, 2, 3 … without gaps |
| `DS-INCOMPLETE` | medium | sentence lacks actor, verb or work object |
| `DS-COVERAGE-GAP` | medium | a kickoff process without a matching group |
| `DS-PERSONAL-NAME`, `DS-UNDECLARED-ACTOR` | low | actor is a first name, or not in `## Actors` |
| `DS-CONDITIONAL` | low | overview sentence describes a conditional/negative path — annotate instead |
| `DS-UNGROUPED`, `DS-DANGLING-ANNOTATION`, `DS-EMPTY` | low | sentence outside groups; annotation to a missing sentence; nothing found |
| `DS-NO-GROUPS`, `DS-COVERAGE-UNKNOWN` | info | outline groups; add a process list |
