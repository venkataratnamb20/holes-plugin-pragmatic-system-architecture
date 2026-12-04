# Big Picture Event Storming

The first of three Event Storming levels (Big Picture → Process → Design). Goal: draft one
process as a time-ordered flow of business events, grouped into cohesive subprocesses,
with open questions and outside systems visible.

## Legend

| Note | Usual colour | Rule |
|---|---|---|
| Event | orange | a business fact that already happened; past tense; no UI or integration details |
| Hot spot | red | open question or unresolved conflict; revisit later |
| External system | pink | a system outside your control exchanging data, messages or events; place it beside the event that touches it |
| Comment | yellow | clarification or observation attached to an event |

Process Level adds actor, command, policy and read model notes
(`process-level-event-storming.md`); Design Level adds rules and aggregates
(`domain-model-design` skill).

## Business vs technical events

Keep "Appointment scheduled", "Prescription provided", "Invoice sent". Remove "Review
button clicked", "Confirmation request sent to API", "Invoice exported to PDF": they
describe the UI or an integration, not the business. Words such as *click, button, API,
request sent, endpoint, export, PDF, row, DB* are red flags. A present-tense or imperative
name ("Schedule appointment") is a command, not an event: rename it to the fact.

## Phases

1. **Prepare.** Clear the wall (or board), remove chairs, hand out notes in all four colours
   and markers.
2. **Warm up (≤ 30 min).** Model a familiar toy process (pizza delivery, bike rental) so
   everyone learns the notation.
3. **Frame.** Name the process and its boundaries, e.g. "patient treatment, from
   appointment request to invoice sent to the patient". Present objectives and goals.
4. **Seed.** Stick one event in the middle of the wall. Later events go to its right,
   earlier ones to its left. There are no wrong ideas as long as they belong to the process.
5. **Brainstorm.** Everyone writes events in parallel. Ask probing questions (below).
6. **Watch the energy.** In the first hour the wall should flood with notes. An empty wall
   means the wrong people or an unclear scope: give concrete examples, fix invites later.
7. **Remove technical events.**
8. **Deduplicate.** Ask the authors whether two identical notes describe the same fact.
   Keep both when the same name belongs to a different business operation.
9. **Order** into a single timeline (the "snake"). Success and error outcomes stay in time
   order but run as separate paths.
   - Left to right (from the first event) follows natural thinking, misses fewer events.
   - Right to left (from the last event) provokes unexpected discoveries, but single
     events are easier to miss. Both are valid.
10. **Mark pivotal candidates** (test below). The book writes a small "p" in the corner
    and draws dotted vertical lines at candidate boundaries.
11. **Group into swim lanes.** Horizontal bands, one per cohesive subprocess; each event
    keeps its horizontal time position. Check that every lane serves one purpose.
12. **Attach supporting notes.** Hot spots below the unclear event, comments beside what
    they clarify, external systems next to the interacting event.
13. **Name the lanes.** Participants choose the names; write them at the lane's end.
14. **Close** in the 15-minute buffer. Photograph or export, commit, schedule the Process
    Level session.

## Is it pivotal?

Expect several per process. Signals, most important first:
- reversing it takes significant effort or has consequences (the decisive test);
- it is a milestone or checkpoint;
- a subprocess starts with or after it;
- the actor often changes here;
- it often marks a (sub)process boundary.

Book case, patient treatment: appointment scheduled; treatment plan agreed; drug
prescription provided; follow-up scheduled; prescription copy sent; treatment completed;
medical records sent to the national system; invoice sent. Each is hard to undo — an
invoice, for instance, is corrected by a new invoice, never edited.

## Facilitation questions

- Can another event affect this one?
- What negative consequence follows when a precondition fails (no valid insurance)?
- What if a resource is unavailable (the drug is out of stock)?
- Do these two notes mean the same fact?
- Is this a business fact or a technical detail?
- How hard is this to undo, and whom must we contact to reverse it?
- Does the actor change here? Does a subprocess start here?
- When exactly is X complete? Who reviews Y? If nobody can answer: hot spot or comment.

Unresolvable heated debate: place a red hot spot and move on. Help others resolve issues;
do not try to win arguments.

## Book case board (patient treatment, as-is)

About 20 events were brainstormed; three technical ones were struck out.

| Lane | Events (time order) | Attached |
|---|---|---|
| Appointment Scheduling | requested, confirmed, scheduled (p), follow-up scheduled (p) | |
| Patient Treatment | plan prepared, plan agreed (p), started, results reviewed, completed (p) | hot spot: when is treatment complete? |
| Drug Prescription | drugs selected, prescription provided (p), copy sent (p) | external: national prescription registry |
| Medical Records Management | records updated, reviewed, sent (p) | comment: a doctor always reviews; external: national healthcare system |
| Invoicing | invoice prepared, invoice sent (p) | |

The named lanes become candidate subdomains (see the `bounded-contexts` skill). Ordered
but ungrouped events say nothing beyond sequence: never stop at the snake.

## Transcription

Write the board as text in `docs/architecture/domain/<process>.board.md` using
`board-format.md`, then run
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/<process>.board.md`.
One `## Lane: <name>` heading per lane, one `E:` line per event in time order, `[p]` on
pivotal events, `HS:`, `N:` and `X:` lines right after the note they belong to. Strike
removed notes through (`~~E: Review button clicked~~`) so the decision stays visible.
Without lanes the lint reports `ES-NO-LANES` — the snake is not the end of the session.
