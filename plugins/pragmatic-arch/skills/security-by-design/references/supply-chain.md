# Supply chain — category `supply-chain`

## The four parts

**Scenario.** An app depends on a validation library. Version 1.0.0 has a hole, fixed in
1.0.1, but nobody notices the release and the app keeps the vulnerable version. Years
later a long-dormant package suddenly publishes a new release that introduces a new hole
(or malware), and an automatic upgrade pulls it in.

**Why it happens.** Nobody monitors updates; notifications are ignored; major upgrades are
postponed because they are painful; dead libraries stay in place; dormant packages that
"come back to life" are trusted without a look.

**Prevention.**
- Your software is only as strong as its weakest package: your code plus every NPM, NuGet,
  PyPI, Maven package and base image.
- Turn on update automation (Dependabot or Renovate: alerts plus automatic pull requests)
  for **every** ecosystem in the repo, and still review each update so it does not break
  your code.
- When an update is known to be painful but fixes vulnerabilities, plan it and do it soon.
- For a dead project, in order of preference: replace it → implement the needed part
  yourself → fork it and maintain it internally.
- A package that suddenly updates after years of silence is suspicious: wait, verify the
  maintainers and the diff, then adopt.

**Misconception.** "A stable version stays safe forever." Vulnerabilities are found in old
versions all the time; stable only means unchanged.

## Plugin additions (beyond the book's advice)

- Commit lockfiles (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`,
  `uv.lock`, `packages.lock.json`) and install from them in CI (`npm ci`).
- Avoid floating versions (`*`, `latest`, open Maven ranges, Gradle `+`, `FROM image`
  without a tag or with `:latest`).
- Pin third-party CI actions to a commit SHA.
- Add a dependency audit step in CI (`npm audit`, `pip-audit`, `osv-scanner`,
  `dotnet list package --vulnerable`, `trivy`, `grype`, a dependency-review action).
- Never pipe a downloaded script into a shell in CI or docs (`curl … | sh`); the bash guard
  hook asks before running such commands.

## What `pa` flags

| Signal | Precision |
|---|---|
| No Dependabot/Renovate configuration at all | high (the book's explicit recommendation) |
| Ecosystems present but missing from the update configuration | medium |
| Manifest without a lockfile; unpinned Python requirements | medium |
| Floating versions; unpinned CI actions; no audit step in CI | medium |
| `curl … \| sh` in CI | high |
| `npm install` instead of `npm ci` in CI | low |
| Lockfile untouched for a long time (git; plugin default 90 days) | medium |

Dead or dormant packages need registry metadata, which the offline scanner does not fetch:
ask the user, or check the registry pages manually for each critical dependency.

## Dependency policy (template for `security.md`)

| Item | Value |
|---|---|
| Automation tool and config path | |
| Ecosystems covered | |
| Review rule (who approves, tests required) | |
| Security-patch merge target (plugin suggestion: days, not weeks) | |
| Major-upgrade backlog (package, current → target, plan) | |
| Dead projects and decision (replace / implement / fork) | |
| Dormant-revival rule (wait period, verification steps) | |

## Questions to ask

- Is update automation on for every ecosystem, and how fast are security PRs merged?
- Which dependencies are dead or a major version behind?
- How do we verify a package that revives after a long silence?
- Are lockfiles committed and used in CI?
