# Four-bar trade-off analysis and the `tradeoffs.md` record

Drivers are interdependent: when one moves, another has to give. The book pictures four bars
held in balance: **scope** (functional requirements), **deadline** (a business constraint),
**infrastructure and resources** (technical constraints), and **quality** (quality
attributes). A change request that moves one bar without moving another is an unbalanced
plan, and unbalanced plans fail quietly.

## Procedure

1. **Snapshot the baseline:** current scope (feature count or list), deadline, infrastructure
   and team, quality targets. Take them from `drivers.md` and `environment.md`.
2. **Name the bar that moves** and by how much ("deadline minus 4 weeks", "availability 99%
   to 99.9%", "one extra must-have feature").
3. **List compensating options** on the other bars: cut scope, extend the date, add
   infrastructure or people, relax a quality target. Use the book's three cases as patterns.
4. **Quantify each option** with the calculators where numbers are involved (downtime per
   SLA, cost share of new components, runway).
5. **Get a decision from someone with authority** and record it, with the date.
6. **Update the drivers** (new targets, new statuses) and, if the decision changes the
   architecture, write an ADR that cites the trade-off record.

## The book's three cases (paraphrased)

Baseline: ten features, three months, the existing infrastructure, 99% availability.

1. **The MVP must ship one month earlier with the same resources.** More speed with the same
   team is not possible, so the scope bar gives: fewer features in the MVP.
2. **Availability must rise from 99% to 99.9%.** That is ten times less allowed downtime;
   the existing infrastructure cannot deliver it, so infrastructure components are added.
   Building and operating them takes time, so either the deadline moves or features are cut
   to keep the date.
3. **A new must-have feature appears for the MVP.** Scope grows and the team is fixed, so the
   deadline moves.

The lesson: decide which bar absorbs the change explicitly and stay flexible; silently
absorbing it in overtime or lowered quality is the anti-pattern.

## Coupling cheat sheet

| Request | Usual compensation |
|---|---|
| earlier date, same team | cut scope |
| more nines | add infrastructure, then move the date or cut scope |
| more scope | move the date (or add people only if onboarding time allows) |
| lower budget | cut scope or relax quality targets; avoid new components |
| tighter latency target | add capacity (cost) or simplify the operation (scope) |
| new regulation | add scope (compliance work), move the date or cut other scope |

## Record template (append to `docs/architecture/tradeoffs.md`)

```markdown
## T-3. Launch four weeks earlier for the climbing-festival weekend

Date: 2026-03-10
Requested by: Head of Sales            Approved by: CEO

### Baseline
| Bar | Before |
|---|---|
| Scope | FR-1..FR-9 (booking, memberships, payments, waitlist, check-in, reports) |
| Deadline | BC-1: live in 10 weeks |
| Infrastructure / team | TC-3: managed PaaS, one instance; 6 developers |
| Quality | QA-1 >= 99.5%/year; QA-2 p95 <= 800 ms at 20 RPS |

### Change
BC-1 moves from 10 weeks to 6 weeks.

### Options
| Option | Effect on other bars | Assessment |
|---|---|---|
| Cut scope: drop waitlist (FR-6) and reports (FR-9) from the MVP | scope -2 FRs | feasible; both are not used at launch |
| Add people | +2 contractors | onboarding would eat 2 of the 4 weeks; rejected |
| Relax quality: no performance target at launch | QA-2 suspended | risky at the festival peak; rejected |

### Decision
Cut FR-6 and FR-9 from the MVP; deliver them in the first month after launch.

### Consequences
- Drivers updated: BC-1 = 6 weeks; FR-6, FR-9 status = deferred.
- No architecture change, so no ADR; release plan updated.
```

Numbering: `T-1`, `T-2`, ... in order. Never rewrite an old record; add a new one if the
decision is revisited.

## Anti-patterns to call out

- **Ignoring coupling:** accepting an earlier date or higher availability with nothing else
  changing.
- **Hidden absorption:** the quality bar silently drops (tests skipped, monitoring postponed)
  because nobody named it.
- **Infrastructure as a free bar:** adding components to hit a date without counting their
  build, run and learning cost (use `economics component-share`).
- **Unapproved trades:** the team decides a scope cut that the business never agreed to.
