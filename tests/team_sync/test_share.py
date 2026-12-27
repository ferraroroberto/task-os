"""Team sync on a share that misbehaves: lost, torn and late files, crashes, an unreachable or slow folder."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from src import tasks_repo as repo
from src.core.db import connect
from src.runtime import files as runtime_files
from src.settings.config import AppConfig
from src.settings.features import TEAM_SYNC
from src.sharing.settings import TeamSyncConfig
from src.team_sync import merge, store
from src.team_sync.capture import capture
from src.team_sync.engine import Engine
from src.team_sync.events import NewerVersion, parse_line
from src.team_sync.service import CONNECTED, UNKNOWN, UNREACHABLE, TeamSyncService
from src.team_sync.share import NotConfirmed, Share
from tests.team_sync._copies import PEOPLE, Copy, batches, same, settle


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.team_sync.share.WAIT_SECONDS", 0.01)


@pytest.fixture
def share(tmp_path: Path) -> Path:
    return tmp_path / "share"


@pytest.fixture
def make(tmp_path: Path, share: Path) -> Iterator[Callable[..., Copy]]:
    made: list[Copy] = []

    def _make(name: str, **kw: Any) -> Copy:
        copy = Copy(tmp_path, share, name, **kw)
        made.append(copy)
        return copy

    yield _make
    for copy in made:
        copy.conn.close()


def _restart(copy: Copy) -> None:
    """The app starts again: a fresh engine on the same database."""
    copy.engine = Engine(copy.db, copy.engine.folder, copy.engine.name, PEOPLE)


def _snapshots(share: Path) -> list[Path]:
    return sorted((share / "task-os-sync" / "snapshots").glob("*.db"))


def _drop_snapshots(share: Path) -> None:
    """Leave only the queues to read, for a test of what reading them does."""
    for file in _snapshots(share):
        file.unlink()


def _wait(check: Callable[[], bool], seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


# ---- what is on the share ---------------------------------------------------------------


def test_a_batch_never_changes_once_written(make: Callable[..., Copy], share: Path) -> None:
    a = make("Ana")
    a.make("Kitchen")
    a.sync()
    first = {f: f.read_bytes() for f in batches(share, a)}
    a.edit("Kitchen", priority="high")
    a.sync()
    assert {f: f.read_bytes() for f in first} == first
    assert len(batches(share, a)) == len(first) + 1
    assert not list(share.rglob("*.tmp"))


def test_each_copy_writes_only_its_own_files(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    b.make("Garden")
    settle(a, b)
    before = {f: f.read_bytes() for f in batches(share, a) + [share / "task-os-sync" / "peers" / f"{a.peer}.json"]}
    b.edit("Kitchen", priority="high")
    settle(b, rounds=3)
    assert {f: f.read_bytes() for f in before} == before


def test_only_what_is_shared_leaves_this_copy(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    for copy in (a, b):
        copy.conn.execute(
            "INSERT INTO time_entries(person, category_id, day, minutes, note, created_at, updated_at)"
            " VALUES ('me', 1, '2030-01-01', 30, 'private note', 'x', 'x')"
        )
        copy.conn.execute("INSERT INTO settings(key, value) VALUES ('mine', 'private setting')")
        copy.conn.commit()
    settle(a, b)
    written = b"".join(f.read_bytes() for f in share.rglob("*") if f.is_file())
    assert b"private" not in written and b"Kitchen" in written
    assert b.conn.execute("SELECT COUNT(*) AS n FROM time_entries").fetchone()["n"] == 1
    assert list(b.engine.work_dir.glob("tasks-before-*.db")), "the database is copied before the first merge"


# ---- torn, late and lost files ----------------------------------------------------------


def test_a_torn_batch_is_never_half_applied_and_read_once_whole(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    settle(a, b)
    a.edit("Kitchen", priority="high")
    a.edit("Kitchen", due="2030-01-01")
    a.sync()
    batch = batches(share, a)[-1]
    whole = batch.read_bytes()
    for cut in (25, len(whole) // 2, len(whole) - 3):
        batch.write_bytes(whole[:-cut])
        assert b.sync().problem
        assert (b.get("Kitchen")["priority"], b.get("Kitchen")["due"]) == ("none", None)
    batch.write_bytes(whole)
    assert b.sync().problem == ""
    assert (b.get("Kitchen")["priority"], b.get("Kitchen")["due"]) == ("high", "2030-01-01")
    same(a, b)


def test_a_batch_that_has_not_arrived_is_unknown_not_fine(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    a.sync()
    _drop_snapshots(share)
    batch = batches(share, a)[-1]
    hidden = batch.rename(batch.with_suffix(".late"))
    assert b.sync().problem
    assert b.titles() == []
    hidden.rename(batch)
    assert b.sync().problem == ""
    assert b.titles() == ["Kitchen"]


@pytest.mark.parametrize("damage", ["gone", "torn"])
def test_a_batch_the_share_lost_is_written_again(make: Callable[..., Copy], share: Path, damage: str) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    a.sync()
    batch = batches(share, a)[-1]
    whole = batch.read_bytes()
    if damage == "gone":
        batch.unlink()
    else:
        batch.write_bytes(whole[:-10])
    _restart(a)
    a.sync()
    assert batch.read_bytes() == whole
    b.sync()
    assert b.titles() == ["Kitchen"]


def test_a_write_that_cannot_be_read_back_is_not_sent(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = make("Ana")
    a.sync()
    a.make("Kitchen")
    monkeypatch.setattr(Share, "read_batch", lambda *_: None)
    with pytest.raises(NotConfirmed):
        a.sync()
    monkeypatch.undo()
    assert a.unsent() == 1
    a.sync()
    assert a.unsent() == 0


def test_a_crash_after_the_write_sends_nothing_twice(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    settle(a, b)
    a.make("Kitchen")
    real = store.set_meta

    def crash(conn: sqlite3.Connection, key: str, value: Any) -> None:
        if key == "batch":
            raise RuntimeError("killed")
        real(conn, key, value)

    monkeypatch.setattr(store, "set_meta", crash)
    with pytest.raises(RuntimeError):
        a.sync()
    monkeypatch.undo()
    assert a.unsent() == 1 and len(batches(share, a)) == 1
    a.make("Garden")
    peer = a.peer
    settle(a, b)
    assert a.peer == peer and b.titles() == ["Garden", "Kitchen"]
    same(a, b)


def test_a_crash_while_merging_loses_and_doubles_nothing(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    a.make("Garden")
    a.sync()
    _drop_snapshots(share)
    real, calls = merge.Merger.event, []

    def crash(self: merge.Merger, event: Any) -> None:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("killed")
        real(self, event)

    monkeypatch.setattr(merge.Merger, "event", crash)
    with pytest.raises(RuntimeError):
        b.sync()
    monkeypatch.undo()
    assert b.titles() == []
    b.sync()
    assert b.titles() == ["Garden", "Kitchen"]
    same(a, b)


def test_a_crash_before_the_rows_are_made_makes_them_next_time(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    a.sync()

    def crash(_self: object) -> None:
        raise RuntimeError("killed")

    monkeypatch.setattr("src.team_sync.materialise.Materialiser.run", crash)
    with pytest.raises(RuntimeError):
        b.sync()
    monkeypatch.undo()
    assert b.titles() == []
    b.sync()
    assert b.titles() == ["Kitchen"]


def test_a_rename_refused_for_a_moment_is_tried_again(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make("Ana"), make("Ben")
    settle(a, b)
    a.make("Kitchen")
    import os

    real, refused = os.rename, []

    def busy(source: Any, target: Any) -> None:
        if len(refused) < 2:
            refused.append(1)
            raise PermissionError(13, "another reader has it open")
        real(source, target)

    monkeypatch.setattr(os, "rename", busy)
    a.sync()
    assert len(refused) == 2
    b.sync()
    assert b.titles() == ["Kitchen"]


def test_a_change_from_a_newer_version_stops_that_queue(make: Callable[..., Copy], share: Path) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    a.sync()
    _drop_snapshots(share)
    batch = batches(share, a)[-1]
    lines = batch.read_text(encoding="utf-8").splitlines()
    newer = json.dumps({**json.loads(lines[1]), "v": 99})
    batch.write_text("\n".join([lines[0], newer, *lines[2:]]) + "\n", encoding="utf-8", newline="\n")
    assert "newer version" in b.sync().problem
    with pytest.raises(NewerVersion):
        parse_line('{"v": 3}')


# ---- databases and folders that change under it -----------------------------------------


def test_an_offline_copy_catches_up_without_losing_its_own_edits(make: Callable[..., Copy]) -> None:
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    a.make("Kitchen")
    settle(a, b, c)
    c.edit("Kitchen", next_action="Call the plumber")
    c.make("Only Cat has this")
    a.edit("Kitchen", priority="high")
    b.make("Garden")
    settle(a, b)
    c.sync()
    assert c.titles() == ["Garden", "Kitchen", "Only Cat has this"]
    assert (c.get("Kitchen")["priority"], c.get("Kitchen")["next_action"]) == ("high", "Call the plumber")
    settle(a, b, c)
    same(a, b, c)
    assert [x.conflicts() for x in (a, b, c)] == [[], [], []]


def test_a_database_restored_from_a_backup_goes_on_as_a_new_copy(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    settle(a, b)
    backup = tmp_path / "backup.db"
    a.conn.execute("VACUUM INTO ?", (str(backup),))
    a.edit("Kitchen", priority="high")
    settle(a, b)
    old_peer = a.peer
    a.conn.close()
    for suffix in ("", "-wal", "-shm"):
        Path(f"{a.db}{suffix}").unlink(missing_ok=True)
    backup.replace(a.db)
    a = make("Ana")
    assert a.get("Kitchen")["priority"] == "none"
    settle(a, b)
    assert a.peer != old_peer
    assert a.get("Kitchen")["priority"] == "high"
    a.edit("Kitchen", due="2030-01-01")
    settle(a, b)
    assert b.get("Kitchen")["due"] == "2030-01-01"
    same(a, b)


def test_one_database_copied_to_two_machines_never_writes_as_one(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    settle(a, b)
    (tmp_path / "twin").mkdir()
    a.conn.execute("VACUUM INTO ?", (str(tmp_path / "twin" / "tasks.db"),))
    twin = make("Twin")
    a.make("Made in A")
    twin.make("Made in the twin")
    settle(twin, a, b)
    assert a.peer != twin.peer
    assert a.titles() == twin.titles() == b.titles() == ["Kitchen", "Made in A", "Made in the twin"]
    same(a, b, twin)


def test_a_wiped_share_is_never_mistaken_for_a_new_one(make: Callable[..., Copy], share: Path) -> None:
    a = make("Ana")
    a.make("Kitchen")
    a.sync()
    (share / "task-os-sync").rename(share / "moved")
    with pytest.raises(OSError):
        a.sync()
    assert not (share / "task-os-sync").exists()


def test_another_folder_is_joined_afresh(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Kitchen")
    settle(a, b)
    (tmp_path / "other").mkdir()
    for copy in (a, b):
        copy.engine = Engine(copy.db, str(tmp_path / "other"), copy.engine.name, PEOPLE)
    b.edit("Kitchen", priority="high")
    settle(b, a)
    assert a.titles() == b.titles() == ["Kitchen"]
    same(a, b)


# ---- snapshots ---------------------------------------------------------------------------


def _lose_queue(share: Path, copy: Copy) -> None:
    for batch in batches(share, copy):
        batch.unlink()


def test_a_joiner_starts_from_a_snapshot_when_the_batches_are_gone(make: Callable[..., Copy], share: Path) -> None:
    a = make("Ana")
    parent = a.make("Kitchen")
    child = a.make("Tap", parent_id=parent)
    repo.add_comment(a.conn, child, "Bring the wrench")
    a.make("Gone")
    a.sync()
    repo.delete_task(a.conn, a.id_of("Gone"))
    a.sync()
    a.conn.execute("UPDATE sync_meta SET value = '-1000' WHERE key = 'snapshot_at'")
    a.conn.commit()
    a.sync()
    _lose_queue(share, a)
    a.engine._checked = True
    b = make("Ben")
    mine = b.make("Ben had this already")
    assert b.sync().problem == ""
    assert b.titles() == ["Ben had this already", "Kitchen", "Tap"]
    assert b.get("Ben had this already")["id"] == mine
    assert b.get("Tap")["parent_id"] == b.id_of("Kitchen")
    assert len(repo.list_comments(b.conn, b.id_of("Tap"))) == 1
    settle(b, a)
    same(a, b)


def test_a_long_offline_copy_catches_up_from_a_snapshot_and_keeps_its_edits(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.team_sync.engine.SNAPSHOT_EVENTS", 1)
    a, b, c = make("Ana"), make("Ben"), make("Cat")
    a.make("Kitchen")
    settle(a, b, c)
    c.edit("Kitchen", next_action="Call the plumber")
    c.make("Only Cat has this")
    a.edit("Kitchen", priority="high")
    b.make("Garden")
    settle(a, b)
    for copy in (a, b):
        _lose_queue(share, copy)
    assert c.sync().problem == ""
    assert c.titles() == ["Garden", "Kitchen", "Only Cat has this"]
    assert (c.get("Kitchen")["priority"], c.get("Kitchen")["next_action"]) == ("high", "Call the plumber")
    settle(a, b, c)
    same(a, b, c)


def test_a_snapshot_holds_only_what_is_shared_and_each_copy_keeps_two(
    make: Callable[..., Copy], share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.team_sync.engine.SNAPSHOT_EVENTS", 1)
    a, b = make("Ana"), make("Ben")
    a.conn.execute("INSERT INTO settings(key, value) VALUES ('mine', 'private setting')")
    a.conn.commit()
    for n in range(4):
        a.make(f"Task {n}")
        settle(a, b, rounds=1)
    mine = [p for p in _snapshots(share) if p.name.startswith(a.peer)]
    theirs = [p for p in _snapshots(share) if p.name.startswith(b.peer)]
    assert len(mine) == 2 and theirs
    conn = sqlite3.connect(mine[-1])
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == {"meta", "rows", "touch", "tombs", "parked"}
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal"
    finally:
        conn.close()
    assert not any(b"private setting" in p.read_bytes() for p in _snapshots(share))


def test_a_broken_snapshot_is_never_taken_and_the_queue_is_read_instead(
    make: Callable[..., Copy], share: Path,
) -> None:
    a = make("Ana")
    a.make("Kitchen")
    a.sync()
    file = _snapshots(share)[-1]
    file.write_bytes(file.read_bytes()[:-100])
    b = make("Ben")
    assert b.sync().problem == ""
    assert b.titles() == ["Kitchen"]


def test_a_crash_while_taking_a_snapshot_is_made_good_next_time(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = make("Ana")
    for n in range(4):
        a.make(f"Task {n}")
    a.sync()
    monkeypatch.setattr("src.team_sync.snapshot.CHUNK", 2)
    b = make("Ben")
    real, calls = merge.Merger.row, []

    def crash(self: merge.Merger, row: Any) -> None:
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("killed")
        real(self, row)

    monkeypatch.setattr(merge.Merger, "row", crash)
    with pytest.raises(RuntimeError):
        b.sync()
    monkeypatch.undo()
    b.sync()
    assert b.titles() == [f"Task {n}" for n in range(4)]
    settle(a, b)
    same(a, b)


def test_two_copies_publish_at_once_without_meeting(
    make: Callable[..., Copy], share: Path,
) -> None:
    """There is no shared file to race for: each copy writes a name of its own."""
    copies = [make("Ana"), make("Ben")]
    for copy in copies:
        copy.make(f"From {copy.engine.name}")
    # SQLite connections stay on the thread that uses them here: one copy each.
    errors: list[Exception] = []

    def run(copy: Copy) -> None:
        try:
            copy.sync()
        except Exception as exc:  # noqa: BLE001 -- reported below, on the test's thread
            errors.append(exc)

    workers = [threading.Thread(target=run, args=(c,)) for c in copies]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    assert errors == []
    settle(*copies)
    same(*copies)
    assert len(_snapshots(share)) >= 2


def test_two_copies_opening_an_empty_folder_at_once_agree_on_its_id(
    share: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second copy never reads a share.json the first has created but not yet filled."""
    share.mkdir()
    real_open_new = runtime_files.open_new
    created, resume = threading.Event(), threading.Event()

    def open_new_then_pause(path: Path | str) -> Any:
        out = real_open_new(path)
        if Path(path).name.startswith("share.json") and not created.is_set():
            created.set()
            resume.wait(10)
        return out

    monkeypatch.setattr(runtime_files, "open_new", open_new_then_pause)
    first: list[str | Exception] = []

    def open_first() -> None:
        try:
            first.append(Share(str(share)).open(may_create=True))
        except Exception as exc:  # noqa: BLE001 -- reported below, on the test's thread
            first.append(exc)

    worker = threading.Thread(target=open_first)
    worker.start()
    assert created.wait(10), "the first copy never started to write share.json"
    try:
        second = Share(str(share)).open(may_create=True)
    finally:
        resume.set()
        worker.join(10)
    assert first == [second]
    assert sorted(p.name for p in (share / "task-os-sync").iterdir()) == ["peers", "queue", "share.json"]


# ---- the service ------------------------------------------------------------------------


@pytest.fixture
def service(
    share: Path, make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., tuple[Copy, TeamSyncService]]]:
    monkeypatch.setattr("src.team_sync.service.DEBOUNCE_SECONDS", 0.05)
    monkeypatch.setattr("src.team_sync.service.RETRY_SECONDS", 0.2)
    running: list[TeamSyncService] = []

    def _start(touch: Callable[[], None] | None = None, folder: str | None = None) -> tuple[Copy, TeamSyncService]:
        copy = make("Ana")
        config = AppConfig(
            features_on=frozenset({TEAM_SYNC}),
            team_sync=TeamSyncConfig(folder=str(share) if folder is None else folder, name="Ana"),
        )
        svc = TeamSyncService(lambda: config, db_file=copy.db, touch=touch)
        running.append(svc)
        svc.start()
        return copy, svc

    yield _start
    for svc in running:
        svc.stop()
    # A thread held by a slow share ends a little after the stop; the next test must not find it.
    _wait(lambda: not any(t.name == "task-os-team-sync" for t in threading.enumerate()), 60.0)


def test_a_local_write_is_sent_on_its_own(
    service: Callable[..., tuple[Copy, TeamSyncService]], make: Callable[..., Copy],
) -> None:
    a, svc = service()
    _wait(lambda: svc.status()["state"] == CONNECTED)
    a.make("Kitchen")
    b = make("Ben")
    _wait(lambda: b.sync() is not None and b.titles() == ["Kitchen"])
    _wait(lambda: svc.status()["pending"] == 0)


def test_an_unreachable_share_is_its_own_state_and_the_outbox_drains_when_it_is_back(
    service: Callable[..., tuple[Copy, TeamSyncService]], make: Callable[..., Copy], share: Path,
) -> None:
    a, svc = service()
    _wait(lambda: svc.status()["state"] == CONNECTED)
    share.rename(share.with_name("gone"))
    a.make("Kitchen")
    _wait(lambda: svc.status()["state"] == UNREACHABLE)
    a.make("Garden")
    status = svc.status()
    assert status["pending"] == 2
    assert str(share) not in status["problem"], "the path never reaches a message"
    share.with_name("gone").rename(share)
    _wait(lambda: svc.status()["state"] == CONNECTED and svc.status()["pending"] == 0)
    b = make("Ben")
    b.sync()
    assert b.titles() == ["Garden", "Kitchen"]


def test_a_batch_no_one_can_see_yet_is_still_pending(
    service: Callable[..., tuple[Copy, TeamSyncService]], make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The others take the batch numbers from the heartbeat: a batch before it is written, not delivered."""
    a, svc = service()
    _wait(lambda: svc.status()["state"] == CONNECTED)
    write_peer, held, release = Share.write_peer, threading.Event(), threading.Event()

    def slow(self: Share, peer: str, body: dict[str, Any]) -> None:
        if peer.startswith("ana-"):
            held.set()
            assert release.wait(15)
        write_peer(self, peer, body)

    monkeypatch.setattr(Share, "write_peer", slow)
    try:
        a.make("Kitchen")
        assert held.wait(15)
        b = make("Ben")
        b.sync()
        assert a.unsent() == 0 and b.titles() == []
        assert svc.status()["pending"] == 1
    finally:
        release.set()
    _wait(lambda: svc.status()["pending"] == 0)
    b.sync()
    assert b.titles() == ["Kitchen"]


def test_a_batch_whose_heartbeat_failed_is_announced_by_the_retry(
    service: Callable[..., tuple[Copy, TeamSyncService]], make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No page is open and no further edit is made: the change still reaches the others."""
    a, svc = service()
    _wait(lambda: svc.status()["state"] == CONNECTED)
    write_peer, refused = Share.write_peer, threading.Event()

    def refuse_once(self: Share, peer: str, body: dict[str, Any]) -> None:
        if not refused.is_set():
            refused.set()
            raise OSError(5, "refused")
        write_peer(self, peer, body)

    monkeypatch.setattr(Share, "write_peer", refuse_once)
    a.make("Kitchen")
    assert refused.wait(15)
    b = make("Ben")
    _wait(lambda: b.sync() is not None and b.titles() == ["Kitchen"])


def test_a_copy_going_on_under_a_new_id_has_announced_nothing_yet(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    for title in ("Kitchen", "Garden", "Cellar"):
        a.make(title)
        a.sync()
    a.make("Attic")
    with store.write(a.conn) as tx:
        capture(tx, a.peer, a.engine.members)
    a.engine._become_new(a.conn)
    a.engine._push(a.conn, a.peer)
    assert (a.unsent(), store.pending(a.conn)) == (0, 1)
    settle(a, b)
    assert store.pending(a.conn) == 0 and b.titles() == ["Attic", "Cellar", "Garden", "Kitchen"]


def test_a_share_that_answers_wrongly_is_unknown(
    service: Callable[..., tuple[Copy, TeamSyncService]], make: Callable[..., Copy], share: Path,
) -> None:
    b = make("Ben")
    b.make("Kitchen")
    b.sync()
    _drop_snapshots(share)
    batches(share, b)[-1].write_bytes(b"half a ba")
    _, svc = service()
    _wait(lambda: bool(svc.status()["problem"]))
    assert svc.status()["state"] == UNKNOWN


def test_the_state_is_unknown_before_a_folder_is_set(
    service: Callable[..., tuple[Copy, TeamSyncService]],
) -> None:
    _, svc = service(folder="")
    svc.wait(1.0)
    status = svc.status()
    assert status["state"] == UNKNOWN and status["unavailable"] == "no shared folder set"


def test_a_tap_never_waits_on_a_slow_share(service: Callable[..., tuple[Copy, TeamSyncService]]) -> None:
    """A tap is made while each share call is still out, and must end before that call does.

    No stopwatch on the tap itself: a busy machine writes slowly, which says nothing about the share.
    """
    armed = threading.Event()
    waited: list[bool] = []

    def during_a_share_call() -> None:
        if not armed.is_set() or len(waited) >= 12 or any(waited):
            return
        tapped, title = threading.Event(), f"Task {len(waited)}"

        def tap() -> None:
            repo.create_task(a.conn, title)
            svc.status()
            svc.check()
            tapped.set()

        threading.Thread(target=tap, daemon=True).start()
        waited.append(not tapped.wait(10.0))  # under the 30 s a write waits for SQLite's lock

    a, svc = service(touch=during_a_share_call)
    _wait(lambda: svc.status()["state"] == CONNECTED)
    armed.set()
    a.make("Kitchen")  # something to send, so the calls that write to the share are held too
    _wait(lambda: any(waited) or len(waited) >= 12, 60.0)
    assert not any(waited), f"tap {len(waited)} waited for the share"


def test_a_share_that_answers_after_the_switch_off_changes_nothing(make: Callable[..., Copy]) -> None:
    a = make("Ana")
    a.engine.cancelled = lambda: True
    with pytest.raises(NotConfirmed):
        a.sync()
    found = a.conn.execute("SELECT COUNT(*) AS n FROM sqlite_master WHERE name GLOB 'sync_mark_*'").fetchone()
    assert found["n"] == 0 and a.conn.execute("SELECT COUNT(*) AS n FROM sync_meta").fetchone()["n"] == 0


def test_a_tap_is_written_while_a_copy_joins_a_large_folder(make: Callable[..., Copy]) -> None:
    a = make("Ana")
    a.conn.executemany(
        "INSERT INTO tasks(title, created_at, updated_at) VALUES (?, ?, ?)",
        [(f"Task {n}", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00") for n in range(3000)],
    )
    a.conn.commit()
    a.sync()
    b = make("Ben")
    waits: list[float] = []
    joined = threading.Event()

    def tap() -> None:
        conn = connect(b.db)
        try:
            while not joined.is_set():
                started = time.monotonic()
                repo.create_task(conn, "Tapped")
                waits.append(time.monotonic() - started)
                time.sleep(0.05)
        finally:
            conn.close()

    worker = threading.Thread(target=tap)
    worker.start()
    try:
        b.sync()
    finally:
        joined.set()
        worker.join(60)
    assert len(b.titles()) >= 3000
    assert max(waits) < 1.0, f"a tap waited {max(waits):.1f} s"
