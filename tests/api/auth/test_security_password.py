"""Settings → Security → Password: who may set the owner's password, what a save
stores, and that every sign-in path accepts it. Temp config and temp password
file only."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import password as app_password
from src.core import db as dbmod
from src.members.team import NAME_COOKIE
from src.password import hash_password
from src.settings import config as cfgmod
from src.web.auth import TEAM_COOKIE, check_secret, team_session
from tests.conftest import LOOPBACK, write_test_config

PHONE = ("100.101.102.103", 50000)  # a tailnet client
TOKEN = "t0ken-for-tests-only"
ROUTE = "/api/security/password"
PEOPLE = [{"id": "p1", "name": "Alex Chen"}, {"id": "p2", "name": "Sam Rivera"}]
P2_TOKEN = "second-member-token"


@pytest.fixture
def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    monkeypatch.setenv(app_password.ENV_VAR, str(tmp_path / "app_password.json"))

    def _make(token: str = TOKEN, **blocks):
        cfg = write_test_config(tmp_path / "config.json")
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        raw["auth"] = {"token": token, "password_hash": "", **blocks.pop("auth", {})}
        raw.update(blocks)
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(cfg))
        from app.webapp.server import create_app

        return create_app()

    return _make


def _stored_token(tmp_path: Path) -> str:
    return json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))["auth"]["token"]


def test_a_saved_password_reads_set_and_signs_a_phone_in(make_app, tmp_path: Path) -> None:
    app = make_app()
    with TestClient(app, client=LOOPBACK) as pc, TestClient(app, client=PHONE) as phone:
        assert pc.get(ROUTE).json() == {"configured": False}
        assert phone.get(ROUTE).status_code == 401
        assert phone.post(ROUTE, json={"password": "4321-4321"}).status_code == 401
        saved = pc.post(ROUTE, json={"password": "4321-4321"})
        assert saved.json() == {"restart_needed": False, "access_token_created": False}
        assert pc.get(ROUTE).json() == {"configured": True}
        assert "4321-4321" not in (tmp_path / "app_password.json").read_text(encoding="utf-8")
        assert phone.post("/api/login", json={"secret": "4321-4321"}).json()["via"] == "password"
        assert phone.get("/api/tasks").status_code == 200
    assert _stored_token(tmp_path) == TOKEN                              # never replaced


def test_saving_with_no_token_makes_one_the_running_app_takes(make_app, tmp_path: Path) -> None:
    app = make_app(token="")
    with TestClient(app, client=LOOPBACK) as pc, TestClient(app, client=PHONE) as phone:
        assert pc.post(ROUTE, json={"password": "4321-4321"}).json()["access_token_created"] is True
        created = _stored_token(tmp_path)
        assert created and app.state.config.auth.token == created
        assert phone.post("/api/login", json={"secret": "4321-4321"}).status_code == 200
        assert phone.get("/api/tasks").status_code == 200
        assert pc.post(ROUTE, json={"password": "8765-8765"}).json()["access_token_created"] is False
    assert _stored_token(tmp_path) == created


def test_a_token_written_since_startup_is_kept(make_app, tmp_path: Path) -> None:
    app = make_app(token="")
    cfgmod.save_auth(token="written-by-gen-token", path=tmp_path / "config.json")
    with TestClient(app, client=LOOPBACK) as pc:
        assert pc.post(ROUTE, json={"password": "4321-4321"}).json()["access_token_created"] is False
    assert _stored_token(tmp_path) == "written-by-gen-token"
    assert app.state.config.auth.token == "written-by-gen-token"


def test_only_the_owner_sets_it(make_app) -> None:
    team = {"enabled": True, "people": ["Alex Chen", "Sam Rivera"], "password_hash": hash_password("team-pass-for-tests")}
    app = make_app(people=PEOPLE, you="p1", team=team, auth={"people": {"p2": {"token": P2_TOKEN, "password_hash": ""}}})
    with TestClient(app, client=PHONE) as c:
        member = {"Authorization": f"Bearer {P2_TOKEN}"}
        assert c.get("/api/me", headers=member).json()["sets_password"] is False
        assert c.get(ROUTE, headers=member).status_code == 403
        assert c.post(ROUTE, headers=member, json={"password": "4321-4321"}).status_code == 403
        owner = {"Authorization": f"Bearer {TOKEN}"}
        assert c.get("/api/me", headers=owner).json()["sets_password"] is True
        assert c.get(ROUTE, headers=owner).status_code == 200
        # A teammate who picks the owner's name is still not the owner.
        c.cookies.set(TEAM_COOKIE, team_session(app.state.config.auth, app.state.config.team))
        c.cookies.set(NAME_COOKIE, "Alex%20Chen")
        assert c.get("/api/me").json()["sets_password"] is False
        assert c.post(ROUTE, json={"password": "4321-4321"}).status_code == 403
    assert not app_password.stored_hash()


def test_an_older_config_hash_reads_set(make_app) -> None:
    app = make_app(auth={"password_hash": hash_password("legacy horse")})
    with TestClient(app, client=LOOPBACK) as pc:
        assert pc.get(ROUTE).json() == {"configured": True}


def test_a_password_is_matched_as_typed(make_app) -> None:
    app = make_app()
    with TestClient(app, client=LOOPBACK) as pc, TestClient(app, client=PHONE) as phone:
        pc.post(ROUTE, json={"password": " spaced out "})
        assert phone.post("/api/login", json={"secret": " spaced out "}).status_code == 200
        pc.post(ROUTE, json={"password": "plain-pass"})
        # A pasted secret with stray space around it still signs in.
        assert check_secret("plain-pass\n", app.state.config.auth).via == "password"
        assert check_secret(f" {TOKEN} ", app.state.config.auth).token == TOKEN
