# 1. Record architecture decisions

Date: 2026-12-04

## Problem

`pragmatic-arch` teaches teams to keep an Architecture Decision Log from day one, so the plugin
should do the same for itself. Its own design involves many deliberate trade-offs (runtime,
component split, hook behaviour, data locations, compatibility, content policy) made by
several contributors and agents in parallel. Without a written record, later contributors
cannot tell which choices are load-bearing and which are accidents, and settled questions get
reopened.

## Decision

Keep the plugin's own Architecture Decision Log in `docs/architecture-decision-log/`, next to
the code, in the book's record format: a numbered file `NNNN-kebab-title.md` with a
`# N. Title` heading, the date, the problem, the decision, the consequences split into pros and
cons, and the alternatives that were considered. Records are immutable; a changed decision gets
a new record that names the one it supersedes. The log is linted with
`sh plugins/pragmatic-arch/scripts/pa adr lint --dir docs/architecture-decision-log`, the same
tool users run on their projects.

## Consequences

### Pros

- Contributors can read why the plugin looks the way it does, in order, from the repository.
- The project dogfoods its own ADR format and linter, so format bugs surface here first.
- Short records make it cheap to capture smaller decisions too.

### Cons

- Every significant decision costs a few minutes of writing.
- The log is only useful while contributors keep adding records with their changes.

## Considered alternatives

- Design notes in the specification only - the specification describes what to build, not why
  alternatives were rejected, and it changes in place.
- A wiki outside the repository - drifts away from the code and is not reviewed in pull requests.
- No written record - reasons fade and the same debates repeat.
