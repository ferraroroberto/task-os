"""One logger setup for every entrypoint (webapp, tray, scripts, CLI).

``configure_logging()`` is idempotent: the first caller installs a stream
handler (when a console exists) plus a rotating file under ``data/logs/``;
later callers are no-ops. Under ``pythonw`` (the tray) ``sys.stderr`` is
``None`` — the file handler is then the *only* durable trail, which is why it
is always installed. Emoji markers are the fleet convention: ℹ️ ⚠️ ❌ ✅.

One process, one log file: the tray and the webapp it spawns are two processes,
and on Windows a rotating file rolls over by renaming it, which fails while the
other process holds it open. The webapp (and every script) writes
``task-os.log``; the tray writes ``task-os-tray.log``.

Under a test run both files are redirected to the run's temporary folder, here
for a server a test starts and by ``tests/conftest.py`` for the test process.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from src.logfiles.log_isolation import follow_test_redirect
from src.runtime import files as runtime_files

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = PROJECT_ROOT / "data" / "logs"
LOG_FILE = LOG_DIR / "task-os.log"
TRAY_LOG_FILE = LOG_DIR / "task-os-tray.log"

_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"
_CONFIGURED_FLAG = "_taskos_logging_configured"


def configure_logging(level: int = logging.INFO, log_file: Path | None = None) -> None:
    """Install the console + rotating-file handlers once per process."""
    root = logging.getLogger()
    if getattr(root, _CONFIGURED_FLAG, False):
        return
    follow_test_redirect()  # nothing outside a test run
    setattr(root, _CONFIGURED_FLAG, True)
    root.setLevel(level)
    formatter = logging.Formatter(_FMT, _DATEFMT)

    if sys.stderr is not None:
        try:
            sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        root.addHandler(stream)

    target = log_file or LOG_FILE
    try:
        runtime_files.make_dir(target.parent)
        file_handler = runtime_files.rotating_file_handler(target, max_bytes=1_000_000, backups=3)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as exc:  # a read-only checkout must not kill startup
        root.warning("⚠️ logging: file handler unavailable (%s)", exc)

