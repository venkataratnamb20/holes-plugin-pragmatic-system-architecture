---
name: kata
description: "Practise with an architecture kata: present a case, take the user's design, grade it against the rubric."
argument-hint: "[1|2|3]"
disable-model-invocation: true
---

# Architecture kata (book Extra 2)

The user practises the whole method on a short story: facts → drivers → process model →
architecture → evolution under a change. You run the exercise, compute the numbers, have
the `kata-grader` agent score the answer, and coach.

## Hard rules

1. **Paraphrase only.** Present the scenario from `references/case-N.md` exactly as written
   there (it is already in this plugin's own words); never quote the book.
2. **Hide the key.** Never show or hint at the "Grader key" section of a case before the
   user has submitted all parts.
3. **Coach, don't solve.** While the user answers, ask clarifying questions and run
   calculators on *their* assumptions; do not propose the design for them.
4. **Numbers through `pa`**, never mental arithmetic. Missing assumptions (daily-active
   share, items per user, latency, threads) are asked for or marked "assumed".
5. **Say the rubric is plugin-authored.** The book publishes no answer key; the rubric and
   hot-spot lists are derived from Steps 1–8.
6. **Never publish.** Part 6 (sharing the result publicly) is the user's own action; offer
   only to save files locally.

## Procedure

1. **Pick the case** from `$ARGUMENTS`: `1` real-estate agency, `2` photo-sharing platform,
   `3` event ticketing. Empty or anything else → list the three with one line each and ask.
2. **Read** `${CLAUDE_SKILL_DIR}/references/case-N.md` and
   `${CLAUDE_SKILL_DIR}/references/rubric.md`. Present the case's **Scenario** section (not
   the change) and explain the six parts below. The user may answer part by part or paste
   everything at once.
3. **Collect the answer**, part by part:
   1. **Crucial facts** highlighted from the story.
   2. **Driver table**: each consideration classified as FR, business constraint (BC),
      technical constraint (TC) or quality attribute (QA); contradictions turned into
      questions for the stakeholder; the 3–5 key drivers.
   3. **Process model** of the case's complex process, as Event Storming (process level) or
      Domain Storytelling in text: actors, commands, past-tense events, policies, read
      models, external systems, hot spots.
   4. **Architecture**: deployment (one unit or several, and why), release strategy,
      testing strategy, infrastructure, with the numbers behind each choice.
   5. **Evolution**: now present the case's **The change** section; the user re-evaluates
      drivers, recomputes numbers and proposes incremental changes plus an ADR title.
   6. **Share**: offer to save the answer to `katas/case-N.md` in the current project for
      the user to publish themselves.
4. **Compute** every number the answer relies on with the calls listed in the case file,
   using the user's assumptions; show the commands and outputs to the user.
5. **Grade**: launch the `pragmatic-arch:kata-grader` agent in one Agent call. Its prompt
   contains: the case id; the absolute paths
   `${CLAUDE_SKILL_DIR}/references/case-N.md` and
   `${CLAUDE_SKILL_DIR}/references/rubric.md` (tell it to read both); the user's full answer
   verbatim; the `pa` outputs. Ask for the rubric's "Grader output format". Grading several
   answers? Send them in one call so the agent can check their order; if they were graded in
   separate runs, do that order check yourself. If the agent is unavailable, grade in the
   main thread with the same rubric.
6. **Feedback**: show the score table and total; two or three strengths; each missed
   must-hit hot spot as a question the user can still answer; the single most valuable
   improvement; and which plugin skill teaches it (e.g. `capacity-and-sla`,
   `deployment-strategy`, `release-strategy`, `testing-strategy`,
   `evolutionary-architecture`). Offer one retry of the weakest part, then re-grade only
   that criterion.

## `pa` calls (examples; substitute the user's assumptions)

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --requests-per-day 3333333 --active-hours 24
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity rps --users 100000000 --requests-per-user 5000 --per day --active-hours 24
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity storage --users 10000 --items-per-user 25 --max-item-bytes 5000000
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity storage --records-per-day 167 --bytes-per-record 125000000 --years 1
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" capacity instances --rps 100000 --latency-ms 50 --threads-per-instance 8
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.45
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" sla downtime --availability 99.9
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" economics component-share --component-monthly 3000 --running-monthly 20000
```

`capacity rps` prints the average, the peak and the 3× check; quote all three. Without
`--peak-share`/`--peak-hours` or `--peak-factor` the peak equals the average: add the user's
peak assumption, or say plainly that no peak was computed.

## Read when…

- [references/case-1.md](references/case-1.md): real-estate agency (software house, MVP in
  weeks, 24/7 global buyers, second-person approval of offers).
- [references/case-2.md](references/case-2.md): photo-sharing platform (established
  company, hundreds of millions of users, timelines, comments, reactions).
- [references/case-3.md](references/case-3.md): event ticketing (own platform replacing a
  vendor, 100k RPS sale peaks, strict running-cost cap).
- [references/rubric.md](references/rubric.md): the 100-point rubric (integer element
  checklists, hot-spot deductions, caps) and the only grader output format.

Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
