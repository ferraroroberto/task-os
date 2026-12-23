"""A label's prep — sort, order and note one label's open tasks for a review.

Before a review of one label the owner groups its open tasks into a few named,
coloured buckets, orders them by hand, writes a note per bucket, per task and
for the session, then walks through them a bucket at a time and ticks each
task off. When the session is over the prep is cleared. The rules:

- one prep per label; it exists from the first write and goes with
  :func:`clear_prep` (or with the label);
- the prep never writes ``tasks``, ``task_labels`` or ``activity``: it is notes
  *about* tasks, so nothing here logs or bumps ``updated_at``;
- the tasks in a prep are read live — every open task carrying the label, the
  deferred and blocked ones included. A task that loses the label or closes
  drops out of the read; its placement row stays until the prep is cleared,
  so a task that comes back lands where it was. A newly labelled task shows
  in *Not sorted*;
- a bucket's colour is one of the label palette's hue names; removing a bucket
  sends its tasks back to *Not sorted* (``ON DELETE SET NULL``), keeping their
  order;
- order is a dense ``position`` per bucket (and per *Not sorted*), rewritten
  for the whole column on every placement.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from src.core.clock import now_iso
from src.tasks.labels import LABEL_COLOURS, _clean_colour, _require_label
from src.tasks.queries import list_tasks
from src.tasks.schema import NotFound, ValidationError

#: A bucket name longer than this does not fit a column head.
MAX_BUCKET_NAME = 40

#: A note is a few lines of prep, not a document.
MAX_NOTE = 4000

#: A review with more groups than this is not a prep any more.
MAX_BUCKETS = 12


def _clean_bucket_name(name: Any) -> str:
    text = " ".join(str(name or "").split())
    if not text:
        raise ValidationError("a bucket needs a name")
    if len(text) > MAX_BUCKET_NAME:
        raise ValidationError(f"a bucket name is at most {MAX_BUCKET_NAME} characters")
    return text


def _clean_note(note: Any) -> str:
    text = str(note or "").strip()
    if len(text) > MAX_NOTE:
        raise ValidationError(f"a note is at most {MAX_NOTE} characters")
    return text


def _ensure_prep(conn: sqlite3.Connection, label_id: int) -> None:
    """The label's prep row, made on its first write; a missing label is NotFound."""
    _require_label(conn, label_id)
    stamp = now_iso()
    conn.execute(
        "INSERT INTO label_preps(label_id, note, created_at, updated_at) VALUES (?, '', ?, ?)"
        " ON CONFLICT(label_id) DO UPDATE SET updated_at = excluded.updated_at",
        (label_id, stamp, stamp),
    )


def _require_bucket(conn: sqlite3.Connection, label_id: int, bucket_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM prep_buckets WHERE id = ? AND label_id = ?", (bucket_id, label_id)
    ).fetchone()
    if row is None:
        raise NotFound(f"bucket {bucket_id} not found in this prep")
    return dict(row)


def _open_task_ids(conn: sqlite3.Connection, label_id: int) -> list[int]:
    return [int(t["id"]) for t in _open_tasks(conn, label_id)]


def _open_tasks(conn: sqlite3.Connection, label_id: int) -> list[dict[str, Any]]:
    return list_tasks(conn, labels=[label_id], deferred="all", blocked="all", descriptions=False)


def get_prep(conn: sqlite3.Connection, label_id: int) -> dict[str, Any]:
    """The whole prep: the label, the session note, the buckets in order and
    every open task with the label, each with its bucket (None = *Not
    sorted*), position, prep note and covered tick, in board order."""
    label = _require_label(conn, label_id)
    prep = conn.execute("SELECT * FROM label_preps WHERE label_id = ?", (label_id,)).fetchone()
    buckets = [
        dict(r)
        for r in conn.execute(
            "SELECT id, name, colour, note, position FROM prep_buckets WHERE label_id = ? ORDER BY position, id",
            (label_id,),
        ).fetchall()
    ]
    items = {
        int(r["task_id"]): dict(r)
        for r in conn.execute(
            "SELECT task_id, bucket_id, position, note, covered FROM prep_items WHERE label_id = ?", (label_id,)
        ).fetchall()
    }
    bucket_rank = {b["id"]: i for i, b in enumerate(buckets)}
    tasks = []
    for natural, task in enumerate(_open_tasks(conn, label_id)):
        item = items.get(int(task["id"]))
        bucket = item["bucket_id"] if item else None
        tasks.append({
            "id": task["id"],
            "title": task["title"],
            "status": task["status"],
            "priority": task["priority"],
            "due": task["due"],
            "root": task.get("root"),
            "bucket_id": bucket,
            "note": item["note"] if item else "",
            "covered": bool(item["covered"]) if item else False,
            # an unplaced task without a row keeps the list's own order, after the ordered ones
            "_key": (bucket_rank.get(bucket, -1), item["position"] if item else 1_000_000 + natural),
        })
    tasks.sort(key=lambda t: t["_key"])
    for t in tasks:
        del t["_key"]
    placed = sum(1 for t in tasks if t["bucket_id"] is not None)
    return {
        "label": {"id": label["id"], "name": label["name"], "colour": label["colour"]},
        "exists": prep is not None,
        "note": prep["note"] if prep else "",
        "buckets": buckets,
        "tasks": tasks,
        "placed": placed,
        "total": len(tasks),
        "colours": list(LABEL_COLOURS),
    }


def set_prep_note(conn: sqlite3.Connection, label_id: int, note: Any) -> dict[str, Any]:
    _ensure_prep(conn, label_id)
    conn.execute("UPDATE label_preps SET note = ? WHERE label_id = ?", (_clean_note(note), label_id))
    conn.commit()
    return get_prep(conn, label_id)


def add_bucket(conn: sqlite3.Connection, label_id: int, name: Any, *, colour: str | None = None) -> dict[str, Any]:
    """A new bucket at the end. Without a colour it takes the next hue in the
    palette, so a run of new buckets is told apart at a glance."""
    _ensure_prep(conn, label_id)
    text = _clean_bucket_name(name)
    count = conn.execute("SELECT COUNT(*) FROM prep_buckets WHERE label_id = ?", (label_id,)).fetchone()[0]
    if count >= MAX_BUCKETS:
        raise ValidationError(f"a prep holds at most {MAX_BUCKETS} buckets")
    hue = _clean_colour(colour) if colour is not None else LABEL_COLOURS[count % len(LABEL_COLOURS)]
    nxt = conn.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 FROM prep_buckets WHERE label_id = ?", (label_id,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO prep_buckets(label_id, name, colour, position) VALUES (?, ?, ?, ?)",
        (label_id, text, hue, nxt),
    )
    conn.commit()
    return get_prep(conn, label_id)


def update_bucket(
    conn: sqlite3.Connection,
    label_id: int,
    bucket_id: int,
    *,
    name: Any = None,
    colour: str | None = None,
    note: Any = None,
) -> dict[str, Any]:
    _require_bucket(conn, label_id, bucket_id)
    if name is not None:
        conn.execute("UPDATE prep_buckets SET name = ? WHERE id = ?", (_clean_bucket_name(name), bucket_id))
    if colour is not None:
        conn.execute("UPDATE prep_buckets SET colour = ? WHERE id = ?", (_clean_colour(colour), bucket_id))
    if note is not None:
        conn.execute("UPDATE prep_buckets SET note = ? WHERE id = ?", (_clean_note(note), bucket_id))
    _ensure_prep(conn, label_id)
    conn.commit()
    return get_prep(conn, label_id)


def order_buckets(conn: sqlite3.Connection, label_id: int, ids: list[int]) -> dict[str, Any]:
    """Every bucket of the prep in its new order, each exactly once."""
    have = [
        int(r["id"])
        for r in conn.execute("SELECT id FROM prep_buckets WHERE label_id = ?", (label_id,)).fetchall()
    ]
    if sorted(have) != sorted(int(i) for i in ids):
        raise ValidationError("the order must name every bucket of this prep exactly once")
    for pos, bid in enumerate(ids, start=1):
        conn.execute("UPDATE prep_buckets SET position = ? WHERE id = ?", (pos, int(bid)))
    _ensure_prep(conn, label_id)
    conn.commit()
    return get_prep(conn, label_id)


def remove_bucket(conn: sqlite3.Connection, label_id: int, bucket_id: int) -> dict[str, Any]:
    """The bucket goes; its tasks go back to *Not sorted*, after the ones
    already there and in the order they had."""
    _require_bucket(conn, label_id, bucket_id)
    start = conn.execute(
        "SELECT COALESCE(MAX(position), 0) FROM prep_items WHERE label_id = ? AND bucket_id IS NULL", (label_id,)
    ).fetchone()[0]
    moved = conn.execute(
        "SELECT task_id FROM prep_items WHERE label_id = ? AND bucket_id = ? ORDER BY position, task_id",
        (label_id, bucket_id),
    ).fetchall()
    for offset, r in enumerate(moved, start=1):
        conn.execute(
            "UPDATE prep_items SET position = ? WHERE label_id = ? AND task_id = ?",
            (start + offset, label_id, r["task_id"]),
        )
    conn.execute("DELETE FROM prep_buckets WHERE id = ?", (bucket_id,))
    _ensure_prep(conn, label_id)
    conn.commit()
    return get_prep(conn, label_id)


def _ensure_item(conn: sqlite3.Connection, label_id: int, task_id: int) -> None:
    if task_id not in _open_task_ids(conn, label_id):
        raise NotFound(f"task {task_id} is not an open task with this label")
    conn.execute(
        "INSERT INTO prep_items(label_id, task_id, bucket_id, position) VALUES (?, ?, NULL, 0)"
        " ON CONFLICT(label_id, task_id) DO NOTHING",
        (label_id, task_id),
    )


def place_task(
    conn: sqlite3.Connection, label_id: int, task_id: int, bucket_id: int | None, index: int | None = None
) -> dict[str, Any]:
    """Put a task in a bucket (None = *Not sorted*) at ``index`` among the
    column's open tasks as the board shows them (None = at the end), and
    renumber that column so the order on screen is the order stored."""
    _ensure_prep(conn, label_id)
    if bucket_id is not None:
        _require_bucket(conn, label_id, bucket_id)
    _ensure_item(conn, label_id, task_id)
    column = [
        t["id"] for t in get_prep(conn, label_id)["tasks"] if t["bucket_id"] == bucket_id and t["id"] != task_id
    ]
    at = len(column) if index is None else max(0, min(int(index), len(column)))
    column.insert(at, task_id)
    for pos, tid in enumerate(column, start=1):
        conn.execute(
            "INSERT INTO prep_items(label_id, task_id, bucket_id, position) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(label_id, task_id) DO UPDATE SET bucket_id = excluded.bucket_id, position = excluded.position",
            (label_id, tid, bucket_id, pos),
        )
    conn.commit()
    return get_prep(conn, label_id)


def update_prep_task(
    conn: sqlite3.Connection, label_id: int, task_id: int, *, note: Any = None, covered: bool | None = None
) -> dict[str, Any]:
    """A task's prep note and its *covered* tick — the prep's own, never the task's."""
    _ensure_prep(conn, label_id)
    _ensure_item(conn, label_id, task_id)
    if note is not None:
        conn.execute(
            "UPDATE prep_items SET note = ? WHERE label_id = ? AND task_id = ?", (_clean_note(note), label_id, task_id)
        )
    if covered is not None:
        conn.execute(
            "UPDATE prep_items SET covered = ? WHERE label_id = ? AND task_id = ?", (int(bool(covered)), label_id, task_id)
        )
    conn.commit()
    return get_prep(conn, label_id)


def clear_prep(conn: sqlite3.Connection, label_id: int) -> dict[str, Any]:
    """The prep goes — buckets, placements, notes and ticks — and nothing else:
    the tasks and their labels are untouched."""
    _require_label(conn, label_id)
    conn.execute("DELETE FROM label_preps WHERE label_id = ?", (label_id,))
    conn.commit()
    return get_prep(conn, label_id)
