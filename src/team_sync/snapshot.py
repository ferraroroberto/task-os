"""One copy's snapshot of the shared state, for someone joining or long offline.

It is built from a list of what travels rather than copied from the database, so
every other table stays in its own copy. Merging one in follows the rules a batch
follows, so it adds what this copy lacks and never takes back what it has. Each copy
publishes its own under a name of its own; the queues stay, and a copy that can read
them needs no snapshot.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.db import connect, connect_read_only
from src.team_sync import store
from src.team_sync.events import ORIGIN_VERSION, parse_line
from src.team_sync.merge import Merger
from src.team_sync.share import NotConfirmed
from src.team_sync.state import ORIGIN_NAMES

#: How many rows one transaction merges, so a tap never waits long for the write lock.
CHUNK = 500
_FORMAT = 1
#: One that holds an edit to who made a row: a copy that cannot apply it must not move past it.
_ORIGIN_FORMAT = 2
_DDL = """
CREATE TABLE meta (body TEXT NOT NULL);
CREATE TABLE rows (uid TEXT, kind TEXT, task_uid TEXT, data TEXT, clocks TEXT, info TEXT);
CREATE TABLE touch (uid TEXT, peer TEXT, clock INTEGER);
CREATE TABLE tombs (uid TEXT, peer TEXT, clock INTEGER, seen TEXT);
CREATE TABLE parked (uid TEXT, line TEXT);
"""
_COLUMNS = {
    "rows": ("sync_rows", "uid, kind, task_uid, data, clocks, info"),
    "touch": ("sync_touch", "uid, peer, clock"),
    "tombs": ("sync_tombs", "uid, peer, clock, seen"),
    "parked": ("sync_parked", "uid, line"),
}


@dataclass(frozen=True)
class Offer:
    """A snapshot as its author's heartbeat names it."""

    peer: str
    name: str
    sha256: str
    cursors: dict[str, store.Cursor]

    def covers(self, peer: str, batch: int) -> bool:
        found = self.cursors.get(peer)
        return found is not None and found.batch >= batch

    @property
    def size(self) -> int:
        return sum(c.last_seq for c in self.cursors.values())


def offer_of(peer: str, beat: dict[str, Any] | None) -> Offer | None:
    """The snapshot a heartbeat names, ``None`` when it names none that can be read."""
    raw = (beat or {}).get("snapshot")
    try:
        read = {
            str(who): store.Cursor(int(c[0]), int(c[1]), int(c[2])) for who, c in raw["cursors"].items()
        }
        return Offer(peer, Path(str(raw["name"])).name, str(raw["sha256"]), read)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None


def build(conn: sqlite3.Connection, me: str, target: Path) -> dict[str, list[int]] | None:
    """Write the shared state to the local file ``target``.

    :returns: what it contains of each copy as ``[seq, batch, clock]``, read in the
        same transaction as the rows; ``None`` while a local edit is still on its way
        out, when the two could not agree.
    """
    target.unlink(missing_ok=True)
    conn.execute("BEGIN IMMEDIATE")
    try:
        waiting = conn.execute(
            "SELECT (SELECT COUNT(*) FROM sync_outbox WHERE batch IS NULL) + (SELECT COUNT(*) FROM sync_dirty)"
            " + (SELECT COUNT(*) FROM sync_changed) AS n"
        ).fetchone()["n"]
        if waiting:
            return None
        found = {
            # security-exempt: table and column names are the _COLUMNS constants
            table: [tuple(r) for r in conn.execute(f"SELECT {columns} FROM {source}").fetchall()]
            for table, (source, columns) in _COLUMNS.items()
        }
        read = {peer: [c.last_seq, c.batch, c.clock] for peer, c in store.cursors(conn).items()}
        read[me] = [store.get_int(conn, "seq"), store.get_int(conn, "batch"), store.get_int(conn, "clock")]
    finally:
        conn.rollback()
    out = connect(target, pragmas=False)
    try:
        out.executescript(_DDL)
        out.execute("INSERT INTO meta VALUES (?)", (store.dumps({"format": _format_of(found), "cursors": read}),))
        for table, rows in found.items():
            if rows:
                out.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
        out.commit()
    finally:
        out.close()
    return read


def _format_of(found: dict[str, list[tuple[Any, ...]]]) -> int:
    """The oldest format whose readers can apply everything in it."""
    clocks = [json.loads(row[_COLUMNS["rows"][1].split(", ").index("clocks")]) for row in found["rows"]]
    if any(c[name][0] for c in clocks for name in ORIGIN_NAMES & c.keys()):
        return _ORIGIN_FORMAT
    waiting = [parse_line(line) for _, line in found["parked"]]
    return _ORIGIN_FORMAT if any(e is not None and e.version == ORIGIN_VERSION for e in waiting) else _FORMAT


def merge(conn: sqlite3.Connection, me: str, source: Path) -> None:
    """Merge the local file ``source`` into the shared state, a chunk per transaction."""
    snap = connect_read_only(source)
    try:
        if json.loads(snap.execute("SELECT body FROM meta").fetchone()[0]).get("format") not in (_FORMAT, _ORIGIN_FORMAT):
            raise NotConfirmed("a snapshot was written by another version of task-os")
        rows = snap.execute(f"SELECT {_COLUMNS['rows'][1]} FROM rows").fetchall()
        touches = snap.execute("SELECT uid, peer, clock FROM touch").fetchall()
        tombs = snap.execute("SELECT uid, peer, clock, seen FROM tombs").fetchall()
        parked = snap.execute("SELECT uid, line FROM parked").fetchall()
    finally:
        snap.close()
    for start in range(0, len(rows), CHUNK):
        with store.write(conn) as tx:
            merger = Merger(tx, me)
            for uid, kind, task_uid, data, clocks, info in rows[start:start + CHUNK]:
                merger.row(store.Row(uid, kind, task_uid, json.loads(data), json.loads(clocks), json.loads(info)))
        store.let_others_write()
    with store.write(conn) as tx:
        for uid, peer, clock in touches:
            store.raise_touch(tx, uid, peer, clock)
            store.note_changed(tx, uid)
        for uid, peer, clock, seen in tombs:
            store.put_tomb(tx, store.Tomb(uid, peer, clock, json.loads(seen)))
            store.note_changed(tx, uid)
        for uid, line in parked:
            store.park(tx, uid, line)
