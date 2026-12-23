"""Labels (#1020): the domain rules in ``src/tasks/labels.py`` and their HTTP shape."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from src import tasks_repo as repo
from src.capture import quick_add


def _task(conn: sqlite3.Connection, title: str, **kw) -> int:
    return int(repo.create_task(conn, title, **kw)["id"])


def _activity(conn: sqlite3.Connection, task_id: int) -> list[tuple]:
    return [
        (r["old_value"], r["new_value"])
        for r in conn.execute(
            "SELECT old_value, new_value FROM activity WHERE task_id = ? AND field = 'labels' ORDER BY id",
            (task_id,),
        ).fetchall()
    ]


def test_create_orders_and_cycles_colours(conn: sqlite3.Connection) -> None:
    a = repo.create_label(conn, "  Weekly   review ")
    b = repo.create_label(conn, "New project")
    assert (a["name"], a["colour"], a["position"]) == ("Weekly review", "blue", 1)
    assert (b["colour"], b["position"]) == ("green", 2)
    with pytest.raises(repo.ValidationError, match="already exists"):
        repo.create_label(conn, "WEEKLY REVIEW")
    with pytest.raises(repo.ValidationError):
        repo.create_label(conn, "x", colour="mauve")
    with pytest.raises(repo.ValidationError):
        repo.create_label(conn, "   ")


def test_set_task_labels_logs_once_and_orders_by_position(conn: sqlite3.Connection) -> None:
    a = repo.create_label(conn, "Alpha")["id"]
    b = repo.create_label(conn, "Beta")["id"]
    t = _task(conn, "Plan the week")
    assert repo.set_task_labels(conn, t, [b, a]) == [a, b]
    assert repo.set_task_labels(conn, t, [a, b]) == [a, b]  # no change, no row
    repo.reorder_labels(conn, [b, a])
    assert repo.get_task(conn, t)["labels"] == [b, a]
    assert _activity(conn, t) == [(None, "Alpha, Beta")]
    with pytest.raises(repo.ValidationError, match="no such label"):
        repo.set_task_labels(conn, t, [999])


def test_labels_survive_close_and_stay_independent_of_due(conn: sqlite3.Connection) -> None:
    a = repo.create_label(conn, "Review")["id"]
    t = _task(conn, "Report", due="2026-12-20")
    repo.set_task_labels(conn, t, [a])
    repo.update_task(conn, t, status="done")
    task = repo.get_task(conn, t)
    assert task["labels"] == [a] and task["due"] == "2026-12-20"
    assert repo.list_labels(conn)[0] == {"id": a, "name": "Review", "colour": "blue", "position": 1, "open": 0, "closed": 1}


def test_filter_any_all_and_none(conn: sqlite3.Connection) -> None:
    a = repo.create_label(conn, "A")["id"]
    b = repo.create_label(conn, "B")["id"]
    both, only_a, bare = _task(conn, "both"), _task(conn, "only a"), _task(conn, "bare")
    repo.set_task_labels(conn, both, [a, b])
    repo.set_task_labels(conn, only_a, [a])

    def ids(**kw) -> set[int]:
        return {t["id"] for t in repo.list_tasks(conn, **kw)}

    assert ids(labels=[a, b]) == {both, only_a}
    assert ids(labels=[a, b], label_match="all") == {both}
    assert ids(labels=["none"]) == {bare}
    assert ids(labels=[b, "none"]) == {both, bare}
    tree = {n["id"]: n["labels"] for n in repo.tree(conn)}
    assert tree[both] == [a, b] and tree[bare] == []


def test_rename_onto_existing_name_merges(conn: sqlite3.Connection) -> None:
    keep = repo.create_label(conn, "Weekly review")["id"]
    typo = repo.create_label(conn, "Weekly reveiw")["id"]
    t1, t2 = _task(conn, "one"), _task(conn, "two")
    repo.set_task_labels(conn, t1, [typo])
    repo.set_task_labels(conn, t2, [keep, typo])
    out = repo.update_label(conn, typo, name="weekly REVIEW")
    assert out["id"] == keep and out["merged_from"] == typo
    assert [lab["id"] for lab in repo.list_labels(conn)] == [keep]
    assert repo.get_task(conn, t1)["labels"] == [keep]
    assert repo.get_task(conn, t2)["labels"] == [keep]


def test_delete_leaves_tasks_and_undo_restores(conn: sqlite3.Connection) -> None:
    repo.create_label(conn, "First")
    lab = repo.create_label(conn, "Second", colour="teal")
    t = _task(conn, "keep me", due="2026-12-24")
    repo.set_task_labels(conn, t, [lab["id"]])
    gone = repo.delete_label(conn, lab["id"])
    assert gone["task_ids"] == [t]
    assert repo.get_task(conn, t)["labels"] == [] and repo.get_task(conn, t)["due"] == "2026-12-24"
    back = repo.restore_label(
        conn, name=gone["label"]["name"], colour=gone["label"]["colour"],
        position=gone["label"]["position"], task_ids=gone["task_ids"],
    )
    assert (back["label"]["name"], back["label"]["colour"], back["label"]["position"]) == ("Second", "teal", 2)
    assert repo.get_task(conn, t)["labels"] == [back["label"]["id"]]


def test_clear_all_or_closed_only_keeps_the_label(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Weekly review")["id"]
    open_t, closed_t = _task(conn, "open"), _task(conn, "closed")
    for t in (open_t, closed_t):
        repo.set_task_labels(conn, t, [lab])
    repo.update_task(conn, closed_t, status="done")
    out = repo.clear_label(conn, lab, closed_only=True)
    assert out["task_ids"] == [closed_t]
    assert repo.get_task(conn, open_t)["labels"] == [lab]
    out = repo.clear_label(conn, lab)
    assert out["task_ids"] == [open_t] and out["label"]["open"] == 0
    assert [x["id"] for x in repo.list_labels(conn)] == [lab]
    repo.restore_label(conn, label_id=lab, task_ids=[open_t])
    assert repo.get_task(conn, open_t)["labels"] == [lab]


def test_reorder_must_name_every_label(conn: sqlite3.Connection) -> None:
    a = repo.create_label(conn, "A")["id"]
    repo.create_label(conn, "B")
    with pytest.raises(repo.ValidationError):
        repo.reorder_labels(conn, [a])


def test_deleting_a_task_drops_its_label_rows(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "A")["id"]
    t = _task(conn, "temp")
    repo.set_task_labels(conn, t, [lab])
    repo.delete_task(conn, t)
    assert repo.list_labels(conn)[0]["open"] == 0


def test_quick_add_takes_the_longest_known_name() -> None:
    names = ["Weekly review", "Weekly", "New project"]
    out = quick_add.parse("plan budget @weekly review friday", date(2026, 12, 7), names)
    assert (out["title"], out["labels"], out["due"]) == ("plan budget", ["Weekly review"], "2026-12-11")
    out = quick_add.parse("call @new-project @nope", date(2026, 12, 7), names)
    assert (out["title"], out["labels"], out["unknown_labels"]) == ("call", ["New project"], ["nope"])
    out = quick_add.parse("mail a@example.com", date(2026, 12, 7), names)
    assert (out["title"], out["labels"]) == ("mail a@example.com", [])


def test_labels_over_http(owner_client: TestClient) -> None:
    c = owner_client
    a = c.post("/api/labels", json={"name": "Weekly review"}).json()
    b = c.post("/api/labels", json={"name": "Errands", "colour": "teal"}).json()
    assert c.post("/api/labels", json={"name": "weekly review"}).status_code == 422
    parsed = c.post("/api/parse", json={"text": "buy milk @errands"}).json()
    assert parsed["label_ids"] == [b["id"]] and parsed["title"] == "buy milk"
    t = c.post("/api/tasks", json={"title": "buy milk", "labels": [b["id"]]}).json()
    assert t["labels"] == [b["id"]]
    assert c.post("/api/tasks", json={"title": "x", "labels": [999]}).status_code == 422
    t = c.put(f"/api/tasks/{t['id']}/labels", json={"ids": [a["id"], b["id"]]}).json()
    assert t["labels"] == [a["id"], b["id"]]
    listed = c.get("/api/tasks", params={"labels": f"{a['id']},{b['id']}", "label_match": "all"}).json()
    assert [x["id"] for x in listed["items"]] == [t["id"]]
    bulk = c.post("/api/tasks/bulk", json={"ids": [t["id"], 9999], "labels": [a["id"]]}).json()
    assert (bulk["updated"], bulk["failed"]) == (1, 1)
    assert bulk["results"][0]["task"]["labels"] == [a["id"]]
    assert c.put("/api/labels/order", json={"ids": [b["id"], a["id"]]}).json()["items"][0]["id"] == b["id"]
    assert c.patch(f"/api/labels/{a['id']}", json={"colour": "red"}).json()["colour"] == "red"
    cleared = c.post(f"/api/labels/{a['id']}/clear", json={}).json()
    assert cleared["task_ids"] == [t["id"]]
    assert c.post("/api/labels/restore", json={"label_id": a["id"], "task_ids": cleared["task_ids"]}).status_code == 200
    gone = c.delete(f"/api/labels/{a['id']}").json()
    assert gone["task_ids"] == [t["id"]]
    listing = c.get("/api/labels").json()
    assert [x["name"] for x in listing["items"]] == ["Errands"] and len(listing["colours"]) == 8
