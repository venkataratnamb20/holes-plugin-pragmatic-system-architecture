# `docs/architecture/tech-debt.md` template

Field schema is a plugin addition built from the book's examples. Keep one row per item;
never delete repaid rows — move them to the repayment log so the ratio can be measured.

````markdown
# Technical debt register

Repayment ratio: 1 debt item per 5 features (book example; agreed with <who> on YYYY-MM-DD)
Review cadence: every <sprint / two weeks / month> · Owner: <team>
Actual ratio last period: <repaid> : <features> (source: register | commit labels)

## Open items

| ID | Title | Category | Shortcut taken and why | Accepted risk | Business consequence if never repaid | Repayment trigger | Effort | Status | Opened |
|---|---|---|---|---|---|---|---|---|---|
| TD-1 | Hard-coded storage key | hard-coded values | key in config to hit the MVP date | repo leak exposes storage | anyone with the code can read or delete customer files | right after the MVP release | 0.5 d | open | YYYY-MM-DD |
| TD-2 | Load test deferred | testing | no load tests before launch (from the testing block) | slow under the first big campaign | lost sales during peaks | before the first marketing campaign | 3 d | open | YYYY-MM-DD |

Categories: hard-coded values · manual deploy · cohesion · duplication · monitoring ·
testing · security (baselined findings) · other.
Repayment triggers: after the MVP · in the coming weeks · right after release <x> ·
after N months · when <measurable condition>.
Status: open · scheduled · in progress · repaid · dropped (with reason).

## Repayment log

| ID | Repaid on | Change / PR | Notes |
|---|---|---|---|

## Business-risk summary for decision-makers

<three to five sentences, business terms only, top items and what the ratio costs>
````

## Filling it

- Pre-fill rows from: the `testing` block's `deferred_tests`; `.pragmatic-arch/baseline.json`
  entries (one row per accepted rule/category, not per fingerprint); MVP shortcuts named in
  ADRs and `evolution.md`; to-do or hack comment markers the user confirms as deliberate.
- Give every row an ID (`TD-N`, never reused), a repayment trigger and a business
  consequence; a row without them is a note, not debt management.
- When an item is repaid, record it in the log with the change that repaid it, and
  recompute the actual ratio.
