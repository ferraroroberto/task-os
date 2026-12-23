"""The build readout's restart route is mounted behind the sign-in gate.

``src/self_restart.py`` is vendored verbatim and tested in project-scaffolding; this covers the
app-side wiring. No test posts a same-origin restart through the real app, because that would run
the real ``tray.bat --restart``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.webapp.routers._helpers import require_signed_in
from src.core import db as dbmod
from src.self_restart import TRAY_RESTART, RestartTarget, restart_router
from src.settings import config as cfgmod
from tests.conftest import LOOPBACK, write_test_config

PHONE = ("100.101.102.103", 50000)  # a tailnet client
TOKEN = "t0ken-for-tests-only"
ORIGIN = {"Origin": "http://testserver"}
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    path = write_test_config(tmp_path / "config.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["auth"] = {"token": TOKEN, "password_hash": ""}
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    from app.webapp.server import create_app

    return create_app()


def test_the_app_declares_the_tray_recipe_as_its_only_target(app) -> None:
    with TestClient(app, client=LOOPBACK) as c:
        res = c.get("/api/restart")
    assert res.status_code == 200
    assert [t["id"] for t in res.json()["targets"]] == ["app"]


def test_another_device_needs_its_token_to_read_or_start_a_restart(app) -> None:
    with TestClient(app, client=PHONE) as c:
        assert c.get("/api/restart").status_code == 401
        assert c.post("/api/restart", json={"target": "app"}, headers=ORIGIN).status_code == 401
        signed_in = c.get("/api/restart", headers={"Authorization": f"Bearer {TOKEN}"})
    assert signed_in.status_code == 200


def test_a_cross_origin_post_is_refused_even_with_the_token(app) -> None:
    with TestClient(app, client=PHONE) as c:
        res = c.post(
            "/api/restart", json={"target": "app"},
            headers={"Authorization": f"Bearer {TOKEN}", "Origin": "https://elsewhere.example"},
        )
    assert res.status_code == 403


def test_the_route_refuses_when_the_middleware_is_missing(tmp_path: Path) -> None:
    bare = FastAPI()
    bare.include_router(restart_router(
        targets=[RestartTarget("app", "Restart app", TRAY_RESTART)],
        status_dir=tmp_path / "restart", guard=require_signed_in, root=tmp_path,
        spawn=lambda spec, root: pytest.fail("a restart started without auth"),
    ))
    res = TestClient(bare).post("/api/restart", json={"target": "app"}, headers=ORIGIN)
    assert res.status_code == 401


def test_the_recipe_runs_the_repos_own_tray_bat() -> None:
    assert TRAY_RESTART[-2:] == (".\\tray.bat", "--restart")
    assert (ROOT / "tray.bat").is_file()


def _wait_for_startup_answer(client: TestClient) -> dict:
    """Poll the startup check until it is past ``not-started`` / ``checking`` (bounded)."""
    deadline = time.monotonic() + 10
    answer: dict = {}
    while time.monotonic() < deadline:
        answer = client.get("/api/restart/startup-check").json()
        if answer["state"] not in ("not-started", "checking"):
            return answer
        time.sleep(0.05)
    return answer


def _app_with_check(monkeypatch: pytest.MonkeyPatch, knob: str) -> FastAPI:
    """A fresh app built after the knob is set (the fixture's own app is built with it off)."""
    from app.webapp.server import create_app

    monkeypatch.setenv("TASKOS_STARTUP_UPDATE_CHECK", knob)
    return create_app()


def test_the_app_boot_runs_the_startup_update_check(app, monkeypatch: pytest.MonkeyPatch) -> None:
    # The app has its own lifespan; the check answers something other than
    # `not-started` only when the router's startup handler really runs at boot.
    monkeypatch.setattr(
        "src.self_restart.inspect_update",
        lambda root, *, fetch: {"state": "behind", "behind": 2, "ahead": 0, "branch": "main", "subjects": ["a", "b"]},
    )
    with TestClient(_app_with_check(monkeypatch, "on"), client=LOOPBACK) as c:
        answer = _wait_for_startup_answer(c)
    assert answer["state"] == "behind"
    assert answer["behind"] == 2
    assert answer["auto_update"] is False
    assert answer["target"] == "app"


def test_the_startup_check_is_off_when_the_knob_says_so(app, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.self_restart.inspect_update",
        lambda root, *, fetch: pytest.fail("the startup check fetched with the knob off"),
    )
    with TestClient(_app_with_check(monkeypatch, "off"), client=LOOPBACK) as c:
        answer = c.get("/api/restart/startup-check").json()
    assert answer["state"] == "not-started"


def test_update_automatically_is_off_until_the_owner_turns_it_on(app) -> None:
    with TestClient(app, client=LOOPBACK) as c:
        assert c.get("/api/restart/auto-update").json() == {"enabled": False}
        res = c.post("/api/restart/auto-update", json={"enabled": True}, headers=ORIGIN)
        assert res.status_code == 200
        assert c.get("/api/restart/auto-update").json() == {"enabled": True}
        # Another device without its token never reaches the setting.
    with TestClient(app, client=PHONE) as c:
        assert c.get("/api/restart/auto-update").status_code == 401
        assert c.post("/api/restart/auto-update", json={"enabled": False}, headers=ORIGIN).status_code == 401
