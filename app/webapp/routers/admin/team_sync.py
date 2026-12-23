"""Shared folder — Settings → Shared folder. Mounted only while the block is on
(``app/webapp/team_sync.py``), so every path here is a plain 404 otherwise.

    GET  /api/team-sync                    → folder, name, check_seconds, state, problem, pending,
                                             last_push, last_pull, conflicts, counted (what the folder
                                             held when last counted), others, mismatch; never touches the share
    PUT  /api/team-sync                    {"folder"?, "name"?, "check_seconds"?} → the same; a name is who
                                             "you" are: it picks that member, or adds them (the install
                                             owner only, 403 ``owner_only``); blank follows ``you``
    POST /api/team-sync/run                → asks for a sync, waits a moment, answers the same
    POST /api/team-sync/conflicts/{id}     {"choice": "mine" | "theirs" | "leave"} → the same
    POST /api/team-sync/copies/{peer}/retire → another copy, gone for good, no longer holds back removing
                                             old batches until it syncs again; 409 ``own_copy`` for this
                                             one, 404 ``unknown_copy`` for one the last sync did not read
"""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.webapp.routers._helpers import error_response, require_signed_in
from app.webapp.routers.admin.members import apply_members, not_owner
from src.members import edit
from src.settings.config import AppConfig, can_write_config, save_team_sync
from src.sharing.settings import BOUNDS, TeamSyncConfig
from src.team_sync.retire import OwnCopy
from src.team_sync.share import folder_problem

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/team-sync", tags=["team-sync"], dependencies=[Depends(require_signed_in)])

#: How long a sync asked for by hand is given before the answer goes out.
_RUN_WAIT_SECONDS = 1.5
#: Two fields saved one after the other must not each write the file as it was before both.
_saving = threading.Lock()
_LOW, _HIGH = BOUNDS["check_seconds"]


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: str | None = Field(default=None, max_length=500)
    name: str | None = Field(default=None, max_length=60)
    check_seconds: int | None = Field(default=None, ge=_LOW, le=_HIGH)


class ChoiceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal["mine", "theirs", "leave"]


@router.get("")
def read(request: Request) -> dict[str, Any]:
    return request.app.state.team_sync.status()


@router.put("")
def save(body: SettingsBody, request: Request) -> Any:
    with _saving:
        refused = _save(body, request)
    if refused is not None:
        return refused
    service = request.app.state.team_sync
    service.reset()
    service.wait(_RUN_WAIT_SECONDS)
    return service.status()


def _save(body: SettingsBody, request: Request) -> JSONResponse | None:
    """Write the changed settings to the config file and the running app; why not, else ``None``."""
    config = request.app.state.config
    if not can_write_config(config.source_path):
        return error_response(
            409, "config_readonly",
            "this install is running without its own config file, so there is nowhere to save this",
        )
    changes = {k: v.strip() if isinstance(v, str) else v for k, v in body.model_dump(exclude_none=True).items()}
    problem = folder_problem(changes["folder"]) if changes.get("folder") else None
    if problem:
        return error_response(422, "validation_error", problem)
    settings = TeamSyncConfig.from_raw({**config.team_sync.to_raw(), **changes})
    if changes.get("name"):
        return _save_name(request, config, settings)
    try:
        save_team_sync(settings, path=config.source_path)
    except OSError as exc:
        logger.warning("⚠️ could not save the shared folder settings (%s)", type(exc).__name__)
        return error_response(500, "config_write_failed", "the config file could not be written")
    request.app.state.config = replace(config, team_sync=settings)
    return None


def _save_name(request: Request, config: AppConfig, settings: TeamSyncConfig) -> JSONResponse | None:
    """Save ``settings`` with their name as the member this copy acts as, the one place it is kept."""
    if edit.member_named(config, settings.name) is None:
        refused = not_owner(request)
        if refused is not None:
            return refused
    done = apply_members(request, edit.pick_name(config, settings.name), team_sync=replace(settings, name=""))
    return done if isinstance(done, JSONResponse) else None


@router.post("/run")
def run(request: Request) -> dict[str, Any]:
    service = request.app.state.team_sync
    service.check()
    service.wait(_RUN_WAIT_SECONDS)
    return service.status()


@router.post("/conflicts/{conflict_id}")
def choose(conflict_id: int, body: ChoiceBody, request: Request) -> dict[str, Any]:
    service = request.app.state.team_sync
    service.resolve(conflict_id, body.choice)
    return service.status()


@router.post("/copies/{peer}/retire")
def retire_copy(peer: str, request: Request) -> Any:
    service = request.app.state.team_sync
    try:
        service.retire(peer)
    except OwnCopy as exc:
        return error_response(409, "own_copy", str(exc))
    except LookupError:
        return error_response(404, "unknown_copy", "no other copy by that id was read at the last sync")
    service.wait(_RUN_WAIT_SECONDS)
    return service.status()
