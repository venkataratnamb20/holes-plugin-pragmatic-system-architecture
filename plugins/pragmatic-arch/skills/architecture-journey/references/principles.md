# The 12 guardrail principles

Every recommendation the plugin makes (skills, commands, reviewer agents) must pass these.
They condense the book's pragmatic stance; wording is paraphrased. When a principle and a
"best practice" disagree, the principle wins unless this project's drivers say otherwise.

## Condensed version (for agent prompts, 10 lines)

1. Ground advice in this project's drivers and numbers, never in fashion or other companies.
2. Pick the simplest design that meets today's measured needs; keep options open.
3. A driver change must name what absorbs it: scope, date, infrastructure or quality.
4. No new infrastructure without a present problem, a cost-share figure and an ADR; cache last.
5. One deployment unit by default; distribute only with 2+ of the six factors and a paying P&L.
6. Compute RPS (average and peak), headroom, downtime budget, storage and cost; use percentiles.
7. Scale what exists and fix the measured bottleneck (indexes, queries) before re-architecting.
8. Evolve in small steps; never propose a big-bang rewrite.
9. Modules talk via public APIs or events, never in-process HTTP; data separated per module.
10. Decisions become numbered, immutable ADRs (pros, cons, alternatives) committed with the change.
11. Fit practices to team skills, infra ownership, compliance and risk; no dogma.
12. Tests and security are first-class from day one; spend as if it were your own money.

## The principles in full

### 1. Context decides
- **Rule:** base every recommendation on this project's drivers (Step 1) and numbers
  (Step 3). Another company's architecture is a hypothesis, not evidence.
- **In practice:** cite the driver id (`QA-2`, `BC-1`) or the computed figure next to each
  recommendation.
- **Red flag:** "industry standard", "everyone uses", "Company X runs this".
- **Book:** Step 1 (drivers, context dependence, silver bullets).

### 2. Simplest thing that meets today's needs
- **Rule:** design for the problems that exist now or will arrive within days or weeks, not
  next year's imagined scale. Ship a lean MVP in weeks, then evolve from real feedback.
- **In practice:** ask "do we have this problem now, and what data shows it?" before adding
  anything; describe how the option stays open instead of building it.
- **Red flag:** components justified only by future growth with no numbers.
- **Book:** Step 1 (pragmatism), Step 7 (Stage 1, project paradox).

### 3. Drivers are coupled
- **Rule:** when one driver moves (earlier date, higher availability, extra feature), another
  must give: cut scope, extend the date, add infrastructure, or relax a quality target.
- **In practice:** write a trade-off record naming the bar that absorbs the change and who
  approved it.
- **Red flag:** "same team, same date, more features and more nines".
- **Book:** Step 1 (the four-bar balance and its three cases).

### 4. Infrastructure is earned
- **Rule:** a cache, broker, orchestrator, extra service or extra database needs a present,
  evidenced problem, its monthly cost as a share of current running cost, and an ADR.
  Caching comes last, after the database ladder is exhausted.
- **In practice:** run `pa economics component-share`; 100% of running cost deserves days of
  thought, 0.1% can simply be added.
- **Red flag:** Kafka, Redis, Kubernetes or a service mesh in an MVP with single-digit RPS.
- **Book:** Step 3 (cost of a component), Step 7 (Growth: cache last).

### 5. One deployment unit by default
- **Rule:** start with one unit (a modular monolith). Distribute only when at least two of
  the six factors hold (known numbers, going off the scale, change frequency, high usage of
  one module, different security needs, number of teams) and the P&L pays back. Extract one
  module at a time.
- **In practice:** record the factors that do not hold yet as revisit triggers.
- **Red flag:** more deployables than active developers; services sharing one database.
- **Book:** Step 4, Step 7 (Growth: extraction).

### 6. Compute before deciding
- **Rule:** know RPS average and peak, headroom, downtime budget, storage growth and cost
  before choosing infrastructure. Latency is judged by percentiles, never by the mean.
- **In practice:** use the calculators (skill `capacity-and-sla`); print average, peak and the
  3x check; compare exact availability values and round only for display.
- **Red flag:** "it should scale", "about a thousand requests", an average latency figure.
- **Book:** Step 3 (numbers), Step 7 (Growth: averages mislead).

### 7. Scale what you have first
- **Rule:** find the bottleneck by measurement, then push the current design to its economic
  limit: API threads and instances, then indexes, queries, read replicas, partitioning,
  sharding. Re-architect only when that stops paying.
- **In practice:** per-component latency breakdown first; the API is rarely the culprit.
- **Red flag:** "move to microservices" as the answer to one slow query.
- **Book:** Step 7 (Growth: scale-to-limits, database ladder).

### 8. Evolution, not revolution
- **Rule:** change the architecture in small, reversible steps driven by real signals. A
  rewrite in new technology is almost never the answer.
- **In practice:** propose the smallest next step and the trigger for the one after it.
- **Red flag:** "let's rebuild it properly"; parallel big-bang migrations.
- **Book:** Step 4 (modularise legacy), Step 7, Epilogue lessons.

### 9. Clean module boundaries inside one process
- **Rule:** modules call each other through public APIs (in-process facades) or events; never
  through the application's own HTTP endpoints. Each module owns its data (schema and
  connection string per module) from day one.
- **In practice:** declare modules in `.pragmatic-arch.json` and enforce them with
  architecture tests in CI.
- **Red flag:** imports of another module's internals; SQL joins across module schemas.
- **Book:** Step 4 (modular monolith), Step 7 (Stage 1 structure).

### 10. Decisions are recorded, immutable, and travel with the change
- **Rule:** every architectural decision, small or large, becomes a numbered ADR with the
  problem, the decision, pros and cons, and the alternatives rejected. Never edit a past
  record; supersede it. Commit the ADR with the change it describes.
- **In practice:** `pa adr new` for each decision; `pa adr lint` in CI.
- **Red flag:** infrastructure in the repo that no ADR explains; edited old ADRs.
- **Book:** Step 7 (Architecture Decision Log).

### 11. Practices fit the people
- **Rule:** choose release, testing and delivery practices from team skills (competency
  matrix), infrastructure ownership, compliance and risk appetite. Continuous deployment,
  canary releases, trunk-based development or any pattern are options, not obligations.
- **In practice:** eliminate options the team cannot run safely yet and name the trigger
  that would unlock them.
- **Red flag:** canary releases for a team with no infrastructure experience and one instance.
- **Book:** Step 3 (competency matrix), Step 5 (pragmatic release choice).

### 12. Quality and money are first-class
- **Rule:** tests and security are designed in from the start (shift-left, scanning in CI,
  periodic penetration tests), and every proposal states its measurable benefit and its cost,
  spending as if it were your own money.
- **In practice:** each recommendation lists benefit, cost and how success will be measured.
- **Red flag:** "we'll add tests later"; no dependency or secret scanning; open-ended cloud
  spend with no budget alert.
- **Book:** Step 6, Step 8, Epilogue lessons.

## How to apply them in a review

For each proposal, answer in one line each: which drivers justify it (1), is it the simplest
option (2, 4, 5), what it does to the other drivers (3), which numbers back it (6, 7), how it
can be rolled out incrementally (8), whether boundaries stay clean (9), which ADR records it
(10), whether the team can run it (11), and what it costs and protects (12). A proposal that
fails any line gets a "simplify" or "defer" verdict with the trigger that would justify it.
