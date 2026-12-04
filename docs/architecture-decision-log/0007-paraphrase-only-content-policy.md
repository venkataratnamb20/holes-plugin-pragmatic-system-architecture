# 7. Paraphrase-only content policy

Date: 2026-12-04

## Problem

The plugin's value comes from applying the method of *Master Software Architecture: A Pragmatic
Guide* by Maciej "MJ" Jedrzejewski. Skills, references, agent prompts, rule remedies and docs
all need the book's ideas, and contributors (human and model) work from the book. Copying its
prose would infringe the author's copyright, compete with the book instead of pointing people
to it, and bloat the context that every skill loads.

## Decision

- All content is written in the project's own words. Direct quotes are limited to a few words
  (never more than 15) and should be rare; code comments cite the step instead, for example
  `# Book Step 8: IDOR`.
- Contributors work from paraphrased knowledge digests per book section, not from the book text.
- The book is credited prominently: in both READMEs, the `plugin.json` description, and a
  one-line credit at the end of every skill. Rules and thresholds that the plugin adds are
  marked `added=True` and shown as "plugin default" so they are never presented as the book's.
- A paraphrase guard test compares hashed word shingles of plugin content against the book
  text kept outside the repository, and fails on long verbatim overlaps.

## Consequences

### Pros

- Respects the author's rights and sends readers to the book for the full reasoning.
- Shorter, task-shaped text fits the skill context budget better than prose would.
- Users can tell the book's guidance from the plugin's own defaults.

### Cons

- Paraphrasing takes more effort and can lose nuance; reviewers must check fidelity.
- The guard catches long verbatim runs, not close paraphrase; human review is still needed.
- The book text cannot ship with the repository, so the guard runs only where maintainers
  have it.

## Considered alternatives

- Quote key passages verbatim with attribution - clearer fidelity, but legally risky at scale
  and costly in context.
- Ask the author for a licence to reproduce text - not pursued for an independent open-source
  project.
- Generic architecture advice without crediting the method - loses the coherent 8-step method
  that makes the plugin useful, and would hide where the ideas come from.
