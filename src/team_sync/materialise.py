"""The local tables brought to the shared state: rows that came or went, parents, fields.

Local edits are numbered first in the same transaction, so nothing here can undo one
that has not been recorded. A value this copy cannot show (a member it does not list,
a parent still on its way) keeps the local value and is held, so it is not taken for
an edit later.
"""

from __future__ import annotations

import sqlite3

from src.core import clock as process_clock
from src.tasks import shared_rows
from src.team_sync import graph, store, writes
from src.team_sync.capture import capture
from src.team_sync.state import KINDS, ORIGIN_NAMES, Members, load, nobodys, shared_fields

#: The two sides of a flagged deletion, as the Conflicts list stores them.
KEPT, DELETED = "kept", "deleted"
#: How many rows one transaction settles, so a tap never waits long for the write lock.
CHUNK = 200


class Materialiser:
    """Settles one database; ``touched`` collects the local tasks that changed."""

    def __init__(self, conn: sqlite3.Connection, me: str, members: Members) -> None:
        self.conn = conn
        self.me = me
        self.members = members
        self.touched: set[int] = set()

    def run(self) -> None:
        """Settle everything, a chunk per transaction."""
        while True:
            with store.write(self.conn) as tx:
                capture(tx, self.me, self.members)
                more = self._chunk(tx)
            if self.touched:
                shared_rows.notify(self.touched)
                self.touched = set()
            if not more:
                return
            store.let_others_write()

    def _chunk(self, tx: sqlite3.Connection) -> bool:
        changed = [r["uid"] for r in tx.execute("SELECT uid FROM sync_changed").fetchall()]
        held = {h.uid for h in store.all_held(tx)}
        if not changed and not held:
            return False
        found = graph.build(tx)
        missing, gone = self._presence(tx, found)
        self._create(tx, missing[:CHUNK])
        self._parents(tx, found)
        self._delete(tx, gone[:CHUNK])
        waiting = max(len(missing), len(gone)) > CHUNK
        settled = changed if not waiting else []
        for uid in {*settled[:CHUNK], *held}:
            self._fields(tx, uid, found)
        self._flag(tx, settled[:CHUNK], found)
        tx.executemany("DELETE FROM sync_changed WHERE uid = ?", [(uid,) for uid in settled[:CHUNK]])
        return waiting or len(settled) > CHUNK

    # ---- rows ---------------------------------------------------------------------------

    def _presence(self, tx: sqlite3.Connection, found: graph.Graph) -> tuple[list[str], list[tuple[str, str]]]:
        """Living rows with no local one, in the order they depend on each other; local rows no longer alive."""
        missing: list[str] = []
        gone: list[tuple[str, str]] = []
        for kind in KINDS:
            table = shared_rows.TABLES[kind]
            # security-exempt: the table comes from the fixed TABLES map; values are bound
            here = {r["uid"] for r in tx.execute(f"SELECT uid FROM {table} WHERE uid IS NOT NULL").fetchall()}
            for r in tx.execute("SELECT uid, task_uid FROM sync_rows WHERE kind = ?", (kind,)).fetchall():
                alive = found.alive(kind, r["uid"], r["task_uid"])
                if alive and r["uid"] not in here:
                    missing.append(r["uid"])
                elif not alive and r["uid"] in here:
                    gone.append((kind, r["uid"]))
        return missing, gone

    def _create(self, tx: sqlite3.Connection, missing: list[str]) -> None:
        """Make the local rows of these shared ones."""
        for uid in missing:
            row = store.get_row(tx, uid)
            assert row is not None  # read from the same table in this transaction
            row_id = writes.create(
                tx, row.kind, row.uid, row.task_uid, row.data, row.info, self.members, ts=process_clock.now_iso(),
            )
            if row.kind == "task":
                self._put_back(tx, row, row_id)
                self.touched.add(row_id)
            self._hold(tx, row)

    def _put_back(self, tx: sqlite3.Connection, row: store.Row, row_id: int) -> None:
        """What hung on a task here when it was deleted, for one that came back."""
        kept = store.take_trash(tx, row.uid)
        shared_rows.put_back(tx, row_id, kept)
        if kept.get("issue_refs"):
            shared_rows.update(tx, "task", row_id, {"type": "coding"})
        if not kept:
            shared_rows.log(tx, row_id, row.info.get("by") or "sync", "created", None, row.data.get("title"))
        tombs = store.tombs(tx, row.uid)
        if any(t.peer == self.me and store.flag_once(tx, t) for t in tombs):
            saved_by = _unknown_to(tombs, store.get_touch(tx, row.uid))
            store.put_conflict(tx, row.uid, "", "delete", mine=DELETED, theirs=KEPT, peer=saved_by)

    def _hold(self, tx: sqlite3.Connection, row: store.Row) -> None:
        local = load(tx, row.kind, row.uid)
        if local is None:
            return
        mine = shared_fields(row.kind, local, self.members)
        for name in row.settled_fields():
            if mine[name] != row.data.get(name) and not nobodys(name, local, row.data.get(name)):
                store.put_held(tx, row.uid, name, mine[name], row.data.get(name))
        if row.kind in ("comment", "link"):
            self.touched.add(int(local["task_id"]))

    def _delete(self, tx: sqlite3.Connection, gone: list[tuple[str, str]]) -> None:
        for kind, uid in gone:
            local = load(tx, kind, uid)
            store.forget_row_notes(tx, uid)
            if local is None:
                continue  # went with its task
            if kind == "task":
                self.touched |= {int(local["id"])} | ({int(local["parent_id"])} if local["parent_id"] else set())
            elif kind in ("comment", "link"):
                self.touched.add(int(local["task_id"]))
            shared_rows.delete(tx, kind, int(local["id"]))

    # ---- parents ------------------------------------------------------------------------

    def _parents(self, tx: sqlite3.Connection, found: graph.Graph) -> None:
        """Every living task under the parent the graph shows it under."""
        rows = tx.execute("SELECT id, uid, parent_id FROM tasks WHERE uid IS NOT NULL").fetchall()
        ids = {r["uid"]: int(r["id"]) for r in rows}
        for r in rows:
            uid = r["uid"]
            if uid not in found.parents:
                continue
            wanted = found.parents[uid]
            target = ids.get(wanted) if wanted is not None else None
            if r["parent_id"] != target:
                shared_rows.update(tx, "task", ids[uid], {"parent_id": target})
                shared_rows.log(tx, ids[uid], "sync", "parent", r["parent_id"], target)
                self.touched |= {i for i in (ids[uid], r["parent_id"], target) if i is not None}
            if uid in found.cut:
                self._hold_cut(tx, uid, wanted)

    def _hold_cut(self, tx: sqlite3.Connection, uid: str, shown: str | None) -> None:
        """Remember a move cut out of a loop, so it applies once the loop is gone; list it the first time."""
        known = store.get_row(tx, uid)
        if known is None:
            return
        wanted = known.data.get("parent")
        if not any(h.uid == uid and h.name == "parent" and h.remote == wanted for h in store.all_held(tx)):
            store.put_conflict(
                tx, uid, "parent", "cycle", mine=shown, theirs=wanted, peer=known.stamp("parent")[1],
            )
        store.put_held(tx, uid, "parent", shown, wanted)

    # ---- fields -------------------------------------------------------------------------

    def _fields(self, tx: sqlite3.Connection, uid: str, found: graph.Graph) -> None:
        """Every field of one row at its shared value, or held."""
        known = store.get_row(tx, uid)
        local = load(tx, known.kind, uid) if known is not None else None
        if known is None or local is None:
            return
        mine, row_id = shared_fields(known.kind, local, self.members), int(local["id"])
        for name in known.settled_fields():
            value = known.data.get(name)
            if mine[name] == value or nobodys(name, local, value):
                store.drop_held(tx, uid, name)
                continue
            if name == "parent":  # written with the rest of the tree
                store.put_held(tx, uid, name, mine[name], value)
                continue
            try:
                # Naming who made a task is no work on the task.
                at = "" if name in ORIGIN_NAMES else process_clock.now_iso()
                writes.write_field(tx, known.kind, row_id, name, value, self.members, updated_at=at)
            except (writes.NotHere, sqlite3.IntegrityError):
                store.put_held(tx, uid, name, mine[name], value)
                continue
            store.drop_held(tx, uid, name)
            if known.kind == "task" and name != "done_at":
                who = (known.info.get("who") or {}).get(name)
                shared_rows.log(tx, row_id, who or "sync", name, mine[name], value)
            self.touched |= {row_id} if known.kind == "task" else set()
            if known.kind in ("comment", "link"):
                self.touched.add(int(local["task_id"]))

    def _flag(self, tx: sqlite3.Connection, changed: list[str], found: graph.Graph) -> None:
        """List a deletion that met a change of ours it had not read."""
        for uid in changed:
            ours = store.get_touch(tx, uid).get(self.me, 0)
            for tomb in store.tombs(tx, uid):
                if tomb.peer != self.me and uid in found.parents and ours > tomb.seen.get(self.me, 0):
                    if store.flag_once(tx, tomb):
                        store.put_conflict(tx, uid, "", "delete", mine=KEPT, theirs=DELETED, peer=tomb.peer)


def _unknown_to(tombs: list[store.Tomb], touch: dict[str, int]) -> str:
    """A copy whose change no deletion had read."""
    return next(
        (peer for peer, clock in sorted(touch.items()) if any(clock > t.seen.get(peer, 0) for t in tombs)), "",
    )

