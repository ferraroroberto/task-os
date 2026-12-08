"""Which cleanup category a path belongs to, and whether it may ever be offered.

Pure functions over a path: no disk access. Rules are matched on whole path
segments, never on substrings, so a folder merely *named like* a cache is not
one. ``never`` marks what no cleanup offers; ``review`` what needs a second,
explicit confirmation of the exact target.
"""

from __future__ import annotations

import ntpath
from dataclasses import dataclass

__all__ = ["NAMED_ONLY", "Verdict", "classify"]

#: Categories that are never selected as a whole: the person names each exact target, because a rule cannot
#: tell a throwaway from a shared environment, a model that is slow to fetch again, or an unclassified file.
NAMED_ONLY = frozenset({"environment", "model-cache", "other"})

#: Windows and installed-program state that no cleanup here touches.
_SYSTEM_SEGMENTS = frozenset({
    "windows", "winsxs", "program files", "program files (x86)", "programdata", "$recycle.bin",
    "system volume information", "installer", "recovery",
})
_SYSTEM_FILES = frozenset({"pagefile.sys", "hiberfil.sys", "swapfile.sys"})
_BROWSER_CACHE_DIRS = frozenset({"cache", "code cache", "gpucache", "cache2", "shadercache"})
_BROWSER_ROOTS = frozenset({"chrome", "edge", "firefox", "brave", "opera"})
_MODEL_CACHE_MARKERS = (("huggingface",), (".ollama",), ("lm-studio",), ("torch", "hub"))
_BACKUP_MARKERS = (".bak", ".backup", ".db-backup", ".sqlite-backup", ".sqlite3-backup")
_DB_SUFFIXES = (".db", ".sqlite", ".sqlite3")


@dataclass(frozen=True)
class Verdict:
    """``category`` groups candidates; ``level`` is ``ok``, ``review`` (second confirmation) or ``never``."""

    category: str
    level: str
    reason: str
    #: Whether the age cutoff decides if the file is a candidate at all.
    age_rule: bool = False


def _segments(path: str) -> list[str]:
    return [p.casefold() for p in ntpath.normpath(path.replace("/", "\\")).split("\\") if p]


def _has_run(segments: list[str], run: tuple[str, ...]) -> bool:
    n = len(run)
    return any(tuple(segments[i:i + n]) == run for i in range(len(segments) - n + 1))


def classify(path: str, *, is_file: bool = True) -> Verdict:
    """The category of ``path`` (a full Windows path) and whether it may be offered."""
    segs = _segments(path)
    name = segs[-1] if segs else ""
    directory = segs[:-1] if is_file else segs
    if name in _SYSTEM_FILES or any(s in _SYSTEM_SEGMENTS for s in directory) or (not is_file and name in _SYSTEM_SEGMENTS):
        return Verdict("system", "never", "Windows or installed-program state is never cleaned here")
    if "onedrive" in segs or any(s.startswith("onedrive - ") for s in segs):
        return Verdict("cloud-sync", "never", "a synced folder: removing it can remove the cloud copy")
    if "session-state" in segs:
        if name == "session.db" or (name.endswith(_DB_SUFFIXES) and not any(m in name for m in _BACKUP_MARKERS)):
            return Verdict("copilot-session-state", "never", "an active session database is never deleted for being old")
        if any(m in name for m in _BACKUP_MARKERS):
            return Verdict("copilot-session-backup", "review",
                           "a database backup under the session-state folder; age alone is not approval", age_rule=True)
        return Verdict("copilot-session-state", "never", "session metadata is never deleted for being old")
    if _has_run(segs, ("pip", "cache")):
        return Verdict("pip-cache", "ok", "pip's own cache: purged through pip, rebuilt on demand")
    if "site-packages" in segs or ".venv" in segs or "venv" in segs:
        return Verdict("environment", "review", "inside a Python environment: only a named, exact, unshared environment may go")
    if any(_has_run(segs, m) for m in _MODEL_CACHE_MARKERS):
        return Verdict("model-cache", "review", "a model cache: slow to download again, so only a named target is acted on")
    if any(s in _BROWSER_ROOTS for s in segs) and any(s in _BROWSER_CACHE_DIRS for s in segs):
        return Verdict("browser-cache", "ok", "a browser's cache: cleared through the browser, rebuilt on demand")
    if "temp" in directory:
        return Verdict("temp", "ok", "an item of a temporary folder")
    if "downloads" in directory:
        return Verdict("downloads", "review", "a downloaded file: only the owner knows whether it is still wanted")
    if any(m in name for m in _BACKUP_MARKERS):
        return Verdict("database-backup", "review", "a backup file: age alone is not approval", age_rule=True)
    if name.endswith(_DB_SUFFIXES):
        return Verdict("database", "never", "a live database is never offered")
    return Verdict("other", "review", "no category rule matches: name the exact target to act on it")
