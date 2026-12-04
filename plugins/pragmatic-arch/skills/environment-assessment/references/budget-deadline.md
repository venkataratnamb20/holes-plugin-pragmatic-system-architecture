# Budget and deadline posture

Commands below omit the launcher prefix; run them through the launcher exactly as the CLI
calls in this skill's SKILL.md show.

## Budget posture

- **Tight budget:** no time to learn new technology. Choose from current skills, the way a
  coach adapts tactics to the squad they have.
- **Flexible budget:** room for spikes, tool comparisons and learning, but still no
  gold-plating. The book cites teams that ran out of money before their first release, and a
  company that went bankrupt.

### Company types

| Type | Typical posture |
|---|---|
| Bootstrapped | cut everything that is not essential |
| Startup | some flexibility, high pressure to deliver, little room for learning before the MVP |
| Small or medium business | earn first, then spend |
| Large organisation | biggest budgets; plug into existing infrastructure; costs stay hidden for a while |

### Default stance

Treat the budget as if it were your own business: minimise cost while still learning, and
compare at least two solutions with the team before choosing. Small overruns are harmless;
an order-of-magnitude surprise is not (the book mentions logs that cost about fifty times
the expected amount).

### Judging a new component

Express its monthly cost as a share of the current running cost:

| Share | Reading |
|---|---|
| about 100% | doubles the bill: think for days, compare alternatives |
| about 10% | still a lot: needs a clear driver |
| about 0.1% | negligible: just add it if it solves a real problem |

```bash
economics component-share --component-monthly 100 --running-monthly 1000
```

Also ask how many licences must be sold to pay for it (`economics license`, skill
`capacity-and-sla`) and what the team must learn to run it (the cost of choice, on top of
the running cost).

**Free-credit trap:** first-year cloud credits hide real costs; many managed services can
mean spending far more than the revenue in year two. Start with minimum infrastructure and
add budget alerts.

### Budget questions

Fixed or flexible? Company type? Current monthly running cost? Price per licence and the
sales target? Free credits and their expiry? Who approves overruns?

## Deadline posture

### MVP in three to four weeks

- No microservices, streaming, caching or orchestration; probably no proper logging or
  monitoring yet; possibly no-code or low-code tools (question their maintainability later).
- Plan a **temporary solution** conditionally: if the product succeeds, adapt it; if it
  fails, pivot. Get explicit stakeholder approval so a later rewrite is no surprise.
- Record the agreement in an ADR (the approval is the important part).

### Release in about a year

- The risk is complacency, then overthinking, then lateness: stress stays low and spikes
  near the deadline.
- Design for current needs and start extremely simple; ship critical features first; then
  split people between features and improvements.
- When time runs short, cut scope rather than move the release.

### Deadline questions

Weeks or a year? What is the cost of missing it? Will stakeholders accept a temporary
solution? Which features are critical for the first release? What is on the scope-cut list?

## Deadline note template

| Field | Value |
|---|---|
| Date | 2026-05-15 |
| Mode | MVP (10 weeks) |
| Temporary solution | no: single modular deployable on managed services, kept |
| Approval record | not needed |
| Adapt / pivot plan | n/a |
| Scope-cut list | waitlist, reporting, multi-gym chains |

## Budget sheet template

| Field | Value |
|---|---|
| Cap | 3,000 per month in year one |
| Fixed or flexible | fixed |
| Company type | startup |
| Current monthly running cost | 1,200 |
| Candidate component | managed message broker, 400 per month |
| Share of running cost | 33% (from `economics component-share`) |
| Licences to break even | from `economics license` |
| Learning cost | 2 of 6 developers know it (competency matrix) |
| Credit expiry | 2027-01 |

## Signals of trouble (plugin suggestions)

- "Temporary" or "hack" markers with no ADR or approval record: a silent temporary solution.
- Repeatedly moved milestones, long-lived release branches: long-deadline complacency.
- Kafka, Redis, a search cluster, a service mesh and Kubernetes in a young repo: an
  over-engineered MVP.
- No budget alerts in infrastructure code; debug logging in production configuration; no log
  retention: runaway running costs.
