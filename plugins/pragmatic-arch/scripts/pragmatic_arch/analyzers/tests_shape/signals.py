"""Signal registries for test discovery, classification and pitfalls (Registry pattern).

Everything language- or framework-specific lives here as data, so supporting a new test
framework means adding a row, not a branch (open/closed). The classifier in
:mod:`.classify` reads these tables in tier order:

1. explicit markers (:data:`MARKER_PATTERNS`, mapped through :data:`MARKER_WORDS`);
2. path / project tokens and the file's self-description (rules in :mod:`.classify`);
3. imports and content (:data:`CONTENT_SIGNALS`, weighted);
4. the default (unit, low confidence).

Separate buckets that never count toward the shape (architecture, performance and
contract tests) are recognised first through :data:`BUCKET_SIGNALS`.

Every regular expression is linear or bounded: inputs are arbitrary repository files.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from pragmatic_arch.core.model import Severity

UNIT = "unit"
INTEGRATION = "integration"
E2E = "e2e"
ARCHITECTURE = "architecture"
PERFORMANCE = "performance"
CONTRACT = "contract"
NOT_A_TEST = "not-a-test"

TIERS: tuple[str, ...] = (UNIT, INTEGRATION, E2E)
"""Labels that make up the test shape, lightest first."""

BUCKETS: tuple[str, ...] = (ARCHITECTURE, PERFORMANCE, CONTRACT)
"""Labels counted separately (``counts.other``), never part of the shape."""

LABELS: tuple[str, ...] = (*TIERS, *BUCKETS, NOT_A_TEST)
"""Every value :func:`~.classify.classify_test_file` can return."""

HEAVINESS: Mapping[str, int] = MappingProxyType({UNIT: 0, INTEGRATION: 1, E2E: 2})
"""Tie-break order: one real browser or database dependency dominates a file."""

EXTENSION_FAMILY: Mapping[str, str] = MappingProxyType(
    {
        ".py": "python",
        ".js": "js",
        ".jsx": "js",
        ".mjs": "js",
        ".cjs": "js",
        ".ts": "js",
        ".tsx": "js",
        ".mts": "js",
        ".cts": "js",
        ".java": "java",
        ".kt": "java",
        ".scala": "scala",
        ".cs": "csharp",
        ".feature": "gherkin",
        ".jmx": "jmeter",
        ".yml": "yaml",
        ".yaml": "yaml",
    }
)
"""File extension to language family (the unit of signal selection)."""


@dataclass(frozen=True)
class Signal:
    """One weighted piece of evidence that a file belongs to a label.

    Attributes:
        name: Short evidence name shown in metrics and messages.
        label: Label the evidence points to.
        weight: Strength within its tier (higher wins; ties go to the heavier label).
        pattern: Compiled expression searched in the file text.
        families: Language families it applies to (empty = all).
        subtype: Optional refinement (``ui-unit``, ``slice``).
    """

    name: str
    label: str
    weight: int
    pattern: re.Pattern[str]
    families: frozenset[str] = frozenset()
    subtype: str = ""

    def applies(self, family: str) -> bool:
        """Tell whether the signal is relevant for a language family.

        Args:
            family: Language family of the file.

        Returns:
            ``True`` when :attr:`families` is empty or contains ``family``.
        """
        return not self.families or family in self.families


def _sig(  # noqa: PLR0913 - compact table rows
    name: str,
    label: str,
    weight: int,
    regex: str,
    families: str = "",
    *,
    subtype: str = "",
    flags: int = re.MULTILINE,
) -> Signal:
    r"""Build a :class:`Signal` row.

    Patterns compile MULTILINE, so line-start space must be ``^[ \t]*``: ``^\s*`` spans
    newlines and is quadratic on runs of blank lines (ReDoS on a blank-ish file).

    Args:
        name: Evidence name.
        label: Target label.
        weight: Strength.
        regex: Pattern source.
        families: Space-separated language families (empty = all).
        subtype: Optional refinement.
        flags: Regex flags.

    Returns:
        The signal.
    """
    return Signal(
        name, label, weight, re.compile(regex, flags), frozenset(families.split()), subtype
    )


CONTENT_SIGNALS: tuple[Signal, ...] = (
    # E2E: a real browser, device or deployed environment.
    _sig("browser driver", E2E, 3,
         r"^[ \t]*(?:from|import)[ \t]+(?:playwright|selenium|splinter|pytest_playwright)\b",
         "python"),
    _sig("browser driver", E2E, 3,
         r"""['"](?:@playwright/test|playwright|cypress|puppeteer(?:-core)?|webdriverio"""
         r"""|selenium-webdriver|testcafe|detox|appium|nightwatch)['"]"""
         r"""|\bcy\.(?:visit|get|request)\s*\(""",
         "js"),
    _sig("browser driver", E2E, 3,
         r"\b(?:org\.openqa\.selenium|com\.microsoft\.playwright|com\.codeborne\.selenide"
         r"|io\.appium)\b",
         "java scala"),
    _sig("browser driver", E2E, 3, r"\b(?:OpenQA\.Selenium|Microsoft\.Playwright)\b", "csharp"),
    _sig("page navigation", E2E, 2, r"\bpage\.goto\s*\(", "python"),
    _sig("deployed base URL", E2E, 2,
         r"(?:environ|getenv|process\.env|Environment\.GetEnvironmentVariable)[^\n]{0,30}?"
         r"\b(?:BASE_URL|STAGING_URL|E2E_[A-Z_]{0,20}URL|APP_URL|TARGET_URL)\b"),
    # Integration: real infrastructure or the application host in-process.
    _sig("testcontainers", INTEGRATION, 3, r"\btestcontainers\b", "",
         flags=re.MULTILINE | re.IGNORECASE),
    _sig("application test client", INTEGRATION, 2,
         r"\bTestClient\b|\bASGITransport\b|AsyncClient\s*\(\s*app\s*=|\.test_client\s*\("
         r"|\bLiveServerTestCase\b|\bAPITestCase\b|\bAPIClient\b",
         "python"),
    _sig("django database", INTEGRATION, 2,
         r"pytest\.mark\.django_db|\bdjango\.test\b|\bTransactionTestCase\b", "python"),
    _sig("database or broker driver", INTEGRATION, 1,
         r"^[ \t]*(?:from|import)[ \t]+(?:psycopg2?|asyncpg|pymongo|motor|redis|pika|aio_pika"
         r"|aiokafka|kafka|sqlalchemy|sqlmodel|sqlite3|elasticsearch|boto3)\b",
         "python"),
    _sig("application test client", INTEGRATION, 2,
         r"""['"]supertest['"]|\bcreateNestApplication\s*\(|\brequest\s*\(\s*app\b""", "js"),
    _sig("database or broker driver", INTEGRATION, 1,
         r"""['"](?:pg|mongodb|mongoose|amqplib|mysql2?|ioredis|redis|kafkajs|typeorm"""
         r"""|@prisma/client|knex|sequelize)['"]""",
         "js"),
    _sig("framework test slice", INTEGRATION, 2,
         r"@(?:SpringBootTest|DataJpaTest|DataJdbcTest|JdbcTest|DataMongoTest|DataR2dbcTest"
         r"|WebMvcTest|WebFluxTest|RestClientTest|QuarkusTest|QuarkusIntegrationTest"
         r"|MicronautTest|EmbeddedKafka|AutoConfigureMockMvc)\b|\bMockMvc\b|\bWebTestClient\b"
         r"|\bTestRestTemplate\b",
         "java", subtype="slice"),
    _sig("HTTP API client", INTEGRATION, 2, r"\bio\.restassured\b|\bRestAssured\b", "java"),
    _sig("HTTP stub server", INTEGRATION, 1, r"\b[Ww]ire[Mm]ock\b", "java js csharp"),
    _sig("application test host", INTEGRATION, 2,
         r"\bWebApplicationFactory\s*<|Microsoft\.AspNetCore\.Mvc\.Testing"
         r"|\bDistributedApplicationTestingBuilder\b|Aspire\.Hosting\.Testing"
         r"|\bRespawn(?:er)?\b|\bAlbaHost\b|\bTestServer\b",
         "csharp"),
    # Unit: mocking libraries and component renderers only.
    _sig("mocking library", UNIT, 1,
         r"\bunittest\.mock\b|from\s+unittest\s+import\s+mock\b|\bMagicMock\b|\bmocker\b",
         "python"),
    _sig("mocking library", UNIT, 1,
         r"""\b(?:jest|vi)\.(?:fn|mock|spyOn)\s*\(|['"]sinon['"]""", "js"),
    _sig("component renderer", UNIT, 2,
         r"""['"]@testing-library/|['"](?:jsdom|happy-dom|enzyme)['"]|\bTestBed\b"""
         r"""|@vue/test-utils""",
         "js", subtype="ui-unit"),
    _sig("mocking library", UNIT, 1,
         r"\bMockito\b|@Mock\b|@InjectMocks\b|\bmockk\b|@MockK\b", "java"),
    _sig("mocking library", UNIT, 1,
         r"\bMoq\b|\bnew\s+Mock\s*<|\bNSubstitute\b|\bSubstitute\.For\s*<|\bFakeItEasy\b"
         r"|\bA\.Fake\s*<",
         "csharp"),
)  # fmt: skip
"""Tier-3 evidence (imports and content), weighted within the tier."""

BUCKET_SIGNALS: tuple[Signal, ...] = (
    # Book Step 7: architecture tests guard module boundaries; not part of the shape.
    _sig("architecture rules", ARCHITECTURE, 1,
         r"\bcom\.tngtech\.archunit\b|\bArchUnitNET\b|\bNetArchTest\b|\bpytest_archon\b"
         r"|^[ \t]*from[ \t]+archon\b|['\"](?:tsarch|ts-arch|arch-unit-ts|archunit)['\"]"
         r"|\bimportlinter\b"),
    _sig("load test", PERFORMANCE, 1, r"^[ \t]*(?:from|import)[ \t]+locust\b", "python"),
    _sig("load test", PERFORMANCE, 1, r"""['"]k6(?:/[\w-]{1,40})?['"]""", "js"),
    _sig("load test", PERFORMANCE, 1, r"\bio\.gatling\b|\bextends\s+Simulation\b", "java scala"),
    _sig("load test", PERFORMANCE, 1, r"\bNBomber\b", "csharp"),
    _sig("consumer-driven contract", CONTRACT, 1,
         r"\bau\.com\.dius\.pact\b|@pact-foundation/|\bPactNet\b|^[ \t]*(?:from|import)[ \t]+pact\b"
         r"|\bpact_python\b|org\.springframework\.cloud\.contract|\bPactV[34]\b"
         r"|\bPactBuilder\b"),
)  # fmt: skip
"""Evidence for the separate buckets; checked before the tiers."""

ARTILLERY = re.compile(r"^config:[ \t]*$.*?^scenarios:[ \t]*$", re.MULTILINE | re.DOTALL)
"""Artillery load-test YAML (top-level ``config:`` then ``scenarios:``)."""

MARKER_WORDS: Mapping[str, str] = MappingProxyType(
    {
        "unit": UNIT,
        "unittest": UNIT,
        "unittests": UNIT,
        "integration": INTEGRATION,
        "integrationtest": INTEGRATION,
        "integrationtests": INTEGRATION,
        "integ": INTEGRATION,
        "component": INTEGRATION,
        "db": INTEGRATION,
        "database": INTEGRATION,
        "api": INTEGRATION,
        "e2e": E2E,
        "end2end": E2E,
        "endtoend": E2E,
        "smoke": E2E,
        "acceptance": E2E,
        "ui": E2E,
        "browser": E2E,
        "system": E2E,
        "functional": INTEGRATION,
        "journey": E2E,
    }
)
"""Explicit marker/tag/category words (normalised: lowercase, alphanumerics only)."""

MARKER_PATTERNS: Mapping[str, tuple[re.Pattern[str], ...]] = MappingProxyType(
    {
        "python": (
            re.compile(r"\bpytest\.mark\.([A-Za-z_]\w{0,40})"),
            re.compile(r"@tag\(\s*['\"]([\w-]{1,40})"),
        ),
        "js": (re.compile(r"""['"`][^'"`\n]{0,200}?@([A-Za-z][\w-]{0,40})"""),),
        "java": (
            re.compile(r"@Tag\(\s*\"([^\"\n]{1,60})\""),
            re.compile(r"@Category\(\s*\{?\s*([\w.]{1,120})"),
        ),
        "csharp": (
            re.compile(
                r"\b(?:Trait\(\s*\"Category\"\s*,|Category\(|TestCategory\()\s*\"([^\"\n]{1,60})\""
            ),
        ),
    }
)
"""Tier-1 explicit marker expressions per language family (group 1 = the marker word)."""

HEADER_PHRASE = re.compile(
    r"\b(smoke|end[- ]to[- ]end|e2e|acceptance|system|ui|integration|unit)[- ]tests?\b"
)
"""Self-description in a file's leading docstring or comment ("Smoke tests. ...")."""

HEADER_WORDS: Mapping[str, str] = MappingProxyType(
    {
        "smoke": E2E,
        "end-to-end": E2E,
        "end to end": E2E,
        "end-to end": E2E,
        "end to-end": E2E,
        "e2e": E2E,
        "acceptance": E2E,
        "system": E2E,
        "ui": E2E,
        "integration": INTEGRATION,
        "unit": UNIT,
    }
)
"""Header phrase head word to label."""

WEAK_DIR_WORDS: Mapping[str, tuple[str, int]] = MappingProxyType(
    {
        "functional": (INTEGRATION, 1),
        "system": (E2E, 1),
        "api": (INTEGRATION, 1),
        "persistence": (INTEGRATION, 1),
        "repository": (INTEGRATION, 1),
        "repositories": (INTEGRATION, 1),
        "db": (INTEGRATION, 1),
        "database": (INTEGRATION, 1),
    }
)
"""Ambiguous directory words used only as weak tier-3 evidence. ``FunctionalTests`` in
.NET (and ``tests/functional`` with WebTest-style clients) usually means in-process API
tests, so it leans integration; real browser tests carry a stronger browser-driver signal."""


@dataclass(frozen=True)
class FakeTech:
    """A fake or in-memory stand-in for production infrastructure.

    Attributes:
        name: Technology name shown in findings.
        pattern: Expression found in test code.
        conditional: ``True`` when the stand-in is the real engine run in memory (SQLite,
            H2): it is a fake only when production uses another relational database.
        severity: Finding severity.
        families: Language families it applies to (empty = all).
    """

    name: str
    pattern: re.Pattern[str]
    conditional: bool
    severity: Severity
    families: frozenset[str] = frozenset()


def _fake(
    name: str,
    regex: str,
    families: str = "",
    *,
    conditional: bool = False,
    severity: Severity = Severity.MEDIUM,
) -> FakeTech:
    """Build a :class:`FakeTech` row.

    Args:
        name: Technology name.
        regex: Pattern source (multiline).
        families: Space-separated families (empty = all).
        conditional: See :attr:`FakeTech.conditional`.
        severity: Finding severity.

    Returns:
        The row.
    """
    return FakeTech(
        name, re.compile(regex, re.MULTILINE), conditional, severity, frozenset(families.split())
    )  # fmt: skip


FAKE_TECHS: tuple[FakeTech, ...] = (
    _fake("in-memory SQLite", r":memory:|mode=memory", conditional=True),
    _fake("H2 in-memory database",
          r"jdbc:h2:mem|\borg\.h2\b|\bH2Dialect\b|EmbeddedDatabaseType\.H2", "java",
          conditional=True),
    _fake("EF Core in-memory provider", r"\bUseInMemoryDatabase\s*\(", "csharp"),
    _fake("mongomock", r"\bmongomock\b", "python"),
    _fake("mongodb-memory-server", r"mongodb-memory-server|\bMongoMemoryServer\b", "js",
          severity=Severity.LOW),
    _fake("fake Redis", r"""\bfakeredis\b|['"](?:redis-mock|ioredis-mock)['"]""", "python js"),
    _fake("moto AWS mock",
          r"^[ \t]*(?:from|import)[ \t]+moto\b|@mock_(?:aws|s3|sqs|sns|dynamodb\w*)\b",
          "python"),
    _fake("pg-mem", r"""['"]pg-mem['"]""", "js"),
)  # fmt: skip
"""Stand-ins the book warns against in integration tests (they also count as tier-3
integration evidence: the test does touch a database, just not a real one)."""

RELATIONAL: frozenset[str] = frozenset({"postgres", "mysql", "sqlserver", "oracle"})
"""Production databases an in-memory SQLite/H2 cannot faithfully stand in for."""

PROD_DB_PATTERNS: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        "postgres": re.compile(
            r"postgres|psycopg|asyncpg|npgsql|pgvector|\"pg\"\s*:|jdbc:postgresql", re.IGNORECASE
        ),
        "mysql": re.compile(r"mysql|mariadb", re.IGNORECASE),
        "sqlserver": re.compile(r"sqlserver|mssql|SqlClient", re.IGNORECASE),
        "oracle": re.compile(r"\boracle\b|ojdbc", re.IGNORECASE),
        "mongodb": re.compile(r"mongo", re.IGNORECASE),
        "redis": re.compile(r"redis", re.IGNORECASE),
        "sqlite": re.compile(r"sqlite", re.IGNORECASE),
    }
)
"""Production database technologies recognised in manifests and compose files."""


@dataclass(frozen=True)
class FlakyMarker:
    """A marker that hides non-deterministic or order-dependent tests.

    Attributes:
        kind: ``retry``, ``order`` or ``skip``.
        pattern: Expression (multiline).
        severity: Finding severity.
        families: Language families of test files it applies to; ``config`` marks
            expressions searched in test-runner configuration files.
    """

    kind: str
    pattern: re.Pattern[str]
    severity: Severity
    families: frozenset[str]


def _flaky(kind: str, regex: str, families: str) -> FlakyMarker:
    """Build a :class:`FlakyMarker` row (retries and ordering weigh more than skips).

    Args:
        kind: Marker kind.
        regex: Pattern source.
        families: Space-separated families (``config`` for runner configuration).

    Returns:
        The row.
    """
    severity = Severity.LOW if kind == "skip" else Severity.MEDIUM
    return FlakyMarker(kind, re.compile(regex, re.MULTILINE), severity, frozenset(families.split()))


FLAKY_MARKERS: tuple[FlakyMarker, ...] = (
    _flaky("retry", r"@pytest\.mark\.flaky\b|^[ \t]*@flaky\b", "python"),
    _flaky("retry", r"\bjest\.retryTimes\s*\(|\bthis\.retries\s*\(|\bretries\s*:\s*[1-9]", "js"),
    _flaky("retry", r"@RetryingTest\b|@RepeatedIfExceptionsTest\b", "java"),
    _flaky("retry", r"\[\s*(?:Retry\s*\(|RetryFact\b|RetryTheory\b|Flaky\b)", "csharp"),
    _flaky("retry",
           r"--reruns(?:=|\s+)[1-9]|\breruns\s*=\s*[1-9]|rerunFailingTestsCount\D{0,40}[1-9]"
           r"|\bretries['\"]?\s*:\s*(?:[^,\n}]{0,60}?\?\s*)?[1-9]|--retries(?:=|\s+)[1-9]"
           r"|\brunMode['\"]?\s*:\s*[1-9]",
           "config"),
    _flaky("order",
           r"@pytest\.mark\.order\b|@pytest\.mark\.run\(\s*order|@pytest\.mark\.dependency\("
           r"\s*depends",
           "python"),
    _flaky("order",
           r"\btest\.describe\.serial\b|\bdescribe\.configure\(\s*\{[^}]{0,80}mode\s*:\s*['\"]serial",
           "js"),
    _flaky("order", r"@TestMethodOrder\b|@FixMethodOrder\b|@Order\(", "java"),
    _flaky("order", r"[\[,]\s*Order\s*\(|\bTestCaseOrderer\b", "csharp"),
    _flaky("skip", r"@pytest\.mark\.skip\b|@unittest\.skip\b", "python"),
    _flaky("skip",
           r"(?<![\w.$])(?:it|test|describe)\.skip\s*\(|(?<![\w.$])x(?:it|describe|test)\s*\(",
           "js"),
    _flaky("skip", r"@Disabled\b|@Ignore\b", "java"),
    _flaky("skip",
           r"\b(?:Fact|Theory)\s*\([^)\]\n]{0,80}\bSkip\s*=|[\[,]\s*Ignore\s*[\](]", "csharp"),
)  # fmt: skip
"""Retry, ordering and skip markers (book: flaky E2E rerun loops, order-dependent tests)."""

RUNNER_CONFIG = re.compile(
    r"(?:^|/)(?:pytest\.ini|pyproject\.toml|setup\.cfg|tox\.ini|package\.json|pom\.xml"
    r"|build\.gradle(?:\.kts)?|Jenkinsfile|\.gitlab-ci\.ya?ml|azure-pipelines\.ya?ml"
    r"|bitbucket-pipelines\.ya?ml|\.mocharc\.[\w.]+"
    r"|(?:playwright|cypress|jest|vitest)(?:\.[\w-]+)*\.config\.(?:[cm]?[jt]s|json)"
    r"|\.github/workflows/[^/]+\.ya?ml)$"
)
"""Test-runner configuration files searched for retry settings."""
