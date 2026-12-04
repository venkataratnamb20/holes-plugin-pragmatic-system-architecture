# Kickoff, key facts and the case profile

Discovery starts before any workshop. The architect's job is to forge one shared
understanding out of stakeholders who often contradict each other. Expect a few days of
discovery for a small business and several weeks for a large one, with several workshops.

## Default sequence

1. Informal coffee chats with everyone you will work with: what does the company do, which
   processes and applications exist, what do they know about the system you will own?
2. A kickoff with domain experts and decision-maker representatives **within the first two
   weeks**. Plan about 2 hours; expect 2–3 pages of notes.
3. Summarise the notes, highlight the key facts, derive a next step from each.
4. Interactive high-level workshops (see `workshop-planning.md`).
5. In-depth workshops on the critical processes.

You often get one chance at stakeholder trust: a sharp, engaging first workshop makes the
following ones easy to organise.

## Running the kickoff

- Let others speak first. Listen actively and take extensive notes.
- Avoid yes/no questions. Ask in the order **Why → What → How**.
- Apply **5 Whys** to any answer that hides a root cause.

| Order | Questions |
|---|---|
| Why | Why build this product? Why this business model (subscription, licence…)? Why this channel (mobile, web)? |
| What | What problem do we solve? What is the goal? What is the customer's vision? What alternatives exist today? |
| How | How will success be measured? How big is the demand? How is the problem solved today without our software? |

A broad but shallow brief is good news: detail arrives in the workshops. A brief that only
says "build a copy of application X" is a warning sign: go back to Why/What/How.

## From notes to key facts

After the meeting, write a one-paragraph summary, then mark the key facts. For each,
record an interpretation and a next step.

| Key fact (example) | Interpretation | Next step |
|---|---|---|
| Subscription product for private clinics | regulated customers in several countries | study clinic operations and national rules |
| Five process areas named | not all equally important | find the critical process |
| Three named clinics committed | demand is validated | record as evidence; no demand = hot spot |
| 1,000–1,500 patients expected | small scale | feeds Steps 3 and 4 |
| Pricing undecided | open business question | hot spot with an owner |

Questions to ask of your own notes: what is the monetisation model; who exactly are the
customers and which regulations apply; which process areas exist and which is key; is
there evidence of real demand (named customers); what scale numbers were given; what is
still undecided?

Translate any scale number into a scale class immediately (small / medium / large); it
becomes an input to the environment and deployment steps.

## Kickoff notes template

```markdown
## Kickoff — 2026-03-02
Attendees: COO (decision-maker), head nurse (expert), legacy developer (expert)

### Summary
One paragraph.

### Key facts
| Fact | Interpretation | Next step |
|---|---|---|

### Undecided
- Pricing model (owner: COO, hot spot HS-3)
```

## Case profile template (`docs/architecture/domain/case-profile.md`)

Fill every field; mark the source and confidence; an empty field links to a hot spot.
Keep the authoritative process list (with criticality) in the `processes` of
`context-map.json`; `pa board lint` reads it from there for the coverage check (a
`## Processes` section here would be read first, so keep only one list).

```markdown
# Case profile

| Field | Value | Source | Confidence | Hot spot |
|---|---|---|---|---|
| Business domain | Private medical clinics (EU) | kickoff | high | |
| Processes | appointment scheduling; patient treatment; drug prescription; medical records; invoicing | kickoff | high | |
| Current procedures | spreadsheets; home-visit notes on phones | kickoff | medium | |
| Stakeholder involvement | executives join product decisions | kickoff | high | |
| End customers | clinics | kickoff | high | |
| Business model | subscription per clinic | kickoff | medium | HS-3 |
| SLA (availability) | 99.5 % | kickoff | medium | |
| Expected customers (horizon) | 3–5 clinics in 3 months | kickoff | medium | |
| Expected end users | 1,000–1,500 patients | kickoff | low | |
| Expected employees | 60–100 | kickoff | medium | |
| Existing dev teams | none established; current one inexperienced | kickoff | high | |
| Existing infrastructure | none | kickoff | high | |
| Budget limit | 500,000 USD | kickoff | high | |
| Deadline | 2 months | kickoff | high | |
```

The case profile feeds later steps: SLA, budget, deadline, team and infrastructure become
constraints in the environment step (Step 3), which imports them instead of asking again.

## Brownfield additions

- Legacy maintainers are domain experts; find candidates with `git shortlog -sn -- <dir>`.
- Seed candidate events from code: classes ending in `Event`, past-tense PascalCase names
  (`AppointmentScheduled`), `events/` packages, queue or topic names in configuration.
  Flag technical ones (`ButtonClicked`, `ExportedToPdf`, `RowInserted`) for removal.
- External systems hide in HTTP base URLs, SDK imports and `*_URL` settings.
- Requirement spreadsheets without workshop notes, or module names that differ from the
  stakeholders' words, mean discovery was skipped; say so and plan workshops.
