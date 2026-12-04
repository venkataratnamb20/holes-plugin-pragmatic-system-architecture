# Scoring matrices A, B and C and the verdict

What is the book's and what the plugin adds, side by side. When you quote anything from a
"plugin default" row, say so in the answer and in the ADR.

## Provenance at a glance

| Element | Source |
|---|---|
| The six factors (MS1–MS6) and their examples | book |
| "At least two factors present → moving to microservices often pays off" | book |
| Start with one unit, extract part by part, decide with numbers and P&L | book |
| Counter-forces MM1–MM5 and MM7 (modular-monolith heuristics; MM7 capped budget from the running case) | book |
| MM4's cut-off: fewer than half the team OK on microservices and brokers | plugin default (`decide` prints "book; threshold plugin default") |
| MM6 short deadline (3 months or less), the force and its cut-off | plugin default |
| Heavy-operation exception | book |
| Readiness gates RG1–RG6, RG8 | book prerequisites, turned into pass/fail checks by the plugin |
| RG7 "at least 50% of the team OK or better on distribution topics" | plugin default |
| 0/1/2 scoring rubric and "score 2 when ..." thresholds | plugin default |
| The four verdict names and their decision logic | plugin default |
| Extraction-candidate ranking | plugin default |

## Matrix A — microservice drivers (book factors)

Score: 0 = absent, 1 = indirect evidence, 2 = measured evidence (scale: plugin default).

| ID | Factor | Evidence | Score 2 when (plugin default) | Scope |
|---|---|---|---|---|
| MS1 | Known numbers | documented users, RPS, legacy usage | measured production or legacy load (e.g. about 1M customers) | system |
| MS2 | Going off the scale | cost curve, replicas of the whole unit | whole-unit scaling cost exceeds the estimated extraction cost | system / module |
| MS3 | Change frequency | commits per module over 90 days | at least 2× the median module, and unchanged modules ship with it every release | module |
| MS4 | High usage of one module | per-route RPS or APM share | at least 50% of traffic, or at least 3× its fair share | module |
| MS5 | Different security needs | data classification, compliance scope | one module sits in a stricter tier (card data, health data) than the rest | module |
| MS6 | Number of teams | CODEOWNERS, org chart | 2 or more teams, or coordination pain on one codebase | system |

**Book rule:** count the factors present with real evidence (score ≥ 1). Two or more →
extraction may pay off. The book's own illustration of change frequency: a release that keeps
shipping 2 changed modules together with 6 untouched ones.

## Matrix B — counter-forces toward one unit

Same 0/1/2 scale.

| ID | Counter-force | Score 2 when (plugin default unless marked) |
|---|---|---|
| MM1 | Many unknowns, volatile requirements | discovery still open, pivots expected (book) |
| MM2 | Average numbers | up to about a dozen thousand users, short operations, no heavy-operation exception (book) |
| MM3 | Single team | one team of about 5 (book) |
| MM4 | No distributed-systems experience | skill-matrix total for microservices and brokers below 50% of the team (force: book; cut-off: plugin default) |
| MM5 | Full infrastructure responsibility, or no infrastructure yet | no platform/infra team (book, Step 3 types) |
| MM6 | Short deadline | 3 months or less (force and cut-off: plugin default) |
| MM7 | Hard budget cap | fixed cap stated by the business (book case: $500k) |

## Heavy-operation exception

Few users, but each operation is long and heavy. The book's example: about 1,000 devices,
several syncs a day, up to 15 minutes and 5–50 GB per device. Plugin arithmetic for
context: at 3 syncs a day that is 15–150 TB moved daily and about 31 concurrent syncs on
average (1,000 × 3 × 15 ÷ 1,440), with higher peaks. When it applies, MM2 cannot score 2
and the verdict text must mention it.

## Matrix C — readiness gates (pass / fail)

| ID | Gate | How to check |
|---|---|---|
| RG1 | Observability: central logs, metrics, traces, correlation ids | OpenTelemetry/Prometheus/APM config; `traceparent` propagation |
| RG2 | Retry, timeout and partition plan for every sync call | client config, runbook |
| RG3 | Broker with 3 instances (2 is basic redundancy; 3 survives maintenance plus a failure) | broker manifests |
| RG4 | Outbox, inbox and DLQ in place | `scan messaging` metrics `outbox_present`, `inbox_present`; no `MSG-NO-DLQ` |
| RG5 | API gateway with more than one instance | gateway manifests |
| RG6 | Database replica, no single-point-of-failure instance | DB topology; no `DEP-SINGLE-REPLICA` |
| RG7 | At least 50% of the team OK or better on microservices and brokers (plugin default) | skill matrix |
| RG8 | Someone owns the infrastructure (platform team or managed services) | environment block `infra_team` |

Readiness = passed gates ÷ 8 (answers JSON key: `readiness`; unanswered gates fail).

## Verdict logic (plugin default, encoding the book's default and rule)

1. Factors present < 2 → **`single-unit`**. Every absent factor becomes a revisit trigger.
2. Factors present ≥ 2 and (3 or more counter-forces score 2, or readiness < 50%) →
   **`monolith-prepare-to-extract`**: stay one unit, prepare per the book (clean module
   APIs, schema per module, external broker inside the monolith once its triggers appear,
   outbox/inbox, gateway), schedule a re-review.
3. Factors present ≥ 2 and readiness ≥ 75% → **`extract-triggering-modules`**: extract
   only the modules that triggered the factors, one at a time (the hybrid the book builds in
   Step 7).
4. **`microservices`** from the start only if MS1 = 2, MS6 = 2, at least 4 factors present
   and every gate passes. Even then, warn that early boundaries will move a lot in the first
   weeks and months.

Between 50% and 75% readiness with factors present: treat as rule 2 and list the failing
gates as the preparation plan.

## Extraction candidates (plugin default)

Per module: sum of its module-scope factor scores (MS2–MS5) minus the number of modules it is
chatty with (`modules[].chatty_with` in the answers). Chatty pairs should be merged, not split
(book). Rank
descending; show the top three with evidence. A module only qualifies when it already talks
to others through public APIs or messages (otherwise price the refactor into the P&L).

## Worked case (book)

Private-clinic SaaS: 5 contexts plus registration/login, 3–5 clinics, 1,000–1,500 patients,
99.5% SLA, responses under 1 s, team of 5 new to distributed systems (microservices and
brokers 2/5), no infrastructure, budget cap, 2-month deadline.

- Factors present: 0 of 6. Counter-forces: all of them (MM6 being the plugin's addition).
- Key drivers: Simplicity, Performance (no scaling concern at this load), Cost-efficiency,
  Availability (99.5% reachable with basic infrastructure).
- Verdict: one deployment unit (modular monolith), parts possibly extracted later.
- Later (Step 7): Patient Treatment carried about 40% of traffic and was redeployed several
  times a day → high usage plus change frequency = 2 factors → extracted alone, after a P&L.

## Questions that fill the matrices

- Users and tenants now and in 12 months? Legacy system with known heavy use?
- Peak and average RPS per module? Data volume, growth, duration of the heaviest operation?
- Cost of scaling the whole unit vs extracting the hotspot?
- How many teams now and planned? Merge conflicts? Can a team own a whole boundary?
- Which modules change most? How often does a release ship untouched modules?
- Does one area need stricter security that would be wasteful elsewhere?
- Skill matrix for distribution topics? Who runs brokers, gateways, orchestration?
- Is observability good enough to follow one request across services?
- Deadline, budget, SLA and response-time targets?
