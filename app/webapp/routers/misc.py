"""Shell + liveness + build-identity routes.

    GET /              → the PWA shell (index.html, asset URLs hash-stamped,
                         served no-cache so a deploy is picked up on reload;
                         ETag + If-None-Match → a bodyless 304 on a repeat)
    GET /static/js-bundle/{name} → one built ES-module bundle file (the entry
                         plus shared chunks); 404 until the background build
                         lands, or for good when Node is missing
    GET /healthz       → liveness probe (200 while the process answers)
    GET /api/version   → {git_sha, built_at, asset_hash, schema_version} —
                         the build-identity contract the restart recipe
                         verifies against (a stale process passes /healthz;
                         it cannot fake this)
    GET /opener/opener.js  → the per-PC folder opener (Step 9), served as text
    GET /opener/opener.ps1   so a second PC's install one-liner can
    GET /opener/opener.cmd   Invoke-WebRequest them (public — see src/web/auth.py).
                         All three: opener.js is what gets registered, opener.ps1
                         resumes sessions, and the last two stand in where a
                         policy blocks the first.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse

from app.webapp.routers._helpers import BUILD_INFO, STATIC_DIR
from src.core.db import db_path, get_db, schema_version
from src.folders.opener import HANDLER_PATH, LAUNCHER_PATH, POWERSHELL_PATH
from src.health_routes import health_router
from src.js_bundle import BUNDLE_DIR, JsBundleHost, expand_preloads
from src.web.static_versioning import IMMUTABLE_CACHE_CONTROL

logger = logging.getLogger(__name__)

router = APIRouter()
# The fleet's standard liveness and build identity routes (vendored).
router.include_router(health_router(service="task-os", version=False))


_INDEX_CACHE_CONTROL = "no-cache, must-revalidate"

#: ``off`` serves the module graph module by module (the unit suite sets it, so no
#: test spawns a Node build); any other value, or none, bundles at start.
JS_BUNDLE_ENV = "TASKOS_JS_BUNDLE"
#: The module the shell loads; its static import graph is what gets bundled.
SHELL_ENTRY = "app.js"


def build_js_bundle_host() -> JsBundleHost | None:
    """The ES-module bundle host for this process, or ``None`` when switched off.

    The build cache sits beside the database, so an instance on ``TASKOS_DB_PATH``
    or in a linked worktree never writes into the everyday runtime-data folder.
    """
    if os.environ.get(JS_BUNDLE_ENV, "").strip().lower() == "off":
        logger.info("ℹ️ %s=off: the ES modules are served separately", JS_BUNDLE_ENV)
        return None
    return JsBundleHost(STATIC_DIR, db_path().parent / BUNDLE_DIR, BUILD_INFO.fleet_hash, entry=SHELL_ENTRY)


def _rendered_shell(request: Request, source: str) -> str:
    """``source`` with its modulepreload markers expanded and, once built, its entry on the bundle.

    Expanded once per (page text, bundle), unstamped: without a bundle the
    expansion reads every module on disk, which is no work to repeat on each
    page load. The caller stamps it, so a new build identity is a new page.
    """
    host: JsBundleHost | None = request.app.state.js_bundle
    bundle = host.bundle if host is not None else None
    key = (hashlib.sha256(source.encode("utf-8")).digest(), id(bundle))
    cached = getattr(request.app.state, "shell_cache", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    html = host.render_shell(source) if host is not None else expand_preloads(source, STATIC_DIR)
    request.app.state.shell_cache = (key, html)
    return html


def _etag_of(html: str) -> str:
    """Weak validator of the stamped page. The stamp names the fleet hash of
    every static file, so any asset edit or new build is a new page and a new
    tag: a 304 can never outlive a build."""
    return 'W/"' + hashlib.sha256(html.encode("utf-8")).hexdigest()[:20] + '"'


def _matches(if_none_match: str | None, etag: str) -> bool:
    """``If-None-Match`` against ``etag`` — weak comparison, ``*`` and lists tolerated."""
    if not if_none_match:
        return False
    wanted = etag.removeprefix("W/")
    for candidate in (c.strip() for c in if_none_match.split(",")):
        if candidate == "*" or candidate.removeprefix("W/") == wanted:
            return True
    return False


@router.get("/", include_in_schema=False)
async def index(request: Request) -> Response:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=500, detail="index.html missing")
    html = BUILD_INFO.stamp_html(_rendered_shell(request, index_path.read_text(encoding="utf-8")))
    # The switched-off feature blocks ride the page itself, so a hidden tab is
    # hidden at first paint rather than after a fetch (the keys are a fixed set).
    off = request.app.state.config.features_off
    if off:
        # security-exempt: the value is config-file feature keys filtered to the fixed KEYS set, never request data
        html = html.replace('<html lang="en">', f'<html lang="en" data-features-off="{" ".join(sorted(off))}">', 1)
    # The shell must always revalidate: a cached shell pointing at an old
    # ?v= entry module would defeat the fleet-hash cache-busting entirely.
    # The validator makes that revalidation a bodyless 304 on a relaunch.
    etag = _etag_of(html)
    headers = {"Cache-Control": _INDEX_CACHE_CONTROL, "ETag": etag}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return HTMLResponse(html, headers=headers)


@router.get(f"/static/{BUNDLE_DIR}/{{name}}", include_in_schema=False)
async def js_bundle_file(request: Request, name: str) -> Response:
    host: JsBundleHost | None = request.app.state.js_bundle
    hit = host.file(name) if host is not None else None
    if hit is None:
        return Response(status_code=404)
    body, media_type = hit
    return Response(body, media_type=media_type, headers={"Cache-Control": IMMUTABLE_CACHE_CONTROL})


def _opener_file(path: Path) -> FileResponse:
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{path.name} missing")
    return FileResponse(
        str(path), media_type="text/plain; charset=utf-8", filename=path.name,
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/opener/opener.cmd", include_in_schema=False)
async def opener_handler() -> FileResponse:
    return _opener_file(HANDLER_PATH)


@router.get("/opener/opener.ps1", include_in_schema=False)
async def opener_powershell() -> FileResponse:
    return _opener_file(POWERSHELL_PATH)


@router.get("/opener/opener.js", include_in_schema=False)
async def opener_launcher() -> FileResponse:
    return _opener_file(LAUNCHER_PATH)


@router.get("/api/version")
async def version(db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    payload: dict[str, Any] = dict(BUILD_INFO.as_dict())
    # ``None`` (not a number) when the settings table is missing — an
    # unestablished fact is reported as unknown, never folded into "fine".
    payload["schema_version"] = schema_version(db)
    return payload
