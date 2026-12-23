"""Folders route family — placeholder resolution + folder-explorer's folder search (Step 9).

    POST /api/resolve  {"ref": "<ref or absolute path>"}
        → {ref, path, resolved, unresolved, href, web_url}
          ``ref`` is the value folded back onto the placeholders (an absolute
          path pasted in the drawer becomes ``{onedrive}/…`` — the portable
          form the task stores); ``path`` is this server's resolved absolute
          path (display only); ``href`` the ``taskos://open?ref=…`` link;
          ``web_url`` the cloud twin from ``config.web_roots``, or null.
    GET  /api/folders/search?q=<terms>&limit=30
        → {q, items: [{path, ref, name, depth}], count}
          folder-explorer's v1 folder search (src/search/folder_explorer.py), each
          hit's path folded onto the placeholders; 503 ``folders_unavailable``
          with ``detail: {state, reason}`` when folder-explorer cannot answer
          (``not-configured`` · ``indexing`` · ``failed`` · ``unreachable``) —
          never an empty ``items`` that would read as "no folder matches".
    POST /api/folders/explorer-window
        → {path}  the folder of the front File Explorer window, read by folder-explorer
          (src/folders/explorer_window.py); answers a caller on this PC only. Each failure has its
          own code (``not_this_pc`` 403 · ``no_explorer_window`` 404 · ``explorer_unavailable``,
          ``folder_explorer_unreachable``, ``folder_explorer_outdated`` 502 ·
          ``folders_unavailable`` 503), never an empty ``path``. A POST so a cache never
          answers for the window that is in front now.

    POST /api/folders/heal  {"ref"}
        → src/folders/heal.py's outcome for one ref: ``found`` · ``healed`` (with
          ``new_ref``) · ``pick`` (``candidates``, ``nearest_ref``) · ``unmapped`` ·
          ``unavailable`` (folder-explorer's ``state`` and ``reason``). What the opener
          asks when a folder is not where its ref says; a ``moved`` answer rewrites
          every task folder and folder link storing the ref.
    POST /api/folders/pick  {"ref", "folder"}
        → {ref, new_ref, task_ids}  the owner's one-tap pick of a marked ref's new folder.
    POST /api/folders/check {"notify": bool}
        → the nightly link check's summary (healed, need a pick, not confirmed …), and
          ``posted`` (``sent`` · ``off`` · ``failed`` · ``skipped``) for its alert line.

``/api/resolve`` is a POST although it only reads: ``ref`` is a *query
parameter name on every tracking-parameter blocklist*, so a URL-cleaning
browser extension (uBlock Origin's "Remove tracking parameters", AdGuard,
ClearURLs, Brave shields) strips it by redirecting to the query-less URL —
the drawer's "paste an absolute path" then 422s on a server that never saw
the value. A body carries no query string, so no cleaner can touch it,
and the folder path stays out of the URL, the history and any access log.

The client lives on ``app.state.folder_explorer`` (built by the lifespan). The
``tasks folders …`` CLI calls these when the app is up.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.webapp.routers._helpers import error_response, require_feature
from src.core.db import get_db
from src.folders import heal, placeholders
from src.folders.explorer_window import front_explorer_folder
from src.search.folder_explorer import FolderExplorerClient, Unavailable
from src.search.folders_adapter import folder_item
from src.web.login_guard import notifier_for
from src.web.this_pc import is_this_pc

router = APIRouter(prefix="/api", tags=["folders"])


class ResolveBody(BaseModel):
    ref: str = Field(min_length=1)


class PickBody(BaseModel):
    ref: str = Field(min_length=1)
    folder: str = Field(min_length=1)


class CheckBody(BaseModel):
    notify: bool = True


def _heal_client(request: Request) -> FolderExplorerClient:
    """folder-explorer at this install's address, with the longer timeout a resolve needs."""
    return FolderExplorerClient(request.app.state.config.search.folder_explorer_url, timeout_s=heal.HEAL_TIMEOUT_S)




@router.post("/resolve")
def resolve(request: Request, body: ResolveBody) -> dict[str, Any]:
    cfg = request.app.state.config
    folded = placeholders.to_ref(body.ref, cfg.placeholders)
    r = placeholders.resolve(folded, cfg.placeholders, cfg.web_roots)
    return r.as_dict()


@router.get("/folders/search", dependencies=[Depends(require_feature("email"))])
def folders_search(
    request: Request,
    q: str = Query(min_length=1),
    limit: int = Query(default=30, ge=1, le=200),
) -> Any:
    client = getattr(request.app.state, "folder_explorer", None)
    if client is None:
        return error_response(503, "folders_unavailable", "folder search client not started",
                              detail={"state": "not-configured", "reason": "folder search client not started"})
    try:
        body = client.folders(q, limit)
    except Unavailable as exc:
        return error_response(503, "folders_unavailable", f"folder-explorer is {exc.state}: {exc.reason}",
                              detail={"state": exc.state, "reason": exc.reason})
    items = [folder_item(r, request.app.state.config.placeholders) for r in body.get("results") or []]
    return {"q": q, "items": items, "count": len(items)}


@router.post("/folders/explorer-window", dependencies=[Depends(require_feature("email"))])
async def folders_explorer_window(request: Request) -> Any:
    host = request.client.host if request.client else ""
    if not is_this_pc(host):
        return error_response(403, "not_this_pc", "The Explorer window can only be read from the PC itself")
    path = await run_in_threadpool(front_explorer_folder, getattr(request.app.state, "folder_explorer", None))
    return {"path": path}


@router.post("/folders/heal")
def folders_heal(request: Request, body: ResolveBody, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    cfg = request.app.state.config
    return heal.heal_ref(db, _heal_client(request), cfg.placeholders, body.ref).as_dict()


@router.post("/folders/pick")
def folders_pick(request: Request, body: PickBody, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    cfg = request.app.state.config
    ids = heal.pick_folder(db, cfg.placeholders, body.ref, body.folder)
    return {"ref": body.ref, "new_ref": placeholders.to_ref(body.folder, cfg.placeholders), "task_ids": ids}


@router.post("/folders/check")
def folders_check(request: Request, body: CheckBody, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    cfg = request.app.state.config
    summary = heal.check_all(db, _heal_client(request), cfg.placeholders)
    summary["posted"] = heal.post_summary(summary, notifier_for(cfg.alerts)) if body.notify else "skipped"
    return summary
