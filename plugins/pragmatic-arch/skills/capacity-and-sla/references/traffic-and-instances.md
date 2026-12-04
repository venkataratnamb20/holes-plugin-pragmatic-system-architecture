# Traffic: RPS, peak, headroom, in-flight requests, threads and instances

Commands below omit the launcher prefix; run them through the launcher exactly as the CLI
calls in this skill's SKILL.md show.

## Average RPS

Formula (book, Step 3): RPS = daily active users x requests per user per day / active seconds.

| Input | How to get it |
|---|---|
| Users | total and daily active users, current or forecast for the first weeks and months |
| Requests per user per day | by the character of the application: social apps thousands; banking or intranet dozens to hundreds; better, ask prospective users or inspect comparable sites |
| Active window | 86,400 s for global 24/7 use; business hours x 3,600 for regional apps (8 h = 28,800 s; 10 h = 36,000 s; 12 h = 43,200 s) |

Book example: 10,000 daily users x 100 requests over 24 hours gives about 11.57 RPS. The same
load in an 8-hour day is about 34.7 RPS; in 12 hours about 23.1 RPS.

```bash
capacity rps --users 10000 --requests-per-user 100 --per day
capacity rps --users 10000 --requests-per-user 100 --per day --active-hours 8
capacity rps --requests-per-day 1000000 --active-hours 12
```

## RPS from monthly volume and several actor groups

Formula (book, Step 7): RPS = monthly requests / (working days x active hours x 3,600).
The book's stages use 20 working days of 12 hours (864,000 s).

| Stage | Inputs (book) | Result |
|---|---|---|
| 1 Simplicity | about 1,500 patients x 100 per month + 100 staff x 1,000 per day | about 2.5 RPS |
| 2 Maintainability | 13,000,000 requests per month | about 15 RPS |
| 3 Growth | 30,000 staff x 1,000 per day + 100,000 patients x 300 per month | about 730 RPS |

Run one command per actor group, then add the averages (adding peaks as well is a
conservative upper bound, since peaks rarely coincide exactly):

```bash
capacity rps --users 30000 --requests-per-user 1000 --per day --active-hours 12
capacity rps --users 100000 --requests-per-user 300 --per month --active-days 20 --active-hours 12
```

The first gives about 694 RPS, the second about 34.7 RPS; together about 729 RPS, the book's
"about 730".

## No usage data: a pessimistic upper bound (plugin recipe)

Back-office systems often know only how many people *could* use them (members, staff,
customers on file). Bound the load from above instead of guessing an average: assume every
one of them is active every day, give each a generous number of requests, and put half of the
day's requests into one peak hour. Label the inputs as assumptions.

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 2000 --requests-per-user 50 --per day --active-hours 8 --peak-share 0.5 --peak-hours 1
```

When even this bound sits far below what one instance serves, the sizing question is closed;
replace the bound with measured traffic after launch.

## Peak

The book warns that traffic is not spread evenly: for example 80% of a day's requests may
arrive in one afternoon hour. Always compute a peak figure.

- `--peak-share S --peak-hours H`: share of a day's requests arriving in a window of H hours.
- 80% in one hour (Stage 1 case): about 23.9 RPS against an average of about 2.5, roughly
  9.6 times the average.
- `--peak-factor F` multiplies the peak further for known spikes (a flash sale, a scheduled
  sync); it defaults to 1.

```bash
capacity rps --requests-per-month 2150000 --active-days 20 --active-hours 12 --peak-share 0.8 --peak-hours 1
capacity rps --users 6000 --requests-per-user 40 --per day --active-hours 14 --peak-share 0.3 --peak-hours 1
```

## Headroom: three different numbers, three purposes

| Purpose | Rule | Source |
|---|---|---|
| Validate the infrastructure plan (Step 3) | test at 3x the estimate (band 2x to 5x); the `rps` output always prints the 3x check | book |
| Load-test target above the expected peak (Step 6) | about 20-30% above the peak: `--headroom 0.25` | book (Step 6) |
| Hosting choice for an MVP (Step 7, Stage 1) | the chosen platform should still cope at 5x the forecast | book |

Cloud: rely on auto-scaling up to a capped maximum. On premises: provision before testing.

## Fan-out and in-flight requests

One user request can trigger dozens of internal calls (database, broker, other modules);
count them when a component's load matters.

Requests pile up when they are slow: at about 12 RPS and 10 s per request, 120 are in flight
after 10 seconds; at 50 ms per request, fewer than one. (Little's law: in flight = RPS x
duration.) `capacity rps --latency-ms` prints it for average and peak, and the `threads`
figure of `capacity instances` is the same number:

```bash
capacity rps --requests-per-day 1000000 --active-hours 24 --latency-ms 10000
capacity instances --rps 12 --latency-ms 10000 --threads-per-instance 1
capacity instances --rps 12 --latency-ms 50 --threads-per-instance 1
```

So about 12 RPS is trivial for fast requests and demands a different design for 10-second
ones.

## Threads and instances

Formula (book, Step 7): threads = RPS x latency (ms) / 1,000; instances = ceil(threads /
threads per instance).

Book example: 730 RPS x 100 ms gives 73 concurrent threads; with 4 threads per instance,
19 instances (1 thread per instance would mean 73).

```bash
capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4
```

- `--target-utilization` defaults to 1.0, which reproduces the book. A lower value (for
  example 0.7) adds a safety margin; it is a plugin default, so label it as such.
- Use the p95 or p99 latency, never the mean; `--p95-latency-ms` adds a second sizing at p95.
- Mostly I/O-bound work: async/await lets one thread serve many requests, so fewer threads are
  needed. CPU-bound work gains little from it.
- Never assume the API is the bottleneck: measure latency per component first. In the book's
  example 3 ms are spent in the API and 97 ms in the database, so the database is what to fix.

## After launch

Forecasts are a starting point. Once real traffic exists, recompute from collected metrics,
and do not plan long-range traffic on speculation: react to the numbers of the coming days
and weeks.

## Pitfalls

- Load-test targets at or below the average estimate.
- Replica or autoscaler minimums far above the computed RPS ("just add another instance").
- Sizing from the mean latency.
- Long-range traffic speculation instead of current needs plus measured growth.
