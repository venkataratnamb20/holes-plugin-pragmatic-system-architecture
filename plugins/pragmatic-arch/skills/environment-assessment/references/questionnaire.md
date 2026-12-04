# Environment questionnaire

The book's Step 3 is organised around ten core questions and five extra ones. Ask them with
the business, the product people and the team; record a Question / Answer table. Each answer
gets a source, a date, a confidence (confirmed, estimate, assumption) and an implication
tagged as functional requirement, quality attribute, technical constraint, business
constraint, risk or opportunity.

Skip any question the case profile already answers; read the recorded answer back instead.

## The ten core questions

### 1. What do you want to build?
- How and where do users work today? Field or office, which devices, offline periods?
- What tools do they use now (spreadsheets, paper, a legacy app)?
- Where is data captured and where is it analysed? What has to sync between them?
- Derive the client types (web, desktop, mobile, embedded, a mix, plus a backend) from real
  workflows, not from what is easiest to build. Spending a few days alongside real users is
  the favoured technique.
- Stop at that level: containers versus native, databases, load balancing and disaster
  recovery are decided later.

### 2. How are product decisions made?
- Flat product team, a single approver, or several levels (team, middle management,
  executives)?
- Who approves product and infrastructure decisions, and how long does it take? Multi-
  department approvals can take around a month.
- Who decides when the approver is away? Are there conflicts between decision makers?
- Does the product owner consult the team, stakeholders and customers before deciding?
- **Implication:** sequence work so approvals do not block delivery (for example use an
  interim in-memory store until a database change is approved) and name deputies.

### 3. What are the development team's strengths and weaknesses?
- Run the competency-matrix workshop (see `competency-matrix.md`).
- Play to strengths and hide weaknesses; track how skills grow over time.

### 4. Are there other development teams?
- A coffee with each: how do they design APIs, scale, load-balance, store data, host?
- How do they decide product questions and how long do approvals take?
- How often do they deploy to production, and why that often?
- Are there tech guilds or communities of practice to learn from?
- Treat answers as input, not as the truth to copy.

### 5. Are there infrastructure teams?
- Which setup: deep expertise, limited expertise, or none? (see `infra-teams.md`)
- Mandatory runtime platform? Which clouds, in what proportion? Mandatory security audit, by
  whom? Observability stack? Deployment tooling? What is free (libraries) versus mandated
  (structured logging)? Which areas do they support and which are ours? IaC in use? Help with
  migrations?

### 6. What does the existing infrastructure look like?
- Cloud provider(s), version control, central observability, identity and access, CI/CD.
- Is it clean or tangled? Can new infrastructure coexist with the old?
- Brownfield: confirm what the repository scan found (IaC, pipelines, cloud SDKs,
  observability configuration).

### 7. What are the scale and the numbers?
- SLA and internal objectives; what does a minute of downtime cost?
- Total users and daily active users (now, or forecast for the first weeks and months).
- Requests per user per day by type of application (social apps: thousands; banking or
  intranet: dozens to hundreds); active hours per day; time zones.
- Required response time; long or heavy operations; one request fanning out to many internal
  calls; bursts.
- Stored items per user and the largest item size; data growth.
- Provider SLAs per component on the request path; planned offline migrations.
- Compute everything with the calculators (skill `capacity-and-sla`).

### 8. Are there budget limitations?
- Fixed or flexible? What kind of company (bootstrapped, startup, SMB, large organisation)?
- Current monthly running cost? Price per licence? Free cloud credits and their expiry?
- See `budget-deadline.md`.

### 9. Is there a deadline?
- Weeks (an MVP) or about a year? What happens if it slips?
- Will stakeholders accept a temporary solution that may need a rewrite?

### 10. What are the expectations?
- Per group (customers, stakeholders, middle managers, product managers, engineers): what
  matters to them?
- Target regions and markets; sales (licences) and retention targets.
- See `expectations-compliance.md`.

## The five extra questions

1. Do we handle sensitive information (personal, health, financial data, secrets)?
2. Which external systems do we interact with, and how reliable are they?
3. Who are the domain experts, and how and when can we work with them?
4. How crucial is data consistency (which operations need it immediately, which can wait)?
5. How is the data expected to grow?

## Branches

| Answer | Follow up with |
|---|---|
| Infra team with deep expertise | mandates list; shared capabilities to request now; audit process |
| Infra team with limited expertise | which areas they cover; standards we must document |
| No infra team | who is the strongest infra person; external audits; other teams' setups to align with |
| MVP in 3-4 weeks | temporary-solution agreement; what is deliberately left out (logging, monitoring) |
| Release in about a year | first critical features; milestone plan; scope-cut list |
| New region (e.g. outside the EU) | regulation and hosting obligations; cloud-agnostic needs |
| Many time zones | off-hours window for releases (Step 5) |

## Recording format

| # | Question | Answer | Source | Date | Confidence | Implication | Type | Follow-up |
|---|---|---|---|---|---|---|---|---|
| 7 | Scale | 4 gyms, 6,000 DAU, 40 requests per member per day, 07:00-21:00 | product | 2026-03-02 | estimate | rps_avg 4.8, peak 20 (computed) | QA | confirm after 1 month of metrics |

Close with: what changed since the last assessment, the implications for Steps 4 and 5, and
open questions with owners.
