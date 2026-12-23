"""The period digest's *Mail filed*: folder-explorer's record and task-os's own, counted once.

folder-explorer is the fake of ``tests/fixtures/folder_explorer_fake`` over real
loopback HTTP; every mail and folder here is invented.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from src.archive import archive_store
from src.search.folder_explorer import FolderExplorerClient
from src.tasks.digest import digest
from tests.fixtures.folder_explorer_fake import FakeFolderExplorer, filed_mail
from tests.tasks._support import _at

ME = ["me"]
WINDOW = {"day_from": "2026-08-17", "day_to": "2026-08-23"}
BILLS = "D:\\Mail\\Bills"
TRIPS = "D:\\Mail\\Trips"


@pytest.fixture
def fe() -> Iterator[FakeFolderExplorer]:
    fake = FakeFolderExplorer()
    try:
        yield fake
    finally:
        fake.stop()


def _own_row(conn: sqlite3.Connection, message_id: str, folder: str, files: tuple[str, ...] = ()) -> None:
    """One mail task-os filed itself inside the window."""
    with _at(2026, 8, 18):
        run = archive_store.create_run(conn)["id"]
    archive_store.insert_item(
        conn, run, message_id=message_id, chosen_folder=folder, status="archived",
        files_json=json.dumps(list(files)),
    )


def _mail(conn: sqlite3.Connection, fe: FakeFolderExplorer) -> dict:
    return digest(conn, ME, filed=FolderExplorerClient(fe.url).filed, **WINDOW)


def test_mail_filed_in_folder_explorer_is_counted_by_folder_across_pages(
    conn: sqlite3.Connection, fe: FakeFolderExplorer
) -> None:
    fe.filed = [filed_mail(BILLS, n, "2026-08-18") for n in range(1, 202)]
    fe.filed += [filed_mail(TRIPS, 300, "2026-08-23"), filed_mail(TRIPS, 301, "2026-08-24")]  # the last is outside
    d = _mail(conn, fe)
    assert d["mail"] == {
        "state": "ok", "scope": "all", "total": 202,
        "rows": [{"folder": BILLS, "count": 201}, {"folder": TRIPS, "count": 1}],
    }
    assert len([r for r in fe.requests if "/mail/filed" in r]) == 2
    assert "## Mail filed\nTotal: 202\n" in d["markdown"] and "through task-os" not in d["markdown"]


def test_a_mail_filed_through_task_os_is_counted_once(conn: sqlite3.Connection, fe: FakeFolderExplorer) -> None:
    by_id = filed_mail(BILLS, 1, "2026-08-18")
    by_path = filed_mail(BILLS, 2, "2026-08-18", message_id="")
    fe.filed = [by_id, by_path]
    _own_row(conn, by_id["message_id"], BILLS)
    # no Message-ID in the list: the .msg path matches, however it is spelled
    _own_row(conn, "other-id@example.com", BILLS, (by_path["path"].replace("\\", "/").upper(),))
    # one only task-os knows of, in the same folder under another spelling
    _own_row(conn, "own-only@example.com", "d:/mail/bills/")
    mail = _mail(conn, fe)["mail"]
    assert mail["total"] == 3 and mail["rows"] == [{"folder": BILLS, "count": 3}]


@pytest.mark.parametrize(
    ("breakage", "said"),
    [
        (lambda fe: fe.stop(), "did not answer"),
        (lambda fe: fe.set_state("filed", "error", "the filing log cannot be read"), "the filing log cannot be read"),
        (lambda fe: setattr(fe, "mode", "bare422"), "without a v1 envelope"),
        (lambda fe: setattr(fe, "filed_since", None), "not the documented shape"),
    ],
    ids=["down", "error", "no-envelope", "no-since"],
)
def test_a_period_folder_explorer_cannot_vouch_for_is_unknown_never_zero(
    conn: sqlite3.Connection, fe: FakeFolderExplorer, breakage, said: str
) -> None:
    _own_row(conn, "own@example.com", BILLS)  # task-os's own rows alone are not the period's count
    breakage(fe)
    d = _mail(conn, fe)
    assert d["mail"]["state"] == "unknown" and said in d["mail"]["reason"]
    assert "total" not in d["mail"] and "rows" not in d["mail"]
    assert "## Mail filed\nUnknown — " in d["markdown"]


def test_a_window_starting_before_the_record_is_a_partial_count_never_unknown(
    conn: sqlite3.Connection, fe: FakeFolderExplorer
) -> None:
    fe.filed_since = "2026-08-19"
    fe.filed = [filed_mail(BILLS, 1, "2026-08-19"), filed_mail(BILLS, 2, "2026-08-20")]
    _own_row(conn, "own-only@example.com", TRIPS)  # filed on the 18th, before the record starts
    d = _mail(conn, fe)
    assert d["mail"] == {
        "state": "ok", "scope": "all", "partial_since": "2026-08-19", "total": 3,
        "rows": [{"folder": BILLS, "count": 2}, {"folder": TRIPS, "count": 1}],
    }
    assert "## Mail filed\nPartial: folder-explorer has a full record from 2026-08-19 on" in d["markdown"]
    assert "Total: 3" in d["markdown"]
    # a window inside the record carries no such note
    fe.filed_since = WINDOW["day_from"]
    assert "partial_since" not in _mail(conn, fe)["mail"]


def test_a_window_starting_on_the_first_recorded_day_is_a_real_zero(
    conn: sqlite3.Connection, fe: FakeFolderExplorer
) -> None:
    fe.filed_since = WINDOW["day_from"]
    assert _mail(conn, fe)["mail"] == {"state": "ok", "scope": "all", "total": 0, "rows": []}


def test_the_endpoint_asks_folder_explorer_only_where_this_machine_has_it(
    owner_client: TestClient, fe: FakeFolderExplorer
) -> None:
    c = owner_client
    params = {"from": WINDOW["day_from"], "to": WINDOW["day_to"]}
    fe.filed = [filed_mail(TRIPS, 1, "2026-08-19")]
    blank = c.app.state.config
    configured = replace(blank, search=replace(blank.search, folder_explorer_url=fe.url))

    # mail filed in folder-explorer alone is counted
    c.app.state.config = configured
    mail = c.get("/api/digest", params=params).json()["mail"]
    assert mail["total"] == 1 and mail["rows"] == [{"folder": TRIPS, "count": 1}] and mail["scope"] == "all"

    # no address set: task-os's own count, said to be only that
    c.app.state.config = blank
    d = c.get("/api/digest", params=params).json()
    assert d["mail"]["scope"] == "own" and d["mail"]["total"] == 0
    assert "Only mail filed through task-os" in d["markdown"]

    # Email and folders switched off: folder-explorer is not asked
    c.app.state.config = replace(configured, features_off=frozenset({"email"}))
    asked = len(fe.requests)
    assert c.get("/api/digest", params=params).json()["mail"]["scope"] == "own"
    assert len(fe.requests) == asked
