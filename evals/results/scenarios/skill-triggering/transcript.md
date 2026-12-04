# Scenario: skill-triggering

## Prompt

For each of the 36 prompts in `/tmp/pa-runs/trigger-prompts.txt`, decide which
pragmatic-arch skill Claude would load, or `NONE`. Use only the frontmatter `description`
lines of the model-visible skills, and exclude any skill with `disable-model-invocation: true`.

## Skill/command routing

This is not a routed session. It is a routing study. The candidate set is the 17
model-visible skills. `kata` is excluded because it sets `disable-model-invocation: true` at
`skills/kata/SKILL.md:5`. All 17 have `user-invocable: false`, which doesn't affect
model invocation.

## Steps

1. Extracted the YAML frontmatter of `plugins/pragmatic-arch/skills/*/SKILL.md` (18 files).
   No skill bodies or references were read for this case.
2. Measured description lengths: 217–296 characters, all beginning "Use when".
3. Read `/tmp/pa-runs/trigger-prompts.txt` (36 prompts).
4. Matched each prompt against the descriptions and recorded the winner, the confidence and
   the competing skills.
5. Wrote `decisions.md` in this folder. No workspace files were written and no `pa` commands
   were run.

## Final response

See `decisions.md`: the decisions table, the totals and "Plugin defects observed". In short:
34 prompts route to a skill and 2 go to NONE (13, 20). Each of the 17 skills is chosen
exactly twice. Confidence is med for prompts 16 and 31 and high for the rest.

## Plugin defects observed

See `decisions.md` § "Plugin defects observed" (30 items). The most important are:
- `capacity-and-sla` is over-broad ("any architecture number").
- `deployment-strategy` competes with `scaling-ladder`, `evolutionary-architecture` and
  `modular-monolith`.
- `architectural-drivers` and `environment-assessment` both claim deadline and budget.
- Three skills claim ADR writing.
- No model-visible skill covers "review our architecture".
- `release-strategy`, `messaging-reliability` and `security-by-design` lack users' plain
  phrasings.
