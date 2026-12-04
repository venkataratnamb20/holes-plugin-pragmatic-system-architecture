# Answer-key changes

Log of every change made to the answer keys after they were copied from the test bed
(`testbed/samples/*/GROUND_TRUTH.yaml`, `testbed/oss/EXPECTATIONS.yaml`). Each entry says what
changed and why. Thresholds live in `evals/category_map.yaml` and have not changed.

## 2026-12-04: migration to schema 2

- Moved the keys out of the scanned trees into `evals/ground_truth/<project>.yaml` (R4 §1 P0).
  `examples/` holds the projects without their keys. The greenfield `EXPECTED.md` (worked
  answers) moved to `greenfield-brief.EXPECTED.md` here.
- Renamed the categories to `pragmatic_arch.core.model.CATEGORIES` (R4 §2). Each renamed item
  keeps its original term in `source_category`:
  - `exposed-passwords` became `exposed-secret`.
  - `path-as-download-parameter` became `path-traversal`.
  - `supply-chain-risk` became `supply-chain`.
  - `hot-spot` became `hotspot`; the signal is not scored.
  - LB-15 and LB-TN-10 moved from `unencrypted-sensitive-data` to `password-storage`, after the
    SPEC-v1.1 §E split.
  - GB-03 `deployment-strategy` became `deployment-style`, an eval-only design category.
  - GB-06 `deployment-strategy` became `over-engineering`.
- Added the following fields:
  - `world`: modmonolith, distmono and greenfield are `closed`; legacy and every OSS repo are
    `open`.
  - `expected_detector` on every truth: a rule id, a `PREFIX-*` wildcard where the rule id was
    not yet fixed, `agent` or `none`. Agent-only items carry a `detector_note`.
  - `expected_stage` with a rationale per sample.
  - `expected_test_shape` for modmonolith and legacy.
  - `secret_value` on each seeded secret. The secret canary test in `tests/plugin` reads it.
- Split the OSS expectations into one `oss-<repo>.yaml` per repository, each with its URL,
  pinned SHA and clone depth. Every item got a `kind` (`defect`, `positive`, `context`), its
  real categories and an `expected_detector`. The `fp-check` items EA-19, ES-13 and FT-11
  became `true_negatives`. Each `expected_stage` was reduced to its leading keyword, and EA has
  per-chapter `scopes`. Line ranges in VF items moved from prose into `line` and `related`.

## 2026-12-04: secrets and GitHub push protection

Checked every seeded secret, in the example trees and in the full history of
`legacy-bbom-py.history.bundle` (including the `.env` committed in 137712d and deleted in
0ee8179), against the provider formats that GitHub push protection blocks: AWS `AKIA…`/`ASIA…`,
GitHub `ghp_…`/`gho_…`/`github_pat_…`, Slack `xox…`, Stripe `sk_live_…`/`rk_live_…`, Google
`AIza…`, GitLab `glpat-…`, SendGrid `SG.…`, Slack webhooks and PEM private-key blocks. **None
matched**, so no secret value, bundle or key was changed. The seeded values keep their detector
categories (generic password, URI credential and generic API key):

| Item | File | Kind of value |
|---|---|---|
| LB-08 | `config.py:6` | password assignment |
| LB-09 | `config.py:11` | `cl_live_…` API key (not a provider format) |
| LB-10 | `config.py:8` | Flask `SECRET_KEY` string |
| LB-11 | `.env` in history only | same values as LB-08 and LB-09 |
| DM-13 | `k8s/payments.yaml:22` | password inside a `postgres://` URI |
| DM-14 | `services/payments/src/gateway.ts:4` | `plk_live_…` API key (not a provider format) |

## 2026-12-04: key completion after the first full run

Applied the README scoring rule: plausible reports missing from a key go to review and, once
confirmed, are added to the key instead of being counted silently.

- **DM-01** (distributed-monolith-ts, closed world) got four related anchors:
  `docker-compose.yml:26`, `k8s/orders.yaml:23`, `k8s/inventory.yaml:23` and
  `k8s/payments.yaml:21`. Each one hands the same `DATABASE_URL` (the compose anchor or the
  shared `fernleaf-db` Secret) to every service. That is literal evidence of DM-01's
  "one database used by all three services". With these anchors, `DB-SHARED-CONNECTION` hits
  on those lines count as duplicates of DM-01 instead of false positives.
- **legacy-bbom-py `expected_test_shape`** now accepts `insufficient-data` as well as
  `inverted`. SPEC §4.3 labels suites with fewer than 10 cases `insufficient-data`, and the
  inversion itself is still graded through LB-30 (`TST-INVERTED`).

Not changed, and still counted as false positives:

- `MOD-DOMAIN-IN-BUILDING-BLOCKS` (boundary-violation) on `common/models/src/*.ts`. The key
  files this issue as DM-04 with category `distributed-monolith`.
- `MSG-OUTBOX-NO-CLEANUP` in modmonolith and distmono. In both, the key states that
  everything else is intentionally correct.

## 2026-12-04: posture gaps after the security analyzer landed

The security analyzer's posture checks report project-level gaps that the closed keys did not
list. Each one was verified by hand against the example tree. Every confirmed gap was added as
an **unscored** `signals` entry (`kind: posture`): it absorbs the matching finding as a true
positive but does not change any recall denominator.

- distributed-monolith-ts: DM-P1..P7.
  - No Dependabot or Renovate configuration.
  - CI runs no SCA, no SAST or secret scanning, and no IaC scan.
  - No lockfile, although CI runs `npm ci`.
  - No `.gitignore` at all, so a `.env` created from `.env.example` would not be excluded.
  - No rate limiting.
- modmonolith-py: MM-P1..P3.
  - No Dependabot or Renovate configuration.
  - CI runs no SCA, and no SAST or secret scanning.

`legacy-bbom-py` is open world, so its extra findings were adjudicated in
`evals/adjudicated.yaml` instead:

| Rule | Finding | Verdict |
|---|---|---|
| SEC-DOS-009 | no rate limiting | tp |
| SEC-SUPPLY-010 | no Dependabot | tp |
| SEC-SUPPLY-007 | `FROM python:latest` | tp |
| SEC-CRYPT-001 | `migrations/001_init.sql:40`, a pet's `diagnosis TEXT` | fp |

Not added, and still counted as false positives:

- `SEC-SQLI-001` on f-strings that interpolate only constant schema or table names in
  modmonolith. Three of them hit MM-TN-07 and MM-TN-08.

## 2026-12-04: stage keys reviewed after the first full run

No key changed. The three failing stage gates came from detector errors, which were fixed
in `pragmatic_arch/stage.py`. Each expected label was checked against the book's Step 7
rubric with only the evidence in the repository:

- **modmonolith-py, stage 1**: one deployment unit, module folders, a schema per module and
  an in-process event bus, which is the book's own stage-1 design. The detector had counted
  the bus's missing outbox/inbox as stage-2 pressure. The book adds outbox/inbox only once
  lost events reach dozens a day, and ADR-0002 accepts manual re-drives. An in-process bus
  without outbox/inbox is now a stage-1 note.
- **legacy-bbom-py, stage 2**: the "too trivial for too long" pitfall is visible: import
  cycles, no CI, no decision log, an inverted two-test suite and no release tags. The book's
  remedy for that pitfall is the move to stage 2, and the tie-break maps maintainability lost
  to code organisation to stage 2. The detector had ignored `TST-INVERTED` when the suite was
  too small for a shape label. It had also ignored `HIS-CADENCE` when no tag gave a rate, and
  never let a high score raise the stage.
- **distributed-monolith-ts, stage 3**: three Kubernetes deployments with their own replica
  counts, coupled by a shared database and synchronous calls, mean the system already took
  the stage-3 extraction step. ADR-0001 also records the stage-3 drivers (load before the
  season, a second team). "Too complex from the start" is a pitfall score, not a stage. It
  keeps an early split at the stage its pressure points to only when a small team or low load
  is evidenced (over-engineering medium or high). Here the score is low.

The `MOD-DOMAIN-IN-BUILDING-BLOCKS` false positives on `common/models/src/*.ts` listed above
are gone too. The rule now leaves a versioned package imported by two or more deployables to
the deployment analyzer, which reports it as DM-04.

## Iteration 2 (after LLM scenario evals and final reviews)

- **legacy-bbom-py / LB-30 → `expected_detector: agent`** and removed from `evals/baseline.json`.
  The suite has 2 tests. The book gives no shape verdict for a suite that small, and the
  book-fidelity review (R3) asked the analyzer to label fewer than 10 tests
  `insufficient-data` rather than "inverted". `tests_shape` now abstains (INFO "too few tests to
  judge the test shape"); the `test-reviewer` agent makes the judgement, as the scenario
  transcript for this sample shows. The category and severity of the truth are unchanged;
  LB-31 (missing tests on money logic) is now matched by the analyzer instead.
