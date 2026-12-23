"""Settings → Team members: add, rename and remove members in the config file.

Hermetic: a temp copy of the sample config (members ``p1`` Person 1, the owner,
and ``p2`` Person 2, spelled in ``time.people``) and a temp database.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.settings import config as cfgmod
from tests.conftest import write_test_config

LOOPBACK = ("127.0.0.1", 50000)
P2_TOKEN = "p2-own-token-0123456789"


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = write_test_config(tmp_path / "config.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    raw["auth"] = {"token": "owner-token-0123456789", "password_hash": "", "people": {"p2": {"token": P2_TOKEN}}}
    target.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(target))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    return target


def _client() -> TestClient:
    from app.webapp.server import create_app

    return TestClient(create_app(), client=LOOPBACK)


def _stored(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _names(body: dict) -> list[tuple[str, str]]:
    return [(m["id"], m["name"]) for m in body["members"]]


def test_add_and_rename_persist_and_keep_the_id(path: Path) -> None:
    with _client() as c:
        added = c.post("/api/members", json={"name": "  Ada   Example "})
        assert added.status_code == 201
        assert added.json()["added"] == {"id": "ada-example", "name": "Ada Example"}
        renamed = c.patch("/api/members/ada-example", json={"name": "Ada Lovelace"})
        assert renamed.status_code == 200
        assert _names(renamed.json())[-1] == ("ada-example", "Ada Lovelace")
        # the person filter and owner chips read /api/me's people
        assert c.get("/api/me").json()["people"][-1] == {"id": "ada-example", "name": "Ada Lovelace"}
        # a task can name the new member at once
        tid = c.post("/api/tasks", json={"title": "Water the plants", "owner": "ada-example"}).json()["id"]
        assert c.get(f"/api/tasks/{tid}").json()["owner"] == "ada-example"
    stored = _stored(path)
    assert stored["people"] == [
        {"id": "p1", "name": "Person 1"}, {"id": "p2", "name": "Person 2"},
        {"id": "ada-example", "name": "Ada Lovelace"},
    ]
    assert "people" not in stored["time"]
    assert [p.id for p in cfgmod.load_config(path).time.people] == ["p1", "p2", "ada-example"]


def test_renaming_you_changes_the_author_and_keeps_written_history(path: Path) -> None:
    with _client() as c:
        c.put("/api/you", json={"id": "p2"})
        tid = c.post("/api/tasks", json={"title": "Water the plants"}).json()["id"]
        c.post(f"/api/tasks/{tid}/comments", json={"body": "before"})
        assert c.patch("/api/members/p2", json={"name": "Sam Rivera"}).json()["author"] == "Sam Rivera"
        c.post(f"/api/tasks/{tid}/comments", json={"body": "after"})
        authors = [(x["body"], x["author"]) for x in c.get(f"/api/tasks/{tid}").json()["comments"]]
    assert sorted(authors) == [("after", "Sam Rivera"), ("before", "Person 2")]


@pytest.mark.parametrize(("name", "code", "status"), [
    ("person 2", "name_taken", 409), ("   ", "validation_error", 422),
    ("x" * 81, "validation_error", 422), ("bell\x07", "validation_error", 422),
])
def test_a_bad_name_is_refused_and_nothing_is_written(path: Path, name: str, code: str, status: int) -> None:
    before = path.read_text(encoding="utf-8")
    with _client() as c:
        r = c.post("/api/members", json={"name": name})
        assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    assert path.read_text(encoding="utf-8") == before


def test_the_owner_cannot_be_removed(path: Path) -> None:
    with _client() as c:
        r = c.delete("/api/members/p1")
        assert (r.status_code, r.json()["error"]["code"]) == (409, "owner_required")


def test_removing_a_member_with_tasks_asks_then_moves_them_and_deletes_none(path: Path) -> None:
    with _client() as c:
        ids = [c.post("/api/tasks", json={"title": f"Task {n}", "owner": "p2"}).json()["id"] for n in range(3)]
        c.patch(f"/api/tasks/{ids[0]}", json={"status": "done"})
        assert c.get("/api/members").json()["members"][1]["tasks"] == {"open": 2, "all": 3}
        asked = c.delete("/api/members/p2")
        assert (asked.status_code, asked.json()["error"]["code"]) == (409, "member_has_tasks")
        assert asked.json()["error"]["detail"]["tasks"] == {"open": 2, "all": 3}
        assert c.delete("/api/members/p2?reassign_to=p2").status_code == 422
        removed = c.delete("/api/members/p2?reassign_to=p1")
        assert removed.status_code == 200
        assert _names(removed.json()) == [("p1", "Person 1")]
        owners = [c.get(f"/api/tasks/{i}").json()["owner"] for i in ids]
    assert owners == ["p1", "p1", "p1"]
    assert [p["id"] for p in _stored(path)["people"]] == ["p1"]


def test_removing_a_member_signs_them_out(path: Path) -> None:
    hdr = {"Authorization": f"Bearer {P2_TOKEN}"}
    with _client() as c:
        phone = TestClient(c.app, client=("100.64.0.9", 1))
        assert phone.get("/api/me", headers=hdr).json()["id"] == "p2"
        assert c.delete("/api/members/p2").status_code == 200
        assert phone.get("/api/me", headers=hdr).status_code == 401


def test_only_the_owner_changes_who_is_a_member(path: Path) -> None:
    before = path.read_text(encoding="utf-8")
    with _client() as c:
        hdr = {"Authorization": f"Bearer {P2_TOKEN}"}
        r = c.post("/api/members", json={"name": "Mallory"}, headers=hdr)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "owner_only")
        assert c.delete("/api/members/p2", headers=hdr).status_code == 403
    assert path.read_text(encoding="utf-8") == before
