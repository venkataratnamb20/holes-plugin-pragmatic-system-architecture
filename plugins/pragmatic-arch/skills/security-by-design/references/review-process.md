# Security review process, release pipeline, pentest cadence, `security.md`

## Root causes the book names

Feature pressure (MVP speed, then feedback-driven feature work), missing skills, small
teams owning code, infrastructure, security and observability at once, and treating some
areas as second-class: public endpoints, logs, default configs, internal users.

## Reviewing an existing system

Book order for legacy systems: **automated scan → fix the critical issues → external
penetration test.** Expanded (ordering of the middle steps is a plugin addition):

1. Run automated scans: `scan security` (SAST-style rules, posture, secrets) plus the
   team's own SCA and IaC tools if present.
2. Triage results by category; confirm every medium/low-confidence finding in the code.
3. Fix the critical issues first (exposed secrets → rotate; injection; public storage; open
   management ports; plaintext passwords).
4. Map the access-control model: every endpoint with an ID parameter and where its
   per-resource check lives.
5. Inventory public endpoints and gate them (API key, rate limit).
6. Classify sensitive data; verify encryption at rest and absence from logs.
7. Verify CI gates: dependency automation, IaC analyzer, both blocking.
8. Book an external penetration test.
9. Write the findings in four parts and propose ADRs.

## Security in the release pipeline

Security tooling belongs in the first pipeline, not after the MVP (Steps 5–6 cross-ref):

| Stage | Tool type | Blocking? |
|---|---|---|
| Every pull request | static analysis (SAST) | yes for high severity |
| Every pull request | dependency audit (SCA) + update automation PRs | yes for known critical vulnerabilities |
| Every pull request touching IaC | IaC analyzer | **yes** (book: it must break the build) |
| Every push | secret scanning | yes |
| Every build | `pa scan security --fail-on high` with the committed baseline | yes |
| Periodic | penetration test (external) | — |

Wire the plugin scanner as:

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan security --path . --fail-on high --baseline use
```

Check that nothing makes scanners non-blocking (`continue-on-error`, `soft_fail`, `|| true`).
Record the pipeline security gates in the release ADR (the `release-strategy` skill).

## Penetration test cadence

- About **once a year**, **before entering a new market**, and **after changing cloud or
  hosting provider** (Step 6).
- Often outsourced; small teams should delegate audits and pentests to external firms.
- Tools do not replace pentests, and pentests do not replace tools.
- Record the cadence in the `testing` block (`pentest_cadence_months`) of
  `docs/architecture/testing.md`; this skill reads it.

## Keeping the team sharp

- Share vulnerability knowledge across the team (a carousel topic, a guideline document in
  the repo); avoid knowledge locked in one head.
- Never let security become second-class under delivery pressure; a found vulnerability is
  raised immediately, not parked for the retrospective.
- Every new log line, public endpoint and infra change gets a second reviewer.

## `docs/architecture/security.md` template

````markdown
# Security posture

Last review: YYYY-MM-DD · Scanner: pa vX (baseline: N accepted) · Last pentest: YYYY-MM ·
Pentest cadence: every N months (from the testing block)

## Scorecard (plugin addition)
| # | Issue | Status (pass/warn/fail/unknown) | Evidence |
|---|---|---|---|
| 1 | IDOR | | |
| 2 | DoS/DDoS exposure | | |
| 3 | Unnecessary public endpoints | | |
| 4 | File path as parameter | | |
| 5 | Unencrypted sensitive data | | |
| 6 | Sensitive data in logs | | |
| 7 | Supply chain | | |
| 8 | XSS | | |
| 9 | SQL injection | | |
| 10 | Infra misconfiguration | | |
| 11 | Password storage | | |
| + | Secret leakage (plugin) | | |

## Findings
### SEC-1 <title>
- Category / rule: <category> / <RULE-ID> · Severity: high · Confidence: high
- Location: path/to/file.py:42 · Evidence: <redacted snippet>
- **Scenario**: how an attacker uses it here.
- **Why it happens**: the root cause in this codebase.
- **Prevention**: the fix (book remedy, adapted).
- **Misconception**: the belief that let it in.
- Status: open | accepted (reason, ADR) | fixed (commit) · Owner: <team>

## Sensitive-data inventory
## Public-endpoint register
## DoS and cost guardrails
## Dependency policy
## Infra security baseline
## ADRs
````

Section templates: sensitive-data inventory in `data-protection.md`; public-endpoint
register in `access-control.md`; DoS/cost guardrails in `availability.md`; dependency policy
in `supply-chain.md`; infra baseline in `infrastructure-and-secrets.md`.

## ADR candidates (book-aligned)

- "Delegate authentication to an identity provider"
- "Rate limiting at the gateway; edge protection in front of public routes"
- "Field-level encryption through ORM converters"
- "IaC analyzer gates the build"
- "Security scanning in every pull request"
