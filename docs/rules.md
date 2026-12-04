# Rules index

Every finding `pragmatic-arch` reports comes from a **rule**: a small, immutable record with a
stable id, a category, a default severity, the book step it serves, a one-sentence message and
a book-grounded remedy (see
[ADR 0006](architecture-decision-log/0006-rules-as-data-with-stable-ids.md)). This page explains
how to read rule ids and categories. The complete per-rule reference (message, remedy,
precision, `added` flag) is generated from the rule catalogues; until it is published here,
list it with `pa scan --format json` on a project, read the analyzer catalogues in
`plugins/pragmatic-arch/scripts/pragmatic_arch/`, or run `pa doctor`, which checks that every
catalogue loads. The evals report per-rule and per-category precision and recall.

## Anatomy of a finding

From `pa scan` / `pa review` (Markdown output; shortened):

```markdown
- **MEDIUM** `MOD-INTERNAL-IMPORT` · boundary-violation · Step 4 · `reports.py:52`
  Unit reports uses billing's private name _apply_loyalty_discount (billing.py).
  Evidence: `new_total = billing._apply_loyalty_discount(total, pet_count)`
  Remedy: Book Step 4: modules hide their internals. Call the other module only through its
  public facade … and guard the rule with an architecture test.
```

| Field | Meaning |
|---|---|
| Rule id | `PREFIX-NAME`, upper-case kebab. Stable across releases (a SemVer-major surface). |
| Category | One value from a closed list (below); used by evals, baselines and reports. |
| Severity | `high`, `medium`, `low` or `info`. Hooks only surface HIGH and MEDIUM. |
| Step | The book step (1–8; 0 = the extra chapters) the rule serves. |
| Confidence | `high`, `medium` or `low`: how reliable a match is. Hooks block only on high-precision rules. |
| Location | Repository-relative `path:line`, or a file or repository-level finding. |
| Evidence | A short snippet with secret values redacted. |
| `added` | `true` when the rule or its threshold is a plugin default rather than the book's guidance; reports label it "(plugin default)". |

## Rule id prefixes

| Prefix | Source | Step(s) | What it looks at |
|---|---|---|---|
| `MOD-` | `modules` analyzer | 2, 4, 7 | Module boundaries, public APIs, cycles, undeclared dependencies, self-HTTP calls, god modules, technical-layer roots |
| `DB-` | `database` analyzer | 4, 7 | Shared tables and connections, cross-module queries, schema per module |
| `MSG-` | `messaging` analyzer | 4, 7 | Dual writes without an outbox, missing DLQs, idempotency, outbox cleanup |
| `DEP-` | `deployment` analyzer | 1, 4 | Distributed monolith, sync call chains, lock-step CI, over-engineering, single replicas |
| `REL-` | `release` analyzer | 5 | No CI, breaking migrations, stale feature flags, red builds allowed |
| `TST-` | `tests_shape` analyzer | 6 | No tests, inverted pyramid, shape mismatch, fake infrastructure, flaky markers |
| `HIS-` | `history` analyzer (needs git) | 5, 7, extras | Hotspots, long-lived branches, release cadence, knowledge silos, change coupling |
| `SEC-` | `security` analyzer and hooks | 8 | The Step-8 issues plus exposed secrets; families `SEC-IDOR`, `SEC-DOS`, `SEC-PUB`, `SEC-PATH`, `SEC-CRYPT`, `SEC-LOG`, `SEC-SUPPLY`, `SEC-XSS`, `SEC-SQLI`, `SEC-INFRA`, `SEC-SECRET`, `SEC-PWD`, `SEC-OTHER` |
| `DOM-` | `domain_model` analyzer | 7 | Anemic models (only for `complex` modules), complex methods, multi-aggregate transactions, primitive sensitive fields |
| `HOL-` | `holism` analyzer | 1, 7 | Missing areas (CI, tests, IaC, observability, security tooling, docs), `HOL-NO-ADR` |
| `ADR-` | `pa adr lint` | 7 | Decision-log format, numbering, dates, sections, superseding |
| `DRV-` | `pa drivers lint` | 1 | Driver register: ids, types, vague or unmeasurable quality attributes |
| `ES-` | `pa board lint` (`*.board.md`) | 2 | Event Storming boards: events, commands, policies, pivotal events, coverage |
| `DS-` | `pa board lint` (`*.story.md`) | 2 | Domain stories: numbering, actors, work objects, coverage |
| `CTX-` | `pa context-map validate` | 2 | Context maps: subdomain classification, relationship patterns, schema |

Lint rules (`ADR-`, `DRV-`, `ES-`, `DS-`, `CTX-`) check artifacts you write; analyzer rules check
the code.

## Categories

The category vocabulary is closed; renaming or removing one is a breaking change.

| Step | Categories |
|---|---|
| 2 Domain discovery | `domain-discovery`: Event Storming boards (`ES-`, except the two aggregate rules, which are `anemic-domain-model`), domain stories (`DS-`) and the context-map rules that judge content, such as classification, strategic predictions or team ownership (`CTX-`); malformed or inconsistent context maps stay `config` |
| 2, 4, 7 Structure and deployment | `boundary-violation`, `cyclic-dependency`, `undeclared-dependency`, `shared-database`, `distributed-monolith`, `sync-call-chain`, `missing-outbox`, `missing-dlq`, `missing-idempotency`, `over-engineering`, `anemic-domain-model`, `god-module` |
| 5 Release | `no-ci`, `breaking-migration`, `long-lived-branch`, `release-cadence`, `stale-feature-flag`, `release-strategy` |
| 6 Testing | `missing-tests`, `inverted-test-pyramid`, `test-shape-mismatch`, `fake-infrastructure-in-tests`, `flaky-test-marker` |
| 7 Evolution, extras | `no-adr`, `adr-format`, `hotspot`, `knowledge-silo`, `tech-debt`, `change-coupling` |
| 8 Security | `idor`, `dos-exposure`, `unnecessary-public-endpoint`, `path-traversal`, `unencrypted-sensitive-data`, `sensitive-data-in-logs`, `supply-chain`, `xss`, `sql-injection`, `infra-misconfiguration`, `exposed-secret`, `password-storage`, `security-other` |
| Meta | `holism-gap`, `config` |

Retired names keep working through aliases: `deployment-strategy` → `release-strategy`.

## Severity and where findings appear

| Severity | `pa review` / `pa scan` | `post-write` hook | `pre-write` hook |
|---|---|---|---|
| high | listed first; fails `--fail-on high` | shown | denied when it is secret material (or any high-precision HIGH finding with `security_block: high`) |
| medium | listed | shown | — |
| low | listed | — | — |
| info | listed; excluded from eval scoring | — | — |

## Turning rules off

- One occurrence: `pa-ignore[RULE-ID]: reason` on the line or the line above.
- One rule everywhere: `"disabled_rules": ["RULE-ID"]` (patterns such as `"SEC-LOG-*"` work).
- Accept today's findings: `pa scan --baseline write`, commit `.pragmatic-arch/baseline.json`.
- An organisation policy can lock rules so they cannot be disabled.

Details: [`configuration.md`](configuration.md#suppressing-findings).
