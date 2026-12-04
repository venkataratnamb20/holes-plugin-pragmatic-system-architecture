# Security testing: CI scanning and penetration tests

The author ranks the penetration test as the one test type he would keep if he could keep
only one, followed by load tests. Weigh the worst cases: a data leak (compensation that can
reach millions) or an hour of downtime (halted transactions).

## Automated scanning from day one (shift left)

Run in CI on every change, alongside unit and integration tests:

| Area | Examples |
|---|---|
| Code (SAST) | CodeQL, Semgrep, Bandit, SonarQube |
| Dependencies (SCA) and updates | Dependabot, Renovate, Snyk, OWASP Dependency-Check, `npm audit`, `pip-audit` |
| Secrets | gitleaks, trufflehog, platform secret scanning |
| Infrastructure as code and images | Checkov, tfsec/Trivy, Kubescape, Hadolint |
| Running app (DAST) | OWASP ZAP baseline against staging |
| Monitoring | security alerts and audit logs in production |

The plugin's own scanner complements these:

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan security
```

Its findings and suppressions are explained by the `security-by-design` skill.

## Penetration testing

- **Who**: usually an external specialist firm. In-house security teams are rare, and
  outsiders probe in ways the builders do not expect. Give them what they ask for: a URL, and
  possibly API docs and test credentials.
- **When**: periodically (about once a year is usually enough), before entering a new market
  (new users, new attacker interest), and after changing hosting or cloud provider.
- **What they probe at least**: IDOR, DoS/DDoS exposure, malicious endpoint parameters (e.g.
  file paths), unencrypted sensitive data, sensitive data in logs, supply-chain attacks, XSS,
  SQL injection, infrastructure misconfiguration, exposed passwords — the Step 8 list.
- **Output**: a report graded by severity; the team owns remediation and a re-test.
- **Legacy or audit preparation**: run the automated scans first, fix the critical findings,
  then commission the external test.
- When the team also owns all infrastructure (Step 3), delegating audits and pentests to an
  external company is the book's advice.

## Signals the plan is missing (pitfalls)

- Scanners in CI but no pentest record; the last one older than 12 months.
- No re-test after a cloud or hosting migration (e.g. a Terraform provider switch in history).
- SAST treated as a substitute for a pentest.

## Security plan and pentest log (for `testing.md`)

| CI tools (code / deps / secrets / infra / monitoring) | Vendor | Scope given | Date | Findings by severity | Owner / status | Next due (≤ 12 months) | Event triggers |
|---|---|---|---|---|---|---|---|

Write the cadence in months into the `testing` block as `pentest_cadence_months` (12 unless a
regulation or contract demands more often).
