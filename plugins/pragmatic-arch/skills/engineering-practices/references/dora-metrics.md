# DORA metrics: the four, read together

## The four metrics

| Metric | Definition | Formula |
|---|---|---|
| Deployment frequency | how often changes reach production | deploys ÷ period (per day = yearly deploys ÷ working days) |
| Lead time for changes | average time from commit to running in production | deploy time − commit time |
| Time to restore service (MTTR) | average time to recover after a production failure | restore time − failure start |
| Change failure rate (CFR) | share of deployments that fail | failed deploys ÷ total deploys × 100 |

Use them in two directions:
- **With business stakeholders**: to show speed, efficiency and lower operating cost with
  facts. A team that put its own domain metric (average ticket-resolution time) on a
  visible screen could answer customer complaints with numbers in seconds.
- **Inside the team**: to find what to automate next (tests, approvals, restores).

## Why one metric lies (the book's comparison)

| Metric | Team A | Team B |
|---|---|---|
| Deploys per year | 4 (quarterly) | ~1,000 (about 4 a day; 250× Team A) |
| Change failure rate | 0 of 4 = 0% | 40 of 1,000 = 4% |
| Lead time | about a week (manual testers, release and system engineers, product approval) | about 15 minutes (all automated) |
| Time to restore | about 3 hours (manual investigation, scripts) | about 3 minutes (automated) |

On CFR alone Team A looks better. Read together, Team B delivers faster, recovers faster
and costs less to run. A low failure rate with rare deploys, long lead times and slow
restores is weak performance.

## Metrics to avoid

From the book:
- **Gut feeling** instead of measurement.
- **Any single metric in isolation**, including CFR alone.

The book gives no wider blacklist. Plugin guidance (not from the book), consistent with
the DORA research: don't use DORA numbers to rank individuals or to compare teams with
different contexts; don't treat lines of code, commit counts or story points as delivery
performance; don't set targets that can be met by deploying less.

## Git proxies from `pa scan history`

| `dora` key | How it is approximated | Caveat |
|---|---|---|
| `deploy_freq_per_week` | release tags / merges to the main branch per week | tags and merges are not deployments; continuous-delivery teams may tag rarely but deploy often, or the reverse |
| `lead_time_days_p50` | median days from commit to the tag or merge that ships it | excludes queue time in a manual release process outside git |
| `change_failure_rate` | share of releases followed by a revert or hotfix commit | misses failures fixed by config or rollback; counts harmless reverts |
| `mttr` | `null` unless incident data exists | git cannot see outages; ask for the incident tool |

Related metrics in the same output: `releases_per_month`, `branch_lifetimes`,
`active_authors_90d`, `commits_90d`, `hotspots`. `HIS-CADENCE` is info-level: rare
releases are usually an excuse for ordinary web apps, but legitimate in safety-critical or
release-train contexts — the goal is to be *able* to ship any day.

Replace proxies with real data when it exists: CD system deployment events (time,
outcome), incident records (start, restore), commit timestamps.

## Signals of trouble

| Pitfall | Signals | Remedy |
|---|---|---|
| Gut-feeling decisions | no deployment or incident records; proposals and ADRs without numbers | a DORA baseline; measurable proposals |
| Single-metric judgement | one KPI on the dashboard; tags months apart; long-lived release branches | read all four together |
| Manual, slow pipeline | manual CI gates, environment approvals, release checklists, product sign-off steps | automate checks and approvals |
| Manual recovery | runbooks of hand-run SQL or shell; no automated rollback or redeploy; no health checks | automate rollback and restore |
| Deferred problems | CI duration trending up; timeouts close to their limits | raise it at the next carousel, not the retro |

## Introducing DORA metrics

1. Capture deployment events (time, outcome), commit timestamps and incidents (start,
   restore).
2. Compute all four over one period.
3. Interpret them together; write one joint reading, not four verdicts.
4. Put them on a visible dashboard.
5. Use them with stakeholders and to choose the next automation; give each improvement a
   measurable target.

## DORA report template

````markdown
# Delivery metrics — <period>

Sources: git (pa scan history, proxies) · CD logs: <yes/no> · incidents: <yes/no>

| Metric | Value | Source | Caveat |
|---|---|---|---|
| Deployment frequency | per week | | |
| Lead time (median / average) | | | |
| Change failure rate | % | | |
| Time to restore (mean) | | | |

Joint reading: <one paragraph reading the four together>

Improvement actions (each measurable):
| Action | Metric it moves | Target | Owner | By |
|---|---|---|---|---|
````
