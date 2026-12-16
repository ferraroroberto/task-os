"""A local row as the fields every copy shares.

A shared value never holds a local integer id: a parent and a contact are their
uid, the owner is the member's name.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from src.members.people import IMPLICIT_PERSON
from src.tasks.schema import DEFAULT_ACTOR

TASK_FIELDS = (
    "title", "type", "status", "priority", "due", "starts", "recurrence", "recurrence_anchor",
    "recurrence_interval", "description", "folder_ref", "next_action", "code", "done_at",
    "parent", "person", "owner", "created_by",
)
#: The fields that travel, per kind, in the order the kinds depend on each other.
FIELDS: dict[str, tuple[str, ...]] = {
    "person": ("name", "email"), "task": TASK_FIELDS, "comment": ("body", "author"), "link": ("url", "label", "kind"),
}
KINDS = tuple(FIELDS)
#: Who made a row: the field, and the key of :func:`row_info` its first value comes from.
#: It is sent when someone sets it, never because two copies read a nameless row
#: differently, so a row nobody reassigned keeps what each copy has.
ORIGIN: dict[str, dict[str, str]] = {"comment": {"author": "author"}, "task": {"created_by": "by"}}
ORIGIN_NAMES = frozenset(name for names in ORIGIN.values() for name in names)
#: The task fields held in a column of another name.
COLUMN = {"parent": "parent_id", "person": "person_id"}

_SQL = {
    "person": "SELECT c.* FROM people c",
    "task": (
        "SELECT c.*, p.uid AS parent_uid, pe.uid AS person_uid FROM tasks c"
        " LEFT JOIN tasks p ON p.id = c.parent_id LEFT JOIN people pe ON pe.id = c.person_id"
    ),
    "comment": "SELECT c.*, t.uid AS owner_uid FROM comments c JOIN tasks t ON t.id = c.task_id",
    "link": "SELECT c.*, t.uid AS owner_uid FROM links c JOIN tasks t ON t.id = c.task_id",
}


@dataclass(frozen=True)
class Members:
    """This install's members, and the name other copies know it by."""

    people: tuple[tuple[str, str], ...]
    sync_name: str

    @classmethod
    def build(cls, people: Sequence[tuple[str, str]], sync_name: str) -> Members:
        return cls(tuple(people), sync_name)

    @property
    def nameless(self) -> bool:
        """No members listed: a task nobody owns stays nobody's, in every copy."""
        return self.people == ((IMPLICIT_PERSON.id, IMPLICIT_PERSON.name),)

    def name_of(self, member_id: str | None) -> str | None:
        if self.nameless and member_id in (None, IMPLICIT_PERSON.id):
            return None
        wanted = member_id or self.people[0][0]
        return next((name for pid, name in self.people if pid == wanted), wanted)

    def id_of(self, name: str) -> str | None:
        folded = name.strip().casefold()
        return next((pid for pid, label in self.people if label.strip().casefold() == folded), None)

    def author(self, name: str | None) -> str:
        """An author name that still says who it was in another copy."""
        return self.sync_name if not name or name == DEFAULT_ACTOR else name


def shared_fields(kind: str, row: sqlite3.Row, members: Members) -> dict[str, Any]:
    """The shared fields of a row read by :func:`load` or :func:`load_all`."""
    if kind != "task":
        fields = {f: row[f] for f in FIELDS[kind]}
        return fields | {f: members.author(fields[f]) for f in ORIGIN.get(kind, {})}
    out = {f: row[f] for f in TASK_FIELDS if f not in ("parent", "person", "owner")}
    out["parent"] = row["parent_uid"]
    out["person"] = row["person_uid"]
    out["owner"] = members.name_of(row["owner"])
    out["created_by"] = members.author(row["created_by"])
    return out


def nobodys(name: str, local: sqlite3.Row, shared: Any) -> bool:
    """Whether this is the owner of a task nobody owns, here and in the shared state. It
    reads as this install's own, so naming the install must not turn it into an edit."""
    return name == "owner" and shared is None and local["owner"] is None


def load(conn: sqlite3.Connection, kind: str, uid: str) -> sqlite3.Row | None:
    """The local row with this uid, with what :func:`shared_fields` needs joined in."""
    # security-exempt: _SQL holds this module's constant SELECTs; the uid is bound
    row: sqlite3.Row | None = conn.execute(f"{_SQL[kind]} WHERE c.uid = ?", (uid,)).fetchone()
    return row


def load_all(conn: sqlite3.Connection, kind: str) -> list[sqlite3.Row]:
    """Every local row of a kind, oldest first."""
    # security-exempt: _SQL holds this module's constant SELECTs
    return conn.execute(f"{_SQL[kind]} ORDER BY c.id").fetchall()


def task_uid_of(kind: str, row: sqlite3.Row) -> str | None:
    """The task a comment or a link hangs on."""
    return str(row["owner_uid"]) if kind in ("comment", "link") else None


def row_info(kind: str, row: sqlite3.Row, members: Members) -> dict[str, Any]:
    """What a new row carries beside its shared fields: who made it and when."""
    if kind == "task":
        return {"by": members.author(row["created_by"]), "at": row["created_at"]}
    if kind == "comment":
        return {"author": members.author(row["author"]), "ts": row["ts"]}
    return {}
