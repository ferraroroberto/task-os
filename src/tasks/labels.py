"""Labels — the owner's own tags, several per task.

A label is independent of dates and status: nothing here sets or clears a due
date, and closing a task keeps its labels. The rules:

- a name is unique ignoring case; renaming onto another label's name **merges**
  the two (the renamed label's tasks move onto the other one, then it goes);
- ``position`` is the hand-set order every surface lists labels in;
- a colour is one of the fixed palette's eight hue names;
- a task's labels change through :func:`set_task_labels`, which writes one
  ``labels`` activity row (old → new names) and bumps ``updated_at``, like any
  field edit;
- the label-wide writes — :func:`delete_label`, :func:`clear_label` — log the
  removal on every task they touch but leave ``updated_at`` alone: they are
  housekeeping on the label, not an edit of the task. Each returns the task ids
  it removed the label from, which is what an Undo hands back to
  :func:`restore_label`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from typing import Any

from src.core.clock import now_iso
from src.core.schema import CLOSED_SQL
from src.tasks.schema import NotFound, ValidationError, _log, _require_task, _touched

#: The fixed palette, in the order the colour menu shows it.
LABEL_COLOURS = ("blue", "green", "amber", "red", "purple", "teal", "pink", "grey")

#: A name longer than this cannot fit a chip anywhere it is drawn.
MAX_NAME = 40


def _clean_name(name: Any) -> str:
    text = " ".join(str(name or "").split())
    if not text:
        raise ValidationError("a label needs a name")
    if len(text) > MAX_NAME:
        raise ValidationError(f"a label name is at most {MAX_NAME} characters")
    return text


def _clean_colour(colour: Any) -> str:
    if colour not in LABEL_COLOURS:
        raise ValidationError(f"colour must be one of {', '.join(LABEL_COLOURS)} (got {colour!r})")
    return str(colour)


def _require_label(conn: sqlite3.Connection, label_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM labels WHERE id = ?", (label_id,)).fetchone()
    if row is None:
        raise NotFound(f"label {label_id} not found")
    return dict(row)


def _by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM labels WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
    return dict(row) if row else None


def _names(conn: sqlite3.Connection, ids: Iterable[int]) -> str:
    ids = list(ids)
    if not ids:
        return ""
    rows = conn.execute(
        f"SELECT name FROM labels WHERE id IN ({', '.join('?' * len(ids))}) ORDER BY position, id", ids
    ).fetchall()
    return ", ".join(r["name"] for r in rows)


def _task_label_ids(conn: sqlite3.Connection, task_id: int) -> list[int]:
    return [
        int(r["label_id"])
        for r in conn.execute(
            "SELECT tl.label_id FROM task_labels tl JOIN labels l ON l.id = tl.label_id"
            " WHERE tl.task_id = ? ORDER BY l.position, l.id",
            (task_id,),
        ).fetchall()
    ]


def list_labels(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every label in the owner's order, with its open and closed task counts."""
    rows = conn.execute(
        "SELECT l.id, l.name, l.colour, l.position,"
        f" COUNT(t.id) FILTER (WHERE t.status NOT IN ({CLOSED_SQL})) AS open,"
        f" COUNT(t.id) FILTER (WHERE t.status IN ({CLOSED_SQL})) AS closed"
        " FROM labels l LEFT JOIN task_labels tl ON tl.label_id = l.id LEFT JOIN tasks t ON t.id = tl.task_id"
        " GROUP BY l.id ORDER BY l.position, l.id"
    ).fetchall()
    return [dict(r) for r in rows]


def get_label(conn: sqlite3.Connection, label_id: int) -> dict[str, Any]:
    _require_label(conn, label_id)
    return next(lab for lab in list_labels(conn) if lab["id"] == label_id)


def create_label(conn: sqlite3.Connection, name: str, *, colour: str | None = None) -> dict[str, Any]:
    """A new label at the end of the order. A name that already exists
    (ignoring case) is a :class:`ValidationError` naming it."""
    text = _clean_name(name)
    if _by_name(conn, text):
        raise ValidationError(f"a label called {text!r} already exists")
    if colour is None:
        # Cycle the palette so a run of quick creates is told apart at a glance.
        count = conn.execute("SELECT COUNT(*) FROM labels").fetchone()[0]
        colour = LABEL_COLOURS[count % len(LABEL_COLOURS)]
    nxt = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM labels").fetchone()[0]
    cur = conn.execute(
        "INSERT INTO labels(name, colour, position, created_at) VALUES (?,?,?,?)",
        (text, _clean_colour(colour), nxt, now_iso()),
    )
    conn.commit()
    return get_label(conn, int(cur.lastrowid or 0))


def update_label(
    conn: sqlite3.Connection,
    label_id: int,
    *,
    name: str | None = None,
    colour: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Rename and/or recolour. Renaming onto another label's name merges this
    label into that one and returns the survivor (``merged_from`` names the
    id that went)."""
    label = _require_label(conn, label_id)
    if colour is not None:
        conn.execute("UPDATE labels SET colour = ? WHERE id = ?", (_clean_colour(colour), label_id))
    if name is not None:
        text = _clean_name(name)
        other = _by_name(conn, text)
        if other and other["id"] != label_id:
            conn.commit()
            return merge_labels(conn, label_id, other["id"], actor=actor)
        conn.execute("UPDATE labels SET name = ? WHERE id = ?", (text, label_id))
    conn.commit()
    if name is not None and name != label["name"]:
        _touched(*_tasks_of(conn, label_id))
    return get_label(conn, label_id)


def _tasks_of(conn: sqlite3.Connection, label_id: int, *, closed_only: bool = False) -> list[int]:
    sql = "SELECT tl.task_id FROM task_labels tl"
    if closed_only:
        sql += f" JOIN tasks t ON t.id = tl.task_id WHERE tl.label_id = ? AND t.status IN ({CLOSED_SQL})"
    else:
        sql += " WHERE tl.label_id = ?"
    return [int(r[0]) for r in conn.execute(sql + " ORDER BY tl.task_id", (label_id,)).fetchall()]


def merge_labels(
    conn: sqlite3.Connection, source_id: int, target_id: int, *, actor: str | None = None
) -> dict[str, Any]:
    """Move every task of ``source_id`` onto ``target_id``, then delete the source."""
    source = _require_label(conn, source_id)
    target = _require_label(conn, target_id)
    if source_id == target_id:
        raise ValidationError("a label cannot merge into itself")
    ids = _tasks_of(conn, source_id)
    for tid in ids:
        conn.execute(
            "INSERT OR IGNORE INTO task_labels(task_id, label_id) VALUES (?, ?)", (tid, target_id)
        )
        _log(conn, tid, actor, "labels", source["name"], target["name"])
    conn.execute("DELETE FROM labels WHERE id = ?", (source_id,))
    conn.commit()
    _touched(*ids)
    out = get_label(conn, target_id)
    out["merged_from"] = source_id
    return out


def reorder_labels(conn: sqlite3.Connection, ids: list[int]) -> list[dict[str, Any]]:
    """Set the order: ``ids`` must name every label exactly once."""
    have = {int(r[0]) for r in conn.execute("SELECT id FROM labels").fetchall()}
    want = [int(i) for i in ids]
    if sorted(want) != sorted(have) or len(set(want)) != len(want):
        raise ValidationError("the order must list every label exactly once")
    for pos, lid in enumerate(want, start=1):
        conn.execute("UPDATE labels SET position = ? WHERE id = ?", (pos, lid))
    conn.commit()
    return list_labels(conn)


def _remove_from(conn: sqlite3.Connection, label: dict[str, Any], ids: list[int], actor: str | None) -> None:
    for tid in ids:
        conn.execute("DELETE FROM task_labels WHERE task_id = ? AND label_id = ?", (tid, label["id"]))
        _log(conn, tid, actor, "labels", label["name"], None)


def delete_label(conn: sqlite3.Connection, label_id: int, *, actor: str | None = None) -> dict[str, Any]:
    """Delete the label; its tasks stay as they are. Returns the deleted
    label and the task ids it was on — the Undo payload."""
    label = _require_label(conn, label_id)
    ids = _tasks_of(conn, label_id)
    _remove_from(conn, label, ids, actor)
    conn.execute("DELETE FROM labels WHERE id = ?", (label_id,))
    conn.commit()
    _touched(*ids)
    return {"label": label, "task_ids": ids}


def clear_label(
    conn: sqlite3.Connection, label_id: int, *, closed_only: bool = False, actor: str | None = None
) -> dict[str, Any]:
    """Take the label off its tasks (only the closed ones with ``closed_only``)
    and keep the label for the next round. Returns the task ids it left."""
    label = _require_label(conn, label_id)
    ids = _tasks_of(conn, label_id, closed_only=closed_only)
    _remove_from(conn, label, ids, actor)
    conn.commit()
    _touched(*ids)
    return {"label": get_label(conn, label_id), "task_ids": ids}


def restore_label(
    conn: sqlite3.Connection,
    *,
    task_ids: list[int],
    label_id: int | None = None,
    name: str | None = None,
    colour: str | None = None,
    position: int | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """The Undo of :func:`delete_label` and :func:`clear_label`: put the label
    back on ``task_ids``. With ``label_id`` the label still exists (a clear);
    without it, it is recreated from ``name`` / ``colour`` / ``position`` (a
    delete) — or reused, when a label of that name was made in between."""
    if label_id is not None:
        label = _require_label(conn, label_id)
    else:
        text = _clean_name(name)
        found = _by_name(conn, text)
        if found:
            label = found
        else:
            pos = int(position) if position is not None else conn.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM labels"
            ).fetchone()[0]
            conn.execute("UPDATE labels SET position = position + 1 WHERE position >= ?", (pos,))
            cur = conn.execute(
                "INSERT INTO labels(name, colour, position, created_at) VALUES (?,?,?,?)",
                (text, _clean_colour(colour or "grey"), pos, now_iso()),
            )
            label = _require_label(conn, int(cur.lastrowid or 0))
    live = {int(r[0]) for r in conn.execute("SELECT id FROM tasks").fetchall()}
    back = [int(t) for t in task_ids if int(t) in live]
    for tid in back:
        cur = conn.execute(
            "INSERT OR IGNORE INTO task_labels(task_id, label_id) VALUES (?, ?)", (tid, label["id"])
        )
        if cur.rowcount:
            _log(conn, tid, actor, "labels", None, label["name"])
    conn.commit()
    _touched(*back)
    return {"label": get_label(conn, label["id"]), "task_ids": back}


def set_task_labels(
    conn: sqlite3.Connection, task_id: int, label_ids: list[int], *, actor: str | None = None
) -> list[int]:
    """Replace a task's labels with ``label_ids``; one activity row when it
    changed. Returns the task's label ids in label order."""
    _require_task(conn, task_id)
    want = sorted({int(i) for i in label_ids})
    if want:
        found = {
            int(r[0])
            for r in conn.execute(
                f"SELECT id FROM labels WHERE id IN ({', '.join('?' * len(want))})", want
            ).fetchall()
        }
        missing = [i for i in want if i not in found]
        if missing:
            raise ValidationError(f"no such label: {', '.join(map(str, missing))}")
    before = _task_label_ids(conn, task_id)
    if sorted(before) == want:
        return before
    old_names = _names(conn, before)
    conn.execute("DELETE FROM task_labels WHERE task_id = ?", (task_id,))
    conn.executemany(
        "INSERT INTO task_labels(task_id, label_id) VALUES (?, ?)", [(task_id, i) for i in want]
    )
    ts = now_iso()
    _log(conn, task_id, actor, "labels", old_names or None, _names(conn, want) or None, ts)
    conn.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (ts, task_id))
    conn.commit()
    _touched(task_id)
    return _task_label_ids(conn, task_id)


def change_task_labels(
    conn: sqlite3.Connection,
    task_id: int,
    *,
    add: Iterable[int] = (),
    remove: Iterable[int] = (),
    actor: str | None = None,
) -> list[int]:
    """Add and/or remove labels on one task — the bulk bar's per-task step."""
    _require_task(conn, task_id)
    current = set(_task_label_ids(conn, task_id))
    return set_task_labels(
        conn, task_id, sorted((current | {int(i) for i in add}) - {int(i) for i in remove}), actor=actor
    )


def resolve_label_names(conn: sqlite3.Connection, names: Iterable[str]) -> tuple[list[int], list[str]]:
    """Quick-add's ``@name``: the ids of the names that exist (ignoring case)
    and the names that match no label — those are never created here."""
    ids: list[int] = []
    unknown: list[str] = []
    for raw in names:
        found = _by_name(conn, " ".join(str(raw).split()))
        if found:
            if found["id"] not in ids:
                ids.append(int(found["id"]))
        else:
            unknown.append(str(raw))
    return ids, unknown
