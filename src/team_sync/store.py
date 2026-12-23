"""This copy's bookkeeping: the ``sync_`` tables, and nothing else.

No function commits. A caller opens :func:`write` and everything inside it lands in
one transaction, so a crash leaves either a change with its bookkeeping or neither.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from src.core import clock as process_clock
from src.team_sync.state import FIELDS, ORIGIN


@contextmanager
def write(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """One write transaction whose changes are not marked as local edits."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        set_meta(conn, "applying", 1)
        yield conn
        set_meta(conn, "applying", 0)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


#: Longer than a waiting writer sleeps between two tries at the lock, so it always gets its turn.
GAP_SECONDS = 0.15


def let_others_write() -> None:
    """Between two of many transactions: without a gap the next one takes the lock back first every time."""
    time.sleep(GAP_SECONDS)


@dataclass
class Row:
    """The last shared state of one row: its fields, and per field ``[clock, peer, base]``."""

    uid: str
    kind: str
    task_uid: str | None
    data: dict[str, Any]
    clocks: dict[str, list[Any]]
    info: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, key in ORIGIN.get(self.kind, {}).items():
            self.data.setdefault(name, self.info.get(key))

    def stamp(self, name: str) -> tuple[int, str]:
        found = self.clocks.get(name)
        return (int(found[0]), str(found[1])) if found else (0, "")

    def settled_fields(self) -> list[str]:
        """The fields the local row follows; who made it only once someone set that."""
        never_set = {name for name in ORIGIN.get(self.kind, {}) if not self.stamp(name)[0]}
        return [name for name in FIELDS[self.kind] if name not in never_set]


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def get_meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM sync_meta WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO sync_meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def get_int(conn: sqlite3.Connection, key: str) -> int:
    return int(get_meta(conn, key, "0"))


def pending(conn: sqlite3.Connection) -> int:
    """How many changes the other copies cannot see yet.

    A batch counts until the heartbeat that names it is written: a reader takes the
    batch numbers from there. One statement, so a batch on its way out is never missed.
    """
    return int(conn.execute(
        "SELECT (SELECT COUNT(*) FROM sync_dirty) + (SELECT COUNT(*) FROM sync_outbox WHERE batch IS NULL OR batch >"
        " COALESCE((SELECT json_extract(value, '$.batch') FROM sync_meta WHERE key = 'beat'), 0)) AS n"
    ).fetchone()["n"])


def see_clock(conn: sqlite3.Connection, clock: int) -> None:
    """Remember the highest clock this copy has met."""
    if clock > get_int(conn, "clock"):
        set_meta(conn, "clock", clock)


def next_clock(conn: sqlite3.Connection) -> int:
    value = max(int(process_clock.now().timestamp() * 1000), get_int(conn, "clock") + 1)
    set_meta(conn, "clock", value)
    return value


def _row(r: sqlite3.Row) -> Row:
    return Row(
        r["uid"], r["kind"], r["task_uid"], json.loads(r["data"]), json.loads(r["clocks"]), json.loads(r["info"]),
    )


def get_row(conn: sqlite3.Connection, uid: str) -> Row | None:
    r = conn.execute("SELECT * FROM sync_rows WHERE uid = ?", (uid,)).fetchone()
    return _row(r) if r else None


def all_rows(conn: sqlite3.Connection) -> dict[str, Row]:
    return {r["uid"]: _row(r) for r in conn.execute("SELECT * FROM sync_rows").fetchall()}


def put_row(conn: sqlite3.Connection, row: Row) -> None:
    conn.execute(
        "INSERT INTO sync_rows(uid, kind, task_uid, parent, data, clocks, info) VALUES (?,?,?,?,?,?,?)"
        " ON CONFLICT(uid) DO UPDATE SET parent = excluded.parent, data = excluded.data, clocks = excluded.clocks,"
        " info = excluded.info",
        (
            row.uid, row.kind, row.task_uid, row.data.get("parent"), dumps(row.data), dumps(row.clocks),
            dumps(row.info),
        ),
    )


def forget_row_notes(conn: sqlite3.Connection, uid: str) -> None:
    """Drop what is held or listed about a row that is gone here."""
    for table in ("sync_held", "sync_conflicts"):
        # security-exempt: the table names are the literal tuple above; the uid is bound
        conn.execute(f"DELETE FROM {table} WHERE uid = ?", (uid,))


def note_changed(conn: sqlite3.Connection, uid: str) -> None:
    """The shared state of this row moved: the local one is to follow."""
    conn.execute("INSERT OR IGNORE INTO sync_changed(uid) VALUES (?)", (uid,))


def raise_touch(conn: sqlite3.Connection, uid: str, peer: str, clock: int) -> None:
    """Note a copy's newest change to a row, the row known here yet or not."""
    conn.execute(
        "INSERT INTO sync_touch(uid, peer, clock) VALUES (?,?,?) ON CONFLICT(uid, peer)"
        " DO UPDATE SET clock = MAX(clock, excluded.clock)", (uid, peer, clock),
    )


def get_touch(conn: sqlite3.Connection, uid: str) -> dict[str, int]:
    rows = conn.execute("SELECT peer, clock FROM sync_touch WHERE uid = ?", (uid,)).fetchall()
    return {r["peer"]: int(r["clock"]) for r in rows}


@dataclass(frozen=True)
class Tomb:
    """One copy's newest deletion of a row, and what its author had read of each copy."""

    uid: str
    peer: str
    clock: int
    seen: dict[str, int]


def tombs(conn: sqlite3.Connection, uid: str) -> list[Tomb]:
    rows = conn.execute("SELECT * FROM sync_tombs WHERE uid = ? ORDER BY peer", (uid,)).fetchall()
    return [Tomb(r["uid"], r["peer"], r["clock"], json.loads(r["seen"])) for r in rows]


def put_tomb(conn: sqlite3.Connection, tomb: Tomb) -> None:
    """Keep a deletion; a later one by the same copy had read at least as much, so it replaces it."""
    conn.execute(
        "INSERT INTO sync_tombs(uid, peer, clock, seen) VALUES (?,?,?,?) ON CONFLICT(uid, peer) DO UPDATE SET"
        " clock = excluded.clock, seen = excluded.seen, flagged = 0 WHERE excluded.clock > clock",
        (tomb.uid, tomb.peer, tomb.clock, dumps(tomb.seen)),
    )


def flag_once(conn: sqlite3.Connection, tomb: Tomb) -> bool:
    """Whether this deletion was not listed before; it counts as listed from now on."""
    cur = conn.execute(
        "UPDATE sync_tombs SET flagged = 1 WHERE uid = ? AND peer = ? AND flagged = 0", (tomb.uid, tomb.peer),
    )
    return cur.rowcount == 1


def take_trash(conn: sqlite3.Connection, uid: str) -> dict[str, Any]:
    """What hung on a deleted task and never travels; it is handed over once."""
    r = conn.execute("SELECT body FROM sync_trash WHERE uid = ?", (uid,)).fetchone()
    conn.execute("DELETE FROM sync_trash WHERE uid = ?", (uid,))
    return dict(json.loads(r["body"])) if r else {}


def put_held(conn: sqlite3.Connection, uid: str, name: str, local: Any, remote: Any) -> None:
    """Remember that this copy shows ``local`` where the shared value is ``remote``."""
    conn.execute(
        "INSERT OR REPLACE INTO sync_held(uid, field, local, remote) VALUES (?,?,?,?)",
        (uid, name, dumps(local), dumps(remote)),
    )


def drop_held(conn: sqlite3.Connection, uid: str, name: str) -> None:
    conn.execute("DELETE FROM sync_held WHERE uid = ? AND field = ?", (uid, name))


@dataclass(frozen=True)
class Held:
    uid: str
    name: str
    local: Any
    remote: Any


def all_held(conn: sqlite3.Connection) -> list[Held]:
    return [
        Held(r["uid"], r["field"], json.loads(r["local"]), json.loads(r["remote"]))
        for r in conn.execute("SELECT * FROM sync_held ORDER BY uid, field").fetchall()
    ]


def put_conflict(
    conn: sqlite3.Connection, uid: str, name: str, kind: str, *, mine: Any, theirs: Any, peer: str,
) -> None:
    """List what two people set at once; a newer one on the same field replaces it."""
    conn.execute(
        "INSERT INTO sync_conflicts(uid, field, kind, mine, theirs, peer, ts) VALUES (?,?,?,?,?,?,?)"
        " ON CONFLICT(uid, field) DO UPDATE SET kind = excluded.kind, mine = excluded.mine,"
        " theirs = excluded.theirs, peer = excluded.peer, ts = excluded.ts",
        (uid, name, kind, dumps(mine), dumps(theirs), peer, process_clock.now_iso()),
    )


def drop_conflict(conn: sqlite3.Connection, uid: str, name: str) -> None:
    conn.execute("DELETE FROM sync_conflicts WHERE uid = ? AND field = ?", (uid, name))


def park(conn: sqlite3.Connection, uid: str, line: str) -> None:
    """Keep an event whose row has not arrived yet."""
    if conn.execute("SELECT 1 FROM sync_parked WHERE line = ?", (line,)).fetchone() is None:
        conn.execute("INSERT INTO sync_parked(uid, line) VALUES (?, ?)", (uid, line))


@dataclass(frozen=True)
class Cursor:
    """How far one other copy was read: its last change, batch and clock."""

    last_seq: int = 0
    batch: int = 0
    clock: int = 0


def cursors(conn: sqlite3.Connection) -> dict[str, Cursor]:
    return {
        r["peer"]: Cursor(r["last_seq"], r["batch"], r["clock"])
        for r in conn.execute("SELECT * FROM sync_cursors").fetchall()
    }


def put_cursor(conn: sqlite3.Connection, peer: str, cursor: Cursor) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO sync_cursors(peer, last_seq, batch, clock) VALUES (?,?,?,?)",
        (peer, cursor.last_seq, cursor.batch, cursor.clock),
    )


_SHARE_TABLES = (
    "sync_rows", "sync_dirty", "sync_outbox", "sync_cursors", "sync_held", "sync_conflicts", "sync_tombs",
    "sync_touch", "sync_changed", "sync_parked",
)
_SHARE_KEYS = ("peer", "seq", "batch", "share_id", "folder", "last_push", "last_pull", "beat", "beat_at", "snapshot",
               "snapshot_at", "bootstrapped", "retired")


def forget_share(conn: sqlite3.Connection) -> None:
    """Drop everything learnt from a shared folder; the uids stay, so a new one recognises the rows."""
    for table in _SHARE_TABLES:
        # security-exempt: the table names are this module's literal _SHARE_TABLES
        conn.execute(f"DELETE FROM {table}")
    for key in _SHARE_KEYS:
        conn.execute("DELETE FROM sync_meta WHERE key = ?", (key,))
