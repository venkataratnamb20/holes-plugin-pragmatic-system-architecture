"""Unit tests for deployable discovery strategies and the service merge."""

from __future__ import annotations

from pathlib import Path

from pragmatic_arch.analyzers.deployment import (
    Service,
    Unit,
    classify_service,
    discover,
    merge_units,
    service_key,
)
from pragmatic_arch.core.fs import snapshot_from_texts


def services(files: dict[str, str]) -> dict[str, Service]:
    return {s.name: s for s in discover(snapshot_from_texts(files, root=Path("/x/shop")))}


def test_service_key_normalises_names() -> None:
    assert service_key("Basket.API") == "basket"
    assert service_key("payments-service") == "payments"
    assert service_key("api") == "api"
    assert service_key("!!") == "!!"


def test_classify_service_roles() -> None:
    assert classify_service("orders", "acme/orders:1", built=False) == ("app", None)
    assert classify_service("db", "postgres:16", built=False) == ("infra", "postgres")
    assert classify_service("gateway-mock", "wiremock/wiremock", built=False) == ("tooling", None)
    assert classify_service("x", "mailhog/mailhog", built=False) == ("tooling", None)
    assert classify_service("nginx", None, built=True) == ("infra", "nginx")
    assert classify_service("web", None, built=True) == ("app", None)
    assert classify_service("db", None, built=False) == ("unknown", None)


def test_dockerfiles_app_infra_and_tooling() -> None:
    found = services(
        {
            "Dockerfile": "FROM python:3.12\nCOPY . .\n",
            "db/Dockerfile": "FROM postgres:16\nCOPY init.sql /docker-entrypoint-initdb.d/\n",
            "web/Dockerfile": "FROM node:20 AS build\nRUN npm ci\nFROM nginx:1.27\n",
            "web/Dockerfile.playwright": "FROM mcr.microsoft.com/playwright\n",
            "tests/Dockerfile": "FROM python:3.12\n",
            "svc/src/Dockerfile": "# no stages\n",
        }
    )
    assert found["shop"].role == "app"
    assert found["shop"].primary.line == 1
    assert found["db"].role == "infra"
    assert found["db"].component == "postgres"
    assert found["web"].role == "app"
    assert found["svc"].primary.image is None
    assert set(found) == {"shop", "db", "web", "svc"}


def test_compose_services_builds_env_and_merge_with_dockerfiles() -> None:
    compose = (
        "x-env: &env\n"
        "  DATABASE_URL: postgres://u:p@postgres:5432/shop\n"
        "services:\n"
        "  orders:\n"
        "    build: { context: ., dockerfile: services/orders/Dockerfile }\n"
        "    environment: *env\n"
        "    deploy:\n"
        "      replicas: 2\n"
        "  billing:\n"
        "    build: ./services/billing\n"
        "    environment:\n"
        "      - INVENTORY_URL=http://inventory:80\n"
        "      - FLAG\n"
        "      - =ignored\n"
        "  remote:\n"
        "    build: https://github.com/acme/remote.git\n"
        "  outside:\n"
        "    build: ../elsewhere\n"
        "  root:\n"
        "    build:\n"
        "      dockerfile: Dockerfile.dev\n"
        "  empty:\n"
        "    build:\n"
        "  postgres:\n"
        "    image: postgres:16\n"
        "  override-only:\n"
        "    ports: ['80:80']\n"
        "  notamap: 1\n"
    )
    found = services(
        {
            "docker-compose.yml": compose,
            "services/orders/Dockerfile": "FROM node:20\n",
            "tests/docker-compose.yml": "services:\n  redis:\n    image: redis\n",
        }
    )
    orders = found["orders"]
    assert orders.source_dir == "services/orders"
    assert [u.kind for u in orders.units] == ["compose", "dockerfile"]
    assert orders.primary.replicas == 2
    assert orders.env[0].value == "postgres://u:p@postgres:5432/shop"
    billing = found["billing"]
    assert billing.source_dir == "services/billing"
    assert [(v.name, v.value) for v in billing.env] == [
        ("INVENTORY_URL", "http://inventory:80"),
        ("FLAG", None),
    ]
    assert found["remote"].source_dir is None
    assert found["outside"].source_dir is None
    assert found["root"].source_dir == ""
    assert found["empty"].source_dir is None
    assert found["postgres"].role == "infra"
    assert found["override-only"].role == "app"
    assert "redis" not in found


def test_kubernetes_workloads_operators_and_hpa() -> None:
    manifest = (
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: api\nspec:\n  replicas: 3\n"
        "  template:\n    spec:\n      containers:\n        - name: api\n"
        "          image: acme/api:1\n          env:\n            - name: DB\n"
        "              valueFrom:\n                secretKeyRef: { name: db, key: url }\n"
        "            - value: no-name\n"
        "          envFrom:\n            - secretRef: { name: shared-db }\n"
        "            - configMapRef: { name: cfg }\n"
        "---\napiVersion: apps/v1\nkind: StatefulSet\nmetadata:\n  name: queue\nspec:\n"
        "  template:\n    spec:\n      containers:\n        - image: rabbitmq:3\n"
        "---\napiVersion: batch/v1\nkind: CronJob\nmetadata:\n  name: report\nspec:\n"
        "  jobTemplate:\n    spec:\n      template:\n        spec:\n          containers:\n"
        "            - image: acme/report\n"
        "---\napiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: templated\nspec:\n"
        "  replicas: '{{ .Values.n }}'\n"
        "---\napiVersion: apps/v1\nkind: Deployment\nspec: {}\n"
        "---\napiVersion: kafka.strimzi.io/v1beta2\nkind: Kafka\nmetadata:\n  name: events\n"
        "spec:\n  kafka:\n    replicas: 1\n"
        "---\napiVersion: rabbitmq.com/v1beta1\nkind: RabbitmqCluster\nmetadata:\n  name: mq\n"
        "---\napiVersion: postgresql.cnpg.io/v1\nkind: Cluster\nmetadata:\n  name: pg\n"
        "spec:\n  instances: 3\n"
        "---\napiVersion: other.io/v1\nkind: Cluster\nmetadata:\n  name: other\n"
        "---\n- just\n- a list\n"
    )
    files = {
        "k8s/all.yaml": manifest,
        "k8s/hpa.yaml": "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\n"
        "spec:\n  scaleTargetRef:\n    name: api\n",
        ".github/workflows/x.yml": "apiVersion: v1\nkind: Deployment\nmetadata:\n  name: no\n",
        "chart/Chart.yaml": "name: chart\n",
        "chart/templates/d.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: t\n",
        "plain.yaml": "a: 1\n",
    }
    found = services(files)
    api = found["api"]
    assert (api.primary.kind, api.primary.replicas, api.primary.replicas_line) == (
        "k8s-deployment",
        3,
        6,
    )
    assert [(v.name, v.secret) for v in api.env] == [("DB", "db"), ("", "shared-db")]
    assert found["queue"].role == "infra"
    assert found["queue"].primary.replicas == 1
    assert found["report"].primary.replicas is None
    assert found["templated"].primary.replicas is None
    assert found["events"].primary.replicas == 1
    assert found["events"].component == "kafka"
    assert found["mq"].primary.replicas == 1
    assert found["pg"].primary.replicas == 3
    assert "other" not in found
    assert "no" not in found
    assert found["chart"].primary.kind == "helm"


def test_helm_charts_need_workload_templates() -> None:
    workload = "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: x\n"
    found = services(
        {
            "Chart.yaml": "apiVersion: v2\n",
            "templates/deploy.yaml": workload,
            "charts/lib/Chart.yaml": "name: lib\ntype: library\n",
            "charts/lib/templates/d.yaml": workload,
            "charts/umbrella/Chart.yaml": "name: umbrella\n",
            "charts/redis/Chart.yaml": "name: redis\n",
            "charts/redis/templates/s.yaml": workload.replace("Deployment", "StatefulSet"),
            "examples/demo/Chart.yaml": "name: demo\n",
            "examples/demo/templates/d.yaml": workload,
        }
    )
    assert found["shop"].primary.kind == "helm"
    assert found["redis"].role == "infra"
    assert "lib" not in found
    assert "umbrella" not in found
    assert "demo" not in found


def test_serverless_sam_and_azure_functions() -> None:
    found = services(
        {
            "fn/serverless.yml": "service: thumbnails\n",
            "fn2/serverless.yaml": "service:\n  name: resizer\n",
            "fn3/serverless.yml": "",
            "sam/template.yaml": "Resources:\n  F:\n    Type: AWS::Serverless::Function\n",
            "cfn/template.yaml": "Resources: {}\n",
            "az/host.json": '{"version": "2.0"}',
            "az/Hello/function.json": "{}",
            "az2/host.json": "{}",
            "az2/App.csproj": "<Project><AzureFunctionsVersion>v4</AzureFunctionsVersion>",
            "lonely/host.json": "{}",
            "tests/fn/serverless.yml": "service: t\n",
        }
    )
    assert found["thumbnails"].primary.kind == "serverless"
    assert found["resizer"].primary.kind == "serverless"
    assert found["fn3"].primary.kind == "serverless"
    assert found["sam"].primary.kind == "sam"
    assert found["az"].primary.kind == "azure-functions"
    assert {u.kind for u in found["App"].units} == {"azure-functions"}
    assert found["App"].source_dir == "az2"
    assert "cfn" not in found
    assert "lonely" not in found
    assert "t" not in found


def test_dotnet_projects() -> None:
    web = '<Project Sdk="Microsoft.NET.Sdk.Web"></Project>'
    found = services(
        {
            "src/Api/Api.csproj": web,
            "src/Worker/Worker.csproj": '<Project Sdk="Microsoft.NET.Sdk.Worker">',
            "src/Cli/Cli.csproj": "<Project><OutputType>Exe</OutputType></Project>",
            "src/Host/Host.csproj": '<Project Sdk="Microsoft.NET.Sdk">',
            "src/Host/Program.cs": "var b = WebApplication.CreateBuilder(args);",
            "src/Lib/Lib.csproj": '<Project Sdk="Microsoft.NET.Sdk">',
            "src/Api.Tests/Api.Tests.csproj": web,
            "src/Unit/Unit.csproj": '<Project Sdk="MSTest.Sdk"><OutputType>Exe</OutputType>',
            "src/AppHost/AppHost.csproj": "<IsAspireHost>true</IsAspireHost><OutputType>Exe",
            "src/Maui/Maui.csproj": "<UseMaui>true</UseMaui><OutputType>Exe</OutputType>",
            "src/DbMigrator/DbMigrator.csproj": "<OutputType>Exe</OutputType>",
            "src/Fn/Fn.csproj": "<AzureFunctionsVersion>v4</AzureFunctionsVersion>",
            "tests/Other/Other.csproj": web,
        }
    )
    assert set(found) == {"Api", "Worker", "Cli", "Host", "Fn"}
    assert found["Fn"].primary.kind == "azure-functions"
    assert found["Api"].source_dir == "src/Api"


def test_spring_boot_applications() -> None:
    boot_pom = "<build><plugin>spring-boot-maven-plugin</plugin></build>"
    main = "@SpringBootApplication\nclass OrdersApplication {}"
    found = services(
        {
            "orders/pom.xml": boot_pom,
            "orders/src/main/java/a/OrdersApplication.java": main,
            "parent/pom.xml": boot_pom + "<packaging>pom</packaging>",
            "parent/src/main/java/a/PApplication.java": main,
            "lib/pom.xml": "<dependency>spring-boot-starter</dependency>",
            "billing/build.gradle.kts": 'plugins { id("org.springframework.boot") version "3" }',
            "billing/src/main/kotlin/BillingApplication.kt": main,
            "root/build.gradle": (
                "plugins { id 'org.springframework.boot' version '3' apply false }"
            ),
            "root/src/main/java/RootApplication.java": main,
            "old/build.gradle": "apply plugin: 'org.springframework.boot'",
            "old/src/main/java/OldApplication.java": "class OldApplication {}",
            "seed/pom.xml": boot_pom,
            "seed/src/main/java/SeedApplication.java": main,
            "build.gradle": 'apply plugin: "org.springframework.boot"',
            "src/main/java/RepoApplication.java": main,
        }
    )
    assert set(found) == {"orders", "billing", "shop"}


def test_node_apps_under_services_and_apps() -> None:
    start = '{"name": "@acme/x", "scripts": {"start": "node ."}}'
    found = services(
        {
            "services/orders/package.json": start,
            "apps/web/package.json": '{"scripts": {"serve": "vite preview"}}',
            "apps/lib/package.json": '{"scripts": {"build": "tsc"}}',
            "apps/broken/package.json": "{not json",
            "apps/list/package.json": "[1]",
            "services/package.json": start,
            "packages/ui/package.json": start,
            "apps/e2e/package.json": start,
            "services/x/tests/package.json": start,
        }
    )
    assert set(found) == {"orders", "web"}


def test_merge_by_directory_name_and_enclosing_container() -> None:
    units = [
        Unit("orders", "k8s-deployment", "k8s/o.yaml", 1),
        Unit("orders", "compose", "dc.yml", 3, role="unknown", source_dir="services/orders"),
        Unit("orders", "node", "services/orders/package.json", 1, source_dir="services/orders"),
        Unit("Fitnet", "dotnet", "a/Src/Fitnet/Fitnet.csproj", 1, source_dir="a/Src/Fitnet"),
        Unit("Fitnet", "dockerfile", "a/Src/Dockerfile", 1, source_dir="a/Src"),
        Unit("Fitnet", "dotnet", "b/Src/Fitnet/Fitnet.csproj", 1, source_dir="b/Src/Fitnet"),
        Unit("backend", "compose", "dc.yml", 9, role="unknown", source_dir="src"),
        Unit("Api", "dotnet", "src/Api/Api.csproj", 1, source_dir="src/Api"),
        Unit("multi", "dockerfile", "m/Dockerfile", 1, source_dir="m"),
        Unit("one", "dotnet", "m/one/one.csproj", 1, source_dir="m/one"),
        Unit("two", "dotnet", "m/two/two.csproj", 1, source_dir="m/two"),
        Unit("lonely", "compose", "dc.yml", 20, role="unknown"),
        Unit("cache", "compose", "dc.yml", 30, role="infra", component="redis"),
        Unit("mock", "compose", "dc.yml", 40, role="tooling"),
    ]
    merged = merge_units(units)
    by_name: dict[str, list[Service]] = {}
    for service in merged:
        by_name.setdefault(service.name, []).append(service)
    assert [u.kind for u in by_name["orders"][0].units] == ["k8s-deployment", "compose", "node"]
    assert len(by_name["Fitnet"]) == 2
    assert {s.source_dir for s in by_name["Fitnet"]} == {"a/Src/Fitnet", "b/Src/Fitnet"}
    assert by_name["backend"][0].source_dir == "src/Api"
    assert "Api" not in by_name
    assert {"multi", "one", "two"} <= set(by_name)
    assert by_name["lonely"][0].role == "app"
    assert by_name["cache"][0].role == "infra"
    assert by_name["mock"][0].role == "tooling"
    assert "fitnet" in by_name["Fitnet"][0].aliases
