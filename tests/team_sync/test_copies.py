"""Team sync between copies: edits travel, merge, meet and come back, and nothing is lost."""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from src import tasks_repo as repo
from src.team_sync.conflicts import ChoiceRefused
from tests.team_sync._copies import Copy, same, settle


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Callable[..., Copy]]:
    made: list[Copy] = []

    def _make(name: str, **kw: Any) -> Copy:
        copy = Copy(tmp_path, tmp_path / "share", name, **kw)
        made.append(copy)
        return copy

    yield _make
    for copy in made:
        copy.conn.close()


def _without_reading(copy: Copy, monkeypatch: pytest.MonkeyPatch) -> None:
    """One sync that sends without having read the others."""
    monkeypatch.setattr(copy.engine.share, "peers", lambda: [])
    copy.sync()
    monkeypatch.undo()


def test_an_edit_on_each_side_reaches_the_other(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Paint the fence", due="2030-01-02")
    settle(a, b)
    assert b.get("Paint the fence")["due"] == "2030-01-02"
    b.edit("Paint the fence", priority="high")
    settle(b, a)
    assert a.get("Paint the fence")["priority"] == "high"
    same(a, b)


def test_a_change_is_logged_under_whoever_made_it(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Report")
    settle(a, b)
    a.edit("Report", priority="high")
    b.edit("Report", actor="Pat", due="2030-01-01")
    settle(a, b)
    logged = {(r["field"], r["actor"]) for r in repo.list_activity(b.conn, b.id_of("Report"))}
    assert ("priority", "Ana") in logged
    logged = {(r["field"], r["actor"]) for r in repo.list_activity(a.conn, a.id_of("Report"))}
    assert ("due", "Pat") in logged


def test_nothing_goes_back_and_forth(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Paint the fence")
    settle(a, b)
    assert (a.sync().sent, b.sync().sent, a.sync().applied, b.sync().applied) == (0, 0, 0, 0)


def test_subtasks_people_comments_and_links_travel(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    person = repo.create_person(a.conn, "Pat Plumber", email="pat@example.com")["id"]
    parent = a.make("Kitchen")
    child = a.make("Fix the tap", parent_id=parent, person_id=person)
    repo.add_comment(a.conn, child, "Bring the wrench")
    link = repo.add_link(a.conn, child, "https://example.com/tap", label="Tap")
    settle(a, b)
    got = b.get("Fix the tap")
    assert got["parent_id"] == b.id_of("Kitchen") and got["person"]["name"] == "Pat Plumber"
    comment = repo.list_comments(b.conn, got["id"])[0]
    assert (comment["body"], comment["author"], comment["origin"]) == ("Bring the wrench", "Ana", "sync")
    assert repo.list_links(b.conn, got["id"])[0]["label"] == "Tap"

    repo.update_comment(b.conn, got["id"], comment["id"], "Bring the big wrench")
    repo.remove_link(a.conn, child, link["id"])
    repo.update_person(b.conn, got["person"]["id"], name="Pat the Plumber")
    settle(b, a, b)
    assert repo.list_comments(a.conn, child)[0]["body"] == "Bring the big wrench"
    assert repo.list_links(b.conn, got["id"]) == []
    assert a.get("Fix the tap")["person"]["name"] == "Pat the Plumber"
    repo.delete_comment(a.conn, child, repo.list_comments(a.conn, child)[0]["id"])
    repo.delete_person(a.conn, person)
    settle(a, b)
    assert repo.list_comments(b.conn, got["id"]) == []
    assert b.get("Fix the tap")["person"] is None
    same(a, b)


def test_two_people_of_one_name_stay_two(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    settle(a, b)
    repo.create_person(a.conn, "Sam")
    repo.create_person(b.conn, "Sam")
    settle(a, b)
    assert [p["name"] for p in repo.list_people(a.conn)] == ["Sam", "Sam"]
    same(a, b)


def test_search_follows_a_change_from_elsewhere(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Report")
    settle(a, b)
    a.edit("Report", title="Chrysanthemum report")
    settle(a, b)
    found = b.conn.execute("SELECT rowid FROM tasks_fts WHERE tasks_fts MATCH 'chrysanthemum'").fetchall()
    assert [r["rowid"] for r in found] == [b.id_of("Chrysanthemum report")]


def test_a_moved_task_and_a_closed_one_travel(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    a.make("Tap")
    settle(a, b)
    a.edit("Tap", parent_id=a.id_of("Kitchen"), status="done")
    settle(a, b)
    assert b.get("Tap")["parent_id"] == b.id_of("Kitchen")
    assert b.get("Tap")["done_at"] == a.get("Tap")["done_at"]
    b.edit("Tap", parent_id=None)
    settle(b, a)
    assert a.get("Tap")["parent_id"] is None
    same(a, b)


def test_the_rules_of_an_edit_do_not_run_a_second_time(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Report", due="2030-01-05")
    settle(a, b)
    a.edit("Report", starts="2030-01-10")  # moves the due to the 10th in this copy
    b.edit("Report", due="2030-01-07")  # and this one, set later, must not be moved again
    settle(a, b)
    for copy in (a, b):
        assert (copy.get("Report")["starts"], copy.get("Report")["due"]) == ("2030-01-10", "2030-01-07")
    same(a, b)


def test_a_write_from_outside_the_app_travels(make: Callable[..., Copy]) -> None:
    """The CLI writes the database directly while no sync runs: the triggers see it all the same."""
    from src.core.db import connect

    a, b = make("Ana"), make("Ben")
    a.make("Report")
    settle(a, b)
    other = connect(a.db)
    other.execute("UPDATE tasks SET priority = 'high'")
    other.commit()
    other.close()
    settle(a, b)
    assert b.get("Report")["priority"] == "high"


def test_different_fields_of_one_task_merge(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Report")
    settle(a, b)
    a.edit("Report", due="2030-02-01")
    b.edit("Report", priority="low")
    settle(a, b)
    same(a, b)
    assert (a.get("Report")["due"], a.get("Report")["priority"]) == ("2030-02-01", "low")
    assert a.conflicts() == [] and b.conflicts() == []


def test_the_same_edit_on_both_sides_is_no_conflict(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Report")
    settle(a, b)
    a.edit("Report", priority="high")
    b.edit("Report", priority="high")
    settle(a, b)
    assert a.conflicts() == [] and b.conflicts() == []
    same(a, b)


@pytest.mark.parametrize(("choice", "ends"), [("mine", "low"), ("theirs", "high")])
def test_a_conflict_is_listed_on_the_copy_with_the_unsent_change(
    make: Callable[..., Copy], choice: str, ends: str,
) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    a.make("Report")
    settle(a, b, c)
    a.edit("Report", priority="high")
    a.sync()
    b.edit("Report", priority="low")
    settle(b, c, a, b)
    # Every copy already agrees: the later edit won everywhere, and the list only says so.
    assert [x.get("Report")["priority"] for x in (a, b, c)] == ["low", "low", "low"]
    listed = b.conflicts()
    assert [(x["title"], x["field"], x["mine"], x["theirs"], x["peer"]) for x in listed] == [
        ("Report", "priority", "low", "high", "ana")
    ]
    b.choose(choice)
    settle(b, a, c)
    assert [x.get("Report")["priority"] for x in (a, b, c)] == [ends, ends, ends]
    assert b.conflicts() == []
    same(a, b, c)


def test_a_value_already_sent_that_lost_is_listed_where_it_was_set(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Report")
    settle(a, b)
    a.edit("Report", priority="high")
    b.edit("Report", priority="low")
    _without_reading(a, monkeypatch)
    _without_reading(b, monkeypatch)
    settle(a, b)
    same(a, b)
    assert [(x["mine"], x["theirs"]) for x in a.conflicts()] == [("high", "low")]
    a.choose("mine")
    settle(a, b)
    assert b.get("Report")["priority"] == "high"


def test_a_third_copy_agrees_whatever_order_it_reads_in(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b, c, d = make("Ana"), make("Ben"), make("Cat"), make("Dan")
    a.make("Report")
    settle(a, b, c, d)
    b.edit("Report", priority="low")
    a.edit("Report", priority="high")
    _without_reading(b, monkeypatch)
    _without_reading(a, monkeypatch)
    real = d.engine.share.peers
    monkeypatch.setattr(d.engine.share, "peers", lambda: list(reversed(real())))
    settle(c, d, a, b)
    same(a, b, c, d)
    assert d.get("Report")["priority"] == "high"


def test_a_deletion_travels_with_its_subtree(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    parent = a.make("Kitchen")
    child = a.make("Tap", parent_id=parent)
    repo.add_comment(a.conn, child, "Bring the wrench")
    settle(a, b)
    repo.delete_task(a.conn, parent)
    settle(a, b)
    assert b.titles() == [] and b.conflicts() == []
    same(a, b)


@pytest.mark.parametrize("edit", ["field", "comment", "subtask"])
def test_a_deletion_loses_to_a_change_its_author_had_not_read(make: Callable[..., Copy], edit: str) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    a.make("Kitchen")
    settle(a, b, c)
    repo.delete_task(a.conn, a.id_of("Kitchen"))
    a.sync()
    if edit == "field":
        b.edit("Kitchen", priority="high")
    elif edit == "comment":
        repo.add_comment(b.conn, b.id_of("Kitchen"), "Still needed")
    else:
        b.make("Tap", parent_id=b.id_of("Kitchen"))
    settle(b, c, a)
    for copy in (a, b, c):
        assert "Kitchen" in copy.titles()
    assert [x["kind"] for x in b.conflicts()] == ["delete"]
    same(a, b, c)


def test_a_restored_task_gets_back_what_never_travels(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    task = a.make("Fix it")
    a.make("Blocker")
    repo.add_blocker(a.conn, task, a.id_of("Blocker"))
    repo.set_issue_ref(a.conn, task, provider="github", repo="someone/thing", number=4)
    settle(a, b)
    before = len(repo.list_activity(a.conn, task))
    b.edit("Fix it", priority="high")
    b.sync()
    repo.delete_task(a.conn, task)
    settle(a, b)
    got = a.get("Fix it")
    assert (got["type"], got["priority"], got["issue_ref"]["number"]) == ("coding", "high", 4)
    assert [x["title"] for x in got["blocked_by"]] == ["Blocker"]
    assert len(repo.list_activity(a.conn, got["id"])) >= before


def test_an_edit_sent_before_the_deletion_arrives_still_wins(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    task = a.make("Kitchen")
    repo.add_comment(a.conn, task, "Ask about tiles")
    settle(a, b, c)
    repo.delete_task(a.conn, task)
    b.edit("Kitchen", priority="high")
    _without_reading(a, monkeypatch)
    _without_reading(b, monkeypatch)
    settle(c, a, b, c)
    for copy in (a, b, c):
        assert copy.get("Kitchen")["priority"] == "high"
        assert [r["body"] for r in repo.list_comments(copy.conn, copy.id_of("Kitchen"))] == ["Ask about tiles"]
    same(a, b, c)
    flagged = a.conflicts()[0]
    assert (flagged["kind"], flagged["mine"], flagged["theirs"]) == ("delete", "deleted", "kept")
    a.choose("mine")
    settle(a, b, c)
    assert a.titles() == [] and b.titles() == [] and c.titles() == []


def test_a_loop_of_moves_is_cut_the_same_way_everywhere(make: Callable[..., Copy]) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    a.make("X")
    a.make("Y")
    settle(a, b, c)
    a.edit("X", parent_id=a.id_of("Y"))
    b.edit("Y", parent_id=b.id_of("X"))
    settle(a, b, c)
    same(a, b, c)
    assert a.get("X")["parent_id"] is None  # the older move
    assert a.get("Y")["parent_id"] == a.id_of("X")
    assert "cycle" in [x["kind"] for x in a.conflicts()]
    a.edit("Y", parent_id=None)  # the loop is gone, so the cut move applies again
    settle(a, b, c)
    same(a, b, c)
    assert c.get("X")["parent_id"] == c.id_of("Y")


def test_the_owner_travels_by_name(make: Callable[..., Copy]) -> None:
    a = make("Ana", people=[("ana", "Ana"), ("ben", "Ben")])
    b = make("Ben", people=[("benny", "Ben"), ("a", "Ana")])
    repo.set_members(["ana", "ben"])
    try:
        a.make("Hers")
        a.make("His", owner="ben")
        a.sync()
        repo.set_members(["benny", "a"])
        b.sync()
        assert (b.get("Hers")["owner"], b.get("His")["owner"]) == ("a", "benny")
        assert b.sync().sent == 0
    finally:
        repo.set_members(None)


def test_an_owner_unknown_here_is_kept_for_the_others(make: Callable[..., Copy]) -> None:
    a = make("Ana", people=[("ana", "Ana"), ("pat", "Pat")])
    b, c = make("Ben"), make("Cat", people=[("cat", "Cat"), ("p", "Pat")])
    repo.set_members(["ana", "pat"])
    try:
        a.make("Pat's", owner="pat")
        a.sync()
        repo.set_members(None)
        settle(b)
        b.edit("Pat's", priority="high")
        settle(b)
        c.sync()
        assert (c.get("Pat's")["owner"], c.get("Pat's")["priority"]) == ("p", "high")
    finally:
        repo.set_members(None)


def test_a_coding_task_stays_a_plain_one_elsewhere(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    task = a.make("Fix it")
    repo.set_issue_ref(a.conn, task, provider="github", repo="someone/thing", number=4)
    settle(a, b)
    assert b.get("Fix it")["type"] == "task"
    b.edit("Fix it", priority="high")
    settle(b, a)
    assert a.get("Fix it")["type"] == "coding" and a.get("Fix it")["priority"] == "high"
    assert b.conflicts() == []


def test_a_change_read_before_the_row_it_is_about_waits(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    for copy in (a, b, c):
        copy.sync()
    a.make("Report")
    a.sync()
    b.sync()
    b.edit("Report", priority="high")
    b.sync()
    real = c.engine.share.peers
    monkeypatch.setattr(c.engine.share, "peers", lambda: [p for p in real() if p != a.peer])
    c.sync()
    assert c.titles() == []
    monkeypatch.undo()
    c.sync()
    assert c.get("Report")["priority"] == "high"
    a.sync()
    same(a, b, c)


def test_a_late_joiner_keeps_its_own_tasks_and_gets_everyone_elses(make: Callable[..., Copy]) -> None:
    a = make("Ana")
    a.make("Kitchen")
    a.sync()
    b = make("Ben")
    mine = b.make("Ben had this already")
    b.sync()
    assert b.titles() == ["Ben had this already", "Kitchen"]
    assert b.get("Ben had this already")["id"] == mine
    settle(a, b)
    assert a.titles() == b.titles()
    same(a, b)


def test_copies_of_one_database_recognise_each_other(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a = make("Ana")
    task = a.make("Report", due="2030-01-01")
    repo.add_comment(a.conn, task, "First draft")
    (tmp_path / "ben").mkdir()
    a.conn.execute("VACUUM INTO ?", (str(tmp_path / "ben" / "tasks.db"),))
    b = make("Ben")
    b.edit("Report", due="2030-05-05")
    b.conn.execute("UPDATE tasks SET updated_at = '2031-01-01T00:00:00+00:00'")
    b.conn.commit()
    settle(a, b)
    assert a.titles() == b.titles() == ["Report"]
    assert len(repo.list_comments(b.conn, b.id_of("Report"))) == 1
    assert a.get("Report")["due"] == b.get("Report")["due"] == "2030-05-05"
    assert [(c["field"], c["mine"]) for c in a.conflicts()] == [("due", "2030-01-01")]
    same(a, b)


def test_edits_made_while_the_block_was_off_are_sent_when_it_is_on_again(make: Callable[..., Copy]) -> None:
    from src.team_sync import triggers

    a, b = make("Ana"), make("Ben")
    a.make("Report")
    a.make("Old")
    settle(a, b)
    triggers.remove(a.conn)
    a.conn.commit()
    a.edit("Report", priority="high")
    a.make("New")
    repo.delete_task(a.conn, a.id_of("Old"))
    assert a.conn.execute("SELECT COUNT(*) AS n FROM sync_dirty").fetchone()["n"] == 0
    settle(a, b)
    assert b.titles() == ["New", "Report"] and b.get("Report")["priority"] == "high"
    same(a, b)


def _random_step(rng: random.Random, copy: Copy, step: int) -> None:
    ids = [r["id"] for r in copy.conn.execute("SELECT id FROM tasks ORDER BY id")]
    roll = rng.random()
    if roll < 0.15 or not ids:
        copy.make(f"New {step}", parent_id=rng.choice(ids) if ids and rng.random() < 0.5 else None)
    elif roll < 0.5:
        repo.update_task(copy.conn, rng.choice(ids), **rng.choice([
            {"priority": rng.choice(["high", "low", "none"])}, {"due": f"2030-01-{step % 28 + 1:02d}"},
            {"status": rng.choice(["todo", "done", "standby"])}, {"title": f"Renamed {step}"},
        ]))
    elif roll < 0.6:
        try:
            repo.move(copy.conn, rng.choice(ids), rng.choice([None, *ids]))
        except repo.RepoError:
            pass  # a loop this copy can see
    elif roll < 0.68:
        repo.add_comment(copy.conn, rng.choice(ids), f"Comment {step}")
    elif roll < 0.75:
        repo.delete_task(copy.conn, rng.choice(ids))
    else:
        copy.sync()


@pytest.mark.parametrize("seed", range(10))
def test_random_edits_always_converge(make: Callable[..., Copy], seed: int) -> None:
    rng = random.Random(seed)
    copies = [make("Ana"), make("Ben"), make("Cat")]
    for n in range(4):
        copies[0].make(f"Task {n}")
    settle(*copies)
    for step in range(60):
        _random_step(rng, rng.choice(copies), step)
    settle(*copies)
    same(*copies)
    for copy in copies:
        for listed in copy.conflicts():
            try:
                copy.choose("mine" if listed["kind"] == "delete" else rng.choice(["mine", "theirs"]))
            except ChoiceRefused:
                copy.choose("leave")
    settle(*copies)
    same(*copies)
    assert [c.sync().sent for c in copies] == [0, 0, 0]
