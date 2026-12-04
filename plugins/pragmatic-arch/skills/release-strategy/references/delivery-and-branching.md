# Automation level, pipeline, branching and collaboration

## Continuous deployment vs continuous delivery

| | Continuous deployment | Continuous delivery |
|---|---|---|
| Path to production | every commit to trunk that passes automated checks goes live; no human step after the push | same pipeline, but promotion is triggered by a person (button) or a schedule (e.g. daily) |
| Core discipline | automated checks you trust; observability that spots bugs before customers do | always deployable: the build stays green; whoever sees red fixes it now |
| Fits | high automation maturity, appetite for small frequent changes | compliance or per-version audit, a business that prefers one go-live slot a day, a culture in transition |

Forces against full automation: compliance (manual checks or an external audit per version),
risk appetite (each company sets its own threshold and you respect it), culture (the shift
takes time). Hybrid: full automation plus short-lived branches with pull requests.

In continuous delivery, still deploy **to staging on every change**: acceptance tests run on a
real environment and the team practises deploys and rollbacks.

## Pipeline spec

1. Build.
2. Unit tests.
3. Integration tests (real infrastructure, see `testing-strategy`).
4. Static analysis of code and infrastructure-as-code; dependency and secret scanning.
5. Other checks (architecture tests, licence checks).
6. Deploy the **production candidate** with 0% traffic.
7. Acceptance / smoke tests of the business-critical processes against it.
8. Promote (automatically for continuous deployment; by a person or schedule for delivery).
9. Watch the rollout (canary/rolling/blue-green signals) and roll back fast.

Red builds are never tolerated: `continue-on-error: true` (GitHub Actions) or
`allow_failure: true` (GitLab) on test jobs is reported as `REL-RED-BUILD-ALLOWED`; a missing
pipeline is `REL-NO-CI`.

## Introducing continuous deployment without breaking trust

The book's warning: a company releasing twice a year copies a competitor that ships 1,000+
times a year (no PRs, pairing or mobbing straight to trunk, everything automated, minor bugs
fixed within hours). Switched overnight, customers get angry about unapproved updates,
testers and release managers lose their roles, developers lose their QA safety net.

Right order:

1. Change the team's practices: pairing, mobbing, swarming, small planned changes, automated
   checks.
2. Change the organisation.
3. Change how you work with customers until they trust that you ship reliably, listen and fix
   fast.

## Branching model

| Model | Notes |
|---|---|
| Long-lived branches (a week or more, huge PRs) | the smell: a PR with dozens of files gets rubber-stamped; knowledge silos grow |
| Short-lived branches | merged and closed within hours, at most 1–2 days; a stepping stone to trunk, and a valid end state for regulated environments, experiments and open source |
| Trunk-based (pure) | no side branches; real-time review by pairing or mobbing; small commits several times a day; CI on each; deploy on green |

The team sets the maximum lifetime; if it sits near 2 days, keep shortening it. Hide
incomplete work behind flags. `HIS-LONG-BRANCH` reports branches and merges older than the
configured limit (default 2 days; severity grows past 14).

## Splitting work into short-lived branches

1. Analyse and split: one subtask = one branch, so people work in parallel (swarming helps).
2. Newly discovered work = a new branch.
3. At most 1–2 days per branch; the author aims for 4–6 hours.
4. Small PRs get real reviews, sometimes in about 10 minutes.
5. One area of change per branch: an unrelated refactor (moving 20 files to a new namespace)
   gets its own branch.

Book example, a file-download feature in subtasks of about 1–6 hours: icon design; icon in
the row without action; business rule 1; business rule 2; link generation; wiring the rules
to generation; endpoints; click triggers the download.

## Collaboration

- **Swarming**: at least 3 people (or the whole team) analyse and plan one feature, then split
  it into parallel subtasks; with 2 people a dominant voice biases the result.
- **Pair / mob programming**: 2 or more people on one task and one (possibly shared virtual)
  machine; review happens in real time and roles rotate; can replace PRs entirely.
- Rotate pairs often (repeating `Co-authored-by` pairs for months form pair silos); try
  cross-role pairs (developer + designer or PM).

## Feature-flag register

| Key | Purpose (early adopters / A/B / timed reveal / kill switch) | Audience % | Owner | Created | Removal date | Status |
|---|---|---|---|---|---|---|

`REL-STALE-FLAG` reports flag keys untouched for longer than the configured limit (plugin
default 90 days). Remove flags once a feature is fully released.

## Skill-matrix check before raising automation

| Practice | People OK or Expert | Enough? (plugin default: at least half the team) |
|---|---|---|
| continuous delivery | | |
| continuous deployment | | |
| blue-green / canary | | |

The book's case: basic 5, blue-green 4, continuous delivery 3, canary 2, continuous
deployment 1 (of 5) → basic now, blue-green next, continuous delivery with one off-hours
deploy a day.
