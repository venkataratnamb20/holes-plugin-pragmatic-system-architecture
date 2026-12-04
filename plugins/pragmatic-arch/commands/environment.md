---
description: "Assess team, skills, infrastructure, SLA, traffic, budget and deadline; computes the numbers into environment.md."
argument-hint: "[optional notes]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Agent, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:environment — Step 3

Extra context from the user: $ARGUMENTS

Load skills `pragmatic-arch:environment-assessment` (questionnaire, team and infra-team types,
competency matrix and its majority rule) and `pragmatic-arch:capacity-and-sla` (every number).

## Inputs (pre-fill; ask only for gaps)
- `docs/architecture/domain/case-profile.md` and `context-map.json` — SLA, budget and deadline
  given during discovery are imported, not re-asked.
- `drivers` block in `docs/architecture/drivers.md` (availability, latency and other QA targets).
- An existing `environment` block in `docs/architecture/environment.md` — update it.

## Do
1. Brownfield (application code exists)? First launch agent `pragmatic-arch:environment-scout`
   **in the background** with: the absolute project root, the review JSON path if
   `docs/architecture/review/architecture-review.json` exists, and "draft the environment
   profile; everything you report is a draft". Interview meanwhile; merge its draft when it
   returns and ask the user to confirm every scout-derived value.
2. Interview with the skill's questionnaire, at most five questions per turn.
3. Compute; never estimate in your head. Typical calls (check flags with `--help`):
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users N --requests-per-user R --per day`
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability A`
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity storage --records-per-day N --bytes-per-record B --years Y`
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly C --running-monthly R`
   Report RPS as average, peak and the 3× check.
4. Write `docs/architecture/environment.md`: narrative plus ONE fenced `pragmatic-arch environment`
   block (`team_size`, `competency`, `infra_team` deep|limited|none, `sla`, `rps_avg`,
   `rps_peak`, `budget_monthly`, `deadline_weeks`, `time_zones`, `regulation`). Unknown →
   `null` plus an open question, never a guess.
5. A new fact that constrains the design (regulation, skill gap, fixed platform) is a driver:
   offer to add it through `/pragmatic-arch:drivers`.

## Done when
- The block is complete, or every `null` has an open question with an owner.
- Every number in the file came from a `pa` call shown in the conversation.
- Brownfield: the scout's draft is reconciled with the user's answers.

Next: /pragmatic-arch:deployment
