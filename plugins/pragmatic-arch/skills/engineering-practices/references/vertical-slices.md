# Vertical slices (product delivery)

## What it is

A vertical slice is a thin part of a feature that runs through every layer it needs — UI,
API and infrastructure (database, queue, storage) — so an end user can finish one real
task with it right away. It is released to check its value with real users before more is
built.

The opposite, the **horizontal approach**, builds the database, then the API, then the
logic, then the UI; nothing is usable until every layer is done. Building the complete
feature at once risks **overdelivery**: scope the market never needed, which you either
keep paying to maintain or write off.

Do not confuse this with *Vertical Slice Architecture* (Step 7), a code-structure choice
that groups code by business process. Product slices are about what you release; the code
layout is about where the code lives.

## Why

- Validation with real users; users are not overwhelmed.
- Money saved: releasing parts of a ~1.5-month feature early can reveal that about
  two-thirds of its scope needs revising, which can save about half the budget.
- Better quality: fewer edge cases at once, tests added step by step, fewer bugs.
- Faster first release.

## Procedure

1. List the whole wish-list scope, without committing to it.
2. Pick the first real user task from market signals or usage data.
3. Define slice 1 as the minimal end-to-end flow a user can complete. Test: could you
   describe it in a short user manual?
4. Agree the validation metric and the decision rule before building.
5. Build, release, observe usage.
6. Decide by outcome:

| Outcome | Next step |
|---|---|
| Success | stop — no more work is needed |
| Partial success | add another slice that replaces or extends this one |
| Failure | drop the feature |

7. Repeat for the next candidate slices.

Practice drill: take a familiar area of a web app (a shopping cart, a training module) and
slice it.

## The upload example (paraphrased)

- **Planned**: single and multiple upload, 15 file formats, a modal picker, drag-and-drop,
  files over 1 GB.
- **Observed** in usage data: the modal was barely used, 95% of files were under 1 GB, and
  the formats actually used were PNG, JPG/JPEG, MOV and MP4.
- **Slice 1**: one file under 100 MB, PNG/JPG only, through a modal.
- **Later slices**: drag-and-drop, then multiple files, then MP4.

## Signals of horizontal building

- Backlog items named after layers ("DB for X", "API for X", "UI for X").
- Configuration listing many formats or options with no usage telemetry.
- A feature merged after weeks in one huge pull request; unused code paths.

Remedy: slices plus usage analytics.

## Questions to ask

- Which market signal points to the first user need?
- What is the smallest process a user could follow from a short user manual?
- Does the slice include UI, API and infrastructure?
- Which usage data will tell success, partial success or failure?
- Which planned scope (formats, size limits, extra UI paths) has no evidence of demand?

## Slice plan template

| # | User task (one user-manual sentence) | Scope limits (size, formats, UI path) | Layers (UI/API/infra) | Hypothesis or market signal | Validation metric | Success / partial / failure rule | Next candidate slices |
|---|---|---|---|---|---|---|---|
| 1 | | | | | | | |
