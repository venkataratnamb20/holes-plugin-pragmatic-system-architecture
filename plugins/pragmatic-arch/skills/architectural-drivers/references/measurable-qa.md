# Making quality attributes measurable

A quality attribute only steers decisions when someone can check it. The book's examples
always pair a target with a condition ("at least 99.5% of the year", "a report within 7 s at
peak"). Use this template for every QA.

## Template

```
QA-n  [quality]: [metric] [operator] [target] [unit] [condition / scope]
      source: [who asked]   verification: [how we will know]   priority: [high|medium|low]
```

- **metric:** what is measured (availability, p95 latency, error rate, recovery time).
- **operator and target:** `>=`, `<=`, with a number.
- **unit:** percent per year, ms, requests per second, minutes, hours.
- **condition / scope:** which operation, at what load, during which hours, for which users.
- **verification:** monitoring metric, load test, architecture test, audit.

In the `drivers` block the `statement` holds the human sentence and `measure` holds the
compact form, for example `"measure": "p95 <= 800 ms at 20 RPS (slot search)"`.

## Rewriting vague words

| Heard | Ask | Example rewrite (original scenario) |
|---|---|---|
| "fast" | Which operation? Which percentile? Under what load? | slot search p95 <= 800 ms at the evening peak of 20 RPS |
| "scalable" | From what load to what load, by when, at what cost? | handles 3x today's peak with no code change, by adding instances |
| "highly available" | Which percentage, measured over what period, during which hours? | >= 99.5% per year for booking; reporting may be down for 1 hour a week |
| "robust" / "reliable" | Which failures must it survive? How much data may be lost? | no confirmed booking lost after a crash; recovery within 30 minutes |
| "secure" | Which data, which attackers, which evidence? | member data encrypted at rest; yearly penetration test with no high findings open beyond 30 days |
| "maintainable" | Which change must stay cheap? | adding a new membership type takes under two days of work in one module |
| "user-friendly" | Which task, which users, which success rate? | a first-time member completes a booking in under 2 minutes |
| "ASAP" | Which date, and what happens if we miss it? | BC time: live before the season start in 10 weeks |

## Examples per quality attribute

| Sub-type | Measurable form |
|---|---|
| availability | `>= 99.9% per year` (about 8.8 hours of downtime a year with a 365-day year) |
| performance | `p95 <= 1 s for appointment search at 25 RPS` |
| scalability | `peak of 60 RPS (3x today) with linear instance growth` |
| maintainability | `a typical feature touches one module; lead time under 3 days` |
| complexity | `one deployment unit; no more than 3 infrastructure components` |
| reliability | `zero lost payments; failed messages retried up to 5 times, then parked for review` |
| security | `no secrets in the repository; dependency scanning blocks known critical CVEs in CI` |
| usability | `95% of bookings complete without contacting support` |
| portability | `no provider-specific service in domain code; a second cloud region possible within a quarter` |

Numbers in the availability row must come from the calculator, never from memory:
`sla downtime --availability 99.9` (run through the launcher in SKILL.md). Add
`--convention book` only when reproducing the book's printed figures.

## Percentiles, not averages

An average hides the slow requests: requests of 10 ms and 100 ms average to 55 ms, which
describes neither. State performance targets as percentiles (p95, p99) and name the load at
which they must hold. A target without a load condition cannot be tested.

## Availability needs a money anchor

Choosing nines is a cost decision. Ask what a minute of downtime costs (lost transactions,
penalties, reputation) and compare the yearly downtime cost per candidate SLA with the extra
infrastructure each additional nine needs (skill `capacity-and-sla`, `sla downtime-cost`).
A niche shop with loyal customers may live with 99%; a system earning a lot per minute needs
four nines or more, with failover and fallback infrastructure.

## Deprioritised qualities

Write down the qualities you deliberately rank low ("portability: low, single cloud
accepted"). It prevents later gold-plating and makes the trade-off explicit.

## Checks before saving

- Every QA has metric, target, unit and condition.
- Every target is achievable with the constraints (budget, team, infrastructure); if not, a
  trade-off record exists.
- Every QA has a verification method that Step 6 can turn into a test or a monitor.
