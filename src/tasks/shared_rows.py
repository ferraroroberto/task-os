"""The raw writes team sync makes on the four shared tables.

A shared value was already decided, with its side effects, in the copy that wrote
it: a rule that runs again here (a start date moving the due, a fresh ``done_at``)
would change it a second time. So these set columns as they are, log the change
under the person who made it, and leave the search triggers to follow. None of them
commits or notifies: the caller's transaction holds its own bookkeeping too, and it
calls :func:`notify` once that is committed.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from typing import Any

from src.tasks.schema import _log, _touched

#: The shared tables, by the kind name an event uses.
TABLES: dict[str, str] = {"person": "people", "task": "tasks", "comment": "comments", "link": "links"}
#: The columns a raw write may set, per kind.
_COLUMNS: dict[str, frozenset[str]] = {
    "person": frozenset({"uid", "name", "email"}),
    "task": frozenset({
        "uid", "title", "type", "status", "priority", "due", "starts", "recurrence", "recurrence_anchor",
        "recurrence_interval", "description", "folder_ref", "next_action", "code", "parent_id", "person_id",
        "owner", "done_at", "created_by", "created_at", "updated_at",
    }),
    "comment": frozenset({"uid", "task_id", "author", "ts", "body", "origin"}),
    "link": frozenset({"uid", "task_id", "url", "label", "kind"}),
}
#: Both directions of a restored task's blocks: the key holding the other ends, and its insert.
_RESTORE_BLOCKS: tuple[tuple[str, str], ...] = (
    ("blocker_id", "INSERT OR IGNORE INTO task_blocks(blocked_id, blocker_id) SELECT ?, id FROM tasks WHERE uid = ?"),
    ("blocked_id", "INSERT OR IGNORE INTO task_blocks(blocker_id, blocked_id) SELECT ?, id FROM tasks WHERE uid = ?"),
)


def _checked(kind: str, values: dict[str, Any]) -> list[str]:
    unknown = set(values) - _COLUMNS[kind]
    if unknown:
        raise ValueError(f"not a shared {kind} column: {', '.join(sorted(unknown))}")
    return list(values)


def find_by_uid(conn: sqlite3.Connection, kind: str, uid: str) -> dict[str, Any] | None:
    """The local row carrying ``uid``, or ``None``."""
    # security-exempt: the table comes from the fixed TABLES map; values are bound
    row = conn.execute(f"SELECT * FROM {TABLES[kind]} WHERE uid = ?", (uid,)).fetchone()
    return dict(row) if row is not None else None


def insert(conn: sqlite3.Connection, kind: str, values: dict[str, Any]) -> int:
    """Insert a row as it is."""
    columns = _checked(kind, values)
    cur = conn.execute(
        f"INSERT INTO {TABLES[kind]}({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
        [values[c] for c in columns],
    )
    assert cur.lastrowid is not None  # an INSERT always sets it
    return int(cur.lastrowid)


def update(conn: sqlite3.Connection, kind: str, row_id: int, values: dict[str, Any]) -> None:
    """Set columns as they are."""
    columns = _checked(kind, values)
    conn.execute(
        f"UPDATE {TABLES[kind]} SET {', '.join(f'{c} = ?' for c in columns)} WHERE id = ?",
        [*(values[c] for c in columns), row_id],
    )


def mark(conn: sqlite3.Connection, kind: str, row_id: int, field: str) -> None:
    """Note an edit for the next sync when no trigger is there to (the block is off)."""
    conn.execute(
        "INSERT OR IGNORE INTO sync_dirty(uid, field, kind, clock) SELECT uid, ?, ?,"
        " COALESCE((SELECT CAST(value AS INTEGER) FROM sync_meta WHERE key = 'clock'), 0)"
        f" FROM {TABLES[kind]} WHERE id = ? AND uid IS NOT NULL", (field, kind, row_id),
    )


def delete(conn: sqlite3.Connection, kind: str, row_id: int) -> None:
    """Delete one row; what hangs on it goes with it."""
    # security-exempt: the table comes from the fixed TABLES map; values are bound
    conn.execute(f"DELETE FROM {TABLES[kind]} WHERE id = ?", (row_id,))


def log(conn: sqlite3.Connection, task_id: int, actor: str | None, field: str, old: Any, new: Any) -> None:
    """One activity row, under whoever made the change in their own copy."""
    _log(conn, task_id, actor, field, old, new)


def put_back(conn: sqlite3.Connection, task_id: int, kept: dict[str, Any]) -> None:
    """Re-attach what hung on a deleted task and never travels: its activity, issue and blockers."""
    for a in kept.get("activity") or []:
        conn.execute(
            "INSERT INTO activity(task_id, ts, actor, field, old_value, new_value) VALUES (?,?,?,?,?,?)",
            (task_id, a["ts"], a["actor"], a["field"], a["old_value"], a["new_value"]),
        )
    for r in kept.get("issue_refs") or []:
        conn.execute(
            "INSERT OR IGNORE INTO issue_refs(task_id, provider, repo, number, state, url, last_synced)"
            " VALUES (?,?,?,?,?,?,?)",
            (task_id, r["provider"], r["repo"], r["number"], r["state"], r["url"], r["last_synced"]),
        )
    if kept.get("external_id"):
        conn.execute("UPDATE OR IGNORE tasks SET external_id = ? WHERE id = ?", (kept["external_id"], task_id))
    for other, insert in _RESTORE_BLOCKS:
        for uid in kept.get(other) or []:
            conn.execute(insert, (task_id, uid))


def notify(task_ids: Iterable[int]) -> None:
    """Tell the write listeners, after the commit."""
    _touched(*sorted(set(task_ids)))
