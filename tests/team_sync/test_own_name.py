"""A copy that joined a shared folder: who "you" are and the name the others know it by are one setting."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src import tasks_repo as repo
from src.core import db as dbmod
from src.settings import config as cfgmod
from src.settings.features import TEAM_SYNC
from tests.conftest import LOOPBACK, write_test_config
from tests.team_sync._copies import Copy

TOKEN = "owner-token-for-tests-only"
ANA_TOKEN = "ana-token-for-tests-only"
PHONE = ("100.64.0.9", 50000)
OTHER_FIRST = [{"id": "ben", "name": "Ben"}]
BOTH = [*OTHER_FIRST, {"id": "ana", "name": "Ana"}]


@pytest.fixture
def make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., TestClient]]:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "app" / "tasks.db"))
    clients: list[TestClient] = []

    def _make(
        people: list[dict[str, str]] | None, *, name: str = "", you: str = "", tokens: dict[str, str] | None = None,
    ) -> TestClient:
        path = write_test_config(tmp_path / "config.json")
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw |= {
            "people": people or [], "time": {}, "team": {}, "you": you, "features": {TEAM_SYNC: True},
            "auth": {"token": TOKEN, "people": {k: {"token": v} for k, v in (tokens or {}).items()}},
            "team_sync": {"folder": str(tmp_path / "share"), "name": name},
        }
        path.write_text(json.dumps(raw), encoding="utf-8")
        monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
        from app.webapp.server import create_app

        made = TestClient(create_app(), client=LOOPBACK)
        made.__enter__()
        clients.append(made)
        return made

    yield _make
    for made in clients:
        made.__exit__(None, None, None)


def _titles(client: TestClient, **params: str) -> list[str]:
    return sorted(t["title"] for t in client.get("/api/tasks", params=params).json()["items"])


def _mine(client: TestClient) -> list[str]:
    """What the mine view asks for: the tasks of whoever ``/api/me`` says this is."""
    return _titles(client, owner=client.get("/api/me").json()["id"])


def _stored(tmp_path: Path) -> dict[str, Any]:
    stored: dict[str, Any] = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    return stored


def _status(client: TestClient) -> tuple[str, Any]:
    status = client.get("/api/team-sync").json()
    return status["name"], status["mismatch"]


def test_a_joined_copy_shows_its_own_persons_tasks(tmp_path: Path, make_client: Callable[..., TestClient]) -> None:
    client = make_client(OTHER_FIRST)
    ben = Copy(tmp_path, tmp_path / "share", "Ben", [("ben", "Ben"), ("ana", "Ana")])
    try:
        repo.set_members(["ben", "ana"])
        ben.make("Report")
        ben.make("Garden", owner="ana")
        ben.sync()
        assert client.put("/api/team-sync", json={"name": "Ana"}).status_code == 200
        me = client.get("/api/me").json()
        assert (me["id"], me["name"], me["author"]) == ("ana", "Ana", "Ana")
        client.post("/api/tasks", json={"title": "Kitchen"})
        deadline = time.monotonic() + 15
        while len(_titles(client)) < 3 and time.monotonic() < deadline:
            client.post("/api/team-sync/run", json={})
        assert _titles(client) == ["Garden", "Kitchen", "Report"]
        assert _mine(client) == ["Garden", "Kitchen"]
    finally:
        ben.conn.close()


def test_the_pick_is_who_this_pc_and_the_owners_token_are(make_client: Callable[..., TestClient]) -> None:
    client = make_client(BOTH, you="ana")
    phone = TestClient(client.app, client=PHONE, headers={"Authorization": f"Bearer {TOKEN}"})
    for caller in (client, phone):
        assert caller.get("/api/me").json()["id"] == "ana"
    # It is still the install owner's credential: it may change who is a member.
    assert client.post("/api/members", json={"name": "Cleo"}).status_code == 201
    assert phone.post("/api/members", json={"name": "Dan"}).status_code == 201


def test_a_capture_is_this_copys_persons(make_client: Callable[..., TestClient]) -> None:
    client = make_client(BOTH, you="ana")
    conn = dbmod.connect()
    try:
        repo.capture_task(conn, external_id="email:one", title="Flagged mail", actor="capture")
    finally:
        conn.close()
    assert _titles(client, owner="ana") == _mine(client) == ["Flagged mail"]


def test_the_name_for_the_others_and_you_follow_each_other(
    tmp_path: Path, make_client: Callable[..., TestClient],
) -> None:
    client = make_client(BOTH, name="Ana", you="ana")
    assert client.put("/api/you", json={"id": "ben"}).status_code == 200
    assert _status(client) == ("Ben", None)
    client.put("/api/team-sync", json={"name": "ana"})
    assert client.get("/api/members").json()["you"] == "ana" and _status(client) == ("Ana", None)
    assert [p["id"] for p in _stored(tmp_path)["people"]] == ["ben", "ana"]


def test_a_stored_name_follows_a_rename(make_client: Callable[..., TestClient]) -> None:
    client = make_client(BOTH, name="Ana", you="ana")
    client.patch("/api/members/ana", json={"name": "Ana Example"})
    assert _status(client) == ("Ana Example", None)


def test_an_install_on_its_own_takes_the_name(tmp_path: Path, make_client: Callable[..., TestClient]) -> None:
    client = make_client(None)
    client.put("/api/team-sync", json={"name": "Ana"})
    assert _status(client) == ("Ana", None)
    assert client.get("/api/me").json()["people"] == [{"id": "me", "name": "Ana"}]
    assert _stored(tmp_path)["you"] == "me"


@pytest.mark.parametrize("you", ["", "ben"])
def test_two_settings_that_disagree_are_shown_and_left(
    tmp_path: Path, make_client: Callable[..., TestClient], you: str,
) -> None:
    client = make_client(OTHER_FIRST, name="Ana", you=you)
    client.put("/api/team-sync", json={"check_seconds": 60})
    assert _status(client) == ("Ana", {"shared": "Ana", "you": "Ben"})
    assert client.get("/api/me").json()["id"] == "ben"
    assert (_stored(tmp_path)["you"], _stored(tmp_path)["people"]) == (you, OTHER_FIRST)


@pytest.mark.parametrize(("pick", "member"), [("Ana", "ana"), ("Ben", "ben")])
def test_picking_either_name_settles_it(make_client: Callable[..., TestClient], pick: str, member: str) -> None:
    client = make_client(OTHER_FIRST, name="Ana")
    client.put("/api/team-sync", json={"name": pick})
    assert _status(client) == (pick, None)
    assert client.get("/api/members").json()["you"] == client.get("/api/me").json()["id"] == member


def test_a_new_member_needs_the_owner_and_a_valid_name(
    tmp_path: Path, make_client: Callable[..., TestClient],
) -> None:
    client = make_client(BOTH, you="ben", tokens={"ana": ANA_TOKEN})
    ana = TestClient(client.app, client=PHONE, headers={"Authorization": f"Bearer {ANA_TOKEN}"})
    assert ana.get("/api/me").json()["id"] == "ana"
    refused = ana.put("/api/team-sync", json={"name": "Nobody Yet"})
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "owner_only")
    assert client.put("/api/team-sync", json={"name": "bell\x07"}).status_code == 422
    assert _stored(tmp_path)["people"] == BOTH


def test_naming_this_copy_claims_no_task_of_the_others(tmp_path: Path) -> None:
    """A task nobody owns stays nobody's when the copy that reads it gets a name."""
    share = tmp_path / "share"
    ben, ana = Copy(tmp_path, share, "Ben"), Copy(tmp_path, share, "Ana")
    try:
        ben.make("Report")
        ben.sync()
        ana.sync()
        ana.conn.close()
        named = Copy(tmp_path, share, "Ana", [("me", "Ana")])
        try:
            for row in named.conn.execute("SELECT name FROM sqlite_master WHERE name GLOB 'sync_mark_*'").fetchall():
                named.conn.execute(f"DROP TRIGGER {row['name']}")
            named.conn.commit()  # as a switch off and on leaves it: the next sync compares every row
            assert named.sync().sent == 0
            ben.edit("Report", priority="high")
            ben.sync()
            named.sync()
            assert "owner" not in [a["field"] for a in repo.list_activity(named.conn, named.id_of("Report"))]
        finally:
            named.conn.close()
    finally:
        ben.conn.close()
