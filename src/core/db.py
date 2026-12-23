"""SQLite lifecycle — one ``get_db()`` dependency, WAL, ``sqlite3.Row``.

Opens the task database — ``<fleet runtime-data root>/task-os/tasks.db``, resolved
by ``src/runtime_data.py``, or a linked git worktree's own ``data/tasks.db`` — and brings it to the current schema through the
versioned migrations in ``src/core/schema.py`` (``settings.schema_version`` is the
marker). Every handler takes ``db: sqlite3.Connection = Depends(get_db)`` —
never a per-handler ``sqlite3.connect`` (the fleet's one-dependency rule).

``TASKOS_DB_PATH`` overrides the file location — the e2e harness and unit
tests point at a temp file so no test ever touches the real database. A linked
worktree is a test copy and needs no override to stay off it: its database is
inside the checkout unless ``TASK_OS_DATA_DIR`` names a folder for it.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from src.core.schema import SCHEMA_VERSION, migrate
from src.runtime import files as runtime_files
from src.runtime.checkout import is_linked_worktree
from src.runtime_data import app_dir_env_var, runtime_db_path

logger = logging.getLogger(__name__)

# Default DB location: the fleet runtime-data root (``C:\sqlite\task-os\`` on
# Windows), not this repo's ``data/`` — an always-on service's fsync-backed
# writes should not land on whichever drive the repo was cloned onto, which
# here is a spinning HDD.
DEFAULT_DB_PATH = runtime_db_path("task-os", "tasks.db")
DB_PATH_ENV = "TASKOS_DB_PATH"
#: The app's own data-folder override (``src/runtime_data.py`` reads it).
DATA_DIR_ENV = app_dir_env_var("task-os")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
#: The usage log's file (vendored ``src/usage_log.py``), its own SQLite
#: beside the task database — never a table in it, so losing it loses history only.
USAGE_DB_NAME = "usage.sqlite3"

__all__ = [
    "SCHEMA_VERSION", "connect", "connect_read_only", "db_path", "get_db", "init_db",
    "private_db_refusal", "read_only_uri", "schema_version", "usage_db_path", "worktree_data_dir",
]


def worktree_data_dir() -> Path | None:
    """This linked worktree's own ``data/`` folder; ``None`` in a primary checkout or
    a plain clone, and when ``TASK_OS_DATA_DIR`` names the data folder.

    ``FLEET_DATA_ROOT`` does not count: it places the everyday database, which a
    worktree must not open.
    """
    if os.environ.get(DATA_DIR_ENV, "").strip() or not is_linked_worktree(PROJECT_ROOT):
        return None
    return PROJECT_ROOT / "data"


def db_path() -> Path:
    """The database file this process uses: env override → a linked worktree's own
    ``data/`` → the fleet runtime-data root."""
    override = os.environ.get(DB_PATH_ENV, "").strip()
    if override:
        return Path(override)
    own = worktree_data_dir()
    return own / DEFAULT_DB_PATH.name if own else DEFAULT_DB_PATH


def private_db_refusal(path: Path, label: str) -> str:
    """Why the folder ``path`` may not take this database's files (the mirror, the backup), or ``""``.

    A database that is not the everyday one (``TASKOS_DB_PATH``, or a linked
    worktree's own) only writes beside itself. Rendered into the real synced
    folder it overwrites the live files and the live watcher imports that as
    human edits, so it is refused here whatever the config says.
    """
    override = os.environ.get(DB_PATH_ENV, "").strip()
    if override:
        root = Path(override).expanduser().resolve().parent
        where, whose = f"the {DB_PATH_ENV} folder", "an instance on an overridden database"
        way_out = f"put {label} under {root} or unset {DB_PATH_ENV}"
    else:
        own = worktree_data_dir()
        if own is None:
            return ""
        root = own.resolve()
        where, whose = "this linked worktree's data folder", "a worktree's own database"
        way_out = f"put {label} under {root} or leave it blank"
    if path.resolve().is_relative_to(root):
        return ""
    return f"{label}: {path} is outside {where} {root} — {whose} only mirrors beside it; {way_out}"


def usage_db_path() -> Path:
    """The usage log's file: beside :func:`db_path`, so an instance on ``TASKOS_DB_PATH``
    (the e2e instance, a unit test) or in a linked worktree never writes into the real
    runtime-data folder."""
    return db_path().with_name(USAGE_DB_NAME)


def connect(path: Path | None = None, *, pragmas: bool = True, timeout: float = 30.0) -> sqlite3.Connection:
    """Open ``path`` (default :func:`db_path`) with the fleet pragmas applied.

    ``pragmas=False`` is the plain connection a SQLite backup needs on both ends: no WAL
    switch on a copy, no row factory. A path inside a code folder is refused.
    """
    target = runtime_files.checked(path or db_path())
    runtime_files.make_dir(target.parent)
    # runtime-write-exempt: checked() above refuses any path under a code folder
    conn = sqlite3.connect(target, timeout=timeout, check_same_thread=False)
    if pragmas:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def read_only_uri(path: Path | str) -> str:
    """``file:///E:/…/x.db?mode=ro`` — the read-only URI :func:`sqlite3.connect` takes with ``uri=True``."""
    return Path(path).resolve().as_uri() + "?mode=ro"


def connect_read_only(path: Path | str, *, timeout: float = 5.0, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the existing database ``path`` so nothing this process does can write it."""
    # runtime-write-exempt: read-only URI (mode=ro): nothing is written
    return sqlite3.connect(read_only_uri(path), uri=True, timeout=timeout, check_same_thread=check_same_thread)


def init_db(path: Path | None = None) -> int:
    """Bring the database at ``path`` to :data:`SCHEMA_VERSION`; return the version.

    Idempotent — safe to call at every startup: :func:`src.core.schema.migrate`
    applies only the steps above the stored marker, each in its own
    transaction with its stamp.
    """
    conn = connect(path)
    try:
        version = migrate(conn)
        logger.debug("db: %s at schema v%d", path or db_path(), version)
        return version
    finally:
        conn.close()


def schema_version(conn: sqlite3.Connection) -> int | None:
    """The stored ``schema_version``, or ``None`` when the table is missing."""
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = 'schema_version'").fetchone()
    except sqlite3.OperationalError:
        return None
    return int(row["value"]) if row else None


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request, closed in ``finally``."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
