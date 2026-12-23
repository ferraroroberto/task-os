"""Settings → Team members, Names in the data: the counts, the reassignment and every way it refuses."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src import tasks_repo as repo
from src.core import db as dbmod
from src.core.db import connect, init_db
from src.markdown_mirror.backup import backup_before
from src.settings import config as cfgmod
from src.tasks import names
from tests.conftest import write_test_config

PEOPLE = [("p1", "Person 1"), ("p2", "Person 2")]
OLD = {"comments": 2, "created": 1, "owned": 0}


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    init_db(tmp_path / "tasks.db")
    conn = connect(tmp_path / "tasks.db")
    repo.set_members([pid for pid, _ in PEOPLE])
    _fill(conn)
    yield conn
    conn.close()
    repo.set_members(None)


def _fill(conn: sqlite3.Connection) -> None:
    """Two comments and a task by an old name, one comment by nobody, a task of a member."""
    kitchen = repo.create_task(conn, "Kitchen", actor="Old Name")["id"]
    garden = repo.create_task(conn, "Garden", actor="Person 2", owner="p2")["id"]
    repo.add_comment(conn, kitchen, "one", author="Old Name")
    repo.add_comment(conn, garden, "two", author="Old Name")
    repo.add_comment(conn, garden, "three", author="Person 2")
    conn.execute("UPDATE comments SET author = NULL WHERE body = 'three'")
    conn.commit()


def _dump(conn: sqlite3.Connection) -> list[str]:
    return [line for line in conn.iterdump() if "backups" not in line]


def _reassign(conn: sqlite3.Connection, tmp_path: Path, source: str = "Old Name", **over: Any) -> dict[str, int]:
    given: dict[str, Any] = {
        "confirm": "Person 1", "expected": OLD, "backup": lambda: backup_before(tmp_path / "tasks.db", "reassign"),
    } | over
    return repo.reassign_name(conn, PEOPLE, source, given.pop("target", "p1"), **given)[0]


def test_every_name_is_listed_with_what_it_holds(db: sqlite3.Connection) -> None:
    db.execute("INSERT INTO tasks(title, owner, created_by, created_at, updated_at) VALUES ('x', 'gone', '', 'a', 'a')")
    assert repo.name_inventory(db, PEOPLE) == [
        {"name": "", "member": None, "comments": 1, "created": 1, "owned": 0},
        {"name": "gone", "member": None, "comments": 0, "created": 0, "owned": 1},
        {"name": "Old Name", "member": None, "comments": 2, "created": 1, "owned": 0},
        {"name": "Person 1", "member": "p1", "comments": 0, "created": 0, "owned": 1},
        {"name": "Person 2", "member": "p2", "comments": 0, "created": 1, "owned": 1},
    ]


def test_a_reassignment_renames_the_same_rows_and_keeps_a_copy(
    db: sqlite3.Connection, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    before = [tuple(r) for r in db.execute("SELECT id, task_id, ts, body, origin FROM comments ORDER BY id")]
    touched: list[int] = []
    repo.add_write_listener(touched.extend)
    try:
        with caplog.at_level("INFO"):
            assert _reassign(db, tmp_path) == OLD
    finally:
        repo.remove_write_listener(touched.extend)
    assert [tuple(r) for r in db.execute("SELECT id, task_id, ts, body, origin FROM comments ORDER BY id")] == before
    assert [r["author"] for r in db.execute("SELECT author FROM comments ORDER BY id")] == ["Person 1", "Person 1", None]
    assert [r["created_by"] for r in db.execute("SELECT created_by FROM tasks ORDER BY id")] == ["Person 1", "Person 2"]
    assert "Old Name" not in {n["name"] for n in repo.name_inventory(db, PEOPLE)}
    assert touched == [1, 2]
    assert "'Old Name' reassigned to 'Person 1': 2 comment(s), 1 task(s) created, 0 owned" in caplog.text
    (copy,) = (tmp_path / "backups").glob("tasks-before-reassign-*.db")
    kept = connect(copy)
    assert {n["name"] for n in repo.name_inventory(kept, PEOPLE)} == {"", "Old Name", "Person 1", "Person 2"}
    kept.close()


def test_the_owners_tasks_go_with_their_name_those_with_no_owner_too(db: sqlite3.Connection, tmp_path: Path) -> None:
    assert _reassign(
        db, tmp_path, "Person 1", target="p2", confirm="Person 2", expected={"comments": 0, "created": 0, "owned": 1},
    )["owned"] == 1
    assert repo.get_task(db, 1)["owner"] == "p2"
    log = [(a["field"], a["old_value"], a["new_value"]) for a in repo.list_activity(db, 1) if a["field"] == "owner"]
    assert log == [("owner", "p1", "p2")]


@pytest.mark.parametrize(("over", "error"), [
    ({"confirm": ""}, repo.ValidationError),
    ({"confirm": "person 1"}, repo.ValidationError),
    ({"target": "nobody"}, repo.ValidationError),
    ({"source": "Person 1"}, repo.ValidationError),
    ({"source": "Unheard Of"}, repo.NotFound),
    ({"expected": {"comments": 1, "created": 1, "owned": 0}}, names.NamesChanged),
])
def test_a_refusal_changes_nothing_and_makes_no_copy(
    db: sqlite3.Connection, tmp_path: Path, over: dict[str, Any], error: type[Exception],
) -> None:
    before = _dump(db)
    with pytest.raises(error):
        _reassign(db, tmp_path, **over)
    assert _dump(db) == before and not db.in_transaction
    assert not (tmp_path / "backups").exists()


def test_a_failure_halfway_changes_nothing(
    db: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    before, real = _dump(db), names.shared_rows.update

    def fails_on_tasks(conn: sqlite3.Connection, kind: str, row_id: int, values: dict[str, Any]) -> None:
        if kind == "task":
            raise sqlite3.OperationalError("disk I/O error")
        real(conn, kind, row_id, values)

    monkeypatch.setattr(names.shared_rows, "update", fails_on_tasks)
    with pytest.raises(sqlite3.OperationalError):
        _reassign(db, tmp_path)
    assert _dump(db) == before and not db.in_transaction


def test_no_backup_no_change(db: sqlite3.Connection, tmp_path: Path) -> None:
    def full() -> Path:
        raise OSError("disk full")

    before = _dump(db)
    with pytest.raises(names.BackupFailed):
        _reassign(db, tmp_path, backup=full)
    assert _dump(db) == before and not db.in_transaction


def test_the_routes_list_and_reassign(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(write_test_config(tmp_path / "config.json")))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        tid = c.post("/api/tasks", json={"title": "Kitchen"}).json()["id"]
        c.post(f"/api/tasks/{tid}/comments", json={"body": "hi", "author": "Old Name"})
        found = {n["name"]: n for n in c.get("/api/members/names").json()["names"]}
        assert (found["Old Name"]["comments"], found["Old Name"]["member"]) == (1, None)
        body = {"source": "Old Name", "target": "p2", "confirm": "nope", "counts": {"comments": 1, "created": 0, "owned": 0}}
        assert c.post("/api/members/names/reassign", json=body).status_code == 422
        stale = {**body, "confirm": "Person 2", "counts": {"comments": 7, "created": 0, "owned": 0}}
        refused = c.post("/api/members/names/reassign", json=stale)
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "names_changed")
        done = c.post("/api/members/names/reassign", json={**body, "confirm": "Person 2"})
        assert done.status_code == 200 and done.json()["moved"] == body["counts"]
        assert (tmp_path / "backups" / done.json()["backup"]).is_file()
        assert c.get(f"/api/tasks/{tid}").json()["comments"][0]["author"] == "Person 2"


def test_only_the_owner_reassigns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    target = write_test_config(tmp_path / "config.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    raw["auth"] = {"token": "owner-token-0123456789", "people": {"p2": {"token": "p2-own-token-0123456789"}}}
    target.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(target))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("100.64.0.9", 50000)) as c:
        r = c.post(
            "/api/members/names/reassign", json={"source": "x", "target": "p2", "confirm": "Person 2"},
            headers={"Authorization": "Bearer p2-own-token-0123456789"},
        )
        assert (r.status_code, r.json()["error"]["code"]) == (403, "owner_only")
