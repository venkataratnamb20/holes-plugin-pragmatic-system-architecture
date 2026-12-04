"""Unit tests for connection strings, compose/k8s parsing and deployable inference."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.database import (
    Deployable,
    compose_services,
    connection_identities,
    infer_deployables,
    k8s_workloads,
    normalise_connection,
)
from pragmatic_arch.core.fs import snapshot_from_texts


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgres://app:s3cret@DB:5432/shop?ssl=true", "db:5432/shop"),
        ("DATABASE_URL=postgresql://u@localhost/fernleaf", "localhost/fernleaf"),
        ("mongodb+srv://u:p@cluster0.example.net/catalog", "cluster0.example.net/catalog"),
        ("jdbc:postgresql://pg:5432/orders", "pg:5432/orders"),
        (
            "jdbc:sqlserver://sql:1433;databaseName=Sales;user=sa",
            "sql:1433/sales",
        ),
        ("mysql://root@${DB_HOST}/app", "*/app"),
        ("Host=postgres:5432;Database=fitnet;Username=u;Password=p", "postgres:5432/fitnet"),
        ("Server=tcp:db,1433;Initial Catalog=Meetings;", "tcp:db:1433/meetings"),
        ("Host=pg;Port=5433;Database=orders", "pg:5433/orders"),
        ("postgres://u@host:5432/", None),
        ("postgres://u@host:5432/${DB_NAME}", None),
        ("Database=only", None),
        ("https://example.com/path", None),
        ("oracle://scott@ora:1521/XE", "ora:1521/xe"),
        ("cockroachdb://root@crdb:26257/bank", "crdb:26257/bank"),
    ],
)
def test_normalise_connection(raw: str, expected: str | None) -> None:
    assert normalise_connection(raw) == expected


def test_connection_identities_never_echo_credentials() -> None:
    text = "a: 1\nurl: postgres://user:hunter2@db:5432/shop\nother: mysql://x@y/z\n"
    found = connection_identities(text)
    assert found == ((2, "db:5432/shop"), (3, "y/z"))
    assert all("hunter2" not in ident for _, ident in found)
    assert connection_identities("nothing to see") == ()


COMPOSE = """\
version: "3.9"
x-common: &common
  restart: always
services:
  postgres:
    image: postgres:16
  orders:
    build: { context: ., dockerfile: services/orders/Dockerfile }
    environment: &service-env
      DATABASE_URL: postgres://u:${PW:-pw}@postgres:5432/shop
    <<: *common
  inventory:
    build:
      context: ./services/inventory
    environment: *service-env
  # a comment at service level
  web:
    build: ./web
  api:
    build:
      context: ../api
      dockerfile: Dockerfile
volumes:
  data: {}
"""


def test_compose_services_resolves_anchors_and_build_roots() -> None:
    services = {s.name: s for s in compose_services(COMPOSE, "deploy")}
    assert sorted(services) == ["api", "inventory", "orders", "postgres", "web"]
    assert services["postgres"].build_root is None
    assert services["orders"].build_root == "deploy/services/orders"
    assert services["inventory"].build_root == "deploy/services/inventory"
    assert services["web"].build_root == "deploy/web"
    assert services["api"].build_root == "api"
    assert 10 in services["orders"].lines
    assert 10 in services["inventory"].lines  # via the *service-env alias
    assert 10 not in services["postgres"].lines
    assert 3 in services["orders"].lines  # merged x-common anchor


def test_compose_services_without_services_key() -> None:
    assert compose_services("version: 3\n") == ()


def test_compose_build_dot_and_parent_dirs() -> None:
    text = "services:\n  app:\n    build: .\n  up:\n    build: { context: ../.. }\n"
    services = {s.name: s.build_root for s in compose_services(text, "a")}
    assert services == {"app": "a", "up": ""}


WEB = '<Project Sdk="Microsoft.NET.Sdk.Web"/>'

K8S = """\
apiVersion: apps/v1
kind: Deployment
metadata:
  labels: { app: payments }
  name: payments
spec:
  template:
    spec:
      containers:
        - name: payments
---
apiVersion: v1
kind: Service
metadata:
  name: payments
---
kind: StatefulSet
metadata:
  name: "db"
"""


def test_k8s_workloads_spans() -> None:
    workloads = k8s_workloads(K8S)
    assert [(w.name, w.kind, w.first, w.last) for w in workloads] == [
        ("payments", "Deployment", 1, 10),
        ("db", "StatefulSet", 16, 19),
    ]
    assert k8s_workloads("kind: Deployment\n") == ()


def test_infer_deployables_merges_sources() -> None:
    snap = snapshot_from_texts(
        {
            "services/orders/Dockerfile": "FROM node\n",
            "services/inventory/Dockerfile": "FROM node\n",
            "tests/fixtures/Dockerfile": "FROM x\n",
            "tools/Dockerfile.dev": "FROM x\n",
            "docker-compose.yml": (
                "services:\n  orders:\n    build: { context: ., dockerfile: "
                "services/orders/Dockerfile }\n  shop-web:\n    build: ./web\n"
            ),
            "k8s/orders.yaml": "kind: Deployment\nmetadata:\n  name: orders\n",
            "k8s/billing.yaml": "kind: Deployment\nmetadata:\n  name: billing\n",
            "k8s/config.yaml": "kind: ConfigMap\n",
            "src/Api/Api.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"></Project>',
            "src/Lib/Lib.csproj": '<Project Sdk="Microsoft.NET.Sdk"></Project>',
            "services/inventory/Inv/Inv.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
            "src/Api.Tests/Api.Tests.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>',
        }
    )
    assert infer_deployables(snap) == (
        Deployable("Api", "src/Api"),
        Deployable("billing", None),
        Deployable("inventory", "services/inventory"),
        Deployable("orders", "services/orders"),
        Deployable("shop-web", "web"),
        Deployable("tools", "tools"),
    )
    root = snapshot_from_texts({"Dockerfile": "FROM x\n", "src/A/A.csproj": WEB})
    assert infer_deployables(root) == (Deployable("app", ""),)
