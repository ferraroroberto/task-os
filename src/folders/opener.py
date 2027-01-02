"""What the app knows about the per-PC folder opener (``assets/opener/``) — Step 9.

The launcher Windows registers is ``assets/opener/opener.js`` (run by the windowless
``wscript.exe``); ``opener.ps1`` and ``opener.cmd`` stand in where a policy blocks
it, and ``opener.ps1`` resumes sessions. The install one-liner lives in
``assets/opener/install.txt`` (single source: the first non-comment line is the
install command, the second the uninstall command). This module reads them for
``GET /api/status`` → ``opener`` so the Settings *Folder opener* card can show
the command with this server's address filled in, plus an ``opener.env``
template built from **this install's** placeholders (the names the refs use,
with the values this PC resolves them to as a starting point — another PC
edits the paths).

Whether the opener is installed on the machine that runs the server is a
fact the server can establish (``HKCU\\Software\\Classes\\taskos``); for any
other client it is unknown, and the API says so (``installed_here`` only).
The same key also says *which* registration shape is in use (``mode``, see
:func:`registration_mode`).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OPENER_DIR = PROJECT_ROOT / "assets" / "opener"
HANDLER_PATH = OPENER_DIR / "opener.cmd"
POWERSHELL_PATH = OPENER_DIR / "opener.ps1"
LAUNCHER_PATH = OPENER_DIR / "opener.js"
INSTALL_TXT = OPENER_DIR / "install.txt"
BASE_URL_TOKEN = "<base-url>"
#: The served certificate's public-key pin, empty when it verifies at the asked address (or none is served).
TLS_PIN_TOKEN = "<tls-pin>"


def install_commands(path: Path = INSTALL_TXT) -> tuple[str, str]:
    """``(install, uninstall)`` from ``install.txt`` — empty strings when missing."""
    try:
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]
    except OSError as exc:
        logger.warning("⚠️ opener: cannot read %s (%s)", path, exc)
        return "", ""
    commands = [ln for ln in lines if ln and not ln.startswith("#")]
    install = commands[0] if commands else ""
    uninstall = commands[1] if len(commands) > 1 else ""
    return install, uninstall


def env_template(placeholders: Mapping[str, str]) -> str:
    """An ``opener.env`` starting point: every configured placeholder as ``name=path``.

    ``{onedrive}`` / ``{user}`` are commented out (the opener takes them from
    the environment unless overridden); ``sharepoint:<name>`` keys become
    ``<name>=<path>`` lines, which is exactly what ``{sharepoint:<name>}`` reads.
    """
    out = ["# task-os opener placeholders — one name=path line per placeholder, no quotes."]
    for name in sorted(placeholders):
        value = str(placeholders[name] or "").replace("/", "\\")
        if name.startswith("sharepoint:"):
            out.append(f"{name.split(':', 1)[1]}={value}")
        elif name in ("onedrive", "user"):
            out.append(f"# {name}={value}    (uncomment to override the environment on this PC)")
        else:
            out.append(f"{name}={value}")
    if not any(n.startswith("sharepoint:") for n in placeholders):
        out.append("# docs=C:\\Users\\me\\Tenant\\docs - Documents    → {sharepoint:docs}")
    return "\n".join(out) + "\n"


def _registered_command() -> str | None:
    """The registered ``taskos://`` command on **this** machine, or ``None``."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\taskos\shell\open\command") as k:
            value, _ = winreg.QueryValueEx(k, None)
        return str(value)
    except OSError:
        return None


def installed_here() -> bool | None:
    """``True`` / ``False`` on Windows, ``None`` (unknown) elsewhere."""
    if sys.platform != "win32":
        return None
    command = (_registered_command() or "").lower()
    return any(name in command for name in ("opener.js", "opener.ps1", "opener.cmd"))


def registration_mode() -> str | None:
    """Which shape is registered here: ``"launcher"``, ``"powershell"``,
    ``"launcher-stale"``, ``"fallback"``, or ``None``.

    ``None`` covers both "not installed" and "not this OS" — the caller already
    has :func:`installed_here` for that distinction. ``"launcher"`` is the
    windowless ``opener.js``. ``"powershell"`` is ``opener.ps1`` behind a headless
    console: no window, but each link waits for PowerShell — what an older install
    registered, and what a PC with Windows Script Host off still gets.
    ``"launcher-stale"`` is ``opener.ps1`` with a visible console. ``"fallback"``
    hands the URL to a command interpreter as a string, which re-parses it, in a
    console that cannot be hidden (see ``assets/opener/README.md``).
    """
    command = (_registered_command() or "").lower()
    if "opener.js" in command:
        return "launcher"
    if "opener.ps1" in command:
        return "powershell" if "conhost.exe" in command and "--headless" in command else "launcher-stale"
    if "opener.cmd" in command:
        return "fallback"
    return None


def status(placeholders: Mapping[str, str], tls_pin: str | None = None) -> dict[str, Any]:
    install, uninstall = install_commands()
    install = install.replace(TLS_PIN_TOKEN, tls_pin or "")
    return {
        "handler_available": all(p.exists() for p in (LAUNCHER_PATH, POWERSHELL_PATH, HANDLER_PATH)),
        "install": install,
        "uninstall": uninstall,
        "base_url_token": BASE_URL_TOKEN,
        "env_template": env_template(placeholders),
        "installed_here": installed_here(),
        "mode": registration_mode(),
    }
