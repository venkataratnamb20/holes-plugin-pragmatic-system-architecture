"""Unit tests for repository posture checks that need git or several files (posture.py)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from pragmatic_arch.analyzers.security.posture import posture_findings
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.gitio import GitError

ENV = "API_KEY=" + "Q2E0" + "A8F3B7C1\n"


def findings(
    tree: Mapping[str, str], git: Callable[..., str] | None = None
) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for f in posture_findings(snapshot_from_texts(dict(tree)), git):
        found.setdefault(f.rule_id, []).append(f)
    return found


def test_tracked_env_files_are_high_and_untracked_ones_medium(fake_git: Any) -> None:
    tree = {".env": ENV, "deploy/.env.prod": ENV, ".gitignore": ".env\n"}
    git = fake_git({"ls-files": ".env\0"})
    result = {f.location.path: f.confidence for f in findings(tree, git)["SEC-SECRET-014"]}
    assert result == {".env": "high", "deploy/.env.prod": "medium"}
    assert git.calls == [("ls-files", "-z", "--", ".env", "deploy/.env.prod")]


def test_git_failures_fall_back_to_the_gitignore(fake_git: Any) -> None:
    git = fake_git({"ls-files": GitError("boom")})
    assert "SEC-SECRET-014" not in findings({".env": ENV, ".gitignore": "*.env\n"}, git)
    unignored = findings({".env": ENV}, git)["SEC-SECRET-014"]
    assert [f.confidence for f in unignored] == ["medium"]


def test_nested_manifests_report_the_top_most_unlocked_one() -> None:
    tree = {
        "package.json": '{"devDependencies": {"ts": "5"}}',
        "services/a/package.json": '{"dependencies": {"x": "1"}}',
        "web/package.json": '{"dependencies": {"y": "1"}}',
        "web/yarn.lock": "",
    }
    assert [f.location.path for f in findings(tree)["SEC-SUPPLY-012"]] == ["package.json"]


def test_dotnet_projects_count_as_a_dependency_ecosystem() -> None:
    result = findings({"src/App/App.csproj": "<Project />\n"})
    assert result["SEC-SUPPLY-010"][0].evidence == "ecosystems: nuget"


def test_dockerfile_anchor_prefers_the_last_entry_point() -> None:
    text = 'FROM python:3.12\nRUN pip install x\nENTRYPOINT ["a"]\nCMD ["b"]\n'
    root = findings({"Dockerfile": text})["SEC-INFRA-016"][0]
    assert root.location.line == 4


def test_rate_limiting_reports_the_first_web_entry_point_once() -> None:
    tree = {"a/app.py": "import fastapi\n", "b/server.ts": "const app = express();\n"}
    result = findings(tree)["SEC-DOS-009"]
    assert [f.evidence for f in result] == ["web entry point: a/app.py"]
    assert result[0].location is None


def test_kubernetes_and_cloudformation_count_as_iac() -> None:
    ci = {".github/workflows/ci.yml": "jobs: {}\n"}
    k8s = findings({**ci, "deploy/app.yaml": "apiVersion: v1\nkind: Service\n"})
    cfn = findings({**ci, "stack.yml": "AWSTemplateFormatVersion: '2010-09-09'\n"})
    assert "SEC-INFRA-015" in k8s
    assert "SEC-INFRA-015" in cfn


def _supply_010(tree: dict[str, str]) -> Any:
    found = findings(tree).get("SEC-SUPPLY-010", [])
    return found[0] if found else None


WORKFLOW = {
    ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - uses: actions/checkout@v4\n"
}


def test_update_automation_counts_github_actions_and_is_low_without_runtime_dependencies() -> None:
    from pragmatic_arch.core.model import Severity

    no_runtime = {
        "pyproject.toml": '[project]\nname = "x"\ndependencies = []\n\n[dependency-groups]\n'
        'dev = ["pytest"]\n',
        "requirements-dev.txt": "pytest\n",
        "package.json": '{"devDependencies": {"eslint": "9"}}',
        **WORKFLOW,
    }
    finding = _supply_010(no_runtime)
    assert finding is not None
    assert finding.severity == Severity.LOW
    assert finding.evidence == "ecosystems: github-actions, npm, pip (no runtime dependencies)"
    only_actions = _supply_010(dict(WORKFLOW))
    assert only_actions is not None
    assert only_actions.severity == Severity.LOW


def test_update_automation_stays_medium_with_runtime_dependencies() -> None:
    from pragmatic_arch.core.model import Severity

    cases = [
        {"requirements.txt": "flask==3\n", **WORKFLOW},
        {"pyproject.toml": '[project]\ndependencies = [\n  "flask>=3",\n]\n'},
        {"pyproject.toml": '[tool.poetry.dependencies]\npython = "^3.12"\nflask = "^3"\n'},
        {"pyproject.toml": '[project]\ndependencies = ["flask"]  # web\n'},
        {"package.json": '{"dependencies": {"a": "1"}}'},
        {"package.json": "{not json"},
        {"go.mod": "module x\n\nrequire github.com/a/b v1.0.0\n"},
        {"pom.xml": "<project/>"},
    ]
    for tree in cases:
        finding = _supply_010(tree)
        assert finding is not None, tree
        assert finding.severity == Severity.MEDIUM, tree
    poetry_python_only = {"pyproject.toml": '[tool.poetry.dependencies]\npython = "^3.12"\n'}
    assert _supply_010(poetry_python_only).severity == Severity.LOW
    empty_list = {"pyproject.toml": "[project]\ndependencies = [\n  # none yet\n]\n[x]\n"}
    assert _supply_010(empty_list).severity == Severity.LOW
    tool_only = {"pyproject.toml": "[tool.ruff]\nline-length = 100\n", "go.mod": "module x\n"}
    assert _supply_010(tool_only).severity == Severity.LOW


def test_dependabot_without_github_actions_misses_that_ecosystem() -> None:
    tree = {
        "requirements.txt": "x==1\n",
        ".github/dependabot.yml": "updates:\n  - package-ecosystem: pip\n",
        **WORKFLOW,
    }
    found = findings(tree).get("SEC-SUPPLY-011", [])
    assert [f.evidence for f in found] == ["missing: github-actions"]


def test_posture_regexes_stay_linear_on_blank_lines() -> None:
    import time

    blank = "\n" * 60_000
    tree = {".gitignore": blank + "node_modules\n", ".env": blank + "X\n"}
    started = time.perf_counter()
    posture_findings(snapshot_from_texts(tree), None)
    assert time.perf_counter() - started < 1.0
