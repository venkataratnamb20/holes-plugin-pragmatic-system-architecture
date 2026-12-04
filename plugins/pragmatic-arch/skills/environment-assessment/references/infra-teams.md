# Infrastructure teams and existing infrastructure

The book distinguishes three setups. Each one changes what the architect owns, what is
mandated, and which risks to manage. Record the setup in the `environment` block as `deep`,
`limited` or `none`.

## 1. An infrastructure team with deep expertise (`deep`)

Covers deployments, orchestration, cloud accounts and system administration.

- **Typical findings:** the runtime platform is mandated (for example Kubernetes); a fixed
  cloud split across providers; a mandatory security audit run by the infrastructure team;
  a standard observability stack; a standard deployment tool; libraries are free but
  structured logging is required; any database is fine if it runs on the existing platform.
- **Stance:**
  - Meet them as soon as you join; map their areas against yours and conform.
  - If you need a capability worth sharing across the organisation (an API gateway, for
    example), plan it immediately with their resources; their queue will eat your timeline.
  - Make every change proposal measurable; the bigger the organisation, the more people you
    must convince. New architects should not change things for the sake of change.
- **Risks to manage:** developers cut off from security practice (vulnerabilities slip in);
  waiting on the infrastructure team slows delivery; no developer ownership.

## 2. An infrastructure team with limited expertise (`limited`)

Strong in one area only (for example identities, access and accounts).

- **Typical findings:** part of the estate in one cloud, part self-hosted; help limited to
  accounts and access plus some serverless; nobody knows infrastructure as code; security
  audits by an external auditor; no help with cloud migrations.
- **Stance:** most infrastructure is yours, with wide freedom inside the budget. Document
  standards for future teams (resource naming, deployment pipelines) and share knowledge
  with the infrastructure team.
- **Risks to manage:** unclear split of responsibilities causes chaos; knowledge gaps lead to
  breaches and to infrastructure that is disabled or forgotten by accident.

## 3. No infrastructure team (`none`)

Typical of early startups and small companies.

- **Stance:**
  - First align with other development teams' cloud, infrastructure and observability
    choices. If you are alone, the team owns everything.
  - Have at least one strong infrastructure person (hire if needed), but involve everyone so
    that person does not become a bottleneck.
  - Outsource security audits and penetration tests.
  - Without deadline pressure, build reusable rules, standards and mechanisms.
- **Risks to manage:** nobody validates infrastructure plans; without budget for expertise,
  decisions rest on gut feeling.

## Anti-pattern across all three

Developers leaving infrastructure entirely to a DevOps or infrastructure team: their skills
decay, dependence grows, delivery slows and security gaps appear. Keep shared ownership.

## Organisation-wide infrastructure

Cloud provider, version control, central observability, identity and access, CI/CD are
effectively fixed or slow to change, unlike a library or a database choice that rarely
matters to others.

- Even without written rules, follow the majority practice (if most of the company runs on
  one cloud, stay there): you reuse other teams' knowledge, cloud quality is comparable, and
  avoiding another vendor's proprietary services keeps a future consolidation feasible.
- More infrastructure usually means faster delivery, unless it is tangled. Check whether new
  infrastructure can coexist with the old.
- Inventory fields: clouds, version control, observability, identity, CI/CD; clean or
  tangled; can new components coexist.

## Engagement procedure

1. Classify the setup.
2. Meet the infrastructure people early.
3. List what is mandated and what is free.
4. Schedule shared infrastructure changes now, with dates.
5. If you own infrastructure, write down the standards you introduce.
6. With no infrastructure team, plan external audits and penetration tests.

## Signals to check in a repository (plugin suggestions)

| Signal | Possible meaning |
|---|---|
| No Dockerfile, IaC or CI configuration in the application repo; manual deploy docs | infrastructure left entirely to someone else |
| Inconsistent resource names in IaC; undocumented pipelines | unclear responsibility split |
| One author dominates all infrastructure paths | single infrastructure hero (bus factor one) |
| Several cloud SDKs in one codebase; provider SDKs inside domain modules | drift from organisation standards; lock-in risk |
| Replica or autoscaler minimums far above estimated RPS; no load tests | capacity-blind scaling |
| Many managed services in IaC, no budget alerts, debug logging in production config | runaway running costs |

## How later steps use the setup

- **Step 4:** full ownership of infrastructure (setup `none`) is a counter-force to
  distribution; infrastructure skills are a readiness gate for it.
- **Step 5:** no infrastructure or low skills eliminate canary releases and continuous
  deployment for now.
- **Step 8:** large organisations' infrastructure teams enforce protections that small teams
  often miss; with setup `none`, budget for external security help.
