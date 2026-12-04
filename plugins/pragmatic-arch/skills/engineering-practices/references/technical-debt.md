# Technical debt: record it, budget it, explain it

## What counts as debt

A conscious shortcut that trades future productivity for speed now. Like paying with a
credit card: acceptable if repaid regularly; the interest is the extra work later to
replace the quick solution. Debt that can no longer be repaid turns the system into
legacy. Debt is **not** the same as bugs — keep bug tracking separate.

Classify a candidate:
- Conscious shortcut with a known better solution → debt.
- Unintended defect → bug.
- Decision that was right then and is wrong now because the context changed → an evolution
  signal (the `evolutionary-architecture` skill); record it as debt only once the team
  decides to defer the change.

## The book's examples, their consequences and signals

| Debt | Consequence if never repaid | Detectable signal |
|---|---|---|
| Hard-coded values, including secrets | a stolen repository opens the database: data leak or deleted app | credential-like literals; connection strings with passwords (`exposed-secret`) |
| A manual step in an automated deployment | more manual steps pile up until a release takes over a week | "manually copy/edit/run" in deploy docs or scripts |
| A low-cohesion module extended under pressure | one entity or table grows to ~100 properties with contradicting validations; slow and costly | classes or migrations with very many fields; modules importing unrelated domains |
| Non-business code duplicated across services (e.g. error-handling middleware) | one change ripples to dozens of places and needs multi-team coordination | near-identical middleware under several services; same pin in many manifests |
| Missing monitoring | customers find the errors first, and leave | no observability dependencies; no health or alert config |
| (plugin) Markers piling up | debt accumulates unseen | rising counts of to-do, fix-me and hack comment markers |

Other sources to harvest into the register: baselined scanner findings
(`.pragmatic-arch/baseline.json`), `deferred_tests` in the `testing` block (Step 6 says
deferred load tests are debt), MVP shortcuts named in ADRs and stage records.

## Handling debt (procedure)

1. **Identify** shortcuts as they are taken, not months later.
2. **Record** each with the risk the team accepted and when it will be repaid: after the
   MVP, in the coming weeks, right after the release, after N months.
3. **Explain** it to decision-makers in business terms.
4. **Budget** repayment continuously at a fixed ratio under whatever method the team uses
   (Kanban, Scrum, XP). The book's example ratio: **1 debt item per 5 new features (1:5)**.
5. **Repay** regularly so temporary fixes don't pile up into legacy.

Options the book rejects: ignoring debt, and one big clean-up later.

## Measuring the actual ratio

- From the register: items repaid ÷ features shipped in the period.
- From history (plugin proxy): commits or merged PRs labelled as debt/refactor/chore versus
  feature (`feat:`) in the period, if the team uses Conventional Commits or labels. State
  that it is a proxy.
- Compare with the agreed ratio; if repayment lags, put the gap on the next planning agenda
  with the business-risk explanation.

## Explaining debt to managers

1. Explain what technical debt is; often it is simply not understood. The credit-card
   analogy works: speed today, interest tomorrow, bankruptcy (legacy) if never repaid.
2. Present each item's risk in business terms, never in code terms:

| Instead of | Say |
|---|---|
| "The secrets are hard-coded" | "Anyone who obtains a copy of the code can read customer data or delete the app" |
| "Deployment has manual steps" | "Each release costs N person-hours and the risk of a botched release grows every month" |
| "The Order entity has 90 fields" | "Changes in ordering take 3× longer than a year ago and break other features" |
| "No monitoring" | "Customers discover outages before we do; churn risk" |

3. Propose the fixed ratio and show its cost (one feature slot in six) against the risk.
4. Report repayment progress with the same numbers each period.

## Questions to ask

- Is this a conscious shortcut or a defect?
- Why did we take it, and when do we plan to repay it?
- What happens to the business if we never repay it?
- What repayment ratio do we commit to? Does management understand what debt is?

## Pitfalls

- No time ever for debt (only features while debt grows each month) → explain the risk,
  agree a ratio.
- Debt mislabelled as bugs → separate trackers.
- Unmanaged debt → legacy; the late options are expensive (a rewrite is almost never a good
  idea).
