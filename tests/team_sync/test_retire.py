"""A copy gone for good is retired so old batches can go, and one that comes back counts again and loses nothing."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from src import tasks_repo as repo
from src.team_sync import retire, store
from tests.team_sync._copies import Copy, batches, same, settle
from tests.team_sync.test_housekeeping import _busy, _heartbeat, _later, later


@pytest.fixture(autouse=True)
def every_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every cycle tidies and publishes a snapshot, and a share that refuses is not waited for."""
    monkeypatch.setattr("src.team_sync.engine.TIDY_SECONDS", 0)
    monkeypatch.setattr("src.team_sync.engine.SNAPSHOT_EVENTS", 1)
    monkeypatch.setattr("src.team_sync.share.WAIT_SECONDS", 0.01)


@pytest.fixture
def share(tmp_path: Path) -> Path:
    return tmp_path / "share"


@pytest.fixture
def make(tmp_path: Path, share: Path) -> Iterator[Callable[..., Copy]]:
    made: list[Copy] = []

    def _make(name: str) -> Copy:
        made.append(Copy(tmp_path, share, name))
        return made[-1]

    yield _make
    for copy in made:
        copy.conn.close()


def _mark(share: Path, copy: Copy) -> str:
    return retire.mark(json.loads(_heartbeat(share, copy).read_text(encoding="utf-8")))


def _gone_for_good(make: Callable[..., Copy], share: Path) -> tuple[Copy, Copy, Copy]:
    """Ana and Ben go on; Cat stops syncing, holding an edit it never sent."""
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    _busy(a, b, c)
    c.edit("Tap", next_action="Cat's own edit, never sent")
    a.edit("Kitchen", priority="low")
    b.make("Made by Ben while Cat was away")
    settle(a, b)
    return a, b, c


def test_a_retired_copy_stops_holding_back_old_batches_on_every_copy(
    make: Callable[..., Copy], share: Path,
) -> None:
    a, b, c = _gone_for_good(make, share)
    _later(a, b)
    assert batches(share, a) and batches(share, b), "Cat has not read these"
    retire.retire(a.conn, c.peer, _mark(share, c))
    _later(a, b)
    assert batches(share, a) == [], "Ana retired Cat"
    assert batches(share, b) == [], "Ben reads the retirement in Ana's heartbeat"
    assert json.loads(_heartbeat(share, a).read_text(encoding="utf-8"))["retired"] == {c.peer: _mark(share, c)}
    assert [(o["name"], o["retired"]) for o in a.engine.others or []] == [("Ben", False), ("Cat", True)]


def test_a_copy_cannot_retire_itself(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    settle(a, b)
    with pytest.raises(retire.OwnCopy):
        retire.retire(a.conn, a.peer, _mark(share, a))
    assert retire.own(a.conn) == {}


def test_a_retired_copy_that_comes_back_syncs_again_and_loses_nothing(
    make: Callable[..., Copy], share: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    a, b, c = _gone_for_good(make, share)
    retire.retire(a.conn, c.peer, _mark(share, c))
    _later(a, b)
    assert batches(share, a) == []
    with caplog.at_level(logging.INFO, logger="src.team_sync.retire"):
        with later():
            assert c.sync().problem == ""
            settle(a, b, c)
    assert f"Cat ({c.peer}) synced again after it was retired" in caplog.text
    assert retire.own(a.conn) == {} and "retired" not in json.loads(_heartbeat(share, a).read_text(encoding="utf-8"))
    assert c.get("Kitchen")["priority"] == "low" and "Made by Ben while Cat was away" in c.titles()
    assert a.get("Tap")["next_action"] == "Cat's own edit, never sent"
    same(a, b, c)
    assert not any(o["retired"] for o in a.engine.others or [])

    # It counts again: what it has not read stays until it reads it.
    with later():
        settle(a, b, c)
    a.edit("Kitchen", priority="medium")
    settle(a, b)
    _later(a, b, days=80)
    assert batches(share, a), "Cat counts again and has not read this one"


def test_a_retirement_holds_only_while_the_copy_has_not_synced_since(make: Callable[..., Copy], share: Path) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    settle(a, b, c)
    beats = {p.peer: json.loads(_heartbeat(share, p).read_text(encoding="utf-8")) for p in (a, b, c)}
    then = retire.mark(beats[c.peer])
    assert retire.standing(beats, {c.peer: then}) == {c.peer}
    assert retire.standing({**beats, b.peer: {**beats[b.peer], "retired": {c.peer: then}}}, {}) == {c.peer}
    assert retire.standing(beats, {c.peer: retire.mark({**beats[c.peer], "seen": "an earlier time"})}) == set(), "synced since: counts again"
    missing = {**beats, c.peer: None}
    with store.write(a.conn) as tx:
        store.set_meta(tx, retire.KEY, store.dumps({c.peer: then}))
    retire.readmit(a.conn, missing)
    assert retire.own(a.conn) == {c.peer: then}, "a heartbeat that is missing is not a copy back"
    repo.create_task(c.conn, "Cat is back")
    with later():
        c.sync()
        a.sync()
    assert retire.own(a.conn) == {}

