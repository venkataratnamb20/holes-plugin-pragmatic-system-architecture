# Release checklist

For maintainers cutting `pragmatic-arch` X.Y.Z. Work on a clean `main`; every step must pass
before the tag is pushed. What counts as breaking is defined in
[`compatibility.md`](compatibility.md).

## 1. Decide the version

- [ ] Read the changes since the last tag (`git log pragmatic-arch--v<last>..HEAD --oneline`).
- [ ] Any change to rule ids, categories, the fingerprint algorithm, config or policy keys,
      plugin options, the JSON envelope, CLI names, flags or exit codes, component names, or
      the artifact contract? Then it is breaking: bump the minor number while on `0.y`
      (the major number from `1.0` on). New features bump the minor number; fixes bump the patch.
- [ ] Deprecated aliases due for removal are removed only in a breaking release.

## 2. Bump the version in every source

- [ ] `plugins/pragmatic-arch/.claude-plugin/plugin.json` → `"version"`
- [ ] `pyproject.toml` → `[project] version`
- [ ] `plugins/pragmatic-arch/scripts/pragmatic_arch/core/version.py` → `__version__`
- [ ] `CHANGELOG.md`: move `[Unreleased]` items under `## [X.Y.Z] - YYYY-MM-DD`, with
      **Breaking** (and migration steps), **Deprecated**, **Added**, **Changed**, **Fixed**,
      **Security** sections as needed.
- [ ] The marketplace entry in `.claude-plugin/marketplace.json` still has **no** `version`.
- [ ] `python .github/scripts/release_notes.py --check` passes.

## 3. Quality gates (all green)

- [ ] `make ci`: ruff, format check, `mypy --strict`, pytest with 100% line + branch coverage,
      `doctor`, hook smoke test, the project's own ADR lint, deterministic evals.
- [ ] CI on `main` is green on the full matrix (ubuntu, macOS, Windows × Python 3.10, 3.13),
      and the latest nightly (all Python versions, Hypothesis `explore` profile) is green.
- [ ] Evals: every per-family gate met, no regression against `evals/baseline.json` (ratchet),
      zero true-negative violations; update the baseline only for real improvements.
- [ ] LLM scenario evals (`evals/scenarios/`) recorded in `evals/results/scenarios.md`, no
      worse than the previous release.
- [ ] `make validate-strict`: `claude plugin validate --strict` on the marketplace and the plugin
      with the pinned CLI; optionally `--profile directory` before a directory submission.
- [ ] `claude plugin details pragmatic-arch` from a local install: always-on context cost not
      noticeably higher than the previous release (about 2,300 tokens in 0.1.0).

## 4. Security review

- [ ] New or changed regexes reviewed for catastrophic backtracking and fuzzed by property tests.
- [ ] New or changed hooks: still fail open, within budgets, blocking only on high-precision rules.
- [ ] No new network-capable imports; the no-network and secret-canary tests pass.
- [ ] Anything new that reaches the model through `additionalContext` is built from values the
      plugin controls and is described in `SECURITY.md`.
- [ ] GitHub Actions still pinned by full commit SHA; workflow permissions unchanged or reduced.

## 5. Documentation

- [ ] READMEs (root and plugin): command, skill and agent counts and tables still accurate.
- [ ] `docs/hooks.md`, `docs/configuration.md`, `docs/rules.md` reflect new hooks, keys, rules.
- [ ] Architecture decisions taken in this release recorded in `docs/architecture-decision-log/`
      (`pa adr new`, then `pa adr index`).
- [ ] No book text beyond a few quoted words anywhere (paraphrase guard green; spot-check new
      skills and references).

## 6. Tag and publish

- [ ] Commit: `chore(release): pragmatic-arch X.Y.Z`.
- [ ] `claude plugin tag plugins/pragmatic-arch --dry-run` (checks `plugin.json` and the
      marketplace entry agree), then
      `claude plugin tag plugins/pragmatic-arch --push` → creates and pushes `pragmatic-arch--vX.Y.Z`.
      Sign the tag if your policy requires it.
- [ ] The `Release` workflow verifies versions against the tag, validates, runs `doctor` and
      publishes the GitHub release with the changelog section.

## 7. Verify the published release

- [ ] Clean install: with an empty `CLAUDE_CONFIG_DIR`, `claude plugin marketplace add
      venkataratnamb20/holes-plugin-pragmatic-system-architecture#pragmatic-arch--vX.Y.Z`, `claude plugin install
      pragmatic-arch@pragmatic-arch-marketplace`, `claude plugin list --json` shows `X.Y.Z`,
      `/pragmatic-arch:doctor` is all PASS on a sample project.
- [ ] Upgrade: from the previous tag, `/plugin marketplace update pragmatic-arch-marketplace`
      then `claude plugin update pragmatic-arch@pragmatic-arch-marketplace`; existing baselines
      and `pa-ignore` comments still match (unless the release notes say otherwise).
- [ ] Announce the release and the update command; third-party marketplaces do not auto-update
      by default.
