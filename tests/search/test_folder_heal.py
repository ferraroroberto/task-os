"""Folder links heal through folder-explorer's resolve: ``POST /api/folders/{heal,pick,check}``.

folder-explorer is faked (``tests/fixtures/folder_explorer_fake``): each test says what
``GET /api/v1/folders/resolve`` answers for a path, and the app does its real request and
its real parse. Every answer has its own outcome — ``found``, ``moved`` (healed),
``candidates`` / ``gone`` (marked for a pick), folder-explorer down or not configured
(``unavailable``, never folded into "not synced") and a placeholder this server lacks
(``unmapped``, nothing asked).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.settings import config as cfgmod
from tests.conftest import LOOPBACK, write_test_config
from tests.fixtures.folder_explorer_fake import FakeFolderExplorer

ROOT = "E:/sync"
OLD = "{onedrive}/house/supplies/phone"
OLD_PATH = "E:\\sync\\house\\supplies\\phone"
NEW_PATH = "E:\\sync\\house\\supplies\\telecom\\phone"
NEW = "{onedrive}/house/supplies/telecom/phone"


@pytest.fixture
def fake() -> Iterator[FakeFolderExplorer]:
    f = FakeFolderExplorer()
    yield f
    f.stop()


@pytest.fixture
def make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., TestClient]]:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    clients: list[TestClient] = []

    def _make(url: str) -> TestClient:
        path = write_test_config(tmp_path / "config.json", folder_explorer_url=url, placeholders={"onedrive": ROOT})
        monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
        from app.webapp.server import create_app

        client = TestClient(create_app(), client=LOOPBACK)
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


def _task(client: TestClient, folder: str | None = OLD, link: str | None = None) -> int:
    body: dict = {"title": "Phone contract"}
    if folder:
        body["folder_ref"] = folder
    tid = client.post("/api/tasks", json=body).json()["id"]
    if link:
        assert client.post(f"/api/tasks/{tid}/links", json={"url": link, "kind": "folder"}).status_code in (200, 201)
    return tid


def test_found_keeps_the_ref_and_drops_an_old_mark(make_client: Callable[..., TestClient],
                                                    fake: FakeFolderExplorer) -> None:
    client = make_client(fake.url)
    tid = _task(client)
    fake.resolves[OLD_PATH] = {"answer": "gone", "nearest_existing": "E:\\sync\\house"}
    assert client.post("/api/folders/heal", json={"ref": OLD}).json()["outcome"] == "pick"
    del fake.resolves[OLD_PATH]
    out = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert (out["outcome"], out["answer"]) == ("found", "found")
    t = client.get(f"/api/tasks/{tid}").json()
    assert t["folder_ref"] == OLD and t["folder_check"] is None


def test_moved_rewrites_every_place_the_ref_is_stored_once(make_client: Callable[..., TestClient],
                                                           fake: FakeFolderExplorer) -> None:
    client = make_client(fake.url)
    a = _task(client)
    b = _task(client, folder=None, link=OLD)
    fake.resolves[OLD_PATH] = {"answer": "moved", "path": NEW_PATH, "moved_at": "2026-12-01T01:00:00+01:00"}
    out = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert (out["outcome"], out["new_ref"], out["task_ids"]) == ("healed", NEW, [a, b])
    assert client.get(f"/api/tasks/{a}").json()["folder_ref"] == NEW
    assert [lk["url"] for lk in client.get(f"/api/tasks/{b}").json()["links"]] == [NEW]
    # Once healed nothing stores the old ref: asking again rewrites nothing.
    again = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert again["task_ids"] == []
    assert sum(1 for r in fake.requests if r.startswith("/api/v1/folders/resolve")) == 2


@pytest.mark.parametrize("answer", ["candidates", "gone"])
def test_an_unproven_answer_marks_the_card_for_a_pick(answer: str, make_client: Callable[..., TestClient],
                                                       fake: FakeFolderExplorer) -> None:
    client = make_client(fake.url)
    tid = _task(client)
    cands = [{"path": NEW_PATH, "name": "phone", "match": "name"}] if answer == "candidates" else []
    fake.resolves[OLD_PATH] = {"answer": answer, "candidates": cands, "nearest_existing": "E:\\sync\\house\\supplies"}
    out = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert (out["outcome"], out["nearest_ref"]) == ("pick", "{onedrive}/house/supplies")
    t = client.get(f"/api/tasks/{tid}").json()
    assert t["folder_ref"] == OLD                       # never picked for the owner
    check = t["folder_check"]
    assert check["answer"] == answer and check["nearest_ref"] == "{onedrive}/house/supplies"
    assert [c["ref"] for c in check["candidates"]] == ([NEW] if cands else [])
    linked = _task(client, folder=None, link=OLD)
    assert client.get(f"/api/tasks/{linked}").json()["link_checks"][OLD]["answer"] == answer

    picked = client.post("/api/folders/pick", json={"ref": OLD, "folder": NEW_PATH}).json()
    assert (picked["new_ref"], picked["task_ids"]) == (NEW, [tid, linked])
    t = client.get(f"/api/tasks/{tid}").json()
    assert t["folder_ref"] == NEW and t["folder_check"] is None


@pytest.mark.parametrize(("state", "reason"), [
    ("not-configured", "the path is outside every scanned root"),
    ("indexing", "the first scan is running"),
])
def test_folder_explorer_states_are_reported_as_they_are(state: str, reason: str,
                                                          make_client: Callable[..., TestClient],
                                                          fake: FakeFolderExplorer) -> None:
    client = make_client(fake.url)
    tid = _task(client)
    fake.set_state("resolve", state, reason)
    out = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert (out["outcome"], out["state"], out["reason"]) == ("unavailable", state, reason)
    t = client.get(f"/api/tasks/{tid}").json()
    assert t["folder_ref"] == OLD and t["folder_check"] is None


def test_folder_explorer_down_is_unreachable(make_client: Callable[..., TestClient],
                                             fake: FakeFolderExplorer) -> None:
    url = fake.url
    fake.stop()
    client = make_client(url)
    _task(client)
    out = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert (out["outcome"], out["state"]) == ("unavailable", "unreachable")
    assert "did not answer" in out["reason"]


def test_no_folder_explorer_address_is_not_configured(make_client: Callable[..., TestClient]) -> None:
    client = make_client("")
    out = client.post("/api/folders/heal", json={"ref": OLD}).json()
    assert (out["outcome"], out["state"]) == ("unavailable", "not-configured")


def test_a_placeholder_this_server_lacks_is_unmapped_and_asks_nothing(make_client: Callable[..., TestClient],
                                                                      fake: FakeFolderExplorer) -> None:
    client = make_client(fake.url)
    out = client.post("/api/folders/heal", json={"ref": "{sharepoint:docs}/plans"}).json()
    assert out["outcome"] == "unmapped" and "{sharepoint:docs}" in out["reason"]
    assert not [r for r in fake.requests if "resolve" in r]


def test_the_check_heals_marks_and_counts_without_deleting(make_client: Callable[..., TestClient],
                                                           fake: FakeFolderExplorer) -> None:
    client = make_client(fake.url)
    healed = _task(client)
    marked = _task(client, folder="{onedrive}/house/old-name")
    fine = _task(client, folder="{onedrive}/house/kitchen")
    fake.resolves[OLD_PATH] = {"answer": "moved", "path": NEW_PATH}
    fake.resolves["E:\\sync\\house\\old-name"] = {"answer": "gone", "nearest_existing": "E:\\sync\\house"}
    out = client.post("/api/folders/check", json={"notify": False}).json()
    assert (out["total"], out["healed"], out["pick"], out["found"], out["unchecked"]) == (3, 1, 1, 1, 0)
    assert (out["healed_task_ids"], out["pick_task_ids"], out["posted"]) == ([healed], [marked], "skipped")
    assert client.get(f"/api/tasks/{fine}").json()["folder_check"] is None
    assert client.get(f"/api/tasks/{marked}").json()["folder_ref"] == "{onedrive}/house/old-name"


def test_the_check_stops_when_folder_explorer_is_down(make_client: Callable[..., TestClient],
                                                      fake: FakeFolderExplorer) -> None:
    url = fake.url
    fake.stop()
    client = make_client(url)
    _task(client)
    _task(client, folder="{onedrive}/house/kitchen")
    out = client.post("/api/folders/check", json={"notify": False}).json()
    assert (out["checked"], out["unchecked"], out["stopped"]["state"]) == (1, 1, "unreachable")


def test_the_summary_line_names_what_was_not_confirmed() -> None:
    from src.folders.heal import summary_line

    line = summary_line({"healed": 2, "pick": 1, "checked": 5, "total": 5, "unavailable": 2,
                         "unavailable_states": {"not-configured": 2}, "unmapped": 0, "stopped": None})
    assert line == ("task-os folder links: healed 2, need a pick 1 (5 of 5 checked);"
                    " not confirmed 2 (not-configured 2)")
