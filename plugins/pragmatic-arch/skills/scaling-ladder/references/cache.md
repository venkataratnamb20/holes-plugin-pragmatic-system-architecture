# Cache: the last rung

A cache is an in-memory store checked before the database: return on a hit, query the database
on a miss. It cuts database round-trips, but it is one more component that raises complexity
and the entry threshold for newcomers. Caching is often overused.

## When it is justified

All of these hold:

1. The database rungs are exhausted (indexes, queries, vertical, replicas, partitioning where
   relevant) — say which and with what result.
2. Scaling cost starts to threaten the business (e.g. infra spend rising toward a painful share
   of revenue).
3. The data is read often and changed rarely.

Put the cost in proportion before deciding:

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 400 --running-monthly 30000
```

A component that costs about as much as everything already running deserves days of thought;
one that adds a fraction of a percent can simply be added. Either way, write the ADR.

## Decide before building

- **What**: which keys/objects, their read and write frequency.
- **Expiration**: TTL per data type.
- **Consistency with the source**: invalidate on write, write-through, or accept staleness up
  to the TTL; who is allowed to see stale data.
- **Persistence and rebuild**: not every provider can back data up to disk; plan how the cache
  is rebuilt from the database after a restart or failure, and whether the database can take
  the load during the rebuild (cold start).

## Sizing

Instances = max(ceil(data ÷ memory per instance), ceil(RPS ÷ RPS limit per instance),
ceil(clients ÷ client limit per instance)) — the combined form is a plugin addition.

Book examples: 10 GB of data on 6 GB instances → 2 instances; 1,000,000 RPS at 100,000 per
instance → 10 instances; more than 20,000 connected clients → a higher tier or more instances.

## Cache card (for `scaling.md`)

| Item | Value |
|---|---|
| Data cached | |
| Reads / writes per second | |
| Size, RPS, clients vs per-instance limits → instances | |
| TTL | |
| Invalidation strategy | |
| Persistence or rebuild path | |
| Cheaper options exhausted (rungs and results) | |
| Monthly cost and share of running cost | |
| ADR | |

## Pitfalls

| Pitfall | Signal | Remedy |
|---|---|---|
| Cache first | Redis/Memcached added before any index or query work | climb the ladder first |
| Caching volatile data | high write rate on cached keys, frequent invalidations | cache read-heavy data only |
| No expiry or invalidation | keys without TTL; writes that never touch the cache | define TTL and invalidation |
| No rebuild path | outage after a cache restart; database overwhelmed on cold start | warm-up and rebuild plan |
| Cache as the source of truth | data only in the cache | the database stays authoritative |
