"""Settings → Available features → Shared folder: fully inert while off, live when on, gone again when off."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.no_window import NO_WINDOW
from src.settings import config as cfgmod
from src.settings.features import TEAM_SYNC, on_keys
from src.sharing.settings import TeamSyncConfig
from tests.conftest import LOOPBACK, REPO_ROOT, write_test_config
from tests.team_sync._copies import Copy

_LOCAL = "task-os-team-sync"


@pytest.fixture
def make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., TestClient]]:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "app" / "tasks.db"))
    monkeypatch.setattr("src.team_sync.service.DEBOUNCE_SECONDS", 0.05)
    clients: list[TestClient] = []

    def _make(*, on: bool = False, team_sync: dict | None = None, client: tuple[str, int] = LOOPBACK) -> TestClient:
        path = write_test_config(tmp_path / "config.json")
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["features"] = {TEAM_SYNC: True} if on else {}
        raw["team_sync"] = team_sync or {}
        path.write_text(json.dumps(raw), encoding="utf-8")
        monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
        from app.webapp.server import create_app

        made = TestClient(create_app(), client=client)
        made.__enter__()
        clients.append(made)
        return made

    yield _make
    for made in clients:
        made.__exit__(None, None, None)


def _threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name == _LOCAL]


def _triggers(client: TestClient) -> int:
    conn = dbmod.connect()
    try:
        return int(conn.execute(
            "SELECT COUNT(*) AS n FROM sqlite_master WHERE type = 'trigger' AND name GLOB 'sync_mark_*'"
        ).fetchone()["n"])
    finally:
        conn.close()


def _wait(check: Callable[[], bool], seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def _switch(client: TestClient, on: bool) -> None:
    assert client.put(f"/api/features/{TEAM_SYNC}", json={"enabled": on}).status_code == 200


def test_off_by_default_and_only_true_switches_it_on() -> None:
    assert TEAM_SYNC not in on_keys(None)
    assert TEAM_SYNC not in on_keys({TEAM_SYNC: "yes"})
    assert TEAM_SYNC in on_keys({TEAM_SYNC: True})
    assert TeamSyncConfig.from_raw({"check_seconds": 1}).check_seconds == 30
    assert TeamSyncConfig.from_raw("nonsense") == TeamSyncConfig()


def test_off_imports_nothing_of_it(tmp_path: Path) -> None:
    """A fresh process boots, serves and writes a task with no module of the package loaded."""
    config = write_test_config(tmp_path / "config.json")
    code = (
        "import sys\n"
        "from fastapi.testclient import TestClient\n"
        "from app.webapp.server import create_app\n"
        "with TestClient(create_app(), client=('127.0.0.1', 50000)) as c:\n"
        "    assert c.post('/api/tasks', json={'title': 'Kitchen'}).status_code == 201\n"
        "    assert c.get('/api/team-sync').status_code == 404\n"
        "loaded = [m for m in sys.modules if 'team_sync' in m and m != 'app.webapp.team_sync']\n"
        "assert loaded == [], loaded\n"
    )
    import os

    env = {
        **os.environ, dbmod.DB_PATH_ENV: str(tmp_path / "tasks.db"), cfgmod.CONFIG_PATH_ENV: str(config),
        "TASKOS_ISSUE_PROVIDER": "none", "PYTHONUTF8": "1",
    }
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]


def test_off_has_no_thread_no_route_and_no_trigger(make_client: Callable[..., TestClient]) -> None:
    client = make_client()
    client.post("/api/tasks", json={"title": "Kitchen"})
    assert _threads() == [] and _triggers(client) == 0
    for method, path in (("get", ""), ("post", "/run"), ("post", "/conflicts/1"), ("put", "")):
        assert getattr(client, method)(f"/api/team-sync{path}").status_code == 404
    conn = dbmod.connect()
    try:
        assert conn.execute("SELECT uid FROM tasks").fetchone()["uid"] is None
        for table in ("sync_rows", "sync_dirty", "sync_outbox", "sync_meta"):
            assert conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] == 0
    finally:
        conn.close()
    row = next(f for f in client.get("/api/features").json()["features"] if f["key"] == TEAM_SYNC)
    assert (row["enabled"], row["opt_in"], row["available"]) == (False, True, True)


def test_on_without_a_folder_says_so(make_client: Callable[..., TestClient]) -> None:
    client = make_client(on=True)
    row = next(f for f in client.get("/api/features").json()["features"] if f["key"] == TEAM_SYNC)
    assert row["enabled"] and not row["available"] and row["reason"] == "no shared folder set"
    status = client.get("/api/team-sync").json()
    assert status["state"] == "unknown" and status["unavailable"] == "no shared folder set"


def test_a_read_during_the_switch_waits_for_it(
    make_client: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The saved switch says on before the service exists: a list read then must not meet that gap."""
    from src.team_sync.service import TeamSyncService

    client = make_client()
    starting, release = threading.Event(), threading.Event()
    build = TeamSyncService.__init__

    def slow_build(self: TeamSyncService, *args: object, **kwargs: object) -> None:
        starting.set()
        assert release.wait(15)
        build(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(TeamSyncService, "__init__", slow_build)
    rows: list[dict] = []
    switch = threading.Thread(target=_switch, args=(client, True))
    read = threading.Thread(target=lambda: rows.extend(client.get("/api/features").json()["features"]))
    switch.start()
    assert starting.wait(15)
    read.start()
    read.join(0.5)  # long enough for a read that does not wait to have answered
    release.set()
    switch.join(15)
    read.join(15)
    row = next(f for f in rows if f["key"] == TEAM_SYNC)
    assert row["enabled"] and "unknown" not in row and row["reason"] == "no shared folder set"


def test_set_up_from_settings_sync_and_switch_off(tmp_path: Path, make_client: Callable[..., TestClient]) -> None:
    share = tmp_path / "share"
    ben = Copy(tmp_path, share, "Ben")
    try:
        client = make_client()
        client.post("/api/tasks", json={"title": "Kitchen"})
        _switch(client, True)
        assert client.put("/api/team-sync", json={"folder": "not/absolute"}).status_code == 422
        saved = client.put("/api/team-sync", json={"folder": str(share), "name": "Ana", "check_seconds": 60}).json()
        assert (saved["name"], saved["check_seconds"]) == ("Ana", 60)
        _wait(lambda: client.get("/api/team-sync").json()["state"] == "connected")
        assert _threads() == [_LOCAL] and _triggers(client) > 0
        ben.make("Garden")
        ben.sync()
        assert "Kitchen" in ben.titles()
        _wait(lambda: client.post("/api/team-sync/run", json={}).json()["changes"] >= 1)
        assert "Garden" in [t["title"] for t in client.get("/api/tasks").json()["items"]]

        _switch(client, False)
        assert _threads() == [] and _triggers(client) == 0
        assert client.get("/api/team-sync").status_code == 404
        _switch(client, True)
        _wait(lambda: client.get("/api/team-sync").json()["state"] == "connected")
        raw = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert raw["team_sync"]["folder"] == str(share)
    finally:
        ben.conn.close()


def test_a_conflict_is_settled_over_http(tmp_path: Path, make_client: Callable[..., TestClient]) -> None:
    share = tmp_path / "share"
    ben = Copy(tmp_path, share, "Ben")
    try:
        client = make_client(on=True, team_sync={"folder": str(share), "name": "Ana"})
        task = client.post("/api/tasks", json={"title": "Report"}).json()
        _wait(lambda: client.get("/api/team-sync").json()["pending"] == 0)
        ben.sync()
        client.patch(f"/api/tasks/{task['id']}", json={"priority": "low"})
        ben.edit("Report", priority="high")  # later, and before Ben reads: Ana's value always loses
        ben.sync()
        _wait(lambda: bool(client.post("/api/team-sync/run", json={}).json()["conflicts"]))
        listed = client.get("/api/team-sync").json()["conflicts"]
        assert listed[0]["title"] == "Report" and listed[0]["field"] == "priority"
        assert client.post(f"/api/team-sync/conflicts/{listed[0]['id']}", json={"choice": "other"}).status_code == 422
        after = client.post(f"/api/team-sync/conflicts/{listed[0]['id']}", json={"choice": "theirs"}).json()
        assert after["conflicts"] == []
        assert client.post("/api/team-sync/conflicts/999", json={"choice": "mine"}).status_code == 404
    finally:
        ben.conn.close()


def test_the_triggers_of_a_run_that_ended_go_when_the_block_is_off(
    tmp_path: Path, make_client: Callable[..., TestClient],
) -> None:
    on = make_client(on=True, team_sync={"folder": str(tmp_path), "name": "Ana"})
    _wait(lambda: _triggers(on) > 0)
    on.__exit__(None, None, None)
    off = make_client()
    assert _triggers(off) == 0
    on.__enter__()  # the fixture closes it once more


def test_the_settings_need_a_signed_in_caller(make_client: Callable[..., TestClient]) -> None:
    client = make_client(on=True, client=("100.64.0.9", 50000))
    assert client.get("/api/team-sync").status_code == 401


def test_another_copy_is_retired_over_http_and_this_one_never(
    tmp_path: Path, make_client: Callable[..., TestClient],
) -> None:
    share = tmp_path / "share"
    ben = Copy(tmp_path, share, "Ben")
    try:
        ben.sync()
        client = make_client(on=True, team_sync={"folder": str(share), "name": "Ana"})
        _wait(lambda: bool(client.post("/api/team-sync/run", json={}).json()["others"]))
        assert client.get("/api/team-sync").json()["others"][0]["retired"] is False
        conn = dbmod.connect()
        try:
            me = conn.execute("SELECT value FROM sync_meta WHERE key = 'peer'").fetchone()["value"]
        finally:
            conn.close()
        own = client.post(f"/api/team-sync/copies/{me}/retire", json={})
        assert own.status_code == 409 and own.json()["error"]["code"] == "own_copy"
        assert client.post("/api/team-sync/copies/nobody-1234/retire", json={}).status_code == 404
        after = client.post(f"/api/team-sync/copies/{ben.peer}/retire", json={})
        assert after.status_code == 200
        _wait(lambda: client.post("/api/team-sync/run", json={}).json()["others"][0]["retired"] is True)
        ben.make("Ben is back")
        ben.sync()
        _wait(lambda: client.post("/api/team-sync/run", json={}).json()["others"][0]["retired"] is False)
    finally:
        ben.conn.close()
