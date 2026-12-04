# Scenario `review-legacy-bbom-py` — transcript

## Prompt

```
/pragmatic-arch:review
```

Workspace: `/tmp/pa-runs/review-legacy-bbom-py` (VetDesk, a Flask/psycopg2 clinic back-office, 27 commits,
3 authors, 2026-01-12 → 2026-07-03). Plugin root: `/home/claude/repo/plugins/pragmatic-arch`.

## Skill/command routing

- The prompt is an explicit slash command, so no description-based routing was needed:
  `/pragmatic-arch:review` → `commands/review.md`, `$ARGUMENTS` = empty → **default mode**
  ("only the reviewers with work to do").
- The command says to load skill `pragmatic-arch:architecture-journey` (artifact map). Loaded it.
  Its hard rule 1 ("Run `pa journey` first") conflicts with the command's "run `pa review` exactly
  once"; the review JSON already carries `journey`, so `pa journey` was **not** run separately
  (see defects).
- For reference, model-visible skills (all except `kata`, which has `disable-model-invocation: true`)
  were listed; none would have needed to auto-trigger on top of the command.
- Reviewer choice (review.md:22-30, default = rows with at least one HIGH or MEDIUM finding):

  | Row | Findings in the row | Launched? |
  |---|---|---|
  | boundary-reviewer (Steps 2, 4; Step 7 from modules/database/messaging) | Step 4 `MOD-INTERNAL-IMPORT` MEDIUM; Step 7 `MOD-CYCLE` ×2 MEDIUM (modules) | yes |
  | release-reviewer (Step 5) | `REL-BREAKING-MIGRATION` HIGH, `HIS-LONG-BRANCH` HIGH, `REL-NO-CI` MEDIUM | yes |
  | test-reviewer (Step 6) | `TST-INVERTED` MEDIUM | yes |
  | security-auditor (Step 8) | 17 HIGH, 11 MEDIUM | yes |
  | evolution-reviewer (Steps 1, 0, other Step 7) | Step 1: 1 LOW + 3 INFO (`HOL-GAP`); Step 0: none; other Step 7: `HIS-HOTSPOT` LOW, `HOL-NO-ADR` LOW | **no** |

  The four agents would be launched in one message; here they are simulated inline one after another,
  each restricted to Read/Grep/Glob and Bash for `pa` + read-only git, no Write/Edit.

## Steps

1. **Read** `plugins/pragmatic-arch/commands/review.md` (50 lines).
2. **Bash** (routing): printed the frontmatter of all `skills/*/SKILL.md` (17 skills; only `kata` has
   `disable-model-invocation: true`).
3. **Read** `skills/architecture-journey/SKILL.md` (as review.md:12 instructs).
4. **Orientation** (main thread): `ls`, `git log --oneline`, `cat README.md Dockerfile requirements.txt config.py`,
   `ls migrations templates tests`. (Deviation: `git`/`cat` are outside the command's `allowed-tools`
   (Read, Grep, Glob, `pa`); a real session would use Read/Glob or get a permission prompt.)
5. **pa review** (exactly once):
   ```
   cd /tmp/pa-runs/review-legacy-bbom-py && export PRAGMATIC_ARCH_HOME=$(mktemp -d) && \
   sh "/home/claude/repo/plugins/pragmatic-arch/scripts/pa" review --path . --out docs/architecture/review
   ```
   Exit code **0**. Excerpt:
   ```
   pa: wrote docs/architecture/review/architecture-review.md and docs/architecture/review/architecture-review.json
   | 8 | Don't forget about security | 17 | 11 | 4 | 2 | 34 |
   | **All** |  | 19 | 16 | 7 | 6 | 48 |
   Stage 2 — Maintainability (confidence: medium)
   Next step: Step 1 — Understand architecture
   ```
   (The command also printed the entire ~260-line Markdown report to stdout — see defects.)
6. **JSON inspection**: pretty-printed `stage`, `summary`, per-analyzer `metrics` and every finding's
   `rule_id/severity/confidence/added/location` (done with `python3 -c` for brevity; a real session
   would Read the JSON). Key facts: modules undeclared (`module_count` 0), `database` 0 findings with
   all 10 tables "(unowned)", `tests_shape.shape` = `insufficient-data` (2 cases) yet `TST-INVERTED`
   emitted, `history.active_authors_90d` = 0, stage `under_evolution` high (0.7),
   `over_engineering.evidence` = "infrastructure (postgres) at low load or with a small team".
7. **Reviewer selection** (table above): boundary, release, test, security.
8. **Read agent files**: `agents/boundary-reviewer.md`, `release-reviewer.md`, `test-reviewer.md`,
   `security-auditor.md`, `evolution-reviewer.md` (the last only to decide it is not launched).
   **Read preloaded skills**: `deployment-strategy`, `release-strategy`, `testing-strategy`,
   `security-by-design` SKILL.md.
9. **Agent evidence gathering** (read-only):
   - Read `app.py` (383 lines), `billing.py`, `reports.py`; `cat -n` of `tests/test_app.py`, `utils.py`,
     `models.py`, all `migrations/*.sql`, all `templates/*`.
   - Read-only git: `git log --graph --all`, `git shortlog -sne --all`, `git branch -a`, `git tag`,
     `git log --stat -- .env`, `git log -p -- .env` (values redacted with sed),
     `git show --stat` for 137712d / 8f5d0ae / a754cf8, `git show 08afc70 -- requirements.txt`,
     `git show 944f3fd -- app.py` (deviation: agents list `log/shortlog/ls-files`, not `show`), `git ls-files`.
   - Grep: PDF dependencies usage (none), `apply_loyalty_credits` callers (none), `patient_search` (only
     REFRESH), `phone` references, `visit_notes` writers (none in repo), `INSERT INTO appointments`,
     `UNIQUE` constraints, `.dockerignore`/CI dirs (absent).
10. **References read** (as the skills' "Read when…" sections direct): `architecture-journey/references/principles.md`
    (before recommending splits), `security-by-design/references/data-protection.md`,
    `infrastructure-and-secrets.md`, `access-control.md`; grep of misconceptions in `injection.md` and
    `supply-chain.md`. Read `commands/adr.md` to give correct ADR-recording instructions.
11. **Evaluator-only** (not part of the simulated session): read plugin sources to pin defects to lines
    (`scripts/pragmatic_arch/analyzers/tests_shape/analyzer.py`, `stage.py`, `analyzers/history.py`,
    `review.py`, `core/render.py`, `core/model.py`, `core/textutil.py`, `analyzers/modules.py`).
12. **Files written in the workspace**: only `docs/architecture/review/architecture-review.md` and
    `.json` (by `pa review`). Nothing else (command: "Read-only apart from the report directory").
    Copies are under `files/`.

### [agent: boundary-reviewer — simulated inline]

Prompt: JSON `/tmp/pa-runs/review-legacy-bbom-py/docs/architecture/review/architecture-review.json`, root
`/tmp/pa-runs/review-legacy-bbom-py`, Steps 2, 4, 7 (modules/database/messaging); "verify these findings
against the code, add what the analyzers cannot see, ≤ 400 words, your output schema".

## Summary
Modules are inferred (`module_count` 0), so confidence is medium. The app/billing/reports tangle is real and, by static trace, fails at import time; reports writes billing's `invoices` table. One deployable, 3 authors: single unit; extraction candidates: none (1 of 6 factors: MS5 card data, better answered by tokenisation).

## Findings
| # | Severity | Step | Evidence (file:line or number) | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high (confidence medium) | 7 | scan MOD-CYCLE confirmed: app.py:13 → billing.py:8 `from app import get_db`; app.py:15 → reports.py:9; manual: `get_db` defined at app.py:28 | Two findings, one tangle {app, billing, reports}. billing.py:8 runs while app.py is at line 13, so `import app` should raise ImportError (not executed; confirm via tests). Heuristic: plugin default. | Move plumbing (`get_db`, `login_required`) into a building-block module; billing and reports never import `app`. |
| 2 | medium | 4 | scan MOD-INTERNAL-IMPORT confirmed reports.py:52; manual reports.py:53 UPDATEs `invoices`, written by billing.py:28, :73 | Private-function use plus a second writer of billing's table (database analyzer: all tables "(unowned)", so unflagged). The monthly job re-discounts the same open invoice each run. | One owner per table: billing exposes `apply_loyalty_discount(...)`; import-linter in CI. |
| 3 | medium | 7 | manual app.py:322-327, :341-347 | Booking commits then sends SMTP synchronously: mail failure → 500 → retry → duplicate booking. Reminders commit once after all SMS: a crash resends SMS. | Judge each flow by the cost of loss or duplication: commit per reminder; mail after commit, failure tolerated. No broker. |
| 4 | low | 7 | scan HIS-HOTSPOT app.py 18 commits (plugin default); manual app.py:60-379 | Six capabilities in one file. | Split by business capability (blueprints) once tested. |
| 5 | info | 4 | 1 deployable (Dockerfile), infra `postgres`; `git shortlog`: 3 authors | MS5 yes (billing.py:68); MS1-4 unknown; MS6 no. Counter-forces: one team, unknown numbers, own infra. | Single unit; revisit on a second team (MS6) or a measured hot module (MS4). |

## Recommended next step (smallest one)
Create `db.py` (`get_db`, `close_db`) and `auth.py` (`login_required`), use them in billing.py:8, and make reports.py a Blueprint registered by app.py. One commit, no behaviour change.

## ADR candidates (title + one-line decision)
- "Deploy VetDesk as a single unit (modular monolith)" — revisit on a second team or a measured hot module.
- "Module boundaries as Flask blueprints; billing owns the invoice tables" — enforced by import-linter.

### [agent: release-reviewer — simulated inline]

## Summary
Today: no CI, no tags, hand-applied migrations, one container running `python app.py` (Dockerfile:8; gunicorn unused); SLA, time zones and skills unknown, so no downtime budget and no `pa decide release`. Recommended: **basic** deployment in the off-hours window with **continuous delivery**; book eliminations: one instance → no rolling; no evidenced infra skills → no canary or continuous deployment. Next: blue-green when an SLA ≥ 99.9% is agreed (plugin rule) and files leave local disk.

## Findings
| # | Severity | Step | Evidence (file:line or number) | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 5 | scan HIS-LONG-BRANCH confirmed: 82c6544 (2026-03-11) → merge 829805e (2026-05-11), 61 days | Booking, cancel fee and DST fix merged at once after two months apart from main. | Merge within 1–2 days; unfinished work behind a flag. |
| 2 | medium | 5 | scan REL-NO-CI confirmed (`git ls-files`: no workflow) | Nothing builds or tests automatically. | Pipeline on every push: migrate a throwaway Postgres, pytest; keep it green. |
| 3 | medium (scan: high) | 5 | scan REL-BREAKING-MIGRATION 004_rename_owner_phone.sql:2; 944f3fd changed app.py:336, :361 together | Old version breaks between migration and deploy; rollback to a pre-944f3fd build breaks reminders and export. Downgraded: applied 2026-05-26; the gap is the policy. | Parallel change (move = 4 versions); back up before the drop. |
| 4 | medium | 5 | manual README.md ("by hand, in order"); two `003_` files | No record of which migration ran where; order ambiguous. | A migration runner with a version table, run by the pipeline. |
| 5 | medium | 5 | manual config.py:20, reports.py:11 (local disk); Dockerfile:8 | Local files pin the app to one instance; dev server in the container. | Stay basic; shared storage before blue-green; gunicorn. |
| 6 | info | 5 | scan HIS-CADENCE (plugin default) | Deploy frequency unknown. | Ask; record deploys. |

## Recommended next step (smallest one)
One CI workflow: Postgres service container, apply `migrations/` in order, run `pytest`, on every push to `main`.

## ADR candidates (title + one-line decision)
- "Release with basic deployment and continuous delivery" — blue-green after files move to shared storage and an SLA needs it.
- "Schema changes via a migration runner and parallel change" — no one-step renames or drops.

### [agent: test-reviewer — simulated inline]

## Summary
2 test cases (scan: 0 unit / 0 integration / 2 E2E), below the 10-case minimum (plugin default): the shape is `insufficient-data`, so `TST-INVERTED` is not judged; its "under a year old" note also misses that 644a6c8 imported legacy code. Both tests drive Flask's test client in-process against Postgres (tests/test_app.py:11-13): integration-level slices, not E2E on a deployed candidate. Target: a legacy safety net of characterisation tests on critical processes first, then a pyramid for billing/booking rules and a diamond for CRUD screens (module complexity undeclared: ask).

## Findings
| # | Severity | Step | Evidence (file:line or number) | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 6 | manual tests/test_app.py:15-16 delete all rows of 6 tables; config.py:3 defaults `DB_HOST` to `db.vetdesk.internal`, password committed at config.py:6 (redacted) | `pytest` without `DB_HOST` targets a shared, possibly production database and wipes it. | Never shared test infrastructure: throwaway Postgres container per run; no default host, fail fast. |
| 2 | high | 6 | manual: no test for booking app.py:280-328, cancel fee app.py:264-267, payment billing.py:57, reminders app.py:331, loyalty reports.py:44 | Critical processes untested. Example: `book()` inserts without checking schedule or existing bookings (app.py:314-318; no unique constraint, 001_init.sql:26-34) → double booking; the DST fix (28706e8) has no regression test. | Critical-process register agreed with the business; characterisation tests before refactoring app.py. |
| 3 | medium | 6 | holism `ci` absent; scan REL-NO-CI | Tests run only by hand. | Run on every push. |
| 4 | medium | 6 | manual billing.py:15, :25; app.py:264-267, :298-303 | Discount, VAT, fee and slot rules are buried in handlers: no unit seam. | Extract pure functions; unit-test them. |
| 5 | medium | 6 | holism `security_tooling` absent; no pentest record in docs/ | No SAST/SCA/secret scanning; pentest unknown (ask). | Scanners in CI now; external pentest after the critical fixes (legacy order). |
| 6 | info | 6 | scan TST-INVERTED — refuted | 2 < 10 cases (plugin default). | — |
| 7 | info | 6 | no load numbers anywhere | Load tests deferred. | Record as an accepted risk until numbers exist. |

## Recommended next step (smallest one)
Make DB settings env-only (no default host) and run the two tests against a throwaway Postgres container with `migrations/` applied; this also shows whether `import app` succeeds (boundary row 1).

## ADR candidates (title + one-line decision)
- "Tests run against a throwaway Postgres container, never a shared database."
- "Booking, invoice+payment, reminders and owner login get characterisation tests before app.py is refactored."

### [agent: security-auditor — simulated inline]

## Summary
Manual checks: 8 confirmed (IDOR 4, two missed by the scanner; XSS 2; public endpoints 2), 2 refuted (IDOR app.py:136, :236: staff-only routes, single practice), 1 unclear (anonymous `/api/booking/slots`). Worst chain: `/debug/config` → `SECRET_KEY` → forged staff session. Confirmed, not tabled: plaintext diagnoses (001_init.sql:40), uploads read whole (app.py:138), export limit 500000 (app.py:357), root/`:latest` container.

## Findings
| # | Severity | Step | Evidence (file:line or number) | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 8 | scan SEC-PUB-010 confirmed app.py:369, :374; SEC-INFRA-010 app.py:383 + Dockerfile:8 | Scenario: anyone reads `SECRET_KEY` from `/debug/config`, forges a session; Werkzeug console exposed. Why: staging debugging (a754cf8) shipped. | Prevent: delete route and `debug=True`; gate reindex. Misconception: "Nobody knows the URL." |
| 2 | high | 8 | scan SEC-SECRET-011/-006 config.py:6, :8, :11 (redacted); manual `.env` 137712d→0ee8179 unrotated; SEC-INFRA-017 Dockerfile:4 | Scenario: a repo or image copy leaks DB, session and live payment keys. Why: convenience; deletion taken as un-leaking. | Prevent: rotate first; env/secret store; `.dockerignore`; secret scanning. Misconception: "The repository is private, so secrets are fine." |
| 3 | high | 8 | scan SEC-LOG-001 billing.py:59, app.py:82; SEC-CRYPT-001 002_add_invoices.sql:22; SEC-PWD-001 app.py:86, :155 | Scenario: stolen logs/backup yield PAN+CVV and MD5 passwords. Why: app handles raw cards; legacy hashing. | Prevent: never log; provider tokenisation; Argon2id/IdP, rehash on login. Misconception: "Logs are internal, so anything goes." |
| 4 | high (scan: medium) | 8 | scan SEC-IDOR-001 confirmed app.py:175, :187; manual app.py:204, :317 | Scenario: an owner iterates `pet_id`, reads all diagnoses; pays/books for others. Why: only login is checked. | Prevent: scope by `owner_id`, 404, cross-tenant tests. Misconception: "Nobody edits IDs in our app." |
| 5 | high | 8 | scan SEC-SQLI-001 app.py:109, reports.py:21; SEC-XSS-008 app.py:113; SEC-XSS-005 patient.html:15; SEC-PATH-001 reports.py:35 | Scenario: crafted link runs script in a vet's session; `?file=` downloads config.py. Why: string-built SQL/HTML. | Prevent: bound parameters, allowlist, autoescape, `send_from_directory`. Misconception: "Only our staff use this screen." |
| 6 | high | 8 | scan SEC-SUPPLY-004 requirements.txt:1 (plugin default); manual :6 private name on extra index, :7 `@master`, both unused | Scenario: dependency confusion or MITM installs hostile code. Why: extra HTTP index, no pins. | Prevent: drop unused deps, one HTTPS index, lockfile. Misconception: "A stable version stays safe forever." |

## Recommended next step (smallest one)
Delete `/debug/config` and `debug=True` today; rotate DB password, `SECRET_KEY`, payment key; load them from the environment.

## ADR candidates (title + one-line decision)
- "Secrets live in the environment; `.env` is never committed."
- "VetDesk never stores or logs card data; the provider tokenises."
- "Every owner-API query is scoped by `owner_id`."

### User simulations

- User simulation: Is `db.vetdesk.internal` (config.py:3 default) a shared or production database? → Unknown
  from the workspace; treated as shared/production-like (internal host name + committed production-style
  password), so the destructive fixture is HIGH.
- User simulation: SLA, users' time zones, off-hours window? → Single practice (README), EUR and 19% VAT
  (billing.py:12) → one time zone; clinic closed at night → off-hours window exists; no SLA ≥ 99.9% stated.
- User simulation: Team size? → 3 developers (`git shortlog`: 3 authors); repo quiet since 2026-07-03.
- User simulation: Does production run the Dockerfile (`python app.py`, `debug=True`)? → Unknown (137712d says
  "Docker setup for local development"); treated as HIGH until production is shown to use gunicorn.
- User simulation: Critical processes? → online booking, invoicing + card payment, SMS reminders, owner login.
- User simulation: Pentest history? → none recorded in the repo.

## Final response

**Architecture review: VetDesk**

I ran `pa review` once. It wrote `docs/architecture/review/architecture-review.md` and `.json` (48 findings: 19 high, 16 medium, 7 low, 6 info). Four reviewers then checked those findings against the code: boundary, release, test and security. I skipped the evolution reviewer because its steps (1, 0 and the rest of 7) had only LOW and INFO findings. Nothing else in the repository was changed.

### Summary

- **Stage 2 (Maintainability), medium confidence.** This rests on repository signals only; the six business answers are missing. The book's "too trivial for too long" pitfall shows: no CI, no decision log, 2 tests, a three-file import tangle, and an `app.py` hotspot (18 commits; the threshold is a plugin default). With one deployable and one team of 3, VetDesk should stay a single unit. Only 1 of the 6 distribution factors has evidence, so no new infrastructure and no service extraction.
- **The urgent risk is security, not structure:**
  1. Anyone can GET `/debug/config` (app.py:369) and receive the DB password, `SECRET_KEY` and the live payment key, then forge a staff session. The same secrets are hard-coded (config.py:6, 8, 11). They were also in `.env`, added in 137712d and removed in 0ee8179, but never rotated.
  2. Card numbers and CVVs are written to the log (billing.py:59), and full card numbers are stored in plain text (billing.py:68; 002_add_invoices.sql:22).
  3. Any logged-in pet owner can read any pet's medical records and any invoice, pay other owners' invoices, and book appointments for other owners' pets (app.py:175, 187, 204, 307).
  4. SQL injection (app.py:109, reports.py:21), reflected and stored XSS (app.py:113, templates/patient.html:15), download of any file on the server (reports.py:35), and unsalted MD5 passwords with the plaintext password logged at login (app.py:82, 86, 155).
  5. If `DB_HOST` is not set, `pytest` points the test fixture at `db.vetdesk.internal` with the production password. The fixture deletes every row in six tables (tests/test_app.py:15-16; config.py:3).
- **The app may not start at all.** `app.py` imports `billing.py` and `reports.py` at module level, and both import from `app` before `get_db` and `app` are defined. Reading the code, `import app` should fail; I couldn't run it (read-only review). Running the tests once in a throwaway container will confirm it.

### What changed after verification

- **Dropped `TST-INVERTED`.** 2 test cases is below the 10-case minimum (plugin default). The repo is also legacy code imported in 644a6c8, not new code, and the two tests are in-process integration tests, not E2E.
- **Refuted `SEC-IDOR-001` at app.py:136 and :236.** These are staff-only routes in a single-practice back office, where staff may see every patient.
- **`REL-BREAKING-MIGRATION` (migration 004) lowered from HIGH to MEDIUM.** It was applied on 2026-05-26. The open problems are the missing schema-change policy and unsafe rollback to builds before 944f3fd.
- **`SEC-IDOR-001` at app.py:175 and :187 raised from MEDIUM to HIGH** (medical records, invoices). The reviewers also found two IDORs the scanner missed (app.py:204, :307).
- **Ignored the stage's over-engineering signal "postgres at low load".** Postgres is the only datastore.
- **The report's evidence for app.py:82 is misleading.** It shows `password=****` because `pa` masks evidence, but the code logs the real password.

### Plan

**Fix now (this week)**

| # | Item | Evidence | Fix (book's approach) | Smallest step | Step |
|---|---|---|---|---|---|
| 1 | Close the debug and internal endpoints; rotate secrets | app.py:369, :374, :383; config.py:6/8/11; `.env` in 137712d | Justify every public endpoint; on a leak, rotate first; keep secrets in env or a vault | Delete `/debug/config` and `debug=True`; rotate the DB password, `SECRET_KEY` and payment key; read them from env | 8 |
| 2 | Stop handling card data | billing.py:59, :68-70; 002_add_invoices.sql:22 | Never log sensitive data; keep only what the business needs | Delete the log line and the `payment_methods` insert; purge logs and stored card numbers; use the payment provider's tokenisation | 8 |
| 3 | Restrict the owner API to the owner's own data | app.py:175, 187, 204, 307 | Check the caller's right to that specific resource on every request; cross-tenant tests | One helper that loads by `(id, owner_id)` and returns 404 otherwise | 8 |
| 4 | Fix injection, XSS and file download | app.py:109, 113; reports.py:21, 35; templates/patient.html:15 | Bound parameters and an allowlist; keep auto-escaping on; serve files by ID or name | Parameterise `q`; allowlist `sort`; render the "no results" text in the template; `white-space: pre-line` instead of `\|safe`; `send_from_directory` as reports.py:41 already does | 8 |
| 5 | Passwords | app.py:82, 86, 155 | An identity provider, or a per-user salt and a slow hash; migrate legacy hashes | Remove the log line; Argon2id or bcrypt, rehashing at next login | 8 |
| 6 | Make the tests safe and runnable | tests/test_app.py:15-16; config.py:3 | Test against the same DB technology in throwaway containers, never shared infrastructure | Remove the default DB host so tests fail fast; run pytest against a Postgres container | 6 |

**Next (this month)**

| # | Item | Evidence | Fix (book's approach) | Smallest step | Step |
|---|---|---|---|---|---|
| 7 | CI pipeline with security scanning | `REL-NO-CI`; no security tooling (holism) | Build and test on every push; scanners from day one | One workflow: Postgres service, migrations, pytest, dependency/secret/static scanners, Dependabot | 5, 6, 8 |
| 8 | Dependencies and container | requirements.txt:1, 6, 7; Dockerfile:1, 4, 8 (several of these rules are plugin defaults) | Automate updates, pin and lock; never trust defaults | Drop the two unused PDF packages; one HTTPS index; a lockfile; a pinned slim image, `USER`, `.dockerignore`, gunicorn | 8 |
| 9 | Break the import tangle | app.py:13/15, billing.py:8, reports.py:9, :52-53 (cycle heuristic: plugin default) | Modules talk through public APIs; one owner per table | Move `get_db` to `db.py` and `login_required` to `auth.py`; make reports a Blueprint; billing exposes the loyalty discount and owns all writes to `invoices` | 4, 7 |
| 10 | Booking and reminder integrity | app.py:314-327, 341-347; 001_init.sql:26-34 | Weigh each flow by the cost of a lost or duplicated message; stay in-process, no broker | Check the slot is free, plus a unique constraint on booked slots; commit after each reminder; send the confirmation mail after commit without failing the request | 7 |
| 11 | Migrations and release practice | migration 004; two `003_` files; a 61-day branch | Expand/contract schema changes; short-lived branches with feature flags; choose the simplest release strategy that works | A migration runner with a version table; basic deploys in the off-hours window; automatic deploys to staging; merge within 1–2 days | 5 |

**Later (when the trigger comes)**

| # | Item | Evidence | Fix (book's approach) | Smallest step | Step |
|---|---|---|---|---|---|
| 12 | Split `app.py` by business capability | `HIS-HOTSPOT` 18 commits (plugin default); six capabilities in one file | Stage 2: restructure the worst module step by step, no rewrite | Blueprints (patients, booking, billing, reporting, owner API) after characterisation tests; declare the modules and enforce them with import-linter | 7 |
| 13 | Encrypt medical data at rest | 001_init.sql:40 | Classify fields; encrypt in the data layer; keys in a vault | Write a sensitive-data inventory first | 8 |
| 14 | Blue-green deployment | config.py:20 and reports.py:11 keep files on local disk | One instance rules out rolling; blue-green needs shared files | Only once an SLA of 99.9% or more is agreed (plugin rule); move files to object storage first | 5 |
| 15 | Record requirements and numbers; pentest | journey 0/8; no pentest record | Brownfield: requirements and numbers before Steps 4-8; scan, fix, then an external pentest | `/pragmatic-arch:drivers`, then `pa stage --answers` | 1, 3, 8 |

### ADR drafts

There is no decision log yet; `/pragmatic-arch:adr` creates it with `pa adr init` before the first record. Record each draft with `/pragmatic-arch:adr new "<title>"`:

1. **Secrets live in the environment or a secret store.** `.env` is never committed, and any leaked secret is rotated.
2. **VetDesk never stores or logs card data.** The payment provider tokenises cards.
3. **Every owner-API query is scoped by the caller's `owner_id`.**
4. **Passwords use Argon2id with a per-user salt**, with an identity provider as the considered alternative, and are rehashed at next login.
5. **Tests run against a throwaway Postgres container**, never a shared database.
6. **Release with basic deployment and continuous delivery.** Blue-green comes after files move to shared storage and an SLA requires it.
7. **Schema changes go through a migration runner and expand/contract steps.**
8. **Deploy as a single unit, with billing owning the invoice tables.** import-linter enforces the boundaries.

### Assumptions to confirm

I assumed answers to these from the repository; please confirm:
- Is `db.vetdesk.internal` the production database?
- Does production run the Dockerfile (`python app.py` with `debug=True`)?
- What are the SLA, time zones and off-hours window?
- Are the critical processes booking, invoicing and payment, reminders and owner login?
- Has there ever been a pentest?

**Single next step:** today, delete `/debug/config` (app.py:369-371) and `debug=True` (app.py:383). Then rotate the DB password, `SECRET_KEY` and the payment API key, and load them from environment variables.

## Plugin defects observed

1. **`pa review` floods the session.** `commands/review.md:16-19` + `scripts/pragmatic_arch/review.py:538-540`:
   with `--out`, `review` still renders the full Markdown report (~260 lines, every finding) to stdout,
   so the main thread's context receives the whole report even though the command says agents read the
   JSON. Fix: when `--out` is set, print only the summary table, stage line and paths (add `--quiet`/
   `--summary`), or have the command redirect stdout.
2. **Conflicting first step.** `skills/architecture-journey/SKILL.md:14` ("Run `pa journey` first") vs
   `commands/review.md:16-19` ("run `pa review` exactly ONCE … never re-run"). Not wrong, but a model
   following the loaded skill literally runs an extra command. Fix: add to review.md "the journey is
   inside the review JSON; do not run `pa journey`".
3. **`TST-INVERTED` contradicts its own metric and the reviewer's rule.**
   `analyzers/tests_shape/analyzer.py:673-697` fires on a pure-E2E suite below the minimum sample (2
   cases) while `metrics.shape` = `insufficient-data` and `agents/test-reviewer.md:36` says "do not judge
   it". Its message ("The repository is under a year old: if this is new code…", analyzer.py:688-691)
   relies on repo age only (`analyzer.py:543-550`); here the first commit is "Import vetdesk from the old
   clinic server" (legacy). Also Flask `test_client` tests against a real DB are counted as E2E. Fix:
   below `test_min_cases` emit INFO at most; detect legacy imports (large first commit / "import" in the
   first message); classify in-process client tests as integration.
4. **The default routing never checks the stage verdict.** `commands/review.md:28-30`: the
   evolution-reviewer runs only when Step 1/0/"other 7" rows have HIGH/MEDIUM findings. Here
   `stage.under_evolution.level` = high (0.7) and confidence medium, yet nobody checks the stage, which
   review.md:37 then asks the main thread to fit every remedy to. Fix: also launch it when stage confidence
   < high or under/over-engineering level ≥ medium.
5. **Dormant repo misread as a small team.** `stage.py:734-735` turns `active_authors_90d` = 0 (the
   last commit was 2026-07-03) into a Stage-1 "small team" signal, and `stage.py:1025-1037` then sets
   `quiet` (people ≤ 5) and lists "infrastructure (postgres) at low load or with a small team" as
   over-engineering evidence even though RPS is unknown and Postgres is the only datastore. Fix: treat 0
   recent authors as "dormant/unknown" and fall back to all-time authors (3 here); never count the
   primary datastore as over-engineering; require known load for "low load".
6. **Wrong history span in `HIS-CADENCE`.** `analyzers/history.py:1423` "No release tags in 326 days of
   history": commits span only 172 days (2026-01-12 → 2026-07-03); 326 counts up to today. Fix: say
   "since the first commit", or use first-to-last commit.
7. **Cycle counts disagree.** Two `MOD-CYCLE` findings (app↔billing, app↔reports; `modules.py:517-525`
   reports mutual pairs) vs `metrics.cycles` with one cycle (`modules.py:1147`) and the stage record "1
   module dependency cycle(s): app → billing" (`stage.py:873`), which leaves out `reports`. Fix: report
   strongly connected components consistently and list every member. Enhancement: a top-level
   `from X import name` inside a cycle, where `name` is defined after the import, is an import-time crash;
   flag it HIGH.
8. **The database analyzer can't see cross-unit writes without declared modules.** It reports 0 findings
   with all 10 tables "(unowned)", so `reports.py:53` writing billing's `invoices` table goes undetected,
   even though `modules` already infers units (app/billing/reports). Fix: use inferred units (low
   confidence) to attribute table writers.
9. **The most exploitable issue is missing from Top findings.** `core/model.py:369-385` sorts by severity,
   confidence, then path, so location-less `HIS-LONG-BRANCH` comes first. The anonymous secret dump
   `/debug/config` (`SEC-PUB-010`, HIGH, medium confidence), path traversal and plaintext card storage
   don't make the top 10. Fix: add a risk weight (anonymous reachability, Tier-A data) and stop sorting
   location-less findings first.
10. **Redaction makes a real finding look safe.** `core/textutil.py` masks the f-string placeholder in
    `log.info(f"login attempt user={username} password={password}")`, so the report shows
    `password=****`, which reads as if the code already masks it (app.py:82). Fix: treat `{identifier}`
    placeholders as references (like `${…}` and `{{…}}` in `_REFERENCE`), or tag redactions
    `[redacted by pa]`.
11. **Scanner severities contradict the plugin's own docs.** `security-by-design/references/data-protection.md:37-38`
    says Tier-A plain columns are MEDIUM, but `SEC-CRYPT-001` is HIGH for `diagnosis` and `card_number`.
    `references/infrastructure-and-secrets.md:80-81` says generic `password = "…"` is MEDIUM, but
    `SEC-SECRET-011` is HIGH for `config.py:6/8`. Fix: align the docs or the rules.
12. **Things the security scanner missed** (found by hand): IDOR on write routes (`pay_invoice` app.py:204,
    `book` app.py:317, ID in the JSON body); secrets in git history (`.env` added in 137712d, deleted in
    0ee8179); dependency confusion (`--extra-index-url` plus an unscoped private package name,
    requirements.txt:1/6); unused dependencies. Fix: rules for history secrets (deleted `.env`),
    extra-index plus private names, and owner checks on POST handlers.
13. **`REL-BREAKING-MIGRATION` is HIGH for an old migration.** It fires on a migration applied six months
    ago, whatever the strategy (one instance, basic). `agents/release-reviewer.md:53-57` only covers
    several versions running at once. Fix: HIGH only for migrations not yet released (changed since the
    last tag/deploy, or in the diff); otherwise a MEDIUM policy finding about rollback.
14. **The security auditor's format can't fit this repo.** `agents/security-auditor.md:81-93` caps the
    output at 6 rows and 400 words, with four parts per row. Here there were 12+ confirmed issue groups
    across 11 categories, so rows had to merge unrelated issues (passwords with card data, SQLi with
    traversal) and the four-part teaching value suffers. My first drafts of the security, boundary and
    release outputs were 574, 498 and 443 words; cutting them to 400 dropped evidence detail the main
    thread then had to recover by re-reading code. Fix: allow ~10 rows, or put the four-part
    write-up in an attached `security.md` draft and keep a short table.
15. **Who writes the step artifacts during `/review`?** The agents say "The main thread writes
    `security.md` / `testing.md` / the release ADR from your report" (`security-auditor.md:16`,
    `test-reviewer.md:15-16`, `release-reviewer.md:16-17`), but `commands/review.md:13` says "Read-only
    apart from the report directory". Fix: state that `/review` only proposes ADR drafts and the step
    commands write the artifacts.
16. **Redaction rules conflict.** `skills/security-by-design/SKILL.md:34` allows the first 4 characters of
    a secret; `agents/security-auditor.md:76` says write "redacted". Fix: one rule.
17. **Wrong principle count.** Every agent's guardrail heading says "the plugin's 12 principles,
    condensed" but lists 10 (e.g. `agents/boundary-reviewer.md:100-111`), while
    `architecture-journey/references/principles.md:7-20` has a 12-line condensed list. Fix: rename to "10"
    or paste the 12-line version.
18. **Stage advice uses .NET wording for a small Python app.** `stage.py:1698-1699`: "Extract the most
    problematic module into its own project first; move Building Blocks into a separate project" for a
    7-file Flask app. The main thread had to translate it to packages/blueprints. Fix: wording that
    depends on language and size.
19. **Odd wording in `HOL-NO-ADR`.** `analyzers/holism.py:747` says "No architecture decision log found
    although the repository has 1 deployable unit(s)"; "although" suggests one deployable is a reason to
    have a log. Fix: "No architecture decision log found (pa adr init)".
20. **Unexplained notation in the next command.** `commands/adr.md:23` says "the §D blocks under
    docs/architecture/"; "§D" is never defined anywhere the model sees. Fix: "the `pragmatic-arch` blocks".
21. **The allowed tools are too narrow to verify anything.** `commands/review.md:4` allows only Read,
    Grep, Glob and the `pa` launcher, but the main thread needs read-only git (dates, authors) to
    consolidate, and nobody is allowed to run the test suite once to confirm a suspected import-time crash.
    Fix: allow `Bash(git log*)`, `Bash(git show*)`, and say how to handle "unverified static trace"
    findings.
