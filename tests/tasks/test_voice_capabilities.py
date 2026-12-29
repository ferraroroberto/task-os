"""The voice capability manifest (``app/webapp/routers/inbound/capabilities.py``): the
fleet contract every entry must meet, and each capability against a temp
database seeded with the synthetic fixture."""

from __future__ import annotations

import re
import sqlite3
import tomllib
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.webapp.routers.inbound.capabilities import ACTOR, CAPABILITIES, DOMAIN
from src import tasks_repo as repo
from src.core import db as dbmod
from src.settings.config import Person
from tests.fixtures.seed import seed
from tests.tasks._support import ANCHOR, _at

REPO = Path(__file__).resolve().parents[2]
ID_RE = re.compile(r"^[a-z0-9_.-]{1,64}$")


@pytest.fixture
def voice(owner_client: TestClient) -> Iterator[tuple[TestClient, sqlite3.Connection, dict]]:
    conn = dbmod.connect()
    try:
        ids = seed(conn, ANCHOR)["ids"]
        with _at(2026, 8, 17):
            yield owner_client, conn, ids
    finally:
        conn.close()


def _post(client: TestClient, cap: str, body: dict) -> dict:
    resp = client.post(f"/api/voice/tasks/{cap}", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ------------------------------------------------------------------ contract


def test_manifest_meets_the_fleet_contract(owner_client: TestClient) -> None:
    body = owner_client.get("/api/capabilities").json()
    assert body["contract"] == 1 and body["domain"] == DOMAIN
    seen = set()
    for cap in body["capabilities"]:
        assert ID_RE.match(cap["id"]) and cap["id"] not in seen, cap["id"]
        seen.add(cap["id"])
        text = cap["description"]
        assert text and len(text) <= 200 and "\n" not in text, cap["id"]
        assert cap["kind"] in ("read", "write")
        assert cap["path"].startswith("/api/")
        # the connector drops an entry with no method, or one that does not match its kind
        assert cap.get("method") == ("GET" if cap["kind"] == "read" else "POST"), cap["id"]
        # served with the method it declares: an argument error at worst, never 404 / 405
        method = cap["method"]
        resp = owner_client.request(method, cap["path"], json=None if method == "GET" else {})
        assert resp.status_code not in (404, 405), f"{cap['id']}: {method} {cap['path']} is not served"
        args = cap["args"]
        assert args["type"] == "object" and isinstance(args["properties"], dict)
        assert set(args.get("required", [])) <= set(args["properties"])
    assert len(body["capabilities"]) == len(CAPABILITIES)


def test_nothing_in_the_manifest_deletes(owner_client: TestClient) -> None:
    for cap in owner_client.get("/api/capabilities").json()["capabilities"]:
        assert "delete" not in cap["id"] and "delete" not in cap["path"]
    for cap in CAPABILITIES:
        assert owner_client.delete(cap["path"]).status_code == 405


def test_fleet_card_declares_the_same_domain() -> None:
    table = tomllib.loads((REPO / ".fleet.toml").read_text(encoding="utf-8"))["capabilities"]
    assert table["domain"] == DOMAIN
    assert table["summary"] and len(table["summary"]) <= 200


# ------------------------------------------------------------------ resolving a spoken reference


def test_title_words_resolve_one_open_task(voice) -> None:
    _, conn, ids = voice
    assert repo.resolve_task_ref(conn, "plumber back") == ids["callback"]
    assert repo.resolve_task_ref(conn, f"#{ids['callback']}") == ids["callback"]
    # a closed task is not found by words, only by number
    with pytest.raises(repo.NotFound):
        repo.resolve_task_ref(conn, "old bikes")
    assert repo.resolve_task_ref(conn, ids["bikes"]) == ids["bikes"]


def test_an_exact_title_wins_over_partial_matches(voice) -> None:
    _, conn, ids = voice
    assert repo.resolve_task_ref(conn, "Spanish") == ids["spanish"]


def test_ambiguous_and_missing_words_are_spoken_errors(voice) -> None:
    client, conn, _ = voice
    resp = client.post("/api/voice/tasks/done", json={"task": "review"})
    assert resp.status_code == 409
    body = resp.json()
    assert body["error"]["code"] == "ambiguous"
    assert "Weekly review" in body["detail"] and "Vocabulary review" in body["detail"]
    resp = client.get("/api/voice/tasks/get", params={"task": "unicorn grooming"})
    assert resp.status_code == 404 and "unicorn grooming" in resp.json()["detail"]
    resp = client.post("/api/voice/tasks/add", json={"title": "Zebra crossing paint", "due": "someday maybe"})
    assert resp.status_code == 422 and resp.json()["detail"]
    assert not repo.find_by_title(conn, "Zebra crossing paint")


# ------------------------------------------------------------------ reads


def test_today_counts_and_names_what_is_due(voice) -> None:
    client, _, ids = voice
    body = client.get("/api/voice/tasks/today").json()
    assert body["today"] == "2026-08-17"
    assert ids["library"] in {t["id"] for t in body["overdue"]}
    assert ids["callback"] in {t["id"] for t in body["due_today"]}
    assert body["summary"].startswith(f"{len(body['overdue'])} overdue, {len(body['due_today'])} due today")
    assert "Call the plumber back" in body["summary"]


def test_list_filters_by_project_person_priority_and_due(voice) -> None:
    client, _, ids = voice
    by_project = client.get("/api/voice/tasks/list", params={"project": "Spanish"}).json()
    assert {t["id"] for t in by_project["items"]} == {ids["lesson"], ids["vocab"]}
    by_person = client.get("/api/voice/tasks/list", params={"person": "sam", "priority": "high"}).json()
    assert [t["id"] for t in by_person["items"]] == [ids["callback"]]
    overdue = client.get("/api/voice/tasks/list", params={"due": "overdue"}).json()
    assert ids["library"] in {t["id"] for t in overdue["items"]}
    capped = client.get("/api/voice/tasks/list", params={"limit": 2}).json()
    assert len(capped["items"]) == 2 and capped["total"] > 2 and "the first 2" in capped["summary"]


def test_get_reads_one_task_by_title_words(voice) -> None:
    client, _, ids = voice
    body = client.get("/api/voice/tasks/get", params={"task": "Spanish"}).json()
    assert body["id"] == ids["spanish"]
    assert {c["id"] for c in body["children"]} == {ids["lesson"], ids["vocab"]}
    assert "2 subtasks" in body["summary"]


# ------------------------------------------------------------------ writes


def test_add_parses_the_date_and_parent_and_logs_voice(voice) -> None:
    client, conn, ids = voice
    body = _post(client, "add", {"title": "Buy chalk", "due": "tomorrow", "priority": "low", "parent": "Piano"})
    task = repo.get_task(conn, body["task"]["id"])
    assert (task["due"], task["priority"], task["parent_id"]) == ("2026-08-18", "low", ids["piano"])
    assert task["created_by"] == ACTOR
    assert body["summary"] == f"Added #{task['id']} Buy chalk, due Tuesday 18 August."


def test_set_dates_moves_and_clears(voice) -> None:
    client, conn, ids = voice
    body = _post(client, "set_dates", {"task": "library books", "due": "2026-08-21", "starts": "tomorrow"})
    task = repo.get_task(conn, ids["library"])
    assert (task["due"], task["starts"]) == ("2026-08-21", "2026-08-18")
    assert "due Friday 21 August" in body["summary"]
    assert any(a["actor"] == ACTOR and a["field"] == "due" for a in task["activity"])
    _post(client, "set_dates", {"task": ids["library"], "due": "none"})
    assert repo.get_task(conn, ids["library"])["due"] is None
    resp = client.post("/api/voice/tasks/set_dates", json={"task": ids["library"]})
    assert resp.status_code == 422


def test_edit_changes_fields_but_never_closes(voice) -> None:
    client, conn, ids = voice
    _post(client, "edit", {"task": ids["callback"], "title": "Call the plumber", "priority": "medium", "status": "standby"})
    task = repo.get_task(conn, ids["callback"])
    assert (task["title"], task["priority"], task["status"]) == ("Call the plumber", "medium", "standby")
    resp = client.post("/api/voice/tasks/edit", json={"task": ids["callback"], "status": "done"})
    assert resp.status_code == 422
    assert repo.get_task(conn, ids["callback"])["status"] == "standby"


def test_done_closes_and_a_repeating_task_rolls(voice) -> None:
    client, conn, ids = voice
    _post(client, "done", {"task": "library books"})
    assert repo.get_task(conn, ids["library"])["status"] == "done"
    body = _post(client, "done", {"task": ids["scales"]})
    task = repo.get_task(conn, ids["scales"])
    assert task["status"] != "done" and task["due"] == "2026-08-18"
    assert "repeats" in body["summary"]


def test_cancel_is_never_a_delete(voice) -> None:
    client, conn, ids = voice
    body = _post(client, "cancel", {"task": "standing desk"})
    task = repo.get_task(conn, ids["inbox1"])
    assert task["status"] == "cancelled"
    assert body["summary"].startswith("Cancelled")


def test_comment_and_link_are_attached(voice) -> None:
    client, conn, ids = voice
    _post(client, "comment", {"task": "bakery", "text": "Open on Sundays."})
    comments = repo.get_task(conn, ids["inbox2"])["comments"]
    assert comments[-1]["body"] == "Open on Sundays." and comments[-1]["author"] == ACTOR
    _post(client, "link", {"task": ids["inbox2"], "url": "https://example.com/bakery", "label": "Menu"})
    links = repo.get_task(conn, ids["inbox2"])["links"]
    assert links[-1]["url"] == "https://example.com/bakery" and links[-1]["kind"] == "web"


def test_assign_takes_me_a_name_or_an_id_and_never_guesses(voice) -> None:
    client, conn, ids = voice
    people = (Person("p1", "First Member"), Person("p2", "Second Member"), Person("p3", "p1"))
    config = client.app.state.config
    client.app.state.config = replace(config, people=people, you="p2")
    repo.set_members([p.id for p in people], you="p2")
    assert next(c for c in CAPABILITIES if c["id"] == "assign")["kind"] == "write"  # what makes the connector hold it
    task_id = ids["library"]
    contact = repo.get_task(conn, task_id)["person_id"]
    for said, owner in (("me", "p2"), ("  first   MEMBER ", "p1"), ("P2", "p2")):
        body = _post(client, "assign", {"task": "library books", "owner": said})
        task = repo.get_task(conn, task_id)
        assert (task["owner"], task["person_id"]) == (owner, contact), said
        assert body["summary"].startswith("Assigned") and body["summary"].endswith(f"to {dict((p.id, p.name) for p in people)[owner]}.")
    assert any(a["actor"] == ACTOR and a["field"] == "owner" and a["new_value"] == "p1" for a in task["activity"])

    before = repo.get_task(conn, task_id)
    body = _post(client, "assign", {"task": task_id, "owner": "second member"})
    assert "already assigned to Second Member" in body["summary"]
    # one member's id is another's name ("p1"), and a stranger: both list the members
    for said, status in (("p1", 409), ("nobody", 404)):
        resp = client.post("/api/voice/tasks/assign", json={"task": task_id, "owner": said})
        assert resp.status_code == status and "First Member, Second Member" in resp.json()["detail"], said
    after = repo.get_task(conn, task_id)
    assert (after["owner"], after["updated_at"], after["activity"]) == ("p2", before["updated_at"], before["activity"])
