"""Local edits turned into events.

The triggers mark what changed and when (``sync_dirty``); :func:`capture` turns the
marks into numbered events. :func:`reconcile` compares every row with its shared
state instead, for what no trigger saw: the rows there before the first sync, and
whatever was edited while the block was off.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import replace
from datetime import datetime
from typing import Any

from src.core import clock as process_clock
from src.tasks import shared_rows
from src.team_sync import graph, store
from src.team_sync.events import Event
from src.team_sync.merge import touch
from src.team_sync.state import (
    FIELDS,
    KINDS,
    ORIGIN_NAMES,
    Members,
    load,
    load_all,
    nobodys,
    row_info,
    shared_fields,
    task_uid_of,
)
from src.team_sync.triggers import ADDED, REMOVED

_NAMESPACE = uuid.UUID("6f0f7c1e-5d0c-4d1f-9a53-7a6f1f6c5b11")
_ADD = {"person": "person.add", "task": "task.create", "comment": "comment.add", "link": "link.add"}
_REMOVE = {"person": "person.remove", "task": "task.delete", "comment": "comment.remove", "link": "link.remove"}


def fill_uids(conn: sqlite3.Connection, *, first_time: bool) -> None:
    """Give every row without one its uid.

    The first time, the uid is derived from what two copies of one database have in
    common, so they recognise each other's rows; later rows are new and get a
    random one.
    """
    taken: dict[str, int] = {}
    for kind in KINDS:
        for row in load_all(conn, kind):
            if row["uid"] is not None:
                continue
            uid = uuid.uuid4().hex
            if first_time:
                key = _identity(kind, row)
                taken[key] = taken.get(key, 0) + 1
                uid = uuid.uuid5(_NAMESPACE, f"{key}|{taken[key]}").hex
            shared_rows.update(conn, kind, int(row["id"]), {"uid": uid})


def _identity(kind: str, row: sqlite3.Row) -> str:
    if kind == "person":
        return f"person|{row['external_id'] or ''}|{row['name']}|{row['email'] or ''}"
    if kind == "task":
        return f"task|{row['external_id']}" if row["external_id"] else f"task|{row['created_at']}|{row['title']}"
    if kind == "comment":
        return f"comment|{row['owner_uid']}|{row['ts']}|{row['author']}|{row['body']}"
    return f"link|{row['owner_uid']}|{row['url']}"


class Recorder:
    """Numbers events into the outbox, with the shared state they produce, in the caller's transaction."""

    def __init__(self, conn: sqlite3.Connection, me: str, members: Members) -> None:
        self.conn = conn
        self.me = me
        self.members = members

    def _send(self, event: Event) -> None:
        seq = store.get_int(self.conn, "seq") + 1
        store.set_meta(self.conn, "seq", seq)
        line = replace(event, seq=seq, ts=process_clock.now_iso()).to_line()
        self.conn.execute("INSERT INTO sync_outbox(seq, line) VALUES (?, ?)", (seq, line))

    def _actor(self, kind: str, row_id: int, name: str | None) -> str:
        """Who made the change, as the activity log has it."""
        if kind != "task":
            return self.members.sync_name
        found = self.conn.execute(
            "SELECT actor FROM activity WHERE task_id = ? AND field = ? ORDER BY id DESC LIMIT 1", (row_id, name),
        ).fetchone()
        return self.members.author(found["actor"] if found else None)

    def add(self, kind: str, local: sqlite3.Row, clock: int) -> None:
        """A row the other copies do not have."""
        uid, task_uid = str(local["uid"]), task_uid_of(kind, local)
        data, info = shared_fields(kind, local, self.members), row_info(kind, local, self.members)
        clocks = {n: [0 if n in ORIGIN_NAMES else clock, self.me, 0] for n in FIELDS[kind]}
        row = store.Row(uid, kind, task_uid, data, clocks, info)
        store.put_row(self.conn, row)
        touch(self.conn, uid, self.me, clock, task_uid, data.get("parent"))
        new = {"row": data, "clocks": row.clocks, "info": info}
        self._send(Event(_ADD[kind], uid, clock, self.me, new=new, task=task_uid, by=info.get("by")))

    def change(self, known: store.Row, name: str, value: Any, clock: int, row_id: int) -> None:
        """One field this copy set."""
        base, old = known.stamp(name)[0], known.data.get(name)
        known.data[name], known.clocks[name] = value, [clock, self.me, base]
        store.put_row(self.conn, known)
        store.drop_held(self.conn, known.uid, name)
        store.drop_conflict(self.conn, known.uid, name)
        touch(self.conn, known.uid, self.me, clock, known.task_uid, value if name == "parent" else None)
        self._send(Event(
            f"{known.kind}.set", known.uid, clock, self.me, name=name, old=old, new=value, base=base,
            task=known.task_uid, by=self._actor(known.kind, row_id, name),
        ))

    def delete(self, known: store.Row, clock: int) -> None:
        """A row this copy deleted."""
        seen = {peer: cursor.clock for peer, cursor in store.cursors(self.conn).items()}
        seen[self.me] = clock
        store.put_tomb(self.conn, store.Tomb(known.uid, self.me, clock, seen))
        store.forget_row_notes(self.conn, known.uid)
        store.note_changed(self.conn, known.uid)
        self._send(Event(
            _REMOVE[known.kind], known.uid, clock, self.me, seen=seen, task=known.task_uid, by=self.members.sync_name,
        ))


def _delete_all(recorder: Recorder, removed: list[tuple[store.Row, int]]) -> None:
    """Record deletions; what hung on a deleted task goes with it, with no event of its own."""
    tasks = {row.uid for row, _ in removed if row.kind == "task"}
    for row, clock in removed:
        if row.kind == "task" or row.task_uid not in tasks:
            recorder.delete(row, clock)


def capture(tx: sqlite3.Connection, me: str, members: Members) -> int:
    """Turn every mark into events, inside the caller's transaction.

    :returns: how many marks there were.
    """
    marks = tx.execute("SELECT * FROM sync_dirty ORDER BY clock").fetchall()
    if not marks:
        return 0
    tx.execute("DELETE FROM sync_dirty")
    recorder = Recorder(tx, me, members)
    by_uid: dict[str, list[sqlite3.Row]] = {}
    for mark in marks:
        by_uid.setdefault(mark["uid"], []).append(mark)
    removed: list[tuple[store.Row, int]] = []
    ordered = sorted(by_uid.items(), key=lambda item: KINDS.index(item[1][0]["kind"]))
    for uid, found in ordered:
        kind = found[0]["kind"]
        known, local = store.get_row(tx, uid), load(tx, kind, uid)
        if local is None:
            gone = [int(m["clock"]) for m in found if m["field"] == REMOVED]
            if known is not None and gone:
                removed.append((known, max(gone)))
            continue
        if known is None:
            recorder.add(kind, local, max(int(m["clock"]) for m in found))
            continue
        values = shared_fields(kind, local, members)
        for mark in found:
            name = mark["field"]
            if name in (ADDED, REMOVED):
                continue
            # A nameless row reads as each copy's own name there: naming it is a change for
            # the others even when this copy's reading stays the same.
            if values[name] == known.data.get(name) and name not in ORIGIN_NAMES:
                continue
            recorder.change(known, name, values[name], int(mark["clock"]), int(local["id"]))
    _delete_all(recorder, removed)
    return len(marks)


def _row_clock(kind: str, row: sqlite3.Row) -> int:
    """When a row from before the first sync was last touched, as far as it says."""
    text = row["updated_at"] if kind == "task" else row["ts"] if kind == "comment" else None
    try:
        return max(1, int(datetime.fromisoformat(text).astimezone().timestamp() * 1000)) if text else 1
    except ValueError:
        return 1


def reconcile(tx: sqlite3.Connection, me: str, members: Members, *, joining: bool) -> None:
    """Record what differs from the shared state with no mark to say so.

    ``joining`` stamps each row with its own last change rather than now, so two
    copies of one database settle on whichever touched a task last.
    """
    shared = store.all_rows(tx)
    held = {(h.uid, h.name): h for h in store.all_held(tx)}
    found = graph.build(tx)
    recorder = Recorder(tx, me, members)
    named = {(m["uid"], m["field"]) for m in tx.execute("SELECT uid, field FROM sync_dirty").fetchall()}
    for kind in KINDS:
        for local in load_all(tx, kind):
            known = shared.pop(str(local["uid"]), None)
            if known is None:
                recorder.add(kind, local, _row_clock(kind, local) if joining else store.next_clock(tx))
                continue
            values = shared_fields(kind, local, members)
            for name in FIELDS[kind]:
                if name in ORIGIN_NAMES:
                    if (known.uid, name) in named:
                        recorder.change(known, name, values[name], store.next_clock(tx), int(local["id"]))
                    continue
                standin = held.get((known.uid, name))
                if standin is not None and standin.local == values[name] and standin.remote == known.data.get(name):
                    continue
                if values[name] != known.data.get(name) and not nobodys(name, local, known.data.get(name)):
                    recorder.change(known, name, values[name], store.next_clock(tx), int(local["id"]))
    missing = [row for row in shared.values() if found.alive(row.kind, row.uid, row.task_uid)]
    _delete_all(recorder, [(row, store.next_clock(tx)) for row in missing])
    tx.execute("DELETE FROM sync_dirty")
