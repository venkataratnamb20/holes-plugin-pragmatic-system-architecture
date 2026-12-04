"""Line-anchored database patterns: compose build blocks, k8s manifests, Dockerfile stages.

The patterns were rewritten from ``^\\s*`` (quadratic on blank-line runs) to ``^[ \\t]*``.
"""

from __future__ import annotations

from pragmatic_arch.analyzers.database import compose_services, infer_deployables, k8s_workloads
from pragmatic_arch.core.fs import snapshot_from_texts


def test_compose_build_mapping_without_context_builds_from_the_compose_directory() -> None:
    # ``build:\s*(.*)`` used to read the next line, mistaking "dockerfile: X" for a directory.
    text = (
        "services:\n  api:\n    build:\n      dockerfile: Dockerfile\n    ports: ['80']\n"
        "  web:\n    build: ./web\n"
    )
    roots = {s.name: s.build_root for s in compose_services(text, "deploy")}
    assert roots == {"api": "deploy", "web": "deploy/web"}


def test_k8s_workload_is_read_from_a_crlf_manifest() -> None:
    text = (
        "apiVersion: apps/v1\r\nkind: Deployment\r\nmetadata:\r\n  labels: {a: b}\r\n"
        "  name: orders\r\n---\r\nkind: Service\r\nmetadata:\r\n  name: x\r\n"
    )
    ((name, kind),) = [(w.name, w.kind) for w in k8s_workloads(text)]
    assert (name, kind) == ("orders", "Deployment")


def test_final_dockerfile_stage_decides_whether_a_unit_is_an_application() -> None:
    snap = snapshot_from_texts(
        {
            "services/db/Dockerfile": "\n\n  FROM --platform=linux/amd64 postgres:16\r\n",
            "services/db/init.sql": "select 1;\n",
            "services/api/Dockerfile": "FROM postgres:16 AS seed\n\n\nFROM python:3.12\n",
            "services/api/app.py": "x = 1\n",
        }
    )
    assert [d.name for d in infer_deployables(snap)] == ["api"]
