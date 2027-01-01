"""One sync cycle, against one database and one shared folder.

Local edits are numbered first, then the other copies' changes are applied, then
ours are sent. Every step is safe to repeat and safe to stop after: a batch is
numbered before it is written, a reader remembers how far it got in the transaction
that applied the change, and a change already applied is skipped.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from src.core import clock as process_clock
from src.core.db import connect
from src.markdown_mirror.backup import copy_database
from src.runtime import files as runtime_files
from src.sharing.settings import KEEP_DAYS_DEFAULT
from src.team_sync import retire, snapshot, store, triggers
from src.team_sync.capture import capture, fill_uids, reconcile
from src.team_sync.events import Event, NewerVersion, parse_line
from src.team_sync.housekeeping import Folder, count, prune, read_of
from src.team_sync.materialise import Materialiser
from src.team_sync.merge import Merger
from src.team_sync.share import NotConfirmed, Share, sha256_of
from src.team_sync.state import Members

logger = logging.getLogger(__name__)

#: How many changes one batch carries at most.
BATCH_EVENTS = 500
#: How many of this copy's own batches are kept locally and checked on the share at the first cycle.
KEEP_BATCHES = 20
KEEP_BACKUPS = 5
#: A copy publishes a new snapshot after this many changes since its last one; its newest few are kept.
SNAPSHOT_EVENTS, KEEP_SNAPSHOTS = 500, 2
#: An unchanged heartbeat is written again after this long.
HEARTBEAT_SECONDS = 600
#: The folder is listed, and old batches removed, no more often than this.
TIDY_SECONDS = 600


@dataclass
class Report:
    """What one cycle did. ``problem`` is why something could not be confirmed, else ``""``."""

    applied: int = 0
    sent: int = 0
    problem: str = ""


@dataclass
class Reading:
    """What was read of the others in one cycle."""

    applied: int = 0
    problem: str = ""
    clocks: dict[str, int] = field(default_factory=dict)
    others: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Every other copy's heartbeat as read, ``None`` for one that has none.
    beats: dict[str, dict[str, Any] | None] = field(default_factory=dict)


def slug(name: str) -> str:
    """A name as the readable part of a copy's id."""
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:24] or "copy"


def _new_peer(name: str) -> str:
    return f"{slug(name)}-{uuid.uuid4().hex[:8]}"


class Engine:
    """Syncs the database at ``db_file`` with the copies sharing ``folder``."""

    def __init__(
        self, db_file: Path, folder: str, name: str, people: Sequence[tuple[str, str]],
        *, keep_days: int = KEEP_DAYS_DEFAULT, touch: Callable[[], None] | None = None,
    ) -> None:
        self.db_file = db_file
        self.folder = folder
        self.name = name
        self.members = Members.build(people, name)
        self.share = Share(folder, touch=touch)
        self.work_dir = db_file.parent / "team-sync"
        self.keep_days = keep_days
        self._checked = False
        self._tidied: float | None = None
        #: What is on the share, as last counted; ``None`` = not established.
        self.counted: Folder | None = None
        #: Every other copy as last read: its id, its name, when it last synced and whether it is retired.
        self.others: list[dict[str, Any]] | None = None
        #: The mark of each other copy's heartbeat as last read: what a retirement records of it.
        self.marks: dict[str, str] = {}
        #: Whether the block was switched off while a call to the share was still out.
        self.cancelled: Callable[[], bool] = lambda: False

    def connect(self) -> sqlite3.Connection:
        """A connection to this copy's database."""
        return connect(self.db_file)

    def cycle(self, conn: sqlite3.Connection) -> Report:
        """Number local edits, read the others, send ours. ``OSError`` = the share does not respond."""
        report = Report()
        self._join(conn)
        self._check_identity(conn)
        me = store.get_meta(conn, "peer")
        self._watch(conn, me)
        with store.write(conn) as tx:
            capture(tx, me, self.members)
        self._check_sent(conn, me)
        reading = Reading()
        self._bootstrap(conn, me, reading)
        self._pull(conn, me, reading)
        with store.write(conn) as tx:
            Merger(tx, me).parked()
        Materialiser(conn, me, self.members).run()
        self._have_read(conn, reading.clocks)
        retire.readmit(conn, reading.beats)
        report.problem, report.applied = reading.problem, reading.applied
        report.sent = self._push(conn, me)
        me = store.get_meta(conn, "peer")
        self._publish(conn, me)
        self._heartbeat(conn, me)
        with store.write(conn) as tx:
            store.set_meta(tx, "last_pull", process_clock.now_iso())
        gone = retire.standing(reading.beats, retire.own(conn))
        self.others = [{**other, "retired": peer in gone} for peer, other in reading.others.items()]
        self.marks = {peer: retire.mark(beat) for peer, beat in reading.beats.items() if beat is not None}
        self._tidy(conn, me)
        return report

    def _still_wanted(self) -> None:
        """A share that answered late must not put the triggers back after a switch-off."""
        if self.cancelled():
            raise NotConfirmed("switched off")

    # ---- joining ------------------------------------------------------------------------

    def _join(self, conn: sqlite3.Connection) -> None:
        """Meet the share: the first time, or after the folder setting changed.

        This copy's own rows are kept and announced to the others, never replaced.
        """
        known = store.get_meta(conn, "share_id")
        same_folder = store.get_meta(conn, "folder") == self.folder
        share_id = self.share.open(may_create=not (known and same_folder))
        if share_id == known:
            if not same_folder:
                with store.write(conn) as tx:
                    store.set_meta(tx, "folder", self.folder)
            return
        self._still_wanted()
        self._backup()
        with store.write(conn) as tx:
            store.forget_share(tx)
            me = _new_peer(self.name)
            store.set_meta(tx, "share_id", share_id)
            store.set_meta(tx, "folder", self.folder)
            store.set_meta(tx, "peer", me)
            fill_uids(tx, first_time=not store.get_meta(tx, "seeded"))
            store.set_meta(tx, "seeded", 1)
            triggers.install(tx)
            reconcile(tx, me, self.members, joining=True)
        logger.info("✅ team sync: joined a shared folder")

    def _watch(self, conn: sqlite3.Connection, me: str) -> None:
        """Put the triggers back when they are not all there, and record what they missed meanwhile."""
        if triggers.complete(conn):
            return
        self._still_wanted()
        with store.write(conn) as tx:
            fill_uids(tx, first_time=False)
            triggers.install(tx)
            reconcile(tx, me, self.members, joining=False)

    def _check_identity(self, conn: sqlite3.Connection) -> None:
        """A database restored from a backup, or copied to another PC, must not write as its other self.

        The share then knows changes of this copy that the database does not. Those
        are read like any other copy's, and this one goes on under a new id.
        """
        me, seq = store.get_meta(conn, "peer"), store.get_int(conn, "seq")
        beat = self.share.read_peer(me)
        # With no heartbeat of its own left, what the others read of it still tells.
        known = int(beat.get("seq", 0)) if beat is not None else max(
            (read_of(self.share.read_peer(peer), me) for peer in self.share.peers()), default=0,
        )
        if known <= seq:
            return
        self._become_new(conn)

    def _become_new(self, conn: sqlite3.Connection) -> None:
        """Go on under a new id: the old one is read like any other copy from here, and what
        was not sent yet is sent again. A change sent twice is the same change."""
        logger.warning("⚠️ team sync: another database writes as this one; continuing as a new copy")
        with store.write(conn) as tx:
            rows = tx.execute("SELECT line FROM sync_outbox WHERE batch IS NULL ORDER BY seq").fetchall()
            me, seq = store.get_meta(tx, "peer"), store.get_int(tx, "seq") - len(rows)
            store.put_cursor(tx, me, store.Cursor(seq, store.get_int(tx, "batch"), store.get_int(tx, "clock")))
            tx.execute("DELETE FROM sync_outbox")
            fresh = _new_peer(self.name)
            events = [e for e in (parse_line(r["line"]) for r in rows) if e is not None]
            for number, event in enumerate(events, start=1):
                line = replace(event, peer=fresh, seq=number).to_line()
                tx.execute("INSERT INTO sync_outbox(seq, line) VALUES (?, ?)", (number, line))
            store.set_meta(tx, "seq", len(events))
            store.set_meta(tx, "batch", 0)
            store.set_meta(tx, "peer", fresh)
            store.set_meta(tx, "bootstrapped", fresh)  # it has read positions of its own already
            tx.execute("DELETE FROM sync_meta WHERE key IN ('snapshot', 'snapshot_at', 'beat', 'beat_at')")

    # ---- reading ------------------------------------------------------------------------

    def _pull(self, conn: sqlite3.Connection, me: str, reading: Reading) -> None:
        """Merge every other copy's new batches into the shared state."""
        for peer in self.share.peers():
            if peer == me:
                continue
            problem = self._pull_peer(conn, me, peer, reading)
            if problem and self._catch_up(conn, me, peer, reading):
                problem = self._pull_peer(conn, me, peer, reading)
            reading.problem = problem or reading.problem

    def _pull_peer(self, conn: sqlite3.Connection, me: str, peer: str, reading: Reading) -> str:
        """One copy's batches, in order; its heartbeat says how far they go, so nothing is listed.

        :returns: why one could not be read, else ``""``.
        """
        beat = self.share.read_peer(peer)
        reading.beats[peer] = beat
        if beat is not None:
            reading.others[peer] = {
                "peer": peer, "name": str(beat.get("name") or peer), "seen": str(beat.get("seen") or ""),
            }
        last = int((beat or {}).get("batch", 0))
        start = store.cursors(conn).get(peer, store.Cursor()).batch
        for number in range(start + 1, last + 1):
            try:
                events = self.share.read_batch(peer, number)
            except (NotConfirmed, NewerVersion) as exc:
                # security-exempt: NotConfirmed and NewerVersion carry this module's own notices, written for Settings; no path or OS error
                return str(exc)
            if events is None:
                return "a batch of changes on the share has not arrived yet"
            if not self._merge_batch(conn, me, peer, number, events, reading):
                return "some changes of another copy are missing on the share"
            if number < last:
                store.let_others_write()
        return ""

    def _merge_batch(
        self, conn: sqlite3.Connection, me: str, peer: str, number: int, events: list[Event], reading: Reading,
    ) -> bool:
        """A batch, with the reader's position, in one transaction; ``False`` when a change before it is missing."""
        with store.write(conn) as tx:
            capture(tx, me, self.members)
            cursor = store.cursors(tx).get(peer, store.Cursor())
            fresh = [e for e in events if e.seq > cursor.last_seq]
            if [e.seq for e in fresh] != list(range(cursor.last_seq + 1, cursor.last_seq + 1 + len(fresh))):
                return False
            merger = Merger(tx, me)
            for event in fresh:
                merger.event(event)
            seq = fresh[-1].seq if fresh else cursor.last_seq
            store.put_cursor(tx, peer, store.Cursor(seq, number, cursor.clock))
        reading.applied += len(fresh)
        reading.clocks[peer] = max([reading.clocks.get(peer, 0), *(e.clock for e in events)])
        return True

    # ---- snapshots ----------------------------------------------------------------------

    def _offers(self, me: str) -> list[snapshot.Offer]:
        """Every other copy's newest snapshot, the fullest first."""
        found = [snapshot.offer_of(p, self.share.read_peer(p)) for p in self.share.peers() if p != me]
        return sorted([o for o in found if o is not None], key=lambda o: -o.size)

    def _bootstrap(self, conn: sqlite3.Connection, me: str, reading: Reading) -> None:
        """The first time, start from a snapshot rather than from everyone's whole queue."""
        if store.get_meta(conn, "bootstrapped") == me:
            return
        if not store.cursors(conn):
            for offer in self._offers(me):
                if self._adopt(conn, me, offer, reading):
                    break
        with store.write(conn) as tx:
            store.set_meta(tx, "bootstrapped", me)

    def _catch_up(self, conn: sqlite3.Connection, me: str, peer: str, reading: Reading) -> bool:
        """Take over a snapshot that holds the batch this copy cannot read; ``False`` when there is none."""
        wanted = store.cursors(conn).get(peer, store.Cursor()).batch + 1
        for offer in self._offers(me):
            if offer.covers(peer, wanted) and self._adopt(conn, me, offer, reading):
                return True
        return False

    def _adopt(self, conn: sqlite3.Connection, me: str, offer: snapshot.Offer, reading: Reading) -> bool:
        """Merge a snapshot and move past what it contains; ``False`` when it cannot be read."""
        local = self._work_file(f"fetched-{uuid.uuid4().hex[:8]}.db")
        try:
            self.share.fetch_snapshot(offer.name, offer.sha256, local)
            self._backup()
            snapshot.merge(conn, me, local)
        except (OSError, NotConfirmed, sqlite3.DatabaseError):
            logger.warning("⚠️ team sync: a snapshot could not be used")
            return False
        finally:
            local.unlink(missing_ok=True)
        with store.write(conn) as tx:
            read = store.cursors(tx)
            for peer, given in offer.cursors.items():
                known = read.get(peer, store.Cursor())
                if peer != me and given.last_seq > known.last_seq:
                    store.put_cursor(tx, peer, store.Cursor(given.last_seq, max(given.batch, known.batch), known.clock))
                    reading.clocks[peer] = max(reading.clocks.get(peer, 0), given.clock)
        reading.applied += 1
        logger.info("✅ team sync: took over another copy's snapshot")
        return True

    def _publish(self, conn: sqlite3.Connection, me: str) -> None:
        """This copy's own snapshot, when enough has changed since its last one."""
        held = store.get_int(conn, "seq") + sum(c.last_seq for c in store.cursors(conn).values())
        published = store.get_meta(conn, "snapshot")
        if not held or (published and held - store.get_int(conn, "snapshot_at") < SNAPSHOT_EVENTS):
            return
        local = self._work_file(f"built-{uuid.uuid4().hex[:8]}.db")
        try:
            read = snapshot.build(conn, me, local)
            if read is None:
                return  # an edit is on its way out; the next cycle is soon enough
            # Numbered, so the newest is known by its name however fast they follow each other.
            number = store.get_int(conn, "snapshot_n") + 1
            name = f"{me}-{number:08d}-{uuid.uuid4().hex[:8]}.db"
            digest = sha256_of(local)
            self.share.put_snapshot(local, name)
            self.share.drop_old_snapshots(me, KEEP_SNAPSHOTS)
        finally:
            local.unlink(missing_ok=True)
        with store.write(conn) as tx:
            store.set_meta(tx, "snapshot", store.dumps({"name": name, "sha256": digest, "cursors": read}))
            store.set_meta(tx, "snapshot_at", held)
            store.set_meta(tx, "snapshot_n", number)

    def _have_read(self, conn: sqlite3.Connection, clocks: dict[str, int]) -> None:
        """What was merged now shows in the local tables, so a deletion made from here on has seen it."""
        with store.write(conn) as tx:
            read = store.cursors(tx)
            for peer, clock in clocks.items():
                cursor = read[peer]
                store.put_cursor(tx, peer, store.Cursor(cursor.last_seq, cursor.batch, max(cursor.clock, clock)))

    # ---- sending ------------------------------------------------------------------------

    def _push(self, conn: sqlite3.Connection, me: str) -> int:
        """Write what is not on the share yet as new batches.

        :returns: how many changes were sent.
        """
        sent = 0
        while rows := conn.execute(
            "SELECT seq, line FROM sync_outbox WHERE batch IS NULL ORDER BY seq LIMIT ?", (BATCH_EVENTS,),
        ).fetchall():
            number = store.get_int(conn, "batch") + 1
            count = len(rows)
            if not self.share.write_batch(me, number, [r["line"] for r in rows]):
                # An earlier try wrote this batch and stopped before noting it.
                there = self.share.read_batch(me, number) or []
                count = len(there)
                if not there or there != [parse_line(r["line"]) for r in rows[:count]]:
                    self._become_new(conn)
                    return sent + self._push(conn, store.get_meta(conn, "peer"))
            with store.write(conn) as tx:
                tx.executemany(
                    "UPDATE sync_outbox SET batch = ? WHERE seq = ?", [(number, r["seq"]) for r in rows[:count]],
                )
                tx.execute("DELETE FROM sync_outbox WHERE batch <= ?", (number - KEEP_BATCHES,))
                store.set_meta(tx, "batch", number)
                store.set_meta(tx, "last_push", process_clock.now_iso())
            sent += count
        return sent

    def _check_sent(self, conn: sqlite3.Connection, me: str) -> None:
        """Once per run: write again any of the last batches the share did not keep."""
        if self._checked:
            return
        rows = conn.execute("SELECT seq, line, batch FROM sync_outbox WHERE batch IS NOT NULL ORDER BY seq").fetchall()
        for number in sorted({int(r["batch"]) for r in rows}):
            try:
                kept = self.share.read_batch(me, number) is not None
            except NotConfirmed:
                kept = False
                self.share.drop_batch(me, number)
            if not kept:
                logger.warning("⚠️ team sync: the share lost a batch; writing it again")
                self.share.write_batch(me, number, [r["line"] for r in rows if r["batch"] == number])
        self._checked = True

    def _heartbeat(self, conn: sqlite3.Connection, me: str) -> None:
        """Say how far this copy's batches go, and how far it has read the others."""
        sent = conn.execute("SELECT COALESCE(MIN(seq) - 1, ?) AS seq FROM sync_outbox WHERE batch IS NULL", (
            store.get_int(conn, "seq"),
        )).fetchone()
        body = {
            "name": self.name, "batch": store.get_int(conn, "batch"), "seq": int(sent["seq"]),
            "snapshot": json.loads(store.get_meta(conn, "snapshot", "null")),
            "read": {peer: c.last_seq for peer, c in sorted(store.cursors(conn).items())},
        }
        if retired := retire.own(conn):
            body[retire.KEY] = retired
        now = process_clock.now().timestamp()
        text = store.dumps(body)
        if text == store.get_meta(conn, "beat") and now - store.get_int(conn, "beat_at") < HEARTBEAT_SECONDS:
            return
        self.share.write_peer(me, {**body, "seen": process_clock.now_iso()})
        with store.write(conn) as tx:
            store.set_meta(tx, "beat", text)
            store.set_meta(tx, "beat_at", int(now))

    # ---- keeping the folder small -------------------------------------------------------

    def _tidy(self, conn: sqlite3.Connection, me: str) -> None:
        """Remove this copy's own batches nobody needs any more, then count what is left.

        The sync itself is done by now, so a failure here is logged and tried again later.
        """
        if self._tidied is not None and time.monotonic() - self._tidied < TIDY_SECONDS:
            return
        self._tidied = time.monotonic()
        self.counted = None
        try:
            prune(self.share, conn, me, self.keep_days, self.cancelled)
            self.counted = count(self.share)
        except (OSError, NotConfirmed) as exc:
            logger.warning("⚠️ team sync: the shared folder could not be tidied (%s)", type(exc).__name__)

    # ---- local files --------------------------------------------------------------------

    def _work_file(self, name: str) -> Path:
        runtime_files.make_dir(self.work_dir)
        return self.work_dir / name

    def _backup(self) -> None:
        """Copy the database before anything from a share is merged into it; keep the newest few."""
        stamp = process_clock.now().strftime("%Y%m%d-%H%M%S-%f")
        copy_database(self.db_file, self._work_file(f"tasks-before-{stamp}.db"))
        for old in sorted(self.work_dir.glob("tasks-before-*.db"))[:-KEEP_BACKUPS]:
            old.unlink(missing_ok=True)
