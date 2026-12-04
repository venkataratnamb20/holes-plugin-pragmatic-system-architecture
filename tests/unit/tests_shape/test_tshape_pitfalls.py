"""Unit tests for flaky-test markers and fake infrastructure (hook helper ``pitfalls``)."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.tests_shape import pitfalls
from pragmatic_arch.analyzers.tests_shape.pitfalls import fake_findings, flaky_findings
from pragmatic_arch.core.model import Severity


def _kinds(path: str, text: str, **kwargs: object) -> list[tuple[str, str, int | None]]:
    return [
        (f.rule_id, f.key, f.location.line if f.location else None)
        for f in pitfalls(path, text, **kwargs)  # type: ignore[arg-type]
    ]


@pytest.mark.parametrize(
    ("path", "text", "kind"),
    [
        ("tests/test_a.py", "@pytest.mark.flaky(reruns=2)\ndef test_a(): pass\n", "retry"),
        ("tests/test_a.py", "@flaky\ndef test_a(): pass\n", "retry"),
        ("tests/test_a.py", "@pytest.mark.order(1)\ndef test_a(): pass\n", "order"),
        (
            "tests/test_a.py",
            "@pytest.mark.dependency(depends=['x'])\ndef test_a(): pass\n",
            "order",
        ),
        ("tests/test_a.py", "@pytest.mark.skip(reason='x')\ndef test_a(): pass\n", "skip"),
        ("tests/test_a.py", "@unittest.skip('x')\ndef test_a(): pass\n", "skip"),
        ("e2e/a.spec.ts", "test.describe.configure({ retries: 2 });\ntest('a', f)", "retry"),
        ("e2e/a.spec.ts", "jest.retryTimes(3);\nit('a', f)", "retry"),
        ("e2e/a.spec.ts", "test.describe.serial('x', () => { test('a', f) })", "order"),
        ("e2e/a.spec.ts", "test.describe.configure({ mode: 'serial' });\ntest('a', f)", "order"),
        ("e2e/a.spec.ts", "it.skip('a', f)", "skip"),
        ("e2e/a.spec.ts", "xit('a', f); it('b', f)", "skip"),
        ("src/test/java/ATest.java", "@RetryingTest(3) void a(){} @Test void b(){}", "retry"),
        (
            "src/test/java/ATest.java",
            "@TestMethodOrder(OrderAnnotation.class)\n@Test void a(){}",
            "order",
        ),
        ("src/test/java/ATest.java", "@Disabled\n@Test void a(){}", "skip"),
        ("tests/ATests.cs", "[RetryFact(MaxRetries = 3)] void A(){}", "retry"),
        ("tests/ATests.cs", "[Test, Order(1)] void A(){}", "order"),
        ("tests/ATests.cs", '[Fact(Skip = "flaky")] void A(){}', "skip"),
        ("tests/ATests.cs", '[Test]\n[Ignore("x")] void A(){}', "skip"),
    ],
)
def test_flaky_markers_in_test_files(path: str, text: str, kind: str) -> None:
    assert ("TST-FLAKY-MARKER", kind) in [(r, k) for r, k, _ in _kinds(path, text)]


def test_conditional_skips_are_not_flaky_markers() -> None:
    text = "@pytest.mark.skipif(sys.platform == 'win32', reason='x')\ndef test_a(): pass\n"
    assert _kinds("tests/test_a.py", text) == []
    assert _kinds("src/test/java/ATest.java", "@DisabledOnOs(WINDOWS) @Test void a(){}") == []


def test_one_finding_per_kind_with_count_and_first_line() -> None:
    text = (
        "def test_x(): pass\n@pytest.mark.skip\ndef test_a(): pass\n"
        "@pytest.mark.skip\ndef test_b(): pass\n"
    )
    [finding] = pitfalls("tests/test_a.py", text)
    assert finding.location is not None
    assert finding.location.line == 2
    assert finding.message.startswith("2 test(s)")
    assert finding.severity is Severity.LOW


@pytest.mark.parametrize(
    ("path", "text", "hit"),
    [
        ("pytest.ini", "[pytest]\naddopts = --reruns 2\n", True),
        ("pyproject.toml", "[tool.pytest.ini_options]\naddopts = '--reruns=3'\n", True),
        ("tox.ini", "[pytest]\nreruns = 2\n", True),
        ("frontend/playwright.config.ts", "retries: process.env.CI ? 2 : 0,", True),
        ("frontend/playwright.config.ts", "retries: 0,", False),
        ("cypress.config.js", "retries: { runMode: 2, openMode: 0 },", True),
        ("pom.xml", "<rerunFailingTestsCount>2</rerunFailingTestsCount>", True),
        ("package.json", '"test": "playwright test --retries=2"', True),
        (".github/workflows/ci.yml", "run: pytest --reruns 1", True),
        ("docs/notes.md", "--reruns 2", False),
    ],
)
def test_runner_configuration_retries(path: str, text: str, hit: bool) -> None:
    assert bool(_kinds(path, text)) is hit


def test_fake_infrastructure_only_in_integration_tests() -> None:
    text = "import fakeredis\nimport mongomock\ndef test_a(): pass\n"
    keys = {k for _, k, _ in _kinds("tests/integration/test_a.py", text)}
    assert keys == {"fake Redis", "mongomock"}
    assert _kinds("tests/unit/test_a.py", text) == []


def test_in_memory_sqlite_is_judged_against_production_databases() -> None:
    text = 'engine = create_engine("sqlite:///:memory:")\ndef test_a(): pass\n'
    path = "tests/integration/test_a.py"
    assert _kinds(path, text) == []  # hook: production unknown
    assert _kinds(path, text, prod_dbs=frozenset({"sqlite"})) == []
    [finding] = pitfalls(path, text, prod_dbs=frozenset({"postgres", "redis"}))
    assert (
        finding.message == "Integration test uses in-memory SQLite instead of production postgres."
    )
    assert finding.location is not None
    assert finding.location.line == 1


def test_fake_findings_respect_language_families() -> None:
    text = 'services.AddDbContext<X>(o => o.UseInMemoryDatabase("t"));'
    assert [f.key for f in fake_findings("t/ATests.cs", text, "csharp", None)] == [
        "EF Core in-memory provider"
    ]
    assert fake_findings("t/a.py", text, "python", None) == ()
    low = fake_findings("t/a.test.ts", "import { MongoMemoryServer } from 'x'", "js", None)
    assert [f.severity for f in low] == [Severity.LOW]


def test_label_shortcut_and_non_tests() -> None:
    text = "@pytest.mark.flaky\ndef helper(): pass\n"
    assert _kinds("src/app.py", text) == []
    assert _kinds("src/app.py", text, label="unit")[0][1] == "retry"
    assert _kinds("README", "@pytest.mark.flaky") == []
    assert flaky_findings("x.py", "nothing here", "python") == ()
