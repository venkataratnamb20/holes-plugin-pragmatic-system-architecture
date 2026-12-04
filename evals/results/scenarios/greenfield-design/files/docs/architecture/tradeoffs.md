# Trade-off records: YardLink

Four bars: scope, deadline, infrastructure and team, quality. Each record names the bar that
absorbs a driver change. Records are appended, never rewritten.

## T-1. Availability: 99.99 % asked, 99.9 % in operating hours proposed

Date: 2026-12-04
Requested by: CEO (brief: "I want 99.99 % uptime")            Approved by: **pending CEO decision**

### Baseline
| Bar | Before |
|---|---|
| Scope | FR-1..FR-13 for the fair (FR-14 deferred, T-2) |
| Deadline | BC-1: live bookings at the fair in 7 months |
| Infrastructure / team | TC-2 AWS Frankfurt; BC-2 5 developers + DevOps 2 days a week; no on-call rota; TC-3 no Kubernetes experience |
| Quality | QA-1 as asked: 99.99 % |

### Change
QA-1 at 99.99 % around the clock allows 52m 33.6s of downtime a year and 4m 19.2s per 30-day
month (`pa sla downtime --availability 99.9 99.95 99.99`, 365-day convention).

### Numbers that decide it
| Path | Expression (`pa sla composite`) | Result |
|---|---|---|
| Prototype: all six providers called while the user waits | `serial(payrail:99.95, inkpoint:99.9, kreditkompass:99.0, fleetbridge:99.5, mapgrid:99.9, textport:99.5)` | 97.7676398 % (8d 3h 33m a year), already 2.22 points below target before our own code |
| Proposed booking path: load balancer, app on ECS Fargate in 2 AZs, RDS PostgreSQL Multi-AZ; providers moved off the path | `serial(alb:99.99, ecs_fargate:99.99, rds_multi_az:99.95)` | 99.930011 % (about 6h 8m a year) |
| Same, with the PayRail deposit hold left synchronous | `serial(alb:99.99, ecs_fargate:99.99, rds_multi_az:99.95, payrail:99.95)` | 99.880046 %, below even 99.9 % |
| Even if every AWS component were 99.99 % | `serial(alb:99.99, ecs_fargate:99.99, db:99.99)` | 99.970003 %, still below 99.99 % |

The AWS SLA figures are the published ones as we know them; confirm them on the AWS SLA pages
before committing to a customer contract. Our own bugs, misconfigurations and migrations come
on top of every figure above.

### Options
| Option | Effect on other bars | Assessment |
|---|---|---|
| Add infrastructure: multi-region active-active database and application, 24/7 on-call | infrastructure +, team + (SRE hires), deadline moves well past the fair | rejected: breaks BC-1, BC-2 and BC-3; the team has never run it (TC-3) |
| Relax quality: 99.9 % per month measured Mon-Sat 06:00-20:00, no planned downtime Mon 06:00-09:00, all six providers off the booking path | none on scope or date; modest infrastructure (Multi-AZ, 2 instances) | **recommended**: the composite 99.93 % covers it with margin; business-hours budget is about 21.8 min a month and 4.4 h a year (formula `(1 - 0.999) x 312 days x 14 h`, no `pa` command takes a service window) |
| Relax quality further: 99.5 % | none | rejected: Monday-morning loss is real (brief) |

### Decision
Proposed by the architect: QA-1 becomes ">= 99.9 % per month during Mon-Sat 06:00-20:00
Europe/Berlin; no planned downtime Mon 06:00-09:00". Revisit when the measured cost of a
downtime minute (open question: average rental value) makes 99.95 % worth its infrastructure.
**Needs the CEO's sign-off**; until then QA-1 stays `proposed`.

### Consequences
- Drivers: QA-1 measure as above (status proposed).
- Architecture: ADR 0005 takes every third-party call off the booking request path.
- Release: no deployments or migrations on Monday 06:00-09:00 (ADR 0007).

## T-2. AI damage detection on inspection photos for the fair

Date: 2026-12-04
Requested by: an investor (pitch deck)            Approved by: **pending CEO decision**

### Baseline
As in T-1, with QA-1 as proposed there.

### Change
FR-14 (automatic damage detection) added to the fair scope.

### Options
| Option | Effect on other bars | Assessment |
|---|---|---|
| Build it for the fair | scope +1 complex FR with no training data yet; deadline at risk | rejected: no labelled photos exist before launch; BC-1 has no slack |
| Cut scope: defer FR-14; keep photos, timestamps, geo-tags and engine hours in a form a model can use later | none | **recommended**: the pitch deck can show it as roadmap; the photo archive becomes the training set |
| Buy a third-party damage-detection API now | infrastructure + (new provider, data-processing agreement for photos) | defer: revisit after 3 months of labelled disputes |

### Decision
Proposed: FR-14 deferred (status `deferred`). Revisit trigger: 3 months of inspection photos
with dispute outcomes labelled by the ops team. Needs the CEO's sign-off.

### Consequences
- FR-14 status deferred; no architecture change, so no ADR.
- The inspection module stores outcome labels (damage confirmed or not) with each dispute, so
  the later model has training data.
