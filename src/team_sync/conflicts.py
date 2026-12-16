"""The Conflicts list: what two people set at once, and what a deletion met.

It only reports. Every copy has already settled on the same value; choosing the
other one is an ordinary edit through the task repository, so the next sync sends it
and every copy follows.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from src import tasks_repo as repo
from src.tasks import shared_rows
from src.tasks_repo import NotFound, RepoError, ValidationError
from src.team_sync import store, writes
from src.team_sync.materialise import DELETED
from src.team_sync.state import ORIGIN_NAMES, Members, load, shared_fields

MINE, THEIRS, LEAVE = "mine", "theirs", "leave"


class ChoiceRefused(RepoError):
    """The chosen value cannot be set here."""

    code = "choice_refused"
    http_status = 409


def _kind_of(conn: sqlite3.Connection, uid: str) -> str | None:
    return next((kind for kind in shared_rows.TABLES if shared_rows.find_by_uid(conn, kind, uid)), None)


def _task_of(conn: sqlite3.Connection, uid: str) -> dict[str, Any] | None:
    """The task a listed row is, or hangs on."""
    kind = _kind_of(conn, uid)
    row = shared_rows.find_by_uid(conn, kind, uid) if kind else None
    if row is None or kind == "person":
        return None
    if kind == "task":
        return row
    task = conn.execute("SELECT * FROM tasks WHERE id = ?", (row["task_id"],)).fetchone()
    return dict(task) if task else None


def _shown(conn: sqlite3.Connection, name: str, value: Any) -> Any:
    """A linked row's uid reads as its title or name."""
    kind = {"parent": "task", "person": "person"}.get(name)
    row = shared_rows.find_by_uid(conn, kind, str(value)) if kind and value else None
    return value if row is None else row["title"] if kind == "task" else row["name"]


def listing(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every open entry, oldest first. ``peer`` is the other copy's name."""
    out: list[dict[str, Any]] = []
    for r in conn.execute("SELECT * FROM sync_conflicts ORDER BY id").fetchall():
        task = _task_of(conn, r["uid"])
        out.append({
            "id": r["id"], "kind": r["kind"], "field": r["field"], "ts": r["ts"],
            "peer": str(r["peer"]).rpartition("-")[0],
            "task_id": task["id"] if task else None, "title": task["title"] if task else None,
            "mine": _shown(conn, r["field"], json.loads(r["mine"])),
            "theirs": _shown(conn, r["field"], json.loads(r["theirs"])),
        })
    return out


def resolve(conn: sqlite3.Connection, conflict_id: int, choice: str, members: Members) -> None:
    """Settle one entry as ``mine`` or ``theirs``, an edit when that is not the value already there,
    or ``leave`` the task as it is."""
    if choice not in (MINE, THEIRS, LEAVE):
        raise ValidationError(f"choice must be {MINE}, {THEIRS} or {LEAVE}")
    row = conn.execute("SELECT * FROM sync_conflicts WHERE id = ?", (conflict_id,)).fetchone()
    if row is None:
        raise NotFound(f"conflict {conflict_id} not found")
    uid, name = str(row["uid"]), str(row["field"])
    value = json.loads(row[choice]) if choice != LEAVE else None
    kind = _kind_of(conn, uid) if choice != LEAVE else None
    local = load(conn, kind, uid) if kind else None
    if kind is not None and local is not None:
        if row["kind"] == "delete":
            if value == DELETED:
                repo.delete_task(conn, int(local["id"]))
        elif shared_fields(kind, local, members)[name] != value:
            _set(conn, kind, local, name, value, members)
    with store.write(conn) as tx:
        tx.execute("DELETE FROM sync_conflicts WHERE id = ?", (conflict_id,))


def _set(conn: sqlite3.Connection, kind: str, local: sqlite3.Row, name: str, value: Any, members: Members) -> None:
    """The chosen value as a normal edit."""
    row_id = int(local["id"])
    try:
        column, stored = writes.column_value(conn, kind, name, value, members)
        if name in ORIGIN_NAMES:
            _name_maker(conn, kind, local, column, stored)
        elif kind == "task" and name != "done_at":
            repo.update_task(conn, row_id, **{column: stored})
        elif kind == "person":
            repo.update_person(conn, row_id, **{name: value})
        elif kind == "comment":
            repo.update_comment(conn, int(local["task_id"]), row_id, str(value))
        elif name == "label":
            repo.update_link(conn, int(local["task_id"]), row_id, label=value)
        else:
            shared_rows.update(conn, kind, row_id, {column: stored})
            conn.commit()
    except (RepoError, writes.NotHere) as exc:
        raise ChoiceRefused(f"that value cannot be set here: {exc}") from exc


def _name_maker(conn: sqlite3.Connection, kind: str, local: sqlite3.Row, column: str, stored: Any) -> None:
    """Who made a row, set as it is; a task logs it like any of its fields."""
    row_id = int(local["id"])
    shared_rows.update(conn, kind, row_id, {column: stored})
    if kind == "task":
        shared_rows.log(conn, row_id, None, column, local[column], stored)
    conn.commit()
    shared_rows.notify([row_id if kind == "task" else int(local["task_id"])])
