"""Retiring a copy that is gone for good, so it no longer holds back removing old batches.

A copy that never syncs again (an old computer, a reinstall under a new id) never reads
again, so the batches it has not read would stay on the share for good. Retiring it is
recorded in the retiring copy's own heartbeat, the one file that copy writes, as the
retired copy's id and a mark of the heartbeat it had then. Every copy reads the
heartbeats, so every copy sees it.

A retirement holds only while the retired copy's heartbeat is still that same one. A
copy that syncs again writes a new one, so it counts again at once on every copy, and
the copy that retired it drops the entry and logs it. Nothing is lost by coming back:
what it missed is held by a snapshot, and its own unsent changes are still in its
database.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from src.team_sync import store

logger = logging.getLogger(__name__)

#: The ``sync_meta`` key, and the heartbeat field, holding this copy's own retirements.
KEY = "retired"


class OwnCopy(ValueError):
    """A copy cannot retire itself: it would stop waiting for nobody but would still be syncing."""


def mark(beat: Mapping[str, Any] | None) -> str:
    """What tells one heartbeat from the next: any field may change, and the time only by the second."""
    if beat is None:
        return ""
    return hashlib.sha256(store.dumps(dict(beat)).encode("utf-8")).hexdigest()[:16]


def own(conn: sqlite3.Connection) -> dict[str, str]:
    """This copy's retirements: each retired copy's id and the mark of its heartbeat then."""
    try:
        found = json.loads(store.get_meta(conn, KEY, "{}"))
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}


def retire(conn: sqlite3.Connection, peer: str, marked: str) -> None:
    """Record that ``peer``, whose heartbeat had the mark ``marked``, is gone for good."""
    if peer == store.get_meta(conn, "peer"):
        raise OwnCopy("a copy cannot retire itself")
    with store.write(conn) as tx:
        store.set_meta(tx, KEY, store.dumps({**own(tx), peer: marked}))
    logger.info("ℹ️ team sync: retired the copy %s as gone for good", peer)


def _entries(beat: Mapping[str, Any] | None) -> dict[str, str]:
    found = (beat or {}).get(KEY)
    return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}


def standing(beats: Mapping[str, Mapping[str, Any] | None], mine: Mapping[str, str]) -> set[str]:
    """The copies retired now: named by this copy or any other, and not synced since.

    ``beats`` is every copy's heartbeat as just read, ``None`` for one that has none.
    """
    retired: set[str] = set()
    for entries in (mine, *(_entries(beat) for beat in beats.values())):
        for peer, marked in entries.items():
            if mark(beats.get(peer)) == marked:
                retired.add(peer)
    return retired


def readmit(conn: sqlite3.Connection, beats: Mapping[str, Mapping[str, Any] | None]) -> None:
    """Drop this copy's retirement of each copy that synced since, and log it.

    Only a heartbeat that was read says so: one that is missing is not a copy back.
    """
    back = {
        peer for peer, marked in own(conn).items() if beats.get(peer) is not None and mark(beats[peer]) != marked
    }
    if not back:
        return
    with store.write(conn) as tx:
        store.set_meta(tx, KEY, store.dumps({p: m for p, m in own(tx).items() if p not in back}))
    for peer in sorted(back):
        name = str((beats[peer] or {}).get("name") or peer)
        logger.info("ℹ️ team sync: %s (%s) synced again after it was retired; it counts again", name, peer)
