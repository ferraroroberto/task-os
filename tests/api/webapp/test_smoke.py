"""Hermetic unit smoke: config, db lifecycle, the FastAPI app via TestClient.

Every test points ``TASKOS_DB_PATH`` at a temp file (autouse fixture) so no
run ever touches ``data/tasks.db``; the app module is imported after that
override so its ``get_db`` resolves the temp path per request.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.settings.config import DEFAULT_FOLDER_EXPLORER_URL, AppConfig, load_config

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def _temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "tasks.db"
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(path))
    return path


@pytest.fixture
def client() -> TestClient:
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        yield c


# ------------------------------------------------------------------ config

def test_sample_config_parses_to_defaults_shape() -> None:
    cfg = load_config(REPO_ROOT / "config" / "config.sample.json")
    assert isinstance(cfg, AppConfig)
    assert cfg.port == 8448
    assert cfg.site == "home"
    assert cfg.issues.provider == "github"
    assert "onedrive" in cfg.placeholders
    assert cfg.team.enabled is False


def test_missing_config_falls_back_to_defaults(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "nope.json")
    assert cfg.port == 8448
    assert cfg.site == "home"


def test_bad_port_falls_back(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"port": "not-a-number"}), encoding="utf-8")
    assert load_config(p).port == 8448


def test_bad_sync_minutes_falls_back_instead_of_crashing_startup(tmp_path: Path) -> None:
    """#263 — ``issues.sync_minutes`` used to be parsed with a bare ``int()``,
    so a hand-edited non-numeric value raised ``ValueError`` out of
    ``load_config`` and took down webapp startup and every CLI command. It
    must fall back like every other numeric key instead."""
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"issues": {"sync_minutes": "10m"}}), encoding="utf-8")
    assert load_config(p).issues.sync_minutes == 10


def _search_url(tmp_path: Path, search: dict | None) -> str:
    p = tmp_path / "c.json"
    p.write_text(json.dumps({} if search is None else {"search": search}), encoding="utf-8")
    return load_config(p).search.folder_explorer_url


def test_folder_explorer_address_defaults_to_this_pc_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No hand edit: an absent key (no search block, or a block without it) is the local https address."""
    # A primary checkout (no ``.git`` file), wherever this run is: a linked worktree reads its own sample as off.
    monkeypatch.setattr("src.settings.config.PROJECT_ROOT", tmp_path)
    assert DEFAULT_FOLDER_EXPLORER_URL == "https://127.0.0.1:8453"
    assert _search_url(tmp_path, None) == DEFAULT_FOLDER_EXPLORER_URL
    assert _search_url(tmp_path, {"email_deep_url": ""}) == DEFAULT_FOLDER_EXPLORER_URL
    assert load_config(REPO_ROOT / "config" / "config.sample.json").search.folder_explorer_url == DEFAULT_FOLDER_EXPLORER_URL
    assert load_config(tmp_path / "nope.json").search.folder_explorer_url == DEFAULT_FOLDER_EXPLORER_URL


def test_folder_explorer_address_set_wins_and_blank_turns_it_off(tmp_path: Path) -> None:
    assert _search_url(tmp_path, {"folder_explorer_url": " http://127.0.0.1:9999/ "}) == "http://127.0.0.1:9999/"
    assert _search_url(tmp_path, {"folder_explorer_url": ""}) == ""


# ---------------------------------------------------------------------- db

def test_init_db_creates_settings_and_stamps_version(_temp_db: Path) -> None:
    assert dbmod.init_db() == dbmod.SCHEMA_VERSION
    conn = dbmod.connect()
    try:
        assert dbmod.schema_version(conn) == dbmod.SCHEMA_VERSION
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()
    # idempotent
    assert dbmod.init_db() == dbmod.SCHEMA_VERSION


def test_schema_version_is_none_without_table(_temp_db: Path) -> None:
    conn = sqlite3.connect(_temp_db)
    conn.row_factory = sqlite3.Row
    try:
        assert dbmod.schema_version(conn) is None
    finally:
        conn.close()


def test_get_db_yields_and_closes(_temp_db: Path) -> None:
    dbmod.init_db()
    gen = dbmod.get_db()
    conn = next(gen)
    assert conn.execute("SELECT 1").fetchone()[0] == 1
    with pytest.raises(StopIteration):
        next(gen)
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


# --------------------------------------------------------------------- app

def test_healthz(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "service": "task-os"}


def test_version_shape(client: TestClient) -> None:
    body = client.get("/api/version").json()
    assert set(body) >= {"git_sha", "built_at", "asset_hash", "schema_version"}
    assert body["git_sha"]
    assert body["schema_version"] == dbmod.SCHEMA_VERSION


def test_every_api_response_says_where_its_time_went(client: TestClient) -> None:
    """The request-timing middleware: an /api/ answer carries queue, worker and app time,
    a static asset (outside the timed prefix) does not."""
    timing = client.get("/api/version").headers.get("server-timing", "")
    assert [part.split(";")[0].strip() for part in timing.split(",")] == ["queue", "worker", "app"]
    assert "server-timing" not in client.get("/healthz").headers


def test_the_build_sha_can_be_pinned_for_the_gallery(monkeypatch: pytest.MonkeyPatch) -> None:
    """#225 — the ``Build:`` footer is on every story screenshot, so an honest
    ``git rev-parse`` rewrote 19 of them on every commit and the gallery could
    never be compared against a regeneration. ``TASKOS_BUILD_SHA`` is the
    ``TASKOS_CLOCK`` of build identity: the e2e instances set it, nothing in
    production does, and without it the real SHA is still what is reported."""
    from src.web.static_versioning import BUILD_SHA_ENV, _git_short_sha

    monkeypatch.setenv(BUILD_SHA_ENV, "e2e0000")
    assert _git_short_sha(REPO_ROOT) == "e2e0000"
    monkeypatch.delenv(BUILD_SHA_ENV)
    real = _git_short_sha(REPO_ROOT)
    assert real and real != "e2e0000"


def test_index_is_stamped_and_no_cache(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "no-cache" in r.headers["cache-control"]
    html = r.text
    assert "Add your first task" not in html  # rendered by JS, not baked in
    assert 'href="/static/bundle.css?v=' in html  # the sheets, concatenated (test_sheet_bundle)
    assert 'src="/static/app.js?v=' in html


def test_every_stylesheet_is_linked_in_order_and_under_the_cap() -> None:
    """The sheet set is the cascade: a file in ``static/styles/`` that a page
    forgets to link silently drops its rules, so both pages must link every one,
    in one order, and no sheet may grow past the structure ratchet's file cap."""
    static = REPO_ROOT / "app" / "webapp" / "static"
    sheets = sorted(p.name for p in (static / "styles").glob("*.css"))
    assert sheets
    orders = []
    for page in ("index.html", "login.html"):
        html = (static / page).read_text(encoding="utf-8")
        orders.append(re.findall(r'href="/static/styles/([\w-]+\.css)"', html))
    assert orders[0] == orders[1]
    assert sorted(orders[0]) == sheets
    assert orders[0][0] == "base.css"
    for name in sheets:
        n = len((static / "styles" / name).read_text(encoding="utf-8").splitlines())
        assert n <= 1000, f"{name} is {n} lines"


def test_static_js_is_import_stamped_and_immutable(client: TestClient) -> None:
    r = client.get("/static/app.js")
    assert r.status_code == 200
    assert "immutable" in r.headers["cache-control"]
    assert "./_vendored/shell/nav/nav-tabs.js?v=" in r.text


def test_static_icons_are_present_and_day_cached(client: TestClient) -> None:
    for name in ("favicon.ico", "icon-180.png", "icon-192.png", "icon-512.png", "icon-512-maskable.png"):
        r = client.get(f"/static/icons/{name}")
        assert r.status_code == 200, name
        assert "max-age=86400" in r.headers["cache-control"], name
    m = client.get("/static/manifest.webmanifest")
    assert m.status_code == 200
    assert "/static/icons/icon-512-maskable.png" in m.text
