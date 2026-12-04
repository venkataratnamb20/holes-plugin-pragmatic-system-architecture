"""Unit tests for test discovery, counting and four-tier classification."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.tests_shape.classify import (
    NO_HINTS,
    Hints,
    classify,
    classify_test_file,
    count_cases,
    family_of,
    header,
    is_candidate,
    words,
)
from pragmatic_arch.analyzers.tests_shape.signals import INTEGRATION

PY_TEST = "def test_a():\n    pass\n"
JS_TEST = "it('works', () => {});\n"


@pytest.mark.parametrize(
    ("segment", "expected"),
    [
        ("Ordering.UnitTests", ("ordering", "unit", "tests")),
        ("E2ETests", ("e", "2", "e", "tests")),
        ("end-to-end", ("end", "to", "end")),
        ("HTTPServer", ("http", "server")),
        ("", ()),
    ],
)
def test_words_split_segments(segment: str, expected: tuple[str, ...]) -> None:
    assert words(segment) == expected


@pytest.mark.parametrize(
    ("path", "family"),
    [
        ("a/test_x.py", "python"),
        ("a/x.spec.TSX", "js"),
        ("A.java", "java"),
        ("a.kt", "java"),
        ("S.scala", "scala"),
        ("t.cs", "csharp"),
        ("f.feature", "gherkin"),
        ("plan.jmx", "jmeter"),
        ("a.yml", "yaml"),
        ("README.md", None),
        (".bashrc", None),
        ("Makefile", None),
    ],
)
def test_family_of(path: str, family: str | None) -> None:
    assert family_of(path) == family


@pytest.mark.parametrize(
    ("path", "family", "expected"),
    [
        ("tests/conftest.py", "python", False),
        ("pkg/test_x.py", "python", True),
        ("pkg/x_test.py", "python", True),
        ("pkg/x_tests.py", "python", True),
        ("tests/helpers.py", "python", True),
        ("load/locustfile.py", "python", True),
        ("perf/scenario.py", "python", True),
        ("pkg/models.py", "python", False),
        ("src/types.d.ts", "js", False),
        ("src/a.test.ts", "js", True),
        ("src/app.e2e-spec.ts", "js", True),
        ("src/a_test.js", "js", True),
        ("src/__tests__/a.js", "js", True),
        ("cypress/support/e2e.js", "js", True),
        ("test/a.js", "js", True),
        ("k6/script.js", "js", True),
        ("src/a.ts", "js", False),
        ("svc/src/test/java/a/B.java", "java", True),
        ("svc/src/main/java/a/BTest.java", "java", True),
        ("svc/src/main/java/a/LoadSimulation.java", "java", True),
        ("svc/src/main/java/a/B.java", "java", False),
        ("perf/LoadSimulation.scala", "scala", True),
        ("perf/Load.scala", "scala", False),
        ("load/artillery.yml", "yaml", True),
        ("perf/scenario.yaml", "yaml", True),
        (".github/workflows/ci.yml", "yaml", False),
        ("src/Anything.cs", "csharp", True),
        ("x.feature", "gherkin", True),
    ],
)
def test_is_candidate(path: str, family: str, expected: bool) -> None:
    assert is_candidate(path, family) is expected


def test_count_python_expands_literal_parametrize() -> None:
    text = (
        "import pytest\n"
        "@pytest.mark.parametrize('x', [1, 2, 3])\n"
        "@pytest.mark.parametrize('y', (1, 2))\n"
        "def test_grid(x, y): pass\n"
        "@pytest.mark.parametrize(argnames='x', argvalues=[1, 2])\n"
        "def test_kw(x): pass\n"
        "@pytest.mark.parametrize('x', VALUES)\n"
        "def test_dynamic(x): pass\n"
        "@pytest.mark.parametrize('x', [])\n"
        "def test_empty(x): pass\n"
        "@parametrize('x', [1, 2])\n"
        "def test_bare(x): pass\n"
        "@pytest.mark.parametrize('x')\n"
        "def test_missing(x): pass\n"
        "@pytest.fixture\n"
        "def helper(): pass\n"
        "@pytest.mark.slow\n"
        "async def test_async(): pass\n"
        "@pytest.mark.parametrize('x', [1, 2])\n"
        "class TestGroup:\n"
        "    def test_one(self, x): pass\n"
        "    def helper(self): pass\n"
    )
    assert count_cases("python", text) == 6 + 2 + 1 + 1 + 2 + 1 + 1 + 2


def test_count_python_falls_back_to_regex_on_bad_source() -> None:
    assert count_cases("python", "def test_a(:\n  async def test_b():\n") == 2
    assert count_cases("python", "def test_a():\x00\n") == 1


@pytest.mark.parametrize(
    ("family", "text", "expected"),
    [
        ("js", "it('a', f); test.only('b', f); it.each([1])('c', f); test.skip('d', f)", 4),
        ("js", "test.describe('x', () => {}); regex.test(s); submit(1); fit('e', f)", 1),
        ("js", "test.each`a`('x', f)", 1),
        ("java", "@Test void a(){} @ParameterizedTest void b(){} @TestConfiguration class C{}", 2),
        (
            "csharp",
            "[Fact] void A(){} [Theory, InlineData(1)] void B(){} [TestCase(1)] [TestClass]",
            3,
        ),
        ("csharp", '[Trait("Category", "x"), Fact] [TestCaseSource(nameof(X))]', 1),
        ("gherkin", "Feature: f\n  Scenario: a\n  Scenario Outline: b\n", 2),
        ("jmeter", "<jmeterTestPlan/>", 0),
    ],
)
def test_count_cases_other_families(family: str, text: str, expected: int) -> None:
    assert count_cases(family, text) == expected


@pytest.mark.parametrize(
    ("path", "text", "label"),
    [
        ("tests/test_a.py", "import pytest\n@pytest.mark.integration\n" + PY_TEST, "integration"),
        ("tests/test_a.py", "import pytest\npytestmark = pytest.mark.e2e\n" + PY_TEST, "e2e"),
        ("tests/test_a.py", "@pytest.mark.parametrize('x', [1])\n" + PY_TEST, "unit"),
        ("tests/test_a.py", "@tag('smoke')\n" + PY_TEST, "e2e"),
        (
            "tests/test_a.py",
            "@pytest.mark.unit\n@pytest.mark.unit\n@pytest.mark.integration\n" + PY_TEST,
            "unit",
        ),
        (
            "tests/test_a.py",
            "@pytest.mark.unit\n@pytest.mark.integration\n" + PY_TEST,
            "integration",
        ),
        ("src/a.test.ts", "describe('checkout @e2e', () => { it('x', f) })", "e2e"),
        ("src/a.test.ts", "it('mails user@example.com', f)", "unit"),
        ("src/test/java/AIT.java", "@Test void a(){}", "integration"),
        ("src/integrationTest/java/A.java", "@Test void a(){}", "integration"),
        ("src/test/java/ATest.java", '@Tag("e2e") class A { @Test void a(){} }', "e2e"),
        (
            "src/test/java/ATest.java",
            "@Category(IntegrationTests.class) class A { @Test void a(){} }",
            "integration",
        ),
        ("tests/A.cs", '[Fact, Trait("Category", "Integration")] void A(){}', "integration"),
        ("tests/A.cs", '[Test, Category("Smoke")] void A(){}', "e2e"),
        ("tests/A.cs", '[TestMethod, TestCategory("Unit")] void A(){}', "unit"),
        ("specs/a.feature", "@integration\nFeature: f\n  Scenario: x\n", "integration"),
    ],
)
def test_tier1_markers(path: str, text: str, label: str) -> None:
    verdict = classify(path, text)
    assert verdict.label == label
    assert verdict.tier in {1, 2, 4}


@pytest.mark.parametrize(
    ("path", "label"),
    [
        ("tests/e2e/test_a.py", "e2e"),
        ("tests/End2End/test_a.py", "e2e"),
        ("tests/end-to-end/test_a.py", "e2e"),
        ("tests/smoke/test_a.py", "e2e"),
        ("tests/journeys/test_a.py", "e2e"),
        ("tests/UITests/test_a.py", "e2e"),
        ("tests/system_tests/test_a.py", "e2e"),
        ("tests/integration/test_a.py", "integration"),
        ("tests/int/test_a.py", "integration"),
        ("tests/unit/test_a.py", "unit"),
        ("src/Ordering.UnitTests/test_a.py", "unit"),
        ("tests/test_smoke_flow.py", "e2e"),
    ],
)
def test_tier2_directories(path: str, label: str) -> None:
    verdict = classify(path, PY_TEST)
    assert (verdict.label, verdict.tier) == (label, 2)


@pytest.mark.parametrize(
    ("path", "label"),
    [
        ("src/user.integration.test.ts", "integration"),
        ("src/user.int.test.ts", "integration"),
        ("src/user.unit.spec.ts", "unit"),
        ("src/app.e2e-spec.ts", "e2e"),
    ],
)
def test_tier2_dotted_file_names(path: str, label: str) -> None:
    assert classify(path, JS_TEST).label == label


def test_tier2_ignores_ambiguous_words_in_file_names() -> None:
    verdict = classify("tests/test_integration_events.py", PY_TEST)
    assert (verdict.label, verdict.tier) == ("unit", 4)
    assert classify("tests/test_ui_helpers.py", PY_TEST).tier == 4


def test_header_reads_comments_and_docstrings() -> None:
    assert header('#!/usr/bin/env python\n"""Smoke tests.\n\nMore."""\nx = 1\n').startswith(
        "#!/usr/bin/env python\nsmoke tests."
    )
    assert header("// Integration tests for the API\n/* more */\nimport x\n") == (
        "// integration tests for the api\n/* more */"
    )
    assert header("'''unterminated docstring") == "unterminated docstring"
    assert header("import os\n# not a header\n") == ""
    assert header("\n\n# a\n\n# b") == "# a\n# b"


def test_tier2_header_self_description() -> None:
    verdict = classify("tests/test_app.py", '"""Smoke tests for the app."""\n' + PY_TEST)
    assert (verdict.label, verdict.tier, verdict.confidence) == ("e2e", 2, "medium")
    assert classify("tests/test_a.py", '"""End-to-end test."""\n' + PY_TEST).label == "e2e"
    assert classify("tests/test_a.py", '"""Helpers."""\n' + PY_TEST).tier == 4


@pytest.mark.parametrize(
    ("path", "text", "label", "subtype"),
    [
        ("tests/test_a.py", "from playwright.sync_api import Page\n" + PY_TEST, "e2e", ""),
        ("tests/test_a.py", "page.goto('/')\n" + PY_TEST, "e2e", ""),
        ("tests/test_a.py", "x = os.environ['BASE_URL']\n" + PY_TEST, "e2e", ""),
        ("tests/test_a.py", "from testcontainers.postgres import P\n" + PY_TEST, "integration", ""),
        (
            "tests/test_a.py",
            "from fastapi.testclient import TestClient\n" + PY_TEST,
            "integration",
            "",
        ),
        ("tests/test_a.py", "import fakeredis\n" + PY_TEST, "integration", ""),
        ("tests/test_a.py", "from unittest.mock import Mock\n" + PY_TEST, "unit", ""),
        (
            "src/a.test.tsx",
            "import { render } from '@testing-library/react';\n" + JS_TEST,
            "unit",
            "ui-unit",
        ),
        ("src/a.test.ts", "import request from 'supertest';\n" + JS_TEST, "integration", ""),
        ("src/a.test.ts", "import { test } from '@playwright/test';\n" + JS_TEST, "e2e", ""),
        (
            "src/test/java/ATest.java",
            "@SpringBootTest class A { @Test void a(){} }",
            "integration",
            "slice",
        ),
        (
            "tests/ATests.cs",
            "class A : IClassFixture<WebApplicationFactory<P>> { [Fact] void A(){} }",
            "integration",
            "",
        ),
        ("tests/ATests.cs", "using Moq; [Fact] void A(){}", "unit", ""),
        ("tests/functional/test_a.py", PY_TEST, "integration", ""),
        ("tests/api/test_a.py", "from unittest import mock\n" + PY_TEST, "integration", ""),
        ("tests/api_db/test_a.py", PY_TEST, "integration", ""),
    ],
)
def test_tier3_content(path: str, text: str, label: str, subtype: str) -> None:
    verdict = classify(path, text)
    assert (verdict.label, verdict.tier, verdict.subtype) == (label, 3, subtype)


def test_tier3_tie_goes_to_the_heavier_label() -> None:
    text = "from unittest import mock\nimport sqlite3\n" + PY_TEST
    assert classify("tests/test_a.py", text).label == INTEGRATION


def test_tier3_uses_repository_hints() -> None:
    hints = Hints(signals=(("integration", 2, "test project references"),))
    verdict = classify("tests/Basket.Tests/ATests.cs", "[Fact] void A(){}", hints)
    assert (verdict.label, verdict.evidence) == ("integration", "test project references")


def test_declared_label_and_test_location_hints() -> None:
    verdict = classify("web/flows/checkout.ts", JS_TEST, Hints(declared="e2e"))
    assert (verdict.label, verdict.tier) == ("e2e", 1)
    located = classify("src/Things.cs", "[Fact] void A(){}", Hints(test_location=True))
    assert (located.label, located.tier) == ("unit", 4)


@pytest.mark.parametrize(
    ("path", "text", "label"),
    [
        (
            "src/test/java/ArchTest.java",
            "import com.tngtech.archunit.core.*; @Test void a(){}",
            "architecture",
        ),
        ("tests/ArchTests/ModuleTests.cs", "[Test] void A(){}", "architecture"),
        ("tests/architecture/test_layers.py", PY_TEST, "architecture"),
        ("tests/test_architecture.py", PY_TEST, "architecture"),
        ("tests/contract/test_api.py", "from pact import Consumer\n" + PY_TEST, "contract"),
        ("load/locustfile.py", "from locust import HttpUser\n", "performance"),
        ("perf/script.js", "import http from 'k6/http';\n", "performance"),
        ("perf/LoadSimulation.scala", "class LoadSimulation extends Simulation {}", "performance"),
        ("tests/Load/Run.cs", "using NBomber.CSharp;", "performance"),
        ("perf/plan.jmx", "<jmeterTestPlan/>", "performance"),
        ("perf/artillery.yml", "config:\n  target: x\nscenarios:\n  - flow: []\n", "performance"),
        ("perf/other.yml", "jobs: {}\n", "not-a-test"),
        ("tests/architecture/helpers.py", "x = 1\n", "not-a-test"),
        ("tests/arch/test_a.py", PY_TEST, "unit"),
    ],
)
def test_separate_buckets(path: str, text: str, label: str) -> None:
    assert classify(path, text).label == label


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("src/app.py", "def test_like(): pass\n"),
        ("tests/helpers.py", "x = 1\n"),
        ("docs/readme.md", "# test\n"),
        ("src/Service.cs", "class S {}"),
    ],
)
def test_not_a_test(path: str, text: str) -> None:
    assert classify(path, text) == classify(path, text, NO_HINTS)
    assert classify_test_file(path, text) == "not-a-test"


def test_defaults() -> None:
    unit = classify("tests/test_a.py", PY_TEST)
    assert (unit.label, unit.tier, unit.confidence, unit.cases) == ("unit", 4, "low", 1)
    feature = classify("features/checkout.feature", "Feature: x\n  Scenario: buy\n")
    assert (feature.label, feature.tier) == ("e2e", 4)
