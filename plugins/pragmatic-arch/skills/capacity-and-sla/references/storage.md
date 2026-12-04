# Storage: worst case, growth and cost

Commands below omit the launcher prefix; run them through the launcher exactly as the CLI
calls in this skill's SKILL.md show. Units are decimal: 1 GB = 1,000 MB, 1 PB = 1,000,000 GB.

## Worst case per user (book, Step 3)

Formula: storage = users x items per user x maximum item size.

Plan for the worst case: assume every user uploads, and every item has the maximum size.
Planning for half the users uploading is the optimistic mistake the book warns about.

| Book example | Inputs | Result |
|---|---|---|
| Profile photos | 10,000 users x 1 photo x 5 MB | 50 GB |
| Songs | 10,000 users x 10 songs x 3 MB | 300 GB |

```bash
capacity storage --users 10000 --items-per-user 1 --max-item-bytes 5000000
capacity storage --users 10000 --items-per-user 10 --max-item-bytes 3000000 --cost-per-gb-month 0.01
```

Where the inputs come from: ask prospective users how many items they would keep, or
inspect comparable sites; enforce a maximum upload size in the product so the worst case
really is bounded.

## Cost (book)

Monthly cost = stored GB x price per GB-month. Book example: 5,000,000 GB at 0.01 per
GB-month is 50,000 per month. Add `--cost-per-gb-month` to any storage command to get it.

## Growth over years (plugin form)

For records that accumulate (orders, events, logs), the calculator also accepts a flow form:
records per day x bytes per record over a number of years, with optional yearly growth of
the daily volume and a replica count (each replica stores a full copy).

```bash
capacity storage --records-per-day 50000 --bytes-per-record 2000 --years 3
capacity storage --records-per-day 50000 --bytes-per-record 2000 --years 3 --yearly-growth 0.2 --replicas 2 --cost-per-gb-month 0.1
```

This form is a plugin generalisation; the book's own formula is the per-user worst case.

## Questions to ask

- What file types and sizes are stored? What is the maximum upload size?
- How many items per user, now and as users grow?
- How long is data retained? Is there a lifecycle rule (archive, delete)?
- How many copies exist (replicas, backups, other regions)?
- Which data grows with users, and which with time (logs, events)?

## Pitfalls (plugin signals)

- No maximum upload size: the worst case is unbounded.
- No retention or lifecycle rules for files and logs: costs grow forever.
- Debug-level logging in production configuration: log storage dwarfs business data.

## Revisit

Recompute as users grow and at each evolution stage; put the command and the result in
`environment.md` (Numbers table).
