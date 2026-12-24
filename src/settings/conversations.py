"""Where a task's Claude Code conversation is resumed: Settings → Conversations.

The machine-local choice is the ``conversations`` block of ``config/config.json``:

``resume_in``     ``app-launcher`` · ``app-launcher-lite`` · ``cli``: the action a
                  conversation link's menu puts first.
``launcher_url``  the launcher's address as the browser reaches it; blank = the
                  chosen launcher's own port on the host this page came from.

A launcher resumes a conversation from this PC's transcripts, so it always runs
on the same PC as this app: the address is checked on save by asking that port on
loopback for ``/api/version``, never the typed host, so the check cannot be
pointed anywhere else.
"""

from __future__ import annotations

import json
import logging
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit

from src import safe_outbound

logger = logging.getLogger(__name__)

CLI = "cli"


@dataclass(frozen=True)
class Launcher:
    id: str
    label: str
    #: The launcher's fleet port on this PC.
    port: int


LAUNCHERS: tuple[Launcher, ...] = (
    Launcher("app-launcher", "App Launcher", 8445),
    Launcher("app-launcher-lite", "App Launcher Lite", 8465),
)
TARGETS: tuple[str, ...] = (*(lnch.id for lnch in LAUNCHERS), CLI)
#: A fresh install has no launcher to assume, so it keeps resuming in a terminal.
DEFAULT_TARGET = CLI
_PROBE_TIMEOUT_S = 3.0


class AddressError(ValueError):
    """The launcher address cannot be used; the message says why, for the owner."""


@dataclass(frozen=True)
class ConversationsConfig:
    resume_in: str = DEFAULT_TARGET
    launcher_url: str = ""

    def to_raw(self) -> dict[str, str]:
        return {"resume_in": self.resume_in, "launcher_url": self.launcher_url}


def launcher(target: str) -> Launcher | None:
    """The launcher ``target`` names, ``None`` for the CLI or a stray value."""
    return next((lnch for lnch in LAUNCHERS if lnch.id == target), None)


def conversations_config(raw: object) -> ConversationsConfig:
    """The ``conversations`` config value; an unknown target falls back to the CLI."""
    block = raw if isinstance(raw, dict) else {}
    target = str(block.get("resume_in") or DEFAULT_TARGET).strip()
    if target not in TARGETS:
        logger.warning("⚠️ config: conversations.resume_in %r is not one of %s — CLI", target, ", ".join(TARGETS))
        target = DEFAULT_TARGET
    url = block.get("launcher_url")
    return ConversationsConfig(target, url.strip() if isinstance(url, str) else "")


def normalize_address(raw: str, target: str) -> tuple[str, int]:
    """``(stored address, port to check)`` for what the owner typed.

    Blank keeps the launcher's own port; a bare port is kept as typed (the page
    puts its own host in front); anything else must be an ``http(s)://`` address
    with no path, and is stored without a trailing slash.
    """
    chosen = launcher(target)
    if chosen is None:
        raise AddressError("pick App Launcher or App Launcher Lite first")
    text = (raw or "").strip().rstrip("/")
    if not text:
        return "", chosen.port
    if text.isdigit():
        port = int(text)
        if not 0 < port < 65536:
            raise AddressError(f"{text} is not a port")
        return text, port
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise AddressError("type a port such as 8445, or an address such as https://<your-host>:8445")
    if parts.path or parts.query or parts.fragment or parts.username:
        raise AddressError("the address is only scheme, host and port, without a path")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise AddressError(f"{text} has no valid port") from exc
    return text, port


def probe_launcher(port: int) -> str:
    """The launcher build answering on loopback ``port``; :class:`AddressError` when none does."""
    # The launcher's certificate names the tailnet host, never 127.0.0.1, and the
    # host is fixed here: the check proves something answers, not who it is.
    insecure = ssl.create_default_context()
    insecure.check_hostname = False
    # security-exempt: the launcher on 127.0.0.1, whose certificate names the tailnet host
    insecure.verify_mode = ssl.CERT_NONE
    reasons: list[str] = []
    for scheme in ("https", "http"):
        # port-host-exempt: the launcher runs on this PC (it reads this PC's transcripts); only the port is the owner's
        url = f"{scheme}://127.0.0.1:{port}/api/version"
        try:
            res = safe_outbound.fetch(url, timeout=_PROBE_TIMEOUT_S, max_body=64 * 1024,
                                      allow_loopback=True, max_redirects=0, tls_context=insecure)
            body = json.loads(res.body.decode("utf-8")) if res.status == 200 else None
        except (OSError, ValueError, safe_outbound.OutboundRefused) as exc:
            reasons.append(f"{scheme}: {exc}")
            continue
        if isinstance(body, dict) and body.get("git_sha"):
            return str(body["git_sha"])
        reasons.append(f"{scheme}: answered {res.status} without a build")
    logger.info("ℹ️ conversations: no launcher on port %d (%s)", port, "; ".join(reasons))
    raise AddressError(f"nothing answers as a launcher on port {port} of this PC")
