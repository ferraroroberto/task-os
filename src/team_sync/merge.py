"""Other copies' events, merged into the shared state (``sync_rows``, ``sync_tombs``).

A field is taken from whoever has the higher ``(clock, peer)`` stamp, deleted rows
included, so every copy ends on the same state whatever order it reads in. Nothing
else decides a field: the Conflicts list only reports, and a choice made there is an
ordinary edit. The local tables are not touched here; every row that changed is noted
in ``sync_changed`` for :mod:`src.team_sync.materialise`.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from src.team_sync import store
from src.team_sync.events import Event, parse_line
from src.team_sync.state import FIELDS, ORIGIN


class Merger:
    """Merges events in the caller's transaction."""

    def __init__(self, tx: sqlite3.Connection, me: str) -> None:
        self.tx = tx
        self.me = me

    def event(self, event: Event) -> None:
        """Merge one event; one whose row has not arrived is parked."""
        store.see_clock(self.tx, event.clock)
        if event.verb in ("create", "add"):
            self._add(event)
        elif event.verb == "set":
            self._set(event)
        else:
            store.put_tomb(self.tx, store.Tomb(event.uid, event.peer, event.clock, event.seen))
            store.note_changed(self.tx, event.uid)

    def parked(self) -> None:
        """Try again what waited for its row."""
        rows = self.tx.execute("SELECT id, line FROM sync_parked ORDER BY id").fetchall()
        waiting = [(int(r["id"]), parse_line(r["line"])) for r in rows]
        for row_id, event in sorted(waiting, key=lambda w: w[1].stamp if w[1] else (0, "")):
            if event is not None and store.get_row(self.tx, event.uid) is not None:
                self.tx.execute("DELETE FROM sync_parked WHERE id = ?", (row_id,))
                self.event(event)

    def _add(self, event: Event) -> None:
        body = event.new if isinstance(event.new, dict) else {}
        data, clocks, info = body.get("row"), body.get("clocks"), body.get("info")
        if not isinstance(data, dict) or not isinstance(clocks, dict):
            return
        names = FIELDS[event.kind]
        made_by = ORIGIN.get(event.kind, {})
        stamps = {n: clocks.get(n) or [0 if n in made_by else event.clock, event.peer, 0] for n in names}
        known = store.get_row(self.tx, event.uid)
        if known is None:
            store.put_row(self.tx, store.Row(
                event.uid, event.kind, event.task, {n: data.get(n) for n in names if n in data or n not in made_by}, stamps,
                info if isinstance(info, dict) else {},
            ))
        else:
            for name in names:
                clock, peer, base = stamps[name]
                self._field(event.uid, name, data.get(name), (int(clock), str(peer)), int(base), event.by)
        touch(self.tx, event.uid, event.peer, event.clock, event.task, data.get("parent"))
        store.note_changed(self.tx, event.uid)

    def row(self, row: store.Row) -> None:
        """Merge one row of another copy's snapshot."""
        store.see_clock(self.tx, max((int(c[0]) for c in row.clocks.values()), default=0))
        if store.get_row(self.tx, row.uid) is None:
            store.put_row(self.tx, row)
        else:
            who = row.info.get("who") or {}
            for name in FIELDS[row.kind]:
                clock, peer, base = row.clocks.get(name) or [0, "", 0]
                self._field(row.uid, name, row.data.get(name), (int(clock), str(peer)), int(base), who.get(name))
        store.note_changed(self.tx, row.uid)

    def _set(self, event: Event) -> None:
        name = event.name or ""
        if name not in FIELDS[event.kind]:
            return
        known = store.get_row(self.tx, event.uid)
        if known is None:
            store.park(self.tx, event.uid, event.to_line())
            return
        self._field(event.uid, name, event.new, event.stamp, event.base, event.by)
        touch(
            self.tx, event.uid, event.peer, event.clock, known.task_uid, event.new if name == "parent" else None,
        )
        store.note_changed(self.tx, event.uid)

    def _field(
        self, uid: str, name: str, value: Any, stamp: tuple[int, str], base: int, by: str | None,
    ) -> None:
        known = store.get_row(self.tx, uid)
        if known is None:
            return
        cur, shared = known.stamp(name), known.data.get(name)
        if stamp == cur:
            return
        # Ours, and the change was made without seeing it: whichever wins, the other is reported.
        missed_ours = cur[1] == self.me and stamp[1] != self.me and base < cur[0] and value != shared
        if stamp < cur:
            if missed_ours and self._unsent(uid, name):
                self._report(known, name, shared, value, stamp[1])
            return
        known.data[name], known.clocks[name] = value, [stamp[0], stamp[1], base]
        known.info.setdefault("who", {})[name] = by
        store.put_row(self.tx, known)
        if missed_ours:
            self._report(known, name, shared, value, stamp[1])
        else:
            store.drop_conflict(self.tx, uid, name)

    def _report(self, known: store.Row, name: str, mine: Any, theirs: Any, peer: str) -> None:
        # The closing time follows the status, which is listed on its own.
        if name != "done_at":
            store.put_conflict(self.tx, known.uid, name, "edit", mine=mine, theirs=theirs, peer=peer)

    def _unsent(self, uid: str, name: str) -> bool:
        """Whether this copy's own value of the field had not left for the share yet."""
        rows = self.tx.execute("SELECT line FROM sync_outbox WHERE batch IS NULL").fetchall()
        events = (parse_line(r["line"]) for r in rows)
        return any(e is not None and e.uid == uid and e.name in (name, None) for e in events)


def touch(
    tx: sqlite3.Connection, uid: str, peer: str, clock: int, task_uid: str | None, parent: Any,
) -> None:
    """Note a change to a row, and so to the task it hangs on or goes under."""
    for target in {uid, task_uid, parent if isinstance(parent, str) else None} - {None}:
        store.raise_touch(tx, str(target), peer, clock)
