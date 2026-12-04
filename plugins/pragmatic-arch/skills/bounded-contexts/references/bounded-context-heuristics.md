# Bounded-context heuristics

A **bounded context** is the explicit boundary of one model: its own ubiquitous language,
rules and capabilities, evolving independently. The same word may mean different things
in different contexts ("drug" as medication vs stimulant; "set" as a basketball play vs a
volleyball game segment).

## 1. Greenfield: from subdomains to contexts

- **Rejected:** one unified model for the whole domain. It overloads terms, piles
  per-variant branches into shared classes and becomes a big ball of mud.
- **Default:** one context per subdomain (1:1) while knowledge is limited. Expect contexts
  to evolve.
- **Merge** several subdomains into one context only when all three signals hold:
  1. identical terms with identical meaning;
  2. consistent rules and workflows;
  3. frequent mutual communication.
  Book example: Assessments + Progress Tracking + Virtual Coaching → one *Personalized
  Training* context. Record the merge rationale.
- **Separate** when one term carries different meanings, or when rules of different
  concepts start mixing.
- **Justify** each context with the canvas Purpose. In the author's experience, filling
  canvases showed that not all planned contexts were needed.
- Alternative when boundaries stay unclear: Bounded Context Event Storming (an extra
  level between Process and Design).

## 2. Unified-model smells (one context stretched over different processes)

Book illustration: one sports model covering several sports ends up with per-variant
rules (match length, team size, substitution rules, league vs playoff) and terms with
several meanings → one context per variant.

Signals in code:
- `if/elif/switch/match` on the same discriminator (`sport`, `kind`, `treatment_type`)
  across many files;
- enums whose values drive different rule sets;
- one central entity imported by most modules;
- classes with many optional fields used only by some variants.

Remedy: one model per bounded context.

## 3. Evolution: when to split an existing context

Triggers: new services, restructuring, acquisitions. Signals (from the book's Patient
Treatment story, where telemedicine and external specialists were bolted on as "one more
treatment method"):
- a new variant arrives with a genuinely different process (telemedicine: no visit, no
  examination, no follow-up; external specialists invoicing monthly);
- maintenance effort rises; more than one team is needed;
- communication fails; a term gains two meanings ("doctor" = employee vs an external
  specialist who invoices);
- scope, rules, terms or behaviour drift from the original purpose;
- teams pull in different directions.

Decision: split promptly (the case became Telemedicine, On-site Treatment, Specialized
Treatment). Postponing the split was the mistake. After a split: update the map, the
canvases, the modules configuration and the chart.

Code signals of variant creep: one module's size and churn growing much faster than the
others; many authors or several CODEOWNERS teams on one directory; flags or branches keyed
by sub-variant; qualifier-prefixed twins (`ExternalDoctor`/`InternalDoctor`) in one
module; recurring merge conflicts in one folder.

## 4. Too many contexts

Signals: trivial modules; pairs that always change together; contexts without a defensible
purpose. Remedy: the Purpose field and the merge rule.

## 5. Leaky boundaries

Signals: high git co-change between two context directories; imports of another
context's internals; external SDK or DTO types inside a context's domain package. Remedy:
revisit the boundary, add an OHS or an ACL, or merge.

## 6. Brownfield inference

Without workshops, propose candidate contexts from evidence and confirm them with experts:
1. `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules --path .` — discovered modules,
   import graph, cycles.
2. Vocabulary: which nouns appear only in one folder; which folders share nouns with
   different meanings.
3. Change coupling: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan history --path .` reports
   folders that co-change (a pair that always changes together is one context or a leak).
4. Department-named top-level folders (`sales/`, `backoffice/`, `operations/`) with single
   processes spread across them signal subdomains drawn by department.
Present the result as hypotheses and plan in-depth workshops for the uncertain ones.

## 7. Contexts → modules and teams

- Each context becomes one module by default (modular monolith) or one service
  (microservices start 1:1 too). Alternatives: per subdomain or per process; merge close
  contexts or split big ones when constraints demand.
- One code folder per context; one team owns one or more contexts; the context map guides
  coordination between teams.
- Complexity per context: **simple → `crud`**, `complicated`, `complex`. The
  `modular-monolith` skill copies it into each module's `complexity`; the
  `domain-model-design` skill only applies to `complex` ones.

## 8. Questions checklist

- Do several subdomains share language, rules and frequent communication?
- Does any term mean two things inside one context?
- Is a context absorbing a different process; are more teams working in it; are terms
  gaining second meanings?
- How will we know the boundary is right (triggered too often? changes elsewhere force
  changes here?)
