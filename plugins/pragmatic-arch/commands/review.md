---
description: "Use to review an existing codebase's architecture: analyzers, specialist reviewers, prioritised plan, ADR drafts."
argument-hint: "[--quick|--deep]"
allowed-tools: Read, Grep, Glob, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:review — brownfield architecture review

Mode: $ARGUMENTS — `--quick` = no agents; empty = only the reviewers with work to do;
`--deep` = all five reviewers.

Load skill `pragmatic-arch:architecture-journey` (artifact map, how findings feed each step).
The reviewers preload their own step skills. Read-only apart from the report directory.

## 1. Analyze once
Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" review --path . --out docs/architecture/review` exactly
ONCE. It writes `docs/architecture/review/architecture-review.md` and `.json` (findings, stage,
journey) and refreshes the cache the SessionStart hook reads. Never re-run it in this command;
agents read the JSON (`results[].findings[]` with `step`, `severity`, `location`).

## 2. Choose reviewers
| Findings | Agent |
|---|---|
| Steps 2 and 4; Step 7 from `modules`, `database`, `messaging` | `pragmatic-arch:boundary-reviewer` |
| Step 5 | `pragmatic-arch:release-reviewer` |
| Step 6 | `pragmatic-arch:test-reviewer` |
| Step 8 | `pragmatic-arch:security-auditor` |
| Steps 1, 0 (extras) and other Step 7 | `pragmatic-arch:evolution-reviewer` |
- `--quick`: none. Default: only agents whose rows hold at least one HIGH or MEDIUM finding.
  `--deep`: all five.
- Launch every chosen agent in ONE message so they run in parallel. Prompt each with the
  absolute JSON path, the absolute project root, its step numbers and: "verify these findings
  against the code, add what the analyzers cannot see, ≤ 400 words, your output schema".

## 3. Consolidate (main thread)
- Merge the agents' tables with the report; de-duplicate by file:line; drop findings an agent
  refuted and say why. Fit remedies to the current evolution stage — no Stage-4 machinery for a
  Stage-1 system.
- Reply with: a summary (stage and confidence, top risks); a prioritised plan in three bands —
  fix now / next / later — where each item has evidence, the book-grounded remedy, the smallest
  step and its book step; and ADR drafts (title + one-line decision) from the agents' "ADR
  candidates", to be recorded with `/pragmatic-arch:adr new "[title]"`.
- Label plugin-default thresholds (`added: true`) as plugin defaults.

## Done when
- `pa review` ran once; every launched agent returned; every plan item cites evidence.
- The user knows the single next step.

Next: /pragmatic-arch:adr
