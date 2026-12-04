# The ten lessons as review prompts

The book closes by collecting its lessons into a code of conduct. Paraphrased below, each
with the question to ask of a proposal, an ADR, a plan or a review — including this
plugin's own recommendations.

| # | Lesson | Review prompt | Red flag → response |
|---|---|---|---|
| 1 | Give architecture enough time; it pays back in adaptability and lower maintenance cost | Was time reserved for the architectural work this needs, and is that time defended? | "We'll design it later" on a hard-to-reverse choice → schedule the design work and an ADR now |
| 2 | Build a positive environment: be helpful, treat people as equals, don't micromanage | Does the process give every engineer a voice (carousel, reviews)? | Decisions imposed without discussion → bring them to the carousel |
| 3 | Ask why first, even about settled decisions | What problem does this solve, and is the reason still valid? | No stated problem → ask for it before evaluating the solution |
| 4 | Learn from others' wins and mistakes, then find your own approach | Is this copied from another company or a talk? Does their context match ours? | "Big company X does it" → compare scale, team and budget explicitly |
| 5 | Understand your environment: people, how product decisions are made, infrastructure, release cadence, budget | Does the proposal fit the team's skills, ops capacity, cadence and budget (environment.md)? | Requires skills nobody has → training plan, or a simpler option |
| 6 | Every proposed change needs a measurable benefit | What number improves, by how much, by when? (e.g. maintenance cost down 15% a month) | No number → ask for one; no baseline → measure first |
| 7 | Spend as if it were your own money | Is this component worth its cost (e.g. doubling infrastructure spend)? What share of the running cost is it? | Shiny component with no cost estimate → `economics component-share` and an ADR |
| 8 | A rewrite from scratch is almost never a good idea; old systems hold hidden, undocumented knowledge | Is this a rewrite in disguise ("v2", new repo, big bang)? | Rewrite proposed → incremental evolution, one module at a time |
| 9 | No blame; post-mortems focus on prevention | Does the incident write-up name systemic fixes rather than people? | Blame language → rewrite as a blameless post-mortem |
| 10 | Choose tools for current needs, keep options open | Is this sized for today's users (not 100,000 when we serve 1,000)? Does it close future options? | Oversized tooling → the simplest tool that meets today's numbers, with a revisit trigger |

## Using them

- Run the table against every architecture proposal before recommending it; quote the
  lesson number when you push back.
- In reviews of existing systems, lessons 6, 7, 8 and 10 catch most over-engineering;
  lessons 1 and 3 catch most under-evolution.
- Signals in a repository: a "v2" rewrite branch or repo (lesson 8); ADRs without numbers
  (lesson 6); infrastructure with no ADR or cost note (lessons 7 and 10); post-mortems
  naming people (lesson 9).
- The book also urges readers to keep learning and to question experts, the book included:
  context decides.
