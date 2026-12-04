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
`pre-bash` fires on every Bash command (commands that mention none of `git`, `curl`, `wget`,
`terraform`, `tofu`, `terragrunt` or `pip` return before any configuration is read);
`session-start`, `user-prompt` and `stop` fire on their events.

- Every hook goes through one runtime that reads at most 2 MB of stdin, arms a 1.5 s watchdog
  (`os._exit(0)`), catches every exception and always exits 0. `hooks.json` sets
  `"onFailure": "continue"` and a 5 s timeout (10 s for SessionStart) on every handler, so even
  Windows without Git Bash does not turn a failure into a block.
- No `shell=True` anywhere; subprocesses use argument lists. Hooks import only the modules they
  need and never run the full review.
- File reads skip FIFOs, devices and files over 1 MB, never follow symlinks out of the
  repository root, and cap line lengths before regexes run (the available ReDoS defence).
  `.pragmatic-arch.json` and the policy file must be regular files of at most 256 KB (the
  baseline at most 16 MB), are opened non-blocking and re-checked on the open descriptor, and a
  symlinked config may not point outside the repository; a FIFO, device, oversized file, invalid
  UTF-8 or absurdly nested JSON is a configuration error (security hooks then use the
  policy-raised defaults). Hooks do no regex work on texts over 200 KiB (they stay silent;
  `pa review` still covers those files). Configured globs are capped in length and wildcard
  count.
- Blocking is limited to high-precision rules: secret material in new text, staging secret
  files, and (only in the `strict` profile) declared module boundaries.

**2. Repository content is untrusted.**

- `.pragmatic-arch.json` can tighten hook behaviour but organisation policy floors cannot be
  lowered by it: `min_security_block`, `locked_rules` and `max_ignore_globs`. A locked rule
  cannot be suppressed by anything in the repository: not `disabled_rules`, inline
  `pa-ignore[...]`/`pa-ignore[*]`, `ignore_paths` nor the baseline. While a policy is active,
  catch-all `ignore_paths` entries (`**`, `*`, `[!.]*` ...) are dropped as a policy violation
  (`doctor` shows the warning) and the pre-write guard never lets the repository suppress a
  secret finding (the deny reason then does not advertise `pa-ignore`). An invalid or
  unreadable project config makes the security hooks fall back to policy-raised defaults,
  never to "off".
- `docs_dir`, `adr_dir` and `pa adr --dir` must be relative paths without `..`; the resolved
  directory (symlinks followed) must stay inside the repository, so `pa adr new` cannot be
  steered outside it. ADR records are created with a hard link that fails when the name
  already exists (even as a planted symlink); the baseline, ADR index and reports are written
  atomically and a symlinked destination is refused.
- Without an organisation policy, a repository's own config can switch its hooks off
  (`"hooks": {"enabled": false}` or `"security_block": "off"`). With a policy in place the
  secret and command guards keep running. Administrators who need guarantees should deploy a
  policy (see `docs/admin-guide.md`).
- Advisory hooks run only in projects that opted in, so an unrelated repository never gets
  architecture notes.
- `git` runs read-only with `-c core.fsmonitor= -c core.hooksPath=/dev/null
  -c core.quotepath=off`, `--no-ext-diff --no-textconv`, `GIT_TERMINAL_PROMPT=0`,
  `GIT_OPTIONAL_LOCKS=0`, stdin from `/dev/null`, a timeout and, on Windows, no console window,
  so repository config cannot make git run programs. The executable is resolved to an absolute
  path from absolute `PATH` entries only (never the working directory or the repository, which
  Windows `CreateProcess` would otherwise search), `GIT_DIR`, `GIT_WORK_TREE`,
  `GIT_INDEX_FILE`, `GIT_COMMON_DIR`, `GIT_OBJECT_DIRECTORY` and
  `GIT_ALTERNATE_OBJECT_DIRECTORIES` are removed from its environment, and history is read with
  `git log -z` so a file named `a => b.py` is never parsed as a rename.

**3. What reaches the model through hooks.** Hook output is added to the conversation and sent
to the model like any other context. It is written as facts, never as instructions, from
fixed templates plus a few repository-controlled **names**. Every such name (ADR titles and
slugs, file paths, configured module names, infrastructure components) is rendered as quoted
data: characters outside `[A-Za-z0-9 ._/-]` are dropped, it is capped at 40 characters and
wrapped in double quotes, and the SessionStart header says that quoted names are repository
data. Free text from repository files (evidence lines, ADR bodies, Event Storming board and
story text, prompts) is never included.

| Hook | Channel | Content | Cap |
|---|---|---|---|
| `session-start` | `additionalContext` | Evolution stage, finding counts and rule ids from the cached review (≤ 30 days old, schema-checked), quoted file paths, ADR count, numbers and quoted titles from file names matching the linter's ASCII pattern, next journey step | 800 chars |
| `user-prompt` | `additionalContext` | A fixed pragmatism note naming a skill and a command; the prompt is never echoed | 400 chars |
| `post-write` | `additionalContext` (or `decision: block` for boundaries in `strict`) | Quoted file path; rule id, severity, line, redacted analyzer message (identifiers such as table or column names may appear; configured module names are quoted) and remedy for at most 3 findings; workshop-lint findings are shown without their message because it quotes board text; quoted infrastructure component names | 600 chars per edit; silent after 8 notes per session |
| `pre-write`, `pre-bash` | `permissionDecisionReason` | Rule id, why it was denied or needs approval and the remedy; `pre-write` adds the `pa-ignore` syntax only when no organisation policy applies; never the secret value | — |
| `stop` | `systemMessage` (shown to the user) | One ADR reminder with quoted component names | — |

Control characters and ANSI escapes are stripped and lengths are capped before anything is
emitted; output is a single ASCII-only JSON object.

**4. Cache and state outside the repository.** The review cache, hook session state and policy
live in the plugin home, never in the repository, so a cloned project cannot plant a
forged review for the SessionStart hook to inject (ADR 0005, located per ADR 0008). State files sit in a `0700`
directory, are named by a hash of the session id (a hostile id cannot choose the path), are
append-only, are never read through a symlink, and are pruned after seven days. The review
cache directory is `0700` and its file, like the last-error record, is `0600`. Files written
for the user (ADRs, the ADR index, `review --out` reports, the baseline) get the normal
umask-based mode (`0644` under a `022` umask). A relative `PRAGMATIC_ARCH_HOME` is ignored:
it would name a different directory for every working directory.

**5. Secret redaction.** Every finding is built through one constructor that redacts evidence
(private keys, tokens, credential assignments, connection strings). Only vendor-prefixed token
shapes keep their first four characters (`AKIA****`, `ghp_****`), which are public format
markers; passwords, generic keys, URL credentials and bearer tokens are masked entirely, and an
unquoted value is masked up to the next whitespace (a `;` inside a password does not leak its
tail). Deny messages and the hook last-error record name the rule, not the value. A canary test seeds known fake secrets and asserts they never appear in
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
- `pre-bash` sees every Bash command but only names it can read: `git add -A`, `git add .`,
  globs, paths fed through `xargs` or variables, obfuscated or encoded commands and nesting
  deeper than three `sh -c`/`eval` levels are not inspected, even when a tracked-secret
  candidate exists in the working tree.
- Texts over 200 KiB are not scanned by the hooks (fail-open); `pa review` still reports them.
- `ignore_paths` still removes files from the `pa review` listing, so a locked rule cannot fire
  on a file the listing skips; under a policy, catch-all globs are dropped and
  `max_ignore_globs` bounds the rest.
- Repository text that Claude reads with its own tools can still contain prompt injection; that
  is a general Claude Code risk the plugin cannot remove.
- Without an organisation policy, a repository can disable its own hooks through its config.
