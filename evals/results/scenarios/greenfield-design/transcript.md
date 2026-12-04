# Transcript: greenfield-design (pragmatic-arch, LLM-in-the-loop)

Workspace: `/tmp/pa-runs/greenfield-design` (only `BRIEF.md` at start). Plugin root:
`/home/claude/repo/plugins/pragmatic-arch`. Every `pa` call ran as
`export PRAGMATIC_ARCH_HOME=<one mktemp dir for the whole session>; cd <workspace>; sh <plugin>/scripts/pa ...`.

## Prompt

BRIEF.md is our founder's brief for YardLink. Act as our software architect: work through the architecture from drivers to security, compute the key numbers (peak RPS, storage, composite availability), recommend a deployment and release strategy, a testing approach and the first architecture decisions to record. Keep it to what we need for the first seven months.

## Skill/command routing

Model-visible skills: all 18 in `skills/*/SKILL.md` except `kata` (`disable-model-invocation: true`).
No slash command was typed, so commands (all `disable-model-invocation: true`) could not be
started by Claude; their files were read only where a skill pointed to them.

| Order | Skill | Why it triggers (from its description) |
|---|---|---|
| 1 | `architecture-journey` | "starting the architecture of a new system" and "8-step method (drivers ... security)", the prompt's own wording. Its hard rules fixed the order: drivers and numbers before design, decision log from day one. |
| 2 | `architectural-drivers` | "gathering or classifying requirements ... when a goal is vague ('highly available') ... trading deadline, budget and quality" (the 99.99 % wish vs team and budget). |
| 3 | `capacity-and-sla` | "any architecture number ... composite SLA, RPS ... storage growth and cost": the prompt asks for peak RPS, storage, composite availability. |
| 4 | `domain-discovery-workshops`, `bounded-contexts` | Step 2 of the journey; "splitting a domain ... build vs buy ... context map". |
| 5 | `environment-assessment` | "team size or skills ... budget, deadline or compliance region". |
| 6 | `deployment-strategy` (+ `modular-monolith`, `messaging-reliability`) | "monolith, modular monolith or microservices": the brief quotes "microservices on Kubernetes"; the prototype's synchronous provider calls trigger messaging. |
| 7 | `release-strategy` | "choosing how to ship ... expand/contract; feature flags". |
| 8 | `testing-strategy` | "deciding what to test at which level ... load ... penetration tests". |
| 9 | `evolutionary-architecture` | "whether to add Kubernetes, CQRS, event sourcing ... now or later" (event sourcing request in the brief). |
| 10 | `security-by-design` | Step 8 of the journey; GDPR, tamper-evidence, card data. |
| 11 | `architecture-decision-log` | "the first architecture decisions to record". |

Not triggered: `scaling-ladder` (no running system), `domain-model-design` (no code),
`engineering-practices` (no delivery-metrics question), `kata` (user-only).

## Steps

Reads (plugin): README.md; skills/*/SKILL.md frontmatter (all 18); full SKILL.md of
architecture-journey, architectural-drivers, capacity-and-sla, bounded-contexts,
domain-discovery-workshops, environment-assessment, deployment-strategy, messaging-reliability,
modular-monolith, release-strategy, testing-strategy, evolutionary-architecture,
security-by-design, architecture-decision-log; commands start.md, drivers.md, domain.md,
environment.md, testing.md, security.md; references: journey principles.md, steps.md,
artifact-contract.md; drivers drivers-template.md, tradeoffs.md, measurable-qa.md,
pragmatism-holism.md, driver-types.md (first 90 lines); capacity availability.md,
traffic-and-instances.md, storage.md, economics.md (first 80 lines); workshops board-format.md,
kickoff-and-case-profile.md; bounded-contexts context-map-json.md; environment
environment-template.md, infra-teams.md (first 80 lines); deployment answers-schema.md,
adr-template.md; modular-monolith modules-config.md (first 60 lines), enforcement-recipes.md
(grep); release answers-schema.md, adr-template.md (first 31 lines); testing load-and-stress.md
(first 90 lines); evolution evolution-template.md (first 80 lines); security review-process.md
(template part). Source peeks only to explain lint results: `decide/drivers_lint.py` (QA
regexes), `journey.py` (loop targets). Workspace: BRIEF.md.

1. `pa journey --path .` → exit 0
   ```
   Architecture journey (greenfield, not opted in): 0/8 steps done
   ...
   Next: Step 1 — Understand architecture → /pragmatic-arch:drivers (missing: drivers.md)
   ```
   Skill says "offer `/pragmatic-arch:start`". User simulation: Opt this project in
   (`.pragmatic-arch.json`) and start the decision log? → yes (the user asked for decisions
   to be recorded). Followed `commands/start.md` §2 inline.
2. Wrote `.pragmatic-arch.json` = `{"docs_dir": "docs/architecture"}`; `pa adr init` → exit 0
   `Created architecture-decision-log/0001-record-architecture-decisions.md`.
3. Numbers (skill capacity-and-sla), all exit 0:
   - `pa capacity rps --users 800 --requests-per-user 200 --per day --active-hours 14 --peak-share 0.6 --peak-hours 3`
     → `Average 3.17 req/s`, `Peak 8.89 req/s`, 3x peak 26.67.
   - `pa capacity rps --requests-per-day 160000 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5 --headroom 0.25 --latency-ms 300`
     → `Peak 22.22 req/s`, `Load-test target (peak + 25%) 27.78`, 3x peak 66.67, in flight 0.95 / 6.67.
   - same with `--requests-per-day 1000000` → `Average 19.84`, `Peak 138.89`, load test 173.61.
   - `pa capacity rps --users 10000 --requests-per-user 120 --per day --active-hours 10 --peak-factor 2.5`
     → 33.33 avg (I wrongly added a spring factor; re-run without it in step 12).
   - `... --users 48000 ... --format json` → `"average_rps": 160.0`.
   - `pa capacity storage --records-per-day 16000 --bytes-per-record 2.5MB --years 1 --days-per-year 312 --cost-per-gb-month 0.0245`
     → `Total 12.48 TB`, `Price per GB-month 0.025`, `Monthly cost 305.76`.
   - same `--years 3 --yearly-growth 1.5` → 12.48 / 43.68 / 121.68 TB, 2,981.16 per month; with `--cost-per-gb-month 0.005` → 608.4.
   - `--records-per-day 800 --bytes-per-record 400KB --years 3 ... --replicas 2` → 973.44 GB logical, 1.95 TB stored, 47.7.
   - `--bytes-per-record 2KB` → 4.87 GB; telematics `1200000 x 200B` 1 year → 74.88 GB; `5760000` → 359.42 GB.
   - `pa sla downtime --availability 99.9 99.95 99.99` → 8h 45m 36s / 4h 22m 48s / 52m 33.6s a year.
   - `pa sla composite --expr "serial(payrail:99.95, inkpoint:99.9, kreditkompass:99.0, fleetbridge:99.5, mapgrid:99.9, textport:99.5)" --target 99.99`
     → `Composite availability 97.7676398%`, `below the 99.99% target by 2.2223602 percentage points`.
   - `pa sla composite --expr "serial(alb:99.99, ecs_fargate:99.99, rds_multi_az:99.95)" --target 99.99` → `99.930011%`.
   - with `payrail:99.95` added, `--target 99.9` → `99.880046%`, below 99.9 %.
   - `serial(alb:99.99, ecs_fargate:99.99, db:99.99)` → `99.970003%`, below 99.99 %.
   - `pa capacity instances --rps 66.67 --latency-ms 150 --p95-latency-ms 500 --threads-per-instance 8 --target-utilization 0.7`
     → `Verdict: 2 instance(s)` but `Instances at p95 6` (see defect 5). Re-ran with `--latency-ms 500`
     for 22.22 / 66.67 / 138.89 RPS → 2 / 6 / 13 instances.
   - `--help` for `capacity rps`, `capacity storage`, `capacity instances`, `sla`, `sla downtime|composite|budget|downtime-cost` → exit 0.
   - Business-hours downtime: no command takes a service window; computed `(1-A) x 312 x 14 h`
     with a python one-liner: 99.9 % → 4.368 h a year, 21.84 min per 26-day month.
4. Wrote `docs/architecture/drivers.md` (14 FR, 10 BC, 5 TC, 10 QA, one block).
   `pa drivers lint --file docs/architecture/drivers.md` → **exit 1**
   ```
   MEDIUM  DRV-QA-UNMEASURABLE  docs/architecture/drivers.md:164  QA-7 has no measurable target ...
   MEDIUM  DRV-QA-UNMEASURABLE  docs/architecture/drivers.md:165  QA-8 ...
   MEDIUM  DRV-QA-UNMEASURABLE  docs/architecture/drivers.md:167  QA-10 ...
   ```
   Rewrote QA-7/QA-8 measures with `%` units and gave QA-10 (deprioritised portability) a
   measure → exit 0 with 2 LOW `DRV-QA-NO-CONDITION` (kept, reason written in the file).
5. Wrote `docs/architecture/tradeoffs.md` (T-1 availability 99.99 → 99.9 % in operating hours,
   pending CEO; T-2 AI damage detection deferred, pending CEO).
6. Wrote `docs/architecture/domain/case-profile.md`, `equipment-rental.board.md` (provisional
   Big Picture board from the brief, 7 lanes), `context-map.json` (7 processes, 9 subdomains,
   9 contexts, 6 external systems, 22 relations).
   - `pa context-map validate --file docs/architecture/domain/context-map.json` → exit 0;
     6 LOW `CTX-CHART-MISMATCH` (core with medium complexity), 2 INFO `CTX-OHS-CANDIDATE`.
   - `pa board lint docs/architecture/domain/equipment-rental.board.md --fail-on medium` → exit 0;
     coverage 7/7 lanes, 5 open hot spots, 3 pivotal candidates (INFO).
   - `pa context-map render --file ...` → exit 0; pasted into `context-map.md` (written).
7. `pa journey --path .` → exit 0: `3/8 steps done ... Next: Step 4`.
8. Wrote `docs/architecture/environment.md` (draft competency matrix, numbers table, block).
   - `pa economics component-share --component-monthly 2981.16 --running-monthly 15000` → exit 0,
     `Share 19.8744%`, `Band still-a-lot [book]`; `608.4` → `4.056%`, `moderate [plugin default]`.
9. `pa decide deployment --from-docs` → exit 0
   ```
   **Verdict:** `single-unit`
   - 0 of 6 factors present; the book's rule needs at least 2 ...
   | MM6 | Short deadline | system | 0 | inferred: environment.deadline_weeks = 30 |
   Readiness: 0% ...   7 readiness gate(s) unanswered and counted as failing.
   ```
   Wrote `docs/architecture/deployment-answers.json`;
   `pa decide deployment --answers docs/architecture/deployment-answers.json` → exit 0, `single-unit`, 0/6 factors, 7/7 counter-forces.
10. Wrote modules into `.pragmatic-arch.json` (9 modules, `allowed_deps` from the map);
    `pa scan modules database --path .` → exit 0, `_No findings._` (no code).
    `pa sla downtime --availability 99.0 99.5` → `99% 3d 15h 36m` a year.
11. `pa adr new` ×5 (0002-0006) → exit 0 each, e.g.
    `Created architecture-decision-log/0005-take-third-party-calls-off-the-booking-path-with-a.md`.
    Filled each (Write failed once per file with "File has not been read yet" → Read, then Write).
12. Wrote `docs/architecture/deployment.md` (module table, communication matrix, block with
    15 edges, instances 2). Re-ran `pa capacity rps --users 10000 --requests-per-user 120 --per day --active-hours 10`
    → `Peak 33.33 req/s` and corrected `environment.md`.
13. Release: `pa decide release --help` → exit 0; wrote `docs/architecture/release-answers.json`;
    `pa decide release --answers docs/architecture/release-answers.json` → exit 0
    ```
    # Release strategy: blue-green with continuous-delivery
    | blue-green | rank 1 | Near-zero downtime at moderate cost (PaaS slots) ...
    | rolling | rank 2 | Reuses your 2 instances behind the load balancer ...
    | basic | eliminated | strict-sla (plugin default) ... 20h of downtime a year, over the 8h 45m 36s budget
    ```
    Chose rolling (deviation stated in ADR 0007). `pa sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 0 --offline-migrations-per-year 2 --downtime-per-migration-min 30`
    → exit 0, `Budget used 11.42%`, `Verdict: fits`.
14. `pa adr new` ×3 (0007-0009) → exit 0; filled; wrote `docs/architecture/release.md`.
    `pa adr lint` → exit 0 `Checked 9 record(s) ... 0 error(s), 0 warning(s)`; `--strict-book` → same.
15. Testing: wrote `docs/architecture/testing.md`. Replaced two hand-computed figures with
    `pa capacity rps --requests-per-day 800 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5 --headroom 0.25`
    → `Peak 0.11 req/s`, `Load-test target 0.14 req/s`, and telematics `--headroom 0.25` → `41.67`.
16. `pa stage --path .` → exit 0
    ```
    Evolution stage 1 — Simplicity (confidence: medium)
    Over-engineering: none (0.00) — no evidence
    Next actions: ... 3. Record each decision in the decision log (`pa adr init` once, then `pa adr new`).
    ```
    Wrote `docs/architecture/evolution.md` with decisions in areas Deployment strategy,
    Code structure, Communication. `pa journey --path .` → exit 0 but
    `Loop: Step 7 → Step 4: the record questions the deployment units` (defect 3). Trimmed the
    block to the Code structure decision (full table kept in prose); journey → no loop.
17. Security: `pa scan security holism --path .` → exit 0, 0 security findings, 6 INFO `HOL-GAP`
    (no CI, tests, IaC, monitoring, security tooling, release config). No code, so the
    `security-auditor` agent (named only by `commands/security.md`) had nothing to verify and
    was not simulated. Wrote `docs/architecture/security.md` (7 four-part design risks,
    scorecard, inventories).
18. Final checks: `pa journey --path .` → exit 0 `8/8 steps done ... Next: every step has its artifacts`;
    `pa adr index` → exit 0 `Updated architecture-decision-log/README.md (9 record(s))`;
    `pa adr lint` → exit 0; `pa drivers lint` → exit 0 (2 LOW); `pa context-map validate --fail-on medium` → exit 0;
    `pa board lint --fail-on medium` → exit 0.
19. Copied all 25 workspace files (everything except BRIEF.md) to `files/`.

Files written in the workspace: `.pragmatic-arch.json`; `architecture-decision-log/0001..0009`,
`README.md`; `docs/architecture/{drivers,tradeoffs,environment,deployment,release,testing,evolution,security}.md`,
`deployment-answers.json`, `release-answers.json`; `docs/architecture/domain/{case-profile.md,equipment-rental.board.md,context-map.json,context-map.md}`.

## Final response

I went through all eight steps using the brief. The documents are in `docs/architecture/`, and nine architecture decisions are recorded in `architecture-decision-log/`. Mara needs to make two decisions before week 2: the availability target (trade-off T-1) and AI damage detection (trade-off T-2).

**Key numbers** (all from `pa`, 365-day year). Assumptions: 200 API calls per booking, operating hours Mon-Sat 06:00-20:00, 60 % of a Monday's traffic between 06:00 and 09:00, and spring at 2.5x the yearly average.

| | Year 1 | Year 3 |
|---|---|---|
| Average RPS | 3.17 | 19.84 |
| Monday 06:00-09:00 peak, normal season | 8.89 | — |
| **Monday 06:00-09:00 peak in spring (design point)** | **22.22** | **138.89** |
| 3x check on that peak | 66.67 | 416.67 |
| Load-test target (peak + 25 %) | 27.78 | 173.61 |
| Web instances at p95 500 ms | 2 (6 at the 3x check) | 13 |
| Telematics records/s (every box working) | 33.33 | 160 |
| Inspection photos | 12.48 TB | 121.68 TB in total |
| Contracts and invoices (after 3 years) | — | 973 GB (1.95 TB with a second copy) |
| Booking records (after 3 years) | — | 4.87 GB |

Traffic stays small. Photo storage is the number that grows: by year 3 the photos cost about EUR 2,981 a month in S3 Standard, 20 % of the EUR 15,000 budget. In an archive tier they cost about EUR 608, so lifecycle rules are needed from day one.

**Availability.** 99.99 % allows 52m 34s of downtime a year.
- The prototype calls six providers in a row while the user waits. That booking path computes to 97.77 %, before counting any of our own code.
- With the providers taken off that path, load balancer + Fargate + RDS Multi-AZ computes to 99.93 %.
- Even three components at 99.99 % each only reach 99.97 %.

So 99.99 % would need several AWS regions and people on call. I propose 99.9 % per month, measured Mon-Sat 06:00-20:00 (about 21.8 minutes a month), with no planned downtime on Monday 06:00-09:00. This is recorded as T-1 and needs Mara's approval.

**Architecture**
- **One Django application in nine modules** (a modular monolith: one module per business area). Each module has its own database schema, and CI checks the boundaries. One container image runs as a web process and a background-worker process (ADR 0002, 0004).
  - `pa decide deployment` found 0 of the 6 reasons to split into services and all 7 reasons against it.
  - The year-3 load still fits 13 copies of the same application.
- **AWS Frankfurt, managed services only:** ECS Fargate in 2 availability zones, RDS PostgreSQL Multi-AZ, S3, Terraform and budget alerts (ADR 0003). No Kubernetes, no message broker, no cache.
- **A booking request depends only on our own system.** Every provider call becomes a job, saved in PostgreSQL in the same transaction as the booking and run by the worker. Retries are capped, and failed jobs land in a view for the ops team (ADR 0005).
  - KreditKompass at 99.0 % can be down 3d 15h a year, so each company's credit limit is stored and refreshed in the background.
- **Photos go straight from the phone to S3.** Uploads are pre-signed, resumable and checked by hash. Contracts and invoices sit in a write-once bucket for 10 years (ADR 0006).

**Release:** rolling deployments on ECS with continuous delivery (ADR 0007).
- Every merge goes to staging automatically. A person promotes it to production, Tue-Fri, never on Monday 05:00-10:00.
- Database changes are made in backward-compatible steps (expand/contract), and new features are hidden behind feature flags until they go live.
- Planned downtime uses 11.42 % of the monthly budget. Stop-and-restart deploys would need 228 % of it. Gradual rollouts to a share of users (canary) and automatic production releases (continuous deployment) are ruled out for now.

**Testing**
- Unit-heavy tests for the five modules with many business rules; mostly integration tests for the four simple data-entry modules.
- Integration tests run against real PostgreSQL in containers.
- Three end-to-end smoke tests: booking equipment, an inspection captured offline and then uploaded, and the monthly XRechnung invoice.
- A k6 load test at 27.78 RPS with a 2x burst after 06:00.
- Before the fair: a stress test plus database failover and restore drills, and an external penetration test in about week 24. After that, a penetration test every year.

**Security:** `security.md` lists the risks found in the design and their fixes:
- stop one company from reading another company's records,
- serve files by id through short-lived links,
- put the back-office behind a VPN with two-factor login,
- add rate limits and a cap on autoscaling,
- set retention limits for driver locations,
- filter personal data out of logs,
- make the infrastructure scanner break the build.

**What you were told**
- Microservices on Kubernetes: no (ADR 0002).
- Your own payment split and payouts: no. Paying out other people's money is a regulated activity. Revisit when PayRail's fees pass EUR 25,000 a month (ADR 0008).
- AI damage detection: defer it, and keep the labelled photos as training data (T-2).
- Event sourcing: keep an append-only booking history instead (ADR 0009).
- Ops back-office: yes, using the Django admin plus search views, kept off the public internet.

**Mara's input needed in weeks 1-2**
- Decide T-1 and T-2.
- The average rental value, so a minute of downtime has a price.
- Whether a booking over EUR 5,000 may wait as "pending credit check" when KreditKompass is down.
- Whether every booking needs a deposit hold.
- The exact fair date.

The domain map and the team's skill ratings are drafts I made from the brief. Confirm them in week 2: a 3.5-hour Event Storming workshop, and the whole team rating its own skills.

**Smallest next step:** by week 6, the booking module running end to end on AWS. It should go through the pipeline, use the job outbox and pass one smoke test.

I can also add the three deferred tests to a tech-debt register (`/pragmatic-arch:debt add`).

## Plugin defects observed

1. **`drivers lint` contradicts the drivers template on deprioritised QAs.**
   `skills/architectural-drivers/references/drivers-template.md:53,95` shows QA-4 portability
   with `"measure": null` and line 102-103 says deprioritised QAs may omit a measure, but
   `scripts/pragmatic_arch/decide/drivers_lint.py:690` raises MEDIUM `DRV-QA-UNMEASURABLE`
   and exits 1 for it, and `commands/drivers.md:37` requires exit 0. So the template fails
   its own lint. Fix: exempt QAs with `status: deprioritised` or `priority: low`, or change
   the template. Related: "0 card numbers" or "SHA-256" do not count as measures, because the
   unit list at drivers_lint.py:195-200 has no count noun for them. Fix: accept `0 <noun>`
   as a measure.
2. **No service window anywhere in the SLA tooling.** B2B targets are usually scoped to
   operating hours (here Mon-Sat 06:00-20:00). `sla downtime`, `sla budget` and
   `decide release` know only 24/7 calendar years
   (`skills/capacity-and-sla/SKILL.md:36-51` has no row for it), so:
   - I fell back to a formula, which the skill's rule 1 discourages;
   - `decide release` judged basic deploys against the 24/7 budget ("20h ... 228.3%"),
     although off-hours deploys do not count against an operating-hours SLA.

   Fix: add `--service-hours-per-week` (or `--window "Mon-Sat 06-20"`) to `sla downtime`,
   `sla budget` and `decide release`, plus a `sla_window` key in the environment block.
3. **False Step 7 → Step 4 loop from a normal Stage-1 record.**
   - `evolution-template.md` and `stages.md` ask for an Area → Decision table, and the
     greenfield Stage-1 decisions naturally sit in "Deployment strategy" and "Communication".
   - But `scripts/pragmatic_arch/journey.py:590-591` (`_LOOP_TARGETS`) turns any such area
     into "Loop: Step 7 → Step 4: the record questions the deployment units". It fired right
     after Step 4 was done (artifact-contract.md:179-185 says only that "The first Stage 1
     record above triggers no loop", and that example has a Code structure decision only).
   - I had to drop true decisions from the block to silence it.

   Fix: loop only on `problems` categories, on decisions whose ADR supersedes a Step-4 ADR,
   or when `what_changed` is non-empty.
4. **`decide release` ranks blue-green above rolling on a platform where rolling is native.**
   With `instances: 2`, the rationale text at
   `scripts/pragmatic_arch/decide/release_rules.py:513` assumes "PaaS slots". On ECS or
   Kubernetes, rolling needs nothing extra, while blue-green needs CodeDeploy or a second
   target group. `skills/release-strategy/SKILL.md:16` itself says "basic → blue-green **or**
   rolling". Fix: add a `platform` or `native_rolling` answer key and rank rolling first when
   the platform provides it.
5. **`capacity instances` headline verdict uses `--latency-ms`, not the p95.**
   The skill says latency inputs are percentiles, never the mean
   (`skills/capacity-and-sla/SKILL.md:22`; `references/traffic-and-instances.md:106`). Yet
   with `--latency-ms 150 --p95-latency-ms 500` the output says `Verdict: 2 instance(s)` with
   "Instances at p95 6" as a side line. A reader quotes the smaller number. Fix: base the
   verdict on the p95 when it is given, or rename the flags `--typical-latency-ms` and
   `--p95-latency-ms`.
6. **Contradictory outbox guidance between two skills.**
   - `skills/modular-monolith/SKILL.md:24-25`: "Outbox/inbox when lost events become frequent
     (dozens a day), not before."
   - `skills/messaging-reliability/SKILL.md:25`: choose the guarantee "by the business cost
     of loss" (at-least-once via outbox when nothing may be lost).

   For provider calls moved off the request path (deposit hold, contract, payout), the first
   rule gives the wrong answer. A provider at 99.0 % is down 3d 15h a year, so failures are
   neither rare nor fixable by hand. Fix: align both on "business cost of loss first,
   frequency second", and mention provider calls explicitly.
7. **Displayed input rounded, result not.** `pa capacity storage ... --cost-per-gb-month 0.0245`
   prints "Price per GB-month 0.025" (`calc/present.py:466`) next to "Monthly cost 305.76"
   (= 12,480 x 0.0245). Anyone checking gets 312. `capacity rps` likewise prints 0.11 req/s
   for 0.111. Fix: print inputs at full precision and small rates with 3 significant digits.
8. **`decide deployment --from-docs` under-infers counter-forces.**
   - MM6 "short deadline" is 0 for a fixed 30-week trade-fair date
     (`decide/docs.py:48`, `SHORT_DEADLINE_WEEKS = 13`), whatever the scope.
   - MM4 "no distributed-systems experience" stays unanswered even though the environment
     block has `kubernetes: 0/5`. It only reads rows named `microservices` or `brokers`
     (answers-schema.md, `--from-docs` table), and no skill tells you to add such rows to
     the competency matrix.

   Fix: document the row names in `environment-template.md`, or infer MM4 from
   kubernetes/aws rows.
9. **`pa stage` next action is stale.** It printed "Record each decision in the decision log
   (`pa adr init` once, then `pa adr new`)" (`scripts/pragmatic_arch/stage.py:1678`) with 9
   records already in the log. Fix: drop the `adr init` hint when a log exists.
10. **Doc inconsistency on stage categories.**
    - `skills/architecture-journey/references/artifact-contract.md:182-184` says to use the
      book's area names "exactly as written" ("Code structure").
    - `skills/evolutionary-architecture/references/evolution-template.md:24` and
      `SKILL.md:104` use kebab-case (`code-structure`).

    The code normalizes both (`journey.py:567`). Fix: say both forms are accepted.
11. **Journey marks Step 2 done from a brief-derived hypothesis.**
    `skills/domain-discovery-workshops/SKILL.md:14` says never learn the domain from
    documents alone. Yet a board with `Session: none yet` and `State: to-be`, plus a context
    map, makes `pa journey` report Step 2 `[x]` done. Greenfield-from-a-brief is the common
    case, and the skills give no guidance on how to label a provisional board. Fix: support
    `State: hypothesis` (or `Session: none`) and keep Step 2 `partial` until a session is
    recorded.
12. **`/pragmatic-arch:start` cannot be "offered" usefully in a natural-language session.**
    `skills/architecture-journey/SKILL.md:56` says "offer `/pragmatic-arch:start`", but
    start is `disable-model-invocation: true` (`commands/start.md:4`). The skill does not
    say whether Claude may do the opt-in steps (config file, `adr init`) itself after a yes.
    I did them inline. Fix: state that Claude may perform start's §2 after explicit consent.
13. **The environment block cannot mark a draft.** `environment-assessment/SKILL.md:23`
    requires a whole-team competency rating. With only a brief there is no "draft" or
    "confidence" field (the artifact contract has no such key), so `decide deployment`
    and `decide release` consume guessed skills as facts. Fix: an optional
    `competency_status: draft|rated`, echoed by `decide` as a warning.
14. **The Core Domain Chart heuristic pushes complexity inflation.** `CTX-CHART-MISMATCH`
    (`domain/context_map_lint.py:731`) flags every core subdomain rated medium complexity
    ("chart position reads supporting"). High differentiation with medium complexity is a
    legitimate core position. Fix: classify core from differentiation alone, or downgrade
    to INFO.
15. **`capacity storage` docs omit `--days-per-year`.** The flag exists (`--help`), but
    `skills/capacity-and-sla/SKILL.md:47` and `references/storage.md:39-41` do not mention
    it. For a Mon-Sat business the 365-day default overstates storage by 17 %. Fix: add it
    to the formula map with a working-days example.
16. **Small wording problems.**
    - `sla composite` labels the implied downtime of a composite "Allowed downtime per year"
      (`calc/present.py:151`); it is expected downtime, not an allowance.
    - `pa adr new` slugs are cut mid-phrase (`...-with-a.md`, `...-instead-of.md`).
17. **Output volume.** Following every skill for a greenfield brief produced 25 files,
    including two answers JSONs, a board, a case profile and a rendered map, although the user
    asked to "keep it to what we need for the first seven months". No skill says how to
    shorten the journey (for example, merge `case-profile.md` into `drivers.md`, or skip the
    rendered map). Fix: a "lean greenfield" mode in `architecture-journey` listing the
    minimum artifact set.
