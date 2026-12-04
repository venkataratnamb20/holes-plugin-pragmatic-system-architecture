# The developer carousel

## What

A daily meeting for engineers only, where technical questions are raised and settled.
It is voluntary, has no leader, stays casual, and every topic ends in a decision or an
action. Typical topics: architecture, code structure, patterns, implementation problems,
strategies, security issues.

## Why

Without it, technical questions wait for a pull-request review or a retrospective, and the
cost shows up later:
- **long solo work → PR bottleneck**: a rewrite after review, many review rounds;
- **late validation**: a security flaw found weeks after merge;
- **deferred problems**: an issue parked for the retro is forgotten until, say, growing test
  time makes builds time out and blocks the team for a day;
- **knowledge silos**: always assigning the one person who knows an area.

Agreement among eight people is usually more reliable than agreement between two. The
carousel complements PR review, swarming, pair and mob programming and retrospectives; it
is not a silver bullet.

## How

- **When**: daily, early (7–8 am), before other meetings. **How long**: 30–60 minutes.
- **Who**: technical people only; no leader, equal voices. Drop in when you like, get called
  in when needed, leave when a topic doesn't concern you.
- **Opening**: anyone raises a topic ("anything new since yesterday?", a database design
  doubt, an urgent vulnerability). If starting feels awkward, rotate a "starter" role.
- **Topic examples**: validating a pattern choice; checking a feature's direction before
  going further; a problem someone has been stuck on for half a day; brainstorming a fix
  for a security leak; sharing an article and planning how to adopt it; choosing between
  two coexisting approaches.
- **Per topic**: finish it before the next; collect opinions and options; vote in rounds;
  turn the result into a plan (what, who, when).
- **Ending**: no topics → finish or stay to chat; out of time → continue tomorrow;
  critical or blocking topic → extend, or continue in a smaller group and update everyone
  the next day.

## Round-based voting

1. Collect the options and vote.
2. Remove the option with the fewest votes; vote again.
3. A majority wins; plan how and when to implement it.
4. On a tie, restate the arguments for and against each remaining option, then vote again.
5. Still tied → use one tie-breaker:
   - trust a key member's judgement;
   - run a time-boxed spike of option A with B as the fallback;
   - bring in a deciding vote from another team;
   - roll a die.

Example: three options score 3/3/2 → drop the 2 → the rerun is 4/4 → re-argue → tie-breaker.

Absent members accept the outcome; a critical objection goes to the next carousel.
Decisions with architectural weight also become ADRs (the `architecture-decision-log`
skill).

## Anti-patterns

- **Mandatory carousel**: kills its value. Keep it voluntary; drop it if the team sees none.
- **A leader running it**: voices stop being equal.
- **Topics without an outcome**: every topic ends in a decision, an action, or an explicit
  carry-over.

## When to suggest it (signals)

- PRs open for days or with repeated change requests; very large diffs.
- `HIS-SILO` findings (one author owns most commits in a directory) or single-person
  CODEOWNERS entries.
- CI duration creeping up; recurring "parked" items in retros.

## Carousel decision log (plugin template)

| Date | Topic (raised by) | Options | Votes per round | Tie-breaker | Decision | Action, owner, when | Carried over? |
|---|---|---|---|---|---|---|---|
