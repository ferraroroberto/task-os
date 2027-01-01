"""The per-user registrations task-os uses, added only where none exists.

Two, both under the current user (no admin):

* **the folder opener** — the ``taskos://`` URL scheme (``HKCU\\Software\\Classes``)
  that opens a task's folder link on this PC. Registered by the same code as
  ``assets/opener/install_opener.py`` when the scheme is not registered, and
  again when the registration is our own but out of date (an older shape, or
  handler files that differ from this checkout's). Another tool's is ``kept``.
* **the sign-in start** — a ``task-os.bat`` in the user's Startup folder that
  calls this checkout's ``tray.bat``. Opt-in (``--startup``): another launcher
  may already start the tray at sign-in, and a second start is not this
  installer's call to make. Any Startup entry already naming task-os or this
  checkout's ``tray.bat`` counts as present and is ``kept``.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from src.runtime import files as runtime_files

SCHEME = "taskos"
STARTUP_FILE_NAME = "task-os.bat"
_OPENER_INSTALLER = Path(__file__).resolve().parents[2] / "assets" / "opener" / "install_opener.py"


@dataclass(frozen=True)
class MachineStep:
    """One registration: ``kept`` · ``registered`` · ``would-register`` · ``not-registered`` ·
    ``updated`` · ``would-update`` ·
    ``skipped`` (not this OS) · ``failed``."""

    item: str
    status: str
    detail: str = ""


def opener_state(scheme: str = SCHEME) -> str | None:
    """The command registered for ``scheme://``: ``""`` when none is, ``None`` when that cannot be read."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{scheme}\shell\open\command") as key:
            value, _ = winreg.QueryValueEx(key, None)
    except FileNotFoundError:
        return ""
    except OSError:
        return None
    return str(value).strip()


def _opener_installer() -> ModuleType:
    spec = importlib.util.spec_from_file_location("install_opener", _OPENER_INSTALLER)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {_OPENER_INSTALLER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _outdated(installer: ModuleType, command: str, dest: Path) -> bool:
    """Is ``command`` our own registration, behind what this checkout would install?"""
    lowered = command.lower()
    if not any(str(dest / name).lower() in lowered for name in installer.FILE_NAMES):
        return False
    if installer.LAUNCHER_NAME not in lowered:
        return True
    return any(
        not (dest / name).is_file() or (dest / name).read_bytes() != (installer.HERE / name).read_bytes()
        for name in installer.FILE_NAMES
    )


def ensure_opener(*, whatif: bool, scheme: str = SCHEME, dest: Path | None = None) -> MachineStep:
    """Register the folder opener when ``scheme://`` has none, or bring our own up to date."""
    item = f"folder opener ({scheme}://)"
    command = opener_state(scheme)
    if command is None:
        reason = "not Windows" if sys.platform != "win32" else "the registry could not be read"
        return MachineStep(item, "skipped", reason)
    try:
        installer = _opener_installer()
        target = dest or installer.default_dest()
        if command and not _outdated(installer, command, target):
            return MachineStep(item, "kept", "already registered for this user")
        if whatif:
            return MachineStep(item, "would-update" if command else "would-register", "HKCU, per user, no admin")
        mode = installer.install(target, scheme)
    except (OSError, ImportError, SystemExit) as exc:
        return MachineStep(item, "failed", str(exc))
    if mode != "launcher":
        mode = f"{mode}: this PC cannot run the launcher (assets/opener/README.md)"
    return MachineStep(item, "updated" if command else "registered", f"handler in {target}; {mode}")


def startup_dir() -> Path:
    """This user's Startup folder."""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def startup_entry(repo: Path, folder: Path) -> Path | None:
    """An existing Startup entry for task-os: named for it, or a script naming this ``tray.bat``."""
    if not folder.is_dir():
        return None
    tray = str(repo.resolve() / "tray.bat").lower()
    for entry in sorted(folder.iterdir()):
        if entry.name.lower().startswith("task-os"):
            return entry
        if entry.suffix.lower() in (".bat", ".cmd"):
            try:
                text = entry.read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                continue
            if tray in text:
                return entry
    return None


def startup_script(repo: Path) -> str:
    """The Startup entry's text: start this checkout's tray (idempotent: a running tray is a no-op)."""
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "REM Starts the task-os tray at sign-in (written by setup.bat -Startup). Delete this file to stop it.\r\n"
        f'call "{repo.resolve() / "tray.bat"}"\r\n'
    )


def ensure_startup(repo: Path, *, whatif: bool, enable: bool, folder: Path | None = None) -> MachineStep:
    """Add the sign-in start when asked for and none exists."""
    item = "start at sign-in"
    where = folder or startup_dir()
    existing = startup_entry(repo, where)
    if existing is not None:
        return MachineStep(item, "kept", f"already present: {existing.name}")
    if not enable:
        return MachineStep(item, "not-registered", "opt-in: setup.bat -Startup")
    target = where / STARTUP_FILE_NAME
    if whatif:
        return MachineStep(item, "would-register", str(target))
    runtime_files.make_dir(where)
    runtime_files.save_text(target, startup_script(repo), newline="")
    return MachineStep(item, "registered", str(target))
