# Contributing to pragmatic-arch

Thanks for helping. This file covers the workflow, the standards every change must meet, and
the content policy that protects the book this plugin is built on.

## Ground rules

1. **Paraphrase only.** The method comes from *Master Software Architecture: A Pragmatic Guide*
   by Maciej "MJ" Jedrzejewski. Never paste the book's prose into skills, commands, agents,
   docs, code comments or tests. Write the idea in your own words; quotes are limited to a few
   words (never more than 15) and should be rare. Cite the step instead, for example
   `# Book Step 8: IDOR`. See [ADR 0007](docs/architecture-decision-log/0007-paraphrase-only-content-policy.md).
2. **Stdlib-only runtime.** Code under `plugins/pragmatic-arch/scripts/` imports only the Python
   standard library and runs on Python 3.10 to 3.13 on macOS, Linux and Windows. Dev tools
   (pytest, hypothesis, ruff, mypy, pyyaml for evals) live in `pyproject.toml`
   `[dependency-groups] dev`. See [ADR 0002](docs/architecture-decision-log/0002-stdlib-only-python-runtime.md).
3. **No network, no telemetry.** Nothing in the plugin may open a socket. Tests enforce it.
4. **Hooks fail open.** Any error in a hook means exit 0 and no output. Blocking is reserved for
   high-precision findings and must be configurable. See [`docs/hooks.md`](docs/hooks.md).
5. **Rules are data with stable ids.** Renaming a rule id or category, changing the fingerprint
   algorithm, a config key or the JSON envelope is a breaking change; follow
   [`docs/compatibility.md`](docs/compatibility.md).

## Setup

```bash
python -m venv .venv
.venv/bin/python -m pip install --group dev      # pip >= 25.1; or `uv sync`
make help
```

Claude Code itself is only needed for `make validate` (`claude plugin validate`) and for
trying the plugin: `claude --plugin-dir plugins/pragmatic-arch`, then `/reload-plugins` after edits.

## Workflow (strict TDD)

1. Write a failing test first, in the right layer:
   - `tests/unit/<area>/`: pure functions;
   - `tests/property/<area>/`: Hypothesis invariants for every parser, calculator and graph algorithm;
   - `tests/integration/<area>/`: CLI subcommands and analyzers on fixture repos built in `tmp_path`;
   - `tests/behavior/<area>/`: hook entry points fed real hook JSON (Given/When/Then names);
   - `tests/plugin/`: structure and health invariants of the plugin itself.
2. Make it pass with the smallest change, then refactor.
3. Keep tests deterministic: no network, no real clock (inject `now` or set
   `PRAGMATIC_ARCH_NOW`), temporary directories only. Hypothesis runs the derandomised
   `deterministic` profile unless `HYPOTHESIS_PROFILE` says otherwise.
4. Before pushing, run `make ci`. It must be green:
   - `ruff check` and `ruff format --check` (line length 100);
   - `mypy --strict` on the package;
   - pytest with **100 % line and branch coverage** (`# pragma: no cover` only for the
     `if __name__ == "__main__":` guard);
   - `pa doctor` on the plugin;
   - deterministic evals with their precision/recall gates and ratchet.

## Code standards

- Functional core, imperative shell: pure functions over immutable data
  (`@dataclass(frozen=True)`, tuples, `frozenset`, `MappingProxyType`); I/O, clock, environment
  and subprocesses are injected at thin edges.
- Google-style docstrings on every module, class, function and method; type hints everywhere.
- Small single-purpose functions; extend through registries (rules, analyzers, import parsers)
  instead of editing `if` chains. Name the pattern in the docstring when you use one.
- Comments explain *why*. Build findings only through `Rule.at` so evidence is redacted.
- Every new CLI subcommand ships with tests, `--help` text, a docs entry and a `doctor` check.

## Markdown components

- **Skills** (`skills/<name>/SKILL.md`): `name` equals the folder; the description starts with
  "Use when" and names concrete moments; `user-invocable: false` unless it is a user verb;
  ≤ 150 lines with hard rules first; detail in one-topic `references/*.md` files.
- **Commands** (`commands/<name>.md`): user verbs, `disable-model-invocation: true` (except
  `review`), ≤ 60 lines; arguments, skill, agents, `pa` calls, outputs, done-when, and a final
  `Next:` line. `allowed-tools` pre-approves only what the command needs.
- **Agents** (`agents/<name>.md`): read-only reviewers (`tools: Read, Grep, Glob, Bash`),
  `model: inherit`, one preloaded skill, the shared findings schema.
- Invoke the CLI everywhere as `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" <args>`.
- End every skill with the credit line: Method: *Master Software Architecture* by
  Maciej 'MJ' Jedrzejewski.

## Commits and pull requests

- [Conventional Commits](https://www.conventionalcommits.org/): `feat(hooks): …`,
  `fix(security): …`, `docs: …`, `test: …`, `ci: …`. Mark breaking changes with `!` and a
  `BREAKING CHANGE:` footer.
- One logical change per pull request; update `CHANGELOG.md` under `[Unreleased]`.
- Architecture decisions about the plugin itself go in
  [`docs/architecture-decision-log/`](docs/architecture-decision-log/) as a new numbered record;
  records are immutable, so supersede instead of editing.
- Never commit secrets. The example projects contain deliberately fake, seeded secrets for the
  evals; they are allowlisted and must stay fake.

## Reporting security issues

Do not open a public issue; follow [`SECURITY.md`](SECURITY.md).
