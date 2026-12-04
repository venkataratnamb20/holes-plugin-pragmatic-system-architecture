# Changelog

All notable changes to `pragmatic-arch` are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). What counts as a breaking change
(rule ids, categories, the fingerprint algorithm, config keys, the JSON `schema_version`) is
defined in [`docs/compatibility.md`](docs/compatibility.md); every release lists such changes
under **Breaking**.

The version lives in `plugins/pragmatic-arch/.claude-plugin/plugin.json` and must match
`pyproject.toml`, `pragmatic_arch.__version__` and the newest heading below. The marketplace
entry carries no version.

## [Unreleased]

## [0.1.0] - 2026-12-04

First public release. Method: *Master Software Architecture: A Pragmatic Guide* by
Maciej "MJ" Jedrzejewski (paraphrased; no book text reproduced).

### Added

- Marketplace `pragmatic-arch-marketplace` hosting the `pragmatic-arch` plugin from
  `plugins/pragmatic-arch/`.
- **16 commands** as user verbs: `start`, `drivers`, `tradeoff`, `domain`, `environment`,
  `capacity`, `deployment`, `boundaries`, `release`, `testing`, `evolve`, `adr`, `security`,
  `debt`, `review` (`--quick`/`--deep`) and `doctor`.
- **18 skills** of model knowledge covering the eight steps and the book's extras, including
  the user-only `kata` practice skill; each skill keeps hard rules first and detail in
  `references/`.
- **7 read-only agents**: `boundary-reviewer`, `release-reviewer`, `test-reviewer`,
  `security-auditor`, `evolution-reviewer`, `environment-scout` and `kata-grader`, sharing one
  findings schema.
- **Hooks** (`session-start`, `user-prompt`, `pre-write`, `pre-bash`, `post-write`, `stop`) with
  `minimal`/`standard`/`strict` profiles set through plugin options `hooks_enabled` and
  `hook_profile`. Security hooks run everywhere; the rest only in opted-in projects. All hooks
  fail open, stay within output budgets and finish within a 1.5 s watchdog.
- **`pa` CLI** behind a POSIX launcher (`scripts/pa`) that finds Python 3.10+ and fails open for
  hooks: repository analyzers (modules, database, messaging, deployment, release, tests shape,
  history, security, domain model, holism), the `review` pipeline with evolution stage and
  journey status, SLA/capacity/economics calculators, deployment and release decision helpers,
  driver, board and context-map linters, ADR tooling (`init`, `new`, `supersede`, `lint`,
  `index`) and `doctor`.
- Suppressions: inline `pa-ignore[RULE-ID]: reason`, `disabled_rules`, `ignore_paths` and a
  shared `.pragmatic-arch/baseline.json` keyed by finding fingerprints.
- Optional organisation policy (`PRAGMATIC_ARCH_POLICY` or `<plugin data>/policy.json`) with
  floors a repository cannot lower: `min_security_block`, `locked_rules`, `max_ignore_globs`.
- JSON output envelope with `schema_version: 1`.
- Example projects in `examples/` and deterministic evals with precision/recall gates.
- Documentation: user guide, hooks reference, configuration, admin guide, rule index,
  compatibility contract, release checklist, security policy and this project's own
  architecture decision log.

### Security

- No network access and no telemetry; review cache and hook state live in the plugin data
  directory, never in the user's repository; hardened read-only `git` invocations; secret values
  redacted from all output.
