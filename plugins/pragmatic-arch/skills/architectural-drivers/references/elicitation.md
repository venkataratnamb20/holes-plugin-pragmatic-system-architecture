# Driver elicitation question bank

Ask one group at a time, in plain language, and write answers down with their source. Do
not ask what the case profile, `environment.md` or an earlier conversation already answered.
Questions are paraphrased from the book's Step 1 and its guest experts.

## Framing (once, at the start)

- Do we agree that the architecture will keep changing as the business and our understanding
  change, and that "done" is not a state it reaches?
- Which business changes are plausible in the next year: acquisitions, new product lines,
  new markets, many more customers? Which of our assumptions would each one break?
- What is the business objective the system serves: time to market, cost reduction,
  innovation? Which qualities follow from it?

## Per key area (to split the problem)

| Area | Questions |
|---|---|
| Business | What does the domain look like? Which processes are key? Where are the boundaries and how do they relate? |
| Infrastructure | Cloud-agnostic or one provider? Which scale and budget? Database, cache, monitoring, scaling needs? |
| Deployment | One deployment unit or several, and why? |
| Solution | Which patterns where? How do modules communicate? |
| Testing | What is our testing approach and who owns it? |
| Release | How often do we release? Continuous delivery? Canary? |
| Teams | How are teams split and assigned? How experienced are they? |
| Security | Which data is sensitive? Which threats matter most? (added area, consistent with Step 8) |

## Functional requirements

- What must the system do for each kind of user? Walk through one typical day per user type.
- Is each requirement phrased as *what*, without naming a technology?
- Which capabilities are must-have for the first release and which can wait?
- Who is the paying customer and who is the user? (Care for all users; optimise for paying
  customers.)

## Business constraints

- **Time:** are there fixed dates or events (launch, trade fair, contract start, season)?
- **Resources:** how many people, with which skills, for how long?
- **Budget:** what is the spending limit, fixed or flexible? Monthly running-cost ceiling?
- **Regulation:** GDPR or other privacy laws? Sector rules (health, finance)? Standards?
- **Market:** which competitor moves or market windows put pressure on us?
- **Internal rules:** guidelines, approvals, mandatory reviews?

## Technical constraints

- Is a platform, language, cloud or internal tool mandated? By whom, and can it change?
- Which existing systems must we stay compatible with, and through which interfaces?
- Which industry standards apply?
- Does a client require specific operating systems, browsers or libraries?
- Is there existing infrastructure we must reuse, or none at all?

## Quality attributes

- Which qualities matter most, and which are deliberately less important?
- For each: what is the measurable target and under what condition (availability per year;
  latency percentile at peak; data loss tolerated after a crash)?
- What does a minute of downtime cost? (Feeds the choice of nines in Step 3.)
- What load must the system cope with now, and within the next weeks? Real data or forecast?

## Coupling and approval

- If this driver moves, which other one gives: scope, date, infrastructure or quality?
- Who has the authority to approve that trade?
- Which drivers conflict today (for example a short deadline and high availability)?

## Value of architecture work

- What would this shortcut cost in maintenance over the next two years? Have the
  stakeholders heard that estimate?
- Which metrics will show the benefit later (lead time, cost of change, test duration)?

## WHY / WHAT / HOW / WITH loop (Oskar Dudycz, via the book)

- **WHY:** what is the product vision and business model? Where does the money flow?
- **WHAT:** what do we really need to build? Do we share a model of the workflow (Event
  Storming, Domain Storytelling)?
- **HOW:** which guarantees do we need (consistency, delivery, latency), and which classes of
  solution provide them?
- **WITH:** which concrete tools fit the needs, the cost and the team's skills?
- Then: what limits are we assuming, and how would we evolve under huge success?

Repeat the loop; record the context, the alternatives discarded, the assumed limits and the
evolution path in ADRs.

## Assumptions and uncertainty (Vlad Khononov, via the book)

- Which assumptions about user behaviour or infrastructure needs are we making?
- Which module owns each assumption? If one proves wrong, how many modules change?
- What signal would tell us an assumption is wrong, and when do we check?

Record them in an uncertainty register (assumption, type, owning module, invalidating signal,
revisit trigger) inside `drivers.md` under "Open questions and assumptions".

## Teams and communication (Conway's law)

- How do teams communicate today, and where are the barriers? The architecture will mirror
  them.
- Were stakeholders engaged early? How much time and budget exist for research and spikes?

## Code and seams (Denis Čahuk, via the book)

- What does the code do today, what should it do, and which changes must it enable soon?
- Where are the natural seams that deserve their own named, cohesive unit?

## Closing each session

Read back the new drivers with their ids, the open questions and their owners, and the next
step (usually Step 2 or Step 3).
