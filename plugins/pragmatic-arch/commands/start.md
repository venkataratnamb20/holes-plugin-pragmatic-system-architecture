---
description: "See your 8-step architecture journey (✓/✗ per step), opt this project in and start the decision log."
argument-hint: "[optional: what you are building]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:start — journey entry

Context from the user (may be empty): $ARGUMENTS

Load skill `pragmatic-arch:architecture-journey` for the method, the step map and the artifact
contract. This command only orchestrates; it runs in the main thread (no agents).

## 1. Status page
1. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" journey --path .`
   Exit 127 ("Python 3.10+ not found") → say so, point to `/pragmatic-arch:doctor`, stop.
2. Show one line per step, `✓` done or `✗` missing, with the artifact found or missing, and the
   command that fills it: 1 drivers · 2 domain · 3 environment · 4 deployment · 5 release ·
   6 testing · 7 evolve (+ decision log) · 8 security. Mark the next step the journey reports.
3. Classify the repo: **brownfield** when application code or build manifests exist (Glob for
   `src/**`, `package.json`, `pyproject.toml`, `pom.xml`, `*.csproj`, `go.mod`, …), else
   **greenfield**.
4. Offer exactly three choices:
   - **continue** — run the command of the next ✗ step (greenfield default: Step 1);
   - **review** — `/pragmatic-arch:review` (brownfield default: evidence before interviews);
   - **explain** — a few sentences per step from the skill; touches no files.

## 2. Opt-in (ask once; list every file first; act only on a clear yes)
- `.pragmatic-arch.json` at the repo root — the opt-in for the architecture hooks (secret and
  bash guards run everywhere; everything else only in opted-in projects). Content: the minimal
  `{"docs_dir": "docs/architecture"}`, plus `adr_dir` only when an existing ADR folder was found
  (`docs/adr/`, `docs/decisions/`, `doc/adr/`, `adr/`). Never overwrite an existing file.
- `.gitignore`: add `.pragmatic-arch/cache/` only if that folder exists (old versions wrote the
  review cache there; it now lives in the plugin home outside the repo). Never ignore
  `.pragmatic-arch/baseline.json` — the team shares the baseline.
- Start the decision log now — the book keeps it from day one, not from Step 7:
  `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr init` (writes `0001-record-architecture-decisions`).
  Skip it when the journey already shows a decision log.
If the user declines, every command still works on demand; only the hooks stay quiet.

## Done when
- The ✓/✗ page was shown and the user chose continue, review or explain.
- The opt-in files exist exactly as approved (or the user declined); `adr init` ran at most once.
- A second `pa journey` run reflects the new state.

End the reply with one `Next:` line — the next ✗ step for greenfield, `review` for brownfield.

Next: /pragmatic-arch:drivers
