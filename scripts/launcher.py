"""Thin launcher — the one entrypoint ``tray.bat`` / ``webapp.bat`` invoke.

Usage:
    python scripts/launcher.py            # same as `tray`
    python scripts/launcher.py tray       # tray icon owning the webapp on the configured port
    python scripts/launcher.py webapp     # foreground webapp (dev / headless box)
    python scripts/launcher.py port       # print the configured port (tray.bat reclaims it)

Puts the repository root (the parent of this folder) on ``sys.path`` so the
top-level packages (``app``, ``src``, ``scripts``) resolve without an outer
namespace.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main(argv: list[str]) -> int:
    from src.runtime.logger import TRAY_LOG_FILE, configure_logging
    from src.settings.config import load_config

    command = argv[1] if len(argv) > 1 else "tray"
    if command == "port":
        # stdout carries the number alone: tray.bat reads it as this checkout's owned port
        print(load_config().port)
        return 0
    # the tray spawns the webapp, which logs to the default file: sharing it would
    # make every rollover rename fail on Windows
    configure_logging(log_file=TRAY_LOG_FILE if command == "tray" else None)
    config = load_config()

    if command == "tray":
        from app.tray.tray import run_tray

        return run_tray(config)

    if command == "webapp":
        import os

        from app.webapp.serve import run
        from src.web.certs import BIND_STATE_ENV, resolve_app_bind

        # The fleet bind rule (src/remote_bind.py) — the same call the tray's manager makes.
        bind = resolve_app_bind(config)
        os.environ[BIND_STATE_ENV] = bind.state
        run(
            bind.host,
            bind.port,
            certfile=str(bind.cert) if bind.cert else None,
            keyfile=str(bind.key) if bind.key else None,
            log_level="info",
            server=config.server,
        )
        return 0

    print(f"unknown command {command!r} — use: tray | webapp | port", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
