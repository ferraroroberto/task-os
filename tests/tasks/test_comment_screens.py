"""Screenshots pasted into a comment: filed in the task's folder, linked by a row, served
only from inside that folder, and sent to the Recycle Bin with their comment."""

from __future__ import annotations

import base64
import io
import sqlite3
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src import config as cfgmod
from src import db as dbmod
from src import tasks_repo as repo
from src.tasks import attachments
from tests.conftest import write_test_config


def _png(width: int = 6, height: int = 4, colour: str = "red") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, "PNG")
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture
def trashed(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Stand in for the Recycle Bin: record the path, move the file aside."""
    sent: list[Path] = []

    def fake(path: Path | str) -> None:
        p = Path(path)
        sent.append(p)
        p.unlink()

    monkeypatch.setattr(attachments, "send_to_recycle_bin", fake)
    return sent


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    d = tmp_path / "work" / "kitchen"
    d.mkdir(parents=True)
    return d


@pytest.fixture
def conn(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """The shared fixture's database with refs read as absolute paths and a pinned minute."""
    repo.set_folder_resolver(lambda ref: ref)
    with repo.use_clock(lambda: datetime(2026, 12, 11, 19, 45, 7).astimezone()):
        try:
            yield conn
        finally:
            repo.set_folder_resolver(None)


def test_a_screenshot_is_filed_in_screens_and_linked(conn: sqlite3.Connection, folder: Path) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see this", screens=[_png(6, 4)])
    [s] = c["screens"]
    assert s["rel_path"] == "screens/2026-12-11_1945.png" and s["name"] == "2026-12-11_1945.png"
    assert (s["width"], s["height"]) == (6, 4)
    path = folder / "screens" / "2026-12-11_1945.png"
    assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and s["size"] == path.stat().st_size
    assert repo.get_task(conn, t["id"])["comments"][0]["screens"][0]["id"] == s["id"]


def test_a_collision_takes_a_suffix_and_a_comment_may_be_screens_alone(
    conn: sqlite3.Connection, folder: Path
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    first = repo.add_comment(conn, t["id"], "", screens=[_png(colour="blue"), _png(colour="green")])
    second = repo.add_comment(conn, t["id"], "again", screens=[_png()])
    names = [s["name"] for s in first["screens"] + second["screens"]]
    assert names == ["2026-12-11_1945.png", "2026-12-11_1945_2.png", "2026-12-11_1945_3.png"]
    assert first["body"] == ""
    assert sorted(p.name for p in (folder / "screens").iterdir()) == sorted(names)


def test_no_folder_refuses_and_writes_nothing(conn: sqlite3.Connection, tmp_path: Path) -> None:
    t = repo.create_task(conn, "No folder")
    with pytest.raises(attachments.NoFolder, match="Set a folder on this task first"):
        repo.add_comment(conn, t["id"], "x", screens=[_png()])
    assert repo.list_comments(conn, t["id"]) == []
    assert list(tmp_path.rglob("screens")) == []


def test_a_folder_that_is_not_here_refuses(conn: sqlite3.Connection, tmp_path: Path) -> None:
    t = repo.create_task(conn, "Gone", folder_ref=str(tmp_path / "missing"))
    with pytest.raises(attachments.FolderUnreachable):
        repo.add_comment(conn, t["id"], "x", screens=[_png()])
    assert not (tmp_path / "missing").exists()


def test_a_bad_image_refuses_before_any_file_is_written(conn: sqlite3.Connection, folder: Path) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    with pytest.raises(repo.ValidationError, match="PNG, JPEG, GIF or WebP"):
        repo.add_comment(conn, t["id"], "x", screens=[_png(), b"not an image"])
    assert not (folder / "screens").exists() and repo.list_comments(conn, t["id"]) == []
    with pytest.raises(repo.ValidationError):
        repo.add_comment(conn, t["id"], "x", screens=[b""] )
    with pytest.raises(repo.ValidationError, match="at most"):
        repo.add_comment(conn, t["id"], "x", screens=[_png()] * (attachments.MAX_PER_COMMENT + 1))


def test_a_failed_insert_removes_the_files_it_wrote(
    conn: sqlite3.Connection, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))

    def boom(*_a: object, **_k: object) -> None:
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(attachments, "insert_rows", boom)
    with pytest.raises(sqlite3.OperationalError):
        repo.add_comment(conn, t["id"], "x", screens=[_png()])
    assert list((folder / "screens").iterdir()) == [] and repo.list_comments(conn, t["id"]) == []


def test_deleting_a_comment_recycles_its_files_and_drops_the_rows(
    conn: sqlite3.Connection, folder: Path, trashed: list[Path]
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])
    repo.delete_comment(conn, t["id"], c["id"])
    assert [p.name for p in trashed] == ["2026-12-11_1945.png"]
    assert conn.execute("SELECT COUNT(*) FROM comment_attachments").fetchone()[0] == 0
    assert repo.list_comments(conn, t["id"]) == []


def test_a_file_already_gone_does_not_block_the_delete(
    conn: sqlite3.Connection, folder: Path, trashed: list[Path]
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])
    (folder / "screens" / "2026-12-11_1945.png").unlink()
    repo.delete_comment(conn, t["id"], c["id"])
    assert trashed == [] and repo.list_comments(conn, t["id"]) == []


def test_a_refusing_recycle_bin_keeps_the_comment(
    conn: sqlite3.Connection, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])

    def refuse(_path: Path | str) -> None:
        raise OSError("refused")

    monkeypatch.setattr(attachments, "send_to_recycle_bin", refuse)
    with pytest.raises(attachments.ScreenTrashFailed):
        repo.delete_comment(conn, t["id"], c["id"])
    assert len(repo.list_comments(conn, t["id"])) == 1
    assert (folder / "screens" / "2026-12-11_1945.png").is_file()


def test_a_screenshot_only_comment_cannot_be_edited_to_nothing_without_one(
    conn: sqlite3.Connection, folder: Path
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    plain = repo.add_comment(conn, t["id"], "text")
    shot = repo.add_comment(conn, t["id"], "text", screens=[_png()])
    with pytest.raises(repo.ValidationError):
        repo.update_comment(conn, t["id"], plain["id"], " ")
    assert repo.update_comment(conn, t["id"], shot["id"], " ")["body"] == ""


def test_an_edit_removes_and_adds_screenshots_in_one_save(
    conn: sqlite3.Connection, folder: Path, trashed: list[Path]
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "tiles", screens=[_png(colour="blue"), _png(colour="green")])
    wrong, keep = c["screens"]
    edited = repo.update_comment(
        conn, t["id"], c["id"], "tiles, right photo", screens=[_png(8, 8)], remove_screens=[wrong["id"]]
    )
    assert edited["body"] == "tiles, right photo"
    assert [s["name"] for s in edited["screens"]] == ["2026-12-11_1945_2.png", "2026-12-11_1945_3.png"]
    assert edited["screens"][0]["id"] == keep["id"]
    assert [p.name for p in trashed] == ["2026-12-11_1945.png"]
    assert sorted(p.name for p in (folder / "screens").iterdir()) == [s["name"] for s in edited["screens"]]


def test_an_edit_can_leave_screenshots_alone_without_text_but_not_nothing(
    conn: sqlite3.Connection, folder: Path, trashed: list[Path]
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])
    sid = c["screens"][0]["id"]
    with pytest.raises(repo.ValidationError, match="body is required"):
        repo.update_comment(conn, t["id"], c["id"], "", remove_screens=[sid])
    assert trashed == [] and len(repo.get_task(conn, t["id"])["comments"][0]["screens"]) == 1
    edited = repo.update_comment(conn, t["id"], c["id"], "", screens=[_png()], remove_screens=[sid])
    assert edited["body"] == "" and len(edited["screens"]) == 1


def test_a_removed_file_already_gone_never_takes_its_replacement(
    conn: sqlite3.Connection, folder: Path, trashed: list[Path]
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])
    (folder / "screens" / "2026-12-11_1945.png").unlink()
    edited = repo.update_comment(
        conn, t["id"], c["id"], "see", screens=[_png(8, 8)], remove_screens=[c["screens"][0]["id"]]
    )
    assert trashed == [] and [s["width"] for s in edited["screens"]] == [8]
    assert (folder / "screens" / "2026-12-11_1945.png").is_file()


def test_a_refused_edit_writes_and_removes_nothing(
    conn: sqlite3.Connection, folder: Path, trashed: list[Path]
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])
    other = repo.add_comment(conn, t["id"], "other", screens=[_png()])
    sid = c["screens"][0]["id"]
    before = sorted(p.name for p in (folder / "screens").iterdir())
    with pytest.raises(repo.NotFound):
        repo.update_comment(conn, t["id"], c["id"], "x", remove_screens=[other["screens"][0]["id"]])
    with pytest.raises(repo.ValidationError, match="at most"):
        repo.update_comment(conn, t["id"], c["id"], "x", screens=[_png()] * attachments.MAX_PER_COMMENT)
    with pytest.raises(repo.ValidationError, match="PNG, JPEG, GIF or WebP"):
        repo.update_comment(conn, t["id"], c["id"], "x", screens=[b"no"], remove_screens=[sid])
    conn.execute("UPDATE tasks SET folder_ref = NULL WHERE id = ?", (t["id"],))
    with pytest.raises(attachments.NoFolder, match="Set a folder on this task first"):
        repo.update_comment(conn, t["id"], c["id"], "x", screens=[_png()])
    assert trashed == [] and sorted(p.name for p in (folder / "screens").iterdir()) == before
    assert repo.list_comments(conn, t["id"])[0]["body"] == "see"


def test_a_refusing_recycle_bin_leaves_the_edit_unapplied(
    conn: sqlite3.Connection, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = repo.create_task(conn, "Kitchen", folder_ref=str(folder))
    c = repo.add_comment(conn, t["id"], "see", screens=[_png()])

    def refuse(_path: Path | str) -> None:
        raise OSError("refused")

    monkeypatch.setattr(attachments, "send_to_recycle_bin", refuse)
    with pytest.raises(attachments.ScreenTrashFailed):
        repo.update_comment(
            conn, t["id"], c["id"], "new", screens=[_png()], remove_screens=[c["screens"][0]["id"]]
        )
    [left] = repo.get_task(conn, t["id"])["comments"]
    assert left["body"] == "see" and [s["id"] for s in left["screens"]] == [c["screens"][0]["id"]]
    assert [p.name for p in (folder / "screens").iterdir()] == ["2026-12-11_1945.png"]


@pytest.fixture
def client(tmp_path: Path, folder: Path, monkeypatch: pytest.MonkeyPatch, trashed: list[Path]) -> Iterator[TestClient]:
    path = write_test_config(tmp_path / "config.json", placeholders={"work": str(folder.parent).replace("\\", "/")})
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "api.db"))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        yield c


def _task(client: TestClient, ref: str | None) -> int:
    body = {"title": "Kitchen", **({"folder_ref": ref} if ref else {})}
    return client.post("/api/tasks", json=body).json()["id"]


def test_api_paste_serve_and_delete(client: TestClient, folder: Path, trashed: list[Path]) -> None:
    tid = _task(client, "{work}/kitchen")
    r = client.post(f"/api/tasks/{tid}/comments", json={"body": "", "screens": ["data:image/png;base64," + _b64(_png())]})
    assert r.status_code == 201, r.text
    cid, sid = r.json()["id"], r.json()["screens"][0]["id"]
    got = client.get(f"/api/tasks/{tid}/comments/{cid}/screens/{sid}")
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert got.content == (folder / "screens").iterdir().__next__().read_bytes()
    assert client.get(f"/api/tasks/{tid}").json()["comments"][0]["screens"][0]["id"] == sid
    assert client.delete(f"/api/tasks/{tid}/comments/{cid}").status_code == 200
    assert len(trashed) == 1
    assert client.get(f"/api/tasks/{tid}/comments/{cid}/screens/{sid}").status_code == 404


def test_api_an_edit_swaps_a_screenshot(client: TestClient, folder: Path, trashed: list[Path]) -> None:
    tid = _task(client, "{work}/kitchen")
    c = client.post(f"/api/tasks/{tid}/comments", json={"body": "hi", "screens": [_b64(_png())]}).json()
    old = c["screens"][0]["id"]
    r = client.patch(
        f"/api/tasks/{tid}/comments/{c['id']}",
        json={"body": "hi", "screens": ["data:image/png;base64," + _b64(_png(8, 8))], "remove_screens": [old]},
    )
    assert r.status_code == 200, r.text
    assert [s["width"] for s in r.json()["screens"]] == [8] and len(trashed) == 1
    assert len(list((folder / "screens").iterdir())) == 1
    assert client.get(f"/api/tasks/{tid}/comments/{c['id']}/screens/{old}").status_code == 404


def test_api_no_folder_is_the_clear_422(client: TestClient, tmp_path: Path) -> None:
    tid = _task(client, None)
    r = client.post(f"/api/tasks/{tid}/comments", json={"body": "x", "screens": [_b64(_png())]})
    assert r.status_code == 422
    assert r.json()["error"] == {"code": "no_folder", "message": "Set a folder on this task first"}
    assert client.get(f"/api/tasks/{tid}").json()["comments"] == []
    assert list(tmp_path.rglob("screens")) == []
    assert client.post(f"/api/tasks/{tid}/comments", json={"body": "x", "screens": ["***"]}).status_code == 422


def test_api_a_moved_file_is_a_404_and_the_comment_still_renders(client: TestClient, folder: Path) -> None:
    tid = _task(client, "{work}/kitchen")
    c = client.post(f"/api/tasks/{tid}/comments", json={"body": "hi", "screens": [_b64(_png())]}).json()
    next((folder / "screens").iterdir()).rename(folder / "elsewhere.png")
    assert client.get(f"/api/tasks/{tid}/comments/{c['id']}/screens/{c['screens'][0]['id']}").status_code == 404
    detail = client.get(f"/api/tasks/{tid}").json()
    assert detail["comments"][0]["body"] == "hi" and len(detail["comments"][0]["screens"]) == 1


def test_api_refuses_a_path_outside_the_task_folder(client: TestClient, folder: Path, tmp_path: Path) -> None:
    """A row whose path climbs out of the folder (tampered database) is never served."""
    tid = _task(client, "{work}/kitchen")
    c = client.post(f"/api/tasks/{tid}/comments", json={"body": "hi", "screens": [_b64(_png())]}).json()
    sid = c["screens"][0]["id"]
    secret = tmp_path / "work" / "secret.png"
    secret.write_bytes(_png(colour="black"))
    db = dbmod.connect()
    try:
        db.execute("UPDATE comment_attachments SET rel_path = ? WHERE id = ?", ("../secret.png", sid))
        db.commit()
    finally:
        db.close()
    assert client.get(f"/api/tasks/{tid}/comments/{c['id']}/screens/{sid}").status_code == 404
    other = _task(client, "{work}/kitchen")
    assert client.get(f"/api/tasks/{other}/comments/{c['id']}/screens/{sid}").status_code == 404
