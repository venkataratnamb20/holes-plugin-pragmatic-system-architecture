r"""Holism coverage: evidence that every key area of the system gets attention.

Book Step 1 (pragmatism and holism): infrastructure, code, testing, security, release
and documentation each deserve similar focus, and an architect's background biases
which ones get neglected. This analyzer looks for cheap, file-level evidence per key
area and reports the areas without any:

* ``HOL-GAP`` (holism-gap) is INFO and stage-aware: a 3-4 week MVP may consciously
  defer monitoring, IaC or release tooling (03 D11), so the message for early-stage
  projects asks for a recorded deferral, while established projects are told the gap
  now matters. Two areas are never deferred (06 shift-left, 08 D12): missing automated
  tests and missing security tooling are LOW;
* ``HOL-NO-ADR`` (no-adr) fires when no Architecture Decision Log exists although the
  repository has at least one deployable unit (07a: start the log on day one). The
  deployable count comes from the ``deployment`` analyzer when it ran, else from a
  cheap Dockerfile/compose/Procfile check.

Each area is detected by a small Strategy function over the snapshot's paths (plus a
capped number of manifest, CI and entry-point reads); the detectors live in a Registry
(``_DETECTORS``) so new areas or tools are data, not new control flow.

Examples:
    >>> from pragmatic_arch.core.fs import snapshot_from_texts
    >>> from pragmatic_arch.core.config import parse_config
    >>> from datetime import datetime, timezone
    >>> snap = snapshot_from_texts({"README.md": "# x\n", "tests/test_a.py": "x = 1\n"})
    >>> ctx = Context(now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    >>> result = ANALYZER(snap, parse_config({}), ctx)
    >>> [a for a, v in result.metrics["areas"].items() if v["present"]]
    ['tests', 'docs']
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from pragmatic_arch.core.config import Config
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.metrics import Area, HolismMetrics
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity, sort_findings
from pragmatic_arch.core.registry import AnalyzerSpec, Context
from pragmatic_arch.core.rules import Rule
from pragmatic_arch.core.textutil import tokens

NAME = "holism"
AREAS: tuple[str, ...] = (
    "ci",
    "tests",
    "iac",
    "monitoring",
    "security_tooling",
    "adr",
    "docs",
    "release",
)
"""Key areas, in report order."""

MAX_EVIDENCE = 5
"""Evidence entries kept per area (the rest is summarised as ``(+N more)``)."""

MAX_READS = 300
"""Upper bound on manifest/CI/entry-point files read per area (cheap by design)."""

EARLY_MAX_CODE_FILES = 300
"""Plugin default: below this many source files (and with at most one deployable and
three active authors) a project is treated as early-stage when wording gaps."""

# --------------------------------------------------------------------------- rules

GAP = Rule(
    "HOL-GAP",
    "holism-gap",
    Severity.INFO,
    1,
    "A key area of the system shows no evidence of attention.",
    "Give infrastructure, code, testing, security, release, observability and "
    "documentation similar attention: add the missing piece at the smallest useful "
    "scale, or record in an ADR why it is consciously deferred and when to revisit.",
    confidence="medium",
    misconception="Areas outside my background (infra or code) can wait indefinitely.",
)
_GAP_TESTS = replace(GAP, severity=Severity.LOW, confidence="high")
"""Missing tests: never deferred (shift-left), and absence of test files is reliable."""
_GAP_SECURITY = replace(GAP, severity=Severity.LOW, confidence="low")
"""Missing security tooling: never deferred, but org-level settings are invisible."""

NO_ADR = Rule(
    "HOL-NO-ADR",
    "no-adr",
    Severity.LOW,
    7,
    "The repository ships deployable units but has no Architecture Decision Log.",
    "Start the log at the repository root (architecture-decision-log/, first record "
    "0001-record-architecture-decisions; `pa adr init`) and add each ADR in the same "
    "change as the decision it records.",
)

RULES: tuple[Rule, ...] = (GAP, NO_ADR)

_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "ci": "CI",
        "tests": "Tests",
        "iac": "Infrastructure as code",
        "monitoring": "Monitoring/observability",
        "security_tooling": "Security tooling",
        "adr": "Decision log",
        "docs": "Documentation",
        "release": "Release configuration",
    }
)
_HINTS: Mapping[str, str] = MappingProxyType(
    {
        "ci": "no CI pipeline (GitHub Actions, GitLab CI, Azure Pipelines, Jenkins ...)",
        "tests": "no automated test files",
        "iac": "no infrastructure as code (Terraform, Bicep, Pulumi, Kubernetes/Helm "
        "manifests, compose files)",
        "monitoring": "no monitoring, tracing or logging configuration (OpenTelemetry, "
        "Prometheus, Sentry, Application Insights, logging config)",
        "security_tooling": "no dependency-update bot or security scanner (Dependabot, "
        "Renovate, CodeQL, Semgrep, Bandit, gitleaks, Trivy ...)",
        "adr": "no architecture decision log",
        "docs": "no README or docs folder",
        "release": "no release configuration (release/deploy workflow, changelog, release tooling)",
    }
)

# --------------------------------------------------------------------------- vocabularies

_CODE_LANGUAGES = frozenset(
    {"python", "typescript", "javascript", "java", "kotlin", "csharp", "go", "ruby", "php"}
)
_CI_FILES: Mapping[str, str] = MappingProxyType(
    {
        ".gitlab-ci.yml": "GitLab CI",
        "azure-pipelines.yml": "Azure Pipelines",
        "azure-pipelines.yaml": "Azure Pipelines",
        "jenkinsfile": "Jenkins",
        "bitbucket-pipelines.yml": "Bitbucket Pipelines",
        ".travis.yml": "Travis CI",
        ".drone.yml": "Drone",
        "appveyor.yml": "AppVeyor",
        ".appveyor.yml": "AppVeyor",
        "cloudbuild.yaml": "Cloud Build",
        "cloudbuild.yml": "Cloud Build",
        "buildspec.yml": "AWS CodeBuild",
        ".woodpecker.yml": "Woodpecker",
    }
)
_CI_DIRS = (".github/workflows/", ".circleci/", ".buildkite/", ".azure-pipelines/", ".tekton/")
_TEST_DIR_TOKENS = frozenset({"test", "tests", "spec", "specs", "e2e"})
_IAC_SUFFIXES = (".tf", ".tf.json", ".bicep", ".tfvars")
_IAC_NAMES = frozenset(
    {
        "pulumi.yaml", "pulumi.yml", "cdk.json", "serverless.yml", "serverless.yaml",
        "chart.yaml", "kustomization.yaml", "kustomization.yml", "skaffold.yaml",
        "ansible.cfg", "azuredeploy.json", "terragrunt.hcl",
    }
)  # fmt: skip
_IAC_DIRS = frozenset(
    {
        "k8s", "kubernetes", "kube", "helm", "charts", "kustomize", "terraform", "pulumi",
        "ansible", "cloudformation", "infra", "infrastructure", "iac", "deploy",
        "deployment", "deployments", "manifests",
    }
)  # fmt: skip
_IAC_DIR_LANGUAGES = frozenset({"yaml", "hcl"})
_COMPOSE = re.compile(r"(?:docker-)?compose(?:[.-][\w.-]+)?\.ya?ml")
_MANIFEST_NAMES = frozenset(
    {
        "pyproject.toml", "pipfile", "setup.cfg", "setup.py", "package.json",
        "directory.packages.props", "directory.build.props", "packages.config", "pom.xml",
        "build.gradle", "build.gradle.kts", "go.mod", "gemfile", "composer.json", "cargo.toml",
    }
)  # fmt: skip
_ENTRYPOINTS = frozenset(
    {
        "main.py", "app.py", "__main__.py", "settings.py", "wsgi.py", "asgi.py", "program.cs",
        "startup.cs", "main.ts", "server.ts", "index.ts", "app.ts", "main.js", "server.js",
        "index.js", "app.js",
    }
)  # fmt: skip
_MONITORING_DEPS = re.compile(
    r"opentelemetry|prometheus|prom-client|micrometer|sentry|applicationinsights|ddtrace"
    r"|dd-trace|datadog|newrelic|elastic-apm|elasticapm|honeycomb|jaeger|zipkin|structlog"
    r"|loguru|serilog|\bnlog\b|winston|\bpino\b|log4j|logback|statsd",
    re.IGNORECASE,
)
_MONITORING_CODE = re.compile(
    r"logging\.basicConfig|logging\.config|dictConfig|fileConfig|structlog|sentry_sdk"
    r"|Sentry\.init|AddOpenTelemetry|UseOpenTelemetry|UseSerilog|AddSerilog"
    r"|AddApplicationInsights\w*|prometheus|opentelemetry",
    re.IGNORECASE,
)
_MONITORING_FILES = frozenset(
    {
        "prometheus.yml", "prometheus.yaml", "alertmanager.yml", "alertmanager.yaml",
        "datadog.yaml", "newrelic.ini", "newrelic.yml", "newrelic.js", "sentry.properties",
        ".sentryclirc", "logging.conf", "logging.ini", "logging.yaml", "logging.yml",
        "logging.json", "log4j2.xml", "log4j.properties", "logback.xml",
        "logback-spring.xml", "nlog.config", "applicationinsights.json",
        "applicationinsights.config",
    }
)  # fmt: skip
_MONITORING_DIRS = frozenset({"grafana", "prometheus", "otel", "opentelemetry", "alertmanager"})
_SECURITY_FILES: Mapping[str, str] = MappingProxyType(
    {
        ".github/dependabot.yml": "Dependabot",
        ".github/dependabot.yaml": "Dependabot",
        "renovate.json": "Renovate",
        "renovate.json5": "Renovate",
        ".renovaterc": "Renovate",
        ".renovaterc.json": "Renovate",
        ".github/renovate.json": "Renovate",
        ".github/renovate.json5": "Renovate",
        ".gitlab/renovate.json": "Renovate",
        ".semgrep.yml": "Semgrep",
        ".semgrep.yaml": "Semgrep",
        ".gitleaks.toml": "gitleaks",
        ".bandit": "Bandit",
        ".snyk": "Snyk",
        ".secrets.baseline": "detect-secrets",
        "trivy.yaml": "Trivy",
        ".trivyignore": "Trivy",
        "sonar-project.properties": "SonarQube",
    }
)
_SECURITY_TOOLS = re.compile(
    r"codeql|semgrep|bandit|gitleaks|trufflehog|detect-secrets|trivy|grype|snyk"
    r"|dependency-check|pip-audit|\bsafety\s+(?:check|scan)\b|osv-scanner|checkov|tfsec"
    r"|\bkics\b|sonar|zaproxy|owasp[-_ ]zap|dependency-review-action|ossf/scorecard"
    r"|govulncheck|brakeman|(?:npm|yarn|pnpm)\s+audit|--vulnerable|\"renovate\"\s*:",
    re.IGNORECASE,
)
_SECURITY_CONFIGS = frozenset({".pre-commit-config.yaml", "pyproject.toml", "package.json"})
_ADR_DIRS = frozenset(
    {
        "architecturedecisionlog", "architecturedecisionlogs", "adr", "adrs", "decisions",
        "decisionlog", "architecturedecisions", "architecturedecisionrecords",
        "decisionrecords",
    }
)  # fmt: skip
_RECORD_SUFFIXES = (".md", ".markdown", ".adoc", ".txt", ".rst")
_NOT_RECORDS = frozenset({"readme", "index", "template", "adr-template", "toc"})
_DOC_DIRS = frozenset({"docs", "doc", "documentation"})
_DOC_SUFFIXES = (".md", ".markdown", ".adoc", ".rst", ".txt")
_DOC_NAMES = frozenset({"mkdocs.yml", "mkdocs.yaml", "architecture.md", "contributing.md"})
_RELEASE_NAMES = frozenset(
    {
        "release-please-config.json", ".release-please-manifest.json", "cliff.toml",
        ".bumpversion.cfg", ".bumpversion.toml", "gitversion.yml", "procfile", "fly.toml",
        "vercel.json", "netlify.toml", "appspec.yml",
    }
)  # fmt: skip
_RELEASE_PREFIXES = (".releaserc", "release.config.", ".goreleaser.", "changelog")
_RELEASE_DIRS = (".changeset/", ".elasticbeanstalk/")
_RELEASE_WORKFLOW = frozenset({"release", "releases", "deploy", "deployment", "publish", "cd"})
_RELEASE_TOOLS = re.compile(
    r"semantic-release|release-it|standard-version|@changesets/cli|release-please",
    re.IGNORECASE,
)
_AUTOMATED = frozenset({"continuous-deployment", "continuous-delivery"})
_DEPLOYABLE_NAMES = frozenset({"procfile", "serverless.yml", "serverless.yaml", "fly.toml"})

# --------------------------------------------------------------------------- inputs


@dataclass(frozen=True)
class _Inputs:
    """What the detectors may look at.

    Attributes:
        paths: Every file path of the snapshot (sorted).
        languages: Path to detected language.
        read: Reads a file's text through the snapshot.
        cfg: Configuration.
        results: Results of analyzers that already ran.
    """

    paths: tuple[str, ...]
    languages: Mapping[str, str]
    read: Callable[[str], str]
    cfg: Config
    results: Mapping[str, AnalyzerResult]


def _base(path: str) -> str:
    """Return the lowercase file name.

    Args:
        path: Repository-relative path.

    Returns:
        The last path segment, lowercased.
    """
    return path.rsplit("/", 1)[-1].lower()


def _dirs(path: str) -> list[str]:
    """Return the lowercase directory segments of a path.

    Args:
        path: Repository-relative path.

    Returns:
        Directory names, outermost first.
    """
    return [d.lower() for d in path.split("/")[:-1]]


def _metric(results: Mapping[str, AnalyzerResult], analyzer: str, key: str) -> object:
    """Read one metric of a neighbouring analyzer (``None`` when it did not run).

    Args:
        results: Analyzer results so far.
        analyzer: Analyzer name.
        key: Metric key.

    Returns:
        The raw value.
    """
    found = results.get(analyzer)
    return found.metrics.get(key) if found is not None else None


def _int_metric(results: Mapping[str, AnalyzerResult], analyzer: str, key: str) -> int | None:
    """Read an integer metric, ignoring malformed values.

    Args:
        results: Analyzer results so far.
        analyzer: Analyzer name.
        key: Metric key.

    Returns:
        The integer, or ``None``.
    """
    value = _metric(results, analyzer, key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _grep(
    inputs: _Inputs, paths: Iterable[str], pattern: re.Pattern[str], *, limit: int = MAX_READS
) -> list[str]:
    """Search a capped number of files and report ``path: needle`` per distinct match.

    Args:
        inputs: Detector inputs.
        paths: Candidate files.
        pattern: Needles.
        limit: Maximum files read.

    Returns:
        Evidence strings.
    """
    found: list[str] = []
    for path in list(paths)[:limit]:
        needles = sorted({m.lower() for m in pattern.findall(inputs.read(path))})
        found.extend(f"{path}: {needle}" for needle in needles)
    return found


def _ci_files(paths: Iterable[str]) -> list[str]:
    """List CI configuration files.

    Args:
        paths: Repository paths.

    Returns:
        CI files in path order.
    """
    return [
        p
        for p in paths
        if _base(p) in _CI_FILES
        or (p.startswith(_CI_DIRS) and _base(p).endswith((".yml", ".yaml")))
    ]


# --------------------------------------------------------------------------- detectors


def _ci(inputs: _Inputs) -> list[str]:
    """Detect CI pipelines (files, plus the release analyzer's CI systems).

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence.
    """
    systems = _metric(inputs.results, "release", "ci_systems")
    listed = systems if isinstance(systems, list) else []
    from_release = [f"release analyzer: {s}" for s in listed if isinstance(s, str)]
    return [*_ci_files(inputs.paths), *from_release]


def _is_test_file(path: str, language: str) -> bool:
    """Tell whether a source file is an automated test.

    Args:
        path: Repository-relative path.
        language: Detected language.

    Returns:
        ``True`` for code files in test folders or named by test conventions.
    """
    if language not in _CODE_LANGUAGES or _base(path) in {"__init__.py", "conftest.py"}:
        return False
    if any(frozenset(tokens(d)) & _TEST_DIR_TOKENS for d in path.split("/")[:-1]):
        return True
    stem, _, suffixes = path.rsplit("/", 1)[-1].partition(".")
    words = tokens(stem)
    return bool(words) and (
        words[0] == "test"
        or words[-1] in {"test", "tests", "spec"}
        or bool(frozenset(tokens(suffixes)) & {"test", "spec"})
    )


def _tests(inputs: _Inputs) -> list[str]:
    """Detect automated tests (files, plus the tests_shape analyzer's case counts).

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence.
    """
    evidence: list[str] = []
    found = [p for p in inputs.paths if _is_test_file(p, inputs.languages[p])]
    if found:
        evidence.append(f"{len(found)} test file(s), e.g. {found[0]}")
    counts = _metric(inputs.results, "tests_shape", "counts")
    if isinstance(counts, dict):
        cases = sum(v for v in counts.values() if isinstance(v, int) and not isinstance(v, bool))
        if cases:
            evidence.append(f"tests_shape: {cases} test case(s)")
    return evidence


def _iac(inputs: _Inputs) -> list[str]:
    """Detect infrastructure as code, orchestration manifests and compose files.

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence.
    """
    found: list[str] = []
    for path in inputs.paths:
        base = _base(path)
        dirs = _dirs(path)
        if (
            base.endswith(_IAC_SUFFIXES)
            or base in _IAC_NAMES
            or _COMPOSE.fullmatch(base)
            or (inputs.languages[path] in _IAC_DIR_LANGUAGES and set(dirs) & _IAC_DIRS)
            or (base in {"program.cs", "apphost.cs"} and any(d.endswith("apphost") for d in dirs))
        ):
            found.append(path)
    return found


def _monitoring(inputs: _Inputs) -> list[str]:
    """Detect monitoring, tracing, error tracking and logging configuration.

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence.
    """
    files = [
        p
        for p in inputs.paths
        if _base(p) in _MONITORING_FILES
        or _base(p).startswith("otel")
        or set(_dirs(p)) & _MONITORING_DIRS
    ]
    manifests = [
        p
        for p in inputs.paths
        if _base(p) in _MANIFEST_NAMES
        or _base(p).endswith((".csproj", ".fsproj"))
        or (_base(p).startswith("requirements") and _base(p).endswith((".txt", ".in")))
        or (_base(p).startswith("appsettings") and _base(p).endswith(".json"))
    ]
    entrypoints = [p for p in inputs.paths if _base(p) in _ENTRYPOINTS]
    return [
        *files,
        *_grep(inputs, manifests, _MONITORING_DEPS),
        *_grep(inputs, entrypoints, _MONITORING_CODE),
    ]


def _security(inputs: _Inputs) -> list[str]:
    """Detect dependency-update bots and security scanners (config files and CI steps).

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence.
    """
    named = [
        f"{_SECURITY_FILES[p.lower()]} ({p})" for p in inputs.paths if p.lower() in _SECURITY_FILES
    ]
    ci = _ci_files(inputs.paths)
    codeql = [f"CodeQL ({p})" for p in ci if "codeql" in _base(p)]
    codeql += [f"CodeQL ({p})" for p in inputs.paths if p.lower().startswith(".github/codeql/")]
    configs = [p for p in inputs.paths if _base(p) in _SECURITY_CONFIGS]
    return [*named, *codeql, *_grep(inputs, [*ci, *configs], _SECURITY_TOOLS)]


def _adr(inputs: _Inputs) -> list[str]:
    """Detect an Architecture Decision Log (configured ``adr_dir`` or a known folder name).

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence such as ``docs/adr (3 records)``.
    """
    configured = (inputs.cfg.adr_dir or "").strip("/")
    records: dict[str, int] = {}
    for path in inputs.paths:
        folder, _, name = path.rpartition("/")
        stem = name.rsplit(".", 1)[0].lower()
        if not name.lower().endswith(_RECORD_SUFFIXES) or stem in _NOT_RECORDS:
            continue
        if configured:
            matches = folder == configured or folder.startswith(configured + "/")
            key = configured
        else:
            matches = "".join(tokens(folder.rsplit("/", 1)[-1])) in _ADR_DIRS
            key = folder
        if matches:
            records[key] = records.get(key, 0) + 1
    return [f"{d} ({n} record{'s' * (n != 1)})" for d, n in sorted(records.items())]


def _docs(inputs: _Inputs) -> list[str]:
    """Detect project documentation (root README, docs folders, doc-site config).

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence.
    """
    docs_dir = inputs.cfg.docs_dir.strip("/") + "/"
    found: list[str] = []
    for path in inputs.paths:
        base = _base(path)
        top = "/" not in path
        in_docs = (path.split("/", 1)[0].lower() in _DOC_DIRS and base.endswith(_DOC_SUFFIXES)) or (
            path.startswith(docs_dir)
        )
        if (top and base.startswith("readme")) or (top and base in _DOC_NAMES) or in_docs:
            found.append(path)
    return found


def _release(inputs: _Inputs) -> list[str]:
    """Detect release configuration: release tooling, deploy workflows, changelogs.

    Args:
        inputs: Detector inputs.

    Returns:
        Evidence (including the release analyzer's automation level and strategy).
    """
    found = [
        p
        for p in inputs.paths
        if _base(p) in _RELEASE_NAMES
        or _base(p).startswith(_RELEASE_PREFIXES)
        or p.startswith(_RELEASE_DIRS)
    ]
    found += [
        p
        for p in _ci_files(inputs.paths)
        if frozenset(tokens(_base(p).rsplit(".", 1)[0])) & _RELEASE_WORKFLOW
    ]
    packages = [p for p in inputs.paths if _base(p) == "package.json"]
    found += _grep(inputs, packages, _RELEASE_TOOLS)
    automation = _metric(inputs.results, "release", "automation")
    if automation in _AUTOMATED:
        found.append(f"release analyzer: automation {automation}")
    strategy = _metric(inputs.results, "release", "deploy_strategy")
    if isinstance(strategy, str) and strategy:
        found.append(f"release analyzer: strategy {strategy}")
    return found


_DETECTORS: Mapping[str, Callable[[_Inputs], list[str]]] = MappingProxyType(
    {
        "ci": _ci,
        "tests": _tests,
        "iac": _iac,
        "monitoring": _monitoring,
        "security_tooling": _security,
        "adr": _adr,
        "docs": _docs,
        "release": _release,
    }
)
"""One detection Strategy per key area (Registry)."""

# --------------------------------------------------------------------------- findings


def _capped(evidence: Sequence[str]) -> list[str]:
    """Deduplicate, sort and cap evidence.

    Args:
        evidence: Raw evidence.

    Returns:
        At most :data:`MAX_EVIDENCE` entries plus a ``(+N more)`` marker.
    """
    unique = sorted(set(evidence))
    if len(unique) <= MAX_EVIDENCE:
        return unique
    return [*unique[:MAX_EVIDENCE], f"(+{len(unique) - MAX_EVIDENCE} more)"]


def _deployables(inputs: _Inputs) -> tuple[int, str]:
    """Count deployable units: deployment analyzer first, else a cheap file check.

    Args:
        inputs: Detector inputs.

    Returns:
        ``(count, where the count comes from)``.
    """
    counted = _int_metric(inputs.results, "deployment", "deployable_count")
    if counted is not None:
        return counted, "deployment analyzer"
    found = [
        p
        for p in inputs.paths
        if _base(p) == "dockerfile"
        or _base(p).startswith("dockerfile.")
        or _base(p).endswith(".dockerfile")
        or _COMPOSE.fullmatch(_base(p))
        or _base(p) in _DEPLOYABLE_NAMES
        or _base(p) == "chart.yaml"
    ]
    return len(found), ", ".join(found[:3]) + (" ..." if len(found) > 3 else "")


def _early_stage(inputs: _Inputs, code_files: int) -> bool:
    """Tell whether gaps should be worded for an early-stage (MVP) project.

    Args:
        inputs: Detector inputs.
        code_files: Number of source files.

    Returns:
        ``False`` when the project has several deployables, several active authors or
        a large code base (thresholds are plugin defaults).
    """
    deployables = _int_metric(inputs.results, "deployment", "deployable_count") or 0
    authors = _int_metric(inputs.results, "history", "active_authors_90d") or 0
    return deployables < 2 and authors < 4 and code_files < EARLY_MAX_CODE_FILES


def _gap(area: str, *, has_code: bool, early: bool) -> Finding:
    """Build the ``HOL-GAP`` finding of one missing area.

    Args:
        area: Area name.
        has_code: Whether the repository contains source code.
        early: Whether the project looks early-stage.

    Returns:
        The finding (LOW for tests and security tooling when there is code).
    """
    label, hint = _LABELS[area], _HINTS[area]
    if has_code and area == "tests":
        message = f"{label}: {hint}; tests are never deferred, not even in an MVP (shift-left)."
        return _GAP_TESTS.at(None, key=area, message=message)
    if has_code and area == "security_tooling":
        message = (
            f"{label}: {hint}; security checks belong in CI from day one. Organisation-level "
            "settings (e.g. default CodeQL setup) are invisible here, so confirm first."
        )
        return _GAP_SECURITY.at(None, key=area, message=message)
    if area in {"tests", "security_tooling"} and not has_code:
        message = (
            f"{label}: {hint}; there is no source code yet, so add them together with the "
            "first code (they are never deferred)."
        )
    elif early:
        message = (
            f"{label}: {hint}. An early-stage product (MVP) may defer this consciously; "
            "record that in an ADR and revisit once the product is validated."
        )
    else:
        message = (
            f"{label}: {hint}; past the MVP stage this area needs the same attention as the code."
        )
    return GAP.at(None, key=area, message=message)


def analyze(snap: RepoSnapshot, cfg: Config, ctx: Context) -> AnalyzerResult:
    """Collect evidence per key area and report gaps (Pipeline: detect → judge → report).

    Args:
        snap: Repository snapshot.
        cfg: Configuration.
        ctx: Context (neighbouring results, deadline).

    Returns:
        Findings, the ``areas`` metric and non-fatal errors.
    """
    inputs = _Inputs(
        paths=tuple(f.path for f in snap.files),
        languages=MappingProxyType({f.path: f.language for f in snap.files}),
        read=snap.read,
        cfg=cfg,
        results=ctx.results,
    )
    areas: dict[str, Area] = {}
    errors: list[str] = []
    for area, detect in _DETECTORS.items():
        if ctx.expired():
            errors.append(f"deadline reached before checking {area}; results are partial")
            break
        evidence = _capped(detect(inputs))
        areas[area] = {"present": bool(evidence), "evidence": evidence}
    metrics: HolismMetrics = {"areas": dict(areas)}
    if errors:
        metrics["partial"] = True
        return AnalyzerResult(NAME, (), metrics, tuple(errors))
    code_files = sum(1 for f in snap.files if f.language in _CODE_LANGUAGES)
    early = _early_stage(inputs, code_files)
    findings: list[Finding] = []
    count, source = _deployables(inputs)
    if not areas["adr"]["present"] and count >= 1:
        message = (
            "No architecture decision log found although the repository has "
            f"{count} deployable unit(s) ({source})."
        )
        findings.append(NO_ADR.at(None, key="adr", message=message))
    reported = {f.key for f in findings}
    for area in AREAS:
        if not areas[area]["present"] and area not in reported:
            findings.append(_gap(area, has_code=code_files > 0, early=early))
    return AnalyzerResult(NAME, sort_findings(findings), metrics)


ANALYZER = AnalyzerSpec(name=NAME, steps=(1,), rules=RULES, run=analyze)
"""The ``holism`` analyzer (Book Step 1: holism; Step 7: decision log from day one)."""
