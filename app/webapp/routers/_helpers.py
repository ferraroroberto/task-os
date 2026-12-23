"""Shared bits for the routers: paths, the once-per-process build identity,
the actor resolver and the JSON error shape."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from src.members.team import NAME_COOKIE, member_from_cookie
from src.settings.features import OFF_REASON, Feature, FeatureOff, feature
from src.tasks_repo import DEFAULT_ACTOR
from src.web.static_versioning import BuildInfo

PROJECT_ROOT = Path(__file__).resolve().parents[3]
STATIC_DIR = PROJECT_ROOT / "app" / "webapp" / "static"

# Computed once at import: git SHA + fleet asset hash + build time. The tray
# restarts the webapp on every code change (restart recipe in CLAUDE.md), so
# there is no watcher and no per-request work.
BUILD_INFO = BuildInfo(STATIC_DIR, PROJECT_ROOT)

ACTOR_HEADER = "X-Actor"


def resolve_actor(request: Request, explicit: str | None = None) -> str:
    """Who is acting: an explicit body field → the ``X-Actor`` header → in
    team mode, the name this browser picked (``src.members.team``) → a member signed
    in with their own token → the member this install acts as (``you``) → the first
    configured team member (the owner's name: with a top-level ``people``
    block, the first member's) → ``"me"``."""
    if explicit and explicit.strip():
        return explicit.strip()
    header = request.headers.get(ACTOR_HEADER, "").strip()
    if header:
        return header
    config = getattr(request.app.state, "config", None)
    team = getattr(config, "team", None)
    if team is not None:
        picked = member_from_cookie(request.cookies.get(NAME_COOKIE), team)
        if picked:
            return picked
    viewer = getattr(request.state, "viewer", None)
    if viewer is not None and viewer.name and config is not None and not viewer.owner:
        return viewer.name
    return getattr(config, "install_name", None) or DEFAULT_ACTOR


def require_signed_in(request: Request) -> None:
    """Route dependency: refuse unless :class:`src.web.auth.AuthMiddleware` admitted a credential.

    The middleware records its verdict on the request (``loopback``, ``token``
    or ``team`` for a caller it let in; ``public`` for an exempt path, which
    carries no credential). A route that must never be reachable on an exempt
    path, such as the restart, depends on this so it cannot be mounted open,
    and an app built without the middleware refuses it too.
    """
    if getattr(request.state, "auth", None) not in ("loopback", "token", "team"):
        raise HTTPException(status_code=401, detail="authentication required")


def sets_owner_password(request: Request) -> bool:
    """Whether this request may read or set the install owner's password.

    The owner's own credential or this PC. A team sign-in never may, whichever
    name it picked: ``src.web.auth.resolve_viewer`` gives it no owner's rights.
    """
    viewer = getattr(request.state, "viewer", None)
    return viewer is not None and viewer.owner


def require_owner_password(request: Request) -> None:
    """Route dependency of the Settings password route (:func:`sets_owner_password`)."""
    require_signed_in(request)
    if not sets_owner_password(request):
        raise HTTPException(status_code=403, detail="only the install owner sets this password")


def require_feature(key: str) -> Callable[[Request], None]:
    """A route dependency that answers 409 ``feature_off`` while this machine has
    switched the block ``key`` off (``src/settings/features.py``). Read per request from
    ``app.state.config``, so a switch takes effect with no restart."""
    label = (feature(key) or Feature(key, key, "")).label

    def _dependency(request: Request) -> None:
        if key in request.app.state.config.features_off:
            raise FeatureOff(f"{label} is {OFF_REASON}")

    return _dependency


def error_response(
    status: int, code: str, message: str, detail: Any = None, headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """The one JSON error envelope every route family emits. ``headers`` carries
    what the status needs to be useful (a 429's ``Retry-After``)."""
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if detail is not None:
        body["error"]["detail"] = detail
    return JSONResponse(body, status_code=status, headers=dict(headers) if headers else None)


def service_unavailable(service: Any, code: str, name: str) -> JSONResponse:
    """The 409 for a background service that is off — or was never started.

    ``service`` is what the lifespan put on ``app.state`` (``None`` when it
    built none); its own ``reason`` says which of its failures applies. A
    missing service, and a blank reason, are worded here — the message is
    never null.
    """
    if service is None:
        return error_response(409, code, f"{name} service not started")
    return error_response(409, code, service.reason or f"{name} is off")
