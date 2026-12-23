"""Resuming a task's AI conversation (Settings → Conversations, the link's menu).

    GET /api/conversations/settings
        → {resume_in, launcher_url, launchers: [{id, label, port}]}
    PUT /api/conversations/settings   {resume_in, launcher_url}
        → the same. A launcher target is checked first: 422 ``launcher_address``
          for an address that cannot be one, 422 ``launcher_unreachable`` when
          nothing answers as a launcher on its port of this PC; 409
          ``config_readonly`` on the committed sample, which is never written.
    GET /api/conversations/resolve?session=session_…
        → {conversation_id}: the local Claude Code conversation that web session
          is (src/conversations/transcripts.py); 404 ``conversation_not_found``.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.webapp.features import switching
from app.webapp.routers._helpers import error_response
from src.conversations.transcripts import find_conversation
from src.settings.config import can_write_config, save_conversations
from src.settings.conversations import (
    LAUNCHERS,
    TARGETS,
    AddressError,
    ConversationsConfig,
    launcher,
    normalize_address,
    probe_launcher,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resume_in: str
    launcher_url: str = Field(default="", max_length=300)


def _settings(request: Request) -> dict[str, Any]:
    conv = request.app.state.config.conversations
    return {
        "resume_in": conv.resume_in,
        "launcher_url": conv.launcher_url,
        "launchers": [{"id": lnch.id, "label": lnch.label, "port": lnch.port} for lnch in LAUNCHERS],
    }


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    return _settings(request)


@router.put("/settings")
async def put_settings(body: SettingsBody, request: Request) -> Any:
    if body.resume_in not in TARGETS:
        return error_response(422, "validation_error", f"resume_in must be one of {', '.join(TARGETS)}")
    url = body.launcher_url.strip()
    if launcher(body.resume_in) is not None:
        try:
            url, port = normalize_address(url, body.resume_in)
        except AddressError as exc:
            return error_response(422, "launcher_address", str(exc))
        try:
            build = await run_in_threadpool(probe_launcher, port)
        except AddressError as exc:
            return error_response(422, "launcher_unreachable", str(exc))
        logger.info("ℹ️ conversations: %s answers on port %d (build %s)", body.resume_in, port, build)
    with switching:
        config = request.app.state.config
        if not can_write_config(config.source_path):
            return error_response(
                409, "config_readonly",
                "this install is running without its own config file, so there is nowhere to save the choice",
            )
        # The CLI checks no address, so an unchecked one is never stored over the last good one.
        conv = ConversationsConfig(body.resume_in, url if launcher(body.resume_in) else config.conversations.launcher_url)
        try:
            save_conversations(conv, path=config.source_path)
        except OSError as exc:
            logger.warning("⚠️ could not save conversations to %s: %s", config.source_path.name, exc)
            return error_response(500, "config_write_failed", "the config file could not be written")
        request.app.state.config = replace(config, conversations=conv)
    logger.info("ℹ️ conversations: resume in %s%s", conv.resume_in, f" at {conv.launcher_url}" if conv.launcher_url else "")
    return _settings(request)


@router.get("/resolve")
async def resolve(session: str = Query(max_length=80)) -> Any:
    conversation_id = await run_in_threadpool(find_conversation, session)
    if conversation_id is None:
        return error_response(404, "conversation_not_found", "this PC has no Claude Code transcript for that session")
    return {"conversation_id": conversation_id}
