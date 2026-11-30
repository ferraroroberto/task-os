"""Shared values written as they are, through the raw writes of ``src/tasks/shared_rows``.

A value that means nothing in this copy (a member it does not list, a parent that
has not arrived) raises :class:`NotHere`: the caller holds it, so it is neither lost
nor taken for a local edit.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from src.tasks import shared_rows
from src.team_sync.state import COLUMN, FIELDS, Members


class NotHere(Exception):
    """The shared value has no equivalent in this copy."""


def _linked(conn: sqlite3.Connection, kind: str, uid: Any) -> int:
    row = shared_rows.find_by_uid(conn, kind, str(uid))
    if row is None:
        raise NotHere(f"the {kind} has not arrived")
    return int(row["id"])


def column_value(conn: sqlite3.Connection, kind: str, name: str, value: Any, members: Members) -> tuple[str, Any]:
    """The column and the value a shared field is stored as, or :class:`NotHere`."""
    if kind != "task" or value is None:
        return COLUMN.get(name, name) if kind == "task" else name, value
    if name == "type" and value == "coding":
        raise NotHere("the issue behind a coding task stays in its own copy")
    if name == "parent":
        return COLUMN[name], _linked(conn, "task", value)
    if name == "person":
        return COLUMN[name], _linked(conn, "person", value)
    if name == "owner":
        member = members.id_of(str(value))
        if member is None:
            raise NotHere("the owner is not a member of this install")
        return name, member
    return name, value


def write_field(
    conn: sqlite3.Connection, kind: str, row_id: int, name: str, value: Any, members: Members, *, updated_at: str = "",
) -> None:
    """Set one shared field of a local row."""
    column, local = column_value(conn, kind, name, value, members)
    values = {column: local}
    if kind == "task" and updated_at:
        values["updated_at"] = updated_at
    shared_rows.update(conn, kind, row_id, values)


def create(
    conn: sqlite3.Connection, kind: str, uid: str, task_uid: str | None,
    data: dict[str, Any], info: dict[str, Any], members: Members, *, ts: str,
) -> int:
    """Make the local row of a shared one; a field with no local equivalent keeps its default."""
    values: dict[str, Any] = {"uid": uid}
    for name in FIELDS[kind]:
        try:
            column, local = column_value(conn, kind, name, data.get(name), members)
        except NotHere:
            continue
        values[column] = local
    if kind == "task":
        at = info.get("at") or ts
        values |= {"created_by": info.get("by"), "created_at": at, "updated_at": ts or at}
    elif kind == "comment":
        values |= {
            "task_id": _linked(conn, "task", task_uid), "author": info.get("author"), "ts": info.get("ts") or ts,
            "origin": "sync",
        }
    elif kind == "link":
        values["task_id"] = _linked(conn, "task", task_uid)
    return shared_rows.insert(conn, kind, values)
