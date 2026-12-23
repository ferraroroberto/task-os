"""The fleet remote-access rule inside the app: who signs in, and what Settings says about
the bind. Temp config and temp password file only; every secret here is synthetic."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import password as app_password
from src import remote_bind
from src.core import db as dbmod
from src.settings import config as cfgmod
from src.web.auth import is_loopback
from src.web.certs import BIND_STATE_ENV
from tests.conftest import LOOPBACK, write_test_config

PHONE = ("100.101.102.103", 50000)
LAN = ("192.0.2.44", 50001)
TOKEN = "t0ken-for-tests-only"
ROUTE = "/api/security/password"


@pytest.fixture
def make_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., object]:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    monkeypatch.setenv(app_password.ENV_VAR, str(tmp_path / "app_password.json"))
    monkeypatch.delenv(BIND_STATE_ENV, raising=False)

    def _make(token: str = TOKEN):
        cfg = write_test_config(tmp_path / "config.json")
        raw = json.loads(cfg.read_text(encoding="utf-8"))
        raw["auth"] = {"token": token, "password_hash": ""}
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(cfg))
        from app.webapp.server import create_app

        return create_app()

    return _make


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"])
def test_this_pc_is_never_asked_to_sign_in(host: str) -> None:
    assert is_loopback(host)


@pytest.mark.parametrize("host", ["192.0.2.44", "100.101.102.103", "fe80::1", "", None, "not-an-address"])
def test_every_other_caller_signs_in_an_unknown_one_included(host: str | None) -> None:
    assert not is_loopback(host)


def test_the_lan_and_loopback_callers_meet_the_same_gate(make_app) -> None:
    app = make_app()
    with TestClient(app, client=LOOPBACK) as pc, TestClient(app, client=LAN, follow_redirects=False) as lan:
        assert pc.get("/api/tasks").status_code == 200
        assert lan.get("/api/tasks").status_code == 401
        assert lan.get("/").status_code == 302


def test_settings_says_when_the_bind_was_not_reported(make_app) -> None:
    with TestClient(make_app(), client=LOOPBACK) as pc:
        assert pc.get("/api/status").json()["remote"] == {"state": "unknown", "hint": "", "restart_needed": None}


@pytest.mark.parametrize("state", [remote_bind.STATE_SELF_SIGNED, remote_bind.STATE_TAILNET, remote_bind.STATE_OFF, remote_bind.STATE_NO_CERT])
def test_settings_carries_the_rules_own_sentence_for_the_bind_it_runs_on(
    make_app, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    monkeypatch.setenv(BIND_STATE_ENV, state)
    with TestClient(make_app(), client=LOOPBACK) as pc:
        assert pc.get("/api/status").json()["remote"] == {"state": state, "hint": remote_bind.hint(state), "restart_needed": False}


def test_no_password_says_to_set_one_and_a_saved_one_says_restart(make_app, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BIND_STATE_ENV, remote_bind.STATE_NO_PASSWORD)
    with TestClient(make_app(), client=LOOPBACK) as pc:
        before = pc.get("/api/status").json()["remote"]
        assert before == {"state": "no-password", "hint": "Set a password to open this from your phone.", "restart_needed": False}
        saved = pc.post(ROUTE, json={"password": "4321-4321"})
        assert saved.json()["restart_needed"] is True
        after = pc.get("/api/status").json()["remote"]
        assert after["restart_needed"] is True and "restart" in after["hint"]
