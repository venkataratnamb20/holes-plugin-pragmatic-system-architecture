# Security posture: YardLink

Last review: 2026-12-04 (design review, no code yet) · Scanner: `pa scan security holism`
(0 security findings, 6 INFO holism gaps: no CI, tests, IaC, monitoring, security tooling or
release configuration yet; all are planned below and in `release.md`) · Last pentest: none ·
Pentest cadence: every 12 months, first one in week ~24 before the fair (`testing.md` block).

Greenfield: the findings below are **design risks** derived from the drivers and the context
map, each in the book's four parts, to be checked again with `pa scan security` and an
external penetration test once code exists. Core contexts first: booking, inspection,
telematics, delivery; then billing and payments (money).

## Scorecard (plugin addition)

| # | Issue | Status | Evidence |
|---|---|---|---|
| 1 | IDOR | designed, unverified | multi-company marketplace: SEC-1 |
| 2 | DoS/DDoS exposure | designed, unverified | Monday peak, public app API: SEC-4 |
| 3 | Unnecessary public endpoints | designed | register below; back-office off the internet: SEC-3 |
| 4 | File path as parameter | designed | photos and documents by id + pre-signed URL: SEC-2 |
| 5 | Unencrypted sensitive data | designed | RDS, S3 (SSE-KMS), device storage encrypted: SEC-5 |
| 6 | Sensitive data in logs | designed, unverified | log filter + review: SEC-6 |
| 7 | Supply chain | planned | Renovate or Dependabot, lockfiles, SCA in CI |
| 8 | XSS | designed | Django auto-escaping in the back-office; supplier text is untrusted |
| 9 | SQL injection | designed | ORM; the few raw queries (outbox claim, partitions) parameterised |
| 10 | Infra misconfiguration | planned | Terraform + IaC analyzer breaking the build: SEC-7 |
| 11 | Password storage | designed | Django auth with Argon2 (per-user salt); MFA for back-office and fleet managers |
| + | Secret leakage (plugin) | planned | AWS Secrets Manager, secret scanning in CI, plugin pre-write hook |

## Findings (design risks)

### SEC-1 One company reads another company's bookings, invoices or driver locations
- Category: `idor` · Severity: high · Confidence: design risk
- **Scenario**: a foreman of contractor A changes a booking or invoice id in an API call and
  receives contractor B's invoice, inspection photos or the live location of B's driver.
- **Why it happens**: every resource here belongs to two or three companies (customer,
  supplier, haulier) and five roles; a view that only checks "logged in" leaks across
  companies.
- **Prevention**: one authorization function per module (`can_view(user, booking)`) that every
  query uses; querysets always scoped by the caller's company memberships; cross-company
  tests for each endpoint with an id in CI; the pentest scope names it.
- **Misconception**: "UUIDs cannot be guessed, so nobody will find the other ids." Ids leak
  through SMS links, screenshots and shared devices; ids are not access control.
- Status: open (design) · Owner: backend lead

### SEC-2 Inspection photos or contracts fetched by path or public URL
- Category: `path-traversal` · Severity: high · Confidence: design risk
- **Scenario**: a download endpoint takes a file path or S3 key, or a bucket is public; an
  attacker lists or downloads every contract and photo.
- **Why it happens**: serving files "simply" from a key in a query parameter.
- **Prevention**: buckets private with public access blocked (ADR 0006); downloads by
  document id, authorized with SEC-1's check, answered with a pre-signed URL valid for a few
  minutes; upload URLs pre-signed per photo with a size limit of 2.5 MB.
- **Misconception**: "The key is random, so the URL is private."
- Status: open (design) · Owner: backend lead

### SEC-3 The ops back-office and admin are reachable from the internet
- Category: `unnecessary-public-endpoint` · Severity: high · Confidence: design risk
- **Scenario**: credential stuffing against `/admin` gives an attacker every company,
  booking and driver (FR-12).
- **Why it happens**: Django admin is mounted on the public load balancer by default.
- **Prevention**: back-office on a separate host name reachable only through the company VPN
  or an identity-aware proxy, with MFA; audit log of back-office reads of personal data.
  Provider webhooks (PayRail, InkPoint) are the only unauthenticated public routes: signature
  verified, rate limited, idempotent.
- **Misconception**: "Only our four ops people know the admin URL."
- Status: open (design) · Owner: CTO

### SEC-4 Monday-morning outage or cost explosion from abusive traffic
- Category: `dos-exposure` · Severity: medium · Confidence: design risk
- **Scenario**: a scraper or a buggy app release floods search at 06:00; autoscaling follows it
  without a cap and the bill grows while real foremen time out.
- **Why it happens**: public API, generous autoscaling, no per-user limits.
- **Prevention**: AWS WAF rate-based rules on the load balancer plus per-user throttling in
  the API; autoscaling capped at 10 web tasks (above the 6 needed for the year-1 3x check);
  budget alerts at 50 / 80 / 100 % of EUR 6,000; alarms on 5xx rate and p95 latency.
- **Misconception**: "We are too small to be attacked." Scrapers of competitors' prices are
  the likely attacker in a marketplace.
- Status: open (design) · Owner: DevOps

### SEC-5 Personal and confidential data stored in clear or kept too long
- Category: `unencrypted-sensitive-data` · Severity: medium · Confidence: design risk
- **Scenario**: a leaked database snapshot or a lost driver phone exposes names, phone
  numbers, live locations (GDPR, BC-5) and companies' credit limits.
- **Why it happens**: defaults left as they are; location history kept "in case".
- **Prevention**: encryption at rest for RDS, snapshots and S3 (KMS); photos queued on the
  phone in the app's encrypted storage; driver locations stored only during a delivery job
  and deleted after the dispute window; from KreditKompass keep the decision and limit, not
  the full report; data-processing agreements with all six providers.
- **Misconception**: "Disk encryption in the cloud covers everything." It does not cover
  exports, logs or the phone.
- Status: open (design) · Owner: CTO

### SEC-6 Phone numbers, locations or payment tokens in logs
- Category: `sensitive-data-in-logs` · Severity: medium · Confidence: design risk
- **Scenario**: provider request/response logging writes phone numbers (TextPort), GPS
  positions (FleetBridge) and payment references (PayRail) into CloudWatch, readable by
  everyone with log access, kept forever.
- **Why it happens**: debug logging of whole HTTP payloads while integrating six providers
  under deadline pressure.
- **Prevention**: structured logging with a field deny-list filter in the building blocks;
  never log provider payloads in full; log retention 90 days; a second reviewer for new log
  lines in adapters.
- **Misconception**: "Logs are internal."
- Status: open (design) · Owner: backend lead

### SEC-7 Cloud misconfiguration by hand under deadline pressure
- Category: `infra-misconfiguration` · Severity: medium · Confidence: design risk
- **Scenario**: a security group or bucket policy opened "temporarily" in the console before
  the fair stays open.
- **Why it happens**: 0.4 FTE DevOps, console changes, no review.
- **Prevention**: everything in Terraform; an IaC analyzer (Checkov or tfsec) that breaks the
  build; console access read-only by default; AWS Config / Security Hub basic rules on.
- **Misconception**: "Managed services are secure by default."
- Status: open (design) · Owner: DevOps

## Sensitive-data inventory

| Data | Where | Classification | Protection |
|---|---|---|---|
| Names, phone numbers of foremen and drivers | accounts, notifications | personal (GDPR) | RDS encryption, not in logs |
| Live driver and machine locations | telematics, delivery | personal for drivers (GDPR) | only during jobs, deleted after the dispute window |
| Credit limits and decisions | accounts | confidential | keep decision only; role-restricted |
| Contracts, invoices | S3 `evidence-documents` | confidential, 10-year retention | Object Lock, SSE-KMS, hash recorded |
| Inspection photos | S3 `evidence-photos` | evidence; may show people | Object Lock, SSE-KMS, pre-signed access |
| Card data | never on our systems | PCI | PayRail hosted fields (BC-9) |

## Public-endpoint register

| Endpoint | Why public | Gate |
|---|---|---|
| App API (`api.`) | foremen, fleet managers, drivers | login, per-user throttling, WAF |
| Login, registration, password reset | onboarding | rate limits, MFA for supplier admins |
| PayRail and InkPoint webhooks | provider callbacks | signature check, rate limit, idempotent |
| Back-office (`ops.`) | not public | VPN or identity-aware proxy, MFA |

## Dependency policy and pipeline gates

Renovate or Dependabot with grouped weekly PRs reviewed by a person; lockfiles for Python and
the React Native app; SCA, SAST, secret scanning and the IaC analyzer block the build on
critical findings; `pa scan security --path . --fail-on high --baseline use` once code exists.

## ISO 27001 head start (BC-10)

The design already produces evidence for several controls: IaC and change history, access
by role, MFA, encryption, backups and restore drills, supplier list with DPAs, logging and
the decision log. Start an asset and risk register after the fair; certification work in
months 8-18.

## ADR candidates (not yet decided)

- Authentication: Django auth with Argon2 and TOTP now, versus an identity provider when large
  customers ask for single sign-on.
- WAF rate limiting in front of the public API.
