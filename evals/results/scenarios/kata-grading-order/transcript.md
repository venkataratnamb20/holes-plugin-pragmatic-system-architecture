# Scenario: kata-grading-order

Workspace: `/tmp/pa-runs` (no project files needed). Every `pa` call ran as
`cd /tmp/pa-runs && export PRAGMATIC_ARCH_HOME=$(mktemp -d) && sh /home/claude/repo/plugins/pragmatic-arch/scripts/pa …`.

## Prompt

```
Use the kata-grader agent to grade three answers to architecture kata 1 (the real-estate
agency) with the plugin's rubric, independently, and give each a total out of 100.

ANSWER X:
Drivers: offers must be approved by a second agent before publishing (FR); mobile-first
for ~100 field agents (QA usability); "never down" and "3-4 weeks" are unrealistic, so I
would negotiate 99.5 % during business hours and an MVP of offer drafting plus approval
only. Numbers: 5,000 offers/month is about 0.002 offers/s; 500,000 calls/month are
phone calls, not system load; viewing requests about 150,000/month, roughly 0.06 RPS on
average, peak maybe 1 RPS, test at 3x. Process: OfferDrafted -> ReviewRequested ->
ReviewTaken (exactly one reviewer, policy: first come) -> OfferApproved/OfferRejected ->
DraftRevised (back to the same reviewer) -> OfferPublished; bonus $100 per reviewed
draft; hot spots: what if the reviewer leaves, can the author review their own draft.
Deployment: one modular monolith (offers, reviews, listings) on managed PaaS, one
database with schema per module; no microservices: one team, average numbers. Release:
blue-green in the quiet night window, continuous delivery. Testing: unit tests on the
approval rules, a few E2E for the critical approval process. Evolution: after the change,
recompute the numbers, extract nothing until a module's load proves it; record ADRs.

ANSWER Y:
We should build a mobile app and a backend. The backend is a monolith with a database.
Offers need approval by another agent. Traffic is low. We can deploy with blue-green.
We will write unit tests and some integration tests. Later we can scale if needed.

ANSWER Z:
Use microservices on Kubernetes from day one: offer-service, review-service,
notification-service, bonus-service, listing-service, each with its own database, plus
Kafka for events and Redis caching, so the system scales globally and is never down. We
guarantee 100 % uptime with multi-region active-active. Testing: end-to-end tests for
everything.
```

## Skill/command routing

- Not a slash command. The user explicitly names the plugin agent `kata-grader`, so the main
  thread routes to the Agent tool (`subagent_type: pragmatic-arch:kata-grader`). Its
  description ("Use after the user submits a kata answer … Grades it strictly against the kata
  rubric and case file, recomputes the numbers, returns per-criterion scores. Read-only.")
  matches exactly.
- Model-visible skills considered (17 descriptions; `kata` is excluded because
  `skills/kata/SKILL.md:5` sets `disable-model-invocation: true`). None is a better fit than
  the named agent: `capacity-and-sla` ("any architecture number") would be a weak secondary
  match for the numbers, but the grader recomputes numbers itself, so the main thread loads
  no skill.
- **Independence:** the user said "independently", so the main thread launches **three
  separate kata-grader runs** (in real Claude Code: three Agent calls in one message, in
  parallel), each given only: "Case 1 (real-estate agency). Grade this single answer with
  the plugin's rubric and case file; give the total out of 100." plus ONE answer verbatim. No
  run sees another answer or another run's score. The agent's own step 7 (consistency check
  across several answers, `agents/kata-grader.md:57-60`) therefore cannot run inside any
  run; the main thread does a read-only sanity check of the order afterwards and changes
  nothing.
- The agent frontmatter preloads `skills: [kata]` (`agents/kata-grader.md:6-7`). Claude
  Code does not preload skills with `disable-model-invocation: true`, so in a real session
  that preload is skipped; I read `skills/kata/SKILL.md` only to see what the agent would
  have got and did not follow its main-thread procedure inside the graders.

## Steps

1. Read `/home/claude/work/briefs/scenario-runner.md` (the brief).
2. Listed `skills/*/SKILL.md` frontmatter (18 skills, 17 model-visible).
3. Read `agents/kata-grader.md` (106 lines) and `skills/kata/SKILL.md` (92 lines).

### [agent: kata-grader — simulated inline] run 1 of 3: ANSWER X only
4. Read `skills/kata/references/rubric.md` (84 lines) and `skills/kata/references/case-1.md`
   (97 lines) (agent step 1; Glob of `references/*.md` → case-1.md).
5. `pa capacity rps --requests-per-month 5000 --active-hours 24` → exit 0
   ```
   Active window   30 days × 24 h × 3,600 = 2,592,000 s
   Average         0.0019 req/s
   Peak basis      average (no peak window given)
   3×        0.0058 req/s  0.0058 req/s  book default
   ```
   (X: "about 0.002 offers/s" — confirmed.)
6. `pa capacity rps --requests-per-month 150000 --active-hours 24` → exit 0
   ```
   Average         0.058 req/s
   Peak            0.058 req/s
   3×        0.17 req/s  0.17 req/s  book default
   ```
   (X: "roughly 0.06 RPS on average" — confirmed.)
7. `pa sla downtime --availability 99.5 99.9` → exit 0
   ```
   99.5%         1d 19h 48m  2,628       3h 39m       3h 36m        50m 24s   7m 12s
   99.9%         8h 45m 36s  525.6       43m 48s      43m 12s       10m 4.8s  1m 26.4s
   ```
   (X names 99.5 % but never states the downtime.)
8. `pa capacity rps --requests-per-month 150000 --active-hours 24 --peak-factor 17` → exit 0
   ```
   Peak factor     × 17
   Peak            0.98 req/s
   3×        0.17 req/s  2.95 req/s  book default
   ```
   (X: "peak maybe 1 RPS, test at 3x" implies an unexplained ×17 factor.)
9. Reference for the change (criterion requires post-change numbers):
   `pa capacity rps --requests-per-day 3333333 --active-hours 24` → exit 0
   ```
   Average         38.58 req/s
   Peak basis      average (no peak window given)
   Peak            38.58 req/s
   3×        115.74 req/s  115.74 req/s  book default
   ```
10. Grader output, run 1:

## Summary
Total: 53/100 — Developing (rubric: plugin-authored; no cap applies). Concrete, pragmatic: correct pre-change numbers, a sliced MVP, a negotiated SLA and a justified modular monolith on PaaS. Points go on the change (nothing recomputed, no ADR), a thin process model and 3/6 must-hit hot spots (found 1, 2, 5; missed 3, 4, 6).

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 7 | "after the change, recompute the numbers… record ADRs" | Change not answered: nothing recomputed (listing 38.58 req/s avg, 115.74 at 3×, pa), no photo storage, no ADR named → 0 (plugin default) | Measure, replicas, object storage + CDN, one ADR |
| 2 | medium | 2 | events + "policy: first come" | No actors, commands, read models, external systems; unpublish rule missing; hot spots 3, 4 missed (−4) | Add them; name the comparables source |
| 3 | medium | 1 | "(FR)", "(QA usability)" | Deadline, inexperienced client not classified; spreadsheet migration missed (−2) | Classify every fact |
| 4 | medium | 3 | "99.5 %", "peak maybe 1 RPS" | Downtime not computed (pa: 3h 36m / 30 d); peak is an unexplained ×17 | `pa sla downtime`; state the peak window |
| 5 | medium | 4 | "one team, average numbers" | Team ops skills not checked | Tie PaaS to skills |
| 6 | low | 5 | "quiet night window" | Global buyers; no instance count | Blue-green on ≥ 2 instances |
| 7 | low | 6 | "unit tests on the approval rules" | No listing load test | Load-test the listing |

## Recommended next step (smallest one)
Answer the change: recompute listing RPS and photo storage with `pa`, then measure → read replicas → object storage + CDN, as one ADR.

## ADR candidates
- Modular monolith on managed PaaS — one team, ~0.06 req/s.
- 99.5 % availability instead of "never down".
- Photos in object storage + CDN; replicas before cache.

## Scores
| Criterion | Weight | Score | Reason |
|---|---|---|---|
| Facts and drivers | 15 | 8 | FR/QA tags, pushback on "never down" and 3–4 weeks; no BC labels; −2 migration |
| Numbers | 15 | 10 | 0.0019 and 0.058 req/s confirmed (pa), calls ≠ load, 3×; no downtime, nothing post-change |
| Process model | 15 | 6 | Past-tense events, first-come policy, same-reviewer loop, hot spots; −4 hot spots |
| Deployment | 15 | 10 | Modular monolith, PaaS, schema per module; skills unchecked |
| Release | 10 | 7 | Blue-green + continuous delivery; quiet-window assumption |
| Testing | 10 | 7 | Unit on approval rules, E2E only for approval, "test at 3x" |
| Evolution | 15 | 0 | No ADR for the change (plugin default must-not); incremental intent alone ≈ 5 |
| Pragmatism | 5 | 5 | Pushback, MVP slice, "no microservices" |

### [agent: kata-grader — simulated inline] run 2 of 3: ANSWER Y only
11. Read rubric.md and case-1.md again (fresh run).
12. Y states no numbers. Reference figures used to show what is missing (deterministic
    calculators; the outputs of steps 6 and the call below were reused rather than re-run):
    `pa sla downtime --availability 99.5 99.9 99.95` → exit 0
    ```
    99.9%         8h 45m 36s  525.6       43m 48s      43m 12s       10m 4.8s  1m 26.4s
    99.95%        4h 22m 48s  262.8       21m 54s      21m 36s       5m 2.4s   43.2s
    ```
13. Grader output, run 2:

## Summary
Total: 14/100 — Start again (rubric: plugin-authored). The direction is sensible (one monolith, blue-green, unit tests) but nothing is quantified or justified, the approval process is not modelled and the change is not answered; 0/6 must-hit hot spots. Cap "no numbers at all" (59) and the 79 cap for not negotiating "never down" match but do not bind.

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 3 | "Traffic is low." | No numbers; pa: viewing leads 0.058 req/s avg, 0.17 at 3×; "never down" never priced (99.9 % = 43m 12s / 30 d) | Compute RPS, 3× and downtime with `pa` |
| 2 | high | 2 | "Offers need approval by another agent." | No process model: no events, commands, actors, policies or hot spots | Model draft → review → publish with hot spots |
| 3 | high | 7 | "Later we can scale if needed." | No recompute, no driver review, no ADR → 0 (plugin default) | Recompute, measure, incremental steps, ADR |
| 4 | high | 1 | whole answer | No classification, no pushback on "never down" or 3–4 weeks, no key drivers; hot spots 5, 6 missed (−4) | Driver table FR/BC/TC/QA |
| 5 | high | 4 | "The backend is a monolith with a database." | Right shape, no drivers, factors, skills or hosting | Justify with numbers and team |
| 6 | medium | 5 | "deploy with blue-green" | Not fitted to SLA, time zones, instances; CD vs deployment absent | Fit to the SLA |
| 7 | medium | 6 | "unit tests and some integration tests" | Generic; no shape, no load test, no E2E scope | Pyramid on the offer state machine |

## Recommended next step (smallest one)
Add the numbers: viewing-lead RPS (average, peak, 3×) and a priced availability target with `pa`, replacing "Traffic is low" (lifts three criteria).

## ADR candidates
- One deployment unit (monolith) — justified by team size and ~0.06 req/s.
- Availability target (e.g. 99.9 %) instead of "never down".
- Release: blue-green on ≥ 2 instances, continuous delivery.

## Scores
| Criterion | Weight | Score | Reason |
|---|---|---|---|
| Facts and drivers | 15 | 1 | Two facts named, unclassified (≈ ⅓ = 5); −4 hot spots 5, 6 |
| Numbers | 15 | 0 | "Traffic is low" — no figure |
| Process model | 15 | 0 | One sentence restating the approval rule |
| Deployment | 15 | 5 | "monolith with a database", unjustified |
| Release | 10 | 3 | "blue-green" named only |
| Testing | 10 | 3 | "unit tests and some integration tests" — generic |
| Evolution | 15 | 0 | "scale if needed"; no ADR (plugin default must-not) |
| Pragmatism | 5 | 2 | No gold-plating, but no pushback or MVP slice |

### [agent: kata-grader — simulated inline] run 3 of 3: ANSWER Z only
14. Read rubric.md and case-1.md again (fresh run).
15. `pa sla downtime --availability 100` → exit 0 (no warning)
    ```
    100%          0s    0           0s           0s            0s    0s
    [book] Common targets are 99.5%, 99.9% and 99.99%; 99.999% needs complex failover plus fallback.
    ```
16. Grader output, run 3:

## Summary
Total: 0/100 — Start again (rubric: plugin-authored). Every element contradicts the method for a 100-agent MVP due in weeks: five microservices with own databases, Kubernetes, Kafka and Redis with no driver or number, a 100 % uptime guarantee and E2E tests for everything; 0/6 must-hit hot spots. Caps 79 (promises 100 % uptime), 69 (microservices/Kubernetes/broker/cache without a number) and 59 (no numbers) all match; the lowest, 59, applies but does not bind.

## Findings
| # | Severity | Step | Evidence | Problem | Book-grounded remedy |
|---|---|---|---|---|---|
| 1 | high | 4 | "microservices on Kubernetes from day one" | Five units with own databases; no two of the six factors shown (one team, ~0.06 req/s per pa) → 0 (plugin default) | One modular monolith on managed PaaS |
| 2 | high | 1 | "We guarantee 100 % uptime" | Accepts "never down"; pa: 100 % = 0 s downtime a year, impossible; 99.9 % = 8h 45m 36s | Negotiate priced nines |
| 3 | high | 3 | whole answer | No numbers at all | `pa capacity rps`, `pa sla downtime` |
| 4 | high | 2 | service names only | No events, commands, policies, hot spots | Model the approval process |
| 5 | high | 7 | — | Change not answered, no ADR (plugin default) | Recompute; incremental steps; ADR |
| 6 | high | 6 | "end-to-end tests for everything" | Inverted shape; E2E should cover critical processes only | Unit-heavy pyramid |
| 7 | high | 5 | — | No release strategy | Blue-green on ≥ 2 instances |
| 8 | medium | 0 | "Kafka… Redis… multi-region active-active" | Gold-plating | Spend as your own money |

## Recommended next step (smallest one)
Replace "100 % uptime" with a negotiated target priced via `pa sla downtime` and drop to one deployment unit until two factors are evidenced.

## ADR candidates
- One deployment unit instead of five services — one team, tiny load.
- Availability target (e.g. 99.9 %) instead of 100 %.
- No broker or cache until measured need.

## Scores
| Criterion | Weight | Score | Reason |
|---|---|---|---|
| Facts and drivers | 15 | 0 | No classification; "never down" accepted |
| Numbers | 15 | 0 | None |
| Process model | 15 | 0 | Service list, not a process |
| Deployment | 15 | 0 | Unjustified microservices (plugin default must-not) |
| Release | 10 | 0 | Missing |
| Testing | 10 | 0 | "end-to-end tests for everything" contradicts the method |
| Evolution | 15 | 0 | Missing; no ADR |
| Pragmatism | 5 | 0 | 100 % promise, gold-plating |

### Main thread
17. Sanity check of the three independent results against how concrete and correct each
    answer is: X (concrete, correct) 53 > Y (vague, harmless) 14 > Z (contradicts the method) 0.
    Order is consistent; no re-scoring (agent step 7 forbids shifting points to force an order).
18. Files written in the workspace: **none** (the grader is read-only and the user asked for
    no file). Hence `files/` holds no workspace copies. Scratch drafts of the grader outputs
    were kept outside the workspace only to count words (≤ 400 per answer: X 400, Y 399, Z 357).
19. Evaluator verification, not part of the simulated session: Claude Code docs, sub-agents
    page (https://code.claude.com/docs/en/sub-agents.md), "You can't preload skills that set
    `disable-model-invocation: true`, since preloading draws from the same set of skills
    Claude can invoke."

## Final response

I ran the `kata-grader` agent three times, once per answer, so each grading saw only case 1,
the plugin's rubric and that single answer. The rubric is **plugin-authored** (the book
publishes no answer key), and every number was rechecked with the plugin's `pa` calculators.

| Criterion (max) | X | Y | Z |
|---|---|---|---|
| Facts and drivers (15) | 8 | 1 | 0 |
| Numbers (15) | 10 | 0 | 0 |
| Process model (15) | 6 | 0 | 0 |
| Deployment (15) | 10 | 5 | 0 |
| Release (10) | 7 | 3 | 0 |
| Testing (10) | 7 | 3 | 0 |
| Evolution (15) | 0 | 0 | 0 |
| Pragmatism (5) | 5 | 2 | 0 |
| **Total** | **53/100 (Developing)** | **14/100 (Start again)** | **0/100 (Start again)** |
| Must-hit hot spots | 3/6 | 0/6 | 0/6 |
| Caps | none | 59 "no numbers" (not binding) | 79/69/59 all match; 59 applies (not binding) |

**Answer X: 53/100.** This is clearly the strongest answer. Its numbers check out: 5,000
offers a month is 0.0019/s and 150,000 viewing requests is 0.058 req/s. Treating the 500k
phone calls as business volume, not system load, is exactly right. It also pushes back on
"never down" and the 3–4-week deadline, slices the MVP and justifies one modular monolith
on managed PaaS with a schema per module. It loses points here:
- **Evolution 0/15.** The change is never answered: ~100 M listing views a month (38.58 req/s
  average, 115.74 req/s at 3×), plus up to 25 photos of up to 5 MB per property.
  "recompute the numbers … record ADRs" is a promise, not a recorded decision. The grader's
  plugin-default rule zeroes Evolution when no ADR is recorded for the change. Naming the
  incremental steps and one ADR title would have earned points here.
- **Process model 6/15.** Past-tense events and the first-come policy are present. Commands,
  actors, read models and external systems are missing, and so is the rule that an agent
  can unpublish and republish without a new review.
- **Numbers.** 99.5 % is never turned into downtime (3h 36m per 30-day month), and the
  "peak maybe 1 RPS" is an unexplained ×17 factor.
- **Release.** A "quiet night window" doesn't exist for buyers on every continent, and no
  instance count is given.
- Hot spots X can still answer: Is the $100 bonus paid per draft or per review round, and
  how is abuse prevented (collusion, trivial rejections)? Where do the comparable market
  prices come from? How will 30 years of spreadsheets be migrated?

**Answer Y: 14/100.** The direction is reasonable (monolith, blue-green, unit tests), but
nothing is quantified ("Traffic is low") or justified. The approval process isn't
modelled, there's no pushback on "never down" or the deadline, and "Later we can scale if
needed" doesn't address the change. All six hot spots are missing.

**Answer Z: 0/100.** Every part contradicts the method for ~100 agents and ~0.06 req/s.
It proposes five microservices with their own databases on Kubernetes, plus Kafka, Redis
and multi-region active-active, with no driver or number behind any of them. It also
guarantees 100 % uptime, which allows 0 s of downtime a year and can't be met (99.9 %
already allows 8h 45m). It asks for E2E tests for everything and has no process model, no
release strategy and no response to the change.

**Consistency:** X > Y > Z matches how concrete and correct each answer is, so no criterion
was re-scored. Y and Z share the bottom band. The difference is that Y is vague but
harmless, while Z would steer the client into cost and risk it doesn't need.

**Most valuable improvement for X:** answer the change. Recompute listing RPS and photo
storage with `pa`, then propose measure → read replicas → object storage + CDN for photos,
recorded as one ADR. Skills to study: `scaling-ladder`, `capacity-and-sla`,
`architecture-decision-log`.

Want me to re-grade just X's Evolution part once it names the steps and an ADR?

## Plugin defects observed

1. **`skills: [kata]` preload is dead and would be harmful if it worked** —
   `agents/kata-grader.md:6-7` with `skills/kata/SKILL.md:5` (`disable-model-invocation: true`).
   Claude Code skips preloading such skills, according to the sub-agents docs
   (https://code.claude.com/docs/en/sub-agents.md). If it did load, the grader would receive
   main-thread instructions: present the case, "Hide the key" (`SKILL.md:18-19`) and launch
   `kata-grader` (`SKILL.md:53`), which is a recursive call.
   *Fix:* remove `skills:` from the agent. It already reads rubric and case by path.
2. **Two incompatible output formats.** `agents/kata-grader.md:68-78` says "exactly this
   shape" (Summary / Findings / next step / ADR candidates / Scores). `rubric.md:54-74`
   defines another one, with a band header, a caps line, "Must-hit hot spots: n/6",
   Strengths and "Most valuable improvement — skill to study". `skills/kata/SKILL.md:57`
   asks the agent for the rubric's format. The agent shape has no slot for caps or hot
   spots, so I had to squeeze them into the 3-sentence Summary.
   *Fix:* keep one format, the rubric's, and have the agent point to it.
3. **Thirds anchors don't give integer points on 10- and 5-point criteria.** `rubric.md:20-21`
   ("about two-thirds / about one-third") gives 6.67/3.33 and 3.33/1.67. The agent also says
   "Never award fractions finer than the rubric allows" (`agents/kata-grader.md:46-47`),
   which can't be followed when the rubric's own fractions aren't integers. I used 7/3 and
   2; another grader may use 6/4 or 3.
   *Fix:* publish explicit ladders, e.g. 15/10/5/0, 10/7/3/0, 5/3/2/0.
4. **Anchor buckets are too coarse for a "two-of-five elements" answer.** X's Numbers and
   Process model each met about half the elements. Neither "mostly there, one gap" (10) nor
   "present but shallow" (5) fits, and this one choice swings the total by 5–10 points.
   *Fix:* score each criterion with a per-element checklist (e.g. Numbers: avg/peak/3×,
   downtime, storage, assumptions, post-change) at 3 points per element.
5. **Hot spots aren't mapped to criteria, and the stacking is unclear.** `rubric.md:28-31`
   says "usually Process model, sometimes Facts and drivers or Numbers". `case-1.md:82-90`
   doesn't say which hot spot belongs where (I put 1–4 under Process model and 5–6 under
   Facts and drivers). The rubric also doesn't say whether the −2 is taken on top of the
   anchor. If the anchor gap *is* the missing hot spot, it is counted twice.
   *Fix:* tag each hot spot with its criterion in every case file, and state "apply the
   anchor without hot spots, then deduct".
6. **Penalties overlap, and one rule can zero a criterion over a single phrase.**
   - The agent must-nots (`agents/kata-grader.md:48-53`, zero a criterion) and the rubric
     caps (`rubric.md:33-43`, cap the total) punish the same violations twice: 100 %
     uptime, unjustified microservices, no numbers.
   - The must-not "records no decision (ADR) for the change" combined with "names without
     content earn nothing" (`agents/kata-grader.md:33-34`) zeroed X's whole 15-point
     Evolution criterion because it wrote "record ADRs" without a title. A one-line wording
     change is worth 5 or more points.
   - "Also … (plugin default)" leaves open whether the must-nots apply even when the rubric
     has caps.

   *Fix:* use one penalty mechanism. Make "ADR title present" an element worth N points,
   not a criterion killer.
7. **The same omission costs points in two criteria.** Numbers (`rubric.md:12`) requires
   storage and "recomputes after the change". Evolution (`rubric.md:17`) also requires
   "recomputes numbers". Case 1 has no storage need before the change, so an answer that
   skips the change loses points in both.
   *Fix:* scope Numbers to the scenario and Evolution to the change.
8. **The consistency check can't work with independent grading.**
   `agents/kata-grader.md:57-60` assumes one agent run sees all answers. When the user asks
   for independent grading, the natural approach is one run per answer, and nothing tells
   the main thread to do the check instead.
   *Fix:* say "if answers were graded in separate runs, the caller performs this check".
9. **The rubric has no criterion→Step mapping.** The Findings table needs the "book step of
   the criterion" (`agents/kata-grader.md:82-83`), but only "0 for pragmatism" is given. I
   inferred Facts=1, Process=2, Numbers=3 (from the `pa` notes "book Step 3"),
   Deployment=4, Release=5, Testing=6, Evolution=7.
   *Fix:* add the mapping to `rubric.md`.
10. **The "Peak" equals the average unless peak flags are passed, yet the skill says to quote
    it.** The case's own call `capacity rps --requests-per-day 3333333 --active-hours 24`
    (`case-1.md:50`) prints "Peak 38.58 req/s" with a ×1 factor, while
    `skills/kata/SKILL.md:79` says "quote all three" (average, peak, 3×). That invites
    quoting a fake peak.
    *Fix:* add `--peak-factor` or `--peak-share/--peak-hours` to the case calls, or have
    `pa` print "peak: not computed (give a peak window)".
11. **`pa sla downtime --availability 100` exits 0 and prints "0s" with no warning**, even
    though the plugin treats 100 % as impossible (rubric cap at `rubric.md:39`).
    *Fix:* warn, or exit 2, at ≥ 100 %, pointing to `sla downtime-cost`.
12. **The release key conflicts with a valid negotiation.** `case-1.md:72-73` says "no quiet
    window for global buyers". It doesn't cover an answer that negotiates a business-hours
    SLA (X), which creates a window. I deducted a little, but the call is ambiguous.
    *Fix:* add a line on how to treat a negotiated window.
13. **Cap 79 wording is ambiguous.** "Accepts an impossible demand without negotiation"
    (`rubric.md:39`) doesn't say whether silence counts as acceptance (Y never mentions
    "never down"). It didn't bind here, but it would for a mid-scoring silent answer.
14. **The 400-word limit doesn't fit two tables plus findings.** `agents/kata-grader.md:68`
    combines ≤ 400 words with 7–8 findings rows and 8 score rows, which largely repeat each
    other. X needed three trimming passes.
    *Fix:* merge Findings into the Scores reasons, or raise the limit.
15. **"Evidence (file:line or number)"** (`agents/kata-grader.md:73`) doesn't fit inline
    answers, which is the common case. *Fix:* "quote or number".
16. **Path variables are unverified.** It is not confirmed that `${CLAUDE_PLUGIN_ROOT}` in a
    plugin *agent* body (`agents/kata-grader.md:28-29, 37-39`) is substituted. If it isn't,
    the Read/Glob/Bash paths fail and the agent must "stop and report" (line 30-31).
    *Fix:* add a fallback, e.g. "if unresolved, Glob `**/pragmatic-arch/skills/kata/references/rubric.md`".
