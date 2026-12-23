"""Settings > Data structure: ``GET /api/schema`` over the app's own two databases.

The reader itself (``src/schema_routes.py``) is vendored and proven where it is
published; this holds the app's wiring: which files are shown, behind which gate,
that opening them writes nothing beside them and sends no row, and that a read
which meets a closing connection is tried again.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.settings import config as cfgmod
from tests.conftest import LOOPBACK, write_test_config

PHONE = ("100.101.102.103", 50000)  # a tailnet client
ROW_VALUE = "a-value-only-a-row-holds"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(data / "tasks.db"))
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(write_test_config(tmp_path / "config.json")))
    from app.webapp.server import create_app

    return create_app()


def test_the_apps_databases_are_listed_with_no_row_and_no_new_file(app, tmp_path: Path) -> None:
    data = tmp_path / "data"
    dbmod.init_db()
    conn = dbmod.connect()
    try:
        with conn:
            conn.execute("INSERT INTO settings (key, value) VALUES ('probe', ?)", (ROW_VALUE,))
    finally:
        conn.close()
    # Both are closed WAL files here, the case where a plain read-only open
    # would write -wal and -shm beside them. The usage log does not exist yet.
    before = {path.name: path.read_bytes() for path in data.iterdir()}
    assert list(before) == ["tasks.db"]
    # No lifespan: nothing but the request itself touches the files.
    reply = TestClient(app, client=LOOPBACK).get("/api/schema")
    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    tasks, usage = reply.json()["databases"]
    assert (tasks["id"], tasks["label"], tasks["state"]) == ("tasks", "Tasks", "ok")
    assert {"tasks", "comments", "settings"} <= {table["name"] for table in tasks["tables"]}
    assert ("comments", "tasks") in {(link["from"], link["to"]) for link in tasks["links"]}
    assert (usage["label"], usage["state"], usage["reason"], usage["tables"]) == ("Usage log", "unknown", "missing", None)
    assert ROW_VALUE not in reply.text and tmp_path.name not in reply.text
    assert {path.name: path.read_bytes() for path in data.iterdir()} == before


def test_a_database_caught_mid_close_is_read_again(app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.webapp.routers.admin import data_structure

    dbmod.init_db()
    # A write-ahead log without its index: the instant a last close leaves.
    log = tmp_path / "data" / "tasks.db-wal"
    log.touch()
    client = TestClient(app, client=LOOPBACK)
    # It stays: that is a database needing recovery, and it is said to be one.
    monkeypatch.setattr(data_structure.time, "sleep", lambda _seconds: None)
    stuck = client.get("/api/schema").json()["databases"][0]
    assert (stuck["state"], stuck["reason"]) == ("unknown", "needs-recovery")
    # It goes during the pause, as the closing connection finishes.
    monkeypatch.setattr(data_structure.time, "sleep", lambda _seconds: log.unlink(missing_ok=True))
    assert client.get("/api/schema").json()["databases"][0]["state"] == "ok"


def test_the_structure_sits_behind_the_gate(app) -> None:
    assert TestClient(app, client=PHONE).get("/api/schema").status_code == 401
