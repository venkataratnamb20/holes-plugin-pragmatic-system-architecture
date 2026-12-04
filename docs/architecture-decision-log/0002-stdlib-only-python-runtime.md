# 2. Stdlib-only Python runtime

Date: 2026-12-04

## Problem

The plugin needs real analysis (import graphs, SQL and migration parsing, git history, secret
detection, SLA and capacity arithmetic) that runs on users' machines: inside hooks on every
edit and from commands. Claude Code installs only Node lockfile dependencies for plugins; a
Python dependency would need a virtual environment created at session start, network access,
and a working compiler toolchain for some packages. Hooks must start and finish in well under
two seconds on macOS, Linux and Windows, and must never break the user's session.

## Decision

Write all runtime code in Python using only the standard library, supporting Python 3.10 to
3.13. A POSIX launcher (`scripts/pa`) probes `PRAGMATIC_ARCH_PYTHON`, `python3`, `python` and
`py -3` for 3.10+ without consuming stdin and `exec`s `pa.py`; without a suitable interpreter
it exits 0 silently for hooks and prints an install hint (exit 127) for everything else.
Development-only tools (pytest, hypothesis, pytest-cov, ruff, mypy, pyyaml for evals) live in
`pyproject.toml` `[dependency-groups] dev` and are never imported by plugin code.

## Consequences

### Pros

- Zero install step: the plugin works as soon as it is copied into the cache.
- No network access is ever needed at runtime, which keeps the no-network promise simple.
- No supply-chain exposure through runtime dependencies; nothing to pin or audit for users.
- Fast hook start-up: only the modules a hook needs are imported, lazily.

### Cons

- Parsers for YAML, TOML-like and language syntax are hand-written or regex-based, so they are
  less complete than dedicated libraries and need property-based tests to stay robust.
- Python 3.10+ must already be installed; older system interpreters (for example macOS's 3.9)
  are ignored and hooks stay silent until the user installs a newer one.
- Contributors cannot reach for convenient packages and must justify every parsing shortcut.

## Considered alternatives

- Python with pinned third-party packages in a venv under `${CLAUDE_PLUGIN_DATA}` - first-run
  latency, needs network, fails offline and behind strict proxies.
- Node.js scripts - Node is present wherever Claude Code runs, but the analysis ecosystem
  (`ast` for Python sources, rich standard library) favours Python and the team's skills are
  Python-first.
- A compiled binary per platform - fastest, but multiplies release artifacts, needs signing
  and is opaque to reviewers.
- Markdown-only plugin (no code) - cannot give evidence-backed findings or deterministic numbers.
