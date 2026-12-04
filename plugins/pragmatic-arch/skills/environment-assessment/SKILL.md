---
name: environment-assessment
description: "Use when the user describes who builds and runs the system: team size or skills, ops/platform team, existing cloud or on-prem setup, budget, deadline, regulated industry or data residency, or asks 'what can our team realistically run?'."
user-invocable: false
---

# Environment assessment (book Step 3)

Goal: before choosing a deployment or release strategy, map everything around the domain
that constrains it: what to build, how decisions get made, team strengths and weaknesses,
other teams, the infrastructure team, existing infrastructure, the numbers, budget, deadline
and expectations (including regulation). The result is `environment.md` with one
`environment` block that Steps 4-7 read.

## Hard rules

1. **Import before asking.** Read the Step 2 case profile (`docs/architecture/domain/`),
   `drivers.md` and any existing `environment.md`. Never re-ask SLA, users, budget or deadline
   that are already recorded; confirm them instead.
2. **Use the book's questionnaire**: 10 core questions plus 5 extras. Record every answer with
   source, date and confidence, and tag its implication as a driver type (FR, QA, TC, BC), a
   risk or an opportunity.
3. **Competency matrix with the whole team**, never rated by one person (guesswork, and it can
   offend). Rate each person per technology as expert, OK or no idea. Total = expert + OK; a
   technology is a viable direction only when its total is more than half the team. Otherwise
   avoid it, train for it or hire for it.
4. **Classify the infrastructure setup**: an infra team with deep expertise, one with limited
   expertise, or none. Apply that setup's stance (references) and write `deep`, `limited` or
   `none` into the block.
5. **Organisation-wide infrastructure is close to fixed** (cloud, version control,
   observability, identity, CI/CD). Follow the majority practice; change it only through a
   measurable proposal. Other teams' habits are input, not an oracle.
6. **Every number from the calculators**: SLA to downtime, composite SLA, RPS average and peak
   with the 3x check, storage worst case, cost share of a new component (skill
   `capacity-and-sla`). Never estimate in your head.
7. **Target markets set obligations**: privacy law, sector rules, data residency. A market
   that requires local hosting forces a cloud-agnostic design; find that out now, not after
   launch.
8. **Deadline sets the mode.** A 3-4 week MVP rules out microservices, streaming, caching and
   orchestration; a disposable "temporary solution" is allowed only with explicit stakeholder
   approval. A one-year horizon still starts simple: critical features first, and scope is cut
   rather than the release moved.
9. **Repeat at every evolution stage** (Step 7): new numbers and a new team change the answers.

## Procedure

1. **Load** case profile, drivers, previous `environment.md`; list what is already known.
2. **Brownfield pre-fill**: derive existing infrastructure, CI/CD, cloud SDKs, observability and
   deployables from the repo (`pa scan deployment release holism`, or the
   `environment-scout` agent when the `environment` command launches it). Present findings as
   drafts to confirm, never as facts.
3. **Interview** with the questionnaire, one theme per turn, following the branches
   (infrastructure setup → its follow-ups; deadline mode → its follow-ups).
4. **Competency workshop**: propose the technology rows from the drivers and the repo, have the
   team rate themselves, compute totals, mark viable directions.
5. **Infrastructure engagement**: classify the setup; list what is mandated versus free; book
   shared infrastructure changes now if you depend on them (slow approvals eat timelines).
6. **Numbers**: run the calculators for downtime, composite SLA, RPS (average, peak, 3x),
   storage and cost; paste each command next to its result in `environment.md`.
7. **Budget**: fixed or flexible, company type, current monthly running cost; judge every new
   component by its share of running cost (100% means think for days, 0.1% means add it).
8. **Deadline**: MVP in weeks or a release in a year; temporary-solution agreement if needed.
9. **Expectations**: per group (customers, stakeholders, managers, product, engineers) and per
   region; derive regulatory, hosting and portability requirements.
10. **Write**, once the user agrees, `environment.md` with the implications table and the
    block; hand the implications to Step 4 (re-classify into drivers, pick key drivers) and
    Step 5 (time zones, skills).

## CLI calls

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan deployment release holism --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.5
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla composite --expr "serial(99.95, 99.99, 99.9)"
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 6000 --requests-per-user 40 --per day --active-hours 14 --peak-share 0.3 --peak-hours 1
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity storage --users 24000 --items-per-user 1 --max-item-bytes 5000000 --cost-per-gb-month 0.02
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 400 --running-monthly 1200
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey --path .
```

`--peak-share 0.3 --peak-hours 1` means 30% of a day's requests arrive in the busiest hour
(an assumption to confirm with metrics); see skill `capacity-and-sla`.

## Artifact: `docs/architecture/environment.md`

Sections: summary; questionnaire answers (question, answer, source, confidence, implication,
driver type); competency matrix; infrastructure setup and mandates; numbers with the commands
that produced them; budget; deadline; expectations and regulation; implications for Steps 4-5;
open questions. One block (template in `environment-template.md`):

````markdown
```pragmatic-arch environment
{"team_size": 6, "competency": {"python": {"expert": 2, "ok": 3, "no_idea": 1},
 "kubernetes": {"expert": 0, "ok": 1, "no_idea": 5}}, "infra_team": "none", "sla": 99.5,
 "rps_avg": 4.8, "rps_peak": 20, "budget_monthly": 3000, "deadline_weeks": 10,
 "time_zones": 1, "regulation": ["GDPR"]}
```
````

`rps_peak` is the busiest-window rate from `capacity rps`, not the 3x validation figure.

## Read when…

- `${CLAUDE_SKILL_DIR}/references/questionnaire.md`: running the interview; the 10 core and 5
  extra questions with follow-ups and branches.
- `${CLAUDE_SKILL_DIR}/references/competency-matrix.md`: preparing or scoring the team
  workshop; the majority rule and how results feed later steps.
- `${CLAUDE_SKILL_DIR}/references/infra-teams.md`: classifying the infrastructure setup,
  organisation-wide infrastructure, reusing versus introducing infrastructure.
- `${CLAUDE_SKILL_DIR}/references/budget-deadline.md`: budget posture, company types, judging
  component cost, deadline modes and temporary solutions.
- `${CLAUDE_SKILL_DIR}/references/expectations-compliance.md`: expectation groups, target
  regions and their obligations.
- `${CLAUDE_SKILL_DIR}/references/environment-template.md`: writing `environment.md` and its
  block.
- Formulas and calculator usage: skill `capacity-and-sla`.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
