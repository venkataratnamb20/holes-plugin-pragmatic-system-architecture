---
description: "Create, supersede, lint or index Architecture Decision Records in your decision log."
argument-hint: '[new "title"|supersede N "title"|lint|index]'
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Write, Edit, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:adr — decision log

Action: $ARGUMENTS (empty → ask: new, supersede, lint or index).

Load skill `pragmatic-arch:architecture-decision-log` (the book's record format, when a decision
deserves a record, immutability, superseding).

## Actions
| Action | Run | Then |
|---|---|---|
| `new "title"` | `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "title"` | fill the created file |
| `supersede N "title"` | `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr new "title" --supersedes N` | fill it; leave record N's text as it is |
| `lint` | `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint` | fix errors in uncommitted drafts; explain warnings |
| `index` | `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr index` | show the index |

No decision log yet? Ask, then run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr init` first.

## Filling a record (new / supersede)
- Source the content from this conversation and the `pragmatic-arch` blocks under `docs/architecture/`:
  `drivers` ids for the drivers it serves, numbers from `environment`, verdicts from
  `deployment` and `release`, the latest `stage`. Ask only for what is missing.
- Sections: problem, decision, consequences with pros AND cons, considered alternatives (with
  why each lost), driver ids. Mark anything you inferred so the user can confirm or correct it.
- A committed record is immutable: never edit its decision; changes go into a superseding record.
- Remind the user to commit the record together with the change it describes.

## Done when
- The file exists with every section filled or explicitly marked open.
- `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" adr lint` reports no errors for it.

Next: /pragmatic-arch:start
