"""Unit tests for deploy-strategy detection and stale feature-flag detection."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from pragmatic_arch.analyzers.release import (
    STALE_FLAG,
    detect_deploy_strategy,
    flag_references,
    stale_flag_findings,
)
from pragmatic_arch.core.facts import StaticFacts
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import Commit, FileChange, GitError
from pragmatic_arch.core.registry import Context

Snap = Callable[[Mapping[str, str]], RepoSnapshot]

DEPLOYMENT = "apiVersion: apps/v1\nkind: Deployment\nspec:\n  replicas: 3\n"


@pytest.mark.parametrize(
    ("files", "strategy"),
    [
        ({"k8s/app.yaml": DEPLOYMENT}, "rolling"),
        ({"k8s/app.yaml": DEPLOYMENT + "  strategy:\n    type: Recreate\n"}, "rolling"),
        ({"k8s/db.yaml": "kind: StatefulSet\nspec:\n  strategy:\n    type: Recreate\n"}, "basic"),
        ({"chart/values.yaml": "strategy: {type: RollingUpdate}\n"}, "rolling"),
        (
            {
                "k8s/r.yaml": (
                    "apiVersion: argoproj.io/v1alpha1\nkind: Rollout\n"
                    "spec:\n  strategy:\n    canary:\n      steps: []\n"
                )
            },
            "canary",
        ),
        (
            {
                "k8s/r.yaml": (
                    "kind: Rollout\nspec:\n  strategy:\n    blueGreen:\n      activeService: a\n"
                )
            },
            "blue-green",
        ),
        ({"k8s/c.yaml": "apiVersion: flagger.app/v1beta1\nkind: Canary\n"}, "canary"),
        ({"k8s/c.yaml": "kind: Canary\n"}, None),
        ({"k8s/ts.yaml": "kind: TrafficSplit\n"}, "canary"),
        (
            {
                "k8s/i.yaml": (
                    "metadata:\n  annotations:\n    nginx.ingress.kubernetes.io/canary: 'true'\n"
                )
            },
            "canary",
        ),
        (
            {
                "k8s/vs.yaml": (
                    "kind: VirtualService\nspec:\n  http:\n"
                    "  - route:\n    - weight: 90\n    - weight: 10\n"
                )
            },
            "canary",
        ),
        ({"k8s/vs.yaml": "kind: VirtualService\n    - weight: 100\n"}, None),
        ({"appspec.yml": "x: CodeDeployDefault.ECSCanary10Percent5Minutes\n"}, "canary"),
        ({"deploy.json": '{"DeploymentConfigName": "CodeDeployDefault.AllAtOnce"}'}, "basic"),
        ({"deploy.json": '{"c": "CodeDeployDefault.OneAtATime"}'}, "rolling"),
        ({"main.tf": 'deployment_style {\n  deployment_type = "BLUE_GREEN"\n}\n'}, "blue-green"),
        (
            {".ebextensions/d.config": "option_settings:\n  DeploymentPolicy: Immutable\n"},
            "blue-green",
        ),
        ({".ebextensions/d.config": "  DeploymentPolicy: RollingWithAdditionalBatch\n"}, "rolling"),
        ({".ebextensions/d.config": "  DeploymentPolicy: AllAtOnce\n"}, "basic"),
        ({".ebextensions/d.config": "  DeploymentPolicy: TrafficSplitting\n"}, "canary"),
        (
            {"infra/app.bicep": "resource s 'Microsoft.Web/sites/slots@2022-03-01' = {}\n"},
            "blue-green",
        ),
        ({"deploy.sh": "gcloud run deploy api --no-traffic\n"}, "blue-green"),
        ({"deploy.sh": "gcloud run services update-traffic api --to-revisions=r2=10\n"}, "canary"),
        (
            {
                "azure-pipelines.yml": (
                    "jobs:\n- deployment: Web\n  strategy:\n    rolling:\n      maxParallel: 2\n"
                )
            },
            "rolling",
        ),
        ({"azure-pipelines.yml": "jobs:\n- deployment: Web\n  strategy:\n    runOnce:\n"}, "basic"),
        (
            {
                "azure-pipelines.yml": (
                    "jobs:\n- deployment: Web\n  strategy:\n    canary:\n      increments: [10]\n"
                )
            },
            "canary",
        ),
        ({"tests/fixtures/k8s.yaml": DEPLOYMENT}, None),
        ({"src/app.py": "strategy = 'canary'\n"}, None),
        ({"README.yaml": "nothing: here\n"}, None),
    ],
)
def test_detect_deploy_strategy(
    make_snapshot: Snap, files: Mapping[str, str], strategy: str | None
) -> None:
    assert detect_deploy_strategy(make_snapshot(files)).strategy == strategy


def test_strategy_evidence_and_extra_signals(make_snapshot: Snap) -> None:
    snap = make_snapshot({"k8s/app.yaml": "\n" + DEPLOYMENT})
    found = detect_deploy_strategy(snap, ["w.yml:7 basic"])
    assert found.evidence == ("k8s/app.yaml:3 rolling", "w.yml:7 basic")
    assert found.strategy == "rolling"
    assert detect_deploy_strategy(make_snapshot({}), ["w.yml:7 basic"]).strategy == "basic"


FLAG_CODE = {
    "src/checkout.py": "if features.is_enabled('new-checkout'):\n    pass\n",
    "src/web/Cart.tsx": "const on = ldClient.boolVariation('new-checkout', user, false);\n",
    "src/Svc.cs": 'if (await _featureManager.IsEnabledAsync("Beta")) {}\n[FeatureGate("Beta")]\n',
    "app/views.py": "if flag_is_active(request, 'promo'):\n    pass\n",
    "app/models/user.rb": "Flipper.enabled?(:dark_mode)\nFlipper[:dark_mode].enabled?\n",
    "src/log.py": "logger.isEnabled('debug')\nisEnabled('generic')\nlogger.isEnabled(LEVEL)\n",
    "tests/test_flags.py": "features.is_enabled('test-only')\n",
    "docs/readme.md": "features.is_enabled('docs')\n",
    "src/plain.py": "print('nothing to see')\n",
}


def test_flag_references_without_sdk(make_snapshot: Snap) -> None:
    refs = flag_references(make_snapshot(FLAG_CODE))
    assert refs == {
        "Beta": [("src/Svc.cs", 1), ("src/Svc.cs", 2)],
        "dark_mode": [("app/models/user.rb", 1), ("app/models/user.rb", 2)],
        "new-checkout": [("src/checkout.py", 1), ("src/web/Cart.tsx", 1)],
        "promo": [("app/views.py", 1)],
    }


def test_flag_sdk_in_a_manifest_trusts_generic_calls(make_snapshot: Snap) -> None:
    files = {**FLAG_CODE, "package.json": '{"dependencies": {"unleash-client": "^5"}}'}
    refs = flag_references(make_snapshot(files))
    assert "generic" in refs
    assert "debug" in refs


def commit(sha: str, when: datetime, *paths: str) -> Commit:
    files = tuple(FileChange(p, 1, 0) for p in paths)
    return Commit(sha, "Ada", "ada@example.invalid", int(when.timestamp()), "c", (), files)


NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
FLAGS = {
    "src/a.py": "x = flags.is_enabled('old-flag')\n",
    "src/b.py": "y = flags.is_enabled('new-flag')\n",
}


class Pickaxe:
    def __init__(self, answers: Mapping[str, str | Exception]) -> None:
        self.answers = answers
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> str:
        self.calls.append(list(args))
        key = next(a[2:] for a in args if a.startswith("-S"))
        answer = self.answers[key]
        if isinstance(answer, Exception):
            raise answer
        return answer


def run_flags(
    make_snapshot: Snap,
    history: tuple[Commit, ...],
    git: Pickaxe | None = None,
    files: Mapping[str, str] = FLAGS,
) -> list[tuple[str, str]]:
    snap = make_snapshot(files)
    ctx = Context(now=NOW, git=git, facts=StaticFacts(history=history))
    found, partial = stale_flag_findings(flag_references(snap), snap, ctx, 90)
    assert not partial
    return [(f.key, f.message) for f in found]


def test_unchanged_files_prove_flag_age_without_git(make_snapshot: Snap) -> None:
    history = (
        commit("2", NOW - timedelta(days=10), "src/b.py"),
        commit("1", NOW - timedelta(days=200), "src/a.py", "src/b.py"),
    )
    found = run_flags(make_snapshot, history)
    assert [k for k, _ in found] == ["old-flag", "new-flag"] or [k for k, _ in found] == [
        "new-flag",
        "old-flag",
    ]
    message = dict(found)["old-flag"]
    assert "about 200 days" in message
    assert "first seen 2025-06-29" in message
    assert "90-day" in message


def test_pickaxe_dates_flags_in_recently_touched_files(make_snapshot: Snap) -> None:
    history = (
        commit("2", NOW - timedelta(days=5), "src/a.py", "src/b.py"),
        commit("1", NOW - timedelta(days=300), "src/a.py", "src/b.py"),
    )
    old = str(int((NOW - timedelta(days=120)).timestamp()))
    new = str(int((NOW - timedelta(days=5)).timestamp()))
    git = Pickaxe({"old-flag": f"{new}\n{old}\n", "new-flag": f"{new}\n"})
    found = run_flags(make_snapshot, history, git)
    assert [k for k, _ in found] == ["old-flag"]
    assert git.calls[0][:2] == ["log", "-Snew-flag"] or git.calls[0][:2] == ["log", "-Sold-flag"]
    assert "--no-textconv" in git.calls[0]


def test_pickaxe_failures_and_unknown_keys(make_snapshot: Snap) -> None:
    history = (
        commit("2", NOW - timedelta(days=5), "src/a.py", "src/b.py"),
        commit("1", NOW - timedelta(days=300), "src/a.py"),
    )
    git = Pickaxe({"old-flag": GitError("boom"), "new-flag": ""})
    assert [k for k, _ in run_flags(make_snapshot, history, git)] == ["old-flag"]
    untouched = Pickaxe({"old-flag": GitError("boom"), "new-flag": GitError("boom")})
    assert run_flags(make_snapshot, (), untouched) == []


def test_first_touch_estimate_without_git_and_young_flags(make_snapshot: Snap) -> None:
    history = (
        commit("2", NOW - timedelta(days=5), "src/a.py"),
        commit("1", NOW - timedelta(days=100), "src/a.py"),
        commit("0", NOW - timedelta(days=30), "src/b.py"),
    )
    assert [k for k, _ in run_flags(make_snapshot, history)] == ["old-flag"]
    assert run_flags(make_snapshot, ()) == []


def test_pickaxe_is_capped(make_snapshot: Snap) -> None:
    files = {f"src/f{i}.py": f"flags.is_enabled('flag-{i:02d}')\n" for i in range(30)}
    git = Pickaxe({f"flag-{i:02d}": "" for i in range(30)})
    history = (commit("1", NOW - timedelta(days=1), *files),)
    run_flags(make_snapshot, history, git, files)
    assert len(git.calls) == 25


def test_stale_flag_finding_shape_and_deadline(make_snapshot: Snap) -> None:
    snap = make_snapshot(FLAGS)
    history = (commit("1", NOW - timedelta(days=400), "src/a.py"),)
    ctx = Context(now=NOW, facts=StaticFacts(history=history))
    [found], partial = stale_flag_findings(flag_references(snap), snap, ctx, 90)
    assert not partial
    assert found.rule_id == STALE_FLAG.id
    assert found.added
    assert found.confidence == "medium"
    assert found.location is not None
    assert (found.location.path, found.location.line) == ("src/a.py", 1)
    assert found.evidence == "x = flags.is_enabled('old-flag')"
    expired = replace(ctx, deadline=0.0, clock=lambda: 1.0)
    assert stale_flag_findings(flag_references(snap), snap, expired, 90) == ([], True)
