"""What keeps the shared folder small: this copy's old batches removed, and the folder counted.

A batch is transport. Every copy that read it holds its changes in its own database,
and a snapshot holds them for a copy still to come. So a copy may remove one of its
own batches once all of this is established, read from the share itself:

- every copy's heartbeat says it has read past the batch, but for a copy retired as gone
  for good (:mod:`src.team_sync.retire`);
- the snapshot this copy's heartbeat names is on the share, intact, and holds the batch;
- the batch was written, and its changes made, longer ago than the days kept.

Whatever cannot be established counts against removing. Another copy's files are
never touched.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.core import clock as process_clock
from src.team_sync import retire, snapshot, store
from src.team_sync.events import NewerVersion
from src.team_sync.share import BatchFile, NotConfirmed, Share

logger = logging.getLogger(__name__)

#: The most batches one pass removes, so a long backlog never holds up a sync for long.
MOST = 200
_DAY = 86_400


@dataclass(frozen=True)
class Folder:
    """What the share holds. ``size`` is bytes; ``oldest`` is when its oldest batch was written."""

    batches: int
    size: int
    oldest: str | None
    counted_at: str


def count(share: Share) -> Folder:
    """Count the batches of every copy and the size of everything."""
    found = [batch for peer in share.queues() for batch in share.batch_files(peer)]
    oldest = min((batch.modified for batch in found), default=None)
    return Folder(
        batches=len(found),
        size=sum(batch.size for batch in found) + share.size_of("snapshots") + share.size_of("peers"),
        oldest=datetime.fromtimestamp(oldest, UTC).isoformat(timespec="seconds") if oldest is not None else None,
        counted_at=process_clock.now_iso(),
    )


def read_of(beat: dict[str, Any] | None, peer: str) -> int:
    """The last change of ``peer`` a heartbeat says its copy has read; 0 unless it says so."""
    try:
        return int((beat or {})["read"][peer])
    except (KeyError, TypeError, ValueError):
        return 0


def prune(share: Share, conn: sqlite3.Connection, me: str, keep_days: int, stopped: Callable[[], bool]) -> int:
    """Remove this copy's own batches that nobody needs any more, the oldest first.

    :returns: how many were removed.
    """
    limit = process_clock.now().timestamp() - keep_days * _DAY
    old: list[BatchFile] = []
    for batch in share.batch_files(me):
        if batch.modified >= limit or len(old) == MOST:
            break
        old.append(batch)
    if not old:
        return 0
    beat = share.read_peer(me)
    offer = snapshot.offer_of(me, beat)
    held = offer.cursors.get(me) if offer else None
    if beat is None or offer is None or held is None:
        return 0
    read = _read_by_everyone(share, conn, me)
    ready: list[BatchFile] = []
    for batch in old:
        last = _last_change(share, me, batch.number, limit)
        if last is None or last > read:
            break
        if not offer.covers(me, batch.number) or last > held.last_seq or batch.number > int(beat.get("batch", 0)):
            break
        ready.append(batch)
    if not ready:
        return 0
    if not share.has_snapshot(offer.name, offer.sha256):
        raise NotConfirmed("this copy's own snapshot on the share is not the one its heartbeat names")
    return _remove(share, conn, me, ready, stopped)


def _read_by_everyone(share: Share, conn: sqlite3.Connection, me: str) -> int:
    """The last change of this copy that every other one says it has read."""
    listed = share.peers()
    if me not in listed:
        raise NotConfirmed("the list of copies on the share is not complete")
    # A listing may be stale, so a copy known from before is looked up by its name too.
    beats = {peer: share.read_peer(peer) for peer in set(listed) | store.cursors(conn).keys()}
    gone = retire.standing(beats, retire.own(conn))
    read = store.get_int(conn, "seq")
    for peer, beat in beats.items():
        if peer != me and peer not in gone and (beat is not None or peer in listed):
            read = min(read, read_of(beat, me))
    return read


def _last_change(share: Share, me: str, number: int, limit: float) -> int | None:
    """The number of a batch's last change; ``None`` when it cannot be read or holds one that is not old."""
    try:
        events = share.read_batch(me, number)
    except (NotConfirmed, NewerVersion):
        return None
    if not events or max(e.clock for e in events) / 1000 >= limit:
        return None
    return max(e.seq for e in events)


def _remove(
    share: Share, conn: sqlite3.Connection, me: str, ready: list[BatchFile], stopped: Callable[[], bool],
) -> int:
    # Forgotten here first: a batch the local table still holds would be written again as lost.
    with store.write(conn) as tx:
        tx.execute("DELETE FROM sync_outbox WHERE batch <= ?", (ready[-1].number,))
    gone: list[BatchFile] = []
    try:
        for batch in ready:
            if stopped():
                break
            share.drop_batch(me, batch.number)
            gone.append(batch)
    finally:
        if gone:
            logger.info(
                "ℹ️ team sync: removed old batches %d to %d of %s from the shared folder, %d files, %d bytes",
                gone[0].number, gone[-1].number, me, len(gone), sum(b.size for b in gone),
            )
    return len(gone)
