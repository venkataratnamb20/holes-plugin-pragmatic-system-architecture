# Step guide: inputs, done-when, hand-offs, loops

Commands in this file are written without the launcher prefix; run them through the
launcher exactly as the CLI calls in this skill's SKILL.md show.
Paths are relative to `docs/architecture/` unless they start with the repo root.

## Step 1: Understand the architecture (drivers)
- **Purpose:** turn wishes into an inventory of functional requirements, business constraints,
  technical constraints and quality attributes, each concrete and, where possible, measurable;
  split the problem into the key areas (business, infrastructure, deployment, solution,
  testing, release, teams, plus security).
- **Consumes:** stakeholder statements, PRDs, the Step 2 case profile if it already exists.
- **Produces:** `drivers.md` with the `drivers` block; `tradeoffs.md` when a driver changes.
- **Done when:** every quality attribute has a number, a unit and a condition; every
  constraint has a sub-type; key drivers are marked; `pa drivers lint` passes.
- **Hands to:** every ADR (driver ids), Steps 4-5 (key drivers), Step 6 (pass criteria).

## Step 2: Discover the business domain
- **Purpose:** learn the key processes and their interactions (Event Storming, Domain
  Storytelling), then split the domain into subdomains and bounded contexts and draw the
  context map.
- **Consumes:** kickoff notes; the case profile (domain, processes, customers, scale, SLA,
  budget, deadline, teams, infrastructure).
- **Produces:** `domain/case-profile.md`, `*.board.md`, `*.story.md`, `domain/context-map.json`
  (the `domain` shape) and its rendered `context-map.md`.
- **Done when:** every kickoff process is covered by a board lane or story; each context has
  a subdomain classification and a complexity (`crud`, `complicated`, `complex`);
  `pa board lint` and `pa context-map validate` pass.
- **Hands to:** Step 3 (case profile, so it does not re-ask), Step 4 (contexts become modules,
  map relations become allowed dependencies and the communication matrix), Step 6 (critical
  processes), Step 7 (context complexity picks the code pattern), Step 8 (core areas first).

## Step 3: Recognise the environment
- **Purpose:** map everything that is not the domain: what to build, how decisions are made,
  team strengths, other teams, infra team type, existing infrastructure, numbers, budget,
  deadline, expectations and regulation.
- **Consumes:** the case profile from Step 2; the drivers.
- **Produces:** `environment.md` with the `environment` block (competency matrix, infra-team
  type, SLA, RPS average and peak, monthly budget, deadline, time zones, regulation).
- **Done when:** the 10 core questions are answered or marked unknown with an owner; the
  competency matrix was rated by the whole team; every number was computed with `pa sla`,
  `pa capacity` or `pa economics`.
- **Hands to:** Step 4 (team skills, infra ownership, numbers, budget, deadline feed the
  deployment matrices), Step 5 (downtime budget, time zones, skills eliminate release
  options), Step 6 (load targets), Step 7 (baseline numbers for the next stage).

## Step 4: Choose the deployment strategy
- **Purpose:** one deployment unit or several; module boundaries; commands, queries and events;
  sync vs async; reliability patterns where needed.
- **Consumes:** `drivers`, `domain` and `environment` blocks (`pa decide deployment --from-docs`).
- **Produces:** an ADR and `deployment.md` with the `deployment` block (verdict, instance count,
  communication matrix, revisit triggers); modules in `.pragmatic-arch.json`.
- **Done when:** the verdict names the factors present and absent, the counter-forces, and
  the revisit triggers with thresholds; the ADR is committed.
- **Hands to:** Step 5 (instance count rules rolling in or out), Step 6 (communication matrix
  drives integration and contract tests), Step 7 (revisit triggers become stage triggers).

## Step 5: Define the release strategy
- **Purpose:** how new versions reach users: basic, blue-green, canary or rolling; continuous
  delivery vs deployment; backward-compatible database changes; short-lived branches;
  post-mortems.
- **Consumes:** `environment` (SLA, time zones, skills, infra team) and `deployment`
  (instances) blocks (`pa decide release`, `pa sla budget`).
- **Produces:** an ADR and `release.md` with the `release` block (strategy, automation,
  cadence, database compatibility policy), including the pipeline's security scanning.
- **Done when:** the chosen strategy fits the downtime budget, the evolution path names its
  trigger (for example basic now, blue-green after the MVP), and the ADR is committed.
- **Hands to:** Step 6 (load-test cadence, smoke tests of production candidates), Step 7.

## Step 6: Focus on testing
- **Purpose:** decide what is tested at which level and the test shape (pyramid, diamond,
  inverted) per module; E2E only as smoke tests of critical processes; load, stress and
  penetration testing cadence.
- **Consumes:** `domain` (critical processes, context complexity), `deployment`
  (communication), `release` (cadence, automation), `environment` (RPS for load targets).
- **Produces:** `testing.md` with the `testing` block (critical processes, target shape,
  deferred tests, pentest cadence in months).
- **Done when:** the critical-process register is agreed with the business; deferred tests
  are listed (they go to the tech-debt register); a load-test target exists if traffic
  warrants it.
- **Hands to:** Step 7 (stage evidence), Step 8 (pentest cadence), tech-debt register.

## Step 7: Evolve the architecture
- **Purpose:** keep the architecture in step with the business through four stages:
  simplicity, maintainability, growth, complexity. Each stage records what changed (with
  numbers), re-plots performance, complexity and maintainability, picks the focus driver,
  lists problems by area, and records decisions.
- **Consumes:** everything above plus `pa stage` and, on brownfield, `pa review`.
- **Produces:** `evolution.md` with the `stage` block; ADRs for every decision.
- **Done when:** the stage verdict states its confidence and evidence, and the smallest next
  step plus the trigger for the one after it are written down.
- **Hands to:** back into Steps 1-4 (see Loops).

## Step 8: Security
- **Purpose:** check the common vulnerabilities in new and legacy systems (IDOR, DoS exposure,
  needless public endpoints, file paths in download parameters, unencrypted sensitive data,
  sensitive data in logs, supply chain, XSS, SQL injection, infrastructure misconfiguration,
  exposed passwords and password storage).
- **Consumes:** contexts (which data matters most), release pipeline (scanning), testing
  (pentest cadence).
- **Produces:** `security.md` (findings with scenario, cause, prevention, misconception).
- **Done when:** scanner findings are verified by hand and each has an owner or a recorded
  acceptance. Security tooling in CI is never deferred, even in an MVP.

## Extras
- **Engineering practices:** DORA-style delivery metrics, vertical slices, developer carousels,
  a tech-debt register with a budget (`tech-debt.md`).
- **Katas:** practice the whole method on a case (`/pragmatic-arch:kata`).

## Loops and their triggers

| Trigger (measured) | Re-run | What changes |
|---|---|---|
| Users, RPS or infra spend moved materially since the last stage record | Step 3, then Step 7 | `environment` numbers; new stage record |
| Team grows (merge conflicts in one project, a second team forms) | Steps 3 and 4 | competency matrix; module ownership; maybe a new unit |
| One module carries a large traffic share or redeploys many times a day | Step 4 (and `capacity-and-sla` P&L) | extraction of that one module, new ADR |
| A module's rules explode (regulation, many invariants) | Step 2 (contexts), Step 7 Stage 4 | context split or domain model redesign |
| Release pain (failed deploys, off-hours work, downtime budget burned) | Step 5 | strategy upgrade along the recorded path |
| New region or regulation | Steps 3 and 8 | `regulation` list; compliance controls |

React at the first rise in problems, not at the spike: a stage change that is noticed early is
a small step; one noticed late becomes a rescue.

## Greenfield vs brownfield at a glance

| | Greenfield | Brownfield |
|---|---|---|
| First action | `pa adr init`, then Step 1 | `pa review --out docs/architecture/review` |
| Evidence | interviews, workshops, calculators | analyzers, git history, interviews |
| Step 7 means | setting up Stage 1 (simplicity) | locating the current stage, smallest next step |
| Typical first ADRs | record decisions, single unit, schema per module | the next decision being made; one ADR per undocumented component when it is next changed (plugin practice) |
