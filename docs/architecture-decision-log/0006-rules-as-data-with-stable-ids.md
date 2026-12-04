# 6. Rules as data with stable ids and SemVer surfaces

Date: 2026-12-04

## Problem

Ten analyzers and two hooks produce findings. Users suppress them inline
(`pa-ignore[RULE-ID]`), disable them in `.pragmatic-arch.json`, accept them in a shared
baseline keyed by fingerprint, and organisations lock some of them through policy. Evals match
findings to ground truth by category. If analyzers built findings ad hoc, the same problem could
get different ids or categories, secrets could leak into evidence, plugin-added thresholds
would be indistinguishable from the book's guidance, and any rename would silently break
every user's suppressions and baselines.

## Decision

- Every detectable problem is a frozen `Rule` record: UPPER-KEBAB id with an analyzer prefix
  (`MOD-`, `DB-`, `MSG-`, `DEP-`, `REL-`, `TST-`, `HIS-`, `SEC-`, `DOM-`, `HOL-`, `ADR-`), a
  category from a closed vocabulary, default severity, book step, message, remedy, confidence,
  optional paraphrased scenario and misconception, and `added=True` when the rule or its
  threshold is a plugin addition rather than the book's.
- Findings are built only through `Rule.at`, which redacts evidence.
- A finding's fingerprint is `sha1(rule_id|path|key|normalised evidence)` computed with
  `usedforsecurity=False`; line numbers are excluded so unrelated edits do not change it.
- Rule ids, categories, the fingerprint algorithm, configuration keys and the JSON
  `schema_version` are SemVer-major surfaces. Retired names stay accepted through alias tables
  (for example the category `deployment-strategy` now maps to `release-strategy`) for at least
  one minor release, as described in `docs/compatibility.md`.

## Consequences

### Pros

- One construction path: consistent metadata, redaction and "plugin default" labelling.
- Suppressions, baselines and policy locks keep working across releases.
- Rule catalogues are reviewable data and can generate the rule reference.
- Evals can score per category and per rule family.

### Cons

- Renaming a rule or category requires an alias, a changelog entry and possibly a major release.
- SHA-1 is used only as an identity hash; security scanners may still flag it and need the
  `usedforsecurity=False` explanation.
- The closed category list must be extended deliberately when new kinds of finding appear.

## Considered alternatives

- Free-form findings built inside each analyzer - fast to write, but inconsistent and unsafe.
- Fingerprints that include line numbers - every edit above a finding would break baselines.
- Numeric rule codes (`PA1001`) - stable but unreadable in `pa-ignore` comments and reports.
