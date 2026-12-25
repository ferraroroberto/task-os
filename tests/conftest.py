"""Suite-wide isolation: every test process reads a **temp** config.

The committed sample config points ``mirror.dir`` / ``mirror.backup_dir`` at
``{onedrive}/task-os/…`` — a real folder on the developer's machine. A test
that boots the app (``TestClient(create_app())``) would otherwise start the
mirror watcher against it. This autouse session fixture writes a copy of the
sample with both folders blanked (→ the services report "not configured")
and points ``TASKOS_CONFIG_PATH`` at it, unless the caller already set one.
No test result may depend on whether a model hub or a whisper server happens
to be running here (#92/#144). A blank hub address asks the resolver, so the
test config saves :data:`NO_ENDPOINT` (voice and enrichment read plainly off),
and the variable the resolver reads first is pinned to a value that resolves to
*unknown* for every config that leaves an address blank.
Tests that need a live mirror build their own config on top (see
``tests/test_mirror.py`` / the e2e conftest). It also forces the issue
provider off (``TASKOS_ISSUE_PROVIDER=none``) so no test spawns ``gh``;
``tests/issues/test_issues.py`` and the story 08 e2e fixture opt into the fake.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import sqlite3
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.core import db as dbmod
from src.logfiles.log_isolation import pytest_configure  # noqa: F401 -- log files leave the checkout for the run
from tests.host._synthetic_host import synthetic_host  # noqa: F401 -- registers the fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CONFIG = REPO_ROOT / "config" / "config.sample.json"

# The login password hash (src/password.py) is read on every login, so a run
# must never see the live config/app_password.json: point it at a file that
# does not exist. Assigned, not defaulted, so no outer value reaches the live
# file; servers the suite spawns inherit it.
_PASSWORD_DIR = Path(tempfile.mkdtemp(prefix="task-os-password-"))
os.environ["APP_PASSWORD_FILE"] = str(_PASSWORD_DIR / "app_password.json")


def _remove_password_dir() -> None:
    """Delete this process's password dir; a read-only file in it must not leave the dir behind on Windows."""

    def _writable_retry(func, path, _exc) -> None:  # noqa: ANN001 -- shutil's onexc callback
        os.chmod(path, stat.S_IWRITE)
        func(path)

    shutil.rmtree(_PASSWORD_DIR, onexc=_writable_retry)


# atexit, not a fixture: the directory exists from import, before any session starts, and
# every pytest process (the controller and each xdist worker) imports this module once.
atexit.register(_remove_password_dir)

# A blank hub setting asks src/hub_endpoint.py, which would answer with this
# machine's hub. Not a URL, so it answers *unknown*. Assigned, not defaulted, so
# no outer value reaches a live hub; servers the suite spawns inherit it.
os.environ["FLEET_LOCAL_LLM_HUB_URL"] = "no-hub-in-tests"

#: What every hub client says in a test process when no address is saved.
UNKNOWN_HUB_REASON = "hub address unknown: FLEET_LOCAL_LLM_HUB_URL is not an http(s) URL: 'no-hub-in-tests'"

#: A saved address that is no URL: the client reads off, and nothing is probed.
NO_ENDPOINT = "none"

#: The address a test client presents as the install owner (the auth gate treats loopback as the owner).
LOOPBACK = ("127.0.0.1", 50000)


def write_test_config(
    target: Path,
    *,
    dir: str = "",
    backup_dir: str = "",
    folder_explorer_url: str = "",
    placeholders: dict[str, str] | None = None,
    web_roots: dict[str, str] | None = None,
    transcribe_url: str = NO_ENDPOINT,
    fallback_url: str = "",
    partial_interval_seconds: float | None = None,
    enrich_url: str = NO_ENDPOINT,
    ai_enabled: bool = False,
    ai_base_url: str = NO_ENDPOINT,
    ai_model: str | None = None,
    archive: dict | None = None,
    calendar: dict | None = None,
) -> Path:
    """The sample config with the machine-bound bits replaced: ``mirror.dir`` /
    ``backup_dir`` (blank = disabled), ``search.folder_explorer_url`` (blank =
    the Folders and Emails groups report not configured — the sample names the
    real folder-explorer; tests that search pass a fake's loopback address),
    ``voice.transcribe_url`` / ``voice.fallback_url``
    (:data:`NO_ENDPOINT` and blank = voice off; #92/#144's tests pass fake
    endpoints, and ``transcribe_url=""`` is the unknown hub),
    ``voice.partial_interval_seconds`` (``None`` leaves the sample's cadence;
    #146's tests pin it), ``enrich.url`` and ``ai.base_url`` (off the same way;
    #147's tests pass a fake chat endpoint), ``archive`` (the whole block; ``None`` forces ``enabled: false``
    — the sample names a real folder-explorer checkout, and a test that spawned
    it would drive this machine's Outlook, so #157's tests pass a block pointing
    at ``tests/fixtures/archiver_fake``), ``calendar`` (merged over a blank
    ``ics_url`` — no test ever fetches a real calendar; #96's tests pass
    ``tests/fixtures/calendar_fake``'s loopback address)
    and, optionally, the ``placeholders`` / ``web_roots`` maps (Step 9 / #28
    tests point ``{onedrive}`` at a temp tree / a fake cloud root)."""
    raw = json.loads(SAMPLE_CONFIG.read_text(encoding="utf-8"))
    raw["mirror"] = {"dir": dir, "backup_dir": backup_dir}
    raw.setdefault("search", {})["folder_explorer_url"] = folder_explorer_url
    raw["voice"] = {"transcribe_url": transcribe_url, "fallback_url": fallback_url}
    if partial_interval_seconds is not None:
        raw["voice"]["partial_interval_seconds"] = partial_interval_seconds
    raw["enrich"] = {**raw.get("enrich", {}), "url": enrich_url}
    raw["ai"] = {**raw.get("ai", {}), "enabled": ai_enabled}
    raw["ai"]["base_url"] = ai_base_url
    if ai_model is not None:
        raw["ai"]["model"] = ai_model
    # ``archive.enabled`` is false in the sample and stays false unless a test
    # passes its own block pointing at the **fake** archiver
    # (``tests/fixtures/archiver_fake``): no test process may ever spawn the real
    # folder-explorer archive verbs, which would drive this machine's Outlook (#157).
    raw["archive"] = {**raw.get("archive", {}), **(archive or {})}
    if archive is None:
        raw["archive"]["enabled"] = False
    raw["calendar"] = {**raw.get("calendar", {}), "ics_url": "", **(calendar or {})}
    if placeholders is not None:
        raw["placeholders"] = dict(placeholders)
    if web_roots is not None:
        raw["web_roots"] = dict(web_roots)
    target.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return target


@pytest.fixture(scope="session", autouse=True)
def _isolated_config(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    # No test process ever spawns ``gh``: the issue provider is forced off
    # unless the caller picked one (the e2e story 08 fixture sets ``fake``).
    os.environ.setdefault("TASKOS_ISSUE_PROVIDER", "none")
    # No test process builds the ES-module bundle (a Node build per app boot): the
    # page serves the separate modules unless a test asks for the bundle itself.
    os.environ.setdefault("TASKOS_JS_BUNDLE", "off")
    # No test process fetches the remote for the startup update check.
    os.environ.setdefault("TASKOS_STARTUP_UPDATE_CHECK", "off")
    if os.environ.get("TASKOS_CONFIG_PATH"):
        yield
        return
    path = write_test_config(tmp_path_factory.mktemp("taskos-config") / "config.json")
    os.environ["TASKOS_CONFIG_PATH"] = str(path)
    try:
        yield
    finally:
        os.environ.pop("TASKOS_CONFIG_PATH", None)


@pytest.fixture
def conn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    """A fresh, migrated ``tasks.db`` under ``tmp_path``, with ``TASKOS_DB_PATH`` pointing at it.

    A module that needs a pinned clock, a member list or a fake provider around
    its connection defines its own ``conn`` on top of this.
    """
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    dbmod.init_db()
    c = dbmod.connect()
    try:
        yield c
    finally:
        c.close()
