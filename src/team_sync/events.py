"""One shared change, and its one-line JSON form.

``clock`` orders every change: it is at least the wall clock in milliseconds and
always above every clock this copy has seen, so a change made after another was
read sorts after it. The higher ``(clock, peer)`` wins a field everywhere, whatever
order the changes arrive in. ``base`` is the clock of the value a change replaced,
which tells a copy whether the author had seen its own. ``seen`` on a deletion is
the newest clock of each copy its author had read, so anything past it is an edit
the deletion did not know.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from src.team_sync.state import ORIGIN_NAMES

VERSION = 1
#: The format of an edit to who made a row. A copy that cannot apply one must stop there
#: and say so: passing over it would leave that copy with the old name for good.
ORIGIN_VERSION = 2

#: The operations a queue may carry.
OPS = frozenset({
    "person.add", "person.set", "person.remove",
    "task.create", "task.set", "task.delete",
    "comment.add", "comment.set", "comment.remove",
    "link.add", "link.set", "link.remove",
})


class NewerVersion(ValueError):
    """A line written by a later task-os than this one can read."""


@dataclass(frozen=True)
class Event:
    """One change. ``task`` is the owning task's uid on a comment or a link."""

    op: str
    uid: str
    clock: int
    peer: str
    seq: int = 0
    ts: str = ""
    name: str | None = None
    old: Any = None
    new: Any = None
    base: int = 0
    seen: dict[str, int] = field(default_factory=dict)
    task: str | None = None
    by: str | None = None

    @property
    def kind(self) -> str:
        return self.op.partition(".")[0]

    @property
    def verb(self) -> str:
        return self.op.partition(".")[2]

    @property
    def version(self) -> int:
        """The oldest format whose readers can apply this change."""
        return ORIGIN_VERSION if self.verb == "set" and self.name in ORIGIN_NAMES else VERSION

    @property
    def stamp(self) -> tuple[int, str]:
        return (self.clock, self.peer)

    def to_line(self) -> str:
        body = {
            "v": self.version, "peer": self.peer, "seq": self.seq, "ts": self.ts, "op": self.op, "uid": self.uid,
            "field": self.name, "old": self.old, "new": self.new,
            "clock": self.clock, "base": self.base, "seen": self.seen, "task": self.task, "by": self.by,
        }
        return json.dumps(body, ensure_ascii=False)


def parse_line(raw: bytes | str) -> Event | None:
    """The event on one line, ``None`` when the line is not one (a torn write)."""
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    version = body.get("v")
    if isinstance(version, int) and version > ORIGIN_VERSION:
        raise NewerVersion(f"a change was written by a newer version of task-os (format {version})")
    op, uid, peer = body.get("op"), body.get("uid"), body.get("peer")
    seq, clock = body.get("seq"), body.get("clock")
    if version not in (VERSION, ORIGIN_VERSION) or op not in OPS:
        return None
    if not (isinstance(uid, str) and isinstance(peer, str)):
        return None
    if not (isinstance(seq, int) and isinstance(clock, int)):
        return None
    return Event(
        op=op, uid=uid, clock=clock, peer=peer, seq=seq, ts=str(body.get("ts", "")), name=body.get("field"),
        old=body.get("old"), new=body.get("new"), base=int(body.get("base") or 0), seen=dict(body.get("seen") or {}),
        task=body.get("task"), by=body.get("by"),
    )
