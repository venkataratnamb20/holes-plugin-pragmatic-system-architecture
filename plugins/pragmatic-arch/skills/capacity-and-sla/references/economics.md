# Economics: payback, scale versus extract, licences, component share, runway

Commands below omit the launcher prefix; run them through the launcher exactly as the CLI
calls in this skill's SKILL.md show. Money is a plain number in the project's currency.

## Migration payback (book, Step 7 Growth)

Re-architecture is justified only when its savings repay the migration within an acceptable
period, counting the extra cost of running a distributed system.

| Symbol | Meaning |
|---|---|
| C0 | current monthly running cost |
| C1 | monthly running cost after the change |
| S | monthly saving, C0 - C1 |
| M | one-time migration cost, including refactoring code into cohesive modules first |
| A | added monthly cost of distribution (operations, monitoring, network, on-call); the book names it without a figure |

Payback months = M / (S - A). Reject the change when S <= A, or when the payback is longer
than the business accepts.

Book example: running cost falls from 30,000 to 15,000 a month; migration costs 500,000;
payback is about 33 months (close to three years) before any distributed-operations cost.
The book treats this as a cautionary result, not an approval.

```bash
economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000
economics payback --current-monthly 30000 --new-monthly 15000 --migration-cost 500000 --extra-monthly 3000
```

Before running the numbers: has the current architecture been scaled to its economic limit
(threads, instances, indexes, queries, replicas, partitioning)? Fixing one bottleneck often
avoids the migration entirely (skill `scaling-ladder`).

## Scale the whole application or extract the hot module (book, Step 4)

When one module drives scaling, compare scaling copies of the whole application with scaling
only that module.

Book example: 200 extra instances are needed. A whole-application instance costs 50 a month,
a module-only instance 5. Saving: 9,000 a month (108,000 a year). Extraction costs 10,000,
so year one nets almost 100,000 (about 98,000). Rule of thumb: if extraction costs more than
about a year of what whole-application scaling costs you, it rarely makes sense. The bigger
the application, the less sense whole-application scaling makes.

```bash
economics payback --current-monthly 10000 --new-monthly 1000 --migration-cost 10000
```

Here C0 is 200 whole-application instances at 50 and C1 is 200 module instances at 5.
Also weigh: instance start-up time (large applications take dozens of seconds, so pre-scale
before known peaks such as a ticket sale opening at a fixed time) and the complexity of
operating many instances.

## Licence break-even (book, Step 3)

How many licences must be sold to pay for a component? Licences = ceil(component cost /
licence price). Book example: a component costing 1,000 with licences at 100 needs 10
licences.

```bash
economics license --component-monthly 1000 --license-price 100
```

## Component cost share (book, Step 3)

Express a new component's monthly cost as a share of the current monthly running cost:

| Share | Reading (book) |
|---|---|
| 100% (100 against 100) | doubles the bill: think about it for days |
| 10% (100 against 1,000) | still a lot |
| 0.1% (100 against 100,000) | negligible: just add it if it solves a real problem |

```bash
economics component-share --component-monthly 100 --running-monthly 1000
```

Also count the learning cost (team skills in the competency matrix) and beware first-year
cloud credits that hide the real bill. Start with minimum infrastructure.

## Scaling runway (book, Step 6 stress testing)

Stress tests find the breaking point: the maximum load the architecture handles. Runway =
(breaking point - current load) / growth per month, with linear absolute growth.

Book example: breaking point 30,000 concurrent users, 10,000 today, growing by 1,000 a month:
20 months, close to two years. Start planning the upgrade at about 23,000-25,000 users
(roughly 77-83% of the breaking point), or earlier if growth accelerates five- to tenfold.

```bash
capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 1000
capacity runway --breaking-point-users 30000 --current-users 10000 --monthly-growth-users 5000
```

The output also lists the planning-trigger band and the runway if growth accelerates five- or
tenfold (4 and 2 months here). Record runway and planning trigger in the stress-test record (`testing.md`) and as a
revisit trigger in the stage record.

## Downtime cost

See `availability.md` (`sla downtime-cost`): yearly cost of the downtime each SLA allows,
compared with the infrastructure cost of the extra nine.

## Spend as if it were your own money

Every proposal states its measurable benefit and its cost. Teams spending around 100,000 a
month on infrastructure often cut 60-80% after a reassessment; one consulting case could have
cut 90%. Small overruns are harmless; order-of-magnitude surprises are not.
