# Measure the bottleneck, size the API

## Measure first

- Latency splits across tiers: API, database, broker, third-party calls. Measure each with
  traces (OpenTelemetry, APM) and the database's slow-query log.
- Use percentiles (p50, p95, p99) and histograms. Plans built on the mean over-provision or
  under-provision: requests of 10 ms and 100 ms average to 55 ms, which describes neither.
- Optimise the tier that dominates. The book's example: 1 + 2 ms in the API against 97 ms in
  the database → work on the database, not on API instances.
- Pitfalls with signals: optimising the wrong tier (replica or autoscale counts rising while
  the slow-query log is saturated, no per-span tracing); average-based sizing (dashboards and
  alerts on `avg` only, no histograms).

## Recompute the load

RPS = Σ (actors × requests per actor per period) ÷ active seconds in that period.

Book Stage 3 case: 30,000 staff × 1,000 requests a day over 20 working days, plus 100,000
patients × 300 requests a month, over 20 days × 12 h × 3,600 s = 864,000 active seconds
→ about 730 RPS, roughly 50× the previous stage's ~15 RPS. This assumes an even load; real
traffic clusters at peaks, so also look at the peak factor.

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 30000 --requests-per-user 1000 --per day --active-days 20 --active-hours 12
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 100000 --requests-per-user 300 --per month --active-days 20 --active-hours 12 --peak-factor 3
```

Also collect: each module's share of traffic and its redeploy frequency; infra spend as a
share of revenue and its trend; time to add an instance; number of instances running.

## Size the API

- Concurrent handlers (threads) = RPS × latency ÷ 1,000 ms (Little's Law — plugin note).
- Instances = ceil(threads ÷ threads per instance).
- Book vector: 730 RPS × 100 ms ÷ 1,000 = 73 threads; 1 thread per instance → 73 instances;
  4 threads per instance → ceil(18.25) = 19.

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 730 --latency-ms 100 --threads-per-instance 4
```

- Size from p95 or p99 latency for headroom (plugin note), not from the mean.
- I/O-bound work (database, HTTP, broker): async/await lets one thread serve many requests,
  so fewer threads and instances. CPU-bound work gains little; it needs more threads or
  instances.

## Vertical vs horizontal

| | Vertical (bigger machine) | Horizontal (more machines) |
|---|---|---|
| Change | more RAM, storage, CPU/GPU; no code change | load spread across instances |
| Limit | hardware ceiling, cost rising steeply | the app must support many instances |
| Pick when | far from the hardware and cost ceiling; a quick fix | one machine is not enough or upgrades get too expensive |

## Preconditions for horizontal scaling

- Stateless instances: no sessions, temporary data or uploads held in process memory or on
  local disk (move them to an external session store, cache or object storage). State in
  memory forces an architecture review before scaling out.
- A load balancer from 2 instances up.
- Start-up time: large apps can take dozens of seconds to start. For known spikes (a ticket
  sale opening at 10:00 with the surge from about 9:55) pre-scale in the cloud or
  pre-provision on-premise.

## Capacity worksheet (for `scaling.md`)

| Item | Value | Source |
|---|---|---|
| RPS average / peak | | `capacity rps` |
| Per-component p50 / p95 / p99 latency | | traces |
| I/O-bound or CPU-bound | | profiling |
| Threads needed | | RPS × latency |
| Threads per instance | | runtime config |
| Instances | | `capacity instances` |
| Time to add an instance | | ops |
| Infra cost per month / share of revenue | | finance |
