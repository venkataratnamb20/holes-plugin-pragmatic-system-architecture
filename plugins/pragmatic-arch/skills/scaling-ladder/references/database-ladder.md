# The database ladder

Climb in this order and stop at the first rung that restores the targets.

## 0. Classify the load

Reads, writes or both? Read/write ratio? Which read paths tolerate stale data? Is a single
table too big? Can the engine partition or shard?

## 1. Indexes (always first)

The author has often seen teams skip this rung and waste effort further up. Check every
foreign-key and filter column used by the hot queries; read the execution plans.

Signals: FK or filter columns without indexes in migrations; sequential scans on large tables
in the slow-query log.

## 2. Queries

ORM output and plain mistakes: N+1 queries (ORM calls inside loops), `SELECT *` on wide rows,
missing pagination, chatty lazy loading. Review the hot queries with colleagues. Rule out rungs
1 and 2 before any scaling.

## 3. Vertical scaling of the database

A larger instance (CPU, RAM, faster storage): no code change, quick, capped by the hardware and
increasingly expensive. Good while far from the ceiling.

## 4. Read replicas (reads dominate)

- A replica is a copy of the primary that takes part of the read traffic.
- Eventual consistency is the easy mode: replicas sync asynchronously and converge later; users
  may briefly see different data (the book's figure: a replica synced after 1 s shows a new
  comment, one synced after 5 s does not yet).
- Strong consistency through replicas costs delay, unavailability or extra complexity (read
  your own writes from the primary, session pinning, waiting for replication position). The
  book points to published engineering write-ups on replica read consistency.
- Route only stale-tolerant reads (reports, listings, search) to replicas; keep
  read-after-write paths on the primary.
- The book's Stage 3 case adds PostgreSQL read replicas.

## 5. Partitioning (one huge table)

- Split one big table into partitions on the SAME node so queries scan less data.
- Keys: range, category (list) or hash. Range and category keys skew (hot partitions); a hash
  of an identifier spreads rows evenly.
- Book example: hash(x) = 34x with 3 partitions → id 1 → 34 mod 3 = 1; id 2 → 68 mod 3 = 2;
  id 3 → 102 mod 3 = 0. The partition is computed on every insert.
- Engines support it natively (e.g. MySQL `PARTITION BY HASH`, PostgreSQL
  `PARTITION BY HASH`).
- Choose a database that can partition BEFORE you need it; retrofitting is painful.

## 6. Sharding (one node cannot cope)

- Partitions spread across SEVERAL nodes: near-unlimited throughput; the remaining nodes keep
  serving when some fail; suits millions of users.
- Same hashing approach with the shard count; routing usually lives in the application.
- (plugin note) Plain mod-N moves most rows when N changes; consider consistent hashing.
- Accept the routing complexity and cross-shard query limits explicitly in an ADR.

## Database scaling checklist (for `scaling.md`)

| Item | Answer |
|---|---|
| Load type (read / write / both), read:write ratio | |
| Index review done (date, who, result) | |
| Query review done (N+1, plans) | |
| Vertical headroom left (current vs largest tier, cost) | |
| Consistency need per read path (strong / stale OK, max lag) | |
| Replica count and acceptable lag | |
| Partition key (hash of which id) and engine support | |
| Shard key, shard count, routing location | |
| Next rung and its trigger | |

## Pitfalls

| Pitfall | Signal | Remedy |
|---|---|---|
| Scaling before indexing | replicas or shards while full scans persist | index and query review |
| Skewed partition key | `PARTITION BY RANGE/LIST` on tenant or category; uneven partition sizes | hash an identifier |
| Partition-hostile store | engine without partition support, no ADR about it | check at selection time |
| Replicas for read-after-write paths | users do not see their own changes | read those paths from the primary |
