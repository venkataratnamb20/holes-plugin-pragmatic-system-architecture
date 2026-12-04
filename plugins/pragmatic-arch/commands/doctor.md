---
description: "Check plugin health and explain silent hooks: Python found, hook profile, opt-in status, last hook error."
argument-hint: "[project-path]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:doctor — health check

Project: $ARGUMENTS (empty → `.`). No skill or agent needed; this command writes no files.

Hook settings from the plugin config (`/plugin` → pragmatic-arch → configure):
`hooks_enabled` = `${user_config.hooks_enabled}`, `hook_profile` = `${user_config.hook_profile}`.
A placeholder left unreplaced means "not configured" → defaults `true` and `standard`.

## Do
1. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" doctor --plugin-root "${CLAUDE_PLUGIN_ROOT}" --project [project]`.
   Exit 127 or "Python 3.10+ not found" → Python is missing, and every hook then exits silently
   by design. Fix: install Python 3.10+ or set `PRAGMATIC_ARCH_PYTHON` to its path. Stop here.
2. Show doctor's PASS / WARN / FAIL table, then explain hook silence in this order:
   1. **Python** — interpreter and version doctor found.
   2. **Enabled and profile** — `minimal`: secret deny and bash guard only; `standard`: adds
      session context, prompt nudges, post-write warnings and the Stop reminder; `strict`: adds
      medium-precision security, test pitfalls and blocking boundaries. A project's
      `.pragmatic-arch.json` `hooks` section can tighten this.
   3. **Opted in** — non-security hooks run only where `.pragmatic-arch.json`, a decision log or
      `docs/architecture/` exists (nearest ancestor of the edited file). Fix: `/pragmatic-arch:start`.
   4. **Boundary warnings** need `modules` declared — `/pragmatic-arch:boundaries`.
   5. **Budgets** — after 8 post-write messages a session gets one "more suppressed" line, then
      silence; prompt nudges fire once per topic. Both are intended.
   6. **Last hook error** as doctor reports it. If none is shown and hooks still seem dead, offer
      this probe (it needs the user's approval because of the pipe and the variable):
      `printf '{"hook_event_name":"SessionStart","source":"startup","session_id":"pa-doctor","cwd":"%s"}' "$PWD" | PRAGMATIC_ARCH_DEBUG=1 sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook session-start`
      Hooks fail open: with `PRAGMATIC_ARCH_DEBUG=1` the error goes to stderr; otherwise there
      is no output at all.
3. Give one concrete fix per FAIL (and per WARN that explains the silence); after the user
   applies them, run doctor again.

## Done when
- Every FAIL has a fix or an explanation.
- The user knows why the hooks were quiet — or that they work as configured.

Next: /pragmatic-arch:start
