# Skill-triggering decisions: pragmatic-arch

**Method.** Each decision uses only the frontmatter `description` lines of the 17 model-visible
skills in `plugins/pragmatic-arch/skills/*/SKILL.md`, which is what Claude Code shows the model
each turn. `kata` is excluded because it sets `disable-model-invocation: true`
(`skills/kata/SKILL.md:5`). No skill body or reference file was read for these decisions.
Prompts come from `/tmp/pa-runs/trigger-prompts.txt` (36 lines). "Chosen skill" is the one
Claude would load first. Likely second skills are noted in the reason.

| # | chosen skill | confidence | one-line reason |
|---|---|---|---|
| 1 | security-by-design | high | "logging" of a payment endpoint body is a listed trigger (logging, secrets). |
| 2 | modular-monolith | high | "only talks to … through its public API" plus enforcement maps to "public module APIs … enforcing them". |
| 3 | deployment-strategy | high | "microservices or … modular monolith" is the exact decision ("choosing monolith, modular monolith or microservices"). Lures: `environment-assessment` (team size), `modular-monolith` (name). |
| 4 | architecture-journey | high | "How complete is the architecture documentation … what next" matches "checking how complete the architecture docs are" and "what step comes next". |
| 5 | scaling-ladder | high | DB near capacity plus "shard, read replicas or extract" is the ladder. Lure: `deployment-strategy` ("deciding whether to extract a service"). |
| 6 | release-strategy | high | "blue-green, canary or rolling" is verbatim. Lure: `capacity-and-sla` for the "99.9% SLA". |
| 7 | capacity-and-sla | high | "RPS from user counts, instances" is verbatim. |
| 8 | messaging-reliability | high | SQS consumer duplicates map to "idempotent consumers" (SQS named). |
| 9 | domain-model-design | high | Getters/setters-only `Order` is an "anemic model" in domain code. |
| 10 | domain-discovery-workshops | high | "planning … Event Storming … remote". Lure: `domain-model-design` ("design-level Event Storming"). |
| 11 | scaling-ladder | high | A slow page plus "someone proposes a cache" (Redis) is a listed trigger; the ladder says cache last. |
| 12 | messaging-reliability | high | Save then publish to RabbitMQ with lost events is the outbox case ("outbox/inbox", RabbitMQ named). |
| 13 | NONE | high | Generic coding and unit-test task. `testing-strategy` is about levels and shape, not writing one test. |
| 14 | domain-model-design | high | "one handler saving several aggregates in a transaction" is verbatim. |
| 15 | architectural-drivers | high | A vague goal ("fast", "highly available") turned into requirements is a verbatim trigger. Lure: `capacity-and-sla` for availability %. |
| 16 | environment-assessment | med | "existing … on-prem setup … compliance" fits. Lures: `architectural-drivers` ("constraints"), `security-by-design` (bank). |
| 17 | security-by-design | high | An endpoint returning any user's invoice is IDOR/authorization, which is listed. |
| 18 | bounded-contexts | high | "context map (upstream/downstream …)" is verbatim. |
| 19 | evolutionary-architecture | high | "our monolith is getting messy" plus "which evolution stage" is verbatim. Lure: `modular-monolith`. |
| 20 | NONE | high | README typo fix is off-topic. |
| 21 | domain-discovery-workshops | high | "understand the business domain" plus "Domain Storytelling" are both verbatim triggers. |
| 22 | architecture-decision-log | high | "agreed to use PostgreSQL … Record this decision" matches "a … decision is made … 'record this'". |
| 23 | testing-strategy | high | "planning load, stress … tests" is verbatim. Lure: `capacity-and-sla` for target RPS. |
| 24 | bounded-contexts | high | "core/supporting/generic subdomains … build vs buy" is verbatim. |
| 25 | engineering-practices | high | "DORA metrics" from git history (`pa scan history`) is verbatim. |
| 26 | architectural-drivers | high | "classifying requirements … constraints" is verbatim. Lures: `environment-assessment` (deadline, Azure, GDPR region), `capacity-and-sla` (10k users). |
| 27 | environment-assessment | high | Team size, no ops team, budget and deadline plus "what can our team realistically run?" are verbatim. Lure: `deployment-strategy`. |
| 28 | deployment-strategy | high | "distributed monolith" is a listed trigger word. Lures: `evolutionary-architecture`, `modular-monolith` (shared DB). |
| 29 | testing-strategy | high | Test shape ("inverted") at which level is verbatim. |
| 30 | engineering-practices | high | "knowledge silos … tracking … technical debt" is verbatim. |
| 31 | release-strategy | med | Column rename without downtime across releases is "backward-compatible schema changes (expand/contract)". The user never says those words; Claude may answer unaided (NONE). |
| 32 | architecture-journey | high | "starting the architecture of a new system, asking where to begin" is verbatim. Lure: `architectural-drivers` (step 1). |
| 33 | architecture-decision-log | high | "why did we pick X?" plus "written down" is verbatim. Lure: `messaging-reliability` (RabbitMQ and Kafka named). |
| 34 | modular-monolith | high | "import cycle … packages inside the same app" matches "fixing cross-module imports or cycles". Lure: `evolutionary-architecture`. |
| 35 | capacity-and-sla | high | Serial dependencies at 99.95% and 99.9% call for a "composite SLA". |
| 36 | evolutionary-architecture | high | "over-engineered" plus "Kubernetes, Kafka and CQRS … now or later" is verbatim. Lures: `deployment-strategy`, `messaging-reliability` (Kafka). |

**Totals.** 34 prompts route to a skill and 2 to NONE (13, 20). All 17 model-visible skills are
chosen exactly twice. Confidence is high for 34 decisions and med for 2 (16, 31).

## Plugin defects observed

### A. Competing description pairs (likely mis-routing or double loading)

1. **`deployment-strategy` and `scaling-ladder` both own "extract a module/service".**
   `skills/deployment-strategy/SKILL.md:3` says "deciding whether to extract a service".
   `skills/scaling-ladder/SKILL.md:3` says "extracting a hot module". Prompt 5 hits both.
   *Fix:* deployment-strategy says "for a new design or a restructuring; for a running
   system under load, use scaling-ladder first".
2. **`deployment-strategy` and `evolutionary-architecture` overlap on Kubernetes and
   microservices.** "Microservices", "distributed monolith" and "one deployable or many"
   (deployment-strategy) sit next to "over-engineered … whether to add Kubernetes"
   (`skills/evolutionary-architecture/SKILL.md:3`). A prompt like "is our 5-service K8s
   setup overkill?" (close to 28 and 36) matches both.
   *Fix:* evolutionary-architecture owns "is our current setup too much or too little";
   deployment-strategy owns "how many deployable units".
3. **The `modular-monolith` name collides with the decision about a modular monolith.**
   Choosing a modular monolith belongs to `deployment-strategy`. A skill literally named
   `modular-monolith` is the lexical match for prompt 3 ("microservices or a modular
   monolith").
   *Fix:* start the modular-monolith description with "Inside an existing single
   deployable: …", and add "not for choosing between monolith and microservices".
4. **`architectural-drivers` and `environment-assessment` both claim deadline and budget.**
   One says "trading deadline, budget and quality" (`skills/architectural-drivers/SKILL.md:3`);
   the other says "budget, deadline or compliance region"
   (`skills/environment-assessment/SKILL.md:3`). Prompts 16, 26 and 27 can each go either
   way.
   *Fix:* drivers covers "what the system must do and how well"; environment covers "who
   builds and runs it, with what, under which rules".
5. **`capacity-and-sla` is over-broad.** "Use when *any* architecture number is needed"
   (`skills/capacity-and-sla/SKILL.md:3`) competes with every prompt that contains a number:
   - prompt 6, "99.9% SLA … 3 instances", against `release-strategy`;
   - prompt 5, "90%", against `scaling-ladder`;
   - prompt 23, load-test targets, against `testing-strategy`;
   - prompt 15, "highly available", against `architectural-drivers`;
   - prompt 36, "200 users", against `evolutionary-architecture`.

   *Fix:* narrow it to "Use when the user asks to compute …" and let other skills call
   `pa` themselves.
6. **Three skills claim ADR writing.** `deployment-strategy` and `release-strategy` both say
   "drafts the ADR", and `architecture-decision-log` says "Writes immutable ADRs". With
   prompt 22 or 33 plus a deployment or release topic, two skills compete, and there are
   separate ADR templates (`deployment-strategy/references/adr-template.md`,
   `release-strategy/references/adr-template.md`) next to the log's `adr-format.md`.
   *Fix:* deployment and release hand off to architecture-decision-log ("then record via
   architecture-decision-log").
7. **`architecture-decision-log` and `messaging-reliability` compete on broker names.**
   Prompt 33 ("Why did we pick RabbitMQ over Kafka?") contains two
   messaging-reliability keywords (`skills/messaging-reliability/SKILL.md:3` lists Kafka
   and RabbitMQ). Only the "why did we pick X?" phrase saves it.
8. **`domain-discovery-workshops` and `domain-model-design` both claim Event Storming.**
   One covers "Event Storming … (big-picture or process level)"; the other covers
   "design-level Event Storming" (`skills/domain-model-design/SKILL.md:3`). Prompt 10 doesn't
   say the level.
   *Fix:* workshops says "any workshop planning or facilitation, including design-level";
   domain-model-design says "turning design-level output into code".
9. **`domain-discovery-workshops` and `bounded-contexts` overlap.** "understand the business
   domain" (workshops) is very close to "splitting a domain into … subdomains" (bounded
   contexts). A prompt like "help me understand and split our domain" (between 21 and 24)
   matches both.
10. **`modular-monolith` and `evolutionary-architecture` overlap on messy monoliths.**
    "our monolith is getting messy" (evolutionary) is close to "fixing cross-module imports
    or cycles" (modular-monolith). Prompts 19 and 34 are separated only by the words "stage"
    and "cycle".
11. **`testing-strategy` and `security-by-design` overlap on penetration testing.**
    "planning … penetration tests" is in testing-strategy, and security-by-design covers
    security findings. A prompt like "plan a pentest of our API" is ambiguous.
12. **`release-strategy` and `engineering-practices` split delivery flow.** "continuous
    delivery vs deployment … branch lifetime" (release) sits next to "lead time, deploy
    frequency" (engineering-practices). "How do we deploy more often?" matches both.
13. **`architecture-journey` and `architectural-drivers` overlap on new systems.** Prompt 32
    ("starting the architecture for a brand-new SaaS") is journey. Step 1 of the journey is
    drivers, so a prompt like "I'm starting a new system, here are the requirements"
    matches both.
14. **`messaging-reliability` and `modular-monolith` overlap on events between modules.**
    "modules … talk through events" (messaging) sits next to "public module APIs …
    allowed dependencies" (modular-monolith).

### B. Descriptions that miss obvious user phrasings

15. **No model-visible skill covers "review / audit the architecture of this repo".** That
    work lives only in the `/pragmatic-arch:review` command. `architecture-journey` covers
    only documentation completeness. A natural-language request like "review our
    architecture" loads nothing, or only the journey skill.
    *Fix:* add "review or audit an existing codebase's architecture (`pa review`)" to
    architecture-journey, or add a model-visible review skill.
16. **`release-strategy` uses only jargon for schema changes.** It lacks "zero-downtime",
    "database migration", "rename/drop a column" and "rollback" (prompt 31 is med for this
    reason). "expand/contract" isn't how users phrase it.
17. **`messaging-reliability` lacks the symptom phrasings.** Missing: "duplicate messages",
    "processed twice", "lost / missing events", "dual write", "exactly-once". Prompts 8 and
    12 route only because broker names appear. "Our webhook handler runs twice" would miss.
18. **`security-by-design` lacks common security vocabulary.** Missing: "PII", "GDPR",
    "PCI / card data", "authentication / login", "threat model", "OWASP", "rate limiting".
19. **`environment-assessment` says only "compliance region".** That misses "regulated
    industry", "bank", "data residency" and "on-prem only" (prompt 16 is med for this
    reason).
20. **`architecture-decision-log` lacks the plain-language phrasings.** Missing: "write
    down / document a decision", "decision record", "so new joiners can find it". It relies
    on "ADR" and "record this".
21. **`engineering-practices` misses common team-risk phrasings.** Missing: "bus factor",
    "only one person knows", "onboarding" and "code ownership". Prompt 30 works only
    through "knowledge silos" and "technical debt".
22. **`testing-strategy` misses common symptom phrasings.** Missing: "slow test suite",
    "flaky tests", "too many E2E tests" and "contract tests".
23. **`scaling-ladder` lacks performance vocabulary.** Missing: "latency", "p95/p99",
    "slow endpoint/page" (it says only "slow") and "performance tuning".
24. **`evolutionary-architecture` misses plain words for over-engineering.** Missing:
    "overkill", "too complex", "simplify" and "premature".
25. **`bounded-contexts` lacks DDD and boundary vocabulary.** Missing: "DDD strategic
    design", "core domain", "service / microservice boundaries" and "where to split".
26. **`capacity-and-sla` lacks common sizing phrasings.** Missing: "back-of-the-envelope",
    "throughput", "how many servers" and "nines".
27. **`domain-discovery-workshops` misses common spellings and phrasings.** It spells only
    "Event Storming", not "EventStorming", and lacks "workshop with domain experts".

### C. Form issues affecting triggering

28. **All 17 descriptions open with "Use when …" and run 217–296 characters.** In sessions
    with many plugins, Claude Code shortens skill listings, as seen in this environment
    ("ecc:aside: Answer a quick…"). The distinctive nouns then come after the cut.
    *Fix:* put the domain keywords first, e.g. "Release strategy (blue-green, canary,
    rolling, expand/contract) — use when …".
29. **Descriptions spend routing budget on tooling details.** 13 of the 17 embed CLI
    invocations or output paths (`pa journey`, `pa adr`, `pa decide deployment`,
    `docs/architecture/drivers.md`, `.pragmatic-arch.json`, `*.board.md`). These add no
    routing signal for user phrasing. Move them into the body.
30. **All model-visible skills set `user-invocable: false`.** The description is therefore
    the only natural-language entry point, which makes defects 15–27 more costly. The
    `kata` skill can't be auto-triggered, so "let's do an architecture kata" in natural
    language finds no skill. Users must know `/pragmatic-arch:kata`, which may be intended.
    It also blocks the `kata-grader` agent's `skills: [kata]` preload (see the
    kata-grading-order transcript).
