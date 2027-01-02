"""Mirror + backup route family — the install status and on-demand runs.

    GET  /api/status          {https, auth: {enabled, password, client},
                               mirror: {enabled, dir, files, last_export, last_import,
                               errors, events, …}, backup: {enabled, dir, last_file, next_run, …},
                               folders: {enabled, reason, url} (folder-explorer's address; its live state is GET /api/search/status),
                               capture: {enabled, reason, source, poll_minutes, last_run,
                               last_result, last_error, next_run, running},
                               voice: {enabled, reason, url, serving, checked_at},
                               ai: {enabled, reason, model, checked_at},
                               archive: {configured, reason, running, repo, candidates,
                               confidence_threshold, timeout_seconds, last_run,
                               last_error},
                               calendar: {configured, reason, state, error, source,
                               fetched_at, failing_since, stale, refreshing,
                               events_today, …} (the host only, never the URL),
                               opener: {install, uninstall, env_template, installed_here},
                               placeholders: {…},
                               author: {you, author}}
                              — the one status the Settings pane reads (the https /
                              auth part comes from routers/auth.access_status; the
                              folder index + opener parts are Step 9; the AI state
                              drives both Board and Settings)
    POST /api/mirror/export   full export now → {tasks, written, removed}
    POST /api/mirror/import   one watcher pass now → {checked, imported, errors}
    GET  /api/mirror/events   every standing import conflict/rejection, most recent first
                               (the Settings mirror card's "inspect")
    DELETE /api/mirror/events clear every standing event → {cleared}
    POST /api/backup          one backup now → {file, dir} (409 when disabled)

The services live on ``app.state.mirror`` / ``app.state.backup`` (started by
the lifespan); when the mirror is not configured the status says so and the
run endpoints answer 409 with the reason — never a silent no-op. The
``tasks`` CLI calls these when the app is up so a single process owns the
watcher's bookkeeping.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.webapp.features import off_section
from app.webapp.routers._helpers import error_response, require_feature, service_unavailable
from app.webapp.routers.admin.auth import access_status
from src import tasks_repo
from src.core.db import get_db
from src.folders import opener
from src.members.team import author_status
from src.web.certs import served_pin

router = APIRouter(prefix="/api", tags=["mirror"])


def _services(request: Request) -> tuple[Any, Any]:
    return getattr(request.app.state, "mirror", None), getattr(request.app.state, "backup", None)


@router.get("/status")
def status(request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    mirror, backup = _services(request)
    folder_explorer = getattr(request.app.state, "folder_explorer", None)
    capture = getattr(request.app.state, "capture", None)
    voice = getattr(request.app.state, "voice", None)
    enrich = getattr(request.app.state, "enrich", None)
    ai = getattr(request.app.state, "ai", None)
    archive = getattr(request.app.state, "archive", None)
    calendar = getattr(request.app.state, "calendar", None)
    ph = dict(request.app.state.config.placeholders)
    off = request.app.state.config.features_off

    def section(key: str, service: Any, read: Callable[[Any], dict[str, Any]], missing: str,
                extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """A section's status: the switched-off stand-in (the service is not asked, so a
        probe or a fetch never runs for it), else the service's own, else "not started"."""
        if key in off:
            return off_section(extra)
        return read(service) if service else {"enabled": False, "reason": missing, **(extra or {})}

    return {
        **access_status(request),
        "author": author_status(request.app.state.config),
        "mirror": section("mirror", mirror, lambda s: s.status(db), "mirror service not started"),
        "backup": section("mirror", backup, lambda s: s.status(), "backup service not started"),
        "folders": section("email", folder_explorer, lambda s: s.summary(), "folder search client not started"),
        "capture": section("email", capture, lambda s: s.status(), "capture service not started"),
        "voice": section("ai", voice, lambda s: s.status(), "voice service not started"),
        "enrich": section("ai", enrich, lambda s: s.status(), "enrichment service not started"),
        "ai": section("ai", ai, lambda s: s.status(), "AI service not started"),
        "archive": section(
            "email", archive, lambda s: s.status(db), "archive service not started", {"configured": False},
        ),
        "calendar": section(
            "calendar", calendar, lambda s: s.status(), "calendar service not started", {"state": "off", "configured": False},
        ),
        "opener": opener.status(ph, served_pin(request.url.hostname or "") if request.url.scheme == "https" else None),
        "placeholders": ph,
    }


@router.post("/mirror/export", dependencies=[Depends(require_feature("mirror"))])
def mirror_export(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Any:
    mirror, _ = _services(request)
    if mirror is None or not mirror.enabled:
        return service_unavailable(mirror, "mirror_disabled", "mirror")
    return mirror.export_all(db)


@router.post("/mirror/import", dependencies=[Depends(require_feature("mirror"))])
def mirror_import(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Any:
    mirror, _ = _services(request)
    if mirror is None or not mirror.enabled:
        return service_unavailable(mirror, "mirror_disabled", "mirror")
    return mirror.import_tick(db)


@router.get("/mirror/events")
def mirror_events(db: sqlite3.Connection = Depends(get_db)) -> Any:
    return {"events": tasks_repo.list_mirror_events(db)}


@router.delete("/mirror/events")
def mirror_events_clear(db: sqlite3.Connection = Depends(get_db)) -> Any:
    return {"cleared": tasks_repo.clear_mirror_events(db)}


@router.post("/backup", dependencies=[Depends(require_feature("mirror"))])
def backup_now(request: Request) -> Any:
    _, backup = _services(request)
    if backup is None or not backup.enabled:
        return service_unavailable(backup, "backup_disabled", "backup")
    target = backup.run_now()
    if target is None:
        return error_response(500, "backup_failed", backup.last_error or "backup failed")
    return {"file": target.name, "dir": str(target.parent), "path": str(target)}
