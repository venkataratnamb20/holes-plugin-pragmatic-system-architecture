# The four driver groups, their sub-types and couplings

An architectural driver is any input that should shape a decision instead of gut feeling or
fashion. The book arranges them in four groups around the architecture. Which ones matter
most is the architect's call, driven by the business objective (time to market, cost
reduction, innovation).

## Functional requirements (FR)

- **What:** what the system must do so users get their job done.
- **Good shape:** clear, simple, one capability per entry, phrased as *what* and free of
  *how*. Real requirements rarely arrive like that; rewriting them is part of the job.
- **Sub-type (plugin convention):** the business process or capability the FR serves
  (`booking`, `invoicing`, `search`), ideally a Step 2 process name.
- **Examples (original):**
  - A member can see free slots for the next 14 days at their gym.
  - Every new corporate customer gets a credit check before the contract is signed.
  - Staff can search past bookings by member name or email.
- **Not an FR:** "use Elasticsearch for search" (a design choice), "the page loads fast"
  (a quality attribute).

## Business constraints (BC)

Limits, laws, rules or guidelines set by the company or outside bodies.

| Sub-type | Meaning | Example (original) |
|---|---|---|
| `time` | fixed dates or events | live before a trade fair five weeks from now |
| `resource` | people and skills available | two backend developers until Q3 |
| `budget` | spending limits | infrastructure under 3,000 per month in year one |
| `regulation` | laws and standards | GDPR explicit consent before processing personal data; sector rules |
| `market` | competitive pressure | a competitor launches the same feature in spring |
| `org-rule` | internal policies and guidelines | every public endpoint passes the security team's review |

## Technical constraints (TC)

Limits coming from technology, infrastructure or other technical factors; they keep the
product compatible with existing systems and industry standards.

| Sub-type | Meaning | Example (original) |
|---|---|---|
| `platform` | mandated runtime or hosting | must run on the company's managed Kubernetes |
| `language` | mandated language or framework | Java, because every other service and the on-call rota use it |
| `infra` | infrastructure that exists and must be used, or is absent | no infrastructure exists yet; the team owns all of it |
| `compatibility` | systems to integrate or stay compatible with | exchange orders with the ERP through its file import |
| `standard` | industry standards or client mandates | HL7 FHIR for clinical data; client requires Windows desktop support |

The book's running case also records team inexperience with distributed systems and the
absence of infrastructure as technical constraints.

## Quality attributes (QA)

System qualities users and the business need. The book names maintainability, complexity,
scalability and performance, uses availability and response-time targets in examples, and
also mentions flexibility, portability, reliability; guest experts add security and
usability.

| Sub-type | Question it answers |
|---|---|
| `availability` | what share of the time must it work (per year, during which hours)? |
| `performance` | how fast for which operation, at which percentile, under which load? |
| `scalability` | what extra load must it absorb without losing performance? |
| `maintainability` | how easily can it be fixed, improved, adapted? |
| `complexity` | how understandable and manageable is the structure? |
| `security` | what must be protected, from whom, with what evidence? |
| `reliability` | how does it behave under faults; how much data loss is tolerable? |
| `flexibility`, `portability` | which changes of rules, vendors or platforms must stay cheap? |
| `usability` | which user tasks must succeed, how quickly, for whom? |

**Theme drivers.** Key drivers are often named as themes: *simplicity* (fewest moving parts
for an inexperienced team on a short deadline) or *cost-efficiency* (features first, basic
infrastructure, delegate to the cloud provider). Record them as QAs with subtype
`simplicity` or `cost-efficiency`, cite the facts in the statement, and give them a
checkable measure when you can ("one deployment unit on managed services").

## Ids and lifecycle

- Ids: `FR-1`, `BC-1`, `TC-1`, `QA-1`, numbered per group, never reused after deletion.
- Status: `proposed`, `agreed`, `retired` (plugin convention). Retire instead of deleting so
  ADRs that cite the id still resolve.
- Every ADR cites the driver ids it serves; every QA becomes a pass criterion in Step 6.

## Couplings (when one moves, another gives)

| Change | Typical effect |
|---|---|
| more complexity | less maintainability |
| more flexibility | possibly less performance |
| more performance | possibly more cost |
| more availability | more infrastructure, then a later deadline or less scope |
| more scope | a later deadline |
| earlier deadline, same people | less scope |

Record couplings in `couples_with` so a trade-off analysis can find them quickly.

## Context decides

The same driver set can lead to opposite choices in two organisations: microservices or a
monolith, event streaming or not, document or relational store are each right somewhere and
wrong elsewhere. Treat other companies' solutions as hypotheses to test against these
drivers, never as drivers themselves.

## Technology selection is a driver question

Choose the class of solution first (kind of database, deployment style, integration pattern)
from the guarantees the drivers demand; only then pick concrete tools, weighing functional and
non-functional fit, cost, team experience, ease of use, long-term sustainability, integration
with existing systems and any client mandates. Most systems are ordinary line-of-business
applications: the technology the team already knows usually wins.
