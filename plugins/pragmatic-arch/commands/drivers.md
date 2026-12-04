---
description: "Capture and classify architectural drivers (requirements, quality attributes, constraints) into drivers.md."
argument-hint: "[classify text]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:drivers — Step 1 drivers register

Arguments: $ARGUMENTS
- empty → create or update the register through a short interview;
- `classify <text>` → classify only that text (FR / QA / TC / BC, subtype, measurable form),
  show the rows and add them to the register only if the user agrees.

Load skill `pragmatic-arch:architectural-drivers`. It owns the driver groups, the elicitation
questions, the measurability rules and the register template — follow it, do not restate it.

## Inputs (read before asking anything)
- `docs/architecture/drivers.md` — its fenced `pragmatic-arch drivers` block is the source of truth.
- Drivers are living: facts surfaced later in the `environment`, `deployment` and `release`
  blocks (`docs/architecture/*.md`) may need re-classifying, e.g. a team-skill limit becomes a
  technical constraint, a regulation a business constraint.
- `docs/architecture/domain/case-profile.md` if present (goals, SLA, budget, deadline).

## Do
1. Ask only for what is missing, at most five questions per turn. Turn vague goals ("fast",
   "scalable", "highly available") into a measure with number, unit and condition — or keep
   `measure: null` and record the open question. Never invent a number.
2. Agree the few key drivers (`key: true`) with the user; they steer Steps 4 and 5.
3. Write or update `docs/architecture/drivers.md`: the human table plus exactly ONE fenced
   `pragmatic-arch drivers` block (`id`, `type` FR|QA|TC|BC, `subtype`, `statement`, `measure`,
   `key`). Existing ids stay stable; retired drivers are marked, never renumbered.
4. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" drivers lint --file docs/architecture/drivers.md`;
   fix every error and give a written reason for each warning you keep.

## Done when
- The block parses and `pa drivers lint` exits 0.
- Every quality attribute has a measure or an explicit open question; key drivers are agreed.
- A driver that conflicts with budget or date is flagged for `/pragmatic-arch:tradeoff`.

Next: /pragmatic-arch:domain
