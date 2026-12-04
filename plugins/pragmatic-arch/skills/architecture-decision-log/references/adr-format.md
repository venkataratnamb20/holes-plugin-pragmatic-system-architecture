# The book's ADR format

The book keeps decisions in an Architecture Decision Log (ADL): an in-repository folder of
numbered records, one decision per record, never edited after the fact. It deliberately keeps
the format small.

## File name

- `NNNN-kebab-case-imperative-title.<ext>`: four digits, starting at `0001`, +1 per record.
  Zero padding makes alphabetical order chronological.
- Any extension is fine; the book's figures use AsciiDoc (`.adoc`). The plugin writes and
  lints `.md`, `.adoc` and `.txt`.
- Examples: `0001-record-architecture-decisions.md`, `0002-use-single-project.md`,
  `0003-use-namespaces-as-modules.md`, `0004-use-db-schema-per-module.md`,
  `0005-use-vertical-slices.md`.

## Body, in this order

| # | Section | Content | Required |
|---|---|---|---|
| 1 | Title | heading `N. Title`, N equal to the file number; short, sentence case, easy to search | yes |
| 2 | Date | ISO `YYYY-MM-DD`, the day the decision was made | yes |
| 3 | Problem | the issue that triggered the decision, with the facts and numbers that matter | yes |
| 4 | Decision | a clear statement of what was decided | yes |
| 5 | Consequences | pros AND cons, as bullets | yes |
| 6 | Considered alternatives | every option discussed, each with why it was rejected | recommended |

The book has **no Status field**. Tools may add optional metadata lines; none of them is
needed for a book-format record:

| Line | Meaning | Origin |
|---|---|---|
| `Drivers: QA-1, BC-2` | driver ids from `drivers.md` that this decision serves | plugin addition |
| `Supersedes: 4` | the earlier record this one replaces | plugin addition (traceability) |
| `Superseded by: 9` | written only by tooling into indexes, never edited into an old record | plugin addition |
| `Status: accepted` | tolerated for teams used to Nygard-style records | not in the book |

## Accepted section aliases

`pa adr lint` maps common spellings to the canonical sections, so existing logs keep working:

| Canonical | Also accepted |
|---|---|
| Problem | Problem description, Problem statement, Context, Context and problem statement |
| Decision | Decision outcome |
| Pros | Positive consequences, Benefits, Advantages |
| Cons | Negative consequences, Drawbacks, Downsides, Disadvantages, Trade-offs |
| Considered alternatives | Alternatives, Alternatives considered, Considered options, Options |

Pros and cons may be sub-headings under Consequences or labelled bullet groups (`Pros:` /
`Cons:`). Labels such as `Date:`, `Drivers:` and `Supersedes:` can be plain lines under the
title.

## Markdown template

```markdown
# 7. Keep reporting queries on a read replica

Date: 2026-06-18
Drivers: QA-2

## Problem
[What happened or is about to happen; the numbers; why a decision is needed now.]

## Decision
[One clear statement. Include the revisit trigger if there is one.]

## Consequences
### Pros
- [benefit]
### Cons
- [cost, risk or limitation]

## Considered alternatives
- [option]: [why it was rejected]
```

## AsciiDoc template (the book's figures use AsciiDoc)

`pa adr new "<title>" --record-format adoc` writes this layout; without the option the log's
dominant format is used (Markdown for a new log).

```asciidoc
= 7. Keep reporting queries on a read replica

Date: 2026-06-18

== Problem
[...]

== Decision
[...]

== Consequences
* Pros: [...]
* Cons: [...]

== Considered alternatives
* [option] - [why rejected]
```

## Writing guidance

- **Problem:** facts, not opinions. Cite measured numbers and the calculator command that
  produced them; cite the driver ids. Say why now.
- **Decision:** active voice, present tense ("We use one schema per module"). One decision. If
  it has a revisit trigger, state it as a measurable condition.
- **Consequences:** at least one honest con. Every decision costs something: running cost,
  complexity, learning, lock-in, consistency, latency.
- **Considered alternatives:** include "do nothing" or "keep the current setup" when it was a
  real option. Reasons must point to drivers or numbers, not taste.
- **Length:** a screen or two. Detailed analysis (matrices, load tests) lives in the step
  artifacts; the ADR links to them.
- **Language:** the team's working language; avoid jargon the business cannot read if they
  are stakeholders of the decision.

## What `pa adr lint` checks

- File names match the numbering pattern; numbers are unique (gaps produce a warning).
- The heading number equals the file number.
- The date is a valid ISO date and never decreases as numbers rise.
- Required sections are present (aliases accepted).
- Missing cons or missing considered alternatives produce warnings, not errors.
- `--strict-book`: the exact book format; driver references are never required.
- `--git-immutability`: reports content edits made to a record after its first commit.

## The first record

`pa adr init` creates the log and writes `0001-record-architecture-decisions`: the problem is
that decisions get lost in chats and documents outside the repository; the decision is to keep
numbered, immutable records in the repository; the cons are the small discipline it costs.
