# Domain Storytelling

A storyteller narrates a process; the modeller draws it live as a pictographic *domain
story*. Event Storming captures what happened (events); Domain Storytelling captures what
happens (actors interacting through work objects).

## Notation

| Element | Drawn as | Rule |
|---|---|---|
| Actor | person icon (several heads for a group such as "front desk"; a box for a system) | named by **role** ("Doctor"), never by personal name |
| Work object | noun with an icon: call, appointment, prescription, invoice | the same object type may be redrawn per sentence to keep arrows readable |
| Activity | verb on an arrow from actor to work object, optionally on to a receiving actor | **numbered** in sentence order |
| Continuation | preposition on the onward arrow ("to", "on", "with") | carries no number |
| Annotation | free text linked to an element by a dashed line | records rules, reasons, concerns, negative paths |
| Group | outline around cohesive sentences, with a name | candidate subdomain |

Each sentence reads: *Actor → (n. verb) → Work object → (preposition) → Receiving actor*.
The book's figures highlight the newest increment (in green) so the storyteller can
confirm it before moving on.

## Granularity and state

- **Coarse-grained** (overview), **fine-grained** (deep dive) or in between; the modeller
  judges "enough" detail.
- High-level default: **coarse + as-is**. The author sometimes mixes in finer detail
  because overview-only stories miss useful information.
- In-depth default: **between coarse and fine, as-is**, drawn as a **new diagram** with the
  coarse one visible beside it (editing the coarse story is slower and loses the overview).

## High-level (coarse) procedure

1. Set up: calm room and a live projected diagram with a co-modeller drawing, or remote
   with a diagram tool.
2. Agree granularity and state.
3. Introduce the notation (actor, work object, activity).
4. Open with a **concrete scenario**: "A patient does not feel well. What is the first
   step?"
5. Draw each sentence and number it.
6. Loop: "What happens next?", "What if this fails?", "Anything else that matters?"
7. **Negative paths**: do not draw them in an overview. Attach an annotation to the work
   object and plan a separate story for the path, now or later.
8. **Find groups** at three kinds of boundary:
   - activity change (scheduling ends, examination begins);
   - actor change (patient finishes treatment, front desk starts invoicing);
   - change in an object's meaning (the same noun means something else in another area).
9. **Coverage check** against the kickoff process list (`coverage-and-backlog.md`).
   Storytellers skip what seems obvious to them; ask "Where do prescriptions and medical
   records happen?" before closing.

## Book case story (coarse, as-is, paraphrased)

1. Patient calls the front desk.
2. Front desk schedules an appointment.
3. Patient comes to the appointment.
4. Doctor examines the patient.
5. Patient starts treatment. *(annotation: if it does not work, the doctor reviews,
   adjusts and prescribes new drugs — separate story)*
6. Front desk schedules a follow-up appointment.
7. Patient comes to the follow-up.
8. Doctor reviews the treatment results.
9. Patient completes treatment.
10. Front desk prepares the invoice.
11. Front desk sends the invoice to the patient.

Groups found: Appointment Scheduling, Patient Treatment, Invoicing. **Drug Prescription
and Medical Records Management were missed entirely** — coarse grain plus too few
questions. The in-depth session fixed it.

## In-depth procedure

1. Only people who hold the details; an assistant draws while you interview.
2. New diagram, coarse one beside it, in-between granularity, as-is.
3. Number every activity so an outsider can read the story without a narrator.
4. Annotate rules, reasons and concerns (regulation, policy).
5. Circle and name cohesive areas.
6. Exit check: shared understanding reached; concerns annotated; extra session booked for
   negative cases if needed.

Questions: start from the triggering situation, then "what follows?" Who uses which work
object and why (regulation, policy)? Which negative cases need their own session? Can an
outsider follow it by the numbers?

## Combining with Event Storming (book default)

1. Run DS with one or a few storytellers on the critical processes, drawn live.
2. Open the Big Picture ES with a 10–15 minute in-room review of the stories.
3. Continue with Process Level ES for details and negative paths.
4. Cross-check ES lanes against DS groups; mismatches become hot spots.

## Transcription

Write the story to `docs/architecture/domain/<process>.story.md` (format in
`board-format.md`: `## Actors`, `## Processes`, one `## Group:` heading per group with its
numbered sentences, `>` lines for annotations) and lint it with
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/<process>.story.md`.
The lint checks contiguous numbering, actor/verb/work object per sentence, actors that look
like first names, conditional wording in coarse stories, and groups versus the kickoff
process list.
