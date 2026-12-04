# The `modules` block of `.pragmatic-arch.json` and `pa scan modules database`

`.pragmatic-arch.json` at the repository root is optional; declaring `modules` turns the
module rules from inference into enforcement (hooks warn on boundary breaks only for
declared modules).

## Fields (all modules are objects in the `modules` list)

| Key | Type | Required | Meaning |
|---|---|---|---|
| `name` | string | yes | module name, unique; use the context name in kebab case (`patient-treatment`) |
| `paths` | list of globs | yes, ≥ 1 | files that belong to the module, repo-relative (`src/modules/patient_treatment/**`) |
| `public` | list of globs | no | the module's public API, **relative to the module root**; empty or absent = the whole module counts as public (nothing to enforce) |
| `allowed_deps` | list of module names | no | modules this one may import; **absent = not enforced**, `[]` = no dependencies allowed |
| `complexity` | `crud` \| `complicated` \| `complex` | no | drives per-module rules: `DOM-ANEMIC` only for `complex`, test-shape expectations, stage per module |

Any other key inside a module is a configuration error (`pa` exits 2 and names the key).
Duplicate module names are rejected.

Glob rules: POSIX paths, case-sensitive; `*` never crosses `/`; `**` spans directories;
a trailing `/` means "everything below". Public globs are anchored at the module root, so
`api.py` means `<module root>/api.py`, and `contracts/**` everything under
`<module root>/contracts/`. Globs are capped at 256 characters and 12 wildcards.

The module root is the literal directory in `paths` before any wildcard
(`src/modules/patient_treatment/**` → `src/modules/patient_treatment`).

## Deriving the block from the context map

| Source | Field |
|---|---|
| `contexts[].name` in `docs/architecture/domain/context-map.json` | `name` |
| the folder you created for the context | `paths` |
| facade file and contracts folder | `public` |
| relations where this context is downstream of another context | `allowed_deps` |
| events this module consumes from another module | add the publisher to `allowed_deps` (it imports the publisher's contracts) |
| `contexts[].complexity` | `complexity` |

## Full example (Python, book case)

```json
{
  "modules": [
    {"name": "appointment-scheduling", "paths": ["src/app/modules/appointment_scheduling/**"],
     "public": ["__init__.py", "api.py", "contracts/**"], "allowed_deps": [],
     "complexity": "complicated"},
    {"name": "medical-records", "paths": ["src/app/modules/medical_records/**"],
     "public": ["__init__.py", "api.py", "contracts/**"], "allowed_deps": [],
     "complexity": "crud"},
    {"name": "patient-treatment", "paths": ["src/app/modules/patient_treatment/**"],
     "public": ["__init__.py", "api.py", "contracts/**"],
     "allowed_deps": ["medical-records"], "complexity": "complex"},
    {"name": "drug-prescription", "paths": ["src/app/modules/drug_prescription/**"],
     "public": ["__init__.py", "api.py", "contracts/**"], "allowed_deps": [],
     "complexity": "complicated"},
    {"name": "invoicing", "paths": ["src/app/modules/invoicing/**"],
     "public": ["__init__.py", "api.py", "contracts/**"],
     "allowed_deps": ["patient-treatment", "drug-prescription"], "complexity": "crud"}
  ],
  "hooks": {"boundary": "warn"}
}
```

`hooks.boundary`: `off`, `warn` (default) or `block` (the post-edit hook blocks an edit
that breaks a declared boundary; the strict hook profile sets it).

Why these edges: Patient Treatment conforms to Medical Records Management (context map);
Invoicing calls Drug Prescription's facade and consumes *Treatment completed* from Patient
Treatment's contracts. Other stacks: see the path table at the end of `folder-layouts.md`.

## Running the scan

```bash
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules database --path .
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules --path . --format json
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules database --path . --fail-on high
```

Without declared modules the analyzer infers them from common layouts (`modules/*`,
`src/modules/*`, `src/Modules/*`, `packages/*`, `libs/*`, `services/*`, `apps/*`, Java
`<root-package>/<module>/`, .NET `*.Modules.<X>` projects). Inferred modules are for review
only; declare them to enforce. Exit codes: 0 ok, 1 findings at or above `--fail-on`, 2
usage or configuration error.

## Findings and what to do

| Rule | Meaning | Typical fix |
|---|---|---|
| `MOD-INTERNAL-IMPORT` | a module imports another module's non-public file | call the facade, consume a contracts event, or widen `public` deliberately |
| `MOD-UNDECLARED-DEP` | an import edge not listed in `allowed_deps` | remove the dependency, or add it if the context map has that relation |
| `MOD-CYCLE` | modules depend on each other in a cycle | invert one edge with an event or gateway, or merge the two modules |
| `MOD-SELF-HTTP` | a module calls the app's own HTTP endpoints | in-process facade call or event |
| `MOD-GOD-MODULE` | one module holds a dominant share of the code (plugin default 40 %, `god_module_share`) | check whether it absorbed another context; split it |
| `MOD-TECHNICAL-LAYER-ROOT` | top-level technical layers instead of business modules | reorganise by capability, process slices inside |
| `MOD-DOMAIN-IN-BUILDING-BLOCKS` | domain nouns or rules in the shared plumbing | move to the owning module |
| `DB-SHARED-TABLE` | the same table mapped or created by more than one module | one owner; others use its API or events |
| `DB-CROSS-MODULE-QUERY` | raw SQL in one module naming another module's tables or schema | query through the owner's facade |
| `DB-SHARED-CONNECTION` | the same connection string or database shared by several deployables | separate per unit after extraction |
| `DB-NO-SCHEMA-PER-MODULE` | modules without their own schema | declare a schema per module |

The god-module share and other thresholds are plugin defaults (labelled as such in
reports); tune them under `thresholds` in the same file.

## Suppressions and baselines

- Inline, on the line or the line above: `pa-ignore[MOD-INTERNAL-IMPORT]: reason`. Pair a
  deliberate exception with an ADR.
- Existing debt: `--baseline write` once, then `--baseline use` in CI so only new
  findings fail; burn the baseline down over time.
- `disabled_rules` turns a rule off project-wide; an organisation policy may lock rules so
  they cannot be disabled.
