# Load and stress testing

Load testing checks behaviour under the EXPECTED traffic for a set period (ramp up, plateau,
ramp down). Stress testing checks behaviour under EXTREME conditions: a sudden spike of 2× or
more of usual traffic, or load raised step by step until the breaking point — the most the
architecture can handle. Together they are performance testing.

## What to load-test

- The heaviest-used areas first; usage is uneven (ticket purchase and payment are heavy;
  registration and password changes are light).
- Unreleased app: predictions (a device maker may know 5,000 devices sync at 3 pm; a startup
  often cannot). Released app: real usage data shows the bottlenecks.
- Per area, script a realistic user journey (e.g. home → search event → event page → ticket
  count → checkout → pay), not a uniform hit on every endpoint.

## How much load

- Target users per area = expected concurrent users × 1.2–1.3 (20–30% headroom).
  Book examples: 10,000 expected → test 12,000–13,000; 25,000 → 30,000–32,500.
- This headroom is for the load test itself; Step 3's 3× (2–5×) peak factor is a capacity
  planning check, not the load-test target.
- Time box: about 30 s per test, the whole run 10–15 minutes.
- Model bursts, not averages: 15,000 users chasing a 70%-off item do not arrive evenly over
  15 minutes; most come in the first seconds. Plugin arithmetic: if 60% arrive within 10 s,
  that is 9,000 users in 10 s, about 900 arrivals per second, against about 17 per second if
  spread over 15 minutes. Size for the arrival rate.
- Pass criteria (plugin addition): p95 latency, error rate and throughput against the
  drivers' quality-attribute targets (e.g. "under 1 s" from `drivers.md`).

## When to load-test (tie it to the release block)

| `release.automation` | Where load tests run |
|---|---|
| continuous-deployment | in the pipeline on every change to production — only workable with properly modular code, so only the changed areas are tested |
| continuous-delivery | when a deployment is triggered and the candidate is ready (nightly, weekly) |
| manual / scheduled releases | before each release in staging or UAT, several times a year |

Load tests are repeatable and ideally run for every production change; a one-off test goes
stale with the next feature.

## Skipping performance tests (risk acceptance)

Acceptable with low expected traffic and a looming deadline, as an explicit decision: record
it in `deferred_tests` and the debt register, with the consequence (the app may become
unresponsive if traffic beats the forecast) and the repayment point (e.g. run load tests
once, then wire them into the pipeline after the MVP — the book's case).

## Stress testing

Not frequent: it is expensive and validates rare conditions. Run it:

1. before the MVP release, to know the limits;
2. before peak events (Black Friday, Cyber Monday, a big ticket sale);
3. after shipping a feature expected to be heavily used;
4. periodically, from once or twice a month to a few times a year, tuned by observation.

Procedure: reuse the load scenarios → spike profile (≥ 2× normal: does it cope, and for how
long?) → step profile up to the breaking point → record maximum capacity, scaling speed and
cost → compute the runway and the planning trigger → repeat on the triggers above. A shift-left
variant from the book's evidence: compress a full day's load into one hour (24×).

Stress tests reduce risk; they cannot predict every scenario. Spike or breakpoint scenarios in
per-commit workflows are an anti-pattern (expensive, slow).

## Capacity runway

runway months = (breaking point − current load) ÷ monthly growth (linear, book example).

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 1000
```

Book example: 30,000 maximum, 10,000 now, +1,000 a month → 20 months; start planning the
upgrade around 23,000–25,000 users (roughly 77–83% of the maximum) or as soon as growth speeds
up 5–10×. (Plugin arithmetic: at +5,000 a month the runway shrinks to 4 months.)

## Load-test plan (table)

| Area | Evidence (prediction / production data) | Journey | Expected concurrent | Headroom | Target | Burst profile | Per test | Run budget | Environment | Trigger | Pass criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|
| checkout | Black Friday 2025 peak | home → search → product → cart → pay | 10,000 | 25% | 12,500 | 60% in first 10 s | 30 s | 12 min | staging | per candidate | p95 < 1 s, errors < 1% |

## Stress and capacity record

| Date | Profile (spike/step) | Breaking point | Current load | Growth/month | Runway | Planning trigger | Scaling speed and cost | Next trigger |
|---|---|---|---|---|---|---|---|---|

## Signals of weak performance testing

- No k6, Locust, JMeter, Gatling, NBomber or Artillery files, or none referenced by CI.
- Scripts hit every endpoint uniformly with no journeys; only constant-rate executors.
- Per-commit runs far longer than ~30 s per test (plugin default: > 5 min is a smell).
- Load tests run once before launch and never again.
