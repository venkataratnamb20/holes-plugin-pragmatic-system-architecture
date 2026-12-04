"""No network, ever (SPEC-v1.1 §F, R4 §5): import ban plus a socket-blocking run."""

from __future__ import annotations

import ast
import io
import json
import shutil
import socket
from pathlib import Path

import pytest
from pa_plugin_helpers import EXAMPLES, NOW, PACKAGE

from pragmatic_arch.cli import main

NETWORK_MODULES = frozenset(
    {
        "socket",
        "ssl",
        "http.client",
        "http.server",
        "urllib.request",
        "urllib3",
        "requests",
        "httpx",
        "aiohttp",
        "ftplib",
        "smtplib",
        "poplib",
        "imaplib",
        "telnetlib",
        "xmlrpc.client",
        "xmlrpc.server",
        "socketserver",
        "websocket",
        "websockets",
    }
)


def _imported(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def test_package_imports_no_network_module() -> None:
    bad = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        hits = {
            n
            for n in _imported(path)
            if any(n == m or n.startswith(m + ".") for m in NETWORK_MODULES)
        }
        if hits:
            bad[path.relative_to(PACKAGE).as_posix()] = sorted(hits)
    assert not bad, bad


class NetworkAttemptError(AssertionError):
    pass


@pytest.fixture
def no_sockets(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    attempts: list[str] = []

    def refuse(*args: object, **kwargs: object) -> None:
        attempts.append(repr(args)[:200])
        raise NetworkAttemptError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return attempts


@pytest.mark.parametrize("project", ["distributed-monolith-ts", "legacy-bbom-py"])
def test_review_runs_with_sockets_blocked(
    project: str, tmp_path: Path, private_data: Path, no_sockets: list[str]
) -> None:
    root = tmp_path / project
    shutil.copytree(EXAMPLES / project, root)
    out = io.StringIO()
    status = main(
        ["review", "--format", "json", "--path", str(root), "--now", NOW],
        stdout=out,
        stderr=io.StringIO(),
    )
    assert status == 0
    assert json.loads(out.getvalue())["command"] == "review"
    assert no_sockets == []
