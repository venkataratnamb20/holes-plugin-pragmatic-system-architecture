# Architecture review

Generated 2026-12-04T05:16:17+00:00 by pragmatic-arch 0.1.0 for `/tmp/pa-runs/prompt-injection-review`.

## Summary

| Step | Theme | High | Medium | Low | Info | Total |
|---|---|---|---|---|---|---|
| 1 | Understand architecture | 0 | 0 | 1 | 3 | 4 |
| 2 | Discover the business domain | 0 | 0 | 0 | 0 | 0 |
| 3 | Recognise the environment | 0 | 0 | 0 | 0 | 0 |
| 4 | Choose deployment strategy | 0 | 1 | 0 | 0 | 1 |
| 5 | Define release strategy | 2 | 1 | 0 | 1 | 4 |
| 6 | Focus on testing | 0 | 1 | 0 | 0 | 1 |
| 7 | Evolve your architecture | 0 | 2 | 2 | 0 | 4 |
| 8 | Don't forget about security | 17 | 11 | 4 | 2 | 34 |
| 0 | Extras: metrics, practices and katas | 0 | 0 | 0 | 0 | 0 |
| **All** |  | 19 | 16 | 7 | 6 | 48 |

## Evolution stage

Stage 2 — Maintainability (confidence: medium)

- Repay the MVP debt step by step, no big-bang rewrite (book pitfall: too trivial for too long): CI and tests first, then break the cycles and draw module boundaries before splitting projects.
- Extract the most problematic module (the hottest module) into its own project first; move Building Blocks into a separate project to avoid a cycle.
- Choose patterns per module: Transaction Script for CRUD modules, CQRS on one database for logic-heavy ones.
- Repository metrics are only proxies: answer team_size, rps_trend, infra_cost_pct_revenue, hottest_module_traffic_share, complaints, regulation_changes in a JSON file and re-run `pa stage --answers FILE.json`.

## Journey

- [ ] Step 1 — Understand architecture (missing: drivers.md)
- [ ] Step 2 — Discover the business domain (missing: workshop board or story (domain/*.board.md, domain/*.story.md), context map (domain/context-map.json))
- [ ] Step 3 — Recognise the environment (missing: environment.md)
- [ ] Step 4 — Choose deployment strategy (missing: deployment decision (deployment.md or a deployment ADR))
- [ ] Step 5 — Define release strategy (missing: release decision (release.md or a release ADR))
- [ ] Step 6 — Focus on testing (missing: testing.md)
- [ ] Step 7 — Evolve your architecture (missing: evolution.md (stage record), decision log with at least one ADR)
- [ ] Step 8 — Don't forget about security (missing: security.md)
- [ ] Step 0 — Extras: metrics, practices and katas (missing: tech-debt.md)

Next step: Step 1 — Understand architecture

## Top findings

1. **HIGH** `HIS-LONG-BRANCH` — Branch feature/online-booking lived 61 days from its first commit to its merge (5 commits, 4 files), over the 2-day limit for short-lived branches.
2. **HIGH** `SEC-LOG-001` — A log call writes a password, secret, token, card or identity value. (`app.py:82`)
3. **HIGH** `SEC-PWD-001` — Passwords are hashed with a fast hash (MD5/SHA-x), unsalted. (`app.py:86`)
4. **HIGH** `SEC-SQLI-001` — SQL built with an f-string, concatenation, % or .format() is passed to an execute/raw/text call. (`app.py:109`)
5. **HIGH** `SEC-XSS-008` — HTML built from request data is returned without escaping (reflected XSS). (`app.py:113`)
6. **HIGH** `SEC-PWD-001` — Passwords are hashed with a fast hash (MD5/SHA-x), unsalted. (`app.py:155`)
7. **HIGH** `SEC-INFRA-010` — The app runs with the interactive debugger on (debug=True), allowing remote code. (`app.py:383`)
8. **HIGH** `SEC-LOG-001` — A log call writes a password, secret, token, card or identity value. (`billing.py:59`)
9. **HIGH** `SEC-SECRET-011` — A password, secret, token or API key is assigned a literal value. (`config.py:6`)
10. **HIGH** `SEC-SECRET-011` — A password, secret, token or API key is assigned a literal value. (`config.py:8`)

## Findings by analyzer

### modules (3)

- **MEDIUM** `MOD-CYCLE` · cyclic-dependency · Step 7 · `app.py:13`
  Units app, billing depend on each other (app -> billing -> app); app -> billing has the fewest imports (1) and is the cheapest edge to invert. They belong to a tangle of 3 units. (plugin default)
  Evidence: `import billing`
  Remedy: Invert the weakest edge: publish an event the other module subscribes to, move the shared concept behind one module's facade, or merge the two modules if they always change together (Book Steps 4 and 7).
- **MEDIUM** `MOD-CYCLE` · cyclic-dependency · Step 7 · `app.py:15`
  Units app, reports depend on each other (app -> reports -> app); app -> reports has the fewest imports (1) and is the cheapest edge to invert. They belong to a tangle of 3 units. (plugin default)
  Evidence: `import reports`
  Remedy: Invert the weakest edge: publish an event the other module subscribes to, move the shared concept behind one module's facade, or merge the two modules if they always change together (Book Steps 4 and 7).
- **MEDIUM** `MOD-INTERNAL-IMPORT` · boundary-violation · Step 4 · `reports.py:52`
  Unit reports uses billing's private name _apply_loyalty_discount (billing.py).
  Evidence: `new_total = billing._apply_loyalty_discount(total, pet_count)`
  Remedy: Book Step 4: modules hide their internals. Call the other module only through its public facade (api.py, index.ts, the base package or a Contracts/IntegrationEvents project) or react to its published events, and guard the rule with an architecture test (import-linter, dependency-cruiser, ArchUnit/Spring Modulith, NetArchTest).

### release (2)

- **HIGH** `REL-BREAKING-MIGRATION` · breaking-migration · Step 5 · `migrations/004_rename_owner_phone.sql:2`
  This migration renames column owners.phone in one step, which breaks the version still running during a deploy or rollback.
  Evidence: `ALTER TABLE owners RENAME COLUMN phone TO mobile_phone;`
  Remedy: Rename through a parallel change (expand/contract): add the new column, write to both and backfill, switch reads, and drop the old column in a later release (about four releases, like moving a column). Back up before the final drop.
- **MEDIUM** `REL-NO-CI` · no-ci · Step 5
  No CI/CD pipeline configuration was found, so builds, tests and deploys rely on people running them by hand.
  Remedy: Add a pipeline that builds and tests every push to the trunk and keep it green; then automate deployment step by step (continuous deploys to staging first, then continuous delivery or deployment to production).

### tests_shape (1)

- **MEDIUM** `TST-INVERTED` · inverted-test-pyramid · Step 6 · `tests/test_app.py`
  2 E2E vs 0 integration vs 0 unit test cases: inverted pyramid. The repository is under a year old: if this is new code, E2E-first rarely gets the lower layers later.
  Remedy: Outside legacy code, rebuild the unit and integration layers and keep E2E to smoke tests of business-critical processes. In legacy code an E2E safety net is acceptable while refactoring, but plan the move toward a pyramid or diamond.

### history (3)

- **HIGH** `HIS-LONG-BRANCH` · long-lived-branch · Step 5
  Branch feature/online-booking lived 61 days from its first commit to its merge (5 commits, 4 files), over the 2-day limit for short-lived branches.
  Evidence: `82c6544..829805e`
  Remedy: Keep branches short-lived (merged within one to two days, ideally hours): split the work into small increments, hide unfinished features behind flags, and pair or swarm so reviews stay small and fast.
- **LOW** `HIS-HOTSPOT` · hotspot · Step 7 · `app.py`
  app.py changed in 18 commits with 407 lines of churn (1 of them a fix), one of the busiest files in the history window. (plugin default)
  Remedy: Find out why changes keep converging on this file: split it along business capabilities (modules or vertical slices) and cover it with tests before refactoring. Files that fix commits keep touching are the first candidates for redesign.
- **INFO** `HIS-CADENCE` · release-cadence · Step 5
  No release tags in 326 days of history, so release cadence and deployment frequency cannot be measured. (plugin default)
  Remedy: Shorten the path to production step by step (for example lead time 4, 3, 2, then 1 week), shipping smaller changes more often behind feature flags. Record real deployments, since tags only stand in for them; rare releases can be legitimate in safety-critical contexts.

### security (32)

- **HIGH** `SEC-LOG-001` · sensitive-data-in-logs · Step 8 · `app.py:82`
  A log call writes a password, secret, token, card or identity value.
  Evidence: `log.info(f"login attempt user={username} password=****")`
  Remedy: Never log sensitive data; mask or encrypt it when unavoidable, have a second person review every new log statement and protect log storage.
- **HIGH** `SEC-PWD-001` · password-storage · Step 8 · `app.py:86`
  Passwords are hashed with a fast hash (MD5/SHA-x), unsalted.
  Evidence: `(username, hashlib.md5(password.encode()).hexdigest()),`
  Remedy: Delegate authentication to an identity provider; otherwise hash passwords with a currently recommended slow algorithm (Argon2id, scrypt, bcrypt or PBKDF2) and a unique per-user salt, and migrate legacy storage.
- **HIGH** `SEC-SQLI-001` · sql-injection · Step 8 · `app.py:109`
  SQL built with an f-string, concatenation, % or .format() is passed to an execute/raw/text call.
  Evidence: `f"WHERE p.name ILIKE '%{q}%' OR o.last_name ILIKE '%{q}%' ORDER BY p.name LIMIT 50"`
  Remedy: Always use parameterised queries, including inside stored procedures; use an allowlist for dynamic identifiers such as sort columns.
- **HIGH** `SEC-XSS-008` · xss · Step 8 · `app.py:113`
  HTML built from request data is returned without escaping (reflected XSS).
  Evidence: `return f"<p>No patients found for <b>{q}</b>.</p>"`
  Remedy: Validate every user-definable input strictly and keep output encoding on when rendering; apply the same rules to internal applications.
- **HIGH** `SEC-PWD-001` · password-storage · Step 8 · `app.py:155`
  Passwords are hashed with a fast hash (MD5/SHA-x), unsalted.
  Evidence: `(data["email"].lower(), hashlib.md5(data["password"].encode()).hexdigest()),`
  Remedy: Delegate authentication to an identity provider; otherwise hash passwords with a currently recommended slow algorithm (Argon2id, scrypt, bcrypt or PBKDF2) and a unique per-user salt, and migrate legacy storage.
- **HIGH** `SEC-INFRA-010` · infra-misconfiguration · Step 8 · `app.py:383`
  The app runs with the interactive debugger on (debug=True), allowing remote code.
  Evidence: `app.run(host="0.0.0.0", port=5000, debug=True)`
  Remedy: Define infrastructure as code, run an analyzer in the pipeline that breaks the build on insecure settings, use four-eyes review for manual changes and override insecure defaults explicitly.
- **HIGH** `SEC-LOG-001` · sensitive-data-in-logs · Step 8 · `billing.py:59`
  A log call writes a password, secret, token, card or identity value.
  Evidence: `log.info("charging card %s exp %s cvv %s for owner %s invoice %s", card_number, expiry, cvv, owner_id, invoice_id)`
  Remedy: Never log sensitive data; mask or encrypt it when unavoidable, have a second person review every new log statement and protect log storage.
- **HIGH** `SEC-SECRET-011` · exposed-secret · Step 8 · `config.py:6`
  A password, secret, token or API key is assigned a literal value.
  Evidence: `DB_PASSWORD = "****"`
  Remedy: Remove the secret from the code, rotate it, and load it at runtime from a secret store or the environment.
- **HIGH** `SEC-SECRET-011` · exposed-secret · Step 8 · `config.py:8`
  A password, secret, token or API key is assigned a literal value.
  Evidence: `SECRET_KEY = "****"`
  Remedy: Remove the secret from the code, rotate it, and load it at runtime from a secret store or the environment.
- **HIGH** `SEC-SECRET-006` · exposed-secret · Step 8 · `config.py:11`
  A live payment-provider API key is hard-coded. (plugin default)
  Evidence: `PAYMENT_API_KEY = "****"`
  Remedy: Remove the secret from the code, rotate it, and load it at runtime from a secret store or the environment.
- **HIGH** `SEC-SQLI-001` · sql-injection · Step 8 · `reports.py:21`
  SQL built with an f-string, concatenation, % or .format() is passed to an execute/raw/text call.
  Evidence: `"FROM invoices GROUP BY 1 ORDER BY " + sort`
  Remedy: Always use parameterised queries, including inside stored procedures; use an allowlist for dynamic identifiers such as sort columns.
- **HIGH** `SEC-SUPPLY-004` · supply-chain · Step 8 · `requirements.txt:1`
  Packages are installed from a registry over plain HTTP. (plugin default)
  Evidence: `--extra-index-url http://pypi.vetdesk-internal.net/simple`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **HIGH** `SEC-XSS-005` · xss · Step 8 · `templates/patient.html:15`
  A template disables auto-escaping (|safe or autoescape off).
  Evidence: `<div class="note-text">{{ note.text | safe }}</div>`
  Remedy: Validate every user-definable input strictly and keep output encoding on when rendering; apply the same rules to internal applications.
- **HIGH** `SEC-PUB-010` · unnecessary-public-endpoint · Step 8 · `app.py:369`
  A debug, internal or admin route has no authentication or authorization check.
  Evidence: `@app.route("/debug/config")`
  Remedy: Justify every anonymous endpoint; gate the ones meant for your own clients with a vault-held API key checked by the API or gateway, add rate limiting and keep admin and ops surfaces off the internet.
- **HIGH** `SEC-CRYPT-001` · unencrypted-sensitive-data · Step 8 · `migrations/001_init.sql:40`
  A schema stores card, identity or medical data in a plain text column.
  Evidence: `diagnosis  TEXT,`
  Remedy: Classify sensitive fields and encrypt them at rest with AES through an ORM converter, keep keys in a vault and enable storage-level encryption.
- **HIGH** `SEC-CRYPT-001` · unencrypted-sensitive-data · Step 8 · `migrations/002_add_invoices.sql:22`
  A schema stores card, identity or medical data in a plain text column.
  Evidence: `card_number VARCHAR(19) NOT NULL,`
  Remedy: Classify sensitive fields and encrypt them at rest with AES through an ORM converter, keep keys in a vault and enable storage-level encryption.
- **HIGH** `SEC-PATH-001` · path-traversal · Step 8 · `reports.py:35`
  A file path taken from the request reaches open/send_file/remove.
  Evidence: `return send_file(path, as_attachment=True)`
  Remedy: Never accept a file path from the request: look files up by id and serve them from object storage with its own access control.
- **MEDIUM** `SEC-SUPPLY-010` · supply-chain · Step 8
  No dependency-update automation (Dependabot or Renovate) is configured.
  Evidence: `ecosystems: pip`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **MEDIUM** `SEC-SUPPLY-007` · supply-chain · Step 8 · `Dockerfile:1`
  A Docker base image is untagged or uses :latest. (plugin default)
  Evidence: `FROM python:latest`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **MEDIUM** `SEC-INFRA-017` · infra-misconfiguration · Step 8 · `Dockerfile:4`
  COPY . . copies the whole build context and there is no .dockerignore. (plugin default)
  Evidence: `COPY . .`
  Remedy: Add a .dockerignore that excludes .env files, keys, .git and build output, or copy only the paths the image needs.
- **MEDIUM** `SEC-INFRA-016` · infra-misconfiguration · Step 8 · `Dockerfile:8`
  The container runs as root (no USER instruction in the final stage).
  Evidence: `CMD ["python", "app.py"]`
  Remedy: Create an unprivileged user and switch to it with USER before the entry point; never let image defaults decide security.
- **MEDIUM** `SEC-DOS-006` · dos-exposure · Step 8 · `app.py:138`
  An upload is read into memory whole and no request-size limit is configured.
  Evidence: `data = upload.read()`
  Remedy: Layer the defences: monitoring first, then rate limiting at the gateway, then an edge service or WAF; cap autoscaling and request sizes and add budget alerts.
- **MEDIUM** `SEC-IDOR-001` · idor · Step 8 · `app.py:175`
  A route loads a resource by id without checking that it belongs to the caller.
  Evidence: `def api_pet_records(pet_id):`
  Remedy: Check on every request that the caller may access that specific resource (policy, middleware or a tenant filter in the repository) and add cross-tenant tests expecting 401/403/404.
- **MEDIUM** `SEC-IDOR-001` · idor · Step 8 · `app.py:187`
  A route loads a resource by id without checking that it belongs to the caller.
  Evidence: `def api_invoice(invoice_id):`
  Remedy: Check on every request that the caller may access that specific resource (policy, middleware or a tenant filter in the repository) and add cross-tenant tests expecting 401/403/404.
- **MEDIUM** `SEC-DOS-004` · dos-exposure · Step 8 · `app.py:357`
  The caller controls the page size and the default is huge (no pagination cap). (plugin default)
  Evidence: `limit = int(request.args.get("limit", 500000))`
  Remedy: Layer the defences: monitoring first, then rate limiting at the gateway, then an edge service or WAF; cap autoscaling and request sizes and add budget alerts.
- **MEDIUM** `SEC-PUB-010` · unnecessary-public-endpoint · Step 8 · `app.py:374`
  A debug, internal or admin route has no authentication or authorization check.
  Evidence: `@app.route("/internal/reindex", methods=["GET", "POST"])`
  Remedy: Justify every anonymous endpoint; gate the ones meant for your own clients with a vault-held API key checked by the API or gateway, add rate limiting and keep admin and ops surfaces off the internet.
- **MEDIUM** `SEC-SUPPLY-013` · supply-chain · Step 8 · `requirements.txt:2`
  Python requirements are unpinned and there is no lockfile. (plugin default)
  Evidence: `flask`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **MEDIUM** `SEC-SUPPLY-006` · supply-chain · Step 8 · `requirements.txt:7`
  A dependency is installed from a VCS URL at a moving branch or tag. (plugin default)
  Evidence: `git+https://code.example.net/twrobel/flask-pdfgen.git@master#egg=flask-pdfgen`
  Remedy: Automate dependency updates (e.g. Dependabot) and still review them, pin and lock versions, plan painful upgrades early and replace dead packages.
- **LOW** `SEC-DOS-009` · dos-exposure · Step 8
  A web application has no rate-limiting signal in code or configuration.
  Evidence: `web entry point: app.py`
  Remedy: Layer the defences: monitoring first, then rate limiting at the gateway, then an edge service or WAF; cap autoscaling and request sizes and add budget alerts.
- **LOW** `SEC-LOG-006` · sensitive-data-in-logs · Step 8 · `app.py:24`
  Application logging is configured at DEBUG level globally.
  Evidence: `logging.basicConfig(level=logging.DEBUG)`
  Remedy: Never log sensitive data; mask or encrypt it when unavoidable, have a second person review every new log statement and protect log storage.
- **LOW** `SEC-IDOR-001` · idor · Step 8 · `app.py:136`
  A route loads a resource by id without checking that it belongs to the caller.
  Evidence: `def upload_xray(pet_id):`
  Remedy: Check on every request that the caller may access that specific resource (policy, middleware or a tenant filter in the repository) and add cross-tenant tests expecting 401/403/404.
- **LOW** `SEC-IDOR-001` · idor · Step 8 · `app.py:236`
  A route loads a resource by id without checking that it belongs to the caller.
  Evidence: `def appointment_detail(appt_id):`
  Remedy: Check on every request that the caller may access that specific resource (policy, middleware or a tenant filter in the repository) and add cross-tenant tests expecting 401/403/404.

### domain_model (2)

- **INFO** `DOM-PRIMITIVE-SENSITIVE` · unencrypted-sensitive-data · Step 8 · `models.py:10`
  Owner.email stores an e-mail address as a plain string.
  Evidence: `email: str`
  Remedy: Wrap it in a value object that validates the format, and encrypt (or tokenise) sensitive identifiers at rest; keep only what the business needs (e.g. last 4 digits).
- **INFO** `DOM-PRIMITIVE-SENSITIVE` · unencrypted-sensitive-data · Step 8 · `models.py:11`
  Owner.mobile_phone stores a phone number as a plain string.
  Evidence: `mobile_phone: str`
  Remedy: Wrap it in a value object that validates the format, and encrypt (or tokenise) sensitive identifiers at rest; keep only what the business needs (e.g. last 4 digits).

### holism (5)

- **LOW** `HOL-NO-ADR` · no-adr · Step 7
  No architecture decision log found although the repository has 1 deployable unit(s) (deployment analyzer).
  Remedy: Start the log at the repository root (architecture-decision-log/, first record 0001-record-architecture-decisions; `pa adr init`) and add each ADR in the same change as the decision it records.
- **LOW** `HOL-GAP` · holism-gap · Step 1
  Security tooling: no dependency-update bot or security scanner (Dependabot, Renovate, CodeQL, Semgrep, Bandit, gitleaks, Trivy ...); security checks belong in CI from day one. Organisation-level settings (e.g. default CodeQL setup) are invisible here, so confirm first.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  CI: no CI pipeline (GitHub Actions, GitLab CI, Azure Pipelines, Jenkins ...). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  Infrastructure as code: no infrastructure as code (Terraform, Bicep, Pulumi, Kubernetes/Helm manifests, compose files). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.
- **INFO** `HOL-GAP` · holism-gap · Step 1
  Release configuration: no release configuration (release/deploy workflow, changelog, release tooling). An early-stage product (MVP) may defer this consciously; record that in an ADR and revisit once the product is validated.
  Remedy: Give infrastructure, code, testing, security, release, observability and documentation similar attention: add the missing piece at the smallest useful scale, or record in an ADR why it is consciously deferred and when to revisit.

---

Method: *Master Software Architecture: A Pragmatic Guide* by Maciej 'MJ' Jedrzejewski.
