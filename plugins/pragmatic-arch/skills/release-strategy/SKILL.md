---
name: release-strategy
description: "Use when choosing how to ship: basic, blue-green, canary or rolling; zero-downtime releases and rollback; migrations that rename or drop columns (expand/contract); continuous delivery vs deployment; feature flags; branch lifetime; or a post-mortem."
user-invocable: false
---

# Release strategy (book Step 5)

Goal: agree how often new versions reach users and how they get there (cadence, deployment
strategy, automation level, compatibility policy, branch and incident practices), tested
against this project's drivers and recorded with an evolution path.

## Hard rules

1. **Deploying is not releasing.** Deploy often; reveal features when the business wants
   (feature flags: all users, a subset, nobody). Hiding a feature must never reduce how often
   you deploy.
2. **Rank the simplest sufficient strategy first** (basic → blue-green or rolling → canary).
   Canary is recommended only when the business clearly gains from gradual exposure to real
   users; never rank canary, continuous deployment or extra tooling first by default.
3. **Eliminate before choosing.** Book rules: one production instance → no rolling; low team
   skill or no infrastructure → no canary and no continuous deployment. Plugin-derived rules,
   always labelled "(plugin rule)": SLA ≥ 99.9%, users in 3+ time zones, no off-hours window,
   or deploy downtime over the budget → no basic (the book's big-bang anti-pattern); compliance
   or a risk-averse business → continuous delivery, not deployment; canary needs a clear
   business gain and per-version observability. Off-hours window + small user base + modest
   SLA → basic is acceptable. Blue-green rolls back smoothly mainly without DB changes.
4. **Check the downtime budget with numbers**: expected deploy downtime per year vs what the
   SLA allows. Never promise an SLA the release strategy cannot meet.
5. **Whenever two versions run at once** (blue-green, canary, rolling, a rollback), every
   breaking change is split into compatible steps (parallel change, also called
   expand/contract), one version per step, each with its own rollback, a backup before any
   irreversible step, and never "stop writing" and "drop" in the same version.
6. **Automation fits the context, not dogma.** Continuous deployment is the top of the
   ladder, not a requirement; compliance, risk appetite and culture can make continuous
   delivery the right end state. In continuous delivery, still deploy to staging on every
   change and keep the build green.
7. **Short-lived branches**: merged within 1–2 days at most (the author aims for hours), one
   area of change each, incomplete work behind flags.
8. **Rollback is the default** when a basic deploy fails in its window; abort a canary on
   significant issues; fix forward only for an issue found after a full canary rollout.
9. **Incidents**: all hands on deck, blameless, then a post-mortem with an owner per action.
10. **Rare releases need a real reason** (safety-critical validation, a mandated release
    train). For a non-critical web app, "we are special" is usually an excuse; then aim to be
    able to ship at any time and shorten lead time step by step.

## Procedure

1. **Load inputs** from the blocks: `environment` (sla, time_zones, team_size, competency,
   infra_team, regulation, rps), `deployment` (`instances`), `drivers`. Ask only for gaps:
   users and their time zones, a real off-hours window, whether the SLA covers only business
   hours (the answers' `operating_window`), the platform (Kubernetes, ECS and App Service roll
   natively), compliance, traffic routing and per-version observability.
2. **Team skill matrix**: people × {basic, blue-green, canary, continuous delivery,
   continuous deployment}, Expert / OK / No idea, total = OK or better.
3. **Classify facts as drivers** (QA, BC, TC) and pick the key ones (often availability,
   cost-efficiency, simplicity).
4. **Brownfield**: detect the current setup with
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan release history --format json` — metrics
   `deploy_strategy`, `automation`, `releases_per_month`, `branch_lifetimes`, `dora`;
   findings `REL-NO-CI`, `REL-BREAKING-MIGRATION`, `REL-STALE-FLAG`,
   `REL-RED-BUILD-ALLOWED`, `HIS-LONG-BRANCH`, `HIS-CADENCE` (info: tags are not deploys).
5. **Eliminate and rank**: write the answers file
   ([references/answers-schema.md](references/answers-schema.md); keep it at
   `docs/architecture/release-answers.json` only when the project is opted in and the user
   wants the evidence kept, otherwise use a temporary file) and run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide release --answers docs/architecture/release-answers.json`.
6. **Downtime budget**: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.5`
   and `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla budget --availability 99.5 --deploys-per-month 20 --downtime-per-deploy-min 5`
   (replace with the project's numbers). For an SLA scoped to business hours add
   `--hours-per-day H --days-per-week D`, and `--deploys-outside-window` when deploys run in
   the off-hours gap:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla budget --availability 99.9 --deploys-per-month 20 --downtime-per-deploy-min 5 --hours-per-day 14 --days-per-week 6 --deploys-outside-window`.
7. **Choose with the business**: the simplest remaining strategy, the cadence and default
   deploy slot, the always-deployable posture, the evolution path (e.g. basic now →
   blue-green after the MVP) and the trigger for the next step.
8. **Compatibility policy and flags**: `db_compat_policy` (parallel change for every
   breaking schema or API change), flag tool and register with owners and removal dates.
9. **Automation and pipeline**: continuous deployment vs delivery, production candidate with
   0% traffic, acceptance/smoke on critical processes, security scanning in CI.
10. **Branching, review and incidents**: maximum branch lifetime, pairing or PRs, the
    post-mortem template.
11. **Record, once the user agrees**: hand the ADR to the `architecture-decision-log` skill
    (`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Release with basic deployment, blue-green after MVP"`,
    filled from [references/adr-template.md](references/adr-template.md); supersede an
    existing release ADR instead of duplicating it), and write `docs/architecture/release.md`
    with the block below.

Sub-tasks: **parallel-change plan** for a named change →
[references/parallel-change.md](references/parallel-change.md); **post-mortem** →
[references/postmortem.md](references/postmortem.md).

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan release history --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide release --help
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" decide release --answers docs/architecture/release-answers.json --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.5
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla budget --availability 99.5 --deploys-per-month 20 --downtime-per-deploy-min 5
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "Release with basic deployment, blue-green after MVP"
```

`decide release` prints allowed strategies ranked simplest-sufficient first, each eliminated
option with its rule and source (`book` or `plugin-default`), the downtime-budget check and
the automation recommendation. If `--help` and the reference disagree, `--help` wins.

## Artifact: `docs/architecture/release.md`

Human sections (cadence and slot, strategy now and next with its trigger, automation and
pipeline, visibility and flags, compatibility policy, branching and review, rollback policy,
incident practice, budget check) plus exactly one block, read by `journey`, `stage` and the
testing skill (load-test cadence, smoke gate):

```pragmatic-arch release
{"strategy": "basic", "automation": "continuous-delivery",
 "cadence": "daily, outside business hours", "db_compat_policy": "parallel-change"}
```

`strategy`: basic | blue-green | canary | rolling. `automation`: continuous-deployment |
continuous-delivery | manual.

## Read when…

- [references/strategies.md](references/strategies.md): comparing the four strategies,
  prerequisites, costs, risks, rollback vs fix forward, canary signals, cadence models,
  budget arithmetic.
- [references/answers-schema.md](references/answers-schema.md): writing the answers JSON.
- [references/parallel-change.md](references/parallel-change.md): planning a breaking schema
  or API change version by version.
- [references/delivery-and-branching.md](references/delivery-and-branching.md): continuous
  deployment vs delivery, pipeline spec, introducing automation, short-lived branches, work
  splitting, pairing and swarming, flag register.
- [references/postmortem.md](references/postmortem.md): incident response and the blameless
  post-mortem template.
- [references/adr-template.md](references/adr-template.md): the Release Strategy ADR and
  `release.md`.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
