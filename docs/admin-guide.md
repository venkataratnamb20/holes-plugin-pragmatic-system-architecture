# Administrator guide

How to roll `pragmatic-arch` out to a team or an organisation, pin its version, preset its
options, enforce security floors, and turn its hooks off. Claude Code's own controls are
described in its docs ("Manage Claude Code plugins for your organization" and the settings
reference); this page shows how they apply to this plugin. Examples use placeholders:
`your-org/pragmatic-arch` is the GitHub repository hosting this marketplace.

## What gets installed

| Item | Value |
|---|---|
| Marketplace name | `pragmatic-arch-marketplace` |
| Plugin id | `pragmatic-arch@pragmatic-arch-marketplace` |
| Code location | `~/.claude/plugins/cache/pragmatic-arch-marketplace/pragmatic-arch/<version>/` (only the `plugins/pragmatic-arch/` folder is copied) |
| Data location | the plugin home: `$PRAGMATIC_ARCH_HOME` when set to an absolute path (a relative value is ignored), else `~/.local/share/pragmatic-arch` (Linux; `$XDG_DATA_HOME/pragmatic-arch` when set), `~/Library/Application Support/pragmatic-arch` (macOS) or `%LOCALAPPDATA%\pragmatic-arch` (Windows), holding `cache/`, `state/` and an optional `policy.json`. Not Claude Code's plugin data directory (the Bash tool running `pa` cannot see it), so uninstalling leaves it in place: delete the folder to remove it. `pa doctor` prints the resolved path. |
| Runtime needs | Python 3.10+ on `PATH` (or `PRAGMATIC_ARCH_PYTHON`), a POSIX `sh` (Git Bash on Windows), optional `git`; no network |
| Context cost | about 2,300 tokens always on (skill and agent descriptions); hooks cost nothing until they speak. Check with `claude plugin details pragmatic-arch`. |
| Plugin options | `hooks_enabled` (boolean, default `true`), `hook_profile` (`minimal`/`standard`/`strict`, default `standard`) |

## Roll out to one repository

Commit `.claude/settings.json` in the repository:

```json
{
  "extraKnownMarketplaces": {
    "pragmatic-arch-marketplace": {
      "source": { "source": "github", "repo": "your-org/pragmatic-arch", "ref": "pragmatic-arch--v0.1.0" }
    }
  },
  "enabledPlugins": {
    "pragmatic-arch@pragmatic-arch-marketplace": true
  }
}
```

Claude Code registers the marketplace after each contributor trusts the folder. Enabling does
not install, so ask contributors to run once:

```bash
claude plugin install pragmatic-arch@pragmatic-arch-marketplace --scope project
```

Add `.pragmatic-arch.json` (see [`configuration.md`](configuration.md)) to opt the repository
in to the architecture hooks and to declare its modules.

## Roll out to the organisation

Put the same keys in **managed settings** (server-managed settings from the claude.ai admin
console, an MDM profile, or `managed-settings.json`). Managed `enabledPlugins` installs and
force-enables the plugin on every machine at the next session start, and users cannot disable
it. Restrict where plugins may come from at the same time:

```json
{
  "strictKnownMarketplaces": [
    { "source": "github", "repo": "your-org/pragmatic-arch", "ref": "pragmatic-arch--v0.1.0" }
  ],
  "extraKnownMarketplaces": {
    "pragmatic-arch-marketplace": {
      "source": { "source": "github", "repo": "your-org/pragmatic-arch", "ref": "pragmatic-arch--v0.1.0" },
      "autoUpdate": false
    }
  },
  "enabledPlugins": {
    "pragmatic-arch@pragmatic-arch-marketplace": true
  }
}
```

Allowlist entries match `repo`, `ref` and `path` exactly, so keep the allowlist and the
marketplace entry in step when you move the pin. Add your other approved marketplaces to the
same allowlist; an empty list blocks every source. To block the plugin instead, set it to
`false` in managed `enabledPlugins`.

For a private repository each user needs read access with non-interactive git credentials.
For containers, CI runners and machines without git access, build a plugin seed
(`CLAUDE_CODE_PLUGIN_CACHE_DIR=/opt/claude-seed claude plugin marketplace add …` and
`… plugin install …` at image build time) and point `CLAUDE_CODE_PLUGIN_SEED_DIR` at it.
In `-p` runs set `CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1` so the plugin is installed before the
first turn.

## Pin and upgrade versions

- **Pin the marketplace to a tag.** Releases are tagged `pragmatic-arch--vX.Y.Z` (created by
  `claude plugin tag`). Use the tag as `ref` in the marketplace source, or
  `claude plugin marketplace add your-org/pragmatic-arch#pragmatic-arch--v0.1.0` by hand. To
  pin to a commit you reviewed (immune to a moved tag), set `ref` to the full 40-character
  commit SHA instead (Claude Code 2.1.324 or later on every machine).
- **The plugin version is pinned too.** `plugin.json` carries an explicit `version`; Claude Code
  only updates installed copies when that version changes.
- **Auto-update** is off by default for third-party marketplaces. With `"autoUpdate": false` on
  the managed entry users cannot turn it on; with a pinned `ref` there is nothing newer to fetch.
- **Upgrade:** read `CHANGELOG.md` (the **Breaking** section lists rule id, category,
  fingerprint, config or JSON schema changes, see [`compatibility.md`](compatibility.md)),
  move the `ref` in the allowlist and the marketplace entry together, and let machines pick it
  up at their next session (`/plugin marketplace update` forces it).

## Preset plugin options

Plugin options live under `pluginConfigs`, keyed by plugin id. Claude Code reads them from user
settings, `--settings` and managed settings (project settings are not read). To give everyone
the strict profile:

```json
{
  "pluginConfigs": {
    "pragmatic-arch@pragmatic-arch-marketplace": {
      "options": { "hooks_enabled": true, "hook_profile": "strict" }
    }
  }
}
```

Non-interactive installs take options on the command line:
`claude plugin install pragmatic-arch@pragmatic-arch-marketplace --config hook_profile=minimal`.
Hooks receive the values as `CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED` and
`CLAUDE_PLUGIN_OPTION_HOOK_PROFILE`.

## Enforce security floors (organisation policy)

A repository controls its own `.pragmatic-arch.json`, so on its own it could set
`"security_block": "off"`, disable rules or ignore every path. An **organisation policy** sets
floors that no repository can lower:

```json
{
  "min_security_block": "secrets",
  "locked_rules": ["SEC-SECRET-*"],
  "max_ignore_globs": 20
}
```

What a policy guarantees:

- `locked_rules` cannot be suppressed by anything in a repository: `disabled_rules`, inline
  `pa-ignore[...]` or `pa-ignore[*]`, `ignore_paths` and the baseline are all ignored for them,
  in `pa review`/`pa scan` and in the hooks.
- While any policy is active, the `pre-write` guard denies secret material even when the
  repository suppresses it (inline markers, `ignore_paths`, `disabled_rules`), and its deny
  reason no longer suggests `pa-ignore`.
- Catch-all `ignore_paths` entries (`**`, `*`, `*/**`, `[!.]*` ...) are a policy violation: they
  are dropped and `doctor` shows the warning. `max_ignore_globs` caps the rest; note that
  ignored paths still drop files from the `pa review` listing.
- The secret and command guards keep running in repositories that set
  `"hooks": {"enabled": false}`, and a hostile config file (FIFO, device, symlink out of the
  repository, over 256 KB, invalid JSON) cannot switch them off: the hooks fall back to the
  policy-raised defaults.

The policy file itself must be a regular file of at most 256 KB. Deploy the file outside every repository and point the plugin
at it through the managed `env` block, so hooks and CLI runs read the same file:

```json
{
  "env": {
    "PRAGMATIC_ARCH_POLICY": "/etc/pragmatic-arch/policy.json"
  }
}
```

(On Windows use a path such as `C:/ProgramData/pragmatic-arch/policy.json`.) Without the
variable the plugin looks for `policy.json` in its plugin home: `$PRAGMATIC_ARCH_HOME` when
set, else the OS per-user data directory (`~/.local/share/pragmatic-arch`,
`~/Library/Application Support/pragmatic-arch` or `%LOCALAPPDATA%\pragmatic-arch`; see
[`configuration.md#plugin-home`](configuration.md#plugin-home)). `CLAUDE_PLUGIN_DATA` is not
used: the Bash tool that runs `pa` for commands does not receive it, so a policy placed there
would bind the hooks but not the commands. `doctor` validates the file
and lists every adjustment it made to a project's config. Schema:
[`configuration.md#organisation-policy`](configuration.md#organisation-policy).

## Turn hooks off

| Scope | How |
|---|---|
| One user, keep commands and skills | `/plugin` → pragmatic-arch → configure → `hooks_enabled = false` |
| Everyone, keep commands and skills | managed `pluginConfigs` with `"hooks_enabled": false` |
| Fewer hooks for everyone | managed `pluginConfigs` with `"hook_profile": "minimal"` (secret deny and bash guard only) |
| One repository | `.pragmatic-arch.json`: `{"hooks": {"enabled": false}}` (security hooks continue while an organisation policy exists) |
| The whole plugin | managed `enabledPlugins`: `{"pragmatic-arch@pragmatic-arch-marketplace": false}` |
| Every hook of every plugin | Claude Code setting `"disableAllHooks": true` |
| Only organisation-deployed hooks | managed `"allowManagedHooksOnly": true`; hooks of plugins users enable themselves are not trusted. Check the settings reference for how it treats plugins you force-enable. |

Hooks never block on internal failures (`onFailure: continue`, fail-open runtime); see
[`hooks.md`](hooks.md).

## Provision Python

Every hook and command calls `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa"`, which needs Python 3.10+.
Without it, hooks exit silently and commands print an install hint. Ship Python with your
developer image, or point the launcher at a managed interpreter through the managed `env` block
(`"PRAGMATIC_ARCH_PYTHON": "/opt/python3.12/bin/python3"`). `/pragmatic-arch:doctor` shows the
interpreter it found.

## Gate CI on reviews

`pa review` and `pa scan` exit 0 when nothing reaches `--fail-on`, 1 when a finding does, 2 on
a usage or configuration error, and **3** when `--fail-on` is not `none` and an analyzer
crashed or failed to load (the review is incomplete, so a green gate would be misleading).
Every run prints `pa: N analyzers incomplete: ...` to stderr when an analyzer crashed, was
skipped with an error, ran past its budget, failed to load, or the snapshot was truncated.
With `--out DIR` the full report goes to `DIR/architecture-review.{md,json}` and stdout
carries only a summary (counts by severity, stage, top 10 findings, report paths); the top
findings always include every HIGH security finding.

## Audit

- `claude plugin list --json` shows the installed version, scope and whether it is enabled.
- `/pragmatic-arch:doctor` (or `sh …/scripts/pa doctor --format json`) reports manifest and
  version consistency, Python, hook dry runs, profile, opt-in and policy adjustments.
- Claude Code's OpenTelemetry events `claude_code.plugin_installed` and
  `claude_code.plugin_loaded` record installs and loads across the fleet.
- The plugin itself sends no telemetry and makes no network calls (see
  [`../SECURITY.md`](../SECURITY.md)).
