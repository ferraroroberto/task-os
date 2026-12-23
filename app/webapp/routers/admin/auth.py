"""Login page, the token/password → cookie swap, team mode's pick-your-name,
and the access status.

    GET  /login        → the sign-in page (one field: token or password), and
                         in team mode the pick-your-name step (``?step=name``);
                         public — it is where a denied page request lands
    POST /api/login    → {secret} → a client that has typed too many wrong
                         ones gets 429 + ``Retry-After`` first (``src.login_lockout``;
                         this PC, loopback, is exempt); else verifies a member's
                         bearer token or optional password (src.web.auth) and sets
                         the ``taskos_token`` cookie for 90 days to that member's
                         own token (the owner's, or a member's ``auth.people``
                         one); in team mode the team password
                         sets the ``taskos_team`` cookie instead (``via:
                         "team"``); 401 on refusal, 503 when no token is
                         configured (nothing to hand back)
    POST /api/logout   → clears the cookie (and, in team mode, the team + name cookies)
    GET  /api/me       → {id, name, via, author, pc, sets_password, people: [{id, name}]} — who this request
                         is (``src.web.auth.resolve_viewer``), the name an unnamed write from
                         it is signed with (``author``: how the drawer tells a person's own
                         comments from the rest), whether it comes from this
                         PC itself (``src.web.this_pc``; the Explorer-window pick is offered
                         only there), whether it may set the owner's password (Settings
                         shows that row only then) and the install's members
    GET  /api/team     → {enabled, people: [{name, avatar}], you} — who can be
                         picked and who this browser is
    POST /api/team/name → {name} → sets the ``taskos_name`` cookie (an
                         authorship label, not a credential — src/members/team.py);
                         409 with team mode off, 422 for a name not in ``team.people``
    GET  /api/team/avatars/{index} → that person's ``data/avatars`` image, 404 without one

``access_status(request)`` — ``{https, auth: {enabled, password, client}}``:
how this request came in and what the install accepts. Folded into the one
``GET /api/status`` (``routers/mirror``) that drives the Settings pane, beside
``src.members.team.author_status`` — ``{you, author}``: the member this install acts as
(``routers/members``' ``PUT /api/you``) and the name an unnamed write is signed with.

Failed and successful sign-ins are logged with the client host (info level)
so a phone-side review is one grep of ``data/logs/task-os.log``. A presented
secret is never logged — only its length.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from app.webapp.routers._helpers import (
    BUILD_INFO,
    STATIC_DIR,
    error_response,
    resolve_actor,
    sets_owner_password,
)
from src import remote_bind
from src.login_lockout import retry_after_header
from src.members.team import NAME_COOKIE, avatar_file, encode_name, member_from_cookie
from src.settings.config import AppConfig, AuthConfig, TeamConfig
from src.web.auth import (
    COOKIE_MAX_AGE,
    COOKIE_NAME,
    TEAM_COOKIE,
    check_secret,
    is_loopback,
    team_session,
    token_person,
)
from src.web.certs import password_set, running_bind_state
from src.web.this_pc import is_this_pc

logger = logging.getLogger(__name__)
router = APIRouter()


class LoginBody(BaseModel):
    secret: str = ""


class NameBody(BaseModel):
    name: str = ""


def _auth(request: Request) -> AuthConfig:
    return request.app.state.config.auth


def _team(request: Request) -> TeamConfig:
    return request.app.state.config.team


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


def _set_cookie(response: JSONResponse, request: Request, name: str, value: str) -> None:
    response.set_cookie(
        name,
        value,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


@router.get("/login", include_in_schema=False)
async def login_page() -> HTMLResponse:
    page = STATIC_DIR / "login.html"
    if not page.exists():
        raise HTTPException(status_code=500, detail="login.html missing")
    html = BUILD_INFO.stamp_html(page.read_text(encoding="utf-8"))
    return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})


@router.post("/api/login")
async def login(body: LoginBody, request: Request) -> JSONResponse:
    auth = _auth(request)
    team = _team(request)
    host = _client(request)
    lockout = request.app.state.login_lockout
    # The PC itself is the owner (the same loopback test the access gate uses):
    # it is never counted and never locked out.
    exempt = is_loopback(host)
    wait = 0.0 if exempt else lockout.retry_after(host)
    if wait > 0:
        logger.warning("🚨 sign-in from %s refused: too many wrong passwords", host)
        raise HTTPException(status_code=429, detail="too many attempts", headers=retry_after_header(wait))
    if not auth.enabled:
        logger.warning("⚠️ login attempt from %s but no auth token is configured (scripts/gen_token.py)", host)
        raise HTTPException(status_code=503, detail="no auth token configured — run scripts/gen_token.py on the host")
    signed = check_secret(body.secret, auth, team)
    if signed is None:
        logger.warning("🚨 failed sign-in from %s (%d chars presented)", host, len(body.secret))
        if not exempt:
            lockout.record_failure(host)
        raise HTTPException(status_code=401, detail="wrong token or password")
    lockout.reset(host)
    how = signed.via
    if how == "team":
        logger.info("🔓 sign-in from %s via team", host)
        session = team_session(auth, team)
        if session is None:  # unreachable: check_secret answers "team" only when one exists
            raise HTTPException(status_code=401, detail="wrong token or password")
        you = member_from_cookie(request.cookies.get(NAME_COOKIE), team)
        response = JSONResponse({"ok": True, "via": how, "you": you})
        _set_cookie(response, request, TEAM_COOKIE, session)
        return response
    # The member's own token: the cookie is what says who signed in.
    logger.info("🔓 sign-in from %s via %s as member %s", host, how, token_person(signed.token, auth))
    response = JSONResponse({"ok": True, "via": how})
    _set_cookie(response, request, COOKIE_NAME, signed.token)
    return response


@router.post("/api/logout")
async def logout(request: Request) -> JSONResponse:
    logger.info("🔒 sign-out from %s", _client(request))
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/")
    if _team(request).enabled:
        response.delete_cookie(TEAM_COOKIE, path="/")
        response.delete_cookie(NAME_COOKIE, path="/")
    return response


@router.get("/api/me")
async def me(request: Request) -> dict[str, Any]:
    viewer = getattr(request.state, "viewer", None)
    return {
        "id": viewer.id if viewer else None,
        "name": viewer.name if viewer else None,
        "via": viewer.via if viewer else "unknown",
        "author": resolve_actor(request),
        "pc": is_this_pc(request.client.host if request.client else ""),
        "sets_password": sets_owner_password(request),
        "people": [{"id": p.id, "name": p.name} for p in request.app.state.config.people],
    }


@router.get("/api/team")
async def team_info(request: Request) -> dict[str, Any]:
    team = _team(request)
    if not team.enabled:
        return {"enabled": False, "people": [], "you": None}
    people = [
        {"name": name, "avatar": f"/api/team/avatars/{i}" if avatar_file(name) else None}
        for i, name in enumerate(team.people)
    ]
    return {"enabled": True, "people": people, "you": member_from_cookie(request.cookies.get(NAME_COOKIE), team)}


@router.post("/api/team/name")
async def pick_name(body: NameBody, request: Request) -> JSONResponse:
    team = _team(request)
    if not team.enabled:
        return error_response(409, "team_disabled", "team mode is off")
    name = body.name.strip()
    if name not in team.people:
        return error_response(422, "validation_error", "not a team member", {"name": name})
    logger.info("👤 %s picked the name %s", _client(request), name)
    response = JSONResponse({"ok": True, "you": name})
    _set_cookie(response, request, NAME_COOKIE, encode_name(name))
    return response


@router.get("/api/team/avatars/{index}")
async def team_avatar(index: int, request: Request) -> FileResponse:
    team = _team(request)
    # Addressed by position, never by a client-supplied file name: the path is
    # built from the configured name alone.
    if not team.enabled or not 0 <= index < len(team.people):
        raise HTTPException(status_code=404, detail="no such team member")
    path = avatar_file(team.people[index])
    if path is None:
        raise HTTPException(status_code=404, detail="no avatar")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


REMOTE_UNKNOWN = "unknown"
RESTART_HINT = "A password is set: restart the app to open it from your phone."


def remote_status(config: AppConfig) -> dict[str, Any]:
    """The bind this process runs on, for Settings: ``state`` (``src/remote_bind.py``'s, or
    ``unknown`` when no launcher reported one), its one-line ``hint`` and whether a restart is
    what is missing (a password was set after the app started on loopback for want of one;
    ``None`` when the state is unknown, which is not a no)."""
    state = running_bind_state()
    if state is None:
        return {"state": REMOTE_UNKNOWN, "hint": "", "restart_needed": None}
    restart_needed = state == remote_bind.STATE_NO_PASSWORD and password_set(config)
    hint = RESTART_HINT if restart_needed else remote_bind.hint(state)
    return {"state": state, "hint": hint, "restart_needed": restart_needed}


def access_status(request: Request) -> dict[str, Any]:
    """The transport + access facts for ``GET /api/status``."""
    auth = _auth(request)
    return {
        "https": request.url.scheme == "https",
        "remote": remote_status(request.app.state.config),
        "auth": {
            "enabled": auth.enabled,
            "password": bool(auth.owner_password_hash),
            "client": getattr(request.state, "auth", "unknown"),
        },
    }
