"""Unit tests for the ``holism`` analyzer (Book Step 1: holism across key areas)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from types import MappingProxyType

import pytest

from pragmatic_arch.analyzers import holism
from pragmatic_arch.analyzers.holism import ANALYZER, AREAS
from pragmatic_arch.core.config import Config, parse_config
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context

CODE = {"src/app.py": "print('hi')\n"}


def _run(
    files: Mapping[str, str],
    context: Context,
    cfg: Config | None = None,
    results: Mapping[str, AnalyzerResult] | None = None,
) -> AnalyzerResult:
    ctx = context
    if results is not None:
        ctx = dataclasses.replace(context, results=MappingProxyType(dict(results)))
    return ANALYZER(snapshot_from_texts(files), cfg or parse_config({}), ctx)


def _gaps(result: AnalyzerResult) -> dict[str, Finding]:
    return {f.key: f for f in result.findings if f.rule_id == "HOL-GAP"}


def _area(result: AnalyzerResult, name: str) -> Mapping[str, object]:
    areas = result.metrics["areas"]
    assert isinstance(areas, dict)
    found = areas[name]
    assert isinstance(found, dict)
    return found


def _present(result: AnalyzerResult, name: str) -> bool:
    return bool(_area(result, name)["present"])


def _evidence(result: AnalyzerResult, name: str) -> list[str]:
    evidence = _area(result, name)["evidence"]
    assert isinstance(evidence, list)
    return evidence


def _result(name: str, metrics: Mapping[str, object]) -> AnalyzerResult:
    return AnalyzerResult(name, (), metrics)


# --------------------------------------------------------------------------- spec


def test_spec() -> None:
    assert ANALYZER.name == "holism"
    assert ANALYZER.steps == (1,)
    rules = {r.id: r for r in ANALYZER.rules}
    assert set(rules) == {"HOL-GAP", "HOL-NO-ADR"}
    assert rules["HOL-GAP"].category == "holism-gap"
    assert rules["HOL-GAP"].severity is Severity.INFO
    assert rules["HOL-NO-ADR"].category == "no-adr"
    assert AREAS == (
        "ci",
        "tests",
        "iac",
        "monitoring",
        "security_tooling",
        "adr",
        "docs",
        "release",
    )


# --------------------------------------------------------------------------- gaps


def test_bare_code_repo_reports_every_area(context: Context) -> None:
    result = _run(CODE, context)
    gaps = _gaps(result)
    assert set(gaps) == set(AREAS)
    assert gaps["tests"].severity is Severity.LOW
    assert gaps["tests"].confidence == "high"
    assert "never deferred" in gaps["tests"].message
    assert gaps["security_tooling"].severity is Severity.LOW
    assert gaps["security_tooling"].confidence == "low"
    for area in ("ci", "iac", "monitoring", "adr", "docs", "release"):
        assert gaps[area].severity is Severity.INFO
        assert "early-stage" in gaps[area].message
        assert gaps[area].location is None
    assert all(not _present(result, a) for a in AREAS)
    assert result.errors == ()
    assert "partial" not in result.metrics


def test_without_code_tests_and_security_gaps_are_info(context: Context) -> None:
    gaps = _gaps(_run({"BRIEF.md": "# idea\n"}, context))
    assert gaps["tests"].severity is Severity.INFO
    assert gaps["security_tooling"].severity is Severity.INFO
    assert "no source code yet" in gaps["tests"].message
    assert "docs" in gaps


@pytest.mark.parametrize(
    "results",
    [
        {"deployment": _result("deployment", {"deployable_count": 3})},
        {"history": _result("history", {"active_authors_90d": 9})},
    ],
)
def test_established_projects_get_the_established_message(
    context: Context, results: Mapping[str, AnalyzerResult]
) -> None:
    gaps = _gaps(_run(CODE, context, results=results))
    assert "past the MVP stage" in gaps["monitoring"].message


def test_large_code_base_counts_as_established(context: Context) -> None:
    files = {f"src/m{i:03d}.py": "x = 1\n" for i in range(holism.EARLY_MAX_CODE_FILES)}
    assert "past the MVP stage" in _gaps(_run(files, context))["iac"].message


# --------------------------------------------------------------------------- HOL-NO-ADR


def test_no_adr_with_a_dockerfile(context: Context) -> None:
    result = _run({**CODE, "Dockerfile": "FROM python\n"}, context)
    [finding] = [f for f in result.findings if f.rule_id == "HOL-NO-ADR"]
    assert finding.severity is Severity.LOW
    assert finding.location is None
    assert "Dockerfile" in finding.message
    assert "adr" not in _gaps(result)


@pytest.mark.parametrize(
    "deployable",
    [
        "docker-compose.yml",
        "deploy/compose.prod.yaml",
        "services/api/Dockerfile.dev",
        "web/app.dockerfile",
        "Procfile",
        "serverless.yml",
        "fly.toml",
        "charts/api/Chart.yaml",
    ],
)
def test_cheap_deployable_check(context: Context, deployable: str) -> None:
    result = _run({**CODE, deployable: "x\n"}, context)
    assert [f.rule_id for f in result.findings if f.rule_id == "HOL-NO-ADR"] == ["HOL-NO-ADR"]


def test_deployment_result_wins_over_cheap_check(context: Context) -> None:
    files = {**CODE, "Dockerfile": "FROM python\n"}
    none = {"deployment": _result("deployment", {"deployable_count": 0})}
    assert not [f for f in _run(files, context, results=none).findings if f.rule_id == "HOL-NO-ADR"]
    two = {"deployment": _result("deployment", {"deployable_count": 2})}
    [finding] = [f for f in _run(CODE, context, results=two).findings if f.rule_id == "HOL-NO-ADR"]
    assert "2 deployable" in finding.message


@pytest.mark.parametrize(
    "bad",
    [
        {"deployment": _result("deployment", {"deployable_count": True})},
        {"deployment": _result("deployment", {"deployable_count": "2"})},
        {"history": _result("history", {"active_authors_90d": None})},
    ],
)
def test_malformed_neighbour_metrics_are_ignored(
    context: Context, bad: Mapping[str, AnalyzerResult]
) -> None:
    result = _run(CODE, context, results=bad)
    assert not [f for f in result.findings if f.rule_id == "HOL-NO-ADR"]
    assert "early-stage" in _gaps(result)["ci"].message


@pytest.mark.parametrize(
    "record",
    [
        "architecture-decision-log/0001-record-architecture-decisions.md",
        "docs/adr/0001-use-postgres.md",
        "docs/decisions/0002-x.md",
        "doc/adr/0001-x.md",
        "adr/0001-x.md",
        "Chapter-1/Docs/ArchitectureDecisionLog/0001-use-modular-monolith.adoc",
        "docs/architecture/decisions/0001-x.rst",
    ],
)
def test_decision_logs_are_detected(context: Context, record: str) -> None:
    result = _run({**CODE, "Dockerfile": "FROM x\n", record: "# 1. Decision\n"}, context)
    assert _present(result, "adr")
    assert not [f for f in result.findings if f.rule_id in {"HOL-NO-ADR"}]
    assert "adr" not in _gaps(result)


def test_configured_adr_dir_is_used(context: Context) -> None:
    cfg = parse_config({"adr_dir": "records"})
    files = {**CODE, "Dockerfile": "FROM x\n", "records/0001-x.md": "# 1. X\n"}
    result = _run(files, context, cfg)
    assert _evidence(result, "adr") == ["records (1 record)"]
    elsewhere = {**CODE, "Dockerfile": "FROM x\n", "docs/adr/0001-x.md": "# 1. X\n"}
    assert not _present(_run(elsewhere, context, cfg), "adr")


def test_adr_folder_without_records_does_not_count(context: Context) -> None:
    result = _run({**CODE, "docs/adr/diagram.png.txt.bak": "x", "docs/adr/README": "x"}, context)
    assert not _present(result, "adr")


# --------------------------------------------------------------------------- areas


@pytest.mark.parametrize(
    ("path", "label"),
    [
        (".github/workflows/ci.yml", ".github/workflows/ci.yml"),
        (".gitlab-ci.yml", ".gitlab-ci.yml"),
        ("azure-pipelines.yml", "azure-pipelines.yml"),
        ("build/Jenkinsfile", "build/Jenkinsfile"),
        (".circleci/config.yml", ".circleci/config.yml"),
        ("bitbucket-pipelines.yml", "bitbucket-pipelines.yml"),
        (".buildkite/pipeline.yml", ".buildkite/pipeline.yml"),
    ],
)
def test_ci_detection(context: Context, path: str, label: str) -> None:
    result = _run({**CODE, path: "steps: []\n"}, context)
    assert _present(result, "ci")
    assert _evidence(result, "ci") == [label]


def test_ci_from_release_result(context: Context) -> None:
    results = {"release": _result("release", {"ci_systems": ["github-actions", 3]})}
    result = _run(CODE, context, results=results)
    assert _evidence(result, "ci") == ["release analyzer: github-actions"]


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_app.py",
        "src/app_test.py",
        "web/src/App.test.tsx",
        "web/src/app.spec.ts",
        "src/test/java/AppTest.java",
        "tests/Shop.UnitTests/OrderTests.cs",
        "pkg/app_test.go",
        "spec/app_spec.rb",
    ],
)
def test_tests_detection(context: Context, path: str) -> None:
    result = _run({**CODE, path: "x\n"}, context)
    assert _present(result, "tests")
    assert _evidence(result, "tests")[0].startswith("1 test file")
    assert "tests" not in _gaps(result)


def test_package_markers_are_not_tests(context: Context) -> None:
    files = {**CODE, "tests/__init__.py": "", "tests/conftest.py": "import pytest\n"}
    assert not _present(_run(files, context), "tests")


def test_tests_from_tests_shape_counts(context: Context) -> None:
    shape = {"tests_shape": _result("tests_shape", {"counts": {"unit": 5, "e2e": 1, "x": "y"}})}
    result = _run(CODE, context, results=shape)
    assert _evidence(result, "tests") == ["tests_shape: 6 test case(s)"]
    empty = {"tests_shape": _result("tests_shape", {"counts": {"unit": 0}})}
    assert not _present(_run(CODE, context, results=empty), "tests")


@pytest.mark.parametrize(
    "path",
    [
        "infra/main.tf",
        "infra/main.bicep",
        "Pulumi.yaml",
        "cdk.json",
        "k8s/api.yaml",
        "deploy/kustomization.yaml",
        "docker-compose.yml",
        "compose.deploy.yml",
        "src/Shop.AppHost/Program.cs",
        "terraform/vars.tf.json",
    ],
)
def test_iac_detection(context: Context, path: str) -> None:
    assert _present(_run({**CODE, path: "x\n"}, context), "iac")


def test_infrastructure_code_folders_are_not_iac(context: Context) -> None:
    files = {**CODE, "src/Orders/Infrastructure/Repo.cs": "class R {}", "infra/readme.md": "x"}
    assert not _present(_run(files, context), "iac")


@pytest.mark.parametrize(
    ("path", "text", "label"),
    [
        ("requirements.txt", "flask\nsentry-sdk==2\n", "requirements.txt: sentry"),
        ("package.json", '{"dependencies": {"prom-client": "1"}}', "package.json: prom-client"),
        (
            "src/Api/Api.csproj",
            '<PackageReference Include="OpenTelemetry.Extensions.Hosting" />',
            "src/Api/Api.csproj: opentelemetry",
        ),
        (
            "app.py",
            "import logging\nlogging.basicConfig(level=logging.INFO)\n",
            "app.py: logging.basicconfig",
        ),
        ("src/Program.cs", "builder.Host.UseSerilog();", "src/Program.cs: useserilog"),
        ("ops/prometheus.yml", "scrape_configs: []", "ops/prometheus.yml"),
        ("config/logging.yaml", "version: 1", "config/logging.yaml"),
        ("grafana/dash.json", "{}", "grafana/dash.json"),
    ],
)
def test_monitoring_detection(context: Context, path: str, text: str, label: str) -> None:
    result = _run({**CODE, path: text}, context)
    assert _present(result, "monitoring")
    assert label in _evidence(result, "monitoring")


def test_monitoring_ignores_unrelated_manifests(context: Context) -> None:
    files = {**CODE, "requirements.txt": "flask\n", "main.py": "print(1)\n"}
    assert not _present(_run(files, context), "monitoring")


@pytest.mark.parametrize(
    ("path", "text", "label"),
    [
        (".github/dependabot.yml", "version: 2", "Dependabot (.github/dependabot.yml)"),
        ("renovate.json", "{}", "Renovate (renovate.json)"),
        (".gitleaks.toml", "", "gitleaks (.gitleaks.toml)"),
        (".github/workflows/codeql.yml", "x", "CodeQL (.github/workflows/codeql.yml)"),
        (".github/workflows/ci.yml", "- run: bandit -r src\n", ".github/workflows/ci.yml: bandit"),
        (".pre-commit-config.yaml", "- id: gitleaks\n", ".pre-commit-config.yaml: gitleaks"),
        ("package.json", '{"renovate": {"extends": []}}', 'package.json: "renovate":'),
        (".gitlab-ci.yml", "script: npm audit --production\n", ".gitlab-ci.yml: npm audit"),
    ],
)
def test_security_tooling_detection(context: Context, path: str, text: str, label: str) -> None:
    result = _run({**CODE, path: text}, context)
    assert _present(result, "security_tooling")
    assert label in _evidence(result, "security_tooling")
    assert "security_tooling" not in _gaps(result)


def test_security_needles_need_word_context(context: Context) -> None:
    ci = "- run: python -m pytest  # safety first\n"
    assert not _present(_run({**CODE, ".github/workflows/ci.yml": ci}, context), "security_tooling")


@pytest.mark.parametrize(
    "path", ["README.md", "README", "docs/guide.md", "Docs/intro.adoc", "doc/x.rst", "mkdocs.yml"]
)
def test_docs_detection(context: Context, path: str) -> None:
    assert _present(_run({**CODE, path: "x\n"}, context), "docs")


def test_nested_readme_is_not_project_docs(context: Context) -> None:
    assert not _present(_run({**CODE, "src/README.md": "x"}, context), "docs")


@pytest.mark.parametrize(
    "path",
    [
        "CHANGELOG.md",
        ".releaserc.json",
        ".goreleaser.yaml",
        "release-please-config.json",
        ".changeset/config.json",
        ".github/workflows/release.yml",
        ".github/workflows/deploy-prod.yaml",
        "fly.toml",
    ],
)
def test_release_detection(context: Context, path: str) -> None:
    assert _present(_run({**CODE, path: "x\n"}, context), "release")


def test_release_from_package_json_and_release_result(context: Context) -> None:
    pkg = {**CODE, "package.json": '{"devDependencies": {"semantic-release": "1"}}'}
    assert "package.json: semantic-release" in _evidence(_run(pkg, context), "release")
    results = {
        "release": _result(
            "release", {"automation": "continuous-delivery", "deploy_strategy": "rolling"}
        )
    }
    evidence = _evidence(_run(CODE, context, results=results), "release")
    assert evidence == [
        "release analyzer: automation continuous-delivery",
        "release analyzer: strategy rolling",
    ]
    manual = {"release": _result("release", {"automation": "manual", "deploy_strategy": None})}
    assert not _present(_run(CODE, context, results=manual), "release")


def test_evidence_is_capped(context: Context) -> None:
    files = {**CODE, **{f".github/workflows/w{i}.yml": "x" for i in range(9)}}
    evidence = _evidence(_run(files, context), "ci")
    assert len(evidence) == holism.MAX_EVIDENCE + 1
    assert evidence[-1] == "(+4 more)"


def test_healthy_repo_has_no_findings(context: Context) -> None:
    files = {
        **CODE,
        "tests/test_app.py": "def test_x(): pass\n",
        ".github/workflows/ci.yml": "- uses: github/codeql-action/init@v3\n",
        ".github/workflows/release.yml": "x",
        ".github/dependabot.yml": "version: 2\n",
        "docker-compose.yml": "services: {}\n",
        "requirements.txt": "opentelemetry-sdk\n",
        "docs/adr/0001-record.md": "# 1. Record\n",
        "README.md": "# app\n",
    }
    result = _run(files, context)
    assert result.findings == ()
    assert all(_present(result, a) for a in AREAS)


def test_deadline_stops_detection(context: Context) -> None:
    expired = dataclasses.replace(context, deadline=0.0, clock=lambda: 1.0)
    result = ANALYZER(snapshot_from_texts(CODE), parse_config({}), expired)
    assert result.metrics["partial"] is True
    assert result.findings == ()
    assert result.errors
    assert "deadline" in result.errors[0]
