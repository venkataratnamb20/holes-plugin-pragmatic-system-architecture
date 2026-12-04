# Pragmatism and holism checks

Two lenses from the book's Step 1. Pragmatism asks whether a proposal answers a real, present
problem; holism asks whether any area of the architecture is being neglected.

## Pragmatism

Working definition: deal with problems sensibly, according to the conditions that actually
exist, not according to fixed theories. In architecture that means watching the application
and reacting to the problems it has now or will have within days or weeks.

### Pragmatism checklist (per proposal)

| Question | Acceptable answer |
|---|---|
| Do we have this problem now, or within days or weeks? | yes, with a date or a measurement |
| What data shows it? | metrics, load figures, incidents, user feedback (not opinions) |
| Which driver id does it serve? | at least one (`QA-2`, `BC-1`, ...) |
| What is the simplest alternative that would also work? | named and compared |
| Are we adding it because others use it? | no |
| How does the design keep this option open if we defer it? | a seam, an interface, a config key |
| What does it do to the other drivers? | cost, complexity, deadline effects stated |

Verdicts: **justified** (present problem, evidence, simplest option), **defer** (real but not
yet; record the trigger), **simplify** (problem real, solution oversized).

### Adopting a trending technology or pattern

1. Does it solve a problem we have now or soon?
2. Do we have real data showing that?
3. Does the originator's context (scale, team, budget) resemble ours?
4. What does it do to the other drivers?

Default answer: no, unless a driver justifies it. Curiosity is healthy; adopt only with a
driver behind it.

### Start lean

- Build the MVP in weeks and release it to the first customers.
- Use their feedback and real traffic to find actual problems, then add components
  (performance, monitoring, scaling) gradually.
- Removing components later is expensive; over-built systems usually need a slow,
  step-by-step decomposition, often with costly outside help.

## Holism

Working definition: the whole matters more than any part. Infrastructure, code, testing and
security deserve comparable attention; neglecting any of them causes problems later.
Architects tend to over-weight their own background (infrastructure people favour
infrastructure, developers favour code); the coverage check counters that bias.

### Holism coverage checklist

Rate each area **attended**, **partial** or **neglected**, with evidence.

| Area | Evidence of attention |
|---|---|
| Business analysis | processes and contexts documented (Step 2) |
| Infrastructure | hosting decided, IaC or documented setup, monitoring plan |
| Deployment strategy | ADR for one unit vs several (Step 4) |
| Solution architecture | module boundaries, communication rules (Step 4) |
| Testing | test strategy and CI tests (Step 6) |
| Release | release strategy ADR, pipeline (Step 5) |
| Teams | competency matrix, ownership (Step 3) |
| Security | dependency and secret scanning, threat focus, pentest cadence (Step 8) |

Brownfield evidence comes from the review (`pa review`): the holism analyzer lists missing
areas (CI, tests, IaC, observability, security tooling, ADRs, docs, release configuration).

## Key-areas map (divide and conquer)

One row per area so nothing is skipped:

| Area | Guiding question | Open questions | Decisions (ADR) | Owner | Status | Step |
|---|---|---|---|---|---|---|
| Business | which processes and boundaries? | ... | ... | ... | exploring | 2 |
| Infrastructure | which hosting, scale, budget? | ... | ... | ... | not started | 3 |

Status values: not started, exploring, decided, revisit.

## Making the value of architecture visible

The business often sees architecture as a cost that delays the first release by several
weeks, while its benefits arrive after two or three years and are rarely credited to it.

- **Cost shift (book):** saving about 50k up front can cost about 1M in maintenance over two
  years, roughly a 1:20 ratio. Frame the investment that way.
- **Investment case fields:** up-front cost; maintenance avoided over two years; risks if
  skipped (slow pages, two-week small changes, month-long testing, fixes that spawn bugs,
  people leaving); the two-to-three-year visibility note; follow-up metrics (lead time, cost
  of change, test duration).
- Later, credit low maintenance cost and fast delivery explicitly to the architecture.

## The architect's stance

The architect is a function, not a title: hands-on, writing code with the team, sharing
decisions and their consequences, mentoring, and acting as the link between developers,
testers, managers and stakeholders. Explain complex things simply to any audience, and be
willing to say "stop" when a proposal fails these checks.
