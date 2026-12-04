# Compatibility contract

`pragmatic-arch` follows [Semantic Versioning](https://semver.org/). Teams build CI gates,
baselines, suppressions and organisation policies on top of the plugin, so this page lists
exactly which surfaces are stable, what counts as a breaking change, and how names are retired
without breaking anyone.

The version lives in `plugins/pragmatic-arch/.claude-plugin/plugin.json` and is mirrored by
`pyproject.toml`, `pragmatic_arch.__version__` and the newest `CHANGELOG.md` heading (CI and
`pa doctor` check they agree). The marketplace entry carries no version.

## Pre-1.0 rule

While the version is `0.y.z`, a breaking change bumps the **minor** number (`0.1.x` → `0.2.0`)
and patch releases never break anything. From `1.0.0` on, breaking changes bump the major
number. Either way, every breaking change is listed under **Breaking** in the changelog with
migration steps.

## Stable surfaces (breaking to change)

| Surface | Contract |
|---|---|
| **Rule ids** | `PREFIX-NAME` ids never change meaning and are never reused. `pa-ignore[...]` comments, `disabled_rules`, policy `locked_rules` and baselines depend on them. |
| **Categories** | The closed category vocabulary (see [`rules.md`](rules.md#categories)). Renaming or removing one breaks baselines and eval answer keys. |
| **Fingerprint algorithm** | `sha1("<rule_id>\|<path>\|<key>\|<evidence>")` as a 40-char hex digest, computed with `usedforsecurity=False`, where `path` is the repository-relative POSIX path (empty for repository-level findings), `key` the rule's disambiguator, and `evidence` the redacted snippet with all whitespace runs collapsed to single spaces. Line numbers are deliberately excluded. Changing any part, including how evidence is extracted or redacted for a rule, changes fingerprints and is breaking. |
| **Configuration keys** | Every key, value set and default meaning in `.pragmatic-arch.json` ([`configuration.md`](configuration.md)), the organisation policy keys, and the plugin options `hooks_enabled` and `hook_profile` with values `minimal`, `standard`, `strict`. |
| **JSON output** | The envelope `{"tool", "version", "schema_version", "command", "result"}` of every `--format json` command. Within one `schema_version` fields are only added; removing, renaming or retyping a field increments `schema_version` (currently `1`). |
| **CLI** | Subcommand names, documented flags, and exit codes (0 ok, 1 findings at or above `--fail-on` or lint failure, 2 usage or configuration error, 3 from `review`/`scan` when `--fail-on` is not `none` and an analyzer crashed or failed to load (takes precedence over 1), 127 from the launcher when no Python 3.10+ exists; `pa hook` always exits 0). |
| **Suppression formats** | `pa-ignore[RULE-ID, ...]: reason` syntax and the `.pragmatic-arch/baseline.json` format. |
| **Component names** | Plugin `pragmatic-arch`, marketplace `pragmatic-arch-marketplace`, the 16 command names (`/pragmatic-arch:<name>`) and their documented arguments, skill and agent names. Renames use Claude Code's `renames` map in the marketplace, never a silent change. |
| **Artifact contract** | Default artifact paths (`docs/architecture/**`, `architecture-decision-log/`) and the keys of the fenced ```` ```pragmatic-arch <kind> ```` JSON blocks that commands write and the CLI reads (`drivers`, `domain`, `environment`, `deployment`, `release`, `testing`, `stage`). |
| **Hook behaviour classes** | Which hooks may block (secrets, staging secret files, `strict` boundaries) and that every hook fails open. Making a non-blocking hook block by default is breaking. |

## Not stable (may change in any release)

- Wording of messages, remedies, report Markdown and text output. Parse `--format json`, not text.
- Default severities and thresholds, and new rules. These are **Changed**/**Added** entries in
  the changelog because they can change what `--fail-on` gates see; pin the plugin version in
  CI if you gate on findings.
- Which files an analyzer reads, analyzer heuristics, precision and recall (tracked by evals).
- Hook output text and budgets, the review cache and hook state formats (validated on read and
  rebuilt when the schema does not match).
- Internal Python modules. The `pragmatic_arch` package is not a library API.

## Retiring a name (alias and deprecation policy)

1. **Introduce the new name** and keep the old one working through an alias table:
   `CATEGORY_ALIASES` for categories (for example `deployment-strategy` → `release-strategy`),
   a rule-id alias table for rule ids (introduced with the first rule rename), and
   accepted-but-warned keys for configuration. Old
   `pa-ignore` ids, `disabled_rules`, `locked_rules` and baselines keep matching.
2. **Announce** the deprecation under **Deprecated** in the changelog with the replacement;
   `pa doctor` and config warnings name every deprecated id or key still in use.
3. **Keep the alias for at least one minor release** and until the next breaking release.
4. **Remove** the alias only in a breaking release, listed under **Breaking** with the
   migration (for example "replace `pa-ignore[OLD-ID]` with `pa-ignore[NEW-ID]`; regenerate the
   baseline with `pa scan --baseline write`").

Fingerprint changes cannot be aliased; when one is unavoidable, the release notes say which
rules are affected and that baselines must be regenerated.

## Platform support

| Component | Supported |
|---|---|
| Python | 3.10, 3.11, 3.12, 3.13 (CI tests 3.10 and 3.13 on every push, all four nightly) |
| OS | macOS, Linux, Windows (with Git Bash, which Claude Code uses as its shell) |
| Claude Code | 2.1.300 or newer; manifests are validated in CI with a pinned CLI (currently 2.1.336) |

Dropping a Python version or a Claude Code version range is a breaking change.
