"""Property tests for the release analyzer: total, crash-free parsers and lint invariants."""

from __future__ import annotations

import time

from hypothesis import assume, given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.release import (
    BREAKING_MIGRATION,
    CiFile,
    ci_system,
    detect_deploy_strategy,
    flag_references,
    is_migration_path,
    is_test_path,
    lint_migration,
    migration_ops,
    pipeline_automation,
    red_build_findings,
    split_actions,
)
from pragmatic_arch.core.fs import snapshot_from_texts

MIGRATION_PATHS = st.sampled_from(
    [
        "migrations/001.sql",
        "db/migration/V2__x.sql",
        "alembic/versions/a.py",
        "app/migrations/0002_auto.py",
        "db/migrate/1_x.rb",
        "src/Migrations/1_X.cs",
        "migrations/1.js",
        "migrations/1.ts",
        "database/migrations/1.php",
        "db/changelog/c.xml",
        "db/changelog/c.yaml",
        "db/changelog/c.json",
    ]
)
FRAGMENTS = st.sampled_from(
    [
        "ALTER TABLE ",
        " DROP COLUMN ",
        " RENAME ",
        " TO ",
        " ADD ",
        " NOT NULL",
        " DEFAULT 1",
        "ALTER COLUMN x TYPE int",
        "DROP TABLE t",
        "CREATE TABLE t (a int)",
        ";",
        "\n",
        "(",
        ")",
        ",",
        "'",
        '"',
        "`",
        "[",
        "]",
        "{",
        "}",
        "--",
        "/*",
        "*/",
        "#",
        "//",
        "def downgrade():",
        "def down",
        "end",
        "void Down(",
        "exports.down",
        "reverse_sql=",
        "<rollback>",
        "</rollback>",
        "rollback:",
        '"rollback": ',
        "-- +goose Down",
        "op.drop_column(",
        "op.alter_column('t', 'c', nullable=False",
        "migrations.RemoveField(",
        "remove_column :t, :c",
        ".DropColumn(",
        ".AlterColumn<int>(",
        "->dropColumn(",
        "dropColumn",
        "sp_rename '",
        "RENAME TABLE a TO b",
        "   ",
        "x",
    ]
)
TEXTS = st.one_of(
    st.text(max_size=400), st.lists(FRAGMENTS | st.text(max_size=8), max_size=40).map("".join)
)


@given(MIGRATION_PATHS, TEXTS)
def test_migration_lint_never_crashes_and_findings_are_well_formed(path: str, text: str) -> None:
    found = lint_migration(path, text)
    assert found == lint_migration(path, text)
    line_count = text.count("\n") + 1
    for finding in found:
        assert finding.rule_id == BREAKING_MIGRATION.id
        assert finding.location is not None
        assert finding.location.path == path
        assert finding.location.line is not None
        assert 1 <= finding.location.line <= line_count
    assert len(found) == len(migration_ops(path, text))


@given(st.text(max_size=80), TEXTS)
def test_non_migration_paths_never_produce_findings(path: str, text: str) -> None:
    assume(not is_migration_path(path))
    assert lint_migration(path, text) == ()
    assert migration_ops(path, text) == ()


@given(
    st.sampled_from(
        ["src/app.py", "README.md", "tests/migrations/1.sql", "a.sql", "x.Designer.cs"]
    ),
    TEXTS,
)
def test_known_non_migrations_are_ignored(path: str, text: str) -> None:
    assert lint_migration(path, text) == ()


@given(st.text(max_size=200))
def test_split_actions_partitions_the_body(body: str) -> None:
    parts = split_actions(body)
    assert ",".join(text for _, text in parts) == body
    assert all(body[offset : offset + len(text)] == text for offset, text in parts)


@given(st.text(max_size=120))
def test_path_classifiers_are_total(path: str) -> None:
    assert isinstance(is_migration_path(path), bool)
    assert isinstance(is_test_path(path), bool)
    assert ci_system(path) is None or isinstance(ci_system(path), str)


PIPELINE_FRAGMENTS = st.sampled_from(
    [
        "on:",
        "on: push",
        "  push:",
        "    branches: [main]",
        "    tags: [v*]",
        "  workflow_dispatch:",
        "jobs:",
        "  deploy:",
        "    environment: production",
        "    environment:",
        "      name: staging",
        "    continue-on-error: true",
        "  allow_failure: true",
        "      - run: pytest || true",
        "      - run: kubectl apply -f k8s",
        "      - name: Deploy",
        "  when: manual",
        "trigger: none",
        "schedules:",
        "kind: Application",
        "apiVersion: argoproj.io/v1alpha1",
        "    automated: {}",
        "stage('Deploy')",
        "input message: 'go?'",
        "- deployment: Web",
        "deployment: production",
        "# comment",
        "",
        "\t",
    ]
)
PIPELINES = st.one_of(
    st.text(max_size=300),
    st.lists(PIPELINE_FRAGMENTS | st.text(max_size=6), max_size=30).map("\n".join),
)
SYSTEMS = st.sampled_from(
    [
        "github-actions",
        "gitlab-ci",
        "azure-pipelines",
        "jenkins",
        "circleci",
        "bitbucket-pipelines",
        "argo-cd",
        "travis-ci",
    ]
)


@given(SYSTEMS, PIPELINES)
def test_pipeline_readers_never_crash(system: str, text: str) -> None:
    for automation in pipeline_automation(CiFile(system, "ci.yml"), text):
        assert automation.level in {"continuous-deployment", "continuous-delivery", "staging"}
        assert automation.evidence
    for finding in red_build_findings("ci.yml", text):
        assert finding.location is not None
        assert finding.location.line is not None


@given(TEXTS | PIPELINES)
def test_repository_scanners_never_crash(text: str) -> None:
    snap = snapshot_from_texts({"k8s/app.yaml": text, "src/app.py": text, "package.json": text})
    assert detect_deploy_strategy(snap).strategy in {
        None,
        "basic",
        "rolling",
        "blue-green",
        "canary",
    }
    for key, refs in flag_references(snap).items():
        assert key
        assert refs == sorted(refs)


def test_lint_is_fast_on_a_realistic_migration() -> None:
    statements = [
        "ALTER TABLE orders ADD COLUMN note TEXT;",
        "ALTER TABLE orders DROP COLUMN legacy;",
        "CREATE TABLE audit (id BIGSERIAL PRIMARY KEY, payload JSONB NOT NULL);",
        "UPDATE orders SET note = '' WHERE note IS NULL;",
    ]
    text = "\n".join(statements[i % len(statements)] for i in range(400))
    best = min(_timed(lambda: lint_migration("migrations/0042.sql", text)) for _ in range(5))
    assert best < 0.02


def _timed(fn: object) -> float:
    start = time.perf_counter()
    fn()  # type: ignore[operator]
    return time.perf_counter() - start


def test_lint_stays_linear_on_pathological_input() -> None:
    cases = [
        ("migrations/x.js", "exports.down = {" + "{" * 30 + "\n"),
        ("alembic/versions/y.py", "op.alter_column(" + "(" * 30 + "\n"),
        ("db/migrate/z.rb", "  def down\n    remove_column :a, :b\n"),
        ("migrations/a.sql", "ALTER TABLE t DROP COLUMN c, "),
        ("db/changelog/x.json", '"rollback": {'),
    ]
    for path, chunk in cases:
        text = chunk * 3000
        assert _timed(lambda p=path, t=text: lint_migration(p, t)) < 1.0, path
