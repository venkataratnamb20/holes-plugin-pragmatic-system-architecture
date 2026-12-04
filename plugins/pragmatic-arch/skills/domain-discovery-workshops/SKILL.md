---
name: domain-discovery-workshops
description: "Use when planning or facilitating a workshop with domain experts (Event Storming or EventStorming at any level, Domain Storytelling, on-site or remote), turning workshop notes into a board, or when asked to 'understand the business domain'."
user-invocable: false
---

# Domain discovery workshops (book Step 2, high-level and process level)

Goal: one shared understanding of what the business does, why and for whom, captured as
boards and stories in the repo, before anyone designs modules or picks technology.

## Hard rules

1. Never learn the domain from documents alone. Walk the processes with domain experts;
   developers who maintain a legacy system count as experts. In a chat, the user is the
   storyteller: interview them, one question at a time.
2. Model the **most critical process first**. Keep **at most 3–5 processes in flight**;
   finish or park one before opening another.
3. Start **as-is**. A to-be model is provisional and labelled so.
4. Fewer than **10 people including the facilitator**: decision-maker representatives
   plus experts. Do not re-invite people who never model or discuss.
5. Timebox the first session to **3.5 h** = 3 × (60 min + 5 min break) + 15 min buffer, or
   6 × (30 + 5). Warm-up on a toy process is at most 30 min. No marathons.
6. Events are **business facts in the past tense**. Strike technical events (clicks,
   buttons, API requests, PDF exports, rows). Commands are not events.
7. Never argue to resolution in the room: write a **hot spot** and move on. Every open
   question lands in the hot-spot backlog with an owner.
8. Do not stop at the timeline. Mark **pivotal** events (hard to reverse is the key test)
   and group events into **named, cohesive swim lanes** (DS: outlined groups).
9. Domain Storytelling: actors are **roles, never personal names**; negative paths in an
   overview become **annotations** and get their own story.
10. Run the **coverage check**: every process named at kickoff must map to a lane or a group.
    A gap is a finding (the book's own case missed two whole areas), not a detail.
11. Commit every board and story to the repo after each session and lint it.
12. This skill stops at the process level. Aggregates and Design Level boards belong to
    `domain-model-design`; subdomains and contexts to `bounded-contexts`.

## Procedure

1. **Status.** Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey` and read
   `docs/architecture/domain/` if present. Brownfield:
   seed candidate events from code (past-tense `*Event` classes, topic names) and list
   legacy maintainers as expert candidates.
2. **Kickoff → case profile.** Within the first 2 weeks, about 2 h: ask Why → What → How,
   open questions only, 5 Whys on vague answers. Turn notes into key facts
   (fact → interpretation → next step) and fill `case-profile.md`; every empty field
   becomes a hot spot.
3. **Process tracker.** Rank processes by criticality; record phase per process
   (not started / high-level / in-depth / done). Refuse a sixth process in flight.
4. **Plan the workshop.** Pick technique (ES, DS, or the book's default: DS first, circulate
   the story, then ES opening with a 10–15 min in-room story review), on-site or remote,
   participants, agenda, objectives and goals, warm-up, question bank.
5. **Run high-level.** Big Picture ES: seed one event mid-wall → brainstorm → remove
   technical events → deduplicate (ask the authors) → order → pivotal candidates → lanes
   → attach hot spots, external systems, comments → participants name the lanes.
   Coarse DS: concrete opening scenario, numbered sentences, loop on "next / what if /
   anything else", annotations for failures, outline groups at actor, activity or
   meaning changes.
6. **Write the files** (once the user agrees) in the text format of
   `references/board-format.md`, then lint each:
   ```bash
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/patient-treatment.board.md --fail-on medium
   sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint docs/architecture/domain/patient-treatment.story.md --fail-on medium
   ```
   Fix errors; treat duplicate warnings as "ask the authors", never auto-delete.
7. **Coverage.** Compare kickoff processes with lanes and groups; ask targeted questions for
   every uncovered area and schedule it in-depth.
8. **Go in-depth** on the critical processes as soon as their high-level pass is done:
   Process Level ES (actor, command, read model, policy, external system per subprocess)
   and/or an in-depth domain story redrawn from scratch beside the coarse one.
9. **Hand off.** Lanes and groups are candidate subdomains: continue with `bounded-contexts`.
   Write the process list (with criticality) into the domain block.

## Artifacts (under `docs/architecture/domain/`)

| File | Content |
|---|---|
| `case-profile.md` | case profile, kickoff key facts, process tracker, hot-spot backlog |
| `workshops/<date>-<process>-plan.md` | workshop plan with agenda |
| `<process>.board.md` | Event Storming board (big-picture or process level) |
| `<process>.story.md` | domain story (coarse or in-depth) |
| `context-map.json` | the single `domain` block; this skill fills `processes` only |

Create `context-map.json` if absent, using the `domain` block shape from the artifact
contract (the other lists stay empty until `bounded-contexts` fills them; never put a second
`domain` block in another file):

```json
{
  "processes": [
    {"name": "Patient treatment", "criticality": "critical"},
    {"name": "Invoicing", "criticality": "normal"}
  ],
  "subdomains": [],
  "contexts": [],
  "relations": []
}
```

Downstream steps read `processes`: critical ones become the critical-process register for
testing (Step 6) and the first candidates for in-depth workshops.

## CLI

- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey` — which Step-2 artifacts exist.
- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" board lint FILE --fail-on medium` — one `*.board.md`
  or `*.story.md`; MEDIUM findings (tense, technical events, grammar, numbering, coverage
  gaps) exit 1 and must be fixed; LOW/INFO are questions for the next session. Coverage
  uses the file's `## Processes` section, else `processes` in `context-map.json` beside it.

## Read when…

| Reference | Read when |
|---|---|
| `references/kickoff-and-case-profile.md` | preparing the kickoff, writing key facts or the case profile |
| `references/workshop-planning.md` | choosing technique, room or tool, invites, agenda, plan template |
| `references/big-picture-event-storming.md` | running or transcribing a Big Picture session |
| `references/process-level-event-storming.md` | detailing a process with actors, commands, policies, read models |
| `references/domain-storytelling.md` | running a coarse or in-depth story, or combining DS with ES |
| `references/board-format.md` | writing or fixing a `*.board.md` / `*.story.md` file for `pa board lint` |
| `references/coverage-and-backlog.md` | coverage check, hot-spot backlog, process tracker and WIP limit |
| `references/facilitation-pitfalls.md` | a session stalls, energy drops, or a board smells wrong |

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
