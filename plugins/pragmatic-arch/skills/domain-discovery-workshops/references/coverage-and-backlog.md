# Discovery coverage, hot-spot backlog and process tracker

Three small registers keep discovery honest. Keep all three in
`docs/architecture/domain/case-profile.md` (or next to it) so later sessions start from them.

## 1. Coverage check (run after every high-level session)

Why: in the book's case the coarse domain story produced three groups, while the kickoff
had named five process areas — Drug Prescription and Medical Records Management were
missed completely. Coarse grain plus a storyteller who skips the obvious leaves gaps.

Procedure:
1. Take the process list from the kickoff (the case profile's *Processes* field, also the
   `processes` list in `context-map.json`).
2. List the lane names of every Event Storming board and the group names of every domain
   story for the same scope.
3. Match each kickoff process to a lane or group. Matching is by meaning, not spelling
   ("Medical records" ≈ "Medical Records Management").
4. For every unmatched process:
   - ask a targeted question ("Where do prescriptions happen in this story?");
   - add a hot spot linked to the process;
   - schedule it for an in-depth session (or a separate story).
5. For every lane or group with no kickoff process, ask whether it is a new area the
   kickoff missed (update the case profile) or a low-cohesion group to regroup.

Coverage table template:

| Kickoff process | Lane / group found | Source file | Status |
|---|---|---|---|
| Appointment scheduling | Appointment Scheduling | patient-treatment.board.md | covered |
| Drug prescription | — | — | gap → HS-7, in-depth 2026-03-09 |

`pa board lint` runs this check for you: it reads the file's own `## Processes` section
(or the `processes` in `context-map.json` beside it) and reports `ES-COVERAGE-GAP` /
`DS-COVERAGE-GAP` for every process without a matching lane or group, with probing
questions (see `board-format.md`). No technique guarantees full coverage:
keep hot spots, open questions and assumptions visible.

## 2. Hot-spot backlog

Every red note and every "we don't know" ends here with an owner. An empty backlog after a
real workshop is itself a smell; so is a hot spot that stays open across many sessions.

| Id | Question | Raised in | Related event / sentence | Owner | Target session | Status |
|---|---|---|---|---|---|---|
| HS-1 | When is treatment considered complete? | 2026-03-02 big picture | Treatment completed | head doctor | process level 03-09 | resolved: doctor's summary |
| HS-3 | Pricing per clinic or per doctor? | kickoff | — | COO | — | open |

Rules:
- One question per row; link it to the event, sentence or case-profile field.
- Resolve in the room only when it takes a minute; otherwise park it.
- Review the open rows at the start of every session.

## 3. Process tracker and WIP limit

| Process | Criticality rank | Phase | Technique | Sessions held |
|---|---|---|---|---|
| Patient treatment | 1 (critical) | in-depth | DS + ES | 2 |
| Appointment scheduling | 2 | high-level | ES | 1 |
| Invoicing | 3 | not started | — | 0 |

Phases: not started → high-level → in-depth → done.
- Model the most critical process first, then the next.
- **At most 3–5 processes in phases high-level or in-depth at once.** More than five in
  flight means nothing finishes: park one before opening another.
- Criticality is recorded as `critical` or `normal` in the `processes` list of
  `context-map.json`; critical processes later become the only scope of end-to-end smoke
  tests (testing step).

## 4. Storing knowledge

Photograph or export the wall after every session and commit it beside the text board
(`docs/architecture/domain/workshops/`). Knowledge left on the wall, or in a wiki nobody
links to, is lost; keep it as close to the code as possible.
