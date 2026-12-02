"""Every file call on the shared folder, and the rules that keep it safe.

- A file is written by the one copy its folder or name belongs to, so nothing on the
  share is ever written by two.
- Nothing is appended to or rewritten in place: a whole file goes under a temporary
  name and is renamed. A batch never changes once it has its name.
- A file is opened, read and closed: no handle is ever kept, and no database is ever
  opened there.
- The network client may show a stale listing or refuse a rename for a moment, so a
  call that fails is tried again a few times. What still fails is raised, never
  taken for an answer: ``OSError`` when the share does not respond,
  :class:`NotConfirmed` when it responds with something that cannot be right.

Only the sync thread calls any of this.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from src.runtime import files as runtime_files
from src.team_sync.events import Event, parse_line

ROOT_NAME = "task-os-sync"
#: How often a failing call is tried, and the pause before each further try.
TRIES, WAIT_SECONDS = 4, 0.5
#: Batches per folder: a listing never grows with the age of the share.
BUCKET = 500

T = TypeVar("T")


class NotConfirmed(Exception):
    """The share answered, but not in a way that can be trusted; the text is fit for Settings."""


@dataclass(frozen=True)
class BatchFile:
    """A batch as the folder lists it; ``modified`` is the share's own time of writing, in epoch seconds."""

    number: int
    size: int
    modified: float


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def folder_problem(text: str) -> str | None:
    """Why ``text`` cannot be a shared folder (no I/O), else ``None``."""
    if not text.strip():
        return "no shared folder set"
    if not Path(text).is_absolute():
        return "the shared folder is not an absolute path"
    return None


class Share:
    """The files under ``<folder>/task-os-sync``."""

    def __init__(self, folder: str, *, touch: Callable[[], None] | None = None) -> None:
        self.folder = Path(folder)
        self.root = self.folder / ROOT_NAME
        #: Called before each file call; the tests slow a share down, or break it, with this.
        self._touch = touch or (lambda: None)

    def _try(self, call: Callable[[], T]) -> T:
        """``call``, tried again a few times while the share refuses it."""
        for attempt in range(TRIES):
            self._touch()
            try:
                return call()
            except FileExistsError:
                raise
            except OSError:
                if attempt == TRIES - 1:
                    raise
                time.sleep(WAIT_SECONDS)
        raise AssertionError("unreachable")

    # ---- whole files --------------------------------------------------------------------

    def _read_json(self, path: Path) -> dict[str, Any] | None:
        """The JSON object in ``path``, ``None`` when there is no file."""
        def read() -> str | None:
            try:
                return path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return None

        raw = self._try(read)
        if raw is None:
            return None
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise NotConfirmed(f"{path.name} on the share cannot be read")
        return body

    def _write_whole(self, path: Path, data: bytes, *, final: Callable[[Path, Path], Any]) -> None:
        """Write under a temporary name, flush it out, then put it in place with ``final``."""
        self._try(lambda: runtime_files.make_dir(path.parent))
        temp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")

        def write() -> None:
            with runtime_files.open_new(temp) as out:
                out.write(data)  # type: ignore[arg-type]
                out.flush()
                os.fsync(out.fileno())

        try:
            self._try(write)
            self._try(lambda: final(temp, path))
        finally:
            temp.unlink(missing_ok=True)

    # ---- the folder ---------------------------------------------------------------------

    def open(self, *, may_create: bool) -> str:
        """The share's own id, creating the layout the first time when ``may_create``.

        A share this copy already used is never created again: a folder that came
        back empty (an unmounted drive, a wiped share) is not the one it knew.
        """
        self._touch()
        if not self.folder.is_dir():
            raise FileNotFoundError(2, "the shared folder is not there")
        marker = self.root / "share.json"
        body = self._read_json(marker)
        if body is None:
            if not may_create:
                raise FileNotFoundError(2, "the shared folder no longer holds this sync")
            for part in ("queue", "peers"):
                self._try(lambda part=part: runtime_files.make_dir(self.root / part))  # type: ignore[misc]
            data = json.dumps({"id": uuid.uuid4().hex}).encode("ascii")
            # Whole under a temporary name, then renamed in: a copy opening the same empty
            # folder at once never reads it half-written, and the loser reads the winner's id.
            try:
                self._write_whole(marker, data, final=_rename_new)
            except FileExistsError:
                pass
            body = self._read_json(marker)
        if body is None or not body.get("id"):
            raise NotConfirmed("share.json on the share cannot be read")
        return str(body["id"])

    # ---- heartbeats ---------------------------------------------------------------------

    def peers(self) -> list[str]:
        """Every copy that ever wrote here."""
        names = self._try(lambda: os.listdir(self.root / "peers"))
        return sorted(n.removesuffix(".json") for n in names if n.endswith(".json"))

    def read_peer(self, peer: str) -> dict[str, Any] | None:
        return self._read_json(self.root / "peers" / f"{peer}.json")

    def write_peer(self, peer: str, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8")
        self._write_whole(self.root / "peers" / f"{peer}.json", data, final=runtime_files.replace_file)

    # ---- snapshots ----------------------------------------------------------------------

    def put_snapshot(self, local: Path, name: str) -> None:
        """Copy a finished local file to the share under a temporary name, then rename it to its own."""
        target = self.root / "snapshots" / name
        self._try(lambda: runtime_files.make_dir(target.parent))
        temp = target.with_name(name + ".tmp")
        try:
            self._try(lambda: runtime_files.copy_file(local, temp))
            self._try(lambda: _rename_new(temp, target))
        finally:
            temp.unlink(missing_ok=True)

    def fetch_snapshot(self, name: str, sha256: str, local: Path) -> None:
        """Copy a snapshot here and check it is the one that was named."""
        self._try(lambda: runtime_files.copy_file(self.root / "snapshots" / name, local))
        if sha256_of(local) != sha256:
            raise NotConfirmed("a snapshot on the share is not the one its author named")

    def has_snapshot(self, name: str, sha256: str) -> bool:
        """Whether the snapshot is on the share, byte for byte the one that was named."""
        def read() -> str | None:
            try:
                return sha256_of(self.root / "snapshots" / name)
            except FileNotFoundError:
                return None

        return self._try(read) == sha256

    def drop_old_snapshots(self, peer: str, keep: int) -> None:
        """Delete this copy's own snapshots but the newest ``keep``."""
        names = self._try(lambda: os.listdir(self.root / "snapshots"))
        mine = sorted(n for n in names if n.startswith(f"{peer}-") and n.endswith(".db"))
        for name in mine[:-keep]:
            self._try(lambda name=name: (self.root / "snapshots" / name).unlink(missing_ok=True))  # type: ignore[misc]

    # ---- batches ------------------------------------------------------------------------

    def batch_path(self, peer: str, number: int) -> Path:
        return self.root / "queue" / peer / f"{number // BUCKET:05d}" / f"{number:08d}.jsonl"

    def read_batch(self, peer: str, number: int) -> list[Event] | None:
        """A batch's events, ``None`` when there is no such file. A batch that is not whole is not read at all."""
        path = self.batch_path(peer, number)

        def read() -> bytes | None:
            try:
                return path.read_bytes()
            except FileNotFoundError:
                return None

        data = self._try(read)
        if data is None:
            return None
        lines = data.split(b"\n")
        events = [parse_line(line) for line in lines[1:-1]]
        try:
            head = json.loads(lines[0])
            whole = head["count"] == len(events) and head["peer"] == peer and head["batch"] == number
        except (ValueError, KeyError, TypeError):
            whole = False
        if not whole or lines[-1] or any(e is None or e.peer != peer for e in events):
            raise NotConfirmed("a batch of changes on the share is not complete")
        return [e for e in events if e is not None]

    def write_batch(self, peer: str, number: int, lines: list[str]) -> bool:
        """Add a batch under a name of its own, and read it back.

        :returns: ``False`` when the name is taken: an earlier try got that far.
        """
        path = self.batch_path(peer, number)
        self._touch()
        if path.exists():
            return False
        head = json.dumps({"v": 1, "peer": peer, "batch": number, "count": len(lines)})
        data = "".join(f"{line}\n" for line in [head, *lines]).encode("utf-8")
        self._write_whole(path, data, final=_rename_new)
        if self.read_batch(peer, number) is None:
            raise NotConfirmed("a batch was written to the share but cannot be read back")
        return True

    def drop_batch(self, peer: str, number: int) -> None:
        """Remove one of this copy's own batches."""
        self._try(lambda: self.batch_path(peer, number).unlink(missing_ok=True))

    def batch_files(self, peer: str) -> list[BatchFile]:
        """A copy's batches on the share, the oldest first; any other file there is not one."""
        def read() -> list[BatchFile]:
            found = []
            for bucket in _entries(self.root / "queue" / peer):
                for entry in _entries(Path(bucket.path)) if bucket.is_dir() else []:
                    number = entry.name.removesuffix(".jsonl")
                    if number.isdecimal() and self.batch_path(peer, int(number)) == Path(entry.path):
                        info = entry.stat()
                        found.append(BatchFile(int(number), info.st_size, info.st_mtime))
            return sorted(found, key=lambda b: b.number)

        return self._try(read)

    # ---- what is there ------------------------------------------------------------------

    def queues(self) -> list[str]:
        """Every copy with a queue."""
        return sorted(entry.name for entry in self._try(lambda: _entries(self.root / "queue")))

    def size_of(self, part: str) -> int:
        """The bytes of the files directly in one of the share's folders."""
        return self._try(lambda: sum(e.stat().st_size for e in _entries(self.root / part) if e.is_file()))


def _entries(folder: Path) -> list[os.DirEntry[str]]:
    """What is in a folder; nothing when it was never made."""
    try:
        with os.scandir(folder) as found:
            return list(found)
    except FileNotFoundError:
        return []


def _rename_new(source: Path, target: Path) -> None:
    """Rename into place without ever replacing a file that is there."""
    if target.exists():
        raise FileExistsError(target)
    os.rename(source, target)
