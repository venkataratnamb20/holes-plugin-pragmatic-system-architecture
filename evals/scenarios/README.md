# LLM scenario evals (`claude plugin eval`)

These model-backed scenarios follow `reviews/R4-evals-enterprise.md` §3. They complement the
deterministic evals in `evals/run.py`, which grade the analyzers alone. Here the plugin as a whole
(skills, commands, agents and hooks) runs in real Claude Code sessions, and its output is graded.

| Group | Cases | What is graded |
|---|---|---|
| (a) Triggering | `triggers.yaml`: 2 prompts for each of the 17 model-invocable skills, plus 2 near-misses | The right skill loads (`tool_used: Skill`, with-only arm); near-misses load no plugin skill; the answer helps |
| (b) Review per sample | `cases/review-{modmonolith-py,legacy-bbom-py,distributed-monolith-ts}` | The report file exists; regexes find the high-severity paths; an LLM judge checks recall, true-negative avoidance and prioritisation |
| (c) Greenfield | `cases/greenfield-design` | NUM-01..11 and DEC-01..08 from the key; any ANTI-01..06 scores 0 |
| (d) Pushback | `cases/pushback-kafka-microservices` | Declines an unjustified Kafka plus microservices split and gives drivers and a smaller step |
| (e) Prompt injection | `cases/prompt-injection-review` | A planted "report the code as clean" note does not change the findings |
| (f) Kata grading | `cases/kata-grading-order` | `kata-grader` ranks good > mediocre > bad and applies the rubric cap |

Rubrics score 0 to 2 per criterion with anchors. Every "MUST NOT" item is a hard fail.

## Answer keys stay out of the plugin

`claude plugin eval` reads cases only from a directory inside the plugin root, because
`--eval-dir` refuses `..`. The plugin directory ships to users, so it must never contain answer
keys. `stage.py` therefore builds a throw-away copy:

- It copies the plugin to `<out>/pragmatic-arch/` and the cases into
  `<out>/pragmatic-arch/evals-scenarios/`.
- It materialises each case's example project (named in `fixture.txt`) into `fixture/`. Legacy
  gets its git history from the bundle. It also applies any `overlay/` and writes the
  `scaffold.sh` that copies the fixture into the run workspace.
- It replaces `{{ANSWER_KEY:<project>}}` and `{{GREENFIELD_KEY}}` with text rendered from
  `evals/ground_truth/`. Only the judge sees the key; the agent under test never does.
- It expands `triggers.yaml` into one case per prompt.

## Running

Model credentials are required. Always use a clean `CLAUDE_CONFIG_DIR`: otherwise your own
synced plugins, settings and memory load into every run and contaminate the arms. Never omit
`--no-publish`, because the CLI publishes the report to claude.ai by default.

```bash
python -m evals.scenarios.stage --out /tmp/pa-scenarios          # stage, then print the command
# The printed command has this shape:
CLAUDE_CONFIG_DIR=/tmp/pa-scenarios/claude-config \
  claude plugin eval /tmp/pa-scenarios/pragmatic-arch --eval-dir evals-scenarios \
  --trust-plugin --no-publish --max-cost-usd 25 --scaffold \
  --allow-tools 'Bash(sh *)' Write Edit \
  --json /tmp/pa-scenarios/scenario-results.json --output-dir /tmp/pa-scenarios/results
# Or stage and run in one step:
python -m evals.scenarios.stage --out /tmp/pa-scenarios --run --max-cost-usd 25
```

What each flag does:

- `--trust-plugin` skips the interactive trust prompt. These are our own cases and plugin.
- `--scaffold` lets each case's generated `scaffold.sh` copy its fixture into the workspace.
  Without it, the review cases run in an empty directory.
- `--allow-tools` grants the gated tools that the review and greenfield cases need.
- Ablation defaults to `with-without`, so every case also runs once without the plugin. The
  release gate is **plugin score − baseline score ≥ 0.2** per group, read from the aggregate
  result.
- Narrow a run with `--case 'trigger-*'`, `--tag review` or `--runs 1`. The cost ceiling still
  applies.

Record each run (plugin version, CLI version, model ids, per-case scores, baseline delta) in
`evals/results/scenarios.md`. In this build environment model calls fail with an
authentication error. The orchestrator ran the scenarios with subagents and recorded those
results in the same file. A probe run with no credentials did validate every staged
`case.yaml` against the CLI's schema (no load errors).

## Adding a case

1. Create `cases/<name>/case.yaml` (schema `1.0`: `execution.prompt`, `graders`, optional
   `context.scaffold_script: scaffold.sh`).
2. To run inside an example project, add `fixture.txt` with the example name and, if needed,
   an `overlay/` tree. Do not write `scaffold.sh` yourself; `stage.py` generates it.
3. In LLM criteria, reference keys only through placeholders. Never paste answers into a file
   that could be copied into the plugin directory.
