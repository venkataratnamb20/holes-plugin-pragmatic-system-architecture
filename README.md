# pragmatic-arch-marketplace

A Claude Code plugin marketplace hosting **`pragmatic-arch`**: pragmatic software architecture
for Claude Code, following the 8-step method of
***Master Software Architecture: A Pragmatic Guide*** by **Maciej "MJ" Jedrzejewski** (2024).

The plugin helps you understand drivers, discover the business domain, recognise the
environment, choose deployment and release strategies, focus testing, evolve the architecture
and keep it secure. It defaults to the simplest architecture the drivers justify, backs each
finding with a `file:line` or a number, and keeps its hooks quiet and fail-open.

> **Credit.** The method and its ideas belong to the book and its author. Everything here is
> paraphrased in our own words; no part of the book is reproduced beyond a few words. Read the
> book for the full reasoning. This is an independent project, not affiliated with the author.

## First 5 minutes

```text
/plugin marketplace add venkataratnamb20/holes-plugin-pragmatic-system-architecture
/plugin install pragmatic-arch@pragmatic-arch-marketplace
/pragmatic-arch:doctor
```

The repository is private: installing needs a GitHub login with read access (Claude Code uses
your git credentials). Then:

- **New system (greenfield):** `/pragmatic-arch:start` shows a ✓/✗ page for the 8 steps,
  opts the project in with your consent, starts the decision log and walks you to drivers.
- **Existing codebase (brownfield):** `/pragmatic-arch:review` runs every analyzer once,
  launches the specialist reviewers that have work to do, and returns a prioritised plan with
  ADR drafts (`--quick` without agents, `--deep` with all five).

Local development, one session only: `claude --plugin-dir plugins/pragmatic-arch`.

Requirements: Claude Code 2.1.300+ (validated with 2.1.336), Python 3.10+ (standard library
only; nothing to install), a POSIX `sh` (Git Bash on Windows), and optionally `git`.

### Demo

Sample projects live in `examples/`; open Claude Code inside one and run the suggested command.

| Path | Try |
|---|---|
| `examples/legacy-bbom-py/` | `/pragmatic-arch:review` (a big ball of mud with seeded problems) |
| `examples/distributed-monolith-ts/` | `/pragmatic-arch:review --deep`, then `/pragmatic-arch:deployment` |
| `examples/modmonolith-py/` | `/pragmatic-arch:boundaries` (a healthy modular monolith) |
| `examples/greenfield-brief/` | `/pragmatic-arch:start` (a brief, no code) |

Without Claude: `sh plugins/pragmatic-arch/scripts/pa review --path examples/legacy-bbom-py`.

## What's inside

- **16 commands** (user verbs, `/pragmatic-arch:<name>`):

  | Command | Purpose |
  |---|---|
  | `start` | Journey status, opt-in, first decision-log record |
  | `drivers` | Capture and classify architectural drivers |
  | `tradeoff` | Decide which bar absorbs a changed driver |
  | `domain` | Workshops, subdomains, bounded contexts, context map |
  | `environment` | Team, infrastructure, SLA, traffic, budget, deadline |
  | `capacity` | SLA, RPS, instance, storage, runway and cost calculators |
  | `deployment` | One deployable or many, recorded as an ADR |
  | `boundaries` | Module boundaries in `.pragmatic-arch.json`, import and data checks |
  | `release` | Release strategy, parallel change plans, post-mortems |
  | `testing` | Test shape now vs target, load and pentest plans |
  | `evolve` | Evolution stage and the smallest next step |
  | `adr` | New, supersede, lint and index decision records |
  | `security` | Step-8 security review with verified findings |
  | `debt` | Tech-debt register, 1:5 budget, DORA estimates |
  | `review` | Full brownfield review with specialist reviewers |
  | `doctor` | Health check; explains quiet hooks |

- **18 skills** that Claude applies on its own (drivers, domain workshops, bounded contexts,
  environment, capacity and SLA, deployment, modular monolith, messaging, release, testing,
  evolution, decision log, scaling ladder, domain model, security, engineering practices,
  journey) plus the user-only `kata`.
- **7 read-only agents:** `boundary-reviewer`, `release-reviewer`, `test-reviewer`,
  `security-auditor`, `evolution-reviewer`, `environment-scout`, `kata-grader`.
- **Hooks** with `minimal`, `standard` (default) and `strict` profiles: secret deny and a
  risky-command guard everywhere; architecture notes only in opted-in projects.
- **`pa` CLI** (stdlib-only Python): analyzers, calculators, decision helpers, ADR tooling.

The full user guide (skills, agents, hooks table, files written, troubleshooting, updating) is
[`plugins/pragmatic-arch/README.md`](plugins/pragmatic-arch/README.md).

## Privacy and security

No network access, no telemetry, nothing leaves your machine through the plugin. Caches and hook
state live in the plugin home (`$PRAGMATIC_ARCH_HOME`, else your OS per-user data directory, see
[`docs/configuration.md`](docs/configuration.md#plugin-home)), never in your repository. Threat
model and reporting:
[`SECURITY.md`](SECURITY.md).

## Documentation

| Document | For |
|---|---|
| [`docs/hooks.md`](docs/hooks.md) | Every hook, profiles, budgets, the opt-in rule, how to disable |
| [`docs/configuration.md`](docs/configuration.md) | `.pragmatic-arch.json` and the organisation policy schema |
| [`docs/admin-guide.md`](docs/admin-guide.md) | Rolling the plugin out to a team or organisation |
| [`docs/rules.md`](docs/rules.md) | Rule ids, categories, severities and suppression |
| [`docs/compatibility.md`](docs/compatibility.md) | SemVer surfaces and the deprecation policy |
| [`docs/release-checklist.md`](docs/release-checklist.md) | Cutting a release |
| [`docs/architecture-decision-log/`](docs/architecture-decision-log/) | This project's own decisions |

## Repository layout

```text
.claude-plugin/marketplace.json   marketplace catalog (no version: plugin.json owns it)
plugins/pragmatic-arch/           the plugin; only this folder is copied to users
  .claude-plugin/plugin.json      manifest, version, userConfig
  commands/ skills/ agents/ hooks/
  scripts/pa  scripts/pa.py  scripts/pragmatic_arch/   launcher, CLI, stdlib-only package
tests/                            unit, property, integration, behaviour and plugin tests
evals/                            deterministic evals against examples/ (precision/recall gates)
examples/                         sample projects used by the demo and the evals
docs/                             user, admin and maintainer documentation
```

## Development

```bash
python -m venv .venv && .venv/bin/python -m pip install --group dev   # pip >= 25.1 (or: uv sync)
make help                  # list targets
make lint typecheck        # ruff, ruff format --check, mypy --strict
make cov                   # full suite with the 100% line + branch coverage gate
make evals                 # deterministic evals (precision/recall gates)
make validate              # claude plugin validate on the marketplace and the plugin
make ci                    # what CI runs locally
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for the TDD workflow, the content policy and commit
conventions, and [`CHANGELOG.md`](CHANGELOG.md) for releases.

## License

[MIT](LICENSE) © Venkataratnam B.
