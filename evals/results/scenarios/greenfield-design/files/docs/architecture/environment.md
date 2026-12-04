# Environment: YardLink

Assessed: 2026-12-04 (assessment 1) · Participants: architect, from the founder brief only
Imports: `domain/case-profile.md`, `drivers.md`, `tradeoffs.md`
**Draft.** The competency matrix below is the architect's reading of the brief; the book's rule
is that the whole team rates itself. Re-rate in week 1 and update the block.

## Summary

Five developers (CTO + 4) and a freelance DevOps engineer 2 days a week; no infrastructure
team; Django prototype on a PaaS; AWS Frankfurt with EUR 100,000 credits, then EUR 6,000 per
month; EU data residency; 7 months (about 30 weeks) to a fixed trade-fair launch. Year-1 traffic
is small: 3.17 RPS on average, 22.22 RPS at the spring Monday-morning peak. Storage, not
traffic, is the number that grows fastest: about 12.5 TB of inspection photos in year 1 and
121.7 TB by the end of year 3.

## Questionnaire

| # | Question | Answer | Source | Confidence | Implication | Type |
|---|---|---|---|---|---|---|
| 1 | What to build | React Native app (foremen, drivers, fleet managers), web back-office for ops, Django backend, background workers for providers and telematics | brief | medium | one backend, one mobile app, one admin UI | FR |
| 2 | Decisions | CEO and CTO decide; investors push features (AI damage detection) | brief | high | scope requests go through trade-off records (T-2) | BC |
| 3 | Team | see competency matrix | brief (draft) | low until rated | Python, Django, PostgreSQL viable; Kubernetes not | TC |
| 4 | Other teams | none | brief | high | no standards to inherit | TC |
| 5 | Infra teams | none; freelance DevOps 2 days a week | brief | high | managed services only; DevOps writes IaC, CTO is second owner | TC |
| 6 | Existing infra | Django prototype on a PaaS, one PostgreSQL database | brief | high | migrate to AWS early (week 2-6), not near the fair | TC |
| 7 | Numbers | see Numbers | brief + calculators | low (founder's guesses) | small traffic, large evidence storage | QA |
| 8 | Budget | EUR 100,000 credits, then <= EUR 6,000 per month (year 1), <= EUR 15,000 (year 3); seed EUR 2.4 M, 20 months runway | brief | high | credits hide the real bill: budget alerts from day one | BC |
| 9 | Deadline | live bookings at the Munich fair in 7 months; missing it costs at least a year | brief | high | MVP mode; scope is cut, the date never moves | BC |
| 10 | Expectations | foremen: book on Monday at 06:00 from a phone; suppliers: evening listing updates; accountants: e-invoices; insurers: photo evidence; two customers: ISO 27001 in 18 months | brief | medium | QA-1, QA-3, QA-6, BC-8, BC-10 | QA, BC |
| E1 | Sensitive data | names, phone numbers, live locations of drivers and foremen; company credit data; contracts and invoices; no card data | brief | high | GDPR minimisation for locations; encryption at rest; log hygiene | QA |
| E2 | Connectivity | foremen and drivers on site with bad connectivity | brief | high | offline capture and resumable uploads (QA-6) | QA |

## Competency matrix (draft from the brief, 2026-12-04)

Five developers: CTO, senior backend, mid backend, frontend, junior full-stack. The freelance
DevOps engineer is listed apart (0.4 FTE) and not counted for the majority rule.

| Competency | CTO | Sr backend | Mid backend | Frontend | Jr full-stack | Total | Viable (> 2.5) | DevOps |
|---|---|---|---|---|---|---|---|---|
| Python / Django | expert | expert | OK | no idea | OK | 4 | yes | OK |
| PostgreSQL | expert | OK | OK | no idea | OK | 4 | yes | OK |
| Celery (background tasks) | expert | OK | no idea | no idea | no idea | 2 | no: train (small surface) | OK |
| React / React Native | no idea | no idea | no idea | expert | OK | 2 | no, but mandated by TC-5: knowledge silo, hire or pair | no idea |
| AWS managed services (ECS, RDS, S3) | OK | no idea | no idea | no idea | no idea | 1 | no: keep the AWS surface small; DevOps + CTO own it | expert |
| Terraform / IaC | OK | no idea | no idea | no idea | no idea | 1 | no: DevOps writes it, CTO reviews | expert |
| Kubernetes | no idea | no idea | no idea | no idea | no idea | 0 | no (TC-3) | OK |

## Infrastructure

Setup: **none** (no infrastructure team; a freelancer 2 days a week). Mandates: AWS
eu-central-1 (credits, TC-2), EU data residency (BC-5). We own hosting, CI/CD, observability,
backups and security tooling. Standards to write down in month 1: resource naming, tagging for
cost allocation, one pipeline layout. Outsource the penetration test (Step 6/8).

## Numbers

Assumptions behind the traffic figures (brief): 40 search or detail views per booking, 5 API
calls per view (200 requests per booking); operating window Mon-Sat 06:00-20:00 (14 h, 312
days a year); 60 % of a Monday's requests in 06:00-09:00; spring = 2.5x the yearly average.
Monday volume is assumed equal to an average day (open question).

| Figure | Value | Command |
|---|---|---|
| Year-1 requests per day | 800 bookings x 200 = 160,000 | `pa capacity rps --users 800 --requests-per-user 200 --per day --active-hours 14 --peak-share 0.6 --peak-hours 3` |
| Year-1 RPS average / Monday peak (average season) / 3x check on peak | 3.17 / 8.89 / 26.67 | same command |
| **Year-1 RPS average / spring Monday peak / 3x check on peak** | **3.17 / 22.22 / 66.67**; load-test target 27.78; in flight at 300 ms: 0.95 / 6.67 | `pa capacity rps --requests-per-day 160000 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5 --headroom 0.25 --latency-ms 300` |
| Year-3 RPS average / spring Monday peak / 3x check on peak | 19.84 / 138.89 / 416.67; load-test target 173.61 | `pa capacity rps --requests-per-day 1000000 --active-hours 14 --peak-share 0.6 --peak-hours 3 --peak-factor 2.5 --headroom 0.25 --latency-ms 300` |
| Telematics records, year 1 (10,000 boxes x 120 reports in 10 h, worst case every box works) | 33.33 records/s | `pa capacity rps --users 10000 --requests-per-user 120 --per day --active-hours 10` (no peak factor: the worst case already assumes every box works every working day) |
| Telematics records, year 3 (48,000 boxes) | 160 records/s | `pa capacity rps --users 48000 --requests-per-user 120 --per day --active-hours 10 --format json` (average_rps) |
| App instances, year-1 spring peak at p95 500 ms, 8 threads, 70 % utilisation | 11.11 threads, 2 instances (2 also needed for 2 AZs) | `pa capacity instances --rps 22.22 --latency-ms 500 --threads-per-instance 8 --target-utilization 0.7` |
| App instances at the year-1 3x check | 33.34 threads, 6 instances (autoscaling ceiling) | `pa capacity instances --rps 66.67 --latency-ms 500 --threads-per-instance 8 --target-utilization 0.7` |
| App instances, year-3 spring peak | 69.44 threads, 13 instances | `pa capacity instances --rps 138.89 --latency-ms 500 --threads-per-instance 8 --target-utilization 0.7` |
| Allowed downtime at 99.9 / 99.95 / 99.99 % (365-day year) | 8h 45m 36s / 4h 22m 48s / 52m 33.6s a year; 43m 12s / 21m 36s / 4m 19.2s per 30-day month | `pa sla downtime --availability 99.9 99.95 99.99` |
| Business-hours budget at 99.9 % (Mon-Sat 06:00-20:00) | 4.368 h a year; 21.84 min per 26-day month; 9.36 min a year inside Monday 06:00-09:00 | formula `(1 - A) x 312 x 14 h`; no `pa` command takes a service window |
| Composite, prototype booking path (six providers serial) | 97.7676398 % | `pa sla composite --expr "serial(payrail:99.95, inkpoint:99.9, kreditkompass:99.0, fleetbridge:99.5, mapgrid:99.9, textport:99.5)" --target 99.99` |
| Composite, proposed booking path (ALB, ECS Fargate, RDS Multi-AZ; providers async) | 99.930011 % | `pa sla composite --expr "serial(alb:99.99, ecs_fargate:99.99, rds_multi_az:99.95)" --target 99.99` |
| Composite, proposed path with PayRail still synchronous | 99.880046 % (below 99.9 %) | `pa sla composite --expr "serial(alb:99.99, ecs_fargate:99.99, rds_multi_az:99.95, payrail:99.95)" --target 99.9` |
| Inspection photos, year 1 (16,000 photos a day x 2.5 MB, 312 days) | 12.48 TB; 305.76 per month at 0.0245 per GB-month | `pa capacity storage --records-per-day 16000 --bytes-per-record 2.5MB --years 1 --days-per-year 312 --cost-per-gb-month 0.0245` |
| Inspection photos, 3 years (800 -> 2,000 -> 5,000 bookings a day) | 121.68 TB; 2,981.16 per month at 0.0245, 608.4 at 0.005 | `pa capacity storage --records-per-day 16000 --bytes-per-record 2.5MB --years 3 --days-per-year 312 --yearly-growth 1.5 --cost-per-gb-month 0.0245` (and `0.005`) |
| Contracts + invoices, 3 years, 2 copies (400 KB per booking) | 973.44 GB logical, 1.95 TB stored; 47.7 per month | `pa capacity storage --records-per-day 800 --bytes-per-record 400KB --years 3 --days-per-year 312 --yearly-growth 1.5 --replicas 2 --cost-per-gb-month 0.0245` |
| Booking records, 3 years (2 KB each) | 4.87 GB | `pa capacity storage --records-per-day 800 --bytes-per-record 2KB --years 3 --days-per-year 312 --yearly-growth 1.5` |
| Raw telematics, 1 year at year-1 / year-3 volume | 74.88 GB / 359.42 GB | `pa capacity storage --records-per-day 1200000 --bytes-per-record 200B --years 1 --days-per-year 312` (and `5760000`) |
| Year-3 photo storage as a share of the EUR 15,000 budget ceiling | 19.87 % at Standard ("still a lot"); 4.06 % at an archive tier | `pa economics component-share --component-monthly 2981.16 --running-monthly 15000` (and `608.4`) |

Storage prices (EUR 0.0245 per GB-month for S3 Standard, 0.005 for an infrequent-access or
instant-retrieval archive tier) are assumed list prices for eu-central-1: check them in the
AWS Pricing Calculator. The 3-year photo total has no deletions yet because the first photos
reach their 3-year limit only in year 4.

### What the numbers say

- **Traffic is small.** 22.22 RPS at the worst year-1 hour fits 2 application instances; even
  the year-3 peak of 138.89 RPS is 13 instances of one stateless deployable. Traffic does not
  justify distribution, caches or a broker (principles 4, 5).
- **The peak is predictable.** Monday 06:00-09:00 and spring: scale out on a schedule before
  06:00 on Mondays instead of waiting for autoscaling to react.
- **Telematics writes outnumber user requests** (33.33 records/s against 3.17 requests/s in year
  1), but they arrive in batches because we poll FleetBridge: one bulk insert per poll, a
  partitioned table, and a 90-day raw retention keep PostgreSQL comfortable.
- **Evidence storage is the cost driver.** Photos go to object storage with lifecycle rules,
  never into the database.

## Budget and deadline

Fixed budget, seed-stage startup. Credits (EUR 100,000) cover roughly the first year and hide
the real bill, so AWS Budgets alerts at 50 / 80 / 100 % of EUR 6,000 from day one. Every new
component is judged by `pa economics component-share`. Deadline mode: 30-week MVP for a fixed
event; scope is cut, the date never moves. No "temporary solution" is planned: the launch
architecture is the one we keep.

## Expectations and regulation

Germany / EU only: GDPR (drivers' live locations: collect only during a delivery job, keep
for the job plus the dispute window); EU data residency (eu-central-1); German retention rules
for invoices and contracts (10 years, tamper-evident); XRechnung for public-sector customers;
PCI DSS kept out of scope by PayRail's hosted fields; insurers' 3-year photo retention; ISO
27001 in 18 months (controls such as access reviews, logging, backups and supplier management
start now, certification work after the fair).

## Implications for later steps

- **Step 4:** one team of five, no infrastructure team, no Kubernetes or distributed-systems
  experience, 30 weeks, small traffic: strong counter-forces to distribution. The design work
  is in taking third-party calls off the booking path, not in splitting the application.
- **Step 5:** one time zone; quiet window Mon-Sat 20:00-06:00 and Sundays; Monday 06:00-09:00
  is a freeze window; 2 instances in 2 AZs make rolling deployments possible; 99.9 % in
  operating hours leaves about 21.8 minutes a month.
- **Step 6:** load-test target 27.78 RPS (year-1 spring Monday peak + 25 %) with the 3x check
  at 66.67 RPS; offline inspection capture and the booking flow are the E2E smoke scope.
- **Step 7:** Stage 1 (simplicity); revisit at the triggers in `deployment.md`.

## Open questions

| Question | Owner | Due |
|---|---|---|
| Whole-team rating of the competency matrix | CTO | week 1 |
| Monday volume vs an average day; real share in 06:00-09:00 | CEO, then metrics | first 4 Mondays after launch |
| Does the request volume follow the 2.5x spring factor? | CEO, then metrics | first spring |
| Raw telematics retention (assumed 90 days) | CEO, insurers | week 4 |
| Average rental value (downtime cost) | CEO | week 2 |
| Exact fair date (deadline_weeks assumes 7 months = about 30 weeks) | CEO | week 1 |

```pragmatic-arch environment
{"team_size": 5,
 "competency": {"python": {"expert": 2, "ok": 2, "no_idea": 1},
                "django": {"expert": 2, "ok": 2, "no_idea": 1},
                "postgresql": {"expert": 1, "ok": 3, "no_idea": 1},
                "celery": {"expert": 1, "ok": 1, "no_idea": 3},
                "react-native": {"expert": 1, "ok": 1, "no_idea": 3},
                "aws": {"expert": 0, "ok": 1, "no_idea": 4},
                "terraform": {"expert": 0, "ok": 1, "no_idea": 4},
                "kubernetes": {"expert": 0, "ok": 0, "no_idea": 5}},
 "infra_team": "none", "sla": 99.9, "rps_avg": 3.17, "rps_peak": 22.22,
 "budget_monthly": 6000, "deadline_weeks": 30, "time_zones": 1,
 "regulation": ["GDPR", "EU data residency", "German 10-year retention of invoices and contracts (tamper-evident)", "XRechnung for public-sector invoices", "PCI DSS out of scope via hosted payment fields", "insurer 3-year photo retention", "ISO 27001 within 18 months (customer request)"],
 "sla_note": "99.9 % measured Mon-Sat 06:00-20:00, proposed in T-1, pending CEO; founder asked 99.99 %",
 "rps_peak_year3": 138.89, "telematics_records_per_s_year1": 33.33, "devops_fte": 0.4}
```
