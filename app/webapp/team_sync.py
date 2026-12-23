"""The one door to team sync (``src/team_sync``): nothing of it is imported while the block is off.

Switching the block on imports the package, mounts its routes and starts its thread;
switching it off stops the thread, takes the routes away and drops the database
triggers, so a write costs what it did before. Closing the app only stops the thread:
the triggers stay, so an edit made from the CLI meanwhile is still noticed.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from src.core.db import connect
from src.settings.features import TEAM_SYNC

logger = logging.getLogger(__name__)


def apply_team_sync(app: FastAPI) -> None:
    """Bring the running app to what the switch says; safe to call again."""
    if TEAM_SYNC in app.state.config.features_on:
        _start(app)
    else:
        _leave(app)


def _start(app: FastAPI) -> None:
    from app.webapp.routers.admin import team_sync as routes
    from src.team_sync.service import TeamSyncService

    if getattr(app.state, "team_sync", None) is None:
        app.state.team_sync = TeamSyncService(lambda: app.state.config)
        before = list(app.router.routes)
        app.include_router(routes.router)
        app.state.team_sync_routes = [r for r in app.router.routes if r not in before]
    app.state.team_sync.start()


def _leave(app: FastAPI) -> None:
    service = getattr(app.state, "team_sync", None)
    if service is not None:
        service.stop()
        mounted = app.state.team_sync_routes
        app.router.routes[:] = [r for r in app.router.routes if r not in mounted]
        app.state.team_sync = None
    _drop_triggers()


def _drop_triggers() -> None:
    """Take the edit triggers out of the database, if a switched-on run left them."""
    conn = connect()
    try:
        names = [
            r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND substr(name, 1, 10) = 'sync_mark_'"
            ).fetchall()
        ]
        for name in names:
            # security-exempt: identifiers cannot be bound; names come from this database's sqlite_master, held to the sync prefix
            conn.execute(f"DROP TRIGGER {name}")
        conn.commit()
        if names:
            logger.info("ℹ️ team sync: off; the edit triggers are gone")
    finally:
        conn.close()


def stop_team_sync(app: FastAPI) -> None:
    """The app is closing."""
    service = getattr(app.state, "team_sync", None)
    if service is not None:
        service.stop()
