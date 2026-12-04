# Availability: downtime, nines, composite SLA, release budget

Commands below omit the launcher prefix; run them through the launcher exactly as the CLI
calls in this skill's SKILL.md show. Availabilities are written in percent.

## Allowed downtime

Formula (book): allowed downtime = (1 - availability) x period.

### Year conventions

| `--convention` | Year length | Use it when | Source |
|---|---|---|---|
| `365` (default) | 365 days | normal planning and contracts | plugin default |
| `book` | about 362.24 days | reproducing the book's printed yearly figures | book (the printed figures all imply this length) |
| `365.2425` | Gregorian average | matching online uptime calculators | plugin default |

Always say which convention a figure uses; the difference is under 1% but it confuses
reviewers who check the numbers.

### Check values (for reading output, not for skipping the command)

| SLA | Book's printed year | 365-day year | 30-day month | Week | Day |
|---|---|---|---|---|---|
| 99% | n/a | 3d 15h 36m | 7h 12m | 1h 40m 48s | 14m 24s |
| 99.5% | 1d 19h 28m 8.8s | 1d 19h 48m | 3h 36m | 50m 24s | 7m 12s |
| 99.9% | 8h 41m 38s | 8h 45m 36s | 43m 12s | 10m 4.8s | 1m 26.4s |
| 99.95% | n/a | 4h 22m 48s | 21m 36s | 5m 2.4s | 43.2s |
| 99.99% | 52m 9.8s | 52m 33.6s | 4m 19.2s | 1m 0.48s | 8.64s |
| 99.999% | 5m 13s | 5m 15.36s | 25.92s | 6.05s | 0.864s |

Going from 99% to 99.9% cuts the allowed downtime by a factor of ten, which is why the book's
trade-off case needs new infrastructure for it.

```bash
sla downtime --availability 99.9
sla downtime --availability 99.5 --convention book
sla downtime --availability 99.5 99.9 99.99
```

The last form compares several targets side by side.

## Choosing the number of nines by money

Common targets are 99.5%, 99.9% and 99.99%; 99% suits niche cases; 99.999% needs complex
failover and fallback infrastructure. The book decides with money:

- A transaction system earning about 10,000 per minute loses roughly 5.2M a year at three
  nines (about 522 minutes of downtime), so it should aim for four nines or more.
- A niche shop with about 100 purchases a day, few competitors and loyal customers may be
  fine with 99% and no complex infrastructure.

Procedure: cost per minute of downtime x allowed minutes per year, for each candidate SLA,
compared with the extra infrastructure cost each additional nine requires. Weigh competition
and customer loyalty too.

```bash
sla downtime-cost --availability 99.9 99.99 --revenue-per-minute 10000 --convention book
sla downtime-cost --availability 99.5 99.9 --revenue-per-hour 600000
```

## Composite availability

- **Serial** components (each one on the request path must work): multiply availabilities.
  `serial(99.9, 99.5)` gives 99.4005%.
- **Fallback**: a *different* mechanism takes over on failure (a queue when the database is
  down, another store type). **Failover**: another *instance of the same* component.
- **Parallel** (fallback or failover, independent failures, full takeover):
  1 - product of (1 - A).

Book examples, exact values:

| Setup | Expression | Result | Book's rounded figure |
|---|---|---|---|
| API 99.9% then DB 99.5% | `serial(99.9, 99.5)` | 99.4005% | about 99.4% |
| DB 99.5% with a queue fallback 99.99% | `serial(99.9, parallel(99.5, 99.99))` | 99.89995005% | about 99.9% |
| DB 99.5% with a second DB instance as failover | `serial(99.9, parallel(99.5, 99.5))` | 99.8975025% | about 99.9% |

Both improved systems are still just *below* 99.9%: a chain cannot beat its weakest serial
member. Compare exact values; round only for display.

```bash
sla composite --expr "serial(99.9, 99.5)"
sla composite --expr "serial(99.9, parallel(99.5, 99.99))"
sla composite --expr "serial(99.95, parallel(99.5, 99.5), 99.99)" --target 99.9
```

`--target` prints whether the composite meets the target and the gap.

### Composite SLA procedure

1. Collect each provider's guaranteed SLA from its documentation.
2. Draw the request path; serial components multiply.
3. Wrap components that have fallback or failover in `parallel(...)`, then put them in the
   chain.
4. Compare with the target. If short, weigh fallback or failover against their running cost
   and the complexity they add (harder maintenance, higher entry threshold for newcomers).
5. Keep an allowance for downtime that is not infrastructure: offline migrations (about an
   hour each), crashing bugs, misconfiguration.

## Release and maintenance downtime budget

A release strategy must fit the SLA: never promise an availability that the way you deploy
cannot meet. `sla budget` compares planned downtime per month (deployments, offline
migrations) with the monthly budget (year / 12 under the chosen convention).

```bash
sla budget --availability 99.5 --deploys-per-month 8 --downtime-per-deploy-min 5
sla budget --availability 99.5 --deploys-per-month 1 --downtime-per-deploy-min 240
sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 2 --offline-migrations-per-year 4 --downtime-per-migration-min 60
```

Book reference point: one basic deployment with a 4-hour outage uses roughly a tenth of a
yearly 99.5% budget; doing that every month (48 hours a year) exceeds the whole yearly budget
of about 43.8 hours. Downtime-free strategies (blue-green, rolling, canary) set
`--downtime-per-deploy-min 0` but bring their own costs (skill `release-strategy`).

## Pitfalls

- Promising an SLA above the composite of the providers' SLAs.
- One stateful instance with no replica while claiming four nines.
- Ignoring non-infrastructure downtime (migrations, bugs, configuration).
- Choosing nines by prestige rather than by the cost of downtime.
