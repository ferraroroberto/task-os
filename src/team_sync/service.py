"""The background sync: one thread, woken by a local write, a check or a button.

The thread is the only one that touches the share, so a tap never waits on it, and
it runs no timer of its own while there is nothing to send: a visible page asks for
the regular check.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src import tasks_repo as repo
from src.core.db import connect, db_path
from src.settings.config import AppConfig
from src.team_sync import store
from src.team_sync.conflicts import listing, resolve
from src.team_sync.engine import Engine
from src.team_sync.retire import OwnCopy, retire
from src.team_sync.share import NotConfirmed, folder_problem

logger = logging.getLogger(__name__)

CONNECTED, UNREACHABLE, UNKNOWN = "connected", "unreachable", "unknown"
#: How long a local write waits for its neighbours before it is sent.
DEBOUNCE_SECONDS = 3.0
#: How long until unsent changes are tried again after a failure.
RETRY_SECONDS = 60.0
#: How long a stop waits for the thread; it is a daemon, so a share that hangs never holds shutdown.
STOP_SECONDS = 3.0


class TeamSyncService:
    """Runs the engine off every caller's thread and keeps the last outcome."""

    def __init__(
        self, get_config: Callable[[], AppConfig], *, db_file: Path | None = None,
        touch: Callable[[], None] | None = None,
    ) -> None:
        self._get_config = get_config
        self._db_file = db_file
        self._touch = touch
        self._wake = threading.Event()
        self._asked = threading.Event()
        self._idle = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cached: tuple[Any, Engine] | None = None
        self._written = False
        self._running = False
        self._changes = 0
        self._state = UNKNOWN
        self._problem = ""

    # ---- configuration ------------------------------------------------------------------

    def name(self) -> str:
        """What the other copies call this one."""
        return self._get_config().sync_name

    def unavailable(self) -> str | None:
        """Why there is nothing to sync with, read from the settings alone, else ``None``."""
        problem = folder_problem(self._get_config().team_sync.folder)
        if problem:
            return problem
        return None if self.name() else "no name for this copy"

    def _engine(self) -> Engine:
        """The engine for the current settings; kept until they change."""
        engine = self._current()
        if engine is None:
            path, folder, name, people, keep_days = key = self._key()
            engine = Engine(path, folder, name, people, keep_days=keep_days, touch=self._touch)
            self._cached = (key, engine)
        return engine

    def _key(self) -> tuple[Path, str, str, tuple[tuple[str, str], ...], int]:
        config = self._get_config()
        people = tuple((p.id, p.name) for p in config.people)
        return self._path(), config.team_sync.folder, self.name(), people, config.team_sync.keep_days

    def _current(self) -> Engine | None:
        """The engine in use, ``None`` when the settings moved on from it."""
        cached = self._cached
        return cached[1] if cached is not None and cached[0] == self._key() else None

    def _path(self) -> Path:
        return self._db_file or db_path()

    # ---- lifecycle ----------------------------------------------------------------------

    def start(self) -> None:
        """Start the thread and ask for a first sync."""
        if self._thread is not None:
            return
        self._stop = threading.Event()
        repo.add_write_listener(self._on_write)
        self._thread = threading.Thread(target=self._run, args=(self._stop,), name="task-os-team-sync", daemon=True)
        self._thread.start()
        self.check()
        logger.info("ℹ️ team sync: on")

    def stop(self) -> None:
        """Stop the thread; edits made after this are still marked, and sent by the next start."""
        repo.remove_write_listener(self._on_write)
        thread, self._thread = self._thread, None
        self._stop.set()
        self._asked.set()
        self._wake.set()
        if thread is not None:
            thread.join(timeout=STOP_SECONDS)

    def _on_write(self, task_ids: list[int]) -> None:
        # The cycle's own writes come back through here on its thread.
        if threading.current_thread() is not self._thread:
            self._written = True
            self._wake.set()

    def check(self) -> None:
        """Ask for a sync now; returns at once."""
        self._idle.clear()
        self._asked.set()
        self._wake.set()

    def reset(self) -> None:
        """The settings changed: what is known about the share no longer counts."""
        self._state, self._problem = UNKNOWN, ""
        self.check()

    # ---- the thread ---------------------------------------------------------------------

    def _run(self, stop: threading.Event) -> None:
        retry = False
        while not stop.is_set():
            self._wake.wait(RETRY_SECONDS if retry else None)
            if stop.is_set():
                return
            if self._written:
                self._asked.wait(DEBOUNCE_SECONDS)  # a button does not wait for neighbours
            self._running = True
            self._asked.clear()
            self._wake.clear()
            self._written = False
            try:
                retry = not self._once(stop)
            finally:
                self._running = False
                if not self._wake.is_set():
                    self._idle.set()

    def _once(self, stop: threading.Event) -> bool:
        """One cycle; ``False`` when there is something left to try again."""
        if self.unavailable() is not None:
            self._state = UNKNOWN
            return True
        engine = self._engine()
        engine.cancelled = stop.is_set
        conn = engine.connect()
        try:
            report = engine.cycle(conn)
            self._changes += report.applied
            if report.problem:
                self._note(UNKNOWN, report.problem)
                return False
            self._note(CONNECTED, "")
        except OSError as exc:
            # Never the exception's text: it carries the shared folder's path.
            self._note(UNREACHABLE, (exc.strerror or type(exc).__name__).strip())
        except NotConfirmed as exc:
            self._note(UNKNOWN, str(exc))
            return False
        except Exception as exc:  # noqa: BLE001 -- the thread outlives any one cycle; the state says it failed
            logger.exception("❌ team sync: a cycle failed")
            self._note(UNKNOWN, f"the last sync failed ({type(exc).__name__})")
            return False
        finally:
            conn.close()
        return self.status()["pending"] == 0

    def _note(self, state: str, problem: str) -> None:
        if (state, problem) != (self._state, self._problem):
            if state == CONNECTED:
                logger.info("✅ team sync: connected")
            else:
                logger.warning("⚠️ team sync: %s (%s)", state, problem)
        self._state, self._problem = state, problem

    def wait(self, seconds: float) -> None:
        """Give a cycle asked for just now a moment to finish."""
        self._idle.wait(seconds)

    # ---- what Settings shows ------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """Everything known without touching the share."""
        config = self._get_config()
        sync, mismatch = config.team_sync, config.name_mismatch
        conn = connect(self._path())
        try:
            found = _local_facts(conn)
        finally:
            conn.close()
        unavailable = self.unavailable()
        engine = self._current()
        counted = engine.counted if engine else None
        return {
            **sync.to_raw(), "name": self.name(), "unavailable": unavailable,
            # The stored name and who this copy acts as, when they are two people.
            "mismatch": dict(zip(("shared", "you"), mismatch, strict=True)) if mismatch else None,
            "state": UNKNOWN if unavailable else self._state, "problem": self._problem, "running": self._running,
            "changes": self._changes, **found,
            # ``None`` = not established: not counted yet, or the last count failed.
            "counted": asdict(counted) if counted else None, "others": engine.others if engine else None,
        }

    def row_fields(self) -> dict[str, Any]:
        """The feature row's reading: an enabled switch never reads as success on its own."""
        status = self.status()
        parts = [str(status["state"]).capitalize()]
        if status["problem"]:
            parts = [f"{parts[0]}: {status['problem']}"]
        if status["conflicts"]:
            parts.append(f"{len(status['conflicts'])} to look at")
        return {
            "detail": " · ".join(parts), "attention": status["state"] != CONNECTED or bool(status["conflicts"]),
            "pending": status["running"],
        }

    def resolve(self, conflict_id: int, choice: str) -> None:
        """Settle one entry of the Conflicts list and send the outcome."""
        engine = self._engine()
        conn = engine.connect()
        try:
            resolve(conn, conflict_id, choice, engine.members)
        finally:
            conn.close()
        self.check()


    def retire(self, peer: str) -> None:
        """Retire another copy as gone for good, as it was when it was last read, and send that.

        :raises OwnCopy: ``peer`` is this copy.
        :raises LookupError: ``peer`` is not a copy the last sync read.
        """
        engine = self._engine()
        conn = engine.connect()
        try:
            if peer == store.get_meta(conn, "peer"):
                raise OwnCopy("a copy cannot retire itself")
            marked = engine.marks.get(peer)
            if marked is None:
                raise LookupError(peer)
            retire(conn, peer, marked)
        finally:
            conn.close()
        self.check()


def _local_facts(conn: sqlite3.Connection) -> dict[str, Any]:
    """What this copy's own bookkeeping says."""
    return {
        # Before the first join nothing is known to be unsent or sent.
        "pending": store.pending(conn) if store.get_meta(conn, "share_id") else None,
        "last_push": store.get_meta(conn, "last_push") or None,
        "last_pull": store.get_meta(conn, "last_pull") or None, "conflicts": listing(conn),
    }
