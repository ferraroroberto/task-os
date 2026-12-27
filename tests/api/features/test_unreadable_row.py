"""One block whose status cannot be read never takes the Available features list with it.

Its row says unknown and names the error class; every other row still answers, the
switch still works, and the traceback reaches the log once.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.settings import config as cfgmod
from src.settings.features import KEYS, PUBLISH_ADDRESS, TEAM_SYNC
from src.sharing.publisher import AddressPublisher
from src.team_sync.service import TeamSyncService
from tests.conftest import LOOPBACK, write_test_config

_LOGGER = "app.webapp.features"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A booted app with both opt-in blocks on and set up, each against a temp folder."""
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "app" / "tasks.db"))
    share = tmp_path / "share"
    share.mkdir()
    path = write_test_config(tmp_path / "config.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["features"] = {TEAM_SYNC: True, PUBLISH_ADDRESS: True}
    raw["team_sync"] = {"folder": str(share), "name": "Ana"}
    raw["network_sharing"] = {"host_ip_file": str(share / "host.txt")}
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=LOOPBACK) as made:
        # The boot's publish logs from its own thread; pytest's capture breaks if it writes mid-read.
        made.app.state.publisher.wait()
        yield made


def _rows(client: TestClient) -> dict[str, dict[str, Any]]:
    res = client.get("/api/features")
    assert res.status_code == 200, res.text
    return {r["key"]: r for r in res.json()["features"]}


def _raiser(error: Exception) -> Callable[..., Any]:
    def _raise(*_args: object, **_kwargs: object) -> Any:
        raise error

    return _raise


def _assert_unknown(row: dict[str, Any], error: str) -> None:
    assert row["enabled"] is True
    assert row["unknown"] is True and row["available"] is False
    assert row["reason"] == f"the status could not be read ({error})"
    assert "detail" not in row


@pytest.mark.parametrize(
    ("owner", "key"), [(TeamSyncService, TEAM_SYNC), (AddressPublisher, PUBLISH_ADDRESS)],
    ids=[TEAM_SYNC, PUBLISH_ADDRESS],
)
def test_a_row_that_cannot_be_read_is_unknown_and_the_rest_still_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, owner: type, key: str,
) -> None:
    before = _rows(client)
    monkeypatch.setattr(owner, "row_fields", _raiser(sqlite3.OperationalError("zz-folder-path")))

    after = _rows(client)

    assert tuple(after) == KEYS
    _assert_unknown(after[key], "OperationalError")
    assert "zz-folder-path" not in json.dumps(after)
    for other in set(KEYS) - {TEAM_SYNC, PUBLISH_ADDRESS}:
        assert after[other] == before[other]
    # The switch of the failing block still turns it off.
    res = client.put(f"/api/features/{key}", json={"enabled": False})
    assert res.status_code == 200, res.text
    assert _rows(client)[key]["enabled"] is False


def test_a_dependency_check_that_raises_is_unknown_too(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(client.app.state.ai, "status", _raiser(KeyError("model")))

    rows = _rows(client)

    _assert_unknown(rows["ai"], "KeyError")
    assert "unknown" not in rows["time"]


def test_the_traceback_is_logged_once_until_the_row_reads_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    def logged() -> list[logging.LogRecord]:
        return [r for r in caplog.records if r.name == _LOGGER and r.levelno >= logging.ERROR]

    caplog.set_level(logging.ERROR, logger=_LOGGER)
    broken = _raiser(ValueError("bad value"))
    with monkeypatch.context() as patched:
        patched.setattr(TeamSyncService, "row_fields", broken)
        _rows(client)
        _rows(client)
    assert len(logged()) == 1 and logged()[0].exc_info is not None

    assert "unknown" not in _rows(client)[TEAM_SYNC]
    monkeypatch.setattr(TeamSyncService, "row_fields", broken)
    _rows(client)
    assert len(logged()) == 2
