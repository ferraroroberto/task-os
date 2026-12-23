"""The period digest's sections — which parts this machine builds (Settings → Period digest).

    GET /api/digest/sections
        → {"sections": [{key, label, summary, enabled}, …]} in the order of
          ``src/settings/digest.py``.
    PUT /api/digest/sections/{key}   {"enabled": bool}
        → the same list. Writes the machine-local ``digest.sections`` block of the
          config file the app loaded; the next digest read follows it. 409
          ``config_readonly`` when the app runs on the committed sample, which is
          never written.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from app.webapp.features import switching
from app.webapp.routers._helpers import error_response
from src.settings.config import can_write_config, save_digest_sections
from src.settings.digest import SECTIONS, section

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/digest", tags=["digest"])


class SectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _rows(request: Request) -> dict[str, Any]:
    on = request.app.state.config.digest_sections
    return {
        "sections": [
            {"key": s.key, "label": s.label, "summary": s.summary, "enabled": s.key in on}
            for s in SECTIONS
        ]
    }


@router.get("/sections")
def list_sections(request: Request) -> dict[str, Any]:
    return _rows(request)


@router.put("/sections/{key}")
def set_section(key: str, body: SectionBody, request: Request) -> Any:
    if section(key) is None:
        return error_response(404, "not_found", f"no digest section named {key!r}")
    # the one lock every live config switch takes: two writes never drop each other
    with switching:
        config = request.app.state.config
        if not can_write_config(config.source_path):
            return error_response(
                409, "config_readonly",
                "this install is running without its own config file, so there is nowhere to save the switch",
            )
        on = config.digest_sections | {key} if body.enabled else config.digest_sections - {key}
        # The file first: a switch the config cannot hold is never half-applied.
        try:
            save_digest_sections(on, path=config.source_path)
        except OSError as exc:
            logger.warning("⚠️ could not save digest sections to %s: %s", config.source_path.name, exc)
            return error_response(500, "config_write_failed", "the config file could not be written")
        request.app.state.config = replace(config, digest_sections=on)
    logger.info("ℹ️ digest: section %s switched %s", key, "on" if body.enabled else "off")
    return _rows(request)
