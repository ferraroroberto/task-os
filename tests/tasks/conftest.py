"""The domain-rule tests' fixtures: a fresh database, the seed over it, a pinned clock and the
owner's HTTP client over a named install."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import tasks_repo as repo
from src.core import db as dbmod
from src.settings import config as cfgmod
from tests.conftest import write_test_config
from tests.fixtures.seed import seed
from tests.tasks._support import (
    ANCHOR,
)


@pytest.fixture
def seeded(conn: sqlite3.Connection) -> dict:
    result = seed(conn, ANCHOR)
    return result["ids"]


@pytest.fixture
def frozen():
    """Pin the repo clock to the anchor date so 'today' is deterministic."""
    with repo.use_clock(lambda: datetime(2026, 8, 17, 9, 0, 0).astimezone()):
        yield


@pytest.fixture
def owner_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The app over a fresh database, as the loopback owner of an install named
    *Ada Example*: the owner's writes sign with that name, older ones with ``me``."""
    path = write_test_config(tmp_path / "config.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["your_name"] = "Ada Example"
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        yield c
