# Bounded Context Canvas

The canvas (from the DDD Crew) forces each context to justify itself and lists everything
the next steps need: inbound/outbound messages feed the communication matrix and module
APIs, language feeds naming, decisions feed rules and tests. Fill it in field order.

## Fields

| # | Field | Content | Question to ask |
|---|---|---|---|
| 1 | Name | the context's name in the business's words | — |
| 2 | Purpose | why the context exists, in business terms | why must this context exist? (no answer → drop or merge it) |
| 3 | Strategic classification | domain: core / supporting / generic / other; business model: revenue / engagement / reputation / compliance / cost reduction; evolution: genesis / custom built / product / commodity | see `subdomains-and-classification.md` |
| 4 | Domain roles | archetypes the context plays (below) | which role(s)? |
| 5 | Inbound communication | collaborator (context, external system, frontend, user) and messages: queries, commands, events | who calls it, with which messages? |
| 6 | Ubiquitous language | terms and their meaning inside this context | which terms mean what here? |
| 7 | Business decisions | policies and rules that live here | which rules are decided here? |
| 8 | Outbound communication | collaborator and messages sent | what does it emit, to whom? |
| 9 | Assumptions | what we take for granted | what are we assuming? |
| 10 | Verification metrics | how we will know the boundary is right | triggered too often? do changes elsewhere force changes here? |
| 11 | Open questions | unresolved items | what remains open? |

## Domain roles

| Role | Meaning |
|---|---|
| Analysis | ingests data, analyses it, gives insights |
| Enforcer | makes others comply (for example anti-money-laundering checks) |
| Funnel | receives, reworks and passes things on |
| Execution | triggers workflows or other contexts |
| Engagement | features that attract users |
| Gateway, draft, others | further archetypes listed in the DDD Crew material |

## Message types

- **Query** — asks for information, no state change.
- **Command** — orders a state change.
- **Event** — informs about a business fact that happened.

## Template (one per context in `context-map.md`)

```markdown
### Drug Prescription

| Field | Value |
|---|---|
| Purpose | automate drug selection and prescription for doctors |
| Classification | supporting · compliance · product |
| Domain roles | execution |
| Inbound | frontend → query *Get available drugs*; commands *Select drug*, *Provide prescription* |
| Ubiquitous language | **Drug**: substance prescribed by a doctor to cure the patient. **Prescription**: … |
| Business decisions | selection policy; prescription policy (no contraindications for the patient) |
| Outbound | event *Prescription provided* → frontend; command *Send prescription copy* and query *Get current guidelines* → national prescription registry |
| Assumptions | no extra external validation of prescriptions |
| Verification metrics | changes in Patient Treatment require no change here (target 100 % independence; measure with git co-change) |
| Open questions | are there further prescription policies? |
| Complexity | complicated |
```

## Good verification metrics

A good metric exposes a context that is triggered too often or changes that leak across
the boundary. Examples:
- share of commits touching this context that also touch a neighbour (git co-change);
- number of inbound calls per business operation (chattiness);
- number of terms whose definition had to change because another context changed.

## Pitfalls

- **Canvas pile without a map:** information becomes hard to find. Always add the context
  map with a short description per context.
- **Purpose that restates the name:** "Invoicing handles invoicing" justifies nothing.
- **Inbound/outbound lists that disagree with the map:** every collaborator on a canvas
  should appear as a relation on the map, and vice versa.
- **Empty language section:** at least one term per context; a duplicate term inside one
  context is a smell.

## Where the canvas feeds

- Inbound/outbound → the deployment step's communication matrix (command/query/event, sync
  or async) and the module public API (`modular-monolith` skill).
- Business decisions → invariants for `domain-model-design` and unit tests.
- Verification metrics → periodic boundary review; co-change numbers from
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history --path .`.
