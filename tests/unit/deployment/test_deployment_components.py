"""Unit tests for the infrastructure catalogue and the ``infra_additions`` hook helper."""

from __future__ import annotations

import time

import pytest

from pragmatic_arch.analyzers.deployment import (
    COMPONENT_ROLES,
    component_hits,
    image_component,
    infra_additions,
    is_tooling_image,
    manifest_kind,
)


@pytest.mark.parametrize(
    ("image", "component"),
    [
        ("postgres:16-alpine", "postgres"),
        ("docker.io/library/redis:7", "redis"),
        ("bitnami/postgresql@sha256:abc", "postgres"),
        ("confluentinc/cp-kafka:7.5", "kafka"),
        ("mcr.microsoft.com/mssql/server:2022-latest", "sqlserver"),
        ("ankane/pgvector:latest", "postgres"),
        ("rabbitmq:3.13-management-alpine", "rabbitmq"),
        ("docker.elastic.co/elasticsearch/elasticsearch:8.1", "elasticsearch"),
        ("traefik:v3.7", "traefik"),
        ("redis-stack-server", "redis"),
        ("localhost:5000/nginx", "nginx"),
        ("ghcr.io/fernleaf/orders:${IMAGE_TAG}", None),
        ("wiremock/wiremock:3.5.4", None),
        ("", None),
    ],
)
def test_image_component(image: str, component: str | None) -> None:
    assert image_component(image) == component


def test_tooling_images() -> None:
    assert is_tooling_image("wiremock/wiremock:3")
    assert is_tooling_image("selenium/standalone-chrome")
    assert is_tooling_image("axllent/mailpit")
    assert not is_tooling_image("postgres:16")
    assert COMPONENT_ROLES["kafka"] == "broker"
    assert COMPONENT_ROLES["kubernetes"] == "orchestration"


@pytest.mark.parametrize(
    ("path", "text", "kind"),
    [
        ("package.json", "", "npm"),
        ("svc/requirements-dev.txt", "", "pip"),
        ("pyproject.toml", "", "pyproject"),
        ("Pipfile", "", "pyproject"),
        ("src/App/App.csproj", "", "nuget"),
        ("Directory.Packages.props", "", "nuget"),
        ("pom.xml", "", "maven"),
        ("build.gradle.kts", "", "gradle"),
        ("go.mod", "", "gomod"),
        ("infra/main.tf", "", "terraform"),
        ("charts/x/Chart.yaml", "", "helm-chart"),
        ("docker-compose.prod.yml", "", "compose"),
        ("compose.yaml", "", "compose"),
        ("k8s/app.yaml", "apiVersion: v1\nkind: Service\n", "k8s"),
        ("k8s/app.yaml", "name: x\n", None),
        ("src/AppHost/Program.cs", "DistributedApplication.CreateBuilder(args)", "aspire"),
        ("src/Other.cs", "class X {}", None),
        ("README.md", "", None),
    ],
)
def test_manifest_kind(path: str, text: str, kind: str | None) -> None:
    assert manifest_kind(path, text) == kind


def names(path: str, text: str) -> set[str]:
    return {name for name, _ in component_hits(path, text)}


def test_npm_hits_skip_dev_dependencies_and_report_lines() -> None:
    text = (
        '{\n  "name": "x",\n  "dependencies": {\n    "ioredis": "^5",\n    "kafkajs": "2.0"\n'
        '  },\n  "devDependencies": {"pg": "^8"}\n}\n'
    )
    assert dict(component_hits("package.json", text)) == {"redis": 4, "kafka": 5}
    fragment = '"amqplib": "^0.10.4",\n"scripts": "docker run redis",'
    assert names("package.json", fragment) == {"rabbitmq"}
    assert names("package.json", "[1, 2]") == set()


def test_python_hits() -> None:
    reqs = "# c\n--index-url x\n-e ../lib\nredis==5.0\nconfluent_kafka>=2\npsycopg2-binary\n\n"
    assert names("requirements.txt", reqs) == {"redis", "kafka", "postgres"}
    pyproject = (
        'dependencies = ["pymongo>=4", "celery[redis]"]\n'
        '[tool.poetry.dependencies]\naio-pika = "^9"\n'
    )
    assert names("pyproject.toml", pyproject) == {"mongo", "rabbitmq"}


def test_jvm_dotnet_go_hits() -> None:
    csproj = (
        '<PackageReference Include="StackExchange.Redis" />\n<PackageVersion Include="Npgsql" />'
    )
    assert names("A.csproj", csproj) == {"redis", "postgres"}
    pom = "<dependency><artifactId>spring-kafka</artifactId></dependency>"
    assert names("pom.xml", pom) == {"kafka"}
    gradle = 'implementation("org.springframework.boot:spring-boot-starter-data-mongodb:3.1")'
    assert names("build.gradle", gradle) == {"mongo"}
    gomod = "require (\n\tgithub.com/redis/go-redis/v9 v9.0.0\n\tgithub.com/jackc/pgx/v5 v5.4.0\n)"
    assert names("go.mod", gomod) == {"redis", "postgres"}


def test_terraform_helm_compose_k8s_aspire_hits() -> None:
    tf = (
        'resource "aws_elasticache_cluster" "c" {}\n'
        'resource "aws_sqs_queue" "q" {}\nimage = "nats:2"\n'
    )
    assert names("main.tf", tf) == {"redis", "sqs", "nats"}
    chart = "name: app\ndependencies:\n  - name: postgresql\n    version: 12\n  - name: mine\n"
    assert names("Chart.yaml", chart) == {"postgres"}
    assert names("Chart.yaml", "  - name: rabbitmq\n") == {"rabbitmq"}
    compose = 'services:\n  db:\n    image: "mongo:7"\n  app:\n    build: .\n'
    assert component_hits("docker-compose.yml", compose) == (("mongo", 3),)
    k8s = (
        "apiVersion: kafka.strimzi.io/v1beta2\nkind: Kafka\n---\napiVersion: v1\nkind: Pod\n"
        "spec:\n  containers:\n    - image: elasticsearch:8\n---\n"
        "apiVersion: postgresql.cnpg.io/v1\nkind: Cluster\n"
    )
    assert names("k8s.yaml", k8s) == {"kafka", "elasticsearch", "postgres"}
    aspire = (
        "var builder = DistributedApplication.CreateBuilder(args);\n"
        'var r = builder.AddRedis("r");\nbuilder.AddRabbitMQ("e"); builder.AddYarp("bff");'
    )
    assert names("AppHost.cs", aspire) == {"redis", "rabbitmq", "yarp"}
    assert component_hits("README.md", "redis") == ()


def test_infra_additions_reports_new_components_and_services() -> None:
    old = "services:\n  web:\n    build: .\n"
    new = (
        old
        + "  cache:\n    image: redis:7\n  worker:\n    build: ./worker\n"
        + "  mock:\n    image: wiremock/wiremock\n"
    )
    assert infra_additions("docker-compose.yml", old, new) == ("redis", "service:worker")
    assert infra_additions("docker-compose.yml", new, new) == ()


def test_infra_additions_compose_fragments() -> None:
    old = "  web:\n    build: .\n"
    new = (
        old
        + "  billing:\n    build: ./billing\n  search:\n    image: opensearchproject/opensearch\n"
    )
    assert infra_additions("compose.yml", old, new) == ("elasticsearch", "service:billing")
    assert infra_additions("compose.yml", "", "  just: text\n") == ()


def test_infra_additions_k8s_workloads() -> None:
    new = (
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: billing\nspec:\n  template:\n"
        "    spec:\n      containers:\n        - image: acme/billing:1\n---\n"
        "apiVersion: apps/v1\nkind: StatefulSet\nmetadata:\n  name: queue\nspec:\n  template:\n"
        "    spec:\n      containers:\n        - image: rabbitmq:3\n---\n"
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: billing\n"
    )
    assert infra_additions("deploy/all.yaml", "", new) == ("rabbitmq", "service:billing")


def test_infra_additions_manifests_and_unknown_files() -> None:
    old = '{"dependencies": {"express": "4"}}'
    new = '{"dependencies": {"express": "4", "kafkajs": "2"}}'
    assert infra_additions("services/a/package.json", old, new) == ("kafka",)
    assert infra_additions("requirements.txt", "flask\n", "flask\nredis\n") == ("redis",)
    assert infra_additions("main.tf", "", 'resource "aws_msk_cluster" "k" {}') == ("kafka",)
    assert infra_additions("src/app.py", "", "import redis") == ()


def test_infra_additions_is_fast_on_large_inputs() -> None:
    big = "services:\n" + "".join(f"  s{i}:\n    image: redis:{i}\n" for i in range(3000))
    start = time.perf_counter()
    infra_additions("docker-compose.yml", "", big)
    infra_additions("package.json", "", '{"dependencies": {' + '"a": "1",' * 20000 + "}}")
    assert time.perf_counter() - start < 1.0
    typical = "services:\n" + "".join(f"  s{i}:\n    image: redis:{i}\n" for i in range(40))
    start = time.perf_counter()
    infra_additions("docker-compose.yml", typical, typical + "  k:\n    image: kafka\n")
    assert time.perf_counter() - start < 0.02
