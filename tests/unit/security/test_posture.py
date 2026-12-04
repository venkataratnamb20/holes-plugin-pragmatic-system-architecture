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
