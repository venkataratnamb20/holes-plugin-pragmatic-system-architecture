---
name: engineering-practices
description: "Use when discussing delivery performance or team process: DORA metrics, lead time, deploy frequency, vertical slices, knowledge silos, developer carousels, or tracking and budgeting technical debt. DORA proxies from git via `pa scan history`."
user-invocable: false
---

# Engineering practices (book Extra 1 and the Epilogue)

Goal: decisions about delivery rest on numbers, features ship as thin slices that are
validated with real users, technical questions get settled daily, and technical debt is
recorded and repaid continuously.

## Hard rules

1. **The four DORA metrics travel together**: deployment frequency, lead time for changes,
   time to restore service, change failure rate. Never judge a team, a tool or a proposal
   on one of them (rare deploys make the failure rate look great).
2. **Git gives proxies, not DORA.** Tags or merges are not deployments; reverts and hotfixes
   only approximate failures; restore time is unknown without incident data. Say which
   numbers are proxies and what data would replace them.
3. **Every proposed change states a measurable benefit** (e.g. maintenance cost down 15% a
   month) — this applies to the plugin's own recommendations too.
4. **Ship features as vertical slices** (UI + API + infrastructure, usable for one real
   task) and decide after release: success → stop, partial → next slice, failure → drop.
   Product slices are not the same thing as the Vertical Slice Architecture code layout.
5. **Technical debt is a conscious shortcut, not a bug.** Record it when it is taken, with
   the accepted risk and a repayment trigger; keep bugs in the bug tracker.
6. **Repay debt continuously at a fixed ratio** (book example: one debt item per five
   features, 1:5), and explain it to managers as business risk, not as code quality.
7. **The developer carousel is voluntary**, leaderless and daily; never make it mandatory;
   drop it if the team sees no value.
8. **No blame.** Post-mortems focus on prevention (the `release-strategy` skill has the
   template).

## Procedure

**Metrics** ([references/dora-metrics.md](references/dora-metrics.md))
1. Run `scan history`; read `metrics.dora` (proxies) and the cadence/silo findings.
2. Ask for real deploy events and incidents if they exist (CD logs, incident tool).
3. Present all four together, with caveats and one improvement target each; pick what to
   automate next (tests, approvals, restore).

**Slicing a feature** ([references/vertical-slices.md](references/vertical-slices.md))
1. List the wish-list scope without committing to it.
2. Pick the first real user task from market signals or usage data.
3. Define slice 1 as the smallest end-to-end flow a user can finish; check it with the
   "could I describe it in a short user manual?" test.
4. Agree the validation metric and the success/partial/failure rule before building.

**Team technical questions** ([references/developer-carousel.md](references/developer-carousel.md))
- Propose a daily carousel when PRs need many review rounds, people are stuck for hours,
  or knowledge sits with one person (`HIS-SILO`); use round-based voting for choices.

**Technical debt** ([references/technical-debt.md](references/technical-debt.md))
1. Identify shortcuts as they are taken (and from scanner findings, baselines, deferred
   tests in the `testing` block).
2. Record them in `docs/architecture/tech-debt.md`
   ([references/tech-debt-template.md](references/tech-debt-template.md)).
3. Budget repayment at the agreed ratio; measure the actual ratio from the register or
   commit history.
4. Write the business-risk explanation for decision-makers.

**Reviewing proposals and plans** — run the ten lessons in
[references/epilogue-lessons.md](references/epilogue-lessons.md) as review prompts.

## `pa` calls

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history --path .
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history --path . --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" review --path . --out docs/architecture/review
```

`scan history` needs git (without it the analyzer reports an error entry and no findings).
Metrics used here: `dora` (`deploy_freq_per_week`, `lead_time_days_p50`,
`change_failure_rate`, `mttr` — `null` unless incident data exists),
`releases_per_month`, `active_authors_90d`, `commits_90d`, `hotspots`, `branch_lifetimes`.
Findings: `HIS-CADENCE` (info: tags are not deploys, and rare releases can be legitimate in
safety-critical contexts), `HIS-LONG-BRANCH`, `HIS-SILO`, `HIS-HOTSPOT`, `HIS-COCHANGE`.

## Artifact: `docs/architecture/tech-debt.md`

The debt register (ratio header, one row per item, repayment log). It has no
machine-readable block; it **reads** `deferred_tests` from the `testing` block of
`docs/architecture/testing.md` and turns each deferred test into a register entry.

## Read when…

- [references/dora-metrics.md](references/dora-metrics.md): the four metrics, the Team A vs
  Team B lesson, metrics to avoid, git proxies, the DORA report template.
- [references/vertical-slices.md](references/vertical-slices.md): slicing procedure,
  outcome rules, the upload example, slice plan template.
- [references/developer-carousel.md](references/developer-carousel.md): what, why, how,
  voting rounds and tie-breakers, decision log.
- [references/technical-debt.md](references/technical-debt.md): what counts as debt,
  examples and consequences, the 1:5 budget, explaining risk to managers.
- [references/tech-debt-template.md](references/tech-debt-template.md): the register file.
- [references/epilogue-lessons.md](references/epilogue-lessons.md): the ten lessons as
  review prompts.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
