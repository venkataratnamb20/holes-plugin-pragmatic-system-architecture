# Planning a workshop: technique, people, room, agenda

## 1. Pick the process and check the limit

- Rank processes by criticality and take the top one not yet modelled. Examples of
  critical processes: appointment scheduling (healthcare), claim assessment (insurance),
  order placement (retail), risk assessment (banking), supplier selection (supply chain).
- Check the process tracker: **at most 3–5 processes in flight**. Large systems may need
  dozens of high-level sessions over time; they still run a few at a time.

## 2. Pick the technique

| | Event Storming (ES) | Domain Storytelling (DS) |
|---|---|---|
| Centre | business events: what *happened* | actors and work objects: what *happens* |
| Mood | high-energy group work | calm, storyteller-driven, needs focus |
| Strong at | event flow, details, negative paths; fits event-based apps | whole-process overview, roles, systems, natural language |
| Weak at | can oversimplify; slow with many stakeholders; hard overview of many processes | little technical detail; needs a good storyteller; subjective |

Default (the author's current practice): **combine**. Run DS with one or a few
storytellers on the critical processes, then open the ES session with a **10–15 minute
in-room review** of the stories (pre-reading sent by e-mail is rarely read). Use the
stories for overview and ES for details and negative paths. Cross-check ES lanes against
DS groups at the end.

UML is fine for documentation afterwards, not for collaborative sessions with
non-technical people. No technique guarantees full coverage.

State: start **as-is**. Use **to-be** only to explore how the app changes a process (paper
calendar today, app scheduling tomorrow) and label it provisional.

## 3. Invite the right people

- Decision-maker representatives plus domain experts (legacy developers included).
- **Fewer than 10 including the facilitator** is the author's limit; some facilitators cope
  with about 20, but quality drops.
- Headcount may shrink or change for in-depth sessions; fewer people for DS.
- Do not re-invite people who do not engage in discussion or modelling.
- DS: bring a **co-modeler** who draws while you interview, especially with several
  storytellers.

## 4. Room or tool

| Format | Setup |
|---|---|
| ES on-site | a long empty wall (longer is better); plenty of sticky notes in every legend colour (static notes move easily); markers; **no chairs** except for health reasons — standing people engage |
| ES remote | voice/video call plus an online whiteboard (the book mentions Miro; any board works); prepare colour legend and a long canvas |
| DS on-site | a calm room; a projector showing the diagram live so the storyteller spots mistakes at once |
| DS remote | voice call plus a diagramming tool (the book mentions Egon.io); the author prefers remote DS because it gives an undisturbed focus on the storyteller |

## 5. Agenda (book timebox)

First session: **3.5 h = 3 × (60 min + 5 min break) + 15 min buffer** for heated
discussions and loose ends. Alternative with more focus resets: **6 × (30 + 5)**.

Worked agenda, start 09:00:

| Slot | Time | Content (Big Picture ES) |
|---|---|---|
| Block 1 | 09:00–10:00 | framing, objectives, warm-up (≤ 30 min, toy process such as pizza delivery or bike rental), brainstorm |
| Break | 10:00–10:05 | |
| Block 2 | 10:05–11:05 | remove technical events, deduplicate, order the timeline |
| Break | 11:05–11:10 | |
| Block 3 | 11:10–12:10 | pivotal events, lanes, hot spots, external systems, comments, lane names |
| Break | 12:10–12:15 | |
| Buffer | 12:15–12:30 | open conflicts, next session, photo/export |

Both variants give 3 hours of modelling and end at 12:30. The first hour is the most
turbulent: the wall should fill fast and ideas should clash.

## 6. Objectives and goals

Write them down and present them at the start. Book example for patient treatment:
objectives — understand the current process end to end, identify key events and hot
spots; goals — a visual map of the whole process and a common understanding of it.

## 7. Workshop plan template

Save as `docs/architecture/domain/workshops/<date>-<process>-plan.md`.

```markdown
# Workshop plan — Patient treatment (Big Picture ES)

- Process and boundaries: appointment requested → invoice sent to patient
- Technique / level: Event Storming, big picture (DS story circulated: patient-treatment.story.md)
- State: as-is
- Objectives: …
- Goals: …
- Format and tool: on-site, wall + sticky notes (orange, red, pink, yellow), markers, no chairs
- Agenda: 3 × (60 + 5) + 15, start 09:00
- Warm-up: pizza delivery, 20 min
- Co-modeler / note taker: …

| Participant (role) | Expert or decision-maker | Confirmed |
|---|---|---|
| Head nurse | expert | yes |
| COO | decision-maker | yes |
(≤ 9 participants plus the facilitator)

## Question bank
- Can another event influence this one?
- What happens when a precondition fails (no valid insurance)?
- What if a resource is unavailable (drug out of stock)?
- When exactly is X complete? Who reviews Y?
```

## 8. Remote and asynchronous tips

- Share the colour legend and an example lane before the call; keep the camera on.
- Give every participant their own colour-coded area for the brainstorm, then merge.
- Timebox strictly: remote fatigue arrives earlier than on-site; prefer 30-minute blocks.
- In a chat-based session with Claude, run it asynchronously: the user is the storyteller,
  Claude proposes numbered sentences or events in batches of 5–10, the user confirms or
  corrects, and open questions go straight to the hot-spot backlog.
