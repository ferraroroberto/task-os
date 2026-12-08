"""The facts folder-explorer holds about one disk, or why they cannot be trusted yet."""

from __future__ import annotations

import ntpath
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import requests

from src.search.folder_explorer import Unavailable

__all__ = ["DEFAULT_MAX_SCAN_AGE_HOURS", "DiskSource", "NotConfirmed", "ScanFacts", "Source"]

#: A scan older than this is stale: free-space decisions on a day-old index can name files that are gone.
DEFAULT_MAX_SCAN_AGE_HOURS = 24.0
READ_TIMEOUT_S = 30.0


class NotConfirmed(Exception):
    """A fact the diagnosis needs could not be established; ``state`` names why, ``reason`` says it in words."""

    def __init__(self, state: str, reason: str) -> None:
        super().__init__(f"{state}: {reason}")
        self.state = state
        self.reason = reason


class Source(Protocol):
    """The two calls this package makes on folder-explorer's client."""

    def status(self) -> dict[str, Any]: ...

    def get(self, path: str, timeout_s: float) -> requests.Response: ...


@dataclass(frozen=True)
class ScanFacts:
    """The one finished scan a report is read from."""

    root_key: str
    root_path: str
    scan_id: int
    finished_at: float
    age_hours: float
    size: int
    alloc: int
    online_files: int
    online_size: int


def drive_of(disk: str) -> str:
    """``c``, ``C:`` and ``C:\\`` all name the drive ``C:``; anything else is returned as typed (an exact root key)."""
    text = disk.strip()
    letter = text.rstrip("\\/:")
    if len(letter) == 1 and letter.isalpha():
        return letter.upper() + ":"
    return text


class DiskSource:
    """Read-only calls on folder-explorer for one disk, confirmed current before any is trusted."""

    def __init__(self, client: Source, *, clock: Any = time.time) -> None:
        self._client = client
        self._clock = clock

    def _json(self, path: str, **params: Any) -> dict[str, Any]:
        query = ("?" + urlencode(params)) if params else ""
        try:
            resp = self._client.get(path + query, READ_TIMEOUT_S)
        except requests.RequestException as exc:
            raise NotConfirmed("unreachable", f"folder-explorer did not answer {path} ({type(exc).__name__})") from exc
        try:
            body = resp.json()
        except ValueError:
            body = None
        if resp.status_code != 200 or not isinstance(body, dict):
            detail = body.get("detail") if isinstance(body, dict) else None
            raise NotConfirmed("failed", f"folder-explorer answered HTTP {resp.status_code} for {path}"
                               + (f": {detail}" if detail else ""))
        return body

    def confirm(self, disk: str, max_age_hours: float = DEFAULT_MAX_SCAN_AGE_HOURS) -> ScanFacts:
        """The selected disk's current scan, or :class:`NotConfirmed` with the first reason it cannot be used."""
        try:
            self._client.status()
        except Unavailable as exc:
            # An ``indexing`` service may still hold a finished scan of this disk; the root check below decides.
            if exc.state != "indexing":
                raise NotConfirmed(exc.state, exc.reason) from exc
        root = self._root_for(disk)
        run = str(root.get("state") or "unknown")
        if run in ("failed", "interrupted", "unknown"):
            raise NotConfirmed(run, f"the latest scan of {root.get('path')} is {run}: {root.get('reason') or 'no reason given'}")
        current = root.get("current")
        if not isinstance(current, dict) or not isinstance(current.get("finished_at"), (int, float)):
            state = "indexing" if run == "running" else "no-index"
            raise NotConfirmed(state, f"{root.get('path')} has no finished scan yet")
        age = (self._clock() - float(current["finished_at"])) / 3600.0
        if age > max_age_hours:
            raise NotConfirmed("stale", f"the newest scan of {root.get('path')} finished {age:.1f} h ago (limit {max_age_hours:g} h)")
        return ScanFacts(
            root_key=str(root["key"]), root_path=str(root["path"]), scan_id=int(current["id"]),
            finished_at=float(current["finished_at"]), age_hours=max(age, 0.0), size=int(current.get("size") or 0),
            alloc=int(current.get("alloc") or 0), online_files=int(current.get("online_files") or 0),
            online_size=int(current.get("online_size") or 0))

    def _root_for(self, disk: str) -> dict[str, Any]:
        wanted = drive_of(disk)
        roots = self._json("/api/roots").get("roots")
        if not isinstance(roots, list):
            raise NotConfirmed("failed", "folder-explorer's roots answer is not the documented shape")
        for root in roots:
            if not isinstance(root, dict):
                continue
            path = str(root.get("path") or "")
            if root.get("key") == wanted or ntpath.normcase(path.rstrip("\\/")) == ntpath.normcase(wanted):
                return root
        raise NotConfirmed("no-index", f"folder-explorer has no scan root for {wanted}")

    def top_level(self, scan: ScanFacts) -> list[dict[str, Any]]:
        """The root's direct subfolders, heaviest on disk first."""
        body = self._json("/api/tree", root=scan.root_key, folder=0, basis="disk")
        self._same_scan(body, scan)
        kids = body.get("children")
        if not isinstance(kids, list):
            raise NotConfirmed("failed", "folder-explorer's tree answer has no children list")
        return [k for k in kids if isinstance(k, dict)]

    def largest_files(self, scan: ScanFacts, n: int) -> list[dict[str, Any]]:
        """The ``n`` largest files on the disk by allocated bytes."""
        body = self._json("/api/top", root=scan.root_key, folder=0, basis="disk", n=n)
        self._same_scan(body, scan)
        files = body.get("files")
        if not isinstance(files, list):
            raise NotConfirmed("failed", "folder-explorer's largest-files answer has no files list")
        return [f for f in files if isinstance(f, dict)]

    def reclaim_rules(self, scan: ScanFacts) -> list[dict[str, Any]]:
        """folder-explorer's own reclaim rules with their matches on this root."""
        body = self._json("/api/reclaim")
        rules = body.get("rules")
        if not isinstance(rules, list):
            raise NotConfirmed("failed", "folder-explorer's reclaim answer has no rules list")
        out: list[dict[str, Any]] = []
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            mine = [m for m in rule.get("matches", []) if isinstance(m, dict) and m.get("root") == scan.root_key]
            if mine:
                out.append({**rule, "matches": mine})
        return out

    @staticmethod
    def _same_scan(body: dict[str, Any], scan: ScanFacts) -> None:
        # A rescan between two reads makes ids and totals describe different scans: refuse to mix them.
        if body.get("scan_id") != scan.scan_id:
            raise NotConfirmed("changed", "the scan changed while the report was being read: run it again")
