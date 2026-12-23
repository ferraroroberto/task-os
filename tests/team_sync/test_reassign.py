"""A name reassigned in one copy reaches the others as edits to the same rows."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from src import tasks_repo as repo
from src.markdown_mirror.backup import backup_before
from src.team_sync import events, snapshot, store, triggers
from src.team_sync.events import Event, NewerVersion, parse_line
from tests.team_sync._copies import Copy, batches, same, settle

PEOPLE = [("ana", "Ana"), ("ben", "Ben")]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Callable[..., Copy]]:
    made: list[Copy] = []

    def _make(name: str) -> Copy:
        copy = Copy(tmp_path, tmp_path / "share", name, PEOPLE)
        made.append(copy)
        return copy

    repo.set_members([pid for pid, _ in PEOPLE])
    yield _make
    repo.set_members(None)
    for copy in made:
        copy.conn.close()


def _reassign(copy: Copy, source: str, target: str = "ana", label: str = "Ana") -> None:
    found = next(n for n in repo.name_inventory(copy.conn, PEOPLE) if n["name"] == source)
    repo.reassign_name(
        copy.conn, PEOPLE, source, target, confirm=label,
        expected={k: found[k] for k in ("comments", "created", "owned")},
        backup=lambda: backup_before(copy.db, "reassign"),
    )


def _rows(copy: Copy) -> dict[str, list[tuple[Any, ...]]]:
    """Every shared row as it is identified here: the uid, the local id and what it hangs on."""
    return {
        "tasks": [tuple(r) for r in copy.conn.execute("SELECT uid, id, created_at FROM tasks ORDER BY uid")],
        "comments": [tuple(r) for r in copy.conn.execute("SELECT uid, id, task_id, ts, body FROM comments ORDER BY uid")],
    }


def _authors(copy: Copy) -> dict[str, Any]:
    return {r["body"]: r["author"] for r in copy.conn.execute("SELECT body, author FROM comments")}


def _makers(copy: Copy) -> dict[str, Any]:
    return {r["title"]: r["created_by"] for r in copy.conn.execute("SELECT title, created_by FROM tasks")}


def _two_with_an_old_name(make: Callable[..., Copy]) -> tuple[Copy, Copy]:
    a, b = make("Ana"), make("Ben")
    kitchen = a.make("Kitchen", actor="Old Name")
    repo.add_comment(a.conn, kitchen, "hi", author="Old Name")
    repo.add_comment(a.conn, kitchen, "hello", author="Ben")
    settle(a, b)
    assert _authors(b) == {"hi": "Old Name", "hello": "Ben"}
    return a, b


def test_the_other_copy_shows_the_new_names_on_the_same_rows(make: Callable[..., Copy]) -> None:
    a, b = _two_with_an_old_name(make)
    before = (_rows(a), _rows(b))
    _reassign(a, "Old Name")
    settle(a, b)
    for copy in (a, b):
        assert _authors(copy) == {"hi": "Ana", "hello": "Ben"}
        assert _makers(copy) == {"Kitchen": "Ana"}
        assert copy.conflicts() == [] and copy.unsent() == 0
        assert copy.conn.execute("SELECT COUNT(*) FROM sync_tombs").fetchone()[0] == 0
    assert (_rows(a), _rows(b)) == before
    same(a, b)


def test_the_owner_moves_with_the_name(make: Callable[..., Copy]) -> None:
    a, b = make("Ana"), make("Ben")
    a.make("Fence", owner="ben")
    settle(a, b)
    _reassign(a, "Ben")
    settle(a, b)
    assert a.get("Fence")["owner"] == b.get("Fence")["owner"] == "ana"


def test_naming_a_nameless_row_reaches_a_copy_that_read_it_as_its_own(tmp_path: Path, make: Callable[..., Copy]) -> None:
    """Two copies of one database: a row with no name reads as Ana in Ana's copy and as Ben in Ben's."""
    a = make("Ana")
    repo.add_comment(a.conn, a.make("Kitchen"), "hi")  # both signed with the default name
    (tmp_path / "ben").mkdir()
    a.conn.execute("VACUUM INTO ?", (str(tmp_path / "ben" / "tasks.db"),))
    b = make("Ben")
    settle(a, b)
    assert _authors(a) == _authors(b) == {"hi": "me"}
    before = (_rows(a), _rows(b))
    _reassign(a, "me")
    settle(a, b)
    assert _authors(a) == _authors(b) == {"hi": "Ana"}
    assert _makers(a) == _makers(b) == {"Kitchen": "Ana"}
    assert (_rows(a), _rows(b)) == before
    same(a, b)


def test_a_name_set_while_the_block_is_off_is_sent_when_it_is_on_again(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a = make("Ana")
    repo.add_comment(a.conn, a.make("Kitchen"), "hi")
    (tmp_path / "ben").mkdir()
    a.conn.execute("VACUUM INTO ?", (str(tmp_path / "ben" / "tasks.db"),))
    b = make("Ben")
    settle(a, b)
    triggers.remove(a.conn)
    a.conn.commit()
    _reassign(a, "me")
    settle(a, b)
    assert _authors(b) == {"hi": "Ana"} and _makers(b) == {"Kitchen": "Ana"}


def test_a_nameless_row_nobody_reassigned_is_left_alone(tmp_path: Path, make: Callable[..., Copy]) -> None:
    """Updating both copies, an edit and a new sync name send no names about."""
    a = make("Ana")
    repo.add_comment(a.conn, a.make("Kitchen"), "hi")
    (tmp_path / "ben").mkdir()
    a.conn.execute("VACUUM INTO ?", (str(tmp_path / "ben" / "tasks.db"),))
    b = make("Ben")
    settle(a, b)
    for copy in (a, b):  # what an earlier version left: no name in the shared state, fewer triggers
        for uid, row in store.all_rows(copy.conn).items():
            data = {k: v for k, v in row.data.items() if k not in ("author", "created_by")}
            clocks = {k: v for k, v in row.clocks.items() if k not in ("author", "created_by")}
            copy.conn.execute(
                "UPDATE sync_rows SET data = ?, clocks = ? WHERE uid = ?", (store.dumps(data), store.dumps(clocks), uid),
            )
        copy.conn.execute("DROP TRIGGER sync_mark_comment_author")
        copy.conn.commit()
    sent = store.get_int(a.conn, "seq"), store.get_int(b.conn, "seq")
    settle(a, b)
    assert (store.get_int(a.conn, "seq"), store.get_int(b.conn, "seq")) == sent
    b.edit("Kitchen", priority="high")
    settle(a, b)
    assert a.get("Kitchen")["priority"] == "high"
    assert _authors(a) == _authors(b) == {"hi": "me"} and _makers(a) == _makers(b) == {"Kitchen": "me"}


def test_two_names_given_at_once_settle_and_either_can_be_chosen(make: Callable[..., Copy]) -> None:
    a, b = _two_with_an_old_name(make)
    _reassign(a, "Old Name")
    _reassign(b, "Old Name", "ben", "Ben")
    settle(a, b)
    same(a, b)
    assert {c["field"] for c in a.conflicts()} == {"author", "created_by"}
    while a.conflicts():
        a.choose("mine")
    settle(a, b)
    assert _authors(a) == _authors(b) == {"hi": "Ana", "hello": "Ben"}
    assert _makers(a) == _makers(b) == {"Kitchen": "Ana"}


def _lines(share: Path, copy: Copy) -> list[dict[str, Any]]:
    found = [json.loads(x) for path in batches(share, copy) for x in path.read_text(encoding="utf-8").splitlines()]
    return [x for x in found if "op" in x]


def test_only_a_name_set_needs_a_newer_version(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a, b = _two_with_an_old_name(make)
    _reassign(a, "Old Name")
    a.edit("Kitchen", priority="high")
    settle(a, b)
    versions = {(x["op"], x["field"]): x["v"] for x in _lines(tmp_path / "share", a)}
    assert versions[("comment.set", "author")] == versions[("task.set", "created_by")] == 2
    assert {v for key, v in versions.items() if key[1] not in ("author", "created_by")} == {1}


def test_a_copy_that_cannot_apply_a_name_waits_and_then_catches_up(
    make: Callable[..., Copy], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A copy not updated yet stops at the change and says so; nothing is passed over, not even by a snapshot."""
    a, b = _two_with_an_old_name(make)
    _reassign(a, "Old Name")
    with a.conn:
        store.set_meta(a.conn, "snapshot", "")  # publish one that holds the new names
    a.sync()

    def old_parse(raw: bytes | str) -> Event | None:
        if json.loads(raw).get("v", 1) > events.VERSION:
            raise NewerVersion("a change was written by a newer version of task-os")
        return parse_line(raw)

    with monkeypatch.context() as old:
        old.setattr("src.team_sync.share.parse_line", old_parse)
        old.setattr(snapshot, "_ORIGIN_FORMAT", snapshot._FORMAT)  # the only format it reads
        b.edit("Kitchen", due="2030-01-01")
        assert "newer version" in b.sync().problem
    assert _authors(b) == {"hi": "Old Name", "hello": "Ben"}
    settle(b, a)
    assert a.get("Kitchen")["due"] == "2030-01-01"
    assert _authors(b) == {"hi": "Ana", "hello": "Ben"} and _makers(b) == {"Kitchen": "Ana"}
    same(a, b)


def test_a_snapshot_is_newer_only_once_it_holds_a_name_set(tmp_path: Path, make: Callable[..., Copy]) -> None:
    a, _ = _two_with_an_old_name(make)

    def written() -> int:
        target = tmp_path / "snap.db"
        snapshot.build(a.conn, a.peer, target)
        conn = sqlite3.connect(target)
        try:
            return int(json.loads(conn.execute("SELECT body FROM meta").fetchone()[0])["format"])
        finally:
            conn.close()

    assert written() == 1
    _reassign(a, "Old Name")
    a.sync()
    assert written() == 2


def test_a_copy_that_joins_later_has_the_new_names(make: Callable[..., Copy]) -> None:
    a, b = _two_with_an_old_name(make)
    _reassign(a, "Old Name")
    settle(a, b)
    c = make("Cleo")
    settle(c, a, b)
    assert _authors(c) == {"hi": "Ana", "hello": "Ben"} and _makers(c) == {"Kitchen": "Ana"}
    same(a, b, c)
