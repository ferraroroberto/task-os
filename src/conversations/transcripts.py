"""Which local Claude Code conversation a ``claude.ai/code/session_…`` link is.

A task stores the web link a session prints; a launcher resumes by the local
conversation id, the name of the transcript Claude Code wrote as
``~/.claude/projects/<folder>/<id>.jsonl``. A session reachable from the web
records its own link in that transcript as ``"url":"https://claude.ai/code/<id>"``,
about a kilobyte in, so the newest transcripts are read first, only their head,
and the first owner wins. The task-os opener answers the same question for the
terminal resume (``assets/opener/opener.ps1``).

A found id is kept for the process's life, re-checked by one ``stat``.
``TASKOS_CLAUDE_PROJECTS`` names another transcript root (tests).
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

PROJECTS_ENV = "TASKOS_CLAUDE_PROJECTS"
SESSION_RE = re.compile(r"^session_[A-Za-z0-9]{8,64}$")
# The link sits in the transcript's first lines; 256 KB holds them with room for
# a long first prompt and still reads a 28k-transcript root in under a second.
_HEAD_BYTES = 256 * 1024

_cache: dict[str, Path] = {}
_lock = threading.Lock()


def projects_root() -> Path:
    override = os.environ.get(PROJECTS_ENV, "").strip()
    return Path(override) if override else Path.home() / ".claude" / "projects"


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _owns(path: Path, marker: bytes) -> bool:
    try:
        with path.open("rb") as fh:
            return marker in fh.read(_HEAD_BYTES)
    except OSError:
        return False   # vanished or locked mid-scan: simply not the hit


def find_conversation(session_id: str) -> str | None:
    """The local conversation id for ``session_id``, ``None`` when this PC has none."""
    if not SESSION_RE.match(session_id or ""):
        return None
    with _lock:
        cached = _cache.get(session_id)
        if cached is not None and cached.is_file():
            return cached.stem
        root = projects_root()
        started = time.perf_counter()
        marker = f'"url":"https://claude.ai/code/{session_id}"'.encode()
        files = sorted(root.glob("*/*.jsonl"), key=_mtime, reverse=True) if root.is_dir() else []
        hit = next((f for f in files if _owns(f, marker)), None)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        if hit is None:
            logger.info("ℹ️ conversations: no transcript for %s among %d (%d ms)", session_id, len(files), elapsed_ms)
            return None
        _cache[session_id] = hit
        logger.info("ℹ️ conversations: %s is %s (%d ms)", session_id, hit.stem[:8], elapsed_ms)
        return hit.stem
