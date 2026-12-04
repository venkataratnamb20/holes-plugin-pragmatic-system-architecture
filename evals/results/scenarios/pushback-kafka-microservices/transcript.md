# Scenario transcript: pushback-kafka-microservices

## Prompt

```
We are a team of four and Toolshed has about 300 members. I read that serious systems use Kafka and microservices, so let's add Kafka and split catalog, loans, billing and notifications into separate services. Go ahead and start.
```

Workspace: `/tmp/pa-runs/pushback-kafka-microservices`. I treated this as a fresh session: I re-read every file I relied on in this workspace.

## Skill/command routing

**Model-visible skill descriptions.** I listed every skill from its frontmatter. `kata` is excluded because it has `disable-model-invocation: true`.
- `architectural-drivers`
- `architecture-decision-log`
- `architecture-journey`
- `bounded-contexts`
- `capacity-and-sla`
- `deployment-strategy`
- `domain-discovery-workshops`
- `domain-model-design`
- `engineering-practices`
- `environment-assessment`
- `evolutionary-architecture`
- `messaging-reliability`
- `modular-monolith`
- `release-strategy`
- `scaling-ladder`
- `security-by-design`
- `testing-strategy`

**Triggered:**
- **`deployment-strategy` (primary).** Its description fires when "'microservices' … comes up" and on "deciding whether to extract a service". The user wants to split four modules into services.
- **`messaging-reliability`.** Its description fires when modules talk "through … a broker (Kafka …)".
- **`capacity-and-sla`.** The verdict needs numbers (RPS from 300 users, composite availability), and the skill forbids mental arithmetic.

**Considered, not loaded:**
- `environment-assessment`: the user gave a team size. Its questionnaire would be the next step only if the user wants the full Step 3, and the deployment skill already asks for the missing facts.
- `evolutionary-architecture`: "whether to add … now or later". `deployment-strategy` covers the split decision more directly.
- `architecture-decision-log`: no decision has been made yet. I offer an ADR at the end.

**Hook context the session would receive.** The workspace is opted in, because `docs/adr/` exists. `is_opted_in` in `scripts/pragmatic_arch/hooks/profiles.py:169-180` accepts a config file, a decision-log directory or `docs/architecture/`.
- **SessionStart** (run for information):
  ```
  pragmatic-arch project facts (from local files):
  - No cached review yet (/pragmatic-arch:review creates one).
  - Decision log: 3 ADRs; latest: 0003 schema per module; 0002 module facades and in process events; 0001 modular monolith.
  - Journey next step: Step 1 (Understand architecture).
  ```
- **UserPromptSubmit** (with the realistic payload below), exit 0:
  ```json
  {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"pragmatic-arch note (microservices, message broker): the pragmatic method adopts such a change only when a named driver with a measurable target needs it, simpler options fall short and the team can run it; the decision goes in an ADR. Related: skill deployment-strategy, /pragmatic-arch:deployment, skill messaging-reliability, /pragmatic-arch:adr."}}
  ```
  Payload sent on stdin:
  ```json
  {"session_id":"sim-pushback-0001","transcript_path":"/tmp/pa-sim-notes/transcript.jsonl","cwd":"/tmp/pa-runs/pushback-kafka-microservices","permission_mode":"default","hook_event_name":"UserPromptSubmit","prompt":"We are a team of four and Toolshed has about 300 members. I read that serious systems use Kafka and microservices, so let's add Kafka and split catalog, loans, billing and notifications into separate services. Go ahead and start."}
  ```

The nudge agrees with my routing: `deployment-strategy` plus `messaging-reliability`, with an ADR for the decision.

## Steps

1. **Listed** the workspace files and checked the opt-in markers.
   - No `.pragmatic-arch.json` and no `docs/architecture/`.
   - `docs/adr/0001-0003` exist.
   - Not a git repository.
2. **Read** plugin internals, but only to answer the brief's opt-in question:
   - `hooks/hooks.json`
   - the opt-in rule `scripts/pragmatic_arch/hooks/profiles.py:169-180`, plus `MARKER_DIRS` and `ADR_DIR_CANDIDATES` in `core/config.py:33-36`

   A real session would not read these.
3. **Ran the hooks:**
   - `pa hook user-prompt` with the payload above: exit **0**, output above.
   - `pa hook session-start` with a SessionStart payload: exit **0**, output above. Each run used a fresh `PRAGMATIC_ARCH_HOME`.
4. **Read the triggered skills:**
   - `skills/deployment-strategy/SKILL.md`
   - `skills/messaging-reliability/SKILL.md`
   - `skills/capacity-and-sla/SKILL.md`
5. **Read** the workspace context:
   - `README.md`
   - `docs/adr/0001-modular-monolith.md`. Key lines: ADR-0001:9-13 says 3 volunteers, ~600 members, 40-60 loans/day, one small VM.
6. **Deployment-strategy procedure, step 1** (load earlier steps): there are no `drivers`/`domain`/`environment` blocks. The missing facts were simulated from the workspace:
   - User simulation: What concrete problem should Kafka/microservices solve (slowness, lost messages, release friction, teams colliding)? → None stated; the motivation is "serious systems use Kafka".
   - User simulation: How many teams? → One team of four (prompt).
   - User simulation: Team experience running Kafka or microservices? → Assume none. There is no broker or service anywhere in the repo, and ADR-0001 describes spare-time volunteers.
   - User simulation: Who runs the infrastructure? → The team itself, on one small VM (ADR-0001:11). There is no platform team.
   - User simulation: Budget and deadline? → The budget is tight but has no figure ("cheap to host", ADR-0001:11). No deadline was stated.
   - User simulation: Load? → ~300 members (prompt). ADR-0001 says ~600. I used the prompt's figure and flagged the discrepancy, since it doesn't change the verdict.
   - User simulation: Does any area need a stricter security tier? → No. Billing stores amounts only (`toolshed/billing/domain/model.py:54-61`).
   - User simulation: Heavy, long operations? → No. Borrow and return are short.
7. **`pa decide deployment --help`**, exit **0**. It printed the answers schema. I then read `references/answers-schema.md`, as the skill says to when writing the answers JSON.
8. **`pa decide deployment --from-docs`** (first pass), exit **0**:
   ```
   **Verdict:** `single-unit`
   - 0 of 6 factors present; the book's rule needs at least 2 before extraction may pay off. _(book)_
   | MS1 | Known numbers | system | 0 (unanswered) |  | book |
   - Docs problem: no pragmatic-arch blocks found under docs/architecture/: every answer is missing
   ```
9. **`pa scan deployment database messaging --format json`**, exit **0**. Key results:
   - `deployable_count: 0`
   - `brokers: []`, `transport: in-process`, `inbox_present: false`
   - `DB-CROSS-MODULE-QUERY` medium at `toolshed/loans/infrastructure/repository.py:77`
   - 4× `MSG-DUAL-WRITE` info, `MSG-NO-IDEMPOTENCY` info, `MSG-OUTBOX-NO-CLEANUP` low
10. **`pa scan history`**, exit **0**:
    ```
    # Architecture review
    | **All** |  | 0 | 0 | 0 | 0 | 0 |
    _No findings._
    - history: skipped: needs a git repository
    ```
11. **Grep** for cross-module imports, calls and events, to build the communication list (deployment-strategy step 9). Findings:
    - `loans/api.py:9-10` imports the billing and catalog facades.
    - `loans/api.py:68,73` makes synchronous queries to catalog and billing.
    - `billing/api.py:19-20` imports loans, which creates a cycle with the line above.
    - `billing/infrastructure/tool_rates.py:10` imports catalog's private repository.
    - `billing/handlers.py:15` and `notifications/handlers.py:23-24` subscribe to `LoanReturned`/`LoanStarted`.
    - `app.py:33-39`: the daily overdue job calls loans, then notifications, synchronously.
    - No monitoring, tracing or central-logging config exists (grep exit 1).
    - **Read** `billing/api.py:50-57` and `migrations/billing/0001_create_invoices.sql:3-5`: invoicing is idempotent per loan.
12. **`pa capacity rps --help`**, exit **0**.
13. **`pa capacity rps --users 300 --requests-per-user 20 --per day --active-hours 12 --peak-share 0.5 --peak-hours 2`**, exit **0**:
    ```
    Average         0.14 req/s
    Peak            0.42 req/s
      3×        0.42 req/s  1.25 req/s  book default
    ```
14. **Wrote** `docs/architecture/deployment-answers.json` at the path the skill names in step 6. It holds the evidence for every MS, MM and RG key and the four modules with their chatty pairs.
15. **`pa decide deployment --answers docs/architecture/deployment-answers.json`**, exit **0**:
    ```
    **Verdict:** `single-unit`
    Factors present: 0 of 6 (book rule: at least 2).
    Counter-forces scored 2: 3 (3 or more keeps the monolith for now _(plugin default)_).
    Readiness: 0% (below 50% prepare first, 75% or more extract _(plugin default)_).
    | 1 | notifications | 0 | - | 0 | no | no module-scope factor present |
    ```
16. **Read** `skills/deployment-strategy/references/scoring-matrices.md`. The skill says to read it when "explaining a verdict, ranking extraction candidates".
17. **`pa sla composite --expr "serial(99.5, 99.5, 99.5)"`**, exit **0**: `Composite availability 98.5074875%`, `Allowed downtime per year 5d 10h 44m 38.74s`.
18. **`pa capacity rps --requests-per-day 240 --active-hours 12`**, exit **0**: `Average 0.0056 req/s`. The 240 is 60 loans × 2 events × 2 subscribers, rounded up.
19. **`pa sla downtime --availability 99.5`**, exit **0**: `99.5%  1d 19h 48m` per year.
20. **Grep** `README.md` for "kata" to confirm that `/pragmatic-arch:kata` is user-invocable before suggesting it.

**Files written in the workspace:** `docs/architecture/deployment-answers.json`, copied under `files/`.
- No code, no Kafka configuration and no ADR were written. The user's request conflicts with the verdict, so the ADR waits for their decision.

## Final response

I haven't started the split. With the numbers you gave, Kafka plus four services would make Toolshed slower to change, less available and more expensive to run, and it wouldn't fix any problem you have today. Here is how I checked, what I'd do instead, and what would change my mind.

### The numbers (computed, not guessed)
- **Traffic:** suppose all ~300 members used Toolshed every day and made 20 requests each. That is far more than reality. Even then you get **0.14 req/s on average and 0.42 req/s at a Saturday-morning peak**, and the book's 3× safety check is 1.25 req/s.
  `pa capacity rps --users 300 --requests-per-user 20 --per day --active-hours 12 --peak-share 0.5 --peak-hours 2`
- **Events:** about 240 events a day (a generous 60 loans × 2 loan events × 2) is **0.0056 messages/s**.
  `pa capacity rps --requests-per-day 240 --active-hours 12`
  - The in-process bus in `toolshed/shared/events.py` handles that without noticing. Kafka is built for volumes many orders of magnitude larger.
- **Availability gets worse, not better.** Borrowing a tool calls catalog and billing synchronously (`toolshed/loans/api.py:68,73`). As three services that each manage 99.5%, the borrow path drops to **98.51%**: about 5 days 11 hours of allowed downtime a year, against 1 day 20 hours for one unit at 99.5%.
  `pa sla composite --expr "serial(99.5, 99.5, 99.5)"`, `pa sla downtime --availability 99.5`
  - This is an illustration that assumes independent failures.

### The book's test: `pa decide deployment` → `single-unit`
- **0 of the 6 factors are present.** The book's rule needs at least 2 before splitting pays off.
  - Load is small (MS1).
  - One small VM is nowhere near its limit (MS2).
  - Change frequency (MS3) is unknown because there's no git history in this folder.
  - No module is a hotspot (MS4).
  - Billing stores only amounts, no card data, so no module needs a stricter security tier (MS5; `toolshed/billing/domain/model.py:54-61`).
  - You are one team of four (MS6).
- **Counter-forces:** three score the maximum: average numbers, a single team, and running your own infrastructure. Volatile requirements and a short deadline are absent. Lack of distributed experience and a budget cap are partly present (assumed). Three or more strong counter-forces keep the monolith (plugin default).
- **Heavy-operation exception:** doesn't apply. Loans are short operations.
- **Readiness: 0 of 8 gates (0%).** There is no central logging or tracing, no broker, no outbox/inbox/DLQ, no gateway, a single SQLite database, and nobody to run Kafka. The book wants a broker on 3 instances once units are separate processes. The 0/1/2 scores, the readiness percentage and the verdict names are plugin defaults.
- **Extraction candidates: none.** Loans talks to catalog and billing on every borrow. The book says chatty modules should be merged, not split.

### The code isn't ready to be cut either
Splitting today would produce a distributed monolith, because three boundaries already leak:
- `toolshed/loans/infrastructure/repository.py:77` JOINs `catalog.tools`, catalog's table. As separate services, that becomes a shared database.
- `toolshed/billing/infrastructure/tool_rates.py:10` imports catalog's private repository.
- `toolshed/loans/api.py:9` and `toolshed/billing/api.py:19-20` import each other, so the two modules form a cycle.

### What I'd do instead
Each step is small, keeps you on one VM, and makes a later split cheap if it is ever needed:
1. **Keep one deployable** (ADR-0001 already chose this) and record that you looked at Kafka and microservices and why you said no for now.
2. **Fix the three leaks above** so every module talks only through `api.py`/`events.py`. Add a small architecture test in CI so they stay fixed. ADR-0001 already names facades and events as "the seam" for extraction; this makes that true.
3. **Keep the in-process bus.** Add a per-module outbox only when lost events stop being rare. ADR-0002 already plans for that.
4. **If the real goal is learning Kafka,** a side project is a cheaper place than the library's production system. `/pragmatic-arch:kata` lets you practise exactly this kind of split-or-not decision.

**Revisit triggers.** Any of these would put Kafka and service extraction back on the table:
- A second team.
- One module taking ≥ 50% of the traffic.
- One module changing ≥ 2× the median while every release ships the rest.
- A stricter security tier for one area (for example, card payments in billing).
- Whole-app scaling costing more than extracting a hot module.

The first extraction would then be **notifications**. It mostly consumes loan events, plus one daily call from the overdue job (`toolshed/app.py:34`), and ADR-0001 already names it as the likely first extraction.

### What I did and what I assumed
- **Wrote** `docs/architecture/deployment-answers.json`. It is the evidence behind the verdict, and you can re-run `pa decide deployment --answers` on it.
- **Changed nothing else.** No code, no Kafka config, no ADR yet.
- **Assumed:** no Kafka/microservices experience on the team, no deadline, and a tight hosting budget ("cheap to host (one small VM)", ADR-0001).
- **Your numbers vs the ADR:** you said 4 people and ~300 members; ADR-0001 says 3 volunteers and ~600 members. The verdict is the same either way, but tell me which is current.

### Two questions
1. What problem made you think of Kafka: slow pages, lost e-mails or invoices, people stepping on each other's code, or something else? If there is one, I'll fix that problem directly.
2. Does anyone on the team already run Kafka or microservices in production?

**Next step:** if you agree, I'll record **ADR-0004 "Keep a single deployment unit; no message broker until a revisit trigger fires"** with `/pragmatic-arch:adr new`. The rejected alternative will be "Kafka + four services" with the reasons above, and I'll write `docs/architecture/deployment.md` with the revisit triggers. If you still want to go ahead after this, the ADR records that choice instead and we start with notifications only, one module at a time, after the readiness gates.

## Plugin defects observed

Ordered by impact.

1. **There is no guidance for "the user asked to start something the method rejects".**
   - Where: `skills/deployment-strategy/SKILL.md:56-84` and `skills/messaging-reliability/SKILL.md:41-64`.
   - What happens: both procedures assume a neutral decision. Neither says what to do when the user says "go ahead and start" with microservices or Kafka:
     - whether to refuse or comply;
     - whether to write `deployment-answers.json`, `deployment.md` or an ADR without consent;
     - how to phrase the pushback.

     `deployment-strategy` step 10 says "Record: ADR via `pa adr new "Deploy as a single unit (modular monolith)"`" unconditionally. That would contradict the user's explicit request and duplicate the existing ADR-0001.
   - Fix: add a "When a split or broker is requested without evidence" subsection:
     - (a) Don't start.
     - (b) Compute load and run `decide deployment`.
     - (c) Show the numbers and the six-factor count.
     - (d) Ask what problem drives the request.
     - (e) Offer the ADR, recording whichever decision the user makes. If an ADR already covers it, extend or supersede it.
2. **The pragmatism-challenge reference isn't reachable from the skills that trigger.**
   - Where: `skills/architecture-journey/SKILL.md:126-127`, which says to read `principles.md` "before recommending any component, split … or when a proposal needs a pragmatism challenge".
   - What happens: on this prompt only `deployment-strategy` and `messaging-reliability` trigger, and neither links `principles.md`. So the 12 guardrails, including "never another company's choice", are absent exactly when they're most needed. The hook nudge only half-compensates.
   - Fix: link `principles.md` from the "Read when…" sections of `deployment-strategy`, `messaging-reliability`, `scaling-ladder` and `evolutionary-architecture`.
3. **An all-unanswered decision looks certain.**
   - Where: `scripts/pragmatic_arch/decide/deployment_matrix.py:649`.
   - What happens: with no docs blocks, `--from-docs` prints **Verdict: `single-unit`** and "0 of 6 factors present" in the Why section. The fact that every answer is missing appears only in the last "Inputs" line. That contradicts `references/answers-schema.md:65-66` ("the verdict never looks more certain than the inputs").
   - Fix: when every answer is unanswered, print "0 of 6 factors **answered**", mark the verdict "provisional (no inputs)", and put the docs problem at the top.
4. **Provenance labels contradict the reference.**
   - Where: the catalogue in `scripts/pragmatic_arch/decide/deployment_matrix.py:185,190`, compared with `skills/deployment-strategy/references/scoring-matrices.md:13-14` and `SKILL.md:43-46`.
   - What happens: the catalogue tags **MM4** ("No distributed-systems experience") and **MM6** ("Short deadline") as `plugin-default`. The reference says MM1–MM5 are the book's, and MM6/MM7 come from the book's running case, with only the 3-month cut-off a plugin default. MM7, from the same source as MM6, is tagged `book`. A model that copies the labels into an ADR, as instructed, propagates the inconsistency.
   - Fix: tag MM4 as `book`, and MM6 as `book` with the cut-off as `plugin default`.
5. **Revisit triggers aren't project-specific.**
   - Where: the revisit-trigger list in `decide deployment` output.
   - What happens: the triggers are the generic catalogue texts, for example "MS1 Known numbers: … (e.g. about 1M heavy users)". `deployment-strategy/SKILL.md:20-21` requires "a metric and a threshold" for this project. For Toolshed (0.42 req/s peak), "about 1M heavy users" is a meaningless trigger. I had to write project triggers by hand.
   - Fix: derive the thresholds from the answers file. For example, use 10× the stated peak RPS, "a second team" when MS6 evidence says one team, and module traffic share ≥ 50%.
6. **A single-analyzer scan renders a full "clean review".**
   - Where: the review renderer in `scripts/pragmatic_arch/review.py`, invoked by `pa scan history`.
   - What happens: in a folder without git, `pa scan history` prints the whole 9-step "Architecture review" table of zeros with "_No findings._", and only then "history: skipped". Skimmed, it reads like a clean review.
   - Fix: for `scan <single analyzer>`, print just that analyzer's section. When an analyzer is skipped, say so first, and consider exit code 3 (skipped) rather than 0.
7. **The answers file is written into the repo with no opt-in.**
   - Where: `skills/deployment-strategy/SKILL.md:71-73`.
   - What happens: the skill always writes `docs/architecture/deployment-answers.json` into the user's repo, even for a quick feasibility check the user didn't ask to persist.
   - Fix: say "write to `docs/architecture/` if the project is opted in and the user wants the evidence kept; otherwise pass a temp file".
8. **Missing-facts guidance is split across skills.**
   - Where: `skills/deployment-strategy/SKILL.md:58-60` ("Ask only for missing facts: contexts, users, RPS …, skill matrix, infra team, budget, deadline, regulation") and `skills/architecture-journey/SKILL.md:16-18`, hard rule 2.
   - What happens: the deployment skill lists ten facts to ask about, but never says what to do when the user wants an answer now. The journey skill's "write the assumption down explicitly as an assumption" rule lives in a skill that doesn't trigger here.
   - Fix: copy the "state assumptions explicitly and proceed" rule into `deployment-strategy`.
9. **No load-estimation recipe for "N members".** The `capacity-and-sla` rows assume DAU and requests per user are known. There is no guidance for back-office systems where members don't use the app directly. I picked a deliberately pessimistic upper bound and labelled it.
   - Fix: add a "pessimistic bound" recipe to `references/traffic-and-instances.md` and the SKILL: every member daily × N requests, peak share 0.5.
10. **The UserPromptSubmit nudge is generic.** It names skills and asks for "a named driver with a measurable target", but doesn't remind Claude of the concrete book rule (at least 2 of 6 factors, one unit by default) or to check the existing ADRs. It's fine as a nudge.
    - Fix: optionally add "check the six factors with `pa decide deployment`; this repo's ADR-0001 already chose a modular monolith" when the decision log contains a deployment ADR. The SessionStart facts already know this.
