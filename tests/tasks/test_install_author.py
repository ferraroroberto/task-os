"""Who this install acts as: the author of what the web app and the CLI write,
and the legacy free-text ``your_name`` it migrates from."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import cli
from src.core import db as dbmod
from src.settings import config as cfgmod
from tests.conftest import write_test_config

LOOPBACK = ("127.0.0.1", 50000)


def _config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, your_name: str | None, team_people: list[str]) -> Path:
    path = write_test_config(tmp_path / "config.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["team"] = {"enabled": False, "people": team_people}
    raw.pop("your_name", None)
    if your_name is not None:
        raw["your_name"] = your_name
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    return path


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    return TestClient(create_app(), client=LOOPBACK)


def _write_comment_and_activity(c: TestClient) -> tuple[str, str]:
    tid = c.post("/api/tasks", json={"title": "Water the plants"}).json()["id"]
    comment = c.post(f"/api/tasks/{tid}/comments", json={"body": "done twice"}).json()
    c.patch(f"/api/tasks/{tid}", json={"priority": "high"})
    top = c.get(f"/api/tasks/{tid}").json()["activity"][0]
    assert top["field"] == "priority"
    return comment["author"], top["actor"]


def test_a_set_name_signs_the_comment_and_the_activity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, your_name="Ada Example", team_people=["Someone Else"])
    with _client(tmp_path, monkeypatch) as c:
        assert _write_comment_and_activity(c) == ("Ada Example", "Ada Example")


def test_an_explicit_actor_still_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, your_name="Ada Example", team_people=[])
    with _client(tmp_path, monkeypatch) as c:
        tid = c.post("/api/tasks", json={"title": "Water the plants"}).json()["id"]
        assert c.post(f"/api/tasks/{tid}/comments", json={"body": "x", "author": "cli"}).json()["author"] == "cli"
        hdr = {"X-Actor": "bot"}
        assert c.post(f"/api/tasks/{tid}/comments", json={"body": "y"}, headers=hdr).json()["author"] == "bot"


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_unset_keeps_the_first_team_member(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blank: str | None) -> None:
    _config(tmp_path, monkeypatch, your_name=blank, team_people=["Sam Rivera", "Alex Chen"])
    with _client(tmp_path, monkeypatch) as c:
        assert _write_comment_and_activity(c) == ("Sam Rivera", "Sam Rivera")


def test_unset_without_a_team_is_me(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, your_name=None, team_people=[])
    with _client(tmp_path, monkeypatch) as c:
        assert _write_comment_and_activity(c) == ("me", "me")


def test_the_cli_acts_under_the_set_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, your_name="Ada Example", team_people=["Someone Else"])
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    backend = cli.pick_backend(argparse.Namespace(actor=None, local=True, server=None))
    assert backend.actor == "Ada Example"
    explicit = cli.pick_backend(argparse.Namespace(actor="bot", local=True, server=None))
    assert explicit.actor == "bot"


def _stored(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_picking_you_signs_the_next_comment_and_survives_a_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _config(tmp_path, monkeypatch, your_name=None, team_people=["Sam Rivera"])
    with _client(tmp_path, monkeypatch) as c:
        assert c.get("/api/status").json()["author"] == {"you": "", "author": "Sam Rivera"}
        saved = c.put("/api/you", json={"id": "p2"})
        assert saved.status_code == 200
        assert (saved.json()["you"], saved.json()["author"]) == ("p2", "Person 2")
        assert c.get("/api/status").json()["author"] == {"you": "p2", "author": "Person 2"}
        assert _write_comment_and_activity(c) == ("Person 2", "Person 2")
        assert c.app.state.mirror.owner == "Person 2"
    stored = _stored(path)
    assert stored["you"] == "p2" and "your_name" not in stored
    assert cfgmod.load_config(path).install_name == "Person 2"


def test_you_must_be_a_member(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _config(tmp_path, monkeypatch, your_name=None, team_people=[])
    before = path.read_text(encoding="utf-8")
    with _client(tmp_path, monkeypatch) as c:
        r = c.put("/api/you", json={"id": "Mallory"})
        assert r.status_code == 404
    assert path.read_text(encoding="utf-8") == before


def test_the_sample_config_is_never_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(cfgmod.CONFIG_SAMPLE_PATH))
    sample_before = cfgmod.CONFIG_SAMPLE_PATH.read_bytes()
    with _client(tmp_path, monkeypatch) as c:
        r = c.put("/api/you", json={"id": "p1"})
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "config_readonly"
        assert c.get("/api/members").json()["writable"] is False
    assert cfgmod.CONFIG_SAMPLE_PATH.read_bytes() == sample_before


def test_a_non_loopback_client_without_a_token_cannot_pick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _config(tmp_path, monkeypatch, your_name=None, team_people=[])
    before = path.read_text(encoding="utf-8")
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("100.64.0.9", 1)) as c:
        assert c.put("/api/you", json={"id": "p2"}).status_code in (401, 403)
    assert path.read_text(encoding="utf-8") == before


# ---------------------------------------------------------------- migration
def _people(*pairs: tuple[str, str]) -> tuple[cfgmod.Person, ...]:
    return tuple(cfgmod.Person(i, n) for i, n in pairs)


def test_a_legacy_name_that_matches_a_member_picks_that_member() -> None:
    people = _people(("p1", "Person 1"), ("p2", "Person 2"))
    assert cfgmod.resolve_you(people, None, "  person   2 ") == (people, "p2")


def test_a_legacy_name_on_an_install_on_its_own_names_the_implicit_member() -> None:
    assert cfgmod.resolve_you((cfgmod.IMPLICIT_PERSON,), None, "Ada Example") == (
        _people(("me", "Ada Example")), "me",
    )


def test_a_legacy_name_that_matches_nobody_joins_as_a_member() -> None:
    people = _people(("p1", "Person 1"), ("ada-example", "Someone"))
    got, you = cfgmod.resolve_you(people, "", "Ada Example")
    assert you == "ada-example-2"
    assert got == (*people, cfgmod.Person("ada-example-2", "Ada Example"))


def test_a_stored_you_wins_over_the_legacy_name_and_an_unknown_one_falls_back() -> None:
    people = _people(("p1", "Person 1"), ("p2", "Person 2"))
    assert cfgmod.resolve_you(people, "p1", "Person 2") == (people, "p1")
    assert cfgmod.resolve_you(people, "gone", "Person 2") == (people, "p2")
    assert cfgmod.resolve_you(people, "gone", "") == (people, "")


def test_the_migrated_name_is_written_down_by_the_first_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _config(tmp_path, monkeypatch, your_name="Ada Example", team_people=[])
    with _client(tmp_path, monkeypatch) as c:
        assert c.get("/api/members").json()["you"] == "ada-example"
        assert c.put("/api/you", json={"id": "ada-example"}).status_code == 200
    stored = _stored(path)
    assert stored["people"][-1] == {"id": "ada-example", "name": "Ada Example"}
    assert stored["you"] == "ada-example" and "your_name" not in stored
    # time.people spelled the same members: Time now follows the one list
    assert "people" not in stored["time"]
