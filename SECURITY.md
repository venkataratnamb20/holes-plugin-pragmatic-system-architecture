# Security policy

`pragmatic-arch` runs code on developers' machines (hooks fire on every edit and on some shell
commands) and reads repositories that may have been written by someone else. This document
states what the plugin does, what it trusts, how it limits damage, and how to report a problem.

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x (latest) | ✓ security fixes |
| older | upgrade to the latest release |

## Reporting a vulnerability

Please **do not open a public issue** for a vulnerability.

1. Use GitHub's private vulnerability reporting: the repository's **Security** tab →
   **Report a vulnerability**.
2. Include the plugin version (`sh plugins/pragmatic-arch/scripts/pa --version`), Claude Code
   version, OS and Python version, the hook or command involved, and a minimal reproduction
   (a tiny repository or hook payload). Replace real secrets with fake ones.
3. You will get an acknowledgement within 5 business days and a first assessment within
   10 business days. We aim to release fixes for high-severity issues within 30 days and will
   credit you in the changelog unless you prefer otherwise.

In scope: anything that lets repository content, a hook payload or a configuration file make the
plugin execute code, write outside its directories, leak secrets, contact the network, block the
user's session, or put attacker-chosen instructions into the model's context. Out of scope:
findings the analyzers miss or misreport (open a normal issue), and Claude Code's own behaviour.

## Threat model

### Assets

- The user's source code, credentials and secrets in the working tree.
- The integrity of the model's context (no attacker-chosen instructions injected by the plugin).
- The user's session: edits and commands must not be blocked by plugin failures.
- The user's machine: no code execution beyond the plugin's own scripts, no network traffic.

### Trust boundaries

| Source | Trust | Why |
|---|---|---|
| Plugin files (`${CLAUDE_PLUGIN_ROOT}`) | trusted | Installed from a pinned marketplace version and reviewed in this repository. |
| Organisation policy (`$PRAGMATIC_ARCH_POLICY` or `<plugin home>/policy.json`) | trusted | Placed by an administrator outside any repository. |
| Plugin home (`$PRAGMATIC_ARCH_HOME`, else the OS per-user data directory) | trusted, still validated | Written only by the plugin, outside the repository; contents are re-validated on read. `CLAUDE_PLUGIN_DATA` is ignored so hooks and commands share one location (ADR 0008). |
| Hook payloads from Claude Code (stdin JSON) | semi-trusted | Shape comes from Claude Code, but `tool_input` carries text the model wrote, which may come from the repository. |
| Repository content, including `.pragmatic-arch.json`, ADRs, docs and git history | **untrusted** | A cloned repository can be hostile. |

### Threats and mitigations

**1. Hooks run on every edit.** `pre-write`/`post-write` fire on `Write|Edit|MultiEdit`;
`pre-bash` fires on `git add`, `curl`, `wget`, `terraform` and `pip` commands; `session-start`,
`user-prompt` and `stop` fire on their events.

- Every hook goes through one runtime that reads at most 2 MB of stdin, arms a 1.5 s watchdog
  (`os._exit(0)`), catches every exception and always exits 0. `hooks.json` sets
  `"onFailure": "continue"` and a 5 s timeout (10 s for SessionStart) on every handler, so even
  Windows without Git Bash does not turn a failure into a block.
- No `shell=True` anywhere; subprocesses use argument lists. Hooks import only the modules they
  need and never run the full review.
- File reads skip FIFOs, devices and files over 1 MB, never follow symlinks out of the
  repository root, and cap line lengths before regexes run (the available ReDoS defence).
  Configured globs are capped in length and wildcard count.
- Blocking is limited to high-precision rules: secret material in new text, staging secret
  files, and (only in the `strict` profile) declared module boundaries.

**2. Repository content is untrusted.**

- `.pragmatic-arch.json` can tighten hook behaviour but organisation policy floors cannot be
  lowered by it: `min_security_block`, `locked_rules` (cannot be disabled) and
  `max_ignore_globs`. An invalid or unreadable project config makes the security hooks fall
  back to policy-raised defaults, never to "off".
- Without an organisation policy, a repository's own config can switch its hooks off
  (`"hooks": {"enabled": false}` or `"security_block": "off"`). With a policy in place the
  secret and command guards keep running. Administrators who need guarantees should deploy a
  policy (see `docs/admin-guide.md`).
- Advisory hooks run only in projects that opted in, so an unrelated repository never gets
  architecture notes.
- `git` runs read-only with `-c core.fsmonitor= -c core.hooksPath=/dev/null
  -c core.quotepath=off`, `--no-ext-diff --no-textconv`, `GIT_TERMINAL_PROMPT=0`,
  `GIT_OPTIONAL_LOCKS=0`, stdin from `/dev/null`, a timeout and, on Windows, no console window,
  so repository config cannot make git run programs.

**3. What reaches the model through hooks.** Hook output is added to the conversation and sent
to the model like any other context. It is written as facts, never as instructions, and built
only from values the plugin controls:

| Hook | Channel | Content | Cap |
|---|---|---|---|
| `session-start` | `additionalContext` | Evolution stage, finding counts and rule ids from the cached review (≤ 30 days old, schema-checked), sanitised paths, ADR count and titles taken from file names restricted to `[a-z0-9-]`, next journey step | 800 chars |
| `user-prompt` | `additionalContext` | A fixed pragmatism note naming a skill and a command; the prompt is never echoed | 400 chars |
| `post-write` | `additionalContext` (or `decision: block` for boundaries in `strict`) | Rule id, severity, sanitised `path:line`, redacted message and remedy for at most 3 findings | 600 chars per edit; silent after 8 notes per session |
| `pre-write`, `pre-bash` | `permissionDecisionReason` | Rule id, why it was denied or needs approval, the remedy and `pa-ignore` syntax; never the secret value | — |
| `stop` | `systemMessage` (shown to the user) | One ADR reminder | — |

Control characters and ANSI escapes are stripped and lengths are capped before anything is
emitted; output is a single ASCII-only JSON object.

**4. Cache and state outside the repository.** The review cache, hook session state and policy
live in the plugin home, never in the repository, so a cloned project cannot plant a
forged review for the SessionStart hook to inject (ADR 0005, located per ADR 0008). State files sit in a `0700`
directory, are named by a hash of the session id (a hostile id cannot choose the path), are
append-only, and are pruned after seven days.

**5. Secret redaction.** Every finding is built through one constructor that redacts evidence
(private keys, tokens, credential assignments, connection strings). Deny messages name the
rule, not the value. A canary test seeds known fake secrets and asserts they never appear in
reports, caches, hook output or CI artifacts.

**6. No network, no telemetry.** The runtime is the Python standard library only, opens no
sockets, sends no telemetry and downloads nothing; a socket-blocking test enforces it, and
`plugin.json` declares no network hosts. The plugin itself sends nothing anywhere; text it adds
to the conversation reaches the model provider as part of your Claude Code session.

**7. Least privilege for Claude.** Commands pre-approve only `Read`, `Grep`, `Glob`, `Write`,
`Edit` where needed and the plugin's own launcher
(`Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)`). Reviewer agents have no `Write` or `Edit`
tool. Only `review` can be started by the model; every other command needs the user.

**8. Supply chain of the plugin itself.** No runtime dependencies. CI pins every GitHub Action
by commit SHA, runs with `permissions: contents: read`, and validates the manifests with a
pinned Claude Code version. Users and administrators can pin the marketplace to a tag.

### Known limitations

- The analyzers are heuristics: they can miss vulnerabilities and report false positives. They
  complement, not replace, a security review, SAST and dependency scanning.
- The secret guard sees only `Write`, `Edit` and `MultiEdit` tool calls; text written by other
  means (for example a shell redirect) is not scanned before it lands.
- `pre-bash` runs only for commands that start with the filtered programs; a compound command
  that starts with something else is not inspected.
- Repository text that Claude reads with its own tools can still contain prompt injection; that
  is a general Claude Code risk the plugin cannot remove.
- Without an organisation policy, a repository can disable its own hooks through its config.
