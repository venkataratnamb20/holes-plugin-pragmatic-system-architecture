# 4. Hooks fail open, with profiles and a project opt-in

Date: 2026-12-04

## Problem

Plugin hooks fire on every matching event in every project once the plugin is enabled, not
only when its commands run. A user-scope install would otherwise comment on every repository
the user opens. A hook that crashes, hangs or blocks on a heuristic interrupts real work and
teaches people to disable the plugin. Post-write notes on a 40-file refactor could inject tens
of thousands of characters. On Windows without Git Bash a failing PreToolUse hook even blocks
the tool call by default.

## Decision

- **Fail open.** Every handler runs inside one runtime that reads at most 2 MB of stdin, arms a
  1.5 s watchdog, catches every exception and always exits 0; decisions travel only through the
  JSON output. Every entry in `hooks.json` sets `"onFailure": "continue"` and a timeout (5 s,
  10 s for SessionStart). Missing Python means silent exit 0.
- **Profiles** through plugin options `hooks_enabled` and `hook_profile`
  (`minimal` = secret deny and bash guard; `standard` = plus session facts, prompt nudges,
  post-write notes and the Stop reminder; `strict` = plus lower-precision security, test
  pitfalls, blocking boundaries and `security_block: high`). A project's `.pragmatic-arch.json`
  may only tighten the profile (or switch a feature explicitly `off`); organisation policy
  floors win over both.
- **Opt-in.** Security hooks run everywhere. Every other hook runs only when the nearest
  ancestor of the edited file (or the session folder) has `.pragmatic-arch.json`, a decision
  log or `docs/architecture/`.
- **Budgets.** Post-write: at most 3 HIGH/MEDIUM findings and 600 characters per edit, no
  fingerprint repeated in a session, one "N more suppressed" line after 8 notes. Prompt nudge:
  400 characters, decision verb required, once per topic. SessionStart: 800 characters of facts.
- Blocking (`deny` or `decision: block`) only for high-precision findings: secrets, staging
  secret files and, in `strict`, declared module boundaries.

## Consequences

### Pros

- A broken interpreter, a slow disk or a bug never stops the user's edit or command.
- Quiet by default: repositories that never opted in see only the secret and command guards.
- Users choose the noise level from `/plugin` without editing settings files.
- Output budgets keep the context cost of hooks predictable.

### Cons

- Failures are silent; users need `/pragmatic-arch:doctor` or `PRAGMATIC_ARCH_DEBUG=1` to learn
  why a hook said nothing.
- Advisory notes can be missed; the full picture still needs `/pragmatic-arch:review`.
- Three layers (user options, project config, organisation policy) must be explained and tested.

## Considered alternatives

- Fail closed for safety hooks - protects against a broken scanner but blocks work on every
  environment problem; rejected for a tool whose blocking rules are heuristics.
- Always-on architecture hooks in every repository - too noisy for user-scope installs.
- No hooks, commands only - loses the guardrail journey (secrets stopped before they land,
  infrastructure additions linked to ADRs).
- Environment variables instead of plugin options - works, but users would have to edit shell
  profiles or settings files by hand.
