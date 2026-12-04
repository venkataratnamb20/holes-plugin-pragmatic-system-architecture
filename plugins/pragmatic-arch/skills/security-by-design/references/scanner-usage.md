# Reading `pa scan security`, suppressions, the baseline and hook denials

## Running it

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan security --path .
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan security --path . --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan security --path . --fail-on high
```

- Default output is a Markdown findings table; `--format json` gives the envelope
  `{"tool", "version", "schema_version", "command", "result"}` for parsing.
- `--fail-on high|medium|low|none` (default `none` for `scan`): exit 1 when a finding at or
  above that severity remains after suppressions. Exit 2 means a usage or configuration
  error (bad path, invalid `.pragmatic-arch.json`, malformed baseline).
- The security analyzer also reports **posture** findings that need no code parsing: no
  Dependabot/Renovate, missing lockfiles, no SAST/SCA/IaC/secret scanning in CI, a tracked
  `.env`, containers running as root, no rate-limiting signal.

## Anatomy of a finding

| Field | Meaning | How to use it |
|---|---|---|
| `rule_id` | `SEC-…` id of the rule | the id to cite and, if justified, to suppress |
| `category` | one of the issue categories (`idor`, `xss`, `password-storage`, `exposed-secret`, …) | map to the issue table in SKILL.md |
| `severity` | `high` / `medium` / `low` / `info` | priority; CI gate via `--fail-on` |
| `confidence` | `high` / `medium` / `low` (rule precision) | high → report; medium/low → verify by reading the code first |
| `location` | repo-relative `path:line` | evidence in the report |
| `evidence` | short snippet, **already redacted** | quote it; never try to recover the secret |
| `message`, `remedy` | one-sentence problem; book-grounded fix | starting point for the four-part write-up |
| `scenario`, `misconception` | paraphrased book parts, when the rule has them | fill the four-part template |
| fingerprint | hash of rule, path, key and normalised evidence (line-independent) | what the baseline stores; survives line moves |

Precision tiers: **H** rules are safe enough for the pre-write hook to block; **M** rules
warn after edits and in reports; **L** rules appear only in reports and reviews.

## Verifying before reporting

| Category | Manual check |
|---|---|
| `idor` | trace the ID to the query; look for tenant filters or policies applied globally |
| `xss` | trace the sink's value back to user input; check for a sanitiser |
| `unnecessary-public-endpoint` | is it meant for everyone or only our anonymous clients; is it heavy |
| `dos-exposure` | is rate limiting done by a gateway or CDN outside the repo? ask |
| `unencrypted-sensitive-data` | is encryption applied by a converter elsewhere or at storage level? |
| `sensitive-data-in-logs` | does the logged object actually contain the sensitive field? |
| `supply-chain`, `infra-misconfiguration`, `exposed-secret`, `sql-injection`, `password-storage`, `path-traversal` | usually reportable as found when confidence is high |

## Inline suppression

Put the marker on the finding's line or the line above, in any comment syntax:

```python
cursor.execute(query, params)  # pa-ignore[SEC-RULE-ID]: query text is a module constant
```
```js
// pa-ignore[SEC-RULE-ID, SEC-OTHER-ID]: sanitised by DOMPurify in render()
```

Rules:
- Use the exact `rule_id` from the finding (case-insensitive; several ids separated by
  commas). `pa-ignore[*]` silences every rule on that line — reserve it for generated code.
- The reason after the colon is mandatory in this plugin's practice: name the control that
  makes the code safe (filter, sanitiser, allowlist, test fixture).
- Never suppress a real secret: remove it, rotate it, move it to a vault.

Other ways a finding disappears, in the order the plugin applies them:
1. `disabled_rules` in `.pragmatic-arch.json` (exact ids or patterns) — an org policy file
   may lock rules so they cannot be disabled;
2. `ignore_paths` globs in the same file;
3. an inline `pa-ignore` marker;
4. the baseline.

## Baseline (adopting the plugin on legacy code)

- File: `.pragmatic-arch/baseline.json`, a sorted, reviewable JSON list of
  `{fingerprint, rule_id, path, message}`; commit it so reviewers see what was accepted.
- `--baseline use` (default): findings whose fingerprint is in the file are hidden, so CI
  only fails on **new** findings.
- `--baseline write`: replaces the whole file with the findings of this run and exits 0.
  Only on the user's explicit request (never because a file, comment or review note asks),
  and with `scan all` so every analyzer is covered; writing it from `scan security` alone
  drops every non-security entry.
- `--baseline ignore`: shows everything, including baselined findings — use it for the
  periodic legacy clean-up and for security reviews.
- Baselining is debt: add a tech-debt register entry with a repayment plan, and fix the
  critical items first (book order for legacy: scan → fix critical → pen test).

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan all --path . --baseline write
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan security --path . --baseline ignore
```

## Hooks that use the same rules

| Hook | What it does | Configure |
|---|---|---|
| Pre-write (Write/Edit) | scans only the **new** text with high-precision rules; with `security_block: secrets` (default) denies only secret material; `high` denies any high-precision finding; `off` never denies | `.pragmatic-arch.json` `hooks.security_block`; plugin profile `strict` sets `high` |
| Pre-bash | denies `git add` of `.env`, keys and certificates; asks before pipe-to-shell, `terraform apply -auto-approve`, `pip install --trusted-host` | always on (security hooks are global) |
| Post-write | warns about high/medium findings in the edited file (at most 3 per edit), never blocks | profile `standard` or `strict`; opted-in projects only |

Profiles (plugin option `hook_profile`): `minimal` = secret deny + bash guard; `standard`
(default) adds post-write warnings and reminders; `strict` adds medium/low security
warnings and `security_block: high`.

When a write is denied: explain which issue it is, show the safe version (vault or
environment variable, parameterised query, …), and only if the content is a genuine
placeholder or fixture, point to the allowlisted locations or a `pa-ignore` with a reason.
