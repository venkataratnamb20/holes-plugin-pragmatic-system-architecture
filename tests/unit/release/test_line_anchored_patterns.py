"""Line-anchored release patterns: same-line matching, CRLF files, identifier boundaries.

The patterns were rewritten from ``^\\s*`` (quadratic on blank-line runs) to ``^[ \\t]*``;
these tests pin the behaviour that must survive that rewrite.
"""

from __future__ import annotations

from pragmatic_arch.analyzers.release import (
    CiFile,
    detect_deploy_strategy,
    flag_references,
    pipeline_automation,
    red_build_findings,
)
from pragmatic_arch.core.fs import snapshot_from_texts

AZURE_CANARY = (
    "stages:\r\n- stage: Deploy\r\n  jobs:\r\n  - deployment: web\r\n    environment: prod\r\n"
    "    strategy:\r\n      canary:\r\n        increments: [10]\r\n"
)


def test_azure_strategy_key_is_found_in_a_crlf_pipeline() -> None:
    found = detect_deploy_strategy(snapshot_from_texts({"azure-pipelines.yml": AZURE_CANARY}))
    assert found.strategy == "canary"
    assert found.evidence == ("azure-pipelines.yml:7 canary",)


def test_virtual_service_weight_is_found_with_crlf_and_indentation() -> None:
    text = (
        "apiVersion: networking.istio.io/v1\r\nkind: VirtualService\r\nspec:\r\n  http:\r\n"
        "  - route:\r\n    - destination: {host: a}\r\n      weight: 10\r\n"
    )
    assert detect_deploy_strategy(snapshot_from_texts({"k8s/vs.yaml": text})).strategy == "canary"


def test_argo_application_kind_is_found_in_a_crlf_manifest() -> None:
    text = "apiVersion: argoproj.io/v1alpha1\r\nkind: Application\r\nspec:\r\n  project: x\r\n"
    (automation,) = pipeline_automation(CiFile("argo-cd", "argocd/app.yaml"), text)
    assert automation.level == "continuous-delivery"
    assert automation.evidence == ("argocd/app.yaml:2 Argo CD manual sync: kind: Application",)


def test_argo_auto_sync_is_found_after_many_blank_lines() -> None:
    text = "apiVersion: argoproj.io/v1alpha1\nkind: Application\n" + "\n" * 5000
    text += "spec:\n  syncPolicy:\n    automated:\n      prune: true\n"
    (automation,) = pipeline_automation(CiFile("argo-cd", "argocd/app.yaml"), text)
    assert automation.level == "continuous-deployment"


def test_red_build_key_and_value_must_share_a_line() -> None:
    same_line = "jobs:\n  test:\n    continue-on-error: true\n    steps:\n      - run: pytest\n"
    split = "jobs:\n  test:\n    continue-on-error:\n\n      true\n    steps:\n      - run: x\n"
    assert [f.location.line for f in red_build_findings(".github/workflows/ci.yml", same_line)] == [
        3
    ]
    assert red_build_findings(".github/workflows/ci.yml", split) == []


def test_flag_call_starts_at_an_identifier_boundary() -> None:
    snap = snapshot_from_texts(
        {
            "src/a.ts": (
                "if (isFeatureEnabled('new-checkout')) {}\n"
                "const y = myisFeatureEnabled('not-a-flag');\n"
                "const z = this.flags.client.isFeatureEnabled('chained-flag');\n"
            )
        }
    )
    assert flag_references(snap) == {
        "chained-flag": [("src/a.ts", 3)],
        "new-checkout": [("src/a.ts", 1)],
    }
