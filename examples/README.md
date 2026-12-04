# Example projects

These four small projects were built to exercise `pragmatic-arch`. The scenarios are original
and the code does not run, but each project has seeded architecture and security problems as
well as *true negatives*: tempting code that must not be flagged. The answer keys are kept in
`evals/ground_truth/` rather than here, so a review cannot read the answers.

| Project | What it is | Try |
|---|---|---|
| `greenfield-brief/` | YardLink, a B2B construction-equipment rental marketplace. It contains only the founder's brief (`BRIEF.md`), with no code. | `/pragmatic-arch:start`, `/pragmatic-arch:capacity`, `/pragmatic-arch:deployment` |
| `modmonolith-py/` | Toolshed, a neighbourhood tool library: a healthy Python modular monolith (4 modules, facades, an event bus, a schema per module, 3 ADRs, CI, 57 tests) with three subtle boundary problems. | `/pragmatic-arch:review`, `/pragmatic-arch:boundaries` |
| `legacy-bbom-py/` | VetDesk, a veterinary clinic back office: a Flask-style big ball of mud with many security, process and structure problems. | `/pragmatic-arch:review`, `/pragmatic-arch:security` |
| `distributed-monolith-ts/` | Fernleaf plant shop: three TypeScript "microservices" that share one database and one models package, call each other synchronously and deploy in lock-step. | `/pragmatic-arch:review`, `/pragmatic-arch:deployment` |

## Git history of `legacy-bbom-py`

Several findings come from git history: a long-lived branch, a hot spot, and secrets that were
committed and then deleted. A nested `.git` cannot be shipped, so the history comes as a git
bundle instead:

```bash
python -m evals.materialize legacy-bbom-py            # clones the bundle into a temp dir and prints its path
# or by hand:
git clone examples/legacy-bbom-py.history.bundle /tmp/legacy-bbom-py
```

The `legacy-bbom-py/` tree here is the bundle's HEAD without the `.git` directory, so a review of
it runs without the history-based findings.

## Planted secrets

The examples contain **fake** credentials on purpose (`config.py`, `k8s/payments.yaml`,
`services/payments/src/gateway.ts` and the `.env` in the legacy history). None of them uses a
real provider format; `evals/ground_truth/CHANGES.md` records the check. Copy these files with
`cp`: if you write them through Claude Code, the plugin's own pre-write hook denies the write.
Code scanners, push protection and gitleaks should allowlist `examples/`.

## Running a review

```bash
sh plugins/pragmatic-arch/scripts/pa review --path examples/modmonolith-py
python -m evals.run          # every example, scored against its answer key
```

The method comes from *Master Software Architecture* by Maciej "MJ" Jedrzejewski.
