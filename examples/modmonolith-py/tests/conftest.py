from __future__ import annotations

import sqlite3
from collections.abc import Iterator

import pytest

from toolshed.app import Toolshed, create_app
from toolshed.shared import db
from toolshed.shared.events import EventBus


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    connection = db.connect()
    db.migrate(connection)
    yield connection
    connection.close()


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def app() -> Iterator[Toolshed]:
    toolshed = create_app()
    yield toolshed
    toolshed.conn.close()
