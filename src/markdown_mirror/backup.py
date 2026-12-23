"""Nightly database backup — ``data/tasks.db`` → ``<mirror.backup_dir>/tasks-YYYYMMDD.db``.

:func:`run_backup` copies the live database with SQLite's online backup API
(``Connection.backup`` — consistent under WAL while the app keeps writing),
writes to a temp file first, then ``os.replace`` into place, and prunes the
folder to the newest :data:`KEEP` dated copies. Everything is logged.

:class:`BackupScheduler` is the in-app daily job — a plain thread started
from the webapp lifespan (same hook as the mirror): it runs once at startup
when today's file is missing, then every day at :data:`BACKUP_HOUR` local
time while the app is up (the loop wakes every 30 s and compares against
the next due time, so a sleeping PC just runs late rather than never).
``tasks backup`` is the same function from the CLI, for an external
scheduler (Task Scheduler / an app-launcher job) as an alternative — see
docs/operations/mirror-and-backups.md "Backups".

Enabled only when ``mirror.backup_dir`` resolves to a path whose parent
exists (the leaf is created); otherwise the status carries the reason.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.core import clock
from src.core.db import connect, db_path
from src.markdown_mirror.mirror import resolve_dir
from src.runtime import files as runtime_files
from src.settings.config import AppConfig

logger = logging.getLogger(__name__)

KEEP = 30
#: How many copies made before one kind of change stay.
KEEP_BEFORE = 10
BACKUP_HOUR = 3
FILE_RE = re.compile(r"^tasks-(\d{8})\.db$")


def _now() -> datetime:
    """The process clock (``src.core.clock``, pinned by the e2e instances) as a naive local time."""
    return clock.now().replace(tzinfo=None)


def backup_name(day: date | None = None) -> str:
    return f"tasks-{(day or _now().date()).strftime('%Y%m%d')}.db"


def list_backups(dest_dir: Path) -> list[Path]:
    """Dated copies in ``dest_dir``, oldest first."""
    try:
        files = [p for p in dest_dir.iterdir() if p.is_file() and FILE_RE.match(p.name)]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.name)


def copy_database(source: Path, target: Path) -> Path:
    """A consistent copy of the live ``source`` at ``target`` (SQLite's backup API, never a file copy)."""
    runtime_files.make_dir(target.parent)
    tmp = target.with_name(target.name + ".tmp")
    src = connect(source, pragmas=False)
    try:
        dst = connect(tmp, pragmas=False)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    os.replace(tmp, target)
    return target


def run_backup(source: Path, dest_dir: Path, *, keep: int = KEEP, day: date | None = None) -> Path:
    """Copy ``source`` to ``dest_dir/tasks-YYYYMMDD.db`` (consistent snapshot); prune to ``keep``."""
    if not source.exists():
        raise FileNotFoundError(f"database not found: {source}")
    target = copy_database(source, dest_dir / backup_name(day))
    pruned = 0
    for old in list_backups(dest_dir)[:-keep] if keep > 0 else []:
        try:
            old.unlink()
            pruned += 1
        except OSError as exc:
            logger.warning("⚠️ backup: could not prune %s (%s)", old, exc)
    logger.info("✅ backup: %s → %s (%d bytes, %d pruned, keeping %d)", source, target, target.stat().st_size, pruned, keep)
    return target


def backup_before(source: Path, change: str, *, keep: int = KEEP_BEFORE) -> Path:
    """Copy ``source`` beside itself before ``change`` rewrites it; the newest ``keep`` of that change stay.

    Beside the database rather than in ``mirror.backup_dir``: that one may be off, and its
    one file a day would replace the copy from before an earlier change.
    """
    stamp = clock.now().strftime("%Y%m%d-%H%M%S-%f")
    folder = source.parent / "backups"
    target = copy_database(source, folder / f"tasks-before-{change}-{stamp}.db")
    for old in sorted(folder.glob(f"tasks-before-{change}-*.db"))[:-keep]:
        old.unlink(missing_ok=True)
    return target


def next_run_after(now: datetime, hour: int = BACKUP_HOUR) -> datetime:
    """The next ``hour:00`` local strictly after ``now``."""
    candidate = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


class BackupScheduler:
    """Daily in-app backup thread; ``status()`` for ``/api/status``."""

    def __init__(self, config: AppConfig, *, source: Path | None = None, hour: int = BACKUP_HOUR, keep: int = KEEP) -> None:
        self.dir, self.reason = resolve_dir(config.mirror.backup_dir, config.placeholders, label="mirror.backup_dir")
        self.source = source
        self.hour = hour
        self.keep = keep
        self.last_run: str | None = None
        self.last_file: str | None = None
        self.last_error: str | None = None
        self.next_run: datetime | None = None
        # the day run_now last tried, success or failure — a failed day waits for next_run
        self._attempted: date | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if not self.enabled:
            logger.warning("⚠️ backup disabled — %s", self.reason)

    @property
    def enabled(self) -> bool:
        return self.dir is not None

    def status(self) -> dict[str, Any]:
        files = list_backups(self.dir) if self.dir else []
        latest = files[-1].name if files else None
        return {
            "enabled": self.enabled,
            "dir": str(self.dir) if self.dir else None,
            "reason": None if self.enabled else self.reason,
            "files": len(files) if self.dir else None,
            "last_file": self.last_file or latest,
            "last_run": self.last_run,
            "last_error": self.last_error,
            "next_run": self.next_run.isoformat(timespec="minutes") if self.next_run else None,
            "hour": self.hour,
            "keep": self.keep,
            "running": self._thread is not None and self._thread.is_alive(),
        }

    def run_now(self) -> Path | None:
        """One backup (also the scheduler's tick body); errors are recorded, never raised past here."""
        if self.dir is None:
            return None
        self._attempted = _now().date()
        try:
            target = run_backup(self.source or db_path(), self.dir, keep=self.keep)
        except Exception as exc:  # noqa: BLE001 — a failed backup is a status, not a crash
            self.last_error = f"{type(exc).__name__}: {exc}"
            logger.error("❌ backup failed: %s", self.last_error)
            return None
        self.last_error = None
        self.last_run = clock.now_iso()
        self.last_file = target.name
        return target

    def missing_today(self, now: datetime | None = None) -> bool:
        """Today's file is missing and today was not tried yet — the startup catch-up test.

        Asked once, before the tick loop: a PC that was off at 03:00 still gets
        a copy when the webapp starts. Asked on every tick it would also fire at
        midnight (the new day's file does not exist yet) and again at the
        scheduled hour, doubling every night's copy. A failed attempt leaves
        today's file missing; the attempted-day check keeps it from being retried.
        """
        if self.dir is None:
            return False
        today = (now or _now()).date()
        return not (self.dir / backup_name(today)).exists() and self._attempted != today

    def due_now(self, now: datetime | None = None) -> bool:
        """The scheduled time has passed — the only thing the 30 s tick decides on."""
        if self.dir is None:
            return False
        now = now or _now()
        return self.next_run is not None and now >= self.next_run

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._stop.clear()
        self.next_run = next_run_after(_now(), self.hour)
        self._thread = threading.Thread(target=self._run, name="task-os-backup", daemon=True)
        self._thread.start()
        logger.info("ℹ️ backup: daily at %02d:00 → %s (next %s)", self.hour, self.dir, self.next_run.isoformat(timespec="minutes"))

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        # startup: today's copy if missing (a PC that was off at 03:00 still gets one)
        if self.missing_today():
            self.run_now()
        while not self._stop.wait(30):
            now = _now()
            if self.due_now(now):
                self.run_now()
                self.next_run = next_run_after(now, self.hour)


__all__ = [
    "BACKUP_HOUR", "KEEP", "BackupScheduler", "backup_name", "copy_database", "list_backups", "next_run_after",
    "run_backup",
]
