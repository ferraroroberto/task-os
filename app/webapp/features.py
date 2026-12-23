"""Available features at runtime — what a switch does to the running app.

``src/settings/features.py`` owns the table of blocks and the config key; this module owns
the three things a switch changes while the process is up:

- :func:`apply_features` — start the background services of every block that is on
  and stop those of every block that is off (idempotent, so the lifespan and a
  toggle both call it);
- :func:`feature_rows` — each block's state for Settings: on / off, and
  *unavailable* with the reason when its dependency is missing on this machine
  (read from the services' own status, never decided here), or *unknown* when reading
  that status raised, so one block never takes the list down;
- :func:`off_section` — the stand-in a ``GET /api/status`` section becomes while
  its block is off, so every row reads "off" with the one reason.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from fastapi import FastAPI

from app.webapp.team_sync import apply_team_sync
from src.settings.features import FEATURES, OFF_REASON, PUBLISH_ADDRESS, TEAM_SYNC
from src.sharing.publisher import path_problem

logger = logging.getLogger(__name__)

#: Held while a switch is applied and while the list is read: the new config says a block
#: is on before its service exists, and a read in that gap would find nothing to ask.
switching = threading.Lock()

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


def _status_fields(app: FastAPI, key: str) -> dict[str, Any]:
    """An enabled block's reading: whether it can work here and, for an opt-in block, how it went."""
    reason = unavailable_reason(app, key)
    fields: dict[str, Any] = {"available": reason is None, "reason": reason}
    if key == PUBLISH_ADDRESS and reason is None:
        fields.update(app.state.publisher.row_fields())
    if key == TEAM_SYNC and reason is None:
        fields.update(app.state.team_sync.row_fields())
    return fields


def _read_status(app: FastAPI, key: str) -> dict[str, Any]:
    """:func:`_status_fields`, or *unknown* when reading raised: never available, never a 500.

    The list is read again and again, so a failure is logged with its traceback once,
    and again only after the block has read or failed differently in between."""
    logged: dict[str, str] = app.state.feature_read_failures
    try:
        fields = _status_fields(app, key)
    except Exception as exc:  # noqa: BLE001 -- whatever one block raises, the others must still answer
        error = type(exc).__name__
        if logged.get(key) != error:
            logged[key] = error
            logger.exception("❌ features: the status of %s could not be read", key)
        # The class only: an exception's text can carry a path.
        return {"available": False, "unknown": True, "reason": f"the status could not be read ({error})"}
    logged.pop(key, None)
    return fields


def feature_rows(app: FastAPI) -> list[dict[str, Any]]:
    """Every block, in order: ``{key, label, summary, enabled, opt_in, available, reason}``.

    An opt-in block that is on also carries ``detail`` (its last outcome),
    ``attention`` and ``pending``: an enabled switch never reads as success on its own.
    A block whose status cannot be read carries ``unknown`` instead."""
    with switching:
        return _rows(app)


def _rows(app: FastAPI) -> list[dict[str, Any]]:
    config = app.state.config
    rows: list[dict[str, Any]] = []
    for f in FEATURES:
        enabled = f.key not in config.features_off if f.default_on else f.key in config.features_on
        # A block that is off is not asked: the answer would touch its service.
        status = _read_status(app, f.key) if enabled else {"available": True, "reason": None}
        rows.append({
            "key": f.key, "label": f.label, "summary": f.summary, "enabled": enabled,
            "opt_in": not f.default_on, **status,
        })
    return rows
