"""Which shared rows are alive, and under what: the same answer in every copy.

Both questions are answered from the shared state alone, which every copy ends up
holding in full, so the order the changes arrived in cannot matter.

- A row is deleted when one deletion of it knew every change made to it. A deletion
  carries what its author had read of each copy; a row carries the newest change of
  each copy to it (a comment counts as a change to its task, a subtask to its parent).
- A task with a living subtask lives.
- A loop of moves is cut at its oldest one.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Graph:
    """Every living task with the parent it is shown under, and the other rows not deleted on their own."""

    parents: dict[str, str | None]
    cut: frozenset[str]
    deleted: frozenset[str]

    def alive(self, kind: str, uid: str, task_uid: str | None) -> bool:
        if kind == "task":
            return uid in self.parents
        return uid not in self.deleted and (task_uid is None or task_uid in self.parents)


def knew(seen: dict[str, int], touch: dict[str, int]) -> bool:
    """Whether a deletion's author had read every change in ``touch``."""
    return all(clock <= seen.get(peer, 0) for peer, clock in touch.items())


def _deleted(conn: sqlite3.Connection) -> frozenset[str]:
    touches: dict[str, dict[str, int]] = {}
    for r in conn.execute("SELECT * FROM sync_touch WHERE uid IN (SELECT uid FROM sync_tombs)").fetchall():
        touches.setdefault(r["uid"], {})[r["peer"]] = int(r["clock"])
    tombs = conn.execute("SELECT uid, seen FROM sync_tombs").fetchall()
    return frozenset(r["uid"] for r in tombs if knew(json.loads(r["seen"]), touches.get(r["uid"], {})))


def _cut_loops(conn: sqlite3.Connection, parents: dict[str, str | None]) -> frozenset[str]:
    """Take the oldest move out of each loop."""
    cut: set[str] = set()
    settled: set[str] = set()
    for start in sorted(parents):
        path: list[str] = []
        on_path: set[str] = set()
        at: str | None = start
        while at is not None and at in parents and at not in settled and at not in on_path:
            path.append(at)
            on_path.add(at)
            at = parents[at]
        if at is not None and at in on_path:
            oldest = min(path[path.index(at):], key=lambda uid: _moved_at(conn, uid))
            parents[oldest] = None
            cut.add(oldest)
        settled.update(path)
    return frozenset(cut)


def _moved_at(conn: sqlite3.Connection, uid: str) -> tuple[int, str]:
    row = conn.execute("SELECT clocks FROM sync_rows WHERE uid = ?", (uid,)).fetchone()
    stamp: list[Any] = json.loads(row["clocks"]).get("parent") or [0, ""]
    return (int(stamp[0]), str(stamp[1]))


def build(conn: sqlite3.Connection) -> Graph:
    """The shared state's answer, as it is in this transaction."""
    deleted = _deleted(conn)
    shared = {
        r["uid"]: r["parent"] for r in conn.execute("SELECT uid, parent FROM sync_rows WHERE kind = 'task'").fetchall()
    }
    alive = {uid for uid in shared if uid not in deleted}
    for uid in list(alive):
        above = shared[uid]
        while above in shared and above not in alive:
            alive.add(above)
            above = shared[above]
    parents = {uid: shared[uid] if shared[uid] in alive else None for uid in alive}
    return Graph(parents, _cut_loops(conn, parents), deleted)
