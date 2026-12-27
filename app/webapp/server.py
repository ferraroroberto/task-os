"""FastAPI webapp — the task-os PWA server.

Route families (each in ``app/webapp/routers/``):

    misc    GET /                → PWA shell (hash-stamped, no-cache)
            GET /static/{path}   → CSS / JS / icons (CachingStaticFiles mount)
            GET /healthz         → liveness
            GET /api/version     → build identity (git_sha, asset_hash, schema_version)
    tasks   /api/tasks…          → CRUD, tree, move, done, comments, links, issue; /api/activity
    people  /api/people…         → contacts / assignees CRUD
    search  /api/search?q=&kinds=&limit= → federated: tasks · folders · emails · issues,
                                   grouped, unconfigured = visible; /api/search/status
    views   /api/board · /api/today → the Board's four buckets · Today grouped by project,
                                   with the read-only calendar lane's group;
                                   POST /api/calendar/refresh fetches the calendar now
    mirror  /api/status          → install status: https + auth (Step 7), markdown mirror +
                                   backup, folder index + opener (Step 9), capture,
                                   local AI, calendar lane; POST
                                   /api/mirror/export, /api/mirror/import, /api/backup
                                   run them on demand
    folders POST /api/resolve    → folder ref ↔ absolute path (placeholders, Step 9)
            /api/folders/search  → folder-explorer's folder search, as the picker reads it
            /opener/opener.cmd   → the per-PC handler a second PC downloads (public)
    issues  /api/issues/status · POST /api/issues/sync · GET/POST /api/tasks/{id}/issue
                                 → the issue provider (GitHub via gh): status, sync now,
                                   the drawer's issue panel, create an issue from a task
    capture POST /api/capture/email/run → one flagged-email pass now; the
                                   poller's own state rides /api/status's `capture`
    voice   POST /api/transcribe  → the recorded clip forwarded to the fleet's
                                   whisper server, back as {text, parse}; the
                                   endpoint's own state rides /api/status's `voice`
    ai      GET /api/ai/suggestions · POST /api/ai/triage and individual
                                   accept/reject → staged Inbox proposals
    archive POST /api/archive/run · GET /api/archive/runs[/{id}] · per-item
                                   revert / move / accept → the Outlook Inbox
                                   filed through email-archiver's batch CLI as a
                                   subprocess; the service's own state
                                   rides /api/status's `archive`
    time_tracker /api/time/…     → the Time tab: timers (start / switch / stop /
                                   discard), entries, summary, CSV, guesses, area +
                                   category admin; every rule in src/tasks/time_repo.py
    team_sync /api/team-sync…    → Settings → Shared folder: status, settings, sync now,
                                   the Conflicts list. Mounted, and imported, only while
                                   the opt-in block is on (app/webapp/team_sync.py)
    data_structure GET /api/schema → the structure of tasks.db and usage.sqlite3
                                   for Settings → Data structure (read by the
                                   vendored src/schema_routes.py): never a row
    auth    GET /login · POST /api/login|logout — the token / password →
            cookie swap (Step 7); GET /api/team · POST /api/team/name ·
            GET /api/team/avatars/{i} — team mode's pick-your-name (Step 12)
    security /api/security/password → Settings → Security → Password: the
            owner's alone (vendored src/security_routes.py)

Access (``src.web.auth.AuthMiddleware``): loopback is the owner; any other client
needs the bearer token (header or the ``taskos_token`` cookie ``/login``
sets) or, in team mode, the ``taskos_team`` cookie the team password buys.
Static assets, ``/healthz``, ``/api/version`` and ``/login`` stay
public. HTTPS is uvicorn's job (``--ssl-*`` from ``app.webapp.manager`` /
``scripts/webapp.bat`` when ``webapp/certificates/{cert,key}.pem`` exist).

Background services (started in the lifespan, stopped on shutdown, exposed
on ``app.state``): ``src.markdown_mirror.mirror.Mirror`` (debounced export on every write via
the repo's write listener + the 2 s import watcher),
``src.markdown_mirror.backup.BackupScheduler`` (daily 03:00 copy + a startup copy when
today's is missing), ``src.issues.issue_sync.IssueSyncService`` (the forge's
open issues → coding tasks, first pass 10 s after startup then every
``issues.sync_minutes``), ``src.search.folder_explorer.FolderExplorerClient``
(``app.state.folder_explorer``: no thread, one GET per search) and
``src.capture.email_capture.EmailCaptureService`` (flagged emails in the archiver's
read-only index → Inbox tasks, every ``capture.email_poll_minutes``).
``src.capture.voice.VoiceClient`` (``app.state.voice``), ``src.capture.enrich.EnrichClient``
(``app.state.enrich``) and ``src.ai.AIClient`` (``app.state.ai``,
``app.state.digest_ai``)
are the exceptions with no
thread to start: voice quick-add is a cached reachability probe of the
transcription endpoint plus one forwarding POST per recording, and enrichment
is the same shape against the hub's chat endpoint. AI triage makes one bounded
Anthropic-shape request and stages its validated answer for explicit review.
All stay disabled — with a logged, status-visible reason — when not
configured. ``src.search.FederatedSearch`` (``app.state.search``) is built
over the folder-index and issue-sync services so the search box reads the same
folder index and issue cache they keep warm. The lifespan also installs the repo's folder
resolvers (``src.folders.placeholders``: path + ``config.web_roots`` cloud twin)
so every task payload carries ``folder_resolved`` / ``folder_url``.

Errors are one JSON envelope everywhere — ``{"error": {"code", "message",
"detail"?}}`` — for domain errors (``src.tasks_repo.RepoError`` → its
``http_status``), request-validation failures (422) and plain HTTP errors.

Run under uvicorn with the pinned selector loop (Windows proactor wedges on an
aborted client):

    python -m uvicorn app.webapp.server:app --host 0.0.0.0 --port 8448 \
        --loop app.webapp.serve:selector_loop_factory
"""

from __future__ import annotations

import logging
import mimetypes
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

from app.webapp.features import apply_features
from app.webapp.routers import misc
from app.webapp.routers._helpers import BUILD_INFO, STATIC_DIR, error_response, require_signed_in
from app.webapp.routers.admin import (
    auth,
    conversations,
    data_structure,
    features,
    issues,
    members,
    mirror,
    people,
    security,
)
from app.webapp.routers.inbound import ai, archive, capabilities, capture, voice
from app.webapp.routers.work import (
    digest_sections,
    folders,
    labels,
    prep,
    search,
    tasks,
    time_tracker,
    views,
)
from app.webapp.team_sync import stop_team_sync
from src import tasks_repo as repo
from src.ai import AIClient, AIError
from src.ai.digest_summary import summary_client
from src.archive.archive_batch import ArchiveBatchService, ArchiveError
from src.capture.calendar_lane import CalendarService
from src.capture.email_capture import EmailCaptureService
from src.capture.enrich import EnrichClient
from src.capture.voice import VoiceClient, VoiceError
from src.compression import StreamSafeGZipMiddleware
from src.core.db import db_path, init_db, usage_db_path
from src.folders import placeholders
from src.folders.explorer_window import ExplorerWindowError
from src.issues.issue_sync import IssueSyncService
from src.markdown_mirror.backup import BackupScheduler
from src.markdown_mirror.mirror import Mirror
from src.request_timing import RequestTimingMiddleware
from src.runtime.logger import configure_logging
from src.search import build_federated
from src.search.folder_explorer import FolderExplorerClient
from src.self_restart import TRAY_RESTART, RestartTarget, restart_router
from src.settings.config import AppConfig, load_config
from src.settings.features import FeatureOff, search_kind_off_reason
from src.sharing.publisher import AddressPublisher
from src.tasks_repo import RepoError
from src.usage_log import usage_router
from src.web.auth import AuthMiddleware
from src.web.certs import running_bind_state
from src.web.login_guard import build_lockout, notifier_for
from src.web.security_headers import SecurityHeadersMiddleware
from src.web.static_versioning import IMMUTABLE_CACHE_CONTROL, SHEET_BUNDLE_NAME

logger = logging.getLogger(__name__)

#: ``off`` skips the startup update check (its fetch of the remote).
UPDATE_CHECK_ENV = "TASKOS_STARTUP_UPDATE_CHECK"

# Hash-stamped assets cache for a year (the fleet hash in the URL is the cache
# key, so a stale copy can never be served); icons + manifest revalidate
# daily; the shell itself is served no-cache by the index route.
_LONG_CACHE = IMMUTABLE_CACHE_CONTROL
_DAY_CACHE = "public, max-age=86400"
_IMMUTABLE_SUFFIXES = frozenset({".js", ".css"})
_DAILY_SUFFIXES = frozenset({".webmanifest", ".png", ".ico", ".svg"})


# static-mount-exempt: this repo's own static mount; moving it to static_mount.py is its own change
class CachingStaticFiles(StaticFiles):
    """``StaticFiles`` with per-suffix ``Cache-Control`` + JS-import stamping.

    Starlette's mount sends only ``ETag`` / ``Last-Modified``, which lets an
    installed iOS PWA heuristic-cache the module graph across deploys. This
    subclass stamps an explicit policy per suffix and rewrites each served
    ``.js`` module's relative ``import`` URLs with the build's fleet hash so an
    edit to any module busts the whole graph.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Serve the virtual index-stylesheet bundle; everything else is on disk."""
        if path == SHEET_BUNDLE_NAME and BUILD_INFO.sheet_bundle:
            return Response(
                content=BUILD_INFO.sheet_bundle,
                media_type="text/css",
                headers={"Cache-Control": _LONG_CACHE},
            )
        return await super().get_response(path, scope)

    def file_response(
        self,
        full_path: os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        path = Path(full_path)
        suffix = path.suffix.lower()

        if suffix == ".js":
            try:
                body = path.read_text(encoding="utf-8")
            except OSError:
                return super().file_response(full_path, stat_result, scope, status_code)
            media_type, _ = mimetypes.guess_type(str(path))
            return Response(
                content=BUILD_INFO.stamp_js(body, path),
                status_code=status_code,
                media_type=media_type or "text/javascript",
                headers={"Cache-Control": _LONG_CACHE},
            )

        response = super().file_response(full_path, stat_result, scope, status_code)
        if suffix in _IMMUTABLE_SUFFIXES:
            response.headers["Cache-Control"] = _LONG_CACHE
        elif suffix in _DAILY_SUFFIXES:
            response.headers["Cache-Control"] = _DAY_CACHE
        return response


def _folder_resolver_for(ph: dict[str, str]):
    """``ref → absolute path`` for the repo's summaries; ``None`` (unknown) when
    a placeholder is missing from this install's config — never a half path."""
    def _resolve(ref: str) -> str | None:
        r = placeholders.resolve(ref, ph)
        return r.path if r.resolved else None
    return _resolve


def _set_folder_hooks(config: AppConfig | None) -> None:
    """Install the repo's folder hooks from ``config`` (resolve, web twin,
    path fold), or clear all three with ``None``."""
    if config is None:
        repo.set_folder_resolver(None)
        repo.set_folder_web_resolver(None)
        repo.set_path_fold(None)
        return
    repo.set_folder_resolver(_folder_resolver_for(config.placeholders))
    repo.set_folder_web_resolver(lambda ref: placeholders.web_url(ref, config.web_roots))
    repo.set_path_fold(lambda path: placeholders.to_ref(path, config.placeholders))


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    version = init_db()
    logger.info(
        "✅ task-os webapp up — build %s · assets %s · db %s (schema v%d)",
        BUILD_INFO.git_sha,
        BUILD_INFO.fleet_hash or "missing",
        db_path(),
        version,
    )
    # Access + transport, said once and loudly: an unestablished fact is its
    # own visible state, never folded into "fine".
    auth_cfg = app.state.config.auth
    if auth_cfg.enabled:
        logger.info(
            "🔐 auth: token configured — non-loopback clients sign in at /login (%d token(s) · %d member(s))",
            len(auth_cfg.tokens()), len(app.state.config.people),
        )
    else:
        logger.warning("⚠️ auth: no token in config — only this PC (loopback) can use the app; run scripts/gen_token.py")
    team = app.state.config.team
    if team.enabled:
        if not (team.password_hash and auth_cfg.token):
            logger.warning("⚠️ team mode: on, but teammates cannot sign in — it needs both a token and a team password (scripts/set_team_password.py)")
        else:
            logger.info("👥 team mode: on — %d people to pick from at /login", len(team.people))
    if running_bind_state() is None:
        logger.info("ℹ️ remote access: bind state not reported — this process was not started by the launcher")
    # Background thread: a cold build downloads esbuild, so start-up never waits on it.
    if app.state.js_bundle is not None:
        app.state.js_bundle.start()
    config = app.state.config
    app.state.mirror = Mirror(config)
    app.state.backup = BackupScheduler(config)
    app.state.issues = IssueSyncService(config)
    # No thread and no index of its own: folder and email search are GETs to
    # folder-explorer's v1 API, made when a query arrives.
    app.state.folder_explorer = FolderExplorerClient(config.search.folder_explorer_url)
    app.state.capture = EmailCaptureService(config)
    # No thread and nothing to start: the voice client is a cached reachability
    # probe plus one forwarding POST.
    app.state.voice = VoiceClient(config)
    # Same shape, same reason: a cached probe plus one POST per
    # spoken line. Enrichment is a tidy-up on an answer that already
    # exists, so it never has anything to keep running.
    app.state.enrich = EnrichClient(config)
    # One Anthropic-SDK client for staged triage now and generated notes later.
    # No worker of its own: a cached reachability probe plus explicit requests.
    app.state.ai = AIClient(config)
    # The period summary's own client: its own model (a local one by default).
    app.state.digest_ai = summary_client(config)
    # No thread of its own either: a run is started on demand and drives the
    # archiver's batch CLI in one worker thread for its lifetime.
    app.state.archive = ArchiveBatchService(config)
    # A run row a previous process left open will never be closed by anyone:
    # this process is the first that can say so.
    app.state.archive.close_interrupted_runs()
    # No thread of its own either: a fetch starts when a Today request
    # finds the copy expired, and runs in one short-lived worker bounded by
    # `calendar.timeout_seconds`.
    app.state.calendar = CalendarService(config)
    # A daemon thread per attempt, so a slow share never holds startup; off by default.
    app.state.publisher = AddressPublisher(lambda: app.state.config)
    app.state.search = build_federated(
        config, folder_explorer=app.state.folder_explorer, issues=app.state.issues,
        switched_off=lambda kind: search_kind_off_reason(app.state.config.features_off, kind),
    )
    if not app.state.folder_explorer.configured:
        logger.warning("⚠️ search: folders and emails off — search.folder_explorer_url not configured")
    _set_folder_hooks(config)
    repo.set_members([p.id for p in config.people], you=config.acting.id)
    # Starts the pollers of every block that is on; a switched-off block's stay down.
    apply_features(app)
    app.state.publisher.run()
    try:
        yield
    finally:
        app.state.mirror.stop()
        app.state.backup.stop()
        app.state.issues.stop()
        app.state.capture.stop()
        stop_team_sync(app)
        app.state.publisher.wait()
        # Not a poller to stop — this waits for an archiving run that is mid-
        # flight, so shutdown never lands between a mail's files and its move.
        app.state.archive.stop()
        _set_folder_hooks(None)
        repo.set_members(None)


def _install_error_handlers(app: FastAPI) -> None:
    async def _domain_error(request: Request, exc: Exception) -> Response:
        # Every domain error carries its own code and status; only some add a detail.
        return error_response(
            exc.http_status, exc.code, str(exc), getattr(exc, "detail", None)  # type: ignore[attr-defined]
        )

    for error_type in (RepoError, FeatureOff, ArchiveError, VoiceError, AIError, ExplorerWindowError):
        app.add_exception_handler(error_type, _domain_error)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> Response:
        return error_response(422, "validation_error", "invalid request", exc.errors())

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> Response:
        code = "not_found" if exc.status_code == 404 else "http_error"
        return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="task-os", version="0.2.0", lifespan=_lifespan)
    app.state.config = load_config()
    app.state.feature_read_failures = {}  # block key → the error already logged
    app.state.build_info = BUILD_INFO
    # In memory only: a restart forgets every streak. Built here, not in the
    # lifespan, so a client that is not run as a context manager still has one.
    app.state.login_lockout = build_lockout(notifier_for(app.state.config.alerts))
    _install_error_handlers(app)
    app.add_middleware(
        AuthMiddleware,
        get_auth=lambda: app.state.config.auth,
        get_team=lambda: app.state.config.team,
        get_people=lambda: app.state.config.people,
        get_you=lambda: app.state.config.you,
    )
    # Outside the gate, so a refusal from it carries the frame / sniffing / referrer headers too.
    app.add_middleware(SecurityHeadersMiddleware)
    # Outside the gate, so a request's Server-Timing and slow-request line include
    # the time the gate spent on it.
    app.add_middleware(RequestTimingMiddleware)
    # Added last, so it is the outermost layer: a 401 from the gate or a bodyless
    # 304 is under the minimum size and passes through unchanged.
    app.add_middleware(StreamSafeGZipMiddleware)
    app.state.js_bundle = misc.build_js_bundle_host()
    app.state.shell_cache = None
    app.include_router(misc.router)
    # After the shell router, so `/static/js-bundle/…` reaches its route and not the mount.
    if STATIC_DIR.exists():
        app.mount("/static", CachingStaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(auth.router)
    app.include_router(labels.router)
    app.include_router(prep.router)
    app.include_router(tasks.router)
    app.include_router(people.router)
    app.include_router(members.router)
    app.include_router(search.router)
    app.include_router(views.router)
    app.include_router(mirror.router)
    app.include_router(issues.router)
    app.include_router(folders.router)
    app.include_router(capture.router)
    app.include_router(capabilities.router)
    app.include_router(features.router)
    app.include_router(digest_sections.router)
    app.include_router(conversations.router)
    app.include_router(voice.router)
    app.include_router(ai.router)
    app.include_router(archive.router)
    app.include_router(time_tracker.router)
    app.include_router(data_structure.router)
    app.include_router(security.password_router(app))
    # The local usage log: /api/usage/*, so AuthMiddleware gates it like
    # every other /api/ route — no per-route dependency.
    app.include_router(usage_router(usage_db_path()))
    # The build readout's restart sheet runs this repo's own `tray.bat --restart`,
    # for any signed-in caller (the PC itself included).
    # The same router answers the once-per-start update check and the "Update
    # automatically" setting; its startup handler runs the check when the app boots.
    restart = restart_router(
        targets=[RestartTarget("app", "Restart app", TRAY_RESTART)],
        status_dir=usage_db_path().parent / "restart",
        guard=require_signed_in,
    )
    if os.environ.get(UPDATE_CHECK_ENV, "").strip().lower() == "off":
        # Test and disposable instances must neither fetch the remote nor paint a
        # toast over a screenshot; the check then reads `not-started`.
        restart.on_startup.clear()
    app.include_router(restart)
    return app


# Module-level app for ``uvicorn app.webapp.server:app``.
app = create_app()
