"""The names in the data: who made the comments and tasks and whose the tasks are.

A comment and a task keep the name they were written with, so a database grows names
nobody uses any more. :func:`name_inventory` lists every one with what it holds;
:func:`reassign_name` hands all of one to a member, as edits to the rows that are there.
A link carries no name, and the activity log keeps what it says: it records the past.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from src.tasks import shared_rows
from src.tasks.schema import NotFound, RepoError, ValidationError, now_iso

logger = logging.getLogger(__name__)

#: What a name can hold, as the counts name it.
COUNTS = ("comments", "created", "owned")
_QUERIES = {
    "comments": "SELECT id, task_id, author AS who FROM comments ORDER BY id",
    "created": "SELECT id, id AS task_id, created_by AS who FROM tasks ORDER BY id",
    "owned": "SELECT id, id AS task_id, owner AS who FROM tasks ORDER BY id",
}
Members = Sequence[tuple[str, str]]


class NamesChanged(RepoError):
    """The name holds something else than what was confirmed."""

    code = "names_changed"
    http_status = 409


class BackupFailed(RepoError):
    """Nothing is rewritten without a copy to go back to."""

    code = "backup_failed"
    http_status = 500


def _owner_name(owner: str | None, people: Members) -> str:
    """The name a task's owner reads as: none set is the install owner, the first member."""
    wanted = owner or people[0][0]
    return next((name for pid, name in people if pid == wanted), wanted)


def _found(conn: sqlite3.Connection, people: Members) -> dict[str, dict[str, list[sqlite3.Row]]]:
    """Every name with its rows, per kind; ``""`` is no name at all."""
    out: dict[str, dict[str, list[sqlite3.Row]]] = {}
    for kind, sql in _QUERIES.items():
        for row in conn.execute(sql).fetchall():
            name = _owner_name(row["who"], people) if kind == "owned" else (row["who"] or "")
            out.setdefault(name, {k: [] for k in COUNTS})[kind].append(row)
    return out


def _counts(rows: dict[str, list[sqlite3.Row]]) -> dict[str, int]:
    return {kind: len(rows[kind]) for kind in COUNTS}


def name_inventory(conn: sqlite3.Connection, people: Members) -> list[dict[str, Any]]:
    """Every name in the data: ``{name, member, comments, created, owned}``.

    ``member`` is the id of the member with exactly that name, else ``None``; names
    nobody has come first. ``people`` are the members as ``(id, name)``, the owner first.
    """
    ids = {name: pid for pid, name in people}
    out = [{"name": name, "member": ids.get(name), **_counts(rows)} for name, rows in _found(conn, people).items()]
    return sorted(out, key=lambda n: (n["member"] is not None, str(n["name"]).casefold(), n["name"]))


def reassign_name(
    conn: sqlite3.Connection, people: Members, source: str, target_id: str, *,
    confirm: str, expected: dict[str, int], backup: Callable[[], Path], actor: str | None = None,
) -> tuple[dict[str, int], Path]:
    """Hand everything under the name ``source`` to the member ``target_id``.

    ``confirm`` is the member's name as typed and ``expected`` the counts it was typed
    for. The write lock is taken first, so what is counted, what ``backup`` copies and
    what changes are the same rows; a refusal or a failure changes nothing.

    :returns: how many rows of each kind changed, and the backup.
    """
    target = next((name for pid, name in people if pid == target_id), None)
    if target is None:
        raise ValidationError("the target must be a member")
    if source == target:
        raise ValidationError(f"everything under {source} is already theirs")
    if confirm.strip() != target:
        raise ValidationError(f"type {target} to confirm")
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = _found(conn, people).get(source)
        if rows is None:
            raise NotFound("nothing is under that name")
        counts = _counts(rows)
        if counts != expected:
            raise NamesChanged("what that name holds changed meanwhile: look again before confirming")
        try:
            saved = backup()
        except (OSError, sqlite3.Error) as exc:
            logger.exception("❌ names: no backup could be made; nothing was changed")
            raise BackupFailed("no backup could be made, so nothing was changed") from exc
        _rewrite(conn, rows, people, target_id, target, actor)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    logger.info(
        "✅ names: %r reassigned to %r: %d comment(s), %d task(s) created, %d owned; backup %s",
        source, target, counts["comments"], counts["created"], counts["owned"], saved.name,
    )
    shared_rows.notify(int(r["task_id"]) for kind in COUNTS for r in rows[kind])
    return counts, saved


def _rewrite(
    conn: sqlite3.Connection, rows: dict[str, list[sqlite3.Row]], people: Members,
    target_id: str, target: str, actor: str | None,
) -> None:
    """Set the name on every row as an edit a shared folder sends; a task logs its own."""
    for row in rows["comments"]:
        shared_rows.update(conn, "comment", row["id"], {"author": target})
        shared_rows.mark(conn, "comment", row["id"], "author")
    for row in rows["created"]:
        shared_rows.update(conn, "task", row["id"], {"created_by": target})
        shared_rows.mark(conn, "task", row["id"], "created_by")
        shared_rows.log(conn, row["id"], actor, "created_by", row["who"], target)
    for row in rows["owned"]:
        shared_rows.update(conn, "task", row["id"], {"owner": target_id, "updated_at": now_iso()})
        shared_rows.log(conn, row["id"], actor, "owner", row["who"] or people[0][0], target_id)
