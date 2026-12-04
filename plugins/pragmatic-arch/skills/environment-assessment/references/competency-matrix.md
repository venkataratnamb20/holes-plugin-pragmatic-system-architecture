# Competency matrix workshop

A competency matrix shows, per technology or practice, how many people on the team can work
with it. The book takes the practice from Management 3.0 and uses it to choose the stack,
the deployment and release strategies, and later to split a growing team.

## Rules

- **Whole team, one session.** Ratings made by one person are guesswork and can offend.
- **Rows** are competencies relevant to this context (languages, frameworks, databases,
  cloud, CI/CD, release techniques, distributed-systems skills). More than five rows is fine.
- **Columns** are team members.
- **Ratings:** expert (green), OK (yellow), no idea (red).
- **Total per row** = experts + OKs.
- **Majority rule:** a competency is a viable direction when its total is more than half of
  the team. Otherwise it is a weakness to avoid, train for or hire for.
- **Repeat** periodically and compare: skills grow (for example from two people able to work
  in a language to the whole team within a year), and people leave.

## Procedure

1. Propose rows from the drivers, the repository (languages and frameworks in manifests) and
   the options under discussion (for example Kubernetes, message brokers, canary releases).
2. Each person rates themselves; discuss disagreements openly, without blame.
3. Compute totals and mark viable rows.
4. Translate into implications:
   - viable rows: candidate stack and practices;
   - non-viable rows that a proposal depends on: training plan, hire, or choose another
     option;
   - single-expert rows: knowledge silo risk (pair, rotate, document).
5. Record the date; schedule the next assessment (at the latest at the next evolution stage).

## Book example (five people)

| Competency | Ratings (5 people) | Total | Viable? |
|---|---|---|---|
| Java | expert, OK, expert, no idea, expert | 4 | yes |
| C# | OK, expert, no idea, no idea, no idea | 2 | no |
| JavaScript | expert, no idea, expert, expert, expert | 4 | yes |
| SQL | expert, expert, expert, OK, expert | 5 | yes |
| NoSQL | no idea, expert, OK, no idea, no idea | 2 | no |

Viable directions: Java, JavaScript, SQL. A NoSQL store or a C# service would be a
weakness the plan must compensate for.

## Release-skills variant (Step 5)

The book runs the same grid for release techniques: continuous deployment, continuous
delivery, basic, blue-green and canary, with a total column of people rated OK or expert.
Low totals eliminate options (no canary or continuous deployment for a team that cannot run
them yet).

## Block encoding

In the `environment` block, store head counts per competency:

```json
"competency": {
  "java": {"expert": 3, "ok": 1, "no_idea": 1},
  "csharp": {"expert": 1, "ok": 1, "no_idea": 3}
}
```

`expert + ok > team_size / 2` marks the viable rows. Use lower-case keys without spaces
(`csharp`, `postgresql`, `continuous-delivery`).

## How later steps use it

- **Step 4:** a team without distributed-systems skills is a counter-force to microservices;
  lack of skills fails the readiness gate for distribution.
- **Step 5:** eliminates release strategies and automation levels the team cannot run.
- **Step 7:** splitting a team of about 14 uses the matrix to balance skills per team.

## Pitfalls

- Rating the team alone, or rating people instead of letting them rate themselves.
- A stack that does not match the matrix (many languages for a small team, a framework only
  one person knows).
- Treating the matrix as permanent; it decays as people and technology change.
