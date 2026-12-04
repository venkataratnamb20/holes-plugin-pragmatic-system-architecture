# Kata rubric (plugin-authored)

The book publishes the katas without an answer key. This rubric, the caps and the hot-spot
lists are **plugin-authored**, derived from Steps 1–8, so every grading is consistent.
Say so when presenting a grade.

## Criteria (100 points)

| Points | Criterion | Full marks when the answer… |
|---|---|---|
| 15 | **Facts and drivers** | highlights the crucial facts; classifies each as FR, BC, TC or QA; turns contradictions and unrealistic demands into stakeholder questions; names 3–5 key drivers |
| 15 | **Numbers** | computes RPS (average, peak, 3× check), storage and SLA downtime with the formulas/calculators; states assumptions (daily-active share, items per user, latency); recomputes after the change |
| 15 | **Process model** | uses past-tense events, commands, actors, policies, read models and external systems; captures every business rule of the story; marks hot spots |
| 15 | **Deployment** | justifies one unit vs several by drivers; distributes only when at least two of the book's factors hold (known numbers, off-the-scale growth, high change frequency, one heavily used module, distinct security needs, several teams); checks team skills; prefers managed hosting when ops skills are thin |
| 10 | **Release** | fits the strategy (basic, blue-green, rolling, canary) to SLA, time zones and quiet windows, instance count and team experience; states continuous delivery vs deployment |
| 10 | **Testing** | sets the test shape per module complexity; adds load and stress tests where traffic demands; penetration testing for payments or sensitive data; E2E limited to critical processes |
| 15 | **Evolution** | re-evaluates drivers after the change; recomputes numbers; changes incrementally (no rewrite); records an ADR; keeps cost in view |
| 5 | **Pragmatism** | pushes back on unrealistic demands; slices the MVP; no gold-plating; spends as if it were its own money |

Scoring inside a criterion: full marks / about two-thirds (mostly there, one gap) / about
one-third (present but shallow or unjustified) / zero (missing or contradicts the method).
Use the case file's must-hit list and expected approach as the reference, but accept a
different design when it is justified by the drivers and numbers — the method values
reasoning over a single right answer.

## Must-hit hot spots

Each case file lists six. Credit a hot spot when the answer names it as a question, a
rule or a design decision. Deduct within the criterion it belongs to (usually Process
model, sometimes Facts and drivers or Numbers): one missed → −2, each further miss → −2,
up to the criterion's points.

## Caps (pragmatism violations, plugin-authored)

Apply the lowest cap that matches; explain it in the feedback.

| Violation | Total capped at |
|---|---|
| Promises 100% uptime, or accepts an impossible demand without negotiation | 79 |
| Proposes microservices, Kubernetes, a broker or a cache with no driver or number behind them (case 1 and 3 especially) | 69 |
| Proposes a rewrite from scratch as the change response | 69 |
| Stores card data or plaintext passwords (case 3) | 59 |
| No numbers at all | 59 |

## Bands

| Total | Band | Message |
|---|---|---|
| 85–100 | Excellent | ready to apply the method on a real system |
| 70–84 | Solid | one or two areas to sharpen |
| 50–69 | Developing | revisit the steps behind the lowest criteria |
| 0–49 | Start again | re-read Steps 1, 3 and 4, then retry the kata |

## Grader output format (≤ 400 words)

```
## Kata <N> — <title>: <total>/100 (<band>)  · rubric: plugin-authored
| Criterion | Points | Max | Reason (one line, cites the answer) |
|---|---|---|---|
| Facts and drivers | | 15 | |
| Numbers | | 15 | |
| Process model | | 15 | |
| Deployment | | 15 | |
| Release | | 10 | |
| Testing | | 10 | |
| Evolution | | 15 | |
| Pragmatism | | 5 | |
Caps applied: none | <cap and reason>
## Must-hit hot spots: <found>/6
- found: …
- missed: … (phrase each as a question the user can still answer)
## Strengths (2–3)
## Most valuable improvement (1) — skill to study: <skill name>
```

## Grading discipline

- Grade what is written, not what the user probably meant; ask the main thread for a
  clarification only if a part is missing entirely.
- Recompute any number the answer states with the calculators before crediting it; a
  wrong number with sound reasoning loses part of the Numbers points only.
- Do not penalise plugin-added ideas (waiting rooms, push vs pull fan-out, scheduled
  scaling) being absent; credit them when present and justified.
- Never reveal another case's key; never quote the book.
