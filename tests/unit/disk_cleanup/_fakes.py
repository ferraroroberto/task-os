"""A canned folder-explorer and an invented disk for the disk-cleanup tests: no network, no real path."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import requests

from src.search.folder_explorer import FAILED, UNREACHABLE, Unavailable

NOW = 1_800_000_000.0
DAY = 86400.0
GB = 1024 ** 3
USER = "C:\\Users\\<you>"
SESSIONS = USER + "\\.copilot\\session-state\\run-1"


class _Response:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("no json")
        return self._body


def root(*, state: str = "ok", finished_ago_h: float | None = 2.0, key: str = "c", path: str = "C:\\") -> dict[str, Any]:
    current = None if finished_ago_h is None else {
        "id": 7, "finished_at": NOW - finished_ago_h * 3600, "size": 900 * GB, "alloc": 800 * GB,
        "online_files": 3, "online_size": 40 * GB}
    return {"key": key, "name": "Local disk", "path": path, "kind": "local", "state": state, "reason": None if state == "ok" else "x",
            "current": current, "running": None, "failed": None}


def top_files() -> list[dict[str, Any]]:
    def f(path: list[str], name: str, disk: int, size: int, age_days: float, online: bool = False) -> dict[str, Any]:
        return {"name": name, "path": path, "disk": disk, "size": size, "mtime": NOW - age_days * DAY, "online": online}

    rel = [p for p in SESSIONS.split("\\")[1:]]
    return [
        f(["Users", "<you>", "AppData", "Local", "pip", "cache", "http"], "wheel.bin", 9 * GB, 9 * GB, 3),
        f(rel, "session.db", 8 * GB, 8 * GB, 40),
        f(rel, "session.db.bak", 7 * GB, 7 * GB, 10),
        f(rel, "session.db-backup", 6 * GB, 6 * GB, 2),
        f(["Users", "<you>", "OneDrive", "Docs"], "archive.zip", 0, 30 * GB, 90, online=True),
        f(["Windows", "Installer"], "setup.msi", 5 * GB, 5 * GB, 400),
        f(["Users", "<you>", "Downloads"], "movie.zip", 4 * GB, 4 * GB, 120),
        f(["tmp-env", "Lib", "site-packages", "torch"], "lib.dll", 3 * GB, 3 * GB, 30),
    ]


def reclaim() -> dict[str, Any]:
    def m(root_key: str, name: str, disk: int, *, movable: bool = True, reason: str = "") -> dict[str, Any]:
        return {"rule": "r", "root": root_key, "root_name": "Local disk", "kind": "folder", "id": 1, "name": name,
                "where": USER + "\\code", "size": disk, "disk": disk, "files": 10, "movable": movable, "reason": reason}

    return {"rules": [
        {"key": "python-caches", "title": "Python caches", "why": "rebuilt", "action": "move", "count": 3, "disk": 3,
         "more": 0, "matches": [m("c", "__pycache__", 2 * GB), m("c", ".pytest_cache", GB, movable=False, reason="a lock file is inside"),
                                m("d", "__pycache__", 50 * GB)]},
        {"key": "recycle-bin", "title": "Recycle Bin", "why": "", "action": "report", "count": 1, "disk": GB, "more": 0,
         "matches": [{**m("c", "$Recycle.Bin", GB), "where": "C:\\"}]},
    ], "movable_count": 1, "movable_disk": 2 * GB}


class FakeClient:
    """The two calls the package makes: ``status()`` and ``get(path, timeout)``; every call is recorded."""

    def __init__(self, *, roots: list[dict[str, Any]] | None = None, scan_id: int = 7, status_error: Unavailable | None = None,
                 get_error: Exception | None = None, files: list[dict[str, Any]] | None = None) -> None:
        self.calls: list[str] = []
        self._status_error = status_error
        self._get_error = get_error
        self.scan_id = scan_id
        self.routes: dict[str, tuple[int, Any]] = {
            "/api/roots": (200, {"roots": roots if roots is not None else [root()]}),
            "/api/tree": (200, {"children": [{"name": "Users", "disk": 300 * GB, "size": 310 * GB, "online_files": 3},
                                             {"name": "Windows", "disk": 30 * GB, "size": 31 * GB, "online_files": 0}]}),
            "/api/top": (200, {"files": files if files is not None else top_files()}),
            "/api/reclaim": (200, reclaim()),
        }

    def status(self) -> dict[str, Any]:
        self.calls.append("STATUS")
        if self._status_error:
            raise self._status_error
        return {"state": "ok"}

    def get(self, path: str, timeout_s: float) -> _Response:
        self.calls.append("GET " + path)
        if self._get_error:
            raise self._get_error
        key = urlsplit(path).path
        status, body = self.routes[key]
        if key in ("/api/tree", "/api/top") and isinstance(body, dict):
            body = {**body, "scan_id": self.scan_id}
        return _Response(status, body)


def unreachable() -> Unavailable:
    return Unavailable(UNREACHABLE, "folder-explorer did not answer")


def failed() -> Unavailable:
    return Unavailable(FAILED, "not the contract")


def usage(total: int = 1000 * GB, free: int = 40 * GB) -> Any:
    return lambda _path: SimpleNamespace(total=total, free=free, used=total - free)


def raising_usage(_path: str) -> Any:
    raise OSError("no such volume")


def request_error() -> requests.RequestException:
    return requests.ConnectionError("down")
