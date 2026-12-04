"""Integration tests: the security analyzer through the CLI on real on-disk repositories.

Secrets are assembled from fragments at test time (never written to the repo as literals).
"""

from __future__ import annotations

import io
import json
import time
from collections.abc import Callable
from pathlib import Path

from pragmatic_arch import cli
from pragmatic_arch.analyzers.security import scan_text

SECRET = "Wh1sk" + "ers&Paws2019!"
KEY_ID = "AK" + "IA" + "Q7RM2ZK4VX9TN3BH"

APP = (
    "import sqlite3\n"
    "from flask import Flask, request\n\n"
    "app = Flask(__name__)\n"
    "TABLE = 'members'\n\n\n"
    "@app.route('/members')\n"
    "def members():\n"
    "    db = sqlite3.connect('app.db')\n"
    "    name = request.args.get('name')\n"
    "    db.execute(f\"SELECT * FROM {TABLE} WHERE name = '{name}'\")\n"
    '    return db.execute(f"SELECT count(*) FROM {TABLE}").fetchone()\n\n\n'
    "if __name__ == '__main__':\n"
    "    app.run(debug=True)\n"
)


def _scan(root: Path) -> tuple[list[tuple[str, str]], str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--format", "json", "scan", "security", "--path", str(root)],
        stdout=out,
        stderr=err,
        modules=("pragmatic_arch.review",),
    )
    assert code == 0, err.getvalue()
    result = json.loads(out.getvalue())["result"]
    found = sorted(
        (f["rule_id"], f["location"]["path"] if f["location"] else "")
        for entry in result["results"]
        for f in entry["findings"]
    )
    return found, out.getvalue()


def test_scan_reports_code_config_and_git_posture(git_repo: Callable[..., Path]) -> None:
    root = git_repo(
        {
            "app.py": APP,
            "settings.py": f'AWS_ACCESS_KEY_ID = "{KEY_ID}"\n',
            ".env": f"DB_PASSWORD={SECRET}\n",
            "requirements.txt": "flask\n",
            "Dockerfile": "FROM python:3.12-slim\nCOPY . /app\nCMD python /app/app.py\n",
        }
    )
    found, raw = _scan(root)
    rule_ids = {rule for rule, _ in found}
    assert ("SEC-SQLI-001", "app.py") in found
    assert ("SEC-INFRA-010", "app.py") in found
    assert ("SEC-SECRET-002", "settings.py") in found
    assert ("SEC-SECRET-014", ".env") in found  # tracked by git
    assert sum(rule == "SEC-SQLI-001" for rule, _ in found) == 1  # constant table name
    assert {"SEC-SUPPLY-010", "SEC-INFRA-015"} & rule_ids
    assert SECRET[3:-3] not in raw
    assert KEY_ID[6:] not in raw


def test_untracked_and_ignored_env_is_not_reported(git_repo: Callable[..., Path]) -> None:
    root = git_repo({"app.py": "print('hi')\n", ".gitignore": ".env\n"})
    (root / ".env").write_text(f"DB_PASSWORD={SECRET}\n", encoding="utf-8")
    found, _ = _scan(root)
    assert not [f for f in found if f[0] in {"SEC-SECRET-014", "SEC-SECRET-015"}]


def test_hook_scan_of_a_large_realistic_module_is_fast() -> None:
    unit = APP.replace("def members", "def members_{n}").replace("'/members'", "'/m/{n}'")
    text = "".join(unit.replace("{n}", str(n)) for n in range(200_000 // len(unit) + 1))
    text = text[:200_000]
    text = text[: text.rfind("\n") + 1]
    scan_text("app.py", text)  # warm the rule plans
    started = time.perf_counter()
    findings = scan_text("app.py", text)
    elapsed = time.perf_counter() - started
    assert findings
    assert elapsed < 0.5, elapsed  # budget 100 ms un-instrumented; slack for coverage/CI
