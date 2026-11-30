"""Available features at runtime — what a switch does to the running app.

``src/features.py`` owns the table of blocks and the config key; this module owns
the three things a switch changes while the process is up:

- :func:`apply_features` — start the background services of every block that is on
  and stop those of every block that is off (idempotent, so the lifespan and a
  toggle both call it);
- :func:`feature_rows` — each block's state for Settings: on / off, and
  *unavailable* with the reason when its dependency is missing on this machine
  (read from the services' own status, never decided here);
- :func:`off_section` — the stand-in a ``GET /api/status`` section becomes while
  its block is off, so every row reads "off" with the one reason.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI

from app.webapp.team_sync import apply_team_sync
from src.features import FEATURES, OFF_REASON, PUBLISH_ADDRESS, TEAM_SYNC
from src.sharing.publisher import path_problem

logger = logging.getLogger(__name__)

#: The services with a background thread, by block. Every other service is a
#: client with nothing to keep running: the routes and the UI are its only surface.
THREADED: dict[str, tuple[str, ...]] = {
    "issues": ("issues",),
    "email": ("capture",),
    "mirror": ("mirror", "backup"),
}


def apply_features(app: FastAPI) -> None:
    """Start the threaded services of the blocks that are on, stop those of the blocks that are off."""
    off = app.state.config.features_off
    for key, names in THREADED.items():
        for name in names:
            service = getattr(app.state, name, None)
            if service is None:
                continue
            if key in off:
                service.stop()
            else:
                service.start()
    apply_team_sync(app)
    if off:
        logger.info("ℹ️ features: off on this machine — %s", ", ".join(sorted(off)))


def off_section(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """A status section for a switched-off block."""
    return {"enabled": False, "configured": False, "reason": OFF_REASON, "feature_off": True, **(extra or {})}


def _problem(*sections: dict[str, Any] | None) -> str | None:
    """The first reason among ``sections`` when none of them is on, else ``None``.

    A section is on when it says ``enabled`` or ``configured``; one that says neither,
    or is missing, is the block's dependency being absent.
    """
    reasons: list[str] = []
    for section in sections:
        if section and (section.get("enabled") or section.get("configured")):
            return None
        reasons.append(str((section or {}).get("reason") or "not started"))
    return reasons[0] if reasons else None


def unavailable_reason(app: FastAPI, key: str) -> str | None:
    """Why block ``key`` cannot work on this machine whatever its switch says, else ``None``.

    Only blocks with a dependency can be unavailable: the time tracker is the app's
    own data. Reads what each service already knows from its config and attributes —
    no fetch, no probe — so a switched-off block is never touched (the caller skips it).
    """
    state = app.state
    if key == "calendar":
        return None if app.state.config.calendar.ics_url.strip() else "calendar.ics_url is blank — no calendar connected"
    if key == "issues":
        return None if state.issues.enabled else state.issues.reason
    if key == "email":
        return _problem(state.folder_explorer.summary())
    if key == "ai":
        return _problem(state.ai.status(), state.voice.status())
    if key == PUBLISH_ADDRESS:
        return path_problem(app.state.config.network_sharing.host_ip_file)
    if key == TEAM_SYNC:
        return state.team_sync.unavailable()
    if key == "mirror":
        return _problem(
            {"enabled": state.mirror.enabled, "reason": state.mirror.reason},
            {"enabled": state.backup.enabled, "reason": state.backup.reason},
        )
    return None


def feature_rows(app: FastAPI) -> list[dict[str, Any]]:
    """Every block, in order: ``{key, label, summary, enabled, opt_in, available, reason}``.

    An opt-in block that is on also carries ``detail`` (its last outcome),
    ``attention`` and ``pending``: an enabled switch never reads as success on its own."""
    config = app.state.config
    rows: list[dict[str, Any]] = []
    for f in FEATURES:
        enabled = f.key not in config.features_off if f.default_on else f.key in config.features_on
        # A block that is off is not asked: the answer would touch its service.
        reason = unavailable_reason(app, f.key) if enabled else None
        row: dict[str, Any] = {
            "key": f.key, "label": f.label, "summary": f.summary, "enabled": enabled,
            "opt_in": not f.default_on, "available": reason is None, "reason": reason,
        }
        if f.key == PUBLISH_ADDRESS and enabled and reason is None:
            row.update(app.state.publisher.row_fields())
        if f.key == TEAM_SYNC and enabled and reason is None:
            row.update(app.state.team_sync.row_fields())
        rows.append(row)
    return rows
