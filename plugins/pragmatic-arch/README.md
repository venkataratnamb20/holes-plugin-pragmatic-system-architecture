# pragmatic-arch

**Pragmatic software architecture for Claude Code.** `pragmatic-arch` turns Claude into an
architect that follows the 8-step method of
***Master Software Architecture: A Pragmatic Guide*** by **Maciej "MJ" Jedrzejewski** (2024):
understand the drivers, discover the domain, recognise the environment, choose a deployment
strategy, define a release strategy, focus on testing, evolve the architecture, and keep it
secure. It picks the simplest architecture the drivers justify, backs every finding with a
`file:line` or a number, and stays quiet unless it has something specific to say.

> **Credit and content policy.** The method belongs to the book and its author. This plugin
> paraphrases the ideas in its own words and never reproduces the book's text; quotes are
> capped at a few words. Please buy the book for the full reasoning, stories and examples.
> The plugin is an independent project, not affiliated with or endorsed by the author.

What you get: 16 commands (user verbs), 18 skills (knowledge Claude applies on its own),
7 read-only reviewer agents, guard hooks with three profiles, and the `pa` CLI: stdlib-only
Python analyzers, SLA and capacity calculators, decision helpers and ADR tooling.

## Requirements

- Claude Code 2.1.300 or newer (validated with 2.1.336).
- Python 3.10 or newer on `PATH` as `python3`, `python` or `py -3`, or set
  `PRAGMATIC_ARCH_PYTHON`. Standard library only: nothing to `pip install`.
- A POSIX `sh`. macOS and Linux have one; on Windows it comes with Git for Windows, which
  Claude Code uses as its shell.
- `git` (optional): history analyzers and DORA estimates need it; everything else works without it.

## First 5 minutes

1. **Install** from inside Claude Code:

   ```text
   /plugin marketplace add venkataratnamb20/holes-plugin-pragmatic-system-architecture
   /plugin install pragmatic-arch@pragmatic-arch-marketplace
   ```

   The marketplace repository is private, so you need read access to it. From a terminal:
   `claude plugin marketplace add venkataratnamb20/holes-plugin-pragmatic-system-architecture` then
   `claude plugin install pragmatic-arch@pragmatic-arch-marketplace`
   (add `--config hook_profile=minimal` to start with the quietest hooks).
   To try a local checkout for one session: `claude --plugin-dir plugins/pragmatic-arch`.

2. **Check health:** `/pragmatic-arch:doctor`. It confirms Python, the hook profile and
   whether the current project is opted in.

3. **Pick an entry point:**

   | You have | Run | What happens |
   |---|---|---|
   | An idea, a brief, no code (greenfield) | `/pragmatic-arch:start` | Shows a ✓/✗ status page for the 8 steps. With your consent it creates `.pragmatic-arch.json` (the opt-in) and the first decision-log record, then walks you through the steps, starting with drivers. |
   | An existing codebase (brownfield) | `/pragmatic-arch:review` | Runs every analyzer once, launches only the reviewers whose step has MEDIUM or higher findings, and returns a prioritised plan (fix now / next / later) plus ADR drafts. `--quick` skips the agents; `--deep` runs all five reviewers. |

4. **Keep coding.** In opted-in projects the hooks add short facts while you work: a secret
   about to be written is denied, a cross-module import or a new Kafka/Redis service gets a
   one-line note, and the Stop hook reminds you once to record an ADR.

### Demo on the example projects

The repository ships sample projects under `examples/` (their answer keys live in
`evals/ground_truth/`, outside the scanned trees):

| Path | What it is | Try |
|---|---|---|
| `examples/legacy-bbom-py/` | Flask-style big ball of mud with seeded security, release and boundary problems | `/pragmatic-arch:review` |
| `examples/distributed-monolith-ts/` | Three TypeScript "microservices" sharing one database and deploying in lock-step | `/pragmatic-arch:review --deep`, then `/pragmatic-arch:deployment` |
| `examples/modmonolith-py/` | A healthy Python modular monolith (precision check: few findings expected) | `/pragmatic-arch:boundaries` |
| `examples/greenfield-brief/` | A founder's brief with no code | `/pragmatic-arch:start` |

Open Claude Code in one of them (for example `cd examples/distributed-monolith-ts && claude`),
or run the CLI directly from the repository root:
`sh plugins/pragmatic-arch/scripts/pa review --path examples/distributed-monolith-ts`.

## Commands (16)

All commands are user verbs invoked as `/pragmatic-arch:<name>`. Only `review` may also be
started by Claude; the rest run only when you type them.

| Command | Arguments | What it does | Step |
|---|---|---|---|
| `start` | `[what you are building]` | ✓/✗ journey status, opt-in, starts the decision log | all |
| `drivers` | `[classify text]` | Capture and classify drivers into `drivers.md`; lint them | 1 |
| `tradeoff` | `"driver change"` | Decide which bar absorbs a changed driver (scope, date, infrastructure, quality) | 1 |
| `domain` | `[workshop\|contexts\|map]` | Plan Event Storming / Domain Storytelling, classify subdomains, map contexts | 2 |
| `environment` | `[notes]` | Team, skills, infrastructure, SLA, traffic, budget, deadline → `environment.md` | 3 |
| `capacity` | `question` | SLA, RPS, instances, storage, runway and cost calculators | 3 |
| `deployment` | `[context]` | One deployable or many: scored matrices → ADR | 4 |
| `boundaries` | `[source root]` | Infer and confirm modules, save them to `.pragmatic-arch.json`, check imports and data ownership | 4, 7 |
| `release` | `[assess\|parallel-change "change"\|postmortem]` | Release strategy, expand/contract plans, blameless post-mortems | 5 |
| `testing` | `[context]` | Measure the test shape, agree the target shape and load/pentest plans | 6 |
| `evolve` | `[what changed]` | Evolution stage, over/under-engineering, smallest next step | 7 |
| `adr` | `[new "title"\|supersede N "title"\|lint\|index]` | Book-format, immutable decision records | 7 |
| `security` | `[path]` | Scan for the Step-8 issues; the auditor verifies; four-part findings | 8 |
| `debt` | `[add\|list\|budget\|dora]` | Tech-debt register, 1:5 budget, DORA estimates from git | extras |
| `review` | `[--quick\|--deep]` | Brownfield review: analyzers, specialist reviewers, prioritised plan | all |
| `doctor` | `[project path]` | Plugin health; explains why hooks are quiet | — |

A `kata` skill is also user-invocable: `/pragmatic-arch:kata [1|2|3]` presents a practice
case and has the `kata-grader` agent grade your answer.

## Skills (18)

Skills are knowledge Claude loads when the conversation needs it; they are hidden from the
`/` menu (except `kata`). Each keeps its hard rules first and detail in `references/`.

| Skill | Claude uses it when… |
|---|---|
| `architecture-journey` | you start a system, ask what step comes next, or check how complete the docs are |
| `architectural-drivers` | requirements, quality attributes or constraints need capturing or are vague |
| `domain-discovery-workshops` | planning or running Event Storming or Domain Storytelling |
| `bounded-contexts` | splitting a domain into subdomains and contexts, build vs buy, context maps |
| `environment-assessment` | team, skills, platform team, budget, deadline or compliance come up |
| `capacity-and-sla` | any number is needed: downtime, composite SLA, RPS, instances, storage, cost |
| `deployment-strategy` | monolith vs modular monolith vs microservices, or extracting a service |
| `modular-monolith` | module boundaries, public APIs, schema per module, enforcement tools |
| `messaging-reliability` | events, queues, brokers, outbox/inbox, idempotency, retries, DLQs |
| `release-strategy` | basic, blue-green, canary or rolling; schema compatibility; post-mortems |
| `testing-strategy` | test levels and shape, real infrastructure in tests, load and pentests |
| `evolutionary-architecture` | over- or under-engineering, evolution stage, "should we add X now?" |
| `architecture-decision-log` | a decision is made, questioned or reversed |
| `scaling-ladder` | a running system is slow and someone proposes a cache, replicas or sharding |
| `domain-model-design` | aggregates, invariants, value objects, anemic models |
| `security-by-design` | endpoints, authorization, files, logging, SQL, HTML, secrets, supply chain |
| `engineering-practices` | DORA metrics, vertical slices, knowledge silos, tech-debt budgets |
| `kata` | you run `/pragmatic-arch:kata` (user-only) |

## Agents (7)

Reviewers are read-only (`Read, Grep, Glob, Bash`; no `Write` or `Edit`), each preloads one
skill, and all return the same table: severity, step, evidence, problem, book-grounded remedy.

| Agent | Role |
|---|---|
| `boundary-reviewer` | Modules, database ownership, inter-module communication, distribution, extraction candidates |
| `release-reviewer` | CI/CD, deployment strategy, migrations, branch lifetime and flags against the SLA |
| `test-reviewer` | Test shape, E2E scope, fake infrastructure, flaky markers, load and pentest plans |
| `security-auditor` | Triages scanner output and verifies IDOR, XSS and public endpoints by hand |
| `evolution-reviewer` | Evolution stage, over/under-engineering, the smallest next step |
| `environment-scout` | Background scan of an existing repo that drafts the environment profile |
| `kata-grader` | Grades a kata answer against the rubric and recomputes its numbers |

## Hooks and profiles

Hooks run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook <event>`. Every hook **fails open**: any
internal error, missing Python or a timeout means no output and the tool call proceeds
(`onFailure: continue`). Security hooks run in every project; all other hooks run only in
**opted-in** projects, meaning the nearest ancestor of the edited file (or the session folder)
has `.pragmatic-arch.json`, a decision log or `docs/architecture/`.

| Hook | Event (matcher) | Where | Profiles | What it does |
|---|---|---|---|---|
| `pre-write` | PreToolUse `Write\|Edit\|MultiEdit` | every project | all | Scans only the new text with high-precision rules and **denies** secret material (strict: also HIGH-severity findings). Placeholders, `.env.example`, fixtures and `pa-ignore[RULE-ID]` are allowed. |
| `pre-bash` | PreToolUse `Bash` (only `git add`, `curl`, `wget`, `terraform`, `pip`) | every project | all | **Denies** staging secret files (`.env`, keys); **asks** before pipe-to-shell installs, `terraform apply -auto-approve` and `pip install --trusted-host`. |
| `session-start` | SessionStart `startup\|clear\|compact` | opted-in | standard, strict | ≤ 800 characters of facts: evolution stage, open HIGH findings from the last review (≤ 30 days old), ADR count and latest titles, next journey step. Runs no analyzer. |
| `user-prompt` | UserPromptSubmit | opted-in | standard, strict | A ≤ 400-character pragmatism note when a prompt weighs microservices, a broker, a cache, Kubernetes, a rewrite, event sourcing/CQRS or scaling with a decision verb. Once per topic per session; skips prompts starting with `/`. |
| `post-write` | PostToolUse `Write\|Edit\|MultiEdit` | opted-in | standard, strict | Checks the edited file only: HIGH/MEDIUM security, declared module boundaries, risky migrations, new infrastructure (ADR reminder). At most 3 findings and 600 characters per edit; after 8 notes in a session one "N more suppressed" line, then silence. |
| `stop` | Stop | opted-in | standard, strict | One reminder to record an ADR when architecture-relevant changes happened without a new record. Never blocks. |

| Profile | Adds |
|---|---|
| `minimal` | Secret deny (`pre-write`) and the bash guard only. |
| `standard` (default) | Session facts, prompt nudges, post-write warnings, the Stop reminder. |
| `strict` | Low-precision security rules, test pitfalls, **blocking** module boundaries, `security_block: high`. |

Change the profile or turn hooks off with `/plugin` → pragmatic-arch → configure
(`hooks_enabled`, `hook_profile`), or at install time with `--config`. A project's
`.pragmatic-arch.json` `hooks` section can tighten the profile, and an organisation policy can
set floors no repository can lower. Hook budgets: 1.5 s internal watchdog, 5 s timeout
(10 s for SessionStart). Full reference: `docs/hooks.md` in the repository.

## Files written to your repository

Nothing is written without a command you ran; hooks never write into the repository.

| Path | Written by |
|---|---|
| `.pragmatic-arch.json` | `start` (opt-in, with consent), `boundaries` (modules) |
| `docs/architecture/drivers.md`, `tradeoffs.md` | `drivers`, `tradeoff` |
| `docs/architecture/domain/` (`case-profile.md`, `*.board.md`, `*.story.md`, `context-map.json`, `context-map.md`) | `domain` |
| `docs/architecture/environment.md` | `environment` |
| `docs/architecture/deployment.md`, `deployment-answers.json` | `deployment` |
| `docs/architecture/release.md`, `release-answers.json` | `release` |
| `docs/architecture/testing.md` | `testing` |
| `docs/architecture/evolution.md`, `.pragmatic-arch/stage-answers.json` | `evolve` |
| `docs/architecture/security.md` | `security` |
| `docs/architecture/tech-debt.md` | `debt` |
| `docs/architecture/review/architecture-review.md` and `.json` | `review` |
| `architecture-decision-log/NNNN-title.md` (or your existing `docs/adr/`, `docs/decisions/`, `adr/`) | `start`, `adr`, and the step commands that record decisions |
| `.pragmatic-arch/baseline.json` | only `pa scan --baseline write` (share it with your team) |

The review cache and hook session state live in the plugin home, never in your repository, so
a cloned repository cannot plant text that a hook would show the model. The plugin home is
`$PRAGMATIC_ARCH_HOME` when set, otherwise `~/.local/share/pragmatic-arch` (Linux, or
`$XDG_DATA_HOME/pragmatic-arch`), `~/Library/Application Support/pragmatic-arch` (macOS) or
`%LOCALAPPDATA%\pragmatic-arch` (Windows). Hooks and `pa` commands resolve the same directory;
`/pragmatic-arch:doctor` prints it. Delete it to clear the cache.

## Privacy

- **No network.** The plugin opens no sockets, calls no APIs and downloads nothing.
- **No telemetry.** Nothing is collected or sent anywhere.
- Analysis runs locally with the Python standard library; `git` is run read-only with
  repository hooks, fsmonitor and external diff tools disabled.
- Secret values are redacted from every report, cache entry and hook message.
- Text that hooks add to the conversation, and command output Claude reads, reaches the model
  like any other context. See `SECURITY.md` in the repository for the threat model.

## Troubleshooting

- **Hooks are silent:** run `/pragmatic-arch:doctor`. The usual causes are no Python 3.10+
  (hooks then exit silently by design), the `minimal` profile, or a project that is not opted
  in (`/pragmatic-arch:start`). Boundary notes need `modules` declared (`/pragmatic-arch:boundaries`).
- **See hook errors:** set `PRAGMATIC_ARCH_DEBUG=1` before starting Claude Code; errors go to
  stderr. `claude --debug-file /tmp/cc.log` logs hook execution; `/hooks` lists registered hooks;
  the **Errors** tab in `/plugin` shows load problems.
- **Wrong Python picked:** set `PRAGMATIC_ARCH_PYTHON=/path/to/python3.12`.
- **A finding is a false positive:** add `pa-ignore[RULE-ID]: reason` on the line or the line
  above, disable the rule in `.pragmatic-arch.json` `disabled_rules`, or baseline it.
- **Turn everything off quickly:** `/plugin disable pragmatic-arch`, or set `hooks_enabled` to
  false to keep commands and skills while silencing hooks.

## Updating

Third-party marketplaces do not auto-update by default. Update with
`/plugin marketplace update pragmatic-arch-marketplace`, then
`claude plugin update pragmatic-arch@pragmatic-arch-marketplace` (or enable auto-update for the
marketplace in `/plugin` → Marketplaces). Run `/reload-plugins` or restart the session.
The version is pinned in `plugin.json`; you only receive changes when it is bumped. See
`CHANGELOG.md` for what changed and `docs/compatibility.md` for what counts as breaking.

## License

MIT © Venkataratnam B. The book *Master Software Architecture: A Pragmatic Guide* is © its
author; this plugin contains no excerpts from it beyond a few words.
