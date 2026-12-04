"""Unit tests for the deployment analyzer's rules, call graph and metrics."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pragmatic_arch.analyzers.deployment import (
    ANALYZER,
    EXTERNAL_PREFIX,
    chain_depths,
    environment_block,
    infra_components,
    is_domain_library,
    sla_percent,
)
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.facts import ImportEdge, StaticFacts
from pragmatic_arch.core.fs import snapshot_from_texts
from pragmatic_arch.core.gitio import Commit
from pragmatic_arch.core.model import AnalyzerResult, Finding, Severity
from pragmatic_arch.core.registry import Context
from pragmatic_arch.core.rules import Rule

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
CTX = Context(now=NOW)
CFG = parse_config({})

START = '{"scripts": {"start": "node ."}, "dependencies": {"@shop/models": "*", "x": "1"}}'
SHOP = {
    "docker-compose.yml": (
        "x-env: &env\n"
        "  DATABASE_URL: postgres://u:p@postgres:5432/shop\n"
        "  INVENTORY_URL: http://inventory:3001\n"
        "  PAYMENTS_URL: http://payments:3002\n"
        "services:\n"
        "  postgres:\n    image: postgres:16\n"
        "  orders:\n    build: ./services/orders\n    environment: *env\n"
        "  inventory:\n    build: ./services/inventory\n    environment: *env\n"
        "  payments:\n    build: ./services/payments\n    environment: *env\n"
    ),
    "services/orders/package.json": START,
    "services/inventory/package.json": START,
    "services/payments/package.json": START,
    "common/models/package.json": '{\n  "name": "@shop/models"\n}',
    "common/models/src/order.ts": "export interface Order {}\n",
    "services/orders/src/client.ts": (
        'const INVENTORY_URL = process.env.INVENTORY_URL ?? "http://inventory:3001";\n'
        "export const reserve = () =>\n"
        "  fetch(`${INVENTORY_URL}/reservations`);\n"
        "// see https://docs.example.org/api for details\n"
    ),
    "services/inventory/src/pay.ts": (
        "const PAYMENTS_URL = process.env.PAYMENTS_URL;\n"
        "export const pay = () => fetch(`${PAYMENTS_URL}/authorize`);\n"
    ),
    "services/payments/src/gw.ts": (
        'const GATEWAY_URL = process.env.GATEWAY_URL ?? "https://api.pay.example/v2";\n'
        "export const charge = () => fetch(`${GATEWAY_URL}/charges`);\n"
        'const docs = "https://github.com/acme/pay";\n'
    ),
    "services/payments/src/notes.ts": "const ORDERS_URL = process.env.ORDERS_URL; // unused\n",
    ".github/workflows/deploy.yml": (
        "on:\n  push:\n    branches: [main]\njobs:\n  deploy:\n    strategy:\n"
        "      matrix:\n        service: [orders, inventory, payments]\n    steps:\n"
        "      - run: docker push ghcr.io/shop/${{ matrix.service }}\n"
        "      - run: for f in k8s/*.yaml; do kubectl apply -f $f; done\n"
    ),
}


def run(files: dict[str, str], ctx: Context = CTX, cfg: object = CFG) -> AnalyzerResult:
    snap = snapshot_from_texts(files, root=Path("/x/shop"))
    return ANALYZER(snap, cfg, ctx)  # type: ignore[arg-type]


def by_rule(result: AnalyzerResult, rule_id: str) -> list[Finding]:
    return [f for f in result.findings if f.rule_id == rule_id]


def test_distributed_shop_reports_every_coupling() -> None:
    result = run(SHOP)
    monolith = by_rule(result, "DEP-DISTRIBUTED-MONOLITH")
    assert len(monolith) == 1
    assert monolith[0].severity is Severity.HIGH
    assert monolith[0].location is not None
    assert (monolith[0].location.path, monolith[0].location.line) == (
        "common/models/package.json",
        2,
    )
    assert "share database postgres://postgres/shop" in monolith[0].message
    chain = by_rule(result, "DEP-SYNC-CHAIN")
    assert [(f.location.path, f.location.line) for f in chain if f.location] == [
        ("services/inventory/src/pay.ts", 2),
        ("services/orders/src/client.ts", 3),
    ]
    assert all(f.added and f.severity is Severity.MEDIUM for f in chain)
    lockstep = by_rule(result, "DEP-LOCKSTEP-CI")
    assert len(lockstep) == 1
    assert lockstep[0].severity is Severity.HIGH
    assert lockstep[0].location is not None
    assert lockstep[0].location.line == 11
    metrics = result.metrics
    assert metrics["deployable_count"] == 3
    assert metrics["infra_components"] == ["postgres"]
    assert metrics["service_call_graph"] == {
        "inventory": ["payments"],
        "orders": ["inventory"],
        "payments": [EXTERNAL_PREFIX + "api.pay.example"],
    }
    assert {d["name"]: d["kind"] for d in metrics["deployables"]} == {  # type: ignore[union-attr]
        "inventory": "compose",
        "orders": "compose",
        "payments": "compose",
    }
    assert result.errors == ()


def test_single_unit_projects_stay_quiet() -> None:
    result = run(
        {
            "Dockerfile": "FROM python:3.12\n",
            "requirements.txt": "flask\npsycopg2-binary\n",
            "app.py": "import requests\nrequests.get('http://payments:1')\n",
            ".github/workflows/ci.yml": "on: push\njobs: {}\n",
        }
    )
    assert result.findings == ()
    assert result.metrics["deployable_count"] == 1
    assert result.metrics["infra_components"] == ["postgres"]
    assert run({}).metrics["deployables"] == []


NAMES = ["ann", "bob", "cat", "dan", "eve", "fay", "guy"]


def fanout_files() -> dict[str, str]:
    files = {f"apps/{n}/package.json": START for n in NAMES}
    files["apps/ann/index.js"] = "".join(f"await fetch('http://{n}:80/x');\n" for n in NAMES[1:6])
    files["apps/bob/index.js"] = "const AnnUrl = config.annUrl; axios.get(AnnUrl);\n"
    files["apps/guy/index.js"] = "fetch('http://localhost:1'); fetch('http://guy:2');\n"
    files["apps/fay/index.js"] = "fetch('http://x:1'); // http://bob:1\n"
    return files


def test_fan_out_is_the_book_red_flag_and_cycles_are_reported() -> None:
    result = run(fanout_files())
    chain = by_rule(result, "DEP-SYNC-CHAIN")
    fan = [f for f in chain if f.key == "fan-out:ann"]
    assert len(fan) == 1
    assert fan[0].severity is Severity.HIGH
    assert not fan[0].added
    cycle = [f for f in chain if f.key.startswith("cycle:")]
    assert cycle
    assert cycle[0].key == "cycle:ann,bob"
    graph = result.metrics["service_call_graph"]
    assert graph["guy"] == []  # type: ignore[index]
    assert graph["fay"] == []  # type: ignore[index]


def test_chain_threshold_is_configurable_and_all_cycle_roots_fall_back() -> None:
    files = {
        "apps/ann/package.json": START,
        "apps/bob/package.json": START,
        "apps/ann/x.ts": "fetch('http://bob:1')\n",
        "apps/bob/x.ts": "fetch('http://ann:1')\n",
    }
    cfg = parse_config({"thresholds": {"sync_chain_depth": 1}})
    keys = sorted(f.key for f in by_rule(run(files, cfg=cfg), "DEP-SYNC-CHAIN"))
    assert keys == ["chain:ann->bob", "cycle:ann,bob"]


def test_chain_depths_terminate_on_cycles() -> None:
    graph = {
        "a": frozenset({"b"}),
        "b": frozenset({"c", "a"}),
        "c": frozenset({"d"}),
    }
    depths = chain_depths(graph)
    assert depths == {"a": 3, "b": 3, "c": 1, "d": 0}
    assert chain_depths({}) == {}


def test_config_edges_respect_code_references_and_codeless_services() -> None:
    files = {
        "k8s/api.yaml": (
            "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: edge\nspec:\n"
            "  template:\n    spec:\n      containers:\n        - image: acme/edge\n"
            "          env:\n            - name: BILLING_URL\n"
            "              value: http://billing.prod.svc.cluster.local:80\n"
            "            - name: STRIPE_URL\n              value: https://api.stripe.com\n"
            "            - name: LEDGER_HOST\n"
            "            - name: SELF_URL\n              value: http://edge:80\n"
        ),
        "k8s/billing.yaml": (
            "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: billing\nspec:\n"
            "  template:\n    spec:\n      containers:\n        - image: acme/billing\n"
        ),
        "k8s/ledger.yaml": (
            "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: ledger\nspec:\n"
            "  template:\n    spec:\n      containers:\n        - image: acme/ledger\n"
        ),
    }
    graph = run(files).metrics["service_call_graph"]
    assert graph == {
        "billing": [],
        "edge": ["billing", "external:api.stripe.com", "ledger"],
        "ledger": [],
    }


def test_appsettings_and_dotnet_references() -> None:
    web = '<Project Sdk="Microsoft.NET.Sdk.Web">'
    files = {
        "src/Orders/Orders.csproj": web
        + '<ProjectReference Include="..\\Catalog\\Catalog.csproj" />'
        + '<ProjectReference Include="..\\..\\..\\outside\\X.csproj" />'
        + '<Compile Include="..\\Shared\\Ext.cs" />',
        "src/Catalog/Catalog.csproj": web
        + '<ProjectReference Include="..\\Domain\\Domain.csproj" />',
        "src/Domain/Domain.csproj": '<Project Sdk="Microsoft.NET.Sdk">',
        "src/Domain/Order.cs": "class Order {}",
        "src/Orders/appsettings.json": '{"Db": "Host=pg;Database=shop;Username=u"}',
        "src/Catalog/appsettings.Development.json": '{"Db": "Server=pg,5432;Database=shop"}',
        "src/Catalog/.env": "CACHE=Host=localhost;Database=dev\n# DB=postgres://pg/x\n",
        "src/Orders/Program.cs": 'var c = new HttpClient { BaseAddress = new("http://catalog") };',
    }
    result = run(files)
    finding = by_rule(result, "DEP-DISTRIBUTED-MONOLITH")[0]
    assert finding.severity is Severity.HIGH
    assert "Orders references code of Catalog" in finding.message
    assert "share database ado://pg/shop" in finding.message
    assert result.metrics["service_call_graph"] == {"Catalog": [], "Orders": ["Catalog"]}


def test_shared_domain_library_through_transitive_project_references() -> None:
    web = '<Project Sdk="Microsoft.NET.Sdk.Web">'
    files = {
        "src/A/A.csproj": web + '<ProjectReference Include="..\\Infra\\Infra.csproj" />',
        "src/B/B.csproj": web + '<ProjectReference Include="..\\Infra\\Infra.csproj" />',
        "src/Infra/Infra.csproj": '<ProjectReference Include="..\\Ordering.Domain\\D.csproj" />',
        "src/Ordering.Domain/D.csproj": "<Project />",
    }
    finding = by_rule(run(files), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert finding.severity is Severity.MEDIUM
    assert "domain library src/Ordering.Domain is shared by A, B" in finding.message
    assert finding.location is not None
    assert finding.location.path == "src/Infra/Infra.csproj"


def test_jvm_and_path_dependencies() -> None:
    boot = "<plugin>spring-boot-maven-plugin</plugin>"
    main = "@SpringBootApplication class XApplication {}"
    files = {
        "orders/pom.xml": f"<artifactId>orders</artifactId>{boot}<artifactId>model</artifactId>",
        "orders/src/main/java/OrdersApplication.java": main,
        "billing/build.gradle": "plugins { id 'org.springframework.boot' }\n"
        "implementation project(':libs:entities')\n",
        "billing/src/main/java/BillingApplication.java": main,
        "model/pom.xml": (
            "<parent><artifactId>p</artifactId></parent><artifactId>model</artifactId>"
        ),
        "model/src/main/java/Order.java": "class Order {}",
        "libs/entities/Order.kt": "class Order",
        "worker/pyproject.toml": 'shared = {path = "../model"}\n',
        "worker/Dockerfile": "FROM python:3\n",
        "tooling/requirements.txt": "-e ../outside/x\n",
    }
    finding = by_rule(run(files), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert "domain library model is shared by orders, worker" in finding.message
    assert finding.location is not None
    assert finding.location.path == "model/pom.xml"


def test_import_edges_from_facts() -> None:
    facts = StaticFacts(
        edges={
            "apps/a/x.ts": (
                ImportEdge("apps/a/x.ts", "../b/y", 3, "import", None),
                ImportEdge("apps/a/x.ts", "Lib.Contracts", 4, "using", "libs/contracts/c.cs"),
                ImportEdge("apps/a/x.ts", "pkg", 5, "import", None),
                ImportEdge("apps/a/x.ts", "./own", 6, "import", "apps/a/own.ts"),
            ),
            "apps/b/y.ts": (ImportEdge("apps/b/y.ts", "../../shared/domain/o", 1, "import", None),),
            "apps/c/z.ts": (ImportEdge("apps/c/z.ts", "x", 1, "import", "shared/domain/o.ts"),),
            "other/q.ts": (ImportEdge("other/q.ts", "x", 1, "import", "apps/a/x.ts"),),
        }
    )
    files = {f"apps/{n}/package.json": START for n in "abc"}
    files["shared/domain/o.ts"] = "export class Order {}"
    finding = by_rule(run(files, replace(CTX, facts=facts)), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert finding.severity is Severity.HIGH
    assert "a references code of b" in finding.message
    assert "domain library shared/domain is shared by b, c" in finding.message


def test_database_analyzer_results_are_a_signal() -> None:
    rule = Rule("DB-SHARED-TABLE", "shared-database", Severity.HIGH, 4, "Shared table.", "Own it.")
    other = Rule("DB-OTHER", "tech-debt", Severity.LOW, 4, "Other.", "Fix.")
    database = AnalyzerResult(
        "database",
        (
            rule.at("db/schema.sql", 3),
            rule.at(None),
            other.at("x.sql", 1),
        ),
        {},
    )
    files = {"apps/a/package.json": START, "apps/b/package.json": START}
    ctx = replace(CTX, results={"database": database})
    finding = by_rule(run(files, ctx), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert finding.severity is Severity.MEDIUM
    assert finding.location is not None
    assert finding.location.path == "db/schema.sql"


def test_many_signals_are_summarised() -> None:
    files = {f"apps/{n}/package.json": START for n in "abcde"}
    for n in "abcde":
        files[f"apps/{n}/.env"] = f"DB=postgres://db-{n}x/main\nDB2=postgres://shared/main\n"
    for n in "abcd":
        files[f"apps/{n}/appsettings.json"] = f'{{"C": "Host=h{n};Database=d"}}'
    files["apps/a/appsettings.json"] = '{"C": "Host=h;Database=d"}'
    files["apps/b/appsettings.json"] = '{"C": "Host=h;Database=d"}'
    files["apps/c/application.yml"] = "url: mysql://other/main\n"
    files["apps/d/application.properties"] = "url=mysql://other/main\n"
    files["apps/e/bootstrap.yaml"] = "url: mongodb+srv://u:p@mongo/x\n"
    files["apps/a/x.env"] = "M=mongodb+srv://u:p@mongo/x\n"
    finding = by_rule(run(files), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert "(+1 more)" in finding.message


def test_is_domain_library() -> None:
    snap = snapshot_from_texts(
        {
            "libs/core/src/models/order.ts": "",
            "libs/contracts/models/x.ts": "",
            "libs/util/src/strings.ts": "",
        }
    )
    assert is_domain_library(snap, "libs/core")
    assert not is_domain_library(snap, "libs/contracts")
    assert not is_domain_library(snap, "libs/util")
    assert is_domain_library(snap, "libs/entities")
    assert is_domain_library(snapshot_from_texts({"models/a.py": ""}), "")


WORKFLOW_TAIL = "jobs:\n  d:\n    steps:\n      - run: kubectl apply -f k8s/a.yaml -f k8s/b.yaml\n"


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        (".github/workflows/d.yml", "on:\n  push:\n    paths: ['apps/a/**']\n" + WORKFLOW_TAIL, 0),
        (
            ".github/workflows/d.yml",
            "on:\n  pull_request:\n    paths-ignore: [docs]\n" + WORKFLOW_TAIL,
            0,
        ),
        (".github/workflows/d.yml", "on: [push]\n" + WORKFLOW_TAIL, 1),
        (".github/workflows/d.yml", "", 0),
        (
            ".github/workflows/d.yml",
            "on: push\njobs:\n  t:\n    steps:\n      - run: npm test a b\n",
            0,
        ),
        (".github/workflows/d.yml", "on: push\nsteps:\n  - run: kubectl apply -f k8s/a.yaml\n", 0),
        (".github/workflows/d.yml", "on: push\nsteps:\n  - run: docker compose up -d\n", 1),
        (".gitlab-ci.yml", "deploy:\n  script: helm upgrade a ./a && helm upgrade b ./b\n", 1),
        (
            ".gitlab-ci.yml",
            "deploy:\n  script: helm upgrade a b\n  rules:\n    - changes: [a/*]\n",
            0,
        ),
        ("azure-pipelines.yml", "steps:\n- script: az containerapp update -n a b\n", 1),
        ("Jenkinsfile", "sh 'kubectl apply -f k8s/'\n", 1),
        (".circleci/config.yml", "orbs: {path-filtering: x}\nrun: kubectl apply -f k8s/\n", 0),
        ("cloudbuild.yaml", "args: ['gcloud', 'run deploy a']\n", 0),
        ("docs/deploy.yml", "kubectl apply -f k8s/\n", 0),
    ],
)
def test_lockstep_ci(path: str, text: str, expected: int) -> None:
    files = {"apps/a/package.json": START, "apps/b/package.json": START, path: text}
    findings = by_rule(run(files), "DEP-LOCKSTEP-CI")
    assert len(findings) == expected
    assert all(f.severity is Severity.MEDIUM for f in findings)


def k8s_workload(kind: str, name: str, image: str, replicas: str | None) -> str:
    spec = f"  replicas: {replicas}\n" if replicas is not None else ""
    return (
        f"apiVersion: apps/v1\nkind: {kind}\nmetadata:\n  name: {name}\nspec:\n{spec}"
        f"  template:\n    spec:\n      containers:\n        - image: {image}\n---\n"
    )


def replica_files(sla: object = None) -> dict[str, str]:
    manifests = (
        k8s_workload("Deployment", "edge", "nginx:1.27", "1")
        + k8s_workload("Deployment", "api-gateway", "acme/gw:1", "1")
        + k8s_workload("Deployment", "scaled-gw", "traefik:3", "1")
        + k8s_workload("StatefulSet", "kafka", "bitnami/kafka:3", "2")
        + k8s_workload("StatefulSet", "pg", "postgres:16", None)
        + k8s_workload("StatefulSet", "cache", "redis:7", "1")
        + k8s_workload("Deployment", "rabbit", "rabbitmq:3", "3")
        + k8s_workload("Deployment", "orders", "acme/orders", "1")
        + "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nspec:\n"
        "  scaleTargetRef:\n    name: scaled-gw\n"
    )
    files = {"k8s/all.yaml": manifests}
    if sla is not None:
        block = json.dumps({"sla": sla})
        files["docs/architecture/environment.md"] = (
            f"# Env\n```pragmatic-arch environment\n{block}\n```\n"
        )
    return files


@pytest.mark.parametrize(
    ("sla", "severity"),
    [(None, Severity.MEDIUM), (99.95, Severity.HIGH), (0.995, Severity.MEDIUM), (98, Severity.LOW)],
)
def test_single_replica_scales_with_sla(sla: object, severity: Severity) -> None:
    findings = {f.key: f for f in by_rule(run(replica_files(sla)), "DEP-SINGLE-REPLICA")}
    assert set(findings) == {"edge", "api-gateway", "kafka", "pg"}
    assert findings["edge"].severity is severity
    assert findings["pg"].severity is severity
    assert findings["kafka"].severity is Severity.LOW
    assert findings["edge"].location is not None
    assert findings["edge"].location.line == 6
    assert findings["pg"].location is not None
    assert findings["pg"].location.line > 0


def test_environment_block_and_sla() -> None:
    files = {
        "docs/architecture/a.md": "```pragmatic-arch environment\nnot json\n```\n",
        "docs/architecture/b.md": '```pragmatic-arch drivers\n{"drivers": []}\n```\n'
        '```pragmatic-arch environment\n{"sla": true, "rps_avg": 3}\n```\n',
        "docs/other.md": '```pragmatic-arch environment\n{"sla": 99}\n```\n',
        "docs/architecture/c.txt": "",
    }
    env = environment_block(snapshot_from_texts(files), CFG)
    assert env["rps_avg"] == 3
    assert sla_percent(env) is None
    assert environment_block(snapshot_from_texts({}), CFG) == {}
    assert sla_percent({"sla": 0.999}) == pytest.approx(99.9)
    assert sla_percent({"sla": "99"}) is None


def commits(authors: list[str], days_ago: int = 1) -> tuple[Commit, ...]:
    stamp = int((NOW - timedelta(days=days_ago)).timestamp())
    return tuple(
        Commit(f"{i:040x}", name, f"{name}@x.io", stamp, "msg", (), ())
        for i, name in enumerate(authors)
    )


def team_files() -> dict[str, str]:
    return {f"apps/{n}/package.json": '{"scripts": {"start": "x"}}' for n in "abc"}


def test_overengineering_by_team_size_from_commits() -> None:
    history = commits(["ada"] * 11 + ["dependabot[bot]"] * 5) + commits(["old"] * 20, days_ago=200)
    ctx = replace(CTX, facts=StaticFacts(history=history))
    found = by_rule(run(team_files(), ctx), "DEP-OVERENGINEERING")
    assert [f.key for f in found] == ["team"]
    assert "3 deployables for 1 active contributor(s)" in found[0].message
    few = replace(CTX, facts=StaticFacts(history=commits(["ada"] * 3)))
    assert by_rule(run(team_files(), few), "DEP-OVERENGINEERING") == []
    bots = replace(CTX, facts=StaticFacts(history=commits(["renovate[bot]"] * 12)))
    assert "for 0 active" in by_rule(run(team_files(), bots), "DEP-OVERENGINEERING")[0].message


def test_overengineering_uses_history_metrics_when_present() -> None:
    history = AnalyzerResult("history", (), {"active_authors_90d": 5, "commits_90d": 300})
    ctx = replace(CTX, results={"history": history})
    assert by_rule(run(team_files(), ctx), "DEP-OVERENGINEERING") == []
    partial = AnalyzerResult("history", (), {"active_authors_90d": None})
    ctx = replace(CTX, results={"history": partial})
    assert by_rule(run(team_files(), ctx), "DEP-OVERENGINEERING") == []


def test_overengineering_by_stated_scale_and_tiny_kubernetes() -> None:
    files = {
        "Dockerfile": "FROM python:3\n",
        "docker-compose.yml": "services:\n  q:\n    image: confluentinc/cp-kafka:7\n",
        "docs/architecture/environment.md": '```pragmatic-arch environment\n{"rps_peak": 4}\n```\n',
        "k8s/app.yaml": k8s_workload("Deployment", "shop", "acme/shop", None),
    }
    found = {f.key: f for f in by_rule(run(files), "DEP-OVERENGINEERING")}
    assert set(found) == {"scale", "k8s"}
    assert found["scale"].location is not None
    assert found["scale"].location.path == "docker-compose.yml"
    assert found["k8s"].severity is Severity.LOW
    files["docs/architecture/environment.md"] = (
        '```pragmatic-arch environment\n{"rps_avg": 400}\n```'
    )
    files["k8s/hpa.yaml"] = (
        "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nspec:\n"
        "  scaleTargetRef:\n    name: shop\n"
    )
    assert by_rule(run(files), "DEP-OVERENGINEERING") == []


def test_infra_components_from_every_source() -> None:
    files = {
        "src/AppHost/AppHost.cs": (
            'var b = DistributedApplication.CreateBuilder(a); b.AddKafka("k");'
        ),
        "src/Other.cs": "AddRedis()",
        "infra/main.tf": 'resource "aws_sqs_queue" "q" {}',
        "tests/docker-compose.yml": "services:\n  r:\n    image: redis\n",
        ".github/workflows/ci.yml": "services:\n  r:\n    image: mongo\n",
        "deploy/k.yaml": k8s_workload("Deployment", "es", "elasticsearch:8", "3"),
        "charts/app/Chart.yaml": "name: app\n",
        "charts/app/templates/d.yaml": "kind: Deployment\n",
    }
    snap = snapshot_from_texts(files)
    from pragmatic_arch.analyzers.deployment import discover

    found = infra_components(snap, discover(snap))
    assert sorted(found) == ["elasticsearch", "kafka", "kubernetes", "sqs"]


def test_deadline_returns_partial_results() -> None:
    ticks = iter(range(100))
    ctx = replace(CTX, deadline=0.5, clock=lambda: float(next(ticks)))
    result = run(SHOP, ctx)
    assert result.metrics.get("partial") is True
    assert "deadline" in result.errors[0]


def test_block_comments_local_databases_and_own_references() -> None:
    web = '<Project Sdk="Microsoft.NET.Sdk.Web">'
    files = {
        "src/Orders/Orders.csproj": web + '<ProjectReference Include="Sub\\Sub.csproj" />',
        "src/Orders/Sub/Sub.csproj": "<Project />",
        "src/Billing/Billing.csproj": web,
        "src/Orders/a.cs": "/* new HttpClient(); http://billing */\n * http://billing\n",
        "src/Orders/.env": "DB=postgres://localhost:5432/dev\n",
        "src/Billing/.env": "DB=postgres://localhost:5432/dev\n",
    }
    result = run(files)
    assert result.findings == ()
    assert result.metrics["service_call_graph"] == {"Billing": [], "Orders": []}


def test_secrets_shared_by_kubernetes_workloads() -> None:
    def workload(name: str) -> str:
        return (
            f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\nspec:\n"
            "  replicas: 2\n  template:\n    spec:\n      containers:\n        - image: acme/x\n"
            "          env:\n            - name: DATABASE_URL\n"
            "              valueFrom:\n                secretKeyRef: { name: app-db, key: url }\n"
            "            - name: TOKEN\n"
            "              valueFrom:\n                secretKeyRef: { name: api, key: t }\n"
            "---\n"
        )

    files = {"k8s/all.yaml": workload("ann") + workload("bob")}
    finding = by_rule(run(files), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert "ann, bob share database secret:app-db" in finding.message
    files[".github/workflows/cd.yml"] = "on: push\nsteps:\n  - run: kubectl apply -f k8s/\n"
    assert len(by_rule(run(files), "DEP-LOCKSTEP-CI")) == 1


def test_path_dependencies_leaving_the_repository_are_ignored() -> None:
    files = {
        "ann/Dockerfile": "FROM python:3\n",
        "ann/requirements.txt": "-e ../../outside\n-e ../shared/models\n",
        "bob/Dockerfile": "FROM python:3\n",
        "bob/go.mod": "replace x => ../shared/models\n",
        "shared/models/order.py": "",
    }
    finding = by_rule(run(files), "DEP-DISTRIBUTED-MONOLITH")[0]
    assert "domain library shared/models is shared by ann, bob" in finding.message
