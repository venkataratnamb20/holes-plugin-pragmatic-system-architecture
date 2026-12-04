"""``MSG-OUTBOX-NO-CLEANUP``: which housekeeping counts, and how sure a missing job is.

Book Step 4 (P6 housekeeping): a recurring job archives or deletes processed outbox and
inbox rows. Cleanup takes many forms (delete with an age predicate, TTL indexes, archive
tables, dropped partitions, pg_cron), and it often runs outside the repository: absence is
only asserted with medium confidence when the repository defines scheduled jobs at all.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from pragmatic_arch.analyzers.messaging import ANALYZER
from pragmatic_arch.core.config import parse_config
from pragmatic_arch.core.fs import snapshot, snapshot_from_texts
from pragmatic_arch.core.model import AnalyzerResult, Finding
from pragmatic_arch.core.registry import Context

CFG = parse_config({})
EXAMPLES = Path(__file__).resolve().parents[3] / "examples"


def _cleanup(files: Mapping[str, str], ctx: Context) -> list[Finding]:
    result: AnalyzerResult = ANALYZER(snapshot_from_texts(files), CFG, ctx)
    return [f for f in result.findings if f.rule_id == "MSG-OUTBOX-NO-CLEANUP"]


OUTBOX = "CREATE TABLE notifications.outbox (id int, sent_at text);\n"
MESSAGES = "CREATE TABLE outbox_messages (id int, created_at timestamptz);\n"
INBOX = "CREATE TABLE processed_messages (message_id text, processed_at timestamptz);\n"


@pytest.mark.parametrize(
    ("schema", "job"),
    [
        pytest.param(
            OUTBOX,
            'conn.execute("DELETE FROM notifications.outbox '
            "WHERE sent_at < date('now', '-30 days')\")",
            id="delete-with-age-predicate-and-schema",
        ),
        pytest.param(MESSAGES, 'db.execute("TRUNCATE TABLE outbox_messages")', id="truncate"),
        pytest.param(
            MESSAGES,
            'db.execute("INSERT INTO outbox_messages_archive SELECT * FROM outbox_messages")',
            id="archive-table",
        ),
        pytest.param(
            MESSAGES,
            "db.outbox_messages.createIndex({ createdAt: 1 }, { expireAfterSeconds: 604800 });",
            id="mongo-ttl-index",
        ),
        pytest.param(
            MESSAGES,
            "OutboxMessages.objects.filter(created_at__lt=cutoff).delete()",
            id="orm-delete-by-model-name",
        ),
        pytest.param(
            INBOX,
            "SELECT cron.schedule('purge-inbox', '0 3 * * *', $$DELETE FROM processed_messages "
            "WHERE processed_at < now() - interval '7 days'$$);",
            id="pg-cron",
        ),
        pytest.param(
            "CREATE TABLE outbox (\n  id bigint,\n  created_at timestamptz\n) "
            "PARTITION BY RANGE (created_at);\n",
            "",
            id="partitioned-table",
        ),
    ],
)
def test_cleanup_forms_are_recognised(schema: str, job: str, context: Context) -> None:
    files = {"db/0001.sql": schema}
    if job:
        files["app/housekeeping.py"] = job + "\n"
    assert _cleanup(files, context) == []


@pytest.mark.parametrize(
    "job",
    [
        'db.execute("DELETE FROM outbox_messages_errors WHERE created_at < now()")',
        'db.execute("INSERT INTO outbox_messages (id) VALUES (1)")',
    ],
    ids=["other-table", "insert-only"],
)
def test_statements_that_do_not_clean_the_table_are_not_cleanup(job: str, context: Context) -> None:
    files = {"db/0001.sql": MESSAGES, "app/jobs.py": job + "\n"}
    assert [f.key for f in _cleanup(files, context)] == ["outbox_messages"]


def test_without_scheduled_jobs_in_the_repository_the_gap_is_low_confidence(
    context: Context,
) -> None:
    (finding,) = _cleanup({"db/0001.sql": INBOX}, context)
    assert finding.confidence == "low"
    assert finding.message == (
        "The inbox table processed_messages has no archive or cleanup job in this repository, "
        "which defines no scheduled jobs; confirm that retention runs elsewhere (database "
        "scheduler, platform job) or add a daily cleanup."
    )


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("k8s/report.yaml", "apiVersion: batch/v1\nkind: CronJob\nspec:\n  schedule: '@daily'\n"),
        ("app/celery.py", "app.conf.beat_schedule = {'report': {'task': 'report'}}\n"),
        ("src/Jobs.java", '@Scheduled(cron = "0 0 1 * * *")\nvoid report() {}\n'),
        (".github/workflows/nightly.yml", "on:\n  schedule:\n    - cron: '0 1 * * *'\n"),
        ("src/jobs.ts", "cron.schedule('0 1 * * *', report);\n"),
        ("deploy/crontab", "0 1 * * * /app/report.sh\n"),
    ],
    ids=["k8s-cronjob", "celery-beat", "spring", "gh-schedule", "node-cron", "crontab-file"],
)
def test_scheduled_jobs_without_cleanup_make_the_gap_medium_confidence(
    path: str, text: str, context: Context
) -> None:
    (finding,) = _cleanup({"db/0001.sql": INBOX, path: text}, context)
    assert finding.confidence == "medium"
    assert finding.message == "The inbox table processed_messages has no archive or cleanup job."


@pytest.mark.parametrize("example", ["modmonolith-py", "distributed-monolith-ts"])
def test_example_tables_without_scheduler_are_only_low_confidence(
    example: str, context: Context
) -> None:
    root = EXAMPLES / example
    if not root.is_dir():  # pragma: no cover - examples ship with the repository
        pytest.skip("examples not available")
    result = ANALYZER(snapshot(root, git=None), CFG, context)
    gaps = [f for f in result.findings if f.rule_id == "MSG-OUTBOX-NO-CLEANUP"]
    assert gaps
    assert {f.confidence for f in gaps} == {"low"}


def test_every_uncleaned_table_is_reported_once_with_the_same_confidence(
    context: Context,
) -> None:
    files = {
        "db/0001.sql": MESSAGES + INBOX,
        "db/0002.sql": MESSAGES,
        "app/celery.py": "app.conf.beat_schedule = {}\n",
    }
    gaps = _cleanup(files, context)
    assert [(f.key, f.confidence) for f in gaps] == [
        ("outbox_messages", "medium"),
        ("processed_messages", "medium"),
    ]
