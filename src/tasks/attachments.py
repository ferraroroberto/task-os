"""Screenshots pasted into a comment — filed beside the task, linked from the comment.

The rules, so nothing else needs to know them:

- a screenshot lives in the task's **main folder** (``tasks.folder_ref``), in a
  ``screens`` subfolder made on first use; there is no fallback place, because
  keeping every screenshot next to its task is the point. A task with no folder
  refuses the paste (:class:`NoFolder`) and nothing is written;
- the file is named for the minute it was filed (``2026-12-11_1945.png``) with a
  ``_2``, ``_3`` … suffix on a collision, and its extension is the image's own
  format — neither name nor type comes from the client, the bytes are decoded;
- the database holds the link (path relative to the task's folder, byte size,
  pixel size), never the image bytes;
- deleting a comment, or removing one screenshot while editing it, sends the
  files to the Recycle Bin (a file already gone is skipped) before the rows go,
  so a mistaken delete is recoverable;
- a file moved or renamed outside the app leaves the comment intact: the row
  stays and :func:`resolve_screen` finds nothing to serve.

Part of the ``src.tasks`` package; :func:`src.tasks.related.add_comment`,
:func:`~src.tasks.related.update_comment` and
:func:`~src.tasks.related.delete_comment` are the entry points.
"""

from __future__ import annotations

import io
import logging
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from src.core.clock import now_iso
from src.runtime import files
from src.runtime.recycle import send_to_recycle_bin
from src.tasks.schema import NotFound, RepoError, ValidationError, resolve_folder

logger = logging.getLogger(__name__)

#: The subfolder of a task's folder every screenshot goes in.
SCREENS_DIR = "screens"

#: More than this in one comment is a paste gone wrong, not a thread.
MAX_PER_COMMENT = 8

#: One image's size ceiling; a full-screen PNG is a few MB.
MAX_BYTES = 15 * 1024 * 1024

#: Pillow's format name → the extension the file gets.
_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}

_MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


class NoFolder(ValidationError):
    """The task names no folder, so a screenshot has nowhere to be filed."""

    code = "no_folder"


class FolderUnreachable(ValidationError):
    """The task's folder does not resolve to an existing directory on this machine."""

    code = "folder_unreachable"


class ScreenSaveFailed(RepoError):
    """The file could not be written; nothing was filed."""

    code = "screen_save_failed"
    http_status = 500


class ScreenTrashFailed(RepoError):
    """A file could not be sent to the Recycle Bin; the comment was left alone."""

    code = "screen_trash_failed"
    http_status = 500


@dataclass(frozen=True)
class Prepared:
    """One validated image, not yet on disk."""

    data: bytes
    ext: str
    width: int
    height: int


@dataclass(frozen=True)
class Saved:
    """One image on disk, ready for its row."""

    rel_path: str
    path: Path
    size: int
    width: int
    height: int


def task_folder(folder_ref: str | None) -> Path | None:
    """The existing directory the task's folder names on this machine, else ``None``."""
    resolved = resolve_folder(folder_ref)
    if not resolved:
        return None
    folder = Path(resolved)
    return folder if folder.is_dir() else None


def _decode(data: bytes) -> Prepared:
    if not data:
        raise ValidationError("a screenshot is empty")
    if len(data) > MAX_BYTES:
        raise ValidationError(f"a screenshot is over {MAX_BYTES // (1024 * 1024)} MB")
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt, (width, height) = img.format, img.size
            img.verify()
    except Exception as exc:  # noqa: BLE001 — Pillow raises many types for a bad file
        raise ValidationError("a screenshot must be a PNG, JPEG, GIF or WebP image") from exc
    ext = _EXTENSIONS.get(fmt or "")
    if ext is None:
        raise ValidationError("a screenshot must be a PNG, JPEG, GIF or WebP image")
    return Prepared(data, ext, width, height)


def prepare(
    folder_ref: str | None, images: Sequence[bytes], *, held: int = 0
) -> tuple[Path | None, list[Prepared]]:
    """Check everything a paste needs before any file is written.

    Returns the folder and the decoded images; no images → ``(None, [])`` without
    looking at the folder, so a plain comment never depends on one. ``held`` is
    how many screenshots the comment keeps beside the new ones.
    """
    if not images:
        return None, []
    if held + len(images) > MAX_PER_COMMENT:
        raise ValidationError(f"at most {MAX_PER_COMMENT} screenshots per comment")
    if not (folder_ref or "").strip():
        raise NoFolder("Set a folder on this task first")
    folder = task_folder(folder_ref)
    if folder is None:
        raise FolderUnreachable("This task's folder is not reachable on this machine")
    return folder, [_decode(raw) for raw in images]


def _stamp() -> str:
    """The current minute as ``YYYY-MM-DD_HHMM`` in the server's zone."""
    ts = now_iso()
    return f"{ts[:10]}_{ts[11:13]}{ts[14:16]}"


def write_files(folder: Path, prepared: Sequence[Prepared]) -> list[Saved]:
    """File each image under ``<folder>/screens``; on any failure remove what this call wrote."""
    saved: list[Saved] = []
    try:
        screens = files.make_dir(folder / SCREENS_DIR)
        stamp = _stamp()
        for img in prepared:
            n = 1
            while True:
                name = f"{stamp}.{img.ext}" if n == 1 else f"{stamp}_{n}.{img.ext}"
                try:
                    with files.open_new(screens / name) as fh:
                        fh.write(img.data)
                except FileExistsError:
                    n += 1
                    continue
                break
            saved.append(Saved(f"{SCREENS_DIR}/{name}", screens / name, len(img.data), img.width, img.height))
    except OSError as exc:
        discard(saved)
        logger.warning("⚠️ screens: could not file a screenshot in %s: %s", folder, exc)
        raise ScreenSaveFailed(f"could not save the screenshot: {exc.strerror or exc}") from exc
    return saved


def discard(saved: Sequence[Saved]) -> None:
    """Remove files a failed write just made — ours alone, so a plain delete, not the Recycle Bin."""
    for item in saved:
        try:
            os.remove(item.path)
        except OSError:
            logger.warning("⚠️ screens: could not remove the half-filed %s", item.path)


def insert_rows(conn: sqlite3.Connection, comment_id: int, saved: Sequence[Saved], created: str) -> None:
    """The rows for ``saved``, stamped ``created``; the caller's transaction commits them with the comment."""
    conn.executemany(
        "INSERT INTO comment_attachments(comment_id, rel_path, size, width, height, created_at)"
        " VALUES (?,?,?,?,?,?)",
        [(comment_id, s.rel_path, s.size, s.width, s.height, created) for s in saved],
    )


def comment_files(conn: sqlite3.Connection, comment_id: int) -> dict[int, str]:
    """``attachment id → stored path`` for one comment's screenshots."""
    rows = conn.execute("SELECT id, rel_path FROM comment_attachments WHERE comment_id = ?", (comment_id,))
    return {int(r["id"]): r["rel_path"] for r in rows}


def delete_rows(conn: sqlite3.Connection, ids: Sequence[int]) -> None:
    """Drop these screenshots' rows; the caller's transaction commits."""
    conn.executemany("DELETE FROM comment_attachments WHERE id = ?", [(i,) for i in ids])


def screens_by_comment(conn: sqlite3.Connection, task_id: int) -> dict[int, list[dict[str, Any]]]:
    """``comment id → its screenshots`` for one task, oldest first — one query, no file read."""
    out: dict[int, list[dict[str, Any]]] = {}
    for r in conn.execute(
        "SELECT a.id, a.comment_id, a.rel_path, a.size, a.width, a.height, a.created_at"
        " FROM comment_attachments a JOIN comments c ON c.id = a.comment_id"
        " WHERE c.task_id = ? ORDER BY a.id",
        (task_id,),
    ):
        row = dict(r)
        row["name"] = row["rel_path"].rsplit("/", 1)[-1]
        out.setdefault(row.pop("comment_id"), []).append(row)
    return out


def trash_files(folder_ref: str | None, rel_paths: Sequence[str]) -> int:
    """Send these screenshot files to the Recycle Bin; returns how many went.

    A file that is already gone is skipped (it was moved or deleted outside the
    app); a file the Recycle Bin refuses raises :class:`ScreenTrashFailed` so the
    comment, still pointing at it, is kept rather than orphaning it.
    """
    if not rel_paths:
        return 0
    folder = task_folder(folder_ref)
    moved = 0
    for rel_path in rel_paths:
        path = _inside(folder, rel_path) if folder else None
        if path is None or not path.is_file():
            continue
        try:
            send_to_recycle_bin(path)
        except OSError as exc:
            logger.warning("⚠️ screens: %s could not go to the Recycle Bin: %s", path.name, exc)
            raise ScreenTrashFailed(f"could not move {path.name} to the Recycle Bin: {exc}") from exc
        moved += 1
    return moved


def _inside(folder: Path, rel_path: str) -> Path | None:
    """``folder / rel_path`` when it resolves inside ``folder``, else ``None`` — the
    one containment check the serving route and the delete share."""
    try:
        root = folder.resolve()
        path = (root / rel_path).resolve()
    except (OSError, ValueError):
        return None
    return path if path.is_relative_to(root) else None


def resolve_screen(
    conn: sqlite3.Connection, task_id: int, comment_id: int, attachment_id: int, folder_ref: str | None
) -> tuple[Path, str]:
    """The file to serve for one screenshot and its media type.

    :class:`NotFound` when the row is not that task's, the path leaves the task's
    folder, or the file is gone — the client draws a missing tile for any of them.
    """
    row = conn.execute(
        "SELECT a.rel_path FROM comment_attachments a JOIN comments c ON c.id = a.comment_id"
        " WHERE a.id = ? AND a.comment_id = ? AND c.task_id = ?",
        (attachment_id, comment_id, task_id),
    ).fetchone()
    if row is None:
        raise NotFound("screenshot not found")
    folder = task_folder(folder_ref)
    path = _inside(folder, row["rel_path"]) if folder else None
    if path is None or not path.is_file():
        raise NotFound("screenshot file is missing")
    return path, _MEDIA_TYPES.get(path.suffix.lstrip(".").lower(), "application/octet-stream")
