"""Folder refs whose folder moved: the stored refs, the heal write and the "moved, pick" marks.

A folder ref lives in two places — ``tasks.folder_ref`` and ``links(kind=folder).url``
— and one folder can be both a task's folder and another task's link, so every rule
here is keyed on the ref, never on a row. Healing a ref rewrites every place it is
stored in one transaction; a ref folder-explorer could not follow to one folder is
marked in ``folder_checks`` (v26) with what it offered, and that row is the card's
mark until the ref is healed, picked or no longer stored anywhere. A mark is not
task content, so writing one notifies no write listener (the mirror and the shared
folder never see it).

A heal is identity, like :func:`src.tasks.related.rename_link_url`: the folder was
renamed on disk, nobody edited the task, so no activity row is written; the write
listeners still hear it (the mirror renders the folder).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from src.core.clock import now_iso
from src.tasks.schema import ValidationError, _touched, folder_marks

__all__ = [
    "PICK_ANSWERS", "clear_mark", "folder_marks", "heal_folder_ref", "mark_for_pick", "prune_marks",
    "stored_folder_refs", "tasks_storing",
]

#: The answers a mark records; ``found`` and ``moved`` never leave one.
PICK_ANSWERS = ("candidates", "gone")


def stored_folder_refs(conn: sqlite3.Connection) -> list[str]:
    """Every distinct folder ref a task or a folder link stores, web links left out."""
    rows = conn.execute(
        "SELECT folder_ref AS ref FROM tasks WHERE folder_ref IS NOT NULL AND trim(folder_ref) <> ''"
        " UNION SELECT url FROM links WHERE kind = 'folder'"
        " AND url NOT LIKE 'http://%' AND url NOT LIKE 'https://%' AND trim(url) <> ''"
        " ORDER BY 1"
    ).fetchall()
    return [str(r[0]) for r in rows]


def tasks_storing(conn: sqlite3.Connection, ref: str) -> list[int]:
    """The ids of the tasks whose folder or one of whose folder links is ``ref``."""
    rows = conn.execute(
        "SELECT id FROM tasks WHERE folder_ref = ?"
        " UNION SELECT task_id FROM links WHERE kind = 'folder' AND url = ? ORDER BY 1",
        (ref, ref),
    ).fetchall()
    return [int(r[0]) for r in rows]


def heal_folder_ref(conn: sqlite3.Connection, old_ref: str, new_ref: str) -> list[int]:
    """Point every task folder and folder link that stores ``old_ref`` at ``new_ref``.

    Returns the ids of the tasks it rewrote (empty when nothing stores the ref),
    and drops the ref's mark. One transaction, so a task folder and a link to the
    same folder never disagree.
    """
    old_ref, new_ref = (old_ref or "").strip(), (new_ref or "").strip()
    if not old_ref or not new_ref:
        raise ValidationError("a folder heal needs the old ref and the new one")
    if old_ref == new_ref:
        clear_mark(conn, old_ref)
        return []
    ids = tasks_storing(conn, old_ref)
    with conn:
        conn.execute("UPDATE tasks SET folder_ref = ? WHERE folder_ref = ?", (new_ref, old_ref))
        conn.execute("UPDATE links SET url = ? WHERE kind = 'folder' AND url = ?", (new_ref, old_ref))
        conn.execute("DELETE FROM folder_checks WHERE ref = ?", (old_ref,))
    if ids:
        _touched(*ids)
    return ids


def mark_for_pick(
    conn: sqlite3.Connection, ref: str, answer: str, candidates: list[dict[str, Any]], nearest_ref: str | None,
) -> None:
    """Record that ``ref`` needs its owner to pick the new folder (``candidates`` or ``gone``)."""
    if answer not in PICK_ANSWERS:
        raise ValidationError(f"a folder mark is one of {', '.join(PICK_ANSWERS)}, not {answer!r}")
    with conn:
        conn.execute(
            "INSERT INTO folder_checks(ref, answer, candidates, nearest_ref, checked_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(ref) DO UPDATE SET answer = excluded.answer, candidates = excluded.candidates,"
            " nearest_ref = excluded.nearest_ref, checked_at = excluded.checked_at",
            (ref, answer, json.dumps(candidates, ensure_ascii=False), nearest_ref, now_iso()),
        )


def clear_mark(conn: sqlite3.Connection, ref: str) -> None:
    """Drop ``ref``'s mark: its folder is where the ref says."""
    with conn:
        conn.execute("DELETE FROM folder_checks WHERE ref = ?", (ref,))


def prune_marks(conn: sqlite3.Connection) -> int:
    """Drop the marks of refs nothing stores any more (re-pointed by hand, task deleted); how many."""
    with conn:
        cur = conn.execute(
            "DELETE FROM folder_checks WHERE ref NOT IN (SELECT folder_ref FROM tasks WHERE folder_ref IS NOT NULL)"
            " AND ref NOT IN (SELECT url FROM links WHERE kind = 'folder')"
        )
    return cur.rowcount
