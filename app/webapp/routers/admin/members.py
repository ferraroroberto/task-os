"""Members route family — Settings → Team members and You are.

    GET    /api/members        → {members: [{id, name, owner, tasks: {open, all}}],
                                  you, author, writable}
    POST   /api/members        {name} → 201, the same body plus ``added`` {id, name}
    PATCH  /api/members/{id}   {name} → the same body (a rename: the id stays)
    DELETE /api/members/{id}?reassign_to=<id> → the same body; a member who still
                                  owns tasks needs ``reassign_to`` (409
                                  ``member_has_tasks`` with ``detail.tasks``
                                  otherwise), and those tasks move first — none
                                  is deleted
    GET    /api/members/names  → {names: [{name, member, comments, created, owned}]}:
                                  every name in the data with what it holds
    POST   /api/members/names/reassign {source, target, confirm, counts} → the same
                                  body plus ``moved`` (the counts) and ``backup`` (the
                                  file's name); rules: ``src.tasks.names``
    PUT    /api/you            {id} → the same body: who this install acts as, and so
                                  the name the other copies of a shared folder see

The members are the top-level ``people`` block of the config file the app
loaded; every write goes through ``src.settings.config.save_members`` and the app then
reloads that file, so a change applies at once — owner filters, task owners,
Time, sign-ins (a removed member's own token stops working) and the author of
new comments. Rules: ``src.members.edit``. Changing who is a member is the
install owner's (403 ``owner_only`` for anyone else); 409 ``config_readonly``
when the app runs on the sample or without a file.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.webapp.routers._helpers import error_response, resolve_actor
from src import tasks_repo as repo
from src.core.db import db_path, get_db
from src.markdown_mirror.backup import backup_before
from src.members import edit
from src.settings.config import AppConfig, Person, can_write_config, load_config, save_members
from src.sharing.settings import TeamSyncConfig
from src.tasks_repo import DEFAULT_ACTOR

logger = logging.getLogger(__name__)
router = APIRouter(tags=["members"])


class NameBody(BaseModel):
    name: str = ""


class YouBody(BaseModel):
    id: str = ""


class ReassignBody(BaseModel):
    source: str = ""
    target: str = ""
    confirm: str = ""
    counts: dict[str, int] = {}


def _pairs(config: AppConfig) -> list[tuple[str, str]]:
    return [(p.id, p.name) for p in config.people]


def _payload(config: AppConfig, conn: sqlite3.Connection) -> dict[str, Any]:
    owned = repo.owned_counts(conn)
    return {
        "members": [
            {
                "id": p.id,
                "name": p.name,
                "owner": i == 0,
                "tasks": owned.get(p.id, {"open": 0, "all": 0}),
            }
            for i, p in enumerate(config.people)
        ],
        "you": config.you,
        "author": config.install_name or DEFAULT_ACTOR,
        "writable": can_write_config(config.source_path),
    }


def _readonly() -> JSONResponse:
    return error_response(
        409, "config_readonly",
        "this install is running without its own config file, so there is nowhere to save the members",
    )


def not_owner(request: Request) -> JSONResponse | None:
    """The refusal of a change to who is a member, for anyone but the install owner."""
    viewer = getattr(request.state, "viewer", None)
    if viewer is None or not viewer.owner:
        return error_response(403, "owner_only", "only the install owner changes who is a member")
    return None


def apply_members(
    request: Request, members: edit.Members, *, team_sync: TeamSyncConfig | None = None,
) -> AppConfig | JSONResponse:
    """Write ``members`` (and the shared-folder settings, when given) to the config
    file, then run on what was written."""
    config = request.app.state.config
    people, you = members
    try:
        save_members(people, you, team_sync=team_sync, path=config.source_path)
    except OSError as exc:
        logger.warning("⚠️ could not save the members to %s: %s", config.source_path.name, exc)
        return error_response(500, "config_write_failed", "the config file could not be written")
    fresh = load_config(config.source_path)
    request.app.state.config = fresh
    repo.set_members([p.id for p in fresh.people], you=fresh.acting.id)
    mirror = getattr(request.app.state, "mirror", None)
    if mirror is not None:
        mirror.owner = fresh.install_name or DEFAULT_ACTOR
    return fresh


def _unnamed(config: AppConfig) -> TeamSyncConfig | None:
    """The shared-folder settings with no name of their own, so the name follows
    ``you``; ``None`` when they have none already."""
    return replace(config.team_sync, name="") if config.team_sync.name else None


def _gate(request: Request, *, owner_only: bool) -> AppConfig | JSONResponse:
    config = request.app.state.config
    if not can_write_config(config.source_path):
        return _readonly()
    refused = not_owner(request) if owner_only else None
    return refused if refused is not None else config


@router.get("/api/members")
def list_members(request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return _payload(request.app.state.config, db)


@router.post("/api/members", status_code=201, response_model=None)
def add_member(body: NameBody, request: Request, db: sqlite3.Connection = Depends(get_db)) -> Any:
    config = _gate(request, owner_only=True)
    if isinstance(config, JSONResponse):
        return config
    members, person = edit.add_member(config, body.name)
    fresh = apply_members(request, members)
    if isinstance(fresh, JSONResponse):
        return fresh
    logger.info("👥 member %s added", person.id)
    return {**_payload(fresh, db), "added": {"id": person.id, "name": person.name}}


@router.patch("/api/members/{member_id}", response_model=None)
def rename_member(
    member_id: str, body: NameBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> Any:
    config = _gate(request, owner_only=True)
    if isinstance(config, JSONResponse):
        return config
    # A stored shared-folder name that is this member's follows the rename.
    follows = member_id == config.acting.id and config.install_name is not None and config.name_mismatch is None
    members = edit.rename_member(config, member_id, body.name)
    fresh = apply_members(request, members, team_sync=_unnamed(config) if follows else None)
    if isinstance(fresh, JSONResponse):
        return fresh
    logger.info("👥 member %s renamed", member_id)
    return _payload(fresh, db)


@router.delete("/api/members/{member_id}", response_model=None)
def remove_member(
    member_id: str, request: Request, reassign_to: str | None = None,
    db: sqlite3.Connection = Depends(get_db),
) -> Any:
    config = _gate(request, owner_only=True)
    if isinstance(config, JSONResponse):
        return config
    members = edit.remove_member(config, member_id)
    owned = repo.owned_counts(db).get(member_id, {"open": 0, "all": 0})
    if owned["all"] and not reassign_to:
        return error_response(
            409, "member_has_tasks", "this member still owns tasks: say who they move to", {"tasks": owned},
        )
    target: Person | None = edit.check_reassign_target(config, member_id, reassign_to) if reassign_to else None
    # The tasks move while the member still exists, so a failed config write
    # leaves every task with a living owner.
    moved = repo.reassign_owner(db, member_id, target.id, actor=resolve_actor(request)) if target else 0
    fresh = apply_members(request, members)
    if isinstance(fresh, JSONResponse):
        return fresh
    logger.info("👥 member %s removed, %d task(s) moved", member_id, moved)
    return _payload(fresh, db)


@router.get("/api/members/names")
def list_names(request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return {"names": repo.name_inventory(db, _pairs(request.app.state.config))}


@router.post("/api/members/names/reassign", response_model=None)
def reassign_name(body: ReassignBody, request: Request, db: sqlite3.Connection = Depends(get_db)) -> Any:
    config = request.app.state.config
    refused = not_owner(request)
    if refused is not None:
        return refused
    moved, saved = repo.reassign_name(
        db, _pairs(config), body.source, body.target, confirm=body.confirm, expected=body.counts,
        backup=lambda: backup_before(db_path(), "reassign"), actor=resolve_actor(request),
    )
    return {"names": repo.name_inventory(db, _pairs(config)), "moved": moved, "backup": saved.name}


@router.put("/api/you", response_model=None)
def pick_you(body: YouBody, request: Request, db: sqlite3.Connection = Depends(get_db)) -> Any:
    config = _gate(request, owner_only=False)
    if isinstance(config, JSONResponse):
        return config
    fresh = apply_members(request, edit.pick_you(config, body.id.strip()), team_sync=_unnamed(config))
    if isinstance(fresh, JSONResponse):
        return fresh
    logger.info("👤 this install acts as member %s", fresh.you)
    return _payload(fresh, db)
