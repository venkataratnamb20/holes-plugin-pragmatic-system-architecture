# Test shapes: pyramid, diamond, inverted

## Definitions

| Shape | Distribution | Book view |
|---|---|---|
| **Pyramid** | many unit tests, fewer integration tests, fewest E2E | default start for new applications with meaningful business logic; unit tests keep the code structure healthy |
| **Diamond** | integration tests dominate; unit and E2E smaller and about equal | expected in API-centric applications (e.g. a public API where every call must be reliable); unit count follows business-logic complexity |
| **Inverted pyramid** | mostly E2E, few integration, almost no unit tests | usually the product of years of neglect; legitimate only as a safety net in legacy code before refactoring |

Test levels:

- **Unit**: one chunk of behaviour in isolation (e.g. an "is adult" rule). Fast, reliable.
- **Integration**: several chunks cooperating through an entry point, on real infrastructure
  (e.g. call the endpoint, expect `201 Created`; behind it a handler saves to the database and
  publishes to the bus). Write them as vertical slices of one business process.
- **E2E**: the whole system through a browser or GUI; tens of seconds to minutes each;
  failures say THAT something broke, not WHERE; prone to flakiness.
- **Smoke**: a small E2E check of critical processes on the production candidate before
  promotion.

## Mapping shapes to architecture

| Context | Recommended shape | Source |
|---|---|---|
| Greenfield with complex or complicated logic | pyramid (or unit ≈ integration) | book |
| API-centric, public API, CRUD-heavy | diamond with a thin unit layer for CRUD | book |
| Modular monolith | judge each module by its complexity; app-level E2E = smoke of critical processes | book (running case) |
| Legacy, tangled or untested | inverted acceptable as a temporary safety net | book |
| Legacy being refactored | the trend should move toward pyramid or diamond as modules untangle | plugin addition |
| Microservices / many deployment units | diamond per service plus contract tests; avoid cross-service E2E combinatorics | plugin addition (the book only says testing gets much harder with many units and versions) |

Module complexity comes from the `domain` block (`contexts[].complexity`: crud | complicated
| complex) or the modules config. The book's case: CRUD modules have almost nothing to
unit-test; complex and complicated modules balance unit and integration; E2E minimal.

## Drift toward inversion

Typical slide: start as a pyramid → deadline pressure → tests postponed past the release →
a flood of post-release features → new joiners copy the neglect → tangled code makes unit
tests worthless → only slow E2E remain. Watch the counts per release, never postpone tests,
and treat "we'll add tests later" as a debt entry with a date.

## The author's lessons (paraphrased)

- Integration over unit: endpoints became more reliable, but structure inside the chunks
  decayed.
- Unit over integration: clean, easy-to-change code, but endpoints often failed once chunks
  were combined.
- E2E first in greenfield: almost always heavy debt and, eventually, an inverted pyramid.
- E2E is most valuable in legacy: a safety net before refactoring and executable
  documentation when the domain experts are gone.
- Flaky E2E at scale leads to rerun loops, neglect and distrust.
- A test that needs many mocks is unstable and low value: redesign the code under test.
- Testing behaviour beats enumerating input combinations.

## How `scan tests_shape` measures (plugin heuristics)

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan tests_shape --format json
```

- Discovery for Python, JS/TS, Java/Kotlin and C#; counts test cases (not just files).
- Classification, highest tier wins: (1) explicit markers (`@pytest.mark.integration`,
  JUnit `@Tag`, xUnit `[Trait]`, separate Jest/Vitest projects, Playwright `testDir`);
  (2) path and project tokens (`e2e`, `integration`, `*IT.java`, `.IntegrationTests`);
  (3) imports (Playwright/Cypress/Selenium → e2e; Testcontainers, TestClient, supertest,
  `@SpringBootTest`, `WebApplicationFactory` → integration; mocks only → unit);
  (4) default unit, low confidence. Architecture, performance and contract tests are counted
  separately.
- Labels: `none`, `pyramid`, `diamond`, `inverted`, `unit-only`, `integration-only`,
  `hourglass` (plugin addition), `insufficient-data` (fewer than 10 tests). "Comparable"
  means a ratio between 0.67 and 1.5 — a plugin default; the book gives only relative order.
- Findings:
  - `TST-NONE` (missing-tests): no tests at all. With fewer than 10 tests and no unit or
    integration tests it is an INFO "too few tests to judge the test shape" instead.
  - `TST-INVERTED`: E2E largest outside legacy (info when legacy). Below 10 test cases the
    shape is `insufficient-data`: treat any shape finding there as info, never as an
    inverted pyramid. In-process test clients count as integration, not E2E.
  - `TST-SHAPE-MISMATCH`: shape vs recommendation (CRUD module as diamond is fine; complex
    module integration-only is flagged; E2E-first greenfield is flagged).
  - `TST-FAKE-INFRA`: integration tests on SQLite `:memory:`, H2, EF `UseInMemoryDatabase`,
    mongomock, fakeredis, mongodb-memory-server while production uses something else.
  - `TST-FLAKY-MARKER`: retries (`--reruns`, Playwright/Cypress `retries`, `@RetryingTest`,
    `[RetryFact]`), `@flaky`, accumulating skips, order annotations (`@pytest.mark.order`,
    `@TestMethodOrder`, `test.describe.serial`).
- Metrics: `shape`, `counts` {unit, integration, e2e, other}, `per_module`.

Treat the classifier as evidence, not a verdict: open the files behind surprising counts and
add explicit markers where it guessed.

## Legacy system without tests (procedure)

1. Cover the key business processes with E2E tests: the safety net (and documentation when
   the domain experts have left).
2. Refactor behind that net, one process or module at a time.
3. Add integration and unit tests as modules untangle (plugin addition); track the shape moving
   away from inverted and retire E2E tests that lower layers now cover.

## Other pitfalls to check by hand

- Tests as an afterthought: commits touching source with no test changes; tests added weeks
  later in bulk; CI with no test step.
- Shift-right phase: long stabilisation branches; tests only on release branches or on a
  schedule; manual test-plan spreadsheets.
- Shared test infrastructure: fixed remote hosts in integration tests, no cleanup.
- E2E for non-critical flows: specs for review forms, ads, admin pages.
- Coverage worship: a 100% gate treated as "no bugs" (100% coverage never proves that).
