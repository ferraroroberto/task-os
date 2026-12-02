"""Old batches leave the shared folder only when nobody can need them, and nothing is lost by it."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src import tasks_repo as repo
from src.clock import use_clock
from src.sharing.settings import TeamSyncConfig
from src.team_sync import housekeeping, snapshot
from src.team_sync.engine import Engine
from src.team_sync.share import Share
from tests.team_sync._copies import PEOPLE, Copy, batches, same, settle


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


def later(days: float = 40) -> AbstractContextManager[None]:
    """What is done in here is done that many days from now."""
    return use_clock(lambda: datetime.now().astimezone() + timedelta(days=days))


def _later(*copies: Copy, rounds: int = 3, days: float = 40) -> None:
    with later(days):
        settle(*copies, rounds=rounds)


def _date_files(share: Path, days: float) -> None:
    """Date every batch that many days from now."""
    then = time.time() + days * 86_400
    for file in share.rglob("*.jsonl"):
        os.utime(file, (then, then))


def _busy(copy: Copy, *others: Copy) -> None:
    """Several batches of one copy, each read by the others as it goes."""
    parent = copy.make("Kitchen")
    settle(copy, *others, rounds=2)
    child = copy.make("Tap", parent_id=parent)
    repo.add_comment(copy.conn, child, "Bring the wrench")
    settle(copy, *others, rounds=1)
    copy.make("Gone")
    settle(copy, *others, rounds=1)
    repo.delete_task(copy.conn, copy.id_of("Gone"))
    settle(copy, *others, rounds=1)
    copy.edit("Kitchen", priority="high", due="2030-01-01")
    settle(copy, *others, rounds=2)


def _heartbeat(share: Path, copy: Copy) -> Path:
    return share / "task-os-sync" / "peers" / f"{copy.peer}.json"


def _change(file: Path, **changes: Any) -> None:
    file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), **changes}), encoding="utf-8")


def _prune(copy: Copy) -> int:
    """One pass on its own, on the share exactly as it is."""
    with later():
        return housekeeping.prune(copy.engine.share, copy.conn, copy.peer, 30, lambda: False)


# ---- what is removed ---------------------------------------------------------------------


def test_batches_everyone_read_are_removed_once_old_and_held_by_a_snapshot(
    make: Callable[..., Copy], share: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    mine, theirs = batches(share, a), batches(share, b)
    assert len(mine) == 5
    size = sum(f.stat().st_size for f in mine)
    with caplog.at_level(logging.INFO, logger="src.team_sync.housekeeping"):
        _later(a, rounds=1)
    assert batches(share, a) == []
    assert batches(share, b) == theirs, "another copy's files are never touched"
    assert f"removed old batches 1 to 5 of {a.peer}" in caplog.text and f"5 files, {size} bytes" in caplog.text


def test_the_copies_go_on_after_a_prune_and_nothing_removed_is_written_again(
    make: Callable[..., Copy], share: Path,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    _later(a, b)
    assert batches(share, a) == batches(share, b) == []
    a.engine = Engine(a.db, str(share), "Ana", PEOPLE)  # the app starts again and checks what it sent
    a.edit("Kitchen", next_action="Call the plumber")
    b.make("Garden")
    settle(a, b)
    assert [f.name for f in batches(share, a)] == ["00000006.jsonl"]
    assert b.get("Kitchen")["next_action"] == "Call the plumber" and "Garden" in a.titles()
    same(a, b)


def test_one_pass_removes_a_limited_number_from_the_oldest(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(housekeeping, "MOST", 2)
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    _later(a, rounds=1)
    assert [f.name for f in batches(share, a)] == [f"0000000{n}.jsonl" for n in (3, 4, 5)]


def test_a_copy_alone_on_the_share_prunes_and_a_joiner_gets_everything(
    make: Callable[..., Copy], share: Path,
) -> None:
    a = make("Ana")
    _busy(a)
    _later(a)
    assert batches(share, a) == []
    b = make("Ben")
    settle(b, a)
    assert b.titles() == ["Kitchen", "Tap"]
    same(a, b)


# ---- what is kept ------------------------------------------------------------------------


def test_a_batch_a_copy_has_not_read_is_kept(make: Callable[..., Copy], share: Path) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    _busy(a, b, c)
    a.edit("Kitchen", priority="low")
    settle(a, b)  # Cat is offline from here
    a.edit("Kitchen", priority="medium")
    settle(a, b)
    _later(a, b)
    assert [f.name for f in batches(share, a)] == ["00000006.jsonl", "00000007.jsonl"]
    assert c.sync().problem == ""
    settle(a, b, c)
    assert c.get("Kitchen")["priority"] == "medium"
    same(a, b, c)
    _later(a)
    assert batches(share, a) == [], "read by everyone now"


@pytest.mark.parametrize("said", [{}, {"read": None}, {"read": {}}, {"read": []}, {"read": "all"}])
def test_a_heartbeat_that_does_not_say_what_it_read_keeps_everything(
    make: Callable[..., Copy], share: Path, said: dict[str, Any],
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    beat = _heartbeat(share, b)
    body = {k: v for k, v in json.loads(beat.read_text(encoding="utf-8")).items() if k != "read"}
    beat.write_text(json.dumps({**body, **said}), encoding="utf-8")
    assert _prune(a) == 0
    assert len(batches(share, a)) == 5


def test_a_copy_missing_from_a_stale_listing_still_counts(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    a.edit("Kitchen", priority="low")
    b.make("Garden")
    b.sync()
    a.sync()
    a.edit("Kitchen", priority="medium")
    a.sync()
    _change(_heartbeat(share, b), read={a.peer: 1})
    monkeypatch.setattr(Share, "peers", lambda self: [a.peer])
    assert _prune(a) == 1
    assert len(batches(share, a)) == 6


def test_a_listing_without_this_copy_is_not_trusted(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = make("Ana")
    _busy(a)
    monkeypatch.setattr(Share, "peers", lambda self: [])
    with pytest.raises(housekeeping.NotConfirmed):
        _prune(a)
    assert len(batches(share, a)) == 5


def test_a_batch_no_snapshot_holds_is_kept(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    monkeypatch.setattr("src.team_sync.engine.SNAPSHOT_EVENTS", 500)
    a.edit("Kitchen", priority="low")
    settle(a, b)
    _later(a, b)
    assert [f.name for f in batches(share, a)] == ["00000006.jsonl"]


@pytest.mark.parametrize("broken", ["gone", "torn", "unnamed"])
def test_nothing_is_removed_while_the_snapshot_cannot_be_confirmed(
    make: Callable[..., Copy], share: Path, broken: str,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    if broken == "unnamed":
        _change(_heartbeat(share, a), snapshot=None)
        assert _prune(a) == 0
    else:
        for file in (share / "task-os-sync" / "snapshots").glob(f"{a.peer}-*.db"):
            if broken == "gone":
                file.unlink()
            else:
                file.write_bytes(file.read_bytes()[:-100])
        with later():
            report = a.sync()
        assert report.problem == "" and a.engine.counted is None, "the sync went on; the count is not known"
    assert len(batches(share, a)) == 5


def test_a_recent_batch_is_kept(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    _later(a, b, days=29)
    assert len(batches(share, a)) == 5
    _date_files(share, 20)
    _later(a, b)
    assert len(batches(share, a)) == 5, "the changes are old, the files are not"


def test_a_batch_whose_changes_are_recent_is_kept_whatever_its_file_says(
    make: Callable[..., Copy], share: Path,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    _date_files(share, -40)
    settle(a, b)
    assert len(batches(share, a)) == 5


def test_the_days_kept_come_from_the_settings(make: Callable[..., Copy], share: Path) -> None:
    assert TeamSyncConfig().keep_days == 30
    assert TeamSyncConfig.from_raw({"keep_days": 0}).keep_days == 7
    assert TeamSyncConfig.from_raw({"keep_days": "all"}).keep_days == 30
    assert TeamSyncConfig.from_raw(TeamSyncConfig(keep_days=90).to_raw()).keep_days == 90
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    a.engine = Engine(a.db, str(share), "Ana", PEOPLE, keep_days=90)
    _later(a)
    assert len(batches(share, a)) == 5


def test_a_batch_the_heartbeat_does_not_name_is_kept(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    _change(_heartbeat(share, a), batch=3)
    assert _prune(a) == 3


def test_a_torn_batch_is_left_alone(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    torn = batches(share, a)[1]
    torn.write_bytes(torn.read_bytes()[:-5])
    assert _prune(a) == 1
    assert torn.exists()


def test_nothing_more_is_removed_once_the_block_is_switched_off(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    with later():
        assert housekeeping.prune(a.engine.share, a.conn, a.peer, 30, lambda: True) == 0
    assert len(batches(share, a)) == 5


def test_a_batch_the_share_refuses_to_remove_is_tried_again(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    _busy(a, b)
    real = Share.drop_batch

    def refuse(self: Share, peer: str, number: int) -> None:
        if number == 3:
            raise PermissionError(13, "in use")
        real(self, peer, number)

    monkeypatch.setattr(Share, "drop_batch", refuse)
    with later():
        assert a.sync().problem == ""
    assert [f.name for f in batches(share, a)] == [f"0000000{n}.jsonl" for n in (3, 4, 5)]
    monkeypatch.setattr(Share, "drop_batch", real)
    _later(a)
    assert batches(share, a) == []


# ---- nothing is lost ---------------------------------------------------------------------


def test_three_copies_one_offline_during_the_prune_and_one_joining_after_it(
    make: Callable[..., Copy], share: Path,
) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    _busy(a, b, c)
    c.edit("Tap", next_action="Cat's own edit, never sent")  # Cat is offline from here
    c.make("Only Cat has this")
    a.edit("Kitchen", priority="low")
    b.edit("Tap", due="2030-02-02")
    a.make("Made while Cat was away")
    settle(a, b)
    repo.delete_task(b.conn, b.id_of("Made while Cat was away"))
    settle(a, b)
    _later(a, b)
    assert [f.name for f in batches(share, a)] == ["00000006.jsonl"], "Cat has not read this one"
    d = make("Dan")
    assert d.sync().problem == ""
    same(a, b, d)
    assert c.sync().problem == ""
    assert c.get("Kitchen")["priority"] == "low" and c.get("Tap")["due"] == "2030-02-02"
    assert c.get("Tap")["next_action"] == "Cat's own edit, never sent"
    settle(a, b, c, d)
    assert d.titles() == ["Kitchen", "Only Cat has this", "Tap"]
    same(a, b, c, d)


def test_a_copy_that_comes_back_to_pruned_batches_starts_from_the_snapshot(
    tmp_path: Path, make: Callable[..., Copy], share: Path,
) -> None:
    """Cat's database is an older one, put back after everything past it was pruned."""
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    a.make("Kitchen")
    settle(a, b, c)
    older = tmp_path / "older.db"
    c.conn.execute("VACUUM INTO ?", (str(older),))
    c.edit("Kitchen", next_action="Sent before the disk failed")
    settle(c, a, b)
    _busy(a, b, c)
    settle(a, b, c)
    c.conn.close()
    for suffix in ("", "-wal", "-shm"):
        Path(f"{c.db}{suffix}").unlink(missing_ok=True)
    _later(a, b)
    assert batches(share, a) == []
    older.replace(c.db)
    c = make("Cat")
    c.make("Made on the older database")
    assert c.sync().problem == ""
    settle(a, b, c)
    assert c.get("Kitchen")["next_action"] == "Sent before the disk failed"
    assert a.titles().count("Made on the older database") == 1
    same(a, b, c)


def test_an_older_database_whose_heartbeat_is_gone_never_reuses_a_pruned_number(
    tmp_path: Path, make: Callable[..., Copy], share: Path,
) -> None:
    """The others skip a batch number they read before, so a change under it would never arrive."""
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    settle(a, b)
    older = tmp_path / "older.db"
    a.conn.execute("VACUUM INTO ?", (str(older),))
    _busy(a, b)
    _later(a, b)
    assert batches(share, a) == []
    was = a.peer
    _heartbeat(share, a).unlink()
    a.conn.close()
    for suffix in ("", "-wal", "-shm"):
        Path(f"{a.db}{suffix}").unlink(missing_ok=True)
    older.replace(a.db)
    a = make("Ana")
    a.make("Made on the older database")
    settle(a, b)
    assert a.peer != was
    assert "Made on the older database" in b.titles()


# ---- what Settings is told ----------------------------------------------------------------


def test_the_folder_is_counted_and_the_others_are_listed(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    assert a.engine.counted is None and a.engine.others is None
    _busy(a, b)
    (share / "task-os-sync" / "queue" / a.peer / "00000" / "notes.txt").write_text("not a batch")
    b.make("Garden")
    settle(b, a)
    found = housekeeping.count(a.engine.share)
    files = [f for f in (share / "task-os-sync").rglob("*") if f.is_file() and f.name not in ("share.json", "notes.txt")]
    assert found.batches == len(batches(share, a)) + len(batches(share, b))
    assert found.size == sum(f.stat().st_size for f in files)
    oldest = min(f.stat().st_mtime for f in files if f.suffix == ".jsonl")
    assert found.oldest and abs(datetime.fromisoformat(found.oldest).timestamp() - oldest) < 1
    seen = json.loads(_heartbeat(share, b).read_text("utf-8"))["seen"]
    assert a.engine.others == [{"peer": b.peer, "name": "Ben", "seen": seen, "retired": False}]
    assert snapshot.offer_of(a.peer, a.engine.share.read_peer(a.peer)) is not None


def test_the_folder_is_not_listed_on_every_check(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.team_sync.engine.TIDY_SECONDS", 600)
    a = make("Ana")
    asked: list[int] = []
    real = Share.batch_files
    monkeypatch.setattr(Share, "batch_files", lambda self, peer: (asked.append(1), real(self, peer))[1])
    a.sync()
    first = len(asked)
    a.sync()
    assert first and len(asked) == first
