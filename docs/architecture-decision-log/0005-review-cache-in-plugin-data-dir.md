# 5. Keep the review cache in the plugin data directory, not the repository

Date: 2026-12-04

## Problem

The SessionStart hook shows the model a few facts from the last `pa review` (evolution stage,
open HIGH findings) without re-running analyzers. The first design cached the review in
`.pragmatic-arch/cache/last-review.json` inside the user's repository. Anything inside a
repository is controlled by whoever wrote that repository: a cloned project could ship a forged
cache whose "findings" carry instructions, and the hook would inject them into the model's
context at session start. Hook session state had the same exposure, and repository-local cache
files also clutter `git status` and need `.gitignore` entries.

## Decision

Store everything the plugin generates for itself under the plugin data directory:
`${CLAUDE_PLUGIN_DATA}` when Claude Code provides it, otherwise `%LOCALAPPDATA%\pragmatic-arch`
on Windows or `$XDG_DATA_HOME/pragmatic-arch` (default `~/.local/share/pragmatic-arch`)
elsewhere.

- Review cache: `<data>/cache/<first 16 hex of sha256(realpath(repo root))>/last-review.json`,
  written atomically.
- Hook session state: append-only JSONL in `<data>/state/` (a `0700` directory) named by a hash
  of the session id, pruned after seven days.
- Organisation policy: `<data>/policy.json` or `$PRAGMATIC_ARCH_POLICY`.

The SessionStart hook still treats the cache as untrusted: it validates the schema version,
drops findings older than 30 days, and renders only enums, counts, rule ids and sanitised,
length-capped paths. Human-facing reports are written only where the user asks
(`review --out docs/architecture/review`).

## Consequences

### Pros

- A repository cannot plant text that a hook shows the model.
- Nothing appears in `git status`; no `.gitignore` edits are needed.
- The cache survives plugin updates and is removed with the plugin's data on uninstall.

### Cons

- The cache is per machine and per user; teammates do not share the last review.
- Moving or re-cloning a repository changes its key, so the first session after a move shows
  no cached facts until `review` runs again.
- `pa` run outside Claude Code falls back to the XDG or LOCALAPPDATA location, which differs
  from `${CLAUDE_PLUGIN_DATA}`; both sides must resolve the same directory for the cache to be
  found.

## Considered alternatives

- Cache inside the repository with schema validation only - validation narrows the attack but
  a forged file still controls which ids and paths are shown.
- No cache, run analyzers at session start - too slow for a hook with a 1.5 s budget on large
  repositories.
- A cache in the system temp directory - shared with other users on multi-user machines and
  cleared unpredictably.
