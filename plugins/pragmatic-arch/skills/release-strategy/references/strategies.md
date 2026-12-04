# Deployment strategies, elimination rules, cadence and the downtime budget

"Deployment strategy" here means how a new version is rolled out. (In Step 4 the same words
mean one deployment unit vs several.)

## The four strategies

| Strategy | How it works | Prerequisites | Cost / complexity | Risks | Pick when |
|---|---|---|---|---|---|
| **Basic** (big bang) | stop, update, restart, 100% of traffic on the new version; one version in production | an off-hours window, thorough testing, backups, a clear rollback plan | lowest; one version to support | full downtime every release; fixing forward under time pressure breeds mistakes; long outages eat the SLA budget | non-critical or intranet apps that can be down for a while; up to a few thousand users; one or adjacent time zones |
| **Blue-green** | deploy to the idle environment, verify (automated preferred, manual acceptable), switch all traffic; the old one stays as fallback; roles swap each release | two environments, a traffic switch, verification, a DB compatible with both versions | moderate; built into PaaS slots (e.g. Azure App Service, AWS Elastic Beanstalk) | everyone gets every change at once (use flags); DB compatibility takes real effort; rollback is smooth mostly when there are no DB changes | near-zero downtime at moderate cost; the benefits usually outweigh the complexity |
| **Canary** | new version beside the current one; a small slice (5, 10, 15% or a segment such as one location) grows step by step to 100% while health signals are watched | percentage or segment routing, observability per version, version management, multi-version compatibility | highest; the author's favourite, yet recommended only when the business clearly gains | rare issues can slip through the gradual rollout | early real-user feedback and incremental exposure bring big value, and the team and infra can carry it |
| **Rolling** | instances behind a load balancer replaced one at a time, each verified; exposure grows 1/N per step (3 instances: 33 → 66 → 100%) | multiple instances + load balancer, multi-version compatibility | moderate; reuses the instance pool | coarse control: no 5% or geo-targeted start | already running several instances; gradual exposure without routing infrastructure |

Feature flags work with every strategy: gradual rollout to subsets, early feedback, A/B tests,
a timed reveal, and an instant kill switch for a misbehaving feature without a rollback. Cost:
upkeep and cleanup (keep a register with owners and removal dates).

## Elimination rules and their source

Rule ids as `decide release` prints them:

| Rule id | Rule | Source |
|---|---|---|
| `single-instance` | one production instance → no rolling | book |
| `low-skill-canary`, `low-skill-cd` | fewer than a majority of the team OK or Expert → no canary / no continuous deployment | book (case + Step 3 majority rule) |
| `no-infra` | no existing infrastructure → no canary, no continuous deployment | book |
| `compliance` | per-version manual checks or audits → continuous delivery, not deployment | plugin rule (book force against full automation) |
| `risk-appetite` | business prefers scheduled go-lives → continuous delivery | plugin rule (book force against full automation) |
| `strict-sla` | SLA of 99.9% or more → no basic | plugin rule (book pitfall: big bang under a strict SLA) |
| `many-time-zones` | users in 3 or more time zones → no basic | plugin rule (book: basic suits one or adjacent time zones) |
| `no-off-hours-window` | no off-hours window → no basic | plugin rule (book prerequisite of basic) |
| `downtime-budget` | yearly basic-deploy downtime above the SLA budget → no basic | plugin rule (book: never promise an SLA the release strategy cannot meet) |
| `canary-no-gain` | no clear business gain from gradual exposure → no canary | plugin rule (book recommendation) |
| `canary-no-observability` | versions cannot be compared on errors, latency, usage, feedback → no canary | plugin rule (book prerequisite) |

Not eliminations, but stated in the output and the ADR: off-hours window + small user base +
modest SLA → basic is acceptable (book case); frequent DB changes → blue-green rollback is
smooth only with parallel change in place (book risk).

Ranking: among the survivors, simplest sufficient first. The book's case ended with basic now
and blue-green after the MVP.

## Rollback or fix forward

- A basic deploy fails inside its window → roll back, even when the fix looks like one
  configuration tweak.
- A canary shows significant issues during rollout → send all traffic back to stable.
- An issue appears only after a full canary rollout (rare) → ship a fixed canary candidate
  quickly instead of rolling back.

## Canary loop

1. Deploy next to the current version with 0% traffic (trigger on push or by hand); verify.
2. Route a slice: 5–15%, optionally one location.
3. Compare per version: 4xx/5xx (a few user errors are normal, a feature failing every time is
   not); feature-usage frequency (if stable users hit the catalogue about 1,000 times an hour
   and canary users only a handful, the canary is broken); latency in the same areas; user
   feedback.
4. Promote step by step to 100%.
5. Abort on significant issues; after a full rollout prefer a fixed canary to a rollback.

A canary without per-version metrics is flying blind (Argo Rollouts without `analysis`,
Flagger without `metrics`, metrics without a version label).

## Cadence models

1. 4–6 releases a year, each with about a month of preparation (manual QA, review, bug fixing).
2. Release trains: a bundle ships on a fixed date (e.g. every 2 months); late work waits.
3. 2–4 releases a month, often one per sprint.
4. Several a week, e.g. a daily release of the day's commits.
5. Several a day (hundreds to thousands a year): impossible without automation.

Forces: the domain (social media and e-commerce can ship many times a day); visibility
constraints such as campaigns, audits or monthly release notes (keep deploying, hide
features); safety-critical validation that takes weeks (continuous release impossible, but
stay able to ship as soon as approval comes); a company-wide release train; infrastructure
overhead (daily or three times a week can be enough). Decide together with non-technical
stakeholders.

Costs of rare releases: long feedback loops, large risky releases, drift against third-party
libraries, no fast path for critical fixes, slow lead times that demotivate developers,
competitors who adapt faster. For a legacy system, shrink lead time step by step (4 → 3 → 2
→ 1 weeks) and stop when it is enough.

## Downtime budget arithmetic

- Yearly downtime allowed = (1 − availability) × year length. Compute it, do not copy it:
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.5`
  (default 365-day year; `--convention book` reproduces the book's printed figures, which
  imply a slightly shorter year).
- Expected deploy downtime per year = releases per year × window length (plugin addition).
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla budget --availability 99.9 --deploys-per-month 8 --downtime-per-deploy-min 5`
  shows the share of the budget the strategy consumes; there, basic deploys alone use most
  of a 99.9% budget.
- Worked example (book context, plugin arithmetic): one 4-hour basic outage uses roughly a
  tenth of a 99.5% yearly budget.
- (plugin note) An off-hours window still counts against the budget unless the SLA excludes
  maintenance windows explicitly; check the contract wording.
- Cost of downtime per hour, when known, turns the choice into money: compare it with the
  cost of the next strategy up.

## Resilience after a major incident

Running on two cloud providers protects against a provider-wide outage, at the price of
extra infrastructure and new skills. Justified only when every minute down causes severe
financial loss.

## Questions to ask

- How often do customers need updates, and how often will they accept them? Must they approve?
- Do campaigns, release notes or audits control visibility? Is there a release train or
  change board? Is the product safety-critical or regulated?
- How long would a critical fix take to reach production today?
- What availability is promised, and how much of the budget does one deploy window use?
- How many users, in which time zones? Is there a real off-hours window?
- How many production instances? Existing infrastructure? PaaS slots? Percentage or segment
  routing? Per-version comparison of errors, usage, latency and feedback?
- Who has to work off-hours under the chosen strategy, and how will that need go away?
