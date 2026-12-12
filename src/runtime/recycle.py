"""Send a file to the Recycle Bin instead of deleting it.

A screenshot filed beside a task is the owner's file, so removing one is always
recoverable. The shell's own delete does that (``SHFileOperationW`` with
``FOF_ALLOWUNDO``); on a Mac the file moves into the user's Trash folder. There
is no hard-delete fallback, so a platform with neither refuses rather than
destroys.
"""

from __future__ import annotations

import ctypes
import logging
import shutil
import sys
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger(__name__)

_FO_DELETE = 0x0003
#: Allow undo (= the Recycle Bin), no confirmation, no progress, no error dialog.
_FLAGS = 0x0040 | 0x0010 | 0x0004 | 0x0400


class RecycleUnavailable(OSError):
    """This platform has no Recycle Bin to send a file to."""


class _FileOp(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def send_to_recycle_bin(path: Path | str) -> None:
    """Move ``path`` to the Recycle Bin; ``OSError`` when the shell refuses."""
    if sys.platform == "darwin":
        _move_to_trash(Path(path))
        return
    if sys.platform != "win32":
        raise RecycleUnavailable("no Recycle Bin on this platform")
    target = str(Path(path).resolve())
    op = _FileOp(None, _FO_DELETE, target + "\0", None, _FLAGS, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))  # type: ignore[attr-defined]
    if code or op.fAnyOperationsAborted:
        raise OSError(f"the Recycle Bin refused {target} (code {code})")
    logger.info("ℹ️ recycle: %s moved to the Recycle Bin", Path(target).name)


def _move_to_trash(path: Path) -> None:
    """The Mac's Trash is a folder: move the file in under a name nothing there has."""
    trash = Path.home() / ".Trash"
    trash.mkdir(exist_ok=True)
    dest = trash / path.name
    n = 1
    while dest.exists():
        n += 1
        dest = trash / f"{path.stem} {n}{path.suffix}"
    # runtime-write-exempt: the destination is the user's own Trash folder, never a code folder
    shutil.move(str(path), str(dest))
    logger.info("ℹ️ recycle: %s moved to the Trash", path.name)
