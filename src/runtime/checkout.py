"""Which kind of git checkout the code runs from.

A linked git worktree is a test copy beside the everyday install, so what it may
reach is narrower: it opens its own database and calls no mail service unasked.
"""

from __future__ import annotations

from pathlib import Path


def is_linked_worktree(root: Path) -> bool:
    """``root`` has a ``.git`` *file*, as a linked worktree does; a primary
    checkout and a plain clone have a ``.git`` folder."""
    return (root / ".git").is_file()
