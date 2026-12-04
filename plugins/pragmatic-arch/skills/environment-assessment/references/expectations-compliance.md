# Expectations and compliance regions

Different groups expect different things from the same system. The book's preferred shape is
a flat product team working directly with customers, with all groups aligned on one
direction; siloed groups lead to blame and missed deadlines.

## Expectation groups

| Group | Typical concerns | Questions |
|---|---|---|
| Customers | the problem solved, price, reliability | which tasks matter most? what would make them leave? |
| Stakeholders | revenue, licences sold, retention, risk | which numbers define success in year one? |
| Middle managers | predictability, staffing, reporting | which milestones and reports do they need? |
| Product managers | features, time to market, feedback loops | which experiments must be cheap? |
| Software engineers | maintainability, sane on-call, learning | which practices and tools do they rely on? |

## Expectations table

| Expectation | Definition | Technical implications |
|---|---|---|
| Sell in Europe | EEA customers, personal data of members | GDPR safeguards: explicit consent, right of access, right to erasure; data processing records |
| 50 gym licences in year one | paying tenants | multi-tenancy from day one; tenant-aware reporting |
| Retention above 70% | customers renew after a year | uptime during opening hours; fast support; usage analytics |

Each row becomes one or more drivers (often a BC regulation or a QA) with an id.

## Regions and obligations (book examples, paraphrased)

| Target market | Obligations | Architecture consequence |
|---|---|---|
| Europe (EEA) | GDPR: safeguards, explicit consent, right of access, right to erasure | consent records; deletion and export paths per module; data minimisation in logs |
| United States | sector rules (healthcare, finance) plus state privacy laws | find the sector regime early; it may require audit trails, encryption, specific hosting |
| China | local cloud required; local traffic routed locally | two clouds, so the application must be cloud-agnostic, or face a costly rewrite |

General rule: analyse market expansion before it happens. Signals of late analysis (plugin
suggestions): personal-data models without consent or deletion paths; a hard-coded region;
provider SDKs inside domain code.

## Recording regulation in the block

The `environment` block's `regulation` list holds short names (`"GDPR"`, `"HIPAA"`,
`"PCI DSS"`, `"data-residency-CN"`). Downstream:
- Step 4: different security or compliance needs for one area are one of the six factors
  that can justify a separate deployment unit.
- Step 5: a regulated context often requires manual approval before production (continuous
  delivery rather than continuous deployment).
- Step 8: regulated data gets encryption at rest, careful logging and periodic penetration
  tests.

## Pitfalls

- Promising an SLA or a market without checking hosting and legal constraints.
- Letting one group (often the product owner) decide alone; the result is features nobody
  wanted.
- Treating "GDPR compliant" as a checkbox instead of concrete capabilities (consent, access,
  erasure) with owners.
