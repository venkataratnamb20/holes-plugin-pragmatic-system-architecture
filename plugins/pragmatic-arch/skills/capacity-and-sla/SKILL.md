---
name: capacity-and-sla
description: "Use when the user asks to compute availability (nines, downtime, composite SLA), load (RPS, throughput from user counts, back-of-the-envelope), how many instances, storage growth and cost, scaling runway, migration payback or licence break-even. Computes with `pa`, never in your head."
user-invocable: false
---

# Capacity, SLA and economics (book Steps 3, 4, 6, 7)

Goal: every number an architecture decision rests on is computed by the plugin's calculators,
shown with the command that produced it, and read against the book's rules of thumb.

## Hard rules

1. **Never compute in your head or in prose.** Run the command from the map below and paste
   the command next to the result in the artifact. If no command fits, say so and show the
   formula with its inputs instead of a made-up figure.
2. **State the year convention and the window.** Default `365` (exact 365-day year).
   `--convention book` reproduces the book's printed figures (they imply a year of about
   362.24 days); `--convention 365.2425` matches online uptime calculators. An SLA that covers
   only business hours gets `--hours-per-day`/`--days-per-week` on `sla downtime` and
   `sla budget` (plugin addition); never compare it against a 24/7 budget.
3. **Traffic is three numbers:** average, peak (busiest window) and the 3x validation check
   (band 2x-5x). Never size infrastructure from the average alone.
4. **Latency inputs are percentiles** (p95 or p99), never the mean; requests of 10 ms and
   100 ms average to 55 ms, which describes neither. When `capacity instances` gets both
   `--latency-ms` and `--p95-latency-ms`, size from the p95 line and quote that count.
5. **Compare exact availabilities; round only for display.** A serial chain is never more
   available than its weakest member; fallback and failover help only the part they cover.
6. **Storage is planned for the worst case** (every user stores the maximum), not the average.
7. **Money decides re-architecture.** Payback includes the extra monthly cost of running a
   distributed system; when savings do not exceed it, the change does not pay. Outputs label
   each note `book` or `plugin default`; keep that label when you quote a threshold.
8. **Forecasts are temporary.** After launch, recompute from measured metrics.
9. **100% is not a target.** Never compute or accept 100% availability; show what each extra
   nine costs (`sla downtime-cost`) and negotiate a number.

## Formula to command map

Each row: what the book computes, and the exact subcommand that computes it.

| Need | Formula (book) | Command | Book check value |
|---|---|---|---|
| Allowed downtime for an SLA | (1 - A) x period | `sla downtime --availability 99.9` | 8h 45m 36s per 365-day year |
| Book's printed downtime | same, book year | `sla downtime --availability 99.9 --convention book` | 8h 41m 38s |
| Cost of that downtime | cost per minute x downtime minutes | `sla downtime-cost --availability 99.9 99.99 --revenue-per-minute 10000 --convention book` | about 5.2M a year at three nines, 0.52M at four |
| Do releases fit the SLA? | deploys x minutes per deploy vs monthly budget | `sla budget --availability 99.5 --deploys-per-month 1 --downtime-per-deploy-min 240` | 4 h a month exceeds a 99.5% budget |
| SLA for business hours only | same, over the operating window only (plugin addition) | `sla downtime --availability 99.9 --hours-per-day 14 --days-per-week 6`; `sla budget ... --hours-per-day 14 --days-per-week 6 --deploys-outside-window` | 4h 22m 48s a year (50% of the calendar); off-hours deploys use none of it |
| Composite availability | serial: product of A; parallel: 1 - product of (1 - A) | `sla composite --expr "serial(99.9, parallel(99.5, 99.5))" --target 99.9` | 99.8975025% (just below 99.9%) |
| RPS average, peak, 3x | DAU x requests per user / active seconds; peak = share of a day in the peak window | `capacity rps --users 10000 --requests-per-user 100 --per day` | 11.57 average; 3x = 34.72 |
| RPS from monthly volume | monthly requests / (days x hours x 3600) | `capacity rps --requests-per-month 2150000 --active-days 20 --active-hours 12 --peak-share 0.8 --peak-hours 1` | 2.49 average; 23.89 peak |
| Threads, instances, in-flight | RPS x latency / 1000 ms; ceil(threads / per instance) | `capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4` | 73 threads, 19 instances |
| Storage, worst case | users x items x max size | `capacity storage --users 10000 --items-per-user 10 --max-item-bytes 3000000 --cost-per-gb-month 0.01` | 300 GB |
| Storage growth over years | records per day x size x days, growth, replicas | `capacity storage --records-per-day 50000 --bytes-per-record 2000 --years 3 --yearly-growth 0.2 --replicas 2` | plugin formula |
| Storage on working days only | same, with the active days per year | `capacity storage --records-per-day 40 --bytes-per-record 2000000 --years 1 --days-per-year 312` | 24.96 GB (Mon-Sat; 365 days would overstate by 17%) |
| Scaling runway | (breaking point - current) / growth per month | `capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 1000` | 20 months; plan at 77-83% |
| Migration payback | M / (C0 - C1 - A) | `economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000` | about 33 months |
| Licence break-even | ceil(component cost / licence price) | `economics license --component-monthly 1000 --license-price 100` | 10 licences |
| Component cost share | new monthly / current monthly x 100 | `economics component-share --component-monthly 100 --running-monthly 1000` | 10% |

Peak: give the share of a day's requests that lands in the busiest window
(`--peak-share 0.8 --peak-hours 1`); `--peak-factor` is an extra spike multiplier on top.
`--headroom 0.25` adds the Step 6 load-test margin; `--latency-ms` prints requests in flight.
Several actor groups (staff per day, customers per month): one command per group, then add.

**No usage data (back-office, members who rarely log in)?** Compute a pessimistic upper bound
and label it an assumption: every member active daily, a generous requests-per-day figure, half
of the day's requests in one peak hour, e.g.
`capacity rps --users 2000 --requests-per-user 50 --per day --active-hours 8 --peak-share 0.5 --peak-hours 1`.
If even that bound is small, say so: it settles most sizing debates without more data.

## Procedure

1. **Collect inputs** from the `environment` block, `drivers.md` or the user; mark each as
   measured, forecast or assumption.
2. **Pick the row** from the map; add `--format json` when the result feeds a block.
3. **Run it** through the launcher (CLI calls below). Never round inputs to make the arithmetic
   easier.
4. **Read the result against the book's guidance** (references): headroom band, nines by
   money, cost-share bands, payback length, runway trigger.
5. **Record** the command and result in the artifact (`environment.md`, an ADR, `evolution.md`,
   `testing.md`) and update the block keys (`sla`, `rps_avg`, `rps_peak`, `instances`).

## CLI calls

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.5
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.9 --convention book
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime-cost --availability 99.9 99.99 --revenue-per-minute 10000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla budget --availability 99.5 --deploys-per-month 8 --downtime-per-deploy-min 5
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.9 --hours-per-day 14 --days-per-week 6
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 5 --hours-per-day 14 --days-per-week 6 --deploys-outside-window
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla composite --expr "serial(99.9, parallel(99.5, 99.99))"
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --requests-per-day 107500 --active-hours 12 --peak-share 0.8 --peak-hours 1
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 10000 --requests-per-user 100 --per day --headroom 0.25 --latency-ms 200
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4 --p95-latency-ms 180
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity storage --users 10000 --items-per-user 10 --max-item-bytes 3000000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 1000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 2000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics license --component-monthly 1000 --license-price 100
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 100 --running-monthly 1000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --help
```

Every subcommand has `--help` listing its flags; exit 2 means invalid input (the message
names the flag).

## Artifacts

Calculators write no files. Their results land in other artifacts' blocks:
`environment` (`sla`, `rps_avg`, `rps_peak`), `deployment` (`instances`), `stage`
(`numbers`), plus the Numbers table of `environment.md`:

````markdown
| Figure | Value | Command |
|---|---|---|
| RPS average / peak / 3x | 4.76 / 20 / 14.29 | `capacity rps --users 6000 --requests-per-user 40 --per day --active-hours 14 --peak-share 0.3 --peak-hours 1` |
````

## Read when…

- `${CLAUDE_SKILL_DIR}/references/availability.md`: downtime conventions, choosing the
  number of nines by money, composite SLA with fallback or failover, release downtime budget.
- `${CLAUDE_SKILL_DIR}/references/traffic-and-instances.md`: RPS from users or monthly volume,
  peak and headroom, fan-out, in-flight requests, threads and instances.
- `${CLAUDE_SKILL_DIR}/references/storage.md`: worst-case storage, growth over years, cost.
- `${CLAUDE_SKILL_DIR}/references/economics.md`: migration payback, scale-versus-extract P&L,
  licence break-even, component cost share, scaling runway.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
