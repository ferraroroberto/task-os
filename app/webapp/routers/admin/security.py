"""Settings → Security → Password: the vendored ``src/security_routes.py``, bound
to this app.

    GET  /api/security/password → {configured}
    POST /api/security/password {password} → stores the owner's hash
                                  (``src/password.py``, the file
                                  ``python -m src.password set`` writes)

Both are the install owner's alone (``require_owner_password``). A save with no
``auth.token`` yet makes one, into the config file the app loaded, and the
running app takes it at once. Sign-ins read the hash on every attempt, so a
restart is needed only for an app that started on loopback for want of a
password (``src/remote_bind.py``): the save then answers ``restart_needed``.
"""

from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter, FastAPI

from app.webapp.routers._helpers import require_owner_password
from app.webapp.routers.admin.auth import remote_status
from src.security_routes import security_router
from src.settings.config import CONFIG_SAMPLE_PATH, load_config, save_auth


def password_router(app: FastAPI) -> APIRouter:
    """The password routes over ``app.state.config``, read per request."""

    def adopt(token: str) -> None:
        config = app.state.config
        app.state.config = replace(config, auth=replace(config.auth, token=token))

    def read_access_token() -> str:
        config = app.state.config
        if config.auth.token or config.source_path is None:
            return config.auth.token
        # A token written since startup (gen_token.py, no restart yet) is taken
        # as it is: saving a password never replaces one.
        stored = load_config(config.source_path).auth.token
        if stored:
            adopt(stored)
        return stored

    def store_access_token(token: str) -> None:
        source = app.state.config.source_path
        # The sample is never written: an install running on it gets its own
        # config file, as scripts/gen_token.py creates it.
        save_auth(token=token, path=None if source == CONFIG_SAMPLE_PATH else source)
        adopt(token)

    return security_router(
        guard=require_owner_password,
        # A password set after the app started on loopback for want of one needs a restart to open it to the phone.
        restart_needed=lambda: remote_status(app.state.config)["restart_needed"],
        # The owner's older hash in the config file still signs in until a new one is stored.
        legacy=lambda: app.state.config.auth.password_hash,
        read_access_token=read_access_token,
        store_access_token=store_access_token,
    )
