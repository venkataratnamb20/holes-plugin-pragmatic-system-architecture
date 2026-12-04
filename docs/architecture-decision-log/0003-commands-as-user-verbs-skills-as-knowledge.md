# 3. Commands as user verbs, skills as model knowledge

Date: 2026-12-04

## Problem

The first plan had 17 commands, 19 skills and 11 agents. Every model-invocable skill, command
and agent adds its name and description to the context on every turn, and Claude Code shares
roughly 1% of the context window among all plugins' descriptions, dropping the least-used ones
when the budget overflows. Several commands and skills had colliding or near-identical names
(`deployment-strategy`, `release-strategy`, `test-strategy`/`testing-strategy`), commands
repeated their skill's procedure, and some planned agents had to interview the user or spawn
other agents, which subagents cannot do.

## Decision

Split the components by who triggers them:

- **Commands** (`commands/*.md`, 16) are user verbs with `disable-model-invocation: true`, so
  their descriptions never enter the model's context. Only `review` stays model-invocable
  because no skill covers it. A command holds arguments, the skill to apply, agents to launch,
  `pa` calls, outputs, a done-when check and a `Next:` line (at most 60 lines), never the
  procedure itself.
- **Skills** (`skills/*/SKILL.md`, 18) are model knowledge with `user-invocable: false` and
  trigger-first "Use when …" descriptions; the exception is the user-only `kata`.
- **Agents** (7) are read-only reviewers and scouts that preload one skill and return one
  shared findings schema. Interviews, orchestration and consolidation stay in the main thread.

## Consequences

### Pros

- The `/` menu shows only actions; the model's listing shows only knowledge, within budget.
- No name collisions between a command and a skill.
- One source of truth for each procedure (the skill), so commands cannot drift from it.
- Reviewers run in parallel without write access and cannot corrupt the user's repository.

### Cons

- Users cannot invoke a skill directly from the menu; they go through the matching command.
- Contributors must keep two files in mind for each step (command and skill).
- Four planned agents (solution architect, architecture reviewer, domain facilitator, ADR author)
  were cut; their work happens in the main conversation instead.

## Considered alternatives

- Skills only, each user-invocable - simplest, but every description stays in context and the
  menu mixes knowledge with actions.
- Commands that embed the full procedure - duplicated content that drifts from the skills.
- An orchestrating architect agent - subagents cannot talk to the user mid-run or launch other
  subagents, so it could not run the journey.
