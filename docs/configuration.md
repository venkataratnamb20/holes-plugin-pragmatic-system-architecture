# Configuration

Everything works without configuration. Two optional files change behaviour:

| File | Owner | Purpose |
|---|---|---|
| `.pragmatic-arch.json` at the project root | the repository's team | Paths, modules, rule selection, thresholds, hook tightening. Creating it also **opts the project in** to the advisory hooks. |
| Organisation policy (`$PRAGMATIC_ARCH_POLICY` or `<plugin home>/policy.json`) | an administrator | Floors that no repository can lower. See [`admin-guide.md`](admin-guide.md). |

User-level switches for the hooks (`hooks_enabled`, `hook_profile`) are plugin options, set
in `/plugin` → pragmatic-arch → configure; see [`hooks.md`](hooks.md).

`sh plugins/pragmatic-arch/scripts/pa doctor --project .` (or `/pragmatic-arch:doctor`)
validates both files and explains every adjustment the policy made.

## `.pragmatic-arch.json`

All keys are optional. A complete example with the defaults spelled out:

```json
{
  "docs_dir": "docs/architecture",
  "adr_dir": "architecture-decision-log",
  "modules": [
    {
      "name": "billing",
      "paths": ["src/modules/billing/**"],
      "public": ["api.py", "contracts/**"],
      "allowed_deps": ["catalog"],
      "complexity": "complex"
    },
    {
      "name": "catalog",
      "paths": ["src/modules/catalog/**"],
      "complexity": "crud"
    }
  ],
  "ignore_paths": ["legacy/**", "**/generated/**"],
  "disabled_rules": ["DOM-PRIMITIVE-SENSITIVE"],
  "thresholds": {
    "branch_max_age_days": 2,
    "hotspot_top_n": 10,
    "stale_flag_days": 90
  },
  "hooks": {
    "enabled": true,
    "security_block": "secrets",
    "boundary": "warn",
    "reminders": true,
    "prompt_nudges": true
  }
}
```

### Top-level keys

| Key | Type | Default | Meaning |
|---|---|---|---|
| `docs_dir` | string | `"docs/architecture"` | Where step artifacts (`drivers.md`, `environment.md`, …) live. |
| `adr_dir` | string or `null` | `null` = auto-detect | Decision-log folder. Auto-detection tries `architecture-decision-log/`, `docs/adr/`, `docs/decisions/`, `doc/adr/`, `adr/` in that order and falls back to `architecture-decision-log/`. |
| `modules` | list of objects | `[]` | Declared modules (bounded contexts) of a modular monolith; see below. Declaring them enables boundary checks in `post-write` and makes `review` use them instead of inferring. |
| `ignore_paths` | list of globs | `[]` | Excluded from analysis and findings. |
| `disabled_rules` | list of rule ids or `fnmatch` patterns | `[]` | Never reported, e.g. `"SEC-LOG-*"`. Rules locked by organisation policy stay enabled. |
| `thresholds` | object of numbers | see below | Overrides analyzer thresholds; values must be non-negative. |
| `hooks` | object | see below | Per-project hook settings. |
| `$schema` | string | — | Ignored (lets editors attach a schema). |

Unknown top-level keys and unknown keys inside `hooks` are ignored with a warning (shown by
`doctor`) so typos do not vanish silently. Unknown keys inside a module are an error.

### `modules[]`

| Key | Type | Required | Meaning |
|---|---|---|---|
| `name` | string | yes | Unique module name. |
| `paths` | non-empty list of globs | yes | Files belonging to the module. |
| `public` | list of globs, relative to the module root | no | The module's public API. Imports of anything else from another module are `MOD-INTERNAL-IMPORT`. A module without `public` is treated as fully public. |
| `allowed_deps` | list of module names | no | Modules it may depend on. When present, other edges are `MOD-UNDECLARED-DEP`; when absent, dependencies are not restricted. |
| `complexity` | `"crud"`, `"complicated"` or `"complex"` | no | Domain complexity. Drives rules such as `DOM-ANEMIC` (only for `complex`) and the recommended test shape (diamond for CRUD, pyramid for complex). |

`/pragmatic-arch:boundaries` infers modules, asks you to confirm them and writes this block.

### `thresholds`

Defaults; analyzers read `thresholds.get(key, default)`. Thresholds the plugin adds on top of
the book are labelled "plugin default" in reports.

| Key | Default | Used by |
|---|---|---|
| `branch_max_age_days` | 2 | `HIS-LONG-BRANCH`: branches living longer than this |
| `hotspot_top_n` | 10 | `HIS-HOTSPOT`: number of hotspots reported |
| `silo_share` | 0.8 | `HIS-SILO`: one author's share of a folder's commits |
| `silo_min_commits` | 20 | `HIS-SILO`: minimum commits before a silo is reported |
| `cochange_share` | 0.3 | `HIS-COCHANGE`: share of commits in which two modules change together |
| `stale_flag_days` | 90 | `REL-STALE-FLAG`: age of a feature flag key |
| `god_module_share` | 0.4 | `MOD-GOD-MODULE`: one module's share of the code (with ≥ 3 modules) |
| `sync_chain_depth` | 3 | `DEP-SYNC-CHAIN`: synchronous call-chain depth |
| `deployables_per_dev` | 1.0 | `DEP-OVERENGINEERING`: deployables per active contributor |
| `max_conditionals` | 8 | `DOM-COMPLEX-METHOD`: conditionals per method |
| `analyzer_budget_s` | 20.0 | `review`: analyzers slower than this are reported |

### `hooks`

A project can only make the hooks **stricter** than the user's profile, apart from an explicit
`"off"`. Organisation policy floors still apply.

| Key | Values | Default | Meaning |
|---|---|---|---|
| `enabled` | boolean | `true` | `false` turns this project's hooks off (security hooks keep running when an organisation policy exists). |
| `security_block` | `off`, `secrets`, `high` | `secrets` | What `pre-write` denies: nothing, secret material, or secrets plus HIGH-severity high-precision findings. |
| `boundary` | `off`, `warn`, `block` | `warn` | How `post-write` treats violations of declared module boundaries. |
| `reminders` | boolean | `true` | The Stop hook's ADR reminder. |
| `prompt_nudges` | boolean | `true` | The UserPromptSubmit pragmatism note. |

### Paths and globs

One glob implementation is used everywhere, with `.gitignore`-like semantics that are the same
on every OS:

- paths are POSIX-style and relative to the project root (`\` becomes `/`, leading `./` and
  trailing `/` are removed);
- matching is case-sensitive; `*` and `?` never cross `/`; `**` spans folders and `**/`
  matches zero or more folders;
- a pattern without `/` matches the file name anywhere; a pattern with `/` is anchored at the root;
- each glob is limited to 256 characters and 12 wildcards, because globs come from the
  repository and must not be able to slow the hooks down.

## Suppressing findings

Applied in this order (first match wins):

1. **`disabled_rules`** in the config (unless the rule is locked by policy).
2. **`ignore_paths`** in the config.
3. **Inline comments**, in any language, on the finding's line or the line above:

   ```python
   cursor.execute(sql)  # pa-ignore[SEC-SQLI-001]: input comes from an allow-list
   ```

   Several ids may be listed (`pa-ignore[A-1, B-2]`); `pa-ignore[*]` silences every rule on
   that line. Always give a reason after the colon.
4. **Baseline** `.pragmatic-arch/baseline.json`: accepted findings by fingerprint, written by
   `pa scan --baseline write` and used by default. It is a JSON list of
   `{"fingerprint", "rule_id", "path", "message"}` entries so it can be reviewed in pull
   requests; commit it to share it with the team. Fingerprints ignore line numbers (see
   [`compatibility.md`](compatibility.md)).

## Organisation policy

```json
{
  "min_security_block": "secrets",
  "locked_rules": ["SEC-SECRET-*", "SEC-SQLI-*"],
  "max_ignore_globs": 20
}
```

| Key | Type | Effect |
|---|---|---|
| `min_security_block` | `off`, `secrets`, `high` | Raises a project's `hooks.security_block` to at least this level. |
| `locked_rules` | list of rule ids or `fnmatch` patterns | These rules stay enabled even if `disabled_rules` names them (or a pattern covering them). |
| `max_ignore_globs` | non-negative integer | Only the first N `ignore_paths` entries are honoured. |

Location: the path in `$PRAGMATIC_ARCH_POLICY`, otherwise `policy.json` in the
[plugin home](#plugin-home). Unknown keys or invalid values are an error, reported by
`doctor`; every adjustment the policy makes is listed in the config warnings.

## Plugin home

The plugin keeps its own files (the review cache, hook session state, the last hook error
and the organisation policy) in one per-user directory, never inside a repository:

| Platform | Plugin home |
|---|---|
| any, when set | `$PRAGMATIC_ARCH_HOME` |
| Linux and other POSIX systems | `$XDG_DATA_HOME/pragmatic-arch` (only when absolute), else `~/.local/share/pragmatic-arch` |
| macOS | `~/Library/Application Support/pragmatic-arch` |
| Windows | `%LOCALAPPDATA%\pragmatic-arch`, else `~/AppData/Local/pragmatic-arch` |

Layout: `cache/<repo key>/last-review.json` (one directory per repository, keyed by a hash
of its real path), `state/<session>.jsonl` and `state/last-error.json`, `policy.json`.

`CLAUDE_PLUGIN_DATA` is deliberately **not** used: Claude Code gives it to hook processes
but not to the Bash tool that runs `pa` for commands and agents, so the two sides would read
and write different directories (a review cache the SessionStart hook never sees, or a
policy that applies to hooks but not to `pa review`). Every process resolves the same
directory from `PRAGMATIC_ARCH_HOME`, the home directory and the platform. Set
`PRAGMATIC_ARCH_HOME` to move it (shared machines, CI, tests); `pa doctor` reports the
directory it resolved and whether it is writable (`environment.plugin-data`). See
[ADR 0008](architecture-decision-log/0008-resolve-the-plugin-home-from-pragmatic-arch-home-or-the-os.md).

## Environment variables

| Variable | Effect |
|---|---|
| `PRAGMATIC_ARCH_PYTHON` | Interpreter the launcher uses (must be 3.10+). |
| `PRAGMATIC_ARCH_HOME` | Plugin home (cache, hook state, policy); default: the OS per-user data directory, see [Plugin home](#plugin-home). |
| `PRAGMATIC_ARCH_POLICY` | Path of the organisation policy file (overrides `<plugin home>/policy.json`). |
| `PRAGMATIC_ARCH_DEBUG=1` | Diagnostics and tracebacks on stderr (hooks stay fail-open). |
| `PRAGMATIC_ARCH_NOW` | Fixed "now" (ISO 8601) for reproducible tests and evals. |
| `CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED`, `CLAUDE_PLUGIN_OPTION_HOOK_PROFILE` | Set by Claude Code from the plugin options; read by hooks. |
| `CLAUDE_PLUGIN_DATA` | Ignored: hooks receive it but the Bash tool running `pa` does not, so it cannot locate shared files. |
