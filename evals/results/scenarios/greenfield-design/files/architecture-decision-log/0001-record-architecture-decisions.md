# 1. Record architecture decisions

Date: 2026-12-04

## Problem

Architecture decisions, small and large, are made all the time and the reasons behind them fade quickly. Documents kept outside the repository drift out of date, so later readers cannot tell why the system looks the way it does.

## Decision

Keep an Architecture Decision Log in this directory, next to the code. Each architecture decision gets its own numbered file (NNNN-kebab-title) holding a title, date, problem, decision, consequences (pros and cons) and the alternatives considered. Records are never edited: a changed decision gets a new record that supersedes the old one, committed together with the change it describes.

## Consequences

### Pros

- Decisions and their reasons are versioned with the code they shape.
- Newcomers can read the history of the architecture in order.
- Short records make it cheap to capture small decisions as well.

### Cons

- Every decision costs a few minutes of writing.
- The log only helps while the team keeps adding to it.

## Considered alternatives

- No written record - reasons are forgotten and settled questions get reopened.
- A wiki or shared document outside the repository - drifts away from the code.
- One large architecture document that is edited in place - loses the history of why decisions changed.
