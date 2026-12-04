"""Unit tests for CI/CD discovery, automation level and red-build detection."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.release import (
    RED_BUILD,
    Automation,
    CiFile,
    ci_system,
    classify_automation,
    pipeline_automation,
    red_build_findings,
)


@pytest.mark.parametrize(
    ("path", "system"),
    [
        (".github/workflows/ci.yml", "github-actions"),
        (".github/workflows/deploy.yaml", "github-actions"),
        (".gitlab-ci.yml", "gitlab-ci"),
        ("ci/deploy.gitlab-ci.yml", "gitlab-ci"),
        (".gitlab/ci/build.yml", "gitlab-ci"),
        ("azure-pipelines.yml", "azure-pipelines"),
        ("build/azure-pipelines-release.yaml", "azure-pipelines"),
        (".azuredevops/pr.yml", "azure-pipelines"),
        ("Jenkinsfile", "jenkins"),
        ("ci/Jenkinsfile.release", "jenkins"),
        ("pipelines/deploy.jenkinsfile", "jenkins"),
        (".circleci/config.yml", "circleci"),
        ("bitbucket-pipelines.yml", "bitbucket-pipelines"),
        (".travis.yml", "travis-ci"),
        (".drone.yml", "drone"),
        (".buildkite/pipeline.yml", "buildkite"),
        (".woodpecker/build.yml", "woodpecker"),
        ("cloudbuild.yaml", "google-cloud-build"),
        ("buildspec.yml", "aws-codebuild"),
        (".teamcity/settings.kts", "teamcity"),
        ("src/app.py", None),
        (".github/dependabot.yml", None),
        ("docs/ci.yml", None),
    ],
)
def test_ci_system(path: str, system: str | None) -> None:
    assert ci_system(path) == system


def automation(system: str, path: str, text: str) -> list[tuple[str, tuple[str, ...], str]]:
    return [(a.level, a.evidence, a.basic) for a in pipeline_automation(CiFile(system, path), text)]


DEPLOY_ON_PUSH = """name: build-and-deploy
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: ubuntu-24.04
    steps:
      - run: npm test
  deploy:
    needs: [build]
    environment: production
    steps:
      - name: Deploy all services together
        run: |
          for f in k8s/*.yaml; do kubectl apply -f "$f"; done
"""


def test_github_push_to_main_with_production_environment_is_continuous_deployment() -> None:
    [(level, evidence, basic)] = automation(
        "github-actions", ".github/workflows/d.yml", DEPLOY_ON_PUSH
    )
    assert level == "continuous-deployment"
    assert evidence == (
        ".github/workflows/d.yml:3 automatic trigger: push:",
        '.github/workflows/d.yml:16 deploys: for f in k8s/*.yaml; do kubectl apply -f "$f"; done',
    )
    assert basic == ""


@pytest.mark.parametrize(
    ("on_block", "level"),
    [
        ("on: push\n", "continuous-deployment"),
        ("on: [push, workflow_dispatch]\n", "continuous-deployment"),
        ("on: workflow_dispatch\n", "continuous-delivery"),
        ("on: pull_request  \n", None),
        ("on:\n  push:\n    tags: ['v*']\n", "continuous-delivery"),
        (
            "on:\n  push:\n    branches:\n      - master\n    paths-ignore: [x]\n",
            "continuous-deployment",
        ),
        ("on:\n  push:\n    branches: ['release/**']\n", "continuous-delivery"),
        ("on:\n  push:\n  workflow_dispatch:\n", "continuous-deployment"),
        ("on:\n  schedule:\n    - cron: '0 2 * * *'\n  release:\n", "continuous-delivery"),
        ("'on':\n  pull_request:\n", None),
        ("on: # comment\n  workflow_dispatch:\n", "continuous-delivery"),
        ("on:\n\n  # manual only\n  workflow_dispatch:\n", "continuous-delivery"),
        ("name: no triggers\n", None),
    ],
)
def test_github_triggers(on_block: str, level: str | None) -> None:
    text = (
        on_block + "jobs:\n  ship:\n    steps:\n      - run: helm upgrade --install app ./chart\n"
    )
    found = automation("github-actions", ".github/workflows/x.yml", text)
    assert [a[0] for a in found] == ([level] if level else [])


def test_github_staging_only_and_pages_deploys() -> None:
    text = (
        "on: push\njobs:\n"
        "  stage:\n    environment:\n      name: staging\n    steps:\n      - run: fly deploy\n"
        "  docs:\n    environment: github-pages\n"
        "    steps:\n      - uses: actions/deploy-pages@v4\n"
        "  test:\n    steps:\n      - run: pytest\n"
    )
    found = automation("github-actions", ".github/workflows/x.yml", text)
    assert found == [
        ("staging", (".github/workflows/x.yml:7 deploys to staging: - run: fly deploy",), "")
    ]


def test_github_unknown_environment_counts_as_production_and_names_signal_deploys() -> None:
    text = (
        "on: workflow_dispatch\njobs:\n  release:\n    environment: ${{ inputs.env }}\n"
        "    steps:\n      - name: Promote build\n        run: ./ship.sh\n"
    )
    [(level, evidence, _)] = automation("github-actions", ".github/workflows/x.yml", text)
    assert level == "continuous-delivery"
    assert evidence[1].startswith(".github/workflows/x.yml:4 deploys")


def test_github_compose_deploy_is_basic_and_workflow_without_jobs_is_one_unit() -> None:
    text = (
        "on:\n  workflow_dispatch:\njobs:\n  deploy:\n    runs-on: self-hosted\n    steps:\n"
        "      - run: docker compose -f compose.yml up -d\n"
    )
    [(level, evidence, basic)] = automation("github-actions", "w.yml", text)
    assert (level, basic) == ("continuous-delivery", "w.yml:7")
    assert evidence[1] == "w.yml:4 deploys: deploy:"
    assert automation("github-actions", "w.yml", "on: push\nsteps:\n  - run: cf push app\n")[0][
        0
    ] == ("continuous-deployment")
    assert automation("github-actions", "w.yml", "on: push\njobs:\n") == []


GITLAB = """stages: [test, deploy]
variables:
  X: "1"
.template:
  script: [kubectl apply -f k8s]
test:
  stage: test
  script:
    - pytest
deploy-staging:
  stage: deploy
  environment: staging
  script:
    - helm upgrade app chart
deploy-prod:
  stage: deploy
  environment:
    name: production
  when: manual
  script:
    - helm upgrade app chart
nightly:
  stage: deploy
  environment: production
  rules:
    - if: $CI_PIPELINE_SOURCE == "schedule"
  script:
    - helm upgrade app chart
"""


def test_gitlab_jobs_are_classified_separately() -> None:
    found = automation("gitlab-ci", ".gitlab-ci.yml", GITLAB)
    assert [a[0] for a in found] == ["staging", "continuous-delivery", "continuous-delivery"]
    assert found[1][1][0] == ".gitlab-ci.yml:19 manual gate: when: manual"
    auto = "deploy:\n  stage: deploy\n  script:\n    - kubectl apply -f k8s\n"
    assert automation("gitlab-ci", ".gitlab-ci.yml", auto) == [
        (
            "continuous-deployment",
            (".gitlab-ci.yml:4 deploys on every pipeline run: - kubectl apply -f k8s",),
            "",
        )
    ]
    assert automation("gitlab-ci", ".gitlab-ci.yml", "- kubectl apply -f k8s\n")[0][0] == (
        "continuous-deployment"
    )


@pytest.mark.parametrize(
    ("system", "path", "text", "level"),
    [
        (
            "azure-pipelines",
            "azure-pipelines.yml",
            "trigger:\n- main\njobs:\n- deployment: Web\n  environment: production\n"
            "  strategy:\n    runOnce:\n      deploy:\n        steps:\n        - script: echo\n",
            "continuous-deployment",
        ),
        (
            "azure-pipelines",
            "azure-pipelines.yml",
            "trigger: none\nsteps:\n- task: AzureWebApp@1\n",
            "continuous-delivery",
        ),
        (
            "azure-pipelines",
            "azure-pipelines.yml",
            "schedules:\n- cron: '0 0 * * *'\nsteps:\n"
            "- task: ManualValidation@0\n- task: AzureWebApp@1\n",
            "continuous-delivery",
        ),
        (
            "azure-pipelines",
            "azure-pipelines.yml",
            "trigger:\n- master\nsteps:\n- task: VSBuild@1\n  inputs:\n"
            "    msbuildArgs: '/p:DeployOnBuild=true'\n",
            None,
        ),
        (
            "jenkins",
            "Jenkinsfile",
            "pipeline {\n  stages {\n    stage('Deploy') {\n      steps {\n"
            "        input message: 'Ship?'\n"
            "        sh 'kubectl apply -f k8s'\n      }\n    }\n  }\n}\n",
            "continuous-delivery",
        ),
        (
            "jenkins",
            "Jenkinsfile",
            "pipeline {\n  triggers { cron('H 2 * * *') }\n"
            "  stages { stage('Deploy') { steps { sh 'x' } } }\n}\n",
            "continuous-delivery",
        ),
        (
            "circleci",
            ".circleci/config.yml",
            "workflows:\n  main:\n    jobs:\n      - hold:\n          type: approval\n"
            "      - deploy:\n          requires: [hold]\n",
            "continuous-delivery",
        ),
        (
            "bitbucket-pipelines",
            "bitbucket-pipelines.yml",
            "pipelines:\n  branches:\n    main:\n      - step:\n          deployment: staging\n"
            "          script: [./deploy.sh]\n",
            "staging",
        ),
        (
            "bitbucket-pipelines",
            "bitbucket-pipelines.yml",
            "pipelines:\n  branches:\n    main:\n      - step:\n          deployment: production\n"
            "          trigger: manual\n          script: [./deploy.sh]\n",
            "continuous-delivery",
        ),
        ("travis-ci", ".travis.yml", "script: make test\n", None),
    ],
)
def test_other_ci_systems(system: str, path: str, text: str, level: str | None) -> None:
    assert [a[0] for a in automation(system, path, text)] == ([level] if level else [])


def test_argo_cd_applications() -> None:
    auto = (
        "apiVersion: argoproj.io/v1alpha1\nkind: Application\nspec:\n  syncPolicy:\n"
        "    automated:\n      prune: true\n"
    )
    manual = "apiVersion: argoproj.io/v1alpha1\nkind: Application\nspec:\n  source: {}\n"
    assert automation("argo-cd", "apps/app.yaml", auto) == [
        ("continuous-deployment", ("apps/app.yaml:5 Argo CD auto-sync: automated:",), "")
    ]
    assert automation("argo-cd", "apps/app.yaml", manual) == [
        ("continuous-delivery", ("apps/app.yaml:2 Argo CD manual sync: kind: Application",), "")
    ]
    assert automation("argo-cd", "empty.yaml", "") == []
    assert automation("argo-cd", "x.yaml", "apiVersion: argoproj.io/v1\n")[0][1] == (
        "x.yaml:1 Argo CD manual sync: apiVersion: argoproj.io/v1",
    )


def test_classify_automation_priorities() -> None:
    cd = Automation("continuous-deployment", ("a:1 x",))
    delivery = Automation("continuous-delivery", ("b:2 y",))
    staging = Automation("staging", ("c:3 z",))
    assert classify_automation([staging, delivery, cd], ["ci.yml"], []) == (
        "continuous-deployment",
        ["a:1 x", "c:3 z"],
    )
    assert classify_automation([delivery], [], []) == ("continuous-delivery", ["b:2 y"])
    assert classify_automation([staging], ["ci.yml"], ["deploy.sh"]) == (
        "manual",
        ["c:3 z", "ci.yml: no production deploy step", "deploy.sh: deploy script run by hand"],
    )
    many = [Automation("continuous-deployment", (f"f:{i}",)) for i in range(20)]
    assert len(classify_automation(many, [], [])[1]) == 12
    assert classify_automation([], [], []) == ("unknown", [])


def test_red_build_on_test_steps_and_jobs_only() -> None:
    text = (
        "jobs:\n"
        "  lint:\n    steps:\n      - name: Run prek - pre-commit\n        run: prek run\n"
        "        continue-on-error: true\n"
        "  test:\n    continue-on-error: true\n    steps:\n      - run: echo build\n"
        "      - name: Unit tests\n        run: pytest -q\n        continue-on-error: true\n"
        "  matrix:\n    continue-on-error: ${{ matrix.experimental }}\n"
        "    steps:\n      - run: pytest\n"
        "  smoke:\n    steps:\n      - run: npm test || true\n      - run: npm run lint || true\n"
    )
    found = red_build_findings(".github/workflows/ci.yml", text)
    assert [(f.rule_id, f.location.line if f.location else None, f.key) for f in found] == [
        (RED_BUILD.id, 8, "test:"),
        (RED_BUILD.id, 13, "- name: Unit tests"),
        (RED_BUILD.id, 20, "|| true"),
    ]
    assert found[0].category == "no-ci"
    assert "|| true" in found[2].message


def test_red_build_gitlab_allow_failure_and_top_level_key() -> None:
    gitlab = (
        "unit-tests:\n  script:\n    - pytest\n"
        "  allow_failure: true\nlint:\n  allow_failure: true\n"
    )
    found = red_build_findings(".gitlab-ci.yml", gitlab)
    assert [(f.location.line if f.location else 0, f.key) for f in found] == [(4, "unit-tests:")]
    top = "continueOnError: true\nsteps:\n- script: dotnet test\n"
    assert [f.key for f in red_build_findings("azure-pipelines.yml", top)] == [""]
