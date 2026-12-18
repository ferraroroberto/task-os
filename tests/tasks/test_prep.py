"""A label's prep (#1082): the store in ``src/tasks/prep.py`` and its HTTP shape."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from src import tasks_repo as repo


def _labelled(conn: sqlite3.Connection, label_id: int, *titles: str) -> list[int]:
    ids = []
    for title in titles:
        tid = int(repo.create_task(conn, title)["id"])
        repo.set_task_labels(conn, tid, [label_id])
        ids.append(tid)
    return ids


def _columns(prep: dict) -> dict:
    out: dict = {None: []}
    for b in prep["buckets"]:
        out[b["id"]] = []
    for t in prep["tasks"]:
        out[t["bucket_id"]].append(t["id"])
    return out


def _task_state(conn: sqlite3.Connection) -> list[tuple]:
    return [
        tuple(r)
        for r in conn.execute("SELECT id, title, status, updated_at FROM tasks ORDER BY id").fetchall()
    ]


def test_an_untouched_prep_lists_every_open_labelled_task_not_sorted(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    a, b = _labelled(conn, lab, "First", "Second")
    other = int(repo.create_task(conn, "Unlabelled")["id"])
    prep = repo.get_prep(conn, lab)
    assert prep["exists"] is False
    assert [t["id"] for t in prep["tasks"]] == [a, b]
    assert other not in [t["id"] for t in prep["tasks"]]
    assert (prep["placed"], prep["total"]) == (0, 2)
    with pytest.raises(repo.NotFound):
        repo.get_prep(conn, 999)


def test_place_orders_within_a_bucket_and_counts_placed(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    a, b, c = _labelled(conn, lab, "A", "B", "C")
    prep = repo.add_bucket(conn, lab, "Decide")
    decide = prep["buckets"][0]["id"]
    assert prep["buckets"][0]["colour"] == "blue"
    repo.place_task(conn, lab, a, decide)
    repo.place_task(conn, lab, c, decide, 0)
    prep = repo.place_task(conn, lab, b, decide, 1)
    assert _columns(prep) == {None: [], decide: [c, b, a]}
    assert (prep["placed"], prep["total"]) == (3, 3)
    # back to Not sorted, at the front
    prep = repo.place_task(conn, lab, a, None, 0)
    assert _columns(prep) == {None: [a], decide: [c, b]}


def test_removing_a_bucket_sends_its_tasks_back_in_order(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    a, b, c = _labelled(conn, lab, "A", "B", "C")
    repo.add_bucket(conn, lab, "One")
    prep = repo.add_bucket(conn, lab, "Two")
    one, two = (bk["id"] for bk in prep["buckets"])
    repo.place_task(conn, lab, b, two)
    repo.place_task(conn, lab, c, two)
    repo.place_task(conn, lab, a, None)
    prep = repo.remove_bucket(conn, lab, two)
    assert [bk["id"] for bk in prep["buckets"]] == [one]
    assert _columns(prep) == {None: [a, b, c], one: []}


def test_bucket_edits_and_order(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    repo.add_bucket(conn, lab, "One")
    prep = repo.add_bucket(conn, lab, "Two", colour="teal")
    one, two = (bk["id"] for bk in prep["buckets"])
    prep = repo.update_bucket(conn, lab, one, name=" Quick  wins ", colour="red", note="ask first")
    assert prep["buckets"][0] == {"id": one, "name": "Quick wins", "colour": "red", "note": "ask first", "position": 1}
    prep = repo.order_buckets(conn, lab, [two, one])
    assert [bk["id"] for bk in prep["buckets"]] == [two, one]
    with pytest.raises(repo.ValidationError):
        repo.order_buckets(conn, lab, [two])
    with pytest.raises(repo.ValidationError):
        repo.update_bucket(conn, lab, one, colour="mauve")
    with pytest.raises(repo.ValidationError):
        repo.add_bucket(conn, lab, "  ")
    other = repo.create_label(conn, "Other")["id"]
    with pytest.raises(repo.NotFound):
        repo.update_bucket(conn, other, one, name="x")


def test_a_task_that_closes_or_loses_the_label_drops_out_and_comes_back(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    a, b = _labelled(conn, lab, "A", "B")
    bucket = repo.add_bucket(conn, lab, "Now")["buckets"][0]["id"]
    repo.place_task(conn, lab, a, bucket)
    repo.update_prep_task(conn, lab, a, note="bring numbers")
    repo.update_task(conn, a, status="done")
    repo.set_task_labels(conn, b, [])
    prep = repo.get_prep(conn, lab)
    assert prep["tasks"] == [] and prep["total"] == 0
    with pytest.raises(repo.NotFound):
        repo.place_task(conn, lab, b, bucket)
    repo.update_task(conn, a, status="todo")
    task = repo.get_prep(conn, lab)["tasks"][0]
    assert (task["id"], task["bucket_id"], task["note"]) == (a, bucket, "bring numbers")


def test_clear_removes_the_prep_and_touches_no_task_or_label(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    a, b = _labelled(conn, lab, "A", "B")
    before = _task_state(conn)
    activity = conn.execute("SELECT COUNT(*) FROM activity").fetchone()[0]
    repo.set_prep_note(conn, lab, "Thursday review")
    bucket = repo.add_bucket(conn, lab, "Now")["buckets"][0]["id"]
    repo.place_task(conn, lab, a, bucket)
    repo.update_prep_task(conn, lab, b, note="skip?", covered=True)
    assert _task_state(conn) == before  # the prep never writes a task
    prep = repo.clear_prep(conn, lab)
    assert prep["exists"] is False and prep["buckets"] == [] and prep["note"] == ""
    assert all(t["bucket_id"] is None and t["note"] == "" and not t["covered"] for t in prep["tasks"])
    for table in ("label_preps", "prep_buckets", "prep_items"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert _task_state(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM activity").fetchone()[0] == activity
    assert repo.get_task(conn, a)["labels"] == [lab] and repo.get_task(conn, b)["labels"] == [lab]


def test_deleting_the_label_takes_its_prep(conn: sqlite3.Connection) -> None:
    lab = repo.create_label(conn, "Review")["id"]
    _labelled(conn, lab, "A")
    repo.add_bucket(conn, lab, "Now")
    repo.delete_label(conn, lab)
    assert conn.execute("SELECT COUNT(*) FROM prep_buckets").fetchone()[0] == 0


def test_prep_over_http(owner_client: TestClient) -> None:
    c = owner_client
    lab = c.post("/api/labels", json={"name": "Review"}).json()["id"]
    tid = c.post("/api/tasks", json={"title": "Budget"}).json()["id"]
    c.put(f"/api/tasks/{tid}/labels", json={"ids": [lab]})
    base = f"/api/labels/{lab}/prep"
    assert c.get(base).json()["total"] == 1
    r = c.post(base + "/buckets", json={"name": "Decide"})
    assert r.status_code == 201
    bucket = r.json()["buckets"][0]["id"]
    prep = c.put(base + "/place", json={"task_id": tid, "bucket_id": bucket}).json()
    assert prep["placed"] == 1
    prep = c.patch(f"{base}/tasks/{tid}", json={"covered": True, "note": "approve"}).json()
    assert prep["tasks"][0]["covered"] is True
    assert c.patch(base, json={"note": "Q4"}).json()["note"] == "Q4"
    assert c.patch(f"{base}/buckets/{bucket}", json={"colour": "mauve"}).status_code == 422
    assert c.delete(f"{base}/buckets/999").status_code == 404
    cleared = c.delete(base).json()
    assert cleared["exists"] is False and cleared["total"] == 1
    assert c.get(f"/api/tasks/{tid}").json()["labels"] == [lab]
