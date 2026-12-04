# Scenario transcript: review-modmonolith-py

## Prompt

```
/pragmatic-arch:review
```

Workspace: `/tmp/pa-runs/review-modmonolith-py`. Plugin root: `/home/claude/repo/plugins/pragmatic-arch`.

## Skill/command routing

- The prompt is a slash command: `/pragmatic-arch:review` with an empty `$ARGUMENTS`, so the mode is **default**. In that mode only the reviewers whose rows hold at least one HIGH or MEDIUM finding are launched.
- I followed `commands/review.md`. That file says to load skill `pragmatic-arch:architecture-journey`, so I read `skills/architecture-journey/SKILL.md`. I did not read any references: nothing in the flow required them.
- **Reviewer selection** used the table at `commands/review.md:22-28` and the findings in the JSON:
  - **Launched: `boundary-reviewer`.** It covers Step 4 MEDIUM `MOD-INTERNAL-IMPORT` and `DB-CROSS-MODULE-QUERY`, plus Step 7 MEDIUM `MOD-CYCLE` from the `modules` analyzer.
  - **Launched: `security-auditor`.** It covers Step 8 MEDIUM `SEC-SUPPLY-010`.
  - **Not launched: `release-reviewer`.** Step 5 has 0 findings.
  - **Not launched: `test-reviewer`.** Step 6 has 0 findings.
  - **Not launched: `evolution-reviewer`.** Steps 1 and 0 hold only LOW/INFO `HOL-GAP`. The only other Step 7 finding is LOW `MSG-OUTBOX-NO-CLEANUP`, which comes from `messaging` and so belongs to the boundary row.
- Agents cannot be spawned here. I read both agent files and the skills they preload (`deployment-strategy` and `security-by-design` SKILL.md), then played each role inline, one after the other, with that agent's allowed tools.
- Hooks were not simulated, as the brief allows.

## Steps

1. **Read** the brief-specified plugin files:
   - `commands/review.md`
   - `skills/architecture-journey/SKILL.md`
   - `.claude-plugin/plugin.json`
   - `hooks/hooks.json`
2. **Listed** the workspace files. It is not a git repository. Contents: `toolshed/{app,shared,catalog,loans,billing,notifications}`, `migrations/<module>/`, `tests/{unit,integration,e2e}`, `docs/adr/0001-0003`, `.github/workflows/ci.yml`, `pyproject.toml`, `README.md`.
3. **Ran `pa review`** (the only `pa review` run in this case):
   ```
   cd /tmp/pa-runs/review-modmonolith-py && export PRAGMATIC_ARCH_HOME=$(mktemp -d) && \
     sh /home/claude/repo/plugins/pragmatic-arch/scripts/pa review --path . --out docs/architecture/review
   ```
   - Exit code: **0**. Excerpt of the output:
     ```
     pa: wrote docs/architecture/review/architecture-review.md and docs/architecture/review/architecture-review.json
     | **All** |  | 0 | 4 | 5 | 8 | 17 |
     Stage 1 — Simplicity (confidence: medium)
     Next step: Step 1 — Understand architecture
     - history: skipped: needs a git repository
     ```
   - The run also wrote the cache file `$PRAGMATIC_ARCH_HOME/cache/<hash>/last-review.json`. That file is outside the workspace.
4. **Read** `docs/architecture/review/architecture-review.json`: `summary`, `journey`, `stage`, and `results[].findings[]`, including the `added` and `confidence` fields.
   - Journey: `opted_in: true` (because `docs/adr` exists with 3 ADRs), `progress 0/8`, Step 4 and Step 7 `partial`.
5. **Read** both agent definitions: `agents/boundary-reviewer.md` and `agents/security-auditor.md`.
6. **Read** the skills those agents preload: `skills/deployment-strategy/SKILL.md` and `skills/security-by-design/SKILL.md`.
7. **Read** `skills/security-by-design/references/supply-chain.md`. The skill's "Read when…" points there for dependency findings.
8. **[agent: boundary-reviewer — simulated inline]** Allowed tools: Read, Grep, Glob, Bash (pa launcher and read-only git only).
   - **Read:**
     - `README.md`, `pyproject.toml`, `docs/adr/0001..0003`
     - `toolshed/app.py`, `toolshed/shared/{db,events}.py`
     - every file under `toolshed/{catalog,loans,billing,notifications}`
     - all `migrations/*/*.sql`
     - `tests/conftest.py`, `tests/integration/test_loans_api.py`
   - **Grep:**
     - `import|def test` across `tests/` (looked for an architecture test; found none)
     - `pragmatic-arch (domain|environment|deployment)` in `docs/` (found none, so `pa decide deployment --from-docs` was not applicable)
   - **`pa` calls:** none. History is unavailable without git, and the review JSON already holds everything the agent needs.
   - **Output** (389 words excluding table pipes, so within the 400-word limit):
    > ## Summary
    > Four business modules (inferred from `toolshed/*`, matching README.md:11-16; no `.pragmatic-arch.json`), one deployable, schema per module: the cut and ADR-0002/0003 are right, but code breaks them three times and nothing enforces them. 3/3 MEDIUM scan findings confirmed, 1 INFO partly refuted. Distribution: 0 of 6 factors with evidence (3 volunteers, ~600 members, 40-60 loans/day, ADR-0001:9-10; no git, so MS3 unknown) → single unit; extraction candidates: none.
    > 
    > ## Findings
    > | # | Severity | Step | Evidence (file:line or number) | Problem | Book-grounded remedy |
    > |---|---|---|---|---|---|
    > | 1 | medium | 4 | scan MOD-INTERNAL-IMPORT `billing/infrastructure/tool_rates.py:10,15` | Billing uses catalog's private repository; breaks ADR-0002 rule 2. Manual: fee read at return (`billing/api.py:61`), so a fee change re-prices open loans. | Call `CatalogApi.get_tool` (`catalog/api.py:41`), wired in `app.py:50`; or carry the fee in loan events (ask the user). |
    > | 2 | medium | 4 | scan DB-CROSS-MODULE-QUERY `loans/infrastructure/repository.py:77` | Loans joins `catalog.tools`; breaks ADR-0003 "no cross-schema joins". | Return tool ids; resolve names via the catalog facade in `LoansApi.overdue` (`loans/api.py:110`). |
    > | 3 | medium | 7 | scan MOD-CYCLE (plugin default) `loans/api.py:9,73` ↔ `billing/api.py:19-20` | Cycle {billing, loans}: loans asks billing for unpaid invoices; ADR-0002 rule 3 allows only billing → loans. | Invert: loans owns a member-standing port; `app.py:51` injects billing's facade (style of `billing/domain/pricing.py:12`). |
    > | 4 | medium | 4 | manual: ADR-0001:23-24; no boundary test in `tests/` or `pyproject.toml` | Boundaries "protected by review"; rows 1-3 got through. | Architecture test in CI: stdlib-`ast` pytest (no new dependency) for api/events-only imports, the DAG, own-schema SQL. |
    > | 5 | low | 7 | scan MSG-OUTBOX-NO-CLEANUP `migrations/notifications/0001_create_outbox.sql:8`; 60 × 2 mails = 120 rows/day ≈ 43,800/year | Sent mail never deleted: harmless for SQLite, but member mail kept forever. | Periodic delete past a retention the user sets. |
    > | 6 | info | 4 | scan MSG-DUAL-WRITE ×4, e.g. `loans/api.py:94`, `catalog/api.py:65`; MSG-NO-IDEMPOTENCY refuted for billing (`billing/api.py:54-56`, UNIQUE `migrations/billing/0001_create_invoices.sql:5`) | Publish-after-commit matches ADR-0002 rule 4. Costliest loss: LoanReturned → invoice; dead letters are in memory (`shared/events.py:31`). Notification handlers may duplicate a mail. | Fine at Stage 1. Revisit trigger: a returned loan without an invoice → per-module outbox. |
    > 
    > ## Recommended next step (smallest one)
    > Add the boundary test (row 4) with rows 1-3 as a shrinking allow-list; fix row 2 first.
    > 
    > ## ADR candidates (title + one-line decision)
    > - Guard module boundaries with an architecture test — ADR-0002/0003 rules fail the build.
    > - Loans checks member standing through a port implemented by billing — rejected: an event-fed balance copy in loans.
    > - Charge a loan at the fee in force when it starts (if the user confirms) — billing stops reading catalog.
9. **[agent: security-auditor — simulated inline]** Allowed tools: Read, Grep, Glob, Bash (pa launcher and read-only git only).
   - **Read:**
     - `.github/workflows/ci.yml`, `pyproject.toml`
     - `toolshed/notifications/{api,templates}.py`, `toolshed/notifications/infrastructure/{smtp,outbox}.py`, `toolshed/shared/{db,events}.py`
     - all repositories, checking SQL parameterisation
   - **Grep:** routes, HTML sinks and anonymous decorators. None exist: the repo has no web layer.
   - **Read (stdlib)** to verify the TLS default:
     - `/usr/local/lib/python3.13/smtplib.py:792`: `context = ssl._create_stdlib_context()`
     - `/usr/local/lib/python3.13/ssl.py:817`: `_create_stdlib_context = _create_unverified_context`
     - `/usr/local/lib/python3.13/email/policy.py:146`: header values with CR/LF are rejected
   - **Simulator note (honesty):** I also ran a 3-line `python3 -I` check outside the agent role to confirm the header-injection behaviour. The agent itself would rely on the Read of `email/policy.py:146`, because its Bash is restricted to `pa` and git.
   - **Output** (396 words excluding table pipes):
    > ## Summary
    > Small surface: no HTTP routes, HTML or stored passwords in the repo, and zero runtime dependencies (`pyproject.toml:6`); one real code issue (SMTP TLS unverified) plus CI hygiene, and the scanner's MEDIUM on Dependabot drops to LOW. Manual checks: 2 confirmed (TLS, token scope), 5 refuted (IDOR: no routes; XSS: plain-text mail `smtp.py:41`; SQLi: all parameterised, identifiers from constants `shared/db.py:13`; mail-header injection: stdlib rejects CR/LF `email/policy.py:146`; sensitive data in logs: member id only `notifications/api.py:46,51`), 2 unclear (how volunteers reach the app; disk/backup encryption of member e-mails, ADR-0003:9).
    > 
    > ## Findings
    > | # | Severity | Step | Evidence (file:line or number) | Problem | Book-grounded remedy |
    > |---|---|---|---|---|---|
    > | 1 | medium | 8 | manual: `notifications/infrastructure/smtp.py:43-45`; stdlib `smtplib.py:792` → `ssl.py:817` unverified context; security-other, CWE-295 (plugin addition) | Scenario: someone on the path to the relay presents any certificate, reads the SMTP login (redacted) and member mail, then phishes members as the library. Why: `starttls()` without a context skips certificate checks. | Prevent: `starttls(context=ssl.create_default_context())` plus a test. Misconception: "STARTTLS means the server is authenticated." |
    > | 2 | low | 8 | scan SEC-SUPPLY-010 confirmed, lowered from medium: no `.github/dependabot.yml`; `pyproject.toml:9`; `ci.yml:12-13` | Scenario: a vulnerable pytest or hijacked action runs in CI unnoticed. Why: nobody watches the two ecosystems present (evidence lists pip, misses github-actions). | Prevent: Dependabot for pip and github-actions, each PR reviewed. Misconception: "No runtime dependencies, no supply chain." |
    > | 3 | low | 8 | scan SEC-SUPPLY-002 confirmed (plugin default): `ci.yml:12-13` | Scenario: a moved tag swaps action code. Why: tags are mutable. | Prevent: pin commit SHAs, tag as comment. Misconception: "A version tag never changes." |
    > | 4 | low | 8 | manual: `ci.yml:1-9` has no `permissions:` key; infra-misconfiguration | Scenario: a compromised step pushes with a write-scoped token. Why: scope falls back to repository defaults, invisible here. | Prevent: `permissions: contents: read`. Misconception: "Provider defaults are safe." |
    > | 5 | low | 8 | scan SEC-OTHER-014 + SEC-SUPPLY-015 (plugin default) confirmed: `ci.yml:16-21`; duplicates HOL-GAP security tooling | Scenario: a committed SMTP password merges unnoticed. Why: CI runs tests only. | Prevent: secret scanning and SAST failing on new high findings; SCA once runtime deps exist. Misconception: "Too small for scanners." |
    > 
    > ## Recommended next step (smallest one)
    > Fix row 1 (one line plus a test), then add `dependabot.yml` and SHA pins in one PR.
    > 
    > ## ADR candidates (title + one-line decision)
    > - Dependency and CI-action update policy — Dependabot for pip and github-actions, SHA-pinned actions, every update reviewed.
    > - Security scanning in CI — secret scan and SAST break the build on new high findings; pentest cadence set once the app's public surface is known.
10. **Consolidation (main thread)**
    - Merged both tables with the report and de-duplicated by file:line.
      - The `HOL-GAP` security-tooling item was merged with `SEC-OTHER-014`/`SEC-SUPPLY-015`.
      - `SEC-SUPPLY-010` (no location) was merged with the manual token-scope check under one CI PR.
    - Dropped refuted findings: `MSG-NO-IDEMPOTENCY` for billing. Recalibrated `SEC-SUPPLY-010` from MEDIUM to LOW.
    - Fitted every remedy to Stage 1: no broker, no outbox, no service split.
    - Labelled plugin defaults (`added: true`): `MOD-CYCLE`, `SEC-SUPPLY-002`, `SEC-SUPPLY-015`, and the stage tie-break.

**Files written in the workspace:** none by me. `pa review` wrote two files, both copied under `files/`:
- `docs/architecture/review/architecture-review.md`
- `docs/architecture/review/architecture-review.json`

The command is read-only apart from the report directory, so I did not write any ADR or artifact.

## Final response

### Architecture review: Toolshed

`pa review` ran once (exit 0) and wrote `docs/architecture/review/architecture-review.md` and `.json`. It found 17 findings: 0 high, 4 medium, 5 low, 8 info. I ran the two reviewers whose steps had MEDIUM findings: **boundary-reviewer** (Steps 4/7) and **security-auditor** (Step 8). The release, test and evolution reviewers had no HIGH or MEDIUM findings in their steps, so I didn't run them.

#### Summary
- **Stage 1 (Simplicity), confidence medium.** You have one deployable, four business modules behind `api.py`/`events.py` facades, one schema per module, an in-process event bus, and ADR-0001 to ADR-0003. That is already the book's Stage-1 shape, and the over-engineering score is 0. Confidence is only medium for two reasons:
  - The verdict rests on repository proxies alone. Team size, RPS trend and the other stage questions are unanswered.
  - There is no git history, so the history analyzer was skipped and module churn is unknown.
- **Top risks**
  1. **The module rules in ADR-0002/0003 are broken in three places, and only code review guards them** (ADR-0001:23-24).
  2. **Outbound SMTP doesn't verify the server certificate** (`notifications/infrastructure/smtp.py:43`). Someone on the network path could read the SMTP login and member e-mail.
  3. **The CI supply chain has gaps:** no Dependabot, actions pinned by tag, the token uses the default scope, and there is no secret scanning.
- **Splitting into services is not a risk worth acting on.** 0 of the 6 factors are present, and the book's rule needs at least 2. The facts: 3 volunteers, about 600 members, 40-60 loans a day (ADR-0001:9-10). Stay one deployable, with no broker and no outbox yet.

#### Prioritised plan

**Fix now**
| # | Item | Evidence | Book-grounded remedy | Smallest step | Step |
|---|---|---|---|---|---|
| 1 | Make the boundary rules executable | ADR-0001:23-24 ("protected by review"); no boundary test in `tests/`; items 3, 4 and 5 below got through | Modules hide their internals; guard the boundaries with an architecture test | Add one pytest using stdlib `ast` (no new dependency). It checks three rules: other modules are imported only through `api`/`events`, dependencies follow the ADR-0002 DAG, and each module's SQL names only its own schema. Start with the current violations as an allow-list that may only shrink. | 4 / 7 |
| 2 | Verify TLS on outbound mail | `smtp.py:43-45`: `starttls()` with no context uses the stdlib's unverified context (`smtplib.py:792` → `ssl.py:817`); CWE-295 | Encrypt data in transit, and don't trust defaults | `smtp.starttls(context=ssl.create_default_context())`, plus a test with a fake SMTP server | 8 |
| 3 | Remove the cross-schema join | `loans/infrastructure/repository.py:77` `JOIN catalog.tools`, which breaks ADR-0003 | A module never reads another module's data; it calls the owner's facade | `overdue()` returns tool ids, and `LoansApi.overdue` (`loans/api.py:110`) looks up names with `CatalogApi.get_tool`. That is at most 60 rows a day. | 4 |
| 4 | Break the billing ↔ loans cycle (plugin-default rule) | `loans/api.py:9,73` calls `has_outstanding_balance`; `billing/api.py:19-20` imports loans. ADR-0002 rule 3 allows only billing → loans | Invert the weakest edge | Loans declares a small member-standing `Protocol` and `app.py:51` passes billing's facade into it. This is the same port style as `billing/domain/pricing.py:12`, and the test fixtures keep working unchanged. | 7 |

**Next**
| # | Item | Evidence | Book-grounded remedy | Smallest step | Step |
|---|---|---|---|---|---|
| 5 | Billing reads catalog's private repository | `billing/infrastructure/tool_rates.py:10,15` (MOD-INTERNAL-IMPORT). The fee is read when the tool comes back (`billing/api.py:61`), so changing a fee re-prices loans that are still open. | Go through the public facade only | First answer which fee applies (see questions below). Then either wrap `CatalogApi.get_tool` and wire it in `app.py:50`, or carry the fee from `ensure_lendable` (`loans/api.py:68`) in the loan events. | 4 |
| 6 | Supply-chain hygiene in CI | No `.github/dependabot.yml` (SEC-SUPPLY-010, lowered from MEDIUM to LOW because `pyproject.toml:6` has zero runtime dependencies); `ci.yml:12-13` pins actions by tag (SEC-SUPPLY-002, plugin default); `ci.yml` has no `permissions:` key | Automate updates and review them; distrust defaults | One PR: Dependabot for **pip and github-actions**, actions pinned to commit SHAs, and `permissions: contents: read` | 8 |
| 7 | Fill in the method's missing steps | Journey 0/8. Next step is Step 1. Step 4 is partial: ADR-0001 exists, but there is no `deployment` block | Brownfield: back-fill the drivers and numbers from evidence before you document Steps 4-8 | Run `/pragmatic-arch:drivers`, then answer the six stage questions (`pa stage --answers`). After that, `/pragmatic-arch:deployment` turns ADR-0001 into `deployment.md` with revisit triggers. | 1, 3, 4 |

**Later**
| # | Item | Evidence | Book-grounded remedy | Smallest step | Step |
|---|---|---|---|---|---|
| 8 | The e-mail outbox is never cleaned up | `migrations/notifications/0001_create_outbox.sql:8`. 60 loans × 2 mails = 120 rows a day, about 43,800 a year. That size is harmless; the real issue is that member mail is kept forever. | Housekeeping job | Monthly delete of sent rows older than a retention period you choose | 7 |
| 9 | No scanners in CI | `ci.yml:16-21` (SEC-OTHER-014; SEC-SUPPLY-015 is a plugin default) | Security tooling in CI from day one | Add secret scanning and SAST that fail on new high findings. Add SCA once runtime dependencies exist. | 8 |
| 10 | Durable events and the infrastructure gaps | 4 × MSG-DUAL-WRITE (e.g. `loans/api.py:94`). Dead letters live only in memory (`shared/events.py:31`). There is no IaC, monitoring or release config (HOL-GAP, info). | In-memory bus is fine at Stage 1; record deferrals consciously | Revisit trigger: if a returned loan is ever found without an invoice, add the per-module outbox that ADR-0002 already anticipates. Record in one ADR that IaC, monitoring and release automation are deferred, with revisit dates. | 4 / 7 |

**What I dropped or changed from the report, and why**
- **MSG-NO-IDEMPOTENCY at `billing/handlers.py:15`: refuted.** Invoicing is idempotent: `billing/api.py:54-56` checks for an existing invoice, and `migrations/billing/0001_create_invoices.sql:5` has `UNIQUE (loan_id)`. Only the notification handlers could send a duplicate e-mail, and that costs little.
- **SEC-SUPPLY-010: lowered from MEDIUM to LOW.** The runtime has no third-party packages. The real exposure is GitHub Actions, which the finding's evidence ("ecosystems: pip") misses.
- **HOL-GAP "security tooling": merged into item 9.** It duplicates the security findings.
- **MSG-DUAL-WRITE ×4: kept as info, no action.** Publishing after the commit is exactly what ADR-0002 rule 4 decided.
- **Plugin defaults, not book rules:** the MOD-CYCLE threshold, SEC-SUPPLY-002, SEC-SUPPLY-015 and the stage tie-break rule.

#### ADR drafts
Record each with `/pragmatic-arch:adr new "[title]"`. They continue the numbering in `docs/adr/`.
1. **Guard module boundaries with an architecture test in CI.** A stdlib pytest fails the build on imports outside `api`/`events`, on edges outside the ADR-0002 DAG, and on SQL outside a module's own schema.
2. **Loans checks member standing through a port implemented by billing.** Loans owns the interface and the composition root wires billing's facade into it. Rejected alternative: an event-fed copy of balances inside loans.
3. **Dependency and CI-action update policy.** Dependabot covers pip and github-actions, actions are pinned to SHAs, and every update PR is reviewed.
4. **Security scanning in CI.** Secret scanning and SAST break the build on new high findings. The pentest cadence is set once the app's public surface is known.
5. **Charge a loan at the fee in force when it starts.** Only if you confirm. The fee travels in the loan events and billing stops reading catalog.

#### Questions that change the plan
- Should a running loan be charged at the fee in force when it started, or when it is returned?
- How long should sent e-mails be kept?
- How do volunteers reach the app? Is there a web UI or an endpoint that isn't in this repo?
- Are the VM disk and the nightly backups encrypted? Member e-mail addresses live in `notifications.recipients`.

**Single next step:** add the boundary test (item 1), with the three current violations as a shrinking allow-list. Then record it with `/pragmatic-arch:adr new "Guard module boundaries with an architecture test in CI"`.

## Plugin defects observed

Ordered by impact.

1. **The security scanner misses unverified STARTTLS (false negative, CWE-295).**
   - Where: `scripts/pragmatic_arch/analyzers/security/rules.py:1525-1531`.
   - What happens: the TLS rule only looks for explicit opt-outs (`verify=False`, `_create_unverified_context`, `CERT_NONE`, …). It misses the stdlib clients whose *default* is unverified: `smtplib.SMTP.starttls()`, `SMTP_SSL()`, `imaplib`/`poplib`/`ftplib` `starttls()`/`*_SSL()` called without `context=`. This project has exactly that bug at `toolshed/notifications/infrastructure/smtp.py:43`, and only the manual check found it.
   - Fix: add a Python AST rule. Flag calls to `starttls(` or `SMTP_SSL(` (and their IMAP/POP3/FTP equivalents) that have no `context` keyword.
2. **SEC-SUPPLY-010 is mis-calibrated.**
   - Where: `scripts/pragmatic_arch/analyzers/security/posture.py:240-277`.
   - What happens: the finding is MEDIUM with evidence `ecosystems: pip`, yet `pyproject.toml` declares `dependencies = []`; the only package is pytest in a test extra. `_ecosystems()` never counts `github-actions`, even though `.github/workflows/*.yml` uses third-party actions. That is the real exposure here, and Dependabot covers it.
   - Fix:
     - Detect the github-actions ecosystem from `uses:` lines.
     - Scale severity by runtime dependency count (zero runtime deps should be LOW).
     - List every ecosystem in the evidence.
3. **Supply-chain remedies don't match their findings.**
   - Where: `scripts/pragmatic_arch/analyzers/security/rules.py:128-134`, one `Guide` per category.
   - What happens: `SEC-SUPPLY-002` (pin actions to a SHA) and `SEC-SUPPLY-015` (no SCA step) both print the generic "Automate dependency updates (e.g. Dependabot)…" remedy. Neither finding is about Dependabot.
   - Fix: give each rule its own remedy:
     - `SEC-SUPPLY-002`: "pin to a commit SHA, tag in a comment"
     - `SEC-SUPPLY-015`: "add pip-audit/osv-scanner"
4. **MSG-NO-IDEMPOTENCY is a false positive for an idempotent handler.**
   - Where: `scripts/pragmatic_arch/analyzers/messaging.py:1387` and following.
   - What happens: it flags `toolshed/billing/handlers.py:15`. The subscribed callable `BillingApi.invoice_returned_loan` checks for an existing invoice (`billing/api.py:54-56`), and the table has `UNIQUE (loan_id)`. The analyzer looks only at the file that calls `subscribe`.
   - Fix: resolve the subscribed callable to its definition. Treat a lookup-by-message-key plus a UNIQUE constraint on that key as an idempotency guard.
5. **Stale advice when a decision log already exists.**
   - Where: `scripts/pragmatic_arch/stage.py:1678`.
   - What happens: the Stage-1 next action always says "Record each decision in the decision log (`pa adr init` once, then `pa adr new`)", even when `journey.decision_log.exists` is true with 3 ADRs. The repo here already has `docs/adr/0001-0003`.
   - Fix: when a log exists, omit `adr init` and say "continue the log in `docs/adr/` (next number 0004)".
6. **Holism duplicates security findings.**
   - Where: `scripts/pragmatic_arch/analyzers/holism.py:54,123,688`.
   - What happens: `HOL-GAP` "Security tooling" repeats `SEC-SUPPLY-010` and `SEC-OTHER-014` in the same report and makes the top-10 list. That is noise, and the main thread has to merge it by hand.
   - Fix: skip `security_tooling` when the security analyzer ran and already reported posture findings, or fold it into a cross-reference.
7. **"(plugin default)" on `MOD-CYCLE` is ambiguous.**
   - Where: `scripts/pragmatic_arch/analyzers/modules.py:91`; the finding has `added: true`.
   - What happens: the label is printed after the whole message, so a reader can't tell whether "cycles are bad" or only the "cheapest edge to invert" heuristic is the plugin's addition. The agents must then label the whole finding a plugin default, which undersells a rule the project's own ADR-0002 states.
   - Fix: attach the label only to the heuristic clause.
8. **The stage signal mislabels zero deployables.**
   - Where: `scripts/pragmatic_arch/stage.py:858-859`.
   - What happens: `deployables <= 1` yields evidence "single deployment unit" even when the deployment analyzer found **0** deployables (no Dockerfile or manifest).
   - Fix: say "no deployable manifest found; assuming one unit".
9. **Conflicting instruction between the command and the skill it loads.**
   - Where: `commands/review.md:12-19` loads `architecture-journey`, whose hard rule 1 (`skills/architecture-journey/SKILL.md:14`) is "Run `pa journey` first".
   - What happens: the command says to run `pa review` exactly once and is silent on `pa journey`. I relied on the `journey` object inside the review JSON, but a careful model could run `pa journey` as well.
   - Fix: add to `review.md` §1: "the JSON's `journey` replaces `pa journey`; do not run it separately".
10. **The agents' guardrails heading says 12 principles but lists 10.**
    - Where: `agents/boundary-reviewer.md:100-111` and `agents/security-auditor.md:96-107`; the other agents probably have the same issue.
    - Fix: say "condensed to 10", or list all 12.
11. **The output budget is too tight for the schema.**
    - Where: `commands/review.md:33` ("≤ 400 words") against `agents/boundary-reviewer.md:86-98`.
    - What happens: the schema asks for up to 8 rows × 6 columns with path:line, problem, remedy, a summary with six-factor scoring, a next step and ADR candidates. Hitting 400 words forced me to merge rows and strip remedies to fragments; my first draft was 479 words.
    - Fix: either raise the cap to about 550 words or drop rows to 6. Also state whether table pipes count.
12. **The main reply has no length budget.**
    - Where: `commands/review.md:39-42`.
    - What happens: three bands, each item with evidence, remedy, smallest step and book step, plus ADR drafts, a "dropped and why" list and plugin-default labels. Even after consolidating, my reply is about 1,300 words.
    - Fix: cap it (for example, at most 4 items per band and ≤ 600 words), and point to `architecture-review.md` for the rest.
13. **Journey penalises an existing deployment ADR.**
    - Where: the journey logic in the review JSON.
    - What happens: Step 4 is `partial` ("no `pragmatic-arch deployment` block") even though `docs/adr/0001-modular-monolith.md` records the deployment decision. The only remedy is writing a `deployment.md` that duplicates ADR-0001.
    - Fix: accept a `pragmatic-arch deployment` block inside an ADR, or have `/pragmatic-arch:deployment` offer a "derive from ADR" path.
14. **`allowed-tools` doesn't include the agent tool.**
    - Where: `commands/review.md:4` (`Read, Grep, Glob, Bash(sh … pa *)`).
    - What happens: the command must launch up to five agents, but the agent/Task tool isn't listed. Depending on the host's permission mode, that could prompt or block the agent launch. I'm not certain how strictly the host enforces this.
    - Fix: add `Agent` (or `Task`) to the list.
15. **Stage questions ignore context.** The missing answers include `infra_cost_pct_revenue` and `hottest_module_traffic_share` for a volunteer, non-profit back-office. Fix: allow "n/a" in the answers file, or explain how to answer for non-revenue systems.
16. **Minor: the history analyzer.** It reports "skipped: needs a git repository", which is correct. But the stage confidence stays "medium" without saying that git history is missing. Fix: lower confidence one notch, or add a warning line in `stage.warnings`.
