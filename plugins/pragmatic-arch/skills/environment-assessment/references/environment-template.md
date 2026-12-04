# `docs/architecture/environment.md` template

Rules for the file:
- Exactly one `pragmatic-arch environment` block; every required key present (use `null`
  for an unknown scalar, `[]` for an empty list, and say why in the prose).
- Every number has the calculator command that produced it next to it.
- Rewrite the block and the prose together when facts change; date each assessment.

## Template

````markdown
# Environment: GymSlot

Assessed: 2026-03-02 (assessment 1) · Participants: whole team, CEO, product lead
Imports: case profile (docs/architecture/domain/case-profile.md), drivers.md

## Summary
Six developers, no infrastructure team, no existing infrastructure, EU only, 99.5% target,
about 4.8 RPS on average and 20 RPS at the evening peak, 3,000 per month running-cost cap,
ten weeks to the first gyms.

## Questionnaire
| # | Question | Answer | Source | Confidence | Implication | Type |
|---|---|---|---|---|---|---|
| 1 | What to build | web app for members (mobile-first), desk app for staff, backend | gym visits | confirmed | PWA plus one backend | FR |
| 2 | Decisions | CEO approves spend above 500 per month | CEO | confirmed | infra changes need one approval | BC |
| 3 | Team | see competency matrix | workshop | confirmed | Python, PostgreSQL viable; Kubernetes not | TC |
| 4 | Other teams | none | CTO | confirmed | no standards to inherit | TC |
| 5 | Infra teams | none | CTO | confirmed | team owns all infrastructure | TC |
| 6 | Existing infra | none | CTO | confirmed | pick managed services | TC |
| 7 | Numbers | 4 gyms, 6,000 DAU, 40 requests/member/day, 07:00-21:00 | product | estimate | see Numbers | QA |
| 8 | Budget | 3,000 per month, fixed | CFO | confirmed | judge components by cost share | BC |
| 9 | Deadline | 10 weeks | CEO | confirmed | MVP mode, no temporary solution | BC |
| 10 | Expectations | EU members, 50 licences in year one | CEO | confirmed | GDPR; multi-tenancy | BC |
| E1 | Sensitive data | names, emails, payment tokens | product | confirmed | encryption at rest; log hygiene | QA |

## Competency matrix (2026-03-02)
| Competency | A | B | C | D | E | F | Total | Viable |
|---|---|---|---|---|---|---|---|---|
| Python | expert | expert | OK | OK | OK | no idea | 5 | yes |
| PostgreSQL | expert | OK | OK | OK | OK | no idea | 5 | yes |
| Kubernetes | OK | no idea | no idea | no idea | no idea | no idea | 1 | no |
| Microservices | OK | no idea | no idea | no idea | no idea | no idea | 1 | no |
| Message brokers | no idea | no idea | OK | no idea | no idea | no idea | 1 | no |

## Infrastructure
Setup: none. Mandates: none. We own: hosting, CI/CD, observability, backups.
Standards we will document: resource naming, pipeline layout.

## Numbers
| Figure | Value | Command |
|---|---|---|
| Downtime allowed at 99.5% | per year / month / week / day | `sla downtime --availability 99.5` |
| Composite availability of the request path | computed | `sla composite --expr "serial(99.95, 99.99, 99.9)"` |
| RPS average / peak / 3x check | 4.76 / 20 / 14.29 | `capacity rps --users 6000 --requests-per-user 40 --per day --active-hours 14 --peak-share 0.3 --peak-hours 1` |
| Storage, worst case | profile photos | `capacity storage --users 24000 --items-per-user 1 --max-item-bytes 5000000 --cost-per-gb-month 0.02` |

## Budget and deadline
Fixed 3,000 per month; startup. MVP in 10 weeks; scope-cut list: waitlist, reports.

## Expectations and regulation
EEA only: GDPR (consent, access, erasure). No sector regulation.

## Implications for later steps
- Step 4: one team, no distributed-systems skills, no infra team, short deadline: strong
  counter-forces to distribution.
- Step 5: one time zone with a nightly window; no canary skills; 99.5% budget.
- Step 6: load target from the peak with headroom; GDPR erasure path in critical tests.

## Open questions
| Question | Owner | Due |
|---|---|---|
| Share of daily traffic in the busiest hour (assumed 30%) | product | first month of metrics |

```pragmatic-arch environment
{"team_size": 6,
 "competency": {"python": {"expert": 2, "ok": 3, "no_idea": 1},
                "postgresql": {"expert": 1, "ok": 4, "no_idea": 1},
                "kubernetes": {"expert": 0, "ok": 1, "no_idea": 5},
                "microservices": {"expert": 0, "ok": 1, "no_idea": 5},
                "brokers": {"expert": 0, "ok": 1, "no_idea": 5}},
 "infra_team": "none", "sla": 99.5, "rps_avg": 4.8, "rps_peak": 20,
 "budget_monthly": 3000, "deadline_weeks": 10, "time_zones": 1, "regulation": ["GDPR"]}
```
````

## Key notes

| Key | How to fill it |
|---|---|
| `team_size` | people who build the product (not stakeholders) |
| `competency` | head counts per row of the matrix; always include `microservices` and `brokers` rows (any name containing microservice, broker, kafka, rabbit, messaging or event counts): Step 4 reads them for MM4 and RG7 |
| `infra_team` | `deep`, `limited` or `none` (see `infra-teams.md`) |
| `sla` | percent, the agreed target (not the provider's figure) |
| `rps_avg`, `rps_peak` | calculator output; peak is the busiest window, not the 3x check |
| `budget_monthly` | running-cost ceiling per month; `null` if only a total budget exists (state it in prose) |
| `deadline_weeks` | weeks from the assessment date to the first release |
| `time_zones` | distinct time zones with active users |
| `regulation` | short names, one per regime |
