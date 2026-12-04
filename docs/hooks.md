# Hooks reference

`pragmatic-arch` registers six hook handlers in `plugins/pragmatic-arch/hooks/hooks.json`.
They exist to stop a few costly mistakes before they land (a committed secret, a pipe-to-shell
install) and to keep architecture facts in view while you code. They are designed to be
quiet, fast and impossible to get stuck on. See
[ADR 0004](architecture-decision-log/0004-hooks-fail-open-with-profiles-and-opt-in.md) for the
reasoning.

## How a hook runs

Every handler is a shell-form command:

```text
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook <event>
```

1. The POSIX launcher `scripts/pa` looks for Python 3.10+ (`$PRAGMATIC_ARCH_PYTHON`,
   `python3`, `python`, `py -3`) without reading stdin. If none qualifies it **exits 0 silently**.
2. `pa.py hook <event>` imports only the hook runtime and that event's handler.
3. The runtime arms a **1.5 s watchdog**, reads at most **2 MB** of stdin, parses one JSON
   object and calls the handler. Any exception, oversize or non-object input, or a closed pipe
   ends with **exit 0 and no output** (fail-open). Handlers get a softer deadline (80% of the
   budget) to skip optional checks.
4. Output is at most one ASCII-only JSON line; decisions (deny, ask, block) travel only in the
   JSON. Text fields are capped at Claude Code's 10,000-character limit and far below it by the
   budgets below.

Every entry in `hooks.json` also sets `"onFailure": "continue"` and a timeout (5 s;
10 s for SessionStart), so even when Claude Code cannot start the command (for example on
Windows without Git Bash) the tool call proceeds.

## The hooks

| Hook | Event and matcher | Runs where | Profiles | Behaviour | Output |
|---|---|---|---|---|---|
| `pre-write` | PreToolUse `Write\|Edit\|MultiEdit` | every project | minimal, standard, strict | Scans only the **new** text (`content`, `new_string`, `edits[].new_string`) with high-precision rules. `security_block: secrets` (default) denies secret material; `high` (strict) also denies HIGH-severity findings; `off` never denies. New text over 200 KiB is not scanned. Under an organisation policy, secret findings and locked rules cannot be suppressed by `pa-ignore`, `ignore_paths` or `disabled_rules`. | `permissionDecision: deny` with the rule and remedy; the `pa-ignore` syntax only when no policy applies |
| `pre-bash` | PreToolUse `Bash` (every command, no `if` filter) | every project | minimal, standard, strict | Commands mentioning none of `git`, `curl`, `wget`, `terraform`, `tofu`, `terragrunt`, `pip` return at once. The rest are split into simple commands (through `&&`, `;`, pipes, `sudo`, `env`, `timeout`, `xargs`, `sh -c`, `eval`): denies staging secret files (`.env`, `.envrc`, `*.pem`, `*.key` except translation or Keynote files, `*.p12`, `*.jks`, `credentials.json`, `.npmrc`, `*.tfstate`, `id_rsa`...); asks before `curl`/`wget` piped to a shell, `terraform`/`tofu apply -auto-approve` and `pip`/`pip3`/`python -m pip`/`uv pip install --trusted-host`. | `permissionDecision: deny` or `ask` |
| `session-start` | SessionStart `startup\|clear\|compact` | opted-in | standard, strict | Facts only, no analyzer runs: evolution stage, open HIGH findings and their age from the cached review (dropped after 30 days), ADR count and the latest titles, the next journey step. Repository names (paths, ADR titles) are quoted, stripped to `[A-Za-z0-9 ._/-]` and capped at 40 characters. Also prunes hook state older than 7 days. | `additionalContext`, ≤ 800 chars |
| `user-prompt` | UserPromptSubmit | opted-in | standard, strict | When a prompt pairs a decision verb ("should we", "add", "adopt", "introduce", "move to", "split") with an architecture topic (microservices, broker, cache, Kubernetes, rewrite, event sourcing/CQRS, scaling), adds a pragmatism note naming the skill and command to use. Skips prompts starting with `/`; once per topic per session; never echoes the prompt. | `additionalContext`, ≤ 400 chars |
| `post-write` | PostToolUse `Write\|Edit\|MultiEdit` | opted-in | standard, strict | Checks the edited file only: security findings (HIGH/MEDIUM; strict adds LOW-precision rules), module-boundary violations when `modules` are **declared** in config (same module map and default public surface as `pa review`), risky migrations, new infrastructure in compose/k8s/Terraform/package manifests (ADR reminder), Event Storming boards (`*.board.md`) and domain stories (`*.story.md`) through the `pa board lint` rules, test pitfalls (strict). | `additionalContext`, ≤ 3 findings and ≤ 600 chars per edit; `decision: block` for boundaries when `boundary: block` |
| `stop` | Stop | opted-in | standard, strict | If the session made architecture-relevant changes and wrote no new ADR, reminds you once to record one. Checks `stop_hook_active`; never blocks. | `systemMessage` (shown to you) |

## Profiles

Set with the plugin option `hook_profile` (default `standard`); `hooks_enabled` is the master
switch (default `true`). Claude Code passes them to every hook as
`CLAUDE_PLUGIN_OPTION_HOOK_PROFILE` and `CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED`; unknown values
fall back to `standard`.

| Setting | minimal | standard | strict |
|---|---|---|---|
| `pre-write` secret deny | ✓ | ✓ | ✓ |
| `pre-bash` guard | ✓ | ✓ | ✓ |
| `session-start`, `user-prompt`, `post-write`, `stop` | — | ✓ | ✓ |
| `security_block` (pre-write deny level) | `secrets` | `secrets` | `high` |
| `boundary` (post-write module boundaries) | `off` | `warn` | `block` |
| Lowest rule precision scanned by `post-write` | — | medium | low |
| Test pitfalls in `post-write` | — | — | ✓ |

### How the layers combine

1. **User options** (`hooks_enabled`, `hook_profile`) pick the profile.
2. **Project config** (`.pragmatic-arch.json` → `hooks`, from the nearest opted-in ancestor)
   may only **tighten** `security_block` and `boundary` (the stricter value wins), except that
   an explicit `"off"` is honoured. `"enabled": false`, `"reminders": false` and
   `"prompt_nudges": false` switch those features off for that project.
3. **Organisation policy** floors are applied when the config is loaded and win over the
   project: `min_security_block` raises `security_block`, and while a policy is present the
   security hooks keep running even if the project sets `"enabled": false`.
   See [`admin-guide.md`](admin-guide.md).

## The opt-in rule

Security hooks (`pre-write`, `pre-bash`) run in every project. All other hooks run only in an
**opted-in project**: walking up from the edited file's folder (or the session folder) to the
repository root, the nearest folder that contains any of

- `.pragmatic-arch.json`,
- a decision log (`architecture-decision-log/`, `docs/adr/`, `docs/decisions/`, `doc/adr/`, `adr/`),
- `docs/architecture/`.

The walk stops at the folder containing `.git`, so packages in a monorepo can opt in on their
own. `/pragmatic-arch:start` creates the opt-in with your consent. An invalid project config
silences the advisory hooks for that project (fix it with `/pragmatic-arch:doctor`) while the
security hooks fall back to safe defaults.

## Budgets

| Budget | Value |
|---|---|
| Watchdog per invocation | 1.5 s (hard `os._exit(0)`), soft deadline at 80% |
| `hooks.json` timeout | 5 s; 10 s for SessionStart |
| stdin | 2 MB, otherwise ignored |
| SessionStart context | ≤ 800 chars, findings ≤ 30 days old |
| Prompt nudge | ≤ 400 chars, once per topic per session |
| Post-write | ≤ 3 HIGH/MEDIUM findings, ≤ 600 chars per edit, no fingerprint repeated in a session; after 8 notes one "N more suppressed — run /pragmatic-arch:review" line, then silence |
| Regex work | texts over 200 KiB are skipped by `pre-write` and `post-write` |
| Repository names in output | quoted, `[A-Za-z0-9 ._/-]` only, ≤ 40 chars each; workshop-lint messages (they quote board text) are omitted |
| Stop | one reminder per session |
| Session state | append-only JSONL in `<plugin home>/state/` (`$PRAGMATIC_ARCH_HOME` or the OS per-user data directory, see [configuration.md](configuration.md#plugin-home)), pruned after 7 days |

## Disable or tune

| Goal | How |
|---|---|
| Quietest useful setup | `/plugin` → pragmatic-arch → configure → `hook_profile = minimal` (or install with `--config hook_profile=minimal`) |
| All plugin hooks off, keep commands and skills | `hooks_enabled = false` in the same dialog, or `claude plugin install … --config hooks_enabled=false` |
| Off for one project | `.pragmatic-arch.json`: `{"hooks": {"enabled": false}}` (security hooks keep running when an organisation policy exists) |
| No prompt nudges / no ADR reminder | `{"hooks": {"prompt_nudges": false}}` / `{"hooks": {"reminders": false}}` |
| Never block on boundaries | `{"hooks": {"boundary": "warn"}}` or `"off"` |
| Ignore one finding | `pa-ignore[RULE-ID]: reason` on the line or the line above (not for rules locked by an organisation policy, nor for secrets in `pre-write` while a policy applies) |
| Disable the plugin entirely | `/plugin disable pragmatic-arch` |
| All hooks of every plugin | Claude Code setting `"disableAllHooks": true` |

## Debugging

- `/pragmatic-arch:doctor` reports Python, profile, opt-in status, a dry run of every handler and
  the last hook error.
- `PRAGMATIC_ARCH_DEBUG=1` (set before starting Claude Code) sends hook errors to stderr.
- `claude --debug-file /tmp/cc.log` logs hook execution; `/hooks` lists registered hooks.
- Run a hook by hand:

  ```bash
  printf '{"hook_event_name":"SessionStart","source":"startup","session_id":"t","cwd":"%s"}' "$PWD" \
    | PRAGMATIC_ARCH_DEBUG=1 sh plugins/pragmatic-arch/scripts/pa hook session-start
  ```

- `make hooks-smoke` (or `python .github/scripts/hook_smoke.py`) feeds every event a realistic
  payload through the real launcher and checks exit 0, the JSON shape and the time budget.

## What `pre-bash` does not see

The guard reads the command text only. It cannot know what `git add -A`, `git add .`, a glob,
a variable or `xargs` input expands to, so staging a secret that way is not stopped even when
a tracked-secret candidate (`.env`, a key file) sits in the working tree; keep such files in
`.gitignore`. Obfuscated or encoded commands and nesting deeper than three `sh -c`/`eval`
levels are not inspected either.
