# 8. Resolve the plugin home from PRAGMATIC_ARCH_HOME or the OS data directory

Date: 2026-12-04

Supersedes: [ADR-0005](0005-review-cache-in-plugin-data-dir.md)

## Problem

ADR-0005 moved everything the plugin writes for itself (review cache, hook session state,
organisation policy) out of the repository and into `${CLAUDE_PLUGIN_DATA}`, with an XDG or
LOCALAPPDATA fallback when that variable is missing. In practice the variable is missing more
often than expected: Claude Code exports it to hook processes, but commands and agents run
`pa` through the Bash tool, whose environment does not contain it. The result was two
directories for one user:

- `pa review` (Bash tool) wrote its cache to the fallback location, while the SessionStart
  hook looked under `${CLAUDE_PLUGIN_DATA}` and never found it.
- `pa doctor` reported the fallback directory, not the one the hooks used.
- An organisation `policy.json` placed in one directory applied to hooks or to commands, but
  not to both.

The decision that the plugin's own files stay outside the repository still holds; only the way
the directory is located was wrong.

## Decision

Every process locates one **plugin home** from inputs that the hook environment and the Bash
tool share:

1. `$PRAGMATIC_ARCH_HOME` when it is set (tests, CI, shared or managed machines);
2. otherwise the per-user data directory of the operating system:
   `$XDG_DATA_HOME/pragmatic-arch` (only when absolute) or `~/.local/share/pragmatic-arch` on
   Linux and other POSIX systems, `~/Library/Application Support/pragmatic-arch` on macOS,
   `%LOCALAPPDATA%\pragmatic-arch` (else `~/AppData/Local/pragmatic-arch`) on Windows.

`CLAUDE_PLUGIN_DATA` is ignored everywhere. `PRAGMATIC_ARCH_POLICY` still overrides the
policy file alone. The layout under the home is unchanged from ADR-0005:
`cache/<repo key>/last-review.json`, `state/<session>.jsonl` (plus `state/last-error.json`)
and `policy.json`. One module, `core.paths`, owns the resolution; hooks, `pa review`,
`pa doctor` and the policy loader all call it instead of computing paths themselves. The
doctor's hook dry run points `PRAGMATIC_ARCH_HOME` at a temporary directory so a health check
never writes into the real home.

## Consequences

### Pros

- Hooks, commands, agents and `pa` run from a terminal read and write the same files, so the
  SessionStart hook sees the review that `/pragmatic-arch:review` just cached.
- One policy file governs hooks and commands alike.
- Behaviour no longer depends on a variable the plugin does not control; tests and CI pin
  the directory with one variable.
- The repository still cannot plant a cache, state or policy (the ADR-0005 threat stays
  closed).

### Cons

- Uninstalling the plugin no longer removes these files with Claude Code's plugin data; users
  delete the plugin home themselves (documented in the admin guide).
- A user who relied on `${CLAUDE_PLUGIN_DATA}` loses the old cache once; the next review
  recreates it. A policy file there must be moved to the new home or named with
  `PRAGMATIC_ARCH_POLICY`.
- The cache is still per machine and per user, and moving a repository still changes its key.

## Considered alternatives

- Keep `${CLAUDE_PLUGIN_DATA}` and pass it to `pa` on every command line - every command,
  skill and agent would have to remember the flag, and Bash cannot read the hook's
  environment to supply it.
- Have hooks copy the variable into a file the Bash tool can read - adds a second source of
  truth that can go stale, and a repository-independent pointer file would itself need a
  fixed location.
- Write the cache in both places - doubles the writes and still leaves the policy ambiguous.
