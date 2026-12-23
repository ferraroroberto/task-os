"""Several copies of task-os in one process, each with its own database, sharing a temp folder."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from src import tasks_repo as repo
from src.core.db import connect, init_db
from src.team_sync import conflicts, store
from src.team_sync.engine import Engine, Report

PEOPLE = [("me", "Me")]


class Copy:
    """One person's copy: a database, and the engine that syncs it."""

    def __init__(self, base: Path, share: Path, name: str, people: list[tuple[str, str]] | None = None) -> None:
        home = base / name.lower()
        home.mkdir(parents=True, exist_ok=True)
        share.mkdir(exist_ok=True)
        self.db = home / "tasks.db"
        init_db(self.db)
        self.conn: sqlite3.Connection = connect(self.db)
        self.engine = Engine(self.db, str(share), name, people or PEOPLE)

    def sync(self) -> Report:
        return self.engine.cycle(self.conn)

    def make(self, title: str, **fields: Any) -> int:
        return int(repo.create_task(self.conn, title, **fields)["id"])

    def id_of(self, title: str) -> int:
        row = self.conn.execute("SELECT id FROM tasks WHERE title = ?", (title,)).fetchone()
        assert row is not None, f"no task {title!r} in this copy"
        return int(row["id"])

    def edit(self, title: str, /, **changes: Any) -> None:
        time.sleep(0.005)  # a later edit has a later clock
        repo.update_task(self.conn, self.id_of(title), **changes)

    def get(self, title: str) -> dict[str, Any]:
        return repo.get_task(self.conn, self.id_of(title))

    def titles(self) -> list[str]:
        return sorted(r["title"] for r in self.conn.execute("SELECT title FROM tasks"))

    def conflicts(self) -> list[dict[str, Any]]:
        return conflicts.listing(self.conn)

    def choose(self, choice: str) -> None:
        conflicts.resolve(self.conn, self.conflicts()[0]["id"], choice, self.engine.members)

    @property
    def peer(self) -> str:
        return store.get_meta(self.conn, "peer")

    def unsent(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) AS n FROM sync_outbox WHERE batch IS NULL").fetchone()["n"])

    def shared(self) -> dict[str, Any]:
        """Every row's shared fields, by uid: equal in two copies that agree.

        Who made a row counts once someone set it; before, a nameless one is each copy's own.
        """
        from src.team_sync.state import KINDS, load_all, shared_fields

        out: dict[str, Any] = {}
        for kind in KINDS:
            for r in load_all(self.conn, kind):
                known = store.get_row(self.conn, r["uid"])
                fields = shared_fields(kind, r, self.engine.members)
                out[r["uid"]] = {n: fields[n] for n in (known.settled_fields() if known else fields)}
        return out


def settle(*copies: Copy, rounds: int = 3) -> None:
    """Sync every copy until nothing more moves."""
    for _ in range(rounds):
        for copy in copies:
            copy.sync()


def same(*copies: Copy) -> None:
    """Every copy holds the same rows with the same shared values."""
    first = copies[0].shared()
    for other in copies[1:]:
        theirs = other.shared()
        for uid in first.keys() | theirs.keys():
            mine, them = dict(first.get(uid) or {}), dict(theirs.get(uid) or {})
            for fields in (mine, them):
                fields.pop("type", None)  # an issue, and so a coding task, stays in its own copy
            assert mine == them, f"copies differ on {uid}"


def batches(share: Path, copy: Copy) -> list[Path]:
    return sorted((share / "task-os-sync" / "queue" / copy.peer).rglob("*.jsonl"))
